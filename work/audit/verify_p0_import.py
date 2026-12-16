"""P0-A1 · 同名导入保护 · 验收脚本。

覆盖（全部走真实 HTTP 上传 + 临时库，不碰真实 library/）：
1) 首次导入「同名.mp4」→ 1 个 id、文件按原名落盘；
2) 再导入不同内容的「同名.mp4」→ 新 id、两份文件都在（旧文件字节不变）、库内两行；
3) 导入损坏内容「同名.mp4」→ 返回 errors、旧文件与旧行不动、无 .part/临时文件残留；
4) 大小写不同仍算同名（同名.MP4 → 同名_3.MP4，互不覆盖）；
5) 重复扫描（含上传目录）幂等：第二次扫 added=0、行数不涨。
6) Windows 读取视频信息、生成缩略图和音乐预览时不创建控制台窗口。

用法：.venv/bin/python work/audit/verify_p0_import.py
临时库：work/.cache/p0-import/（每次重建）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "p0-import"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def ffmpeg_bin() -> str:
    sys.path.insert(0, str(BACKEND))
    from qcmix import utils

    return utils.ffmpeg()


def make_video(path: Path, seconds: float, pattern: str = "testsrc") -> None:
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"{pattern}=size=96x96:rate=10:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
    ]
    subprocess.run(cmd, check=True)


def check_media_windows(video: Path) -> None:
    from qcmix import db, library, music, utils

    # 在其他平台也检查 Windows 分支。只模拟外部程序的返回值，走实际导入与预览入口。
    no_window = 0x08000000
    with (
        patch.object(utils, "sys", platform="win32"),
        patch.object(subprocess, "CREATE_NO_WINDOW", no_window, create=True),
        patch.object(utils, "find_bin", side_effect=lambda name: name + ".exe"),
        patch.object(db, "LIBRARY_ROOT", CACHE),
        patch.object(db, "THUMB_DIR", CACHE / "test-thumbs"),
        patch.object(subprocess, "run") as launch,
    ):
        launch.return_value = subprocess.CompletedProcess([], 0, '{"streams":[{"codec_type":"video"}]}')
        meta = library.probe_only(video)
        launch.return_value = subprocess.CompletedProcess([], 0, b"\x00\xff")
        audio = music._preview_bytes(video, "-f", "s16le")
    calls = launch.call_args_list
    check([c.args[0][0] for c in calls] == ["ffprobe.exe", "ffmpeg.exe", "ffmpeg.exe"]
          and bool(meta["thumb"]) and audio == b"\x00\xff", "探测、缩略图、预览调用完整")
    check(len(calls) == 3 and all(c.kwargs.get("creationflags") == no_window
                                  and c.kwargs.get("stdin") == subprocess.DEVNULL for c in calls),
          "Windows 三个媒体处理步骤均指定无窗口启动并关闭键盘输入")

    if sys.platform == "win32":
        # 伪控制台也可能返回句柄，验收时检查窗口是否可见。
        probe = """
from ctypes import windll, wintypes
get_window = windll.kernel32.GetConsoleWindow
get_window.restype = wintypes.HWND
visible = windll.user32.IsWindowVisible
visible.argtypes = [wintypes.HWND]
window = get_window()
print(bool(window and visible(window)))
"""
        check(utils.run([sys.executable, "-c", probe]).strip() == "False",
              "Windows 后台子进程无可见的控制台窗口")


SERVER_BOOT = r"""
import os, sys, uvicorn
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def start_server(lib: Path, port: int) -> subprocess.Popen:
    env = dict(
        os.environ,
        QCMIX_LIBRARY_DIR=str(lib),
        QCMIX_DATA_ROOT=str(CACHE / "data"),
        QCMIX_OUTPUT_DIR=str(CACHE / "out"),
        QCMIX_BACKEND=str(BACKEND),
        QCMIX_PORT=str(port),
    )
    proc = subprocess.Popen(
        [PY, "-c", SERVER_BOOT], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env
    )
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("测试服务启动失败")


def upload(port: int, filename: str, data: bytes) -> dict:
    import requests

    r = requests.post(
        f"http://127.0.0.1:{port}/api/upload",
        files=[("files", (filename, data, "video/mp4"))],
        timeout=60,
    )
    r.raise_for_status()
    body = r.json()
    return body.get("data") or body


def db_rows(lib: Path) -> list[dict]:
    conn = sqlite3.connect(lib / "library.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, abs_path, kind FROM media ORDER BY id"
        ).fetchall()]
    finally:
        conn.close()


def residue(lib: Path) -> list[str]:
    return [str(p.relative_to(lib)) for p in lib.rglob("*") if p.is_file()
            and (p.name.endswith(".part") or p.name.startswith(".upload-"))]


SCAN_BOOT = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate()
root = Path(os.environ["QCMIX_LIBRARY_DIR"])
with db.connect() as conn:
    r1 = library.scan_dir(conn, root / "media", kind="video")
    r2 = library.scan_dir(conn, root / "media", kind="video")
    n = conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]
print("JSON:" + json.dumps({"added1": r1.get("added"), "added2": r2.get("added"),
                            "rows": n, "errors2": r2.get("errors")}, ensure_ascii=False))
"""


def scan_twice(lib: Path) -> dict:
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND))
    r = subprocess.run([PY, "-c", SCAN_BOOT], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit("扫描子进程失败：\n" + r.stderr[-2000:])
    for line in r.stdout.splitlines():
        if line.startswith("JSON:"):
            return json.loads(line[5:])
    raise SystemExit("扫描无输出：\n" + r.stdout[-1000:])


def main() -> int:
    print("== P0-A1 同名导入保护 ==")
    shutil.rmtree(CACHE, ignore_errors=True)
    (CACHE / "src").mkdir(parents=True)
    lib = CACHE / "library"
    lib.mkdir(parents=True)
    video_a = CACHE / "src" / "A.mp4"
    video_b = CACHE / "src" / "B.mp4"
    make_video(video_a, 1.0, "testsrc")
    make_video(video_b, 1.6, "smptebars")
    check_media_windows(video_a)
    a_bytes, b_bytes = video_a.read_bytes(), video_b.read_bytes()

    port = free_port()
    proc = start_server(lib, port)
    try:
        # ---- 1) 首次导入 ----
        r1 = upload(port, "同名.mp4", a_bytes)
        ids1 = r1.get("ids") or []
        check(len(ids1) == 1 and not r1.get("errors"), "A「同名.mp4」导入成功", r1)
        rows = db_rows(lib)
        check(len(rows) == 1 and rows[0]["id"] == ids1[0], "库内 1 行且 id 对得上", rows)
        file_a = Path(rows[0]["abs_path"])
        check(file_a.is_file(), "A 文件已落盘", file_a.name)
        check(file_a.name == "同名.mp4", "首份文件按原名落盘", file_a.name)
        hash_a = sha(file_a)

        # ---- 2) 同名不同内容 ----
        r2 = upload(port, "同名.mp4", b_bytes)
        ids2 = r2.get("ids") or []
        check(len(ids2) == 1 and not r2.get("errors"), "B「同名.mp4」导入成功", r2)
        check(ids2 and ids2[0] != ids1[0], "B 得到新 id（未覆盖旧行）", f"{ids1} → {ids2}")
        rows = db_rows(lib)
        check(len(rows) == 2, "库内 2 行", [(r["id"], Path(r["abs_path"]).name) for r in rows])
        paths = [Path(r["abs_path"]) for r in rows]
        check(all(p.is_file() for p in paths), "两份文件都在")
        check(len({str(p) for p in paths}) == 2, "落盘路径不同", [p.name for p in paths])
        check(sha(paths[0]) == hash_a, "旧文件 A 字节未变（没被覆盖）")
        check(sha(paths[1]) == hashlib.sha256(b_bytes).hexdigest(), "B 文件内容正确")
        check(sorted(p.name for p in paths) == ["同名.mp4", "同名_2.mp4"],
              "新文件名加避让后缀", [p.name for p in paths])

        # ---- 3) 损坏文件 ----
        r3 = upload(port, "同名.mp4", b"this is definitely not a video file")
        check(not (r3.get("ids") or []), "坏文件不产生 id", r3)
        check(len(r3.get("errors") or []) == 1, "坏文件返回 1 条 errors", r3.get("errors"))
        check(bool((r3.get("errors") or [{}])[0].get("reason")), "错误原因可读",
              (r3.get("errors") or [{}])[0].get("reason"))
        rows_after = db_rows(lib)
        check(len(rows_after) == 2, "坏文件没落库行", len(rows_after))
        check(all(Path(r["abs_path"]).is_file() for r in rows_after), "坏文件没删旧文件")
        check(sha(Path(rows_after[0]["abs_path"])) == hash_a, "坏文件后 A 仍字节不变")
        left = residue(lib)
        check(not left, "无 .part / 临时文件残留", left)

        # ---- 4) 大小写不同也算同名 ----
        r4 = upload(port, "同名.MP4", a_bytes)
        check(len(r4.get("ids") or []) == 1, "大小写变体导入成功", r4)
        rows = db_rows(lib)
        names = [Path(r["abs_path"]).name.lower() for r in rows]
        check(len(rows) == 3 and len(set(names)) == 3, "大小写不敏感避让（3 个独立文件）", names)

        # ---- 5) 重复扫描幂等 ----
        out = scan_twice(lib)
        check(out["added1"] == 0 and out["added2"] == 0, "重复扫描不新增（幂等）", out)
        check(out["rows"] == 3, "扫描后行数不变（无重复行）", out["rows"])
        check(not (out.get("errors2") or []), "二次扫描无错误", out.get("errors2"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    failed = [r for r in RESULTS if not r[0]]
    print(f"\n== P0-A1 结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过 ==")
    if failed:
        print("失败项：")
        for _ok, label, detail in failed:
            print(f"  - {label}  [{detail}]")
        print(f"临时库保留在：{CACHE}")
        return 1
    shutil.rmtree(CACHE, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

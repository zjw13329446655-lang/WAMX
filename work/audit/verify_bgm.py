"""S5 音乐应用（BGM）验收脚本。

覆盖：任务 config 的 music 校验/持久化（tasks.music 列 + 四层级联）→ 渲染混音
（全局固定曲目 / 循环 / 淡入淡出 / 裁剪 / 片段覆盖 + 全局让位 / 批次覆盖 / 单条覆盖 /
随机池 / 文件缺失降级）→ 默认（无 music）行为与旧版一致 → 真实库副本迁移
（user_version 2→3 + tasks.music 列）→ 真实 library/ 只读不动。

做法：临时库 + 临时端口起独立 uvicorn 实例（复用 work/audit/launch_c1_ui_server.py），
素材与音乐生成在 work/cache/bgm/ 下；全程不碰真实 library/、不重启 8765 正式实例。
断言手段：ffprobe 时长/音频流 + ffmpeg volumedetect 能量对比（含 bandpass 分频验证
「片段 BGM 生效、全局 BGM 在该窗口让位」）。

用法：
    .venv/bin/python work/audit/verify_bgm.py
退出码 0 = 全绿；输出末行「BGM 验收: N/N 通过」。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "bgm"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import utils  # noqa: E402  （只读：定位 ffmpeg/ffprobe，不碰库）

RESULTS: list[tuple[bool, str, str]] = []


# ---------------- 断言 / 输出 ----------------

def check(label: str, actual, expected, detail: str = "") -> None:
    ok = actual == expected
    RESULTS.append((ok, label, f"{actual!r} != {expected!r}" if not ok else ""))
    line = f"  {'PASS' if ok else 'FAIL'}  {label}"
    if not ok:
        line += f"  | 实际 {actual!r} 期望 {expected!r}"
    if detail:
        line += f"  [{detail}]"
    print(line, flush=True)


def check_true(label: str, cond, detail: str = "") -> None:
    check(label, bool(cond), True, detail)


def check_gt(label: str, actual, limit: float, detail: str = "") -> None:
    ok = actual is not None and actual > limit
    RESULTS.append((ok, label, "" if ok else f"{actual!r} <= {limit!r}"))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  ({actual} > {limit})"
          + (f"  [{detail}]" if detail else ""), flush=True)


def check_lt(label: str, actual, limit: float, detail: str = "") -> None:
    ok = actual is not None and actual < limit
    RESULTS.append((ok, label, "" if ok else f"{actual!r} >= {limit!r}"))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  ({actual} < {limit})"
          + (f"  [{detail}]" if detail else ""), flush=True)


def check_near(label: str, actual, expected: float, tol: float, detail: str = "") -> None:
    ok = actual is not None and abs(float(actual) - float(expected)) <= tol
    RESULTS.append((ok, label, "" if ok else f"{actual!r} !~ {expected!r}±{tol!r}"))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  ({actual} ≈ {expected}±{tol})"
          + (f"  [{detail}]" if detail else ""), flush=True)


# ---------------- ffmpeg 测量 ----------------

def run_ff(*args: str) -> None:
    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def _ff_stderr(args: list[str]) -> str:
    proc = subprocess.run(
        [utils.ffmpeg(), "-hide_banner", "-nostats", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stderr or proc.stdout or ""


def mean_volume(path: Path, start: float | None = None, dur: float | None = None,
                band: int | None = None) -> float | None:
    """整条 / 窗口 [-ss start -t dur] 的平均音量（dB）；可先用 bandpass 取某频段。"""
    args: list[str] = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if dur is not None:
        args += ["-t", f"{dur:.3f}"]
    args += ["-i", str(path)]
    af = "volumedetect" if band is None else f"bandpass=f={band}:width_type=h:w=40,volumedetect"
    args += ["-af", af, "-f", "null", "-"]
    m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?|-inf)\s*dB", _ff_stderr(args))
    if not m:
        return None
    return -999.0 if m.group(1) == "-inf" else float(m.group(1))


def audio_stream(path: Path) -> bool:
    info = utils.probe(Path(path))
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def dur(path: Path) -> float:
    return utils.duration(Path(path))


# ---------------- 测试素材 ----------------

def gen_assets() -> dict[str, Path]:
    """2 秒九比十六竖屏片（静音 / 轻原声）+ 4 首短音乐。

    - quiet.mp4：原声极轻（-47dB 左右），BGM 混入后能量差明显，用来验证「混音不替换」；
    - silent_a/b.mp4：无音轨（anullsrc 补静音），用于纯净测量 BGM；
    - 甲 4s 440Hz / 丙 6s 880Hz：固定曲目与随机池；
    - 乙 10s（前 5s 静音 + 后 5s 1500Hz）：验证 trim 裁剪后立刻有声音；
    - 丁 4s 1500Hz：片段覆盖（与全局 440Hz 分频可辨）；
    - 戊 4s 600Hz：验证文件缺失降级。
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    media = CACHE / "media"
    music = CACHE / "music"
    media.mkdir(exist_ok=True)
    music.mkdir(exist_ok=True)
    f = {
        "quiet": media / "原声轻.mp4",
        "silent_a": media / "静音A.mp4",
        "silent_b": media / "静音B.mp4",
        "甲": music / "甲.mp3",
        "乙": music / "乙.mp3",
        "丙": music / "丙.mp3",
        "丁": music / "丁.mp3",
        "戊": music / "戊.mp3",
    }
    if not f["quiet"].is_file():
        run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
               "-f", "lavfi", "-i", "sine=frequency=300:duration=2,volume=0.05",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
               str(f["quiet"]))
    for key in ("silent_a", "silent_b"):
        if not f[key].is_file():
            run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
                   "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(f[key]))
    tracks = {
        # aevalsrc 表达式里的逗号是 filtergraph 分隔符，命令行传参时必须转义
        "甲": ("0.5*sin(2*PI*440*t)", 4),
        "乙": (r"if(lt(t\,5)\,0\,0.5*sin(2*PI*1500*t))", 10),
        "丙": ("0.5*sin(2*PI*880*t)", 6),
        "丁": ("0.5*sin(2*PI*1500*t)", 4),
        "戊": ("0.5*sin(2*PI*600*t)", 4),
    }
    for name, (expr, seconds) in tracks.items():
        if f[name].is_file():
            continue
        run_ff("-f", "lavfi", "-i", f"aevalsrc={expr}:s=44100:d={seconds}",
               "-c:a", "libmp3lame", "-q:a", "4", str(f[name]))
    return f


# ---------------- 临时实例 ----------------

def free_port() -> int:
    for port in range(8799, 8821):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_server(lib: Path, out: Path) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {
        **os.environ,
        "QCMIX_LIBRARY_DIR": str(lib),
        "QCMIX_OUTPUT_DIR": str(out),
        "QCMIX_PORT": str(port),
        "PYTHONUNBUFFERED": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "work" / "audit" / "launch_c1_ui_server.py")],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    base = f"http://127.0.0.1:{port}"
    probe = httpx.Client(trust_env=False, timeout=1.5)
    deadline = time.time() + 25
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                if probe.get(base + "/api/health").status_code == 200:
                    return proc, base
            except Exception:
                pass
            time.sleep(0.15)
    finally:
        probe.close()
    text = ""
    try:
        proc.terminate()
        text = proc.communicate(timeout=5)[0] or ""
    except Exception:
        proc.kill()
    raise RuntimeError("临时实例未启动：\n" + text[-1500:])


def stop_server(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


# ---------------- 接口辅助 ----------------

def _data(r: httpx.Response):
    body = r.json()
    if not body.get("ok"):
        raise AssertionError(f"接口失败：{r.status_code} {body}")
    return body["data"]


def _detail(r: httpx.Response) -> str:
    try:
        val = r.json().get("detail", "")
    except Exception:
        return r.text[:200]
    return val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)[:200]


def upload_files(client: httpx.Client, url: str, items: list[tuple[str, bytes]],
                 extra_data: dict | None = None) -> dict:
    files = [("files", (name, data, "application/octet-stream")) for name, data in items]
    return _data(client.post(url, files=files, data=extra_data or {}))


def upload_music_one(client: httpx.Client, path: Path) -> int:
    data = upload_files(client, "/api/music", [(path.name, path.read_bytes())])
    if data["errors"]:
        raise AssertionError(f"音乐上传失败：{data['errors']}")
    return data["ids"][0]


def make_framework(client: httpx.Client, name: str, slots_media: list[list[int]]) -> int:
    """框架 + 槽位 + 候选（默认分到 a 组，固定组才能出片）。"""
    fid = _data(client.post("/api/frameworks", json={"name": name}))["id"]
    for i, mids in enumerate(slots_media):
        sid = _data(client.post(f"/api/frameworks/{fid}/slots", json={"name": f"槽{i + 1}"}))["id"]
        if mids:
            _data(client.post(f"/api/slots/{sid}/candidates", json={"media_ids": mids}))
            fw = _data(client.get(f"/api/frameworks/{fid}"))
            for slot in fw["slots"]:
                if slot["id"] != sid:
                    continue
                for cand in slot["candidates"]:
                    _data(client.patch(f"/api/candidates/{cand['id']}", json={"letter": "a"}))
    return fid


def task_item(fid: int, count: int = 1) -> dict:
    return {
        "framework_id": fid, "count": count, "swap_mode": "fixed", "fixed_group": "a",
        "ratios": ["9:16"], "vary": {}, "name_tpl": "", "audio_norm": False,
        "fill": "blur", "cover_mode": "first", "cover_sec": 0,
    }


def create_task(client: httpx.Client, name: str, items: list[dict], music=None) -> httpx.Response:
    body = {"name": name, "items": items}
    if music is not None:
        body["music"] = music
    return client.post("/api/tasks", json=body)


def wait_task(client: httpx.Client, tid: int, timeout: float = 240.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = _data(client.get(f"/api/tasks/{tid}"))
        if last["status"] in ("done", "error", "cancelled", "interrupted"):
            return last
        time.sleep(0.25)
    raise AssertionError(f"任务 {tid} 超时未完成（status={last.get('status')}）：{last.get('log', '')[-800:]}")


def run_task_checked(client: httpx.Client, label: str, resp: httpx.Response,
                     expect_results: int) -> tuple[dict, list[dict]]:
    """建任务 → 等完成 → 返回 (task, results)；公共断言都在这里。"""
    check(f"{label}：任务创建成功", resp.status_code, 200,
          "" if resp.status_code == 200 else _detail(resp))
    if resp.status_code != 200:
        return {}, []
    tid = _data(resp)["id"]
    task = wait_task(client, tid)
    check(f"{label}：任务状态 done", task.get("status"), "done",
          (task.get("log") or "")[-300:] if task.get("status") != "done" else "")
    results = _data(client.get(f"/api/tasks/{tid}/results")) if task.get("status") == "done" else []
    check(f"{label}：产出 {expect_results} 条", len(results), expect_results,
          (task.get("log") or "")[-400:] if len(results) != expect_results else "")
    for r in results:
        check_true(f"{label}：成片文件存在（{r['name']}）", Path(r["abs_path"]).is_file())
    return task, results


def task_music(task: dict) -> dict:
    return json.loads(task.get("music") or "{}")


# ---------------- 场景 ----------------

def scenario_default(client: httpx.Client, fw: dict, music: dict, media: dict) -> None:
    print("[默认] 无 music 任务 = 旧行为（不混 BGM、快路径）", flush=True)
    task, results = run_task_checked(client, "默认", create_task(client, "默认任务", [task_item(fw["F1"])]), 1)
    if not results:
        return
    r = results[0]
    check("默认：music 列存空配置", task_music(task), {})
    check_true("默认：日志无 BGM 标记", "[BGM]" not in (task.get("log") or ""))
    check_near("默认：时长 2s", dur(Path(r["abs_path"])), 2.0, 0.2)
    check_true("默认：有音频流", audio_stream(Path(r["abs_path"])))
    base = mean_volume(Path(r["abs_path"]))
    check_true("默认：能量可测（基线）", base is not None, str(base))
    media["base_mean"] = base
    media["base_result"] = r


def scenario_global(client: httpx.Client, fw: dict, music: dict, media: dict) -> None:
    print("[全局] 固定曲目 + 混音（不替换原声）+ fade/loop 参数", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.3, "fade_out": 1.5,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "全局", create_task(client, "全局BGM", [task_item(fw["F1"])], cfg), 1)
    if not results:
        return
    r = results[0]
    stored = task_music(task)
    check("全局：config 持久化 enabled", stored.get("enabled"), True)
    check("全局：mode=fixed", stored.get("mode"), "fixed")
    check("全局：track_ids 持久化", stored.get("track_ids"), [music["甲"]])
    check("全局：volume 持久化", stored.get("volume"), 0.18)
    check("全局：keep_original=true", stored.get("keep_original"), True)
    check("全局：loop=true", stored.get("loop"), True)
    check("全局：fade 持久化", (stored.get("fade_in"), stored.get("fade_out")), (0.3, 1.5))
    check_near("全局：时长不变（2s）", dur(Path(r["abs_path"])), 2.0, 0.2)
    check_near("全局：DB 记录时长与文件一致（不漂移）", r["duration"], dur(Path(r["abs_path"])), 0.1)
    check_true("全局：有音频流", audio_stream(Path(r["abs_path"])))
    check_true("全局：日志标 BGM：甲（全局）", "BGM：甲（全局）" in (task.get("log") or ""))
    mean = mean_volume(Path(r["abs_path"]))
    check_gt("全局：混音后能量高于无 BGM 基线（保留原声 + BGM）",
             mean, (media.get("base_mean") or -100) + 3.0,
             f"base={media.get('base_mean')} bgm={mean}")


def scenario_fade(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[fade] 淡入 0.5s / 淡出 1.5s（静音原声，纯净测量）", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.5, "fade_out": 1.5,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
        "unknown_extra": "忽略我",
    }
    task, results = run_task_checked(client, "fade", create_task(client, "淡入淡出", [task_item(fw["FS"])], cfg), 1)
    if not results:
        return
    path = Path(results[0]["abs_path"])
    check("fade：未知字段被忽略", "unknown_extra" in task_music(task), False)
    first = mean_volume(path, 0.0, 0.15)
    mid = mean_volume(path, 0.45, 0.30)
    tail = mean_volume(path, 1.85, 0.14)
    check_true("fade：稳态 BGM 可测", mid is not None and mid > -40, str(mid))
    check_lt("fade：开头 0.15s 明显低于稳态（淡入生效）", first, (mid or -100) - 8.0,
             f"first={first} mid={mid}")
    check_lt("fade：结尾 0.14s 明显低于稳态（淡出生效）", tail, (mid or -100) - 8.0,
             f"tail={tail} mid={mid}")
    check_near("fade：时长不变", dur(path), 2.0, 0.2)
    check_true("fade：有音频流", audio_stream(path))


def scenario_loop(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[loop] 成片 6s > BGM 4s：loop=true 持续有声 / loop=false 提前结束", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "loop=on", create_task(client, "循环开", [task_item(fw["FL"])], cfg), 1)
    if results:
        path = Path(results[0]["abs_path"])
        check_near("loop=on：成片 6s（3 段）", dur(path), 6.0, 0.25)
        check_gt("loop=on：第 5 秒仍有 BGM（越过 4s 原曲长度）",
                 mean_volume(path, 5.0, 0.6), -40.0)
        check_gt("loop=on：中段有 BGM", mean_volume(path, 1.0, 0.5), -40.0)
        check_true("loop=on：有音频流", audio_stream(path))

    cfg_off = {**cfg, "loop": False}
    task, results = run_task_checked(client, "loop=off", create_task(client, "循环关", [task_item(fw["FL"])], cfg_off), 1)
    if results:
        path = Path(results[0]["abs_path"])
        check_near("loop=off：成片仍 6s（不改变总时长）", dur(path), 6.0, 0.25)
        check_gt("loop=off：前 4s 有 BGM", mean_volume(path, 1.0, 0.5), -40.0)
        check_lt("loop=off：4s 后 BGM 提前结束（尾部静音）",
                 mean_volume(path, 5.0, 0.6), -60.0)
        check_true("loop=off：有音频流", audio_stream(path))


def scenario_trim(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[trim] 乙（前 5s 静音 + 后 5s 1500Hz）取 5–7s：裁剪后开头立刻有声", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["乙"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": 5.0, "trim_out": 7.0, "batch": [], "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "trim", create_task(client, "裁剪", [task_item(fw["FS"])], cfg), 1)
    if results:
        path = Path(results[0]["abs_path"])
        check("trim：config 持久化", (task_music(task).get("trim_in"), task_music(task).get("trim_out")),
              (5.0, 7.0))
        check_near("trim：时长不变", dur(path), 2.0, 0.2)
        check_gt("trim：开头 0.8s 已是 1500Hz 声音（裁剪从 5s 开始，跳过前 5s 静音）",
                 mean_volume(path, 0.0, 0.8, band=1500), -35.0)
        check_true("trim：有音频流", audio_stream(path))
        # 预裁临时 wav 必须在渲染后清理干净
        out_dir = Path(task["output_dir"]) / f"task_{task['id']}"
        leftover = [p.name for p in out_dir.glob(".bgm-*")]
        check("trim：预裁临时文件已清理", leftover, [])


def scenario_clip(client: httpx.Client, fw: dict, music: dict, media: dict) -> None:
    print("[片段] 第 2 段单独配 1500Hz BGM；全局 440Hz 在该窗口让位", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.08,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [],
        "clips": [{"media_id": media["silent_b"], "track_ids": [music["丁"]], "volume": 0.18}],
    }
    task, results = run_task_checked(client, "片段", create_task(client, "片段BGM", [task_item(fw["F2"])], cfg), 1)
    if not results:
        return
    stored = task_music(task)
    check("片段：clips 持久化 media_id", [c.get("media_id") for c in stored.get("clips", [])],
          [media["silent_b"]])
    path = Path(results[0]["abs_path"])
    check_near("片段：成片 4s（2 段）", dur(path), 4.0, 0.25)
    check_true("片段：有音频流", audio_stream(path))
    log = task.get("log") or ""
    check_true("片段：日志标片段 BGM", "片段 BGM：丁（片段）" in log, log[-200:])
    g1 = mean_volume(path, 0.0, 2.0, band=440)
    g2 = mean_volume(path, 2.0, 2.0, band=440)
    c1 = mean_volume(path, 0.0, 2.0, band=1500)
    c2 = mean_volume(path, 2.0, 2.0, band=1500)
    check_gt("片段：窗口 1 有全局 440Hz BGM", g1, -50.0, str(g1))
    check_lt("片段：窗口 2 全局 440Hz 已让位（显著降低）", g2, (g1 if g1 is not None else -40) - 10.0,
             f"win1={g1} win2={g2}")
    check_lt("片段：窗口 1 无片段 1500Hz", c1, -70.0, str(c1))
    check_gt("片段：窗口 2 片段 1500Hz 生效", c2, -45.0, str(c2))


def scenario_single(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[单条] 全局 0.08 + 第 2 条覆盖 0.18（item_index=0 / seq=2）", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.08,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None, "batch": [],
        "singles": [{"item_index": 0, "seq": 2, "volume": 0.18}], "clips": [],
    }
    task, results = run_task_checked(client, "单条", create_task(client, "单条覆盖", [task_item(fw["FS"], count=2)], cfg), 2)
    if len(results) != 2:
        return
    stored = task_music(task)
    check("单条：singles 持久化", stored.get("singles"),
          [{"item_index": 0, "seq": 2, "volume": 0.18}])
    log = task.get("log") or ""
    check_true("单条：第 1 条来源=全局", "BGM：甲（全局）" in log)
    check_true("单条：第 2 条来源=单条成片", "BGM：甲（单条成片）" in log)
    m1 = mean_volume(Path(results[0]["abs_path"]))
    m2 = mean_volume(Path(results[1]["abs_path"]))
    check_gt("单条：覆盖音量更高（0.18 > 0.08）", m2, (m1 or -100) + 3.0, f"{m1} → {m2}")
    for r in results:
        check_true(f"单条：{r['name']} 有音频流", audio_stream(Path(r["abs_path"])))
    for r in results:
        check_near(f"单条：{r['name']} 时长 2s", dur(Path(r["abs_path"])), 2.0, 0.2)


def scenario_batch(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[批次] 全局甲 440Hz → 按框架覆盖丙 880Hz（音量 0.08）", flush=True)
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None,
        "batch": [{"framework_id": fw["FS"], "track_ids": [music["丙"]], "volume": 0.08}],
        "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "批次", create_task(client, "批次覆盖", [task_item(fw["FS"])], cfg), 1)
    if not results:
        return
    log = task.get("log") or ""
    check_true("批次：日志来源=批次", "BGM：丙（批次）" in log, log[-200:])
    check("批次：config 持久化 batch", task_music(task).get("batch"),
          [{"framework_id": fw["FS"], "track_ids": [music["丙"]], "volume": 0.08}])
    path = Path(results[0]["abs_path"])
    check_true("批次：有音频流", audio_stream(path))
    check_gt("批次：880Hz（丙）生效", mean_volume(path, 0.0, 2.0, band=880), -50.0)
    check_lt("批次：440Hz（全局甲）不再出现", mean_volume(path, 0.0, 2.0, band=440), -55.0)


def scenario_random(client: httpx.Client, fw: dict, music: dict) -> None:
    print("[随机] mode=random 池 [甲, 丙]，每条输出独立抽一首", flush=True)
    cfg = {
        "enabled": True, "mode": "random", "track_ids": [music["甲"], music["丙"]],
        "volume": 0.18, "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "随机", create_task(client, "随机池", [task_item(fw["FS"], count=2)], cfg), 2)
    if len(results) != 2:
        return
    names = re.findall(r"BGM：([^（]+)（全局）", task.get("log") or "")
    check("随机：2 条输出都标了 BGM", len(names), 2, str(names))
    check_true("随机：抽到的曲目都在池内（甲/丙）", all(n in ("甲", "丙") for n in names), str(names))
    for r in results:
        check_true(f"随机：{r['name']} 有音频流", audio_stream(Path(r["abs_path"])))
        check_near(f"随机：{r['name']} 时长 2s", dur(Path(r["abs_path"])), 2.0, 0.2)


def scenario_missing(client: httpx.Client, fw: dict, music: dict, media: dict, lib: Path) -> None:
    print("[降级] 曲目文件被删：不混 BGM、记日志、成片照常", flush=True)
    row = _data(client.get(f"/api/music/{music['戊']}"))
    file_path = lib / row["path"]
    check_true("降级：测试曲目文件存在（删除前）", file_path.is_file(), str(file_path))
    try:
        file_path.unlink()
    except OSError:
        pass
    cfg = {
        "enabled": True, "mode": "fixed", "track_ids": [music["戊"]], "volume": 0.18,
        "keep_original": True, "loop": True, "fade_in": 0.0, "fade_out": 0.0,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
    }
    task, results = run_task_checked(client, "降级", create_task(client, "文件缺失", [task_item(fw["F1"])], cfg), 1)
    if not results:
        return
    log = task.get("log") or ""
    check_true("降级：日志提示音乐文件缺失已跳过", "[BGM] 音乐文件缺失，已跳过" in log, log[-300:])
    path = Path(results[0]["abs_path"])
    check_near("降级：时长不变", dur(path), 2.0, 0.2)
    check_true("降级：降级后仍有音频流（原声/静音轨）", audio_stream(path))
    mean = mean_volume(path)
    base = media.get("base_mean")
    check_lt("降级：能量回到无 BGM 基线（未混入）", abs((mean or 0) - (base or 0)), 2.0,
             f"base={base} got={mean}")


def scenario_disabled(client: httpx.Client, fw: dict, music: dict, media: dict) -> None:
    print("[关闭] music.enabled=false → 存 {}，行为等同无 music", flush=True)
    cfg = {"enabled": False, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.18}
    task, results = run_task_checked(client, "关闭", create_task(client, "关闭BGM", [task_item(fw["F1"])], cfg), 1)
    if not results:
        return
    check("关闭：music 存空配置", task_music(task), {})
    check_true("关闭：日志无 BGM 标记", "[BGM]" not in (task.get("log") or ""))
    check_near("关闭：时长与默认一致", dur(Path(results[0]["abs_path"])), 2.0, 0.2)
    check_true("关闭：有音频流", audio_stream(Path(results[0]["abs_path"])))
    mean = mean_volume(Path(results[0]["abs_path"]))
    check_lt("关闭：能量与默认一致", abs((mean or 0) - (media.get("base_mean") or 0)), 2.0,
             f"base={media.get('base_mean')} got={mean}")


def scenario_errors(client: httpx.Client, fw: dict, music: dict, media: dict) -> None:
    print("[校验] config 错误分支（整体 400 + 中文原因，不建任务）", flush=True)
    before = len(_data(client.get("/api/tasks", params={"limit": 100})))
    base = {
        "enabled": True, "mode": "fixed", "track_ids": [music["甲"]], "volume": 0.12,
        "keep_original": True, "loop": True, "fade_in": 0.3, "fade_out": 1.5,
        "trim_in": None, "trim_out": None,
    }
    cases: list[tuple[str, dict, str]] = [
        ("音乐不存在", {**base, "track_ids": [999999]}, "音乐不存在"),
        ("音量非法", {**base, "volume": 0.5}, "音量只能是 0.08 / 0.12 / 0.18"),
        ("淡入越界", {**base, "fade_in": 6}, "淡入时长需在 0–5 秒"),
        ("淡出越界", {**base, "fade_out": -1}, "淡出时长需在 0–5 秒"),
        ("裁剪出点超过曲长", {**base, "trim_in": 2.0, "trim_out": 8.0}, "裁剪出点不能超过音乐时长"),
        ("裁剪顺序非法", {**base, "trim_in": 3.0, "trim_out": 2.0}, "裁剪出点需大于入点"),
        ("裁剪只给一侧", {**base, "trim_in": 1.0}, "裁剪需同时设置入点和出点"),
        ("播放方式非法", {**base, "mode": "shuffle"}, "播放方式无效"),
        ("启用但没选曲", {**base, "track_ids": []}, "请至少选择一首音乐"),
        ("替换原声不支持", {**base, "keep_original": False}, "不能替换原声"),
        ("批次曲目不存在", {**base, "batch": [{"framework_id": fw["FS"], "track_ids": [999999]}]},
         "音乐不存在"),
        ("批次框架不存在", {**base, "batch": [{"framework_id": 999999, "track_ids": [music["甲"]]}]},
         "框架不存在"),
        ("批次重复框架", {**base, "batch": [
            {"framework_id": fw["FS"], "track_ids": [music["甲"]]},
            {"framework_id": fw["FS"], "track_ids": [music["丙"]]},
        ]}, "同一框架只能配置一条批次 BGM"),
        ("单条条目越界", {**base, "singles": [{"item_index": 3, "seq": 1}]}, "单条成片的条目不存在"),
        ("单条序号越界", {**base, "singles": [{"item_index": 0, "seq": 9}]}, "单条成片的序号需在"),
        ("单条重复", {**base, "singles": [{"item_index": 0, "seq": 1}, {"item_index": 0, "seq": 1}]},
         "同一条成片只能配置一条 BGM"),
        ("片段素材不存在", {**base, "clips": [{"media_id": 999999}]}, "片段素材不存在"),
        ("片段重复", {**base, "clips": [
            {"media_id": media["silent_a"]}, {"media_id": media["silent_a"]},
        ]}, "同一片段只能配置一条 BGM"),
        ("片段裁剪越界", {**base, "clips": [
            {"media_id": media["silent_a"], "track_ids": [music["甲"]], "trim_in": 1.0, "trim_out": 9.0},
        ]}, "裁剪出点不能超过音乐时长"),
        ("keep_original 非法结构", {"enabled": True, "track_ids": [music["甲"]],
                                    "mode": "fixed", "volume": 0.12, "trim_in": 1.0, "trim_out": 0.5},
         "裁剪出点需大于入点"),
    ]
    for label, music_spec, needle in cases:
        resp = create_task(client, f"非法-{label}", [task_item(fw["FS"])], music_spec)
        check(f"校验·{label}：400", resp.status_code, 400, "" if resp.status_code == 400 else _detail(resp))
        if resp.status_code == 400:
            check_true(f"校验·{label}：中文原因", needle in _detail(resp), _detail(resp))
    after = len(_data(client.get("/api/tasks", params={"limit": 100})))
    check("校验：失败请求没有建任务", after, before)


# ---------------- 迁移 / 真实库安全 ----------------

MIGRATE_CODE = r"""
import json, os, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
before = db.schema_version()
backup = db.backup_if_due(force=True)
db.init_db(); library.migrate(); db.set_schema_version()
with db.connect() as c:
    after = int(c.execute("PRAGMA user_version").fetchone()[0])
    tcols = [r["name"] for r in c.execute("PRAGMA table_info(tasks)").fetchall()]
    tables = [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    media = c.execute("SELECT COUNT(*) FROM media").fetchone()[0]
print(json.dumps({
    "before": before, "after": after, "schema": db.SCHEMA_VERSION,
    "tasks_music": "music" in tcols, "music": "music" in tables,
    "music_tags": "music_tags" in tables, "media": media,
    "backup": bool(backup and backup.is_file()),
}))
"""


def copy_db_readonly(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_con = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    dst_con = sqlite3.connect(dst)
    try:
        with dst_con:
            src_con.backup(dst_con)
    finally:
        dst_con.close()
        src_con.close()


def run_migrate(lib: Path) -> dict:
    env = {**os.environ, "QCMIX_LIBRARY_DIR": str(lib), "QCMIX_BACKEND": str(ROOT / "backend")}
    proc = subprocess.run([sys.executable, "-c", MIGRATE_CODE], capture_output=True,
                          text=True, cwd=str(ROOT), env=env)
    if proc.returncode != 0:
        return {"error": ((proc.stderr or "") + (proc.stdout or ""))[-800:]}
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_migration(real_media: int) -> None:
    print("[迁移] 真实库副本 user_version 2 → 3 + tasks.music 列（幂等）", flush=True)
    real_db = ROOT / "library" / "library.db"
    if not real_db.is_file():
        check_true("迁移：真实库存在（只读复制）", False, str(real_db))
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-bgm-migrate-"))
    try:
        lib = tmp / "library"
        copy_db_readonly(real_db, lib / "library.db")
        # 真实库已迁移到 v3 后，副本先降级（去掉 tasks.music + user_version=2），
        # 保证「v2→v3 补列」迁移路径仍被真实验证。
        con = sqlite3.connect(lib / "library.db")
        try:
            con.execute("ALTER TABLE tasks DROP COLUMN music")
        except sqlite3.OperationalError:
            pass
        try:
            con.execute("PRAGMA user_version = 2")
            con.commit()
        finally:
            con.close()
        first = run_migrate(lib)
        check_true("迁移：脚本执行成功", "error" not in first, first.get("error", ""))
        if "error" in first:
            return
        check("迁移：起始 user_version=2", first["before"], 2)
        check("迁移：目标 user_version=当前 SCHEMA_VERSION", first["after"], first["schema"])
        check("迁移：tasks 补 music 列", first["tasks_music"], True)
        check("迁移：music / music_tags 表已建", (first["music"], first["music_tags"]), (True, True))
        check("迁移：旧数据保留（素材条数不变）", first["media"], real_media)
        check("迁移：迁移前备份成功", first["backup"], True)
        second = run_migrate(lib)
        check_true("迁移：二次执行幂等", "error" not in second, second.get("error", ""))
        if "error" in second:
            return
        check("迁移：二次执行版本不变", (second["before"], second["after"]), (first["after"], first["after"]))
        check("迁移：二次执行 music 列仍在", second["tasks_music"], True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def real_db_snapshot() -> dict:
    path = ROOT / "library" / "library.db"
    if not path.is_file():
        return {"exists": False, "version": None, "tables": [], "mtime": 0, "media": 0}
    stat = path.stat()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tcols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        media = con.execute("SELECT COUNT(*) FROM media").fetchone()[0]
    finally:
        con.close()
    return {"exists": True, "version": version, "tables": tables,
            "tasks_cols": tcols, "mtime": stat.st_mtime_ns, "media": media}


def test_real_db_untouched(before: dict, after: dict) -> None:
    print("[安全] 真实 library/ 未被迁移 / 未被写入", flush=True)
    check("真实库：user_version 未被测试改动", after.get("version"), before.get("version"))
    check("真实库：tasks.music 列已存在（产品已迁移 v3）",
          "music" in after.get("tasks_cols", []), True)
    check("真实库：表集合未变", sorted(after.get("tables", [])), sorted(before.get("tables", [])))
    check("真实库：library.db mtime 未变", after.get("mtime"), before.get("mtime"))


# ---------------- 临时库结构 ----------------

def test_temp_db(lib: Path) -> None:
    print("[结构] 临时库 tasks.music 列 + 版本 + 无临时文件残留", flush=True)
    source = (ROOT / "backend" / "qcmix" / "db.py").read_text(encoding="utf-8")
    match = re.search(r"SCHEMA_VERSION\s*=\s*(\d+)", source)
    # v0.9.6 起 SCHEMA_VERSION=5（P0-A2 任务状态），改为跟当前值核对，避免硬编码过时
    check("临时库：SCHEMA_VERSION 为当前值（v0.9.6 起 = 5）",
          int(match.group(1)) if match else None, 5)
    path = lib / "library.db"
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        tcols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
    finally:
        con.close()
    check("临时库：迁移到 user_version=当前 SCHEMA_VERSION（5）", version, 5)
    check("临时库：tasks.music 列存在", "music" in tcols, True)


# ---------------- 入口 ----------------

def run_api_checks(client: httpx.Client, lib: Path, out: Path, assets: dict[str, Path]) -> None:
    print("[准备] 上传素材 / 音乐，建框架", flush=True)
    media_upload = upload_files(client, "/api/upload", [
        ("原声轻.mp4", assets["quiet"].read_bytes()),
        ("静音A.mp4", assets["silent_a"].read_bytes()),
        ("静音B.mp4", assets["silent_b"].read_bytes()),
    ])
    check("准备：素材上传成功", len(media_upload["ids"]), 3, str(media_upload["errors"]))
    if len(media_upload["ids"]) != 3:
        return
    media = {
        "quiet": media_upload["ids"][0],
        "silent_a": media_upload["ids"][1],
        "silent_b": media_upload["ids"][2],
    }
    music = {}
    for name in ("甲", "乙", "丙", "丁", "戊"):
        music[name] = upload_music_one(client, assets[name])
    check("准备：5 首音乐上传成功", len(set(music.values())), 5)

    fw = {
        "F1": make_framework(client, "单槽-原声轻", [[media["quiet"]]]),
        "FS": make_framework(client, "单槽-静音", [[media["silent_a"]]]),
        "FL": make_framework(client, "三槽-静音", [[media["silent_a"]], [media["silent_a"]], [media["silent_a"]]]),
        "F2": make_framework(client, "双槽-静音", [[media["silent_a"]], [media["silent_b"]]]),
    }
    check("准备：4 个框架建好", len(fw), 4)

    scenario_default(client, fw, music, media)
    scenario_global(client, fw, music, media)
    scenario_fade(client, fw, music)
    scenario_loop(client, fw, music)
    scenario_trim(client, fw, music)
    scenario_clip(client, fw, music, media)
    scenario_single(client, fw, music)
    scenario_batch(client, fw, music)
    scenario_random(client, fw, music)
    scenario_missing(client, fw, music, media, lib)
    scenario_disabled(client, fw, music, media)
    scenario_errors(client, fw, music, media)

    # 全任务产出的成片目录里不应留下任何 BGM 预裁临时 wav
    leftovers: list[str] = []
    for task_dir in out.glob("task_*"):
        leftovers += [p.name for p in task_dir.glob(".bgm-*")]
    check("清理：所有任务目录无 BGM 临时文件残留", leftovers, [])


def main() -> int:
    print("WAMX · S5 音乐应用（BGM）验收")
    real_before = real_db_snapshot()
    print("[素材] 生成 / 复用 work/cache/bgm/ 下的测试素材与音乐", flush=True)
    assets = gen_assets()
    tmp = Path(tempfile.mkdtemp(prefix="wamx-bgm-"))
    lib = tmp / "library"
    out = tmp / "output"
    out.mkdir(parents=True, exist_ok=True)
    proc = None
    started = False
    try:
        proc, base = start_server(lib, out)
        started = True
        check_true("临时实例启动（8799 起找空闲端口）", True, base)
        client = httpx.Client(base_url=base, trust_env=False, timeout=300.0)
        try:
            run_api_checks(client, lib, out, assets)
        finally:
            client.close()
    except RuntimeError as e:
        check_true("临时实例启动", False, str(e))
    finally:
        stop_server(proc)
        if started:
            test_temp_db(lib)
        shutil.rmtree(tmp, ignore_errors=True)

    test_migration(real_before.get("media", 0))
    test_real_db_untouched(real_before, real_db_snapshot())

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print(f"\nBGM 验收: {passed}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：")
        for label, detail in failed:
            print(f"  - {label}  {detail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

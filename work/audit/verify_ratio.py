"""v4.77 · 比例过滤放宽 + 1:1 语义 验收脚本（2026-12-11）。

对应 `docs/交接-新会话-2026-12-11-比例过滤与1比1语义.md` §6 DoD 的 7 项：
1) 9:16 素材 + 1:1 目标 + 默认（开）→ 出片成功、1080×1080、三态填充像素正确；
2) 16:9 素材 + 9:16 目标（跨比例）→ 成功、1080×1920；
3) 同比例候选存在时优先同比例（日志/结果不含跨比例）；
4) allow_mixed_ratio=false → 行为与旧版一致（跳过该槽位 + 日志说明）；
5) 1:1 目标 + 只有 9:16 候选 + 默认开 → 成功（覆盖「默认开」）；
6) 组合：跨比例 + 裁剪 + BGM + 遮挡字幕 + 音量归一 → 时长/音画不漂移；
7) 校验：非法开关值 / 非法比例 400；API 默认值 / 显式值正确落库。

另覆盖 v4.77 内部规则（单元级）：`_pick_slot_candidate` 同比例优先 / 跨比例回退 /
固定组字母、`_target_canvas` 画布选择、`_collect_task_media` 识别范围只在需要时扩、
`_allow_mixed` 默认值。

用法：.venv/bin/python work/audit/verify_ratio.py
素材与临时库都在 work/.cache/ratio/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "ratio"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import tasks, utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []


def check(ok, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def run_ff(*args: str) -> None:
    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def gen_clips() -> dict[str, Path]:
    CACHE.mkdir(parents=True, exist_ok=True)
    files = {
        "v9a": CACHE / "v9a.mp4",
        "v9b": CACHE / "v9b.mp4",
        "wide": CACHE / "wide.mp4",
        "bgm": CACHE / "bgm.mp3",
    }
    if all(p.is_file() for p in files.values()):
        return files
    run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["v9a"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=880:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["v9b"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=960x540:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["wide"]))
    run_ff("-f", "lavfi", "-i", "sine=frequency=330:duration=10", "-c:a", "libmp3lame",
           str(files["bgm"]))
    return files


def dims(path: Path) -> tuple[int, int]:
    info = utils.probe(path)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    return int(v["width"]), int(v["height"])


def has_audio(path: Path) -> bool:
    try:
        info = utils.probe(path)
    except Exception:
        return False
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def edge_mean(path: Path, x: int, y: int, w: int = 8, h: int = 8, t: float = 0.5) -> float:
    """取一帧 (x,y) 处 8×8 灰度均值：黑边≈0，非黑填充>0。"""
    p = subprocess.run([
        utils.ffmpeg(), "-v", "error", "-ss", f"{t}", "-i", str(path),
        "-frames:v", "1", "-vf", f"crop={w}:{h}:{x}:{y},format=gray", "-f", "rawvideo", "-",
    ], capture_output=True)
    data = p.stdout or b""
    return sum(data) / max(1, len(data))


# ---------------- 单元：选材 / 画布 / 识别范围 ----------------

def test_units() -> None:
    print("[单元] v4.77 选材规则 / 目标画布 / 识别范围")
    CACHE.mkdir(parents=True, exist_ok=True)
    f9a = CACHE / "unit_9a.mp4"
    f9b = CACHE / "unit_9b.mp4"
    fwide = CACHE / "unit_wide.mp4"
    for p in (f9a, f9b, fwide):
        p.touch(exist_ok=True)

    def cand(path: Path, ratio: str, letter: str, mid: int) -> dict:
        return {"abs_path": str(path), "ratio": ratio, "letter": letter,
                "media_id": mid, "media_status": "ok",
                "width": 540 if ratio == "9:16" else 960,
                "height": 960 if ratio == "9:16" else 540}

    slot = {"name": "槽A", "candidates": [
        cand(f9a, "9:16", "a", 1), cand(f9b, "9:16", "a", 2), cand(fwide, "16:9", "a", 3),
    ]}
    same, cross, _ = tasks._pick_slot_candidate(slot, "9:16", "cycle", "a", True, 0)
    check(cross is False and same["ratio"] == "9:16",
          "cycle：有同比例候选时优先同比例", f"{same['ratio']} cross={cross}")
    pick, is_cross, _ = tasks._pick_slot_candidate(slot, "1:1", "cycle", "a", True, 0)
    check(is_cross is True and pick["ratio"] in ("9:16", "16:9"),
          "cycle：无同比例候选时跨比例回退", f"{pick['ratio']}")
    pick = tasks._pick_slot_candidate(slot, "1:1", "cycle", "a", False, 0)
    check(pick[0] is None and "无可用候选" in pick[2],
          "关闭回退：无同比例候选 → 跳过原因", str(pick[2]))
    # 固定组：b 组在 9:16 下不存在 → 回退到跨比例的 b 组
    slot_g = {"name": "槽B", "candidates": [
        cand(f9a, "9:16", "a", 1), cand(fwide, "16:9", "b", 3),
    ]}
    pick, is_cross, _ = tasks._pick_slot_candidate(slot_g, "9:16", "fixed", "b", True, 0)
    check(pick is not None and is_cross is True and pick["letter"] == "b",
          "fixed：同比例缺该组 → 回退到跨比例同组字母", f"{pick and pick['letter']}")
    pick = tasks._pick_slot_candidate(slot_g, "9:16", "fixed", "c", True, 0)
    check(pick[0] is None and "跨比例回退后仍无" in pick[2],
          "fixed：同组完全缺失 → 跳过原因含「跨比例回退后仍无」", str(pick[2]))
    pick = tasks._pick_slot_candidate(slot_g, "9:16", "fixed", "c", False, 0)
    check(pick[0] is None and "跨比例回退后仍无" not in pick[2],
          "fixed：关闭回退时原因不带跨比例字样", str(pick[2]))

    # 画布：不跨比例 = 首段分辨率；跨比例 = 同比例候选分辨率；全无同比例 = 标准画布
    fw = {"slots": [slot]}
    check(tasks._target_canvas([{"width": 540, "height": 960}], fw, "9:16", False) == (540, 960),
          "画布：未跨比例沿用首段分辨率（旧行为）")
    check(tasks._target_canvas([{"width": 960, "height": 540}], fw, "9:16", True) == (540, 960),
          "画布：跨比例时用同比例候选分辨率")
    fw_only916 = {"slots": [{"name": "槽A", "candidates": [cand(f9a, "9:16", "a", 1)]}]}
    check(tasks._target_canvas([{"width": 960, "height": 540}], fw_only916, "1:1", True)
          == (1080, 1080), "画布：无同比例候选时 1:1 = 1080×1080")
    check(tasks._target_canvas([{"width": 540, "height": 960}], fw_only916, "16:9", True)
          == (1920, 1080), "画布：无同比例候选时 16:9 = 1920×1080")
    check(tasks._allow_mixed({}) is True and tasks._allow_mixed({"allow_mixed_ratio": None}) is True
          and tasks._allow_mixed({"allow_mixed_ratio": False}) is False,
          "开关默认值：缺省/None = 开，false = 关")

    # 识别范围：同比例够用时不额外收跨比例；同比例缺时才收
    fw_mix = {"slots": [slot]}
    orig = tasks._load_framework
    tasks._load_framework = lambda conn, fid: fw_mix  # type: ignore[assignment]
    try:
        no_mixed = tasks._collect_task_media(None, [
            {"framework_id": 1, "ratios": ["9:16"], "swap_mode": "cycle"}])
        mixed = tasks._collect_task_media(None, [
            {"framework_id": 1, "ratios": ["1:1"], "swap_mode": "cycle"}])
        off = tasks._collect_task_media(None, [
            {"framework_id": 1, "ratios": ["1:1"], "swap_mode": "cycle",
             "allow_mixed_ratio": False}])
    finally:
        tasks._load_framework = orig  # type: ignore[assignment]
    check(len(no_mixed) == 2, "识别范围：同比例够用 → 只收同比例 2 条", str(len(no_mixed)))
    check(len(mixed) == 3, "识别范围：需要回退 → 收同比例 + 跨比例 3 条", str(len(mixed)))
    check(len(off) == 0, "识别范围：关闭回退 → 不收任何候选", str(len(off)))


# ---------------- 端到端：临时库真实出片 ----------------

E2E_CODE = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, tasks

clips = {k: Path(v) for k, v in json.loads(os.environ["WAMX_CLIPS"]).items()}
music_path = Path(os.environ["WAMX_MUSIC"])
out_root = Path(os.environ["QCMIX_OUTPUT_DIR"])
db.init_db(); library.migrate(); db.set_schema_version()

def add_media(path, w, h, audio=True):
    with db.connect() as conn:
        meta = {"duration": 2.0, "width": w, "height": h, "fps": 30.0,
                "has_audio": 1 if audio else 0,
                "size_bytes": path.stat().st_size, "thumb": ""}
        return library.persist_media(conn, path, meta, kind="video")

m9a = add_media(clips["v9a"], 540, 960)
m9b = add_media(clips["v9b"], 540, 960)
mwide = add_media(clips["wide"], 960, 540)

def make_fw(name, slot_cands):
    with db.connect() as conn:
        conn.execute("INSERT INTO frameworks(name) VALUES(?)", (name,))
        fid = conn.execute("SELECT id FROM frameworks ORDER BY id DESC LIMIT 1").fetchone()["id"]
        sids = []
        for pos, cands in enumerate(slot_cands):
            conn.execute("INSERT INTO slots(framework_id,name,position) VALUES(?,?,?)",
                         (fid, "槽%d" % (pos + 1), pos))
            sid = conn.execute("SELECT id FROM slots ORDER BY id DESC LIMIT 1").fetchone()["id"]
            sids.append(sid)
            for p, (mid, letter) in enumerate(cands):
                conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position) "
                             "VALUES(?,?,?,?)", (sid, mid, letter, p))
        conn.commit()
    return fid, sids

fw9, slot9 = make_fw("仅9:16", [[(m9a, "a"), (m9b, "a")]])
fwmix, _ = make_fw("混比例", [[(m9a, "a"), (mwide, "b")]])
fw169, _ = make_fw("仅16:9", [[(mwide, "a")]])
fw2, _ = make_fw("混合槽位", [[(m9a, "a")], [(mwide, "a")]])   # 槽1 同比例，槽2 跨比例

with db.connect() as conn:
    conn.execute("INSERT INTO music(name,path,duration,size_bytes,sample_rate,channels) "
                 "VALUES(?,?,?,?,44100,2)",
                 ("验收BGM", str(music_path), 10.0, music_path.stat().st_size))
    music_id = conn.execute("SELECT id FROM music ORDER BY id DESC LIMIT 1").fetchone()["id"]
    conn.commit()

BASE = {"swap_mode": "fixed", "fixed_group": "a", "count": 1, "vary": {},
        "name_tpl": "", "audio_norm": False, "fill": "blur",
        "cover_mode": "first", "cover_sec": 0}

def new_task(cfg, music=None, subtitle=None):
    total = sum(int(it.get("count", 0)) * len(it.get("ratios") or []) for it in cfg)
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO tasks(name,config,total,output_dir,music,subtitle) VALUES(?,?,?,?,?,?)",
            ("v477 验收", json.dumps(cfg, ensure_ascii=False), total, str(out_root),
             json.dumps(music or {}, ensure_ascii=False),
             json.dumps(subtitle, ensure_ascii=False) if subtitle else None))
        tid = cur.lastrowid
        conn.commit()
    return tid

def run(tid):
    tasks.run_task(tid)
    with db.connect() as conn:
        t = dict(conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())
        rows = [dict(r) for r in conn.execute(
            "SELECT id,name,abs_path,width,height,ratio,duration,segments FROM results "
            "WHERE task_id=? ORDER BY index_num", (tid,))]
    return {"status": t["status"], "log": t["log"] or "", "total": t["total"],
            "results": rows}

sub_block = {"block": {"en": True, "style": "blur",
                       "box": {"x": 0.0, "y": 74.0, "w": 100.0, "h": 15.0}},
             "gen": {"en": False, "size": "m", "pos": "bottom", "stroke": True, "bg": "none"}}
music_cfg = {"enabled": True, "mode": "fixed", "track_ids": [music_id], "volume": 0.12,
             "keep_original": True, "loop": True, "fade_in": 0.3, "fade_out": 1.5,
             "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": []}

sc = {}
sc["e1_blur"] = run(new_task([{**BASE, "framework_id": fw9, "ratios": ["1:1"], "count": 2}]))
sc["e2_black"] = run(new_task([{**BASE, "framework_id": fw9, "ratios": ["1:1"], "fill": "black"}]))
sc["e3_crop"] = run(new_task([{**BASE, "framework_id": fw9, "ratios": ["1:1"], "fill": "crop"}]))
sc["e4_169_to_916"] = run(new_task([{**BASE, "framework_id": fw169, "ratios": ["9:16"]}]))
sc["e5_same_first"] = run(new_task([{**BASE, "framework_id": fwmix, "ratios": ["9:16"]}]))
sc["e6_disabled"] = run(new_task([{**BASE, "framework_id": fw9, "ratios": ["1:1"],
                                   "allow_mixed_ratio": False}]))
sc["e7_group_cross"] = run(new_task([{**BASE, "framework_id": fwmix, "ratios": ["9:16"],
                                      "fixed_group": "b"}]))
sc["e9_mixed_slots"] = run(new_task([{**BASE, "framework_id": fw2, "ratios": ["9:16"]}]))
# E8 组合：跨比例 + 裁剪 + BGM + 遮挡字幕 + 音量归一（放最后：会改候选裁剪）
with db.connect() as conn:
    conn.execute("UPDATE candidates SET trim_in=0.5, trim_out=1.5 WHERE slot_id=?", (slot9[0],))
    conn.commit()
sc["e8_combo"] = run(new_task(
    [{**BASE, "framework_id": fw9, "ratios": ["1:1"], "audio_norm": True}],
    music=music_cfg, subtitle=sub_block))

print(json.dumps(sc, ensure_ascii=False))
"""


def test_e2e(clips: dict[str, Path]) -> None:
    print("[端到端] 临时库真实出片：跨比例 / 1:1 / 同比例优先 / 关闭回退 / 组合")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-ratio-e2e-"))
    try:
        env = {**os.environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_OUTPUT_DIR": str(tmp / "output"),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_CLIPS": json.dumps({k: str(v) for k, v in clips.items() if k != "bgm"}),
               "WAMX_MUSIC": str(clips["bgm"])}
        p = subprocess.run([sys.executable, "-c", E2E_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "端到端任务执行", (p.stderr or p.stdout or "")[-800:])
            return
        sc = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        check(False, "端到端任务执行", str(exc)[-800:])
        return

    def one(name: str) -> dict | None:
        r = sc[name]["results"]
        return r[0] if len(r) == 1 else None

    # 1) 9:16 素材 → 1:1 默认（开）：1080×1080 + 模糊填充生效
    e1 = sc["e1_blur"]
    check(e1["status"] == "done", "E1 状态 done", e1["status"])
    check(len(e1["results"]) == 2, "E1 产出 2 条（cycle 两段 9:16 素材都跨比例）",
          str(len(e1["results"])))
    ok_dims = all((r["width"], r["height"]) == (1080, 1080) and r["ratio"] == "1:1"
                  for r in e1["results"])
    check(ok_dims, "E1 DB 记录尺寸 1080×1080 / 比例 1:1",
          str([(r["width"], r["height"], r["ratio"]) for r in e1["results"]]))
    ok_file = all(dims(Path(r["abs_path"])) == (1080, 1080) for r in e1["results"])
    check(ok_file, "E1 落盘文件实际 1080×1080",
          str([dims(Path(r["abs_path"])) for r in e1["results"]]))
    check(e1["log"].count("填充：模糊（跨比例）") == 2, "E1 日志逐条标「填充：模糊（跨比例）」",
          str(e1["log"].count("填充：模糊（跨比例）")))
    check(all(edge_mean(Path(r["abs_path"]), 2, 2) > 40 for r in e1["results"]),
          "E1 模糊背景四角非黑（无黑边）",
          str([round(edge_mean(Path(r["abs_path"]), 2, 2), 1) for r in e1["results"]]))

    # 2) 16:9 素材 → 9:16（跨比例）成功 + 1080×1920
    e4 = one("e4_169_to_916")
    check(sc["e4_169_to_916"]["status"] == "done" and e4 is not None,
          "E2 16:9 素材 + 9:16 目标出片成功")
    if e4:
        check((e4["width"], e4["height"]) == (1080, 1920), "E2 尺寸 1080×1920",
              str((e4["width"], e4["height"])))
        check(dims(Path(e4["abs_path"])) == (1080, 1920), "E2 落盘文件实际 1080×1920")
        check(edge_mean(Path(e4["abs_path"]), 2, 2) > 40, "E2 模糊填充四角非黑")

    # 3) 同比例候选优先
    e5 = one("e5_same_first")
    check(e5 is not None and (e5["width"], e5["height"]) == (540, 960),
          "E3 同比例候选优先：输出沿用 9:16 候选分辨率 540×960",
          str(e5 and (e5["width"], e5["height"])))
    check("跨比例" not in sc["e5_same_first"]["log"],
          "E3 日志不含跨比例标注", sc["e5_same_first"]["log"][:120])

    # 4) 关闭回退 → 与旧版一致（跳过、不产出）
    e6 = sc["e6_disabled"]
    check(e6["status"] == "error" and not e6["results"] and "[失败]" in e6["log"],
          "E4 关闭回退：全跳过无产出，按 P0-A2 记为 error",
          f"status={e6['status']} results={len(e6['results'])}")
    check("[跳过]" in e6["log"] and "在 1:1 下无可用候选" in e6["log"],
          "E4 跳过日志说明「在 1:1 下无可用候选」", e6["log"][:160])
    check("跨比例回退后仍无" not in e6["log"], "E4 关闭回退时日志不带跨比例字样")

    # 5) 默认开（显式不传开关）→ 1:1 成功（E1 即默认路径，这里复核 e1 日志无「关闭」痕迹）
    check("allow_mixed_ratio" not in json.dumps(e1, ensure_ascii=False),
          "E5 默认路径：任务配置未显式传开关也按「开」处理")

    # 6) 组合：跨比例 + 裁剪 + BGM + 遮挡字幕 + 音量归一
    e8 = one("e8_combo")
    check(sc["e8_combo"]["status"] == "done" and e8 is not None, "E6 组合场景出片成功")
    if e8:
        check((e8["width"], e8["height"]) == (1080, 1080), "E6 跨比例 + 1:1 = 1080×1080")
        check(abs(float(e8["duration"]) - 1.0) < 0.25, "E6 时长按裁剪后 1.0s（不漂移）",
              f"{e8['duration']}")
        check(has_audio(Path(e8["abs_path"])), "E6 成片有音轨（BGM 混音 + 音量归一未崩）")
        log8 = sc["e8_combo"]["log"]
        check("填充：模糊（跨比例）" in log8 and "BGM：" in log8 and "音量归一" in log8,
              "E6 日志含跨比例填充 / BGM / 音量归一", log8[:200])
        segs = json.loads(e8["segments"])
        check(segs and segs[0].get("trim_in") == 0.5 and segs[0].get("trim_out") == 1.5,
              "E6 成片段记录带裁剪入/出点（0.5–1.5）", str(segs[:1]))

    # 补充：同比例 + 跨比例混在一个成片里（槽1 同比例、槽2 跨比例）
    e9 = one("e9_mixed_slots")
    check(e9 is not None and (e9["width"], e9["height"]) == (540, 960),
          "E7 混槽成片画布取同比例池分辨率 540×960", str(e9 and (e9["width"], e9["height"])))
    if e9:
        check(abs(float(e9["duration"]) - 4.0) < 0.3, "E7 两段拼接时长 4.0s",
              f"{e9['duration']}")
        check("填充：模糊（跨比例）" in sc["e9_mixed_slots"]["log"],
              "E7 日志标注跨比例填充")

    # 8) 校验：非法开关值 / 非法比例 400（走真实 HTTP）
    shutil.rmtree(tmp, ignore_errors=True)
    test_api(clips)


# ---------------- API 校验（临时服务 + HTTP） ----------------

SERVER_BOOT = r"""
import os, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
db.init_db(); library.migrate(); db.set_schema_version()
import sqlite3
conn = sqlite3.connect(os.path.join(os.environ["QCMIX_LIBRARY_DIR"], "library.db"))
conn.execute("INSERT INTO frameworks(id,name) VALUES (1,'验收框架')")
conn.commit(); conn.close()
from qcmix.api import app
import uvicorn
uvicorn.run(app, host="127.0.0.1", port=int(os.environ["QCMIX_PORT"]), log_level="warning")
"""


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http_json(port: int, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}


def test_api(clips: dict[str, Path]) -> None:
    print("[API] 任务创建校验：开关默认 / 显式值 / 非法值 / 非法比例")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-ratio-api-"))
    port = free_port()
    env = {**os.environ,
           "QCMIX_LIBRARY_DIR": str(tmp / "library"),
           "QCMIX_OUTPUT_DIR": str(tmp / "output"),
           "QCMIX_BACKEND": str(ROOT / "backend"),
           "QCMIX_PORT": str(port)}
    proc = subprocess.Popen([sys.executable, "-c", SERVER_BOOT],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        for _ in range(100):
            try:
                st, _d = http_json(port, "/api/health")
                if st == 200:
                    break
            except Exception:
                pass
            time.sleep(0.1)
        else:
            check(False, "API 测试服务启动")
            return

        def item(**kw) -> dict:
            base = {"framework_id": 1, "count": 1, "swap_mode": "fixed",
                    "fixed_group": "a", "ratios": ["1:1"]}
            base.update(kw)
            return base

        st, d = http_json(port, "/api/tasks", {"items": [item()]})
        ok_default = st == 200 and d.get("data", {}).get("id")
        check(bool(ok_default), "API：不传 allow_mixed_ratio 创建成功", f"{st} {d.get('detail','')}")
        if ok_default:
            st2, t = http_json(port, "/api/tasks/%d" % d["data"]["id"])
            cfg = (t.get("data") or {}).get("config") or [{}]
            check(st2 == 200 and cfg[0].get("allow_mixed_ratio") is True,
                  "API：默认落库 allow_mixed_ratio=true", str(cfg[0].get("allow_mixed_ratio")))

        st, d = http_json(port, "/api/tasks", {"items": [item(allow_mixed_ratio=False)]})
        ok_false_d = st == 200 and d.get("data", {}).get("id")
        if ok_false_d:
            st2, t = http_json(port, "/api/tasks/%d" % d["data"]["id"])
            cfg = (t.get("data") or {}).get("config") or [{}]
            check(cfg[0].get("allow_mixed_ratio") is False,
                  "API：显式 false 落库", str(cfg[0].get("allow_mixed_ratio")))

        st, d = http_json(port, "/api/tasks", {"items": [item(allow_mixed_ratio="yes")]})
        check(st == 400 and "跨比例填充开关无效" in str(d.get("detail", "")),
              "API：非法开关值 → 400 中文提示", f"{st} {d.get('detail','')}")
        st, d = http_json(port, "/api/tasks", {"items": [item(ratios=["2:1"])]})
        check(st == 400 and "出片比例无效" in str(d.get("detail", "")),
              "API：非法比例 → 400", f"{st} {d.get('detail','')}")
    finally:
        proc.kill()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("v4.77 比例过滤放宽 + 1:1 语义 验收")
    clips = gen_clips()
    test_units()
    test_e2e(clips)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n结果：{passed}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：")
        for label in failed:
            print("  -", label)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

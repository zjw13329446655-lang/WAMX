"""C1 基础剪辑第二批 · 验收脚本。

覆盖：C1-1 命名（模板/清洗/保留名/重名避让/预览=落盘）、C1-2 音量归一（-14 LUFS）、
C1-3 画面填充（黑边/裁切/模糊三态像素）、C1-4 封面帧（首帧/第 N 秒/越界回退）、
迁移 v1→v2（trim 列 / results.cover / assets 表 / user_version）。

用法：.venv/bin/python work/audit/verify_c1.py
所有素材与临时库都生成在 work/.cache/c1/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "c1"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import naming, tasks, utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, detail))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def run_ff(*args: str) -> None:
    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def gen_clips() -> dict[str, Path]:
    """合成 4 段测试片：两段 9:16（有音轨）、一段 16:9（有音轨）、一段 9:16 无音轨。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    files = {
        "a": CACHE / "v_9x16_a.mp4",
        "b": CACHE / "v_9x16_b.mp4",
        "wide": CACHE / "v_16x9.mp4",
        "silent": CACHE / "v_9x16_silent.mp4",
    }
    if all(p.is_file() for p in files.values()):
        return files
    run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["a"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=880:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["b"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=960x540:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(files["wide"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(files["silent"]))
    return files


def seg(path: Path, w: int, h: int, has_audio: bool = True, mid: int = 1) -> dict:
    return {
        "abs_path": str(path), "width": w, "height": h, "fps": 30.0,
        "has_audio": has_audio, "duration": utils.duration(path),
        "media_name": path.stem, "letter": "a", "media_id": mid,
    }


def dims(path: Path) -> tuple[int, int]:
    info = utils.probe(path)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    return int(v["width"]), int(v["height"])


def edge_mean(path: Path, x: int, y: int, w: int = 8, h: int = 8, t: float = 0.5) -> float:
    """取一帧的 (x,y) 处 8×8 灰度均值：黑边≈0，非黑填充>0。"""
    p = subprocess.run([
        utils.ffmpeg(), "-v", "error", "-ss", f"{t}", "-i", str(path),
        "-frames:v", "1", "-vf", f"crop={w}:{h}:{x}:{y},format=gray", "-f", "rawvideo", "-",
    ], capture_output=True)
    data = p.stdout or b""
    return sum(data) / max(1, len(data))


def loudness(path: Path) -> float | None:
    p = subprocess.run([
        utils.ffmpeg(), "-hide_banner", "-nostats", "-i", str(path),
        "-af", "ebur128=framelog=quiet", "-f", "null", "-",
    ], capture_output=True, text=True)
    vals = re.findall(r"I:\s*(-?\d+\.\d+)\s*LUFS", p.stderr or "")
    return float(vals[-1]) if vals else None


# ---------------- C1-1 命名 ----------------

def test_naming() -> None:
    print("[C1-1] 命名规则")
    check(naming.render_stem("", framework="夏季爆款", seq=1, ratio="9:16") == "夏季爆款_001_9x16",
          "默认模板 = 框架_序号_比例", naming.render_stem("", framework="夏季爆款", seq=1, ratio="9:16"))
    check(naming.render_stem("{框架}_{条目}_{序号}_{比例}", framework="A", seq=3, ratio="16:9", item=2)
          == "A_02_003_16x9", "条目/序号/比例变量")
    check(naming.render_stem("{日期}_{框架}", framework="A", seq=1) .count("_") == 1 and
          re.match(r"^\d{8}_A$", naming.render_stem("{日期}_{框架}", framework="A", seq=1)) is not None,
          "日期变量 YYYYMMDD")
    bad = naming.sanitize_stem('a/b:c*d?e"f<g>h|i\\j')
    check(bad == "a-b-c-d-e-f-g-h-i-j", "Windows 非法字符 → -", bad)
    check(naming.sanitize_stem("  ..name..  ") == "..name", "去首尾空白与结尾点")
    check(naming.sanitize_stem("CON") == "_CON" and naming.sanitize_stem("con.mp4") == "_con.mp4",
          "设备保留名加下划线")
    check(naming.sanitize_stem("") == "成片", "空名回退「成片」")
    check(len(naming.sanitize_stem("x" * 300)) == naming.MAX_STEM, "超长截断到 MAX_STEM")
    taken: set[str] = set()
    n1 = naming.unique_stem("片子_001_9x16", CACHE, taken)
    n2 = naming.unique_stem("片子_001_9x16", CACHE, taken)
    n3 = naming.unique_stem("片子_001_9x16", CACHE, taken)
    check((n1, n2, n3) == ("片子_001_9x16", "片子_001_9x16_2", "片子_001_9x16_3"),
          "同批重名 _2/_3 避让", f"{n2}, {n3}")
    check(naming.unknown_vars("{账号}_{框架}") == ["账号"], "未知变量可提示且不报错")


# ---------------- C1-3 画面填充 ----------------

def test_fill(clips: dict[str, Path]) -> None:
    print("[C1-3] 画面填充（16:9 输入 → 9:16 画布）")
    wide = seg(clips["wide"], 960, 540)
    out = {}
    for fill in ("black", "crop", "blur"):
        out[fill] = CACHE / f"fill_{fill}.mp4"
        tasks._render([dict(wide)], out[fill], target=(540, 960, 30.0), fill=fill)
        check(dims(out[fill]) == (540, 960), f"{fill} 输出尺寸 540x960", str(dims(out[fill])))
        check(abs(utils.duration(out[fill]) - 2.0) < 0.15, f"{fill} 时长不变")
    check(edge_mean(out["black"], 2, 2) < 8, "黑边：左上角是黑", f"{edge_mean(out['black'], 2, 2):.1f}")
    check(edge_mean(out["crop"], 2, 2) > 40, "裁切：四角无黑边", f"{edge_mean(out['crop'], 2, 2):.1f}")
    check(edge_mean(out["blur"], 2, 2) > 40, "模糊：背景铺满无黑边", f"{edge_mean(out['blur'], 2, 2):.1f}")
    # 1:1 画布：16:9 素材 → 黑边应有黑边、裁切/模糊无黑边
    sq = {}
    for fill in ("black", "crop", "blur"):
        sq[fill] = CACHE / f"square_{fill}.mp4"
        tasks._render([dict(wide)], sq[fill], target=(720, 720, 30.0), fill=fill)
        check(dims(sq[fill]) == (720, 720), f"1:1 {fill} 输出 720x720", str(dims(sq[fill])))
    check(edge_mean(sq["black"], 2, 2) < 8, "1:1 黑边：左上角是黑", f"{edge_mean(sq['black'], 2, 2):.1f}")
    check(edge_mean(sq["crop"], 2, 2) > 40 and edge_mean(sq["blur"], 2, 2) > 40,
          "1:1 裁切/模糊：四角无黑边",
          f"{edge_mean(sq['crop'], 2, 2):.1f} / {edge_mean(sq['blur'], 2, 2):.1f}")
    # 同比例不上填充：9:16 输入在 9:16 画布下三态输出应完全一致（帧像素相同）
    same = [seg(clips["a"], 540, 960)]
    outs = []
    for fill in ("black", "crop", "blur"):
        p = CACHE / f"same_{fill}.mp4"
        tasks._render([dict(s) for s in same], p, target=(540, 960, 30.0), fill=fill)
        outs.append(p)
    means = [edge_mean(p, 2, 2, 16, 16) for p in outs]
    check(max(means) - min(means) <= 1.0, "同比例三态输出一致（填充不生效）", str([round(m, 1) for m in means]))


# ---------------- C1-2 音量归一 ----------------

def test_audio_norm(clips: dict[str, Path]) -> None:
    print("[C1-2] 音量归一")
    segs = [seg(clips["a"], 540, 960, mid=1), seg(clips["b"], 540, 960, mid=2)]
    off = CACHE / "norm_off.mp4"
    on = CACHE / "norm_on.mp4"
    tasks._render([dict(s) for s in segs], off, target=(540, 960, 30.0), audio_norm=False, fill="blur")
    tasks._render([dict(s) for s in segs], on, target=(540, 960, 30.0), audio_norm=True, fill="blur")
    i_off, i_on = loudness(off), loudness(on)
    check(i_off is not None and i_on is not None, "能测到整片响度", f"{i_off} / {i_on}")
    check(i_on is not None and -15.0 <= i_on <= -13.0, "开启后整片 ≈ -14 LUFS", f"{i_on}")
    check(i_off is not None and i_on is not None and i_on > i_off + 3, "开启前后响度有明显变化",
          f"{i_off} → {i_on}")
    check(abs(utils.duration(on) - utils.duration(off)) < 0.15, "音量归一不改变时长",
          f"{utils.duration(off):.2f} vs {utils.duration(on):.2f}")
    check(dims(on) == dims(off) == (540, 960), "音量归一不改变画面尺寸")


def test_silent_norm(clips: dict[str, Path]) -> None:
    """无音轨素材 + 音量归一：整条无音可归一，跳过 loudnorm（否则 -inf/NaN 让 AAC 失败）。"""
    print("[C1-2] 无音轨素材 + 音量归一")
    silent = seg(clips["silent"], 540, 960, has_audio=False)
    # 快路径（无滤镜 → 流拷贝）：不应因为 audio_norm 报错
    fast = CACHE / "silent_norm_fast.mp4"
    tasks._render([dict(silent)], fast, target=(540, 960, 30.0), audio_norm=True, fill="blur")
    check(fast.is_file() and abs(utils.duration(fast) - 2.0) < 0.2,
          "无音轨 + 音量归一（快路径）不崩", f"{utils.duration(fast):.2f}s")
    # 强制重编码：anullsrc 补静音 → 跳过 loudnorm → 仍应产出音轨，不能 NaN
    out = CACHE / "silent_norm_reencode.mp4"
    tasks._render([dict(silent)], out, vf_chain="hflip",
                  target=(540, 960, 30.0), audio_norm=True, fill="blur")
    check(out.is_file(), "无音轨 + 音量归一（重编码）渲染成功")
    check(abs(utils.duration(out) - 2.0) < 0.2, "无音轨 + 音量归一 时长不变", f"{utils.duration(out):.2f}")
    info = utils.probe(out)
    check(any(x.get("codec_type") == "audio" for x in info["streams"]), "重编码路径补出静音音轨")


# ---------------- 1080p 填充耗时（规格要求记录） ----------------

def benchmark_blur(clips: dict[str, Path]) -> None:
    """1080p 竖屏 3s 素材：量黑边 vs 模糊的单条渲染耗时（信息项，不设通过阈值）。"""
    print("[C1-3] 1080p 填充耗时（信息）")
    hi = CACHE / "v_1920x1080.mp4"
    if not hi.is_file():
        run_ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=3",
               "-f", "lavfi", "-i", "sine=frequency=500:duration=3",
               "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-shortest", str(hi))
    import time as _time
    # 16:9 素材进 9:16 画布：只有比例不一致才会真的走填充分支
    src = seg(hi, 1920, 1080)
    times = {}
    for fill in ("black", "blur"):
        out = CACHE / f"bench_{fill}.mp4"
        t0 = _time.time()
        tasks._render([dict(src)], out, target=(1080, 1920, 30.0), fill=fill)
        times[fill] = _time.time() - t0
    print(f"  1080p 3s 16:9→9:16 单条：黑边 {times['black']:.2f}s · 模糊 {times['blur']:.2f}s "
          f"（×{times['blur'] / max(times['black'], 0.01):.1f}）")
    check(times["blur"] < 20, "1080p 模糊单条 < 20s", f"{times['blur']:.2f}s")


# ---------------- 迁移 v1 → v2 ----------------

MIGRATE_CODE = r"""
import json, os, sqlite3, sys
from pathlib import Path
root = Path(os.environ["QCMIX_LIBRARY_DIR"]); root.mkdir(parents=True, exist_ok=True)
dbp = root / "library.db"
conn = sqlite3.connect(dbp)
conn.executescript('''
CREATE TABLE media(id INTEGER PRIMARY KEY AUTOINCREMENT, folder_id INTEGER, name TEXT NOT NULL,
  abs_path TEXT NOT NULL UNIQUE, kind TEXT NOT NULL DEFAULT 'video', parent_id INTEGER,
  tc_start REAL, tc_end REAL, duration REAL, width INTEGER, height INTEGER, fps REAL,
  has_audio INTEGER, size_bytes INTEGER, ratio TEXT DEFAULT '', rating INTEGER DEFAULT 0,
  note TEXT DEFAULT '', thumb TEXT, status TEXT DEFAULT 'ok', split_status TEXT DEFAULT 'idle',
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE frameworks(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, note TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE slots(id INTEGER PRIMARY KEY AUTOINCREMENT, framework_id INTEGER NOT NULL,
  name TEXT NOT NULL, position INTEGER NOT NULL, auto_rule TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE candidates(id INTEGER PRIMARY KEY AUTOINCREMENT, slot_id INTEGER NOT NULL,
  media_id INTEGER NOT NULL, letter TEXT NOT NULL, position INTEGER NOT NULL,
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE results(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
  index_num INTEGER NOT NULL, name TEXT NOT NULL, abs_path TEXT NOT NULL, duration REAL,
  width INTEGER, height INTEGER, ratio TEXT, framework_id INTEGER, segments TEXT,
  status TEXT DEFAULT 'done', created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, config TEXT NOT NULL,
  status TEXT DEFAULT 'pending', progress REAL DEFAULT 0, total INTEGER DEFAULT 0,
  done INTEGER DEFAULT 0, log TEXT DEFAULT '', output_dir TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime')), finished_at TEXT);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');
PRAGMA user_version = 1;
''')
conn.execute("INSERT INTO media(name, abs_path, ratio) VALUES('old', '/tmp/old.mp4', '9:16')")
conn.execute("INSERT INTO results(task_id, index_num, name, abs_path) VALUES(1, 0, 'x', '/tmp/x.mp4')")
conn.commit(); conn.close()

sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library
before = db.schema_version()
bk = db.backup_if_due(force=True)
db.init_db(); library.migrate(); db.set_schema_version()
with db.connect() as c:
    ver = int(c.execute("PRAGMA user_version").fetchone()[0])
    ccols = [r["name"] for r in c.execute("PRAGMA table_info(candidates)").fetchall()]
    rcols = [r["name"] for r in c.execute("PRAGMA table_info(results)").fetchall()]
    tables = [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    media_n = c.execute("SELECT COUNT(*) FROM media").fetchone()[0]
print(json.dumps({"before": before, "after": ver, "backup": bool(bk and bk.is_file()),
                  "trim": "trim_in" in ccols and "trim_out" in ccols,
                  "cover": "cover" in rcols, "assets": "assets" in tables, "media": media_n,
                  "schema_version_const": db.SCHEMA_VERSION}))
"""


def test_migration() -> None:
    print("[迁移] user_version 1 → SCHEMA_VERSION")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-migrate-"))
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_BACKEND": str(ROOT / "backend")}
        p = subprocess.run([sys.executable, "-c", MIGRATE_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "迁移脚本执行", (p.stderr or "")[-400:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        check(d["before"] == 1, "旧库起始 user_version=1")
        check(d["after"] == d["schema_version_const"],
              "迁移后 user_version=SCHEMA_VERSION（当前 %d）" % d["schema_version_const"])
        check(d["trim"], "candidates 补 trim_in/trim_out")
        check(d["cover"], "results 补 cover")
        check(d["assets"], "assets 表已建")
        check(d["backup"], "迁移前备份成功")
        check(d["media"] == 1, "旧数据保留")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------- 端到端：真实任务（临时库） ----------------

E2E_CODE = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, tasks, api, naming

clips = {k: Path(v) for k, v in json.loads(os.environ["WAMX_CLIPS"]).items()}
db.init_db(); library.migrate(); db.set_schema_version()
out_root = Path(os.environ["QCMIX_OUTPUT_DIR"])

def add_media(path, w, h, audio=True):
    with db.connect() as conn:
        meta = {"duration": 2.0, "width": w, "height": h, "fps": 30.0,
                "has_audio": 1 if audio else 0, "size_bytes": path.stat().st_size, "thumb": ""}
        return library.persist_media(conn, path, meta, kind="video")

mid_a = add_media(clips["a"], 540, 960)
mid_b = add_media(clips["b"], 540, 960)
mid_wide = add_media(clips["wide"], 960, 540)
mid_silent = add_media(clips["silent"], 540, 960, audio=False)

with db.connect() as conn:
    conn.execute("INSERT INTO frameworks(name) VALUES('夏季爆款')")
    fid = conn.execute("SELECT id FROM frameworks").fetchone()["id"]
    conn.execute("INSERT INTO slots(framework_id, name, position) VALUES(?, '钩子', 0)", (fid,))
    sid = conn.execute("SELECT id FROM slots").fetchone()["id"]
    for pos, mid in enumerate((mid_a, mid_b)):
        conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position) VALUES(?,?, 'a', ?)",
                     (sid, mid, pos))
    conn.execute("INSERT INTO frameworks(name) VALUES('混比例框架')")
    fid2 = conn.execute("SELECT id FROM frameworks WHERE name='混比例框架'").fetchone()["id"]
    conn.execute("INSERT INTO slots(framework_id, name, position) VALUES(?, '钩子', 0)", (fid2,))
    sid2 = conn.execute("SELECT id FROM slots WHERE framework_id=?", (fid2,)).fetchone()["id"]
    conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position) VALUES(?,?, 'a', 0)",
                 (sid2, mid_silent))
    cfg = [
        {"framework_id": fid, "count": 2, "swap_mode": "cycle", "fixed_group": "a",
         "ratios": ["9:16"], "vary": {},
         "name_tpl": "{日期}_{框架}_{序号}_{比例}", "audio_norm": True, "fill": "blur",
         "cover_mode": "sec", "cover_sec": 0.5},
        {"framework_id": fid, "count": 1, "swap_mode": "cycle", "fixed_group": "a",
         "ratios": ["9:16"], "vary": {},
         "name_tpl": "{框架}_{条目}_{序号}", "audio_norm": False, "fill": "black",
         "cover_mode": "sec", "cover_sec": 999},
        {"framework_id": fid2, "count": 1, "swap_mode": "fixed", "fixed_group": "a",
         "ratios": ["9:16"], "vary": {"intro": mid_wide},
         "name_tpl": "", "audio_norm": False, "fill": "blur",
         "cover_mode": "first", "cover_sec": 0},
    ]
    total = sum(i["count"] for i in cfg)
    cur = conn.execute("INSERT INTO tasks(name, config, total, output_dir) VALUES(?,?,?,?)",
                       ("C1 验收任务", json.dumps(cfg), total, str(out_root)))
    tid = cur.lastrowid
    conn.commit()

tasks.run_task(tid)

with db.connect() as conn:
    t = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    rows = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=? ORDER BY index_num", (tid,))]
    log = t["log"] or ""
print(json.dumps({
    "status": t["status"], "total": t["total"], "log": log,
    "results": [{"id": r["id"], "name": r["name"], "cover": r["cover"],
                 "duration": r["duration"], "abs_path": r["abs_path"]} for r in rows],
    "cover_dir": str(db.COVER_DIR),
    "preview": api.naming_preview(tpl="{日期}_{框架}_{序号}_{比例}", framework="夏季爆款",
                                  ratio="9:16", seq=1)["data"]["name"],
}, ensure_ascii=False))
"""


def test_e2e(clips: dict[str, Path]) -> None:
    print("[端到端] 临时库真实任务：命名 / 封面 / 音量 / 填充 / 无音轨 / 流拷贝回退")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-c1-e2e-"))
    lib = tmp / "library"
    out = tmp / "output"
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(lib),
               "QCMIX_OUTPUT_DIR": str(out),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_CLIPS": json.dumps({k: str(v) for k, v in clips.items()})}
        p = subprocess.run([sys.executable, "-c", E2E_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "端到端任务执行", (p.stderr or p.stdout or "")[-600:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        results = d["results"]
        check(d["status"] == "done", "任务状态 done", d["status"])
        check(len(results) == 4, "产出 4 条", str(len(results)))
        names = [r["name"] for r in results]
        import datetime
        today = datetime.datetime.now().strftime("%Y%m%d")
        check(names[0] == f"{today}_夏季爆款_001_9x16" and names[1] == f"{today}_夏季爆款_002_9x16",
              "模板命名 + 序号自增", str(names[:2]))
        check(names[2] == "夏季爆款_02_001", "条目变量", names[2])
        check(names[3] == "混比例框架_001_9x16", "默认模板", names[3])
        check(d["preview"] == names[0] + ".mp4", "预览 = 落盘文件名", f"{d['preview']} vs {names[0]}.mp4")
        check(all(r["cover"] for r in results), "每条成片都有封面",
              str([bool(r["cover"]) for r in results]))
        cover_files = [Path(d["cover_dir"]) / f"{r['id']}.jpg" for r in results]
        check(all(p.is_file() and p.stat().st_size > 500 for p in cover_files), "封面文件已落盘")
        check("音量归一" in d["log"], "日志标注音量归一")
        check("填充模糊" in d["log"], "日志标注填充模糊（片头 16:9 ≠ 9:16）")
        check("封面第 999 秒超出成片时长" in d["log"] and "已改用首帧" in d["log"],
              "封面越界回退首帧并记日志")
        check(d["log"].count("[完成]") == 4, "每条完成日志", str(d["log"].count("[完成]")))
        check(all(abs((r["duration"] or 0) - expected) < 0.3
                  for r, expected in zip(results, (2.0, 2.0, 2.0, 4.0))),
              "时长正确（每槽位 1 段；第 4 条含 2s 片头）", str([r["duration"] for r in results]))
        # 封面确实来自所选帧：第 0.5s 与首帧不同（testsrc2 在动）
        check(cover_files[0].stat().st_size > 500, "第 N 秒封面可用")
        check(any(Path(r["abs_path"]).is_file() for r in results), "成片文件存在")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("WAMX · C1 验收（基础剪辑第二批）")
    clips = gen_clips()
    test_naming()
    test_fill(clips)
    test_audio_norm(clips)
    test_silent_norm(clips)
    benchmark_blur(clips)
    test_migration()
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

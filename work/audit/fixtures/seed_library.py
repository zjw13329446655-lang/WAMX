"""共享测试夹具：没有开发机真实库时，生成一个最小可用的 library/。

为什么需要：`verify_v463_s3_ui` / `s4s5` / `s8` 原来都「复制开发机真实库快照」；
新 clone（A6a 验收）没有 `library/` 时临时库是空的 → 任务页无框架、UI 套件直接失败。
这里用 ffmpeg 现场生成 2 条 9:16 片段 + 1 个框架/槽位/候选，让这三套在干净检出上也能跑。

用法（套件内部）：
    from fixtures.seed_library import seed_minimal_library
    seed_minimal_library(LIB)      # 幂等：已有 media 行则直接返回

单独调试：
    .venv/bin/python work/audit/fixtures/seed_library.py /tmp/wamx-fixture-lib
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"

CODE = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, utils

db.init_db(); library.migrate(); db.set_schema_version()
lib = Path(os.environ["QCMIX_LIBRARY_DIR"])
media_dir = lib / "media"
media_dir.mkdir(parents=True, exist_ok=True)
conn = db.connect()
if conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] > 0:
    print("SKIP: media 已存在"); conn.close(); raise SystemExit(0)

def make(path, sec=2.0, w=180, h=320):
    if path.is_file():
        return
    utils.run([
        utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=25:duration={sec}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ])

ids = []
for i in (1, 2):
    p = media_dir / f"fixture-clip-{i}.mp4"
    make(p)
    meta = library.probe_media(p)
    cur = conn.execute(
        "INSERT INTO media (name, abs_path, kind, duration, width, height, fps, has_audio, "
        "size_bytes, ratio, status) VALUES (?, ?, 'clip', ?, ?, ?, ?, ?, ?, '9:16', 'ok')",
        (p.stem, str(p), meta["duration"], meta["width"], meta["height"], meta["fps"],
         meta["has_audio"], meta["size_bytes"]),
    )
    ids.append(cur.lastrowid)

fw = conn.execute("INSERT INTO frameworks (name, note) VALUES ('验收框架（fixture）', '干净检出夹具')").lastrowid
slot = conn.execute("INSERT INTO slots (framework_id, name, position) VALUES (?, '主槽', 0)", (fw,)).lastrowid
for i, mid in enumerate(ids):
    conn.execute(
        "INSERT INTO candidates (slot_id, media_id, letter, position) VALUES (?, ?, ?, ?)",
        (slot, mid, "ab"[i], i),
    )
conn.commit(); conn.close()
print("OK:" + json.dumps({"media": ids, "framework": fw}, ensure_ascii=False))
"""


def seed_minimal_library(lib: Path) -> bool:
    """在 `lib` 下生成最小库；返回是否新建（False = 已存在，幂等跳过）。"""
    lib = Path(lib).resolve()
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "media").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_BACKEND=str(BACKEND),
               QCMIX_DATA_ROOT=str(lib.parent / "fixture-data"))
    r = subprocess.run([sys.executable, "-c", CODE], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError("生成夹具库失败：\n" + (r.stderr or r.stdout)[-1500:])
    if r.stdout.strip().startswith("SKIP"):
        return False
    if "OK:" not in r.stdout:
        raise RuntimeError("生成夹具库无输出：\n" + r.stdout[-800:])
    return True


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/wamx-fixture-lib")
    created = seed_minimal_library(target)
    print(("已生成夹具库：" if created else "已存在，跳过：") + str(target))

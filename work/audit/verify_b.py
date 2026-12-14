"""B 成片管理闭环 · 验收脚本（批量重命名 / 删除 / 导出清单 / 回传素材库）。

覆盖：重命名规则（前缀/查找替换/清洗/重名避让/磁盘改名）、删除（记录/可选文件/封面缓存）、
导出清单（CSV BOM/表头/行数/路径）、回传素材库（新增/更新/缩略图）、参数校验与错误降级。

用法：.venv/bin/python work/audit/verify_b.py
素材与临时库都生成在 work/.cache/b/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "b"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import results_ops, utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, detail))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def gen_clip() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    clip = CACHE / "v_color4.mp4"
    if clip.is_file():
        return clip
    parts = []
    for i, (name, sec) in enumerate((("red", 1), ("green", 1), ("blue", 1), ("yellow", 1))):
        p = CACHE / f"seg_{name}.mp4"
        if not p.is_file():
            subprocess.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", f"color=c={name}:s=540x960:r=30:d={sec}",
                            "-f", "lavfi", "-i", f"sine=frequency={440 + i * 110}:duration={sec}",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p)],
                           check=True)
        parts.append(p)
    lst = CACHE / "list.txt"
    lst.write_text("\n".join(f"file '{p.resolve()}'" for p in parts) + "\n", encoding="utf-8")
    subprocess.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(clip)], check=True)
    return clip


def test_rules() -> None:
    print("[B] 重命名规则")
    t = results_ops.rename_target
    check(t("夏季爆款_001_9x16", prefix="B批_", find="夏季", replace="夏日")
          == "B批_夏日爆款_001_9x16", "前缀 + 查找替换顺序", t("夏季爆款_001_9x16", "B批_", "夏季", "夏日"))
    check(t("a b:c/d", "", " ", "-") == "a-b-c-d", "非法字符与空格清洗", t("a b:c/d", "", " ", "-"))
    check(t("名", find="名", replace="") == "名", "替换为空时回退原名", t("名", "", "名", ""))
    check(t("x" * 200, prefix="p_", find="", replace="")[:2] == "p_"
          and len(t("x" * 200, "p_", "", "")) <= 120, "超长截断", str(len(t("x" * 200, "p_", "", ""))))


E2E_CODE = r"""
import json, os, sys, time
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from pathlib import Path
from qcmix import db, library, tasks, api

db.init_db(); library.migrate(); db.set_schema_version()
clip = Path(os.environ["WAMX_CLIP"])
out_root = Path(os.environ["QCMIX_OUTPUT_DIR"])
meta = {"duration": 4.0, "width": 540, "height": 960, "fps": 30.0,
        "has_audio": 1, "size_bytes": clip.stat().st_size, "thumb": ""}
with db.connect() as conn:
    mid = library.persist_media(conn, clip, meta, kind="video")
    conn.execute("INSERT INTO frameworks(name) VALUES('B批框架')")
    fid = conn.execute("SELECT id FROM frameworks").fetchone()["id"]
    conn.execute("INSERT INTO slots(framework_id, name, position) VALUES(?, '钩子', 0)", (fid,))
    sid = conn.execute("SELECT id FROM slots").fetchone()["id"]
    # 两条候选：color4 裁 1.0–2.5（1.5s）
    conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position, trim_in, trim_out) "
                 "VALUES(?,?, 'a', 0, 1.0, 2.5)", (sid, mid))
    conn.commit()

api.task_create(api.TaskIn(name="B批任务", items=[api.TaskItem(
    framework_id=fid, count=2, swap_mode="cycle", fixed_group="a", ratios=["9:16"], vary={})],
    output_dir=str(out_root)))

def wait_all(timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with db.connect() as conn:
            t = conn.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
        if t and t["status"] in ("done", "error", "cancelled"):
            return dict(t)
        time.sleep(0.3)
    return dict(t)

task = wait_all()
tid = task["id"]
with db.connect() as conn:
    rows = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=? ORDER BY index_num", (tid,))]
ids = [r["id"] for r in rows]
out = {"task": {"id": tid, "status": task["status"]}, "ids": ids,
       "names0": [r["name"] for r in rows]}

def call(fn, **kw):
    try:
        return {"ok": True, "data": fn(api.ResultsBatchIn(**kw))["data"] if fn is not None else None}
    except Exception as e:
        return {"ok": False, "detail": str(getattr(e, "detail", e))}

# 1) 重命名预览 + 批量重命名（前缀）
out["preview"] = call(api.results_rename_preview, ids=ids, prefix="B批_")
out["rename1"] = call(api.results_batch_rename, ids=ids, prefix="B批_")
with db.connect() as conn:
    rows = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=? ORDER BY index_num", (tid,))]
out["names1"] = [r["name"] for r in rows]
out["files1"] = [Path(r["abs_path"]).is_file() for r in rows]
out["abs_match_name"] = [Path(r["abs_path"]).stem == r["name"] for r in rows]
# 2) 重名避让：分别把两条改成同一个目标名（第二条应自动 _2）
collide = []
for rid in ids:
    with db.connect() as conn:
        cur = conn.execute("SELECT name FROM results WHERE id=?", (rid,)).fetchone()["name"]
    collide.append(call(api.results_batch_rename, ids=[rid], find=cur, replace="撞名"))
with db.connect() as conn:
    rows = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=? ORDER BY index_num", (tid,))]
out["collide"] = collide
out["names2"] = [r["name"] for r in rows]
# 3) 导出清单（直接调用带 tid 签名的端点）
try:
    out["export"] = {"ok": True, "data": api.task_results_export(tid, api.ResultsBatchIn(ids=[]))["data"]}
except Exception as e:
    out["export"] = {"ok": False, "detail": str(getattr(e, "detail", e))}
csv_path = Path(out["export"]["data"]["path"]) if out["export"].get("ok") else None
if csv_path and csv_path.is_file():
    raw = csv_path.read_bytes()
    text = raw.decode("utf-8-sig")
    out["csv"] = {"exists": True, "bom": raw[:3] == b"\xef\xbb\xbf", "name": csv_path.name,
                  "lines": text.splitlines(), "size": len(raw)}
else:
    out["csv"] = {"exists": False}
# 4) 回传素材库
out["to_lib"] = call(api.results_batch_to_library, ids=ids)
with db.connect() as conn:
    media = [dict(r) for r in conn.execute(
        "SELECT id, name, abs_path, kind, thumb, width, height FROM media WHERE kind='video' AND id > 1").fetchall()]
out["media"] = media
out["to_lib_again"] = call(api.results_batch_to_library, ids=ids)
# 5) 删除（删 1 条 + 文件）
del_id = ids[0]
with db.connect() as conn:
    del_row = dict(conn.execute("SELECT * FROM results WHERE id=?", (del_id,)).fetchone())
cover = db.COVER_DIR / f"{del_id}.jpg"
out["delete"] = call(api.results_batch_delete, ids=[del_id], remove_file=True)
with db.connect() as conn:
    left = [r["id"] for r in conn.execute("SELECT id FROM results WHERE task_id=?", (tid,))]
out["after_delete"] = {"left_ids": left, "file_gone": not Path(del_row["abs_path"]).is_file(),
                       "cover_gone": not cover.is_file()}
# 6) 参数校验
out["bad"] = [
    call(api.results_batch_rename, ids=[], prefix="x"),
    call(api.results_batch_rename, ids=left, prefix="", find="", replace=""),
    call(api.results_batch_delete, ids=[]),
    call(api.results_batch_to_library, ids=[]),
]
# 7) 文件缺失的成片重命名 → 报错误项、不崩
with db.connect() as conn:
    conn.execute("UPDATE results SET abs_path=? WHERE id=?", (str(out_root / "nope.mp4"), left[0]))
out["rename_missing"] = call(api.results_batch_rename, ids=left, prefix="X_")
print(json.dumps(out, ensure_ascii=False))
"""


def test_e2e(clip: Path) -> None:
    print("[B] 端到端（临时库真实任务）")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-b-e2e-"))
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_OUTPUT_DIR": str(tmp / "output"),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_CLIP": str(clip)}
        p = subprocess.run([sys.executable, "-c", E2E_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "端到端脚本执行", (p.stderr or p.stdout or "")[-700:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        check(d["task"]["status"] == "done", "任务完成（2 条成片）", d["task"]["status"])
        check(len(d["ids"]) == 2, "产出 2 条", str(len(d["ids"])))
        check(d["preview"].get("ok") and d["preview"]["data"]["new"].startswith("B批_"),
              "重命名预览", str(d["preview"].get("data")))
        check(d["rename1"].get("ok") and d["rename1"]["data"]["renamed"] == 2,
              "批量重命名 2 条", str(d["rename1"].get("data")))
        check(all(n.startswith("B批_") for n in d["names1"]), "DB 名称已更新", str(d["names1"]))
        check(all(d["files1"]), "磁盘文件都已改名且存在", str(d["files1"]))
        check(all(d["abs_match_name"]), "abs_path 与 name 一致")
        check(sorted(d["names2"]) == ["撞名", "撞名_2"], "同目标名自动避让（撞名 / 撞名_2）", str(d["names2"]))
        csv = d["csv"]
        check(csv.get("exists") and csv.get("bom"), "CSV 已生成且带 BOM", csv.get("name"))
        check(len(csv.get("lines") or []) == 3, "CSV 表头 + 2 行数据", str(len(csv.get("lines") or [])))
        check("文件路径" in (csv.get("lines") or [""])[0], "CSV 表头正确")
        tl = d["to_lib"].get("data") or {}
        check(tl.get("added") == 2 and not tl.get("errors"), "回传素材库新增 2 条", str(tl))
        check(len(d["media"]) == 2 and all(m["thumb"] for m in d["media"]),
              "素材库已有记录 + 缩略图", str([(m["name"], bool(m["thumb"])) for m in d["media"]]))
        tl2 = d["to_lib_again"].get("data") or {}
        check(tl2.get("updated") == 2 and tl2.get("added") == 0, "再次回传走更新不重复", str(tl2))
        dl = d["delete"].get("data") or {}
        check(dl.get("deleted") == 1 and dl.get("files_removed") == 1, "删除记录 + 文件", str(dl))
        ad = d["after_delete"]
        check(ad["file_gone"] and ad["cover_gone"] and len(ad["left_ids"]) == 1,
              "文件与封面缓存已删、剩余 1 条", str(ad))
        bad = d["bad"]
        check(all(not b.get("ok") for b in bad), "空选择/无规则被拒绝", str([b.get("detail") for b in bad]))
        rm = d["rename_missing"]
        check(rm.get("ok") and rm["data"]["errors"] and rm["data"]["errors"][0]["reason"].startswith("成片文件不存在"),
              "文件缺失的成片重命名降级为错误项", str(rm.get("data")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("WAMX · B 批（成片管理闭环）验收")
    clip = gen_clip()
    test_rules()
    test_e2e(clip)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n结果：{passed}/{len(RESULTS)} 通过")
    for label in failed:
        print("  失败：", label)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

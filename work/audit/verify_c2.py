"""C2 基础剪辑第二批 · 验收脚本（水印 + 片尾 CTA）。

覆盖：水印九宫格定位 / 宽度百分比缩放 / 透明度、不同成片比例不越界、图片缺失降级；
片尾 CTA 时长与画面、CTA 图比例不同时的填充；assets 素材表 CRUD；真实任务端到端
（API 校验 → 渲染 → 结果像素/日志）。

用法：.venv/bin/python work/audit/verify_c2.py
素材与临时库都生成在 work/.cache/c2/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "c2"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import tasks, utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []
MAGENTA = None  # 水印色（品红）
BLUE = None


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, detail))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def run_ff(*args: str) -> None:
    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def dur(path: Path) -> float:
    return round(float(utils.probe(path)["format"]["duration"]), 2)


def px(path: Path, x: int, y: int, t: float = 1.0) -> tuple[int, int, int] | None:
    b = subprocess.run([
        utils.ffmpeg(), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
        "-vf", f"crop=1:1:{x}:{y},format=rgb24", "-f", "rawvideo", "-",
    ], capture_output=True).stdout[:3]
    return tuple(b) if len(b) == 3 else None


def is_magenta(c) -> bool:
    return bool(c) and c[0] > 90 and c[2] > 90 and c[1] < 70


def is_blue(c) -> bool:
    return bool(c) and c[2] > 150 and c[0] < 80 and c[1] < 80


def gen_clips() -> dict[str, Path]:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = {
        "black": CACHE / "v_black_9x16.mp4",
        "wide": CACHE / "v_wide_16x9.mp4",
        "wm": CACHE / "wm_magenta.png",
        "cta": CACHE / "cta_blue.png",
        "cta_wide": CACHE / "cta_wide_16x9.png",
    }
    if all(p.is_file() for p in f.values()):
        return f
    run_ff("-f", "lavfi", "-i", "color=c=black:s=540x960:r=30:d=2",
           "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f["black"]))
    run_ff("-f", "lavfi", "-i", "testsrc2=size=960x540:rate=30:duration=2",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(f["wide"]))
    run_ff("-f", "lavfi", "-i", "color=c=magenta:s=200x100", "-frames:v", "1", str(f["wm"]))
    run_ff("-f", "lavfi", "-i", "color=c=blue:s=400x300", "-frames:v", "1", str(f["cta"]))
    run_ff("-f", "lavfi", "-i", "color=c=blue:s=800x200", "-frames:v", "1", str(f["cta_wide"]))
    return f


def seg(clips: dict[str, Path], key: str = "black", mid: int = 1) -> dict:
    p = clips[key]
    info = utils.probe(p)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    return {
        "abs_path": str(p), "width": int(v["width"]), "height": int(v["height"]),
        "fps": 30.0, "has_audio": True, "duration": 2.0,
        "media_name": p.name, "letter": "a", "media_id": mid,
    }


# ---------------- C2-1 水印 ----------------

POS_POINTS = {1: (30, 40), 2: (270, 40), 3: (510, 40), 4: (30, 480), 5: (270, 480),
              6: (510, 480), 7: (30, 920), 8: (270, 920), 9: (510, 920)}


def test_watermark_render(clips: dict[str, Path]) -> None:
    print("[C2-1] 水印渲染（540×960 画布，品红 200×100 图）")
    base = seg(clips, "black")
    wm = {"path": clips["wm"], "position": 1, "scale": 20, "opacity": 100}
    # 九宫格
    for pos in range(1, 10):
        out = CACHE / f"wm_pos_{pos}.mp4"
        tasks._render([dict(base)], out, target=(540, 960, 30.0), fill="blur",
                      watermark={**wm, "position": pos})
        hits = [k for k, (x, y) in POS_POINTS.items() if is_magenta(px(out, x, y))]
        check(hits == [pos], f"水印位置 {pos} 落在九宫格第 {pos} 格", f"命中 {hits}")
    # 宽度百分比缩放（scale 只改宽）
    for sc in (10, 20, 30):
        out = CACHE / f"wm_scale_{sc}.mp4"
        tasks._render([dict(base)], out, target=(540, 960, 30.0), fill="blur",
                      watermark={**wm, "scale": sc})
        row = subprocess.run([
            utils.ffmpeg(), "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
            "-vf", "crop=540:1:0:40,format=rgb24", "-f", "rawvideo", "-",
        ], capture_output=True).stdout
        xs = [i for i in range(540) if row[3 * i] > 90 and row[3 * i + 2] > 90]
        expect = int(540 * sc / 100)
        check(abs(len(xs) - expect) <= 2, f"水印宽度 {sc}% → {expect}px", f"实测 {len(xs)}px")
    # 透明度（黑底上混品红：50% ≈ 127）
    for op, want in ((100, 251), (50, 125), (30, 74)):
        out = CACHE / f"wm_opacity_{op}.mp4"
        tasks._render([dict(base)], out, target=(540, 960, 30.0), fill="blur",
                      watermark={**wm, "opacity": op})
        c = px(out, 30, 40)
        check(bool(c) and abs(c[0] - want) <= 8 and abs(c[2] - want) <= 8,
              f"水印透明度 {op}% 叠加正确", str(c))
    # 不同成片比例：水印不越界（16:9 / 1:1 画布的四个角格）
    for label, (tw, th) in (("16:9", (960, 540)), ("1:1", (720, 720))):
        out = CACHE / f"wm_canvas_{label.replace(':', 'x')}.mp4"
        tasks._render([dict(base)], out, target=(tw, th, 30.0), fill="blur",
                      watermark={**wm, "position": 9, "scale": 30})
        mx, my = round(tw * 0.03), round(th * 0.03)
        ww = int(tw * 0.30) // 2 * 2
        wh = int(round(ww * 100 / 200 / 2) * 2)
        c = px(out, tw - mx - ww // 2, th - my - wh // 2)
        edge = px(out, tw - 2, th - 2)
        check(is_magenta(c), f"{label} 画布右下角水印在界内", str(c))
        check(not is_magenta(edge), f"{label} 画布右下边缘未被水印越界覆盖", str(edge))


def test_cta_render(clips: dict[str, Path]) -> None:
    print("[C2-2] 片尾 CTA 渲染")
    base = seg(clips, "black")
    out = CACHE / "cta_2s.mp4"
    tasks._render([dict(base)], out, target=(540, 960, 30.0), fill="blur",
                  cta={"path": clips["cta"], "seconds": 2})
    check(dur(out) == 4.0, "CTA 后总时长 = 正片 + 2s", f"{dur(out)}")
    check(is_blue(px(out, 270, 480, 3.0)), "CTA 段画面来自 CTA 图（中心）", str(px(out, 270, 480, 3.0)))
    check(not is_blue(px(out, 270, 480, 0.5)), "正片段未受 CTA 影响", str(px(out, 270, 480, 0.5)))
    # CTA 图与成片比例不同 → 走填充（模糊背景），中心仍是 CTA 图
    out2 = CACHE / "cta_wide_16x9_into_9x16.mp4"
    tasks._render([dict(base)], out2, target=(540, 960, 30.0), fill="blur",
                  cta={"path": clips["cta_wide"], "seconds": 1.5})
    check(abs(dur(out2) - 3.5) <= 0.15, "16:9 CTA 图进 9:16 成片：时长正确", f"{dur(out2)}")
    check(is_blue(px(out2, 270, 480, 3.0)), "16:9 CTA 图居中显示", str(px(out2, 270, 480, 3.0)))
    # CTA + 水印同时开：水印覆盖全片（含尾段）
    out3 = CACHE / "cta_with_wm.mp4"
    tasks._render([dict(base)], out3, target=(540, 960, 30.0), fill="blur",
                  watermark={"path": clips["wm"], "position": 1, "scale": 20, "opacity": 100},
                  cta={"path": clips["cta"], "seconds": 2})
    check(dur(out3) == 4.0, "水印+CTA 同时开启时长正确", f"{dur(out3)}")
    check(is_magenta(px(out3, 30, 40, 3.2)), "水印也覆盖片尾 CTA 段", str(px(out3, 30, 40, 3.2)))


# ---------------- assets CRUD（临时库） ----------------

ASSETS_CODE = r"""
import json, os, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, assets
db.init_db(); library.migrate(); db.set_schema_version()
png = open(os.environ["WAMX_WM_PNG"], "rb").read()
with db.connect() as conn:
    a = assets.save_asset(conn, "我的水印.png", png)
    b = assets.save_asset(conn, "我的水印.png", png)   # 重名 → -2
    lst = assets.list_assets(conn)
    # 非法扩展名 / 空文件
    errs = []
    for name, data in (("x.gif", b"GIF89a"), ("empty.png", b"")):
        try:
            assets.save_asset(conn, name, data)
            errs.append("no-error")
        except ValueError as e:
            errs.append(str(e))
    path = assets.asset_file(conn, a["id"])
    file_ok = bool(path and path.is_file())
    ok_del = assets.delete_asset(conn, a["id"])
    left = assets.list_assets(conn)
print(json.dumps({
    "first": a, "second_name": b["name"], "count": len(lst),
    "file_ok": file_ok,
    "errors": errs, "deleted": ok_del, "left": len(left),
    "dir": str(db.ASSET_DIR),
}, ensure_ascii=False))
"""


def test_assets_crud(clips: dict[str, Path]) -> None:
    print("[assets] 素材表 CRUD（临时库）")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-c2-assets-"))
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_WM_PNG": str(clips["wm"])}
        p = subprocess.run([sys.executable, "-c", ASSETS_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "assets 脚本执行", (p.stderr or "")[-400:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        check(d["first"]["id"] > 0, "上传登记成功", str(d["first"]))
        check(d["second_name"].endswith("-2"), "同名图片自动 -2", d["second_name"])
        check(d["count"] == 2, "列表数量正确", str(d["count"]))
        check(d["file_ok"], "图片落盘在 library/assets/")
        check(len(d["errors"]) == 2 and all("PNG" in e or "空" in e for e in d["errors"]),
              "非法格式/空文件被拒", str(d["errors"]))
        check(d["deleted"] and d["left"] == 1, "删除记录与文件", f"left={d['left']}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------- 端到端（临时库真实任务） ----------------

E2E_CODE = r"""
import json, os, sys, time
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from pathlib import Path
from qcmix import db, library, tasks, assets, api

clips = {k: Path(v) for k, v in json.loads(os.environ["WAMX_CLIPS"]).items()}
db.init_db(); library.migrate(); db.set_schema_version()
out_root = Path(os.environ["QCMIX_OUTPUT_DIR"])

def add_media(path, w, h):
    with db.connect() as conn:
        meta = {"duration": 2.0, "width": w, "height": h, "fps": 30.0,
                "has_audio": 1, "size_bytes": path.stat().st_size, "thumb": ""}
        return library.persist_media(conn, path, meta, kind="video")

m1 = add_media(clips["black"], 540, 960)
m2 = add_media(clips["wide"], 960, 540)
with db.connect() as conn:
    conn.execute("INSERT INTO frameworks(name) VALUES('C2验收框架')")
    fid = conn.execute("SELECT id FROM frameworks").fetchone()["id"]
    conn.execute("INSERT INTO slots(framework_id, name, position) VALUES(?, '钩子', 0)", (fid,))
    sid = conn.execute("SELECT id FROM slots").fetchone()["id"]
    for pos, mid in enumerate((m1, m1)):
        conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position) VALUES(?,?, 'a', ?)",
                     (sid, mid, pos))
    wm = assets.save_asset(conn, "验收水印.png", open(clips["wm"], "rb").read())
    cta = assets.save_asset(conn, "验收片尾.png", open(clips["cta"], "rb").read())
    wm_id, cta_id = wm["id"], cta["id"]

def make_task(wm_cfg, cta_cfg):
    body = api.TaskIn(
        name="C2 验收任务",
        items=[api.TaskItem(
            framework_id=fid, count=1, swap_mode="fixed", fixed_group="a",
            ratios=["9:16"], vary={}, audio_norm=False, fill="blur",
            watermark=wm_cfg, cta=cta_cfg,
        )],
        output_dir=str(out_root),
    )
    return api.task_create(body)["data"]["id"]

def wait_done(tid, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with db.connect() as conn:
            t = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if t and t["status"] in ("done", "error", "cancelled"):
            return dict(t)
        time.sleep(0.4)
    return dict(t)

tid = make_task(
    {"asset_id": wm_id, "position": 9, "scale": 20, "opacity": 100},
    {"asset_id": cta_id, "seconds": 1},
)
task = wait_done(tid)
with db.connect() as conn:
    rows = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=?", (tid,))]
    cfg = json.loads(conn.execute("SELECT config FROM tasks WHERE id=?", (tid,)).fetchone()["config"])
# 校验：非法参数被拒
bad = []
for name, wm_cfg in (("位置 0", {"asset_id": wm_id, "position": 0}),
                     ("大小 99", {"asset_id": wm_id, "scale": 99}),
                     ("透明度 5", {"asset_id": wm_id, "opacity": 5})):
    try:
        make_task(wm_cfg, {})
        bad.append("no-error")
    except Exception as e:
        bad.append(str(getattr(e, "detail", e))[:40])
# 图片缺失降级：删文件后重跑
tf = db.LIBRARY_ROOT / assets.get_asset(db.connect(), wm_id)["path"]
tf.unlink()
tid2 = make_task({"asset_id": wm_id, "position": 5, "scale": 15, "opacity": 80}, {})
t2 = wait_done(tid2)
with db.connect() as conn:
    rows2 = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=?", (tid2,))]
print(json.dumps({
    "task": {"status": task["status"], "log": task["log"]},
    "results": [{"name": r["name"], "duration": r["duration"], "abs_path": r["abs_path"]} for r in rows],
    "cfg": cfg[0].get("watermark"), "cfg_cta": cfg[0].get("cta"),
    "bad": bad,
    "task2": {"status": t2["status"], "log": t2["log"]},
    "rows2": len(rows2),
}, ensure_ascii=False))
"""


def test_e2e(clips: dict[str, Path]) -> None:
    print("[端到端] 临时库真实任务：API 校验 → 水印/CTA 渲染 → 缺失降级")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-c2-e2e-"))
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_OUTPUT_DIR": str(tmp / "output"),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_CLIPS": json.dumps({k: str(v) for k, v in clips.items()
                                         if k in ("black", "wide", "wm", "cta")})}
        p = subprocess.run([sys.executable, "-c", E2E_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "端到端脚本执行", (p.stderr or p.stdout or "")[-600:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        check(d["task"]["status"] == "done", "任务完成", d["task"]["status"])
        check(len(d["results"]) == 1, "产出 1 条", str(len(d["results"])))
        res = d["results"][0]
        check(abs(res["duration"] - 3.0) < 0.2, "成片时长 = 2s 正片 + 1s CTA", str(res["duration"]))
        check(d["cfg"] == {"asset_id": d["cfg"]["asset_id"], "position": 9, "scale": 20,
                           "opacity": 100}, "config 水印归一正确", str(d["cfg"]))
        check(d["cfg_cta"] and abs(d["cfg_cta"]["seconds"] - 1) < 1e-6, "config CTA 归一正确",
              str(d["cfg_cta"]))
        log = d["task"]["log"]
        check("水印 9 号位" in log and "片尾 CTA 1s" in log, "日志标注水印与片尾", log[-160:].replace("\n", " | "))
        check(all("no-error" not in b for b in d["bad"]), "非法水印参数被拒绝", str(d["bad"]))
        check("水印图片文件不存在" in d["task2"]["log"] and "跳过水印" in d["task2"]["log"],
              "水印图片缺失 → 降级跳过并记日志", d["task2"]["log"][-140:].replace("\n", " | "))
        check(d["task2"]["status"] == "done" and d["rows2"] == 1, "缺失时仍正常出片")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("WAMX · C2 验收（水印 + 片尾 CTA）")
    clips = gen_clips()
    test_watermark_render(clips)
    test_cta_render(clips)
    test_assets_crud(clips)
    test_e2e(clips)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n结果：{passed}/{len(RESULTS)} 通过")
    for label in failed:
        print("  失败：", label)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

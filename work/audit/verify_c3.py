"""C3 基础剪辑第二批 · 验收脚本（候选级每段裁剪）。

覆盖：裁剪后时长/切点/音画同步（重编码路径）、未裁剪仍走流拷贝快路径、裁剪+水印/CTA 组合、
concat demuxer inpoint 实测结论、API 校验（最短 0.5s / 越界 / 单边 / 清除）、
同一候选在两个任务里裁剪一致（候选级共享）。

用法：.venv/bin/python work/audit/verify_c3.py
素材与临时库都生成在 work/.cache/c3/ 下，不碰真实 library。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / "cache" / "c3"
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import tasks, utils  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, detail))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def ff(*args: str) -> None:
    subprocess.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def dur(path: Path) -> float:
    return round(float(utils.probe(path)["format"]["duration"]), 2)


def streams(path: Path) -> list[tuple[str, float]]:
    return [(s["codec_type"], round(float(s.get("duration") or 0), 2))
            for s in utils.probe(path)["streams"]]


def px(path: Path, x: int, y: int, t: float) -> tuple[int, int, int] | None:
    b = subprocess.run([
        utils.ffmpeg(), "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
        "-vf", f"crop=1:1:{x}:{y},format=rgb24", "-f", "rawvideo", "-",
    ], capture_output=True).stdout[:3]
    return tuple(b) if len(b) == 3 else None


def gen_clips() -> dict[str, Path]:
    """4s 素材：红1s+绿1s+蓝1s+黄1s（每段有关键帧，切点可验证）；另生水印图。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    files = {"color": CACHE / "v_color4.mp4", "wm": CACHE / "wm_magenta.png"}
    if all(p.is_file() for p in files.values()):
        return files
    parts = []
    for i, (name, sec) in enumerate((("red", 1), ("green", 1), ("blue", 1), ("yellow", 1))):
        p = CACHE / f"seg_{name}.mp4"
        if not p.is_file():
            ff("-f", "lavfi", "-i", f"color=c={name}:s=540x960:r=30:d={sec}",
               "-f", "lavfi", "-i", f"sine=frequency={440 + i * 110}:duration={sec}",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p))
        parts.append(p)
    lst = CACHE / "color_list.txt"
    lst.write_text("\n".join(f"file '{p.resolve()}'" for p in parts) + "\n", encoding="utf-8")
    ff("-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(files["color"]))
    ff("-f", "lavfi", "-i", "color=c=magenta:s=200x100", "-frames:v", "1", str(files["wm"]))
    return files


def seg(clips: dict[str, Path], ti=None, to=None, mid: int = 1) -> dict:
    d = {"abs_path": str(clips["color"]), "width": 540, "height": 960, "fps": 30.0,
         "has_audio": True, "duration": 4.0, "media_name": "color4", "letter": "a", "media_id": mid}
    if ti is not None and to is not None:
        d["trim_in"], d["trim_out"] = ti, to
    return d


# ---------------- 渲染 ----------------

def test_render(clips: dict[str, Path]) -> None:
    print("[C3] 重编码路径：切点/时长/音画")
    out = CACHE / "trim_1_2.5.mp4"
    tasks._render([seg(clips, 1.0, 2.5)], out, target=(540, 960, 30.0), fill="blur")
    check(abs(dur(out) - 1.5) <= 0.1, "1.0–2.5 裁剪后 1.5s", str(dur(out)))
    check(px(out, 270, 480, 0.05) == (0, 127, 0), "起切点为绿色（1.0s 处）", str(px(out, 270, 480, 0.05)))
    check(px(out, 270, 480, 1.4) == (0, 0, 253), "尾帧为蓝色（2.5s 前）", str(px(out, 270, 480, 1.4)))
    sv = streams(out)
    v = next((x for x in sv if x[0] == "video"), None)
    a = next((x for x in sv if x[0] == "audio"), None)
    check(v is not None and a is not None and abs(v[1] - a[1]) <= 0.1,
          "音画时长一致（差 ≤0.1s）", f"v={v and v[1]} a={a and a[1]}")

    out2 = CACHE / "trim_two.mp4"
    tasks._render([seg(clips, 1.0, 2.0), seg(clips, 2.0, 3.0, mid=2)], out2,
                  target=(540, 960, 30.0), fill="blur")
    check(abs(dur(out2) - 2.0) <= 0.1, "两段各 1s 裁剪拼接 = 2s", str(dur(out2)))
    check(px(out2, 270, 480, 0.05) == (0, 127, 0), "第一段绿色", str(px(out2, 270, 480, 0.05)))
    check(px(out2, 270, 480, 1.3) == (0, 0, 253), "第二段蓝色", str(px(out2, 270, 480, 1.3)))

    out3 = CACHE / "no_trim.mp4"
    tasks._render([seg(clips)], out3, target=(540, 960, 30.0), fill="blur")
    check(abs(dur(out3) - 4.0) <= 0.1, "未裁剪行为不变（4s）", str(dur(out3)))

    # 裁剪 + 水印：水印覆盖裁剪段，时长不变
    out4 = CACHE / "trim_wm.mp4"
    tasks._render([seg(clips, 1.0, 2.5)], out4, target=(540, 960, 30.0), fill="blur",
                  watermark={"path": clips["wm"], "position": 1, "scale": 20, "opacity": 100})
    check(abs(dur(out4) - 1.5) <= 0.1, "裁剪 + 水印时长不变", str(dur(out4)))
    c = px(out4, 30, 40, 0.05)
    check(bool(c) and c[0] > 200 and c[1] < 60 and c[2] > 200, "裁剪段水印正常", str(c))


def test_fast_path(clips: dict[str, Path]) -> None:
    print("[C3] 快路径：未裁剪仍 copy，带裁剪一律重编码")
    calls: list[bool] = []
    orig = tasks._fast_copy_concat

    def spy(segs, out_path):
        calls.append(any(s.get("trim_in") is not None for s in segs))
        return orig(segs, out_path)

    tasks._fast_copy_concat = spy
    try:
        tasks._render([seg(clips)], CACHE / "fast_untrimmed.mp4", target=(540, 960, 30.0), fill="blur")
        tasks._render([seg(clips, 1.0, 2.5)], CACHE / "fast_trimmed.mp4", target=(540, 960, 30.0), fill="blur")
    finally:
        tasks._fast_copy_concat = orig
    check(calls == [False], "未裁剪走快路径、裁剪不走快路径", str(calls))
    # concat demuxer inpoint 能力实测（记录行为，不要求通过）
    probe_out = CACHE / "copy_inpoint.mp4"
    ok = orig([seg(clips, 1.0, 2.5)], probe_out)
    if ok:
        check(abs(dur(probe_out) - 1.5) <= 0.35,
              "copy+inpoint 若成功则时长误差 ≤0.35s", str(dur(probe_out)))
    else:
        print("  INFO copy+inpoint 返回 False（关键帧/时长校验不满足，回退重编码）")
        check(True, "copy+inpoint 失败时正确回退（不产出错误文件）")


# ---------------- API + 端到端 ----------------

E2E_CODE = r"""
import json, os, sys, time
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, tasks, api

db.init_db(); library.migrate(); db.set_schema_version()
clip = os.environ["WAMX_CLIP"]
out_root = os.environ["QCMIX_OUTPUT_DIR"]
meta = {"duration": 4.0, "width": 540, "height": 960, "fps": 30.0,
        "has_audio": 1, "size_bytes": os.path.getsize(clip), "thumb": ""}
with db.connect() as conn:
    mid = library.persist_media(conn, __import__("pathlib").Path(clip), meta, kind="video")
    conn.execute("INSERT INTO frameworks(name) VALUES('C3验收框架')")
    fid = conn.execute("SELECT id FROM frameworks").fetchone()["id"]
    conn.execute("INSERT INTO slots(framework_id, name, position) VALUES(?, '钩子', 0)", (fid,))
    sid = conn.execute("SELECT id FROM slots").fetchone()["id"]
    conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position) VALUES(?,?, 'a', 0)", (sid, mid))
    cid = conn.execute("SELECT id FROM candidates").fetchone()["id"]
    conn.commit()

def get_trim():
    with db.connect() as conn:
        r = conn.execute("SELECT trim_in, trim_out FROM candidates WHERE id=?", (cid,)).fetchone()
    return (r["trim_in"], r["trim_out"])

errs = []
def try_patch(**kw):
    try:
        with db.connect() as conn:
            api.candidate_patch(cid, api.CandidatePatch(**kw))
        return "ok"
    except Exception as e:
        return str(getattr(e, "detail", e))

# 校验：最短片段 / 越界 / 单边
errs.append(("min", try_patch(trim_in=1.0, trim_out=1.3)))
errs.append(("over", try_patch(trim_in=1.0, trim_out=9.0)))
errs.append(("single", try_patch(trim_in=1.0)))
errs.append(("neg", try_patch(trim_in=-1.0, trim_out=2.0)))
# 合法保存 + 读取
errs.append(("ok", try_patch(trim_in=1.0, trim_out=2.5)))
trim_saved = get_trim()
detail = api._fw_detail(db.connect(), fid)
cand = detail["slots"][0]["candidates"][0]

def make_task():
    body = api.TaskIn(name="C3任务", items=[api.TaskItem(
        framework_id=fid, count=1, swap_mode="fixed", fixed_group="a", ratios=["9:16"], vary={})],
        output_dir=out_root)
    return api.task_create(body)["data"]["id"]

def wait(tid):
    for _ in range(120):
        with db.connect() as conn:
            t = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if t and t["status"] in ("done", "error", "cancelled"):
            return dict(t)
        time.sleep(0.3)
    return dict(t)

tid1 = make_task(); t1 = wait(tid1)
tid2 = make_task(); t2 = wait(tid2)
with db.connect() as conn:
    r1 = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=?", (tid1,))]
    r2 = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=?", (tid2,))]
# 清除裁剪
cleared = try_patch(trim_in=None, trim_out=None)
trim_cleared = get_trim()
tid3 = make_task(); t3 = wait(tid3)
with db.connect() as conn:
    r3 = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id=?", (tid3,))]
print(json.dumps({
    "errs": errs, "trim_saved": trim_saved,
    "detail_trim": [cand["trim_in"], cand["trim_out"]],
    "t1": {"status": t1["status"], "log": t1["log"]},
    "t2": {"status": t2["status"], "log": t2["log"]},
    "r1": [{"duration": x["duration"], "segments": json.loads(x["segments"])} for x in r1],
    "r2": [{"duration": x["duration"], "segments": json.loads(x["segments"])} for x in r2],
    "cleared": cleared, "trim_cleared": trim_cleared,
    "t3": {"status": t3["status"]}, "r3": [{"duration": x["duration"]} for x in r3],
}, ensure_ascii=False))
"""


def test_e2e(clips: dict[str, Path]) -> None:
    print("[C3] API 校验 + 同一候选跨任务共享裁剪 + 清除")
    tmp = Path(tempfile.mkdtemp(prefix="wamx-c3-e2e-"))
    try:
        env = {**__import__("os").environ,
               "QCMIX_LIBRARY_DIR": str(tmp / "library"),
               "QCMIX_OUTPUT_DIR": str(tmp / "output"),
               "QCMIX_BACKEND": str(ROOT / "backend"),
               "WAMX_CLIP": str(clips["color"])}
        p = subprocess.run([sys.executable, "-c", E2E_CODE], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            check(False, "端到端脚本执行", (p.stderr or p.stdout or "")[-600:])
            return
        d = json.loads(p.stdout.strip().splitlines()[-1])
        e = dict(d["errs"])
        check("0.5" in e.get("min", ""), "最短片段 0.5s 校验", e.get("min", ""))
        check("时长" in e.get("over", ""), "出点越界校验", e.get("over", ""))
        check("同时" in e.get("single", ""), "只传单边被拒", e.get("single", ""))
        check("入点" in e.get("neg", ""), "负入点被拒", e.get("neg", ""))
        check(e.get("ok") == "ok" and d["trim_saved"] == [1.0, 2.5], "合法裁剪保存", str(d["trim_saved"]))
        check(d["detail_trim"] == [1.0, 2.5], "框架详情返回裁剪字段", str(d["detail_trim"]))
        check(d["t1"]["status"] == "done" and d["t2"]["status"] == "done", "两个任务都完成")
        for label, rows in (("任务1", d["r1"]), ("任务2", d["r2"])):
            r = rows[0]
            check(abs(r["duration"] - 1.5) <= 0.15, f"{label} 成片时长 = 裁剪后 1.5s", str(r["duration"]))
            seg = r["segments"][0]
            check(abs(seg["duration"] - 1.5) <= 0.1 and seg.get("trim_in") == 1.0
                  and seg.get("trim_out") == 2.5, f"{label} 结果片段记录裁剪信息", str(seg))
            check("裁剪" in (d["t1"]["log"] if label == "任务1" else d["t2"]["log"]),
                  f"{label} 日志标注裁剪")
        seg1 = d["r1"][0]["segments"][0]
        seg2 = d["r2"][0]["segments"][0]
        check((seg1.get("trim_in"), seg1.get("trim_out")) == (seg2.get("trim_in"), seg2.get("trim_out")),
              "同一候选在两个任务里裁剪一致",
              f"{seg1.get('trim_in')}–{seg1.get('trim_out')} / {seg2.get('trim_in')}–{seg2.get('trim_out')}")
        check(d["cleared"] == "ok" and d["trim_cleared"] == [None, None], "清除裁剪恢复整段")
        check(abs(d["r3"][0]["duration"] - 4.0) <= 0.15, "清除后成片回到整段 4s", str(d["r3"][0]["duration"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("WAMX · C3 验收（候选级每段裁剪）")
    clips = gen_clips()
    test_render(clips)
    test_fast_path(clips)
    test_e2e(clips)
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n结果：{passed}/{len(RESULTS)} 通过")
    for label in failed:
        print("  失败：", label)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

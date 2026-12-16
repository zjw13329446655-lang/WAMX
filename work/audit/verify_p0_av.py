"""P0-A3 · 音画正确性 · 验收脚本。

覆盖（ffmpeg 现场生成小样，临时库/临时输出，不碰真实 library/）：
1) 有音/无音混拼：无音在前、有音在后（及反序）→ 必须重编码，成片有 AAC 且后半段真有声；
2) 全一致素材仍走流拷贝快路径（返回 copy + 日志标记），成片有 AAC、时长对；
3) 慢放 0.94 + 水印：有水印/无水印帧数差 ≤1，时长一致，水印像素确实落在画面上；
4) 慢放 + BGM：BGM 不提前结束（最后 0.1s 仍有声），音轨时长 ≈ 成片时长；
5) 落库前媒体自检：应有音轨缺失 / 时长不符 → 抛错（坏片删掉、不落库）；
6) run_task 集成：自检失败 → 任务 error + failed=1 + 无成片残留；
   混音轨任务 → done + 成片 AAC；全一致任务 → 日志标记「流拷贝」。

用法：.venv/bin/python work/audit/verify_p0_av.py
缓存：work/.cache/p0-av/（成功后删除）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache" / "p0-av"
BACKEND = ROOT / "backend"
PY = sys.executable
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), label, str(detail)))
    print(("  PASS " if ok else "  FAIL ") + label + (f"  [{detail}]" if detail else ""))


def ffmpeg(*args: str) -> None:
    subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def probe(path: Path) -> dict:
    r = subprocess.run(
        [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(r.stdout)


def streams(path: Path) -> tuple[dict | None, dict | None]:
    info = probe(path)
    ss = info.get("streams") or []
    return (next((s for s in ss if s.get("codec_type") == "video"), None),
            next((s for s in ss if s.get("codec_type") == "audio"), None))


def dur(path: Path) -> float:
    return float((probe(path).get("format") or {}).get("duration") or 0)


def frame_count(path: Path) -> int:
    r = subprocess.run(
        [FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return -1


def pixel(path: Path, t: float, x: int, y: int) -> tuple[int, int, int]:
    r = subprocess.run(
        [FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
         "-vf", f"format=rgb24,crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    )
    b = r.stdout[-3:]
    return (b[0], b[1], b[2]) if len(b) == 3 else (-1, -1, -1)


def mean_volume(path: Path, start: float, length: float) -> float:
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
         "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    for line in r.stderr.splitlines():
        if "mean_volume:" in line:
            try:
                return float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except ValueError:
                pass
    return -999.0


def make_video(path: Path, w: int, h: int, seconds: float, audio: bool,
               pattern: str = "testsrc") -> None:
    sep = ":" if pattern.startswith("color=") else "="
    cmd = ["-f", "lavfi", "-i", f"{pattern}{sep}size={w}x{h}:rate=25:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
            str(path)]
    ffmpeg(*cmd)


def seg(path: Path, w: int, h: int, duration: float, has_audio: bool, mid: int = 1) -> dict:
    return {
        "abs_path": str(path), "has_audio": 1 if has_audio else 0,
        "duration": float(duration), "width": w, "height": h, "fps": 25.0,
        "media_id": mid, "slot": "槽1", "letter": "a", "media_name": path.stem,
    }


# ---------------- run_task 集成（子进程，独立临时库） ----------------

RUN_BOOT = r"""
import json, os, sys
sys.path.insert(0, os.environ["QCMIX_BACKEND"])
from qcmix import db, library, tasks
db.init_db(); library.migrate(); db.set_schema_version()
spec = json.loads(os.environ["P0AV_SPEC"])
conn = db.connect()
mids = []
for m in spec["media"]:
    cur = conn.execute(
        "INSERT INTO media(name, abs_path, kind, duration, width, height, fps, has_audio, "
        "size_bytes, ratio, status) VALUES (?, ?, 'video', ?, ?, ?, 25, ?, ?, '9:16', 'ok')",
        (m["name"], m["path"], m["duration"], m["width"], m["height"],
         1 if m["audio"] else 0, os.path.getsize(m["path"])),
    )
    mids.append(cur.lastrowid)
fw = conn.execute("INSERT INTO frameworks(name) VALUES ('P0AV')").lastrowid
pos = 0
for si, slot in enumerate(spec["slots"]):
    sid = conn.execute("INSERT INTO slots(framework_id, name, position) VALUES (?, ?, ?)",
                       (fw, "槽%d" % (si + 1), si)).lastrowid
    for mi, letter in slot:
        conn.execute("INSERT INTO candidates(slot_id, media_id, letter, position) VALUES (?, ?, ?, ?)",
                     (sid, mids[mi], letter, pos))
        pos += 1
config = [{"framework_id": fw, "count": spec["count"], "swap_mode": "fixed", "fixed_group": "a",
           "ratios": ["9:16"], "vary": {}, "name_tpl": "", "audio_norm": False,
           "fill": "black", "cover_mode": "first", "cover_sec": 0.0,
           "watermark": {}, "cta": {}, "allow_mixed_ratio": False}]
cur = conn.execute(
    "INSERT INTO tasks(name, config, status, total, planned) VALUES ('P0AV', ?, 'pending', ?, ?)",
    (json.dumps(config, ensure_ascii=False), spec["count"], spec["count"]),
)
tid = cur.lastrowid
conn.commit()
if spec.get("fail_check"):
    def _boom(*a, **k):
        raise RuntimeError("模拟成片自检失败")
    tasks._verify_output = _boom
tasks.run_task(tid)
row = dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())
res = [dict(r) for r in conn.execute("SELECT * FROM results WHERE task_id = ?", (tid,)).fetchall()]
conn.close()
print("JSON:" + json.dumps({"task": row, "results": res}, ensure_ascii=False))
"""


def run_task_case(name: str, media: list[dict], slots: list[list[tuple[int, str]]],
                  count: int, fail_check: bool = False) -> dict:
    lib = CACHE / f"lib_{name}"
    out = CACHE / f"out_{name}"
    shutil.rmtree(lib, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    lib.mkdir(parents=True)
    out.mkdir(parents=True)
    env = dict(os.environ, QCMIX_LIBRARY_DIR=str(lib), QCMIX_DATA_ROOT=str(lib / ".." / "data"),
               QCMIX_OUTPUT_DIR=str(out), QCMIX_BACKEND=str(BACKEND),
               P0AV_SPEC=json.dumps({"media": media, "slots": slots, "count": count,
                                     "fail_check": fail_check}, ensure_ascii=False))
    r = subprocess.run([PY, "-c", RUN_BOOT], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit(f"[{name}] run_task 子进程失败：\n{r.stderr[-2000:]}")
    for line in r.stdout.splitlines():
        if line.startswith("JSON:"):
            data = json.loads(line[5:])
            data["out_dir"] = str(out)
            return data
    raise SystemExit(f"[{name}] 无 JSON 输出：\n{r.stdout[-1000:]}")


def main() -> int:
    global FFMPEG, FFPROBE
    print("== P0-A3 音画正确性 ==")
    shutil.rmtree(CACHE, ignore_errors=True)
    (CACHE / "src").mkdir(parents=True)
    (CACHE / "runtime").mkdir(parents=True)

    os.environ["QCMIX_LIBRARY_DIR"] = str(CACHE / "runtime" / "library")
    os.environ["QCMIX_DATA_ROOT"] = str(CACHE / "runtime" / "data")
    os.environ["QCMIX_OUTPUT_DIR"] = str(CACHE / "runtime" / "out")
    sys.path.insert(0, str(BACKEND))
    from qcmix import tasks, utils  # noqa: E402

    FFMPEG, FFPROBE = utils.ffmpeg(), utils.ffprobe()
    src = CACHE / "src"

    # ---- 素材 ----
    audio6 = src / "有音6s.mp4"
    silent6 = src / "无音6s.mp4"
    make_video(audio6, 720, 1280, 6.0, True)
    make_video(silent6, 720, 1280, 6.0, False)
    gray2 = src / "灰2s无音.mp4"
    make_video(gray2, 180, 320, 2.0, False, pattern="color=c=0x202020")
    gray2a = src / "灰2s有音.mp4"
    make_video(gray2a, 180, 320, 2.0, True, pattern="color=c=0x202020")
    wm = src / "水印.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=48x48:d=1", "-frames:v", "1", str(wm))
    bgm = src / "短BGM.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:duration=0.5",
           "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(bgm))

    # ---- 1) 流拷贝快路径：全一致 + 有音 ----
    print("\n[1] 全一致素材：流拷贝快路径 + 有 AAC")
    out1 = CACHE / "fast_copy.mp4"
    mode = tasks._render([seg(audio6, 720, 1280, 6.0, True),
                          seg(audio6, 720, 1280, 6.0, True, 2)],
                         out1, target=(720, 1280, 25.0), fill="black")
    v, a = streams(out1)
    check(mode == "copy", "全一致仍走流拷贝快路径", mode)
    check(a is not None and a.get("codec_name") == "aac", "快路径成片有 AAC 音轨", a and a.get("codec_name"))
    check(abs(dur(out1) - 12.0) <= 0.35, "快路径时长 ≈ 12s", f"{dur(out1):.2f}")

    # ---- 2) 有音/无音混拼：必须重编码且后半段有声 ----
    print("\n[2] 有音/无音混拼（无音在前 / 有音在前）")
    out2 = CACHE / "mixed_silent_first.mp4"
    mode2 = tasks._render([seg(silent6, 720, 1280, 6.0, False),
                           seg(audio6, 720, 1280, 6.0, True, 2)],
                          out2, target=(720, 1280, 25.0), fill="black")
    v2, a2 = streams(out2)
    check(mode2 == "reencode", "无音在前 → 禁用流拷贝、走重编码", mode2)
    check(a2 is not None and a2.get("codec_name") == "aac", "混拼成片有 AAC 音轨",
          a2 and a2.get("codec_name"))
    check(abs(dur(out2) - 12.0) <= 0.35, "混拼时长 ≈ 12s", f"{dur(out2):.2f}")
    check(mean_volume(out2, 6.3, 5.0) > -45, "后半段（原无音段之后）真有声音",
          f"{mean_volume(out2, 6.3, 5.0):.1f} dB")

    out3 = CACHE / "mixed_audio_first.mp4"
    mode3 = tasks._render([seg(audio6, 720, 1280, 6.0, True),
                           seg(silent6, 720, 1280, 6.0, False, 2)],
                          out3, target=(720, 1280, 25.0), fill="black")
    v3, a3 = streams(out3)
    check(mode3 == "reencode", "有音在前 → 同样重编码（补静音轨）", mode3)
    check(a3 is not None and a3.get("codec_name") == "aac", "反序成片有 AAC 音轨",
          a3 and a3.get("codec_name"))
    check(abs(dur(out3) - 12.0) <= 0.35, "反序时长 ≈ 12s", f"{dur(out3):.2f}")
    check(mean_volume(out3, 0.3, 5.0) > -45, "前半段（原音轨）仍有声音",
          f"{mean_volume(out3, 0.3, 5.0):.1f} dB")

    # ---- 3) 慢放 + 水印：帧数差 ≤1 ----
    print("\n[3] 慢放 0.94 + 水印：不截画面")
    vset = "setpts=PTS/0.94"
    aset = "atempo=0.94"
    out4 = CACHE / "slow_plain.mp4"
    tasks._render([seg(gray2, 180, 320, 2.0, False)], out4,
                  vf_chain=vset, af_chain=aset, target=(180, 320, 25.0),
                  fill="black", speed=0.94)
    out5 = CACHE / "slow_wm.mp4"
    tasks._render([seg(gray2, 180, 320, 2.0, False)], out5,
                  vf_chain=vset, af_chain=aset, target=(180, 320, 25.0),
                  fill="black", speed=0.94,
                  watermark={"path": wm, "position": 5, "scale": 20, "opacity": 100})
    f4, f5 = frame_count(out4), frame_count(out5)
    check(f4 > 0 and abs(f5 - f4) <= 1, "有水印/无水印帧数差 ≤1 帧", f"plain={f4} wm={f5}")
    check(abs(dur(out5) - dur(out4)) <= 0.05, "水印不改变成片时长",
          f"{dur(out4):.3f} → {dur(out5):.3f}")
    px = pixel(out5, 1.0, 90, 160)
    check(px[0] > 180 and px[1] < 90 and px[2] < 90, "水印像素在画面中心（红色）", str(px))

    # ---- 4) 慢放 + BGM：不提前结束 ----
    print("\n[4] 慢放 + BGM：BGM 覆盖整条成片")
    out6 = CACHE / "slow_bgm.mp4"
    tasks._render([seg(gray2, 180, 320, 2.0, False)], out6,
                  vf_chain=vset, af_chain=aset, target=(180, 320, 25.0),
                  fill="black", speed=0.94,
                  bgm={"path": bgm, "volume": 1.0, "loop": True,
                       "fade_in": 0.0, "fade_out": 0.0, "clips": []})
    expected6 = 2.0 / 0.94
    v6, a6 = streams(out6)
    check(a6 is not None, "BGM 成片有音轨", a6 and a6.get("codec_name"))
    check(abs(dur(out6) - expected6) <= 0.15, "BGM 成片时长 ≈ 变速后时长",
          f"{dur(out6):.3f} vs {expected6:.3f}")
    tail = mean_volume(out6, max(0.0, dur(out6) - 0.08), 0.08)
    check(tail > -45, "最后 0.1s 仍有 BGM（没有提前断）", f"{tail:.1f} dB")

    # 样片音频时间戳约 11.78s 处有空洞。变速时若丢掉这段时间，音轨会短约 0.4 秒。
    source = ROOT / "samples" / "sample_source.mp4"
    length = dur(source)
    vf, af, speed = next(result for seed in range(100)
                         if (result := tasks._build_vary({"speed": "std"}, seed, 180, 320))[2] == .96)
    gap = CACHE / "slow_gap.mp4"
    tasks._render([seg(source, 720, 1280, length, True)], gap, vf_chain=vf, af_chain=af,
                  target=(180, 320, 25.0), speed=speed)
    tasks._verify_output(gap, expected_dur=length / speed, width=180, height=320,
                         fps=25.0, expect_audio=True)
    check(abs(float(streams(gap)[1]["duration"]) - length / speed) <= .30,
          "音频时间戳有空洞时，变速仍保持原时间轴")

    # ---- 5) 落库前媒体自检 ----
    print("\n[5] 落库前媒体自检（坏片拦截）")
    try:
        tasks._verify_output(silent6, expected_dur=6.0, width=720, height=1280,
                             fps=25.0, expect_audio=True)
        miss_audio_raised = False
    except RuntimeError as e:
        miss_audio_raised = "音轨" in str(e)
    check(miss_audio_raised, "应有音轨但没有 → 抛错", "")

    try:
        tasks._verify_output(out1, expected_dur=20.0, width=720, height=1280,
                             fps=25.0, expect_audio=True)
        bad_dur_raised = False
    except RuntimeError as e:
        bad_dur_raised = "时长" in str(e)
    check(bad_dur_raised, "时长不符 → 抛错", "")

    try:
        tasks._verify_output(out1, expected_dur=12.0, width=720, height=1280,
                             fps=25.0, expect_audio=True)
        check(True, "正常成片自检通过")
    except RuntimeError as e:
        check(False, "正常成片自检通过", str(e))

    # ---- 6) run_task 集成 ----
    print("\n[6] run_task 集成：自检失败 / 混音轨 / 全一致")
    media = [
        {"name": "无音", "path": str(silent6), "duration": 6.0, "width": 720, "height": 1280,
         "audio": False},
        {"name": "有音", "path": str(audio6), "duration": 6.0, "width": 720, "height": 1280,
         "audio": True},
    ]
    fail = run_task_case("selfcheck", media, [[(0, "a")]], 1, fail_check=True)
    t = fail["task"]
    check(t["status"] == "error", "自检失败 → 任务 error", t["status"])
    check(int(t.get("failed") or 0) == 1, "failed 计数 = 1", t.get("failed"))
    check(not fail["results"], "坏片不落 results", len(fail["results"]))
    leftovers = list(Path(fail["out_dir"]).rglob("*.mp4"))
    check(not leftovers, "坏片文件已删除，不留成片目录", [p.name for p in leftovers])
    check("[失败]" in (t.get("log") or "") and "自检失败" in (t.get("log") or ""),
          "日志写明自检失败原因", (t.get("log") or "").splitlines()[-2:])

    mixed = run_task_case("mixed", media, [[(0, "a")], [(1, "a")]], 1)
    t2 = mixed["task"]
    check(t2["status"] == "done", "混音轨任务 done", t2["status"])
    check(len(mixed["results"]) == 1, "产出 1 条", len(mixed["results"]))
    if mixed["results"]:
        rp = Path(mixed["results"][0]["abs_path"])
        rv, ra = streams(rp)
        check(ra is not None and ra.get("codec_name") == "aac", "混音轨成片有 AAC",
              ra and ra.get("codec_name"))
        check(abs(dur(rp) - 12.0) <= 0.35, "混音轨成片时长 ≈ 12s", f"{dur(rp):.2f}")
        check(mean_volume(rp, 6.3, 5.0) > -45, "混音轨成片后半段有声",
              f"{mean_volume(rp, 6.3, 5.0):.1f} dB")

    uniform = run_task_case("uniform", media, [[(1, "a")], [(1, "a")]], 1)
    t3 = uniform["task"]
    check(t3["status"] == "done", "全一致任务 done", t3["status"])
    check("流拷贝" in (t3.get("log") or ""), "日志标记「流拷贝」", (t3.get("log") or "").splitlines()[-1:])
    if uniform["results"]:
        rp3 = Path(uniform["results"][0]["abs_path"])
        _v, ra3 = streams(rp3)
        check(ra3 is not None and ra3.get("codec_name") == "aac", "全一致成片有 AAC",
              ra3 and ra3.get("codec_name"))

    failed = [r for r in RESULTS if not r[0]]
    print(f"\n== P0-A3 结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过 ==")
    if failed:
        print("失败项：")
        for _ok, label, detail in failed:
            print(f"  - {label}  [{detail}]")
        print(f"缓存保留在：{CACHE}")
        return 1
    shutil.rmtree(CACHE, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)

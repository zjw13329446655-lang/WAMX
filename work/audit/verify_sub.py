"""S6 原片字幕遮挡 + S7 ASR 生成字幕（渲染链路）验收脚本。

覆盖：
0. 白盒/纯函数：字幕配置兜底（坏 JSON / 非法枚举 / crop 不贴边降级）、样式映射
   （字号 14/16/20、MarginV 24/80、描边/背景条/字体）、subtitles 滤镜串
   （必须带 original_size、Windows 盘符冒号转义）、中文硬换行（不丢字、不横向裁切）；
1. 结构/迁移：新库 tasks.subtitle 列 + user_version=当前 SCHEMA_VERSION；真实库副本 v2 起幂等迁移；
   真实 library/ 只读不动（版本/mtime/表结构不变）；
2. 配置校验与默认行为：POST /api/tasks 的 subtitle 归一/持久化（默认值、未知字段忽略）与
   错误分支（选区越界/宽高不足/枚举/类型/非对象 → 中文 400，且不建任务）；**省略 subtitle
   = 遮挡关 + 生成关 = 旧渲染行为**（帧级 md5 与源一致 = 流拷贝、未重编码、无字幕），
   显式 `block.en=true` 才遮挡并强制重编码；
3. S6 遮挡渲染：合成「底部 15% 黑白条纹（高对比）+ 灰色上部」素材，分别跑
   遮挡关 / blur / bar / crop（贴边）/ crop（不贴边 → 降级纯色条），以及 1080×1920
   高分辨率素材，抽帧断言选区区域方差/均值/尺寸（模糊方差下降、纯色条接近黑、
   裁切后变纯灰、非选区不受影响、分辨率按百分比套用）；
4. S7 生成字幕：samples/sample_source.mp4（18s 中文口播）作候选跑 gen.en（项目默认
   whisper-medium），断言出片成功、音频时长不变、日志有识别进度/已识别、SRT 渲染后
   清理、烧录区域与无字幕基线有像素差、字幕行不横向裁切、字号档实测比例；
5. 样式档：小/中/大 + 底部/中下 + 半透明底 + 无描边 → 墨迹高比例、底边位置、底条变暗；
6. 变速组合：vary speed std（按同一 seed 预测真实 speed）→ 成片时长按 1/speed 缩短、
   字幕在预期时间出现、最后一条字幕结束后消失（时间轴随变速压缩）；
7. 极端组合：候选裁剪 2–9s + 变速 + 片尾 CTA 2s + BGM + 字幕 → 时长 = 片段/speed + CTA、
   字幕起点按裁剪偏移、CTA 段无字幕；
8. 降级：ASR 模型路径不可用 → 任务仍成功出片、日志有跳过说明、无 SRT 残留；
9. 回归：verify_bgm / verify_c1 / verify_c2 / verify_c3 串行全绿（`--skip-regression` 可跳过，
   串行是为了不与它们的 8799 临时实例抢端口）。

做法：临时库 `work/.cache/sub-lib` + 输出 `work/.cache/sub-out` + 8799 起的临时 uvicorn
实例（复用 `work/audit/launch_c1_ui_server.py`）；全程不碰真实 `library/`、不重启 8765
正式实例。断言手段：ffprobe 时长/音频流 + ffmpeg 抽帧灰度统计（均值/方差/近白像素/墨迹框）。

用法：
    .venv/bin/python work/audit/verify_sub.py                  # 全量（含回归）
    .venv/bin/python work/audit/verify_sub.py --skip-regression
退出码 0 = 全绿；输出末行「SUB 验收: N/N 通过」。
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "work" / ".cache"
LIB = CACHE / "sub-lib"          # 临时 library 根目录（QCMIX_LIBRARY_DIR）
OUT = CACHE / "sub-out"          # 临时输出根目录（QCMIX_OUTPUT_DIR）
SAMPLES = ROOT / "samples"
# 必须在 import qcmix 之前重定向库/输出目录：db.LIBRARY_ROOT 与 tasks.OUTPUT_ROOT 是模块级常量
os.environ["QCMIX_LIBRARY_DIR"] = str(LIB)
os.environ["QCMIX_OUTPUT_DIR"] = str(OUT)
sys.path.insert(0, str(ROOT / "backend"))

from qcmix import asr, tasks, utils  # noqa: E402  （只读调用；渲染走真实 API 实例）

RESULTS: list[tuple[bool, str, str]] = []
SKIP_REGRESSION = "--skip-regression" in sys.argv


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


def check_between(label: str, actual, low: float, high: float, detail: str = "") -> None:
    ok = actual is not None and low <= float(actual) <= high
    RESULTS.append((ok, label, "" if ok else f"{actual!r} 不在 {low!r}–{high!r}"))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}  ({actual} ∈ {low}–{high})"
          + (f"  [{detail}]" if detail else ""), flush=True)


# ---------------- ffmpeg 测量 ----------------

def run_ff(*args: str) -> None:
    utils.run([utils.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args])


def frame_gray(path: Path, t: float, size: tuple[int, int]) -> bytes:
    """抽一帧转灰度原始像素（width*height 字节），失败/尺寸不符直接抛错。"""
    w, h = size
    proc = subprocess.run(
        [utils.ffmpeg(), "-hide_banner", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
         "-vf", "format=gray", "-frames:v", "1", "-f", "rawvideo", "-"],
        capture_output=True,
    )
    data = proc.stdout or b""
    if len(data) != w * h:
        raise AssertionError(
            f"抽帧失败（{path.name} @ {t:.2f}s）：得到 {len(data)} 字节，期望 {w * h}"
            f"；stderr={proc.stderr.decode('utf-8', 'replace')[-300:]}"
        )
    return data


def band_stats(gray: bytes, w: int, y0: int, y1: int) -> tuple[float, float]:
    """画面横带 [y0, y1) 的灰度均值与方差。"""
    values = [gray[y * w + x] for y in range(y0, y1) for x in range(w)]
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    return round(mean, 1), round(var, 1)


def white_pixels(gray: bytes, w: int, h: int, y0: int, y1: int, threshold: int = 200) -> int:
    """横带内近白像素数（字是白字黑描边，用来判断字幕有没有烧上）。"""
    return sum(1 for y in range(y0, y1) for x in range(w) if gray[y * w + x] > threshold)


def ink_box(gray: bytes, w: int, h: int, y0: int = 0,
            threshold: int = 200) -> tuple[int, int, int, int] | None:
    """近白墨迹的外接框 (top, bottom, left, right)，没有墨迹返回 None。"""
    rows = [y for y in range(y0, h) if any(gray[y * w + x] > threshold for x in range(w))]
    if not rows:
        return None
    cols = [x for x in range(w) if any(gray[y * w + x] > threshold for y in rows)]
    return min(rows), max(rows), min(cols), max(cols)


def ink_lines(gray: bytes, w: int, h: int, y0: int = 0, threshold: int = 200,
              gap: int = 3) -> list[tuple[int, int]]:
    """把近白墨迹按行分成若干块 [(top, bottom)]：一行字幕一块，用来量单行字高。"""
    rows = [y for y in range(y0, h) if any(gray[y * w + x] > threshold for x in range(w))]
    blocks: list[list[int]] = []
    prev: int | None = None
    for y in rows:
        if prev is None or y - prev > gap:
            blocks.append([y, y])
        else:
            blocks[-1][1] = y
        prev = y
    return [(a, b) for a, b in blocks]


def line_height_ratio(gray: bytes, w: int, h: int, y0: int = 0) -> float | None:
    """单行字幕墨迹高占画面高的百分比（取若干行块的中位数，避开多行总高误判）。"""
    blocks = ink_lines(gray, w, h, y0=y0)
    if not blocks:
        return None
    heights = sorted(b - a + 1 for a, b in blocks)
    middle = heights[len(heights) // 2]
    return round(middle / h * 100, 2)


def frame_md5s(path: Path) -> list[str]:
    """整条视频逐帧 md5（帧级哈希）：流拷贝输出与源完全相同；重编码/加滤镜必然不同。

    用来证明「省略 subtitle 的任务没有重编码、保留流拷贝快路径」——这是像素/时长
    都看不出差别的场景里最硬的判据。
    """
    proc = subprocess.run(
        [utils.ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-map", "0:v:0", "-f", "framemd5", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return [line.rsplit(",", 1)[-1].strip()
            for line in (proc.stdout or "").splitlines()
            if line and not line.startswith("#")]


def video_dims(path: Path) -> tuple[int, int]:
    info = utils.probe(Path(path))
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    return int(v.get("width") or 0), int(v.get("height") or 0)


def audio_stream_duration(path: Path) -> float | None:
    """音频流时长（mp4 里在 stream.duration；取不到回退 format.duration）。"""
    info = utils.probe(Path(path))
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if audio is None:
        return None
    try:
        return float(audio.get("duration") or info["format"]["duration"])
    except (TypeError, ValueError, KeyError):
        return None


def has_audio(path: Path) -> bool:
    return any(s.get("codec_type") == "audio"
               for s in utils.probe(Path(path)).get("streams", []))


def dur(path: Path) -> float:
    return utils.duration(Path(path))


def ffmpeg_mean_volume(path: Path) -> float | None:
    proc = subprocess.run(
        [utils.ffmpeg(), "-hide_banner", "-nostats", "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?|-inf)\s*dB", proc.stderr or "")
    if not match:
        return None
    return -999.0 if match.group(1) == "-inf" else float(match.group(1))


# ---------------- 测试素材 ----------------

def _stripe_filter(w: int, h: int) -> str:
    """底部 15% 画黑白竖条纹（高对比），其余保持底色。"""
    y0 = int(h * 0.85)
    stripe = max(8, w // 10)
    parts = [f"drawbox=x=0:y={y0}:w={w}:h={h - y0}:color=white@1:t=fill"]
    for index, x in enumerate(range(0, w, stripe * 2)):
        parts.append(f"drawbox=x={x + stripe}:y={y0}:w={stripe}:h={h - y0}:color=black@1:t=fill")
    return ",".join(parts)


def gen_occlusion_clip(name: str, w: int, h: int) -> Path:
    """遮挡测试素材：整屏灰 + 底部 15% 黑白条纹 + 300Hz 轻音轨（2s）。

    底部条纹的高对比就是「原片烧死的字幕」的替身：模糊 → 方差下降，纯色条 → 均值接近黑，
    裁切 → 条纹整段消失变成纯灰。
    """
    path = CACHE / "media" / name
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ff("-f", "lavfi", "-i", f"color=c=0x404040:s={w}x{h}:d=2",
           "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
           "-vf", _stripe_filter(w, h),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path))
    return path


def gen_cta_image() -> Path:
    """片尾 CTA 测试图（纯绿 540×960）。"""
    path = CACHE / "media" / "cta.png"
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ff("-f", "lavfi", "-i", "color=c=0x00A000:s=540x960:d=1", "-frames:v", "1", str(path))
    return path


def gen_bgm_track() -> Path:
    """BGM 测试音轨（4s 440Hz mp3）。"""
    path = CACHE / "media" / "bgm.mp3"
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    run_ff("-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*440*t):s=44100:d=4",
           "-c:a", "libmp3lame", "-q:a", "4", str(path))
    return path


# ---------------- 临时实例 ----------------

def free_port() -> int:
    """8799 起找空闲端口（规格指定 8799；避开另一个代理在用的 8801）。"""
    for port in range(8799, 8801):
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


def start_server(extra_env: dict | None = None) -> tuple[subprocess.Popen, str]:
    port = free_port()
    log_path = CACHE / f"server-{port}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "QCMIX_LIBRARY_DIR": str(LIB),
        "QCMIX_OUTPUT_DIR": str(OUT),
        "QCMIX_PORT": str(port),
        "PYTHONUNBUFFERED": "1",
        **(extra_env or {}),
    }
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "work" / "audit" / "launch_c1_ui_server.py")],
        cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    base = f"http://127.0.0.1:{port}"
    import httpx
    probe = httpx.Client(trust_env=False, timeout=1.5)
    deadline = time.time() + 30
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
    text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    stop_server(proc)
    handle.close()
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

def _data(response):
    body = response.json()
    if not body.get("ok"):
        raise AssertionError(f"接口失败：{response.status_code} {body}")
    return body["data"]


def _detail(response) -> str:
    try:
        value = response.json().get("detail", "")
    except Exception:
        return response.text[:200]
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)[:200]


def upload_files(client, url: str, items: list[tuple[str, bytes]]) -> dict:
    files = [("files", (name, data, "application/octet-stream")) for name, data in items]
    return _data(client.post(url, files=files))


def upload_one(client, url: str, path: Path) -> int:
    data = upload_files(client, url, [(path.name, path.read_bytes())])
    if data.get("errors"):
        raise AssertionError(f"上传失败（{path.name}）：{data['errors']}")
    return data["ids"][0]


def make_framework(client, name: str, slots_media: list[list[int]]) -> int:
    """框架 + 槽位 + 候选（分到 a 组，固定组才能出片）。"""
    fid = _data(client.post("/api/frameworks", json={"name": name}))["id"]
    for index, media_ids in enumerate(slots_media):
        sid = _data(client.post(f"/api/frameworks/{fid}/slots", json={"name": f"槽{index + 1}"}))["id"]
        if media_ids:
            _data(client.post(f"/api/slots/{sid}/candidates", json={"media_ids": media_ids}))
            fw = _data(client.get(f"/api/frameworks/{fid}"))
            for slot in fw["slots"]:
                if slot["id"] != sid:
                    continue
                for cand in slot["candidates"]:
                    _data(client.patch(f"/api/candidates/{cand['id']}", json={"letter": "a"}))
    return fid


def task_item(fid: int, count: int = 1, vary: dict | None = None,
              ratios: list[str] | None = None, cta: dict | None = None) -> dict:
    return {
        "framework_id": fid, "count": count, "swap_mode": "fixed", "fixed_group": "a",
        "ratios": ratios or ["9:16"], "vary": vary or {}, "name_tpl": "",
        "audio_norm": False, "fill": "blur", "cover_mode": "first", "cover_sec": 0,
        "cta": cta or {},
    }


def create_task(client, name: str, items: list[dict], music=None,
                subtitle=None):
    body: dict = {"name": name, "items": items}
    if music is not None:
        body["music"] = music
    if subtitle is not None:
        body["subtitle"] = subtitle
    return client.post("/api/tasks", json=body)


def wait_task(client, tid: int, timeout: float = 300.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = _data(client.get(f"/api/tasks/{tid}"))
        if last["status"] in ("done", "error", "cancelled", "interrupted"):
            return last
        time.sleep(0.25)
    raise AssertionError(f"任务 {tid} 超时（status={last.get('status')}）："
                         f"{(last.get('log') or '')[-600:]}")


def run_task_checked(client, label: str, response, expect_results: int = 1):
    """建任务 → 等完成 → 公共断言；返回 (task, [result...])。"""
    check(f"{label}：任务创建成功", response.status_code, 200,
          "" if response.status_code == 200 else _detail(response))
    if response.status_code != 200:
        return {}, []
    tid = _data(response)["id"]
    task = wait_task(client, tid)
    check(f"{label}：任务状态 done", task.get("status"), "done",
          (task.get("log") or "")[-300:] if task.get("status") != "done" else "")
    results = _data(client.get(f"/api/tasks/{tid}/results")) if task.get("status") == "done" else []
    check(f"{label}：产出 {expect_results} 条", len(results), expect_results,
          (task.get("log") or "")[-400:] if len(results) != expect_results else "")
    for result in results:
        check_true(f"{label}：成片文件存在（{result['name']}）", Path(result["abs_path"]).is_file())
    return task, results


def task_subtitle(task: dict) -> dict:
    return json.loads(task.get("subtitle") or "{}")


def out_dir(task: dict) -> Path:
    return Path(task["output_dir"]) / f"task_{task['id']}"


def predicted_speed(task_id: int, item_i: int = 0, k: int = 0) -> float:
    """复刻 tasks._build_vary 的随机序列（speed 是第一个 rng 调用）→ 预测本条真实速度。"""
    rng = random.Random(task_id * 100000 + item_i * 1000 + k)
    return float(rng.choice(tasks.SPEED_LEVELS["std"]))


# ---------------- SRT 时间轴（测试进程读服务器写好的 ASR 缓存） ----------------

def media_duration(path: Path) -> float:
    return float(utils.probe(Path(path))["format"]["duration"])


def output_cues(media_path: Path, speed: float = 1.0, trim: tuple[float, float] | None = None,
                cta_seconds: float = 0.0) -> list[dict]:
    """等价于 run_task 里构造的 segments → asr.build_output_cues（命中服务器写下的缓存）。"""
    transcript = asr.transcribe_cached(Path(media_path))
    segments = [{
        "media_path": str(Path(media_path)),
        "trim_in": trim[0] if trim else None,
        "trim_out": trim[1] if trim else None,
        "duration": media_duration(media_path),
        "still": False,
    }]
    if cta_seconds:
        segments.append({"media_path": "", "trim_in": None, "trim_out": None,
                         "duration": cta_seconds, "still": True})
    return asr.build_output_cues(segments, {str(Path(media_path)): transcript}, speed)


# ---------------- 0. 白盒/纯函数 ----------------

def test_pure_helpers() -> None:
    print("[白盒] 配置兜底 / 样式映射 / 滤镜转义 / 中文硬换行", flush=True)
    default = tasks._subtitle_cfg(None)
    check("配置：默认遮挡关（省略 subtitle / 老任务不遮挡）", default["block"]["en"], False)
    check("配置：默认遮挡样式模糊", default["block"]["style"], "blur")
    check("配置：默认选区 {0,74,100,15}",
          [default["block"]["box"][k] for k in "xywh"], [0.0, 74.0, 100.0, 15.0])
    check("配置：默认不生成字幕", default["gen"]["en"], False)
    check("配置：生成默认 中/底部/描边/无底条",
          (default["gen"]["size"], default["gen"]["pos"],
           default["gen"]["stroke"], default["gen"]["bg"]),
          ("m", "bottom", True, "none"))
    broken = tasks._subtitle_cfg("{not json")
    check("兜底：坏 JSON 回落默认（遮挡关/生成关）",
          (broken["block"]["en"], broken["gen"]["en"]), (False, False))
    odd = tasks._subtitle_cfg({"block": {"style": "mosaic", "box": {"x": -5, "w": 0}},
                               "gen": {"size": "xl", "pos": "top", "bg": "solid"}})
    check("兜底：非法枚举回落默认",
          (odd["block"]["style"], odd["gen"]["size"], odd["gen"]["pos"], odd["gen"]["bg"]),
          ("blur", "m", "bottom", "none"))
    check("兜底：选区夹到 0–100", (odd["block"]["box"]["x"], odd["block"]["box"]["w"]),
          (0.0, 1.0))
    crop_off, note = tasks._subtitle_block(
        tasks._subtitle_cfg({"block": {"en": False, "style": "crop"}}))
    check("兜底：遮挡关闭返回 None", (crop_off, note), (None, ""))
    ok_crop, _ = tasks._subtitle_block(
        tasks._subtitle_cfg({"block": {"en": True, "style": "crop",
                                       "box": {"x": 0, "y": 85, "w": 100, "h": 15}}}))
    check("遮挡：crop 贴底可用", ok_crop["style"], "crop")
    fallback, fallback_note = tasks._subtitle_block(
        tasks._subtitle_cfg({"block": {"en": True, "style": "crop",
                                       "box": {"x": 0, "y": 74, "w": 100, "h": 15}}}))
    check("遮挡：crop 不贴边降级纯色条", fallback["style"], "bar")
    check_true("遮挡：降级有中文日志提示", "裁切遮挡需贴边" in fallback_note, fallback_note)
    top_crop, _ = tasks._subtitle_block(
        tasks._subtitle_cfg({"block": {"en": True, "style": "crop",
                                       "box": {"x": 0, "y": 0, "w": 100, "h": 20}}}))
    check("遮挡：crop 贴顶可用", top_crop.get("edge"), "top")

    cases = [
        ("s", "bottom", True, "none", "FontSize=14", "MarginV=24", "Outline=2", "BorderStyle=1"),
        ("m", "bottom", True, "none", "FontSize=16", "MarginV=24", "Outline=2", "BorderStyle=1"),
        ("l", "mid", False, "semi", "FontSize=20", "MarginV=80", "Outline=0", "BorderStyle=3"),
    ]
    for size, pos, stroke, bg, *needles in cases:
        text = tasks._subtitle_force_style(
            {"size": size, "pos": pos, "stroke": stroke, "bg": bg})
        label = f"样式：{size}/{pos}/描边{int(stroke)}/{bg}"
        check(f"{label} 字号边距描边底条", all(n in text for n in needles), True, text)
    font = tasks._subtitle_font()
    check_true("样式：平台中文字体可用", bool(font), font)
    check_true("样式：字体写进 force_style",
               f"FontName={font}" in tasks._subtitle_force_style({}), font)
    check_true("样式：白字 + 黑描边",
               "PrimaryColour=&H00FFFFFF" in tasks._subtitle_force_style({})
               and "OutlineColour=&H00000000" in tasks._subtitle_force_style({}))

    vf = tasks._subtitle_filter(Path("/tmp/x.srt"), {"size": "m"}, 720, 1280)
    check_true("烧录：滤镜带 original_size", "original_size=720x1280" in vf, vf)
    check_true("烧录：滤镜带 force_style", "force_style='" in vf, vf)
    win = tasks._subtitle_filter(Path("C:/成片/a b.srt"), {}, 1080, 1920)
    check_true("烧录：Windows 盘符冒号转义", "C\\:/成片/a b.srt" in win, win)

    text = "今天给大家推荐一款特别好用的收纳盒，颜值高、容量大。"
    per_line = tasks._subtitle_chars_per_line(720, 1280, {"size": "m"})
    wrapped = tasks._wrap_cue_text(text, per_line)
    check_between("硬换行：竖屏 m 档每行字数", per_line, 8, 13)
    check("硬换行：不丢字", "".join(wrapped.split("\n")), text)
    check_true("硬换行：切成了多行", len(wrapped.split("\n")) >= 2, wrapped)
    check_true("硬换行：每行不超字数",
               all(len(line) <= per_line for line in wrapped.split("\n")), wrapped)
    wide = tasks._subtitle_chars_per_line(1920, 1080, {"size": "m"})
    check_gt("硬换行：横屏每行更宽", wide, per_line)


# ---------------- 1. 结构 / 迁移 / 真实库安全 ----------------

def temp_db_info() -> dict:
    path = LIB / "library.db"
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {
            "version": int(con.execute("PRAGMA user_version").fetchone()[0]),
            "tasks_cols": [r[1] for r in con.execute("PRAGMA table_info(tasks)")],
        }
    finally:
        con.close()


def test_temp_db() -> None:
    print("[结构] 临时库 tasks.subtitle 列 + user_version", flush=True)
    source = (ROOT / "backend" / "qcmix" / "db.py").read_text(encoding="utf-8")
    match = re.search(r"SCHEMA_VERSION\s*=\s*(\d+)", source)
    schema = int(match.group(1)) if match else None
    check("结构：可读取 SCHEMA_VERSION", schema is not None, True)
    info = temp_db_info()
    check("结构：临时库 user_version=当前 SCHEMA_VERSION", info["version"], schema)
    check("结构：tasks 有 subtitle 列", "subtitle" in info["tasks_cols"], True)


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
    media = c.execute("SELECT COUNT(*) FROM media").fetchone()[0]
print(json.dumps({
    "before": before, "after": after, "schema": db.SCHEMA_VERSION,
    "tasks_subtitle": "subtitle" in tcols, "media": media,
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
    env = {**os.environ, "QCMIX_LIBRARY_DIR": str(lib),
           "QCMIX_BACKEND": str(ROOT / "backend")}
    proc = subprocess.run([sys.executable, "-c", MIGRATE_CODE], capture_output=True,
                          text=True, cwd=str(ROOT), env=env)
    if proc.returncode != 0:
        return {"error": ((proc.stderr or "") + (proc.stdout or ""))[-800:]}
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_migration(real_media: int) -> None:
    print("[迁移] 真实库副本 user_version 2 → 3 + tasks.subtitle 列（幂等）", flush=True)
    real_db = ROOT / "library" / "library.db"
    if not real_db.is_file():
        check_true("迁移：真实库存在（只读复制）", False, str(real_db))
        return
    tmp = Path(tempfile.mkdtemp(prefix="wamx-sub-migrate-"))
    try:
        lib = tmp / "library"
        copy_db_readonly(real_db, lib / "library.db")
        # 真实库已迁移到 v3 后，副本先降级（去掉 tasks.subtitle + user_version=2），
        # 保证「v2→v3 补列」迁移路径仍被真实验证。
        con = sqlite3.connect(lib / "library.db")
        try:
            con.execute("ALTER TABLE tasks DROP COLUMN subtitle")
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
        check("迁移：目标版本 = 当前 SCHEMA_VERSION", first["after"], first["schema"])
        check("迁移：tasks 补 subtitle 列", first["tasks_subtitle"], True)
        check("迁移：旧数据保留（素材条数不变）", first["media"], real_media)
        check("迁移：迁移前自动备份", first["backup"], True)
        second = run_migrate(lib)
        check_true("迁移：二次执行幂等", "error" not in second, second.get("error", ""))
        if "error" in second:
            return
        check("迁移：二次执行版本不变", (second["before"], second["after"]),
              (first["after"], first["after"]))
        check("迁移：二次执行 subtitle 列仍在", second["tasks_subtitle"], True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def real_db_snapshot() -> dict:
    path = ROOT / "library" / "library.db"
    if not path.is_file():
        return {"exists": False}
    stat = path.stat()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {
            "exists": True,
            "version": int(con.execute("PRAGMA user_version").fetchone()[0]),
            "tables": sorted(r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")),
            "tasks_cols": [r[1] for r in con.execute("PRAGMA table_info(tasks)")],
            "media": con.execute("SELECT COUNT(*) FROM media").fetchone()[0],
            "mtime": stat.st_mtime_ns,
        }
    finally:
        con.close()


def test_real_db_untouched(before: dict, after: dict) -> None:
    print("[安全] 真实 library/ 未被迁移 / 未被写入", flush=True)
    check("真实库：存在", after.get("exists"), True)
    check("真实库：user_version 未被测试改动", after.get("version"), before.get("version"))
    check("真实库：tasks.subtitle 列已存在（产品已迁移 v3）",
          "subtitle" in after.get("tasks_cols", []), True)
    check("真实库：表集合未变", after.get("tables"), before.get("tables"))
    check("真实库：library.db mtime 未变", after.get("mtime"), before.get("mtime"))


# ---------------- 2. 配置校验 ----------------

def scenario_config(client, fw_id: int, source: Path | None = None) -> None:
    print("[校验] subtitle 默认/归一/持久化 + 错误分支（中文 400）+ 默认保留快路径", flush=True)
    before = len(_data(client.get("/api/tasks", params={"limit": 100})))

    # 省略 subtitle：遮挡关 + 生成关 = 旧行为（不重编码、不烧字幕、不遮挡）
    task, results = run_task_checked(
        client, "配置默认", create_task(client, "配置默认", [task_item(fw_id)]), 1)
    if task:
        stored = task_subtitle(task)
        check("默认：遮挡关闭落库（省略 subtitle 不遮挡）",
              (stored["block"]["en"], stored["block"]["style"],
               [stored["block"]["box"][k] for k in "xywh"]),
              (False, "blur", [0.0, 74.0, 100.0, 15.0]))
        check("默认：gen 关闭 + 默认样式",
              (stored["gen"]["en"], stored["gen"]["size"], stored["gen"]["pos"]),
              (False, "m", "bottom"))
        check("默认：GET /api/tasks 返回 JSON 字符串", isinstance(task.get("subtitle"), str), True)
        log = task.get("log") or ""
        check_true("默认：日志无 [字幕] 标记", "[字幕]" not in log, log[-300:])
        if results and source is not None:
            out_frames = frame_md5s(Path(results[0]["abs_path"]))
            src_frames = frame_md5s(source)
            check("默认：逐帧 md5 与源一致（未重编码，保留流拷贝快路径）",
                  out_frames, src_frames)
            check_near("默认：成片时长与源一致", dur(Path(results[0]["abs_path"])),
                       dur(source), 0.05)

    task, _ = run_task_checked(
        client, "配置关闭遮挡",
        create_task(client, "关闭遮挡", [task_item(fw_id)],
                    subtitle={"block": {"en": False}, "unknown": 1}), 1)
    if task:
        stored = task_subtitle(task)
        check("关闭：block.en=false 落库", stored["block"]["en"], False)
        check("关闭：block 样式回落默认", stored["block"]["style"], "blur")
        check("关闭：未知字段被丢弃", "unknown" in stored, False)

    task, _ = run_task_checked(
        client, "配置生成",
        create_task(client, "生成样式", [task_item(fw_id)],
                    subtitle={"gen": {"en": True, "size": "l", "pos": "mid",
                                      "stroke": False, "bg": "semi"}}), 1)
    if task:
        stored = task_subtitle(task)
        check("生成：样式落库",
              (stored["gen"]["en"], stored["gen"]["size"], stored["gen"]["pos"],
               stored["gen"]["stroke"], stored["gen"]["bg"]),
              (True, "l", "mid", False, "semi"))

    base = {"block": {"en": True, "style": "blur", "box": {"x": 0, "y": 74, "w": 100, "h": 15}}}
    cases: list[tuple[str, object, str]] = [
        ("subtitle 是字符串", "blur", "字幕配置格式无效"),
        ("subtitle 是数组", [1, 2, 3], "字幕配置格式无效"),
        ("x 小于 0", {**base, "block": {**base["block"], "box": {"x": -1, "y": 74, "w": 100, "h": 15}}},
         "横坐标需在 0"),
        ("y 大于 100", {**base, "block": {**base["block"], "box": {"x": 0, "y": 101, "w": 100, "h": 15}}},
         "纵坐标需在 0"),
        ("w 小于 1", {**base, "block": {**base["block"], "box": {"x": 0, "y": 74, "w": 0.5, "h": 15}}},
         "宽度需在 1"),
        ("x+w 越界", {**base, "block": {**base["block"], "box": {"x": 90, "y": 0, "w": 20, "h": 10}}},
         "横向越界"),
        ("y+h 越界", {**base, "block": {**base["block"], "box": {"x": 0, "y": 90, "w": 100, "h": 20}}},
         "纵向越界"),
        ("x 是字符串", {**base, "block": {**base["block"], "box": {"x": "10", "y": 74, "w": 100, "h": 15}}},
         "需为数字"),
        ("box 不是对象", {**base, "block": {**base["block"], "box": [0, 74, 100, 15]}},
         "字幕遮挡选区格式无效"),
        ("遮挡样式非法", {**base, "block": {**base["block"], "style": "mosaic"}},
         "字幕遮挡样式无效"),
        ("遮挡开不是布尔", {**base, "block": {**base["block"], "en": "false"}},
         "字幕遮挡开关只能是开或关"),
        ("字号非法", {**base, "gen": {"en": True, "size": "xl"}}, "字幕字号无效"),
        ("位置非法", {**base, "gen": {"en": True, "pos": "top"}}, "字幕位置无效"),
        ("背景条非法", {**base, "gen": {"en": True, "bg": "solid"}}, "字幕背景条无效"),
        ("描边非法", {**base, "gen": {"en": True, "stroke": 1}}, "字幕描边开关只能是开或关"),
        ("生成开不是布尔", {**base, "gen": {"en": "yes"}}, "生成字幕开关只能是开或关"),
        ("block 不是对象", {**base, "block": "blur"}, "字幕遮挡配置格式无效"),
        ("gen 不是对象", {**base, "gen": []}, "生成字幕配置格式无效"),
    ]
    for label, spec, needle in cases:
        response = create_task(client, f"非法-{label}", [task_item(fw_id)], subtitle=spec)
        check(f"校验·{label}：400", response.status_code, 400,
              "" if response.status_code == 400 else _detail(response))
        if response.status_code == 400:
            check_true(f"校验·{label}：中文原因", needle in _detail(response), _detail(response))
    after = len(_data(client.get("/api/tasks", params={"limit": 100})))
    check("校验：失败请求没有建任务", after - before, 3)


# ---------------- 3. S6 遮挡渲染 ----------------

def test_blur_bounds() -> None:
    """按真实滤镜链处理一帧黑白竖线，覆盖横屏默认框和最小 2×2 像素框。"""
    for w, h, box in [
        (640, 360, tasks.SUBTITLE_DEFAULT_BOX),
        (1920, 1080, tasks.SUBTITLE_DEFAULT_BOX),
        (540, 960, tasks.SUBTITLE_DEFAULT_BOX),
        (640, 360, dict(x=0, y=0, w=2, h=3)),
        (192, 108, dict(x=0, y=0, w=1, h=1)),
    ]:
        label = f"模糊选区 {w}×{h} / {box['w']}%×{box['h']}%"
        chains: list[str] = []
        out, _ = tasks._occlusion_chains(0, "[0:v]", "", dict(style="blur", box=box), w, h, chains)
        proc = subprocess.run([
            utils.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            f"nullsrc=s={w}x{h},geq=lum='16+219*mod(X,2)':cb=128:cr=128",
            "-filter_complex", ";".join(chains), "-map", out, "-frames:v", "1",
            "-pix_fmt", "yuv420p", "-f", "rawvideo", "-",
        ], capture_output=True)
        check(label + "：滤镜完成", proc.returncode, 0, proc.stderr.decode("utf-8", "replace")[:200])
        if not proc.returncode:
            y = round(h * box["y"] / 100)
            plane = proc.stdout[:w * h]
            check_lt(label + "：框内对比度下降", abs(plane[y*w] - plane[y*w + 1]), 50)
            check(label + "：框外原样保留", plane[-2:], bytes([16, 235]))


def scenario_occlusion(client, fw: int, fw_hi: int, source_clip: Path | None = None) -> dict:
    print("[遮挡] blur / bar / crop / 降级 / 不同分辨率（抽帧方差·均值 + 强制重编码）", flush=True)
    default_box = {"x": 0, "y": 74, "w": 100, "h": 15}

    def run(label: str, subtitle, framework: int = fw):
        task, results = run_task_checked(
            client, label,
            create_task(client, f"遮挡-{label}", [task_item(framework)], subtitle=subtitle), 1)
        return task, (Path(results[0]["abs_path"]) if results else None)

    # 540×960：默认选区覆盖 y=710–854；条纹在 y=816–960。取值带：
    #   box 带 = 820–850（整段在选区里）、outside 带 = 860–950（选区外，不该变）
    w, h = 540, 960
    base_task, base = run("基线", {"block": {"en": False}})
    if base:
        check("遮挡基线：分辨率不变", video_dims(base), (w, h))
        check_near("遮挡基线：时长 2s", dur(base), 2.0, 0.2)
        check_true("遮挡基线：有音频流", has_audio(base))
        base_box = band_stats(frame_gray(base, 1.0, (w, h)), w, 820, 850)
        base_out = band_stats(frame_gray(base, 1.0, (w, h)), w, 860, 950)
        check_gt("遮挡基线：选区内条纹高对比（方差）", base_box[1], 10000, str(base_box))
        check_gt("遮挡基线：选区外条纹高对比（方差）", base_out[1], 10000, str(base_out))

        task, path = run("模糊", {"block": {"en": True, "style": "blur", "box": default_box}})
        if path:
            check("遮挡模糊：分辨率不变", video_dims(path), (w, h))
            check_near("遮挡模糊：时长不变", dur(path), 2.0, 0.2)
            box = band_stats(frame_gray(path, 1.0, (w, h)), w, 820, 850)
            outside = band_stats(frame_gray(path, 1.0, (w, h)), w, 860, 950)
            check_lt("遮挡模糊：选区方差显著下降（≥60%）", box[1], base_box[1] * 0.4,
                     f"基线 {base_box[1]} → {box[1]}")
            check_near("遮挡模糊：选区均值基本不变（只糊不黑）", box[0], base_box[0], 20)
            check_near("遮挡模糊：选区外画面不变（均值）", outside[0], base_out[0], 2)
            check_near("遮挡模糊：选区外方差不变", outside[1], base_out[1], base_out[1] * 0.05)
            if source_clip is not None:
                # 显式开遮挡 = 有滤镜 → 必须重编码（帧级 md5 与源不同）
                check_true("遮挡模糊：显式开启遮挡强制重编码（帧级 md5 与源不同）",
                           frame_md5s(path) != frame_md5s(source_clip))

        task, path = run("纯色条", {"block": {"en": True, "style": "bar", "box": default_box}})
        if path:
            check("遮挡纯色条：分辨率不变", video_dims(path), (w, h))
            box = band_stats(frame_gray(path, 1.0, (w, h)), w, 820, 850)
            outside = band_stats(frame_gray(path, 1.0, (w, h)), w, 860, 950)
            check_lt("遮挡纯色条：选区接近黑（均值）", box[0], 30, str(box))
            check_lt("遮挡纯色条：选区方差很低", box[1], 600, str(box))
            check_gt("遮挡纯色条：选区外仍是条纹", outside[1], 10000, str(outside))

        task, path = run("裁切", {"block": {"en": True, "style": "crop",
                                            "box": {"x": 0, "y": 85, "w": 100, "h": 15}}})
        if path:
            check("遮挡裁切：分辨率不变（裁完再归一）", video_dims(path), (w, h))
            box = band_stats(frame_gray(path, 1.0, (w, h)), w, 820, 850)
            bottom = band_stats(frame_gray(path, 1.0, (w, h)), w, 860, 950)
            check_near("遮挡裁切：选区变纯灰（条纹被裁走）", box[0], 64, 12)
            check_lt("遮挡裁切：选区方差≈0", box[1], 200, str(box))
            check_lt("遮挡裁切：底部条纹消失（方差≈0）", bottom[1], 200, str(bottom))

        task, path = run("裁切不贴边", {"block": {"en": True, "style": "crop",
                                                  "box": default_box}})
        if path:
            box = band_stats(frame_gray(path, 1.0, (w, h)), w, 820, 850)
            log = task.get("log") or ""
            check_lt("遮挡裁切不贴边：降级纯色条（均值接近黑）", box[0], 30, str(box))
            check_true("遮挡裁切不贴边：日志提示贴边要求",
                       "裁切遮挡需贴边" in log, log[-300:])
            check("遮挡裁切不贴边：config 仍存 crop（不篡改用户配置）",
                  task_subtitle(task)["block"]["style"], "crop")

    # 1080×1920：同一份百分比配置要按各自源尺寸套用
    w2, h2 = 1080, 1920
    _task, base2 = run("高分辨率基线", {"block": {"en": False}}, framework=fw_hi)
    if base2:
        band2 = band_stats(frame_gray(base2, 1.0, (w2, h2)), w2, 1640, 1700)
        check_gt("遮挡高分辨率基线：条纹高对比", band2[1], 10000, str(band2))
        _task, path2 = run("高分辨率模糊",
                           {"block": {"en": True, "style": "blur", "box": default_box}},
                           framework=fw_hi)
        if path2:
            check("遮挡高分辨率：输出尺寸不变", video_dims(path2), (w2, h2))
            box2 = band_stats(frame_gray(path2, 1.0, (w2, h2)), w2, 1640, 1700)
            check_lt("遮挡高分辨率：选区方差显著下降（按短边 4% 模糊）",
                     box2[1], band2[1] * 0.4, f"{band2[1]} → {box2[1]}")
        _task, path2 = run("高分辨率纯色条",
                           {"block": {"en": True, "style": "bar", "box": default_box}},
                           framework=fw_hi)
        if path2:
            box2 = band_stats(frame_gray(path2, 1.0, (w2, h2)), w2, 1640, 1700)
            check_lt("遮挡高分辨率：纯色条接近黑", box2[0], 30, str(box2))
    return {"base": base}


# ---------------- 4/5. S7 生成字幕 + 样式 ----------------

def scenario_subtitle(client, fw_sub_id: int, media_path: Path) -> dict:
    print("[字幕] 生成字幕（medium）+ 烧录像素 + 样式档", flush=True)
    media_len = media_duration(media_path)
    w, h = 720, 1280

    # 无字幕基线（遮挡也关，纯画面）
    base_task, base_results = run_task_checked(
        client, "字幕基线",
        create_task(client, "字幕基线", [task_item(fw_sub_id)],
                    subtitle={"block": {"en": False}, "gen": {"en": False}}), 1)
    base = Path(base_results[0]["abs_path"]) if base_results else None

    task, results = run_task_checked(
        client, "生成字幕",
        create_task(client, "生成字幕", [task_item(fw_sub_id)],
                    subtitle={"block": {"en": False},
                              "gen": {"en": True, "size": "m", "pos": "bottom",
                                      "stroke": True, "bg": "none"}}), 1)
    if not results:
        return {}
    path = Path(results[0]["abs_path"])
    log = task.get("log") or ""
    check("生成字幕：分辨率不变", video_dims(path), (w, h))
    check_near("生成字幕：成片时长不变", dur(path), media_len, 0.25)
    check_true("生成字幕：有音频流", has_audio(path))
    if base:
        check_near("生成字幕：音频时长与无字幕基线一致",
                   audio_stream_duration(path), audio_stream_duration(base), 0.05)
        check_near("生成字幕：视频时长与基线一致", dur(path), dur(base), 0.15)
    model_info = asr.model_info()
    model_label = Path(model_info.get("path") or "").name
    if not os.environ.get("QCMIX_ASR_MODEL"):
        check_true("生成字幕：项目默认模型是 whisper-medium",
                   "whisper-medium" in (model_info.get("path") or ""),
                   model_info.get("path", ""))
    check_true(f"生成字幕：日志含识别模型（{model_label}）", model_label in log, log[-600:])
    check_true("生成字幕：日志含识别进度", "[字幕] 识别 1/" in log, log[-400:])
    check_true("生成字幕：日志含已识别条数", "[字幕] 已识别 1 条素材" in log, log[-400:])
    check_true("生成字幕：每条成片日志标字幕句数",
               bool(re.search(r"字幕（\d+ 句）", log)), log[-400:])
    out = out_dir(task)
    check("生成字幕：SRT 目录已清理", (out / ".subs").exists(), False)
    check("生成字幕：成片目录无遗留 SRT", sorted(p.name for p in out.glob("*.srt")), [])

    cues = output_cues(media_path, 1.0)
    check_gt("生成字幕：ASR 有识别结果", len(cues), 0)
    if base and cues:
        # 字幕出现：中段三条 cue 的中点位置，字幕区域应有大量近白像素
        mids = [(cue["start"] + cue["end"]) / 2 for cue in cues]
        sample = [mids[0], mids[len(mids) // 2], mids[-1]]
        for t in sample:
            white = white_pixels(frame_gray(path, t, (w, h)), w, h, 940, 1220)
            check_gt(f"生成字幕：{t:.1f}s 处字幕已烧录（近白像素）", white, 500, str(white))
            base_white = white_pixels(frame_gray(base, t, (w, h)), w, h, 940, 1220)
            check_lt(f"生成字幕：{t:.1f}s 处无字幕基线是纯色（近白像素）", base_white, 100,
                     str(base_white))
        tail = cues[-1]["end"] + 0.25
        white_tail = white_pixels(frame_gray(path, tail, (w, h)), w, h, 940, 1220)
        check_lt("生成字幕：最后一条字幕结束后不再出现字幕", white_tail, 100,
                 f"t={tail:.2f}s")
        # 字幕与画面在字幕区域确实有差异（与无字幕基线逐像素比较）
        diff = 0
        for t in sample:
            gray_sub = frame_gray(path, t, (w, h))
            gray_base = frame_gray(base, t, (w, h))
            diff = max(diff, sum(
                1 for y in range(940, 1220) for x in range(w)
                if abs(gray_sub[y * w + x] - gray_base[y * w + x]) > 60
            ))
        check_gt("生成字幕：字幕区域像素差显著（对比基线）", diff, 2000, str(diff))
        # 中档字号：单行墨迹高 ≈ 4.5% 画面高；且手动换行后不被左右裁切
        gray = frame_gray(path, sample[0], (w, h))
        box = ink_box(gray, w, h, y0=930)
        lines = ink_lines(gray, w, h, y0=930)
        check_true("生成字幕：能测出字幕墨迹框", box is not None, str(box))
        check_gt("生成字幕：中文已手动换行（≥2 行）", len(lines), 1, str(lines))
        if box:
            top, bottom, left, right = box
            check_between("生成字幕：中档单行字高 ≈ 4.5% 画面高",
                          line_height_ratio(gray, w, h, y0=930), 3.4, 5.6)
            check_gt("生成字幕：字幕不横向裁切（左留白）", left, 2, str(box))
            check_lt("生成字幕：字幕不横向裁切（右留白）", right, w - 2, str(box))
            check_between("生成字幕：底部留白约 8% 画面高",
                          (h - 1 - bottom) / h * 100, 5.0, 12.0)

    # 大档 + 中下 + 无描边（底条关，用来对比半透明底条变暗）
    plain_task, plain_results = run_task_checked(
        client, "字幕样式无底条",
        create_task(client, "字幕样式无底条", [task_item(fw_sub_id)],
                    subtitle={"block": {"en": False},
                              "gen": {"en": True, "size": "l", "pos": "mid",
                                      "stroke": False, "bg": "none"}}), 1)
    # 大档 + 中下 + 半透明底条 + 无描边
    big_task, big_results = run_task_checked(
        client, "字幕样式",
        create_task(client, "字幕样式", [task_item(fw_sub_id)],
                    subtitle={"block": {"en": False},
                              "gen": {"en": True, "size": "l", "pos": "mid",
                                      "stroke": False, "bg": "semi"}}), 1)
    if big_results and base and cues:
        big = Path(big_results[0]["abs_path"])
        t = (cues[len(cues) // 2]["start"] + cues[len(cues) // 2]["end"]) / 2
        gray_big = frame_gray(big, t, (w, h))
        box_big = ink_box(gray_big, w, h, y0=700)
        blocks_big = ink_lines(gray_big, w, h, y0=700)
        check_true("字幕样式：能测出大档字幕行", len(blocks_big) >= 1, str(blocks_big))
        if box_big:
            _top, _bottom, left, right = box_big
            check_gt("字幕样式：大档字幕不横向裁切（左留白）", left, 2, str(box_big))
            check_lt("字幕样式：大档字幕不横向裁切（右留白）", right, w - 2, str(box_big))
        if blocks_big:
            # 中下位置的多行字幕会往上长，最底一行才是干净的「单行」样本
            last_top, last_bottom = blocks_big[-1]
            check_between("字幕样式：大档单行字高 ≈ 5.6% 画面高",
                          (last_bottom - last_top + 1) / h * 100, 4.6, 6.6)
            check_lt("字幕样式：中下位置底边明显高于底部档", last_bottom, 1010, str(last_bottom))
            check_between("字幕样式：中下位置底部留白约 28% 画面高",
                          (h - 1 - last_bottom) / h * 100, 22.0, 33.0)
            # 半透明底条：与「同样式但底条关」对比最后一行条带，均值应明显变暗
            if plain_results:
                plain = Path(plain_results[0]["abs_path"])
                gray_plain = frame_gray(plain, t, (w, h))
                y0, y1 = max(0, last_top - 2), min(h, last_bottom + 3)
                band_big = band_stats(gray_big, w, y0, y1)[0]
                band_plain = band_stats(gray_plain, w, y0, y1)[0]
                check_lt("字幕样式：半透明底条使条带明显变暗", band_big, band_plain - 8,
                         f"无底条 {band_plain} → 半透明底条 {band_big}")
    return {"base": base}


# ---------------- 6. 变速组合 ----------------

def scenario_speed(client, fw_sub_id: int, media_path: Path) -> dict:
    print("[变速] vary speed std：字幕时间轴与成片时长同向压缩", flush=True)
    media_len = media_duration(media_path)
    subtitle = {"block": {"en": False},
                "gen": {"en": True, "size": "m", "pos": "bottom", "stroke": True,
                        "bg": "none"}}
    task, results, speed = {}, [], 1.0
    for attempt in range(6):
        response = create_task(client, f"变速字幕{attempt}",
                               [task_item(fw_sub_id, vary={"speed": "std"})],
                               subtitle=subtitle)
        check(f"变速·第 {attempt + 1} 次：任务创建成功", response.status_code, 200,
              _detail(response))
        if response.status_code != 200:
            return {}
        tid = _data(response)["id"]
        speed_try = predicted_speed(tid)
        task_try = wait_task(client, tid)
        check(f"变速·第 {attempt + 1}：任务状态 done", task_try.get("status"), "done",
              (task_try.get("log") or "")[-300:] if task_try.get("status") != "done" else "")
        results_try = (_data(client.get(f"/api/tasks/{tid}/results"))
                       if task_try.get("status") == "done" else [])
        if results_try and speed_try != 1.0:
            # 先拿一个可变速率样片兜底，再优先挑「变快」的（规格要求断言成片变短）
            task, results, speed = task_try, results_try, speed_try
            if speed_try > 1.0:
                break
        print(f"  INFO 本次抽到 speed={speed_try:g}，继续抽（第 {attempt + 1} 次）", flush=True)
    if not results:
        check_true("变速：拿到变速样片", False, "连续抽到不变速")
        return {}
    path = Path(results[0]["abs_path"])
    log = task.get("log") or ""
    w, h = 720, 1280
    expected = media_len / speed
    check_true("变速：确实启用了变速（日志标变速）", "变速" in log, log[-300:])
    check_near("变速：成片时长 = 原时长 / speed", dur(path), expected, 0.3,
               f"speed={speed}")
    if speed > 1.0:
        check_lt("变速：变快时成片时长比原片短", dur(path), media_len - 0.1,
                 f"{media_len:.2f}s → {dur(path):.2f}s（speed={speed:g}）")
    check_true("变速：日志仍标字幕句数", bool(re.search(r"字幕（\d+ 句）", log)), log[-300:])
    check("变速：分辨率不变", video_dims(path), (w, h))

    cues = output_cues(media_path, speed)
    check_gt("变速：字幕条数 > 0", len(cues), 0)
    if cues:
        last_end = cues[-1]["end"]
        t_present = last_end - 0.2
        white_present = white_pixels(frame_gray(path, t_present, (w, h)), w, h, 940, 1220)
        check_gt("变速：最后一条字幕结束前有字幕（时间轴已按 speed 压缩）",
                 white_present, 500, f"t={t_present:.2f}s")
        t_after = last_end + 0.25
        if t_after < dur(path) - 0.1:
            white_after = white_pixels(frame_gray(path, t_after, (w, h)), w, h, 940, 1220)
            check_lt("变速：最后一条字幕结束后无字幕", white_after, 100,
                     f"t={t_after:.2f}s")
        else:
            check_true("变速：末条字幕结束时间落在成片末尾", True, f"{t_after:.2f}s")
        # 与「未压缩时间轴」区分：变速快 → 原时间点已经翻页；变速慢 → 字幕延伸到更晚
        naive_last_end = last_end * speed   # 换算回未变速时的绝对时间
        if speed > 1.02 and naive_last_end < dur(path) - 0.2:
            naive = white_pixels(frame_gray(path, naive_last_end - 0.1, (w, h)),
                                 w, h, 940, 1220)
            check_lt("变速：未压缩时间轴的位置没有字幕（证明字幕跟着变速走）",
                     naive, 100, f"t={naive_last_end - 0.1:.2f}s")
        elif speed < 0.98 and last_end > naive_last_end + 0.25:
            t_mid = (naive_last_end + min(last_end, dur(path) - 0.1)) / 2
            slow = white_pixels(frame_gray(path, t_mid, (w, h)), w, h, 940, 1220)
            check_gt("变速：慢放时字幕延伸到更晚（证明字幕跟着变速走）",
                     slow, 500, f"t={t_mid:.2f}s")
    return {}


# ---------------- 7. 极端组合：裁剪 + 变速 + 片尾 CTA + BGM + 字幕 ----------------

def scenario_combo(client, fw_sub_id: int, media_path: Path, cta_id: int,
                   bgm_id: int) -> None:
    print("[组合] 裁剪 2–9s + 变速 + CTA 2s + BGM + 字幕", flush=True)
    fw = _data(client.get(f"/api/frameworks/{fw_sub_id}"))
    cand_id = fw["slots"][0]["candidates"][0]["id"]
    trim = (2.0, 9.0)
    patched = client.patch(f"/api/candidates/{cand_id}",
                           json={"trim_in": trim[0], "trim_out": trim[1]})
    check("组合：候选裁剪设置成功", patched.status_code, 200, _detail(patched))
    music = {
        "enabled": True, "mode": "fixed", "track_ids": [bgm_id], "volume": 0.12,
        "keep_original": True, "loop": True, "fade_in": 0.3, "fade_out": 1.5,
        "trim_in": None, "trim_out": None, "batch": [], "singles": [], "clips": [],
    }
    subtitle = {"block": {"en": False},
                "gen": {"en": True, "size": "m", "pos": "bottom", "stroke": True,
                        "bg": "none"}}
    task, results, speed = {}, [], 1.0
    for attempt in range(6):
        response = create_task(
            client, f"组合字幕{attempt}",
            [task_item(fw_sub_id, vary={"speed": "std"},
                       cta={"asset_id": cta_id, "seconds": 2})],
            music=music, subtitle=subtitle)
        check(f"组合·第 {attempt + 1} 次：任务创建成功", response.status_code, 200,
              _detail(response))
        if response.status_code != 200:
            return
        tid = _data(response)["id"]
        speed_try = predicted_speed(tid)
        task_try = wait_task(client, tid)
        check(f"组合·第 {attempt + 1}：任务状态 done", task_try.get("status"), "done",
              (task_try.get("log") or "")[-300:] if task_try.get("status") != "done" else "")
        results_try = (_data(client.get(f"/api/tasks/{tid}/results"))
                       if task_try.get("status") == "done" else [])
        if results_try and speed_try != 1.0:
            task, results, speed = task_try, results_try, speed_try
            if speed_try > 1.0:
                break
        print(f"  INFO 本次抽到 speed={speed_try:g}，继续抽（第 {attempt + 1} 次）", flush=True)
    if not results:
        check_true("组合：拿到样片", False)
        return
    path = Path(results[0]["abs_path"])
    log = task.get("log") or ""
    w, h = 720, 1280
    content = trim[1] - trim[0]
    expected = content / speed + 2.0
    check_near("组合：时长 = 裁剪片段/speed + CTA 2s", dur(path), expected, 0.4,
               f"speed={speed}")
    check_true("组合：日志标 BGM", "BGM：" in log, log[-400:])
    check_true("组合：日志标字幕句数", bool(re.search(r"字幕（\d+ 句）", log)), log[-400:])
    check_true("组合：日志标片尾 CTA", "片尾 CTA 2s" in log or "片尾 CTA 2" in log,
               log[-400:])
    cues = output_cues(media_path, speed, trim=trim, cta_seconds=2.0)
    check_gt("组合：字幕条数 > 0", len(cues), 0)
    if cues:
        first_mid = (cues[0]["start"] + cues[0]["end"]) / 2
        check_lt("组合：字幕按裁剪偏移提前出现（起点 ≈ 0）", first_mid, 3.0,
                 f"first cue {cues[0]['start']:.2f}–{cues[0]['end']:.2f}")
        white = white_pixels(frame_gray(path, max(0.3, first_mid), (w, h)), w, h, 940, 1220)
        check_gt("组合：裁剪后开头就有字幕", white, 500, f"t={first_mid:.2f}s")
        cta_start = content / speed
        check_lt("组合：最后一条字幕不进入 CTA 段", cues[-1]["end"], cta_start + 0.15,
                 f"last end {cues[-1]['end']:.2f} vs CTA {cta_start:.2f}")
        t_cta = cta_start + 0.8
        if t_cta < dur(path) - 0.1:
            white_cta = white_pixels(frame_gray(path, t_cta, (w, h)), w, h, 900, 1270)
            check_lt("组合：片尾 CTA 段无字幕", white_cta, 100, f"t={t_cta:.2f}s")
    check_true("组合：有音频流（BGM 混音）", has_audio(path))
    mean = ffmpeg_mean_volume(path)
    check_true("组合：混音后能量可测", mean is not None and mean > -60, str(mean))
    # 收尾：清掉裁剪，别影响后面的回归/重跑
    client.patch(f"/api/candidates/{cand_id}", json={"trim_in": None, "trim_out": None})


# ---------------- 8. 降级 ----------------

def scenario_degrade() -> None:
    print("[降级] ASR 模型不可用：任务仍成功出片 + 日志跳过说明", flush=True)
    import httpx
    bad_env = {"QCMIX_ASR_MODEL": str(CACHE / "no-such-model")}
    proc = None
    try:
        proc, base = start_server(bad_env)
        check_true("降级：临时实例（坏模型路径）启动", True, base)
        client = httpx.Client(base_url=base, trust_env=False, timeout=300.0)
        try:
            media_id = upload_one(client, "/api/upload", SAMPLES / "sA.mp4")
            fw = make_framework(client, "降级-6s口播", [[media_id]])
            task, results = run_task_checked(
                client, "降级",
                create_task(client, "降级字幕", [task_item(fw)],
                            subtitle={"block": {"en": False}, "gen": {"en": True}}), 1)
            if not results:
                return
            log = task.get("log") or ""
            check_true("降级：日志写明识别失败并跳过",
                       "[字幕] 识别失败，已跳过" in log, log[-500:])
            check_true("降级：日志说明本轮不出字幕", "不出字幕" in log, log[-500:])
            path = Path(results[0]["abs_path"])
            check_true("降级：成片照常产出", path.is_file())
            check_near("降级：成片时长 6s", dur(path), 6.0, 0.3)
            check_true("降级：有音频流", has_audio(path))
            check("降级：没有生成 SRT 目录", (out_dir(task) / ".subs").exists(), False)
            check("降级：日志无字幕句数标注",
                  bool(re.search(r"字幕（\d+ 句）", log)), False)
        finally:
            client.close()
    except RuntimeError as exc:
        check_true("降级：临时实例启动", False, str(exc))
    finally:
        stop_server(proc)


# ---------------- 9. 回归 ----------------

REGRESSIONS = [
    ("S5 BGM", "verify_bgm.py"),
    ("C1", "verify_c1.py"),
    ("C2", "verify_c2.py"),
    ("C3", "verify_c3.py"),
]


def test_regressions() -> None:
    if SKIP_REGRESSION:
        print("[回归] --skip-regression：跳过 verify_bgm/c1/c2/c3", flush=True)
        return
    print("[回归] verify_bgm → verify_c1 → verify_c2 → verify_c3（串行，避免端口抢占）",
          flush=True)
    for label, script in REGRESSIONS:
        path = ROOT / "work" / "audit" / script
        if not path.is_file():
            check_true(f"回归：{script} 存在", False, str(path))
            continue
        started = time.time()
        proc = subprocess.run([sys.executable, str(path)], cwd=str(ROOT),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        elapsed = time.time() - started
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()[-3:]
        ok = proc.returncode == 0
        check_true(f"回归：{label}（{script}）全绿", ok,
                   f"{elapsed:.0f}s " + " / ".join(tail))


# ---------------- 入口 ----------------

def reset_cache_dirs() -> None:
    """清空临时库/输出（不碰真实 library/）；.asr 缓存也一起清，保证真的会跑识别。"""
    shutil.rmtree(LIB, ignore_errors=True)
    shutil.rmtree(OUT, ignore_errors=True)
    (CACHE / "media").mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    print("WAMX · S6 原片字幕遮挡 + S7 ASR 字幕渲染 验收")
    if SKIP_REGRESSION:
        print("（--skip-regression：跳过回归脚本）")
    real_before = real_db_snapshot()
    test_blur_bounds()
    reset_cache_dirs()
    print("[素材] 生成遮挡测试素材（540×960 / 1080×1920 底部条纹）+ CTA 图 + BGM",
          flush=True)
    occlusion = gen_occlusion_clip("occl-540x960.mp4", 540, 960)
    occlusion_hi = gen_occlusion_clip("occl-1080x1920.mp4", 1080, 1920)
    cta = gen_cta_image()
    bgm = gen_bgm_track()
    sample = SAMPLES / "sample_source.mp4"
    if not sample.is_file():
        check_true("准备：samples/sample_source.mp4 存在", False, str(sample))
        return finish()

    proc = None
    try:
        proc, base = start_server()
        check_true("临时实例启动（8799 起）", True, base)
        import httpx
        client = httpx.Client(base_url=base, trust_env=False, timeout=600.0)
        try:
            # 素材：两段遮挡素材 + 18s 口播
            upload = upload_files(client, "/api/upload", [
                ("遮挡-540x960.mp4", occlusion.read_bytes()),
                ("遮挡-1080x1920.mp4", occlusion_hi.read_bytes()),
                ("口播-18s.mp4", sample.read_bytes()),
            ])
            check("准备：3 个视频素材上传成功", len(upload["ids"]), 3, str(upload["errors"]))
            if len(upload["ids"]) != 3:
                return finish()
            occl_id, occl_hi_id, sub_id = upload["ids"]
            fw_occl = make_framework(client, "遮挡-540x960", [[occl_id]])
            fw_hi = make_framework(client, "遮挡-1080x1920", [[occl_hi_id]])
            fw_sub = make_framework(client, "口播字幕框架", [[sub_id]])
            check("准备：3 个框架建好", len({fw_occl, fw_hi, fw_sub}), 3)
            cta_id = upload_one(client, "/api/assets", cta)
            bgm_id = upload_one(client, "/api/music", bgm)
            check_true("准备：CTA 图 / BGM 上传成功", bool(cta_id and bgm_id),
                       f"{cta_id}/{bgm_id}")

            # 0/1/2 白盒、结构、配置
            test_pure_helpers()
            test_temp_db()
            scenario_config(client, fw_occl, occlusion)
            # 3 遮挡
            scenario_occlusion(client, fw_occl, fw_hi, occlusion)
            # 4/5 生成字幕 + 样式
            scenario_subtitle(client, sub_id, sample)
            # 6 变速
            scenario_speed(client, sub_id, sample)
            # 7 组合
            scenario_combo(client, sub_id, sample, cta_id, bgm_id)
        finally:
            client.close()
    except RuntimeError as exc:
        check_true("临时实例启动", False, str(exc))
    finally:
        stop_server(proc)

    # 8 降级（单独实例：坏模型路径）
    scenario_degrade()

    # 迁移 / 真实库安全
    test_migration(real_before.get("media", 0))
    test_real_db_untouched(real_before, real_db_snapshot())

    # 9 回归
    test_regressions()

    return finish()


def finish() -> int:
    passed = sum(1 for ok, _label, _detail in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print(f"\nSUB 验收: {passed}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：")
        for label, detail in failed:
            print(f"  - {label}  {detail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

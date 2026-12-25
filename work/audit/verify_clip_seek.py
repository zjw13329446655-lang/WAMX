"""T20。现场合成二进制帧号和同步脉冲，比较定位精切和从头解码。不依赖外部模型。"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import cut, tasks, utils


def markers(path, width, height, fps, seconds, variable=False):
    filters = [f"drawbox=x={i*16}:y=0:w=16:h=32:c=white:t=fill:enable='bitand(n,{1 << i})'"
               for i in range(12)]
    if variable:
        filters.append("select='not(eq(mod(n,3),1))'")
    signal = f"aevalsrc='if(between(mod(t,1),0.50,0.58),0.45*sin(2*PI*1200*t),0)':s=48000:d={seconds}"
    utils.run([utils.ffmpeg(), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
               f"color=black:s={width}x{height}:r={fps}:d={seconds}",
               "-f", "lavfi", "-i", signal, "-vf", ",".join(filters), "-fps_mode", "vfr",
               "-c:v", "libx264", "-preset", "ultrafast", "-threads", "3",
               "-g", str(fps * 5), "-sc_threshold", "0", "-c:a", "aac", str(path)])


def decode(path):
    with av.open(str(path)) as movie:
        ids = []
        for frame in movie.decode(video=0):
            luma = frame.planes[0]
            row = memoryview(luma)[16*luma.line_size:]
            ids.append(sum(1 << i for i in range(12) if row[8+i*16] > 128))
    with av.open(str(path)) as movie:
        samples = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
        onset = int(np.argmax(np.abs(samples) > .1)) / movie.streams.audio[0].rate
    return ids, onset


def compare(tmp, width, height, fps, variable=False, short=False):
    path = tmp / f"{width}x{height}-{fps}-{'vfr' if variable else 'cfr'}.mp4"
    seconds, start, end = (1, .23, .93) if short else (13, 12.23, 12.93)
    markers(path, width, height, fps, seconds, variable)
    seg = dict(abs_path=str(path), width=width, height=height, has_audio=True, fps=fps,
               duration=end-start, source_duration=seconds, clip_in=start, clip_out=end)
    left = math.ceil(start * fps)
    right = math.ceil(end * fps)
    n = [i for i in range(left, right) if not variable or i%3 != 1]
    observed = []
    for fast in ((False,) if short else (False, True)):
        target = tmp / f"{path.stem}-{fast}.mp4"
        tasks._render([seg], target, fast_seek=fast)
        tasks._verify_output(target, width=width, height=height, fps=fps,
                             expected_dur=end-start, expect_audio=True)
        ids, pulse = decode(target)
        assert ids[0] == n[0] and set(ids) <= set(n) and ids[-1] == n[-1], (path, ids, n)
        assert abs(pulse - .27) < .003, (path, pulse)
        observed.append((ids, pulse))
    assert observed[0] == observed[-1], (path, observed)
    print(json.dumps(dict(sample=path.name, range=[start, end], fps=fps, first=ids[0],
                          last=ids[-1], count=len(ids), pulse_s=round(pulse, 6),
                          compare_seek=len(observed) == 2), ensure_ascii=False), flush=True)
    return seg


def sample(tmp):
    path = ROOT / "samples" / "sample_source.mp4"
    for ti, channel in [(5.97, 0), (5.98, 0), (5.99, 1)]:
        output = tmp / f"原片-{ti}.mp4"
        seg = dict(abs_path=str(path), duration=18.042344, width=720, height=1280,
                   fps=25, has_audio=True, trim_in=ti, trim_out=7.5)
        tasks._render([seg], output)
        with av.open(str(output)) as movie:
            first = next(movie.decode(video=0)).to_image().getpixel((25, 25))
        assert np.argmax(first) == channel, (ti, first)
        print("非零时间戳样片", ti, "首帧 RGB", first, flush=True)


def fallback(tmp, seg):
    target = tmp / "回退.mp4"
    verify = dict(expected_dur=.7, width=seg["width"], height=seg["height"],
                  fps=seg["fps"], expect_audio=True)
    real_verify = tasks._verify_output
    calls = []

    def fail_once(path, **kwargs):
        calls.append(str(path))
        if len(calls) == 1:
            raise RuntimeError("模拟索引损坏后时长不符")
        real_verify(path, **kwargs)

    with patch.object(tasks, "_verify_output", fail_once):
        tasks._render_verified([seg], target, verify=verify, edit={})
    assert len(calls) == 2
    probe = utils.probe(target)
    next(s for s in probe["streams"] if s["codec_type"] == "video")["duration"] = ".1"
    with patch.object(utils, "probe", return_value=probe):
        try:
            tasks._verify_output(target, **verify)
        except RuntimeError as exc:
            assert "视频流时长" in str(exc)
        else:
            raise AssertionError("音频掩盖了画面短缺")
    assert cut.seek_input(Path("未知.ts"), 60)[1] == 0
    print("定位后自检异常已回退，未知容器直接从头解码")


def repeated(tmp):
    path = tmp / "半帧取整.mp4"
    markers(path, 320, 180, 25, 2)
    seg = dict(abs_path=str(path), width=320, height=180, has_audio=True, fps=25,
               duration=.7, source_duration=2, clip_in=.23, clip_out=.93)
    target = tmp / "同源十段.mp4"
    tasks._render([seg] * 10, target)
    duration = utils.duration(target)
    assert abs(duration - 7) <= .04
    with av.open(str(target)) as movie:
        samples = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
        points = np.flatnonzero(np.abs(samples) > .1)
        pulses = points[np.r_[True, np.diff(points) > 10000]] / movie.streams.audio[0].rate
    expected = np.arange(10) * .7 + .27
    assert len(pulses) == 10 and np.max(np.abs(pulses - expected)) < .003, pulses
    print("25 fps，十段 0.70 秒，实际总长", duration, "脉冲", pulses.round(5))


def main():
    with tempfile.TemporaryDirectory(prefix="wamx-帧号-") as folder:
        tmp = Path(folder).resolve()
        sample(tmp)
        repeated(tmp)
        seg = compare(tmp, 320, 180, 24)
        fallback(tmp, seg)
        compare(tmp, 1280, 720, 25)
        compare(tmp, 1920, 1080, 30)
        seg2 = compare(tmp, 320, 180, 60)
        compare(tmp, 320, 180, 60, variable=True)
        compare(tmp, 3840, 2160, 24, short=True)
        mixed = tmp / "混合帧率.mp4"
        tasks._render([seg, seg2], mixed)
        tasks._verify_output(mixed, width=320, height=180, fps=24, expected_dur=1.4, expect_audio=True)
        print("24+60 混拼真实时长", utils.duration(mixed))


if __name__ == "__main__":
    main()

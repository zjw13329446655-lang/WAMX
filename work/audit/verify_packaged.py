"""用真实安装资源离线验证窗口、转写和出片。只用标准库，在临时资料库执行。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def port_number():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def environment():
    clean = {k: v for k, v in os.environ.items()
             if not k.startswith(("QCMIX_", "WAMX_", "PYTHON", "FONTCONFIG_"))}
    clean.update(WAMX_UPDATE_DISABLE="1", WAMX_SKIP_SINGLE_INSTANCE="1", HF_HUB_OFFLINE="1")
    return clean


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def window(exe, data, maximized, native=False):
    data.mkdir()
    state = data / "window-state.json"
    state.write_text(json.dumps(dict(x=30, y=50, w=1060, h=690, maximized=maximized)), encoding="utf-8")
    port = port_number()
    env = dict(environment(), WAMX_PORT=str(port), WAMX_DATA_ROOT=str(data), WAMX_SHELL_SMOKE="1")
    if native:
        env["WAMX_GLASS"] = "native"
    subprocess.run([exe], cwd=exe.parent, env=env, check=True, timeout=135,
                   stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    logs = data / "logs"
    smoke = read(logs / "shell-smoke.json")
    log = (logs / "desktop-shell.log").read_text(encoding="utf-8")
    require(smoke["page_loaded"] and smoke["frame"] == "frameless", "页面加载或窗口样式异常")
    require(f":{port}/" in smoke["url"] and "使用 sidecar" in log, "未使用随包服务或隔离端口")
    probe = "max" if maximized else "ok"
    require("WAMX-IPC-PROBE-" + probe in log and read(state)["maximized"] == maximized,
            f"窗口没有正确响应 {probe}，请查看窗口状态和 IPC")
    if os.name == "nt":
        require("Windows Job Object 已关联" in log, "进程组未关联")
    if not native:
        require(smoke["glass"] == "brand" and smoke["material"] is None and
                "glass=brand" in smoke["url"], "默认窗口应使用固定背景，不能透出桌面")
    else:
        radius = 0 if maximized else 30
        require(smoke["glass"] == "native" and smoke["material"] == "vibrancy" and
                log.split("macOS vibrancy radius=")[-1].startswith(str(radius) + "pt"),
                f"原生圆角未同步为 {radius}pt")
    time.sleep(1)
    with socket.socket() as client:
        client.settimeout(2)
        require(client.connect_ex(("127.0.0.1", port)) != 0, "退出后端口仍占用")
    print("PASS", probe, smoke["glass"], smoke["material"], "IPC + exit", flush=True)
    return {"probe": probe, "glass": smoke["glass"], "material": smoke["material"]}


def render(resources, data, sample, version, commit):
    win = os.name == "nt"
    suffix = ".exe" if win else ""
    platform = "windows-amd64" if win else "macos-arm64"
    ffdir = resources / "tools/ffmpeg" / ("win-amd64" if win else "darwin-arm64")
    server = resources / "server" / ("wamx-server" + suffix)
    require(any((server.parent / "_internal/faster_whisper/assets").glob("*.onnx")), "缺少 VAD")
    require((resources / "models/whisper-medium/model.bin").stat().st_size > 1_400_000_000,
            "缺少 whisper-medium")
    port = port_number()
    url = f"http://127.0.0.1:{port}"
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def api(route, body=None, method=None):
        payload = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url + "/api/" + route, data=payload, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with client.open(req, timeout=20) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{route}: {exc.read(512).decode(errors='replace')}") from exc
        require(result.get("ok"), f"接口失败 {route}")
        return result["data"]

    def wait_for(route, busy, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            item = api(route)
            if not busy(item):
                return item
            time.sleep(0.5)
        raise TimeoutError(route)

    inputs = data / "input"
    inputs.mkdir(parents=True)
    shutil.copyfile(sample, inputs / "speech.mp4")
    env = dict(environment(), WAMX_SIDECAR="1", QCMIX_PORT=str(port),
               QCMIX_PROJECT_ROOT=str(resources), QCMIX_DATA_ROOT=str(data))
    proc = subprocess.Popen([server], cwd=resources, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        for _ in range(180):
            require(proc.poll() is None, f"服务退出 {proc.returncode}")
            try:
                if api("health")["ready"]:
                    break
            except urllib.error.URLError:
                pass
            time.sleep(0.5)
        else:
            raise TimeoutError("服务启动超时")
        info = api("version")
        for key, expected in [("version", version), ("build_commit", commit),
                              ("model", "whisper-medium"), ("build_platform", platform)]:
            require(info.get(key) == expected, f"{key} 不匹配 {info.get(key)}")
        require(Path(api("library/info")["root"]).resolve() == (data / "library").resolve(),
                "测试库隔离失败")
        with client.open(url + "/static/frame.js", timeout=10) as page:
            require(page.read() == (resources / "web/static/frame.js").read_bytes(), "窗口脚本版本不符")
        print("PASS", info["build_id"], platform, "isolated data + web", flush=True)
        api("scan", {"dir": str(inputs), "kind": "clip"})
        scan = wait_for("scan/status", lambda d: d["running"], 60)
        require(scan["added"] == 1, f"扫描失败 {scan.get('errors')}")
        clip = api("media?kind=clip")["items"][0]["id"]
        fw = api("frameworks", {"name": "WAMX-QA"})["id"]
        slot = api(f"frameworks/{fw}/slots", {"name": "Speech"})["id"]
        api(f"slots/{slot}/candidates", {"media_ids": [clip]})
        candidate = api(f"frameworks/{fw}")["slots"][0]["candidates"][0]
        api("candidates/" + str(candidate["id"]), {"letter": "a"}, method="PATCH")
        tid = api("tasks", {"items": [{"framework_id": fw, "count": 1, "ratios": ["9:16"]}],
                            "subtitle": {"gen": {"en": True}}})["id"]
        task = wait_for(f"tasks/{tid}", lambda d: d["status"] not in
                        {"done", "error", "partial", "cancelled", "interrupted"}, 480)
        require(task["status"] == "done" and task["done"] == 1, f"字幕出片失败 {task.get('log','')[-900:]}")
        transcript = list((data / "library/.asr").glob("*.json"))
        require(transcript and read(transcript[0]).get("text"), "未生成有效的转写文本")
        text = read(transcript[0])["text"]
        output = Path(api(f"tasks/{tid}/results")[0]["abs_path"])
        require(output.resolve().is_relative_to(data) and output.stat().st_size > 0, "成片路径异常")
        probe = subprocess.check_output([ffdir / ("ffprobe" + suffix), "-v", "error", "-show_entries",
                                         "stream=codec_type,width,height:format=duration", "-of", "json", output])
        streams = json.loads(probe)["streams"]
        require({"audio", "video"} <= {s["codec_type"] for s in streams}, "成片缺少音轨或画面")
        video = next(s for s in streams if s["codec_type"] == "video")
        require(video["width"] * 16 == video["height"] * 9, "成片比例异常")
        # 专用样片是深蓝纯色背景。抽帧确认画面出现实际的浅色字幕像素。
        pixels = subprocess.check_output([ffdir / ("ffmpeg" + suffix), "-v", "error", "-i", output,
                                          "-vf", "fps=2,scale=360:640,format=gray", "-f", "rawvideo", "-"])
        require(pixels and max(pixels) > 165, "成片没有可见字幕")
        print("PASS", text, video["width"], video["height"], "audio + burnt subtitles", flush=True)
        return {"build": info["build_id"], "platform": platform, "transcript": text,
                "video": video, "seconds": float(json.loads(probe)["format"]["duration"])}
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def validate(app, sample, version, commit):
    win = os.name == "nt"
    resources = app if win else app / "Contents/Resources"
    exe = app / ("WAMX.exe" if win else "Contents/MacOS/WAMX")
    with tempfile.TemporaryDirectory(prefix="wamx-qa-") as temp:
        root = Path(temp).resolve()  # macOS 的 /var 可能是 /private/var 的符号链接
        result = render(resources, root / "render", sample, version, commit)
        result["windows"] = [window(exe, root / str(m), m) for m in (False, True)]
        if not win:
            from fixtures.agent_packaged import run as check_connector
            result["connector"] = check_connector(app, root / "agent", version, commit)
            result["nativeOverride"] = [window(exe, root / f"native-{m}", m, native=True)
                                        for m in (False, True)]
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["app", "sample", "version", "commit"]:
        parser.add_argument(arg)
    args = parser.parse_args()
    print(json.dumps(validate(Path(args.app).resolve(), Path(args.sample).resolve(),
                              args.version, args.commit), ensure_ascii=False, indent=2))

"""WAMX 离线识别模型。发布包和本地验收使用同一组 SHA-256。"""
import argparse
import sys
import shutil
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from qcmix.model_files import FILES, MODEL, sha  # noqa: E402

SOURCES = (
    "https://huggingface.co/Systran/faster-whisper-medium/resolve/main/",
    "https://modelscope.cn/models/gpustack/faster-whisper-medium/resolve/master/",
)


def ensure_model(folder, fetch=False):
    for name, expected in FILES.items():
        path = folder / name
        if path.is_file() and sha(path) == expected:
            continue
        if not fetch:
            raise ValueError(f"发布模型缺失或校验失败 {path}")
        folder.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            pending = Path(temp) / name
            for url in SOURCES:
                try:
                    with urllib.request.urlopen(url + name, timeout=120) as data, pending.open("wb") as out:
                        shutil.copyfileobj(data, out, length=1024 * 1024)
                    if sha(pending) != expected:
                        raise ValueError("SHA-256 不匹配")
                    pending.replace(path)
                    break
                except (OSError, ValueError) as exc:
                    print(f"{url}{name} {type(exc).__name__}")
            else:
                raise RuntimeError(f"不能获取验收过的 {name}，停止出包")
    print("whisper-medium 已校验")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    ensure_model(Path(__file__).resolve().parents[1] / "models" / MODEL, parser.parse_args().fetch)

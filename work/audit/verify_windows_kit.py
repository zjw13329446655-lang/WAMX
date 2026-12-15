"""在交付端验证 Windows 套件和更新包结构，不执行 Windows 二进制。"""
import json
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import make_windows_kit as maker
import windows_build as runner


def verify(archive):
    with tempfile.TemporaryDirectory(prefix="kit-check-") as folder:
        base = Path(folder)
        with ZipFile(archive) as z:
            roots = {name.split("/")[0] for name in z.namelist()}
            assert len(roots) == 1
            z.extractall(base)
        kit = base / roots.pop()
        meta = json.loads((kit / "kit.json").read_text("utf-8"))
        version = meta["version"]
        assert kit.name == f"WAMX-{version}-Windows"
        assert {p.relative_to(kit).as_posix() for p in kit.rglob("*") if p.is_file()} == (
            set(meta["sha256"]) | {"kit.json"})
        runner.verify(kit, meta)
        print("PASS 套件逐文件 SHA-256", len(meta["sha256"]))
        assert (kit / "Build-WAMX.cmd").read_bytes().startswith(b"@echo off\r\n")
        for path in kit.glob("*.py"):
            compile(path.read_bytes(), path.name, "exec")
        assert (kit / "model/model.bin").stat().st_size > 1_400_000_000
        with ZipFile(kit / "source.zip") as src:
            assert src.comment.decode() == meta["commit"]
            expected = maker.git("ls-tree", "-r", "--name-only", "-z", meta["commit"],
                                 "--", *maker.SOURCES).decode().strip("\0").split("\0")
            assert set(expected) == {n for n in src.namelist() if not n.endswith("/")}
            assert "desktop/tauri/src-tauri/tauri.windows.conf.json" in expected
            assert src.testzip() is None
            assert all(not n.endswith((".key", ".pem", ".db", ".log", ".env")) for n in expected)
            assert json.loads(src.read("desktop/tauri/src-tauri/tauri.conf.json"))["version"] == version
            assert f'__version__ = "{version}"' in src.read("backend/qcmix/version.py").decode()
        print("PASS 源码与提交文件清单、版本一致", meta["commit"], len(expected))
        original = runner.ROOT, runner.OUT, runner.REPORT
        try:
            runner.ROOT, runner.OUT, runner.REPORT = kit, base / "out", {"success": False}
            runner.prepare_nsis({"LOCALAPPDATA": str(base / "local")})
            print("PASS 离线 NSIS 和 WebView2 引导程序目录")
            portable = base / "portable"
            for leaf in ("WAMX.exe", "server/wamx-server.exe", "server/BUILD-INFO.json",
                         "web/index.html", "models/skip", "tools/skip", "library/skip"):
                (portable / leaf).parent.mkdir(exist_ok=True, parents=True)
                (portable / leaf).write_text("fixture")
            runner.program_zip(portable, base / "program.zip")
            print("PASS 更新 ZIP 小型夹具与目录白名单")
            dest = runner.OUT / "test"
            dest.mkdir(parents=True)
            log = dest / "build.log"
            log.write_text(str(kit) + "\nhttps://example.invalid/path\nbuild error\n", encoding="utf-8")
            runner.report(dest, log)
            with ZipFile(runner.OUT / "WAMX-report.zip") as z:
                assert set(z.namelist()) == {"build-tail.txt", "report.json"}
                tail = z.read("build-tail.txt").decode()
                assert "build error" in tail and str(kit) not in tail and "example.invalid" not in tail
            print("PASS 失败时仍生成小报告，路径与网址已过滤")
        finally:
            runner.ROOT, runner.OUT, runner.REPORT = original


if __name__ == "__main__":
    verify(Path(sys.argv[1]))

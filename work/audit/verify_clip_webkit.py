"""macOS 系统 WebKit 联动。临时服务、合成素材、不持久 WKWebView，无 Tauri 或真实授权。"""
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import verify_p0_task_status as tasks


def main():
    if sys.platform != "darwin":
        raise SystemExit("需要 macOS 系统 WKWebView")
    output = Path(os.environ.get("WAMX_CLIP_SHOTS", tasks.ROOT / "work/ui-shots/clips")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="wamx-wk-") as tmp:
        root = tasks.CACHE = Path(tmp).resolve()
        lib = root / "library"
        os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                          QCMIX_OUTPUT_DIR=str(root / "out"))
        sys.path.insert(0, str(tasks.BACKEND))
        from qcmix import db, library
        assert db.LIBRARY_ROOT == lib and Path(db.__file__).resolve().parent.parent == tasks.BACKEND
        db.init_db()
        library.migrate()
        db.set_schema_version()
        sample = root / "展示视频.mp4"
        tasks.make_video(sample, 360, 640, 15)
        with db.connect() as conn:
            original = library.import_file(conn, sample, kind="video")
            fid = conn.execute("INSERT INTO frameworks(name) VALUES('系统播放器验证')").lastrowid
            sid = conn.execute("INSERT INTO slots(framework_id,name,position) VALUES(?,'开场',0)", (fid,)).lastrowid
            cid = conn.execute("INSERT INTO candidates(media_id,slot_id,position,letter) VALUES(?,?,0,'a')",
                               (original,sid)).lastrowid
        # 冷编译不占用临时端口，也不消耗 WebKit 交互的时限。
        swift = Path(__file__).with_name("clip_webkit.swift")
        executable = root / "clip-webkit"
        env = dict(os.environ, HOME=tmp, CFFIXED_USER_HOME=tmp, TMPDIR=tmp)
        start = time.monotonic()
        try:
            subprocess.run(["xcrun", "swiftc", "-module-cache-path", str(root/"module-cache"),
                            str(swift), "-o", str(executable)], check=True, env=env, timeout=240)
        except subprocess.TimeoutExpired:
            # The server and WKWebView have not started. A compiler error is still fatal.
            print("WAMX_WEBKIT_COMPILE_TIMEOUT_BEFORE_LAUNCH", flush=True)
            raise SystemExit(75) from None
        print(f"WKWebView fixture compiled in {time.monotonic() - start:.2f}s", flush=True)
        port = tasks.free_port()
        server = tasks.start_server(lib, port)
        try:
            proc = subprocess.run([str(executable), str(port), str(output)], env=env,
                                  text=True, capture_output=True, timeout=150)
            print(proc.stdout, flush=True)
            if proc.returncode:
                print(proc.stderr)
                raise SystemExit(proc.returncode)
            evidence = json.loads(next(line.removeprefix("WEBKIT_JSON ") for line in proc.stdout.splitlines()
                                       if line.startswith("WEBKIT_JSON ")))
            with sqlite3.connect(lib / "library.db") as conn:
                rows = conn.execute("""SELECT c.id,c.position,c.letter,m.source_id,m.clip_in,m.clip_out,m.duration
                                       FROM candidates c JOIN media_items m ON m.id=c.media_id ORDER BY c.position""").fetchall()
                assert conn.execute("SELECT COUNT(*) FROM clips").fetchone()[0] == 3
                assert len(rows) == 3 and rows[0][0] == cid and rows[0][1] == 0
                assert [r[2:6] for r in rows] == [("a",original,1.23,4.56),("b",original,6.2,9.8),
                                                   ("",original,1.24,4.56)], rows
                paths = [Path(row[0]) for row in conn.execute("SELECT abs_path FROM media ORDER BY id")]
                assert paths[0] == sample and len(set(paths)) == len(paths) == 3, paths
                assert all(p.parent == db.UPLOAD_DIR and p.read_bytes() == sample.read_bytes() for p in paths[1:])
            assert set(root.rglob("*.mp4")) == set(paths)
            data = dict(macOS=platform.mac_ver()[0],arch=platform.machine(),wkwebview=evidence,candidates=rows)
            (output/"webkit-results.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
            print("PASS macOS WKWebView 12.37 原地精裁、预览至 4.56、独立入库、复用、接替及连续分组", rows)
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()

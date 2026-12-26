"""音乐拖入并发重名、保留缺失路径、回滚与重试。仅合成静音和隔离库。"""
import gc
import io
import os
import sqlite3
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def run(root):
    os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(root / "library"),
                      WAMX_DATA_ROOT=str(root / "home"), WAMX_UPDATE_DISABLE="1",
                      QCMIX_OUTPUT_DIR=str(root / "out"), WAMX_JY_SESSION="")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from qcmix import db, library, music
    assert db.LIBRARY_ROOT == root / "library"
    db.init_db()
    library.migrate()
    db.set_schema_version()

    def upload(i):
        output = io.BytesIO()
        with wave.open(output, "wb") as w:
            w.setparams((1, 2, 8000, 8000, "NONE", ""))
            w.writeframes(bytes([i, 0]) * 8000)
        data = output.getvalue()
        with closing(db.connect()) as conn:
            item = music.save_music(conn, "音乐é.wav", data)
        return db.LIBRARY_ROOT / item["path"], data

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(upload, range(4)))
    assert len({p for p, _ in rows}) == 4
    assert all(p.read_bytes() == b for p, b in rows)
    rows[0][0].unlink()
    new, data = upload(5)
    assert new not in {p for p, _ in rows} and new.read_bytes() == data
    print("PASS 4 份并发同名独占落盘，内容逐一核对，缺失路径不复用")

    with closing(db.connect()) as conn:
        conn.execute("CREATE TRIGGER fail BEFORE INSERT ON music BEGIN SELECT RAISE(ABORT,'test'); END")
        files = set(db.MUSIC_DIR.iterdir())
        try:
            upload(6)
            raise AssertionError("insert should fail")
        except sqlite3.IntegrityError:
            pass
        assert set(db.MUSIC_DIR.iterdir()) == files
        conn.execute("DROP TRIGGER fail")
    original = library.publish_exclusive
    injected = []

    def publish(temp, dest):
        if not injected:
            dest.write_bytes(b"other writer")
            injected.append(dest)
        original(temp, dest)

    with patch.object(library, "publish_exclusive", publish):
        last, data = upload(7)
    assert injected[0].read_bytes() == b"other writer" and last.read_bytes() == data
    assert not list(db.MUSIC_DIR.glob(".upload-*"))
    print("PASS 回滚清理、同名抢占保留和改名重试，未留临时副本")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="wamx-music-drop-") as folder:
        try:
            run(Path(folder))
        finally:
            # Windows 删除临时库前先释放 SQLite 循环引用。
            gc.collect()

"""本地输出预设 API 验收。仅使用两个新建的临时素材库。"""
from __future__ import annotations

import gc
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

URL = "/api/settings/pack-presets"
EMPTY = dict(revision=0, profiles=[], bindings={})
FIRST, SECOND = "01ab" * 8, "cd23" * 8


def profile(pid, name):
    return dict(id=pid, name=name, settings=dict(
        taskVary=dict(speed=False, mirror=True, zoom=False, color=True),
        taskVaryLevels=dict(speed="std", mirror="half", zoom="light", color="strong"),
        taskNamePreset="custom", taskNameTpl="{框架}_{序号}", taskAudioNorm=False,
        taskFill="blur", taskCoverMode="sec", taskCoverSec="1.5",
        taskWatermark=dict(asset_id=None, position=5), taskWmScale="20", taskWmOpacity=50,
        taskCta=dict(asset_id="123", seconds=3),
        taskMusic=dict(enabled=True, mode="random", track_ids=[45, "46"], volume="0.12",
                       keep_original=True, loop=True, fade_in=.3, fade_out=1.5, trim_in=None, trim_out=None),
        taskSubtitle=dict(block=dict(en=False, style="crop", box=dict(x=0, y="74", w=100, h=15)),
                          gen=dict(en=True, size="m", pos="bottom", stroke=True, bg="none")),
    ))


def invalid(client, stored):
    cases = [
        ("revision", True), ("bindings", {"0": FIRST}), ("bindings", {"global": "0" * 32}),
        ("profiles.1.id", FIRST), ("profiles.1.id", "z" * 32), ("profiles.1.name", "  DEMO "),
        ("profiles.1.name", " "), ("profiles.1.name", "字" * 41), ("profiles.1.settings", {}),
    ]
    cases += [("profiles.0.settings." + key, value) for key, value in [
        ("taskNameTpl", " "), ("taskNameRules", []), ("taskNameTpl", "a" * 121),
        ("taskVary.zoom", "true"), ("taskWmScale", True), ("taskCoverSec", "NaN"),
        ("taskMusic.batch", []), ("taskMusic.clips", []), ("taskMusic.singles", []),
        ("taskMusic.track_ids", [2, "2"]), ("taskMusic.trim_in", 1), ("taskMusic.track_ids", []),
        ("taskSubtitle.block.box.h", 99), ("taskSubtitle.gen.pos", "x"),
    ]]
    for path, value in cases:
        body = deepcopy(stored)
        cursor = body
        *keys, last = path.split(".")
        for key in keys:
            cursor = cursor[int(key) if key.isdigit() else key]
        cursor[last] = value
        result = client.put(URL, json=body)
        assert result.status_code == 400, (path, result.text)
    assert client.get(URL).json()["data"] == stored
    print(f"PASS {len(cases)} 个非法请求被拒绝，上一版内容未改变")


def main(root):
    os.environ.update(QCMIX_DATA_ROOT=str(root), QCMIX_LIBRARY_DIR=str(root / "library"),
                      QCMIX_OUTPUT_DIR=str(root / "output"), WAMX_JY_SESSION="", WAMX_UPDATE_DISABLE="1")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from qcmix import api, db, pack_presets

    db.init_db()
    with db.connect() as conn:
        conn.execute("INSERT INTO frameworks(id,name) VALUES (12,'框架')")
    with TestClient(api.app) as client:
        assert client.get(URL).json() == dict(ok=True, data=EMPTY)
        request = dict(revision=0, profiles=[profile(FIRST, " Demo "), profile(SECOND, "单框架")],
                       bindings={"global": FIRST, "12": SECOND})
        response = client.put(URL, json=request)
        assert response.status_code == 200, response.text
        stored = response.json()["data"]
        assert stored["revision"] == 1 and stored["bindings"] == request["bindings"]
        settings = stored["profiles"][0]["settings"]
        assert stored["profiles"][0]["name"] == "Demo"
        assert settings["taskMusic"]["track_ids"] == [45, 46] and settings["taskCoverSec"] == 1.5
        assert settings["taskSubtitle"]["block"]["style"] == "crop" and settings["taskWmScale"] == 20
        invalid(client, stored)
        with patch.object(db, "DB_PATH", root / "second.db"):
            db.init_db()
            assert client.get(URL).json()["data"] == EMPTY
        assert client.get(URL).json()["data"] == stored
        print("PASS 双库隔离，统一和框架绑定，数字字符串归一，暂缺素材可存")
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.put(URL, json=stored), range(2)))
        assert sorted(r.status_code for r in responses) == [200, 409]
        with db.connect() as conn:
            conn.execute("DELETE FROM frameworks WHERE id=12")
        current = client.get(URL).json()["data"]
        assert current["revision"] == 2 and current["bindings"] == {"global": FIRST}
        assert client.put(URL, json=stored).status_code == 409
        assert client.put(URL, json=dict(EMPTY, revision=2)).json()["data"] == dict(EMPTY, revision=3)
        print("PASS 双窗口并发只有一份成功，已删除框架解除绑定，预设可全部删除")
        with db.connect() as conn:
            conn.execute("UPDATE settings SET value='broken' WHERE key=?", (pack_presets.KEY,))
        assert client.get(URL).status_code == 500 and client.put(URL, json=EMPTY).status_code == 500
        with db.connect() as conn:
            assert conn.execute("SELECT value FROM settings WHERE key=?", (pack_presets.KEY,)).fetchone()[0] == "broken"
        print("PASS 存量异常时保护原数据")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="wamx-pack-presets-") as tmp:
        main(Path(tmp).resolve())
        gc.collect()

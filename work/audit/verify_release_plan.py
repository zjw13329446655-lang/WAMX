"""T01–03、T15。只读使用归档公钥与项目历史，在临时 Git 库中生成样本。"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_plan as rp


class Samples:
    def __init__(self, folder):
        self.root = folder / "isolated"
        self.root.mkdir()
        self.git("init", "--quiet")
        # 在隔离库读取项目对象。所有写入仅在临时库，不改原仓库索引、引用或工作树。
        objects = rp._git(ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip()
        (self.root / ".git/objects/info/alternates").write_bytes((Path(objects).as_posix() + "\n").encode())
        self.original = self.manifest("0.9.13")
        self.previous = self.manifest("0.9.12")
        self.base = rp.cache.package("0.9.13").commit
        self.versions = {p: self.change(p, '"0.9.13"', '"0.9.14"') for p in rp.VERSION_FILES}

    def git(self, *args, data=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for role in ("AUTHOR", "COMMITTER"):
            env[f"GIT_{role}_NAME"] = "WAMX rehearsal"
            env[f"GIT_{role}_EMAIL"] = "rehearsal@example.invalid"
            env[f"GIT_{role}_DATE"] = "2000-01-01T00:00:00+0000"
        return subprocess.check_output(["git", *args], input=data, env=env, cwd=self.root).decode().strip()

    def manifest(self, version):
        entry = json.loads(rp.cache.HISTORY.read_bytes())[version]
        folder = self.root / version
        folder.mkdir()
        file = folder / "manifest.json"
        file.write_bytes((json.dumps(entry["manifest"], ensure_ascii=False, indent=2) + "\n").encode())
        (folder / "manifest.json.minisig").write_bytes(entry["signature"].encode())
        return file

    def change(self, path, before, after):
        text = rp._git(self.root, "show", self.base + ":" + path)
        if text.count(before) != 1:
            raise ValueError(f"{path} 样本输入不唯一")
        return text.replace(before, after)

    def commit(self, edits, parent=None):
        parent = parent or self.base
        self.git("read-tree", parent)
        for path, text in edits.items():
            if text is None:
                self.git("update-index", "--force-remove", "--", path)
            else:
                blob = self.git("hash-object", "-w", "--stdin", data=text.encode())
                self.git("update-index", "--add", "--cacheinfo", "100644", blob, path)
        return self.git("commit-tree", self.git("write-tree"), "-p", parent, "-m", "isolated plan fixture")

    def example(self, name, *, style_repo=None, replay_repo=None):
        if name == "replay":
            notes = json.loads(self.original.read_bytes())["notes"]
            return rp.build_plan(replay_repo or self.root, self.base, self.previous, notes=notes)
        if name == "style" and style_repo:
            head = rp._git(style_repo, "rev-parse", "HEAD").strip()
            return rp.build_plan(style_repo, head, self.original, notes="调整浮坞按钮阴影配色")
        path, old, new, notes = {
            "style": ("web/static/library.css", "rgba(16,40,72,.20)", "rgba(16,40,72,.21)", "调整浮坞按钮阴影配色"),
            "migration": ("backend/qcmix/db.py", "size + (8 << 20)", "size + (9 << 20)", "调整数据库迁移备份的剩余空间检查"),
            "updater": ("backend/qcmix/update.py", "DEFAULT_TIMEOUT = 8.0", "DEFAULT_TIMEOUT = 9.0", "调整更新器清单请求超时"),
        }[name]
        first = self.commit({path: self.change(path, old, new)})
        return rp.build_plan(self.root, self.commit(self.versions, first), self.original, notes=notes)


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.s = Samples(Path(folder.name))

    def plan(self, edits, **kwargs):
        return rp.build_plan(self.s.root, self.s.commit(edits), self.s.original, **kwargs)

    def test_T01_cumulative_and_freeze(self):
        plan = self.s.example("style")
        self.assertEqual((plan["level"], plan["version"], plan["blockers"]), ("L1", "0.9.14", []))
        self.assertEqual(len(plan["changes"]), 7)
        self.assertEqual(sum(r["reason"] == "仅产品版本号变化" for r in plan["rules"]), 6)
        for p, count in (("windows", 36), ("mac", 49)):
            regular = [t for t in plan["tests"] if t["platform"] == p and t["mode"] == "regression"]
            self.assertEqual(len(regular), count)
            self.assertTrue(all(t["required"] for t in regular))
            self.assertTrue(all(t["reason"] for t in plan["tests"]))
            expected = {f"{p}:B{i:02}" for i in range(1, 11)}
            self.assertTrue(expected <= set(plan["suggested"]))
            for item in ("layout", "verify_dock_geometry", "verify_selection_dock_ui", "verify_trim_controls_ui"):
                self.assertIn(f"{p}:{item}", plan["suggested"])
            self.assertNotIn(f"{p}:verify_clip_recovery", plan["suggested"])
        for key in ("mac:verify_clip_webkit", "mac:verify_trim_controls_ui", "windows:verify_trim_controls_ui"):
            self.assertIn(key, plan["suggested"])
            bad = json.loads(json.dumps(plan))
            bad["suggested"].remove(key)
            next(t for t in bad["tests"] if t["id"] == key)["suggested"] = False
            bad["digest"] = rp.plan_digest(bad)
            with self.assertRaisesRegex(ValueError, "跨模块验收缺项"):
                rp.verify_plan(bad)
        self.assertEqual({i["version"] for i in plan["history"] if i["suggested"]}, {"0.9.13"})
        with tempfile.TemporaryDirectory() as output:
            rp.freeze(plan, output)
            with self.assertRaises(FileExistsError):
                rp.freeze(plan, output)
            loaded = json.loads((Path(output) / "release-plan.json").read_bytes())
            rp.revalidate(loaded, self.s.root, self.s.original)
        bad = copy.deepcopy(plan)
        bad["notes"] += "涉及更新器"
        with self.assertRaises(ValueError):
            rp.verify_plan(bad)
        bad["digest"] = rp.plan_digest(bad)
        with self.assertRaises(ValueError):
            rp.revalidate(bad, self.s.root, self.s.original)

    def test_T02_data(self):
        plan = self.s.example("migration")
        self.assertEqual((plan["level"], plan["blockers"]), ("L3", []))
        self.assertEqual({i["version"] for i in plan["history"] if i["suggested"]},
                         {"0.9.11", "0.9.12", "0.9.13"})
        for p in rp.PLATFORMS:
            for item in ("verify_clip_recovery", "verify_library_paths", "history-db"):
                self.assertIn(p + ":" + item, plan["suggested"])
        schema = "backend/qcmix/db.py"
        self.assertEqual(self.plan({schema: self.s.change(schema, "SCHEMA_VERSION = 8", "SCHEMA_VERSION = 9")})["level"], "L4")

    def test_T03_updater_and_replay(self):
        for name in ("updater", "replay"):
            plan = self.s.example(name)
            self.assertEqual((plan["level"], plan["blockers"]), ("L4", []))
            self.assertEqual(plan["suggested"], plan["required"])
            self.assertEqual(len(plan["required"]), len(set(plan["required"])))
            self.assertTrue({"0.9.7", "0.9.10", "0.9.11", "0.9.12"} <= {i["version"] for i in plan["history"]})
            for item in ("windows:webview2", "mac:appkit", "windows:verify_windows_update:fresh",
                         "mac:verify_material_drop", "windows:verify_material_drop", "mac:verify_mac_tauri"):
                self.assertIn(item, plan["required"])
        self.assertEqual(sum(i["size"] for i in plan["history"] if i["platform"] == "windows"), 2307102556)
        self.assertIn("drop", plan["modules"])
        self.assertIn("work/audit/fixtures/webview_selection.js", plan["test_changes"])

    def test_T03_frame_probe_alone_requires_full_history(self):
        # A native window probe change must not inherit the selection-page L3 mapping.
        path = "web/static/frame.js"
        edit = self.s.change(path, 'win.setTitle("WAMX-IPC-PROBE");',
                             'win.setTitle("WAMX-IPC-PROBE-init");')
        plan = self.plan({path: edit}, notes="调整浮坞配色")
        self.assertEqual((plan["level"], plan["blockers"]), ("L4", []))
        self.assertEqual([c["paths"] for c in plan["changes"]], [[path]])
        self.assertEqual(plan["suggested"], plan["required"])
        self.assertTrue({"engineering", "release"} <= set(plan["modules"]))
        for platform in rp.PLATFORMS:
            for item in ("B03", "B09", "recovery", "assistant"):
                self.assertIn(platform + ":" + item, plan["suggested"])
        legacy = {f"windows:verify_windows_update:legacy:0.9.{v}" for v in (7, 10, 11, 12)}
        self.assertTrue(legacy <= set(plan["suggested"]))
        # Recomputing the transport checksum cannot turn an L4 omission into a valid plan.
        bad = copy.deepcopy(plan)
        bad["suggested"] = [k for k in bad["suggested"] if k not in legacy]
        for test in bad["tests"]:
            if test["id"] in legacy:
                test["suggested"] = False
        bad["digest"] = rp.plan_digest(bad)
        with self.assertRaisesRegex(ValueError, "全量验收不得缩减"):
            rp.verify_plan(bad)

    def test_T15_unknown_deleted_moved_shared(self):
        path = "backend/qcmix/selection.py"
        for edits in ({"backend/qcmix/unknown.py": "unknown"}, {"web/static/vendor/vue.global.prod.js": "changed"},
                      {path: None, "docs/moved.md": rp._git(self.s.root, "show", self.s.base + ":" + path)},
                      {"work/audit/verify_build_info.py": None}, {"work/audit/verify_new.py": "test"}):
            with self.subTest(edits=sorted(edits)):
                plan = self.plan(edits)
                self.assertEqual(plan["level"], "L4")
                self.assertEqual(plan["suggested"], plan["required"])
                if path in edits:
                    self.assertEqual(plan["changes"][0]["paths"], [path, "docs/moved.md"])

    def test_T15_unsigned_and_forked(self):
        fork = self.s.commit({"README.md": "branch"}, rp.cache.package("0.9.12").commit)
        with tempfile.TemporaryDirectory() as tmp:
            tamper = Path(tmp) / "manifest.json"
            tamper.write_bytes(self.s.original.read_bytes() + b" ")
            (Path(tmp) / "manifest.json.minisig").write_bytes(self.s.original.with_suffix(".json.minisig").read_bytes())
            for manifest in (None, tamper, self.s.original):
                plan = rp.build_plan(self.s.root, fork, manifest)
                self.assertTrue(plan["blockers"])
                self.assertEqual(plan["level"], "L4")
                self.assertEqual(plan["suggested"], plan["required"])
                with self.assertRaises(ValueError):
                    rp.revalidate(plan, self.s.root, self.s.original)

    def test_T15_new_files_functions_and_schema(self):
        def original(path):
            return rp._git(self.s.root, "show", self.s.base + ":" + path)

        for path, text in (
            ("web/static/theme.css", ".new-panel { padding: 5px; }"),
            ("web/static/music.js", "export const enabled = true;"),
            ("web/static/music.css", original("web/static/music.css") + "\n.new-panel { opacity:.1; }"),
            ("backend/qcmix/api.py", original("backend/qcmix/api.py") + "\ndef music_license_status(): return {}"),
            ("backend/qcmix/db.py", original("backend/qcmix/db.py").replace(
                "id INTEGER PRIMARY KEY AUTOINCREMENT", "id TEXT PRIMARY KEY")),
            ("backend/qcmix/library.py", self.s.change("backend/qcmix/library.py",
                "ALTER TABLE tasks ADD COLUMN music TEXT", "ALTER TABLE tasks ADD COLUMN music TEXT DEFAULT NULL")),
        ):
            with self.subTest(path=path):
                plan = self.plan({path: text})
                self.assertEqual((plan["level"], plan["blockers"]), ("L4", []))
                self.assertIn("mac:verify_license_ui", plan["suggested"])
        # CSS 已命中 trim 模块。说明中的业务改动仍应将其提到 L3。
        page = "web/static/video.css"
        edit = {page: self.s.change(page, "height:60vh;", "height:59vh;")}
        self.assertEqual(self.plan(edit)["level"], "L1")
        self.assertEqual(self.plan(edit, notes="精裁播放器交互调整")["level"], "L3")

    def test_engineering_entry_removal_blocks(self):
        plan = self.plan({"tools/release_plan.py": "new tool"})
        self.assertTrue(plan["blockers"])
        edits = {f"work/audit/verify_{name}.py": "test" for name in rp.ENGINEERING}
        edits.update({rp.SDK_TEST: "test", "tools/release_plan.py": "new tool"})
        complete = self.s.commit(edits)
        plan = rp.build_plan(self.s.root, complete, self.s.original)
        self.assertEqual(plan["blockers"], [])
        self.assertIn("mac:test_release_parts", plan["required"])
        self.assertNotIn("windows:test_release_parts", plan["required"])
        # 保留原定项，列明缺失并阻断，即使余下入口均成功。
        for omitted in ("work/audit/verify_release_recovery.py", rp.SDK_TEST):
            with self.subTest(omitted=omitted):
                head = self.s.commit({omitted: None}, complete)
                missing = rp.build_plan(self.s.root, head, self.s.original)
                self.assertEqual(missing["required"], plan["required"])
                self.assertIn(omitted, str(missing["blockers"]))
                with self.assertRaises(ValueError):
                    rp.revalidate(missing, self.s.root, self.s.original)

    def test_platform_drift_and_resealed_omission(self):
        # 数量保持 36，改换其中一项的适用平台仍然失败。
        catalog = json.loads(rp.CATALOG.read_bytes())
        group = catalog["groups"]["ui"]
        group["both"][0], group["local"][0] = group["local"][0], group["both"][0]
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "catalog.json"
            file.write_text(json.dumps(catalog))
            with patch.object(rp, "CATALOG", file), self.assertRaisesRegex(ValueError, "windows:verify_interactions_ui"):
                self.plan(self.s.versions)
        plan = self.s.example("style")
        for direction in ("mac", "windows"):
            bad = copy.deepcopy(plan)
            key = direction + ":verify_selection_dock_ui"
            for field in ("required", "suggested"):
                bad[field].remove(key)
            bad["tests"] = [t for t in bad["tests"] if t["id"] != key]
            bad["digest"] = rp.plan_digest(bad)
            with self.assertRaises(ValueError):
                rp.verify_plan(bad)
        old = copy.deepcopy(plan)
        old["rules_version"] = "1.0"
        old.pop("engineering")
        old["digest"] = rp.plan_digest(old)
        rp.verify_plan(old)
        with self.assertRaises(ValueError):
            rp.revalidate(old, self.s.root, self.s.original)

    def test_versions_never_mask_unrelated_edits(self):
        for path, text in self.s.versions.items():
            if path.endswith(".json"):
                obj = json.loads(text)
                obj["permissions"] = ["changed"]
                changed = json.dumps(obj)
            elif path.endswith("Cargo.lock"):
                changed = re.sub(r'(?m)^version = "[^"]+"', 'version = "123.4.5"', text, count=1)
            elif path.endswith(".py"):
                changed = text.replace('"stable"', '"test"')
            else:
                changed = text.replace('name = "', 'name = "other-', 1)
            with self.subTest(path=path):
                self.assertEqual(self.plan({**self.s.versions, path: changed})["level"], "L4")
        inconsistent = self.plan({"pyproject.toml": self.s.versions["pyproject.toml"]})
        self.assertTrue(inconsistent["blockers"])

    def test_docs_scripts_notes_and_policy(self):
        docs = {"docs/sample.md": "manual"}
        plan = self.plan(docs)
        self.assertEqual(plan["level"], "L0")
        self.assertEqual(plan["history"], [])
        self.assertFalse(any(t["required"] and t["mode"] == "base" for t in plan["tests"]))
        script = self.plan({"work/audit/verify_selection_dock_ui.py": "sample"})
        self.assertIn("windows:verify_selection_dock_ui", script["required"])
        self.assertEqual(self.plan(docs, notes="同步更新签名协议")["level"], "L4")
        self.assertEqual(self.plan(docs, minimum=3)["level"], "L3")
        self.assertEqual(self.plan(docs, full=True)["suggested"], self.plan(docs, full=True)["required"])
        api = "backend/qcmix/api.py"
        plan = self.plan({api: self.s.change(api, "def api_update_check(force: bool = False)", "def api_update_check(force: bool = True)")})
        self.assertEqual(plan["level"], "L4")
        self.assertIn("api_update_check", plan["rules"][0]["functions"])

    def test_catalog(self):
        reference = self.s.example("replay")
        catalog = json.loads(rp.CATALOG.read_bytes())
        active = {t["script"] for t in reference["tests"] if t["script"]}
        retired = {catalog["entry"].format(name=n) for n in catalog["retired"]}
        source = set(rp._git(ROOT, "ls-tree", "-r", "--name-only", self.s.base, "--", "work/audit").splitlines())
        self.assertEqual(active | retired, {v for v in source if re.fullmatch(r"work/audit/verify_[^/]+\.py", v)})
        windows = {Path(t["script"]).stem for t in reference["tests"]
                   if t["platform"] == "windows" and t["mode"] == "regression"}
        yaml = rp._git(ROOT, "show", self.s.base + ":.github/workflows/windows-build.yml")
        self.assertEqual(windows, set(re.findall(r"'(verify_\w+)'", yaml)))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--examples":
        out = Path(sys.argv[2])
        repos = list(map(Path, sys.argv[3:]))
        with tempfile.TemporaryDirectory() as folder:
            samples = Samples(Path(folder))
            for case in ("style", "migration", "updater", "replay"):
                plan = samples.example(case, **dict(zip(("style_repo", "replay_repo"), repos)))
                if plan["blockers"]:
                    raise ValueError(plan["blockers"])
                rp.freeze(plan, out / case)
                print(case, plan["candidate"], plan["level"], plan["digest"])
    else:
        unittest.main(verbosity=2)

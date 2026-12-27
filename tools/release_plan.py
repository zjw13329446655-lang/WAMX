"""从已验签的 stable 与完整候选提交生成只读对照计划。建议项不会缩减正式必测清单。"""
from __future__ import annotations

import argparse
import ast
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib

import release_cache as cache

ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path(__file__).with_name("release_tests.json")
TAURI = "desktop/tauri/src-tauri/"
VERSION_FILES = (
    "backend/qcmix/version.py", "pyproject.toml", "desktop/tauri/package.json",
    TAURI + "Cargo.toml", TAURI + "Cargo.lock", TAURI + "tauri.conf.json",
)
PLATFORMS = ("windows", "mac")
ENGINEERING = {"release_cache", "release_ci", "release_plan", "release_recovery"}
SHA = re.compile("[0-9a-f]{40}")
# 仅登记实际审阅的文件，新增业务入口不能因目录相同而自动降级。
BACKEND = {
    "db": "storage", "library": "library storage", "media_paths": "storage", "relink": "storage",
    "material_drop": "drop", "clips": "trim storage", "clip_export": "export", "edit_record": "delivery storage",
    "music": "music", "selection": "selection", "results_ops": "delivery storage", "naming": "delivery",
    "tasks": "delivery av", "jianying": "jianying", "otio_timeline": "jianying", "otioz": "jianying",
    "assets": "av", "concat": "av", "cut": "av", "segmentation": "av", "asr": "subtitle",
    "subtitles": "subtitle", "transcribe": "subtitle", "model_files": "subtitle release",
    "windows_update": "release", "mac_update": "release", "minisign": "release",
    "_ed25519": "release", "update": "release", "build_info": "release",
}
PAGES = {
    "library": "library dock drop selection trim", "clip-export": "export", "video": "trim",
    "music": "music", "production": "selection delivery music subtitle", "frame": "selection",
    "jianying": "jianying", "license": "license", "update": "release", "splash": "ui license",
    "ui-interactions": "ui dock library selection", "theme": "ui", "access": "ui license",
    "workbench": "ui library selection", "style": "ui library trim selection music delivery subtitle jianying",
    "tokens": "ui library trim selection music delivery subtitle jianying",
}
# 对跨域 API 取修改前后函数的并集；公共初始化、未识别函数均回到全量。
API_RULES = {
    r"api_(update|version)": "release", r"_?music_|_(norm_music|check_music)": "music av",
    r"(folders|.*_folder|tags|.*_tag|_tag_|_check_order)": "library dock music selection",
    r"(framework|slot|_fw_)": "selection", r"(candidate|save_clip|_write_selection)": "trim storage",
    r"(relink|.*_relink|media_|.*_media|scan|.*_scan|library_|split|_split|thumb|_thumbnail)": "storage library",
    r"upload": "drop", r"_(norm_)?subtitle": "subtitle", r"(assets_|_norm_watermark|_norm_cta)": "av",
    r"(task|result|naming|planned_name|_task|_check_name|_check_packaging|.*_output_setting)": "delivery selection av",
}
NOTES = {
    "投递|拖放|拖入": "drop", "浮坞|配色|图标|间距|样式": "ui dock", "选材|预检|框架": "selection",
    "精裁|裁点|裁剪": "trim", "音乐|选曲|配乐": "music", "迁移|历史引用|存储结构|数据库": "storage",
    "字幕|转写|模型": "subtitle", "音画|渲染": "av", "剪映|时间轴": "jianying",
    "导出|导出位置": "export", "多选|标签|筛选|批量改名": "library", "授权|激活|试用": "license",
    "签名|签发|更新器|更新助手|更新协议|安装器|分发策略": "release",
}


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def plan_digest(plan):
    return _hash({k: v for k, v in plan.items() if k != "digest"})


def _git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE).decode()


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("重复 JSON 字段")
    return dict(pairs)


def _version(path, text):
    """解析产品自身版本，返回产品版本和去除该字段后的其余结构。"""
    if path.endswith(".py"):
        doc = ast.parse(text)
        field, = [n for n in doc.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                  and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "__version__"]
        version = ast.literal_eval(field.value)
        field.value = ast.Constant(None)
        normalized = ast.dump(doc)
    else:
        if path.endswith(".json"):
            doc = json.loads(text, object_pairs_hook=_unique)
            subject = doc
        else:
            doc = tomllib.loads(text)
            if path.endswith("Cargo.lock"):
                subject, = [p for p in doc["package"] if p["name"] == "wamx-shell" and "source" not in p]
            else:
                subject = doc["project" if path == "pyproject.toml" else "package"]
        version = subject.pop("version")
        normalized = _hash(doc)
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("应用版本号无效")
    return version, normalized


def _versions(repo, ref):
    records = {path: _version(path, _git(repo, "show", f"{ref}:{path}")) for path in VERSION_FILES}
    version, = {v for v, _ in records.values()}
    return version, records


def _changes(repo, base, head):
    # -z 保留非 ASCII、空格和换行。重命名的旧路径和新路径均需分类。
    stream = iter(_git(repo, "diff", "--raw", "--no-abbrev", "-M", "-z", base, head, "--").split("\0")[:-1])
    for meta in stream:
        before, after, _, _, status = meta[1:].split()
        paths = [next(stream)]
        if status[0] in "RC":
            paths.append(next(stream))
        yield {"status": status, "paths": paths, "modes": [before, after]}


def _api_changes(repo, base, head, path):
    def definitions(ref):
        tree = ast.parse(_git(repo, "show", f"{ref}:{path}"))
        funcs = {}
        others = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name not in funcs:
                funcs[node.name] = ast.dump(node)
            else:
                others.append(ast.dump(node))
        return funcs, others
    old, old_public = definitions(base)
    new, new_public = definitions(head)
    names = sorted(n for n in old.keys() | new.keys() if old.get(n) != new.get(n))
    modules = set()
    if old_public != new_public or not names:
        modules.add("release")
    for name in names:
        matched = [m for pattern, m in API_RULES.items() if re.match(pattern, name)]
        modules.update(" ".join(matched or ["release"]).split())
    return names, modules


def _dock_style(text):
    """仅忽略明确属于浮坞的小范围外观值。选择器、交互和其他页面保持逐字比较。"""
    def normalize(match):
        selector, props = match.groups()
        if not all(re.search(r"\.lib-(?:selection-dock|dock-)", s) for s in selector.split(",")):
            return match[0]
        props = re.sub(r"\b(color|background-color|box-shadow|height|width|padding|margin):"
                       r"(?![^;{}]*url\()[\w.,# %()\-]+;", r"\1:;", props)
        return selector + "{" + props + "}"
    return re.sub(r"([^{}]+)\{([^{}]*)\}", normalize, text)


def _classify(path, change, versions, groups, repo, base, head):
    def hit(names, why, level=None):
        modules = sorted(set(names.split()))
        risk = max((groups[m]["risk"] for m in modules), default=0)
        return dict(path=path, level=risk if level is None else level, modules=modules, reason=why)

    if set(change["modes"]) - {"000000", "100644", "100755"}:
        return hit("release", "文件类型异常或涉及符号链接")
    if change["status"] == "M" and len(set(change["modes"])) != 1:
        return hit("release", "文件执行权限发生变化")
    if path in VERSION_FILES:
        if (versions and change["status"] == "M" and len(set(change["modes"])) == 1
                and versions[0][path][0] != versions[1][path][0] and versions[0][path][1] == versions[1][path][1]):
            return hit("", "仅产品版本号变化", 1)
        return hit("release", "产品版本之外的配置、依赖或打包变化")
    if path in ("README.md", "DESIGN.md") or (path.startswith("docs/") and path.endswith(".md")):
        return hit("", "独立文档")
    if path.startswith("work/audit/"):
        return hit("", "独立记录测试代码，另选对应自测")
    if change["status"][0] in "DR":
        return hit("release", "业务入口删除或移动，无法排除旧入口引用")
    if path.startswith("backend/qcmix/") and path.endswith(".py"):
        name = path.removeprefix("backend/qcmix/").removesuffix(".py")
        if name == "api" and change["status"] == "M":
            funcs, modules = _api_changes(repo, base, head, path)
            return {**hit(" ".join(modules), "API 函数及公共依赖交叉核对"), "functions": funcs}
        if name in BACKEND:
            if name == "db" and change["status"] == "M":
                diff = _git(repo, "diff", "-U0", base, head, "--", path)
                if re.search(r"^[+-].*(SCHEMA_VERSION\s*=|DROP TABLE|ALTER TABLE|CREATE TABLE)", diff, re.I | re.M):
                    return hit("storage release", "数据代际或表结构变化")
            return hit(BACKEND[name], "后端模块及关联链路")
    if path.startswith("web/static/") and path.endswith((".js", ".css")):
        page = path.removeprefix("web/static/").rsplit(".", 1)[0]
        if page in PAGES:
            if path.endswith(".css") and change["status"] == "M":
                if page == "library" and _dock_style(_git(repo, "show", f"{base}:{path}")) == _dock_style(
                        _git(repo, "show", f"{head}:{path}")):
                    return hit("ui dock", "浮坞局部颜色、尺寸与间距", 1)
                if re.search(r"^[+-].*(@import|url\(|pointer-events|visibility:|display:)",
                             _git(repo, "diff", "-U0", base, head, "--", path), re.I | re.M):
                    return hit("ui release", "样式涉及外部资源、可见性或交互")
                return hit("ui " + PAGES[page], "界面样式与受影响页面", 1)
            return hit(PAGES[page], "页面逻辑或资源增删")
    if path in ("web/index.html", "web/static/app.js", "design/design-tokens.css"):
        return hit("ui release", "跨模块模板、全局样式或公共依赖变化")
    if path.startswith("vendor/margin-license/"):
        return hit("license", "授权依赖变化")
    if path.startswith(("tools/", ".github/", "desktop/tauri/")) or path.endswith(".spec"):
        return hit("release engineering", "安装、桌面壳、工具或工作流变化")
    return hit("release", "文件无映射或公共依赖影响不明，执行全量")


def _baseline(manifest, key):
    from release_pipeline import signed_manifest
    if not manifest:
        raise ValueError("缺少清单")
    path = Path(manifest)
    if path.is_dir():
        path /= "manifest.json"
    body = path.read_bytes()
    signature = path.with_name(path.name + ".minisig").read_bytes()
    doc = signed_manifest(body, signature, key)
    head = doc["build"]["build_commit"]
    if not SHA.fullmatch(head) or len(doc["files"]) != 4:
        raise ValueError("基线提交或四包不完整")
    return head, doc["version"], hashlib.sha256(body).hexdigest(), path.parent


def _suite_records(catalog, scripts):
    path = catalog["entry"].format
    for module, group in catalog["groups"].items():
        for slot in ("both", "local", "extra"):
            for name in group.get(slot, []):
                mode = "special" if slot == "extra" else "regression"
                for platform in PLATFORMS if slot == "both" else ("mac",):
                    yield platform, name, module, mode, path(name=name)
    for name in sorted(ENGINEERING):
        if path(name=name) in scripts:
            for platform in PLATFORMS:
                yield platform, name, "engineering", "engineering", path(name=name)


def _test_list(catalog, suites, modules, changes, level, full, current):
    """按平台、入口、模式和来源版本唯一登记。L0 不产生正式包。"""
    entries = []
    affected = {p for c in changes for p in c["paths"] if p.startswith("work/audit/")}
    all_tests = level == 4 or full
    product = level > 0 or full

    def add(platform, name, module, mode, needed, why, script="", source="", command="", needs=()):
        selected = all_tests or needed
        if not selected:
            why = f"未命中 {module} 关联模块或历史分界（{why}）"
        elif all_tests and not needed:
            why = "手动全量" if full else "L4 全量兜底"
        if script and command.startswith("--"):
            command = f"python {script} {command}"
        entries.append(dict(id=platform + ":" + name, platform=platform, module=module, mode=mode,
                            script=script, source=source, command=command, needs=list(needs),
                            output="退出码、尝试号、日志及实物摘要" if script else "逐项验收记录与证据摘要",
                            required=product or selected, suggested=selected, reason=why))

    for platform in PLATFORMS:
        add(platform, "static", "engineering", "static", True, "累计差异静态检查",
            command="git diff --check {baseline} {candidate}")
        for name, why in catalog["base"].items():
            add(platform, name, "base", "base", product, why, needs=["candidate"])
        for module, records in catalog["manual"].items():
            for name, rule in records.items():
                scope, why = rule.split("|")
                if scope in ("both", platform):
                    add(platform, name, module, "special", product and
                        (module in modules or name in ("dmg", "assistant", "routing")), why, needs=["candidate"])
        if platform == "windows":
            add(platform, "cargo-test", "release", "native", product, "桌面壳单元测试",
                command="cargo test --locked --manifest-path " + TAURI + "Cargo.toml")
            add(platform, "verify_windows_update:fresh", "release", "fresh", product, "全新安装与 WebView2",
                "work/audit/verify_windows_update.py", command="--job fresh {dest} {out}", needs=["candidate"])
    for platform, name, module, mode, path in suites:
        changed = path in affected
        chosen = module in modules or (product and name in
                ("build_info", "update_core", "release_pipeline", "release_journey", "windows_update", "update_gate"))
        reason = "测试入口本身变化" if changed else catalog["groups"][module]["title"] + "及其依赖"
        if chosen and module not in modules:
            reason = "双端发布基础项的常驻回归"
        args = catalog["arguments"].get(name, "")
        add(platform, "verify_" + name, module, mode, changed or chosen, reason, path,
            command=("python " + path + " " + args).rstrip(),
            needs=["candidate"] if mode == "special" and name in ("mac_tauri", "packaged") else ["plan"])

    for platform in PLATFORMS:
        versions = ["0.9.11", "0.9.12"] if platform == "mac" else ["0.9.7", "0.9.10", "0.9.11", "0.9.12"]
        for version in dict.fromkeys([*versions, current]):
            if not version:
                continue
            mode = "current" if version == current else "legacy"
            why = {"0.9.7": "早期覆盖与底层替换，客户端仍分发 EXE", "0.9.10": "原生助手分界",
                   "0.9.11": "v7 历史引用", "0.9.12": "v8 迁移分界"}[version] if mode == "legacy" else "当前线上版"
            needed = product and (mode == "current" or "release" in modules or
                                  ("storage" in modules and version in ("0.9.11", "0.9.12")))
            windows = platform == "windows"
            name = "verify_windows_update" if windows else "upgrade"
            add(platform, f"{name}:{mode}:{version}", "release", mode, needed, why,
                "work/audit/verify_windows_update.py" if windows else "", version,
                f"--job {version} {{dest}} {{out}}" if windows else "", ["candidate", f"history:{version}"])
    return entries


def _history(entries, folder, public_key, manifest_hash):
    packages = []
    for t in entries:
        version = t["source"]
        if not version or not t["required"]:
            continue
        current = t["mode"] == "current"
        kinds = ("program", "installer") if current or version == "0.9.12" else ("program",)
        for kind in kinds:
            item = cache.package(version, kind, t["platform"], folder if current else None, public_key=public_key)
            if current and item.manifest_sha256 != manifest_hash:
                raise ValueError("准备计划时基线发生变化")
            packages.append(dict(**asdict(item), purpose=t["id"], required=True, suggested=t["suggested"]))
    return packages


def build_plan(repo, candidate, manifest, *, notes="", minimum=0, full=False,
               public_key=cache.update.UPDATE_PUBLIC_KEY):
    """对 git 对象做只读分析，不执行候选代码，不引用工作区差异。"""
    if not isinstance(candidate, str) or not SHA.fullmatch(candidate):
        raise ValueError("需要完整候选提交")
    try:
        if _git(repo, "rev-parse", "--verify", candidate + "^{commit}").strip() != candidate:
            raise ValueError("候选必须指向提交")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("无法定位候选提交") from exc
    if type(minimum) is not int or minimum not in range(5) or type(full) is not bool or not isinstance(notes, str):
        raise ValueError("计划参数无效")
    catalog = json.loads(CATALOG.read_bytes(), object_pairs_hook=_unique)
    groups = catalog["groups"]
    blockers = []
    base = current = manifest_hash = version = ""
    folder = None
    changes, rules = [], []
    versions = None
    scripts = set(_git(repo, "ls-tree", "-rz", "--name-only", candidate, "--", "work/audit").split("\0"))
    scripts = {p for p in scripts if re.fullmatch("work/audit/verify_[^/]+[.]py", p)}
    suites = list(_suite_records(catalog, scripts))
    known = {s[-1] for s in suites}
    retired = {catalog["entry"].format(name=n) for n in catalog["retired"]}
    if known - scripts:
        blockers.append("候选缺失验收入口 " + "、".join(sorted(known - scripts)))
    if scripts - known - retired:
        blockers.append("新增测试无映射 " + "、".join(sorted(scripts - known - retired)))
    errors = (ValueError, TypeError, OSError, KeyError, SyntaxError, AttributeError, subprocess.CalledProcessError)
    try:
        base, current, manifest_hash, folder = _baseline(manifest, public_key)
    except errors as exc:
        blockers.append("基线缺失或验签失败 " + type(exc).__name__)
    try:
        version, new = _versions(repo, candidate)
    except errors:
        blockers.append("候选六处版本未能解析或不一致")
    if base:
        try:
            _git(repo, "merge-base", "--is-ancestor", base, candidate)
            changes = list(_changes(repo, base, candidate))
        except errors:
            blockers.append("基线提交缺失、浅克隆或历史分叉，不能证明累计范围")
        try:
            old_version, old = _versions(repo, base)
            if current != old_version:
                blockers.append("签名清单和基线源码版本不一致")
            elif version:
                versions = old, new
        except errors:
            blockers.append("基线源码六处版本未能解析或不一致")

    for change in changes:
        for path in change["paths"]:
            try:
                rules.append(_classify(path, change, versions, groups, repo, base, candidate))
            except errors:
                rules.append(dict(path=path, level=4, modules=["release"], reason="无法解析，执行全量"))
    changed_tests = sorted({r["path"] for r in rules if r["path"].startswith("work/audit/")})
    # 测试改动不得掩盖产品变动，额外覆盖修改的套件。夹具改变时做完整演练。
    direct = {m for r in rules for m in r["modules"]}
    direct.update(m for _, _, m, _, script in suites if script in changed_tests)
    if set(changed_tests) - known - retired:
        rules.append(dict(path="work/audit/", level=4, modules=["engineering"], reason="共享夹具或测试依赖变化"))
        direct.add("engineering")
    for pattern, names in NOTES.items():
        if re.search(pattern, notes):
            extra = set(names.split()) - direct
            if extra:
                rules.append(dict(path="更新说明", modules=sorted(extra),
                                  level=max(groups[m]["risk"] for m in extra), reason=f"说明补充命中 {pattern}"))
                direct.update(extra)
    if minimum > max((r["level"] for r in rules), default=0):
        direct.update(m for m, g in groups.items() if g["risk"] <= minimum)
        rules.append(dict(path="人工提级", modules=sorted(direct), level=minimum, reason="操作员指定最低风险等级"))
    modules = direct | {m for d in direct for m in groups[d].get("also", [])}
    level = max([minimum] + [r["level"] for r in rules])
    if blockers:
        level = 4
    entries = _test_list(catalog, suites, modules, changes, level, full, current)
    try:
        history = _history(entries, folder, public_key, manifest_hash)
    except errors as exc:
        blockers.append("历史包来源缺失或身份无效 " + type(exc).__name__)
        level, history = 4, []
        entries = _test_list(catalog, suites, modules, changes, level, full, current)

    plan = dict(schema=1, rules_version=catalog["version"], catalog_sha256=_hash(catalog),
                planner_sha256=hashlib.sha256(Path(__file__).read_text("utf-8").encode()).hexdigest(),
                candidate=candidate, version=version, baseline=base, baseline_version=current,
                manifest_sha256=manifest_hash, notes=notes.strip(), changes=changes, test_changes=changed_tests,
                rules=rules, minimum=minimum, mode="full" if full else "shadow", level=f"L{level}",
                modules=sorted(modules), tests=entries, history=history, blockers=blockers,
                required=[t["id"] for t in entries if t["required"]],
                suggested=[t["id"] for t in entries if t["suggested"]],
                post_release=catalog["post_release"] if level else [])
    plan["digest"] = plan_digest(plan)
    verify_plan(plan)
    return plan


def verify_plan(plan):
    """校验传输完整性。签发前必须另行调用 revalidate 复算来源。"""
    try:
        if plan["digest"] != plan_digest(plan) or plan["schema"] != 1:
            raise ValueError("验收计划摘要或结构已变化")
        ids = [t["id"] for t in plan["tests"]]
        if len(ids) != len(set(ids)) or not SHA.fullmatch(plan["candidate"]):
            raise ValueError("测试重复或候选提交无效")
        for which in ("suggested", "required"):
            if plan[which] != [t["id"] for t in plan["tests"] if t[which] is True]:
                raise ValueError("计划项目与明细不匹配")
        if not set(plan["suggested"]).issubset(plan["required"]):
            raise ValueError("对照模式缺少建议项")
        if plan["level"] != "L0":
            expected = {f"{p}:B{i:02}" for p in PLATFORMS for i in range(1, 11)}
            if not expected.issubset(plan["suggested"]):
                raise ValueError("基础验收缺项")
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("验收计划字段无效") from exc


def revalidate(plan, repo, manifest, *, public_key=cache.update.UPDATE_PUBLIC_KEY):
    verify_plan(plan)
    try:
        if plan["blockers"] or plan["level"] == "L0":
            raise ValueError("存在来源阻断或本轮不发版")
        actual = build_plan(repo, plan["candidate"], manifest, notes=plan["notes"], minimum=plan["minimum"],
                            full=plan["mode"] == "full", public_key=public_key)
    except (OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise ValueError("无法从受信来源复算计划") from exc
    if actual != plan:
        raise ValueError("基线、候选、规则或执行范围与冻结计划不符")


def summary(plan):
    lines = ["# WAMX 双端验收计划", "",
             f"**{plan['level']} · {'手动全量' if plan['mode'] == 'full' else '对照模式'}**　"
             f"执行 {len(plan['required'])} 项，建议 {len(plan['suggested'])} 项。"
             "建议仅供复核，未启用自动缩减。", "",
             f"- 基线 {plan['baseline_version']} `{plan['baseline']}`",
             f"- 候选 {plan['version']} `{plan['candidate']}`",
             f"- 规则 {plan['rules_version']}，计划摘要 `{plan['digest']}`",
             f"- 累计变化 {len(plan['changes'])} 项，涉及测试 {len(plan['test_changes'])} 个路径",
             "- 影响模块 " + "、".join(plan["modules"]), ""]
    lines += ["**阻断** " + issue for issue in plan["blockers"]]
    if plan["level"] == "L0":
        lines.append("本轮不签发。")
    lines += ["", "## 选测依据", ""]
    for reason in sorted({r["reason"] for r in plan["rules"]}):
        paths = [r["path"] for r in plan["rules"] if r["reason"] == reason]
        lines.append(f"- {reason}（{len(paths)}）　" + "、".join(paths[:3]) + ("等" if len(paths) > 3 else ""))
    lines += ["", "## 执行与建议", "", "| 平台 | 基础 | 普通回归 | 其他 | 建议暂省 |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for p in PLATFORMS:
        rows = [t for t in plan["tests"] if t["required"] and t["platform"] == p]
        base = sum(t["mode"] == "base" for t in rows)
        normal = sum(t["mode"] == "regression" for t in rows)
        omit = sum(not t["suggested"] for t in rows)
        lines.append(f"| {p} | {base} | {normal} | {len(rows)-base-normal} | {omit} |")
    lines += ["", f"历史包共 {len(plan['history'])} 个，合计 {sum(i['size'] for i in plan['history']):,} 字节。",
              "逐项运行模式、依赖、来源、选中和省略原因见 [冻结计划](release-plan.json)。",
              "B10 线上回读和升级复核需另行留证。"]
    return "\n".join(lines) + "\n"


def freeze(plan, out):
    verify_plan(plan)
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    for name, contents in [("release-plan.json", json.dumps(plan, ensure_ascii=False, indent=2) + "\n"),
                           ("发布验收计划.md", summary(plan))]:
        with (out / name).open("xb") as f:
            f.write(contents.encode())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, default=ROOT)
    cli.add_argument("--candidate", required=True, help="完整 40 位 Git 提交")
    cli.add_argument("--manifest", type=Path, required=True, help="已保存的 manifest.json，旁边须有原始 .minisig")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--notes", default="")
    cli.add_argument("--minimum", type=int, choices=range(5), default=0)
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    plan = build_plan(args.repo, args.candidate, args.manifest, notes=args.notes, minimum=args.minimum, full=args.full)
    freeze(plan, args.out)
    print(summary(plan))
    return 1 if plan["blockers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

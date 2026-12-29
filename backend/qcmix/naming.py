"""C1-1 命名规则：模板变量 → Windows 安全文件名（清洗 / 保留名 / 重名避让）。

模板按任务条目保存；变量用大括号，未知变量原样保留（不报错、不吞字）。
默认模板与 v4.57 之前的落盘名接近：`{框架}_{序号}_{比例}` → `框架名_001_9x16.mp4`。
清洗规则按 Windows：非法字符 `<>:"/\\|?*` 换成 `-`；去首尾空白与结尾点；
设备保留名（CON/PRN/AUX/NUL/COM1…/LPT1…）后面补 `_`；同目录重名自动 `_2` `_3`。
"""
from __future__ import annotations

import re
import time
from pathlib import Path

DEFAULT_TPL = "{框架}_{序号}_{比例}"
SUMMARY_LABEL = "默认"

# UI 预设（name 只是给人看的，模板可自定义）
PRESETS = [
    {"key": "default", "label": "默认", "tpl": DEFAULT_TPL},
    {"key": "date", "label": "带日期", "tpl": "{日期}_{框架}_{序号}_{比例}"},
    {"key": "short", "label": "简洁", "tpl": "{框架}_{比例}_{序号}"},
]

# 变量说明（前端预览提示与文档共用同一套名字）
TPL_VARS = {
    "框架": "框架名称",
    "条目": "第几个框架条目（01 起）",
    "序号": "同比例批内序号（001 起）",
    "比例": "9x16 / 16x9 / 1x1",
    "日期": "日期 YYYYMMDD",
    "时间": "时间 HHMMSS",
}

MAX_STEM = 120
MAX_RULE_TEXT = 60
RULE_POSITIONS = ("before_seq", "after_seq", "start", "end")
_ILLEGAL = set('<>:"/\\|?*')
_RESERVED = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_VAR_RE = re.compile(r"\{([^{}]+)\}")


def sanitize_stem(raw: str, fallback: str = "成片") -> str:
    """把任意字符串清成可用作文件名的 stem（不含扩展名）。"""
    chars: list[str] = []
    for ch in raw or "":
        if ch in _ILLEGAL or ord(ch) < 32:
            chars.append("-")
        else:
            chars.append(ch)
    stem = "".join(chars).strip()
    stem = re.sub(r"[. ]+$", "", stem)          # Windows 不允许结尾点/空格
    if not stem:
        stem = fallback
    if len(stem) > MAX_STEM:
        stem = stem[:MAX_STEM].rstrip(" .") or fallback
    # Windows 设备保留名：CON / CON.mp4 都非法，判第一个点前的主体；前缀下划线规避
    if stem.split(".")[0].upper() in _RESERVED:
        stem = "_" + stem
    return stem


def validate_rules(rules: list[dict], framework: dict) -> None:
    """绑定的是此框架中仍然可用的候选。切换选片范围或比例时保留绑定。"""
    if not rules:
        return
    available = {c["id"] for slot in framework["slots"] for c in slot["candidates"]
                 if c["letter"] in ("a", "b", "c") and c["file_state"] is not None}
    seen = set()
    for number, rule in enumerate(rules, 1):
        prefix = f"按素材加字第 {number} 条"
        if rule["position"] not in RULE_POSITIONS:
            raise ValueError(f"{prefix}位置无效")
        if not rule["text"].strip() or len(rule["text"]) > MAX_RULE_TEXT:
            raise ValueError(f"{prefix}请填写 1–{MAX_RULE_TEXT} 个字符，不能全为空白")
        if not rule["candidate_ids"]:
            raise ValueError(f"{prefix}未选择候选")
        for cid in rule["candidate_ids"]:
            if cid not in available:
                raise ValueError(f"{prefix}的候选 {cid} 已失效或不属于当前框架，请重新选择或移除规则")
            if cid in seen:
                raise ValueError(f"{prefix}重复绑定了候选 {cid}")
            seen.add(cid)


def matched_words(rules: list[dict], picks: list[dict]) -> list[tuple[str, str]]:
    """按实际槽位顺序取字，同名只用第一次命中的位置。"""
    if not rules:
        return []
    by_id = {cid: rule for rule in rules for cid in rule["candidate_ids"]}
    words = {}
    for pick in picks:
        rule = by_id.get(pick.get("id", pick.get("candidate_id")))
        if rule:
            words.setdefault(rule["text"], rule["position"])
    return list(words.items())


def _attach(base: str, words: list[str], *, front=False, next_to_seq=False) -> str:
    if not words:
        return base
    edge = base[:1] if front else base[-1:]
    reuse = edge in ("-", "_", " ", ".", "·", "—")
    sep = edge if reuse else "-"
    joiner = "" if not base or reuse else sep
    extra = sep.join(words)
    outer = sep if next_to_seq else ""
    return outer + extra + joiner + base if front else base + joiner + extra + outer


def _fit_sides(left: str, right: str, limit: int) -> tuple[str, str]:
    """短的一侧尽量原样保留，长的一侧从中间缩短，保留两端的分隔符。"""
    def shorten(part: str, size: int) -> str:
        if len(part) <= size:
            return part
        if size < 2:
            return ""
        head = size // 2
        return part[:head] + part[-(size - head):]

    right_size = min(len(right), max(limit // 2, limit - len(left)))
    return shorten(left, limit - right_size), shorten(right, right_size)


def render_stem(
    tpl: str,
    *,
    framework: str = "",
    seq: int = 1,
    ratio: str = "",
    item: int = 1,
    ts: float | None = None,
    words: list[tuple[str, str]] | None = None,
) -> str:
    """按模板渲染文件名 stem（不含扩展名）。非法/空模板退化为默认模板。"""
    template = (tpl or "").strip() or DEFAULT_TPL
    if words and tpl and tpl.strip():
        # 末尾追加时原有的空格仍是分隔符。整个文件名的首尾最后统一清洗。
        template = tpl
    lt = time.localtime(ts) if ts else time.localtime()
    values = {
        "框架": framework or "成片",
        "条目": f"{max(1, int(item)):02d}",
        "序号": f"{max(1, int(seq)):03d}",
        "比例": (ratio or "").replace(":", "x"),
        "日期": time.strftime("%Y%m%d", lt),
        "时间": time.strftime("%H%M%S", lt),
    }

    def expand(part: str) -> str:
        for key, val in values.items():
            part = part.replace("{" + key + "}", val)
        return part

    if not words and "{序号}" not in template:
        return sanitize_stem(expand(template))

    # 先展开模板，后拼接字面量，避免把「{日期}」这样的标签二次求值。
    prefix, token, suffix = template.partition("{序号}")
    prefix, suffix = expand(prefix), expand(suffix)
    serial = values["序号"] if token else ""
    words = words or []
    leading = [w for w, p in words if p == "start"]

    def decorate(left: str, right: str) -> tuple[str, str]:
        if not token:
            tail = [w for w, p in words if p != "start"]
            return _attach(_attach(left, leading, front=True), tail), ""
        left = _attach(left, [w for w, p in words if p == "before_seq"], next_to_seq=True)
        right = _attach(right, [w for w, p in words if p == "after_seq"], front=True, next_to_seq=True)
        left = _attach(left, leading, front=True) if left else _attach("", leading, next_to_seq=True)
        tail = [w for w, p in words if p == "end"]
        right = _attach(right, tail) if right else _attach("", tail, front=True, next_to_seq=True)
        return left, right

    left, right = decorate(prefix, suffix)
    budget = MAX_STEM - len(serial)
    overflow = len(left) + len(right) - budget
    if overflow > 0:
        # 先缩短模板，避免截掉已经命中的加字。没有命中时也要给序号留出空间。
        room = max(0, len(prefix) + len(suffix) - overflow)
        left, right = decorate(*_fit_sides(prefix, suffix, room))
        if len(left) + len(right) > budget:
            # 只有加字和序号本身就超长时才缩短加字。
            left, right = _fit_sides(left, right, budget)
    return sanitize_stem(left + serial + right)


def preview_names(items: list[dict], entries: list, *, item_index: int | None = None) -> list[dict]:
    """同一批最多 100 条，跨条目和比例各取一条命中、未命中样例。"""
    samples = {}
    taken: set[str] = set()
    ts = time.time()
    for entry in entries:
        row = entry.summary
        index = row["item_index"]
        config = items[index]
        for seq, picks in enumerate(entry.picks, 1):
            words = matched_words(config.get("name_rules", []), picks)
            stem = render_stem(config["name_tpl"], framework=row["framework_name"],
                               seq=seq, ratio=row["ratio"], item=index + 1, ts=ts, words=words)
            name = unique_stem(stem, taken=taken) + ".mp4"
            # 只展示指定条目时，仍需让同批更早条目的文件名参与重名避让。
            if item_index is not None and item_index != index:
                continue
            samples.setdefault(bool(words), dict(name=name, matched=bool(words), seq=seq,
                                                   ratio=row["ratio"], item=index + 1))
            if len(samples) == 2:
                return list(samples.values())
    return list(samples.values())


def unknown_vars(tpl: str) -> list[str]:
    """模板里出现但不认识的变量名（前端提示用；渲染时原样保留）。"""
    return sorted({
        m.group(1) for m in _VAR_RE.finditer(tpl or "") if m.group(1) not in TPL_VARS
    })


def unique_stem(stem: str, out_dir: Path | None = None, taken: set[str] | None = None) -> str:
    """同目录/同批次重名避让：`名称` → `名称_2` → `名称_3`…（大小写不敏感）。"""
    used = taken if taken is not None else set()
    base = stem
    n = 1
    while True:
        key = base.lower()
        exists = bool(out_dir is not None and (Path(out_dir) / f"{base}.mp4").exists())
        if key not in used and not exists:
            used.add(key)
            return base
        n += 1
        suffix = f"_{n}"
        base = (stem[: MAX_STEM - len(suffix)].rstrip(" .") or "成片") + suffix

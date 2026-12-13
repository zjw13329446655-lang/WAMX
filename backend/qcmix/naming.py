"""C1-1 命名规则：模板变量 → Windows 安全文件名（清洗 / 保留名 / 重名避让）。

模板整任务一份；变量用大括号，未知变量原样保留（不报错、不吞字）。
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


def render_stem(
    tpl: str,
    *,
    framework: str = "",
    seq: int = 1,
    ratio: str = "",
    item: int = 1,
    ts: float | None = None,
) -> str:
    """按模板渲染文件名 stem（不含扩展名）。非法/空模板退化为默认模板。"""
    template = (tpl or "").strip() or DEFAULT_TPL
    lt = time.localtime(ts) if ts else time.localtime()
    values = {
        "框架": framework or "成片",
        "条目": f"{max(1, int(item)):02d}",
        "序号": f"{max(1, int(seq)):03d}",
        "比例": (ratio or "").replace(":", "x"),
        "日期": time.strftime("%Y%m%d", lt),
        "时间": time.strftime("%H%M%S", lt),
    }
    out = template
    for key, val in values.items():
        out = out.replace("{" + key + "}", val)
    return sanitize_stem(out)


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

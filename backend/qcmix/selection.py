"""按条目和比例生成选片计划。输入是按 position, id 排序、带文件状态的框架快照。"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from math import gcd, isfinite, lcm, prod

VERSION = 2
# 只有候选等价关系改变。保持相同种子下无关任务的轮换、随机抽取顺序。
RANDOM_VERSION = 1
GROUPS = ("a", "b", "c")
MODES = ("unique", "cycle", "random", "fixed")
REPEAT = "repeat_after_exhaustion"
STALE = "候选已变化，请重新检查搭配后再出片"


def digest(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def scope_of(item: dict) -> str:
    # 旧客户端即使传入 fixed_group，轮换与随机也一直使用全部已分组。
    if item.get("group_scope"):
        return item["group_scope"]
    return item.get("fixed_group", "a") if item.get("swap_mode", "fixed") == "fixed" else "all"


def seg_trim(seg: dict) -> tuple[float | None, float | None, float]:
    """转成实际文件的绝对范围。重复调用也不叠加片段偏移或拆条母片时间。"""
    dur = float(seg.get("source_duration") or seg.get("duration") or 0)
    if seg.get("clip_in") is not None:
        ti, to = float(seg["clip_in"]), float(seg["clip_out"])
        if not 0 <= ti < to <= dur:
            raise ValueError("裁剪片段与原片时长不符，请核对来源")
        return ti, to, round(to - ti, 6)
    ti, to = seg.get("trim_in"), seg.get("trim_out")
    try:
        ti = float(ti) if ti is not None else None
        to = float(to) if to is not None else None
    except (TypeError, ValueError):
        return None, None, dur
    if ti is None or to is None or not (isfinite(ti) and isfinite(to) and 0 <= ti < to):
        return None, None, dur
    # 旧版允许出点略超片尾。只有越界时才收回，片尾前的显式出点保持不变。
    if dur > 0:
        to = min(to, dur)
        if ti >= to:
            raise ValueError("历史裁剪入点已越过源文件末尾，请重新裁剪")
    return ti, to, round(to - ti, 6)


def segment_key(cand: dict) -> tuple[int, int, int]:
    """预检、选材、实际出片共用物理来源和微秒范围，保留真实片尾余量。"""
    start, end, duration = seg_trim(cand)
    source = cand.get("source_id") or cand.get("media_id") or cand["id"]
    return source, round((start or 0) * 1_000_000), round((end or duration) * 1_000_000)


def segments_info(picks: list[dict]) -> list[dict]:
    return [
        dict(slot_id=c["slot_id"], slot_name=c["slot"], candidate_id=c["id"],
             media_id=c["media_id"], media_name=c["media_name"], letter=c["letter"],
             source_id=c.get("source_id") or c["media_id"],
             source_duration=c.get("source_duration") or c["duration"],
             trim_in=c["trim_in"], trim_out=c["trim_out"], start=c["trim_in"] or 0,
             end=c["trim_out"] if c["trim_out"] is not None else c["duration"],
             cross_ratio=c["cross_ratio"])
        for c in picks
    ]


def index_rows(sizes: list[int], count: int):
    """按互不相交的轮换周期取组合，仅生成请求的行。每轮沿用同一排列，
    容量大于 1 时最后一项与下一轮第一项也必定不同。
    """
    period = 1
    meta = []
    for n in sizes:
        meta.append((n, period, gcd(period, n)))
        period = lcm(period, n)
    capacity = prod(sizes)
    for k in range(count):
        block, t = divmod(k % capacity, period)
        indices = []
        for n, prev, radix in meta:
            block, offset = divmod(block, radix)
            # 此偏移只依赖前面槽位可还原的位置，在每 n 行内恒定，保留前缀均衡。
            extra = (t % prev) // n if prev % n == 0 else 0
            indices.append((t + offset + extra) % n)
        yield tuple(indices)


def _pool(slot: dict, scope: str, ratio: str, mixed: bool) -> list[dict]:
    allowed = [c for c in slot["candidates"] if c["file_state"] is not None
               and c["letter"] in GROUPS and (scope == "all" or c["letter"] == scope)]
    same = [c for c in allowed if c["ratio"] == ratio]
    pool = same if same or not mixed else allowed
    result = []
    for c in pool:
        ti, to, eff = seg_trim(c)
        result.append(dict(c, slot_id=slot["id"], slot=slot["name"], trim_in=ti,
                           trim_out=to, eff_duration=eff, cross_ratio=c["ratio"] != ratio))
    return result


def _json_int(n: int):
    return n if n < 2**53 else str(n)


@dataclass
class Entry:
    summary: dict
    picks: list[list[dict]]

    def round_number(self, seq: int) -> int:
        if self.summary["swap_mode"] != "unique" or not self.picks:
            return 1
        return 1 + (seq - 1) // int(self.summary["capacity"])


@dataclass
class Plan:
    items: list[dict]
    entries: list[Entry]
    frameworks: dict[int, dict]

    def preview(self) -> dict:
        rows = [entry.summary for entry in self.entries]
        total = sum(r["count"] for r in rows)
        skipped = sum(r["count"] for r in rows if r["gaps"])
        return dict(items=self.items, rows=rows, total=total, skipped=skipped,
                    blocked=skipped == total or any(r["blocked"] for r in rows))


def _entry(fw: dict, params: dict, ratio: str) -> Entry:
    scope, mode, count = params["group_scope"], params["swap_mode"], params["count"]
    rng = random.Random(digest([RANDOM_VERSION, params["selection_seed"], params["item_index"], ratio]))
    gaps, pools, slots = [], [], []
    if not fw["slots"]:
        gaps.append("框架没有槽位")
    for slot in fw["slots"]:
        pool = _pool(slot, scope, ratio, params["allow_mixed_ratio"])
        if not pool:
            group = "全部已分组" if scope == "all" else scope.upper() + " 组"
            gaps.append(f"槽位「{slot['name']}」在 {ratio} 下无可用候选（{group}）")
        distinct = {}
        for c in pool:
            distinct.setdefault(segment_key(c), c)
        slots.append(dict(slot_id=slot["id"], slot_name=slot["name"], count=len(distinct),
                          cross_ratio=bool(pool and pool[0]["cross_ratio"])))
        if mode == "unique":
            pool = list(distinct.values())
            rng.shuffle(pool)
        pools.append(pool)

    capacity = 0 if gaps else prod(s["count"] for s in slots)
    overflow = max(0, count - capacity) if mode == "unique" and capacity else 0
    blocked = overflow > 0 and params["overflow_policy"] != REPEAT
    sizes = [len(pool) for pool in pools]
    picks = []
    if capacity:
        if mode == "unique":
            # 未确认超量时只预排第一轮，超量数单独显示，不产生已批准的重复位置。
            for row in index_rows(sizes, count - overflow if blocked else count):
                picks.append([pool[i] for pool, i in zip(pools, row)])
        elif mode == "random":
            picks = [[rng.choice(pool) for pool in pools] for _ in range(count)]
        else:
            picks = [[pool[k % len(pool) if mode == "cycle" else 0] for pool in pools]
                     for k in range(count)]

    distinct_count = len({tuple(map(segment_key, row)) for row in picks})
    summary = dict(item_index=params["item_index"], framework_id=fw["id"],
                   framework_name=fw["name"], group_scope=scope, swap_mode=mode,
                   ratio=ratio, count=count, capacity=_json_int(capacity),
                   distinct=distinct_count, repeated=len(picks) - distinct_count,
                   overflow=overflow, blocked=blocked, slots=slots, gaps=gaps,
                   period=_json_int(lcm(*sizes)) if mode == "cycle" and capacity else None)
    entry = Entry(summary, picks)
    summary["preview"] = [dict(seq=i, round=entry.round_number(i), segments=segments_info(row))
                          for i, row in enumerate(picks[:5], 1)]
    return entry


def build(config: list[dict], frameworks: dict[int, dict]) -> Plan:
    """摘要只依赖选片输入和实际选择，界面调整包装或音乐不会重新抽片。"""
    plan = Plan([], [], frameworks)
    snapshots = {fid: digest(fw) for fid, fw in frameworks.items()}
    for i, item in enumerate(config):
        fw = frameworks[item["framework_id"]]
        params = dict(item_index=i, count=item["count"], ratios=item["ratios"],
                      group_scope=scope_of(item), swap_mode=item.get("swap_mode", "fixed"),
                      overflow_policy=item.get("overflow_policy", "stop"),
                      allow_mixed_ratio=item.get("allow_mixed_ratio") is not False,
                      selection_seed=item["selection_seed"], selection_version=VERSION,
                      snapshot_digest=snapshots[fw["id"]])
        entries = [_entry(fw, params, r) for r in params["ratios"]]
        choices = [[[c["id"] for c in row] for row in e.picks] for e in entries]
        plan.items.append(dict(selection_seed=params["selection_seed"], selection_version=VERSION,
                               snapshot_digest=params["snapshot_digest"],
                               plan_digest=digest([params, choices])))
        plan.entries.extend(entries)
    return plan

"""一期出片预检与重跑 UI。隔离临时库，真实预检，受控的慢响应和快捷键连击。
WAMX_SELECTION_UI_DIR 可另选截图目录。历史任务使用临时库内的测试记录。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

import verify_p0_task_status as server
from verify_selection_render import seed

SHOTS = Path(os.environ.get("WAMX_SELECTION_UI_DIR", server.ROOT / "work/ui-shots/selection"))
FW = "四槽示例"
NEW = "保温杯 · 组合去重"
MATCHED = "四槽组合 · 36 条渲染验收"
SUB = dict(block=dict(en=True, style="blur", box=dict(x=0, y=2, w=100, h=20)),
           gen=dict(en=False, size="l", pos="mid", stroke=False, bg="semi"))


def setup(root):
    lib = root / "library"
    os.environ.update(QCMIX_DATA_ROOT=str(root / "data"), QCMIX_LIBRARY_DIR=str(lib),
                      QCMIX_OUTPUT_DIR=str(root / "out"))
    sys.path.insert(0, str(server.BACKEND))
    from qcmix import db, library, utils

    db.init_db()
    library.migrate()
    db.set_schema_version()
    with closing(db.connect()) as conn:
        fid, _, mark, media = seed(conn)
        conn.execute("UPDATE frameworks SET name=? WHERE id=?", (FW, fid))
        for mid, label in media.items():
            conn.execute("UPDATE media SET thumb=? WHERE id=?", (f"media/{label}.png", mid))
        for idx, name in enumerate(("开场", "卖点", "演示", "结尾"), 1):
            conn.execute("UPDATE slots SET name=? WHERE framework_id=? AND name=?", (name, fid, f"S{idx}"))
        # 同一条目两种比例，竖版 36 套，方形 8 套。
        slots = list(conn.execute("SELECT id FROM slots WHERE framework_id=? ORDER BY position", (fid,)))
        for i in (1, 2):
            square = lib / "media" / f"方形-{i}.mp4"
            server.make_video(square, 180, 180, 1)
            thumb = library.make_thumb(square, 1).relative_to(lib).as_posix()
            mid = conn.execute("INSERT INTO media(name,abs_path,thumb,width,height,duration,ratio)"
                               " VALUES (?,?,?,180,180,1,'1:1')", (square.stem, str(square), thumb)).lastrowid
            for slot in slots[i-1:]:
                conn.execute("INSERT INTO candidates(slot_id,media_id,letter,position) VALUES (?,?,'a',?)",
                             (slot["id"], mid, 100 + i))
        track = lib / "音乐.wav"
        utils.run([utils.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=3", str(track)])
        tid = conn.execute("INSERT INTO music(name,path,duration) VALUES ('轻快节奏',?,3)", (track.name,)).lastrowid
        clip = next(k for k, v in media.items() if v == "S1-A1")
        cid = conn.execute("SELECT id FROM candidates WHERE media_id=?", (clip,)).fetchone()[0]
        tagged = next(k for k, v in media.items() if v == "S2-A2")
        tag = conn.execute("INSERT INTO tags(name) VALUES ('达人')").lastrowid
        conn.execute("INSERT INTO media_tags(media_id, tag_id) VALUES (?,?)", (tagged, tag))
        cfg = dict(framework_id=fid, count=2, ratios=["9:16"], swap_mode="unique", group_scope="a",
                   allow_mixed_ratio=False, selection_seed="replay-test", name_tpl="样片_{序号}",
                   name_rules=[dict(candidate_ids=[cid], text="命中", position="before_seq")],
                   audio_norm=True, fill="black", cover_mode="sec", cover_sec=1,
                   vary=dict(speed=False, mirror="all", zoom=False, color=False),
                   watermark=dict(asset_id=mark, position=1, opacity=70, scale=20),
                   cta=dict(asset_id=mark, seconds=1))
        bgm = dict(enabled=True, mode="fixed", track_ids=[tid], volume=0.18, loop=True,
                   fade_in=0.2, fade_out=0.5, keep_original=True, trim_in=0.1, trim_out=2.7,
                   batch=[dict(framework_id=fid, track_ids=[tid])],
                   singles=[dict(item_index=0, seq=2, track_ids=[tid], volume=0.08)],
                   clips=[dict(media_id=clip, track_ids=[tid])])
        output = str(root / "测试导出")

        def history(name, item, music=None, subtitle=SUB):
            n = item["count"]
            conn.execute("INSERT INTO tasks(name,config,music,subtitle,output_dir,total,planned,done,status,progress)"
                         " VALUES (?,?,?,?,?,?,?,?,'done',1)",
                         (name, json.dumps([item]), json.dumps(music or {}), json.dumps(subtitle), output, n, n, n))

        for mode in ("fixed", "cycle", "random"):
            history("旧版 " + mode, dict(framework_id=fid, count=2, ratios=["9:16"], swap_mode=mode,
                                        fixed_group="b" if mode == "fixed" else "a"))
        history("单条配乐", dict(cfg, count=50, overflow_policy="repeat_after_exhaustion"),
                dict(bgm, singles=bgm["singles"] + [dict(item_index=0, seq=48, track_ids=[tid])]))
        history(NEW, cfg, bgm)
        history(MATCHED, dict(framework_id=fid, count=36, ratios=["9:16"], swap_mode="unique",
                              group_scope="a", selection_seed="wamx-render", allow_mixed_ratio=True,
                              fill="black"), subtitle={})
        conn.commit()
    return cfg, bgm, output


def shot(page, name):
    page.mouse.click(0, 0)
    page.wait_for_timeout(320)
    page.screenshot(path=SHOTS / f"{name}.png", animations="disabled")


def checked_preview(page, action, *, replay_count=None):
    def matches(res):
        if not res.url.endswith("/api/tasks/preview"):
            return False
        if replay_count is None:
            return True
        # 取消重跑会异步预检恢复的 9 条草稿。只按本次请求条数筛选，
        # 不提前按期望种子或返回内容挑选响应。
        items = res.request.post_data_json["items"]
        return len(items) == 1 and items[0]["count"] == replay_count

    with page.expect_response(matches) as response:
        action()
    res = response.value
    assert res.ok, res.text()
    expect(page.locator(".plan-row").first).to_be_visible()
    return res.json()["data"]


def layout(page):
    bad = page.evaluate("""() => [...document.querySelectorAll(
      'html,body,.config-col,.task-check,.plan-row,.swap-card,.swap-head-group button,.plan-filmstrip,.plan-preview,.plan-sample,.pack-drawer,.pd-form'
    )].filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
       .map(el=>[el.className,el.scrollWidth,el.clientWidth])""")
    assert not bad, bad


def first_screen(page, row, sample):
    # 点击会自动滚动，先在初始滚动位置确认底栏没有盖住检查入口和填充开关。
    footer = page.locator(".task-footer")
    expect(footer).to_be_visible()
    top = footer.bounding_box()["y"]
    for control in (page.locator(".ratio-mixed"), row.locator(".plan-preview-toggle")):
        expect(control).to_be_in_viewport(ratio=1)
        box = control.bounding_box()
        assert box["y"] + box["height"] <= top + 0.5, (control, box, top, page.viewport_size)
    filmstrip(row, sample)


def filmstrip(row, sample):
    strip = row.locator(".plan-filmstrip")
    expect(strip).to_be_visible()
    cells = strip.locator(".shot-cell")
    expect(cells).to_have_count(len(sample["segments"]))
    for i, seg in enumerate(sample["segments"]):
        thumb = cells.nth(i).locator("img")
        expect(thumb).to_have_attribute("src", f"/api/thumb/{seg['media_id']}")
        expect(thumb).to_be_visible()
        expect(thumb).to_have_js_property("complete", True)
        assert thumb.evaluate("img => img.naturalWidth > 0 && img.naturalHeight > 0"), seg


def browse_filmstrip(page, row, samples):
    requests = []

    def record(request):
        if request.url.endswith("/api/tasks/preview"):
            requests.append(request.url)

    page.on("request", record)
    try:
        filmstrip(row, samples[0])
        for i in range(1, len(samples)):
            row.locator(".shot-next").click()
            filmstrip(row, samples[i])
        for i in range(len(samples) - 2, -1, -1):
            row.locator(".shot-prev").click()
            filmstrip(row, samples[i])
        page.wait_for_timeout(320)  # 超过预检防抖窗口，确认翻看缩略图不会重新抽片。
        assert not requests, requests
    finally:
        page.remove_listener("request", record)


def keyboard_selection(page, groups, modes):
    # 仅手动聚焦第一项，后续依赖控件自身移动焦点，并验证循环及另一排保持原值。
    for buttons, values, field, other, unchanged in (
        (groups, ("a", "b", "c", "all"), "group_scope", "swap_mode", "unique"),
        (modes, ("unique", "cycle", "random", "fixed"), "swap_mode", "group_scope", "a"),
    ):
        expect(buttons).to_have_count(4)
        buttons.first.focus()
        for key, index in (("ArrowLeft", 3), ("ArrowRight", 0), ("ArrowRight", 1),
                           ("End", 3), ("ArrowLeft", 2), ("Home", 0)):
            data = checked_preview(page, lambda: page.keyboard.press(key))
            expect(buttons.nth(index)).to_be_focused()
            assert buttons.evaluate_all("""els => els.map(el => el.getAttribute('aria-pressed'))""") == [
                "true" if i == index else "false" for i in range(4)
            ]
            result = data["rows"][0]
            assert result[field] == values[index] and result[other] == unchanged, (key, result)
    expect(groups.first).to_have_attribute("aria-pressed", "true")
    expect(modes.first).to_have_attribute("aria-pressed", "true")


def check_naming(page, token):
    page.locator(".task-next").click()
    drawer = page.locator(".pack-drawer")
    preset = drawer.get_by_label("命名预设")
    preset.select_option("custom")
    field = drawer.get_by_label("命名模板")
    field.fill("前缀-替换-结尾")
    field.evaluate("el => el.setSelectionRange(3, 5)")
    drawer.get_by_text("＋ 序号", exact=True).click()
    expect(field).to_be_focused()
    expect(field).to_have_value("前缀-{序号}-结尾")
    drawer.locator(".name-buttons button", has_text="按素材加字").click()
    drawer.get_by_text("＋ 选择候选", exact=True).click()
    drawer.locator(".name-option", has_text="S2-A2").click()
    drawer.locator(".name-tags button", has_text="达人").click()
    with page.expect_response("**/api/naming/preview") as preview:
        drawer.get_by_text("保存规则", exact=True).click()
    response = preview.value
    assert response.ok and response.request.post_data_json["items"][0]["plan_digest"] == token["plan_digest"]
    expect(drawer.locator(".name-preview .pd-file")).to_have_text(["前缀-001-结尾.mp4", "前缀-达人-002-结尾.mp4"])
    expect(drawer.locator(".pd-sum-file")).to_contain_text("1 条规则")
    page.keyboard.press("Escape")
    page.locator(".task-next").click()
    expect(drawer.locator(".name-source")).to_contain_text("S2-A2")
    preset.select_option("default")
    expect(drawer.locator(".name-source")).to_have_count(0)
    drawer.get_by_text("全部恢复默认", exact=True).click()
    preset.select_option("custom")
    drawer.locator(".name-buttons button", has_text="按素材加字").click()
    expect(drawer.locator(".name-source")).to_have_count(0)
    drawer.get_by_text("全部恢复默认", exact=True).click()
    page.keyboard.press("Escape")


def exercise(page, root, cfg, bgm, output):
    count = page.locator(".config-col .fw-row", has_text=FW).locator(".stepper input")

    def set_count(value):
        count.fill(value)
        count.press("Tab")

    groups = page.locator(".swap-head-group button")
    modes = page.locator(".swap-card")
    row = page.locator(".plan-row").first
    queue = page.locator("[data-page=task] .content-head button", has_text="查看队列")
    create = page.locator("[data-page=task] .content-head button", has_text="创建任务")
    page.locator(".rail [aria-label='任务后台']").click()
    expect(groups.first).to_have_attribute("aria-pressed", "true")
    expect(modes.first).to_have_attribute("aria-pressed", "true")
    expect(modes.first).to_contain_text("组合去重")
    data = checked_preview(page, lambda: set_count("36"))
    r = data["rows"][0]
    assert (r["group_scope"], r["swap_mode"], r["capacity"], r["distinct"], r["repeated"]) == ("a","unique",36,36,0)
    expect(row).to_contain_text("1 × 4 × 3 × 3")
    expect(row).to_contain_text("36 套")
    expect(row).to_contain_text("只改变顺序")
    for w, h in [(1366, 768), (1024, 720)]:
        page.set_viewport_size({"width":w, "height":h})
        for theme in ("light", "dark"):
            page.evaluate("theme=>document.documentElement.setAttribute('data-theme',theme)", theme)
            page.locator("[data-page=task] .prod-header").first.evaluate("el=>el.scrollIntoView({block:'start'})")
            shot(page, f"selection-{w}-{theme}")
            layout(page)
            first_screen(page, row, r["preview"][0])
            page.locator(".plan-preview-toggle").click()
            samples = page.locator(".plan-preview .plan-sample")
            expect(samples).to_have_count(5)
            for i, sample in enumerate(r["preview"]):
                for seg in sample["segments"]:
                    assert seg["letter"] == "a"
                    expect(samples.nth(i)).to_contain_text(seg["media_name"])
            layout(page)
            row.evaluate("el=>el.scrollIntoView({block:'start'})")
            shot(page, f"preview-{w}-{theme}")
            page.locator(".plan-preview-toggle").click()
            page.locator(".task-next").focus()
            page.keyboard.press("Enter")
            expect(page.locator(".pd-start")).to_be_enabled()
            layout(page)
            page.keyboard.press("Escape")
            expect(page.locator(".task-next")).to_be_focused()
    print("PASS A 组默认去重，前 5 条画面名称，1024/1366 浅深、抽屉键盘与返回焦点")

    page.set_viewport_size({"width":1366,"height":768})
    page.evaluate("document.documentElement.setAttribute('data-theme','light')")
    browse_filmstrip(page, row, r["preview"])
    keyboard_selection(page, groups, modes)
    print("PASS 双主题首屏底栏无遮挡，缩略图逐槽核对并本地翻页，左右键循环及 Home/End 选中与焦点同步")
    shuffled = checked_preview(page, page.locator(".plan-shuffle").click)
    assert data["items"][0]["selection_seed"] != shuffled["items"][0]["selection_seed"]
    assert shuffled["rows"][0]["distinct"] == 36 and count.input_value() == "36"
    for i, mode in enumerate(("cycle", "random", "fixed"), 1):
        plan = checked_preview(page, lambda: modes.nth(i).press("Space"))
        result = plan["rows"][0]
        expect(groups.first).to_have_attribute("aria-pressed", "true")
        assert result["swap_mode"] == mode
        assert all(seg["letter"] == "a" for sample in result["preview"] for seg in sample["segments"])
        if mode == "cycle":
            assert result["distinct"] == 12
            expect(row).to_contain_text("第 13 条")
            check_naming(page, plan["items"][0])
        if mode == "fixed":
            assert result["distinct"] == 1
            expect(row).to_contain_text("同一套镜头")
        if mode != "random":
            expect(page.locator(".plan-shuffle")).to_have_count(0)
    checked_preview(page, modes.first.click)

    # 先取到 B 的真实响应并暂存，等 C、A 与尺寸变更后再回给页面。
    delayed = []
    def defer_b(route):
        if route.request.post_data_json["items"][0]["group_scope"] == "b":
            delayed.append((route, route.fetch()))
        else:
            route.continue_()
    page.route("**/api/tasks/preview", defer_b)
    with page.expect_request("**/api/tasks/preview"):
        groups.nth(1).click()
    page.keyboard.press("Control+Enter")
    checked_preview(page, groups.nth(2).click)
    groups.first.click()
    square = page.locator(".ratio-card", has_text="1:1")
    data = checked_preview(page, square.click)
    assert [r["capacity"] for r in data["rows"]] == [36, 8]
    assert len(delayed) == 1
    route, response = delayed.pop()
    with page.expect_response("**/api/tasks/preview"):
        route.fulfill(response=response)
    page.unroute("**/api/tasks/preview", defer_b)
    expect(page.locator(".plan-row")).to_have_count(2)
    expect(page.locator(".plan-row").last).to_contain_text("1:1")
    expect(page.locator(".plan-row").last).to_contain_text("28 条")
    page.locator(".plan-reduce").scroll_into_view_if_needed()
    shot(page, "multi-ratio")
    checked_preview(page, page.locator(".plan-reduce").click)
    expect(count).to_have_value("8")
    expect(page.locator(".check-plan")).to_have_text("16 条成片")
    checked_preview(page, square.click)
    data = checked_preview(page, lambda: set_count("50"))
    assert data["blocked"] and data["rows"][0]["overflow"] == 14
    expect(row).to_contain_text("14 条")
    shot(page, "overflow")
    page.locator(".task-next").click()
    expect(page.locator(".pd-start")).to_be_disabled()
    page.keyboard.press("Control+Enter")
    page.keyboard.press("Escape")
    expect(page.locator(".task-next")).to_be_focused()
    page.keyboard.press("Control+Enter")
    data = checked_preview(page, page.locator(".plan-repeat").click)
    assert not data["blocked"] and data["rows"][0]["repeated"] == 14
    expect(row).to_contain_text("第 2 轮 14 条")
    refreshed = checked_preview(page, page.locator(".plan-shuffle").click)
    assert not refreshed["blocked"] and refreshed["rows"][0]["repeated"] == 14
    assert refreshed["items"][0]["selection_seed"] != data["items"][0]["selection_seed"]
    data = checked_preview(page, lambda: set_count("49"))
    assert data["blocked"]
    set_count("101")
    expect(page.locator(".check-card")).to_contain_text("100 条")
    page.locator(".task-next").press("Control+Enter")
    checked_preview(page, lambda: set_count("50"))
    checked_preview(page, page.locator(".plan-reduce").click)
    expect(count).to_have_value("36")
    print("PASS 四种模式与范围独立，换一批，迟到响应，分尺寸超量、调整及重复授权失效")

    # 真实过期校验。提交后不应创建任务，草稿不丢。
    with sqlite3.connect(root / "library/library.db") as db:
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 6
        db.execute("UPDATE candidates SET position=position+1 WHERE slot_id=1")
    with page.expect_response("**/api/tasks/preview"), page.expect_response("**/api/tasks") as stale:
        page.locator(".task-next").press("Control+Enter")
    assert stale.value.status == 409
    expect(count).to_have_value("36")
    expect(row).to_contain_text("36 套")
    posts = []
    def hold(route):
        if route.request.method == "POST":
            posts.append(route)
        else:
            route.continue_()
    page.route("**/api/tasks", hold)
    with page.expect_request("**/api/tasks"):
        page.locator(".task-next").press("Control+Enter")
    for _ in range(4):
        page.keyboard.press("Control+Enter")
    assert len(posts) == 1, len(posts)
    posts[0].fulfill(json={"ok":True,"data":{"id":900}})
    page.unroute("**/api/tasks", hold)
    expect(create).to_be_visible()
    create.click()
    expect(count).to_have_value("0")
    expect(groups.first).to_have_attribute("aria-pressed", "true")
    expect(modes.first).to_have_attribute("aria-pressed", "true")
    print("PASS 409 实际拒绝且保留草稿，挂起提交时连击只发一条，成功后重置")

    checked_preview(page, lambda: set_count("9"))
    queue.click()
    def replay(name, selector=".task-rerun"):
        button = page.locator(".task-row", has=page.get_by_text(name, exact=True)).locator(selector)
        count = {"单条配乐": 50, MATCHED: 36}.get(name, 2)
        return checked_preview(page, button.click, replay_count=count)
    start = page.locator(".replay-start")
    cancel = page.locator(".replay-cancel")
    def submit_replay(plan):
        expect(start).to_be_enabled()
        with page.expect_response("**/api/tasks") as submitted:
            start.click()
        res = submitted.value
        assert res.ok, res.text()
        tid = res.json()["data"]["id"]
        body = res.request.post_data_json
        assert body["items"][0]["plan_digest"] == plan["items"][0]["plan_digest"]
        latest = page.locator(".task-row").first
        expect(latest.locator(".n")).to_have_text(body["name"])
        expect(latest).to_contain_text("已生成 2 / 计划 2", timeout=50000)
        with sqlite3.connect(root / "library/library.db") as db:
            rows = db.execute("SELECT segments FROM results WHERE task_id=? ORDER BY index_num", (tid,)).fetchall()
        actual = [[seg["candidate_id"] for seg in json.loads(row[0])] for row in rows]
        expected = [[seg["candidate_id"] for seg in entry["segments"]] for entry in plan["rows"][0]["preview"]]
        assert actual == expected, (actual, expected)
        return body

    for mode in ("fixed","cycle","random"):
        plan = replay("旧版 " + mode)
        result = plan["rows"][0]
        assert result["swap_mode"] == mode
        assert result["group_scope"] == ("b" if mode == "fixed" else "all")
        body = submit_replay(plan)
        assert body["items"][0]["swap_mode"] == mode
        assert body["subtitle"] == SUB and body["output_dir"] == output
    print("PASS 旧版固定 B、轮换、随机重跑并核对 6 条成片实际镜头")
    assert replay("单条配乐")["blocked"]
    checked_preview(page, page.locator(".plan-reduce").click)
    expect(start).to_be_disabled()
    expect(page.locator(".task-check")).to_contain_text("48")
    shot(page, "invalid-music")
    page.get_by_role("button", name="移除这些配乐").click()
    expect(start).to_be_enabled()
    cancel.click()
    plan = replay(NEW)
    assert plan["items"][0]["selection_seed"] == cfg["selection_seed"]
    assert [sample["matched"] for sample in plan["name_samples"]] == [True]
    body = submit_replay(plan)
    assert body["subtitle"] == SUB and body["music"] == bgm and body["output_dir"] == output
    assert all(body["items"][0][k] == v for k, v in cfg.items())
    changed = replay(NEW, ".rg-btn:nth-of-type(2)")
    assert [sample["matched"] for sample in changed["name_samples"]] == [False]
    assert changed["blocked"] and changed["rows"][0]["capacity"] == 1
    expect(start).to_be_disabled()
    expect(page.locator(".plan-shuffle")).to_be_disabled()
    shot(page, "regroup")
    plan = checked_preview(page, page.locator(".plan-repeat").click)
    body = submit_replay(plan)
    assert body["subtitle"] == SUB and body["music"] == bgm and body["output_dir"] == output
    item = body["items"][0]
    assert item["group_scope"] == "b" and item["overflow_policy"] == "repeat_after_exhaustion"
    assert all(item[k] == v for k, v in cfg.items() if k != "group_scope"), item
    with sqlite3.connect(root / "library/library.db") as db:
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 11
        stored = db.execute("SELECT config,music,subtitle,output_dir FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
        assert json.loads(stored[0])[0]["group_scope"] == "b"
        assert json.loads(stored[1]) == bgm and json.loads(stored[2]) == SUB
        assert Path(stored[3]).resolve() == Path(output).resolve()
        for segments, in db.execute("SELECT segments FROM results WHERE task_id=(SELECT MAX(id) FROM tasks)"):
            assert [seg["letter"] for seg in json.loads(segments)] == ["b"] * 4
    page.locator(".task-row").first.get_by_role("button", name="查看成片").click()
    expect(page.locator(".result-sets")).to_contain_text("实际 1 套不同组合")
    shot(page, "results")
    page.locator(".r-card").nth(1).click()
    expect(page.locator(".preview-side")).to_contain_text("条目 1 · 第 2 条 · 第 2 轮")
    expect(page.locator(".seg-strip .seg-item").first).to_contain_text("#")
    page.keyboard.press("Escape")
    create.click()
    expect(count).to_have_value("9")
    print("PASS 配乐序号失效拦截，A 组重跑和换 B 保留去重/原配置并实际渲染各 2 条，新建草稿保留")

    # 对照真实出片套件的相同选片参数。使用重跑入口恢复种子，不干预新建时的随机源。
    queue.click()
    plan = replay(MATCHED)
    assert plan["items"][0]["selection_seed"] == "wamx-render"
    row = plan["rows"][0]
    assert row["item_index"] == 0 and row["count"] == row["distinct"] == 36
    page.set_viewport_size({"width": 1366, "height": 1060})
    page.locator(".plan-preview-toggle").click()
    samples = page.locator(".plan-preview .plan-sample")
    expect(samples).to_have_count(5)
    labels = []
    for i, sample in enumerate(row["preview"]):
        names = [seg["media_name"] for seg in sample["segments"]]
        for j, label in enumerate(names):
            expect(samples.nth(i).locator(".plan-segment").nth(j)).to_contain_text(label)
        labels.append(names)
    page.locator("[data-page=task] .prod-header").first.evaluate("el=>el.scrollIntoView({block:'start'})")
    shot(page, "matched-preview")
    page.set_viewport_size({"width": 1366, "height": 2048})
    page.locator(".plan-preview").screenshot(path=SHOTS / "preview-five.png", animations="disabled")
    print("PASS 与真实样本相同种子 wamx-render 前五条预览", labels)


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        # 与实际入库的 resolve() 一致，避免 macOS 的 /var 链接触发重解析点保护。
        server.CACHE = root = Path(tmp).resolve()
        config = setup(root)
        port = server.free_port()
        proc = server.start_server(root / "library", port)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width":1366, "height":768})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(5500)
                try:
                    page.goto(f"http://127.0.0.1:{port}/?frame=frameless")
                    exercise(page, root, *config)
                    assert not errors, errors
                except Exception:
                    shot(page, "failure")
                    print(errors, page.locator(".task-check").all_inner_texts())
                    raise
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()

# Playwright 速查（本机已装 chromium，headless 模式）

## 最小脚本

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1366, "height": 768})
    page.goto("http://127.0.0.1:8765", wait_until="load")
    page.wait_for_load_state("networkidle")
    page.screenshot(path="work/ui-shots/x.png")
    browser.close()
```

## 常用动作

| 目的 | 写法 |
|---|---|
| 点击中文文本按钮 | `page.click("text=出片任务")` |
| 等元素出现 | `page.wait_for_selector(".task-row", timeout=8000)` |
| 取文本 | `page.locator(".page-head h1").inner_text()` |
| 取多个元素 | `page.locator(".card").all()` → `[c.inner_text() for c in ...]` |
| 填输入框 | `page.fill("input[placeholder*='搜索']", "关键词")` |
| 截图指定区域 | `page.locator(".panel").screenshot(path=...)` |
| 评测 JS | `page.evaluate("() => document.body.scrollHeight")` |
| 抓 console 错误 | `page.on("console", ...)` / `page.on("pageerror", ...)` |

## 本应用要点

- 单页三视图（素材库 / 爆款框架 / 出片任务），无 URL 路由，切页必须点 `.nav-tab`。
- 弹窗：`.modal`；确认框：`.confirm-*`；Toast：`.toast`。
- 素材卡片：`.card`；候选卡：`.cand`；任务行：`.task-row`。
- 截图基准：1366×768；页面顶栏 56px。

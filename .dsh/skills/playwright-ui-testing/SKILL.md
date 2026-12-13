---
name: playwright-ui-testing
description: 用户要求"自己看界面/截图/UI 检查/排版问题/前端验证/浏览器自动化/抓控制台报错"时用：用 Playwright 驱动本机浏览器打开本地 Web 应用（如 liqun 千川混剪的 127.0.0.1:8765），截图、点按、读 DOM、收集 console 错误。不要问用户要截图，自己打开看。
---

# Playwright 界面自检（playwright-ui-testing）

## 入口

- 用户说「看一下界面」「截个图」「排版有问题」「UI 测试」「验证页面」「控制台有报错」时进来。
- 前提：本机已装 Playwright（python 包 + chromium 浏览器），用工作区 `.venv/bin/python` 运行。
- 本工作区常见目标：liqun 千川混剪 Web 应用，默认 `http://127.0.0.1:8765`（端口可用 QCMIX_PORT 改）。

## 步骤

1. **确认服务在跑**：`curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8765/`。没跑就在后台起 `.venv/bin/python -m qcmix.serve`，等 2~3 秒。
2. **截图**：`.venv/bin/python .dsh/skills/playwright-ui-testing/scripts/shot.py --url http://127.0.0.1:8765 --out work/ui-shots`
   - 三个页面分别截（应用是单页三视图、无 URL 路由，必须点顶部导航）：
     `--click "text=爆款框架" --name fw`、`--click "text=出片任务" --name task`。
   - 常用参数：`--width 1366 --height 768 --wait 1500 --full-page --console`。
3. **读图**：用 read_image 打开截图，按「文字换行、挤压、截断、对齐、留白」逐项检查。
4. **需要交互时**：写一次性 Playwright 脚本（参照 references/playwright-cheatsheet.md），放 /tmp，用完即弃。
5. **出问题清单 + 修复**：按「页面 / 元素 / 现象」列出；能改的直接改 CSS，改完重截同角度对比。

## 容易出错的地方

- 没等 JS 渲染完就截图：goto 后必须 `wait_for_load_state('networkidle')`，再额外等 `--wait 800`。
- 中文选择器：Vue 渲染的文本用 `text=爆款框架`，注意全半角与空格一致。
- 点击前元素被遮挡/动画中：加 600ms 等待再截。
- 页面高度 100vh 时 `--full-page` 与普通截图相同，不必强求。
- 浏览器没装：报 `Executable doesn't exist`，执行
  `PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright .venv/bin/playwright install chromium`（国内镜像）。
- 截图尺寸基准 1366×768（设计稿基准）；看 9:16 素材区域时单独放大裁切。

## 怎样算办成

- 目标页面截图落在 `work/ui-shots/`，read_image 能看到真实渲染效果。
- 需要时列出 console 报错与页面错误。
- 发现的问题有明确「页面 + 元素 + 现象」描述；能修的已修并复截对比。

## 什么时候停下交给用户

- 需要登录、验证码或外部账号才能继续——停下问用户。
- 截图含用户真实素材名、账号等隐私且要外发——先问。
- Playwright 装不上（网络/权限）——如实说，请用户提供截图。

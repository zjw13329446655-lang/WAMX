---
name: design-system
description: 修改 WAMX 素材混剪工具的界面、样式、组件、配色、排版、动效之前必须先读：加载根目录 DESIGN.md（Google Labs DESIGN.md 格式）的唯一事实源，只用 design-tokens.css 的 token，按规范的对比度/状态/文案/无障碍门槛改，改完做截图与对比度自检。用户说"界面/UI/样式/组件/设计规范/配色/排版/界面丑/统一风格"时触发。
---

# 设计规范执行（design-system）

> **2026-12-06 v3.0 更新（优先于下文铁律第 2 条）**：项目已恢复「唯一品牌绿」——深色玻璃图标轨 + 分组筛选栏 + 黑面 + 品牌绿（只做品牌/选中/微光）+ 大圆角。以根目录 `DESIGN.md` v3.0 为准；仍禁止其他色相、彩色状态、彩色阴影、emoji。

## 进入条件

- 要改 `web/` 的任何 HTML/CSS/JS 视觉层，或新增页面/组件/状态；
- 用户说界面丑、不统一、要设计规范、要对齐设计稿；
- 要生成新的设计稿 HTML（`design/`）。

**先读**：根目录 `DESIGN.md`（规则，Google Labs DESIGN.md 格式）+ `design/design-tokens.css`（值）。两者冲突以 tokens 为准。
规范本身可用 `npx @google/design.md lint DESIGN.md` 校验（token 引用、结构、对比度）。

## 五条铁律（违反即返工）

1. **只用 token**：`var(--*)`，禁止裸 `#hex`、裸 `13px`、裸 `7ms`（token 定义处除外）。
2. **黑白灰，无第二色相**：墨色实心=主操作（深色主题反白）、白底描边=次要、虚线描边=破坏；**不用红/蓝/绿/黄/紫表达语义**；一屏最多 1 个黑色主按钮。状态靠「实心/描边/虚线 + 文字或图标」双编码，不靠明度。
3. **图标必须内联 SVG**（`viewBox 0 0 24 24`、`stroke-width 1.8`、`currentColor`、圆头），**禁止 emoji**。
4. **动效 160ms / 240ms**，只动 `opacity`/`transform`，必须写 `prefers-reduced-motion` 降级。
5. **离线零外链**：无 CDN、无在线字体、无图标库、无远程图片。

## 工作流

1. **盘点现状**：要改的页面/组件现在用了哪些类？哪些是 token、哪些是硬编码？
   `grep -nE '#[0-9a-fA-F]{3,8}|[0-9]+px' web/static/style.css | head -40`
2. **先定语义再定值**：这个颜色是「主操作」还是「链接」？这个间距属于哪一档？查 §4/§6 表，不要凭感觉取中间值。
3. **改 tokens 再改组件**：新值先进 `design/design-tokens.css`（唯一手写源）→ 跑 `bash tools/sync_tokens.sh`（生成 `web/static/tokens.css` 并 cmp 校验）→ 应用层差异只改 `web/static/style.css`（该文件**不含** tokens，别做拼接）→ 最后改组件类。
4. **状态补齐**：默认 / hover / active / disabled / loading / error / empty，缺一不可。
5. **自检**（见下），不过就回去改。

## 自检清单

- 对比度：正文 ≥4.5:1，图标/边界 ≥3:1，**以 DESIGN.md「对比度门槛」表为准**。重点：`--text-3` 仅装饰（浅 2.57 / 深 3.65）；`--text-2` 不要放 `--bg-3`（浅 4.30，禁 12px 文字）；深色 `--text-2` 也只有 5.53；开屏固定黑底用 `--splash-*`（18.0 / 6.05），不要借 `--line-*`（那组会随主题反转）。
- 字号只用 `--fs-10/11/12/13/14/16/20/30`；间距只用 `--s-1…8`；圆角只用 `--r-1…5/pill`。
- 状态不只靠颜色：失败/失效必须「颜色 + 文字/图标/形状」双编码。
- 1366×768 不换行、不横向滚动；1024 宽可用。
- 空态有且只有一个出口；错误说「发生了什么 + 怎么办」。
- `prefers-reduced-motion` 下无动画残留。
- 截图走查：调用 `playwright-ui-testing` skill，截素材库/框架/任务三页 + 弹窗，对照 `design/0X-*.html`。

## 常见坑（本项目真实返工点）

| 坑 | 正确做法 |
|---|---|
| 素材库工具行 6 个控件挤一行，小屏错位 | 搜索 220 → 筛选 → 竖线 → 导入 → 右侧重扫/标签；超出进「更多」 |
| 侧栏还在用 emoji | 换内联 SVG，见 `design-tokens.css` 图标段 |
| 详情弹窗布局「技术拼装」 | 左视频黑播放区 + 右信息栏，按 `04-素材库.html` |
| 原生 `confirm()` | 用 `.confirm-*` 应用内弹窗：破坏=墨色实心+斜纹（**不用红色**），可逆=次按钮 |
| 卡片墙筛选切换白屏 | 骨架屏 `.skeleton`，不要整页 spinner |
| 给静态卡片加阴影 | 白卡 + `--line-1` 描边；阴影只给 hover 与浮层 |
| 切槽位跳回顶部 | 保持 `scrollTop` + `scrollIntoView({block:'nearest'})` |
| 提示文案「出错了」 | 「无法读取资源库：数据库被占用。关闭其他窗口后重试。」 |
| 只改 `design-tokens.css` 却看不到变化 | 跑 `bash tools/sync_tokens.sh`；`web/static/tokens.css` 是生成副本，手改会被覆盖 |
| 把开屏当普通页面做主题适配 | 开屏固定品牌黑底（`--splash-*`，双主题一致），层在 `#app` 之外、`z-index 300`，且有 4s 兜底 |

## 交付

- 改了 token 或组件 → 回写根目录 `DESIGN.md` 对应章节 + 变更记录；
- 新增组件 → 满足「3 处场景 + 状态矩阵 + a11y + 全 token」四条；
- 品牌资产只用 `design/logo/` 里的文件，不重绘、不改色、不拉伸。

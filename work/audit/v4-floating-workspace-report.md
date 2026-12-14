# v4.0 悬浮工作台报告（2026-12-06）

## 1. 需求与决策

产品确认 v4 方向：桌面底 + 浮动图标轨/筛选栏/工具浮片/内容纸；磨砂低透玻璃；卡片墙在内容纸上、卡片不透明；取代 v3.4「内容不透明、玻璃只给轨/栏」；收起改为 A、1366 收起 5 列；素材库无限滚动；设置只保留主题 / 减少透明 / 减少动效；Tauri 桌面透显为后续。

## 2. 实现

| 文件 | 改动 |
|---|---|
| `design/design-tokens.css` | v8.0：新增 `--shell-pad/-gap`、`--toolbar-h/--chip-h`、`--sheet-pad/--grid-gap`、`--card-r`、`--glass-shell/panel/chip`、`--glass-float-blur`、`--paper-bg`、`--sh-float-block/chip/window` + 深色值 |
| `web/index.html` | 浮动壳（rail/panel/main）；`content-sheet` 包裹三页 subbar+正文；工具行拆浮片；设置浮层 + 轨底齿轮；移除分页；卡片入场 class/style；`?window=1` 适配 |
| `web/static/style.css` | v4 应用层：浮动壳、面板滑出 A、工具浮片、内容纸、5/4 列、无限滚动骨架/到底、设置浮层、减少透明/动效、窗口预览适配 |
| `web/static/app.js` | 无限滚动（offset 追加、loadingMore/noMore、骨架、卡片入场 240/8/18ms、失败提示）；收起 A 的 swap 淡入；设置三件套（localStorage + html 属性 + 头脚本提前落属性）；Esc 关闭设置 |
| `DESIGN.md` | v4.0 节（布局/材质/动效/组件/无障碍/样张）+ 版本映射 v4.0 ↔ v8.0 + 变更表 v4.0 |
| 样张 `design/10` | 标注 v4.0 视觉参考（已定稿）；`design/01–09` 保留 v3.4 历史 |

## 3. 自检

- 1366：轨 12–68 / 栏 78–318 / 主列 328–1354（1026）/ head 40 / 纸 694；展开 4×234、收起 5×234。
- 1024：展开 3×206、收起 4×213；无横向滚动；head 浮片单行。
- 三页（素材库/框架/任务）浮动壳 + 浮片 + 纸；console 0 error。
- 无限滚动 mock 120 条：初始 60 → 追加 60 → 到底；`loadingMore`/`noMore`/end 正常。
- 设置：主题/减少透明/减少动效均可持久化；Esc 关闭；`data-transparency`/`data-motion` 生效。
- 收起 A：面板滑出、主列瞬时换宽、网格淡入；`localStorage wamx-side` 记忆。
- `?window=1`：模拟桌面 + 30 圆角窗口 + 浮块磨砂玻璃；预览标签保留。
- tokens `cmp` SYNCED。

## 4. 未决 / 后续

1. **Tauri 透明窗 + Mica/Acrylic**（Windows）：浏览器默认是 `--bg-0` 实底，桌面透显靠 Tauri；`?window=1` 仅预览。
2. `design/01–09` 样张仍是 v3.4 视觉，不随 v4 重画；需要时逐页更新。
3. 5 列在 1366 的卡片 234（≥200）；6 列需降到 ~193，当前不采用。
4. 设置浮层是非模态 popover；未做焦点陷阱（Esc/外点关闭已做）。
5. 低端 Windows + 多玻璃性能复测（v3.4 未完成项延续）。

## 5. 修复（2026-12-06 · 减少透明主按钮）

- 现象：开启「减少透明」后，导入文件（及开始出片）变全黑/全白，文字不可见。
- 原因：`html[data-transparency="solid"] .page .content-head > .btn` 与 `@media (prefers-reduced-transparency)` 的 `.btn` 实底规则误伤了 `.btn-primary`：底色被改成 `--bg-1`，文字仍是 `--on-black`（浅色白底白字，深色黑底黑字）。
- 修复：两处选择器改为 `.btn:not(.btn-primary)`，主操作保持 `--btn-black` + `--on-black`；样张 `design/10` 的 `body.solid .v-chip` 同步 `:not(.v-primary)`。
- 验证：浅色浅色墨底白字、深色反白可读；导入文件 / 开始出片均可见；截图 `work/ui-shots/v4-app/fixed-solid-import-{light,dark}.png`。

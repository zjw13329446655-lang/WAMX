# v3.0-C 样张报告：04 素材库（新壳）+ 01 全局视觉规范

- 执行者：v3-samples-main（task-9）
- 时间：2026-12-06 01:2x（Asia/Shanghai）
- 契约：`docs/v3.0-实现规格-2026-12-06.md` §4 / §5 / §6C（§5 为 lead 01:13 更正后的「火焰不进入文字区」最终版）
- 依赖：`design/design-tokens.css` v7（tokens-impl 于 01:20 定稿；本报告截图均基于 tokens v7 最终版：轨图标白 78%、`.side-title`/`.side-item .n` 为 `--text-2`）
- 对比度数字按 lead 01:2x 更正：`--brand-700`/白 = **6.82:1**、黑卡次级白 56% = **6.43:1**，其余 13.28 / 15.6 / 17.4 / 1.27 不变
- 写范围（已遵守）：仅 `design/04-素材库.html`、`design/01-全局视觉规范.html`、`work/ui-shots/v3-samples/`（01-/04- 前缀）、本报告。**未改** tokens / theme.js / 02、03、05 样张 / web / DESIGN.md / 06、07、08。

---

## 1. 文件改动

| 文件 | 状态 | 说明 |
|---|---|---|
| `design/04-素材库.html` | 整页重写（570 → 692 行） | 旧 topbar + sidebar + toolrow 结构整体替换为 v3.0 新壳；演示数据/弹窗/交互保留 |
| `design/01-全局视觉规范.html` | 章节级更新（505 → 839 行） | 色板/圆角/材质/火焰/新壳/动效/状态表/文案更新，新增 04 材质、05 新壳、16 变更摘要三节 |

### 1.1 `04-素材库.html`

- **图标轨**：56px `.rail`（深色玻璃），`.rail-brand` 34×34 W 标（黑底白 W / 深色主题透明底白 W，`logo/wamx-mark-sq-64.png` 反白由 tokens 处理）；`.rail-nav` 三视图（素材库/爆款框架/出片任务，选中 `aria-current="page"`、白 16% 底 + 白图标，**不加绿**）；`.rail-spacer` + `.rail-sep` + `.rail-foot > .topbar-actions`（打开库文件夹 / 标签管理，第三格由 theme.js 注入主题切换，容器保留）。
- **筛选栏**：240px `.side-panel`（玻璃）。`.side-head` h1「素材库」+ meta（12 个素材 · 4 成片 · 8 片段）；`.side-scroll` 分组：快捷行（全部素材 / 已失效）、类型（成片 / 片段）、文件夹（七月拍摄 / 八月拍摄 / 拆条片段 + `.side-item.add` 新建文件夹）、标签（口播 / 特写 / 促销 / 信任背书 + `.add` 管理标签）；每行右侧 `.n` 计数；选中行 `.side-item.active`（accent-bg + text-1 + 左侧 3px 指示条 + 下边缘火焰，全部由 tokens 生成，**未另写火焰 CSS**）。底部 `.side-foot > .stats-box` 黑色统计卡（品牌绿点 + 4 成片 / 8 片段 / 2 失效，卡下边缘大火焰）。
- **内容区**：`.content-head`（高 60，白底）：搜索 220 + 导入类型 `.seg`（成片/片段，联动「导入文件/导入片段」文案）+ 扫描文件夹 + 导入文件 primary + 右侧重扫（`btn-sm`）+ 演示错误态图标按钮。`.content-sub`：筛选摘要「… · 共 N 个」+ 灰阶占位说明 + 视图切换占位（卡片 on / 列表 disabled）。`.content-body`：错误横幅 → 4 列卡片墙（`repeat(auto-fill,minmax(var(--grid-card-min,200px),1fr))`，实测 1366 = 4 列 / 1024 = 3 列）→ 灰阶说明脚注。内容区与卡片保持不透明，玻璃只在轨与筛选栏。
- **火焰**：只在筛选栏两处（`.side-item.active::after` / `.stats-box::after`，均为 tokens 伪元素，零额外 DOM）；轨与内容区无火焰；`visibilitychange` 给 body 加 `.app-hidden` 暂停。
- **保留的演示**：加载骨架（`.loading-grid`，480ms）、空态（搜索无结果 + 清空筛选）、错误横幅（页头图标切换）、详情弹窗（类型/时长/分辨率/大小/拆条状态/路径/评分/标签/移动/拆条入库/重新拆条/移出）、应用内确认弹窗（确认类点遮罩不关闭 + Esc + 焦点锁）、扫描弹窗、标签管理弹窗、导入进度浮卡、Toast、库统计数字滚动。
- **JS**：旧脚本与旧结构（toolbar select、侧栏滑动指示条）耦合，已重写为最小演示脚本（约 330 行）：单选筛选模型（同一屏幕只有 1 个 `.side-item.active` → 只有一处行火焰）、搜索即筛、骨架屏、空/错误态、详情/确认/扫描/标签/导入/统计滚动、`aria` 完善（详情星级改 `<button>`、卡片可键盘 Enter 打开、toast/导入卡 `role=status`、筛选摘要 `role=status`）。
- **设计样张标注**：新壳无文档顶栏，版本标注放在固定右下 `.proto-tag`「设计样张 · 非产品界面 · 对齐 DESIGN.md v3.0 / tokens v7」，不侵占产品形页头。

### 1.2 `01-全局视觉规范.html`

- **页头**：`.topbar` 仅 W 标 + 文档标题「全局视觉规范 v3.0 · tokens v7」+ theme.js 注入的主题切换；下方保留「设计样张 · 非产品界面 · 对齐 DESIGN.md v3.0 / tokens v7」。
- **01 色彩系统**：黑白灰（浅/深两套 token swatch）保留；新增 **品牌绿阶**（--brand-50/300/500/600/700 + --brand-ink + --brand-text，含 13.28 / 6.82 / 15.6 对比度与「绿不做状态语义、禁止绿字白底 1.27:1」）；新增 **黑面** swatch（--ink-card/-2/-line/-text/-text-2，17.4 / 6.43）；新增 **壳层玻璃** swatch（--glass-rail-bg / --glass-side-bg / --glass-blur-strong + 白名单/降级说明）；新增 **对比度表**（6 行，含 6.82/6.43 修正值）；新增 **禁令**（「只允许品牌绿且只做品牌/选中/光效」，禁止其他色相、彩色状态、彩色阴影、绿字白底）；语义编码/链接与焦点文案同步更新（品牌绿不参与状态）。
- **03 圆角**：改为 v3.0 档位演示 8/14/24/28/30/pill（--r-1…--r-6），附「同屏 ≤4 种」与控件示例；间距/阴影保留。
- **04 材质（新增）**：①玻璃壳层演示（壁纸 + 真实 `.rail` + `.side-panel` + 不透明内容卡，含 @supports / reduced-transparency 降级说明）；②黑面示例（黑统计卡 + 黑色主按钮 + 一屏 ≤3 约束）；③品牌火焰演示（真实 `.side-item.active` + `.stats-box`，含「重播火焰」按钮；位置/形态/动画/降级四条口径 + 6.5s/8.5s）。
- **05 新壳（新增）**：最小可运行壳（真实 `.app-shell` + `.rail` + `.side-panel` + `.content-head/.content-sub/.content-body` + 4 张 mini 卡），尺寸说明（56/240/60/minmax(200,1fr)/1366 4 列/1024 3 列/窗口圆角 30 由桌面壳）；组件规格表（rail/rail-btn/side-panel/side-item/add/stats-box/content-*）；键盘与语义说明（aria-current、深色轨白环 + 绿光外晕、禁止 outline:none 覆盖 :focus-visible）。
- **06 动效**：lead 改为含「v3.0 唯一环境动效例外 = 品牌火焰」；新增第 ⑩ 张火焰卡；③ 由「侧栏指示条滑动」改为「筛选行选中（指示条 + 下边缘火焰）」。
- **07 图标 / 08 按钮 / 10 徽标 / 13 状态总览表**：图标尺寸更新为轨 20 / 筛选行 17 / 内容按钮 15；按钮明确「绿不做主操作色、一屏黑面 ≤3」；徽标明确「绿不用于徽标与状态」；状态表新增 `.rail-btn` / `.side-item` / `.stats-box` 三行并按 v3.0 选中态改写。
- **14/15/16 章节**：保留 v2.3（换组再出/设为组/标签中性化）与 v2.4（重新拆条确认）演示；新增 16「v3.0 变更摘要」表（颜色/黑面玻璃/布局/形状/动效/组件/无障碍/治理）。全部标题重新编号 00–16。
- 原有弹窗/Toast/星级/焦点锁演示保留，并新增 `replayFlame()` + visibilitychange 暂停。

---

## 2. 验收自检（Playwright / Chromium / file:// 直接打开）

| 检查项 | 结果 |
|---|---|
| console error / pageerror（01、04 × 浅/深 × 1366/1024） | **0**（含交互过程：筛选/搜索/空态/错误态/详情/确认/标签/扫描/导入） |
| 横向滚动 | 04：`scrollWidth == innerWidth`（1366/1024）；01：同为 1366/1024 无横向溢出 |
| 04 卡片列数 | 1366 → **4 列**（内容宽 1030，卡片 ≈245px）；1024 → **3 列**（688，卡片 ≈218px） |
| 04 结构 | `.rail` 56px 玻璃（backdrop-filter: blur(28px) saturate(1.7)）、`.side-panel` 240px 玻璃、`.stats-box` 黑卡、`.side-item.active` = 1（唯一火焰行） |
| 04 火焰 | 仅筛选栏两处（选中行下边缘 + 黑统计卡下边缘），可见不过曝、不进入文字区；reduced-motion 下 `animation-name: none`（静态）；`visibilitychange` 暂停规则已挂 |
| 04 键盘/语义 | 轨 `.rail-btn[aria-current="page"]`；Tab 首焦点在轨品牌块，焦点环 = 2px 白 65%（深色轨规则）；theme.js 注入按钮在轨底 `.topbar-actions`；主题切换写入 localStorage |
| 01 内容 | 色板 6 组、品牌绿阶/黑面/玻璃/对比度/禁令齐全；圆角 8/14/24/28/30/pill；材质玻璃/黑面/火焰 + 重播；新壳最小壳 + 组件规格表；动效 ⑩ 火焰卡；文案「只允许品牌绿」替换旧「禁止色相」 |
| 01 交互 | 「重播火焰」生效（animation flame-breathe / flame-lick 重新开始）；确认弹窗 Esc 关闭；弹窗动效预览可开；reduced-motion 下火焰伪元素 `animation-name: none` |
| 离线 | 全部资源本地：design-tokens.css / theme.js / logo png / 内联 SVG，无外链、无 emoji、无构建 |

> 注：`prefers-reduced-transparency` Chromium/Playwright 无直接模拟开关，未做系统级截图；tokens 已内置 `@media (prefers-reduced-transparency: reduce)` 实底 + 隐藏火焰规则，本报告仅做代码确认。

---

## 3. 截图（`work/ui-shots/v3-samples/`，01-/04- 前缀）

**04 素材库（全页 = 拉高视口以完整展示 4 列 × 3 行卡片墙；应用本身 100vh 无文档滚动）**
- `04-素材库-1366-light.png` / `04-素材库-1366-dark.png`（1366×768 首屏）
- `04-素材库-1366-light-full.png` / `04-素材库-1366-dark-full.png`（1366×1180，完整卡片墙 + 黑统计卡火焰）
- `04-素材库-1024-light.png` / `04-素材库-1024-dark.png`（1024×768，3 列）
- `04-素材库-1024-light-full.png` / `04-素材库-1024-dark-full.png`（1024×1320）
- `04-素材库-详情弹窗-1366-light.png`、`04-素材库-确认弹窗-1366-dark.png`（保留演示证据）

**01 全局视觉规范（浅/深）**
- `01-全局视觉规范-1366-light.png` / `-dark.png`（首屏含页头与 W 标）
- `01-全局视觉规范-1366-light-full.png` / `-dark-full.png`（整页 1366×11967）
- 章节细看：`01-色彩与对比度-1366-{light,dark}.png`、`01-圆角与阴影-…`、`01-材质与火焰-…`、`01-新壳组件-…`、`01-动效与火焰-…`

---

## 4. 未做项 / 限制 / 风险

1. **未改**（越界项）：tokens、theme.js、02/03/05 样张、06–08 样张、web/、DESIGN.md、docs/；04 火焰直接复用 tokens 类，未另写一套（按 lead 指示）。
2. **04「全页」截图**用拉高视口实现（应用为 100vh 固定壳，文档本身不滚动）；若 lead 需要严格 1366×768 全页截图，以 `04-素材库-1366-*.png` 为准。
3. **火焰亮度**由 tokens v7 最终规则决定（`--flame-core` 0.95 + blur 8px），本页未覆盖；黑统计卡靠视口底部，火焰下缘贴屏幕底，截图可见但被屏幕底边截断属预期（真实应用同样贴底）。
4. 01 整页高约 11967px，full 截图体积约 2MB/张；审阅建议用章节细看截图。
5. `prefers-reduced-transparency` 未做系统级模拟（见 §2 注）；reduced-motion 已实测。
6. 04 的库统计/侧栏计数为**演示数据**（12 个素材自洽：4 成片 / 8 片段 / 2 失效；导入/扫描后数字滚动为演示动画），非真实库数据。
7. 04 页头「设计样张」标注放在固定右下角 tag（新壳无文档顶栏，避免污染产品形页头）；01 的标注在顶栏下方。
8. 与并发执行者共享 `work/ui-shots/v3-samples/`：仅新增/清理 01-/04- 前缀文件，未触碰 02/03/05- 前缀。

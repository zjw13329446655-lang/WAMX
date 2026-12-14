# 设计样张 01–06 修复报告（修复 B · task-4）

> **范围**：只改 `design/01-全局视觉规范.html`、`02-框架编辑器.html`、`03-任务面板.html`、`04-素材库.html`、`05-品牌标识.html`、`06-启动动画.html` 六份 HTML。
> `design/design-tokens.css`、`design/theme.js`、`web/`、`DESIGN.md`、`docs/` 一律未动（由并行修复员负责）。
> **规范依据**：`DESIGN.md` v2.5（唯一事实源）+ `design/design-tokens.css` v6（值）。design-system 技能第 2 条「蓝红绿」已过时，本项目全黑白灰、状态靠填充/描边/虚线 + 文字双编码。
> **复核方式**：`.venv/bin/python work/audit/make_fix_shots.py`（Playwright/Chromium，`file://` 打开，`localStorage('wamx-theme')` 置主题、断言 `data-theme`，1366×768）。
> **证据目录**：`work/audit/shots/fix/`（65 张：浅/深整页、顶栏、弹窗、骨架屏、控制条、05 深色分区），另有 `checks.json`（断言明细）与 `console-errors.json`（**12 次页面加载 console error = 0**）。

---

## 0. 复核结论（自动断言，全部通过）

| # | 断言 | 实测 |
|---|---|---|
| 1 | 01–06 顶栏品牌只有 W 标（无 `img.wordmark` / `.brand .sub`） | 6/6 `hasWordmark=false, hasSub=false` |
| 2 | 01 页面渲染文本无「红/蓝/绿/橙/紫/系统色」 | `[]` |
| 3 | 01 对比度文案为 18.15、失效为「四重信号」、含 v2.3/v2.4 示例 | `true/true/true` |
| 4 | 05 深色展示台文字对比度全部 ≥4.5:1 | `05_dark_contrast_bad = []`（§②表格 5.07、§⑥规则 17.6、§⑦文件表 5.07/17.6…） |
| 5 | 05 页面最大宽 1240、文档小字存在 | `1240px` / 「设计样张 · 非产品界面 · 对齐 DESIGN.md v2.5 / tokens v6」 |
| 6 | 02 原生 `confirm()/prompt()` 清零且确认/重命名弹窗可打开、Esc 可关 | 0 处；`02_confirm_visible=true`、`02_rename_visible=true`、`esc_closes=true` |
| 7 | 02 候选多选批量条：已选 3 个、操作条显示 | `count=3, visible=true`（浅/深） |
| 8 | 02「规则」按钮默认按 auto_rule 条件隐藏 | `display:none=true`（浅/深） |
| 9 | 03 取消任务出现应用内 danger 确认（浅/深）、失败行名称加粗 | `visible=true`、`danger=true`、`fontWeight=600` |
| 10 | 04 加载态有骨架卡（.loading-grid）、页头存在、工具行不换行/无毛玻璃 | `sk-card=12 张 204×172`（浅/深）、`h1=素材库`、`toolbar height=65（未换行）`、`backdropFilter=none` |
| 11 | 04 详情「已拆条 → 重新拆条」+ danger 确认 | 浅/深 `dSplitLabel=重新拆条` |
| 12 | 06 控制条无橙色、状态/跳过提示 rgba(255,255,255,.62) | `warn=rgb(110,110,115)`（浅）/`rgb(161,161,166)`（深）；`status/skip=rgba(255,255,255,0.62)` |
| 13 | 弹窗 Esc / 点遮罩 / 焦点锁（01/02/03/04） | 打开后焦点在弹窗内 `true`；Esc 关闭 `true`；确认类点遮罩不关闭 `true` |
| 14 | 06 模拟主界面顶栏仅 W 标、右动作=打开库文件夹 | `mock_topbar_wordmark=false`、文本=「打开库文件夹」 |
| 15 | 6 页 HTML 标签闭合平衡、无外链、无原生对话框 | 全部 OK |

截图对照：`01-global-light-settled.png`/`01-global-dark-settled.png`、`05-dark-sect2/3/6/7.png`、`02-confirm-modal-*.png`、`02-rename-modal-*.png`、`03-cancel-confirm-*.png`、`04-loading-*.png`、`04-library-*.png`、`06-ctrl-*.png` 等（完整清单见 §5）。

---

## 1. P1 必修（全部落地）

### 1.1 品牌壳统一（A01/B04/B05，01–06）

- 01–05 顶栏删除 `<img class="wordmark">` 与 `<span class="sub">`，只留 W 标；06 模拟主界面顶栏同样删字标（`class="wm"` 与样式一并删除）。
  - 01 `:45-61`、02 `:34-47`、03 `:50-63`、04 `:40-53`、05 `:69-73`、06 `:179-183`。
- 页头版本信息改为内容区一条小字「设计样张 · 非产品界面 · 对齐 DESIGN.md v2.5 / tokens v6」：01 `:61`、02 `:52`、03 `:68`、04 `:58`、05 `:74`；06 放在原型控制条 `:207`「设计样张 · 未接入客户端 · 对齐 DESIGN.md v2.5 / tokens v6」。
- 顶栏右侧动作按 A02 统一为全局动作「打开库文件夹」（01–04、06 mock）；页面级动作移到 `.page-head .actions`：02 复制框架/保存更改（`:47-76`）、03 打开输出文件夹（`:64-73`）。
- 证据：`*_topbar-light.png`、`06-splash-*-settled.png`。

### 1.2 05 品牌页（B05/B06/B19/B20）

| 子项 | 改了什么 | 位置 | 证据 |
|---|---|---|---|
| ① 去字标 | 顶栏只留 W 标，加入文档小字 | `:69-74` | `05-brand-topbar-light.png` |
| ② 修自相矛盾 | §② 表格「字标·产品顶栏不使用」保留；§③ 标题改「应用内与品牌展示尺寸」，字标说明改「启动页/品牌页字标 16–32px（h32 / h96 定高资产）；产品顶栏不使用字标」 | `:152`、`:165` | `05-brand-dark-full.png` |
| ③ 使用边界 | 新增小节：产品界面=只 W 标；品牌展示=可用字标/锁版；设计样张页头属文档壳非产品界面 | `:125-150` | `05-dark-boundary.png` |
| ④ 深色白底白字 P1 | `.stage` 内重定义 `--text-1/2/3`、`--line-*`、`--bg-*`、`--accent*`、`--focus-ring` 为浅色值并 `color:var(--text-1)`；`.stage.dark` 反向恢复深色语义并 `color` 重算；尺寸卡/表格/规则/文件表全部可读 | `:16-41` | `05-dark-sect2/3/6/7.png` |
| ⑤ 展示页宽 | `max-width:1120px → 1240px` | `:9` | `05-brand-dark-full.png` |
| ⑥ 字号合阶 | `.sect>h2 22px → var(--fs-20)` | `:11` | 同页 |

附带：`.size-cell span`、`.color-chip span` 由 `--text-3` 升 `--text-2`（2.57→5.07）；`✔/✘` 换内联 SVG；`.do-dont .bad` 底改 `--bg-0` 使 12px 文本由 4.30 升 4.65；`.stage.dark` 底色改 `var(--log-bg)`、说明字 rgba `.5→.62`。

### 1.3 01 全局规范（B07/B08/B10/B31）

- 清旧文案（全页 `grep 红|蓝|绿|橙|紫|系统色` = 0）：
  - §00 `:65`「全站单一墨色体系 …」；§01 `:74`「界面只用黑白灰 …」；
  - 对比度 `:122` 18.67 → **18.15**，并去掉旧色彩句；
  - §06 `:221`「破坏操作=虚线墨描边（.btn-danger），确认删除才实心墨底+斜纹（.btn-danger-solid）」；
  - §08 `:265`「badge · 中性灰编码：实心/描边/虚线」；
  - §09 `:290`「失效四重信号」、`:292`「灰阶 + 斜纹遮罩 + 虚线框 + 居中反白徽标」；`:307` 增「演示占位图为灰阶…」；
  - §10 `:314`「危险操作 = 墨色 danger 图标 + 实心斜纹按钮」。
- 补 v2.3 示例 §12 `:358-414`：任务行内「换组再出」（a 实心 / b 淡底描边 / c 虚线，`seg.on.a/b/c` 三重编码）、设为组多选批量条（已选 N / 设为组 / 移除）、标签胶囊中性化。
- 补 v2.4 示例 §13 `:416-427`：拆条入库 → 已拆条 12 段 → 重新拆条 danger 确认（说明删除现有片段含标签、不可撤销），演示按钮 `openConfirm('resplit')` `:424`。
- 字阶：`.sect>h2` 22→`var(--fs-20)`、`.no` 14→`var(--fs-14)`。
- 证据：`01-sect12-v23-light.png`、`01-sect13-v24-light.png`、`01-resplit-confirm-light.png`、`01-global-*-settled.png`。

### 1.4 02 框架编辑器（A16/A17/A18/A29）

- 原生对话框清零：`delSlot`、`renamePrompt`、`removeCand/removeSelected`、删除框架全部改应用内组件——通用 `#confirmModal`（danger，`data-confirm` 点遮罩不关）`:146`，重命名 `#renameModal`（输入框 + Enter 提交）`:163`；`askConfirm()` `:365`、`openModal()` `:384`。
- 候选改多选：`selectedCands = new Set()`，多高亮 + 勾标（`.csel`，`:24`）、底部批量条「已选 N 个 / 设为组 a b c / 移除」`:101-114`；`setGroup` 批量生效 `:307`。
- 「规则」按钮按 auto_rule 显隐 `:93`、`:354`；开自动拉取才出现规则条与按钮。
- 附带：`删除框架` 按钮改 `confirmDeleteFramework()`；槽位删除成功 toast 由「错误」改「ok」；候选移除 ✕ 换内联 SVG；候选区加灰阶占位说明。
- 证据：`02-confirm-modal-light/dark.png`、`02-rename-modal-*.png`、`02-multiselect-bar-*.png`、`02-picker-modal-*.png`。

### 1.5 03 任务面板（A28/B11/B13/B30）

- 「取消任务」补应用内 warn 确认：`cancelTask()` `:360` + `#confirmModal` `:216`（标题「取消任务？」、后果说明、危险确认按钮；可点遮罩不关、Esc 关）。
- 失败行名称加粗：`.task-row.fail .t-name .n{font-weight:600}` `:42`（tokens v6 已同规则；样张兜底，实测 computed 600）。
- 页面切换淡入：`.workspace page-fade` `:75`。
- 附带：日志 `✓/✗` 换内联 SVG（`:242`）；状态图标由 `var(--green/amber/red)` 改中性 `var(--text-1/2)`；1:1 比例去掉 `off-muted`、说明改为「无可用片段时后端跳过并写日志」（`:144`、`:311`）；结果区加灰阶占位说明 `:170`；顶栏/页头动作按 A02 拆分。
- 证据：`03-cancel-confirm-light/dark.png`、`03-results-light/dark.png`、`03-task-light/dark-settled.png`。

### 1.6 04 素材库（A03/A06/A31/B18/B23/B12/A14/A15）

| 子项 | 改了什么 | 位置 | 证据 |
|---|---|---|---|
| ① 骨架屏 P1 | 加载容器改为 tokens 的 `.loading-grid`（原先 `.grid-wall` 包 `.sk-card` 选择器不匹配→空白）；`#grid` 改为普通容器、结果再包 `.grid-wall`；加载期 `aria-busy=true` | `:314-325`、`:19` | `04-loading-light/dark.png`（12 张骨架 204×172） |
| ② 页头 | 新增 `.page-head`（h1 素材库 + 副标 + 文档小字），与应用一致 | `:54-66` | `04-page-head-light.png`、`04-library-*.png` |
| ③ 导入类型 | 工具行补 `.seg`「成片 / 片段」，导入按钮文案联动（导入文件/导入片段） | `:139-147`、`:481` | `04-library-*.png` |
| ④ 工具行去毛玻璃 | `background:var(--bg-1)`，删 `backdrop-filter` | `:14` | checks：`backdropFilter=none` |
| ⑤ title | `liqun → WAMX · 素材库` | `:5` | — |
| ⑥ 卡片写死值 | 卡片右下「拆条/原片」写死 rgba/hex 改为 `.tags-mini`+`.chip-mini`（token），并展示真实标签胶囊 | `:20-21`、`:343-352` | `04-library-*.png` |
| ⑦ 重新拆条 | 详情 dl 增「拆条」行；video 且已拆条 → 主操作变「重新拆条」，danger 确认「会删除现有片段（含标签）」；片段/失效不显示拆条 | `:205-209`、`:357-402` | `04-detail-resplit-*.png`、`04-resplit-confirm-*.png` |
| ⑧ 灰阶说明 | 页头小字 + 详情弹窗各一条 | `:58`、`:210` | 同上 |

附带：删除文件夹/删除标签/移出资源库全部改应用内确认（`askDeleteFolder :412`、`askDeleteTag :420`、`askRemoveMedia :403`）；详情/扫描/标签弹窗统一 Esc+遮罩+焦点锁；空 `src=""` 清除；`<img>` 补 alt；侧栏宽 `var(--sidebar-w,240px)`；搜索宽 `var(--search-w,220px)` + input 撑满。

### 1.7 06 启动动画（B24/B27/B26/A01）

- 唯一色相 `#b26500` 清除：`#ctrl .tag.warn` 改 `color:var(--text-2)` + 虚线圈 + `⚠` 符号（`aria-hidden`）`:146`、`:212`。
- 模拟主界面顶栏去字标（`.wm` 删除）`:179`；右动作改「打开库文件夹」`:183`。
- 启动页状态字 rgba(255,255,255,.34→.62) `:86`、跳过提示 .3→.62 `:93`、静音关闭态也提到 .62。
- 原型控制条整条 token 化（去掉 rgba 白底/黑字硬编码），并注明「样张，未接入客户端」`:207`。
- 附带：`--ink` 复用 `var(--log-bg)`；body 字体改 `var(--font-ui)`；`keydown` 修复隐式 `event` 引用并保留「任意键跳过」；`aria-label` 补静音按钮。
- 证据：`06-ctrl-light/dark.png`、`06-splash-*-settled.png`。

---

## 2. P2 / P3 尽量做（本轮已落地）

- **A05/A07** 侧栏/搜索宽度改走 tokens（`--sidebar-w`、`--search-w`，均带 fallback），04、06 已用。
- **A09** 素材卡右下由类型胶囊改真实标签胶囊（`.chip-mini`，颜色走 token）。
- **A13/B15** 01/02/03/04 弹窗统一：Esc 关闭、点遮罩关闭（`data-confirm` 确认类除外）、打开聚焦主按钮、Tab 焦点循环。自动断言 13 项通过。
- **A14** 04 详情「拆条」按钮按素材类型/失效态显隐；失效状态用 badge 表达。
- **A18/B12** 02 删除槽位/删除框架/移除候选、04 删除文件夹/删标签/移出资源库/重新拆条全走应用内确认。
- **A24** 03 1:1 比例去掉不可选态，按后端跳过策略描述。
- **A30** 06 字体改走 `--font-ui`（tokens v6 已是 Inter 栈，见 §4 依赖）。
- **B18** 04 工具行去毛玻璃；媒体角标 blur 保留（tokens 白名单内）。
- **B23** 01/04 title 去 liqun；6 页统一版本小字。
- **B24/B27** 06 见 §1.7。
- **B28** 02 候选移除 ✕、05 正误 ✔✘、03 日志 ✓✗ 全部换内联 SVG；01/04 的 ★/⚠ 保留并补 `role="img"/aria-hidden`。
- **B29（部分）** 图标按钮补 `aria-label`、弹窗补 `role="dialog" aria-modal`、04 加载区 `aria-busy`、星级 `role="img" aria-label`。
- **B30** 02 `.editor`、03 `.workspace`、04 `demoNav` 加 `page-fade`。
- **B31** 01「失效四重信号」计数与 DESIGN:264 对齐。
- **B19** 05 展示宽 1240；**B20** 01/05 22px→20px。
- **B21（部分）** 01 `#eee` 等演示外裸值收敛；05 展示台改 token 局部作用域；卡片墙列宽统一用 `var(--grid-card-min,200px)`（01 `.grid-demo`、04 `.grid-wall`、06 `.app-grid`）。

---

## 3. 未做及原因（明确清单）

1. **B14 中性状态 token 命名**（`--green/--red/...`、`.badge.blue/.green/.red`、`.seg.on.a/b/c` 的彩色类名）：值已是黑白灰，但改名需先改 `design-tokens.css` 并全库替换；属 tokens 负责人范围，样张只沿用现有类名，未自造新 token。
2. **B22 `text-3` 信息文字升级**：01 色板数值文字、02 `slot-count`、03 部分 meta、04 侧栏标题等仍是 `--text-3`（浅 2.57 / 深 3.65）。本轮只把 05 尺寸/色彩标签升到 `--text-2`；其余等 tokens 侧「text-3 信息色」落地后统一（任务说明里该项由 tokens 修复员处理）。
3. **A19/A21/A22/A23/A26/A27 样张 vs 应用形态差异**（换组再出说明条、进度 x/y、结果卡入口、换片图示 5 格、日志分级渲染、预览弹窗结构）：判断为「应用向样张对齐」的应用侧待办，样张保持原（更完整）形态，未改；仅 01 补 v2.3 任务行内示例。
4. **B20 tokens 内 15px/9px 越档、B21 剩余裸值清零**：任务要求「裸值收敛只做布局级，不要求清零」；缩略图灰阶调色板（#3a3a40 系列）是演示占位图（已加说明，按产品决策豁免）；01 色板 hex 为 token 值展示；05 展示台浅色作用域是有意为之的固定浅色值；页脚 96px 等无对应 token 的布局值保留。
5. **B29 全量 a11y**：toast `role=status`、下拉/分段方向键、读屏全流程未做（原型级）；已完成图标按钮 aria、dialog 语义、焦点锁、加载 aria-busy。
6. **A30 Inter 实际字形**：`design/` 侧没有 woff2 资产，样张虽走 tokens 的 Inter 栈但实际回退 PingFang/微软雅黑，与真实应用（`web/static/vendor/fonts` 本地 Inter）仍有字形差异。需把字体资产复制进 `design/` 或按 DESIGN:169 已知偏差处理；本轮未复制（避免越界改资产目录）。
7. **B17 动效口径**（「只动 opacity/transform」vs 06 故障切片 clip-path/filter）：属于 DESIGN 规范可执行性问题，由 DESIGN/docs 负责人改口径，样张未改；06 已自带 `prefers-reduced-motion` 静态首帧，01–05 的全局降级依赖 tokens v6（见依赖）。
8. **A12/A27 应用侧弹窗头部/元信息**：属 `web/` 应用待办，未改 web。

---

## 4. 依赖（并行 tokens v6，本报告只登记不改）

| 依赖 | 用在哪 | 现状 |
|---|---|---|
| `--search-w:220px` | 04 工具行搜索 `.toolbar-row .search-wrap` | tokens v6 已有；样张写 `var(--search-w,220px)` 带 fallback |
| `--grid-card-min:200px` | 01 `.grid-demo`、04 `.grid-wall`、06 `.app-grid` | tokens v6 已有；带 fallback |
| `--sidebar-w:240px` | 04 `.sidebar`、06 `.app-side` | tokens v6 已有；带 fallback |
| 全局 `prefers-reduced-motion` 块 | 01–05 的 hover/弹窗/骨架降级 | tokens v6 已补全局块（B16）；样张不再各自实现 |
| Inter 字体栈 `--font-ui/--font-num` | 全页字体 | tokens v6 已改 Inter 栈（`design/` 无 woff2，见 §3.6） |
| `.task-row.fail .t-name .n{font-weight:600}` | 03 失败行名称加粗 | tokens v6 已补；03 另留同值兜底规则 |
| `text-3 信息色` | 01/02/03/04 信息小字 | 未阻塞本轮；见 §3.2 |
| `.loading-grid` 骨架结构 | 04 加载态 | tokens 原有，已正确使用 |

---

## 5. 复现与证据

```bash
cd /Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪
.venv/bin/python work/audit/make_fix_shots.py     # 重新生成 65 张截图 + checks.json
cat work/audit/shots/fix/checks.json              # 全部断言明细
cat work/audit/shots/fix/console-errors.json      # 12 次加载，console error 0
```

核心证据（`work/audit/shots/fix/`）：

- **01**：`01-global-light-settled.png`、`01-global-dark-settled.png`、`01-sect12-v23-light.png`、`01-sect13-v24-light.png`、`01-resplit-confirm-light.png`、`01-states-light.png`
- **02**：`02-confirm-modal-light/dark.png`、`02-rename-modal-light/dark.png`、`02-multiselect-bar-light/dark.png`、`02-picker-modal-light/dark.png`
- **03**：`03-cancel-confirm-light/dark.png`、`03-results-light/dark.png`、`03-task-light/dark-settled.png`
- **04**：`04-loading-light.png`、`04-loading-dark.png`、`04-page-head-light.png`、`04-library-light/dark.png`、`04-detail-resplit-light/dark.png`、`04-resplit-confirm-light/dark.png`
- **05**：`05-brand-dark-full.png`、`05-dark-sect2/3/6/7.png`、`05-dark-boundary.png`
- **06**：`06-ctrl-light/dark.png`、`06-splash-light/dark-settled.png`
- **顶栏**：`01-global-topbar-light.png` … `06-splash-topbar-light.png`

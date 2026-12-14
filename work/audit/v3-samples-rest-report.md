# v3.0-D 执行报告：样张 02 / 03 / 05（新壳同步）

日期：2026-12-06 · 执行者：samples-rest（v3-samples-rest）· 共享任务：task-10
契约：`docs/v3.0-实现规格-2026-12-06.md` §1/§2/§4/§5/§6D · token：`design/design-tokens.css` v7（v3-tokens 于 01:20 定稿并同步 `web/static/tokens.css`，`cmp` 通过）

## 1. 改动文件（仅写范围内）

| 文件 | 状态 |
|---|---|
| `design/02-框架编辑器.html` | 重写为 v3.0 新壳（内容/交互全保留） |
| `design/03-任务面板.html` | 重写为 v3.0 新壳（内容/交互全保留） |
| `design/05-品牌标识.html` | 页头改新壳语言 + 使用边界/色板更新，其余章节保留 |
| `work/ui-shots/v3-samples/02-*.png`、`03-*.png`、`05-*.png` | 1366 浅/深 + 弹窗/页签/1024 证据截图 |
| `work/audit/v3-samples-rest-report.md` | 本报告 |

未改：`design/design-tokens.css`、`design/theme.js`、`design/01/04/06/07/08`、`web/`、`DESIGN.md`、`docs/`（05 顶部只用 04 既有链接回素材库样张；05 内 W 标/图标均复用 `design/logo/` 现成资产，未重绘）。

## 2. 改动摘要

### 2.1 `design/02-框架编辑器.html`（新壳）
- **外壳**：`.app-shell > .rail(56px 深色玻璃) + .side-panel(240px 玻璃) + .main-col`。轨顶 `.rail-brand`（`logo/wamx-mark-sq-64.png`，两主题自动反白/黑块）；`.rail-nav` 三个 `.rail-btn`（当前页 `aria-current="page"`，样张页间可点击跳转）；`.rail-spacer/.rail-sep`；`.rail-foot > .topbar-actions` 放打开库文件夹/标签管理，`theme.js` 注入主题切换（02/03 主题按钮在轨底，与规格 §4 一致）。
- **玻璃筛选栏**：`.side-head`「爆款框架 + meta（2 个框架 · 12 槽位）+ 文档标签」；`.side-scroll` 分「框架」「槽位」两组：`.side-title`（11px + 右侧加号 mini）、`.side-item`（框架行/槽位行，`role=button`、`tabindex=0`、`.n` 计数、`.side-item.active` 自动左指示条+行下火焰）、`.side-item.add` 幽灵行（新建框架、添加槽位共两处）；`.side-foot > .stats-box` 黑色统计卡（标题带品牌绿点、槽位/候选/框架 16px 数字、卡下火焰）。
- **内容区**：`.content-head`（框架名+meta · 自动拉取 switch · 编辑规则 · 添加候选 primary · 删除 danger）；`.content-sub`（当前槽位摘要 · 候选数 · 双击重命名/字母说明）；`.content-body`（9:16 候选竖卡网格 8 列、a/b/c 字母三重编码 + 选中勾标 + 时长 + 失效斜纹卡；空槽位空态；规则提示条随 switch 显示）；页脚 `.batch-bar`（已选 N / 设为组 a b c / 移除，默认演示选中 2 条）。
- **保留交互**：选材弹窗（搜索/比例过滤/多选/添加为候选）、重命名输入弹窗（双击侧栏槽位）、应用内确认弹窗（删除槽位/移除候选/移除已选/删除框架）、自动拉取 switch + 规则条、候选多选与设为组、Toast、modal Esc/遮罩关闭/焦点锁、主题切换。
- 数据：M3测试框架 6 槽位 · 22 候选（槽 01 展示 10 张候选以便首屏演示两行网格）。

### 2.2 `design/03-任务面板.html`（新壳）
- **外壳/筛选栏**：同 02 的玻璃轨 + 玻璃栏；栏内 `全部任务 5 / 任务状态（排队中 1 · 已出片 2 · 失败 1）/ 框架（M3测试框架 3 · 演示框架-收纳盒口播 2）`，底部黑色统计卡（已出片 2 / 失败 1 / 排队 1）。
- **内容页头**：新建出片任务+meta · 清空 · 开始出片（primary）；subbar 显示预计产出/框架数/换片方式/比例、队列摘要、打开输出文件夹。
- **配置三面板**：①选择框架（勾选 + 条数 stepper + 合计进度）；②换片方式（固定组/轮换/随机 三卡 + 当前组 a/b/c seg）；③出片比例（9:16/16:9/1:1 chips + 说明）。
- **右栏 tabs**：队列/日志/结果。队列行含状态**文字徽标**（出片中/已出片/排队中/失败，双编码：圆点/图标+文字）、进度、操作（暂停/换组再出/查看结果/取消/重试/查看日志）；失败行 = 灰底 + 左缘虚线墨条 + 名称加粗 + 深底日志 + 原因与建议；换组再出展开 a/b/c seg 并新建任务入队。日志页签为深底终端；结果页签为成片卡网格，点击开预览。
- **保留交互**：开始出片（框架校验/100 条上限/模拟队列进度）、取消任务应用内确认（不可逆类点遮罩不关闭）、换组再出、日志/结果页签切换、成片预览弹窗 + 片段序列 900ms 定时器自动高亮 + 点击定位、Toast、主题切换。
- 1024 适配：`.task-grid` 单列堆叠（配置→队列）、页头/批量行自动换行、无横向溢出。

### 2.3 `design/05-品牌标识.html`（新壳语言）
- **页头**：旧 `.topbar` 改为 56px 深色玻璃 `.doc-head`（轨语言）：左 W 标（反白）+「品牌标识」+「设计样张 · 非产品界面 · 对齐 DESIGN.md v3.0 / tokens v7」+ 右侧主题切换（`theme.js` 注入 `.topbar-actions`）；玻璃降级（`@supports` / `reduced-transparency`）回退 `--ink-card` 实底；深色面焦点环用白环+品牌绿光。
- **新增「产品界面示意」hero**：用真实外壳组件静态缩略展示 `素材库` 页——W 标在 56px 图标轨顶部（34×34 品牌块/透明底白 W）、玻璃筛选栏、选中行火焰、黑色统计卡火焰、4 列卡片占位；标注「产品界面 W 标在图标轨顶部；字标与纵向锁版不进入产品界面」。
- **「使用边界」更新**：产品界面可用元素改为「W 标：仅图标轨顶部品牌块（34×34）与窗口/应用图标（16–26px）」，禁止「字标、中文副标、纵向锁版；把 W 标放进内容页头或顶栏」；品牌展示语境可用 W 标/字标/锁版；设计样张页头仍为文档壳。落地口径句同步为「产品界面 W 标只在图标轨顶部（见 02/03/04）；字标与锁版只在启动页、关于页、品牌页」。
- **② 拆分使用规则**：W 标使用位置更新为「产品界面：图标轨顶部品牌块（唯一出现位置）…」，建议尺寸补 34px；字标「产品界面不使用（含图标轨）」。
- **③ 尺寸**：26px「顶栏 Logo」→ 34px「图标轨品牌块」；字标说明补「产品界面（含图标轨）不使用字标」。
- **⑤ 标识色彩**：保留黑白/灰阶/界面黑面，新增品牌绿 `--brand-500` 色票；注明「品牌绿是 UI 唯一允许的彩色，只用于品牌/选中/光效（品牌展示、选中光效、筛选栏火焰、统计卡状态点），不用于标识本身、不承担状态语义；绿/白 1.27:1 禁止白底绿字」。
- 其余（锁版展示台、拆分规则、使用规则、应用图标/文件夹图标、交付文件表、固定浅色展示台深色可读方案）保留。

## 3. 依赖的 tokens v7 接口（未自写一套）

- 结构：`.app-shell / .main-col / .page / .rail / .rail-brand / .rail-nav / .rail-btn / .rail-sep / .rail-spacer / .rail-foot / .topbar-actions / .side-panel / .side-head / .side-scroll / .side-title / .side-item(.active/.add/.n) / .side-foot / .stats-box(.t/.nums/.cell) / .content-head / .content-sub / .content-body`。
- 火焰：零额外 DOM，`.side-item.active::after`（行下小火焰）与 `.stats-box::after`（卡下/卡后大火焰）由 tokens 提供；02/03/05 均未另写火焰 CSS。
- token：`--brand-*`、`--ink-*`、`--glass-*`、`--rail-w/--panel-w`、`--r-1…6`、`--flame-*`、`--media-bg/--on-black`、`--sh-1` 等；本页局部 CSS 只写布局（网格列数、间距、模板行高）与文档壳样式，颜色/圆角/动效均引用 token。
- 组件复用：`.btn / .btn-primary / .btn-ghost / .btn-danger / .btn-danger-solid / .btn-icon / .btn-sm / .chip / .seg / .badge / .gletter / .cand / .panel / .tabs / .log-pane / .r-card / .seg-strip / .modal / .confirm-* / .toast / .empty / .info-strip / .switch / .check / .stepper / .progress / .dl`。

## 4. 验收自检（Playwright / Chromium，file:// 直开）

| 项目 | 结果 |
|---|---|
| console error / pageerror | 02/03/05 浅/深全部 **0**（含弹窗/页签操作后） |
| 1366×768 横向滚动 | 02/03/05 `scrollWidth - innerWidth = 0`；无元素越界（逐个 querySelectorAll 检查） |
| 02/03 页面纵向滚动 | 0（`.app-shell` 100vh；内容区内部滚动） |
| 1024×768 横向滚动 | 02/03/05 均 0，越界元素 0（03 已加单列堆叠断点） |
| 外壳尺寸 | rail 56 / side-panel 240（05 示意 mock 178）/ content-head 60 |
| 主题 | `localStorage('wamx-theme')` 浅/深均正确；theme.js 注入主题按钮到轨底（02/03）与 doc-head（05） |
| 火焰位置 | 仅筛选栏：`.side-item.active` 行下 + `.stats-box` 卡下；卡/行文字未受遮挡；内容区无火焰 |
| reduced-motion | `::after` animationName = none、opacity .85 静态；无动画残留 |
| reduced-transparency | 火焰 display:none；rail 回退 `--ink-card` 实底（CDP Emulation 验证） |
| `.app-hidden` | 火焰 `animation-play-state: paused` |
| 焦点环 | 深色轨：白 2px + 品牌绿外晕；筛选栏：墨环 + 绿外晕；未被 outline:none 覆盖 |
| 主题按钮/aria | 轨当前页 `aria-current="page"`；弹窗 `role=dialog aria-modal`；Esc/遮罩关闭/焦点锁保留 |

## 5. 截图（`work/ui-shots/v3-samples/`）

**验收主截图（1366 浅/深）**
- `02-fw-light-1366.png` / `02-fw-dark-1366.png`
- `03-task-light-1366.png` / `03-task-dark-1366.png`
- `05-brand-light-1366.png` / `05-brand-dark-1366.png`（视口首屏：新壳页头 + 产品界面示意）

**补充证据**
- 05 全页：`05-brand-light-1366-full.png` / `05-brand-dark-1366-full.png`；示意局部：`05-brand-{light,dark}-1366-hero.png`
- 02 弹窗/状态：`02-picker-{light,dark}-1366.png`、`02-rename-{light,dark}-1366.png`、`02-confirm-{light,dark}-1366.png`、`02-rule-on-{light,dark}-1366.png`
- 03 页签/弹窗：`03-log-{light,dark}-1366.png`、`03-results-{light,dark}-1366.png`、`03-preview-{light,dark}-1366.png`、`03-confirm-{light,dark}-1366.png`、`03-task-{light,dark}-1366-scroll.png`（滚动后可见 ③ 出片比例面板）
- 1024 可用宽：`02-fw-light-1024.png`、`03-task-light-1024.png`、`05-brand-light-1024.png`
- 命名前缀 02-/03-/05- 与 samples-main 的 01-/04- 区分，未覆盖他人文件。

## 6. 未做项 / 需 lead 知悉

1. **03 配置三面板首屏不可全见**：1366×768 下左列三面板总高 ~816px > 内容区 662px，③出片比例需在内容区滚动后可见（与旧版 03 的 sticky 滚动一致；已附 `03-task-*-1366-scroll.png` 证据）。若要求首屏全见，需要压缩面板头/换片卡或调整信息架构，属产品决策。
2. **火焰处数**：02 框架页同时存在「框架选中」与「槽位选中」两级 `.side-item.active`，加上统计卡，同屏为 2 处行火焰 + 1 处卡火焰。这是 tokens 按 `.side-item.active` 自动生效的结果（web 实现同构）；若要求严格「同屏仅 2 处」，需产品决定选中层级表达或 tokens 增加限定。
3. **05 hero 为静态示意**：内嵌产品界面示意用于展示 W 标位置，`aria-hidden`，不接交互；05 品牌展示台仍固定浅色底（沿用既有品牌资产展示规则，深色主题下品牌资产可读）。
4. **未改 token/theme.js/其他样张/web/DESIGN/docs**（按写范围）；02/03 依赖 tokens v7 的 `.rail/.side-panel/...`，若 token 组件后续调整，需复跑本报告 §4 检查。
5. 样张缩略图仍为灰阶 SVG 占位（产品接入后为素材原色，02 已在内容区注明）；05 色板中的 `#000000/#ffffff` 等为**品牌值文本展示**（色板内容，非 UI 样式），沿用原样张口径。
6. 05 页头主题按钮位置在文档页头右侧（05 非产品界面）；02/03 主题按钮在轨底（与规格 §4 一致）。

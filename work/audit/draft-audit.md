# WAMX · 设计样张 01–06 走查 + 真实应用逐页比对（审计 B）

> 审计对象：`design/01–06*.html`（file:// 零外链样张）× 真实应用 `http://127.0.0.1:8765`（`web/`）
> 规则事实源：根目录 `DESIGN.md`（审计时 v2.4，2026-12-05）；值源：`design/design-tokens.css`（v6）
> 审计时间：2026-12-05 22:03–22:3x ｜ 视口：1366×768（另做 1024 抽查）｜ 浏览器：项目 `.venv` Playwright + Chromium（headless）
> 截图证据：`work/audit/shots/drafts/`（样张浅/深 + 交互态）与 `work/audit/shots/app-ref/`（应用现抓浅/深 + 弹窗/日志）
> 方法：逐文件通读源码 → Playwright 浅/深主题截图（`file://` 下 `localStorage('wamx-theme')` 置主题并校验 `data-theme`）→ 与真实应用同视口截图逐区块比对 → 关键尺寸用 `bounding_box` 实测 → 与 DESIGN.md / tokens / 应用 CSS 三方对读。

**严重度定义**：P0 硬约束破坏/阻断；P1 规则级冲突或严重可用性；P2 中等偏差（需排期修）；P3 轻微/文案/一致性。**本次未发现 P0。**

---

## 0. 结论摘要

1. **样张整体质量高，组件与三页布局和真实应用高度同构**：顶栏 56、Logo 26、素材库 5 列卡墙、框架编辑器左 340 + 右候选、任务页左 490 + 右队列、详情弹窗 1120（左 738 / 右 380）、候选竖卡 100×9:16 等实测尺寸与应用逐像素一致；`design-tokens.css` 与 `web/static/style.css` 的浅色 90 个、深色 55 个 `:root` 变量**值完全一致**，`design/theme.js` 与 `web/static/theme.js` **逐字节一致**；六页均零外链、均引 `theme.js`；`06` 音效实测 0.55s 与规范一致。
2. **真正的规则冲突集中在 4 处**：① 01–05 样张顶栏的「WAMX 字标 + 页头副标」与 DESIGN.md v2.2「产品界面不出现字标与中文副标」冲突，且 05 品牌页**自相矛盾**（页头用字标 / 表格写"顶栏不使用" / §③又标"顶栏字标 16px"）；② 05 品牌页在深色主题下**白底展示台 + 主题白字 = 白底白字**（§②表格、§⑥规则、§⑦文件表实际不可读）；③ 01 全局规范页仍有多处"红色/系统色"旧文案与 v2.0+ 全黑白灰规则冲突；④ 02 框架编辑器还在用原生 `confirm()/prompt()`、03 取消任务无确认，直接违反 v2.4「不可逆操作一律应用内确认」。
3. **规范本身也有 3 处与样张/应用/tokens 三方都不一致，属于规范写错**：卡片墙 `minmax(220px,1fr)`（实测 tokens/样张/应用全是 200，1366 下 200=5 列、220 会变 4 列）；框架编辑器「左槽位/中预览/右候选竖卡」三栏（样张与应用都是左右两栏）；搜索框 220（tokens 是 280，但 `.search-wrap` 设宽而 input 不撑满，应用实际可见框 198 + 约 82px 死区）。
4. **应用侧的主要欠账**：任务行缺「状态文字徽标」；所有弹窗不支持 Esc/焦点锁；全站无 `prefers-reduced-motion`；日志未用分级样式；任务页配置列不 sticky、1366×768 需整页滚到 1122px；素材库 `.layout` 高度公式仍按旧页头 110px 计算，实际页头 162px → 页面外滚 52px + 网格内滚 705px 的**双滚动**；搜索框 280 容器 + 198 输入的死区；侧栏 244 而无 token。
5. **文档同步滞后**：`design/README.md` 仍是"第二轮 2026-12-04"，称 05 为"占位页"、顶栏"W 标 + 字标 + 中文副标"、Logo"等待新方案"；`docs/交接-新会话-2026-12-05.md` 多处仍写 DESIGN.md v2.3；样张页头标"v6"、DESIGN 标 v2.4，两套版本号无映射说明。

**责任归属一句话**：**样张错在「把品牌展示壳当产品界面」与 01/05 的旧文案/深色作用域；应用错在「状态双编码、弹窗可关闭性、reduced-motion、滚动布局」四类落地细节；规范错在 3 处数值/结构描述（220、三栏、220 搜索）与 1 条不可执行的动效禁令（只动 opacity/transform）**。

---

## 1. 证据截图索引

| 用途 | 样张证据（drafts/） | 应用证据（app-ref/） |
|---|---|---|
| 素材库整页 | `04-library-light.png`、`04-library-dark.png`、`04-library-light-loading.png`、`04-library-detail-light.png`、`04-library-confirm-light.png` | `app-lib-light.png`、`app-lib-dark.png`、`app-lib-detail-light.png`、`app-lib-detail-dark.png`、`app-confirm-light.png` |
| 框架编辑器 | `02-fw-editor-light.png`、`02-fw-editor-dark.png`、`02-fw-picker-light.png` | `app-fw-light.png`、`app-fw-dark.png` |
| 任务面板 | `03-task-panel-light.png`、`03-task-panel-dark.png`、`03-task-preview-highlight-light.png`、`03-task-preview-light.png` | `app-task-light.png`、`app-task-dark.png`、`app-task-log-light.png` |
| 全局规范 | `01-global-light.png`、`01-global-dark.png` | — |
| 品牌标识 | `05-brand-light.png`、`05-brand-dark.png`、`05-dark-sect2-table.png`、`05-dark-sect3-sizes.png`、`05-dark-sect5-color.png`、`05-dark-sect6-rules.png` | — |
| 启动动画 | `06-splash-light-playing.png`、`06-splash-light.png`、`06-splash-dark.png` | —（应用无此页，已确认未接入） |

> 全量截图清单：`ls work/audit/shots/drafts/`（23 张）、`work/audit/shots/app-ref/`（11 张）。

### 1.1 逐页小结

- **01 全局视觉规范**：浅/深两套 swatch、类型、间距、图标、按钮、徽标、卡片、确认弹窗、空/加载/错误、状态表齐全；但仍是"红色时代"的旧文案（P1），v2.3/v2.4 的换组再出、设为组、重新拆条确认未覆盖（P2），对比度数字 18.67 与规范实测 18.15 不符（P2）。
- **02 框架编辑器**：版式/尺寸与应用 1:1 对齐（左 340、右 962、候选 100×202.8/204），a/b/c 字母与设为组三段式完整；但使用原生 `confirm/prompt`（P1），候选为单选而应用已支持多选批量设为组（P2），深色主题表现正常。
- **03 任务面板**：换组再出、失败行、日志、预览自动高亮全部有演示，浅/深均正常；但取消任务无确认（P2）、失败行"名称加粗"未落地（P3）、与应用的换组再出形态/进度表达不一致（P3）。
- **04 素材库**：卡墙、侧栏、详情、确认、空/错误态齐全且深色正常；但**骨架屏失效**（用 `.grid-wall` 包 `.sk-card`，tokens 选择器是 `.loading-grid .sk-*`，实测加载时一片空白，P2）、缺页头（应用有 h1+副标，P2）、`<title>` 仍写 liqun（P2）、卡片行内写死 rgba/hex（P3）。
- **05 品牌标识**：锁版/拆分/尺寸/图标/色彩/规则/交付表内容完整，浅色正常；**深色下白底展示台文字不可见 + 黑标落在深色卡上**（P1），页头字标与自家规则表冲突（P1），交付表里 `wamx-lockup-h.png` 等资产齐全（已核 40 个文件）。
- **06 启动动画**：时间轴 0→120→560/620/820→880ms、字标揭示、进度线、0.55s 本地音效、静音记忆、任意键/点击跳过、后端就绪门控、reduced-motion 静态首帧均已实现，且只动部分属性；**页面残留唯一一处色相 `#b26500` 橙色**（P2）、动效违反"只动 opacity/transform"（规范本身可执行性问题，P2）、模拟主界面顶栏又出现字标（P2）、未接入 `web/`（已确认，P2 文档状态）。

---

## 2. A 表｜样张 vs 真实应用 差异

> "文件:行"中，`design/…` 指样张，`web/…` 指应用。证据截图均相对本报告目录。

| 编号 | 文件:行 | 现象 | 严重度 | 证据截图 | 建议 |
|---|---|---|---|---|---|
| A01 | `design/01:48`、`02:32`、`03:49`、`04:37`、`05:53`、`06:181` vs `web/index.html:14-17`（另 `web/static/style.css:891-892`） | **顶栏品牌组成**：样张顶栏 = W 标 + `wamx-wordmark-h32.png`（16px）+ 中文页头说明；应用 = 仅 W 标 26px。DESIGN v2.2/v2.4 明确"产品界面不出现字标与中文副标"→ 应用正确。06 的"模拟主界面"顶栏也放了字标，会把错误示范带进启动页落地。 | **P1** | `drafts/01-global-light.png`、`05-brand-light.png`、`06-splash-dark.png` vs `app-ref/app-lib-light.png` | 二选一：①（推荐，不动应用）样张换成"设计样张壳"——顶栏只放 W 标，字标移入页头标题区并加「设计样张 · 非产品界面」标识；②产品若改主意，则改应用 + DESIGN。见 B04/B05 |
| A02 | `design/01:55-58`、`02:39-42`、`03:56-58`、`04:34-44`、`05:50-55` vs `web/index.html:23-30` | **顶栏右侧动作**：01=导出/新建、02=复制框架/保存更改、03=打开输出文件夹、04/05=无、06 mock=扫描/导入；应用全局只有一个「打开库文件夹」，页面级动作放在 page-head 的 actions。 | P2 | 上述同组截图 | 样张顶栏动作统一为应用的全局动作「打开库文件夹」；页面级动作（复制框架/保存更改/打开输出文件夹）移到 page-head，或在顶栏动作区加「页面级」注释 |
| A03 | `design/04:110-125`（无 h1）vs `web/index.html:34-40`（page-head h1「素材库」+ 副标） | **素材库页头**：应用有 30px 页头标题 + 说明（与 02/03 样张一致）；04 样张直接从工具行开始，三页样张内部不一致。 | P2 | `drafts/04-library-light.png` vs `app-ref/app-lib-light.png` | 04 补 `.page-head`（h1 素材库 + 副标），与 02/03 及三页共用壳一致 |
| A04 | `web/static/style.css:764`（`height: calc(100vh - var(--topbar-h) - 110px)`）vs `design/04:10-13` | **素材库滚动模型/双滚动**：应用 page-head 实测高 162px（不是公式里的 110），1366×768 下 `document.scrollHeight=820`（外滚 52px）且 `.grid-wrap` 内滚 705/602 → 双层滚动条；样张是单层整页滚动。 | P2（应用错） | `app-ref/app-lib-light.png`（底部被切） | 应用改 flex 布局：`body` 100vh + page-head 固定 + content `flex:1; overflow:auto`，删掉写死的 110px；或公式取实际页头高 |
| A05 | `design/04:11` vs `web/static/style.css:765` | **侧栏宽度**：样张 240px，应用 244px（实测），无 token 定义。 | P3 | 同 A03 | 二选一并写入 tokens（如 `--sidebar-w: 240px`），样张/应用共用 |
| A06 | `design/04:113-124` vs `web/index.html:37-112` | **素材库工具行控件**：应用多两处——「成片/片段」导入类型 `.seg`、顶栏「打开库文件夹」；样张无导入类型选择。顺序基本一致（搜索→类型→状态→竖线→扫描→导入→右侧重扫/标签）。 | P2 | `drafts/04-library-light.png` vs `app-ref/app-lib-light.png` | 样张补导入类型分段控件；DESIGN Toolbar 描述补该控件（v2.2 后新增） |
| A07 | `design/design-tokens.css:731-732` vs `design/04:114`、`web/index.html:41-42` | **搜索框宽度三方不一致**：DESIGN 写 220；tokens `.toolbar .search-wrap{width:280}`；样张未设宽（实测 197）；应用 wrap 280 但内部 input 只有 198 → 输入框右侧约 82px 死区（应用截图可见搜索框与"全部类型"之间有异常空档）。 | P2 | `drafts/04-library-light.png` vs `app-ref/app-lib-light.png`（对比 x 坐标） | tokens 改为 `.search-wrap{width:220px}` + `.search-wrap .input{width:100%}`（或直接给 input 220），样张同步；应用修死区 |
| A08 | `design/04:15`、`01:32`、`design-tokens.css:657/752`、`web/static/style.css:767` vs `DESIGN.md:175` | **卡片墙最小卡宽**：DESIGN 写 `minmax(220px,1fr)`；tokens（`.grid`/`.loading-grid`/`.grid-16` 全是 200）、样张（200）、应用（200）一致。1366 实测两侧均 **5 列**（样张卡 204.4 / 应用 202）；若按规范 220 会掉到 4 列。 | P2（规范错，见 B01） | `drafts/04-library-light.png` vs `app-ref/app-lib-light.png` | 改 DESIGN 175 行为 200px；注意 `loading-grid` 也是 200 → 统一 |
| A09 | `design/04:330` vs `web/index.html:151-154` | **卡片右下信息**：样张放类型胶囊「拆条/原片」（且行内写死 `rgba(0,0,0,.18)`、`#6e6e73`、10px）；应用放真实标签胶囊 `.tags-mini`。 | P3 | 同 A08 | 样张改为"标签胶囊"展示（与内容优先原则一致），或把"拆条/原片"降级为规范明确的信息位 |
| A10 | `design/04:249-254`、`01:295-303` 等 vs `app-ref/app-lib-*.png` | **缩略图内容**：样张灰阶 data-URI 占位（故意），应用保留素材原色（红/蓝/绿示例画面）。交接 §6.2 已决策保守应用原色；但 01/04 未标注"占位图灰阶≠规则要求灰阶内容"。 | P3 | `drafts/04-library-light.png` vs `app-ref/app-lib-light.png` | 在 01/04 缩略图旁加一句「演示占位图为灰阶，产品中缩略图保留素材原色（内容优先）」 |
| A11 | `design/04:136-140` vs `web/index.html:161` | **分页**：样张常驻「1/9（484 个）」；应用仅 `total>pageSize`（60/页）时出现。功能一致，但样张加载骨架失效时 pager 会顶到内容顶部（见 A31）。 | P3 | `drafts/04-library-light-loading.png` | 样张 pager 保持常驻可，但修骨架屏后即正常；或标注"分页仅在超过一页时显示" |
| A12 | `design/04:146-192`（有 modal-head：素材详情 + 状态徽标 + 关闭 X）vs `web/index.html:455-513`（无 modal-head，名称是右栏 h2，关闭在底部） | **详情弹窗结构**：两侧都 1120 宽、左 738 / 右 380（比例一致✓），但头部差异明显：样张有标题栏 + 状态徽标 + X，应用没有标题栏、关闭按钮只能从底部。 | P2 | `drafts/04-library-detail-light.png` vs `app-ref/app-lib-detail-light.png` | 统一：应用补 modal-head（h2 = 素材名 + 状态徽标 + X）；样张可保留；同时把"详情弹窗必须有头部/关闭 X"写入 DESIGN Components |
| A13 | `design/04`（详情/确认弹窗无 Esc、无遮罩点击关闭）vs `web/index.html:455-513`（应用支持点遮罩关闭、Esc 无效） | **弹窗可关闭性**：应用支持点遮罩关闭、**Esc 无效**（实测按 Esc 后 modal 仍在）；样张点遮罩与 Esc 都无效（04 详情 + 确认实测 Esc 后仍有 2 个 modal）。DESIGN:266 要求"Esc/点遮罩关闭 + 焦点锁"。 | P2（双方都错） | `app-ref/app-lib-detail-esc-test.png`；样张证据为实测记录 | 应用加 Esc 监听 + 焦点锁；样张统一补 keydown(Esc) + `@click.self`（原型也应可操作） |
| A14 | `design/04:184-188`、`01:386-396` vs `web/index.html:495-509` | **详情弹窗主操作**：样张「拆条入库」primary + 「移出资源库」danger + 「关闭」；应用拆条仅视频类型出现（clips 不出现，语义更准）、"移出资源库"带垃圾桶图标。按钮语义一致。 | P3 | 同 A12 | 样张按素材类型区分拆条按钮的出现条件；图标可补 |
| A15 | 样张全文 grep「重新拆条」= **0 处** vs `web/index.html:496-501` + `web/static/app.js:250-258`（重新拆条 + 应用内危险确认） | **v2.4「重新拆条」确认**：应用已实现（split_status=done → 按钮变"重新拆条"→ askConfirm danger 说明会删片段含标签）；样张 01 组件总览与 04 素材库都无该状态/确认示例。 | P2（样张缺，见 B10） | 无（代码审查） | 01 增补「重新拆条确认」示例 + 04 详情增加"已拆条"状态演示 |
| A16 | `design/02:190-228` vs `web/index.html:239-265` | **候选多选/设为组**：应用支持多选（`fwCandSel` 数组、"已选 N 个"、批量设为组/移除）；样张单选（`selectedCand` 单个），与 v2.3「设为组」批量语义不符。 | P2（样张错） | `drafts/02-fw-editor-light.png` vs `app-ref/app-fw-light.png` | 样张改多选（复选/多高亮）+ 批量操作条，与 v2.3 对齐 |
| A17 | `design/02:239/248` vs `web/static/app.js:326-333`（`askConfirm`）+ `web/static/app.js:293/352/385`（原生 `prompt()`） | **原生对话框**：样张删除槽位用原生 `confirm()`、重命名用原生 `prompt()`；应用危险操作已全部走应用内确认弹窗，但**新增文件夹/新建框架/槽位重命名仍用原生 prompt()**（与样张同病）。 | **P1**（双方都有） | 代码审查（原生对话框无法截图） | 样张改 `.confirm-*` 组件 + 应用内重命名输入；应用把 3 处 `prompt()` 换成应用内输入弹窗（`design-system` 常见坑同款） |
| A18 | `design/02:59`、`04:63-73/422`、`03:303/332` vs `web/static/app.js:241/252/299/314/361/397/430/642/654`（10 处 askConfirm） | **不可逆操作确认**：应用已覆盖删除文件夹/标签/框架/槽位、移出资源库、重新拆条、取消任务等；样张多处只用 toast 或直接执行（删除框架、删除文件夹、删标签、取消任务）。 | P2（样张错） | 截图不可见（代码审查） | 样张演示动作按 v2.4 走应用内确认，否则落地照抄会回退 |
| A19 | `design/03:302,315-318` vs `web/index.html:419-425` | **换组再出形态**：样张 = "换组再出"按钮 → 展开说明条 + a/b/c 段选（语义清楚、可读性好）；应用 = 任务行内嵌 a/b/c 小胶囊（`title` 提示"以同配置换组再出一批"），a 实心 / b 描边 / c 虚线三重编码已实现✓，但"换组再出"字面不可见、说明不可见。 | P3 | `drafts/03-task-panel-light.png` vs `app-ref/app-task-light.png` | 应用加文字标签（空间够时"换组再出"+a/b/c）或首次使用引导；样张可保留 |
| A20 | `design/03:310-313` vs `web/index.html:401-411` | **任务行状态徽标**：样张有文字徽标（已完成/排队中/失败）；应用任务行只有状态图标 + "N 条成品/已取消" meta，无文字状态徽标。DESIGN:181 明写"任务行（状态徽标 + 名称 + 进度 + 操作）"，且状态需双编码。图标形状虽能区分（✓/↻/⚠），但无文字。 | P2（应用缺） | `drafts/03-task-panel-light.png` vs `app-ref/app-task-light.png` | 应用任务行补文字徽标（已完成/排队中/失败/已取消），沿用 tokens `.badge` 中性编码 |
| A21 | `design/03:305-309` vs `web/index.html:412-417` | **任务进度表达**：样张 x/y 条 + 用时（10/10 · 03:42）；应用百分比（100%）。 | P3 | 同上 | 统一：建议 x/y + %（或 DESIGN 明确一种） |
| A22 | `design/03:301-304` vs `web/index.html:426-428` | **任务行操作**：样张「查看结果」+ 每行日志图标；应用「文件夹」，日志靠点行 + 日志 tab。 | P3 | 同上 | 应用补"查看结果"直达结果 tab；样张可保留 |
| A23 | `design/03:101-113` vs `web/index.html:332-357` | **换片方式图示**：样张固定组/轮换各 5 格、随机 5 个问号；应用 3 格。 | P3 | 同上 | 统一格数（建议 5 格更直观，或都取 3 格） |
| A24 | `design/03:131-137` vs `web/index.html:374-379` | **1:1 比例语义**：样张把无可用片段的 1:1 置灰（`.off-muted`）并说明"勾选后该组不产出"；应用允许勾选任何比例、由后端跳过无片段槽位并记日志。 | P3 | 同上 | 统一为应用策略（允许勾选 + 日志说明），样张去掉 off-muted 或注明"演示态" |
| A25 | `design/03:10`（config-col sticky + 内部滚动）vs `web/static/style.css:800`（无 sticky） | **任务页配置列**：样张左列 sticky + max-height 内部滚动；应用不 sticky，1366×768 下 `document.scrollHeight=1122`，要整页滚才能看到③比例与队列底部。 | P2（应用错） | `drafts/03-task-panel-light.png` vs `app-ref/app-task-light.png`（底部被切） | 应用 `.config-col` 加 `position:sticky; top:calc(var(--topbar-h)+16px); max-height:calc(100vh-...); overflow:auto` |
| A26 | `design/03:343-350` / `design-tokens.css:534-542` vs `web/index.html:434` | **日志分级**：样张日志用 `.t/.ok/.err/.warn` 分级（时间灰、错误加粗高亮）；应用 `{{taskSel.log}}` 纯文本渲染，tokens 里的分级 class 未使用。 | P3（应用错） | `app-ref/app-task-log-light.png` vs `drafts/03-task-panel-light.png` | 应用后端日志返回分级字段或前端按前缀渲染，用上 `.log-pane .t/.ok/.err/.warn` |
| A27 | `design/03:169-202`（940 宽 + 元信息 dl + 状态徽标 + seg-item 缩略图）vs `web/index.html:635-662`（large 1120 + 无 dl/徽标 + seg-item 无缩略图） | **成片预览弹窗**：应用缺元信息块（时长/分辨率/大小/换片/位置）、缺状态徽标、seg-item 无缩略图；宽度也不一致（940 vs 1120）。 | P2 | `drafts/03-task-preview-highlight-light.png` vs 代码审查 | 统一为样张结构（补 dl + 徽标 + 缩略图），宽度二选一（建议 1120，与详情弹窗一致） |
| A28 | `design/03:303` vs `web/index.html:426` | **取消任务按钮/确认**：样张 = 虚线 danger 按钮 + 无确认；应用 = ghost 按钮 + 应用内 warn 确认。 | P2 | 代码审查 | 合并：应用内确认（应用已对）+ 按钮改虚线墨描边（DESIGN 破坏操作规范），样张补确认 |
| A29 | `docs/交接:141` 决策 vs `design/02:85-87` | **自动拉取"规则"按钮**：应用仅 `auto_rule` 开启时显示；样张常显。 | P3 | `drafts/02-fw-editor-light.png` vs `app-ref/app-fw-light.png` | 样张按应用条件显隐，减少视觉噪音 |
| A30 | 全库字体栈：`design-tokens.css:82`（系统栈）vs `web/static/style.css:828-836`（Inter @font-face + 覆盖 `--font-ui`） | **字体**：应用已接入本地 Inter（拉丁/数字），样张仍是系统栈 → 同一界面数字/英文形态和宽度不同（如 `1080×1920`、`00:37`）。DESIGN:169 已登记为已知偏差（"P1 把 Inter 同步进 tokens"）。 | P2 | 对比 `02-fw-editor-light.png` 与 `app-fw-light.png` 的时长/尺寸数字 | 把 Inter woff2 复制到 `design/` 侧（或 tokens 内 `@font-face` 指向相对路径），样张与 tokens 同步；否则在样张 README 注明"预览用系统字体" |
| A31 | `design/04:298-301`（`.grid-wall` 内放 `.sk-card`）vs `design-tokens.css:657-661`、`web/index.html:128-129`（应用用 `.loading-grid`） | **加载骨架屏失效**：样张加载态容器用了 `.grid-wall`，而 tokens 的骨架样式选择器是 `.loading-grid .sk-card/.sk-thumb/.sk-line`；实测加载 520ms 内网格区**完全空白**（无缩略图占位、无文本骨架），pager 顶到顶部。应用同类状态正常（`.loading-grid` + 12 张骨架卡）。 | P2（样张错） | `drafts/04-library-light-loading.png` vs `app-ref/app-lib-light.png` | 样张加载态改用 `.loading-grid` 类（或给 `.grid-wall .sk-*` 补选择器）；建议把骨架屏结构写进 DESIGN Components 以防再错 |

---

## 3. B 表｜样张 / 实现 vs 规范（DESIGN.md v2.4 + tokens）偏差

> 包含三类：B 系列为样张偏差；标注"规范错"的表示规范与 tokens/样张/应用三方不一致、应改规范。

| 编号 | 文件:行 | 现象 | 严重度 | 证据截图 | 建议 |
|---|---|---|---|---|---|
| B01 | `DESIGN.md:175` vs `design-tokens.css:657/752`、`01:32`、`04:15`、`web/static/style.css:767` | **规范错**：卡片墙规范 220px，实际全部 200px（1366 下 5 列 vs 4 列）。 | P2 | `drafts/04-library-light.png`、`app-ref/app-lib-light.png` | 改 DESIGN 为 `minmax(200px,1fr)`（连同 `.loading-grid` 200 一起说明）；在 Governance 记 v2.5 |
| B02 | `DESIGN.md:180` vs `design/02:10`、`web/static/style.css:788` | **规范错**：规范写框架编辑器"左槽位列表 / 中预览 / 右候选竖卡"三栏；样张与应用都只有两栏（左 340 槽位 + 右候选），无中预览。 | P2 | `drafts/02-fw-editor-light.png` vs `app-ref/app-fw-light.png` | 规范改为实际两栏；若产品确实要"中预览"应另立需求，不能写在已定稿规范里 |
| B03 | `DESIGN.md:179`（搜索 220）vs `design-tokens.css:731-732`（280）、样张实测 197、应用 input 198 | **规范/实现三方不一致 + 应用死区**（见 A07）。 | P2 | 同 A07 | 220 落地为 token：`--search-w:220px`；`.search-wrap{width:var(...)}; .search-wrap .input{width:100%}` |
| B04 | `DESIGN.md:177`（产品界面不出字标/副标）vs 样张 01–05 顶栏 + 06:181 | **样张违反规范**：六份样张里有 5 份在"产品顶栏样式"里放字标 + 副标；DESIGN 内部也有历史残留（v1.1/v2.1 变更记录写"顶栏 W 标 + 字标 + 副标"，v2.2 才改口）——正文虽已写清，但样张仍按 v2.1 呈现。 | **P1** | `drafts/01…05-*.png` vs `app-ref/app-*-light.png` | 见 A01 两方案；DESIGN 增加一条"样张/文档页头 ≠ 产品顶栏，产品顶栏只有 W 标"的显式说明，并在 v1.1/v2.1 历史行加注"已被 v2.2 覆盖" |
| B05 | `design/05:53`（页头字标）vs `05:94`（"字标·顶栏不使用"）vs `05:121`（"顶栏字标 16px"） | **05 页内自相矛盾**：同一页一处展示顶栏字标、一处规则说顶栏不用、一处又把字标称为"顶栏字标"。边界表述不清，落地时会被误读。 | **P1** | `drafts/05-brand-light.png`（页头）、`05-dark-sect3-sizes.png` | 05 增加「使用边界」小节：①产品界面（顶栏/主界面）只用 W 标，绝不出现字标与中文副标；②品牌展示（启动页/关于页/品牌页/导出水印）可用字标与纵向锁版；③设计样张页头属品牌展示壳，非产品界面。§③ 的"顶栏字标 16px"改为"启动页/品牌页字标 16–32px" |
| B06 | `design/05:13`（`.stage{background:#ffffff}`）vs `05:84-104,112-124,150-167,178-190`（子元素沿用 `var(--text-1/3)`、黑标 PNG） | **深色主题下品牌页不可读**：展示台固定白底，但文字用深色主题 token（近白），§②表格正文、§⑥规则文字、§⑦文件表实际"白底白字"；§③尺寸卡的深色底 + 黑色 W 标几乎看不见；§⑤说明中的加粗文字也消失。 | **P1** | `05-brand-dark.png`、`05-dark-sect2-table.png`、`05-dark-sect3-sizes.png`、`05-dark-sect6-rules.png` | 给 `.stage` 建立"固定浅色作用域"：在 `.stage` 上重定义 `--text-1/2/3`、`--line-*`、`--bg-*` 为浅色值（或加 `data-theme="light"` 局部作用域），并让 `.size-cell` 用浅色底；黑标不需要 invert（展示台永远是浅色）；或深色主题下整页品牌展示改用反白版资产 |
| B07 | `design/01:221`（"危险操作描边红，破坏性确认才用实心红"）、`01:265`（"iOS 浅色系统色淡底"）、`01:292`（"红斜纹+红虚线框+居中红徽标"）、`01:313`（"危险操作红图标红按钮"） | **01 旧文案与 v2.0+ 全黑白灰规则直接冲突**：页面视觉已黑白灰，但说明文字仍教人用红；交付给技术/新人会误导回彩色。 | **P1**（文案） | `drafts/01-global-light.png`（§06/§08/§09/§10 标题） | 改为"破坏按钮=实心墨底+斜纹"、"失效=灰阶+斜纹+虚线框+反白徽标"、"badge 中性灰编码"等；全页再 grep「红/蓝/绿/橙/紫/系统色」清零 |
| B08 | `design/01:122` vs 实测/DESIGN:99 | 01 写"深色正文 18.67:1"，实测 `#F5F5F7 / #0A0A0E = 18.15:1`（DESIGN 表正确）。 | P2 | `drafts/01-global-light.png` §01 | 改为 18.15:1；建议 01 直接引用 DESIGN 的对比度表而不是复述数字 |
| B09 | `design/02:239`（`confirm()`）、`02:248`（`prompt()`） | 原生对话框，违反 DESIGN:344（不可逆操作应用内确认）与 design-system 明令；且与 01/04 已演示的 `.confirm-*` 组件自相矛盾。 | **P1** | 代码审查 | 换 `.confirm-*` 组件；重命名用行内输入或应用内 prompt 组件 |
| B10 | 全库 grep「重新拆条」=0；01 组件总览无该示例 | v2.4 新增的「重新拆条」确认没有被任何样张覆盖（应用已实现）；同理 01 未覆盖 v2.3 的「换组再出」「设为组」按钮（只有 gletter 字母）与「标签胶囊中性化」明示。 | P2 | 代码/文本审查 | 01 增加三个示例区块（换组再出 a/b/c、设为组批量、重新拆条确认）；04 详情增加"重新拆条"状态 |
| B11 | `design/03:303`+`03:332`（removeTask 无确认） | 取消任务=不可逆操作，样张直接移除；应用已用 askConfirm。 | P2 | 代码审查 | 样张补确认演示 |
| B12 | `design/02:59`、`04:63-73/422` | 删除框架/文件夹/标签演示仅 toast，无确认；v2.4 要求一律应用内确认。 | P2 | 截图不明显（toast） | 同 B11 |
| B13 | `DESIGN.md:181`（失败行"名称加粗"）vs `design-tokens.css:521-523`（`.task-row.fail` 只改颜色，`font-weight:500` 未加粗） | 规范与 tokens 不一致，样张/应用均按 tokens 未加粗。 | P3 | `drafts/03-task-panel-light.png` 失败行 | tokens 补 `.task-row.fail .t-name .n{font-weight:600}` 或规范删"加粗" |
| B14 | `design/design-tokens.css:47-55`（`--green/--amber/--red/--violet`）、`:342-347`（`.badge.blue/.green/.red/.amber/.violet`）、`:469-471`（`.seg button.on.a/b/c`）；样张 `01:107-112/267-273`、`02:83/97`、`03:90/296-299/173`、`04:150/346` | 语义色**类名/变量名**仍保留彩色命名（值已是黑白灰）。当前视觉正确，但违反"不得出现第二套灰阶/色相"的精神，且未来恢复彩色风险高；另外 03 的 SVG 直接 `stroke="var(--green/--amber/--red)"`。 | P3 | `drafts/03-task-panel-light.png` | 新增中性状态 token（`--state-run/--state-done/--state-wait/--state-fail`）并别名旧变量；样张改用新名；DESIGN 状态表补 token 映射 |
| B15 | 样张 01/02/03/04 的 `.modal` 无 keydown、无 `@click.self`、无焦点锁 | **弹窗交互不符合 DESIGN:266**（Esc/点遮罩关闭、焦点锁在弹窗内）。实测：04 详情+确认按 Esc 后仍有 2 个 modal；03 预览按 Esc 后仍在。 | P2 | 实测记录（截图同 A13） | 样张统一加 Esc 关闭 + 遮罩点击关闭（确认类除外保留）+ 焦点锁（原型可用 `:focus` 简化） |
| B16 | `design-tokens.css` 无 `prefers-reduced-motion` 块；`web/static/style.css` 同样无；样张仅 `06:148` 有 | **reduced-motion 全站缺失**：tokens 的 `fadeSlideIn/starPop/popCheck/shimmer/pulse` 与微交互过渡在 RM 下不降级；DESIGN:227/362/370 明确要求。 | P2 | 代码审查 | tokens 末尾加 `@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}}`（06 已示范）；应用同步 |
| B17 | `DESIGN.md:223`（"只动 opacity 与 transform，不动宽高与位置"）vs `06:37/44-73/79/84`（filter、clip-path、width）、`design-tokens.css:151-162/508-509/721`（background-position、width、top/height） | **规范禁令不可执行**：启动动画的故障切片本质需要 clip-path/filter，进度线与指示条用 width/top/height；tokens 自身就违反"只动 opacity/transform"。 | P2（规范错） | `drafts/06-splash-light-playing.png` | 规范改为可执行版本：「不自动轮播/不视差；**禁止会引发整页 reflow 的宽高关键帧**；局部组件的进度、指示条、骨架流动例外；故障切片允许 clip-path/filter」。同步更新 DESIGN 变更记录 |
| B18 | `DESIGN.md:345`（"不要毛玻璃满屏（只允许顶栏、Toast、遮罩）"）vs `design-tokens.css:368-378,420-421`（缩略图时长/类型角标、候选移除按钮 `backdrop-filter`）、`design/04:13`（工具行整行毛玻璃） | 毛玻璃白名单不完整/样张整行越界。 | P3 | `drafts/04-library-light.png`（工具行玻璃带） | 04 工具行去掉毛玻璃（用实底 `--bg-1`）；规范补"媒体上的小角标允许 blur(6px)"，或从 tokens 去掉角标 blur |
| B19 | `design/05:9`（wrap max-width 1120）vs `DESIGN.md:173`（设计稿展示页最大宽 1240） | 05 展示宽度与规范不符（01 符合 1240）。 | P3 | `05-brand-light.png` | 05 改 1240 或规范注明"品牌页 1120 例外" |
| B20 | `design/01:11`、`05:11`（`font-size:22px`）不在字阶；`design-tokens.css:318`（15px 步进器）、`:624`（9px 时长） | 字号越出规范字阶（10/11/12/13/14/16/20/30）；另 DESIGN:110"只有 10 档"实际只列了 8 个尺寸值（30…10），表述自相矛盾。 | P3 | `drafts/01-global-light.png` §02、`02-fw-editor-light.png` | 22→20 或补档；tokens 里 15/9 收进 token 或改用 16/10；DESIGN 字阶数量表述改正 |
| B21 | 每页 `<style>`/内联统计：01 `hex20/px36`（style px63）、02（px32）、03（px45、hex3、rgba3）、04（px40、hex3）、05（px65、hex8、rgba4）、06（px107、hex12、rgba14） | **裸值普遍存在**（非 token 区）。其中色板/媒体演示可豁免，但布局/圆角硬编码不可豁免：如 `01:157-161` 演示圆角写死 6/16/20px、`04:330` 卡片行内 rgba/hex、`05:13/15` 展示台色值、`06` 整页自带调色板。 | P2 | 各页截图 + 上表计数 | 分级处理：①演示色板值标注"token 值展示"豁免；②布局 px 进 tokens（`--page-max/--page-pad/--sect-gap`）；③05 展示台用局部浅色作用域变量；④06 用 token 变量（已有 `--ink` 先例） |
| B22 | `design-tokens.css:446/451/691/698/728/740` 等（`text-3` 用于 slot 编号/候选数/侧栏标题/统计标签/详情 dl 标签） | **text-3 承载信息文字**：实测对比度浅色 2.57、深色 3.65（bg-2 上 3.34），均低于 4.5；DESIGN:98/102/363 自己声明"`text-3` 仅装饰"。样张 01 swatch 值文字、05 尺寸标签同样问题。 | P2 | `drafts/01-global-dark.png`（swatch 值很淡）、`05-dark-sect3-sizes.png` | 将上述信息文字升为 `text-2`（浅 5.07/深 7.2）；或修订对比度表并说明"11px 辅助信息允许 text-3"（不推荐，与无障碍目标冲突） |
| B23 | `design/01:5`、`04:5`（`<title>liqun · …`）；`docs/交接:37/117`（DESIGN v2.3）；`design/README:1`（第二轮 2026-12-04）、`:19/42/86/118`（05 占位、顶栏含字标、Logo 待方案） | **版本/文档不同步**：01/04 标题仍 liqun（v2.2 已把旧方案作废）；README 与交接文档口径落后于 DESIGN v2.4；01 页头"v6"与 DESIGN"v2.4"两套版本号无映射说明。 | P2（文档） | `drafts/01-global-light.png` 顶栏；README/交接原文 | ①01/04 title 改 WAMX；②各页头统一加「对齐 DESIGN.md v2.4 · tokens v6 · 2026-12-05」；③DESIGN Governance 写明两套版本号关系（DESIGN 文档版本 vs 设计系统版本）；④重写 design/README 与交接文档相应段落 |
| B24 | `design/06:146` `#ctrl .tag.warn{color:#b26500}` | 全库唯一色相残留（橙色警告文字），违反"不得引入色相"。 | P2 | `drafts/06-splash-dark.png` 底部原型控制条 | 改为 `var(--text-2)`；如确需警示用"⚠ 文案 + 虚线圈"形状编码 |
| B25 | `DESIGN.md:229`"后端未就绪时停在静态帧" vs `06:87-90/260`（waiting 脉动 + 进度条渐变）；`README:97` 写"最短展示 820ms" vs `06:229` T_END=880；DESIGN"每次启动只播一次"未实现（每次刷新都播） | 06 与规范/交付文档的细节口径不一致。 | P3 | `design/06` 源码 | 统一为"0.88s；未就绪→停在品牌卡 + 脉动提示"；"每次启动只播一次"由接入方实现，样张注明演示行为 |
| B26 | `web/` grep `splash/glitch/audio` = **0 处**；`DESIGN.md:229` 把启动动画写成产品行为 | 06 **未接入应用**（确认：web 无 splash 代码/音频引用），但规范 Motion 段像既成事实。 | P2（文档状态） | 代码审查 | DESIGN 该段加"（样张已交付，客户端待接入）"；交接 §6.3 已有此信息，需与规范同步 |
| B27 | `design/06:86`（`rgba(255,255,255,.34)` 11px 状态）、`:93`（`.3` 跳过提示） | 启动页状态/跳过提示对比度约 2.8–3.4:1，低于 11px 正文 4.5 门槛（深色底 #0b0b0f 上）。 | P3 | `drafts/06-splash-light-playing.png` | 提到 `rgba(255,255,255,.62)` 左右（≈6:1） |
| B28 | `design/02:218`（✕）、`01/04`（⚠）、`05:169-170`（✔/✘）、`03`（✓/✗）；应用 `web/index.html:247`（✕）同样 | **文本符号当图标**：DESIGN Iconography 要求图标必须内联 SVG；这些位置是图标语义（移除/失效/正误）却用文字符号。**注：全库无彩色 emoji**（扫描确认，只有 ★⚠✕✓✗✔✘ 等单色符号，★/⚠ 在规范中已被当作文字使用）。 | P3 | `drafts/02-fw-editor-light.png` 候选卡右上角；`05-brand-light.png` 正误标注 | 统一口径：把"★/⚠ 允许作为文字级符号"写进规范；候选 ✕、正误 ✔✘ 换成内联 SVG（02/05/应用同步） |
| B29 | 样张 01/02/03/04/05 无 `aria-*`、无 `role="dialog"`/`aria-modal`；应用 `web/index.html` `aria-` 计数 = 0（仅 theme.js 给切换按钮设 aria-label） | 无障碍落地缺口：DESIGN:361 要求图标按钮 `aria-label`、错误横幅 `role="alert"`、`aria-busy`、焦点锁。样张 06 仅有 `aria-hidden`×3。 | P2 | 代码审查 | 应用优先补：图标按钮 aria-label、toast `role=status`、错误 banner `role=alert`、加载区 `aria-busy`、dialog `role=aria-modal` + 焦点锁；样张同步示范 |
| B30 | 样张 02/03/04/05 无 `page-fade`；应用三页有 `page-fade`（`web/index.html:32/171/279`） | 动效⑦"页面切换淡入"仅应用实现，样张只在 04 `demoNav` 演示 | P3 | — | 样张每页加 `.page-fade` 或注明"演示页不播页面级动效" |
| B31 | `DESIGN.md:264`（失效四重信号）vs `design/01:292`（写"失效三重信号"，实际列了 5 项） | 规范与样张的计数口径不一致（以规范"四重"为准）。 | P3 | `drafts/01-global-light.png` §09 | 01 改为"四重信号"并逐项对齐 |
| B32 | `DESIGN.md:381-383` 变更记录 v2.2/v2.3/v2.4 | 规范自身只是记录，而样张未随版本走（B07/B10）；建议 Governance 增加"改动后必须回写样张页头版本"的流程。 | P3 | — | 见"必须同步清单"第 7 项 |

---

## 4. 一致 / 通过项（本次核对无需同步）

1. **离线硬约束**：六份样张 0 个 `http(s)://` 资源引用（仅 SVG `xmlns` 命名空间，不产生请求）、0 CDN/在线字体/图标库/远程图片；CSS `url()` 仅 data-URI 与 SVG 内部 `url(#g)`；`theme.js` 六页全引（均第 7 行）；`logo/` 40 个资产、`audio/splash-glitch.wav` 全存在且被引文件 0 缺失。
2. **主题机制**：`design/theme.js` 与 `web/static/theme.js` 完全一致；`design-tokens.css` 与 `web/static/style.css` 的 `:root`（浅 90 / 深 55 个变量）**值逐一相同**；浅/深截图 `data-theme` 校验全部命中（12/12）。
3. **三页骨架**：顶栏高 56 / Logo 26 / 内容页边 24 一致；素材库侧栏+卡墙、框架编辑器 340+962、任务页 490+右队列、详情弹窗 1120（738/380）均一致；候选竖卡 100px、9:16。
4. **状态与组件**：a/b/c 三重编码（gletter、seg、swap-box）在样张与应用均落地；失败行灰底+左缘虚线墨条；日志深色终端；确认弹窗危险按钮实心+斜纹；一屏一个实心主按钮基本成立。
5. **换组再出 / 预览自动高亮 / 换片方式三卡**：样张与应用功能均存在（形态差异见 A19/A27）。
6. **启动动画**：时间轴 0–120–560/620/820–880ms、0.55s 本地音效（实测 wav = 0.550s）、静音记忆、任意键/点击跳过、后端就绪门控、reduced-motion 静态首帧——与 DESIGN Motion / README 3.4 基本一致（细节口径差异见 B25）。
7. **深色主题对比（02/03/04/01）**：玻璃顶栏、面板、卡片、徽标、进度条在深色下文本对比均达标（正文 18.15/次级 7.20）；仅 05 展示台与 text-3 信息文字不达标（B06/B22）。
8. **黑白灰**：除 06 原型控制条 `#b26500` 一处外，全库无彩色相；无彩色阴影；无 emoji。

---

## 5. 必须同步的差异（按优先级，含责任方）

### P1（本周必须定夺/修）

1. **【产品/规范】顶栏品牌终局表述**：DESIGN v2.2 已定"产品顶栏仅 W 标"，但 01–05 样张顶栏、05 §③、06 模拟主界面仍出现字标+副标。二选一并写清边界：
   - 推荐方案：**产品界面只用 W 标；字标仅用于启动页/关于页/品牌展示**。样张把顶栏字标移除，改由页头标题区展示品牌，并在页头加「设计样张 · 非产品界面」；05 增「使用边界」小节、§③ 改称"启动页/品牌页字标"，06 mock 顶栏去字标。（A01/B04/B05）
   - 备选：产品推翻 v2.2，则改应用 + DESIGN 并在 Governance 记录。
2. **【样张 05】深色主题品牌展示台**：`.stage` 建立固定浅色作用域（或深色下换反白资产），修 §②/§⑤/§⑥/§⑦ 白底白字与 §③ 黑标不可见。（B06）
3. **【样张 01】旧文案去红**：§06/§08/§09/§10 标题与说明中的"红/系统色"表述全部改为黑白灰语义；grep 红/蓝/绿/橙/紫 清零；对比度 18.67→18.15。（B07/B08）
4. **【样张 02】原生 `confirm()/prompt()` 换应用内弹窗**；同步把删除框架、04 删文件夹/标签、03 取消任务补成应用内确认演示。**【应用】把 3 处原生 `prompt()`（app.js:293/352/385）换成应用内输入弹窗**。（A17/B09/B11/B12）
5. **【样张】v2.3/v2.4 覆盖补齐**：01 增「换组再出（a/b/c 实心/淡底描边/虚线）」「设为组（批量）」「重新拆条确认」示例；04 详情增"已拆条→重新拆条"状态；标签胶囊中性化在 01 明示。（B10）

### P2（下一轮）

6. **【规范】修正三处写错**：卡片墙 220→200（B01）、框架编辑器三栏→两栏（B02）、搜索 220 落地为 token 并修 `.search-wrap` 宽/input 撑满（B03/A07）。
7. **【规范】动效条款可执行化**：把"只动 opacity/transform"改为"禁止整页 reflow 的宽高关键帧；进度/指示条/故障切片例外"（B17）；reduced-motion 补进 tokens（B16）。
8. **【样张 04】修骨架屏**：加载容器改用 tokens 的 `.loading-grid`（或补选择器），否则加载态一片空白（A31；证据 `04-library-light-loading.png`）；同时补页头（A03）、补导入类型 seg（A06）、去掉工具行毛玻璃（B18）。
9. **【样张 02】候选改多选**（A16）；**【样张】弹窗 Esc/遮罩关闭 + 焦点锁**（B15）。
10. **【应用】**：任务行补状态文字徽标（A20）；详情/预览弹窗补头部+关闭 X、Esc+焦点锁（A12/A13/B29）；`.config-col` sticky（A25）；`.layout` 高度公式改 flex 布局消双滚动（A04）；任务预览补元信息 dl/徽标/缩略图（A27）；日志分级渲染（A26）；`prefers-reduced-motion`（B16）；图标按钮 aria-label/toast role/加载 aria-busy（B29）。
11. **【文档/版本】统一**：01/04 `<title>` 去 liqun（B23）；样张页头统一加「对齐 DESIGN.md v2.4 · tokens v6」；design/README 重写（05 不再是占位、顶栏只 W 标、Inter 偏差、资产已交付）；交接文档 v2.3→v2.4；DESIGN 注明"启动动画未接入"（B23/B26）。
12. **【字体】** Inter 同步进 tokens/design 侧（A30，DESIGN:169 已知偏差 P1 待办）。
13. **【信息色阶】** `text-3` 用于信息文字处统一升 `text-2`（B22）。

### P3（清理项）

14. 侧栏 240/244 统一并 token 化（A05）；任务进度 x/y+%（A21）；换组再出/换片图示/比例语义/日志图标等形态统一（A19/A22/A23/A24）；失败行名称加粗（B13）；中性状态 token 命名（B14）；毛玻璃白名单（B18）；05 页面宽 1120/1240（B19）；字号越档 22/15/9px（B20）；裸值收敛（B21）；06 `#b26500`（B24）与启动页灰字对比（B27）；文本符号图标（B28）；"失效四重信号"计数（B31）；页面切换淡入（B30）；`design/05` 页内"顶栏字标 16px"（B05）；`src=""` 空占位（04:155，P3）。

---

## 6. 复现方式（供复核）

```bash
cd /Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪
# 样张浅/深：file:// + localStorage 主题 + 校验 data-theme（截图脚本见本报告方法）
.venv/bin/python /tmp/audit_shots.py        # 生成 work/audit/shots/drafts/*（本次已生成）
.venv/bin/python /tmp/app_shots.py          # 应用 3 页 + 详情弹窗浅/深
.venv/bin/python /tmp/evidence.py           # 骨架屏/确认/预览/日志/Esc 实测
.venv/bin/python /tmp/measure.py            # 关键尺寸实测
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/   # 200
```

> 手动复核要点：样张主题 = `goto file://… → localStorage.setItem('wamx-theme','dark') → reload`（或点右上角切换按钮），截图前断言 `document.documentElement.dataset.theme`。应用主题 = `localStorage` 同上 + `.theme-toggle` 兜底。

---

## 7. 审计局限

- 应用侧「失效素材」「失败任务」「重新拆条」「后端慢启动」等状态受当前演示数据限制，部分只能代码审查（已注明）；未做屏幕阅读器与完整键盘流程测试，aria/焦点结论基于 DOM 审查与 Esc 实测。
- 对比度按 token 值计算（WCAG 公式），未逐像素在截图取样；半透明叠加（玻璃/遮罩）按合成后近似值判断。
- `design/README.md` 与 `docs/` 为历史交接文档，本报告只把"与当前规范冲突"的条目列入 B23，不改写其内容。

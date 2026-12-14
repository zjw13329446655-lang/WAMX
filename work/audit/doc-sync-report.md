# 文档同步报告 · 任务 C（task-5）

> 日期：2026-12-05 ｜ 负责人：fixer-docs ｜ 状态：6 份文档已同步到 v2.5 定版
> 范围：`DESIGN.md`、`docs/交接-新会话-2026-12-05.md`、`README.md`、`design/README.md`、`docs/设计交接-给UI设计师.md`、`docs/给UI设计师-第二轮.md`（+ 本报告）
> 未改：`design/*.html`（样张修复员负责）、`web/`（应用修复员负责）、`design/design-tokens.css`、`design/theme.js`、`tools/`、`work/audit/` 下他人报告。

## 1. 范围与约束

- 本轮文档按「代码修复的最终状态」写（已落地/已定），但**启动动画客户端未接入、M3 未做、1:1 比例语义未定**三处如实写「未接入/未做/未定」。
- 版本口径统一：**DESIGN.md 文档 v2.5（2026-12-05 定版）↔ 设计系统 v6**；6 份文档均写同一组版本。
- 只引用相对路径（`work/audit/…`、`design/…`），不写绝对路径。

## 2. 逐文件变更摘要

### 2.1 `DESIGN.md`
- 头部 YAML `description` 注明「规范文档 v2.5（2026-12-05），对应设计系统 v6」；引言块新增当前版本行、token 单源说明（唯一手写源 + 生成副本 + sync 脚本）。
- **Overview**：品牌段新增「品牌使用边界」——产品界面顶栏仅 W 标；字标只用于启动页/关于页/品牌规范页/导出水印；样张/文档页头是文档壳（≠ 产品顶栏）。
- **Colors**：新增「内容色例外（缩略图原色）」——缩略图/预览保留素材原色，UI 黑白灰，灰阶只用于失效四重信号；样张灰阶仅为演示占位。
- **Typography**：「字阶只有 10 档」→「**8 档数值 + 1 个数字档**」；删除「tokens 纯系统栈、P1 同步 Inter」已知偏差，改为「字体同步 v2.5 已落地」说明。
- **Layout**：卡片墙 `minmax(220px,1fr)` → `minmax(200px,1fr)`（注明骨架屏同为 200、1366 下 5 列）；三页共用壳补「样张/文档页头 ≠ 产品顶栏」；素材库搜索宽 220 改为引用 token `--search-w`（默认 220）；框架编辑器三栏 → **两栏**（左 340 槽位列表 + 右候选，无中预览）；出片任务行补「文字状态徽标（排队中/出片中/已出片/失败/已取消）+ 进度 + 操作」，失败行补文字「失败」与原因。
- **Motion**：「只动 opacity/transform」改为可执行条款（禁止整页 reflow 的宽高/位置关键帧；进度条/指示条/骨架微光/启动故障切片 clip-path/filter 为局部例外）；「7 处」改为「**微交互 7 处 + 动画关键帧共 9 个**」，loading/脉冲/骨架/进度流动列为明确例外；reduced-motion 补「无限循环静止、素材预览不自动播放」；启动动画标注「**样张已交付，客户端尚未接入**」并补接入前提（WebView2 autoplay）。
- **Voice**：术语补「路径」（不用位置）、「成品」列入禁用混用；按钮文案补动词示例（管理标签/编辑规则/打开文件夹/添加标签/开始出片→出片中→已出片）；补全角标点规则、不堆「请」。
- **Components**：卡片补「缩略图保留素材原色 + 失效四重信号①②③④」；弹窗重写——详情/预览必须有标题栏+关闭 X，dialog/aria-modal/aria-labelledby + Esc + 焦点锁 + 关闭还原焦点 + body 锁滚，不可逆确认类不响应 Esc/遮罩，Toast role=status/aria-live；新增「加载与状态」段——骨架屏/旋转环、aria-busy、错误 role=alert + 三件事、三页三态齐备、任务行状态徽标。
- **Do's/Don'ts**：新增「缩略图保留原色/灰阶只用于失效」「不给正常缩略图加灰阶滤镜或彩色蒙层」。
- **Accessibility**：焦点（focus-visible 不得被 outline:none 覆盖）、键盘（弹窗四件套/非按钮可点击元素 role+tabindex）、命中区（小图标按钮同样 ≥34）、语义（toast role=status、加载 aria-busy、错误 role=alert）、动效（reduced-motion 无残留）全部补齐；对比度债标注 v2.0 登记、v2.5 复验。
- **Governance**：重写——唯一手写源/生成副本/`tools/sync_tokens.sh`（cp+cmp）/style.css 只留应用段/theme.js 同步；**禁用 `@import` 与 symlink 并写原因**；新增「版本映射」（文档 vX.Y ↔ 设计系统 v6）；新增 tokens 修改流程（改 tokens → 跑 sync → 改组件 → 回写 DESIGN → 登记变更表）与校验命令；新增「样张同步」条款；DoD 补弹窗 a11y/双主题截图。
- **变更表**：v1.1、v2.1 行加「（顶栏组成已被 v2.2 取代）」；**v2.5 行重写为本轮定版汇总**（品牌终局、缩略图原色、token 单源、Inter 收敛、弹窗/a11y、动效条款、规范纠错、微交互统一、prompt 替换）。

### 2.2 `docs/交接-新会话-2026-12-05.md`
- 头部与 §0 开场语、§1 一句话状态、§4 事实源表、§9 文件索引全部改为 **v2.5 ↔ 设计系统 v6**；§1 明确列出本轮已完成项与 3 个未完成项。
- §3 硬约束第 5 条改为 token 单源表述；§4 新增 `web/static/tokens.css`、`tools/sync_tokens.sh` 两行；补「样张页头 ≠ 产品顶栏」说明；技能旧色规则提醒保留并注明 C-44 待办。
- §5.2 品牌改为「使用边界」三条；§5.3 动效改为 7 微交互 + 9 keyframes 例外，启动动画标注客户端未接入、reduced-motion 已落地。
- **§6 重写**：删除与「已定：仅 W 标」矛盾的原 §6.1「顶栏品牌二选一」；§6.1 列 8 条「已解决/已定」每条带结论 + 证据路径；§6.2 列「仍未做/未定」5 条（启动动画客户端接入、M3 界面、1:1 语义、剩余 P2/P3、技能文件旧表述）；§6.3 新增「本轮审计与修复记录」表，指向 `app-audit.md`、`draft-audit.md`、`code-audit.md`、`app-fix-report.md`、`draft-fix-report.md`、`tokens-fix-report.md`、`doc-sync-report.md` 与 `work/ui-shots/final-*`、`work/audit/shots/{app,app-ref,drafts,fix}/`。
- §7 工作约定第 2 条改为 token 单源流程（跑 sync + cmp 校验）；新增弹窗 a11y 底线、自检含 `cmp` 同步。
- §8 命令补 sync 块（`bash tools/sync_tokens.sh`、`cmp`、`diff theme.js`）。
- §9 文件索引补 `web/static/tokens.css`、`tools/sync_tokens.sh`，两篇历史文档标注「历史，已被 v2.5 取代」；技术侧交接文档标注「其 §5 旧拼接方式已被 token 单源取代，冲突以本文件 + DESIGN 为准」。
- §10 下一步优先级重排：① 启动动画接入客户端 ② M3 差异化界面 ③ 1:1 比例语义定夺 ④ 剩余 P2/P3 ⑤ M4 打包。
- §11 决策日志补 6 条：品牌终局+样张同步、缩略图原色、token 单源、弹窗/a11y 落地、规范纠错、v2.5 定版（含 prompt 已替换）。

### 2.3 `README.md`（根目录，按 code-audit C-41 逐条）
- 标题 `# qcmix · …` → `# WAMX · 本地千川素材自动混剪`，并注明「内部包名与 CLI 命令仍为 `qcmix`」。
- 删 M2.5「liqun 白色主题」旧描述 → 黑白灰双主题 + WAMX 品牌（顶栏仅 W 标）；删「与本节 liqun 不一致，待产品确认」整句；品牌节改为「品牌与设计规范」并补 DESIGN v2.5 / token 单源 / 视觉口径。
- 「✂️ 拆条入库」→「拆条入库」（去 emoji）；「全部视频」→「全部素材」。
- 删除空置的重复 `## 目录结构`，只保留一个；目录树补 `DESIGN.md`、`design/`、`docs/`、`work/`、`web/static/tokens.css`、`tools/sync_tokens.sh`。
- 里程碑与当前进度对齐：M0–M2.5 ✅、M3 引擎 ✅/界面未接入、M4 未做；「模板化批量生成」→「**按框架批量生成**」；±3~5% → **±2~4%**（与 API 参数节一致）；补「尚未完成」清单（启动动画客户端、M3 界面、1:1 语义）。

### 2.4 `design/README.md`（按 code-audit C-42 重写）
- 标题/状态：从「第二轮 · 2026-12-04 · 待产品经理确认」→「当前状态 · 2026-12-05 · **已定稿并落地 v2.5 ↔ v6**」。
- 文件清单：05 不再是「占位」（品牌规范正式页）；tokens 「不再并入 style.css」→ 唯一手写源；新增 token 同步说明与校验命令；06 标注样张已交付、客户端未接入。
- 顶栏描述统一为「产品顶栏仅 W 标」；字标只用于品牌展示；样张页头是文档壳。字体改「本地 Inter + 系统中文回退」；Logo 改为「已交付」；确认弹窗补「3 处 prompt 已替换为应用内输入弹窗」；启动动画章节补「未接入客户端」。
- 新增「本轮修复摘要（样张侧）」「仍待产品/技术确认」（1:1 语义、启动动画接入、M3、随机模式、默认主题、库文件夹 ico、1024 收纳）。

### 2.5 `docs/设计交接-给UI设计师.md`（历史文档）
- 顶部加横幅：「⚠ **历史文档**：写于第一轮交接（2026-12-04），色彩/主题/品牌/确认按钮表述已被 `DESIGN.md`（当前 v2.5）取代，仅供追溯，不作为新会话设计输入。」
- 行内标注 3 处：「朴素深色工具风」、§3.1「主色/强调色/功能色」、§4「深色主题优先」均加「已被取代」说明（黑白灰双主题 / 语义编码 / 跟随系统）。

### 2.6 `docs/给UI设计师-第二轮.md`（历史文档）
- 顶部加同款历史横幅（v2.5）。
- 行内标注 3 处：Logo「占位」→ ✅ 已交付；「危险操作红色确认按钮」→ 墨色实心+斜纹、不用红色；「日志红色错误态」→ 黑白灰语义 + 文字图标、失败行名称加粗。

## 3. 任务背景 11 条要求的落地情况

| # | 要求 | 落地 |
|---|---|---|
| 1 | 品牌终局 + 样张页头显式表述 + v1.1/v2.1 加「已被 v2.2 取代」 | ✅ DESIGN Overview/Layout/变更表；交接 §5.2/§6.1；design README §1 |
| 2 | 缩略图原色条款 | ✅ DESIGN Colors/Components/Do's；交接 §5.1/§6.1；design README §1/§3.3 注 |
| 3 | token 单源（源/副本/脚本/style 段/theme 同步/禁 @import+symlink/流程+cmp） | ✅ DESIGN Governance；交接 §3/§4/§7/§8/§9；README 品牌节；design README §2 |
| 4 | 规范纠错（220→200、三栏→两栏、--search-w、8 档+数字、Motion 可执行、9 keyframes、启动未接入、四重信号、失败行加粗） | ✅ DESIGN Layout/Typography/Motion/Components；交接 §6.1-7；design README §1/§5 |
| 5 | 弹窗/a11y 全条款 | ✅ DESIGN Components/Accessibility/DoD；交接 §6.1-5；design README §1/§3.2 |
| 6 | 术语与文案（路径/素材成片/动词按钮/不堆请/全角冒号） | ✅ DESIGN Voice；README 界面说明；交接/design README 一致 |
| 7 | DESIGN 定版 v2.5 + 版本映射 + 变更表 + 头部注明 | ✅ DESIGN 头部/引言/Governance/变更表；6 份文档统一 v2.5 |
| 8 | 交接文档全文更新（§0/§4/§6/§7/§9/§10/§11 + 新审计记录） | ✅ 见 2.2 |
| 9 | README 根目录按 C-41 逐条修 | ✅ 见 2.3 |
| 10 | design/README 按 C-42 重写 | ✅ 见 2.4 |
| 11 | 两篇历史 docs 加横幅 + 行内标注 | ✅ 见 2.5/2.6 |

## 4. 数值与事实核对（文档 vs tokens/审计结论）

| 项 | 文档写值 | 核对来源 |
|---|---|---|
| 卡片墙最小宽 | `minmax(200px,1fr)`，1366 下 5 列 | draft-audit B01/A08；tokens `.grid`/`.loading-grid` 200 |
| 框架编辑器 | 两栏，左槽位列表宽 340 | draft-audit B02/A05；style.css 340 |
| 搜索框宽 | token `--search-w`，默认 220 | tokens `--search-w:220px`；`.search-wrap{width:var(--search-w)}` + `.input{width:100%}`（已核对 tokens 当前实现） |
| 字阶 | 8 档数值（30/20/16/14/13/12/11/10）+ 数字档 | DESIGN Typography；draft-audit B20 |
| 动效 | 微交互 7 处；keyframes 9 个；无限循环例外 | code-audit C-19/C-20/C-23；draft-audit B16/B17 |
| 失效信号 | 四重：灰阶 + 斜纹遮罩 + 虚线描边 + 反白文字徽标 | DESIGN 原四重表述对齐；draft-audit B31 |
| 命中区 | 桌面 ≥34×34（含小图标按钮） | DESIGN Accessibility；code-audit C-11 |
| 失败行 | 名称加粗（tokens `font-weight:600`） | tokens `.task-row.fail .t-name .n{font-weight:600}`（已核对） |
| 逐项审计编号 | C-39…C-43、B01/B02/B03/B04/B05/B06/B07/B17/B23/B26 等 | code-audit / draft-audit 原文 |

**DESIGN.md 结构校验**：`.venv/bin/python work/validate_design_md.py DESIGN.md` 通过——YAML 无重复顶层键、无 section 顺序错误、token 引用 `unresolved=0`、组件对比度全部 OK（12/12）。

## 5. 自查 grep 结果与保留项说明

对 6 份文档执行 `grep -n 'v2.3\|liqun\|LIQUN\|红色确认\|蓝\|位置\|视频\|成品\|请\|待产品确认'`：

| 命中 | 位置 | 保留原因 |
|---|---|---|
| `v2.3` / `v2.4` | DESIGN 变更表；交接 §4 样张说明；design README 文件清单 | **历史版本记录/样张覆盖范围**，不是当前版本口径 |
| `LIQUN` | DESIGN v1.1 变更行；交接 §5.2/决策日志 | 历史变更记录与「旧品牌已作废」说明（仅追溯） |
| `红色确认` | `docs/给UI设计师-第二轮.md` 原文 | 历史文档正文按任务要求「可保留，但加行内注」，已紧跟「⚠️ 已被取代…不用红色」 |
| `蓝` | DESIGN 色彩总述/禁令/Don't/变更表；交接 §5.1/技能提醒；design README | 均为「蓝色已移除/禁止色相」的规则表述，非使用蓝色 |
| `位置` | DESIGN Motion「宽高/位置关键帧」；DESIGN Voice 禁令；交接 Motion 条款 | 动画属性与术语禁令本身，非界面文案使用「位置」 |
| `视频` | README「视频核心 FFmpeg」技术选型行 | 技术层名称（FFmpeg 视频核心），非界面术语；界面文案已改「素材」 |
| `成品` | DESIGN Voice 禁令行（「不得混用…成品」） | 术语禁令本身 |
| `请` | 交接 §0「请再读…」、README 版权提示、历史文档 | 非界面按钮/错误文案；Voice 规范针对产品文案，文档礼貌用语保留 |
| `待产品确认` | 无 | 已删除 |

字体符号自查：6 份文档无装饰性 emoji；仅保留 `⚠`（警示/失效语义）、`★`（星级，规范允许）、`✅`（清单完成标记）。`📂 🗂` 仅出现在第二轮历史文档对旧问题的引用中（历史正文不改）。

## 6. 依赖与验证状态（重要）

本轮 3 名修复员并行，写本报告时（约 22:20 快照）：
- **样张修复员**已更新 `design/01–03/05/06`（22:17–22:18），`01` 已见「四重信号」、页头统一「设计样张 · 非产品界面 · 对齐 DESIGN.md v2.5 / tokens v6」，`06` 页头标注「未接入客户端」；文档按「样张已同步」描述，最终以 `work/audit/draft-fix-report.md` 与样张实际内容复核。
- **token/应用修复员**进行中：`tools/sync_tokens.sh`（`cp` + `cmp`）与 `web/static/tokens.css` 已生成、`cmp` 通过；tokens 字体栈已含 Inter；`--search-w:220px`、`.task-row.fail .t-name .n{font-weight:600}`、`.search-wrap{width:var(--search-w)}` 已落地；`web/index.html` 已有 8 个 `role="dialog"`/`aria-modal`，`web/static/app.js` 已见 `askName()` 与全局 Esc/焦点锁代码、`prompt()` 已清零。**尚未见落地**：`web/static/style.css` 仍含 tokens 段（待拆分）、`web/index.html` 尚未引入 `/static/tokens.css`——这两步属 token 修复员收尾，集成后需按下方命令复核；`work/audit/app-fix-report.md`、`tokens-fix-report.md` 亦待产出，文档中作为证据路径引用。

本文档按任务要求的「本轮最终状态」写为已落地，**集成后需技术侧按 §8 命令复核**：`bash tools/sync_tokens.sh && cmp design/design-tokens.css web/static/tokens.css`、`diff design/theme.js web/static/theme.js`、`grep -c 'aria-modal' web/index.html`、`grep -n ':root' web/static/style.css`（期望应用段无 tokens）。

**范围外但发现的文档不一致（未改，建议技术侧处理）**：`docs/交接-新会话-2026-12-05-技术侧.md` §5 仍写「style.css = tokens 全文 + 应用段、用 Python 拼接」的旧同步方法（与 token 单源方案冲突），§7 仍写「动效语言升级（等设计师交付）」；该文件不在本任务写入范围，本文件 §9 已注明「冲突处以本文件 + DESIGN.md 为准」。

## 7. 仍待产品/技术确认

1. **1:1 比例语义（未定）**：样张置灰 vs 应用「允许勾选 + 后端跳过并记日志」二选一。
2. **启动动画接入**：Tauri splash 窗口 + `/api/health` 门控 + WebView2 autoplay 放开的排期。
3. **M3 差异化界面**：引擎 `/api/tasks` 已有 `vary`，界面区块需先信息架构。
4. **默认主题策略**：保持跟随系统，还是固定浅/深。
5. **随机模式**：是否需要「相邻两条不重复同一候选」选项。
6. **库文件夹图标**：`library/` 的 `.ico` + desktop.ini 是否随 M4 安装包。
7. **技能文件 `design-system` 铁律第 2 条**仍是蓝/红/绿旧色规则（code-audit C-44），需技术确认后更新；本任务范围不含 `.dsh/skills/`。

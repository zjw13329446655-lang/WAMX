# v3.0 设计规范执行报告 · DESIGN.md 重写（task-8）

> 日期：2026-12-06 01:20（Asia/Shanghai）｜执行者：v3-design（design-doc）
> 范围：仅改 `DESIGN.md`（根目录）+ 本报告；**未改** `design/design-tokens.css`、`web/static/tokens.css`、`design/*.html`、`web/*`、`docs/*`、`tools/*`。
> 契约：`docs/v3.0-实现规格-2026-12-06.md` §1–§6B（唯一实现契约）；视觉参考 `design/08-配色与材质-对比.html`、`work/ui-shots/redesign/mat-*.png`；上下文 `work/audit/doc-sync-report.md`（v2.6 口径）。
> 结论：**DESIGN.md 已重写为文档 v3.0 ↔ 设计系统 v7**，覆盖 §6B 全部章节要求；本地校验通过（结构/引用/组件对比度），与 tokens v7 已落地值一致性核对见 §5，遗留 5 项待 lead 拍板（§7）。

## 1. 版本与文件状态

| 项 | 状态 |
|---|---|
| DESIGN.md | 文档 **v3.0（2026-12-06）↔ 设计系统 v7**；YAML frontmatter `description` 已注明 |
| 行数 | 580 行（v2.6 为 418 行） |
| 章节顺序 | Overview → Colors → Typography → Layout → Elevation & Depth → Shapes → Motion & Micro-interaction → Voice & Content Strategy → Components → Do's and Don'ts → Iconography → Accessibility → Governance（Google Labs 顺序校验通过） |
| tokens 依赖 | `design/design-tokens.css` v7 于 01:16 落地（68486 B），`web/static/tokens.css` 同步（`cmp` 通过、`diff theme.js` 通过）；`work/audit/v3-tokens-report.md` 写报告时尚未生成 |
| 样张/web | `01–06` 样张、`web/` 由其他执行者并行改，**本轮未验收**；本报告只对规范文本负责 |

## 2. 章节变更清单（v2.6 → v3.0）

| # | 章节（v3.0 行号） | 变更 |
|---|---|---|
| 1 | 头部/引言（L1–14） | 版本 v2.6→**v3.0 ↔ v7**；description 写新语言；新增「**探索期结束，v3.0 起严格按本规范执行**」，声明 v2.x 探索（蓝色强调/彩色状态/顶栏/5 列/小圆角）作废；样张口径补 07/08 为改版探索页、08 为材质确认页 |
| 2 | **Overview**（L16–45） | 新增「新语言一句话」= **深色玻璃图标轨 + 分组筛选栏 + 黑面 + 单一品牌绿 + 大圆角 + 火焰光效**；新增「v3.0 语言六要素（封闭清单，不得自行扩展）」表；三条原则收紧（黑面 ≤3、内容区不用玻璃/绿填充）；品牌边界改为「产品界面无顶栏，W 标只在图标轨顶部」 |
| 3 | **Colors**（L47–196） | 色彩体系改为「黑白灰 + **唯一品牌绿** + 黑面 + 壳层玻璃」；品牌绿使用规则改为封闭白名单（品牌/选中/光效，不做状态语义；轨内选中不加绿）；状态编码表沿用并声明「选中 ≠ 状态」；对比度表补齐规格 §3 的 **13.28 / 4.92 / 15.6 / 6.3 / 1.27（禁止）** + 原有双主题/开屏行 + 新增「**玻璃面实测**」7 行；禁令改写为「**只允许品牌绿**；禁止其他色相、彩色状态、彩色阴影、绿字放白底、绿当状态」；YAML `colors` 补 `brand-*`（7）+ `glow-brand`/`flame-*`（5）、`ink-*`（5）、`glass-*`（2）+ 深色覆盖 `brand-text-dark/glass-*-dark` |
| 4 | **Typography**（L198–261） | 字阶/字体/tnum 不变（8 档数值 + 数字档）；补 v3.0 版式用法（轨只有图标、筛选栏 h1 20/meta 12、分组标题 11/500 + 0.04em、统计卡 16/11） |
| 5 | **Layout**（L263–293） | 壳层改为 **图标轨 56 + 分组筛选栏 240 + 内容区**；**产品界面无顶栏**（导航在轨、页面标题在筛选栏顶、工具行=内容页头）；1366 内容 1070 → **4 列**，1024 内容 728 → **3 列**；W 标在轨顶；**窗口圆角 30 由桌面壳提供，浏览器 `.app-shell` 铺满视口**；补三页侧栏内容与三页内容页头清单；补 `.rail-band`/`.topbar-actions` 注入点、`--panel-w` 与 `--sidebar-w` 兼容别名；YAML `spacing` 删 `topbar-height`，加 `rail-width: 56px`、`panel-width: 240px`、`content-head-height: 60px`、`page-margin: 20px` |
| 6 | **Elevation & Depth**（L295–317） | 层级改为「玻璃壳层 → 不透明内容底 → 黑面 → 浮层」；**玻璃白名单只有轨 + 筛选栏**（blur 28 + saturate 170%，不承载正文）；内容区/卡片/弹窗内容面不透明；Toast 保留 v2.6 轻玻璃（浮层，不属壳层）；黑面层级与「一屏 ≤3」；**玻璃降级**：`@supports not (backdrop-filter)` 实底、`prefers-reduced-transparency` 实底 + 关火焰、桌面透显不可用实底、花哨壁纸切不透底；阴影沿用 + 黑卡中性柔影 + 窗口阴影只属桌面壳 |
| 7 | **Shapes**（L319–345） | 新半径档 **8 / 14 / 24 / 28 / 30 / pill**（r-1…r-6），**同屏 ≤4 种**；用途映射表；轨内控件按 tokens 取 14（与筛选行同档，不另立 16）；大容器 ≥ 子元素；禁止随手值；YAML `rounded` 重写并加 `window: 30px` |
| 8 | **Motion & Micro-interaction**（L347–386） | 保留 160/240、decelerate、只动 opacity/transform、禁止 reflow 关键帧、7 处微交互、常驻动画例外、启动动画全套；**新增火焰为唯一环境动效例外（封闭）**：位置两处（`.side-item.active` 行下缘、`.stats-box` 卡下缘/背后）、形态（多层窄火舌 `--flame-a/b/c/core`、blur 6/8、透明度 .45–.88、不跟鼠标）、动画（只动 transform/opacity、6.5s/8.5s、alternate、will-change、火焰在文字层下）、降级（reduced-motion 静态 opacity .85 / reduced-transparency 无火焰）、暂停（`.app-hidden` + visibilitychange + 桌面壳失焦）；关键帧口径改为「以 grep 复核，v3.0 新增 flame-breathe/flame-lick」 |
| 9 | **Voice & Content Strategy**（L388–396） | 原有语气/大小写/术语/按钮文案/空加载错误/数字单位条款**保留不变**；补「新壳文案」（标题在筛选栏顶、subbar 句式、轨/玻璃栏不写长句） |
| 10 | **Components**（L398–502） | 保留原有按钮/输入/卡片/弹窗/加载与状态/导航与列表全部规则；**新增/改写**：rail 图标轨、side-panel/分组筛选栏、side-item、stats-box 黑卡、玻璃、火焰六类规格与状态；按钮补「黑色主按钮 + hover 品牌绿外圈微光、禁止绿色按钮」；弹窗补 28 圆角、不透明内容面、a11y 四件套不变；状态编码「形态 + 文字/图标双编码」不变；YAML `components` 补 **nav-rail / rail-brand / side-item / stats-box-ink**（并保留原有 11 项），新增项对比度校验全 OK |
| 11 | **Do's and Don'ts**（L504–525） | 更新：Do 品牌绿三用途/火焰两处/玻璃白名单/黑面 ≤3/圆角档位/W 标在轨顶；Don't 增加「禁止品牌绿之外色相、彩色状态/阴影、绿当状态、绿字白底、火焰进内容区/跟随鼠标、内容区玻璃、新增环境动画」；保留 emoji/裸值/灰阶/编号等原有禁令 |
| 12 | **Iconography**（L527–529） | 沿用 24 视框/1.8/圆头/currentColor；尺寸更新为轨内 20、筛选行 17、按钮 15、输入 14、空态 46、`.mini` 13；补 v3.0 新增 glyph 清单（素材库/框架/任务/打开库文件夹/标签/主题），禁止 emoji/彩色/填充双色 |
| 13 | **Accessibility**（L531–544） | 保留对比度/键盘/语义/命中区/动效条款；**新增**：① 玻璃对比度下限（按最终合成色：主/次级 ≥4.5、图标 ≥3；浏览器形态达标值与透显形态缺口写明）；② 深色轨白环 65% + 绿光焦环、玻璃栏墨环 + 绿光；③ `aria-current="page"`/筛选行 aria 语义；④ `prefers-reduced-transparency` 降级；⑤ v3.0 已知对比度债 5 条（含规格 §3 数值出入） |
| 14 | **Governance**（L546–580） | 版本映射改为「文档 **vX.Y ↔ 设计系统 v7**」（当前 v3.0；历史 v2.6↔v6 等）；新增 **v3.0 新语言封闭清单**；token 单源/同步流程沿用并保留 `cmp`/`diff theme.js` 命令；新增「**改动后回写流程**」（章节→变更表→版本串→审计报告，未回写视为未完成）；样张同步补 07/08 与三档截图目录；新组件准入；DoD 更新（火焰/reduced-transparency/4-3 列/aria-current/玻璃降级）；**变更表新增 v3.0 行**（导航/配色材质/tokens v7/对比度/a11y/治理汇总），历史行保留 |

## 3. 规格 §6B 要求 → 落地位置对照

| 规格 §6B 要求 | 落地位置（DESIGN.md v3.0） | 结果 |
|---|---|---|
| Overview 新语言一句话 | L20「新语言一句话」 | ✅ |
| 探索期结束、v3.0 起严格执行 | L14 引言 + L550 封闭清单 | ✅ |
| 品牌绿唯一彩色 + 黑面 + 玻璃 + 对比度表（13.28/4.92/15.6/6.3/1.27 禁止） | L47–196（表格 L158–187） | ✅ |
| 禁令改为「只允许品牌绿；禁止其他色相/彩色状态/彩色阴影/绿字放白底」 | L189–196 | ✅ |
| YAML colors 补 brand-*/ink-*/glass-* | L89–124 | ✅（brand 7 + glow/flame 5 + ink 5 + glass 2 + 深色覆盖 3） |
| Layout：轨 56 + 筛选栏 240 + 内容区 | L265–268 + YAML L278 | ✅ |
| 1366 4 列 / 1024 3 列 | L265、L270 | ✅ |
| W 标在轨顶；产品界面无顶栏 | L267、L274–276、L45 | ✅ |
| 窗口圆角 30 由桌面壳提供、浏览器铺满 | L274 | ✅ |
| 三页侧栏内容说明 | L271 | ✅ |
| Elevation：玻璃白名单（轨/筛选栏）、内容区不透明、玻璃降级（@supports/reduced-transparency）、黑面层级 | L295–310 | ✅ |
| Shapes：8/14/24/28/30/pill + 同屏 ≤4 | L319–334 + YAML L336–345 | ✅ |
| Motion：火焰唯一环境动效例外（位置/形态/周期/只动 transform·opacity/reduced-motion 静态/页面隐藏与失焦暂停）；160/240 与其余规则保留 | L347–386 | ✅ |
| Components：rail / side-panel / side-item / stats-box 黑卡 / 玻璃 / 火焰 / 按钮（黑主按钮 + hover 绿微光）/ 输入 / 卡片 / 弹窗规格与状态 | L398–502 | ✅ |
| 保留既有弹窗/a11y/文案/状态编码（形态 + 文字双编码不变） | L142–152、L418、L420、L531–544 | ✅ |
| Accessibility：reduced-motion / reduced-transparency / focus（深色轨白环+绿光、玻璃面）/ 玻璃对比度下限 / aria-current / 命中区 / 键盘 | L531–544 | ✅ |
| Do & Don't 更新（允许品牌绿与火焰但受限；仍禁其他色相/emoji/彩色阴影/橙色状态） | L504–525 | ✅ |
| Governance：版本映射 v3.0↔v7、token 单源同步流程（sync_tokens.sh + cmp）、变更表加 v3.0 行、改动后回写流程 | L546–578 | ✅ |
| Typography/文案/Voice 等既有章节保留 | L198–261、L388–396 | ✅（未推翻，仅补 v3.0 用法） |
| Google Labs 格式：YAML normative + 正文；components YAML 补 nav-rail / side-item / stats-box-ink | 全文；L480–501 | ✅ |

## 4. 自检结果（可复跑）

### 4.1 结构 / YAML / 引用 / 对比度（离线校验）

命令：`.venv/bin/python work/validate_design_md.py DESIGN.md`

```
summary: tokens keys=['colors','components','description','motion','name','rounded','spacing','typography','version'] unresolved=0
OK contrast button-primary: 16.83:1 …（14/14 个组件全部 OK，最低 side-item 5.07:1）
```

- 无 section 顺序错误、无缺失必需 section、无重复顶层 key、`{token.ref}` 全部解析（unresolved=0）。
- 另用 PyYAML 复核 7 个 YAML 块：全部 `safe_load` 通过、无重复顶层 key（tokens 顶层 9 个 key）。
- `npx @google/design.md lint` **本机不可用**（`npx: command not found`，Node/npm 不在 PATH），已用项目内 `work/validate_design_md.py` 替代；建议有网络的执行者补跑一次官方 lint。

### 4.2 与 v3 tokens（v7）一致性

命令/结果（01:16 快照）：

```
cmp design/design-tokens.css web/static/tokens.css && echo SYNCED   → SYNCED
diff design/theme.js web/static/theme.js                             → THEME_SYNCED（无差异）
tokens 文件头：WAMX · 全局视觉规范 tokens（v7，2026-12-06 · v3.0 导航壳 + 配色材质）
```

| 项 | tokens v7 实际值 | DESIGN v3.0 写法 | 一致 |
|---|---|---|---|
| 品牌绿阶 | `--brand-50/300/500/600/700` = #F4FFD9/#DDFC8E/#C9F45B/#B4E83C/#4A6308 | YAML 同值 | ✅ |
| 品牌字/光 | `--brand-ink:#1D1D1F`、`--brand-text`（浅色 = brand-700，深色覆盖 brand-500）、`--glow-brand:rgba(201,244,91,.55)` | YAML brand-ink/brand-text/glow-brand/brand-text-dark | ✅ |
| 火焰 | `--flame-a/b/c/core`（core 为 tokens 额外新增，规格 §1 未列） | YAML 已补 flame-core 并在 Motion 引用 | ✅（见 §7-h） |
| 黑面 | `--ink-card:#101014`、`--ink-card-2:#1A1A1F`、`--ink-card-line:rgba(255,255,255,.10)`、`--ink-text:#F5F5F7`、`--ink-text-2:rgba(255,255,255,.56)` | 同值 | ✅ |
| 壳层玻璃 | `--glass-rail-bg:rgba(10,10,14,.54)`、`--glass-side-bg:rgba(255,255,255,.46)`、`--glass-blur-strong:blur(28px) saturate(170%)`；深色块 rail rgba(5,6,8,.55) / side rgba(16,16,20,.50) | 同值 | ✅ |
| 半径 | `--r-1:8 --r-2:14 --r-3:14 --r-4:24 --r-5:28 --r-6:30 --r-pill:999px` | YAML rounded sm/md/lg/xl/2xl/window/full 同值 | ✅ |
| 布局 | `--rail-w:56px --panel-w:240px --sidebar-w:var(--panel-w)` | Layout + spacing YAML 同值，并写兼容别名 | ✅ |
| 组件类 | `.rail/.rail-brand/.rail-btn[aria-current]/.rail-sep/.rail-spacer/.rail-foot`、`.side-panel/.side-head/.side-scroll/.side-title/.side-item(.active/.add)/.side-foot`、`.stats-box`、`.content-head/.content-sub/.content-body`、`.app-shell/.main-col`、`.flame + flame-breathe/flame-lick` | Components 全量描述并引用同一类名/token | ✅ |
| 降级 | `@supports not(...)`、`@media (prefers-reduced-transparency: reduce)`（实底 + `.flame` display:none）、`.app-hidden` 暂停（5 处选择器）、reduced-motion 火焰静态 | Elevation/Motion/Accessibility 同步写清 | ✅ |
| 焦点 | `.rail :focus-visible` 白环 65% + `box-shadow 0 0 0 4px rgba(201,244,91,.28)`；`.side-panel :focus-visible` 绿光 | Accessibility 焦点条与之一致 | ✅ |

> 说明：DESIGN 是「规则 + 规范值」，tokens 是「值」；表中不一致处已在 §7 列出并给出处理建议。写报告时 tokens 仍在收尾（后续如再改，请以 `cmp` + 本报告 §4.2 复核）。

### 4.3 内容自查

- 全文无 emoji（`grep` 装饰 emoji 集合 = 0；仅规范允许的 `⚠` 语义符号出现在状态编码/失效信号描述）。
- 旧口径残留检查：`顶栏高 56`、`5 列`、`minmax(220`、`topbar-height`、`毛玻璃` 命中均为**刻意保留的禁令/历史说明**（如「v3.0 之前…顶栏、5 列…不再作为输入」），不是当前规则。
- 已保留 v2.6 全部仍有效的条款：弹窗四件套、Toast role/aria、加载 aria-busy、错误 role=alert、focus-visible 不被覆盖、命中区 ≥34、任务行文字状态徽标、三态三页、启动动画、Voice 术语与按钮文案。

## 5. 对比度复算（WCAG 2.x 相对亮度；证据脚本见本报告 §4.2/§5 命令）

| 组合 | 规格 §3 登记 | 复算值 | 结论 |
|---|---|---|---|
| 墨黑 #1D1D1F / 荧光绿 #C9F45B | 13.28 | **13.28** | ✅ 一致 |
| 深绿 #4A6308 / 白 | 4.92 | **6.82** | ⚠ 规格值偏低（保守），两值均 ≥4.5；DESIGN 表中标「4.92（规格登记；实测 6.82）」 |
| 荧光绿 #C9F45B / #0A0A0E | 15.6 | **15.60** | ✅ 一致 |
| 黑卡主文字 / #101014 | 17.4（规格写「白」） | **17.43**（`--ink-text` #F5F5F7）；纯白 / #101014 为 18.98 | ✅ 17.4 对应 `--ink-text`；DESIGN 已按 token 写清 |
| 黑卡次级 rgba(255,255,255,.56) / #101014 | 6.3 | **6.43** | ⚠ 差异 0.13，仍 ≥4.5；DESIGN 标「6.3（实测 6.43）」 |
| 荧光绿 / 白 | 1.27 | **1.27** | ✅ 一致（禁止项） |
| 玻璃筛选栏 text-1 / 叠应用底（浏览器形态） | 未列 | **16.13** | 达标（写入表） |
| 玻璃筛选栏 text-2 / 叠应用底（浏览器形态） | 未列 | **4.86** | 达标（≥12px） |
| 玻璃筛选栏 text-2 / 叠柔和壁纸（桌面透显） | 未列 | **3.87–4.01** | ✗ 不达 4.5 → 已在 DESIGN 写降级/实底规则（§7-e） |
| 玻璃筛选栏 text-3 / 应用底 | 未列 | **2.47** | 仅装饰；分组标题/计数不得用 text-3（§7-c） |
| 深色主题玻璃筛选栏 text-1/text-2 | 未列 | **17.81 / 7.54** | 达标 |
| 深色玻璃轨未选中图标 62% 白 / 叠浅色应用底 | 未列 | **2.79** | ✗ 不达 3:1 → DESIGN 要求轨下衬 `--ink-card` 实底（§7-d） |
| 深色玻璃轨未选中图标 62% 白 / 叠柔和壁纸 | 未列 | **3.0–3.5** | 临界，验收取最亮壁纸复核 |

## 6. 证据与参考

- 契约：`docs/v3.0-实现规格-2026-12-06.md`（§1 token、§2 组件、§3 对比度、§4 结构、§5 火焰、§6B DESIGN 要求）。
- 视觉：`design/08-配色与材质-对比.html`（B 深色轨 + 玻璃=轨+筛选栏 + 黑统计卡 + 火焰在筛选栏；`data-glass/ink/wall` 开关）；`work/ui-shots/redesign/mat-detail.png`、`mat-reco-dark.png`、`mat-compare-glass.png`、`mat-compare-light-dark.png`、`mat-aurora-frames.png`（旧「极光」形态，已按 §5 改为筛选栏火焰）。
- 上下文：`work/audit/doc-sync-report.md`（v2.5/v2.6 文档口径、版本映射与 token 单源流程）。
- 值：`design/design-tokens.css` v7（01:16）与 `web/static/tokens.css`（cmp 一致）。
- 自检脚本：`work/validate_design_md.py`；复算命令与输出见本报告 §4–§5。

## 7. 未定项 / 待 lead 拍板（重要）

> 以下为规范写作/数值核对发现的问题，**不在我的写入范围**（tokens、样张、web、规格、docs 均属其他执行者/lead），需 lead 统一。

| # | 项 | 现状 | 建议 |
|---|---|---|---|
| a | **规格 §3 对比度数值与复算不一致** | #4A6308/白：登记 4.92、实测 6.82；黑卡次级：登记 6.3、实测 6.43；其余 13.28/15.6/17.4/1.27 一致 | 规格 §3 与样张 01 的「4.92/6.3」标注建议改为「≥4.5（实测 6.82 / 6.43）」或保留旧值但注明保守；DESIGN 已两值并列，避免审核误判 |
| b | **轨内半径 16 vs 14** | 规格 §2 写 `.rail-btn` radius **16**；tokens v7 实际为 `var(--r-2)` = **14**（`.rail-brand` 同） | DESIGN 按 tokens 写 14（符合「8/14/24/28/30/pill」档，避免新增 16 档）；若产品坚持 16，请 tokens 加 `--r-rail` 或改 r-2 并同步样张 07/08 |
| c | **`.side-title` / `.side-item .n` 仍用 `--text-3`** | 规格 §2 写 text-3；tokens v7 仍 text-3；但 11/12px 信息文字在玻璃上 2.47:1，违反 v2.5 起「信息不用 text-3」与 §6B 玻璃对比度下限 | 建议 tokens/web/样张改 `--text-2`（玻璃上约 4.86，实底达标）；若保留 text-3 需在验收时登记为已知债并降级为实底模式 |
| d | **深色轨未选中图标在浅色应用底仅 2.79:1** | 规格给 62% 白 + 54% 玻璃，未给衬底；tokens 未加衬底；浏览器形态叠 `--bg-0` 时 <3:1 | DESIGN 已要求「浏览器形态轨下衬 `--ink-card` 实底或未选中白 ≥72%」；建议 web-impl 落地时二选一，并纳入 v3-final 对比度复核 |
| e | **桌面透显模式筛选栏次级文字 3.87–4.01** | 规格/样张 08 默认透出柔和壁纸；tokens 玻璃 α=.46 | DESIGN 已写「透显须提高不透明度/改 text-1/切实底」；建议产品确认「透显是可选增强，默认浏览器实底形态」，否则需把玻璃 α 提到 ≥.72（视觉接近实底） |
| f | **火焰裁切方式与规格 §5 表述不一致** | 规格 §5：卡片内部 `overflow:hidden` 沿底部流动；tokens v7 实际：`.stats-box` `overflow:visible`，火焰在卡体背后、下缘 `-14` 起舔出（注释称「§5 最终版」） | DESIGN 按 tokens 最终视觉写「从卡下缘/背后舔起、卡体纯黑、文字在火焰之上」；若以规格文本为准，请 lead 统一一处（样张 08 原为卡内裁切） |
| g | **版本串未统一到其他文档** | DESIGN 已 v3.0↔v7；`docs/交接-*`、`README.md`、`design/README.md`、`docs/改版提案-*`、`docs/技术侧交接 §11` 仍是 v2.6/v2.5 | 由 lead / 文档负责人按 §6B + 规格 §7 统一改为 v3.0↔v7（我的写范围不含这些文件） |
| h | **tokens 额外新增 `--flame-core`** | 规格 §1 未列，tokens v7 已加并用于火舌中心提亮 | DESIGN YAML/Motion 已补并引用；建议规格 §1 回写该 token |
| i | **旧语义 token 保留** | `--green/--red/--orange/--violet` 等仍以黑白灰存在（v2.6 兼容） | 无视觉冲突，DESIGN 不必列；M4 前可评估清理（低优先） |
| j | **`design/08` 样张残留 `.badge blue` 类名** | 类名带 blue 但值已中性（tokens 语义色全灰）；属 lead 负责的 08 同步页 | lead 同步 08 时顺带改类名，避免审阅者误读「蓝」 |
| k | **官方 lint 未跑** | 本机 `npx` 不在 PATH（`npx: command not found`） | 有 Node 环境的执行者补跑 `npx @google/design.md lint DESIGN.md`；本地结构/引用/对比度校验已通过 |

## 8. 对后续执行的提醒（非阻塞）

- `web/` 落地时优先保证：轨下衬深底（d）、筛选栏信息文字 text-2（c）、火焰 reduced-motion 静态 + `.app-hidden` 暂停、`aria-current`、1024 三列无横向滚动。
- 样张 01 的色板文字建议用「13.28 / ≥4.5（实测 6.82 / 6.43）/ 15.6 / 1.27 禁止」，与 DESIGN 表一致，避免规格旧值与复算值打架。
- 验收时 `cmp design/design-tokens.css web/static/tokens.css`、`diff design/theme.js web/static/theme.js` 必须通过（01:16 快照已通过）。

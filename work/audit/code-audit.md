# WAMX 静态代码审计报告（审计 C：web/ 与 docs）

> 审计员：code-auditor（子代理）｜日期：2026-12-05｜工作区：`/Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪`
>
> **范围**：`web/index.html`（695 行）、`web/static/style.css`（901 行）、`web/static/app.js`（705 行）、`web/static/theme.js`（57 行）、`design/design-tokens.css`（758 行）、`design/theme.js`、`design/*.html`（只读扫描）、`DESIGN.md`、`README.md`、`docs/**`、`design/README.md`。
>
> **方式**：静态审计（grep / python / cmp / diff），未启动服务、未截图、未跑 Playwright；未修改任何项目文件，本报告是唯一写入。
>
> **结论**：未发现 P0（无数据丢失/安全/主流程不可用）。P1 共 8 类，集中在 **token 双源、原生 prompt()、弹窗无障碍、reduced-motion 零覆盖、图标/可点击元素语义、框架/任务页状态三态缺失、交接文档自相矛盾**。建议先做 §5 的「批 0/批 1/批 2」。

---

## 0. 审计前提校正（与任务描述或既往说法的差异）

| # | 既有说法 | 实测 | 依据 |
|---|---|---|---|
| 0.1 | style.css 第 1–758 行与 design-tokens.css「几乎逐字重复」 | 是**逐字节完全相同**（`cmp` 无输出）；差异只在 759–901 行 | `cmp <(sed -n '1,758p' design/design-tokens.css) <(sed -n '1,758p' web/static/style.css)` 通过 |
| 0.2 | 仅 `--font-ui/--font-num` 在 web 版含 Inter | Inter 定义不在 1–758 内，而在 **759 行之后的应用段 `style.css:833–836`**（第二个 `:root`）；前 758 行连字体都是系统栈 | `grep -n ':root' web/static/style.css` → 13/102/833 |
| 0.3 | index.html 有 8 个 `.modal` | 实际 **7 个**：详情(455)、扫描(516)、标签(537)、选材(559)、规则(607)、成片预览(635)、确认(665) | `grep -c '<div class="modal"' web/index.html` |
| 0.4 | app.js 中 confirm()/alert() 数量 | **各 0 处**；但 **prompt() 有 3 处**（293/352/385），是同类「原生控件」问题 | `grep -nE '\b(prompt|confirm|alert)\s*\(' web/static/app.js` |
| 0.5 | emoji 扫描结果 | **真 emoji 0 个**（U+1F000–1FAFF/变体选择符等全部为 0）；存在的是被当图标用的文字符号 `＋ − ✕ ‹ › ★ ⚠`（★/⚠ 属规范内符号，见 §3.6） | python Unicode 范围扫描（附录 A） |
| 0.6 | `design/theme.js` 与 `web/static/theme.js` | **两份完全相同**（`diff` 无输出），是除 tokens 外的第二处重复资产 | `diff design/theme.js web/static/theme.js` |
| 0.7 | 交接文档说「原生 confirm() 0 处、emoji 0 处」 | 技术上成立，但**漏报 prompt() 3 处**，且 design 页仍有 ✓/✗/✔/✘ 符号（见 §3.8/§3.7） | docs/交接…:77 |
| 0.8 | style.css 应用段全是裸值 | 759–901 段仍有 **51 处 `var(--…)`**；裸值集中在布局尺寸（83 处 px / 29 种值）、2 处 `#000` 和 index.html 的 34 处内联 style | §4.1 扫描统计 |

---

## 1. 严重度定义与总体结论

| 级别 | 定义 | 数量 |
|---|---|---|
| P0 | 阻塞发布 / 数据错误 / 主流程不可用 | **0** |
| P1 | 违反规范硬门槛（DoD/无障碍/硬约束），用户可感知，下一轮必须做 | 8 类（C-01、C-02、C-09、C-10、C-11+C-15、C-19、C-24、C-39） |
| P2 | 明显偏离规范、影响质量但不阻塞 | 18 条 |
| P3 | 一致性/技术债/静态审计无法验证项 | 14 条 |

**与设计规范的关系**：本项目唯一事实源是 `DESIGN.md`（当前 v2.4，变更表 373–383 行）与 `design/design-tokens.css`；`design-system` 技能第 2 条「黑=主操作、红=破坏、蓝=链接、绿/橙/紫=状态」**已过时**（技能文件 `.dsh/skills/design-system/SKILL.md:20`），本项目全黑白灰，报告一律以 DESIGN.md v2.4 为准。

---

## 2. 审计项 1：token 单源方案（推荐 A）

### 2.1 现状证据

- `design/design-tokens.css` 758 行 = token 变量 + 基础/组件类；`web/static/style.css` 901 行 = **1–758 行原样复制** + 759–901 应用专属段（143 行）。
- 唯一「有意」差异是 833–836 的 Inter 字体覆盖；`design/design-tokens.css:83–84` 仍是系统栈（DESIGN.md:169 已把它列为 P1 偏差）——**双源已经产生一次真实漂移**。
- `design/theme.js` 与 `web/static/theme.js` 也是两份完全相同拷贝（0.6）。
- DESIGN.md:368 Governance 只写了「两处 `:root` 重复，P1 收敛为单一来源（构建期复制或 `@import`）」，**低估了范围**（是整段 758 行），且「构建期复制/`@import`」与硬约束「无构建工具」（DESIGN.md:26）存在张力。

### 2.2 三个可行方案对比

| 方案 | 做法 | 优点 | 缺点 / 风险 | 改后端？ | 结论 |
|---|---|---|---|---|---|
| **A. 同步副本（推荐）** | 新建 `web/static/tokens.css` = `design/design-tokens.css` 的原样副本（脚本 `cp`，无构建）；`style.css` 只留应用段；`index.html` 先引 `/static/tokens.css` 再引 `/static/style.css`；Inter 写进 tokens 字体栈，`style.css` 只留 `@font-face` | 零构建、零后端改动；`web/` 自包含（Tauri/打包/单独拷走都可用）；离线和 Chromium 完全满足；改动量小（删 758 行 + 加 1 行 link） | 物理上仍是 2 份文件；靠脚本 + 评审保证同步，忘记跑脚本会再次漂移 | 否 | **立即落地（P1）** |
| B. 后端挂 `/design` 直接引同一文件 | `backend/qcmix/api.py:19` 后加 `app.mount("/design", StaticFiles(directory=PROJECT_ROOT / "design"), name="design")`；`index.html` 改引 `/design/design-tokens.css`；样式只留应用段 | 真正单文件、零副本、零同步脚本 | **需改后端并需技术确认**；`design/` 目录被 HTTP 暴露（本机内风险极小但需确认）；`web/` 不再自包含，Tauri 打包/前端单独分发要同时带 `design/` | **是** | 可作 v2.5 终态，当前不动 |
| C. `@import` / 符号链接 | 在 `style.css` 顶部 `@import "../../design/design-tokens.css"`；或建 symlink | 看似最少改动 | **当前挂载方式下 404**：FastAPI 只挂 `/static`（api.py:19），`web/static` 以外不可访问，`@import` 跨目录解析到 `/design/…` 必然 404；Windows 目标 + 打包流程下 symlink 不可靠 | 否 | **不采用** |
| D. 维持双写 + 人工同步（现状） | 继续两处手改 | 无 | 758 行维护成本最高；字体已漂移；DESIGN Governance 已自认 P1 债 | 否 | 不推荐 |

### 2.3 推荐方案 A 的实施步骤（可直接执行）

1. **先把字体收敛进 token**（消除漂移源）：`design/design-tokens.css:83–84` 改为
   `--font-ui: "Inter", -apple-system, "PingFang SC", "Microsoft YaHei", "微软雅黑", system-ui, "Segoe UI", sans-serif;`
   `--font-num: "Inter", "SF Mono", "Cascadia Mono", "Consolas", "Courier New", monospace;`
   （design 样张没有 Inter `@font-face`，会自动回退系统字体，渲染不变；符合 DESIGN.md:108/169。）
2. **生成副本**：新建 `tools/sync_tokens.sh`（无构建，纯 `cp` + diff 校验）：
   ```bash
   #!/bin/bash
   set -e
   cd "$(dirname "$0")/.."
   cp design/design-tokens.css web/static/tokens.css
   cp design/theme.js          web/static/theme.js
   cmp design/design-tokens.css web/static/tokens.css
   echo "tokens/theme synced"
   ```
   跑一次 `bash tools/sync_tokens.sh`，生成 `web/static/tokens.css`。
3. **拆 style.css**：删除 `web/static/style.css:1–758`；把 `@font-face`（828–831）移到文件顶部；删除 `:root{--font-ui…}` 覆盖（833–836）；`@font-face` 的 `url("/static/vendor/fonts/…")` 改为相对 `url("vendor/fonts/…")`（服务端/打包均更稳）。保留 759–901 的应用段（含其对 tokens 组件类的同权重覆盖，所以 style.css 必须排在 tokens.css 之后）。
4. **index.html**：`<head>` 中在 `/static/style.css` 之前插一行
   `<link rel="stylesheet" href="/static/tokens.css"/>`（`web/index.html:9` 前）。
5. **验收**：
   ```bash
   cmp design/design-tokens.css web/static/tokens.css && echo SYNCED
   grep -n ':root' web/static/style.css        # 期望无输出
   grep -c '@font-face' web/static/style.css   # 期望 4
   ```
   然后 Playwright 截浅/深两主题三页，确认无样式差（拆分前后应 0 像素差）。
6. **回写文档**：DESIGN.md Governance 改为「唯一事实源 `design/design-tokens.css`；`web/static/tokens.css` 由 `tools/sync_tokens.sh` 同步，提交前 `cmp` 校验；不用 `@import`（静态挂载限制）」；交接文档 §7.2 从「手工并入 style.css」改为「改 design-tokens.css → 跑 sync 脚本 → 改组件」；design/README.md:13「可并入 web/static/style.css」同改。

> 若技术负责人愿意改后端，**方案 B 是终态**（真正单文件）；建议在方案 A 落地并跑通后，再评估 v2.5 切 B。

---

## 3. 问题表

> 列：编号 / 文件:行 / 现象 / 依据条款（DESIGN.md 行号） / 建议修改 / 严重度。
> `style.css` 与 `design-tokens.css` 1–758 行相同的行号，写作 `design-tokens.css:NNN = style.css:NNN`。

### 3.1 Token 与视觉值

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-01 | `web/static/style.css:1–758`；`design/design-tokens.css:1–758` | 758 行逐字节重复（token+基础+组件类整段双份）；字体覆盖另在 style.css:833–836，已发生漂移 | DESIGN.md:368（Governance 单一来源 P1）、:339（只用 `var(--*)`）、:349（禁裸值） | 按 §2 方案 A：tokens.css 副本 + style.css 只留应用段 + `index.html` 先引 tokens | **P1** |
| C-02 | `design/design-tokens.css:83–84` vs `web/static/style.css:833–836` | tokens 字体是系统栈，web 另起 `:root` 覆盖成 Inter；两处不一致（DESIGN.md:169 已标 P1 偏差） | DESIGN.md:108（UI 字体 Inter 本地 woff2）、:169（已知偏差 P1） | 把 `"Inter"` 写进 design-tokens.css 字体栈；删除 style.css 的 `:root` 覆盖，只留 4 条 `@font-face` | **P1** |
| C-03 | `web/static/style.css:764,765,776,788,789,795,799,813,816,819,877,881,885,892` 等 | 应用段 83 处裸 px / 29 种值：魔法高度 `calc(100vh - var(--topbar-h) - 110px)`、宽度 244/340/380/420/490px、`border-radius:4px`、`padding:20px 24px`、`gap:10px/14px` 等 | DESIGN.md:339、:349、:173（token 尺度）、:209（圆角只 6/10/12/16/20/pill） | 新增布局 token（如 `--w-sidebar:244px; --w-detail:380px; --w-fw-list:340px; --w-task-col:490px`）并把间距/字号/圆角换 `--s-*/--fs-*/--r-*` | P2 |
| C-04 | `web/index.html:68,83,102,123,126,178,217,235,251,263,268,271,297,310,313,319,326,331,362,373,383,384,414,420,430,439,448,461,489,502,522,599,653,666` | 34 处内联 `style="…"`：裸 px（`min-width:230px`、`height:26px`、`width:18px`…）、`color:var(--red)`、spacer `flex:1` | DESIGN.md:339、:349；Layout:175 | 收敛成工具类/组件类（如 `.spacer`、`.w-220`、`.gletter-sm`）；颜色场景改用语义 class 而非内联 token | P2 |
| C-05 | `web/static/app.js:2–6,26,174` | PLACEHOLDER 内联 SVG 硬编码 `#ececf0`/`#a1a1a6`；sideIndStyle 硬编码 `8px/0px` | DESIGN.md:339、:349 | 占位图改为模板内联 `<svg>`（可用 `currentColor`/CSS 变量）或集中常量；`8/0` 改为从 CSS 变量/元素尺寸计算 | P2 |
| C-06 | `design-tokens.css:446,451,528,573,627,698,714,724,728,740,214` = `style.css` 同行；`style.css:781,806,819`；`design-tokens.css:652–655`；`design-tokens.css:398` | `--text-3`（浅色 2.57:1）被用于信息文字（槽位号/候选数/侧栏标题/统计标签/详情 label/元信息），`.empty` 整块 `color:var(--text-3)` 使 `.empty .d`（12px）继承 2.57:1；`.card-info .meta` 用 text-2 却只有 11px（规范允许用途 ≥12px） | DESIGN.md:91–104（对比度表：text-3 仅装饰/占位/禁用；text-2/surface 仅 ≥12px）、:363（已知对比度债） | 信息文字统一 `--text-2`（≥12px）；`.empty` 的说明文字显式 `color:var(--text-2)`；`--text-3` 只留图标/占位符/禁用态 | P2 |
| C-07 | `design-tokens.css:41–45,342–347` = `style.css` 同行（`.badge.blue` 等） | 语义色变量名仍叫 green/amber/orange/red/violet/blue，`.badge.blue` 类名在黑白灰体系下易误读；值已全部黑白灰（不违规） | DESIGN.md:32、:58–67（语义色映射黑白灰）；交接文档:49 已说明保留变量名 | 给变量/类名加注释或重命名为 `--state-*`；`.badge.blue` → `.badge-solid`（需同步设计样张，属低优先） | P3 |
| C-08 | `design-tokens.css:231–233,291,353,496,507` = `style.css` 同行 | 组件类内仍有非 token 值：按钮投影 `rgba(0,0,0,.18)`/`.25`、圆角 5/7/8px、`--sh-*` 之外的第二套阴影 | DESIGN.md:200–205（阴影只有两档）、:209（圆角档位）、:339 | 投影收敛为 `--sh-1/--sh-2` 或新增 `--sh-btn`；圆角只用 `--r-*` | P3 |

### 3.2 原生对话框

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-09 | `web/static/app.js:293,352,385` | 3 处原生 `prompt()`：新建文件夹（293）、新建框架（352）、重命名槽位（385，双击槽位触发）；`confirm()`/`alert()` 均为 0 | DESIGN.md:344（不可逆操作一律应用内确认弹窗）、:266（弹窗规范）、:342（不出现原生控件精神）、变更表 v2.4:383「全部应用内弹窗」自述 | 新增应用内输入弹窗（实现要点见 §4.2）：复用 `.modal.small`/`.confirm-*`/`.input`，支持 Esc/遮罩取消、Enter 确认、焦点锁、错误行内提示；3 处调用改 `await this.askInput(...)` | **P1** |

### 3.3 无障碍

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-10 | `web/index.html:455,516,537,559,607,635,665`；`web/static/app.js`（全文） | 7 个 `.modal` 均无 `role="dialog"`/`aria-modal`/`aria-labelledby`；全文无 `keydown`/`Escape`/`focus` 代码 → **Esc 关闭 0/7、焦点锁 0/7、焦点转移 0/7**；仅遮罩点击 7/7；且确认弹窗（665）可点遮罩关闭，与规范「确认类除外」相反 | DESIGN.md:266（Esc/遮罩、焦点锁）、:359（键盘：Tab 顺序、弹窗焦点锁+Esc）、:361（语义） | 统一给 `.modal` 加 `role="dialog" aria-modal="true" :aria-labelledby="…"`；全局 keydown Esc 关闭（确认弹窗按规范保留为「不响应 Esc/遮罩」或由产品确认改规范）；打开时 focus 到首个输入/主按钮，关闭还原触发元素；Tab/Shift+Tab 循环；确认弹窗移除 `@click.self` | **P1** |
| C-11 | `web/index.html:563,639`；同文件 85,97,210,247；输入 42,521,550,306 | 静态 HTML 中 2/2 `.btn-icon` 无 `aria-label`（theme.js 动态注入的切换按钮有，合计 1/3）；另有 title-only 交互（85 新建文件夹、97 删文件夹、210 删槽位、247 移除候选）与无标签输入（搜索框 42、扫描路径 521、新标签 550、条数 306） | DESIGN.md:342（图标按钮带 aria-label）、:361（语义） | 2 个 `.btn-icon` 加 `aria-label="关闭"`；title-only 一律加 aria-label；输入加 `aria-label`/可见 label；条数按钮加「减少/增加条数」 | **P1** |
| C-12 | `web/index.html:19–21,89,97,103,247,298,299,328,338,348,375–377,395–397,401,440,477,545,583,584,614` | **28 个非 `<button>` 可点击模板**（nav-tab/side-item/fw-row/swap-card/chip/tab/task-row/r-card/star/…）用 `div/span/i` + `@click`，无 `role`/`tabindex`/`keydown` → 键盘与读屏不可操作 | DESIGN.md:359（Tab 顺序=视觉顺序）、:361（语义）、:360（命中区） | 能换 `<button>` 的全换；不能换的加 `role="button" tabindex="0" @keydown.enter/space`；删除 `<i class="del">` 改为 `<button>`；`<a href="javascript:void(0)">`（136/237）改 `.link-btn` 按钮 | **P1** |
| C-13 | `web/index.html:19–21,328,338,348,375–377,395–397,421–423,573–576,583,584,614` | 选中/激活态只有 `.active/.on/.selected` 视觉，没有 `aria-pressed`/`aria-selected`/`aria-current`（换片三卡、比例 chip、tab、a/b/c 组、标签 chip、当前页 nav） | DESIGN.md:343（状态双编码）、:361（语义） | 切换类控件加 `:aria-pressed="…"`；tab 加 `role="tablist"`/`aria-selected`；导航加 `aria-current="page"` | P2 |
| C-14 | `web/static/style.css:139` vs `265,321,796` | 全局 `:focus-visible { outline:2px solid var(--focus-ring); offset:2px }` 被 `.input,.select`（265）、`.stepper input`（321）、`.slot-name-input:focus`（796）的 `outline:none` 同权重/更高权重覆盖；替代仅是 1px 边框或几乎不可见的 `0 0 0 3px rgba(0,0,0,.06)` | DESIGN.md:358（2px focus-ring + 2px offset；不允许去 outline 而无替代） | 删除三处 `outline:none`，或改为 `outline:2px solid var(--focus-ring); outline-offset:2px`；`:focus` 内阴影只作补充 | P2 |
| C-15 | `web/index.html:477` | 星级是 5 个可点击 `<span class="star">★</span>`，无 `role`/`aria-label`/`tabindex`（DESIGN.md 已给出标准写法） | DESIGN.md:361（星级 `role="img" aria-label="4 星，共 5 星"`） | `<span role="img" :aria-label="detail.rating + ' 星，共 5 星'">`；评分按钮加 `aria-label="设为 n 星"` 与键盘支持 | **P1**（与 C-11 合并处理） |
| C-16 | `web/index.html:123,128,686`；全文 aria 统计 | 静态 HTML `aria-*` 数量 **0**、`role=` **0**、`tabindex` **0**：错误横幅无 `role="alert"`、加载骨架无 `aria-busy`、Toast 无 `role="status"/aria-live` | DESIGN.md:361（加载区 aria-busy、错误横幅 role=alert） | 错误横幅 `role="alert"`；加载容器 `aria-busy="true"`；Toast `role="status" aria-live="polite"`；主题按钮已有 aria-label（theme.js:21）保留 | P2 |
| C-17 | `web/index.html:144,244,441,462,589,645`；136,237 | 缩略图 `<img>` 无 alt；`<video>` 无 aria-label/说明；3 处 `<a href="javascript:void(0)">` | DESIGN.md:361 语义原则、:359 键盘 | 缩略图 `alt=""`（纯装饰）或 `alt="{{m.name}}"`；视频加 `aria-label`；链接改按钮 | P3 |
| C-18 | `web/static/app.js:326–333`；各 close 方法 | 弹窗打开不锁 body 滚动、关闭不还原焦点到触发元素 | DESIGN.md:266（焦点锁）延伸 | 打开时记录 `document.activeElement` 并 `body.style.overflow='hidden'`，关闭时还原 | P3 |

### 3.4 动效

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-19 | `web/static/style.css` 全文（0 处 `prefers-reduced-motion`）；动画定义 151–158,255,257,348–349,509–510,579,583,588,640,646,818 | 9 个 `@keyframes`、12 处 `animation`，其中 `shimmer 1.2s infinite`(161)、`spin .7s/.1.2s infinite`(255,818)、`pulse 1.2s infinite`(348)、`flow 1.4s infinite`(509)；web 端 **没有任何 reduced-motion 降级**（design/06 有，01–05 也没有） | DESIGN.md:227（必须尊重 prefers-reduced-motion：全部动画降到 0.01ms、启动动画静态首帧）、:362、DoD:370 | 在 style.css 末尾追加 `@media (prefers-reduced-motion: reduce){ *,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important;scroll-behavior:auto!important} .skeleton,.spin-svg,.btn .spinner{animation:none!important} }`；design 01–05 页同步（只报告不改） | **P1** |
| C-20 | `design-tokens.css:508,721` = `style.css:508,721`；`style.css:801`；`app.js:175` | 动尺寸/位置：`.progress .fill{transition:width}`、`.side-ind{transition:top,height}`（JS 写 top/height）、`.fw-row{transition:all}` | DESIGN.md:223（只动 opacity/transform，不动宽高与位置）、:225⑦（侧栏指示条） | 进度条保留但列入 reduced-motion 例外并注明；指示条改 `transform:translateY()+scaleY()`（transform-origin:top）；`.fw-row` 列出显式属性 | P2 |
| C-21 | `web/index.html:141` + `design-tokens.css:152` = `style.css:152` | `.card.anim-in` 挂在 `v-for` 每张卡上：每次筛选/翻页/加载所有卡片同时 fade-up | DESIGN.md:347（Don't 给每个区块加 fade-up 入场；一个页面只保留一次编排好的入场） | 去掉卡片上的 `anim-in`，保留 `.page-fade` 一次页面入场；如需新卡提示改用 `prefers-reduced-motion` 兼容的单次过渡 | P2 |
| C-22 | `design-tokens.css:579,583,588` = `style.css` 同行 | 遮罩 `.modal` 与内容 `.modal-box` **同时**跑 `modalIn`（含 translateY+scale），遮罩 scale(.97) 会在 240ms 内露出屏幕边缘空隙 | DESIGN.md:266（内容 0.97→1 淡入；遮罩黑 30%+blur 8） | 遮罩只做 opacity 淡入；内容保留 translateY+scale | P3 |
| C-23 | `design-tokens.css:156–157,348–349` = `style.css` 同行 | 死动画类：`.popcheck`、`.badge.pulse` 在 web 中无使用；DESIGN.md 说「全站只有 7 处」而实际定义 9 个 keyframes/12 处动画 | DESIGN.md:225 | 删除未用类或在规范中补「loading/pulse 例外」；与 C-40 一起更新规范口径 | P3 |

### 3.5 状态与错误反馈

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-24 | `app.js:133–140`（loadFolders/loadTags 无 catch）、`336–341`（fwLoad）、`541–545`（taskOpen）、`564–569`（taskLoadFws）；`index.html:123–130` | 素材库有 `.loading-grid` 骨架 + `.error-banner` + 重试；**框架页/任务页无加载态、无错误态**；上述 await 无 try/catch → API 失败静默/未处理 rejection（页面空白） | DESIGN.md:370（空/加载/错误三态齐全）、:24（>300ms 必须有加载态）、:253（错误三件事） | 三页统一状态模型：`loading → skeleton`、`error → .error-banner role=alert + 重试`、`empty → .empty`；所有首屏 await 加 catch；任务轮询失败 toast 但不中断 | **P1** |
| C-25 | `web/index.html`（58 个 button，仅 7 处 `:disabled`；`.spinner` 仅 1 处 497–500）；`app.js:263–296,581–596,360–370,429–441,637–652` | 仅「拆条」有 loading；导入/扫描/重扫/出片/删除框架/候选批量操作等长耗时动作无 in-flight 禁用或旋转环 → 可重复提交、无反馈 | DESIGN.md:24（反馈 160ms 内出现；>300ms 必须有加载态）、:260（加载用 13px 旋转环替换图标） | 统一 `busy` 状态：请求期间按钮 `:disabled` + `.spinner`（替换图标）+ `aria-busy`；至少覆盖导入/扫描/重扫/开始出片/删除类 | P2 |
| C-26 | `app.js:106,191,209,224,234,238,248,260,296,306,311,321,595,606,612,617,651,661,665`（约 19 处）、`274,282,290`、`534` | 错误直接透传后端 `e.message`（可能是英文/技术异常），无「为什么/怎么办」；3 处用 ASCII 冒号；`"没有命中规则的新素材"` 是正常空结果却标 `err` | DESIGN.md:253（错误说三件事）、:249（语气直接具体）、:251（术语） | 统一 `showError(action, e)`：把异常映射为中文「发生了什么 + 为什么 + 怎么办」；空结果用 info/empty 不用 err；冒号统一全角「：」 | P2 |
| C-27 | `web/index.html:401–417` | 任务行状态只有图标（✓/转圈/⚠/等待）+ 「N 条成品」；失败/取消行没有「失败/已取消」文字（取消只在 410 的 meta），进行中没有「出片中」 | DESIGN.md:83–89（失败=实心墨底反白+⚠+**文案**；状态不只靠颜色/形状）、:252（出片→出片中→已出片） | 行内加状态文字徽标：`出片中/已出片/失败/已取消/排队中`，失败行加 ⚠ 文案与原因摘要 | P2 |
| C-28 | `web/index.html:430,448`；`84–119` | 空态缺直接出口：任务空态只有文字；结果空态只有文字；侧栏文件夹/标签空态无文案 | DESIGN.md:253（空态=说明什么会出现在这里 + 一个直接出口） | 任务空态加「去选框架」按钮；结果空态加「查看日志」；侧栏空态加「新建文件夹」/「给素材打标签」 | P3 |
| C-29 | `app.js:114,202,506,560` 等 | 空 catch 吞错：`loadStats`、`startPoll`、`ruleTagAdd`、`taskStartPoll` | DESIGN.md:253、:370 | 至少 console 记录 + 非阻塞 toast | P3 |

### 3.6 文案与术语

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-30 | `web/index.html:472`（位置）、`55,138,502,520`（视频）、`410,448`（成品）、`310`（请） | 术语混用：「位置」应为「路径」；「视频」应为「素材/成片」；「成品」应为「成片」；空态用「请」（规范不堆「请」） | DESIGN.md:251（术语固定，不得混用视频/作品/模板/位置）、:249（不堆「请」） | 位置→路径；所有视频→素材/成片；成品→成片；删「请」，如「还没有框架。去「爆款框架」页创建第一个。」 | P2 |
| C-31 | `web/index.html:388,283,24–27,289,427`；`app.js:591` | 同一动作不同名：按钮「开始出片」↔ toast「开始渲染」↔ 页头「批量渲染」；「文件夹」↔「打开输出文件夹」↔「打开库文件夹」 | DESIGN.md:252（同一动作全程同名：出片→出片中→已出片） | 统一为「出片/出片中/已出片」「打开文件夹」；toast 改「任务已创建（#id），开始出片」 | P2 |
| C-32 | `web/index.html:75,232,427,551` | 按钮非动词开头/名词按钮：「标签」「规则」「文件夹」「添加」 | DESIGN.md:252（动词开头、命名结果，不用「确定/提交」） | 「管理标签」「编辑规则」「打开文件夹」「添加标签」 | P2 |
| C-33 | `web/index.html:184,194,233,302,305,307,247,162,164` | 文字符号当图标：`＋`（新建/添加/步进）、`−`、`✕`（移除候选）、`‹ ›`（翻页）——未用内联 SVG；`✕` 还是不可聚焦的 `<span>` | DESIGN.md:342（图标内联 SVG 24 视框 1.8 描边）、:353（禁止 emoji/文字图标）；`:264` ⚠ 属规范允许 | 换成内联 SVG（plus/minus/x/chevron），按钮补 aria-label；★/⚠ 保留但补语义（C-15） | P2 |
| C-34 | `web/index.html:147,473,65,272`；`app.js:272` | 文案不一致：`⚠ 文件失效` vs `⚠ 文件已失效`；「导入文件」在片段模式变成「导入片段」，toast 又说「个文件/片段」；tab「出片任务」vs 文档「任务面板」 | DESIGN.md:252、:251 | 统一「⚠ 文件失效」；导入 toast 用「素材」；页面名 3 处统一（建议「出片任务」并在设计文档同步） | P3 |

### 3.7 离线与字体

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-36 | `web/**`、`design/**` | **离线通过**：web/ 无任何外链请求（`vue.global.prod.js` 内 2 个 `https://vuejs.org/error-reference` 只是错误提示字符串，不发起请求；内联 SVG 的 `xmlns` 不是请求）；design/ 全部相对路径；Inter 4 个 woff2 齐全（`web/static/vendor/fonts/inter-{400,500,600,700}.woff2`）且 `@font-face` 4 条齐全（style.css:828–831） | DESIGN.md:26、:108 | 无需改动（保留证据，防止后续回退） | — |
| C-02 | 见 3.1 | Inter 只在 web、tokens 缺 Inter 的偏差 | DESIGN.md:169 | 同 C-02 | **P1** |
| C-37 | `web/static/style.css:828–831` | `@font-face` 用绝对路径 `/static/vendor/fonts/…`，仅经 FastAPI 可用；若将来 Tauri 用自定义协议/本地直开则失效 | DESIGN.md:26（离线）、:108 | 改相对 `url("vendor/fonts/…")`（style.css 位于 /static 根） | P3 |
| C-38 | `design/06-启动动画.html:146`；`design/02-…:140`、`03-…:209`、`04-…:250`；`design/05-…:31,152`、`01-…:79`；`design/01–05`（无 reduced-motion） | 设计样张只读扫描：06:146 `#b26500`（唯一橙棕色相，用于演示控制条 warn tag）；02/03/04 缩略图 SVG 用非 token 灰阶（#3a3a40 等）；05 #f7f7f9/#777、01 #eee 非 token；01–05 无 `prefers-reduced-motion`（06 有） | DESIGN.md:32（黑白灰）、:104（禁色相）、:349（禁裸值）、:227（reduced-motion） | 只报告不修改：06 的 #b26500 换 `--text-2`/`--amber`；灰阶改 token；01–05 补 reduced-motion（样张动效少，可排在 token 收敛后） | P3 |

### 3.8 文档与版本一致性

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-39 | `docs/交接-新会话-2026-12-05.md:10,37,117,80,141,77,155–156` | ① 3 处写 DESIGN.md 为 **v2.3**，实际 v2.4（DESIGN.md:383）；② **§6.1（80）「顶栏品牌需二选一…建议统一为 W 标 + WAMX 字标」与 §10.1（141）「已定：产品顶栏仅 W 标」、DESIGN.md:177 及 v2.2 记录直接矛盾**——新会话照 §6.1 会把真实应用改回带字标，等于回退决策；③ §6 只写「confirm 0、emoji 0」未提 prompt 3 处；④ §11 决策日志停在「v2.0–2.1」，缺 v2.2–v2.4（双主题/顶栏仅 W/组身份/重新拆条确认） | 交接文档自身定位「新会话开场必读」；DESIGN.md:373–383 变更表 | ① 10/37/117 全部改 v2.4（并补「当前 v2.4」）；② 删除 §6.1 或改为「已定：仅 W 标（v2.2），01–05 样张保留字标仅为设计展示」；③ §6 补「prompt() 3 处待替换」并在决策日志补 v2.2–v2.4；④ §7.2 同步方式改为 token 单源流程（§2） | **P1** |
| C-40 | `DESIGN.md:380,381,177,368,110,225,26,367` | DESIGN.md 内部：v2.1「顶栏恢复 W 标+字标+中文副标」与 v2.2「只保留 W 标」/Layout:177 相反且未标「已废止」；Governance:368 只写「两处 :root 重复」实为 758 行整段重复，且「构建期复制或 @import」与:26「无构建」冲突（@import 在当前静态挂载下 404）；Typography:110「字阶只有 10 档」实列 8 档+数字档；Motion:225「全站只有 7 处」与实际 9 keyframes/12 处动画不符；:367 未写 web 副本文件路径 | DESIGN.md 自身为唯一事实源 | v2.1 行加「（已被 v2.2 取代）」；Governance 按 §2.3 重写（副本+脚本+cmp，禁用 @import 并写原因）；Typo 改「8 档 + 数字档」；Motion 补「loading/脉冲/骨架屏为唯一例外」并核对 7 处口径；:367 补 `web/static/tokens.css` 路径 | P2 |
| C-41 | `README.md:1,16,22–24,54,57,111,143–148,147,148,17` | 过时/矛盾：标题 `# qcmix` 与品牌 WAMX；M2.5「liqun 白色主题」（LIQUN 已作废）；:24「与本节 liqun 不一致，待产品确认后统一」（决策已定）；:54「✂️ 拆条入库」emoji+旧文案；:57 与 :111 两个「## 目录结构」（:57 下为空）；:143–148 里程碑仍写「M0（当前）」与 :11「M0–M3 ✅」矛盾；:147「模板化」（术语禁令）；:148「±3~5%」与 :17/:36「±2~4%」不一致；目录树缺 DESIGN.md/docs/design；:16「应用内确认弹窗」但 prompt 未清 | DESIGN.md:251（术语）、:26、README 自身 | 标题改 WAMX（注明包名 qcmix 为内部）；删 liqun 段；:54 去 emoji；合并重复「目录结构」；里程碑与当前进度对齐；模板化→「按框架批量生成」；± 统一 2~4%；补 DESIGN.md/docs/design 到目录树 | P2 |
| C-42 | `design/README.md:1,3,13,31,42,43,86,109,118` | 过时：标题「第二轮·2026-12-04」「待产品经理确认」；:31/:42/:86 顶栏仍称「W 标+WAMX 字标+中文副标」（v2.2 后仅 W）；:109「字体系统栈」（已 Inter）；:118「Logo 等待新方案」（已交付）；:43「替代全部原生 confirm」漏 prompt；:13「可并入 web/static/style.css」正是重复来源 | DESIGN.md v2.2/108/169；交接文档 | 更新状态为「已定稿 v2.4/已落地」；顶栏改「仅 W 标」；字体改「Inter 本地 + 系统中文回退」；删「等待 Logo」；confirm 处补 prompt；:13 改为「单一来源 + 同步脚本」 | P2 |
| C-43 | `docs/设计交接-给UI设计师.md:40,46,77`；`docs/给UI设计师-第二轮.md:27,34,36` | 历史文档过时：前者「朴素深色工具风」「主色/强调色/功能色」「深色主题优先」；后者「Logo 占位」「危险操作红色确认按钮」「红色错误态」——与 v2.4「不用红色」冲突，若被新会话当输入会做错方向（文件已被交接文档标为「历史」，但正文无醒目提示） | DESIGN.md:344（不用红色）、:32 | 两文顶部各加一行「⚠️ 历史文档，内容已被 DESIGN.md v2.4 取代，仅供追溯」，正文不改（或把红色表述改「墨色实心+斜纹」） | P3 |
| C-44 | `.dsh/skills/design-system/SKILL.md:20` | 技能第 2 条「红=破坏，蓝=链接/聚焦，绿/橙/紫=状态」已过时；交接文档:49 有提醒但技能文件本身仍会误导 | DESIGN.md:32、:104 | 建议技术负责人在技能文件里加「本项目已全黑白灰，见 DESIGN.md v2.4」一行（本审计不改技能） | P3 |

### 3.9 工程 / 响应式 / 其他

| 编号 | 文件:行 | 现象 | 依据条款 | 建议修改 | 严重度 |
|---|---|---|---|---|---|
| C-45 | `web/static/style.css:764,774,788,799,816` | 应用段无任何 `@media`（全文 0 条）；固定 490/380/340/244px 列宽，1024 最小宽能否不错位**未经动态验证** | DESIGN.md:173（1024 最小可用）、DoD:370（1366/1024 无错位） | 用 Playwright 在 1366×768/1024×768 各截三页 + 7 弹窗；如需再补 `@media (max-width:1200px)` | P3（静态不可判定） |
| C-46 | `web/static/style.css:177,885,892`；`design-tokens.css:152,156–157,348–349`；`app.js:26,174` | 重复/死代码：`.brand .logo` 在 177 与 892 同值重复；885 `.side-ind` 覆盖 tokens:721；tokens 中 `.brand .word/.sub`、`.popcheck`、`.badge.pulse` web 未用；`.layout` 魔法 110px；JS sideInd 魔法 8/0 | DESIGN.md:368（单一来源精神） | token 拆分时顺手删除重复覆盖/死类；魔法数注释或改 token | P3 |
| C-47 | `web/index.html:3–5` | 缺 `<meta name="color-scheme" content="light dark">`：深色主题下原生表单控件/滚动条可能先按浅色渲染闪白 | DESIGN.md:227（避免闪白精神）、:60 主题机制 | 在 `<head>` 加该 meta（与 theme.js 配合） | P3 |
| C-48 | `web/static/style.css:865,881`；`web/index.html:666` | 布局用 `min(76vw,560px)`、`min(220px,40%)`、`min(420px,94vw)` 等零散魔法宽度（与 tokens 弹窗 940/540/1120 制度不统一，小弹窗 420 不在 DESIGN 的档位） | DESIGN.md:175（弹窗宽 940/小 540/大 1120） | 统一为 `--modal-w-sm/md/lg` token；确认弹窗走 small 档 | P3 |

---

## 4. 专项结果（审计项 2–9 原始扫描）

### 4.1 裸值 / 色相 / emoji（审计项 2）

**web/static/style.css 应用段（759–901，143 行）**：

| 指标 | 结果 |
|---|---|
| `var(--…)` | 51 处（并非全裸值） |
| 裸 `#hex` | 2 处：`:774` `.video-box{background:#000}`、`:814` `.video-area{background:#000}` |
| 裸 `rgba()` | 0 处（应用段） |
| 裸 px | **83 处 / 29 种值**：1(×10)、2(×2)、3、4(×2)、5、6、8(×7)、9、10(×11)、11(×2)、12(×9)、13(×2)、14(×4)、16(×5)、20(×5)、24(×3)、26(×2)、110、120、200、220(×2)、244、280、300(×2)、340、380(×2)、420、490、560 |
| 裸 ms | 0 处（应用段用 `var(--t-*)`） |
| 色相 | **0 处**（web 全部黑白灰；`--red` 等变量值为 #1d1d1f/#f5f5f7） |
| 真 emoji | **0 个** |

**web/index.html**：34 处内联 `style`（行号见 C-04 表），其中裸 px 多为一次性布局，另有 `color:var(--red)`（461/502）、`color:var(--accent)`（599）等 token 引用。
**web/static/app.js**：4 处裸值（`#ececf0`、`#a1a1a6` 在 PLACEHOLDER，`8px/0px` 在 sideIndStyle）。
**design/*.html（只读）**：见 C-38；唯一色相 `|06:146|#b26500|`。02/03/04 的 `#3a3a40` 系列是**演示缩略图 SVG 调色板**（灰阶，非 token 值）；05 `#f7f7f9/#777`、01 `#eee` 为非 token 灰。
**结论**：色相与 emoji 两条硬约束在 web 代码中**已达标**；剩下的问题是「文字符号当图标」（C-33）与裸尺寸（C-03/04/05）。

### 4.2 原生对话框与「输入弹窗」最小实现要点（审计项 3）

- 数量：`prompt()` **3**（app.js:293 新建文件夹、352 新建框架、385 重命名槽位）；`confirm()` **0**；`alert()` **0**。
- 现有可复用件：`index.html:665–684` 的 `.modal/.modal-box.small/.confirm-body/.confirm-icon/.confirm-title/.confirm-msg/.modal-foot`；`style.css:598–607`（`.confirm-*`）、`:262–273`（`.input/.err`）。
- 最小实现（不用构建、Vue3 全局版）：
  1. `data` 加 `inputDlg:{open:false,title:"",label:"",value:"",placeholder:"",okText:"确认",resolve:null}`；方法 `askInput({title,label,value,placeholder,okText})` 返回 Promise（复用 `askConfirm` 模式，app.js:326–333）。
  2. 模板：`<div class="modal" v-if="inputDlg.open" @click.self="inputClose(false)" @keydown.esc.stop="inputClose(false)">` → `.modal-box.small` → `.modal-head h2` → `.modal-body`（`.confirm-body` 布局 + `<input class="input w100" ref="inputEl" v-model="inputDlg.value" @keydown.enter="inputClose(true)">`）→ `.modal-foot`（取消 `.btn-ghost` / 确认 `.btn-primary`，`:disabled="!inputDlg.value.trim()"`）。
  3. 行为：`askInput` 打开后 `$nextTick` 聚焦并全选；Enter=确认、Esc=取消、遮罩=取消（输入类非不可逆操作，可按规范走 Esc/遮罩）；空值禁用确认；命名冲突/超长由接口返回错误后用 `.input.err` + `.note` 行内提示，不再用 toast。
  4. 焦点锁：打开时记录 `document.activeElement`，Tab 仅在 `.modal-box` 内可聚焦元素间循环，关闭还原。
  5. 替换 3 处：`addFolder()`、`fwCreate()`、`fwRenameSlot(s)` 改为 `const name = await this.askInput({title:"新建文件夹", label:"名称", okText:"创建"})`；其余逻辑不变。另：`fwAddSlot` 目前直接建「新槽位」（app.js:373）可顺手改成同样弹窗或行内重命名，与双击重命名统一。

### 4.3 无障碍矩阵（审计项 4）

| 检查项 | 结果 | 证据 |
|---|---|---|
| `<html lang="zh-CN">` | ✅ 有 | index.html:2 |
| `.btn-icon` aria-label 覆盖 | ❌ 静态 0/2；含 theme.js 注入共 1/3 | index.html:563,639；theme.js:21 |
| 弹窗 Esc 关闭 | ❌ 0/7（app.js 无 keydown） | app.js 全文 |
| 弹窗遮罩关闭 | ⚠️ 7/7（含确认弹窗，与「确认类除外」相反） | index.html:455,516,537,559,607,635,665 |
| 弹窗焦点锁/焦点转移 | ❌ 0/7 | app.js 全文 |
| `role="dialog"`/`aria-modal` | ❌ 0/7 | index.html |
| `aria-busy`（加载区） | ❌ 0 | index.html:128 骨架屏无属性 |
| `aria-live`/`role="status"`（Toast） | ❌ 0 | index.html:686 |
| `role="alert"`（错误横幅） | ❌ 0 | index.html:123 |
| 星级 role/aria-label | ❌ 无（5 个 span） | index.html:477 |
| `:focus-visible` 被覆盖 | ⚠️ 3 处 `outline:none` 覆盖全局规则 | style.css:139 vs 265/321/796 |
| 键盘可达 | ❌ 28 个非 button 可点击模板无键盘支持 | index.html（C-12 行号） |
| 选中态语义 | ❌ 无 aria-pressed/selected/current | index.html（C-13 行号） |
| 图片 alt（内容图） | ⚠️ 缩略图无 alt；logo 有 alt | index.html:16,144 等 |
| 命中区 ≥34×34 | ⚠️ `.mini` 22×22、`.slot-row .del` 22×22、`.crm` 20×20、`.star` 每星约 20px 命中，低于桌面 34 门槛 | DESIGN.md:360；design-tokens.css:452,419,699,744 |

### 4.4 动效清单（审计项 5）

| # | keyframes | 定义行 | 使用点 | 时长/曲线 | 是否 reduced-motion 降级 |
|---|---|---|---|---|---|
| 1 | fadeSlideIn | 151 | `.anim-in`(152，卡片 v-for index:141)、`.page-fade`(153×3 页) | `--t-base` 240ms | ❌ |
| 2 | starPop | 154 | `.star-pop`(155，app.js:211–214) | 200ms ease | ❌ |
| 3 | popCheck | 156 | `.popcheck`(157) — web 未使用 | 320ms | — |
| 4 | shimmer | 158 | `.skeleton`(161，素材库加载 index:129) | 1.2s linear infinite | ❌ |
| 5 | spin | 257 | `.btn .spinner`(255)、`.spin-svg`(818，任务进行中 index:404) | .7s / 1.2s linear infinite | ❌ |
| 6 | pulse | 349 | `.badge.pulse .dot`(348) — web 未使用 | 1.2s infinite | — |
| 7 | flow | 510 | `.progress.running .fill`(509) | 1.4s linear infinite | ❌ |
| 8 | modalIn | 579 | `.modal`(583) **和** `.modal-box`(588) | `--t-base` 240ms | ❌ |
| 9 | toastIn | 640 | `.toast`(646) | `--t-base` | ❌ |
| — | 过渡（非 keyframes） | — | 全站 `transition`（buttons/cards/side-ind/progress…），其中 `width`(tokens:508)、`top/height`(tokens:721)、`all`(style.css:801) | 160/240ms | ❌ |

**prefers-reduced-motion**：`web/` **0 处**；`design/` 仅 `06-启动动画.html:148`（设计样张）。DESIGN.md:227/362 与 DoD:370 要求全局降级 → **P1**（C-19）。

### 4.5 状态矩阵（审计项 6）

| 页面/区域 | 默认 | loading | error | empty | 说明 |
|---|---|---|---|---|---|
| 素材库卡片墙 | ✅ | ✅ 骨架屏（index:128） | ✅ error-banner+重试（123） | ✅ 两种空态+清筛选出口（131–139） | 最完整 |
| 素材详情弹窗 | ✅ | ⚠️ 仅拆条按钮 spinner（497–500） | ⚠️ 拆条失败一行字（502） | — | 保存评分/标签/移动无 loading |
| 框架编辑器 | ✅ | ❌ 无 | ❌ 无（fwLoad 无 catch，静默空白） | ✅ 槽位/候选/框架空态（214/251/271） | C-24 |
| 出片任务 | ✅ | ❌ 无（仅轮询静默刷新） | ❌ 无（首屏 await 无 catch） | ✅ 队列/结果空态（430/448） | C-24 |
| 扫描/标签/选材/规则弹窗 | ✅ | ⚠️ 选材无 loading（pickerLoad 无 catch） | ⚠️ 选材空态有、接口错静默 | ✅ 部分 | — |
| 按钮 loading/disabled | — | 1/58 有 spinner；7 处 :disabled | — | — | C-25 |
| 错误文案 Voice | — | — | 约 19 处透传 `e.message`，无「为什么/怎么办」；3 处 ASCII 冒号；1 处正常空结果当 err（534） | — | C-26 |

### 4.6 文案清单（审计项 7）

| 类型 | 命中 | 行 | 处理 |
|---|---|---|---|
| 禁用词「位置」 | 1 | index:472 | → 路径 |
| 禁用词「视频」 | 4 | index:55,138,502,520 | → 素材/成片 |
| 非固定术语「成品」 | 2 | index:410,448 | → 成片 |
| 「请」 | 1 | index:310 | 删 |
| 感叹号 | 0 | — | 达标 |
| ASCII 冒号 | 3 | app.js:274,282,290 | → 「：」 |
| 非动词开头按钮 | 4 | index:75「标签」、232「规则」、427「文件夹」、551「添加」 | 改动词短语 |
| 同动作不同名 | 2 组 | 出片/渲染（index:388,283 vs app.js:591）；文件夹/打开文件夹（427 vs 24,289） | 统一 |
| 文字符号图标 | 5 类 | ＋ − ✕ ‹ › | → 内联 SVG |
| 状态文案缺失 | 1 | 任务行（index:401–417） | 补失败/出片中/已出片 |

### 4.7 离线与字体（审计项 8）

- **外链**：web/ 与 design/ **0 个会发起网络请求的外链**。`greps` 命中的仅：vue.global.prod.js 内 2 条 `https://vuejs.org/error-reference` 字符串（错误提示拼接，不请求）；SVG `xmlns="http://www.w3.org/2000/svg"`（命名空间，不请求）。✅
- **远程字体/CDN/@import**：0。✅
- **Inter**：`web/static/vendor/fonts/` 4 个 woff2（400/500/600/700，约 24KB/个）与 `style.css:828–831` 4 条 `@font-face` 一一对应；`--font-ui/--font-num` 在 833–836 含 Inter。✅（但 tokens 侧缺 Inter → C-02；路径绝对 → C-37）
- **design-tokens.css 字体偏差**：与 DESIGN.md:169 一致，仍是系统栈；拆分方案里在 tokens 中统一（§2.3 步骤 1）。

### 4.8 版本一致性明细（审计项 9）

| 文件 | 位置 | 现状 | 应为 |
|---|---|---|---|
| DESIGN.md | :383 变更表 | 最新 **v2.4**；:380 v2.1 与 :381 v2.2/:177 相反 | v2.1 标注「已被 v2.2 取代」；header（:1–12）补「当前版本 v2.4」 |
| 交接文档 | :10（开场语）、:37（事实源表）、:117（文件索引） | **v2.3** | v2.4 |
| 交接文档 | :80（§6 已知差异 1）vs :141（§10.1） | 「顶栏品牌需二选一，建议 W 标+字标」 **↔** 「已定：仅 W 标」 | 删/改写 §6.1，只保留 v2.2 决定 |
| 交接文档 | :77 | 「原生 confirm 0 处、emoji 0 处」 | 补「prompt 3 处待替换」 |
| 交接文档 | :155–156（决策日志） | 停在「v2.0–2.1 / 21:55 同步 v6」 | 补 v2.2（仅 W/双主题 web 接入）、v2.3（a/b/c 组身份）、v2.4（重新拆条确认） |
| 交接文档 | :89（§7.2） | 「新值先入 design-tokens.css，再同步 style.css」 | 改「跑 `tools/sync_tokens.sh` 同步副本」 |
| README.md | 见 C-41 | 标题 qcmix、M2.5 liqun、✂️、两个目录结构、里程碑 vs 进度矛盾、模板化、±3~5% vs ±2~4% | 按 C-41 逐条改 |
| design/README.md | 见 C-42 | 2026-12-04/待确认、顶栏字标、系统字体、Logo 等待、可并入 style.css | 按 C-42 改 |
| docs 历史两篇 | 见 C-43 | 深色优先/功能色/红色确认按钮 | 顶部加「历史文档」横幅；红色表述改墨色+斜纹（或仅标注） |
| .dsh 技能 | SKILL.md:20 | 蓝红绿规则 | 建议加项目例外说明（C-44） |

---

## 5. 可直接执行的最小改动清单（按优先级）

> 每项 = 文件:行 → 操作 → 验收。全部为「不引入构建、不动后端（除注明外）」的最小改动。

### 批 0：文档止血（约 30 分钟，先做，避免新会话被误导）
1. `docs/交接-新会话-2026-12-05.md:10,37,117`：`v2.3` → `v2.4`（3 处）。
2. 同文件 `:80`：删除 §6「已知差异 1 顶栏品牌」条目，或改写为「已定：产品顶栏仅 W 标（v2.2）；01–05 样张保留字标仅为设计稿展示」；`:141` 保留。
3. 同文件 `:77`：追加「（prompt() 3 处待替换为应用内输入弹窗）」；`:155–156` 补 v2.2/v2.3/v2.4 决策行；`:89` 同步方式改为 `tools/sync_tokens.sh`。
4. `DESIGN.md:368`：Governance 改写（见 §2.3 第 6 步）；`:380` 加「（已被 v2.2 取代）」；`:110`「10 档」→「8 档 + 数字档」；`:225` 补「loading/脉冲/骨架屏为例外」并核对 7 处；`:383` v2.4 描述保留但补「3 处 prompt 待替换」或等代码改完再回写。
5. `README.md`：按 C-41：标题 WAMX、删 liqun/✂️、合并目录结构、里程碑对齐、模板化→按框架批量生成、± 统一 2~4%。
6. `design/README.md`：按 C-42 更新 5 处（状态/顶栏/字体/Logo/同步方式）。
7. `docs/设计交接-给UI设计师.md` 与 `docs/给UI设计师-第二轮.md`：各加一行历史横幅；后者 `:34,36` 的「红色」改「墨色实心+斜纹」。
8. `.dsh/skills/design-system/SKILL.md:20`：建议加「本项目全黑白灰，以 DESIGN.md v2.4 为准」例外句（属技能文件，需技术确认后改）。

### 批 1：token 单源（半天，见 §2.3）
9. `design/design-tokens.css:83–84`：字体栈加 `"Inter"`。
10. 新建 `tools/sync_tokens.sh`（`cp design/design-tokens.css web/static/tokens.css` + `cp design/theme.js web/static/theme.js` + `cmp`），执行生成副本。
11. `web/index.html:9` 前：加 `<link rel="stylesheet" href="/static/tokens.css"/>`。
12. `web/static/style.css`：删 1–758；`@font-face` 移至顶部并改相对路径；删 `:root{--font-*}` 覆盖块（833–836）。
13. 验收：`cmp design/design-tokens.css web/static/tokens.css`、`grep -n ':root' web/static/style.css`（空）、Playwright 浅/深三页截图与拆分前一致。

### 批 2：原生弹窗 + 无障碍 + 动效（1–1.5 天）
14. **输入弹窗**：`app.js` 加 `askInput` + 模板（§4.2）；替换 `:293/:352/:385` 三处 prompt。
15. **弹窗 a11y**：7 个 `.modal` 加 `role="dialog" aria-modal="true" aria-labelledby`；`app.js` 加 Esc 全局监听、焦点锁、焦点还原（§4.3）；确认弹窗（index:665）去掉 `@click.self`（按规范确认类不响应遮罩/Esc；若产品认为应可 Esc 取消，则同步改 DESIGN.md:266 并加 Esc）。
16. **aria 补齐**：`index.html:563,639` 加 `aria-label="关闭"`；85/97/210/247 加 aria-label；星级（477）加 `role="img" :aria-label`；选择类控件加 `aria-pressed`；错误横幅 `role="alert"`；加载容器 `aria-busy`；Toast `role="status" aria-live="polite"`（index:686）；输入框加 aria-label。
17. **键盘可达**：28 个可点击模板能换 `<button>` 的全换；不能换的加 `role="button" tabindex="0" @keydown.enter/space`（C-12 行号清单）；`<a href="javascript:void(0)">`（136/237）改按钮。
18. **焦点环**：`style.css:265,321,796` 的 `outline:none` 删除或改 `outline:2px solid var(--focus-ring); outline-offset:2px`。
19. **reduced-motion**：`style.css` 末尾加全局降级块（§4.4），骨架屏/旋转/进度流动静止。
20. **动效修正**：删卡片 `anim-in`（index:141）；`.side-ind` 改 transform；`.fw-row` 显式属性；`.modal` 遮罩只做 opacity、内容保留缩放（C-20/21/22）。

### 批 3：状态 / 错误 / 文案 / 裸值（1–1.5 天）
21. **三页状态机**：框架/任务页补 loading 骨架 + error-banner + 重试；`loadFolders/loadTags/fwLoad/taskOpen/taskLoadFws` 加 try/catch（C-24）。
22. **按钮 loading/disabled**：导入、扫描、重扫、出片、删框架/槽位/候选批量、规则保存/拉取 → 请求期 `:disabled` + `.spinner` + `aria-busy`（C-25）。
23. **错误文案**：`showError(action, e)` 统一映射中文「发生了什么+为什么+怎么办」；3 处 ASCII 冒号改全角；`"没有命中规则的新素材"` 改 info/empty（C-26）。
24. **任务状态文案**：任务行加「排队中/出片中/已出片/失败/已取消」文字徽标 + 失败原因（C-27）。
25. **术语/按钮**：位置→路径；视频→素材/成片；成品→成片；删「请」；标签→管理标签；规则→编辑规则；文件夹→打开文件夹；添加→添加标签；开始渲染→开始出片；⚠ 文件失效统一（C-30/31/32/34）。
26. **文字图标换 SVG**：＋/−/✕/‹›（C-33），配 aria-label；★/⚠ 保留并补语义。
27. **裸值收敛**：`design-tokens.css` 新增布局 token（`--w-sidebar/--w-detail/--w-fw-list/--w-task-col` 等）并替换 style.css:764/765/776/788/799 等；index.html 34 处内联 style 收敛成类（C-03/04）；app.js PLACEHOLDER 色值改模板内联 SVG（C-05）。
28. **对比度**：`--text-3` 仅装饰；`.empty .d`、`.dl label`、侧栏标题、统计标签、元信息改 `--text-2`；11px text-2 升 12px（C-06）。

### 批 4：回归验收（半天）
29. Playwright：3 页 + 7 弹窗 × 浅/深 × 1366/1024 截图；键盘 Tab 走通全部弹窗与主要动作；`prefers-reduced-motion` 模拟（Playwright `reducedMotion: "reduce"`）确认无动画残留；对比度抽查（design.md lint 需网络，可选）。
30. 设计样张只读问题（C-38）：06 `#b26500`、01–05 reduced-motion、非 token 灰阶 —— 由设计侧在下一轮处理，技术侧不直接改 design 样张（除 token 收敛带来的同步）。

---

## 6. 最关键的 8 条（给决策层）

1. **C-01 token 双源**：`style.css:1–758` 与 `design-tokens.css` 逐字节重复（整段 758 行，不只是 `:root`）；已发生一次真实漂移（Inter）。→ 执行 §2 方案 A（副本 + `tools/sync_tokens.sh` + `index.html` 先引 tokens + style.css 只留应用段）。
2. **C-02 字体偏差**：`design-tokens.css:83–84` 是系统栈、`web/static/style.css:833–836` 才补 Inter（DESIGN.md:169 自认 P1）。→ Inter 写进 tokens，删 web `:root` 覆盖，只留 `@font-face`。
3. **C-09 原生 prompt() 3 处**（app.js:293/352/385）：与「全部应用内弹窗」的自述（DESIGN.md:383）冲突。→ 应用内输入弹窗（§4.2），Esc/遮罩/Enter/焦点锁齐全。
4. **C-10 弹窗无障碍四缺**：7 个 `.modal` 无 `role/aria-modal`、Esc 0/7、焦点锁 0/7、焦点转移 0/7；确认弹窗反而可遮罩关闭（规范「确认类除外」）。→ 统一修复（§4.3）。
5. **C-19 prefers-reduced-motion 零覆盖**：web 端 0 条 media query，9 个 keyframes/12 处动画含 4 个无限循环；DoD 明确要求。→ 全局降级块（§4.4）。
6. **C-11/C-15/C-12 语义缺失**：`.btn-icon` aria-label 0/2；星级无 `role="img"`；28 个非 button 可点击模板无 role/tabindex/键盘。→ 按 §4.3 补，图标按钮与星级优先。
7. **C-24 状态三态不齐 + 静默失败**：框架/任务页无 loading/error；`loadFolders/loadTags/fwLoad/taskOpen/taskLoadFws` 无 catch。→ 三页统一 loading/error/empty + 所有首屏 await 加 catch。
8. **C-39 交接文档自相矛盾**：§6.1 要「W 标+字标二选一」 vs §10.1「已定仅 W 标」+ DESIGN v2.2；且 3 处版本写 v2.3（实际 v2.4）、决策日志停在 v2.0–2.1。→ 批 0 立即改，否则新会话会把顶栏改错。

> 附加（同优先级的文案债）：**C-30/C-31/C-32**「位置/视频/成品/请」「出片 vs 渲染」「标签/规则/文件夹」——DESIGN.md:249–252 的明文禁令，改文案即可，成本低。

---

## 7. 通过项（无需改动，保留以防回退）

- ✅ `<html lang="zh-CN">`（index.html:2）；theme.js 在 `<head>` 先执行防闪白（index.html:8）；主题按钮由 theme.js 注入且带 `aria-label`（theme.js:20–23）。
- ✅ 完全离线：web/ 与 design/ 无网络请求外链；Inter 4 个 woff2 本地；Vue 本地全局版。
- ✅ 黑白灰：web 代码 0 色相、0 真 emoji；语义状态已用填充/描边/虚线 + 文字编码（`a/b/c` 三重编码落地）。
- ✅ 素材库页状态最完整：骨架屏 + 错误横幅 + 重试 + 双空态 + 清筛选出口。
- ✅ 应用段以 token 为主（51 处 `var(--…)`）；`tnum` 数字对齐、`text-wrap: pretty/balance` 排版精修已落地（style.css:839–850）。
- ✅ 图标体系整体合规：内联 SVG、24 视框、1.8 描边、currentColor（抽查 index.html:25,41,60,64,86,98,203,211 等）。
- ✅ design/06 启动动画已实现 reduced-motion 降级（design/06:148–155）。
- ✅ 资产引用完整：favicon/logo/vendor/fonts 路径对应文件全部存在。

---

## 附录 A：证据命令与输出摘要

```bash
# 1) token 双源：1–758 逐字节相同
cmp <(sed -n '1,758p' design/design-tokens.css) <(sed -n '1,758p' web/static/style.css)
# => （无输出，完全一致）

# 2) 主题脚本两份相同
diff design/theme.js web/static/theme.js   # => 无输出

# 3) 原生对话框
grep -nE '\b(prompt|confirm|alert)\s*\(' web/static/app.js
# => 293 / 352 / 385 三处 prompt；confirm/alert 0

# 4) emoji / 色相（python 扫描 Unicode + hex）
# => web 真 emoji 0；design/06:146 #b26500 为唯一色相
#    文字符号：index.html ★⚠✕ ＋−‹›（★/⚠ 规范内，＋−✕‹› 见 C-33）

# 5) 动效 / reduced-motion
grep -c '@keyframes' web/static/style.css            # 9
grep -c 'animation:' web/static/style.css            # 12
grep -rc 'prefers-reduced-motion' web/static/style.css # 0

# 6) 无障碍静态统计
grep -oE 'aria-[a-z]+=' web/index.html | wc -l       # 0
grep -oE 'role=' web/index.html | wc -l              # 0
grep -c '<div class="modal"' web/index.html          # 7
grep -o 'class="btn btn-icon"' web/index.html | wc -l # 2（均无 aria-label）

# 7) 外链
grep -rnoE 'https?://[^"'"'"' )<>]+' web design | grep -v 'w3.org/2000/svg'
# => 仅 vue.global.prod.js 内 2 处 vuejs.org 错误提示字符串（不请求）

# 8) 应用段裸值
# => 83 处 px / 29 种值；#000 ×2；rgba ×0；var(--) ×51
```

**未做（静态审计边界）**：未启动 8765 服务、未截图、未实测 1024/1366 布局、未实测键盘与 reduced-motion（这些列入批 4 回归）；对比度引用 DESIGN.md:91–104 实测值而非现场测量。

## 附录 B：design/*.html 只读扫描明细

| 文件 | 行数 | 非 token hex | 色相 | reduced-motion | 备注 |
|---|---|---|---|---|---|
| 01-全局视觉规范.html | 399 | `#eee` (:79) | 无 | ❌ | 色卡用 #hex 展示 token，属说明性可接受 |
| 02-框架编辑器.html | 328 | `#3a3a40` 等 12 个（:140–141） | 无 | ❌ | 演示缩略图 SVG 灰阶调色板 |
| 03-任务面板.html | 436 | 同上（:209） | 无 | ❌ | 同上；另有 ✓/✗ 文字符号 |
| 04-素材库.html | 451 | 同上（:250） | 无 | ❌ | 同上 |
| 05-品牌标识.html | 197 | `#f7f7f9`(:31)、`#777`(:152) | 无 | ❌ | 展示性近白/灰 |
| 06-启动动画.html | 307 | — | **`#b26500`(:146，演示控制条 warn tag)** | ✅（:148–155） | 唯一色相，仅演示控制条 |
| design-tokens.css | 758 | 黑白灰（值定义处） | 无 | — | 缺 Inter（C-02） |
| design/theme.js | 57 | — | — | — | 与 web/static/theme.js 相同 |

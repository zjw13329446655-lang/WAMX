# WAMX 全量规范走查（只读审计 · 2026-12-08）

- **基线**：真实应用 `web/`（Vue3 全局版，无构建），文档 **v4.33 ↔ 设计系统 v8.6**；含 v4.33 任务页配置列修复。
- **范围**：素材库 / 框架库 / 任务后台三页 × 浅/深主题 × 1366 / 1024；空 / 加载 / 错误三态；多选、详情、确认、设置、换片方式、队列/结果、导航两形态。
- **方法**：① 静态扫描（CSS/HTML/JS 计数与规则匹配）；② Playwright 实测（像素采样 + 计算样式做对比度、Tab/焦点、弹窗 a11y、状态注入、`prefers-reduced-motion` / `prefers-reduced-transparency` 模拟）。
- **本轮不改任何界面代码**，只出报告。
- **结论**：**P1 × 4、P2 × 7、P3 × 8**；文档口径 drift 1 处。最优先三件：批量删除二次确认的「取消」语义、导入文件的键盘可达性、`accent-bg` 上 12px 次级文字的系统性对比度。

---

## 一、通过项（已实测/已核对）

| 项 | 证据 |
|---|---|
| token 单源同步 | `bash tools/sync_tokens.sh` + `cmp` 通过；`theme.js` 一致 |
| 三页无横向滚动 | 1366 / 1024 下 `scrollWidth === innerWidth`（三页、双主题） |
| 网格列数 | 1366 展开 4 列；1024 展开 3 列；1366 收起 5 列 × 234px；均按规范 |
| 导航两形态 | 左轨 / dock 切换正常；dock 下筛选栏收起、标题浮片出现 |
| 空态 | 素材库「没有符合条件的素材」+「清空全部筛选」唯一出口；框架库无框架/无槽位；任务队列「当前筛选下没有任务」+「查看全部任务」 |
| 加载态 | `.loading-grid` 12 张骨架、`aria-busy="true"`；开屏就绪门控生效（数据未就位时停在「正在准备本地资源库…」） |
| 错误态（素材库/框架库） | `.error-banner` `role="alert"` + 「重试」；文案问题见 P2-2 |
| 弹窗 a11y | 详情/扫描/标签/选材/规则/任务预览/确认/输入/批量标签全部 `role=dialog` + `aria-modal` + `aria-labelledby`；详情实测焦点入内、锁 body、Esc 关闭、焦点回卡片 |
| 不可逆确认 | 确认弹窗不响应 Esc / 遮罩；Esc 被显式拦截（`app.js:1166-1169`） |
| 焦点与键盘顺序 | Tab 顺序 = 视觉顺序（轨 → 筛选栏 → 页头 → 内容 → 弹窗）；`:focus-visible` 2px + 深轨绿光可见 |
| 设置浮层 | `role=dialog` + `aria-labelledby`；打开移焦到第一个控件、Esc 关闭、焦点回「更多」 |
| 多选 | `body.select-mode`、卡片 `aria-pressed`、Esc 退出、底部批量条 840×46 不溢出 |
| reduced-motion | 模拟系统偏好：骨架 `animation-name: none`、卡片 `transition-duration: 0.01ms`、卡片入场 `animation: none` |
| reduced-transparency | 模拟系统偏好：筛选栏/浮片/纸面回退实底、`backdrop-filter: none` |
| 对比度（通过项） | 正文 text-1/白 15.46、深色 18.15；黑卡主文字 17.43、次级 6.43；品牌绿 + 墨字 13.28；玻璃筛选栏 text-1 16.13 / text-2 4.86 |
| 图标与离线 | 89 个内联 SVG 全为 24 视框；无 emoji（仅 ★/⚠ 文字符并带 aria）；无外链、字体本地、无原生 `confirm/prompt` |
| 文案术语 | 无「视频/作品/成品/模板/位置」；无感叹号；失败行有文字状态徽标 |

---

## 二、P1（建议优先修）

### P1-1 批量删除：第二次确认点「取消」仍会删记录（数据风险）

- **现状**：`batchDelete()` 的第二步 `askConfirm({ title:'同时删除硬盘文件？', message:'「只删记录」保留文件；「连文件一起删」不可撤销。', cancelText:'只删记录', okText:'连文件一起删' })`（`web/static/app.js:666`）。
- **问题**：`askConfirm` 不接收 `cancelText`（`app.js:1107`），弹窗「取消」按钮写死「取消」（`web/index.html:1050`）；点「取消」返回 `false` → 代码**继续执行** `DELETE …?remove_file=false`（`app.js:668-670`）。于是「取消」实际等于「只删记录」。
- **后果**：用户以为中止，记录（含标签/评分）仍被删除；第二步弹窗没有真正的中止出口（Esc 被拦截、遮罩不关闭）。
- **证据**：`work/ui-shots/audit-2026-12-08/confirm.png`（第一步弹窗，正文为空，见 P1-2）。
- **建议**：把第二步改成三选一（只删记录 / 连文件一起删 / 返回）或让「取消」真正 return；按钮文案与行为必须一致。

### P1-2 批量确认弹窗的说明文字丢失（`message` vs `msg`）

- **现状**：`askConfirm({ msg = "" })` 读 `msg`（`app.js:1107`），但三处批量操作传的是 `message`（`app.js:654 / 664 / 666`）。
- **后果**：确认框只剩标题与按钮——「硬盘文件保留」「连文件一起删不可撤销」等关键后果说明**全部不显示**（截图为空正文）。
- **建议**：统一字段（`msg`）并把后果说明恢复；确认弹窗必须有「对象 + 后果」正文。

### P1-3「导入文件」主操作键盘不可达

- **现状**：`<label class="btn btn-primary">` 包一个 `hidden` 的 `<input type="file">`（`web/index.html:342-350`），label 无 `tabindex` / `role`，实测 `focusable: false`。
- **后果**：Tab 序列从「扫描文件夹」直接跳到「多选」，键盘用户无法触发导入（本页唯一主操作）。
- **证据**：实测 Tab 序列（见 §六）；同页其余 8 个工具项均可 Tab。
- **建议**：改为 `<button>` 触发 `input.click()`；或 label 加 `tabindex="0" role="button"` + Enter/Space，并保留焦点环。

### P1-4 12px 次级文字压在 `accent-bg` 上：4.45 / 嵌套 3.91（系统性）

- **实测**：`--text-2 #6e6e73` / `accent-bg`（`rgba(0,0,0,.06)` 叠白 ≈ `#f0f0f0`）= **4.45**；双层 accent-bg（`#e2e2e2`）= **3.91**。两者均低于 12px 正文 4.5 门槛；DESIGN 对比度表本身已把「text-2 / surface-muted 4.30」列为禁止 12px。
- **命中位置**（全部 12px）：
  - 筛选栏选中/`lit` 行计数 `.n`（`design/design-tokens.css:1042`）→ 实测 4.37；
  - 页头分段控件未选中项（`.seg button`，`tokens:754-758`）→ 4.45，「成片/片段」常显；
  - 选中换片卡说明 `.swap-card.on .sc-desc`（`tokens:772-783`）→ 4.44；
  - 任务「当前组」信息条 `.info-strip` 及其内未选中 a/b/c chip（`tokens:974-976`）→ 4.44 / 实测 3.89；
  - 任务行选中/悬停元信息与进度文字（`tokens:813`）→ 4.45。
- **建议**：凡 accent-bg 上的 12px 信息文字改用 `--text-1`；或把 `--accent-bg` 调浅到 ≥4.5（需改 token 并复测全部面）。

---

## 三、P2

### P2-1 任务页加载失败被静默成「空态」（错误态不可达）

- **复现**：拦截 `GET /api/tasks?limit=30` 返回 500 → 任务页不出现错误横幅、无提示，队列区显示「还没有任务。左侧配置好后点右上角「开始出片」。去选框架」。
- **根因**：`taskOpen()` 以 `taskLoadList(true)` **静默**调用（`app.js:1440`），而 `taskLoadList` 自己 `catch` 后不抛出（`app.js:1531`）；`taskError` 只有在 `taskLoadFws()` 抛错时才会被赋值。因此**任务列表**的加载失败没有任何可见错误态，`web/index.html` 的任务错误横幅对「列表失败」是死路径。
- **影响**：违反「三页空/加载/错误三态齐全」；同时侧栏计数与黑卡显示 0/0/0，用户会把「加载失败」误读为「任务被清空」，且没有重试入口。
- **证据**：`work/ui-shots/audit-2026-12-08/error-task-queue.png`（无横幅）对比 `error-fw.png`（有横幅）。
- **建议**：列表加载失败时设 `taskError` 并渲染横幅/重试；空态只在请求成功且结果为空时出现。

### P2-2 错误文案透出英文后端原文，不符合 Voice

- **现状**：素材库「加载失败：database is locked」、框架库「加载失败：internal error」（注入 500 实测）。
- **根因**：`errText()` 只映射网络/404/401，其余 `return raw`（`app.js:1178-1186`）。
- **建议**：兜底改成中文「无法读取本地资源库：数据库被占用或服务异常。重试；仍失败请关闭其他窗口后重启应用。」；原始错误只进日志。

### P2-3 筛选栏当前项 / 任务行选中态无 `aria-pressed` / `aria-current`

- **现状**：`.side-item` 由 `v-clickable` 得到 `role="button" tabindex="0"`，但没有 `aria-pressed`/`aria-current`（`web/index.html:151-198`）；全页 `aria-current` 只有轨内 `page`。任务行 `.task-row.on` 同样未上报（`index.html:657`）。
- **影响**：读屏无法感知「当前筛选/当前任务」；DESIGN 要求当前筛选行用 `aria-current` 或 `aria-pressed`。
- **建议**：侧栏补 `aria-pressed`（多维筛选）或 `aria-current="true"`；任务行补 `aria-selected`（改 listbox 语义）或 `aria-pressed`。

### P2-4 单卡/详情原地重命名输入框无焦点环

- **现状**：`.rename-inline { outline:none }`（`web/static/style.css:843`），且没有替代 `box-shadow` 光环。
- **冲突**：tokens 注释明确「禁止任何规则用 outline:none 覆盖 :focus-visible」（`design/design-tokens.css:429`）。
- **建议**：改用 `:focus-visible` 2px 墨环 + 3px `accent-bg` 光环（与 `.input:focus` 一致）。

### P2-5「片段」角标最坏情况 4.35（登记值与实测不符）

- **实测**：`#f5f5f7` 文字 / `--thumb-scrim`（黑 55%）叠**纯白缩略图** = **4.35**（11px，需 4.5）；叠黑图 19.29。v4.3 只登记了「加 scrim 后 3.2–3.7 → 可读」，没有按 4.5 复核当前文字色；v4.25 的「≈4.7」是勾选圈白描边，不是该角标。
- **建议**：scrim 加深到黑 62%（白图约 4.8）或角标文字改 `#fff`（白图约 4.68）；或该角标明确登记为「非文本图形」例外（但它是文字徽标）。

### P2-6 设置浮层脚注 10px `--text-3`（2.57）

- **现状**：`.settings-pop .set-foot { color:var(--text-3); font-size:10px }`（`style.css:457`），内容「设置保存在本机。」为信息文字。
- **建议**：改用 `--text-2` + 11px（5.07）；text-3 只留装饰/占位/禁用。

### P2-7 批量条破坏操作：命中区 30px + 无形态编码

- **现状**：`.bbtn { height:30px }`（`style.css:848`）低于桌面 34 命中区；「移除资源库/删除」与普通项同样式，仅 `删除` 有 `.danger` 且只差 hover 背景（`style.css:849-850`）。
- **建议**：高度 34 或 `::after` 透明外扩到 34；破坏项用虚线描边/斜纹/警示图标 + 文字双编码（黑条上可用虚线内描边）。

---

## 四、P3（规范债 / 一致性）

1. **图标描边偏离 1.8**：`index.html:374 / 499 / 505 / 810` 为 1.5（空文件夹、两枚视图切换、弹窗警告）；`388 / 472` 为 2.4（勾选对勾）。建议统一 1.8，或把「22px 勾选对勾 2.4」写入 Iconography 例外。
2. **裸值债**（`style.css`）：裸 hex 13（8×`#fff` + 9 个 `?window=1` 预览壁纸色）；裸 rgba 52 处/37 唯一；裸间距 74 处（6/7/9/10/11px 居多）；裸圆角 17 处（其中 6/10/12/22px 为随手值）；裸时长 41 处（140/150/180/300/320/340/1100ms）；裸字号 2 处（`style.css:216` 11px、`:843` `font:13px`）。`index.html` 还有 15+ 处内联 px 样式。
3. **重复关键帧 + 文档口径漂移**：`@keyframes cardIn` 定义两次（`style.css:418` 旧 8px 版、`:705` 现行版），旧定义为死代码；实际 keyframes **20 个**，`design/README.md` §1 仍写「9 个 keyframes」。
4. **未填星级轨道**：`.stars` 未选中 1.53（浅）/ 2.05（深），装饰性轨道低于 3:1；若视为「刻度」建议提亮，若视为装饰建议在规范登记例外（`tokens:691`）。
5. **Toast 文案缺下一步**：实测「浏览器不允许写剪贴板」——只说发生了什么，没说怎么办（建议「复制失败：浏览器未授权写入剪贴板，请在应用内使用或手动复制路径」）。
6. **「?」帮助按钮是死控件**：`.mini-q` 可聚焦（`button`）但回车无动作，提示只在原生 `title`（键盘/触屏不可见）；建议改为可聚焦的 tooltip 或非按钮 `title` 元素（`index.html:223`）。
7. **候选空态无内联出口**：框架库候选空态文案指向页头按钮，没有就地动作（`index.html:482-486`）；与「空态一个直接出口」有出入。
8. **预览模式壁纸带色相**：`style.css:182-194` 的 `?window=1` 模拟壁纸含青/紫/橙；产品不内置壁纸的口径下建议注释「仅预览演示」，避免被当成产品配色。

---

## 五、对比度实测（复算值，WCAG 2.x）

| 组合 | 比值 | 门槛 | 结论 |
|---|---|---|---|
| 浅 `text-2` / 白 | 5.07 | 4.5 | ✓ |
| 浅 `text-2` / `bg-3` | 4.30 | 4.5 | ✗（规范已登记禁止 12px） |
| 浅 `text-2` / `accent-bg` | **4.45** | 4.5 | ✗ P1-4 |
| 浅 `text-2` / `accent-bg`×2 | **3.91** | 4.5 | ✗ P1-4 |
| 浅 `text-3` / 白 | 2.57 | — | 仅装饰/占位（设置脚注违规，P2-6） |
| 深 `text-2` / surface | 7.20 | 4.5 | ✓ |
| 深 `text-2` / `accent-bg`×2 | 4.61 | 4.5 | ✓ |
| 黑卡主 / `ink-card` | 17.43 | 4.5 | ✓ |
| 黑卡次 / `ink-card` | 6.43 | 4.5 | ✓ |
| 墨字 / `brand-500` | 13.28 | 4.5 | ✓ |
| 片段角标 / scrim 叠白图 | **4.35** | 4.5 | ✗ P2-5 |
| 时长角标 / scrim65 叠白图 | 7.00 | 4.5 | ✓ |
| 勾选圈白描边 / scrim 叠白图 | 3.94 | 3.0 | ✓（图形） |
| 未填星级 / 卡面 | 1.53 / 2.05 | — | 装饰轨道（P3-4） |

> 玻璃面按「玻璃色叠应用底」复算（浏览器实底形态），与 DESIGN 登记值一致；桌面透显/花哨壁纸仍按规范要求切实底或提不透明度。

---

## 六、键盘 / 无障碍实测记录

- **Tab 顺序**：brand → 素材库 → 框架库 → 任务后台 → 收起筛选栏 → 停靠到底部 → 更多 → 侧栏收起 → 筛选项…（视觉顺序一致）。
- **页头顺序**：搜索 → 成片 → 片段 → 扫描文件夹 → **（跳过导入文件）** → 多选 → 网格 → 列表 → 重扫 → 卡片。
- **焦点环**：`outline: solid 2px` + 深轨 `rgba(201,244,91,.28) 0 0 0 4px`，可见；仅 `.rename-inline` 被 `outline:none` 覆盖（P2-4）。
- **详情弹窗**：焦点入内 → Esc 关闭 → 焦点回触发卡片；`body overflow: hidden`。
- **设置**：打开焦点到「浅色」，Esc 关闭，焦点回「更多」。
- **多选**：Esc 退出、卡片 `aria-pressed` 输出。
- **命中区**：轨 40×40、筛选行 36、视图/图标 36、`.mini`/侧栏收起 22/24 视觉 + 34 `::after` 外扩 ✓；批量条按钮 30（✗ P2-7）。
- **aria 结构**：`nav aria-label="主导航"`、`aside aria-label="筛选与统计"`、`html lang="zh-CN"`、无 label 的图标按钮 0 个；状态/回执/Toast 有 `aria-live="polite"`。
- **错误态**：素材库/框架库 `role="alert"` + 重试 ✓；任务页错误态缺失（P2-1）。

---

## 七、状态矩阵

| 页面 | 空 | 加载 | 错误 |
|---|---|---|---|
| 素材库 | ✓（筛选无结果 + 清空出口） | ✓ 12 骨架 + aria-busy | ✓ 横幅 + 重试（文案 P2-2） |
| 框架库 | ✓ 无框架/无槽位/选槽位（候选空态缺内联出口 P3-7） | ✓ 代码同构 | ✓ 横幅 + 重试（文案 P2-2） |
| 任务后台 | ✓（筛选无任务 + 查看全部任务） | ✓ 骨架 | ✗ 加载失败静默成空态（P2-1） |

---

## 八、静态审计数据

| 项 | 结果 |
|---|---|
| 文件规模 | index.html 1116 / style.css 957 / app.js 1746 / splash.js 164 行 |
| 内联 SVG | 89 个，`viewBox 0 0 24 24` 100%；描边 1.8×83、1.5×4、2.4×2 |
| keyframes | 20 定义 / 19 唯一（`cardIn` 重复）；文档写 9 |
| 裸 hex | style.css 13（`#fff`×8、预览壁纸 9） |
| 裸 rgba | 52 处 / 37 唯一 |
| 裸间距 / 圆角 / 时长 / 字号 | 74 / 17 / 41 / 2 |
| `backdrop-filter` | 轨、筛选栏、工具浮片、设置浮层、dock、批量条（浮层）；内容纸/卡片无玻璃 ✓ |
| 品牌绿用途 | 标签点、槽位组字母、dock 当前点、极光 CTA/分段/进度、焦点绿光；无状态语义 ✓ |
| 黑面 | 轨 + 黑卡 + 黑主按钮 = 3；分段滑块为控件不计数 |
| 原生弹窗 | 0 处 `confirm/prompt/alert` |
| 外链 | 0（字体/图标/图片全本地；`?window=1` 壁纸为 CSS 渐变） |

---

## 九、文档口径 drift

- `design/README.md` §1 仍写「全站 7 处微交互 + 9 个 keyframes」；实际 keyframes 20 个（DESIGN Motion 要求「以实际文件复核」）。
- DESIGN Colors 表登记「text-2 / bg-3 4.30 禁止 12px」，但 `accent-bg` 场景（4.45/3.91）没有登记；建议在表内补一行或在 Components 写明「accent-bg 上 12px 用 text-1」。
- `design/README.md` 的 15/16/17 号样张状态与 v4.30/v4.32 落地情况已在本会话早些时候对齐（不再重复）。
- 样张 15/16/17 页头仍标 v4.30 / v4.32，属历史决策记录，建议保留并注明「历史」。

---

## 十、未覆盖 / 下一步

- 未逐页注入任务页 loading（代码同构骨架，已核静态）；未测试真实 Windows WebView2 下 `backdrop-filter` 性能与滚动帧率。
- 仓库没有自动化视觉回归；建议把本轮 §五 的 14 组对比度与 §六 的 Tab 序列固化成脚本，回归时跑。
- 若按优先级修，建议顺序：P1-1 / P1-2（确认流程）→ P1-3（导入键盘）→ P1-4 + P2-5/6（对比度批改）→ P2-1 / P2-2（状态与文案）→ P2-3/4/7、P3。
- 修复后需按流程升 DESIGN 版本（预计 v4.34 ↔ v8.6，若只改组件不改 token），并回写对比度表与 Components。

---

## 附录：截图索引（`work/ui-shots/audit-2026-12-08/`）

| 文件 | 内容 |
|---|---|
| `lib-1366-light/dark.png`、`fw-1366-light/dark.png`、`task-1366-light/dark.png` | 三页双主题基线 |
| `lib-1024-light.png`、`fw-1024-light.png`、`task-1024-light.png` | 1024 验收 |
| `lib-collapsed.png`、`lib-dock.png` | 收起 5 列 / dock 形态 |
| `empty-lib.png`、`empty-task.png` | 空态 |
| `loading-lib.png`（开屏门控）、`loading-skeleton.png`（骨架） | 加载态 |
| `error-lib.png`、`error-fw.png`、`error-task-queue.png` | 错误态（任务页缺失） |
| `multiselect.png`、`confirm.png`、`settings.png`、`rail-more.png`、`toast.png` | 批量/弹窗/浮层 |
| `reduced.png` | reduced-motion + reduced-transparency 模拟 |

复现要点：`.venv/bin/python` 起 Playwright；对比度用计算样式 + 2px 外环像素采样；状态注入用 `page.route` 对 `/api/media?*`、`/api/frameworks*`、`/api/tasks*` 返回 500 或挂起。

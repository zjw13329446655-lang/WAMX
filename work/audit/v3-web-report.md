# WAMX v3.0 · web 真实应用落地报告（v3-web）

> 执行者：`v3-web`（lead 子代理）　时间：2026-12-06 01:12–01:30　共享任务：task-11
> 唯一契约：`docs/v3.0-实现规格-2026-12-06.md` §4 / §5 / §6E（含 lead 01:13「火焰最终版」与 01:18「火焰不进文字区」修正）
> 值源：`design/design-tokens.css`（tokens v7，由 `v3-tokens` 落地；01:20 已 `cmp` 与 `web/static/tokens.css` 逐字节一致）
> 改动前快照：`work/backup-2026-12-06-v3-pre/`

## 0. 交付与写范围

| 文件 | 状态 | 说明 |
|---|---|---|
| `web/index.html` | ✅ 重写外壳（839→943 行） | 新壳 `.app-shell>.rail+.side-panel+.main-col`；开屏段（1–68 行）与 8 类弹窗/Toast 原样保留 |
| `web/static/app.js` | ✅ 改（858→923 行） | 侧栏筛选/统计/任务筛选/火焰暂停/槽位字母修复；全部业务逻辑保留 |
| `web/static/style.css` | ✅ 改（232→300 行） | 应用层薄壳；tokens 类不重复实现；Splash/启动兜底段原样保留 |
| `work/ui-shots/v3-web/` | ✅ | 32 张截图 + 2 个可复跑自检脚本 |
| `work/audit/v3-web-report.md` | ✅ | 本报告 |

未改：`tokens`（design/web）、`DESIGN.md`、样张、docs、`splash.js`（`cmp` 与快照一致）、`theme.js`。演示库数据未写（自测后复核：6 任务/2 框架/1 文件夹/2 标签/6 成片 5 片段，与开始时一致）。

## 1. 外壳（规格 §4）

`web/index.html:70` 起：

- `.app-shell`（tokens 提供 100vh flex）→ `.rail` + `.side-panel` + `.main-col`。
- **图标轨** `.rail`（56px 深色玻璃）：`.rail-brand`（34×34 品牌块 + 白稿 W，`wamx-mark-white*` 不反相）→ `.rail-nav` 三个 `.rail-btn`（素材库/爆款框架/出片任务，内联 SVG 24 视框 1.8 圆头，`aria-label`+`title`+`aria-current="page"`）→ `.rail-spacer` → `.rail-sep` → `.rail-foot.topbar-actions`（打开库文件夹、标签管理；theme.js 自动注入主题切换，按钮样式由 tokens `.rail .btn-icon/.theme-toggle` 接管）。
- **筛选栏** `.side-panel`（240px 玻璃）：`.side-head`（h1 页名 + `.meta` 页级统计）→ `.side-scroll`（各页筛选分组，`.side-title`/`.side-item`/`.side-item.add`/`.n` 计数）→ `.side-foot`（黑色 `.stats-box`，每页数据不同：库统计/当前框架/任务统计；火焰由 tokens `::after` 自动生成）。
- **内容区** `.main-col` 内三个 `section.page`（`v-show` 切换，`data-page=lib|fw|task`），各含 `.content-head`（60px 工具行/页名+meta）+`.content-sub`（12px 摘要行）+`.content-body`（唯一滚动区，`padding 4 20 20`）。
- 旧 `.topbar/.nav-tabs/.page-head/.sidebar/.side-ind/.fw-layout/.slot-list` 不再渲染；app.js 删除 `positionSideInd/sideIndStyle` 与 resize 监听（`.side-item.active::before` 由 tokens 静态指示条接管）。

## 2. 素材库（§6E）

- **侧栏筛选全部迁入**：快捷行「全部素材 / 已失效」；`类型`（成片/片段）；`文件夹`（右侧 `.mini` 加号 + 文件夹行 + `.add` 新建文件夹幽灵行）；`标签`（右侧加号 + 标签行 + `.add` 管理标签幽灵行）。计数来自 `stats/folders/tags`（统计数字沿用 `rollStats` 滚动动画）。
- **选中行 `.active` 完全由状态推导**（`app.js:91` `libAllActive` / folder / tag / kind / status），点击 `setFolder/setTag/setKind/setStatus/clearFilters`；新增 `setKind/setStatus`（`app.js:264–266`）。
- **内容页头**：搜索 220（`?splash` 无关；1024 收 170 保证单行）+ 导入类型 `.seg` + 扫描文件夹 + 导入（black primary）+ 右侧重扫。标签管理移到轨底。
- **subbar**：`{{libFilterSummary}} · 共 N 个`（摘要含已失效/成片/片段/文件夹名/#标签/搜索词）+ 右侧视图切换占位（网格 active，列表按钮 toast「后续版本提供」）。
- **卡片墙**：`repeat(auto-fill, minmax(200px,1fr))`，1366=4 列（实测 245.5px×4）/ 1024=3 列（221.3px×3）；卡片、时长/类型徽标、星级、标签胶囊、分页、详情/确认弹窗全部保留。
- **三态**：骨架 12 卡 → 空态（有筛选时给「清空全部筛选」出口，无筛选给扫描/导入指引）→ 错误 `.error-banner role=alert`+重试；错误时不再叠加空态（`v-else-if="!items.length && !loadError"`，修掉旧版同屏两态）。

## 3. 框架页（§6E）

- 移除旧 `<select>` 选框架与左侧「槽位序列」面板；侧栏=**框架列表**（`.selected` 选中/`.add` 新建框架）+ **槽位列表**（`.selected` 选中、`draggable` 拖拽排序、双击重命名、hover 删除、`.add` 添加槽位、a/b/c 三重编码字母 `.gletter`）+ 黑统计卡（槽位/候选/规则）。
- 内容页头=框架名 + meta（槽位·候选）+ 自动拉取 switch + 编辑规则（有规则才显示）+ 添加候选（primary）+ 删除框架。
- subbar=当前槽位名输入（change 提交，等价旧 `.slot-name-input`）+ 候选数/手工·规则 + 右侧规则摘要 +「编辑 / 立即拉取」。
- 候选竖卡区 + 多选 + 批量条（已选 N/设为组 a b c/移除）保留；批量条改为 `sticky bottom + margin-top:auto`，内容短时贴内容区底部、内容长时悬浮可见。
- 全部原有逻辑保留：选材弹窗、规则弹窗、框架/槽位增删改、拖拽 reorder、已选批量操作。**修复一处旧 bug**：Vue3 中 `v-for + v-if` 同元素导致槽位字母永不渲染（旧模板同款写法），改为 `fwLetters(s)`（`app.js:597`），实测 4 槽位 12 个字母全部显示。

## 4. 任务页（§6E）

- 侧栏=任务状态筛选（全部/排队中/出片/失败，右侧计数，`.active` 选中）+ 框架列表（只读信息行，`title` 提示到右侧 ① 勾选，避免多出第三处火焰/误操作）+ 黑统计卡（出片中/排队/已出片）。
- 内容页头=`新建出片任务`（h1）+ meta + 预计产出 N 条 + 清空 + 开始出片（primary，`taskCanStart` 禁用逻辑不变）；清空/开始出片从原配置列底部上移到页头。
- 内容区两栏：左=配置 ①选择框架（勾选+条数 stepper+合计/上限）②换片方式（固定/轮换/随机 + 固定组 a/b/c）③出片比例（9:16/16:9/1:1）；右=队列/日志/结果 tabs。
- 队列按侧栏状态筛选（`taskFilteredList`，失败含 cancelled），筛选后空态给「查看全部任务」出口；任务行在 524px 队列栏内重排为「状态+名称 / 进度 / 右侧操作列」，避免 tokens 4 列网格溢出。
- 保留：任务轮询 `taskStartPoll`、取消确认、成片预览+分段高亮 `taskPreview*`、换组再出、打开文件夹、结果卡。

## 5. 样式（§6E / §5）

- **全部复用 tokens v3 组件类**：`.app-shell/.page/.rail*/.side-panel/.side-head/.side-scroll/.side-title/.side-item(.active/.add/.n)/.side-foot/.stats-box/.content-head/.content-sub/.content-body/.flame/.gletter` 等；`style.css` 只写应用层（约 300 行，含 Splash 段）。`grep` 证明 style.css **0 裸色**（无 hex/rgba/hsl），字号/间距/圆角/时长均 `var(--*)`。
- 玻璃只作用于 `.rail`/`.side-panel`；内容区与卡片不透明；圆角沿用 tokens 8/14/24/28/30。
- **火焰**：直接复用 tokens `.side-item.active::after`（行下缘 6.5s）与 `.stats-box::after`（卡下缘/背后 8.5s），**零额外 DOM**；未覆写 `overflow`；`.app-hidden` 暂停 hook 在 `app.js:193 onVisibility`（visibilitychange 给 html+body 加/去 `.app-hidden`），tokens 的 paused 规则生效。
- 1024 响应式：内容 3 列（auto-fill 自然降列）、任务两栏堆叠为单列、页头单行（搜索 170 + gap 8）、内容内边距 16；无横向滚动。
- 焦点环复用 tokens（轨白环+绿光、筛选栏绿光），无 `outline:none`；主题注入点 `.topbar-actions` 保留在 `.rail-foot`。

## 6. app.js 变更点（逐条）

| 位置 | 变更 |
|---|---|
| `data` | 移除 `sideIndStyle`；新增 `taskStatusFilter:"all"` |
| `computed` | 新增 `libAllActive/libFilterSummary/pageTitle/pageMeta/fwStats/taskStats/taskFilteredList`（便于三页侧栏模板复用） |
| `mounted` | 移除 resize→positionSideInd；新增 `visibilitychange`→`onVisibility`（火焰暂停） |
| `methods` | 删除 `positionSideInd`；新增 `onVisibility/setKind/setStatus/setTaskStatus/fwLetters/listViewPlaceholder`；`fwSelect(id)` 改为侧栏点选；`clearFilters` 去掉指示条定位 |
| 保留 | `openLibrary/loadMedia/upload/doScan/rescan/addFolder/removeFolder/addTag/removeTag/openDetail/setRating/toggleTag/addTagAndSet/moveFolder/remove/split/startPoll/askConfirm/askName/confirmClose/nameClose/focusFirstInModal/trapTab/onDocKeydown/errText/fw*全套/task*全套/rollStats/showToast` 等全部业务与 a11y 逻辑 |

## 7. 保留功能清单（逐条核对）

- **Splash 集成**：`splash.js` 未改（cmp 与 v3-pre 一致）；`appReady` 首屏就绪回调保留（`app.js` mounted 的 `Promise.allSettled(...).finally(WAMX_Splash.appReady)`）；`?splash=0/1`、`/api/health` 门控、sessionStorage 一次播放均由 splash.js 原样生效。
- **8 类弹窗**（详情/扫描/标签/选材/规则/成片预览/确认/输入）：`role="dialog" aria-modal aria-labelledby`、Esc（确认弹窗不响应）、Tab 焦点锁、关闭焦点还原、body 锁滚 = 全部回归通过。
- **a11y**：`v-clickable` 指令、toast `role=status aria-live=polite`、错误 `role=alert`、加载 `aria-busy`、星级 button group、图标按钮 aria-label、`aria-current`、focus-visible。
- **数据与行为**：API 调用与原错误文案（`errText` 三件事文案）、拆条轮询、任务轮询、选材/自动拉取规则/换组再出/取消确认/预览高亮/打开库与结果文件夹/统计数字滚动。

## 8. 自测（可复跑）

环境：`.venv/bin/python` + Playwright Chromium（headless），`http://127.0.0.1:8765`（服务未重启）；`?splash=0` 走查、`?splash=1` 开屏。
脚本：`work/ui-shots/v3-web/selfcheck-shots.py`、`work/ui-shots/v3-web/selfcheck-behavior.py`。

### 8.1 截图（`work/ui-shots/v3-web/`，32 张）

| 组 | 文件 |
|---|---|
| 三页 × 浅/深 × 1366/1024（12） | `lib-light-1366` `fw-light-1366` `task-light-1366`；`lib-dark-1366` `fw-dark-1366` `task-dark-1366`；`lib-light-1024` `fw-light-1024` `task-light-1024`；`lib-dark-1024` `fw-dark-1024` `task-dark-1024` |
| 弹窗（9） | `modal-detail-light` `modal-confirm-light` `modal-name-light` `modal-scan-light` `modal-tags-light` `modal-picker-light` `modal-rule-light` `modal-preview-light` `modal-slot-rename-light` |
| 三态（3） | `state-empty-light` `state-loading-light` `state-error-light` |
| 开屏（3） | `splash-light`（?splash=1 时间轴中段）`splash-dark` `splash-after-light`（退场后主界面） |
| 补充（5） | `fw-rule-light`（规则槽位：switch/编辑规则/规则摘要）`fw-batch-light`（候选多选批量条）`task-filter-fail-light`（任务状态筛选）`toast-light` `focus-rail-light` |

### 8.2 自动检查结果

- `selfcheck-shots.py`：**47 项全 PASS**，含
  - 三页 × 4 组合 `scrollWidth - clientWidth = 0`（无横向溢出）；
  - 列数 1366=4、1024=3；
  - 弹窗：打开、Tab 30 次不逃逸、body 锁滚、Esc 关闭、焦点还原；确认弹窗 Esc 不关闭、取消关闭；
  - 三态：空态/加载骨架/错误 `role=alert`+重试（错误文案含「加载失败」）；
  - 框架：槽位选中、a/b/c 字母 12 个、选材弹窗 Esc；自动拉取规则槽位可命中、规则弹窗 Esc；
  - 任务：状态筛选、结果 4 张、预览弹窗 Esc；
  - 键盘：Tab 顺序 `WAMX 素材库 → 素材库 → 爆款框架 → 出片任务 → 打开库文件夹 → 标签管理`；轨按钮 Enter 切页；筛选行 Enter 触发；
  - 火焰：reduced-motion 下 `animation-duration 1e-05s / iteration-count 1`（静态）；`.app-hidden` 下 `animation-play-state = paused`（行火焰与卡火焰均验证）；
  - `?splash=1` 开屏可见且按时退场。
- `selfcheck-behavior.py`：**22 项全 PASS**（干净加载）：console 0 error/warning/pageerror、0 resource error；`aria-current` 唯一；轨 3 按钮 aria-label/title；轨底 3 动作（含 theme.js 注入主题钮）；主题切换即时生效且 localStorage 持久化；toast role/aria-live；空态与出口；文件夹/标签/类型/状态筛选与摘要；框架切换联动 detail；任务配置勾选+条数使「开始出片」由 disabled→enabled、合计/预计产出正确、清空复位；状态筛选行数正确；换组再出确认弹窗路径；详情弹窗星级 button group（5 个 button + role=group）与 video aria-label。
- **console**：干净加载 0 error / 0 warning / 0 pageerror（无演示素材 404 出现在本轮数据路径）；仅在自测「错误态」注入 500 时出现预期 resource error，不计入。
- **演示数据**：自测未写库（自测后 API 复核统计与初始一致）。

## 9. 风险 / 未做项（供 lead 验收决策）

1. **浅色主题轨在纯色背景上偏灰**：tokens `--glass-rail-bg: rgba(10,10,14,.54)` 叠在 `--bg-0` 上呈中灰（浏览器内无壁纸）；`mat-reco-light` 参考里轨更深是因为样张背景有柔和壁纸。图标对比按 tokens 白系值达标，视觉深度弱于参考图；如 lead 要更贴近参考，只能改 tokens 的 rail 玻璃值（不在我写范围），或给应用壳加壁纸（规格未要求，未自加）。
2. **火焰数量控制**：为满足「同一屏幕只有两处火焰」，框架页的「框架/槽位选中」用应用层 `.selected`（accent-bg + 左侧指示条，无火焰），只有筛选行 `.active` 与 `.stats-box` 出火焰；任务侧栏框架列表为只读信息行（不 `.active`）。若验收要求框架/槽位选中也带行火焰，需改回 `.active`（会每页多出火焰，与 §5「只有两处」冲突）。
3. **写操作未实测提交**：拖拽 reorder、重命名、删除、开始出片、取消任务、换组再出真实提交、打开系统文件夹均会写演示库/拉起系统窗口，故只验证事件绑定、确认弹窗与按钮 enable 链路（与旧版相比仅位置变化，处理函数未改）；lead 验收可在一份可丢弃数据上点一遍。
4. **reduced-transparency 无法在 headless 模拟**：规则由 tokens 提供（实底 + 火焰 `display:none`），建议系统「降低透明度」下人工验一次（tokens 报告 §7.8 同项）。
5. **任务行重排**：右队列栏宽 524px 时 tokens 原 4 列任务行（32+200+180+auto）会溢出，应用层改为「状态+名称 / 进度 / 右侧操作列」紧凑网格；与 `03-任务面板.html` 样张的行形态可能有细微差异，需 lead 对比定稿。
6. **`.side-item.add` 幽灵行与 `.del` 用 `--text-3`**：非信息文字，tokens 报告 §7.5/7.7 已登记为待统一项，未在应用层强改。
7. **1024 搜索框宽 170**（1366 仍 220）：为满足 §4「搜索 220」+「1024 页头换行」二选一，选择保单行；若要求严格 220，1024 素材库页头会折成两行（也可接受）。
8. **弹窗截图仅浅色**：8 类弹窗已全部回归；深色弹窗走查由 lead 统一验收（组件为 tokens 既有，无应用层覆盖）。

## 10. 复跑命令

```bash
cd "/Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪"
# 截图 + 交互自检（会重启浏览器，不重启 8765 服务）
.venv/bin/python work/ui-shots/v3-web/selfcheck-shots.py
# 行为/a11y 自检
.venv/bin/python work/ui-shots/v3-web/selfcheck-behavior.py
# 语法/静态自检
node --check web/static/app.js            # 或浏览器 0 error 即通过
cmp design/design-tokens.css web/static/tokens.css && echo tokens-ok
```

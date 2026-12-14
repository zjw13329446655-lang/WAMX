# 应用侧修复记录（lead · 2026-12-05 22:0x–22:4x）

> 范围：`web/index.html`、`web/static/app.js`、`web/static/style.css`、`web/static/tokens.css`（生成物）、
> 以及为支撑微交互在 `design/design-tokens.css` 中同步的少量设计系统改动。
> 依据：`work/audit/app-audit.md`（A-01…）、`work/audit/code-audit.md`（C-09/C-10/C-11/C-12/C-15/C-16/C-19/C-24/C-25/C-26/C-27/C-30…C-34）、`work/audit/draft-audit.md`（A12/A20/A25/A31 等）。
> 规则源：`DESIGN.md` v2.6（本轮设计侧工作基于 v2.5 定稿，技术侧随后以 v2.6 接入开屏；本文引用条款未变）；值源：`design/design-tokens.css`（唯一手写源）。

## 1. 结构：token 单源接线

| 项 | 改动 | 证据 |
|---|---|---|
| `web/index.html` `<head>` | 新增 `<meta name="color-scheme" content="light dark">`；样式表顺序改为 `theme.js` → `/static/tokens.css` → `/static/style.css` | `web/index.html:3–10` |
| `web/static/style.css` | 原 1–758 行 tokens 整段移出，文件只剩应用专属段 + 4 条 `@font-face`；引用 17 个新布局 token（`--sidebar-w/--detail-w/--fw-list-w/--task-col-w/--search-w/--grid-card-min/--slot-name-w/--page-pad-*/--modal-w-*/--media-bg` 等） | `web/static/style.css`（112 行）；`work/audit/tokens-fix-report.md` |
| `web/static/tokens.css` | 由 `tools/sync_tokens.sh` 从 `design/design-tokens.css` 生成（`cmp` 一致） | `bash tools/sync_tokens.sh` |
| `design/design-tokens.css` | 团队修复（队友）+ lead 追加：按钮/控件微交互块（hover 抬升 1px、按压 .97/图标 .92、图标 hover 8°、主题切换 20°、勾选 200ms 弹入） | 见 `tokens-fix-report.md` §2 与本轮集成说明 |

## 2. 交互与回归修复（按问题编号）

### P1

| 编号 | 问题 | 修复 | 证据 |
|---|---|---|---|
| C-09 / A-10 | 3 处原生 `prompt()`（新建文件夹/新建框架/槽位重命名） | 新增应用内输入弹窗 `nameDlg` + `askName()/nameClose()`：Esc/遮罩取消、Enter 确认、空值禁用确认、打开即聚焦并全选层级内首个输入、关闭还原焦点；3 处调用全部替换 | `web/static/app.js` `askName`；`web/index.html` 末尾 `#name-title` 弹窗；实测截图 `work/ui-shots/final-modal-name-light.png` |
| C-10 / A-05 | 7 个弹窗无 role/aria-modal、无 Esc、无焦点锁；确认弹窗可被遮罩关闭 | 全部弹窗加 `role="dialog" aria-modal="true" aria-labelledby`；全局 `keydown` 处理 Esc（不可逆确认类不响应）+ Tab 焦点循环 + 打开锁 body 滚动 + 关闭还原焦点（`dialogDepth` watch）；确认弹窗移除 `@click.self` | `web/static/app.js` `onDocKeydown/trapTab/focusFirstInModal`；实测：Tab 40 次 0 逃逸、Esc 关闭、遮罩点击确认弹窗不关 |
| C-24 | 框架/任务页无加载/错误态，首屏 await 无 catch（静默空白） | `fwLoad/taskOpen` 加 `fwLoading/fwError/taskLoading/taskError`；两页补骨架屏（`.loading-grid`）+ `.error-banner role="alert"` + 重试；`taskLoadFws` 异常进 taskError；`loadFolders/loadTags` 加 catch | `web/index.html` 框架/任务页 loading/error 块 |
| C-19 | 全站无 `prefers-reduced-motion` | tokens 末尾全局降级（动画 0.01ms、无限循环停住、骨架/旋转静止）；统计数字滚动在 reduced-motion 下直接落值 | `design/design-tokens.css` 末尾；`app.js` `rollStats`；实测 `emulateMedia(reducedMotion=reduce)` 后 `animation-duration: 1e-05s` |
| A-01 | 1024 下任务行右侧被裁切（换组再出/文件夹不可点） | ≤1200px 断点：任务页 `.workspace` 单列堆叠、页头操作区整行换行；任务行 `scrollWidth == clientWidth`，右边界 999 < 1024 | 截图 `work/ui-shots/final-light-task-1024.png`；实测 `TASK rows sw==cw` |
| A-02 | 单条候选「✕」移除无确认（唯一绕过 v2.4 规则的不可逆操作） | `fwCandRemove` 改为 `askConfirm` danger 弹窗（说明「素材本身不受影响」） | `web/static/app.js` `fwCandRemove` |
| A-06 | b/c 组字母叠在原色缩略图上不可读（1.25:1） | tokens `.cand .cv .gletter.b/.c` 改白底墨字（b 实线描边 / c 虚线描边），a 保持墨底反白；三重编码仍在 | 截图 `work/ui-shots/final-light-fw.png`；`work/audit/shots/fix/` |

### P2 / P3

| 编号 | 修复 |
|---|---|
| C-11/C-15/C-16 | `.btn-icon` 关闭按钮补 `aria-label="关闭"`；星级改 `button` + `role=group` + `aria-label="设为 n 星"` + `aria-pressed`；Toast `role="status" aria-live="polite"`；错误横幅 `role="alert"`；骨架屏 `aria-busy`；搜索/扫描路径/标签/条数输入与选择器补 `aria-label` |
| C-12 | 新增 Vue 指令 `v-clickable`：非 `<button>` 可点击元素自动补 `role="button" tabindex="0"` + Enter/Space 触发（子元素按键不冒泡误触）；导航/侧栏/槽位行/候选卡/任务行/结果卡/换片卡/比例 chip/选片项/分段项/预览片段全部接入 |
| C-13 | 切换类控件补 `aria-pressed`；任务视图加 `role="tablist"/"tab"` + `aria-selected`；顶部导航 `aria-current="page"` |
| A-12 | 素材详情弹窗补标题栏（名称 + 状态徽标 + 关闭 X），移除右栏重复标题；预览弹窗补元信息（时长/比例/段数） |
| A-08 | 详情弹窗失效素材不再渲染 `<video>`（先判 `status==='missing'` 显示「文件失效，无法预览」），失效状态徽标与卡片文案统一「⚠ 文件失效」 |
| A-20 / A-07 | 任务行补文字状态徽标（排队中/出片中/已出片/失败/已取消）+ `t-status.is-*` 形状编码；失败行名称加粗（tokens）+ 实心墨底图标；换组再出补文字标签 |
| C-25 | 拆条按钮 `aria-busy`；错误/空结果文案修正 |
| C-26 | `errText()` 统一错误文案（网络失败/404/权限映射中文「发生了什么+怎么办」），替换约 20 处 `e.message` 直出；ASCII 冒号改全角；「没有命中规则的新素材」由 err 改 info |
| C-28 | 任务空态加「去选框架」出口；结果空态加「查看日志」出口 |
| C-30/C-31/C-32/C-34 | 位置→路径；视频→素材；成品→成片；删「请」；按钮动词开头（管理标签/编辑规则/打开文件夹/添加标签/开始出片-出片中-已出片）；导入 toast 文案统一 |
| C-33 | `＋ − ✕ ‹ ›` 文字符号换内联 SVG 或去掉；`.star` 改 button（tokens 已加复位样式） |
| C-20/C-21 | 去掉卡片墙逐卡 `anim-in`（保留页面级一次淡入）；指示条保持 top/height（列入规范例外） |
| A-25 | 1366 下任务页配置列 `position:sticky`（≥1201px），≤1200 取消 sticky 并单列堆叠 |
| A-04 | 顶部导航/侧栏键盘可达（`v-clickable`），实测 Tab + Enter 可切换页面 |
| C-47 | `<meta name="color-scheme">` 避免深色下原生控件闪白 |
| A-14 | 详情弹窗错误行加 `role="alert"` 中文说明 |

## 3. 验证（DoD）

- **截图**：`work/ui-shots/final-{light,dark}-{lib,fw,task}.png`（1366×768）、
  `final-light-{lib,fw,task}-1024.png`、`final-modal-{detail,name,confirm}-light.png`；
- **console**：三页浅/深 + 弹窗 0 error / 0 pageerror（唯一 404 为演示数据中已丢失的 `/api/media/13/file`、`/api/media/12/file`，属数据问题非样式）；
- **键盘**：Tab 可到顶部导航并按 Enter 切页；弹窗内 Tab 40 次不逃逸；Esc 关闭非确认弹窗；确认弹窗 Esc/遮罩均不关闭（符合规范）；
- **对比度**：tokens 内信息文字 text-3→text-2 已由队友修；应用侧 `.empty .d`、`.dl label`、`.card-info .meta` 等继承 tokens 修正；
- **1366/1024**：1366 三页无横向滚动、工具行单行；1024 任务页无裁切、素材库 3 列、无横向溢出；
- **reduced-motion**：`emulateMedia(reducedMotion=reduce)` 下动画时长 1e-05s、无限循环停住、统计数字直接落值。

## 4. 未做 / 已知限制

- 日志分级渲染（A-26）：后端日志是纯文本，前端按级别渲染需后端返回分级字段，留给技术侧；
- 任务进度表达 x/y + %（A21）与「查看结果」直达（A22）：形态统一待产品确认；
- 启动动画接入客户端（TECH P1）不在本轮范围；
- 与**技术侧会话并发**：22:07 技术侧对 `style.css` 追加的 v2.5 微交互（约 48 行）在本次整文件重写时被覆盖，已按 DESIGN.md 条款在 tokens 重新实现，见 `docs/交接-新会话-2026-12-05-技术侧.md` §11；若原实现更细，以技术侧备份为准覆盖 tokens 后重跑 `tools/sync_tokens.sh`。

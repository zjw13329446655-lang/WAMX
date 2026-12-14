# 项 5 · 音乐库「行内试听」是否登记为组件 —— 样张 + 决策建议 + 规格草稿

> 基线 **DESIGN v4.75 ↔ tokens v9.1**；执行 2026-12-11。素材来自真实页面只读渲染 + 临时实例（随机端口、私有临时库），**未改 `web/`、`design/`、`docs/` 任何文件**（`web/index.html`、`web/static/style.css`、`DESIGN.md` 的 mtime 仍为本轮之前的 10:07 / 22:59 / 10:09）。
> 输入：`docs/UI简报-2026-12-11-6项待定.md` 项 5；参考 DESIGN §Components、§v4.63（音乐库行）、§Colors。

## 0. 一句话结论

**建议 A（登记为组件 `music-row`），但按「轻登记 + 3 处补漏」执行**：只回写规格 + 修 3 个已存在的规格债（ARIA 宿主、淡底文字对比度、reduced-motion 残留位移），**0 新增 token、0 布局变更、0 条现有验收断言被破**；反向（B 不登记）的代价是行内 11px 副标在浅色淡底上 4.37:1 的对比度违反 DESIGN v4.44 规则却无人负责。

---

## 1. 现状

### 1.1 实现位置与既有口径

| 层 | 位置 | 说明 |
|---|---|---|
| 结构 | `web/index.html` L746–773 | 列表视图 `.music-row`；网格视图 `.music-card` L776–799 共用 `.music-play` / `playing` 态 |
| 样式 | `web/static/style.css` L1511–1540（行/圆钮/行底进度条）、L1670–1673（≤1199 收 4 列、隐藏 `.music-dur`）、L1803–1819（v4.65 多选） | 页面局部样式，未进 DESIGN 组件表 |
| 试听逻辑 | `web/static/app.js` L2185–2248 | 全局唯一 `<audio ref="auditionAudio">`（`index.html` L2488），同一时刻只播一条；`isLibPlaying` / `musicProgressPct` / `onAudioTimeUpdate` / `onAudioError` |
| 文档现状 | DESIGN v4.63 段「**音乐库行（v4.63）**：34px 试听圆钮 + 名称/时长·大小 + 标签 + 时长 + 试听·⋯，播放中行底 2px 进度条 + 「正在试听 m:ss / m:ss」」 | 是**段落描述**，不是 Components 段里的组件登记；`components:` yaml 也没有它 |
| 验收现状 | `work/audit/verify_v463_s4s5_ui.py` L408–472 | 现在**规格事实以验收脚本为准**（34/50%/13/500/2px/文案格式/键盘），设计文档只做概述 |

### 1.2 实测数值（1366×768 浅色；“深色差异”见 §2-3 与 `shots/5-metrics.json`：`--text-2` = #A1A1A6、圆钮底 = #131317、播放中圆钮 = #F5F5F7）

| 项 | 实测 | 来源 token |
|---|---|---|
| 行宽 / 行高 | 984 / **54.8**（内容 36.8 + 上下 padding 9） | `--s-3`、`--s-2` 组合 |
| 行内 grid | `34px minmax(0,1fr) auto auto auto`，gap 12 | `--s-3` |
| 行 padding / 圆角 | `9px 10px` / `--r-3`(14)；相邻行 `border-top:1px --line-1` + radius 0 | `--r-3` `--line-1` |
| 试听圆钮 | **34×34**、`border-radius:50%`、1px `--line-2` 描边、`--bg-1` 底、图标 14 | `--line-2` `--bg-1` |
| 名称 | 13 / 500 / `--text-1` / line-height 20.8 / 单行省略 | `--fs-13` |
| 副标 | **11** / `--font-num` + `tabular-nums` / `--text-2` / margin-top 2 | `--fs-11` `--font-num` |
| 标签 | `.badge` 11 / 高 22 / pill，最多 3 个（`slice(0,3)`） | 既有 `.badge` |
| 时长 | 12 / `--font-num` / `--text-2`（≤1199 隐藏） | `--fs-12` |
| 更多 | `.btn-icon .music-more` 30×30 | 既有 |
| 播放中：行底 | `--accent-bg`；圆钮反黑 `--btn-black`/`--on-black`，图标暂停 | `--accent-bg` `--btn-black` |
| 播放中：进度条 | absolute，`left/right 10`、`bottom 2`、**2px**、圆角 1；轨道 `--line-1`，进度 `--text-1`；宽度 = `currentTime/duration`，`width 120ms linear` 过渡；`aria-hidden="true"` | `--line-1` `--text-1` |
| 播放中文案 | `正在试听 0:42 / 2:31 · 0.1 MB`（`fmtDur` 分钟不补零） | — |
| 多选：勾选圈 | **22×22**、1.5px `--line-3` 描边、`--bg-1` 底；选中 `--text-1` 底 + `--on-black` 勾 + 描边 `--text-1` | `--line-3` `--text-1` |
| 多选：行 | `--accent-bg` + `outline:1.5px --text-1; outline-offset:-1.5px`；内层播放钮不渲染 | `--accent-bg` |
| 多选：批量条 | 复用 `.batch-bar`（322×46，`rgba(13,13,17,.92)`，pill，`role="toolbar"`） | 既有组件，不在本件 |
| 键盘焦点 | `outline:2px --focus-ring; outline-offset:-2px`；实测 `:focus-visible` 生效 | `--focus-ring` |
| ARIA（现状） | 行 `tabindex="0"`、`aria-label="音乐：轻快节奏"`、**无 `role`**；列表容器**无 `role`**；多选行 `aria-pressed="true"`（同样无宿主角色）；圆钮原生 button `aria-label="试听"/"暂停试听"` | — |
| 1024 基准 | grid 收 4 列（`34 484 46 30`），`.music-dur` 隐藏；行高同 54.8 | 既有 `@media (max-width:1199px)` |

### 1.3 状态覆盖现状

- 行级：默认 / 悬停 / 键盘焦点 / 播放中 / 多选选中 —— 均已实现，见 `shots/5j`、`shots/5k` 状态矩阵。
- 页面级四态：有数据 / 空 / 加载骨架（`.music-skeleton` 3 行 54px，`aria-busy="true"`）/ 错误横幅（`.error-banner role="alert"` + 重试）。
- 试听失败：**没有行级错误态**，走 `onAudioError` → `showToast(err)` → v4.64 黑卡回执「这首音乐无法试听，文件可能已损坏」，行回到默认态。

---

## 2. 问题

1. **未登记 = 只是描述，不是规范**。行内试听有 5 个状态、1 条行底进度、1 套文案格式、1 组键盘语义，却只在 DESIGN v4.63 的一句话里；真正的事实源是验收脚本。任何后续改动（加“设为 BGM”动作、改文案、加进度、网格视图统一）都没有规范可对。
2. **ARIA 宿主错误（实质缺陷）**：行是可聚焦的 generic `div`，`aria-label` / `aria-pressed` 落在无 role 的元素上。ARIA 实测快照（`locator.aria_snapshot()`）显示：
   - 默认态：`button "试听" / text: 轻快节奏 2:31 · 0.1 MB 轻快 2:31 / button "更多操作"` —— **行本身不出现在无障碍树**，键盘用户 Tab 到行时听不到“这是哪首音乐”。
   - 多选态：`text: … / button "更多操作"` —— **选中态对屏幕阅读器完全不可辨**（`aria-pressed` 无宿主 role，且多选态内层播放钮被移除，行内没有可操作的选中控件）。
   - 进度条 `aria-hidden="true"`、无 `progressbar` 语义（副标文字里有「正在试听 …」，但 AT 读行时不一定带出）。
3. **淡底文字对比度 4.37:1（违反已登记规则）**：悬停 / 播放中 / 多选行底色是 `--accent-bg`（实测合成色 `#EEEEEF`），行内 11px 副标与 12px 时长用 `--text-2` → **4.37:1 < 4.5**；DESIGN §Accessibility v4.44 明确「`--accent-bg` 淡底上的 12px（含 11px）信息文字一律 `--text-1`」（实测 `--text-1` 14.52:1）。深色主题同位置 6.09:1 达标，**仅浅色违规**。
4. **`prefers-reduced-motion` 有残留位移**：全局兜底把过渡降到 0.01ms（实测 1e-05s），但 `.music-play:hover{transform:scale(1.04)}` 在 reduce 下仍瞬间缩放（实测 `matrix(1.04,…)`）；不移动但会“跳”。
5. **加载 / 错误 / 试听失败缺行级口径**。现在三件事分散在三个层（页面骨架、页面横幅、黑卡回执），规格里必须写清哪些是行级、哪些不属于行级，否则后续会有人给行里加一套自造错误态。
6. **每行停靠点偏多**：默认态每行 3 个 Tab 停靠点（行 / 试听圆钮 / ⋯ 菜单），4 行共 12 站；多选态每行 2 个（行 / ⋯）。这是现状、不算 bug（键盘两处都能播/停，⋯ 也满足键盘可达），但规范必须登记；否则后续有人为“减负”把行 `tabindex=-1`，会直接破掉 s4s5 的「列表行可聚焦 + Enter 试听」断言。
7. **复用面已存在但无归属**：网格视图 `.music-card` 共用同一套 `.music-play` 与 `.playing` 态；BGM 选曲弹窗 `.music-pick-row` 是另一套试听实现。登记后可把「试听能力」收敛到一处（至少网格卡明确为同一组件的第二落位，类比 DESIGN 对 `row-menu`「第二处落位，不是新组件」的处理先例）。

---

## 3. 可选方案

### 方案 A：登记为组件 `music-row（含试听态）`

- **内容**：DESIGN §Components 加一段 `music-row`（结构/尺寸/5 个行级状态 + 页面级三态归属/文案格式/键盘/ARIA/reduced-motion/颜色白名单）；变更表加一行；版本口径改 **v4.76 ↔ v9.1**（tokens 不动）。
- **落地同时修 3 处**：① 行/列表补 role（list→listitem、多选态 checkbox+aria-checked）、进度条 progressbar；② 悬停/播放中/多选态的 11px 副标与 12px 时长改 `--text-1`（同时满足 v4.44 规则）；③ reduce 下 `.music-play:hover{transform:none}`。
- **成本**：规格 0.5 天（本文件已给草稿）+ 实现/回归 0.5 天；**0 新 token、0 布局变更**；验收走**标准档**（动组件/共享样式）。
- **风险**：低。唯一可见变化是浅色淡底行副标由灰变墨、reduce 下不再缩放；ARIA 改动对视觉零影响。

### 方案 B：不登记，保持页面局部实现

- **内容**：DESIGN 不动（v4.63 那段描述继续作为唯一文字）；不新增规格。
- **成本**：0。**风险**：3 处规格债继续挂着——尤其 `--accent-bg` 淡底 11px 文字 4.37:1 是**已登记规则的违反**，按 Governance 必须至少登记为已知债或修掉，B 不能“什么都不做”；另外网格卡与选曲弹窗的试听实现继续各自漂移。
- 若选 B，建议**最低限度**：在 v4.63 段落补一句「未登记为组件」+ 在 §Accessibility「已知对比度债」登记 4.37 这条，并单开一个小修批次把 ②③ 修掉（①ARIA 会继续缺）。

### 对比

| 维度 | A 登记 | B 不登记 |
|---|---|---|
| tokens | 0 新增 0 改值（仍 v9.1） | 0 |
| DESIGN | 升 v4.76（Components 段 + 变更表 + 版本映射） | 不动（需补“已知债”登记） |
| 布局/观感 | 不变（仅浅色淡底副标色 + reduce 缩放降级） | 不变（债保留） |
| 无障碍 | 修复行/选中态/进度的 AT 语义 | 行无名、选中态不可辨、4.37:1 保留 |
| 验收脚本 | 现有断言全不破；建议补 3 条 | 同（但无新断言） |
| 复用治理 | 网格卡/未来行变体有规范可依 | 无 |
| 总成本 | ≈1 人日 | 0（但留债） |

---

## 4. 影响面

### 4.1 token

- **A：不新增、不改值**。全部复用现有：`--fs-13/12/11`、`--s-3/--s-2`、`--r-3`、`--accent-bg`、`--line-1/2/3`、`--bg-1`、`--text-1/2`、`--btn-black`、`--on-black`、`--focus-ring`、`--t-fast`、`--font-num`。tokens 仍 **v9.1**，无需 `sync_tokens.sh`。
- B：0。

### 4.2 DESIGN 回写（仅 A）

Components 段新增 `music-row（含行内试听态）` 一段；变更表加一行（2026-MM-DD · 音乐库行登记为组件 + 3 处补漏）；Governance 版本映射改「文档 v4.76 ↔ 设计系统 v9.1」。若按 §2-3 把 4.37:1 修掉，则**不需要**在 Accessibility 新增「已知债」条目；若只登记不修，则必须补登一条已知债。

### 4.3 验收脚本逐条影响

**`work/audit/verify_music.py`（101 条）**：纯后端（`grep playwright` = 0），只测 `/api/music*` 与 DB/文件；本项不动后端 → **不受影响**。

**`work/audit/verify_v463_s4s5_ui.py`（音乐库行规格主脚本，L405–472）**：

| 现有断言 | A 登记 + 3 补漏后 |
|---|---|
| 行 grid 5 列且首列 34px | 不破（规格锁定 5 列/34） |
| 试听圆钮 34 + 50% 圆角 | 不破 |
| 名称 13/500、副标 11 等宽「时长 · 大小」 | 不破（文案格式不变，仍 m:ss 不补零） |
| 标签 `.badge` + 时长 12 + 更多按钮 | 不破 |
| 播放中：行高亮 + 圆钮 `rgb(29,29,31)` 黑底 | 不破（不改圆钮配色） |
| 播放中文案「正在试听 m:ss / m:ss · 大小」 | 不破（**规格锁定此格式**；若将来改文案/补零会破，需同步改断言） |
| 行底 2px 进度条在走 | 不破 |
| 切行先停上一条 / 点同一行暂停 | 不破 |
| 列表行可聚焦 + Enter 试听；空格暂停；输入框空格不抢 | 不破（补 `role` 不影响键位；行仍是 `tabindex=0`） |
| ⋯ 菜单（改名/编辑标签/删除）+ Esc 关闭焦点还原 | 不破（行菜单属既有组件） |

> **结论**：A 方案下这 10 处断言**逐条不破**——它们全部只断言结构/尺寸/文案/行为/圆钮配色，没有一条断言行内文字颜色或 role。建议**追加 3 条**到同一脚本（不新写脚本）：① 列表 `role=list` + 行 `role=listitem`；② 多选态行 `role=checkbox` + `aria-checked=true`；③ 播放中副标 `color` = `--text-1`（浅色淡底对比度回归）。

**`work/audit/verify_v465.py`（多选 + 批量条，L250–268）**：批量条出现 / 已选 2/2 / 批量打标签 / 批量删除，依赖「多选态点击行 = 切换选中」与 `.sel` 类 → 保持点击语义与类名即**不破**（改 role 不影响 class 选择器）。

**`work/audit/verify_v463_s3_ui.py`（L126–145）**：只断言音乐库四态之一 + 页头工具行 → **不涉及**。

**其他四页脚本（v472 155 / v474 135 / v475 75 …）**：不检查 `music-row` 内部规格 → 断言层面不涉及；但按 `docs/交接-新会话-2026-12-10-v4.67.md` §9，A 属「动组件/共享样式」→ 落地时要走**标准档全量回归**（s3 / s4s5 / s8 / v465 / v466 / v467 / v468 / v469 / v470 / v472 / v474 / v475）。

### 4.4 复用面（A 的收益）

- 网格视图 `.music-card`：共用 `.music-play`、`.playing` 态 → 登记后明确为「同一组件的网格落位」（尺寸/状态/ARIA 一并适用）。
- BGM 选曲弹窗 `.music-pick-row`：另一套试听实现（单选圈 + 试听）→ 登记后可作为后续收敛的基准（不在本期做）。

### 4.5 B 的残留风险（须登记）

浅色主题 `--accent-bg` 淡底上 11px 副标 / 12px 时长 = **4.37:1**，与 DESIGN v4.44 规则冲突；行 `aria-label` / 多选 `aria-pressed` 在无障碍树不可见。若走 B，这两条必须进「已知债」，否则规范自相矛盾。

---

## 5. 截图索引

全部在 `work/mockups/2026-12-11-最后6项/shots/`（DSF=2，尺寸为像素）。**真实性**列说明“是真实现还是模拟”。

| 文件 | 尺寸 | 内容 | 真实性 |
|---|---|---|---|
| `5a-music-row-1366-light.png` | 2084×1520 | 1366 浅色：音乐库页默认态（4 行，标签/时长/⋯） | 真实渲染 |
| `5b-music-row-1366-dark.png` | 2084×1520 | 1366 深色默认态 | 真实渲染 |
| `5c-playing-1366-light.png` | 2084×1520 | 播放中：第 1 行圆钮反黑 + 暂停图标、副标「正在试听 0:42 / 2:31 · 0.1 MB」、行底 2px 进度 27.8% | **真实试听**（真实 mp3 + `<audio>` 播放；仅时间位置 seek 到 0:42） |
| `5d-playing-1366-dark.png` | 2084×1520 | 深色播放中 | 同上 |
| `5e-multiselect-1366-light.png` | 2732×1536 | 全视口多选态：2/4 选中（勾选圈 + 墨边）+ 底部深色批量条「已选 2/4 · 全选 · 打标签 · 删除 · 取消」+ 侧栏音乐标签/黑卡统计 | 真实（点“多选”后点选两行） |
| `5f-multiselect-1366-dark.png` | 2732×1536 | 深色多选态 | 真实 |
| `5g-loading-1366-light.png` | 2084×1520 | 加载态：3 行 54px 骨架（`.music-skeleton`，`aria-busy="true"`） | 页面既有分支；用路由**挂起** `/api/music` 让请求真实在途（非注入样式） |
| `5h-error-1366-light.png` | 2084×1520 | 错误态：`.error-banner role="alert"`「音乐库加载失败：数据库被占用，音乐库读取超时」+ 重试 | 页面既有分支；路由返回 500 模拟 |
| `5i-audition-error-1366-light.png` | 2732×1536 | 试听失败：黑卡回执「这首音乐无法试听，文件可能已损坏」，行回默认（= 当前“行级错误”的实际口径） | 真实触发（把该曲文件替换成坏文件 → `onAudioError`） |
| `5j-row-states-matrix-1366-light.png` | 2510×856 | **浅色 5 态矩阵**（行 2x 特写 + 标注）：默认 / 悬停 / 键盘焦点 / 播放中 / 多选选中 | 真实渲染 + PIL 拼版 |
| `5k-row-states-matrix-1366-dark.png` | 2510×856 | 深色 5 态矩阵 | 同上 |
| `5l-music-row-1024-light.png` | 1400×1520 | 1024 基准默认态：4 列网格（隐藏时长列）、标题/副标仍在 | 真实渲染（1024 页头工具行折成两行属**既有 1024 行为**，与本项无关） |
| `5m-playing-1024-light.png` | 1400×1520 | 1024 播放中 | 真实 |
| `5n-row-playing-closeup-1366-light.png` | 1968×114 | 播放中行 2x 特写（行底进度条 / 副标等宽数字） | 真实渲染 |
| `5-metrics.json` | — | 实测原始数据：`getComputedStyle`、状态/ARIA、1024 列宽、对比度采样、console | 证据文件 |

---

## 6. 建议与执行顺序

**建议 A（登记）**，执行顺序（每步都能独立验收，失败可回退）：

1. **DESIGN 定稿**：采纳 §7 规格草稿（可删改），Components 段写入 `music-row`，变更表 + 版本映射 → **v4.76 ↔ v9.1**（tokens 不动）。
2. **实现（最小改动，只碰音乐库样式/模板）**：
   - ① `.music-list` 加 `role="list"`，行加 `role="listitem"`（默认态）/ `role="checkbox" aria-checked`（多选态，容器多选态改 `role="group" aria-label="音乐列表·多选"`），`aria-pressed` 移除；
   - ② `.music-bar` 去 `aria-hidden`，加 `role="progressbar" aria-label="试听进度" aria-valuemin/max/now` + `aria-valuetext="{pos} / {dur}"`；
   - ③ 悬停 / 播放中 / 多选态的 `.music-sub`、`.music-dur` 改 `--text-1`（浅色达标；深色原本达标，统一为 `--text-1` 后仍达标）；
   - ④ `@media (prefers-reduced-motion: reduce){ .music-play:hover{ transform:none } }`。
3. **验收**：`verify_v463_s4s5_ui.py` 补 3 条断言（role / checkbox / 播放中副标色），跑 s4s5 + v465 + v466 + s3 回归；本轮属组件级 → 出包前标准档全量。
4. **截图**：重出 1366×浅深 + 1024 各 1 张（沿用本目录命名 `5-*` 可直接对比 repair 前后）。
5. **报告**：`work/audit/v4.76-music-row-component-report.md`（含 §3 的标准档全量回归结果 + 修复前后对比截图）。

> 若产品选 B：把 §2 的 #3（4.37 对比度）与 #2（ARIA 宿主）登记进 DESIGN §Accessibility「已知对比度债 / 待修」，并在下一小批次修掉；不要原地不动。

---

## 7. 组件规格草稿（供 DESIGN v4.76 直接摘用）

### 7.1 名称与范围

**music-row / 音乐库列表行（含行内试听）** —— 音乐库列表视图的一行：试听控件 + 名称/元信息 + 标签 + 时长 + 行菜单入口 +（播放中）行底进度条。网格视图 `.music-card` 是同一组件的**第二落位**（共用 `.music-play` 与 `playing` 态，不含行底进度条）；`row-menu`（⋯ 菜单）属既有组件，不在本件内。

### 7.2 结构与尺寸

| 部件 | 规格 |
|---|---|
| 行容器 | `display:grid; grid-template-columns:34px minmax(0,1fr) auto auto auto; gap:12; padding:9px 10px; border-radius:14`；相邻行 `border-top:1px --line-1` + 下行 radius 0（首行 14）；行高由内容撑开（实测 **54.8**，不写死） |
| ≤1199（1024） | 收 4 列 `34 minmax(0,1fr) auto auto`，`.music-dur` 隐藏（时长仍在副标里） |
| 试听圆钮 | **34×34**，`border-radius:50%`，1px `--line-2`，底 `--bg-1`，图标 14；hover 描边 `--line-3` + `scale(1.04)`（160ms，reduce 下不位移） |
| 名称 | `--fs-13` / 500 / `--text-1` / 单行省略，line-height 20.8 |
| 副标 | `--fs-11` / `--font-num` + `tabular-nums` / margin-top 2；默认 `--text-2`，**行处于 hover/playing/sel 淡底时 `--text-1`** |
| 标签 | `.badge`（11 / 高 22 / pill），最多 3 个；装饰分类点可留（品牌绿点）而非唯一信号 |
| 时长 | `--fs-12` / `--font-num` / 同副标取色规则 |
| 行菜单入口 | `.music-more` `.btn-icon` 30×30（既有） |
| 行底进度条 | absolute `left:10 right:10 bottom:2`，**高 2px**，圆角 1；轨道 `--line-1`、进度 `--text-1`；宽度 = `currentTime/duration`，`width 120ms linear`；仅在 `playing` 时渲染 |
| 多选勾选圈 | **22×22**，1.5px `--line-3` 描边、`--bg-1` 底；选中：`--text-1` 底 + `--on-black` 对勾 + `--text-1` 描边；多选态**替换**试听圆钮（不并存） |
| 多选行 | 底 `--accent-bg` + `outline:1.5px --text-1; outline-offset:-1.5px`；点击行 = 切换选中 |
| 批量条 | 复用 `.batch-bar`（深色 pill，`role="toolbar"`），不在本件定义 |

### 7.3 状态矩阵（行级 + 归属页面级）

| # | 状态 | 触发 | 视觉（关键） | token | ARIA / 键盘 |
|---|---|---|---|---|---|
| 1 | **默认** | — | 透明底；白底墨边圆钮；副标「{m:ss} · {x.x} MB」 | `--bg-1` `--line-2` `--text-1/2` | 行 `role=listitem` `tabindex=0` `aria-label="音乐：{名称}"`；Enter/Space=试听 |
| 2 | **悬停** | pointer over | 行底 `--accent-bg`、圆角 `--r-3`；圆钮描边 `--line-3` + `scale(1.04)`；副标/时长转 `--text-1` | `--accent-bg` `--line-3` | 同上 |
| 3 | **键盘焦点** | Tab 到达 | `outline:2px --focus-ring; outline-offset:-2px`（行内缩，不压相邻行）；内层圆钮自身走全局 `:focus-visible` | `--focus-ring` | `:focus-visible` 必须可见，不得 outline:none |
| 4 | **播放中** | Enter/Space 或点圆钮 | 行底 `--accent-bg`；圆钮反黑（`--btn-black`/`--on-black`）图标换暂停；副标「正在试听 {pos} / {dur} · {size}」；行底 2px 进度 | `--accent-bg` `--btn-black` `--on-black` `--line-1` `--text-1` | 圆钮 `aria-label="暂停试听"`；进度 `role=progressbar` + `aria-valuemin/max/now` + `aria-valuetext="{pos} / {dur}"`（**不加 aria-live，避免每秒播报**）；**同一时刻只允许一条播放**，切换自动停上一条 |
| 5 | **多选选中** | 多选态点击/Enter | 勾选圈填墨 + 对勾；行底 `--accent-bg` + 1.5px 墨边；试听圆钮不渲染 | `--accent-bg` `--text-1` `--on-black` | 行 `role=checkbox` `aria-checked="true/false"`；容器多选态 `role=group aria-label="音乐列表·多选"`；Enter/Space=切换选中；Esc 退出多选（全局） |
| 6 | **加载（页面级，非行级）** | 列表请求在途 | `.music-skeleton` 3 行 54px 骨架；不渲染行 | 既有骨架 | 容器 `aria-busy="true"`；行级不设 loading（试听为本地文件，毫秒级定位）；**若将来远端拉流**：圆钮图标可换 13px 旋转环（沿用按钮 loading 规范），本期不做 |
| 7 | **错误（页面级，非行级）** | 列表请求失败 | `.error-banner role="alert"`「音乐库加载失败：{原因}」+ 重试 | 既有 | `role="alert"`；行不渲染 |
| 8 | **试听失败（行级错误口径）** | `<audio>` error | **不新增行级错误态**：走 v4.64 黑卡回执「这首音乐无法试听，文件可能已损坏」，行回默认 | `--ink-card`（回执） | 回执本身 `role="status" aria-live="polite"`（v4.64 已定） |

### 7.4 文案格式（锁定）

- 默认副标：`{m:ss} · {x.x} MB`（`fmtDur`：分钟不补零，如 `2:31`；`fmtSize`：1 位小数 + ` MB`/` GB`）。
- 播放中副标：`正在试听 {pos m:ss} / {dur m:ss} · {size}`（例：`正在试听 0:42 / 2:31 · 0.1 MB`）。
- 数字必须 `--font-num` + `tabular-nums`（进度每秒变化，等宽防抖动）。
- 播放中文案**不得**改成补零格式（如 `02:31`）——会破 s4s5 断言 `"/ 0:30 · 0.1 MB" in sub`。

### 7.5 键盘

- `Tab`：行可达。**默认态每行 3 个停靠点：行 → 试听圆钮 → ⋯ 菜单钮**（实测 Tab 序列）；**多选态每行 2 个：行 → ⋯**（试听钮不渲染）。行与试听钮的 Enter/Space 语义一致，实测不会双触发——行层 `@keydown.enter.prevent` 抑制了按钮的原生 click。停靠点数量属现状、予以登记；若后续要收敛（如试听钮 `tabindex=-1`），改的是实现不是组件规格，且需同步补 s4s5 断言。
- 默认态：行 / 圆钮 `Enter`、`Space` = 播放/暂停（切换行自动停上一条）。
- 多选态：行 `Enter` / `Space` = 切换选中；`Ctrl/⌘+A` 全选可见、`Delete` 批量删除（危险确认）、`Esc` 退出多选（全局）。
- `F2` / `Shift+F10` / `↑↓` 属行菜单与标签组件，不在本件。

### 7.6 ARIA（补漏后）

- 列表：`.music-list role="list"`（多选态 `role="group"`）。
- 行：默认 `role="listitem"` + `tabindex="0"` + `aria-label="音乐：{名称}"`；多选态 `role="checkbox"` + `aria-checked`（**删除无宿主的 `aria-pressed`**）。
- 试听钮：原生 `<button>` + `aria-label="试听"` / `"暂停试听"`（现状已满足）。
- 进度条：`role="progressbar"` + `aria-label="试听进度"` + `aria-valuemin="0"` `aria-valuemax="{dur}"` `aria-valuenow="{pos}"` `aria-valuetext="{pos} / {dur}"`。
- 勾选圈 `.music-check` 保持 `aria-hidden="true"`（状态由行的 `aria-checked` 承担）。

### 7.7 reduced-motion / 降级

- 全局兜底已生效：所有 transition/animation 降到 0.01ms（实测 `1e-05s`），无限动画停住。
- 本件额外要求：`@media (prefers-reduced-motion: reduce){ .music-play:hover{ transform:none } }`（去掉 1.04 瞬间缩放）。
- 行底进度条：reduce 下宽度即时跳变（不补间）；不做循环动画。

### 7.8 颜色白名单（只用现有 token）

`--accent-bg`、`--line-1`、`--line-2`、`--line-3`、`--bg-1`、`--text-1`、`--text-2`、`--btn-black`、`--on-black`、`--focus-ring`、`--r-3`、`--t-fast`、`--fs-13/12/11`、`--s-3/--s-2`、`--font-num`。**不新增 token、不用品牌绿、不做黑面、不新增圆角档。**

### 7.9 约束（Do / Don't）

- Do：一行一条试听；切换行自动停上一条；行高随内容（标签最多 3 个，不换行撑高）；1024 隐藏时长列但副标保留时长。
- Don't：给行加背景卡片/黑面/玻璃；把播放中做成品牌绿；把进度条做到 >2px 或加文字百分比；用颜色单独表达选中态（必须勾选圈/墨边 + aria 双编码）。
- 已知成本：默认态每行 3 个 Tab 停靠点（行 / 试听钮 / ⋯），多选态 2 个（行 / ⋯）。登记为现状；收敛属后续独立优化（需同步补 s4s5 断言）。

### 7.10 本次规格附带的 3 处待修（实现清单）

| # | 问题 | 改法 | 证据 |
|---|---|---|---|
| ① | 行/多选态/进度条 ARIA 无宿主角色，AT 不可见 | 按 §7.6 补 role / aria-checked / progressbar | `shots/5-metrics.json` 的 `rowRole/listRole/ariaPressed` + probe `aria_snapshot` |
| ② | 浅色悬停/播放中/多选行 11px 副标 + 12px 时长 4.37:1 | 淡底态文字改 `--text-1`（14.52:1） | `shots/5-metrics.json.contrast` |
| ③ | reduce 下圆钮 hover 仍瞬间 scale(1.04) | reduce 媒体查询里 `transform:none` | probe 实测 `matrix(1.04,…)` |

---

## 8. 复现方式

```bash
# 私有临时实例（随机端口 + work/.cache/last6-5/lib 私有库；结束自动 kill；不碰 8765 / 真实 library）
.venv/bin/python "work/mockups/2026-12-11-最后6项/make_5.py"
```

- 4 首音乐用 ffmpeg 合成真实 mp3 写进临时库（`sine` 151/192/210/240s），所以**播放中态是真实播放**，不是注入 `.playing`；只有时间位置用 `audio.currentTime = 42` 定位（截图显示 `0:42 / 2:31`）。
- 加载/错误态用 Playwright 路由拦截命中页面**既有分支**（加载=请求挂起 → 骨架常驻；错误=返回 500 → 错误横幅）；试听失败=把文件换成坏文件真实触发 `onAudioError`。
- 全流程只读页面 + 截图；**未写生产文件**（`web/`、`design/`、`docs/` mtime 未变），只写 `shots/5-*` 与本文件。
- 抓到的 console 报错全部是 `/api/thumb/{id}` 404（种子素材假路径，页面初始化预取缩略图），与本项无关；音乐库页自身无报错。

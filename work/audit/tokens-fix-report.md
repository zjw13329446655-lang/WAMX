# 修复 A 报告：design-tokens.css（token 单源 / Inter / reduced-motion / 信息色阶 / 动效 / 组件细节）

- 任务：共享板 task-6「修复 A：design-tokens.css」
- 执行：fixer-tokens，2026-12-05 22:15–22:40（Asia/Shanghai）
- 状态：**完成**。token 源已改、同步脚本已建并跑通、web 生成物已就绪；lead 已完成 style.css 拆分与 index 引用，真实应用联调通过
- 文件：`design/design-tokens.css` 758 → **847 行** / 52223 bytes
  - 本任务交付 819 行；**lead 并发追加「品牌开屏」token 区块 +28 行**（22:22 +26、22:23:50 +2）→ 847 行，已核对无冲突并已同步
- 颜色 token 值：**零变更**（既有 token 唯一例外 `--hatch-soft`，lead 授权，见 §2.1）；另**新增** 2 个纯黑白灰媒体色 token（§2.3）
- 未触碰：`web/static/style.css`、`web/index.html`、`web/static/app.js`、`design/*.html`、`DESIGN.md`（这些文件的 mtime 变化均为 lead 自己的改动）

> **行号口径**：本报告行号均为当前 **847 行版本**（2026-12-05 22:24，与 `web/static/tokens.css` `cmp` 一致）。lead 的 splash 区块如继续微调，组件行号会小幅漂移——**以 §3 的选择器/关键字为准，§7 的最终行号仅供定位**；改源后务必重跑 `bash tools/sync_tokens.sh`。

---

## 0. 产出文件

| 文件 | 状态 | 说明 |
|---|---|---|
| `design/design-tokens.css` | **已改（唯一手写源）** | 847 行 / 52223 bytes；本任务修复全部落在该文件（另含 lead 并发的 splash 区块） |
| `tools/sync_tokens.sh` | **新建**（chmod +x） | 无构建纯 cp + cmp 校验；同时同步 `theme.js` |
| `web/static/tokens.css` | **已生成** | 847 行 / 52223 bytes；与源 `cmp` 一致；`http://127.0.0.1:8765/static/tokens.css` 实测 200 |
| `work/audit/tokens-fix-report.md` | 本报告 | — |

同步机制（无构建、Windows/macOS 通用、不依赖后端）：

```bash
# 改 design/design-tokens.css 后必须跑一次
bash tools/sync_tokens.sh
# 内部：cp design/design-tokens.css web/static/tokens.css
#       cp design/theme.js          web/static/theme.js
#       cmp 两份源/生成物（失败即退出）
# 输出：OK: design/design-tokens.css -> web/static/tokens.css (+ theme.js)
```

> `web/static/tokens.css` 是**生成物，禁止手改**；`web/static/theme.js` 已被脚本从 `design/theme.js` 覆盖（`cmp` 一致，无实质变化）。

---

## 1. 新增 token 清单（名 / 值 / 用途）——lead 改应用段直接用

### 1.1 本任务新增（17 个）

全部新增在**浅色 `:root`**（媒体色行 88–89、布局 token 行 130–146），**深色块零新增**（布局尺寸不随主题变化），符合任务自检 ③。

| # | token | 值 | 用途 / 现状 |
|---|---|---|---|
| 1 | `--page-pad-x` | `24px` | 内容区左右页边（DESIGN page-margin 24）；**lead 已在 style.css 用它** |
| 2 | `--page-pad-y` | `20px` | 内容区上下页边（沿用应用现状 20）；**已用** |
| 3 | `--search-w` | `220px` | 工具行搜索框（DESIGN Layout：搜索 220）；tokens 已用于 `.search-wrap`/`.toolbar .search-wrap`/`.picker-filters .search-wrap` |
| 4 | `--sidebar-w` | `240px` | 素材库左侧栏（240/244 统一为 240，draft-audit A05）；**lead 已用**，原 `244px` |
| 5 | `--detail-w` | `380px` | 详情/预览弹窗右侧信息栏；**lead 已用**（`.detail-side`/`.preview-side`） |
| 6 | `--fw-list-w` | `340px` | 框架编辑器左侧槽位列表；**lead 已用**（`.fw-layout` 首列，实测 340px） |
| 7 | `--task-col-w` | `490px` | 任务面板左侧配置列；**lead 已用**（`.workspace` 首列，实测 490px） |
| 8 | `--grid-card-min` | `200px` | 卡片墙 auto-fill 最小列宽（DESIGN：200）；tokens 已用于 `.loading-grid`/`.grid-16`，**lead 已用**于 `.grid` |
| 9 | `--slot-name-w` | `220px` | 槽位名输入框；**lead 已用**（`.slot-name-input` width + max-width） |
| 10 | `--modal-w-confirm` | `420px` | 应用内确认弹窗；**index.html:737/759 已在用** `var(--modal-w-confirm)` |
| 11 | `--modal-w-sm` | `540px` | `.modal-box.small`（tokens 已引用） |
| 12 | `--modal-w-md` | `940px` | `.modal-box` 默认（详情/选材/成片预览；tokens 已引用） |
| 13 | `--modal-w-lg` | `1120px` | `.modal-box.large`（tokens 已引用） |
| 14 | `--modal-max-h` | `90vh` | 弹窗最大高（DESIGN：最高 90vh；tokens 已引用） |
| 15 | `--layout-h-offset` | `110px` | 应用内容区高度扣减（原 `.layout` 魔法 110；C-03/C-46）。lead 已改用 flex 布局（`.lib-page`），该 token 目前**未被引用**，可留作备选 |
| 16 | `--media-bg` | `#000000` | 媒体画面黑底（缩略图/播放区两主题都是深色画面）。tokens 已用于 `.thumb`/`.cand .cv`/`.si-thumb`/`.p-thumb`；**lead 的 `.video-box`/`.video-area` 引用它**（此前未定义 → 已补，实测播放区 `rgb(0,0,0)`） |
| 17 | `--media-muted` | `#a1a1a6` | 黑底上的失效说明文字（#000 上约 8.2:1）；**lead 的 `.missing-note` 引用它**（此前未定义 → 已补） |

### 1.2 lead 并发新增（25 个，不属本任务，已核对无冲突）

22:22–22:23 lead 直接向源文件追加「品牌开屏」区块（design/06 → `web/static/splash.js` 用），均为**纯黑白灰**、放浅色 `:root`（开屏固定黑底，两主题一致）：

- 颜色：`--splash-bg`(=`var(--log-bg)`)、`--splash-ink`(=`var(--log-ok)`)、`--splash-muted`(=`var(--log-muted)`)、`--splash-line`(`rgba(255,255,255,.14)`)、`--splash-soft`(`rgba(255,255,255,.08)`)
- 尺寸：`--splash-mark-w:190px`、`--splash-word-w:150px`、`--splash-track-w:180px`
- 时序：`--ease-brand`、`--splash-total:880ms`、`--splash-static:320ms`、`--splash-out:200ms`、`--splash-jitter:90ms`、`--splash-mark:300ms/-d:120ms`、`--splash-slice1:460ms/-d:140ms`、`--splash-slice2:520ms/-d:160ms`、`--splash-slice3:380ms/-d:200ms`、`--splash-word:260ms/-d:380ms`、`--splash-bar:420ms/-d:420ms`

---

## 2. 既有 token 值变更（仅 2 类，均已授权）

### 2.1 颜色 token：唯一一处 `--hatch-soft`（lead 补充第 4 条 / A-09，授权本轮唯一既有颜色值变更）

| 主题 | 位置 | 前值 | 后值 | 原因 |
|---|---|---|---|---|
| 浅色 | tokens:59 | `rgba(0,0,0,.06)` | `rgba(0,0,0,.10)` | 失效卡斜纹在截图几乎不可见，失效四重信号中的「斜纹」失效 |
| 深色 | tokens:170 | `rgba(255,255,255,.06)` | `rgba(255,255,255,.10)` | 同上 |

其余**所有**既有颜色 / 字号 / 间距 / 圆角 / 动效 token 的值零变更（逐 token 比对：既有值变化 = `--hatch-soft`、`--font-ui`、`--font-num` 三项；后两者为任务第 1 条要求）。

### 2.2 字体栈（任务第 1 条 / C-02：消除双源漂移）

| 位置 | 前值 | 后值 |
|---|---|---|
| tokens:101 `--font-ui` | `-apple-system,"PingFang SC",…`（系统栈） | `"Inter",-apple-system,"PingFang SC","Microsoft YaHei","微软雅黑",system-ui,"Segoe UI",sans-serif` |
| tokens:102 `--font-num` | `"SF Mono","Cascadia Mono","Consolas","Courier New",monospace` | `"Inter","SF Mono","Cascadia Mono","Consolas","Courier New",monospace` |

- Inter 本地 woff2 由 `web/static/style.css` 的 4 条 `@font-face`（现 style.css:12–15，lead 已保留）提供；**tokens 只写字体栈，不写 `@font-face`**，避免设计样张 `file://` 加载失败。
- 设计样张 `file://` 无字体文件 → 自动回退系统字体（macOS 上数字回退 SF Mono），**属预期**，已实测无报错。

### 2.3 新增颜色 token（新增，非修改）

`--media-bg:#000000`、`--media-muted:#a1a1a6`（见 §1 #16/#17）——纯黑白灰，无新色相。同时把 tokens 组件里 4 处 `background:#000` 收敛为 `var(--media-bg)`（**同值，无视觉变化**：`.thumb` 行 427、`.cand .cv` 行 465、`.si-thumb` 行 635、`.p-thumb` 行 692）。

---

## 3. 逐项修复明细（编号 / 选择器（行号见 §7） / 前后 / 为什么）

### C-02 字体双源漂移（P1）
- `:root` 字体区（注释 + `--font-ui` / `--font-num`）：见 §2.2。

### C-03 布局裸值 → token（P2）+ lead 补充布局 token
- `:root` 布局尺寸区块：新增 §1.1 的 15 个布局/弹窗 token。
- `.search-wrap`：加 `width:var(--search-w)`；`.search-wrap .input` 加 `width:100%`（撑满）。
- `.picker-filters .search-wrap`：`250px` → `var(--search-w)`（**视觉变化 250→220**，与工具行统一；实测 placeholder 不截断）。
- `.toolbar .search-wrap`：`280px` → `var(--search-w)`（**视觉变化 280→220**，符合 DESIGN「搜索 220」）。
- `.modal-box` / `.small` / `.large`：`min(940px/540px/1120px, …)` → `min(var(--modal-w-md/sm/lg), …)`；`max-height:90vh` → `var(--modal-max-h)`；**新增 `.modal-box.confirm`**（见 §4.1）。
- `.loading-grid`、`.grid-16`：`minmax(200px,1fr)` → `minmax(var(--grid-card-min),1fr)`。

### C-06 / B22 信息文字色阶（P2）——`--text-3` 只留装饰/占位/禁用
信息类文字 `--text-3 → --text-2`，11px 信息字同步升 `--fs-12`（门槛：正文 ≥4.5、次级 ≥12px）：

| 选择器 | 前 → 后 |
|---|---|
| `.panel-title small` | `color:text-3` → `text-2`（12px 不变） |
| `.card-info .meta` | `font-size:11px` → `var(--fs-12)`（color 原已 text-2） |
| `.slot-num` | `color:text-3` → `text-2`（选中仍 text-1） |
| `.slot-count` | `font:11px` → `var(--fs-12)`；`color:text-3` → `text-2` |
| `.task-row .t-name .m` | `fs-11 + text-3` → `fs-12 + text-2` |
| `.seg-item .si-main .m` | `11px + text-3` → `fs-12 + text-2` |
| `.pick-item .p-meta` | `11px + text-3` → `fs-12 + text-2` |
| `.empty .d` | 无 color（继承 `.empty` 的 text-3，2.57:1）→ 显式 `color:var(--text-2)` |
| `.tab .count` | `11px + text-3` → `fs-12 + text-2` |
| `.side-title` | `11px + text-3` → `fs-12 + text-2` |
| `.side-item em` | `color:text-3` → `text-2`（12px 不变） |
| `.stats-box .t` | `11px + text-3` → `fs-12 + text-2` |
| `.stats-box .cell span` | `11px + text-3` → `fs-12 + text-2` |
| `.dl label` | `color:text-3` → `text-2`（13px） |
| `.edit-row > label` | `color:text-3` → `text-2`（13px） |

**保留 text-3 的纯装饰/占位/禁用**（未改）：`.input::placeholder`、`.search-wrap svg`、`.slot-row .drag`、`.slot-row .del`、`.side-title .mini`、`.side-item .del`、`.swap-box`（图示占位）、`.empty svg`、`.faint` 工具类、`.brand .sub`（仅历史样张展示）。各图标按钮 hover 均有 text-1 反馈。

### C-19 / B16 prefers-reduced-motion 全局兜底（P1）
- 文件末尾新增（reduced-motion 区块）：

```css
@media (prefers-reduced-motion: reduce){
  *,*::before,*::after {
    animation-duration:.01ms !important;
    animation-iteration-count:1 !important;
    transition-duration:.01ms !important;
    scroll-behavior:auto !important;
  }
  .skeleton,.spin-svg,.btn .spinner { animation:none !important; }
}
```
（design/06 已有自己静态首帧降级，本段是设计系统兜底；实测 computed `animation-duration:1e-05s`、`iteration-count:1`、skeleton `animation-name:none`。）

### C-20 / B17 动效制度（P2）
- **`.side-ind` 按 lead 最新决策保持 `transition:top/height`**，CSS 注释标记规范例外（app.js 的 top/height 写入属例外，**app.js 不用改**，见 §4.2）。
- `.progress .fill` 保留 `transition:width`，上方注释标明「规范例外，局部尺寸变化不引发整页 reflow」。
- 数字等宽：新增 `tabular-nums/tnum` 规则（`.slot-num/.slot-count/.si-tc/.pager .num/.stats-box .cell b/.t-progress .txt/.sum-row .txt/.log-pane/.dur/.cdur/.p-dur` 等），避免 Inter 进 `--font-num` 后时长/计数/时间码跳动。
- 其余 hover 只动 transform/颜色，未新增宽高动画。

### C-22 弹窗遮罩（P3）
- 新增 `@keyframes overlayIn { opacity:0→1 }`；`.modal` 改用 `animation:overlayIn`（**遮罩不再 scale(.97) 露屏幕边**）；`.modal-box` 保留原 `modalIn`（translateY+scale）。

### C-23 死动画类
- `.popcheck`、`.badge.pulse`、`.skeleton` 等**按任务指示保留**（规范口径由 fixer-docs 处理）；reduced-motion 已兜底。

### B13 失败任务行名称加粗
- `.task-row.fail .t-name .n`：加 `font-weight:600`（DESIGN:181）。

### 组件细节（任务第 6 条）
| # | 内容 | 位置 | 结果 |
|---|---|---|---|
| ② | 保留键盘焦点环 | `.input,.select` 与 `.stepper input` 删 `outline:none` | 键盘焦点由全局 `:focus-visible` 提供；输入框仍有「墨描边 + 3px 光环」自定义态 |
| ③ | `.star` 按钮化 | `.star` + `.star:focus-visible` | `background:none;border:none;padding:0;font:inherit;font-size:var(--fs-20);line-height:1` + 可见焦点环（lead 把模板 `<span>` 改 `<button>` 即生效；未改时对 span 也无副作用） |
| ④ | 任务行紧凑徽标 | `.task-row .badge` | `height:18px;font-size:var(--fs-10);padding:0 8px`（lead 已在 style.css 用同类规则，重叠无害） |
| ⑤ | 行内文字按钮 | `.link-btn` | `background:none;border:none;padding:0;color:var(--text-1);text-decoration:underline;text-underline-offset:2px;font:inherit;cursor:pointer`——index.html 现有 `class="link-btn"` 已可用 |
| ⑥ | 图标尺寸 | `.stepper button svg` / `.pager .btn svg` | 12px / 13px；`.btn-icon svg` 未动 |
| ⑦ | 品牌历史类 | `.brand` 注释 | 保留 `.brand .wordmark/.word/.sub` 三行，加注释「仅历史设计样张页头展示；产品顶栏只出现 W 标（DESIGN v2.2），样张 DOM 移除后可删」；`.brand .logo` 26px 保留。`.popcheck`/`.badge.pulse` 保留 |

### lead 补充（app-auditor 真实应用审计的 3 个 P1/P2）
- **A-06（P1）候选卡 a/b/c 字母叠缩略图不可读** → `.cand .gletter` 后新增不透明底板规则，三重编码保留：
  - `.cand .cv .gletter.a`：实心墨底反白（`--grp-a-bg/--grp-a/--grp-a-line`，solid）
  - `.cand .cv .gletter.b`：`background:var(--bg-1); color:var(--text-1); border-color:var(--line-3)`（白底墨字实线）
  - `.cand .cv .gletter.c`：同上 + `border-style:dashed`（白底墨字虚线）
  - 深色主题自动适配（`--bg-1` 深、`--text-1` 白），无需深色块覆盖。
- **A-16（P2）`.badge.gray` 是 text-2 on bg-3 = 4.30 禁止组合** → 改 `color:var(--text-1)`（bg-3 / line-2 不变）。`.badge.blue/.green/.red` 值未动。
- **A-09（P2）失效卡斜纹太淡** → `--hatch-soft` 升到 .10（见 §2.1）。

---

## 4. 对 web 应用段的接口约定（style.css 应用段 + app.js / index.html）

> **2026-12-05 22:21 lead 已完成拆分**：`web/static/style.css` 缩为 112 行应用段、`web/index.html` 按「tokens.css → style.css」引用。下表为**实测核对结果**（✅ 已落地 / ⚠️ 残留项），供 lead 收尾与后续回归。

### 4.1 index.html（已完成，实测确认）
1. `<head>` 顺序已正确（实测 index.html:10–11）：
   ```html
   <script src="/static/theme.js"></script>
   <link rel="stylesheet" href="/static/tokens.css"/>   <!-- 必须在 style.css 之前 -->
   <link rel="stylesheet" href="/static/style.css"/>
   ```
2. 确认弹窗（index.html:737 / 759）：已用 `style="width:min(var(--modal-w-confirm),94vw)"`；**可改为语义类** `<div class="modal-box confirm">`（`.modal-box.confirm` 已定义；保留 inline `var()` 也不会错）。
3. 任务行状态徽标：放进 `.t-name .m` 即可（tokens 提供 18px 紧凑版；`.m` 已升 12px + text-2，lead 又加了 `display:flex;flex-wrap:wrap`，实测正常）。
4. 星级：模板 `<span class="star">★</span>` 改 `<button type="button" class="star" :aria-label="...">★</button>`；tokens 已给按钮复位样式 + 焦点环。
5. `class="link-btn"`（编辑 / 立即拉取）已由 tokens 生效，无需 inline 样式。

### 4.2 app.js —— **`.sideIndStyle` 不需要改**（lead 决策）
> 原任务书曾要求把 `.side-ind` 改 transform；**lead 明确改为保持 top/height**（JS 计算成本低、免定义基准高度）。tokens 已按此实现：`.side-ind` 仍是 `transition:top/height`，注释把「位置由 JS 计算」标为规范例外。
> 因此 `web/static/app.js` 26 / 205 / 206 行的 `{ top:"8px", height:"0px" }`、`{ top:(el.offsetTop+4)+"px", height:(el.offsetHeight-8)+"px" }` **原样保留即可**（实测 `top:43px; height:29px; transform:none` 正常显示）。

备查（若未来仍想改 transform，CSS 契约应为：`.side-ind{height:1px;transform-origin:top;transition:transform var(--t-base)}` + JS 写 `{transform:\`translateY(${top}px) scaleY(${h})\`}`；本轮不采用）。

### 4.3 style.css 应用段（原 759–949 行）——token 核对表

| 原行 | 原值 | 目标 | 状态（实测 lead 新 style.css） |
|---|---|---|---|
| 764 | `calc(100vh - var(--topbar-h) - 110px)` | 改 flex 消双滚动（A04） | ✅ 已改 `.lib-page{height:calc(100vh - var(--topbar-h))}` + 单层滚动 |
| 765 | `.sidebar{width:244px}` | `var(--sidebar-w)` | ✅ 实测 240px |
| 767 | `.grid{minmax(200px,1fr)}` | `minmax(var(--grid-card-min),1fr)` | ✅ |
| 776 | `.detail-side{width:380px}` | `var(--detail-w)` | ✅ 实测 380px |
| 788 | `.fw-layout{340px;gap:16px;padding:20px 24px}` | `var(--fw-list-w)`/`var(--s-4)`/`var(--page-pad-y) var(--page-pad-x)` | ✅ 实测 340px 列 |
| 795 | `.slot-name-input{width:220px;border-radius:4px}` | `var(--slot-name-w)`、`var(--r-1)` | ✅ |
| 796 | `.slot-name-input:focus{outline:none}` | 删 outline:none | ✅ 已删（全局 :focus-visible 生效） |
| 799 | `.workspace{490px;gap:16px;padding:20px 24px}` | `var(--task-col-w)`/`var(--s-4)`/`var(--page-pad-*)` | ✅ 实测 490px 列 |
| 801 | `.fw-row{transition:all}` | 显式属性过渡 | ✅ 已改 background/border-color |
| 806 | `.fw-row .fw-meta{11px;text-3}` | `fs-12` + `text-2` | ⚠️ 已是 text-2，但字号仍 11px（`--fs-11`）→ 建议升 `var(--fs-12)` |
| 809 | `.sum-row .txt{font:11px…}` | `var(--fs-12)` | ⚠️ 仍 11px（P3） |
| 816 | `.preview-side{width:380px}` | `var(--detail-w)` | ✅ |
| 819 | `.page-placeholder{text-3}` | `text-2` | ✅ 该类已随页面实现移除 |
| 781 | `.tag-line em{text-3}` | `text-2` | ✅ 已是 text-2 + `--fs-12` |
| 828–831 | 4 条 `@font-face` Inter | 保留 | ✅ 保留在 style.css:12–15 |
| 833–836 | `:root{--font-ui/--font-num}` | 删除（双源） | ✅ 已删，tokens 单源 |
| 845–851 | 应用段 tnum 规则 | 可删（tokens 已含） | ✅ 已删，tokens 已覆盖 |
| 885 | `.side-ind{left:10px;width;radius}` | 只留 `left:10px` | ⚠️ 整条已删：tokens `left:0`，实测指示条 x=0 而条目 x=10 → **应用侧栏需补一行 `.side-ind{left:10px}`**（样张侧栏 padding 不同，不能统一放 tokens） |
| 892 | `.brand .logo` 重复 | 删除 | ✅ 已删，tokens 保留 26px |
| 895 | `.side-item .dot,.tag-line .dot{background}` | 保留装饰色 | ⚠️ 整条已删：`.side-item .dot` tokens 有完整尺寸与 text-2 ✅；但 `.tag-line .dot` **tokens 无基础尺寸** → 标签管理弹窗圆点可能不可见，建议在 style.css 补 `.tag-line .dot{width:9px;height:9px;border-radius:50%;background:var(--text-2)}` |
| 934–949 | 应用段 reduced-motion | 保留可（非必须） | ✅ 已随重写移除，tokens 全局兜底 |

**新 style.css 已再次确认**：`text-3` 用法 0 处、`outline:none` 0 处、`transition: all` 0 处；引用的 `--media-bg`/`--media-muted` 已由本任务补齐（此前是未定义变量 → 播放区背景会失效，实测已恢复 `rgb(0,0,0)`）。

### 4.4 生成物 / 同步（重要）
- `web/static/tokens.css` 已生成（847 行 / 52223 bytes，与源 `cmp` 一致）；`/static/tokens.css` 实测 HTTP 200。
- `web/static/theme.js` 已由 `tools/sync_tokens.sh` 从 `design/theme.js` 覆盖（`cmp` 一致）。
- **流程约束**：`design/design-tokens.css` 是唯一手写源；改完立即 `bash tools/sync_tokens.sh`（lead 22:22/22:23 直接改源后已由本任务补跑同步）。不要手改 `web/static/tokens.css`。
- 未定义变量全量扫描（web 全部 css/js/html）：**0 处缺失**（design/06 的 `--ink/--line/--muted` 是该页内联 `:root` 自定义，正常）。

---

## 5. 自检结果（命令 + 输出）

| # | 检查项 | 命令 | 结果 |
|---|---|---|---|
| ① | reduced-motion 存在 | `grep -n 'prefers-reduced-motion' design/design-tokens.css` | 命中 `@media (prefers-reduced-motion: reduce){`（§7 给出最终行号）✅ |
| ② | Inter 进 token | `grep -n 'Inter' design/design-tokens.css` | 命中 `--font-ui` / `--font-num` / tnum 注释 ✅ |
| ③ | 本任务新 token 全在浅色 `:root`，深色块 0 新增 | 解析 `:root[data-theme="dark"]` 块 | **0 命中** ✅ |
| ④ | 无裸色相 | Python 扫描全部 `#hex`/`rgb()/rgba()` | 彩色（通道差>12）= **0**；最大通道差 8（既有冷灰系，未改）✅ |
| ⑤ | 颜色 token 值未改 | 逐 token 比对 758→847 | 既有值仅 `--hatch-soft`（授权）；`--font-ui/--font-num`（任务要求）；新增 token 42 个（本任务 17 + lead splash 25）✅ |
| ⑥ | 无删除 token | 比对 token 名集合 | 删除 = [] ✅ |
| ⑦ | 同步脚本 | `bash tools/sync_tokens.sh` | `OK…` + `cmp` 通过（两份 847 行一致）；theme.js `cmp` 通过 ✅ |
| ⑧ | 未定义 CSS 变量 | 全量扫描 web css/js/html | **0** ✅ |
| ⑨ | 未越界改文件 | mtime 核对 | 本任务只写 4 个约定文件；style.css/index.html/app.js 改动均为 lead ✅ |

**Playwright 渲染验证（设计样张，Chromium 1366×768，`file://`；脚本一次性放 /tmp，未写入仓库）**：

- `design/02`：`.cand .cv .gletter.b` = 白底 + 墨字 + solid `rgba(0,0,0,.3)` 描边；`.a` = 墨底反白；`.c` = 白底墨字 **dashed**；选材搜索 220px；`.modal-box.large` 1120px；`.modal` 动画 `overlayIn` 240ms；`--font-ui` 以 `"Inter"` 开头；`--hatch-soft`= .10。
- `design/01`：`.star` 透明底/无边框/`padding:0`/20px/`line-height:1`；`.card-info .meta` 12px + `rgb(110,110,115)`；`.badge.gray` bg-3 + **text-1**；搜索 220px。
- `design/04`：旧样张的 `.side-ind` 内联 top/height 仍生效（`top:59px; height:21px; transform:none`）→ **旧 top/height 方案完全兼容**；工具行搜索 220px。
- reduced-motion 模拟：body transition `1e-05s`、modal `1e-05s`、skeleton `animation-name:none`、进度流动 `iteration-count:1`。
- **console errors：0**。

### 5.1 真实应用联调（lead 完成拆分后实测，http://127.0.0.1:8765）

- 样式表加载顺序：`/static/tokens.css` → `/static/style.css` ✅；`#app` 正常显示。
- 素材库：搜索 **220px**、侧栏 **240px**、logo 26px；卡片墙 11 张正常渲染。
- 爆款框架：`.fw-layout` 列宽 `340px 962px`；候选字母 b/c = **白底墨字**（c 虚线）、a = 墨底反白，叠在红/蓝/绿原色缩略图上清晰可读（A-06 生效）；`.side-ind` `top:43px; height:29px; transform:none` → app.js 旧方案零改动可用。
- 详情弹窗：`.video-box` 背景 `rgb(0,0,0)`（`--media-bg` 生效）、`.detail-side` 380px、`.modal-box` 1120px；`.star` 按钮复位生效。
- 出片任务：`.workspace` 列宽 `490px 812px`；失败行名称 `font-weight:600` ✅。
- 深色主题：`data-theme=dark` 正常，`--hatch-soft = rgba(255,255,255,.10)` ✅。
- **console errors = 0，HTTP ≥400 = 0**（唯一 404 为样例素材 `/api/media/13/file` 不存在，属库数据，与样式无关）。

---

## 6. 未做 / 边界 / 风险（供 lead 决策）

1. **C-21 `.card.anim-in` 未处理**：在 `web/index.html` 的 `v-for` 卡片上，属 lead 范围；tokens 的 `.anim-in` 类保留给设计样张使用。
2. **`.kindbadge.clip`（tokens:439）仍有可读性风险**：透明底 + 白字 + 白虚线，叠在**素材原色**缩略图上（`.kindbadge.video` 不透明浅底墨字、`.dur` 黑底白字均 OK）。lead 补充说“不用动”，但按 A-06 同一逻辑，亮色画面可能读不清。建议（未做，等产品确认）：加半透明黑底仅做可读性底板，或改为不透明底。
3. **应用段残留 11px 次级文字**（text-2 已达标颜色，但字号 <12px）：`.fw-row .fw-meta`、`.sum-row .txt`、`.task-row .t-actions .note`。建议 lead 顺手升 `var(--fs-12)`（2 行）。
4. **应用侧栏指示条对齐**：新 style.css 删除了 `.side-ind{left:10px}` 覆盖，tokens `left:0` 使指示条在容器左缘、与条目左缘差 10px（实测 ind.x=0 / item.x=10）。若要与条目左缘对齐，建议在 style.css 补 `.side-ind{left:10px}` 一行（应用专属布局，不适合放进共享 tokens）。
5. **`.tag-line .dot` 样式缺失**：新 style.css 删除了原 `.side-item .dot,.tag-line .dot` 覆盖；tokens 只定义了 `.side-item .dot` 的完整尺寸。标签管理弹窗圆点可能不可见，建议补 `.tag-line .dot{width:9px;height:9px;border-radius:50%;background:var(--text-2)}`。
6. **`.badge.amber` / `.badge.violet`** 是透明底 + `text-2`：在 `bg-1/bg-2` 上 5.07 合规，**不要放在 `bg-3` 上**（4.30 禁止组合）；已按 C-06 修掉唯一的 bg-3 实底徽标（`.badge.gray`）。
7. **C-08（P3）残留裸值未收敛**（本任务范围外，避免改既有视觉值）：`.btn-primary` 投影 `rgba(0,0,0,.18)/.25`、`.card.missing .miss` 投影、圆角 7/5/8px（`.gletter`/`.check .box`/`.swap-box`/`.p-thumb`）、`.stepper button{font-size:15px}`、`.tag-add{width:140px}`、`.chips-edit{max-width:280px}` 等。建议下一轮 P3 统一。
8. **`--layout-h-offset` 目前未被引用**：lead 已改用 flex 布局；token 保留作备选，不需要可下轮删除。
9. **design/04 的 `.side-ind`**：样张仍用本地 top/height + 内联值（fixer-drafts 正在改 04，本次实测兼容、无需协调）；若他们把样张改成 transform，需回头同步 tokens 契约。
10. **文件头版本未动**（仍 `v6，2026-12-05`）：避免与 DESIGN 文档映射（v2.5 ↔ tokens v6）冲突；如需升 v7 由 doc owner 统一决定。
11. 设计样张字体回退（无 Inter woff2 → 系统字体）是**预期行为**，不算缺陷。

---

## 7. 变更行号索引（当前 847 行版本，2026-12-05 22:24）

| 行 | 变更 |
|---|---|
| 59 / 170 | `--hatch-soft` .06→.10（浅/深） |
| 69 起、115 起 | **lead 并发**：品牌开屏颜色/尺寸/时序 token（不属本任务） |
| 88–89 | 新增 `--media-bg` / `--media-muted` |
| 99–102 | 字体栈加 `"Inter"`（注释 99–100、变量 101–102） |
| 130–146 | 新增 15 个布局/弹窗 token（§1.1） |
| 194–195 | 数字等宽 tnum 规则新增 |
| 232 | `.brand` 历史类注释 |
| 269 | `.panel-title small` text-3→text-2 |
| 306 | `.link-btn` 新增 |
| 323 / 379–380 | `.input,.select` / `.stepper input` 删 `outline:none`；`.stepper button svg` 新增 |
| 342–344 | `.search-wrap` 宽 token + input 撑满 |
| 405 | `.badge.gray` text-2→text-1 |
| 427 / 465 / 635 / 692 | 组件 `background:#000` → `var(--media-bg)`（同值） |
| 457 | `.card-info .meta` 11→fs-12 |
| 473–477 | 候选 a/b/c 字母不透明底板（A-06） |
| 510 / 515 | `.slot-num` / `.slot-count` → text-2（后者 fs-12） |
| 572–573 | 进度条 width 例外注释 |
| 588 / 593 / 598–599 | 失败行加粗 / `.t-name .m` 12px+text-2 / `.task-row .badge` 紧凑版 |
| 640 / 697 / 725 / 761 | 信息文字升 text-2/12px（seg.m / pick.meta / empty.d / tab.count） |
| 646–661 | 遮罩 `overlayIn` + 弹窗宽度 token + `.modal-box.confirm` |
| 683 | `.picker-filters .search-wrap` 250→var(--search-w) |
| 727 / 826 | loading-grid / grid-16 用 `--grid-card-min` |
| 768 / 784 / 796 / 800 | side-title / side-item em / stats-box 信息文字 → text-2 |
| 791–793 | `.side-ind` 保持 top/height + 例外注释 |
| 804 / 808–809 | toolbar 搜索 token / pager 数字与图标 token |
| 813 / 816 | `.dl label` / `.edit-row > label` → text-2 |
| 817–818 | `.star` 按钮复位 + `:focus-visible` |
| 835–846 | prefers-reduced-motion 全局兜底 |

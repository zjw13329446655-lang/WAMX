# WAMX v3.0 · tokens 执行报告（v7）

> 执行者：`v3-tokens`（lead 子代理）　时间：2026-12-06 01:2x　共享任务：task-7
> 唯一实现契约：`docs/v3.0-实现规格-2026-12-06.md` §1 / §2 / §5（含 lead 01:13「火焰最终版」修正 + 01:18「收尾 3 条」）。
> 视觉参考：`work/ui-shots/redesign/mat-reco-light.png`、`mat-reco-dark.png`、`mat-flame-frames.png`、`design/08-配色与材质-对比.html`（01:13 版火焰 CSS）。

## 0. 交付与写范围

| 文件 | 状态 | 说明 |
|---|---|---|
| `design/design-tokens.css` | ✅ 已改（唯一手写源，1132 行 / 69,150 B） | §1 token + §2 组件类 + §5 火焰全部落地 |
| `web/static/tokens.css` | ✅ 脚本生成 | `bash tools/sync_tokens.sh` 生成，`cmp` 与源一致 |
| `web/static/theme.js` | 未改（脚本同步副本） | 注入点 `.topbar-actions` 在 `.rail-foot` 上可用，已验证 |
| `tools/sync_tokens.sh` | 未改 | 现有 cp+cmp 流程够用，无需调整 |
| `work/audit/v3-tokens-report.md` | ✅ 本报告 | |

写范围之外的文件（DESIGN.md / 样张 / web/index.html / style.css / app.js）**一行未改**；并发期间 token 文件落地后已重跑同步（web/static/tokens.css 与源逐字节一致）。

---

## 1. Token 变更（`design/design-tokens.css`，行号为最终文件）

### 1.1 新增颜色

**品牌绿**（只有 5 阶 + 语义值；唯一允许彩色，不进深色块 —— L42–49）

| Token | 值 | 用途 |
|---|---|---|
| `--brand-50` | `#F4FFD9` | 品牌绿最浅阶（品牌页/样张色板） |
| `--brand-300` | `#DDFC8E` | 浅阶 |
| `--brand-500` | `#C9F45B` | 主荧光绿：深色主题绿字/光效、统计卡圆点 |
| `--brand-600` | `#B4E83C` | 中深阶 |
| `--brand-700` | `#4A6308` | **浅色主题绿字**（`--brand-text` 在浅色下的值，白底 4.92:1；DESIGN 复核 6.82，见 §5.7） |
| `--brand-ink` | `#1D1D1F` | 绿底上的字（两主题一致） |
| `--brand-text` | `var(--brand-700)` | 主题化绿字；深色块覆盖为 `var(--brand-500)`（L202，深色 15.6:1） |
| `--glow-brand` | `rgba(201,244,91,.55)` | 品牌绿光晕（统计卡圆点 box-shadow、火焰辅助） |
| `--flame-a` | `#C9F45B` | 火焰外圈品牌绿 |
| `--flame-b` | `#96E83C` | 火焰中圈绿 |
| `--flame-c` | `rgba(223,255,143,.55)` | 火舌半透明层（多层渐变主色） |
| `--flame-core` | `rgba(223,255,143,.95)` | **规格 §1 未列、实现补充**：火舌中心白绿 core（§5 最终形态「中心偏白绿」必需；DESIGN v7 Colors YAML 已收录该名） |

**黑面**（两主题一致，不进深色块 —— L52–53）

| Token | 值 | 用途 |
|---|---|---|
| `--ink-card` | `#101014` | 黑色统计卡底（降级时也做轨实底） |
| `--ink-card-2` | `#1A1A1F` | 黑卡顶部渐变（14→24 半径卡面微亮） |
| `--ink-card-line` | `rgba(255,255,255,.10)` | 黑卡描边 |
| `--ink-text` | `#F5F5F7` | 黑卡数字（17.43:1） |
| `--ink-text-2` | `rgba(255,255,255,.56)` | 黑卡标签/次级（6.43:1） |

**壳层玻璃**（L79–82；深色块只放覆盖值 L203–204）

| Token | 浅色 | 深色（L203–204） | 用途 |
|---|---|---|---|
| `--glass-rail-bg` | `rgba(10,10,14,.54)` | `rgba(5,6,8,.55)` | 图标轨玻璃底 |
| `--glass-side-bg` | `rgba(255,255,255,.46)` | `rgba(16,16,20,.50)` | 分组筛选栏玻璃底 |
| `--glass-blur-strong` | `blur(28px) saturate(170%)` | 同 | 轨 + 筛选栏 blur（内容区/卡片不透明，不用玻璃） |

### 1.2 半径 / 布局（改既有值 + 新增）

| Token | 原值 | 新值 | 用途 | 行 |
|---|---|---|---|---|
| `--r-1` | `6px` | **`8px`** | 小角标 / `.mini` 按钮 | L130 |
| `--r-2` | `10px` | **`14px`** | 输入 / 行 / `.rail-btn` / `.rail-brand` | L131 |
| `--r-3` | `12px` | **`14px`** | 列表 / 胶囊块 / 日志 | L132 |
| `--r-4` | `16px` | **`24px`** | 卡片 / 黑色统计卡 | L133 |
| `--r-5` | `20px` | **`28px`** | 面板 / 弹窗 | L134 |
| `--r-6` | — | **`30px`**（新增） | 应用窗口（桌面壳；浏览器内 `.app-shell` 铺满视口不模拟外框） | L135 |
| `--r-pill` | `999px` | 不变 | 胶囊 | L136 |
| `--rail-w` | — | **`56px`**（新增） | 图标轨宽 | L159 |
| `--panel-w` | — | **`240px`**（新增） | 筛选栏宽（新代码只用它） | L160 |
| `--sidebar-w` | `240px` | **`var(--panel-w)`** | 兼容别名，旧样张/旧代码继续可用 | L164 |
| `--topbar-h` | `56px` | 不变 | 旧 `.topbar` 保留定义（产品界面不再使用） | L157 |

> 半径改值后既有组件（按钮/输入/卡片/弹窗/任务行/日志/进度条/徽标）自动继承新档位；只改 token、未新增随手圆角值（rail 用 `--r-2`=14，与 DESIGN v7 §Shapes 一致）。

---

## 2. 组件类（新增 / 改造，均在 tokens 内，样张与 web 共用）

### 2.1 新增外壳段（L251–356）

| 类 / 选择器 | 行 | 关键规则 |
|---|---|---|
| `.app-shell` | L256 | `display:flex; height:100vh; background:var(--bg-0); overflow:hidden` |
| `.main-col` | L257 | `flex:1; min-width:0; display:flex; flex-direction:column` |
| `.page` | L258 | `flex:1; min-height:0; display:flex; flex-direction:column` |
| `.rail` | L264 | `--rail-w` 宽、深色玻璃 `--glass-rail-bg` + `--glass-blur-strong`、右 1px `rgba(255,255,255,.10)`、`inset 0 1px 0 rgba(255,255,255,.14)` 顶部高光、纵向 flex、`z-index:20`；注释要求透显模式衬实底/提高不透明度 |
| `.rail-brand` | L273 | 34×34、`--r-2`、浅色黑底（`var(--text-1)`）；`img` 21×21 反白（黑稿资产），`img[src*="white"]` 自动不反相；`svg` 21×21 白色；深色主题透明底（L282） |
| `.rail-nav` | L283 | 纵向 flex、居中、gap 4 |
| `.rail-btn` | L284 | 40×40、`--r-2`、图标 20、未选中 `rgba(255,255,255,.78)`、hover 8% 白 + 白图标、选中 `[aria-current="page"]`/`.on`/`.active` = 16% 白 + 白图标（**不加绿色**） |
| `.rail-sep` / `.rail-spacer` / `.rail-foot` | L294–297 | 分隔线 22×1 `rgba(255,255,255,.14)` / `flex:1` / 纵向 flex（内含 `.topbar-actions`，theme.js 注入的主题切换按钮自动落在轨底） |
| `.rail .btn-icon, .rail .theme-toggle` | L299–304 | 轨内工具按钮统一 40×40、`--r-2`、透明底、白 78% 图标 |
| `.side-panel` | L307 | `--panel-w` 宽、`--glass-side-bg` + blur、右 1px `--line-1`、纵向 flex、`min-height:0` |
| `.side-head` | L314 | padding 16 14 6、h1 20/600、`.meta` 12 `--text-2` |
| `.side-scroll` | L317 | `flex:1; min-height:0; overflow-y:auto; padding:6px 10px 8px` |
| `.side-foot` | L318 | `flex:none; padding:10px 12px 14px`（14px 底部留白 = 卡下火焰可见区） |
| `.content-head` | L321 | `min-height:60px`、白底 `--bg-1`、下 1px `--line-1`、`padding:12px 20px`、flex + wrap、`.search-wrap` 220、`.right{margin-left:auto}` |
| `.content-sub` | L329 | 12px `--text-2`、`padding:10px 20px 8px`、`.right` 靠右 |
| `.content-body` | L334 | `flex:1; min-height:0; overflow-y:auto; padding:4px 20px 20px` |
| 焦点环 | L338–342 | `.rail :focus-visible` = 2px `rgba(255,255,255,.65)` 白环 + `0 0 0 4px rgba(201,244,91,.28)` 绿光；`.side-panel :focus-visible` = 全局墨色环 + 绿光外晕；文件内**无任何 `outline:none`**（自检 §5.5） |
| 玻璃降级 | L346–355 | `@supports not((backdrop-filter…) or (-webkit-backdrop-filter…))` → `.rail` 实底 `var(--ink-card)`、`.side-panel` 实底 `var(--bg-1)`；`@media (prefers-reduced-transparency:reduce)` 同样回退 **且火焰 `display:none`** |

### 2.2 筛选栏行 / 黑统计卡（改造，L906–986）

| 选择器 | 行 | 关键规则 |
|---|---|---|
| `.side-title` | L908 | 11px/500 + 0.04em、`--text-2`（**收尾修正**：玻璃面信息文字，禁用 text-3）、padding 14 8 5 |
| `.side-title .mini` | L913 | 22×22、`--r-1`、`--text-2`（交互图标 ≥3:1）、hover `--text-1` |
| `.side-item` | L923 | **高 36**、`--r-2`(14)、gap 9、`padding:0 10px`、默认 `--text-2`、hover `--text-1`+`--accent-bg`、图标 17 |
| `.side-item .n` / `em` | L935 | 12px `--font-num` `tnum`、`--text-2`（**收尾修正**；`.n` 新类名，`em` 保留旧 DOM） |
| `.side-item.active` | L944 | `--accent-bg` 底 + `--text-1` + `font-weight:500` + **左侧 3px 指示条**（`::before`，L945）+ `isolation:isolate; overflow:visible`（火焰宿主） |
| `.side-item.active .n` | L951 | `--text-2` |
| `.side-item.add` | L953 | 幽灵行 `--text-3` + 14px 加号、hover `--text-1`（§2 / DESIGN v7 明确 .add 可用 text-3） |
| `.stats-box` | L965 | 黑色重点卡：`--ink-card`→`--ink-card-2` 渐变底、`--ink-card-line` 边、`--r-4`(24)、padding **14 8 12**、`position:relative; isolation:isolate; overflow:visible`、中性柔影 |
| `.side-foot .stats-box` | L973 | 去掉旧 `margin:14px`（间距由 side-foot 控） |
| `.stats-box .t` | L974 | 11px `--ink-text-2`；`::before` = 6px 品牌绿点 + `0 0 10px var(--glow-brand)` 微光（L978） |
| `.stats-box .cell b` | L984 | 16px/600 `--font-num` `tnum`、`--ink-text` |
| `.stats-box .cell span` | L985 | 11px `--ink-text-2` |
| `.side-ind` | L959 | 旧 JS 定位指示条**保留定义**兼容旧 DOM；新代码用 `.side-item.active::before` |

> 既有组件（`.btn` / `.card` / `.input` / `.modal` / `.task-row` / `.badge` / `.log-pane` / `.progress` / `.toast` / `.empty` 等）只自动继承新半径/新 token，未改规则语义；`.topbar` / `.brand` / `.nav-tab` / `.page-head` / `.toolbar` / `.side-group` 保留定义兼容历史样张。

---

## 3. 火焰最终实现（§5 最终版；L1020–1087）

层级思路：**火焰在文字层之下** —— 宿主行/卡 `isolation:isolate`，伪元素 `z-index:-1`（负 z 层在宿主背景之后、in-flow 文字之前绘制，文字天然在上）；黑卡本体背景不透明，卡面不显火焰，只从下边缘/圆角外露出绿焰；行火焰贴行下边缘、不进入行内文字区。

```css
/* 共用层 */
.flame, .side-item.active::after, .stats-box::after {
  content:""; position:absolute; pointer-events:none; z-index:-1;
  transform-origin:50% 100%; will-change:transform;
}
/* ① 选中筛选行：行下边缘小火焰（bottom:-10，高 18，blur 6，6.5s） */
.side-item.active::after {
  left:10%; right:10%; bottom:-10px; height:18px;
  background-image:
    radial-gradient(46% 100% at 50% 100%, var(--flame-core) 0%, var(--flame-c) 40%, transparent 78%),
    radial-gradient(22% 80% at 30% 100%, var(--flame-c) 0%, transparent 75%),
    radial-gradient(22% 80% at 72% 100%, var(--flame-c) 0%, transparent 75%);
  filter:blur(6px);
  animation:flame-breathe 6.5s ease-in-out infinite alternate;
}
/* ② 黑统计卡：卡下边缘/背后较大火焰（bottom:-14，高 44，blur 8，8.5s） */
.stats-box::after {
  left:2%; right:2%; bottom:-14px; height:44px;
  background-image:
    radial-gradient(40% 100% at 46% 100%, var(--flame-core) 0%, var(--flame-c) 38%, transparent 66%),
    radial-gradient(58% 100% at 46% 100%, var(--flame-a) 0%, var(--flame-b) 48%, transparent 80%),
    radial-gradient(20% 90% at 20% 100%, var(--flame-c) 0%, transparent 78%),
    radial-gradient(20% 90% at 74% 100%, var(--flame-c) 0%, transparent 78%),
    radial-gradient(14% 70% at 58% 100%, var(--flame-c) 0%, transparent 75%);
  filter:blur(8px);
  animation:flame-lick 8.5s ease-in-out infinite alternate;
}
/* 通用元素：<span class="flame"></span>，可自定义 --flame-x/-bottom/-h/-blur/-anim */
.flame { left:var(--flame-x,10%); right:var(--flame-x,10%); bottom:var(--flame-bottom,-10px);
  height:var(--flame-h,18px); filter:blur(var(--flame-blur,6px));
  animation:var(--flame-anim, flame-breathe 6.5s ease-in-out infinite alternate); }

/* 关键帧：只动 transform / opacity；周期 6.5s / 8.5s，ease-in-out infinite alternate */
@keyframes flame-breathe {
  0%   { transform:scaleY(.88) translateY(1px) translateX(-1.5px) skewX(-1.5deg); opacity:.66; }
  45%  { transform:scaleY(1.20) translateY(-1px) translateX(1.5px) skewX(2deg); opacity:.88; }
  100% { transform:scaleY(.96) translateY(0) translateX(0) skewX(-.5deg); opacity:.76; }
}
@keyframes flame-lick {
  0%   { transform:scaleY(.86) translateY(2px) translateX(-2px) skewX(-2deg); opacity:.62; }
  40%  { transform:scaleY(1.22) translateY(-2px) translateX(2px) skewX(2.6deg); opacity:.86; }
  100% { transform:scaleY(.98) translateY(0) translateX(-1px) skewX(-1deg); opacity:.72; }
}
/* 页面不可见暂停：web 在 visibilitychange 时给 html/body 加/去 .app-hidden */
.app-hidden .flame,
.app-hidden .side-item.active::after,
.app-hidden .stats-box::after { animation-play-state:paused; }
```

降级三件套（均已落）：
- `prefers-reduced-motion: reduce` → L1127–1130 火焰 `animation:none !important; opacity:.85; transform:none`（保留静态渐变，无残留动画）。
- `prefers-reduced-transparency: reduce` → L350–355 轨/筛选栏实底 + 火焰 `display:none`。
- `.app-hidden` → 上述暂停规则（已验证计算样式 `animation-play-state: paused`）。

> ⚠️ 给样张/web 执行者的注意：`.stats-box` **不要再覆写 `overflow:hidden`**，否则卡下缘火焰会被裁掉；黑色卡面已靠不透明背景保证卡内不显火焰。`.side-item.active` 同样需要 `isolation:isolate; overflow:visible`（tokens 已写，勿在 style.css 里覆盖成 `overflow:hidden`）。

---

## 4. 视觉核对（headless Chrome 1366×768，临时预览，未落盘）

用 `design/design-tokens.css` 搭最小新壳（rail + side-panel + content-head/sub/body + 黑统计卡）在 Chrome headless 渲染浅/深两版，与 `mat-reco-light.png` / `mat-reco-dark.png` / `mat-flame-frames.png` 对照：

- 浅色：轨 56 深色玻璃（合成 ≈ `#767679`）、品牌块黑底白 W、选中导航 16% 白、筛选栏 240 浅玻璃（合成 `#fafafb`）、选中行淡底 + 左 3px 指示条 + 行下绿焰、内容页头 60 白底、4 列卡片墙（内容宽 1070 → 4 列）、黑统计卡 + 卡下绿焰；与 mock 一致。
- 深色：`data-theme="dark"` 下 `--brand-text` 变 `#C9F45B`、轨玻璃 `rgba(5,6,8,.55)`、筛选栏 `rgba(16,16,20,.50)`，火焰/黑卡表现与 mock 一致。
- 火焰纵向像素剖面（浅色统计卡，列平均）：mock 卡内自底向上 18px 起绿、卡下亮绿带 13px；本次实现卡内 ~19px、卡下 ~14px（与 mock 差 1–2px，源于卡高差异），强度曲线同量级。
- reduced-motion（`--force-prefers-reduced-motion`）下计算样式 `animation-name:none`，火焰静态可见。

---

## 5. 自检结果（全部通过）

### 5.1 `cmp` 同步
```
$ bash tools/sync_tokens.sh
OK: design/design-tokens.css -> web/static/tokens.css (+ theme.js)
$ cmp design/design-tokens.css web/static/tokens.css
cmp: OK (identical)          # 逐字节一致
```

### 5.2 无彩色相除品牌绿
正则抽取全文件 `#hex`/`rgb()/rgba()`，按 hue 差 >12 判彩色：**结果只有品牌绿族**（`#F4FFD9 / #DDFC8E / #C9F45B / #B4E83C / #4A6308 / #96E83C / rgba(201,244,91,…) / rgba(223,255,143,…)`），其余全是黑白灰 rgba（`0,0,0` / `255,255,255`）与既有 `--log-*` / `--thumb-chip-*` 等中性色。无红/蓝/黄/紫等第二色相。

### 5.3 无未定义变量
- 全文件声明 155 个 `--*`，`var()` 引用无 fallback 的必需变量：**required-undefined = NONE**。
- 5 个「可选」未声明变量 `--flame-x / --flame-bottom / --flame-h / --flame-blur / --flame-anim` 均**带 fallback 默认值**，属 `.flame` 通用元素的定制 API（不设也能工作）。
- 声明未使用 token（如 `--brand-300 / --r-6 / --sidebar-w`）供样张/web/桌面壳消费，属预期。

### 5.4 `reduced-motion` / 暂停 / 透明降级 grep
```
L1119  @media (prefers-reduced-motion: reduce){
L1127    .flame, .side-item.active::after, .stats-box::after {
L1128      animation:none !important; opacity:.85; transform:none; }
L350   @media (prefers-reduced-transparency: reduce){ … 火焰 display:none }
L1085  .app-hidden .flame, .app-hidden .side-item.active::after, .app-hidden .stats-box::after { animation-play-state:paused; }
```
计算样式验证（headless）：强制 reduced-motion 时 `animation-name:none`；给 body 加 `.app-hidden` 后两处火焰 `animation-play-state:paused`。

### 5.5 `:focus-visible` 不被覆盖
全文件 `outline:none` 出现次数 **0**；焦点规则顺序全局 `:focus-visible` 在前、特化规则在后。计算样式验证：Tab 到轨内按钮时 `outline:2px solid rgba(255,255,255,0.65)` + `box-shadow:0 0 0 4px rgba(201,244,91,0.28)`，且 `:focus-visible` 匹配为 true。

### 5.6 火焰动画属性
`@keyframes flame-breathe / flame-lick` 仅含 `transform`（scaleY/translateY/translateX/skewX）与 `opacity`，无宽高/位置关键帧；周期 6.5s / 8.5s ∈ 6–9s；`will-change:transform`；动画透明度 .62–.88（§5 .45–.88 / 规格 .55–.9 区间内）。

### 5.7 对比度复核（自算，按最终合成色）

| 组合 | 比例 | 门槛 | 结论 |
|---|---|---|---|
| `--text-2 #6E6E73` / 浅色玻璃筛选栏（合成 `#FAFAFB`） | **4.86:1** | 信息文字 ≥4.5 | ✅（`.side-title` / `.n` 已改 text-2） |
| `--text-3 #A1A1A6` / 浅色玻璃 | 2.47:1 | — | ❌ 仅装饰，已不用于分组标题/计数 |
| 轨未选中图标 `rgba(255,255,255,.78)` / 轨玻璃叠应用底（合成 `#767679`） | **3.46:1** | 图标 ≥3 | ✅（原 .62 = 2.79 ❌，按 lead 修正 .78） |
| 黑卡数字 `#F5F5F7` / `#101014` | **17.43:1** | 正文 ≥4.5 | ✅ |
| 黑卡标签 `rgba(255,255,255,.56)` / `#101014` | **6.43:1** | ≥4.5 | ✅ |
| `--brand-500 #C9F45B` / `#0A0A0E`（深色绿字） | 15.63:1 | ≥4.5 | ✅ |

> 注：§3 表登记「`#4A6308`/白 4.92」与 DESIGN v7 登记的 6.82、本次复算 6.82 存在差异（规格表与实测口径不同），tokens 只落值；数值口径由 DESIGN 报告统一（不在 tokens 范围内改）。

### 5.8 浏览器计算样式 smoke test（Chrome headless，最终文件）
- token：`--r-1:8px`、`--r-2:14px`、`--r-6:30px`、`--rail-w:56px`、`--panel-w:240px`；深色 `--brand-text:#C9F45B`、`--glass-rail-bg:rgba(5,6,8,.55)`、`--glass-side-bg:rgba(16,16,20,.50)`。
- `.side-item`：高 36px / radius 14px / 默认 text-2；`.side-item.active` 有 `::before` 3px 指示条。
- `.stats-box`：radius 24px、padding 14px 8px 12px、`isolation:isolate`、黑面渐变、border `rgba(255,255,255,.1)`；数字 16px `#F5F5F7` tnum、标签 11px `rgba(255,255,255,.56)`。
- `.rail`：宽 56、`backdrop-filter:blur(28px) saturate(1.7)`、右描边白 10%、inset 高光；`.rail-btn` 40×40 / radius 14 / 图标色 `rgba(255,255,255,.78)`。
- `.side-panel`：240 宽、玻璃底、右 1px line；`.content-head` min-height 60 / padding 12 20 / 白底；`.content-body` padding 4 20 20 且纵向滚动。
- `.app-hidden` 暂停、reduced-motion 静态：见 §5.4。

---

## 6. 其他执行者可直接使用的接口清单

### 6.1 Token（`var(--*)`；浅/深由 `data-theme` 自动切换）
- **品牌绿**：`--brand-50 / --brand-300 / --brand-500 / --brand-600 / --brand-700 / --brand-ink / --brand-text / --glow-brand / --flame-a / --flame-b / --flame-c / --flame-core`
  - 绿字用 `--brand-text`（浅色深绿、深色荧光绿）；绿底黑字用 `--brand-ink`；光晕用 `--glow-brand`。
  - 规则：品牌绿只做品牌/选中/光效，不做状态语义；禁止绿字/绿描边放白底。
- **黑面**：`--ink-card / --ink-card-2 / --ink-card-line / --ink-text / --ink-text-2`（黑卡、轨降级实底、黑色主按钮可用）。
- **玻璃**：`--glass-rail-bg / --glass-side-bg / --glass-blur-strong`（**只用** `.rail` 与 `.side-panel`；内容区/卡片/弹窗不透明）。
- **布局**：`--rail-w`(56) / `--panel-w`(240) / `--sidebar-w`(兼容别名=panel-w)；半径 `--r-1`(8) / `--r-2`(14) / `--r-3`(14) / `--r-4`(24) / `--r-5`(28) / `--r-6`(30) / `--r-pill`。

### 6.2 组件类（tokens 已带样式，样张/web 只需写结构 + 最少覆写）
```
.app-shell > .rail + .side-panel + .main-col
.rail: .rail-brand / .rail-nav / .rail-btn / .rail-sep / .rail-spacer / .rail-foot
.side-panel: .side-head(h1+.meta) / .side-scroll / .side-foot
筛选分组: .side-title(内含 .mini) / .side-item(.active/.add) / .side-item .n / .side-item .dot / .side-item .del(旧)
内容区: .main-col > .page > .content-head(.right) + .content-sub(.right) + .content-body
统计卡: .side-foot > .stats-box > .t + .nums > .cell(b+span)
火焰: 自动（.side-item.active::after / .stats-box::after），无需额外元素；也可用 .flame 元素
暂停: html/body 加 .app-hidden
```

### 6.3 结构 / 行为约定（避免踩坑）
1. **rail 标记**：3 个 `.rail-btn` 用 `aria-label` + `title`，当前视图 `aria-current="page"`；图标内联 SVG 24 视框 / 1.8 描边 / 圆头 / `currentColor` / `aria-hidden="true"`。轨底动作放进 `.rail-foot.topbar-actions`（theme.js 会自动把主题切换按钮注入这里）。
2. **W 标**：`<a class="rail-brand" href="…"><img src="logo/wamx-mark-sq-64.png" alt="WAMX"></a>`（黑稿自动反白；若用 `wamx-mark-white*.png` 白稿，tokens 用 `[src*="white"]` 判断不反相）。品牌块 34×34、浅色黑底/深色透明底已写好。
3. **筛选行**：`.side-item` 内结构建议 `<svg> + <span>名称</span> + <span class="n">计数</span>`；幽灵行加 `.add` 类。当前行加 `.active`（自动出左 3px 指示条 + 行下火焰，**不要**再手动加旧 `.side-ind`）。
4. **黑统计卡**：`<div class="side-foot"><div class="stats-box"><div class="t">库统计</div><div class="nums"><div class="cell"><b>{{n}}</b><span>成片</span></div>…</div></div></div>`；`.t` 为空时只显示品牌绿圆点。**不要覆写 `.stats-box{overflow:hidden}`**，否则卡缘火焰被裁。
5. **页面切换**：web 用 v-if/v-show；样张用 `body[data-page]` + `.page` 显隐。`.app-shell` 浏览器内铺满视口（不模拟窗口外框，`--r-6` 30 只给桌面壳）。
6. **玻璃降级**：`@supports` / `prefers-reduced-transparency` 已内置；不要在 style.css 再写一套。
7. **焦点环**：`.rail :focus-visible` 已特化白环+绿光、`.side-panel :focus-visible` 加绿光外晕；其他面按全局墨色环。任何地方**不得**写 `outline:none` 覆盖。
8. **火焰暂停（web）**：`document.visibilitychange` 时 `document.documentElement/body.classList.toggle('app-hidden', document.hidden)`；桌面壳失焦同样处理。
9. **旧类兼容**：`.topbar/.brand/.nav-tab/.page-head/.toolbar/.side-group/.side-ind` 定义保留（历史样张/文档引用），新代码不要再用；`--sidebar-w` 只作兼容别名，新代码用 `--panel-w`。
10. **DESIGN v7 散文里的 `--surface / --primary / --accent-soft`** 是语义名（DESIGN YAML colors），CSS 实际 token 分别为 `--bg-1 / --btn-black / --accent-bg`；tokens 未新增别名（如 lead 要求统一可后补）。

---

## 7. 偏差 / 待确认（已在实现中标注，供 lead/design-doc 决策）

| # | 事项 | 处理 |
|---|---|---|
| 1 | 规格 §2 `.stats-box` 写「overflow hidden」，与 §5 最终版（火焰在卡下缘/背后露出）冲突 | 按 §5 + lead 01:13 消息 → `overflow:visible`，卡面靠不透明背景隔绝火焰；注释已写明原因 |
| 2 | 规格 §2 写 `.rail-btn` radius 16，但 §1.2 半径档无 16（8/14/24/28/30） | 取 `--r-2`(14)，与 DESIGN v7 §Shapes「图标轨内控件用 14」一致 |
| 3 | `--flame-core` 为规格 §1 未列的新增 token | 保留（§5 中心白绿 core 必需）；DESIGN v7 Colors YAML 已收录同名；本报告 §1.1 说明用途 |
| 4 | DESIGN.md v7 正文 L402 仍写轨未选中 `rgba(255,255,255,.62)`，与 Accessibility「≥72%」/lead 修正冲突 | tokens 已按 lead 指示改 `.78`（3.46:1）；建议 design-doc 同步 L402 |
| 5 | `.side-item.add` 幽灵行用 `--text-3`（对比 2.47） | 按 §2 + DESIGN v7「.add 可用 text-3（非信息）」保留；如按交互元素门槛要求可一行改 text-2 |
| 6 | `.side-title .mini`（22px 加号，交互）原 `--text-3` | 已额外提到 `--text-2`（交互图标 ≥3:1），与 lead「装饰才留 text-3」一致 |
| 7 | 旧 `.side-item .del`（hover 删除按钮）仍 `--text-3` | 保留旧组件行为未动；如需统一 a11y 门槛可后续统一提 text-2 |
| 8 | reduced-transparency 无法用 headless 模拟（Chrome 无对应 flag） | 规则已落（L350–355，含火焰 display:none）；建议样张/web 交付时在系统「降低透明度」下人工验收一次 |
| 9 | 火焰透明度区间：规格 §5 写 .55–.9，DESIGN v7 写 .45–.88 | 关键帧取 .62–.88，同时满足两处口径 |

---

## 8. 复现自检命令

```bash
cd "/Users/zhoujiawen/Documents/deepseek-harness/ai自动混剪"
# 1) 同步 + cmp
bash tools/sync_tokens.sh && cmp design/design-tokens.css web/static/tokens.css
# 2) 彩色值（结果应只有品牌绿族）
python3 - <<'PY'
import re
css=re.sub(r'/\*.*?\*/','',open('design/design-tokens.css',encoding='utf-8').read(),flags=re.S)
vals=set(re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)',css))
def span(v):
    if v.startswith('#'):
        h=v[1:]; h=''.join(c*2 for c in h) if len(h)==3 else h; h=h[:6]
        p=[int(h[i:i+2],16) for i in (0,2,4)]
    else:
        p=[float(x.strip('%')) for x in re.findall(r'[\d.]+%?',v)[:3]]
    return max(p)-min(p)
print(sorted(v for v in vals if span(v)>12))
PY
# 3) 未定义必需变量 / reduced-motion / outline:none
grep -n "prefers-reduced-motion\|prefers-reduced-transparency\|app-hidden" design/design-tokens.css
grep -n "outline:none\|outline: none" design/design-tokens.css || echo "none"
# 4) 浏览器计算样式冒烟（需本机 Chrome）：临时预览页见报告 §4/§5.8
```

---

## 9. 结论

§1 全部 token、§2 全部组件类、§5 最终火焰（含 reduced-motion / reduced-transparency / `.app-hidden` 三降级）已落地；`bash tools/sync_tokens.sh` 跑通且 `cmp` 逐字节一致；自检 8 项通过。**其他执行者现在可直接引用 §6 的 token/类名清单开工**；如推翻 §7 任一条，只需改 `design/design-tokens.css` 一处并重跑同步脚本。

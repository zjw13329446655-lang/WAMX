# 搜索框「聚焦态」方案样张（2026-12-11）

> 产品反馈：素材库 / 音乐库的搜索框**聚焦后出现一个「待输入的大黑框」**，太丑，要换选中样式；先出样张，拍板后再执行。
> 本轮**生产代码未改**（只做样式覆盖样张）。

![浅色 · 壁纸底对比](compare-light-window.png)

## 1. 现状根因

- 全局焦点环规范（`design/design-tokens.css`）：
  `:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px; }`（浅色墨 65% / 深色白 65%）。
- 页头搜索框结构是 `span.search-wrap`（220×36 玻璃胶囊）内嵌 `input`（透明底、34px 高、圆角 14px、宽度 172）。
- 聚焦时 outline 画在 **input** 上 → 在胶囊内部形成一个深色圆角大框（形状与胶囊不符，像「错误框」）。
- 弹窗内搜索框（选材 / 选音乐）结构不同（图标绝对定位 + input 宽度 100%），但同样会出现 input 大框。

## 2. 候选方案（焦点环改落在整个胶囊 `.search-wrap:focus-within` 上）

| 方案 | 焦点环 | 玻璃底 | 评价 |
|---|---|---|---|
| **V0 现状** | input 上 2px 墨环 + offset 2 | 55% | 形状不对，像错误框（问题本身） |
| **A 胶囊墨环** | 胶囊 `outline:2px solid var(--focus-ring); offset:2` | 55% | 形状正确、规范内、最清晰；但纯黑/纯白环偏重 |
| **B 墨环 + 品牌绿柔光**（推荐） | 胶囊 `outline:1.5px solid var(--focus-ring); offset:1` + `box-shadow: … , 0 0 0 4px rgba(201,244,91,.28)` | 55% | 形状正确 + 品牌「微光」（rail / dock 同款语言），激活感最强；浅色壁纸底上绿光略花 |
| **C 淡墨细环 + 玻璃提亮** | 胶囊 `outline:1.5px solid var(--line-3); offset:1` | 55% → 68% | 最轻、最像「无边框」；但细环对比度不足，焦点可辨识性有 a11y 风险 |
| **D 冷光外扩** | 无 outline；描边 `--text-2` + `0 0 0 3px var(--accent-bg)` | 55% | 边界清晰但状态感弱于 A/B |

深色主题环色自动跟随 `--focus-ring`（白 65%）；C 的玻璃提亮深色用 `rgba(26,26,31,.70)`。

## 3. 推荐

**B（墨环 1.5px + 品牌绿柔光 4px）**：
- 保留规范要求的墨色焦点环（a11y 可见性有保障），形状改成胶囊后不再「像错误框」；
- 品牌绿光只做「焦点外圈微光」（DESIGN 允许的用途：rail 焦点 / 主按钮 hover 外圈），不引入新语义；
- 深色主题上绿光更明显，视觉统一。

次选 **A**（如果产品不想要绿色光晕，A 最稳、最保守）。
**C 不建议**：细环在浅色玻璃上几乎看不清（截图可见），不符合「焦点必须可见」。
**D** 可作为「不要 outline、只要描边变深」的替代，但状态感一般。

## 4. 拍板后怎么实现（约 0.5 小时 + 相关验收）

1. `web/static/style.css`：
   - 新增页头搜索框聚焦态规则（B 方案）：
     ```css
     .page .content-head > .search-wrap:focus-within {
       outline: 1.5px solid var(--focus-ring); outline-offset: 1px;
       box-shadow: var(--sh-float-chip), var(--sh-chip-inset), 0 0 0 4px rgba(201,244,91,.28);
     }
     .page .content-head > .search-wrap input:focus-visible { outline: none; }
     ```
   - 若决定弹窗内搜索框一并改：把选择器扩展到 `.modal .search-wrap:focus-within`（弹窗结构类似，input padding 保持）。
2. `design/design-tokens.css`：不需要新 token（`--focus-ring` 已有；绿光值 `rgba(201,244,91,.28)` 与 rail 现有一致——若希望收敛成 token，可新增 `--glow-focus`，但会升 tokens v9.2）。
3. `DESIGN.md`：焦点环小节补一条例外（输入类控件焦点环落在容器胶囊上）+ 版本 + 变更表。
4. 验收：给 `verify_v474.py` 补断言（或用新的 verify）——聚焦后胶囊有 outline + 绿光、input 无 outline、Tab 可达、1366/1024 × 浅深、console 0；相关回归（s3/s4s5 页头搜索框、v749/页头）。

## 5. 待拍板

1. **选哪套**（推荐 B；A 为保守选项；C 不建议）。
2. **弹窗内搜索框是否一并改**（选材弹窗 / 选音乐弹窗）——默认建议一并，保持「输入框聚焦」语言统一。
3. 绿光是否收成 token（`--glow-focus`，tokens v9.2）还是沿用 rail 的内联值。
4. 搜索框聚焦时**玻璃是否提亮**（C 有此效果；B 默认不提亮，若产品喜欢可以叠加）。

## 6. 文件索引

| 文件 | 内容 |
|---|---|
| `index.html` | 对比页（浅/深 × plain/window 四张对比） |
| `compare-{light,dark}-{plain,window}.png` | 4 方案 × 2 主题 × 2 底对比（每张 4 行：V0/A/B/C/D） |
| `shots/` | 单方案截图 `{方案}-{主题}-{底}.png` |
| `make_shots.py` | 生成脚本（临时实例 + 聚焦 + 样式注入，可复跑） |

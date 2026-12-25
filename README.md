# WAMX · 本地千川素材自动混剪

> **WAMX 0.9.12 本地验收版**　素材库和框架候选剪刀共用百分秒裁剪器。按 I、O 取点，方向键微调，最短 0.50 秒。保存后得到独立素材卡，仍依赖原文件。需要可单独播放的文件时，选择「导出 MP4」。
>
> 从框架进入时，首段接替当前候选，后续逐段选择 A、B、C 或未分配。选材左上角显示本槽已添加的素材，同一片段可以明确再加一份。素材库升级到 v8，旧版请配套使用升级前备份。详见[开发验收及恢复说明](docs/验收-2026-12-25-WAMX-0.9.12-选材与精细裁剪.md)。本次未发布热更新。

> **WAMX 0.9.11**　素材文件夹在原位置改名后自动跟随，保留标签、评分、框架和裁剪。搬到其他目录或磁盘时，在「已失效」中预览并批量重新关联。单条右键和多选菜单支持成片与片段双向改类，手工改过类型的子片在母片重拆或移出后仍保留。
>
> 自定义成片名称可以按实际选中的素材加字。在预览或多选栏中按需生成剪映工程并发起导入。工程包包含用到的完整原片，含裁掉的部分。请保留数据目录下的 `jianying/`，导入结果以剪映为准。见[双端构建与更新](docs/双端发布.md)。

> **WAMX 0.9.9** · 新建任务默认在所选素材组内去重搭配，出片前可查看组合上限、预览镜头和换一批。优化创建任务界面，修复历史任务重跑、换组及音乐、字幕、包装配置保留问题。详见[双端构建、验收与发布](docs/双端发布.md)。

> **WAMX 0.9.6 · 2026-12-15 · 文档 v4.88 ↔ 设计系统 v9.7**。本版采用固定的明暗背景与极光绿渐变，保留连续审片、分组与预检、更新期间的任务保护和 macOS 四角修复。查看[界面与快捷键](docs/BRIEF.md)、[设计规范](DESIGN.md)和[验收脚本](work/audit/README.md)。下方 0.9.5 及更早版本的交接说明保留作历史记录。

纯本地运行的巨量千川电商素材自动混剪工具（内部包名与 CLI 命令仍为 `qcmix`）。
桌面端支持 Windows x64 和 Apple Silicon Mac，使用 Tauri 和 Python。
媒体处理在本机完成，服务只监听 127.0.0.1，模型与 FFmpeg 随完整安装包分发。更新检查和授权需要联网。

> ⚠️ 定位声明：本工具面向**自有实拍素材**的高效二创与批量版本生产。
> 2025 年 11 月起巨量千川「原创度」已成为投放准入线，纯搬运式混剪会被限流。
> 请勿用它处理无版权素材，产出质量与合规责任由使用者承担。

> 历史交接（2026-12-14）：**`docs/交接-新会话-2026-12-14-v0.9.5-双端发布.md`**（源码 **0.9.5**：W1 五项 + 单 manifest 多平台热更新；**Mac 0.9.5 .app/dmg 已重打并验收**，Windows kit v0.9.5 已出、等构建机出 0.9.5 安装器 → 发布双平台 stable → 公测；**DESIGN v4.85 ↔ tokens v9.5**；已含启动失败诊断、Windows 退出卡顿修复、**应用内自更新（Windows）**；含待办/拍板口径/验收基线/纪律）。
> **下一步执行计划（2026-12-14 产品拍板）**：**`docs/交接-执行-2026-12-14-P0修复与工程化.md`**（完整计划）＋一页速查 **`docs/任务卡-2026-12-14-P0修复与工程化.md`**（公测前 P0：导入保护/任务状态/音画修复 + 测试入库/构建溯源/仓库托管与 CI；A4/A5 公测后）。
> 上一份入口（**2026-12-13**）：**`docs/交接-新会话-2026-12-13-v0.9.4-W1与Mac热更新.md`**（2026-12-13；源码 **0.9.4 + W1 五项**，Windows 0.9.4 已发布并真机验收，Mac Tauri 客户端可构建/真机跑通；含待办与拍板清单）；**上一份入口**（Windows 0.9.2 打包/授权细节）：**`docs/交接-新会话-2026-12-13-v0.9.2-Margin授权与Windows打包.md`**（2026-12-13；应用版本 **0.9.2（强制更新 + Margin 激活码/试用期）** / 设计 v4.84 ↔ tokens v9.5；**Margin 授权已接入并本机验收、Windows 0.9.2 打包进行中**；含下一步待办（收 build-log/真机验收/授权真机验收/0.9.2→0.9.3 更新闭环/公测）、待确认（厂商名/Mac 3 前置/公测口径）、验收基线、纪律与速查命令；上一份入口 `docs/交接-新会话-2026-12-13-v0.9.0-热更新与公测准备.md` 仍有效）；技术细节入口：**`docs/交接-新会话-2026-12-12-v4.82-全栈技术.md`**（源码 v4.83 ↔ DESIGN v4.83 ↔ tokens v9.5；含满窗卡片窗口/材质决定/W1 待办/热更新方案/构建机/验收基线/真机清单/工作纪律）；热更新与 W1 细节：**`docs/交接-新会话-2026-12-12-热更新一期与W1.md`**（其 §5 原始方案保留为决策记录；**一期实现口径看 `docs/热更新一期.md`**）（当前入口：Tauri W0 已完成，下一步热更新一期 + W1；含对象存储/Windows 构建机/踩坑/开放决策）；架构决策见 **`docs/交接-新会话-2026-12-11-Tauri公测路线.md`**（Tauri 壳 / Windows 公测 / 打包与热更新 / 真机；同批分线：`docs/交接-新会话-2026-12-11-比例过滤与1比1语义.md`、`docs/UI简报-2026-12-11-6项待定.md`）；**现状与验收仍看 `docs/交接-新会话-2026-12-10-v4.67.md`**（当前入口：文档 v4.77 ↔ tokens v9.1，UI 线 + 技术线合并交接，含 v4.64–v4.77 改动、真实库 `user_version=4`、验收命令与待办；文件名沿用 v4.67，内容已更新到 v4.77）；**UI 线新入口 `docs/交接-新会话-2026-12-12-v4.82-UI.md`**（源码 v4.82 / 文档 v4.82 ↔ tokens v9.4，含 v4.77–v4.82 增补、满窗卡片窗口决定、玻璃感待拍板项、验收与工作规则）；历史 UI 交接 `docs/交接-新会话-2026-12-10-v4.63-UI.md`（v4.63–v4.76，作历史参考）；v4.63 技术实现交接 `docs/交接-新会话-2026-12-10-v4.63-实现.md`（**历史**：user_version=3 / 标签共用 / 有 Toast 等描述已过时）；功能规格 `docs/UI交付-2026-12-10-音乐库-字幕-布局.md`（v4.63 规格，摘要条已 v4.67 移除）；阶段背景 `docs/交接-新会话-2026-12-10-新功能阶段.md`；历史：`docs/交接-新会话-2026-12-10-v4.62.md`、`docs/交接-新会话-2026-12-09-基础剪辑第二批.md`（C1/C2/C3 已完成）。旧的 v3/v4.4x 交接已废弃。

> ✅ **v4.72 玻璃终态 Phase A 已完成（2026-12-10）**：`docs/交接-执行-2026-12-10-玻璃终态v4.72.md` 已执行——四主界面内容纸 80% 玻璃 + blur24 saturate140、卡片 93% 白 + 常驻柔影、删两处纸面小字（tokens 8.9→9.0、DESIGN v4.72）；验收 `verify_v472.py` 139/139 + 标准档全量回归；截图 `work/ui-shots/v4.72/`；报告 `work/audit/v4.72-glass-phase-a-report.md`。**注意：Phase A 在真实客户端（不透明窗口）里玻璃近乎不可见属预期行为，本机只能用 `?window=1` 演示验收，Phase B 起才真正透出桌面壁纸**。Phase B（Mac 透明窗口 + 40% 柔化层）仍**挂起**，等真正做 Mac 客户端包时再按该文档 §6 执行；Phase C（Windows 原生 WebView2 壳）后续单独立项。
>
> ✅ **v4.73 已修（2026-12-10）**：素材库/音乐库页头搜索框「放大镜压住文字」修复（见下「刚完成」）。
> ✅ **v4.74 已执行（2026-12-10）**：页头悬浮按钮玻璃化——产品拍板 **B 薄雾玻璃**（底 55% + blur24 saturate150 + 内高光），已落地（tokens v9.1，verify_v474 135/135 + 全量回归）；样张 `work/mockups/2026-12-10-按钮玻璃/`。
> ✅ **v4.78 已执行（2026-12-11）**：**Tauri v2 W0 Spike**——Rust 壳 + Python sidecar + 原生窗口加载 127.0.0.1；sidecar 无界面模式（`WAMX_SIDECAR=1`）、数据根 `QCMIX_PROJECT_ROOT`、单实例/健康检查/关窗杀进程/错误页/冒烟钩子；macOS 验证 `verify_desktop_shell.py` **16/16**（含壳冒烟：页面加载→退出→sidecar 清理）；Windows 构建脚本/CI 草案/文档已就绪；**Windows 真机验证通过（2026-12-12）**：一键构建包在 Win10/11 上跑通 Tauri 编译 + NSIS 打包（安装器 199.83MB，不含模型），便携版双击出原生窗口、关窗后任务管理器无 `wamx-server.exe` 残留；报告 `work/audit/v4.78-tauri-w0-report.md`（§6 为 Windows 真机结果）。
> ✅ **v4.79 已执行（2026-12-12）**：**原生透明窗口（玻璃终态落地）**——产品 Windows 真机复测反馈「界面没透明、玻璃背景」，根因是 v4.72 只做了页面层玻璃、窗口层一直不透明（`backdrop-filter` 采不到桌面）。本轮打通壳层：Tauri 壳窗口透明 + **Win11 Mica → Win10 Acrylic → Blur** 逐级降级（系统关掉透明效果时直接走降级），macOS 客户端 pywebview `transparent=True + vibrancy=True`；壳加载界面带 `?shell=tauri|pywebview&glass=native|brand`，页面在样式表之前落 `data-shell` / `data-glass`。页面新增 40% 柔化层 `.glass-wash`（`--wash-bg`）压住真实壁纸杂色；材质不可用时降级为**内置品牌浅底**（`--glass-brand-base`，近无彩极浅渐变，更新 v4.72「不做假底」口径）；图标轨两种形态都保留 `--ink-card` 衬底（黑面恒黑，删掉旧的 data-shell 去衬底规则）；抽屉 / 弹窗仍不透明；「减少透明」/ 系统减少透明回实底、柔化层隐藏。tokens **v9.1 → v9.2**（+2 token/套）、DESIGN **v4.77 → v4.78**。验收 `work/audit/verify_v479.py`（**62/62**：参数→属性、native 根透明 + 柔化层、brand 品牌浅底 + 落纸对比度、两种减少透明降级、抽屉弹窗不透明、`?window=1&glass=native` 终态预览、1366/1024 × 浅深 × 四页无横向滚动 + console 0）+ `verify_desktop_shell.py` 增加壳层玻璃形态冒烟 + 标准档全量回归；截图 `work/ui-shots/v4.79/`（含 macOS 真机实拍：Tauri 壳 / pywebview 开发态 / 重打包的 `dist-mac/WAMX.app`）；报告 `work/audit/v4.79-glass-native-report.md`；Windows kit 已刷新为 `dist-kit/WAMX-tauri-windows-kit-2026-12-12.zip`。**待 Windows 真机复测**（Mica / Acrylic / 降级三态）。
> ✅ **v4.80 已执行（2026-12-12）**：**无边框圆角窗口（Windows 先行）**——玻璃落地后产品要的终态是「悬浮圆角卡片窗口」，系统标题栏/直角外框挡着。壳层 Tauri `decorations(false)` + 导航 URL 追加 `&frame=frameless`；页面把窗口画成「透明留缝（顶 26 / 左右下 12）+ 圆角 30 卡片 + CSS 投影」，窗口实际尺寸 1390×838（内容仍 1366×800）；顶部留缝做**拖拽条 + 三枚 30×20 玻璃窗口按钮**（最小化/最大化/关闭，关闭 hover 反白）；`#app` 用 transform 建包含块，让抽屉/弹窗/黑卡自动落在卡片内；最大化与「减少透明」贴满实底、品牌浅底画在卡片上、开屏也收进卡片；Tauri 开 `withGlobalTauri` + capabilities `remote.urls` 只对本地页面放开窗口控制最小集（IPC 不通时按钮自动禁用）；`WAMX_FRAMELESS=0` 退回系统标题栏。tokens **v9.2 → v9.3**、DESIGN **v4.78 → v4.79**。验收 `work/audit/verify_v480.py` **37/37** + `verify_desktop_shell.py` 新增 **IPC 探针**（页面 setTitle 回报 `WAMX-IPC-PROBE-ok`）与退回标题栏用例 + 标准档全量回归；截图 `work/ui-shots/v4.80/`；报告 `work/audit/v4.80-frameless-report.md`。**待 Windows 真机复测**（拖拽/按钮/Aero Snap/缩放边/高 DPI）。
> ✅ **v0.9.0 热更新一期已完成（2026-12-12）**：**应用版本线从 0.1.0 → 0.9.0**（`backend/qcmix/version.py` ↔ `tauri.conf.json` ↔ `pyproject.toml` 三处一致；设计文档版本仍 **v4.83**，本轮无视觉变更）。一期只做「检查 + 提示 + 打开下载页」（非强制）：新增 `GET /api/version`、`GET /api/update/check`（拉 manifest → **minisign 验签** → 版本比较 → 6h 缓存 → 有新版/无更新/断网/error/disabled 五态，断网与坏签名静默不弹）；`web/static/update.js` 启动 3s 后静默检查，有新版调壳 app 命令 `show_update_dialog` 弹原生窗（`tauri-plugin-dialog` + `tauri-plugin-opener`，「稍后」记住该版本不再提示）；发布侧 `tools/wamx_update_release.py`（产物 → manifest → minisign 签名 → `releases/` + `UPLOAD.md`）与 `tools/wamx_update_key.py`（密钥生成；公钥已内置 key id `37D9A2F1E78C8A96`，私钥在 `work/.keys/`，**产品需离线备份**）。Ed25519 用纯 Python 移植（RFC 8032 向量 + PyNaCl 交叉校验），不给 Windows 构建机加依赖。验收：`work/audit/verify_update_core.py` **50/50**、`work/audit/verify_update_shell.py` **13/13**（壳 probe 三态）+ `verify_desktop_shell.py` 30/30 + 标准档全量回归；方案与发版流程见 **`docs/热更新一期.md`**；**Windows kit 已重出 `dist-kit/WAMX-tauri-windows-kit-2026-12-12-v0.9.0.zip`**（构建机用这版，解压覆盖、别删 `.wamx-cache`）。
> ✅ **v4.83 已执行（2026-12-12）**：**玻璃强度「只透外壳」+ 默认 Acrylic**——真机截图确认满窗形态已生效，但整窗被「减少透明=实底」切成不透明；关掉后当前叠法壁纸可见度≈12%，几乎看不出玻璃。用产品真实蓝壁纸出 5 档 × Mica/Acrylic 样张（`work/mockups/2026-12-12-玻璃强度/`），产品拍板 **S2b「只透外壳」**：筛选栏 `--glass-panel-bg` .80→**.72**、页头浮片（含标题带/窗口按钮）`--glass-chip-bg` .55→**.42**、柔化层 `--wash-bg` .40→**.22**（深 .45→**.30**），**内容纸维持 .80 不动**（承载正文，保落纸 `--text-2` ≥4.5）；壳层 Windows 自动材质改 **Acrylic → Mica → Blur**（`WAMX_MATERIAL=mica|acrylic|blur` 开关保留），`set_material_theme` 现在同时重设 Acrylic 与 Mica 明暗。tokens **v9.4 → v9.5**、DESIGN **v4.83**；验收 `work/audit/verify_v483.py` **158/158** + 标准档全量回归（16 套 + 壳冒烟 30/30）；截图 `work/ui-shots/v4.83/`；报告 `work/audit/v4.83-glass-strength-report.md`；**Windows kit 已重出 `dist-kit/WAMX-tauri-windows-kit-2026-12-12-v4.83.zip`（构建机必须用这版，解压覆盖、别删 `.wamx-cache`）**；真机复测重点：设置里关「减少透明」+ 系统「透明效果」开，分别用 `WAMX_MATERIAL=acrylic`（默认）与 `=mica` 起便携版看观感与可读性，并测 Acrylic 拖动/缩放流畅度。**注（17:49 二次刷新）**：首版 v4.83 kit 在 Windows 上 `apply_acrylic` 签名写错导致 E0308 编译失败（该 API 第二参是色调不是 dark），已修为「先 apply_mica 设窗口暗色模式、再 apply_acrylic 换背景」并重打同名 zip；构建机重新覆盖解压即可。**2026-12-12 18:2x 产品确认：v4.83 真机测试通过**（构建 + 便携包冒烟 + 便携版整链）。
> ✅ **v4.82 已执行（2026-12-12）**：**满窗卡片窗口（去掉窗口外圈底）**——Windows 真机反馈「应用外面还有一层底」；根因是 v4.80 的「透明窗口 + 26/12 留缝 + 圆角卡片」形态（窗口 1390×838，留缝透 Mica/桌面）。按产品拍板改为「窗口 = 红框卡片本身」：窗口尺寸回到 1366×800（最小 1024×700），`#app` 铺满窗口并**保留 30 圆角 + 1px 描边**（四角透桌面），不再有留缝与窗口外投影；卡片内顶部 32px 标题带（拖拽区 + 「WAMX」小字 + 窗口按钮），导航/筛选/内容整体下移 32（内容 768 = 基准）；按钮双端各自习惯：**Mac 12px 红黄绿圆点左上 / Windows 30×20 玻璃三枚右上**；最大化/减少透明整窗实底。tokens **v9.3 → v9.4**（删留缝 token、新增 `--titlebar-h` 与 mac 控件色），DESIGN **v4.82**；验收 `verify_v482.py` **51/51** + 标准档全量回归 + 壳冒烟 30/30（重编 release）；`verify_v480.py` 标 DEPRECATED；截图 `work/ui-shots/v4.82/`；报告 `work/audit/v4.82-满窗形态-report.md`；**Windows kit 已重出 `dist-kit/WAMX-tauri-windows-kit-2026-12-12-v4.82.zip`（构建机必须用这版，解压覆盖、别删 .wamx-cache）**。
> ✅ **v4.81 已执行（2026-12-12）**：**材质跟随应用主题（真机缺陷修复）**——Windows 真机反馈「浅色应用套黑框」：壳的 Mica 明暗默认跟系统深色，而应用主题是自己的设置。修：页面（frame.js）在主题确定/切换时经 Tauri app 命令 `set_material_theme` 把 `dark` 传给壳，壳重设 Mica（`apply_mica(Some(dark))`）；`tauri-build` app manifest 声明命令 + capabilities 加 `allow-set-material-theme`；IPC 探针改为先调该命令再报 `WAMX-IPC-PROBE-ok`（证明 ACL 通路）。另加真机对比开关 `WAMX_MATERIAL=mica|acrylic|blur`。DESIGN **v4.79 → v4.80**，tokens 仍 v9.3；Windows kit 刷新为 `dist-kit/WAMX-tauri-windows-kit-2026-12-12-v4.81.zip`。
> ✅ **v4.77 已执行（2026-12-11）**：比例过滤放宽 + 1:1 语义——同比例候选优先、缺候选时跨比例回退并自动填充（任务页「成片尺寸」新增「允许其他比例素材（自动填充）」开关，默认开；关闭 = 旧行为）；1:1 画布 1080×1080；验收 `verify_ratio.py` 44/44 + `verify_v477.py` 53/53 + 标准档全量回归全绿；报告 `work/audit/v4.77-ratio-fill-report.md`。
> ✅ **v4.76 已执行（2026-12-11）**：6 项 UI 待定按建议全部落地（镜像档位 / 效果全部关闭 / 框架限高 / 换片卡 title / music-row 登记 + 3 处补漏 / 档位卡组宽对齐）；验收 `verify_v476.py` 101/101 + 标准档全量回归全绿。
> ✅ **v4.75 已执行（2026-12-11）**：搜索框聚焦态——产品拍板 **D 冷光外扩**（描边 `--text-2` + 3px `--accent-bg` 外扩，不再画 input 大黑框），页头玻璃胶囊与**弹窗内搜索框（选材/选音乐）一并改**；验收 `verify_v475.py` 75/75 + 标准档全量回归；截图 `work/ui-shots/v4.75/`；报告 `work/audit/v4.75-search-focus-report.md`；样张 `work/mockups/2026-12-11-搜索框聚焦/`。

## 当前进度（M0 ✅ · M1 ✅ · M2 ✅ · M3 引擎 ✅）

- [x] M0：拆条 / 转写 / 字幕烧录 / 拼接 CLI 链路
- [x] M1：本地资源库 Web 应用（素材入库、缩略图墙、文件夹、标签、评分、搜索、预览、拆条入库、失效标记）
- [x] M2：爆款框架编辑器 + 出片任务面板 + 渲染引擎（流拷贝拼接，混合编码自动回退重编码）
- [x] M2.5：第二轮 UI 落地——**黑白灰双主题**（浅/深，默认跟随系统）、品牌标识（产品顶栏仅 W 标，字标用于启动页/关于页/品牌展示）、素材库整页重设计、应用内确认/输入弹窗、骨架屏/错误横幅、固定组「换组再出」、成片预览自动高亮
- [x] M3 引擎 + 界面：差异化包装（±2~4% 变速、镜像、微缩放、饱和度/色相微调、片头片尾、元数据剥离）——任务页「效果」面板（v4.55）
- [x] C1 基础剪辑第二批：命名规则 / 音量归一（-14 LUFS）/ 画面填充（默认模糊背景）/ 封面帧——任务页「输出与包装」面板（v4.58）
- [x] C2 包装：水印（九宫格位置 / 大小 / 透明度）+ 片尾 CTA（图片 + 时长）——「输出与包装」的包装分区 + 包装素材库（v4.60）
- [x] C3 候选级每段裁剪：候选卡剪刀/取用摘要 + 裁剪弹窗（预览 + 双滑杆 + 0.1s 输入），裁剪随候选共享、任务共享（v4.61）
- [x] B 成片管理闭环：成片多选 + 批量重命名（前缀/查找替换，磁盘同步）+ 批量删除（可选删文件）+ 导出 CSV 清单 + 回传素材库（v4.62）
- [x] v4.63 新功能布局改版：左轨 4 项（+音乐库）/ 任务两步 + C 全屏抽屉 5 分区 / 音乐库后端与页面 / BGM 四范围混音 / 字幕遮挡+生成（whisper-medium）/ 滑杆（v4.63，2026-12-10）
- [x] v4.64 临时通知统一进黑卡：底部 Toast 退役（成功/信息/失败 → 黑卡回执 ok/info/err），弹窗/抽屉/设置/筛选栏收起时浮层黑卡补位，已有回执流程去重（v4.64，2026-12-10）
- [x] v4.65 音乐库多选 + 标签分域：音乐库勾选/批量条（全选 / 打标签 / 批量删除 / 快捷键）、出片中黑卡不被通知覆盖、音乐标签与素材标签分域（DB user_version 3→4 自动备份迁移）（v4.65，2026-12-10）
- [x] v4.66 音乐库标签右键菜单 + 拖拽排序：重命名/删除行菜单（F2 / Shift+F10）、拖拽与 Alt+↑↓ 排序、排序接口同域校验（v4.66，2026-12-10）
- [x] v4.67 任务页移除「输出与包装」摘要条：入口收敛到页头「下一步」+ 抽屉底「开始出片」，摘要只在抽屉卡片，快捷出片保留 Ctrl/⌘+Enter（v4.67，2026-12-10）
- [x] v4.68 输出与包装抽屉去说明小字：5 分区 16 处红框（18 个文本元素）辅助说明删除（变量行 / 重编码提示 / 效果与镜像说明 / 填充条件 / BGM 混音与循环提示 / 淡入淡出默认值 / 字幕提示与空态参考行 / 水印片尾空态），关键信息改悬停 title（v4.68，2026-12-10）
- [x] v4.69 页头浮片内部垂直居中：素材库「成片/片段」选中黑胶囊、任务页「创建新任务」与框架名文字不再贴顶（回滚上一版页头间距改法）（v4.69，2026-12-10）
- [x] v4.70 全局滚动条半隐藏：滚动时出现、停手 900ms 淡出，滑块透明不占位抖动；覆盖内容纸/筛选栏/抽屉/弹窗/日志（v4.70，2026-12-10）
- [x] v4.71 滚动条收细：10px → 6px（滑块整宽 6px、圆角 3），少占 4px 内容位；行为不变（v4.71，2026-12-10）
- [x] v4.72 内容纸玻璃 + 卡片悬浮（Phase A）：四主界面内容纸 80% + blur24 saturate140（与筛选栏同材质）、卡片 93% 白 + 常驻柔影 hover 抬升、删音乐库与任务页两处纸面小字；抽屉/弹窗保持不透明；tokens 8.9→9.0（v4.72，2026-12-10）
- [x] v4.73 页头搜索框放大镜与文字重叠修复：页头搜索框 svg 回归 flex 流 + input flex:1（弹窗内不受影响）；verify_v472 补 16 条 → 155/155（v4.73，2026-12-10）
- [x] v4.74 页头悬浮按钮玻璃化（B 薄雾玻璃）：底 55% + blur24 saturate150 + 白 55% 边框 + 内高光；主按钮保持墨黑实心；solid/减少透明降级回实心；tokens 9.0→9.1（v4.74，2026-12-10）
- [x] v4.75 搜索框聚焦态（D 冷光外扩）：描边 --text-2 + 3px --accent-bg 外扩，页头玻璃胶囊 + 弹窗内搜索框统一；无 input 大黑框（v4.75，2026-12-11）
- [x] v4.76 6 项 UI 待定落地：镜像档位、效果全部关闭 + 数值 aria、框架列表限高、换片卡 title、music-row 组件登记 + 3 处补漏、档位卡组宽对齐（v4.76，2026-12-11）
- [x] v4.77 比例过滤放宽 + 1:1 语义：同比例优先 + 跨比例回退（`allow_mixed_ratio` 默认开）、成片尺寸副标与开关、1:1 画布 1080×1080、跨比例日志标注（v4.77，2026-12-11）
- [x] v4.78 Tauri 壳 W0 Spike：Rust 壳 + Python sidecar（无界面模式）+ 原生窗口加载 127.0.0.1 + 单实例/健康检查/关窗杀进程；macOS 冒烟 16/16；**Windows 真机 2026-12-12 构建 + 便携运行 + 关窗无残留验证通过**（安装器 199.83MB，不含模型，待安装/卸载复测）（v4.78，2026-12-11/12）
- [x] v4.79 原生透明窗口（玻璃终态落地）：壳层透明 + 系统材质逐级降级（Mica/Acrylic/Blur + macOS Vibrancy）、页面根透明 + 40% 柔化层、材质不可用降级内置品牌浅底；tokens v9.2、DESIGN v4.78；验收 verify_v479 62/62 + 壳冒烟 + 全量回归（v4.79，2026-12-12，待 Windows 真机复测）
- [x] v4.80 无边框圆角窗口（Windows 先行）：壳层去标题栏 + 透明留缝 + 圆角卡片 + CSS 投影 + 自绘窗口按钮；Tauri 远程页面窗口控制最小权限 + IPC 探针；tokens v9.3、DESIGN v4.79；验收 verify_v480 37/37 + 壳冒烟 + 全量回归（v4.80，2026-12-12，待 Windows 真机复测）
- [ ] M4：质检、台账、Windows 安装包（含库文件夹图标 desktop.ini、模型随包分发）

**刚完成**：v0.9.0 热更新一期（2026-12-12，应用版本 0.1.0→0.9.0）——`/api/update/check`（minisign 验签 + 6h 缓存 + 五态）、启动静默检查 + 壳原生「有新版本」弹窗 + 系统浏览器打开下载页、发布流水线（manifest + 签名）、密钥已生成（公钥内置，私钥在 `work/.keys/` 待离线备份）；验收 verify_update_core 52/52、verify_update_shell 13/13、壳冒烟 30/30；方案见 `docs/热更新一期.md`；kit v0.9.0。v4.83 玻璃强度「只透外壳」+ 默认 Acrylic（2026-12-12，产品拍板 S2b）——筛选栏 72% / 页头浮片 42% / 柔化层 22%·30%，内容纸维持 80%（保正文对比度）；壳层 Windows 自动材质 Acrylic → Mica → Blur，`set_material_theme` 同时管 Acrylic；tokens v9.5 ↔ DESIGN v4.83；验收 verify_v483 158/158 + 全量回归 + 壳冒烟；kit 重出 v4.83。v4.82 满窗卡片窗口（2026-12-12，产品拍板「只保留红框圈选的卡片」）——窗口 = 卡片（去掉 v4.80 的 26/12 留缝那层底）：窗口 1366×800、`#app` 铺满 + 保留 30 圆角 + 1px 描边（四角透桌面）、无窗口外投影；卡片内 32px 标题带（拖拽区 + WAMX + 窗口按钮），导航/筛选/内容下移 32；按钮 mac 红黄绿圆点左上 / Windows 玻璃三枚右上；最大化/减少透明实底；tokens v9.4 ↔ DESIGN v4.82；验收 verify_v482 51/51 + 全量回归 + 壳冒烟 30/30；kit 重出 v4.82（构建机用新版）。v4.81 材质跟随应用主题（2026-12-12，真机缺陷修复）——Windows 真机（v4.80 包）出现「浅色应用 + 深灰窗口留缝」：Mica 明暗跟系统（系统深色 → 深色 Mica），与应用主题不一致。① 新增 Tauri app 命令 `set_material_theme(window, dark)`，Windows 上重设 `apply_mica(Some(dark))`（其他平台空操作）；② `build.rs` 用 `tauri_build::AppManifest::new().commands(...)` 声明命令（远程源页面调用 app 命令也走 ACL），`capabilities/default.json` 加 `allow-set-material-theme`；③ `web/static/frame.js` 在 `data-theme` 确定/变化（MutationObserver）时把应用主题推给壳，IPC 不通静默跳过；④ 冒烟探针改为「先调 set_material_theme 再 isMaximized」，`WAMX-IPC-PROBE-ok` 即证明新命令通路；⑤ 新增 `WAMX_MATERIAL=mica|acrylic|blur` 强制材质（真机观感对比）。DESIGN v4.80、tokens 仍 v9.3；kit 刷新为 `dist-kit/WAMX-tauri-windows-kit-2026-12-12-v4.81.zip`。v4.80 无边框圆角窗口（2026-12-12）——按产品「先搞 Windows 端」：① Tauri 壳 `decorations(false)` + `.shadow(false)`，窗口尺寸按留缝加大到 1390×838（最小 1048×738），导航 URL 追加 `&frame=frameless`；② 页面 `html[data-frame=frameless]` 下把 `#app` 变成固定定位的圆角卡片（留缝顶 26 / 左右下 12、圆角 30、`--frame-line` 描边、`--sh-frame` 投影），`transform` 让内部 fixed 浮层（抽屉/弹窗/黑卡）以卡片为视口；③ 顶部 26px 拖拽条（`data-tauri-drag-region` 深度区域）+ 30×20 玻璃窗口按钮（最小化/最大化/关闭，关闭 hover 反白、最大化用 `isMaximized()` 同步 `data-maximized` 并切「还原」图标）；④ 最大化/「减少透明」/系统减少透明 → 贴满实底、圆角投影取消；品牌浅底画在卡片上、柔化层与开屏同步收进卡片；⑤ `tauri.conf.json` 开 `withGlobalTauri`，`capabilities/default.json` 用 `remote.urls`（`http://127.0.0.1:*/`）只放开窗口中最小命令集，IPC 不通时按钮禁用并标 `data-frame-ipc=fail`；⑥ 冒烟探针：页面在 `?probe=1` 下用 `setTitle` 回报 `WAMX-IPC-PROBE-ok`，壳写日志供验收断言；`WAMX_FRAMELESS=0` 退回系统标题栏。tokens v9.3（留缝/描边/投影 5 个）、DESIGN v4.79；验收 `verify_v480.py` **37/37** + `verify_desktop_shell.py`（新增 IPC 探针 + 退回标题栏 + frameless 参数断言）+ 标准档全量回归；截图 `work/ui-shots/v4.80/`；报告 `work/audit/v4.80-frameless-report.md`。v4.79 原生透明窗口（2026-12-12）——产品真机反馈「界面没透明、玻璃背景」，根因是 v4.72 只做页面层玻璃、窗口层不透明（`backdrop-filter` 只采样页面自己的图层）。本轮：① Tauri 壳窗口 `transparent(true)` + 系统材质逐级降级（Win11 `apply_mica` → Win10 `apply_acrylic` → `apply_blur`；Windows 注册表 `EnableTransparency=0` 时直接降级；macOS `apply_vibrancy` UnderWindowBackground）；② macOS 客户端 pywebview `transparent=True + vibrancy=True` + `activateIgnoringOtherApps` 保证开发预览窗口前台；③ 壳 → 页面契约 `?shell=tauri|pywebview&glass=native|brand`，`web/index.html` 头部脚本落 `data-shell` / `data-glass`（样式表之前，避免闪实底）；④ 页面 native：html/body/.app-shell/.main-col 透明 + 新增 `.glass-wash` 柔化层（浅 40% 白 / 深 45% 黑）；brand：页面根铺内置品牌浅底 `--glass-brand-base` 并关掉柔化层；⑤ 轨保留 `--ink-card` 衬底（删掉旧的 data-shell 去衬底规则，避免浅壁纸下白图标不足 3:1）；⑥ 抽屉 / 弹窗仍不透明，「减少透明」+ 系统减少透明回 `--bg-0` 实底；⑦ 壳日志落 `logs/desktop-shell.log`、冒烟状态写 `logs/shell-smoke.json`（含 glass/material/url，供验收断言）。tokens v9.2（`--wash-bg` / `--glass-brand-base`）、DESIGN v4.78；验收 `verify_v479.py` **62/62**（参数、native/brand 两态、降级、抽屉弹窗、?window=1 预览、四页 × 浅深 × 1366/1024）+ `verify_desktop_shell.py` 壳层玻璃形态冒烟（默认 / `WAMX_GLASS=brand` 强制）+ 标准档全量回归；本机 macOS 已实拍窗口玻璃（Tauri vibrancy + pywebview vibrancy）；截图 `work/ui-shots/v4.79/`；报告 `work/audit/v4.79-glass-native-report.md`。v4.78 Tauri v2 W0 Spike（2026-12-11）——按交接文档 W0 落地并完成本机（macOS）可验证部分：① 新增 `backend/qcmix/serve.py` 的 `WAMX_SIDECAR=1` 无界面模式（只跑本地 HTTP 服务，不开浏览器/内置窗口；端口已有 WAMX → 退出 0 复用，其他程序占用 → 退出 2）；② `utils.PROJECT_ROOT` 支持 `QCMIX_PROJECT_ROOT`（sidecar 在 `<应用根>/server/` 时数据根仍指向应用根）；③ 新增 `desktop/tauri/` Tauri v2 壳：窗口 1366×800/min 1024×700、占位加载页、健康检查 30s、加载 watchdog（3 次重载）、单实例、关窗杀 sidecar（Unix 进程组 SIGTERM→SIGKILL / Windows `taskkill /T`）、错误页、`WAMX_SHELL_SMOKE=1` 自测钩子、开发态自动用仓库 `.venv` 起后端；④ `WAMX.spec` 参数化（`WAMX_EXE_NAME`/`WAMX_CONSOLE`）供 sidecar 复用；⑤ 新增 `tools/build_windows_tauri.ps1`、`desktop/tauri/ci/windows-build.yml`（GitHub Actions 草案）、`docs/打包-Tauri-Windows.md`。验收：`work/audit/verify_desktop_shell.py` **16/16**（sidecar 契约 + 端口冲突 + macOS 壳冒烟：页面真实加载 → 自动退出 exit=0 → sidecar 清理/端口释放）；debug/release 壳均构建通过（debug 31MB / release 3.9MB）。**Windows 侧（NSIS/WebView2/真机/进程树）仍待构建机**；tokens 无新增值（仍 v9.1）、DESIGN 无 UI 改动（仍 v4.77）；报告 `work/audit/v4.78-tauri-w0-report.md`。v4.77 比例过滤放宽 + 1:1 语义（2026-12-11）——按交接文档方案 B 落地：① 候选选材改「同比例优先 + 跨比例回退」（任务级 `allow_mixed_ratio`，item 级配置无需迁移；默认开，关闭 = 旧行为；固定组回退仍遵守 a/b/c 字母）；② 任务页「成片尺寸」副标改「同比例优先 · 其他比例自动填充」+ 面板底部新增「允许其他比例素材（自动填充）」开关（默认开、键盘可达）；③ 目标画布按目标比例定：1:1 = 1080×1080（有同比例候选时沿用候选分辨率，跨比例时不再沿用首段分辨率）；④ 跨比例成片日志标「填充：模糊/黑边/裁切（跨比例）」，跳过原因区分「跨比例回退后仍无」；⑤ 字幕识别范围同步扩到「真的会回退到的」其他比例候选。tokens 无新增值（仍 v9.1）；验收 `verify_ratio.py` **44/44**（选材/画布/识别范围单测 + 临时库真实出片 + API 校验）、`verify_v477.py` **53/53**（开关/默认值/payload/1366·1024 × 浅深无横向滚动 + console 0）+ 标准档全量回归全绿；截图 `work/ui-shots/v4.77/`；报告 `work/audit/v4.77-ratio-fill-report.md`。v4.76 6 项 UI 待定落地（2026-12-11）——按简报「按建议执行」一次落地：① 抽屉控件规则化（强度→档位卡 / 枚举→seg）+ 片尾·BGM 档位卡组宽 300→436 与效果卡组对齐；② 镜像加「约半数 / 全部」两张档位卡（后端 `mirror` 支持 `half`/`all`，旧 `true` 兼容 half）；③ 三张换片卡补完整 title；④ 框架列表限高 2 行 + 底部渐隐（6 框架首屏溢出 343→71px）；⑤ 音乐库行正式登记为组件 `music-row` + 修 ARIA（role/aria-checked/progressbar）、淡底文字 --text-1（4.37→14.52）、reduced-motion 不缩放；⑥ 效果区「全部关闭」按钮 + 9 档位/镜像数值 aria-label。tokens 无新增值（仍 v9.1）；验收 `verify_v476.py` **101/101** + 标准档全量回归全绿（s3 125、s4s5 125、s8 91、v465 35、v466 20、v467 15、v468 41、v469 40、v470 31、v472 155、v474 135、v475 75；旧脚本适配 2 处）；截图 `work/ui-shots/v4.76/`；报告 `work/audit/v4.76-6项落地-report.md`；样张 `work/mockups/2026-12-11-最后6项/`。v4.75 搜索框聚焦态（D 冷光外扩，2026-12-11）——产品反馈搜索框聚焦后的「大黑框」太丑（根因：全局 `:focus-visible` 的 2px outline 落在搜索框内部 input 上）；按产品拍板改 **D 冷光外扩**：焦点环不再画 outline，改「描边变 `--text-2` + 3px `--accent-bg` 外扩」——页头搜索框焦点环落在玻璃胶囊 `.search-wrap:focus-within` 上（保留浮片阴影/内高光），**弹窗内搜索框（选材/选音乐）一并改**（落在 input 上，同一聚焦语言）；其他控件焦点环不变。tokens 无新增值（仍 v9.1）；验收 `verify_v475.py` **75/75** + 标准档全量回归；截图 `work/ui-shots/v4.75/`；报告 `work/audit/v4.75-search-focus-report.md`；样张 `work/mockups/2026-12-11-搜索框聚焦/`；v4.74 页头工具浮片玻璃化（B 薄雾玻璃，2026-12-10）——按产品拍板把页头悬浮按钮（搜索框 / 成片·片段分段 / 扫描文件夹 / 多选 / 视图 / 重扫 / 标题浮片）从「白色浮片 84%」改为 **底 55% + blur(24px) saturate(150%) + 白 55% 边框 + 内高光**（深色 55% 深玻璃），主按钮（导入文件/上传音乐/添加候选/下一步）保持墨黑实心且无内高光；抽屉/弹窗内按钮不参与；`solid` 与系统「减少透明」降级回实心、边框回 line-1、去内高光。tokens **v9.0 → v9.1**（`--glass-chip-bg` 改值 + 新增 `--glass-chip-blur` / `--glass-chip-line` / `--sh-chip-inset`）；验收 `verify_v474.py` **135/135** + 标准档全量回归；截图 `work/ui-shots/v4.74/`；报告 `work/audit/v4.74-chip-glass-report.md`；**真实客户端（不透明窗口）里只透应用底色，观感是「变轻的半透浮片」，完整玻璃要等 Phase B 透明窗口**；v4.73 页头搜索框图标与文字重叠修复（2026-12-10）——产品截图反馈素材库/音乐库搜索框的放大镜图标压住 placeholder 文字，根因是全局 `.search-wrap svg` 绝对定位（`position:absolute; left:12px`）在 v4 页头 flex 化后未覆盖、input padding 又归零；修复为页头 svg 回归 flex 流内（`position:static`）+ input `flex:1; min-width:0`（文字起始 x 341→363、输入区 194→172），弹窗内搜索框不受影响；验收 `verify_v472.py` 补 16 条断言 → **155/155**，相关回归 s3 125 / s4s5 125 / v469 40 / v470 31；截图 `work/ui-shots/v4.73/`（含修复前 vs 后对比）；报告 `work/audit/v4.73-search-icon-overlap-report.md`；tokens 仍 v9.0。**同时出样张（待拍板）**：页头悬浮按钮「玻璃化」4 方案对比（现状 / 薄雾玻璃 B 推荐 / 超薄玻璃 C / 薄雾+描边 D），plain 与终态壁纸两种底 × 浅深主题；样张 `work/mockups/2026-12-10-按钮玻璃/`（index.html + README + 可复跑脚本），报告 `work/audit/2026-12-10-按钮玻璃-样张-report.md`，**生产代码未改**；v4.72 内容纸玻璃 + 卡片悬浮（Phase A，2026-12-10）——按产品拍板把四个主界面（素材库/框架库/音乐库/任务后台）`.content-sheet` 改为 `--glass-sheet-bg`（浅 `rgba(255,255,255,.80)` / 深 `rgba(19,19,23,.80)`）+ `--glass-float-blur`（`blur(24px) saturate(140%)`，与筛选栏同材质），素材卡/成片卡/框架候选卡改 93% 白底 + 常驻柔影（hover `--sh-card-float-hover` 抬升，保留 translateY），删音乐库「全部音乐 · 共 N 首 · 总长 / 筛选结果」与任务页「单任务合计 ≤ 100 条 / 当前任务」两处纸面小字（空态/错误态保留），抽屉（输出与包装）与弹窗保持不透明；`html[data-transparency="solid"]` 与 `prefers-reduced-transparency` 降级补 `backdrop-filter:none`；`?window=1` 演示模式仍为玻璃；tokens **v8.9 → v9.0**（新增 4 个 token）；验收 `verify_v472.py` **139/139** + 标准档全量回归（s3/s4s5/s8 + v465–v470）；截图 `work/ui-shots/v4.72/`；报告 `work/audit/v4.72-glass-phase-a-report.md`；**Phase A 在真实客户端里玻璃近乎不可见（不透明窗口），本机只能用 ?window=1 演示验收，Phase B 透明窗口 + 40% 柔化层起才真正生效**；v4.71 滚动条再收细（2026-12-10）——按产品反馈「太粗、耽误显示其他地方」，`::-webkit-scrollbar` 10 → **6px**（滑块整宽 6px、圆角 3，去掉透明内缩边框避免跨引擎显粗），滚动时出现、停手 900ms 淡出的行为不变；滚动容器多出 4px 可用宽，无布局抖动；验收 `verify_v470.py` 31/31（含宽度 6px 断言）；快速档：全量回归登记 `work/audit/pending-regression.md`；截图 `work/ui-shots/v4.71/`；报告 `work/audit/v4.71-scrollbar-thin-report.md`；tokens 无新增值（仍 v8.9）；附：刷新加载问题为测试期间本地服务反复起停所致（服务已恢复、代码层连续刷新 3 次正常 0 报错）；v4.70 全局滚动条半隐藏（2026-12-10）——`::-webkit-scrollbar` 滑块默认透明，任意滚动容器滚动时给 `<html>` 加 `is-scrolling` 显示 `--line-3`（浅 rgba(0,0,0,.3) / 深 rgba(255,255,255,.3)），停手 900ms 后移除、200ms 淡出；`scroll` 捕获阶段监听覆盖内容纸/筛选栏/抽屉表单/弹窗/日志；滚动条仍占 10px 槽位，显示/隐藏不引起 clientWidth 变化；验收 `work/audit/verify_v470.py` 28/28 + 全量回归；截图 `work/ui-shots/v4.70/`；报告 `work/audit/v4.70-scrollbar-autohide-report.md`；tokens 无新增值（仍 v8.9）；v4.69 页头浮片内部垂直居中（2026-12-10）——素材库「成片 / 片段」的黑色选中态与任务页「创建新任务」、框架名标题在 36px 浮片里「贴顶」（baseline/stretch 导致上下留白 1/14.2 与 1/9），改为 `align-items: center` 后上下留白 7.6/7.6 与 5/5；上一版误加的页头行顶部 16px 已回滚；验收 `work/audit/verify_v469.py` 40/40 + 全量回归；截图 `work/ui-shots/v4.69/`；报告 `work/audit/v4.69-head-chip-centering-report.md`；交付样张已同步重出；tokens 仍 v8.9；v4.68 输出与包装抽屉去说明小字（2026-12-10）——按产品 5 张截图红框删除 5 分区共 16 处（18 个文本元素）辅助说明：输出规格的变量行与整批重编码提示、画面「每条成片自动套用 / 约半数成片水平镜像 / 仅当素材比例与成片尺寸不同时生效」、音频「默认 + 与原声混音，不替换口播」分区头 / BGM 开关提示 / 音量混音说明 /「淡入 0.3 秒 · 淡出 1.5 秒」（保留「默认中」）/ 循环说明、字幕无候选时「参考画面」行整行隐藏 + 两条 i 提示 + 按百分比注 + 首识别耗时提示、包装「未选择 · 不加水印 / 不加片尾」；关键信息改悬停 `title`（沿用 v4.37/v4.59 做法），删除 `.pd-sec-note / .fx-note / .pd-note` 样式；验收 `work/audit/verify_v468.py` 41/41、s3 125/125、s4s5 125/125、s8 91/91、v465 35/35、v466 20/20、v467 15/15；截图 `work/ui-shots/v4.68/`；报告 `work/audit/v4.68-drawer-copy-report.md`；tokens 仍 v8.9；v4.67 任务页移除「输出与包装」摘要条（2026-12-10）——删除页头下方 `.packbar`（五项摘要 / 用默认包装直接出片 / 打开），入口收敛为页头「下一步：输出与包装」+ 抽屉底「开始出片」，不打开抽屉的快捷出片保留 `Ctrl/⌘+Enter`；摘要只在抽屉右侧卡片（删除仅服务摘要条的 packSummaryText）；抽屉关闭 / Esc 焦点回「下一步」；首屏内容上移约 56px，1366/1024 无横向滚动；验收 `work/audit/verify_v467.py` 15/15、s3 125/125、s4s5 125/125、s8 91/91；截图 `work/ui-shots/v4.67/`；报告 `work/audit/v4.67-packbar-remove-report.md`；tokens 仍 v8.9；v4.66 音乐库标签右键菜单 + 拖拽排序（2026-12-10）——音乐标签行支持右键 / Shift+F10 菜单（重命名 / 删除，F2 直接改名、同域查重）、拖拽排序（45% 透明源行 + 2px 落点线）、Alt+↑↓ 键盘排序与回执，标题加 ? 提示；`POST /api/tags/reorder` 增加同域校验（混域 / 未知 id 400）；素材标签与文件夹的右键 / 拖拽回归不变；验收 `work/audit/verify_v466.py` 20/20；截图 `work/ui-shots/v4.66/`；报告 `work/audit/v4.66-music-tag-menu-report.md`；tokens 仍 v8.9；v4.65 音乐库多选 + 标签分域（2026-12-10）——① 出片中的黑卡不再被临时通知覆盖（通知改浮层黑卡叠在卡上方 8px）；② 音乐库多选（列表/网格勾选圈 + 深色批量条：全选 / 打标签 / 批量删除，Ctrl/⌘+A、Delete、Esc）；③ 标签分域 `tags.scope=media|music`（音乐与素材的侧栏、标签管理、单曲编辑、批量打标签彻底分开，同名标签可并存），DB `user_version` 3→4 启动自动热备份迁移（只被音乐引用的标签转域、双用标签建 music 副本、媒体标签 id 不变），真实库已迁移（备份 `library/backups/library-20261210-182736.db`）；验收：迁移三分支单测 + 标签 API 15 项 + 测试库整链 UI 0 报错；截图 `work/ui-shots/v4.65/`；报告 `work/audit/v4.65-music-sel-tags-report.md`；tokens 仍 v8.9；v4.63 实现落地（2026-12-10）——左轨 3→4 项（新增**音乐库**：上传/标签/试听/四态/网格）；任务拆「创建第一步 / 输出与包装」，第一步 3 面板 + 页头摘要条 + 紧凑换片卡，**C 全屏抽屉** 5 分区（输出规格/画面/音频 BGM/字幕/包装）+ 摘要卡 + 底操作条；音乐库后端（`music`/`music_tags` 表、`library/music/`、`/api/music*`）；BGM 四范围（全局/按框架批次/单条成片/片段，级联覆盖，混音不替换原声，裁剪/淡入淡出/循环，渲染插在 concat 后 loudnorm 前）；字幕（原片遮挡百分比框选 blur/bar/crop + whisper-medium 生成字幕，时间轴按裁剪/变速/CTA 映射，libass 烧录；**默认关，显式开启才重编码**）；真实库已迁移 `user_version=3`（迁移前备份 `library-20261210-171945.db`）；验收：C1 57/57、C2 41/41、C3 28/28、B 22/22、music 101/101、bgm 186/186、asr 70/70、sub 262/262、S3 130/130、S4S5 125/125、S8 91/91；Windows kit `dist-kit/WAMX-build-kit-2026-12-10-v4.63.zip`；v4.62 成片管理闭环（B 批）——任务页成片 tab：① 多选（卡片勾选圈 + 墨边、深色批量条、Ctrl/⌘+A 全选 / Delete 删除 / Esc 退出）；② 批量重命名（加前缀 / 查找替换 / 服务端预览，磁盘文件与 DB 同步改名、同名 _2）；③ 批量删除（确认 + 可选「同时删除硬盘文件」，清理封面缓存）；④ 导出 CSV 清单（UTF-8 BOM、写进成片目录，选中时只导选中）；⑤ 回传素材库（引用式登记/更新，缩略图自动生成）；顺带修 `library.persist_media` 更新分支 sqlite3 传参错（重复收录/重扫会 TypeError）；tokens 仍 v8.8）；v4.61 候选级每段裁剪（C3，基础剪辑第二批收尾）——框架库候选卡：左下剪刀按钮（常显、已裁剪墨边/淡底）+ 名称下「取 0:02–0:06」摘要 + 时长改为裁剪后；裁剪弹窗：视频预览 + 入/出双滑杆 + 0.1s 数值输入 + 摘要/错误行 +「清除裁剪」；裁剪落在候选上（同一候选被所有任务共享），精度 0.1s、最短 0.5s；渲染：带裁剪输入 `trim/atrim + setpts`，带裁剪一律重编码（实测 concat `-c copy` 的 inpoint 只能落关键帧、且时长 +0.09–0.15s，达不到 0.1s 精度），未裁剪仍走流拷贝；日志标「裁剪」，成片时长/预览片段按裁剪后算；tokens 无变化（仍 v8.8））；v4.60 包装（C2）——「输出与包装」新增「包装」分区：① 水印：素材缩略图/清除 + 九宫格 3×3 位置（28px，选中墨底+反色圆点）+ 大小（小/中/大 = 宽 10/15/25%）+ 透明度（低/中/高 = 40/70/100%），渲染在 concat 与全局滤镜后 overlay（等比只改宽、九宫格边距 3%、shortest=1 由主片收尾）；② 片尾 CTA：图片 + 时长 2/3/5s，图片按秒数循环成尾段参与 concat（无音轨补静音、总时长 +N 秒、比例不同走填充）；③ 素材库：设置浮层「包装素材 · 管理」+ 素材弹窗（上传 PNG/JPG/WEBP ≤10MB、多选、自动选中、删除），存 `library/assets/` 复用 assets 表；任务 config 新增 `watermark`/`cta`（空=关闭，旧任务兼容，素材缺失降级跳过并记日志）；tokens 仍 v8.8）；v4.59 效果面板重排——去掉右侧 11px 范围小字（改按钮 title）、废掉 24px 自绘分段，改为左列「开关 + 名称」+ 右侧「轻/标准/强」三张档位卡（36 高、撑满、选中墨边 + 淡底 + 勾选圈 200ms 弹入、hover 抬升），镜像改 13px 说明行；点档位即开启该效果；1366 档位卡 87×36、1024 160×36，面板 241→261；v4.58 输出与包装（基础剪辑第二批 C1）——任务页左列「成片尺寸」下方新增可折叠面板（默认收起，一行摘要；C2 再加「包装」分区）：① 命名规则：预设（默认/带日期/简洁）+ 自定义模板 + 即时预览（预览走服务端同一套清洗规则，保证=落盘文件名），变量 {框架}/{序号}/{比例}/{日期}/{时间}（另 {条目} 兼容旧命名），Windows 非法字符→`-`、保留名加下划线、同目录重名自动 `_2/_3`；② 音量归一：开关默认关，单遍 `loudnorm=I=-14:TP=-1.5:LRA=11`，放在 concat 与 atempo 之后，开启即禁用流拷贝；③ 画面填充：黑边/模糊背景（默认，`split`+`scale=increase,crop`+`boxblur=20:2`+`overlay` 居中）/裁切（`scale=increase+crop`），仅在输入比例≠成片比例时生效；④ 封面帧：首帧/第 N 秒，出片后抽帧存 `library/.covers/<result_id>.jpg`，成片卡优先用它、越界回退首帧并写日志；DB `user_version` 1→2（candidates.trim_in/out 预留给 C3、results.cover、assets 表预留给 C2）；tokens 仍 v8.8）；v4.57 效果强度档位（变速/放大/调色各加「轻/标准/强」，默认标准；变速 ±2/±4/±6%，放大裁 1/1.5/3%，调色饱和 0–4/0–8/0–15% 配色相 ±1/±2/±4°；镜像保持约半数；效果面板改四行「开关+名称 / 档位 / 范围提示」；开启提交档位字符串、关闭提交 false，后端兼容旧 true=标准；tokens 仍 v8.8）；v4.56 效果面板收敛（按产品要求移除「片头/片尾」两行与说明，只留变速/镜像/放大/调色 4 开关；后端 `vary.intro/outro` 与渲染归一保留，仅收入口；移除任务页「输出位置」行，全局设置保留；「缩放」改名「放大」，hint 1.5%，日志同步；选材弹窗恢复候选专用；tokens 仍 v8.8）；v4.55 任务效果面板 + 渲染地基（任务页新增「效果」：变速/镜像/缩放/调色 4 开关 + 片头/片尾选材（单选、可与主体不同分辨率）；出片前统一归一 scale+pad/fps/SAR/yuv420p，片头片尾无音轨补静音，仅无差异且源尺寸/帧率一致时走流拷贝快路径，两条路径都剥元数据；日志每条追加效果标记；tokens 仍 v8.8）；v4.54 键盘与快捷键（Esc 改顶层优先并修两处层级 bug：多选态下弹窗 Esc 先退出多选、详情重命名 Esc 同时关详情；输入框 Enter/Esc 不冒泡、输入法组合不触发；新增 `/` 聚焦搜索、`Ctrl/⌘+A` 全选、`F2` 素材卡重命名、`Delete` 多选删除（走确认）、`Alt+↑↓` 槽位排序、`Ctrl/⌘+Enter` 开始出片、`?` 快捷键帮助浮层（轨底 ⋯ 也有入口）；确认弹窗 info 类默认主按钮、danger/warn 默认取消；关键按钮补 title 键位提示；tokens 仍 v8.8）；v4.53 P2/P3 批次（spec-audit 收口）——任务列表加载失败进错误态（横幅+重试，空态只在成功且为空）；`errText` 兜底中文；筛选行/任务行补 `aria-pressed`；重命名输入框恢复焦点环；`--thumb-scrim` 55→62（片段角标白图 4.35→≈4.8）；批量条按钮 34 命中区 + 破坏项虚线；4 处 1.5 描边统一 1.8；删重复 `cardIn`；「?」按钮可点击出提示；候选空态就地「添加候选」；裸值等价清理（圆角 11 / 字号 1 / #fff 7）；tokens v8.8）；基础设施（无视觉变化）——`library/backups/` 启动热备份（SQLite backup API，WAL 安全；一天一份、保留 5 份，迁移前强制备份）+ `PRAGMA user_version` 迁移基线；`logs/wamx-YYYYMMDD.log` 日志落盘（stdout/stderr + uvicorn 错误 + 未捕获异常，保留 7 天）；`/api/library/info` 返回备份与日志路径）；v4.51 任务页两栏挤压收窄（1201–1400 配置列 490→430，队列行让出 60px，1366 队列 478→538、1201 313→373；比例卡仍一行三张；1401 起恢复 490；tokens v8.7 新增 `--task-col-w-narrow`）；v4.50 任务中断态与成片入口（启动时把上次遗留的 pending/running 任务落库为「已中断」——行内徽标 + 虚线失败样式 + 原因摘要 + 「重跑」按钮，关窗/断电不再永久卡「出片中」；任务侧栏「成片」tab 页头加「打开文件夹」；失败/已取消/已中断进度条统一灰色；出片目录 concat 清单 .txt 渲染后删除；tokens 仍 v8.6）；v4.49 任务队列行重排（动作区不再竖排进右列——行改两行网格：状态/名称+元信息/行动作 + 进度条与「换组再出」同排；「换组再出」由无选中态的分段控件改为标签 + a/b/c 28px 幽灵动作按钮；行高 91/143 → 统一 93，失败/取消/产出不足 112–113；排队中·出片中只留「取消」、其余只留「打开文件夹」；进度条与百分比跨行对齐，行内边距与 tab 栏对齐）；v4.48 候选批量条「设为组」改为动作按钮（a/b/c 幽灵按钮 + 分隔线 + 移回未分配，不再用没有选中态的分段控件；点击后换区/计数/清空选择不变）；v4.47 框架库候选分组 Tab（未分配 / a 组 / b 组 / c 组 + 计数，候选卡去掉 a/b/c 角标；tab 复用全站 iOS 胶囊滑动，切 tab 清空多选；新候选默认「未分配」，固定组严格匹配、无候选跳过并记日志，轮换/随机只用已分配候选；批量条加「未分配」；样张 20/21 采纳；tokens 仍 v8.6）；v4.46 扫描弹窗去掉两段说明小字（顶部路径说明 + 底部 macOS 终端提示；弹窗只留输入/最近扫描/入库类型/按钮，「文件保持原位」由素材库空态承担）；v4.45 扫描弹窗「最近扫描」列表（`scan_roots` 按时间倒序、最多 5 条，点击填入、行尾删除，开始扫描失败改内联提示；路径输入保留到 M4 Tauri 原生选择器，产品确认不做后端系统对话框、最终不保留手输兜底）；v4.44 P1 缺陷修复（批量删除两步确认合并为单弹窗 + 「同时删除硬盘文件」勾选，取消 = 真中止；确认弹窗小字左对齐重排 + 勾选键盘可达；「导入文件」改原生 button 键盘可达；accent-bg 上 12px 信息文字 4.26–4.45 → 14.13–14.77，tokens 仍 v8.6；样张 19 的 A 案落地）；v4.43 成片尺寸比例卡（图形 + 比例 + 方向 + 勾选，多选，采纳样张 A）；v4.42 成片尺寸去说明小字（删除比例/输出两段说明）+ 比例按钮重设计样张（A 比例卡 / B 图形胶囊 / C 方图格，待确认）；v4.41 任务日志从 tab 改为任务行入口（日志弹窗分级/复制/滚动，失败行原因摘要，任务页只剩队列/成片）；v4.40 任务页 tab「结果」改名「成片」+ 成片预览打开不再做卡片共享元素（关闭保留回缩）；v4.39 新建标签控件统一为「+ 新建标签」幽灵胶囊输入（详情/规则内联，标签管理/批量标签整行，样张同步）；v4.38 条数输入去掉原生上下箭头（只保留两侧 − / + 与直接输入）；v4.37 设置面板去说明小字（删除顶部说明、三项副标与底部脚注，只留设置名/控件/输出路径，说明改悬停提示）；v4.36 输出目录可手选（设置里的全局默认 + 任务页每任务覆盖，手输绝对路径并校验可写；目录仍为 `<根>/task_{id}/`）；v4.35 导入反馈进黑卡（导入中进度条、成功回执、失败常驻原因，不再用底部 Toast）+ 文件夹/标签拖拽排序（拖拽/Alt+↑↓、sort_order 持久化、落点线）；v4.34 文件夹/标签右键菜单（重命名、删除；F2 / Shift+F10 键盘同效，同名拒绝）+「未分组」筛选行（删除文件夹后素材回到未分组，文件/标签/评分不动）；v4.33 任务页配置列裁切修复（面板被 flex 压缩导致换片方式说明截断、a/b/c 示意图与比例 chip 不可见；面板恢复自然高度、配置列恢复内部滚动）；v4.32 框架库副栏移除 + 黑卡密度（规则进卡、改名收进筛选栏、展开态最多 4 块）；v4.31 素材库页头整理（去掉 subbar 筛选摘要文字、视图切换并入页头工具行、内容区上移）；v4.30 侧栏黑卡状态机与灵动岛式形变（紧凑/展开/回执三态、高度弹簧 380ms、内容交叉淡入、回执 4s 回落，三页接入）；v4.29 槽位列表 a/b/c 角标改极光绿底（品牌绿用途扩展为组字母身份）；v4.28「添加候选」弹窗去掉共享元素、动效回归与编辑规则一致的标准 modal（实测掉帧 6–12 → 4 帧）；v4.27 框架库候选卡多选角标（左上角勾选圈常显、组字母右移让位、aria-pressed）；v4.26 框架库页头去计数 + abc 组字母三组同款（墨色实心圆）+ 规则条移到 subbar 同行、「立即拉取」进页头工具行；v4.25 多选角标常显修复（`.card` 补定位容器，角标不再只在 hover 出现，并补 `aria-pressed`）；v4.24 筛选栏多维度高亮修复；v4.23 多选角标/类型徽标/卡片键盘修复；v4.22 多选勾选/单卡重命名/批量标签修复；v4.21 详情打开改为直接出弹窗（去掉共享元素，解决视频首帧闪跳）+ 静音缓冲自动播放；v4.15 素材库多选/重命名/详情停顿修复；v4.13 轨底更多菜单贴底对齐；v4.12 轨底更多菜单自适应高度 + 呼出/收起动效；v4.11 任务页标题「创建新任务」、任务侧栏副标去掉、更多菜单移到导航轨底部（dock 隐藏）；v4.10 任务 tab 黑条改成筛选栏同款动效（滑动拉长 + 到位后强调）；v4.9 任务页状态修复（极光 hover 不回黑、abc 统一黑底、tab 滑动指示条）；v4.8 任务页极光绿（CTA/固定组/进度条 + 充能/完成动效）；v4.7 任务页副栏只留「单任务合计 ≤ 100 条」；v4.6 任务页标题改「新建任务」并去掉副标；v4.5 板块定名（爆款框架→框架库、出片任务→任务后台）；v4.4 动效铺开（全项目主按钮流体 + 框架/任务列表交错 + 框架选材/任务预览共享元素）；v4.3 动效体系（全项目分段 iOS 滑块 + 导入/主按钮/Toast 流体形变 + 卡片→详情共享元素 + 列表入场/滚动轻入场）；v4.2 筛选栏动效（收起统一 B + 筛选项单条滑动黑条，到位后再强调）；v4.1 导航形态（左轨渐变黑 + 滑动玻璃胶囊 + 底部 dock + 双形态筛选栏收起 + 工具入口进筛选栏「⋯」）；v4.0 悬浮工作台（浮动图标轨/筛选栏/工具浮片/内容纸、磨砂玻璃、收起 A、1366 收起 5 列、无限滚动 + 卡片入场、轨底设置三件套；tokens v8.0 ↔ DESIGN v4.0）；v3.4 标签分类点改品牌绿（侧栏标签行 / 标签管理 9px 圆点，非状态用途）；v3.3 筛选栏可收起（默认展开，收起后内容变宽、卡片变宽不加列；键盘/记忆齐备）；v3.2 导航图标换版（轨内「爆款框架」→ 版式、「出片任务」→ 队列 + 播放）；v3.1 视觉语言定稿——深色玻璃图标轨 + 分组筛选栏 + 黑面 + 单一品牌绿 + 大圆角（真实应用 web/ 已落地；v3.0 火焰已移除）；启动动画接入真实启动（v2.6）——`web/static/splash.js` + `web/index.html` 开屏层 + `GET /api/health` 就绪探针；0.88s 故障 W、任意键跳过、每次启动一次、4s 兜底、reduced-motion 静态首帧。
**尚未完成**：Windows 真机复测（v4.79 玻璃三态 + v4.80 无边框窗口：拖动区/按钮/最大化/Aero Snap/缩放边/高 DPI）；Mac 客户端 frameless（按「Windows 先行」后置）；Tauri W0 的 Windows 部分（构建机/CI 仍未定 → NSIS 安装器、WebView2、真机冒烟未验证；W1：壳日志桥接/崩溃重启/首次启动引导/窗口位置记忆、sidecar 进程树用 `tauri-plugin-shell` 收口；W2/W3：Windows 打包与热更新）、Windows 真机全量复测（重扫/出片含 BGM+字幕/字体/性能）、模型分发方式（随包 1.2–1.5GB / 拆分包）、公测准备（激活码/文档/诊断包，联网功能仍延期）。基础剪辑第二批（C1/C2/C3）、B 成片管理闭环、比例过滤 + 1:1、6 项 UI 均已完成。动效语言已由 v4.3 动效体系 / v4.4 动效铺开落地（样张 `design/13-动效体系.html`）；其余待确认项见 `design/README.md` §6。

## 品牌与设计规范

品牌名 **WAMX**（旧品牌方案已作废）。**设计规范唯一事实源：根目录 `DESIGN.md`（当前 v4.77 ↔ 设计系统 v9.1）**，改界面先读它；token 值的唯一手写源是 `design/design-tokens.css`，`web/static/tokens.css` 由 `tools/sync_tokens.sh` 生成（改完跑脚本 + `cmp` 校验）。设计稿在 `design/`，Logo 资产在 `design/logo/`（SVG 源 + 多尺寸 PNG + Windows ICO，`gen_assets.py` 可重导出）。

视觉口径：全站黑白灰、深浅双主题；产品顶栏仅 W 标；缩略图保留素材原色；不可逆操作使用应用内确认弹窗（墨色实心 + 斜纹，不用红色）。

## M3 差异化参数（任务页「效果」面板，v4.55）

出片任务 items 支持可选 `vary` 字段：

```json
{"framework_id": 2, "count": 10, "swap_mode": "random", "ratios": ["9:16"],
 "vary": {"speed": true, "mirror": true, "color": true, "zoom": true,
          "intro": 1, "outro": 3}}
```

- `speed`：`false | "light" | "std" | "strong"`（±2% / ±2–4% / ±6%，音画同步）
- `mirror`：布尔，约半数变体水平镜像
- `color`：`false | "light" | "std" | "strong"`（饱和 0–4/0–8/0–15% + 色相 ±1/±2/±4°）
- `zoom`：`false | "light" | "std" | "strong"`（中心裁 1% / 1.5% / 3% 再拉回）
- `intro` / `outro`：片头/片尾的素材 id（**v4.56 起界面入口已移除，仅保留后端能力给历史任务重跑**）

界面：任务页「换片方式」与「成片尺寸」之间「效果」面板（整任务一套，变速/镜像/放大/调色 4 开关；v4.56 起片头/片尾入口移除）；日志每条追加效果标记。
渲染地基（v4.55）：出片前统一 `scale+pad` 到目标尺寸、fps、SAR=1、yuv420p；片头/片尾无音轨补静音；只有「无差异化 + 无片头片尾 + 源尺寸/帧率一致」才流拷贝，其余走归一重编码；两条路径都 `-map_metadata -1`。

## 输出规格与包装（v4.58 / v4.60；v4.63 起在任务「输出与包装」C 抽屉的 5 个分区里）

出片任务 items 另支持可选输出规格字段（整任务一套，提交时逐 item 写入 `tasks.config`）：

```json
{"framework_id": 2, "count": 10, "swap_mode": "random", "ratios": ["9:16"],
 "name_tpl": "{日期}_{框架}_{序号}_{比例}", "audio_norm": true,
 "fill": "blur", "cover_mode": "sec", "cover_sec": 0.5}
```

- `name_tpl`：命名模板（留空=默认 `{框架}_{序号}_{比例}`）；变量 `{框架} {条目} {序号} {比例} {日期} {时间}`（`{日期}`=YYYYMMDD、`{时间}`=HHMMSS、`{比例}` 的 `:` 换成 `x`）；未知变量原样保留
- `audio_norm`：布尔，音量归一到 -14 LUFS（`false` 默认）
- `fill`：`"black" | "blur" | "crop"`（默认 `blur`；仅输入比例≠成片比例时生效）
- `cover_mode` / `cover_sec`：`"first" | "sec"` + 秒数（默认 `first`）；封面越界回退首帧并写日志
- `watermark`：`{asset_id, position 1–9, scale 5–30, opacity 10–100}`（空对象 = 不加水印；v4.60）
- `cta`：`{asset_id, seconds 1–10}`（空对象 = 不加片尾；v4.60，总时长 +seconds）

成片管理（v4.62）：`POST /api/results/rename-preview`、`POST /api/results/batch-rename`（`{ids, prefix, find, replace}`）、`POST /api/results/batch-delete`（`{ids, remove_file}`）、`POST /api/results/batch-to-library`（`{ids}`）、`POST /api/tasks/{id}/results/export`（`{ids}` 可空 = 全部）。

音乐库（v4.63）：`GET/POST /api/music`（多文件上传 mp3/wav/m4a/aac/flac，单文件 ≤50MB）、`GET/PATCH/DELETE /api/music/{id}`、`GET /api/music/{id}/file`（试听）；文件存 `library/music/`，标签复用 `tags` + `music_tags`。
任务级 `music`（v4.63，顶层字段）：`{enabled, mode fixed|random, track_ids, volume 0.08|0.12|0.18, keep_original, loop, fade_in, fade_out, trim_in, trim_out, batch[{framework_id,...}], singles[{item_index,seq,...}], clips[{media_id,...}]}`；级联 全局 < 按框架批次 < 单条成片 < 片段；渲染 BGM 在 concat 后、loudnorm 前混音（片段覆盖时全局在该窗口让位）；启用即禁用流拷贝。
任务级 `subtitle`（v4.63，顶层字段）：`{block:{en, style blur|bar|crop, box{x,y,w,h} 源画面百分比}, gen:{en, size s|m|l, pos bottom|mid, stroke, bg none|semi}}`；省略 = 不出字幕（旧任务重跑零影响）；遮挡/生成任一开启即强制重编码；ASR 缓存 `library/.asr/`，模型放 `models/whisper-medium`（或 small）。

候选级裁剪（v4.61）：`candidates.trim_in / trim_out`（REAL，NULL = 整段；精度 0.1s、最短 0.5s、出点 ≤ 素材时长），同一候选被所有任务共享；接口 `PATCH /api/candidates/{id}` 接受 `{trim_in, trim_out}`（均为 null = 清除）；带裁剪输出走重编码，未裁剪仍流拷贝；成片时长/预览片段按裁剪后算。

接口：`GET /api/naming/preview?tpl=&framework=&ratio=&seq=` 返回预览文件名与未知变量；`GET /api/results/{id}/cover` 返回封面帧（404 → 前端回退首段缩略图）。
包装素材：`GET/POST /api/assets`（列出 / 上传 PNG·JPG·WEBP ≤10MB）、`DELETE /api/assets/{id}`、`GET /api/assets/{id}/file`（图片本体，存 `library/assets/`）。
裁剪验收：`.venv/bin/python work/audit/verify_c3.py`（28 项检查：切点/时长/音画/两段拼接/快路径回归/裁剪+水印/API 校验/跨任务共享/清除）。
成片管理验收：`.venv/bin/python work/audit/verify_b.py`（22 项检查：重命名规则/磁盘同步/同名避让/CSV/回传/删除/降级）。
迁移：`PRAGMA user_version` 1/2→3，启动时自动迁移（迁移前强制备份）；v2 新增 `candidates.trim_in/trim_out`、`results.cover`、`assets` 表；v3 新增 `music`/`music_tags` 表与 `tasks.music`/`tasks.subtitle` 列。
验收脚本：`.venv/bin/python work/audit/verify_c1.py`（命名/填充三态/音量 -14/封面/迁移/端到端；57 项检查）与 `.venv/bin/python work/audit/verify_c2.py`（水印九宫格/大小/透明度/越界、CTA 时长与画面、素材 CRUD、缺失降级、端到端；41 项检查）；报告 `work/audit/v4.58-c1-report.md`、`work/audit/v4.60-c2-report.md`。

v4.63 验收：`work/audit/verify_music.py`（101）、`verify_bgm.py`（186）、`verify_asr.py`（70）、`verify_sub.py`（262）、`verify_v463_s3_ui.py`（130）、`verify_v463_s4s5_ui.py`（125）、`verify_v463_s8_ui.py`（91）；报告 `work/audit/v4.63-report.md`。旧 `verify_c*_ui.py` / `verify_b_ui.py` 的选择器随任务页改版失效（已标 superseded，保留历史回归）。

## 启动（M1/M2）

```bash
# macOS 开发环境：双击 start.command，或
.venv/bin/python -m qcmix.serve     # 自动打开浏览器 http://127.0.0.1:8765
# Windows：start_windows.bat（正式版将打包为 exe）
```

界面说明：

- **扫描文件夹**：输入素材目录路径，全部素材收录进库（文件保持原位不复制）；之后点「重扫」自动收录新增素材、标记已删除素材为「失效」
- **导入文件**：网页上传，文件复制进 `library/media/`
- **拆条入库**：在成片详情里点「拆条入库」，自动镜头分割，片段登记为独立实体（带时间码、缩略图、来源关联），片段供 M2 框架引擎取用
- 标签 / 评分 / 文件夹 / 搜索：与 Billfish 类似的资源管理习惯

## 环境要求（开发期）

- Python 3.11+（推荐 uv 管理）
- FFmpeg / ffprobe（优先取 `tools/ffmpeg/<平台>` 或环境变量 `QCMIX_FFMPEG_DIR`）
- whisper 模型（CTranslate2 格式）：
  - 直接传模型名（如 `--model small`）会从 HuggingFace 联网下载；
  - 国内网络建议走 ModelScope 镜像，下载到本地目录后传路径：

```bash
mkdir -p models/whisper-small
BASE="https://modelscope.cn/models/gpustack/faster-whisper-small/resolve/master"
for f in config.json configuration.json tokenizer.json vocabulary.txt model.bin; do
  curl -L -o "models/whisper-small/$f" "$BASE/$f"
done
# 之后用: qcmix transcribe ... --model models/whisper-small
```

```bash
uv venv --python 3.11 .venv
uv pip install -e .
```

## 用法

```bash
# 1. 拆条：把成片拆成镜头片段 + scenes.json
qcmix split -i 素材.mp4 -o work/clips

# 2. 转写：本地 ASR，输出带时间戳的句子池
qcmix transcribe -i 素材.mp4 -o work/transcript.json --model models/whisper-small

# 3. 生成 SRT
qcmix srt --transcript work/transcript.json -o work/sub.srt

# 4. 烧录字幕（Windows 默认微软雅黑；macOS 调试用 Hiragino Sans GB）
qcmix burn -i 素材.mp4 --srt work/sub.srt -o work/burned.mp4

# 5. 按脚本拼接（M0 手动顺序；M2 起自动生成）
qcmix mix --clips-dir work/clips \
  --clips '{"clips":["clip_0000.mp4","clip_0002.mp4","clip_0001.mp4"]}' \
  -o output/mix_demo.mp4

# 6. 探测
qcmix probe -i output/mix_demo.mp4
```

合成测试素材（无需真实素材）：

```bash
bash samples/make_sample.sh   # 生成 samples/sample_source.mp4（3 场景 + 中文口播）
```

## 目录结构

```
DESIGN.md               设计规范（规则唯一事实源，v4.77 ↔ 设计系统 v9.1）
desktop/tauri/          Tauri v2 桌面壳（Rust，W0 Spike；sidecar + 原生窗口）
backend/qcmix/          Python 核心包
  cli.py                命令行入口（M0）
  segmentation.py       镜头检测与拆条
  transcribe.py         ASR 转写（句子池）
  subtitles.py          SRT 生成与烧录
  concat.py             片段拼接
  utils.py              FFmpeg 定位与媒体探测
  db.py                 SQLite 数据层（M1）
  library.py            资源库业务层（M1）
  api.py                REST API（M1）
  serve.py              服务入口（127.0.0.1，M1）
web/                    前端界面（Vue3 全局版，零外链）
  static/tokens.css     tokens 生成副本（tools/sync_tokens.sh 生成，勿手改）
  static/style.css      应用专属样式段
design/                 设计样张 01–06、tokens、主题脚本、品牌资产
docs/                   交接文档与历史设计输入
samples/                测试素材生成脚本
library/                资源库数据（不入库：缩略图/片段/数据库）
tools/                  FFmpeg/字体配置 + sync_tokens.sh
work/                   中间产物、审计报告与验收截图（不入库）
output/                 出片产物（不入库）
```

## 技术选型

| 层 | 选型 | 说明 |
|---|---|---|
| 视频核心 | FFmpeg（libx264 + libass） | 拆条/拼接/字幕烧录/未来变速调色 |
| ASR | faster-whisper（CTranslate2, CPU int8） | small 起步，正式用 medium |
| 镜头分割 | PySceneDetect ContentDetector | 可选升级 TransNetV2 |
| 语言 | Python 3.11 | 打包 PyInstaller |
| 桌面壳（M1 起） | Tauri 2 + Vue3 | Windows 用系统 WebView2，安装包小 |
| 存储（M1 起） | SQLite | 素材库与台账 |

## 里程碑

- **M0 ✅**：CLI 跑通 拆条 → 转写 → 字幕 → 拼接。
- **M1 ✅**：本地资源库 Web 应用：素材库、文件夹、标签、评分、搜索、预览、拆条入库、失效标记（后端 FastAPI 只绑 127.0.0.1）。
- **M2 ✅**：组合引擎：句子角色标注（钩子/卖点/信任/促销/CTA）+ **按框架批量生成**版本；框架编辑器 + 出片任务面板 + 渲染引擎。
- **M2.5 ✅**：设计系统 v6 / DESIGN.md v2.5 落地：黑白灰双主题、WAMX 品牌、弹窗/无障碍/动效规范、token 单源。
- **M2.6 ✅**：v3.1 视觉语言（文档 v3.1 ↔ tokens v7.1）：深色玻璃图标轨 + 240 筛选栏 + 黑面 + 唯一品牌绿 + 大圆角（v3.0 火焰已移除）；真实应用三页与样张 01–06 同步，web 端 token 单源（`web/static/tokens.css` 由 `tools/sync_tokens.sh` 生成）。
- **M2.7 ✅**：v3.2 导航图标换版：轨内「爆款框架」改为版式 glyph、「出片任务」改为队列 + 播放；素材库三层叠片保留；轨补 `--ink-card` 实底（浅色主题轨成立为黑面，桌面壳透显时恢复玻璃）；tokens 值无改动。
- **M2.8 ✅**：v3.3 筛选栏收起/展开（推挤版）：240→0 240ms，固定 4/3 列只变宽，面板 `inert` + 焦点回轨底按钮 + `localStorage wamx-side`；tokens 无改动。
- **M3.43 ✅**：v4.43 成片尺寸比例卡：文字胶囊 → 三列比例卡（图形 + 比例 + 方向 + 勾选），选中墨边 + 淡底 + 勾选；多选 `role=group` + `aria-pressed`；490 列一行三张，无品牌绿/黑面；样张 18 的 A 案落地。
- **W0 ✅（桌面壳）**：v4.78 Tauri v2 W0 Spike（产品定 Tauri 路线后的第一步）：`serve.py` sidecar 无界面模式、`QCMIX_PROJECT_ROOT` 数据根、`desktop/tauri/` 壳（窗口/单实例/健康检查/加载 watchdog/关窗杀 sidecar/错误页/冒烟钩子）、`WAMX.spec` 参数化、Windows 构建脚本 + CI 草案 + 打包文档；macOS 冒烟 `verify_desktop_shell.py` 16/16；Windows 构建机待定；报告 work/audit/v4.78-tauri-w0-report.md。
- **M3.77 ✅**：v4.77 比例过滤放宽 + 1:1 语义（产品确认「按建议执行」）：候选选材同比例优先 + 跨比例回退（任务级 `allow_mixed_ratio` 默认开；关闭 = 旧行为）、成片尺寸副标与「允许其他比例素材（自动填充）」开关、1:1 画布 1080×1080、跨比例日志标注、字幕识别范围同步；tokens 仍 v9.1；验收 verify_ratio 44/44 + verify_v477 53/53 + 标准档全量回归；报告 work/audit/v4.77-ratio-fill-report.md。
- **M3.76 ✅**：v4.76 6 项 UI 待定落地（产品拍板「按建议执行」）：镜像约半数/全部档位（后端 mirror half/all，旧 true 兼容）、效果区全部关闭 + 数值 aria、框架列表限高 2 行 + 渐隐、换片卡 title、music-row 组件登记 + ARIA/对比度/reduce 3 处补漏、档位卡组宽 300→436；tokens 仍 v9.1；验收 verify_v476 101/101 + 标准档全量回归（旧脚本适配 2 处）；报告 work/audit/v4.76-6项落地-report.md。
- **M3.75 ✅**：v4.75 搜索框聚焦态（产品拍板 D 冷光外扩）：描边 `--text-2` + 3px `--accent-bg` 外扩替代 input outline 大框；页头焦点环落玻璃胶囊、弹窗内搜索框（选材/选音乐）一并改；tokens 无新增值（仍 v9.1）；验收 verify_v475.py 75/75 + 标准档全量回归；截图 work/ui-shots/v4.75/；报告 work/audit/v4.75-search-focus-report.md。
- **M3.74 ✅**：v4.74 页头工具浮片玻璃化（产品拍板 B 薄雾玻璃）：页头浮片底 `--glass-chip-bg` 84%→55%（浅/深）+ `--glass-chip-blur`（blur24 saturate150）+ `--glass-chip-line` + `--sh-chip-inset`；主按钮保持墨黑实心无内高光；solid/reduced-transparency 降级回实心；tokens v9.0→v9.1（+3 token）；验收 verify_v474.py 135/135 + 标准档全量回归；截图 work/ui-shots/v4.74/；报告 work/audit/v4.74-chip-glass-report.md。
- **M3.73 ✅**：v4.73 页头搜索框图标/文字重叠修复（页头 svg 回归 flex 流 + input flex:1；verify_v472 补 16 条 → 155/155；tokens 仍 v9.0）；另出「页头悬浮按钮玻璃化」4 方案样张待拍板（`work/mockups/2026-12-10-按钮玻璃/`）。
- **M3.72 ✅**：v4.72 内容纸玻璃 + 卡片悬浮（Phase A）：四主界面 `.content-sheet` 80% 玻璃 + `blur(24px) saturate(140%)`（与筛选栏同材质）、`.card/.r-card/.cand .cv` 93% 白 + 常驻柔影 + hover 抬升、删音乐库与任务页两处纸面小字、solid/系统 reduced-transparency 降级补 `backdrop-filter:none`；tokens v9.0（+4 token）；验收 verify_v472.py 139/139 + 标准档全量回归；Phase B（Mac 透明窗口 + 40% 柔化层）/ Phase C（Windows 原生壳）挂起。
- **M3.71 ✅**：v4.71 滚动条收细：10 → 6px（滑块整宽 6px、圆角 3，去透明内缩边框），滚动显示/停手淡出不变；验收 verify_v470.py 31/31（含 6px 断言）；快速档，全量回归已登记待补跑；tokens 仍 v8.9。
- **M3.70 ✅**：v4.70 全局滚动条半隐藏：`::-webkit-scrollbar` 滑块默认透明，滚动时（`html.is-scrolling`）显示 `--line-3`、停手 900ms 淡出（200ms 过渡）；scroll 捕获阶段监听覆盖全部滚动容器；滚动条占位不变、无布局抖动；验收 verify_v470.py 28/28 + 全量回归；tokens 仍 v8.9。
- **M3.69 ✅**：v4.69 页头浮片内部垂直居中：`.head-line` baseline→center、页头 `.seg` align-items:center，成片/片段选中态与标题不再贴顶（5/5、7.6/7.6）；上一版页头间距 16px 已回滚；验收 verify_v469.py 40/40 + 全量回归；交付样张同步重出；tokens 仍 v8.9。
- **M3.68 ✅**：v4.68 输出与包装抽屉去说明小字：删除 5 分区 16 处红框（18 个文本元素）辅助说明——变量行 / 整批重编码提示 / 效果与镜像说明 / 填充条件 / BGM 混音与先选曲提示 / 淡入淡出默认值（保留「默认中」）/ 循环说明 / 无候选参考画面行 / 两条遮挡提示 / 按百分比注 / 首识别耗时 / 水印片尾空态；关键信息改悬停 `title`；删 `.pd-sec-note/.fx-note/.pd-note` 样式；验收 verify_v468.py 41/41；tokens 仍 v8.9。
- **M3.63 ✅**：v4.63 新功能布局改版（样张定稿）：左轨 4 项（+音乐库）；任务两步（第一步 3 面板 + 页头包装摘要条，效果移入包装）；包装定稿 C 全屏抽屉（左轨压暗不可点、实底、5 分区 + 摘要卡 + 底条；B 页留对照）；音乐库行内试听 + 四态；BGM 四范围 + 滑杆淡化；字幕遮挡框选 + 生成样式；水印大小/透明度滑杆；tokens v8.9（+3 个 --media-mark*）。样张 work/mockups/2026-12-10-新功能/，交付说明 docs/UI交付-2026-12-10-音乐库-字幕-布局.md。
- **M3.62 ✅**：v4.62 成片管理闭环（B 批）：成片 tab 多选（勾选圈 + 墨边 + 深色批量条，Ctrl/⌘+A / Delete / Esc）；批量重命名（前缀/查找替换 + 服务端预览，磁盘与 DB 同步、同名 _2）；批量删除（确认 + 可选删文件，清理封面缓存）；导出 CSV 清单（UTF-8 BOM）；回传素材库（引用式登记/更新）；修 `persist_media` 更新分支 sqlite3 传参错；tokens 无变化（仍 v8.8）。
- **M3.61 ✅**：v4.61 候选级每段裁剪（C3）：框架库候选卡剪刀按钮（常显、已裁剪墨边/淡底）+「取 0:02–0:06」摘要 + 裁剪后时长；裁剪弹窗（视频预览 + 入/出双滑杆 + 0.1s 输入 + 清除裁剪），候选级共享、精度 0.1s、最短 0.5s；渲染 trim/atrim + setpts，带裁剪一律重编码（copy inpoint 实测吸附关键帧 +0.09–0.15s 不达精度）、未裁剪仍流拷贝；日志/成片时长/预览片段按裁剪后；tokens 无变化（仍 v8.8）。
- **M3.60 ✅**：v4.60 包装（C2 基础剪辑第二批）：任务页「输出与包装」新增「包装」分区——水印（缩略图/清除 + 九宫格 28px 位置 + 大小 小中大 = 宽 10/15/25% + 透明度 低中高 = 40/70/100%）、片尾 CTA（图片 + 时长 2/3/5s）；设置浮层「包装素材 · 管理」+ 素材弹窗（上传 PNG/JPG/WEBP ≤10MB 多选、自动选中、删除），素材存 `library/assets/`；渲染 concat/全局滤镜后 overlay 九宫格（等比只改宽 + 透明度、`shortest=1` 主片收尾），CTA 图片按秒数转尾段（无音轨补静音、时长 +N 秒）；config 新增 `watermark`/`cta`；tokens 无变化（仍 v8.8）。
- **M3.59 ✅**：v4.59 效果面板重排：左列「开关 + 名称 14/500」+ 右侧「轻/标准/强」三张档位卡（36 高、3 等分撑满、白底 `--line-1`、选中墨边 + 淡底 + 14px 勾选圈 200ms 弹入、hover 抬升 1px、按压 0.97）；镜像无档位 → 13px 说明行；去掉 11px 范围小字（改 title）；点档位 = 选中并开启该效果、关闭态降 text-2；1366/1280（内宽 380）87×36、1024（内宽 600）160×36，面板 241→261，无横向滚动；tokens 无变化（仍 v8.8）。
- **M3.57 ✅**：v4.57 效果强度档位：变速/放大/调色各加「轻/标准/强」（标准=v4.55 原值；变速 ±2/±4/±6%，放大裁 1/1.5/3%，调色饱和 0–4/0–8/0–15% 配色相 ±1/±2/±4°）；镜像保持约半数；效果面板改四行（开关+名称 / 档位胶囊 / 范围提示），开启时提交档位字符串、关闭提交 false，后端 `_vary_level` 兼容旧 `true`=标准。tokens 无变化（仍 v8.8）。
- **M3.56 ✅**：v4.56 效果面板收敛：移除「片头/片尾」两行与说明（后端 `vary.intro/outro` 与渲染归一保留）；移除任务页「输出位置」行（全局输出位置仍在设置，新建任务不再提交 output_dir）；「缩放」改名「放大」（hint 1.5%，出片日志同步）；选材弹窗恢复候选专用、删除单选分支与相关 CSS。tokens 无变化（仍 v8.8）。
- **M3.55 ✅**：v4.55 任务效果面板 + 渲染地基：任务页新增「效果」（变速/镜像/缩放/调色 4 开关 + 片头/片尾单选，整任务一套）；渲染前统一归一（scale+pad 到目标尺寸、fps、SAR=1、yuv420p），片头片尾允许不同分辨率/无音轨（补静音），仅无差异且源尺寸帧率一致才流拷贝，两路径均剥元数据；日志每条追加效果标记；选材弹窗支持单选模式。tokens 无变化（仍 v8.8）。
- **M3.54 ✅**：v4.54 键盘与快捷键：Esc 改顶层优先（弹窗 → 行菜单/设置 → 多选；危险确认不响应），修复「多选态下弹窗 Esc 先退出多选」与「详情重命名 Esc 同时关详情」；输入框 Enter/Esc 不冒泡、`isComposing` 不触发；新增 `/` 聚焦搜索、`Ctrl/⌘+A` 全选、`F2` 素材卡重命名、`Delete` 多选删除（确认弹窗兜底）、`Alt+↑↓` 槽位排序、`Ctrl/⌘+Enter` 开始出片、`?` 快捷键帮助浮层（轨底 ⋯ 亦入口）；info 确认默认主按钮、danger/warn 默认取消；工具/空态 title 补键位。tokens 无变化（仍 v8.8）。
- **M3.53 ✅**：v4.53 P2/P3 批次（spec-audit 收口）：任务列表失败不再静默成空态（错误横幅 + 重试，空态只在成功且为空）；`errText` 英文原文只进控制台/日志、兜底中文；筛选栏选中行与任务行补 `aria-pressed`；原地重命名输入框恢复 `:focus-visible` 墨环；`--thumb-scrim` 55→62（`片段` 角标压白图 4.35→≈4.8）；批量条 `.bbtn` 视觉 30 + `::after` 34 命中区、「移除资源库/删除」虚线双编码；4 处 1.5 图标描边统一 1.8（13px 对勾 2.4 例外）；删 `style.css` 重复 `cardIn`；「?」按钮可点击出提示；候选空态补就地「添加候选/立即拉取」；裸值等价清理（圆角 11 / 字号 1 / `#fff` 7，残留间距/rgba/特殊时长登记）。tokens v8.8。
- **M3.51 ✅**：v4.51 任务页两栏挤压收窄：`@media (min-width:1201px) and (max-width:1400px)` 时 `.workspace` 用 `--task-col-w-narrow`（430）替换 `--task-col-w`（490），队列行让出 60px（1366 478→538、1201 313→373）；1401 起恢复 490，1024–1200 单列不变；比例卡仍一行三张（卡宽 121），换片方式三卡换行不裁切；tokens v8.7（新增 1 个 token）。
- **M3.50 ✅**：v4.50 任务中断态与成片入口：`serve` 启动时把上次遗留的 pending/running 任务写成 `interrupted`（日志 `[中断]`、`finished_at`），任务行徽标「已中断」+ 虚线失败行 + 原因摘要 + 仅「重跑」（同配置新建任务），已产出成片保留并计入「失败」筛选；成片 tab 页头新增「打开文件夹」（仅选中任务且有成片时）；失败/已取消/已中断进度条统一 `progress fail` 灰；出片 concat 清单 `.txt` 渲染后删除（CLI 同步）。tokens 无值变化（仍 v8.6）。
- **M3.49 ✅**：v4.49 任务队列行重排：`.task-row` 改 3 列 × 2 行网格（行1 状态 / 名称+元信息 / 行动作；行2 进度 + 固定 152px 换组再出簇位），行高统一 93（失败/取消/产出不足 112–113）；「换组再出」改 11px 标签 + a/b/c 28px 幽灵按钮（命中区 34×34，仍走确认弹窗），不再用无选中态的 `.seg`；排队中/出片中只留「取消」、其余状态只留「打开文件夹」；元信息单行省略、行内边距与 `.tabs` 对齐；1366/1440/1024 × 浅深验收。tokens 无值变化（仍 v8.6）。
- **M3.48 ✅**：v4.48 候选批量条「设为组」改动作按钮：a/b/c 幽灵按钮 + 1px 分隔线 + 「移回未分配」，替代原无选中态的分段控件；行为不变，1366/1024 一行放下。
- **M3.47 ✅**：v4.47 框架库候选分组：候选区改分组 Tab「未分配 / a 组 / b 组 / c 组」+ 计数，卡片去 a/b/c 角标；tab 胶囊滑动（复用 `.seg` 360ms 弹簧，面板 160ms 淡入、不重播交错，切 tab 清空多选、左右键/Home/End）；组语义——新候选（手动 + 规则拉取）默认未分配，固定组严格匹配 a/b/c、无候选跳过并记日志，轮换/随机排除未分配；批量条加「未分配」；`POST candidates` 默认 `letter=`、`PATCH` 接受空串；旧数据不迁移。样张 20（B）/21（A）已采纳。
- **M3.46 ✅**：v4.46 扫描弹窗去说明小字：删除顶部路径说明整段与底部「macOS 拖进终端复制路径」提示，弹窗只留输入 / 最近扫描 / 入库类型 / 按钮；「文件保持原位、不复制」由素材库空态承担。
- **M3.45 ✅**：v4.45 扫描弹窗最近扫描列表：`GET /api/scan_roots` 按 `created_at` 倒序（同目录再扫刷新时间戳），弹窗输入框下列最近 5 条（点击填入、`role=button`、行尾删除 34 命中区 + aria-label、空列表隐藏）；开始扫描失败改为内联错误（`role=alert` + `.input.err`），不再只弹 Toast。路径输入保留为过渡，等 M4 Tauri 原生目录选择器（产品确认不做后端系统对话框桥接，最终不保留手输兜底）。
- **M3.44 ✅**：v4.44 P1 缺陷修复：① 批量删除确认两步合并为单弹窗——正文写清对象与后果，「同时删除硬盘文件（不可撤销）」显式勾选，勾选后主按钮变「连文件一起删」，取消 = 真中止（零 DELETE 请求）；修复三处 `message`→`msg`；② 确认弹窗小字重排：正文单行按内容宽居中 / 多行 340 宽左对齐 + 1px 分隔线选项行，`.check` input 透明覆盖（Tab/Space 可达）；③「导入文件」label → button，Tab 可达、Enter/Space 打开选择器，视觉不变；④ accent-bg 上 12px 信息文字统一 `--text-1`（4.26–4.45 → 14.13–14.77），信息条内嵌分段内层轨道改 `--bg-1`。tokens 无值变化（仍 v8.6）。
- **M3.42 ✅**：v4.42 成片尺寸去说明小字：删除比例/输出两段说明；面板只留标题、比例按钮、输出输入；比例按钮重设计样张 `design/18-成片尺寸-按钮方案.html`（A/B/C 三案，待确认后落地）。
- **M3.41 ✅**：v4.41 任务日志改为按任务入口：去掉日志 tab；任务行文档图标打开日志弹窗（分级、复制、56vh 滚动），失败行显示原因摘要，完成但产出少于计划显示「产出 x/y · 查看日志」；样张 03 同步。
- **M3.40 ✅**：v4.40 任务页「成片」与预览动效：tab「结果」→「成片」；成片预览打开直接出标准弹窗（不再卡片放大），关闭仍保留 420ms 回缩，Esc 同效；样张 03 同步。
- **M3.39 ✅**：v4.39 新建标签控件统一：`.tag-add` 幽灵胶囊输入（+ 图标、34 命中/26 视觉、focus 墨边 + 3px 光环）替换详情/规则里无样式的默认输入；标签管理、批量标签用 `.block` 整行变体（标签管理保留「添加标签」按钮）；样张 04 同步；Enter 添加逻辑不变。
- **M3.38 ✅**：v4.38 条数输入去掉原生上下箭头：`.stepper` 隐藏 Chromium 原生步进按钮（`appearance:textfield`），只保留两侧 − / + 与直接输入；无 token 值变化。
- **M3.37 ✅**：v4.37 设置面板去说明小字：删除顶部说明、减少透明/减少动效/输出位置三项副标与「设置保存在本机。」，只保留标题、设置名、控件、输出路径与按钮；说明改到设置名 `title`；面板高度约 286；顺带修掉 10px `text-3` 脚注对比度债。
- **M3.36 ✅**：v4.36 输出目录可手选：设置新增「输出位置」全局默认（显示/更改/恢复默认，服务端校验绝对路径与可写）；任务页新增每任务「输出位置」（留空用默认）；新增 `settings` 表、`GET/PUT /api/settings/output`、`tasks.output_dir`（旧任务回退默认），新建任务写入解析后的绝对路径。
- **M3.35 ✅**：v4.35 导入反馈进黑卡 + 文件夹/标签拖拽排序：导入中黑卡展开进度条、成功回执 4s、失败常驻（原因 + 关闭），移除导入 Toast；文件夹/标签行可拖拽排序（2px 落点线、45% 源行透明），Alt+↑↓ 键盘等效，顺序持久化 `sort_order`（新增 `POST /api/folders/reorder`、`/api/tags/reorder`，新建追加末尾）。
- **M3.34 ✅**：v4.34 文件夹/标签右键菜单 + 未分组：右键或 Shift+F10 呼出「重命名 / 删除」，F2 直接重命名；重命名走应用内输入弹窗、同名拒绝（新增 PATCH 文件夹/标签接口）；删除文件夹后素材回到「未分组」（文件、标签、评分不动），删除标签只解除关联；新增「未分组」筛选行与 `/api/media?unfiled=1`、`/api/stats.unfiled`。
- **M3.33 ✅**：v4.33 任务页配置列裁切修复：`.config-col` 在 ≥1201 宽 sticky + 列内滚动，但面板被默认 `flex-shrink` 压到小于内容高度并被 `.panel` 圆角裁切（换片方式说明截断、a/b/c 示意图与比例 chip 不可见且滚不动）；补 `.config-col > .panel { flex:none }`，三档分辨率面板恢复自然高度、列可滚动。
- **M3.32 ✅**：v4.32 框架库副栏移除 / 黑卡密度：删除 subbar（槽位上下文交给筛选栏与黑卡）；规则描述进黑卡并允许换行；改名收到筛选栏（悬停铅笔 / 双击 / F2）；黑卡展开态最多 4 块，素材库说明行删除、任务出片中隐藏数字。
- **M3.31 ✅**：v4.31 素材库页头整理：删除 subbar「筛选摘要 · 共 N 个」文字行；视图切换占位并入页头工具行（重扫左侧、选中淡底）；内容区整体上移。
- **M3.30 ✅**：v4.30 侧栏黑卡状态机：紧凑（数字）/展开（状态 + 极光进度 + 文字入口）/回执（4s 回落）三态；高度弹簧 380ms + 内容交叉淡入，三页接入（失效 / 空槽位 / 出片进度与失败），回执来自扫描/导入/加候选/规则拉取/开始出片/任务完成；tokens v8.6。
- **M3.29 ✅**：v4.29 槽位组字母：左侧槽位列表 a/b/c 角标改极光绿底 + 墨色字母（候选卡/选段保持墨色，避免与绿色勾选圈混淆）。
- **M3.28 ✅**：v4.28 选材弹窗动效：去掉「添加候选」共享元素，打开/关闭回归标准 modal（与编辑规则一致），掉帧 6–12 → 4 帧。
- **M3.27 ✅**：v4.27 框架库候选多选角标：`.cand` 左上角常显勾选圈（选中品牌绿+对勾 / 未选中 scrim 深底+白圈），组字母右移让位，补 `aria-pressed`。
- **M3.26 ✅**：v4.26 框架库页头 / abc / 规则：页头去掉「N 槽位 · M 候选」；`.gletter` a/b/c 三组同款（墨色实心圆 + 反白字）；subbar 右侧规则条去掉、规则描述并入「N 候选 · 规则拉取」同行，「立即拉取」移到页头自动拉取开关之后（带 loading）。
- **M3.25 ✅**：v4.25 多选角标常显：`.card` 补 `position:relative`（修勾选圈以 `.app-shell` 为包含块、只在 hover 出现的问题），多选态全部卡片常显角标（选中品牌绿+对勾 / 未选中 `--thumb-scrim` 深底+白圈），卡片补 `aria-pressed`。
- **M3.24 ✅**：v4.24 筛选栏多维度高亮：`.side-item.active` 恢复选中底色/文字，类型+标签同时高亮。
- **M3.23 ✅**：v4.23 多选角标：`select-mode` 补 body（所有卡显示勾选圈、移开不消失）；片段/成片徽标统一；重命名按钮 tabindex=-1。
- **M3.22 ✅**：v4.22 多选/重命名/批量标签修复：勾选态不可变更新、重命名空名失焦恢复、批量标签可新建。
- **M3.21 ✅**：v4.21 详情打开：去掉共享元素（实测卡顿/闪帧），直接出弹窗 + 视频静音缓冲自动播放；关闭保留反向共享；框架/任务共享不变。
- **M3.15 ✅**：v4.15 素材库多选 + 批量操作 + 单卡/批量重命名 + 详情乐观渲染/共享媒体隐藏/预取；删除二次确认。
- **M3.13 ✅**：v4.13 轨底更多菜单底边与导航轨底边对齐（向上展开）。
- **M3.12 ✅**：v4.12 更多菜单：内容自适应高度（不再拉满留白）+ 呼出/收起动效（150ms 透明 + 180ms 弹簧位移/缩放），reduced 瞬时。
- **M3.11 ✅**：v4.11 任务页标题/更多菜单：「创建新任务」；任务侧栏副标去掉；⋯ 菜单移到导航轨底部（固定浮层），dock 形态随 rail 隐藏。
- **M3.10 ✅**：v4.10 任务 tab 黑条动效：与筛选栏 `.side-ind` 同一套（240ms 滑动 + 移动中拉长 8px + 到位 300ms 后强调），初始落位、reduced 瞬时。
- **M3.9 ✅**：v4.9 任务页状态修复：极光 CTA/固定组 hover 不回退；abc 字母块统一黑底；任务 tab 改滑动指示条。
- **M3.8 ✅**：v4.8 任务页极光绿：开始出片极光 CTA、固定组极光分段、进度条极光渐变 + 充能 + 完成动效；去序号、出片比例→成片尺寸、当前组信息条排版修复；tokens v8.5。
- **M3.7 ✅**：v4.7 任务页副栏文案精简：只保留「单任务合计 ≤ 100 条」，去掉后台队列/筛选说明；tokens 无变化。
- **M3.6 ✅**：v4.6 任务页标题：「新建出片任务」→「新建任务」，去掉「选框架 → 定换片方式 → 定比例」副标；tokens 无变化。
- **M3.5 ✅**：v4.5 板块定名：「爆款框架」→「框架库」、「出片任务」→「任务后台」，左轨 / dock / 页头 / 空态 / aria-label / 当前样张同步；动作名不变；tokens 无变化。
- **M3.4 ✅**：v4.4 动效铺开：全项目主按钮流体形变 + 异步 loading；框架候选 / 任务结果交错入场；共享元素扩展到框架选材、任务成片预览；tokens v8.4 ↔ DESIGN v4.4。
- **M3.3 ✅**：v4.3 动效体系：全项目分段控件统一 iOS 滑动胶囊；导入/主按钮/Toast/详情流体形变；卡片→详情共享元素；列表入场首屏交错 + 滚动新卡首次入视口轻淡入；tokens v8.3 ↔ DESIGN v4.3。
- **M3.2 ✅**：v4.2 筛选栏动效：收起/展开 B（面板 340ms 弹簧 + 内容 300ms 侧移淡入 + 标题 200ms）；筛选项单条滑动黑条（贴筛选项左缘、滑动拉长、到位 300ms 后强调），三页侧栏统一；tokens v8.2 ↔ DESIGN v4.2。
- **M3.1 ✅**：v4.1 导航形态：左轨渐变黑 + 滑动玻璃胶囊（拉长/回弹/细高光）；可停靠底部 dock（悬停放大 + 邻居 + 上方名称 + 当前绿点）；dock 形态筛选栏贴最左且仍可收起；轨底/ dock 只留布局按钮，打开库文件夹/标签管理/设置进筛选栏头部「⋯」；tokens v8.1 ↔ DESIGN v4.1。
- **M3.0 ✅**：v4.0 悬浮工作台（产品确认）：浮动壳 + 磨砂玻璃 + 内容纸 + 工具浮片；收起 A（面板滑出 + 内容纸瞬时换宽 + 网格淡入），1366 收起 5 列 / 1024 4 列；无限滚动 + 骨架 + 卡片入场；轨底设置只保留主题/减少透明/减少动效；tokens v8.0；浏览器 `?window=1` 为模拟桌面预览，Tauri 透显为后续。
- **M2.9 ✅**：v3.4 标签分类点品牌绿（侧栏标签行 / 标签管理弹窗；唯一彩色的装饰分类用途，不做状态）。
- **启动动画 ✅（DESIGN.md v2.6）**：`design/06` 样张接入真实启动（`/api/health` + 首屏数据门控、跳过、音效、4s 兜底）。
- **M3 引擎 ✅ / 界面未接入**：去重包装：±2~4% 变速、镜像、缩放裁剪、饱和度/色相微调、片头片尾、元数据剥离；字幕样式库/封面待排期。
- **M4**：质检（黑帧/爆音/音画同步/规格）、产出台账、Windows 安装包（含 FFmpeg/模型，安装后完全离线）。

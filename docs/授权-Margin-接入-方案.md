# WAMX · Margin 激活码 + 试用期接入方案（2026-12-13 · 待产品确认）

> 状态：**已确认并执行完成**（2026-12-13）。产品拍板：接法按推荐、厂商名暂用 `WAMX`、先建 git 仓库按步提交、先出样张（已出 `work/ui-shots/v4.84/`）；实施结果与真机清单见 `docs/授权-Margin-接入.md`、报告 `work/audit/v0.9.2-license-report.md`。本文保留为方案/改文件清单记录。
> 依据：`vendor/margin-license/`（原始 SKILL.md、references/flow-and-ui.md、protocol.md、testing.md、templates/licensing.rs、sdk/license 0.2.0）。

## 1. 资料与 skill 已就位

| 项 | 位置 |
|---|---|
| 原始资料（**SDK 源码未改**） | `vendor/margin-license/`（zip `margin-license-20261211.zip`，sha256 `98202f5bb47f9e59161bb5ce5462dfd0c804ebc1beb823c6a3e857df756580fa`） |
| 项目 skill（新会话可触发） | `.dsh/skills/margin-license/SKILL.md`（指向 vendor 资料 + 本项目事实） |
| SDK 可行性 | 本机 rustc 1.100.1（SDK 要求 ≥1.95、edition 2024）；`cargo test`（SDK 自带，假服务端）**16/16 通过** |

软件代号 `wamx`；公钥 `ZM5qf2aUjEyjath1TvExSCgFP407m37CzIg6oII4ZBA=`；试用 **1 天（24h）**；测试激活码待管理员提供。

## 2. 项目侦察结论（决定接法）

| 问题 | 结论 |
|---|---|
| 语言/框架 | **Tauri v2 Rust 壳**（`desktop/tauri/src-tauri/`）+ **Python FastAPI sidecar**（`backend/qcmix/serve.py`，业务 API 全在 Python）+ **Web 前端**（Vue 3 全局版、无构建：`web/index.html` + `web/static/app.js` 4242 行 + `style.css`） |
| 程序入口 | 桌面：`main.rs::main` → 建窗口 → 起 sidecar → 健康检查 → 导航到 `http://127.0.0.1:<port>/?shell=tauri&glass=…&frame=frameless`；开发：`run_wamx.py`/`python -m qcmix.serve`（浏览器 8765） |
| 主窗口 | `desktop/tauri/src-tauri/src/main.rs` 的 `setup`：1366×800（min 1024×700）、frameless 圆角卡片、标题带 32px、`transparent(true)`、材质 Acrylic/Mica/Blur |
| 页面启动 | `web/index.html`（模板 + 开屏 `.splash`）→ `splash.js` 等 `/api/health` + `WAMX_Splash.appReady()`；`app.js mounted()` 里并发加载首屏数据后调 `appReady()` |
| 日志 | 壳：`log_shell()` → `logs/desktop-shell.log`；后端：`logs/wamx-YYYYMMDD.log`；**没有 i18n**（界面只中文） |
| 设置/主题 | 设置浮层 + `localStorage` 主题/透明度；tokens v9.5 ↔ DESIGN v4.83，单色设计（无彩色状态色） |
| 测试 | 没有 Rust 单测；验收全是 `work/audit/verify_*.py`（Playwright + 临时端口/临时库，20 套标准档全绿） |
| 打包 | Windows Tauri kit（`dist-kit/...v0.9.1.zip`）+ Mac Tauri 迁移计划中；**不改名称/图标/安装器配置** |

## 3. 接法（推荐，需你确认）

**Rust 壳用 Margin 官方 SDK 做授权校验 + Web 前端做激活页/试用提示**：

- 壳（Rust）是项目里唯一的 Rust 部分，直接 `license = { path = "…/vendor/margin-license/sdk/license" }`，接入层照 `templates/licensing.rs` 改常量，**不重写协议、不改 SDK 源码**。
- 授权状态、试用到期、离线宽限、验签、机器 ID 全部由 SDK 处理；壳只把结果通过 3 个 Tauri 命令交给页面。
- 界面在 Web（Vue），按现有 DESIGN/tokens 做激活页、试用提示、浮层；Python 后端**零改动**。
- 好处：Windows 与 Mac（迁 Tauri 后）共用同一份壳；以后热更新/打包不需要动授权逻辑；不改业务代码。
- 限制（明确告知）：
  - **浏览器开发版 8765 不门禁**（dev bridge 直接视为已授权）——否则现有 20 套 Playwright 验收和日常开发都要授权；桌面壳才真校验。
  - 不做 Python 侧 API 鉴权：极客仍可绕过壳直接访问 `127.0.0.1:8765`（发布包没有浏览器入口）；要更硬以后可在 Python 侧加，另行评估。

## 4. 数据流

```
启动 → 壳建窗口/sidecar → 页面加载 → app.js 先调 license_status（壳 spawn_blocking 里 SDK.status() 联网 10s 超时）
  ├─ Licensed / Trial{ends_at} → 继续现有首屏加载 → 进主界面（Trial 显示试用提示 + 30s 刷新）
  └─ Unlicensed(原因) → 不加载业务数据 → 显示全屏激活页（预填 last_code，显示原因）
激活：页面 → license_activate(code) → 壳 SDK.activate()（联网）→ 成功显示席位数 1s → 进主界面；失败按原因提示
运行中试用到期：页面本地按 ends_at 计时 → 试用提示变「试用已结束」，不打断；下次启动 SDK 返回 TrialEnded
授权文件：系统数据目录 <厂商名>/wamx/license.json（SDK 管理）；不写项目数据根
调试版（仅 debug）：WAMX_LICENSE_SERVER / APP / PUBLIC_KEY / DATA_DIR 环境变量可换测试服务/数据目录；发布版忽略
```

## 5. 改哪些文件

### Rust 壳（`desktop/tauri/src-tauri/`）

| 文件 | 动作 | 内容 |
|---|---|---|
| `Cargo.toml` | 改 | 加 `license = { path = "../../../vendor/margin-license/sdk/license" }`；补 `serde`（derive）如需 |
| `Cargo.lock` | 改（自动） | cargo 解析后锁定依赖 |
| `src/licensing.rs` | **新增** | 照模板：常量 `APP="wamx"`、公钥、`VENDOR=<待定>`、`TRIAL_DAYS=1`、env 前缀 `WAMX_LICENSE_`；`Check/Reason/ActivateFailure/Licensing` 接口 + SDK 实现 + `Broken`；日志走 `log_shell`（不新增 log 依赖）；`trial_left` 纯函数；**单元测试** |
| `src/main.rs` | 改 | `mod licensing;`；`ShellState` 增加 `licensing: Arc<dyn Licensing>` 与 data_root；启动时初始化；新增命令 `license_status` / `license_activate` / `license_meta`（联网的用 `spawn_blocking`）；`invoke_handler` 注册；日志 `[license] …`（码打码） |
| `build.rs` | 改 | `AppManifest.commands` 加三个命令（远程页面调 app 命令必须声明） |
| `capabilities/default.json` | 改 | 加 `allow-license-status` / `allow-license-activate` / `allow-license-meta` |

### Web 前端

| 文件 | 动作 | 内容 |
|---|---|---|
| `web/static/license.js` | **新增** | 壳桥（Tauri invoke / `window.__WAMX_LICENSE_FAKE__` 假实现 / 浏览器 dev 直通）+ 纯函数（码格式化/校验、`trialLeft` 文案与比例、错误文案映射、状态映射）+ 计时器 |
| `web/index.html` | 改 | 启动门禁层（全屏激活页）、试用提示、激活浮层（**同一块激活页模板**）；引入 `license.js`（在 `app.js` 前） |
| `web/static/app.js` | 改 | `mounted()` 改为「先授权后加载」；license 状态/试用计时器/浮层开关与焦点管理/激活成功进主界面；门禁未过时拦住业务快捷键与数据加载 |
| `web/static/style.css` | 改 | 激活页/试用提示/浮层样式（只用 tokens；尽量零新增 token） |
| `DESIGN.md` | 改 | 登记新组件（license-gate / trial-pill）+ 版本升 v4.84（tokens 预计不动，仍 v9.5） |
| `design/design-tokens.css` | 改（如需要） | 只有确实缺值才加；加完 `bash tools/sync_tokens.sh` + `cmp` |

### 测试 / 文档 / 出包

| 文件 | 动作 |
|---|---|
| `work/audit/verify_license_ui.py` | **新增**：Playwright + fake bridge，覆盖 testing.md §1 全部 14 项（不联网） |
| `work/audit/verify_license_shell.py`（可选） | Rust 单测 runner + 发布版环境变量忽略的源码守卫 |
| `docs/授权-Margin-接入.md` | **新增**：架构/数据路径/环境变量/测试/真机验收记录/管理员交接 |
| `work/audit/v0.9.2-license-report.md` | **新增**：实现+验收报告（版本 0.9.2 出包前） |
| `README.md`、交接文档 | 版本口径/入口同步（DESIGN v4.84） |
| `dist-kit/…` | 出包时重打：补 `vendor/margin-license/sdk/license` 源文件；**build.ps1 / NSIS / 名称 / 图标都不动** |
| **不改** | `backend/**`（Python）、软件名/图标、安装器配置、其他功能 |

## 6. 界面方案（先出样张，你确认后再落代码）

沿用现有设计语言（玻璃内容纸 + 黑面 + 单色 + 品牌绿点 + 大圆角 + 5 档字号），不发明新样式：

- **启动门禁（激活页）**：卡片内、标题带下方整屏；居中一张玻璃卡：WAMX 标志 + 产品名 + 一句简介；输入框（`XXXXX-XXXXX-XXXXX-XXXXX`，自动大写/去空格/连字符、I/L→1、O→0、光标不跳）；「激活」主按钮（满 20 位才可点、激活中禁用）；固定高度错误行；两条说明（一码多机席位数 / 激活后断网可用一年）；底部「本机：<电脑名>」+「没有激活码？前往 Margin 购买 ↗」（`https://margin.rightkey.studio/shop/wamx`）；小窗口可滚动不截断。
- **试用提示**：建议放**筛选栏头部（页面标题下方）**的小胶囊「试用版 · 剩 N 小时」+「激活」；最后 24h 用反白/加粗（单色设计没有彩色警示）；30s 刷新；窄窗/侧栏收起时隐藏。
- **激活浮层**：同一张激活页以 modal 盖在主界面（`.modal` 结构）；右上关闭、Esc/点外关闭、激活中不可关、打开自动聚焦、键盘不漏到主界面；顶部简介换成试用状态「试用中，剩 N 天（<日期 时间> 到期）」。
- 先出 **2–3 张真实页面样张**（门禁 / 试用提示 / 浮层，1366 浅色 + 深色/窄窗抽查）给你拍板，再改生产代码（skill 要求）。

## 7. 实施步骤（每步跑测试；「提交」待定 §9-2）

| 步 | 内容 | 测试门禁 |
|---|---|---|
| 0 | 基线确认：当前 20 套标准档全绿（2026-12-13 已全绿） | 复用日志 |
| 1 | SDK 引入 + `licensing.rs` + 壳命令 + build.rs/capability + 日志 | `cargo test`（SDK 16/16 + 新增单测）；`verify_desktop_shell.py` 30/30 |
| 2 | `license.js` 壳桥 + 纯函数（码格式化/剩余时间/文案映射） | 新 `verify_license_ui.py` 纯函数部分（fake bridge，不联网） |
| 3 | 启动门禁 + 全屏激活页（fake 状态覆盖 1–9 项） | `verify_license_ui.py` 门禁/激活页用例；标准档全量回归（确认浏览器 dev 不受影响） |
| 4 | 试用提示 + 浮层 + 运行中到期 + 试用内激活（10–14 项） | `verify_license_ui.py` 全绿；全量回归 |
| 5 | 设计样张确认 → 样式细化 + DESIGN 登记 + 截图 | 截图（1366/1024×浅深）+ 对比度自检 |
| 6 | 报告 + 真机验收清单 + 管理员配合清单 + kit 补 SDK 源文件（版本升 0.9.2 时） | 出包前全量回归 + 壳冒烟 |

## 8. 单元测试计划（testing.md §1 的 14 项）

假实现：`window.__WAMX_LICENSE_FAKE__`（`status()` 返回固定 Check、`activate(code)` 返回固定结果），Playwright `add_init_script` 注入，**不联网**。`verify_license_ui.py` 覆盖：

1. 已授权启动：直接进主界面，激活页一帧不出现（断言门禁层首帧即隐藏 / 主界面可见）；
2. 没码 + 读不到机器 ID：立刻显示激活页；
3. 激活成功：显示席位数 → 进主界面；
4. 席位已满：提示带「管理设备」，地址 = 假实现 `manage_url`；
5. 每种启动原因（InvalidCode / Revoked / Removed / NeedsOnline / TrialEnded / Unavailable）显示对应文案 + 预填 last_code；
6. 配置损坏（Unavailable）不能提交激活；
7. 格式化：小写/空格/I·L·O/粘贴整段 → 正确；不足 20 位按钮不可点；
8. 激活进行中不能重复提交；
9. 1024 窄窗文字不截断（可滚动）；
10. 试用启动：直接进主界面，提示带到期时间；
11. 剩余时间换算：剩 N 天（向上取整）/ 小时 / 不到 1 小时 / 已结束；比例 ∈ [0,1]；
12. 试用浮层：能开、显示试用状态、Esc/关闭按钮可关；开着时按键不进主界面；
13. 浮层内激活成功：浮层收起、试用提示消失；
14. 运行中到期：试用提示变「试用已结束」，不弹关不掉的激活页。

另：Rust 单测（`trial_left` 边界、SDK 结果→Check 映射、Broken 不崩溃、debug-only 环境变量）；SDK 自带 `cargo test` 16/16。

## 9. 真机验收清单（testing.md §2，按顺序；交付你逐项打勾）

1. 首次打开（没跑过本软件）：后台设了 1 天试用 → 显示试用中 + 剩余时间，能正常用；
2. 删本地 `license.json` 或卸载重装：试用剩余时间不变；
3. 断网打开：试用期内仍能用；
4. 试用期内输入测试码：激活成功、显示席位数、试用提示消失；重启直接进主界面；
5. 断网重启：已激活的照常进主界面；
6. 管理员移除本机设备 → 重启：试用未到期回试用；到期停激活页提示「本机被移出」；两种情况重输码都能激活；
7. 管理员把试用天数改小/等到期 → 另一台没激活过的电脑打开：停激活页「试用已结束」；
8. 管理员作废测试码 → 重启：试用未到期回试用；到期提示「激活码已失效」；
9. 席位为 1 的测试码在第二台电脑激活：提示「席位已满」，「管理设备」可打开（地址来自服务端）。

**需要 Margin 管理员配合（单独列）**：

- 提供 1–2 个测试激活码（建议：一个普通席位码 + 一个席位数=1 的码）；
- 确认软件代号 `wamx`、公钥前后各 8 位核对；确认厂商名；
- 后台设置试用天数 = 1 天；验收期间临时调小以测到期；
- 把测试设备从设备列表移除（第 6 项）；
- 作废测试码（第 8 项 / 验收结束）；
- 验收后：作废测试码、移除测试设备、试用天数改回正式值。

## 10. 风险与限制

- 浏览器 8765 绕过（见 §3，发布包无浏览器入口；如需硬门禁再评估 Python 侧）。
- 首次启动若网络差：SDK 单次 10s 超时，最长等 10s 才进激活页/主界面（开屏期间，可接受；`checks_online=false` 时立即显示）。
- 厂商名一旦发布不能改（改了用户要重新激活）——必须现在定。
- 授权文件在系统目录，卸载重装不重置试用（符合规范，界面不暗示可重置）。
- 试用提示位置/样式需产品确认（见 §9 待确认）。
- 0.9.2 出包：kit 需补 SDK 源文件（体积 +约 60KB），打包配置/名称/图标不变。

## 11. 需要你拍板（6 项）——已拍板：接法确认 / vendor=WAMX（首个对外版本前可改）/ git 已初始化并按步提交 / 先出样张 / 试用提示放筛选栏头部 / 浏览器开发版不门禁

1. **接法**：Rust 壳用 SDK + Web UI（本文方案）确认？
2. **厂商名**：授权文件路径 `<厂商名>/wamx/license.json`，定了不能改，请给一个（公司名/品牌英文名均可）。
3. **git**：工作区现在没有 git 仓库，无法「一步一个提交」。A) 我初始化 git（补 `.gitignore` 排除 `target/`、`dist-*`、`models/` 等，先基线提交，再按步提交）——推荐；B) 不初始化，按步骤 + 每步测试记录替代。
4. **设计**：先出 2–3 张真实页面样张给你确认再落代码（推荐，skill 要求）；还是直接按设计系统实现后看截图？
5. **试用提示位置**：筛选栏头部页面标题下方（推荐）/ 卡片内标题带右侧 / 内容页头右侧。
6. **浏览器开发版 8765 不门禁**（推荐，保住现有 20 套验收与开发效率）确认；调试版联调只用 `WAMX_LICENSE_*` 环境变量（仅 debug 生效）确认。

你逐项回一下（可以直接说「1 确认、2 厂商名=xxx、3 A、4 样张、5 筛选栏、6 确认」），我就按 §7 开工。

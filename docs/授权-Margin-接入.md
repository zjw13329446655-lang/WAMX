# WAMX · Margin 激活码 / 试用期接入（实施与运维说明）

> 状态：**已接入**（应用版本 0.9.2，2026-12-13）。资料原版在 `vendor/margin-license/`（SDK 源码未改），
> 方案与改文件清单见 `docs/授权-Margin-接入-方案.md`；测试激活码尚未拿到，真机验收待产品执行。

## 1. 接法（一句话）

**授权逻辑在 Rust 壳（Tauri）用 Margin 官方 SDK 校验；激活页 / 试用提示 / 浮层在 Web 前端按 DESIGN v4.84 实现；Python 后端零改动。**
浏览器开发版 8765 不门禁（dev 桥直通），只有桌面壳（Windows / Mac Tauri）会真校验。

```
启动 → 壳建窗口/sidecar → 页面加载 → app.js 先调 license_status（壳 spawn_blocking 里 SDK.status()，单次联网 10s 超时）
  ├─ Licensed / Trial{ends_at} → 加载首屏数据进主界面（Trial 显示试用胶囊 + 30s 刷新）
  └─ Unlicensed(原因) → 不加载业务数据 → 整屏激活页（预填上次的码，显示原因）
激活：页面 → license_activate(code) → 壳 SDK.activate()（联网）→ 成功显示席位数 ~1s → 进主界面
运行中试用到期：页面本地按 ends_at 计时 → 胶囊变「试用已结束」（不打断，下次启动 SDK 返回 TrialEnded 才停在激活页）
```

## 2. 配置常量（`desktop/tauri/src-tauri/src/licensing.rs`）

| 常量 | 值 | 说明 |
|---|---|---|
| `APP` | `wamx` | Margin 后台登记的软件代号 |
| `PUBLIC_KEY` | `ZM5qf2aUjEyjath1TvExSCgFP407m37CzIg6oII4ZBA=` | Ed25519 公钥（标准 base64；**私钥只在 Margin 服务端**） |
| `SERVER` | `https://margin.rightkey.studio` | 授权服务 |
| `VENDOR` | `WAMX` | 授权文件目录：macOS `~/Library/Application Support/WAMX/wamx/license.json`、Windows `%APPDATA%\WAMX\wamx\license.json`。**定了不能改**（改了用户要重新激活）；首个对外版本前如要换成公司主体名，先与开发确认 |
| `TRIAL_DAYS` | `1` | 后台设的试用天数；只影响界面剩余比例，**真正何时到期只听服务端**（后台改天数对已开始试用的机器也生效） |

调试版（debug 构建）可用环境变量联调：`WAMX_LICENSE_SERVER` / `WAMX_LICENSE_APP` / `WAMX_LICENSE_PUBLIC_KEY` /
`WAMX_LICENSE_DATA_DIR`（换目录相当于另一台设备，但机器 ID 不变，试用仍按这台电脑算）。**发布版（release）忽略全部 `WAMX_LICENSE_*`。**

## 3. 壳 ↔ 页面契约（Tauri 命令，已在 `build.rs` + `capabilities/default.json` 声明/放行）

| 命令 | 返回 | 说明 |
|---|---|---|
| `license_status()` | `{status:"licensed"\|"trial"\|"unlicensed", ends_at?, reason?, detail?}` | 启动校验，联网（后台线程） |
| `license_activate(code)` | `{ok:bool, seats?, failure?, manage_url?}` | 激活，联网；failure ∈ invalid_code / revoked / seats_full / rate_limited / unreachable |
| `license_meta()` | `{device_name, trial_days, last_code, checks_online}` | 不联网；预填码 / 画剩余比例 |
| `open_license_url(url)` | `()` | 只放行 `https://margin.rightkey.studio/*`（购买页 / 服务端返回的 manage_url） |

页面侧：`web/static/license.js` 暴露 `window.WAMX_License`（纯函数 + `bridge()` 三种实现：Tauri IPC / `__WAMX_LICENSE_FAKE__` 测试假实现 / 浏览器 dev 直通）。

## 4. 改动的文件

| 文件 | 说明 |
|---|---|
| `desktop/tauri/src-tauri/src/licensing.rs` | **新增**：照 `templates/licensing.rs` 的接入层（常量/接口/SDK 实现/Broken 降级/日志/单测） |
| `desktop/tauri/src-tauri/src/main.rs` | 授权实现挂 `ShellState`；4 个命令（联网调用 `spawn_blocking`）；日志 `[license]` |
| `desktop/tauri/src-tauri/{Cargo.toml,Cargo.lock}` | 加 `license = { path = "../../../vendor/margin-license/sdk/license" }` |
| `desktop/tauri/src-tauri/{build.rs,capabilities/default.json}` | 命令声明与远程页面 ACL 放行 |
| `web/static/license.js` | **新增**：壳桥 + 码格式化（Crockford、光标保持）+ 剩余时间 + 文案映射 |
| `web/index.html` | 启动门禁层 / 共用激活页模板 / 试用胶囊 / 试用浮层；`app-shell` 改为授权通过后才渲染 |
| `web/static/app.js` | 先授权后加载（`initLicense` / `beginApp`）；试用计时器；浮层开关与 inert；授权成功过渡；门禁/浮层拦截业务快捷键 |
| `web/static/style.css` | `.license-gate/.license-card/.license-code/.license-err/.trial-pill/.license-modal` 等（全部复用 tokens） |
| `DESIGN.md` | v4.84：登记 license-gate / license-card / license-panel / trial-pill（tokens 仍 v9.5，零新增） |
| `work/audit/verify_license_ui.py` | **新增**：fake bridge 验收（testing.md §1 全部 14 项 + 纯函数 + 桥） |
| `work/audit/make_license_shots.py` | 截图脚本（`work/ui-shots/v4.84/`） |
| **不改** | `backend/**`（Python）、软件名 / 图标 / 安装器配置、其他功能 |

## 5. 测试与验收

### 5.1 自动化（本机可跑，不联网）

```bash
# 授权 SDK 自带单测（假服务端）
(cd vendor/margin-license/sdk/license && CARGO_TARGET_DIR=/tmp/margin-license-target cargo test)   # 16/16

# 壳接入层单测（trial/映射/Broken/码打码）
(cd desktop/tauri/src-tauri && cargo test)                                                          # 5/5

# 页面授权 UI（fake bridge；纯函数 + 门禁 + 激活页 + 试用 + 浮层 + 到期）
.venv/bin/python work/audit/verify_license_ui.py                                                     # 134/134

# 壳层真实 IPC 链路（debug 壳 + 本地假授权服务，不联网、不消耗真实试用）
.venv/bin/python work/audit/verify_license_shell.py                                                  # 7/7
```

### 5.2 真机验收（按 `vendor/margin-license/references/testing.md` 第 2 节，顺序执行）

用管理员给的 `wamx` 测试码，在一台**没跑过本软件**的电脑上：

1. 第一次打开：显示试用中 + 剩余时间，能正常用；
2. 删本地授权文件 / 卸载重装：试用剩余时间不变（试用按电脑算）；
3. 断网打开：试用期内仍能用；
4. 试用期内输测试码：激活成功、显示席位数、试用提示消失；重启直接进主界面；
5. 断网重启：已激活照常进主界面（离线宽限 365 天）；
6. 管理员把本机从设备列表移除 → 重启：试用没到期回试用；到期停激活页提示「本机被移出」；两种情况重输码都能激活；
7. 管理员把试用天数调小/等到期 → 另一台没激活过的电脑打开：停激活页「试用已结束」；
8. 管理员作废测试码 → 重启：试用没到期回试用；到期提示「激活码已失效」；
9. 用席位为 1 的测试码在第二台电脑激活：提示「席位已满」，「管理设备」能打开（地址来自服务端）。

**需要 Margin 管理员配合（单独列）**：
- 提供 1–2 个测试激活码（建议：普通码 + 席位数=1 的码）；
- 确认软件代号 `wamx`、公钥前后各 8 位（`ZM5qf2aU` … `4ZBA=`）；
- 确认厂商名（当前用 `WAMX`，若换公司主体名须在首个对外版本前定稿）；
- 后台把试用天数设为 1 天；验收期间临时调小以测到期；
- 第 6 项：把这台测试设备从码的设备列表移除；
- 第 8 项 / 验收结束：作废测试码；
- 验收结束后：作废测试码、移除测试设备、试用天数改回正式值。

### 5.3 真机之外的验证方式

- **不联网测门禁**：开发版（debug 壳）用 `__WAMX_LICENSE_FAKE__` 不方便；页面测试已经用 Playwright fake bridge 覆盖全部状态；
- **壳真实链路**：在 debug 壳下 `WAMX_LICENSE_SERVER=http://127.0.0.1:<port>` 指向假服务（SDK 自带测试显示协议），配合 `WAMX_LICENSE_DATA_DIR` 换数据目录可反复测；
- **发布版忽略环境变量**：`cfg!(debug_assertions)` 包裹（源码守卫）；本机 `cargo build --release` 后设置 `WAMX_LICENSE_SERVER` 不生效。

## 6. 日志与排障

- 壳日志 `logs/desktop-shell.log`：`[shell] [license] 授权模块就绪`、`启动校验：licensed/trial/unlicensed(...)`、`激活成功/失败（原因，码前 5 位）`；
- 激活码在日志里只留前 5 位（`mask_code`）；
- 页面没有额外 console 日志（失败提示在 UI 的错误行）；
- 常见现象：
  - 激活页提示「无法校验授权」→ SDK 配置错误（公钥/代号），看日志 `授权模块初始化失败`；
  - 断网首次打开 → 最长等 10s（SDK 超时）后停在激活页（`no_code`/`trial_ended`），属正常；
  - 激活返回「席位已满」→ 用服务端 `manage_url` 打开设备管理页移除旧设备后可重试。

## 7. 已知限制 / 刻意取舍

- **浏览器开发版 8765 不门禁**（dev 桥直通）：保住现有 20 套 Playwright 验收与日常开发；
- 桌面壳未做「直接访问 127.0.0.1:8765 绕过」的硬防护（发布包没有浏览器地址栏）；需要更硬可在 Python 侧加校验，另行评估；
- 一期没有自动替换，强制更新与授权到期都只做「提示」，不打断正在编辑的工作；
- 试用按电脑算、不能重置：界面不暗示可以重装重置；
- 授权文件在系统数据目录，卸载重装不重置试用；
- `VENDOR`（WAMX）在首个对外版本前可改（目前无正式用户），改后需清掉测试机的 `license.json` 重新激活。

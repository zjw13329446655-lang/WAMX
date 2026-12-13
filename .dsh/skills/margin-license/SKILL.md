---
name: margin-license
description: 给 WAMX 接入 Margin 激活码与试用期时使用（用户说「接 Margin 激活码」「接激活码」「接试用期」「做激活页」「授权校验」「license」时触发）：资料固定在 vendor/margin-license/（Rust SDK + 协议 + 流程/UI/测试规范），软件代号 wamx、公钥已内置、试用 1 天；本项目接法 = Rust 壳（Tauri）用 SDK 校验 + Web 前端按现有设计做激活页与试用提示。
---

# Margin 激活码 / 试用期接入（WAMX）

## 资料固定位置

- `vendor/margin-license/`（**原始资料，未改装；SDK 源码不要改**）
  - `SKILL.md`：原始接入步骤/规则（先读）
  - `references/flow-and-ui.md`：启动门禁、激活页、试用提示、到期行为与文案
  - `references/protocol.md`：客户端协议（Rust 用 SDK 时不需要自己实现）
  - `references/testing.md`：§1 单元测试清单、§2 真机验收、§3 交管理员的清单
  - `sdk/license/`：Rust SDK 0.2.0（edition 2024，rust ≥1.95，阻塞网络，`cargo test` 自带假服务端测试）
  - `templates/licensing.rs`：授权接入层模板（照它改常量放进项目）
- 来源 zip：`margin-license-20261211.zip`，sha256 `98202f5bb47f9e59161bb5ce5462dfd0c804ebc1beb823c6a3e857df756580fa`。

## 本项目事实（2026-12-13）

- 软件代号 `wamx`；公钥 `ZM5qf2aUjEyjath1TvExSCgFP407m37CzIg6oII4ZBA=`（标准 base64，内置客户端）；**试用 1 天**（真正到期时间只听服务端，本地常量只用于画剩余比例）；厂商名/测试码待定。
- 项目形态：**Tauri v2 Rust 壳**（`desktop/tauri/src-tauri/`，`main.rs` 建窗口）+ **Python FastAPI sidecar**（`backend/qcmix/serve.py`）+ **Web 前端**（`web/index.html` + `web/static/app.js` Vue3 无构建 + `web/static/style.css` + tokens v9.5）。
- 接法（方案，待产品确认）：**授权逻辑放 Rust 壳用 SDK**（新增 `src/licensing.rs` + Tauri 命令 `license_status`/`license_activate`/`license_meta`，`build.rs` 声明命令 + `capabilities/default.json` 放行），**激活页/试用提示在 Web UI 按 DESIGN 现有组件实现**（新增 `web/static/license.js` 桥 + 纯函数；`app.js` 启动门禁；`index.html`/`style.css` 加界面）。**Python 后端不改**。
- 日志：壳 `logs/desktop-shell.log`（`log_shell`）；后端 `logs/wamx-*.log`；无 i18n（只中文）。
- 浏览器开发版（8765）**默认不门禁**（dev bridge 直接视为已授权），只有桌面壳走真授权——避免破坏现有 20 套 Playwright 验收。
- 方案文档：`docs/授权-Margin-接入-方案.md`；当前进度见该文档。

## 必须遵守

- 不改 SDK 源码；不改软件名/图标/打包配置与其他功能（kit 只需补 SDK 源文件）。
- `status()`/`activate()` 阻塞联网，必须放后台线程（壳 `spawn_blocking`）；界面不直接依赖 SDK。
- 只认验签通过的应答；网络错误/非 200/验签失败/app 或 device_id 不符都按「连不上」走宽限（激活版 365 天；试用没有宽限，按上次签名应答 + 本机时钟判断，时钟回拨算到期）。
- 发布版必须忽略 `WAMX_LICENSE_*` 环境变量（仅 debug 生效）。
- 授权文件在系统数据目录 `<厂商>/wamx/license.json`（SDK 默认），不要写进项目数据根。
- 动 UI 前先读 `design-system` skill / `DESIGN.md`；激活页与试用提示**先出样张给人确认**再落生产代码。
- 验收：SDK `cargo test` + 新增 Rust 单测 + `work/audit/verify_license_ui.py`（fake bridge 覆盖 testing.md §1）+ 标准档全量回归；真机验收清单与管理員配合项交给产品。

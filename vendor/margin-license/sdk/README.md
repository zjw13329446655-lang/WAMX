# 激活码 SDK 0.2.0

桌面软件接入激活码和试用期用的 Rust crate，在 `license/` 目录。它不依赖任何界面库；网络请求是阻塞的，不需要异步运行时。Rust 2024 edition，最低 Rust 1.95。

不用 Rust 的客户端看 [PROTOCOL.md](PROTOCOL.md)，按协议自己实现。

## 0.2.0 相对 0.1.0 的变化

- 新增试用期。后台给软件设了试用天数后，没有有效激活码的电脑在试用期内返回 `Status::Trial`，到期后返回 `Unlicensed::TrialEnded`。
- `Config` 新增 `machine_id` 字段，填 `None` 即可。
- 没输过码的电脑，`status()` 也会联网一次，用来查询试用期。
- 新增依赖 `sha2`。

## 接入

在 `Cargo.toml` 里引用这个目录：

```toml
[dependencies]
license = { path = "path/to/license" }
```

```rust
use license::{Config, License, Status, Unlicensed};

let license = License::new(Config {
    app: "<软件代号>".into(),
    public_key: "<管理后台给的公钥，base64>".into(),
    server_url: "https://margin.rightkey.studio".into(),
    vendor: "<厂商名>".into(),
    data_dir: None,     // 默认 macOS ~/Library/Application Support/<vendor>/<app>/，Windows %APPDATA%\<vendor>\<app>\
    device_name: None,  // 默认取电脑名称
    machine_id: None,   // 默认读系统机器 ID，只发送哈希；Some(String::new()) 关掉试用
})?;

// 启动时在后台线程调用一次
match license.status() {
    Status::Licensed { .. } => { /* 已授权 */ }
    Status::Trial { ends_at, offline } => {
        // 试用中：ends_at 是 Unix 秒。开放哪些功能由软件自己定；
        // 显示剩余天数和「输入激活码」入口。offline 为 true 表示这次没连上服务器。
    }
    Status::Unlicensed(reason) => {
        // 停在激活页，按 reason 提示：
        // NoCode 未激活、InvalidCode 码无效、Revoked 码已失效、
        // Removed 本机被移出设备列表、NeedsOnline 需要联网、TrialEnded 试用已结束
    }
}

// 用户输码后（后台线程）
match license.activate(&code) {
    Ok(status) => { /* status 是 Licensed */ }
    Err(e) => { /* InvalidCode / Revoked / SeatsFull { manage_url } / Unreachable(原因) */ }
}

// 可选：本机退出授权（不通知服务端，席位仍占着，要到设备管理页移除）
license.deactivate()?;
```

## 判断规则

1. 有码时联网校验。服务端确认有效就是已授权。
2. 码失效、被移除、无效，或者根本没输过码：试用期没到就返回 `Trial`，到期了返回未授权和原因。没输过码且试用已结束时，原因是 `TrialEnded`。
3. 连不上服务器时：
   - 上次确认有效、并且距今不超过 365 天，照常已授权（`offline: true`）。
   - 否则看上次拿到的试用到期时间，按本机时钟判断。本机时钟早于那次应答的签名时间（被往回调过），按试用已结束处理。试用不享受 365 天宽限。

本地文件 `license.json` 里存的服务端应答都带签名，每次读取都会重新验签，用户改文件没有用。试用按电脑算，重装软件、删掉 `license.json` 都不会重新开始。

## 测试

```bash
cd license
cargo test
```

单元测试用假服务端签名应答，不连网。

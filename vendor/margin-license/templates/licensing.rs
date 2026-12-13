// 模板：Margin 激活码的授权接入层（Rust，基于 sdk/license）。
//
// 用法：
// 1. 在 Cargo.toml 里加 `license = { path = "<放 sdk/license 的路径>" }`，以及 `log`（项目用别的日志库就换掉 log:: 调用）。
// 2. 把本文件放进应用里（如 src/licensing.rs），改下面标 TODO 的常量和环境变量前缀 `MYAPP_`。
// 3. 界面层只用 `Licensing`、`Check`、`Reason`、`ActivateFailure`；启动时 `licensing::backend()` 拿实现，
//    测试时自己写一个假实现。类型想放到界面 crate 里也可以，把它们剪过去、这里改成 use。
//
// 发布版忽略所有 MYAPP_LICENSE_* 环境变量：否则别人用自己的密钥搭个假服务就能伪造授权。

use std::sync::Arc;

use license::{ActivateError, Config, License, Status, Unlicensed};

/// Margin 后台登记的软件代号。
const APP: &str = "<软件代号>"; // TODO
/// 软件的 Ed25519 公钥，标准 base64，管理员给的。
const PUBLIC_KEY: &str = "<公钥>"; // TODO
const SERVER: &str = "https://margin.rightkey.studio";
/// 授权文件放在系统数据目录下的 `<VENDOR>/<APP>/license.json`。定了就别改，改了用户要重新激活。
const VENDOR: &str = "<厂商名>"; // TODO
/// 后台设的试用天数。只用来画剩余比例，何时到期只听服务端的。后台改了天数顺手改这里。
const TRIAL_DAYS: u32 = 3; // TODO

/// 启动校验的结果。
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Check {
    Licensed,
    /// 试用中；`ends_at` 是 Unix 秒。
    Trial { ends_at: u64 },
    Unlicensed(Reason),
}

/// 停在激活页的原因。
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Reason {
    NoCode,
    InvalidCode,
    Revoked,
    Removed,
    NeedsOnline,
    TrialEnded,
    /// 配置有误（多半是公钥填错），授权无法校验。
    Unavailable(String),
}

/// 激活失败的原因。
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ActivateFailure {
    InvalidCode,
    Revoked,
    /// 席位已满；`manage_url` 是服务端给的设备管理页。
    SeatsFull { manage_url: String },
    RateLimited,
    Unreachable,
}

/// 界面层依赖的授权接口。`status` 和 `activate` 会阻塞联网，只能在后台线程调用。
pub trait Licensing: Send + Sync {
    fn status(&self) -> Check;
    /// 成功返回这个码的席位数。
    fn activate(&self, code: &str) -> Result<u32, ActivateFailure>;
    /// 启动校验会不会联网：会的话窗口先留空等结果，不会就直接显示激活页。
    fn checks_online(&self) -> bool;
    /// 上次输过的码（包括被服务端拒绝的），用来预填输入框。
    fn last_code(&self) -> Option<String>;
    /// 设备列表里显示的电脑名。
    fn device_name(&self) -> String;
    fn trial_days(&self) -> u32 {
        TRIAL_DAYS
    }
}

fn setting(name: &str, value: &str) -> String {
    if cfg!(debug_assertions)
        && let Ok(v) = std::env::var(name)
        && !v.trim().is_empty()
    {
        return v;
    }
    value.to_string()
}

/// 授权实现。SDK 拒绝配置时返回 `Broken`：激活页照常打开并提示无法校验授权，不崩溃。
///
/// 调试版可用环境变量联调：`MYAPP_LICENSE_SERVER`、`MYAPP_LICENSE_APP`、`MYAPP_LICENSE_PUBLIC_KEY`、
/// `MYAPP_LICENSE_DATA_DIR`（换个目录相当于另一台设备，但机器 ID 不变，试用仍按这台电脑算）。
pub fn backend() -> Arc<dyn Licensing> {
    let data_dir = if cfg!(debug_assertions) { std::env::var_os("MYAPP_LICENSE_DATA_DIR").map(Into::into) } else { None };
    let config = Config {
        app: setting("MYAPP_LICENSE_APP", APP),
        public_key: setting("MYAPP_LICENSE_PUBLIC_KEY", PUBLIC_KEY),
        server_url: setting("MYAPP_LICENSE_SERVER", SERVER),
        vendor: VENDOR.into(),
        data_dir,
        device_name: None,
        // 读系统机器 ID（只上传哈希），试用按电脑算。
        machine_id: None,
    };
    match License::new(config) {
        Ok(license) => Arc::new(Sdk(license)),
        Err(e) => {
            log::error!("license: {e}");
            Arc::new(Broken(e.to_string()))
        }
    }
}

struct Sdk(License);

impl Licensing for Sdk {
    fn status(&self) -> Check {
        let status = self.0.status();
        log::info!("license check: {}", describe(&status));
        match status {
            Status::Licensed { .. } => Check::Licensed,
            Status::Trial { ends_at, .. } => Check::Trial { ends_at },
            Status::Unlicensed(why) => Check::Unlicensed(match why {
                Unlicensed::NoCode => Reason::NoCode,
                Unlicensed::InvalidCode => Reason::InvalidCode,
                Unlicensed::Revoked => Reason::Revoked,
                Unlicensed::Removed => Reason::Removed,
                Unlicensed::NeedsOnline => Reason::NeedsOnline,
                Unlicensed::TrialEnded => Reason::TrialEnded,
            }),
        }
    }

    fn activate(&self, code: &str) -> Result<u32, ActivateFailure> {
        match self.0.activate(code) {
            Ok(Status::Licensed { seats, .. }) => {
                log::info!("license activated ({seats} seats)");
                Ok(seats)
            }
            Ok(Status::Trial { .. } | Status::Unlicensed(_)) => Err(ActivateFailure::Unreachable),
            Err(e) => {
                log::warn!("license activation failed: {e:?}");
                Err(match e {
                    ActivateError::InvalidCode => ActivateFailure::InvalidCode,
                    ActivateError::Revoked => ActivateFailure::Revoked,
                    ActivateError::SeatsFull { manage_url } => ActivateFailure::SeatsFull { manage_url },
                    ActivateError::Unreachable(why) if why.starts_with("HTTP 429") => ActivateFailure::RateLimited,
                    ActivateError::Unreachable(_) => ActivateFailure::Unreachable,
                })
            }
        }
    }

    fn checks_online(&self) -> bool {
        self.0.last_code().is_some() || self.0.machine_id().is_some()
    }

    fn last_code(&self) -> Option<String> {
        self.0.last_code()
    }

    fn device_name(&self) -> String {
        device_name()
    }
}

/// SDK 拒绝的配置（占位或填错的公钥）。
struct Broken(String);

impl Licensing for Broken {
    fn status(&self) -> Check {
        Check::Unlicensed(Reason::Unavailable(self.0.clone()))
    }
    fn activate(&self, _code: &str) -> Result<u32, ActivateFailure> {
        Err(ActivateFailure::Unreachable)
    }
    fn checks_online(&self) -> bool {
        false
    }
    fn last_code(&self) -> Option<String> {
        None
    }
    fn device_name(&self) -> String {
        device_name()
    }
}

fn describe(status: &Status) -> String {
    match status {
        Status::Licensed { seats, verified_at, offline, .. } => {
            format!("licensed ({seats} seats, verified at {verified_at}, offline {offline})")
        }
        Status::Trial { ends_at, offline } => format!("trial (ends at {ends_at}, offline {offline})"),
        Status::Unlicensed(why) => format!("unlicensed ({why:?})"),
    }
}

/// 设备列表里显示的名字：Mac 的电脑名，否则主机名。
fn device_name() -> String {
    #[cfg(target_os = "macos")]
    if let Some(name) = std::process::Command::new("scutil")
        .args(["--get", "ComputerName"])
        .output()
        .ok()
        .filter(|o| o.status.success())
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
    {
        return name;
    }
    std::env::var("COMPUTERNAME").or_else(|_| std::env::var("HOSTNAME")).unwrap_or_else(|_| "this computer".into())
}

/// 剩余时间的文字和比例（0–1），给试用提示用。`now` 和 `ends_at` 都是 Unix 秒。
pub fn trial_left(now: u64, ends_at: u64, trial_days: u32) -> (TrialLeft, f32) {
    let left = ends_at.saturating_sub(now);
    let total = u64::from(trial_days.max(1)) * 86_400;
    let ratio = (left as f32 / total as f32).clamp(0.0, 1.0);
    let text = match left {
        0 => TrialLeft::Ended,
        l if l < 3_600 => TrialLeft::UnderAnHour,
        l if l <= 86_400 => TrialLeft::Hours(l.div_ceil(3_600)),
        l => TrialLeft::Days(l.div_ceil(86_400)),
    };
    (text, ratio)
}

/// 剩余时间怎么写：剩 N 天 / 剩 N 小时（最后 24 小时，用警示色）/ 剩不到 1 小时 / 试用已结束。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrialLeft {
    Days(u64),
    Hours(u64),
    UnderAnHour,
    Ended,
}

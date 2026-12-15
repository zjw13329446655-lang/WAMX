// Margin 激活码 / 试用期授权接入层（v0.9.2）
//
// 照 `vendor/margin-license/templates/licensing.rs` 改：项目常量 + 壳日志；SDK 源码不要改。
// 界面层只依赖本文件的 `Licensing` / `Check` / `Reason` / `ActivateFailure`；
// 启动校验与激活都会阻塞联网（SDK 单次 10s 超时），只能在后台线程调用（见 main.rs 的 spawn_blocking）。
//
// 调试版（`cargo run` / debug 构建）可用环境变量联调：
//   WAMX_LICENSE_SERVER / WAMX_LICENSE_APP / WAMX_LICENSE_PUBLIC_KEY / WAMX_LICENSE_DATA_DIR
// 发布版（release）必须忽略这些变量，否则别人用自己的密钥搭假服务即可伪造授权。

use std::sync::{Arc, OnceLock};

use license::{ActivateError, Config, License, Status, Unlicensed};

/// Margin 后台登记的软件代号。
const APP: &str = "wamx";
/// 软件的 Ed25519 公钥（Margin 管理员给的，标准 base64）。
const PUBLIC_KEY: &str = "ZM5qf2aUjEyjath1TvExSCgFP407m37CzIg6oII4ZBA=";
const SERVER: &str = "https://margin.rightkey.studio";
/// 授权文件放在系统数据目录下的 `<VENDOR>/<APP>/license.json`。**定了就别改**，改了用户要重新激活。
/// 2026-12-13 先用 WAMX；正式发布前如需换成公司主体名，务必在首个对外版本前定稿。
const VENDOR: &str = "WAMX";
/// 后台设的试用天数；只用来画剩余比例，真正何时到期只听服务端的。后台改了天数顺手改这里。
const TRIAL_DAYS: u32 = 1;

/// 壳日志目录（main.rs setup 里设一次），授权事件写 desktop-shell.log。
static LOG_ROOT: OnceLock<std::path::PathBuf> = OnceLock::new();

pub(crate) fn set_data_root(root: std::path::PathBuf) {
    let _ = LOG_ROOT.set(root);
}

pub(crate) fn log(msg: &str) {
    match LOG_ROOT.get() {
        Some(root) => crate::log_shell(root, &format!("[license] {msg}")),
        None => eprintln!("[shell] [license] {msg}"),
    }
}

/// 日志里的激活码只留前 5 位。
pub(crate) fn mask_code(code: &str) -> String {
    let trimmed = code.trim();
    let head: String = trimmed.chars().take(5).collect();
    if trimmed.chars().count() <= 5 {
        head
    } else {
        format!("{head}…")
    }
}

/// 启动校验的结果。
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Check {
    Licensed(Entitlement),
    /// 试用中；`ends_at` 是 Unix 秒。
    Trial { ends_at: u64 },
    Unlicensed(Reason),
}

/// 仅把 SDK 已校验的展示字段带给授权卡。有效性仍完全由 SDK 决定。
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entitlement {
    pub seats: u32,
    pub offline_until: u64,
}

impl Entitlement {
    fn new(seats: u32, verified_at: u64) -> Self {
        Self {
            seats,
            offline_until: verified_at.saturating_add(license::OFFLINE_GRACE.as_secs()),
        }
    }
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

impl Reason {
    /// 给页面用的稳定代码（与 margin-license references/flow-and-ui.md 对应）。
    pub fn code(&self) -> &'static str {
        match self {
            Reason::NoCode => "no_code",
            Reason::InvalidCode => "invalid_code",
            Reason::Revoked => "revoked",
            Reason::Removed => "removed",
            Reason::NeedsOnline => "needs_online",
            Reason::TrialEnded => "trial_ended",
            Reason::Unavailable(_) => "unavailable",
        }
    }

    pub fn detail(&self) -> Option<String> {
        match self {
            Reason::Unavailable(detail) => Some(detail.clone()),
            _ => None,
        }
    }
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

impl ActivateFailure {
    pub fn code(&self) -> &'static str {
        match self {
            ActivateFailure::InvalidCode => "invalid_code",
            ActivateFailure::Revoked => "revoked",
            ActivateFailure::SeatsFull { .. } => "seats_full",
            ActivateFailure::RateLimited => "rate_limited",
            ActivateFailure::Unreachable => "unreachable",
        }
    }

    pub fn manage_url(&self) -> Option<String> {
        match self {
            ActivateFailure::SeatsFull { manage_url } => Some(manage_url.clone()),
            _ => None,
        }
    }
}

/// 界面层依赖的授权接口。`status` 和 `activate` 会阻塞联网，只能在后台线程调用。
pub trait Licensing: Send + Sync {
    fn status(&self) -> Check;
    fn activate(&self, code: &str) -> Result<Entitlement, ActivateFailure>;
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
    // 发布版忽略所有 WAMX_LICENSE_* 环境变量（debug 构建才允许联调覆盖）。
    if cfg!(debug_assertions) {
        if let Ok(v) = std::env::var(name) {
            let v = v.trim();
            if !v.is_empty() {
                return v.to_string();
            }
        }
    }
    value.to_string()
}

/// 授权实现。SDK 拒绝配置时返回 `Broken`：激活页照常打开并提示无法校验授权，不崩溃。
pub fn backend() -> Arc<dyn Licensing> {
    let debug_data_dir = if cfg!(debug_assertions) {
        std::env::var_os("WAMX_LICENSE_DATA_DIR").map(Into::into)
    } else {
        None
    };
    let config = Config {
        app: setting("WAMX_LICENSE_APP", APP),
        public_key: setting("WAMX_LICENSE_PUBLIC_KEY", PUBLIC_KEY),
        server_url: setting("WAMX_LICENSE_SERVER", SERVER),
        vendor: VENDOR.into(),
        data_dir: debug_data_dir,
        device_name: None,
        // 读系统机器 ID（只上传哈希），试用按电脑算。
        machine_id: None,
    };
    match License::new(config) {
        Ok(license) => {
            log("授权模块就绪（Margin SDK 0.2.0）");
            Arc::new(Sdk(license))
        }
        Err(e) => {
            log(&format!("授权模块初始化失败：{e}"));
            Arc::new(Broken(e.to_string()))
        }
    }
}

struct Sdk(License);

fn check_from_status(status: Status) -> Check {
    match status {
        Status::Licensed { seats, verified_at, .. } => {
            Check::Licensed(Entitlement::new(seats, verified_at))
        }
        Status::Trial { ends_at, .. } => Check::Trial { ends_at },
        Status::Unlicensed(why) => Check::Unlicensed(reason_from_unlicensed(why)),
    }
}

fn reason_from_unlicensed(why: Unlicensed) -> Reason {
    match why {
        Unlicensed::NoCode => Reason::NoCode,
        Unlicensed::InvalidCode => Reason::InvalidCode,
        Unlicensed::Revoked => Reason::Revoked,
        Unlicensed::Removed => Reason::Removed,
        Unlicensed::NeedsOnline => Reason::NeedsOnline,
        Unlicensed::TrialEnded => Reason::TrialEnded,
    }
}

fn failure_from_error(err: ActivateError) -> ActivateFailure {
    match err {
        ActivateError::InvalidCode => ActivateFailure::InvalidCode,
        ActivateError::Revoked => ActivateFailure::Revoked,
        ActivateError::SeatsFull { manage_url } => ActivateFailure::SeatsFull { manage_url },
        ActivateError::Unreachable(why) if why.starts_with("HTTP 429") => ActivateFailure::RateLimited,
        ActivateError::Unreachable(_) => ActivateFailure::Unreachable,
    }
}

impl Licensing for Sdk {
    fn status(&self) -> Check {
        let check = check_from_status(self.0.status());
        log(&format!("启动校验：{}", describe(&check)));
        check
    }

    fn activate(&self, code: &str) -> Result<Entitlement, ActivateFailure> {
        match self.0.activate(code) {
            Ok(Status::Licensed { seats, verified_at, .. }) => Ok(Entitlement::new(seats, verified_at)),
            Ok(_) => Err(ActivateFailure::Unreachable),
            Err(e) => Err(failure_from_error(e)),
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
    fn activate(&self, _code: &str) -> Result<Entitlement, ActivateFailure> {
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

fn describe(check: &Check) -> String {
    match check {
        Check::Licensed(_) => "licensed".into(),
        Check::Trial { ends_at } => format!("trial（ends_at={ends_at}）"),
        Check::Unlicensed(why) => format!("unlicensed（{}）", why.code()),
    }
}

/// 设备列表里显示的名字：Mac 的电脑名，否则主机名。
fn device_name() -> String {
    #[cfg(target_os = "macos")]
    {
        if let Ok(output) = std::process::Command::new("scutil")
            .args(["--get", "ComputerName"])
            .output()
        {
            if output.status.success() {
                if let Ok(text) = String::from_utf8(output.stdout) {
                    let name = text.trim();
                    if !name.is_empty() {
                        return name.to_string();
                    }
                }
            }
        }
    }
    std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_else(|_| "this computer".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_sdk_status_to_check() {
        assert_eq!(
            check_from_status(Status::Licensed {
                code: "ABCDE".into(),
                seats: 3,
                verified_at: 1,
                offline: false,
            }),
            Check::Licensed(Entitlement { seats: 3, offline_until: 1 + license::OFFLINE_GRACE.as_secs() })
        );
        assert_eq!(
            check_from_status(Status::Trial { ends_at: 42, offline: true }),
            Check::Trial { ends_at: 42 }
        );
        assert_eq!(
            check_from_status(Status::Unlicensed(Unlicensed::Removed)),
            Check::Unlicensed(Reason::Removed)
        );
        assert_eq!(Reason::Removed.code(), "removed");
        assert_eq!(Reason::TrialEnded.code(), "trial_ended");
        assert_eq!(Reason::Unavailable("bad key".into()).detail().as_deref(), Some("bad key"));
    }

    #[test]
    fn maps_activate_errors() {
        assert_eq!(
            failure_from_error(ActivateError::InvalidCode),
            ActivateFailure::InvalidCode
        );
        assert_eq!(
            failure_from_error(ActivateError::Unreachable("HTTP 429: slow down".into())),
            ActivateFailure::RateLimited
        );
        assert_eq!(
            failure_from_error(ActivateError::Unreachable("dns".into())),
            ActivateFailure::Unreachable
        );
        let full = failure_from_error(ActivateError::SeatsFull {
            manage_url: "https://margin.rightkey.studio/manage/x".into(),
        });
        assert_eq!(full.code(), "seats_full");
        assert_eq!(
            full.manage_url().as_deref(),
            Some("https://margin.rightkey.studio/manage/x")
        );
    }

    #[test]
    fn broken_configuration_never_crashes() {
        let broken = Broken("公钥无效".into());
        match broken.status() {
            Check::Unlicensed(Reason::Unavailable(detail)) => assert_eq!(detail, "公钥无效"),
            other => panic!("unexpected: {other:?}"),
        }
        assert!(!broken.checks_online());
        assert_eq!(broken.last_code(), None);
        assert_eq!(broken.activate("x"), Err(ActivateFailure::Unreachable));
    }

    #[test]
    fn masks_code_in_logs() {
        assert_eq!(mask_code("ABCDE-FGHJK-MNPQR-STVWX"), "ABCDE…");
        assert_eq!(mask_code("abc"), "abc");
        assert_eq!(mask_code("  "), "");
    }

    #[test]
    fn trial_days_is_one() {
        // 产品 2026-12-13 定：试用 1 天（真正何时到期听服务端）。
        let broken = Broken("x".into());
        assert_eq!(broken.trial_days(), 1);
    }
}

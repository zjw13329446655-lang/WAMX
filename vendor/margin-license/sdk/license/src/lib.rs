//! Activation-code client for desktop apps (docs/frontend-api/license.md).
//!
//! The app gives its code name, the Ed25519 public key it ships with and
//! the server address. Three calls:
//!
//! - [`License::status`] at startup: verifies once with the server, caches
//!   the signed answer, and falls back to the cache when offline. When the
//!   app offers a trial (set in the admin console), a machine without a
//!   valid code gets [`Status::Trial`] until the trial ends; what a trial may
//!   use is up to the app.
//! - [`License::activate`] when the user enters a code.
//! - [`License::deactivate`] forgets the code on this machine (the server is
//!   not told; the seat stays taken until the buyer removes the device).
//!
//! Network calls block; call them off the UI thread. No async runtime and no
//! UI library are needed.

mod machine;
mod store;
mod transport;

use std::path::PathBuf;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as B64;
use ed25519_dalek::{Signature, VerifyingKey};
use serde::Deserialize;

use store::Store;
pub use store::Stored;
pub use transport::{HttpTransport, Reply, Transport};

/// Longest a cached authorization is honoured without reaching the server.
pub const OFFLINE_GRACE: Duration = Duration::from_secs(365 * 24 * 60 * 60);

/// What the app supplies.
#[derive(Clone, Debug)]
pub struct Config {
    /// The software's code name, e.g. `demo`.
    pub app: String,
    /// Ed25519 public key, standard base64 (from the admin console).
    pub public_key: String,
    /// Server origin, e.g. `https://margin.example.com`.
    pub server_url: String,
    /// Vendor folder name under the OS data directory.
    pub vendor: String,
    /// Where license.json lives; defaults to
    /// `<data dir>/<vendor>/<app>/` (macOS: `~/Library/Application Support`,
    /// Windows: `%APPDATA%`).
    pub data_dir: Option<PathBuf>,
    /// Name shown in the buyer's device list; defaults to the host name.
    pub device_name: Option<String>,
    /// The machine's ID for the trial. None reads the OS machine ID
    /// (macOS `IOPlatformUUID`, Windows `MachineGuid`); `Some("")` sends
    /// none, which turns the trial off. Only a per-app hash is sent.
    pub machine_id: Option<String>,
}

/// The result of [`License::status`].
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Status {
    Licensed {
        code: String,
        seats: u32,
        /// Unix seconds of the last answer the server signed.
        verified_at: u64,
        /// True when the server could not be reached and the cache was used.
        offline: bool,
    },
    /// No valid code, but the machine is within the app's trial.
    Trial {
        /// Unix seconds when the trial ends.
        ends_at: u64,
        /// True when the server could not be reached and the cache was used.
        offline: bool,
    },
    Unlicensed(Unlicensed),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Unlicensed {
    /// No code was entered on this machine.
    NoCode,
    /// The server says the code does not exist for this app.
    InvalidCode,
    /// The code was refunded, reset or revoked.
    Revoked,
    /// This device was removed from the code's device list.
    Removed,
    /// Offline for longer than the grace period, or never verified.
    NeedsOnline,
    /// No code was entered and the machine's trial is over.
    TrialEnded,
}

/// Why [`License::activate`] failed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ActivateError {
    InvalidCode,
    Revoked,
    /// Every seat is taken; the buyer frees one at `manage_url`.
    SeatsFull {
        manage_url: String,
    },
    /// No usable answer: network down, server error, bad signature.
    Unreachable(String),
}

#[derive(Debug)]
pub enum Error {
    Config(String),
    Io(std::io::Error),
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Error::Config(m) => write!(f, "license config: {m}"),
            Error::Io(e) => write!(f, "license file: {e}"),
        }
    }
}

impl std::error::Error for Error {}

/// The signed body: payload text and its signature.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, Deserialize)]
pub struct Signed {
    pub payload: String,
    pub signature: String,
}

#[derive(Debug, Deserialize)]
struct Payload {
    app: String,
    device_id: String,
    result: String,
    #[serde(default)]
    seats: u32,
    #[serde(default)]
    manage_url: String,
    /// Set with a "no" when the app offers a trial: the machine may use the
    /// app until then.
    #[serde(default)]
    trial_ends_at: u64,
    issued_at: u64,
}

/// A server answer that passed every check.
enum Answer {
    Trusted(Payload),
    /// Treated like no answer: network, HTTP error, bad signature, wrong device.
    Unusable(String),
}

pub struct License {
    cfg: Config,
    key: VerifyingKey,
    store: Store,
    transport: Box<dyn Transport + Send + Sync>,
    now: fn() -> u64,
}

/// Puts a typed code in the canonical form the server uses: upper case,
/// I/L read as 1 and O as 0, grouped XXXXX-XXXXX-XXXXX-XXXXX. Input that is
/// not 20 code characters is returned trimmed and upper-cased, and the
/// server answers it as invalid.
pub fn normalize_code(typed: &str) -> String {
    const ALPHABET: &str = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
    let mut raw = String::new();
    for c in typed.trim().to_uppercase().chars() {
        let c = match c {
            '-' | ' ' | '\t' => continue,
            'I' | 'L' => '1',
            'O' => '0',
            c => c,
        };
        if !ALPHABET.contains(c) {
            return typed.trim().to_uppercase();
        }
        raw.push(c);
    }
    if raw.len() != 20 {
        return typed.trim().to_uppercase();
    }
    raw.as_bytes()
        .chunks(5)
        .map(|c| std::str::from_utf8(c).unwrap())
        .collect::<Vec<_>>()
        .join("-")
}

fn unix_now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

impl License {
    pub fn new(cfg: Config) -> Result<Self, Error> {
        let transport = HttpTransport::new(&cfg.server_url);
        Self::with_transport(cfg, Box::new(transport))
    }

    /// Like [`License::new`] with a custom transport (tests, proxies).
    pub fn with_transport(
        cfg: Config,
        transport: Box<dyn Transport + Send + Sync>,
    ) -> Result<Self, Error> {
        let raw = B64
            .decode(cfg.public_key.trim())
            .map_err(|_| Error::Config("public_key is not base64".into()))?;
        let bytes: [u8; 32] = raw
            .try_into()
            .map_err(|_| Error::Config("public_key must be 32 bytes".into()))?;
        let key = VerifyingKey::from_bytes(&bytes)
            .map_err(|_| Error::Config("public_key is not a valid Ed25519 key".into()))?;
        let dir = match &cfg.data_dir {
            Some(d) => d.clone(),
            None => dirs::data_dir()
                .ok_or_else(|| Error::Config("no data directory on this system".into()))?
                .join(&cfg.vendor)
                .join(&cfg.app),
        };
        let store = Store::open(dir).map_err(Error::Io)?;
        Ok(Self {
            cfg,
            key,
            store,
            transport,
            now: unix_now,
        })
    }

    /// This machine's device ID (random, created on first run).
    pub fn device_id(&self) -> String {
        self.store.load().device_id
    }

    /// The hashed machine ID sent for the trial; None when there is none.
    pub fn machine_id(&self) -> Option<String> {
        let raw = match &self.cfg.machine_id {
            Some(id) => Some(id.trim().to_string()).filter(|s| !s.is_empty()),
            None => machine::read_os_machine_id(),
        }?;
        Some(machine::hash(&self.cfg.app, &raw))
    }

    /// The code this machine last used, to prefill the activation form.
    pub fn last_code(&self) -> Option<String> {
        let s = self.store.load();
        s.code.or(s.last_code).map(|c| normalize_code(&c))
    }

    fn device_name(&self) -> String {
        if let Some(n) = &self.cfg.device_name {
            return n.clone();
        }
        std::process::Command::new("scutil")
            .args(["--get", "ComputerName"])
            .output()
            .ok()
            .filter(|o| o.status.success())
            .and_then(|o| String::from_utf8(o.stdout).ok())
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .or_else(|| std::env::var("COMPUTERNAME").ok())
            .or_else(|| std::env::var("HOSTNAME").ok())
            .unwrap_or_else(|| "Unknown computer".into())
    }

    /// Checks a signed body: signature, app and device must all match.
    fn check(&self, signed: &Signed, device_id: &str) -> Answer {
        let Ok(sig_bytes) = B64.decode(signed.signature.trim()) else {
            return Answer::Unusable("signature is not base64".into());
        };
        let Ok(sig) = Signature::from_slice(&sig_bytes) else {
            return Answer::Unusable("signature has the wrong length".into());
        };
        if self
            .key
            .verify_strict(signed.payload.as_bytes(), &sig)
            .is_err()
        {
            return Answer::Unusable("signature does not verify".into());
        }
        let Ok(p) = serde_json::from_str::<Payload>(&signed.payload) else {
            return Answer::Unusable("payload is not readable".into());
        };
        if p.app != self.cfg.app || p.device_id != device_id {
            return Answer::Unusable("answer is for another app or device".into());
        }
        Answer::Trusted(p)
    }

    fn call(&self, path: &str, body: serde_json::Value, device_id: &str) -> Answer {
        match self.transport.post(path, &body.to_string()) {
            Reply::Ok(text) => match serde_json::from_str::<Signed>(&text) {
                Ok(signed) => match self.check(&signed, device_id) {
                    Answer::Trusted(p) => {
                        if p.result == "ok" {
                            // Keep the raw signed body: it is re-checked offline.
                            self.store.update(|s| s.last_ok = Some(signed.clone())).ok();
                        } else if p.trial_ends_at > 0 {
                            self.store
                                .update(|s| s.last_trial = Some(signed.clone()))
                                .ok();
                        }
                        Answer::Trusted(p)
                    }
                    other => other,
                },
                Err(_) => Answer::Unusable("response is not a signed body".into()),
            },
            Reply::Failed(why) => Answer::Unusable(why),
        }
    }

    /// Call at startup. See the module docs for the order of checks.
    pub fn status(&self) -> Status {
        let stored = self.store.load();
        let code = stored.code.as_deref().map(normalize_code);
        let machine_id = self.machine_id();
        if code.is_none() && machine_id.is_none() {
            // Nothing to ask the server about.
            return Status::Unlicensed(Unlicensed::NoCode);
        }
        let mut body = serde_json::json!({
            "app": self.cfg.app, "code": code.clone().unwrap_or_default(),
            "device_id": stored.device_id,
        });
        if let Some(m) = &machine_id {
            body["machine_id"] = m.clone().into();
            body["device_name"] = self.device_name().into();
            body["os"] = std::env::consts::OS.into();
        }
        match self.call("/api/v1/license/verify", body, &stored.device_id) {
            Answer::Trusted(p) => match (p.result.as_str(), &code) {
                ("ok", Some(code)) => Status::Licensed {
                    code: code.clone(),
                    seats: p.seats,
                    verified_at: p.issued_at,
                    offline: false,
                },
                (other, _) => {
                    if code.is_some() {
                        self.forget();
                    }
                    let no = match other {
                        "no_code" => Unlicensed::NoCode,
                        "invalid_code" => Unlicensed::InvalidCode,
                        "revoked" => Unlicensed::Revoked,
                        "not_activated" => Unlicensed::Removed,
                        // An unknown signed answer is still a "no".
                        _ => Unlicensed::Revoked,
                    };
                    // Server time decides the trial while online.
                    match p.trial_ends_at {
                        0 => Status::Unlicensed(no),
                        end if end > p.issued_at => Status::Trial {
                            ends_at: end,
                            offline: false,
                        },
                        _ if no == Unlicensed::NoCode => Status::Unlicensed(Unlicensed::TrialEnded),
                        _ => Status::Unlicensed(no),
                    }
                }
            },
            Answer::Unusable(_) => match &code {
                Some(code) => match self.offline_status(code, &stored) {
                    Status::Unlicensed(Unlicensed::NeedsOnline) => self
                        .offline_trial(&stored)
                        .unwrap_or(Status::Unlicensed(Unlicensed::NeedsOnline)),
                    licensed => licensed,
                },
                None => self
                    .offline_trial(&stored)
                    .unwrap_or(Status::Unlicensed(Unlicensed::NoCode)),
            },
        }
    }

    /// The cached trial answer, re-checked, by the local clock. None when
    /// there is no usable cache. A clock set before the cached answer counts
    /// as the trial being over.
    fn offline_trial(&self, stored: &Stored) -> Option<Status> {
        let last = stored.last_trial.as_ref()?;
        let Answer::Trusted(p) = self.check(last, &stored.device_id) else {
            return None;
        };
        if p.trial_ends_at == 0 {
            return None;
        }
        let now = (self.now)();
        if now >= p.issued_at && now < p.trial_ends_at {
            Some(Status::Trial {
                ends_at: p.trial_ends_at,
                offline: true,
            })
        } else {
            Some(Status::Unlicensed(Unlicensed::TrialEnded))
        }
    }

    /// The cached `ok`, re-checked, while it is younger than the grace period.
    fn offline_status(&self, code: &str, stored: &Stored) -> Status {
        let Some(last) = &stored.last_ok else {
            return Status::Unlicensed(Unlicensed::NeedsOnline);
        };
        match self.check(last, &stored.device_id) {
            Answer::Trusted(p)
                if p.result == "ok"
                    && (self.now)().saturating_sub(p.issued_at) <= OFFLINE_GRACE.as_secs() =>
            {
                Status::Licensed {
                    code: code.to_string(),
                    seats: p.seats,
                    verified_at: p.issued_at,
                    offline: true,
                }
            }
            _ => Status::Unlicensed(Unlicensed::NeedsOnline),
        }
    }

    /// Call when the user enters a code. On success the code is saved.
    pub fn activate(&self, code: &str) -> Result<Status, ActivateError> {
        let code = normalize_code(code);
        let stored = self.store.load();
        let mut body = serde_json::json!({
            "app": self.cfg.app, "code": code, "device_id": stored.device_id,
            "device_name": self.device_name(), "os": std::env::consts::OS,
        });
        if let Some(m) = self.machine_id() {
            body["machine_id"] = m.into();
        }
        match self.call("/api/v1/license/activate", body, &stored.device_id) {
            Answer::Trusted(p) => match p.result.as_str() {
                "ok" => {
                    self.store
                        .update(|s| {
                            s.code = Some(code.clone());
                            s.last_code = Some(code.clone());
                        })
                        .map_err(|e| {
                            ActivateError::Unreachable(format!("could not save the code: {e}"))
                        })?;
                    Ok(Status::Licensed {
                        code,
                        seats: p.seats,
                        verified_at: p.issued_at,
                        offline: false,
                    })
                }
                "seats_full" => Err(ActivateError::SeatsFull {
                    manage_url: p.manage_url,
                }),
                "revoked" => Err(ActivateError::Revoked),
                _ => Err(ActivateError::InvalidCode),
            },
            Answer::Unusable(why) => Err(ActivateError::Unreachable(why)),
        }
    }

    /// Forgets the code and cached authorization on this machine. App data is
    /// not touched; the device ID is kept.
    pub fn deactivate(&self) -> Result<(), Error> {
        self.store
            .update(|s| {
                s.code = None;
                s.last_ok = None;
            })
            .map_err(Error::Io)
    }

    fn forget(&self) {
        self.deactivate().ok();
    }
}

#[cfg(test)]
mod tests;

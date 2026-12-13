use std::sync::{Arc, Mutex};

use ed25519_dalek::{Signer, SigningKey};

use super::*;

/// A fake server: answers with a fixed result, signed with a test key.
#[derive(Clone)]
struct Fake {
    key: Arc<SigningKey>,
    state: Arc<Mutex<FakeState>>,
}

struct FakeState {
    result: String,
    /// Some(reason) makes every call fail like a network error.
    down: Option<String>,
    issued_at: u64,
    /// Overrides the device_id in answers.
    device: Option<String>,
    tamper: bool,
    calls: Vec<String>,
    /// Sent with every non-ok answer to a request that carries a machine ID.
    trial_ends_at: u64,
    bodies: Vec<serde_json::Value>,
}

impl Fake {
    fn new() -> Self {
        Self {
            key: Arc::new(SigningKey::from_bytes(&[7u8; 32])),
            state: Arc::new(Mutex::new(FakeState {
                result: "ok".into(),
                down: None,
                issued_at: 1_000,
                device: None,
                tamper: false,
                calls: vec![],
                trial_ends_at: 0,
                bodies: vec![],
            })),
        }
    }
    fn public(&self) -> String {
        B64.encode(self.key.verifying_key().to_bytes())
    }
    fn set(&self, f: impl FnOnce(&mut FakeState)) {
        f(&mut self.state.lock().unwrap());
    }
}

impl Transport for Fake {
    fn post(&self, path: &str, json_body: &str) -> Reply {
        let mut s = self.state.lock().unwrap();
        s.calls.push(path.to_string());
        if let Some(why) = &s.down {
            return Reply::Failed(why.clone());
        }
        let req: serde_json::Value = serde_json::from_str(json_body).unwrap();
        s.bodies.push(req.clone());
        let device = s
            .device
            .clone()
            .unwrap_or_else(|| req["device_id"].as_str().unwrap().to_string());
        let mut payload = serde_json::json!({
            "app": req["app"], "device_id": device, "result": s.result, "seats": 5,
            "manage_url": "https://margin.example/me/licenses", "issued_at": s.issued_at,
        });
        if s.result != "ok" && s.trial_ends_at > 0 && req.get("machine_id").is_some() {
            payload["trial_ends_at"] = s.trial_ends_at.into();
        }
        let payload = payload.to_string();
        let mut sig = self.key.sign(payload.as_bytes()).to_bytes();
        if s.tamper {
            sig[0] ^= 1;
        }
        Reply::Ok(serde_json::json!({"payload": payload, "signature": B64.encode(sig)}).to_string())
    }
}

fn client(fake: &Fake, dir: &std::path::Path, now: fn() -> u64) -> License {
    client_on(fake, dir, now, "")
}

/// A client on a machine with this raw machine ID ("" sends none).
fn client_on(fake: &Fake, dir: &std::path::Path, now: fn() -> u64, machine: &str) -> License {
    let cfg = Config {
        app: "demo".into(),
        public_key: fake.public(),
        server_url: "http://unused".into(),
        vendor: "test".into(),
        data_dir: Some(dir.to_path_buf()),
        device_name: Some("Test Mac".into()),
        machine_id: Some(machine.into()),
    };
    let mut l = License::with_transport(cfg, Box::new(fake.clone())).unwrap();
    l.now = now;
    l
}

fn tmp() -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("license-test-{}", uuid::Uuid::new_v4()));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn soon() -> u64 {
    2_000
}

fn year_later() -> u64 {
    1_000 + OFFLINE_GRACE.as_secs() + 1
}

#[test]
fn no_code_means_unlicensed_without_calling() {
    let fake = Fake::new();
    let l = client(&fake, &tmp(), soon);
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NoCode));
    assert!(fake.state.lock().unwrap().calls.is_empty());
}

#[test]
fn activate_then_status_verifies() {
    let fake = Fake::new();
    let dir = tmp();
    let l = client(&fake, &dir, soon);
    assert!(matches!(
        l.activate(" ABCDE-FGHJK-MNPQR-STVWX "),
        Ok(Status::Licensed { seats: 5, .. })
    ));
    // A new process on the same machine keeps the device and the code.
    let l2 = client(&fake, &dir, soon);
    assert_eq!(l2.device_id(), l.device_id());
    assert_eq!(
        l2.status(),
        Status::Licensed {
            code: "ABCDE-FGHJK-MNPQR-STVWX".into(),
            seats: 5,
            verified_at: 1_000,
            offline: false
        }
    );
}

#[test]
fn activate_reports_refusals() {
    let fake = Fake::new();
    let l = client(&fake, &tmp(), soon);
    fake.set(|s| s.result = "seats_full".into());
    assert_eq!(
        l.activate("X"),
        Err(ActivateError::SeatsFull {
            manage_url: "https://margin.example/me/licenses".into()
        })
    );
    fake.set(|s| s.result = "invalid_code".into());
    assert_eq!(l.activate("X"), Err(ActivateError::InvalidCode));
    fake.set(|s| s.result = "revoked".into());
    assert_eq!(l.activate("X"), Err(ActivateError::Revoked));
    assert_eq!(
        l.status(),
        Status::Unlicensed(Unlicensed::NoCode),
        "a refused code is not saved"
    );
}

#[test]
fn signed_no_drops_the_license_but_keeps_the_code_hint() {
    for (result, want) in [
        ("not_activated", Unlicensed::Removed),
        ("revoked", Unlicensed::Revoked),
        ("invalid_code", Unlicensed::InvalidCode),
    ] {
        let fake = Fake::new();
        let l = client(&fake, &tmp(), soon);
        l.activate("CODE").unwrap();
        fake.set(|s| s.result = result.into());
        assert_eq!(l.status(), Status::Unlicensed(want));
        // Offline afterwards: the cached ok is gone too.
        fake.set(|s| s.down = Some("offline".into()));
        assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NoCode));
        assert_eq!(l.last_code().as_deref(), Some("CODE"));
    }
}

#[test]
fn offline_uses_the_cache_within_the_grace_period() {
    let fake = Fake::new();
    let dir = tmp();
    client(&fake, &dir, soon).activate("CODE").unwrap();
    fake.set(|s| s.down = Some("connection refused".into()));
    assert_eq!(
        client(&fake, &dir, soon).status(),
        Status::Licensed {
            code: "CODE".into(),
            seats: 5,
            verified_at: 1_000,
            offline: true
        }
    );
    assert_eq!(
        client(&fake, &dir, year_later).status(),
        Status::Unlicensed(Unlicensed::NeedsOnline)
    );
    // Back online, the code is still there and verifies again.
    fake.set(|s| {
        s.down = None;
        s.issued_at = year_later();
    });
    assert!(matches!(
        client(&fake, &dir, year_later).status(),
        Status::Licensed { offline: false, .. }
    ));
}

#[test]
fn unusable_answers_count_as_offline() {
    // A bad signature or an answer for another device never revokes.
    for tamper in [true, false] {
        let fake = Fake::new();
        let dir = tmp();
        let l = client(&fake, &dir, soon);
        l.activate("CODE").unwrap();
        fake.set(|s| {
            s.result = "revoked".into();
            if tamper {
                s.tamper = true
            } else {
                s.device = Some("someone-else".into())
            }
        });
        assert!(matches!(l.status(), Status::Licensed { offline: true, .. }));
    }
}

#[test]
fn a_tampered_cache_is_not_trusted() {
    let fake = Fake::new();
    let dir = tmp();
    let l = client(&fake, &dir, soon);
    l.activate("CODE").unwrap();
    let path = dir.join("license.json");
    let text = std::fs::read_to_string(&path)
        .unwrap()
        .replace("\\\"seats\\\":5", "\\\"seats\\\":500");
    std::fs::write(&path, text).unwrap();
    fake.set(|s| s.down = Some("offline".into()));
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NeedsOnline));
}

#[test]
fn deactivate_forgets_the_code() {
    let fake = Fake::new();
    let l = client(&fake, &tmp(), soon);
    l.activate("CODE").unwrap();
    l.deactivate().unwrap();
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NoCode));
}

#[test]
fn bad_public_key_is_a_config_error() {
    let cfg = Config {
        app: "demo".into(),
        public_key: "bm90IGEga2V5".into(),
        server_url: "http://x".into(),
        vendor: "t".into(),
        data_dir: Some(tmp()),
        device_name: None,
        machine_id: Some(String::new()),
    };
    assert!(matches!(License::new(cfg), Err(Error::Config(_))));
}

#[test]
fn codes_are_normalized() {
    assert_eq!(
        normalize_code(" abcde fghjk-mnpqr stvwx "),
        "ABCDE-FGHJK-MNPQR-STVWX"
    );
    assert_eq!(
        normalize_code("il0o0-11111-22222-33333"),
        "11000-11111-22222-33333"
    );
    assert_eq!(normalize_code("short"), "SHORT");
    let fake = Fake::new();
    let l = client(&fake, &tmp(), soon);
    assert!(
        matches!(l.activate("abcdefghjkmnpqrstvwx"), Ok(Status::Licensed { ref code, .. }) if code == "ABCDE-FGHJK-MNPQR-STVWX")
    );
}

#[test]
fn trial_without_a_code() {
    let fake = Fake::new();
    let dir = tmp();
    fake.set(|s| {
        s.result = "no_code".into();
        s.trial_ends_at = 1_500;
    });
    let l = client_on(&fake, &dir, soon, "raw-m1");
    assert_eq!(
        l.status(),
        Status::Trial {
            ends_at: 1_500,
            offline: false
        }
    );
    // The machine ID goes out hashed, never raw.
    let sent = fake.state.lock().unwrap().bodies[0].clone();
    assert_eq!(sent["code"], "");
    assert_eq!(sent["machine_id"], machine::hash("demo", "raw-m1"));
    assert!(!sent.to_string().contains("raw-m1"));

    // Offline before the end (local clock 1_200): still in trial.
    fake.set(|s| s.down = Some("offline".into()));
    let l = client_on(&fake, &dir, || 1_200, "raw-m1");
    assert_eq!(
        l.status(),
        Status::Trial {
            ends_at: 1_500,
            offline: true
        }
    );
    // Offline after the end, or with the clock set back before the answer.
    let l = client_on(&fake, &dir, soon, "raw-m1");
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::TrialEnded));
    let l = client_on(&fake, &dir, || 10, "raw-m1");
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::TrialEnded));
}

#[test]
fn trial_ended_and_no_trial_online() {
    let fake = Fake::new();
    fake.set(|s| {
        s.result = "no_code".into();
        s.trial_ends_at = 900; // before issued_at 1_000
    });
    let l = client_on(&fake, &tmp(), soon, "raw-m1");
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::TrialEnded));
    fake.set(|s| s.trial_ends_at = 0);
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NoCode));
}

#[test]
fn a_revoked_code_falls_back_to_the_trial() {
    let fake = Fake::new();
    let dir = tmp();
    let l = client_on(&fake, &dir, soon, "raw-m1");
    assert!(l.activate("ABCDE-FGHJK-MNPQR-STVWX").is_ok());
    assert_eq!(
        fake.state.lock().unwrap().bodies[0]["machine_id"],
        machine::hash("demo", "raw-m1")
    );
    fake.set(|s| {
        s.result = "revoked".into();
        s.trial_ends_at = 1_500;
    });
    assert_eq!(
        l.status(),
        Status::Trial {
            ends_at: 1_500,
            offline: false
        }
    );
    // Trial over: the real reason is reported, not just "trial ended".
    fake.set(|s| s.trial_ends_at = 900);
    assert!(l.activate("ABCDE-FGHJK-MNPQR-STVWX").is_err());
    fake.set(|s| s.result = "revoked".into());
    let l2 = client_on(&fake, &tmp(), soon, "raw-m1");
    fake.set(|s| s.result = "ok".into());
    assert!(l2.activate("ABCDE-FGHJK-MNPQR-STVWX").is_ok());
    fake.set(|s| s.result = "revoked".into());
    assert_eq!(l2.status(), Status::Unlicensed(Unlicensed::Revoked));
}

#[test]
fn a_tampered_trial_cache_is_not_trusted() {
    let fake = Fake::new();
    let dir = tmp();
    fake.set(|s| {
        s.result = "no_code".into();
        s.trial_ends_at = 1_500;
    });
    let l = client_on(&fake, &dir, || 1_200, "raw-m1");
    assert!(matches!(l.status(), Status::Trial { .. }));
    let path = dir.join("license.json");
    let text = std::fs::read_to_string(&path)
        .unwrap()
        .replace("1500", "9999");
    std::fs::write(&path, text).unwrap();
    fake.set(|s| s.down = Some("offline".into()));
    assert_eq!(l.status(), Status::Unlicensed(Unlicensed::NoCode));
}

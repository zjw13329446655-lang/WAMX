//! The OS machine ID, used for the trial: it survives reinstalling the app
//! (unlike the random device ID), and only a hash of it leaves the machine.

use sha2::{Digest, Sha256};

/// Reads the OS machine ID: macOS `IOPlatformUUID`, Windows `MachineGuid`,
/// Linux `/etc/machine-id`. None when it cannot be read.
pub(crate) fn read_os_machine_id() -> Option<String> {
    let id = read_raw()?;
    let id = id.trim().to_string();
    (!id.is_empty()).then_some(id)
}

/// What is sent: SHA-256 of `<app>:<raw id>` in hex, so the same machine
/// looks different to every app and the raw ID is never sent.
pub(crate) fn hash(app: &str, raw: &str) -> String {
    let digest = Sha256::digest(format!("{app}:{raw}").as_bytes());
    digest.iter().map(|b| format!("{b:02x}")).collect()
}

#[cfg(target_os = "macos")]
fn read_raw() -> Option<String> {
    let out = std::process::Command::new("/usr/sbin/ioreg")
        .args(["-rd1", "-c", "IOPlatformExpertDevice"])
        .output()
        .ok()
        .filter(|o| o.status.success())?;
    let text = String::from_utf8(out.stdout).ok()?;
    // A line like:   "IOPlatformUUID" = "564D…"
    text.lines()
        .find(|l| l.contains("\"IOPlatformUUID\""))
        .and_then(|l| l.rsplit('"').nth(1))
        .map(str::to_string)
}

#[cfg(target_os = "windows")]
fn read_raw() -> Option<String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let out = std::process::Command::new("reg")
        .args([
            "query",
            r"HKLM\SOFTWARE\Microsoft\Cryptography",
            "/v",
            "MachineGuid",
        ])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .ok()
        .filter(|o| o.status.success())?;
    let text = String::from_utf8_lossy(&out.stdout).to_string();
    // A line like:   MachineGuid    REG_SZ    1b2c…
    text.lines()
        .find(|l| l.contains("MachineGuid"))
        .and_then(|l| l.split_whitespace().last())
        .map(str::to_string)
}

#[cfg(not(any(target_os = "macos", target_os = "windows")))]
fn read_raw() -> Option<String> {
    ["/etc/machine-id", "/var/lib/dbus/machine-id"]
        .iter()
        .find_map(|p| std::fs::read_to_string(p).ok())
}

#[cfg(test)]
mod tests {
    #[test]
    fn hash_is_per_app_hex() {
        let a = super::hash("demo", "id-1");
        assert_eq!(a.len(), 64);
        assert_ne!(a, super::hash("other", "id-1"));
        assert_eq!(a, super::hash("demo", "id-1"));
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn reads_this_mac() {
        let id = super::read_os_machine_id().expect("IOPlatformUUID");
        assert_eq!(id.len(), 36, "{id}");
    }
}

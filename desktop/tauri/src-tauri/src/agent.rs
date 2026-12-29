//! Native MCP stdio relay. No WebView or single-instance lock in connector mode.
//! The UI and the agent use independent keys. Only the shell can update the license lease.
use ring::{hmac, rand::{SecureRandom, SystemRandom}};
use serde_json::{json, Value};
use std::fs;
use std::io::{self, BufRead, Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::Duration;
use tauri::{ipc::Request, WebviewWindow};

const OFFLINE: &str = "请打开 WAMX 并检查 Vora Agent 的配对、授权与连接状态";
const MAX_INPUT: usize = 512 * 1024;

fn random() -> Result<[u8; 32], String> {
    let mut bytes = [0; 32];
    SystemRandom::new().fill(&mut bytes).map_err(|_| OFFLINE)?;
    Ok(bytes)
}

fn session() -> Option<&'static str> {
    static SESSION: OnceLock<Option<String>> = OnceLock::new();
    SESSION.get_or_init(|| Some(random().ok()?.iter().map(|b| format!("{b:02x}")).collect())).as_deref()
}

fn directory(root: &Path) -> PathBuf {
    // Windows 的安装位置会变。正式资料放入当前用户的本地应用数据目录。
    #[cfg(windows)]
    if std::env::var_os("WAMX_DATA_ROOT").is_none() && !cfg!(debug_assertions) {
        if let Some(local) = std::env::var_os("LOCALAPPDATA") {
            return PathBuf::from(local).join("WAMX").join("Agent-v1");
        }
    }
    root.join("Agent-v1")
}

pub fn configure(cmd: &mut std::process::Command, root: &Path) {
    if let (Some(key), Ok(exe)) = (session(), std::env::current_exe()) {
        cmd.env("WAMX_AGENT_ADMIN", key)
            .env("WAMX_AGENT_PATH", directory(root))
            .env("WAMX_AGENT_EXE", exe);
    }
}

struct Channel {
    stream: TcpStream,
    key: hmac::Key,
    counter: u64,
}

impl Channel {
    fn connect(dir: &Path, role: u8, secret: &str) -> Result<Self, String> {
        if secret.len() != 64 || !secret.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(OFFLINE.into());
        }
        let port: u16 = fs::read_to_string(dir.join("port")).ok()
            .and_then(|s| s.trim().parse().ok()).ok_or(OFFLINE)?;
        let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
        let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(2)).map_err(|_| OFFLINE)?;
        let timeout = Some(Duration::from_secs(4));
        stream.set_read_timeout(timeout).map_err(|_| OFFLINE)?;
        stream.set_write_timeout(timeout).map_err(|_| OFFLINE)?;
        let key = hmac::Key::new(hmac::HMAC_SHA256, secret.as_bytes());
        let mut hello = vec![role];
        hello.extend_from_slice(&random()?);
        stream.write_all(&hello).map_err(|_| OFFLINE)?;
        let mut challenge = [0; 64];
        stream.read_exact(&mut challenge).map_err(|_| OFFLINE)?;
        hello.extend_from_slice(&challenge[..32]);
        hmac::verify(&key, &hello, &challenge[32..]).map_err(|_| OFFLINE)?;
        let session = hmac::sign(&key, &[b"session".as_slice(), &hello].concat());
        let key = hmac::Key::new(hmac::HMAC_SHA256, session.as_ref());
        stream.set_read_timeout(Some(Duration::from_secs(60))).map_err(|_| OFFLINE)?;
        Ok(Self { stream, key, counter: 0 })
    }

    fn request(&mut self, data: &[u8]) -> Result<Vec<u8>, String> {
        if data.len() > MAX_INPUT { return Err("请求过大，请分批操作".into()); }
        self.counter += 1;
        let seq = self.counter.to_be_bytes();
        let tag = hmac::sign(&self.key, &[b"Q".as_slice(), &seq, data].concat());
        self.stream.write_all(&[&(data.len() as u32).to_be_bytes()[..], tag.as_ref(), data].concat()).map_err(|_| OFFLINE)?;
        let mut header = [0; 36];
        self.stream.read_exact(&mut header).map_err(|_| OFFLINE)?;
        let len = u32::from_be_bytes(header[..4].try_into().unwrap()) as usize;
        if len > 2 * 1024 * 1024 { return Err(OFFLINE.into()); }
        let mut reply = vec![0; len];
        self.stream.read_exact(&mut reply).map_err(|_| OFFLINE)?;
        hmac::verify(&self.key, &[b"R".as_slice(), &seq, &reply].concat(), &header[4..]).map_err(|_| OFFLINE)?;
        Ok(reply)
    }
}

fn admin(root: &Path, action: &str, payload: Value) -> Result<Value, String> {
    let mut channel = Channel::connect(&directory(root), b'A', session().ok_or(OFFLINE)?)?;
    let data = json!({"action":action, "payload":payload}).to_string();
    let reply: Value = serde_json::from_slice(&channel.request(data.as_bytes())?).map_err(|_| OFFLINE)?;
    if let Some(error) = reply["error_message"].as_str() { return Err(error.to_string()); }
    Ok(reply)
}

pub fn license(root: &Path, until: u64) {
    // Fail closed. The service starts without a license lease on every launch.
    let _ = admin(root, "license", json!({"until":until}));
}

fn allowed(label: &str, page: &tauri::Url, origin: Option<&str>, port: u16, action: &str) -> bool {
    label == "main" && page.scheme() == "http" && page.host_str() == Some("127.0.0.1")
        && page.port_or_known_default() == Some(port) && page.path() == "/"
        && page.username().is_empty() && page.password().is_none()
        && origin == Some(page.origin().ascii_serialization().as_str())
        && matches!(action, "status" | "pair" | "config" | "save" | "pause" | "resume" | "revoke"
            | "drafts" | "draft_save" | "plan_preview" | "task_submit")
}

#[tauri::command]
pub async fn agent_manage(window: WebviewWindow, request: Request<'_>, action: String, payload: Value) -> Result<Value, String> {
    use tauri::Manager;
    let page = window.url().map_err(|_| OFFLINE)?;
    let origin = request.headers().get("origin").and_then(|h| h.to_str().ok());
    if !allowed(window.label(), &page, origin, super::resolve_port(), &action) || !payload.is_object() {
        return Err("只能从当前 WAMX 主窗口管理连接".into());
    }
    let root = super::shell_data_root(window.app_handle());
    tauri::async_runtime::spawn_blocking(move || admin(&root, &action, payload))
        .await.map_err(|_| OFFLINE.to_owned())?
}

pub fn stdio() -> Result<(), String> {
    let path = std::env::current_exe().map_err(|_| OFFLINE)?;
    let secret = std::env::var("WAMX_AGENT_TOKEN").map_err(|_| OFFLINE)?;
    let mut channel = Channel::connect(path.parent().ok_or(OFFLINE)?, b'M', &secret)?;
    // A Host may keep stdin open indefinitely. Observe a revoked session or shell
    // shutdown even while no partner is talking, so Vora drops the stale tool list.
    let monitor = channel.stream.try_clone().map_err(|_| OFFLINE)?;
    std::thread::spawn(move || loop {
        match monitor.peek(&mut [0u8; 1]) {
            Ok(0) => std::process::exit(0),
            Ok(_) => std::thread::sleep(Duration::from_millis(100)),
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut | io::ErrorKind::Interrupted) => {}
            Err(_) => std::process::exit(1),
        }
    });
    let mut input = io::stdin().lock();
    let mut line = Vec::new();
    loop {
        line.clear();
        if input.by_ref().take((MAX_INPUT+1) as u64).read_until(b'\n', &mut line).map_err(|_| OFFLINE)? == 0 { return Ok(()); }
        if line.iter().all(u8::is_ascii_whitespace) {continue}
        let reply = channel.request(&line)?;
        if !reply.is_empty() {
            let mut output = io::stdout().lock();
            output.write_all(&reply).and_then(|_| output.write_all(b"\n")).and_then(|_| output.flush()).map_err(|_| OFFLINE)?;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn management_is_only_for_the_workbench() {
        let page = tauri::Url::parse("http://127.0.0.1:8765/?shell=tauri").unwrap();
        let origin = Some("http://127.0.0.1:8765");
        assert!(allowed("main",&page,origin,8765,"pair"));
        for source in [None,Some("null"), Some("https://vora.rightkey.studio"), Some("http://localhost:8765")] {
            assert!(!allowed("main",&page,source,8765,"config"));
        }
        assert!(!allowed("main",&page,origin,8765,"license"));
        assert!(!allowed("other",&page,origin,8765,"pair"));
        assert!(!allowed("main",&page,origin,8766,"pair"));
    }
}

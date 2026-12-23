//! 本地工程派发。网页只提交 job_id / rid。后端在同一把队列锁下检查取消、
//! 成品校验记录及重发许可。桌面壳只负责检查目标位置并发出一次系统请求。
use serde_json::{json, Value};
use std::fs;
use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::path::Path;
use std::sync::OnceLock;
use std::time::Duration;

const PREFIX: &str = "videocut://com.ies.videocut/uganchor/anchor_point/import_otio?featureEntry=";
const SERVICE_ERROR: &str = "无法确认工程状态，请先查看剪映任务列表";
const FILE_ERROR: &str = "工程文件位置或大小已变化，请重新生成工程";
const OPEN_ERROR: &str = "系统无法打开剪映，请核对版本和协议注册，或手动导入工程包";

/// 每次启动只交给当前 sidecar，不写磁盘或日志。取不到随机数时保留手动导入。
pub fn session() -> Option<&'static str> {
    static SESSION: OnceLock<Option<String>> = OnceLock::new();
    SESSION.get_or_init(|| {
        let mut bytes = [0u8; 32];
        #[cfg(windows)]
        {
            use windows_sys::Win32::Security::Cryptography::{
                BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG,
            };
            // SAFETY: 系统随机源无需句柄，缓冲长度与可写区一致。
            if unsafe {
                BCryptGenRandom(
                    std::ptr::null_mut(), bytes.as_mut_ptr(), bytes.len() as u32,
                    BCRYPT_USE_SYSTEM_PREFERRED_RNG,
                )
            } != 0 {
                return None;
            }
        }
        #[cfg(unix)]
        fs::File::open("/dev/urandom").ok()?.read_exact(&mut bytes).ok()?;
        #[cfg(not(any(unix, windows)))]
        return None;
        Some(bytes.iter().map(|b| format!("{b:02x}")).collect())
    }).as_deref()
}

// 与健康检查同样只走 IPv4 回环，不经过系统代理、不接受重定向。FastAPI
// 两个接口都返回小型 JSONResponse，Connection: close 确保读取有明确终点。
fn post(port: u16, path: &str, payload: Value) -> Result<Value, String> {
    let key = session().ok_or("桌面派发不可用，请手动导入工程包")?;
    let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(2))
        .map_err(|_| SERVICE_ERROR)?;
    let timeout = Some(Duration::from_secs(10));
    stream.set_read_timeout(timeout).map_err(|_| SERVICE_ERROR)?;
    stream.set_write_timeout(timeout).map_err(|_| SERVICE_ERROR)?;
    let body = payload.to_string();
    write!(
        stream,
        "POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\
         X-Wamx-Jy-Session: {key}\r\nContent-Type: application/json\r\n\
         Content-Length: {}\r\n\r\n{body}", body.len()
    ).map_err(|_| SERVICE_ERROR)?;
    let mut response = String::new();
    stream.take(65536).read_to_string(&mut response).map_err(|_| SERVICE_ERROR)?;
    let (header, body) = response.split_once("\r\n\r\n").ok_or(SERVICE_ERROR)?;
    let data: Value = serde_json::from_str(body).map_err(|_| SERVICE_ERROR)?;
    if !header.starts_with("HTTP/1.1 200 ") || data["ok"] != true {
        return Err(data["detail"].as_str().unwrap_or(SERVICE_ERROR).to_owned());
    }
    Ok(data["data"].clone())
}

fn deep_link(path: &str) -> String {
    // 官方字段拼写为 sence。对整个 JSON 的 UTF-8 字节一次编码，空格用 %20。
    let payload = json!({
        "sence": "main",
        "feature": "import_otio",
        "feature_context": {"otioz_url": path}
    });
    const HEX: &[u8] = b"0123456789ABCDEF";
    let mut url = String::from(PREFIX);
    for b in payload.to_string().bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            url.push(b as char);
        } else {
            url.push('%');
            url.push(HEX[(b >> 4) as usize] as char);
            url.push(HEX[(b & 15) as usize] as char);
        }
    }
    url
}

fn checked_link(root: &Path, job: &str, rid: u64, item: &Value) -> Result<String, String> {
    let path = Path::new(item["path"].as_str().ok_or(FILE_ERROR)?);
    let bytes = item["bytes"].as_u64().ok_or(FILE_ERROR)?;
    if !path.is_absolute() || path.extension().and_then(|s| s.to_str()) != Some("otioz") {
        return Err(FILE_ERROR.into());
    }
    let dir = fs::canonicalize(root).map_err(|_| FILE_ERROR)?
        .join("jianying").join(job).join(rid.to_string());
    let actual = fs::canonicalize(path).map_err(|_| FILE_ERROR)?;
    if actual.parent() != Some(dir.as_path()) || actual.file_name() != path.file_name()
        || path.is_symlink()
    {
        return Err(FILE_ERROR.into());
    }
    let mut file = fs::File::open(&actual).map_err(|_| FILE_ERROR)?;
    let meta = file.metadata().map_err(|_| FILE_ERROR)?;
    let mut magic = [0u8; 4];
    if !meta.is_file() || meta.len() != bytes
        || file.read_exact(&mut magic).is_err() || &magic != b"PK\x03\x04"
    {
        return Err(FILE_ERROR.into());
    }
    let local = actual.to_str().ok_or(FILE_ERROR)?;
    #[cfg(windows)]
    let local = {
        // Windows canonicalize 返回扩展路径。只向剪映传普通盘符绝对路径。
        let s = local.strip_prefix(r"\\?\").unwrap_or(local);
        if !matches!(s.as_bytes(), [b'a'..=b'z' | b'A'..=b'Z', b':', b'\\', ..]) {
            return Err(FILE_ERROR.into());
        }
        s
    };
    Ok(deep_link(local))
}

#[cfg(windows)]
fn open_link(url: &str) -> Result<(), String> {
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::UI::Shell::{
        AssocQueryStringW, ShellExecuteW, ASSOCF_IS_PROTOCOL, ASSOCSTR_COMMAND,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
    let protocol: Vec<u16> = "videocut\0".encode_utf16().collect();
    let verb: Vec<u16> = "open\0".encode_utf16().collect();
    let mut size = 0;
    // SAFETY: 两个输入均为零结尾宽字符串。空输出缓冲区只查询注册项长度。
    let association = unsafe {
        AssocQueryStringW(
            ASSOCF_IS_PROTOCOL, ASSOCSTR_COMMAND, protocol.as_ptr(), verb.as_ptr(),
            null_mut(), &mut size,
        )
    };
    if association < 0 || size <= 1 {
        return Err("系统未找到剪映导入协议，请手动导入工程包".into());
    }
    let wide: Vec<u16> = url.encode_utf16().chain(Some(0)).collect();
    // SAFETY: 只传固定导入协议和编码后的 JSON，零结尾缓冲区在调用期间存活。
    // 不拼接 cmd / start，避免路径中的百分号被解释。
    let result = unsafe {
        ShellExecuteW(null_mut(), verb.as_ptr(), wide.as_ptr(), null(), null(), SW_SHOWNORMAL)
    };
    if result as isize <= 32 { return Err(OPEN_ERROR.into()); }
    Ok(())
}

#[cfg(target_os = "macos")]
fn open_link(url: &str) -> Result<(), String> {
    use std::process::{Command, Stdio};
    let status = Command::new("/usr/bin/open")
        .arg(url).stdout(Stdio::null()).stderr(Stdio::null())
        .status().map_err(|_| OPEN_ERROR)?;
    if status.success() { Ok(()) } else { Err(OPEN_ERROR.into()) }
}

#[cfg(not(any(windows, target_os = "macos")))]
fn open_link(_: &str) -> Result<(), String> {
    Err(OPEN_ERROR.into())
}

pub fn dispatch(port: u16, root: &Path, job: &str, rid: u64, retry: bool) -> Result<(), String> {
    if rid == 0 || job.len() != 32
        || !job.bytes().all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
    {
        return Err("工程标识无效".into());
    }
    let base = format!("/api/jianying/{job}/{rid}");
    let item = post(port, &format!("{base}/claim"), json!({"retry":retry}))?;
    let result = checked_link(root, job, rid, &item).and_then(|url| open_link(&url));
    let ack = post(port, &format!("{base}/finish"), json!({"sent":result.is_ok()}));
    result?;
    ack?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn link_has_one_json_parameter_and_keeps_special_characters() {
        let path = r"C:\剪映\测试 50%#1+2&3.otioz";
        let link = deep_link(path);
        assert!(link.starts_with(PREFIX));
        assert!(link.contains("%5C%5C"));
        assert!(link.contains("%2050%25%231%2B2%263.otioz"));
        let parsed = tauri::Url::parse(&link).unwrap();
        let pairs: Vec<_> = parsed.query_pairs().collect();
        assert_eq!(pairs.len(), 1);
        assert_eq!(pairs[0].0, "featureEntry");
        let entry: Value = serde_json::from_str(&pairs[0].1).unwrap();
        assert_eq!(entry["sence"], "main");
        assert_eq!(entry["feature"], "import_otio");
        assert_eq!(entry["feature_context"]["otioz_url"], path);
    }
}

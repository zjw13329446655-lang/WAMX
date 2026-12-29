use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::ipc::{InvokeBody, Request};
use tauri::{Url, WebviewWindow};

const WEBSITE: &str = "https://vora.rightkey.studio/agent";
const COOLDOWN: Duration = Duration::from_millis(1200);

// 窗口 URL 描述顶层页面。另查 IPC 请求的 Origin，拒绝沙箱的不透明来源及无来源请求。
fn allowed(label: &str, page: &Url, port: u16, origin: Option<&str>, body: &InvokeBody) -> bool {
    label == "main"
        && page.scheme() == "http"
        && page.host_str() == Some("127.0.0.1")
        && page.port_or_known_default() == Some(port)
        && page.path() == "/"
        && page.username().is_empty()
        && page.password().is_none()
        && origin == Some(page.origin().ascii_serialization().as_str())
        && matches!(body, InvokeBody::Json(value) if value.as_object().is_some_and(|o| o.is_empty()))
}

fn reserve(last: &mut Option<Instant>, now: Instant) -> bool {
    if last.is_some_and(|at| now.duration_since(at) < COOLDOWN) {
        return false;
    }
    *last = Some(now);
    true
}

/// 只接受主界面发出的空参数调用。目标不使用页面提供的任何数据。
#[tauri::command]
pub fn open_vora_url(window: WebviewWindow, request: Request<'_>) -> Result<(), String> {
    static LAST_OPEN: Mutex<Option<Instant>> = Mutex::new(None);
    let page = window.url().map_err(|_| "无法确认当前页面")?;
    let origin = request.headers().get("origin").and_then(|h| h.to_str().ok());
    if !allowed(window.label(), &page, super::resolve_port(), origin, request.body()) {
        return Err("只能从当前 WAMX 窗口打开 Vora 官网".into());
    }
    let mut last = LAST_OPEN.lock().map_err(|_| "暂时无法打开 Vora 官网")?;
    if !reserve(&mut last, Instant::now()) {
        return Ok(());
    }
    tauri_plugin_opener::open_url(WEBSITE, None::<&str>).map_err(|_| {
        *last = None;
        "无法打开 Vora 官网，请检查默认浏览器后重试".into()
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_current_loopback_page_with_no_arguments() {
        let page = Url::parse("http://127.0.0.1:8765/?shell=tauri&frame=frameless").unwrap();
        let origin = Some("http://127.0.0.1:8765");
        let body = InvokeBody::Json(json!({}));
        assert!(allowed("main", &page, 8765, origin, &body));
        assert!(!allowed("other", &page, 8765, origin, &body));
        assert!(!allowed("main", &page, 8766, origin, &body));
        for source in [None, Some("null"), Some("about:srcdoc"), Some(WEBSITE),
                       Some("http://127.0.0.1:8766"), Some("http://localhost:8765")] {
            assert!(!allowed("main", &page, 8765, source, &body));
        }
        for url in [WEBSITE, "about:srcdoc", "http://127.0.0.1:8765/api/version",
                    "http://localhost:8765/", "https://127.0.0.1:8765/"] {
            let other = Url::parse(url).unwrap();
            let own = other.origin().ascii_serialization();
            assert!(!allowed("main", &other, 8765, Some(&own), &body));
        }
        let args = InvokeBody::Json(json!({"url": "https://example.org/installer.dmg"}));
        assert!(!allowed("main", &page, 8765, origin, &args));
        assert!(!allowed("main", &page, 8765, origin, &InvokeBody::Raw(vec![])));
    }

    #[test]
    fn duplicate_events_open_once() {
        let now = Instant::now();
        let mut last = None;
        assert!(reserve(&mut last, now));
        assert!(!reserve(&mut last, now));
        assert!(!reserve(&mut last, now + Duration::from_millis(750)));
        assert!(reserve(&mut last, now + COOLDOWN));
    }
}

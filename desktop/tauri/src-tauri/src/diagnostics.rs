//! v0.9.5 启动失败诊断（2026-12-14）：错误页 + 日志尾部 + `logs/error-report.json`。
//!
//! 背景：Windows GUI 打包后没有控制台（`eprintln` 无处可看），启动失败时旧错误页只有一句
//! 「30 秒未就绪」，用户和客服都无法自助排查。本模块负责：
//! - 收集 sidecar 的 stdout/stderr（`logs/desktop-sidecar.log`）与后端日志（`logs/wamx-*.log`）尾部；
//! - 按退出码区分「端口被占（exit=2）/ 崩溃 / 超时」并给出可操作指引；
//! - 错误页展示「现象 + 指引 + 日志尾部」，按钮：重启应用 / 打开日志文件夹 / 换端口重试 / 关闭应用；
//! - 同时落盘 `error-report.json`（页面被安全软件拦/白屏时也能拿到诊断信息）。
//!
//! 事件循环/端口说明：sidecar 侧 Windows 默认 Selector 事件循环（`WAMX_LOOP=proactor` 可回退）；
//! 端口默认 8765，换端口重试由用户点按钮触发（不做自动换端口，避免单实例复用语义变复杂）。

use std::fs;
use std::path::{Path, PathBuf};

use tauri::WebviewWindow;

/// 错误页「日志尾部」最多行数 / 字符数（避免把大日志塞进页面）。
const ERROR_LOG_MAX_LINES: usize = 14;
const ERROR_LOG_MAX_CHARS: usize = 5000;

/// 错误页结构化信息（也原样序列化进 `error-report.json`）。
#[derive(serde::Serialize)]
pub struct ErrorReport {
    pub title: String,
    pub summary: String,
    #[serde(default)]
    pub detail: String,
    #[serde(default)]
    pub hints: Vec<String>,
    #[serde(default)]
    pub log_tail: String,
    #[serde(default)]
    pub log_file: String,
    #[serde(default)]
    pub retry_port: Option<u16>,
}

impl ErrorReport {
    pub fn new(title: impl Into<String>, summary: impl Into<String>) -> Self {
        Self {
            title: title.into(),
            summary: summary.into(),
            detail: String::new(),
            hints: Vec::new(),
            log_tail: String::new(),
            log_file: String::new(),
            retry_port: None,
        }
    }

    /// 补上「日志尾部 + 日志目录」并落盘 error-report.json 后返回自身。
    pub fn with_logs(mut self, data_root: &Path) -> Self {
        let (tail, dir) = collect_log_tail(data_root);
        self.log_tail = tail;
        self.log_file = dir;
        self
    }
}

/// 读文件尾部若干行（忽略空行；字符数超限时只保留最后一段）。
pub fn tail_lines(path: &Path, max_lines: usize) -> String {
    let Ok(text) = fs::read_to_string(path) else {
        return String::new();
    };
    let max_lines = max_lines.min(ERROR_LOG_MAX_LINES);
    let mut lines: Vec<&str> = text.lines().filter(|l| !l.trim().is_empty()).collect();
    if lines.len() > max_lines {
        lines = lines.split_off(lines.len() - max_lines);
    }
    let joined = lines.join("\n");
    if joined.chars().count() <= ERROR_LOG_MAX_CHARS {
        return joined;
    }
    let skip = joined.chars().count() - ERROR_LOG_MAX_CHARS;
    joined.chars().skip(skip).collect()
}

/// 数据根下最新的一份后端日志 `logs/wamx-YYYYMMDD.log`。
pub fn latest_backend_log(data_root: &Path) -> Option<PathBuf> {
    let entries = fs::read_dir(data_root.join("logs")).ok()?;
    let mut best: Option<(std::time::SystemTime, PathBuf)> = None;
    for entry in entries.flatten() {
        let path = entry.path();
        let name = match path.file_name().and_then(|n| n.to_str()) {
            Some(name) => name.to_string(),
            None => continue,
        };
        if !(name.starts_with("wamx-") && name.ends_with(".log")) {
            continue;
        }
        let mtime = entry
            .metadata()
            .ok()
            .and_then(|m| m.modified().ok())
            .unwrap_or(std::time::UNIX_EPOCH);
        if best.as_ref().map(|(t, _)| mtime > *t).unwrap_or(true) {
            best = Some((mtime, path));
        }
    }
    best.map(|(_, path)| path)
}

/// 汇总「日志尾部」：优先 sidecar 的 stdout/stderr（Python 启动期错误只在这里），再补后端日志 tail。
/// 返回 (尾巴文本, 日志目录字符串)。
pub fn collect_log_tail(data_root: &Path) -> (String, String) {
    let mut parts: Vec<String> = Vec::new();
    let sidecar = data_root.join("logs").join("desktop-sidecar.log");
    let side = tail_lines(&sidecar, 9);
    if !side.is_empty() {
        parts.push(format!("[desktop-sidecar.log]\n{side}"));
    }
    if let Some(backend) = latest_backend_log(data_root) {
        let body = tail_lines(&backend, 8);
        if !body.is_empty() {
            let name = backend
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("wamx.log");
            parts.push(format!("[{name}]\n{body}"));
        }
    }
    let tail = if parts.is_empty() {
        "（日志为空：本地服务还没有输出。常见原因：安全软件拦截、端口被占用，或首次启动被扫描阻塞）"
            .to_string()
    } else {
        parts.join("\n\n")
    };
    (tail, data_root.join("logs").display().to_string())
}

/// 按退出码/超时生成启动失败报告（2 = 端口被占；其他 = 崩溃；None + timed_out = 30 秒超时）。
pub fn startup_error_report(
    data_root: &Path,
    port: u16,
    exit_code: Option<i32>,
    timeout_secs: u64,
    timed_out: bool,
) -> ErrorReport {
    let retry = if port < 65530 { Some(port + 1) } else { None };
    let mut report;

    if exit_code == Some(2) {
        report = ErrorReport::new(
            "WAMX 无法启动",
            format!("本地服务启动失败：端口 {port} 已被其他程序占用。"),
        );
        report.detail = format!(
            "进程以退出码 2 结束（端口冲突）。数据根：{}\n下面的日志尾部来自本次启动；点「打开日志文件夹」可看到 error-report.json。",
            data_root.display()
        );
        report.hints = vec![
            format!("关闭占用 {port} 端口的程序（任务管理器 → 详细信息；或「资源监视器 → 网络 → 侦听端口」找占用者）"),
            format!(
                "或点下方「用 {} 端口重试」换一个端口启动（不影响素材库/成片数据）",
                retry.unwrap_or(port.saturating_add(1))
            ),
            "Windows 安全软件（Defender/360/企业 EDR）可能拦截了 wamx-server.exe：把安装目录加入白名单后重启应用".to_string(),
            "仍失败：点「打开日志文件夹」，把 logs 目录（含 error-report.json）打包发给我们".to_string(),
        ];
    } else if let Some(code) = exit_code {
        report = ErrorReport::new(
            "WAMX 无法启动",
            format!("本地服务启动失败（退出码 {code}），请按下面指引排查。"),
        );
        report.detail = format!(
            "进程已退出（exit={code}）。数据根：{}\n日志尾部通常包含具体报错（Python 异常栈、端口信息等）。",
            data_root.display()
        );
        report.hints = vec![
            "Windows 安全软件（Defender/360/企业 EDR）可能拦截了 wamx-server.exe：把安装目录加入白名单后重试".to_string(),
            "点「重启应用」再试一次（偶发：启动瞬间被扫描/被系统临时占用）".to_string(),
            format!(
                "若与端口相关，可点「用 {} 端口重试」换端口启动",
                retry.unwrap_or(port.saturating_add(1))
            ),
            "仍失败：点「打开日志文件夹」，把 logs 目录（含 error-report.json）打包发给我们".to_string(),
        ];
    } else if timed_out {
        report = ErrorReport::new(
            "WAMX 启动超时",
            format!("本地服务 {timeout_secs} 秒内没有就绪（端口 {port}）。"),
        );
        report.detail = format!(
            "进程还活着但 /api/health 一直未返回 200（可能被杀软拖慢或启动卡住）。数据根：{}",
            data_root.display()
        );
        report.hints = vec![
            "Windows 安全软件（Defender/360/企业 EDR）可能拖慢/拦截了 wamx-server.exe：把安装目录加入白名单后重启应用".to_string(),
            "点「重启应用」再试一次；仍超时就用「换端口重试」排查是否为 8765 被占用".to_string(),
            "点「打开日志文件夹」，看 wamx-*.log / desktop-sidecar.log 最后几行，把 logs 目录打包发给我们".to_string(),
        ];
    } else {
        report = ErrorReport::new("WAMX 无法启动", format!("本地服务没有就绪（端口 {port}）。"));
        report.hints = vec![
            "点「重启应用」再试一次".to_string(),
            "点「打开日志文件夹」把 logs 目录打包发给我们".to_string(),
        ];
    }

    report.retry_port = retry;
    report.with_logs(data_root)
}

/// 错误页同时落一份 JSON（页面白屏/被安全软件拦时也能拿到诊断信息）。
pub fn write_error_report(data_root: &Path, report: &ErrorReport) {
    let dir = data_root.join("logs");
    let _ = fs::create_dir_all(&dir);
    let body = serde_json::to_string_pretty(report).unwrap_or_default();
    let _ = fs::write(dir.join("error-report.json"), body);
}

/// 错误页（现象 + 可操作指引 + 日志尾部 + 重启/打开日志/换端口/关闭）。
/// 用 `replace("__PAYLOAD__", …)` 注入 JSON，避免 Rust format! 花括号转义踩坑。
const ERROR_PAGE_JS: &str = r#"try {
  var r = __PAYLOAD__;
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  var st = document.createElement("style");
  st.textContent = '*{box-sizing:border-box}html,body{margin:0;background:#fff;color:#1d1d1f}body{font:14px/1.8 -apple-system,BlinkMacSystemFont,"Microsoft YaHei",sans-serif}.bar{position:fixed;left:0;right:0;top:0;height:32px;display:flex;align-items:center;padding:0 16px;font-size:12px;color:rgba(0,0,0,.45);user-select:none}.wrap{max-width:640px;margin:0 auto;padding:9vh 36px 48px}h2{font-size:18px;margin:0 0 10px}.sum{margin:0 0 12px;font-weight:600;white-space:pre-wrap}.detail{margin:0 0 14px;opacity:.72;font-size:13px;white-space:pre-wrap}ol{margin:0 0 20px;padding-left:22px;font-size:13px}li{margin:0 0 6px}.btn{height:34px;padding:0 18px;border:0;border-radius:17px;background:#1d1d1f;color:#fff;font-size:13px;cursor:pointer;margin:0 8px 0 0}.btn.ghost{background:#fff;color:#1d1d1f;box-shadow:0 0 0 1px rgba(0,0,0,.14)}.btn.plain{background:transparent;color:#1d1d1f;box-shadow:none;opacity:.65}details{margin:18px 0 0}summary{cursor:pointer;font-size:13px;opacity:.72}pre{margin:10px 0 0;padding:12px;background:#f5f5f7;border:1px solid rgba(0,0,0,.08);border-radius:10px;font-size:12px;line-height:1.7;max-height:260px;overflow:auto;white-space:pre-wrap;word-break:break-all;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}.path{margin:8px 0 0;font-size:12px;opacity:.55;word-break:break-all}';
  document.head.appendChild(st);
  var hints = (r.hints || []).map(function (h) { return "<li>" + esc(h) + "</li>"; }).join("");
  var pre = r.log_tail
    ? '<details><summary>日志尾部（最多 14 行；完整日志见 logs 目录）</summary><pre>' + esc(r.log_tail) + "</pre>" +
      (r.log_file ? '<p class="path">日志目录：' + esc(r.log_file) + "（含 error-report.json，可直接打包发给我们）</p>" : "") +
      "</details>"
    : "";
  document.body.innerHTML =
    '<div class="bar" data-tauri-drag-region="deep">WAMX</div>' +
    '<div class="wrap">' +
      "<h2>" + esc(r.title) + "</h2>" +
      '<p class="sum">' + esc(r.summary) + "</p>" +
      (r.detail ? '<p class="detail">' + esc(r.detail) + "</p>" : "") +
      (hints ? "<ol>" + hints + "</ol>" : "") +
      '<p><button id="wamx-restart" class="btn">重启应用</button>' +
      '<button id="wamx-open-logs" class="btn ghost">打开日志文件夹</button>' +
      (r.retry_port ? '<button id="wamx-retry-port" class="btn ghost">用 ' + esc(r.retry_port) + " 端口重试</button>" : "") +
      '<button id="wamx-quit" class="btn plain">关闭应用</button></p>' +
      pre +
    "</div>";
  function invoke(cmd, args) {
    try { return window.__TAURI__.core.invoke(cmd, args || {}); } catch (e) { return null; }
  }
  function bind(id, cmd, args) {
    var el = document.getElementById(id);
    if (el) { el.onclick = function () { invoke(cmd, args); }; }
  }
  bind("wamx-restart", "restart_app");
  bind("wamx-open-logs", "open_logs_dir");
  bind("wamx-quit", "quit_app");
  if (r.retry_port) { bind("wamx-retry-port", "restart_app_with_port", { port: r.retry_port }); }
} catch (e) {}"#;

/// 把错误页写进窗口（先落 error-report.json，再注入页面）。
pub fn show_error(window: &WebviewWindow, data_root: &Path, report: &ErrorReport) {
    write_error_report(data_root, report);
    crate::log_shell(
        data_root,
        &format!(
            "显示错误页：{}（日志尾部 {} 字符；retry_port={:?}）",
            report.summary,
            report.log_tail.chars().count(),
            report.retry_port
        ),
    );
    let payload = serde_json::to_string(report).unwrap_or_else(|_| "{}".to_string());
    let js = ERROR_PAGE_JS.replace("__PAYLOAD__", &payload);
    let _ = window.eval(&js);
}

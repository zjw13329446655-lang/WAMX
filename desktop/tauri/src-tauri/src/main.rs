// WAMX 桌面壳（Tauri v2 · W0 Spike v4.78 → v4.79 原生窗口材质 → v4.80 无边框圆角窗口）
//
// 生命周期：
//   1. 先建主窗口（透明），显示 dist/index.html「启动中」占位页（不等 sidecar）；
//   2. v4.88 起默认使用样张的内置明暗渐变，避免桌面壁纸改变工作台配色。
//      只有显式请求 native 时才启用系统材质。不可用时仍使用内置底色。
//   3. 后台线程启动 Python sidecar（WAMX_SIDECAR=1 无界面 HTTP 模式）；
//   4. 每 250ms 轮询 http://127.0.0.1:<port>/api/health，就绪后把窗口导航到同一地址
//      （带 ?shell=tauri&glass=<native|brand>，页面在样式表之前落 data-shell/data-glass）；
//   5. 应用退出（关窗）时结束 sidecar：Unix 杀进程组（含 ffmpeg 子进程），Windows taskkill /T。
//   6. v4.80：窗口去系统标题栏（frameless）+ 页面自绘圆角/投影/窗口按钮；窗口尺寸加出留缝，
//      导航 URL 额外带 &frame=frameless；WAMX_FRAMELESS=0 可退回系统标题栏形态（排障用）。
//
// 开发（macOS/Windows）直接 cargo run：自动找仓库里的 .venv Python 后端；
// 生产：sidecar 二进制放 <应用根>/server/（PyInstaller onedir），或由 WAMX_SIDECAR_BIN 指定。
// 排障：WAMX_GLASS=native 可对比旧版系统材质。
// v0.9.5 追加（启动失败自助排查，详见 diagnostics.rs）：
//   - 启动/健康检查失败时，错误页展示「现象 + 指引 + sidecar 日志尾部」，并落 logs/error-report.json；
//   - 壳日志（sidecar 启动/退出码/健康检查过程）全部写 logs/desktop-shell.log（Windows GUI 没有控制台）；
//   - sidecar 一旦退出就立刻给结论（端口被占 exit=2 不再干等 30 秒）；
//   - 错误页按钮：重启应用 / 打开日志文件夹 / 换端口重试（用户主动点）/ 关闭应用；
//   - 事件循环由 sidecar 侧决定（Windows 默认 Selector，WAMX_LOOP=proactor 回退）。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};

// v0.9.2 Margin 激活码 / 试用期授权接入层（SDK 在 vendor/margin-license/sdk/license，不改其源码）
mod licensing;
// v0.9.5 启动失败诊断（错误页 / 日志尾部 / error-report.json）
mod diagnostics;

const DEFAULT_PORT: u16 = 8765;
// v4.82 满窗形态：窗口 = 卡片，尺寸直接等于内容尺寸（不再为留缝放大）。
// 圆角（30）、卡片描边、标题带与窗口按钮全部由页面绘制，窗口四角透桌面。
const HEALTH_TIMEOUT: Duration = Duration::from_secs(30);
const HEALTH_POLL: Duration = Duration::from_millis(250);
/// v0.9.5 追加：健康检查期间每 5s 落一行进度日志（Windows GUI 没有控制台，只能靠文件）。
const HEALTH_LOG_EVERY: Duration = Duration::from_secs(5);
const WINDOW_TITLE: &str = "WAMX";

/// 界面是否真的加载完成（只认 http://127.0.0.1 的页面；占位页不算）。
/// Tauri v2 的 `PageLoadEvent` 没有失败回调，导航后靠它做 watchdog 重试。
static PAGE_LOADED: AtomicBool = AtomicBool::new(false);

/// 自测钩子：WAMX_SHELL_SMOKE=1 时，页面就绪后自动退出（退出码 0），超时退出码 2。
/// 给 `verify_desktop_shell.py` / Windows CI 做「壳→sidecar→页面→退出清理」冒烟用。
fn smoke_enabled() -> bool {
    matches!(std::env::var("WAMX_SHELL_SMOKE"), Ok(v) if v == "1" || v.eq_ignore_ascii_case("true"))
}

/// 自测钩子（v0.9.5 追加）：WAMX_CLOSE_PROBE=1 时页面就绪后像用户点关闭一样触发关窗，
/// 走完整退出链路（隐藏窗口 → 后台清理 → 退出），供验收脚本量退出耗时/日志。
fn close_probe_enabled() -> bool {
    matches!(std::env::var("WAMX_CLOSE_PROBE"), Ok(v) if v == "1" || v.eq_ignore_ascii_case("true"))
}

/// 自测钩子（v0.9.5 追加）：WAMX_SKIP_SINGLE_INSTANCE=1 时不注册单实例插件，
/// 便于「用户正开着客户端」时仍跑壳验收（测试用临时数据根/临时端口，互不影响）。
fn skip_single_instance() -> bool {
    matches!(std::env::var("WAMX_SKIP_SINGLE_INSTANCE"), Ok(v) if v == "1" || v.eq_ignore_ascii_case("true"))
}

// ---------------- v4.79 原生窗口材质（桌面透显） ----------------

/// 窗口背景。Brand 使用内置明暗渐变，Native 使用平台材质。
#[derive(Clone, Copy, PartialEq, Eq)]
enum GlassMode {
    Native,
    Brand,
}

impl GlassMode {
    fn param(self) -> &'static str {
        match self {
            GlassMode::Native => "native",
            GlassMode::Brand => "brand",
        }
    }
}

fn preferred_glass() -> GlassMode {
    match std::env::var("WAMX_GLASS").ok().map(|s| s.trim().to_ascii_lowercase()) {
        Some(v) if v == "native" || v == "on" => GlassMode::Native,
        _ => GlassMode::Brand,
    }
}

/// v4.80：无边框圆角窗口（默认开）。WAMX_FRAMELESS=0/off 退回系统标题栏（窗口命令/拖拽出问题时排障）。
fn frameless_enabled() -> bool {
    match std::env::var("WAMX_FRAMELESS").ok().map(|s| s.trim().to_ascii_lowercase()) {
        Some(v) if v == "0" || v == "off" || v == "false" || v == "decorated" => false,
        _ => true,
    }
}

/// 尝试给窗口加系统材质，返回成功的材质名（写进日志/冒烟 JSON）。
///
/// v4.81：`WAMX_MATERIAL=mica|acrylic|blur` 可强制指定（真机观感对比用；不设=自动降级）。
#[cfg(windows)]
fn apply_system_material(window: &WebviewWindow) -> Option<&'static str> {
    let forced = std::env::var("WAMX_MATERIAL").ok().map(|s| s.trim().to_ascii_lowercase());
    match forced.as_deref() {
        Some("mica") => {
            return window_vibrancy::apply_mica(window, None).ok().map(|_| "mica");
        }
        Some("acrylic") => {
            return window_vibrancy::apply_acrylic(window, None).ok().map(|_| "acrylic");
        }
        Some("blur") => {
            return window_vibrancy::apply_blur(window, None).ok().map(|_| "blur");
        }
        _ => {}
    }
    // v4.83 玻璃强度（产品拍板 S2b + Acrylic）：自动顺序改为 **Acrylic 优先**——
    // Mica 是「用壁纸调的近不透明淡色面」，浅色主题下几乎看不到玻璃；Acrylic 模糊窗后桌面，
    // 才有产品要的「毛玻璃」。Acrylic 不可用时退回 Mica（比实底好），再兜底 Blur。
    if window_vibrancy::apply_acrylic(window, None).is_ok() {
        return Some("acrylic");
    }
    if window_vibrancy::apply_mica(window, None).is_ok() {
        return Some("mica");
    }
    if window_vibrancy::apply_blur(window, None).is_ok() {
        return Some("blur");
    }
    None
}

#[cfg(target_os = "macos")]
fn apply_system_material(window: &WebviewWindow) -> Option<&'static str> {
    // 页面完成加载前使用工作台默认圆角。之后以 #app 的计算样式为准。
    apply_mac_material(window, initial_mac_radius()).ok().map(|_| "vibrancy")
}

#[cfg(target_os = "macos")]
fn initial_mac_radius() -> f64 {
    if frameless_enabled() { 30.0 } else { 0.0 }
}

#[cfg(target_os = "macos")]
fn apply_mac_material(window: &WebviewWindow, radius: f64) -> Result<(), window_vibrancy::Error> {
    use window_vibrancy::{apply_vibrancy, NSVisualEffectMaterial, NSVisualEffectState};
    // UnderWindowBackground：为「窗口背景之后的内容」设计的材质，透桌面最自然
    apply_vibrancy(
        window,
        NSVisualEffectMaterial::UnderWindowBackground,
        Some(NSVisualEffectState::Active),
        Some(radius),
    )
}

#[cfg(not(any(windows, target_os = "macos")))]
fn apply_system_material(_window: &WebviewWindow) -> Option<&'static str> {
    None
}

/// 系统「透明效果」被关掉时（设置 → 个性化 → 颜色），DWM 不会渲染材质，
/// 此时直接走品牌浅底，避免「窗口透明但没磨砂」的半成品观感。
#[cfg(windows)]
fn windows_transparency_disabled() -> bool {
    let out = Command::new("reg")
        .args([
            "query",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            "/v",
            "EnableTransparency",
        ])
        .output();
    let Ok(out) = out else { return false };
    if !out.status.success() {
        return false;
    }
    let text = String::from_utf8_lossy(&out.stdout).to_lowercase();
    text.lines()
        .find(|line| line.contains("enabletransparency"))
        .map(|line| line.trim_end().ends_with("0x0"))
        .unwrap_or(false)
}

#[cfg(not(windows))]
fn windows_transparency_disabled() -> bool {
    false
}

/// 决定玻璃形态并施加材质。必须在主线程调用（macOS 的 NSVisualEffectView 是 UI 操作）。
fn setup_glass(window: &WebviewWindow) -> (GlassMode, Option<&'static str>) {
    if preferred_glass() == GlassMode::Brand || windows_transparency_disabled() {
        return (GlassMode::Brand, None);
    }
    match apply_system_material(window) {
        Some(material) => (GlassMode::Native, Some(material)),
        None => (GlassMode::Brand, None),
    }
}

/// v4.81：材质跟随**应用主题**（而非系统主题）。v4.83：Acrylic 也参与。
///
/// 之前 `apply_mica(window, None)` 跟系统走：系统深色 + 应用浅色时，窗口留缝/纸缝是深灰，
/// 看起来像「浅色卡片套在黑框里」（2026-12-12 Windows 真机就是这个现象）。
/// 页面（web/static/frame.js）在主题确定/切换时把 `dark` 传上来，这里重设材质明暗。
/// v4.83 起默认材质是 **Acrylic**：它的 API 没有 dark 参数（第二参是色调元组），
/// 所以 Acrylic 的主题跟随走「先设窗口 immersive dark mode，再换背景」的组合（见下）。
#[tauri::command]
fn set_material_theme(
    window: WebviewWindow,
    dark: bool,
    radius: Option<f64>,
    state: tauri::State<'_, ShellState>,
) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    if let Some(radius) = radius.filter(|r| (0.0..=128.0).contains(r)) {
        if state.material.lock().map(|m| *m).unwrap_or(None) == Some("vibrancy") {
            // 只在圆角变化时重建材质，避免按窗口尺寸事件重复叠加 NSVisualEffectView。
            let view = window.clone();
            window.run_on_main_thread(move || {
                let state = view.state::<ShellState>();
                let Ok(mut current) = state.mac_radius.lock() else { return };
                let previous = current.unwrap_or_else(initial_mac_radius);
                if previous != radius {
                    if let Err(e) = window_vibrancy::clear_vibrancy(&view) {
                        shell_log(view.app_handle(), &format!("移除旧材质失败：{e}"));
                        return;
                    }
                    if let Err(e) = apply_mac_material(&view, radius) {
                        let _ = apply_mac_material(&view, previous);
                        shell_log(view.app_handle(), &format!("同步材质圆角失败：{e}"));
                        return;
                    }
                    *current = Some(radius);
                }
                if smoke_enabled() || previous != radius {
                    shell_log(view.app_handle(), &format!("macOS vibrancy radius={radius}pt"));
                }
            }).map_err(|e| e.to_string())?;
        }
    }
    #[cfg(not(target_os = "macos"))]
    let _ = radius;
    #[cfg(windows)]
    {
        let material = state.material.lock().map(|m| *m).unwrap_or(None);
        // blur / 品牌浅底不参与（否则会把用户选的材质覆盖掉）
        match material {
            Some("mica") => {
                let _ = window_vibrancy::apply_mica(&window, Some(dark));
            }
            Some("acrylic") => {
                // ⚠️ window-vibrancy 0.8 的 apply_acrylic 第二参是 `Option<(u8,u8,u8,u8)>`（色调），
                // 不是 dark 布尔 —— v4.83 首版在这里写成 Some(dark)，Windows 上直接编译失败（E0308）。
                // 主题跟随的正确做法：
                //   · Win11 22H2+（backdrop 路径）：色调被忽略、材质是系统 Acrylic，明暗由窗口
                //     immersive dark mode 决定 → 先 apply_mica(Some(dark)) 设明暗，再 apply_acrylic 换背景；
                //   · Win10 1809+（SWCA 路径）：apply_mica 返回 Unsupported 不生效，acrylic 的 tint
                //     改用随主题深浅的半透明色（深 24/24/28、浅 246/246/248）。
                let _ = window_vibrancy::apply_mica(&window, Some(dark));
                let tint: (u8, u8, u8, u8) = if dark { (24, 24, 28, 180) } else { (246, 246, 248, 180) };
                let _ = window_vibrancy::apply_acrylic(&window, Some(tint));
            }
            _ => {}
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (&window, dark, &state);
    }
    Ok(())
}

/// v0.9.0 热更新一期：原生「有新版本」提示。
///
/// 页面（`web/static/update.js`）在后端 `/api/update/check` 返回 `update_available` 后调用；
/// URL 来自已验签的 manifest，这里只做「弹原生窗 + 用系统浏览器打开下载页」，不发任何网络请求。
/// 返回值：`download`（已打开下载页）/ `skip`（稍后；页面记住该版本不再提示）/ `probe`（自测模式）。
///
/// 自测模式 `WAMX_UPDATE_PROBE=1`：不弹窗，只往 stderr 写一行（壳冒烟会把它写进日志），
/// 供 `work/audit/verify_update_shell.py` 做「无更新 / 有新版 / 断网」三态验收。
#[tauri::command]
async fn show_update_dialog(
    app: tauri::AppHandle,
    version: String,
    current: String,
    notes: String,
    url: String,
    mandatory: Option<bool>,
) -> Result<String, String> {
    if !(url.starts_with("https://") || url.starts_with("http://")) {
        return Err("下载地址不合法".into());
    }
    let mandatory = mandatory.unwrap_or(false);
    if std::env::var("WAMX_UPDATE_PROBE").ok().as_deref() == Some("1") {
        eprintln!("[shell] update-probe: show_update_dialog version={version} current={current} mandatory={mandatory} url={url}");
        return Ok("probe".into());
    }

    // 真机/自动化排障：弹窗之前先落一行日志（壳日志里能看到「确实走到弹窗」）
    eprintln!("[shell] update-dialog: version={version} current={current} mandatory={mandatory} url={url}");

    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
    let notes = notes.trim();
    let go = if mandatory {
        // 强制更新（2026-12-13 产品拍板）：只有一个「去下载」按钮，不给「稍后」
        let body = if notes.is_empty() {
            format!("当前版本 v{current}，最新版本 v{version}。\n\n此版本为强制更新：请点击「去下载」安装最新版本后再继续使用。")
        } else {
            format!("当前版本 v{current}，最新版本 v{version}。\n\n{notes}\n\n此版本为强制更新：请点击「去下载」安装最新版本后再继续使用。")
        };
        app.dialog()
            .message(body)
            .title("WAMX 需要更新")
            .kind(MessageDialogKind::Warning)
            .buttons(MessageDialogButtons::OkCustom("去下载".to_string()))
            .blocking_show()
    } else {
        let body = if notes.is_empty() {
            format!("当前版本 v{current}，最新版本 v{version}。\n\n是否前往下载？")
        } else {
            format!("当前版本 v{current}，最新版本 v{version}。\n\n{notes}\n\n是否前往下载？")
        };
        app.dialog()
            .message(body)
            .title("WAMX 有新版本")
            .kind(MessageDialogKind::Info)
            .buttons(MessageDialogButtons::OkCancelCustom("去下载".to_string(), "稍后".to_string()))
            .blocking_show()
    };
    if !go {
        return Ok(if mandatory { "dismissed".into() } else { "skip".into() });
    }
    tauri_plugin_opener::open_url(&url, None::<&str>)
        .map(|_| "download".to_string())
        .map_err(|e| format!("打开下载页失败：{e}"))
}

/// 壳日志（W1 日志桥接的第一步）：窗口模式没有控制台，写 logs/desktop-shell.log。
pub(crate) fn log_shell(data_root: &Path, message: &str) {
    eprintln!("[shell] {message}");
    let dir = data_root.join("logs");
    let _ = fs::create_dir_all(&dir);
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("desktop-shell.log"))
    {
        let _ = writeln!(file, "{} [shell] {message}", timestamp());
    }
}

/// 壳数据根（setup 极早期还没写进 ShellState 时回退到解析结果）。
fn shell_data_root(app: &tauri::AppHandle) -> PathBuf {
    if let Some(state) = app.try_state::<ShellState>() {
        if let Ok(guard) = state.data_root.lock() {
            if let Some(root) = guard.as_ref() {
                return root.clone();
            }
        }
    }
    resolve_data_root()
}

/// 壳日志：控制台 + `<数据根>/logs/desktop-shell.log`。
/// Windows GUI 打包后没有控制台（eprintln 无处可看），关键路径必须走这里。
fn shell_log(app: &tauri::AppHandle, message: &str) {
    log_shell(&shell_data_root(app), message);
}

fn timestamp() -> String {
    // v0.9.5 追加：毫秒精度（退出卡顿/启动耗时要看毫秒级；不引 chrono，避免多一个依赖）。
    let now = std::time::SystemTime::now();
    let dur = now
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    format!("t={}.{:03}", dur.as_secs(), dur.subsec_millis())
}

/// 冒烟验收用：把壳侧状态落盘（verify_desktop_shell.py 断言 glass/材质/导航 URL）。
fn write_smoke_state(data_root: &Path, glass: GlassMode, material: Option<&str>, url: &str) {
    if !smoke_enabled() {
        return;
    }
    let dir = data_root.join("logs");
    let _ = fs::create_dir_all(&dir);
    let state = serde_json::json!({
        "glass": glass.param(),
        "material": material,
        "url": url,
        "page_loaded": PAGE_LOADED.load(Ordering::SeqCst),
        "frame": if url.contains("frame=frameless") { "frameless" } else { "decorated" },
    });
    let _ = fs::write(
        dir.join("shell-smoke.json"),
        serde_json::to_string_pretty(&state).unwrap_or_default(),
    );
}

// Windows: CREATE_NO_WINDOW，避免 sidecar 弹黑框
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct Sidecar {
    child: Child,
    /// v0.9.5 W1：Windows Job Object 句柄（KILL_ON_JOB_CLOSE；壳崩溃时连带结束 sidecar 进程树）。
    #[cfg(windows)]
    job: Option<usize>,
}

impl Drop for Sidecar {
    fn drop(&mut self) {
        #[cfg(windows)]
        close_job(self.job.take());
    }
}

/// v0.9.5 W1（Windows）：创建 Job Object 并把 sidecar 加入；失败返回 None（不影响启动）。
#[cfg(windows)]
fn attach_job_object(child: &Child) -> Option<usize> {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return None;
        }
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let set_ok = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            std::ptr::addr_of!(info).cast(),
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if set_ok == 0 || AssignProcessToJobObject(job, child.as_raw_handle() as HANDLE) == 0 {
            CloseHandle(job);
            return None;
        }
        Some(job as usize)
    }
}

#[cfg(windows)]
fn close_job(job: Option<usize>) {
    if let Some(handle) = job {
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(handle as _);
        }
    }
}

impl Sidecar {
    fn kill_tree(&mut self) {
        let pid = self.child.id();

        #[cfg(unix)]
        {
            // 子进程以 process_group(0) 启动 → 它是进程组组长，杀 -pid 覆盖 ffmpeg 等孙进程
            unsafe {
                libc::kill(-(pid as i32), libc::SIGTERM);
            }
            let deadline = Instant::now() + Duration::from_secs(3);
            while Instant::now() < deadline {
                match self.child.try_wait() {
                    Ok(Some(_)) => return,
                    Ok(None) => std::thread::sleep(Duration::from_millis(100)),
                    Err(_) => break,
                }
            }
            unsafe {
                libc::kill(-(pid as i32), libc::SIGKILL);
            }
            let _ = self.child.kill();
            let _ = self.child.wait();
        }

        #[cfg(windows)]
        {
            // v0.9.5 追加（退出卡顿修复）：Job Object 是内核级清理——关句柄瞬间结束整棵进程树，
            // 不再跑 taskkill（同步等待 100–500ms，且 taskkill 没隐藏控制台会闪黑窗）。
            if self.job.is_some() {
                close_job(self.job.take());
                let deadline = Instant::now() + Duration::from_millis(500);
                while Instant::now() < deadline {
                    match self.child.try_wait() {
                        Ok(Some(_)) | Err(_) => break,
                        Ok(None) => std::thread::sleep(Duration::from_millis(20)),
                    }
                }
                return;
            }
            // 兜底：Job Object 不可用时才 taskkill（隐藏控制台窗口，避免黑窗一闪）
            #[cfg(windows)]
            use std::os::windows::process::CommandExt;
            let ok = Command::new("taskkill")
                .args(["/PID", &pid.to_string(), "/T", "/F"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .map(|s| s.success())
                .unwrap_or(false);
            if !ok {
                let _ = self.child.kill();
            }
            let _ = self.child.wait();
        }
    }
}

#[derive(Default)]
struct ShellState {
    sidecar: Mutex<Option<Sidecar>>,
    /// v0.9.5 W1：应用正在退出（正常关窗/重启）——sidecar 监控线程据此不误报「意外退出」。
    shutting_down: std::sync::atomic::AtomicBool,
    /// v0.9.5 W1：数据根（窗口状态保存用）。
    data_root: Mutex<Option<PathBuf>>,
    /// v4.81：本窗口实际施加的材质（mica/acrylic/blur；None=品牌浅底）。
    /// 页面传主题上来时只对 mica 重设明暗，避免把 acrylic/blur 覆盖成 mica。
    material: Mutex<Option<&'static str>>,
    #[cfg(target_os = "macos")]
    mac_radius: Mutex<Option<f64>>,
    /// v0.9.2：Margin 授权实现（setup 里初始化；页面通过 Tauri 命令访问）。
    licensing: Mutex<Option<std::sync::Arc<dyn licensing::Licensing>>>,
}

struct Launch {
    window: WebviewWindow,
    data_root: PathBuf,
    /// 资源根（web/tools/models；macOS .app 里是 Contents/Resources，只读）
    resource_root: PathBuf,
    port: u16,
    glass: GlassMode,
    material: Option<&'static str>,
    frameless: bool,
}

// ── v0.9.2：Margin 激活码 / 试用期命令（页面通过 Tauri IPC 调用）────────────────
//
// 授权逻辑全在 licensing.rs（Margin 官方 SDK）；这里只做「把阻塞调用丢到后台线程 + 转成 JSON」。
// 启动门禁由页面负责（license_status 决定进主界面还是停在激活页），壳不拦截窗口。

#[derive(serde::Serialize)]
struct LicenseStatusDto {
    /// licensed / trial / unlicensed
    status: &'static str,
    /// trial 时的到期时间（Unix 秒）
    ends_at: Option<u64>,
    seats: Option<u32>,
    offline_until: Option<u64>,
    /// unlicensed 时的原因代码（no_code / invalid_code / revoked / removed / needs_online / trial_ended / unavailable）
    reason: Option<&'static str>,
    detail: Option<String>,
}

#[derive(serde::Serialize)]
struct LicenseMetaDto {
    device_name: String,
    trial_days: u32,
    /// 上次输过的码（预填输入框用）
    last_code: Option<String>,
    /// 启动校验会不会联网（false 时页面立刻显示激活页）
    checks_online: bool,
}

#[derive(serde::Serialize)]
struct LicenseActivateDto {
    ok: bool,
    seats: Option<u32>,
    offline_until: Option<u64>,
    /// 失败代码：invalid_code / revoked / seats_full / rate_limited / unreachable
    failure: Option<&'static str>,
    /// seats_full 时服务端给的设备管理页
    manage_url: Option<String>,
}

fn licensing_impl(app: &tauri::AppHandle) -> Result<std::sync::Arc<dyn licensing::Licensing>, String> {
    let state = app
        .try_state::<ShellState>()
        .ok_or_else(|| "授权模块不可用".to_string())?;
    let guard = state
        .licensing
        .lock()
        .map_err(|_| "授权模块不可用".to_string())?;
    guard
        .clone()
        .ok_or_else(|| "授权模块尚未初始化".to_string())
}

fn status_dto(check: licensing::Check) -> LicenseStatusDto {
    match check {
        licensing::Check::Licensed(info) => LicenseStatusDto {
            status: "licensed",
            ends_at: None,
            seats: Some(info.seats),
            offline_until: Some(info.offline_until),
            reason: None,
            detail: None,
        },
        licensing::Check::Trial { ends_at } => LicenseStatusDto {
            status: "trial",
            ends_at: Some(ends_at),
            seats: None,
            offline_until: None,
            reason: None,
            detail: None,
        },
        licensing::Check::Unlicensed(reason) => LicenseStatusDto {
            status: "unlicensed",
            ends_at: None,
            seats: None,
            offline_until: None,
            reason: Some(reason.code()),
            detail: reason.detail(),
        },
    }
}

#[tauri::command]
async fn license_status(app: tauri::AppHandle) -> Result<LicenseStatusDto, String> {
    let licensing = licensing_impl(&app)?;
    let check = tauri::async_runtime::spawn_blocking(move || licensing.status())
        .await
        .map_err(|e| format!("授权校验失败：{e}"))?;
    Ok(status_dto(check))
}

#[tauri::command]
async fn license_activate(
    app: tauri::AppHandle,
    code: String,
) -> Result<LicenseActivateDto, String> {
    let licensing = licensing_impl(&app)?;
    let masked = licensing::mask_code(&code);
    let result = tauri::async_runtime::spawn_blocking(move || licensing.activate(&code))
        .await
        .map_err(|e| format!("激活失败：{e}"))?;
    match result {
        Ok(info) => {
            let seats = info.seats;
            licensing::log(&format!("激活成功（{seats} 席，码 {masked}）"));
            Ok(LicenseActivateDto {
                ok: true,
                seats: Some(seats),
                offline_until: Some(info.offline_until),
                failure: None,
                manage_url: None,
            })
        }
        Err(failure) => {
            licensing::log(&format!("激活失败（{}，码 {masked}）", failure.code()));
            Ok(LicenseActivateDto {
                ok: false,
                seats: None,
                offline_until: None,
                failure: Some(failure.code()),
                manage_url: failure.manage_url(),
            })
        }
    }
}

/// 打开 Margin 授权相关外链（购买页 / 设备管理页）；只放行 margin.rightkey.studio 的 https 地址。
#[tauri::command]
fn open_license_url(url: String) -> Result<(), String> {
    let parsed = url
        .parse::<tauri::Url>()
        .map_err(|e| format!("地址不合法：{e}"))?;
    if parsed.scheme() != "https" || parsed.host_str() != Some("margin.rightkey.studio") {
        return Err("只能打开 Margin 授权相关地址".into());
    }
    tauri_plugin_opener::open_url(url, None::<&str>).map_err(|e| format!("打开链接失败：{e}"))
}

#[tauri::command]
fn license_meta(app: tauri::AppHandle) -> Result<LicenseMetaDto, String> {
    let licensing = licensing_impl(&app)?;
    Ok(LicenseMetaDto {
        device_name: licensing.device_name(),
        trial_days: licensing.trial_days(),
        last_code: licensing.last_code(),
        checks_online: licensing.checks_online(),
    })
}

/// v0.9.5 W1：错误页「重启应用」——重新拉起当前可执行文件（退出时会走清理链杀 sidecar）。
#[tauri::command]
fn restart_app(app: tauri::AppHandle) {
    shell_log(&app, "用户点击「重启应用」");
    app.restart();
}

/// v0.9.5 追加：错误页「换端口重试」——用户主动换端口（不做自动换端口，避免单实例复用语义变复杂）。
#[tauri::command]
fn restart_app_with_port(app: tauri::AppHandle, port: u16) {
    if !(1024..=65535).contains(&port) {
        shell_log(&app, &format!("换端口重试被拒绝：端口 {port} 不合法"));
        return;
    }
    shell_log(&app, &format!("用户点击「换端口重试」→ {port}"));
    std::env::set_var("WAMX_PORT", port.to_string());
    std::env::remove_var("QCMIX_PORT");
    app.restart();
}

/// v0.9.5 追加：错误页「打开日志文件夹」——打开 `<数据根>/logs`（error-report.json 也在这里）。
#[tauri::command]
fn open_logs_dir(app: tauri::AppHandle) -> Result<String, String> {
    let dir = shell_data_root(&app).join("logs");
    fs::create_dir_all(&dir).map_err(|e| format!("创建日志目录失败：{e}"))?;
    #[cfg(target_os = "macos")]
    let mut cmd = {
        let mut c = Command::new("open");
        c.arg(&dir);
        c
    };
    #[cfg(windows)]
    let mut cmd = {
        let mut c = Command::new("explorer");
        c.arg(&dir);
        c
    };
    #[cfg(all(unix, not(target_os = "macos")))]
    let mut cmd = {
        let mut c = Command::new("xdg-open");
        c.arg(&dir);
        c
    };
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn()
        .map_err(|e| format!("打开日志文件夹失败：{e}"))?;
    shell_log(&app, &format!("打开日志文件夹：{}", dir.display()));
    Ok(dir.display().to_string())
}

/// v0.9.5 追加：错误页「关闭应用」——frameless 窗口没有系统关闭按钮，给一个明确出口。
#[tauri::command]
fn quit_app(app: tauri::AppHandle) {
    shell_log(&app, "用户点击错误页「关闭应用」");
    app.exit(0);
}

/// v0.9.5 追加（应用内自更新）：PowerShell 单引号字符串转义。
fn ps_quote_path(path: &Path) -> String {
    format!("'{}'", path.display().to_string().replace('\'', "''"))
}

/// v0.9.5 追加（应用内自更新）：生成「等退出 → 解压 → 备份替换 → 重启」的 PowerShell helper。
///
/// 为什么用 helper：应用自己不能替换正在运行的 WAMX.exe/server/web；
/// helper 由壳启动（不在 sidecar 的 Job Object 里，应用退出后仍存活），
/// 等 WAMX.exe 退出后做替换，失败则回滚并重启旧版本。
#[allow(dead_code)]
fn build_update_helper_script(install_dir: &Path, zip: &Path, version: &str, updates_dir: &Path) -> String {
    let install = ps_quote_path(install_dir);
    let zip_q = ps_quote_path(zip);
    let updates = ps_quote_path(updates_dir);
    format!(
        r#"$ErrorActionPreference = 'Stop'
$install = {install}
$zip = {zip_q}
$updates = {updates}
$version = '{version}'
$log = Join-Path $updates 'update.log'
function Log($m) {{
  $ts = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
  try {{ Add-Content -LiteralPath $log -Value "$ts $m" -Encoding UTF8 }} catch {{ }}
}}
try {{
  Log "开始更新到 v$version（zip=$zip）"
  # 1) 等应用退出（最多 60 秒）：文件被占用时无法替换
  for ($i = 0; $i -lt 120; $i++) {{
    $p = Get-Process -Name 'WAMX' -ErrorAction SilentlyContinue
    if (-not $p) {{ break }}
    Start-Sleep -Milliseconds 500
  }}
  Log "应用已退出"
  # 2) 解压到 staging 并校验目录结构
  $staging = Join-Path $updates "staging-$version"
  if (Test-Path -LiteralPath $staging) {{ Remove-Item -LiteralPath $staging -Recurse -Force }}
  Expand-Archive -LiteralPath $zip -DestinationPath $staging -Force
  if (-not (Test-Path -LiteralPath (Join-Path $staging 'WAMX.exe'))) {{ throw '更新包缺少 WAMX.exe' }}
  if (-not (Test-Path -LiteralPath (Join-Path $staging 'server'))) {{ throw '更新包缺少 server/' }}
  if (-not (Test-Path -LiteralPath (Join-Path $staging 'web'))) {{ throw '更新包缺少 web/' }}
  Log "解压校验完成"
  # 3) 备份旧程序（server/web 目录 + WAMX.exe）
  $backup = Join-Path $updates 'backup'
  if (Test-Path -LiteralPath $backup) {{ Remove-Item -LiteralPath $backup -Recurse -Force }}
  New-Item -ItemType Directory -Path $backup | Out-Null
  foreach ($name in @('server', 'web')) {{
    $cur = Join-Path $install $name
    if (Test-Path -LiteralPath $cur) {{ Move-Item -LiteralPath $cur -Destination (Join-Path $backup $name) }}
  }}
  $exe = Join-Path $install 'WAMX.exe'
  if (Test-Path -LiteralPath $exe) {{ Copy-Item -LiteralPath $exe -Destination (Join-Path $backup 'WAMX.exe') }}
  # 4) 替换（失败回滚）
  try {{
    foreach ($name in @('server', 'web')) {{
      $src = Join-Path $staging $name
      if (Test-Path -LiteralPath $src) {{ Move-Item -LiteralPath $src -Destination (Join-Path $install $name) }}
    }}
    Copy-Item -LiteralPath (Join-Path $staging 'WAMX.exe') -Destination $exe -Force
    Log "替换完成"
  }} catch {{
    Log "替换失败，回滚：$_"
    foreach ($name in @('server', 'web')) {{
      $cur = Join-Path $install $name
      if (Test-Path -LiteralPath $cur) {{ Remove-Item -LiteralPath $cur -Recurse -Force }}
      $bak = Join-Path $backup $name
      if (Test-Path -LiteralPath $bak) {{ Move-Item -LiteralPath $bak -Destination $cur }}
    }}
    if (Test-Path -LiteralPath (Join-Path $backup 'WAMX.exe')) {{
      Copy-Item -LiteralPath (Join-Path $backup 'WAMX.exe') -Destination $exe -Force
    }}
    Start-Process -FilePath $exe
    throw
  }}
  # 5) 清理并重启
  Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
  Log "更新完成，重新启动应用"
  Start-Process -FilePath $exe
}} catch {{
  Log "更新失败：$_"
  try {{ if (Test-Path -LiteralPath (Join-Path $install 'WAMX.exe')) {{ Start-Process -FilePath (Join-Path $install 'WAMX.exe') }} }} catch {{ }}
  exit 1
}}
"#
    )
}

/// v0.9.5 追加（应用内自更新）：下载完成后调壳应用更新（Windows：启动 PowerShell helper）。
/// 校验：zip 必须位于 `<数据根>/updates/` 下、扩展名 zip、版本号只含数字与点。
#[tauri::command]
async fn apply_update(app: tauri::AppHandle, zip_path: String, version: String) -> Result<(), String> {
    if version.is_empty() || version.len() > 20
        || !version.chars().all(|c| c.is_ascii_digit() || c == '.')
    {
        return Err("版本号不合法".into());
    }
    let data_root = shell_data_root(&app);
    let updates_dir = data_root.join("updates");
    let zip = PathBuf::from(&zip_path);
    let zip_canon = fs::canonicalize(&zip).map_err(|e| format!("更新包不存在：{e}"))?;
    let updates_canon =
        fs::canonicalize(&updates_dir).map_err(|e| format!("更新目录不存在：{e}"))?;
    if !zip_canon.starts_with(&updates_canon) {
        return Err("更新包路径不合法（必须在 updates 目录下）".into());
    }
    if zip_canon.extension().and_then(|e| e.to_str()) != Some("zip") {
        return Err("更新包不是 zip".into());
    }

    #[cfg(windows)]
    {
        let install_dir = std::env::current_exe()
            .map_err(|e| format!("无法定位应用目录：{e}"))?
            .parent()
            .map(|p| p.to_path_buf())
            .ok_or_else(|| "无法定位应用目录".to_string())?;
        let script_path = updates_dir.join(format!("wamx-update-{version}.ps1"));
        let script = build_update_helper_script(&install_dir, &zip_canon, &version, &updates_dir);
        fs::write(&script_path, script).map_err(|e| format!("写入更新脚本失败：{e}"))?;
        let mut cmd = Command::new("powershell");
        cmd.args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
        ])
        .arg(&script_path)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        cmd.spawn().map_err(|e| format!("启动更新程序失败：{e}"))?;
        shell_log(
            &app,
            &format!(
                "应用内更新：已启动更新 helper（v{version}，脚本 {}）",
                script_path.display()
            ),
        );
        Ok(())
    }
    #[cfg(target_os = "macos")]
    {
        // 使用当前已安装包的服务端独立验签并准备更新。收到 READY 后页面才退出。
        tauri::async_runtime::spawn_blocking(move || {
            use std::io::{BufRead, BufReader};
            let resources = app_contents_dir()
                .ok_or_else(|| "请使用已安装的 WAMX.app".to_string())?
                .join("Resources");
            let log = OpenOptions::new().create(true).append(true)
                .open(updates_dir.join("update.log")).map_err(|e| e.to_string())?;
            let mut child = Command::new(resources.join("server/wamx-server"))
                .arg("--mac-update")
                .arg(std::process::id().to_string())
                .arg(version)
                .arg(zip_canon)
                .env("QCMIX_DATA_ROOT", data_root)
                .env("QCMIX_PROJECT_ROOT", resources)
                .env("PYINSTALLER_RESET_ENVIRONMENT", "1")
                .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(log)
                .spawn().map_err(|e| format!("Mac 更新助手启动失败：{e}"))?;
            let pipe = child.stdout.take().ok_or("无法获取更新助手状态")?;
            for line in BufReader::new(pipe).lines() {
                let status = line.map_err(|e| e.to_string())?;
                if status == "READY" {
                    std::thread::spawn(move || { let _ = child.wait(); });
                    return Ok(());
                }
                if let Some(reason) = status.strip_prefix("ERROR ") {
                    let _ = child.wait();
                    return Err(reason.to_string());
                }
            }
            let _ = child.wait();
            Err("更新准备失败，请使用完整安装包".to_string())
        }).await.map_err(|e| e.to_string())?
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        let _ = (data_root, updates_dir, zip_canon);
        Err("当前平台暂不支持应用内更新，请使用下载页".into())
    }
}

fn main() {
    let mut builder = tauri::Builder::default();
    if !skip_single_instance() {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            // 二次启动：把已有窗口拉到前面（不再起第二份 sidecar）
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }));
    }
    let app = builder
        .invoke_handler(tauri::generate_handler![
            set_material_theme,
            show_update_dialog,
            license_status,
            license_activate,
            license_meta,
            open_license_url,
            restart_app,
            restart_app_with_port,
            open_logs_dir,
            quit_app,
            apply_update
        ])
        // v0.9.0 热更新一期：原生提示框 + 打开下载页
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            app.manage(ShellState::default());
            let handle = app.handle().clone();

            // 裸二进制（cargo run）默认也是 Regular；显式设置保证 Dock 图标与前台激活
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Regular);

            // v0.9.5 W1：macOS 应用菜单（编辑菜单让 Cmd+C/V/A 等系统快捷键可用）
            #[cfg(target_os = "macos")]
            if let Err(err) = setup_app_menu(app.handle()) {
                shell_log(app.handle(), &format!("应用菜单安装失败：{err}"));
            }

            let data_root = resolve_data_root();
            let resource_root = resolve_resource_root();
            if let Some(state) = app.try_state::<ShellState>() {
                if let Ok(mut slot) = state.data_root.lock() {
                    *slot = Some(data_root.clone());
                }
            }

            let frameless = frameless_enabled();
            // v4.82：满窗形态——frameless 时窗口尺寸 = 内容尺寸（1366×800 / 最小 1024×700），
            // 不再为留缝放大；页面把 #app 铺满窗口并保留 30 圆角（四角透桌面），标题带在卡片内部。
            let (win_w, win_h) = (1366.0, 800.0);
            let (min_w, min_h) = (1024.0, 700.0);
            // v0.9.5 W1：恢复上次窗口位置/尺寸（数据根 window-state.json；文件损坏则用默认值）
            let saved_window = load_window_state(&data_root);
            let mut builder = WebviewWindowBuilder::new(
                &handle,
                "main",
                WebviewUrl::App("index.html".into()),
            )
            .title(WINDOW_TITLE)
            .inner_size(win_w, win_h)
            .min_inner_size(min_w, min_h);
            if let Some(state) = saved_window {
                builder = builder
                    .position(state.x as f64, state.y as f64)
                    .inner_size(state.w.max(min_w), state.h.max(min_h));
                log_shell(
                    &data_root,
                    &format!(
                        "窗口状态恢复 x={} y={} {:.0}×{:.0} maximized={}",
                        state.x, state.y, state.w, state.h, state.maximized
                    ),
                );
            }
            let window = builder
            // 满窗布局保留透明窗口，允许 #app 圆角以外的像素露出桌面。
            // 默认在 #app 内绘制不透壁纸的底色，只有面板之间做局部叠色。
            .decorations(!frameless)
            .shadow(!frameless)
            .transparent(true)
            .on_page_load(|window, payload| {
                let is_app_url = payload.url().scheme() == "http";
                match payload.event() {
                    tauri::webview::PageLoadEvent::Started => {
                        shell_log(window.app_handle(), &format!("页面开始加载: {}", payload.url()));
                    }
                    tauri::webview::PageLoadEvent::Finished => {
                        if is_app_url {
                            PAGE_LOADED.store(true, Ordering::SeqCst);
                        }
                        shell_log(window.app_handle(), &format!("页面加载完成: {}", payload.url()));
                    }
                }
            })
            .build()?;
            if let Some(state) = saved_window {
                if state.maximized {
                    let _ = window.maximize();
                }
            }

            // v0.9.2：初始化 Margin 授权（读/建系统数据目录下的 license.json、读机器 ID）。
            licensing::set_data_root(data_root.clone());
            let licensing_impl = licensing::backend();
            if let Some(state) = app.try_state::<ShellState>() {
                if let Ok(mut slot) = state.licensing.lock() {
                    *slot = Some(licensing_impl);
                }
            }
            let (glass, material) = setup_glass(&window);
            if let Some(state) = app.try_state::<ShellState>() {
                if let Ok(mut slot) = state.material.lock() {
                    *slot = material;
                }
            }
            // 裸二进制（cargo run / 未打包）启动时窗口可能落在其它应用后面，
            // 显式 show + focus，保证「双击就是前台窗口」（打包版也一致）。
            let _ = window.show();
            let _ = window.set_focus();
            log_shell(
                &data_root,
                &format!(
                    "窗口材质 glass={} material={}；窗口形态 {}",
                    glass.param(),
                    material.unwrap_or("（无，内置工作台背景）"),
                    if frameless {
                        format!("frameless（满窗卡片 {win_w:.0}×{win_h:.0}，标题带在卡片内）")
                    } else {
                        "系统标题栏".to_string()
                    }
                ),
            );

            log_shell(
                &data_root,
                &format!(
                    "数据根 {}；资源根 {}",
                    data_root.display(),
                    resource_root.display()
                ),
            );

            let ctx = Launch {
                window,
                data_root,
                resource_root,
                port: resolve_port(),
                glass,
                material,
                frameless,
            };
            std::thread::spawn(move || launch(ctx));
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                // v0.9.5 追加（退出卡顿修复）：
                // 旧实现直接 app.exit(0)，清理（Windows taskkill + child.wait）跑在 UI 主线程上，
                // 窗口在清理完成前不消失，用户感知「点了关闭卡一下/闪黑窗」。
                // 新实现：阻止默认关闭 → 立刻隐藏窗口（用户视角瞬间关闭）→ 保存状态 → 后台线程杀 sidecar → 退出。
                api.prevent_close();
                let app = window.app_handle().clone();
                let started = Instant::now();
                shell_log(&app, "关闭请求（CloseRequested）：先隐藏窗口，后台清理后退出");
                let _ = window.hide();
                if let Some(state) = app.try_state::<ShellState>() {
                    if let Ok(guard) = state.data_root.lock() {
                        if let Some(root) = guard.as_ref() {
                            save_window_state_from_app(&app, root);
                        }
                    }
                }
                shell_log(
                    &app,
                    &format!(
                        "退出：窗口已隐藏、窗口状态已保存（{}ms）",
                        started.elapsed().as_millis()
                    ),
                );
                std::thread::spawn(move || {
                    let t = Instant::now();
                    shutdown(&app);
                    shell_log(
                        &app,
                        &format!(
                            "退出：sidecar 清理完成（{}ms），退出应用",
                            t.elapsed().as_millis()
                        ),
                    );
                    app.exit(0);
                });
            }
        })
        .build(tauri::generate_context!())
        .expect("WAMX 壳构建失败");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            // v0.9.5 W1：退出前保存窗口位置/尺寸（关窗、菜单退出、smoke 自动退出都会走到这里）
            if let Some(state) = app_handle.try_state::<ShellState>() {
                if let Ok(guard) = state.data_root.lock() {
                    if let Some(root) = guard.as_ref() {
                        save_window_state_from_app(app_handle, root);
                    }
                }
            }
            shutdown(app_handle);
        }
    });
}

fn launch(ctx: Launch) {
    let app = ctx.window.app_handle().clone();
    let data_root = ctx.data_root.clone();

    let mut cmd = match build_sidecar_command(&ctx.resource_root, &ctx.data_root, ctx.port) {
        Ok(cmd) => cmd,
        Err(err) => {
            shell_log(&app, &format!("启动失败：{err}"));
            let mut report = diagnostics::ErrorReport::new(
                "WAMX 启动失败",
                "找不到本地服务程序，无法启动。",
            );
            report.detail = err;
            report.hints = vec![
                "安装包可能不完整：重新安装 WAMX（或重新解压便携版），确认安装目录下有 server/wamx-server".to_string(),
                "企业安全软件可能隔离了 wamx-server.exe：把安装目录加入白名单后重试".to_string(),
                "仍失败：点「打开日志文件夹」，把 logs 目录打包发给我们".to_string(),
            ];
            let report = report.with_logs(&data_root);
            diagnostics::show_error(&ctx.window, &data_root, &report);
            return;
        }
    };

    shell_log(
        &app,
        &format!(
            "启动 sidecar（端口 {}；资源根 {}；数据根 {}）",
            ctx.port,
            ctx.resource_root.display(),
            data_root.display()
        ),
    );
    let child = match cmd.spawn() {
        Ok(child) => child,
        Err(err) => {
            let msg = format!("无法启动本地服务：{err}");
            shell_log(&app, &msg);
            let mut report = diagnostics::ErrorReport::new("WAMX 启动失败", msg.clone());
            report.hints = vec![
                "安装包可能不完整或被杀软隔离：重新安装 / 加入白名单".to_string(),
                "点「打开日志文件夹」把 logs 目录打包发给我们".to_string(),
            ];
            let report = report.with_logs(&data_root);
            diagnostics::show_error(&ctx.window, &data_root, &report);
            return;
        }
    };
    shell_log(&app, &format!("sidecar 已启动 pid={}", child.id()));
    // v0.9.5 W1（Windows）：把 sidecar 放进 Job Object，壳崩溃时系统连带清理进程树
    #[cfg(windows)]
    let sidecar = Sidecar {
        job: attach_job_object(&child),
        child,
    };
    #[cfg(windows)]
    shell_log(&app, if sidecar.job.is_some() {
        "Windows Job Object 已关联"
    } else {
        "Windows Job Object 不可用，将使用备用退出流程"
    });
    #[cfg(not(windows))]
    let sidecar = Sidecar { child };
    if let Some(state) = app.try_state::<ShellState>() {
        if let Ok(mut slot) = state.sidecar.lock() {
            *slot = Some(sidecar);
        }
    }

    if smoke_enabled() {
        let handle = app.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_secs(120));
            eprintln!("[shell] SMOKE: 120 秒内未就绪，退出码 2");
            handle.exit(2);
        });
    }

    // ── 等本地服务就绪：sidecar 一旦退出就立刻给结论（端口被占 exit=2 不再干等 30 秒）──
    let started = Instant::now();
    let deadline = started + HEALTH_TIMEOUT;
    let mut next_log = started + HEALTH_LOG_EVERY;
    let mut passed = false;
    loop {
        if health_ok(ctx.port) {
            passed = true;
            break;
        }
        if let Some(code) = take_sidecar_exit(&app) {
            let code_text = code
                .map(|c| c.to_string())
                .unwrap_or_else(|| "未知".to_string());
            shell_log(
                &app,
                &format!("本地服务启动失败：sidecar 已退出（exit={code_text}），不再等待"),
            );
            let report = diagnostics::startup_error_report(
                &data_root,
                ctx.port,
                code,
                HEALTH_TIMEOUT.as_secs(),
                false,
            );
            diagnostics::show_error(&ctx.window, &data_root, &report);
            return;
        }
        if Instant::now() >= deadline {
            break;
        }
        if Instant::now() >= next_log {
            let elapsed = started.elapsed().as_secs();
            shell_log(
                &app,
                &format!("健康检查等待中（已 {elapsed}s，端口 {} 尚未返回 200）", ctx.port),
            );
            next_log = Instant::now() + HEALTH_LOG_EVERY;
        }
        std::thread::sleep(HEALTH_POLL);
    }
    if !passed {
        shell_log(
            &app,
            &format!(
                "本地服务 {} 秒内未就绪（端口 {}），结束 sidecar 并显示错误页",
                HEALTH_TIMEOUT.as_secs(),
                ctx.port
            ),
        );
        shutdown(&app);
        let report = diagnostics::startup_error_report(
            &data_root,
            ctx.port,
            None,
            HEALTH_TIMEOUT.as_secs(),
            true,
        );
        diagnostics::show_error(&ctx.window, &data_root, &report);
        return;
    }
    shell_log(
        &app,
        &format!(
            "健康检查通过（端口 {}，耗时 {:.1}s）",
            ctx.port,
            started.elapsed().as_secs_f64()
        ),
    );

    // v0.9.5：服务就绪后才启动崩溃监控——启动期失败由上面的阻塞式错误页处理，避免双份错误页。
    if !smoke_enabled() {
        spawn_sidecar_watch(app.clone());
    }

    // 各版本共用本地端口，升级后避开 WebView 已缓存的旧首页。
    let url = format!(
        "http://127.0.0.1:{}/?shell=tauri&glass={}{}{}&v={}",
        ctx.port,
        ctx.glass.param(),
        if ctx.frameless { "&frame=frameless" } else { "" },
        if smoke_enabled() { "&probe=1" } else { "" },
        env!("CARGO_PKG_VERSION")
    );
    // Tauri v2 没有「页面加载失败」回调：导航后看 PAGE_LOADED，失败就重载（最多 3 次）。
    for attempt in 1..=3 {
        PAGE_LOADED.store(false, Ordering::SeqCst);
        match url.parse::<tauri::Url>() {
            Ok(parsed) => {
                log_shell(&ctx.data_root, &format!("加载界面 {url}（第 {attempt} 次）"));
                if let Err(err) = ctx.window.navigate(parsed) {
                    log_shell(&ctx.data_root, &format!("导航失败：{err}"));
                }
            }
            Err(err) => {
                log_shell(&ctx.data_root, &format!("URL 解析失败：{err}"));
                let mut report = diagnostics::ErrorReport::new(
                    "WAMX 界面地址无效",
                    format!("无法把窗口导航到本地界面：{url}"),
                );
                report.detail = format!("{err}");
                let report = report.with_logs(&data_root);
                diagnostics::show_error(&ctx.window, &data_root, &report);
                return;
            }
        }
        if wait_page_loaded(Duration::from_secs(8)) {
            log_shell(&ctx.data_root, &format!("页面导航完成：{url}"));
            if close_probe_enabled() {
                // 自测：像用户点关闭一样触发关窗，走完整退出链路（验收退出耗时用）
                std::thread::sleep(Duration::from_millis(600));
                log_shell(&ctx.data_root, "CLOSE-PROBE: 触发关窗（模拟用户点关闭）");
                let _ = ctx.window.close();
                return;
            }
            // v4.80：冒烟时读窗口标题——页面 frame.js 在 ?probe=1 下用 setTitle 回报 IPC 是否可用
            if smoke_enabled() {
                std::thread::sleep(Duration::from_millis(1600));
                let title = ctx.window.title().unwrap_or_default();
                log_shell(&ctx.data_root, &format!("IPC 探针窗口标题：{title}"));
            }
            write_smoke_state(&ctx.data_root, ctx.glass, ctx.material, &url);
            if smoke_enabled() {
                eprintln!("[shell] SMOKE: 页面就绪，1.5s 后自动退出（验证 sidecar 清理）");
                std::thread::sleep(Duration::from_millis(1500));
                app.exit(0);
            }
            return;
        }
        log_shell(&ctx.data_root, &format!("第 {attempt} 次加载未完成，准备重载"));
    }
    write_smoke_state(&ctx.data_root, ctx.glass, ctx.material, &url);
    {
        let mut report = diagnostics::ErrorReport::new(
            "WAMX 界面加载失败",
            format!("界面连续 3 次没有加载完成（{url}）。"),
        );
        report.detail = "本地服务可能已退出，或被安全软件拦截了本地回环请求。".to_string();
        report.hints = vec![
            "点「重启应用」再试一次".to_string(),
            "点「打开日志文件夹」，把 logs 目录打包发给我们".to_string(),
            "Windows 安全软件/企业代理可能拦截 127.0.0.1 访问：把 WAMX 加入白名单".to_string(),
        ];
        let report = report.with_logs(&data_root);
        diagnostics::show_error(&ctx.window, &data_root, &report);
    }
}

fn wait_page_loaded(timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if PAGE_LOADED.load(Ordering::SeqCst) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    false
}

fn shutdown(app: &tauri::AppHandle) {
    if let Some(state) = app.try_state::<ShellState>() {
        state
            .shutting_down
            .store(true, std::sync::atomic::Ordering::SeqCst);
        if let Ok(mut slot) = state.sidecar.lock() {
            if let Some(mut sidecar) = slot.take() {
                let killed_at = Instant::now();
                shell_log(app, &format!("结束 sidecar pid={}", sidecar.child.id()));
                sidecar.kill_tree();
                shell_log(
                    app,
                    &format!(
                        "结束 sidecar 完成（{}ms）",
                        killed_at.elapsed().as_millis()
                    ),
                );
            }
        }
    }
}

// ---------------- sidecar 定位与启动 ----------------

fn build_sidecar_command(resource_root: &Path, data_root: &Path, port: u16) -> Result<Command, String> {
    let mut cmd = if let Ok(raw) = std::env::var("WAMX_SIDECAR_BIN") {
        let path = PathBuf::from(raw);
        if path.is_file() {
            Command::new(path)
        } else {
            return Err(format!(
                "WAMX_SIDECAR_BIN 指向的文件不存在：{}",
                path.display()
            ));
        }
    } else if let Some(exe) = sidecar_exe(resource_root) {
        log_shell(data_root, &format!("使用 sidecar：{}", exe.display()));
        Command::new(exe)
    } else if let Some((python, root)) = dev_python() {
        log_shell(
            data_root,
            &format!(
                "开发模式：{} -m qcmix.serve（cwd={}）",
                python.display(),
                root.display()
            ),
        );
        let mut dev = Command::new(python);
        dev.args(["-m", "qcmix.serve"]).current_dir(&root);
        dev
    } else {
        return Err(format!(
            "找不到本地服务程序（{} 下没有 server/wamx-server，也没有可用的 .venv Python 后端）。",
            data_root.display()
        ));
    };

    cmd.env("WAMX_SIDECAR", "1")
        .env("QCMIX_PORT", port.to_string())
        .env("QCMIX_PROJECT_ROOT", resource_root)
        .env("QCMIX_DATA_ROOT", data_root)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null());

    // sidecar 的 stdout/stderr 追加到 logs/desktop-sidecar.log（serve.py 自己还会写 wamx-*.log）
    let _ = std::fs::create_dir_all(data_root.join("logs"));
    match OpenOptions::new()
        .create(true)
        .append(true)
        .open(data_root.join("logs").join("desktop-sidecar.log"))
    {
        Ok(log) => {
            if let Ok(err) = log.try_clone() {
                cmd.stdout(Stdio::from(log)).stderr(Stdio::from(err));
            } else {
                cmd.stdout(Stdio::null()).stderr(Stdio::null());
            }
        }
        Err(_) => {
            cmd.stdout(Stdio::null()).stderr(Stdio::null());
        }
    }

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    Ok(cmd)
}

fn sidecar_exe(resource_root: &Path) -> Option<PathBuf> {
    let name = if cfg!(windows) {
        "wamx-server.exe"
    } else {
        "wamx-server"
    };
    for base in [resource_root.join("server"), resource_root.join("bin")] {
        let candidate = base.join(name);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

/// 开发模式：从 cargo target 目录往上找到仓库根，用仓库 `.venv` 里的 Python 起后端。
fn dev_python() -> Option<(PathBuf, PathBuf)> {
    let root = match std::env::var("WAMX_DEV_ROOT") {
        Ok(v) => PathBuf::from(v),
        Err(_) => repo_root()?,
    };
    if !root.join("backend").join("qcmix").join("serve.py").is_file() {
        return None;
    }
    let python = match std::env::var("WAMX_DEV_PYTHON") {
        Ok(v) => PathBuf::from(v),
        Err(_) => {
            if cfg!(windows) {
                root.join(".venv").join("Scripts").join("python.exe")
            } else {
                root.join(".venv").join("bin").join("python")
            }
        }
    };
    if python.is_file() {
        Some((python, root))
    } else {
        None
    }
}

fn repo_root() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let mut dir = exe.parent()?.to_path_buf();
    // Windows 便携包可能位于构建套件下方，必须优先使用包内的服务、页面和模型。
    #[cfg(windows)]
    if sidecar_exe(&dir).is_some() {
        return None;
    }
    for _ in 0..8 {
        if dir.join("backend").join("qcmix").join("serve.py").is_file() {
            return Some(dir);
        }
        if !dir.pop() {
            break;
        }
    }
    None
}

/// macOS .app 结构检测：exe 在 <...>/WAMX.app/Contents/MacOS/ 时返回 Contents 目录。
#[cfg(target_os = "macos")]
fn app_contents_dir() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    if dir.file_name()? != "MacOS" {
        return None;
    }
    let contents = dir.parent()?;
    if contents.file_name()? != "Contents" {
        return None;
    }
    Some(contents.to_path_buf())
}

/// 数据根（v0.9.5）：library/output/logs 等**可写数据**所在目录。
/// 环境变量 > macOS .app（用户资源库）> 开发仓库根 > exe 同级（Windows 打包态）。
fn resolve_data_root() -> PathBuf {
    if let Ok(raw) = std::env::var("WAMX_DATA_ROOT") {
        return PathBuf::from(raw);
    }
    // .app 判定必须优先于 repo_root()：dist 目录可能就在仓库里，
    // 否则会误把仓库根当数据根（真机装到别处才暴露）。
    #[cfg(target_os = "macos")]
    {
        if app_contents_dir().is_some() {
            if let Some(home) = std::env::var_os("HOME") {
                return PathBuf::from(home)
                    .join("Library")
                    .join("Application Support")
                    .join("WAMX");
            }
        }
    }
    if let Some(root) = repo_root() {
        return root;
    }
    let exe = match std::env::current_exe() {
        Ok(p) => p,
        Err(_) => return PathBuf::from("."),
    };
    exe.parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."))
}

/// 资源根（v0.9.5）：web/tools/models 所在目录（只读）。
/// 环境变量 > macOS .app（Contents/Resources）> 开发仓库根 > exe 同级。
fn resolve_resource_root() -> PathBuf {
    if let Ok(raw) = std::env::var("WAMX_RESOURCE_ROOT") {
        return PathBuf::from(raw);
    }
    #[cfg(target_os = "macos")]
    {
        if let Some(contents) = app_contents_dir() {
            let res = contents.join("Resources");
            if res.is_dir() {
                return res;
            }
        }
    }
    if let Some(root) = repo_root() {
        return root;
    }
    let exe = match std::env::current_exe() {
        Ok(p) => p,
        Err(_) => return PathBuf::from("."),
    };
    exe.parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."))
}

/// v0.9.5 W1：窗口位置/尺寸记忆（数据根 window-state.json）。
#[derive(serde::Serialize, serde::Deserialize, Clone, Copy, Debug)]
struct WindowState {
    x: i32,
    y: i32,
    w: f64,
    h: f64,
    maximized: bool,
}

fn window_state_path(data_root: &Path) -> PathBuf {
    data_root.join("window-state.json")
}

fn load_window_state(data_root: &Path) -> Option<WindowState> {
    let text = std::fs::read_to_string(window_state_path(data_root)).ok()?;
    serde_json::from_str(&text).ok()
}

fn save_window_state_from_app(app: &tauri::AppHandle, data_root: &Path) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let (Ok(pos), Ok(size)) = (window.outer_position(), window.inner_size()) else {
        return;
    };
    // 注意：outer_position/inner_size 是**物理像素**，而恢复时 position/inner_size 用**逻辑坐标**，
    // 必须除以 scale_factor（Retina 2x 时否则窗口会被放大一倍）。
    let scale = window.scale_factor().unwrap_or(1.0).max(0.1);
    let maximized = window.is_maximized().unwrap_or(false);
    let state = WindowState {
        x: (pos.x as f64 / scale).round() as i32,
        y: (pos.y as f64 / scale).round() as i32,
        w: (size.width as f64 / scale).round(),
        h: (size.height as f64 / scale).round(),
        maximized,
    };
    if let Ok(text) = serde_json::to_string_pretty(&state) {
        let _ = std::fs::create_dir_all(data_root);
        if std::fs::write(window_state_path(data_root), text).is_ok() {
            log_shell(
                data_root,
                &format!(
                    "窗口状态已保存 x={} y={} {:.0}×{:.0} maximized={}",
                    state.x, state.y, state.w, state.h, state.maximized
                ),
            );
        }
    }
}

/// v0.9.5 W1：macOS 应用菜单（WAMX / 编辑 / 窗口）。
/// Windows 不加菜单栏：frameless 满窗卡片会多出一行系统菜单，破坏布局（快捷键由 WebView/页面处理）。
#[cfg(target_os = "macos")]
fn setup_app_menu(app: &tauri::AppHandle) -> tauri::Result<()> {
    use tauri::menu::{MenuBuilder, PredefinedMenuItem, SubmenuBuilder};
    let app_menu = SubmenuBuilder::new(app, "WAMX")
        .item(&PredefinedMenuItem::about(app, Some("关于 WAMX"), None)?)
        .separator()
        .item(&PredefinedMenuItem::hide(app, None)?)
        .item(&PredefinedMenuItem::hide_others(app, None)?)
        .separator()
        .item(&PredefinedMenuItem::quit(app, None)?)
        .build()?;
    let edit_menu = SubmenuBuilder::new(app, "编辑")
        .item(&PredefinedMenuItem::undo(app, None)?)
        .item(&PredefinedMenuItem::redo(app, None)?)
        .separator()
        .item(&PredefinedMenuItem::cut(app, None)?)
        .item(&PredefinedMenuItem::copy(app, None)?)
        .item(&PredefinedMenuItem::paste(app, None)?)
        .item(&PredefinedMenuItem::select_all(app, None)?)
        .build()?;
    let window_menu = SubmenuBuilder::new(app, "窗口")
        .item(&PredefinedMenuItem::minimize(app, None)?)
        .item(&PredefinedMenuItem::fullscreen(app, None)?)
        .build()?;
    let menu = MenuBuilder::new(app)
        .item(&app_menu)
        .item(&edit_menu)
        .item(&window_menu)
        .build()?;
    app.set_menu(menu)?;
    log_shell(&resolve_data_root(), "应用菜单已安装（WAMX/编辑/窗口）");
    Ok(())
}

fn resolve_port() -> u16 {
    for key in ["WAMX_PORT", "QCMIX_PORT"] {
        if let Ok(raw) = std::env::var(key) {
            if let Ok(port) = raw.trim().parse::<u16>() {
                return port;
            }
        }
    }
    DEFAULT_PORT
}

// ---------------- 健康检查 / 界面导航 / 错误页 ----------------

fn health_ok(port: u16) -> bool {
    let addr: SocketAddr = match format!("127.0.0.1:{port}").parse() {
        Ok(addr) => addr,
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_millis(400)) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1000)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(1000)));
    if stream
        .write_all(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut buf = [0u8; 32];
    match stream.read(&mut buf) {
        Ok(n) if n >= 12 => buf.starts_with(b"HTTP/1.1 200"),
        _ => false,
    }
}

/// v0.9.5 W1：监控 sidecar 子进程；意外退出（非正常关窗/重启）→ 窗口显示错误页。
/// 启动期（健康检查阶段）看 sidecar 是否已退出：Some(退出码) 表示已退出（None=还在跑）。
fn take_sidecar_exit(app: &tauri::AppHandle) -> Option<Option<i32>> {
    let state = app.try_state::<ShellState>()?;
    let mut slot = state.sidecar.lock().ok()?;
    let sidecar = slot.as_mut()?;
    match sidecar.child.try_wait() {
        Ok(Some(status)) => {
            let code = status.code();
            *slot = None;
            Some(code)
        }
        _ => None,
    }
}

/// v0.9.5 W1：监控 sidecar 子进程；意外退出（非正常关窗/重启）→ 窗口显示错误页。
/// v0.9.5 追加：错误页带日志尾部 + 指引，并落 logs/error-report.json。
fn spawn_sidecar_watch(app: tauri::AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(1));
        let Some(state) = app.try_state::<ShellState>() else {
            return;
        };
        if state
            .shutting_down
            .load(std::sync::atomic::Ordering::SeqCst)
        {
            return;
        }
        let mut exited: Option<Option<i32>> = None;
        if let Ok(mut slot) = state.sidecar.lock() {
            match slot.as_mut() {
                None => return, // 已被正常清理
                Some(sidecar) => match sidecar.child.try_wait() {
                    Ok(Some(status)) => {
                        exited = Some(status.code());
                        *slot = None;
                    }
                    Ok(None) => {}
                    Err(err) => {
                        shell_log(&app, &format!("监控本地服务失败：{err}"));
                    }
                },
            }
        }
        if let Some(code) = exited {
            let data_root = shell_data_root(&app);
            let message = format!(
                "本地服务意外退出（exit={}）。应用需要重启后才能继续使用。",
                code.unwrap_or(-1)
            );
            shell_log(&app, &format!("{message}（显示错误页）"));
            let mut report = diagnostics::ErrorReport::new("WAMX 本地服务已停止", message);
            report.detail = format!(
                "端口 {}；数据根 {}；进程退出码 {}",
                resolve_port(),
                data_root.display(),
                code.map(|c| c.to_string())
                    .unwrap_or_else(|| "未知".to_string())
            );
            report.hints = vec![
                "点「重启应用」重新拉起本地服务（已产出的成片记录都会保留）".to_string(),
                "反复出现：点「打开日志文件夹」，把 logs 目录（含 error-report.json）打包发给我们"
                    .to_string(),
                "Windows 安全软件可能拦截/结束了 wamx-server.exe：把安装目录加入白名单后重试"
                    .to_string(),
            ];
            let report = report.with_logs(&data_root);
            if let Some(window) = app.get_webview_window("main") {
                diagnostics::show_error(&window, &data_root, &report);
            }
            return;
        }
    });
}

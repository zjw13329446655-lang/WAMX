//! Each attempt uses a fresh directory on the application volume. The only
//! entries the updater ever switches are the three shipped program entries.
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::Duration;

const PARTS: [&str; 3] = ["server", "web", "WAMX.exe"];

fn move_part(from: &Path, to: &Path) -> io::Result<()> {
    // The child job can take a moment to release DLLs after the shell exits.
    for attempt in 0..=30 {
        match fs::rename(from, to) {
            Err(e) if attempt < 30 && matches!(e.raw_os_error(), Some(5 | 32 | 33)) => {
                std::thread::sleep(Duration::from_millis(200));
            }
            result => return result,
        }
    }
    unreachable!()
}

fn swap_and_start<T>(
    root: &Path,
    session: &Path,
    start: impl FnOnce() -> io::Result<T>,
) -> io::Result<T> {
    let staged = session.join("new");
    let backup = session.join("backup");
    fs::create_dir(&backup)?;
    let mut saved = Vec::new();
    let mut placed = Vec::new();
    let result = (|| {
        for name in PARTS {
            move_part(&root.join(name), &backup.join(name))?;
            saved.push(name);
        }
        for name in PARTS {
            move_part(&staged.join(name), &root.join(name))?;
            placed.push(name);
        }
        start()
    })();
    if let Err(ref cause) = result {
        // A partial backup must be undone too. Never delete a user's files to
        // make room. Continue recovering other entries if one remains locked.
        let mut errors = Vec::new();
        for name in placed.into_iter().rev() {
            if let Err(e) = move_part(&root.join(name), &staged.join(name)) {
                errors.push(format!("{name}: {e}"));
            }
        }
        for name in saved.into_iter().rev() {
            let dst = root.join(name);
            if dst.exists() {
                errors.push(format!("{name} still in use"));
            } else if let Err(e) = move_part(&backup.join(name), &dst) {
                errors.push(format!("{name}: {e}"));
            }
        }
        if !errors.is_empty() {
            return Err(io::Error::other(format!("{cause}, rollback incomplete {errors:?}")));
        }
    }
    result
}

fn session_path(root: &Path, name: &str) -> io::Result<PathBuf> {
    if !name.strip_prefix(".wamx-update-").is_some_and(|v|
        !v.is_empty() && v.bytes().all(|b| b.is_ascii_digit() || b == b'-')) {
        return Err(io::Error::other("invalid update session"));
    }
    Ok(root.join(name))
}

#[cfg(windows)]
pub use native::{apply, finish, confirm_startup};

#[cfg(windows)]
mod native {
    use super::*;
    use std::fs::{File, OpenOptions};
    use std::io::Write;
    use std::os::windows::process::CommandExt;
    use std::process::{Child, Command, Stdio};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::{Instant, SystemTime, UNIX_EPOCH};
    use windows_sys::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
    use windows_sys::Win32::System::Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE};

    const HELPER: &str = "wamx-updater.exe";
    const CONFIRM: &str = "WAMX_CONFIRM_UPDATE";
    static ACTIVE: AtomicBool = AtomicBool::new(false);

    fn log_file(data: &Path) -> io::Result<File> {
        OpenOptions::new().append(true).create(true).open(data.join("updates/update.log"))
    }

    fn note(log: &mut File, message: &str) {
        let _ = writeln!(log, "{} [windows] {message}", crate::timestamp());
    }

    fn isolated(program: &Path, log: &File) -> io::Result<Command> {
        let mut cmd = Command::new(program);
        cmd.creation_flags(crate::CREATE_NO_WINDOW)
            .stdin(Stdio::null()).stdout(log.try_clone()?).stderr(log.try_clone()?);
        Ok(cmd)
    }

    fn wait_for(child: &mut Child, marker: Option<&Path>, seconds: u64) -> io::Result<()> {
        let deadline = Instant::now() + Duration::from_secs(seconds);
        loop {
            if let Some(status) = child.try_wait()? {
                if marker.is_none() && status.success() { return Ok(()); }
                return Err(io::Error::other(format!("更新进程提前结束（{status}）")));
            }
            if marker.is_some_and(Path::is_file) { return Ok(()); }
            if Instant::now() >= deadline {
                return Err(io::Error::new(io::ErrorKind::TimedOut, "等待更新助手超时"));
            }
            std::thread::sleep(Duration::from_millis(80));
        }
    }

    fn prepare(root: &Path, data: &Path, zip: &Path, version: &str, session: &Path, log: &mut File) -> io::Result<()> {
        let mut child = isolated(&root.join("server/wamx-server.exe"), log)?
            .arg("--prepare-windows-update").arg(version).arg(zip).arg(session)
            .env("PYINSTALLER_RESET_ENVIRONMENT", "1")
            .env("QCMIX_PROJECT_ROOT", root).env("QCMIX_DATA_ROOT", data)
            .current_dir(root).spawn()?;
        if let Err(err) = wait_for(&mut child, None, 180) {
            let _ = child.kill();
            let _ = child.wait();
            if let Ok(reason) = fs::read_to_string(session.join("error.txt")) {
                note(log, &format!("{err}: {reason}"));
                return Err(io::Error::other(reason));
            }
            return Err(err);
        }
        let helper = session.join(HELPER);
        fs::copy(std::env::current_exe()?, &helper)?;
        let mut worker = isolated(&helper, log)?
            .arg("--finish-windows-update").arg(std::process::id().to_string())
            .arg(version).arg(data).current_dir(root).spawn()?;
        // A successful spawn alone must never cause the application to quit.
        let ready = wait_for(&mut worker, Some(&session.join("READY")), 20)
            .and_then(|_| fs::write(session.join("COMMIT"), b"1"));
        if let Err(e) = ready {
            let _ = worker.kill();
            let _ = worker.wait();
            return Err(e);
        }
        std::thread::spawn(move || { let _ = worker.wait(); });
        Ok(())
    }

    pub fn apply(data: PathBuf, zip: PathBuf, version: String) -> Result<(), String> {
        if ACTIVE.swap(true, Ordering::SeqCst) {
            return Err("更新正在准备中".into());
        }
        let attempt = || -> io::Result<()> {
            let mut log = log_file(&data)?;
            note(&mut log, &format!("准备更新到 v{version}"));
            let exe = std::env::current_exe()?;
            let root = exe.parent().ok_or_else(|| io::Error::other("无法定位应用目录"))?;
            let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos();
            let session = session_path(root, &format!(".wamx-update-{}-{id}", std::process::id()))?;
            fs::create_dir(&session)?;
            if let Err(e) = prepare(root, &data, &zip, &version, &session, &mut log) {
                note(&mut log, &format!("准备失败，保留当前程序 {e}"));
                let _ = fs::remove_dir_all(&session);
                return Err(e);
            }
            note(&mut log, "助手已就绪，等待主窗口退出");
            Ok(())
        };
        attempt().map_err(|e| {
            ACTIVE.store(false, Ordering::SeqCst);
            format!("{e}。当前版本仍可使用，请重试或下载完整安装包。")
        })
    }

    fn wait_parent(pid: u32, session: &Path) -> io::Result<()> {
        // Open the exact parent before READY, never poll other WAMX processes by name.
        let process = unsafe { OpenProcess(PROCESS_SYNCHRONIZE, 0, pid) };
        if process.is_null() { return Err(io::Error::last_os_error()); }
        let ready = fs::write(session.join("READY"), b"1");
        let exited = ready.is_ok() && unsafe { WaitForSingleObject(process, 60_000) } == WAIT_OBJECT_0;
        unsafe { CloseHandle(process); }
        ready?;
        if !exited || !session.join("COMMIT").is_file() {
            return Err(io::Error::other("主程序没有确认退出，已取消安装"));
        }
        Ok(())
    }

    fn launch(root: &Path, session: &Path, version: &str) -> io::Result<bool> {
        let mut child = Command::new(root.join("WAMX.exe")).current_dir(root)
            .env(CONFIRM, session.file_name().unwrap()).stdin(Stdio::null())
            .stdout(Stdio::null()).stderr(Stdio::null()).spawn()?;
        let deadline = Instant::now() + Duration::from_secs(65);
        while Instant::now() < deadline {
            if let Ok(value) = fs::read_to_string(session.join("STARTED")) {
                if value == version { return Ok(true); }
            }
            match child.try_wait() {
                Ok(Some(status)) => return Err(io::Error::other(format!("新版启动时退出 {status}"))),
                Ok(None) => std::thread::sleep(Duration::from_millis(200)),
                Err(_) => break,
            }
        }
        // A slow but live process may already be serving user requests. Never
        // replace files underneath it or delete the only backup.
        Ok(false)
    }

    pub fn finish() -> io::Result<()> {
        let mut args = std::env::args_os().skip(2);
        let pid: u32 = args.next().and_then(|x| x.to_str()?.parse().ok())
            .ok_or_else(|| io::Error::other("invalid parent"))?;
        let version = args.next().and_then(|x| x.into_string().ok())
            .ok_or_else(|| io::Error::other("invalid version"))?;
        let data = args.next().map(PathBuf::from).ok_or_else(|| io::Error::other("no data root"))?;
        let exe = std::env::current_exe()?;
        let session = exe.parent().ok_or_else(|| io::Error::other("missing session"))?;
        let root = session.parent().ok_or_else(|| io::Error::other("missing root"))?;
        let name = session.file_name().and_then(|v| v.to_str()).unwrap_or_default();
        if session_path(root, name)?.join(HELPER) != exe || !name.starts_with(&format!(".wamx-update-{pid}-")) {
            return Err(io::Error::other("unexpected helper path"));
        }
        let mut log = log_file(&data)?;
        let build: serde_json::Value = serde_json::from_slice(&fs::read(session.join("new/server/BUILD-INFO.json"))?)?;
        if build["version"].as_str() != Some(&version) || build["build_platform"] != "windows-amd64"
            || !session.join("new/WAMX.exe").is_file() || !session.join("new/server/wamx-server.exe").is_file()
            || !session.join("new/web/index.html").is_file() {
            return Err(io::Error::other("暂存版本或程序结构异常"));
        }
        wait_parent(pid, session)?;
        note(&mut log, &format!("主程序已退出，开始安装 v{version}"));
        match swap_and_start(root, session, || launch(root, session, &version)) {
            Ok(true) => {
                note(&mut log, &format!("更新完成，已确认 v{version} 服务和页面就绪"));
                fs::remove_dir_all(session.join("backup"))?;
                fs::write(session.join("DONE"), b"1")?;
            }
            Ok(false) => note(&mut log, &format!("新版启动尚未确认，保留备份 {}", session.display())),
            Err(e) => {
                note(&mut log, &format!("更新失败 {e}，备份位置 {}", session.display()));
                let backup = session.join("backup");
                if !PARTS.iter().any(|name| backup.join(name).exists()) {
                    note(&mut log, "已恢复原文件，重新启动旧版");
                    Command::new(root.join("WAMX.exe")).current_dir(root).spawn()?;
                }
                return Err(e);
            }
        }
        Ok(())
    }

    pub fn confirm_startup() {
        let Ok(name) = std::env::var(CONFIRM) else {return};
        let Ok(exe) = std::env::current_exe() else {return};
        let Some(root) = exe.parent() else {return};
        let Ok(session) = session_path(root, &name) else {return};
        if !session.join("COMMIT").is_file() || !session.join(HELPER).is_file() {return;}
        if fs::write(session.join("STARTED"), env!("CARGO_PKG_VERSION")).is_err() {return;}
        std::thread::spawn(move || {
            for _ in 0..100 {
                if session.join("DONE").is_file() && fs::remove_file(session.join(HELPER)).is_ok() {
                    for part in ["READY","COMMIT","STARTED","DONE"] {
                        let _ = fs::remove_file(session.join(part));
                    }
                    let _ = fs::remove_dir(session.join("new"));
                    let _ = fs::remove_dir(session);
                    return;
                }
                std::thread::sleep(Duration::from_millis(200));
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn scoped_sessions() {
        let root = Path::new("WAMX");
        assert!(session_path(root, ".wamx-update-15-42").is_ok());
        for path in ["", ".wamx-update-../library", ".wamx-update-3\\..", "output"] {
            assert!(session_path(root, path).is_err());
        }
    }

    #[test]
    fn program_only_transaction() {
        for case in ["success", "backup", "replace", "restart"] {
            let root = std::env::temp_dir().join(format!("WAMX 中文 路径-{}-{}", std::process::id(),
                SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
            let session = root.join(".wamx-update-1");
            let staged = session.join("new");
            fs::create_dir_all(&staged).unwrap();
            for part in PARTS {
                fs::write(root.join(part), "old").unwrap();
                fs::write(staged.join(part), "new").unwrap();
            }
            for entry in ["library", "output", "models", "tools"] {
                fs::write(root.join(entry), "unchanged").unwrap();
            }
            if case == "backup" {fs::remove_file(root.join("web")).unwrap();}
            if case == "replace" {fs::remove_file(staged.join("WAMX.exe")).unwrap();}
            let result = swap_and_start(&root, &session, || {
                if case == "restart" {Err(io::Error::other("test start failure"))} else {Ok(())}
            });
            assert_eq!(result.is_ok(), case == "success");
            for part in PARTS {
                if case == "backup" && part == "web" {continue;}
                assert_eq!(fs::read_to_string(root.join(part)).unwrap(),
                    if case == "success" {"new"} else {"old"});
            }
            for entry in ["library", "output", "models", "tools"] {
                assert_eq!(fs::read_to_string(root.join(entry)).unwrap(), "unchanged");
            }
            fs::remove_dir_all(root).unwrap();
        }
    }
}

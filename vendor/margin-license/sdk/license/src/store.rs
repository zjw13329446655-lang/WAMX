//! license.json: device ID, code, the last signed `ok` and the last trial answer.

use std::fs;
use std::io;
use std::path::PathBuf;
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

use crate::Signed;

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Stored {
    pub device_id: String,
    /// The active code; None when not activated.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub code: Option<String>,
    /// The last code entered, kept after a "no" to prefill the form.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_code: Option<String>,
    /// The last signed `ok`, byte for byte as the server sent it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_ok: Option<Signed>,
    /// The last signed answer that carried a trial end, kept to answer
    /// offline during the trial.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_trial: Option<Signed>,
}

pub(crate) struct Store {
    path: PathBuf,
    lock: Mutex<()>,
}

impl Store {
    /// Opens (creating) the folder and gives the machine a device ID.
    pub(crate) fn open(dir: PathBuf) -> io::Result<Self> {
        fs::create_dir_all(&dir)?;
        let store = Self {
            path: dir.join("license.json"),
            lock: Mutex::new(()),
        };
        if store.read().device_id.is_empty() {
            store.update(|_| {})?;
        }
        Ok(store)
    }

    fn read(&self) -> Stored {
        fs::read(&self.path)
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default()
    }

    pub(crate) fn load(&self) -> Stored {
        let _guard = self.lock.lock().unwrap_or_else(|e| e.into_inner());
        self.read()
    }

    /// Read-modify-write, saved through a temp file so a crash never leaves
    /// half a file.
    pub(crate) fn update(&self, f: impl FnOnce(&mut Stored)) -> io::Result<()> {
        let _guard = self.lock.lock().unwrap_or_else(|e| e.into_inner());
        let mut s = self.read();
        if s.device_id.is_empty() {
            s.device_id = uuid::Uuid::new_v4().to_string();
        }
        f(&mut s);
        let tmp = self.path.with_extension("json.tmp");
        fs::write(
            &tmp,
            serde_json::to_vec_pretty(&s).map_err(io::Error::other)?,
        )?;
        fs::rename(tmp, &self.path)
    }
}

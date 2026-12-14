import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from qcmix import db, library, tasks
db_existed = db.DB_PATH.is_file()
pending = db_existed and db.schema_version() < db.SCHEMA_VERSION
backup = db.backup_if_due(force=pending) if db_existed else None
db.init_db(); library.migrate(); db.set_schema_version()
print("schema_version:", db.schema_version(), "backup:", backup, flush=True)
import uvicorn
from qcmix.api import app
uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("QCMIX_PORT", "8799")), log_level="warning")

-- v5 (771c8a4)
CREATE TABLE IF NOT EXISTS folders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  parent_id INTEGER,
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS media(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  folder_id INTEGER,
  name TEXT NOT NULL,
  abs_path TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL DEFAULT 'video',
  parent_id INTEGER,
  tc_start REAL,
  tc_end REAL,
  duration REAL,
  width INTEGER,
  height INTEGER,
  fps REAL,
  has_audio INTEGER,
  size_bytes INTEGER,
  ratio TEXT DEFAULT '',
  rating INTEGER DEFAULT 0,
  note TEXT DEFAULT '',
  thumb TEXT,
  status TEXT DEFAULT 'ok',
  split_status TEXT DEFAULT 'idle',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tags(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  color TEXT DEFAULT '#3b82f6',
  sort_order INTEGER NOT NULL DEFAULT 0,
  scope TEXT NOT NULL DEFAULT 'media',
  UNIQUE(scope, name)
);
CREATE TABLE IF NOT EXISTS media_tags(
  media_id INTEGER NOT NULL,
  tag_id INTEGER NOT NULL,
  PRIMARY KEY(media_id, tag_id)
);
CREATE TABLE IF NOT EXISTS scan_roots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dir TEXT NOT NULL UNIQUE,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS frameworks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS slots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  framework_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  position INTEGER NOT NULL,
  auto_rule TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS candidates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slot_id INTEGER NOT NULL,
  media_id INTEGER NOT NULL,
  letter TEXT NOT NULL,
  position INTEGER NOT NULL,
  trim_in REAL,
  trim_out REAL,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  config TEXT NOT NULL,
  status TEXT DEFAULT 'pending',
  progress REAL DEFAULT 0,
  total INTEGER DEFAULT 0,
  planned INTEGER DEFAULT 0,
  skipped INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  done INTEGER DEFAULT 0,
  log TEXT DEFAULT '',
  output_dir TEXT,
  music TEXT,
  subtitle TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime')),
  finished_at TEXT
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS results(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL,
  index_num INTEGER NOT NULL,
  name TEXT NOT NULL,
  abs_path TEXT NOT NULL,
  duration REAL,
  width INTEGER,
  height INTEGER,
  ratio TEXT,
  framework_id INTEGER,
  segments TEXT,
  cover TEXT DEFAULT '',
  status TEXT DEFAULT 'done',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  path TEXT NOT NULL,
  kind TEXT DEFAULT 'image',
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS music(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  path TEXT NOT NULL UNIQUE,
  duration REAL,
  size_bytes INTEGER,
  sample_rate INTEGER,
  channels INTEGER,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS music_tags(
  music_id INTEGER NOT NULL,
  tag_id INTEGER NOT NULL,
  PRIMARY KEY(music_id, tag_id)
);
CREATE TABLE IF NOT EXISTS music_favorites(
  music_id INTEGER PRIMARY KEY
);

-- v6
CREATE TABLE IF NOT EXISTS result_edits(
  result_id INTEGER PRIMARY KEY,
  payload TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS results_delete_edit AFTER DELETE ON results
BEGIN
  DELETE FROM result_edits WHERE result_id = OLD.id;
END;

-- v7
ALTER TABLE media ADD COLUMN kind_manual INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS media_unresolved ON media(status)
  WHERE status IN ('missing','offline','review');
CREATE TABLE IF NOT EXISTS media_identity(
  media_id INTEGER PRIMARY KEY,
  file_key TEXT NOT NULL,
  snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_file_key ON media_identity(file_key);
CREATE TABLE IF NOT EXISTS media_pending_paths(
  media_id INTEGER PRIMARY KEY,
  target TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pending_path ON media_pending_paths(target);
CREATE TRIGGER IF NOT EXISTS media_delete_identity AFTER DELETE ON media
BEGIN
  DELETE FROM media_identity WHERE media_id = OLD.id;
  DELETE FROM media_pending_paths WHERE media_id = OLD.id;
END;
CREATE TABLE IF NOT EXISTS media_archive(
  media_id INTEGER PRIMARY KEY,
  original_id INTEGER NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);

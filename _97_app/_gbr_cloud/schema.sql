-- Additive cloud coordination; recordings/revisions keep using the existing ledger.
CREATE TABLE IF NOT EXISTS gbr_cloud_projects (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 source_sha256 TEXT NOT NULL,source_asset TEXT NOT NULL,source_json TEXT NOT NULL,
 head_id TEXT,manifest_key TEXT NOT NULL,updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_objects (
 sha256 TEXT PRIMARY KEY,key TEXT NOT NULL,size_bytes INTEGER NOT NULL,mime TEXT NOT NULL,
 verified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_assets (
 id TEXT PRIMARY KEY,generation_id TEXT REFERENCES generations(id),kind TEXT NOT NULL,
 sha256 TEXT NOT NULL REFERENCES gbr_cloud_objects(sha256),metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS gbr_cloud_devices (
 id TEXT PRIMARY KEY,name TEXT NOT NULL,token_sha256 TEXT NOT NULL UNIQUE,
 capabilities_json TEXT NOT NULL DEFAULT '{}',last_seen REAL NOT NULL DEFAULT 0,revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gbr_cloud_pairs (
 code_sha256 TEXT PRIMARY KEY,expires REAL NOT NULL,used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gbr_cloud_dispatch (
 task_id TEXT PRIMARY KEY REFERENCES processing_tasks(id),revision_id TEXT,
 pickup TEXT NOT NULL CHECK(pickup IN ('automatic','manual')),
 allow_low_power INTEGER NOT NULL DEFAULT 0,worker_id TEXT,lease_sha256 TEXT,lease_until REAL,
 request_json TEXT NOT NULL,progress_json TEXT NOT NULL DEFAULT '{}',publishing INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gbr_cloud_settings (
 key TEXT PRIMARY KEY,revision INTEGER NOT NULL DEFAULT 0,value_key TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_guards (ok INTEGER NOT NULL CHECK(ok=1));
CREATE TABLE IF NOT EXISTS gbr_cloud_login_limits (
 id TEXT PRIMARY KEY,window INTEGER NOT NULL,attempts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_accounts (
 username TEXT PRIMARY KEY,password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_account_invites (
 username TEXT PRIMARY KEY,code_sha256 TEXT NOT NULL,expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_member_profiles (
 username TEXT PRIMARY KEY,display_name TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('scoped','studio')),
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),permissions_json TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO gbr_cloud_member_profiles VALUES('alex','Alex','studio',1,'[]',0);
CREATE TABLE IF NOT EXISTS gbr_cloud_member_tracks (
 username TEXT NOT NULL REFERENCES gbr_cloud_member_profiles(username),song_key TEXT NOT NULL,
 PRIMARY KEY(username,song_key)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_review_takes (
 generation_id TEXT PRIMARY KEY REFERENCES gbr_cloud_projects(generation_id),song_key TEXT NOT NULL,
 shared INTEGER NOT NULL DEFAULT 0 CHECK(shared IN (0,1)),created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS gbr_cloud_review_by_track ON gbr_cloud_review_takes(song_key,shared);
CREATE TABLE IF NOT EXISTS gbr_cloud_take_reviews (
 generation_id TEXT NOT NULL REFERENCES gbr_cloud_review_takes(generation_id),username TEXT NOT NULL,
 review_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(generation_id,username)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_review_queue (
 generation_id TEXT NOT NULL REFERENCES gbr_cloud_review_takes(generation_id),username TEXT NOT NULL,
 bookmarked INTEGER NOT NULL DEFAULT 0 CHECK(bookmarked IN (0,1)),
 skipped INTEGER NOT NULL DEFAULT 0 CHECK(skipped IN (0,1)),
 rejected INTEGER NOT NULL DEFAULT 0 CHECK(rejected IN (0,1)),
 PRIMARY KEY(generation_id,username)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_label_flags (
 generation_id TEXT NOT NULL REFERENCES gbr_cloud_review_takes(generation_id),username TEXT NOT NULL,
 flagged_at TEXT NOT NULL,resolved_at TEXT,resolved_by TEXT,
 PRIMARY KEY(generation_id,username)
);
CREATE INDEX IF NOT EXISTS gbr_cloud_open_label_flags ON gbr_cloud_label_flags(generation_id) WHERE resolved_at IS NULL;
CREATE TABLE IF NOT EXISTS gbr_cloud_review_defects (
 generation_id TEXT NOT NULL REFERENCES gbr_cloud_review_takes(generation_id),username TEXT NOT NULL,
 revision INTEGER NOT NULL,completed INTEGER NOT NULL CHECK(completed IN (0,1)),
 markers_json TEXT NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(generation_id,username)
);
CREATE TABLE IF NOT EXISTS gbr_desktop_host (
 slot INTEGER PRIMARY KEY CHECK(slot=1),device_id TEXT NOT NULL REFERENCES gbr_cloud_devices(id),
 last_seen REAL NOT NULL,snapshot_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS gbr_desktop_catalogue (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),
 inputs_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_desktop_commands (
 id TEXT PRIMARY KEY,username TEXT NOT NULL,action TEXT NOT NULL,payload_json TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'waiting',created REAL NOT NULL,updated REAL NOT NULL,
 device_id TEXT,lease TEXT,lease_until REAL,result_json TEXT,error TEXT
);
CREATE INDEX IF NOT EXISTS gbr_desktop_pending ON gbr_desktop_commands(state,lease_until,created);
CREATE INDEX IF NOT EXISTS gbr_desktop_by_user ON gbr_desktop_commands(username,created);
CREATE TABLE IF NOT EXISTS gbr_desktop_ranges (
 id TEXT PRIMARY KEY,device_id TEXT NOT NULL,media_json TEXT NOT NULL,byte_start INTEGER NOT NULL,
 byte_count INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'waiting',expires REAL NOT NULL,lease TEXT
);
CREATE INDEX IF NOT EXISTS gbr_desktop_range_queue ON gbr_desktop_ranges(device_id,state,expires);
CREATE INDEX IF NOT EXISTS idx_cloud_dispatch_worker ON gbr_cloud_dispatch(worker_id,lease_until);
CREATE TABLE IF NOT EXISTS gbr_cloud_worker_runs (
 attempt_id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES processing_tasks(id),worker_id TEXT NOT NULL,
 hardware_id TEXT NOT NULL,hardware_json TEXT NOT NULL,kind TEXT NOT NULL,requirements_json TEXT NOT NULL,
 queued_at REAL NOT NULL,started_at REAL NOT NULL,finished_at REAL,status TEXT NOT NULL,compute_seconds REAL
);
CREATE INDEX IF NOT EXISTS idx_cloud_worker_runs ON gbr_cloud_worker_runs(worker_id,hardware_id,kind,started_at);
CREATE INDEX IF NOT EXISTS idx_cloud_worker_runs_task ON gbr_cloud_worker_runs(task_id,started_at);
CREATE INDEX IF NOT EXISTS idx_cloud_assets_generation ON gbr_cloud_assets(generation_id,kind);
CREATE TABLE IF NOT EXISTS gbr_cloud_uploads (
 id TEXT PRIMARY KEY,device_id TEXT NOT NULL,sha256 TEXT NOT NULL,size_bytes INTEGER NOT NULL,
 mime TEXT NOT NULL,key TEXT NOT NULL,upload_id TEXT NOT NULL,parts_json TEXT NOT NULL DEFAULT '[]',created REAL NOT NULL
);

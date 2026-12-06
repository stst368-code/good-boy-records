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
CREATE INDEX IF NOT EXISTS idx_cloud_dispatch_worker ON gbr_cloud_dispatch(worker_id,lease_until);
CREATE INDEX IF NOT EXISTS idx_cloud_assets_generation ON gbr_cloud_assets(generation_id,kind);
CREATE TABLE IF NOT EXISTS gbr_cloud_uploads (
 id TEXT PRIMARY KEY,device_id TEXT NOT NULL,sha256 TEXT NOT NULL,size_bytes INTEGER NOT NULL,
 mime TEXT NOT NULL,key TEXT NOT NULL,upload_id TEXT NOT NULL,parts_json TEXT NOT NULL DEFAULT '[]',created REAL NOT NULL
);

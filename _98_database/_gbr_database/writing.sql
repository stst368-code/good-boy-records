-- Drafts and requests before a generated recording exists. Reuses worker_sessions.
CREATE TABLE IF NOT EXISTS writing_tasks (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
 reviewer_id TEXT REFERENCES reviewers(id),
 source_path TEXT, source_sha256 TEXT NOT NULL, source_yaml BLOB NOT NULL,
 request_json TEXT NOT NULL, prompt_json TEXT NOT NULL,
 result_yaml BLOB, result_json TEXT NOT NULL DEFAULT '{}',
 worker_session_id TEXT REFERENCES worker_sessions(id),
 revision INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, completed_at TEXT, error TEXT,
 publication_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_writing_created ON writing_tasks(created_at);
CREATE TABLE IF NOT EXISTS record_labels (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, caption TEXT NOT NULL DEFAULT '', image TEXT
);
CREATE TABLE IF NOT EXISTS record_artists (
 label_id TEXT NOT NULL REFERENCES record_labels(id), id TEXT NOT NULL, name TEXT NOT NULL,
 caption TEXT NOT NULL DEFAULT '', image TEXT, PRIMARY KEY(label_id,id)
);
CREATE TABLE IF NOT EXISTS record_credits (
 song_id TEXT NOT NULL, variant_id TEXT NOT NULL, label_id TEXT NOT NULL REFERENCES record_labels(id),
 artists_json TEXT NOT NULL, caption_template TEXT,
 PRIMARY KEY(song_id,variant_id)
);
CREATE TABLE IF NOT EXISTS record_profile_state (
 label_id TEXT NOT NULL REFERENCES record_labels(id), artist_id TEXT NOT NULL,
 archived INTEGER NOT NULL CHECK(archived IN (0,1)), edit_id TEXT,
 PRIMARY KEY(label_id,artist_id)
);

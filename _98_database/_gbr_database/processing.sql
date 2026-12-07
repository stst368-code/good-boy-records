-- One shared ledger for preparation, mastering, alignment, visuals and artwork.
-- Inputs reference existing generations. Outputs use generation_artifacts.
CREATE TABLE IF NOT EXISTS processing_tasks (
    id TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generations(id),
    kind TEXT NOT NULL, status TEXT NOT NULL,
    fingerprint TEXT NOT NULL, recipe_json TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    worker_session_id TEXT REFERENCES worker_sessions(id),
    created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
    telemetry_json TEXT NOT NULL DEFAULT '{}', error TEXT
);
CREATE INDEX IF NOT EXISTS idx_processing_generation ON processing_tasks(generation_id,created_at);
CREATE INDEX IF NOT EXISTS idx_processing_cache ON processing_tasks(fingerprint,status);
CREATE INDEX IF NOT EXISTS idx_processing_kind_status_generation ON processing_tasks(kind,status,generation_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_processing_active ON processing_tasks(fingerprint) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS idx_artifact_processing ON generation_artifacts(json_extract(metadata_json,'$.processing_task_id'));
-- Shared platform preferences only. Recording metadata stays on its existing ledger.
CREATE TABLE IF NOT EXISTS platform_settings (
    key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS caption_version_notes (
    caption_id TEXT NOT NULL,revision_id TEXT NOT NULL,note TEXT NOT NULL,
    PRIMARY KEY(caption_id,revision_id)
);

CREATE TABLE IF NOT EXISTS capture_sources (
    generation_id TEXT PRIMARY KEY REFERENCES generations(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS capture_clips (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES processing_tasks(id),
    line INTEGER NOT NULL,
    section TEXT NOT NULL,
    text TEXT NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    matched_words INTEGER NOT NULL,
    word_count INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'candidate' CHECK(state IN ('candidate','approved','rejected','uploading','uploaded')),
    version INTEGER NOT NULL DEFAULT 0,
    UNIQUE(task_id,line),
    CHECK(start>=0 AND end>start)
);

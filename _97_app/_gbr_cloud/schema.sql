-- Additive cloud coordination; recordings/revisions keep using the existing ledger.
CREATE TABLE IF NOT EXISTS gbr_cloud_projects (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 source_sha256 TEXT NOT NULL,source_asset TEXT NOT NULL,source_json TEXT NOT NULL,
 head_id TEXT,manifest_key TEXT NOT NULL,updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cloud_projects_r2_source ON gbr_cloud_projects(source_sha256,generation_id)
    WHERE source_asset<>'' AND manifest_key<>'';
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
CREATE TABLE IF NOT EXISTS gbr_cloud_worker_policy (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),
 enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
 capabilities_json TEXT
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
-- Only set inside the atomic lyric migration; never committed.
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_in_progress (ok INTEGER PRIMARY KEY CHECK(ok=1));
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
CREATE TABLE IF NOT EXISTS gbr_cloud_review_conflict_dismissals (
 audio_id TEXT PRIMARY KEY REFERENCES audio(id),
 dismissed_at TEXT NOT NULL,dismissed_by TEXT NOT NULL
);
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
CREATE TABLE IF NOT EXISTS gbr_source_workers (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id), last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_source_sync_issues (
 device_id TEXT NOT NULL REFERENCES gbr_cloud_devices(id),
 phase TEXT NOT NULL, issues_json TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(device_id,phase)
);
CREATE TABLE IF NOT EXISTS gbr_recording_sources (
 generation_id TEXT NOT NULL REFERENCES generations(id),
 device_id TEXT NOT NULL REFERENCES gbr_cloud_devices(id),
 sha256 TEXT NOT NULL,size_bytes INTEGER NOT NULL,mime TEXT NOT NULL,mtime_ns TEXT NOT NULL,
 PRIMARY KEY(generation_id,device_id)
);
CREATE INDEX IF NOT EXISTS gbr_recording_sources_by_device ON gbr_recording_sources(device_id,generation_id);
CREATE TABLE IF NOT EXISTS gbr_source_requests (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 state TEXT NOT NULL CHECK(state IN ('queued','running','ready','failed')),
 worker_id TEXT,lease TEXT,lease_until REAL,updated_at REAL NOT NULL,error TEXT
);
CREATE TABLE IF NOT EXISTS gbr_recording_archives (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 original_sha256 TEXT NOT NULL, original_size INTEGER NOT NULL, mime TEXT NOT NULL,
 object_sha256 TEXT NOT NULL REFERENCES gbr_cloud_objects(sha256),
 encoding TEXT NOT NULL CHECK(encoding IN ('original','gzip')),
 manifest_key TEXT NOT NULL, archived_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_writing_inputs (
 id TEXT PRIMARY KEY,song_key TEXT NOT NULL,variant_key TEXT NOT NULL,title TEXT NOT NULL,
 revision INTEGER NOT NULL,payload_key TEXT NOT NULL,editor TEXT NOT NULL,updated_at TEXT NOT NULL,
 UNIQUE(song_key,variant_key)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_writing_revisions (
 input_id TEXT NOT NULL REFERENCES gbr_cloud_writing_inputs(id),
 revision INTEGER NOT NULL,payload_key TEXT NOT NULL,editor TEXT NOT NULL,created_at TEXT NOT NULL,
 PRIMARY KEY(input_id,revision)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_generation_batches (
 id TEXT PRIMARY KEY REFERENCES generation_batches(id),
 username TEXT NOT NULL,member_revision INTEGER NOT NULL,song_key TEXT NOT NULL,
 input_id TEXT NOT NULL REFERENCES gbr_cloud_writing_inputs(id),input_revision INTEGER NOT NULL,
 request_sha256 TEXT NOT NULL,payload_key TEXT NOT NULL,target_worker TEXT,created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_generation_queue (
 run_id TEXT PRIMARY KEY REFERENCES generation_runs(id),
 batch_id TEXT NOT NULL REFERENCES gbr_cloud_generation_batches(id),ordinal INTEGER NOT NULL,
 worker_id TEXT,attempt_id TEXT,lease TEXT,lease_until REAL,
 progress_json TEXT NOT NULL DEFAULT '{}',error TEXT,generation_id TEXT REFERENCES generations(id),
 priority INTEGER NOT NULL DEFAULT 0,target_worker TEXT,target_override INTEGER NOT NULL DEFAULT 0,
 UNIQUE(batch_id,ordinal)
);
CREATE INDEX IF NOT EXISTS idx_cloud_generation_queue_result ON gbr_cloud_generation_queue(generation_id);
CREATE INDEX IF NOT EXISTS gbr_cloud_generation_queue_claim ON gbr_cloud_generation_queue(batch_id,ordinal,lease_until);
CREATE INDEX IF NOT EXISTS gbr_cloud_generation_worker_claim ON gbr_cloud_generation_queue(worker_id,lease_until);
CREATE TABLE IF NOT EXISTS gbr_cloud_generation_workers (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),workflow_sha256 TEXT NOT NULL,
 last_seen REAL NOT NULL,gpu TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gbr_recording_files (
  generation_id TEXT NOT NULL REFERENCES generations(id),
  device_id TEXT NOT NULL REFERENCES gbr_cloud_devices(id),
  files_json TEXT NOT NULL,
  PRIMARY KEY(generation_id,device_id)
);

-- Dedicated music pods have no desktop-controller or administration privileges.
CREATE TABLE IF NOT EXISTS gbr_cloud_runpod_enrolment (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),token_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_runpod_devices (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),
 pod_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gbr_cloud_worker_inventory (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),reported_at REAL NOT NULL,inventory_json TEXT NOT NULL
);

-- Standalone worker configuration is independent of individual job policies.
CREATE TABLE IF NOT EXISTS gbr_cloud_agent_settings (
 device_id TEXT PRIMARY KEY REFERENCES gbr_cloud_devices(id),
 settings_json TEXT NOT NULL, revision INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS gbr_cloud_library_actions (
 id TEXT PRIMARY KEY, generation_id TEXT NOT NULL REFERENCES generations(id),
 username TEXT NOT NULL, previous_json TEXT NOT NULL, resulting_json TEXT NOT NULL,
 created_at TEXT NOT NULL, undone_at TEXT
);
CREATE TABLE IF NOT EXISTS gbr_cloud_bench (
 id TEXT PRIMARY KEY REFERENCES gbr_cloud_generation_batches(id),
 baseline_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_library_dispositions (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 rejected INTEGER NOT NULL CHECK(rejected IN (0,1))
);

CREATE TABLE IF NOT EXISTS gbr_cloud_input_availability (kind TEXT NOT NULL, identifier TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), PRIMARY KEY(kind,identifier));

-- Mutable catalogue identity is separate from immutable generation inputs.
CREATE TABLE IF NOT EXISTS gbr_catalogue_caption_identity (
 caption_id TEXT PRIMARY KEY, root TEXT NOT NULL, style TEXT NOT NULL, version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_catalogue_run_captions (
 run_id TEXT PRIMARY KEY REFERENCES generation_runs(id), caption_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_catalogue_recording_assignments (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id), variant_key TEXT, caption_id TEXT
);
CREATE TABLE IF NOT EXISTS gbr_catalogue_recording_parents (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id), song_key TEXT NOT NULL REFERENCES catalogue_songs(song_id)
);
CREATE TABLE IF NOT EXISTS gbr_catalogue_identity_repair_log (
 id INTEGER PRIMARY KEY,generation_id TEXT NOT NULL REFERENCES generations(id),applied_at TEXT NOT NULL,
 before_json TEXT NOT NULL,after_json TEXT NOT NULL,evidence_sha256 TEXT NOT NULL
);
-- Reverse lineage lookups are performed for every library recording.
CREATE INDEX IF NOT EXISTS idx_cloud_output_review ON generation_output_links(review_generation_id,run_id);
CREATE INDEX IF NOT EXISTS idx_cloud_generation_lease ON gbr_cloud_generation_queue(lease) WHERE lease IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_cloud_reviews_audio_reviewer ON reviews(audio_id,reviewer_id,assessment_revision DESC);
CREATE INDEX IF NOT EXISTS idx_cloud_bookmarks_generation ON bookmarks(generation_id,reviewer_id);
DROP VIEW IF EXISTS gbr_catalogue_recordings;
CREATE VIEW gbr_catalogue_recordings AS
 SELECT base.*, cs.title AS catalogue_title, json_extract(CASE WHEN json_valid(cv.metadata_json) THEN cv.metadata_json ELSE '{}' END,'$.version_name') AS variant_name,
        ci.root AS caption_root,ci.style AS caption_style,ci.version AS caption_version,
        cs.song_id IS NOT NULL AS parent_exists,cv.variant_id IS NOT NULL AS variant_exists
 FROM (
 SELECT gen.id AS generation_id,CAST(coalesce(t.song_key,px.song_key,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_key'),json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.song_id'),'local-'||gen.song_id) AS TEXT) song_key,
 CAST(coalesce(x.variant_key,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.variant_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.variant_id'),
 (SELECT CASE WHEN count(DISTINCT r.variant_id)=1 THEN min(r.variant_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=gen.id)) AS TEXT) variant_key,
 coalesce(nullif(x.caption_id,''),
 (SELECT CASE WHEN count(DISTINCT rc.caption_id)=1 THEN min(rc.caption_id) END FROM generation_output_links l JOIN gbr_catalogue_run_captions rc ON rc.run_id=l.run_id WHERE l.review_generation_id=gen.id),
 nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.caption_id'),''),nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.caption_template_id'),''),nullif(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.template_id'),''),'gbr-music-full'),
 (SELECT CASE WHEN count(DISTINCT r.template_id)=1 THEN min(r.template_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=gen.id AND r.template_id<>'gbr-music-full')) caption_id
 FROM generations gen LEFT JOIN gbr_cloud_projects c ON c.generation_id=gen.id LEFT JOIN gbr_cloud_review_takes t ON t.generation_id=gen.id
 LEFT JOIN gbr_catalogue_recording_parents px ON px.generation_id=gen.id
 LEFT JOIN generation_metadata m ON m.generation_id=gen.id
 LEFT JOIN gbr_catalogue_recording_assignments x ON x.generation_id=gen.id
 ) base
 LEFT JOIN catalogue_songs cs ON cs.song_id=base.song_key
 LEFT JOIN catalogue_variants cv ON cv.song_id=base.song_key AND cv.variant_id=base.variant_key
 LEFT JOIN gbr_catalogue_caption_identity ci ON ci.caption_id=base.caption_id;
DROP VIEW IF EXISTS gbr_catalogue_bookmarks;
CREATE VIEW gbr_catalogue_bookmarks AS
 SELECT q.generation_id,q.username AS reviewer,coalesce(p.display_name,q.username) AS display_name
 FROM gbr_cloud_review_queue q LEFT JOIN gbr_cloud_member_profiles p USING(username) WHERE q.bookmarked=1
 UNION
 SELECT b.generation_id,r.name_key,r.display_name FROM bookmarks b JOIN reviewers r ON r.id=b.reviewer_id
 WHERE NOT EXISTS(SELECT 1 FROM gbr_cloud_review_queue q WHERE q.generation_id=b.generation_id AND q.username=r.name_key);

-- Lossy reference audio never changes the immutable original identity.
CREATE TABLE IF NOT EXISTS gbr_recording_opus (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 original_sha256 TEXT NOT NULL, original_size INTEGER NOT NULL,
 object_sha256 TEXT NOT NULL REFERENCES gbr_cloud_objects(sha256),
 manifest_key TEXT NOT NULL, duration REAL NOT NULL, archived_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_archive_jobs (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id),
 observed_at REAL NOT NULL, state TEXT NOT NULL CHECK(state IN ('observed','queued','running','done','failed')),
 worker_id TEXT, lease TEXT, lease_until REAL, error TEXT
);
CREATE TABLE IF NOT EXISTS gbr_archive_retired (
 key TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, deleted_at TEXT
);
-- A retired physical key is never reused (including on overlapping uploads).
CREATE TRIGGER IF NOT EXISTS gbr_archive_no_retired_key
 BEFORE INSERT ON gbr_cloud_objects
 WHEN EXISTS(SELECT 1 FROM gbr_archive_retired WHERE key=NEW.key)
 BEGIN SELECT RAISE(ABORT,'Retired object key; retry upload'); END;
CREATE INDEX IF NOT EXISTS idx_archive_sources_digest ON gbr_cloud_projects(source_sha256,generation_id);

-- An intention to publish is not a Preparation queue entry until rated.
CREATE TABLE IF NOT EXISTS gbr_cloud_pending_publish (
 generation_id TEXT PRIMARY KEY REFERENCES gbr_cloud_review_takes(generation_id),
 username TEXT NOT NULL, created_at TEXT NOT NULL
);

-- Persistent untested-pair runs. The worker's normal pull loop feeds this
-- queue only when there is no ordinary music work waiting for that worker.
CREATE TABLE IF NOT EXISTS gbr_cloud_pair_plans (
 id TEXT PRIMARY KEY, username TEXT NOT NULL, member_revision INTEGER NOT NULL,
 created_at TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('staging','active','cancelled','done')),
 payload_key TEXT NOT NULL, total INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_pair_items (
 plan_id TEXT NOT NULL REFERENCES gbr_cloud_pair_plans(id), ordinal INTEGER NOT NULL,
 song_key TEXT NOT NULL, variant_key TEXT NOT NULL, caption_id TEXT NOT NULL,
 input_id TEXT NOT NULL, input_revision INTEGER NOT NULL, caption_revision TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','reserved','submitted','skipped','failed')),
 batch_id TEXT NOT NULL UNIQUE, worker_id TEXT, lease_until REAL, error TEXT,
 PRIMARY KEY(plan_id,ordinal)
);
CREATE INDEX IF NOT EXISTS idx_pair_pending ON gbr_cloud_pair_items(state,plan_id,ordinal);
CREATE INDEX IF NOT EXISTS idx_pair_identity ON gbr_cloud_pair_items(song_key,variant_key,caption_id,state);

CREATE TABLE IF NOT EXISTS gbr_cloud_run_affinity (
 run_id TEXT PRIMARY KEY REFERENCES generation_runs(id), score REAL NOT NULL,
 details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cloud_run_pair ON generation_runs(song_id,variant_id,template_id,status);
CREATE INDEX IF NOT EXISTS idx_cloud_legacy_pair ON generation_metadata(
 CAST(json_extract(CASE WHEN json_valid(parsed_json) THEN parsed_json ELSE '{}' END,'$.song_id') AS TEXT),
 CAST(json_extract(CASE WHEN json_valid(parsed_json) THEN parsed_json ELSE '{}' END,'$.variant_id') AS TEXT),
 coalesce(json_extract(CASE WHEN json_valid(parsed_json) THEN parsed_json ELSE '{}' END,'$.caption_template_id'),json_extract(CASE WHEN json_valid(parsed_json) THEN parsed_json ELSE '{}' END,'$.template_id'))
) WHERE json_valid(parsed_json);


-- Research file-lineage joins must seek by the current page's file digests.
CREATE INDEX IF NOT EXISTS idx_cloud_artifact_digest ON generation_artifacts(sha256,size_bytes,kind);
CREATE INDEX IF NOT EXISTS idx_cloud_media_digest ON media_files(sha256,size,audio_id);

-- Analysis of the immutable pre-mastering FLAC, independent of its storage
-- codec and of reviews, captions, publication decisions and archive lifecycle.
CREATE TABLE IF NOT EXISTS gbr_cloud_audio_analysis (
 audio_id TEXT PRIMARY KEY REFERENCES audio(id),
 source_sha256 TEXT NOT NULL, version TEXT NOT NULL, codec TEXT NOT NULL,
 metrics_json TEXT NOT NULL, signature_json TEXT NOT NULL, events_json TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_cloud_audio_analysis_jobs (
 audio_id TEXT PRIMARY KEY REFERENCES audio(id), generation_id TEXT NOT NULL REFERENCES generations(id),
 state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','failed','done')),
 worker_id TEXT, lease TEXT, lease_until REAL, retry_at REAL NOT NULL DEFAULT 0, error TEXT
);
CREATE INDEX IF NOT EXISTS idx_cloud_signal_jobs_queue ON gbr_cloud_audio_analysis_jobs(state,retry_at);

CREATE TABLE IF NOT EXISTS gbr_cloud_job_slots (
 queue TEXT NOT NULL, job TEXT NOT NULL, position REAL NOT NULL, subposition INTEGER NOT NULL,
 PRIMARY KEY(queue,job)
);


-- Research change index: one latest change per PCM identity, not an ever-growing
-- event log. An explicit UPSERT allocates a new monotonic sequence number.
CREATE TABLE IF NOT EXISTS gbr_research_changes (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, audio_id TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS gbr_research_generations_insert
 AFTER INSERT ON generations
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generations_update
 AFTER UPDATE ON generations
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generations_delete
 AFTER DELETE ON generations
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(OLD.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_reviews_insert
 AFTER INSERT ON reviews
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_reviews_update
 AFTER UPDATE ON reviews
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_reviews_delete
 AFTER DELETE ON reviews
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(OLD.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_analyses_insert
 AFTER INSERT ON analyses
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_analyses_update
 AFTER UPDATE ON analyses
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_analyses_delete
 AFTER DELETE ON analyses
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(OLD.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_audio_analysis_insert
 AFTER INSERT ON gbr_cloud_audio_analysis
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_audio_analysis_update
 AFTER UPDATE ON gbr_cloud_audio_analysis
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_audio_analysis_delete
 AFTER DELETE ON gbr_cloud_audio_analysis
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(OLD.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_media_files_insert
 AFTER INSERT ON media_files
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_media_files_update
 AFTER UPDATE ON media_files
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_media_files_delete
 AFTER DELETE ON media_files
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(OLD.audio_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_metadata_insert
 AFTER INSERT ON generation_metadata
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_metadata_update
 AFTER UPDATE ON generation_metadata
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_metadata_delete
 AFTER DELETE ON generation_metadata
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_publishing_selection_insert
 AFTER INSERT ON publishing_selection
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_publishing_selection_update
 AFTER UPDATE ON publishing_selection
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_publishing_selection_delete
 AFTER DELETE ON publishing_selection
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_recording_assignments_insert
 AFTER INSERT ON gbr_catalogue_recording_assignments
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_recording_assignments_update
 AFTER UPDATE ON gbr_catalogue_recording_assignments
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_recording_assignments_delete
 AFTER DELETE ON gbr_catalogue_recording_assignments
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_output_links_insert
 AFTER INSERT ON generation_output_links
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.review_generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_output_links_update
 AFTER UPDATE ON generation_output_links
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.review_generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_generation_output_links_delete
 AFTER DELETE ON generation_output_links
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.review_generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_defects_insert
 AFTER INSERT ON gbr_cloud_review_defects
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_defects_update
 AFTER UPDATE ON gbr_cloud_review_defects
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_defects_delete
 AFTER DELETE ON gbr_cloud_review_defects
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
-- Catalogue edits invalidate only the PCM identities resolved by the same Library identity view.
DROP TRIGGER IF EXISTS gbr_research_catalogue_songs_insert;
CREATE TRIGGER gbr_research_catalogue_songs_insert
 AFTER INSERT ON catalogue_songs WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=NEW.song_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_catalogue_songs_update;
CREATE TRIGGER gbr_research_catalogue_songs_update
 AFTER UPDATE ON catalogue_songs WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress) AND (OLD.title IS NOT NEW.title OR OLD.song_id IS NOT NEW.song_id)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=OLD.song_id) OR (r.song_key=NEW.song_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_catalogue_songs_delete;
CREATE TRIGGER gbr_research_catalogue_songs_delete
 AFTER DELETE ON catalogue_songs WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=OLD.song_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_catalogue_variants_insert;
CREATE TRIGGER gbr_research_catalogue_variants_insert
 AFTER INSERT ON catalogue_variants WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=NEW.song_id AND r.variant_key=NEW.variant_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_catalogue_variants_update;
CREATE TRIGGER gbr_research_catalogue_variants_update
 AFTER UPDATE ON catalogue_variants WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress) AND (OLD.metadata_json IS NOT NEW.metadata_json OR OLD.song_id IS NOT NEW.song_id OR OLD.variant_id IS NOT NEW.variant_id)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=OLD.song_id AND r.variant_key=OLD.variant_id) OR (r.song_key=NEW.song_id AND r.variant_key=NEW.variant_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_catalogue_variants_delete;
CREATE TRIGGER gbr_research_catalogue_variants_delete
 AFTER DELETE ON catalogue_variants WHEN NOT EXISTS(SELECT 1 FROM gbr_lyric_migration_in_progress)
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.song_key=OLD.song_id AND r.variant_key=OLD.variant_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_gbr_catalogue_caption_identity_insert;
CREATE TRIGGER gbr_research_gbr_catalogue_caption_identity_insert
 AFTER INSERT ON gbr_catalogue_caption_identity
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.caption_id=NEW.caption_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_gbr_catalogue_caption_identity_update;
CREATE TRIGGER gbr_research_gbr_catalogue_caption_identity_update
 AFTER UPDATE ON gbr_catalogue_caption_identity WHEN OLD.root IS NOT NEW.root OR OLD.style IS NOT NEW.style OR OLD.version IS NOT NEW.version OR OLD.caption_id IS NOT NEW.caption_id
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.caption_id=OLD.caption_id) OR (r.caption_id=NEW.caption_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
DROP TRIGGER IF EXISTS gbr_research_gbr_catalogue_caption_identity_delete;
CREATE TRIGGER gbr_research_gbr_catalogue_caption_identity_delete
 AFTER DELETE ON gbr_catalogue_caption_identity
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM gbr_catalogue_recordings r JOIN generations g ON g.id=r.generation_id
 WHERE (r.caption_id=OLD.caption_id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_projects_insert
 AFTER INSERT ON gbr_cloud_projects
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (NEW.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_projects_update
 AFTER UPDATE ON gbr_cloud_projects WHEN OLD.source_json IS NOT NEW.source_json
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (OLD.generation_id,NEW.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_projects_delete
 AFTER DELETE ON gbr_cloud_projects
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (OLD.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_takes_insert
 AFTER INSERT ON gbr_cloud_review_takes
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (NEW.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_takes_update
 AFTER UPDATE ON gbr_cloud_review_takes WHEN OLD.song_key IS NOT NEW.song_key
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (OLD.generation_id,NEW.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_review_takes_delete
 AFTER DELETE ON gbr_cloud_review_takes
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT audio_id FROM generations WHERE id IN (OLD.generation_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_run_captions_insert
 AFTER INSERT ON gbr_catalogue_run_captions
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id WHERE l.run_id IN (NEW.run_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_run_captions_update
 AFTER UPDATE ON gbr_catalogue_run_captions WHEN OLD.caption_id IS NOT NEW.caption_id OR OLD.run_id IS NOT NEW.run_id
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id WHERE l.run_id IN (OLD.run_id,NEW.run_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_catalogue_run_captions_delete
 AFTER DELETE ON gbr_catalogue_run_captions
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id WHERE l.run_id IN (OLD.run_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_release_tasks_insert
 AFTER INSERT ON processing_tasks WHEN NEW.kind IN ('release_prepare','release_publish','showcase_move') AND NEW.status='done'
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_review_tags_insert
 AFTER INSERT ON review_tags
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM reviews WHERE id=NEW.review_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_release_tasks_update
 AFTER UPDATE ON processing_tasks WHEN NEW.kind IN ('release_prepare','release_publish','showcase_move') AND NEW.status='done'
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_review_tags_update
 AFTER UPDATE ON review_tags
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM reviews WHERE id=NEW.review_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_release_tasks_delete
 AFTER DELETE ON processing_tasks WHEN OLD.kind IN ('release_prepare','release_publish','showcase_move') AND OLD.status='done'
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_review_tags_delete
 AFTER DELETE ON review_tags
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM reviews WHERE id=OLD.review_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

-- Persistent staff-only projection; source ledger remains authoritative.
-- A null JSON value records that an audio identity has no generation.
CREATE TABLE IF NOT EXISTS gbr_research_projection (
 audio_id TEXT PRIMARY KEY, local_seq INTEGER NOT NULL, global_seq INTEGER NOT NULL,
 computed_at INTEGER NOT NULL, payload_json TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_runs_insert
 AFTER INSERT ON generation_runs
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_runs_update
 AFTER UPDATE ON generation_runs
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_runs_delete
 AFTER DELETE ON generation_runs
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=OLD.id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_attempts_insert
 AFTER INSERT ON generation_attempts
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_attempts_update
 AFTER UPDATE ON generation_attempts
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_attempts_delete
 AFTER DELETE ON generation_attempts
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=OLD.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_timing_spans_insert
 AFTER INSERT ON generation_timing_spans
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=NEW.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_timing_spans_update
 AFTER UPDATE ON generation_timing_spans
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=NEW.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_timing_spans_delete
 AFTER DELETE ON generation_timing_spans
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=OLD.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_resource_measurements_insert
 AFTER INSERT ON generation_resource_measurements
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=NEW.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_resource_measurements_update
 AFTER UPDATE ON generation_resource_measurements
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=NEW.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_generation_resource_measurements_delete
 AFTER DELETE ON generation_resource_measurements
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=(SELECT run_id FROM generation_attempts WHERE id=OLD.attempt_id)
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_run_affinity_insert
 AFTER INSERT ON gbr_cloud_run_affinity
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_run_affinity_update
 AFTER UPDATE ON gbr_cloud_run_affinity
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=NEW.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_gbr_cloud_run_affinity_delete
 AFTER DELETE ON gbr_cloud_run_affinity
 BEGIN INSERT INTO gbr_research_changes(audio_id)
 SELECT DISTINCT g.audio_id FROM generation_output_links l JOIN generations g ON g.id=l.review_generation_id
 WHERE l.run_id=OLD.run_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

CREATE TRIGGER IF NOT EXISTS gbr_research_audio_update
 AFTER UPDATE ON audio
 BEGIN INSERT INTO gbr_research_changes(audio_id) VALUES(NEW.id) ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

-- Durable one-time sweep. This checkpoint is independent of browser paging.
CREATE TABLE IF NOT EXISTS gbr_research_backfill (
 id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL, cursor TEXT NOT NULL,
 target TEXT NOT NULL, target_count INTEGER NOT NULL, processed INTEGER NOT NULL DEFAULT 0,
 attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0,
 updated_at INTEGER NOT NULL, validation_json TEXT
);

CREATE TRIGGER IF NOT EXISTS gbr_research_parent_insert AFTER INSERT ON gbr_catalogue_recording_parents
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_parent_update AFTER UPDATE ON gbr_catalogue_recording_parents
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;
CREATE TRIGGER IF NOT EXISTS gbr_research_parent_delete AFTER DELETE ON gbr_catalogue_recording_parents
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=OLD.generation_id ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

-- Immutable, verified source snapshots and old-to-new lineage for the approved lyric migration.
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_stage (
 plan_id TEXT NOT NULL,source_id TEXT NOT NULL,spec TEXT NOT NULL,old_ref TEXT NOT NULL,
 old_head INTEGER NOT NULL,old_head_ref TEXT NOT NULL,old_enabled INTEGER NOT NULL,new_ref TEXT,
 lyric_hash TEXT NOT NULL,snapshot TEXT NOT NULL,target_id TEXT NOT NULL,target_song TEXT NOT NULL,
 target_variant TEXT NOT NULL,target_revision INTEGER NOT NULL,keep INTEGER NOT NULL,head INTEGER NOT NULL,
 source_revision INTEGER NOT NULL,PRIMARY KEY(plan_id,source_id)
);
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_applied (plan_id TEXT PRIMARY KEY,applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_recordings (
 generation_id TEXT PRIMARY KEY,old_song TEXT,old_variant TEXT,new_song TEXT NOT NULL,new_variant TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_history (
 plan_id TEXT NOT NULL,source_id TEXT NOT NULL,source_revision INTEGER NOT NULL,old_ref TEXT NOT NULL,
 new_ref TEXT NOT NULL,lyric_hash TEXT NOT NULL,snapshot TEXT NOT NULL,PRIMARY KEY(plan_id,source_id,source_revision)
);
CREATE TABLE IF NOT EXISTS gbr_lyric_migration_history_map (
 plan_id TEXT NOT NULL,source_id TEXT NOT NULL,source_revision INTEGER NOT NULL,target_id TEXT NOT NULL,
 target_song TEXT NOT NULL,target_revision INTEGER NOT NULL,PRIMARY KEY(plan_id,source_id,source_revision)
);


-- Durable generation campaigns. Only the next ordinal is materialised,
-- independent of how many workers are online or how large the experiment is.
CREATE TABLE IF NOT EXISTS gbr_cloud_campaigns (
 id TEXT PRIMARY KEY, purpose TEXT NOT NULL CHECK(purpose IN ('studio','research')),
 name TEXT NOT NULL, username TEXT NOT NULL, member_revision INTEGER NOT NULL,
 created_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','cancelled','done')),
 payload_key TEXT NOT NULL, request_sha256 TEXT NOT NULL, workflow_sha256 TEXT NOT NULL, total INTEGER NOT NULL CHECK(total>0),
 next_ordinal INTEGER NOT NULL DEFAULT 0 CHECK(next_ordinal>=0 AND next_ordinal<=total),
 priority INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gbr_cloud_campaign_workers (
 campaign_id TEXT NOT NULL REFERENCES gbr_cloud_campaigns(id), device_id TEXT NOT NULL REFERENCES gbr_cloud_devices(id),
 PRIMARY KEY(campaign_id,device_id)
);
CREATE TABLE IF NOT EXISTS gbr_cloud_campaign_items (
 campaign_id TEXT NOT NULL REFERENCES gbr_cloud_campaigns(id), ordinal INTEGER NOT NULL,
 batch_id TEXT NOT NULL UNIQUE, state TEXT NOT NULL CHECK(state IN ('reserved','submitted','failed','cancelled')),
 worker_id TEXT, reservation TEXT, lease_until REAL, error TEXT,
 PRIMARY KEY(campaign_id,ordinal)
);
CREATE INDEX IF NOT EXISTS idx_campaign_active ON gbr_cloud_campaigns(state,priority,created_at);
CREATE INDEX IF NOT EXISTS idx_campaign_worker ON gbr_cloud_campaign_workers(device_id,campaign_id);
CREATE INDEX IF NOT EXISTS idx_campaign_reserved ON gbr_cloud_campaign_items(campaign_id,state,lease_until);
CREATE TABLE IF NOT EXISTS gbr_cloud_research_results (
 generation_id TEXT PRIMARY KEY REFERENCES generations(id), campaign_id TEXT NOT NULL REFERENCES gbr_cloud_campaigns(id),
 ordinal INTEGER NOT NULL, UNIQUE(campaign_id,ordinal)
);
-- Research output cannot enter distribution even through an old client.
CREATE TRIGGER IF NOT EXISTS gbr_research_no_publish_insert BEFORE INSERT ON publishing_selection
 WHEN NEW.status IN ('selected','published') AND EXISTS(SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=NEW.generation_id)
 BEGIN SELECT RAISE(ABORT,'Research recordings cannot be distributed'); END;
CREATE TRIGGER IF NOT EXISTS gbr_research_no_publish_update BEFORE UPDATE OF status ON publishing_selection
 WHEN NEW.status IN ('selected','published') AND EXISTS(SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=NEW.generation_id)
 BEGIN SELECT RAISE(ABORT,'Research recordings cannot be distributed'); END;
CREATE TRIGGER IF NOT EXISTS gbr_research_no_pending_publish BEFORE INSERT ON gbr_cloud_pending_publish
 WHEN EXISTS(SELECT 1 FROM gbr_cloud_research_results WHERE generation_id=NEW.generation_id)
 BEGIN SELECT RAISE(ABORT,'Research recordings cannot be distributed'); END;

CREATE TRIGGER IF NOT EXISTS gbr_campaign_batch_terminal AFTER UPDATE OF status ON generation_batches
 WHEN NEW.status IN ('succeeded','failed','cancelled') AND EXISTS(SELECT 1 FROM gbr_cloud_campaign_items WHERE batch_id=NEW.id)
 BEGIN
 UPDATE gbr_cloud_campaigns SET state='done' WHERE state='active' AND next_ordinal=total
 AND id=(SELECT campaign_id FROM gbr_cloud_campaign_items WHERE batch_id=NEW.id)
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_campaign_items i LEFT JOIN generation_batches b ON b.id=i.batch_id
 WHERE i.campaign_id=gbr_cloud_campaigns.id AND (i.state='reserved' OR (i.state='submitted' AND b.status IN ('queued','running'))));
 END;
CREATE TRIGGER IF NOT EXISTS gbr_research_campaign_projection AFTER INSERT ON gbr_cloud_research_results
 BEGIN INSERT INTO gbr_research_changes(audio_id) SELECT audio_id FROM generations WHERE id=NEW.generation_id
 ON CONFLICT(audio_id) DO UPDATE SET seq=excluded.seq; END;

-- Materialized private Review worklist. The ledger stays authoritative; these
-- derived rows are disposable and independently maintained for each reviewer.
CREATE TABLE IF NOT EXISTS gbr_pending_review (
 username TEXT NOT NULL,generation_id TEXT NOT NULL,song_key TEXT NOT NULL,
 shared INTEGER NOT NULL,pcm_key TEXT NOT NULL,cursor INTEGER NOT NULL,
 source_rank INTEGER NOT NULL,caption_id TEXT,payload TEXT NOT NULL,
 PRIMARY KEY(username,generation_id)
);
CREATE INDEX IF NOT EXISTS idx_pending_review_rank ON gbr_pending_review(username,pcm_key,song_key,source_rank,cursor DESC);
CREATE INDEX IF NOT EXISTS idx_pending_review_generation ON gbr_pending_review(generation_id);
CREATE INDEX IF NOT EXISTS idx_pending_review_song ON gbr_pending_review(song_key);
CREATE INDEX IF NOT EXISTS idx_pending_review_caption ON gbr_pending_review(caption_id);
CREATE TABLE IF NOT EXISTS gbr_pending_review_dirty (generation_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS gbr_pending_review_state (
 id INTEGER PRIMARY KEY CHECK(id=1),cursor TEXT NOT NULL DEFAULT '',
 complete INTEGER NOT NULL DEFAULT 0,tick INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO gbr_pending_review_state(id) VALUES(1);

-- Unlike the historical query this projection is only used for one affected
-- recording at a time. User access is checked again on reads.
CREATE VIEW IF NOT EXISTS gbr_pending_review_projection AS
WITH candidates AS (
 SELECT t.generation_id,t.song_key,t.shared,t.rowid cursor,
   coalesce(nullif(a.pcm_sha256,''),g.id) pcm_key,
   a.duration,g.audio_id,coalesce(CAST(coalesce(identity_assignment.variant_key,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.variant_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.variant_id'),
    (SELECT CASE WHEN count(DISTINCT r.variant_id)=1 THEN min(r.variant_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=g.id)) AS TEXT),'1') variant_key,
   json_extract(CASE WHEN json_valid(identity_variant.metadata_json) THEN identity_variant.metadata_json ELSE '{}' END,'$.version_name') variant_name,coalesce(nullif(identity_assignment.caption_id,''),
    (SELECT CASE WHEN count(DISTINCT rc.caption_id)=1 THEN min(rc.caption_id) END FROM generation_output_links l JOIN gbr_catalogue_run_captions rc ON rc.run_id=l.run_id WHERE l.review_generation_id=g.id),
    nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.caption_id'),''),nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.caption_template_id'),''),nullif(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.template_id'),''),'gbr-music-full'),
    (SELECT CASE WHEN count(DISTINCT r.template_id)=1 THEN min(r.template_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=g.id AND r.template_id<>'gbr-music-full')) caption_id,
   strftime('%Y-%m-%dT%H:%M:%fZ',coalesce(julianday(CASE WHEN length(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT)) IN (10,12) AND CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT) NOT GLOB '*[^0-9]*'
        THEN '20'||substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),1,2)||'-'||substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),3,2)||'-'||substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),5,2)||'T'||substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),7,2)||':'||substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),9,2)||':'||CASE WHEN length(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT))=12 THEN substr(CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT),11,2) ELSE '00' END||'Z'
        ELSE CAST(coalesce(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_timestamp'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.generation_datetime')) AS TEXT) END),julianday(CASE WHEN length(g.generation_timestamp) IN (10,12) AND g.generation_timestamp NOT GLOB '*[^0-9]*'
        THEN '20'||substr(g.generation_timestamp,1,2)||'-'||substr(g.generation_timestamp,3,2)||'-'||substr(g.generation_timestamp,5,2)||'T'||substr(g.generation_timestamp,7,2)||':'||substr(g.generation_timestamp,9,2)||':'||CASE WHEN length(g.generation_timestamp)=12 THEN substr(g.generation_timestamp,11,2) ELSE '00' END||'Z'
        ELSE g.generation_timestamp END),julianday(CASE WHEN length(g.created_at) IN (10,12) AND g.created_at NOT GLOB '*[^0-9]*'
        THEN '20'||substr(g.created_at,1,2)||'-'||substr(g.created_at,3,2)||'-'||substr(g.created_at,5,2)||'T'||substr(g.created_at,7,2)||':'||substr(g.created_at,9,2)||':'||CASE WHEN length(g.created_at)=12 THEN substr(g.created_at,11,2) ELSE '00' END||'Z'
        ELSE g.created_at END),julianday(CASE WHEN length(t.created_at) IN (10,12) AND t.created_at NOT GLOB '*[^0-9]*'
        THEN '20'||substr(t.created_at,1,2)||'-'||substr(t.created_at,3,2)||'-'||substr(t.created_at,5,2)||'T'||substr(t.created_at,7,2)||':'||substr(t.created_at,9,2)||':'||CASE WHEN length(t.created_at)=12 THEN substr(t.created_at,11,2) ELSE '00' END||'Z'
        ELSE t.created_at END))) created_at,
   coalesce(identity_song.title,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.title'),s.title) title,
   coalesce(identity_caption.style,nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.style'),''),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.style'),s.genre) style,
   coalesce(identity_caption.root,CASE WHEN json_type(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.cluster') IN ('text','null') THEN json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.cluster') ELSE s.cluster END) cluster,
   coalesce(json_extract(CASE WHEN json_valid(identity_variant.metadata_json) THEN identity_variant.metadata_json ELSE '{}' END,'$.do_not_release'),0) do_not_release,
   coalesce(p.status,'not_selected') publication_status,
   coalesce(d.rejected,0) global_rejected,d.rejected disposition,
   EXISTS(SELECT 1 FROM gbr_cloud_pending_publish pp WHERE pp.generation_id=t.generation_id) publish_pending,
   EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=t.generation_id) OR EXISTS(SELECT 1 FROM gbr_recording_opus op WHERE op.generation_id=t.generation_id) archived,
   CASE WHEN c.source_asset<>'' THEN 0
     WHEN EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=t.generation_id) OR EXISTS(SELECT 1 FROM gbr_recording_opus op WHERE op.generation_id=t.generation_id) THEN 1
     WHEN EXISTS(SELECT 1 FROM gbr_cloud_projects cp JOIN gbr_cloud_assets ca ON ca.id=cp.source_asset AND ca.sha256=cp.source_sha256 JOIN gbr_cloud_objects co ON co.sha256=ca.sha256 WHERE cp.source_sha256=c.source_sha256 AND c.source_sha256<>'' AND cp.source_asset<>'' AND cp.manifest_key<>'' AND cp.generation_id<>c.generation_id) THEN 2
     WHEN EXISTS(SELECT 1 FROM gbr_recording_sources r WHERE r.generation_id=t.generation_id) THEN 3
     ELSE 4 END source_rank,
   (SELECT max(priority) FROM gbr_cloud_generation_queue WHERE generation_id=g.id OR run_id IN (SELECT run_id FROM generation_output_links WHERE review_generation_id=g.id)) diffusion_priority,
   (EXISTS(SELECT 1 FROM reviews rated WHERE rated.audio_id=g.audio_id)
    OR EXISTS(SELECT 1 FROM gbr_cloud_take_reviews rated WHERE rated.generation_id=g.id AND
      json_type(rated.review_json,'$.audio_quality')='integer' AND json_extract(rated.review_json,'$.audio_quality') BETWEEN 0 AND 5 AND json_type(rated.review_json,'$.composition')='integer' AND json_extract(rated.review_json,'$.composition') BETWEEN 0 AND 5 AND json_type(rated.review_json,'$.consistency')='integer' AND json_extract(rated.review_json,'$.consistency') BETWEEN 0 AND 5 AND json_type(rated.review_json,'$.realism')='integer' AND json_extract(rated.review_json,'$.realism') BETWEEN 0 AND 5)) fully_rated
 FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id)
 JOIN generations g ON g.id=t.generation_id JOIN songs s ON s.id=g.song_id JOIN audio a ON a.id=g.audio_id
 LEFT JOIN generation_metadata m ON m.generation_id=g.id
 LEFT JOIN gbr_catalogue_recording_assignments identity_assignment ON identity_assignment.generation_id=g.id
    LEFT JOIN gbr_catalogue_recording_parents identity_parent ON identity_parent.generation_id=g.id
    LEFT JOIN catalogue_songs identity_song ON identity_song.song_id=CAST(coalesce(t.song_key,identity_parent.song_key,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_key'),json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.song_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.song_id'),'local-'||g.song_id) AS TEXT)
    LEFT JOIN catalogue_variants identity_variant ON identity_variant.song_id=identity_song.song_id AND identity_variant.variant_id=CAST(coalesce(identity_assignment.variant_key,json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.variant_id'),json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.variant_id'),
    (SELECT CASE WHEN count(DISTINCT r.variant_id)=1 THEN min(r.variant_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=g.id)) AS TEXT)
    LEFT JOIN gbr_catalogue_caption_identity identity_caption ON identity_caption.caption_id=coalesce(nullif(identity_assignment.caption_id,''),
    (SELECT CASE WHEN count(DISTINCT rc.caption_id)=1 THEN min(rc.caption_id) END FROM generation_output_links l JOIN gbr_catalogue_run_captions rc ON rc.run_id=l.run_id WHERE l.review_generation_id=g.id),
    nullif(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.caption_id'),''),nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.caption_template_id'),''),nullif(nullif(json_extract(CASE WHEN json_valid(m.parsed_json) THEN m.parsed_json ELSE '{}' END,'$.template_id'),''),'gbr-music-full'),
    (SELECT CASE WHEN count(DISTINCT r.template_id)=1 THEN min(r.template_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id=g.id AND r.template_id<>'gbr-music-full'))
 LEFT JOIN publishing_selection p ON p.generation_id=g.id
 LEFT JOIN gbr_cloud_library_dispositions d ON d.generation_id=g.id
 WHERE coalesce(p.status,'not_selected') NOT IN ('rejected','published','withdrawn')
   AND coalesce(d.rejected,0)=0
   AND coalesce(json_extract(CASE WHEN json_valid(c.source_json) THEN c.source_json ELSE '{}' END,'$.recording.released_audio'),0)=0
   AND NOT EXISTS(SELECT 1 FROM generations pg JOIN publishing_selection pp ON pp.generation_id=pg.id WHERE pg.audio_id=g.audio_id AND pp.status='published')
   AND NOT EXISTS(SELECT 1 FROM gbr_cloud_research_results x WHERE x.generation_id=g.id)
   AND (c.source_asset<>'' OR EXISTS(SELECT 1 FROM gbr_cloud_projects cp JOIN gbr_cloud_assets ca ON ca.id=cp.source_asset JOIN gbr_cloud_objects co ON co.sha256=ca.sha256 WHERE cp.source_sha256=c.source_sha256 AND c.source_sha256<>'')
       OR EXISTS(SELECT 1 FROM gbr_recording_sources sr WHERE sr.generation_id=g.id)
       OR EXISTS(SELECT 1 FROM gbr_recording_archives ar WHERE ar.generation_id=g.id)
       OR EXISTS(SELECT 1 FROM gbr_recording_opus op WHERE op.generation_id=g.id))
   AND (t.shared=1 OR NOT EXISTS(SELECT 1 FROM gbr_cloud_review_conflict_dismissals x WHERE x.audio_id=g.audio_id))
), members AS (
 SELECT 'simon' username,'owner' role
 UNION ALL SELECT username,role FROM gbr_cloud_member_profiles
 WHERE enabled=1 AND username<>'simon'
 AND (role='studio' OR EXISTS(SELECT 1 FROM json_each(permissions_json) WHERE value IN ('review','flag','prepare','publish','edit_published')))
)
SELECT u.username,b.generation_id,b.song_key,b.shared,b.pcm_key,b.cursor,b.source_rank,b.caption_id,
 json_object('generation_id',b.generation_id,'audio_key',b.audio_id,'song_key',b.song_key,'shared',b.shared,'cursor',b.cursor,
 'title',b.title,'variant_key',b.variant_key,'variant_name',b.variant_name,'caption_id',b.caption_id,
 'style',b.style,'cluster',b.cluster,'created_at',b.created_at,'duration',b.duration,
 'source_availability',CASE b.source_rank WHEN 0 THEN 'cloud' WHEN 1 THEN 'archive' WHEN 2 THEN 'cloud_copy' WHEN 3 THEN 'local' ELSE 'offline' END,
 'archived',b.archived,'diffusion_priority',b.diffusion_priority,'do_not_release',b.do_not_release,
 'publication_status',b.publication_status,'publish_pending',b.publish_pending,
 'fully_rated',b.fully_rated,'review',NULL,'review_revision',NULL,
 'bookmarked',coalesce(q.bookmarked,EXISTS(SELECT 1 FROM bookmarks bm JOIN reviewers v ON v.id=bm.reviewer_id WHERE bm.generation_id=b.generation_id AND v.name_key=u.username)),
 'skipped',0,'rejected',0,
 'label_flagged',EXISTS(SELECT 1 FROM gbr_cloud_label_flags f WHERE f.generation_id=b.generation_id AND f.username=u.username AND f.resolved_at IS NULL),
 'label_reviewers',json(CASE WHEN u.role IN ('owner','studio') THEN (SELECT json_group_array(coalesce(mp.display_name,f.username)) FROM gbr_cloud_label_flags f LEFT JOIN gbr_cloud_member_profiles mp ON mp.username=f.username WHERE f.generation_id=b.generation_id AND f.resolved_at IS NULL) ELSE '[]' END)
 ) payload
FROM candidates b CROSS JOIN members u
LEFT JOIN gbr_cloud_review_queue q ON q.generation_id=b.generation_id AND q.username=u.username
WHERE (u.role IN ('owner','studio') OR (b.shared=1 AND EXISTS(SELECT 1 FROM gbr_cloud_member_tracks mt WHERE mt.username=u.username AND mt.song_key=b.song_key)))
 AND coalesce(q.skipped,0)=0 AND coalesce(b.disposition,q.rejected,0)=0
 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_take_reviews tr WHERE tr.generation_id=b.generation_id AND tr.username=u.username)
 AND NOT EXISTS(SELECT 1 FROM reviews r JOIN reviewers v ON v.id=r.reviewer_id WHERE r.audio_id=b.audio_id AND v.name_key=u.username);

-- Deleting a dirty marker atomically replaces only that recording's worklist
-- rows. A failed statement rolls back the marker too, so it can be retried.
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_refresh AFTER DELETE ON gbr_pending_review_dirty
BEGIN
 DELETE FROM gbr_pending_review WHERE generation_id=OLD.generation_id;
 INSERT INTO gbr_pending_review SELECT * FROM gbr_pending_review_projection WHERE generation_id=OLD.generation_id;
END;

-- Bounded resumable initial backfill and subsequent incremental maintenance.
-- Every tick walks a primary-key range and refreshes at most 128 recordings.
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_tick AFTER UPDATE OF tick ON gbr_pending_review_state
BEGIN
 INSERT INTO gbr_pending_review_dirty
 SELECT generation_id FROM gbr_cloud_review_takes WHERE OLD.complete=0 AND generation_id>OLD.cursor ORDER BY generation_id LIMIT 128 ON CONFLICT(generation_id) DO NOTHING;
 UPDATE gbr_pending_review_state SET cursor=coalesce(
   (SELECT max(generation_id) FROM (SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id>OLD.cursor ORDER BY generation_id LIMIT 128)),OLD.cursor)
 WHERE id=1 AND complete=0;
 UPDATE gbr_pending_review_state SET complete=1 WHERE id=1 AND complete=0 AND NOT EXISTS(SELECT 1 FROM gbr_cloud_review_takes WHERE generation_id>gbr_pending_review_state.cursor);
 DELETE FROM gbr_pending_review_dirty WHERE generation_id IN (SELECT generation_id FROM gbr_pending_review_dirty ORDER BY generation_id LIMIT 128);
END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_takes_insert AFTER INSERT ON gbr_cloud_review_takes
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_takes_update AFTER UPDATE OF song_key,shared,created_at ON gbr_cloud_review_takes
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_takes_delete AFTER DELETE ON gbr_cloud_review_takes
BEGIN INSERT INTO gbr_pending_review_dirty SELECT OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_metadata_insert AFTER INSERT ON generation_metadata
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_metadata_update AFTER UPDATE OF parsed_json ON generation_metadata
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_metadata_delete AFTER DELETE ON generation_metadata
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_assignments_insert AFTER INSERT ON gbr_catalogue_recording_assignments
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_assignments_update AFTER UPDATE OF variant_key,caption_id ON gbr_catalogue_recording_assignments
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_assignments_delete AFTER DELETE ON gbr_catalogue_recording_assignments
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_parents_insert AFTER INSERT ON gbr_catalogue_recording_parents
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_parents_update AFTER UPDATE OF song_key ON gbr_catalogue_recording_parents
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_recording_parents_delete AFTER DELETE ON gbr_catalogue_recording_parents
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_take_reviews_insert AFTER INSERT ON gbr_cloud_take_reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_take_reviews_update AFTER UPDATE OF review_json,username ON gbr_cloud_take_reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_take_reviews_delete AFTER DELETE ON gbr_cloud_take_reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_queue_insert AFTER INSERT ON gbr_cloud_review_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_queue_update AFTER UPDATE OF bookmarked,skipped,rejected ON gbr_cloud_review_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_queue_delete AFTER DELETE ON gbr_cloud_review_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_library_dispositions_insert AFTER INSERT ON gbr_cloud_library_dispositions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_library_dispositions_update AFTER UPDATE OF rejected ON gbr_cloud_library_dispositions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_library_dispositions_delete AFTER DELETE ON gbr_cloud_library_dispositions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_pending_publish_insert AFTER INSERT ON gbr_cloud_pending_publish
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_pending_publish_update AFTER UPDATE OF username ON gbr_cloud_pending_publish
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_pending_publish_delete AFTER DELETE ON gbr_cloud_pending_publish
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_label_flags_insert AFTER INSERT ON gbr_cloud_label_flags
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_label_flags_update AFTER UPDATE OF resolved_at,username ON gbr_cloud_label_flags
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_label_flags_delete AFTER DELETE ON gbr_cloud_label_flags
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_archives_insert AFTER INSERT ON gbr_recording_archives
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_archives_update AFTER UPDATE OF generation_id ON gbr_recording_archives
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_archives_delete AFTER DELETE ON gbr_recording_archives
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_opus_insert AFTER INSERT ON gbr_recording_opus
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_opus_update AFTER UPDATE OF generation_id ON gbr_recording_opus
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_opus_delete AFTER DELETE ON gbr_recording_opus
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_sources_insert AFTER INSERT ON gbr_recording_sources
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_sources_update AFTER UPDATE OF generation_id,device_id ON gbr_recording_sources
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_recording_sources_delete AFTER DELETE ON gbr_recording_sources
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_research_results_insert AFTER INSERT ON gbr_cloud_research_results
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_research_results_update AFTER UPDATE OF generation_id ON gbr_cloud_research_results
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_research_results_delete AFTER DELETE ON gbr_cloud_research_results
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_bookmarks_insert AFTER INSERT ON bookmarks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_bookmarks_update AFTER UPDATE OF generation_id,reviewer_id ON bookmarks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_bookmarks_delete AFTER DELETE ON bookmarks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generations_insert AFTER INSERT ON generations
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generations_update AFTER UPDATE OF audio_id,song_id,generation_timestamp,created_at ON generations
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generations_delete AFTER DELETE ON generations
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_reviews_insert AFTER INSERT ON reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_reviews_update AFTER UPDATE OF audio_id,reviewer_id ON reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.audio_id UNION SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_reviews_delete AFTER DELETE ON reviews
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_conflict_dismissals_insert AFTER INSERT ON gbr_cloud_review_conflict_dismissals
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_conflict_dismissals_update AFTER UPDATE OF audio_id ON gbr_cloud_review_conflict_dismissals
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.audio_id UNION SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_review_conflict_dismissals_delete AFTER DELETE ON gbr_cloud_review_conflict_dismissals
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.audio_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_publishing_selection_insert AFTER INSERT ON publishing_selection
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=NEW.generation_id) ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_publishing_selection_update AFTER UPDATE OF status ON publishing_selection
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=NEW.generation_id) UNION SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=OLD.generation_id) ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_publishing_selection_delete AFTER DELETE ON publishing_selection
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=(SELECT audio_id FROM generations WHERE id=OLD.generation_id) ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_audio_insert AFTER INSERT ON audio
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_audio_update AFTER UPDATE OF pcm_sha256,duration ON audio
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=NEW.id UNION SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_audio_delete AFTER DELETE ON audio
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.audio_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_songs_insert AFTER INSERT ON songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.song_id=NEW.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_songs_update AFTER UPDATE OF title,genre,cluster ON songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.song_id=NEW.id UNION SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.song_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_songs_delete AFTER DELETE ON songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generations g JOIN gbr_cloud_review_takes t ON t.generation_id=g.id WHERE g.song_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_projects_insert AFTER INSERT ON gbr_cloud_projects
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id) WHERE c.source_sha256=NEW.source_sha256 AND NEW.source_sha256<>'' UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_projects_update AFTER UPDATE OF source_sha256,source_asset,source_json,manifest_key ON gbr_cloud_projects
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id) WHERE c.source_sha256=NEW.source_sha256 AND NEW.source_sha256<>'' UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id) WHERE c.source_sha256=OLD.source_sha256 AND OLD.source_sha256<>'' UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_projects_delete AFTER DELETE ON gbr_cloud_projects
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_projects c USING(generation_id) WHERE c.source_sha256=OLD.source_sha256 AND OLD.source_sha256<>'' UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_output_links_insert AFTER INSERT ON generation_output_links
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.review_generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_output_links_update AFTER UPDATE OF review_generation_id,run_id ON generation_output_links
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.review_generation_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.review_generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_output_links_delete AFTER DELETE ON generation_output_links
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.review_generation_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_queue_insert AFTER INSERT ON gbr_cloud_generation_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_queue_update AFTER UPDATE OF generation_id,priority ON gbr_cloud_generation_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=NEW.generation_id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.run_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_queue_delete AFTER DELETE ON gbr_cloud_generation_queue
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE generation_id=OLD.generation_id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_runs_insert AFTER INSERT ON generation_runs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_runs_update AFTER UPDATE OF variant_id,template_id ON generation_runs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_generation_runs_delete AFTER DELETE ON generation_runs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_run_captions_insert AFTER INSERT ON gbr_catalogue_run_captions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_run_captions_update AFTER UPDATE OF caption_id ON gbr_catalogue_run_captions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=NEW.run_id UNION SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_run_captions_delete AFTER DELETE ON gbr_catalogue_run_captions
BEGIN INSERT INTO gbr_pending_review_dirty SELECT t.generation_id FROM generation_output_links l JOIN gbr_cloud_review_takes t ON t.generation_id=l.review_generation_id WHERE l.run_id=OLD.run_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_songs_insert AFTER INSERT ON catalogue_songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_songs_update AFTER UPDATE OF title ON catalogue_songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_songs_delete AFTER DELETE ON catalogue_songs
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_variants_insert AFTER INSERT ON catalogue_variants
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_variants_update AFTER UPDATE OF metadata_json ON catalogue_variants
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_id UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_variants_delete AFTER DELETE ON catalogue_variants
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_caption_identity_insert AFTER INSERT ON gbr_catalogue_caption_identity
BEGIN INSERT INTO gbr_pending_review_dirty SELECT DISTINCT generation_id FROM gbr_pending_review WHERE caption_id=NEW.caption_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_caption_identity_update AFTER UPDATE OF root,style,version ON gbr_catalogue_caption_identity
BEGIN INSERT INTO gbr_pending_review_dirty SELECT DISTINCT generation_id FROM gbr_pending_review WHERE caption_id=NEW.caption_id UNION SELECT DISTINCT generation_id FROM gbr_pending_review WHERE caption_id=OLD.caption_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_catalogue_caption_identity_delete AFTER DELETE ON gbr_catalogue_caption_identity
BEGIN INSERT INTO gbr_pending_review_dirty SELECT DISTINCT generation_id FROM gbr_pending_review WHERE caption_id=OLD.caption_id ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_tracks_insert AFTER INSERT ON gbr_cloud_member_tracks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_key AND shared=1 ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_tracks_update AFTER UPDATE ON gbr_cloud_member_tracks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=NEW.song_key AND shared=1 UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_key AND shared=1 ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_tracks_delete AFTER DELETE ON gbr_cloud_member_tracks
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE song_key=OLD.song_key AND shared=1 ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_profiles_insert AFTER INSERT ON gbr_cloud_member_profiles
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE NEW.role='studio'
 UNION SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_member_tracks mt ON mt.song_key=t.song_key WHERE t.shared=1 AND mt.username=NEW.username
 UNION SELECT generation_id FROM gbr_pending_review WHERE username=NEW.username ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_profiles_update AFTER UPDATE OF role,enabled,permissions_json ON gbr_cloud_member_profiles
WHEN OLD.role IS NOT NEW.role OR OLD.enabled IS NOT NEW.enabled OR OLD.permissions_json IS NOT NEW.permissions_json
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE NEW.role='studio'
 UNION SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_member_tracks mt ON mt.song_key=t.song_key WHERE t.shared=1 AND mt.username=NEW.username
 UNION SELECT generation_id FROM gbr_pending_review WHERE username=NEW.username UNION SELECT generation_id FROM gbr_cloud_review_takes WHERE OLD.role='studio'
 UNION SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_member_tracks mt ON mt.song_key=t.song_key WHERE t.shared=1 AND mt.username=OLD.username
 UNION SELECT generation_id FROM gbr_pending_review WHERE username=OLD.username ON CONFLICT(generation_id) DO NOTHING; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_dirty_member_profiles_delete AFTER DELETE ON gbr_cloud_member_profiles
BEGIN INSERT INTO gbr_pending_review_dirty SELECT generation_id FROM gbr_cloud_review_takes WHERE OLD.role='studio'
 UNION SELECT t.generation_id FROM gbr_cloud_review_takes t JOIN gbr_cloud_member_tracks mt ON mt.song_key=t.song_key WHERE t.shared=1 AND mt.username=OLD.username
 UNION SELECT generation_id FROM gbr_pending_review WHERE username=OLD.username ON CONFLICT(generation_id) DO NOTHING; END;

-- Completed reviews are removed immediately in the same ledger transaction.
-- The dirty refresh also reconciles aliases, resets and other reviewer states.
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_complete AFTER INSERT ON gbr_cloud_take_reviews
BEGIN DELETE FROM gbr_pending_review WHERE generation_id=NEW.generation_id AND username=NEW.username; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_legacy_complete AFTER INSERT ON reviews
BEGIN DELETE FROM gbr_pending_review WHERE username=(SELECT name_key FROM reviewers WHERE id=NEW.reviewer_id)
 AND generation_id IN (SELECT id FROM generations WHERE audio_id=NEW.audio_id); END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_skip_insert AFTER INSERT ON gbr_cloud_review_queue WHEN NEW.skipped=1
BEGIN DELETE FROM gbr_pending_review WHERE generation_id=NEW.generation_id AND username=NEW.username; END;
CREATE TRIGGER IF NOT EXISTS gbr_pending_review_skip_update AFTER UPDATE OF skipped ON gbr_cloud_review_queue WHEN NEW.skipped=1
BEGIN DELETE FROM gbr_pending_review WHERE generation_id=NEW.generation_id AND username=NEW.username; END;

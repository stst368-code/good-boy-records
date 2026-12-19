import csv
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt, StrictBool, ConfigDict
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .config import Config, password_ok
from .exports import dataset, publishing_manifest, validation
from .service import Service, Conflict
from . import tags as review_tags
from . import filtering
from .review_transfer import restore as import_reviews
from .util import atomic_text, now, dumps, inside

STATIC = Path(__file__).parent / "_static"


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReviewBody(StrictBody):
    audio_quality: StrictInt = Field(ge=0, le=5)
    composition: StrictInt = Field(ge=0, le=5)
    consistency: StrictInt = Field(ge=0, le=5)
    realism: StrictInt = Field(ge=0, le=5)
    mode: Literal["full", "fast", "quick", "standard", "range", "mixed"]
    expected_review_id: str | None = None
    listening: dict = Field(default_factory=dict)
    reassessment: bool = False
    reason: str | None = Field(default=None, max_length=20000)
    distribution: StrictBool | None = None
    bookmarked: StrictBool | None = None
    rejected: StrictBool | None = None
    expected_publishing_status: str | None = None
    submission_id: str | None = Field(default=None, min_length=1, max_length=100)
    tags: list[dict[str, str]] | None = Field(default=None, max_length=200)


class FlagsBody(StrictBody):
    distribution: StrictBool | None = None
    bookmarked: StrictBool | None = None
    rejected: StrictBool | None = None
    expected_publishing_status: str | None = None


class ReviewBatch(StrictBody):
    action: Literal['cloud_review','reject']
    ids: list[str] = Field(min_length=1,max_length=100)


class ReviewImportBody(StrictBody):
    payload: dict


class OpenBody(StrictBody):
    generation_id: str


class QueueBody(StrictBody):
    order: Literal["random", "alphabetical", "date"] = "random"
    direction: Literal["asc", "desc"] = "asc"
    song: str = ""
    genre: str = ""
    titles: list[str] = Field(default_factory=list, max_length=10000)
    clusters: list[str] = Field(default_factory=list, max_length=10000)
    genres: list[str] = Field(default_factory=list, max_length=10000)
    directory: str = ""
    return_skipped: bool = False


class SettingsBody(StrictBody):
    input_directories: list[str]
    archive_directory: str
    quick_seconds: float = Field(ge=5, le=120)
    standard_seconds: float = Field(ge=10, le=300)
    scan_interval_seconds: int = Field(ge=5, le=3600)
    fade_ms: int = Field(ge=0, le=150)
    fast_seconds: float = Field(default=10, ge=5, le=30)
    transition_sensitivity: Literal["sensitive", "balanced", "conservative"] = "balanced"
    reservation_queue_ahead: StrictInt = Field(default=2, ge=0, le=10)
    reservation_seconds: StrictInt = Field(default=180, ge=30, le=3600)


class CacheBody(StrictBody):
    older_than_days: StrictInt = Field(default=7, ge=1, le=3650)
    dry_run: StrictBool = True


class ReviewerBody(StrictBody):
    name: str = Field(max_length=100)


class HeartbeatBody(StrictBody):
    current_id: str | None = None


class PrefetchBody(StrictBody):
    current_id: str
    mode: Literal["fast", "quick", "standard", "full"] = "quick"
    format: Literal["flac", "wav"] = "flac"


class LoginBody(StrictBody):
    password: str = Field(max_length=256)


class StudioPairBody(StrictBody):
    code: str = Field(pattern=r'^\d{6}$')


class PublishingBody(StrictBody):
    status: Literal["not_selected", "selected", "published", "passed", "withdrawn", "rejected"]
    external_reference: str | None = Field(default=None, max_length=2000)


class ComparisonBody(StrictBody):
    generation_a: str
    generation_b: str


class PreferenceBody(StrictBody):
    preferred: Literal["a", "b", "tie"]


def create_app(config_path, start_worker=True, database_path=None):
    config = Config(config_path)
    if database_path is not None:
        config.values["database_path"] = str(Path(database_path).resolve())
        config.validate()
    service = Service(config)
    secret_path = config.data / "session.secret"
    if not secret_path.exists():
        atomic_text(secret_path, secrets.token_hex(32))
        try:
            secret_path.chmod(0o600)
        except OSError:
            pass
    secret = secret_path.read_text(encoding="utf-8").encode()
    from .mobile import StudioDevices
    studio_devices = StudioDevices(config, secret)
    attempts = {}

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            service.start()
            app.state.generation.dispatcher.start()
            app.state.generation.runpod.start()
            app.state.generation.submissions.start()
            app.state.cloud.start()
        yield
        app.state.cloud.close()
        app.state.generation.submissions.close()
        app.state.publisher.close()
        app.state.generation.runpod.close()
        app.state.generation.dispatcher.close()
        service.close()

    app = FastAPI(title="GBR", version="1.6.2", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.service = service
    hosts = {"127.0.0.1", "localhost", "::1", socket.gethostname(), *config.values["allowed_hosts"]}
    host_addresses = {'127.0.0.1', '::1', 'testclient'}
    try:
        discovered = socket.gethostbyname_ex(socket.gethostname())[2]
        hosts.update(discovered)
        host_addresses.update(discovered)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            own_address = sock.getsockname()[0]
            hosts.add(own_address)
            host_addresses.add(own_address)
    except OSError:
        pass
    if config.values["host"] not in ("0.0.0.0", "::"):
        hosts.add(config.values["host"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(hosts))

    def local(request):
        if request.client is None:
            return False
        address = request.client.host
        try:
            ip = ipaddress.ip_address(address)
            if getattr(ip, 'ipv4_mapped', None):
                address = str(ip.ipv4_mapped)
            if ip.is_loopback:
                return True
        except ValueError:
            pass
        return address in host_addresses

    def authenticated(request):
        if config.local_only and not config.values["password_hash"] and local(request):
            return True
        token = request.cookies.get("gbr_session", "")
        if token:
            try:
                expires, signature = token.split(".", 1)
                message = (expires + "|" + config.values["password_hash"]).encode()
                return int(expires) > time.time() and hmac.compare_digest(signature, hmac.new(secret, message, hashlib.sha256).hexdigest())
            except ValueError:
                return False
        return False

    def studio_access(request):
        return authenticated(request) and (local(request) or studio_devices.valid(request.cookies.get('gbr_studio', '')))

    @app.middleware("http")
    async def security(request, call_next):
        if request.url.path.startswith("/api/"):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if request.headers.get("x-gbr-request") != "1" or request.headers.get("sec-fetch-site") == "cross-site" or (origin and urlparse(origin).netloc != request.url.netloc):
                    return JSONResponse({"detail": "Same-origin request header required"}, status_code=403)
                limit = 64 * 1024 * 1024 if request.url.path == '/api/import/reviews' else 100000
                if request.url.path.startswith('/api/preparation/projects/') and request.url.path.endswith('/artwork/import'):
                    limit = 14 * 1024 * 1024 + 1024
                elif request.url.path == '/api/writing/roster':
                    limit = 12 * 1024 * 1024
                elif request.url.path.startswith('/api/preparation/projects/') and request.url.path.endswith(('/editorial/lyric_edit','/song-project','/alignment-preview')):
                    limit = 8 * 1024 * 1024
                elif request.url.path == '/api/preparation/sounds/import':
                    limit = 32 * 1024 * 1024
                elif request.url.path.startswith('/api/preparation/projects/') and '/video/zones/' in request.url.path and request.url.path.endswith('/import'):
                    limit = 128 * 1024 * 1024
                elif request.url.path.startswith('/api/preparation/projects/') and request.url.path.endswith('/video'):
                    limit = 8 * 1024 * 1024
                elif request.url.path.startswith('/api/processing-worker/tasks/') and request.url.path.endswith('/result'):
                    limit = 1024 ** 3
                elif request.url.path.startswith('/api/cloud/uploads/') and request.method=='PUT':
                    limit = 8 * 1024**2
                elif request.url.path in ('/api/censorship','/api/censorship/import-preview','/api/censorship/analyse'):
                    limit = 20 * 1024 * 1024
                if int(request.headers.get("content-length", "0")) > limit:
                    return JSONResponse({"detail": "Request too large"}, status_code=413)
            if request.url.path not in ("/api/bootstrap", "/api/login") and not request.url.path.startswith('/api/processing-worker/') and not authenticated(request):
                return JSONResponse({"detail": "Sign in required"}, status_code=401)
        cloud=getattr(app.state,'cloud',None)
        if cloud and cloud.handles(request.url.path):
            if not studio_access(request):return JSONResponse({'detail':'Pair this device for Studio access'},status_code=403)
            response=await cloud.proxy(request)
        else:response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev; media-src 'self' blob: https://pub-a5c11159f6144ae885f7795a5bf7086a.r2.dev; connect-src 'self'; frame-ancestors 'none'; object-src 'none'"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/" or request.url.path.startswith(("/static/", "/tools/")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse({"detail": str(exc), "code": exc.code}, status_code=409)

    @app.exception_handler(ValueError)
    async def value_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(FileNotFoundError)
    async def missing_handler(request, exc):
        return JSONResponse({"detail": "Audio or cached file unavailable. Rescan or retry from Settings."}, status_code=404)

    @app.exception_handler(KeyError)
    async def key_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.get("/api/bootstrap")
    def bootstrap(request: Request, include_directories: bool = True):
        signed_in = authenticated(request)
        reviewer = service.queues.identity(request.headers.get("x-gbr-reviewer")) if signed_in else None
        session = service.db.one("SELECT order_by,direction,filters_json FROM sessions WHERE reviewer_id=?", (reviewer["id"],)) if reviewer else None
        inputs = config.inputs if signed_in and include_directories else []
        directories = [str(p) for p in inputs]
        queue_directories = set(directories)
        if inputs:
            for row in service.db.all('SELECT DISTINCT original_directory FROM generations'):
                folder = Path(row['original_directory']).resolve()
                for root in inputs:
                    if folder.is_relative_to(root):
                        while folder != root:
                            queue_directories.add(str(folder))
                            folder = folder.parent
        queue_directories = sorted(queue_directories)
        return {"authenticated": signed_in, "can_configure": studio_access(request),
                "can_manage_host": signed_in and local(request), "queue": session,
                "cloud": app.state.cloud.status() if studio_access(request) else {'configured':False},
                "reviewer": reviewer, "reviewers": service.queues.names() if signed_in else [],
                "library_available": studio_access(request) and app.state.preparation.enabled,
                "heartbeat_seconds": min(10, config.values["reservation_seconds"] // 3),
                "input_directories": directories,
                "queue_directories": queue_directories,
                "review_tags": review_tags.definitions(service.db) if signed_in else [],
                "durations": {m: config.values[m + "_seconds"] for m in ("fast", "quick", "standard")}}

    def reviewer_id(request):
        reviewer = service.queues.identity(request.headers.get("x-gbr-reviewer"))
        if not reviewer:
            raise HTTPException(428, "Choose your reviewer name before continuing")
        return reviewer["id"]

    from . import defects
    from .defects import Assessment
    defects.install(service.db)

    @app.get('/api/tracks/{gid}/defects')
    def review_defects(gid:str,request:Request):
        return defects.get(service.db,gid,reviewer_id(request))

    @app.post('/api/tracks/{gid}/defects')
    def save_review_defects(gid:str,body:Assessment,request:Request):
        return defects.save(service.db,gid,reviewer_id(request),body)

    @app.post("/api/reviewer/select")
    def select_reviewer(body: ReviewerBody, request: Request):
        return {"reviewer": service.queues.select(body.name, request.headers.get("x-gbr-reviewer"))}

    @app.post("/api/reviewer/heartbeat")
    def heartbeat(body: HeartbeatBody, request: Request, include_counts: bool = True):
        return service.queues.heartbeat(reviewer_id(request), body.current_id, include_counts)

    @app.post("/api/login")
    def login(body: LoginBody, request: Request):
        ip = request.client.host
        history = [x for x in attempts.get(ip, []) if x > time.monotonic() - 300]
        if len(history) >= 10:
            raise HTTPException(429, "Too many attempts; wait five minutes")
        history.append(time.monotonic())
        attempts[ip] = history
        if not config.values["password_hash"] or not password_ok(body.password, config.values["password_hash"]):
            raise HTTPException(401, "Incorrect password")
        attempts.pop(ip, None)
        expiry = str(int(time.time()) + 7 * 86400)
        signature = hmac.new(secret, (expiry + "|" + config.values["password_hash"]).encode(), hashlib.sha256).hexdigest()
        response = JSONResponse({"authenticated": True})
        response.set_cookie("gbr_session", expiry + "." + signature, max_age=7 * 86400, httponly=True, secure=request.url.scheme == "https", samesite="strict")
        return response

    @app.post("/api/logout")
    def logout():
        response = JSONResponse({"signed_out": True})
        response.delete_cookie("gbr_session")
        response.delete_cookie('gbr_studio')
        return response

    @app.get("/api/queue/next")
    def next_track(request: Request, include_preview: bool = False, include_counts: bool = True):
        result = service.next(reviewer_id=reviewer_id(request), include_counts=include_counts)
        with_sampling(result["track"])
        if include_preview:
            result["preview"] = track_preview(result["track"]["id"]) if result["track"] else None
        return result

    @app.get("/api/queue/browse")
    def browse_queue(request: Request, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)):
        return service.queues.browse(reviewer_id(request), offset, limit)

    @app.post("/api/queue/prefetch")
    def prefetch(body: PrefetchBody, request: Request):
        rid = reviewer_id(request)
        gid = service.queues.prefetch_target(rid, body.current_id)
        if rid == service.default_reviewer_id:
            service.prefetched_id = gid
        if not gid:
            return {"prepared": False}
        try:
            service.playback.render(gid, body.mode, body.format)
        except (ValueError, FileNotFoundError, KeyError):
            return {"prepared": False, "track_id": gid}
        return {"prepared": True, "track_id": gid}

    @app.post("/api/queue")
    def set_queue(body: QueueBody, request: Request):
        if body.directory and not any(inside(body.directory, p) for p in config.inputs):
            raise ValueError("Directory must be within a configured input directory")
        service.queue_settings(body.order, body.direction, body.model_dump(exclude={'order','direction','return_skipped'}), body.return_skipped, reviewer_id=reviewer_id(request))
        return {"saved": True}

    @app.get('/api/queue/counts')
    def queue_counts(request: Request, directory: str | None = None, song: str | None = None, genre: str | None = None):
        if directory and not any(inside(directory, p) for p in config.inputs):
            raise ValueError('Directory must be within a configured input directory')
        overrides = {k: v for k, v in {'directory': directory, 'song': song, 'genre': genre}.items() if v is not None}
        return service.queues.counts(reviewer_id(request), overrides)

    @app.post('/api/queue/counts')
    def preview_queue_counts(body: QueueBody, request: Request):
        if body.directory and not any(inside(body.directory, p) for p in config.inputs):
            raise ValueError('Directory must be within a configured input directory')
        return service.queues.counts(reviewer_id(request), body.model_dump(exclude={'order','direction','return_skipped'}))

    def filter_options(request, filters, scope, bucket, status, bookmarked):
        if filters.get('directory') and not any(inside(filters['directory'], p) for p in config.inputs):
            raise ValueError('Directory must be within a configured input directory')
        return filtering.options(service, reviewer_id(request), filters, scope, bucket, status, bookmarked)

    @app.get('/api/review/options')
    def review_options(request: Request, directory: str = '', scope: Literal['queue','selection','rated'] = 'queue',
                       bucket: str = '', status: str = '', bookmarked: bool = False):
        return filter_options(request, {'directory':directory}, scope, bucket, status, bookmarked)

    @app.post('/api/review/options')
    def scoped_review_options(body: QueueBody, request: Request, scope: Literal['queue','selection','rated'] = 'queue',
                              bucket: str = '', status: str = '', bookmarked: bool = False):
        return filter_options(request, body.model_dump(exclude={'order','direction','return_skipped'}), scope, bucket, status, bookmarked)

    @app.get("/api/queue/back")
    def previous_track(request: Request):
        rid = reviewer_id(request)
        session = service.db.one("SELECT previous_generation_id FROM sessions WHERE reviewer_id=?", (rid,))
        track = service.public_track(session["previous_generation_id"], correction=True, reviewer_id=rid) if session and session["previous_generation_id"] else None
        return {"track": with_sampling(track)}

    @app.get("/api/tracks/{gid}")
    def track(gid: str, request: Request, reassess: bool = False):
        result = service.public_track(gid, correction=reassess, reviewer_id=reviewer_id(request))
        if not result:
            raise HTTPException(404, "Recording not found")
        if reassess:
            result["reassessment"] = True
        return with_sampling(result)

    @app.post("/api/tracks/{gid}/review")
    def review(gid: str, body: ReviewBody, request: Request):
        return service.review(gid, {k: getattr(body, k) for k in ("audio_quality", "composition", "consistency", "realism")}, body.mode, body.expected_review_id, body.listening, body.reassessment, reviewer_id=reviewer_id(request), reason=body.reason, distribution=body.distribution, bookmarked=body.bookmarked, rejected=body.rejected, expected_publishing_status=body.expected_publishing_status, submission_id=body.submission_id, tags=body.tags)

    @app.get('/api/tracks/{gid}/flags')
    def flags(gid: str, request: Request):
        return service.track_flags(gid, reviewer_id(request))

    @app.post('/api/tracks/{gid}/flags')
    def save_flags(gid: str, body: FlagsBody, request: Request):
        return service.set_flags(gid, reviewer_id(request), body.distribution, body.bookmarked, body.expected_publishing_status, rejected=body.rejected)

    @app.post('/api/queue/open')
    def open_track(body: OpenBody, request: Request, include_counts: bool = True):
        result = service.queues.open(reviewer_id(request), body.generation_id, include_counts)
        with_sampling(result["track"])
        return result

    @app.get('/api/tracks/{gid}/reviews')
    def review_details(gid: str, request: Request):
        reviewer_id(request)
        g = service.db.one('SELECT audio_id FROM generations WHERE id=?', (gid,))
        if not g:
            raise KeyError('Recording not found')
        return {'reviews': service.db.all('SELECT * FROM review_dataset WHERE audio_id=? ORDER BY revision DESC', (g['audio_id'],))}

    @app.get('/api/review-tags/analytics')
    def tag_analytics(request: Request, group_by: str = '', reviewer: str | None = None):
        reviewer_id(request)
        return review_tags.statistics(service.db, [x.strip() for x in group_by.split(',') if x.strip()], reviewer)

    @app.post("/api/tracks/{gid}/skip")
    def skip(gid: str, request: Request):
        service.skip(gid, reviewer_id=reviewer_id(request))
        return {"skipped": True}

    def segments_for(analysis_id):
        return service.db.all("SELECT id,mode,ordinal,start,end FROM segments WHERE analysis_id=? ORDER BY mode,ordinal", (analysis_id,))

    def with_sampling(track):
        if track:
            analysis = service.db.one("SELECT id FROM analyses WHERE audio_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (track["audio_id"],))
            track["sampling"] = {"analysis_id": analysis["id"], "segments": segments_for(analysis["id"])} if analysis else None
        return track

    def technical_checks(analysis, events):
        from .triage import technical_triage, number
        if not analysis:
            return {"analysis_id": None, "measurements": {}, **technical_triage({})}
        try:
            metrics = json.loads(analysis["metrics_json"])
        except (TypeError, ValueError):
            metrics = {}
        if not isinstance(metrics, dict):
            metrics = {}
        measured = {key: number(metrics.get(key)) for key in ("integrated_lufs", "true_peak_dbtp_4x", "rms_dbfs", "clipped_fraction", "stereo_correlation", "channel_balance_db")}
        return {"analysis_id": analysis["id"], "measurements": measured, **technical_triage(metrics, events)}

    def track_preview(gid):
        g = service.db.one("SELECT audio_id FROM generations WHERE id=?", (gid,))
        if not g:
            raise KeyError("Recording not found")
        analysis = service.db.one("SELECT * FROM analyses WHERE audio_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (g["audio_id"],))
        events = service.db.all("SELECT id,type,start,end FROM audio_events WHERE analysis_id=? ORDER BY start", (analysis["id"],)) if analysis else []
        checks = technical_checks(analysis, events)
        if not analysis:
            return {"ready": False, "technical_checks": checks}
        if not Path(analysis["preview_path"]).is_file() or not Path(analysis["spectrogram_path"]).is_file():
            service.db.execute("UPDATE audio SET analysis_state='pending' WHERE id=?", (g["audio_id"],))
            return {"ready": False, "technical_checks": checks}
        data = json.loads(Path(analysis["preview_path"]).read_text(encoding="utf-8"))
        markers = [{key: event[key] for key in ("id", "start", "end")} for event in events]
        points = [marker for marker, event in zip(markers, events) if event["type"] == "structural_transition"]
        return {"ready": True, "duration": data["duration"], "waveform": data["waveform"], "channels": data["channels"],
                "markers": markers, "points": points, "segments": segments_for(analysis["id"]), "analysis_id": analysis["id"], "frequency_axis": data["frequency_axis"], "technical_checks": checks}

    @app.get("/api/tracks/{gid}/preview")
    def preview(gid: str):
        return track_preview(gid)

    @app.get("/api/tracks/{gid}/analysis-state")
    def analysis_state(gid: str):
        g = service.db.one("SELECT a.id,a.analysis_state FROM generations g JOIN audio a ON a.id=g.audio_id WHERE g.id=?", (gid,))
        if not g:
            raise KeyError("Recording not found")
        latest = service.db.one("SELECT id FROM analyses WHERE audio_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (g["id"],))
        return {"state": g["analysis_state"], "analysis_id": latest["id"] if latest else None}

    @app.get("/api/tracks/{gid}/spectrogram")
    def spectrogram(gid: str):
        row = service.db.one("SELECT an.spectrogram_path FROM generations g JOIN analyses an ON an.audio_id=g.audio_id WHERE g.id=? ORDER BY an.created_at DESC,an.rowid DESC LIMIT 1", (gid,))
        if not row:
            raise KeyError("Spectrogram still being prepared")
        return FileResponse(row["spectrogram_path"], media_type="image/png")

    @app.get("/api/playback/{gid}")
    def audio(gid: str, mode: Literal["full", "fast", "quick", "standard", "range"] = "full", format: Literal["flac", "wav"] = "flac",
              start: float | None = None, end: float | None = None, segment_id: str | None = None, analysis_id: str | None = None):
        path = service.playback.render(gid, mode, format, start, end, segment_id, analysis_id=analysis_id)
        return service.playback.response(path, media_type="audio/flac" if format == "flac" else "audio/wav")

    @app.get("/api/publishing")
    def candidates(request: Request, bucket: str = "5", status: str = "", song: str = "", limit: int = 100, offset: int = 0, bookmarked: bool = False,
                   titles: list[str] | None = Query(default=None,max_length=10000), clusters: list[str] | None = Query(default=None,max_length=10000), genres: list[str] | None = Query(default=None,max_length=10000)):
        rid = reviewer_id(request)
        limit, offset = max(1, min(limit, 300)), max(offset, 0)
        names = filtering.song_names(service)
        filters = filtering.prepare({'song':song,'titles':titles or [],'clusters':clusters or [],'genres':genres or []}, names)
        rows = [row for row in filtering.publishing_rows(service,rid,bucket,status,bookmarked,names,verify_media=False) if filtering.matches(row,filters)]
        rows.sort(key=lambda row:(row['title'].casefold(),row['generation_id']))
        page, has_more = filtering.available_page(service.db, rows, offset, limit)
        columns = ('generation_id','title','genre','song_id','publishing_status','external_reference','bucket','reviewer_id','review_id','audio_duration')
        items = [{key:row[key] for key in columns} for row in page]
        for item in items:
            own = service.db.one('SELECT r.id FROM latest_reviewer_reviews r JOIN generations g ON g.audio_id=r.audio_id WHERE g.id=? AND r.reviewer_id=?', (item['generation_id'], rid))
            item["can_reassess"] = bool(own)
            item.pop('reviewer_id')
            item['can_review'] = not item['review_id']
            item['flags'] = service.track_flags(item['generation_id'], rid)
        return {"items": items, "offset": offset, "has_more": has_more}

    @app.post("/api/publishing/{gid}")
    def publish_status(gid: str, body: PublishingBody, request: Request):
        # Existing Selection controls must not claim a web withdrawal while the
        # recording is still present in the public R2 catalogue.
        publisher=getattr(app.state,'publisher',None)
        if publisher and publisher.prep.enabled and body.status!='published':
            if service.db.one("SELECT 1 FROM processing_tasks WHERE generation_id=? AND kind='release_publish' AND status IN ('queued','running')",(gid,)):
                raise ValueError('Publication is active; wait before changing its distribution state')
            live=service.db.one("SELECT recipe_json FROM processing_tasks WHERE generation_id=? AND kind='release_publish' AND status IN ('done','failed','interrupted') ORDER BY rowid DESC LIMIT 1",(gid,))
            current=service.db.one('SELECT status FROM publishing_selection WHERE generation_id=?',(gid,))
            if live and current and (current['status']=='published' or body.status in {'withdrawn','not_selected','passed','rejected'}):
                require_host(request)
                try:publisher.start_withdraw(json.loads(live['recipe_json'])['prepared_id'])
                except Exception as exc:
                    from _gbr_preparation.publishing import error_text
                    raise HTTPException(400,error_text(exc)) from exc
        service.publishing(gid, body.status, body.external_reference)
        return {"saved": True}

    @app.get("/api/publishing-manifest")
    def manifest():
        return publishing_manifest(service.db)

    @app.post("/api/comparisons")
    def compare(body: ComparisonBody):
        return service.comparison(body.generation_a, body.generation_b)

    @app.get("/api/comparisons/{cid}/{slot}/audio")
    def compare_audio(cid: str, slot: Literal["a", "b"], format: Literal["flac", "wav"] = "flac"):
        c = service.comparisons.get(cid)
        if not c:
            raise KeyError("Comparison expired; start again")
        return service.playback.response(service.playback.render(c[slot], "full", format, match_lufs=c["target"]), media_type="audio/" + format)

    @app.post("/api/comparisons/{cid}/preference")
    def preference(cid: str, body: PreferenceBody):
        c = service.comparisons.get(cid)
        if not c:
            raise KeyError("Comparison expired")
        preferred = c[body.preferred] if body.preferred != "tie" else None
        service.db.execute("INSERT INTO preferences VALUES(?,?,?,?,?,?)", (uuid.uuid4().hex, c["a"], c["b"], preferred, c["target"], now()))
        return {"saved": True, "preferred_generation_id": preferred}

    def require_host(request):
        if not local(request):
            raise HTTPException(403, "Open Settings on the host computer to change directories")

    @app.get("/api/settings")
    def settings(request: Request):
        require_host(request)
        keys = ("input_directories", "archive_directory", "fast_seconds", "quick_seconds", "standard_seconds", "transition_sensitivity", "fade_ms", "scan_interval_seconds", "reservation_queue_ahead", "reservation_seconds")
        return {**{k: config.values[k] for k in keys}, "data_directory": str(config.data), "archive_resolved": str(config.archive),
                'archive_locked': bool(service.db.one('SELECT 1 FROM audio WHERE archive_path IS NOT NULL LIMIT 1'))}

    @app.get('/api/directories')
    def directories(request: Request, path: str | None = None):
        require_host(request)
        from .directories import listing
        return listing(config, path)

    @app.get('/api/playback-cache')
    def cache_report(request: Request):
        require_host(request)
        return service.playback.cache_report()

    @app.post('/api/playback-cache/cleanup')
    def cache_cleanup(body: CacheBody, request: Request):
        require_host(request)
        return service.playback.cleanup(body.older_than_days, body.dry_run)

    @app.post("/api/settings")
    def save_settings(body: SettingsBody, request: Request):
        require_host(request)
        with service.config_lock:
            proposed = {**config.values, **body.model_dump()}
            archive = config.resolve(proposed["archive_directory"])
            if inside(archive, config.data) or inside(config.data, archive):
                raise ValueError("Archive and application data must be separate directories")
            if any(archive == config.resolve(p) for p in body.input_directories):
                raise ValueError("Archive must differ from every input directory")
            if archive != config.archive and service.db.one("SELECT id FROM audio WHERE archive_path IS NOT NULL LIMIT 1"):
                raise ValueError("Archive already contains reviewed audio. Keep this location; see the migration instructions.")
            previous = config.values
            try:
                config.values = proposed
                config.validate()
                config.save()
            except Exception:
                config.values = previous
                raise
            if any(previous[k] != config.values[k] for k in ("fast_seconds", "quick_seconds", "standard_seconds", "transition_sensitivity")):
                service.analysis_generation += 1
                service.db.execute("UPDATE audio SET analysis_state='retune_pending' WHERE analysis_state='ready'")
        service.scan_event.set()
        return {"saved": True}

    @app.get("/api/mobile")
    def mobile_info(request: Request):
        require_host(request)
        from .mobile import connection_info
        return connection_info(config)

    @app.post('/api/studio-access/code')
    def studio_pair_code(request: Request):
        require_host(request)
        return studio_devices.issue()

    @app.post('/api/studio-access/pair')
    def pair_studio(body: StudioPairBody, request: Request):
        token = studio_devices.pair(body.code, request.client.host)
        response = JSONResponse({'paired': True})
        response.set_cookie('gbr_studio', token, max_age=studio_devices.lifetime, httponly=True,
                            secure=request.url.scheme == 'https', samesite='strict')
        return response

    @app.post('/api/studio-access/revoke')
    def revoke_studio(request: Request):
        require_host(request)
        studio_devices.revoke()
        return {'revoked': True}

    @app.post('/api/studio-access/forget')
    def forget_studio():
        response = JSONResponse({'paired': False})
        response.delete_cookie('gbr_studio')
        return response

    @app.get("/api/status")
    def status():
        return {"worker": service.worker_state, "scan_errors": service.db.one("SELECT COUNT(*) AS n FROM scan_errors")["n"],
                "archive_failures": service.db.one("SELECT COUNT(*) AS n FROM archive_operations WHERE status='failed'")["n"],
                "analysis_pending": service.db.one("SELECT COUNT(*) AS n FROM audio WHERE analysis_state IN ('pending','analysing','retune_pending','retuning')")["n"]}

    @app.get("/api/diagnostics")
    def diagnostics(request: Request):
        require_host(request)
        return {"scan_errors": service.db.all("SELECT * FROM scan_errors ORDER BY created_at DESC LIMIT 200"),
                "archive_errors": service.db.all("SELECT id,audio_id,error,attempts FROM archive_operations WHERE status='failed'")}

    @app.post("/api/scan")
    def scan():
        service.scan_event.set()
        return {"scheduled": True}

    @app.post("/api/archive/retry")
    def retry():
        service.archiver.retry()
        return {"scheduled": True}

    @app.post("/api/reconcile")
    def reconcile(request: Request):
        require_host(request)
        with service.config_lock:
            service.archiver.reconcile()
        return {"scheduled": True}

    @app.post("/api/reanalyse")
    def reanalyse():
        service.db.execute("UPDATE audio SET analysis_state='pending'")
        return {"scheduled": True}

    @app.post("/api/retune")
    def retune(request: Request):
        require_host(request)
        service.analysis_generation += 1
        service.db.execute("UPDATE audio SET analysis_state='retune_pending' WHERE analysis_state NOT IN ('analysing','retuning')")
        return {"scheduled": True}

    @app.post("/api/backup")
    def backup():
        path = config.data / "backups" / ("gbr-review-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6] + ".sqlite")
        path.parent.mkdir(parents=True, exist_ok=True)
        path = service.db.backup_bundle(path)
        return FileResponse(path, filename=path.name,
                            media_type="application/zip" if path.suffix == '.zip' else "application/vnd.sqlite3")

    @app.get("/api/export/{format}")
    def export(format: Literal["csv", "json", "parquet"], kind: str = "generations"):
        path = config.data / "exports" / ("gbr-review-" + uuid.uuid4().hex + "." + format)
        dataset(service.db, path, format, kind)
        return FileResponse(path, filename="gbr-review." + format, media_type="application/octet-stream",
                            background=BackgroundTask(path.unlink, missing_ok=True))

    @app.post('/api/import/reviews')
    def restore_reviews(body: ReviewImportBody, request: Request):
        require_host(request)
        return import_reviews(service.db, body.payload)

    @app.get("/api/validation")
    def validate():
        return validation(service.db, service.archiver)

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(STATIC / "sw.js", media_type="application/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    repo_root = Path(__file__).resolve().parents[3]
    tool_root = repo_root / "_99_tools" / "_yaml_editor"
    sys.path.insert(0, str(tool_root))
    from _gbr_yaml_editor.api import router as yaml_editor_router
    editor_routes, editor = yaml_editor_router(repo_root, studio_access)
    app.include_router(editor_routes)
    app.state.yaml_editor = editor
    app.mount("/tools/yaml-editor", StaticFiles(directory=tool_root / "_static"), name="yaml-editor")
    generation_root = repo_root / '_02_generation'
    sys.path.insert(0, str(generation_root))
    from _gbr_generation.web_api import router as generation_router
    generation_routes, generation = generation_router(repo_root, service, studio_access)
    app.include_router(generation_routes)
    app.state.generation = generation
    service.song_catalogue_root = generation.catalogue_root
    app.mount('/tools/generation', StaticFiles(directory=generation_root / '_static'), name='generation')
    writing_root = repo_root / '_01_writing'
    sys.path.insert(0, str(writing_root))
    from _gbr_writing.api import router as writing_router
    writing_routes, writing = writing_router(repo_root, service, studio_access, reviewer_id)
    app.include_router(writing_routes)
    app.state.writing = writing
    service.writing = writing
    app.mount('/tools/writing', StaticFiles(directory=writing_root / '_static'), name='writing')
    preparation_root = repo_root / '_04_preparation'
    sys.path.insert(0, str(preparation_root))
    from _gbr_preparation.api import router as preparation_router
    preparation_routes, preparation = preparation_router(repo_root, service, studio_access)
    app.include_router(preparation_routes)
    from _gbr_preparation.worker_api import worker_router
    app.include_router(worker_router(preparation))
    app.state.preparation = preparation
    from _gbr_preparation.video_api import router as video_router
    app.include_router(video_router(preparation,generation,studio_access))
    from _gbr_preparation.publishing_api import router as publishing_router
    release_routes,publisher=publishing_router(repo_root,service,preparation,studio_access)
    app.include_router(release_routes)
    app.state.publisher=publisher
    from _gbr_preparation.capture_api import router as capture_router
    app.include_router(capture_router(preparation.capture,publisher,studio_access,reviewer_id))
    from _gbr_preparation.censorship_api import router as censorship_router
    censorship_routes,censorship=censorship_router(repo_root,service,preparation,publisher,studio_access)
    app.include_router(censorship_routes)
    app.state.censorship=censorship
    sys.path.insert(0,str(repo_root/'_97_app'))
    from _gbr_cloud.track_downloads import desktop_routes
    app.include_router(desktop_routes(preparation,studio_access,publisher))
    from _gbr_cloud.bridge import Bridge
    app.state.cloud=Bridge(repo_root,preparation,generation,publisher)

    @app.post('/api/queue/bulk')
    def review_batch(body:ReviewBatch,request:Request):
        if not studio_access(request):raise HTTPException(403,'Studio access required')
        identifiers=list(dict.fromkeys(body.ids))
        rid=reviewer_id(request)
        if body.action=='cloud_review':
            from _gbr_cloud.client import Client
            from _gbr_cloud.review_outbox import enqueue
            cloud=app.state.cloud
            if not cloud.configured:raise ValueError('Connect this machine to Cloud Studio in Settings')
            enqueue(service.db,identifiers,Client.load(cloud.config).url)
            cloud.request_sync()
            return {'updated':identifiers,'errors':[]}
        updated=[];errors=[]
        for gid in identifiers:
            try:
                current=service.track_flags(gid,rid)
                if current['publishing_status'] in ('published','withdrawn'):
                    raise ValueError('Manage this release in Published')
                service.set_flags(gid,rid,False,False,current['publishing_status'],rejected=True)
                updated.append(gid)
            except (KeyError,ValueError,Conflict) as error:
                errors.append({'id':gid,'message':str(error)})
        return {'updated':updated,'errors':errors}

    @app.get('/api/queue/cloud-uploads')
    def review_uploads(request:Request):
        if not studio_access(request):raise HTTPException(403,'Studio access required')
        from _gbr_cloud.client import Client
        from _gbr_cloud.review_outbox import statuses
        cloud=app.state.cloud
        return {'configured':cloud.configured,
                'uploads':statuses(service.db,Client.load(cloud.config).url) if cloud.configured else []}

    @app.get('/api/cloud-connection')
    def cloud_connection(request:Request):
        if not studio_access(request):raise HTTPException(403,'Studio access required')
        return app.state.cloud.status()

    @app.post('/api/cloud-connection')
    def connect_cloud(body:dict,request:Request):
        if not authenticated(request) or not local(request):raise HTTPException(403,'Connect Cloud Studio from this computer')
        from _gbr_cloud.client import enrol
        result=enrol(body.get('url',''),str(body.get('code','')),app.state.cloud.config,socket.gethostname())
        path=app.state.cloud.config
        values=json.loads(path.read_text(encoding='utf-8'));values['render']=body.get('render') is True
        atomic_text(path,json.dumps(values))
        try:path.chmod(0o600)
        except OSError:pass
        app.state.cloud.start()
        return app.state.cloud.status()

    @app.post('/api/cloud-connection/sync')
    def sync_cloud(request:Request):
        if not authenticated(request) or not local(request):raise HTTPException(403,'Start sync from this computer')
        app.state.cloud.request_sync()
        return {'requested':True}

    @app.post('/api/cloud-connection/processing')
    def cloud_processing(body:dict,request:Request):
        if not authenticated(request) or not local(request):raise HTTPException(403,'Configure processing from this computer')
        return app.state.cloud.processing(body.get('enabled') is True)

    @app.get('/api/local-processing/worker-queue')
    def local_worker_queue(request:Request):
        if not studio_access(request):raise HTTPException(403,'Studio access required')
        return preparation.processing.worker_queue()

    @app.post('/api/local-processing/worker-queue/{identifier}')
    def local_worker_schedule(identifier:str,body:dict,request:Request):
        if not studio_access(request):raise HTTPException(403,'Studio access required')
        return preparation.processing.schedule(identifier,body)
    from _gbr_generation.experiment_publishing import ExperimentPublisher
    generation.experiment_publisher=ExperimentPublisher(generation,publisher)
    app.mount('/tools/preparation', StaticFiles(directory=preparation_root / '_static'), name='preparation')
    app.mount('/shared/history', StaticFiles(directory=repo_root / '_96_website/_history'), name='history-assets')
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app



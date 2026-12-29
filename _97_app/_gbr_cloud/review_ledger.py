"""Append hosted reviews to the same D1 ledger used for analytics."""
import uuid

from .codec import canonical, sha
from .core import Conflict, now

SCORES=('audio_quality','composition','consistency','realism')
REVIEWER="(SELECT id FROM reviewers WHERE name_key=?)"


# A complete saved assessment from any reviewer qualifies the recording.
# Imported cloud-only reviews are accepted only if every score is valid.
FULL_RATING_SQL = """((NOT EXISTS(SELECT 1 FROM gbr_cloud_projects origin WHERE origin.generation_id=g.id AND json_extract(CASE WHEN json_valid(origin.source_json) THEN origin.source_json ELSE '{}' END,'$.recording.lineage.kind') IN ('regen','remix')) AND EXISTS(SELECT 1 FROM latest_reviewer_reviews rated WHERE rated.audio_id=g.audio_id
    AND """+" AND ".join(f"typeof(rated.{key})='integer' AND rated.{key} BETWEEN 0 AND 5" for key in SCORES)+"""))
    OR EXISTS(SELECT 1 FROM gbr_cloud_take_reviews rated WHERE rated.generation_id=g.id
    AND """+" AND ".join(f"json_type(rated.review_json,'$.{key}')='integer' AND json_extract(rated.review_json,'$.{key}') BETWEEN 0 AND 5" for key in SCORES)+"))"


async def require_full_rating(studio,gid):
    if not await studio.one(f'SELECT 1 FROM generations g WHERE g.id=? AND {FULL_RATING_SQL}',(gid,)):
        raise ValueError('Save all four ratings before approving this recording for Preparation')



def reviewer_key(profile):
    return profile['username']


def seed_reviewer(profile,stamp):
    key=reviewer_key(profile)
    return ('INSERT OR IGNORE INTO reviewers(id,display_name,name_key,created_at) VALUES(?,?,?,?)',
            (sha(('studio-reviewer:'+key).encode()),profile['display_name'],key,stamp))


def pending_publish_statements(gid,stamp):
    # Only a recorded, complete assessment may create a preparation entry.
    return [
        (f"""INSERT INTO publishing_selection(generation_id,status,selected_at,updated_at)
            SELECT g.id,'selected',?,? FROM generations g JOIN gbr_cloud_pending_publish pending ON pending.generation_id=g.id
            WHERE g.id=? AND {FULL_RATING_SQL}
            ON CONFLICT(generation_id) DO UPDATE SET status='selected',updated_at=excluded.updated_at,
                selected_at=coalesce(publishing_selection.selected_at,excluded.selected_at)
            WHERE publishing_selection.status='not_selected'""",(stamp,stamp,gid)),
        ("""DELETE FROM gbr_cloud_pending_publish WHERE generation_id=? AND EXISTS(
            SELECT 1 FROM publishing_selection p WHERE p.generation_id=? AND p.status<>'not_selected')""",(gid,gid))
    ]


async def save_rating(studio,gid,profile,rating,revision):
    name=profile['username'];key=reviewer_key(profile);stamp=now()
    identifier=uuid.uuid4().hex;next_revision=(revision or 0)+1
    values=[rating[field] for field in SCORES]
    average=sum(values)/4
    try:
        await studio.db.batch([
            ("""INSERT INTO gbr_cloud_guards SELECT CASE WHEN
                (SELECT revision FROM gbr_cloud_take_reviews WHERE generation_id=? AND username=?) IS ?
                THEN 1 ELSE 0 END""",(gid,name,revision)),
            ("""INSERT INTO gbr_cloud_take_reviews(generation_id,username,review_json,revision,updated_at)
                VALUES(?,?,?,?,?) ON CONFLICT(generation_id,username) DO UPDATE SET review_json=excluded.review_json,
                revision=excluded.revision,updated_at=excluded.updated_at""",(gid,name,canonical(rating),next_revision,stamp)),
            seed_reviewer(profile,stamp),
            (f"""INSERT OR IGNORE INTO assessments(id,audio_id,reviewer_id,created_at)
                SELECT ?,audio_id,{REVIEWER},? FROM generations WHERE id=?""",(identifier,key,stamp,gid)),
            (f"""INSERT INTO reviews(id,generation_id,audio_id,audio_quality,composition,consistency,realism,
                average,bucket,created_at,mode,revision,session_id,previous_review_id,listening_json,
                reviewer_id,assessment_id,assessment_revision,reason,flags_json,submission_id)
                SELECT ?,g.id,g.audio_id,?,?,?,?,?,?,?,'full',
                  coalesce((SELECT max(revision) FROM reviews WHERE audio_id=g.audio_id),0)+1,?,
                  (SELECT id FROM reviews WHERE assessment_id=a.id ORDER BY assessment_revision DESC LIMIT 1),'{{}}',
                  a.reviewer_id,a.id,coalesce((SELECT max(assessment_revision) FROM reviews WHERE assessment_id=a.id),0)+1,?,
                  json_object('bookmarked',coalesce(q.bookmarked,0),'rejected',coalesce(q.rejected,0),
                    'distribution',coalesce(p.status IN ('selected','published'),0),'origin','cloud_studio'),?
                FROM generations g JOIN assessments a ON a.audio_id=g.audio_id AND a.reviewer_id={REVIEWER}
                LEFT JOIN gbr_cloud_review_queue q ON q.generation_id=g.id AND q.username=?
                LEFT JOIN publishing_selection p ON p.generation_id=g.id WHERE g.id=?""",
             (identifier,*values,average,round(average),stamp,'cloud:'+name,rating['note'],identifier,key,name,gid)),
            *pending_publish_statements(gid,stamp),
            ('DELETE FROM gbr_cloud_guards',()),
        ])
    except Exception as error:
        if 'CHECK constraint' in str(error):
            raise Conflict('Your review changed in another tab. Reopen the take before saving.') from error
        raise
    return {'review':rating,'revision':next_revision}


def bookmark_statements(gid,profile,enabled):
    stamp=now();key=reviewer_key(profile)
    if enabled:
        return [seed_reviewer(profile,stamp),
                (f"""INSERT INTO bookmarks(generation_id,reviewer_id,created_at,updated_at)
                    VALUES(?,{REVIEWER},?,?) ON CONFLICT(generation_id,reviewer_id) DO UPDATE SET
                    updated_at=excluded.updated_at""",(gid,key,stamp,stamp))]
    return [(f'DELETE FROM bookmarks WHERE generation_id=? AND reviewer_id={REVIEWER}',(gid,key))]

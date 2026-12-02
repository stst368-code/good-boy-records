"""Recording display names and a compact activity feed on the existing ledger."""
import json
from datetime import datetime,timezone,timedelta
from .service import canonical,now
from .release_catalogue import display_title,read_catalogue,write_catalogue


class Studio:
    def __init__(self,publisher):
        self.publisher=publisher;self.prep=publisher.prep;self.db=publisher.db

    def name(self,gid):
        generation=self.db.one("SELECT m.parsed_json FROM generation_metadata m WHERE m.generation_id=?",(gid,))
        if not generation:raise KeyError('Recording not found')
        meta=json.loads(generation['parsed_json'])
        row=self.db.one("SELECT id,recipe_json FROM processing_tasks WHERE generation_id=? AND kind='recording_metadata' AND status='done' ORDER BY rowid DESC LIMIT 1",(gid,))
        saved=json.loads(row['recipe_json']) if row else {}
        return {'id':row['id'] if row else None,'display_name':saved.get('display_name',''),
                'parent_title':meta.get('title',''),'song_id':meta.get('song_id'),'variant_id':meta.get('variant_id')}

    def save_name(self,gid,body):
        if set(body)-{'parent_id','display_name'}:raise ValueError('Unknown recording name field')
        value=body.get('display_name','')
        if not isinstance(value,str) or len(value)>200 or any(ord(c)<32 for c in value):raise ValueError('Use a display name of up to 200 characters')
        value=value.strip()
        with self.prep.lock:
            current=self.name(gid)
            if body.get('parent_id')!=current['id']:raise ValueError('Recording name changed elsewhere; reload first')
            if value!=current['display_name']:
                audio=self.db.one('SELECT audio_id FROM generations WHERE id=?',(gid,))
                self.prep._insert(gid,'recording_metadata',{'display_name':value,'parent_id':current['id']},audio['audio_id'],'done')
        result=self.name(gid)
        if self.db.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='published'",(gid,)):
            record=self.publisher.library.record(gid)
            recipe={'prepared_id':record['prepared_id'],'track_id':record['track']['id'],
                    'visibility':record['visibility'],'display_name':value,'parent_title':record['track'].get('group_title') or result['parent_title']}
            identifier=self.prep._insert(gid,'release_metadata',recipe,self.db.one('SELECT audio_id FROM generations WHERE id=?',(gid,))['audio_id'])
            self.publisher.pool.submit(self.publish_name,identifier);result['publication_id']=identifier
        return result

    def publish_name(self,identifier):
        task=self.db.one('SELECT recipe_json FROM processing_tasks WHERE id=?',(identifier,))
        recipe=json.loads(task['recipe_json']);p=self.publisher
        self.db.execute("UPDATE processing_tasks SET status='running',started_at=? WHERE id=?",(now(),identifier))
        try:
            store=p.store()
            for attempt in range(4):
                catalogue,etag=read_catalogue(store,recipe['visibility'])
                track=next((t for t in catalogue['tracks'] if t.get('id')==recipe['track_id']),None)
                if not track:raise ValueError('Published recording is no longer in this room; refresh Library')
                if track.get('release_id')!=recipe['prepared_id']:raise ValueError('A newer release replaced this recording; save its name again')
                track.setdefault('group_title',track.get('displayTitle') or display_title(recipe['parent_title']))
                title=recipe['display_name'] or display_title(recipe['parent_title'])
                track.update(displayTitle=title,title=title)
                try:write_catalogue(store,catalogue,etag,recipe['visibility']);break
                except Exception:
                    if attempt==3:raise
            self.db.execute("UPDATE processing_tasks SET status='done',completed_at=?,telemetry_json=? WHERE id=?",(now(),canonical({'message':'Display name updated; audio and parent links retained'}),identifier))
        except Exception as exc:
            from .publishing import error_text
            self.db.execute("UPDATE processing_tasks SET status='failed',completed_at=?,error=? WHERE id=?",(now(),error_text(exc),identifier))

    def activity(self):
        if not self.prep.enabled:return {'groups':[],'tasks':[],'running':0,'issues':0}
        cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
        groups=self.db.all("""SELECT batch_id id,COUNT(*) total,
            SUM(status='running') running,SUM(status='prepared') waiting,
            SUM(status='succeeded') completed,SUM(status IN ('failed','interrupted')) failed,
            MIN(created_at) created_at FROM generation_runs
            GROUP BY batch_id HAVING running>0 OR waiting>0 OR (failed>0 AND MAX(created_at)>?)
            ORDER BY created_at DESC LIMIT 30""",(cutoff,))
        tasks=self.db.all("""SELECT t.id,t.generation_id,t.kind,t.status,t.created_at,t.started_at,t.completed_at,
            t.error,t.telemetry_json,s.title,
            CASE WHEN t.kind='release_prepare' THEN t.id ELSE json_extract(t.recipe_json,'$.prepared_id') END prepared_id
            FROM processing_tasks t
            LEFT JOIN generations g ON g.id=t.generation_id LEFT JOIN songs s ON s.id=g.song_id
            WHERE (t.status IN ('queued','running','failed','interrupted')
              AND (t.status IN ('queued','running') OR t.created_at>?))
              OR (t.status='done' AND t.kind IN ('lyric_alignment','mix_preview','mix_master','release_prepare','release_publish','release_metadata')
                  AND t.completed_at>?)
            ORDER BY CASE WHEN t.status IN ('queued','running') THEN 0 WHEN t.status IN ('failed','interrupted') THEN 1 ELSE 2 END,t.rowid DESC LIMIT 100""",(cutoff,(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()))
        for task in tasks:
            task['progress']=json.loads(task.pop('telemetry_json') or '{}')
            task['retry']=task['status'] in {'failed','interrupted'} and task['kind'] in {'release_prepare','release_publish','release_metadata','lyric_alignment','mix_master','mix_preview','visuals'}
            task['can_return']=bool(task['prepared_id'] and task['kind'] in {'release_prepare','release_publish'} and task['status'] in {'failed','interrupted'} and
                self.db.one("SELECT 1 FROM publishing_selection WHERE generation_id=? AND status='selected'",(task['generation_id'],)))
        marker=self.db.one("SELECT value_json FROM platform_settings WHERE key='vocal-lanes-v1'")
        migration=json.loads(marker['value_json']) if marker else {'status':'waiting'}
        return {'groups':groups,'tasks':tasks,'running':sum(g['running']+g['waiting'] for g in groups)+sum(t['status'] in {'queued','running'} for t in tasks),
                'issues':sum(g['failed'] for g in groups)+sum(t['status'] in {'failed','interrupted'} for t in tasks)+(migration.get('status')=='attention'),
                'vocal_backfill':migration}

    def retry(self,identifier):
        task=self.db.one("SELECT kind,status FROM processing_tasks WHERE id=?",(identifier,))
        if not task or task['status'] not in {'failed','interrupted'}:raise ValueError('This activity is not retryable')
        if task['kind']=='release_metadata':
            self.db.execute("UPDATE processing_tasks SET status='queued',error=NULL WHERE id=?",(identifier,))
            self.publisher.pool.submit(self.publish_name,identifier);return {'id':identifier}
        if task['kind'] in {'release_prepare','release_publish'}:return self.publisher.retry(identifier)
        return self.prep.retry(identifier)

    def backfill(self,repeat=False):
        from .vocal_backfill import run
        try:return run(self.db.path,self.publisher.root,repeat=repeat)
        except Exception as exc:
            from .publishing import error_text
            result={'status':'attention','error':error_text(exc)}
            self.db.execute("INSERT INTO platform_settings(key,value_json,updated_at) VALUES('vocal-lanes-v1',?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",(canonical(result),now()))
            return result

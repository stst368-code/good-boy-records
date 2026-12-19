"""Check in queue order and feed immutable batch segments to running workers."""
from contextlib import closing
from datetime import datetime, timezone
import json
import logging
import threading
import uuid

from .catalogue import Issue
from .planner import json_text, open_database, prepare_batch, sha

LOG = logging.getLogger('gbr_submissions')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


class Submissions:
    def __init__(self, generation):
        self.g = generation
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self.schema_lock=threading.Lock();self.schema_path=None

    def database(self):
        db = open_database(self.g.review.config.database)
        with self.schema_lock:
            if self.schema_path==str(self.g.review.config.database):return db
            self.schema(db)
            self.schema_path=str(self.g.review.config.database)
        return db

    @staticmethod
    def schema(db):
        db.execute('''CREATE TABLE IF NOT EXISTS generation_submissions (
            id TEXT PRIMARY KEY, request_json TEXT NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, batch_id TEXT,
            total INTEGER NOT NULL DEFAULT 0, checked INTEGER NOT NULL DEFAULT 0,
            cursor INTEGER NOT NULL DEFAULT 0, error TEXT)''')
        db.execute('''CREATE TABLE IF NOT EXISTS generation_submission_issues (
            submission_id TEXT NOT NULL REFERENCES generation_submissions(id),
            ordinal INTEGER NOT NULL, detail_json TEXT NOT NULL,
            PRIMARY KEY(submission_id,ordinal))''')
        db.execute("CREATE INDEX IF NOT EXISTS idx_batches_submission ON generation_batches(json_extract(selection_json,'$.submission_id'))")
        db.commit()

    def submit(self, request):
        if not self.g.shared_ready():
            raise ValueError('Open GBR with the shared database before generating')
        request = dict(request)
        identifier = request.pop('submission_key', None) or uuid.uuid4().hex
        if request.get('cloud_review') is False:request.pop('cloud_review')
        received = json_text(request)
        production = request.get('purpose','production') == 'production'
        if production:
            request['cloud_review'] = True
        raw = json_text(request)
        with closing(self.database()) as db, db:
            previous = db.execute('SELECT request_json FROM generation_submissions WHERE id=?', (identifier,)).fetchone()
            if previous and previous[0] not in (raw, received):
                raise ValueError('This submission key belongs to a different configuration')
            if not previous:
                if production and not self.g.cloud_device.is_file():
                    raise ValueError('Pair this desktop with Cloud Studio before starting production')
                db.execute('INSERT INTO generation_submissions(id,request_json,status,created_at,updated_at) VALUES(?,?,?,?,?)',
                           (identifier,raw,'queued',now(),now()))
        self.start()
        self.wake.set()
        return self.get(identifier)

    def start(self):
        if not self.g.shared_ready():return
        with self.lock:
            if self.thread and self.thread.is_alive():return
            with closing(self.database()) as db, db:
                db.execute("UPDATE generation_submissions SET status='queued',error=NULL WHERE status='interrupted'")
            self.stop.clear()
            self.thread = threading.Thread(target=self.work, name='gbr-generation-checks', daemon=True)
            self.thread.start()

    def resume(self,identifier):
        with closing(self.database()) as db, db:
            row=db.execute('SELECT status FROM generation_submissions WHERE id=?',(identifier,)).fetchone()
            if not row:raise ValueError('Unknown generation submission')
            if row[0] in {'failed','interrupted'}:
                db.execute("UPDATE generation_submissions SET status='queued',checked=cursor,error=NULL,updated_at=? WHERE id=?",(now(),identifier))
        self.start();self.wake.set()
        return self.get(identifier)

    def close(self):
        self.stop.set();self.wake.set()
        if self.thread:
            with closing(self.database()) as db, db:
                db.execute("UPDATE generation_submissions SET status='interrupted' WHERE status='checking'")
        if self.thread:self.thread.join(timeout=10)

    def work(self):
        while not self.stop.is_set():
            try:
                with closing(self.database()) as db:
                    row = db.execute("SELECT * FROM generation_submissions WHERE status IN ('queued','checking') ORDER BY created_at,rowid LIMIT 1").fetchone()
                if row:
                    self.check(dict(row))
                    continue
            except Exception:
                LOG.exception('Generation submission check failed')
            self.wake.wait(2);self.wake.clear()

    def check(self, row):
        identifier = row['id']
        with closing(self.database()) as db, db:
            db.execute("UPDATE generation_submissions SET status='checking',updated_at=?,error=NULL WHERE id=?",(now(),identifier))
        request = json.loads(row['request_json'])
        # Stable planning across an app restart; seeds are frozen in each segment.
        request['_plan_seed'] = identifier
        consumer = Checking(self, row)
        try:
            self.g.preview(request, consumer=consumer)
        except InterruptedError:
            with closing(self.database()) as db, db:
                db.execute("UPDATE generation_submissions SET status='interrupted',checked=cursor,updated_at=? WHERE id=?",(now(),identifier))
        except Exception as error:
            LOG.exception('Could not finish checking submission %s',identifier)
            # A later bad recipe cannot strand earlier validated, waiting runs.
            try:consumer.flush()
            except Exception:LOG.exception('Could not retain checked generation recipes')
            with closing(self.database()) as db, db:
                db.execute("UPDATE generation_submissions SET status='failed',error=?,updated_at=? WHERE id=?",(str(error),now(),identifier))

    def get(self, identifier, offset=0):
        with closing(self.database()) as db:
            row = db.execute('SELECT id,status,created_at,updated_at,batch_id,total,checked,error FROM generation_submissions WHERE id=?',(identifier,)).fetchone()
            if not row:raise ValueError('Unknown generation submission')
            result = dict(row)
            result['queued'] = db.execute('SELECT COUNT(*) FROM generation_runs WHERE batch_id=?',(row['batch_id'],)).fetchone()[0]
            result['invalid'] = db.execute('SELECT COUNT(*) FROM generation_submission_issues WHERE submission_id=?',(identifier,)).fetchone()[0]
            result['issues'] = [json.loads(r[0]) for r in db.execute('SELECT detail_json FROM generation_submission_issues WHERE submission_id=? ORDER BY ordinal LIMIT 200 OFFSET ?',(identifier,offset))]
            result['has_more'] = offset + len(result['issues']) < result['invalid']
            return result

    def listing(self):
        if not self.g.shared_ready():return {'submissions':[]}
        with closing(self.database()) as db:
            identifiers = [r[0] for r in db.execute('SELECT id FROM generation_submissions ORDER BY created_at DESC,rowid DESC LIMIT 20')]
        return {'submissions':[self.get(identifier) for identifier in identifiers]}


class Checking:
    def __init__(self, manager, row):
        self.manager=manager;self.g=manager.g;self.id=row['id'];self.cursor=row['cursor']
        self.batch_id=row['batch_id'];self.context=None;self.pending=[];self.index=self.cursor;self.started=set()
        # Recover a crash between the immutable segment commit and its progress update.
        with closing(manager.database()) as db:
            batch = db.execute("SELECT id,policy_json FROM generation_batches WHERE json_extract(selection_json,'$.submission_id')=?",(self.id,)).fetchone()
            if batch:
                self.batch_id=batch['id'];self.cursor=max(self.cursor,json.loads(batch['policy_json']).get('submission_cursor',0));self.index=self.cursor
                db.execute('UPDATE generation_submissions SET batch_id=?,cursor=?,checked=? WHERE id=?',(self.batch_id,self.cursor,self.cursor,self.id));db.commit()

    def begin(self, context, total, skipped):
        if self.manager.stop.is_set():raise InterruptedError()
        self.context=context
        self.started={t.get('worker_id') for t in self.g.tasks(False,live_only=True) if t.get('batch_id')==self.batch_id and t['active']}
        with closing(self.manager.database()) as db, db:
            db.execute('UPDATE generation_submissions SET total=?,updated_at=? WHERE id=?',(total,now(),self.id))
            for ordinal,path in enumerate(skipped,1):
                self.issue(db,-ordinal,{'path':path,'issues':[{'severity':'error','message':'No selected captions match this song and the caption filters.'}]})

    def issue(self, db, ordinal, detail):
        detail={key:value for key,value in detail.items() if key in {'path','song_id','variant_id','issues','template','configuration'}}|{
            'configuration':{key:value for key,value in detail.get('effective',{}).items() if key not in {'caption','model'}}|detail.get('configuration',{})}
        db.execute('INSERT OR REPLACE INTO generation_submission_issues VALUES(?,?,?)',(self.id,ordinal,json_text(detail)))

    def input(self, record, index):
        if self.manager.stop.is_set():raise InterruptedError()
        self.index=index
        with closing(self.manager.database()) as db, db:
            if record.ready:self.pending.append(record)
            else:self.issue(db,index,record.summary())
            db.execute('UPDATE generation_submissions SET checked=?,updated_at=? WHERE id=?',(index,now(),self.id))
        size=self.context['warmup'] if not self.batch_id else max(16,self.context['warmup'])
        if len(self.pending)>=size:self.flush()

    def flush(self):
        # Serialize appending/launching with worker admissions. Requests and
        # current worker executions do not hold this lock during inference.
        with self.g.lock:self._flush()

    def checkpoint(self):
        with closing(self.manager.database()) as db, db:
            db.execute('UPDATE generation_submissions SET batch_id=?,cursor=?,checked=?,updated_at=? WHERE id=?',(self.batch_id,self.cursor,self.index,now(),self.id))

    def _flush(self):
        if not self.context:return
        ready=[]
        with closing(self.manager.database()) as db, db:
            for record in self.pending:
                try:
                    if sha(record.item.path.read_bytes())!=record.document.sha256:raise ValueError('Source changed while checking; resubmit this input')
                    ready.append(record)
                except (OSError,ValueError) as error:
                    record.issues.append(Issue('source_changed',str(error)))
                    self.issue(db,record.planned_runs[0]['queue_index']+1,record.summary())
        if ready:
            context=self.context
            path=self.g.runtime/'batches'/self.batch_id/'manifest.json' if self.batch_id else None
            selection={**context['selection'],'submission_id':self.id,'submission_cursor':self.index}
            path=prepare_batch(ready,context['spec'],self.g.runtime/'batches',self.g.review.config.database,
                input_root=context['root'],error_policy='drop',selection=selection,
                output_root=self.g.output_root(context['spec']),
                output_layout=context['layout'],append_to=path)
            self.batch_id=path.parent.name
            # Record the committed segment before launching any controller.
            # A launch failure must never append the same recipes again.
            self.pending=[];self.cursor=self.index;self.checkpoint()
            with closing(self.manager.database()) as db, db:
                policy=json.loads(db.execute('SELECT policy_json FROM generation_batches WHERE id=?',(self.batch_id,)).fetchone()[0])
                policy['automatic_workers']=bool(context['workers'])
                db.execute('UPDATE generation_batches SET policy_json=? WHERE id=?',(json_text(policy),self.batch_id))
            if context['spec']['purpose']!='experiment' and not context['spec'].get('cloud_review_origin'):self.g.register_inbox()
            self.g.dispatcher.changed([self.batch_id])
            workers=context['workers'] or [{'id':context['worker_id'],'connection':context['connection'],'launcher':context['launcher']}]
            eligible={o['worker_id'] for record in ready for run in record.planned_runs for o in run.get('worker_options') or []}
            for worker in workers:
                if worker['id'] in self.started or context['workers'] and worker['id'] not in eligible:continue
                self.g.launch({'manifest':str(path),'batch_id':self.batch_id,'connection':worker['connection'],
                    'launcher':worker.get('launcher'),'worker_id':worker['id'],'install':worker['connection']['auto_setup']})
                self.started.add(worker['id'])
            self.g.review.scan_event.set()
        self.pending=[];self.cursor=self.index
        self.checkpoint()

    def finish(self):
        self.flush()
        with closing(self.manager.database()) as db, db:
            db.execute("UPDATE generation_submissions SET status='complete',updated_at=? WHERE id=?",(now(),self.id))
        return self.manager.get(self.id)

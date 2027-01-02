"""Deployment checks must finish before any remote changes or password prompts."""
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'_97_app')]
import cloud_commands as commands


def test_cloud_build_with_standard_library_only(tmp_path):
    output = tmp_path / 'deployment'
    subprocess.run(
        [sys.executable, '-E', '-S', str(ROOT / '_97_app/run_gbr.py'),
         'cloud-build', '--output', str(output)],
        cwd=ROOT,
        check=True,
    )
    source = output / '_src'
    seed = runpy.run_path(str(source / '_gbr_cloud/_roster_seed.py'))['ROSTER']
    assert seed == json.loads((ROOT / '_96_website/_data/roster.json').read_bytes())
    assert (source / '_gbr_roster_document.py').is_file()
    assert (source / '_gbr_cloud/identity_sql.py').is_file()
    subprocess.run([sys.executable,'-I','-c',(
        'import sys;sys.path.insert(0,sys.argv[1]);'
        'from _gbr_cloud.identity_sql import joins;'
        'from _gbr_cloud.core import CloudStudio;'
        'from _gbr_cloud.collaboration import router;'
        'assert joins()[0]'
    ),str(source)],cwd=tmp_path,check=True)
    (source / '_gbr_cloud/identity_sql.py').unlink()
    with pytest.raises(ValueError,match='identity_sql'):
        commands.validate_cloud_modules(source / '_gbr_cloud')



def test_archive_inventory_and_reconciliation_use_standard_library_only(tmp_path):
    script = """
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path[:0] = ['_97_app', '_04_preparation', '_98_database', '_03_review/_generation_review']
from _gbr_cloud.archive_worker import archive_recordings
from _gbr_cloud.ledger_reconcile import reconcile_snapshot
from _gbr_database.initialize import initialize

database = Path(sys.argv[1])
initialize(database)
assert archive_recordings(database)['eligible_takes'] == 0
assert archive_recordings(database,rejected_only=True)['estimated_archive_bytes'] == 0

def compare(endpoint, payload):
    assert payload['probe'] and endpoint == '/api/cloud/ledger/reconcile'
    return {'rows': [{'key':row['key'],'status': 'same'} for row in payload['rows']]}

assert not reconcile_snapshot(SimpleNamespace(request=compare), database, limit=1)['conflicts']
"""
    subprocess.run([sys.executable, '-E', '-S', '-c', script, str(tmp_path / 'studio.sqlite3')], cwd=ROOT, check=True)


@pytest.fixture
def deployment(tmp_path,monkeypatch):
    folder=tmp_path/'deployment';folder.mkdir()
    monkeypatch.setattr(commands,'build',lambda:folder)
    monkeypatch.setattr(commands,'uv_command',lambda:['uv'])
    calls=[]
    def record(args,**kwargs):
        calls.append((args,kwargs))
        if '--json' in args:
            return subprocess.CompletedProcess(args,0,stdout='[{"success":true,"results":[{"complete":1,"dirty":0,"cursor":"x"}]}]')
    monkeypatch.setattr(commands.subprocess,'run',record)
    def unexpected_password(*args):raise AssertionError('A package check requested a password')
    monkeypatch.setattr(commands.getpass,'getpass',unexpected_password)
    return folder,calls


def test_dry_run_cannot_change_remote_resources_or_secrets(deployment):
    folder,calls=deployment
    assert commands.main('cloud-deploy',['--dry-run'])==0
    assert len(calls)==1
    args,options=calls[0]
    assert args[-4:]==['deploy','--dry-run','--outdir',str(folder/'bundle')]
    assert options['cwd']==folder and options['check'] is True
    assert 'input' not in options and '--remote' not in args


def test_failed_package_check_stops_before_remote_changes(deployment,monkeypatch):
    _,calls=deployment
    def fail(args,**kwargs):
        calls.append(args)
        raise subprocess.CalledProcessError(1,args)
    monkeypatch.setattr(commands.subprocess,'run',fail)
    with pytest.raises(subprocess.CalledProcessError):commands.deploy()
    assert len(calls)==1 and '--dry-run' in calls[0]


def test_windows_build_and_tooling_share_one_cache_root(tmp_path,monkeypatch):
    monkeypatch.setattr(commands,'WINDOWS',True)
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'local-app-data'))
    for key in ('VIRTUAL_ENV','UV_PYTHON','UV_PROJECT_ENVIRONMENT','CONDA_PREFIX','PYTHONHOME','UV_CACHE_DIR','UV_PYTHON_INSTALL_DIR'):
        monkeypatch.setenv(key,'different-drive')
    original_root=commands.ROOT
    folder=commands.build_directory();environment=commands.deployment_environment(folder)
    assert folder.is_relative_to(tmp_path/'local-app-data')
    assert commands.build_directory()==folder and commands.ROOT==original_root
    assert all(Path(environment[k]).parent==folder.parent for k in ('UV_CACHE_DIR','UV_PYTHON_INSTALL_DIR'))
    assert environment['UV_LINK_MODE']=='copy'
    assert not any(k in environment for k in ('VIRTUAL_ENV','UV_PYTHON','UV_PROJECT_ENVIRONMENT','CONDA_PREFIX','PYTHONHOME'))


def test_successful_deployment_applies_schema_only_after_package_check(deployment,monkeypatch):
    folder,calls=deployment
    monkeypatch.setattr(commands.getpass,'getpass',lambda *args:'deployment-test-password')
    assert commands.deploy()==0
    assert len(calls)==5
    assert '--dry-run' in calls[0][0]
    assert calls[1][0][-6:]==['d1','execute','gbr-studio','--remote','--file',str(folder/'schema.sql')]
    assert '--json' in calls[2][0] and calls[3][0][-1]=='deploy' and calls[4][0][-2:]==['secret','bulk']
    assert 'OWNER_PASSWORD_HASH' in calls[4][1]['input']
    assert all('deployment-test-password' not in str(call) for call in calls)


def test_update_never_prompts_or_replaces_sign_in_secrets(deployment):
    folder,calls=deployment
    assert commands.main('cloud-deploy',['--update'])==0
    assert len(calls)==4 and '--dry-run' in calls[0][0]
    assert calls[1][0][-6:]==['d1','execute','gbr-studio','--remote','--file',str(folder/'schema.sql')]
    assert '--json' in calls[2][0] and calls[3][0][-1]=='deploy'
    assert all('input' not in options and 'secret' not in args for args,options in calls)


def test_update_dry_run_still_never_touches_remote_resources(deployment):
    _,calls=deployment
    assert commands.main('cloud-deploy',['--update','--dry-run'])==0
    assert len(calls)==1 and '--dry-run' in calls[0][0]


def test_rejected_archive_only_selects_current_rejections():
    from datetime import datetime, timezone
    from _gbr_cloud.archive_worker import eligible
    row={'publication_status':'rejected','bookmarked':False,'released_audio':False,'rejected':True}
    cutoff=datetime.now(timezone.utc)
    assert eligible(row,cutoff,rejected_only=True)
    assert eligible({**row,'publication_status':'not_selected'},cutoff,rejected_only=True)
    assert not eligible({**row,'publication_status':'not_selected','rejected':False},cutoff,rejected_only=True)
    assert not eligible({**row,'released_audio':True},cutoff,rejected_only=True)
    assert not eligible({**row,'bookmarked':True},cutoff,rejected_only=True)


def test_decision_audit_ignores_dates_and_probes_cloud_status(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from _gbr_cloud.ledger_reconcile import audit_decisions,fingerprint

    database=tmp_path/'local.sqlite3'
    with sqlite3.connect(database) as conn:
        conn.executescript("""
        CREATE TABLE publishing_selection(generation_id TEXT PRIMARY KEY,status TEXT,updated_at TEXT);
        INSERT INTO publishing_selection VALUES('a','rejected','2025-01-01'),('b','selected','2025-01-01'),('c','rejected','2025-01-01');
        CREATE TABLE bookmarks(generation_id TEXT,reviewer_id TEXT,created_at TEXT,updated_at TEXT);
        INSERT INTO bookmarks VALUES('a','r','2025-01-01','2025-01-01');
        """)
    previous=tmp_path/'preview.json'
    previous.write_text(json.dumps({'applied':False,'decisions_only':True,'conflicts':[
        {'table':'publishing_selection','key':['a']},{'table':'publishing_selection','key':['b']}]}),encoding='utf-16')
    cloud={'publishing_selection':{('a',):{'generation_id':'a','status':'published'},('b',):{'generation_id':'b','status':'selected'}},'bookmarks':{}}
    def request(endpoint,payload):
        assert payload['probe'] and not payload.get('apply')
        result=[]
        for item in payload['rows']:
            row=cloud[payload['table']].get(tuple(item['key']))
            status='missing' if row is None else 'same' if fingerprint({k:row[k] for k in item['columns']},{})==item['fingerprint'] else 'conflict'
            result.append({'key':item['key'],'status':status})
        return {'rows':result}
    report=audit_decisions(SimpleNamespace(request=request),database,previous)
    assert report['summary']['publishing_differences']=={'missing_row':1,'non_status_fields':1,'status_changed':1}
    assert report['summary']['status_transitions']=={'rejected -> published':1}
    assert report['summary']['missing_bookmarks']==1


def test_d1_usage_measurement_handles_metadata_and_missing_values():
    import asyncio
    from types import SimpleNamespace
    from _gbr_cloud.runtime import Database

    class Binding:
        def prepare(self,sql):return self
        def bind(self,*args):return self
        async def all(self):
            return SimpleNamespace(success=True,results=[{'value':1}],meta={'rows_read':7,'rows_written':0})
        async def batch(self,statements):
            return [{'meta':{'rows_read':3,'rows_written':2}} for _ in statements]

    async def measure():
        db=Database(Binding())
        assert await db.all('SELECT 1')==[{'value':1}]
        await db.batch([('test',()),('test',())])
        assert db.metrics['calls']==2 and db.metrics['statements']==3
        assert db.metrics['rows_read']==13 and db.metrics['rows_written']==4
        assert 'd1-rows-read;desc=13' in db.server_timing()
        db.record(None,1,0)
        assert 'd1-rows-read' not in db.server_timing()
        assert 'd1-metadata-results;desc=3' in db.server_timing()
    asyncio.run(measure())


def test_review_backfill_accepts_pywrangler_info_and_resumes(monkeypatch,tmp_path):
    # workers-py 1.17.9 logs the command to stdout before Wrangler's JSON.
    calls=[]
    def run(args,**options):
        calls.append((args,options))
        state={'complete':int(len(calls)==2),'dirty':0,'cursor':'abc'}
        response=[{'success':True,'results':[]} for _ in range(8)]
        response.append({'success':True,'results':[state]})
        noise='INFO     Passing command to npx wrangler: npx --yes wrangler d1 execute\n'
        return subprocess.CompletedProcess(args,0,stdout=noise+json.dumps(response,indent=2),stderr='')
    monkeypatch.setattr(commands.subprocess,'run',run)
    env={'PYWRANGLER_LOG':'debug'}
    commands.warm_review_index(['uv','run','pywrangler'],tmp_path,env)
    assert len(calls)==2
    assert env=={'PYWRANGLER_LOG':'debug'}
    for args,options in calls:
        assert options['env']['PYWRANGLER_LOG']=='error'
        assert options['encoding']=='utf-8' and args[-1]=='--json'
        assert args[-2].count('SET tick=tick+1')==8


@pytest.mark.parametrize('stdout',[
    '', 'INFO     no JSON', '[WARNING] something went wrong',
    '[{"success":false,"results":[]}]',
    '[{"success":true,"results":[]}]',
    '[{"success":true,"results":[{"complete":1,"dirty":0}]}]',
    '[{"results":[{"complete":1,"dirty":0,"cursor":"abc"}]}]',
])
def test_review_backfill_invalid_response_stops_deployment(stdout):
    with pytest.raises(RuntimeError,match='Review index backfill'):
        commands.review_backfill_state(stdout)


def test_review_backfill_command_failure_exposes_d1_error(monkeypatch,tmp_path):
    def fail(args,**options):
        raise subprocess.CalledProcessError(1,args,stderr='D1_ERROR: query overloaded')
    monkeypatch.setattr(commands.subprocess,'run',fail)
    with pytest.raises(RuntimeError,match='D1_ERROR: query overloaded'):
        commands.warm_review_index(['uv','run','pywrangler'],tmp_path,{})

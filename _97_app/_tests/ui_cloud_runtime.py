"""Exercise the real Workers Python/D1/R2 bindings with synthetic local data only."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_97_app'),str(Path(__file__).parent)]
from test_cloud import cloud,device
from cloud_commands import build
from _gbr_cloud.auth import password_hash
from _gbr_cloud.client import Client,CloudError


def prepare(folder):
    from _gbr_database.d1_export import export_sql
    folder=build(folder)
    with tempfile.TemporaryDirectory(prefix='gbr-runtime-fixture-') as temporary:
        fixture=cloud.__wrapped__(Path(temporary));core,payload=next(fixture)
        try:
            _,token=device(core)
            source=core.bucket.files['source']
            with core.db.connection:
                for table in ['gbr_cloud_projects','gbr_cloud_assets','gbr_cloud_objects']:core.db.connection.execute('DELETE FROM '+table)
            export_sql(core.db.connection,folder/'local-fixture.sql')
        finally:fixture.close()
    (folder/'.dev.vars').write_text('SESSION_SECRET="local-runtime-fixture-only"\nOWNER_PASSWORD_HASH='+json.dumps(password_hash('local-runtime-password-only'))+'\n',encoding='utf-8')
    (folder/'local-fixture.json').write_text(json.dumps({'payload':payload,'source':source.decode(),'token':token}),encoding='utf-8')
    print('Prepared synthetic local Workers fixture; no remote resources were changed.')


def check(folder,url):
    value=json.loads((folder/'local-fixture.json').read_text(encoding='utf-8'))
    client=Client(url,value['token']);deadline=time.monotonic()+120
    while True:
        try:
            response=client.request('/api/cloud/health')
            assert response['rendering']=='paired-devices-only'
            break
        except (OSError,RuntimeError):
            if time.monotonic()>=deadline:raise
            time.sleep(.5)
    with urlopen(url,timeout=20) as response:
        assert b'GBR Studio' in response.read()
        assert response.headers['content-type'].startswith('text/html')
    try:Client(url).request('/api/preparation/projects')
    except CloudError as error:assert error.status==401
    else:raise AssertionError('Private metadata was accessible before sign-in')
    incorrect=Request(url+'/api/cloud/login',data=json.dumps({'password':'incorrect'}).encode(),headers={'Origin':url,'Content-Type':'application/json'})
    from urllib.error import HTTPError
    try:urlopen(incorrect,timeout=30)
    except HTTPError as error:assert error.code==401
    else:raise AssertionError('Incorrect password was accepted')
    login=Request(url+'/api/cloud/login',data=json.dumps({'password':'local-runtime-password-only'}).encode(),
        headers={'Origin':url,'Content-Type':'application/json'})
    with urlopen(login,timeout=30) as response:
        assert json.load(response)['signed_in']
        login_cookie=response.headers['Set-Cookie'].split(';',1)[0]
    payload=value['payload'];raw=value['source'].encode()
    client.request('/api/cloud/objects/'+payload['source']['sha256'],raw,method='PUT',headers={'Content-Length':str(len(raw)),'Content-Type':'audio/flac'})
    # The SDK must preserve multipart handles and convert part dictionaries.
    clip=b'local multipart sound fixture';digest=hashlib.sha256(clip).hexdigest()
    transfer=client.request('/api/cloud/uploads',{'sha256':digest,'size':len(clip),'mime':'audio/flac'})
    client.request('/api/cloud/uploads/'+transfer['id']+'/1',clip,method='PUT',headers={'Content-Type':'application/octet-stream'})
    assert client.request('/api/cloud/uploads/'+transfer['id']+'/complete',{})['sha256']==digest
    bad=client.request('/api/cloud/uploads',{'sha256':payload['source']['sha256'],'size':len(raw),'mime':'audio/flac'})
    client.request('/api/cloud/uploads/'+bad['id']+'/1',b'x'*len(raw),method='PUT')
    try:client.request('/api/cloud/uploads/'+bad['id']+'/complete',{})
    except CloudError as error:assert error.status==400
    else:raise AssertionError('An incorrect checksum was registered')
    client.request('/api/cloud/sync',payload)
    selection='/api/cloud/selection/generation'
    client.request(selection,{'status':'not_selected'})
    previous=client.request('/api/cloud/sync-state')['projects'][0]['selection_updated_at']
    flag=Request(url+selection,data=json.dumps({'status':'selected','expected_status':'not_selected'}).encode(),
        headers={'Origin':url,'Content-Type':'application/json','Cookie':login_cookie})
    with urlopen(flag,timeout=20) as response:assert json.load(response)['updated']
    try:client.request(selection,{'status':'not_selected','expected_updated_at':previous})
    except CloudError as error:assert error.status==409
    else:raise AssertionError('The desktop cleared a newer phone publishing flag')
    assert client.request('/api/cloud/sync-state')['projects'][0]['status']=='selected'
    rules='/api/preparation/projects/generation/track-censorship'
    assert client.request(rules,{'action':'add','phrase':'runtime track phrase'})['phrases']==['runtime track phrase']
    assert client.request(rules)['phrases']==['runtime track phrase']
    assert client.request(rules,{'action':'remove','phrase':'runtime track phrase'})['phrases']==[]
    current=client.request('/api/preparation/projects/generation/song-project')
    saved=client.request('/api/preparation/projects/generation/song-project',{'parent_revision_id':current['revision_id'],
        'source_sha256':current['source_sha256'],'input_artifact_id':None,'project':current['project']})
    assert saved['revision_id'] and saved['project']['words'][2]['backing']
    # An actual failed D1 batch must roll back the competing revision.
    changed=deepcopy(saved['project']);changed['words'][0]['start']+=.01
    newest=client.request('/api/preparation/projects/generation/song-project',{'parent_revision_id':saved['revision_id'],
        'source_sha256':saved['source_sha256'],'input_artifact_id':None,'project':changed})
    try:client.request('/api/preparation/projects/generation/song-project',{'parent_revision_id':saved['revision_id'],
        'source_sha256':saved['source_sha256'],'input_artifact_id':None,'project':saved['project']})
    except CloudError as error:assert error.status==409
    else:raise AssertionError('Stale edits overwrote a saved version')
    ranged=Request(url+'/api/preparation/audio/generation',headers={'Authorization':'Bearer '+value['token'],'Range':'bytes=0-6'})
    with urlopen(ranged,timeout=20) as response:assert response.status==206 and response.read()==b'example'
    dictionary=client.request('/api/censorship');assert len(dictionary['entries'])>100
    dictionary=client.request('/api/censorship',{'revision':dictionary['revision'],'entries':[{'term':'runtime fixture phrase','modes':['corporate'],'categories':['custom']}]})
    assert any(e['term']=='runtime fixture phrase' for e in client.request('/api/censorship')['entries'])
    # Both a missing and an existing ETag exercise the actual public R2 binding.
    for _ in range(2):assert client.request('/api/censorship/publish',{'revision':dictionary['revision']})['published']
    client.request('/api/cloud/heartbeat',{'capabilities':['audio_render'],'memory_available_bytes':8*1024**3,'scratch_available_bytes':16*1024**3})
    queued=client.request('/api/preparation/projects/generation/jobs',{'kind':'mix_master','song_project_id':newest['revision_id'],'pickup':'manual'})
    assert client.request('/api/cloud/claim',{})['task'] is None
    worker=client.request('/api/cloud/devices')['devices'][0]
    client.request('/api/cloud/tasks/'+queued['id']+'/schedule',{'worker_id':worker['id'],'priority':2})
    scheduled=client.request('/api/cloud/worker-queue')['jobs'][0]
    assert scheduled['target_worker_id']==worker['id'] and scheduled['priority']==2
    claimed=client.request('/api/cloud/claim',{})['task'];assert claimed['id']==queued['id']
    client.request('/api/cloud/tasks/'+queued['id']+'/progress',{'lease':claimed['lease'],'progress':{'phase':'checking','fraction':.25}})
    assert client.request('/api/preparation/processing')['running']==1
    client.request('/api/cloud/tasks/'+queued['id']+'/cancel',{})
    review_payload=deepcopy(payload);gid='a'*64
    review_payload['recording'].update(generation_id=gid,song_key='11')
    review_payload['yaml']['metadata']['song_id']='11'
    review_payload['records']=[{'table':'generations','values':{'id':gid,'audio_id':'audio','song_id':'song',
        'metadata_key':'runtime-review-fixture','original_filename':'review.flac','original_directory':'Cloud Review',
        'created_at':'2026-12-17T00:00:00Z'}}]
    assert client.request('/api/collaboration/ingest',review_payload)['generation_id']==gid
    owner=Client(url);owner_headers={'Origin':url,'Cookie':login_cookie}
    admin='/api/cloud/admin/users'
    assert owner.request(admin,{'username':'reviewer','display_name':'Reviewer','tracks':['11'],'permissions':['review']},headers=owner_headers)['saved']
    invite=owner.request(admin+'/reviewer/invite',{},headers=owner_headers)
    credentials={'username':'reviewer','password':'local-reviewer-password'}
    assert owner.request('/api/cloud/setup-account',{**credentials,'code':invite['code']},headers={'Origin':url})['configured']
    guest_login=Request(url+'/api/cloud/login',data=json.dumps(credentials).encode(),headers={'Origin':url,'Content-Type':'application/json'})
    with urlopen(guest_login,timeout=20) as response:
        assert json.load(response)['role']=='scoped'
        guest_headers={'Origin':url,'Cookie':response.headers['Set-Cookie'].split(';',1)[0]}
    assert owner.request('/api/collaboration/takes',headers=guest_headers)['takes']==[]
    take='/api/collaboration/takes/'+gid
    owner.request(take+'/share',{'shared':True},headers=owner_headers)
    assert owner.request(take+'/audio',headers={**guest_headers,'Range':'bytes=0-6'},raw=True)==b'example'
    review=owner.request(take+'/review',{'audio_quality':4,'composition':5,'consistency':4,'realism':3},headers=guest_headers)
    assert review['revision']==1
    assert owner.request(take+'/waveform',headers=guest_headers)['peaks']
    assert owner.request(take+'/queue',{'field':'bookmarked','enabled':True},headers=guest_headers)['bookmarked']
    assert owner.request('/api/collaboration/takes?queue=bookmarked',headers=guest_headers)['takes'][0]['generation_id']==gid
    marker={'id':'1'*32,'seconds':2.5,'category':'glitch'}
    defects=owner.request(take+'/defects',{'revision':0,'completed':True,'markers':[marker]},headers=guest_headers)
    assert defects=={'revision':1,'completed':True,'markers':[marker]}
    assert owner.request(take+'/defects',headers=guest_headers)==defects
    print('Real Workers sign-in, D1 revisions and permissions, private R2 uploads and scoped audio access passed.')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--folder',type=Path,default=ROOT/'_97_app/_runtime/cloud-runtime-test');parser.add_argument('--url',default='http://127.0.0.1:8787')
    args=parser.parse_args()
    if args.prepare:prepare(args.folder)
    else:check(args.folder,args.url)


if __name__=='__main__':main()

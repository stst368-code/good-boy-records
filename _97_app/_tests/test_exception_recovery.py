from test_cloud import cloud, run
from test_cloud_migration import make_clients, laptop_take, register, manifest, RAW, PASSWORD
from _gbr_cloud.exception_recovery import lyric_key, title_key
from _gbr_cloud.source_manifest import initial_bundle


def test_exact_normalization():
    assert title_key('Dont-Get Lost')==title_key('dont get lost')
    assert lyric_key('Line 1 \r\nLine 2\r\n')==lyric_key('Line 1\nLine 2')
    assert lyric_key('Line 1\nLine 2')!=lyric_key('Line 1 Line 2')
    assert lyric_key('Word')!=lyric_key('word')


def test_migrate_and_recover_exact_variants(cloud):
    core,_=cloud
    owner,host,other=make_clients(core)
    with owner,host,other:
        assert owner.post('/api/cloud/login',json={'password':PASSWORD}).status_code==200
        run(core.db.batch([("INSERT INTO catalogue_songs VALUES('11','Paired only','{}')",())]))
        caption='Global Metadata\nBasic Attributes: Unique recovery test text.'
        for gid,stamp in [('first-recover','2025-01-01T12:00:00Z'),('second-recover','2025-02-01T12:00:00Z')]:
            take={**laptop_take(gid),'generation_timestamp':stamp}
            register(host,take)
            source={k:take[k] for k in ('sha256','size','duration','sample_rate','channels')}
            meta={'title':take['title'],'lyrics':'Exact recorded words','caption':caption,'cluster':'Metal & Heavy Rock','style':'Recovery test'}
            bundle=initial_bundle({'generation_id':gid},source,meta,'title: Paired only\n')
            assert host.put('/api/cloud/objects/'+take['sha256'],content=RAW).status_code==200
            response=host.post('/api/local-media/migrate/'+gid,json=bundle)
            assert response.status_code==200,response.text
            assert host.get('/api/local-media/archive/'+gid).json()['cloud_ready']
            result=owner.post('/api/collaboration/library/exceptions/recover',json={'generation_id':gid})
            assert result.status_code==200,result.text
            assert 'variant' in result.json()['changes'],result.text
            assert 'caption' in result.json()['changes'],result.text
        rows=run(core.db.all("SELECT variant_key,caption_id FROM gbr_catalogue_recording_assignments WHERE generation_id IN ('first-recover','second-recover')"))
        assert len(rows)==2 and rows[0]==rows[1]
        saved=run(core.db.all("SELECT updated_at FROM gbr_cloud_writing_inputs WHERE song_key='11'"))
        assert len(saved)==1 and saved[0]['updated_at'].startswith('2025-01-01')
        run(core.db.batch([("INSERT INTO catalogue_songs VALUES('12','Other parent','{}')",())]))
        response=owner.post('/api/collaboration/library/exceptions',json={'ids':['first-recover'],'song_key':'12'})
        assert response.status_code==200,response.text
        row=run(core.one("SELECT parent_exists,variant_exists,song_key FROM gbr_catalogue_recordings WHERE generation_id='first-recover'"))
        assert row=={'parent_exists':1,'variant_exists':0,'song_key':'12'}


def test_identity_repair_reads_original_flac(tmp_path):
    import json
    import numpy as np
    import soundfile as sf
    from mutagen.flac import FLAC
    from _gbr_cloud.identity_repair import plan, apply
    audio=tmp_path/'sample.flac'
    sf.write(audio,np.zeros(4800),48000)
    tags=FLAC(audio)
    tags['prompt']=json.dumps({'1':{'class_type':'MiniMaxMusic3TextEncode','inputs':{'lyrics':'hello world\n(backing vocal)','caption':'Unique exact embedded caption'}}})
    tags['generation_yaml']=json.dumps({'title':'Example','song_id':'55','variant_id':'2','cluster':'Metal & Heavy Rock','style':'Heavy rock'})
    tags.save()
    fixture=cloud.__wrapped__(tmp_path,audio_bytes=audio.read_bytes())
    core,_=next(fixture)
    try:
        preview,_=run(plan(core,'generation'))
        assert 'original R2 FLAC' in preview['evidence'],preview
        assert set(preview['actions'])=={'create parent','parent','create variant','variant','create caption','caption'},preview
        result=run(apply(core,'generation',preview))
        assert result['applied']
        row=run(core.one("SELECT * FROM gbr_catalogue_recordings WHERE generation_id='generation'"))
        assert row['song_key']=='55' and row['variant_key']=='2' and row['variant_exists'] and row['caption_root'],row
        second,_=run(plan(core,'generation'))
        assert not second['actions'],second
        original=core.bucket.files['source']
        assert original==audio.read_bytes()
    finally:
        fixture.close()


def test_metadata_only_identity_repair(cloud):
    import json
    from _gbr_cloud.codec import pack, canonical
    from _gbr_cloud.identity_repair import plan, apply
    core,_=cloud
    data={'song_id':'44','variant_id':'3','title':'Ledger only','lyrics':'Original exact words',
          'caption':'Unique archived ledger caption','cluster':'Metal & Heavy Rock','style':'Heavy rock'}
    ref,compressed=pack(canonical(data).encode())
    run(core.bucket.put(ref['key'],compressed,'application/gzip'))
    run(core.db.batch([("""INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at)
        SELECT 'ledger-only',audio_id,song_id,'ledger-meta','ledger.flac',original_directory,created_at FROM generations WHERE id='generation'""",()),
        ("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES('ledger-only','{}','{}','catalogued')",()),
        ("INSERT INTO _gbr_payload_refs SELECT 'generation_metadata',rowid,'parsed_json',? FROM generation_metadata WHERE generation_id='ledger-only'",(json.dumps(ref),))]))
    preview,_=run(plan(core,'ledger-only'))
    assert 'generation metadata' in preview['evidence'] and preview['target']['song_key']=='44',preview
    result=run(apply(core,'ledger-only',preview))
    assert result['applied']
    row=run(core.one("SELECT * FROM gbr_catalogue_recordings WHERE generation_id='ledger-only'"))
    assert row['parent_exists'] and row['variant_exists'] and row['caption_root'],row
    assert run(core.one("SELECT 1 FROM gbr_cloud_review_takes WHERE generation_id='ledger-only'")) is None
    assert run(core.one("SELECT parsed_json FROM generation_metadata WHERE generation_id='ledger-only'"))['parsed_json']=='{}'


def test_preview_resumes_and_isolates_failed_recording(tmp_path,monkeypatch):
    import json
    from _gbr_cloud import identity_repair_cli as cli
    from _gbr_cloud.client import CloudError
    monkeypatch.setattr(cli.time,'sleep',lambda seconds:None)
    path=tmp_path/'preview.json'
    path.write_text(json.dumps({'format':'gbr-identity-repair-v1','rows':[{'generation_id':'already-checked','actions':[]}],
                                'cursor':'already-checked','complete':False}))
    class Client:
        def request(self,url,body):
            assert url.endswith('/preview')
            if body.get('generation_id')=='bad':raise CloudError(500,'single failed')
            if body['after']=='already-checked':
                if body.get('ids_only'):return {'rows':[{'generation_id':'bad'}],'next':'bad'}
                raise CloudError(500,'page failed')
            if body['after']=='bad':
                return {'rows':[{'generation_id':'good','actions':['variant']}],'next':None}
            raise AssertionError(body)
    assert cli.run_repair(Client(),tmp_path/'unused.sqlite3',path,page_size=5)==0
    report=json.loads(path.read_text())
    assert report['complete'] and [r['generation_id'] for r in report['rows']]==['already-checked','bad','good']
    assert report['rows'][1]['preview_failed'] and not report['rows'][1]['actions']
    assert report['rows'][2]['actions']==['variant']


def test_preview_retry_shrinks_without_losing_cursor(monkeypatch):
    from _gbr_cloud import identity_repair_cli as cli
    from _gbr_cloud.client import CloudError
    monkeypatch.setattr(cli.time,'sleep',lambda seconds:None)
    calls=[]
    class Client:
        def request(self,url,body):
            calls.append(body)
            if body['limit']>2:raise CloudError(503,'temporary limit')
            return {'rows':[{'generation_id':'next'}],'next':None}
    page,size=cli.preview_page(Client(),'/api/cloud/identity-repair','last',10)
    assert size==2 and all(c['after']=='last' for c in calls)
    assert page['rows']==[{'generation_id':'next'}]


def test_preview_does_not_hide_failed_recording(cloud,monkeypatch):
    from _gbr_cloud import identity_repair
    core,_=cloud
    original=identity_repair.plan
    async def broken(s,gid,*args,**kwargs):
        if gid=='generation':raise TypeError('unexpected legacy shape')
        return await original(s,gid,*args,**kwargs)
    monkeypatch.setattr(identity_repair,'plan',broken)
    owner,host,other=make_clients(core)
    with owner,host,other:
        reply=host.post('/api/cloud/identity-repair/preview',json={'limit':1})
        assert reply.status_code==200,reply.text
        item=reply.json()['rows'][0]
        assert item['generation_id']=='generation' and item['preview_failed'] and not item['actions']
        listing=host.post('/api/cloud/identity-repair/preview',json={'limit':1,'ids_only':True})
        assert listing.json()['rows']==[{'generation_id':'generation'}]


def test_cloud_availability_audit_and_missing_object_reupload(cloud):
    core,_=cloud
    owner,host,other=make_clients(core)
    with owner,host,other:
        take=laptop_take('audit-local')
        register(host,take)
        def audit():
            response=host.get('/api/local-media/archive/audit/cloud')
            assert response.status_code==200,response.text
            return next(r for r in response.json()['rows'] if r['generation_id']=='audit-local')
        assert not audit()['cloud_available']
        digest=take['sha256']
        assert host.put('/api/cloud/objects/'+digest,content=RAW).status_code==200
        source={k:take[k] for k in ('sha256','size','duration','sample_rate','channels')}
        bundle=initial_bundle({'generation_id':'audit-local'},source,{'title':'Paired only'},'title: Paired only\n')
        response=host.post('/api/local-media/migrate/audit-local',json=bundle)
        assert response.status_code==200,response.text
        assert audit()['cloud_available']
        row=run(core.one('SELECT key FROM gbr_cloud_objects WHERE sha256=?',(digest,)))
        run(core.bucket.delete(row['key']))
        assert not audit()['cloud_available']
        assert host.get('/api/cloud/objects/'+digest).json()=={}
        assert not host.get('/api/local-media/archive/audit-local').json()['cloud_ready']
        assert host.put('/api/cloud/objects/'+digest,content=RAW).status_code==200
        assert audit()['cloud_available']

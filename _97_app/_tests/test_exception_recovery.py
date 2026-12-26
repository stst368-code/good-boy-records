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

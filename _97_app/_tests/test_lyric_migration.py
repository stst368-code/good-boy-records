"""Regression coverage for swaps, duplicate consolidation and stale-plan rollback."""
import asyncio
import json
from test_cloud import cloud, run
from _gbr_cloud.codec import canonical, sha, get_json, put_json
from _gbr_cloud.hosted_inputs import recipe,save_input
from _gbr_cloud.lyric_migration import ident, stage, check, changes, resolve_legacy, retired_projection
import pytest

def test_approved_migration_swaps_and_history(cloud):
    core,_=cloud
    async def exercise():
        entries=[]
        # Swap variants 1 and 2, and merge a duplicate from a separate parent.
        specs=[('1','1','2','1','first lyric',False),
               ('1','2','1','1','second lyric',False),
               ('2','1','1','1','second lyric\n',True)]
        ids=[ident(song,var) for song,var,_,_,_,_ in specs]
        targets=[]
        for i,(song,var,newvar,rev,lyrics,merge) in enumerate(specs):
            old=dict(song_id=song,variant_id=var,input_id=ids[i],title='Old '+song,revision=2,is_current=True,enabled=True,version_name=None,version_note=None)
            target=dict(old,song_id='1',variant_id=newvar,title='New title',revision=int(rev))
            targets.append(target)
            payload=recipe({'title':old['title'],'lyrics':lyrics,'caption':'caption'},song,var,allow_draft=True)
            ref=canonical(await put_json(core.bucket,payload))
            await core.db.batch([
                ('INSERT OR IGNORE INTO catalogue_songs VALUES(?,?,?)',(song,old['title'],'{}')),
                ('INSERT INTO catalogue_variants VALUES(?,?,?,?)',(song,var,'old.yaml','{}')),
                ('INSERT INTO gbr_cloud_writing_inputs VALUES(?,?,?,?,?,?,?,?)',(ids[i],song,var,old['title'],2,ref,'staff','2026-12-01')),
                ('INSERT INTO gbr_cloud_writing_revisions VALUES(?,?,?,?,?)',(ids[i],2,ref,'staff','2026-12-01'))])
            entries.append(dict(source=old,target=target,merge=merge,source_lyrics_sha256=sha(lyrics.encode()),target_lyrics_sha256=sha(lyrics.encode()),target_variant_enabled=True,target_variant_name=None))
        entries[2]['target']=targets[1];entries[2]['target_lyrics_sha256']=entries[1]['target_lyrics_sha256']
        extra=canonical(await put_json(core.bucket,recipe({'title':'Old 1','lyrics':'historical third text','caption':'caption'},'1','1',allow_draft=True)))
        await core.db.batch([('INSERT INTO gbr_cloud_writing_revisions VALUES(?,?,?,?,?)',(ids[0],1,extra,'staff','2026-11-01')),
            ('INSERT INTO gbr_catalogue_recording_parents VALUES(?,?)',('generation','1')),
            ('INSERT INTO gbr_catalogue_recording_assignments VALUES(?,?,?)',('generation','1',None))])
        plan=sha(canonical(sorted(entries,key=lambda e:e['source']['input_id'])).encode())
        for entry in entries:await stage(core,plan,entry)
        _,issues=await check(core,plan);assert not issues
        await core.db.batch([('UPDATE gbr_cloud_writing_inputs SET revision=3 WHERE id=?',(ids[0],))])
        with pytest.raises(Exception,match='CHECK constraint'):await core.db.batch(changes(plan))
        assert not await core.one('SELECT 1 FROM gbr_lyric_migration_applied')
        assert not await core.one('SELECT 1 FROM gbr_lyric_migration_in_progress')
        await core.db.batch([('UPDATE gbr_cloud_writing_inputs SET revision=2 WHERE id=?',(ids[0],))])
        before=(await core.one("SELECT seq FROM gbr_research_changes WHERE audio_id='audio'"))['seq']
        await core.db.batch(changes(plan))
        assert not await core.one('SELECT 1 FROM gbr_lyric_migration_in_progress')
        after=(await core.one("SELECT seq FROM gbr_research_changes WHERE audio_id='audio'"))['seq']
        assert after>before
        # Ordinary edits still invalidate Research after the one-time migration.
        await core.db.batch([("UPDATE catalogue_songs SET title='Edited title' WHERE song_id='1'",())])
        assert (await core.one("SELECT seq FROM gbr_research_changes WHERE audio_id='audio'"))['seq']>after
        assert (await core.one('SELECT variant_key FROM gbr_catalogue_recordings WHERE generation_id=?',('generation',)))['variant_key']=='2'
        assert await resolve_legacy(core,'1','1','first lyric')==('1','2')
        assert await resolve_legacy(core,'1','2','second lyric')==('1','1')
        assert await resolve_legacy(core,'2','1','second lyric\n')==('1','1')
        assert await retired_projection(core,'catalogue_songs',{'song_id':'2'})
        assert (await core.one('SELECT count(*) n FROM gbr_cloud_writing_inputs'))['n']==2
        rows=await core.db.all('SELECT * FROM gbr_cloud_writing_revisions WHERE input_id=?',(ids[1],))
        assert len(rows)==2
        payloads=[await get_json(core.bucket,json.loads(r['payload_key'])) for r in rows]
        assert {p['metadata']['lyrics'] for p in payloads}=={'first lyric','historical third text'}
        response=await save_input(core,{'song_id':'2','variant_id':'1','title':'Old 2','lyrics':'second lyric\n','caption':'caption'},'desktop',seed=True)
        assert response['seed_state']=='migrated' and response['id']==ids[0]
        assert not await core.db.all('PRAGMA foreign_key_check')
    run(exercise())

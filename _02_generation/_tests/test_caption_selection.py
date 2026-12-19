"""Two-level sampling clamps sparse pools and uses deduplicated recording evidence."""
import json
import pytest
from test_studio_devices import studio
from _gbr_generation.caption_selection import caption_statistics,eligible


def setup_templates(studio,groups=5,sets=3):
    refs=studio.root/'_01_writing/_references';rows=['ID,cluster,style_primary,template']
    for group in range(groups):
        for index in range(sets):
            key=f'g{group}s{index}';rows.append(f'{key},Group {group},Punk,{key}.txt');(refs/(key+'.txt')).write_text('Unique caption '+key)
    (refs/'styles.csv').write_text('\n'.join(rows)+'\n')
    return refs


def planned(studio,result):
    return studio.generation.previews[result['token']]['checked'][0].planned_runs


def test_five_groups_two_sets_produces_ten_distinct_caption_prompts(studio):
    setup_templates(studio)
    result=studio.preview(caption_mode='random',caption_groups=5,caption_count=2)
    runs=planned(studio,result)
    assert len(runs)==10 and len({r['template']['id'] for r in runs})==10
    counts={}
    for run in runs:counts[run['effective']['cluster']]=counts.get(run['effective']['cluster'],0)+1
    assert sorted(counts.values())==[2]*5
    assert not studio.launched


def test_short_groups_and_sets_use_every_available_caption_without_failing(studio):
    setup_templates(studio,groups=2,sets=2)
    result=studio.preview(caption_mode='random',caption_groups=1000,caption_count=1000,caption_templates=['g0s0','g0s1','g1s0'])
    assert {r['template']['id'] for r in planned(studio,result)}=={'g0s0','g0s1','g1s0'}
    assert result['generation_count']==3
    mixed=studio.preview(caption_mode='mix',caption_groups=5,caption_count=5,caption_templates=['g0s0'])
    assert mixed['generation_count']==1 and planned(studio,mixed)[0]['template']['id']=='g0s0'
    # Older saved setups with one flat count also clamp instead of failing.
    assert studio.preview(caption_mode='random',caption_count=1000)['generation_count']==4


def test_caption_history_uses_exact_legacy_ids_recording_ranks_and_group_aggregation(studio):
    refs=setup_templates(studio,groups=4,sets=1);review=studio.app.state.service;db=review.db
    db.execute("INSERT INTO songs VALUES('fixture-song','rank fixture','Punk','Rock')")
    for index in range(10):
        aid=f'a{index}';gid=f'gen{index}';score=index*5/9;template='g0s0' if index<3 else 'g1s0' if index<7 else 'g2s0'
        db.execute("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) VALUES(?,?,20,16000,1,'now')",(aid,aid))
        db.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) VALUES(?,?,'fixture-song',?,'song.flac','input','now')",(gid,aid,gid))
        db.execute("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES(?,?,'{}','valid')",(gid,json.dumps({'style':template})))
        db.execute("INSERT INTO assessments VALUES(?,?,?,'now')",('assessment'+aid,aid,review.default_reviewer_id))
        db.execute("""INSERT INTO reviews(id,generation_id,audio_id,audio_quality,composition,consistency,realism,average,bucket,created_at,mode,revision,session_id,listening_json,reviewer_id,assessment_id,assessment_revision)
            VALUES(?,?,?,3,3,3,3,?,3,'now','full',1,'main','{}',?,?,1)""",('review'+aid,gid,aid,score,review.default_reviewer_id,'assessment'+aid))
    # Metadata aliases do not count the same recording twice.
    db.execute("INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) VALUES('alias','a0','fixture-song','alias','song.flac','input','now')")
    db.execute("INSERT INTO generation_metadata(generation_id,parsed_json,embedded_json,metadata_status) VALUES('alias','{\"style\":\"g0s0\"}','{}','valid')")
    root,styles=studio.generation.styles();stats=caption_statistics(db,styles,root)
    assert stats['sets']['g0s0']['generations']==3
    assert [stats['sets'][f'g{i}s0']['band'] for i in range(4)]==['low','average','high','unrated']
    assert stats['groups']['Group 3']['generations']==0
    assert eligible('g3s0',stats,styles.by_id,'unused','unused')
    assert not eligible('g0s0',stats,styles.by_id,'high','any')
    for wanted,key in [('unused','g3s0'),('low','g0s0'),('average','g1s0'),('high','g2s0')]:
        result=studio.preview(caption_mode='random',caption_groups=9,caption_count=9,caption_rating=wanted,caption_group_rating=wanted)
        assert {r['template']['id'] for r in planned(studio,result)}=={key}
    response=studio.client.get('/api/generation/templates');response.raise_for_status()
    assert response.json()['templates'][0]['stats']['band']=='low'
    assert not db.all('PRAGMA foreign_key_check')


def test_legacy_song_link_does_not_restrict_the_random_pool(studio):
    import csv
    refs=setup_templates(studio,groups=1,sets=1)
    (refs/'styles.csv').write_text('ID,cluster,style_primary,template,song_id\ng0s0,Group 0,Punk,g0s0.txt,900000001\n')
    other=studio.built/'_yaml/other.yaml';other.write_bytes(studio.original.replace(b'900000001',b'900000002').replace(b'gbr-local-smoke',b'other'))
    catalogue=studio.built/'track_list.csv'
    with catalogue.open(newline='') as handle:
        reader=csv.DictReader(handle);fields=reader.fieldnames;row=next(reader)
    with catalogue.open('a',newline='') as handle:
        csv.DictWriter(handle,fieldnames=fields).writerow({**row,'song_id':'900000002','filename':'_yaml/other.yaml'})
    result=studio.preview(caption_mode='random',caption_groups=5,caption_count=5)
    assert result['ready']==2 and result['invalid']==0 and result['generation_count']==2
    assert result['caption_skipped']==[]
    response=studio.client.post('/api/generation/start',headers=studio.headers,json={'token':result['token']});response.raise_for_status()
    assert len(studio.launched)==1


def test_mixed_captions_use_both_templates_even_with_retired_links(studio):
    refs=setup_templates(studio,groups=1,sets=2)
    (refs/'styles.csv').write_text('ID,cluster,style_primary,template,song_id\ng0s0,Rock,Punk,g0s0.txt,88\ng0s1,Rock,Punk,g0s1.txt,99\n')
    for key in ('g0s0','g0s1'):
        (refs/(key+'.txt')).write_text(f'Global Metadata\n{key}\nVocal Details\n{key}\nArrangement\n{key}\n')
    result=studio.preview(caption_mode='mix',caption_groups=1,caption_count=1)
    assert result['ready']==1 and result['invalid']==0
    run=planned(studio,result)[0]
    assert all(key in run['effective']['caption'] for key in ('g0s0','g0s1'))


def test_review_only_database_without_native_provenance_can_still_show_captions(studio):
    from _review.db import Database
    setup_templates(studio,groups=1,sets=1);root,styles=studio.generation.styles()
    legacy=Database(studio.root/'review-only.sqlite')
    assert not legacy.one("SELECT 1 FROM sqlite_master WHERE name='generation_runs'")
    stats=caption_statistics(legacy,styles,root)
    assert stats['sets']['g0s0']['generations']==0 and stats['groups']['Group 0']['reviewed']==0

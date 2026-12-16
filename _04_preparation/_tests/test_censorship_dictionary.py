"""Censor policy, shared matcher parity, durable overrides and lexical-only deployment."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time
import pytest

ROOT=Path(__file__).resolve().parents[2]
for folder in ['', '_04_preparation','_98_database','_03_review/_generation_review']:
    sys.path.insert(0,str(ROOT/folder))
from _gbr_censorship import baseline,document,entry,entry_id,Matcher,normalise,statistics,runtime
from _gbr_preparation.censorship import Dictionary
from _gbr_database.initialize import initialize
from _review.db import Database


def words(text):return [dict(id=str(i),text=t,start=i*.3,end=i*.3+.25) for i,t in enumerate(text.split())]
def policy(*items):return document({'entries':[dict(term=t,modes=m,categories=['custom']) for t,m in items]})


@pytest.mark.parametrize('term,profanity,corporate',[
 ('Pissed',True,True),('Shitfaced',True,True),('Rat-arsed',True,True),('Shagging',True,True),
 ('Drunk',False,True),('Bladdered',False,True),('Wasted',False,True),('Hammered',False,True),
 ('Death',False,True),('Gun',False,True),('Scunthorpe',False,False),('Assistance',False,False),
 ('class',False,False),('cocktail',False,False),('gay',False,False),('skill',False,False),
])
def test_default_acceptance_classifications(term,profanity,corporate):
    engine=Matcher(baseline());ws=words(term)
    assert not engine.analyse(ws,'none')['matched']
    assert bool(engine.analyse(ws,'profanity')['matched']) is profanity
    assert bool(engine.analyse(ws,'corporate')['matched']) is corporate


def test_punctuation_apostrophes_variants_and_whole_tokens():
    data=policy(('rat-arsed',['profanity']),("can't be bothered",['corporate']),('shit',['profanity']))
    engine=Matcher(data)
    assert normalise('ＲＡＴ—ＡＲＳＥＤ')=='rat arsed'
    assert engine.analyse(words('“ＲＡＴ—ＡＲＳＥＤ!”'),'profanity')['matched']==[0]
    assert engine.analyse(words("can’t be bothered"),'corporate')['matched']==[0,1,2]
    assert engine.analyse(words('shitake Scunthorpe class assistance cocktail'),'profanity')['matched']==[]
    assert engine.analyse(words("CAN'T, be bothered!"),'corporate')['matched']==[0,1,2]
    assert engine.analyse(words("can't. be bothered"),'corporate')['matched']==[]


def test_phrase_lanes_timing_omissions_and_explicit_overrides():
    engine=Matcher(policy(('kick the bucket',['corporate'])))
    ws=words('kick the bucket')
    assert engine.analyse(ws,'corporate')['matched']==[0,1,2]
    ws[1]['censor_override']='never';ws[2]['censor_override']='always'
    assert engine.analyse(ws,'corporate')['matched']==[0,2]
    assert engine.analyse(ws,'none')['matched']==[]
    ws[1]['backing']=True
    assert engine.analyse(ws,'corporate')['matched']==[2]
    ws[1]['backing']=False;ws[2]['start']=9
    assert engine.analyse(ws,'corporate')['matched']==[2]
    ws[2].pop('censor_override');ws[1]['omitted']=True
    assert not engine.analyse(ws,'corporate')['matched']


def test_python_and_javascript_matching_have_identical_results():
    data=baseline();cases=[words(t) for t in [
        'Pissed Shitfaced Rat-arsed Shagging Drunk Bladdered Wasted Hammered Death Gun Scunthorpe Assistance',
        'class assistance cocktail skill motherfucking fuckers',
        'kick the bucket and three sheets to the wind',
        '“ＲＡＴ—ＡＲＳＥＤ!”',"can’t fucking believe this!",'shit. death? gun!',
    ]]
    cases.extend([words('kick the bucket') for _ in range(4)])
    cases[-4][1]['vocal_lane']='secondary';cases[-3][1]['omitted']=True;cases[-2][2]['start']=99
    cases[-1][1]['censor_override']='never';cases[-1][0]['censor_override']='always'
    cases.append([{'text':'fuck','censor':True,'censor_override':'never'},{'text':'harmless','censor':True}])
    script="const fs=require('fs'),input=JSON.parse(fs.readFileSync(0,'utf8'));global.GBRCensorDictionary=input.data;require(process.argv[1]);console.log(JSON.stringify(input.cases.map(words=>['none','profanity','corporate'].map(m=>GBRCensor.analyse(words,m)))));"
    actual=json.loads(subprocess.run(['node','-e',script,str(ROOT/'_96_website/vocal-censor.js')],input=json.dumps({'data':data,'cases':cases}),capture_output=True,text=True,check=True).stdout)
    engine=Matcher(data);expected=[[engine.analyse(ws,m) for m in ('none','profanity','corporate')] for ws in cases]
    assert actual==expected


@pytest.fixture
def dictionary(tmp_path):
    root=tmp_path/'repo';root.mkdir();(root/'_gbr_censor_words.json').write_text(json.dumps(policy(('pissed',['profanity']),('bladdered',['corporate']),('kick the bucket',['corporate']))))
    path=tmp_path/'gbr.sqlite3';initialize(path);return Dictionary(Database(path),root)


def change(service,**body):return service.mutate({'revision':service.get(copy=False)['revision'],**body})


def test_track_rules_share_takes_and_keep_generation_overrides(dictionary):
    from _gbr_preparation.track_censorship import apply_rules, change_rules, get_rules
    with dictionary.db.transaction() as conn:
        for song in ('track', 'other'):
            conn.execute("INSERT INTO songs VALUES(?,?, 'Rock',NULL)",(song,song))
        conn.execute("INSERT INTO audio(id,pcm_sha256,duration,sample_rate,channels,created_at) VALUES('audio',?,10,48000,2,'fixture')",('a'*64,))
        for gid,song in [('first','track'),('other-take','track'),('unrelated','other')]:
            conn.execute('INSERT INTO generations(id,audio_id,song_id,metadata_key,original_filename,original_directory,created_at) '
                         "VALUES(?,'audio',?,?,'source.flac','fixture','fixture')",(gid,song,gid))
    revision=dictionary.get()['revision']
    for phrase in ('Copper moon','COPPER moon!'):
        assert change_rules(dictionary.db,'first',{'action':'add','phrase':phrase})==['copper moon']
    assert get_rules(dictionary.db,'other-take')==['copper moon']
    assert get_rules(dictionary.db,'unrelated')==[]
    raw=words('COPPER moon copper moons')
    raw[1]['censor_override']='never'
    applied=apply_rules(raw,get_rules(dictionary.db,'other-take'))
    assert [word.get('censor_override') for word in applied]==['always','never',None,None]
    assert not raw[0].get('censor_override')
    assert dictionary.matcher().analyse(applied,'none')['matched']==[]
    assert dictionary.matcher().analyse(applied,'corporate')['matched']==[0]
    assert dictionary.get()['revision']==revision
    assert change_rules(dictionary.db,'other-take',{'action':'remove','phrase':'Copper moon'})==[]
    assert get_rules(dictionary.db,'first')==[]


def test_disabled_entries_clear_legacy_auto_flags_but_keep_track_overrides(dictionary):
    ws=words('pissed clean');ws[0]['censor']=True;ws[1].update(censor=True,censor_override='always')
    change(dictionary,action='bulk',ids=[entry_id('pissed')],patch={'enabled':False})
    assert dictionary.matcher().analyse(ws,'profanity')['matched']==[1]
    clean=dictionary.matcher().annotate(ws)
    assert not clean[0]['censor'] and clean[1]['censor']
    ws[0]['censor_override']='always';ws[1]['censor_override']='never'
    assert dictionary.matcher().analyse(ws,'corporate')['matched']==[0]
    assert dictionary.matcher().analyse(ws,'none')['matched']==[]


def test_overrides_are_separate_durable_and_restore_without_removing_custom(dictionary):
    raw=dictionary.path.read_bytes();original=dictionary.get()
    data=change(dictionary,action='bulk',ids=[entry_id('pissed')],patch={'modes':['corporate'],'categories':['intoxication'],'severity':1,'ambiguous':True})
    assert not dictionary.matcher().analyse(words('pissed'),'profanity')['matched']
    data=change(dictionary,entries=[dict(term='gremlin meeting',categories=['workplace'],modes=['corporate'])])
    other=Dictionary(dictionary.db,dictionary.root);assert other.get()['revision']==data['revision']
    assert dictionary.path.read_bytes()==raw
    change(other,action='restore',ids=[entry_id('pissed'),entry_id('gremlin meeting')])
    assert other.matcher().analyse(words('pissed'),'profanity')['matched']==[0]
    assert other.get()['statistics']['custom']==1
    with pytest.raises(ValueError,match='only custom'):change(other,action='delete',ids=[entry_id('pissed')])
    change(other,action='delete',ids=[entry_id('gremlin meeting')]);assert other.get()['revision']==original['revision']


def test_import_is_validated_atomically_and_exports_round_trip(dictionary):
    original=dictionary.get()
    for kind in ('csv','json'):
        text,_=dictionary.export(kind);preview=dictionary.import_preview({'format':kind,'text':text})
        assert preview['updates']==3 and preview['new']==0
        assert {e['normalised'] for e in preview['entries']}=={e['normalised'] for e in original['entries']}
    text=json.dumps([dict(term='new term'),dict(term='another term'),dict(term='   ')])
    with pytest.raises(ValueError):dictionary.import_preview({'text':text})
    assert dictionary.get()['revision']==original['revision']
    with pytest.raises(ValueError):change(dictionary,entries=[dict(term='valid'),dict(term='invalid',severity=9)])
    assert dictionary.get()['revision']==original['revision']
    preview=dictionary.import_preview({'text':json.dumps([dict(term='Bam Bam'),dict(term='bam-bam')])})
    assert preview['duplicates']==1 and preview['new']==1
    change(dictionary,entries=preview['entries']);assert dictionary.get()['statistics']['custom']==1


def test_optimistic_revision_and_baseline_updates_preserve_user_changes(dictionary):
    old=dictionary.get()['revision'];change(dictionary,action='bulk',ids=[entry_id('pissed')],patch={'enabled':False})
    with pytest.raises(ValueError,match='changed elsewhere'):dictionary.mutate({'revision':old,'entries':[dict(term='new')]})
    baseline_data=json.loads(dictionary.path.read_text());baseline_data['entries'].append(entry({'term':'new baseline'}))
    dictionary.path.write_text(json.dumps(baseline_data))
    assert dictionary.get()['statistics']['total']==4
    assert not dictionary.matcher().analyse(words('pissed'),'profanity')['matched']


def test_playground_is_consistent_and_removed_preview_never_changes_timing(dictionary):
    result=dictionary.preview({'text':'I spent the evening getting bladdered with your mother'})
    assert result['modes']['none']['text']==result['original']==result['modes']['profanity']['text']
    assert result['modes']['corporate']['text']=='I spent the evening getting ######### with your mother'
    assert result['modes']['corporate']['removed']=='I spent the evening getting with your mother'
    phrase=dictionary.preview({'text':'kick the bucket'})
    assert phrase['modes']['corporate']['matches'][0]['indices']==[0,1,2]
    assert phrase['entries'][entry_id('kick the bucket')]['categories']==['custom']


def test_future_baseline_collision_keeps_custom_classification(dictionary):
    change(dictionary,entries=[dict(term='future slang',modes=['corporate'],enabled=False)])
    data=json.loads(dictionary.path.read_text());data['entries'].append(entry({'term':'future slang','modes':['profanity']}));dictionary.path.write_text(json.dumps(data))
    assert dictionary.get()['statistics']['custom']==1
    assert not dictionary.matcher().analyse(words('future slang'),'profanity')['matched']
    change(dictionary,action='restore',ids=[entry_id('future slang')])
    assert dictionary.get()['statistics']['custom']==0
    assert dictionary.matcher().analyse(words('future slang'),'profanity')['matched']==[0,1]


class Store:
    def __init__(self):self.objects={};self.written=[];self.fail=False
    def read(self,key):
        raw=self.objects.get(key);return raw,sha256(raw).hexdigest() if raw else None
    def compare_put(self,key,raw,etag=None,**kwargs):
        old,current=self.read(key)
        if self.fail and key.endswith('censorship.json'):raise ValueError('simulated manifest conflict')
        assert current==etag
        self.objects[key]=raw;self.written.append((key,kwargs))


def test_publication_is_hashed_verified_and_uploads_no_audio(dictionary):
    store=Store();dictionary.publisher=type('Publisher',(),{'store':lambda self:store})()
    data=dictionary.get();result=dictionary.publish({'revision':data['revision']})
    manifest=json.loads(store.objects['gbr/v2/censorship.json']);raw=store.objects[manifest['key']]
    assert sha256(raw).hexdigest()==manifest['sha256'] and result['key']==manifest['key']
    assert all(key.startswith('gbr/v2/censorship') for key,_ in store.written)
    assert store.written[0][1]['immutable'] is True
    assert dictionary.get()['publication']['revision']==data['revision']==dictionary.get()['revision']
    assert set(json.loads(raw)['entries'][0])=={'id','term','normalised','modes','enabled'}
    previous=store.objects['gbr/v2/censorship.json'];store.fail=True
    change(dictionary,entries=[dict(term='new term')])
    with pytest.raises(ValueError,match='conflict'):dictionary.publish({'revision':dictionary.get()['revision']})
    assert store.objects['gbr/v2/censorship.json']==previous


def test_sources_and_statistics_retain_licences_and_uncertainty():
    data=baseline();stats=statistics(data);sources={s['id']:s for s in data['sources']}
    assert stats['total']>3500 and stats['phrases']>500 and stats['ambiguous']>0
    for name in ('cuss','surge','profanity-list'):
        assert sources[name]['licence']=='MIT' and 'Permission is hereby granted' in sources[name]['notice']
        assert len(sources[name]['commit'])==40 and len(sources[name]['sha256'])==64
    assert sources['uk']['licence']=='OGL-UK-3.0' and '2016' in sources['uk']['notice']
    assert sources['drunkonyms-paper']['status']=='reference-only' and sources['ldnoobw-v2']['status']=='not-imported'
    assert stats['words']+stats['phrases']==stats['total']
    assert not any(s['id'] in ('drunkonyms-paper','ldnoobw-v2') for e in data['entries'] for s in e['sources'])


def test_large_dictionary_compiles_once_and_lookup_scales_with_lyrics():
    data=policy(*[(f'lexeme{i}',['corporate']) for i in range(20000)])
    started=time.monotonic();engine=Matcher(data);ws=words(' '.join('lexeme'+str(i) for i in range(5000)))
    assert len(engine.analyse(ws,'corporate')['matched'])==5000
    assert time.monotonic()-started<5


def test_packaged_baseline_has_identical_entries_and_verifies_its_parts(tmp_path):
    items=policy(('pissed',['profanity']),('bladdered',['corporate']))
    raw=json.dumps(items['entries']).encode();part=tmp_path/'part.json';part.write_bytes(raw)
    manifest=tmp_path/'dictionary.json';manifest.write_text(json.dumps({'version':3,'parts':[{'path':'part.json','sha256':sha256(raw).hexdigest()}]}))
    assert baseline(manifest)['entries']==items['entries']
    part.write_bytes(raw+b' ')
    # A manifest revision triggers a new verified load; cached playback never rereads parts.
    manifest.write_text(manifest.read_text()+' ')
    with pytest.raises(ValueError,match='checksum'):baseline(manifest)


def test_dictionary_part_cannot_escape_its_repository(tmp_path):
    manifest=tmp_path/'dictionary.json';manifest.write_text(json.dumps({'version':3,'parts':[{'path':'../outside.json','sha256':'0'*64}]}))
    with pytest.raises(ValueError,match='inside the repository'):baseline(manifest)


def test_dictionary_parts_validate_after_windows_crlf_checkout(tmp_path):
    entries=policy(('pissed',['profanity']),('bladdered',['corporate']))['entries']
    raw=(json.dumps(entries,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    (tmp_path/'part.json').write_bytes(raw.replace(b'\n',b'\r\n'))
    manifest=tmp_path/'dictionary.json'
    manifest.write_text(json.dumps({'version':3,'parts':[{'path':'part.json','sha256':sha256(raw).hexdigest()}]}))
    assert baseline(manifest)['entries']==entries

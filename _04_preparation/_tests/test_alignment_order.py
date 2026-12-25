"""Regression cases for lyrics jumping across source lines after automatic alignment."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import sys
import time
from types import SimpleNamespace
import pytest
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT),str(ROOT/'_04_preparation')]
from _gbr_alignment import ordered_matches,ordered_timings,prepare_alignment,bind_words,lane,alignment_result,merge_alignment
from _gbr_preparation.editorial import lyric_words
from test_preparation import prepared,promote


def worker(name):
    spec=importlib.util.spec_from_file_location('test_order_'+name,ROOT/'_99_tools/_workers_processing'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def assert_ordered(words,duration):
    for backing in (False,True):
        active=[w for w in words if not w.get('omitted') and lane(w)==backing]
        assert all(0<=w['start']<w['end']<=duration for w in active)
        assert all(a['end']<=b['start']+1e-8 for a,b in zip(active,active[1:]))


def test_backing_vocals_do_not_reuse_lead_recognition_and_stay_near_their_phrase():
    words=lyric_words('hello\n(hello again)\nnew chorus\n(another echo)\nfinale')
    recognized=[{'word':text,'start':at,'end':at+.25,'score':.96} for text,at in
                [('hello',2),('hello',3),('again',3.3),('new',8),('chorus',8.3),('another',9),('echo',9.3),('finale',18)]]
    observed,_=worker('alignment').match_words(words,recognized,20)
    assert [w['start'] for w in observed if lane(w)]==[3,3.3,9,9.3]
    sparse,_=worker('alignment').match_words(words,[r for r in recognized if r['start']!=3],20)
    assert next(w for w in sparse if lane(w) and w['text']=='(hello')['start'] is None
    placed,_=prepare_alignment(sparse,20)
    assert_ordered(placed,20)


def test_study_compares_timing_by_word_and_omits_already_checked_anchors():
    from _gbr_alignment_study import comparison
    words=lyric_words('hello (again)')
    for i,word in enumerate(words):word.update(start=1+i,end=1.3+i,estimated=False)
    edited=deepcopy(words);edited[1].update(start=2.25,end=2.6,confirmed=True)
    summary,changes=comparison({'words':words,'refinement':{'window_seconds':12}}, {'words':edited},10)
    assert summary['window_seconds']==12 and summary['lanes']['secondary']['start_error_ms']==250
    assert summary['lanes']['secondary']['adjusted']==1 and changes[1]['end_delta_ms']==300
    words[1]['confirmed']=True
    assert comparison({'words':words},{'words':edited},10)[0]['lanes']['secondary']['compared']==0


def test_automatic_outlier_cannot_drag_following_source_lines_backwards():
    words=lyric_words('first verse\nsecond verse\nthird verse\nlast chorus')
    for i,w in enumerate(words):w.update(start=i+1,end=i+1.6,confidence=.9,estimated=False)
    words[0].update(start=15,end=16)
    original=deepcopy(words);result,info=prepare_alignment(words,20)
    assert words==original and info['rejected_timings']==1 and result[0]['estimated']
    assert [w['id'] for w in result]==[w['id'] for w in words]
    assert [w['line'] for w in result]==[w['line'] for w in words]
    assert result[1]['start']==words[1]['start'];assert_ordered(result,20)


def test_initial_matching_drops_old_guesses_instead_of_overtaking_new_matches():
    words=lyric_words('alpha\nmissing\nomega')
    for w in words:w.update(start=.1,end=.2,estimated=True)
    result,_=worker('alignment').match_words(words,[{'word':'alpha','start':2,'end':2.5,'score':.9},{'word':'omega','start':4,'end':4.5,'score':.9}],10)
    assert result[1]['start'] is None
    result,_=prepare_alignment(result,10)
    assert 2.5<=result[1]['start']<result[1]['end']<=4;assert_ordered(result,10)


def test_repeated_common_word_is_not_a_confident_isolated_asr_anchor():
    words=lyric_words('the alpha\nthe beta\nthe omega')
    result,_=worker('alignment').match_words(words,[{'word':'the','start':8,'end':8.3,'score':.99}],12)
    assert not any(w.get('start') is not None and not w.get('estimated') for w in result)
    assert not any(w.get('alignment_anchor') for w in result)


def test_checked_anchor_bounds_asr_matching_of_repeated_words():
    words=lyric_words('alpha\nchecked\nalpha omega')
    words[1].update(start=5,end=5.5,confirmed=True)
    found=[{'word':'alpha','start':1,'end':1.4,'score':.9},{'word':'alpha','start':6,'end':6.4,'score':.9},{'word':'omega','start':7,'end':7.4,'score':.9}]
    result,_=worker('alignment').match_words(words,found,10)
    assert result[0]['start']==1 and result[2]['start']==6 and result[1]==words[1]
    assert_ordered(prepare_alignment(result,10)[0],10)


def test_ordered_matching_is_maximal_and_not_a_greedy_block_matcher():
    rng=random.Random(13)
    for _ in range(150):
        a=[rng.choice('abcde') for i in range(rng.randint(0,20))];b=[rng.choice('abcde') for i in range(rng.randint(0,20))]
        previous=[0]*(len(b)+1)
        for token in a:
            current=[0]
            for j,other in enumerate(b):current.append(previous[j]+1 if token==other else max(current[-1],previous[j+1]))
            previous=current
        pairs=list(ordered_matches(a,b));assert len(pairs)==previous[-1]
        assert all(a[i]==b[j] for i,j in pairs)
        assert all(i<x and j<y for (i,j),(x,y) in zip(pairs,pairs[1:]))


def test_missing_word_has_room_between_touching_automatic_anchors():
    words=lyric_words('alpha missing omega')
    words[0].update(start=1,end=2,estimated=False);words[2].update(start=2,end=3,estimated=False)
    result,info=prepare_alignment(words,4)
    assert info['rejected_timings']==1;assert_ordered(result,4)
    assert result[1]['estimated']


def test_independent_vocal_lanes_can_overlap_without_crossing_within_either_lane():
    words=lyric_words('lead (soft echo) returns (soft echo)')
    starts=[1,1,2,2,3,4]
    for w,start in zip(words,starts):w.update(start=start,end=start+.5,estimated=False)
    original=deepcopy(words);result,info=prepare_alignment(words,6)
    assert result==original and info['rejected_timings']==0
    assert_ordered(result,6)
    assert result[0]['start']==result[1]['start']


def test_conflicting_checked_words_are_reported_and_not_silently_retimed():
    words=lyric_words('first second')
    words[0].update(start=3,end=4,confirmed=True);words[1].update(start=1,end=2,confirmed=True)
    original=deepcopy(words)
    with pytest.raises(ValueError,match='Checked lyric timings'):prepare_alignment(words,5)
    assert words==original


def test_untimed_and_omitted_words_do_not_take_over_confident_neighbours():
    words=lyric_words('first ignored third fourth')
    words[0].update(start=1,end=2,confirmed=True);words[1]['omitted']=True;words[3].update(start=5,end=6,confirmed=True)
    result,_=prepare_alignment(words,8)
    assert result[1]==words[1] and result[0]==words[0] and result[-1]==words[-1]
    assert 2<=result[2]['start']<result[2]['end']<=5


def test_refinement_windows_do_not_search_overlapping_regions_of_the_same_lane():
    words=lyric_words('\n'.join(' '.join('word'+str(i+j) for j in range(5)) for i in range(0,80,5)))
    windows=worker('alignment_refinement').refinement_windows(words,40,only_missing=True)
    assert len(windows)>=3 and len(windows[0]['indexes'])>5  # Several original lines share one ordered CTC pass.
    assert all(a['end']<=b['start'] for a,b in zip(windows,windows[1:]))
    assert [i for win in windows for i in win['indexes']]==list(range(len(words)))


def test_refinement_discards_out_of_order_model_times_without_losing_any_words():
    words=lyric_words('alpha beta\ngamma delta')
    class Model:
        @staticmethod
        def load_align_model(**kwargs):return object(),{}
        @staticmethod
        def align(segments,*args,**kwargs):return {'word_segments':[{'word':t,'start':s,'end':s+.4,'score':.9} for t,s in zip(segments[0]['text'].split(),[1,6,3,4])]}
    result,info=worker('alignment_refinement').refine(words,None,8,Model,SimpleNamespace(),'cpu',lambda *args,**kwargs:None)
    assert result[1]['start'] is None and info['warnings']
    assert [w['text'] for w in result]==[w['text'] for w in words]
    assert_ordered(prepare_alignment(result,8)[0],8)


def test_worker_token_order_is_bound_by_ids_and_metadata_stays_with_source_lines():
    expected=lyric_words('alpha beta\ngamma delta')
    actual=deepcopy(expected)
    for i,w in enumerate(actual):w.update(start=i+1,end=i+1.5,estimated=False)
    actual.reverse();result=alignment_result({'words':actual},expected,6)
    assert [w['text'] for w in result['words']]==[w['text'] for w in expected]
    assert [w['line'] for w in result['words']]==[w['line'] for w in expected]
    assert_ordered(result['words'],6)
    actual[0]['text']='different'
    with pytest.raises(ValueError,match='differ'):bind_words(expected,actual)


def test_old_automatic_sidecar_is_repaired_on_read_without_rewriting_file(prepared):
    from test_song_alignment import alignment_result as cached
    from _gbr_preparation.service import canonical,digest
    review,prep,_,_,gid,_=prepared;promote(prepared)
    identifier=cached(prep,gid,[.2,2,1,3])
    artifact=review.db.one("SELECT uri FROM generation_artifacts WHERE json_extract(metadata_json,'$.processing_task_id')=?",(identifier,))
    path=Path(artifact['uri']);before=path.read_bytes()
    data=prep.editorial(gid,alignment_only=True)
    assert path.read_bytes()==before and data['alignment_warnings']
    assert [w['text'] for w in data['words']]==['first','line','second','line'];assert_ordered(data['words'],4)


def test_large_matching_and_timestamp_checks_are_bounded():
    words=lyric_words(' '.join('token'+str(i) for i in range(5000)))
    for i,w in enumerate(words):w.update(start=i*.1,end=i*.1+.05,estimated=False)
    start=time.monotonic();pairs=list(ordered_matches([w['text'] for w in words],[w['text'] for w in words]));result,_=prepare_alignment(words,501)
    assert len(pairs)==5000;assert_ordered(result,501);assert time.monotonic()-start<5


def test_loading_old_alignment_is_constrained_by_current_checked_timings():
    current=lyric_words('first second\nthird fourth');aligned=deepcopy(current)
    for w,start in zip(aligned,[.5,1.5,4.5,6.5]):w.update(start=start,end=start+.3,confidence=.9,estimated=False)
    for w,start in zip(current,[3,4,5,7]):w.update(start=start,end=start+.3,estimated=False)
    current[0].update(text='First!',confirmed=True,censor_override='never',parts=[{'text':'First!','start':0,'end':1}])
    current[1].update(break_before=True,censor_override='always')
    original=deepcopy(current);model=deepcopy(aligned)
    result,info=merge_alignment(current,aligned,8)
    assert current==original and aligned==model and result[0]==current[0]
    assert info['rejected_timings']==1 and result[1]['estimated'] and result[1]['confidence'] is None
    assert result[1]['start']>=current[0]['end'] and result[1]['end']<=aligned[2]['start']
    assert result[1]['break_before'] and result[1]['censor_override']=='always'
    assert [w['line'] for w in result]==[w['line'] for w in current];assert_ordered(result,8)


def test_alignment_merge_preserves_omissions_and_checked_part_emphasis():
    current=lyric_words('built (reply) omitted');aligned=deepcopy(current)
    current[0].update(start=1,end=2,confirmed=True,parts=[{'text':'b','start':0,'end':.1},{'text':'uil','start':.1,'end':.9},{'text':'t','start':.9,'end':1}])
    current[2].update(start=3,end=3.5,omitted=True,censor_override='never')
    for i,w in enumerate(aligned):w.update(start=i*.2,end=i*.2+.1,estimated=False)
    result,_=merge_alignment(current,aligned,4)
    assert result[0]==current[0] and result[2]==current[2]
    assert result[1]['start']==.2 and lane(result[1])


def test_alignment_merge_uses_the_current_vocal_lane_override():
    current=lyric_words('lead (echo) returns');aligned=deepcopy(current)
    for w,start in zip(aligned,[1,1,2]):w.update(start=start,end=start+.2,estimated=False)
    current[0].update(start=1,end=1.2,confirmed=True)
    current[1].update(start=1.5,end=1.7,backing=False,vocal_lane='primary',vocal_override=True)
    result,_=merge_alignment(current,aligned,4)
    assert not lane(result[1]) and result[1]['estimated'];assert_ordered(result,4)


def test_alignment_merge_refuses_different_or_reordered_source_words():
    current=lyric_words('first second');aligned=deepcopy(current)
    aligned.reverse()
    with pytest.raises(ValueError,match='Source lyrics changed'):merge_alignment(current,aligned,4)
    with pytest.raises(ValueError,match='Source lyrics changed'):merge_alignment(current,aligned[:1],4)


def test_automatic_vowel_parts_follow_character_timing_and_preserve_manual_splits():
    from _gbr_syllables import lexical_parts,measured_parts,apply_syllables,valid_parts,merge_parts
    word={'text':'hello','start':1.,'end':2.,'language':'en'}
    # A pronunciation dictionary identifies two syllables; character
    # evidence makes the boundary reflect a deliberately stretched vowel.
    parts=lexical_parts('hello','en')
    assert len(parts)==2
    chars=[{'char':c,'start':a,'end':b} for c,a,b in zip('hello',[1.,1.08,1.64,1.8,1.87],[1.07,1.63,1.79,1.86,2.])]
    measured=measured_parts(word,chars)
    assert valid_parts(word,measured)
    assert measured[0]['end']>.6
    assert merge_parts(word,{'parts':measured})['parts']==measured
    manual=apply_syllables(word,explicit=True)
    assert valid_parts(word,manual['parts'])
    assert merge_parts(manual,{'parts':measured})==manual
    assert measured_parts({**word,'confirmed':True},chars) is None
    assert measured_parts({**word,'edited':True},chars)==measured
    assert merge_parts({**word,'edited':True},{'parts':measured})['parts']==measured
    assert measured_parts(word,chars[:-1]) is None


def test_adlib_between_phrase_words_preserves_phrase_anchor_and_evidence():
    words=lyric_words('we go now')
    found=[{'word':word,'start':at,'end':at+.2,'score':.95} for word,at in [('we',1),('yeah',1.3),('go',1.6),('now',2)]]
    result,extra=worker('alignment').match_words(words,found,5)
    assert all(w['alignment_anchor'] for w in result)
    assert [w['word'] for w in extra]==['yeah']
    assert [w['text'] for w in result]==['we','go','now']


def test_vocal_gap_bounds_refinement_without_losing_words():
    import numpy as np
    module=worker('alignment_refinement')
    words=lyric_words('alpha beta\ngamma delta')
    for word,start in zip(words,[.2,.6,1.8,2.2]):
        word.update(start=start,end=start+.25,estimated=False)
    speech=np.ones(3*16000,dtype=np.float32);speech[16000:24000]=0
    gaps=module.vocal_gaps(speech,3)
    assert len(gaps)==1 and gaps[0][0]==1
    windows=module.refinement_windows(words,3,gaps=gaps)
    assert [w['indexes'] for w in windows]==[[0,1],[2,3]]
    assert windows[0]['end']<=windows[1]['start']


def test_dense_missing_lyrics_are_left_unplaced_instead_of_packed():
    words=lyric_words('first ' + ' '.join(['missing']*296) + ' final')
    words[0].update(start=245,end=246,confirmed=True)
    words[-1].update(start=250,end=251,confirmed=True)
    placed,info=prepare_alignment(words,282)
    assert info['unresolved_words']==296
    assert placed[0]==words[0] and placed[-1]==words[-1]
    assert all(w['start'] is None and w['end'] is None for w in placed[1:-1])
    assert not worker('alignment_refinement').refinement_windows(placed,282)
    assert not alignment_result({'words':placed,'approved':True},words,282)['approved']

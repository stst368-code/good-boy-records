"""Copy/paste keeps lyric annotations and creates independently editable words."""
from copy import deepcopy
import pytest
from test_lyric_editing import javascript
from _gbr_preparation.editorial import lyric_words,validate_lyrics
from _gbr_preparation.project_model import presentation_lines,projected_words
from _gbr_vocals import public_lines


def test_copy_snapshot_paste_round_trip_keeps_duration_emphasis_and_decisions():
    original=lyric_words('built (echo) returns')
    for word,(start,end) in zip(original,[(1,1.5),(1.2,1.9),(3,3.5)]):
        word.update(start=start,end=end,confidence=.81,confirmed=True,estimated=False)
    original[0].update(parts=[{'text':'b','start':0,'end':.1},{'text':'uil','start':.1,'end':.9},{'text':'t','start':.9,'end':1}],censor_override='never')
    result=javascript("const original=structuredClone(input),p={words:input,approved:true};const clip=m.copyWords(p,new Set(input.slice(0,2).map(w=>w.id)));const copied=structuredClone(clip);p.words[0].text='changed';p.words=original;const made=m.pasteWords(p,clip,5,10);console.log(JSON.stringify({project:p,clip,copied,made}));",deepcopy(original))
    assert result['clip']==result['copied'] and not result['project']['approved']
    # Existing source tokens stay in source order, with independent new IDs.
    saved=validate_lyrics(result['project'],original,10)
    made=[w for w in saved if w['id'] not in {w['id'] for w in original}]
    assert len(made)==2 and len({w['id'] for w in saved})==5
    for before,after in zip(original,made):
        for key in ['text','source_text','parts','confidence','confirmed','estimated','backing','language','censor_override']:
            assert after.get(key,'auto' if key=='censor_override' else None)==before.get(key,'auto' if key=='censor_override' else None),key
        assert after['start']==pytest.approx(before['start']+4)
        assert after['end']==pytest.approx(before['end']+4)
    for before,after in zip(original,[w for w in saved if not w.get('manual')]):
        assert all(after.get(key)==value for key,value in before.items())


def test_pasting_at_cursor_pushes_only_contacted_words_without_trimming():
    original=[{'id':str(i),'text':text,'start':start,'end':end} for i,(text,start,end) in enumerate([('one',1,2),('two',2.2,3),('three',8,9)])]
    result=javascript("const p={words:input};const clip=m.copyWords(p,new Set(['0']));const made=m.pasteWords(p,clip,1.5,10);console.log(JSON.stringify({words:p.words,made}));",original)
    assert [(w['start'],w['end']) for w in result['words']]==[(1.5,2.5),(2.5,3.5),(3.5,4.3),(8,9)]
    assert [w['id'] for w in result['words'][1:]]==['0','1','2']
    assert result['words'][-1]==original[-1]


def test_boundary_failure_is_atomic_and_clipboard_is_reusable():
    original=[{'id':'a','text':'one','start':1,'end':2}]
    result=javascript("const p={words:input,approved:true},clip=m.copyWords(p,new Set(['a']));let error;try{m.pasteWords(p,clip,1.5,3)}catch(e){error=e.message}console.log(JSON.stringify({p,clip,error}));",original)
    assert result['p']=={'words':original,'approved':True}
    assert 'will not fit' in result['error']
    assert result['clip']['words'][0]['start']==0


def test_punctuation_creates_consistent_display_blocks_without_retiming():
    original=lyric_words('Hello, world. Really? Yes! Again')
    for i,word in enumerate(original):word.update(start=i,end=i+.8,break_before=False)
    groups=javascript("console.log(JSON.stringify(m.lyricBlocks(input).map(a=>a.map(w=>w.text))));",original)
    assert groups==[['Hello,'],['world.'],['Really?'],['Yes!'],['Again']]
    assert [[w['text'] for w in line] for line in presentation_lines(original)]==groups
    projected=projected_words({'segments':[{'id':'music','kind':'audio','mode':'normal','start':0,'end':6}],'words':original})
    assert [line['text'] for line in public_lines(projected)]==['Hello','world','Really?','Yes!','Again']
    for before,after in zip(original,projected):
        assert (after['start'],after['end'])==pytest.approx((before['start'],before['end']))

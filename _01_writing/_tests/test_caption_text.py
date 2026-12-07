"""Caption fields and the complete source stay in sync without losing other text."""
import json
from pathlib import Path
import subprocess

from test_authoring import SECTIONS,compose,split_caption

MODULE=Path(__file__).resolve().parents[1]/'_static/caption-text.js'
SCHEMA=[{'name':name,'fields':[{'key':key,'label':label} for key,label in fields]} for name,fields in SECTIONS]


def javascript(script,value):
    loader="import fs from 'node:fs';const m=await import('data:text/javascript;base64,'+Buffer.from(fs.readFileSync(process.argv[1],'utf8')).toString('base64'));const input=JSON.parse(fs.readFileSync(0,'utf8'));const sections=input.sections;"
    return json.loads(subprocess.check_output(['node','--input-type=module','-e',loader+script,str(MODULE)],input=json.dumps({'sections':SCHEMA,**value}).encode()))


def test_caption_boxes_use_the_existing_labels_and_multiline_parsing():
    text=compose({'basic':'BPM is 128.','vocal_style':'Clear singing\nA quiet second line','primary':'Guitars and bass'})
    result=javascript('console.log(JSON.stringify(m.captionDocument(input.text,sections).fields));',{'text':text})
    assert result==split_caption(text)
    assert result['vocal_style']=='Clear singing\nA quiet second line'


def test_editing_one_box_preserves_unrelated_source_format_and_extra_text():
    text='Unlabelled introduction stays here.\r\n## Global Metadata\r\n1. Basic Attributes: 128 BPM\r\n\r\n## Vocal Details\r\nA. Vocal Style: Old voice\r\n  More detail\r\n\r\n## Arrangement\r\nPrimary: Guitars\r\n'
    result=javascript('console.log(JSON.stringify(m.replaceCaptionField(input.text,"vocal_style","New voice",sections)));',{'text':text})
    assert result==text.replace('Old voice\r\n  More detail','New voice')
    assert javascript('console.log(JSON.stringify(m.captionDocument(input.text,sections).fields.vocal_style));',{'text':result})=='New voice'


def test_missing_field_is_added_to_its_section_and_empty_box_clears_old_value():
    text='Global Metadata\nBasic Attributes: Fast\nVocal Details\nVocal Style: Soft\nArrangement\nPrimary: Piano\n'
    added=javascript('console.log(JSON.stringify(m.replaceCaptionField(input.text,"harmony","A choir",sections)));',{'text':text})
    assert added.index('Harmony/Backing Vocals: A choir')<added.index('Arrangement')
    cleared=javascript('console.log(JSON.stringify(m.replaceCaptionField(input.text,"vocal_style","",sections)));',{'text':added})
    assert 'Vocal Style: \n' in cleared and 'Primary: Piano' in cleared


def test_new_caption_box_and_full_text_have_the_same_canonical_shape():
    result=javascript('console.log(JSON.stringify(m.replaceCaptionField("","primary","Piano",sections,{basic:"80 BPM"})));',{})
    assert result==compose({'basic':'80 BPM','primary':'Piano'})

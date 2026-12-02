"""Annotation-only vocal lanes and censor decisions. Never changes word timings."""
from copy import deepcopy
from pathlib import Path
import json
import re
import unicodedata

VERSION = 1
DICTIONARY = Path(__file__).with_name('_gbr_censor_words.json')


def vocabulary():
    return set(json.loads(DICTIONARY.read_text(encoding='utf-8'))['words'])


def token(value):
    return ''.join(c for c in unicodedata.normalize('NFKC',str(value)).casefold() if c.isalpha())


def ends_line(text):
    return bool(re.search(r'''[,.!?，。！？][)\]"'’”]*$''',str(text or '')))


def display_text(text):
    return re.sub(r'[,\.，。]','',str(text))


def annotate(words, source_words=None):
    """Keep IDs, spelling, positions, approval and user overrides intact."""
    result=deepcopy(words);depth=0
    original={w['id']:w for w in source_words or [] if w.get('id')}
    terms=vocabulary()
    for word in result:
        text=str(word.get('source_text') or word.get('text') or '')
        backing=depth>0 or '(' in text or '[' in text
        depth=max(0,depth+text.count('(')+text.count('[')-text.count(')')-text.count(']'))
        source=original.get(word.get('source_id') or word.get('id'))
        if not word.get('vocal_override'):
            # Projected words are sorted by audio time. Their two lanes may
            # overlap, so bracket depth must not reclassify intervening lead
            # words after the source-order assignment has already been saved.
            word['backing']=(word['vocal_lane']=='secondary') if word.get('vocal_lane') in {'primary','secondary'} else bool(backing or (source or {}).get('backing') or word.get('backing'))
        word['vocal_lane']='secondary' if word.get('backing') else 'primary'
        override=word.get('censor_override','auto')
        word['censor']=override=='always' or override!='never' and token(word.get('text','')) in terms
        word['vocal_version']=VERSION
    return result


def public_lines(words):
    from collections import OrderedDict
    words=annotate(words);groups=OrderedDict();serial={'primary':0,'secondary':0};last={};previous={}
    for word in words:
        if word.get('omitted') or word.get('start') is None or word.get('end') is None:continue
        lane=word['vocal_lane'];base=(word.get('section',''),word.get('line'))
        if word.get('break_before') or last.get(lane)!=base or ends_line(previous.get(lane,'')):serial[lane]+=1
        previous[lane]=word.get('text','')
        last[lane]=base;key=(lane,serial[lane],base)
        keys=('id','text','start','end','parts','language','backing','vocal_lane','censor','censor_override','vocal_override')
        groups.setdefault(key,[]).append({k:word[k] for k in keys if k in word})
    return [{'text':' '.join(display_text(w['text']) for w in block),'vocal_lane':key[0],
             'start':min(w['start'] for w in block),'end':max(w['end'] for w in block),'words':block}
            for key,block in groups.items()]

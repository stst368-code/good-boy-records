"""Versioned, local censorship dictionaries and deterministic token matching.

Stored automatic flags are observations, never a substitute for this dictionary.
Only censor_override=always/never is an authoritative per-word decision.
"""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import math
import re
import unicodedata

BASELINE=Path(__file__).with_name('_gbr_censor_words.json')
MODES=('profanity','corporate')
CATEGORIES=('profanity','vulgar-slang','sexual','discriminatory','insults','bodily-functions','alcohol','intoxication','drugs','violence','weapons','death','illness','crime','threats','workplace','custom')
MAX_ENTRIES=20000


def tokens(value):
    value=unicodedata.normalize('NFKC',str(value)).lower().replace('’',"'").replace('‘',"'")
    result=[];word=''
    for i,c in enumerate(value):
        if unicodedata.category(c)[0] in 'LMN':word+=c
        elif c=="'" and word and i+1<len(value) and unicodedata.category(value[i+1])[0] in 'LMN':continue
        else:
            if word:result.append(word);word=''
    if word:result.append(word)
    return result


def normalise(value):return ' '.join(tokens(value))
def entry_id(value):return 'c_'+sha256(normalise(value).encode()).hexdigest()[:20]
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def revision(value):return sha256(canonical(value).encode()).hexdigest()


def entry(value,custom=False):
    if not isinstance(value,dict):raise ValueError('Dictionary entries must be objects')
    term=value.get('term',value.get('word',''))
    if not isinstance(term,str) or not term.strip() or len(term)>200 or any(ord(c)<32 for c in term):raise ValueError('Use a word or phrase of 1–200 characters')
    normal=normalise(term)
    if not normal or len(normal.split())>12:raise ValueError('Use a phrase of up to 12 tokens')
    categories=value.get('categories',['custom'])
    if not isinstance(categories,list) or not categories or any(c not in CATEGORIES for c in categories):raise ValueError('Choose known dictionary categories')
    modes=value.get('modes',['corporate'])
    if not isinstance(modes,list) or any(m not in MODES for m in modes):raise ValueError('Choose Profanity or Corporate modes')
    severity=value.get('severity')
    if severity is not None and (type(severity) is not int or not 1<=severity<=4):raise ValueError('Severity must be 1–4 or unknown')
    for key in ('enabled','ambiguous'):
        if type(value.get(key,True if key=='enabled' else False)) is not bool:raise ValueError('Invalid '+key+' flag')
    sources=value.get('sources',[{'id':'custom'}])
    if not isinstance(sources,list) or len(sources)>20 or any(not isinstance(s,dict) or not isinstance(s.get('id'),str) or len(canonical(s))>3000 for s in sources):raise ValueError('Invalid source metadata')
    notes=value.get('notes','')
    if not isinstance(notes,str) or len(notes)>2000:raise ValueError('Notes may contain up to 2,000 characters')
    if 'profanity' in modes:modes=list(MODES)
    return dict(id=entry_id(term),term=term.strip(),normalised=normal,categories=sorted(set(categories)),severity=severity,
                ambiguous=value.get('ambiguous',False),modes=sorted(set(modes)),enabled=value.get('enabled',True),
                sources=deepcopy(sources),custom=bool(custom),notes=notes)


def document(value):
    if not isinstance(value,dict):raise ValueError('Invalid dictionary document')
    if 'entries' not in value:
        # Compatibility with the original two-list asset, including local lists.
        value={**value,'entries':[dict(term=t,categories=['profanity'],modes=list(MODES)) for t in value.get('words',[])]+[
            dict(term=t,categories=['workplace'],modes=['corporate']) for t in value.get('corporate',{}).get('words',[])+value.get('corporate',{}).get('phrases',[])]}
    raw=value['entries']
    if not isinstance(raw,list) or len(raw)>MAX_ENTRIES:raise ValueError('Use up to 20,000 dictionary entries')
    entries={}
    for item in raw:
        if not isinstance(item,dict):raise ValueError('Dictionary entries must be objects')
        clean=entry(item,item.get('custom',False));entries[clean['id']]=clean
    result={'version':3,'sources':deepcopy(value.get('sources',[])),'entries':sorted(entries.values(),key=lambda e:e['normalised'])}
    result['revision']=revision(result)
    return result


@lru_cache(maxsize=8)
def _baseline(path,stamp):
    path=Path(path)
    if path==BASELINE and not path.is_file():
        # The Python Worker includes this same licensed baseline as a generated module.
        from _gbr_cloud._bundled_data import BASELINE as bundled
        return deepcopy(bundled)
    raw=json.loads(path.read_text(encoding='utf-8'))
    parts=raw.get('parts',[])
    if not isinstance(parts,list) or len(parts)>1024:raise ValueError('Invalid baseline dictionary parts')
    if parts:
        entries=list(raw.get('entries',[]));size=0
        for item in parts:
            if not isinstance(item,dict) or not isinstance(item.get('path'),str):raise ValueError('Invalid dictionary part')
            part=path.parent/item['path']
            if Path(item['path']).is_absolute() or not part.resolve().is_relative_to(path.parent.resolve()):raise ValueError('Dictionary parts must remain inside the repository')
            size+=part.stat().st_size
            if size>64*1024**2:raise ValueError('Baseline dictionary exceeds 64 MiB')
            data=part.read_bytes().replace(b'\r\n',b'\n')  # Git Windows checkouts may use CRLF.
            if sha256(data).hexdigest()!=item.get('sha256'):raise ValueError('Dictionary part checksum mismatch: '+item['path'])
            values=json.loads(data)
            if not isinstance(values,list):raise ValueError('Dictionary part must contain entries')
            entries.extend(values)
        raw['entries']=entries
    return document(raw)
def baseline(path=None):
    path=Path(path or BASELINE)
    return deepcopy(_baseline(str(path),path.stat().st_mtime_ns if path.is_file() else 0))


class Matcher:
    def __init__(self,data):
        self.document=data;self.by_id={e['id']:e for e in data['entries']};self.index={m:{} for m in MODES}
        for item in data['entries']:
            if not item['enabled']:continue
            ts=item['normalised'].split()
            for mode in item['modes']:
                node=self.index[mode]
                for token in ts:node=node.setdefault(token,{})
                node.setdefault('',[]).append(item['id'])

    def analyse(self,words,mode='profanity'):
        if mode=='none':return {'matched':[],'matches':[]}
        if mode not in MODES:raise ValueError('Unknown censorship mode')
        hits=[];marked=set()
        for backing in (False,True):
            stream=[]
            for index,word in enumerate(words):
                lane=bool(word.get('backing')) if word.get('vocal_override') else word.get('vocal_lane')=='secondary' if word.get('vocal_lane') in ('primary','secondary') else bool(word.get('backing'))
                if lane!=backing:continue
                ts=tokens(word.get('text',''))
                # Omitted words and sentence stops cannot join innocent fragments.
                if word.get('omitted'):stream.append((None,index));continue
                stream.extend((t,index) for t in ts)
                if re.search(r'[.!?。！？][)\]"\'’”]*$',str(word.get('text',''))):stream.append((None,index))
            for start,(token,wi) in enumerate(stream):
                node=self.index[mode];indices=[];previous=wi
                for cursor in range(start,min(len(stream),start+12)):
                    t,index=stream[cursor]
                    if t not in node:break
                    a,b=words[previous].get('end'),words[index].get('start')
                    if index!=previous and isinstance(a,(int,float)) and isinstance(b,(int,float)) and b-a>1:break
                    node=node[t];previous=index
                    if index not in indices:indices.append(index)
                    if '' in node:
                        chosen=[i for i in indices if words[i].get('censor_override')!='never']
                        if chosen:
                            marked.update(chosen)
                            for eid in node['']:hits.append({'entry_id':eid,'indices':indices[:],'masked_indices':chosen,'phrase':self.by_id[eid]['term']})
        for index,word in enumerate(words):
            if not word.get('omitted') and word.get('censor_override')=='always':
                marked.add(index);hits.append({'entry_id':None,'indices':[index],'masked_indices':[index],'phrase':'Track override'})
        return {'matched':sorted(marked),'matches':hits}

    def annotate(self,words):
        result=deepcopy(words);analyses={m:self.analyse(result,m) for m in MODES}
        automatic=[{**w,'censor_override':'auto'} for w in result]
        auto={m:self.analyse(automatic,m) for m in MODES} if any(w.get('censor_override') in ('always','never') for w in result) else analyses
        modes={m:set(a['matched']) for m,a in analyses.items()}
        auto_modes={m:set(a['matched']) for m,a in auto.items()}
        reasons={i:[] for i in range(len(result))}
        for m,analysis in auto.items():
            for hit in analysis['matches']:
                for i in hit['indices']:reasons[i].append({**hit,'mode':m})
        for i,word in enumerate(result):
            word['censor']=i in modes['profanity'];word['censor_modes']=[m for m in MODES if i in modes[m]]
            word['censor_automatic_modes']=[m for m in MODES if i in auto_modes[m]]
            word['censor_matches']=reasons[i];word['censor_revision']=self.document.get('revision','')
        return result


def statistics(data):
    entries=data['entries'];enabled=[e for e in entries if e['enabled']]
    return dict(total=len(entries),enabled=len(enabled),disabled=len(entries)-len(enabled),words=sum(' ' not in e['normalised'] for e in entries),
                phrases=sum(' ' in e['normalised'] for e in entries),custom=sum(e['custom'] for e in entries),
                ambiguous=sum(e['ambiguous'] for e in entries),categories=dict(Counter(c for e in entries for c in e['categories'])),
                modes={m:sum(m in e['modes'] for e in enabled) for m in MODES})


def runtime(data):
    """Public lexical asset: no track text, local paths or operator notes."""
    return {'version':3,'revision':data['revision'],'sources':deepcopy(data.get('sources',[])),
            'entries':[{k:e[k] for k in ('id','term','normalised','modes','enabled')} for e in data['entries']]}


@lru_cache(maxsize=8)
def _matcher(path,stamp):return Matcher(baseline(path))
def default_matcher():return _matcher(str(BASELINE),BASELINE.stat().st_mtime_ns if BASELINE.is_file() else 0)

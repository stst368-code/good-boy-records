"""Review-first importer: catalogue matches never manufacture components."""
import re
from collections import defaultdict
from difflib import SequenceMatcher
from .caption_fields import LABELS, SECTIONS, compose
from .caption_components import library, catalogue, component_id
from .caption_terms import MATCHERS, normal
from .caption_recipe import Recipe, render, TEMPO, TONALITY, METER

KINDS = {
    'basic': ('style',), 'emotion': ('mood',), 'imagery': (),
    'sonics': ('production',), 'timbre': ('gender','register','timbre'),
    'vocal_style': ('delivery',), 'harmony': ('backing',), 'vocal_fx': ('effect',),
    'primary': ('instrument','technique','lifecycle'), 'secondary': ('instrument','technique','lifecycle','layer'),
    'groove': ('section','instrument','groove'), 'textures': ('effect',),
}
IMPORT_TEMPO = re.compile(r'\bbpm\s*(?:is|:|=)?\s*(\d{1,3})(?:\s*(?:[-–—]|to)\s*(\d{1,3}))?\b|\b(\d{1,3})(?:\s*(?:[-–—]|to)\s*(\d{1,3}))?\s*bpm\b',re.I)
IMPORT_KEY = re.compile(r'\b(?:key is )?([A-G][b#]?)(?:, and scale is)?\s+(major|minor|dorian|phrygian|lydian|mixolydian|locrian|harmonic minor|melodic minor)\b',re.I)
VOICE = re.compile(r'\bSinger\s+([A-P])\s*(?:\((lead|backing|duet|choir)\))?\s*:?\s*', re.I)
NEGATIVE = re.compile(r'\b(?:no|not|without|avoid|never|rather than|instead of)\b',re.I)
HEADINGS = [heading for heading,_ in SECTIONS]
LABEL_ALIASES = {'basic':['Basic Attributes','Basic Attribute'], 'emotion':['Global Emotional Progression','Emotional Progression'],
    'imagery':['Application Scenarios & Imagery','Application Scenarios and Imagery'],
    'sonics':['Sonics & Production Profile','Sonics and Production Profile','Production Profile'],
    'timbre':['Vocal Gender & Timbre','Vocal Gender and Timbre'], 'harmony':['Harmony/Backing Vocals','Harmony / Backing Vocals','Backing Vocals'],
    'groove':['Groove & Foundation Progression','Groove and Foundation Progression'],
    'textures':['Embellishments, Textures & Spatial FX','Embellishments, Textures and Spatial FX']}

def field_blocks(text):
    """Offsets into the original string, including multiline field bodies."""
    blocks=[];active=None;at=0
    for line in text.splitlines(keepends=True):
        clean=line.rstrip('\r\n')
        prefix=re.match(r'^\s*(?:(?:#{1,6}|[-+•]|\d+[.)])\s+)?(?:\*\*|__)?\s*',clean)
        start=prefix.end(); body=clean[start:]
        heading=re.sub(r'[*_:#\s]+$','',body).strip().casefold()
        found=None
        for field,label in LABELS.items():
            for name in LABEL_ALIASES.get(field,[label]):
                m=re.match(re.escape(name)+r'\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?[ \t]*',body,re.I)
                if m:
                    found=(field,at+start+m.end());break
            if found:break
        boundary=found or heading in [h.casefold() for h in HEADINGS] or body.lower().startswith('instrument lifecycle description')
        if boundary and active:
            active['end']=at
            while active['end']>active['start'] and text[active['end']-1] in '\r\n':active['end']-=1
            blocks.append(active);active=None
        if found:active={'field':found[0],'start':found[1],'end':0}
        at+=len(line)
    if active:
        active['end']=len(text)
        while active['end']>active['start'] and text[active['end']-1] in '\r\n':active['end']-=1
        blocks.append(active)
    return blocks


def normalize_caption(text):
    """Canonical headings for MiniMax, while retaining all non-structural wording."""
    blocks=field_blocks(text)
    fields={key:'' for key in LABELS}
    for b in blocks:
        value=text[b['start']:b['end']].strip()
        fields[b['field']]+=('\n' if fields[b['field']] else '')+value
    extras=[]
    at=0
    for line in text.splitlines(keepends=True):
        if not any(b['start']<=at<b['end'] or at<=b['start']<at+len(line) for b in blocks):
            cleaned=re.sub(r'^[\s#*_-]+|[\s*_:]+$','',line).strip()
            if cleaned and cleaned.casefold() not in [h.casefold() for h in HEADINGS] and not cleaned.lower().startswith('instrument lifecycle description'):
                extras.append(line.strip())
        at+=len(line)
    if extras:fields['imagery']+=('\n' if fields['imagery'] else '')+'\n'.join(extras)
    return compose(fields) if any(fields.values()) else text


def pattern(label):
    words=re.split(r'[\s‐‑–—-]+',label.strip())
    return re.compile(r'(?<![\w])'+r'[\s‐‑–—-]+'.join(map(re.escape,words))+r'(?![\w])',re.I)


def choose_root(folder,text,chosen):
    rows=catalogue(folder)
    if chosen:
        if chosen not in rows:raise ValueError('Choose an existing caption root')
        return chosen
    basic=' '.join(text[b['start']:b['end']] for b in field_blocks(text) if b['field']=='basic')
    direct=[root for root in rows if pattern(root).search(basic)]
    if len(direct)==1:return direct[0]
    candidates={root for root,refs in rows.items() for _,origin,_,styles in refs if origin=='official'
                for style in styles if style and len(style)>3 and pattern(style).search(basic)}
    if len(candidates)==1:return next(iter(candidates))
    return None


def review(folder,text,root='',source='both',resolutions=None):
    root=choose_root(folder,text,root)
    if not root:return {'root':None,'roots':list(catalogue(folder)),'message':'Choose a genre root to resolve the pasted caption.'}
    cat=library(folder,root,source)['components']
    all_items=library(folder,root)['components']
    recipe={'root':root,'styles':[],'moods':[],'production':[],'effects':[],'backing':[],
            'singers':[],'instruments':[],'arrangement':[],'phrases':{},'notes':{}}
    spans=[]; blocks=field_blocks(text); resolutions=resolutions or {}
    def append(values,item):
        if item not in values and len(values)<24:values.append(item)
        return item in values
    def voice(body,pos):
        # A speaker prefix is local to its field, but singer letters are shared.
        marks=list(VOICE.finditer(body[:pos]))
        index=ord(marks[-1][1].upper())-65 if marks else 0
        while len(recipe['singers'])<=index:
            recipe['singers'].append({'role':'lead','timbre':[],'delivery':[],'effects':[]})
        v=recipe['singers'][index]
        if marks and marks[-1][2]:v['role']=marks[-1][2].lower()
        return v
    def part_for(field,body,pos):
        found=[s for s in spans if s['field']==field and s.get('kind')=='instrument' and s['status']=='exact' and s['end']<=pos]
        return next((p for p in reversed(recipe['instruments']) if p['role']==field and
                     (not found or p['instrument']==found[-1].get('id'))),None)
    def apply(field,item,body,pos,absolute):
        kind,uid=item['kind'],item['id']
        if kind=='style':return append(recipe['styles'],uid)
        lane={'mood':'moods','production':'production','backing':'backing'}
        if kind in lane:return False if kind=='backing' and recipe.get('instrumental') else append(recipe[lane[kind]],uid)
        if kind.startswith('phrase.'):return append(recipe['phrases'].setdefault(field,[]),uid)
        if field in ('timbre','vocal_style','vocal_fx'):
            if recipe.get('instrumental'):return False
            v=voice(body,pos)
            if kind in ('gender','register'):
                if v.get(kind) not in (None,uid):return False
                v[kind]=uid;return True
            key={'delivery':'delivery','timbre':'timbre','effect':'effects'}.get(kind)
            return bool(key and append(v[key],uid))
        if field in ('primary','secondary'):
            if kind=='instrument':
                if len(recipe['instruments'])>=64:return False
                if not any(p['instrument']==uid and p['role']==field for p in recipe['instruments']):
                    recipe['instruments'].append({'instrument':uid,'role':field,'techniques':[]})
                return True
            if kind=='layer':
                if uid==component_id(root,'layer','No secondary instruments') and any(p['role']=='secondary' for p in recipe['instruments']):return False
                recipe['secondary_layer']=uid;return True
            p=part_for(field,body,absolute)
            if not p:return False
            if kind=='technique':return append(p['techniques'],uid)
            if kind=='lifecycle' and p.get('lifecycle') in (None,uid):p['lifecycle']=uid;return True
        if field=='groove':
            if kind=='section':
                if len(recipe['arrangement'])>=64:return False
                recipe['arrangement'].append({'section':uid,'instruments':[],'groove':[]});return True
            if not recipe['arrangement']:return False
            if kind=='groove':return append(recipe['arrangement'][-1]['groove'],uid)
            if kind=='instrument' and any(p['instrument']==uid for p in recipe['instruments']):
                return append(recipe['arrangement'][-1]['instruments'],uid)
        if field=='textures' and kind=='effect':return append(recipe['effects'],uid)
        return False

    for block in blocks:
        field,start,end=block['field'],block['start'],block['end'];body=text[start:end]
        candidates=defaultdict(list)
        def candidate(a,b,item,status='exact',value=None):
            candidates[(a,b)].append({'item':item,'status':status,'value':value})
        if field=='basic':
            for m in pattern(root).finditer(body):candidate(*m.span(),None,value={'root':root})
            for m in IMPORT_TEMPO.finditer(body):
                lo=int(m[1] or m[3]);hi=int(m[2] or m[4] or 0)
                if lo and (not hi or hi>lo):candidate(*m.span(),None,value={'tempo':{'mode':'range' if hi else 'fixed','bpm':lo,'upper':hi or None}})
            for m in IMPORT_KEY.finditer(body):candidate(*m.span(),None,value={'key':m[1].capitalize(),'scale':m[2].lower()})
            for m in METER.finditer(body):candidate(*m.span(),None,value={'meter':m[0]})
            if not IMPORT_KEY.search(body):
                for m in re.finditer(r'\b(?:key|scale)\s+is\s+(major|minor)\b',body,re.I):candidate(*m.span(),None,value={'scale':m[1].lower()})
        if field=='timbre':
            for m in re.finditer(r'\b(?:instrumental throughout(?:, without vocals)?|no vocals|instrumental only)\b',body,re.I):
                candidate(*m.span(),None,value={'instrumental':True})
        allowed=KINDS[field]
        for item in cat.values():
            kind=item['kind']
            if kind not in allowed:continue
            for m in pattern(item['label']).finditer(body):candidate(*m.span(),item)
            if kind in MATCHERS:
                for alias,label in MATCHERS[kind][1].items():
                    if normal(label)!=normal(item['label']) or normal(alias)==normal(label):continue
                    for m in pattern(alias).finditer(body):candidate(*m.span(),item,'partial')
        # Full source phrases are a fallback, not a second copy of mapped bricks.
        if not candidates and field!='basic':
            for item in cat.values():
                if item['kind']=='phrase.'+field and normal(item['label']).rstrip('.!?,')==normal(body).rstrip('.!?,'):
                    candidate(0,len(body),item)
        # Explicitly selected resolutions can also refer to newly added custom bricks.
        for key,uid in resolutions.items():
            try:a,b=map(int,key.split(':'))
            except (TypeError,ValueError):continue
            item=all_items.get(uid)
            if start<=a<b<=end and item and item['kind'] in (*allowed,'phrase.'+field):
                candidates[(a-start,b-start)]=[{'item':item,'status':'exact','value':None,'confirmed':True}]
        scalar_values=defaultdict(set)
        for options in candidates.values():
            for opt in options:
                for k,v in (opt.get('value') or {}).items():
                    if k!='root':scalar_values[k].add(str(v))
        conflicting={k for k,v in scalar_values.items() if len(v)>1}
        occupied=[False]*len(body)
        for (a,b),values in sorted(candidates.items(),key=lambda entry:(entry[0][0],-(entry[0][1]-entry[0][0]))):
            if any(occupied[a:b]):continue
            occupied[a:b]=[True]*(b-a)
            unique={v['item']['id'] if v['item'] else str(v['value']):v for v in values}
            choices=[{'id':v['item']['id'],'label':v['item']['label'],'kind':v['item']['kind']} for v in unique.values() if v['item']]
            v=next(iter(unique.values()));item=v['item']
            status='exact' if len(unique)==1 and v['status']=='exact' else 'partial'
            preceding=re.split(r'[.;:!?,\n]',body[:a])[-1]
            if NEGATIVE.search(preceding) and not v.get('confirmed'):status='partial'
            if v.get('value') and (set(v['value'])&conflicting):status='partial'
            if status=='exact':
                if v['value']:
                    if v['value'].get('instrumental') and (any(recipe.get('singers',[])) or any(b['field'] in ('vocal_style','vocal_fx','harmony') and text[b['start']:b['end']].strip() for b in blocks)):status='partial'
                    elif any(k!='root' and recipe.get(k) not in (None,val) for k,val in v['value'].items()):status='partial'
                    else:recipe.update(v['value'])
                elif not apply(field,item,body,a,start+a):status='partial'
            spans.append({'start':start+a,'end':start+b,'field':field,'status':status,'id':item['id'] if item and status=='exact' else None,
                          'kind':item['kind'] if item else 'field','label':item['label'] if item else str(v['value']),
                          'choices':choices if status=='partial' else []})
        # Highlight unmatched meaningful text; leave structural punctuation and speaker labels neutral.
        for match in VOICE.finditer(body):
            occupied[match.start():match.end()]=[True]*(match.end()-match.start())
        for m in re.finditer(r'[^,;.!?\n]+', ''.join(' ' if yes else ch for yes,ch in zip(occupied,body))):
            a,b=m.span()
            while a<b and (occupied[a] or not body[a].isalnum()):a+=1
            while b>a and (occupied[b-1] or not body[b-1].isalnum()):b-=1
            # Split at existing exact/partial matches so ranges never overlap.
            for gap in re.finditer(r'[^\x00]+',''.join('\x00' if occupied[i] else body[i] for i in range(a,b))):
                x,y=a+gap.start(),a+gap.end();value=body[x:y].strip()
                if not re.search(r'\w',value) or normal(value) in {'and','then','the','a','with','in','is','of','starts','the mood starts','then becomes'}:continue
                x+=len(body[x:y])-len(body[x:y].lstrip());y=x+len(value)
                kinds=[*allowed]+(['phrase.'+field] if field!='basic' else [])
                fuzzy=[]
                if 3<=len(value)<=80 and len(value.split())<=5:
                    for item in cat.values():
                        if item['kind'] not in allowed:continue
                        a1,b1=normal(value),normal(item['label'])
                        if a1[0:1]!=b1[0:1]:continue
                        score=SequenceMatcher(None,a1,b1).ratio()
                        if score>=.82:fuzzy.append((score,item))
                choices=[{'id':item['id'],'label':item['label'],'kind':item['kind']} for _,item in sorted(fuzzy,key=lambda x:(-x[0],x[1]['id']))[:3]]
                spans.append({'start':start+x,'end':start+y,'field':field,'status':'partial' if choices else 'unmatched','label':value,'kinds':kinds,'choices':choices})
    at=0
    for line in text.splitlines(keepends=True):
        cleaned=re.sub(r'^[\s#*_-]+|[\s*_:]+$','',line).strip()
        if cleaned and cleaned.casefold() not in [h.casefold() for h in HEADINGS] and not cleaned.lower().startswith('instrument lifecycle description') and not any(b['start']<=at<b['end'] or at<=b['start']<=at+len(line)-1 for b in blocks):
            spans.append({'start':at,'end':at+len(line.rstrip('\r\n')),'field':'unclassified','status':'unmatched','label':cleaned,'kinds':[],'choices':[]})
        at+=len(line)
    model=Recipe.model_validate(recipe)
    canonical=render(folder,model)
    imported={'original':text,'blocks':blocks,'matches':[{'start':s['start'],'end':s['end'],'field':s['field']} for s in spans if s['status']=='exact'],
              'baseline':canonical['fields']}
    recipe={**canonical['recipe'],'imported':imported}
    return {'root':root,'recipe':recipe,'spans':sorted(spans,key=lambda s:(s['start'],s['end'])),
            'selected':canonical['selected'],'fields':canonical['fields'],'caption':normalize_caption(text)}

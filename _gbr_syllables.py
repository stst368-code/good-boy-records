"""Optional lexical stress on the word timings already measured by WhisperX."""
from functools import lru_cache
import re
import math
import unicodedata

EMPHASIS={0:100,1:145,2:120}
WORD=re.compile(r"^([^\w]*)([^\W\d_]+(?:['’][^\W\d_]+)*)([^\w]*)$",re.UNICODE)


@lru_cache(maxsize=1)
def english():
    try:
        from cmudict import dict as dictionary
    except ImportError:
        return {}
    return dictionary()


@lru_cache(maxsize=32)
def hyphenator(language):
    try:
        import pyphen
    except ImportError:
        return None
    code=pyphen.language_fallback('en_US' if language=='en' else language.replace('-','_'))
    return pyphen.Pyphen(lang=code,left=1,right=1) if code else None


@lru_cache(maxsize=8192)
def lexical_parts(text,language):
    match=WORD.fullmatch(text)
    if not match:return ()
    prefix,word,suffix=match.groups()
    lookup=word.lower().replace('’',"'")
    lang=language.split('-')[0]
    breaks=hyphenator(language)
    if len(lookup)!=len(word):return ()
    points=[0,*(breaks.positions(lookup) if breaks else ()),len(word)]
    parts=[word[left:right] for left,right in zip(points,points[1:]) if right>left]
    if ''.join(parts)!=word:return ()
    if lang=='en':
        candidates={tuple(int(p[-1]) for p in phonemes if p[-1:] in '012')
                    for phonemes in english().get(lookup,())}
        # A dictionary-backed pronunciation can recover missed syllable
        # boundaries (e.g. poetry / fire), but don't split an ambiguous word.
        counts={len(stress) for stress in candidates}
        if len(counts)==1 and next(iter(counts))>1 and len(parts)!=next(iter(counts)):
            vowels=list(re.finditer(r'[aeiouy]+',lookup))
            if len(vowels)>next(iter(counts)) and lookup.endswith('e') and not lookup.endswith('le'):
                vowels=vowels[:-1]
            if len(vowels)==next(iter(counts)):
                cuts=[max(a.end(),b.start()-1) for a,b in zip(vowels,vowels[1:])]
                parts=[word[l:r] for l,r in zip([0,*cuts],[*cuts,len(word)])]
    if len(parts)<2:return ()
    if lang=='en':
        candidates={tuple(int(p[-1]) for p in phonemes if p[-1:] in '012')
                    for phonemes in english().get(lookup,())}
        matching={stress for stress in candidates if len(stress)==len(parts)}
        if candidates and len(matching)!=1:return ()
        stress=matching.pop() if matching else (0,)*len(parts)
    elif lang=='es':
        accented=[index for index,part in enumerate(parts) if any(letter in part.lower() for letter in 'áéíóú')]
        primary=accented[0] if len(accented)==1 else len(parts)-(2 if lookup[-1] in 'aeiouns' else 1)
        stress=tuple(1 if index==primary else 0 for index in range(len(parts)))
    elif lang=='pl':
        stress=tuple(1 if index==len(parts)-2 else 0 for index in range(len(parts)))
    else:
        # Orthographic breaks alone cannot establish pronunciation stress.
        stress=(0,)*len(parts)
    parts[0]=prefix+parts[0];parts[-1]+=suffix
    return tuple((part,EMPHASIS[accent],max(1,sum(c.isalpha() for c in part))) for part,accent in zip(parts,stress))


def apply_syllables(word,*,explicit=False):
    if word.get('parts') or (not explicit and (word.get('edited') or word.get('confirmed'))) or word.get('omitted') or word.get('start') is None:
        return word
    parts=lexical_parts(word['text'],str(word.get('language') or 'en').lower())
    if not parts:return word
    total=sum(weight for _,_,weight in parts)
    offset=0;result=[]
    for text,emphasis,weight in parts:
        result.append({'text':text,'start':offset/total,'end':(offset+weight)/total,'emphasis':emphasis})
        offset+=weight
    return {**word,'parts':result}


def measured_parts(word,characters):
    """Project exact observed grapheme boundaries onto dictionary syllables.

    This is character CTC timing, not an independently measured phoneme
    onset. If the model cannot support an exact word, use lexical estimates.
    """
    if word.get('parts') or word.get('edited') or word.get('confirmed') or word.get('omitted'):return None
    start,end=word.get('start'),word.get('end')
    if start is None or end is None or end<=start:return None
    parts=lexical_parts(word['text'],str(word.get('language') or 'en').lower())
    if not parts:return None
    def key(text):return ''.join(c for c in unicodedata.normalize('NFKC',str(text)).casefold() if c.isalnum())
    observed=[]
    for char in characters:
        label=key(char.get('char',''));left,right=char.get('start'),char.get('end')
        if not label or not isinstance(left,(int,float)) or not isinstance(right,(int,float)):continue
        if not math.isfinite(left) or not math.isfinite(right) or right<left:continue
        if start-.025<=left and right<=end+.025:
            observed.extend((c,left,right) for c in label)
    if ''.join(c[0] for c in observed)!=key(word['text']):return None
    bounds=[0.];offset=0
    for text,_,_ in parts[:-1]:
        offset+=len(key(text))
        if not 0<offset<len(observed):return None
        at=(observed[offset-1][2]+observed[offset][1])/2
        boundary=(at-start)/(end-start)
        if not bounds[-1]+.005<boundary<.995:return None
        bounds.append(boundary)
    bounds.append(1.)
    return [{'text':text,'start':left,'end':right,'emphasis':emphasis}
            for (text,emphasis,_),left,right in zip(parts,bounds,bounds[1:])]


def valid_parts(word,parts):
    """Worker result is untrusted: validate text and contiguous fractions."""
    if not isinstance(parts,list) or not 2<=len(parts)<=100:return False
    last=0.;text=''
    for part in parts:
        if not isinstance(part,dict) or set(part)-{'text','start','end','emphasis'} or not isinstance(part.get('text'),str) or not part['text']:return False
        left,right,emphasis=part.get('start'),part.get('end'),part.get('emphasis',100)
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in (left,right,emphasis)):return False
        if abs(left-last)>1e-5 or not left<right<=1 or not 0<=emphasis<=200:return False
        last=right;text+=part['text']
    return abs(last-1)<1e-5 and text==word['text']


def merge_parts(word,found):
    if word.get('parts') or word.get('confirmed') or word.get('edited') or word.get('omitted'):return word
    if valid_parts(word,found.get('parts')):return {**word,'parts':found['parts']}
    return word

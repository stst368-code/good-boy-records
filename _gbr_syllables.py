"""Optional lexical stress on the word timings already measured by WhisperX."""
from functools import lru_cache
import re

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
    if not breaks or len(lookup)!=len(word):return ()
    points=[0,*breaks.positions(lookup),len(word)]
    parts=[word[left:right] for left,right in zip(points,points[1:]) if right>left]
    if len(parts)<2 or ''.join(parts)!=word:return ()
    if lang=='en':
        candidates={tuple(int(p[-1]) for p in phonemes if p[-1:] in '012')
                    for phonemes in english().get(lookup,())}
        matching={stress for stress in candidates if len(stress)==len(parts)}
        if len(matching)!=1:return ()
        stress=matching.pop()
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


def apply_syllables(word):
    if word.get('parts') or word.get('edited') or word.get('confirmed') or word.get('omitted') or word.get('start') is None:
        return word
    parts=lexical_parts(word['text'],str(word.get('language') or 'en').lower())
    if not parts:return word
    total=sum(weight for _,_,weight in parts)
    offset=0;result=[]
    for text,emphasis,weight in parts:
        result.append({'text':text,'start':offset/total,'end':(offset+weight)/total,'emphasis':emphasis})
        offset+=weight
    return {**word,'parts':result}

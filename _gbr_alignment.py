"""Supplied lyric order is authoritative; only automatic timing observations move.

Pure Python so the Studio host and isolated/local/LAN alignment workers share
exactly the same result checks. Lead and backing vocals are independent lanes.
"""
from bisect import bisect_left,bisect_right
from collections import defaultdict
from copy import deepcopy
import math
from numbers import Real
import unicodedata

TIMING_KEYS=('start','end','confidence','estimated')


def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',str(text)).casefold() if c.isalnum())


def ordered_matches(expected,recognized,candidate_ranges=None):
    """Maximum ordered literal matches (LCS), without greedy repeated-line jumps.

    Hunt–Szymanski uses matching token positions rather than a lyrics² matrix.
    Pathological repeated input is bounded to nearby candidates; an unmatched
    token remains unknown instead of being attached to an arbitrary occurrence.
    """
    def allowed(i,j):
        return candidate_ranges is None or candidate_ranges[i][0]<=j<candidate_ranges[i][1]
    first=0
    while first<min(len(expected),len(recognized)) and expected[first] and expected[first]==recognized[first] and allowed(first,first):
        yield first,first;first+=1
    suffix=0
    while suffix<min(len(expected),len(recognized))-first and expected[-1-suffix] and expected[-1-suffix]==recognized[-1-suffix] and allowed(len(expected)-1-suffix,len(recognized)-1-suffix):suffix+=1
    a=expected[first:len(expected)-suffix or None] if len(expected)>suffix else []
    b=recognized[first:len(recognized)-suffix or None] if len(recognized)>suffix else []
    positions=defaultdict(list)
    for j,t in enumerate(b):
        if t:positions[t].append(j)
    edges=sum(len(positions.get(t,())) for t in a);limit=max(8,min(128,2000000//max(1,len(a))))
    tails=[];paths=[];nodes=[]
    for i,t in enumerate(a):
        candidates=positions.get(t,())
        if candidate_ranges is not None:
            lo,hi=candidate_ranges[first+i]
            candidates=candidates[bisect_left(candidates,lo-first):bisect_left(candidates,hi-first)]
        if edges>2000000 and len(candidates)>limit:
            centre=bisect_left(candidates,i*max(0,len(b)-1)/max(1,len(a)-1))
            left=max(0,min(len(candidates)-limit,centre-limit//2));candidates=candidates[left:left+limit]
        for j in reversed(candidates):
            k=bisect_left(tails,j)
            if k<len(tails) and tails[k]==j:continue
            parent=paths[k-1] if k else None
            node=len(nodes);nodes.append((i,j,parent))
            if k==len(tails):tails.append(j);paths.append(node)
            else:tails[k]=j;paths[k]=node
    path=[];node=paths[-1] if paths else None
    while node is not None:
        i,j,node=nodes[node];path.append((first+i,first+j))
    yield from reversed(path)
    for i in range(suffix):yield len(expected)-suffix+i,len(recognized)-suffix+i


def lane(word):
    if word.get('vocal_override'):return bool(word.get('backing'))
    if word.get('vocal_lane') in ('primary','secondary'):return word['vocal_lane']=='secondary'
    return bool(word.get('backing'))


def timed(word,duration):
    a,b=word.get('start'),word.get('end')
    return all(isinstance(t,Real) and not isinstance(t,bool) and math.isfinite(t) for t in (a,b)) and 0<=a<b<=duration


def backing_context(words,duration):
    """Locate backing phrases near their surrounding primary words in the YAML.

    Extra room permits vocal overlap. These are search hints, never replacement
    timings for checked backing vocals or an ordering constraint between lanes.
    """
    lead=[i for i,w in enumerate(words) if not lane(w) and not w.get('omitted') and timed(w,duration)
          and (w.get('confirmed') or not w.get('estimated') and w.get('alignment_anchor',True))]
    if not lead:return {}
    result={}
    for i,word in enumerate(words):
        if word.get('omitted') or not lane(word):continue
        after=bisect_right(lead,i)
        previous=words[lead[after-1]] if after else None
        following=words[lead[after]] if after<len(lead) else None
        lo=max(0.,previous['start']-1.5) if previous else 0.
        hi=min(duration,following['end']+1.5) if following else duration
        if hi>lo:result[i]=(lo,hi)
    return result


def bind_words(expected,actual):
    """Bind timings by stable ID; never import a worker's token order or text."""
    if not isinstance(actual,list) or len(actual)!=len(expected):raise ValueError('Alignment does not contain every supplied lyric word')
    found={}
    for w in actual:
        if not isinstance(w,dict) or not isinstance(w.get('id'),str) or w['id'] in found:raise ValueError('Alignment contains invalid or duplicate lyric IDs')
        found[w['id']]=w
    result=[]
    for word in expected:
        match=found.pop(word['id'],None)
        if match is None or match.get('text')!=word['text']:raise ValueError('Alignment words differ from the supplied lyrics')
        from _gbr_syllables import merge_parts
        result.append(deepcopy(word) if word.get('confirmed') or word.get('omitted') else merge_parts({**deepcopy(word),**{k:match[k] for k in TIMING_KEYS if k in match}},match))
    return result


def ordered_timings(words,duration):
    """Keep the strongest ordered set of observations, never shift checked words.

    A weighted increasing interval chain drops contradictory automatic anchors.
    A tiny reservation leaves space for every intervening unknown word. Rejected
    observations become estimates; they are never presented as measured timings.
    """
    result=deepcopy(words);rejected=0
    def unknown(index):
        nonlocal rejected
        w=result[index]
        if w.get('start') is not None or w.get('end') is not None:
            rejected+=not w.get('estimated',False)
            w.update(start=None,end=None,confidence=None,estimated=True)
    for backing in (False,True):
        indices=[i for i,w in enumerate(result) if not w.get('omitted') and lane(w)==backing]
        anchors=[p for p,i in enumerate(indices) if result[i].get('confirmed')]
        previous=0.
        for p in anchors:
            w=result[indices[p]]
            if not timed(w,duration) or w['start']<previous-1e-8:raise ValueError('Checked lyric timings are out of source order. Adjust the checked words before aligning again.')
            previous=w['end']
        bounds=[-1,*anchors,len(indices)]
        for left,right in zip(bounds,bounds[1:]):
            free=indices[left+1:right];lo=result[indices[left]]['end'] if left>=0 else 0.;hi=result[indices[right]]['start'] if right<len(indices) else duration
            if free and hi<=lo:raise ValueError('No time remains between checked lyrics for the supplied words. Adjust the checked boundaries.')
            reserve=min(.0001,max(0,hi-lo)/(len(free)+1)*.001)
            candidates=[]
            for ordinal,i in enumerate(free):
                w=result[i]
                if not timed(w,duration) or w.get('estimated') or w['start']<lo+ordinal*reserve-1e-9 or w['end']>hi-(len(free)-ordinal-1)*reserve+1e-9:continue
                candidates.append((i,ordinal,w))
            ends=sorted({w['end']-(ordinal+1)*reserve for _,ordinal,w in candidates});tree=[(0.,None)]*(len(ends)+1);nodes=[]
            def best(at):
                value=(0.,None)
                while at:
                    if tree[at][0]>value[0]:value=tree[at]
                    at-=at&-at
                return value
            for i,ordinal,w in candidates:
                weight,parent=best(bisect_right(ends,w['start']-ordinal*reserve+1e-9))
                score=w.get('confidence');score=score if isinstance(score,Real) and not isinstance(score,bool) and math.isfinite(score) and 0<=score<=1 else 0
                node=len(nodes);nodes.append((i,parent));value=(weight+1+score*.01,node)
                at=bisect_left(ends,w['end']-(ordinal+1)*reserve)+1
                while at<len(tree):
                    if value[0]>tree[at][0]:tree[at]=value
                    at+=at&-at
            keep=set();node=best(len(ends))[1]
            while node is not None:
                i,node=nodes[node];keep.add(i)
            for i in free:
                if i not in keep:unknown(i)
    return result,{'rejected_timings':int(rejected)}


def plausible_interval(count,seconds):
    # Conservative ceiling for interpolation, not a constraint on observed singing.
    # A dense unmatched run is evidence of a missing/reordered lyric passage.
    return seconds>0 and (count<3 or count/seconds<=12)


def position_missing(words,duration):
    result=deepcopy(words)
    context=backing_context(result,duration)
    for backing in (False,True):
        indices=[i for i,w in enumerate(result) if not w.get('omitted') and lane(w)==backing]
        active=[result[i] for i in indices];index=0
        while index<len(active):
            if timed(active[index],duration):index+=1;continue
            first=index
            while index<len(active) and not timed(active[index],duration):index+=1
            lo=active[first-1]['end'] if first else 0.;hi=active[index]['start'] if index<len(active) else duration
            if not plausible_interval(index-first,hi-lo):
                for w in active[first:index]:w.update(start=None,end=None,estimated=True,confidence=None,confirmed=False)
                continue
            if backing and any(i in context for i in indices[first:index]):
                # Allocate each phrase in its own neighbourhood where possible,
                # with disjoint boundaries even if two search contexts overlap.
                from itertools import groupby
                groups=[]
                for bounds,group in groupby(indices[first:index],key=lambda i:context.get(i,(lo,hi))):
                    group=list(group);left,right=max(lo,bounds[0]),min(hi,bounds[1])
                    groups.append((group,left,right) if right>left else (group,lo,hi))
                cursor=lo;reserve=(hi-lo)*.001/(index-first);remaining=index-first
                for ordinal,(group,left,right) in enumerate(groups):
                    remaining-=len(group)
                    upper=hi-remaining*reserve
                    if ordinal+1<len(groups):
                        _,next_left,next_right=groups[ordinal+1]
                        upper=min(upper,(left+right+next_left+next_right)/4)
                    upper=max(cursor+len(group)*reserve,upper)
                    start=min(upper-len(group)*reserve,max(cursor,left));end=max(start+len(group)*reserve,min(upper,right))
                    if not plausible_interval(len(group),end-start):
                        for i in group:result[i].update(start=None,end=None,estimated=True,confidence=None,confirmed=False)
                        cursor=end
                        continue
                    step=(end-start)/len(group)
                    for offset,i in enumerate(group):result[i].update(start=start+offset*step,end=start+(offset+.9)*step,estimated=True,confidence=None,confirmed=False)
                    cursor=end
                continue
            step=(hi-lo)/(index-first)
            for offset,w in enumerate(active[first:index]):w.update(start=lo+offset*step,end=lo+(offset+.9)*step,estimated=True,confidence=None,confirmed=False)
    return result


def prepare_alignment(words,duration):
    clean,measurements=ordered_timings(words,duration)
    placed=position_missing(clean,duration)
    active=[w for w in placed if not w.get('omitted')]
    measurements['unresolved_words']=sum(not timed(w,duration) for w in active)
    measurements['estimated_words']=sum(timed(w,duration) and bool(w.get('estimated')) for w in active)
    measurements['measured_words']=sum(timed(w,duration) and not w.get('estimated') and not w.get('confirmed') for w in active)
    measurements['confirmed_words']=sum(bool(w.get('confirmed')) for w in active)
    measurements['low_confidence_words']=sum(not w.get('confirmed') and not w.get('estimated') and timed(w,duration)
        and isinstance(w.get('confidence'),Real) and not isinstance(w.get('confidence'),bool) and 0<=w['confidence']<.5 for w in active)
    return placed,measurements


def alignment_result(data,expected,duration):
    """One host-side guard for local, LAN and previously cached alignments."""
    words,order=prepare_alignment(bind_words(expected,data.get('words')),duration)
    refinement=deepcopy(data.get('refinement') or {});warnings=list(refinement.get('warnings') or [])
    if order['rejected_timings']:warnings.append(str(order['rejected_timings'])+' conflicting automatic timings replaced with source-ordered estimates; run alignment again to measure them')
    if order['unresolved_words']:
        message=f"{order['unresolved_words']} words have no plausible timing window; left unplaced rather than compressed into a short gap"
        if message not in warnings:warnings.append(message)
    refinement.update(order,warnings=warnings)
    return {**data,'words':words,'refinement':refinement,'approved':bool(data.get('approved')) and not order['rejected_timings'] and not order['unresolved_words']}


def merge_alignment(current,aligned,duration):
    """Apply measured times around the draft's current checked edits and lanes.

    Checked words may have changed since the job ran. Merge first, then apply
    the same ordering guard as the worker; never ripple or move those edits.
    """
    if len(current)!=len(aligned):raise ValueError('Source lyrics changed. This alignment was not applied to your edited words.')
    from _gbr_syllables import merge_parts
    result=[]
    for word,found in zip(current,aligned):
        if word.get('id')!=found.get('id') or (word.get('source_text') or word.get('text'))!=(found.get('source_text') or found.get('text')):
            raise ValueError('Source lyrics changed. This alignment was not applied to your edited words.')
        result.append(deepcopy(word) if word.get('confirmed') or word.get('omitted') else
                      merge_parts({**deepcopy(word),**{k:found[k] for k in TIMING_KEYS if k in found}},found))
    prepared,order=prepare_alignment(result,duration)
    from _gbr_syllables import apply_syllables
    return [apply_syllables(word) for word in prepared],order

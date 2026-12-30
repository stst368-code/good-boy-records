"""Deterministic, bounded experiment matrices, with no worker or cloud dependency."""
import hashlib
import itertools
import math
from decimal import Decimal, InvalidOperation

MAX_COMBINATIONS = 10000
MAX_TAKES = 100000


def axis_values(value):
    """Explicit lists or inclusive decimal {start, stop, step} ranges."""
    if isinstance(value, list):
        if not value or len(value)>MAX_COMBINATIONS:
            raise ValueError('An axis must contain one to 10,000 values')
        return value
    if not isinstance(value, dict) or set(value)!={'start','stop','step'}:
        raise ValueError('Use an explicit list or start/stop/step for each axis')
    try:
        start,stop,step=(Decimal(str(value[k])) for k in ('start','stop','step'))
        if not all(v.is_finite() for v in (start,stop,step)) or step<=0 or stop<start:
            raise ValueError()
        n=int((stop-start)//step)+1
        if n>MAX_COMBINATIONS:
            raise ValueError()
        return [str(start+step*i) for i in range(n)]
    except (ValueError,InvalidOperation,OverflowError):
        raise ValueError('Invalid or oversized experiment range') from None


def matrix(base, axes, pattern, validate):
    if not isinstance(base,dict) or not isinstance(axes,dict):
        raise ValueError('Choose a parameter baseline and axes')
    base=validate(base)
    # Validate every axis value before expansion; do not silently drop blanks.
    fields=list(axes)
    vals=[]
    for k in fields:
        vv=[]
        for v in axis_values(axes[k]):
            checked=validate({k:v})
            if k not in checked:raise ValueError('An experiment axis cannot be blank')
            if checked[k] not in vv:vv.append(checked[k])
        vals.append(vv)
    if pattern=='cartesian':
        if math.prod(map(len,vals))>MAX_COMBINATIONS:raise ValueError('Matrix exceeds 10,000 combinations')
        out=[{**base,**dict(zip(fields,v))} for v in itertools.product(*vals)]
    elif pattern=='zip':
        n=max(map(len,vals),default=1)
        if any(len(v) not in (1,n) for v in vals):raise ValueError('Zip axes must have equal lengths or a singleton')
        out=[{**base,**{k:v[0 if len(v)==1 else i] for k,v in zip(fields,vals)}} for i in range(n)]
    elif pattern=='one_at_a_time':
        if 1+sum(map(len,vals))>MAX_COMBINATIONS:raise ValueError('Matrix exceeds 10,000 combinations')
        out=[base]+[{**base,k:v} for k,vs in zip(fields,vals) for v in vs]
    else:raise ValueError('Choose Cartesian, zip or one-at-a-time')
    return list({tuple(sorted(v.items())):v for v in out}.values())


def take_count(inputs,captions,recipes,repetitions):
    if type(repetitions) is not int or not 1<=repetitions<=100:
        raise ValueError('Choose 1–100 repetitions')
    n=len(inputs)*len(captions)*len(recipes)*repetitions
    if not 1<=n<=MAX_TAKES:raise ValueError('Choose 1–100,000 total takes')
    return n


def take_at(plan,ordinal,identifier,purpose):
    """Constant-memory ordinal traversal; reproducible shuffled order and seeds."""
    inputs,captions,recipes,reps=(plan[k] for k in ('inputs','captions','recipes','repetitions'))
    total=take_count(inputs,captions,recipes,reps)
    if not 0<=ordinal<total:raise ValueError('Invalid campaign ordinal')
    position=ordinal
    order=plan.get('order','song')
    if order=='shuffle':
        offset=int(hashlib.sha256(identifier.encode()).hexdigest(),16)%total
        step=max(1,offset)
        while math.gcd(step,total)!=1:step+=1
        position=(offset+ordinal*step)%total
    pair,rep=divmod(position,reps);pair,recipe_index=divmod(pair,len(recipes))
    if order=='caption':caption,input_index=divmod(pair,len(inputs))
    else:input_index,caption=divmod(pair,len(captions))
    controls=dict(recipes[recipe_index])
    for role in ('encoder_seed','sampler_seed'):
        if controls.get(role,'auto')=='auto':
            key=(input_index,caption,rep) if purpose=='research' else (ordinal,)
            controls[role]=str(int.from_bytes(hashlib.sha256((identifier+':'+repr(key)+':'+role).encode()).digest()[:8],'big'))
    return inputs[input_index],captions[caption],controls

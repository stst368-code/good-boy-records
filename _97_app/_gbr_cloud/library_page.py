"""Bounded server-side Library filtering and stable keyset traversal.

The candidate query only selects the identity, rating and sort fields it needs.
Hydrate full recording details for the returned page, not for the entire Library.
"""
import base64
import json
import math

PAGE_SIZE = 60
SCORE_KEYS = ('audio_quality', 'composition', 'consistency', 'realism')
SCORE = ("CASE WHEN " + " AND ".join(
    f"json_type(review_json,'$.{k}') IN ('integer','real')" for k in SCORE_KEYS)
    + " THEN (" + "+".join(f"json_extract(review_json,'$.{k}')" for k in SCORE_KEYS)
    + ")/4.0 END")
def date_sql(value):
    """Normalize compact legacy generation dates and ISO timestamps before sorting."""
    return f"""julianday(CASE WHEN length({value}) IN (10,12) AND {value} NOT GLOB '*[^0-9]*'
        THEN '20'||substr({value},1,2)||'-'||substr({value},3,2)||'-'||substr({value},5,2)||'T'||substr({value},7,2)||':'||substr({value},9,2)||':'||CASE WHEN length({value})=12 THEN substr({value},11,2) ELSE '00' END||'Z'
        ELSE {value} END)"""

DATE = date_sql('created_at')

def generated_day(*values):
    return 'coalesce('+','.join(date_sql(v) for v in values)+')'

def recording_day(g='g', metadata='m', *fallback):
    # Older desktop indexes fell back to file mtime even when YAML recorded
    # the real generation_datetime. Prefer explicit original generation data.
    parsed=f"CASE WHEN json_valid({metadata}.parsed_json) THEN {metadata}.parsed_json ELSE '{{}}' END"
    explicit=f"CAST(coalesce(nullif(json_extract({parsed},'$.generation_timestamp'),''),json_extract({parsed},'$.generation_datetime')) AS TEXT)"
    return generated_day(explicit,f'{g}.generation_timestamp',f'{g}.created_at',*fallback)

def modified_date(generated, *values):
    # Compare actual timestamps rather than heterogeneous text formats.
    return "strftime('%Y-%m-%dT%H:%M:%fZ',nullif(max("+','.join('coalesce('+v+',0)' for v in (generated,*map(date_sql,values)))+"),0))"

SORTS = {
    'title': ("lower(coalesce(title,''))", 'ASC'),
    'title-desc': ("lower(coalesce(title,''))", 'DESC'),
    'new': ("-coalesce(event_day,0)", 'ASC'),
    'modified': ("-coalesce(modified_day,0)", 'ASC'),
    'old': ("coalesce(event_day,1000000000)", 'ASC'),
    'score': ("-coalesce(score,-1)", 'ASC'),
}


def filters(params):
    order=params.get('order','title')
    status=params.get('status','')
    bookmarks=params.get('bookmarks','any')
    if order not in SORTS or status not in ('','reviewed','unreviewed','approved','pending','published','withdrawn','label') or bookmarks not in ('any','mine','all'):
        raise ValueError('Unknown Library filter')
    try:
        minimum,maximum=float(params.get('min','0')),float(params.get('max','5'))
        age=int(params.get('age') or 0)
        limit=int(params.get('limit') or PAGE_SIZE)
    except (TypeError,ValueError):
        raise ValueError('Invalid Library range') from None
    if not 0<=minimum<=maximum<=5 or age not in (0,1,7,30,90,365) or not 1<=limit<=PAGE_SIZE:
        raise ValueError('Invalid Library range')
    search=str(params.get('search','')).strip().lower().replace('-',' ')
    if len(search)>250:raise ValueError('Library search is too long')
    root=str(params.get('root',''));variant=str(params.get('variant',''))
    if len(root)>200 or len(variant)>200:raise ValueError('Library filter is too long')
    conditions=['1=1'];args=[]
    if search:
        conditions.append("""(instr(lower(replace(coalesce(title,'')||' '||coalesce(style,'')||' '||coalesce(cluster,'')||' '||generation_id,'-',' ')),?)>0
                           OR instr(lower(generation_id),?)>0)""")
        args.extend((search,str(params.get('search','')).strip().lower()))
    for column,value in [('cluster',root),('variant_key',variant)]:
        if value:conditions.append(column+'=?');args.append(value)
    if status=='label':conditions.append("publication_status NOT IN ('published','withdrawn') AND json_array_length(label_reviewers)>0")
    elif status=='pending':conditions.append("(publication_status='selected' OR (publication_status='not_selected' AND publish_pending))")
    elif status:
        conditions.append("""CASE WHEN publication_status='published' THEN 'published' WHEN publication_status='selected' THEN 'approved' WHEN publication_status='withdrawn' THEN 'withdrawn'
                 WHEN review_json IS NOT NULL OR fully_rated THEN 'reviewed' ELSE 'unreviewed' END=?""")
        args.append(status)
    if bookmarks!='any':
        conditions.append('bookmarked=1' if bookmarks=='mine' else "(bookmarked=1 OR json_array_length(bookmark_reviewers)>0)")
    if age:
        conditions.append(("modified_day" if order=="modified" else "event_day")+" BETWEEN julianday('now')-? AND julianday('now')")
        args.append(age)
    conditions.append('(score BETWEEN ? AND ?'+(' OR score IS NULL' if params.get('unrated','true')=='true' else '')+')')
    args.extend((minimum,maximum))
    return order,conditions,args,limit


def encode_cursor(order,sort_value,cursor):
    return base64.urlsafe_b64encode(json.dumps([order,sort_value,cursor],separators=(',',':')).encode()).decode().rstrip('=')


def decode_cursor(token,order):
    try:
        if len(token)>1500:raise ValueError
        mode,value,cursor=json.loads(base64.urlsafe_b64decode(token+'='*(-len(token)%4)))
        if mode!=order or not isinstance(cursor,int) or cursor<=0:raise ValueError
        if order.startswith('title'):
            if not isinstance(value,str):raise ValueError
        elif not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError
        return value,cursor
    except (ValueError,TypeError,UnicodeError):
        raise ValueError('Invalid Library page cursor') from None


async def page(db,take_sql,base_args,params):
    order,conditions,args,limit=filters(params)
    expression,direction=SORTS[order]
    candidate=f"""WITH items AS ({take_sql}), scored AS (
        SELECT cursor,generation_id,title,style,cluster,variant_key,publication_status,publish_pending,fully_rated,review_json,bookmarked,bookmark_reviewers,label_reviewers,
        {SCORE} AS score,{DATE} AS event_day,coalesce({date_sql("modified_at")},{DATE}) AS modified_day FROM items
    ), sorted AS (SELECT *,{expression} AS sort_value FROM scored)"""
    token=params.get('page_cursor')
    if token:
        value,cursor=decode_cursor(token,order)
        op='>' if direction=='ASC' else '<'
        conditions.append(f'(sort_value{op}? OR (sort_value=? AND cursor<?))')
        args.extend((value,value,cursor))
    keys=await db.all(candidate+' SELECT cursor,sort_value FROM sorted WHERE '+' AND '.join(conditions)+
                      f' ORDER BY sort_value {direction},cursor DESC LIMIT ?',(*base_args,*args,limit+1))
    chosen=keys[:limit]
    rows=[]
    if chosen:
        ids=[key['cursor'] for key in chosen]
        placeholders=','.join('?' for _ in ids)
        enriched=await db.all(take_sql+f' AND t.rowid IN ({placeholders})',(*base_args,*ids))
        index={r['cursor']:r for r in enriched}
        rows=[index[k['cursor']] for k in chosen if k['cursor'] in index]
    next_cursor=encode_cursor(order,chosen[-1]['sort_value'],chosen[-1]['cursor']) if len(keys)>limit else None
    facets=None
    if params.get('facets')=='true':
        # Loaded once, independently of the active filter; options never
        # disappear simply because the current page contains a different root.
        values=await db.all(f'WITH items AS ({take_sql}) SELECT DISTINCT cluster,variant_key FROM items',base_args)
        facets={'roots':sorted({str(v['cluster']) for v in values if v['cluster']}),
                'variants':sorted({str(v['variant_key']) for v in values if v['variant_key']})}
    return rows,next_cursor,facets

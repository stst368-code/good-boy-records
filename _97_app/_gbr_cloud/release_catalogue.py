"""Read-only bounded Releases browser; details are fetched separately."""
import base64
import json
import math

from .library_page import generated_day, date_sql, modified_date, recording_day

def cursor_for(order,row):
    return base64.urlsafe_b64encode(json.dumps([order,row['sort_value'],row['generation_id']],separators=(',',':')).encode()).decode().rstrip('=')

def paged_query(query,args,published,bookmarks,search,order,age,cursor,limit):
    if order not in ('az','za','new','old','modified') or bookmarks not in ('any','all','mine') or age not in (0,1,7,30,90,365) or not 1<=limit<=60 or len(search)>250:
        raise ValueError('Invalid Releases browser filters')
    # Effective catalogue identity takes precedence over historic source labels.
    title="coalesce(catalogue_title,display_name,json_extract(source_json,'$.recording.title'),title,'')"
    date=generated_day("generation_timestamp","created_at")
    sort={"az":"lower(effective_title)","za":"lower(effective_title)","new":"-coalesce(event_day,0)","old":"coalesce(event_day,1000000000)","modified":"-coalesce(modified_day,0)"}[order]
    direction='DESC' if order=='za' else 'ASC'
    conditions=["status='published'" if published else "status<>'published'"]
    params=list(args)
    if bookmarks=='mine':conditions.append('mine_bookmark=1')
    if bookmarks=='all':conditions.append("coalesce(json_extract(source_json,'$.recording.bookmarked'),0)=1 OR json_array_length(bookmark_reviewers)>0");conditions[-1]='('+conditions[-1]+')'
    if search.strip():
        conditions.append("""(instr(lower(replace(effective_title||' '||coalesce(caption_root,json_extract(source_json,'$.recording.cluster'),'')||' '||coalesce(caption_style,json_extract(source_json,'$.recording.style'),'')||' '||coalesce(variant_key,json_extract(source_json,'$.recording.variant_id'),'')||' '||generation_id,'-',' ')),?)>0 OR instr(lower(generation_id),?)>0)""")
        params.extend((search.strip().lower().replace('-',' '),search.strip().lower()))
    if age:conditions.append(("modified_day" if order=="modified" else "event_day")+" BETWEEN julianday('now')-? AND julianday('now')");params.append(age)
    if cursor:
        try:
            if len(cursor)>2000:raise ValueError()
            mode,value,gid=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
            if mode!=order or not isinstance(gid,str) or not gid or (order in ('az','za') and not isinstance(value,str)) or (order in ('new','old','modified') and (not isinstance(value,(int,float)) or not math.isfinite(value))):raise ValueError()
        except (ValueError,TypeError,UnicodeError):raise ValueError('Invalid Releases page cursor') from None
        op='<' if direction=='DESC' else '>'
        conditions.append(f'(sort_value {op} ? OR (sort_value=? AND generation_id>?))');params.extend((value,value,gid))
    sql=f"""WITH eligible AS ({query}), normalized AS (
        SELECT *,{title} effective_title,{date} event_day,coalesce({date_sql("modified_at")},{date}) modified_day FROM eligible
    ), sorted AS (SELECT *,{sort} sort_value FROM normalized)
    SELECT * FROM sorted WHERE {' AND '.join(conditions)} ORDER BY sort_value {direction},generation_id LIMIT ?"""
    return sql,(*params,limit+1),limit


def public_summary(track):
    """Only browse metadata, never lyrics, audio bytes or generation settings."""
    genre=track.get('genre') or {}
    return {k:v for k,v in {
        'id':track.get('id'), 'release_id':track.get('release_id'), 'legacy_id':track.get('legacy_id'),
        'title':track.get('displayTitle') or track.get('title'), 'style':genre.get('child_genre') or track.get('variant'),
        'cluster':genre.get('cluster'), 'variant_id':track.get('variant_id'), 'variant_name':track.get('variant_name'),
        'artwork_url':track.get('artwork_url'), 'visibility':track.get('visibility'),
        'generation_timestamp':track.get('generation_datetime'), 'release_date':track.get('release_date'),
        'shareToken':track.get('shareToken')
    }.items() if v is not None}


def website_seed():
    try:
        from ._website_releases import TRACKS
        return TRACKS
    except ImportError:
        from pathlib import Path
        path=Path(__file__).resolve().parents[2]/'_96_website/_data/catalogue.json'
        if not path.exists():return {}
        data=json.loads(path.read_text(encoding='utf-8'))
        return {'public':[public_summary(t) for t in data['tracks']],
                'easter':[public_summary(t) for t in data.get('easter',{}).get('tracks',[])]}


async def website_catalogue(studio,rooms):
    """Mirror the player's static + R2 catalogue merge, without writing either store.

    Link an editable recording only by an exact release receipt/identity; never
    infer a recording from song title, variant or an approximate audio match.
    """
    from _gbr_preparation.release_catalogue import destination, historical_release_dates
    from .codec import MAX_JSON
    seed=website_seed()
    tracks=[];warnings=[]
    history=historical_release_dates()
    for room in dict.fromkeys(['public','easter','hidden',*rooms]):
        path,fmt=destination(room)
        merged={t['id']:dict(t) for t in seed.get(room,[]) if t.get('id')}
        if studio.public:
            try:
                raw,_=await studio.public.read_version(path,MAX_JSON)
                if raw:
                    data=json.loads(raw)
                    if data.get('format')!=fmt or not isinstance(data.get('tracks'),list):raise ValueError('Invalid catalogue')
                    candidate=dict(merged)
                    ids=set()
                    for t in data['tracks']:
                        if not isinstance(t,dict) or not isinstance(t.get('id'),str) or t['id'] in ids:raise ValueError('Invalid release identity')
                        ids.add(t['id'])
                        if t.get('visibility',room)!=room:candidate.pop(t['id'],None)
                        else:candidate[t['id']]=public_summary(t)
                    withdrawn=data.get('withdrawn',[])
                    if not isinstance(withdrawn,list) or any(not isinstance(x,str) for x in withdrawn):raise ValueError('Invalid withdrawals')
                    for identifier in withdrawn:candidate.pop(identifier,None)
                    merged=candidate
            except Exception:
                warnings.append(f'{room}: live catalogue unavailable; saved website entries only')
        else:warnings.append(f'{room}: live catalogue unavailable; saved website entries only')
        for t in merged.values():
            t['visibility']=room
            t['release_date']=t.get('release_date') or history.get(t['id']) or history.get(t.get('legacy_id'))
            tracks.append(t)
    # Historical imports may have preparation receipts but no cloud dispatch.
    generated=recording_day('g','m')
    modified=modified_date(generated,'c.updated_at','p.updated_at',
        '(SELECT max(updated_at) FROM gbr_cloud_take_reviews rr WHERE rr.generation_id=g.id)',
        '(SELECT max(created_at) FROM reviews rr WHERE rr.audio_id=g.audio_id)')
    receipts=await studio.db.all(f"""SELECT t.id task_id,t.generation_id,p.status,
        json_extract(t.recipe_json,'$.track.id') track_id,
        json_extract(t.recipe_json,'$.track.legacy_id') legacy_id,
        coalesce(json_extract(t.recipe_json,'$.track.visibility'),json_extract(t.recipe_json,'$.release_options.visibility'),json_extract(t.recipe_json,'$.published_visibility')) room,
        strftime('%Y-%m-%dT%H:%M:%fZ',{generated}) generated_at,{modified} modified_at,
        c.manifest_key<>'' ready
        FROM processing_tasks t JOIN generations g ON g.id=t.generation_id
        JOIN publishing_selection p ON p.generation_id=t.generation_id
        LEFT JOIN gbr_cloud_projects c ON c.generation_id=g.id
        LEFT JOIN generation_metadata m ON m.generation_id=g.id
        WHERE t.kind='release_prepare' AND t.status='done' AND p.status='published' AND json_valid(t.recipe_json)""")
    by_task={r['task_id']:r for r in receipts};by_identity={}
    for r in receipts:
        for identity in (r['track_id'],r['legacy_id']):
            if identity:by_identity.setdefault((r['room'] or 'public',identity),{})[r['generation_id']]=r
    result=[]
    for t in tracks:
        exact=by_task.get(t.get('release_id'))
        matches=by_identity.get((t['visibility'],t['id']),{})
        link=exact or (next(iter(matches.values())) if len(matches)==1 else None)
        result.append({**t,'website_id':t['id'],'generation_id':link['generation_id'] if link else None,
                       'status':'published','title':t.get('title') or t['id'],
                       'generation_timestamp':t.get('generation_timestamp') or (link['generated_at'] if link else None),
                       'modified_at':link['modified_at'] if link else None,
                       'ready':bool(link and link['ready'])})
    return {'tracks':result,'warnings':warnings}

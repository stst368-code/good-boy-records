"""Read-only bounded Releases browser; details are fetched separately."""
import base64
import json
import math

from .library_page import DATE

def cursor_for(order,row):
    return base64.urlsafe_b64encode(json.dumps([order,row['sort_value'],row['generation_id']],separators=(',',':')).encode()).decode().rstrip('=')

def paged_query(query,args,published,bookmarks,search,order,age,cursor,limit):
    if order not in ('az','za','new','old') or bookmarks not in ('any','all','mine') or age not in (0,1,7,30,90,365) or not 1<=limit<=60 or len(search)>250:
        raise ValueError('Invalid Releases browser filters')
    # Effective catalogue identity takes precedence over historic source labels.
    title="coalesce(catalogue_title,display_name,json_extract(source_json,'$.recording.title'),title,'')"
    date=DATE.replace('created_at',"coalesce(nullif(generation_timestamp,''),created_at)")
    sort={"az":"lower(effective_title)","za":"lower(effective_title)","new":"-coalesce(event_day,0)","old":"coalesce(event_day,1000000000)"}[order]
    direction='DESC' if order=='za' else 'ASC'
    conditions=["status='published'" if published else "status<>'published'"]
    params=list(args)
    if bookmarks=='mine':conditions.append('mine_bookmark=1')
    if bookmarks=='all':conditions.append("coalesce(json_extract(source_json,'$.recording.bookmarked'),0)=1 OR json_array_length(bookmark_reviewers)>0");conditions[-1]='('+conditions[-1]+')'
    if search.strip():
        conditions.append("""(instr(lower(replace(effective_title||' '||coalesce(caption_root,json_extract(source_json,'$.recording.cluster'),'')||' '||coalesce(caption_style,json_extract(source_json,'$.recording.style'),'')||' '||coalesce(variant_key,json_extract(source_json,'$.recording.variant_id'),'')||' '||generation_id,'-',' ')),?)>0 OR instr(lower(generation_id),?)>0)""")
        params.extend((search.strip().lower().replace('-',' '),search.strip().lower()))
    if age:conditions.append("event_day BETWEEN julianday('now')-? AND julianday('now')");params.append(age)
    if cursor:
        try:
            if len(cursor)>2000:raise ValueError()
            mode,value,gid=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
            if mode!=order or not isinstance(gid,str) or not gid or (order in ('az','za') and not isinstance(value,str)) or (order in ('new','old') and (not isinstance(value,(int,float)) or not math.isfinite(value))):raise ValueError()
        except (ValueError,TypeError,UnicodeError):raise ValueError('Invalid Releases page cursor') from None
        op='<' if direction=='DESC' else '>'
        conditions.append(f'(sort_value {op} ? OR (sort_value=? AND generation_id>?))');params.extend((value,value,gid))
    sql=f"""WITH eligible AS ({query}), normalized AS (
        SELECT *,{title} effective_title,{date} event_day FROM eligible
    ), sorted AS (SELECT *,{sort} sort_value FROM normalized)
    SELECT * FROM sorted WHERE {' AND '.join(conditions)} ORDER BY sort_value {direction},generation_id LIMIT ?"""
    return sql,(*params,limit+1),limit

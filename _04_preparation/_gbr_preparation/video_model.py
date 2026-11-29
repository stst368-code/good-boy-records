"""Validated, artwork-coordinate video edits. Media never comes from client paths."""
from copy import deepcopy
import math
import re

FONTS = ('Arial', 'DejaVu Sans', 'Liberation Sans', 'Verdana', 'Georgia', 'Trebuchet MS')
CAPTIONS = dict(enabled=True, x=50, y=88, size=48, font='Arial', color='#e7decf',
                highlight='#eebf70', outline='#171615', words=7, mode='word', background=False)
EDITS = dict(trim_start=0, trim_end=None, loop='pingpong', freeze_start=0, freeze_end=0,
             hold=True, left=0, right=0, top=0, bottom=0, feather=6, opacity=1,
             brightness=0, contrast=1, saturation=1, fade=0.15)


def number(value, lo, hi, label, integer=False):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError('Invalid video ' + label)
    if integer and int(value) != value:raise ValueError('Use whole pixels for ' + label)
    return int(value) if integer else float(value)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch('[a-zA-Z0-9_-]{1,80}', value):
        raise ValueError('Invalid video object ID')
    return value


def validate(document, width, height, duration):
    if not isinstance(document, dict):raise ValueError('Invalid video project')
    result = dict(version=1, width=1920, height=1080, fps=24, zones=[], timeline=[])
    result['fps'] = number(document.get('fps', 24), 12, 60, 'frame rate', True)
    zones = document.get('zones', [])
    if not isinstance(zones, list) or len(zones) > 200:raise ValueError('Use up to 200 video zones')
    seen = set()
    for zone in zones:
        if not isinstance(zone, dict):raise ValueError('Invalid video zone')
        zid = identifier(zone.get('id'))
        if zid in seen:raise ValueError('Video zone IDs must be unique')
        seen.add(zid)
        item = {'id':zid, 'name':str(zone.get('name') or 'Zone')[:100]}
        for key, limit in [('x',width), ('y',height), ('w',width), ('h',height)]:
            item[key] = number(zone.get(key), 0 if key in ('x','y') else 32, limit, key, True)
        if item['x']+item['w'] > width or item['y']+item['h'] > height:raise ValueError('Keep zones inside the artwork')
        for previous in result['zones']:
            if item['x'] < previous['x']+previous['w'] and previous['x'] < item['x']+item['w'] and item['y'] < previous['y']+previous['h'] and previous['y'] < item['y']+item['h']:
                raise ValueError('Video crop zones cannot overlap')
        prompt = zone.get('prompt', '')
        if not isinstance(prompt, str) or len(prompt) > 10000:raise ValueError('Use a positive prompt up to 10,000 characters')
        item.update(prompt=prompt, seconds=number(zone.get('seconds',5),5,20,'clip length'),
                    seed=number(zone.get('seed',0),0,2**53-1,'seed',True))
        item['clip_task_id'] = identifier(zone['clip_task_id']) if zone.get('clip_task_id') else None
        item['review'] = zone.get('review','pending')
        if item['review'] not in ('pending','approved','rejected'):raise ValueError('Invalid clip review')
        incoming = zone.get('edit', {})
        if not isinstance(incoming, dict) or set(incoming)-set(EDITS):raise ValueError('Unknown video edit')
        edit = {**EDITS, **incoming}
        for key,lo,hi in [('trim_start',0,21),('freeze_start',0,30),('freeze_end',0,30),
                          ('left',0,item['w']-2),('right',0,item['w']-2),('top',0,item['h']-2),('bottom',0,item['h']-2),
                          ('feather',0,80),('opacity',0,1),('brightness',-.5,.5),('contrast',.25,3),('saturation',0,3),('fade',0,3)]:
            edit[key] = number(edit[key],lo,hi,key,key in ('left','right','top','bottom'))
        if edit['left']+edit['right'] >= item['w']-1 or edit['top']+edit['bottom'] >= item['h']-1:
            raise ValueError('Edge cropping must leave at least two pixels')
        if edit['trim_end'] is not None:edit['trim_end'] = number(edit['trim_end'],edit['trim_start']+.05,21,'trim end')
        if edit['loop'] not in ('forward','pingpong'):raise ValueError('Choose forward or ping-pong looping')
        if type(edit['hold']) is not bool:raise ValueError('Invalid freeze-frame setting')
        item['edit'] = edit
        result['zones'].append(item)
    timeline = document.get('timeline', [])
    if not isinstance(timeline, list) or len(timeline) > 2000:raise ValueError('Use up to 2,000 timeline placements')
    ids = set()
    for clip in timeline:
        if not isinstance(clip,dict):raise ValueError('Invalid video timeline placement')
        cid = identifier(clip.get('id'))
        if cid in ids:raise ValueError('Timeline placement IDs must be unique')
        ids.add(cid)
        if clip.get('zone_id') not in seen:raise ValueError('Timeline placement refers to a deleted zone')
        result['timeline'].append(dict(id=cid,zone_id=clip['zone_id'],at=number(clip.get('at'),0,duration,'placement time'),
            repeats=number(clip.get('repeats',1),1,1000,'repeat count',True),gap=number(clip.get('gap',0),0,duration,'repeat gap')))
    caption = document.get('captions', {})
    if not isinstance(caption,dict) or set(caption)-set(CAPTIONS):raise ValueError('Unknown caption setting')
    caption = {**CAPTIONS, **caption}
    for key,lo,hi in [('x',0,100),('y',0,100),('size',12,160),('words',1,16)]:
        caption[key] = number(caption[key],lo,hi,'caption '+key,key in ('size','words'))
    for key in ('color','highlight','outline'):
        if not isinstance(caption[key],str) or not re.fullmatch('#[a-fA-F0-9]{6}',caption[key]):raise ValueError('Choose a caption colour')
    if caption['font'] not in FONTS:raise ValueError('Choose a supported caption font')
    if caption['mode'] not in ('word','sweep'):raise ValueError('Choose word or progressive highlighting')
    if type(caption['enabled']) is not bool or type(caption['background']) is not bool:raise ValueError('Invalid caption switch')
    result['captions'] = caption
    return result


def cycle_seconds(zone, media_duration):
    edit=zone['edit'];end=edit['trim_end'] if edit['trim_end'] is not None else media_duration
    if end > media_duration+.1 or end <= edit['trim_start']+.04:raise ValueError('Clip trim exceeds the generated video')
    return (end-edit['trim_start'])*(2 if edit['loop']=='pingpong' else 1)+edit['freeze_start']+edit['freeze_end']


def placements(document, durations, limit=None):
    """Expand repeats, then reject collisions on the same zone. Other zones may animate together."""
    output=[];zones={z['id']:z for z in document['zones']}
    for item in document['timeline']:
        seconds=cycle_seconds(zones[item['zone_id']],durations[item['zone_id']])
        for index in range(item['repeats']):
            at=item['at']+index*(seconds+item['gap'])
            if limit is not None and at >= limit:break
            output.append({**item,'at':at,'end':at+seconds,'seconds':seconds})
    output.sort(key=lambda x:x['at'])
    ends={}
    for item in output:
        if item['at'] < ends.get(item['zone_id'],-1)-.001:raise ValueError('Timeline clips for the same zone cannot overlap')
        ends[item['zone_id']]=item['end']
    return output

"""Local FFmpeg video rendering, bounded by zone count rather than repeat count."""
from collections import defaultdict
from pathlib import Path
import json
import math
import shutil
import subprocess
import threading
import time
from .video_model import cycle_seconds, placements


def probe(path):
    executable=shutil.which('ffprobe')
    if not executable:raise ValueError('Install FFmpeg and FFprobe to work with video')
    reply=subprocess.run([executable,'-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,timeout=30)
    if reply.returncode:raise ValueError('Cannot read video: '+reply.stderr.decode('utf-8',errors='replace')[-500:])
    data=json.loads(reply.stdout)
    stream=next((s for s in data['streams'] if s.get('codec_type')=='video'),None)
    if not stream:raise ValueError('The clip has no video stream')
    seconds=float(data['format'].get('duration') or stream.get('duration') or 0)
    if not 0 < seconds <= 120 or stream['width']*stream['height'] > 4096**2:raise ValueError('Import a video up to 120 seconds and 16 megapixels')
    return dict(duration=seconds,width=stream['width'],height=stream['height'],codec=stream['codec_name'])


def run(command, directory, stopped=None, progress=None, duration=0):
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise ValueError('Install FFmpeg on this PC to render video')
    logfile=Path(directory)/'ffmpeg.log'
    with logfile.open('wb') as log:
        process=subprocess.Popen([ffmpeg,'-y','-nostdin','-hide_banner','-v','error','-threads','2',
                                  '-filter_complex_threads','1',*command,'-progress','pipe:1','-nostats'],
                                 cwd=directory,stdout=subprocess.PIPE,stderr=log)
        def read_progress():
            for raw in iter(process.stdout.readline,b''):
                key,_,value=raw.decode(errors='replace').strip().partition('=')
                if key=='out_time_us' and progress and duration:
                    try:progress(min(.999,max(0,int(value)/1e6/duration)))
                    except (ValueError,RuntimeError):pass
        reader=threading.Thread(target=read_progress,daemon=True);reader.start()
        started=time.monotonic()
        try:
            while process.poll() is None:
                if stopped and stopped.wait(.2):raise InterruptedError('Video render stopped')
                if not stopped:time.sleep(.2)
                if time.monotonic()-started > 14400:raise RuntimeError('Video render exceeded four hours')
            reader.join(timeout=2)
            if process.returncode:raise RuntimeError('FFmpeg: '+logfile.read_text(errors='replace')[-2500:])
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            process.stdout.close()


def cycle(zone, source, folder, fps, stopped=None, webm=False):
    """Scale BEFORE edge cropping: removing an artifact never shifts its neighbours."""
    edit=zone['edit'];info=probe(source)
    cycle_seconds(zone,info['duration'])
    end=edit['trim_end'] if edit['trim_end'] is not None else info['duration']
    w=zone['w']-edit['left']-edit['right'];h=zone['h']-edit['top']-edit['bottom']
    base=(f"[0:v]trim=start={edit['trim_start']}:end={end},setpts=PTS-STARTPTS,fps={fps},"
          f"scale={zone['w']}:{zone['h']},crop={w}:{h}:{edit['left']}:{edit['top']}:exact=1,setsar=1,"
          f"eq=brightness={edit['brightness']}:contrast={edit['contrast']}:saturation={edit['saturation']}")
    if edit['loop']=='pingpong':
        filters=base+'[base];[base]split[f][r];[r]reverse[back];[f][back]concat=n=2:v=1:a=0[loop]'
    else:filters=base+'[loop]'
    filters+=f";[loop]tpad=start_mode=clone:start_duration={edit['freeze_start']}:stop_mode=clone:stop_duration={edit['freeze_end']},format=bgra[out]"
    target=folder/(zone['id']+('-edited.webm' if webm else '-cycle.mkv'))
    if webm:
        filters=filters.replace('format=bgra[out]',"pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p[out]")
    codec=['-c:v','libvpx-vp9','-crf','24','-b:v','0','-deadline','good','-cpu-used','4'] if webm else ['-c:v','ffv1','-level','3','-pix_fmt','bgra']
    run(['-i',str(source),'-filter_complex',filters,'-map','[out]','-an',*codec,str(target)],folder,stopped)
    return target


def ass_color(value):
    return '&H00'+value[5:7]+value[3:5]+value[1:3]


def ass_time(seconds):
    ticks=max(0,round(seconds*100));return f'{ticks//360000}:{ticks//6000%60:02d}:{ticks//100%60:02d}.{ticks%100:02d}'


def safe_text(value):
    from _gbr_vocals import display_text
    return display_text(value).replace('\\','＼').replace('{','｛').replace('}','｝').replace('\n',' ').replace('\r',' ')


def lyric_fade_end(end, following):
    gap=following-end
    reserve=.02 if gap<=1 else .1 if gap>=2 else .02+(gap-1)*.08
    return end+gap*(1-reserve)


def caption_groups(words, count):
    from _gbr_vocals import ends_line
    groups=[];current=[];line=None
    for word in words:
        if word.get('omitted') or word.get('start') is None or word.get('end') is None:continue
        key=(word.get('section'),word.get('line'))
        if current and (ends_line(current[-1]['text']) or word.get('break_before',line!=key) or len(current)>=count or word['start']-current[-1]['end']>1.5):
            groups.append(current);current=[]
        current.append(word);line=key
    if current:groups.append(current)
    return groups


def subtitles(words, settings, folder, duration, offset=0, limit=None):
    """Word highlighting includes GBR's fractional, contiguous highlight parts."""
    font=settings['font'];normal=ass_color(settings['color']);accent=ass_color(settings['highlight']);outline=ass_color(settings['outline'])
    border=3 if settings['background'] else 1
    output=['[Script Info]','ScriptType: v4.00+','PlayResX: 1920','PlayResY: 1080','WrapStyle: 0',
            '[V4+ Styles]', 'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
            f'Style: GBR,{font},{settings["size"]},{accent},{normal},{outline},&H80171615,-1,0,0,0,100,100,0,0,{border},2,1,5,48,48,40,1',
            '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    groups=caption_groups(words,settings['words']);x=round(settings['x']*19.2);y=round(settings['y']*10.8)
    gaps=[]
    def fade_tags(origin):
        alpha=0;transforms=[]
        for end,following in gaps:
            fade_end=lyric_fade_end(end,following)
            if end<=origin<following:
                alpha=round(255*min(1,(origin-end)/max(.001,fade_end-end)))
            if fade_end>origin:
                left=max(0,round((end-origin)*1000));right=max(left+1,round((fade_end-origin)*1000))
                transforms.append(f'\\t({left},{right},\\alpha&HFF&)')
            if following>origin:
                at=round((following-origin)*1000)
                transforms.append(f'\\t({at},{at},\\alpha&H00&)')
        return '{\\alpha&H'+f'{alpha:02X}'+ '&'+''.join(transforms)+'}'
    def event(start,end,text):
        left=max(start,offset);right=min(end,duration,offset+limit if limit else duration)
        if right>left:
            output.append(f'Dialogue: 0,{ass_time(left-offset)},{ass_time(right-offset)},GBR,,0,0,0,,{{\\pos({x},{y})}}'+fade_tags(left)+text)
    for index,group in enumerate(groups):
        start=max(0,group[0]['start'])
        until=min(duration,groups[index+1][0]['start'] if index+1<len(groups) else group[-1]['end']+.35)
        gaps=[(left['end'],right['start']) for left,right in zip(group,group[1:]) if right['start']>left['end']]
        if until>group[-1]['end']:gaps.append((group[-1]['end'],until))
        units=[]
        for wi,word in enumerate(group):
            span=word['end']-word['start']
            for part in word.get('parts') or [{'text':word['text'],'start':0,'end':1}]:
                units.append(dict(text=part['text'],start=word['start']+span*part['start'],end=word['start']+span*part['end'],space=wi>0 and part==(word.get('parts') or [part])[0],backing=word.get('backing',False)))
        if settings['mode']=='sweep':
            text='';clock=start
            for part in units:
                gap=max(0,round((part['start']-clock)*100))
                if gap:text+=f'{{\\k{gap}}}'+'\u200b'
                if part['space']:text+=' '
                text+=r'{\i1}' if part['backing'] else r'{\i0}'
                text+=f'{{\\kf{max(1,round((part["end"]-part["start"])*100))}}}'+safe_text(part['text']);clock=part['end']
            # ASS karaoke clocks must keep their original start in previews.
            event(start,until,('{\\kt'+str(max(0,round((offset-start)*100)))+'}' if offset>start else '')+text)
        else:
            cuts=sorted({start,until,*[max(start,min(until,p[k])) for p in units for k in ('start','end')]})
            for left,right in zip(cuts,cuts[1:]):
                middle=(left+right)/2;text=''
                for part in units:
                    if part['space']:text+=' '
                    active=part['start']<=middle<part['end']
                    text+=(r'{\i1}' if part['backing'] else r'{\i0}')+'{\\c'+(accent if active else normal)+'}'+safe_text(part['text'])
                event(left,right,text)
    target=folder/'lyrics.ass';target.write_text('\n'.join(output)+'\n',encoding='utf-8');return target


def render(document, artwork, audio, clips, words, duration, folder, stopped=None, progress=None, start=0, seconds=None):
    """One input per zone; repeats and frozen gaps are a concat schedule on disk."""
    from PIL import Image, ImageChops, ImageDraw
    fps=document['fps'];end=min(duration,start+seconds) if seconds else duration
    length=end-start
    if length<=0:raise ValueError('Choose a preview range inside the song')
    used={p['zone_id'] for p in document['timeline']}
    durations={zid:clips[zid]['duration'] for zid in used}
    expanded=placements(document,durations,duration)
    command=['-loop','1','-framerate',str(fps),'-i',str(artwork)]
    filters=[f'[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps}[bg0]']
    with Image.open(artwork) as cover:scale=min(1920/cover.width,1080/cover.height);ox=(1920-cover.width*scale)/2;oy=(1080-cover.height*scale)/2
    input_index=1;layer=0
    for zone in document['zones']:
        schedule=[p for p in expanded if p['zone_id']==zone['id']]
        if not schedule:continue
        source=cycle(zone,clips[zone['id']]['path'],folder,fps,stopped)
        last_frame=folder/(zone['id']+'-last.mkv');first_frame=folder/(zone['id']+'-first.mkv')
        # One-frame clips share the exact codec/timebase with the cycle. The
        # concat durations create gaps; fps fills them with the boundary frame.
        for is_last,target in [(False,first_frame),(True,last_frame)]:
            args=['-sseof',str(-1/fps)] if is_last else []
            run([*args,'-i',str(source),'-frames:v','1','-r',str(fps),'-c:v','ffv1','-pix_fmt','bgra',str(target)],folder,stopped)
        lines=['ffconcat version 1.0'];clock=0;previous=first_frame
        for item in schedule:
            if item['at']>clock:
                lines.extend([f"file '{previous.name}'",f"duration {item['at']-clock:.6f}"])
            lines.extend([f"file '{source.name}'",f"duration {item['seconds']:.6f}"])
            clock=item['end'];previous=last_frame
        if clock<end:lines.extend([f"file '{previous.name}'",f'duration {end-clock+1/fps:.6f}'])
        lines.append(f"file '{previous.name}'")
        schedule_path=folder/(zone['id']+'.ffconcat');schedule_path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
        command+=['-f','concat','-safe','0','-i',str(schedule_path)]
        edit=zone['edit'];w=zone['w']-edit['left']-edit['right'];h=zone['h']-edit['top']-edit['bottom']
        sw=max(2,round(w*scale));sh=max(2,round(h*scale))
        # Exact source-coordinate masking, including the inset from edge crop.
        mask=Image.new('L',(sw,sh),round(255*edit['opacity']))
        feather=min(edit['feather']*scale,sw/2,sh/2)
        if feather:
            pixels=mask.load()
            for yy in range(sh):
                for xx in range(sw):pixels[xx,yy]=round(255*edit['opacity']*min(1,min(xx,sw-1-xx,yy,sh-1-yy)/feather))
        mask_path=folder/(zone['id']+'-mask.png');mask.save(mask_path)
        command+=['-loop','1','-framerate',str(fps),'-i',str(mask_path)]
        filters.append(f'[{input_index}:v]fps={fps},scale={sw}:{sh},setsar=1,format=rgb24[v{layer}]')
        filters.append(f'[v{layer}][{input_index+1}:v]alphamerge[alpha{layer}]')
        x=round(ox+(zone['x']+edit['left'])*scale);y=round(oy+(zone['y']+edit['top'])*scale)
        # hold=true replaces changed diffusion pixels during the whole song.
        enabled='1' if edit['hold'] else '+'.join(f'between(t,{p["at"]:.6f},{p["end"]:.6f})' for p in schedule)
        alpha=f'alpha{layer}'
        if not edit['hold'] and edit['fade']:
            fade=edit['fade']
            envelope='+'.join(f'max(0,min(1,min((T-{p["at"]:.6f})/{fade},({p["end"]:.6f}-T)/{fade})))' for p in schedule)
            filters.append(f"[{alpha}]geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*min(1,{envelope})'[fade{layer}]")
            alpha=f'fade{layer}'
        filters.append(f"[bg{layer}][{alpha}]overlay=x={x}:y={y}:enable='{enabled}':eof_action=repeat:format=auto[bg{layer+1}]")
        input_index+=2;layer+=1
    command+=['-i',str(audio)]
    final=f'bg{layer}'
    if document['captions']['enabled']:
        subtitles(words,document['captions'],folder,duration)
        filters.append(f'[{final}]ass=lyrics.ass[captions]');final='captions'
    filters.append(f'[{final}]trim=start={start}:end={end},setpts=PTS-STARTPTS[range]');final='range'
    target=folder/'result.mp4'
    command+=['-filter_complex',';'.join(filters),'-map',f'[{final}]','-map',f'{input_index}:a:0',
              '-af',f'atrim=start={start}:end={end},asetpts=PTS-STARTPTS','-t',str(length),
              '-c:v','libx264','-preset','fast','-crf','19','-pix_fmt','yuv420p','-r',str(fps),
              '-c:a','aac','-b:a','320k','-movflags','+faststart',str(target)]
    run(command,folder,stopped,progress,length)
    return target

"""Drive the actual canvas rather than a second lyric list in browser tests."""
def geometry(page):
    page.locator('#songTimeline').scroll_into_view_if_needed()
    return page.locator('#songTimeline').evaluate("""c=>({
        ...Object.fromEntries(Object.entries(c.dataset).map(([k,v])=>[k,Number(v)])),
        rect:{x:c.getBoundingClientRect().x,y:c.getBoundingClientRect().y,width:c.clientWidth,height:c.clientHeight}
    })""")

def view(page):
    g=geometry(page)
    return g['viewStart'],g['viewSpan']

def relative_point(page,at,lane='primary',offset=None):
    g=geometry(page);r=g['rect']
    y={'ruler':12,'music':(30+g['musicBottom'])/2,
       'sounds':g['soundTop']+4,'primary':g['leadTop']+16+g['wordHeight']*.4,
       'secondary':g['backingTop']+16+g['wordHeight']*.4,
       'primary-empty':g['leadTop']+16+g['wordHeight']*.6,
       'lights':g['lightTop']+g['lightHeight']/2}[lane] if offset is None else offset
    return {'x':90+(r['width']-100)*(at-g['viewStart'])/g['viewSpan'],
            'y':y*r['height']/g['logicalHeight']}

def point(page,at,lane='primary',offset=None):
    pos=relative_point(page,at,lane,offset)
    rect=page.locator('#songTimeline').bounding_box()
    return {'x':rect['x']+pos['x'],'y':rect['y']+pos['y']}

def tap(page,locator,position=None):
    """Touch events address the visual viewport, not the layout viewport."""
    locator.wait_for(state='visible')
    # Scroll the intended point (rather than the whole element, which may
    # exceed a landscape phone's height) into the visible viewport.
    for _ in range(4):
        point=locator.evaluate("""(e,p)=>{
            const r=e.getBoundingClientRect(),v=visualViewport;
            const x=r.x+(p?.x??r.width/2),y=r.y+(p?.y??r.height/2);
            const hit=document.elementFromPoint(x,y);
            const pos={x:x-v.offsetLeft,y:y-v.offsetTop};
            if((hit===e||e.contains(hit))&&!e.disabled&&pos.x>=0&&pos.y>=0&&pos.x<v.width&&pos.y<v.height)return pos;
            window.scrollBy({top:pos.y-v.height/2,behavior:'instant'});
            return null;
        }""",position)
        if point is not None:
            page.touchscreen.tap(point['x'],point['y'])
            return
        page.wait_for_timeout(100)
    raise AssertionError('Touch point is obstructed')


def project(page):
    return page.evaluate("""async()=>{
        const id=document.querySelector('#prepProject').value;
        const draft=JSON.parse(localStorage.getItem('gbr-song-draft:'+id)||'null');
        if(draft?.project)return draft.project;
        const response=await fetch('/api/preparation/projects/'+encodeURIComponent(id)+'/song-project');
        if(!response.ok)throw Error('Cannot read test project');
        return (await response.json()).project;
    }""")

def occurrence(page,which=0,project_data=None):
    return page.evaluate("""async({project,which})=>{
        const {words}=await import('/tools/preparation/song-model.js'),all=project.words.filter(w=>!w.omitted);
        const source=typeof which==='number'?all.at(which):all.find(w=>w.text===which)||all.find(w=>w.text.includes(which));
        if(!source)throw Error('Unknown fixture word: '+which);
        return words(project).find(w=>w.source_id===source.id);
    }""",{'project':project_data or project(page),'which':which})

def pick_word(page,which=0,modifiers=(),project_data=None):
    word=occurrence(page,which,project_data)
    if not word:raise AssertionError(f'Fixture word absent from timeline: {which}')
    middle=(word['start']+word['end'])/2
    g=geometry(page)
    if not g['viewStart']<=middle<=g['viewStart']+g['viewSpan']:
        page.locator('#songFit').click()
    # Zoom at the actual word when a small viewport cannot present its edges.
    for _ in range(5):
        g=geometry(page)
        if (word['end']-word['start'])*(g['rect']['width']-100)/g['viewSpan']>=12:break
        p=point(page,middle,'primary');page.mouse.move(**p);page.mouse.wheel(0,-380);page.wait_for_timeout(35)
    g=geometry(page)
    projected=page.evaluate("""async p=>(await import('/tools/preparation/song-model.js')).words(p)""",project_data or project(page))
    occupied=[float('-inf'),float('-inf')]
    lane=0
    for other in projected:
        if bool(other.get('backing'))!=bool(word.get('backing')) or other['end']<g['viewStart'] or other['start']>g['viewStart']+g['viewSpan']:continue
        lane=next((i for i,end in enumerate(occupied) if end<=other['start']+1e-7),0)
        occupied[lane]=other['end']
        if other['id']==word['id']:break
    y=g['backingTop' if word.get('backing') else 'leadTop']+16+lane*g['wordPitch']+min(9,g['wordHeight']*.35)
    p=relative_point(page,middle,offset=y)
    for key in modifiers:page.keyboard.down(key)
    try:
        if not modifiers and page.evaluate('navigator.maxTouchPoints>0'):tap(page,page.locator('#songTimeline'),p)
        else:page.locator('#songTimeline').click(position=p)
    finally:
        for key in modifiers:page.keyboard.up(key)
    return word

def set_speed(page,percent,bottom=False):
    pos=percent-20 if percent<=100 else 80+round((percent-100)*80/50)
    page.locator('#songSpeed'+('Bottom' if bottom else '')).evaluate("(e,value)=>{e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));}",pos)

def start_view(page):
    page.locator('#songTimeline').focus();page.keyboard.press('Home')

def select_range(page,start,end):
    page.locator('#songFit').click()
    a=point(page,start,'ruler');b=point(page,end,'ruler')
    page.keyboard.down('Shift')
    try:page.mouse.move(**a);page.mouse.down();page.mouse.move(**b,steps=8);page.mouse.up()
    finally:page.keyboard.up('Shift')

def set_sensitivity(page,value):
    page.locator('#songSensitivity').evaluate("(e,value)=>{e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));}",str(value))

def retime(page,which,start=None,end=None,project_data=None):
    word=pick_word(page,which,project_data=project_data)
    page.locator('#songTimeline').focus()
    current_start,current_end=word['start'],word['end']
    def keys(delta,resize=False):
        count=round(abs(delta)/.05);key='ArrowRight' if delta>=0 else 'ArrowLeft'
        prefix='Alt+' if resize else ''
        for _ in range(count//5):page.keyboard.press(prefix+'Shift+'+key)
        for _ in range(count%5):page.keyboard.press(prefix+key)
    if start is not None:
        keys(start-current_start);current_end+=start-current_start
    if end is not None:keys(end-current_end,True)

def edit_word(page,which,text):
    pick_word(page,which)
    page.locator('#workbenchTab-lyrics').click()
    field=page.locator('#songInspector [data-word-parts]')
    field.fill(text)
    field.press('Enter')

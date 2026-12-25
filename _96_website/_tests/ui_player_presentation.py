"""Built-player checks for landscape vocals, line fitting and a non-pausing guide."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import threading
import wave

from playwright.sync_api import sync_playwright
from ui_website import IMAGE, Routes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', required=True)
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--skip-build', action='store_true')
    args = parser.parse_args()
    if not args.skip_build:
        build(ROOT)
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(b'\0' * 16000 * 2 * 120)
    track = {'id': 'layout-fixture', 'song_id': 13, 'composition': '13',
             'displayTitle': 'Room for the music', 'duration': 120,
             'release_date': '2026-12-08',
             'audio': {'sources': {'mp3': 'layout.wav'}},
             'lyrics_url': 'layout.lyrics.json', 'artwork_url': 'layout.png',
             'genre': {'parent_genre': 'Hip-Hop & Rap', 'child_genre': 'Boom bap',
                       'parent_colour': '#b47c50', 'child_colour': '#b47c50'}}
    words = ['We', 'keep', 'the', 'rhythm', 'moving', 'with', 'the', 'music',
             'and', 'the', 'words', 'all', 'in', 'view']
    lead = [{'text': text, 'start': .1 + i * .2, 'end': .3 + i * .2} for i, text in enumerate(words)]
    lyrics = {'lines': [{'words': lead}, {'words': [{'text': '(echo)', 'start': .2, 'end': 2.9}]}]}

    def media(route):
        url = route.request.url
        if url.endswith('/layout.wav'):
            raw = buffer.getvalue()
            request_range = route.request.headers.get('range', '')
            headers = {'Accept-Ranges': 'bytes'}
            if request_range.startswith('bytes='):
                first, last = request_range[6:].split('-', 1)
                start = int(first or 0); end = min(int(last) if last else len(raw) - 1, len(raw) - 1)
                headers['Content-Range'] = f'bytes {start}-{end}/{len(raw)}'
                route.fulfill(status=206, content_type='audio/wav', body=raw[start:end + 1], headers=headers)
            else:
                route.fulfill(content_type='audio/wav', body=raw, headers=headers)
        elif url.endswith('/layout.lyrics.json'):
            route.fulfill(json=lyrics)
        elif url.endswith('/layout.png'):
            route.fulfill(content_type='image/png', body=IMAGE)
        elif url.endswith('/catalogue.json'):
            route.fulfill(json={'format': 'gbr-sonic-catalogue-v1', 'trackCount': 1, 'tracks': [track]})
        else:
            route.continue_()

    errors, results = [], []
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Routes, directory=str(ROOT / '_site'))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.browser, headless=True,
                args=['--no-sandbox', '--autoplay-policy=no-user-gesture-required'])
            page = browser.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.add_init_script('const raf=requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>setTimeout(()=>raf(cb),40)')
            page.route('**/layout.*', media); page.route('**/catalogue.json', media)
            page.route('https://pub-*.r2.dev/**', lambda route: route.fulfill(
                json={'format': 'gbr-public-releases-v1', 'tracks': []}, headers={'Access-Control-Allow-Origin': '*'}))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('()=>tracks.length===1&&lyricLanes.secondary.items.length===1')
            opened=page.evaluate('''()=>{
                const entry=document.getElementById('staffEntryButton'),originalOpen=window.open,originalTime=performance.now;
                const destinations=[];let at=100;
                window.open=url=>destinations.push(url);performance.now=()=>at;
                try{
                    for(let click=0;click<4;click++)entry.click();
                    at+=10001;entry.click();
                    if(destinations.length)throw Error('An expired click counted towards Staff Entry');
                    for(let click=0;click<4;click++){at+=250;entry.click();}
                    return destinations;
                }finally{window.open=originalOpen;performance.now=originalTime;}
            }''')
            assert opened==['https://gbr-studio.st-st368.workers.dev/'],opened
            page.evaluate("()=>{window.GBRReleaseDates['layout-fixture']='2026-12-01'}")
            page.wait_for_function('audio.readyState>=1&&audio.duration>100')
            page.wait_for_function('audio.seekable.length&&audio.seekable.end(0)>100')
            page.evaluate('()=>{camera.x=camera.targetX=playingAnchor.x;camera.y=camera.targetY=playingAnchor.y;camera.zoom=camera.targetZoom=openingCoverZoom;audio.pause()}')
            for width, height in [(1440, 1000), (1920, 1080), (3840, 2160), (390, 844), (844, 390), (844, 320), (932, 430), (1024, 600), (667, 375), (320, 568)]:
                page.set_viewport_size({'width': width, 'height': height})
                page.wait_for_function('viewport=>innerWidth===viewport.width&&innerHeight===viewport.height&&GBRDisplay.scale===(GBRDisplay.mobile?1:Math.max(1,Math.min(2.5,innerWidth/1920,innerHeight/1080)))', arg={'width': width, 'height': height})
                page.evaluate('camera.zoom=camera.targetZoom=openingCoverZoom')
                page.wait_for_function('''()=>{
                    const cover=document.querySelector('#playingCoverScreen'),c=cover.getBoundingClientRect(),l=ui.lyric.getBoundingClientRect();
                    const expected=playingLayout(innerWidth,innerHeight,viewToScreen(playingAnchor.x,playingAnchor.y));
                    return Math.abs(c.width-expected.cover.width)<1 && Math.abs(l.height-expected.lyrics.height)<1 &&
                        l.width>0 && l.left>=0 && l.right<=innerWidth+1 && (c.right<=l.left||c.bottom<=l.top);
                }''')
                page.evaluate('()=>{lyricLines=' + json.dumps(lyrics['lines']) + ';lyricLanes=GBRLyrics.lanes(lyricLines);audio.currentTime=.4;updateLyrics(true)}')
                metrics = page.evaluate('''()=>{
                    const box=id=>{const r=document.querySelector(id).getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height}};
                    return {cover:box('#playingCoverScreen'),lyrics:box('#lyric'),rack:box('.hardware'),mobile:GBRDisplay.mobile,landscape:GBRDisplay.landscape};
                }''')
                for lane in ['primary', 'secondary']:
                    assert page.locator(f'[data-vocal-lane={lane}]').bounding_box()['height'] > 20
                assert metrics['lyrics']['y'] >= 0 and metrics['lyrics']['bottom'] <= height
                if metrics['mobile']:
                    assert metrics['lyrics']['bottom'] <= metrics['rack']['y'], metrics
                else:
                    assert metrics['cover']['width'] == (900 if width == 3840 else 450), metrics
                if (width,height)==(1440,1000):
                    before=page.locator('#playingCoverScreen').bounding_box()
                    page.evaluate('()=>{camera.x=camera.targetX=playingAnchor.x+180/openingCoverZoom;camera.y=camera.targetY=playingAnchor.y-90/openingCoverZoom;}')
                    page.wait_for_function('''before=>{const r=ui.playingCoverScreen.getBoundingClientRect();return Math.abs(r.x-before.x+180)<2&&Math.abs(r.y-before.y-90)<2&&Math.abs(r.width-before.width)<1}''',arg=before)
                    page.evaluate('()=>{camera.x=camera.targetX=playingAnchor.x;camera.y=camera.targetY=playingAnchor.y;}')
                    page.wait_for_function('''before=>Math.abs(ui.playingCoverScreen.getBoundingClientRect().x-before.x)<2''',arg=before)
                if (width, height) == (844, 320):
                    assert metrics['cover']['width']>=145 and metrics['lyrics']['height']>=119, metrics
                    assert page.locator('[data-vocal-lane=primary]').evaluate('row=>parseFloat(getComputedStyle(row).fontSize)')>=25
                    for mode, boundary in [('collapsed','#rackCollapse'), ('controls','#utilityNav')]:
                        if mode=='collapsed':
                            page.locator('#rackCollapse').click()
                        else:
                            page.locator('#rackCollapse').click()
                            page.locator('#mobileMixToggle').click()
                        page.wait_for_function('''selector=>{
                            const cover=ui.playingCoverScreen.getBoundingClientRect(),lyric=ui.lyric.getBoundingClientRect();
                            return cover.width>0 && Math.max(cover.bottom,lyric.bottom)<document.querySelector(selector).getBoundingClientRect().top;
                        }''', arg=boundary)
                    page.locator('#mobilePlayerToggle').click()

                if metrics['mobile']:page.locator('#mobileMixToggle').click()
                dial = page.locator('#mobileCensor' if metrics['mobile'] else '#deskCensor')
                controls = dial.locator('../..')
                dj = controls.get_by_role('button', name='DJ Kristoff')
                off = controls.get_by_role('button', name='Off', exact=True)
                profanity = controls.get_by_role('button', name='Profanity', exact=True)
                corporate = controls.get_by_role('button', name='Corporate', exact=True)
                assert all(control.is_visible() for control in (dial, dj, off, profanity, corporate)), metrics
                zone, switch, knob = dial.locator('..').bounding_box(), dj.bounding_box(), dial.bounding_box()
                assert zone['x'] + zone['width'] <= switch['x'] + 1, (width, zone, switch)
                assert profanity.bounding_box()['y'] < knob['y'] < off.bounding_box()['y']
                assert off.bounding_box()['x'] < corporate.bounding_box()['x']
                for control in (dj, dial, off, profanity, corporate):
                    rect = control.bounding_box()
                    box=page.locator('.hardware').bounding_box()
                    rack=dict(x=box['x'],y=box['y'],right=box['x']+box['width'],bottom=box['y']+box['height'])
                    assert rack['x'] <= rect['x'] and rect['x'] + rect['width'] <= rack['right'] + 1, (width, rect, rack)
                    assert rack['y'] <= rect['y'] and rect['y'] + rect['height'] <= rack['bottom'] + 1, (width, rect, rack)
                console = page.locator('.master-module')
                selector = '#power,.format-row,#fxTest,#fxSensitivity,.mobile-master-controls .slider-control' if metrics['mobile'] else (
                    '#deskGenreZones,#deskAlbumLight,#deskPower,#deskSensitivity,#deskFormatToggle,#deskTest,.desktop-volume-control'
                )
                assert console.evaluate('''(rack,selector)=>{
                    const bounds=rack.getBoundingClientRect();
                    const controls=[...rack.querySelectorAll(selector+',[data-dj-kristoff],.censor-rotary')]
                        .filter(element=>element.getClientRects().length).map(element=>element.getBoundingClientRect());
                    return controls.every((r,i)=>r.left>=bounds.left&&r.right<=bounds.right+1&&r.top>=bounds.top&&r.bottom<=bounds.bottom+1&&
                        controls.slice(i+1).every(s=>r.right<=s.left+1||s.right<=r.left+1||r.bottom<=s.top+1||s.bottom<=r.top+1));
                }''', selector), width
                if width in (1440, 390):
                    page.locator('#tracksButton').click()
                    if page.locator('.track-filter-details').get_attribute('open') is None:
                        page.locator('.track-filter-details > summary').click()
                    assert page.locator('#releaseDateFrom').is_disabled()
                    assert page.locator('#releaseDateTo').is_disabled()
                    assert page.locator('#releaseDateFromLabel').inner_text() == '1 Dec 2026'
                    assert page.locator('#releaseDateToLabel').inner_text() == '1 Dec 2026'
                    assert page.locator('#filterEligibleCount').inner_text() == '1 / 1'
                    release=page.locator('.track-version-row time')
                    assert release.get_attribute('datetime') == '2026-12-01'
                    assert release.inner_text() == '1 Dec 2026'
                    page.locator('#panelClose').click()
                if width in (1440, 390, 844):
                    for option, label in ((profanity, 'Profanity'), (corporate, 'Corporate'), (off, 'Off')):
                        option.click()
                        assert option.get_attribute('aria-pressed') == 'true'
                        assert dial.get_attribute('aria-valuetext') == label
                        assert all(control.is_visible() for control in (off, profanity, corporate))
                    dj.click()
                    assert page.locator('[data-dj-kristoff][aria-pressed=true]').count() == 2
                    dj.click()
                    assert page.locator('[data-dj-kristoff][aria-pressed=false]').count() == 2
                # Rapid words stay on one fitted presentation, with no horizontal
                # chasing; even exceptional lines page only at visual line breaks.
                page.evaluate('()=>{window.fittedTime=.4;Object.defineProperty(audio,"currentTime",{configurable:true,get:()=>fittedTime})}')
                for sentence in [words, words * 5]:
                    timing = [{'text': text, 'start': 10 + i * .1, 'end': 10.06 + i * .1} for i, text in enumerate(sentence)]
                    page.evaluate('words=>{lyricLanes=GBRLyrics.lanes([{words},{words:[{text:"(echo)",start:10,end:30}]}]);fittedTime=10.01;updateLyrics(true)}', timing)
                    states = page.evaluate('''words=>words.map((word,i)=>{
                        fittedTime=word.start+.02;updateLyrics();
                        const row=document.querySelector('[data-vocal-lane=primary]'),cur=row.firstElementChild,active=cur.querySelector('.current');
                        if(!active)return {inside:false,time:audio.currentTime,word:i,frame:GBRLyrics.frame(lyricLanes.primary.items,audio.currentTime)};
                        const r=row.getBoundingClientRect(),a=active.getBoundingClientRect(),c=cur.getBoundingClientRect();
                        const transform=cur.style.transform;
                        fittedTime=word.end+.01;updateLyrics();
                        return {inside:a.top>=r.top-1&&a.bottom<=r.bottom+1&&a.left>=r.left-1&&a.right<=r.right+1,x:c.x,transform,gapStable:cur.style.transform===transform,font:parseFloat(getComputedStyle(cur).fontSize)};
                    })''', timing)
                    assert all(s['inside'] for s in states), (width, states)
                    assert all(s['gapStable'] for s in states), (width, states)
                    assert max(s['x'] for s in states) - min(s['x'] for s in states) < 1
                    transforms = {s['transform'] for s in states}
                    assert len(transforms) <= (1 if sentence is words else len(sentence) // 2), (width, transforms)
                page.evaluate('delete audio.currentTime')
                page.evaluate('()=>{lyricLines=' + json.dumps(lyrics['lines']) + ';lyricLanes=GBRLyrics.lanes(lyricLines);audio.currentTime=.4;updateLyrics(true)}')
                if args.screenshots:
                    args.screenshots.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(args.screenshots / f'player-{width}x{height}.png'))

                # Opening, navigating, resizing and closing the guide retain the
                # exact player element, source, track and advancing audio clock.
                if metrics['mobile']:
                    page.locator('#mobilePlayerToggle').click()
                page.evaluate('audio.play()')
                page.wait_for_function('!audio.seeking')
                page.evaluate('''()=>{
                    window.playerEvents={pause:0,seeking:0,loadstart:0};window.playerEventScope=new AbortController();
                    for(const event of Object.keys(playerEvents))audio.addEventListener(event,()=>playerEvents[event]++,{signal:playerEventScope.signal});
                    window.guideBefore={time:audio.currentTime,src:audio.currentSrc,index,url:location.href};}''')
                page.locator('#knowledgeButton').click()
                page.wait_for_function('()=>{const panel=document.querySelector("#sidePanel.open");return panel&&panel.getAnimations().length===0}')
                frame = page.frame_locator('#gbrMaking iframe')
                frame.locator('#stageTitle').wait_for()
                if frame.locator('#stageSelect').is_visible():
                    frame.locator('#stageSelect').select_option('generation')
                else:
                    frame.get_by_role('tab', name='Generation', exact=True).press('Enter')
                frame.locator('[data-node=quick-lab]').press('Enter')
                frame.locator('#detailTitle',has_text='Quick Lab').wait_for()
                guide = page.locator('#gbrMaking').bounding_box()
                nav = page.locator('#utilityNav').bounding_box()
                if metrics['mobile']:
                    assert guide['y'] + guide['height'] <= nav['y'] + 1
                else:
                    assert guide['x'] >= nav['x'] + nav['width'] - 1
                    page.evaluate('testMode=true')
                    page.wait_for_function('ui.vuL.style.transform==="rotate(43deg)"')
                    page.evaluate('testMode=false')
                if width == 390:
                    page.set_viewport_size({'width': 844, 'height': 390})
                    page.wait_for_function('document.documentElement.dataset.playerLayout==="landscape"&&document.getElementById("gbrMaking").getBoundingClientRect().bottom<document.querySelector(".hardware").getBoundingClientRect().top')
                    page.set_viewport_size({'width': width, 'height': height})
                    page.wait_for_function('document.documentElement.dataset.playerLayout==="portrait"&&document.querySelector(".hardware").getBoundingClientRect().height===88&&document.getElementById("gbrMaking").getBoundingClientRect().bottom<document.querySelector(".hardware").getBoundingClientRect().top')
                for control in ['#play', '#prev', '#next']:
                    assert page.locator(control).evaluate('e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}'), (width, control)
                page.wait_for_timeout(180)
                assert page.evaluate('!audio.paused&&audio.currentTime>guideBefore.time&&audio.currentSrc===guideBefore.src&&index===guideBefore.index&&location.href===guideBefore.url')
                assert (events := page.evaluate('playerEvents')) == {'pause': 0, 'seeking': 0, 'loadstart': 0}, (width, events)
                if args.screenshots:
                    page.screenshot(path=str(args.screenshots / f'guide-{width}.png'))
                page.locator('#panelClose').click()
                page.locator('#gbrMaking').wait_for(state='hidden')
                page.locator('#knowledgeButton').click()
                page.wait_for_function('()=>{const panel=document.querySelector("#sidePanel.open");return panel&&panel.getAnimations().length===0}')
                frame.locator('#detailTitle',has_text='Quick Lab').wait_for()
                if width == 1440:
                    frame.locator('.back-player').click()
                else:
                    frame.locator('.back-player').press('Escape')
                page.wait_for_function('openTab===null')
                assert not page.evaluate('audio.paused')
                assert (events := page.evaluate('playerEvents')) == {'pause': 0, 'seeking': 0, 'loadstart': 0}, (width, events)
                page.evaluate('playerEventScope.abort();audio.pause()')
                results.append({'width': width, 'height': height, 'passed': True})
                print(json.dumps(results[-1]), flush=True)
            browser.close()
        server.shutdown()
    assert not errors, errors
    print(json.dumps({'javascript_errors': errors, 'viewports': len(results),
                      'checks': ['clear vocal lanes', 'fitted lyrics', 'stable visual pages', 'uninterrupted guide', 'reachable controls']}))


if __name__ == '__main__':
    main()

"""Root/project-route browser regression using synthetic media, not full songs."""
import argparse
import base64
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import threading
from urllib.parse import urlsplit
import wave
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '_tools'))
from build_catalogue import share_token
IMAGE = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=')
RESEARCH_FIXTURE = {'format':'gbr-platform-analytics-v1','review_model':'four-metric-0-5',
                    'generated_at':'2026-12-17T01:00:00Z','generations':[
                        {'id':'fixture','title':'Track fixture','cluster':'Rock','duration':90,
                         'sampler':'heun','scheduler':'beta','quality_score':3,
                         'audio_analysis':{'integrated_lufs':-15}},
                    ]}


def route_research(route):
    url = route.request.url
    if url.endswith('/gbr/v2/research.json'):
        payload = {'format':'gbr-public-research-v1','url':url.replace('research.json','research-fixture.json')}
    elif url.endswith('/gbr/v2/research-fixture.json'):
        payload = RESEARCH_FIXTURE
    else:
        return False
    route.fulfill(json=payload,headers={'Access-Control-Allow-Origin':'*'})
    return True


class Routes(SimpleHTTPRequestHandler):
    def do_GET(self):
        for prefix in ('/porto/good-boy-records', '/good-boy-records'):
            if urlsplit(self.path).path.startswith(prefix + '/'):
                self.path = self.path[len(prefix):]
                break
        super().do_GET()

    def log_message(self, *_args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', type=Path, required=True)
    parser.add_argument('--site', type=Path, default=ROOT / '_site')
    args = parser.parse_args()
    catalogue = json.loads((args.site / 'catalogue.json').read_text())
    recordings = RESEARCH_FIXTURE['generations']
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\0\0' * 16000 * 8)
    errors, failures, media_paths, completed = [], [], [], []

    def media(route):
        path = urlsplit(route.request.url).path
        media_paths.append(path)
        if route_research(route):
            return
        headers = {'Access-Control-Allow-Origin': '*'}
        if path.endswith(('.flac', '.mp3', '.wav', '.ogg', '.m4a', '.opus')):
            route.fulfill(status=200, content_type='audio/wav', body=buffer.getvalue(), headers=headers)
        elif path.endswith(('.png', '.jpg', '.jpeg', '.webp')):
            route.fulfill(status=200, content_type='image/png', body=IMAGE, headers=headers)
        else:
            route.fulfill(status=200, json={'format': 'gbr-playback-v1', 'lines': [], 'frames': []}, headers=headers)

    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Routes, directory=str(args.site.resolve()))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(args.browser), headless=True,
                args=['--no-sandbox', '--use-angle=swiftshader', '--autoplay-policy=no-user-gesture-required'])
            for prefix, width, height in [('/',1440,1000),('/good-boy-records/',1280,900),('/good-boy-records/',390,844),('/porto/good-boy-records/',320,740)]:
                context = browser.new_context(viewport={'width': width, 'height': height}, is_mobile=width<700, has_touch=width<700)
                # These transport/navigation smoke checks do not test map
                # animation. Freeze its raster loop after initial layout so a
                # software GPU cannot starve clicks; ui_display tests live
                # canvas geometry and hit selection separately.
                context.add_init_script('const raf=requestAnimationFrame.bind(window);let paints=0;window.requestAnimationFrame=cb=>document.querySelector(".app")&&cb.name==="draw"&&++paints>6?0:raf(cb)')
                context.route('https://pub-*.r2.dev/**', media)
                page = context.new_page()
                page.set_default_timeout(30000)
                page.on('pageerror', lambda error: errors.append({'message': error.message, 'stack': error.stack}))
                page.on('response', lambda response: failures.append(response.url) if response.url.startswith(base) and response.status>=400 else None)
                page.goto(base+prefix, wait_until='domcontentloaded')
                page.wait_for_function('typeof mainTracks!=="undefined" && mainTracks.length==='+str(len(catalogue['tracks'])))
                assert page.evaluate('easterTracks.length') == len(catalogue['easter']['tracks'])
                assert page.evaluate('audio.volume') == .5
                assert '/showcase/' in page.evaluate('audio.src')
                first = page.evaluate('({id:mainTracks[0].id,variant:variantOf(mainTracks[0]),token:shareTokenFor(mainTracks[0],"m")})')
                assert first['token'] == share_token(first['id'], first['variant'])
                assert page.evaluate('(()=>{const t=mainTracks[0],k=shareTokenFor(t,"m");return shareTokenFor({...t,variant:"edited",shareToken:k},"m")===k})()')
                page.evaluate('setPower(true)')
                page.locator('#play').click()
                page.wait_for_function('audio.readyState>=1 && !audio.paused')
                page.evaluate('audio.pause()')
                page.locator('#tracksButton').click()
                assert page.locator('.track-song-group').count()>0
                page.locator('#tracksButton').click()
                page.wait_for_function('openTab===null')
                page.locator('#tracksButton').click();page.locator('.track-filter-details > summary').click()
                page.locator('.drawer-filter-choices details').first.locator('summary').click()
                before = page.evaluate('tracks.filter(isTrackEligible).length')
                page.locator('#drawerFilters input[data-filter-type=cluster]').first.click()
                assert page.evaluate('tracks.filter(isTrackEligible).length') < before
                page.locator('#drawerFilters input[data-filter-type=cluster]').first.click()
                assert page.evaluate('tracks.filter(isTrackEligible).length') == before
                page.locator('#panelClose').click()
                page.locator('#storyButton').click()
                assert page.locator('#panelBody').inner_text().strip()
                page.evaluate('''()=>{
                    const earlier=tracks.findIndex(track=>track.id==='dogtushya-operatic');
                    if(earlier>=0)select(earlier,false);
                }''')
                archive=page.locator('.story-lineage')
                assert '15 Nov 2026' in archive.inner_text()
                assert archive.locator('dd').all_text_contents()==['91st','4th']
                page.evaluate('''()=>{
                    tracks[index].generation_lineage={scope:'studio',through:'2026-12-16',overall:3000,song:50,variant:13,cluster:2,style:1};
                    renderStoryPanel();
                }''')
                assert archive.locator('dd').all_text_contents()==['3,000th','50th','13th','2nd','1st']
                page.evaluate('Object.assign(tracks[index],{song_id:"13",variant_id:"2",explicit:false,generation_datetime:"2610190201"});renderStoryPanel()')
                facts=page.locator('#panelBody').inner_text()
                for label in ['Song ID','Variant ID','Explicit','No','2610190201']:
                    assert label.casefold() in facts.casefold(),(label,facts)
                page.locator('#panelClose').click()
                page.locator('#knowledgeButton').click()
                guide = page.frame_locator('#gbrMaking iframe')
                guide.locator('#stageTitle').wait_for()
                assert guide.locator('[role=tab]').count() == 5
                guide.locator('.back-player').click()
                page.wait_for_function('openTab===null')
                for hidden in (False, True):
                    page.evaluate('setEasterState('+str(hidden).lower()+');select('+('0' if hidden else 'Math.min(4,tracks.length-1)')+',false)')
                    identifier = page.evaluate('tracks[index].id')
                    link = page.evaluate('currentShareUrl()')
                    assert urlsplit(link).path == prefix+('easter.html' if hidden else '')
                    page.goto(link, wait_until='domcontentloaded')
                    try:page.wait_for_function('typeof tracks!=="undefined" && tracks[index]?.id==='+json.dumps(identifier))
                    except Exception:
                        print(json.dumps({'expected':identifier,'link':link,'state':page.evaluate('({id:tracks[index]?.id,token:pendingShareToken,hasToken:shareIndex.has(pendingShareToken),main:mainTracks.length,hidden:easterTracks.length})'),'errors':errors}),flush=True)
                        raise
                    assert urlsplit(page.url).query == ''
                    assert page.evaluate('easter') == hidden
                    if hidden:
                        page.goto(link.replace('easter.html','hidden.html'), wait_until='domcontentloaded')
                        page.wait_for_function('typeof tracks!=="undefined" && tracks[index]?.id==='+json.dumps(identifier))
                        assert urlsplit(page.url).path == prefix+'easter.html'
                page.get_by_role('button',name='Main player',exact=True).click()
                page.wait_for_function('typeof tracks!=="undefined"&&!easter&&tracks.length>0')
                page.locator('#gbrAnalyticsButton').click()
                frame = page.frame_locator('#gbrObservatory iframe')
                frame.locator('.overview-stats').wait_for()
                assert int(frame.locator('.overview-stats dd').first.inner_text().replace(',',''))==len(recordings)
                for view in ['parameters','audio','archive','overview','timeline']:
                    frame.locator('[data-view="'+view+'"]').click()
                    assert frame.locator('#viewContent').inner_text().strip()
                    if view=='audio':
                        assert frame.get_by_role('heading',name='Audio measurements').is_visible()
                    if view=='timeline':
                        assert 'no generation dates' in frame.locator('#viewContent').inner_text()
                frame.locator('[data-view="archive"]').click()
                frame.locator('#filters summary').click()
                frame.locator('#search').fill('__not_a_real_track__')
                assert 'No recordings match' in frame.locator('#viewContent').inner_text()
                frame.locator('#reset').click()
                page.locator('#panelClose').click()
                page.wait_for_function('openTab===null')
                completed.append({'route':prefix,'width':width,'passed':True})
                print(json.dumps(completed[-1]),flush=True)
                context.close()
            browser.close()
        server.shutdown()
    assert not errors, errors
    assert not failures, failures
    assert media_paths and any('/showcase/' in path for path in media_paths)
    allowed = {'/gbr/v2/catalogue.json', '/gbr/v2/research.json', '/gbr/v2/research-fixture.json', '/gbr/v2/hidden/catalogue.json',
               '/gbr/v2/easter-egg.json', '/gbr/v2/library.json', '/gbr/v2/rooms/easter/catalogue.json',
               '/gbr/v2/censorship.json', '/gbr/v2/roster.json'}
    unexpected = {path for path in media_paths if '/showcase/' not in path and path not in allowed}
    assert not unexpected, unexpected
    print(json.dumps({'workflows':completed,'tracks':len(catalogue['tracks']),'hidden_tracks':len(catalogue['easter']['tracks']),
                      'research_records':len(recordings),'javascript_errors':errors,'asset_errors':failures,'media':'synthetic'}))


if __name__ == '__main__':
    main()

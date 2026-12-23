"""Desktop density and phone regression checks against a built site.

Run with --browser /path/to/chromium. Media is synthetic; no uploads or paid
services are used. Animation is throttled only in this software-rendered test.
"""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import threading
import wave

from playwright.sync_api import sync_playwright
from ui_website import Routes, IMAGE, ROOT, route_research


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', type=Path, required=True)
    parser.add_argument('--site', type=Path, default=ROOT / '_site')
    parser.add_argument('--width', type=int, action='append', help='Run only the specified viewport width(s)')
    args = parser.parse_args()
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(44100)
        wav.writeframes(b'\0' * 44100 * 4)

    def media(route):
        if route_research(route):
            return
        if route.request.url.endswith('/gbr/v2/catalogue.json'):
            base = route.request.url.split('/gbr/v2/', 1)[0]
            route.fulfill(json={'format': 'gbr-public-releases-v1', 'tracks': [
                {'id': 'gbr-9-artwork-test', 'displayTitle': 'johnny three fridges', 'composition': '9',
                 'audio': {'sources': {'mp3': base + '/cover-map-test.mp3'}},
                 'artwork_url': base + '/cover-map-test.png'},
            ]}, headers={'Access-Control-Allow-Origin': '*'})
        elif route.request.url.endswith(('.flac', '.mp3')):
            route.fulfill(content_type='audio/wav', body=audio.getvalue(), headers={'Access-Control-Allow-Origin': '*'})
        elif route.request.url.endswith(('.jpg', '.png', '.webp')):
            route.fulfill(content_type='image/png', body=IMAGE)
        else:
            route.fulfill(status=404, body='No published fixture')

    errors, results = [], []
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Routes, directory=str(args.site.resolve()))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(args.browser), headless=True,
                args=['--no-sandbox', '--use-angle=swiftshader'])
            for width, height, density in [(1024,768,1), (1440,900,1), (1920,1080,2), (2560,1440,1), (3840,2160,1), (390,844,1)]:
                if args.width and width not in args.width:
                    continue
                page = browser.new_page(viewport={'width':width,'height':height}, device_scale_factor=density)
                original_covers = set()
                page.on('request', lambda request: original_covers.add(request.url)
                        if '/showcase/' in request.url and request.resource_type == 'image' else None)
                page.add_init_script('const raf=requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>setTimeout(()=>raf(cb),100)')
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.route('https://pub-*.r2.dev/**', media)
                page.goto(f'http://127.0.0.1:{server.server_port}/good-boy-records/')
                page.wait_for_function('typeof tracks!=="undefined" && nodes.length>0 && document.querySelector("#playingCoverScreen").dataset.renderSize')
                page.wait_for_function('tracks.some(t=>GBRGallery.previewFor(artOf(t),SHOWCASE_ROOT))')
                assert len(original_covers) <= 2, original_covers
                sleeve = page.locator('#playingCoverScreen').bounding_box()
                rack = page.locator('.hardware').bounding_box()
                assert sleeve['width'] == sleeve['height']
                assert rack['width'] < width * .4 if width > 900 else rack['width'] == width
                assert rack['y'] + rack['height'] <= height + 2
                if width == 3840:
                    assert sleeve['width'] >= 700 and rack['width'] >= 750
                    assert page.locator('#deskGenreZones').bounding_box()['width'] >= 72
                if width == 1920:
                    # High-DPI alone must not double CSS dimensions.
                    assert sleeve['width'] == 450
                if width < 900:
                    assert sleeve['width'] == 252 and rack['height'] == 88

                # Map zoom must change the neighbouring covers, not the playing sleeve.
                initial_camera = page.evaluate('({...camera})')
                for zoom in [.25, 1.5, 5]:
                    page.evaluate('(z)=>{camera.zoom=camera.targetZoom=z;camera.x=camera.targetX=playingAnchor.x+20;camera.y=camera.targetY=playingAnchor.y-20}', zoom)
                    page.wait_for_function('''()=>Math.abs(parseFloat(ui.playingCoverScreen.style.left)-(playingLayout(ui.stage.clientWidth,ui.stage.clientHeight,viewToScreen(playingAnchor.x,playingAnchor.y)).cover.x+parseFloat(ui.playingCoverScreen.style.getPropertyValue('--playing-cover-size'))/2))<1''')
                    assert page.locator('#playingCoverScreen').bounding_box()['width'] == sleeve['width']
                    assert page.locator('#playingCoverScreen').bounding_box()['height'] == sleeve['height']
                page.evaluate('(state)=>Object.assign(camera,state)', initial_camera)
                page.locator('#artworkOpen').click()
                page.locator('#artworkViewer').wait_for(state='visible')
                fit_width = page.locator('#artworkFull').bounding_box()['width']
                page.locator('#artworkPlus').click()
                assert page.locator('#artworkFull').bounding_box()['width'] > fit_width
                page.locator('#artworkFit').click()
                assert page.locator('#artworkFull').bounding_box()['width'] <= fit_width + 2
                page.keyboard.press('Escape')
                page.locator('#artworkViewer').wait_for(state='hidden')
                assert page.evaluate('camera.targetZoom') == initial_camera['targetZoom']

                if width == 1440:
                    # A late response from the previous track must never change the active lyrics.
                    assert page.evaluate("""async () => {
                      const originalFetch=window.fetch, current=tracks[index];
                      let finishOld;
                      const response=text=>new Response(JSON.stringify({lines:[{text,start:0,end:20}]}));
                      window.fetch=(url,options)=>{
                        if(url==='test-old-lyrics.json')return new Promise(resolve=>finishOld=resolve);
                        if(url==='test-current-lyrics.json')return Promise.resolve(response('Current lyrics'));
                        return originalFetch(url,options);
                      };
                      try{
                        const pending=loadLyrics({...current,lyrics_url:'test-old-lyrics.json'});
                        await loadLyrics({...current,lyrics_url:'test-current-lyrics.json'});
                        finishOld(response('Previous lyrics'));
                        await pending;
                        return lyricLines[0]?.text === 'Current lyrics';
                      }finally{
                        window.fetch=originalFetch;
                        loadLyrics(current);
                      }
                    }""")

                page.locator('#tracksButton').click()
                page.wait_for_function('''()=>{const r=document.querySelector('#sidePanel').getBoundingClientRect();return r.x>=0&&r.right<=innerWidth&&r.bottom<=innerHeight+1}''')
                johnny = page.locator('.track-song-group summary', has_text='Johnny Three Fridges')
                assert johnny.count() == 1 and '8 VERSIONS' in johnny.inner_text()
                assert page.locator('.track-song-group summary .track-art-thumbnail').count() > 10
                panel = page.locator('#sidePanel').bounding_box()
                if width == 3840:
                    assert panel['width'] >= width * .60
                    assert page.locator('.track-song-copy b').first.bounding_box()['height'] >= 32
                page.locator('.track-song-group summary').first.click()
                assert page.locator('.track-version-row:visible').count() > 0
                page.locator('#panelClose').click()
                page.locator('#tracksButton').click();page.locator('.track-filter-details > summary').click()
                page.locator('.drawer-filter-choices details').first.locator('summary').click()
                before = page.evaluate('tracks.filter(isTrackEligible).length')
                page.locator('#drawerFilters input[data-filter-type=cluster]').first.click()
                assert page.evaluate('tracks.filter(isTrackEligible).length') < before
                page.locator('#drawerFilters input[data-filter-type=cluster]').first.click()
                page.locator('#panelClose').click()
                if width >= 1440:
                    # Canvas painting and pointer selection must agree at the
                    # larger density, rather than only scaling the DOM sleeve.
                    target = page.evaluate('''()=>{const r=canvas.getBoundingClientRect();for(const n of nodes){const p=viewToScreen(n.x,n.y);if(p.x<20||p.x>r.width-20||p.y<110||p.y>r.height-90)continue;const hit=hitNode(p.x+r.left,p.y+r.top);if(hit.best?.n.i===n.i&&n.i!==index)return {x:p.x+r.left,y:p.y+r.top,i:n.i}}return null}''')
                    assert target is not None
                    assert page.evaluate('''coverFrame.every(({rect},i)=>coverFrame.slice(i+1).every(other=>!GBRGallery.overlaps(rect,other.rect)))''')
                    page.mouse.click(target['x'], target['y'])
                    page.wait_for_function('index==='+str(target['i']))
                    page.evaluate('camera.zoom=camera.targetZoom=10')
                    assert page.evaluate('GBRGallery.coverSize(camera.zoom,ui.stage.clientWidth,ui.stage.clientHeight)') >= (550 if width == 3840 else 290)
                    assert page.locator('#playingCoverScreen').bounding_box()['width'] == sleeve['width']
                page.locator('#gbrAnalyticsButton').click()
                frame = page.frame_locator('#gbrObservatory iframe')
                frame.locator('.overview-stats').wait_for()
                if width > 900:
                    layout = frame.locator('.analytics-main').bounding_box()
                    assert layout['width'] >= page.locator('#sidePanel').bounding_box()['width'] - 40
                    frame.locator('[data-view="parameters"]').click()
                    controls = frame.locator('.experiment-controls').bounding_box()
                    assert controls['x'] >= 0 and controls['x']+controls['width'] <= width+1
                    assert controls['y'] >= 0 and controls['y']+controls['height'] <= height+1
                page.locator('#panelClose').click()
                page.wait_for_function('openTab===null')
                if width == 3840:
                    # Moving a window to a smaller display must recompute both
                    # geometry and the phone dock, without a reload.
                    page.set_viewport_size({'width':390,'height':844})
                    page.wait_for_function('document.querySelector("#playingCoverScreen").getBoundingClientRect().width===252')
                    assert page.locator('.hardware').bounding_box()['height'] == 88
                results.append({'width':width,'height':height,'density':density,'sleeve':sleeve['width'],'passed':True})
                print(json.dumps(results[-1]), flush=True)
                page.close()
            browser.close()
        server.shutdown()
    assert not errors, errors
    print(json.dumps({'javascript_errors':errors,'viewports':len(results)}))


if __name__ == '__main__':
    main()

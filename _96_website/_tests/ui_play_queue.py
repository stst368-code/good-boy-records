"""Exercise the dates and real playback order in the built public player."""
import argparse
from datetime import date
from functools import partial
from http.server import ThreadingHTTPServer
import io
from pathlib import Path
import re
import threading
from urllib.parse import parse_qs,urlsplit
import wave

from playwright.sync_api import sync_playwright
from ui_website import IMAGE, Routes

ROOT = Path(__file__).resolve().parents[1]


def recording(identifier, title, genre, release=''):
    result = {'id': identifier, 'displayTitle': title, 'duration': 30, 'variant': 'Take 1',
              'audio': {'sources': {'mp3': f'{identifier}-queue.wav'}}, 'artwork_url': 'queue.png',
              'genre': {'parent_genre': genre, 'child_genre': genre,
                        'parent_colour': '#ab7547', 'child_colour': '#ab7547'}}
    if release:
        result['release_date'] = release
    return result


TRACKS = [
    recording('amber', 'Amber', 'Rock', '2026-11-03'),
    recording('brass', 'Brass', 'Jazz', '2026-12-12'),
    recording('coast', 'Coast', 'Folk', '2026-10-02'),
    recording('dust', 'Dust', 'Rock', '2026-11-10'),
    recording('ember', 'Ember', 'Jazz'),
]
RELEASES = {'amber': '2026-09-01', 'brass': '2026-12-12', 'coast': '2026-10-02', 'dust': '2026-11-10'}
BY_ID = {track['id']: track for track in TRACKS}


def day(iso):
    return (date.fromisoformat(iso) - date(1970, 1, 1)).days


def drag(page, start, end, touch):
    x, y = start
    if not touch:
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(*end, steps=8)
        page.mouse.up()
        return
    cdp = page.context.new_cdp_session(page)
    cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y}]})
    for i in range(1, 9):
        point = {'x': x + (end[0]-x)*i/8, 'y': y + (end[1]-y)*i/8}
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [point]})
    cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    cdp.detach()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', required=True)
    args = parser.parse_args()
    raw = io.BytesIO()
    with wave.open(raw, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(b'\0' * 16000 * 2 * 30)

    def media(route):
        url = route.request.url
        if url.endswith('/catalogue.json'):
            route.fulfill(json={'format': 'gbr-sonic-catalogue-v1', 'tracks': TRACKS})
        elif url.endswith('/queue.png'):
            route.fulfill(content_type='image/png', body=IMAGE)
        else:
            audio=raw.getvalue()
            requested=re.fullmatch(r'bytes=(\d+)-(\d*)',route.request.headers.get('range',''))
            if requested:
                lo=int(requested[1]);hi=min(len(audio)-1,int(requested[2]) if requested[2] else len(audio)-1)
                route.fulfill(status=206,content_type='audio/wav',body=audio[lo:hi+1],headers={
                    'Accept-Ranges':'bytes','Content-Range':f'bytes {lo}-{hi}/{len(audio)}'})
            else:route.fulfill(content_type='audio/wav',body=audio,headers={'Accept-Ranges':'bytes'})

    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Routes, directory=str(ROOT / '_site'))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=args.browser, headless=True,
                                       args=['--no-sandbox', '--autoplay-policy=no-user-gesture-required'])
            for width, height in [(1440, 1000), (390, 844), (320, 568)]:
                mobile = width < 600
                page = browser.new_page(viewport={'width': width, 'height': height}, has_touch=mobile, is_mobile=mobile)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.add_init_script('const raf=requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>setTimeout(()=>raf(cb),35)')
                for pattern in ['**/catalogue.json', '**/*-queue.wav', '**/queue.png']:
                    page.route(pattern, media)
                page.route('https://pub-*.r2.dev/**', lambda route: route.fulfill(
                    json={'format': 'gbr-public-releases-v1', 'tracks': []}, headers={'Access-Control-Allow-Origin': '*'}))
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.wait_for_function('tracks.length===5 && audio.readyState>=1')
                # Opening a normal page selects a different track but never starts it.
                first_opened=page.evaluate('tracks[index].id')
                assert page.evaluate('audio.paused')
                page.reload()
                page.wait_for_function('tracks.length===5 && audio.readyState>=1')
                assert page.evaluate('audio.paused') and page.evaluate('tracks[index].id')!=first_opened
                page.evaluate("window.GBRReleaseDates.amber='2026-09-01'")
                nav = page.locator('#utilityNav button:visible')
                assert all(0 <= (b := item.bounding_box())['x'] and b['x'] + b['width'] <= width + 1
                           for item in nav.all())
                assert page.locator('#rackLinks button').all_text_contents() == [
                    'Story', 'How it’s made', 'Analytics', 'Tracks & queue', 'Share', 'Staff Entry',
                ]
                page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
                expected_link = page.evaluate('currentShareUrl()')
                page.locator('#shareButton').click()
                page.wait_for_function('document.getElementById("shareButton").textContent === "Copied"')
                assert page.evaluate('navigator.clipboard.readText()') == expected_link
                assert page.evaluate('openTab === null')

                def show_pane(name):
                    if mobile:
                        page.locator(f'[data-library-pane="{name}"]').click()

                page.locator('#tracksButton').click();page.locator('.track-filter-details > summary').click()
                lower = page.get_by_role('slider', name='Release date from')
                upper = page.get_by_role('slider', name='Release date to')
                assert lower.get_attribute('min') == str(day('2026-09-01'))
                assert upper.get_attribute('max') == str(day('2026-12-12'))
                assert lower.get_attribute('aria-valuetext') in ('1 Sep 2026', '1 Sept 2026')
                assert upper.get_attribute('aria-valuetext') == '12 Dec 2026'
                assert page.locator('#filterEligibleCount').inner_text() == '5 / 5'
                lower.press('End')
                assert lower.input_value() == upper.input_value()
                assert page.locator('#filterEligibleCount').inner_text() == '1 / 5'
                upper.press('Home')
                assert upper.input_value() == lower.input_value()
                page.locator('#releaseDateClear').click()
                assert page.locator('#filterEligibleCount').inner_text() == '5 / 5'
                slider = page.locator('#releaseRange').bounding_box()
                left, middle = slider['x']+13, slider['y']+slider['height']/2
                drag(page, (left, middle), (left+(slider['width']-26)*.17, middle), mobile)
                assert int(lower.input_value()) > day('2026-09-01'), (width, lower.input_value())
                lower.fill(str(day('2026-10-02')))
                upper.fill(str(day('2026-11-10')))
                assert page.locator('#filterEligibleCount').inner_text() == '2 / 5'
                show_pane('queue')
                assert page.locator('#tracksButton').get_attribute('aria-expanded') == 'true'
                assert page.locator('#queueMode').inner_text() == 'Autoplay · follows filters'
                if mobile:
                    assert page.locator('#sidePanel').evaluate('sheet=>{'
                        'const rack=document.querySelector("#rackCollapse").getBoundingClientRect();'
                        'const rect=sheet.getBoundingClientRect(),x=rack.x+rack.width/2,y=rack.y+rack.height/2;'
                        'return x<rect.left||x>rect.right||y<rect.top||y>rect.bottom'
                        '||sheet.contains(document.elementFromPoint(x,y));}')

                def queued():
                    return page.locator('#queueList .queue-row').evaluate_all('rows=>rows.map(row=>row.dataset.queueId)')

                def selected():
                    return page.evaluate('tracks[index].id')

                assert set(queued()) == {'coast', 'dust'} - {selected()}
                assert page.locator('#drawerTracks').is_visible() is not mobile
                if mobile:
                    page.locator('#mobileMixToggle').click()
                    assert page.locator('#mobileCensor').is_visible()
                    assert page.locator('#mobileDjKristoff').is_visible()
                    page.locator('#mobilePlayerToggle').click()
                    assert page.locator('#play').is_visible()
                    page.locator('#tracksButton').click()
                show_pane('tracks')
                page.locator('#releaseDateClear').click()
                show_pane('queue')
                order = page.locator('#queueSort')
                expected = set(BY_ID) - {selected()}
                assert set(queued()) == expected and len(queued()) == len(expected)
                order.select_option('newest')
                assert queued() == sorted(expected, key=lambda key: RELEASES.get(key,''), reverse=True)
                order.select_option('oldest')
                assert queued() == sorted(expected, key=lambda key: RELEASES.get(key,'~'))
                order.select_option('title')
                assert queued() == sorted(expected)
                order.select_option('genre')
                assert queued() == sorted(expected, key=lambda key: (BY_ID[key]['genre']['parent_genre'], key))
                order.select_option('shuffle')
                assert set(queued()) == expected and len(queued()) == len(expected)
                assert page.locator('#shuffle').get_attribute('aria-pressed') == 'true'
                order.select_option('order')
                assert queued() == page.evaluate('tracks.filter(t=>t!==tracks[index]).map(t=>t.id)')

                if width >= 390:
                    page.locator('#queueList').evaluate('e=>e.scrollTop=0')
                    first = page.locator('#queueList .queue-grip').first
                    third = page.locator('#queueList .queue-row').nth(2)
                    first.scroll_into_view_if_needed()
                    f, t = first.bounding_box(), third.bounding_box()
                    x, y, dest = f['x']+f['width']/2, f['y']+f['height']/2, t['y']+t['height']*.75
                    before = queued()
                    drag(page, (x, y), (x, dest), mobile)
                    assert queued() == before[1:3] + before[:1] + before[3:], (width, before, queued())
                    assert order.input_value() == 'custom'

                before = queued()
                page.locator('#queueList .queue-grip').first.press('ArrowDown')
                assert queued() == [before[1], before[0], *before[2:]]
                first, second = queued()[:2]
                page.locator('#panelClose').click()
                page.locator('#next').click()
                page.wait_for_function('id=>tracks[index].id===id && audio.src.includes(id+"-queue.wav")', arg=first)
                page.evaluate("audio.dispatchEvent(new Event('ended'))")
                page.wait_for_function('id=>tracks[index].id===id && audio.src.includes(id+"-queue.wav")', arg=second)
                page.locator('#prev').click()
                assert selected() == first
                page.locator('#tracksButton').click()
                show_pane('queue')
                assert queued()[0] == second
                page.locator('#queueClear').click()
                assert not queued()
                show_pane('tracks')
                choices = [track for track in TRACKS if track['id'] != selected()][:2]
                for track in [*choices, choices[0]]:
                    page.locator('#trackSearch').fill(track['displayTitle'])
                    page.get_by_role('button', name=f"Queue {track['displayTitle']} (Take 1) next").click()
                show_pane('queue')
                assert queued() == [track['id'] for track in choices]
                page.locator('#queueList [data-queue-remove]').last.click()
                assert queued() == [choices[0]['id']]
                page.locator('#queueList [data-queue-play]').first.click()
                assert selected() == choices[0]['id'] and not queued()
                page.evaluate("audio.dispatchEvent(new Event('ended'))")
                assert selected() == choices[0]['id']
                page.locator('#panelClose').click()
                if mobile:page.locator('#mobileMixToggle').click()
                assert page.get_by_label('Playback speed').count()==0
                assert page.evaluate('audio.playbackRate')==1
                page.wait_for_function('audio.readyState>=1')
                page.evaluate("playbackQueue.restore(['dust','coast','dust']);audio.pause();audio.currentTime=9;setLamp(.7);setFxSensitivity(.62);setCensorMode('corporate');setKristoff(true)")
                page.wait_for_function('!audio.seeking && Math.abs(audio.currentTime-9)<.05')
                expected_queue=page.evaluate('playbackQueue.items.slice()')
                expected_link=page.evaluate('currentShareUrl()')
                settings=parse_qs(urlsplit(expected_link).fragment)
                assert settings['p']==['9.0'] and 'r' not in settings,expected_link
                page.locator('#shareButton').click()
                page.wait_for_function('async expected=>await navigator.clipboard.readText()===expected',arg=expected_link)
                shared=page.evaluate('navigator.clipboard.readText()')
                page.evaluate("localStorage.setItem('gbr:playback-speed','80');localStorage.removeItem('gbr-censor-mode');localStorage.removeItem('gbr-dj-kristoff')")
                page.goto(shared+'&r=120')
                page.wait_for_function('audio.readyState>=1 && Math.abs(audio.currentTime-9)<.05')
                assert selected()==choices[0]['id'] and page.evaluate('playbackQueue.items')==expected_queue
                assert page.evaluate('[audio.paused,audio.playbackRate,censorMode,lamp,fxSensitivity]')==[True,1,'corporate',.7,.62]
                assert page.locator('#djKristoff').get_attribute('aria-pressed')=='true'
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                assert not errors, errors
                page.close()
                print(f'Passed direct share, release range, sorted unique queue, and playback at {width}px', flush=True)
            browser.close()
        server.shutdown()


if __name__ == '__main__':
    main()

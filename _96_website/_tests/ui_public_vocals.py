"""Exercise the built public player, both lyric rows and its hardware switch."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import io
import json
import math
from pathlib import Path
import struct
import sys
import threading
import wave
from playwright.sync_api import sync_playwright
from ui_website import Routes,IMAGE

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from build import build


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);parser.add_argument('--screenshots',type=Path);parser.add_argument('--skip-build',action='store_true')
    args=parser.parse_args()
    if not args.skip_build:build(ROOT)
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000)
        audio.writeframes(b''.join(struct.pack('<h',int(8000*math.sin(2*math.pi*330*i/16000))) for i in range(16000*30)))
    words=[{'text':'fuck','start':.1,'end':25},{'text':'(death)','start':.2,'end':25}]
    track={'id':'vocal-fixture','song_id':13,'composition':'13','displayTitle':'Lead and echo','duration':30,
           'audio':{'sources':{'mp3':'fixture.wav'}},'lyrics_url':'fixture.lyrics.json','artwork_url':'fixture.png',
           'genre':{'parent_genre':'Hip-Hop & Rap','child_genre':'Boom bap','parent_colour':'#b47c50','child_colour':'#b47c50'}}
    def media(route):
        url=route.request.url
        if url.endswith('/fixture.wav'):route.fulfill(content_type='audio/wav',body=buffer.getvalue())
        elif url.endswith('/fixture.lyrics.json'):route.fulfill(json={'lines':[{'start':.1,'end':25,'words':words}]})
        elif url.endswith('/fixture.png'):route.fulfill(content_type='image/png',body=IMAGE)
        elif url.endswith('/catalogue.json'):route.fulfill(json={'format':'gbr-sonic-catalogue-v1','trackCount':1,'tracks':[track]})
        else:route.continue_()
    def remote(route):
        route.fulfill(json={'format':'gbr-public-releases-v1','tracks':[]},headers={'Access-Control-Allow-Origin':'*'})
    errors=[]
    with ThreadingHTTPServer(('127.0.0.1',0),partial(Routes,directory=str(ROOT/'_site'))) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
            page=browser.new_page()
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.add_init_script('const raf=requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>setTimeout(()=>raf(cb),40)')
            page.route('**/fixture.*',media);page.route('**/catalogue.json',media);page.route('https://pub-*.r2.dev/**',remote)
            for width,height in [(1440,1000),(390,844),(844,390),(932,430)]:
                page.set_viewport_size({'width':width,'height':height})
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.wait_for_function('()=>tracks.length===1&&lyricLanes.secondary.items.length===1')
                page.evaluate('()=>{camera.x=camera.targetX=playingAnchor.x;camera.y=camera.targetY=playingAnchor.y;camera.zoom=camera.targetZoom=1}')
                page.wait_for_function('()=>{const r=document.getElementById("lyric").getBoundingClientRect();return r.width>0&&r.x>=0&&r.right<=innerWidth&&r.y>=0&&r.bottom<=innerHeight}')
                mobile=page.evaluate('GBRDisplay.mobile')
                dial=page.locator('#deskCensor')
                off=page.locator('.censor-dial:has(#mobileCensor) [data-censor-detent=none]')
                profanity=page.locator('.censor-dial:has(#mobileCensor) [data-censor-detent=profanity]')
                corporate=page.locator('.censor-dial:has(#mobileCensor) [data-censor-detent=corporate]')
                if mobile:
                    page.locator('#mobileMixToggle').click()
                    off.click()
                    assert off.get_attribute('aria-pressed')=='true'
                else:
                    dial.press('Home')
                    assert dial.get_attribute('aria-valuetext')=='Off'
                if mobile:page.locator('#mobilePlayerToggle').click()
                page.locator('#play').click();page.wait_for_function('()=>!audio.paused&&audio.currentTime>.3')
                if mobile:page.locator('#mobileMixToggle').click()
                page.evaluate('updateLyrics(true)')
                assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='fuck'
                assert page.locator('[data-vocal-lane=secondary] .word').inner_text()=='death'
                before=page.evaluate('audio.currentTime')
                page.evaluate("()=>{window.events={pause:0,seeking:0,loadstart:0};for(const event of Object.keys(events))audio.addEventListener(event,()=>events[event]++)}")
                (profanity if mobile else dial).click()
                page.wait_for_function('()=>censorEnabled&&liveCensor.enabled&&liveCensor.input.gain.value<.01')
                assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='####'
                page.wait_for_timeout(150)
                assert page.evaluate('audio.currentTime')>before
                assert page.evaluate('events')=={'pause':0,'seeking':0,'loadstart':0}
                assert dial.get_attribute('aria-valuetext')=='Profanity'
                assert profanity.get_attribute('aria-pressed')=='true'
                assert page.locator('[data-vocal-lane=secondary] .word').inner_text()=='death'
                if mobile:
                    corporate.click()
                else:
                    dial.press('ArrowRight')
                page.wait_for_function("censorMode==='corporate'&&liveCensor.mode==='corporate'")
                assert dial.get_attribute('aria-valuetext')=='Corporate'
                assert corporate.get_attribute('aria-pressed')=='true'
                assert page.locator('[data-vocal-lane=secondary] .word').inner_text()=='#####'
                if mobile:
                    off.click()
                else:
                    dial.press('Home')
                page.wait_for_function('()=>!censorEnabled&&liveCensor.input.gain.value>.99')
                assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='fuck'
                if mobile:
                    toggle=page.locator('#mobileDjKristoff')
                    toggle.press('Space')
                    assert toggle.get_attribute('aria-pressed')=='true'
                    assert page.locator('#djKristoff').get_attribute('aria-pressed')=='true'
                    assert page.evaluate("localStorage.getItem('gbr-dj-kristoff')")=='true'
                    toggle.click()
                    assert toggle.get_attribute('aria-pressed')=='false'
                else:
                    dial.hover();page.mouse.wheel(0,-30)
                    page.wait_for_function("censorMode==='profanity'")
                    knob=dial.bounding_box();x=knob['x']+knob['width']/2;y=knob['y']+knob['height']/2
                    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y-60,steps=6);page.mouse.up()
                    page.wait_for_function("censorMode==='corporate'")
                    dial.press('Home');page.wait_for_function('liveCensor.input.gain.value>.99')
                assert not page.evaluate('audio.paused'),(width,page.evaluate('({currentTime:audio.currentTime,duration:audio.duration,events})'))
                assert page.evaluate('events')=={'pause':0,'seeking':0,'loadstart':0}
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
                if args.screenshots:
                    args.screenshots.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(args.screenshots/f'public-vocals-{width}.png'))
            browser.close()
        server.shutdown()
    assert not errors,errors
    print(json.dumps({'passed':True,'checks':['built desktop and phone player','hardware censor controls','two independent lyric rows','masked lyrics','live audio mask','no interruption or restart']}))


if __name__=='__main__':main()

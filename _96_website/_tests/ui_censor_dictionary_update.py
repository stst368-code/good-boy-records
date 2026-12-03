"""A verified public dictionary update clears legacy flags while the same audio keeps playing."""
import argparse
from functools import partial
from hashlib import sha256
from http.server import ThreadingHTTPServer
import io,json,math,struct,sys,threading,wave
from pathlib import Path
from playwright.sync_api import sync_playwright
from ui_website import Routes,IMAGE
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT.parent))
from _gbr_censorship import baseline,runtime,canonical


def main():
    p=argparse.ArgumentParser();p.add_argument('--browser',required=True);args=p.parse_args()
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as a:
        a.setnchannels(1);a.setsampwidth(2);a.setframerate(16000);a.writeframes(b''.join(struct.pack('<h',int(7000*math.sin(2*math.pi*330*i/16000))) for i in range(16000*15)))
    data=runtime(baseline());data['revision']='a'*64
    for entry in data['entries']:
        if entry['normalised']=='fuck':entry['enabled']=False
    raw=canonical(data).encode();digest=sha256(raw).hexdigest();key='gbr/v2/censorship/'+digest+'.json'
    manifest={'version':3,'revision':data['revision'],'sha256':digest,'key':key}
    track={'id':'dictionary-fixture','song_id':13,'composition':'13','displayTitle':'Same recording','duration':15,'audio':{'sources':{'mp3':'fixture.wav'}},'lyrics_url':'fixture.lyrics.json','artwork_url':'fixture.png','genre':{'parent_genre':'Hip-Hop & Rap','child_genre':'Boom bap'}}
    held=[];counts={'manifest':0,'asset':0};errors=[]
    def remote(route):
        url=route.request.url
        if url.endswith('/censorship.json'):counts['manifest']+=1;held.append(route)
        elif url.endswith('/'+key):counts['asset']+=1;route.fulfill(body=raw,content_type='application/json',headers={'Access-Control-Allow-Origin':'*'})
        else:route.fulfill(json={'format':'gbr-public-releases-v1','tracks':[]},headers={'Access-Control-Allow-Origin':'*'})
    def media(route):
        url=route.request.url
        if url.endswith('/fixture.wav'):route.fulfill(content_type='audio/wav',body=buffer.getvalue())
        elif url.endswith('/fixture.lyrics.json'):route.fulfill(json={'lines':[{'start':.1,'end':14,'words':[{'text':'fuck','start':.1,'end':14,'censor':True}]}]})
        elif url.endswith('/fixture.png'):route.fulfill(content_type='image/png',body=IMAGE)
        elif url.endswith('/catalogue.json'):route.fulfill(json={'format':'gbr-sonic-catalogue-v1','trackCount':1,'tracks':[track]})
        else:route.continue_()
    with ThreadingHTTPServer(('127.0.0.1',0),partial(Routes,directory=str(ROOT/'_site'))) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required']);page=browser.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:errors.append(str(e)))
            page.route('**/fixture.*',media);page.route('**/catalogue.json',media);page.route('https://pub-*.r2.dev/**',remote)
            page.goto(f'http://127.0.0.1:{server.server_port}/',wait_until='domcontentloaded');page.wait_for_function('tracks.length===1&&lyricLanes.primary.items.length===1')
            page.locator('#deskCensor').press('Home');page.locator('#deskCensor').press('ArrowRight');page.locator('#play').click();page.wait_for_function('audio.currentTime>.2&&liveCensor.input.gain.value<.01')
            assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='####';assert len(held)==1
            page.evaluate("()=>{window.events={pause:0,seeking:0,loadstart:0};for(const e of Object.keys(events))audio.addEventListener(e,()=>events[e]++)}");before=page.evaluate('audio.currentTime')
            held[0].fulfill(json=manifest,headers={'Access-Control-Allow-Origin':'*'})
            page.wait_for_function("GBRCensorDictionary.revision==='"+data['revision']+"'&&liveCensor.input.gain.value>.99")
            assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='fuck'
            assert page.evaluate('events')=={'pause':0,'seeking':0,'loadstart':0};assert not page.evaluate('audio.paused') and page.evaluate('audio.currentTime')>before
            page.evaluate('async()=>{await Promise.all([GBRCensor.loadPublicDictionary(),GBRCensor.loadPublicDictionary()])}');assert counts=={'manifest':1,'asset':1}
            assert not errors,errors;browser.close()
        server.shutdown()
    print(json.dumps({'passed':True,'checks':['SHA256 verification','one startup update','legacy automatic flags cleared','both lyric/audio caches refreshed','uninterrupted playback']}))


if __name__=='__main__':main()

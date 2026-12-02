"""A real AudioContext masks words while toggles leave the media clock running."""
import argparse
import base64
import io
import json
import math
from pathlib import Path
import struct
import wave
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);args=parser.parse_args()
    data=io.BytesIO()
    with wave.open(data,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000)
        audio.writeframes(b''.join(struct.pack('<h',int(8000*math.sin(2*math.pi*330*i/16000))) for i in range(16000*5)))
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox','--autoplay-policy=no-user-gesture-required'])
        page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_content('<audio id="testAudio"></audio>')
        page.add_script_tag(path=str(ROOT/'censor-words.js'));page.add_script_tag(path=str(ROOT/'vocal-censor.js'))
        page.evaluate("""async src=>{
          window.media=document.getElementById('testAudio');media.src=src;media.volume=.4;
          window.context=new AudioContext();const output=context.createGain();output.connect(context.destination);
          window.censor=GBRCensor.connect({audio:media,context,source:context.createMediaElementSource(media),output});
          censor.setWords([{text:'fuck',start:.2,end:3}]);
          await context.resume();await media.play();
          window.counts={pause:0,seeking:0,loadstart:0};
          for(const event of Object.keys(counts))media.addEventListener(event,()=>counts[event]++);
        }""",'data:audio/wav;base64,'+base64.b64encode(data.getvalue()).decode())
        page.wait_for_function('()=>media.currentTime>.3')
        before=page.evaluate('media.currentTime')
        page.evaluate('()=>{for(let i=0;i<20;i++)censor.setEnabled(i%2===1);censor.setEnabled(true)}')
        page.wait_for_function('()=>censor.input.gain.value<.01')
        page.wait_for_timeout(250)
        assert page.evaluate('media.currentTime')>before+.1
        assert page.evaluate('counts')=={'pause':0,'seeking':0,'loadstart':0}
        assert not page.evaluate('media.paused')
        page.evaluate('censor.setEnabled(false)')
        page.wait_for_function('()=>censor.input.gain.value>.99')
        page.evaluate("censor.setWords([{text:'death',start:.1,end:4}]);censor.setMode('profanity')")
        page.wait_for_function('censor.input.gain.value>.99')
        page.evaluate("censor.setMode('corporate')")
        page.wait_for_function('censor.input.gain.value<.01')
        page.evaluate("censor.setWords([{text:'kick',start:.1,end:1.5},{text:'the',start:1.5,end:2.5},{text:'bucket',start:2.5,end:4}])")
        page.wait_for_function('censor.input.gain.value<.01')
        page.evaluate("censor.setMode('none')")
        page.wait_for_function('censor.input.gain.value>.99')
        assert page.evaluate('counts')=={'pause':0,'seeking':0,'loadstart':0}
        assert page.evaluate('GBRCensor.display({text:"Scunthorpe"},true)')=='Scunthorpe'
        assert page.evaluate('GBRCensor.display({text:"FUCK!",censor_override:"never"},true)')=='FUCK!'
        assert not errors,errors
        page.evaluate('()=>{media.pause();censor.dispose();context.close()}');browser.close()
    print(json.dumps({'passed':True,'checks':['real audio clock','20 live toggles','gain mask','no seek or restart','normal audio restored','context overrides']}))


if __name__=='__main__':main()

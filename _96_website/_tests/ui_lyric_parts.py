"""The actual public player advances through manually timed word components."""
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',required=True);args=parser.parse_args()
    template=(ROOT/'_templates/landscape.html').read_text()
    functions=template[template.index('function updateLyrics('):template.index('function syncCensor()')]
    style=template.split('<style id="lyric-part-highlighting">',1)[1].split('</style>',1)[0]
    word={'text':'built','start':1,'end':2,'parts':[{'text':'b','start':0,'end':.1},{'text':'uil','start':.1,'end':.9,'emphasis':180},{'text':'t','start':.9,'end':1}]}
    data=[{'text':'built','start':1,'end':2,'words':[word]}]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox'])
        page=browser.new_page()
        page.set_content('<style>:root{--accent-rgb:220,170,80}.lyrics{font:30px sans-serif;width:360px}'+style+'</style><div class="lyrics" id="lyric"></div>')
        page.add_script_tag(path=str(ROOT/'lyric-presentation.js'))
        page.add_script_tag(path=str(ROOT/'censor-words.js'));page.add_script_tag(path=str(ROOT/'vocal-censor.js'))
        page.add_script_tag(content="const tracks=[],index=0;const ui={lyric:document.getElementById('lyric')},audio={currentTime:0};let censorEnabled=false;let lyricLines="+json.dumps(data)+";let lyricLanes=GBRLyrics.lanes(lyricLines);"+functions)
        for seconds,expected in [(1.05,[50,0,0]),(1.5,[100,50,0]),(1.95,[100,100,50])]:
            page.evaluate('t=>{audio.currentTime=t;updateLyrics()}',seconds)
            values=page.locator('.word-part').evaluate_all("parts=>parts.map(p=>parseFloat(p.style.getPropertyValue('--part-progress')))")
            assert len(values)==3 and all(abs(a-b)<.01 for a,b in zip(values,expected)),(seconds,values)
            assert page.locator('.word').inner_text()=='built'
        page.evaluate('audio.currentTime=1.91;updateLyrics()')
        assert float(page.locator('#lyric .word-part[data-part="1"]').first.evaluate("e=>e.style.getPropertyValue('--part-brightness')"))>1.6
        page.evaluate('audio.currentTime=1.5;updateLyrics()')
        mid=page.locator('#lyric .word-part[data-part="1"]').first
        assert float(mid.evaluate("e=>e.style.getPropertyValue('--part-brightness')"))>1
        assert page.locator('#lyric .word-part[data-part="0"]').first.evaluate("e=>e.style.getPropertyValue('--part-brightness')")=='1.000'
        assert page.locator('.word-part').first.evaluate("p=>getComputedStyle(p).backgroundImage").startswith('linear-gradient')
        assert page.locator('.word-part').first.evaluate("p=>getComputedStyle(p).color")=='rgba(0, 0, 0, 0)'
        page.evaluate("""()=>{audio.duration=14;lyricLines=[{text:'gangster of',start:1,end:3,words:[{text:'gangster',start:1,end:2},{text:'of',start:2.5,end:3}]},{text:'fluff',start:10,end:11,words:[{text:'fluff',start:10,end:11}]},{text:'(echo)',start:10,end:11,words:[{text:'(echo)',start:10,end:11}]}];lyricLanes=GBRLyrics.lanes(lyricLines);}""")
        for seconds,opacity in [(.5,0),(1.5,1),(2.25,1),(2.49,1),(2.5,1),(6.15,.5),(9.3,0),(9.9,0),(10,1),(12.1,0)]:
            page.evaluate('t=>{audio.currentTime=t;updateLyrics()}',seconds)
            actual=page.locator('[data-vocal-lane=primary]').evaluate('e=>Number(e.style.opacity)')
            assert abs(actual-opacity)<.0001,(seconds,actual,opacity)
            if seconds==1.5:assert abs(float(page.locator('[data-vocal-lane=primary] .word-part').first.evaluate("e=>parseFloat(e.style.getPropertyValue('--part-progress'))"))-50)<.01
            if seconds in (2.25,2.49,9.3,9.9):assert page.locator('.word.current').count()==0
        assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='fluff'
        assert page.locator('[data-vocal-lane=secondary] .word').inner_text()=='echo'
        page.evaluate("()=>{lyricLines=[{words:[{text:'fuck',start:1,end:2},{text:'(shit)',start:1.2,end:2}]}];lyricLanes=GBRLyrics.lanes(lyricLines);audio.currentTime=1.5;censorEnabled=true;updateLyrics(true)}")
        assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='####'
        assert page.locator('[data-vocal-lane=secondary] .word').inner_text()=='####'
        page.evaluate("()=>{censorEnabled=false;updateLyrics(true)}")
        assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='fuck'
        page.evaluate("""()=>{censorEnabled=false;lyricLanes=GBRLyrics.lanes([{words:[{text:'Hello,',start:1,end:2,parts:[{text:'Hel',start:0,end:.5},{text:'lo,',start:.5,end:1}]},{text:'world.',start:2,end:3},{text:'Really?',start:3,end:4},{text:'Yes!',start:4,end:5}]}]);audio.currentTime=1.5;updateLyrics(true)}""")
        assert page.locator('[data-vocal-lane=primary] .word').inner_text()=='Hello'
        assert page.locator('.word-part').all_text_contents()==['Hel','lo']
        for time,text in [(2.5,'world'),(3.5,'Really?'),(4.5,'Yes!')]:
            page.evaluate('t=>{audio.currentTime=t;updateLyrics()}',time)
            assert page.locator('[data-vocal-lane=primary] .word').inner_text()==text
        browser.close()
    print(json.dumps({'passed':True,'checks':['public player word parts','slow middle highlight','original spelling','rendered CSS']}))


if __name__=='__main__':main()

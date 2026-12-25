"""Responsive player geometry and backing expiry must also work after seeks."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node.js required for player checks')
class PlayerPresentationTest(unittest.TestCase):
    def run_js(self, source, file, *, lyrics=False):
        subprocess.run(['node', '-e', ("require(require('node:path').join(require('node:path').dirname(process.argv[1]),'lyric-presentation.js'));" if lyrics else '')+source, str(ROOT / file)], check=True)

    def test_guide_and_analytics_density_without_lyric_player(self):
        self.run_js("""
const assert=require('node:assert/strict');global.window=global;
const properties=new Map();let resize;
global.addEventListener=(name,cb)=>{resize=cb};
global.document={documentElement:{dataset:{},style:{setProperty:(key,value)=>properties.set(key,value)}}};
global.innerWidth=3840;global.innerHeight=2160;require(process.argv[1]);
assert.equal(GBRDisplay.scale,2);assert.equal(properties.get('--display-width'),'1920px');
assert.equal(properties.get('--display-height'),'1080px');
assert.ok(!properties.has('--playing-cover-size'));
global.innerWidth=390;global.innerHeight=844;resize();
assert.equal(GBRDisplay.scale,1);assert.equal(properties.get('--display-width'),'390px');
assert.equal(document.documentElement.dataset.playerLayout,'portrait');
""", 'display.js')

    def test_vocal_deadlines_include_overlapping_primary_lines(self):
        self.run_js("""
const assert=require('node:assert/strict');require(process.argv[1]);
const line=(text,start,end,backing=false)=>({words:[{text,start,end,backing}]});
const {lanes,frame}=GBRLyrics;
let data=lanes([line('lead',0,2),line('echo',1,4,true),line('next lead',3,6),line('later lead',10,12),line('later echo',20,21,true)]);
assert.equal(data.secondary.lines[0].display_end,6);
assert.equal(frame(data.secondary.items,3.5).opacity,1);
assert.equal(frame(data.secondary.items,6).opacity,0);
assert.equal(frame(data.secondary.items,15).opacity,0);
// Seeking back recreates the same result without timer state.
assert.equal(frame(data.secondary.items,3.5).opacity,1);
assert.ok(frame(data.secondary.items,5).opacity>0);
data=lanes([line('echo',1,2,true),line('next lead',3,8),line('new echo',4,5,true)]);
assert.equal(data.secondary.lines[0].display_end,4);
assert.equal(frame(data.secondary.items,4).line,1);
data=lanes([line('one',1,2),line('two',2.8,3),line('echo',1,2,true)]);
assert.equal(frame(data.primary.items,2.7).opacity,1);
assert.equal(frame(data.secondary.items,3).opacity,0);
assert.equal(frame(data.primary.items,.5).opacity,0);
""", 'lyric-presentation.js')

    def test_word_fill_and_emphasis_release(self):
        self.run_js("""
const assert=require('node:assert/strict');require(process.argv[1]);
const {visualParts,partVisual}=GBRLyrics;
const [plain]=visualParts({text:'hello'});
assert.equal(partVisual(plain,2.5,2,3).progress,.5);
assert.equal(partVisual(plain,3,2,3).progress,1);
const part={text:'hel',start:0,end:.5,emphasis:180};
assert.ok(partVisual(part,2.49,2,3).brightness>1.7);
assert.ok(partVisual(part,2.51,2,3).brightness>1.7);
assert.equal(partVisual(part,2.67,2,3).brightness,1);
""", 'lyric-presentation.js')

    def test_mobile_lanes_are_clear_of_art_and_dock(self):
        self.run_js("""
const assert=require('node:assert/strict');global.window=global;
let resize;global.addEventListener=(name,cb)=>{resize=cb};
global.document={documentElement:{dataset:{},style:{setProperty(){}}}};
global.innerWidth=1440;global.innerHeight=1000;require(process.argv[1]);
assert.equal(GBRDisplay.coverSize,450);
for(const [width,height] of [[390,844],[320,568],[667,375],[844,390],[932,430],[1024,600]]){
  global.innerWidth=width;global.innerHeight=height;resize();
  assert.ok(GBRDisplay.mobile);
  const top=GBRDisplay.landscape?84:74,bottom=GBRDisplay.landscape?82:164;
  const {cover:c,lyrics:l,bounds:b}=GBRDisplay.layout(width,height,{x:width/2,y:height/2},{top,bottom});
  assert.ok(b.x>=0&&b.y>=top&&b.x+b.width<=width&&b.y+b.height<=height-bottom,JSON.stringify({width,height,c,l,b}));
  assert.ok(c.x+c.width<=l.x||c.y+c.height<=l.y);
  assert.equal(l.height,GBRDisplay.landscape?120:94);
}
global.innerWidth=844;global.innerHeight=320;resize();
const anchor={x:422,y:160};
const closed=GBRDisplay.layout(844,320,anchor,{top:35,bottom:31});
const controls=GBRDisplay.layout(844,320,anchor,{top:35,bottom:176});
assert.ok(closed.cover.width>=170&&closed.lyrics.height===120);
assert.ok(controls.cover.width<closed.cover.width&&controls.lyrics.height<closed.lyrics.height);
assert.equal(controls.lyrics.height,controls.leadHeight+controls.backingHeight);
assert.ok(controls.bounds.y>=35&&controls.bounds.y+controls.bounds.height<=320-176);
global.innerWidth=1920;global.innerHeight=1080;global.devicePixelRatio=2;resize();
assert.equal(GBRDisplay.coverSize,450);assert.equal(GBRDisplay.scale,1);
global.innerWidth=3840;global.innerHeight=2160;resize();assert.equal(GBRDisplay.coverSize,900);
""", 'display.js', lyrics=True)

    def test_camera_pan_moves_featured_cover_with_galaxy_and_zoom_scales(self):
        self.run_js("""
const assert=require('node:assert/strict');global.window=global;
global.addEventListener=()=>{};
global.document={documentElement:{dataset:{},style:{setProperty(){}}}};
global.innerWidth=390;global.innerHeight=844;require(process.argv[1]);
for(const [w,h] of [[390,844],[844,390],[1920,1080]]){
  global.innerWidth=w;global.innerHeight=h;
  const opts={top:35,bottom:130,worldAnchored:true};
  const initial=GBRDisplay.layout(w,h,{x:w/2,y:h/2},opts);
  const moved=GBRDisplay.layout(w,h,{x:w/2-700,y:h/2+280},opts);
  for(const key of ["cover","lyrics","bounds"]){assert.equal(moved[key].x-initial[key].x,-700);assert.equal(moved[key].y-initial[key].y,280);assert.equal(moved[key].width,initial[key].width);assert.equal(moved[key].height,initial[key].height);}
  const smaller=GBRDisplay.layout(w,h,{x:w/2,y:h/2},{...opts,coverZoom:.5});
  assert.ok(smaller.cover.width<initial.cover.width);
  const zoomedPan=GBRDisplay.layout(w,h,{x:800,y:1200},{...opts,coverZoom:.5});
  assert.equal(zoomedPan.cover.x-smaller.cover.x,800-w/2);assert.equal(zoomedPan.cover.y-smaller.cover.y,1200-h/2);
  if(w===1920){assert.equal(smaller.cover.width,initial.cover.width/2);assert.equal(smaller.cover.x+smaller.cover.width/2,w/2);}

}
""", 'display.js', lyrics=True)


if __name__ == '__main__':
    unittest.main()

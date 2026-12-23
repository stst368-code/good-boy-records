"""The cover map keeps room between artwork and unifies published song aliases."""
from hashlib import sha256
import json
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class GalleryTest(unittest.TestCase):
    def test_overview_preview_sheet_matches_its_index(self):
        data = ROOT / '_data'
        previews = json.loads((data / 'gallery-previews.json').read_text(encoding='utf-8'))
        self.assertEqual(previews['version'], sha256((data / 'gallery-previews.webp').read_bytes()).hexdigest()[:12])
        self.assertTrue(previews['images'])
        self.assertTrue(all(path.startswith('showcase/') for path in previews['images']))
        self.assertEqual(len(previews['images']), len(set(previews['images'].values())))

    @unittest.skipUnless(shutil.which('node'), 'Node.js required for the gallery checks')
    def test_published_title_aliases_and_cover_spacing(self):
        source = """
const assert = require('node:assert/strict');
const fs = require('node:fs');
global.window = {};
require(process.argv[1]);
const {groupTracks, spaceCovers, orbitCovers, coverSize, overlaps} = window.GBRGallery;
const legacy = JSON.parse(fs.readFileSync(process.argv[2])).tracks;
const releases = [
  {id: 'gbr-9-2-test', displayTitle: 'johnny three fridges', composition: '9', shareToken: 'testlink'},
  {id: 'gbr-11-2-test', displayTitle: 'lie by the fire', composition: '11'},
];
const {groups} = groupTracks([...legacy, ...releases]);
assert.equal(groups.filter(group => group.title === 'Johnny Three Fridges').length, 1);
assert.equal(groups.find(group => group.title === 'Johnny Three Fridges').allItems.length, 8);
assert.equal(groups.find(group => group.title === 'Lie By The Fire').allItems.length, 10);
assert.equal(groups.flatMap(group => group.allItems).find(item => item.t.id === releases[0].id).t.shareToken, 'testlink');

// Uneven genre counts used to put most covers on one side of the player.
const sizes = [95, 45, 20, 11, 7, 2];
function arrange(portrait = false) {
  const groups = sizes.map((size, genre) => ({key: String(genre), covers: Array.from({length: size}, (_, index) => ({
    genre, parent: 'Parent', child: String(Math.floor(index / 5)), seed1: (index * .43) % 1, seed2: (index * .31) % 1,
  }))}));
  return orbitCovers(groups, {x: 0, y: 0}, key => {
    let hash = 17;
    for (const char of key) hash = Math.imul(hash, 31) + char.charCodeAt(0) | 0;
    return (hash >>> 0) / 4294967296;
  }, {portrait});
}
const galaxy = arrange();
assert.deepEqual(galaxy, arrange());
assert.equal(galaxy.length, sizes.reduce((a, b) => a + b));
const quadrants = [0, 0, 0, 0];
for (const cover of galaxy) {
  assert.ok(Math.hypot(cover.x, cover.y) >= 1480);
  quadrants[(cover.x > 0 ? 1 : 0) + (cover.y > 0 ? 2 : 0)]++;
}
assert.ok(Math.min(...quadrants) > galaxy.length * .15, String(quadrants));
assert.ok(Math.max(...quadrants) < galaxy.length * .35, String(quadrants));
const portrait = arrange(true);
const horizontal = nodes => Math.max(...nodes.map(cover => Math.abs(cover.x)));
const vertical = nodes => Math.max(...nodes.map(cover => Math.abs(cover.y)));
assert.deepEqual(portrait, arrange(true));
assert.deepEqual(portrait.map(cover => cover.genre), galaxy.map(cover => cover.genre));
assert.ok(vertical(portrait) / horizontal(portrait) > 1.5);
assert.ok(horizontal(galaxy) > vertical(galaxy));


const clustered = Array.from({length: 220}, (_, i) => ({
  baseX: 870 + Math.cos(i * 2.4) * 110, baseY: Math.sin(i * 2.4) * 180, seed1: i / 220,
}));
spaceCovers(clustered, {x: 0, y: 0}, 820);
assert.equal(coverSize(1, 1440, 900), 199);
assert.equal(coverSize(.5, 1440, 900), 99.5);
assert.ok(Math.abs(coverSize(.15, 1440, 900)-29.85)<1e-9);
assert.equal(coverSize(10, 1440, 900), 720);
for (const zoom of [.14, .35, .65, 1.6, 2.5, 5]) {
  const size = coverSize(zoom, 1440, 900);
  const bounds = clustered.map((item, i) => ({
    // Include drift in opposite directions on adjacent art.
    x: (item.x + (i % 2 ? -4.2 : 4.2)) * zoom - size / 2,
    y: (item.y + (i % 3 ? -4.2 : 4.2)) * zoom - size / 2,
    width: size, height: size,
  }));
  for (let i = 0; i < bounds.length; i++)
    for (let j = i + 1; j < bounds.length; j++) assert.ok(!overlaps(bounds[i], bounds[j], Math.min(150 * zoom, 80)));
}
"""
        subprocess.run(['node', '-e', source, str(ROOT / 'gallery.js'), str(ROOT / '_data/catalogue.json')], check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js required for the gallery checks')
    def test_starfield_fills_view_beyond_all_cover_edges(self):
        source = """
const assert=require('node:assert/strict');global.window=global;
require(process.argv[1]);
const {skyBounds,visibleStars,coverWorldWidth}=GBRGallery;
const anchor={x:4500,y:4500},nodes=[{baseX:-500,baseY:6500},{baseX:10000,baseY:-500}];
const bounds=skyBounds(nodes,anchor);
assert.equal(bounds.width,2*(5500+coverWorldWidth/2)*1.3);
assert.equal(bounds.height,2*(5000+coverWorldWidth/2)*1.3);
for(const zoom of [.04,.15,.65,1,2,10]){
  for(const [x,y] of [[4500,4500],[100000,-100000],[-250000,300000]]){
    const camera={x,y,zoom},w=1440,h=900;
    const first=visibleStars(camera,w,h,bounds);
    assert.deepEqual(first,visibleStars(camera,w,h,bounds));
    assert.ok(first.length>40&&first.length<1600,JSON.stringify({zoom,x,count:first.length}));
    for(const star of first){
      assert.ok(Math.abs(star.x-x)*zoom<=w/2&&Math.abs(star.y-y)*zoom<=h/2);
    }
    const shifted=visibleStars({...camera,x:x+5/zoom},w,h,bounds);
    const keys=new Set(shifted.map(s=>s.x+':'+s.y));
    assert.ok(first.filter(s=>keys.has(s.x+':'+s.y)).length/first.length>.85);
  }
}
"""
        subprocess.run(['node','-e',source,str(ROOT/'gallery.js')],check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js required for the gallery checks')
    def test_cover_playback_keeps_independent_audio_and_seeks_to_poi(self):
        source = """
const assert = require('node:assert/strict');
global.window = {};
global.requestAnimationFrame = callback => setTimeout(() => callback(performance.now()), 5);
global.cancelAnimationFrame = clearTimeout;
const voices = [];
global.Audio = class {
  constructor(){ this.duration=20; this.paused=true; this.currentTime=0; voices.push(this); }
  set src(value){ this.url=value; queueMicrotask(()=>this.onloadedmetadata()); }
  play(){ this.paused=false; return Promise.resolve(); }
  pause(){ this.paused=true; }
  removeAttribute(){}
  load(){}
};
require(process.argv[1]);
const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
(async()=>{
  let enabled=true;
  const player=window.GBRGallery.coverPlayback({enabled:()=>enabled,sources:t=>[t.url],level:()=>.6});
  player.hover({url:'first.mp3',poi:7});
  await sleep(60);
  assert.equal(voices.length,0);
  await sleep(180);
  const first=voices[0];
  assert.equal(first.currentTime,7);
  assert.equal(first.paused,false);
  player.hover({url:'legacy.mp3'});
  await sleep(220);
  assert.equal(first.paused,true);
  assert.equal(voices[1].currentTime,0);
  assert.equal(voices[1].volume,.6);
  enabled=false;
  player.hover({url:'disabled.mp3',poi:3});
  await sleep(180);
  assert.equal(voices.length,2);
  assert.ok(voices.every(audio=>audio.paused));
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
        subprocess.run(['node','-e',source,str(ROOT/'gallery.js')],check=True)


@unittest.skipUnless(shutil.which('node'), 'Node.js required for the palette checks')
class ArtworkPaletteTest(unittest.TestCase):
    def test_vivid_colours_win_over_neutral_background(self):
        source = """
const assert = require('node:assert/strict');
require(process.argv[1]);
const palette = global.GBRArtworkPalette;
const pixels = (...parts) => new Uint8ClampedArray(parts.flatMap(([rgb,n])=>Array(n).fill([...rgb,255]).flat()));
assert.equal(palette.extract(pixels([[0,0,0],1000],[[90,90,90],1000],[[220,20,50],10])).accent,'#dc1432');
assert.equal(palette.extract(pixels([[80,80,80],1000],[[255,255,255],10])),null);
const dual=palette.extract(pixels([[130,10,10],50],[[10,70,180],50]));
assert.notEqual(dual.accent,dual.gas);
"""
        subprocess.run(['node','-e',source,str(ROOT/'artwork-palette.js')],check=True)


class OpeningAndClearanceTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_random_opening_and_soft_clearance(self):
        source = """
const assert=require('node:assert/strict');global.window=global;
require(process.argv[1]);
const {openingIndex,clearance}=GBRGallery;
const tracks=[{id:'a',ok:true},{id:'b',ok:true},{id:'c',ok:false}];
assert.equal(openingIndex(tracks,'a',t=>t.ok,()=>0),1);
assert.equal(openingIndex(tracks,'b',t=>t.ok,()=>.99),0);
assert.equal(openingIndex(tracks,null,t=>t.ok,()=>.75),1);
assert.equal(openingIndex([tracks[0]],'a',()=>true,()=>.5),0);
const player={x:100,y:100,width:200,height:200};
const at=gap=>clearance({x:300+gap,y:150,width:20,height:20},[player],24,36);
assert.equal(at(-5),0);assert.equal(at(24),0);assert.ok(at(30)>0&&at(30)<at(48));assert.equal(at(60),1);
"""
        subprocess.run(['node','-e',source,str(ROOT/'gallery.js')],check=True)

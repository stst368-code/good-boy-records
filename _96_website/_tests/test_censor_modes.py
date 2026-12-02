"""Corporate is a configurable joke filter, independent from profanity mode."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'),'Node.js required')
class CensorModesTest(unittest.TestCase):
    def test_modes_phrases_overrides_and_punctuation(self):
        script=r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const dictionary=JSON.parse(fs.readFileSync(process.argv[1]));
global.GBRCensorWords=dictionary.words;global.GBRCensorCorporate=dictionary.corporate;
require(process.argv[2]);require(process.argv[3]);
const {flags,display,intervals}=GBRCensor;
const words='death kick the bucket skill gun FUCK!'.split(' ').map((text,i)=>({text,start:i*.2,end:i*.2+.18}));
assert.equal(flags(words,'none').size,0);assert.equal(flags(words,'profanity').size,1);
let corporate=flags(words,'corporate');assert.equal(corporate.size,6);
assert.equal(display(words[1],'corporate',words[1].text,corporate),'####');
assert.equal(display(words[4],'corporate',words[4].text,corporate),'skill');
assert.equal(intervals(words,'none').length,0);assert.ok(intervals(words,'corporate').length>intervals(words,'profanity').length);
words[1].censor_override='never';corporate=flags(words,'corporate');assert.ok(!corporate.has(words[1]));
assert.equal(display({text:'FUCK!',censor_override:'always'},'none'),'FUCK!');
const phrase='kick the bucket'.split(' ').map((text,i)=>({text,start:i,end:i+.5}));
assert.equal(flags(phrase,'corporate').size,3);
phrase[1].backing=true;assert.equal(flags(phrase,'corporate').size,0);
phrase[1].backing=false;phrase[2].start=10;phrase[2].end=11;assert.equal(flags(phrase,'corporate').size,0);
assert.equal(display({text:'(Hello,...)'},'none'),'Hello');assert.equal(display({text:'Really?!'},'none'),'Really?!');
const lanes=GBRLyrics.lanes([{words:'Hello, world. Really? Yes!'.split(' ').map((text,i)=>({text,start:i,end:i+.5}))}]);
assert.equal(lanes.primary.lines.length,4);assert.equal(lanes.primary.items[0].start,0);
'''
        subprocess.run(['node','-e',script,str(ROOT.parent/'_gbr_censor_words.json'),str(ROOT/'vocal-censor.js'),str(ROOT/'lyric-presentation.js')],check=True)


if __name__=='__main__':unittest.main()

"""Mobile review wake lock is opt-in, scoped to visible playback and released."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class ReviewAwakeTest(unittest.TestCase):
    def test_wake_lock_lifecycle(self):
        path=Path(__file__).resolve().parents[1]/'_gbr_cloud/_static/review-playback.js'
        source="""
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const {initReviewAwake}=await import('data:text/javascript;base64,'+fs.readFileSync(process.argv[1]).toString('base64'));
 const audio=new EventTarget();audio.paused=true;audio.ended=false;
 const doc=new EventTarget();doc.visibilityState='visible';
 const button={setAttribute(k,v){this[k]=v}},storage=new Map();
 let acquired=0,released=0;
 const nav={wakeLock:{async request(){acquired++;const lock=new EventTarget();lock.release=async()=>{released++;lock.dispatchEvent(new Event('release'));};return lock;}}};
 const controller=initReviewAwake(audio,button,{nav,doc,storage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)}});
 const settle=()=>new Promise(resolve=>setImmediate(resolve));
 button.onclick();await settle();assert.equal(acquired,0);
 audio.paused=false;audio.dispatchEvent(new Event('play'));await settle();assert.equal(acquired,1);assert.equal(button.textContent,'Awake on');
 doc.visibilityState='hidden';doc.dispatchEvent(new Event('visibilitychange'));await settle();assert.equal(released,1);assert.equal(audio.paused,false);
 doc.visibilityState='visible';doc.dispatchEvent(new Event('visibilitychange'));await settle();assert.equal(acquired,2);
 controller.close();await settle();assert.equal(released,2);
 controller.open();await settle();assert.equal(acquired,3);
 audio.paused=true;audio.dispatchEvent(new Event('pause'));await settle();assert.equal(released,3);
 assert.equal(button.textContent,'Awake on · standby');
 button.onclick();assert.equal(button.textContent,'Awake off');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node','-e',source,str(path)],check=True)

"""The player only accepts a bounded, same-origin, content-verified dictionary asset."""
import json
from pathlib import Path
import subprocess
import unittest
ROOT=Path(__file__).resolve().parents[1]


class DictionaryAssets(unittest.TestCase):
    def test_hash_verification_fallback_and_once_only_loading(self):
        script=r'''
const fs=require('fs'),vm=require('vm'),crypto=require('crypto').webcrypto,assert=require('assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
async function check(kind){
 const raw=new TextEncoder().encode(JSON.stringify({version:3,revision:'a'.repeat(64),entries:[]}));
 const hash=Buffer.from(await crypto.subtle.digest('SHA-256',raw)).toString('hex');let calls=0,installed=0,events=0;
 const manifest={version:3,revision:'a'.repeat(64),sha256:hash,key:'gbr/v2/censorship/'+hash+'.json'};
 if(kind==='bad-hash')manifest.sha256='0'.repeat(64);if(kind==='bad-url')manifest.key='https://evil.test/payload';if(kind==='bad-version')manifest.version=4;
 const scope={crypto,URL,TextDecoder,Uint8Array,AbortSignal,location:{href:'https://site.test/'},document:{readyState:'complete'},CustomEvent:class {},dispatchEvent(){events++},
 GBR_RELEASE_CATALOGUE:'https://media.test/gbr/v2/catalogue.json',GBRCensorDictionary:{revision:'bundled'},GBRCensor:{configure(){installed++}},fetch:async url=>{calls++;assert.equal(url.origin,'https://media.test');if(kind==='offline')throw Error('offline');return calls===1?{ok:true,json:async()=>manifest}:{ok:true,headers:new Map(),arrayBuffer:async()=>raw.buffer};}};
 vm.runInNewContext(source,scope);await Promise.all([scope.GBRCensor.loadPublicDictionary(),scope.GBRCensor.loadPublicDictionary()]);
 assert.equal(installed,kind==='valid'?1:0);assert.equal(events,installed);assert.ok(calls<=2);assert.equal(calls,['offline','bad-url','bad-version'].includes(kind)?1:2);
 assert.equal(scope.GBRCensorDictionary.revision,kind==='valid'?'a'.repeat(64):'bundled');
}
(async()=>{for(const kind of ['valid','bad-hash','bad-url','bad-version','offline'])await check(kind)})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(['node','-e',script,str(ROOT/'censor-loader.js')],check=True)

    def test_bundle_preserves_licence_notices_and_does_not_ship_operator_notes(self):
        raw=(ROOT/'censor-words.js').read_text();prefix='globalThis.GBRCensorDictionary='
        data=json.loads(raw.removeprefix(prefix).strip().rstrip(';'))
        self.assertEqual(data['version'],3);self.assertTrue(all('notes' not in e for e in data['entries']))
        self.assertIn('Permission is hereby granted',raw)
        self.assertTrue(any(s['licence']=='OGL-UK-3.0' and 'notice' in s for s in data['sources']))


if __name__=='__main__':unittest.main()

// Optional global dictionary update, once per page. The bundled asset is offline fallback.
(function(scope){
 let pending=null;
 function load(){return pending||=(async()=>{
  try{
   if(!scope.GBR_RELEASE_CATALOGUE||!scope.crypto?.subtle)return false;
   const base=new URL(scope.GBR_RELEASE_CATALOGUE,location.href);if(base.protocol!=='https:'&&base.hostname!=='127.0.0.1'&&base.hostname!=='localhost')return false;
   const manifestUrl=new URL('censorship.json',base); // sibling of the release catalogue
   const response=await fetch(manifestUrl,{cache:'no-cache',signal:AbortSignal.timeout(7000)});if(!response.ok)return false;
   const manifest=await response.json();if(manifest.version!==3||!/^gbr\/v2\/censorship\/[a-f0-9]{64}\.json$/.test(manifest.key)||!/^[a-f0-9]{64}$/.test(manifest.revision)||!/^[a-f0-9]{64}$/.test(manifest.sha256))return false;
   if(manifest.revision===scope.GBRCensorDictionary?.revision)return false;
   const url=new URL('/'+manifest.key,base);const result=await fetch(url,{cache:'force-cache',signal:AbortSignal.timeout(7000)});if(!result.ok||Number(result.headers.get('content-length'))>8*1024*1024)return false;
   const raw=await result.arrayBuffer();if(raw.byteLength>8*1024*1024)return false;
   const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',raw))].map(x=>x.toString(16).padStart(2,'0')).join('');if(hash!==manifest.sha256||!manifest.key.endsWith('/'+hash+'.json'))return false;
   const data=JSON.parse(new TextDecoder().decode(raw));if(data.version!==3||data.revision!==manifest.revision)return false;
   scope.GBRCensor.configure(data);scope.GBRCensorDictionary=data;scope.dispatchEvent(new CustomEvent('gbr:censorship'));return true;
  }catch{return false;}
 })();}
 scope.GBRCensor.loadPublicDictionary=load;
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',load,{once:true});else load();
})(globalThis);

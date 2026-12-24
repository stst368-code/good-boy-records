const SHELL='gbr-cloud-shell-v3',DATA='gbr-cloud-offline-v1';
const PUBLIC_ASSETS=new Set(['/api/censorship/matcher.js','/api/preparation/lyric-assets/lyric-presentation.js','/api/preparation/lyric-assets/lyric-view.css','/api/preparation/lyric-assets/lighting.js']);
self.addEventListener('install',event=>event.waitUntil((async()=>{
 const response=await fetch('/shell-assets.json',{cache:'no-store'});if(!response.ok)throw Error('Offline app files are unavailable');
 const paths=await response.json(),cache=await caches.open(SHELL);await cache.addAll(paths);
})()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{
 for(const key of await caches.keys())if(key.startsWith('gbr-cloud-shell-')&&key!==SHELL)await caches.delete(key);
 await self.clients.claim();
})()));
self.addEventListener('fetch',event=>{
 const request=event.request,url=new URL(request.url);if(url.origin!==location.origin)return;
 if(request.method==='POST'&&['/api/cloud/login','/api/cloud/logout'].includes(url.pathname)){
  event.respondWith((async()=>{
   const response=await fetch(request);
   if(response.ok&&(url.pathname.endsWith('/logout')||(await response.clone().json()).role==='scoped'))await caches.delete(DATA);
   return response;
  })());return;
 }
 if(request.method!=='GET')return;
 const api=url.pathname.startsWith('/api/')&&!PUBLIC_ASSETS.has(url.pathname);
 const never=/^\/api\/(?:controller|collaboration)\//.test(url.pathname)||/^\/api\/cloud\/(session|login|setup-account|enrol|admin|devices|worker-queue|claim|objects|uploads)/.test(url.pathname)||/\/processing$/.test(url.pathname)||url.pathname==='/api/releases/activity';
 if(never)return;
 event.respondWith((async()=>{
  try{
   const response=await fetch(request);
   if(response.ok&&response.status===200&&(!api||(response.headers.get('X-GBR-Offline')==='1'&&response.headers.get('content-type')?.includes('application/json')))){const cache=await caches.open(api?DATA:SHELL);await cache.put(request,response.clone());}
   return response;
  }catch(error){
   let cached=await caches.match(new Request(request.url));
   // Previously downloaded recording lists predate the default bookmark scope.
   // Keep them usable offline without treating a filtered list as unfiltered.
   if(!cached&&url.pathname==='/api/preparation/projects'&&url.searchParams.get('bookmark_filter')==='any'){
    const legacy=new URL(url);legacy.searchParams.delete('bookmark_filter');cached=await caches.match(new Request(legacy.href));
   }
   if(!cached)throw error;
   const range=request.headers.get('range');
   if(range&&cached.status===200){const blob=await cached.blob(),match=/^bytes=(\d+)-(\d*)$/.exec(range);if(match){const start=Number(match[1]),end=Math.min(blob.size-1,match[2]?Number(match[2]):blob.size-1);if(start> end)return new Response(null,{status:416});return new Response(blob.slice(start,end+1),{status:206,headers:{'Content-Type':cached.headers.get('content-type')||'application/octet-stream','Content-Length':String(end-start+1),'Content-Range':`bytes ${start}-${end}/${blob.size}`,'Accept-Ranges':'bytes'}});}}
   return cached;
  }
 })());
});

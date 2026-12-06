const SHELL='gbr-cloud-shell-v1',DATA='gbr-cloud-offline-v1';
self.addEventListener('install',event=>event.waitUntil(caches.open(SHELL).then(cache=>cache.addAll(['/','/cloud.js','/cloud.css','/manifest.webmanifest','/static/icon-192.png']))));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
 const request=event.request,url=new URL(request.url);if(request.method!=='GET'||url.origin!==location.origin)return;
 const api=url.pathname.startsWith('/api/');
 const never=/^\/api\/cloud\/(session|login|enrol|admin|devices|claim|objects|uploads)/.test(url.pathname)||/\/processing(?:\?|$)/.test(url.pathname)||url.pathname==='/api/releases/activity';
 if(never)return;
 event.respondWith((async()=>{
  try{
   const response=await fetch(request);
   if(response.ok&&response.status===200&&(!api||response.headers.get('content-type')?.includes('application/json'))){const cache=await caches.open(api?DATA:SHELL);await cache.put(request,response.clone());}
   return response;
  }catch(error){
   const cached=await caches.match(new Request(request.url));if(!cached)throw error;
   const range=request.headers.get('range');
   if(range&&cached.status===200){const blob=await cached.blob(),match=/^bytes=(\d+)-(\d*)$/.exec(range);if(match){const start=Number(match[1]),end=Math.min(blob.size-1,match[2]?Number(match[2]):blob.size-1);if(start> end)return new Response(null,{status:416});return new Response(blob.slice(start,end+1),{status:206,headers:{'Content-Type':cached.headers.get('content-type')||'application/octet-stream','Content-Length':String(end-start+1),'Content-Range':`bytes ${start}-${end}/${blob.size}`,'Accept-Ranges':'bytes'}});}}
   return cached;
  }
 })());
});

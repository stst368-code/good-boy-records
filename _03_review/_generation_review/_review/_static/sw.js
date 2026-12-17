const CACHE='gbr-shell-v1.23.0';
const SHELL=['/','/static/style.css','/static/base.css','/static/app.js','/static/review-ratings.js','/static/capture.js','/static/cloud-controls.js','/static/player.js','/static/listening.css','/static/workspace.css','/static/mobile.css','/static/defect-review.js','/static/choices.js','/static/icon.svg','/static/manifest.webmanifest'];
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(SHELL))));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('gbr-shell-')&&k!==CACHE).map(k=>caches.delete(k))))));
self.addEventListener('fetch',event=>{
  if(event.request.method!=='GET'||new URL(event.request.url).pathname.startsWith('/api/'))return;
  event.respondWith(fetch(event.request).then(response=>{if(response.ok){const copy=response.clone();caches.open(CACHE).then(cache=>cache.put(event.request,copy));}return response;}).catch(()=>caches.match(event.request)));
});


export function workerCounts(workers){
 const available=workers.filter(worker=>{
  const status=worker.status||worker;
  return worker.enabled!==false&&status.online===true&&status.compatible!==false&&(!worker.runpod||worker.runpod.eligible===true)&&(!Array.isArray(worker.capabilities)||worker.capabilities.length>0);
 });
 return {active:available.filter(worker=>(worker.status||worker).busy).length,available:available.length};
}

export function initWorkerStatus({button,getWorkers,open,onSnapshot=()=>{}}){
 let enabled=false,pending=false,timer=null;
 function update(rows){
  const counts=workerCounts(rows);button.querySelector('[data-worker-count]').textContent=counts.active+'/'+counts.available;
  button.setAttribute('aria-label',`Workers · ${counts.active} active / ${counts.available} available`);
  button.title='Processing / connected, enabled, compatible workers';onSnapshot(rows);
 }
 async function refresh(){
  if(!enabled||pending||document.hidden||!navigator.onLine)return;pending=true;
  try{update(await getWorkers());}catch{button.querySelector('[data-worker-count]').textContent='—/—';button.title='Worker status unavailable. Open Workers to reconnect or refresh.';}
  finally{pending=false;}
 }
 button.onclick=()=>Promise.resolve(open()).catch(error=>{button.title=error.message;});
 document.addEventListener('gbr:workers',event=>{if(enabled)update(event.detail);});
 document.addEventListener('visibilitychange',refresh);window.addEventListener('online',refresh);
 window.addEventListener('offline',()=>{button.querySelector('[data-worker-count]').textContent='—/—';button.title='Offline · reconnect to see worker status';});
 return {update,refresh,enable(value){enabled=Boolean(value);button.hidden=!enabled;clearInterval(timer);if(enabled){refresh();timer=setInterval(refresh,10000);}}};
}

export function expression(value,integer=false,seed=false){
  const text=String(value).trim();
  if(!text)return {mode:'yaml',values:[],label:'Use saved song / worker setting'};
  if(text.toLowerCase()==='worker')return {mode:'worker',values:[],label:'Use worker default'};
  const n='[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)';
  const match=text.match(new RegExp('^('+n+')\\s*-\\s*('+n+')(?:\\s*,\\s*('+n+'))?$'));
  let values;
  if(match){
    if(integer&&[match[1],match[2],match[3]||'1'].every(v=>/^[+-]?\d+$/.test(v))){
      const a=BigInt(match[1]),b=BigInt(match[2]),step=match[3]?BigInt(match[3]):b<a?-1n:1n;
      if(!step||(b-a)*step<0n)throw Error('Range step must move toward its end');
      const count=(b-a)/step+1n;if(count<1n||count>1000n)throw Error('Use up to 1,000 values');
      values=Array.from({length:Number(count)},(_,i)=>String(a+BigInt(i)*step));
    }else{
    const first=Number(match[1]),last=Number(match[2]),places=Math.max((match[1].split('.')[1]||'').length,(match[2].split('.')[1]||'').length);
    const step=match[3]?Number(match[3]):(last<first?-1:1)*(integer?1:10**-places);
    if(!step||(last-first)*step<0)throw Error('Range step must move toward its end');
    const count=Math.floor((last-first)/step+1e-8)+1;
    if(count<1||count>1000)throw Error('Use up to 1,000 values');
    values=Array.from({length:count},(_,i)=>String(Number((first+i*step).toFixed(Math.min(12,Math.max(places,(match[3]?.split('.')[1]||'').length))))));
    }
  }else values=text.split(',').map(s=>s.trim());
  if(values.some(v=>!v))throw Error('Complete each value');
  if(values.some(v=>seed?v!=='auto'&&!/^\d+$/.test(v):!Number.isFinite(Number(v))||integer&&!Number.isInteger(Number(v))))throw Error('Use numbers, a comma-separated list, or start-end,step');
  return {mode:values.length>1||match?'list':'fixed',values,label:values.length===1?'1 value':values.length+' values · '+values.slice(0,7).join(', ')+(values.length>7?' …':'')};
}

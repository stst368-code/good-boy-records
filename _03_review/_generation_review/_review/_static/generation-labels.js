// Presentation only: never use these labels as generation inputs or persist
// them as checkpoint identifiers. Unknown checkpoint families stay intact.
(function(root){
 const gpu=value=>{
  if(typeof value!=='string')return value;
  const clean=part=>part.trim().replace(/^cuda:\d+\s*/i,'').replace(/\s*:\s*cudaMalloc(?:Async)?\s*$/i,'').replace(/^NVIDIA\s+/i,'').replace(/^GeForce\s+/i,'').replace(/\bRTX\s+(?=\d{4}\b)/i,'RTX').trim();
  return value.split(/\s*(?:→|->)\s*/).map(clean).join(' → ');
 };
 const model=value=>typeof value==='string'?value.replace(/^MiniMaxAI\/MiniMax-Music3$/i,'MiniMax-Music3'):value;
 const checkpoint=value=>{
  if(typeof value!=='string')return value;
  const name=value.split(/[\\/]/).at(-1);
  const match=/^minimax_music3_(?:(?:dit|text_encoder|vae)_)?(.+)\.safetensors$/i.exec(name);
  return match?match[1]:value;
 };
 const field=(key,value)=>['gpu','gpu_name','generation_gpu','hardware'].includes(key)?gpu(value):key==='model'?model(value):['dit','text_encoder','vae','checkpoint'].includes(key)?checkpoint(value):value;
 root.GBRGenerationLabels=Object.freeze({gpu,model,checkpoint,field});
})(globalThis);

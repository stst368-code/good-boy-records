// Section labels come from the existing authoring schema. Keep the source text
// intact when editing one box, including headings and unfamiliar extra text.
const escape=value=>value.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
export function captionDocument(text,sections){
 const fields={},ranges={},blocks={},labels=[];let active=null,block=null;
 for(const section of sections)for(const field of section.fields){fields[field.key]='';labels.push({...field,pattern:new RegExp(String.raw`^([ \t]*(?:#+[ \t]*)?(?:\d+[.)]?[ \t]+|[AB][.)]?[ \t]+)?${escape(field.label)}[ \t]*:[ \t]*)(.*)$`,'i')});}
 for(const match of text.matchAll(/([^\r\n]*)(\r\n|\r|\n|$)/g)){
  if(!match[0])break;const line=match[1],at=match.index,clean=line.trim().replace(/^#+\s*/,'');
  const section=sections.find(s=>s.name.toLowerCase()===clean.replace(/:$/,'').toLowerCase());
  if(section){if(block)block.end=at;blocks[section.name]=block={start:at+match[0].length,end:text.length};active=null;continue;}
  if(/^Instrument Lifecycle Description/i.test(clean)){active=null;continue;}
  const label=labels.find(field=>field.pattern.test(line));
  if(label){const found=label.pattern.exec(line);active=label.key;fields[active]=found[2].trim();ranges[active]={start:at+found[1].length,end:at+line.length};}
  else if(active&&clean){fields[active]+=(fields[active]?'\n':'')+clean;ranges[active].end=at+line.length;}
 }
 return {fields,ranges,blocks};
}
export function captionText(fields,sections){
 return sections.flatMap(section=>[section.name,...(section.name==='Arrangement'?['Instrument Lifecycle Description (Primary/Secondary Layering):']:[]),...section.fields.map(field=>field.label+': '+(fields[field.key]||'').trim())]).join('\n')+'\n';
}
export function replaceCaptionField(text,key,value,sections,fields={}){
 if(!text.trim())return captionText({...fields,[key]:value},sections);
 const parsed=captionDocument(text,sections),range=parsed.ranges[key];
 if(range)return text.slice(0,range.start)+value.trim()+text.slice(range.end);
 const section=sections.find(s=>s.fields.some(field=>field.key===key));if(!section)throw Error('Unknown caption field');
 const field=section.fields.find(f=>f.key===key),block=parsed.blocks[section.name],at=block?.end??text.length;
 const before=text.slice(0,at),after=text.slice(at);
 return before+(before&&!/[\r\n]$/.test(before)?'\n':'')+(block?'':section.name+'\n')+field.label+': '+value.trim()+'\n'+after;
}

"""Baseline + revisioned DB overrides; independent of audio/render artefacts."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import csv,io,json,threading
from _gbr_censorship import baseline,entry,document,revision,Matcher,statistics,CATEGORIES,MAX_ENTRIES,canonical,runtime

KEY='censorship-dictionary-v3'


class Dictionary:
    def __init__(self,db,root,publisher=None):
        self.db=db;self.root=Path(root);self.publisher=publisher;self.lock=threading.RLock();self._cache=None;self._key=None;self._matcher=None
        candidate=self.root/'_gbr_censor_words.json'
        self.path=candidate if candidate.is_file() else None;self._base=baseline(self.path)
        self._stamp=candidate.stat().st_mtime_ns if self.path else None

    def _read(self):
        row=self.db.one('SELECT value_json FROM platform_settings WHERE key=?',(KEY,))
        return json.loads(row['value_json']) if row else {'overrides':{},'custom':{}}

    def get(self,copy=True):
        with self.lock:
            if self.path and self.path.stat().st_mtime_ns!=self._stamp:
                self._base=baseline(self.path);self._stamp=self.path.stat().st_mtime_ns
            state=self._read();base=self._base;key=(base['revision'],canonical(state))
            if key!=self._key:
                lookup={e['id']:e for e in base['entries']}
                for identifier,patch in state['overrides'].items():
                    if identifier in lookup:lookup[identifier]=entry({**lookup[identifier],**patch})
                for item in state['custom'].values():
                    clean=entry(item,True)
                    if clean['id'] in lookup:
                        clean['sources']=[*lookup[clean['id']]['sources'],*[s for s in clean['sources'] if s not in lookup[clean['id']]['sources']]]
                    lookup[clean['id']]=clean
                if len(lookup)>MAX_ENTRIES:raise ValueError('Use up to 20,000 entries')
                data={'version':3,'entries':sorted(lookup.values(),key=lambda e:e['normalised']),'sources':base['sources']}
                data['revision']=revision(data);data['baseline_revision']=base['revision']
                data['statistics']=statistics(data);data['categories']=list(CATEGORIES);data['publication']=state.get('publication')
                self._cache=data;self._key=key;self._matcher=Matcher(data)
            return deepcopy(self._cache) if copy else self._cache

    def matcher(self):self.get(copy=False);return self._matcher

    def mutate(self,body):
        with self.lock,self.db.transaction() as connection:
            current=self.get()
            if body.get('revision')!=current['revision']:raise ValueError('Dictionary changed elsewhere. Reload before saving.')
            state=self._read();base={e['id']:e for e in baseline(self.path)['entries']};effective={e['id']:e for e in current['entries']}
            def override(identifier,clean):
                patch={k:clean[k] for k in ('categories','severity','ambiguous','modes','enabled','notes') if clean[k]!=base[identifier][k]}
                if patch:state['overrides'][identifier]=patch
                else:state['overrides'].pop(identifier,None)
            action=body.get('action','save');ids=body.get('ids',[])
            if not isinstance(ids,list) or len(ids)>MAX_ENTRIES or any(i not in effective for i in ids):raise ValueError('Choose valid dictionary entries')
            if action in ('restore','delete'):
                for identifier in ids:
                    if action=='delete':
                        if identifier in base and identifier not in state['custom']:raise ValueError('Disable baseline entries; only custom entries can be deleted')
                        state['custom'].pop(identifier,None)
                    else:
                        state['overrides'].pop(identifier,None)
                        if identifier in base:state['custom'].pop(identifier,None)
            elif action=='save':
                items=body.get('entries',[])
                if not isinstance(items,list) or len(items)>MAX_ENTRIES:raise ValueError('Invalid dictionary entries')
                for item in items:
                    clean=entry(item,True);identifier=clean['id']
                    if identifier in base and identifier not in state['custom']:
                        if item.get('id') and item['id']!=identifier:raise ValueError('Rename by adding a new entry; matching identity is stable')
                        override(identifier,clean)
                    else:
                        if item.get('id') and item['id']!=identifier:raise ValueError('Add a new term rather than silently renaming an entry')
                        clean['sources']=item.get('sources') or [{'id':'custom'}];state['custom'][identifier]=clean
            elif action=='bulk':
                patch=body.get('patch',{})
                if not isinstance(patch,dict) or set(patch)-{'categories','severity','ambiguous','modes','enabled'}:raise ValueError('Invalid bulk edit fields')
                for identifier in ids:
                    clean=entry({**effective[identifier],**patch},identifier not in base or identifier in state['custom'])
                    if identifier in base and identifier not in state['custom']:override(identifier,clean)
                    else:state['custom'][identifier]=clean
            else:raise ValueError('Unknown dictionary action')
            # Validate the complete candidate before committing anything.
            combined={**base,**{i:{**base[i],**p} for i,p in state['overrides'].items() if i in base},**state['custom']}
            document({'entries':list(combined.values())})
            connection.execute('INSERT INTO platform_settings(key,value_json,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at',(KEY,canonical(state),datetime.now(timezone.utc).isoformat()))
            self._key=None
        return self.get()

    def preview(self,body):
        text=body.get('text','')
        if not isinstance(text,str) or len(text)>30000:raise ValueError('Use up to 30,000 preview characters')
        import re
        words=[{'text':m.group(),'offset':m.start(),'end_offset':m.end()} for m in re.finditer(r'\S+',text)]
        engine=self.matcher();data=self.get();lookup={e['id']:e for e in data['entries']}
        modes={}
        for mode in ('none','profanity','corporate'):
            result=engine.analyse(words,mode);marked=set(result['matched']);masked=[];removed=[];at=0
            for index,w in enumerate(words):
                masked.append(text[at:w['offset']]);removed.append(text[at:w['offset']]);value=w['text']
                masked.append(''.join('#' if c.isalpha() else c for c in value) if index in marked else value)
                if index not in marked:removed.append(value)
                at=w['end_offset']
            masked.append(text[at:]);removed.append(text[at:])
            modes[mode]={**result,'text':''.join(masked),'removed':' '.join(''.join(removed).split())}
        return {'original':text,'words':words,'modes':modes,'entries':{eid:lookup[eid] for r in modes.values() for h in r['matches'] for eid in [h['entry_id']] if eid}}

    def export(self,kind):
        data=self.get()
        if kind=='json':return json.dumps(data,ensure_ascii=False,indent=2),'application/json'
        if kind!='csv':raise ValueError('Choose CSV or JSON')
        out=io.StringIO();fields=['id','term','normalised','categories','severity','ambiguous','modes','enabled','sources','custom','notes'];writer=csv.DictWriter(out,fields);writer.writeheader()
        for e in data['entries']:writer.writerow({k:json.dumps(e[k],ensure_ascii=False) if isinstance(e[k],(list,bool)) else e[k] if e[k] is not None else '' for k in fields})
        return out.getvalue(),'text/csv'

    def import_preview(self,body):
        raw=body.get('text','');kind=body.get('format','json')
        if not isinstance(raw,str) or len(raw.encode())>8*1024**2:raise ValueError('Import up to 8 MiB')
        if kind=='json':
            data=json.loads(raw);items=data if isinstance(data,list) else data.get('entries',[])
        elif kind=='csv':
            items=[]
            for row in csv.DictReader(io.StringIO(raw)):
                item=dict(row)
                for k in ('categories','modes','sources','ambiguous','enabled','custom'):
                    if k in row:
                        try:item[k]=json.loads(row[k])
                        except ValueError:
                            if k in ('enabled','ambiguous','custom'):
                                value=row[k].lower()
                                if value not in ('true','1','yes','false','0','no'):raise ValueError('CSV boolean values must be true or false')
                                item[k]=value in ('true','1','yes')
                            else:item[k]=[s.strip() for s in row[k].split('|') if s.strip()]
                item['severity']=int(row['severity']) if row.get('severity') else None;items.append(item)
        else:raise ValueError('Choose CSV or JSON')
        if not isinstance(items,list) or not items or len(items)>MAX_ENTRIES:raise ValueError('Import 1–20,000 entries')
        clean=[entry(item,True) for item in items];unique={e['id']:e for e in clean};existing={e['id'] for e in self.get()['entries']}
        return {'entries':list(unique.values()),'total':len(items),'duplicates':len(items)-len(unique),'new':sum(i not in existing for i in unique),'updates':sum(i in existing for i in unique)}

    def publish(self,body):
        data=self.get()
        if body.get('revision')!=data['revision']:raise ValueError('Dictionary changed; refresh before publishing')
        if not self.publisher:raise ValueError('Public publishing is not configured')
        store=self.publisher.store();raw=canonical(runtime(data)).encode();digest=sha256(raw).hexdigest();key='gbr/v2/censorship/'+digest+'.json'
        old,_=store.read(key)
        if old is None:store.compare_put(key,raw,content_type='application/json',immutable=True)
        check,_=store.read(key)
        if check!=raw:raise ValueError('Dictionary upload verification failed; previous public dictionary remains active')
        with self.lock:
            if self.get(copy=False)['revision']!=data['revision']:raise ValueError('Dictionary changed during upload. Publish the latest revision.')
            pointer='gbr/v2/censorship.json';previous,etag=store.read(pointer)
            payload=canonical({'version':3,'revision':data['revision'],'sha256':digest,'key':key}).encode()
            store.compare_put(pointer,payload,etag=etag)
            verified,_=store.read(pointer)
            if verified!=payload:raise ValueError('Dictionary manifest verification failed')
            with self.db.transaction() as connection:
                state=self._read();state['publication']={'revision':data['revision'],'published_at':datetime.now(timezone.utc).isoformat()}
                connection.execute('INSERT INTO platform_settings(key,value_json,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at',(KEY,canonical(state),datetime.now(timezone.utc).isoformat()))
                self._key=None
        return {'revision':data['revision'],'key':key,'published':True}

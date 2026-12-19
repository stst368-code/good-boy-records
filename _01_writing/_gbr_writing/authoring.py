"""Manual bases and composable captions, journalled in the existing writing ledger."""
import json
from pathlib import Path
import re
import unicodedata

from _gbr_generation.catalogue import Styles, identifier, title_key
from _gbr_generation.yaml_document import YamlDocument
from _gbr_worker.hardware import gpu_lock
from _review.reviewers import Conflict
from _review.util import now
from .service import csv_bytes, packed, patch_fields, sha
from .lyrics import normalize_lyrics
from _gbr_lyrics import language_value
from _review.util import atomic_text
from .caption_recipe import Recipe, render
from .caption_fields import SECTIONS, LABELS, split_caption, compose


def normal(value):
    return '\n'.join(line.strip().lower() for line in value.splitlines() if line.strip())


class Authoring:
    def __init__(self,service):self.w=service

    def options(self):
        rows=self.w.catalogue()['inputs']
        styles=Styles(self.w.root/'_01_writing/_references/styles.csv')
        return {'tracks':rows,'albums':sorted({r['metadata'].get('album_name','') for r in rows}-{''}),
                'labels':self.w.credits.roster(),
                'clusters':sorted({r['cluster'] for r in styles.rows if r['cluster']}),
                'sections':[{'name':name,'fields':[{'key':k,'label':v} for k,v in fields]} for name,fields in SECTIONS]}

    def source(self,file):
        path,raw=self.w.source(file)
        row=next((r for r in self.w.catalogue()['inputs'] if r['file']==file),None)
        if not row or not row['song_id']:raise ValueError('Choose a registered track or variant')
        values=YamlDocument(raw).values
        version=self.w.review.db.one('SELECT value_json FROM platform_settings WHERE key=?',
                                     (self.version_key(row['song_id'],row['variant_id']),))
        return {'values':values,'metadata':row['metadata'],'version':json.loads(version['value_json']) if version else {},'credits':self.w.credits.assignment(row['song_id'],row['variant_id']),
                'file':file,'sha256':sha(raw)}

    @staticmethod
    def version_key(song,variant):
        return f'writing_lyric_version:{song}:{variant}'

    def save_version(self,file,version_name,version_note):
        source=self.source(file)
        values=source['values']
        key=self.version_key(identifier(values['song_id']),identifier(values['variant_id']))
        version={'version_name':version_name.strip(),'version_note':version_note.strip()}
        self.w.review.db.execute('INSERT INTO platform_settings(key,value_json) VALUES(?,?) '
                                 'ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json',(key,packed(version)))
        return version

    def save_credits(self,file,label,artists):
        with self.w.lock,gpu_lock('gbr-writing-catalogue:'+str(self.w.built.resolve())):
            path,raw=self.w.source(file)
            values=YamlDocument(raw).values
            song,variant=identifier(values.get('song_id')),identifier(values.get('variant_id'))
            label,artists=self.w.credits.checked(label,artists,self.w.credits.assignment(song,variant))
            catalogue=self.w.built/('track_list.csv' if variant=='1' else 'variant_list.csv')
            updated=csv_bytes(catalogue.read_bytes(),{'label':label,'artist':', '.join(artists)},Path(path).name)
            atomic_text(catalogue,updated.decode('utf-8'))
            with self.w.review.db.transaction() as connection:
                self.w.credits.store(connection,song,variant,label,artists)
                self.w.credits.catalogue_metadata(connection,song,variant,label,artists)
        return self.source(file)

    def existing(self,request):
        key=request['request_id']
        if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('Invalid save request ID')
        row=self.w.review.db.one('SELECT id,request_json FROM writing_tasks WHERE id=?',(key,))
        if row and json.loads(row['request_json']).get('manual_request')!=request:
            raise Conflict('This save request already has different content; reload before saving again')
        return row

    def draft(self,request,raw,changes,reviewer,source=None,metadata=None,extra=None):
        if not self.w.ready:raise ValueError('Launch GBR with the shared database before saving writing')
        frozen={'manual_request':request,'warnings':[],'catalogue_metadata':metadata or {},**(extra or {})}
        result=patch_fields(raw,changes,self.w.template)
        with self.w.review.db.transaction() as db:
            db.execute('INSERT INTO writing_tasks(id,kind,status,reviewer_id,source_path,source_sha256,source_yaml,request_json,prompt_json,result_yaml,result_json,created_at,completed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (request['request_id'],'manual_base' if metadata is not None else 'manual_caption','ready',reviewer,
                 str(source) if source else None,sha(raw),raw,packed(frozen),'[]',result,'{}',now(),now()))

    def save_base(self,request,reviewer):
        with self.w.lock,gpu_lock('gbr-writing-catalogue:'+str(self.w.built.resolve())):
            existing=self.existing(request)
            if not existing:
                title=re.sub(r'\s+','-',normal(request['title']))
                lyrics=normalize_lyrics(request['lyrics'],preserve_case=request.get('preserve_case',False))
                if not title or not title_key(title) or not lyrics:raise ValueError('Song name and lyrics are required')
                if any(char in title for char in '/\\\x00'):raise ValueError('Song name cannot contain directory separators')
                # Only the expressly edited writing fields change in a variant.
                source,raw=self.w.source(request['file']) if request.get('file') else (None,self.w.template)
                fallback=None
                if source:
                    if not request.get('source_sha256') or sha(raw)!=request['source_sha256']:
                        raise Conflict('Source YAML changed; reload the selected song before saving a variant')
                    fallback=self.source(request['file']).get('credits')
                album=normal(request.get('album_name',''));position=request.get('album_position')
                if position is not None and not album:raise ValueError('Choose an album before setting its position')
                label,artists=self.w.credits.checked(
                    request.get('label') if request.get('label') is not None else (fallback or {}).get('label') or 'gbr',
                    request.get('artists') if request.get('artists') is not None else (fallback or {}).get('artists',[]),fallback)
                metadata={k:normal(request.get(k,'')) for k in ('inspiration_author','inspiration_track')}
                metadata.update(label=label,artist=', '.join(artists))
                metadata.update(album_bool='t' if album else 'f',album_name=album,album_position=str(position) if position else '')
                languages=request.get('language')
                if languages is None:languages=YamlDocument(raw).values.get('language') or 'en'
                self.draft(request,raw,{'title':title,'lyrics':lyrics,'language':language_value(languages,lyrics)},reviewer,source,metadata)
        # publish owns the same cross-process lock. Do not acquire it recursively.
        result=self.w.publish(request['request_id'],'keep',0)
        publication=result['publication']
        version={field:(request.get(field) or '').strip() for field in ('version_name','version_note')}
        if any(version.values()):
            key=self.version_key(publication['song_id'],publication['variant_id'])
            self.w.review.db.execute('INSERT OR IGNORE INTO platform_settings(key,value_json) VALUES(?,?)',
                                     (key,packed(version)))
        return result

    def examples(self,field,query='',cluster='',source='both'):
        if field not in LABELS:raise ValueError('Choose a caption subsection')
        folder=self.w.root/'_01_writing/_references';styles=Styles(folder/'styles.csv');result=[];issues=[]
        terms=query.casefold().split()
        for row in styles.rows:
            if cluster and row['cluster']!=cluster:continue
            origin = 'official' if row.get('template_source') == 'minimax' else 'custom'
            if source != 'both' and origin != source:continue
            path=(folder/row['template'].replace('\\','/')).resolve()
            if not path.is_relative_to(folder.resolve()):continue
            try:
                if path.stat().st_size>200000:raise ValueError('Reference exceeds 200 KB')
                value=split_caption(path.read_text(encoding='utf-8-sig'))[field]
            except (OSError,UnicodeError,ValueError) as error:
                issues.append({'id':row['ID'],'error':str(error)});continue
            if not value:continue
            searchable=(row['ID']+' '+row['cluster']+' '+row['style_primary']+' '+value).casefold()
            if all(term in searchable for term in terms):result.append({'id':row['ID'],'cluster':row['cluster'],
                'version':row.get('version') or row['style_primary'],'text':value})
        return {'examples':result[:100],'total':len(result),'issues':issues}

    def auditions(self,field,template_id):
        if field not in LABELS:raise ValueError('Choose a caption subsection')
        folder=self.w.root/'_01_writing/_references';row=Styles(folder/'styles.csv').by_id.get(template_id)
        if not row:raise ValueError('Caption reference was not found')
        path=(folder/row['template'].replace('\\','/')).resolve()
        if not path.is_relative_to(folder.resolve()):raise ValueError('Caption reference is outside _references')
        raw=path.read_bytes();wanted=split_caption(raw.decode('utf-8-sig'))[field]
        key=lambda text:' '.join(text.casefold().split())
        if not wanted:return {'recordings':[],'rating':'Latest overall review bucket 4 or 5'}
        # Use the existing review, generation-provenance and playback records.
        # Exact subsection matches also find mix-and-match custom captions.
        records=self.w.review.db.all('''SELECT g.id,g.audio_id,s.title,r.average,r.bucket,
            m.parsed_json,gr.effective_json,gr.template_id,gr.template_sha256
            FROM generations g JOIN songs s ON s.id=g.song_id
            JOIN latest_reviews r ON r.audio_id=g.audio_id
            JOIN generation_metadata m ON m.generation_id=g.id
            LEFT JOIN generation_output_links link ON link.review_generation_id=g.id
            LEFT JOIN generation_runs gr ON gr.id=link.run_id
            WHERE r.bucket IN (4,5) ORDER BY r.average DESC,r.created_at DESC,g.id LIMIT 2000''')
        result=[];seen=set()
        for record in records:
            if record['audio_id'] in seen:continue
            metadata=json.loads(record['parsed_json']);effective=json.loads(record['effective_json'] or '{}')
            caption=effective.get('caption') or metadata.get('caption')
            matched=isinstance(caption,str) and key(split_caption(caption)[field])==key(wanted)
            if not caption:matched=record['template_id']==template_id and record['template_sha256']==sha(raw)
            if not matched or not self.w.review.archiver.available(record['audio_id']):continue
            seen.add(record['audio_id']);result.append({'id':record['id'],'title':record['title'],'score':record['average'],
                'bucket':record['bucket'],'match':'Exact caption subsection','playback_url':'/api/playback/'+record['id']+'?mode=full'})
            if len(result)>=8:break
        return {'recordings':result,'rating':'Latest overall review bucket 4 or 5'}

    def neighbor_take(self, template_id, revision):
        """Highest latest overall rating of an available exact-caption recording."""
        folder = self.w.root / '_01_writing/_references'
        row = Styles(folder/'styles.csv').by_id.get(template_id)
        if not row:
            raise ValueError('Caption reference was not found')
        path = (folder/row['template'].replace(chr(92), '/')).resolve()
        if not path.is_relative_to(folder.resolve()):
            raise ValueError('Caption reference is outside _references')
        raw = path.read_bytes()
        if sha(raw) != revision:
            raise Conflict('Caption reference changed. Refresh the designer.')
        wanted = ' '.join(raw.decode('utf-8-sig').split())
        records = self.w.review.db.all("""SELECT g.id,g.audio_id,s.title,r.average,
            m.parsed_json,gr.effective_json,gr.template_id,gr.template_sha256
            FROM generations g JOIN songs s ON s.id=g.song_id
            JOIN latest_reviews r ON r.audio_id=g.audio_id
            JOIN generation_metadata m ON m.generation_id=g.id
            LEFT JOIN generation_output_links link ON link.review_generation_id=g.id
            LEFT JOIN generation_runs gr ON gr.id=link.run_id
            WHERE r.average IS NOT NULL ORDER BY r.average DESC,r.created_at DESC,g.id""")
        for record in records:
            metadata = json.loads(record['parsed_json'] or '{}')
            effective = json.loads(record['effective_json'] or '{}')
            caption = effective.get('caption') or metadata.get('caption')
            matched = (' '.join(caption.split()) == wanted if isinstance(caption, str) and caption else
                       record['template_id'] == template_id and record['template_sha256'] == revision)
            if matched and self.w.review.archiver.available(record['audio_id']):
                return {'take': {'id': record['id'], 'title': record['title'], 'score': record['average'],
                                 'playback_url': '/api/playback/'+record['id']+'?mode=full'}}
        return {'take': None}

    def save_caption(self,request,reviewer):
        folder=self.w.root/'_01_writing/_references'
        with self.w.lock:
            existing=self.existing(request)
            if existing:
                task=self.w.task(request['request_id']);saved=json.loads(task['request_json'])['caption_save']
                return self.w.save_caption_template(task['id'],saved['id'],'custom',saved['extra'])
            designer = None
            if 'recipe' in request:
                recipe = Recipe.model_validate(request['recipe'])
                designer = render(folder, recipe, request.get('edited_caption'))
                cluster, caption = recipe.root, designer['caption']
                if not (recipe.source_text or recipe.imported) and not any(v for k, v in designer['fields'].items() if k != 'basic'):
                    raise ValueError('Add musical detail before saving the recipe')
            else:
                cluster = request['cluster'].strip()
                caption = compose(request['fields'])
            version=request.get('version','').strip()
            if not cluster or not title_key(cluster):raise ValueError('A cluster is required')
            with gpu_lock('gbr-caption-catalogue:'+str(folder.resolve())):
                rows=Styles(folder/'styles.csv').rows
                if cluster not in {r['cluster'] for r in rows}:
                    raise ValueError('Choose an existing caption root')
                # Reserve unfinished saves too, so a failed file write never steals a name.
                for row in self.w.review.db.all("SELECT request_json FROM writing_tasks WHERE kind='manual_caption'"):
                    saved=json.loads(row['request_json']).get('caption_save')
                    if saved:rows.append(saved['row'])
                pairs={(r['cluster'].casefold(),(r.get('version') or ('' if r.get('template_source')=='custom' and r['style_primary']==r['cluster'] else r['style_primary'])).casefold()) for r in rows}
                chosen=version;suffix=2
                while (cluster.casefold(),chosen.casefold()) in pairs:
                    chosen=(version+'-'+str(suffix)) if version else '-'+str(suffix);suffix+=1
                stem=title_key(cluster)+(('-'+title_key(chosen)) if chosen else '')
                # IDs are portable ASCII; display names and caption text retain Unicode.
                template_id=title_key(unicodedata.normalize('NFKD',stem).encode('ascii','ignore').decode())[:110] or 'caption'
                if len(template_id)<2:template_id+='-caption'
                candidate=template_id;suffix=2
                used={r['ID'] for r in rows}
                while candidate in used or (folder/'_custom_templates'/(candidate+'.txt')).exists():
                    candidate=template_id+'-'+str(suffix);suffix+=1
                extra={'version':chosen}
                saved={'id':candidate,'extra':extra,'row':{'ID':candidate,'cluster':cluster,'style_primary':chosen or cluster,'template_source':'custom',**extra}}
                self.draft(request,self.w.template,{'caption':caption,'cluster':cluster,'style':chosen or cluster},reviewer,extra={'caption_save':saved, 'designer':designer})
            return self.w.save_caption_template(request['request_id'],candidate,'custom',extra)

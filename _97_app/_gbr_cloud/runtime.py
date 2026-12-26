"""Thin Workers bindings. Imported only inside the Cloudflare Python runtime."""
import hashlib
import time


def py(value):return value.to_py() if hasattr(value,'to_py') else value


# D1 is itself the capacity authority. Never reject a healthy request just
# because an unrelated request on this isolate received an overload response.
# In particular, .all() is also used by INSERT/UPDATE ... RETURNING, so do not
# automatically repeat arbitrary SQL on a transport failure.

class Database:
    def __init__(self,binding):
        self.binding=binding
        self.metrics={'calls':0,'statements':0,'rows_read':0,'rows_written':0,'metadata_results':0,'duration_ms':0.0,'errors':0}
    def record(self,result,count,started):
        self.metrics['calls']+=1
        self.metrics['statements']+=count
        self.metrics['duration_ms']+=(time.monotonic()-started)*1000
        # D1 returns actual rows read/written in each result's meta. Missing
        # metadata is distinguishable from a measured zero; never log SQL or binds.
        try:
            rows=result if isinstance(result,list) else [result]
            for row in rows:
                meta=py(row.get('meta') if isinstance(row,dict) else getattr(row,'meta',None))
                if not isinstance(meta,dict):continue
                if not all(type(meta.get(k)) in (int,float) for k in ('rows_read','rows_written')):continue
                self.metrics['metadata_results']+=1
                for key in ('rows_read','rows_written'):self.metrics[key]+=int(meta[key])
        except Exception:
            pass
    def server_timing(self):
        m=self.metrics
        coverage=m['metadata_results']==m['statements'] and m['statements']>0
        values=[f"d1;dur={m['duration_ms']:.2f}",f"d1-calls;desc={m['calls']}",f"d1-statements;desc={m['statements']}",
            f"d1-metadata-results;desc={m['metadata_results']}",f"d1-errors;desc={m['errors']}"]
        if coverage:values.extend(f"d1-{k.replace('_','-')};desc={m[k]}" for k in ('rows_read','rows_written'))
        return ', '.join(values)
    def prepare(self,sql,args):
        # D1 INTEGERs can exceed JavaScript's safe Number range. Bind them as exact SQL text.
        values=[str(v) if type(v) is int and abs(v)>2**53-1 else v for v in args]
        return self.binding.prepare(sql).bind(*[bytes(v) if isinstance(v,bytearray) else v for v in values])
    async def all(self,sql,args=()):
        started=time.monotonic();response=None
        try:
            response=await self.prepare(sql,args).all()
            if not response.success:raise RuntimeError(str(response.error))
            return py(response.results)
        except Exception:
            self.metrics['errors']+=1
            raise
        finally:self.record(response,1,started)
    async def batch(self,statements):
        # The Workers SDK unwraps prepared statements. Pre-converting this list
        # creates borrowed Python proxies which expire before D1 consumes them.
        started=time.monotonic();result=None
        statements=list(statements)
        try:
            response=await self.binding.batch([self.prepare(sql,args) for sql,args in statements])
            result=py(response)
            return result
        except Exception:
            self.metrics['errors']+=1
            raise
        finally:self.record(result,len(statements),started)


class Objects:
    def __init__(self,binding):self.binding=binding
    async def delete(self,key):await self.binding.delete(key)
    async def object_size(self,key):
        value=await self.binding.head(key)
        return int(value.size) if value is not None else None
    async def inventory(self,cursor=''):
        options={'limit':1000}
        if cursor:options['cursor']=cursor
        page=await self.binding.list(options)
        groups={}
        for obj in page.objects:
            key=str(obj.key);parts=key.split('/')
            prefix='/'.join(parts[:3]) if key.startswith('gbr/studio/') else '/'.join(parts[:2])
            group=groups.setdefault(prefix or '(root)',{'objects':0,'bytes':0})
            group['objects']+=1;group['bytes']+=int(obj.size)
        return {'groups':groups,'cursor':str(page.cursor) if page.truncated else None}

    async def read(self,key,limit):
        value=await self.binding.get(key)
        if value is None:raise ValueError('Required cloud object is unavailable')
        if value.size>limit:raise ValueError('Cloud object exceeds its read limit')
        return bytes(py(await value.arrayBuffer()))
    async def put(self,key,raw,mime):
        await self.binding.put(key,bytes(raw),{'httpMetadata':{'contentType':mime}})
    async def read_version(self,key,limit):
        value=await self.binding.get(key)
        if value is None:return None,None
        if value.size>limit:raise ValueError('Cloud object exceeds its read limit')
        return bytes(py(await value.arrayBuffer())),str(value.etag)
    async def compare_put(self,key,raw,etag):
        condition={'etagMatches':etag} if etag else {'etagDoesNotMatch':'*'}
        value=await self.binding.put(key,bytes(raw),{'onlyIf':condition,'httpMetadata':{'contentType':'application/json'}})
        return value is not None
    async def copy_from(self,source,source_key,key,mime,digest):
        value=await source.binding.get(source_key)
        if value is None:raise ValueError('Verified private asset is unavailable')
        await self.binding.put(key,value.body,{'httpMetadata':{'contentType':mime},'customMetadata':{'sha256':digest}})
    async def chunks(self,key,start,length):
        value=await self.binding.get(key,{'range':{'offset':start,'length':length}})
        if value is None:raise ValueError('Cloud asset is unavailable')
        reader=value.body.getReader()
        try:
            while True:
                part=await reader.read()
                if part.done:break
                yield bytes(py(part.value))
        finally:reader.releaseLock()
    async def write_stream(self,key,stream,size,digest,mime):
        upload=await self.binding.createMultipartUpload(key,{'httpMetadata':{'contentType':mime},'customMetadata':{'sha256':digest or ''}})
        parts=[];buffer=bytearray();hasher=hashlib.sha256();received=0
        try:
            async for block in stream:
                received+=len(block)
                if received>size:raise ValueError('Upload exceeds its declared size')
                hasher.update(block);buffer.extend(block)
                while len(buffer)>=8*1024**2:
                    raw=bytes(buffer[:8*1024**2]);del buffer[:8*1024**2]
                    parts.append(await upload.uploadPart(len(parts)+1,raw))
            if received!=size or (digest is not None and hasher.hexdigest()!=digest):raise ValueError('Upload checksum or size mismatch')
            if buffer:parts.append(await upload.uploadPart(len(parts)+1,bytes(buffer)))
            await upload.complete(parts)
            return hasher.hexdigest()
        except BaseException:
            await upload.abort()
            raise
    async def begin_upload(self,key,mime,digest):
        upload=await self.binding.createMultipartUpload(key,{'httpMetadata':{'contentType':mime},'customMetadata':{'sha256':digest}})
        return str(upload.uploadId)
    async def upload_part(self,key,identifier,number,raw):
        upload=self.binding.resumeMultipartUpload(key,identifier)
        return py(await upload.uploadPart(number,bytes(raw)))
    async def complete_upload(self,key,identifier,parts):
        upload=self.binding.resumeMultipartUpload(key,identifier)
        await upload.complete(parts)

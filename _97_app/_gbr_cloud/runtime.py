"""Thin Workers bindings. Imported only inside the Cloudflare Python runtime."""
import hashlib
import time


def py(value):return value.to_py() if hasattr(value,'to_py') else value


# Per-isolate safety valve: a D1 overload response stops this isolate from
# immediately feeding more work into the same database. It is not a global quota.
_busy_until=0.0
_overloads=[]


def check_capacity():
    if time.monotonic()<_busy_until:
        raise RuntimeError('D1 database overloaded — cooldown active')


def mark_overload(error):
    global _busy_until
    message=str(error).lower()
    # A request's own resource exhaustion is not evidence the database is overloaded.
    if 'overloaded' in message and 'cooldown active' not in message:
        stamp=time.monotonic()
        _overloads[:]=[t for t in _overloads if stamp-t<5]+[stamp]
        if len(_overloads)>=3:
            _busy_until=stamp+1
            _overloads.clear()


class Database:
    def __init__(self,binding):self.binding=binding
    def prepare(self,sql,args):
        # D1 INTEGERs can exceed JavaScript's safe Number range. Bind them as exact SQL text.
        values=[str(v) if type(v) is int and abs(v)>2**53-1 else v for v in args]
        return self.binding.prepare(sql).bind(*[bytes(v) if isinstance(v,bytearray) else v for v in values])
    async def all(self,sql,args=()):
        check_capacity()
        try:
            response=await self.prepare(sql,args).all()
            if not response.success:raise RuntimeError(str(response.error))
            return py(response.results)
        except Exception as error:
            mark_overload(error)
            raise
    async def batch(self,statements):
        # The Workers SDK unwraps prepared statements. Pre-converting this list
        # creates borrowed Python proxies which expire before D1 consumes them.
        check_capacity()
        try:
            response=await self.binding.batch([self.prepare(sql,args) for sql,args in statements])
            return py(response)
        except Exception as error:
            mark_overload(error)
            raise


class Objects:
    def __init__(self,binding):self.binding=binding
    async def delete(self,key):await self.binding.delete(key)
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

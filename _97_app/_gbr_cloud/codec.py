"""Bounded, verified payloads compatible with the existing D1 export."""
import gzip
import hashlib
import json
import re
import zlib

PREFIX='gbr/v2/payloads/sha256/'
MAX_JSON=12*1024**2


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha(raw):return hashlib.sha256(raw).hexdigest()


def pack(raw,kind='text'):
    digest=sha(raw)
    return {'format':'gbr-payload-v1','type':kind,'sha256':digest,'size_bytes':len(raw),
            'key':PREFIX+digest[:2]+'/'+digest+'.gz'},gzip.compress(raw,mtime=0)


def unpack(raw,ref,limit=MAX_JSON):
    digest=ref.get('sha256','');size=ref.get('size_bytes')
    if not re.fullmatch('[a-f0-9]{64}',digest) or type(size) is not int or not 0<=size<=limit:
        raise ValueError('Payload is too large for an interactive request')
    if ref.get('key')!=PREFIX+digest[:2]+'/'+digest+'.gz' or ref.get('type') not in {'text','bytes'}:
        raise ValueError('Invalid payload reference')
    decoder=zlib.decompressobj(31)
    data=decoder.decompress(raw,size+1)
    if len(data)!=size or not decoder.eof or decoder.unused_data or sha(data)!=digest:
        raise ValueError('Payload checksum mismatch')
    return data if ref['type']=='bytes' else data.decode('utf-8')


async def put_json(bucket,value):
    raw=canonical(value).encode()
    if len(raw)>MAX_JSON:raise ValueError('Project exceeds the 12 MiB limit')
    ref,compressed=pack(raw)
    await bucket.put(ref['key'],compressed,'application/gzip')
    return ref


async def get_json(bucket,ref):
    return json.loads(unpack(await bucket.read(ref['key'],MAX_JSON),ref))

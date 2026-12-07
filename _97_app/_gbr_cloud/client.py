"""Paired-device transport. Credentials stay in a local, private configuration file."""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit,quote
from urllib.request import Request,build_opener,HTTPRedirectHandler

USER_AGENT='GBR-Studio/0.1 (+https://github.com/stst368-code/good-boy-records)'


def request_headers(headers=None):
    # workers.dev rejects urllib's library-default identity before the Worker.
    return {'User-Agent':USER_AGENT,'Accept':'application/json','X-GBR-Request':'1',**(headers or {})}


def response_error(error):
    raw=error.read(16000)
    try:message=json.loads(raw).get('detail','Cloud request failed')
    except (ValueError,AttributeError):
        if error.code==403 and re.search(rb'error\s*(?:code\s*)?:?\s*1010\b',raw,re.IGNORECASE):
            message='Cloudflare blocked the desktop request before it reached Studio (HTTP 403, error 1010). Update GBR on this machine and retry.'
        else:message='Cloud request failed (HTTP '+str(error.code)+')'
    return CloudError(error.code,str(message))


class CloudError(RuntimeError):
    def __init__(self,status,message):self.status=status;super().__init__(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def origin(value):
    parsed=urlsplit(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
        raise ValueError('Enter the Studio origin, without credentials or a path')
    if parsed.scheme!='https' and not (parsed.scheme=='http' and parsed.hostname in {'localhost','127.0.0.1','::1'}):
        raise ValueError('Cloud Studio requires HTTPS')
    if not parsed.hostname:raise ValueError('Enter the Studio URL')
    return value.rstrip('/')


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):h.update(block)
    return h.hexdigest()


class Client:
    def __init__(self,url,token=None):self.url=origin(url);self.token=token

    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text(encoding='utf-8'))
        return cls(data['url'],data['token'])

    def request(self,path,body=None,*,method=None,headers=None,raw=False):
        if not path.startswith('/api/') or '\\' in path or '..' in path.split('/'):
            raise ValueError('Invalid cloud endpoint')
        supplied=request_headers(headers)
        if self.token:supplied['Authorization']='Bearer '+self.token
        if body is not None and isinstance(body,(dict,list)):
            body=json.dumps(body,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode();supplied['Content-Type']='application/json'
        request=Request(self.url+path,data=body,method=method or ('POST' if body is not None else 'GET'),headers=supplied)
        try:
            with build_opener(NoRedirect()).open(request,timeout=90) as response:
                data=response.read()
                return data if raw else json.loads(data)
        except HTTPError as error:
            raise response_error(error) from None

    def upload(self,path):
        path=Path(path);checksum=digest(path);size=path.stat().st_size
        known=self.request('/api/cloud/objects/'+checksum)
        if known:
            if known['size']!=size:raise ValueError('Cloud object size differs')
            return {'sha256':checksum,'size':size}
        mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if size<=8*1024**2:
            with path.open('rb') as stream:
                self.request('/api/cloud/objects/'+checksum,stream,method='PUT',headers={'Content-Length':str(size),'Content-Type':mime})
        else:
            transfer=self.request('/api/cloud/uploads',{'sha256':checksum,'size':size,'mime':mime})
            with path.open('rb') as stream:
                index=0
                while block:=stream.read(8*1024**2):
                    index+=1
                    self.request('/api/cloud/uploads/'+transfer['id']+'/'+str(index),block,method='PUT',headers={'Content-Length':str(len(block)),'Content-Type':'application/octet-stream'})
            self.request('/api/cloud/uploads/'+transfer['id']+'/complete',{})
        return {'sha256':checksum,'size':size}

    def download(self,asset,directory):
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        suffix=mimetypes.guess_extension(asset.get('mime','')) or '.bin'
        destination=directory/(asset['sha256']+suffix)
        if destination.is_file() and digest(destination)==asset['sha256']:return destination
        request=Request(self.url+'/api/preparation/artifacts/'+quote(asset['id'],safe=''),headers=request_headers({'Authorization':'Bearer '+self.token,'Accept':'*/*'}))
        fd,name=tempfile.mkstemp(prefix='.download-',dir=directory)
        try:
            checksum=hashlib.sha256();received=0
            with os.fdopen(fd,'wb') as target,build_opener(NoRedirect()).open(request,timeout=90) as response:
                while block:=response.read(1024**2):
                    received+=len(block)
                    if received>asset['size']:raise ValueError('Cloud asset exceeds its declared size')
                    target.write(block);checksum.update(block)
                target.flush();os.fsync(target.fileno())
            if received!=asset['size'] or checksum.hexdigest()!=asset['sha256']:raise ValueError('Downloaded asset failed verification')
            Path(name).replace(destination)
            return destination
        except HTTPError as error:
            raise response_error(error) from None
        finally:Path(name).unlink(missing_ok=True)


def enrol(url,code,path,name):
    result=Client(url).request('/api/cloud/enrol',{'code':code,'name':name})
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix='.cloud-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as target:
            json.dump({'url':origin(url),'id':result['id'],'token':result['token'],'name':result['name']},target)
            target.flush();os.fsync(target.fileno())
        try:os.chmod(temporary,0o600)
        except OSError:pass
        Path(temporary).replace(path)
    finally:Path(temporary).unlink(missing_ok=True)
    return {'url':origin(url),'name':result['name'],'paired':True}

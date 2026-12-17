"""Owner sessions and individually revocable device keys; no Cloudflare keys in browsers."""
import base64
import hashlib
import hmac
import json
import secrets
import time

PASSWORD_ITERATIONS=100000  # Workers Web Crypto's per-derivation ceiling.


def password_hash(password):
    if len(password)<12:raise ValueError('Use a Studio password of at least 12 characters')
    salt=secrets.token_hex(16);iterations=PASSWORD_ITERATIONS
    return f'{iterations}:{salt}:'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),iterations).hex()


async def password_ok(password,encoded):
    try:
        iterations,salt,expected=encoded.split(':')
        iterations=int(iterations);salt=bytes.fromhex(salt)
        if not 1<=iterations<=PASSWORD_ITERATIONS or len(salt)!=16 or len(expected)!=64:return False
        actual=await derive(password,salt,iterations)
        return hmac.compare_digest(actual.hex(),expected)
    except (ValueError,TypeError):return False


async def derive(password,salt,iterations):
    if hasattr(hashlib,'pbkdf2_hmac'):
        return hashlib.pbkdf2_hmac('sha256',password.encode(),salt,iterations)
    from js import crypto,Object
    from pyodide.ffi import to_js
    key=await crypto.subtle.importKey('raw',to_js(password.encode()),'PBKDF2',False,to_js(['deriveBits']))
    parameters=to_js({'name':'PBKDF2','hash':'SHA-256','salt':salt,'iterations':iterations},dict_converter=Object.fromEntries)
    return (await crypto.subtle.deriveBits(parameters,key,256)).to_bytes()


async def account_password_hash(password):
    salt=secrets.token_bytes(16)
    return f'{PASSWORD_ITERATIONS}:{salt.hex()}:'+(await derive(password,salt,PASSWORD_ITERATIONS)).hex()


def session(secret,password,username='simon',revision=0):
    payload=base64.urlsafe_b64encode(json.dumps({'expires':int(time.time())+14*86400,
        'password':hashlib.sha256(password.encode()).hexdigest(),'username':username,'revision':revision}).encode()).decode().rstrip('=')
    return payload+'.'+hmac.new(secret.encode(),payload.encode(),'sha256').hexdigest()


def session_claims(token,secret):
    try:
        payload,signature=token.split('.')
        if not hmac.compare_digest(signature,hmac.new(secret.encode(),payload.encode(),'sha256').hexdigest()):return None
        value=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
        return value if value['expires']>time.time() else None
    except (ValueError,TypeError,KeyError):return None


def session_matches(claims,password,revision=0):
    return bool(claims and password and claims.get('revision',0)==revision and
                hmac.compare_digest(claims['password'],hashlib.sha256(password.encode()).hexdigest()))


def session_ok(token,secret,password,username='simon'):
    claims=session_claims(token,secret)
    return bool(claims and claims.get('username','simon')==username and session_matches(claims,password))

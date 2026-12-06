"""Owner sessions and individually revocable device keys; no Cloudflare keys in browsers."""
import base64
import hashlib
import hmac
import json
import secrets
import time


def password_hash(password):
    if len(password)<12:raise ValueError('Use a Studio password of at least 12 characters')
    salt=secrets.token_hex(16);iterations=600000
    return f'{iterations}:{salt}:'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),iterations).hex()


def password_ok(password,encoded):
    try:
        iterations,salt,expected=encoded.split(':')
        return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(iterations)).hex(),expected)
    except (ValueError,TypeError):return False


def session(secret,password):
    payload=base64.urlsafe_b64encode(json.dumps({'expires':int(time.time())+14*86400,'password':hashlib.sha256(password.encode()).hexdigest()}).encode()).decode().rstrip('=')
    return payload+'.'+hmac.new(secret.encode(),payload.encode(),'sha256').hexdigest()


def session_ok(token,secret,password):
    try:
        payload,signature=token.split('.')
        if not hmac.compare_digest(signature,hmac.new(secret.encode(),payload.encode(),'sha256').hexdigest()):return False
        value=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
        return value['expires']>time.time() and hmac.compare_digest(value['password'],hashlib.sha256(password.encode()).hexdigest())
    except (ValueError,TypeError,KeyError):return False

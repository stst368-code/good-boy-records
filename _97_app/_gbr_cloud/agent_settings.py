"""Safe, machine-specific configuration shared by Studio and the standalone agent."""
from urllib.parse import urlsplit

DEFAULTS={'music':True,'processing':True,'alignment':True,'fallback_only':False,'comfy_url':''}


def validate(value):
    if not isinstance(value,dict) or set(value)!=set(DEFAULTS):
        raise ValueError('Choose all worker settings')
    if any(type(value[k]) is not bool for k in DEFAULTS if k!='comfy_url'):
        raise ValueError('Worker switches must be true or false')
    address=value['comfy_url']
    if not isinstance(address,str) or len(address)>240:raise ValueError('Invalid ComfyUI endpoint')
    address=address.strip().rstrip('/')
    if address:
        p=urlsplit(address)
        if (p.scheme not in ('http','https') or p.hostname not in ('localhost','127.0.0.1','::1')
                or p.username or p.password or p.path or p.query or p.fragment
                or (p.port is not None and not 1<=p.port<=65535)):
            raise ValueError('Use a loopback URL, e.g. http://127.0.0.1:8188')
    return {**value,'comfy_url':address}


async def settings(studio,device):
    import json
    row=await studio.one('SELECT settings_json,revision FROM gbr_cloud_agent_settings WHERE device_id=?',(device,))
    return {'settings':json.loads(row['settings_json']) if row else dict(DEFAULTS),'revision':row['revision'] if row else 0}

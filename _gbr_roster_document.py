"""Read roster documents in both the cloud builder and the Studio apps."""
import json


FORMAT = 'gbr-roster-v1'


def profile_document(raw=None):
    result = json.loads(raw) if raw else {'format': FORMAT, 'labels': [], 'tracks': {}}
    if result.get('format') != FORMAT or not isinstance(result.get('labels'), list) or not isinstance(result.get('tracks'), dict):
        raise ValueError('The live roster has an unsupported format')
    return result

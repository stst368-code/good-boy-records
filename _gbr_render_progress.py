"""Small atomic progress files shared by the native controller and subprocesses."""
import json
import os
from pathlib import Path
import tempfile


def report(request,phase,message,fraction=None):
    destination=request.get('progress_file')
    if not destination:return
    destination=Path(destination)
    value={'phase':phase,'message':message}
    if fraction is not None:value['fraction']=max(0,min(1,float(fraction)))
    fd,name=tempfile.mkstemp(prefix='.progress-',dir=destination.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as target:json.dump(value,target)
        Path(name).replace(destination)
    finally:Path(name).unlink(missing_ok=True)

"""Public audio encoding on a paired native machine, never in a Worker."""
import json
from pathlib import Path
import shutil
import subprocess


def prepare(request,client,assets,folder):
    from _gbr_preparation.publishing import public_flac
    options=request['recipe']['release_options'];folder=Path(folder)
    master=client.download(assets[options['master_id']],folder)
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:raise ValueError('FFmpeg is required to encode public audio')
    output=folder/'audio.mp3'
    reply=subprocess.run([ffmpeg,'-nostdin','-v','error','-n','-i',str(master),'-map','0:a:0','-map_metadata','-1',
        '-c:a','libmp3lame','-q:a','2','-ar','44100','-ac','2',str(output)],capture_output=True,timeout=900)
    if reply.returncode:raise ValueError('Web audio encoding failed: '+reply.stderr[-1200:].decode(errors='replace'))
    outputs=[]
    if options.get('include_flac',True):
        flac=folder/'audio.flac';public_flac(master,flac)
        outputs.append({'output':str(flac),'artifact_kind':'release_asset','metadata':{'logical':'audio.flac'}})
    composed=None
    if layers:=options.get('artwork_layers'):
        from PIL import Image,ImageOps
        for role in ('background','middle','foreground'):
            source=client.download(assets[layers[role]],folder)
            with Image.open(source) as image:
                layer=ImageOps.exif_transpose(image).convert('RGBA')
                layer.thumbnail((1200,1200),Image.Resampling.LANCZOS)
            if composed is not None and layer.size!=composed.size:raise ValueError('Artwork layers must share the same image dimensions')
            target=folder/('depth-'+role+'.webp');layer.save(target,format='WEBP',quality=90,method=4)
            outputs.append({'output':str(target),'artifact_kind':'release_asset','metadata':{'logical':target.name}})
            composed=Image.alpha_composite(composed,layer) if composed is not None else layer
    if options.get('artwork_id'):
        from PIL import Image,ImageOps
        cover=client.download(assets[options['artwork_id']],folder);target=folder/'cover.jpg'
        with Image.open(cover) as image:ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'),(1024,1024)).save(target,format='JPEG',quality=93)
        outputs.append({'output':str(target),'artifact_kind':'release_asset','metadata':{'logical':'cover.jpg'}})
    elif composed is not None:
        target=folder/'cover.jpg';ImageOps.fit(composed.convert('RGB'),(1024,1024)).save(target,format='JPEG',quality=93)
        outputs.append({'output':str(target),'artifact_kind':'release_asset','metadata':{'logical':'cover.jpg'}})
    return {'output':str(output),'artifact_kind':'release_asset','metadata':{'logical':'audio.mp3'},'additional_outputs':outputs}

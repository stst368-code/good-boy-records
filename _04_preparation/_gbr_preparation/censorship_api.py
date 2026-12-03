"""Studio-authorised global dictionary endpoints; no audio work is dispatched."""
from pathlib import Path
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import Response,FileResponse
from .censorship import Dictionary,runtime


def router(root,review,prep,publisher,access):
    service=Dictionary(review.db,root,publisher);prep.censorship=service
    def host(request:Request):
        if not access(request):raise HTTPException(403,'Pair this device in Settings for Studio access')
    routes=APIRouter(prefix='/api/censorship',dependencies=[Depends(host)])
    @routes.get('')
    def get():return service.get()
    @routes.get('/runtime')
    def compiled():return runtime(service.get())
    @routes.get('/matcher.js')
    def matcher():return FileResponse(Path(__file__).resolve().parents[2]/'_96_website/vocal-censor.js',media_type='text/javascript',headers={'Cache-Control':'no-cache'})
    @routes.post('')
    def mutate(body:dict):return service.mutate(body)
    @routes.post('/preview')
    def preview(body:dict):return service.preview(body)
    @routes.post('/analyse')
    def analyse(body:dict):
        words=body.get('words')
        if not isinstance(words,list) or len(words)>20000 or any(not isinstance(w,dict) or not isinstance(w.get('text'),str) or len(w['text'])>200 for w in words):raise ValueError('Use up to 20,000 short lyric words')
        return {'words':service.matcher().annotate(words),'revision':service.get(copy=False)['revision']}
    @routes.post('/import-preview')
    def import_preview(body:dict):return service.import_preview(body)
    @routes.get('/export/{kind}')
    def export(kind:str):
        raw,mime=service.export(kind)
        return Response(raw,media_type=mime,headers={'Content-Disposition':f'attachment; filename="gbr-censorship.{kind}"'})
    @routes.post('/publish')
    def publish(body:dict):
        try:return service.publish(body)
        except Exception as exc:
            from .publishing import error_text
            raise HTTPException(400,error_text(exc)) from exc
    return routes,service

"""Build/deploy Studio and connect user-owned machines through the normal launcher."""
import argparse
import ast
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'_97_app/_gbr_cloud'
RUNTIME=ROOT/'_97_app/_runtime'
DEVICE=RUNTIME/'cloud-device.json'
WINDOWS=sys.platform=='win32'


def build_directory():
    if not WINDOWS:return RUNTIME/'cloud-build'
    # Pyodide's Windows CLI cannot reliably access files across drive letters.
    # Keep the project, its tool cache and its interpreters on the same drive.
    local=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')
    installation=hashlib.sha256(str(ROOT.resolve()).encode()).hexdigest()[:12]
    return local/'GoodBoyRecords'/'cloud-deploy'/installation/'build'


def deployment_environment(folder):
    environment=os.environ.copy()
    for key in ('VIRTUAL_ENV','CONDA_PREFIX','UV_PYTHON','UV_PROJECT_ENVIRONMENT','PYTHONHOME'):
        environment.pop(key,None)
    if WINDOWS:
        environment.update(UV_CACHE_DIR=str(folder.parent/'uv-cache'),
            UV_PYTHON_INSTALL_DIR=str(folder.parent/'python'),UV_LINK_MODE='copy')
    tooling=RUNTIME/'cloud-tooling'
    if tooling.is_dir():environment['PYTHONPATH']=str(tooling)
    return environment


def validate_cloud_modules(package):
    """Fail the build on missing local imports, including lazy endpoint imports.

    Wrangler's package check does not necessarily execute functions containing
    imports, so a successful deployment alone cannot catch a missing module.
    """
    missing=set()
    for file in package.glob('*.py'):
        for node in ast.walk(ast.parse(file.read_text(encoding='utf-8'),filename=str(file))):
            if isinstance(node,ast.ImportFrom):
                if node.level==1 and node.module:
                    names=[node.module]
                elif node.level==1:
                    names=[alias.name for alias in node.names if (SOURCE/(alias.name+'.py')).is_file()]
                elif node.level==0 and node.module and node.module.startswith('_gbr_cloud.'):
                    names=[node.module.removeprefix('_gbr_cloud.')]
                else:
                    names=[]
            elif isinstance(node,ast.Import):
                names=[alias.name.removeprefix('_gbr_cloud.') for alias in node.names
                       if alias.name.startswith('_gbr_cloud.')]
            else:
                continue
            for name in names:
                module=package.joinpath(*name.split('.'))
                if not module.with_suffix('.py').is_file() and not (module/'__init__.py').is_file():
                    missing.add(f'{file.name}:{node.lineno} → {name}')
    if missing:
        raise ValueError('Cloud deployment is missing imported modules: '+', '.join(sorted(missing)))


def build(destination=None):
    destination=Path(destination or build_directory()).resolve()
    destination.mkdir(parents=True,exist_ok=True)
    code=destination/'_src';code.mkdir(exist_ok=True)
    package=code/'_gbr_cloud';package.mkdir(exist_ok=True)
    for name in ['__init__.py','access.py','api.py','auth.py','codec.py','collaboration.py','library_page.py','release_catalogue.py','controller_api.py','core.py','dictionary.py','worker_parameters.py','members.py','runtime.py','publication.py','release_restriction.py','images.py','video.py','history.py','roster.py','recording_sources.py','recording_settings.py','recording_archive.py','archive_optimization.py','signal_analysis.py','source_manifest.py','hosted_generation.py','campaigns.py','campaign_spec.py','hosted_inputs.py','hosted_writing.py','writing_export.py','lyric_migration.py','catalogue_management.py','exception_recovery.py','identity_repair.py','identity_sql.py','agent_settings.py','research.py','research_backfill.py','review_ledger.py','pending_review.py','ledger_reconcile.py','track_downloads.py','sync_repair.py']:
        shutil.copyfile(SOURCE/name,package/name)
    import base64,zlib
    writer=code/'_gbr_writing';writer.mkdir(exist_ok=True)
    for name in ('__init__.py','caption_components.py','caption_fields.py','caption_terms.py','caption_recipe.py','caption_context.py','caption_import.py'):
        shutil.copyfile(ROOT/'_01_writing/_gbr_writing'/name,writer/name)
    refs=ROOT/'_01_writing/_references'
    files={p.relative_to(refs).as_posix():p.read_bytes().decode('utf-8') for p in refs.rglob('*')
           if p.is_file() and '.caption-history' not in p.parts and (p.suffix=='.txt' or p.name in ('styles.csv','custom-components.json'))}
    # The catalogue's age filters need actual revision dates, not deployment time.
    dates={}
    try:
        log=subprocess.run(['git','log','--format=GBR_DATE:%ct','--name-only','--','_01_writing/_references'],
                           cwd=ROOT,capture_output=True,text=True,check=True,timeout=30).stdout
        stamp=None
        for line in log.splitlines():
            if line.startswith('GBR_DATE:'):stamp=int(line.split(':',1)[1])
            elif stamp and line.startswith('_01_writing/_references/'):
                dates.setdefault(line.removeprefix('_01_writing/_references/'),stamp)
    except (OSError,subprocess.SubprocessError,ValueError):
        pass
    (package/'_caption_seed.py').write_text('DATES='+repr(dates)+'\n'+'DATA='+repr(base64.b64encode(zlib.compress(json.dumps(files,ensure_ascii=False).encode(),9)).decode())+'\n',encoding='utf-8')
    import csv
    style_sources={}
    with (refs/'styles.csv').open(encoding='utf-8-sig',newline='') as stream:
        style_sources={r['ID']:r.get('template_source') for r in csv.DictReader(stream)}
    legacy_research=ROOT/'_96_website/_data/_analytics/generations.json'
    legacy_links=[]
    if legacy_research.is_file():
        for row in json.loads(legacy_research.read_text(encoding='utf-8')).get('generations',[]):
            if row.get('catalogue_id'):
                legacy_links.append({k:row.get(k) for k in ('catalogue_id','audio_file','encoder_seed','sampler_seed')})
    (package/'_research_seed.py').write_text('STYLE_SOURCES='+repr(style_sources)+'\nLEGACY_LINKS='+repr(legacy_links)+'\n',encoding='utf-8')

    workflow_dir=ROOT/'_99_tools/_workers_comfyui/_workflows'
    workflow={field:json.loads((workflow_dir/name).read_text(encoding='utf-8'))
              for field,name in [('graph','music-full.json'),('bindings','music-bindings.json')]}
    (package/'_music_workflow_seed.py').write_text('WORKFLOW='+repr(workflow)+'\n',encoding='utf-8')
    shutil.copyfile(SOURCE/'entry.py',code/'entry.py')
    sys.path.insert(0,str(ROOT))
    from _gbr_censorship import baseline
    (package/'_bundled_data.py').write_text('import json\nBASELINE=json.loads('+repr(json.dumps(baseline(),ensure_ascii=False))+')\n',encoding='utf-8')
    for name in ['_gbr_genre_roots.py','_gbr_censorship.py','_gbr_vocals.py','_gbr_lyrics.py','_gbr_render_policy.py','_gbr_alignment.py','_gbr_syllables.py','_gbr_alignment_study.py','_gbr_generation_lineage.py','_gbr_review_defects.py','_gbr_history.py','_gbr_roster.py','_gbr_roster_document.py']:
        shutil.copyfile(ROOT/name,code/name)
    from _gbr_roster_document import profile_document
    roster=profile_document((ROOT/'_96_website/_data/roster.json').read_bytes())
    (package/'_roster_seed.py').write_text('ROSTER='+repr(roster)+'\n',encoding='utf-8')
    from _gbr_history import initial
    (package/'_history_seed.py').write_text('BOARD='+repr(initial(ROOT/'_96_website/_data/history.json'))+'\n',encoding='utf-8')
    # The website serves a historic static catalogue as well as live R2 releases.
    # Bundle only the narrow browse fields, not its audio or lyric content.
    import sys as _sys
    _sys.path.insert(0,str(ROOT/'_97_app'))
    from _gbr_cloud.release_catalogue import website_seed
    (package/'_website_releases.py').write_text('TRACKS='+repr(website_seed())+'\n',encoding='utf-8')
    validate_cloud_modules(package)
    prep=code/'_gbr_preparation';prep.mkdir(exist_ok=True)
    for name in ['__init__.py','project_model.py','project_tempo.py','project_annotations.py','mastering.py','editorial.py','censorship.py','track_censorship.py','artwork.py','release_catalogue.py','video_model.py']:
        shutil.copyfile(ROOT/'_04_preparation/_gbr_preparation'/name,prep/name)
    historical=ROOT/'_96_website/_data/release-dates.json'
    dates=json.loads(historical.read_text(encoding='utf-8')) if historical.is_file() else {}
    (prep/'_release_dates.py').write_text('DATES='+repr(dates)+'\n',encoding='utf-8')
    public=destination/'public';public.mkdir(exist_ok=True)
    for path in (SOURCE/'_static').iterdir():shutil.copyfile(path,public/path.name)
    desktop_static=ROOT/'_03_review/_generation_review/_review/_static'
    desktop_html=(desktop_static/'index.html').read_text(encoding='utf-8')
    _,start,fragment=desktop_html.partition('<!-- review-workspace-start -->')
    review,end,_=fragment.partition('<!-- review-workspace-end -->')
    if not start or not end:
        raise ValueError('Unable to find the shared Review workspace')
    cloud_html=public/'index.html'
    cloud_html.write_text(cloud_html.read_text(encoding='utf-8').replace(
        '<!-- shared-review-workspace -->',review+'</div></section>'),encoding='utf-8')
    shutil.copytree(desktop_static,public/'static',dirs_exist_ok=True)
    shutil.copytree(ROOT/'_04_preparation/_static',public/'tools/preparation',dirs_exist_ok=True)
    (public/'tools/preparation/mobile-lyrics.js').unlink(missing_ok=True)
    (public/'tools/generation').mkdir(exist_ok=True)
    for name in ('selection.js','expressions.js','generation.css'):
        shutil.copyfile(ROOT/'_02_generation/_static'/name,public/'tools/generation'/name)
    shutil.copytree(ROOT/'_01_writing/_static',public/'tools/writing',dirs_exist_ok=True)
    shared=public/'shared';shared.mkdir(exist_ok=True)
    for name in ['vocal-censor.js','lyric-presentation.js','lyric-view.css','lighting.js']:shutil.copyfile(ROOT/'_96_website'/name,shared/name)
    history_assets=shared/'history';history_assets.mkdir(exist_ok=True)
    for name in ('history-board.js','history.css'):
        shutil.copyfile(ROOT/'_96_website/_history'/name,history_assets/name)
    manifest=json.loads((public/'static/manifest.webmanifest').read_text())
    manifest.update(name='Good Boy Records Studio',short_name='GBR Studio')
    (public/'manifest.webmanifest').write_text(json.dumps(manifest),encoding='utf-8')
    # Keep a distinct app shell; the local server's worker is not deployed here.
    (public/'static/sw.js').unlink(missing_ok=True)
    shell=['/']+['/'+path.relative_to(public).as_posix() for path in sorted(public.rglob('*'))
        if path.is_file() and path.suffix in {'.js','.css','.svg','.png','.webmanifest'} and path.name!='sw.js']
    shell+=['/api/censorship/matcher.js','/api/preparation/lyric-assets/lyric-presentation.js','/api/preparation/lyric-assets/lyric-view.css','/api/preparation/lyric-assets/lighting.js']
    (public/'shell-assets.json').write_text(json.dumps(shell),encoding='utf-8')
    # A new UI release must also refresh the installed offline shell. Keep the
    # downloaded recording cache separate so upgrades never discard edits/media.
    release=hashlib.sha256()
    for path in sorted(public.rglob('*')):
        if path.is_file() and path.name!='sw.js':
            release.update(path.relative_to(public).as_posix().encode());release.update(path.read_bytes())
    worker=public/'sw.js'
    import re
    updated,count=re.subn(r"(?<=SHELL=')[^']+(?=')",'gbr-cloud-shell-'+release.hexdigest()[:16],worker.read_text(encoding='utf-8'),count=1)
    if count!=1:raise ValueError('Could not version the cloud service worker shell')
    worker.write_text(updated,encoding='utf-8')
    shutil.copyfile(SOURCE/'pyproject.toml',destination/'pyproject.toml')
    shutil.copyfile(SOURCE/'schema.sql',destination/'schema.sql')
    shutil.copyfile(ROOT/'_97_app/_windows_cloud_deploy.py',destination/'_windows_cloud_deploy.py')
    config={'name':'gbr-studio','main':'_src/entry.py','base_dir':'_src','account_id':'fa2cdc9f025f76b30a7169ce8755b0a5',
            'compatibility_date':'2026-12-06','compatibility_flags':['python_workers'],
            'limits':{'cpu_ms':300000},'workers_dev':True,'triggers':{'crons':['*/15 * * * *']},
            'assets':{'directory':'public','binding':'ASSETS','run_worker_first':True},
            'd1_databases':[{'binding':'DB','database_name':'gbr-studio','database_id':'a253e478-0f25-49c4-9773-885fb1dd55aa'}],
            'r2_buckets':[{'binding':'PRIVATE','bucket_name':'gbr-studio-data'}, {'binding':'PUBLIC','bucket_name':'good-boy-records'}]}
    (destination/'wrangler.jsonc').write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
    return destination


def uv_command():
    if shutil.which('uv'):return ['uv']
    tooling=RUNTIME/'cloud-tooling';tooling.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy();env['PYTHONPATH']=str(tooling)
    check=subprocess.run([sys.executable,'-m','uv','--version'],env=env,capture_output=True)
    if check.returncode:subprocess.run([sys.executable,'-m','pip','install','--target',str(tooling),'uv'],check=True)
    return [sys.executable,'-m','uv']


def review_backfill_state(stdout):
    """Read Wrangler JSON even if the Python wrapper emitted an INFO preamble."""
    # Rich's pywrangler logging uses stdout. The actual Wrangler response
    # begins on its own line; only accept a complete JSON array ending there.
    for match in re.finditer(r'^\s*\[',stdout or '',re.MULTILINE):
        try:
            results=json.loads(stdout[match.start():])
        except ValueError:
            continue
        if (not isinstance(results,list) or not results or
                any(not isinstance(r,dict) or r.get('success') is not True for r in results)):
            raise RuntimeError('Review index backfill returned unsuccessful D1 results')
        rows=results[-1].get('results')
        if (not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict)
                or rows[0].get('complete') not in (0,1) or rows[0].get('dirty') not in (0,1)
                or not isinstance(rows[0].get('cursor'),str)):
            raise RuntimeError('Review index backfill did not return its final D1 status row')
        return rows[0]
    raise RuntimeError('Review index backfill returned no valid Wrangler JSON response')


def warm_review_index(command,folder,environment):
    # The existing D1 is authoritative. Populate only the derived worklist
    # before swapping the Worker; each SQL tick is bounded and resumable.
    # Wrangler's JSON mode returns one result per SQL statement.
    tick=("UPDATE gbr_pending_review_state SET tick=tick+1 WHERE id=1 "
          "AND (complete=0 OR EXISTS(SELECT 1 FROM gbr_pending_review_dirty))")
    status=("SELECT complete, EXISTS(SELECT 1 FROM gbr_pending_review_dirty) dirty, "
            "cursor FROM gbr_pending_review_state WHERE id=1")
    print('Preparing pending Review index (one-time bounded backfill)...',flush=True)
    # pywrangler (workers-py 1.17.9) writes its proxy INFO line to stdout.
    # Disable that logging for machine-readable calls, and preserve UTF-8
    # regardless of the Windows console encoding.
    json_environment={**environment,'PYWRANGLER_LOG':'error','PYTHONIOENCODING':'utf-8'}
    for batch in range(1000):
        sql='; '.join([tick]*8+[status])
        try:
            result=subprocess.run(command+['d1','execute','gbr-studio','--remote','--command',sql,'--json'],
                                  env=json_environment,cwd=folder,check=True,capture_output=True,
                                  text=True,encoding='utf-8',errors='replace')
        except subprocess.CalledProcessError as error:
            detail=(error.stderr or error.stdout or '').strip()[-2000:]
            raise RuntimeError(f'Review index backfill command failed (exit {error.returncode}): {detail}') from error
        try:
            state=review_backfill_state(result.stdout)
        except RuntimeError as error:
            detail=((result.stderr or '')+'\n'+(result.stdout or '')).strip()[-2000:]
            raise RuntimeError(f'{error}. Wrangler output: {detail or "(empty)"}') from error
        if state['complete'] and not state['dirty']:
            print('Pending Review index ready.',flush=True)
            return
        print(f'Review index: processed batch {batch+1}; continuing...',flush=True)
    raise RuntimeError('Review index backfill still pending. Rerun deployment to resume.')



def deploy(*,dry_run=False,update=False):
    folder=build();runner=uv_command()+['run','--project',str(folder),'--directory',str(folder),'--python','3.13']
    command=runner+['pywrangler']
    deploy_command=runner+['python',str(folder/'_windows_cloud_deploy.py')] if WINDOWS else command
    environment=deployment_environment(folder)
    print('Checking Cloud Studio deployment package...',flush=True)
    # Build and validate before requesting secrets or changing remote resources.
    subprocess.run(deploy_command+['deploy','--dry-run','--outdir',str(folder/'bundle')],env=environment,cwd=folder,check=True)
    if dry_run:
        print('Deployment package checked. No Cloudflare resources or sign-in secrets were changed.')
        return 0
    if not update:
        from _gbr_cloud.auth import password_hash
        password=getpass.getpass('Choose the Cloud Studio sign-in password (at least 12 characters): ')
        if password!=getpass.getpass('Repeat password: '):raise ValueError('Passwords do not match')
        encoded=password_hash(password);password=None
    subprocess.run(command+['d1','execute','gbr-studio','--remote','--file',str(folder/'schema.sql')],env=environment,cwd=folder,check=True)
    warm_review_index(command,folder,environment)
    # Deploy fails closed until both secrets are installed; never embeds credentials in assets.
    subprocess.run(deploy_command+['deploy'],env=environment,cwd=folder,check=True)
    if update:
        print('Cloud Studio updated. Existing sign-ins, pairing keys and stored recordings are preserved. Refresh Studio on your devices.')
    else:
        payload=json.dumps({'OWNER_PASSWORD_HASH':encoded,'SESSION_SECRET':secrets.token_hex(32)})
        subprocess.run(command+['secret','bulk'],input=payload,text=True,env=environment,cwd=folder,check=True)
        print('Cloud Studio deployed. Open the workers.dev URL printed above and sign in with your Studio password.')
        print('In Settings, create a pairing code, then connect this machine. Keep the local database: Generation, Writing and Review still use it.')
    return 0


def main(command,arguments):
    sys.path[:0]=[str(ROOT),str(ROOT/'_97_app'),str(ROOT/'_04_preparation')]
    if command=='cloud-build':
        parser=argparse.ArgumentParser(description='Build the authenticated D1/R2 Studio package without deploying or reading the local database.')
        parser.add_argument('--output',type=Path)
        args=parser.parse_args(arguments);print(build(args.output));return 0
    if command=='cloud-deploy':
        parser=argparse.ArgumentParser(description='Deploy Studio on the existing Cloudflare account, D1 database and R2 buckets. Never provisions render compute.')
        parser.add_argument('--dry-run',action='store_true',help='Check the actual deployment package without signing in, deploying or changing D1/R2.')
        parser.add_argument('--update',action='store_true',help='Update an existing Studio deployment without changing its password, sessions or machine pairings.')
        args=parser.parse_args(arguments)
        return deploy(dry_run=args.dry_run,update=args.update)
    if command=='cloud-connect':
        parser=argparse.ArgumentParser(description='Pair this installation with Cloud Studio. Keys are saved only on this machine.')
        parser.add_argument('url');parser.add_argument('--code',required=True);parser.add_argument('--name',default=socket.gethostname())
        parser.add_argument('--render',action='store_true',help='Allow this machine to pick up automatic CPU renders while GBR is open.')
        args=parser.parse_args(arguments)
        from _gbr_cloud.client import enrol
        result=enrol(args.url,args.code,DEVICE,args.name)
        value=json.loads(DEVICE.read_text());value['render']=args.render;DEVICE.write_text(json.dumps(value),encoding='utf-8')
        try:DEVICE.chmod(0o600)
        except OSError:pass
        print(json.dumps(result));return 0
    if command=='cloud-agent':
        parser=argparse.ArgumentParser(description='Standalone Studio worker; no desktop UI or local database needed.')
        parser.add_argument('action',choices=['run','install','start','stop','status','uninstall','doctor'])
        args=parser.parse_args(arguments)
        from _gbr_cloud.agent import foreground,windows_task,doctor
        if args.action=='run':foreground(DEVICE,RUNTIME)
        elif args.action=='doctor':doctor(DEVICE,RUNTIME)
        else:windows_task(args.action,ROOT,DEVICE)
        return 0
    if command=='cloud-worker':
        parser=argparse.ArgumentParser(description='Run only the paired-machine processor. Does not require a local copy of the database or model weights for audio renders.')
        parser.add_argument('--once',action='store_true');parser.add_argument('--alignment',action='store_true',help='Also accept alignment when its model environment is installed.')
        parser.add_argument('--fallback-only',action='store_true',help='Prefer other eligible idle workers before assigning work to this machine.')
        parser.add_argument('--comfy-url',help='Use an existing ComfyUI instance on this machine for crop animations; never creates a pod.')
        args=parser.parse_args(arguments)
        from _gbr_cloud.worker import run
        if args.comfy_url:
            from urllib.parse import urlsplit
            parsed=urlsplit(args.comfy_url)
            if parsed.scheme not in {'http','https'} or parsed.hostname not in {'127.0.0.1','localhost','::1'} or parsed.username or parsed.password:raise ValueError('Use a loopback ComfyUI URL on this paired machine')
        try:run(DEVICE,RUNTIME/'cloud-media',alignment=args.alignment,once=args.once,comfy=args.comfy_url,fallback_only=args.fallback_only)
        except KeyboardInterrupt:return 130
        return 0
    if command=='cloud-generation-worker':
        parser=argparse.ArgumentParser(description='Claim Studio music jobs on an existing ComfyUI GPU and deliver finished takes to private R2.')
        parser.add_argument('--comfy-url',default='http://127.0.0.1:8188')
        parser.add_argument('--once',action='store_true')
        args=parser.parse_args(arguments)
        from urllib.parse import urlsplit
        parsed=urlsplit(args.comfy_url)
        if parsed.scheme not in {'http','https'} or parsed.hostname not in {'127.0.0.1','localhost','::1'} or parsed.username or parsed.password:
            raise ValueError('Run the hosted generation agent on the ComfyUI machine itself with a loopback URL. Each RunPod needs its own paired identity.')
        from _gbr_cloud.generation_worker import run
        try:run(DEVICE,RUNTIME/'cloud-generation',args.comfy_url,once=args.once)
        except KeyboardInterrupt:return 130
        return 0
    if command=='cloud-sync':
        parser=argparse.ArgumentParser(description='Upload verified Preparation bundles without moving/deleting local files.')
        parser.add_argument('--include-waiting',action='store_true',help='Also upload recordings whose automated alignment is still waiting.')
        args=parser.parse_args(arguments)
        sys.path.insert(0,str(ROOT/'_03_review/_generation_review'))
        from _review.app import create_app
        from _gbr_cloud.bridge import Bridge
        app=create_app(ROOT/'_03_review/_generation_review/config.json',start_worker=False,database_path=ROOT/'_98_database/gbr.sqlite3')
        bridge=Bridge(ROOT,app.state.preparation)
        try:bridge.sync_once(force=args.include_waiting)
        finally:app.state.service.close();app.state.publisher.close()
        status=bridge.status();print(json.dumps(status));return int(bool(status.get('error')))
    if command=='cloud-audio-analysis':
        parser=argparse.ArgumentParser(description='Analyse Dorne original FLACs and import measurements only. Read-only on local audio and database; resumable from D1.')
        parser.add_argument('--database',type=Path,default=ROOT/'_98_database/gbr.sqlite3')
        parser.add_argument('--limit',type=int,help='Check at most this many unique originals')
        args=parser.parse_args(arguments)
        if args.limit is not None and args.limit<=0:parser.error('Choose a positive limit')
        sys.path[:0]=[str(ROOT/'_03_review/_generation_review'),str(ROOT/'_04_preparation')]
        from _gbr_cloud.signal_worker import backfill
        from _gbr_cloud.client import Client
        result=backfill(args.database,Client.load(DEVICE),limit=args.limit)
        print(json.dumps(result,indent=2))
        return int(bool(result['errors'] or result['not_in_cloud']))
    if command=='cloud-archive':
        parser=argparse.ArgumentParser(description='Inventory lossless archives or copy them to private R2. Local originals remain on the worker.')
        parser.add_argument('--database',type=Path,default=ROOT/'_98_database/gbr.sqlite3')
        parser.add_argument('--older-than-days',type=int,default=30,help='Archive rejected takes and other unused takes this old')
        parser.add_argument('--rejected-only',action='store_true',help='Only takes currently explicitly rejected in the catalogue')
        parser.add_argument('--samples',type=int,default=12,help='How many uncompressed recordings to benchmark in a dry run')
        parser.add_argument('--limit',type=int,help='Limit the number of eligible takes in this run')
        parser.add_argument('--opus',action='store_true',help='Encode eligible rejected FLACs to 160 kbps Opus before uploading; requires --rejected-only')
        parser.add_argument('--cloud-migrate',action='store_true',help='Upload all Dorne-only takes, compress verified old references and preserve other originals')
        parser.add_argument('--audit-cloud',action='store_true',help='Read-only live R2 availability audit across all D1 recordings')
        parser.add_argument('--upload',action='store_true',help='Copy eligible recordings to the paired Studio archive; never delete local files')
        args=parser.parse_args(arguments)
        if not 0<=args.older_than_days<=36500 or not 0<=args.samples<=100 or (args.limit is not None and args.limit<=0):
            parser.error('Choose a valid archive age, sample count and limit')
        sys.path.insert(0,str(ROOT/'_03_review/_generation_review'))
        from _gbr_cloud.archive_worker import archive_recordings,audit_cloud
        from _gbr_cloud.client import Client
        if args.audit_cloud:
            if args.upload or args.cloud_migrate:parser.error('Audit is read-only; run migration separately')
            result=audit_cloud(Client.load(DEVICE),limit=args.limit)
            print(json.dumps(result,indent=2));return int(bool(result['unavailable']))
        result=archive_recordings(args.database,older_days=args.older_than_days,samples=args.samples,
                                  limit=args.limit,client=Client.load(DEVICE) if args.upload else None,rejected_only=args.rejected_only,opus=args.opus,migrate=args.cloud_migrate)
        print(json.dumps(result,indent=2))
        return int(bool(result['errors']))
    if command=='cloud-migrate-lyrics':
        parser=argparse.ArgumentParser(description='Stage and apply the approved lyric catalogue migration.')
        parser.add_argument('plan',type=Path)
        mode=parser.add_mutually_exclusive_group()
        mode.add_argument('--apply',action='store_true')
        mode.add_argument('--status',action='store_true',help='Check staged or committed state without restaging or writing')
        args=parser.parse_args(arguments)
        from _gbr_cloud.client import Client
        from _gbr_cloud.lyric_migration_cli import run
        return run(Client.load(DEVICE),args.plan,args.apply,args.status)
    if command=='cloud-repair-identities':
        parser=argparse.ArgumentParser(description='Preview and apply exact recording identity repairs, with original FLAC fallback.')
        parser.add_argument('--database',type=Path,default=ROOT/'_98_database/gbr.sqlite3')
        parser.add_argument('--report',type=Path,default=Path('identity-repair-preview.json'))
        parser.add_argument('--apply',action='store_true',help='Apply only actionable records in a completed preview')
        parser.add_argument('--limit',type=int,help='Preview at most N exceptions for a pilot')
        parser.add_argument('--page-size',type=int,choices=range(1,21),default=5,metavar='1-20',help='Start with this many recordings per request; automatically reduce on errors')
        args=parser.parse_args(arguments)
        if args.apply and args.limit:parser.error('Use the saved preview to limit an apply')
        if args.limit is not None and args.limit<1:parser.error('Choose a positive preview limit')
        from _gbr_cloud.client import Client
        sys.path.insert(0,str(ROOT/'_01_writing'))
        from _gbr_cloud.identity_repair_cli import run_repair
        return run_repair(Client.load(DEVICE),args.database,args.report,apply=args.apply,limit=args.limit,page_size=args.page_size)
    if command=='cloud-reconcile':
        parser=argparse.ArgumentParser(description='Compare an operational GBR SQLite snapshot with live D1. Add missing history only when requested.')
        parser.add_argument('--database',type=Path,default=ROOT/'_98_database/gbr.sqlite3')
        parser.add_argument('--limit',type=int,help='Compare only the first N rows per table')
        parser.add_argument('--apply',action='store_true',help='Import missing history while preserving existing D1 records')
        parser.add_argument('--decisions-only',action='store_true',help='Reconcile recording identities, reviews, bookmarks and publishing decisions first; skip bulky analysis history')
        parser.add_argument('--report',type=Path,help='Write a UTF-8 JSON report atomically, retaining partial reconciliation progress on failure')
        parser.add_argument('--decision-audit',type=Path,help='Compare only status and identity fields using a prior reconciliation preview; never writes')
        args=parser.parse_args(arguments)
        if args.decision_audit and (args.apply or args.limit):parser.error('Decision audit is read-only and must be complete')
        if args.limit is not None and args.limit<=0:parser.error('Choose a positive sample size')
        sys.path[:0]=[str(ROOT/'_98_database'),str(ROOT/'_03_review/_generation_review')]
        from _gbr_cloud.client import Client
        from _gbr_cloud.ledger_reconcile import reconcile_snapshot,audit_decisions
        def save_report(report):
            if args.report:
                temp=args.report.with_name(args.report.name+'.tmp')
                temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
                temp.replace(args.report)
        if args.decision_audit:
            try:result=audit_decisions(Client.load(DEVICE),args.database,args.decision_audit)
            except Exception as error:
                result={'complete':False,'error':str(error)};save_report(result)
                print(json.dumps(result,ensure_ascii=False,indent=2));return 1
            result['complete']=True;save_report(result)
            print(json.dumps(result,ensure_ascii=False,indent=2));return 0
        try:
            result=reconcile_snapshot(Client.load(DEVICE),args.database,apply=args.apply,limit=args.limit,decisions_only=args.decisions_only,checkpoint=save_report if args.report else None)
        except Exception as error:
            result={'complete':False,'error':str(error)}
            if args.report and args.report.exists():result=json.loads(args.report.read_bytes()) | {'complete':False,'failure':str(error)}
            save_report(result);print(json.dumps(result,ensure_ascii=False,indent=2));return 1
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return int(bool(result['conflicts']))
    raise ValueError('Unknown cloud command')

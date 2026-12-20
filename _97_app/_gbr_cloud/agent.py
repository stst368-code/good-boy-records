"""Run both hosted queues without Studio, a SQLite catalogue or a browser."""
import json
import logging
import os
import random
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from .agent_settings import DEFAULTS,validate
from .client import Client,CloudError
from .generation_worker import reachable_local_comfy

LOG=logging.getLogger(__name__)


def discover(configured):
    if configured:return configured
    return next((url for url in ('http://127.0.0.1:8188','http://127.0.0.1:8000','http://127.0.0.1:8189') if reachable_local_comfy(url)),None)


def run(config,cache,*,stop=None):
    from . import generation_worker,worker
    from _gbr_worker.hardware import gpu_lock
    stop=stop or threading.Event()
    cache=Path(cache)
    # The same paired identity must never be run twice on one machine.
    with gpu_lock('gbr-standalone-agent:'+str(Path(config).resolve())):
        settings=dict(DEFAULTS)
        settings['comfy_url']=json.loads(Path(config).read_text(encoding='utf-8')).get('comfy_url') or ''
        local_defaults=dict(settings)
        guard=threading.Lock()
        error=None
        detected_address=None
        def discover_music():
            nonlocal detected_address
            detected_address=discover(current()['comfy_url'])
            return detected_address
        def config_loop():
            nonlocal settings,error
            while not stop.is_set():
                try:
                    received=Client.load(config).request('/api/cloud/agent-settings')
                    with guard:settings=validate(received['settings']) if received['revision'] else dict(local_defaults)
                    error=None
                except (OSError,ValueError,RuntimeError) as exc:
                    if str(exc)!=error:LOG.warning('Configuration unavailable: %s',exc);error=str(exc)
                stop.wait(20+random.uniform(0,4))
        def current():
            with guard:return dict(settings)
        def music_loop():
            while not stop.is_set():
                try:
                    generation_worker.run(config,cache/'cloud-generation',discover=discover_music,
                                          stop=stop,respect_local_queue=True,enabled=lambda:current()['music'])
                except (OSError,ValueError,RuntimeError) as exc:LOG.warning('Music worker: %s',exc)
                stop.wait(5)
        def processing_loop():
            while not stop.is_set():
                prefs=current()
                try:
                    # Processing does not depend on ComfyUI discovery: a dead
                    # music endpoint must not delay the alignment heartbeat.
                    address=prefs['comfy_url'] or detected_address
                    if prefs['processing']:
                        worker.run(config,cache/'cloud-media',alignment=prefs['alignment'],comfy=address,
                                   once=True,stop=stop,fallback_only=prefs['fallback_only'],agent_mode='standalone')
                    else:
                        values=worker.capabilities(cache,False,None,prefs['fallback_only'])
                        Client.load(config).request('/api/cloud/heartbeat',{**values,'capabilities':[],'agent_mode':'standalone'})
                except (OSError,ValueError,RuntimeError) as exc:LOG.warning('Processing worker: %s',exc)
                stop.wait(10+random.uniform(0,3) if prefs['processing'] else 15+random.uniform(0,3))
        cache.mkdir(parents=True,exist_ok=True)
        # Load remote switches before allowing the first job claim.
        try:
            received=Client.load(config).request('/api/cloud/agent-settings')
            if received['revision']:settings=validate(received['settings'])
        except (OSError,RuntimeError,ValueError) as exc:
            LOG.warning('Waiting for initial Studio settings: %s',exc)
            # No claim until configuration is known. A network failure cannot
            # bypass an administrator's disabled capability.
            settings={**settings,'processing':False,'music':False}
        threads=[threading.Thread(target=target,name=name,daemon=True) for name,target in
                 [('configuration',config_loop),('music',music_loop),('processing',processing_loop)]]
        for thread in threads:thread.start()
        try:
            while not stop.wait(1):
                if any(not thread.is_alive() for thread in threads):raise RuntimeError('A worker loop exited')
        finally:
            stop.set()
            for thread in threads:thread.join(timeout=10)


def doctor(config,cache):
    """Inspect the paired agent without claiming jobs or exposing credentials."""
    from . import worker
    generation_worker_modules()
    config=Path(config);directory=Path(cache)/'cloud-media'
    if not config.is_file():raise ValueError('This machine is not paired. Pair in Studio Workers first.')
    local=json.loads(config.read_text(encoding='utf-8'))
    report=Client.load(config).request('/api/cloud/agent-settings')
    prefs=validate(report['settings']) if report['revision'] else {**DEFAULTS,'comfy_url':local.get('comfy_url') or ''}
    directory.mkdir(parents=True,exist_ok=True)
    address=discover(prefs['comfy_url'])
    profile=worker.capabilities(directory,prefs['alignment'],address,prefs['fallback_only'])
    chosen=worker.alignment_python()
    print(json.dumps({'paired':True,'name':local.get('name'),'device_id':local.get('id'),
        'standalone_worker':bool(local.get('standalone_worker')),'settings':prefs,
        'comfy_reachable':bool(address and reachable_local_comfy(address)),
        'comfy_endpoint':address,'alignment_python':str(chosen) if chosen else None,
        'processing':profile,'effective_processing_capabilities':profile['capabilities'] if prefs['processing'] else []},
        indent=2,ensure_ascii=False))
    if not chosen:print('Alignment runtime missing. Run python _97_app/run_gbr.py setup-processing.')
    if not local.get('standalone_worker'):print('Standalone worker is not enabled. Close Desktop Studio, install and start cloud-agent.')
    if not prefs['processing'] or not prefs['alignment']:print('Enable processing and alignment in Studio Workers → Configure ComfyUI & tasks.')


def mark_standalone(config,enabled):
    from tempfile import NamedTemporaryFile
    config=Path(config)
    value=json.loads(config.read_text(encoding='utf-8'))
    value['standalone_worker']=enabled
    with NamedTemporaryFile(mode='w',encoding='utf-8',dir=config.parent,delete=False) as out:
        json.dump(value,out);name=out.name
    try:
        os.chmod(name,0o600);os.replace(name,config)
    finally:Path(name).unlink(missing_ok=True)


def task_name(root):
    import hashlib
    return 'GBR Studio Worker '+hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:10]


def windows_task(action,root,config):
    """Current-user Scheduled Task, no administrator account or stored password."""
    if sys.platform!='win32':raise ValueError('Windows auto-start is available only on Windows; use cloud-agent run under your Linux service manager.')
    root=Path(root).resolve();name=task_name(root)
    if action=='install':
        if not Path(config).is_file():raise ValueError('Pair this machine before installing the worker')
        script=root/'_97_app'/'_worker_start.ps1'
        # Task Scheduler launches PowerShell hidden as the paired user, preserving
        # their environment and access to ComfyUI/FFmpeg, not SYSTEM.
        command="""$ErrorActionPreference='Stop'
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+$env:GBR_AGENT_SCRIPT+'" -Python "'+$env:GBR_AGENT_PYTHON+'"') -WorkingDirectory $env:GBR_AGENT_ROOT
$trigger=New-ScheduledTaskTrigger -AtLogOn -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
$principal=New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $env:GBR_AGENT_TASK -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
"""
        env={**os.environ,'GBR_AGENT_SCRIPT':str(script),'GBR_AGENT_PYTHON':sys.executable,'GBR_AGENT_ROOT':str(root),'GBR_AGENT_TASK':name}
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],env=env,check=True)
        mark_standalone(config,True)
    else:
        commands={'start':['/Run'],'stop':['/End'],'status':['/Query','/V','/FO','LIST'],'uninstall':['/Delete','/F']}
        subprocess.run(['schtasks.exe',*commands[action],'/TN',name],check=True)
        if action=='uninstall':mark_standalone(config,False)


def foreground(config,cache):
    # Existing desktop Studio should be closed before switching ownership.
    mark_standalone(config,True)
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *_:stop.set())
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    # Worker modules locate the existing Comfy protocol and hardware lock.
    generation_worker_modules()
    run(config,cache,stop=stop)


def generation_worker_modules():
    from .generation_worker import worker_modules
    worker_modules()

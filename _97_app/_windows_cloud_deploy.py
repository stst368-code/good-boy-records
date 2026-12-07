"""Package locked Worker wheels without Windows' broken Pyodide virtualenv.

workers-py 1.17.9 resolves against the correct interpreter, but its subsequent
virtualenv has no Scripts/python.exe on Windows. Reuse that resolver and install
its exact pylock into an explicit vendor target using the base interpreter.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile


def main(arguments=None):
    from pywrangler.resolve import resolve_requirements
    from pywrangler.utils import get_project_root,get_uv_pyodide_interp_name,run_command,WRANGLER_COMMAND

    arguments=list(sys.argv[1:] if arguments is None else arguments)
    if not arguments or arguments[0]!='deploy':raise ValueError('This adapter only packages and deploys the Worker')
    root=get_project_root();plan=resolve_requirements()
    environment=os.environ.copy()
    for key in ('VIRTUAL_ENV','CONDA_PREFIX','UV_PYTHON','UV_PROJECT_ENVIRONMENT','PYTHONHOME'):
        environment.pop(key,None)
    with tempfile.TemporaryDirectory(prefix='.worker-wheels-',dir=root) as temporary:
        vendor=Path(temporary)/'python_modules'
        run_command(['uv','pip','install','--python',get_uv_pyodide_interp_name(),
            '--target',str(vendor),'--only-binary',':all:','-r',str(plan.lockfile),
            '--preview-features','pylock'],env=environment,cwd=root)
        (vendor/'pyvenv.cfg').touch()
        destination=root/'python_modules'
        if destination.exists():shutil.rmtree(destination)
        vendor.replace(destination)
    return run_command(WRANGLER_COMMAND+arguments,cwd=root,check=False).returncode


if __name__=='__main__':raise SystemExit(main())

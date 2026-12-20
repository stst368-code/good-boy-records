param([Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$runtime = Join-Path $PSScriptRoot '_runtime'
New-Item -ItemType Directory -Force $runtime | Out-Null
$log = Join-Path $runtime 'cloud-agent.log'
if ((Test-Path $log) -and (Get-Item $log).Length -gt 10MB) {
    Move-Item $log "$log.previous" -Force
}
& $Python -u (Join-Path $PSScriptRoot 'run_gbr.py') cloud-agent run *>> $log
exit $LASTEXITCODE

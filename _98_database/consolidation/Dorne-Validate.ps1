# Run from the operational repository root. No checkout/switch, installation,
# cloud commands, production DB writes or deployments. Uses a temporary archive
# of the consolidation branch and an already-installed Python environment.
[CmdletBinding()]
param(
    [string]$Python,
    [string]$Branch = "codex/gbr-database-consolidation"
)
$ErrorActionPreference = "Stop"
$root = (Get-Location).Path
if (-not (Test-Path (Join-Path $root "_97_app"))) { throw "Run from the GBR repository root." }
if (-not $Python) { $Python = Join-Path $root "_03_review\_generation_review\.venv\Scripts\python.exe" }
$Python = (Resolve-Path -LiteralPath $Python).Path
$work = Join-Path $env:TEMP ("GBR-Consolidation-Validation-" + (Get-Date -Format "yyyyMMdd-HHmmss-fff"))
New-Item -ItemType Directory -Path $work | Out-Null
$tree = Join-Path $work "checkout"
$zip = Join-Path $work "checkout.zip"
$log = Join-Path $work "validation.log"
$profile = Join-Path $work "test-home"
New-Item -ItemType Directory -Path $profile | Out-Null

function Check-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE). See $work" }
}
# Fetch only; operational branch and working files are untouched.
git fetch origin $Branch
Check-Exit "Fetch"
$commit = (git rev-parse FETCH_HEAD).Trim()
Check-Exit "Resolve fetched commit"
git archive --format=zip --output=$zip $commit
Check-Exit "Archive"
Expand-Archive -LiteralPath $zip -DestinationPath $tree
Push-Location $tree
$saved = @{}
try {
    foreach ($name in @("proposed_ingestion.patch", "proposed_research_overlay.patch")) {
        $patch = Join-Path $tree "_98_database\consolidation\$name"
        git apply --check $patch
        Check-Exit "Check $name"
        git apply $patch
        Check-Exit "Apply $name in temporary archive"
    }
    # Avoid passing cloud credentials and operational home/config directories
    # into tests. Restore caller environment even on failure.
    $names = @(Get-ChildItem Env: | Where-Object {
        $_.Name -match '^(GBR_|CF_|CLOUDFLARE_|R2_|AWS_|RUNPOD_|COMFYUI_|GITHUB_|GH_)'
    } | ForEach-Object Name)
    $names += @("USERPROFILE","HOME","APPDATA","LOCALAPPDATA","PYTHONPATH","PYTEST_ADDOPTS")
    foreach ($name in ($names | Select-Object -Unique)) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
        [Environment]::SetEnvironmentVariable($name, $null, "Process")
    }
    foreach ($name in @("USERPROFILE","HOME","APPDATA","LOCALAPPDATA")) {
        [Environment]::SetEnvironmentVariable($name, $profile, "Process")
    }
    # Guard Python networking during tests. Localhost is permitted for local
    # fixture servers, non-local TCP connections are rejected. The project
    # tests themselves mock cloud calls; do not run app deployment commands.
    $guard = Join-Path $work "network-guard"
    New-Item -ItemType Directory -Path $guard | Out-Null
    @'
import socket
import ipaddress
def local(address):
    if not isinstance(address, tuple):
        return True
    host = address[0]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
_original_connect = socket.socket.connect
_original_connect_ex = socket.socket.connect_ex
def connect(self, address):
    if not local(address):
        raise OSError("External network is disabled in GBR consolidation validation")
    return _original_connect(self, address)
def connect_ex(self, address):
    if not local(address):
        raise OSError("External network is disabled in GBR consolidation validation")
    return _original_connect_ex(self, address)
socket.socket.connect = connect
socket.socket.connect_ex = connect_ex
'@ | Set-Content -LiteralPath (Join-Path $guard "sitecustomize.py") -Encoding ASCII
    $env:PYTHONPATH = $guard
    "GBR validation commit: $commit" | Set-Content -LiteralPath $log
    & $Python -c "import pytest; import sitecustomize; print('Existing pytest and network guard loaded')" 2>&1 | Tee-Object -FilePath $log -Append
    Check-Exit "Existing test dependencies (no installation attempted)"
    & $Python -m unittest discover -s _98_database/consolidation -p 'test_*.py' 2>&1 | Tee-Object -FilePath $log -Append
    Check-Exit "Consolidation unit tests"
    & $Python -m pytest _97_app/_tests -q 2>&1 | Tee-Object -FilePath $log -Append
    Check-Exit "Studio Python regression tests"
    if (Get-Command node -ErrorAction SilentlyContinue) {
        node --test _97_app/_tests/writing_compare.test.mjs _97_app/_tests/browser_state.test.mjs 2>&1 | Tee-Object -FilePath $log -Append
        Check-Exit "Studio JavaScript regression tests"
    } else {
        "Node unavailable: JavaScript tests not run" | Tee-Object -FilePath $log -Append
    }
    "Validation completed. Log: $log" | Write-Host
} finally {
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], "Process")
    }
    Pop-Location
    Write-Host "Temporary archive and log retained at $work; active GBR checkout unchanged."
}

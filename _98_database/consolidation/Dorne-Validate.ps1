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
# Windows PowerShell 5.1 may turn redirected native stderr into a terminating
# NativeCommandError. Capture streams independently and use the process exit code.
function Invoke-TestProcess([string]$Name, [string]$Program, [string]$Arguments) {
    $stdout = Join-Path $work "$Name.stdout.log"
    $stderr = Join-Path $work "$Name.stderr.log"
    $proc = Start-Process -FilePath $Program -ArgumentList $Arguments -WorkingDirectory $tree `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr -NoNewWindow -Wait -PassThru
    "=== $Name (exit $($proc.ExitCode)) ===" | Add-Content -LiteralPath $log
    foreach ($file in @($stdout, $stderr)) {
        if (Test-Path -LiteralPath $file) {
            Get-Content -LiteralPath $file | ForEach-Object {
                $_ | Add-Content -LiteralPath $log
                Write-Host $_
            }
        }
    }
    return $proc.ExitCode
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
    # The branch now contains the exact tested runtime source. Do not reapply
    # the historical proposal patches or modify the operational checkout.
    foreach ($name in @("ingest_fields.py", "consolidation_overlay.py")) {
        if (-not (Test-Path (Join-Path $tree "_97_app\_gbr_cloud\$name"))) {
            throw "Integrated runtime module missing: $name"
        }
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
    $code = Invoke-TestProcess "unit" $Python "-m unittest discover -s _98_database/consolidation -p test_*.py"
    if ($code -ne 0) { throw "Consolidation unit tests failed: $log" }
    # Focused real API contract works without pytest and captures failures separately.
    $code = Invoke-TestProcess "focused-api" $Python "_98_database/consolidation/actual_api_contract.py --checkout ."
    if ($code -ne 0) { throw "Focused API tests failed: $log" }
    $pytest = Invoke-TestProcess "pytest-check" $Python '-c "import pytest; import sitecustomize"'
    $full = $false
    if ($pytest -eq 0) {
        $code = Invoke-TestProcess "studio-regression" $Python "-m pytest _97_app/_tests -q"
        if ($code -ne 0) { throw "Studio Python regression tests failed: $log" }
        $full = $true
    } else {
        "Full pytest suite NOT RUN: missing test dependencies or import error. No installation attempted." | Tee-Object -FilePath $log -Append
    }
    if (Get-Command node -ErrorAction SilentlyContinue) {
        $node = (Get-Command node).Source
        $code = Invoke-TestProcess "studio-js" $node "--test _97_app/_tests/writing_compare.test.mjs _97_app/_tests/browser_state.test.mjs"
        if ($code -ne 0) { throw "Studio JavaScript regression tests failed: $log" }
    } else {
        "Node unavailable: JavaScript tests not run" | Tee-Object -FilePath $log -Append
    }
    if (-not $full) { Write-Host "Focused tests finished; full pytest suite remains outstanding." }
    "Validation completed. Log: $log" | Write-Host
} finally {
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], "Process")
    }
    Pop-Location
    Write-Host "Temporary archive and log retained at $work; active GBR checkout unchanged."
}

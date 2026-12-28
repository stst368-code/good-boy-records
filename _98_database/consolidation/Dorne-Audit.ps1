# Local only. Explicit scope; no uploads, deletion, process stops or config edits.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string[]]$Root,
    [string[]]$Database = @(),
    [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'dorne_audit.py'
$pythonArgs = @('-3', $script, '--output', $Output)
foreach ($r in $Root) { $pythonArgs += @('--root', $r) }
foreach ($db in $Database) { $pythonArgs += @('--database', $db) }
& py @pythonArgs
exit $LASTEXITCODE

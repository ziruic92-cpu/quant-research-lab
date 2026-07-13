[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [string]$OutputRoot = ""
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$env:PYTHONPATH = Join-Path $root "src"

if ([string]::IsNullOrWhiteSpace($OutputRoot)) {
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $OutputRoot = Join-Path $root "artifacts\release_reproduction\$stamp"
}

& $PythonExe scripts/reproduce_phase4a.py --project-root $root --output-root $OutputRoot
if ($LASTEXITCODE -ne 0) { throw "Phase 4A offline reproduction failed" }

Write-Host "REPRODUCTION_STATUS=PASSED"
Write-Host "OUTPUT_ROOT=$OutputRoot"

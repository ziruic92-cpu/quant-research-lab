[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$RequireLocalAudit,
    [switch]$RunAllDemos
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$env:PYTHONPATH = Join-Path $root "src"

& (Join-Path $PSScriptRoot "test.ps1") -PythonExe $PythonExe

$verifyArgs = @("scripts/verify_release.py")
if ($RequireLocalAudit) { $verifyArgs += "--require-local-audit" }
& $PythonExe @verifyArgs
if ($LASTEXITCODE -ne 0) { throw "Release manifest verification failed" }

& (Join-Path $PSScriptRoot "run_demo.ps1") -PythonExe $PythonExe -All:$RunAllDemos

Write-Host "RELEASE_STATUS=PASSED"

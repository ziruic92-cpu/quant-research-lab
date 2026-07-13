[CmdletBinding()]
param([string]$PythonExe = "python")

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$env:PYTHONPATH = Join-Path $root "src"

& $PythonExe -m unittest discover tests -v
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed" }

& $PythonExe -m compileall -q src tests scripts
if ($LASTEXITCODE -ne 0) { throw "compileall failed" }

Write-Host "TEST_STATUS=PASSED"

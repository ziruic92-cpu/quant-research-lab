[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$All
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$env:PYTHONPATH = Join-Path $root "src"

& $PythonExe -m quant_lab.examples.momentum_smoke
if ($LASTEXITCODE -ne 0) { throw "Momentum smoke demo failed" }

if ($All) {
    & $PythonExe -m quant_lab.examples.factor_research_demo
    if ($LASTEXITCODE -ne 0) { throw "Factor research demo failed" }
    & $PythonExe -m quant_lab.examples.backtest_demo
    if ($LASTEXITCODE -ne 0) { throw "Backtest demo failed" }
}

Write-Host "DEMO_STATUS=PASSED"

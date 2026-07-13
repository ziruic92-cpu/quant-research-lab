[CmdletBinding()]
param(
    [string]$Venv = ".venv",
    [switch]$WithData
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root

if (-not (Test-Path -LiteralPath $Venv)) {
    python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment" }
}

$python = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Virtual-environment Python is missing: $python"
}

& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Failed to upgrade pip" }

$target = if ($WithData) { ".[dev,data]" } else { ".[dev]" }
& $python -m pip install --editable $target
if ($LASTEXITCODE -ne 0) { throw "Failed to install $target" }

Write-Host "BOOTSTRAP_STATUS=PASSED"
Write-Host "PYTHON=$python"

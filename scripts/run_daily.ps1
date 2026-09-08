param(
    [string]$PythonExe = "D:\python\python.exe",
    [string]$Config = "configs\daily\etf_tracking.json",
    [switch]$Execute
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$env:PYTHONPATH = Join-Path $root 'src'
$env:PYTHONUTF8 = '1'
# Only pass the credential to the child process; never print or persist it.
$env:TUSHARE_TOKEN = [Environment]::GetEnvironmentVariable('TUSHARE_TOKEN', 'User')
if ([string]::IsNullOrWhiteSpace($env:TUSHARE_TOKEN)) {
    Write-Error 'TUSHARE_TOKEN is missing from Windows User environment'
    exit 1
}
$arguments = @('-m', 'quant_lab.daily', '--config', $Config)
if ($Execute) { $arguments += '--execute' }
& $PythonExe @arguments
exit $LASTEXITCODE

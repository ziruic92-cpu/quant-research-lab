param([string]$PythonExe = 'D:\python\python.exe')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$name = 'QuantResearchLab-DailyTracking'
if (-not (Test-Path -LiteralPath $PythonExe)) { throw 'Python executable missing' }
$script = Join-Path $PSScriptRoot 'run_daily.ps1'
$shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$action = New-ScheduledTaskAction -Execute $shell -WorkingDirectory $root -Argument (
    '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}" -PythonExe "{1}" -Execute' -f $script, $PythonExe)
$trigger = New-ScheduledTaskTrigger -Daily -At '20:30'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 20) `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive -RunLevel Limited
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing) {
    foreach ($oldAction in $existing.Actions) {
        if ($oldAction.Arguments -notlike ('*' + $script + '*')) { throw 'Existing task belongs to another command' }
    }
}
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Daily validated ETF update and fixed-parameter tracking; no live trading.' -Force | Out-Null
Get-ScheduledTaskInfo -TaskName $name | Select-Object TaskName,NextRunTime,LastTaskResult

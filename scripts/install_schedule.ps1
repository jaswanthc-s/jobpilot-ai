# Registers the "JobPilot" task: discovery + inbox check + daily backup every 2 hours.
# Runs only while you are signed in (no password is stored). Missed runs (laptop asleep)
# run once when it wakes. No Claude usage: it calls the Python toolbox only.
param([int]$Hours = 2)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\pythonw.exe"   # pythonw: no console window pops up
if (-not (Test-Path $Py)) { throw "Not found: $Py. Create the virtual environment first (see README)." }

$Action = New-ScheduledTaskAction -Execute $Py -Argument "-m jobpilot.cli scheduled-run" -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Hours $Hours)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 90)
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName "JobPilot" -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description "JobPilot discovery, inbox check and backup every $Hours hours" -Force | Out-Null

Write-Host "Scheduled: JobPilot runs every $Hours hours, first run in about 2 minutes."
Write-Host "Results: $Root\data\logs\runs.jsonl   Remove: scripts\uninstall_schedule.ps1"

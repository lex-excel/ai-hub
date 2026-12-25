# AI Hub backup - Windows Task Scheduler registration.
# Runs tools\backup.py at logon (+2 min) and daily at 09:00, hidden via pythonw.
# Idempotent: safe to run again after moving the hub or repairing the schedule.
#
# ASCII only: Windows PowerShell 5.1 reads UTF-8 without BOM as ANSI.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-backup-task.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-backup-task.ps1 -RunNow
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-backup-task.ps1 -Uninstall
#
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [switch]$RunNow,
    [string]$TaskName = 'AI-Hub backup',
    [string]$DailyAt = '09:00'
)

$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$script = Join-Path $hub 'tools\backup.py'

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Output ("Removed task: " + $TaskName)
    } else {
        Write-Output ("Task not found: " + $TaskName)
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $script)) { throw "Missing backup engine: $script" }

$pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pythonw) {
    $candidate = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\pythonw.exe'
    if (Test-Path -LiteralPath $candidate) { $pythonw = $candidate }
}
if (-not $pythonw) { throw 'pythonw.exe not found. Install Python 3.10+ or add it to PATH.' }

$user = (whoami.exe).Trim()
if ($LASTEXITCODE -ne 0 -or -not $user) { throw 'Cannot determine current Windows user.' }
$arguments = '"{0}" run --quiet' -f $script
$suite = Join-Path $PSScriptRoot 'backup-suite.py'
if (Test-Path -LiteralPath $suite -PathType Leaf) {
    $arguments = '-B "{0}"' -f $suite
}
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $hub

$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = 'PT2M'
$daily = New-ScheduledTaskTrigger -Daily -At $DailyAt

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -Hidden

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$description = 'AI-Hub: incremental project backup to the configured destination, keeps the last 10 versions per project.'

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($logon, $daily) `
    -Settings $settings -Principal $principal -Description $description -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
Write-Output ("Task:      " + $task.TaskName)
Write-Output ("State:     " + $task.State)
Write-Output ("Run as:    " + $user + " (interactive, hidden)")
Write-Output ("Trigger:   at logon +2 min; daily " + $DailyAt)
Write-Output ("Action:    " + $pythonw + " " + $arguments)
Write-Output ("Working:   " + $hub)

if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Output 'Started now. Check: python tools\backup.py status'
}

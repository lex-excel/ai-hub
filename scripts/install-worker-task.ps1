<#
.SYNOPSIS
Registers or updates the AI Hub worker fallback task (PowerShell 5.1).

.DESCRIPTION
The task runs every minute by default. Use -Minutes to override the interval
or -RunNow to start the task immediately after registration.
#>
[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [ValidatePattern('^[^\\/:*?"<>|\[\]]+$')]
    [string]$TaskName = 'AI-Hub worker',
    [ValidateRange(1, 44640)]
    [int]$Minutes = 1,
    [switch]$RunNow,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$taskPath = '\'
$query = 'schtasks /Query /TN "{0}{1}" /V /FO LIST' -f $taskPath, $TaskName

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskPath $taskPath -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskPath $taskPath -TaskName $TaskName -Confirm:$false
        Write-Output "Removed task: $TaskName"
    } else {
        Write-Output "Task not found: $TaskName"
    }
    Write-Output "Verify removal (task should be absent): $query"
    return
}

$hub = Split-Path -Parent $PSScriptRoot
$worker = Join-Path $hub 'tools\worker.py'
if (-not (Test-Path -LiteralPath $worker -PathType Leaf)) { throw "Missing worker: $worker" }

$pythonw = (Get-Command pythonw.exe -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $pythonw -and $env:LOCALAPPDATA) {
    $candidate = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\pythonw.exe'
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $pythonw = $candidate }
}
if (-not $pythonw) { throw 'pythonw.exe not found. Install Python 3.10+ or add it to PATH.' }

$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '"{0}" once' -f $worker
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $hub

$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = 'PT2M'
$interval = New-TimeSpan -Minutes $Minutes
$repeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).Add($interval)) `
    -RepetitionInterval $interval -RepetitionDuration (New-TimeSpan -Days 3650)

$settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -Hidden `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskPath $taskPath -TaskName $TaskName -Action $action `
    -Trigger @($logon, $repeat) -Settings $settings -Principal $principal `
    -Description 'AI-Hub: process one eligible Codex queue entry.' -Force | Out-Null

if ($RunNow) {
    Start-ScheduledTask -TaskPath $taskPath -TaskName $TaskName
    Write-Output 'Start requested. Check storage\worker.log for the outcome.'
}

$task = Get-ScheduledTask -TaskPath $taskPath -TaskName $TaskName
Write-Output "Task:      $($task.TaskName)"
Write-Output "State:     $($task.State)"
Write-Output "Run as:    $user (interactive, limited)"
Write-Output "Trigger:   at logon +2 min; every $Minutes min for 3650 days"
Write-Output "Action:    `"$pythonw`" $arguments"
Write-Output "Working:   $hub"
Write-Output "Verify:    $query"

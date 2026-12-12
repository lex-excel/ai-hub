[CmdletBinding()]
param([switch]$InstallOffice, [switch]$RunOffice)

$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$office = 'AI-Hub Habblaud'
$guard = 'AI-Hub Habblaud guard'

if ($InstallOffice) {
    $launcher = Join-Path $PSScriptRoot 'start-habblaud-background.py'
    $guardScript = Join-Path $PSScriptRoot 'habblaud-guard.py'
    $entry = Join-Path $hub 'integrations\habblaud\start.ps1'
    $server = Join-Path $hub 'integrations\habblaud\app\dist\server\index.js'
    foreach ($file in $launcher, $guardScript, $entry, $server) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing file: $file" }
    }
    $pythonw = (Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
    $null = Get-Command node.exe -CommandType Application

    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

    # Office: starts at sign-in and stays running while node serves.
    $officeTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $officeSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    $officeAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('-B "{0}"' -f $launcher) -WorkingDirectory $hub
    Register-ScheduledTask -TaskPath '\' -TaskName $office -Action $officeAction -Trigger $officeTrigger `
        -Settings $officeSettings -Principal $principal -Description 'AI-Hub: start local Habblaud on 127.0.0.1:4949 at Windows sign-in.' -Force | Out-Null

    # Guard: at sign-in and every 3 minutes; checks HTTP and recovers the office.
    $guardLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
    $guardRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes 3) -RepetitionDuration (New-TimeSpan -Days 3650)
    $guardSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    $guardAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('-B "{0}"' -f $guardScript) -WorkingDirectory $hub
    Register-ScheduledTask -TaskPath '\' -TaskName $guard -Action $guardAction -Trigger @($guardLogon, $guardRepeat) `
        -Settings $guardSettings -Principal $principal -Description 'AI-Hub: check local Habblaud every 3 minutes and recover it if it is down or hung.' -Force | Out-Null
}

if ($RunOffice) { schtasks /run /tn $office | Out-Null }

$tasks = @(Get-ScheduledTask | Where-Object { $_.TaskName -like 'AI-Hub *' } | Sort-Object TaskPath, TaskName)
foreach ($task in $tasks) {
    $info = $task | Get-ScheduledTaskInfo
    [pscustomobject]@{
        Task = "$($task.TaskPath)$($task.TaskName)"
        State = $task.State
        LastRun = $info.LastRunTime
        Result = '0x{0:X8}' -f $info.LastTaskResult
        NextRun = $info.NextRunTime
    }
}

# ASCII for Windows PowerShell 5.1. Re-running updates only this named task.
[CmdletBinding()]
param([switch]$RunNow, [switch]$Uninstall)
$ErrorActionPreference = 'Stop'
$name = 'AI-Hub documentation audit'
if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
    }
    return
}
$hub = Split-Path -Parent $PSScriptRoot
$entry = Join-Path $PSScriptRoot 'doc-audit.py'
if (-not (Test-Path -LiteralPath $entry -PathType Leaf)) { throw "Missing $entry" }
$pythonw = (Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -Daily -At '11:00'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 8) -Hidden
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('-B "{0}" --save' -f $entry) -WorkingDirectory $hub
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Description 'Offline documentation checks for the AI-Hub Auditor.' -Force | Out-Null
if ($RunNow) { Start-ScheduledTask -TaskName $name -TaskPath '\' }
Get-ScheduledTask -TaskName $name -TaskPath '\' | Get-ScheduledTaskInfo

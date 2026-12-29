[CmdletBinding()]
param([switch]$PlanOnly)
$ErrorActionPreference = 'Stop'
$name = 'AI-Hub version check'
$hub = Split-Path -Parent $PSScriptRoot
$entry = Join-Path $hub 'tools\version.py'
if (-not (Test-Path -LiteralPath $entry -PathType Leaf)) { throw "Missing $entry" }
$pythonw = (Get-Command pythonw.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $pythonw) {
    $python = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($python) { $pythonw = Join-Path (Split-Path -Parent $python.Source) 'pythonw.exe' }
}
if (-not $pythonw -or -not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
    $pythonw = (& py -3 -c "import sys; from pathlib import Path; print(Path(sys.executable).with_name('pythonw.exe'))").Trim()
}
if (-not $pythonw -or -not (Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw 'pythonw.exe not found.' }
$user = (whoami.exe).Trim()
if ($LASTEXITCODE -ne 0 -or -not $user) { throw 'Cannot determine current Windows user.' }
$arguments = '-B "{0}" check' -f $entry
$plan = [ordered]@{
    TaskName = $name; TaskPath = '\'; Root = $hub; Execute = $pythonw
    Arguments = $arguments; WorkingDirectory = $hub; User = $user
    RepetitionMinutes = 360; Register = (-not $PlanOnly)
}
if ($PlanOnly) {
    $plan | ConvertTo-Json
    return
}

# Enumerate successfully or fail closed; do not interpret denied access as no task.
$existing = @(Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name })
if ($existing.Count -gt 0) {
    if ($existing.Count -ne 1) { throw 'Refused: ambiguous existing task.' }
    $task = $existing[0]
    $actions = @($task.Actions)
    if ($actions.Count -ne 1 -or $task.Principal.UserId -ine $user -or
        $actions[0].Execute -ine $pythonw -or
        $actions[0].Arguments -cne $arguments -or
        $actions[0].WorkingDirectory -ine $hub -or
        $task.Principal.RunLevel -ne 'Limited' -or
        $task.Principal.LogonType -ne 'Interactive') {
        throw 'Refused: existing task has different action, root, or owner. Review its configuration manually.'
    }
    Write-Output 'Matching task already exists; no registration or modification performed.'
    return
}
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours 6) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 8) -Hidden
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $hub
# No -Force: an intervening registration must not be overwritten.
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'AI-Hub version check (network, every six hours)' | Out-Null
Write-Output 'Version check task registered.'

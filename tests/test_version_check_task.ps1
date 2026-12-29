# No scheduled task registration: every Scheduler command used by wrapper is mocked.
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts\install-version-check-task.ps1'
function global:Get-ScheduledTask { throw 'scheduler query forbidden during PlanOnly' }
function global:Register-ScheduledTask { throw 'registration forbidden in this test' }
$plan = & $wrapper -PlanOnly | ConvertFrom-Json
if ($plan.Register -ne $false -or $plan.RepetitionMinutes -ne 360 -or $plan.TaskName -ne 'AI-Hub version check') { throw 'PlanOnly failed' }
$global:fake = [pscustomobject]@{
    TaskName = $plan.TaskName
    Principal = [pscustomobject]@{ UserId = $plan.User; RunLevel = 'Limited'; LogonType = 'Interactive' }
    Actions = @([pscustomobject]@{ Execute = $plan.Execute; Arguments = $plan.Arguments; WorkingDirectory = $plan.Root })
}
function global:Get-ScheduledTask { param([string]$TaskPath); $global:fake }
function Assert-Refusal {
    try { & $wrapper | Out-Null } catch {
        if ($_.Exception.Message -like 'Refused:*') { return }
        throw
    }
    throw 'Expected refusal'
}
$out = & $wrapper
if ($out -notmatch 'Matching task already exists') { throw 'Matching task not retained' }
$global:fake.Actions[0].WorkingDirectory = 'C:\OtherHub'
Assert-Refusal
$global:fake.Actions[0].WorkingDirectory = $plan.Root
$global:fake.Actions[0].Arguments = '-B "C:\OtherHub\tools\version.py" check'
Assert-Refusal
$global:fake.Actions[0].Arguments = $plan.Arguments
$global:fake.Principal.UserId = 'other\owner'
Assert-Refusal
$global:fake.Principal.UserId = $plan.User
$global:fake.Actions += $global:fake.Actions[0]
Assert-Refusal
Write-Output 'Version task wrapper: PlanOnly, idempotent existing, foreign root/action/owner and ambiguous action PASS'

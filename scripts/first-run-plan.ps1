[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Core', 'Office')]
    [string]$Mode,
    [switch]$AsJson
)

# Read-only outline; no commands below are executed.
$withOffice = $Mode -eq 'Office'
$backup = 'python tools/backup.py setup --dest "<confirmed-local-path>"'
if (-not $withOffice) { $backup += ' --skip-office' }
$dependencies = @('Windows PowerShell', 'Git', 'Python 3.10+ and Python Launcher', 'Codex CLI', 'DeepSeek Harness Desktop')
$officeSteps = @()
if ($withOffice) {
    $dependencies += 'Node.js 22.12+ and npm'
    $officeSteps = @(
        'cd integrations/habblaud/app; npm ci; npm run typecheck; npm run build'
        'from root: scripts/background-tasks.ps1 -InstallOffice -RunOffice'
        'http://127.0.0.1:4949/api/health'
    )
}
$plan = [ordered]@{
    mode = if ($withOffice) { 'Office' } else { 'Core' }
    required = $dependencies
    bootstrap = @(
        'scripts/setup-home.ps1 -NoOnboard'
        'python tools/client_instructions.py --check'
        'codex login status'
    )
    localSchedules = @(
        'scripts/panel-schedule.ps1 -TasksOnly'
        'scripts/install-doc-audit-task.ps1'
        'scripts/install-backup-task.ps1'
    )
    optionalWithApproval = @(
        'scripts/panel-schedule.ps1 (network balance collectors)'
        'scripts/install-worker-task.ps1'
        'scripts/setup-home.ps1 -NoOnboard -ScheduleVersionCheck'
        'Harness model-watch and monthly audit schedules'
    )
    backup = $backup
    office = $officeSteps
    checks = @(
        'python tools/hub.py doctor'
        'python -m unittest discover -s tests -t tests'
        'python -B scripts/doc-audit.py'
        'python tools/backup.py check --deep'
    )
}
if ($AsJson) { $plan | ConvertTo-Json -Depth 4 }
else {
    foreach ($key in $plan.Keys) {
        Write-Output ($key + ':')
        foreach ($step in $plan[$key]) { Write-Output ('  ' + $step) }
    }
}

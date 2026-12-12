# Local AI Hub - Task Scheduler jobs that feed the Harness work panel.
# Idempotent: run again after moving the hub, after a Windows reset, or to repair the schedule.
#   powershell -ExecutionPolicy Bypass -File scripts\panel-schedule.ps1
# ASCII only: PowerShell 5.1 misreads Cyrillic in files without a BOM.
#
# Jobs:
#   AI-Hub balances  every 2 minutes  -> storage\balances.json, storage\spend.json (network + logs)
#   AI-Hub tasks     every 1 minute   -> storage\tasks.json (cards and open plans, no network)
# The panel itself only reads these files, so the cadence here is the freshness the owner sees.
$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'

$jobs = @(
  @{ Name = 'AI-Hub balances'; Minutes = 2; Script = Join-Path $hub 'scripts\panel-balances.vbs' },
  @{ Name = 'AI-Hub tasks';    Minutes = 1; Script = Join-Path $hub 'scripts\panel-tasks.vbs' }
)

foreach ($job in $jobs) {
  if (-not (Test-Path -LiteralPath $job.Script)) { throw "Script not found: $($job.Script)" }
  $action = '"{0}" "{1}"' -f $wscript, $job.Script

  & schtasks.exe /Create /TN $job.Name /TR $action /SC MINUTE /MO $job.Minutes /F | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "schtasks failed for $($job.Name) (exit $LASTEXITCODE)" }
  Write-Output ("{0}: every {1} min -> {2}" -f $job.Name, $job.Minutes, $job.Script)
}

Write-Output 'Panel schedule is in place. Check: schtasks /Query /TN "AI-Hub balances" /V /FO LIST'

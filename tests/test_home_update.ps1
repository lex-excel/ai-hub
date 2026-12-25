# Offline synthetic fixture, no real users, tasks, processes, secrets or network.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$fixture = Join-Path $env:TEMP ('aihub-home-update-test-' + (Get-Random))
$homeDir = Join-Path $fixture 'home'
$hub = Join-Path $fixture 'hub'
$runtime = Join-Path $fixture 'panel'
$bin = Join-Path $fixture 'bin'
$backup = Join-Path $fixture 'backup'
$oldHome = $env:USERPROFILE
$oldPath = $env:PATH
try {
    New-Item -ItemType Directory -Path "$homeDir\.dsh\profiles\desktop", "$hub\scripts", "$hub\tools", "$hub\storage", "$hub\config", "$runtime\public", $bin, $backup | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo 'scripts\backup-home.ps1'), (Join-Path $repo 'scripts\setup-home.ps1'), (Join-Path $repo 'scripts\update-home.ps1') -Destination "$hub\scripts"
    Set-Content -LiteralPath "$hub\VERSION" -Value '1.0.2'
    Set-Content -LiteralPath "$hub\AGENTS.md" -Value 'synthetic'
    Set-Content -LiteralPath "$hub\tools\hub.py" -Value '# synthetic'
    Set-Content -LiteralPath "$hub\storage\only-home.txt" -Value 'HOME ONLY'
    Set-Content -LiteralPath "$hub\config\branding.json" -Value '{"schema":1,"name":"HOME ONLY","mark":"aihub","updatedAt":"old"}'
    Set-Content -LiteralPath "$homeDir\.dsh\profiles\desktop\sentinel.txt" -Value 'HOME ONLY'
    Set-Content -LiteralPath "$hub\.env.example" -Value '# synthetic no secrets'
    Set-Content -LiteralPath "$runtime\server.py" -Value '# synthetic'
    Set-Content -LiteralPath "$runtime\public\index.html" -Value 'synthetic'
    Set-Content -LiteralPath "$bin\python.cmd" -Value '@echo synthetic python'
    $env:USERPROFILE = $homeDir
    $env:PATH = "$bin;$oldPath"
    # Do not query the host task scheduler; only synthetic XML and task metadata.
    function Get-ScheduledTask { param($TaskName,$TaskPath,$ErrorAction) @{ TaskPath='\' } }
    function Export-ScheduledTask { param($TaskName,$TaskPath) '<Task>synthetic</Task>' }
    $brandBefore = (Get-FileHash -LiteralPath "$hub\config\branding.json").Hash
    $profileBefore = (Get-FileHash -LiteralPath "$homeDir\.dsh\profiles\desktop\sentinel.txt").Hash
    & "$hub\scripts\backup-home.ps1" -Root $backup -PanelRuntime $runtime -NoPrune
    if ($LASTEXITCODE -ne 0) { throw 'backup failed' }
    & "$hub\scripts\backup-home.ps1" -Root $backup -Check
    if ($LASTEXITCODE -ne 0) { throw 'backup check failed' }
    $snap = Get-ChildItem -LiteralPath $backup -Directory | Sort-Object Name -Descending | Select-Object -First 1
    foreach ($rel in @('hub\storage\only-home.txt','standalone-panel\public\index.html','scheduled-tasks\AI-Hub web-panel.xml')) { if (-not (Test-Path -LiteralPath (Join-Path $snap.FullName $rel))) { throw "missing $rel" } }
    try { & "$hub\scripts\backup-home.ps1" -Root "$hub\nested" -NoPrune -DryRun; throw 'nested path accepted' } catch { if ($_.Exception.Message -notmatch 'outside all source') { throw } }
    New-Item -ItemType Directory -Path "$hub\.git" | Out-Null
    & "$hub\scripts\setup-home.ps1" -NoOnboard -NoDoctor
    if ($LASTEXITCODE -ne 0) { throw 'setup failed' }
    & "$hub\scripts\update-home.ps1" -AlreadyUpdated -PanelRuntime $runtime -SkipTests -SkipDoctor
    if ($LASTEXITCODE -ne 0) { throw 'update failed' }
    if ((Get-FileHash -LiteralPath "$hub\config\branding.json").Hash -ne $brandBefore) { throw 'brand changed' }
    if ((Get-FileHash -LiteralPath "$homeDir\.dsh\profiles\desktop\sentinel.txt").Hash -ne $profileBefore) { throw 'profile changed' }
    if ((Get-Content -LiteralPath "$hub\storage\only-home.txt" -Raw).Trim() -ne 'HOME ONLY') { throw 'home data changed' }
    Write-Host 'PASS synthetic runtime backup + task XML, check count, nested destination refusal, default profile and brand preserved, actual independent update entrypoint'
    # Adversarial: same timestamp and suffix must never mutate an existing snapshot.
    $collision = Join-Path $fixture 'collision'
    New-Item -ItemType Directory -Path $collision | Out-Null
    function Get-Date { [datetime]'2026-12-25T10:00:00' }
    function Get-Random { param($Minimum,$Maximum) 123456 }
    & "$hub\scripts\backup-home.ps1" -Root $collision -NoPrune
    if ($LASTEXITCODE -ne 0) { throw 'first deterministic backup failed' }
    $original = Get-ChildItem -LiteralPath $collision -Directory | Select-Object -First 1
    $manifestBefore = (Get-FileHash -LiteralPath (Join-Path $original.FullName 'MANIFEST.json')).Hash
    $contentBefore = (Get-FileHash -LiteralPath (Join-Path $original.FullName 'hub\storage\only-home.txt')).Hash
    Set-Content -LiteralPath "$hub\storage\only-home.txt" -Value 'CHANGED AFTER FIRST BACKUP'
    $rejected = $false
    try { & "$hub\scripts\backup-home.ps1" -Root $collision -NoPrune } catch { $rejected = $true }
    if (-not $rejected) { throw 'collision was not rejected' }
    if ((Get-ChildItem -LiteralPath $collision -Directory | Measure-Object).Count -ne 1) { throw 'unexpected extra snapshot' }
    if ((Get-FileHash -LiteralPath (Join-Path $original.FullName 'MANIFEST.json')).Hash -ne $manifestBefore -or (Get-FileHash -LiteralPath (Join-Path $original.FullName 'hub\storage\only-home.txt')).Hash -ne $contentBefore) { throw 'collision mutated previous snapshot' }
    & "$hub\scripts\backup-home.ps1" -Root $collision -Check
    if ($LASTEXITCODE -ne 0) { throw 'previous backup invalidated' }
    Remove-Item -LiteralPath 'Function:Get-Date','Function:Get-Random'
    Write-Host 'PASS collision fails closed and earlier manifest/content remain byte-identical'
    # Adversarial: external version checker failure must not report update success.
    Set-Content -LiteralPath "$bin\python.cmd" -Value '@exit /b 17'
    & "$hub\scripts\update-home.ps1" -AlreadyUpdated -SkipBackup -SkipTests -SkipDoctor
    if ($LASTEXITCODE -eq 0) { throw 'version-check failure was ignored' }
    Write-Host 'PASS failed version checker propagates nonzero update exit'

} finally {
    $env:USERPROFILE = $oldHome
    $env:PATH = $oldPath
    Write-Host "Synthetic fixture retained for inspection: $fixture"
}

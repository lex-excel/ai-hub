# AI-Hub — резервная копия всех четырёх частей продукта.
#
# Копия = хаб (правила, задачи, планы, знания, конфигурация) + рабочая панель +
# ИИ-офис с его данными + профиль DeepSeek Harness. Хранится последних Keep
# снимков; старый удаляется только после успешной новой копии.
#
# Использование:
#   powershell -File scripts\backup-home.ps1                      # в сохранённый каталог
#   powershell -File scripts\backup-home.ps1 -Root "<путь>"       # задать каталог
#   powershell -File scripts\backup-home.ps1 -Root "<путь>" -InstallTask
#   powershell -File scripts\backup-home.ps1 -NoSecrets           # снимок для переноса
#   powershell -File scripts\backup-home.ps1 -Check               # проверить копию
#   powershell -File scripts\backup-home.ps1 -DryRun              # состав без копирования
[CmdletBinding()]
param(
    [string]$Root = '',
    [switch]$NoSecrets,
    [switch]$InstallTask,
    [int]$Keep = 10,
    [switch]$Check,
    [switch]$DryRun,
    [switch]$NoPrune,
    [string]$PanelRuntime = ''
)

$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$dshHome = Join-Path $env:USERPROFILE '.dsh'
$stateFile = Join-Path $hub 'storage\backup-home.json'
$excludeDirs = @('.git', 'node_modules', '__pycache__', '.cache', 'tmp', 'graphify-out', '.obsidian', '.zcode', '.vscode')
$excludeFiles = @('Thumbs.db', 'desktop.ini', '.DS_Store', '*.log', '*.pyc', '*.tmp')
$secretFiles = @('.env', '.env.local', 'auth.json', 'auth.json.lock', '.credentials.yaml', 'state.db')

function Get-Root {
    if ($Root) { return $Root }
    if (Test-Path -LiteralPath $stateFile) {
        $saved = Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($saved.root) { return $saved.root }
    }
    return (Join-Path $env:USERPROFILE 'AI-Hub-backups')
}

function Write-Manifest($path, $payload) {
    $payload | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $path -Encoding UTF8
}

function Test-Skip($item, $relative) {
    if ($excludeDirs -contains $item.Name) { return $true }
    foreach ($pattern in $excludeFiles) { if ($item.Name -like $pattern) { return $true } }
    if ($NoSecrets -and ($secretFiles -contains $item.Name)) { return $true }
    foreach ($part in $item.FullName.Split('\')) { if ($excludeDirs -contains $part) { return $true } }
    return $false
}

function Copy-Part($source, $target, $label) {
    if (-not (Test-Path -LiteralPath $source)) { return 0 }
    $count = 0
    $rootPath = (Resolve-Path -LiteralPath $source).Path
    Get-ChildItem -LiteralPath $rootPath -Recurse -File -Force -ErrorAction Stop | ForEach-Object {
        $item = $_
        if (Test-Skip $item '') { return }
        $relative = $item.FullName.Substring($rootPath.Length).TrimStart('\')
        $destination = Join-Path $target $relative
        $parent = Split-Path -Parent $destination
        if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
        Copy-Item -LiteralPath $item.FullName -Destination $destination -Force
        $count++
    }
    return $count
}

function Remove-Old($rootPath, $keep) {
    $snapshots = Get-ChildItem -LiteralPath $rootPath -Directory -Filter 'AI-Hub-*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending
    if ($snapshots.Count -le $keep) { return @() }
    $removed = @()
    $snapshots | Select-Object -Skip $keep | ForEach-Object {
        $target = (Resolve-Path -LiteralPath $_.FullName).Path
        $approvedRoot = (Resolve-Path -LiteralPath $rootPath).Path.TrimEnd('\')
        if ((Split-Path -Parent $target) -ne $approvedRoot -or ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected backup retention target' }
        Remove-Item -LiteralPath $target -Recurse -Force
        $removed += $_.Name
    }
    return $removed
}

function Invoke-Check {
    $rootPath = Get-Root
    if (-not (Test-Path -LiteralPath $rootPath)) {
        Write-Host ("Нет каталога копий: " + $rootPath)
        return 2
    }
    $latest = Get-ChildItem -LiteralPath $rootPath -Directory -Filter 'AI-Hub-*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1
    if (-not $latest) {
        Write-Host ("В каталоге нет снимков: " + $rootPath)
        return 2
    }
    $problems = @()
    $manifestPath = Join-Path $latest.FullName 'MANIFEST.json'
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        $problems += 'нет MANIFEST.json'
    } else {
        $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
         $actual = (Get-ChildItem -LiteralPath $latest.FullName -Recurse -File -Force | Where-Object { $_.FullName -ne $manifestPath } | Measure-Object).Count
        if ($manifest.files -and ($actual -ne [int]$manifest.files)) {
            $problems += ("файлов " + $actual + " вместо " + $manifest.files)
        }
        foreach ($part in $manifest.parts) {
            if (-not (Test-Path -LiteralPath (Join-Path $latest.FullName $part.path))) {
                $problems += ("нет части " + $part.path)
            }
        }
    }
    foreach ($required in @('hub\VERSION', 'hub\tools\hub.py', 'hub\AGENTS.md')) {
        if (-not (Test-Path -LiteralPath (Join-Path $latest.FullName $required))) {
            $problems += ("нет " + $required)
        }
    }
    Write-Host ("Проверка копии: " + $latest.FullName)
    if ($problems.Count -gt 0) {
        Write-Host "RESULT FAIL"
        $problems | ForEach-Object { Write-Host ("  !! " + $_) }
        return 1
    }
    Write-Host "RESULT OK"
    return 0
}

# --- проверка существующей копии --------------------------------------------
if ($Check) { exit (Invoke-Check) }

$rootPath = Get-Root
if (-not (Test-Path -LiteralPath $rootPath)) { New-Item -ItemType Directory -Force -Path $rootPath | Out-Null }
# High-resolution timestamp + random suffix; a collision must fail instead of merging.
$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fffffff') + '-' + (Get-Random -Minimum 100000 -Maximum 1000000)
$snapshot = Join-Path $rootPath ('AI-Hub-' + $stamp)
$parts = @(
    @{ name = 'hub'; path = 'hub'; source = $hub },
    @{ name = 'harness'; path = 'dsh\profiles\desktop'; source = (Join-Path $dshHome 'profiles\desktop') },
    @{ name = 'panel'; path = 'dsh\local-plugins'; source = (Join-Path $dshHome 'local-plugins') }
)

# Explicit standalone runtime path: no discovery or guessing across installations.
if ($PanelRuntime) {
    $panel = (Resolve-Path -LiteralPath $PanelRuntime).Path.TrimEnd('\')
    if ($panel -notmatch '^[A-Za-z]:\\' -or -not (Test-Path -LiteralPath (Join-Path $panel 'server.py') -PathType Leaf) -or -not (Test-Path -LiteralPath (Join-Path $panel 'public\index.html') -PathType Leaf)) { throw 'PanelRuntime must be an existing local standalone panel folder' }
    if (($panel -eq $hub.TrimEnd('\')) -or ($hub.StartsWith($panel + '\',[System.StringComparison]::OrdinalIgnoreCase))) { throw 'PanelRuntime must not be the hub or its ancestor' }
    $parts += @{ name = 'standalone-panel'; path = 'standalone-panel'; source = $panel }
}
# Backup root must be outside each source to avoid recursive copying.
$rootFull = (Resolve-Path -LiteralPath $rootPath).Path.TrimEnd('\')
foreach ($part in $parts) {
    if (-not (Test-Path -LiteralPath $part.source)) { continue }
    $sourceFull = (Resolve-Path -LiteralPath $part.source).Path.TrimEnd('\')
    if ($rootFull -eq $sourceFull -or $rootFull.StartsWith($sourceFull + '\',[System.StringComparison]::OrdinalIgnoreCase)) { throw 'Backup destination must be outside all source folders' }
}

Write-Host ("AI-Hub backup: " + $snapshot)
if ($NoSecrets) { Write-Host "  режим без секретов (-NoSecrets)" }

$plan = @()
foreach ($part in $parts) {
    if (-not (Test-Path -LiteralPath $part.source)) {
        Write-Host ("  ~   пропущено: " + $part.name + " (нет " + $part.source + ")")
        continue
    }
    $count = (Get-ChildItem -LiteralPath $part.source -Recurse -File -Force -ErrorAction Stop | Where-Object { -not (Test-Skip $_ '') } | Measure-Object).Count
    $plan += [ordered]@{ name = $part.name; path = $part.path; source = $part.source; files = $count }
    Write-Host ("  " + $part.name + ": " + $count + " файлов")
}

if ($DryRun) {
    Write-Host "DryRun: копирование не выполнялось."
    exit 0
}

New-Item -ItemType Directory -Path $snapshot -ErrorAction Stop | Out-Null
$started = Get-Date
foreach ($part in $parts) {
    if (-not (Test-Path -LiteralPath $part.source)) { continue }
    $target = Join-Path $snapshot $part.path
    New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
    $actualCount = Copy-Part $part.source $target $part.name
    $expectedCount = ($plan | Where-Object { $_.name -eq $part.name }).files
    if ($actualCount -ne $expectedCount) { throw ("Source changed during backup: " + $part.name) }
}

# Scheduled task definitions are local recovery metadata only. No task is changed.
if ($PanelRuntime) {
    $taskDir = Join-Path $snapshot 'scheduled-tasks'
    New-Item -ItemType Directory -Path $taskDir | Out-Null
    foreach ($name in @('AI-Hub web-panel','AI-Hub Habblaud','AI-Hub Habblaud guard')) {
        $task = Get-ScheduledTask -TaskName $name -TaskPath "\" -ErrorAction SilentlyContinue
        if ($task) { Export-ScheduledTask -TaskName $name -TaskPath $task.TaskPath | Set-Content -LiteralPath (Join-Path $taskDir ($name + '.xml')) -Encoding Unicode } else { Write-Host ("  ~   task metadata not found: " + $name) }
    }
}
$copied = (Get-ChildItem -LiteralPath $snapshot -Recurse -File -Force -ErrorAction Stop | Measure-Object -Property Length -Sum)
$totalBytes = 0
if ($copied.Sum) { $totalBytes = $copied.Sum }
$manifest = [ordered]@{
    schema = 1
    createdAt = (Get-Date).ToString('o')
    startedAt = $started.ToString('o')
    seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
    product = 'AI-Hub'
    version = (Get-Content -LiteralPath (Join-Path $hub 'VERSION') -Raw -Encoding UTF8).Trim()
    noSecrets = [bool]$NoSecrets
    files = $copied.Count
    bytes = $totalBytes
    parts = $plan
}
Write-Manifest (Join-Path $snapshot 'MANIFEST.json') $manifest

# проверка: манифест читается, ключевые файлы на месте
$verifyProblems = @()
$readBack = Get-Content -LiteralPath (Join-Path $snapshot 'MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $readBack.createdAt) { $verifyProblems += 'манифест не читается' }
$actualFiles = (Get-ChildItem -LiteralPath $snapshot -Recurse -File -Force -ErrorAction Stop | Where-Object { $_.FullName -ne (Join-Path $snapshot 'MANIFEST.json') } | Measure-Object).Count
if ($actualFiles -ne [int]$readBack.files -or $actualFiles -ne $copied.Count) { $verifyProblems += 'Backup file count mismatch' }
foreach ($part in $readBack.parts) { if (-not (Test-Path -LiteralPath (Join-Path $snapshot $part.path))) { $verifyProblems += ('Missing backup part: ' + $part.path) } }

foreach ($required in @('hub\VERSION', 'hub\tools\hub.py', 'hub\AGENTS.md')) {
    if (-not (Test-Path -LiteralPath (Join-Path $snapshot $required))) { $verifyProblems += ("нет " + $required) }
}
if ($verifyProblems.Count -gt 0) {
    Write-Host "RESULT FAIL: копия неполная, старая копия не удаляется"
    $verifyProblems | ForEach-Object { Write-Host ("  !! " + $_) }
    exit 1
}

$removed = @()
if (-not $NoPrune) { $removed = Remove-Old $rootPath $Keep }
Write-Host ("  готово: файлов " + $copied.Count + ", объём " + [math]::Round($totalBytes / 1MB, 1) + " МБ")
foreach ($name in $removed) { Write-Host ("  удалён старый снимок: " + $name) }

if ($InstallTask) {
    $taskName = 'AI-Hub home backup'
    $scriptPath = Join-Path $hub 'scripts\backup-home.ps1'
    try {
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -File "' + $scriptPath + '" -Root "' + $rootPath + '"') -WorkingDirectory $hub
        $morning = New-ScheduledTaskTrigger -Daily -At '08:15'
        $logon = New-ScheduledTaskTrigger -AtLogOn
        try { $logon.Delay = 'PT3M' } catch { }
        $principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($morning, $logon) -Principal $principal -Force -Description 'Резервная копия AI-Hub (все четыре части)' | Out-Null
        Write-Host ("  OK  задание Планировщика: " + $taskName)
    } catch {
        Write-Host ("  !!  не удалось создать задание: " + $_.Exception.Message)
        exit 1
    }
}

Write-Host "RESULT OK"
exit 0

# AI-Hub — обновление домашнего экземпляра.
#
# Порядок: копия → получение версии → профиль Harness и панель → проверки.
# Использование:
#   powershell -File scripts\update-home.ps1
#   powershell -File scripts\update-home.ps1 -SkipBackup -SkipTests
#   powershell -File scripts\update-home.ps1 -Tag v0.2.0     # конкретный выпуск
[CmdletBinding()]
param(
    [switch]$SkipBackup,
    [switch]$SkipTests,
    [switch]$SkipDoctor,
    [string]$Tag = '',
    [switch]$InstallProfile,
    [switch]$AlreadyUpdated,
    [string]$PanelRuntime = ''
)

$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$problems = @()
if ($AlreadyUpdated -and $Tag) { throw "Choose -AlreadyUpdated or -Tag, not both" }

function Write-Step($text) { Write-Host ("  " + $text) }
function Write-Bad($text) { Write-Host ("  !! " + $text) -ForegroundColor Yellow; $script:problems += $text }

Write-Host ("AI-Hub update: " + $hub)
if (-not (Test-Path -LiteralPath (Join-Path $hub '.git'))) {
    throw "Нет .git: обновление возможно только в клоне репозитория (см. docs/UPDATE.md)"
}

$oldVersion = (Get-Content -LiteralPath (Join-Path $hub 'VERSION') -Raw -Encoding UTF8).Trim()
Write-Step ("Текущая версия: " + $oldVersion)

# 1. Копия перед обновлением -------------------------------------------------
if ($SkipBackup) {
    Write-Host "  ~   резервная копия пропущена (-SkipBackup): откат будет только через git"
} else {
    Write-Step "Резервная копия перед обновлением…"
    $backupArgs = @{ NoPrune = $true }
    if ($PanelRuntime) { $backupArgs.PanelRuntime = $PanelRuntime }
    & (Join-Path $hub 'scripts\backup-home.ps1') @backupArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Bad "Резервная копия не создана — обновление остановлено"
        $problems | ForEach-Object { Write-Host ("  - " + $_) }
        exit 1
    }
}

# 2. Локальные правки и получение версии -------------------------------------
if (-not $AlreadyUpdated) {
$dirty = (& git -C $hub status --porcelain) | Where-Object { $_ -ne '' }
if ($dirty) {
    Write-Host "  ~   в рабочей папке есть локальные изменения:"
    $dirty | Select-Object -First 10 | ForEach-Object { Write-Host ("      " + $_) }
    Write-Bad "Локальные изменения мешают обновлению: закоммитьте их или уберите (docs/UPDATE.md)"
    $problems | ForEach-Object { Write-Host ("  - " + $_) }
    exit 1
}

Write-Step "Получение тегов и новой версии…"
& git -C $hub fetch --tags --prune
if ($LASTEXITCODE -ne 0) {
    Write-Bad "git fetch не удался: нет доступа к репозиторию"
    $problems | ForEach-Object { Write-Host ("  - " + $_) }
    exit 1
}

if ($Tag) {
    & git -C $hub merge --ff-only $Tag
} else {
    & git -C $hub pull --ff-only
}
if ($LASTEXITCODE -ne 0) {
    Write-Bad "Обновление не применено: истории разошлись или fetch неполный"
    $problems | ForEach-Object { Write-Host ("  - " + $_) }
    exit 1
}

}

$newVersion = (Get-Content -LiteralPath (Join-Path $hub 'VERSION') -Raw -Encoding UTF8).Trim()
Write-Step ("Версия после обновления: " + $newVersion)

# 3. Optional client profile only; panel and Office have independent runtimes.
if ($InstallProfile) {
    Write-Step "Optional Harness profile update..."
    & (Join-Path $hub 'scripts\setup-home.ps1') -InstallProfile -NoDoctor -NoOnboard
    if ($LASTEXITCODE -ne 0) { Write-Bad "Harness profile update failed" }
} else {
    Write-Step "Harness profile unchanged (optional -InstallProfile)."
}
Write-Step "Standalone panel and Office: see docs/UPDATE.md for explicit runtime refresh; no service is stopped by this script."

# 4. Проверки ----------------------------------------------------------------
$python = Get-Command python -ErrorAction SilentlyContinue
$pythonArgs = @()
if (-not $python) {
    $python = Get-Command py -ErrorAction SilentlyContinue
    $pythonArgs = @('-3')
}
if (-not $python) {
    Write-Bad "Python не найден: проверки не выполнены"
} else {
    if (-not $SkipDoctor) {
        Write-Host ""
        Write-Host "Самопроверка:"
        $doctorArgs = @('doctor')
        if (-not $InstallProfile) { $doctorArgs += '--core' }
        & $python.Source @pythonArgs -B (Join-Path $hub 'tools\hub.py') @doctorArgs
        if ($LASTEXITCODE -ne 0) { Write-Bad "doctor вернул код $LASTEXITCODE" }
    }
    if (-not $SkipTests) {
        Write-Step "Тесты…"
        & $python.Source @pythonArgs -m unittest discover -s (Join-Path $hub 'tests') -t (Join-Path $hub 'tests')
        if ($LASTEXITCODE -ne 0) { Write-Bad "тесты не прошли" }
    }
    Write-Step "Проверка обновлений…"
    & $python.Source @pythonArgs -B (Join-Path $hub 'tools\version.py') check
    if ($LASTEXITCODE -ne 0) { Write-Bad "version.py check returned code $LASTEXITCODE" }
}

# 5. Итог --------------------------------------------------------------------
Write-Host ""
if ($problems.Count -gt 0) {
    Write-Host ("Обновление завершено с замечаниями (" + $problems.Count + "):") -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host ("  - " + $_) }
    Write-Host ("Откат: не сбрасывайте локальные данные; восстановите проверенную копию по docs/UPDATE.md")
    exit 1
}
Write-Host ("Готово: " + $oldVersion + " → " + $newVersion)
Write-Host "Код обновлён. Отдельно обновите локальный runtime панели и офис по docs/UPDATE.md; проверьте их до завершения обновления."
exit 0

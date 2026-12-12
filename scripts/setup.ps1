# Local AI Hub — установка/проверка окружения (идемпотентный).
# Использование: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
$hub = (Split-Path -Parent $PSScriptRoot)
Write-Host "AI Hub setup: $hub"

# 1. Python
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) { Write-Host "  OK  Python: $(python --version)" }
else { Write-Warning "Python не найден. Установите: winget install -e --id Python.Python.3.12 (или с python.org)" }

# 2. Git
$git = Get-Command git -ErrorAction SilentlyContinue
if ($git) { Write-Host "  OK  Git: $(git --version)" }
else { Write-Warning "Git не найден. Установите: winget install -e --id Git.Git" }

# 3. Каталоги (на случай переноса без части каталогов)
foreach ($d in "agents","config","docs","knowledge","plans","projects","security","skills","storage","tasks","tools","backups") {
    New-Item -ItemType Directory -Force -Path (Join-Path $hub $d) | Out-Null
}
Write-Host "  OK  Структура каталогов на месте"

# 4. .env (ключи вводит владелец; файл не коммитится)
if (-not (Test-Path "$hub\.env")) {
    Copy-Item "$hub\.env.example" "$hub\.env"
    Write-Host "  OK  Создан .env — впишите ключи поставщиков (notepad $hub\.env)"
} else { Write-Host "  OK  .env уже существует" }

# 5. Git-репозиторий
if (-not (Test-Path "$hub\.git")) {
    git -C $hub init -b main
    git -C $hub add -A
    # На чистой машине глобальная личность Git может быть не задана: без неё
    # первый коммит падает. Ставим локальную, только если своей нет.
    if (-not (git -C $hub config --get user.name 2>$null)) {
        git -C $hub config user.name "AI-Hub"
        git -C $hub config user.email "ai-hub@localhost"
    }
    git -C $hub commit -m "AI Hub: начальный каркас"
    Write-Host "  OK  Git-репозиторий инициализирован"
} else { Write-Host "  OK  Git-репозиторий уже инициализирован" }

# 6. Диагностика
python "$hub\tools\hub.py" doctor

# 7. Мастер первой настройки (T-0174): знакомство и подключение проектов.
#    Без консоли принимает значения по умолчанию; повторный запуск ничего не меняет.
if ($py -and (Test-Path "$hub\tools\onboard.py")) {
    & python -B "$hub\tools\onboard.py"
}
Write-Host "`nДальше: впишите ключи в .env и установите CLI-агентов (tools\adapters\README.md)."

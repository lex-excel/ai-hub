# AI-Hub — установка экземпляра на текущем ПК (идемпотентная).
#
# Использование:
#   powershell -File scripts\setup-home.ps1
#   powershell -File scripts\setup-home.ps1 -InstallProfile
#   powershell -File scripts\setup-home.ps1 -BackupRoot "<путь>"
#   powershell -File scripts\setup-home.ps1 -Brand "Название"
#   powershell -File scripts\setup-home.ps1 -Mark office
#   powershell -File scripts\setup-home.ps1 -Profile web
#   powershell -File scripts\setup-home.ps1 -NoOnboard
#   powershell -File scripts\setup-home.ps1 -ScheduleVersionCheck
#
# Скрипт ничего не перезаписывает без нужды: .env создаётся только если его нет,
# плагины и профиль Harness копируются из репозитория, ключи вводит владелец.
# Мастер первой настройки (tools\onboard.py) знакомится с пользователем и
# подключает его проекты; повторный запуск ничего не меняет.
[CmdletBinding()]
param(
    [switch]$InstallProfile,
    [switch]$SkipHarness,
    [switch]$NoDoctor,
    [switch]$NoOnboard,
    [string]$Profile = 'desktop',
    [string]$BackupRoot = '',
    [string]$Brand = '',
    [string]$Mark = '',
    [switch]$ScheduleVersionCheck,
    [ValidateSet('dsh','codex','claude','opencode','cursor')][string]$LinkClient,
    [switch]$RebindClient
)

$ErrorActionPreference = 'Stop'
$hub = Split-Path -Parent $PSScriptRoot
$dshHome = Join-Path $env:USERPROFILE '.dsh'
$profileName = $Profile
$problems = @()
if ($RebindClient -and -not $LinkClient) { throw '-RebindClient requires -LinkClient <one-client>' }
if ($SkipHarness -and $InstallProfile) { throw 'Choose either -SkipHarness or -InstallProfile' }

function Write-Step($text) { Write-Host ("  " + $text) }
function Write-Bad($text) { Write-Host ("  !! " + $text) -ForegroundColor Yellow; $script:problems += $text }

Write-Host ("AI-Hub setup: " + $hub)
if (-not (Test-Path -LiteralPath (Join-Path $hub 'VERSION'))) {
    throw "Это не каталог хаба: не найден VERSION. Запустите скрипт из клона репозитория."
}

# 1. Окружение ---------------------------------------------------------------
# Python запускаем как `python`, а если его нет в PATH — через лончер `py -3`.
$pythonExe = $null
$pythonArgs = @()
$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    $pythonExe = 'python'
    $pyVersion = (& python -V 2>&1 | Out-String).Trim()
    Write-Step ("OK  Python: " + $pyVersion)
} else {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        $pyVersion = (& py -3 -V 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -eq 0) {
            $pythonExe = 'py'
            $pythonArgs = @('-3')
            Write-Step ("OK  Python: " + $pyVersion + " (py -3)")
        } else {
            Write-Bad "Python не найден в PATH (py -3 не отвечает). Установите: winget install -e --id Python.Python.3.12"
        }
    } else {
        Write-Bad "Python не найден в PATH. Установите: winget install -e --id Python.Python.3.12"
    }
}

$git = Get-Command git -ErrorAction SilentlyContinue
if ($git) { Write-Step ("OK  Git: " + ((& git --version) -join ' ')) }
else { Write-Bad "Git не найден. Установите: winget install -e --id Git.Git" }

$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) { Write-Step ("OK  Node.js: " + ((& node -v) -join ' ')) }
else { Write-Host "  ~   Node.js не найден: ИИ-офис собирать не получится (winget install -e --id OpenJS.NodeJS.LTS)" }

# A ZIP template has no .git. Initialize local history only; do not stage or commit files.
if ($git -and -not (Test-Path -LiteralPath (Join-Path $hub '.git'))) {
    & git -C $hub init -b main | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Bad "Local Git initialization failed ($LASTEXITCODE)" }
    else { Write-Step "OK  Local Git repository initialized" }
}

# 2. Каталоги ----------------------------------------------------------------
foreach ($dir in @('storage', 'backups', 'tmp')) {
    $path = Join-Path $hub $dir
    if (-not (Test-Path -LiteralPath $path)) { New-Item -ItemType Directory -Force -Path $path | Out-Null }
}
Write-Step "OK  Рабочие каталоги (storage, backups, tmp) на месте"

# 3. .env --------------------------------------------------------------------
$envFile = Join-Path $hub '.env'
$envSample = Join-Path $hub '.env.example'
if ((-not (Test-Path -LiteralPath $envFile)) -and (Test-Path -LiteralPath $envSample)) {
    Copy-Item -LiteralPath $envSample -Destination $envFile
    Write-Step "OK  Создан .env из .env.example — ключи необязательны для Core"
} elseif (Test-Path -LiteralPath $envFile) {
    Write-Step "OK  .env уже существует (ключи не трогаем)"
} else {
    Write-Bad "Нет .env.example — создайте .env вручную (см. docs/INSTALL.md)"
}

# 3b. Мастер первой настройки: знакомство и подключение проектов (T-0174) -----
$onboardTool = Join-Path $hub 'tools\onboard.py'
if ($NoOnboard) {
    Write-Step "Мастер первой настройки пропущен (-NoOnboard)"
} elseif ($pythonExe -and (Test-Path -LiteralPath $onboardTool)) {
    $onboardArgs = @('-B', $onboardTool)
    if ($Brand) { $onboardArgs += @('--brand', $Brand) }
    if ($BackupRoot) { $onboardArgs += @('--backup-root', $BackupRoot) }
    & $pythonExe @pythonArgs @onboardArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Bad "мастер первой настройки вернул код $LASTEXITCODE — повторите: python tools\onboard.py"
    }
}

# 3c. Client instructions: read-only by default; change only a chosen client.
$ciTool = Join-Path $hub 'tools\client_instructions.py'
if ($pythonExe -and (Test-Path -LiteralPath $ciTool)) {
    if ($LinkClient) {
        $linkArgs = @('--apply', '--client', $LinkClient, '--hub', $hub)
        if ($RebindClient) { $linkArgs += '--allow-rebind' }
        & $pythonExe @pythonArgs -B $ciTool @linkArgs
        if ($LASTEXITCODE -ne 0) { throw "Client link refused: $LinkClient. See the status above." }
        Write-Step "OK  Explicit client linked: $LinkClient"
    } else {
        & $pythonExe @pythonArgs -B $ciTool --check --hub $hub
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  ~   Client link is optional. No global files were changed. Choose -LinkClient <id> explicitly."
        } else { Write-Step "OK  Client link check (no global files changed)." }
    }
}

# 3c. Бренд экземпляра: имя продукта и его знак (config/branding.json) ---------------------
# По умолчанию — AI-Hub со знаком aihub. Имя задаётся ключом -Brand, знак — -Mark
# (aihub или свой слаг); незаданное значение сохраняется из прошлого запуска.
$brandFile = Join-Path $hub 'config\branding.json'
$brandDefault = 'AI-Hub'
$markDefault = 'aihub'
$markPattern = '^[a-z0-9-]{1,24}$'
$brandName = ''
$brandMark = ''
if ($Brand) {
    $brandName = ($Brand -replace '[\x00-\x1F<>"'']', '').Trim()
}
if ($Mark) {
    $brandMark = ($Mark -replace '[\x00-\x1F<>"'']', '').Trim().ToLower()
}
if ((-not $brandName -or -not $brandMark) -and (Test-Path -LiteralPath $brandFile)) {
    try {
        $savedBrand = Get-Content -LiteralPath $brandFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not $brandName -and $savedBrand.name) { $brandName = ([string]$savedBrand.name).Trim() }
        if (-not $brandMark -and $savedBrand.mark) { $brandMark = ([string]$savedBrand.mark).Trim().ToLower() }
    } catch {
        if (-not $brandName) { $brandName = '' }
        if (-not $brandMark) { $brandMark = '' }
    }
}
if (-not $brandName) { $brandName = $brandDefault }
if (-not $brandMark -or $brandMark -notmatch $markPattern) { $brandMark = $markDefault }
if ($brandName.Length -gt 40) {
    Write-Host ("  ~   название бренда длиннее 40 символов — оставляем " + $brandDefault)
    $brandName = $brandDefault
}
$brandDir = Split-Path -Parent $brandFile
if (-not (Test-Path -LiteralPath $brandDir)) { New-Item -ItemType Directory -Force -Path $brandDir | Out-Null }
$brandState = [ordered]@{ schema = 1; name = $brandName; mark = $brandMark; updatedAt = (Get-Date).ToString('o') }
if ($Brand -or $Mark -or -not (Test-Path -LiteralPath $brandFile)) {
    $brandState | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $brandFile -Encoding UTF8
}
Write-Step ("OK  Бренд: " + $brandName + ' / знак ' + $brandMark + ' (config/branding.json; изменить: -Brand "Название" -Mark aihub)')

# 4. Необязательный клиент DeepSeek Harness и его плагины --------------------
$profileSrc = Join-Path $hub 'harness\desktop'
$profileDst = Join-Path $dshHome ('profiles\' + $profileName)
$pluginsSrc = Join-Path $hub 'plugins'
$localPlugins = Join-Path $dshHome 'local-plugins'

if ($SkipHarness -and $InstallProfile) { throw "Choose either -SkipHarness or -InstallProfile" }
if ($SkipHarness -or -not $InstallProfile) {
    Write-Step "Harness profile unchanged (optional -InstallProfile)."
} elseif (Test-Path -LiteralPath $dshHome) {
    if (Test-Path -LiteralPath $profileSrc) {
        if (-not (Test-Path -LiteralPath $profileDst)) { New-Item -ItemType Directory -Force -Path $profileDst | Out-Null }
        foreach ($name in @('package.json', 'cordis.yml', 'cordis.patch.yml', 'pnpm-workspace.yaml')) {
            $from = Join-Path $profileSrc $name
            if (-not (Test-Path -LiteralPath $from)) { continue }
            $to = Join-Path $profileDst $name
            if (Test-Path -LiteralPath $to) {
                if ((Get-FileHash -LiteralPath $from).Hash -ne (Get-FileHash -LiteralPath $to).Hash) {
                    Write-Host ("  ~   Сохранён личный файл профиля " + $name + ". Сверьте с " + $from)
                }
                continue
            }
            Copy-Item -LiteralPath $from -Destination $to
        }
        Write-Step ("OK  Профиль Harness проверен: " + $profileDst)
        # Профили DSH на машине: клиентские плагины ставятся в выбранный (-Profile), остальные
        # только показываем — их файлы не перезаписываем (T-0149).
        $otherProfiles = @()
        $profilesDir = Join-Path $dshHome 'profiles'
        if (Test-Path -LiteralPath $profilesDir) {
            $otherProfiles = @(Get-ChildItem -LiteralPath $profilesDir -Directory |
                Where-Object { $_.Name -ne $profileName } | ForEach-Object { $_.Name })
        }
        if ($otherProfiles.Count -gt 0) {
            Write-Host ("  ~   Ещё профили DSH: " + ($otherProfiles -join ', ') +
                ". Клиентские плагины ставятся в " + $profileName + "; другой профиль: -Profile <имя>. Файлы не тронуты.")
        }

        if (Test-Path -LiteralPath $pluginsSrc) {
            if (-not (Test-Path -LiteralPath $localPlugins)) { New-Item -ItemType Directory -Force -Path $localPlugins | Out-Null }
            $retiredPanelPlugins = @('balances-panel', 'attention-panel', 'rightbar-autoshow')
            Get-ChildItem -LiteralPath $pluginsSrc -Directory | Where-Object { $_.Name -notin $retiredPanelPlugins } | ForEach-Object {
                $target = Join-Path $localPlugins $_.Name
                if (-not (Test-Path -LiteralPath $target)) { New-Item -ItemType Directory -Force -Path $target | Out-Null }
                Get-ChildItem -LiteralPath $_.FullName -Force | Where-Object { $_.Name -ne 'node_modules' } | ForEach-Object {
                    if ($_.Name -eq 'cordis.patch.yml' -and
                        (Test-Path -LiteralPath (Join-Path $target $_.Name))) {
                        return
                    }
                    Copy-Item -LiteralPath $_.FullName -Destination $target -Recurse -Force
                }
            }
            Write-Step ("OK  Плагины клиента Harness: " + $localPlugins)
        }

        # Состав профиля: дополняем package.json недостающими записями эталона (T-0230).
        $profileHelper = Join-Path $hub 'tools\harness_profile.py'
        if ($pythonExe -and (Test-Path -LiteralPath $profileHelper)) {
            & $pythonExe @pythonArgs -B $profileHelper merge --profile $profileName
            if ($LASTEXITCODE -ne 0) {
                throw "Harness profile merge failed ($LASTEXITCODE); dependency installation stopped to prevent restoring retired plugins."
            } else {
                Write-Step "OK  Состав профиля сверен с эталоном harness\desktop"
            }
        } else {
            throw "Harness profile merge unavailable; dependency installation stopped. Use an approved Python runtime."
        }

        # Зависимости профиля: pnpm из PATH или из установленного Harness.
        $pnpmCommand = $null
        $pnpmArgs = @()
        $pnpm = Get-Command pnpm -ErrorAction SilentlyContinue
        if ($pnpm) {
            $pnpmCommand = $pnpm.Source
        } else {
            $candidates = @(
                (Join-Path $env:LOCALAPPDATA 'Programs\DeepSeek Harness\resources\runtime\primary-runtime\dependencies'),
                (Join-Path $env:PROGRAMFILES 'DeepSeek Harness\resources\runtime\primary-runtime\dependencies')
            )
            foreach ($root in $candidates) {
                if ($pnpmCommand) { break }
                if (-not (Test-Path -LiteralPath $root)) { continue }
                $pnpmCjs = Get-ChildItem -LiteralPath (Join-Path $root 'pnpm') -Recurse -Filter 'pnpm.cjs' -ErrorAction SilentlyContinue | Select-Object -First 1
                $nodeExe = Get-ChildItem -LiteralPath (Join-Path $root 'node') -Recurse -Filter 'node.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($pnpmCjs -and $nodeExe) {
                    $pnpmCommand = $nodeExe.FullName
                    $pnpmArgs = @($pnpmCjs.FullName, 'install', '--dir', $profileDst)
                }
            }
        }
        if ($pnpmCommand) {
            Write-Step "OK  Установка зависимостей профиля (pnpm)…"
            if ($pnpmArgs.Count -gt 0) {
                & $pnpmCommand @pnpmArgs | Out-Null
            } else {
                & $pnpmCommand 'install' '--dir' $profileDst | Out-Null
            }
            if ($LASTEXITCODE -ne 0) {
                Write-Bad "pnpm install вернул код $LASTEXITCODE — запустите DeepSeek Harness, он доустановит зависимости профиля"
            } else {
                Write-Step "OK  Зависимости профиля установлены"
                if ($pythonExe -and (Test-Path -LiteralPath $profileHelper)) {
                    & $pythonExe @pythonArgs -B $profileHelper verify --profile $profileName
                    if ($LASTEXITCODE -ne 0) {
                        Write-Bad "Профиль не прошёл проверку установки: зависимости, бандлы или node_modules/@local"
                    } else {
                        Write-Step "OK  Профиль содержит зависимости, бандлы и node_modules/@local"
                    }
                }
            }
        } else {
            Write-Host "  ~   pnpm не найден: запустите DeepSeek Harness, он доустановит зависимости профиля"
        }
    } else {
        Write-Bad "В репозитории нет harness\desktop — профиль Harness не установить"
    }
} elseif ($InstallProfile) {
    Write-Bad "Не найден каталог DeepSeek Harness: $dshHome. Установите Harness и повторите -InstallProfile"
} else {
    Write-Host ("  ~   DeepSeek Harness не найден (" + $dshHome + "): профиль Harness пропущен")
}

# 5. Каталог резервных копий --------------------------------------------------
$backupState = Join-Path $hub 'storage\backup-home.json'
if ($BackupRoot) {
    if (-not (Test-Path -LiteralPath $BackupRoot)) { New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null }
    $state = [ordered]@{ root = (Resolve-Path -LiteralPath $BackupRoot).Path; updatedAt = (Get-Date).ToString('o') }
    $state | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $backupState -Encoding UTF8
    Write-Step ("OK  Каталог копий: " + $state.root)
} elseif (Test-Path -LiteralPath $backupState) {
    $saved = Get-Content -LiteralPath $backupState -Raw -Encoding UTF8 | ConvertFrom-Json
    Write-Step ("OK  Каталог копий уже задан: " + $saved.root)
} else {
    $defaultRoot = Join-Path $env:USERPROFILE 'AI-Hub-backups'
    New-Item -ItemType Directory -Force -Path $defaultRoot | Out-Null
    $state = [ordered]@{ root = $defaultRoot; updatedAt = (Get-Date).ToString('o') }
    $state | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $backupState -Encoding UTF8
    Write-Host ("  ~   Каталог копий по умолчанию: " + $defaultRoot + " (изменить: -BackupRoot <путь>)")
}

# 6. Проверка обновлений по расписанию ---------------------------------------
if ($ScheduleVersionCheck) {
    try {
        & (Join-Path $PSScriptRoot 'install-version-check-task.ps1') | Out-Null
        Write-Step 'OK  Задание Планировщика: AI-Hub version check (раз в 6 часов)'
    } catch {
        Write-Bad ("Не удалось создать задание проверки обновлений: " + $_.Exception.Message)
    }
}

# 7. Самопроверка ------------------------------------------------------------
if ($NoDoctor) {
    Write-Step "Самопроверка пропущена (-NoDoctor)"
} elseif ($pythonExe) {
    Write-Host ""
    Write-Host "Самопроверка:"
    $doctorArgs = @('doctor')
    if (-not $InstallProfile) { $doctorArgs += '--core' }
    & $pythonExe @pythonArgs -B (Join-Path $hub 'tools\hub.py') @doctorArgs
    if ($LASTEXITCODE -ne 0) { Write-Bad "doctor вернул код $LASTEXITCODE" }
}

# 8. Итог --------------------------------------------------------------------
Write-Host ""
if ($problems.Count -gt 0) {
    Write-Host ("Готово с замечаниями (" + $problems.Count + "):") -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host ("  - " + $_) }
    exit 1
}
Write-Host "Core ready. Next:"
Write-Host "  1. From the hub root: python -B integrations/web-panel/server.py --root . --port 8765"
Write-Host "     Open http://127.0.0.1:8765/ (local only)."
Write-Host "  2. Optional: choose one AI client, then use -LinkClient <id> if global binding is wanted."
Write-Host "  3. Optional: configure your chosen paid API in .env; no API key needed for Core."
Write-Host "  4. Optional Office: integrations/habblaud/README-united.md (Node.js and npm)."
Write-Host "  5. Backup: powershell -File scripts/backup-home.ps1"
exit 0

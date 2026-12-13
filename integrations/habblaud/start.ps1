param([ValidateRange(1024, 65535)][int]$Port = 4949)

$ErrorActionPreference = 'Stop'
# .Path у UNC-пути отдаёт «Microsoft.PowerShell.Core\FileSystem::…», и Node такой путь не открывает (T-0147).
# ProviderPath — обычный UNC: \\<server>\api\AI-Hub.
$hub = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).ProviderPath)
$app = Join-Path $PSScriptRoot 'app'
$server = Join-Path $app 'dist/server/index.js'
$data = Join-Path $hub 'storage/habblaud-home'
if (-not (Test-Path -LiteralPath $server -PathType Leaf)) {
    throw 'Сборка Habblaud отсутствует в app/dist. Выполните npm ci и npm run build в app.'
}
$node = (Get-Command node.exe -ErrorAction Stop).Source

# Повторный запуск не нужен и опасен: второй сервер упрётся в занятый порт.
try {
    $health = Invoke-WebRequest -Uri 'http://127.0.0.1:4949/api/health' -UseBasicParsing -TimeoutSec 2
    if ($health.StatusCode -eq 200) {
        Write-Output '[habblaud] уже работает на 127.0.0.1:4949 — повторный запуск не нужен.'
        exit 0
    }
} catch {
    # сервер не отвечает: это и есть повод запускать
}
$settings = @{
    # По умолчанию офис слушает только локальный адрес. HABBLAUD_BIND_HOST=0.0.0.0
    # нужен, когда офис показывают через прокси во внутренней сети (T-0147); в этом режиме
    # приложение само отключает терминал, сообщения и разрешения.
    HOST = if ($env:HABBLAUD_BIND_HOST) { $env:HABBLAUD_BIND_HOST } else { '127.0.0.1' }
    # Адрес доверенного прокси (по умолчанию локальный): ему разрешено читать снимок и
    # карточки AI-Hub, расходы и действия остаются только локальными (T-0147).
    TRUST_PROXIES = if ($env:HABBLAUD_TRUST_PROXIES) { $env:HABBLAUD_TRUST_PROXIES } else { '127.0.0.1' }
    PORT = [string]$Port
    DATA_DIR = $data
    AI_HUB = $hub
    # Локальный запуск показывает отчёт собственного backup.py.
    # У развёртывания через сетевой адрес сохраняется схема публикации.
    BACKUP_MODE = if ($env:HABBLAUD_BACKUP_MODE) { $env:HABBLAUD_BACKUP_MODE }
        elseif (-not $env:HABBLAUD_BIND_HOST -or $env:HABBLAUD_BIND_HOST -in @('127.0.0.1', 'localhost', '::1')) { 'local' }
        else { 'published' }
    LANG = 'ru'
    CLAUDE = '0'
    # Источники сессий: в шапке офиса видны лимиты аккаунтов и остатки API.
    CODEX = '1'
    DSH = '1'
    ZCODE = '1'
    CODEX_DIRS = (Join-Path $env:USERPROFILE '.codex')
    ZCODE_HOME = (Join-Path $env:USERPROFILE '.zcode\cli')
    API_COSTS = '1'
    UPDATE_CHECK = '0'
    WORLD = '0'
    TIMELINE = '0'
    TERMINAL = '0'
    MENSAGENS = '0'
    PTY = '0'
    DEMO = '0'
}
foreach ($key in $settings.Keys) {
    [Environment]::SetEnvironmentVariable("HABBLAUD_$key", $settings[$key], 'Process')
}
$env:HABBLAUD_OFFICE_EVENTS = Join-Path $hub 'storage/office-events'

# VPN и регион OpenAI (T-0152). Клиент Happ слушает локальный HTTP-прокси 127.0.0.1:10809
# и разводит трафик по доменам: openai.com идёт через VPS (Казахстан), остальное — напрямую.
# Прокси не TUN, поэтому его видят только те процессы, что сами ходят через 10809, а Node 24
# не читает HTTP(S)_PROXY без NODE_USE_ENV_PROXY=1. Напрямую OpenAI отвечает 403
# unsupported_country_region_territory с российского адреса; через прокси регион проходит.
# Проверено 08.12.2026: прямой fetch → 403, fetch с этими переменными → 401 (нужен ключ).
# Без запущенного Happ офис работает напрямую, и карточка OpenAI честно показывает причину.
function Test-LocalPort([int]$Port) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $task = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $task.AsyncWaitHandle.WaitOne(300)) { return $false }
        $client.EndConnect($task)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}
if (Test-LocalPort 10809) {
    $proxyOn = $true
    $env:NODE_USE_ENV_PROXY = '1'
    $env:HTTPS_PROXY = 'http://127.0.0.1:10809'
    $env:HTTP_PROXY = 'http://127.0.0.1:10809'
    # Локальные адреса и общая папка хаба не должны идти через VPN.
    $env:NO_PROXY = '127.0.0.1,localhost,::1'
    $env:no_proxy = $env:NO_PROXY
    Write-Output '[habblaud] VPN-прокси 127.0.0.1:10809 включён для запросов офиса (OpenAI — через регион VPS)'
} else {
    $proxyOn = $false
    Remove-Item Env:NODE_USE_ENV_PROXY -ErrorAction SilentlyContinue
    Write-Output '[habblaud] Happ не слушает 127.0.0.1:10809 — офис идёт напрямую; OpenAI откажет по региону'
}

# Метка для сторожа: офис, поднятый до включения Happ, работает напрямую. Сторож
# увидит proxy=false и включённый 10809 и перезапустит офис (scripts/habblaud-guard.py).
$netState = Join-Path $hub 'storage/habblaud-home/office-net.json'
$netJson = ConvertTo-Json -Compress -InputObject @{
    proxy = $proxyOn
    proxyUrl = 'http://127.0.0.1:10809'
    checkedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
}
[IO.File]::WriteAllText($netState, $netJson + "`n", (New-Object Text.UTF8Encoding($false)))

Push-Location -LiteralPath $app
try {
    & $node $server
    exit $LASTEXITCODE
} finally {
    Pop-Location
}

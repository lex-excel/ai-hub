# Опциональные компоненты — устанавливаются ТОЛЬКО по вашему выбору.
# Использование: powershell -ExecutionPolicy Bypass -File scripts\install-optional.ps1
$ErrorActionPreference = "Continue"
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Warning "winget не найден — установите компоненты вручную с официальных сайтов."
    exit 1
}

Write-Host "Доступно к установке:"
Write-Host "  1) Obsidian — GUI-интерфейс базы знаний (obsidian.md)"
$choice = Read-Host "Что установить? (1 / enter — ничего)"

if ($choice -eq "1") {
    winget install -e --id Obsidian.Obsidian
    Write-Host "Obsidian установлен. Откройте в нём папку хаба как 'Open folder as vault'."
}

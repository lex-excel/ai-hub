# AI Hub backup: git bundle with full history into backups/ (dir outside Git).
# ASCII-only per project rule (facts/win-scripts-ascii-only): PowerShell 5.1
# reads UTF-8 .ps1 without BOM as ANSI and garbles Cyrillic strings.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\backup.ps1
$ErrorActionPreference = "Stop"
$hub = (Split-Path -Parent $PSScriptRoot)
$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
New-Item -ItemType Directory -Force -Path "$hub\backups" | Out-Null
$dest = "$hub\backups\ai-hub-$stamp.bundle"
git -C $hub bundle create $dest --all
if (Test-Path $dest) {
    Write-Host "  OK  Bundle created: $dest"
    Write-Host "Restore: git clone $dest AI-Hub-restored"
    Write-Host "NOTE: bundle does NOT contain .env and storage\ (outside Git). Copy them"
    Write-Host "between machines manually, trusted contour only (docs\SECURITY.md)."
} else { Write-Warning "Backup was NOT created." }

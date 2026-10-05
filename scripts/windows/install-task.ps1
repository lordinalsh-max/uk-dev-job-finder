<#
.SYNOPSIS
    Run Job Finder in the background from Windows startup, restarting it if it stops.

.DESCRIPTION
    Builds the frontend, then registers a Task Scheduler task "JobFinder" that runs
    `jobfinder serve` (API + UI + scheduler) on http://localhost:<Port>. It starts at boot
    and at logon, runs without a window (S4U: no stored password), restarts every minute
    if it exits, and never times out. Logs: backend\logs\jobfinder.log.

    Run from an elevated (administrator) PowerShell:
        powershell -ExecutionPolicy Bypass -File scripts\windows\install-task.ps1
#>
param(
    [int]$Port = 8080,
    [string]$TaskName = "JobFinder"
)
$ErrorActionPreference = "Stop"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    throw "Run this from an administrator PowerShell (a startup task needs it)."
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$backend = Join-Path $repo "backend"
$frontend = Join-Path $repo "frontend"
$jobfinder = Join-Path $backend ".venv\Scripts\jobfinder.exe"

Write-Host "Installing backend dependencies..."
Push-Location $backend
try { uv sync; if ($LASTEXITCODE -ne 0) { throw "uv sync failed" } } finally { Pop-Location }
if (-not (Test-Path $jobfinder)) { throw "$jobfinder not found after uv sync" }

Write-Host "Building the frontend..."
pnpm.cmd --dir $frontend install --frozen-lockfile
if ($LASTEXITCODE -ne 0) { throw "pnpm install failed" }
pnpm.cmd --dir $frontend build
if ($LASTEXITCODE -ne 0) { throw "pnpm build failed" }

$action = New-ScheduledTaskAction -Execute $jobfinder -Argument "serve --port $Port" -WorkingDirectory $backend
$triggers = @(
    (New-ScheduledTaskTrigger -AtStartup),
    (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME")
)
# S4U: runs whether or not you're logged on, with no window and no stored password.
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Principal $principal `
    -Settings $settings -Force `
    -Description "Job Finder: API, UI and twice-daily job fetches on http://localhost:$Port" | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Host ""
Write-Host "Installed. Job Finder is starting on http://localhost:$Port"
Write-Host "Log: $(Join-Path $backend 'logs\jobfinder.log')"
Write-Host "Set APP_URL=http://localhost:$Port in .env so notification links open it."

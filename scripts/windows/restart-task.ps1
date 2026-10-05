<#
.SYNOPSIS
    Apply updates (after `git pull` or editing .env) and restart the background Job Finder.

.DESCRIPTION
    Syncs backend dependencies, rebuilds the frontend, then stops and starts the task.
    Database migrations run automatically when `jobfinder serve` starts.

    Run from an elevated (administrator) PowerShell:
        powershell -ExecutionPolicy Bypass -File scripts\windows\restart-task.ps1 [-SkipBuild]
#>
param(
    [switch]$SkipBuild,
    [string]$TaskName = "JobFinder"
)
$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$backend = Join-Path $repo "backend"
$frontend = Join-Path $repo "frontend"

Get-ScheduledTask -TaskName $TaskName | Out-Null  # fails clearly if not installed

if (-not $SkipBuild) {
    Push-Location $backend
    try { uv sync; if ($LASTEXITCODE -ne 0) { throw "uv sync failed" } } finally { Pop-Location }
    pnpm.cmd --dir $frontend install --frozen-lockfile
    if ($LASTEXITCODE -ne 0) { throw "pnpm install failed" }
    pnpm.cmd --dir $frontend build
    if ($LASTEXITCODE -ne 0) { throw "pnpm build failed" }
}

Stop-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host "Restarted $TaskName (state: $((Get-ScheduledTask -TaskName $TaskName).State), last result: $($info.LastTaskResult))"

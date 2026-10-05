<#
.SYNOPSIS
    Stop the background Job Finder and remove its startup task. Data, backups and logs stay.

    Run from an elevated (administrator) PowerShell:
        powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall-task.ps1
#>
param([string]$TaskName = "JobFinder")
$ErrorActionPreference = "Stop"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed $TaskName."
} else {
    Write-Host "$TaskName is not installed."
}

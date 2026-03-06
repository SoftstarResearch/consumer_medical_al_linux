#Requires -Version 5.1
<#
.SYNOPSIS
    Consumer Medical AI — Windows Service Manager
.DESCRIPTION
    Manage the running Consumer Medical AI services:
      Start-Services   : Launch API + Ollama
      Stop-Services    : Kill all running processes
      Status           : Show current service status
      Restart-Services : Stop then Start
      Open-UI          : Open browser to the web UI
.EXAMPLE
    .\Manage-Services.ps1 -Action Status
    .\Manage-Services.ps1 -Action Stop
    .\Manage-Services.ps1 -Action Restart
#>

param(
    [ValidateSet("Start","Stop","Restart","Status","Open-UI")]
    [string]$Action = "Status",
    [string]$Port   = "8000"
)

$ROOT = $PSScriptRoot

function Write-OK   { param($m) Write-Host "  [OK] $m" -ForegroundColor Green }
function Write-Warn { param($m) Write-Host "  [!!] $m" -ForegroundColor Yellow }
function Write-Info { param($m) Write-Host "       $m" -ForegroundColor Gray }

function Get-APIStatus {
    try {
        $r = Invoke-RestMethod "http://localhost:$Port/api/health" -TimeoutSec 3
        return $r
    } catch { return $null }
}

function Get-OllamaStatus {
    try {
        $r = Invoke-RestMethod "http://localhost:11434/api/tags" -TimeoutSec 3
        return $true
    } catch { return $false }
}

switch ($Action) {

    "Status" {
        Write-Host "`nConsumer Medical AI — Service Status`n" -ForegroundColor Cyan

        $api = Get-APIStatus
        if ($api) {
            Write-OK "API Server     : http://localhost:$Port  (v$($api.version), $($api.status))"
            Write-OK "Database       : $(if($api.db_ok){'Connected'}else{'ERROR'})"
            $ollamaStatus = if($api.ollama_ok){'Running'}else{'Not detected'}
            if ($api.ollama_ok) { Write-OK "Ollama LLM     : $ollamaStatus" }
            else { Write-Warn "Ollama LLM     : $ollamaStatus (start with: ollama serve)" }
        } else {
            Write-Warn "API Server     : Not running (start with .\Install-And-Run.ps1)"
        }

        # Check uvicorn processes
        $procs = Get-Process -Name "python","uvicorn" -ErrorAction SilentlyContinue
        if ($procs) {
            Write-Info "Running Python/Uvicorn processes: $($procs.Count)"
        }
    }

    "Stop" {
        Write-Host "`nStopping Consumer Medical AI services..." -ForegroundColor Yellow

        # Kill uvicorn (API server)
        $uvicorn = Get-Process -Name "python" -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowTitle -like "*uvicorn*" -or $_.CommandLine -like "*uvicorn*" }
        if ($uvicorn) {
            $uvicorn | Stop-Process -Force
            Write-OK "API server stopped"
        } else {
            Write-Info "API server was not running"
        }
        Write-Info "Ollama server left running (shared resource)"
        Write-OK "Services stopped"
    }

    "Start" {
        & "$ROOT\Install-And-Run.ps1" -LaunchOnly -Port $Port
    }

    "Restart" {
        Write-Host "`nRestarting Consumer Medical AI services..." -ForegroundColor Cyan
        & "$PSCommandPath" -Action Stop -Port $Port
        Start-Sleep -Seconds 2
        & "$PSCommandPath" -Action Start -Port $Port
    }

    "Open-UI" {
        $url = "http://localhost:$Port/ui"
        Write-Info "Opening $url"
        Start-Process $url
    }
}

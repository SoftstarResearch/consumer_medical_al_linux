#Requires -Version 5.1
<#
.SYNOPSIS
    Consumer Medical AI — Windows Bootstrap Installer & Launcher
.DESCRIPTION
    One-click installer that:
      1. Checks / installs Python 3.11+, Tesseract OCR, Git, and Ollama
      2. Creates a Python virtual environment
      3. Installs all pip dependencies
      4. Pulls the Mistral-7B model via Ollama
      5. Initialises the SQLite database
      6. Launches the FastAPI backend + opens the browser UI
.NOTES
    Run as Administrator for system-wide installs.
    Re-running is safe — all steps are idempotent.
    Contact: Softstar-Siletz@outlook.com
#>

[CmdletBinding()]
param(
    [switch]$InstallOnly,     # Install dependencies but do not launch
    [switch]$LaunchOnly,      # Skip install checks, launch immediately
    [switch]$ResetDB,         # Wipe and re-initialise the database
    [switch]$UseCPU,          # Force CPU-only mode (no GPU required)
    [string]$Port = "8000",   # API server port
    [string]$Model = "phi3"   # Ollama model name — phi3 is fastest on CPU
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ── Colours ───────────────────────────────────────────────────────────────
function Write-Step   { param($msg) Write-Host "`n[STEP] $msg" -ForegroundColor Cyan }
function Write-OK     { param($msg) Write-Host "  [OK] $msg"   -ForegroundColor Green }
function Write-Warn   { param($msg) Write-Host "  [!!] $msg"   -ForegroundColor Yellow }
function Write-Err    { param($msg) Write-Host " [ERR] $msg"   -ForegroundColor Red }
function Write-Info   { param($msg) Write-Host "       $msg"   -ForegroundColor Gray }

$BANNER = @"

  ╔══════════════════════════════════════════════════════════════╗
  ║        CONSUMER MEDICAL AI  —  Windows Installer            ║
  ║   Open-Source Patient Billing Intelligence Platform          ║
  ║   Contact: Softstar-Siletz@outlook.com                       ║
  ╚══════════════════════════════════════════════════════════════╝

"@
Write-Host $BANNER -ForegroundColor Blue

$ROOT     = $PSScriptRoot
$VENV     = Join-Path $ROOT ".venv"
$PYTHON   = Join-Path $VENV "Scripts\python.exe"
$PIP      = Join-Path $VENV "Scripts\pip.exe"
$UVICORN  = Join-Path $VENV "Scripts\uvicorn.exe"
$DB_PATH  = Join-Path $ROOT "data\medical_ai.db"
$LOG_DIR  = Join-Path $ROOT "logs"

# ── Helper: run a command and throw on failure ─────────────────────────────
function Invoke-Cmd {
    param([string]$Cmd, [string[]]$Args, [string]$Desc = "")
    Write-Info "Running: $Cmd $($Args -join ' ')"
    $result = & $Cmd @Args 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Err "Failed: $Desc`n$result"
        throw "Command failed: $Cmd"
    }
    return $result
}

# ── Helper: check if a command exists ─────────────────────────────────────
function Test-Command { param($Name) return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

# ── Helper: winget install wrapper ────────────────────────────────────────
function Install-WithWinget {
    param([string]$Id, [string]$Name)
    if (-not (Test-Command "winget")) {
        Write-Warn "winget not available. Please install $Name manually."
        return $false
    }
    Write-Info "Installing $Name via winget..."
    winget install --id $Id --silent --accept-package-agreements --accept-source-agreements
    return $true
}

# ═══════════════════════════════════════════════════════════════════════════
#  STEP 1 — PYTHON
# ═══════════════════════════════════════════════════════════════════════════
if (-not $LaunchOnly) {
    Write-Step "Checking Python 3.11+"

    $pyCmd = $null
    foreach ($candidate in @("python", "python3", "py")) {
        if (Test-Command $candidate) {
            $ver = & $candidate --version 2>&1
            if ($ver -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 11) {
                $pyCmd = $candidate
                Write-OK "Found: $ver"
                break
            }
        }
    }

    if (-not $pyCmd) {
        Write-Warn "Python 3.11+ not found. Attempting install via winget..."
        Install-WithWinget "Python.Python.3.11" "Python 3.11"
        $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH","Machine") + ";" +
                    [System.Environment]::GetEnvironmentVariable("PATH","User")
        $pyCmd = "python"
        Write-OK "Python installed. You may need to restart this script."
    }

    # ── Virtual environment ───────────────────────────────────────────────
    Write-Step "Setting up virtual environment"
    if (-not (Test-Path $VENV)) {
        Invoke-Cmd $pyCmd @("-m","venv",$VENV) "Create venv"
        Write-OK "Virtual environment created at $VENV"
    } else {
        Write-OK "Virtual environment already exists"
    }

    # ── pip dependencies ──────────────────────────────────────────────────
    Write-Step "Installing Python dependencies"
    Write-Info "Upgrading pip (verbose)..."
    & $PIP install --upgrade pip --no-color --progress-bar on --verbose 2>&1 | ForEach-Object { Write-Host "         $_" -ForegroundColor Gray }
    Write-OK "pip upgraded"
    Write-Info ""

    $REQUIREMENTS = Join-Path $ROOT "requirements.txt"
    if (Test-Path $REQUIREMENTS) {
        Write-Info "Installing from requirements.txt (verbose output follows)..."
        & $PIP install -r $REQUIREMENTS --no-color --progress-bar on --verbose 2>&1 | ForEach-Object { Write-Host "         $_" -ForegroundColor Gray }
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
        Write-OK "All Python packages installed"
    } else {
        Write-Warn "requirements.txt not found — installing core packages directly"
        $pkgs = @(
            "fastapi>=0.110.0",
            "uvicorn[standard]>=0.29.0",
            "sqlalchemy>=2.0.0",
            "alembic>=1.13.0",
            "pydantic>=2.6.0",
            "pydantic-settings>=2.2.0",
            "python-multipart>=0.0.9",
            "aiofiles>=23.2.0",
            "httpx>=0.27.0",
            "pytesseract>=0.3.10",
            "Pillow>=10.3.0",
            "pdf2image>=1.17.0",
            "pdfplumber>=0.11.0",
            "python-docx>=1.1.0",
            "reportlab>=4.1.0",
            "jinja2>=3.1.0",
            "scikit-learn>=1.4.0",
            "numpy>=1.26.0",
            "pandas>=2.2.0",
            "requests>=2.31.0",
            "python-jose[cryptography]>=3.3.0",
            "bcrypt>=4.0.0",
            "rich>=13.7.0",
            "click>=8.1.0",
            "python-dotenv>=1.0.0",
            "chromadb>=0.5.0",
            "sentence-transformers>=2.7.0",
            "langchain>=0.2.0",
            "langchain-community>=0.2.0",
            "ollama>=0.2.0"
        )
        & $PIP install --no-color --progress-bar on --verbose @pkgs 2>&1 | ForEach-Object { Write-Host "         $_" -ForegroundColor Gray }
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
        Write-OK "Core packages installed"
    }

    Write-Step "Verifying Python package installation"
    $verifyPkgs = @("fastapi","uvicorn","sqlalchemy","pydantic","pytesseract","reportlab","ollama")
    $failCount = 0
    foreach ($pkg in $verifyPkgs) {
        $verResult = & $PYTHON -c "import $pkg; v=getattr($pkg,'__version__','installed'); print(f'$pkg=={v}')" 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-OK $verResult
        } else {
            Write-Warn "$pkg — MISSING (may have failed to install)"
            $failCount++
        }
    }
    if ($failCount -gt 0) {
        Write-Warn "$failCount package(s) missing — check output above and re-run"
    } else {
        Write-OK "All required packages verified"
    }

    # ── Tesseract OCR ─────────────────────────────────────────────────────
    Write-Step "Checking Tesseract OCR"
    if (-not (Test-Command "tesseract")) {
        Write-Warn "Tesseract not found. Installing via winget..."
        Install-WithWinget "UB-Mannheim.TesseractOCR" "Tesseract OCR"
        # Add to PATH
        $tessPath = "C:\Program Files\Tesseract-OCR"
        if (Test-Path $tessPath) {
            $env:PATH += ";$tessPath"
            [System.Environment]::SetEnvironmentVariable(
                "PATH",
                [System.Environment]::GetEnvironmentVariable("PATH","User") + ";$tessPath",
                "User"
            )
            Write-OK "Tesseract installed at $tessPath"
        }
    } else {
        $tessVer = tesseract --version 2>&1 | Select-Object -First 1
        Write-OK "Tesseract found: $tessVer"
    }

    # ── Ollama (local LLM) ────────────────────────────────────────────────
    Write-Step "Checking Ollama (local LLM runtime)"
    if (-not (Test-Command "ollama")) {
        Write-Warn "Ollama not found. Installing..."
        $ollamaInstaller = Join-Path $env:TEMP "OllamaSetup.exe"
        Write-Info "Downloading Ollama installer..."
        Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" `
                          -OutFile $ollamaInstaller -UseBasicParsing
        Start-Process -FilePath $ollamaInstaller -ArgumentList "/S" -Wait
        $env:PATH += ";$env:LOCALAPPDATA\Programs\Ollama"
        Write-OK "Ollama installed"
    } else {
        Write-OK "Ollama already installed"
    }

    # Pull model if not present
    Write-Info "Checking for model: $Model"
    $models = & ollama list 2>&1
    if ($models -notmatch $Model) {
        Write-Info "Pulling $Model model (this may take several minutes on first run)..."
        & ollama pull $Model
        Write-OK "Model '$Model' ready"
    } else {
        Write-OK "Model '$Model' already available"
    }

    # ── Poppler (PDF rendering) ───────────────────────────────────────────
    Write-Step "Checking Poppler (PDF to image)"
    $popplerPath = Join-Path $ROOT "tools\poppler\bin"
    if (-not (Test-Path (Join-Path $popplerPath "pdftoppm.exe"))) {
        Write-Warn "Poppler not found. Downloading pre-built Windows binaries..."
        $popplerZip = Join-Path $env:TEMP "poppler-windows.zip"
        $popplerUrl = "https://github.com/oschwartz10612/poppler-windows/releases/download/v24.02.0-0/Release-24.02.0-0.zip"
        try {
            Invoke-WebRequest -Uri $popplerUrl -OutFile $popplerZip -UseBasicParsing
            $toolsDir = Join-Path $ROOT "tools"
            New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
            Expand-Archive -Path $popplerZip -DestinationPath $toolsDir -Force
            # Rename extracted folder
            $extracted = Get-ChildItem $toolsDir -Directory | Where-Object { $_.Name -like "poppler*" } | Select-Object -First 1
            if ($extracted -and $extracted.FullName -ne (Join-Path $toolsDir "poppler")) {
                Rename-Item $extracted.FullName "poppler"
            }
            Write-OK "Poppler installed to $popplerPath"
        } catch {
            Write-Warn "Could not auto-install Poppler. PDF page rendering will be limited."
        }
    } else {
        Write-OK "Poppler already present"
    }
}

# ═══════════════════════════════════════════════════════════════════════════
#  STEP 2 — DATABASE INITIALISATION
# ═══════════════════════════════════════════════════════════════════════════
Write-Step "Initialising database"
$dataDir = Join-Path $ROOT "data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
New-Item -ItemType Directory -Force -Path $LOG_DIR | Out-Null

if ($ResetDB -and (Test-Path $DB_PATH)) {
    Remove-Item $DB_PATH -Force
    Write-Warn "Database reset — all previous data deleted"
}

if (-not (Test-Path $DB_PATH)) {
    Write-Info "Running database initialisation script..."
    Push-Location $ROOT
    Invoke-Cmd $PYTHON @("scripts\init_db.py") "Init DB"
    Pop-Location
    Write-OK "Database initialised at $DB_PATH"
} else {
    Write-OK "Database already exists"
}

# ═══════════════════════════════════════════════════════════════════════════
#  STEP 3 — LAUNCH SERVICES
# ═══════════════════════════════════════════════════════════════════════════
if (-not $InstallOnly) {
    Write-Step "Launching Consumer Medical AI Platform"

    # Start Ollama server in background if not running
    $ollamaRunning = $false
    try {
        $resp = Invoke-RestMethod "http://localhost:11434/api/tags" -TimeoutSec 2
        $ollamaRunning = $true
        Write-OK "Ollama server already running"
    } catch {
        Write-Info "Starting Ollama server (CPU-only mode)..."
        # Set CPU-only environment variables before starting Ollama
        $env:OLLAMA_NUM_GPU = "0"
        $env:OLLAMA_NUM_THREAD = [System.Environment]::ProcessorCount.ToString()
        Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 3
        Write-OK "Ollama server started (CPU-only, $([System.Environment]::ProcessorCount) threads)"
    }

    # Start FastAPI in a new window
    Write-Info "Starting API server on port $Port..."
    $apiCmd = "`"$UVICORN`" consumer_medical_ai.api.main:app --host 0.0.0.0 --port $Port --reload"
    Start-Process "powershell" -ArgumentList "-NoExit -Command Set-Location '$ROOT'; $apiCmd" `
                  -WorkingDirectory $ROOT

    # Wait for API to be ready
    $maxWait = 30
    $waited  = 0
    Write-Info "Waiting for API to be ready..."
    while ($waited -lt $maxWait) {
        Start-Sleep -Seconds 1
        $waited++
        try {
            $health = Invoke-RestMethod "http://localhost:$Port/health" -TimeoutSec 2
            Write-OK "API server ready: $($health.status)"
            break
        } catch { }
    }

    # Open browser
    $uiUrl = "http://localhost:$Port/ui"
    Write-Info "Opening browser at $uiUrl ..."
    Start-Process $uiUrl

    Write-Host "`n" -NoNewline
    Write-Host "  ╔══════════════════════════════════════════════════════════╗" -ForegroundColor Green
    Write-Host "  ║  Consumer Medical AI is running!                         ║" -ForegroundColor Green
    Write-Host "  ║                                                          ║" -ForegroundColor Green
    Write-Host "  ║  Web UI  : http://localhost:$Port/ui                      ║" -ForegroundColor Green
    Write-Host "  ║  API     : http://localhost:$Port                         ║" -ForegroundColor Green
    Write-Host "  ║  API Docs: http://localhost:$Port/docs                    ║" -ForegroundColor Green
    Write-Host "  ║                                                          ║" -ForegroundColor Green
    Write-Host "  ║  Press Ctrl+C in the API window to stop the server.      ║" -ForegroundColor Green
    Write-Host "  ╚══════════════════════════════════════════════════════════╝" -ForegroundColor Green
}

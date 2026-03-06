#!/usr/bin/env bash
# =============================================================================
#  Consumer Medical AI — Linux Installer & Launcher  (CPU-only build)
#
#  Designed for machines with NO GPU. All inference runs on CPU via Ollama.
#  Sentence-transformers embeddings use CPU-only PyTorch (much smaller download).
#
#  Usage:
#    ./install-and-run.sh                  Install everything + launch
#    ./install-and-run.sh --install-only   Install deps, do not launch
#    ./install-and-run.sh --launch-only    Skip install, launch immediately
#    ./install-and-run.sh --reset-db       Wipe and reinitialise the database
#    ./install-and-run.sh --port 9000      Custom API port  (default: 8000)
#    ./install-and-run.sh --model phi3     Ollama model     (default: phi3)
#    ./install-and-run.sh --skip-rag       Skip RAG/embeddings (fastest install)
#
#  Recommended models for CPU (ranked by speed vs quality on CPU):
#    phi3          ~2.3 GB  — fast on CPU, good quality   (DEFAULT)
#    tinyllama     ~0.6 GB  — very fast, basic quality
#    mistral       ~4.1 GB  — best quality, slow on CPU
#    llama3.2      ~2.0 GB  — good balance
# =============================================================================

set -euo pipefail

# ── Defaults ──────────────────────────────────────────────────────────────
PORT=8000
MODEL="phi3"          # phi3 is the best CPU default (fast + capable)
INSTALL_ONLY=false
LAUNCH_ONLY=false
RESET_DB=false
SKIP_RAG=false

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
PYTHON="$VENV/bin/python"
PIP="$VENV/bin/pip"
UVICORN="$VENV/bin/uvicorn"
LOG_DIR="$SCRIPT_DIR/logs"

# ── Argument parsing ───────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-only) INSTALL_ONLY=true ;;
    --launch-only)  LAUNCH_ONLY=true  ;;
    --reset-db)     RESET_DB=true     ;;
    --skip-rag)     SKIP_RAG=true     ;;
    --port)         PORT="$2";  shift ;;
    --model)        MODEL="$2"; shift ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
  shift
done

# ── Colour helpers ─────────────────────────────────────────────────────────
BOLD='\033[1m'; CYAN='\033[0;36m'; GREEN='\033[0;32m'
YELLOW='\033[0;33m'; RED='\033[0;31m'; GRAY='\033[0;37m'; NC='\033[0m'

step() { echo -e "\n${CYAN}${BOLD}[STEP]${NC} $*"; }
ok()   { echo -e "  ${GREEN}[OK]${NC}  $*"; }
warn() { echo -e "  ${YELLOW}[!!]${NC}  $*"; }
info() { echo -e "       ${GRAY}$*${NC}"; }
die()  { echo -e "\n  ${RED}[ERR]${NC} $*\n"; exit 1; }

# ── pip group installer — maximum verbosity, retries ──────────────────────
pip_group() {
  local label="$1"; shift
  echo ""
  echo -e "       ${CYAN}▶ ${label}${NC}"
  echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  local attempt=1
  while [[ $attempt -le 3 ]]; do
    if "$PIP" install \
        --no-color \
        --progress-bar on \
        --timeout 180 \
        --retries 5 \
        --verbose \
        "$@" 2>&1 \
        | sed 's/^/         /'; then
      echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
      ok "${label}"
      return 0
    fi
    warn "Attempt ${attempt}/3 failed — retrying in 5s..."
    sleep 5
    attempt=$((attempt + 1))
  done
  echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  return 1
}

echo ""
echo -e "${CYAN}${BOLD}"
cat << 'EOF'
  ╔══════════════════════════════════════════════════════════════╗
  ║    CONSUMER MEDICAL AI  —  Linux Installer (CPU-only)        ║
  ║    Open-Source Patient Billing Intelligence Platform         ║
  ║    Contact: Softstar-Siletz@outlook.com                      ║
  ╚══════════════════════════════════════════════════════════════╝
EOF
echo -e "${NC}"
info "Mode: CPU-only (no GPU required)"
info "Model: ${MODEL}"
echo ""

# ── Detect distro ──────────────────────────────────────────────────────────
detect_distro() {
  if   command -v apt-get &>/dev/null; then echo "debian"
  elif command -v dnf     &>/dev/null; then echo "fedora"
  elif command -v yum     &>/dev/null; then echo "rhel"
  elif command -v pacman  &>/dev/null; then echo "arch"
  elif command -v zypper  &>/dev/null; then echo "suse"
  else echo "unknown"; fi
}
DISTRO=$(detect_distro)
info "Detected package manager: ${DISTRO}"

sys_install() {
  case "$DISTRO" in
    debian) sudo apt-get install -y "$@" 2>&1 | sed 's/^/         /' ;;
    fedora) sudo dnf install -y "$@" 2>&1 | sed 's/^/         /' ;;
    rhel)   sudo yum install -y "$@" 2>&1 | sed 's/^/         /' ;;
    arch)   sudo pacman -S --noconfirm "$@" 2>&1 | sed 's/^/         /' ;;
    suse)   sudo zypper install -y "$@" 2>&1 | sed 's/^/         /' ;;
    *)      warn "Unknown distro — please install manually: $*"; return 1 ;;
  esac
}

# =============================================================================
if [[ "$LAUNCH_ONLY" == false ]]; then
# =============================================================================

  # ── Python 3.11+ ────────────────────────────────────────────────────────
  step "Checking Python 3.11+"
  PYTHON_BIN=""
  for candidate in python3.12 python3.11 python3 python; do
    if command -v "$candidate" &>/dev/null; then
      MINOR=$("$candidate" -c "import sys; print(sys.version_info.minor)" 2>/dev/null || echo 0)
      MAJOR=$("$candidate" -c "import sys; print(sys.version_info.major)" 2>/dev/null || echo 0)
      if [[ "$MAJOR" -eq 3 && "$MINOR" -ge 11 ]]; then
        PYTHON_BIN="$candidate"
        ok "Found: $("$candidate" --version) at $(command -v "$candidate")"
        break
      fi
    fi
  done

  if [[ -z "$PYTHON_BIN" ]]; then
    warn "Python 3.11+ not found — installing..."
    case "$DISTRO" in
      debian) sudo apt-get update -q; sys_install python3.11 python3.11-venv python3.11-dev python3-pip ;;
      fedora) sys_install python3.11 python3.11-devel ;;
      arch)   sys_install python ;;
      *) die "Install Python 3.11+ manually, then re-run." ;;
    esac
    PYTHON_BIN=python3.11
    ok "Installed: $($PYTHON_BIN --version)"
  fi

  # ── System packages ──────────────────────────────────────────────────────
  step "Installing system packages"
  info "Updating package index..."
  sudo apt-get update 2>&1 | grep -E "^(Get|Hit|Ign|Err|Reading|Building)" | sed 's/^/         /' || true
  case "$DISTRO" in
    debian)
      sys_install \
        tesseract-ocr tesseract-ocr-eng \
        poppler-utils \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b \
        libffi-dev libjpeg-dev libpng-dev \
        python3-venv \
        curl wget git
      ;;
    fedora|rhel)
      sys_install \
        tesseract tesseract-langpack-eng \
        poppler-utils pango harfbuzz libffi-devel \
        python3-venv curl wget git
      ;;
    arch)
      sys_install tesseract tesseract-data-eng poppler pango python curl git
      ;;
  esac
  ok "System packages installed"
  command -v tesseract &>/dev/null \
    && ok "Tesseract: $(tesseract --version 2>&1 | head -1)" \
    || warn "Tesseract not in PATH — OCR will use pdfplumber fallback"
  command -v pdftoppm &>/dev/null \
    && ok "Poppler:   $(pdftoppm -v 2>&1 | head -1)" \
    || warn "pdftoppm not in PATH — PDF rendering limited"

  # ── Virtual environment ──────────────────────────────────────────────────
  step "Setting up Python virtual environment"

  if [[ -d "$VENV" ]] && [[ ! -f "$VENV/bin/pip" ]]; then
    warn "Broken venv (no pip) — removing and recreating"
    rm -rf "$VENV"
  fi
  if [[ -d "$VENV" ]] && [[ -f "$VENV/bin/python" ]]; then
    if ! "$VENV/bin/python" -c "import sys" 2>/dev/null; then
      warn "Broken venv python — removing and recreating"
      rm -rf "$VENV"
    fi
  fi
  if [[ ! -d "$VENV" ]]; then
    info "Creating venv at $VENV ..."
    "$PYTHON_BIN" -m venv "$VENV"
    ok "Virtual environment created"
  else
    ok "Virtual environment OK"
  fi
  [[ -f "$VENV/bin/pip" ]] || \
    die "pip missing after venv creation. Try: sudo apt install python3-venv python3.12-venv"

  # ── pip upgrade ──────────────────────────────────────────────────────────
  step "Upgrading pip"
  "$PIP" install --upgrade pip --no-color --progress-bar on --verbose 2>&1 | sed 's/^/         /'
  ok "pip: $("$PIP" --version | cut -d' ' -f1-2)"

  # ════════════════════════════════════════════════════════════════════════
  #  PACKAGE INSTALLATION — CPU-ONLY
  #  PyTorch CPU wheels are installed first and pinned so that
  #  sentence-transformers and chromadb do NOT pull in CUDA variants.
  # ════════════════════════════════════════════════════════════════════════
  step "Installing Python packages  (CPU-only build)"
  info "Packages are installed in groups. You will see download progress."
  info "Total download: ~800 MB core + ~600 MB RAG (if not skipped)."
  echo ""

  # ── Group 1: Web framework ──────────────────────────────────────────────
  pip_group "1/8  Web framework  (fastapi, uvicorn, pydantic)" \
    "fastapi>=0.110.0" \
    "uvicorn[standard]>=0.29.0" \
    "pydantic>=2.6.0" \
    "pydantic-settings>=2.2.0" \
    "python-multipart>=0.0.9" \
    "aiofiles>=23.2.0" \
    "httpx>=0.27.0" \
    "jinja2>=3.1.0"

  # ── Group 2: Database + auth ─────────────────────────────────────────────
  pip_group "2/8  Database & auth  (sqlalchemy, jwt, bcrypt)" \
    "sqlalchemy>=2.0.0" \
    "alembic>=1.13.0" \
    "python-jose[cryptography]>=3.3.0" \
    "bcrypt>=4.0.0"

  # ── Group 3: OCR + documents ─────────────────────────────────────────────
  pip_group "3/8  OCR & documents  (pillow, tesseract, pdf, docx, reportlab)" \
    "pytesseract>=0.3.10" \
    "Pillow>=10.3.0" \
    "pdf2image>=1.17.0" \
    "pdfplumber>=0.11.0" \
    "pypdf>=4.1.0" \
    "python-docx>=1.1.0" \
    "reportlab>=4.1.0"

  # ── Group 4: PDF quality backend (WeasyPrint) ────────────────────────────
  echo ""
  echo -e "       ${CYAN}▶ 4/8  WeasyPrint PDF backend (optional — skipping silently if it fails)${NC}"
  echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  if "$PIP" install "weasyprint>=61.0" \
      --no-color --progress-bar on --timeout 180 --retries 3 --verbose \
      2>&1 | sed 's/^/         /'; then
    echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    ok "4/8  WeasyPrint  (high-quality PDF generation)"
  else
    echo -e "       ${GRAY}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    warn "4/8  WeasyPrint skipped — reportlab will be used instead (fully functional)"
  fi

  # ── Group 5: Data science ─────────────────────────────────────────────────
  pip_group "5/8  Data science  (numpy, pandas, scikit-learn)" \
    "numpy>=1.26.0" \
    "pandas>=2.2.0" \
    "scikit-learn>=1.4.0"

  # ── Group 6: Utilities + Ollama client ───────────────────────────────────
  pip_group "6/8  Utilities & LLM client  (rich, click, ollama)" \
    "requests>=2.31.0" \
    "python-dotenv>=1.0.0" \
    "rich>=13.7.0" \
    "click>=8.1.0" \
    "tenacity>=8.2.0" \
    "cachetools>=5.3.0" \
    "python-dateutil>=2.9.0" \
    "ollama>=0.2.0"

  # ── Group 7: CPU-only PyTorch (must come BEFORE sentence-transformers) ────
  if [[ "$SKIP_RAG" == false ]]; then
    echo ""
    info "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    info "RAG packages install next (policy document search)."
    info "CPU-only PyTorch is installed first to avoid pulling CUDA."
    info "Download: ~600 MB total.  Press Ctrl+C to skip."
    info "To skip now and install later:"
    info "  ./install-and-run.sh --skip-rag"
    info "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""

    # Install CPU-only torch first — this is the key step that prevents
    # sentence-transformers from pulling CUDA wheels (saves ~3 GB)
    pip_group "7/8  PyTorch CPU  (prevents CUDA download — ~200 MB)" \
      --index-url https://download.pytorch.org/whl/cpu \
      "torch>=2.2.0" \
      "torchvision>=0.17.0"

    # ── Group 8: RAG stack ──────────────────────────────────────────────────
    # sentence-transformers will detect the already-installed CPU torch
    # and skip re-downloading any CUDA variant
    pip_group "8/8  RAG stack  (chromadb, sentence-transformers, langchain)" \
      "chromadb>=0.5.0" \
      "sentence-transformers>=2.7.0" \
      "langchain>=0.2.0" \
      "langchain-community>=0.2.0" \
      || warn "RAG install failed — policy search disabled. Core system still works."
  else
    warn "7-8/8  RAG packages skipped (--skip-rag)."
    info "  To install later:  source .venv/bin/activate"
    info "    pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision"
    info "    pip install chromadb sentence-transformers langchain langchain-community"
  fi

  # ── Post-install package verification ───────────────────────────────────
  step "Verifying installed packages"
  FAILED_PKGS=0
  echo ""
  info "Required packages:"
  for pkg in fastapi uvicorn sqlalchemy pydantic pytesseract reportlab sklearn; do
    if "$PYTHON" -c "import $pkg" 2>/dev/null; then
      VER=$("$PYTHON" -c "import $pkg; print(getattr($pkg,'__version__','installed'))" 2>/dev/null || echo "installed")
      ok "  ${pkg}==${VER}"
    else
      warn "  ${pkg} — MISSING"
      FAILED_PKGS=$((FAILED_PKGS + 1))
    fi
  done
  echo ""
  info "Optional (RAG) packages:"
  for pkg in chromadb sentence_transformers langchain ollama; do
    if "$PYTHON" -c "import $pkg" 2>/dev/null; then
      VER=$("$PYTHON" -c "import $pkg; print(getattr($pkg,'__version__','installed'))" 2>/dev/null || echo "installed")
      ok "  ${pkg}==${VER}"
    else
      warn "  ${pkg} — not installed (RAG/LLM features limited)"
    fi
  done
  if [[ $FAILED_PKGS -gt 0 ]]; then
    warn "${FAILED_PKGS} required package(s) missing. Try: ./repair-and-run.sh"
  else
    ok "All required packages verified"
  fi
  echo ""

  # ── Install project package in editable mode ─────────────────────────────
  step "Registering project package"
  #
  # LAYOUT NOTE: The project extracts so that SCRIPT_DIR itself is the
  # LAYOUT: SCRIPT_DIR contains the consumer_medical_ai/ package subdirectory.
  # sys.path must contain SCRIPT_DIR so `import consumer_medical_ai` resolves.
  #
  info "Package location: $SCRIPT_DIR/consumer_medical_ai/"

  # Method 1: pip editable install
  if [[ -f "$SCRIPT_DIR/pyproject.toml" ]]; then
    info "Running: pip install -e $SCRIPT_DIR --no-deps"
    "$PIP" install -e "$SCRIPT_DIR" --no-deps \
      --no-color --progress-bar on --verbose 2>&1 | sed 's/^/         /'
  fi

  # Method 2: Write .pth file directly into site-packages as a guaranteed fallback.
  # Note: .pth files written at runtime are NOT picked up by the current process —
  # they are only processed at Python startup. So we verify using PYTHONPATH= explicitly.
  SITE_PACKAGES=$("$PYTHON" -c "import site; print(site.getsitepackages()[0])")
  PTH_FILE="$SITE_PACKAGES/consumer_medical_ai_dev.pth"
  echo "$SCRIPT_DIR" > "$PTH_FILE"
  info "Wrote .pth file: $PTH_FILE"
  info "  Contents: $SCRIPT_DIR"
  info "  (This file ensures all future Python processes can import the package)"

  # Verify importability using PYTHONPATH= (cannot rely on .pth in same process)
  info "Verifying package importability..."
  if PYTHONPATH="$SCRIPT_DIR" "$PYTHON" -c \
      "import consumer_medical_ai; print('  Path:', consumer_medical_ai.__file__)" \
      2>&1 | sed 's/^/         /'; then
    ok "consumer_medical_ai importable via PYTHONPATH (verified)"
    ok "Package registration complete — .pth + PYTHONPATH export both in place"
  else
    warn "Import check failed even with PYTHONPATH set."
    warn "This is unexpected. Diagnostic info:"
    info "  SCRIPT_DIR     : $SCRIPT_DIR"
    info "  PYTHONPATH     : $SCRIPT_DIR"
    info "  SITE_PACKAGES  : $SITE_PACKAGES"
    info "  PTH file       : $PTH_FILE"
    info "  Package exists : $(ls $SCRIPT_DIR/consumer_medical_ai/__init__.py 2>/dev/null && echo YES || echo NO)"
    warn "Continuing anyway — launch will also export PYTHONPATH as a fallback."
  fi

  # ── Ollama ───────────────────────────────────────────────────────────────
  step "Installing Ollama"
  if ! command -v ollama &>/dev/null; then
    info "Downloading Ollama installer..."
    curl -fsSL https://ollama.com/install.sh | sh
    ok "Ollama installed"
  else
    ok "Ollama already installed: $(ollama --version 2>/dev/null || echo 'installed')"
  fi

  # Start Ollama temporarily to pull model (CPU mode — no GPU flags)
  OLLAMA_STARTED=false
  if ! pgrep -x ollama &>/dev/null; then
    OLLAMA_NUM_GPU=0 nohup ollama serve > /dev/null 2>&1 &
    OLLAMA_STARTED=true
    sleep 3
  fi

  step "Pulling Ollama model: ${MODEL}  (CPU-optimised)"
  info "Model sizes: phi3 ~2.3 GB · tinyllama ~0.6 GB · mistral ~4.1 GB"
  if ! ollama list 2>/dev/null | grep -q "^${MODEL}"; then
    info "Downloading ${MODEL} — this is a one-time download..."
    ollama pull "$MODEL"
    ok "Model '${MODEL}' ready"
  else
    ok "Model '${MODEL}' already present"
  fi

  # Kill the temp ollama we started (proper one launched below)
  if [[ "$OLLAMA_STARTED" == true ]]; then
    pkill -x ollama 2>/dev/null || true
    sleep 1
  fi

  # ── .env ─────────────────────────────────────────────────────────────────
  step "Configuring environment"
  ENV_FILE="$SCRIPT_DIR/.env"
  if [[ ! -f "$ENV_FILE" ]]; then
    [[ -f "$SCRIPT_DIR/config/.env.example" ]] \
      && cp "$SCRIPT_DIR/config/.env.example" "$ENV_FILE" \
      || touch "$ENV_FILE"

    SECRET=$("$PYTHON" -c "import secrets; print(secrets.token_hex(32))")
    # Set secret key
    if grep -q "CHANGE_ME" "$ENV_FILE" 2>/dev/null; then
      sed -i "s|CHANGE_ME_USE_A_LONG_RANDOM_STRING_AT_LEAST_32_CHARS|$SECRET|" "$ENV_FILE"
    else
      echo "" >> "$ENV_FILE"
      echo "SECRET_KEY=$SECRET" >> "$ENV_FILE"
    fi
    # CPU-only Ollama settings
    {
      echo ""
      echo "# CPU-only settings"
      echo "LLM_MODEL=${MODEL}"
      echo "OLLAMA_NUM_GPU=0"
      echo "OLLAMA_NUM_THREAD=$(nproc)"
    } >> "$ENV_FILE"
    ok ".env created  (SECRET_KEY generated, CPU settings written)"
  else
    # Ensure CPU settings exist in existing .env
    grep -q "OLLAMA_NUM_GPU" "$ENV_FILE" || echo "OLLAMA_NUM_GPU=0" >> "$ENV_FILE"
    grep -q "OLLAMA_NUM_THREAD" "$ENV_FILE" || echo "OLLAMA_NUM_THREAD=$(nproc)" >> "$ENV_FILE"
    ok ".env already exists  (CPU settings verified)"
  fi

fi  # end LAUNCH_ONLY guard

# ── Database ──────────────────────────────────────────────────────────────
step "Initialising database"
mkdir -p "$SCRIPT_DIR/data" "$LOG_DIR"

if [[ "$RESET_DB" == true ]] && [[ -f "$SCRIPT_DIR/data/medical_ai.db" ]]; then
  rm -f "$SCRIPT_DIR/data/medical_ai.db"
  warn "Database reset — previous data deleted"
fi

if [[ ! -f "$SCRIPT_DIR/data/medical_ai.db" ]]; then
  cd "$SCRIPT_DIR"
  export PYTHONPATH="$SCRIPT_DIR"
  info "Running: PYTHONPATH=$PYTHONPATH $PYTHON scripts/init_db.py"
  "$PYTHON" scripts/init_db.py 2>&1 | sed 's/^/         /'
  ok "Database initialised at data/medical_ai.db"
else
  ok "Database already exists"
fi

# ── Launch ────────────────────────────────────────────────────────────────
if [[ "$INSTALL_ONLY" == false ]]; then

  step "Launching Consumer Medical AI  (CPU mode, port ${PORT})"

  # Kill any stale processes
  pkill -f "uvicorn consumer_medical_ai" 2>/dev/null && sleep 1 || true
  pkill -x ollama 2>/dev/null && sleep 1 || true

  # Start Ollama with CPU-only flags
  info "Starting Ollama server (CPU mode, $(nproc) threads)..."
  OLLAMA_NUM_GPU=0 \
  OLLAMA_NUM_THREAD=$(nproc) \
  nohup ollama serve > "$LOG_DIR/ollama.log" 2>&1 &
  OLLAMA_PID=$!
  echo "$OLLAMA_PID" > "$LOG_DIR/ollama.pid"
  sleep 2
  ok "Ollama running (PID ${OLLAMA_PID}, CPU-only, $(nproc) threads)"

  # Start FastAPI
  info "Starting API server on port ${PORT}..."
  cd "$SCRIPT_DIR"

  # Export PYTHONPATH so uvicorn --reload worker processes inherit it.
  # SCRIPT_DIR is the directory containing the consumer_medical_ai/ package folder.
  export PYTHONPATH="$SCRIPT_DIR"
  export OLLAMA_NUM_GPU=0

  info "PYTHONPATH=$PYTHONPATH"
  info "Verifying module is importable before launch..."
  if "$PYTHON" -c "import consumer_medical_ai; print('  OK:', consumer_medical_ai.__file__)" 2>&1 | sed 's/^/         /'; then
    ok "Module importable — proceeding with launch"
  else
    warn "Import check failed. Checking package directory..."
    info "  Expected: $SCRIPT_DIR/consumer_medical_ai/__init__.py"
    ls -la "$SCRIPT_DIR/consumer_medical_ai/__init__.py" 2>&1 | sed 's/^/         /' || true
    info "  PYTHONPATH is exported — uvicorn launch will still proceed."
    info "  If this fails, run: ./repair-and-run.sh"
  fi

  nohup "$UVICORN" \
    consumer_medical_ai.api.main:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --reload \
    > "$LOG_DIR/api.log" 2>&1 &
  API_PID=$!
  echo "$API_PID" > "$LOG_DIR/api.pid"

  # Wait for API
  info "Waiting for API to be ready..."
  for i in $(seq 1 30); do
    sleep 1
    if curl -sf "http://localhost:${PORT}/health" &>/dev/null; then
      ok "API is up!  (PID ${API_PID})"
      break
    fi
    if [[ $((i % 5)) -eq 0 ]]; then
      LAST=$(tail -2 "$LOG_DIR/api.log" 2>/dev/null | grep -v "^$" | tail -1 || true)
      [[ -n "$LAST" ]] && info "  api.log: ${LAST}"
    fi
    [[ $i -eq 30 ]] && warn "API not responding after 30s — check: tail -f $LOG_DIR/api.log"
  done

  # Open browser
  URL="http://localhost:${PORT}/ui"
  if command -v xdg-open &>/dev/null; then xdg-open "$URL" &>/dev/null & true; fi

  echo ""
  echo -e "${GREEN}${BOLD}"
  echo "  ╔══════════════════════════════════════════════════════════╗"
  echo "  ║  Consumer Medical AI is running!  (CPU mode)             ║"
  echo "  ║                                                          ║"
  printf "  ║  Web UI  : http://localhost:%-4s/ui                      ║\n" "${PORT}"
  printf "  ║  API     : http://localhost:%-4s                         ║\n" "${PORT}"
  printf "  ║  Docs    : http://localhost:%-4s/docs                    ║\n" "${PORT}"
  echo "  ║                                                          ║"
  echo "  ║  Note: First LLM response takes ~30-60s on CPU.          ║"
  echo "  ║  Stop : ./manage-services.sh stop                        ║"
  echo "  ╚══════════════════════════════════════════════════════════╝"
  echo -e "${NC}"
  info "Demo login: demo@consumermedicalai.local / demo1234"
  info ""
  info "Tailing API log — Ctrl+C to detach (server keeps running)"
  echo ""
  tail -f "$LOG_DIR/api.log"
fi

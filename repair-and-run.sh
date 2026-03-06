#!/usr/bin/env bash
# =============================================================================
#  Consumer Medical AI — Repair & Relaunch
#
#  Run this if install-and-run.sh fails with a broken venv error:
#    cd /opt/consumer_medical_ai   (or wherever you installed it)
#    chmod +x repair-and-run.sh
#    ./repair-and-run.sh
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
PORT="${CMAI_PORT:-8000}"
MODEL="${CMAI_MODEL:-mistral}"

BOLD='\033[1m'; CYAN='\033[0;36m'; GREEN='\033[0;32m'
YELLOW='\033[0;33m'; RED='\033[0;31m'; NC='\033[0m'

ok()   { echo -e "  ${GREEN}[OK]${NC}  $*"; }
warn() { echo -e "  ${YELLOW}[!!]${NC}  $*"; }
info() { echo -e "       $*"; }
step() { echo -e "\n${CYAN}${BOLD}[STEP]${NC} $*"; }
die()  { echo -e "\n${RED}[ERR]${NC}  $*\n"; exit 1; }

echo -e "${CYAN}${BOLD}"
echo "  ╔══════════════════════════════════════════════════════════════╗"
echo "  ║   Consumer Medical AI — Repair & Relaunch                   ║"
echo "  ╚══════════════════════════════════════════════════════════════╝"
echo -e "${NC}"
info "Project directory: $SCRIPT_DIR"

# ── Find working Python 3.11+ ───────────────────────────────────────────────
step "Finding Python 3.11+"
PYTHON_BIN=""
for candidate in python3.12 python3.11 python3 python; do
  if command -v "$candidate" &>/dev/null; then
    MINOR=$("$candidate" -c "import sys; print(sys.version_info.minor)" 2>/dev/null || echo 0)
    MAJOR=$("$candidate" -c "import sys; print(sys.version_info.major)" 2>/dev/null || echo 0)
    if [[ "$MAJOR" -eq 3 && "$MINOR" -ge 11 ]]; then
      PYTHON_BIN="$candidate"
      ok "Using: $("$candidate" --version) at $(command -v "$candidate")"
      break
    fi
  fi
done
[[ -z "$PYTHON_BIN" ]] && die "Python 3.11+ not found. Install with: sudo apt install python3.11 python3.11-venv"

# ── Wipe and recreate venv ───────────────────────────────────────────────────
step "Rebuilding virtual environment"
if [[ -d "$VENV" ]]; then
  warn "Removing broken venv at $VENV"
  rm -rf "$VENV"
fi

"$PYTHON_BIN" -m venv "$VENV"
ok "Fresh venv created at $VENV"

PYTHON="$VENV/bin/python"
PIP="$VENV/bin/pip"
UVICORN="$VENV/bin/uvicorn"

# Sanity-check
"$PYTHON" -c "import sys; print('  venv python:', sys.version)"
"$PIP" --version | head -1 | sed 's/^/  pip: /'

# ── Upgrade pip ─────────────────────────────────────────────────────────────
step "Upgrading pip"
"$PIP" install --upgrade pip --no-color --progress-bar on --verbose 2>&1 | sed 's/^/         /'
ok "pip upgraded"

# ── Install Python packages ──────────────────────────────────────────────────
step "Installing Python dependencies (this takes a few minutes)"

CORE_REQS="$SCRIPT_DIR/requirements-core.txt"
AI_REQS="$SCRIPT_DIR/requirements-ai.txt"
REQS="$SCRIPT_DIR/requirements.txt"

# Retry wrapper — 3 attempts with 5s pause between failures
# Uses --verbose for maximum install visibility
pip_retry() {
  local attempt
  for attempt in 1 2 3; do
    echo -e "       ${GRAY}[pip attempt ${attempt}/3]${NC}"
    if "$PIP" install "$@" --timeout 120 --retries 5 --no-color --progress-bar on --verbose 2>&1 \
        | sed 's/^/         /'; then
      return 0
    fi
    [[ $attempt -lt 3 ]] && { warn "Attempt $attempt failed — retrying in 5s..."; sleep 5; }
  done
  return 1
}

# ── Phase 1: Core packages (fast, required to boot) ───────────────────────
if [[ -f "$CORE_REQS" ]]; then
  info "Phase 1/2: Core packages (~100 MB, required)..."
  pip_retry -r "$CORE_REQS" --quiet || die "Core install failed — check your internet connection"
  ok "Core packages installed"
elif [[ -f "$REQS" ]]; then
  info "Installing from requirements.txt..."
  pip_retry -r "$REQS" --quiet || warn "Some packages may have failed"
  ok "Packages installed"
else
  warn "No requirements files found — installing core packages inline"
  pip_retry \
    "fastapi>=0.110.0" "uvicorn[standard]>=0.29.0" \
    "sqlalchemy>=2.0.0" "pydantic>=2.6.0" "pydantic-settings>=2.2.0" \
    "python-multipart>=0.0.9" "aiofiles>=23.2.0" "httpx>=0.27.0" \
    "pytesseract>=0.3.10" "Pillow>=10.3.0" "pdf2image>=1.17.0" \
    "pdfplumber>=0.11.0" "python-docx>=1.1.0" "reportlab>=4.1.0" \
    "python-jose[cryptography]>=3.3.0" "bcrypt>=4.0.0" \
    "scikit-learn>=1.4.0" "numpy>=1.26.0" "pandas>=2.2.0" \
    "ollama>=0.2.0" "rich>=13.7.0" "click>=8.1.0" "python-dotenv>=1.0.0" \
    --quiet || warn "Some packages may have failed"
  ok "Core packages installed"
fi

# ── Phase 2: AI/RAG packages (heavy, optional) ────────────────────────────
if [[ -f "$AI_REQS" ]]; then
  info "Phase 2/2: AI/RAG packages (~1-2 GB, optional — Ctrl+C to skip)..."
  info "The system works without these. They add policy document search."
  if pip_retry -r "$AI_REQS" --quiet; then
    ok "AI/RAG packages installed"
  else
    warn "AI/RAG install failed — policy RAG search disabled."
    warn "Retry later: source .venv/bin/activate && pip install -r requirements-ai.txt"
  fi
fi

# ── Install the project package itself ──────────────────────────────────────
step "Installing project package"
#
# LAYOUT NOTE: SCRIPT_DIR contains the consumer_medical_ai/ package subdirectory.
# sys.path must contain SCRIPT_DIR (not its parent) so that
# `import consumer_medical_ai` resolves to SCRIPT_DIR/consumer_medical_ai/.
#

info "SCRIPT_DIR : $SCRIPT_DIR"
info "Package    : $SCRIPT_DIR/consumer_medical_ai/"

# Method 1: pip editable install
if [[ -f "$SCRIPT_DIR/pyproject.toml" ]] || [[ -f "$SCRIPT_DIR/setup.py" ]]; then
  "$PIP" install -e "$SCRIPT_DIR" --no-deps --no-color --progress-bar on --verbose 2>&1 | sed 's/^/         /'
  ok "Editable install ran"
fi

# Method 2: Write .pth pointing to SCRIPT_DIR (not its parent).
# .pth files are only processed at Python startup, so we verify using PYTHONPATH=.
SITE_PACKAGES=$("$PYTHON" -c "import site; print(site.getsitepackages()[0])")
PTH_FILE="$SITE_PACKAGES/consumer_medical_ai_dev.pth"
echo "$SCRIPT_DIR" > "$PTH_FILE"
info "Wrote .pth file: $PTH_FILE"
info "  Contents: $SCRIPT_DIR"
info "  (New Python processes will auto-import from this path)"

# Verify using PYTHONPATH= (can't rely on .pth in same process)
info "Verifying import with PYTHONPATH=$SCRIPT_DIR ..."
if PYTHONPATH="$SCRIPT_DIR" "$PYTHON" -c \
    "import consumer_medical_ai; print('  Path:', consumer_medical_ai.__file__)" \
    2>&1 | sed 's/^/         /'; then
  ok "consumer_medical_ai importable (verified)"
else
  warn "Import check failed even with PYTHONPATH — check that"
  warn "  $SCRIPT_DIR/consumer_medical_ai/__init__.py exists"
  ls -la "$SCRIPT_DIR/consumer_medical_ai/__init__.py" 2>&1 | sed 's/^/         /' || true
fi

# ── Verify critical imports ──────────────────────────────────────────────────
step "Verifying installs"
FAILED=0
for pkg in fastapi uvicorn sqlalchemy pydantic; do
  if "$PYTHON" -c "import $pkg; print('  version:', getattr($pkg, '__version__', 'unknown'))" 2>/dev/null | sed 's/^/         /'; then
    ok "$pkg"
  else
    warn "$pkg — MISSING (install may have failed)"
    FAILED=$((FAILED+1))
  fi
done

# Also verify optional packages and report status
echo ""
info "Optional packages:"
for pkg in pytesseract reportlab chromadb sentence_transformers langchain ollama; do
  if "$PYTHON" -c "import $pkg; v=getattr($pkg,'__version__','installed'); print(f'  {v}')" 2>/dev/null | sed "s/^/         $pkg /"; then
    ok "$pkg"
  else
    warn "$pkg — not installed (optional)"
  fi
done

[[ $FAILED -gt 0 ]] && warn "$FAILED required package(s) missing — check pip output above"

# ── .env setup ───────────────────────────────────────────────────────────────
step "Checking configuration"
ENV_FILE="$SCRIPT_DIR/.env"
if [[ ! -f "$ENV_FILE" ]]; then
  if [[ -f "$SCRIPT_DIR/config/.env.example" ]]; then
    cp "$SCRIPT_DIR/config/.env.example" "$ENV_FILE"
    SECRET=$("$PYTHON" -c "import secrets; print(secrets.token_hex(32))")
    sed -i "s|CHANGE_ME_USE_A_LONG_RANDOM_STRING_AT_LEAST_32_CHARS|$SECRET|" "$ENV_FILE"
    ok ".env created with random SECRET_KEY"
  else
    warn "No .env.example found — creating minimal .env"
    cat > "$ENV_FILE" << ENVEOF
APP_NAME=Consumer Medical AI
APP_VERSION=0.1.0
DEBUG=false
SECRET_KEY=$("$PYTHON" -c "import secrets; print(secrets.token_hex(32))")
API_PORT=${PORT}
DATABASE_URL=sqlite:///./data/medical_ai.db
OLLAMA_BASE_URL=http://localhost:11434
LLM_MODEL=${MODEL}
LLM_MAX_TOKENS=2048
LLM_TEMPERATURE=0.1
TESSERACT_CMD=
POPPLER_PATH=
ENVEOF
    ok ".env created"
  fi
else
  ok ".env already exists"
fi

# ── Database ─────────────────────────────────────────────────────────────────
step "Initialising database"
mkdir -p "$SCRIPT_DIR/data" "$SCRIPT_DIR/logs"

if [[ ! -f "$SCRIPT_DIR/data/medical_ai.db" ]]; then
  cd "$SCRIPT_DIR"
  export PYTHONPATH="$SCRIPT_DIR"
  info "Running: PYTHONPATH=$PYTHONPATH $PYTHON scripts/init_db.py"
  "$PYTHON" scripts/init_db.py 2>&1 | sed 's/^/         /'
  ok "Database initialised at data/medical_ai.db"
else
  ok "Database already exists"
fi

# ── Ollama ────────────────────────────────────────────────────────────────────
step "Checking Ollama"
if ! command -v ollama &>/dev/null; then
  warn "Ollama not found. Installing..."
  curl -fsSL https://ollama.com/install.sh | sh
  ok "Ollama installed"
else
  ok "Ollama found: $(ollama --version 2>/dev/null || echo 'installed')"
fi

if ! pgrep -x ollama &>/dev/null; then
  info "Starting Ollama server..."
  nohup ollama serve > "$SCRIPT_DIR/logs/ollama.log" 2>&1 &
  sleep 3
  ok "Ollama started"
else
  ok "Ollama already running"
fi

# Pull model if needed
if ! ollama list 2>/dev/null | grep -q "^${MODEL}"; then
  info "Pulling ${MODEL} model (first time — may take several minutes)..."
  ollama pull "$MODEL"
  ok "Model '${MODEL}' ready"
else
  ok "Model '${MODEL}' already present"
fi

# ── Launch ─────────────────────────────────────────────────────────────────────
step "Launching Consumer Medical AI on port ${PORT}"
cd "$SCRIPT_DIR"

# Kill any stale uvicorn from previous attempts
pkill -f "uvicorn consumer_medical_ai" 2>/dev/null && sleep 1 || true

# Export PYTHONPATH so uvicorn --reload workers inherit it
export PYTHONPATH="$SCRIPT_DIR"
export OLLAMA_NUM_GPU=0

info "PYTHONPATH=$PYTHONPATH"
info "Verifying module importable..."
if "$PYTHON" -c "import consumer_medical_ai; print('  OK:', consumer_medical_ai.__file__)" 2>&1 | sed 's/^/         /'; then
  ok "Module import verified"
else
  warn "Module not importable with PYTHONPATH=$PYTHONPATH — check that"
  warn "  $SCRIPT_DIR/consumer_medical_ai/__init__.py exists"
  ls -la "$SCRIPT_DIR/consumer_medical_ai/__init__.py" 2>&1 | sed 's/^/         /' || true
fi

nohup "$UVICORN" \
  consumer_medical_ai.api.main:app \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --reload \
  > "$SCRIPT_DIR/logs/api.log" 2>&1 &
echo $! > "$SCRIPT_DIR/logs/api.pid"
ok "API server starting (PID $(cat "$SCRIPT_DIR/logs/api.pid"))"

# Wait for ready
info "Waiting for API to be ready..."
for i in $(seq 1 30); do
  sleep 1
  if curl -sf "http://localhost:${PORT}/health" &>/dev/null; then
    ok "API is up!"
    break
  fi
  if [[ $i -eq 30 ]]; then
    warn "API did not respond in 30s — check: tail -f $SCRIPT_DIR/logs/api.log"
  fi
done

# Open browser
URL="http://localhost:${PORT}/ui"
if command -v xdg-open &>/dev/null; then xdg-open "$URL" &>/dev/null & fi || true

echo ""
echo -e "${GREEN}${BOLD}"
echo "  ╔══════════════════════════════════════════════════════════╗"
echo "  ║  Consumer Medical AI is running!                         ║"
echo "  ║                                                          ║"
echo "  ║  Web UI  : http://localhost:${PORT}/ui                      ║"
echo "  ║  API Docs: http://localhost:${PORT}/docs                    ║"
echo "  ║  Logs    : tail -f $SCRIPT_DIR/logs/api.log"
echo "  ║  Stop    : ./manage-services.sh stop                     ║"
echo "  ╚══════════════════════════════════════════════════════════╝"
echo -e "${NC}"
info "Demo login: demo@consumermedicalai.local / demo1234"
echo ""
tail -f "$SCRIPT_DIR/logs/api.log"

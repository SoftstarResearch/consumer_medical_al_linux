#!/usr/bin/env bash
# =============================================================================
#  Consumer Medical AI — Service Manager  (CPU-only)
#
#  Usage:
#    ./manage-services.sh status
#    ./manage-services.sh start
#    ./manage-services.sh stop
#    ./manage-services.sh restart
#    ./manage-services.sh open-ui
#    ./manage-services.sh logs [api|ollama]
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
UVICORN="$VENV/bin/uvicorn"
PORT="${CMAI_PORT:-8000}"
MODEL="${CMAI_MODEL:-phi3}"
LOG_DIR="$SCRIPT_DIR/logs"
PID_API="$LOG_DIR/api.pid"
PID_OLLAMA="$LOG_DIR/ollama.pid"
LOG_API="$LOG_DIR/api.log"
LOG_OLLAMA="$LOG_DIR/ollama.log"

# CPU thread count — use all available cores
NUM_THREADS=$(nproc 2>/dev/null || echo 4)

BOLD='\033[1m'; CYAN='\033[0;36m'; GREEN='\033[0;32m'
YELLOW='\033[0;33m'; GRAY='\033[0;37m'; NC='\033[0m'

ok()   { echo -e "  ${GREEN}[OK]${NC}  $*"; }
warn() { echo -e "  ${YELLOW}[!!]${NC}  $*"; }
info() { echo -e "       ${GRAY}$*${NC}"; }

ACTION="${1:-status}"

# ── Helpers ────────────────────────────────────────────────────────────────
get_pid() {
  local pidfile="$1"
  [[ -f "$pidfile" ]] || return 1
  local pid; pid=$(cat "$pidfile")
  kill -0 "$pid" 2>/dev/null && echo "$pid" || return 1
}

api_pid()    { get_pid "$PID_API"    2>/dev/null || true; }
ollama_pid() { get_pid "$PID_OLLAMA" 2>/dev/null || true; }

# ── STATUS ─────────────────────────────────────────────────────────────────
status_cmd() {
  echo -e "\n${CYAN}${BOLD}Consumer Medical AI — Service Status  (CPU mode)${NC}\n"

  # API
  local apid; apid=$(api_pid)
  if [[ -n "$apid" ]]; then
    local health; health=$(curl -sf "http://localhost:${PORT}/api/health" 2>/dev/null || echo '{}')
    local ver;    ver=$(echo "$health"    | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('version','?'))" 2>/dev/null || echo "?")
    local status; status=$(echo "$health" | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('status','?'))"  2>/dev/null || echo "?")
    ok "API Server  : http://localhost:${PORT}  (PID ${apid}, v${ver}, ${status})"
  else
    warn "API Server  : Not running  →  ./manage-services.sh start"
  fi

  # Ollama
  local opid; opid=$(ollama_pid)
  if [[ -n "$opid" ]]; then
    ok "Ollama LLM  : Running  (PID ${opid}, CPU-only, ${NUM_THREADS} threads)"
  elif pgrep -x ollama &>/dev/null; then
    ok "Ollama LLM  : Running  (external process)"
  else
    warn "Ollama LLM  : Not running"
  fi

  info "Mode       : CPU-only  ($(nproc) cores available)"
  info "Model      : ${MODEL}"
  info "API log    : ${LOG_API}"
  info "Ollama log : ${LOG_OLLAMA}"
  echo ""
}

# ── START ──────────────────────────────────────────────────────────────────
start_cmd() {
  echo -e "\n${CYAN}${BOLD}Starting Consumer Medical AI  (CPU mode)...${NC}"
  mkdir -p "$LOG_DIR"

  # Ollama — CPU-only env vars
  if ! pgrep -x ollama &>/dev/null; then
    info "Starting Ollama (CPU, ${NUM_THREADS} threads)..."
    OLLAMA_NUM_GPU=0 \
    OLLAMA_NUM_THREAD=${NUM_THREADS} \
    nohup ollama serve > "$LOG_OLLAMA" 2>&1 &
    echo $! > "$PID_OLLAMA"
    sleep 2
    ok "Ollama started  (PID $(cat "$PID_OLLAMA"))"
  else
    ok "Ollama already running"
  fi

  # API
  local apid; apid=$(api_pid)
  if [[ -n "$apid" ]]; then
    ok "API server already running  (PID ${apid})"
    return
  fi

  info "Starting API on port ${PORT}..."
  cd "$SCRIPT_DIR"

  # Export PYTHONPATH so uvicorn --reload workers inherit it
  export PYTHONPATH="$SCRIPT_DIR"
  export OLLAMA_NUM_GPU=0

  info "PYTHONPATH=$PYTHONPATH"
  # Write .pth fallback pointing to SCRIPT_DIR
  SITE_PKG=$("$VENV/bin/python" -c "import site; print(site.getsitepackages()[0])" 2>/dev/null || echo "")
  if [[ -n "$SITE_PKG" ]]; then
    echo "$SCRIPT_DIR" > "$SITE_PKG/consumer_medical_ai_dev.pth"
    info "Ensured .pth → $SCRIPT_DIR in $SITE_PKG"
  fi
  if ! "$VENV/bin/python" -c "import consumer_medical_ai" 2>/dev/null; then
    warn "consumer_medical_ai not importable — check install. Proceeding anyway (PYTHONPATH is set)."
  fi

  nohup "$UVICORN" consumer_medical_ai.api.main:app \
    --host 0.0.0.0 --port "$PORT" --reload \
    > "$LOG_API" 2>&1 &
  echo $! > "$PID_API"

  for i in $(seq 1 20); do
    sleep 1
    if curl -sf "http://localhost:${PORT}/health" &>/dev/null; then
      ok "API ready  (PID $(cat "$PID_API"))  →  http://localhost:${PORT}/ui"
      return
    fi
  done
  warn "API not responding yet — check: tail -f ${LOG_API}"
}

# ── STOP ───────────────────────────────────────────────────────────────────
stop_cmd() {
  echo -e "\n${YELLOW}Stopping Consumer Medical AI...${NC}"

  local apid; apid=$(api_pid)
  if [[ -n "$apid" ]]; then
    kill "$apid" 2>/dev/null && ok "API server stopped" || warn "Could not stop API"
    rm -f "$PID_API"
  fi
  pkill -f "uvicorn consumer_medical_ai" 2>/dev/null && true

  local opid; opid=$(ollama_pid)
  if [[ -n "$opid" ]]; then
    kill "$opid" 2>/dev/null && ok "Ollama stopped" || warn "Could not stop Ollama"
    rm -f "$PID_OLLAMA"
  fi

  ok "Done"
}

# ── RESTART ────────────────────────────────────────────────────────────────
restart_cmd() { stop_cmd; sleep 1; start_cmd; }

# ── OPEN-UI ────────────────────────────────────────────────────────────────
open_ui_cmd() {
  local url="http://localhost:${PORT}/ui"
  info "Opening $url"
  if   command -v xdg-open   &>/dev/null; then xdg-open   "$url" &>/dev/null &
  elif command -v gnome-open &>/dev/null; then gnome-open "$url" &>/dev/null &
  elif command -v open       &>/dev/null; then open       "$url" &>/dev/null &
  else info "Open manually: $url"; fi
  true
}

# ── LOGS ───────────────────────────────────────────────────────────────────
logs_cmd() {
  local target="${2:-api}"
  case "$target" in
    ollama) tail -f "$LOG_OLLAMA" ;;
    *)      tail -f "$LOG_API" ;;
  esac
}

# ── Dispatch ───────────────────────────────────────────────────────────────
case "$ACTION" in
  status)  status_cmd  ;;
  start)   start_cmd   ;;
  stop)    stop_cmd    ;;
  restart) restart_cmd ;;
  open-ui) open_ui_cmd ;;
  logs)    logs_cmd "$@" ;;
  *)
    echo "Usage: $0 {status|start|stop|restart|open-ui|logs [api|ollama]}"
    exit 1 ;;
esac

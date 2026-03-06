# Consumer Medical AI
### Open-Source Patient Billing Intelligence Platform

> Automatically extract, analyse, and challenge medical billing errors using locally-hosted AI.
> 100% open-source · No cloud dependency · All data stays on your machine.

---

## Quick Start (Linux)

```bash
# 1. Clone or unzip the project
cd ~/projects/consumer-medical-ai

# 2. Make scripts executable
chmod +x install-and-run.sh manage-services.sh

# 3. One-click install and launch
./install-and-run.sh

# 4. Browser opens at http://localhost:8000/ui
#    Demo login: demo@consumermedicalai.local / demo1234
```

---

## What It Does

| Feature | Description |
|---|---|
| **OCR Bill Extraction** | Reads scanned bills (PDF, PNG, JPG) — extracts CPT codes, charges, provider info |
| **Policy Analysis** | Parses EOB/policy documents to identify coverage gaps via RAG |
| **Anomaly Detection** | Compares charges to Medicare rates, flags duplicates, upcoding, unbundling |
| **Appeal Letters** | Generates formal letters citing No Surprises Act and policy language |
| **Web UI** | Browser-based dashboard — no build step, no npm required |

---

## Project Structure

```
consumer-medical-ai/
├── install-and-run.sh         ← One-click Linux installer + launcher
├── manage-services.sh         ← Start / Stop / Status / Restart / Logs
├── Install-And-Run.ps1        ← Windows equivalent (PowerShell)
├── Manage-Services.ps1        ← Windows service manager
├── requirements.txt
├── config/
│   └── .env.example
├── consumer_medical_ai/
│   ├── core/
│   │   ├── settings.py        ← Typed config (auto-detects platform paths)
│   │   ├── database.py        ← SQLAlchemy models + SQLite init
│   │   └── auth.py            ← JWT authentication
│   ├── services/
│   │   ├── ocr_service.py     ← Tesseract OCR + bill field parser
│   │   ├── anomaly_service.py ← IsolationForest + rule-based checks
│   │   ├── letter_service.py  ← WeasyPrint (Linux) / reportlab (Windows) PDF
│   │   └── pipeline.py        ← End-to-end processing orchestrator
│   ├── ai/
│   │   └── llm_service.py     ← Ollama LLM + LangChain RAG + Chroma
│   ├── api/
│   │   ├── main.py            ← FastAPI app + embedded single-page UI
│   │   ├── routes.py          ← REST route handlers
│   │   └── schemas.py         ← Pydantic request/response models
│   ├── scripts/
│   │   ├── init_db.py         ← Database initialisation
│   │   └── cli.py             ← Rich command-line interface
│   └── tests/
│       └── test_core.py       ← pytest unit tests
└── data/                      ← Created automatically on first run
```

---

## Manual Setup

### System dependencies

**Ubuntu / Debian**
```bash
sudo apt update && sudo apt install -y \
  tesseract-ocr tesseract-ocr-eng poppler-utils \
  libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b \
  python3.11 python3.11-venv python3.11-dev curl git
```

**Fedora / RHEL**
```bash
sudo dnf install -y \
  tesseract tesseract-langpack-eng poppler-utils \
  pango harfbuzz python3.11 python3.11-devel curl git
```

**Arch Linux**
```bash
sudo pacman -S --noconfirm \
  tesseract tesseract-data-eng poppler pango python curl git
```

**macOS (Homebrew)**
```bash
brew install tesseract poppler pango python@3.11
```

### Ollama + Python

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull mistral

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp config/.env.example .env
# Set SECRET_KEY: python3 -c "import secrets; print(secrets.token_hex(32))"

python scripts/init_db.py
```

### Start

```bash
ollama serve &
uvicorn consumer_medical_ai.api.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## Service Manager

```bash
./manage-services.sh status
./manage-services.sh start
./manage-services.sh stop
./manage-services.sh restart
./manage-services.sh logs            # tail API log
./manage-services.sh logs ollama     # tail Ollama log
CMAI_PORT=9000 ./manage-services.sh start   # custom port
```

---

## CLI

```bash
source .venv/bin/activate
python scripts/cli.py check
python scripts/cli.py test-ocr /path/to/bill.pdf
python scripts/cli.py analyze  /path/to/bill.pdf
python scripts/cli.py letter   /path/to/bill.pdf --name "Jane Smith" --fmt pdf
```

---

## Tests

```bash
source .venv/bin/activate
python -m pytest tests/ -v
```

---

## systemd Service

```bash
sudo tee /etc/systemd/system/consumer-medical-ai.service > /dev/null << EOF
[Unit]
Description=Consumer Medical AI
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$(pwd)
ExecStart=$(pwd)/.venv/bin/uvicorn consumer_medical_ai.api.main:app --host 0.0.0.0 --port 8000
Restart=on-failure
StandardOutput=append:$(pwd)/logs/api.log
StandardError=append:$(pwd)/logs/api.log

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now consumer-medical-ai
```

---

## Platform Differences

| Component | Linux / macOS | Windows |
|---|---|---|
| PDF generation | WeasyPrint (native) | reportlab (no GTK needed) |
| Tesseract | Auto via `which tesseract` | Auto in Program Files |
| Poppler | System package / PATH | Bundled `tools/poppler/bin` |
| Installer | `install-and-run.sh` | `Install-And-Run.ps1` |
| Service manager | `manage-services.sh` | `Manage-Services.ps1` |

Python application code is identical across all platforms.

---

## Configuration (`.env`)

| Key | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(set this!)* | JWT signing key |
| `DATABASE_URL` | `sqlite:///./data/medical_ai.db` | SQLite or PostgreSQL |
| `LLM_MODEL` | `mistral` | Ollama model name |
| `TESSERACT_CMD` | auto | Override Tesseract path |
| `POPPLER_PATH` | *(empty)* | Override Poppler bin dir |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `PDF_BACKEND` | auto | Force `reportlab` if needed |

---

## Contact

**Consumer Medical AI Project**
Softstar-Siletz@outlook.com · github.com/consumermedicalai

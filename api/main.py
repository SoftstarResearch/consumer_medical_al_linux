"""
consumer_medical_ai/api/main.py
FastAPI application entry point.
Mounts the API router and serves a single-page web UI at /ui.
"""
from __future__ import annotations
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from ..core.database import init_db
from ..core.auth import create_demo_user
from ..core.database import SessionLocal
from ..core.settings import get_settings
from .routes import router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger   = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Consumer Medical AI...")
    init_db()
    db = SessionLocal()
    try:
        create_demo_user(db)
    finally:
        db.close()
    # Initialise CPT database in background (non-blocking)
    import threading
    from ..services.cpt_service import get_cpt_db
    threading.Thread(target=get_cpt_db, daemon=True).start()
    yield
    logger.info("Shutdown complete.")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Open-source AI platform for medical billing analysis and insurance appeals.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


# ════════════════════════════════════════════════════════════════════════════
#  Single-Page Web UI  (self-contained HTML — no build step required)
# ════════════════════════════════════════════════════════════════════════════
UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Consumer Medical AI</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');
  :root{
    --navy:#0B2545;--teal:#0E7C7B;--gold:#B7791F;--slate:#374151;
    --mid:#6B7280;--light:#F3F4F6;--white:#fff;--red:#DC2626;--green:#059669;
    --purple:#7C3AED;--orange:#EA580C;--brand:#0E7C7B;
  }
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:'IBM Plex Sans',system-ui,sans-serif;background:#F9FAFB;color:var(--slate);min-height:100vh}

  /* ── SPLASH ──────────────────────────────────────────────── */
  #splash{position:fixed;inset:0;background:var(--navy);display:flex;flex-direction:column;
    align-items:center;justify-content:center;z-index:500;transition:opacity .4s}
  #splash.hiding{opacity:0;pointer-events:none}
  #splash.hidden{display:none;pointer-events:none}
  #splashLogo{max-width:260px;max-height:120px;object-fit:contain;margin-bottom:18px;display:none}
  #splashText{font-size:28px;font-weight:700;color:#fff;letter-spacing:1px;margin-bottom:6px}
  #splashText span{color:#5EEAD4}
  #splashTagline{font-size:13px;color:#93C5FD;margin-bottom:32px}
  #splashSpinner{width:36px;height:36px;border:3px solid rgba(255,255,255,.2);border-top-color:#5EEAD4;border-radius:50%;animation:spin .8s linear infinite}

  /* ── HEADER ──────────────────────────────────────────────── */
  header{background:var(--navy);color:var(--white);padding:0 20px;
    display:flex;align-items:center;justify-content:space-between;height:54px;
    border-bottom:3px solid var(--gold);position:sticky;top:0;z-index:100}
  #headerLogo{max-height:36px;max-width:140px;object-fit:contain;display:none}
  .brand{font-size:17px;font-weight:700;letter-spacing:.5px}
  .brand span{color:#93C5FD}
  #userBadge{font-size:12px;color:#93C5FD}
  #roleBadge{font-size:10px;padding:2px 8px;border-radius:20px;margin-left:6px;font-weight:700}
  .role-admin{background:#7C3AED;color:#fff}
  .role-editor{background:#0E7C7B;color:#fff}
  .role-user{background:#374151;color:#fff}

  /* ── LAYOUT ──────────────────────────────────────────────── */
  #app{display:flex;min-height:calc(100vh - 54px)}
  aside{width:210px;background:var(--white);border-right:1px solid #E5E7EB;padding:12px 0;flex-shrink:0}
  aside .nav-section{padding:6px 14px 2px;font-size:10px;font-weight:700;letter-spacing:.8px;color:#9CA3AF;text-transform:uppercase;margin-top:8px}
  aside a{display:flex;align-items:center;gap:9px;padding:8px 16px;color:var(--mid);
    text-decoration:none;font-size:13px;border-left:3px solid transparent;transition:.15s;cursor:pointer;user-select:none}
  aside a:hover,aside a.active{color:var(--navy);border-left-color:var(--teal);background:#F0FDF4}
  aside a .ico{font-size:15px;flex-shrink:0}
  main{flex:1;padding:24px;overflow-y:auto;max-height:calc(100vh - 54px)}

  /* ── BUTTONS ─────────────────────────────────────────────── */
  .btn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:7px;border:none;cursor:pointer;font-size:13px;font-weight:500;transition:.15s;font-family:inherit}
  .btn-primary{background:var(--teal);color:#fff}.btn-primary:hover{background:#0a6665}
  .btn-danger{background:var(--red);color:#fff}.btn-danger:hover{background:#b91c1c}
  .btn-warning{background:var(--gold);color:#fff}.btn-warning:hover{background:#926014}
  .btn-outline{background:transparent;color:var(--slate);border:1px solid #D1D5DB}.btn-outline:hover{background:var(--light)}
  .btn-ghost{background:transparent;color:var(--mid);border:none}.btn-ghost:hover{color:var(--navy)}
  .btn-sm{padding:4px 9px;font-size:11px}
  .btn:disabled{opacity:.5;cursor:default}

  /* ── FORMS ───────────────────────────────────────────────── */
  label{display:block;font-size:12px;font-weight:600;color:var(--mid);margin-bottom:4px}
  input,select,textarea{width:100%;border:1px solid #D1D5DB;border-radius:7px;padding:8px 12px;
    font-size:13px;outline:none;transition:.15s;background:#fff;font-family:inherit}
  input:focus,select:focus,textarea:focus{border-color:var(--teal);box-shadow:0 0 0 3px rgba(14,124,123,.1)}
  .form-row{margin-bottom:13px}
  .form-row.half{display:grid;grid-template-columns:1fr 1fr;gap:12px}

  /* ── PAGES ───────────────────────────────────────────────── */
  .page{display:none}.page.active{display:block}
  h1{font-size:21px;font-weight:700;color:var(--navy);margin-bottom:18px}
  h2{font-size:15px;font-weight:600;color:var(--navy);margin-bottom:10px}
  .card{background:var(--white);border:1px solid #E5E7EB;border-radius:10px;padding:18px;margin-bottom:16px}
  .card-title{font-size:11px;font-weight:700;color:var(--mid);text-transform:uppercase;letter-spacing:.6px;margin-bottom:12px}

  /* ── STATS ───────────────────────────────────────────────── */
  .stats{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}
  .stat{background:var(--white);border:1px solid #E5E7EB;border-radius:10px;padding:14px 18px;flex:1;min-width:110px}
  .stat .val{font-size:26px;font-weight:700;color:var(--navy)}
  .stat .lbl{font-size:11px;color:var(--mid);margin-top:3px}
  .stat.risk .val{color:var(--red)}.stat.savings .val{color:var(--green)}

  /* ── TABLE ───────────────────────────────────────────────── */
  table{width:100%;border-collapse:collapse;font-size:13px}
  th{text-align:left;padding:9px 11px;background:#F9FAFB;border-bottom:2px solid #E5E7EB;color:var(--mid);font-size:11px;text-transform:uppercase;white-space:nowrap}
  td{padding:9px 11px;border-bottom:1px solid #F3F4F6;vertical-align:middle}
  tr:hover td{background:#FAFAFA}

  /* ── BADGES ──────────────────────────────────────────────── */
  .badge{display:inline-block;padding:2px 8px;border-radius:20px;font-size:11px;font-weight:600}
  .badge-pending{background:#FEF9C3;color:#92400E}
  .badge-processing{background:#DBEAFE;color:#1E40AF}
  .badge-analyzed{background:#D1FAE5;color:#065F46}
  .badge-error{background:#FEE2E2;color:#991B1B}
  .badge-admin{background:#EDE9FE;color:#5B21B6}
  .badge-editor{background:#D1FAE5;color:#065F46}
  .badge-user{background:#F3F4F6;color:#374151}
  .badge-active{background:#D1FAE5;color:#065F46}
  .badge-inactive{background:#FEE2E2;color:#991B1B}

  /* ── PROJECTS ────────────────────────────────────────────── */
  .project-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px;margin-bottom:18px}
  .project-card{background:var(--white);border:1px solid #E5E7EB;border-radius:10px;padding:16px;transition:.15s;border-top:4px solid var(--teal)}
  .project-card:hover{box-shadow:0 4px 12px rgba(0,0,0,.08);transform:translateY(-1px)}
  .project-card .pc-name{font-size:14px;font-weight:600;color:var(--navy);margin-bottom:4px}
  .project-card .pc-desc{font-size:12px;color:var(--mid);margin-bottom:10px;min-height:16px}
  .project-card .pc-meta{font-size:11px;color:var(--mid)}
  .project-card .pc-actions{display:flex;gap:6px;margin-top:10px}

  /* ── UPLOAD ──────────────────────────────────────────────── */
  #dropZone{border:2px dashed #D1D5DB;border-radius:10px;padding:36px;text-align:center;cursor:pointer;transition:.2s;background:#FAFAFA}
  #dropZone:hover,#dropZone.dragover{border-color:var(--teal);background:#F0FDF4}
  #dropZone .icon{font-size:38px;margin-bottom:8px}
  #dropZone p{color:var(--mid);font-size:13px}

  /* ── ANOMALY ─────────────────────────────────────────────── */
  .anomaly{border-left:4px solid var(--gold);padding:11px 14px;background:#FFFBEB;border-radius:0 8px 8px 0;margin-bottom:10px}
  .anomaly.high{border-left-color:var(--red);background:#FEF2F2}
  .anomaly .a-type{font-size:10px;font-weight:700;text-transform:uppercase;color:var(--gold);margin-bottom:3px}
  .anomaly.high .a-type{color:var(--red)}
  .anomaly .a-title{font-weight:600;color:var(--navy);margin-bottom:3px;font-size:13px}
  .anomaly .a-evidence{font-size:12px;color:var(--mid);line-height:1.5}
  .risk-bar{height:9px;border-radius:5px;background:#E5E7EB;overflow:hidden;margin:7px 0}
  .risk-fill{height:100%;border-radius:5px;transition:width .6s}

  /* ── AUTH ────────────────────────────────────────────────── */
  #authOverlay{position:fixed;inset:0;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center;z-index:999}
  #authBox{background:var(--white);width:380px;border-radius:14px;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.3)}
  #authBox .auth-header{background:var(--navy);padding:24px;text-align:center}
  #authLogoImg{max-width:160px;max-height:70px;object-fit:contain;margin-bottom:10px;display:none}
  #authBox .auth-header h2{color:var(--white);font-size:19px;font-weight:700}
  #authBox .auth-header p{color:#93C5FD;font-size:12px;margin-top:3px}
  #authBox .auth-body{padding:22px}
  #authBox .auth-tabs{display:flex;margin-bottom:18px}
  #authBox .auth-tabs button{flex:1;padding:7px;background:var(--light);border:none;cursor:pointer;font-size:13px;transition:.15s;font-family:inherit}
  #authBox .auth-tabs button.active{background:var(--teal);color:var(--white)}
  #authBox .auth-tabs button:first-child{border-radius:7px 0 0 7px}
  #authBox .auth-tabs button:last-child{border-radius:0 7px 7px 0}
  .err{color:var(--red);font-size:12px;margin-top:7px;display:none}
  .hint{font-size:11px;color:var(--mid);margin-top:6px;text-align:center}

  /* ── MODALS ──────────────────────────────────────────────── */
  .modal-backdrop{position:fixed;inset:0;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center;z-index:800}
  .modal{background:var(--white);border-radius:12px;padding:24px;width:500px;max-width:96vw;max-height:92vh;overflow-y:auto;box-shadow:0 20px 60px rgba(0,0,0,.2)}
  .modal h2{margin-bottom:18px;font-size:16px;color:var(--navy)}
  .modal-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:18px;padding-top:14px;border-top:1px solid #F3F4F6}

  /* ── VIEWER ──────────────────────────────────────────────── */
  #viewerOverlay{position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:900;display:none;flex-direction:column}
  #viewerOverlay.open{display:flex}
  #viewerBar{background:var(--navy);padding:10px 18px;display:flex;align-items:center;justify-content:space-between;flex-shrink:0}
  #viewerBar span{color:#fff;font-size:13px}
  #viewerFrame{flex:1;border:none;background:#525659}
  #viewerImg{max-width:100%;max-height:100%;object-fit:contain;margin:auto;display:block}

  /* ── LOG CONSOLE ─────────────────────────────────────────── */
  #logConsole{background:#0d1117;border-radius:8px;padding:0;overflow:hidden;font-family:'IBM Plex Mono',monospace;font-size:11px;line-height:1.6;height:420px;display:flex;flex-direction:column}
  #logConsoleBar{background:#161b22;padding:8px 14px;display:flex;align-items:center;justify-content:space-between;flex-shrink:0;border-bottom:1px solid #30363d}
  #logConsoleBar span{color:#8b949e;font-size:11px}
  #logLines{flex:1;overflow-y:auto;padding:10px 14px}
  #logLines .ll{display:flex;gap:10px;margin-bottom:2px;word-break:break-all}
  #logLines .ll-ts{color:#484f58;flex-shrink:0;white-space:nowrap}
  #logLines .ll-lv{flex-shrink:0;width:52px}
  #logLines .ll-nm{color:#8b949e;flex-shrink:0;min-width:70px;max-width:100px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  #logLines .ll-msg{color:#e6edf3;flex:1}
  .lv-INFO{color:#3fb950}.lv-WARNING{color:#d29922}.lv-ERROR{color:#f85149}.lv-DEBUG{color:#484f58}.lv-CRITICAL{color:#ff7b72}
  #logFilter{display:flex;gap:6px;align-items:center}
  #logFilter select,#logFilter input{width:auto;padding:3px 8px;font-size:11px;background:#161b22;color:#8b949e;border:1px solid #30363d;border-radius:4px}

  /* ── OLLAMA STATUS ───────────────────────────────────────── */
  .ollama-card{border-radius:10px;padding:16px;margin-bottom:14px}
  .ollama-running{background:#D1FAE5;border:1px solid #6EE7B7}
  .ollama-stopped{background:#FEE2E2;border:1px solid #FCA5A5}
  .ollama-checking{background:#DBEAFE;border:1px solid #93C5FD}
  .ollama-dot{width:10px;height:10px;border-radius:50%;display:inline-block;margin-right:8px;flex-shrink:0}
  .dot-green{background:#059669;box-shadow:0 0 6px #059669}
  .dot-red{background:#DC2626}
  .dot-blue{background:#3B82F6;animation:pulse 1s infinite}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}
  .model-chip{display:inline-block;padding:2px 10px;background:rgba(0,0,0,.08);border-radius:20px;font-size:11px;margin:2px}
  .model-chip.active{background:#D1FAE5;color:#065F46;font-weight:600}

  /* ── LOG DETAIL ──────────────────────────────────────────── */
  .log-section{margin-bottom:14px}
  .log-section-title{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.6px;color:var(--mid);margin-bottom:6px}
  .log-entry{font-size:12px;line-height:1.7;color:var(--slate);background:#F9FAFB;border-radius:6px;padding:10px 14px;white-space:pre-wrap;word-break:break-word;max-height:220px;overflow-y:auto;border:1px solid #E5E7EB}
  .log-kv table{font-size:12px}
  .log-kv td{padding:3px 10px 3px 0;vertical-align:top}
  .log-kv td:first-child{color:var(--mid);white-space:nowrap;min-width:140px}

  /* ── MISC ────────────────────────────────────────────────── */
  .color-row{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}
  .color-swatch{width:26px;height:26px;border-radius:50%;cursor:pointer;border:3px solid transparent;transition:.15s}
  .color-swatch.selected{border-color:var(--navy);transform:scale(1.15)}
  .breadcrumb{font-size:12px;color:var(--mid);margin-bottom:14px;display:flex;align-items:center;gap:6px}
  .breadcrumb a{color:var(--teal);cursor:pointer}.breadcrumb a:hover{text-decoration:underline}
  .perm-legend{display:flex;gap:12px;font-size:11px;color:var(--mid);margin-bottom:14px;flex-wrap:wrap}
  .perm-legend span{display:flex;align-items:center;gap:4px}
  #toast{position:fixed;bottom:20px;right:20px;background:var(--navy);color:var(--white);
    padding:10px 18px;border-radius:8px;font-size:13px;transform:translateY(60px);
    opacity:0;transition:.3s;z-index:9999;border-left:4px solid var(--teal)}
  #toast.show{transform:translateY(0);opacity:1}
  #toast.error{border-left-color:var(--red)}
  #toast.success{border-left-color:var(--green)}
  .spin{display:inline-block;width:14px;height:14px;border:2px solid rgba(255,255,255,.3);border-top-color:var(--white);border-radius:50%;animation:spin .7s linear infinite}
  .spin-teal{border-color:rgba(14,124,123,.2);border-top-color:var(--teal)}
  @keyframes spin{to{transform:rotate(360deg)}}
  #letterPreview{white-space:pre-wrap;font-family:Georgia,serif;font-size:12px;line-height:1.8;color:var(--slate);background:#FAFAFA;border:1px solid #E5E7EB;border-radius:8px;padding:18px;max-height:360px;overflow-y:auto}
  /* Tooltips — rendered by JS so they work on dynamically injected HTML */
  #_tip{position:fixed;background:#1E293B;color:#fff;font-size:11px;padding:5px 10px;border-radius:5px;pointer-events:none;z-index:99999;max-width:240px;text-align:center;line-height:1.4;display:none;white-space:normal}
  .empty{text-align:center;padding:44px 20px;color:var(--mid)}
  .empty .ico{font-size:44px;margin-bottom:10px}
  .empty p{font-size:13px}
  .action-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .logo-preview{max-width:200px;max-height:80px;object-fit:contain;border:1px solid #E5E7EB;border-radius:6px;padding:6px;background:#fff;display:block;margin-top:6px}
</style>
</head>
<body>

<!-- SPLASH SCREEN: always shown on load, hidden after auth check -->
<div id="splash" style="display:flex">
  <img id="splashLogo" src="" alt="Logo">
  <div id="splashText">Consumer <span>Medical AI</span></div>
  <div id="splashTagline">Open-Source Patient Billing Intelligence</div>
  <div id="splashSpinner"></div>
</div>

<!-- FULL-SCREEN VIEWER -->
<div id="viewerOverlay">
  <div id="viewerBar">
    <span id="viewerTitle">Viewing Bill</span>
    <button class="btn btn-outline btn-sm" style="color:#fff;border-color:rgba(255,255,255,.3)" onclick="closeViewer()">✕ Close</button>
  </div>
  <iframe id="viewerFrame" style="display:none"></iframe>
  <img id="viewerImg" style="display:none;padding:20px">
</div>

<header>
  <div style="display:flex;align-items:center;gap:12px">
    <img id="headerLogo" src="" alt="Logo">
    <div class="brand" id="headerText">Consumer <span>Medical AI</span></div>
  </div>
  <div style="display:flex;align-items:center;gap:10px">
    <span id="userBadge"></span>
    <span id="roleBadge"></span>
    <button class="btn btn-outline btn-sm" onclick="logout()" data-tip="Sign out and return to login" style="color:#fff;border-color:rgba(255,255,255,.3)">Logout</button>
  </div>
</header>

<div id="app">
  <aside>
    <div class="nav-section">Main</div>
    <a onclick="showPage('dashboard')" data-tip="View summary stats and recent bills" id="sb-dashboard" class="active"><span class="ico">📊</span>Dashboard</a>
    <a onclick="showPage('projects')" data-tip="Organise bills into projects"  id="sb-projects"><span class="ico">📁</span>Projects</a>
    <a onclick="showPage('upload')" id="sb-upload" data-tip="Upload a medical bill image or PDF for AI analysis"><span class="ico">📤</span>Upload Bill</a>
    <a onclick="showPage('manual')" id="sb-manual" data-tip="Enter a bill manually without scanning"><span class="ico">✏️</span>Manual Entry</a>
    <a onclick="showPage('bills')" id="sb-bills" data-tip="View and manage all uploaded bills"><span class="ico">🧾</span>All Bills</a>
    <div class="nav-section">Tools</div>
    <a onclick="showPage('letters')" id="sb-letters" data-tip="Generate AI-written insurance appeal letters"><span class="ico">✉️</span>Letters</a>
    <a onclick="showPage('all-letters')" id="sb-all-letters" data-tip="View, edit and delete all generated letters"><span class="ico">📬</span>All Letters</a>
    <div class="nav-section">System</div>
    <a onclick="showPage('settings')" id="sb-settings" data-tip="Configure system settings and view logs"><span class="ico">⚙️</span>Settings & Logs</a>
    <a onclick="showPage('admin')"     id="sb-admin" style="display:none"><span class="ico">🛡️</span>Administration</a>
    <a onclick="confirmShutdown()"     id="sb-shutdown" style="display:none" data-tip="Shut down the Consumer Medical AI server"><span class="ico">⏹️</span>Shutdown Server</a>
  </aside>

  <main>

    <!-- DASHBOARD -->
    <div id="page-dashboard" class="page active">
      <h1>Dashboard</h1>
      <div class="stats">
        <div class="stat"><div class="val" id="ds-total">—</div><div class="lbl">Bills Uploaded</div></div>
        <div class="stat"><div class="val" id="ds-analyzed">—</div><div class="lbl">Analysed</div></div>
        <div class="stat savings"><div class="val" id="ds-savings">—</div><div class="lbl">Potential Savings</div></div>
        <div class="stat risk"><div class="val" id="ds-anomalies">—</div><div class="lbl">Issues Found</div></div>
        <div class="stat"><div class="val" id="ds-projects">—</div><div class="lbl">Projects</div></div>
      </div>
      <div class="card">
        <div class="card-title">Recent Bills</div>
        <div id="recentBills"><div class="empty"><div class="ico">📋</div><p>No bills uploaded yet.</p></div></div>
      </div>
    </div>

    <!-- PROJECTS -->
    <div id="page-projects" class="page">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:18px">
        <h1 style="margin:0">📁 Projects</h1>
        <button class="btn btn-primary" onclick="openNewProjectModal()">+ New Project</button>
      </div>
      <div id="projectGrid" class="project-grid"></div>
      <div id="projectBillsPanel" style="display:none">
        <div class="breadcrumb"><a onclick="closeProjectPanel()">Projects</a> › <span id="projectPanelName"></span></div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px">
          <h2 id="projectPanelTitle" style="margin:0"></h2>
          <div class="action-bar">
            <button class="btn btn-outline btn-sm" onclick="openUploadInProject()">+ Upload Bill</button>
            <button class="btn btn-outline btn-sm" onclick="openEditProjectModal()">✏️ Edit</button>
            <button class="btn btn-danger btn-sm" onclick="deleteCurrentProject()">🗑 Delete</button>
          </div>
        </div>
        <p id="projectPanelDesc" style="font-size:13px;color:var(--mid);margin-bottom:14px"></p>
        <div class="card" style="padding:0;overflow:hidden"><div id="projectBillsTable"></div></div>
        <div class="card" style="margin-top:16px">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
            <div class="card-title" style="margin:0">✉️ Appeal Letters in this Project</div>
          </div>
          <div id="projectLettersList"><p style="color:var(--mid);font-size:13px">Select a project to view letters.</p></div>
        </div>
      </div>
    </div>

    <!-- UPLOAD -->
    <div id="page-upload" class="page">
      <h1>Upload Medical Bill</h1>
      <div class="card">
        <div class="form-row">
          <label>Assign to Project (optional)</label>
          <select id="uploadProjectId"><option value="">— No project —</option></select>
        </div>
        <div id="dropZone" onclick="document.getElementById('fileInput').click()"
             ondragover="event.preventDefault();this.classList.add('dragover')"
             ondragleave="this.classList.remove('dragover')"
             ondrop="handleDrop(event)">
          <div class="icon">📄</div>
          <p><strong>Click to browse</strong> or drag & drop your bill here</p>
          <p style="margin-top:5px;font-size:11px">Supports: PDF, PNG, JPG, TIFF, BMP</p>
        </div>
        <input type="file" id="fileInput" style="display:none" accept=".pdf,.png,.jpg,.jpeg,.tiff,.tif,.bmp" onchange="handleFileSelect(this)">
        <div id="uploadStatus" style="margin-top:12px;display:none">
          <div style="display:flex;align-items:center;gap:10px">
            <div class="spin spin-teal"></div>
            <span id="uploadMsg" style="font-size:13px;color:var(--mid)">Uploading…</span>
          </div>
          <div style="margin-top:7px;background:#E5E7EB;border-radius:4px;height:4px;overflow:hidden">
            <div id="uploadBar" style="width:0%;height:100%;background:var(--teal);transition:width .3s"></div>
          </div>
        </div>
      </div>
      <div class="card" id="uploadResult" style="display:none">
        <div class="card-title">Upload Complete</div>
        <p style="font-size:13px;color:var(--mid)" id="uploadResultMsg"></p>
        <div style="margin-top:10px;display:flex;gap:8px">
          <button class="btn btn-primary" onclick="showPage('bills')">View All Bills</button>
          <button class="btn btn-outline" onclick="resetUpload()">Upload Another</button>
        </div>
      </div>
    </div>

    <!-- BILLS LIST -->
    <!-- MANUAL BILL ENTRY -->
    <div id="page-manual" class="page">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:18px">
        <h1 style="margin:0">✏️ Manual Bill Entry</h1>
        <button class="btn btn-outline" onclick="showPage('bills')">← Back to Bills</button>
      </div>
      <div class="card">
        <div class="card-title">Provider & Date</div>
        <div class="form-row half">
          <div><label>Provider Name</label><input id="mb-provider" type="text" placeholder="Hospital or clinic name"></div>
          <div><label>Date of Service</label><input id="mb-date" type="date"></div>
        </div>
        <div class="form-row half">
          <div><label>Project (optional)</label><select id="mb-project"><option value="">— No Project —</option></select></div>
          <div><label>Notes</label><input id="mb-notes" type="text" placeholder="Any notes about this bill"></div>
        </div>
      </div>
      <div class="card">
        <div class="card-title">Totals</div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">
          <div><label>Total Charged ($)</label><input id="mb-charged" type="number" step="0.01" min="0" placeholder="0.00"></div>
          <div><label>Insurance Paid ($)</label><input id="mb-covered" type="number" step="0.01" min="0" placeholder="0.00"></div>
          <div><label>Patient Owes ($)</label><input id="mb-owed" type="number" step="0.01" min="0" placeholder="0.00"></div>
        </div>
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
          <div class="card-title" style="margin:0">Line Items (Services)</div>
          <button class="btn btn-outline btn-sm" onclick="addManualLineItem()">+ Add Line Item</button>
        </div>
        <div id="mb-lineitems"></div>
        <div id="mb-noitems" style="color:var(--mid);font-size:13px;padding:8px 0">No line items yet. Click "+ Add Line Item" to add services.</div>
      </div>
      <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:4px">
        <button class="btn btn-outline" onclick="showPage('bills')">Cancel</button>
        <button class="btn btn-primary" onclick="submitManualBill()">💾 Save Bill</button>
      </div>
    </div>

    <!-- ALL BILLS -->
    <div id="page-bills" class="page">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:18px">
        <h1 style="margin:0">All Bills</h1>
        <div style="display:flex;gap:8px">
          <button class="btn btn-outline" onclick="showPage('manual')" data-tip="Enter a bill by hand — no scan needed">✏️ Manual Entry</button>
          <button class="btn btn-primary" onclick="showPage('upload')" data-tip="Upload a PDF or image to scan with OCR + AI">+ Upload Bill</button>
        </div>
      </div>
      <div class="card" style="margin-bottom:12px;padding:12px 16px">
        <div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap">
          <div style="flex:1;min-width:160px"><label style="margin-bottom:3px">Filter by Project</label>
            <select id="billsProjectFilter" onchange="loadBills()"><option value="">All Bills</option></select></div>
          <div style="flex:1;min-width:140px"><label style="margin-bottom:3px">Filter by Status</label>
            <select id="billsStatusFilter" onchange="loadBills()">
              <option value="">All Statuses</option><option value="pending">Pending</option>
              <option value="processing">Processing</option><option value="analyzed">Analyzed</option>
              <option value="error">Error</option></select></div>
        </div>
      </div>
      <div class="card" style="padding:0;overflow:hidden">
        <div id="billsTable"><div class="empty"><div class="ico">🧾</div><p>No bills yet.</p></div></div>
      </div>
    </div>

    <!-- EDIT BILL -->
    <div id="page-edit-bill" class="page">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:18px">
        <h1 style="margin:0" id="editBillTitle">✏️ Edit Bill</h1>
        <button class="btn btn-outline" onclick="showPage('dashboard')" data-tip="Return to dashboard">← Dashboard</button>
      </div>
      <div class="card">
        <div class="card-title">Provider & Date</div>
        <div class="form-row half">
          <div><label>Provider Name</label><input id="eb-provider" type="text" placeholder="Hospital or clinic name"></div>
          <div><label>Date of Service</label><input id="eb-date" type="date"></div>
        </div>
        <div class="form-row half">
          <div><label>Project</label><select id="eb-project"><option value="">— No Project —</option></select></div>
          <div></div>
        </div>
      </div>
      <div class="card">
        <div class="card-title">Totals</div>
        <div class="form-row" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">
          <div><label>Total Charged ($)</label><input id="eb-charged" type="number" step="0.01" min="0" placeholder="0.00"></div>
          <div><label>Insurance Paid ($)</label><input id="eb-covered" type="number" step="0.01" min="0" placeholder="0.00"></div>
          <div><label>Patient Owes ($)</label><input id="eb-owed" type="number" step="0.01" min="0" placeholder="0.00"></div>
        </div>
      </div>
      <div class="card" id="eb-ocr-card" style="display:none">
        <div class="card-title">OCR Extracted Data <span style="font-size:12px;color:var(--mid);font-weight:400">(read-only — raw scan output)</span></div>
        <pre id="eb-raw-text" style="font-size:11px;color:var(--mid);white-space:pre-wrap;max-height:200px;overflow-y:auto;background:#f8fafc;padding:10px;border-radius:6px;margin:0"></pre>
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
          <div class="card-title" style="margin:0">Line Items</div>
          <button class="btn btn-outline btn-sm" onclick="addEditLineItem()">+ Add Line Item</button>
        </div>
        <div id="eb-lineitems"></div>
        <div id="eb-noitems" style="color:var(--mid);font-size:13px;padding:8px 0">No line items. Click "+ Add Line Item" to add.</div>
      </div>
      <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:4px">
        <button class="btn btn-outline" id="ebCancelBtn" onclick="showPage('dashboard')" data-tip="Discard changes">Cancel</button>
        <button class="btn btn-primary" onclick="saveEditBill()" id="saveEditBtn">💾 Save Changes</button>
      </div>
      <input type="hidden" id="eb-bill-id">
    </div>

    <!-- ANALYSIS DETAIL -->
    <div id="page-analysis" class="page">
      <div class="breadcrumb" id="analysisBreadcrumb"></div>
      <div id="analysisContent"><div class="empty"><div class="ico">🔍</div><p>Select a bill to view its analysis.</p></div></div>
    </div>

    <!-- LETTERS -->
    <div id="page-letters" class="page">
      <h1>Appeal Letters</h1>
      <div class="card">
        <div class="card-title">Generate New Appeal Letter</div>
        <div class="form-row">
          <label>Select Bill (analyzed bills only)</label>
          <select id="letterBillId"><option value="">— loading… —</option></select>
        </div>
        <div id="letterNoBillsMsg" style="display:none;font-size:12px;color:var(--gold);margin-bottom:10px;padding:8px 12px;background:#FFFBEB;border-radius:6px">
          ⚠️ No analyzed bills found. Upload and wait for analysis before generating a letter.
        </div>
        <div class="form-row half">
          <div><label>Your Full Name</label><input id="letterPatientName" type="text" placeholder="Jane Smith" data-tip="Your full name as it appears on the insurance policy"></div>
          <div><label>Letter Type</label>
            <select id="letterType" data-tip="Choose the type of dispute letter to generate">
              <option value="insurance_appeal">Insurance Appeal</option>
              <option value="provider_dispute">Provider Billing Dispute</option>
              <option value="no_surprises_act">No Surprises Act Dispute</option>
            </select></div>
        </div>
        <div class="form-row half">
          <div><label>Output Format</label>
            <select id="letterFmt" data-tip="Download as PDF or editable Word document"><option value="pdf">PDF</option><option value="docx">Word Document</option></select></div>
          <div><label>Associate with Project <span style="font-size:11px;color:var(--mid)">(optional)</span></label>
            <select id="letterProjectId" data-tip="Save this letter under a project for easy retrieval"><option value="">— No Project —</option></select></div>
        </div>
        <button class="btn btn-primary" onclick="generateLetter()" id="genLetterBtn" data-tip="Generate an AI-written appeal letter based on the detected billing anomalies">✉️ Generate Appeal Letter</button>
      </div>
      <div id="letterResult" style="display:none">
        <div class="card">
          <div class="card-title">Letter Ready</div>
          <div id="letterPreview"></div>
          <div style="margin-top:12px"><a id="letterDownloadLink" class="btn btn-primary">⬇ Download Letter</a></div>
        </div>
      </div>
    </div>

    <!-- ALL LETTERS -->
    <div id="page-all-letters" class="page">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:18px">
        <h1>📬 All Letters</h1>
        <button class="btn btn-outline btn-sm" onclick="loadAllLetters()">🔄 Refresh</button>
      </div>
      <div id="allLettersContainer">
        <p style="color:var(--mid)">Loading…</p>
      </div>
    </div>

    <!-- LETTER EDIT MODAL -->
    <div id="letterEditModal" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:3000;align-items:center;justify-content:center">
      <div style="background:#fff;border-radius:12px;width:min(860px,96vw);max-height:90vh;display:flex;flex-direction:column;overflow:hidden">
        <div style="padding:16px 20px;border-bottom:1px solid #E2E8F0;display:flex;justify-content:space-between;align-items:center">
          <b id="letterEditTitle" style="font-size:15px">Edit Letter</b>
          <button onclick="closeLeterEdit()" style="background:none;border:none;font-size:20px;cursor:pointer;color:var(--mid)">✕</button>
        </div>
        <div style="padding:16px 20px;overflow-y:auto;flex:1">
          <textarea id="letterEditContent" style="width:100%;min-height:420px;font-family:Georgia,serif;font-size:13px;line-height:1.6;border:1px solid #CBD5E1;border-radius:6px;padding:12px;resize:vertical"></textarea>
        </div>
        <div style="padding:12px 20px;border-top:1px solid #E2E8F0;display:flex;gap:8px;justify-content:flex-end">
          <button class="btn btn-outline" onclick="closeLeterEdit()">Cancel</button>
          <button class="btn btn-primary" onclick="saveLetterEdit()" id="saveLetterEditBtn">💾 Save Changes</button>
        </div>
      </div>
    </div>

    <!-- SETTINGS & LOGS -->
    <div id="page-settings" class="page">
      <h1>⚙️ Settings & Logs</h1>
      <div style="display:flex;gap:8px;margin-bottom:18px;flex-wrap:wrap">
        <button class="btn btn-primary"  id="stab-status"  onclick="showSettingsTab('status')">System Status</button>
        <button class="btn btn-outline"  id="stab-ollama"  onclick="showSettingsTab('ollama')">🤖 Ollama</button>
        <button class="btn btn-outline"  id="stab-logs"    onclick="showSettingsTab('logs')">📋 Live Logs</button>
        <button class="btn btn-outline"  id="stab-account" onclick="showSettingsTab('account')">👤 Account</button>
      </div>

      <!-- Status tab -->
      <div id="stab-status-panel">
        <div class="card"><div class="card-title">System Status</div><div id="sysStatus"><p style="color:var(--mid);font-size:13px">Checking…</p></div></div>
      </div>

      <!-- Ollama tab -->
      <div id="stab-ollama-panel" style="display:none">
        <div id="ollamaStatusCard" class="ollama-card ollama-checking">
          <div style="display:flex;align-items:center;margin-bottom:8px">
            <span class="ollama-dot dot-blue"></span>
            <strong id="ollamaStatusTitle">Checking Ollama…</strong>
            <button class="btn btn-outline btn-sm" style="margin-left:auto" onclick="loadOllamaStatus()">↻ Refresh</button>
          </div>
          <div id="ollamaStatusBody" style="font-size:12px;color:var(--mid)"></div>
        </div>
        <div class="card">
          <div class="card-title">About Ollama</div>
          <p style="font-size:13px;color:var(--mid);line-height:1.7">
            Ollama runs LLM inference locally on your CPU. It powers bill field extraction and analysis explanations.<br><br>
            <strong>Start Ollama:</strong> <code style="background:#F3F4F6;padding:2px 6px;border-radius:4px">ollama serve</code><br>
            <strong>Pull model:</strong> <code style="background:#F3F4F6;padding:2px 6px;border-radius:4px">ollama pull phi3</code>
          </p>
        </div>
      </div>

      <!-- Logs tab -->
      <div id="stab-logs-panel" style="display:none">
        <div class="card" style="padding:0;overflow:hidden">
          <div id="logConsole">
            <div id="logConsoleBar">
              <div id="logFilter">
                <span style="color:#8b949e;margin-right:4px">Filter:</span>
                <select id="logLevelFilter" onchange="applyLogFilter()">
                  <option value="">ALL</option><option value="INFO">INFO</option>
                  <option value="WARNING">WARN</option><option value="ERROR">ERROR</option>
                </select>
                <input id="logSearchFilter" type="text" placeholder="search…" oninput="applyLogFilter()" style="width:120px">
              </div>
              <div style="display:flex;gap:8px;align-items:center">
                <span id="logCount" style="color:#484f58">0 lines</span>
                <button class="btn btn-ghost btn-sm" style="color:#8b949e" onclick="clearLogDisplay()">Clear</button>
                <label style="color:#8b949e;margin:0;display:flex;align-items:center;gap:4px;cursor:pointer;font-weight:400">
                  <input type="checkbox" id="logAutoScroll" checked style="width:auto"> Auto-scroll
                </label>
              </div>
            </div>
            <div id="logLines"></div>
          </div>
        </div>
      </div>

      <!-- CPT tab -->


      <!-- Account tab -->
      <div id="stab-account-panel" style="display:none">
        <div class="card"><div class="card-title">Account</div><div id="accountInfo"></div></div>
      </div>
    </div>

    <!-- ADMIN -->
    <div id="page-admin" class="page">
      <h1>🛡️ Administration</h1>
      <div style="display:flex;gap:8px;margin-bottom:18px;flex-wrap:wrap">
        <button class="btn btn-primary"  id="adminTab-users"    onclick="showAdminTab('users')">👥 Users</button>
        <button class="btn btn-outline"  id="adminTab-branding" onclick="showAdminTab('branding')">🎨 Branding</button>
        <button class="btn btn-outline"  id="adminTab-system"   onclick="showAdminTab('system')">⚙️ System</button>
        <button class="btn btn-outline"  id="adminTab-cpt"      onclick="showAdminTab('cpt')">💊 CPT Codes</button>
      </div>

      <div id="admin-tab-users">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
          <h2 style="margin:0">User Management</h2>
          <button class="btn btn-primary" onclick="openNewUserModal()">+ Add User</button>
        </div>
        <div class="perm-legend">
          <span><span class="badge badge-admin">admin</span> Full system access + user management</span>
          <span><span class="badge badge-editor">editor</span> Edit content, generate letters</span>
          <span><span class="badge badge-user">user</span> Upload and view bills</span>
        </div>
        <div class="card" style="padding:0;overflow:hidden">
          <div id="usersTable"><div class="empty"><div class="ico">👥</div><p>Loading…</p></div></div>
        </div>
      </div>

      <div id="admin-tab-branding" style="display:none">
        <div class="card">
          <div class="card-title">Logo & Branding</div>
          <div class="form-row">
            <label>Application Name</label>
            <input id="brand-text" type="text" placeholder="Consumer Medical AI">
          </div>
          <div class="form-row">
            <label>Tagline (shown on login screen)</label>
            <input id="brand-tagline" type="text" placeholder="Open-Source Patient Billing Intelligence">
          </div>
          <div class="form-row">
            <label>Upload Logo Image (PNG, JPG, SVG — shown in header &amp; login)</label>
            <input type="file" id="logoFileInput" accept=".png,.jpg,.jpeg,.svg,.gif,.webp" onchange="handleLogoUpload(this)" style="padding:6px">
            <div id="logoPreviewContainer" style="margin-top:8px;display:none">
              <img id="logoPreview" class="logo-preview" src="" alt="Logo preview">
              <button class="btn btn-danger btn-sm" style="margin-top:6px" onclick="removeLogo()">Remove Logo</button>
            </div>
          </div>
          <button class="btn btn-primary" onclick="saveBranding()">💾 Save Branding</button>
        </div>
      </div>

      <div id="admin-tab-system" style="display:none">
        <h2>System Information</h2>
        <div id="adminSystemInfo" class="card"><p style="color:var(--mid);font-size:13px">Loading…</p></div>
      </div>

      <div id="admin-tab-cpt" style="display:none">
        <h2>💊 CPT Code Database</h2>
        <div id="cptStatusCard" class="card">
          <div class="card-title">Database Status</div>
          <div id="cptStatusBody"><p style="color:var(--mid);font-size:13px">Loading…</p></div>
        </div>
        <div class="card">
          <div class="card-title">About CPT Data</div>
          <p style="font-size:13px;color:var(--mid);line-height:1.8">
            CPT codes are downloaded from the <strong>CMS Medicare Physician Fee Schedule (MPFS)</strong>
            and the <strong>CMS Clinical Lab Fee Schedule</strong> — both publicly available,
            no API key required. The bundled fallback covers 90+ of the most common codes
            so anomaly detection works immediately even without internet access.<br><br>
            Data refreshes automatically every <strong>7 days</strong>.
          </p>
          <div style="margin-top:14px">
            <button class="btn btn-primary" onclick="refreshCptDb()" id="cptRefreshBtn"
              data-tip="Download latest CPT codes and Medicare pricing from CMS">
              ⬇ Download Fresh CPT Data from CMS
            </button>
          </div>
        </div>
      </div>
    </div>

  </main>
</div>

<div id="toast"></div>

<!-- ═══ MODALS ═══════════════════════════════════════════════════════════ -->
<div id="projectModal" class="modal-backdrop" style="display:none">
  <div class="modal">
    <h2 id="projectModalTitle">New Project</h2>
    <div class="form-row"><label>Project Name *</label>
      <input id="pm-name" type="text" placeholder="e.g. Hospital Visit 2024" onkeydown="if(event.key==='Enter')saveProject()"></div>
    <div class="form-row"><label>Description</label>
      <textarea id="pm-desc" rows="2" placeholder="Optional notes"></textarea></div>
    <div class="form-row"><label>Colour</label><div class="color-row" id="colorPicker"></div></div>
    <div class="modal-actions">
      <button class="btn btn-outline" onclick="closeModal('projectModal')">Cancel</button>
      <button class="btn btn-primary" id="saveProjectBtn" onclick="saveProject()">Create Project</button>
    </div>
  </div>
</div>

<div id="userModal" class="modal-backdrop" style="display:none">
  <div class="modal">
    <h2 id="userModalTitle">Add User</h2>
    <div class="form-row half">
      <div><label>Full Name</label><input id="um-name" type="text" placeholder="Jane Smith"></div>
      <div><label>Email *</label><input id="um-email" type="email" placeholder="jane@example.com"></div>
    </div>
    <div class="form-row half">
      <div><label>Password <span id="um-pwd-hint" style="font-weight:400;color:var(--mid)">(min 8 chars)</span></label>
        <input id="um-password" type="password" placeholder="••••••••"></div>
      <div><label>Role *</label>
        <select id="um-role">
          <option value="user">User — basic access</option>
          <option value="editor">Editor — edit &amp; generate</option>
          <option value="admin">Admin — full access</option>
        </select></div>
    </div>
    <div class="form-row"><label>Status</label>
      <select id="um-active"><option value="true">Active</option><option value="false">Inactive</option></select></div>
    <div class="err" id="userModalErr"></div>
    <div class="modal-actions">
      <button class="btn btn-outline" onclick="closeModal('userModal')">Cancel</button>
      <button class="btn btn-primary" id="saveUserBtn" onclick="saveUser()">Add User</button>
    </div>
  </div>
</div>

<div id="assignModal" class="modal-backdrop" style="display:none">
  <div class="modal">
    <h2>Move Bill to Project</h2>
    <div class="form-row"><label>Select Project</label>
      <select id="assignProjectId"><option value="">— No Project (unassign) —</option></select></div>
    <div class="modal-actions">
      <button class="btn btn-outline" onclick="closeModal('assignModal')">Cancel</button>
      <button class="btn btn-primary" onclick="confirmAssignProject()">Move Bill</button>
    </div>
  </div>
</div>

<div id="logModal" class="modal-backdrop" style="display:none">
  <div class="modal" style="width:700px">
    <h2>📋 Analysis Log — <span id="logModalTitle" style="font-weight:400;color:var(--mid)"></span></h2>
    <div id="logModalBody"></div>
    <div class="modal-actions">
      <button class="btn btn-outline" onclick="closeModal('logModal')">Close</button>
    </div>
  </div>
</div>

<!-- AUTH OVERLAY -->
<div id="authOverlay" style="display:none">
  <div id="authBox">
    <div class="auth-header">
      <img id="authLogoImg" src="" alt="Logo">
      <h2 id="authTitle">🏥 Consumer Medical AI</h2>
      <p id="authTagline">Open-Source Patient Billing Intelligence</p>
    </div>
    <div class="auth-body">
      <div class="auth-tabs">
        <button class="active" onclick="showTab('login')">Login</button>
        <button onclick="showTab('register')">Register</button>
      </div>
      <div id="loginForm">
        <div class="form-row"><label>Email</label>
          <input id="loginEmail" type="email" placeholder="you@example.com"></div>
        <div class="form-row"><label>Password</label>
          <input id="loginPwd" type="password" placeholder="Password" onkeydown="if(event.key==='Enter')doLogin()"></div>
        <button class="btn btn-primary" style="width:100%" onclick="doLogin()">Sign In</button>
        <p class="hint">Demo: admin@consumermedicalai.local / admin1234</p>
        <div class="err" id="loginErr"></div>
      </div>
      <div id="registerForm" style="display:none">
        <div class="form-row"><label>Full Name</label><input id="regName" type="text" placeholder="Your name"></div>
        <div class="form-row"><label>Email</label><input id="regEmail" type="email" placeholder="you@example.com"></div>
        <div class="form-row"><label>Password</label><input id="regPwd" type="password" placeholder="Password (min 8 chars)"></div>
        <button class="btn btn-primary" style="width:100%" onclick="doRegister()">Create Account</button>
        <div class="err" id="regErr"></div>
      </div>
    </div>
  </div>
</div>

<script>
// ═══════════════════════════════════════════════════════════════════════════
// STATE
// ═══════════════════════════════════════════════════════════════════════════
const API = '';
let token = '';  // always start logged out — cleared again in onload
let currentUser = null;
let bills = [], projects = [];
let editingProjectId = null, editingUserId = null, assigningBillId = null;
let _logSSE = null, _allLogEntries = [], _ollamaInterval = null;

const PROJECT_COLORS = ['#0E7C7B','#0B2545','#059669','#7C3AED','#EA580C','#DC2626','#B7791F','#0891B2','#DB2777','#65A30D'];

// ═══════════════════════════════════════════════════════════════════════════
// TOOLTIP ENGINE (event delegation — works on dynamically rendered HTML)
// ═══════════════════════════════════════════════════════════════════════════
(function() {
  const tip = document.createElement('div');
  tip.id = '_tip';
  document.body.appendChild(tip);
  let _tid = null;
  document.addEventListener('mouseover', function(e) {
    const el = e.target.closest('[data-tip]');
    if (!el) return;
    clearTimeout(_tid);
    _tid = setTimeout(function() {
      tip.textContent = el.getAttribute('data-tip');
      tip.style.display = 'block';
      const r = el.getBoundingClientRect();
      let left = r.left + r.width/2 - tip.offsetWidth/2;
      let top  = r.top - tip.offsetHeight - 8 + window.scrollY;
      if (left < 6) left = 6;
      if (left + tip.offsetWidth > window.innerWidth - 6) left = window.innerWidth - tip.offsetWidth - 6;
      if (top < window.scrollY + 6) top = r.bottom + 8 + window.scrollY;
      tip.style.left = left + 'px';
      tip.style.top  = top + 'px';
    }, 350);
  });
  document.addEventListener('mouseout', function(e) {
    if (!e.target.closest('[data-tip]')) return;
    clearTimeout(_tid);
    tip.style.display = 'none';
  });
  document.addEventListener('click', function() { clearTimeout(_tid); tip.style.display='none'; });
  document.addEventListener('scroll', function() { tip.style.display='none'; }, true);
})();

// ═══════════════════════════════════════════════════════════════════════════
// BOOT
// ═══════════════════════════════════════════════════════════════════════════
function boot() {
  buildColorPicker();
  loadBranding().catch(() => {});
  var saved = '';
  try { saved = localStorage.getItem('cmai_token') || ''; } catch(e) {}
  if (saved) {
    token = saved;
    // Validate the saved token before showing the app
    apiFetch('/api/auth/me').then(async function(user) {
      currentUser = user;
      document.getElementById('authOverlay').style.display = 'none';
      hideSplash();
      await loadUser();
      await Promise.all([loadDashboard(), loadProjects()]);
    }).catch(function() {
      // Token expired or invalid — clear and show login
      token = '';
      try { localStorage.removeItem('cmai_token'); } catch(e) {}
      hideSplash();
      showAuth();
    });
    // Safety fallback: if /me never responds, show login after 6s
    setTimeout(function() {
      var splash = document.getElementById('splash');
      if (splash && splash.style.display !== 'none' &&
          !splash.hasAttribute('hidden')) {
        hideSplash(); showAuth();
      }
    }, 6000);
  } else {
    setTimeout(function() { hideSplash(); showAuth(); }, 1200);
  }
}
// Fire on both events in case one doesn't trigger
document.addEventListener('DOMContentLoaded', boot);
window.onload = boot;

function hideSplash() {
  const s = document.getElementById('splash');
  if (!s) return;
  s.style.display = 'none';
  s.style.visibility = 'hidden';
  s.style.opacity = '1';   // reset for next showSplash
  s.style.pointerEvents = 'none';
  s.setAttribute('hidden', '');
}

function showSplash() {
  const s = document.getElementById('splash');
  if (!s) return;
  s.style.display = 'flex';
  s.style.visibility = 'visible';
  s.style.opacity = '1';
  s.style.pointerEvents = '';
  s.removeAttribute('hidden');
}

function showAuth() {
  document.getElementById('authOverlay').style.display = 'flex';
}

// ═══════════════════════════════════════════════════════════════════════════
// BRANDING
// ═══════════════════════════════════════════════════════════════════════════
async function loadBranding() {
  try {
    // Short 1s timeout — branding is cosmetic, never block on it
    const cfg = await apiFetch('/api/config/public', 'GET', null, false, 1000);
    applyBranding(cfg);
  } catch(e) { /* use defaults */ }
}

function applyBranding(cfg) {
  if (!cfg) return;
  const logoUrl = cfg.logo_data_url || '';
  const text    = cfg.logo_text || 'Consumer Medical AI';
  const tagline = cfg.brand_tagline || 'Open-Source Patient Billing Intelligence';

  // Splash
  if (logoUrl) {
    const sl = document.getElementById('splashLogo');
    sl.src = logoUrl; sl.style.display = 'block';
    document.getElementById('splashText').style.display = 'none';
  } else {
    document.getElementById('splashText').innerHTML =
      text.replace(/(\s)(\S+)$/, '$1<span>$2</span>');
  }
  document.getElementById('splashTagline').textContent = tagline;

  // Header
  if (logoUrl) {
    const hl = document.getElementById('headerLogo');
    hl.src = logoUrl; hl.style.display = 'block';
    document.getElementById('headerText').style.display = 'none';
  }

  // Auth overlay
  if (logoUrl) {
    const al = document.getElementById('authLogoImg');
    al.src = logoUrl; al.style.display = 'block';
    document.getElementById('authTitle').style.display = 'none';
  } else {
    document.getElementById('authTitle').textContent = '🏥 ' + text;
  }
  document.getElementById('authTagline').textContent = tagline;
}

// ═══════════════════════════════════════════════════════════════════════════
// AUTH
// ═══════════════════════════════════════════════════════════════════════════
function showTab(t) {
  document.getElementById('loginForm').style.display    = t==='login'    ? '' : 'none';
  document.getElementById('registerForm').style.display = t==='register' ? '' : 'none';
  document.querySelectorAll('.auth-tabs button').forEach((b,i) =>
    b.classList.toggle('active', (t==='login'&&i===0)||(t==='register'&&i===1)));
}

async function doLogin() {
  const email = document.getElementById('loginEmail').value.trim();
  const pwd   = document.getElementById('loginPwd').value;
  const err   = document.getElementById('loginErr'); err.style.display = 'none';
  try {
    const fd = new FormData(); fd.append('username', email); fd.append('password', pwd);
    const r = await fetch(`${API}/api/auth/token`, {method:'POST', body:fd});
    if (!r.ok) throw new Error((await r.json()).detail || 'Login failed');
    const data = await r.json();
    token = data.access_token; localStorage.setItem('cmai_token', token);
    hideSplash(); // hide splash (shown during logout) when user logs in
    document.getElementById('authOverlay').style.display = 'none';
    await loadUser();
    await Promise.all([loadDashboard(), loadProjects()]);
  } catch(e) { err.textContent = e.message; err.style.display = 'block'; }
}

async function doRegister() {
  const err = document.getElementById('regErr'); err.style.display = 'none';
  try {
    await apiFetch('/api/auth/register', 'POST', {
      email: document.getElementById('regEmail').value,
      password: document.getElementById('regPwd').value,
      full_name: document.getElementById('regName').value,
    }, false);
    toast('Account created! Please log in.', 'success'); showTab('login');
  } catch(e) { err.textContent = e.message; err.style.display = 'block'; }
}

async function loadUser() {
  currentUser = await apiFetch('/api/auth/me');
  document.getElementById('userBadge').textContent = currentUser.full_name || currentUser.email;
  const rb = document.getElementById('roleBadge');
  rb.textContent = currentUser.role.toUpperCase(); rb.className = `role-${currentUser.role}`;
  document.getElementById('sb-admin').style.display    = currentUser.role==='admin' ? 'flex' : 'none';
  document.getElementById('sb-shutdown').style.display = currentUser.role==='admin' ? 'flex' : 'none';
  document.getElementById('accountInfo').innerHTML = `
    <div class="log-kv"><table>
      <tr><td>Name</td><td>${currentUser.full_name||'—'}</td></tr>
      <tr><td>Email</td><td>${currentUser.email}</td></tr>
      <tr><td>Role</td><td><span class="badge badge-${currentUser.role}">${currentUser.role}</span></td></tr>
      <tr><td>Account ID</td><td><code style="font-size:10px">${currentUser.id}</code></td></tr>
    </table></div>`;
}

function logout() {
  // Stop background processes immediately
  try { stopLogStream(); } catch(e) {}
  try { stopOllamaPolling(); } catch(e) {}

  // Clear auth state
  token = '';
  try { localStorage.removeItem('cmai_token'); } catch(e) {}
  currentUser = null;
  bills = []; projects = [];

  // Reset UI
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const dash = document.getElementById('page-dashboard');
  if (dash) dash.classList.add('active');
  ['userBadge','roleBadge'].forEach(id => { const el=document.getElementById(id); if(el) el.textContent=''; });
  const adm = document.getElementById('sb-admin'); if(adm) adm.style.display='none';
  const sdn = document.getElementById('sb-shutdown'); if(sdn) sdn.style.display='none';
  ['recentBills','billsTable','projectGrid'].forEach(id => { const el=document.getElementById(id); if(el) el.innerHTML=''; });
  ['ds-total','ds-analyzed','ds-savings','ds-anomalies','ds-projects'].forEach(id => {
    const el=document.getElementById(id); if(el) el.textContent='—';
  });

  // Show splash briefly then login - splash z-index lowered so auth appears on top
  showSplash();
  setTimeout(function() { showAuth(); }, 800);
}

// ═══════════════════════════════════════════════════════════════════════════
// API HELPER
// ═══════════════════════════════════════════════════════════════════════════
async function apiFetch(url, method='GET', body=null, auth=true, ms=15000) {
  const headers = {'Content-Type':'application/json'};
  if (auth && token) headers['Authorization'] = `Bearer ${token}`;
  const opts = {method, headers};
  if (body) opts.body = JSON.stringify(body);
  const ctrl = new AbortController();
  const tid  = setTimeout(() => ctrl.abort(), ms);
  try {
    const r = await fetch(API+url, {...opts, signal: ctrl.signal});
    clearTimeout(tid);
    if (!r.ok) {
      const e = await r.json().catch(() => ({detail: r.statusText}));
      throw new Error(e.detail || r.statusText);
    }
    if (r.status === 204) return null;
    return r.json();
  } catch(e) {
    clearTimeout(tid);
    if (e.name === 'AbortError') throw new Error('Server not responding — check API is running');
    throw e;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// NAVIGATION
// ═══════════════════════════════════════════════════════════════════════════
function showPage(name) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('aside a').forEach(a => a.classList.remove('active'));
  const page = document.getElementById(`page-${name}`);
  if (!page) return;
  page.classList.add('active');
  const sb = document.getElementById(`sb-${name}`);
  if (sb) sb.classList.add('active');
  if (name==='bills')       { populateProjectFilter(); loadBills(); }
  if (name==='dashboard')   loadDashboard();
  if (name==='letters')     loadLetterBillSelect();
  if (name==='all-letters') loadAllLetters();
  if (name==='settings')    { showSettingsTab('status'); loadSettings(); }
  if (name==='projects')    loadProjectsPage();
  if (name==='manual')      initManualEntry();
  if (name==='admin') {
    if (currentUser?.role==='admin') showAdminTab('users');
    else { toast('Admin access required','error'); return; }
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// SETTINGS TABS
// ═══════════════════════════════════════════════════════════════════════════
function showSettingsTab(tab) {
  ['status','ollama','logs','account'].forEach(t => {
    const panel = document.getElementById(`stab-${t}-panel`);
    const btn   = document.getElementById(`stab-${t}`);
    if (panel) panel.style.display = t===tab ? '' : 'none';
    if (btn)   btn.className = t===tab ? 'btn btn-primary' : 'btn btn-outline';
  });
  if (tab==='logs')   startLogStream();
  else                stopLogStream();
  if (tab==='ollama') { loadOllamaStatus(); startOllamaPolling(); }
  else                stopOllamaPolling();
}

// ── System status ─────────────────────────────────────────────────────────
async function loadSettings() {
  try {
    const h = await apiFetch('/api/health');
    document.getElementById('sysStatus').innerHTML = `
      <div class="log-kv"><table>
        <tr><td>API Status</td><td><span class="badge badge-${h.status==='ok'?'analyzed':'error'}">${h.status}</span></td></tr>
        <tr><td>Version</td><td>${h.version}</td></tr>
        <tr><td>Database</td><td><span class="badge badge-${h.db_ok?'analyzed':'error'}">${h.db_ok?'Connected':'Error'}</span></td></tr>
        <tr><td>Ollama LLM</td><td><span class="badge badge-${h.ollama_ok?'analyzed':'pending'}">${h.ollama_ok?'Running':'Not detected'}</span></td></tr>
      </table></div>`;
  } catch {}
}

// ── Ollama status ─────────────────────────────────────────────────────────
async function loadOllamaStatus() {
  const card  = document.getElementById('ollamaStatusCard');
  const title = document.getElementById('ollamaStatusTitle');
  const body  = document.getElementById('ollamaStatusBody');
  card.className = 'ollama-card ollama-checking';
  title.innerHTML = '<span class="ollama-dot dot-blue"></span>Checking Ollama…';
  try {
    const s = await apiFetch('/api/system/ollama');
    if (s.running) {
      card.className = 'ollama-card ollama-running';
      const activeHtml = s.active_models.length
        ? s.active_models.map(m => `<span class="model-chip active">⚡ ${m}</span>`).join('')
        : '<span style="color:var(--mid)">No models currently running</span>';
      const allHtml = s.models.map(m =>
        `<span class="model-chip ${s.active_models.includes(m)?'active':''}">${m}</span>`
      ).join('') || '<span style="color:var(--mid)">No models installed</span>';
      title.innerHTML = '<span class="ollama-dot dot-green"></span>Ollama is running';
      body.innerHTML = `
        <div style="margin-bottom:6px"><strong>Configured model:</strong>
          <code style="background:rgba(0,0,0,.07);padding:1px 6px;border-radius:3px">${s.configured_model}</code></div>
        <div style="margin-bottom:6px"><strong>Currently active:</strong> ${activeHtml}</div>
        <div><strong>Installed models:</strong> ${allHtml}</div>
        <div style="margin-top:6px;font-size:11px;color:var(--mid)">Base URL: ${s.base_url}</div>`;
    } else {
      card.className = 'ollama-card ollama-stopped';
      title.innerHTML = '<span class="ollama-dot dot-red"></span>Ollama is not running';
      body.innerHTML = `<p>Error: ${s.error||'Connection refused'}</p>
        <p style="margin-top:6px">Start with: <code style="background:rgba(0,0,0,.07);padding:1px 6px;border-radius:3px">ollama serve</code></p>
        <p style="margin-top:4px">The system will use regex-only field extraction until Ollama is available.</p>`;
    }
  } catch(e) {
    card.className = 'ollama-card ollama-stopped';
    title.innerHTML = '<span class="ollama-dot dot-red"></span>Ollama check failed';
    body.textContent = e.message;
  }
}

function startOllamaPolling() {
  stopOllamaPolling();
  _ollamaInterval = setInterval(loadOllamaStatus, 15000);
}
function stopOllamaPolling() {
  if (_ollamaInterval) { clearInterval(_ollamaInterval); _ollamaInterval = null; }
}

// ── Live log stream ───────────────────────────────────────────────────────
function startLogStream() {
  if (_logSSE) return;
  const since = Date.now()/1000 - 300; // last 5 minutes
  _logSSE = new EventSource(`${API}/api/logs/stream?since=${since}&token=${token}`);
  // Note: SSE doesn't support custom headers; pass token as query param
  // The server needs to accept it - patch the stream endpoint to also check query param
  _logSSE = new EventSource(`${API}/api/logs/stream?since=${since}`);
  // We'll use fetch-based polling as SSE can't send auth headers in all browsers
  _logSSE.close();
  _logSSE = null;
  // Use polling instead (more compatible)
  _startLogPolling(since);
}

let _logPollTimer = null;
let _logLastTs = 0;

function _startLogPolling(since) {
  _logLastTs = since || (Date.now()/1000 - 300);
  _fetchNewLogs();
  _logPollTimer = setInterval(_fetchNewLogs, 1500);
}

async function _fetchNewLogs() {
  try {
    const entries = await apiFetch(`/api/logs/snapshot?limit=500`);
    const newEntries = entries.filter(e => e.ts > _logLastTs);
    if (newEntries.length) {
      newEntries.forEach(addLogLine);
      _logLastTs = Math.max(...newEntries.map(e => e.ts));
      _allLogEntries.push(...newEntries);
    }
  } catch {}
}

function stopLogStream() {
  if (_logSSE) { _logSSE.close(); _logSSE = null; }
  if (_logPollTimer) { clearInterval(_logPollTimer); _logPollTimer = null; }
}

function addLogLine(entry) {
  const lvFilter = document.getElementById('logLevelFilter')?.value || '';
  const srFilter = (document.getElementById('logSearchFilter')?.value || '').toLowerCase();
  if (lvFilter && entry.level !== lvFilter) return;
  if (srFilter && !entry.msg.toLowerCase().includes(srFilter)) return;

  const container = document.getElementById('logLines');
  const div = document.createElement('div');
  div.className = 'll';
  div.dataset.ts    = entry.ts;
  div.dataset.level = entry.level;
  div.dataset.msg   = entry.msg.toLowerCase();
  const ts  = new Date(entry.ts*1000).toLocaleTimeString('en-US',{hour12:false});
  div.innerHTML = `
    <span class="ll-ts">${ts}</span>
    <span class="ll-lv lv-${entry.level}">${entry.level}</span>
    <span class="ll-nm" title="${entry.name}">${entry.name}</span>
    <span class="ll-msg">${escHtml(entry.msg.split('  ').slice(2).join('  ') || entry.msg)}</span>`;
  container.appendChild(div);

  const count = container.children.length;
  document.getElementById('logCount').textContent = count + ' lines';

  // Auto-scroll
  if (document.getElementById('logAutoScroll')?.checked) {
    container.scrollTop = container.scrollHeight;
  }
  // Trim old lines
  while (container.children.length > 1000) container.removeChild(container.firstChild);
}

function applyLogFilter() {
  const lvFilter = document.getElementById('logLevelFilter').value;
  const srFilter = document.getElementById('logSearchFilter').value.toLowerCase();
  document.querySelectorAll('#logLines .ll').forEach(div => {
    const lvOk = !lvFilter || div.dataset.level === lvFilter;
    const srOk = !srFilter || div.dataset.msg.includes(srFilter);
    div.style.display = (lvOk && srOk) ? '' : 'none';
  });
}

function clearLogDisplay() {
  document.getElementById('logLines').innerHTML = '';
  document.getElementById('logCount').textContent = '0 lines';
  _allLogEntries = [];
  _logLastTs = Date.now()/1000;
}

// ═══════════════════════════════════════════════════════════════════════════
// BRANDING ADMIN
// ═══════════════════════════════════════════════════════════════════════════
async function loadBrandingAdmin() {
  try {
    const cfg = await apiFetch('/api/config/public', 'GET', null, false);
    document.getElementById('brand-text').value    = cfg.logo_text    || '';
    document.getElementById('brand-tagline').value = cfg.brand_tagline || '';
    if (cfg.logo_data_url) {
      document.getElementById('logoPreview').src = cfg.logo_data_url;
      document.getElementById('logoPreviewContainer').style.display = '';
    }
  } catch {}
}

function handleLogoUpload(input) {
  const file = input.files[0]; if (!file) return;
  const reader = new FileReader();
  reader.onload = e => {
    const dataUrl = e.target.result;
    document.getElementById('logoPreview').src = dataUrl;
    document.getElementById('logoPreviewContainer').style.display = '';
    // Store temporarily in the input's dataset
    input.dataset.dataUrl = dataUrl;
  };
  reader.readAsDataURL(file);
}

function removeLogo() {
  document.getElementById('logoPreview').src = '';
  document.getElementById('logoPreviewContainer').style.display = 'none';
  document.getElementById('logoFileInput').value = '';
  document.getElementById('logoFileInput').dataset.dataUrl = '';
}

async function saveBranding() {
  try {
    const logoInput = document.getElementById('logoFileInput');
    const payload = {
      logo_text:      document.getElementById('brand-text').value,
      brand_tagline:  document.getElementById('brand-tagline').value,
      logo_data_url:  logoInput.dataset.dataUrl || document.getElementById('logoPreview').src || '',
    };
    await apiFetch('/api/config', 'PUT', payload);
    toast('Branding saved!', 'success');
    await loadBranding(); // apply immediately
  } catch(e) { toast(e.message, 'error'); }
}

// ═══════════════════════════════════════════════════════════════════════════
// DASHBOARD
// ═══════════════════════════════════════════════════════════════════════════
async function loadDashboard() {
  try {
    bills = await apiFetch('/api/bills');
    const analyzed = bills.filter(b => b.status==='analyzed');
    document.getElementById('ds-total').textContent    = bills.length;
    document.getElementById('ds-analyzed').textContent = analyzed.length;
    document.getElementById('ds-projects').textContent = projects.length;
    let savings = 0, anomalies = 0;
    for (const b of analyzed.slice(0,8)) {
      try {
        const d = await apiFetch(`/api/bills/${b.id}`);
        savings   += d.analysis?.potential_savings || 0;
        anomalies += d.analysis?.anomaly_count     || 0;
      } catch {}
    }
    document.getElementById('ds-savings').textContent   = '$'+savings.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('ds-anomalies').textContent = anomalies;
    document.getElementById('recentBills').innerHTML = bills.length
      ? `<table><thead><tr><th>Provider</th><th>Project</th><th>Date</th><th>Amount</th><th>Status</th><th></th></tr></thead>
         <tbody>${bills.slice(0,5).map(b=>`<tr>
           <td>${b.provider_name||'Unknown'}</td>
           <td style="font-size:11px">${b.project_id?(projects.find(p=>p.id===b.project_id)?.name||'…'):'—'}</td>
           <td>${b.bill_date||'—'}</td><td>$${(b.total_charged||0).toLocaleString()}</td>
           <td>${statusBadge(b.status)}</td>
           <td><button class="btn btn-outline btn-sm" onclick="viewBill('${b.id}')">View</button></td>
         </tr>`).join('')}</tbody></table>`
      : '<div class="empty"><div class="ico">📋</div><p>No bills uploaded yet.</p></div>';
  } catch(e) { console.error(e); }
}

// ═══════════════════════════════════════════════════════════════════════════
// PROJECTS
// ═══════════════════════════════════════════════════════════════════════════
async function loadProjects() {
  try {
    projects = await apiFetch('/api/projects');
    document.getElementById('ds-projects').textContent = projects.length;
    populateProjectDropdowns();
  } catch(e) { console.error('loadProjects:', e); }
}

function populateProjectDropdowns() {
  const opts = '<option value="">— No project —</option>'+projects.map(p=>`<option value="${p.id}">${p.name}</option>`).join('');
  const up = document.getElementById('uploadProjectId'); if(up) up.innerHTML = opts;
  const as = document.getElementById('assignProjectId');
  if(as) as.innerHTML = '<option value="">— No Project (unassign) —</option>'+projects.map(p=>`<option value="${p.id}">${p.name}</option>`).join('');
}

function populateProjectFilter() {
  const f = document.getElementById('billsProjectFilter'); if(!f) return;
  const cur = f.value;
  f.innerHTML = '<option value="">All Bills</option>'+projects.map(p=>`<option value="${p.id}">${p.name}</option>`).join('');
  if(cur) f.value = cur;
}

async function loadProjectsPage() {
  await loadProjects();
  document.getElementById('projectBillsPanel').style.display = 'none';
  document.getElementById('projectGrid').style.display = '';
  const grid = document.getElementById('projectGrid');
  if (!projects.length) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><div class="ico">📁</div><p>No projects yet.</p></div>'; return;
  }
  grid.innerHTML = projects.map(p=>`
    <div class="project-card" style="border-top-color:${p.color}">
      <div class="pc-name">${p.name}</div>
      <div class="pc-desc">${p.description||'No description'}</div>
      <div class="pc-meta">📄 ${p.bill_count} bill${p.bill_count!==1?'s':''}</div>
      <div class="pc-actions">
        <button class="btn btn-outline btn-sm" onclick="openProjectPanel('${p.id}')">Open</button>
        <button class="btn btn-ghost btn-sm" onclick="openEditProjectModal('${p.id}');event.stopPropagation()">✏️</button>
        <button class="btn btn-ghost btn-sm" style="color:var(--red)" onclick="deleteProject('${p.id}');event.stopPropagation()">🗑</button>
      </div>
    </div>`).join('');
}

async function openProjectPanel(projectId) {
  const p = projects.find(x=>x.id===projectId); if(!p) return;
  editingProjectId = projectId;
  document.getElementById('projectGrid').style.display = 'none';
  document.getElementById('projectBillsPanel').style.display = 'block';
  document.getElementById('projectPanelName').textContent = p.name;
  document.getElementById('projectPanelTitle').textContent = p.name;
  document.getElementById('projectPanelDesc').textContent = p.description||'';
  try {
    const pbills = await apiFetch(`/api/bills?project_id=${projectId}`);
    document.getElementById('projectBillsTable').innerHTML = pbills.length
      ? `<table><thead><tr><th>Filename</th><th>Provider</th><th>Date</th><th>Charged</th><th>Status</th><th>Actions</th></tr></thead>
         <tbody>${pbills.map(b=>billTableRow(b)).join('')}</tbody></table>`
      : `<div class="empty"><div class="ico">📄</div><p>No bills in this project.</p></div>`;
  } catch(e) { toast(e.message,'error'); }
  // Load project letters
  loadProjectLetters(projectId);
}

function closeProjectPanel() {
  document.getElementById('projectGrid').style.display = '';
  document.getElementById('projectBillsPanel').style.display = 'none';
  editingProjectId = null; loadProjectsPage();
}

function openUploadInProject() {
  showPage('upload');
  if(editingProjectId) document.getElementById('uploadProjectId').value = editingProjectId;
}

function buildColorPicker() {
  const cp = document.getElementById('colorPicker'); if(!cp) return;
  cp.innerHTML = PROJECT_COLORS.map(c=>`<div class="color-swatch" style="background:${c}" data-color="${c}" onclick="selectColor('${c}')"></div>`).join('');
  selectColor(PROJECT_COLORS[0]);
}
function selectColor(c) { document.querySelectorAll('.color-swatch').forEach(s=>s.classList.toggle('selected',s.dataset.color===c)); }
function getSelectedColor() { return document.querySelector('.color-swatch.selected')?.dataset.color||PROJECT_COLORS[0]; }

function openNewProjectModal() {
  editingProjectId = null;
  document.getElementById('projectModalTitle').textContent = 'New Project';
  document.getElementById('pm-name').value = ''; document.getElementById('pm-desc').value = '';
  document.getElementById('saveProjectBtn').textContent = 'Create Project';
  selectColor(PROJECT_COLORS[0]);
  document.getElementById('projectModal').style.display = 'flex';
  setTimeout(()=>document.getElementById('pm-name').focus(),60);
}

function openEditProjectModal(id) {
  const pid = id||editingProjectId; if(!pid) return;
  const p = projects.find(x=>x.id===pid); if(!p) return;
  editingProjectId = pid;
  document.getElementById('projectModalTitle').textContent = 'Edit Project';
  document.getElementById('pm-name').value = p.name; document.getElementById('pm-desc').value = p.description||'';
  document.getElementById('saveProjectBtn').textContent = 'Save Changes';
  selectColor(p.color||PROJECT_COLORS[0]);
  document.getElementById('projectModal').style.display = 'flex';
}

async function saveProject() {
  const name = document.getElementById('pm-name').value.trim();
  if(!name){ toast('Project name required','error'); return; }
  const btn = document.getElementById('saveProjectBtn'); btn.disabled = true;
  try {
    const payload = {name, description:document.getElementById('pm-desc').value, color:getSelectedColor()};
    if(editingProjectId) await apiFetch(`/api/projects/${editingProjectId}`,'PUT',payload);
    else await apiFetch('/api/projects','POST',payload);
    toast(editingProjectId?'Project updated':'Project created!','success');
    closeModal('projectModal'); await loadProjects(); loadProjectsPage();
  } catch(e) { toast(e.message,'error'); }
  finally { btn.disabled = false; }
}

async function deleteProject(id) {
  if(!confirm('Delete this project? Bills will be kept but unassigned.')) return;
  try { await apiFetch(`/api/projects/${id}`,'DELETE'); toast('Project deleted','success'); await loadProjects(); loadProjectsPage(); }
  catch(e) { toast(e.message,'error'); }
}
async function deleteCurrentProject() { if(editingProjectId){ await deleteProject(editingProjectId); closeProjectPanel(); } }

// ═══════════════════════════════════════════════════════════════════════════
// BILLS
// ═══════════════════════════════════════════════════════════════════════════
function statusBadge(s){ return `<span class="badge badge-${s}">${s}</span>`; }

function billTableRow(b) {
  const projName = b.project_id?(projects.find(p=>p.id===b.project_id)?.name||'…'):'—';
  return `<tr>
    <td style="font-size:11px;color:var(--mid);max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${b.filename}">${b.filename}</td>
    <td style="font-size:11px">${projName}</td>
    <td>${b.provider_name||'—'}</td><td>${b.bill_date||'—'}</td>
    <td>$${(b.total_charged||0).toLocaleString()}</td><td>${statusBadge(b.status)}</td>
    <td><div class="action-bar">
      <button class="btn btn-outline btn-sm" onclick="viewBill('${b.id}')" data-tip="View full analysis and anomaly report">🔍 View</button>
      <button class="btn btn-outline btn-sm" onclick="editBill('${b.id}')" data-tip="Edit provider, dates, totals and line items">✏️ Edit</button>
      <button class="btn btn-outline btn-sm" onclick="viewBillFile('${b.id}','${b.filename}')" data-tip="View the original uploaded bill file">📄 File</button>
      <button class="btn btn-outline btn-sm" onclick="showLogModal('${b.id}')" data-tip="View the processing and OCR log for this bill">📋 Log</button>
      ${(b.status==='analyzed'||b.status==='error')?`<button class="btn btn-primary btn-sm" onclick="startLetter('${b.id}')" data-tip="Generate an AI appeal letter for this bill">✉️ Letter</button>`:''}
      <button class="btn btn-warning btn-sm" onclick="reanalyzeBill('${b.id}')" data-tip="Re-run OCR and AI analysis">🔄</button>
      <button class="btn btn-ghost btn-sm" onclick="openAssignModal('${b.id}')" data-tip="Move this bill to a different project">📁</button>
      <button class="btn btn-ghost btn-sm" style="color:var(--red)" onclick="deleteBill('${b.id}')" data-tip="Permanently delete this bill">🗑</button>
    </div></td></tr>`;
}

async function loadBills() {
  const pf = document.getElementById('billsProjectFilter')?.value||'';
  const sf = document.getElementById('billsStatusFilter')?.value||'';
  try {
    let url = '/api/bills'; if(pf) url += `?project_id=${pf}`;
    bills = await apiFetch(url);
    let filtered = sf ? bills.filter(b=>b.status===sf) : bills;
    document.getElementById('billsTable').innerHTML = filtered.length
      ? `<table><thead><tr><th>Filename</th><th>Project</th><th>Provider</th><th>Date</th><th>Charged</th><th>Status</th><th>Actions</th></tr></thead>
         <tbody>${filtered.map(b=>billTableRow(b)).join('')}</tbody></table>`
      : '<div class="empty"><div class="ico">🧾</div><p>No bills found.</p></div>';
  } catch(e) { toast(e.message,'error'); }
}

async function viewBill(id) {
  showPage('analysis');
  const breadcrumb = document.getElementById('analysisBreadcrumb');
  const c = document.getElementById('analysisContent');
  breadcrumb.innerHTML = '<a onclick="showPage(\'bills\')">All Bills</a> › Loading…';
  c.innerHTML = `<div style="display:flex;align-items:center;gap:10px;padding:20px 0"><div class="spin spin-teal"></div><span style="color:var(--mid);font-size:13px">Loading analysis…</span></div>`;
  try {
    const b = await apiFetch(`/api/bills/${id}`);
    const proj = b.project_id ? projects.find(p=>p.id===b.project_id) : null;
    const risk = b.analysis?.risk_score||0;
    const riskColor = risk>.6?'var(--red)':risk>.3?'var(--gold)':'var(--green)';
    const riskLabel = risk>.6?'HIGH RISK':risk>.3?'MODERATE':'LOW RISK';
    breadcrumb.innerHTML = `<a onclick="showPage('bills')">All Bills</a> ${proj?`› <a onclick="openProjectPanel('${proj.id}')">${proj.name}</a>`:''} › <span>${b.provider_name||b.filename}</span>`;
    c.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:18px;flex-wrap:wrap;gap:10px">
        <div><h1 style="margin:0 0 4px">${b.provider_name||'Unknown Provider'}</h1>
          <div style="font-size:12px;color:var(--mid)">${b.filename} · ${b.bill_date||'date unknown'}</div></div>
        <div class="action-bar">
          ${proj?`<span style="font-size:11px;background:${proj.color}22;color:${proj.color};padding:3px 10px;border-radius:20px;font-weight:600">📁 ${proj.name}</span>`:''}
          <span class="badge" style="background:${riskColor}20;color:${riskColor};padding:5px 12px">${riskLabel}</span>
          <button class="btn btn-outline btn-sm" onclick="viewBillFile('${b.id}','${b.filename}')">📄 View Bill</button>
          <button class="btn btn-outline btn-sm" onclick="editBill('${b.id}')" data-tip="Edit bill details and line items">✏️ Edit</button>
          <button class="btn btn-outline btn-sm" onclick="showLogModal('${b.id}')" data-tip="View processing log for this bill">📋 Log</button>
          <button class="btn btn-warning btn-sm" onclick="reanalyzeBill('${b.id}')" data-tip="Re-run OCR and AI analysis on this bill">🔄 Re-analyse</button>
          ${(b.status==='analyzed'||b.status==='error')?`<button class="btn btn-primary btn-sm" onclick="startLetter('${b.id}')">✉️ Letter</button>`:''}
        </div>
      </div>
      <div class="stats">
        <div class="stat"><div class="val">$${(b.total_charged||0).toLocaleString()}</div><div class="lbl">Total Charged</div></div>
        <div class="stat"><div class="val">$${(b.total_covered||0).toLocaleString()}</div><div class="lbl">Insurance Covered</div></div>
        <div class="stat risk"><div class="val">$${(b.patient_owed||0).toLocaleString()}</div><div class="lbl">Patient Owes</div></div>
        <div class="stat savings"><div class="val">$${(b.analysis?.potential_savings||0).toLocaleString()}</div><div class="lbl">Potential Savings</div></div>
      </div>
      ${b.status==='error'?`<div class="card" style="border-left:4px solid var(--red)">
        <div class="card-title" style="color:var(--red)">⚠️ Processing Error</div>
        <p style="font-size:13px;color:var(--mid)">${b.error_message||'Unknown error'}</p>
        <button class="btn btn-warning" style="margin-top:10px" onclick="reanalyzeBill('${b.id}')">🔄 Try Again</button></div>`:''}
      ${b.status==='analyzed'?`<div class="card">
        <div class="card-title">Risk Assessment</div>
        <div style="display:flex;align-items:center;gap:12px">
          <div style="flex:1"><div class="risk-bar"><div class="risk-fill" style="width:${(risk*100).toFixed(0)}%;background:${riskColor}"></div></div></div>
          <div style="font-size:20px;font-weight:700;color:${riskColor}">${(risk*100).toFixed(0)}%</div>
        </div>
        <p style="font-size:12px;color:var(--mid);margin-top:8px;line-height:1.6">${b.analysis?.llm_explanation||b.analysis?.summary||'No explanation available.'}</p>
      </div>`:''}
      ${(b.anomalies||[]).length?`<div class="card">
        <div class="card-title">⚠️ Billing Issues (${b.anomalies.length})</div>
        ${b.anomalies.map(a=>`<div class="anomaly ${a.confidence>.7?'high':''}">
          <div class="a-type">${a.anomaly_type.replace(/_/g,' ')} · ${(a.confidence*100).toFixed(0)}%</div>
          <div class="a-title">CPT ${a.cpt_code||'—'} — ${(a.description||'').substring(0,80)}</div>
          <div class="a-evidence">${a.evidence}</div>
          ${a.charged>0?`<div style="margin-top:5px;font-size:11px">Charged: <b>$${a.charged.toLocaleString()}</b>${a.reference>0?` · Ref: <b>$${a.reference.toLocaleString()}</b> · Overage: <b>${a.overage_pct.toFixed(0)}%</b>`:''}</div>`:''}
        </div>`).join('')}
        <button class="btn btn-primary" style="margin-top:8px" onclick="startLetter('${b.id}')">✉️ Generate Appeal Letter</button>
      </div>`:(b.status==='analyzed'?`<div class="card" style="border-left:4px solid var(--green)">
        <div class="card-title">✅ No Anomalies Detected</div>
        <p style="font-size:13px;color:var(--mid)">Charges appear consistent with Medicare and benchmark rates.</p>
      </div>`:'')}
      ${(b.line_items||[]).length?`<div class="card">
        <div class="card-title">Line Items (${b.line_items.length})</div>
        <table><thead><tr><th>CPT</th><th>Description</th><th>Charged</th><th>Medicare</th><th>Flag</th></tr></thead>
        <tbody>${b.line_items.map(li=>`<tr>
          <td><code>${li.cpt_code||'—'}</code></td>
          <td style="font-size:12px">${(li.description||'').substring(0,60)||'—'}</td>
          <td>$${li.charged_amount.toLocaleString()}</td>
          <td>${li.medicare_rate>0?'$'+li.medicare_rate.toLocaleString():'—'}</td>
          <td>${li.is_flagged?'⚠️':'✓'}</td>
        </tr>`).join('')}</tbody></table>
      </div>`:''}`;
  } catch(e) { c.innerHTML = `<div class="empty"><p>Error: ${e.message}</p></div>`; }
}

function viewBillFile(billId, filename) {
  const suffix = (filename||'').split('.').pop().toLowerCase();
  const url = `${API}/api/bills/${billId}/file`;
  fetch(url, {headers:{Authorization:`Bearer ${token}`}})
    .then(r=>{ if(!r.ok) throw new Error('File not found'); return r.blob(); })
    .then(blob=>{
      const objUrl = URL.createObjectURL(blob);
      document.getElementById('viewerTitle').textContent = filename||'Bill';
      const frame = document.getElementById('viewerFrame');
      const img   = document.getElementById('viewerImg');
      if (['png','jpg','jpeg','bmp','tiff','tif'].includes(suffix)) {
        frame.style.display='none'; img.style.display='block'; img.src=objUrl;
      } else {
        img.style.display='none'; frame.style.display='block'; frame.src=objUrl;
      }
      document.getElementById('viewerOverlay').classList.add('open');
    })
    .catch(e=>toast(e.message,'error'));
}
function closeViewer() {
  document.getElementById('viewerOverlay').classList.remove('open');
  document.getElementById('viewerFrame').src=''; document.getElementById('viewerImg').src='';
}

async function reanalyzeBill(id) {
  if(!confirm('Re-run the full analysis? Previous results will be cleared.')) return;
  try {
    await apiFetch(`/api/bills/${id}/reanalyze`,'POST');
    toast('Re-analysis started — refreshing automatically…','success');
    // Poll until status leaves "processing", refreshing the bill list each time
    let polls = 0;
    const iv = setInterval(async () => {
      polls++;
      try {
        const b = await apiFetch(`/api/bills/${id}`);
        await loadBills();
        if (b.status === 'analyzed') {
          clearInterval(iv);
          await loadDashboard();
          toast('Re-analysis complete!','success');
        } else if (b.status === 'error') {
          clearInterval(iv);
          toast('Analysis failed: ' + (b.error_message||'check logs'),'error');
        } else if (polls >= 60) {
          clearInterval(iv); // give up after 2 min
        }
      } catch { clearInterval(iv); }
    }, 2000);
  } catch(e) { toast(e.message,'error'); }
}

async function showLogModal(billId) {
  document.getElementById('logModal').style.display = 'flex';
  document.getElementById('logModalBody').innerHTML = `<div style="display:flex;align-items:center;gap:10px;padding:10px 0"><div class="spin spin-teal"></div><span style="color:var(--mid);font-size:13px">Loading…</span></div>`;
  try {
    const b = await apiFetch(`/api/bills/${billId}`);
    document.getElementById('logModalTitle').textContent = b.provider_name||b.filename;
    const sections = [];
    sections.push(`<div class="log-section"><div class="log-section-title">📄 Bill Info</div>
      <div class="log-kv"><table>
        <tr><td>Filename</td><td>${b.filename}</td></tr>
        <tr><td>Status</td><td>${statusBadge(b.status)}</td></tr>
        <tr><td>Provider</td><td>${b.provider_name||'—'}</td></tr>
        <tr><td>Bill Date</td><td>${b.bill_date||'—'}</td></tr>
        <tr><td>Total Charged</td><td>$${(b.total_charged||0).toLocaleString()}</td></tr>
        <tr><td>Insurance Covered</td><td>$${(b.total_covered||0).toLocaleString()}</td></tr>
        <tr><td>Patient Owes</td><td>$${(b.patient_owed||0).toLocaleString()}</td></tr>
        ${b.error_message?`<tr><td>Error</td><td style="color:var(--red)">${b.error_message}</td></tr>`:''}
      </table></div></div>`);
    if (b.extracted_data && Object.keys(b.extracted_data).length) {
      sections.push(`<div class="log-section"><div class="log-section-title">🔬 Extracted Fields</div>
        <div class="log-entry">${JSON.stringify(b.extracted_data, null, 2)}</div></div>`);
    }
    if (b.raw_text) {
      sections.push(`<div class="log-section"><div class="log-section-title">📝 Raw OCR Text (first 2000 chars)</div>
        <div class="log-entry">${escHtml(b.raw_text.substring(0,2000)+(b.raw_text.length>2000?'\n[truncated…]':''))}</div></div>`);
    }
    if ((b.line_items||[]).length) {
      sections.push(`<div class="log-section"><div class="log-section-title">📊 Line Items (${b.line_items.length})</div>
        <div style="overflow-x:auto"><table><thead><tr><th>CPT</th><th>Description</th><th>Charged</th><th>Qty</th></tr></thead>
        <tbody>${b.line_items.map(li=>`<tr>
          <td><code>${li.cpt_code||'—'}</code></td><td style="font-size:11px">${li.description||'—'}</td>
          <td>$${li.charged_amount.toLocaleString()}</td><td>${li.quantity}</td>
        </tr>`).join('')}</tbody></table></div></div>`);
    }
    if ((b.anomalies||[]).length) {
      sections.push(`<div class="log-section"><div class="log-section-title">⚠️ Anomalies (${b.anomalies.length})</div>
        ${b.anomalies.map(a=>`<div style="margin-bottom:8px;padding:8px;background:#FFF8F0;border-radius:6px;border-left:3px solid var(--gold)">
          <div class="log-kv"><table>
            <tr><td>Type</td><td><b>${a.anomaly_type.replace(/_/g,' ')}</b></td></tr>
            <tr><td>CPT</td><td><code>${a.cpt_code||'—'}</code></td></tr>
            <tr><td>Confidence</td><td>${(a.confidence*100).toFixed(0)}%</td></tr>
            <tr><td>Evidence</td><td style="font-size:11px">${a.evidence}</td></tr>
          </table></div>
        </div>`).join('')}</div>`);
    }
    if (b.analysis && Object.keys(b.analysis).length) {
      sections.push(`<div class="log-section"><div class="log-section-title">🤖 AI Analysis</div>
        <div class="log-kv" style="margin-bottom:8px"><table>
          <tr><td>Risk Score</td><td>${b.analysis.risk_score!=null?((b.analysis.risk_score*100).toFixed(0)+'%'):'—'}</td></tr>
          <tr><td>Potential Savings</td><td>${b.analysis.potential_savings!=null?'$'+b.analysis.potential_savings.toLocaleString():'—'}</td></tr>
        </table></div>
        ${b.analysis.llm_explanation?`<div class="log-section-title" style="margin-top:8px">LLM Explanation</div>
          <div class="log-entry">${b.analysis.llm_explanation}</div>`:''}
      </div>`);
    }
    document.getElementById('logModalBody').innerHTML = sections.join('') ||
      '<div class="empty"><div class="ico">📋</div><p>No analysis data yet.</p></div>';
  } catch(e) {
    document.getElementById('logModalBody').innerHTML = `<p style="color:var(--red)">${e.message}</p>`;
  }
}

async function deleteBill(id) {
  if(!confirm('Delete this bill and all associated data?')) return;
  try {
    await fetch(`${API}/api/bills/${id}`,{method:'DELETE',headers:{Authorization:`Bearer ${token}`}});
    toast('Bill deleted','success'); loadBills(); loadDashboard();
  } catch(e) { toast(e.message,'error'); }
}

function openAssignModal(billId) {
  assigningBillId = billId; populateProjectDropdowns();
  const b = bills.find(x=>x.id===billId);
  if(b?.project_id) document.getElementById('assignProjectId').value = b.project_id;
  document.getElementById('assignModal').style.display = 'flex';
}

async function confirmAssignProject() {
  const projectId = document.getElementById('assignProjectId').value||null;
  try {
    await apiFetch(`/api/bills/${assigningBillId}/project`,'PATCH',{project_id:projectId});
    toast('Bill moved','success'); closeModal('assignModal'); loadBills(); loadProjects();
  } catch(e) { toast(e.message,'error'); }
}

// ═══════════════════════════════════════════════════════════════════════════
// UPLOAD
// ═══════════════════════════════════════════════════════════════════════════
function handleDrop(e) {
  e.preventDefault(); document.getElementById('dropZone').classList.remove('dragover');
  const file = e.dataTransfer.files[0]; if(file) uploadFile(file);
}
function handleFileSelect(input) { if(input.files[0]) uploadFile(input.files[0]); }

async function uploadFile(file) {
  const statusEl = document.getElementById('uploadStatus');
  const bar  = document.getElementById('uploadBar');
  const msg  = document.getElementById('uploadMsg');
  const res  = document.getElementById('uploadResult');
  statusEl.style.display = 'block'; res.style.display = 'none';
  msg.textContent = `Uploading ${file.name}…`;
  let pct = 0;
  const iv = setInterval(()=>{ pct=Math.min(pct+5,85); bar.style.width=pct+'%'; },200);
  try {
    const fd = new FormData(); fd.append('file',file);
    const pid = document.getElementById('uploadProjectId')?.value;
    if(pid) fd.append('project_id',pid);
    const r = await fetch(`${API}/api/bills`,{method:'POST',headers:{Authorization:`Bearer ${token}`},body:fd});
    if(!r.ok) throw new Error((await r.json()).detail);
    const bill = await r.json();
    clearInterval(iv); bar.style.width='100%'; msg.textContent='Processing with AI…';
    await pollBillStatus(bill.id, msg);
    statusEl.style.display = 'none';
    const projName = pid?(projects.find(p=>p.id===pid)?.name||''):'';
    document.getElementById('uploadResultMsg').innerHTML =
      `<b>${file.name}</b> uploaded.${projName?` Added to <b>${projName}</b>.`:''}<br>
       <span style="font-size:11px;color:var(--mid)">ID: ${bill.id}</span>`;
    res.style.display = 'block';
    toast('Bill uploaded!','success'); await loadProjects(); await loadDashboard();
  } catch(e) { clearInterval(iv); statusEl.style.display='none'; toast(e.message,'error'); }
}

async function pollBillStatus(id, msgEl) {
  for(let i=0;i<30;i++) {
    await new Promise(r=>setTimeout(r,2000));
    try {
      const b = await apiFetch(`/api/bills/${id}`);
      if(b.status==='analyzed'){ msgEl.textContent='✅ Analysis complete!'; return; }
      if(b.status==='error'){
        msgEl.innerHTML=`<span style="color:var(--red)">⚠️ Processing error: ${b.error_message||'Unknown error. Check the Logs panel in Settings.'}</span>`;
        return;
      }
      msgEl.textContent=`Processing… (${b.status})`;
    } catch {}
  }
}
function resetUpload() {
  document.getElementById('uploadResult').style.display='none';
  document.getElementById('fileInput').value='';
  document.getElementById('uploadBar').style.width='0%';
}

// ═══════════════════════════════════════════════════════════════════════════
// LETTERS
// ═══════════════════════════════════════════════════════════════════════════
function startLetter(billId) {
  // Navigate to Letters page and pre-select this bill
  showPage('letters');
  // Wait for the page to render and the select to be populated
  const trySelect = (attempts) => {
    const sel = document.getElementById('letterBillId');
    if (!sel) return;
    // If options are loaded, select this bill
    if (sel.options.length > 1) {
      sel.value = billId;
      // Trigger project auto-fill
      const bill = bills.find(b => b.id === billId);
      if (bill && bill.project_id) {
        const projSel = document.getElementById('letterProjectId');
        if (projSel) projSel.value = bill.project_id;
      }
    } else if (attempts > 0) {
      setTimeout(() => trySelect(attempts - 1), 200);
    }
  };
  setTimeout(() => trySelect(15), 100);
}

async function loadLetterBillSelect() {
  const sel = document.getElementById('letterBillId');
  const msg = document.getElementById('letterNoBillsMsg');
  const projSel = document.getElementById('letterProjectId');
  sel.innerHTML = '<option value="">— loading… —</option>';
  if (projSel) {
    projSel.innerHTML = '<option value="">— No Project —</option>';
    projects.forEach(p => projSel.insertAdjacentHTML('beforeend',
      `<option value="${p.id}">${p.name}</option>`));
  }
  try {
    const all      = await apiFetch('/api/bills');
    const analyzed = all.filter(b=>b.status==='analyzed'||b.status==='error');
    if(!analyzed.length) { sel.innerHTML='<option value="">— no analyzed bills —</option>'; msg.style.display='block'; }
    else {
      msg.style.display='none';
      sel.innerHTML = '<option value="">— choose a bill —</option>'+
        analyzed.map(b=>`<option value="${b.id}">${b.provider_name||'Bill'} — ${b.bill_date||'unknown date'} ($${(b.total_charged||0).toLocaleString()})</option>`).join('');
      sel.onchange = () => {
        const chosen = analyzed.find(b=>b.id===sel.value);
        if(chosen && chosen.project_id && projSel) projSel.value = chosen.project_id||'';
      };
    }
  } catch { sel.innerHTML='<option value="">— error —</option>'; }
}
async function generateLetter() {
  const btn  = document.getElementById('genLetterBtn');
  const bill = document.getElementById('letterBillId').value;
  const name = document.getElementById('letterPatientName').value;
  if(!bill){ toast('Please select a bill','error'); return; }
  if(!name){ toast('Please enter your name','error'); return; }
  btn.disabled=true; btn.innerHTML='<div class="spin"></div> Generating…';
  document.getElementById('letterResult').style.display='none';
  try {
    const projEl = document.getElementById('letterProjectId');
    const letter = await apiFetch('/api/letters','POST',{
      bill_id:bill, patient_name:name,
      letter_type:document.getElementById('letterType').value,
      fmt:document.getElementById('letterFmt').value,
      project_id: projEl ? (projEl.value||null) : null,
    });
    document.getElementById('letterPreview').textContent = (letter.content||'').substring(0,1200)+((letter.content||'').length>1200?'\n\n[… continued in download …]':'');
    const dl = document.getElementById('letterDownloadLink');
    dl.onclick = async(e)=>{
      e.preventDefault();
      const r = await fetch(`${API}/api/letters/${letter.id}/download`,{headers:{Authorization:`Bearer ${token}`}});
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href=url;
      a.download='appeal_letter.'+document.getElementById('letterFmt').value; a.click();
    };
    document.getElementById('letterResult').style.display='block';
    toast('Letter generated!','success');
    // Refresh project letters panel — use either the letter's project_id
    // or the currently selected project in the dropdown
    const pid = letter.project_id || document.getElementById('letterProjectId')?.value;
    if(pid) loadProjectLetters(pid);
    // Also refresh the projects panel if it's visible
    if(editingProjectId) loadProjectLetters(editingProjectId);
  } catch(e) { toast(e.message,'error'); }
  finally { btn.disabled=false; btn.innerHTML='✉️ Generate Appeal Letter'; }
}

// ═══════════════════════════════════════════════════════════════════════════
// ADMIN
// ═══════════════════════════════════════════════════════════════════════════
function showAdminTab(tab) {
  ['users','branding','system','cpt'].forEach(t=>{
    const el = document.getElementById(`admin-tab-${t}`);
    if(el) el.style.display = t===tab?'block':'none';
    const btn = document.getElementById(`adminTab-${t}`);
    if(btn) btn.className = t===tab?'btn btn-primary':'btn btn-outline';
  });
  if(tab==='users')    loadAdminUsers();
  if(tab==='branding') loadBrandingAdmin();
  if(tab==='system')   loadAdminSystem();
  if(tab==='cpt')      loadCptStatus();
}

async function loadAdminUsers() {
  const tbl = document.getElementById('usersTable');
  tbl.innerHTML = `<div style="display:flex;align-items:center;gap:10px;padding:18px"><div class="spin spin-teal"></div><span style="color:var(--mid);font-size:13px">Loading…</span></div>`;
  try {
    const users = await apiFetch('/api/admin/users');
    tbl.innerHTML = users.length ? `<table>
      <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Created</th><th>Actions</th></tr></thead>
      <tbody>${users.map(u=>`<tr>
        <td style="font-weight:500">${u.full_name||'—'}</td>
        <td style="font-size:12px">${u.email}</td>
        <td><span class="badge badge-${u.role}">${u.role}</span></td>
        <td><span class="badge badge-${u.is_active?'active':'inactive'}">${u.is_active?'Active':'Inactive'}</span></td>
        <td style="font-size:11px;color:var(--mid)">${new Date(u.created_at).toLocaleDateString()}</td>
        <td><div class="action-bar">
          <button class="btn btn-outline btn-sm" onclick="openEditUserModal('${u.id}')">✏️ Edit</button>
          ${u.id!==currentUser?.id
            ?`<button class="btn btn-danger btn-sm" onclick="deleteUser('${u.id}','${escHtml(u.email)}')">🗑</button>`
            :`<span style="font-size:11px;color:var(--mid);padding:0 6px">(you)</span>`}
        </div></td>
      </tr>`).join('')}</tbody></table>`
      : '<div class="empty"><div class="ico">👥</div><p>No users found.</p></div>';
  } catch(e) { tbl.innerHTML=`<div class="empty"><p style="color:var(--red)">${e.message}</p></div>`; }
}

async function loadAdminSystem() {
  try {
    const [h,users] = await Promise.all([apiFetch('/api/health'), apiFetch('/api/admin/users')]);
    document.getElementById('adminSystemInfo').innerHTML = `<div class="log-kv"><table>
      <tr><td>Version</td><td>${h.version}</td></tr>
      <tr><td>Database</td><td>${h.db_ok?'✅ Connected':'❌ Error'}</td></tr>
      <tr><td>Ollama LLM</td><td>${h.ollama_ok?'✅ Running':'⚠️ Not detected'}</td></tr>
      <tr><td>Total Users</td><td>${users.length}</td></tr>
      <tr><td>Admin Users</td><td>${users.filter(u=>u.role==='admin').length}</td></tr>
      <tr><td>Total Bills</td><td>${bills.length}</td></tr>
      <tr><td>Total Projects</td><td>${projects.length}</td></tr>
    </table></div>`;
  } catch(e) { document.getElementById('adminSystemInfo').innerHTML=`<p style="color:var(--red)">${e.message}</p>`; }
}

function openNewUserModal() {
  editingUserId = null;
  document.getElementById('userModalTitle').textContent = 'Add New User';
  document.getElementById('um-name').value=''; document.getElementById('um-email').value='';
  document.getElementById('um-password').value=''; document.getElementById('um-role').value='user';
  document.getElementById('um-active').value='true';
  document.getElementById('um-pwd-hint').textContent='(min 8 chars)';
  document.getElementById('saveUserBtn').textContent='Add User';
  document.getElementById('userModalErr').style.display='none';
  document.getElementById('userModal').style.display='flex';
  setTimeout(()=>document.getElementById('um-name').focus(),60);
}

function openEditUserModal(userId) {
  apiFetch('/api/admin/users').then(users=>{
    const u = users.find(x=>x.id===userId); if(!u) return;
    editingUserId = userId;
    document.getElementById('userModalTitle').textContent = 'Edit User';
    document.getElementById('um-name').value    = u.full_name||'';
    document.getElementById('um-email').value   = u.email;
    document.getElementById('um-password').value= '';
    document.getElementById('um-role').value    = u.role;
    document.getElementById('um-active').value  = u.is_active?'true':'false';
    document.getElementById('um-pwd-hint').textContent = '(leave blank to keep)';
    document.getElementById('saveUserBtn').textContent  = 'Save Changes';
    document.getElementById('userModalErr').style.display='none';
    document.getElementById('userModal').style.display='flex';
  }).catch(e=>toast(e.message,'error'));
}

async function saveUser() {
  const err = document.getElementById('userModalErr'); err.style.display='none';
  const btn = document.getElementById('saveUserBtn'); btn.disabled=true;
  try {
    const payload = {
      full_name: document.getElementById('um-name').value,
      email:     document.getElementById('um-email').value.trim(),
      role:      document.getElementById('um-role').value,
      is_active: document.getElementById('um-active').value==='true',
    };
    const pwd = document.getElementById('um-password').value;
    if(!editingUserId) {
      if(!pwd) throw new Error('Password is required for new users');
      payload.password = pwd;
      await apiFetch('/api/admin/users','POST',payload);
      toast('User created!','success');
    } else {
      if(pwd) payload.password = pwd;
      await apiFetch(`/api/admin/users/${editingUserId}`,'PUT',payload);
      toast('User updated','success');
    }
    closeModal('userModal'); loadAdminUsers();
  } catch(e) { err.textContent=e.message; err.style.display='block'; }
  finally { btn.disabled=false; }
}

async function deleteUser(userId, email) {
  if(!confirm(`Delete user "${email}"?`)) return;
  try {
    await apiFetch(`/api/admin/users/${userId}`,'DELETE');
    toast('User deleted','success'); loadAdminUsers();
  } catch(e) { toast(e.message,'error'); }
}

// ═══════════════════════════════════════════════════════════════════════════
// ═══════════════════════════════════════════════════════════════════════════
// CPT SEARCH / DROPDOWN HELPERS
let _cptTimers = {};

async function cptAutocomplete(inputEl, descId, medId) {
  const inputId = inputEl.id;
  if (_cptTimers[inputId]) clearTimeout(_cptTimers[inputId]);

  // Single shared floating dropdown rendered at body level — never clipped
  let dd = document.getElementById('_cpt_dd');
  if (!dd) {
    dd = document.createElement('div');
    dd.id = '_cpt_dd';
    dd.style.cssText = 'position:fixed;background:#fff;border:1px solid #CBD5E1;border-radius:8px;' +
      'max-height:260px;overflow-y:auto;z-index:50000;box-shadow:0 6px 20px rgba(0,0,0,.15);' +
      'display:none;min-width:340px';
    document.body.appendChild(dd);
    // Hide on outside click
    document.addEventListener('mousedown', e => {
      if (!dd.contains(e.target) && e.target !== dd._inputEl) {
        dd.style.display = 'none';
      }
    });
  }

  const q = inputEl.value.trim();
  dd._inputEl = inputEl;

  if (!q || q.length < 1) { dd.style.display = 'none'; return; }

  _cptTimers[inputId] = setTimeout(async () => {
    const results = await cptSearch(q);
    dd.innerHTML = '';

    const pick = (code, desc, rate) => {
      inputEl.value = code;
      const descEl = document.getElementById(descId);
      if (descEl) descEl.value = desc;
      const medEl  = document.getElementById(medId);
      if (medEl)  medEl.textContent = rate > 0 ? 'ℹ️ Medicare rate: $' + rate.toFixed(2) : '';
      // Update backing arrays
      const i = parseInt(inputId.split('-').pop());
      if (inputId.startsWith('eb-') && _editItems[i]) {
        _editItems[i].cpt_code = code;
        _editItems[i].description = desc;
        _editItems[i].medicare_rate = rate || 0;
      }
      if (inputId.startsWith('mb-') && _manualItems[i]) {
        _manualItems[i].cpt_code = code;
        _manualItems[i].description = desc;
      }
      dd.style.display = 'none';
    };

    // Helper to make a row
    const makeRow = (html, onClick, italic) => {
      const d = document.createElement('div');
      d.style.cssText = 'padding:9px 14px;cursor:pointer;border-bottom:1px solid #F8FAFC;font-size:12px' +
        (italic ? ';color:#64748B;font-style:italic' : '');
      d.innerHTML = html;
      d.onmousedown = e => { e.preventDefault(); onClick(); };
      d.onmouseover = () => d.style.background = '#F0FDF9';
      d.onmouseout  = () => d.style.background = '';
      return d;
    };

    // UNLISTED always first
    dd.appendChild(makeRow(
      'UNLISTED — Unlisted / Not in CPT database', 
      () => pick('UNLISTED', 'Unlisted Procedure', 0), 
      true
    ));

    if (results.length === 0) {
      const none = document.createElement('div');
      none.style.cssText = 'padding:9px 14px;color:#94A3B8;font-size:12px';
      none.textContent = 'No matching codes found';
      dd.appendChild(none);
    } else {
      results.forEach(r => {
        const rateStr = r.medicare_rate > 0
          ? '<span style="float:right;color:#0D9488;font-weight:600">Medicare $' + r.medicare_rate.toFixed(0) + '</span>'
          : '';
        dd.appendChild(makeRow(
          '<b>' + r.code + '</b>' + rateStr + '<br><span style="color:#64748B">' +
            (r.description || '').substring(0, 72) + '</span>',
          () => pick(r.code, r.description || '', r.medicare_rate || 0),
          false
        ));
      });
    }

    // Position dropdown below the input field
    const rect = inputEl.getBoundingClientRect();
    const ddW  = Math.max(rect.width, 340);
    let   left = rect.left;
    if (left + ddW > window.innerWidth - 8) left = window.innerWidth - ddW - 8;
    dd.style.left   = Math.max(4, left) + 'px';
    dd.style.top    = (rect.bottom + 4) + 'px';
    dd.style.width  = ddW + 'px';
    dd.style.display = 'block';
  }, 220);
}


// ═══════════════════════════════════════════════════════════════════════════
let _cptCache = {};

async function cptSearch(q) {
  if (!q || q.length < 2) return [];
  const key = q.toLowerCase();
  if (_cptCache[key]) return _cptCache[key];
  try {
    const r = await apiFetch(`/api/cpt/search?q=${encodeURIComponent(q)}&limit=25`);
    _cptCache[key] = r;
    return r;
  } catch { return []; }
}

function makeCptDropdown(containerId, codeInputId, descInputId) {
  // Wire a CPT code input to auto-complete
  const codeEl = document.getElementById(codeInputId);
  const descEl = document.getElementById(descInputId);
  if (!codeEl) return;
  let dropdown = null;
  codeEl.addEventListener('input', async () => {
    const q = codeEl.value.trim();
    if (dropdown) { dropdown.remove(); dropdown = null; }
    if (!q) return;
    const results = await cptSearch(q);
    if (!results.length) return;
    dropdown = document.createElement('div');
    dropdown.style.cssText = 'position:absolute;background:#fff;border:1px solid #CBD5E1;border-radius:6px;max-height:220px;overflow-y:auto;z-index:5000;min-width:340px;box-shadow:0 4px 12px rgba(0,0,0,.15);font-size:13px';
    // Add "Unlisted" option first
    const unl = document.createElement('div');
    unl.textContent = '—  Unlisted / Not in database';
    unl.style.cssText = 'padding:8px 12px;cursor:pointer;border-bottom:1px solid #F1F5F9;color:#94A3B8';
    unl.onmousedown = () => { codeEl.value = 'UNLISTED'; if(descEl) descEl.value = 'Unlisted Procedure'; dropdown.remove(); dropdown=null; };
    dropdown.appendChild(unl);
    results.forEach(r => {
      const d = document.createElement('div');
      d.style.cssText = 'padding:8px 12px;cursor:pointer;border-bottom:1px solid #F1F5F9';
      d.innerHTML = `<strong>${r.code}</strong> <span style="color:#64748B">${(r.description||'').substring(0,70)}</span>`
        + (r.medicare_rate>0 ? `<span style="float:right;color:#0D9488;font-size:11px">Medicare $${r.medicare_rate.toFixed(0)}</span>` : '');
      d.onmousedown = () => {
        codeEl.value = r.code;
        if(descEl) descEl.value = r.description || '';
        dropdown.remove(); dropdown = null;
      };
      d.onmouseover = () => d.style.background = '#F8FAFC';
      d.onmouseout  = () => d.style.background = '';
      dropdown.appendChild(d);
    });
    const rect = codeEl.getBoundingClientRect();
    dropdown.style.left = rect.left + 'px';
    dropdown.style.top  = (rect.bottom + window.scrollY + 2) + 'px';
    dropdown.style.width = Math.max(rect.width, 340) + 'px';
    document.body.appendChild(dropdown);
  });
  codeEl.addEventListener('blur', () => { setTimeout(()=>{ if(dropdown){dropdown.remove();dropdown=null;} },200); });
}

// ═══════════════════════════════════════════════════════════════════════════
// MANUAL BILL ENTRY
// ═══════════════════════════════════════════════════════════════════════════
let _manualItems = [];

function initManualEntry() {
  // Reset form
  ['mb-provider','mb-notes'].forEach(id => { const el=document.getElementById(id); if(el) el.value=''; });
  ['mb-charged','mb-covered','mb-owed'].forEach(id => { const el=document.getElementById(id); if(el) el.value=''; });
  const dateEl = document.getElementById('mb-date');
  if (dateEl) dateEl.value = new Date().toISOString().slice(0,10);
  _manualItems = [];
  // Populate project dropdown
  const proj = document.getElementById('mb-project');
  if (proj) {
    proj.innerHTML = '<option value="">— No Project —</option>';
    projects.forEach(p => proj.insertAdjacentHTML('beforeend', `<option value="${p.id}">${p.name}</option>`));
  }
  renderManualItems();
}

function addManualLineItem() {
  const idx = _manualItems.length;
  _manualItems.push({ cpt_code:'', description:'', quantity:1, charged_amount:'', service_date:'' });
  renderManualItems();
  setTimeout(() => { const el = document.getElementById(`mb-cpt-${idx}`); if(el) el.focus(); }, 50);
}

function removeManualItem(idx) {
  _manualItems.splice(idx, 1);
  renderManualItems();
}

function renderManualItems() {
  const container = document.getElementById('mb-lineitems');
  const noItems   = document.getElementById('mb-noitems');
  if (!container) return;
  noItems.style.display = _manualItems.length ? 'none' : '';
  container.innerHTML = _manualItems.map((item, i) => {
    const cpt  = (item.cpt_code||'').replace(/"/g,'&quot;');
    const desc = (item.description||'').replace(/"/g,'&quot;');
    const svcDate = (item.service_date||'').substring(0,10);
    return `<div style="position:relative;background:#F8FAFC;border-radius:8px;padding:10px;margin-bottom:10px">
      <div style="display:grid;grid-template-columns:150px 1fr 60px 110px 110px 32px;gap:8px;align-items:end">
        <div style="position:relative">
          <label style="font-size:11px;display:block;margin-bottom:3px">CPT Code <span style="color:var(--mid)">(type to search)</span></label>
          <input id="mb-cpt-${i}" type="text" value="${cpt}" placeholder="e.g. 99213"
            autocomplete="off" style="font-size:13px;width:100%"
            oninput="_manualItems[${i}].cpt_code=this.value;cptAutocomplete(this,'mb-desc-${i}','mb-med-${i}')">
          <div id="mb-dd-${i}" style="display:none;position:absolute;top:100%;left:0;width:340px;background:#fff;border:1px solid #CBD5E1;border-radius:6px;max-height:200px;overflow-y:auto;z-index:6000;box-shadow:0 4px 12px rgba(0,0,0,.15)"></div>
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Description</label>
          <input id="mb-desc-${i}" type="text" value="${desc}" placeholder="Service description"
            style="font-size:13px;width:100%" oninput="_manualItems[${i}].description=this.value">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Qty</label>
          <input type="number" min="1" value="${item.quantity||1}" style="font-size:13px;width:100%"
            oninput="_manualItems[${i}].quantity=parseInt(this.value)||1">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Charged ($)</label>
          <input type="number" step="0.01" min="0" value="${item.charged_amount||0}" placeholder="0.00"
            style="font-size:13px;width:100%" oninput="_manualItems[${i}].charged_amount=parseFloat(this.value)||0">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Service Date</label>
          <input type="date" value="${svcDate}" style="font-size:13px;width:100%"
            oninput="_manualItems[${i}].service_date=this.value">
        </div>
        <div style="padding-top:18px">
          <button onclick="removeManualItem(${i})" style="background:#FEE2E2;color:#991B1B;border:none;border-radius:5px;padding:6px 10px;cursor:pointer" data-tip="Remove this line item">✕</button>
        </div>
        <div id="mb-med-${i}" style="grid-column:2/span 4;font-size:11px;color:var(--teal);min-height:14px"></div>
      </div>
    </div>`;
  }).join('');
}


async function submitManualBill() {
  const provider = document.getElementById('mb-provider').value.trim();
  if (!provider) { toast('Provider name is required','error'); return; }
  const payload = {
    provider_name: provider,
    bill_date:     document.getElementById('mb-date').value,
    total_charged: parseFloat(document.getElementById('mb-charged').value)||0,
    total_covered: parseFloat(document.getElementById('mb-covered').value)||0,
    patient_owed:  parseFloat(document.getElementById('mb-owed').value)||0,
    project_id:    document.getElementById('mb-project').value||null,
    notes:         document.getElementById('mb-notes').value,
    line_items:    _manualItems.map(li => ({
      cpt_code:       li.cpt_code==='UNLISTED'?'':li.cpt_code,
      description:    li.description,
      quantity:       li.quantity||1,
      charged_amount: parseFloat(li.charged_amount)||0,
      service_date:   li.service_date||'',
    })),
  };
  try {
    const bill = await apiFetch('/api/bills/manual', 'POST', payload);
    toast('Manual bill saved!','success');
    bills.unshift(bill);
    await loadDashboard();
    showPage('bills');
  } catch(e) { toast(e.message,'error'); }
}

// ═══════════════════════════════════════════════════════════════════════════
// EDIT BILL
// ═══════════════════════════════════════════════════════════════════════════
let _editItems = [];
let _editBillId = '';

async function editBill(billId) {
  try {
    const b = await apiFetch(`/api/bills/${billId}`);
    _editBillId = billId;
    _editItems  = (b.line_items||[]).map(li => ({...li}));

    document.getElementById('editBillTitle').textContent = b.is_manual ? '✏️ Edit Manual Bill' : '✏️ Edit Scanned Bill';
    document.getElementById('eb-bill-id').value = billId;
    document.getElementById('eb-provider').value = b.provider_name||'';
    document.getElementById('eb-date').value     = (b.bill_date||'').substring(0,10);
    document.getElementById('eb-charged').value  = b.total_charged||0;
    document.getElementById('eb-covered').value  = b.total_covered||0;
    document.getElementById('eb-owed').value     = b.patient_owed||0;

    // Project dropdown
    const ep = document.getElementById('eb-project');
    ep.innerHTML = '<option value="">— No Project —</option>';
    projects.forEach(p => ep.insertAdjacentHTML('beforeend',
      `<option value="${p.id}" ${p.id===b.project_id?'selected':''}>${p.name}</option>`));

    // Show raw text if available
    const ocrCard = document.getElementById('eb-ocr-card');
    const rawText = b.raw_text||'';
    if (rawText && rawText.length > 5) {
      ocrCard.style.display = '';
      document.getElementById('eb-raw-text').textContent = rawText.substring(0, 2000) + (rawText.length>2000?' …[truncated]':'');
    } else {
      ocrCard.style.display = 'none';
    }

    renderEditItems();
    showPage('edit-bill');
  } catch(e) { toast('Failed to load bill: '+e.message,'error'); }
}

function addEditLineItem() {
  _editItems.push({ cpt_code:'', description:'', quantity:1, charged_amount:0, service_date:'' });
  renderEditItems();
  recalcEditTotal();
  const idx = _editItems.length-1;
  setTimeout(() => { const el=document.getElementById(`eb-cpt-${idx}`); if(el) el.focus(); }, 50);
}

function removeEditItem(idx) {
  _editItems.splice(idx,1);
  renderEditItems();
  recalcEditTotal();
}

function renderEditItems() {
  const container = document.getElementById('eb-lineitems');
  const noItems   = document.getElementById('eb-noitems');
  if (!container) return;
  noItems.style.display = _editItems.length ? 'none' : '';
  container.innerHTML = _editItems.map((item, i) => {
    const cpt  = (item.cpt_code||'').replace(/"/g,'&quot;');
    const desc = (item.description||'').replace(/"/g,'&quot;');
    const svcDate = (item.service_date||'').substring(0,10);
    const medRef  = item.medicare_rate > 0
      ? `<div style="grid-column:2/span 4;font-size:11px;color:var(--teal);margin-top:2px">
           ℹ️ Medicare rate: <b>$${item.medicare_rate.toFixed(2)}</b>
           ${item.charged_amount>0 ? '· <b>'+(((item.charged_amount/item.medicare_rate)-1)*100).toFixed(0)+'%</b> above Medicare' : ''}
         </div>` : '';
    return `<div style="position:relative;background:#F8FAFC;border-radius:8px;padding:10px;margin-bottom:10px">
      <div style="display:grid;grid-template-columns:150px 1fr 60px 110px 110px 32px;gap:8px;align-items:end">
        <div style="position:relative">
          <label style="font-size:11px;display:block;margin-bottom:3px">CPT Code <span style="color:var(--mid)">(type to search)</span></label>
          <input id="eb-cpt-${i}" type="text" value="${cpt}" placeholder="e.g. 99213"
            autocomplete="off" style="font-size:13px;width:100%"
            oninput="_editItems[${i}].cpt_code=this.value;cptAutocomplete(this,'eb-desc-${i}','eb-med-${i}')">
          <div id="eb-dd-${i}" style="display:none;position:absolute;top:100%;left:0;width:340px;background:#fff;border:1px solid #CBD5E1;border-radius:6px;max-height:200px;overflow-y:auto;z-index:6000;box-shadow:0 4px 12px rgba(0,0,0,.15)"></div>
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Description</label>
          <input id="eb-desc-${i}" type="text" value="${desc}" placeholder="Service description"
            style="font-size:13px;width:100%" oninput="_editItems[${i}].description=this.value">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Qty</label>
          <input type="number" min="1" value="${item.quantity||1}" style="font-size:13px;width:100%"
            oninput="_editItems[${i}].quantity=parseInt(this.value)||1;recalcEditTotal()">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Charged ($)</label>
          <input type="number" step="0.01" min="0" value="${item.charged_amount||0}" placeholder="0.00"
            style="font-size:13px;width:100%" oninput="_editItems[${i}].charged_amount=parseFloat(this.value)||0;recalcEditTotal()">
        </div>
        <div>
          <label style="font-size:11px;display:block;margin-bottom:3px">Service Date</label>
          <input type="date" value="${svcDate}" style="font-size:13px;width:100%"
            oninput="_editItems[${i}].service_date=this.value">
        </div>
        <div style="padding-top:18px">
          <button onclick="removeEditItem(${i})" style="background:#FEE2E2;color:#991B1B;border:none;border-radius:5px;padding:6px 10px;cursor:pointer" data-tip="Remove this line item">✕</button>
        </div>
        <div id="eb-med-${i}" style="grid-column:2/span 4;font-size:11px;color:var(--teal);margin-top:2px;min-height:14px">${item.medicare_rate>0?'ℹ️ Medicare rate: $'+item.medicare_rate.toFixed(2):''}</div>
      </div>
    </div>`;
  }).join('');
}


function recalcEditTotal() {
  var total = _editItems.reduce(function(sum, li) {
    return sum + (parseFloat(li.charged_amount) || 0) * (parseInt(li.quantity) || 1);
  }, 0);
  var el = document.getElementById('eb-charged');
  if (el) el.value = total.toFixed(2);
}

async function saveEditBill() {
  const billId = document.getElementById('eb-bill-id').value;
  if (!billId) return;
  const btn = document.getElementById('saveEditBtn');
  btn.disabled = true; btn.textContent = 'Saving…';
  try {
    const payload = {
      provider_name: document.getElementById('eb-provider').value.trim(),
      bill_date:     document.getElementById('eb-date').value,
      total_charged: parseFloat(document.getElementById('eb-charged').value)||0,
      total_covered: parseFloat(document.getElementById('eb-covered').value)||0,
      patient_owed:  parseFloat(document.getElementById('eb-owed').value)||0,
      project_id:    document.getElementById('eb-project').value||null,
      line_items:    _editItems.map(li => ({
        cpt_code:       li.cpt_code==='UNLISTED'?'':li.cpt_code,
        description:    li.description||'',
        quantity:       parseInt(li.quantity)||1,
        charged_amount: parseFloat(li.charged_amount)||0,
        service_date:   li.service_date||'',
      })),
    };
    await apiFetch(`/api/bills/${billId}`, 'PUT', payload);
    toast('Bill updated!','success');
    await loadDashboard();
    showPage('bills');
  } catch(e) { toast('Save failed: '+e.message,'error'); }
  finally { btn.disabled=false; btn.textContent='💾 Save Changes'; }
}

// ═══════════════════════════════════════════════════════════════════════════
// ALL LETTERS
// ═══════════════════════════════════════════════════════════════════════════
let _editingLetterId = null;

async function loadAllLetters() {
  const container = document.getElementById('allLettersContainer');
  if (!container) return;
  container.innerHTML = '<p style="color:var(--mid)">Loading…</p>';
  try {
    const letters = await apiFetch('/api/letters');
    if (!letters || !letters.length) {
      container.innerHTML = '<p style="color:var(--mid)">No letters generated yet. Analyze bills and click ✉️ Letter.</p>';
      return;
    }
    container.innerHTML = `<div class="card" style="padding:0;overflow:hidden">
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr style="background:#F8FAFC;border-bottom:2px solid #E2E8F0">
          <th style="text-align:left;padding:10px 14px">Type</th>
          <th style="text-align:left;padding:10px 14px">Bill / Provider</th>
          <th style="text-align:left;padding:10px 14px">Status</th>
          <th style="text-align:left;padding:10px 14px">Created</th>
          <th style="text-align:left;padding:10px 14px">Actions</th>
        </tr></thead>
        <tbody>${letters.map(l => {
          const bill = bills.find(b => b.id === l.bill_id);
          const billName = bill ? (bill.provider_name || bill.filename || 'Bill').substring(0, 35) : l.bill_id.substring(0, 8) + '…';
          const typeLabel = (l.letter_type || '').replace(/_/g, ' ');
          const created = l.created_at ? new Date(l.created_at).toLocaleDateString() : '—';
          return `<tr style="border-bottom:1px solid #F1F5F9" id="letter-row-${l.id}">
            <td style="padding:10px 14px;font-weight:500">${typeLabel}</td>
            <td style="padding:10px 14px;color:var(--mid)">${billName}</td>
            <td style="padding:10px 14px"><span class="badge badge-${l.status}">${l.status}</span></td>
            <td style="padding:10px 14px;color:var(--mid)">${created}</td>
            <td style="padding:10px 14px">
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="btn btn-outline btn-sm" onclick="viewLetter('${l.id}')" data-tip="View letter content">👁 View</button>
                <button class="btn btn-outline btn-sm" onclick="openLetterEdit('${l.id}')" data-tip="Edit letter text">✏️ Edit</button>
                <button class="btn btn-primary btn-sm" onclick="window.open('${API}/api/letters/${l.id}/download?token=${token}','_blank')" data-tip="Download letter file">⬇ Download</button>
                <button class="btn btn-sm" style="background:#FEE2E2;color:#991B1B;border:1px solid #FECACA" onclick="deleteLetter('${l.id}')" data-tip="Permanently delete this letter">🗑 Delete</button>
              </div>
            </td>
          </tr>`;
        }).join('')}
        </tbody>
      </table>
    </div>`;
  } catch(e) { container.innerHTML = `<p style="color:var(--red)">Error: ${e.message}</p>`; }
}

function viewLetter(letterId) {
  apiFetch(`/api/letters/${letterId}`).then(letter => {
    if (!letter || !letter.content) { toast('No letter content available','error'); return; }
    document.getElementById('letterEditTitle').textContent = 'View Letter — ' + (letter.letter_type||'').replace(/_/g,' ');
    document.getElementById('letterEditContent').value = letter.content;
    document.getElementById('letterEditContent').readOnly = true;
    document.getElementById('saveLetterEditBtn').style.display = 'none';
    _editingLetterId = null;
    document.getElementById('letterEditModal').style.display = 'flex';
  }).catch(e => toast('Could not load letter: ' + e.message, 'error'));
}

function openLetterEdit(letterId) {
  apiFetch(`/api/letters/${letterId}`).then(letter => {
    if (!letter) { toast('Letter not found','error'); return; }
    document.getElementById('letterEditTitle').textContent = 'Edit Letter — ' + (letter.letter_type||'').replace(/_/g,' ');
    document.getElementById('letterEditContent').value = letter.content || '';
    document.getElementById('letterEditContent').readOnly = false;
    document.getElementById('saveLetterEditBtn').style.display = '';
    _editingLetterId = letterId;
    document.getElementById('letterEditModal').style.display = 'flex';
  }).catch(e => toast('Could not load letter: ' + e.message, 'error'));
}

function closeLeterEdit() {
  document.getElementById('letterEditModal').style.display = 'none';
  _editingLetterId = null;
}

async function saveLetterEdit() {
  if (!_editingLetterId) return;
  const btn = document.getElementById('saveLetterEditBtn');
  btn.disabled = true; btn.textContent = 'Saving…';
  try {
    const content = document.getElementById('letterEditContent').value;
    await apiFetch(`/api/letters/${_editingLetterId}`, 'PUT', { content });
    toast('Letter saved!', 'success');
    closeLeterEdit();
    loadAllLetters();
  } catch(e) { toast('Save failed: ' + e.message, 'error'); }
  finally { btn.disabled=false; btn.textContent='💾 Save Changes'; }
}

async function deleteLetter(letterId) {
  if (!confirm('Permanently delete this letter? This cannot be undone.')) return;
  try {
    await apiFetch(`/api/letters/${letterId}`, 'DELETE');
    toast('Letter deleted', 'success');
    const row = document.getElementById(`letter-row-${letterId}`);
    if (row) row.remove();
  } catch(e) { toast('Delete failed: ' + e.message, 'error'); }
}

async function confirmShutdown() {
  if (!confirm('Shut down the Consumer Medical AI server?\n\nThe app will stop responding until the server is restarted.')) return;
  try {
    await apiFetch('/api/system/shutdown', 'POST');
    toast('Server is shutting down…', 'success');
    setTimeout(function() {
      document.body.innerHTML = '<div style="display:flex;height:100vh;align-items:center;justify-content:center;font-family:sans-serif;color:#64748B"><div style="text-align:center"><div style="font-size:48px;margin-bottom:16px">⏹️</div><h2>Server Stopped</h2><p>The Consumer Medical AI server has been shut down.<br>Restart it by running START.bat (Windows) or the start command.</p></div></div>';
    }, 1200);
  } catch(e) { toast('Shutdown failed: ' + e.message, 'error'); }
}

// ═══════════════════════════════════════════════════════════════════════════
// PROJECT LETTERS
// ═══════════════════════════════════════════════════════════════════════════
async function loadProjectLetters(projectId) {
  const el = document.getElementById('projectLettersList');
  if (!el) return;
  if (!projectId) { el.innerHTML='<p style="color:var(--mid);font-size:13px">Select a project to see its letters.</p>'; return; }
  try {
    const letters = await apiFetch(`/api/projects/${projectId}/letters`);
    if (!letters.length) {
      el.innerHTML = '<p style="color:var(--mid);font-size:13px">No letters generated for this project yet. Analyze bills and click ✉️ Letter.</p>';
      return;
    }
    el.innerHTML = `<table style="width:100%;font-size:13px">
      <thead><tr style="border-bottom:1px solid #E2E8F0">
        <th style="text-align:left;padding:6px 8px">Type</th>
        <th style="text-align:left;padding:6px 8px">Bill</th>
        <th style="text-align:left;padding:6px 8px">Status</th>
        <th style="text-align:left;padding:6px 8px">Created</th>
        <th style="text-align:left;padding:6px 8px">Actions</th>
      </tr></thead>
      <tbody>${letters.map(l => {
        const bill = bills.find(b=>b.id===l.bill_id);
        return `<tr style="border-bottom:1px solid #F1F5F9">
          <td style="padding:6px 8px">${(l.letter_type||'').replace(/_/g,' ')}</td>
          <td style="padding:6px 8px">${bill?bill.filename.substring(0,30):'—'}</td>
          <td style="padding:6px 8px"><span class="badge badge-${l.status}">${l.status}</span></td>
          <td style="padding:6px 8px">${new Date(l.created_at).toLocaleDateString()}</td>
          <td style="padding:6px 8px"><button class="btn btn-outline btn-sm" onclick="downloadLetterById('${l.id}')">⬇ Download</button></td>
        </tr>`;}).join('')}
      </tbody></table>`;
  } catch(e) { el.innerHTML=`<p style="color:var(--red);font-size:13px">Error: ${e.message}</p>`; }
}

async function downloadLetterById(letterId) {
  try {
    window.open(`${API}/api/letters/${letterId}/download?token=${token}`, '_blank');
  } catch(e) { toast(e.message,'error'); }
}

// CPT DATABASE
// ═══════════════════════════════════════════════════════════════════════════
async function loadCptStatus() {
  const body = document.getElementById('cptStatusBody');
  const adminActions = document.getElementById('cptAdminActions');
  body.innerHTML = '<p style="color:var(--mid);font-size:13px">Loading…</p>';
  try {
    const s = await apiFetch('/api/system/cpt-status');
    const lastUpdate = s.last_update_str || 'Never';
    const cats = s.categories || {};
    const catHtml = Object.entries(cats)
      .sort((a,b) => b[1]-a[1])
      .map(([k,v]) => `<span class="model-chip">${k}: ${v}</span>`)
      .join('');
    body.innerHTML = `
      <div class="log-kv" style="margin-bottom:12px"><table>
        <tr><td>Total CPT codes</td><td><strong>${s.total_codes.toLocaleString()}</strong></td></tr>
        <tr><td>Last updated</td><td>${lastUpdate}</td></tr>
        <tr><td>Next scheduled update</td><td>${s.next_update}</td></tr>
        <tr><td>CMS MPFS codes</td><td>${s.cms_count.toLocaleString()}</td></tr>
        <tr><td>CMS Lab codes</td><td>${s.lab_count.toLocaleString()}</td></tr>
        <tr><td>Bundled fallback codes</td><td>${s.bundled_count}</td></tr>
      </table></div>
      <div style="margin-top:8px"><strong style="font-size:12px;color:var(--mid)">Categories:</strong>
        <div style="margin-top:6px">${catHtml || '<span style="color:var(--mid)">Loading…</span>'}</div>
      </div>`;
    if (currentUser?.role === 'admin' && adminActions) adminActions.style.display = '';
  } catch(e) {
    body.innerHTML = `<p style="color:var(--red);font-size:13px">${e.message}</p>`;
  }
}

async function refreshCptDb() {
  const btn = document.getElementById('cptRefreshBtn');
  btn.disabled = true; btn.innerHTML = '<div class="spin"></div> Downloading from CMS…';
  try {
    await apiFetch('/api/system/cpt-update', 'POST');
    toast('CPT download started — check logs for progress', 'success');
    setTimeout(loadCptStatus, 5000);
  } catch(e) { toast(e.message, 'error'); }
  finally {
    setTimeout(() => { btn.disabled=false; btn.innerHTML='⬇ Download Fresh CPT Data from CMS'; }, 3000);
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// UTILITIES
// ═══════════════════════════════════════════════════════════════════════════
function closeModal(id) { document.getElementById(id).style.display='none'; }
document.addEventListener('click', e=>{ if(e.target.classList.contains('modal-backdrop')) e.target.style.display='none'; });
document.addEventListener('keydown', e=>{
  if(e.key==='Escape'){ closeViewer(); document.querySelectorAll('.modal-backdrop').forEach(m=>m.style.display='none'); }
});

function toast(msg, type='') {
  const t = document.getElementById('toast');
  t.textContent=msg; t.className='show'+(type?' '+type:'');
  setTimeout(()=>t.className='',3500);
}
function escHtml(s){ return (s||'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;'); }
</script>
</body>
</html>"""


@app.get("/", include_in_schema=False)
async def root():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/ui")

@app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
@app.get("/ui/{path:path}", response_class=HTMLResponse, include_in_schema=False)
async def serve_ui():
    return HTMLResponse(
        content=UI_HTML,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        }
    )


@app.get("/health", include_in_schema=False)
async def health_redirect():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/api/health")


@app.get("/", include_in_schema=False)
async def root():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/ui")

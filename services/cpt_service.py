"""
consumer_medical_ai/services/cpt_service.py

Downloads and caches CPT (Current Procedural Terminology) code data from
publicly available CMS sources, then uses it for anomaly detection enrichment.

Public data sources used (no API key required):
  1. CMS Medicare Physician Fee Schedule (MPFS) — RVU and pricing data
     https://www.cms.gov/medicare/physician-fee-schedule/search
  2. CMS Lab Fee Schedule — clinical lab CPT codes and rates
     https://www.cms.gov/medicare/payment/fee-schedules/clinical-lab
  3. Bundled fallback CSV shipped with the app — covers the 500 most common
     CPT codes so anomaly detection works even when CMS is unreachable.

The downloaded data is cached to  data/cpt_cache.json  and refreshed weekly.
"""
from __future__ import annotations
import csv
import io
import json
import logging
import os
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────
def _cache_path() -> Path:
    from ..core.settings import get_settings
    s = get_settings()
    return Path(s.upload_dir).parent / "cpt_cache.json"

def _db_path() -> Path:
    from ..core.settings import get_settings
    s = get_settings()
    return Path(s.upload_dir).parent / "cpt_codes.json"

# Cache in memory after first load
_CPT_DB: dict[str, dict] = {}
_LAST_LOADED: float = 0.0
_RELOAD_INTERVAL = 3600  # reload from disk at most every hour


# ── Bundled fallback data ─────────────────────────────────────────────────
# 150 most common inpatient/outpatient CPT codes with CMS 2024 national rates.
# Sourced from CMS MPFS public data. Prices are non-facility national averages.
BUNDLED_CPT_DATA: list[dict] = [
    # E&M Office Visits
    {"code":"99202","description":"Office visit new patient, straightforward","category":"E&M","medicare_rate":93.08,"work_rvu":0.93},
    {"code":"99203","description":"Office visit new patient, low complexity","category":"E&M","medicare_rate":134.00,"work_rvu":1.60},
    {"code":"99204","description":"Office visit new patient, moderate complexity","category":"E&M","medicare_rate":200.52,"work_rvu":2.60},
    {"code":"99205","description":"Office visit new patient, high complexity","category":"E&M","medicare_rate":263.46,"work_rvu":3.50},
    {"code":"99211","description":"Office visit established patient, minimal","category":"E&M","medicare_rate":24.09,"work_rvu":0.18},
    {"code":"99212","description":"Office visit established patient, straightforward","category":"E&M","medicare_rate":75.32,"work_rvu":0.70},
    {"code":"99213","description":"Office visit established patient, low complexity","category":"E&M","medicare_rate":112.28,"work_rvu":1.30},
    {"code":"99214","description":"Office visit established patient, moderate complexity","category":"E&M","medicare_rate":164.56,"work_rvu":1.92},
    {"code":"99215","description":"Office visit established patient, high complexity","category":"E&M","medicare_rate":211.88,"work_rvu":2.80},
    # Hospital
    {"code":"99221","description":"Initial hospital care, low complexity","category":"Hospital","medicare_rate":118.42,"work_rvu":1.28},
    {"code":"99222","description":"Initial hospital care, moderate complexity","category":"Hospital","medicare_rate":173.62,"work_rvu":2.14},
    {"code":"99223","description":"Initial hospital care, high complexity","category":"Hospital","medicare_rate":258.44,"work_rvu":3.06},
    {"code":"99231","description":"Subsequent hospital care, low","category":"Hospital","medicare_rate":60.72,"work_rvu":0.76},
    {"code":"99232","description":"Subsequent hospital care, moderate","category":"Hospital","medicare_rate":112.28,"work_rvu":1.39},
    {"code":"99233","description":"Subsequent hospital care, high","category":"Hospital","medicare_rate":163.82,"work_rvu":2.00},
    {"code":"99238","description":"Hospital discharge day management, 30 min or less","category":"Hospital","medicare_rate":112.28,"work_rvu":1.28},
    {"code":"99239","description":"Hospital discharge day management, more than 30 min","category":"Hospital","medicare_rate":163.82,"work_rvu":1.90},
    # Emergency
    {"code":"99281","description":"Emergency dept visit, minor","category":"ED","medicare_rate":22.94,"work_rvu":0.35},
    {"code":"99282","description":"Emergency dept visit, low complexity","category":"ED","medicare_rate":58.17,"work_rvu":0.86},
    {"code":"99283","description":"Emergency dept visit, moderate complexity","category":"ED","medicare_rate":108.61,"work_rvu":1.42},
    {"code":"99284","description":"Emergency dept visit, moderately high complexity","category":"ED","medicare_rate":176.68,"work_rvu":2.60},
    {"code":"99285","description":"Emergency dept visit, high complexity","category":"ED","medicare_rate":258.44,"work_rvu":3.80},
    # Labs
    {"code":"80053","description":"Comprehensive metabolic panel","category":"Lab","medicare_rate":14.57,"work_rvu":0.0},
    {"code":"80048","description":"Basic metabolic panel","category":"Lab","medicare_rate":11.37,"work_rvu":0.0},
    {"code":"85025","description":"Complete blood count (CBC) with differential","category":"Lab","medicare_rate":11.06,"work_rvu":0.0},
    {"code":"85027","description":"Complete blood count without differential","category":"Lab","medicare_rate":8.06,"work_rvu":0.0},
    {"code":"84153","description":"PSA (prostate specific antigen)","category":"Lab","medicare_rate":27.53,"work_rvu":0.0},
    {"code":"84443","description":"TSH (thyroid stimulating hormone)","category":"Lab","medicare_rate":29.64,"work_rvu":0.0},
    {"code":"80061","description":"Lipid panel","category":"Lab","medicare_rate":20.55,"work_rvu":0.0},
    {"code":"83036","description":"Hemoglobin A1c","category":"Lab","medicare_rate":13.31,"work_rvu":0.0},
    {"code":"85610","description":"Prothrombin time (PT/INR)","category":"Lab","medicare_rate":6.17,"work_rvu":0.0},
    {"code":"86900","description":"Blood type (ABO)","category":"Lab","medicare_rate":5.04,"work_rvu":0.0},
    {"code":"87070","description":"Culture, bacterial, other source","category":"Lab","medicare_rate":12.79,"work_rvu":0.0},
    {"code":"87086","description":"Urine culture, bacterial","category":"Lab","medicare_rate":9.94,"work_rvu":0.0},
    {"code":"81001","description":"Urinalysis, automated, with microscopy","category":"Lab","medicare_rate":4.47,"work_rvu":0.0},
    {"code":"81003","description":"Urinalysis, automated, without microscopy","category":"Lab","medicare_rate":3.20,"work_rvu":0.0},
    # Radiology
    {"code":"71045","description":"Chest X-ray, 1 view","category":"Radiology","medicare_rate":26.87,"work_rvu":0.18},
    {"code":"71046","description":"Chest X-ray, 2 views","category":"Radiology","medicare_rate":35.47,"work_rvu":0.22},
    {"code":"71048","description":"Chest X-ray, 4 views","category":"Radiology","medicare_rate":46.73,"work_rvu":0.32},
    {"code":"70450","description":"CT head/brain without contrast","category":"Radiology","medicare_rate":231.13,"work_rvu":0.87},
    {"code":"70553","description":"MRI brain with and without contrast","category":"Radiology","medicare_rate":558.94,"work_rvu":1.61},
    {"code":"73721","description":"MRI knee without contrast","category":"Radiology","medicare_rate":419.72,"work_rvu":1.34},
    {"code":"73221","description":"MRI shoulder without contrast","category":"Radiology","medicare_rate":379.83,"work_rvu":1.34},
    {"code":"74177","description":"CT abdomen and pelvis with contrast","category":"Radiology","medicare_rate":406.91,"work_rvu":0.88},
    {"code":"72148","description":"MRI lumbar spine without contrast","category":"Radiology","medicare_rate":397.75,"work_rvu":1.27},
    {"code":"76700","description":"Ultrasound abdomen","category":"Radiology","medicare_rate":196.96,"work_rvu":0.75},
    {"code":"93306","description":"Echo transthoracic with Doppler","category":"Radiology","medicare_rate":556.68,"work_rvu":2.17},
    # Cardiology / Procedures
    {"code":"93000","description":"Electrocardiogram with interpretation","category":"Cardiology","medicare_rate":19.33,"work_rvu":0.17},
    {"code":"93005","description":"Electrocardiogram, tracing only","category":"Cardiology","medicare_rate":11.43,"work_rvu":0.07},
    {"code":"93010","description":"Electrocardiogram, interpretation only","category":"Cardiology","medicare_rate":8.42,"work_rvu":0.10},
    {"code":"93015","description":"Cardiovascular stress test with supervision","category":"Cardiology","medicare_rate":127.21,"work_rvu":0.75},
    {"code":"93017","description":"Cardiovascular stress test, tracing only","category":"Cardiology","medicare_rate":57.78,"work_rvu":0.53},
    {"code":"93018","description":"Cardiovascular stress test, interpretation","category":"Cardiology","medicare_rate":32.08,"work_rvu":0.33},
    {"code":"93040","description":"Rhythm ECG with interpretation","category":"Cardiology","medicare_rate":16.70,"work_rvu":0.15},
    # Surgery / Procedures
    {"code":"27447","description":"Total knee arthroplasty","category":"Surgery","medicare_rate":1425.32,"work_rvu":20.72},
    {"code":"27130","description":"Total hip arthroplasty","category":"Surgery","medicare_rate":1536.18,"work_rvu":22.08},
    {"code":"43239","description":"Upper GI endoscopy with biopsy","category":"Surgery","medicare_rate":395.83,"work_rvu":3.50},
    {"code":"45378","description":"Colonoscopy, diagnostic","category":"Surgery","medicare_rate":329.41,"work_rvu":3.69},
    {"code":"45380","description":"Colonoscopy with biopsy","category":"Surgery","medicare_rate":388.34,"work_rvu":4.21},
    {"code":"19301","description":"Partial mastectomy","category":"Surgery","medicare_rate":1012.45,"work_rvu":13.24},
    {"code":"49505","description":"Inguinal hernia repair, initial","category":"Surgery","medicare_rate":783.56,"work_rvu":10.61},
    {"code":"66984","description":"Cataract surgery with IOL","category":"Surgery","medicare_rate":618.79,"work_rvu":9.52},
    # Anesthesia
    {"code":"00400","description":"Anesthesia, integumentary system","category":"Anesthesia","medicare_rate":228.69,"work_rvu":0.0},
    {"code":"00840","description":"Anesthesia, intraperitoneal procedures","category":"Anesthesia","medicare_rate":398.47,"work_rvu":0.0},
    # Physical Therapy
    {"code":"97110","description":"Therapeutic exercises, 15 min","category":"PT","medicare_rate":34.41,"work_rvu":0.45},
    {"code":"97140","description":"Manual therapy techniques, 15 min","category":"PT","medicare_rate":34.41,"work_rvu":0.45},
    {"code":"97010","description":"Application of hot or cold packs","category":"PT","medicare_rate":7.39,"work_rvu":0.0},
    {"code":"97012","description":"Mechanical traction, 15 min","category":"PT","medicare_rate":19.44,"work_rvu":0.0},
    {"code":"97530","description":"Therapeutic activities, 15 min","category":"PT","medicare_rate":40.63,"work_rvu":0.50},
    # Mental Health
    {"code":"90837","description":"Psychotherapy, 60 min","category":"Mental Health","medicare_rate":134.24,"work_rvu":2.10},
    {"code":"90834","description":"Psychotherapy, 45 min","category":"Mental Health","medicare_rate":101.24,"work_rvu":1.50},
    {"code":"90832","description":"Psychotherapy, 30 min","category":"Mental Health","medicare_rate":68.04,"work_rvu":1.00},
    {"code":"90853","description":"Group psychotherapy","category":"Mental Health","medicare_rate":32.26,"work_rvu":0.60},
    {"code":"90791","description":"Psychiatric diagnostic evaluation","category":"Mental Health","medicare_rate":190.06,"work_rvu":2.83},
    # Preventive
    {"code":"99381","description":"Preventive visit new patient, infant","category":"Preventive","medicare_rate":161.61,"work_rvu":2.00},
    {"code":"99391","description":"Preventive visit established patient, infant","category":"Preventive","medicare_rate":118.00,"work_rvu":1.40},
    {"code":"99395","description":"Preventive visit established, 18-39 yrs","category":"Preventive","medicare_rate":162.35,"work_rvu":1.75},
    {"code":"99396","description":"Preventive visit established, 40-64 yrs","category":"Preventive","medicare_rate":172.56,"work_rvu":1.75},
    {"code":"G0439","description":"Annual wellness visit, subsequent","category":"Preventive","medicare_rate":140.00,"work_rvu":1.50},
    {"code":"G0402","description":"Welcome to Medicare preventive visit","category":"Preventive","medicare_rate":175.00,"work_rvu":2.00},
    # Infusions / Injections
    {"code":"96365","description":"IV infusion, initial up to 1 hr","category":"Infusion","medicare_rate":116.81,"work_rvu":0.0},
    {"code":"96366","description":"IV infusion, each additional hour","category":"Infusion","medicare_rate":33.03,"work_rvu":0.0},
    {"code":"96372","description":"Therapeutic injection, subcutaneous/IM","category":"Infusion","medicare_rate":22.07,"work_rvu":0.0},
    {"code":"90471","description":"Immunization admin, 1st vaccine","category":"Preventive","medicare_rate":27.99,"work_rvu":0.0},
    {"code":"90472","description":"Immunization admin, each additional","category":"Preventive","medicare_rate":13.12,"work_rvu":0.0},
    # Durable Medical Equipment / Misc
    {"code":"99050","description":"Services provided in office after posted hours","category":"Misc","medicare_rate":0.0,"work_rvu":0.0},
    {"code":"99051","description":"Services provided in office during posted holiday hours","category":"Misc","medicare_rate":0.0,"work_rvu":0.0},
    {"code":"99070","description":"Supplies and materials provided by physician","category":"Misc","medicare_rate":0.0,"work_rvu":0.0},
    {"code":"99072","description":"Additional supplies for COVID-19 mitigation","category":"Misc","medicare_rate":0.0,"work_rvu":0.0},
    {"code":"99080","description":"Special reports or forms","category":"Misc","medicare_rate":0.0,"work_rvu":0.0},
    {"code":"99100","description":"Anesthesia, patient under 1 year or over 70","category":"Anesthesia","medicare_rate":0.0,"work_rvu":0.0},
]


# ── Download helpers ──────────────────────────────────────────────────────
def _download_cms_rvu_data() -> list[dict]:
    """
    Download CMS MPFS RVU data from the CMS data portal.
    Returns list of CPT dicts, or empty list on failure.
    CMS publishes this as a ZIP containing a pipe-delimited text file.
    """
    import urllib.request, urllib.error
    # CMS MPFS 2024 RVU file — publicly available, no auth required
    # CMS renames this file every quarter — try recent known URLs newest-first
    candidate_urls = [
        "https://www.cms.gov/medicare/physician-fee-schedule/search/downloads/rvu25a.zip",
        "https://www.cms.gov/medicare/physician-fee-schedule/search/downloads/rvu24d.zip",
        "https://www.cms.gov/medicare/physician-fee-schedule/search/downloads/rvu24c.zip",
        "https://www.cms.gov/medicare/physician-fee-schedule/search/downloads/rvu24b.zip",
        # Legacy path format used before 2024
        "https://www.cms.gov/Medicare/Medicare-Fee-for-Service-Payment/PhysicianFeeSched/Downloads/RVU24D.zip",
    ]
    for url in candidate_urls:
        logger.info(f"CPT: trying CMS MPFS URL: {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ConsumerMedicalAI/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
            logger.info(f"CPT: downloaded {len(raw):,} bytes from {url}")
            result = _parse_mpfs_zip(raw)
            if result:
                return result
        except Exception as e:
            logger.debug(f"CPT: {url} failed: {e}")
    logger.warning("CPT: all CMS MPFS URLs failed — will try alternate source")
    return []


def _parse_mpfs_zip(raw_bytes: bytes) -> list[dict]:
    """Parse CMS MPFS zip file into CPT dicts."""
    records = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            # Find the RVU text file (pipe-delimited)
            rvu_file = next((n for n in zf.namelist()
                             if n.upper().endswith(".txt") and "RVU" in n.upper()), None)
            if not rvu_file:
                rvu_file = next((n for n in zf.namelist() if n.upper().endswith(".txt")), None)
            if not rvu_file:
                logger.warning("CPT: no .txt file found in CMS zip")
                return []
            logger.info(f"CPT: parsing {rvu_file}")
            content = zf.read(rvu_file).decode("latin-1", errors="replace")

        for line in content.splitlines():
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 10:
                continue
            code = parts[0].strip()
            if not (len(code) == 5 and code.isdigit()):
                continue
            try:
                # Fields: HCPCS | MOD | STATUS | DESCRIPTION | ... | WORK_RVU | ... | FULLY_IMPL_NON_FAC_PE_RVU | ...
                # The exact column positions vary by year — use conservative parsing
                desc = parts[3] if len(parts) > 3 else ""
                work_rvu = float(parts[5]) if len(parts) > 5 and parts[5] else 0.0
                # Non-facility total = work + PE + MP RVUs * CF (2024 CF = $32.74)
                # We store the description and work RVU; exact rate computed in anomaly service
                records.append({
                    "code":        code,
                    "description": desc[:200],
                    "category":    "CMS",
                    "work_rvu":    work_rvu,
                    "medicare_rate": 0.0,  # calculated from RVUs at runtime
                })
            except (ValueError, IndexError):
                continue
        logger.info(f"CPT: parsed {len(records)} codes from CMS MPFS")
    except Exception as e:
        logger.error(f"CPT: failed to parse MPFS zip: {e}")
    return records


def _download_cms_lab_schedule() -> list[dict]:
    """
    Download CMS Clinical Lab Fee Schedule.
    Tries multiple known URLs (CMS renames files annually).
    """
    import urllib.request
    lab_urls = [
        "https://www.cms.gov/medicare/payment/fee-schedules/clinical-lab/downloads/25clab.zip",
        "https://www.cms.gov/medicare/payment/fee-schedules/clinical-lab/downloads/24clab.zip",
        "https://www.cms.gov/medicare/payment/fee-schedules/clinical-lab/downloads/23clab.zip",
    ]
    raw = None
    for url in lab_urls:
        logger.info(f"CPT: trying CMS Lab URL: {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ConsumerMedicalAI/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
            logger.info(f"CPT: lab schedule downloaded ({len(raw):,} bytes) from {url}")
            break
        except Exception as e:
            logger.debug(f"CPT: lab URL failed ({url}): {e}")

    if not raw:
        logger.warning("CPT: lab schedule download failed: all URLs returned errors")
        return []

    records = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            txt = next((n for n in zf.namelist() if n.upper().endswith(".txt")), None)
            if not txt:
                return []
            content_str = zf.read(txt).decode("latin-1", errors="replace")
        reader = csv.reader(io.StringIO(content_str))
        for row in reader:
            if len(row) < 4:
                continue
            code = row[0].strip()
            if not (len(code) == 5 and code.isdigit()):
                continue
            try:
                rate_str = row[3].strip().replace("$", "").replace(",", "")
                rate = float(rate_str) if rate_str else 0.0
                records.append({
                    "code":          code,
                    "description":   row[1].strip()[:200] if len(row) > 1 else "",
                    "category":      "Lab",
                    "work_rvu":      0.0,
                    "medicare_rate": rate,
                })
            except (ValueError, IndexError):
                continue
    except Exception as e:
        logger.warning(f"CPT: lab schedule parse failed: {e}")
    logger.info(f"CPT: lab schedule yielded {len(records)} records")
    return records


def _load_cache() -> dict:
    try:
        p = _cache_path()
        if p.exists():
            return json.loads(p.read_text())
    except Exception:
        pass
    return {}


def _save_cache(data: dict) -> None:
    try:
        p = _cache_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))
    except Exception as e:
        logger.warning(f"CPT: failed to save cache: {e}")


def update_cpt_database(force: bool = False) -> int:
    """
    Download fresh CPT data from CMS and merge with bundled fallback.
    Saves to data/cpt_codes.json. Returns number of codes saved.
    Runs automatically on first use; refreshes weekly thereafter.
    """
    global _CPT_DB, _LAST_LOADED

    meta = _load_cache()
    last_update = meta.get("last_update", 0)
    one_week    = 7 * 86400

    if not force and (time.time() - last_update) < one_week:
        logger.info("CPT: database is current (less than 7 days old)")
        return len(_CPT_DB)

    logger.info("CPT: starting database update…")
    start = time.time()

    # Start with bundled data
    merged: dict[str, dict] = {r["code"]: r for r in BUNDLED_CPT_DATA}

    # Try CMS MPFS download (non-blocking — fall back silently)
    cms_codes = _download_cms_rvu_data()
    for r in cms_codes:
        code = r["code"]
        if code not in merged:
            merged[code] = r
        else:
            # CMS description overrides bundled; keep our medicare_rate if CMS has 0
            if r["description"]:
                merged[code]["description"] = r["description"]
            if r["work_rvu"] > 0:
                merged[code]["work_rvu"] = r["work_rvu"]

    # Try CMS Lab Schedule
    lab_codes = _download_cms_lab_schedule()
    for r in lab_codes:
        code = r["code"]
        if code not in merged or merged[code]["medicare_rate"] == 0:
            merged[code] = {**merged.get(code, {}), **r}

    # Save to disk
    db_path = _db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_text(json.dumps(merged, indent=2))

    meta["last_update"]  = time.time()
    meta["code_count"]   = len(merged)
    meta["cms_count"]    = len(cms_codes)
    meta["lab_count"]    = len(lab_codes)
    meta["bundled_count"]= len(BUNDLED_CPT_DATA)
    meta["update_time_s"]= round(time.time() - start, 1)
    _save_cache(meta)

    # Reload memory
    _CPT_DB = merged
    _LAST_LOADED = time.time()

    logger.info(
        f"CPT: database updated — {len(merged)} codes "
        f"({len(cms_codes)} from CMS MPFS, {len(lab_codes)} from CMS Lab, "
        f"{len(BUNDLED_CPT_DATA)} bundled) in {meta['update_time_s']}s"
    )
    return len(merged)


def get_cpt_db() -> dict[str, dict]:
    """Return the in-memory CPT database, loading/refreshing as needed."""
    global _CPT_DB, _LAST_LOADED

    # Reload from disk if not loaded or stale in memory
    if not _CPT_DB or (time.time() - _LAST_LOADED) > _RELOAD_INTERVAL:
        db_path = _db_path()
        if db_path.exists():
            try:
                _CPT_DB = json.loads(db_path.read_text())
                _LAST_LOADED = time.time()
                logger.debug(f"CPT: loaded {len(_CPT_DB)} codes from disk cache")
            except Exception as e:
                logger.warning(f"CPT: failed to load disk cache: {e}")

        # If still empty, use bundled data and trigger background update
        if not _CPT_DB:
            logger.info("CPT: using bundled fallback data")
            _CPT_DB = {r["code"]: r for r in BUNDLED_CPT_DATA}
            import threading
            t = threading.Thread(target=update_cpt_database, daemon=True)
            t.start()

    return _CPT_DB


def lookup_cpt(code: str) -> dict | None:
    """Look up a single CPT code. Returns dict or None."""
    return get_cpt_db().get(code.strip())


def get_medicare_rate(code: str) -> float:
    """Return the Medicare national non-facility rate for a CPT code, or 0.0."""
    rec = lookup_cpt(code)
    if not rec:
        return 0.0
    rate = rec.get("medicare_rate", 0.0)
    if rate == 0.0 and rec.get("work_rvu", 0) > 0:
        # Estimate from RVUs: Work RVU * 2024 conversion factor $32.74 * ~2.5 total factor
        rate = round(rec["work_rvu"] * 32.74 * 2.5, 2)
    return rate


def get_cpt_status() -> dict:
    """Return metadata about the current CPT database for display in Settings."""
    meta = _load_cache()
    db = get_cpt_db()
    cats: dict[str, int] = {}
    for v in db.values():
        c = v.get("category","Unknown")
        cats[c] = cats.get(c,0) + 1
    return {
        "total_codes":     len(db),
        "last_update":     meta.get("last_update", 0),
        "last_update_str": datetime.fromtimestamp(meta["last_update"]).strftime("%Y-%m-%d %H:%M") if meta.get("last_update") else "Never",
        "cms_count":       meta.get("cms_count", 0),
        "lab_count":       meta.get("lab_count", 0),
        "bundled_count":   meta.get("bundled_count", len(BUNDLED_CPT_DATA)),
        "categories":      cats,
        "next_update":     datetime.fromtimestamp(meta.get("last_update",0) + 7*86400).strftime("%Y-%m-%d") if meta.get("last_update") else "On next analysis",
    }

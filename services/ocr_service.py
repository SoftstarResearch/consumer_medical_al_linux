"""
consumer_medical_ai/services/ocr_service.py

Calls Tesseract directly via subprocess — bypasses pytesseract's broken
temp-file handling that causes "Permission denied: ''" on some server
configurations.

Pipeline:
  1. Write image bytes to /tmp/<uuid>.png
  2. Run: tesseract /tmp/<uuid>.png stdout -l eng --psm 6
  3. Capture stdout as the OCR text
  4. Parse fields with LLM (Ollama) or regex fallback
"""
from __future__ import annotations
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from PIL import Image, ImageEnhance

logger = logging.getLogger(__name__)


# ── Tesseract binary location ─────────────────────────────────────────────
def _find_tesseract() -> str:
    """Return path to tesseract binary, raising if not found."""
    from ..core.settings import get_settings
    s = get_settings()

    candidates = [
        s.tesseract_cmd,
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    if sys.platform == "win32":
        candidates += [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.join(os.environ.get("LOCALAPPDATA", ""),
                         r"Programs\Tesseract-OCR\tesseract.exe"),
        ]

    for c in candidates:
        if c and Path(c).exists():
            return c

    found = shutil.which("tesseract")
    if found:
        return found

    raise RuntimeError(
        "Tesseract not found. Install with:\n"
        "  Linux : sudo apt install tesseract-ocr\n"
        "  macOS : brew install tesseract\n"
        "  Windows: winget install UB-Mannheim.TesseractOCR"
    )


def _tesseract_version() -> str:
    try:
        r = subprocess.run([_find_tesseract(), "--version"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.splitlines()[0] if r.stdout else "unknown"
    except Exception as e:
        return f"error: {e}"

logger.info(f"Tesseract: {_tesseract_version()}")


# ── Subprocess OCR — the only reliable method ────────────────────────────
def _run_tesseract(image_path: str) -> str:
    """
    Call tesseract directly. Writes output to stdout.
    Returns extracted text or empty string on failure.
    """
    tess = _find_tesseract()
    cmd = [tess, image_path, "stdout", "-l", "eng", "--psm", "6", "--oem", "3"]
    logger.info(f"OCR: running {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
            env={**os.environ, "OMP_THREAD_LIMIT": "4"},
        )
        # Decode bytes manually — avoids NoneType on Windows when text=True
        # fails due to console code-page issues
        stdout_bytes = result.stdout or b""
        stderr_bytes = result.stderr or b""
        try:
            text = stdout_bytes.decode("utf-8", errors="replace")
        except Exception:
            text = stdout_bytes.decode("latin-1", errors="replace")
        text = text.strip()
        if result.returncode != 0:
            stderr_str = stderr_bytes.decode("utf-8", errors="replace")[:300]
            logger.error(f"OCR: tesseract exit {result.returncode}: {stderr_str}")
        logger.info(f"OCR: tesseract returned {len(text)} chars")
        return text
    except subprocess.TimeoutExpired:
        logger.error("OCR: tesseract timed out after 120s")
        return ""
    except Exception as e:
        logger.error(f"OCR: tesseract subprocess failed: {e}")
        return ""


# ── Image pre-processing ──────────────────────────────────────────────────
def _needs_enhancement(img: Image.Image) -> bool:
    """True only for genuinely dark/low-contrast scanned images."""
    pixels = list(img.convert("L").getdata())
    mean = sum(pixels) / max(len(pixels), 1)
    return mean < 180


def _preprocess(img: Image.Image) -> Image.Image:
    """
    Only enhance dark/low-contrast scans. Leave clean digital images alone —
    aggressive binarisation destroys accuracy on already-clean bills.
    """
    if not _needs_enhancement(img):
        return img.convert("RGB")
    logger.debug("OCR: dark image detected, applying light contrast enhancement")
    img = img.convert("L")
    img = ImageEnhance.Contrast(img).enhance(1.8)
    img = img.point(lambda x: 255 if x > 100 else 0, "L")
    return img.convert("RGB")


# ── Main extraction entry points ──────────────────────────────────────────
def extract_text_from_image(image_bytes: bytes) -> str:
    """OCR image bytes → raw text string."""
    tmp_path = None
    try:
        img = Image.open(io.BytesIO(image_bytes))
        logger.info(f"OCR: image size={img.size} mode={img.mode}")
        processed = _preprocess(img)

        # Write to /tmp with explicit path — never rely on pytesseract's temp handling
        # Use a simple temp path; uuid.hex gives a short name with no spaces
        tmp_path = os.path.join(tempfile.gettempdir(), f"cmai_{uuid.uuid4().hex}.png")
        # On Windows, gettempdir can return a long path — shorten if needed
        if sys.platform == "win32" and " " in tmp_path:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.kernel32.GetShortPathNameW(tmp_path, buf, 260)
            if buf.value:
                tmp_path = buf.value
        processed.save(tmp_path, format="PNG")
        logger.info(f"OCR: wrote temp file {tmp_path} ({os.path.getsize(tmp_path)} bytes)")

        text = _run_tesseract(tmp_path)
        if text:
            logger.info(f"OCR preview: {text[:500].replace(chr(10),' ↵ ')}")
        else:
            logger.error(f"OCR: no text extracted — check tesseract: {_tesseract_version()}")
        return text
    except Exception as e:
        logger.error(f"OCR: extract_text_from_image failed: {e}", exc_info=True)
        return ""
    finally:
        if tmp_path:
            try: os.unlink(tmp_path)
            except OSError: pass


def extract_text_from_pdf(pdf_path: str) -> str:
    """OCR a PDF (via pdf2image) or extract embedded text (via pdfplumber)."""
    from ..core.settings import get_settings
    s = get_settings()
    try:
        from pdf2image import convert_from_path
        kwargs: dict = {}
        if s.poppler_path:
            kwargs["poppler_path"] = str(s.poppler_path)
        images = convert_from_path(pdf_path, dpi=300, **kwargs)
        logger.info(f"OCR: PDF has {len(images)} pages")
        pages = []
        for i, img in enumerate(images):
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            t = extract_text_from_image(buf.getvalue())
            pages.append(t)
            logger.info(f"OCR: page {i+1} → {len(t)} chars")
        return "\n\n--- PAGE BREAK ---\n\n".join(pages)
    except Exception as e:
        logger.warning(f"OCR: pdf2image failed ({e}), trying pdfplumber")
    try:
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:
            pages = [p.extract_text() or "" for p in pdf.pages]
        total = sum(len(p) for p in pages)
        logger.info(f"OCR: pdfplumber extracted {total} chars from {len(pages)} pages")
        return "\n\n--- PAGE BREAK ---\n\n".join(pages)
    except Exception as e:
        logger.error(f"OCR: pdfplumber also failed: {e}")
        return ""


# ── LLM extraction ────────────────────────────────────────────────────────
def _extract_with_llm(raw_text: str) -> dict | None:
    try:
        from ..ai.llm_service import extract_bill_fields
        logger.info("OCR: attempting LLM field extraction…")
        result = extract_bill_fields(raw_text)
        if result:
            logger.info(
                f"OCR: LLM OK — provider='{result.get('provider_name','')}' "
                f"total={result.get('total_charged',0)} "
                f"items={len(result.get('line_items',[]))}"
            )
        else:
            logger.warning("OCR: LLM returned None — using regex")
        return result
    except Exception as e:
        logger.warning(f"OCR: LLM error ({e}) — using regex")
        return None


# ── Regex parser ──────────────────────────────────────────────────────────
class _RegexParser:
    CPT_RE   = re.compile(r"(?<!\d)(\d{5})(?!\d)")
    HCPCS_RE = re.compile(r"\b([A-V][0-9]{4})\b")
    ICD_RE   = re.compile(r"\b([A-Z]\d{2}(?:\.\d{1,4})?)\b")
    NPI_RE   = re.compile(r"NPI[\s:#]*(\d{10})")
    DATE_RE  = re.compile(
        r"\b(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})\b|"
        r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
        re.IGNORECASE)
    # Matches: $1,234.56  |  1,234.56  |  123.45 (bare decimal)
    DOLLAR_RE = re.compile(
        r"\$\s*(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)"
        r"|(?<!\d)(\d{1,3}(?:,\d{3})+(?:\.\d{2})?)"
        r"|(?<!\d)(\d{1,4}\.\d{2})(?!\d)")
    TOTAL_RE   = re.compile(r"total\s*(charges?|amount|billed|due)?|amount\s*(due|billed)|balance\s*due", re.I)
    COVERED_RE = re.compile(r"insurance\s*(paid|amount)|plan\s*(paid|benefit)|covered|benefit\s*paid|amount\s*paid", re.I)
    OWED_RE    = re.compile(r"patient\s*(responsibility|due|balance|pays?|amount)|your\s*share|amount\s*owed|you\s*owe|copay|co-pay|deductible|coinsurance", re.I)

    def _amounts(self, text: str) -> list[float]:
        out = []
        for m in self.DOLLAR_RE.finditer(text):
            v = m.group(1) or m.group(2) or m.group(3) or ""
            try:
                f = float(v.replace(",", ""))
                if f > 0: out.append(f)
            except ValueError:
                pass
        return out

    def parse(self, text: str) -> dict:
        lines = [l for l in text.splitlines() if l.strip()]
        all_amounts = self._amounts(text)
        result = {
            "provider_name": self._provider(lines),
            "bill_date":     self._date(text),
            "npi":           self._npi(text),
            "total_charged": self._near(lines, self.TOTAL_RE) or (max(all_amounts) if all_amounts else 0.0),
            "total_covered": self._near(lines, self.COVERED_RE),
            "patient_owed":  self._near(lines, self.OWED_RE),
            "cpt_codes":     [c for c in dict.fromkeys(self.CPT_RE.findall(text))
                              if not self._is_zip(c, text)],
            "hcpcs_codes":   list(dict.fromkeys(self.HCPCS_RE.findall(text))),
            "icd10_codes":   list(dict.fromkeys(self.ICD_RE.findall(text)))[:10],
            "line_items":    self._line_items(lines),
        }
        logger.info(
            f"Regex: provider='{result['provider_name']}' date='{result['bill_date']}' "
            f"total=${result['total_charged']:.2f} owed=${result['patient_owed']:.2f} "
            f"cpt={result['cpt_codes'][:5]} items={len(result['line_items'])}"
        )
        return result

    def _is_zip(self, code, text):
        return bool(re.search(rf"\b[A-Z]{{2}}\s+{re.escape(code)}\b", text))

    def _provider(self, lines):
        skip = ("date","page","patient","account","bill","invoice","statement",
                "phone","fax","tax","ein","npi","dob","no.","#","dear","to:")
        for line in lines[:12]:
            s = line.strip()
            if 4 <= len(s) <= 90 and not re.search(r"\d{5,}", s):
                if not any(w in s.lower() for w in skip):
                    return s
        return lines[0].strip() if lines else ""

    def _date(self, text):
        m = self.DATE_RE.search(text)
        return (m.group(1) or m.group(2) or "").strip() if m else ""

    def _npi(self, text):
        m = self.NPI_RE.search(text)
        return m.group(1) if m else ""

    def _near(self, lines, pat):
        for i, line in enumerate(lines):
            if pat.search(line):
                for check in lines[i:i+4]:
                    for v in self._amounts(check):
                        return v
        return 0.0

    def _line_items(self, lines):
        items = []
        for line in lines:
            cpts = self.CPT_RE.findall(line)
            if not cpts: continue
            amounts = self._amounts(line)
            if not amounts: continue
            desc = self.CPT_RE.sub("", line)
            desc = re.sub(r"\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}", "", desc)
            desc = self.DOLLAR_RE.sub("", desc)
            desc = re.sub(r"\s{2,}", " ", desc).strip(" -|,:")
            items.append({"cpt_code": cpts[0], "description": desc[:120],
                          "charged_amount": amounts[-1], "quantity": 1})
        return items


_regex_parser = _RegexParser()


# ── Normalise output ──────────────────────────────────────────────────────
def _normalise(data: dict) -> dict:
    def _f(v):
        try: return float(str(v).replace(",","").replace("$","").strip())
        except: return 0.0
    def _s(v): return str(v).strip() if v is not None else ""
    items = [{"cpt_code": _s(li.get("cpt_code","")),
              "description": _s(li.get("description","")),
              "charged_amount": _f(li.get("charged_amount", li.get("amount",0))),
              "quantity": int(li.get("quantity",1) or 1),
              "service_date": _s(li.get("service_date",""))}
             for li in (data.get("line_items") or [])]
    return {
        "provider_name": _s(data.get("provider_name","")),
        "bill_date":     _s(data.get("bill_date","")),
        "npi":           _s(data.get("npi","")),
        "total_charged": _f(data.get("total_charged",0)),
        "total_covered": _f(data.get("total_covered",0)),
        "patient_owed":  _f(data.get("patient_owed",0)),
        "cpt_codes":     [_s(c) for c in (data.get("cpt_codes") or [])],
        "hcpcs_codes":   [_s(c) for c in (data.get("hcpcs_codes") or [])],
        "icd10_codes":   [_s(c) for c in (data.get("icd10_codes") or [])],
        "line_items":    items,
        "raw_text_length": int(data.get("raw_text_length", 0)),
    }


# ── Public API ────────────────────────────────────────────────────────────
def process_bill_file(file_path: str) -> tuple[str, dict]:
    path   = Path(file_path)
    suffix = path.suffix.lower()
    logger.info(f"OCR: processing '{path.name}' ({suffix}) — exists={path.exists()} size={path.stat().st_size if path.exists() else 'N/A'}")

    if not path.exists():
        raise FileNotFoundError(f"Bill file not found: {file_path}")

    if suffix == ".pdf":
        raw_text = extract_text_from_pdf(str(path))
    elif suffix in {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp"}:
        raw_text = extract_text_from_image(path.read_bytes())
    else:
        raise ValueError(f"Unsupported file type: {suffix}")

    logger.info(f"OCR: raw text = {len(raw_text)} chars")
    if not raw_text.strip():
        logger.error(f"OCR: ZERO TEXT from '{path.name}'. tesseract={_tesseract_version()}")

    structured = _extract_with_llm(raw_text) if raw_text.strip() else None
    if not structured:
        structured = _regex_parser.parse(raw_text)

    structured["raw_text_length"] = len(raw_text)
    structured = _normalise(structured)
    item_summary = [(i.get("cpt_code","?"), i.get("charged_amount",0))
                    for i in structured["line_items"][:5]]
    logger.info(
        f"OCR COMPLETE: provider='{structured['provider_name']}' "
        f"date='{structured['bill_date']}' charged=${structured['total_charged']:.2f} "
        f"owed=${structured['patient_owed']:.2f} cpt={structured['cpt_codes'][:3]} "
        f"items={len(structured['line_items'])} sample={item_summary}"
    )
    return raw_text, structured

"""
consumer_medical_ai/services/pipeline.py
End-to-end bill processing pipeline with short-lived DB transactions.

Each stage commits immediately after writing so the write lock is held
for milliseconds rather than the full duration of OCR + LLM processing.
This prevents "database is locked" when multiple bills are uploaded
concurrently against a SQLite backend.
"""
from __future__ import annotations
import logging
from typing import Any

from ..core.database import Bill, LineItem, Anomaly, BillStatus, SessionLocal
from ..core.settings import get_settings
from .ocr_service import process_bill_file
from .anomaly_service import analyze_bill

logger   = logging.getLogger(__name__)
settings = get_settings()


def run_pipeline(bill_id: str, _db_unused=None) -> Bill:
    """
    Full processing pipeline. Opens its own short-lived sessions so that
    the write lock is released between every stage.

    The _db_unused parameter is kept for call-site compatibility but ignored;
    each stage opens and immediately closes its own session.
    """
    _set_status(bill_id, BillStatus.PROCESSING)

    try:
        # ── Stage 1: OCR  (pure CPU / I/O — no DB lock held) ───────────────
        logger.info(f"[{bill_id}] Stage 1: OCR")
        file_path = _get_file_path(bill_id)
        raw_text, extracted = process_bill_file(file_path)

        # ── Stage 2: Persist OCR results + line items (short write) ────────
        logger.info(f"[{bill_id}] Stage 2: Saving OCR results & "
                    f"{len(extracted.get('line_items', []))} line items")
        _save_ocr_results(bill_id, raw_text, extracted)

        # ── Stage 3: Anomaly detection (reads only, then short write) ───────
        logger.info(f"[{bill_id}] Stage 3: Anomaly detection")
        report = _run_anomaly_detection(bill_id, extracted)

        # ── Stage 4: LLM analysis  (slow — NO DB lock held during call) ─────
        logger.info(f"[{bill_id}] Stage 4: LLM analysis")
        llm_explanation = _run_llm(raw_text, extracted, report.summary)

        # ── Stage 5: Persist final analysis (short write) ───────────────────
        analysis = {
            "summary":           report.summary,
            "llm_explanation":   llm_explanation,
            "risk_score":        report.risk_score,
            "potential_savings": report.potential_savings,
            "anomaly_count":     len(report.anomalies),
        }
        _save_analysis(bill_id, analysis)
        logger.info(f"[{bill_id}] Pipeline complete. Risk={report.risk_score:.2f}")

    except Exception as exc:
        logger.exception(f"[{bill_id}] Pipeline failed: {exc}")
        _set_error(bill_id, str(exc))
        raise

    # Return the final bill object for callers that need it
    db = SessionLocal()
    try:
        return db.query(Bill).filter(Bill.id == bill_id).first()
    finally:
        db.close()


# ── Helpers — each opens + closes its own session ──────────────────────────

def _get_file_path(bill_id: str) -> str:
    import time
    # Retry a few times in case the upload commit isn't fully visible yet
    for attempt in range(5):
        db = SessionLocal()
        try:
            bill = db.query(Bill).filter(Bill.id == bill_id).first()
            if not bill:
                raise ValueError(f"Bill {bill_id} not found")
            fp = (bill.file_path or "").strip()
            if fp:
                from pathlib import Path
                p = Path(fp)
                if p.exists():
                    logger.info(f"[{bill_id}] file_path={fp} (exists=True)")
                    return fp
                else:
                    logger.error(f"[{bill_id}] file_path={fp} — FILE DOES NOT EXIST on disk")
                    raise FileNotFoundError(f"Bill file not found on disk: {fp}")
            else:
                if attempt < 4:
                    logger.warning(f"[{bill_id}] file_path is empty (attempt {attempt+1}/5), retrying…")
                    time.sleep(0.5)
                    continue
                logger.error(f"[{bill_id}] file_path is empty after 5 attempts — bill may not have been saved correctly")
                raise ValueError(f"Bill {bill_id} has no file_path stored in database")
        finally:
            db.close()
    raise ValueError(f"Bill {bill_id} file_path could not be resolved")


def _set_status(bill_id: str, status: BillStatus) -> None:
    db = SessionLocal()
    try:
        bill = db.query(Bill).filter(Bill.id == bill_id).first()
        if bill:
            bill.status = status
            db.commit()
    finally:
        db.close()


def _set_error(bill_id: str, message: str) -> None:
    db = SessionLocal()
    try:
        bill = db.query(Bill).filter(Bill.id == bill_id).first()
        if bill:
            bill.status        = BillStatus.ERROR
            bill.error_message = message
            db.commit()
    finally:
        db.close()


def _save_ocr_results(bill_id: str, raw_text: str, extracted: dict) -> None:
    """Write OCR fields and line items in a single short transaction."""
    db = SessionLocal()
    try:
        bill = db.query(Bill).filter(Bill.id == bill_id).first()
        if not bill:
            raise ValueError(f"Bill {bill_id} not found")

        bill.raw_text       = raw_text
        bill.extracted_data = extracted
        bill.provider_name  = extracted.get("provider_name", "")
        bill.bill_date      = extracted.get("bill_date", "")
        bill.total_charged  = extracted.get("total_charged", 0.0)
        bill.total_covered  = extracted.get("total_covered", 0.0)
        bill.patient_owed   = extracted.get("patient_owed", 0.0)

        # Lazy-load CPT DB once for medicare rate lookups
        try:
            from ..services.cpt_service import get_medicare_rate, get_cpt_db
            cpt_db = get_cpt_db()
        except Exception:
            get_medicare_rate = lambda code: 0.0
            cpt_db = {}

        bill_date = extracted.get("bill_date", "")
        for raw_item in extracted.get("line_items", []):
            cpt = raw_item.get("cpt_code", "") or ""
            # Fill description from CPT DB if OCR didn't capture one
            desc = raw_item.get("description", "") or cpt_db.get(cpt, {}).get("description", "")
            # Look up Medicare reference rate
            try:
                med_rate = get_medicare_rate(cpt) if cpt else 0.0
            except Exception:
                med_rate = 0.0
            db.add(LineItem(
                bill_id=bill_id,
                cpt_code=cpt,
                description=desc[:200],
                charged_amount=float(raw_item.get("charged_amount", 0.0) or 0.0),
                quantity=int(raw_item.get("quantity", 1) or 1),
                service_date=raw_item.get("service_date", "") or bill_date,
                medicare_rate=med_rate,
            ))

        db.commit()
    finally:
        db.close()


def _run_anomaly_detection(bill_id: str, extracted: dict):
    """Run anomaly detection; only hold the DB open for reads + one write."""
    db = SessionLocal()
    try:
        line_items = db.query(LineItem).filter(LineItem.bill_id == bill_id).all()
        bill       = db.query(Bill).filter(Bill.id == bill_id).first()
        total_charged = bill.total_charged if bill else extracted.get("total_charged", 0.0)

        report = analyze_bill(line_items, total_charged, db)

        for anom in report.anomalies:
            db.add(Anomaly(
                bill_id=bill_id,
                anomaly_type=anom.anomaly_type,
                cpt_code=anom.cpt_code,
                description=anom.description,
                charged=anom.charged,
                reference=anom.reference,
                overage_pct=anom.overage_pct,
                confidence=anom.confidence,
                evidence=anom.evidence,
            ))

        db.commit()
        return report
    finally:
        db.close()


def _run_llm(raw_text: str, extracted: dict, anomaly_summary: str) -> str:
    """Call LLM with NO database session open — can take many seconds."""
    try:
        from ..ai.llm_service import analyze_bill_with_llm
        return analyze_bill_with_llm(
            raw_text=raw_text,
            extracted_data=extracted,
            anomaly_summary=anomaly_summary,
        )
    except Exception as exc:
        logger.warning(f"LLM analysis skipped: {exc}")
        return anomaly_summary


def _save_analysis(bill_id: str, analysis: dict) -> None:
    db = SessionLocal()
    try:
        bill = db.query(Bill).filter(Bill.id == bill_id).first()
        if bill:
            bill.analysis = analysis
            bill.status   = BillStatus.ANALYZED
            db.commit()
    finally:
        db.close()

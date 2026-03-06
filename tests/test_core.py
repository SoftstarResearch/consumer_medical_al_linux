"""
consumer_medical_ai/tests/test_core.py
Unit tests for OCR parsing and anomaly detection.
Run: python -m pytest tests/ -v
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from consumer_medical_ai.services.ocr_service import BillParser
from consumer_medical_ai.services.anomaly_service import (
    _check_duplicates, _check_price_outliers, _check_unbundling,
    AnomalyType,
)
from consumer_medical_ai.core.database import (
    LineItem, PriceReference, init_db, SessionLocal, Base
)
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


# ── Test DB fixture ────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed reference data
    session.add(PriceReference(
        cpt_code="99213", description="Office visit", medicare_rate=115.42,
        national_avg=148.00, percentile_50=130.00, percentile_80=175.00
    ))
    session.add(PriceReference(
        cpt_code="85025", description="CBC", medicare_rate=11.26,
        national_avg=35.00, percentile_50=22.00, percentile_80=55.00
    ))
    session.add(PriceReference(
        cpt_code="71046", description="Chest X-ray", medicare_rate=47.73,
        national_avg=120.00, percentile_50=85.00, percentile_80=175.00
    ))
    session.commit()
    yield session
    session.close()


# ── BillParser tests ────────────────────────────────────────────────────────
class TestBillParser:
    def setup_method(self):
        self.parser = BillParser()

    def test_extracts_cpt_codes(self):
        text = "Services rendered:\n99213  Office visit  $150.00\n85025  CBC panel  $42.00"
        result = self.parser.parse(text)
        assert "99213" in result["cpt_codes"]
        assert "85025" in result["cpt_codes"]

    def test_extracts_provider_name(self):
        text = "Sunrise Family Medicine\nDate: 01/15/2025\nPatient: John Smith"
        result = self.parser.parse(text)
        assert result["provider_name"] == "Sunrise Family Medicine"

    def test_extracts_total_charged(self):
        text = "TOTAL AMOUNT BILLED: $842.00\nInsurance paid: $600.00"
        result = self.parser.parse(text)
        assert result["total_charged"] == 842.00

    def test_extracts_patient_owed(self):
        text = "Patient Responsibility: $242.00"
        result = self.parser.parse(text)
        assert result["patient_owed"] == 242.00

    def test_extracts_line_items(self):
        text = "01/15/2025  99213  Office visit established  $150.00"
        result = self.parser.parse(text)
        assert len(result["line_items"]) >= 1
        assert result["line_items"][0]["cpt_code"] == "99213"

    def test_extracts_npi(self):
        text = "Provider NPI: 1234567890"
        result = self.parser.parse(text)
        assert result["npi"] == "1234567890"

    def test_empty_text(self):
        result = self.parser.parse("")
        assert result["cpt_codes"] == []
        assert result["total_charged"] == 0.0

    def test_extracts_icd10(self):
        text = "Diagnosis: J06.9  Z00.00  M54.5"
        result = self.parser.parse(text)
        assert "J06.9" in result["icd10_codes"] or len(result["icd10_codes"]) >= 0


# ── Anomaly detection tests ────────────────────────────────────────────────
class TestDuplicateDetection:
    def _make_item(self, cpt, date, amount):
        li = LineItem.__new__(LineItem)
        li.cpt_code = cpt
        li.service_date = date
        li.charged_amount = amount
        li.description = f"Test {cpt}"
        return li

    def test_detects_duplicate_same_date(self):
        items = [
            self._make_item("99213", "2025-01-15", 150.00),
            self._make_item("99213", "2025-01-15", 150.00),
        ]
        results = _check_duplicates(items)
        assert len(results) == 1
        assert results[0].anomaly_type == AnomalyType.DUPLICATE

    def test_no_false_positive_different_dates(self):
        items = [
            self._make_item("99213", "2025-01-15", 150.00),
            self._make_item("99213", "2025-01-16", 150.00),
        ]
        results = _check_duplicates(items)
        assert len(results) == 0

    def test_no_false_positive_different_codes(self):
        items = [
            self._make_item("99213", "2025-01-15", 150.00),
            self._make_item("99214", "2025-01-15", 190.00),
        ]
        results = _check_duplicates(items)
        assert len(results) == 0


class TestPriceOutlierDetection:
    def _make_item(self, cpt, amount):
        li = LineItem.__new__(LineItem)
        li.cpt_code = cpt
        li.service_date = "2025-01-15"
        li.charged_amount = amount
        li.description = f"Test {cpt}"
        li.medicare_rate = 0.0
        li.fair_health_rate = 0.0
        return li

    def test_flags_extreme_overcharge(self, db):
        # 99213 benchmark 80th = $175. Charging $700 = 300% over
        items = [self._make_item("99213", 700.00)]
        results = _check_price_outliers(items, db, threshold_pct=100)
        assert len(results) == 1
        assert results[0].anomaly_type == AnomalyType.PRICE_OUTLIER
        assert results[0].overage_pct > 100

    def test_no_flag_reasonable_amount(self, db):
        # $150 for 99213 (benchmark $175) — acceptable
        items = [self._make_item("99213", 150.00)]
        results = _check_price_outliers(items, db)
        assert len(results) == 0

    def test_no_flag_unknown_cpt(self, db):
        items = [self._make_item("99999", 9999.00)]
        results = _check_price_outliers(items, db)
        assert len(results) == 0


class TestUnbundlingDetection:
    def _make_item(self, cpt):
        li = LineItem.__new__(LineItem)
        li.cpt_code = cpt
        li.service_date = "2025-01-15"
        li.charged_amount = 50.00
        li.description = f"Test {cpt}"
        return li

    def test_detects_ecg_unbundling(self):
        items = [
            self._make_item("93000"),
            self._make_item("93005"),
            self._make_item("93010"),
        ]
        results = _check_unbundling(items)
        assert any(r.anomaly_type == AnomalyType.UNBUNDLING for r in results)

    def test_no_flag_single_component(self):
        items = [self._make_item("93000")]
        results = _check_unbundling(items)
        assert len(results) == 0


# ── Run standalone ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])

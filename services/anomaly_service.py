"""
consumer_medical_ai/services/anomaly_service.py
Detects billing irregularities using:
  1. Rule-based checks (duplicates, coverage gaps)
  2. Statistical price comparison against Medicare / FAIR Health benchmarks
  3. sklearn IsolationForest for unsupervised anomaly scoring
"""

from __future__ import annotations
import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy.orm import Session

from ..core.database import LineItem, PriceReference, AnomalyType
from .cpt_service import get_medicare_rate, get_cpt_db

logger = logging.getLogger(__name__)


# ── Result dataclass ───────────────────────────────────────────────────────
@dataclass
class AnomalyResult:
    anomaly_type:  AnomalyType
    cpt_code:      str
    description:   str
    charged:       float
    reference:     float
    overage_pct:   float
    confidence:    float         # 0.0 → 1.0
    evidence:      str

@dataclass
class AnalysisReport:
    anomalies:        list[AnomalyResult] = field(default_factory=list)
    total_charged:    float = 0.0
    total_reference:  float = 0.0
    potential_savings: float = 0.0
    risk_score:       float = 0.0   # 0.0 (clean) → 1.0 (high risk)
    summary:          str = ""


# ── Price benchmark lookup ─────────────────────────────────────────────────
def _get_price_ref(cpt_code: str, db: Session) -> Optional[PriceReference]:
    """Look up price reference from DB, falling back to CPT service database."""
    ref = db.query(PriceReference).filter(
        PriceReference.cpt_code == cpt_code
    ).first()
    if ref and ref.medicare_rate > 0:
        return ref
    # Fallback: create a transient PriceReference from the CPT service database
    rate = get_medicare_rate(cpt_code)
    if rate > 0:
        cpt_info = get_cpt_db().get(cpt_code, {})
        synthetic = PriceReference()
        synthetic.cpt_code      = cpt_code
        synthetic.description   = cpt_info.get("description", "")
        synthetic.medicare_rate = rate
        synthetic.fair_health_rate = 0.0
        synthetic.source        = "cpt_service"
        return synthetic
    return ref  # may be None


# ── Rule-based checks ──────────────────────────────────────────────────────
def _check_duplicates(line_items: list[LineItem]) -> list[AnomalyResult]:
    """Flag CPT codes billed more than once on the same date."""
    seen: dict[tuple, int] = {}
    results = []
    for item in line_items:
        key = (item.service_date, item.cpt_code)
        seen[key] = seen.get(key, 0) + 1

    for item in line_items:
        key = (item.service_date, item.cpt_code)
        if seen[key] > 1:
            results.append(AnomalyResult(
                anomaly_type=AnomalyType.DUPLICATE,
                cpt_code=item.cpt_code,
                description=item.description,
                charged=item.charged_amount,
                reference=item.charged_amount,
                overage_pct=100.0,
                confidence=0.95,
                evidence=(
                    f"CPT {item.cpt_code} appears {seen[key]} times "
                    f"on {item.service_date or 'the same date'}. "
                    f"Duplicate billing is a violation of CMS billing guidelines."
                )
            ))
    # Deduplicate — only report once per CPT+date combo
    reported: set = set()
    unique = []
    for r in results:
        k = (r.cpt_code,)
        if k not in reported:
            reported.add(k)
            unique.append(r)
    return unique


def _check_price_outliers(
    line_items: list[LineItem],
    db: Session,
    threshold_pct: float = 200.0
) -> list[AnomalyResult]:
    """
    Flag line items where the charged amount exceeds the Medicare rate
    by more than threshold_pct percent.
    Default: flag anything >200% of Medicare rate.
    """
    results = []
    for item in line_items:
        if not item.cpt_code or item.charged_amount <= 0:
            continue
        ref = _get_price_ref(item.cpt_code, db)
        if not ref or ref.medicare_rate <= 0:
            continue

        # Update line item with reference rates
        item.medicare_rate    = ref.medicare_rate
        item.fair_health_rate = ref.percentile_80

        overage = ((item.charged_amount - ref.percentile_80) / ref.percentile_80) * 100
        if overage > threshold_pct:
            confidence = min(0.95, 0.5 + (overage / 1000))
            results.append(AnomalyResult(
                anomaly_type=AnomalyType.PRICE_OUTLIER,
                cpt_code=item.cpt_code,
                description=item.description or ref.description,
                charged=item.charged_amount,
                reference=ref.percentile_80,
                overage_pct=round(overage, 1),
                confidence=round(confidence, 2),
                evidence=(
                    f"CPT {item.cpt_code} billed at ${item.charged_amount:,.2f}, "
                    f"which is {overage:.0f}% above the 80th-percentile "
                    f"benchmark of ${ref.percentile_80:,.2f}. "
                    f"Medicare reference rate: ${ref.medicare_rate:,.2f}."
                )
            ))
    return results


def _check_unbundling(line_items: list[LineItem]) -> list[AnomalyResult]:
    """
    Flag common unbundling patterns — billing component codes separately
    when a comprehensive code should be used.
    """
    # Known unbundling pairs: (component_cpts, comprehensive_cpt, description)
    UNBUNDLE_RULES = [
        ({"85025", "85018"}, "85025",
         "CBC with differential (85025) covers hemoglobin (85018) — billing both is unbundling."),
        ({"80048", "80053"}, "80053",
         "Comprehensive metabolic panel (80053) includes basic panel (80048)."),
        ({"93000", "93005", "93010"}, "93000",
         "ECG with interpretation (93000) covers tracing (93005) and reading (93010)."),
        ({"99213", "99212"}, "99213",
         "Billing both 99213 and 99212 for the same visit is an unbundling violation."),
    ]
    billed_codes = {item.cpt_code for item in line_items}
    results = []
    for component_set, comp_code, explanation in UNBUNDLE_RULES:
        if len(component_set & billed_codes) >= 2:
            total_charged = sum(
                item.charged_amount for item in line_items
                if item.cpt_code in component_set
            )
            results.append(AnomalyResult(
                anomaly_type=AnomalyType.UNBUNDLING,
                cpt_code=", ".join(sorted(component_set & billed_codes)),
                description="Potential unbundling detected",
                charged=total_charged,
                reference=0.0,
                overage_pct=0.0,
                confidence=0.80,
                evidence=explanation
            ))
    return results


# ── IsolationForest anomaly scoring ────────────────────────────────────────
def _isolation_forest_score(line_items: list[LineItem], db: Session) -> float:
    """
    Train an IsolationForest on (charged_amount, medicare_rate, ratio) features
    for the bill's line items.  Returns a normalised risk score 0.0–1.0.
    Requires at least 3 line items with known reference rates.
    """
    features = []
    for item in line_items:
        ref = _get_price_ref(item.cpt_code, db)
        if ref and ref.medicare_rate > 0 and item.charged_amount > 0:
            ratio = item.charged_amount / ref.medicare_rate
            features.append([item.charged_amount, ref.medicare_rate, ratio])

    if len(features) < 3:
        return 0.0

    X = np.array(features, dtype=float)
    clf = IsolationForest(n_estimators=50, contamination=0.15, random_state=42)
    clf.fit(X)
    scores = clf.score_samples(X)   # lower = more anomalous; range approx [-0.5, 0.5]
    # Normalise: map score→risk so that lower anomaly score = higher risk
    # Clamp to [0, 1]: invert and scale so -0.5 → 1.0 and +0.5 → 0.0
    normalised = np.clip(0.5 - scores, 0.0, 1.0).mean()
    # Guard against NaN (should not occur but be safe)
    if not np.isfinite(normalised):
        return 0.0
    return round(float(normalised), 3)


# ── Main analysis entry point ──────────────────────────────────────────────
def analyze_bill(
    line_items: list[LineItem],
    total_charged: float,
    db: Session,
) -> AnalysisReport:
    """
    Full billing analysis pipeline.
    Returns an AnalysisReport with all detected anomalies and a risk score.
    """
    if not line_items:
        return AnalysisReport(summary="No line items found to analyse.")

    all_anomalies: list[AnomalyResult] = []

    # Run all checks
    all_anomalies += _check_duplicates(line_items)
    all_anomalies += _check_price_outliers(line_items, db)
    all_anomalies += _check_unbundling(line_items)

    # Calculate financials
    total_reference = sum(
        (item.medicare_rate or item.fair_health_rate or 0.0)
        for item in line_items
    )
    potential_savings = max(0.0, total_charged - total_reference)

    # Risk score
    rule_risk     = min(1.0, len(all_anomalies) * 0.2)
    isolation_risk = _isolation_forest_score(line_items, db)
    risk_score = round(min(1.0, rule_risk * 0.6 + isolation_risk * 0.4), 3)

    # Summary
    n = len(all_anomalies)
    if n == 0:
        summary = (
            f"No billing anomalies detected in {len(line_items)} line items. "
            f"Charges appear consistent with Medicare and FAIR Health benchmarks."
        )
    else:
        anomaly_types = list({a.anomaly_type.value for a in all_anomalies})
        summary = (
            f"{n} potential billing issue{'s' if n > 1 else ''} detected "
            f"across {len(line_items)} line items. "
            f"Issue types: {', '.join(anomaly_types)}. "
            f"Estimated potential savings: ${potential_savings:,.2f}. "
            f"Risk score: {risk_score:.0%}."
        )

    logger.info(f"Analysis complete: {n} anomalies, risk={risk_score:.2f}")
    return AnalysisReport(
        anomalies=all_anomalies,
        total_charged=total_charged,
        total_reference=total_reference,
        potential_savings=round(potential_savings, 2),
        risk_score=risk_score,
        summary=summary,
    )

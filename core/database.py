"""
consumer_medical_ai/core/database.py
SQLAlchemy models and database initialisation.
Uses SQLite by default (works on Linux, macOS, Windows).
Set DATABASE_URL in .env to switch to PostgreSQL for production.
"""

from __future__ import annotations
import uuid
from datetime import datetime
from pathlib import Path
from typing import Generator

from sqlalchemy import (
    create_engine, Column, String, Float, Integer, Boolean,
    DateTime, Text, ForeignKey, JSON, Enum as SAEnum
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship, Session
import enum

from .settings import get_settings

settings = get_settings()

# ── Engine ─────────────────────────────────────────────────────────────────
_is_sqlite = "sqlite" in settings.database_url
connect_args = {"check_same_thread": False, "timeout": 30} if _is_sqlite else {}

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    echo=settings.debug,
    pool_pre_ping=True,
)

if _is_sqlite:
    # WAL mode: readers and writers no longer block each other.
    # busy_timeout: concurrent writes retry for up to 30 s instead of
    # immediately raising "database is locked".
    from sqlalchemy import event as _sa_event

    @_sa_event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()


# ── Enums ──────────────────────────────────────────────────────────────────
class UserRole(str, enum.Enum):
    ADMIN  = "admin"
    EDITOR = "editor"
    USER   = "user"

class BillStatus(str, enum.Enum):
    PENDING    = "pending"
    PROCESSING = "processing"
    ANALYZED   = "analyzed"
    ERROR      = "error"

class LetterStatus(str, enum.Enum):
    DRAFT    = "draft"
    READY    = "ready"
    SENT     = "sent"

class AnomalyType(str, enum.Enum):
    DUPLICATE      = "duplicate_charge"
    UPCODING       = "upcoding"
    UNBUNDLING     = "unbundling"
    PRICE_OUTLIER  = "price_outlier"
    NOT_COVERED    = "not_covered"
    OTHER          = "other"


# ── Models ─────────────────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id            = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email         = Column(String, unique=True, nullable=False, index=True)
    hashed_pw     = Column(String, nullable=False)
    full_name     = Column(String, default="")
    is_active     = Column(Boolean, default=True)
    role          = Column(SAEnum(UserRole, values_callable=lambda x: [e.value for e in x]), default=UserRole.USER, nullable=False)
    created_at    = Column(DateTime, default=datetime.utcnow)
    updated_at    = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    bills         = relationship("Bill", back_populates="owner", cascade="all, delete")
    projects      = relationship("Project", back_populates="owner", cascade="all, delete")
    audit_logs    = relationship("AuditLog", back_populates="user")




class Project(Base):
    __tablename__ = "projects"

    id          = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    owner_id    = Column(String, ForeignKey("users.id"), nullable=False)
    name        = Column(String, nullable=False)
    description = Column(Text, default="")
    color       = Column(String, default="#0E7C7B")  # hex color for UI
    created_at  = Column(DateTime, default=datetime.utcnow)
    updated_at  = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner = relationship("User", back_populates="projects")
    bills = relationship("Bill", back_populates="project")

class Bill(Base):
    __tablename__ = "bills"

    id             = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    owner_id       = Column(String, ForeignKey("users.id"), nullable=False)
    project_id     = Column(String, ForeignKey("projects.id"), nullable=True)
    filename       = Column(String, nullable=False)
    file_path      = Column(String, nullable=False)
    status         = Column(SAEnum(BillStatus), default=BillStatus.PENDING)
    provider_name  = Column(String, default="")
    provider_npi   = Column(String, default="")
    bill_date      = Column(String, default="")
    total_charged  = Column(Float, default=0.0)
    total_covered  = Column(Float, default=0.0)
    patient_owed   = Column(Float, default=0.0)
    raw_text       = Column(Text, default="")
    extracted_data = Column(JSON, default=dict)    # structured fields from OCR
    analysis       = Column(JSON, default=dict)    # AI analysis results
    created_at     = Column(DateTime, default=datetime.utcnow)
    updated_at     = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    error_message  = Column(Text, default="")
    is_manual      = Column(Boolean, default=False)    # True = entered manually (no file)

    owner      = relationship("User", back_populates="bills")
    project    = relationship("Project", back_populates="bills")
    line_items = relationship("LineItem", back_populates="bill", cascade="all, delete")
    anomalies  = relationship("Anomaly",  back_populates="bill", cascade="all, delete")
    letters    = relationship("AppealLetter", back_populates="bill", cascade="all, delete")


class LineItem(Base):
    __tablename__ = "line_items"

    id               = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    bill_id          = Column(String, ForeignKey("bills.id"), nullable=False)
    service_date     = Column(String, default="")
    cpt_code         = Column(String, default="", index=True)
    hcpcs_code       = Column(String, default="")
    description      = Column(String, default="")
    quantity         = Column(Integer, default=1)
    charged_amount   = Column(Float, default=0.0)
    allowed_amount   = Column(Float, default=0.0)
    covered_amount   = Column(Float, default=0.0)
    patient_amount   = Column(Float, default=0.0)
    medicare_rate    = Column(Float, default=0.0)     # populated from CMS API
    fair_health_rate = Column(Float, default=0.0)     # populated from FAIR Health API
    is_flagged       = Column(Boolean, default=False)

    bill = relationship("Bill", back_populates="line_items")


class Anomaly(Base):
    __tablename__ = "anomalies"

    id           = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    bill_id      = Column(String, ForeignKey("bills.id"), nullable=False)
    anomaly_type = Column(SAEnum(AnomalyType), nullable=False)
    cpt_code     = Column(String, default="")
    description  = Column(Text, default="")
    charged      = Column(Float, default=0.0)
    reference    = Column(Float, default=0.0)
    overage_pct  = Column(Float, default=0.0)
    confidence   = Column(Float, default=0.0)          # 0.0–1.0
    evidence     = Column(Text, default="")
    created_at   = Column(DateTime, default=datetime.utcnow)

    bill = relationship("Bill", back_populates="anomalies")


class AppealLetter(Base):
    __tablename__ = "appeal_letters"

    id           = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    bill_id      = Column(String, ForeignKey("bills.id"), nullable=False)
    status       = Column(SAEnum(LetterStatus), default=LetterStatus.DRAFT)
    letter_type  = Column(String, default="insurance_appeal")
    content      = Column(Text, default="")
    file_path    = Column(String, default="")
    project_id   = Column(String, ForeignKey("projects.id"), nullable=True)
    created_at   = Column(DateTime, default=datetime.utcnow)
    updated_at   = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    bill    = relationship("Bill", back_populates="letters")
    project = relationship("Project", foreign_keys=[project_id])


class AppConfig(Base):
    """Key-value store for application configuration (logo, branding, etc.)."""
    __tablename__ = "app_config"
    key        = Column(String, primary_key=True)
    value      = Column(Text, default="")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id         = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id    = Column(String, ForeignKey("users.id"), nullable=True)
    action     = Column(String, nullable=False)
    resource   = Column(String, default="")
    detail     = Column(Text, default="")
    ip_address = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="audit_logs")


class PriceReference(Base):
    """Cached pricing benchmarks — refreshed nightly from CMS/FAIR Health."""
    __tablename__ = "price_references"

    id             = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    cpt_code       = Column(String, nullable=False, index=True)
    description    = Column(String, default="")
    medicare_rate  = Column(Float, default=0.0)
    national_avg   = Column(Float, default=0.0)
    percentile_50  = Column(Float, default=0.0)
    percentile_80  = Column(Float, default=0.0)
    updated_at     = Column(DateTime, default=datetime.utcnow)


# ── DB lifecycle ───────────────────────────────────────────────────────────
def _migrate_existing_db() -> None:
    """Apply schema migrations for databases created before v5.
    Uses ALTER TABLE ... ADD COLUMN IF NOT EXISTS pattern compatible with SQLite.
    """
    migrations = [
        # v5: user roles, timestamps, projects, bill project assignment
        ("users",    "role",       "VARCHAR DEFAULT 'user' NOT NULL"),
        ("users",    "updated_at", "DATETIME"),
        ("bills",    "project_id", "VARCHAR REFERENCES projects(id)"),
        ("bills",    "is_manual",  "BOOLEAN DEFAULT 0"),
        ("appeal_letters", "project_id", "VARCHAR REFERENCES projects(id)"),
    ]
    with engine.connect() as conn:
        # projects table is created by create_all; just handle new columns on existing tables
        for table, col, col_def in migrations:
            try:
                conn.execute(__import__("sqlalchemy").text(
                    f"ALTER TABLE {table} ADD COLUMN {col} {col_def}"
                ))
                conn.commit()
                print(f"[DB] Migration: added {table}.{col}")
            except Exception:
                pass  # column already exists — that's fine


def init_db() -> None:
    """Create all tables (including new ones) then migrate existing tables."""
    _migrate_existing_db()      # add missing columns to pre-v5 tables first
    Base.metadata.create_all(bind=engine)   # create any brand-new tables (projects, etc.)
    _seed_price_references()
    print("[DB] Database initialised successfully.")


def _seed_price_references() -> None:
    """Seed common CPT codes with approximate Medicare rates for offline use."""
    SEED = [
        ("99213", "Office visit, established, moderate complexity", 115.42, 148.00, 130.00, 175.00),
        ("99214", "Office visit, established, high complexity",     167.59, 210.00, 190.00, 260.00),
        ("99215", "Office visit, established, complex",             232.90, 295.00, 265.00, 360.00),
        ("99203", "Office visit, new patient, low complexity",      127.91, 165.00, 148.00, 195.00),
        ("99204", "Office visit, new patient, moderate complexity", 191.75, 245.00, 220.00, 295.00),
        ("99205", "Office visit, new patient, high complexity",     262.38, 330.00, 300.00, 395.00),
        ("99232", "Subsequent hospital care, moderate",             116.75, 152.00, 135.00, 178.00),
        ("36415", "Routine venipuncture",                            3.00,   8.00,   5.00,  12.00),
        ("85025", "Complete blood count (CBC) with differential",   11.26,  35.00,  22.00,  55.00),
        ("80053", "Comprehensive metabolic panel",                  14.52,  45.00,  28.00,  68.00),
        ("71046", "Chest X-ray, 2 views",                           47.73, 120.00,  85.00, 175.00),
        ("93000", "Electrocardiogram (ECG/EKG)",                    17.13,  55.00,  38.00,  85.00),
        ("29881", "Knee arthroscopy with meniscectomy",            1046.90,2200.00,1800.00,2800.00),
        ("27447", "Total knee replacement",                        1582.00,5500.00,4500.00,7200.00),
        ("43239", "Upper GI endoscopy with biopsy",                 492.17,1200.00, 950.00,1600.00),
        ("45378", "Colonoscopy, diagnostic",                        341.24, 850.00, 680.00,1100.00),
        ("70553", "MRI brain with & without contrast",              497.38,1800.00,1400.00,2400.00),
        ("73721", "MRI knee without contrast",                      355.53,1200.00, 950.00,1600.00),
        ("74177", "CT abdomen & pelvis with contrast",              398.61,1500.00,1200.00,2000.00),
        ("99285", "Emergency dept visit, high severity",            300.15, 700.00, 550.00, 950.00),
    ]
    # Use explicit open/close instead of context manager — SQLAlchemy Session
    # does not support the context-manager protocol in all versions without
    # the sessionmaker(class_=Session) form that enables __enter__/__exit__.
    db = SessionLocal()
    try:
        existing = db.query(PriceReference.cpt_code).all()
        existing_codes = {r[0] for r in existing}
        added = 0
        for cpt, desc, medicare, natl, p50, p80 in SEED:
            if cpt not in existing_codes:
                db.add(PriceReference(
                    cpt_code=cpt, description=desc,
                    medicare_rate=medicare, national_avg=natl,
                    percentile_50=p50, percentile_80=p80,
                ))
                added += 1
        db.commit()
        if added:
            print(f"[DB] Seeded {added} price reference records.")
    finally:
        db.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency — yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── CLI entry point ────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    if "--init" in sys.argv:
        init_db()

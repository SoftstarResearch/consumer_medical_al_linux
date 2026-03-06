"""
consumer_medical_ai/api/routes.py
FastAPI route handlers — bills, projects, letters, admin, re-analysis, file serving.
"""
from __future__ import annotations
import logging
import shutil
import uuid
from pathlib import Path

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query,
    UploadFile, status, BackgroundTasks,
)
from fastapi.responses import FileResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from ..core.auth import (
    authenticate_user, create_access_token,
    get_current_user, hash_password, get_user_by_email,
    require_admin,
)
from ..core.database import (
    Bill, AppealLetter, BillStatus, LetterStatus,
    LineItem, Anomaly, Project, User, UserRole, get_db,
)
from ..core.settings import get_settings
from .schemas import (
    BillAssignProject, BillDetail, BillSummary, BillUpdate,
    HealthResponse, LetterOut, LetterRequest, LetterSummary,
    ManualBillCreate, ProjectCreate, ProjectOut, ProjectUpdate,
    Token, UserCreate, UserOut, UserUpdate,
)

logger   = logging.getLogger(__name__)
settings = get_settings()
router   = APIRouter()


def _auth_token_or_header(
    token_q: str = Query(default="", alias="token"),
    db: Session = Depends(get_db),
) -> "User":
    """Accepts JWT as Bearer Authorization header OR ?token= query param.
    Used by window.open() callers that cannot set custom request headers."""
    from jose import JWTError, jwt as _jwt
    from ..core.settings import get_settings as _gs
    _s = _gs()
    raw = token_q.strip()
    if not raw:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = _jwt.decode(raw, _s.secret_key, algorithms=[_s.algorithm])
        email = payload.get("sub", "")
    except JWTError:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = get_user_by_email(db, email)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp"}


# ════════════════════════════════════════════════════════════════════════════
#  HEALTH
# ════════════════════════════════════════════════════════════════════════════
@router.get("/health", response_model=HealthResponse, tags=["System"])
def health_check(db: Session = Depends(get_db)):
    ollama_ok = False
    try:
        import httpx
        r = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3)
        ollama_ok = r.status_code == 200
    except Exception:
        pass
    db_ok = False
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_ok = True
    except Exception:
        pass
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=settings.app_version,
        ollama_ok=ollama_ok,
        db_ok=db_ok,
    )


# ════════════════════════════════════════════════════════════════════════════
#  AUTH
# ════════════════════════════════════════════════════════════════════════════
@router.post("/auth/token", response_model=Token, tags=["Auth"])
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = authenticate_user(db, form.username, form.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token({"sub": user.email})
    return Token(access_token=token)


@router.post("/auth/register", response_model=UserOut, status_code=201, tags=["Auth"])
def register(payload: UserCreate, db: Session = Depends(get_db)):
    if get_user_by_email(db, payload.email):
        raise HTTPException(400, "Email already registered")
    user = User(
        email=payload.email,
        hashed_pw=hash_password(payload.password),
        full_name=payload.full_name,
        role=UserRole.USER,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/auth/me", response_model=UserOut, tags=["Auth"])
def me(current_user: User = Depends(get_current_user)):
    return current_user


# ════════════════════════════════════════════════════════════════════════════
#  ADMIN — USER MANAGEMENT
# ════════════════════════════════════════════════════════════════════════════
@router.get("/admin/users", response_model=list[UserOut], tags=["Admin"])
def admin_list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return db.query(User).order_by(User.created_at).all()


@router.post("/admin/users", response_model=UserOut, status_code=201, tags=["Admin"])
def admin_create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    if get_user_by_email(db, payload.email):
        raise HTTPException(400, "Email already registered")
    role_val = payload.role if payload.role in [r.value for r in UserRole] else "user"
    user = User(
        email=payload.email,
        hashed_pw=hash_password(payload.password),
        full_name=payload.full_name,
        role=UserRole(role_val),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/admin/users/{user_id}", response_model=UserOut, tags=["Admin"])
def admin_update_user(
    user_id: str,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    if payload.email is not None:
        existing = get_user_by_email(db, payload.email)
        if existing and existing.id != user_id:
            raise HTTPException(400, "Email already in use")
        user.email = payload.email
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.password is not None:
        if len(payload.password) < 8:
            raise HTTPException(400, "Password must be at least 8 characters")
        user.hashed_pw = hash_password(payload.password)
    if payload.role is not None:
        valid_roles = [r.value for r in UserRole]
        if payload.role not in valid_roles:
            raise HTTPException(400, f"Invalid role. Must be one of: {valid_roles}")
        if user.role == UserRole.ADMIN and payload.role != "admin":
            admin_count = db.query(User).filter(
                User.role == UserRole.ADMIN, User.is_active == True
            ).count()
            if admin_count <= 1:
                raise HTTPException(400, "Cannot demote the last active admin")
        user.role = UserRole(payload.role)
    if payload.is_active is not None:
        user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    return user


@router.delete("/admin/users/{user_id}", status_code=204, tags=["Admin"])
def admin_delete_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_admin: User = Depends(require_admin),
):
    if user_id == current_admin.id:
        raise HTTPException(400, "Cannot delete your own account")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    if user.role == UserRole.ADMIN:
        admin_count = db.query(User).filter(
            User.role == UserRole.ADMIN, User.is_active == True
        ).count()
        if admin_count <= 1:
            raise HTTPException(400, "Cannot delete the last active admin")
    db.delete(user)
    db.commit()


# ════════════════════════════════════════════════════════════════════════════
#  PROJECTS
# ════════════════════════════════════════════════════════════════════════════
def _project_to_out(project: Project, db: Session) -> ProjectOut:
    bill_count = db.query(Bill).filter(Bill.project_id == project.id).count()
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description or "",
        color=project.color or "#0E7C7B",
        owner_id=project.owner_id,
        created_at=project.created_at,
        bill_count=bill_count,
    )


@router.get("/projects", response_model=list[ProjectOut], tags=["Projects"])
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    projects = db.query(Project).filter(Project.owner_id == current_user.id)\
                 .order_by(Project.created_at.desc()).all()
    return [_project_to_out(p, db) for p in projects]


@router.post("/projects", response_model=ProjectOut, status_code=201, tags=["Projects"])
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = Project(
        owner_id=current_user.id,
        name=payload.name,
        description=payload.description,
        color=payload.color,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return _project_to_out(project, db)


@router.put("/projects/{project_id}", response_model=ProjectOut, tags=["Projects"])
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(
        Project.id == project_id, Project.owner_id == current_user.id
    ).first()
    if not project:
        raise HTTPException(404, "Project not found")
    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    if payload.color is not None:
        project.color = payload.color
    db.commit()
    db.refresh(project)
    return _project_to_out(project, db)


@router.delete("/projects/{project_id}", status_code=204, tags=["Projects"])
def delete_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(
        Project.id == project_id, Project.owner_id == current_user.id
    ).first()
    if not project:
        raise HTTPException(404, "Project not found")
    db.query(Bill).filter(Bill.project_id == project_id).update({"project_id": None})
    db.delete(project)
    db.commit()


# ════════════════════════════════════════════════════════════════════════════
#  BILLS
# ════════════════════════════════════════════════════════════════════════════
@router.post("/bills", response_model=BillSummary, status_code=201, tags=["Bills"])
async def upload_bill(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    project_id: str = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"File type '{suffix}' not supported. Use: PDF, PNG, JPG, TIFF")

    if project_id:
        proj = db.query(Project).filter(
            Project.id == project_id, Project.owner_id == current_user.id
        ).first()
        if not proj:
            raise HTTPException(404, "Project not found")

    bill_id   = str(uuid.uuid4())
    dest_dir  = settings.upload_dir / current_user.id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / f"{bill_id}{suffix}").resolve()

    with open(dest_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    abs_file_path = str(dest_path)
    logger.info(f"Bill {bill_id}: saved to {abs_file_path} (exists={dest_path.exists()}, size={dest_path.stat().st_size})")

    bill = Bill(
        id=bill_id,
        owner_id=current_user.id,
        project_id=project_id or None,
        filename=file.filename,
        file_path=abs_file_path,
    )
    db.add(bill)
    db.commit()
    db.refresh(bill)

    background_tasks.add_task(_process_bill_bg, bill_id)
    logger.info(f"Bill {bill_id} uploaded by {current_user.email}")
    return bill


def _process_bill_bg(bill_id: str) -> None:
    from ..core.database import SessionLocal
    from ..services.pipeline import run_pipeline
    db = SessionLocal()
    try:
        run_pipeline(bill_id, db)
    except Exception as e:
        logger.error(f"Background pipeline error for {bill_id}: {e}")
    finally:
        db.close()


# ── Manual bill creation ──────────────────────────────────────────────────
@router.post("/bills/manual", response_model=BillDetail, tags=["Bills"])
def create_manual_bill(
    payload: ManualBillCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a bill from manually entered data (no file upload required)."""
    import uuid as _uuid
    bill_id = str(_uuid.uuid4())
    bill = Bill(
        id=bill_id,
        owner_id=current_user.id,
        project_id=payload.project_id or None,
        filename=f"Manual entry — {payload.provider_name or 'Unknown provider'}",
        file_path="",
        status=BillStatus.ANALYZED,
        is_manual=True,
        provider_name=payload.provider_name or "",
        bill_date=payload.bill_date or "",
        total_charged=payload.total_charged,
        total_covered=payload.total_covered,
        patient_owed=payload.patient_owed,
        extracted_data={"notes": payload.notes},
        analysis={},
        error_message="",
    )
    db.add(bill)

    for li in payload.line_items:
        from ..services.cpt_service import get_medicare_rate, get_cpt_db
        desc = li.description or get_cpt_db().get(li.cpt_code, {}).get("description", "")
        db.add(LineItem(
            bill_id=bill_id,
            cpt_code=li.cpt_code,
            description=desc,
            quantity=li.quantity or 1,
            charged_amount=li.charged_amount,
            service_date=li.service_date or payload.bill_date or "",
            medicare_rate=get_medicare_rate(li.cpt_code) if li.cpt_code else 0.0,
        ))

    db.commit()
    db.refresh(bill)

    # Run anomaly detection in background
    if payload.line_items:
        background_tasks.add_task(_run_anomaly_bg, bill_id)

    logger.info(f"Manual bill {bill_id} created by {current_user.email}")
    return db.query(Bill).filter(Bill.id == bill_id).first()


def _run_anomaly_bg(bill_id: str) -> None:
    """Run only anomaly detection (for manual bills that have no raw text)."""
    from ..core.database import SessionLocal as _SL
    from ..services.anomaly_service import analyze_bill
    db = _SL()
    try:
        bill = db.query(Bill).filter(Bill.id == bill_id).first()
        if not bill:
            return
        report = analyze_bill(bill.line_items, bill.total_charged or 0.0, db)
        bill.analysis = {
            "summary": report.summary,
            "risk_score": report.risk_score,
            "potential_savings": report.potential_savings,
            "anomaly_count": len(report.anomalies),
        }
        db.commit()
    except Exception as e:
        logger.error(f"Anomaly bg task failed for {bill_id}: {e}")
    finally:
        db.close()


# ── Bill update (edit fields + line items) ────────────────────────────────
@router.put("/bills/{bill_id}", response_model=BillDetail, tags=["Bills"])
def update_bill(
    bill_id: str,
    payload: BillUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update bill fields and/or replace line items. Triggers re-anomaly-detection."""
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")

    if payload.provider_name is not None: bill.provider_name = payload.provider_name
    if payload.bill_date    is not None: bill.bill_date     = payload.bill_date
    if payload.total_charged is not None: bill.total_charged = payload.total_charged
    if payload.total_covered is not None: bill.total_covered = payload.total_covered
    if payload.patient_owed  is not None: bill.patient_owed  = payload.patient_owed
    if payload.project_id    is not None: bill.project_id    = payload.project_id or None

    if payload.line_items is not None:
        # Replace all line items
        db.query(LineItem).filter(LineItem.bill_id == bill_id).delete()
        from ..services.cpt_service import get_medicare_rate, get_cpt_db
        for li in payload.line_items:
            desc = li.description or get_cpt_db().get(li.cpt_code, {}).get("description", "")
            db.add(LineItem(
                bill_id=bill_id,
                cpt_code=li.cpt_code,
                description=desc,
                quantity=li.quantity or 1,
                charged_amount=li.charged_amount,
                service_date=li.service_date or bill.bill_date or "",
                medicare_rate=get_medicare_rate(li.cpt_code) if li.cpt_code else 0.0,
            ))
        # Auto-recalculate total_charged from line items when the caller
        # did not supply an explicit total (i.e. the user added/changed items)
        if payload.total_charged is None:
            computed = sum(
                float(li.charged_amount or 0) * int(li.quantity or 1)
                for li in payload.line_items
            )
            if computed > 0:
                bill.total_charged = round(computed, 2)
        # Re-run anomaly detection so updated line items feed the analysis
        background_tasks.add_task(_run_anomaly_bg, bill_id)

    db.commit()
    db.refresh(bill)
    logger.info(f"Bill {bill_id} updated by {current_user.email}")
    return db.query(Bill).filter(Bill.id == bill_id).first()


# ── CPT lookup helper (for dropdown) ─────────────────────────────────────
@router.get("/cpt/search", tags=["CPT"])
def cpt_search(q: str = "", limit: int = 20, current_user: User = Depends(get_current_user)):
    """Search CPT codes by code number or description. Returns matching entries."""
    from ..services.cpt_service import get_cpt_db
    db = get_cpt_db()
    q_lower = q.lower().strip()
    results = []
    # Exact code match first
    if q_lower in db:
        results.append({"code": q_lower, **db[q_lower]})
    for code, info in db.items():
        if code == q_lower: continue
        if (q_lower in code or q_lower in info.get("description","").lower()):
            results.append({"code": code, **info})
        if len(results) >= limit: break
    return results


# ── Letters within a project ──────────────────────────────────────────────
@router.get("/projects/{project_id}/letters", response_model=list[LetterSummary], tags=["Projects"])
def list_project_letters(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all letters for bills in a project."""
    from ..core.database import AppealLetter
    proj = db.query(Project).filter(Project.id == project_id, Project.owner_id == current_user.id).first()
    if not proj:
        raise HTTPException(404, "Project not found")
    bill_ids = [b.id for b in proj.bills]
    # Match letters by project_id directly (set at generation time)
    # OR by bill membership — covers both old and new letters
    from sqlalchemy import or_
    q = db.query(AppealLetter).filter(
        or_(
            AppealLetter.project_id == project_id,
            AppealLetter.bill_id.in_(bill_ids) if bill_ids else False,
        )
    ).order_by(AppealLetter.created_at.desc())
    return q.all()


@router.post("/bills/{bill_id}/reanalyze", response_model=BillSummary, tags=["Bills"])
def reanalyze_bill(
    bill_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Re-run the full analysis pipeline on an already-uploaded bill."""
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    if bill.status == BillStatus.PROCESSING:
        raise HTTPException(400, "Bill is currently being processed")

    # Clear previous results so the pipeline starts fresh
    db.query(LineItem).filter(LineItem.bill_id == bill_id).delete()
    db.query(Anomaly).filter(Anomaly.bill_id == bill_id).delete()
    bill.status        = BillStatus.PENDING
    bill.analysis      = {}
    bill.error_message = ""
    db.commit()
    db.refresh(bill)

    background_tasks.add_task(_process_bill_bg, bill_id)
    logger.info(f"Bill {bill_id} queued for re-analysis by {current_user.email}")
    return bill


@router.get("/bills", response_model=list[BillSummary], tags=["Bills"])
def list_bills(
    project_id: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Bill).filter(Bill.owner_id == current_user.id)
    if project_id:
        q = q.filter(Bill.project_id == project_id)
    return q.order_by(Bill.created_at.desc()).all()


@router.get("/bills/{bill_id}", response_model=BillDetail, tags=["Bills"])
def get_bill(
    bill_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    return bill


@router.get("/bills/{bill_id}/file", tags=["Bills"])
def download_bill_file(
    bill_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Serve the original uploaded bill file for inline viewing."""
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    fp = Path(bill.file_path)
    if not fp.exists():
        raise HTTPException(404, "File not found on disk")

    suffix = fp.suffix.lower()
    mime_map = {
        ".pdf":  "application/pdf",
        ".png":  "image/png",
        ".jpg":  "image/jpeg",
        ".jpeg": "image/jpeg",
        ".tiff": "image/tiff",
        ".tif":  "image/tiff",
        ".bmp":  "image/bmp",
    }
    media_type = mime_map.get(suffix, "application/octet-stream")
    return FileResponse(bill.file_path, media_type=media_type, filename=bill.filename)


@router.patch("/bills/{bill_id}/project", response_model=BillSummary, tags=["Bills"])
def assign_bill_to_project(
    bill_id: str,
    payload: BillAssignProject,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    if payload.project_id:
        proj = db.query(Project).filter(
            Project.id == payload.project_id, Project.owner_id == current_user.id
        ).first()
        if not proj:
            raise HTTPException(404, "Project not found")
    bill.project_id = payload.project_id
    db.commit()
    db.refresh(bill)
    return bill


@router.delete("/bills/{bill_id}", status_code=204, tags=["Bills"])
def delete_bill(
    bill_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.owner_id == current_user.id).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    try:
        Path(bill.file_path).unlink(missing_ok=True)
    except Exception:
        pass
    db.delete(bill)
    db.commit()


# ════════════════════════════════════════════════════════════════════════════
#  LETTERS
# ════════════════════════════════════════════════════════════════════════════
@router.post("/letters", response_model=LetterOut, status_code=201, tags=["Letters"])
def generate_letter(
    payload: LetterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from ..ai.llm_service import generate_appeal_letter, retrieve_policy_context
    from ..services.letter_service import save_letter

    bill = db.query(Bill).filter(
        Bill.id == payload.bill_id, Bill.owner_id == current_user.id
    ).first()
    if not bill:
        raise HTTPException(404, "Bill not found")
    if bill.status not in (BillStatus.ANALYZED, BillStatus.ERROR):
        raise HTTPException(400, f"Bill must be analysed before generating a letter (status: {bill.status.value})")

    anomalies = db.query(Anomaly).filter(Anomaly.bill_id == bill.id).all()
    summaries = [
        f"{a.anomaly_type.value.upper()}: CPT {a.cpt_code} — {a.evidence[:200]}"
        for a in anomalies
    ]
    policy_ctx = retrieve_policy_context(
        f"insurance appeal {bill.provider_name} {' '.join(a.cpt_code for a in anomalies[:3])}"
    )
    letter_text = generate_appeal_letter(
        patient_name=payload.patient_name or current_user.full_name or "Patient",
        provider_name=bill.provider_name,
        bill_date=bill.bill_date,
        total_charged=bill.total_charged,
        anomaly_summaries=summaries,
        policy_context=policy_ctx,
        letter_type=payload.letter_type,
    )
    file_path = save_letter(
        letter_text=letter_text,
        bill_id=bill.id,
        letter_dir=str(settings.letter_dir),
        patient_name=payload.patient_name or current_user.full_name,
        provider_name=bill.provider_name,
        fmt=payload.fmt,
    )
    letter = AppealLetter(
        bill_id=bill.id,
        project_id=payload.project_id or bill.project_id or None,
        status=LetterStatus.READY,
        letter_type=payload.letter_type,
        content=letter_text,
        file_path=file_path,
    )
    db.add(letter)
    db.commit()
    db.refresh(letter)
    return letter


@router.get("/letters/{letter_id}/download", tags=["Letters"])
def download_letter(
    letter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_auth_token_or_header),
):
    """Download letter file. Accepts ?token= for window.open() callers."""
    letter = db.query(AppealLetter).filter(AppealLetter.id == letter_id).first()
    if not letter:
        raise HTTPException(404, "Letter not found")
    bill = db.query(Bill).filter(
        Bill.id == letter.bill_id, Bill.owner_id == current_user.id
    ).first()
    if not bill:
        raise HTTPException(403, "Access denied")
    if not letter.file_path or not Path(letter.file_path).exists():
        raise HTTPException(404, "Letter file not found on disk")
    suffix = Path(letter.file_path).suffix.lower()
    mime_type = "application/pdf" if suffix == ".pdf" else \
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return FileResponse(
        letter.file_path, media_type=mime_type,
        filename=f"appeal_letter_{letter_id[:8]}{suffix}",
    )

@router.get("/letters", response_model=list[LetterSummary], tags=["Letters"])
def list_all_letters(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all letters for the current user, newest first."""
    bill_ids = [
        b.id for b in db.query(Bill).filter(Bill.owner_id == current_user.id).all()
    ]
    if not bill_ids:
        return []
    return (
        db.query(AppealLetter)
        .filter(AppealLetter.bill_id.in_(bill_ids))
        .order_by(AppealLetter.created_at.desc())
        .all()
    )


@router.get("/letters/{letter_id}", response_model=LetterOut, tags=["Letters"])
def get_letter(
    letter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch a single letter by ID (includes full content)."""
    letter = db.query(AppealLetter).filter(AppealLetter.id == letter_id).first()
    if not letter:
        raise HTTPException(404, "Letter not found")
    bill = db.query(Bill).filter(
        Bill.id == letter.bill_id, Bill.owner_id == current_user.id
    ).first()
    if not bill:
        raise HTTPException(403, "Access denied")
    return letter


@router.delete("/letters/{letter_id}", status_code=204, tags=["Letters"])
def delete_letter(
    letter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a letter record and its file from disk."""
    letter = db.query(AppealLetter).filter(AppealLetter.id == letter_id).first()
    if not letter:
        raise HTTPException(404, "Letter not found")
    bill = db.query(Bill).filter(
        Bill.id == letter.bill_id, Bill.owner_id == current_user.id
    ).first()
    if not bill:
        raise HTTPException(403, "Access denied")
    if letter.file_path:
        try:
            Path(letter.file_path).unlink(missing_ok=True)
        except Exception:
            pass
    db.delete(letter)
    db.commit()


@router.put("/letters/{letter_id}", response_model=LetterOut, tags=["Letters"])
def update_letter_content(
    letter_id: str,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update the text content of a letter and re-save its file."""
    letter = db.query(AppealLetter).filter(AppealLetter.id == letter_id).first()
    if not letter:
        raise HTTPException(404, "Letter not found")
    bill = db.query(Bill).filter(
        Bill.id == letter.bill_id, Bill.owner_id == current_user.id
    ).first()
    if not bill:
        raise HTTPException(403, "Access denied")
    new_content = payload.get("content", letter.content or "")
    letter.content = new_content
    if letter.file_path:
        try:
            from ..services.letter_service import save_letter
            suffix = Path(letter.file_path).suffix.lstrip(".")
            new_path = save_letter(
                letter_text=new_content,
                bill_id=bill.id,
                letter_dir=str(settings.letter_dir),
                patient_name="",
                provider_name=bill.provider_name,
                fmt=suffix or "pdf",
            )
            letter.file_path = new_path
        except Exception as exc:
            logger.warning(f"Letter file re-save failed: {exc}")
    db.commit()
    db.refresh(letter)
    return letter


@router.post("/system/shutdown", tags=["System"])
def shutdown_server(current_user: User = Depends(require_admin)):
    """Gracefully stop the uvicorn process (admin only)."""
    import os, signal, threading
    def _stop():
        import time
        time.sleep(0.4)
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Thread(target=_stop, daemon=True).start()
    return {"ok": True, "message": "Server is shutting down…"}


@router.get("/system/cpt-status", tags=["System"])
def cpt_status(current_user: User = Depends(get_current_user)):
    """Return CPT database status and category counts."""
    from ..services.cpt_service import get_cpt_status
    return get_cpt_status()


@router.post("/system/cpt-update", tags=["System"])
def cpt_update(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_admin),
):
    """Trigger a fresh download of CPT data from CMS (admin only)."""
    from ..services.cpt_service import update_cpt_database
    background_tasks.add_task(update_cpt_database, True)
    return {"ok": True, "message": "CPT database update started in background"}


# ════════════════════════════════════════════════════════════════════════════
#  REAL-TIME LOG STREAM  (Server-Sent Events)
# ════════════════════════════════════════════════════════════════════════════
import asyncio
import collections
import threading
import time as _time

from fastapi.responses import StreamingResponse
from ..core.database import AppConfig

# In-memory ring buffer — holds the last 500 log lines
_LOG_BUFFER: collections.deque = collections.deque(maxlen=500)
_LOG_LOCK = threading.Lock()


class _LogHandler(logging.Handler):
    """Captures all log records into the ring buffer."""
    def emit(self, record):
        try:
            msg = self.format(record)
            with _LOG_LOCK:
                _LOG_BUFFER.append({
                    "ts":    record.created,
                    "level": record.levelname,
                    "name":  record.name.split(".")[-1],
                    "msg":   msg,
                })
        except Exception:
            pass


_handler = _LogHandler()
_handler.setLevel(logging.DEBUG)
_handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-8s  %(name)s  %(message)s", "%H:%M:%S"))
_root_logger = logging.getLogger()
_root_logger.addHandler(_handler)
# Force root logger to INFO — basicConfig() in main.py is a no-op once a handler
# has already been added, so we set the level explicitly here.
if _root_logger.level == logging.WARNING or _root_logger.level == 0:
    _root_logger.setLevel(logging.INFO)


@router.get("/logs/stream", tags=["System"])
async def stream_logs(
    since: float = 0,
    current_user: User = Depends(get_current_user),
):
    """SSE endpoint — streams new log lines as they arrive."""
    async def generate():
        last_ts = since or (_time.time() - 60)  # default: last 60 seconds
        # First send buffered lines since `since`
        with _LOG_LOCK:
            buffered = [e for e in _LOG_BUFFER if e["ts"] > last_ts]
        for entry in buffered:
            yield f"data: {__import__('json').dumps(entry)}\n\n"
            last_ts = max(last_ts, entry["ts"])
        # Then stream new lines
        while True:
            await asyncio.sleep(0.5)
            with _LOG_LOCK:
                new = [e for e in _LOG_BUFFER if e["ts"] > last_ts]
            for entry in new:
                yield f"data: {__import__('json').dumps(entry)}\n\n"
                last_ts = max(last_ts, entry["ts"])

    return StreamingResponse(generate(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/logs/snapshot", tags=["System"])
async def log_snapshot(
    limit: int = 200,
    current_user: User = Depends(get_current_user),
):
    """Return the last N log entries as JSON."""
    with _LOG_LOCK:
        entries = list(_LOG_BUFFER)[-limit:]
    return entries


# ════════════════════════════════════════════════════════════════════════════
#  OLLAMA STATUS
# ════════════════════════════════════════════════════════════════════════════
@router.get("/system/ollama", tags=["System"])
async def ollama_status(current_user: User = Depends(get_current_user)):
    """Return live Ollama server status and loaded models."""
    from ..core.settings import get_settings
    import httpx
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            tags = await client.get(f"{s.ollama_base_url}/api/tags")
            tags.raise_for_status()
            models = tags.json().get("models", [])
            # Check if anything is currently running
            try:
                ps = await client.get(f"{s.ollama_base_url}/api/ps")
                running = ps.json().get("models", []) if ps.status_code == 200 else []
            except Exception:
                running = []
            return {
                "running": True,
                "models": [m.get("name") for m in models],
                "active_models": [m.get("name") for m in running],
                "base_url": s.ollama_base_url,
                "configured_model": s.llm_model,
            }
    except Exception as e:
        return {
            "running": False,
            "models": [],
            "active_models": [],
            "base_url": s.ollama_base_url,
            "configured_model": s.llm_model,
            "error": str(e),
        }


# ════════════════════════════════════════════════════════════════════════════
#  APP CONFIG  (logo, branding)
# ════════════════════════════════════════════════════════════════════════════
@router.get("/config/public", tags=["Config"])
def get_public_config(db: Session = Depends(get_db)):
    """Public endpoint — returns branding config (no auth required)."""
    keys = ["logo_data_url", "logo_text", "brand_tagline", "brand_color"]
    result = {}
    for k in keys:
        row = db.query(AppConfig).filter(AppConfig.key == k).first()
        result[k] = row.value if row else ""
    return result


@router.get("/config", tags=["Config"])
def get_config(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    rows = db.query(AppConfig).all()
    return {r.key: r.value for r in rows}


@router.put("/config", tags=["Config"])
def set_config(
    payload: dict,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    for key, value in payload.items():
        row = db.query(AppConfig).filter(AppConfig.key == key).first()
        if row:
            row.value = str(value)
        else:
            db.add(AppConfig(key=key, value=str(value)))
    db.commit()
    return {"ok": True}


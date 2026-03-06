"""
consumer_medical_ai/api/schemas.py
Pydantic v2 request/response schemas.
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional, Any
from pydantic import BaseModel, EmailStr, Field


# ── Auth ───────────────────────────────────────────────────────────────────
class UserCreate(BaseModel):
    email:     str
    password:  str = Field(min_length=8)
    full_name: str = ""
    role:      str = "user"   # admin | editor | user

class UserUpdate(BaseModel):
    full_name:  Optional[str]  = None
    email:      Optional[str]  = None
    password:   Optional[str]  = None
    role:       Optional[str]  = None
    is_active:  Optional[bool] = None

class UserOut(BaseModel):
    id:         str
    email:      str
    full_name:  str
    is_active:  bool
    role:       str
    created_at: datetime
    model_config = {"from_attributes": True}

class Token(BaseModel):
    access_token: str
    token_type:   str = "bearer"

class TokenData(BaseModel):
    email: Optional[str] = None


# ── Projects ───────────────────────────────────────────────────────────────
class ProjectCreate(BaseModel):
    name:        str
    description: str = ""
    color:       str = "#0E7C7B"

class ProjectUpdate(BaseModel):
    name:        Optional[str] = None
    description: Optional[str] = None
    color:       Optional[str] = None

class ProjectOut(BaseModel):
    id:          str
    name:        str
    description: str
    color:       str
    owner_id:    str
    created_at:  datetime
    bill_count:  int = 0
    model_config = {"from_attributes": True}


# ── Bill ───────────────────────────────────────────────────────────────────
class LineItemOut(BaseModel):
    id:              str
    service_date:    str
    cpt_code:        str
    hcpcs_code:      str
    description:     str
    quantity:        int
    charged_amount:  float
    allowed_amount:  float
    covered_amount:  float
    patient_amount:  float
    medicare_rate:   float
    is_flagged:      bool
    model_config = {"from_attributes": True}

class AnomalyOut(BaseModel):
    id:           str
    anomaly_type: str
    cpt_code:     str
    description:  str
    charged:      float
    reference:    float
    overage_pct:  float
    confidence:   float
    evidence:     str
    created_at:   datetime
    model_config = {"from_attributes": True}

class BillSummary(BaseModel):
    id:            str
    filename:      str
    status:        str
    provider_name: str
    bill_date:     str
    total_charged: float
    total_covered: float = 0.0
    patient_owed:  float
    project_id:    Optional[str]
    is_manual:     bool = False
    error_message: str = ""
    created_at:    datetime
    model_config = {"from_attributes": True}

class BillDetail(BillSummary):
    total_covered:   float
    raw_text:        str
    extracted_data:  dict[str, Any]
    analysis:        dict[str, Any]
    line_items:      list[LineItemOut]
    anomalies:       list[AnomalyOut]
    model_config = {"from_attributes": True}

class ManualLineItemIn(BaseModel):
    cpt_code:       str = ""
    description:    str = ""
    quantity:       int = 1
    charged_amount: float = 0.0
    service_date:   str = ""

class ManualBillCreate(BaseModel):
    provider_name:  str = ""
    bill_date:      str = ""
    total_charged:  float = 0.0
    total_covered:  float = 0.0
    patient_owed:   float = 0.0
    project_id:     Optional[str] = None
    notes:          str = ""
    line_items:     list[ManualLineItemIn] = []

class BillUpdate(BaseModel):
    provider_name:  Optional[str] = None
    bill_date:      Optional[str] = None
    total_charged:  Optional[float] = None
    total_covered:  Optional[float] = None
    patient_owed:   Optional[float] = None
    project_id:     Optional[str] = None
    line_items:     Optional[list[ManualLineItemIn]] = None

class BillAssignProject(BaseModel):
    project_id: Optional[str]   # None to un-assign


# ── Letter ─────────────────────────────────────────────────────────────────
class LetterRequest(BaseModel):
    bill_id:      str
    patient_name: str
    letter_type:  str = "insurance_appeal"
    fmt:          str = "pdf"
    project_id:   Optional[str] = None

class LetterOut(BaseModel):
    id:          str
    bill_id:     str
    project_id:  Optional[str] = None
    status:      str
    letter_type: str
    content:     str
    file_path:   str
    created_at:  datetime
    model_config = {"from_attributes": True}

class LetterSummary(BaseModel):
    id:          str
    bill_id:     str
    project_id:  Optional[str] = None
    status:      str
    letter_type: str
    created_at:  datetime
    model_config = {"from_attributes": True}


# ── Health ─────────────────────────────────────────────────────────────────
class HealthResponse(BaseModel):
    status:    str
    version:   str
    ollama_ok: bool
    db_ok:     bool

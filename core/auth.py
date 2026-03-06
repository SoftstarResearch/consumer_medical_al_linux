"""
consumer_medical_ai/core/auth.py
JWT-based authentication, user management, and role-based access control.
"""
from __future__ import annotations
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from sqlalchemy import text

from .database import User, UserRole, get_db
from .settings import get_settings

settings = get_settings()
oauth2   = OAuth2PasswordBearer(tokenUrl="/api/auth/token")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode["exp"] = expire
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def get_user_by_email(db: Session, email: str) -> Optional[User]:
    """Fetch a user by email, safely coercing any legacy NULL/invalid role values."""
    # First ensure any rows with NULL or invalid role get fixed before SQLAlchemy
    # tries to deserialise them — this prevents LookupError on old databases.
    try:
        db.execute(
            text("UPDATE users SET role='user' WHERE role IS NULL OR role NOT IN ('admin','editor','user')")
        )
        db.commit()
    except Exception:
        pass
    return db.query(User).filter(User.email == email).first()


def authenticate_user(db: Session, email: str, password: str) -> Optional[User]:
    user = get_user_by_email(db, email)
    if not user or not verify_password(password, user.hashed_pw):
        return None
    return user


def get_current_user(
    token: str = Depends(oauth2), db: Session = Depends(get_db)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        email: str = payload.get("sub")
        if not email:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = get_user_by_email(db, email)
    if not user or not user.is_active:
        raise credentials_exception
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return current_user


def require_editor_or_above(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in (UserRole.ADMIN, UserRole.EDITOR):
        raise HTTPException(status_code=403, detail="Editor or Administrator access required")
    return current_user


def create_demo_users(db: Session) -> None:
    """Ensure the three demo accounts exist with correct roles.

    Unlike the old version (which only ran when the table was empty), this
    upserts each demo account so re-deploying onto an existing database always
    results in a working admin login.
    """
    _upsert_demo(
        db,
        email="admin@consumermedicalai.local",
        password="admin1234",
        full_name="Admin User",
        role=UserRole.ADMIN,
    )
    _upsert_demo(
        db,
        email="editor@consumermedicalai.local",
        password="editor1234",
        full_name="Editor User",
        role=UserRole.EDITOR,
    )
    _upsert_demo(
        db,
        email="demo@consumermedicalai.local",
        password="demo1234",
        full_name="Demo Patient",
        role=UserRole.USER,
    )
    print("[AUTH] Demo accounts ready:")
    print("       admin@consumermedicalai.local  / admin1234  (Admin)")
    print("       editor@consumermedicalai.local / editor1234 (Editor)")
    print("       demo@consumermedicalai.local   / demo1234   (User)")


def _upsert_demo(db: Session, email: str, password: str,
                 full_name: str, role: UserRole) -> None:
    """Create the demo user if they don't exist; fix their role if they do."""
    existing = db.query(User).filter(User.email == email).first()
    if existing is None:
        db.add(User(
            email=email,
            hashed_pw=hash_password(password),
            full_name=full_name,
            role=role,
            is_active=True,
        ))
        db.commit()
    else:
        # Make sure the role is correct (fixes old rows that had NULL or wrong value)
        if existing.role != role:
            existing.role = role
            db.commit()


# Backward-compat alias used in main.py lifespan
def create_demo_user(db: Session) -> None:
    create_demo_users(db)

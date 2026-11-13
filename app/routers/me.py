# app/routers/me.py
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from ..db import get_session
from ..models import User
from ..auth import get_current_user
import json
from pathlib import Path
from ..config import settings
from ..utils.users import user_slug_from_identity

router = APIRouter(prefix="", tags=["me"])

from ..utils.security import encrypt_value
from ..services.mailbox import verify_mailbox
from starlette.concurrency import run_in_threadpool
import asyncio
import logging

class MeOut(BaseModel):
    email: str
    full_name: str | None = None
    company: str | None = None
    wage: float | None = None
    role: str
    is_calculator_enabled: bool = True
    employment_type: str = "employed"
    guild_tax: float | None = None
    has_payslip: bool = False
    is_auto_upload_enabled: bool = False
    auto_upload_provider: str | None = None
    auto_upload_folder: str | None = None
    auto_upload_company: str | None = None
    auto_upload_email: str | None = None
    # Secrets are write-only: only report whether one is stored
    has_auto_upload_app_password: bool = False
    has_pdf_password: bool = False
    session_expires_at: int | None = None
    auto_upload_warning: str | None = None

class MeUpdate(BaseModel):
    company: str | None = Field(default=None, max_length=255)
    wage: float | None = Field(default=None, ge=0, le=10000)
    is_calculator_enabled: bool | None = None
    employment_type: Literal["employed", "self_employed"] | None = None
    guild_tax: float | None = Field(default=None, ge=0, le=10000)
    is_auto_upload_enabled: bool | None = None
    auto_upload_provider: Literal["gmail", "yahoo", ""] | None = None
    auto_upload_folder: str | None = Field(default=None, max_length=255)
    auto_upload_company: str | None = Field(default=None, max_length=255)
    auto_upload_email: str | None = Field(default=None, max_length=255)
    auto_upload_app_password: str | None = Field(default=None, max_length=256)
    pdf_password: str | None = Field(default=None, max_length=256)

@router.get("/me", response_model=MeOut)
async def read_me(request: Request, user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    q = select(User).where(User.email == user.email)
    db_user = (await session.execute(q)).scalars().first()
    if not db_user:
        raise HTTPException(404, "User not found")
    exp = getattr(request.state, "jwt_payload", {}).get("exp") if hasattr(request.state, "jwt_payload") else None
    return MeOut(
        email=db_user.email,
        full_name=db_user.full_name,
        company=db_user.company,
        wage=float(db_user.wage) if db_user.wage is not None else None,
        role=db_user.role,
        is_calculator_enabled=db_user.is_calculator_enabled,
        employment_type=db_user.employment_type,
        guild_tax=db_user.guild_tax,
        has_payslip=db_user.has_payslip,
        is_auto_upload_enabled=db_user.is_auto_upload_enabled,
        auto_upload_provider=db_user.auto_upload_provider,
        auto_upload_folder=db_user.auto_upload_folder,
        auto_upload_company=db_user.auto_upload_company,
        auto_upload_email=db_user.auto_upload_email,
        has_auto_upload_app_password=bool(db_user.auto_upload_app_password),
        has_pdf_password=bool(db_user.pdf_password),
        session_expires_at=exp,
    )

@router.put("/me", response_model=MeOut)
async def update_me(request: Request, payload: MeUpdate, user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    q = select(User).where(User.email == user.email)
    db_user = (await session.execute(q)).scalars().first()
    if not db_user:
        raise HTTPException(404, "User not found")

    if payload.company is not None:
        db_user.company = payload.company.strip()
    
    if payload.wage is not None:
        db_user.wage = payload.wage

    if payload.is_calculator_enabled is not None:
        db_user.is_calculator_enabled = payload.is_calculator_enabled
    
    if payload.employment_type is not None:
        db_user.employment_type = payload.employment_type
    
    if payload.guild_tax is not None:
        db_user.guild_tax = payload.guild_tax

    if payload.is_auto_upload_enabled is not None:
        db_user.is_auto_upload_enabled = payload.is_auto_upload_enabled
        
    if payload.auto_upload_provider is not None:
        db_user.auto_upload_provider = payload.auto_upload_provider.strip() if payload.auto_upload_provider else None
        
    if db_user.is_auto_upload_enabled and not db_user.auto_upload_provider:
        db_user.auto_upload_provider = "gmail"
        
    if payload.auto_upload_folder is not None:
        db_user.auto_upload_folder = payload.auto_upload_folder.strip() if payload.auto_upload_folder else None
        
    if payload.auto_upload_company is not None:
        db_user.auto_upload_company = payload.auto_upload_company.strip() if payload.auto_upload_company else None
        
    if payload.auto_upload_email is not None:
        db_user.auto_upload_email = payload.auto_upload_email.strip() if payload.auto_upload_email else None
        
    # Passwords are write-only; a blank value keeps the stored one
    clean_password = (payload.auto_upload_app_password or "").replace(" ", "").strip()
    if clean_password:
        db_user.auto_upload_app_password = encrypt_value(clean_password)

    clean_pdf_password = (payload.pdf_password or "").strip()
    if clean_pdf_password:
        db_user.pdf_password = encrypt_value(clean_pdf_password)

    # A failed verification must leave both profile and mailbox settings unchanged.
    mailbox_changed = any(key.startswith("auto_upload_") or key == "is_auto_upload_enabled"
                          for key in payload.model_fields_set)
    should_download = bool(mailbox_changed and db_user.is_auto_upload_enabled)
    if should_download:
        try:
            await run_in_threadpool(verify_mailbox, db_user)
        except Exception:
            await session.rollback()
            raise HTTPException(400, "Mailbox verification failed. Check the provider, email, app password and folder. No settings were saved.")

    await session.commit()
    warning = None
    if should_download:
        import sys
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "/srv/timesheet-backend/scripts/download_payslips.py",
                "--email", db_user.email,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=120)
            if proc.returncode != 0:
                warning = "Settings saved and mailbox verified, but downloading payslips failed. Automatic downloading will retry on its schedule."
        except Exception:
            if proc is not None and proc.returncode is None:
                proc.kill()
                await proc.wait()
            logging.getLogger(__name__).exception("Payslip download failed after settings were saved")
            warning = "Settings saved and mailbox verified, but the payslip download did not finish. Automatic downloading will retry on its schedule."

    return MeOut(
        auto_upload_warning=warning,
        email=db_user.email,
        full_name=db_user.full_name,
        company=db_user.company,
        wage=float(db_user.wage) if db_user.wage is not None else None,
        role=db_user.role,
        is_calculator_enabled=db_user.is_calculator_enabled,
        employment_type=db_user.employment_type,
        guild_tax=db_user.guild_tax,
        has_payslip=db_user.has_payslip,
        is_auto_upload_enabled=db_user.is_auto_upload_enabled,
        auto_upload_provider=db_user.auto_upload_provider,
        auto_upload_folder=db_user.auto_upload_folder,
        auto_upload_company=db_user.auto_upload_company,
        auto_upload_email=db_user.auto_upload_email,
        has_auto_upload_app_password=bool(db_user.auto_upload_app_password),
        has_pdf_password=bool(db_user.pdf_password),
        session_expires_at=getattr(request.state, "jwt_payload", {}).get("exp") if hasattr(request.state, "jwt_payload") else None,
    )

@router.get("/me/payslip")
async def get_payslip_json(user=Depends(get_current_user)):
    safe_user = user_slug_from_identity(user)
    media_root = Path(settings.MEDIA_ROOT)
    user_media_dir = media_root / safe_user
    json_path = user_media_dir / "payslip.json"

    if not json_path.exists():
        raise HTTPException(status_code=404, detail="Payslip not found")

    with open(json_path, "r") as f:
        payslip_data = json.load(f)

    return payslip_data

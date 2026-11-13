from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, or_
from typing import List

from ..db import get_session
from ..auth import get_admin_user
from ..models import User, SystemSetting, Base
from ..utils.users import user_slug_from_identity
from ..config import settings
from pathlib import Path
from ..schemas import UserOut, AdminUserUpdate

router = APIRouter(prefix="/admin", tags=["admin"])

@router.get("/users", response_model=List[UserOut])
async def list_users(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    """
    Lists all users. Requires admin privileges.
    """
    users = (await session.execute(select(User).order_by(User.id))).scalars().all()
    return users

@router.put("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    payload: AdminUserUpdate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    """
    Updates a user's details. Requires admin privileges.
    """
    user_to_update = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user_to_update:
        raise HTTPException(status_code=404, detail="User not found")

    update_data = payload.dict(exclude_unset=True)
    
    if not update_data:
        raise HTTPException(status_code=400, detail="No update data provided")

    await session.execute(
        update(User).where(User.id == user_id).values(**update_data)
    )
    await session.commit()
    await session.refresh(user_to_update)
    return user_to_update

@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    """
    Retrieves a single user's details. Requires admin privileges.
    """
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user

@router.delete("/users/{user_id}", status_code=200)
async def delete_user(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    """
    Deletes a user. Requires admin privileges.
    """
    user_to_delete = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user_to_delete:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user_to_delete.id == admin.id:
        raise HTTPException(409, "You cannot delete your own administrator account")

    # Preserve business records: deleting the identity alone leaves email-keyed data
    # accessible if that address signs up again, and numeric foreign keys can fail.
    for table in Base.metadata.sorted_tables:
        clauses = []
        if "created_by" in table.c:
            clauses.append(table.c.created_by == user_to_delete.email)
        for column in ("user_id", "owner_user_id"):
            if column in table.c:
                clauses.append(table.c[column] == user_id)
        if clauses:
            found = (await session.execute(select(table).where(or_(*clauses)).limit(1))).first()
            if found:
                raise HTTPException(409, "This account owns application data and cannot be deleted. Archive or export its data before arranging account removal.")
    slug = user_slug_from_identity(user_to_delete)
    for directory in (Path(settings.MEDIA_ROOT) / slug, Path(settings.MEDIA_ROOT) / "receipts" / slug):
        if directory.exists() and any(p.is_file() for p in directory.rglob("*")):
            raise HTTPException(409, "This account has stored documents and cannot be deleted until they are archived.")

    await session.delete(user_to_delete)
    await session.commit()
    return {"message": "User deleted successfully"}

@router.get("/settings/{key}")
async def get_setting(
    key: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    setting = (await session.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if not setting:
        return {"key": key, "value": "true"} # default to true
    return {"key": key, "value": setting.value}

@router.post("/settings/{key}")
async def set_setting(
    key: str,
    payload: dict,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(get_admin_user)
):
    value = payload.get("value")
    if value is None:
        raise HTTPException(status_code=400, detail="Value is required")
    setting = (await session.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if setting:
        setting.value = str(value)
    else:
        setting = SystemSetting(key=key, value=str(value))
        session.add(setting)
    await session.commit()
    return {"key": key, "value": setting.value}

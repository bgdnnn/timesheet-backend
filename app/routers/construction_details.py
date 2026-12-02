from ..utils.uploads import read_upload
import json
import mimetypes
import re
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, Response
from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from ..auth import get_admin_user, get_current_user
from ..config import settings
from ..db import get_session
from ..models import ConstructionDetail, ConstructionDetailShare, Project, User
from ..schemas import (
    ConstructionDetailOut,
    ConstructionDetailUpdate,
    ProjectShareUpdate,
    UserShareInfo,
)
from ..utils.users import user_slug_from_identity
from ..utils.security import read_decrypted_file, write_encrypted_file
from ..utils.files import file_response
from ..utils.pdf_fix import fix_pdf_cad_clipping

router = APIRouter(prefix="/construction-details", tags=["construction-details"])


@router.post("/upload", response_model=ConstructionDetailOut)
async def upload_construction_detail(
    file: UploadFile = File(...),
    name: str = Form(..., max_length=255),
    manufacturer: Optional[str] = Form(None, max_length=255),
    details: Optional[str] = Form(None, max_length=2000),
    project_id: Optional[int] = Form(None),
    folder_path: Optional[str] = Form(None, max_length=500),
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    trimmed_name = name.strip()
    trimmed_manufacturer = (manufacturer or "").strip()
    if not trimmed_name:
        raise HTTPException(400, "Name cannot be empty")
    if not trimmed_manufacturer:
        if folder_path and folder_path.strip():
            top_folder = folder_path.strip().strip("/\\").split("/")[0]
            trimmed_manufacturer = top_folder if top_folder else "PDF Drawing"
        else:
            trimmed_manufacturer = "PDF Drawing"

    safe_user = user_slug_from_identity(user)
    media_root = Path(settings.MEDIA_ROOT)
    user_details_dir = media_root / safe_user / "construction_details"
    user_details_dir.mkdir(parents=True, exist_ok=True)

    # Sanitize original filename
    orig_filename = file.filename or "detail"
    clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', orig_filename)
    safe_filename = f"{uuid.uuid4()}_{clean_name}"
    file_path = user_details_dir / safe_filename

    try:
        content = await read_upload(file)
        if len(content) == 0:
            raise HTTPException(400, "Uploaded file is empty (0 bytes)")
        if orig_filename.lower().endswith(".pdf"):
            content = await run_in_threadpool(fix_pdf_cad_clipping, content)
        write_encrypted_file(file_path, content, user.email)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to save file: {e}")

    # Determine mime type
    mime_type = file.content_type
    if not mime_type or mime_type == "application/octet-stream":
        guessed_type, _ = mimetypes.guess_type(orig_filename)
        mime_type = guessed_type or "application/octet-stream"

    size_bytes = len(content)
    details_val = details.strip() if isinstance(details, str) and details.strip() else None

    clean_folder = None
    if isinstance(folder_path, str) and folder_path.strip():
        clean_folder = folder_path.strip().strip("/\\")

    resolved_project_id = None
    resolved_project_name = None
    if isinstance(project_id, int) and project_id > 0:
        p_res = await session.execute(select(Project).where(Project.id == project_id))
        proj = p_res.scalars().first()
        if proj:
            resolved_project_id = proj.id
            resolved_project_name = proj.name

    new_detail = ConstructionDetail(
        created_by=user.email,
        project_id=resolved_project_id,
        project_name=resolved_project_name,
        folder_path=clean_folder,
        name=trimmed_name,
        manufacturer=trimmed_manufacturer,
        details=details_val,
        file_path=str(file_path),
        filename=orig_filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
    )
    session.add(new_detail)
    await session.commit()
    await session.refresh(new_detail)

    return new_detail


@router.post("/batch-upload", response_model=List[ConstructionDetailOut])
async def batch_upload_construction_details(
    files: List[UploadFile] = File(...),
    folder_paths_json: Optional[str] = Form(None),
    default_manufacturer: Optional[str] = Form(None),
    project_id: Optional[int] = Form(None),
    details: Optional[str] = Form(None),
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Uploads multiple construction detail files preserving relative folder paths.
    """
    if not files:
        raise HTTPException(400, "No files provided")

    # Parse folder paths JSON if present
    path_map = {}
    if isinstance(folder_paths_json, str) and folder_paths_json.strip():
        try:
            parsed = json.loads(folder_paths_json)
            if isinstance(parsed, dict):
                path_map = parsed
            elif isinstance(parsed, list):
                # mapped by index
                for idx, p in enumerate(parsed):
                    if idx < len(files):
                        path_map[files[idx].filename] = p
        except Exception:
            pass

    safe_user = user_slug_from_identity(user)
    media_root = Path(settings.MEDIA_ROOT)
    user_details_dir = media_root / safe_user / "construction_details"
    user_details_dir.mkdir(parents=True, exist_ok=True)

    resolved_project_id = None
    resolved_project_name = None
    if isinstance(project_id, int) and project_id > 0:
        p_res = await session.execute(select(Project).where(Project.id == project_id))
        proj = p_res.scalars().first()
        if proj:
            resolved_project_id = proj.id
            resolved_project_name = proj.name

    saved_details = []

    for file in files:
        orig_filename = file.filename or "detail"
        clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', orig_filename)
        safe_filename = f"{uuid.uuid4()}_{clean_name}"
        file_path = user_details_dir / safe_filename

        try:
            content = await read_upload(file)
            if len(content) == 0:
                continue
            if orig_filename.lower().endswith(".pdf"):
                content = await run_in_threadpool(fix_pdf_cad_clipping, content)
            write_encrypted_file(file_path, content, user.email)
        except Exception as e:
            continue

        mime_type = file.content_type
        if not mime_type or mime_type == "application/octet-stream":
            guessed_type, _ = mimetypes.guess_type(orig_filename)
            mime_type = guessed_type or "application/octet-stream"

        # Determine relative folder
        rel_folder = path_map.get(orig_filename) or path_map.get(str(file.filename)) or ""
        clean_folder = rel_folder.strip().strip("/\\") if rel_folder else None

        # Determine manufacturer: auto-derive from folder hierarchy, fallback to "PDF Drawing"
        mfr = default_manufacturer.strip() if isinstance(default_manufacturer, str) and default_manufacturer.strip() else None
        if not mfr and clean_folder:
            segments = [s for s in clean_folder.replace("\\", "/").split("/") if s]
            if segments:
                mfr = segments[0]
        if not mfr:
            mfr = "PDF Drawing"

        # Detail name from filename
        base_name = Path(orig_filename).stem.replace("_", " ").strip()
        if not base_name:
            base_name = orig_filename

        if orig_filename.lower().endswith(".pdf"):
            mime_type = "application/pdf"

        new_detail = ConstructionDetail(
            created_by=user.email,
            project_id=resolved_project_id,
            project_name=resolved_project_name,
            folder_path=clean_folder,
            name=base_name,
            manufacturer=mfr,
            details=details.strip() if isinstance(details, str) and details.strip() else None,
            file_path=str(file_path),
            filename=orig_filename,
            mime_type=mime_type,
            size_bytes=len(content),
        )
        session.add(new_detail)
        saved_details.append(new_detail)

    await session.commit()
    for d in saved_details:
        await session.refresh(d)

    return saved_details


@router.get("", response_model=List[ConstructionDetailOut])
async def list_construction_details(
    manufacturer: Optional[str] = Query(None),
    project_id: Optional[int] = Query(None),
    folder_path: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query("default"),
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    # Role-based visibility scoping:
    # Admins see all construction details
    # Regular users see their own items + details belonging to shared projects + individually shared details
    if user.role == "admin":
        q = select(ConstructionDetail)
    else:
        subq_proj = select(ConstructionDetailShare.project_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.project_id.is_not(None)
        )
        subq_det = select(ConstructionDetailShare.detail_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.detail_id.is_not(None)
        )
        q = select(ConstructionDetail).where(
            or_(
                ConstructionDetail.created_by == user.email,
                ConstructionDetail.project_id.in_(subq_proj),
                ConstructionDetail.id.in_(subq_det),
            )
        )

    if isinstance(manufacturer, str) and manufacturer.strip() and manufacturer.lower() != "all":
        q = q.where(func.lower(ConstructionDetail.manufacturer) == manufacturer.strip().lower())

    if project_id is not None:
        if project_id == 0:
            q = q.where(ConstructionDetail.project_id.is_(None))
        else:
            q = q.where(ConstructionDetail.project_id == project_id)

    if isinstance(folder_path, str) and folder_path.strip() and folder_path.lower() != "all":
        clean_folder = folder_path.strip().strip("/\\")
        q = q.where(
            or_(
                ConstructionDetail.folder_path == clean_folder,
                ConstructionDetail.folder_path.like(f"{clean_folder}/%"),
                ConstructionDetail.folder_path.like(f"{clean_folder}\\%"),
            )
        )

    if isinstance(search, str) and search.strip():
        term = f"%{search.strip().lower()}%"
        q = q.where(
            (func.lower(ConstructionDetail.name).like(term))
            | (func.lower(ConstructionDetail.manufacturer).like(term))
            | (func.lower(ConstructionDetail.details).like(term))
            | (func.lower(ConstructionDetail.filename).like(term))
            | (func.lower(ConstructionDetail.project_name).like(term))
            | (func.lower(ConstructionDetail.folder_path).like(term))
        )

    sort_order = sort_by if isinstance(sort_by, str) else "default"
    if sort_order == "name_asc":
        q = q.order_by(ConstructionDetail.name.asc())
    elif sort_order == "name_desc":
        q = q.order_by(ConstructionDetail.name.desc())
    elif sort_order == "manufacturer_desc":
        q = q.order_by(ConstructionDetail.manufacturer.desc(), ConstructionDetail.name.asc())
    elif sort_order == "date_desc":
        q = q.order_by(ConstructionDetail.created_at.desc())
    elif sort_order == "date_asc":
        q = q.order_by(ConstructionDetail.created_at.asc())
    elif sort_order == "folder_asc":
        q = q.order_by(ConstructionDetail.folder_path.asc().nulls_last(), ConstructionDetail.name.asc())
    else:  # default: sort by manufacturer then name
        q = q.order_by(ConstructionDetail.manufacturer.asc(), ConstructionDetail.name.asc())

    result = await session.execute(q)
    return result.scalars().all()


@router.get("/folders", response_model=List[str])
async def list_folders(
    project_id: Optional[int] = Query(None),
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Returns distinct folder paths accessible to the user.
    """
    if user.role == "admin":
        q = select(ConstructionDetail.folder_path).where(ConstructionDetail.folder_path.is_not(None))
    else:
        subq_proj = select(ConstructionDetailShare.project_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.project_id.is_not(None)
        )
        subq_det = select(ConstructionDetailShare.detail_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.detail_id.is_not(None)
        )
        q = select(ConstructionDetail.folder_path).where(
            ConstructionDetail.folder_path.is_not(None),
            or_(
                ConstructionDetail.created_by == user.email,
                ConstructionDetail.project_id.in_(subq_proj),
                ConstructionDetail.id.in_(subq_det),
            )
        )

    if project_id is not None:
        if project_id == 0:
            q = q.where(ConstructionDetail.project_id.is_(None))
        else:
            q = q.where(ConstructionDetail.project_id == project_id)

    q = q.distinct().order_by(ConstructionDetail.folder_path.asc())
    result = await session.execute(q)
    return [f for (f,) in result.tuples() if f]


@router.get("/manufacturers", response_model=List[str])
async def list_manufacturers(
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if user.role == "admin":
        q = (
            select(ConstructionDetail.manufacturer)
            .distinct()
            .order_by(ConstructionDetail.manufacturer.asc())
        )
    else:
        subq_proj = select(ConstructionDetailShare.project_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.project_id.is_not(None)
        )
        subq_det = select(ConstructionDetailShare.detail_id).where(
            ConstructionDetailShare.user_id == user.id,
            ConstructionDetailShare.detail_id.is_not(None)
        )
        q = (
            select(ConstructionDetail.manufacturer)
            .where(
                or_(
                    ConstructionDetail.created_by == user.email,
                    ConstructionDetail.project_id.in_(subq_proj),
                    ConstructionDetail.id.in_(subq_det),
                )
            )
            .distinct()
            .order_by(ConstructionDetail.manufacturer.asc())
        )
    result = await session.execute(q)
    manufacturers = [m for (m,) in result.tuples() if m]
    return manufacturers


@router.get("/{detail_id}/view")
@router.get("/{detail_id}/file")
async def view_construction_detail_file(
    detail_id: int,
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    detail = (await session.execute(select(ConstructionDetail).where(ConstructionDetail.id == detail_id))).scalars().first()
    if not detail:
        raise HTTPException(404, "Construction detail not found")

    # Permission check: admin, creator, or shared user
    has_access = False
    if user.role == "admin" or detail.created_by == user.email:
        has_access = True
    else:
        share_res = (await session.execute(
            select(ConstructionDetailShare).where(
                ConstructionDetailShare.user_id == user.id,
                or_(
                    ConstructionDetailShare.detail_id == detail.id,
                    ConstructionDetailShare.project_id == detail.project_id,
                )
            )
        )).first()
        if share_res:
            has_access = True

    if not has_access:
        raise HTTPException(403, "You do not have permission to access this construction detail")

    path = Path(detail.file_path)
    if not path.exists():
        raise HTTPException(404, "File not found on disk")

    try:
        # Decrypt using the creator's key who encrypted the file
        decrypted_bytes = read_decrypted_file(path, detail.created_by)
        media_type = detail.mime_type
        if not media_type or media_type == "application/octet-stream":
            guessed, _ = mimetypes.guess_type(detail.filename)
            media_type = guessed or "application/octet-stream"
        if detail.filename.lower().endswith(".pdf"):
            media_type = "application/pdf"
            decrypted_bytes = fix_pdf_cad_clipping(decrypted_bytes, deep=False)

        return file_response(decrypted_bytes, detail.filename, media_type, "inline")
    except Exception as e:
        raise HTTPException(500, f"Failed to decrypt file: {e}")


@router.get("/{detail_id}/download")
async def download_construction_detail_file(
    detail_id: int,
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    detail = (await session.execute(select(ConstructionDetail).where(ConstructionDetail.id == detail_id))).scalars().first()
    if not detail:
        raise HTTPException(404, "Construction detail not found")

    # Permission check: admin, creator, or shared user
    has_access = False
    if user.role == "admin" or detail.created_by == user.email:
        has_access = True
    else:
        share_res = (await session.execute(
            select(ConstructionDetailShare).where(
                ConstructionDetailShare.user_id == user.id,
                or_(
                    ConstructionDetailShare.detail_id == detail.id,
                    ConstructionDetailShare.project_id == detail.project_id,
                )
            )
        )).first()
        if share_res:
            has_access = True

    if not has_access:
        raise HTTPException(403, "You do not have permission to access this construction detail")

    path = Path(detail.file_path)
    if not path.exists():
        raise HTTPException(404, "File not found on disk")

    try:
        decrypted_bytes = read_decrypted_file(path, detail.created_by)
        media_type = detail.mime_type
        if not media_type or media_type == "application/octet-stream":
            guessed, _ = mimetypes.guess_type(detail.filename)
            media_type = guessed or "application/octet-stream"
        if detail.filename.lower().endswith(".pdf"):
            media_type = "application/pdf"
            decrypted_bytes = fix_pdf_cad_clipping(decrypted_bytes, deep=False)

        return file_response(decrypted_bytes, detail.filename, media_type, "attachment")
    except Exception as e:
        raise HTTPException(500, f"Failed to decrypt file: {e}")


@router.patch("/{detail_id}", response_model=ConstructionDetailOut)
async def update_construction_detail(
    detail_id: int,
    payload: ConstructionDetailUpdate,
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    detail = (await session.execute(select(ConstructionDetail).where(ConstructionDetail.id == detail_id))).scalars().first()
    if not detail:
        raise HTTPException(404, "Construction detail not found")

    if detail.created_by != user.email and user.role != "admin":
        raise HTTPException(403, "Not authorized to update this construction detail")

    if payload.name is not None:
        trimmed_name = payload.name.strip()
        if not trimmed_name:
            raise HTTPException(400, "Name cannot be empty")
        detail.name = trimmed_name

    if payload.manufacturer is not None:
        trimmed_manufacturer = payload.manufacturer.strip()
        if not trimmed_manufacturer:
            raise HTTPException(400, "Manufacturer cannot be empty")
        detail.manufacturer = trimmed_manufacturer

    if payload.details is not None:
        detail.details = payload.details.strip() if payload.details else None

    if "folder_path" in payload.model_fields_set:
        detail.folder_path = payload.folder_path.strip().strip("/\\") if payload.folder_path and payload.folder_path.strip() else None

    if "project_id" in payload.model_fields_set:
        if payload.project_id is not None and payload.project_id > 0:
            p_res = await session.execute(select(Project).where(Project.id == payload.project_id))
            proj = p_res.scalars().first()
            if proj:
                detail.project_id = proj.id
                detail.project_name = proj.name
            else:
                detail.project_id = None
                detail.project_name = None
        else:
            detail.project_id = None
            detail.project_name = None

    await session.commit()
    await session.refresh(detail)
    return detail


@router.delete("/{detail_id}")
async def delete_construction_detail(
    detail_id: int,
    user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    detail = (await session.execute(select(ConstructionDetail).where(ConstructionDetail.id == detail_id))).scalars().first()
    if not detail:
        raise HTTPException(404, "Construction detail not found")

    if detail.created_by != user.email and user.role != "admin":
        raise HTTPException(403, "Not authorized to delete this construction detail")

    path = Path(detail.file_path)
    if path.exists():
        try:
            path.unlink()
        except Exception as e:
            print(f"Warning: could not delete file {path}: {e}")

    await session.delete(detail)
    await session.commit()

    return {"status": "ok", "deleted_id": detail_id}


# --- Sharing Endpoints (Admin Only) ---

@router.get("/shares/project/{project_id}", response_model=List[UserShareInfo])
async def get_project_shares(
    project_id: int,
    admin: User = Depends(get_admin_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Returns list of all users and whether this project's construction details are shared with them.
    Requires admin privileges.
    """
    p_res = await session.execute(select(Project).where(Project.id == project_id))
    proj = p_res.scalars().first()
    if not proj:
        raise HTTPException(404, "Project not found")

    users_res = await session.execute(select(User).order_by(User.id))
    all_users = users_res.scalars().all()

    shares_res = await session.execute(
        select(ConstructionDetailShare.user_id).where(ConstructionDetailShare.project_id == project_id)
    )
    shared_user_ids = set(shares_res.scalars().all())

    return [
        UserShareInfo(
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=u.role,
            is_shared=(u.id in shared_user_ids),
        )
        for u in all_users
    ]


@router.post("/shares/project/{project_id}", response_model=List[UserShareInfo])
async def update_project_shares(
    project_id: int,
    payload: ProjectShareUpdate,
    admin: User = Depends(get_admin_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Updates the list of users who have access to this project's construction details.
    Requires admin privileges.
    """
    p_res = await session.execute(select(Project).where(Project.id == project_id))
    proj = p_res.scalars().first()
    if not proj:
        raise HTTPException(404, "Project not found")

    users_res = await session.execute(select(User).order_by(User.id))
    all_users = {u.id: u for u in users_res.scalars().all()}

    # Delete existing project shares
    await session.execute(
        delete(ConstructionDetailShare).where(ConstructionDetailShare.project_id == project_id)
    )

    # Insert new shares
    target_ids = set(payload.user_ids)
    for u_id in target_ids:
        if u_id in all_users:
            target_user = all_users[u_id]
            new_share = ConstructionDetailShare(
                project_id=project_id,
                user_id=target_user.id,
                user_email=target_user.email,
                shared_by=admin.email,
            )
            session.add(new_share)

    await session.commit()

    return [
        UserShareInfo(
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=u.role,
            is_shared=(u.id in target_ids),
        )
        for u in all_users.values()
    ]

# app/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .routers import auth_google
from .routers import receipts
from .routers import payslips
from .routers import payslip_files
from .routers import trainings, construction_details
from .routers import notes, holidays
from .routers import me, earnings, expenses, admin, admin_backups, admin_status

# If you also have these routers, leave them; otherwise comment them out.
from .routers import projects, hotels, time_entries
from .db_utils import create_tables
from .utils.uploads import UploadLimitMiddleware

def cors_origins_list():
    raw = (settings.CORS_ORIGINS or "").strip()
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]

# Interactive docs are not exposed publicly
app = FastAPI(title="Timesheet API", docs_url=None, redoc_url=None, openapi_url=None)

@app.on_event("startup")
async def on_startup():
    await create_tables()

app.add_middleware(UploadLimitMiddleware)

# Order matters: CORS first (outermost), then Session.
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SESSION_SECRET or settings.JWT_SECRET,
    session_cookie=getattr(settings, "SESSION_COOKIE_NAME", "ts_session"),
    same_site="none",
    https_only=True,
    domain=getattr(settings, "SESSION_COOKIE_DOMAIN", None),
)

# Routers
app.include_router(auth_google.router)
app.include_router(me.router)
app.include_router(earnings.router)
app.include_router(payslips.router)
app.include_router(payslip_files.router)
app.include_router(trainings.router)
app.include_router(construction_details.router)
app.include_router(notes.router)
app.include_router(holidays.router)
app.include_router(receipts.router)
app.include_router(expenses.router)

# Optional, if present
app.include_router(projects.router)
app.include_router(hotels.router)
app.include_router(time_entries.router)
app.include_router(admin.router)
app.include_router(admin_backups.router)
app.include_router(admin_status.router)

@app.get("/")
async def root():
    return {"status": "ok", "service": "Timesheet API"}

@app.get("/healthz")
async def healthz():
    return {"ok": True}

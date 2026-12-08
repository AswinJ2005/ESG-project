from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import settings
from app.db.models import Workspace
from app.db.session import SessionLocal, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Ensure at least one default workspace exists on fresh boot
    with SessionLocal() as db:
        if db.query(Workspace).count() == 0:
            db.add(
                Workspace(
                    company_name="My ESG Workspace",
                    reporting_period="FY 2025-26",
                    industry_sector="Enterprise",
                    revenue_crore=1000.0,
                    frameworks=["BRSR", "GRI", "IFRS S2", "ESRS"],
                )
            )
            db.commit()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# Serve built React frontend in production / Docker if present
_CANDIDATE_DISTS = [
    Path(__file__).resolve().parents[1] / "frontend_dist",
    Path(__file__).resolve().parents[2] / "frontend" / "dist",
]
FRONTEND_DIST = next((p for p in _CANDIDATE_DISTS if p.exists()), None)
if FRONTEND_DIST is not None:
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")

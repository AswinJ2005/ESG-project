import logging
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db.models import Base, EmissionFactor

logger = logging.getLogger(__name__)


def _sqlite_fallback_url() -> str:
    db_path = Path(settings.UPLOAD_DIR) / "esg_platform.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


def build_engine(database_url: str | None = None):
    url = (database_url or settings.DATABASE_URL).strip()
    # In managed cloud environments like Render without a provisioned Postgres URL, avoid 127.0.0.1:5432 crash
    if not url or (database_url is None and os.getenv("RENDER") and ("localhost" in url or "127.0.0.1" in url)):
        logger.warning("No external DATABASE_URL configured on Render; using persistent SQLite storage.")
        url = _sqlite_fallback_url()
    # Normalize standard Render/Heroku PostgreSQL URLs to psycopg v3 driver
    elif url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


engine = build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db(target_engine=None) -> None:
    """Create extensions, tables, GIN full-text index (PostgreSQL), and seed emission factors."""
    global engine
    eng = target_engine or engine
    is_pg = eng.dialect.name == "postgresql"

    if is_pg:
        try:
            with eng.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto;"))
        except Exception as exc:
            if target_engine is None:
                logger.warning("PostgreSQL unreachable or pgvector missing (%s); falling back to persistent SQLite.", exc)
                eng = build_engine(_sqlite_fallback_url())
                engine = eng
                SessionLocal.configure(bind=eng)
                is_pg = False
            else:
                raise

    Base.metadata.create_all(bind=eng)

    if is_pg:
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    ALTER TABLE evidence_chunks
                    ADD COLUMN IF NOT EXISTS search_tsv tsvector
                    GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED;
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON evidence_chunks USING GIN (search_tsv);"
                )
            )

    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    with SessionCls() as db:
        seed_emission_factors(db)


def seed_emission_factors(db: Session) -> None:
    """Seed versioned, referenced emission factors for Scope 1, 2 (location/market), and 3."""
    defaults = [
        # Scope 2 Electricity
        ("grid_electricity", "Scope 2", "location", 0.716, "tCO2e", "MWh", "Central Electricity Authority (CEA) India CO2 Baseline Database", "CEA v19.0 (2024)", "India"),
        ("grid_electricity", "Scope 2", "market", 0.716, "tCO2e", "MWh", "Central Electricity Authority (CEA) Residual Mix", "CEA v19.0 Market", "India"),
        ("renewable_ppa_irec", "Scope 2", "market", 0.0, "tCO2e", "MWh", "GHG Protocol Scope 2 Quality Criteria (I-REC / PPA)", "GHG-S2 v2024", "Global"),
        ("grid_electricity_uk", "Scope 2", "location", 0.20705, "tCO2e", "MWh", "UK DESNZ / DEFRA Conversion Factors", "DEFRA 2024 v1.2", "UK"),
        # Scope 1 Stationary & Mobile Fuels
        ("diesel_combustion", "Scope 1", "standard", 2.687, "kgCO2e", "L", "UK DESNZ / DEFRA Liquid Fuels", "DEFRA 2024 v1.2", "Global"),
        ("natural_gas", "Scope 1", "standard", 2.021, "kgCO2e", "m3", "IPCC AR6 / DEFRA Gaseous Fuels", "DEFRA 2024 v1.2", "Global"),
        ("petrol_fleet", "Scope 1", "standard", 2.315, "kgCO2e", "L", "UK DESNZ / DEFRA Mobile Combustion", "DEFRA 2024 v1.2", "Global"),
        ("coal_bituminous", "Scope 1", "standard", 2.42, "tCO2e", "tonne", "IPCC 2006 / AR6 Stationary Combustion", "IPCC AR6 v2023", "Global"),
        ("lpg_fuel", "Scope 1", "standard", 1.557, "kgCO2e", "L", "UK DESNZ / DEFRA LPG Factor", "DEFRA 2024 v1.2", "Global"),
        # Scope 3 Categories
        ("business_air_travel", "Scope 3", "standard", 0.152, "kgCO2e", "pkm", "DEFRA Business Travel (with Radiative Forcing)", "DEFRA 2024 v1.2", "Global"),
        ("road_freight_hdv", "Scope 3", "standard", 0.107, "kgCO2e", "tkm", "DEFRA Freighting Goods", "DEFRA 2024 v1.2", "Global"),
        ("purchased_steel", "Scope 3", "standard", 1.85, "tCO2e", "tonne", "EPA / WorldSteel Supply Chain Factor", "EPA v2024.1", "Global"),
        ("waste_landfill", "Scope 3", "standard", 0.467, "tCO2e", "tonne", "DEFRA Waste Disposal", "DEFRA 2024 v1.2", "Global"),
        ("water_supply_treatment", "Scope 3", "standard", 0.344, "kgCO2e", "m3", "DEFRA Water Supply & Treatment", "DEFRA 2024 v1.2", "Global"),
    ]
    for fkey, scope, method, val, num_u, den_u, src, ver, reg in defaults:
        exists = (
            db.query(EmissionFactor)
            .filter_by(factor_key=fkey, version=ver, method=method)
            .first()
        )
        if not exists:
            db.add(
                EmissionFactor(
                    factor_key=fkey,
                    scope=scope,
                    method=method,
                    factor_value=val,
                    numerator_unit=num_u,
                    denominator_unit=den_u,
                    source_name=src,
                    version=ver,
                    region=reg,
                )
            )
    db.commit()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

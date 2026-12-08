import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, Workspace
from app.db.session import seed_emission_factors
from app.llm.gemini_client import gemini_client


@pytest.fixture(autouse=True)
def _offline_deterministic_tests(monkeypatch):
    """Ensure automated unit/integration tests stay fast and offline even when .env has a live API key."""
    monkeypatch.setattr(gemini_client, "api_key", "")
    monkeypatch.setattr(gemini_client, "_client", None)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionCls = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionCls()
    seed_emission_factors(db)
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def workspace(db_session):
    ws = Workspace(
        company_name="Apex Industries Ltd.",
        reporting_period="FY 2025-26",
        industry_sector="Manufacturing",
        revenue_crore=2300.0,
    )
    db_session.add(ws)
    db_session.commit()
    db_session.refresh(ws)
    return ws

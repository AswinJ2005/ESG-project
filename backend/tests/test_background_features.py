from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Workspace
from app.db.session import get_db, seed_emission_factors
from app.main import app


def test_questionnaire_report_and_sandbox_benchmark_complete_in_background(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    testing_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with testing_session() as db:
        seed_emission_factors(db)
        workspace = Workspace(
            company_name="Background Feature Test",
            reporting_period="FY 2025-26",
            industry_sector="Manufacturing",
            revenue_crore=2300.0,
        )
        db.add(workspace)
        db.commit()
        db.refresh(workspace)
        workspace_id = workspace.id

    def override_get_db():
        with testing_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.routes.SessionLocal", testing_session)
    monkeypatch.chdir(tmp_path)

    try:
        client = TestClient(app)

        questions = client.post(f"/api/workspaces/{workspace_id}/load-standard-questions")
        assert questions.status_code == 200
        question_workflow_id = questions.json()["workflow_id"]
        question_status = client.get(
            f"/api/workspaces/{workspace_id}/workflows/{question_workflow_id}/status"
        )
        assert question_status.json()["status"] == "completed"
        assert client.get(f"/api/workspaces/{workspace_id}/questionnaire").json()["summary"]["total"] == 12

        report_job = client.post(f"/api/workspaces/{workspace_id}/reindex")
        assert report_job.status_code == 200
        report_workflow_id = report_job.json()["workflow_id"]
        report_status = client.get(
            f"/api/workspaces/{workspace_id}/workflows/{report_workflow_id}/status"
        )
        assert report_status.json()["status"] == "completed"
        assert client.get(f"/api/workspaces/{workspace_id}/report").json()["report_markdown"]

        benchmark_job = client.post("/api/benchmark/sandbox?question_count=12")
        assert benchmark_job.status_code == 200
        benchmark_status = client.get(
            f"/api/benchmark/sandbox/{benchmark_job.json()['workflow_id']}"
        )
        assert benchmark_status.json()["status"] == "completed"
        assert benchmark_status.json()["result"]["question_count"] == 12
    finally:
        app.dependency_overrides.pop(get_db, None)

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Workspace
from app.db.session import get_db, seed_emission_factors
from app.main import app


def test_full_fastapi_http_endpoints(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with TestingSession() as db:
        seed_emission_factors(db)
        ws = Workspace(
            company_name="Apex E2E Test Ltd.",
            reporting_period="FY 2025-26",
            industry_sector="Manufacturing",
            revenue_crore=2300.0,
        )
        db.add(ws)
        db.commit()
        db.refresh(ws)
        wid = ws.id

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.routes.SessionLocal", TestingSession)
    monkeypatch.setattr("app.config.settings.UPLOAD_DIR", str(tmp_path))

    try:
        client = TestClient(app)

        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["registered_agents"] == 12

        reg = client.get("/api/agents/registry")
        assert reg.status_code == 200
        assert len(reg.json()) == 12

        bench = client.post(f"/api/workspaces/{wid}/benchmark?question_count=300")
        assert bench.status_code == 200
        b_data = bench.json()
        assert b_data["question_count"] == 300
        assert b_data["extraction_accuracy_pct"] == 100.0
        assert b_data["evidence_coverage_pct"] == 100.0

        q_res = client.get(f"/api/workspaces/{wid}/questionnaire?limit=10")
        assert q_res.status_code == 200
        assert q_res.json()["total"] == 300

        calc_res = client.get(f"/api/workspaces/{wid}/calculations")
        assert calc_res.status_code == 200
        assert calc_res.json()["summary"]["scope_1_tco2e"] > 0

        comp_res = client.get(f"/api/workspaces/{wid}/compliance")
        assert comp_res.status_code == 200
        assert comp_res.json()["summary"]["Missing Disclosure"] >= 1

        conf_res = client.get(f"/api/workspaces/{wid}/conflicts")
        assert conf_res.status_code == 200
        assert len(conf_res.json()) >= 1

        rag_res = client.post(f"/api/workspaces/{wid}/rag/search", json={"query": "Chennai electricity MWh"})
        assert rag_res.status_code == 200
        assert len(rag_res.json()) >= 1

        csv_res = client.get(f"/api/workspaces/{wid}/export/csv")
        assert csv_res.status_code == 200
        assert "Question Code" in csv_res.text

        # Test chat endpoint & history persistence
        chat_res = client.post(
            f"/api/workspaces/{wid}/chat",
            json={"message": "What are our Scope 1, 2 & 3 GHG emissions?"},
        )
        assert chat_res.status_code == 200
        chat_data = chat_res.json()
        assert chat_data["role"] == "assistant"
        assert "Scope 1" in chat_data["content"]
        assert len(chat_data["cards"]) >= 1

        hist_res = client.get(f"/api/workspaces/{wid}/chat")
        assert hist_res.status_code == 200
        assert len(hist_res.json()) == 2

        # Verify uploading a PDF even with is_questionnaire=true does NOT crash with 500
        import fitz

        doc = fitz.open()
        p = doc.new_page()
        p.insert_text((50, 60), "Infosys ESG Report Test: Grid electricity 500 MWh in FY 2025-26.")
        pdf_bytes = doc.tobytes()
        doc.close()

        up_res = client.post(
            f"/api/workspaces/{wid}/upload",
            files={"file": ("test_esg.pdf", pdf_bytes, "application/pdf")},
            data={"evidence_tier": "primary", "is_questionnaire": "true"},
        )
        assert up_res.status_code == 200
        assert up_res.json()["status"] == "indexed"

        # Reset workspace and confirm empty-workspace chat refuses to fabricate GHG numbers
        reset_res = client.post(f"/api/workspaces/{wid}/reset")
        assert reset_res.status_code == 200
        empty_chat = client.post(
            f"/api/workspaces/{wid}/chat",
            json={"message": "What are our Scope 1, 2 & 3 GHG emissions?"},
        )
        assert empty_chat.status_code == 200
        assert "No ESG document has been uploaded" in empty_chat.json()["content"]
        assert empty_chat.json()["cards"] == []
        # Verify upload summary table & relevant Q&A without cross-metric leaks
        txt_bytes = (
            b"Scope 1 direct emissions 11483 tCO2e. Water demand is 24 liters per person per day.\n"
            b"Whistleblower Policy covers ethical concerns in the company.\n"
            b"The details of CEO compensation are provided in the CEO Executive Employment Agreement.\n"
            b"Salil Parekh, Chief Executive Officer & Managing Director, held 13,89,633 equity shares representing 21.79 times his annual fixed salary.\n"
            b"A.G.S. Manikantha, Company Secretary, held 18,567 equity shares representing 4.04 times his annual fixed salary.\n"
        )
        up2 = client.post(
            f"/api/workspaces/{wid}/upload",
            files={"file": ("salary_and_water_test.txt", txt_bytes, "text/plain")},
            data={"evidence_tier": "primary", "is_questionnaire": "false"},
        )
        assert up2.status_code == 200

        sum_chat = client.post(
            f"/api/workspaces/{wid}/chat",
            json={"message": "Summarize my uploaded ESG document and show exact data table"},
        )
        assert sum_chat.status_code == 200
        s_cards = sum_chat.json()["cards"]
        assert any("columns" in c and "rows" in c and len(c["rows"]) >= 1 for c in s_cards)
        assert any("suggestions" in c and len(c["suggestions"]) >= 3 for c in s_cards)

        sal_chat = client.post(
            f"/api/workspaces/{wid}/chat",
            json={"message": "what is hightest salary in the company and tell his name?"},
        )
        assert sal_chat.status_code == 200
        sal_body = sal_chat.json()["content"]
        assert "Salil Parekh" in sal_body
        assert "Whistleblower Policy" not in sal_body
        assert "24 liters" not in str(sal_chat.json()["cards"])
    finally:
        app.dependency_overrides.clear()

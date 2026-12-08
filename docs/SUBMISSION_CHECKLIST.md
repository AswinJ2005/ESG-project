# Final Submission Checklist (Deadline: 08.12.2026, 12:00 PM)

- [x] **12-Agent Multi-Agent Platform**: Orchestrator, Planner, Research, Web Search, Web Scraping, Document Extraction, RAG, Calculation, ESG Mapping, Compliance, Verification, Report Generation
- [x] **Dynamic Agent Registry & Checkpointing**: Explicit I/O schemas, tools, token/latency/cost logs, failure injection, and resume-from-checkpoint recovery
- [x] **Universal Document Extraction**: Digital PDF, Scanned PDF/Image OCR (`RapidOCR` + Gemini Vision fallback), Multi-Sheet Excel (merged cells, hidden sheets, formulas), Word (`.docx`), column-agnostic Questionnaire CSV/XLSX
- [x] **Hybrid RAG + Deduplication**: `pgvector` cosine + PostgreSQL `tsvector` RRF with period/company/facility filters, primary vs secondary separation, SHA-256 duplicate filtering
- [x] **Deterministic Calculation Guardrail**: Scope 1, Scope 2 (location & market-based), Scope 3, and Intensity KPIs with versioned emission factors
- [x] **Compliance & Conflict Engines**: Missing Disclosure vs Non-Compliance separation; period/boundary/unit/actual-vs-estimated conflict escalation
- [x] **Connected Midnight Aurora Web UI**: All 8 views connected to live FastAPI REST + SSE endpoints
- [x] **Automated Tests & Ground-Truth Benchmark**: `pytest` suite + 300-question & 1,000-question benchmark scores
- [x] **Docker & Cloud Deployment Config**: `Dockerfile`, `docker-compose.yml`, `render.yaml`, `docs/database_schema.sql`, `docs/architecture.md`
- [ ] **Add `GEMINI_API_KEY` to `.env`** and verify live Gemini end-to-end run
- [ ] **Push code to a Public GitHub Repository**
- [ ] **Deploy Docker service publicly** (e.g., Render / Railway / Cloud Run) and verify public HTTPS URL
- [ ] **Record Working Demo Video** using `docs/DEMO_SCRIPT.md` and upload (YouTube unlisted / Loom / Google Drive public link)
- [ ] **Submit all 4 items in Google Form before 08.12.2026, 12:00 PM**:
  1. Demo video link
  2. Public GitHub repository link
  3. Live cloud deployment link
  4. Brief summary of platform accuracy scores

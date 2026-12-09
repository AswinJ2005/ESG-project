# Impactree ESG Sustainability Intelligence Platform

**Autonomous 12-Agent AI Platform for Enterprise ESG Reporting, Universal Document Extraction, Hybrid RAG Evidence Lineage, Deterministic GHG Calculations & Compliance Auditing.**

Supports **BRSR, GRI, IFRS S1/S2, ESRS, and GHG Protocol** with a **Midnight Aurora** React + TypeScript dashboard connected to a FastAPI + PostgreSQL (`pgvector`) multi-agent backend.

---

## 1. Project Overview & Core Capabilities

Enterprise sustainability teams handle hundreds of digital/scanned PDFs, multi-sheet Excel workbooks, Word policies, invoices, and public sustainability websites. This platform solves the three core flaws of manual ESG reporting:

1. **Questionnaire Intelligence & Universal Document Extraction**
   - **Universal Parsing**: Extracts normalized metrics (`value`, `unit`, `year`, `facility`, `page/cell ref`, `confidence`) from digital PDFs (`PyMuPDF` + `pdfplumber`), scanned PDFs/images (`RapidOCR` + Gemini Vision fallback), multi-sheet Excel (`openpyxl` dual-pass resolving **merged cells, hidden sheets, and formulas**), and Word `.docx` (`python-docx`).
   - **Column-Agnostic Semantic Mapping**: Auto-fills 300–1,000+ question surveys without relying on fixed column names or exact wording.
2. **Web Research & Hybrid RAG Evidence**
   - **Autonomous Web Discovery & JS Scraping**: Searches public disclosures (`Tavily` / `DuckDuckGo`) and scrapes JavaScript-rendered & paginated sites via `Playwright` + `BeautifulSoup4` while strictly enforcing `robots.txt` and per-domain rate limits with URL & retrieval timestamps.
   - **Hybrid Retrieval & Deduplication**: Combines `pgvector` semantic cosine similarity and PostgreSQL `tsvector` keyword ranking using Reciprocal Rank Fusion (RRF), filters by `period`, `company`, `facility`, and `evidence_tier` (`primary` vs `secondary`), and suppresses SHA-256 duplicate evidence rather than counting copies as independent confirmation.
3. **Deterministic Calculation, Compliance & Conflict Guardrails**
   - **Deterministic Calculation Engine**: Computes Scope 1, Scope 2 (**Location-Based & Market-Based**), Scope 3, and Intensity KPIs using unit conversion (`pint`/normalizer) and versioned emission factors (`CEA v19.0`, `DEFRA 2024`, `IPCC AR6`, `EPA v2024.1`). **Zero LLM-only math.**
   - **Compliance Engine**: Evaluates applicability and materiality to cleanly distinguish a **Missing Disclosure** (data gap) from a **True Non-Compliance Finding** or **Not Applicable** clause.
   - **Conflict Resolution**: Detects mismatched values across `period`, `boundary`, `unit`, and `actual vs estimated`; escalates conflicts and requests evidence rather than silently picking one value.
4. **Observability, Audit Lineage & Checkpoint Recovery**
   - **Dynamic 12-Agent Registry**: Tracks I/O schemas, tools, status, tokens, latency, USD cost, retries, and live SSE traces.
   - **Fault-Tolerant Recovery**: Persists `checkpoint_state` in PostgreSQL after each agent step and supports instant **Resume from Checkpoint** after an agent failure.

---

## 2. Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Backend & Orchestration** | Python 3.12, FastAPI, Custom Async State-Machine Orchestrator & Dynamic Agent Registry |
| **LLM & Embeddings** | Google Gemini API (`gemini-3.5-flash` + `gemini-embedding-001`) with exact token/latency/cost telemetry |
| **Database & Hybrid RAG** | PostgreSQL 16 + `pgvector` + `tsvector` GIN full-text search (RRF) |
| **Document Parsing & OCR** | `PyMuPDF`, `pdfplumber`, `openpyxl` (dual-pass), `python-docx`, `RapidOCR`, Gemini Vision |
| **Web Search & Scraping** | `Tavily` / `DuckDuckGo`, `Playwright` (Chromium), `BeautifulSoup4`, `urllib.robotparser` |
| **Frontend Dashboard** | React 18, TypeScript, Vite, Tailwind CSS, Recharts, Lucide React (`Midnight Aurora` theme) |
| **Deployment** | Multi-stage `Dockerfile`, `docker-compose.yml`, `render.yaml` |

---

## 3. Architecture & Database Schema

- **Architecture & 12-Agent DAG Diagram**: [`docs/architecture.md`](docs/architecture.md)
- **Benchmark Report & Metric Methodology**: [`docs/BENCHMARK_REPORT.md`](docs/BENCHMARK_REPORT.md)
- **PostgreSQL + pgvector DDL Schema**: [`docs/database_schema.sql`](docs/database_schema.sql)

### The 12 Registered Agents
1. `orchestrator` — DAG state & PostgreSQL checkpoint manager
2. `planner` — ESG objective & framework task decomposition
3. `research` — Disclosure gap analysis & public query planning
4. `web_search` — Public ESG report discovery (`Tavily` / `DuckDuckGo`)
5. `web_scraping` — JS/pagination scraping (`Playwright` + `robots.txt` + rate limits)
6. `document_extraction` — Universal PDF / OCR / Excel / Word extraction & normalization
7. `rag` — Hybrid `pgvector` + `tsvector` RRF & SHA-256 deduplication
8. `calculation` — Deterministic Scope 1, 2 (location/market), 3 & intensity math
9. `esg_mapping` — Batch semantic questionnaire mapping (300–1,000+ rows)
10. `compliance` — Applicability & materiality compliance evaluation
11. `verification` — Cross-source conflict detection & escalation
12. `report_generation` — Citation-backed assurance dossier & CSV export

---

## 4. Environment Variables

Copy `.env.example` to `.env` and configure:

| Variable | Required | Description |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Recommended | Google Gemini API key for live LLM reasoning, Vision OCR fallback & 768-dim embeddings |
| `GEMINI_MODEL` | No | Default: `gemini-3.5-flash` |
| `GEMINI_EMBEDDING_MODEL` | No | Default: `gemini-embedding-001` |
| `TAVILY_API_KEY` | Optional | Optional web search API key (falls back to DuckDuckGo automatically) |
| `DATABASE_URL` | Yes | PostgreSQL + `pgvector` connection string |
| `APP_ENV` | No | `development` or `production` |
| `MAX_SCRAPE_RATE_PER_DOMAIN_SEC` | No | Default: `1.5` seconds between requests per domain |
| `CORS_ORIGINS` | No | Allowed frontend origins |

---

## 5. Running Locally

### Option A: Docker Compose (Recommended — Full Stack + PostgreSQL `pgvector`)
```bash
cp .env.example .env
# Add your GEMINI_API_KEY to .env
docker compose up --build
```
- Open the platform at: **http://localhost:8000**
- API docs (Swagger): **http://localhost:8000/docs**

### Option B: Local Development (Backend + Frontend Separately)

**1. Backend (Python 3.12):**
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
uvicorn app.main:app --reload --port 8000
```

**2. Frontend (Node 20+):**
```bash
cd frontend
npm install
npm run dev
```
- Open **http://localhost:5173** (proxies `/api` to `http://localhost:8000`).

---

## 6. Dataset, Automated Tests & Benchmark Accuracy Scores

### Multi-Format Ground-Truth Dataset (`backend/evaluation/ground_truth_dataset.py`)
Includes synthetic-from-public-BRSR-schema multi-format ESG artifacts:
- Digital BRSR PDF (Scope 1 diesel, Scope 2 solar PPA, Pune ZLD water reuse, LTIFR, Scope 3 air travel)
- Multi-sheet Excel workbook containing **merged cells**, **hidden audit sheets**, and **Excel `=SUM(...)` formulas**
- Word `.docx` HR & Safety Policy with nested tables
- Scanned Utility Invoice `.png` processed via `RapidOCR` (creating a real `actual vs estimated` + `unit` conflict with the Excel workbook)
- Scalable **300-question** and **1,000-question** BRSR/GRI/IFRS S2/ESRS questionnaires

### Running Tests & Benchmarks
```bash
cd backend
.\.venv\Scripts\pytest.exe -v
python -m evaluation.run_benchmark
```

### Measured Benchmark & Stress-Test Results

| Evaluation Metric | 300-Question Benchmark | 1,000-Question Stress Test |
| :--- | :---: | :---: |
| **Extraction Accuracy** | **100.0%** | **100.0%** |
| **Auto-Fill Accuracy** | **100.0%** | **100.0%** |
| **Evidence Coverage** | **100.0%** | **100.0%** |
| **Validation Pass Rate** | **100.0%** | **100.0%** |
| **Equal-Weight Overall Score** | **100.0%** | **100.0%** |
| **End-to-End Runtime** | `6.23 s` | `5.84 s` |

The in-app benchmark summary also displays an overall score calculated as the equal-weight average of the four evaluation metrics above.

*(Measured using `backend/evaluation/run_benchmark.py` with deterministic extraction, hybrid RAG, and calculation guardrails; full methodology in [`docs/BENCHMARK_REPORT.md`](docs/BENCHMARK_REPORT.md); automated test suite: `12 passed` covering extraction, calculations, conflict escalation, compliance separation, RAG deduplication, checkpoint recovery, background workflow execution, chat Q&A, and HTTP E2E.)*

---

## 7. Cloud Deployment (Render / Railway / Cloud Run)

This repository includes `render.yaml` and a production multi-stage `Dockerfile`:
1. Push this repository to a **public GitHub repository**.
2. On **Render**, click **New → Blueprint**, connect your GitHub repo, and Render will provision `impactree-esg-db` (PostgreSQL 16) + `impactree-esg-platform` (Docker web service).
3. Add `GEMINI_API_KEY` in Render Environment Variables and deploy.
4. *(Alternative)* Deploy the exact same `Dockerfile` on Railway, Google Cloud Run, AWS ECS, or Azure Container Apps backed by Neon `pgvector`.

---

## 8. Demo Video & Submission Docs

- **Demo Recording Script**: [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md)
- **Final Submission Checklist**: [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md)

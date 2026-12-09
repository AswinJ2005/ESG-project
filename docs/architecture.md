# System Architecture — Impactree ESG Sustainability Intelligence Platform

## 1. End-to-End Platform Architecture

```mermaid
flowchart TB
    UI["React + TypeScript Workspace (Chat + ESG Analytics)"] -->|REST + SSE| API["FastAPI Backend Gateway"]
    API --> ORCH["Async State-Machine Orchestrator & 12-Agent Registry"]
    ORCH --> PARSER["Universal Extractor (PyMuPDF, pdfplumber, openpyxl, python-docx, RapidOCR, Gemini Vision)"]
    ORCH --> WEB["Web Search (Tavily / DuckDuckGo) + Playwright JS Scraper (robots.txt + Rate Limit)"]
    ORCH --> RAG["Hybrid RAG Engine (pgvector Cosine + PostgreSQL tsvector + RRF + SHA-256 Dedup)"]
    ORCH --> LLM["Google Gemini API (gemini-3.5-flash + gemini-embedding-001)"]
    ORCH --> CALC["Deterministic Calculation Engine (pint + Versioned Emission Factors)"]
    ORCH --> COMP["Compliance Engine (BRSR, GRI, IFRS S1/S2, ESRS, GHG Protocol)"]
    ORCH --> CONF["Conflict Detection & Escalation Engine (Period / Boundary / Unit / Actual vs Est)"]
    PARSER --> DB[("PostgreSQL 16 + pgvector + GIN tsvector (SQLite Fallback)")]
    RAG --> DB
    CALC --> DB
    COMP --> DB
    CONF --> DB
    ORCH --> DB
```

## 2. 12-Agent Execution DAG & Checkpoint Recovery

```mermaid
flowchart LR
    A1["1. Orchestrator"] --> A2["2. Planner"]
    A2 --> A3["3. Research"]
    A3 --> A4["4. Web Search"]
    A4 --> A5["5. Web Scraping"]
    A5 --> A6["6. Document Extraction"]
    A6 --> A7["7. Hybrid RAG"]
    A7 --> A8["8. Calculation"]
    A8 --> A9["9. ESG Mapping"]
    A9 --> A10["10. Compliance"]
    A10 --> A11["11. Verification"]
    A11 --> A12["12. Report Generation"]
```

After every agent finishes, the orchestrator persists `checkpoint_state` and `current_step` in PostgreSQL. If any agent fails (or a failure is injected for verification), invoking `POST /api/workflows/{id}/resume` skips already-completed steps (`1..checkpoint_step`) and resumes cleanly from the failed step without duplicating RAG chunks or metrics.

## 3. End-to-End Audit Lineage

`Questionnaire Item` → `Agent Execution Path` → `Source File / URL + Page/Cell Ref` → `Hybrid RAG Chunk (Primary vs Secondary)` → `Deterministic Calculation Formula + Emission Factor Version` → `Conflict Escalation / Reviewer Approval`.

## 4. Benchmark Execution Architecture

```mermaid
flowchart LR
    BENCH["Benchmark Request<br/>300 / 1,000 Questions"] --> SANDBOX["Isolated Benchmark Workspace"]
    SANDBOX --> FIXTURE["Ground-Truth Bundle Generator"]
    FIXTURE --> INPUTS["PDF + Excel + DOCX + PNG + CSV"]
    INPUTS --> WORKFLOW["12-Agent Workflow"]
    WORKFLOW --> STORE["PostgreSQL / pgvector"]
    STORE --> METRICS["Accuracy + Coverage + Validation Metrics"]
    METRICS --> RESULT["Workflow Checkpoint + API / UI Response"]

    WORKFLOW -. failure injection .-> CHECKPOINT["Persisted Agent Checkpoint"]
    CHECKPOINT -. resume .-> WORKFLOW
```

See [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) for metric formulas, dataset details, reproducible commands, and benchmark limitations.

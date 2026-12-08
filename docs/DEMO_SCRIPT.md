# Working Demo Video Recording Script (~3.5 Minutes)

Follow this exact sequence while recording your screen (e.g., via OBS Studio, Loom, or Windows Game Bar `Win + Alt + R`) to cover every requirement in the Impactree Assignment Brief.

## Pre-Recording Setup
1. Ensure `.env` has your `GEMINI_API_KEY` and PostgreSQL (`pgvector`) is running via `docker compose up --build` (or local FastAPI + Vite dev servers).
2. Open the live dashboard in Chrome (`http://localhost:8000` in Docker, or `http://localhost:5173` in local dev).
3. Have one sample PDF/Excel/CSV ready if you want to demonstrate manual upload alongside the multi-format bundle.

---

## Scene-by-Scene Script

### Scene 1: Executive Overview & Platform Architecture (0:00 – 0:30)
- Show the **Executive Overview** (`Midnight Aurora` UI).
- Briefly explain: *"This is our autonomous 12-agent ESG Sustainability Intelligence Platform supporting BRSR, GRI, IFRS S1/S2, ESRS, and GHG Protocol."*
- Point out the 4 accuracy gauges (`Extraction Accuracy`, `Auto-Fill Accuracy`, `Evidence Coverage`, `Validation Pass Rate`) and the **Load Sample ESG Bundle & Benchmark** button.

### Scene 2: Document Upload & Web Scraping (0:30 – 1:10)
- Click **Documents & Web** in the sidebar.
- Upload a PDF or Excel file (or trigger **Load Sample ESG Bundle** to ingest Digital PDF, Multi-Sheet Excel with merged cells + hidden sheets + formulas, Word `.docx`, Scanned Utility Invoice PNG via OCR, and a 300-question CSV).
- Point out the **Live Web Discovery & JS Scraping** panel (`robots.txt` enforcement + per-domain rate limits + primary vs. secondary classification + duplicate chunk filtering).

### Scene 3: Agent Execution, Failure Injection & Checkpoint Recovery (1:10 – 2:00) *(CRITICAL)*
- Click **12-Agent Execution** in the sidebar.
- Show the **Dynamic 12-Agent Registry** (all 12 agents, tools, tokens, latency, cost).
- Select **`Inject Failure at #6 (Doc Extraction)`** from the dropdown and click **Run Workflow**.
- Show the real-time SSE trace stopping cleanly at Step 6 (`status: failed`, `checkpoint_step: 5` persisted in PostgreSQL).
- Now click **Resume from Step 5** — show steps 1–5 skipping via cached checkpoints, step 6 recovering cleanly, and steps 7–12 completing (`status: completed`, `12/12`).

### Scene 4: Questionnaire Auto-Fill & Audit Lineage (2:00 – 2:35)
- Click **Questionnaires** in the sidebar.
- Show all 300+ questions mapped across `BRSR`, `GRI`, `IFRS S2`, and `ESRS`.
- Filter by framework/status and **click any row** to open the **Audit Lineage Drawer** showing `Question → Agent Path → Exact Page/Cell Citation → Formula → Approval`.
- Click **Approve Disclosure** to show live approval state persistence.

### Scene 5: Deterministic ESG Calculations (2:35 – 3:00)
- Click **ESG Calculations** in the sidebar.
- Emphasize the **Deterministic Python Calculation Guardrail** (zero LLM-only math).
- Show Scope 1, Scope 2 (**Location-Based** and **Market-Based**), Scope 3, Intensity KPIs, and the **Formula & Emission Factor Audit Ledger** (`CEA v19.0`, `DEFRA 2024`).
- Change the kWh input in the live simulator to show instant unit conversion (`kWh → MWh`) and `tCO2e` recalculation.

### Scene 6: Conflict Detection & Compliance Monitoring (3:00 – 3:35)
- Click **Evidence & Conflicts** in the sidebar.
- Run a **Hybrid RAG Search** (`pgvector` + `tsvector` RRF) and show Primary vs. Secondary tags.
- Scroll to the **Conflict Queue**: show the Pune electricity mismatch (`4,210 MWh` OCR invoice vs. `4,680,000 kWh` Excel formula) flagged as `escalated`—proving the platform **never silently picks one value**. Click **Approve Candidate A** or **Request Additional Evidence**.
- Click **Compliance Monitor** to show how **Missing Disclosures** (data gaps) are cleanly separated from **True Non-Compliance Findings** (e.g., ZLD threshold breach) and **Not Applicable** clauses.

### Scene 7: Reports & Export (3:35 – 3:50)
- Click **Reports & Export**, show the citation-backed ESG dossier and click **Export Questionnaire CSV**.
- Wrap up cleanly!

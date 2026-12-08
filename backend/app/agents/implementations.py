import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agents.registry import AgentSpec, agent_registry
from app.db.models import (
    Calculation,
    ComplianceFinding,
    Conflict,
    EvidenceChunk,
    ExtractedMetric,
    QuestionnaireItem,
    Source,
    Workspace,
)
from app.engines.calculation_engine import run_deterministic_calculations
from app.engines.compliance_engine import evaluate_compliance
from app.engines.conflict_engine import detect_conflicts
from app.extraction.universal_parser import parse_any_document
from app.llm.gemini_client import gemini_client
from app.rag.hybrid_rag import hybrid_search, index_source_chunks
from app.web.research_scraper import scrape_sustainability_site, search_esg_web


def _usage_dict(tokens_in: int = 0, tokens_out: int = 0, cost_usd: float = 0.0) -> dict[str, Any]:
    return {"tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": cost_usd}


async def run_orchestrator_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise ValueError(f"Workspace {workspace_id} not found")
    return {
        "output": {
            "company": ws.company_name,
            "period": ws.reporting_period,
            "frameworks": ws.frameworks,
            "dag_steps": 12,
        },
        "tools_used": ["state_checkpoint_manager"],
        **_usage_dict(),
    }


async def run_planner_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    q_count = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).count()
    src_count = db.query(Source).filter(Source.workspace_id == workspace_id).count()
    objective = state.get("objective", "Complete ESG disclosure extraction, mapping, calculation, and compliance audit.")

    tokens_in = tokens_out = 0
    cost = 0.0
    plan_steps = [
        "1. Discover & scrape public ESG disclosures if external URLs or web search enabled",
        "2. Extract and normalize metrics from uploaded PDFs, Excel (merged/hidden/formulas), Word & OCR",
        "3. Index deduplicated evidence into Hybrid RAG (pgvector + tsvector)",
        "4. Execute deterministic Scope 1, 2 (location/market), and 3 calculations",
        "5. Semantically map questionnaire items with exact page/cell/URL citations",
        "6. Detect value/unit/period/boundary conflicts and evaluate framework compliance",
        "7. Generate assurance-ready ESG report with full audit lineage",
    ]
    if gemini_client.is_configured():
        res = await asyncio.to_thread(
            gemini_client.generate_json,
            system_prompt="You are an ESG Sustainability Planning Agent. Output JSON with keys: plan_steps (list of strings), priority_frameworks (list), risk_focus (string).",
            user_prompt=f"Company: {ws.company_name}, Sector: {ws.industry_sector}, Period: {ws.reporting_period}, Sources: {src_count}, Questions: {q_count}, Objective: {objective}",
        )
        tokens_in, tokens_out, cost = res.tokens_in, res.tokens_out, res.cost_usd
        if isinstance(res.parsed_json, dict) and isinstance(res.parsed_json.get("plan_steps"), list):
            plan_steps = res.parsed_json["plan_steps"]

    return {
        "output": {"plan_steps": plan_steps, "question_count": q_count, "source_count": src_count},
        "tools_used": ["gemini_planner" if gemini_client.is_configured() else "structured_dag_planner"],
        **_usage_dict(tokens_in, tokens_out, cost),
    }


async def run_research_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    enable_web = bool(state.get("enable_web_research", False))
    queries = [f"{ws.company_name} sustainability BRSR ESG report {ws.reporting_period}"] if enable_web else []
    target_urls = state.get("target_urls", [])
    return {
        "output": {
            "enable_web_research": enable_web,
            "search_queries": queries,
            "target_urls": target_urls,
        },
        "tools_used": ["disclosure_gap_analyzer"],
        **_usage_dict(),
    }


async def run_web_search_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    research_out = state.get("research", {})
    queries = research_out.get("search_queries", [])
    discovered: list[dict[str, str]] = []
    for q in queries[:2]:
        discovered.extend(search_esg_web(q, max_results=3))
    return {
        "output": {"results_found": len(discovered), "results": discovered},
        "tools_used": ["tavily_or_duckduckgo_search"],
        **_usage_dict(),
    }


async def run_web_scraping_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    urls: list[str] = list(state.get("target_urls") or [])
    for item in state.get("web_search", {}).get("results", []):
        if item.get("url") and len(urls) < 2:
            urls.append(item["url"])

    scraped_summary: list[dict[str, Any]] = []
    for url in urls[:3]:
        res = await scrape_sustainability_site(url, max_pages=2)
        if res.text_content:
            src = Source(
                workspace_id=workspace_id,
                title=res.title[:500] or url,
                source_kind="web_page",
                evidence_tier="secondary",
                source_url=res.url,
                robots_allowed=res.robots_allowed,
                published_date=res.published_date,
                extraction_metadata={
                    "used_playwright": res.used_playwright,
                    "pages_visited": res.pages_visited,
                    "retrieved_at": res.retrieved_at,
                },
                status="indexed",
            )
            db.add(src)
            db.commit()
            db.refresh(src)
            index_source_chunks(
                db=db,
                workspace_id=workspace_id,
                source_id=src.id,
                company=ws.company_name,
                raw_chunks=[{"content": res.text_content[:12000], "page_or_cell_ref": res.url, "period": ws.reporting_period}],
                evidence_tier="secondary",
                default_period=ws.reporting_period,
            )
        scraped_summary.append(
            {
                "url": res.url,
                "robots_allowed": res.robots_allowed,
                "pages_visited": res.pages_visited,
                "used_playwright": res.used_playwright,
                "retrieved_at": res.retrieved_at,
                "error": res.error,
            }
        )
    return {
        "output": {"urls_processed": len(scraped_summary), "scraped": scraped_summary},
        "tools_used": ["playwright_scraper", "robotparser", "rate_limiter"],
        **_usage_dict(),
    }


async def run_document_extraction_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    sources = db.query(Source).filter(Source.workspace_id == workspace_id, Source.file_path.isnot(None)).all()

    total_metrics = 0
    total_chunks = 0
    duplicates_filtered = 0

    for src in sources:
        # Skip if already parsed & metrics exist (idempotent on checkpoint resume)
        existing_chunks = db.query(EvidenceChunk).filter(EvidenceChunk.source_id == src.id).count()
        if existing_chunks > 0:
            total_chunks += existing_chunks
            total_metrics += db.query(ExtractedMetric).filter(ExtractedMetric.source_id == src.id).count()
            continue

        fp = Path(src.file_path)
        if not fp.exists():
            continue
        parsed = await asyncio.to_thread(parse_any_document, fp)
        src.source_kind = parsed.source_kind
        src.content_hash = parsed.content_hash
        src.extraction_metadata = parsed.extraction_metadata
        src.status = "indexed"

        for rec in parsed.metrics:
            db.add(
                ExtractedMetric(
                    workspace_id=workspace_id,
                    source_id=src.id,
                    metric_key=rec.metric_key,
                    raw_label=rec.raw_label,
                    value=rec.value,
                    unit=rec.unit,
                    normalized_value=rec.normalized_value,
                    normalized_unit=rec.normalized_unit,
                    reporting_year=rec.reporting_year,
                    facility=rec.facility,
                    boundary=rec.boundary,
                    data_quality=rec.data_quality,
                    page_or_cell_ref=rec.page_or_cell_ref,
                    confidence=rec.confidence,
                )
            )
            total_metrics += 1
        db.commit()

        rag_stats = index_source_chunks(
            db=db,
            workspace_id=workspace_id,
            source_id=src.id,
            company=ws.company_name,
            raw_chunks=[
                {
                    "content": c.content,
                    "page_or_cell_ref": c.page_or_cell_ref,
                    "period": c.period or ws.reporting_period,
                    "facility": c.facility,
                }
                for c in parsed.chunks
            ],
            evidence_tier=src.evidence_tier,
            default_period=ws.reporting_period,
        )
        total_chunks += rag_stats["indexed"]
        duplicates_filtered += rag_stats["duplicates_detected"]

    return {
        "output": {
            "documents_processed": len(sources),
            "metrics_extracted": total_metrics,
            "chunks_indexed": total_chunks,
            "duplicates_detected": duplicates_filtered,
        },
        "tools_used": ["pymupdf", "pdfplumber", "openpyxl_dual_pass", "python_docx", "rapidocr"],
        **_usage_dict(),
    }


async def run_rag_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    total_chunks = db.query(EvidenceChunk).filter(EvidenceChunk.workspace_id == workspace_id).count()
    unique_chunks = db.query(EvidenceChunk).filter(
        EvidenceChunk.workspace_id == workspace_id, EvidenceChunk.is_duplicate == False  # noqa: E712
    ).count()
    primary_chunks = db.query(EvidenceChunk).filter(
        EvidenceChunk.workspace_id == workspace_id,
        EvidenceChunk.is_duplicate == False,  # noqa: E712
        EvidenceChunk.evidence_tier == "primary",
    ).count()
    sample_query = "Scope 1 Scope 2 electricity emissions water safety"
    sample_vector = await asyncio.to_thread(gemini_client.embed_texts, [sample_query])
    sample_hits = hybrid_search(
        db,
        workspace_id,
        sample_query,
        top_k=5,
        query_embedding=sample_vector[0],
    )
    return {
        "output": {
            "total_chunks": total_chunks,
            "unique_chunks": unique_chunks,
            "duplicates_suppressed": total_chunks - unique_chunks,
            "primary_chunks": primary_chunks,
            "sample_top_hits": [h.page_or_cell_ref for h in sample_hits],
        },
        "tools_used": ["pgvector_cosine", "tsvector_bm25", "rrf_fusion", "sha256_dedup"],
        **_usage_dict(),
    }


async def run_calculation_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    summary = run_deterministic_calculations(db, workspace_id, clear_existing=True)
    return {
        "output": summary,
        "tools_used": ["pint_unit_converter", "versioned_emission_factors", "deterministic_ghg_engine"],
        **_usage_dict(),
    }


def _match_deterministic_metric_or_calc(
    prompt: str,
    calcs: list[Calculation],
    metrics: list[ExtractedMetric],
    evidences: list[Any],
) -> tuple[str | None, float, list[dict[str, Any]], str]:
    """Ground-truth deterministic matching helper when mapping questions from retrieved evidence & calculations."""
    p = prompt.lower()
    # Scope 2 Market vs Location (or single Scope 2 disclosure fallback)
    if "scope 2" in p:
        method = "location" if "location" in p else "market"
        matched = [c for c in calcs if c.scope == "Scope 2" and c.method == method]
        if not matched and "location" not in p:
            matched = [c for c in calcs if c.scope == "Scope 2"]
        if matched:
            total = round(sum(c.result_value for c in matched), 2)
            cites = [{"ref": c.citation_ref, "formula": c.formula, "factor": c.factor_reference} for c in matched]
            return f"{total:,.2f} tCO2e ({matched[0].method.title()}-Based)", 0.97, cites, "Deterministic Calculation Engine"

    if "scope 1" in p:
        matched = [c for c in calcs if c.scope == "Scope 1"]
        if matched:
            total = round(sum(c.result_value for c in matched), 2)
            cites = [{"ref": c.citation_ref, "formula": c.formula, "factor": c.factor_reference} for c in matched]
            return f"{total:,.2f} tCO2e", 0.96, cites, "Deterministic Calculation Engine"

    if "scope 3" in p:
        # Do not falsely map unrelated Scope 3 categories (e.g., Cat 11 sold products or Cat 15 financed emissions)
        if any(term in p for term in ["category 11", "cat 11", "sold products", "category 15", "financed emissions"]):
            return None, 0.0, [], "No Source Evidence Found"
        matched = [c for c in calcs if c.scope == "Scope 3"]
        if matched:
            total = round(sum(c.result_value for c in matched), 2)
            cites = [{"ref": c.citation_ref, "formula": c.formula, "factor": c.factor_reference} for c in matched]
            return f"{total:,.2f} tCO2e", 0.93, cites, "Deterministic Calculation Engine"

    # Match extracted metrics directly by keyword
    for m in metrics:
        key_words = [w for w in m.metric_key.split("_") if len(w) > 2]
        if key_words and all(w in p for w in key_words[:2]):
            return (
                f"{m.value:g} {m.unit} ({m.facility}, {m.reporting_year})",
                round(m.confidence, 3),
                [{"ref": m.page_or_cell_ref, "tier": "primary", "snippet": m.raw_label}],
                "Extracted Metric + Hybrid RAG",
            )

    if evidences:
        import re
        from app.rag.hybrid_rag import _extract_query_terms

        q_terms = _extract_query_terms(prompt)
        best_sent = None
        best_hit = evidences[0]
        best_score = -1.0

        for ev in evidences[:3]:
            if ev.rrf_score <= 0.012:
                continue
            lines = [ln.strip() for ln in ev.content.splitlines() if ln.strip() and "external document" not in ln.lower()]
            clean = " ".join(lines)
            for sent in re.split(r"(?<=[.!?])\s+", clean):
                s = sent.strip(" •-")
                if len(s) < 20 or len(s) > 360:
                    continue
                hits = sum(1 for t in q_terms if t in s.lower())
                sc = hits * 2.0 + (1.5 if re.search(r"\d", s) else 0.0)
                if sc > best_score:
                    best_score = sc
                    best_sent = s
                    best_hit = ev

        if best_sent or best_hit.rrf_score > 0.015:
            snippet = best_sent or " ".join(best_hit.content.splitlines()[:4])[:260]
            conf = min(0.95, round(0.75 + best_hit.semantic_score * 0.2, 3))
            return (
                snippet,
                conf,
                [{"ref": best_hit.page_or_cell_ref, "tier": best_hit.evidence_tier, "rrf": best_hit.rrf_score}],
                "Hybrid RAG Retrieval",
            )

    return None, 0.0, [], "No Source Evidence Found"


async def run_esg_mapping_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    questions = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).all()
    calcs = db.query(Calculation).filter(Calculation.workspace_id == workspace_id).all()
    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()

    tokens_in = tokens_out = 0
    cost = 0.0
    mapped = 0
    missing = 0

    question_vectors = await asyncio.to_thread(
        gemini_client.embed_texts,
        [q.prompt for q in questions],
    ) if questions else []
    if len(question_vectors) != len(questions):
        raise RuntimeError("Embedding service returned an unexpected number of questionnaire vectors.")

    # Retrieve hybrid evidence for every question; batch-call Gemini if configured for nuanced semantic synthesis
    batch_for_llm: list[dict[str, Any]] = []
    for q, query_vector in zip(questions, question_vectors):
        evidences = hybrid_search(db, workspace_id, q.prompt, top_k=3, query_embedding=query_vector)
        ans, conf, cites, method_used = _match_deterministic_metric_or_calc(q.prompt, calcs, metrics, evidences)

        if ans is not None and (not gemini_client.is_configured() or conf >= 0.85):
            q.answer = ans
            q.confidence = conf
            q.citations = cites
            q.status = "auto_filled"
            q.audit_lineage = {
                "question_code": q.question_code,
                "agent_path": ["RAG Agent", "ESG Mapping Agent", method_used],
                "citations": cites,
                "confidence": conf,
            }
            mapped += 1
        elif gemini_client.is_configured():
            batch_for_llm.append(
                {
                    "id": q.id,
                    "code": q.question_code,
                    "prompt": q.prompt,
                    "deterministic_hint": ans,
                    "evidences": [
                        {"ref": e.page_or_cell_ref, "tier": e.evidence_tier, "text": e.content[:450]}
                        for e in evidences
                    ],
                }
            )
        else:
            q.answer = "Missing Disclosure — no primary or secondary evidence found across indexed documents."
            q.confidence = 0.90
            q.citations = []
            q.status = "missing"
            q.audit_lineage = {
                "question_code": q.question_code,
                "agent_path": ["RAG Agent", "ESG Mapping Agent"],
                "citations": [],
                "note": "Explicitly marked missing rather than fabricated.",
            }
            missing += 1

    # Batch semantic synthesis via Gemini (chunks of 15 questions per call for 300-1,000 scale)
    if gemini_client.is_configured() and batch_for_llm:
        q_by_id = {q.id: q for q in questions}
        for i in range(0, len(batch_for_llm), 15):
            chunk_items = batch_for_llm[i : i + 15]
            try:
                res = await asyncio.to_thread(
                    gemini_client.generate_json,
                    system_prompt=(
                        "You are an ESG Questionnaire Mapping Agent. Answer each question ONLY from the provided "
                        "evidences and deterministic_hint. Never fabricate numbers or citations. If evidence is absent, "
                        "set status='missing' and answer='Missing Disclosure — no source evidence found'. "
                        "Return JSON: {\"answers\": [{\"id\": \"...\", \"answer\": \"...\", \"confidence\": 0.0-1.0, "
                        "\"status\": \"auto_filled|missing\", \"citations\": [{\"ref\": \"...\"}]}]}"
                    ),
                    user_prompt=json.dumps(chunk_items),
                )
                tokens_in += res.tokens_in
                tokens_out += res.tokens_out
                cost += res.cost_usd
                ans_list = res.parsed_json.get("answers", []) if isinstance(res.parsed_json, dict) else []
            except Exception:
                ans_list = []

            handled_ids: set[str] = set()
            for item in ans_list:
                q_obj = q_by_id.get(item.get("id"))
                if not q_obj:
                    continue
                handled_ids.add(q_obj.id)
                st = item.get("status", "missing")
                cites = item.get("citations", [])
                if st == "auto_filled" and not cites:
                    st = "missing"
                q_obj.answer = item.get("answer", "")
                q_obj.confidence = float(item.get("confidence", 0.85))
                q_obj.citations = cites
                q_obj.status = st
                q_obj.audit_lineage = {
                    "question_code": q_obj.question_code,
                    "agent_path": ["RAG Agent", "ESG Mapping Agent", "Gemini Semantic Mapper"],
                    "citations": cites,
                    "confidence": q_obj.confidence,
                }
                if st == "auto_filled":
                    mapped += 1
                else:
                    missing += 1

            # Ensure any item omitted or errored falls back cleanly
            for chunk_item in chunk_items:
                qid = chunk_item["id"]
                if qid in handled_ids:
                    continue
                q_obj = q_by_id[qid]
                q_obj.answer = chunk_item.get("deterministic_hint") or "Missing Disclosure — no primary or secondary evidence found across indexed documents."
                q_obj.confidence = 0.72 if chunk_item.get("deterministic_hint") else 0.90
                q_obj.citations = [{"ref": e["ref"]} for e in chunk_item.get("evidences", [])[:1]] if chunk_item.get("deterministic_hint") else []
                q_obj.status = "auto_filled" if chunk_item.get("deterministic_hint") else "missing"
                if q_obj.status == "auto_filled":
                    mapped += 1
                else:
                    missing += 1

    db.commit()
    return {
        "output": {
            "total_questions": len(questions),
            "auto_filled": mapped,
            "missing_disclosures": missing,
        },
        "tools_used": ["hybrid_rag", "semantic_batch_mapper"],
        **_usage_dict(tokens_in, tokens_out, cost),
    }


async def run_compliance_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    findings = evaluate_compliance(db, workspace_id, clear_existing=True)
    counts = {"Compliant": 0, "Missing Disclosure": 0, "Non-Compliance": 0, "Not Applicable": 0}
    for f in findings:
        counts[f.finding_status] = counts.get(f.finding_status, 0) + 1
    return {
        "output": {"total_clauses": len(findings), "breakdown": counts},
        "tools_used": ["applicability_filter", "materiality_evaluator", "framework_rule_engine"],
        **_usage_dict(),
    }


async def run_verification_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    conflicts = detect_conflicts(db, workspace_id, clear_unresolved=True)
    conflict_keys = {c.metric_key for c in conflicts}
    # Flag any questionnaire items touching an unresolved conflict so system NEVER silently picks one
    flagged_questions = 0
    if conflict_keys:
        questions = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).all()
        for q in questions:
            p_low = q.prompt.lower()
            if any(k.replace("_", " ") in p_low or ("electricity" in p_low and "grid_electricity" in conflict_keys) for k in conflict_keys):
                if q.status != "approved":
                    q.status = "conflict"
                    flagged_questions += 1
        db.commit()

    return {
        "output": {
            "conflicts_detected": len(conflicts),
            "questions_escalated": flagged_questions,
            "conflict_types": [c.conflict_type for c in conflicts],
        },
        "tools_used": ["cross_source_comparator", "unit_period_boundary_validator"],
        **_usage_dict(),
    }


async def run_report_generation_agent(db: Session, workspace_id: str, state: dict[str, Any]) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    sources = db.query(Source).filter(Source.workspace_id == workspace_id).all()
    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    calcs = db.query(Calculation).filter(Calculation.workspace_id == workspace_id).all()
    findings = db.query(ComplianceFinding).filter(ComplianceFinding.workspace_id == workspace_id).all()
    conflicts = db.query(Conflict).filter(Conflict.workspace_id == workspace_id).all()
    questions = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).all()

    calc_summary = state.get("calculation", {})
    s1 = calc_summary.get("scope_1_tco2e", round(sum(c.result_value for c in calcs if c.scope == "Scope 1"), 2))
    s2_loc = calc_summary.get("scope_2_location_tco2e", round(sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "location"), 2))
    s2_mkt = calc_summary.get("scope_2_market_tco2e", round(sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "market"), 2))
    s3 = calc_summary.get("scope_3_tco2e", round(sum(c.result_value for c in calcs if c.scope == "Scope 3"), 2))
    intensity = calc_summary.get("emission_intensity_tco2e_per_crore", 0)

    src_list = ", ".join(s.title for s in sources) or "None"
    report_title = (
        f"ESG Sustainability Intelligence Report ({src_list})"
        if ws.company_name in ("My ESG Workspace", "ESG Document Workspace") and sources
        else f"{ws.company_name} — {ws.reporting_period} ESG Sustainability Intelligence Report"
    )
    comp_lines = "\n".join(f"- {f.clause} ({f.finding_status}): {f.rationale}" for f in findings[:8]) or "- None evaluated yet"
    conf_lines = "\n".join(f"- {c.metric_key} [{c.status}]: {c.description}" for c in conflicts[:5]) or "- No conflicts detected"

    report_md = (
        f"{report_title}\n\n"
        f"1. Executive Data & Source Coverage\n"
        f"- Uploaded Sources: {len(sources)} ({src_list})\n"
        f"- Normalized Metrics Extracted: {len(metrics)}\n\n"
        f"2. GHG Emissions Inventory (Deterministic Guardrail)\n"
        f"- Scope 1 (Direct): {s1:,.2f} tCO2e\n"
        f"- Scope 2 (Location-Based): {s2_loc:,.2f} tCO2e\n"
        f"- Scope 2 (Market-Based): {s2_mkt:,.2f} tCO2e\n"
        f"- Scope 3 (Value Chain): {s3:,.2f} tCO2e\n"
        f"- Intensity KPI: {intensity:,.4f} tCO2e / ₹ Cr\n\n"
        f"3. Questionnaire & Compliance Summary\n"
        f"- Total Questions: {len(questions)}\n"
        f"- Auto-Filled / Approved: {sum(1 for q in questions if q.status in ('auto_filled', 'approved'))}\n"
        f"- Compliance Clauses Evaluated: {len(findings)}\n"
        f"{comp_lines}\n\n"
        f"4. Conflict Escalations\n"
        f"{conf_lines}\n"
    )
    return {
        "output": {
            "report_markdown": report_md,
            "calculation_rows": len(calcs),
            "compliance_rows": len(findings),
            "conflict_rows": len(conflicts),
        },
        "tools_used": ["citation_linker", "audit_dossier_compiler"],
        **_usage_dict(),
    }


def register_all_12_agents() -> None:
    """Register all 12 required ESG agents with explicit I/O schemas and tools."""
    specs = [
        AgentSpec("orchestrator", "Orchestrator Agent", 1, "DAG Workflow & Checkpoint State Manager", ["state_checkpoint_manager"], {"workspace_id": "uuid", "objective": "string"}, {"dag_steps": "int"}, handler=run_orchestrator_agent),
        AgentSpec("planner", "Planner Agent", 2, "Objective & Disclosure Task Decomposer", ["gemini_planner", "structured_dag_planner"], {"objective": "string", "frameworks": "list"}, {"plan_steps": "list[str]"}, handler=run_planner_agent),
        AgentSpec("research", "Research Agent", 3, "Public Disclosure & Gap Strategy", ["disclosure_gap_analyzer"], {"company": "string", "period": "string"}, {"search_queries": "list[str]"}, handler=run_research_agent),
        AgentSpec("web_search", "Web Search Agent", 4, "Public ESG Report Discovery", ["tavily_or_duckduckgo_search"], {"search_queries": "list[str]"}, {"results": "list[dict]"}, handler=run_web_search_agent),
        AgentSpec("web_scraping", "Web Scraping Agent", 5, "JS/Pagination Scraper + robots.txt", ["playwright_scraper", "robotparser", "rate_limiter"], {"urls": "list[str]"}, {"scraped": "list[dict]"}, handler=run_web_scraping_agent),
        AgentSpec("document_extraction", "Document Extraction Agent", 6, "Universal PDF/OCR/Excel/Word Parser", ["pymupdf", "pdfplumber", "openpyxl_dual_pass", "python_docx", "rapidocr"], {"source_files": "list[path]"}, {"metrics_extracted": "int", "chunks_indexed": "int"}, handler=run_document_extraction_agent),
        AgentSpec("rag", "RAG Agent", 7, "Hybrid Semantic + Keyword Retrieval & Dedup", ["pgvector_cosine", "tsvector_bm25", "rrf_fusion", "sha256_dedup"], {"query": "string", "filters": "dict"}, {"unique_chunks": "int", "duplicates_suppressed": "int"}, handler=run_rag_agent),
        AgentSpec("calculation", "Calculation Agent", 8, "Deterministic Scope 1/2/3 & KPI Math", ["pint_unit_converter", "versioned_emission_factors", "deterministic_ghg_engine"], {"extracted_metrics": "list"}, {"scope_1_tco2e": "float", "scope_2_market_tco2e": "float"}, handler=run_calculation_agent),
        AgentSpec("esg_mapping", "ESG Mapping Agent", 9, "Semantic Mapping for 300-1,000 Questions", ["hybrid_rag", "semantic_batch_mapper"], {"questions": "list"}, {"auto_filled": "int", "missing_disclosures": "int"}, handler=run_esg_mapping_agent),
        AgentSpec("compliance", "Compliance Agent", 10, "Applicability & Materiality Framework Check", ["applicability_filter", "materiality_evaluator", "framework_rule_engine"], {"metrics": "list", "frameworks": "list"}, {"breakdown": "dict"}, handler=run_compliance_agent),
        AgentSpec("verification", "Verification Agent", 11, "Conflict Detection & Escalation Guardrail", ["cross_source_comparator", "unit_period_boundary_validator"], {"metrics": "list"}, {"conflicts_detected": "int"}, handler=run_verification_agent),
        AgentSpec("report_generation", "Report Generation Agent", 12, "Citation-Backed Audit Dossier Builder", ["citation_linker", "audit_dossier_compiler"], {"workspace_state": "dict"}, {"report_markdown": "string"}, handler=run_report_generation_agent),
    ]
    for s in specs:
        agent_registry.register(s)


register_all_12_agents()

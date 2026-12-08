import asyncio
import csv
import gc
import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.orchestrator import execute_workflow, stream_workflow_events
from app.agents.registry import agent_registry
from app.api.chat_service import (
    ensure_pending_sources_indexed,
    extract_and_index_source_now,
    handle_esg_chat,
)
from app.config import settings
from app.db.models import (
    AgentRun,
    Calculation,
    ChatMessage,
    ComplianceFinding,
    Conflict,
    EmissionFactor,
    EvidenceChunk,
    ExtractedMetric,
    QuestionnaireItem,
    Source,
    Workflow,
    Workspace,
)
from app.db.session import SessionLocal, get_db
from app.engines.calculation_engine import simulate_deterministic_formula
from app.engines.conflict_engine import resolve_conflict
from app.extraction.universal_parser import parse_questionnaire_upload
from app.llm.gemini_client import gemini_client
from app.rag.hybrid_rag import hybrid_search, index_source_chunks
from app.web.research_scraper import scrape_sustainability_site
from evaluation.ground_truth_dataset import create_sample_esg_bundle
from evaluation.run_benchmark import run_ground_truth_benchmark

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


class WorkspaceCreate(BaseModel):
    company_name: str
    reporting_period: str = "FY 2025-26"
    industry_sector: str = "Manufacturing"
    revenue_crore: float = 2300.0
    frameworks: list[str] = ["BRSR", "GRI", "IFRS S2", "ESRS"]


class ScrapeRequest(BaseModel):
    url: str
    max_pages: int = 2


class WorkflowRunRequest(BaseModel):
    objective: str = "Extract ESG metrics, auto-fill questionnaire, verify Scope 1/2/3 calculations, detect conflicts, and evaluate compliance."
    enable_web_research: bool = False
    target_urls: list[str] = []
    inject_failure_agent: str | None = None


class ConflictResolveRequest(BaseModel):
    action: str  # approve_a | approve_b | request_evidence
    note: str = ""
    reviewer: str = "Sustainability Lead"


class QuestionApproveRequest(BaseModel):
    answer: str | None = None
    reviewer: str = "ESG Lead"


class RagSearchRequest(BaseModel):
    query: str
    top_k: int = 8
    period: str | None = None
    facility: str | None = None
    evidence_tier: str | None = None
    exclude_duplicates: bool = True


class SimulateCalcRequest(BaseModel):
    activity_value: float
    unit: str
    factor_key: str
    version: str | None = None


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    ws_count = db.query(Workspace).count()
    return {
        "status": "ok",
        "gemini_configured": gemini_client.is_configured(),
        "registered_agents": len(agent_registry.ordered_agents()),
        "workspaces": ws_count,
        "db_dialect": db.bind.dialect.name if db.bind else "unknown",
    }


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(Workspace).order_by(Workspace.created_at.desc()).all()
    return [
        {
            "id": w.id,
            "company_name": w.company_name,
            "reporting_period": w.reporting_period,
            "industry_sector": w.industry_sector,
            "revenue_crore": w.revenue_crore,
            "frameworks": w.frameworks,
            "created_at": w.created_at.isoformat(),
        }
        for w in rows
    ]


@router.post("/workspaces")
def create_workspace(payload: WorkspaceCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = Workspace(
        company_name=payload.company_name,
        reporting_period=payload.reporting_period,
        industry_sector=payload.industry_sector,
        revenue_crore=payload.revenue_crore,
        frameworks=payload.frameworks,
    )
    db.add(ws)
    db.commit()
    db.refresh(ws)
    return {"id": ws.id, "company_name": ws.company_name, "reporting_period": ws.reporting_period}


@router.post("/workspaces/{workspace_id}/upload")
async def upload_file(
    workspace_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    evidence_tier: str = Form("primary"),
    is_questionnaire: bool = Form(False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    raw_bytes = await file.read()
    filename = file.filename or "uploaded_file"
    ext = Path(filename).suffix.lower()

    # Only treat .csv or explicitly flagged .xlsx files as questionnaires; never feed PDF/Word/images to CSV parser
    is_tabular_survey = ext == ".csv" or (is_questionnaire and ext in (".xlsx", ".xlsm"))
    if is_tabular_survey:
        try:
            parsed_qs = parse_questionnaire_upload(raw_bytes, filename)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not parse questionnaire file '{filename}': {exc}")
        if not parsed_qs:
            raise HTTPException(status_code=400, detail="No questionnaire rows detected in file.")
        for item in parsed_qs:
            db.add(
                QuestionnaireItem(
                    workspace_id=workspace_id,
                    question_code=item["question_code"],
                    framework=item["framework"],
                    category=item["category"],
                    prompt=item["prompt"],
                    status="pending",
                )
            )
        db.commit()
        wf = Workflow(
            workspace_id=workspace_id,
            objective=f"Map {len(parsed_qs)} imported questionnaire items from {filename}",
            status="queued",
            checkpoint_state={"enable_web_research": False, "target_urls": []},
        )
        db.add(wf)
        db.commit()
        db.refresh(wf)
        background_tasks.add_task(_run_workflow_bg, wf.id, False)
        return {"kind": "questionnaire", "filename": filename, "questions_imported": len(parsed_qs), "workflow_id": wf.id}

    dest_dir = Path(settings.UPLOAD_DIR) / workspace_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename
    dest_path.write_bytes(raw_bytes)
    del raw_bytes
    gc.collect()

    # Replace previous source with identical title in same workspace to avoid duplicate files
    existing_src = db.query(Source).filter(Source.workspace_id == workspace_id, Source.title == filename).first()
    if existing_src:
        db.delete(existing_src)
        db.commit()

    src = Source(
        workspace_id=workspace_id,
        title=filename,
        source_kind="pending_extraction",
        evidence_tier=evidence_tier,
        file_path=str(dest_path),
        status="uploaded",
    )
    db.add(src)
    db.commit()
    db.refresh(src)

    # Keep extraction synchronous so the uploaded source is ready for chat; run the longer agent pipeline after responding.
    stats = extract_and_index_source_now(db, ws, src)
    wf = Workflow(
        workspace_id=workspace_id,
        objective=f"Analyze uploaded ESG report {filename}",
        status="queued",
        checkpoint_state={"enable_web_research": False, "target_urls": []},
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    background_tasks.add_task(_run_workflow_bg, wf.id, False)
    return {
        "kind": "document",
        "source_id": src.id,
        "filename": filename,
        "status": src.status,
        "workflow_id": wf.id,
        **stats,
    }


@router.post("/workspaces/{workspace_id}/scrape")
async def scrape_url(
    workspace_id: str,
    payload: ScrapeRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    res = await scrape_sustainability_site(payload.url, max_pages=payload.max_pages)
    src = Source(
        workspace_id=workspace_id,
        title=res.title[:500] or payload.url,
        source_kind="web_page",
        evidence_tier="secondary",
        source_url=res.url,
        robots_allowed=res.robots_allowed,
        published_date=res.published_date,
        extraction_metadata={
            "used_playwright": res.used_playwright,
            "pages_visited": res.pages_visited,
            "retrieved_at": res.retrieved_at,
            "error": res.error,
        },
        status="indexed" if res.text_content else "blocked_or_empty",
    )
    db.add(src)
    db.commit()
    db.refresh(src)

    rag_stats = {"indexed": 0, "duplicates_detected": 0}
    if res.text_content:
        rag_stats = index_source_chunks(
            db=db,
            workspace_id=workspace_id,
            source_id=src.id,
            company=ws.company_name,
            raw_chunks=[{"content": res.text_content[:15000], "page_or_cell_ref": res.url, "period": ws.reporting_period}],
            evidence_tier="secondary",
            default_period=ws.reporting_period,
        )

    return {
        "source_id": src.id,
        "url": res.url,
        "robots_allowed": res.robots_allowed,
        "pages_visited": res.pages_visited,
        "used_playwright": res.used_playwright,
        "retrieved_at": res.retrieved_at,
        "rag_stats": rag_stats,
        "error": res.error,
    }


@router.get("/workspaces/{workspace_id}/sources")
def list_sources(workspace_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    sources = db.query(Source).filter(Source.workspace_id == workspace_id).order_by(Source.retrieved_at.desc()).all()
    out = []
    for s in sources:
        m_count = db.query(ExtractedMetric).filter(ExtractedMetric.source_id == s.id).count()
        c_count = db.query(EvidenceChunk).filter(EvidenceChunk.source_id == s.id).count()
        dup_count = db.query(EvidenceChunk).filter(
            EvidenceChunk.source_id == s.id, EvidenceChunk.is_duplicate == True  # noqa: E712
        ).count()
        out.append(
            {
                "id": s.id,
                "title": s.title,
                "source_kind": s.source_kind,
                "evidence_tier": s.evidence_tier,
                "source_url": s.source_url,
                "robots_allowed": s.robots_allowed,
                "retrieved_at": s.retrieved_at.isoformat(),
                "extraction_metadata": s.extraction_metadata,
                "metrics_count": m_count,
                "chunks_count": c_count,
                "duplicates_filtered": dup_count,
                "status": s.status,
            }
        )
    return out


@router.get("/workspaces/{workspace_id}/metrics")
def list_metrics(workspace_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    return [
        {
            "id": m.id,
            "metric_key": m.metric_key,
            "raw_label": m.raw_label,
            "value": m.value,
            "unit": m.unit,
            "normalized_value": m.normalized_value,
            "normalized_unit": m.normalized_unit,
            "reporting_year": m.reporting_year,
            "facility": m.facility,
            "boundary": m.boundary,
            "data_quality": m.data_quality,
            "page_or_cell_ref": m.page_or_cell_ref,
            "confidence": m.confidence,
        }
        for m in rows
    ]


@router.get("/workspaces/{workspace_id}/questionnaire")
def list_questionnaire(
    workspace_id: str,
    framework: str = "ALL",
    status: str = "ALL",
    search: str = "",
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id)
    if framework != "ALL":
        q = q.filter(QuestionnaireItem.framework == framework)
    if status != "ALL":
        q = q.filter(QuestionnaireItem.status == status)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(
            (QuestionnaireItem.prompt.ilike(like))
            | (QuestionnaireItem.question_code.ilike(like))
            | (QuestionnaireItem.answer.ilike(like))
        )

    total = q.count()
    items = q.order_by(QuestionnaireItem.question_code).offset(offset).limit(limit).all()

    all_items = db.query(QuestionnaireItem.status).filter(QuestionnaireItem.workspace_id == workspace_id).all()
    summary = {"total": len(all_items), "approved": 0, "auto_filled": 0, "conflict": 0, "missing": 0, "pending": 0}
    for (st,) in all_items:
        summary[st] = summary.get(st, 0) + 1

    return {
        "total": total,
        "summary": summary,
        "items": [
            {
                "id": it.id,
                "question_code": it.question_code,
                "framework": it.framework,
                "category": it.category,
                "prompt": it.prompt,
                "answer": it.answer,
                "confidence": it.confidence,
                "status": it.status,
                "citations": it.citations,
                "audit_lineage": it.audit_lineage,
                "approved_by": it.approved_by,
                "approved_at": it.approved_at.isoformat() if it.approved_at else None,
            }
            for it in items
        ],
    }


@router.post("/workspaces/{workspace_id}/questionnaire/{question_id}/approve")
def approve_question(
    workspace_id: str,
    question_id: str,
    payload: QuestionApproveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = (
        db.query(QuestionnaireItem)
        .filter(QuestionnaireItem.id == question_id, QuestionnaireItem.workspace_id == workspace_id)
        .first()
    )
    if not q:
        raise HTTPException(status_code=404, detail="Question item not found")
    if payload.answer is not None:
        q.answer = payload.answer
    q.status = "approved"
    q.approved_by = payload.reviewer
    q.approved_at = datetime.now(timezone.utc)
    lineage = dict(q.audit_lineage or {})
    lineage["approved_by"] = payload.reviewer
    lineage["approved_at"] = q.approved_at.isoformat()
    q.audit_lineage = lineage
    db.commit()
    return {"id": q.id, "status": q.status, "approved_by": q.approved_by}


@router.get("/workspaces/{workspace_id}/calculations")
def get_calculations(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    calcs = db.query(Calculation).filter(Calculation.workspace_id == workspace_id).all()

    s1 = sum(c.result_value for c in calcs if c.scope == "Scope 1")
    s2_loc = sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "location")
    s2_mkt = sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "market")
    s3 = sum(c.result_value for c in calcs if c.scope == "Scope 3")
    intensity = round((s1 + s2_mkt) / (ws.revenue_crore or 1.0), 4)

    return {
        "summary": {
            "scope_1_tco2e": round(s1, 2),
            "scope_2_location_tco2e": round(s2_loc, 2),
            "scope_2_market_tco2e": round(s2_mkt, 2),
            "scope_3_tco2e": round(s3, 2),
            "total_market_tco2e": round(s1 + s2_mkt + s3, 2),
            "emission_intensity_tco2e_per_crore": intensity,
        },
        "ledger": [
            {
                "id": c.id,
                "metric_name": c.metric_name,
                "scope": c.scope,
                "method": c.method,
                "facility": c.facility,
                "raw_input_summary": c.raw_input_summary,
                "normalized_activity_value": c.normalized_activity_value,
                "normalized_activity_unit": c.normalized_activity_unit,
                "factor_reference": c.factor_reference,
                "formula": c.formula,
                "result_value": c.result_value,
                "result_unit": c.result_unit,
                "citation_ref": c.citation_ref,
            }
            for c in calcs
        ],
    }


@router.post("/calculations/simulate")
def simulate_calc(payload: SimulateCalcRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    return simulate_deterministic_formula(
        payload.activity_value, payload.unit, payload.factor_key, payload.version, db
    )


@router.get("/emission-factors")
def list_emission_factors(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(EmissionFactor).order_by(EmissionFactor.scope, EmissionFactor.factor_key).all()
    return [
        {
            "id": f.id,
            "factor_key": f.factor_key,
            "scope": f.scope,
            "method": f.method,
            "factor_value": f.factor_value,
            "numerator_unit": f.numerator_unit,
            "denominator_unit": f.denominator_unit,
            "source_name": f.source_name,
            "version": f.version,
            "region": f.region,
        }
        for f in rows
    ]


@router.get("/workspaces/{workspace_id}/compliance")
def get_compliance(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.query(ComplianceFinding).filter(ComplianceFinding.workspace_id == workspace_id).all()
    counts = {"Compliant": 0, "Missing Disclosure": 0, "Non-Compliance": 0, "Not Applicable": 0}
    for r in rows:
        counts[r.finding_status] = counts.get(r.finding_status, 0) + 1
    return {
        "summary": counts,
        "findings": [
            {
                "id": r.id,
                "framework": r.framework,
                "clause": r.clause,
                "requirement": r.requirement,
                "applicable": r.applicable,
                "materiality": r.materiality,
                "finding_status": r.finding_status,
                "rationale": r.rationale,
                "evidence_ref": r.evidence_ref,
            }
            for r in rows
        ],
    }


@router.get("/workspaces/{workspace_id}/conflicts")
def list_conflicts(workspace_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.query(Conflict).filter(Conflict.workspace_id == workspace_id).order_by(Conflict.created_at.desc()).all()
    return [
        {
            "id": c.id,
            "metric_key": c.metric_key,
            "conflict_type": c.conflict_type,
            "description": c.description,
            "candidate_a": c.candidate_a,
            "candidate_b": c.candidate_b,
            "status": c.status,
            "resolution_note": c.resolution_note,
            "resolved_by": c.resolved_by,
        }
        for c in rows
    ]


@router.post("/conflicts/{conflict_id}/resolve")
def resolve_conflict_endpoint(
    conflict_id: str,
    payload: ConflictResolveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        c = resolve_conflict(db, conflict_id, payload.action, payload.note, payload.reviewer)
        return {"id": c.id, "status": c.status, "resolution_note": c.resolution_note, "resolved_by": c.resolved_by}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/workspaces/{workspace_id}/rag/search")
def rag_search(
    workspace_id: str,
    payload: RagSearchRequest,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    hits = hybrid_search(
        db=db,
        workspace_id=workspace_id,
        query=payload.query,
        top_k=payload.top_k,
        period=payload.period,
        facility=payload.facility,
        evidence_tier=payload.evidence_tier,
        exclude_duplicates=payload.exclude_duplicates,
    )
    return [
        {
            "chunk_id": h.chunk_id,
            "source_id": h.source_id,
            "source_title": h.source_title,
            "content": h.content,
            "evidence_tier": h.evidence_tier,
            "period": h.period,
            "facility": h.facility,
            "page_or_cell_ref": h.page_or_cell_ref,
            "semantic_score": h.semantic_score,
            "keyword_score": h.keyword_score,
            "rrf_score": h.rrf_score,
            "is_duplicate": h.is_duplicate,
        }
        for h in hits
    ]


@router.get("/agents/registry")
def get_agent_registry() -> list[dict[str, Any]]:
    return agent_registry.list_metadata()


async def _run_workflow_bg(workflow_id: str, resume: bool) -> None:
    with SessionLocal() as db:
        try:
            await execute_workflow(db, workflow_id, resume_from_checkpoint=resume)
        except Exception as exc:
            db.rollback()
            wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
            if wf:
                wf.status = "failed"
                wf.error_message = str(exc)
                db.commit()
            logger.exception("Workflow %s failed outside the orchestrator", workflow_id)


def _reindex_workspace_sources(workspace_id: str, workflow_id: str) -> None:
    with SessionLocal() as db:
        wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if not ws or not wf:
            raise ValueError(f"Workspace or workflow not found for reindex job {workflow_id}")

        wf.status = "running"
        db.commit()
        sources = (
            db.query(Source)
            .filter(Source.workspace_id == workspace_id, Source.file_path.isnot(None))
            .all()
        )
        for src in sources:
            db.query(EvidenceChunk).filter(EvidenceChunk.source_id == src.id).delete()
            db.query(ExtractedMetric).filter(ExtractedMetric.source_id == src.id).delete()
            src.status = "uploaded"
            db.commit()
            extract_and_index_source_now(db, ws, src)


async def _reindex_workspace_bg(workspace_id: str, workflow_id: str) -> None:
    try:
        await asyncio.to_thread(_reindex_workspace_sources, workspace_id, workflow_id)
        await _run_workflow_bg(workflow_id, False)
    except Exception as exc:
        with SessionLocal() as db:
            db.rollback()
            wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
            if wf:
                wf.status = "failed"
                wf.error_message = f"Reindex failed: {exc}"
                db.commit()
        logger.exception("Reindex workflow %s failed", workflow_id)


@router.post("/workspaces/{workspace_id}/workflows/run")
async def start_workflow(
    workspace_id: str,
    payload: WorkflowRunRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    wf = Workflow(
        workspace_id=workspace_id,
        objective=payload.objective,
        status="queued",
        inject_failure_agent=payload.inject_failure_agent,
        checkpoint_state={
            "objective": payload.objective,
            "enable_web_research": payload.enable_web_research,
            "target_urls": payload.target_urls,
        },
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)

    background_tasks.add_task(_run_workflow_bg, wf.id, False)
    return {"workflow_id": wf.id, "status": wf.status}


@router.post("/workflows/{workflow_id}/resume")
async def resume_workflow(
    workflow_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workspace workflow not found")
    background_tasks.add_task(_run_workflow_bg, wf.id, True)
    return {"workflow_id": wf.id, "status": "resuming", "checkpoint_step": wf.current_step}


@router.get("/workspaces/{workspace_id}/workflows")
def list_workflows(workspace_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    wfs = db.query(Workflow).filter(Workflow.workspace_id == workspace_id).order_by(Workflow.started_at.desc()).all()
    out = []
    for w in wfs:
        runs = db.query(AgentRun).filter(AgentRun.workflow_id == w.id).order_by(AgentRun.step_order, AgentRun.started_at).all()
        out.append(
            {
                "id": w.id,
                "objective": w.objective,
                "status": w.status,
                "current_step": w.current_step,
                "inject_failure_agent": w.inject_failure_agent,
                "total_tokens": w.total_tokens,
                "total_cost_usd": w.total_cost_usd,
                "error_message": w.error_message,
                "started_at": w.started_at.isoformat(),
                "completed_at": w.completed_at.isoformat() if w.completed_at else None,
                "agent_runs": [
                    {
                        "id": r.id,
                        "agent_name": r.agent_name,
                        "step_order": r.step_order,
                        "status": r.status,
                        "tools_used": r.tools_used,
                        "tokens_in": r.tokens_in,
                        "tokens_out": r.tokens_out,
                        "latency_ms": r.latency_ms,
                        "cost_usd": r.cost_usd,
                        "retries": r.retries,
                        "error_message": r.error_message,
                        "output_payload": r.output_payload,
                    }
                    for r in runs
                ],
            }
        )
    return out


@router.get("/workspaces/{workspace_id}/workflows/{workflow_id}/status")
def get_workflow_status(
    workspace_id: str,
    workflow_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    wf = (
        db.query(Workflow)
        .filter(Workflow.id == workflow_id, Workflow.workspace_id == workspace_id)
        .first()
    )
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return {
        "workflow_id": wf.id,
        "status": wf.status,
        "current_step": wf.current_step,
        "error_message": wf.error_message,
    }


@router.get("/workflows/{workflow_id}/stream")
async def stream_workflow(workflow_id: str):
    return StreamingResponse(stream_workflow_events(workflow_id), media_type="text/event-stream")


@router.get("/workspaces/{workspace_id}/report")
def get_report(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    wf = (
        db.query(Workflow)
        .filter(Workflow.workspace_id == workspace_id, Workflow.status == "completed")
        .order_by(Workflow.completed_at.desc())
        .first()
    )
    report_md = ""
    if wf and isinstance(wf.checkpoint_state, dict):
        report_md = wf.checkpoint_state.get("report_generation", {}).get("report_markdown", "")
    return {"workspace_id": workspace_id, "report_markdown": report_md}


@router.get("/workspaces/{workspace_id}/export/csv")
def export_questionnaire_csv(workspace_id: str, db: Session = Depends(get_db)):
    items = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).order_by(QuestionnaireItem.question_code).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Question Code", "Framework", "Category", "Prompt", "Answer", "Confidence", "Status", "Citations", "Approved By"])
    for it in items:
        writer.writerow([
            it.question_code,
            it.framework,
            it.category,
            it.prompt,
            it.answer or "",
            it.confidence,
            it.status,
            json.dumps(it.citations),
            it.approved_by or "",
        ])
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=esg_questionnaire_export.csv"},
    )


@router.post("/workspaces/{workspace_id}/seed-sample-bundle")
def seed_sample_bundle(
    workspace_id: str,
    question_count: int = 300,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    target_dir = Path(settings.UPLOAD_DIR) / workspace_id / "sample_esg_bundle"
    bundle = create_sample_esg_bundle(target_dir, question_count=question_count)
    added_sources = 0
    for f_str in bundle["files"]:
        if f_str == bundle["questionnaire_path"]:
            continue
        p = Path(f_str)
        exists = db.query(Source).filter(Source.workspace_id == workspace_id, Source.title == p.name).first()
        if not exists:
            db.add(
                Source(
                    workspace_id=workspace_id,
                    title=p.name,
                    source_kind="pending_extraction",
                    evidence_tier="primary",
                    file_path=str(p),
                    status="uploaded",
                )
            )
            added_sources += 1

    added_questions = 0
    if db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).count() == 0:
        parsed_qs = parse_questionnaire_upload(
            Path(bundle["questionnaire_path"]).read_bytes(),
            Path(bundle["questionnaire_path"]).name,
        )
        for item in parsed_qs:
            db.add(
                QuestionnaireItem(
                    workspace_id=workspace_id,
                    question_code=item["question_code"],
                    framework=item["framework"],
                    category=item["category"],
                    prompt=item["prompt"],
                    status="pending",
                )
            )
            added_questions += 1

    db.commit()
    return {
        "workspace_id": workspace_id,
        "added_sources": added_sources,
        "added_questions": added_questions,
    }


@router.post("/workspaces/{workspace_id}/benchmark")
async def run_benchmark_endpoint(
    workspace_id: str,
    question_count: int = 300,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return await run_ground_truth_benchmark(db, workspace_id=workspace_id, question_count=question_count)


class ChatRequest(BaseModel):
    message: str


@router.get("/workspaces/{workspace_id}/chat")
def get_chat_history(workspace_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.workspace_id == workspace_id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "citations": m.citations,
            "agents_used": m.agents_used,
            "cards": m.cards,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


@router.post("/workspaces/{workspace_id}/chat")
async def post_chat_message(
    workspace_id: str,
    payload: ChatRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    try:
        return await handle_esg_chat(db, workspace_id, payload.message.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/workspaces/{workspace_id}/chat")
def clear_chat_history(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    db.query(ChatMessage).filter(ChatMessage.workspace_id == workspace_id).delete()
    db.commit()
    return {"status": "cleared"}


@router.post("/workspaces/{workspace_id}/extract-pending")
def extract_pending_endpoint(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, int]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    count = ensure_pending_sources_indexed(db, ws)
    return {"indexed_count": count}


@router.post("/workspaces/{workspace_id}/reindex")
def reindex_workspace_sources(
    workspace_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Re-parse & re-chunk all uploaded file sources cleanly and run the 12-agent workflow."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    wf = Workflow(
        workspace_id=workspace_id,
        objective="Re-index uploaded ESG sources and refresh all 12 agent outputs",
        status="queued",
        checkpoint_state={"enable_web_research": False, "target_urls": []},
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    background_tasks.add_task(_reindex_workspace_bg, workspace_id, wf.id)
    return {"workflow_id": wf.id, "status": wf.status}


STANDARD_FRAMEWORK_QUESTIONS = [
    ("BRSR-P6-E1", "BRSR", "Emissions", "What are the total Scope 1 direct GHG emissions (in tCO2e)?"),
    ("BRSR-P6-E2", "BRSR", "Emissions", "What are the total Scope 2 indirect GHG emissions (in tCO2e)?"),
    ("GRI-305-3", "GRI", "Emissions", "What are the total Scope 3 value chain GHG emissions (in tCO2e)?"),
    ("ESRS-E1-5", "ESRS", "Energy", "What percentage or share of electricity comes from renewable sources?"),
    ("BRSR-P6-W1", "BRSR", "Water", "What is the wastewater recycling percentage and water stewardship capacity?"),
    ("BRSR-P6-W2", "BRSR", "Water", "What is the rainwater collection capacity or per-capita water demand?"),
    ("GRI-306-3", "GRI", "Waste", "What percentage of operational waste is diverted from landfills or recycled?"),
    ("BRSR-P3-8", "BRSR", "Diversity", "What is the representation of women in the workforce and leadership?"),
    ("BRSR-P3-11", "BRSR", "Safety", "What is the Lost Time Injury Frequency Rate (LTIFR) or workplace safety certification?"),
    ("IFRS-S2-1", "IFRS S2", "Climate Targets", "What are the company's climate-positive or net-zero emission reduction targets?"),
    ("BRSR-G1", "BRSR", "Governance", "How does the Board or ESG Committee oversee sustainability governance?"),
    ("GRI-2-23", "GRI", "Assurance", "Which external assurance provider or ISO standard verifies sustainability disclosures?"),
]


@router.post("/workspaces/{workspace_id}/load-standard-questions")
def load_standard_questions(
    workspace_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Load empty standard BRSR/GRI/IFRS S2/ESRS framework prompts and map them from uploaded documents."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    existing_codes = {
        c for (c,) in db.query(QuestionnaireItem.question_code).filter(QuestionnaireItem.workspace_id == workspace_id).all()
    }
    added = 0
    for code, fw, cat, prompt in STANDARD_FRAMEWORK_QUESTIONS:
        if code not in existing_codes:
            db.add(
                QuestionnaireItem(
                    workspace_id=workspace_id,
                    question_code=code,
                    framework=fw,
                    category=cat,
                    prompt=prompt,
                    status="pending",
                )
            )
            added += 1
    db.commit()

    wf = Workflow(
        workspace_id=workspace_id,
        objective="Auto-fill standard BRSR/GRI/IFRS S2/ESRS disclosure checklist from uploaded ESG reports",
        status="queued",
        checkpoint_state={"enable_web_research": False, "target_urls": []},
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    background_tasks.add_task(_run_workflow_bg, wf.id, False)
    return {"questions_added": added, "workflow_id": wf.id}


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    db.delete(ws)
    db.commit()
    return {"status": "deleted"}


@router.delete("/workspaces/{workspace_id}/sources/{source_id}")
def delete_source(workspace_id: str, source_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    src = db.query(Source).filter(Source.id == source_id, Source.workspace_id == workspace_id).first()
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    db.delete(src)
    db.commit()
    from app.engines.calculation_engine import run_deterministic_calculations
    from app.engines.compliance_engine import evaluate_compliance
    from app.engines.conflict_engine import detect_conflicts

    run_deterministic_calculations(db, workspace_id, clear_existing=True)
    detect_conflicts(db, workspace_id, clear_unresolved=True)
    evaluate_compliance(db, workspace_id, clear_existing=True)
    return {"status": "deleted"}


@router.post("/workspaces/{workspace_id}/reset")
def reset_workspace_data(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    """Clear all sources, metrics, calculations, questions, conflicts, compliance, workflows & chat for a clean manual start."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    db.query(ChatMessage).filter(ChatMessage.workspace_id == workspace_id).delete()
    db.query(AgentRun).filter(AgentRun.workflow_id.in_(db.query(Workflow.id).filter(Workflow.workspace_id == workspace_id))).delete(synchronize_session=False)
    db.query(Workflow).filter(Workflow.workspace_id == workspace_id).delete()
    db.query(Conflict).filter(Conflict.workspace_id == workspace_id).delete()
    db.query(ComplianceFinding).filter(ComplianceFinding.workspace_id == workspace_id).delete()
    db.query(Calculation).filter(Calculation.workspace_id == workspace_id).delete()
    db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).delete()
    db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).delete()
    db.query(EvidenceChunk).filter(EvidenceChunk.workspace_id == workspace_id).delete()
    db.query(Source).filter(Source.workspace_id == workspace_id).delete()
    db.commit()
    return {"status": "reset_complete"}


@router.post("/benchmark/sandbox")
def run_isolated_benchmark(
    background_tasks: BackgroundTasks,
    question_count: int = 300,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run the ground-truth benchmark inside an isolated sandbox workspace so user workspaces stay clean."""
    sandbox = db.query(Workspace).filter(Workspace.company_name == "Benchmark Sandbox").first()
    if sandbox:
        running_workflow = (
            db.query(Workflow)
            .filter(
                Workflow.workspace_id == sandbox.id,
                Workflow.status.in_(("queued", "running")),
            )
            .first()
        )
        if running_workflow:
            raise HTTPException(status_code=409, detail="A sandbox benchmark is already running")
        db.delete(sandbox)
        db.commit()
    sandbox = Workspace(
        company_name="Benchmark Sandbox",
        reporting_period="FY 2025-26",
        industry_sector="Manufacturing",
        revenue_crore=2300.0,
    )
    db.add(sandbox)
    db.commit()
    db.refresh(sandbox)
    wf = Workflow(
        workspace_id=sandbox.id,
        objective=f"Benchmark evaluation on {question_count} ESG questions and multi-format primary documents.",
        status="queued",
        checkpoint_state={"enable_web_research": False, "target_urls": []},
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    background_tasks.add_task(_run_sandbox_benchmark_bg, sandbox.id, wf.id, question_count)
    return {"workspace_id": sandbox.id, "workflow_id": wf.id, "status": wf.status}


async def _run_sandbox_benchmark_bg(workspace_id: str, workflow_id: str, question_count: int) -> None:
    with SessionLocal() as db:
        try:
            await run_ground_truth_benchmark(
                db,
                workspace_id=workspace_id,
                question_count=question_count,
                workflow_id=workflow_id,
            )
        except Exception as exc:
            db.rollback()
            wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
            if wf:
                wf.status = "failed"
                wf.error_message = f"Benchmark failed: {exc}"
                db.commit()
            logger.exception("Sandbox benchmark workflow %s failed", workflow_id)


@router.get("/benchmark/sandbox/{workflow_id}")
def get_sandbox_benchmark(workflow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Benchmark workflow not found")
    sandbox = db.query(Workspace).filter(Workspace.id == wf.workspace_id).first()
    if not sandbox or sandbox.company_name != "Benchmark Sandbox":
        raise HTTPException(status_code=404, detail="Benchmark workflow not found")
    state = wf.checkpoint_state if isinstance(wf.checkpoint_state, dict) else {}
    return {
        "workflow_id": wf.id,
        "status": wf.status,
        "error_message": wf.error_message,
        "result": state.get("benchmark_result"),
    }

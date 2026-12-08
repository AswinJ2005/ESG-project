import json
import math
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agents.orchestrator import execute_workflow
from app.db.models import (
    Calculation,
    ChatMessage,
    ComplianceFinding,
    Conflict,
    EvidenceChunk,
    ExtractedMetric,
    QuestionnaireItem,
    Source,
    Workflow,
    Workspace,
)
from app.engines.calculation_engine import run_deterministic_calculations
from app.engines.compliance_engine import evaluate_compliance
from app.engines.conflict_engine import detect_conflicts
from app.extraction.universal_parser import parse_any_document
from app.llm.gemini_client import gemini_client
from app.rag.hybrid_rag import RankedEvidence, _extract_query_terms, hybrid_search, index_source_chunks


def extract_and_index_source_now(db: Session, workspace: Workspace, src: Source) -> dict[str, int]:
    """Immediately extract metrics & index Hybrid RAG chunks for an uploaded document."""
    if not src.file_path:
        return {"metrics": 0, "chunks": 0, "duplicates": 0}
    fp = Path(src.file_path)
    if not fp.exists():
        return {"metrics": 0, "chunks": 0, "duplicates": 0}

    existing_chunks = db.query(EvidenceChunk).filter(EvidenceChunk.source_id == src.id).count()
    if existing_chunks > 0:
        m_cnt = db.query(ExtractedMetric).filter(ExtractedMetric.source_id == src.id).count()
        return {"metrics": m_cnt, "chunks": existing_chunks, "duplicates": 0}

    parsed = parse_any_document(fp)
    src.source_kind = parsed.source_kind
    src.content_hash = parsed.content_hash
    src.extraction_metadata = parsed.extraction_metadata
    src.status = "indexed"

    m_cnt = 0
    for rec in parsed.metrics:
        db.add(
            ExtractedMetric(
                workspace_id=workspace.id,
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
        m_cnt += 1
    db.commit()

    rag_stats = index_source_chunks(
        db=db,
        workspace_id=workspace.id,
        source_id=src.id,
        company=workspace.company_name,
        raw_chunks=[
            {
                "content": c.content,
                "page_or_cell_ref": c.page_or_cell_ref,
                "period": c.period or workspace.reporting_period,
                "facility": c.facility,
            }
            for c in parsed.chunks
        ],
        evidence_tier=src.evidence_tier,
        default_period=workspace.reporting_period,
    )
    return {
        "metrics": m_cnt,
        "chunks": rag_stats["indexed"],
        "duplicates": rag_stats["duplicates_detected"],
    }


def ensure_pending_sources_indexed(db: Session, workspace: Workspace) -> int:
    """Index any uploaded documents still in pending_extraction status."""
    pending = (
        db.query(Source)
        .filter(Source.workspace_id == workspace.id, Source.status == "uploaded")
        .all()
    )
    count = 0
    for src in pending:
        extract_and_index_source_now(db, workspace, src)
        count += 1
    if count > 0:
        run_deterministic_calculations(db, workspace.id, clear_existing=True)
        detect_conflicts(db, workspace.id, clear_unresolved=True)
        evaluate_compliance(db, workspace.id, clear_existing=True)
    return count


_PDF_NOISE_LINES = (
    "external document",
    "overview",
    "from the cfo",
    "flagship initiatives",
    "corporate governance",
    "approach to reporting",
)

_TYPO_MAP = {
    "hightest": "highest",
    "heighest": "highest",
    "higehst": "highest",
    "emisson": "emission",
    "emissons": "emissions",
    "emisions": "emissions",
    "electricty": "electricity",
    "electicity": "electricity",
    "renwable": "renewable",
    "renewble": "renewable",
    "slary": "salary",
    "salry": "salary",
    "sallary": "salary",
    "remunaration": "remuneration",
    "compenstaion": "compensation",
    "manger": "manager",
    "managment": "management",
    "enviroment": "environment",
    "sustainabilty": "sustainability",
    "recylced": "recycled",
    "wastwater": "wastewater",
    "watr": "water",
    "employe": "employee",
    "revinue": "revenue",
    "comapny": "company",
    "compny": "company",
}

_CHAT_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "could",
    "did", "do", "does", "for", "from", "get", "give", "had", "has", "have",
    "her", "here", "him", "his", "how", "i", "in", "into", "is", "it", "its",
    "last", "list", "many", "me", "more", "most", "much", "my", "name", "no",
    "not", "of", "on", "or", "our", "out", "past", "please", "report", "show",
    "should", "some", "tell", "than", "that", "the", "their", "them", "there",
    "these", "they", "this", "those", "to", "us", "was", "we", "were", "what",
    "when", "where", "which", "who", "whom", "whose", "why", "will", "with",
    "would", "year", "years", "you", "your", "company", "organization", "firm",
    "document", "documents", "file", "files", "pdf", "data", "figure", "figures",
    "number", "numbers", "value", "values", "exact", "based", "uploaded", "upload",
    "about", "highest", "lowest", "maximum", "minimum", "max", "min", "top", "total",
}

_SYNONYM_GROUPS: list[tuple[set[str], list[str]]] = [
    (
        {"salary", "pay", "remuneration", "compensation", "wage", "wages", "ctc", "package", "ceo", "cfo", "executive", "director", "kmp"},
        ["remuneration", "compensation", "salary", "fixed", "equity", "ceo", "cfo", "executive", "director"],
    ),
    (
        {"water", "rainwater", "wastewater", "effluent", "freshwater", "consumption", "withdrawal", "zld", "liters", "litres"},
        ["water", "wastewater", "rainwater", "withdrawal", "recycled", "liters", "kl"],
    ),
    (
        {"electricity", "energy", "renewable", "solar", "wind", "power", "kwh", "mwh", "gwh", "re100"},
        ["electricity", "renewable", "solar", "wind", "energy", "mwh", "re100"],
    ),
    (
        {"emission", "emissions", "ghg", "scope", "carbon", "co2", "tco2e", "footprint", "decarbonization"},
        ["scope", "emissions", "tco2e", "ghg", "carbon"],
    ),
    (
        {"waste", "landfill", "landfills", "hazardous", "diverted", "recycle", "recycled"},
        ["waste", "diverted", "landfills", "recycled", "hazardous"],
    ),
    (
        {"women", "female", "gender", "diversity", "inclusion", "workforce", "attrition", "employee", "employees"},
        ["women", "workforce", "gender", "diversity", "employees"],
    ),
    (
        {"safety", "ltifr", "injury", "fatality", "accidents", "osha", "health"},
        ["ltifr", "safety", "injury", "fatality", "workplace"],
    ),
    (
        {"board", "governance", "committee", "chairperson", "chair", "assurance", "auditor", "audit", "deloitte", "iso"},
        ["board", "committee", "governance", "chairperson", "assurance", "iso"],
    ),
    (
        {"target", "targets", "netzero", "sbti", "neutral", "2030", "ambition", "goal", "goals"},
        ["target", "targets", "sbti", "neutral", "2030", "reduction"],
    ),
]


def _normalize_query(question: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9%.-]+", question)
    fixed = [_TYPO_MAP.get(t.lower(), t) for t in tokens]
    return " ".join(fixed)


def _topical_keywords(question: str) -> tuple[list[str], list[str]]:
    """Return (raw_topical_words, expanded_synonym_words) cleanly excluding filler/pronouns."""
    norm = _normalize_query(question).lower()
    raw_words = re.findall(r"[a-z0-9]{2,}", norm)
    raw_topics = [w for w in raw_words if w not in _CHAT_STOPWORDS]
    expanded: list[str] = list(raw_topics)
    raw_set = set(raw_topics)
    for triggers, aliases in _SYNONYM_GROUPS:
        if raw_set & triggers:
            for al in aliases:
                if al not in expanded:
                    expanded.append(al)
    return raw_topics, expanded


def _expand_query_for_rag(question: str) -> str:
    raw_topics, expanded = _topical_keywords(question)
    norm = _normalize_query(question)
    extras = [w for w in expanded if w not in set(raw_topics)]
    return f"{norm} {' '.join(extras[:8])}".strip()


def _clean_pdf_text(raw: str) -> str:
    """Join wrapped PDF lines into clean sentences and remove boilerplate header/footer noise."""
    cleaned_lines: list[str] = []
    for line in raw.splitlines():
        s = re.sub(r"\s+", " ", line).strip()
        if not s or s == "•":
            continue
        low = s.lower()
        if any(noise in low for noise in _PDF_NOISE_LINES) and len(s) < 65:
            continue
        if re.match(r"^[\w\s&.,-]{2,50}(?:esg|sustainability)\s+report\s+\d{4}(?:-\d{2,4})?(?:\s*\|\s*\d+)?$", low):
            continue
        cleaned_lines.append(s)
    joined = " ".join(cleaned_lines)
    # Fix hyphenated line-wraps like "com- munities" -> "communities"
    joined = re.sub(r"(\w)-\s+(\w)", r"\1\2", joined)
    return re.sub(r"\s+", " ", joined).strip()


_NICE_METRIC_LABELS = {
    "scope_1_emissions": "Scope 1 Direct GHG Emissions",
    "scope_2_location_emissions": "Scope 2 Location-Based GHG",
    "scope_2_market_emissions": "Scope 2 Market-Based GHG",
    "scope_2_emissions": "Scope 2 Indirect GHG Emissions",
    "scope_3_emissions": "Scope 3 Value Chain GHG",
    "grid_electricity": "Grid Electricity Consumption",
    "renewable_electricity": "Renewable Electricity",
    "renewable_electricity_share": "Renewable Electricity Share",
    "diesel_combustion": "Diesel Consumption",
    "natural_gas": "Natural Gas Consumption",
    "water_withdrawal": "Water Withdrawal / Demand",
    "water_recycled": "Water / Wastewater Recycled",
    "waste_diverted": "Waste Diverted from Landfills",
    "waste_generated": "Waste Generated",
    "ltifr": "Lost Time Injury Frequency Rate (LTIFR)",
    "women_workforce": "Women in Workforce",
    "training_hours": "Training / Volunteering Hours",
    "business_air_travel": "Business Air Travel",
    "road_freight_hdv": "Road Freight Logistics",
    "emissions_reduction_target": "Emissions Reduction Target",
}


def _clean_metric_name(m: ExtractedMetric) -> str:
    if m.metric_key in _NICE_METRIC_LABELS:
        return _NICE_METRIC_LABELS[m.metric_key]
    label = m.raw_label.strip()
    if len(label) > 58:
        label = label[:55].rsplit(" ", 1)[0] + "..."
    return label or m.metric_key.replace("_", " ").title()


def _build_exact_data_tables(
    metrics: list[ExtractedMetric],
    calcs: list[Calculation],
    s1: float,
    s2_mkt: float,
    s2_loc: float,
    s3: float,
    intensity: float,
) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    if (s1 + s2_mkt + s2_loc + s3) > 0 or calcs:
        ghg_rows = [
            ["Scope 1 (Direct)", f"{s1:,.2f} tCO2e", "Direct Emissions", calcs[0].citation_ref if calcs else "Verified Ledger"],
            ["Scope 2 (Market-Based)", f"{s2_mkt:,.2f} tCO2e", "Purchased Electricity", next((c.citation_ref for c in calcs if c.scope == "Scope 2" and c.method == "market"), "Verified Ledger")],
            ["Scope 2 (Location-Based)", f"{s2_loc:,.2f} tCO2e", "Grid Factor Method", next((c.citation_ref for c in calcs if c.scope == "Scope 2" and c.method == "location"), "Not Disclosed")],
            ["Scope 3 (Value Chain)", f"{s3:,.2f} tCO2e", "Indirect Value Chain", next((c.citation_ref for c in calcs if c.scope == "Scope 3"), "Verified Ledger")],
            ["Total GHG (Market Basis)", f"{s1 + s2_mkt + s3:,.2f} tCO2e", f"Intensity: {intensity:,.4f} tCO2e / ₹ Cr", "Calculated Total"],
        ]
        tables.append(
            {
                "title": "GHG Emissions Inventory Table (Exact Audited Figures)",
                "columns": ["Emission Scope", "Quantity (tCO2e)", "Methodology / KPI", "Source Ref"],
                "rows": ghg_rows,
            }
        )

    # Order canonical known ESG KPIs first, then remaining clean extracted metrics
    priority_keys = list(_NICE_METRIC_LABELS.keys())
    sorted_metrics = sorted(
        metrics,
        key=lambda m: (
            0 if m.metric_key in _NICE_METRIC_LABELS else 1,
            priority_keys.index(m.metric_key) if m.metric_key in _NICE_METRIC_LABELS else 999,
            -m.confidence,
        ),
    )
    seen: set[tuple[str, float, str]] = set()
    rows: list[list[str]] = []
    for m in sorted_metrics:
        sig = (m.metric_key, round(m.value, 4), m.unit.lower())
        if sig in seen:
            continue
        seen.add(sig)
        val_str = f"{m.value:,.2f} {m.unit}" if abs(m.value) >= 10 and not float(m.value).is_integer() else f"{m.value:g} {m.unit}"
        norm_str = f"{m.normalized_value:,.2f} {m.normalized_unit}" if not float(m.normalized_value).is_integer() else f"{m.normalized_value:g} {m.normalized_unit}"
        rows.append([
            _clean_metric_name(m),
            val_str,
            norm_str,
            f"{m.reporting_year} · {m.facility}",
            m.page_or_cell_ref or "Uploaded File",
        ])
        if len(rows) >= 16:
            break

    if rows:
        tables.append(
            {
                "title": f"Exact Extracted ESG Data Table ({len(rows)} Key Metrics)",
                "columns": ["ESG Metric / Indicator", "Exact Value", "Normalized", "Period / Scope", "Source Page"],
                "rows": rows,
            }
        )
    return tables


def _build_suggested_questions(metrics: list[ExtractedMetric], calcs: list[Calculation], findings: list[ComplianceFinding]) -> list[str]:
    keys = {m.metric_key for m in metrics}
    suggestions: list[str] = []
    if calcs or keys & {"scope_1_emissions", "scope_2_emissions", "scope_2_market_emissions", "scope_3_emissions"}:
        suggestions.append("What are the Scope 1, 2 & 3 GHG emissions and intensity figures?")
    if keys & {"renewable_electricity_share", "renewable_electricity", "grid_electricity"}:
        suggestions.append("What percentage of electricity comes from renewable sources?")
    if keys & {"water_recycled", "water_withdrawal"}:
        suggestions.append("What are the water recycling, rainwater harvesting, and consumption metrics?")
    if keys & {"waste_diverted", "waste_generated"}:
        suggestions.append("What percentage of waste is diverted from landfills?")
    if keys & {"women_workforce", "training_hours"}:
        suggestions.append("What is the workforce diversity and women representation?")
    suggestions.append("Check BRSR, GRI & ESRS compliance gaps and missing disclosures")
    suggestions.append("Who leads the ESG Committee and Board sustainability governance?")
    return suggestions[:6]


def _build_extractive_answer(
    question: str,
    hits: list[RankedEvidence],
    metrics: list[ExtractedMetric],
    sources: list[Source],
    ws: Workspace,
) -> tuple[str, list[dict[str, Any]]]:
    """
    Build a precise, complete-sentence extractive QA answer from retrieved RAG chunks
    and normalized metrics using topical filtering, typo tolerance, and word-boundary matching.
    """
    norm_q = _normalize_query(question)
    raw_topics, expanded_topics = _topical_keywords(question)
    low_q = norm_q.lower()
    wants_numbers = any(
        w in low_q
        for w in ["total", "how much", "how many", "used", "consumption", "percentage", "amount", "figure", "number", "highest", "salary", "pay", "remuneration", "fy26", "fy25"]
    )
    wants_highest = any(w in low_q for w in ["highest", "max", "maximum", "largest", "top", "most", "ceo"])

    candidates: list[tuple[float, str, RankedEvidence]] = []
    seen_sents: set[str] = set()

    for h in hits:
        clean = _clean_pdf_text(h.content)
        # Protect initials (e.g. "A.G.S. Manikantha") and common abbreviations before sentence splitting
        protected = re.sub(r"\b([A-Z])\.(?=[A-Z]\.|\s+[A-Z])", r"\1<DOT>", clean)
        protected = re.sub(r"\b(sq|ft|approx|vs|no|dr|mr|ms|rs|e\.g|i\.e)\.\s+", r"\1<DOT> ", protected, flags=re.IGNORECASE)
        sentences = [s.replace("<DOT>", ".") for s in re.split(r"(?<=[.!?])\s+", protected)]
        for sent in sentences:
            sent_s = sent.strip(" •-")
            if len(sent_s) < 25 or len(sent_s) > 440:
                continue
            key = sent_s.lower()[:90]
            if key in seen_sents:
                continue
            seen_sents.add(key)

            s_low = sent_s.lower()
            raw_hits = sum(1 for t in raw_topics if re.search(rf"\b{re.escape(t)}\b", s_low))
            exp_hits = sum(1 for t in expanded_topics if t not in set(raw_topics) and re.search(rf"\b{re.escape(t)}\b", s_low))
            if raw_hits == 0 and exp_hits == 0:
                continue

            has_num = bool(re.search(r"\d", sent_s))
            has_unit = bool(
                re.search(
                    r"\b(kl|mld|liters?|litres?|million|mn|bn|billion|lakh|crore|mwh|kwh|gwh|tco2e|%|tonnes?|hours|stps|times|usd|inr)\b|₹",
                    s_low,
                )
            )
            score = raw_hits * 4.5 + exp_hits * 2.2
            score += 2.5 if (wants_numbers and has_num) else (0.8 if has_num else 0.0)
            score += 2.0 if has_unit else 0.0

            if wants_highest:
                if any(role in s_low for role in ("chief executive officer", "ceo", "managing director", "chairperson")):
                    score += 4.5
                elif any(role in s_low for role in ("chief financial officer", "cfo")):
                    score += 2.0
                # Slightly reward larger numeric multiples / figures when comparing executives
                nums = [float(x.replace(",", "")) for x in re.findall(r"\b\d+(?:\.\d+)?(?=\s*(?:times|%|crore|million|tco2e))", s_low)]
                if nums:
                    score += min(3.5, math.log10(max(nums) + 1.0) * 2.0)

            # Penalize generic boilerplate intro or unrelated policy definitions
            if any(g in s_low for g in ["recognizes that", "is a strategic esg priority", "is inseparable from", "whistleblower policy", "vigil mechanism"]):
                score -= 4.0

            if score >= 3.5:
                candidates.append((score, sent_s, h))

    candidates.sort(key=lambda x: x[0], reverse=True)
    top_facts = candidates[:5]

    # Strict word-boundary matching on structured metrics using true topical words only
    matched_metrics: list[ExtractedMetric] = []
    match_terms = [t for t in expanded_topics if len(t) >= 3]
    if match_terms:
        for m in metrics:
            m_key_words = m.metric_key.replace("_", " ").lower()
            m_text = f"{m_key_words} {m.raw_label}".lower()
            hit_cnt = sum(1 for t in match_terms if re.search(rf"\b{re.escape(t)}\b", m_text))
            if hit_cnt >= 1:
                matched_metrics.append(m)

    if not top_facts and not matched_metrics:
        if not sources:
            return (
                "No ESG document has been uploaded to this workspace yet. "
                "Please attach an ESG PDF, Excel, or Word document to ask questions about it.",
                [],
            )
        return (
            f"I searched across {', '.join(s.title for s in sources[:2])}, "
            "but could not find specific disclosures answering that exact question in the uploaded file. "
            "Try asking about Scope 1/2/3 GHG emissions, renewable electricity, water recycling, waste diversion, executive remuneration disclosures, or workforce diversity.",
            [],
        )

    lines: list[str] = []
    cards: list[dict[str, Any]] = []

    if top_facts:
        _, best_sent, best_hit = top_facts[0]
        # When user asks for highest salary/compensation & report references employment agreement, note it transparently
        if any(w in low_q for w in ["salary", "remuneration", "compensation", "pay"]):
            agreement_note = next(
                (
                    sent_s
                    for h in hits
                    for sent_s in re.split(r"(?<=[.!?])\s+", _clean_pdf_text(h.content))
                    if "employment agreement" in sent_s.lower() or "compensation are provided" in sent_s.lower()
                ),
                None,
            )
            if agreement_note and agreement_note not in best_sent:
                lines.append(f"Based on {best_hit.source_title} ({best_hit.page_or_cell_ref}):")
                lines.append(f"{agreement_note.strip()} Disclosed executive figures in this report:")
                lines.append(f"- {best_sent} [{best_hit.page_or_cell_ref or best_hit.source_title}]")
            else:
                lines.append(f"Based on {best_hit.source_title} ({best_hit.page_or_cell_ref}):")
                lines.append(best_sent)
        else:
            lines.append(f"Based on {best_hit.source_title} ({best_hit.page_or_cell_ref}):")
            lines.append(best_sent)

        if len(top_facts) > 1:
            lines.append("")
            lines.append("Related disclosures from your uploaded report:")
            for _, sent_s, h in top_facts[1:]:
                lines.append(f"- {sent_s} [{h.page_or_cell_ref or h.source_title}]")

    if matched_metrics:
        seen_m: set[tuple[str, float, str]] = set()
        rows: list[list[str]] = []
        for m in matched_metrics:
            sig = (m.metric_key, m.value, m.page_or_cell_ref)
            if sig in seen_m:
                continue
            seen_m.add(sig)
            rows.append([
                _clean_metric_name(m),
                f"{m.value:g} {m.unit}",
                m.raw_label[:95],
                m.page_or_cell_ref or "Uploaded File",
            ])
            if len(rows) >= 6:
                break
        if rows:
            cards.append(
                {
                    "title": "Exact Matched Metrics Table",
                    "columns": ["Metric", "Value", "Source Context", "Page Ref"],
                    "rows": rows,
                }
            )

    return "\n".join(lines), cards


async def handle_esg_chat(db: Session, workspace_id: str, message: str) -> dict[str, Any]:
    """
    Conversational Multi-Agent ESG Copilot:
    - Indexes any newly uploaded pending files automatically
    - Can run the full 12-agent workflow on request
    - Retrieves real Hybrid RAG evidence + deterministic calculations + compliance + conflicts
    - Uses Gemini if configured, or clean extractive QA synthesis with exact citations
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise ValueError("Workspace not found")

    user_msg = ChatMessage(workspace_id=workspace_id, role="user", content=message)
    db.add(user_msg)
    db.commit()

    newly_indexed = ensure_pending_sources_indexed(db, ws)
    low = message.lower()

    agents_used: list[str] = ["RAG Agent"]
    citations: list[dict[str, Any]] = []
    cards: list[dict[str, Any]] = []

    if any(k in low for k in ["run all 12", "run workflow", "run agents", "auto-fill", "autofill"]):
        wf = Workflow(
            workspace_id=workspace_id,
            objective=message,
            status="queued",
            checkpoint_state={"enable_web_research": False, "target_urls": []},
        )
        db.add(wf)
        db.commit()
        db.refresh(wf)
        wf = await execute_workflow(db, wf.id, resume_from_checkpoint=False)
        agents_used = [
            "Orchestrator", "Planner", "Doc Extraction", "RAG Agent",
            "Calculation", "ESG Mapping", "Compliance", "Verification", "Report Gen",
        ]

    sources = db.query(Source).filter(Source.workspace_id == workspace_id).all()

    if not sources:
        reply_text = (
            "No ESG document has been uploaded to this workspace yet. "
            "Please upload any company's ESG, BRSR, GRI, or Sustainability report (PDF, Excel, Word, Scanned Invoice, or CSV) "
            "using the paperclip button below or 'Upload Report' at the top, and I will analyze it completely from your file."
        )
        assistant_msg = ChatMessage(
            workspace_id=workspace_id,
            role="assistant",
            content=reply_text,
            citations=[],
            agents_used=["ESG Copilot"],
            cards=[],
        )
        db.add(assistant_msg)
        db.commit()
        db.refresh(assistant_msg)
        return {
            "id": assistant_msg.id,
            "role": assistant_msg.role,
            "content": assistant_msg.content,
            "citations": [],
            "agents_used": assistant_msg.agents_used,
            "cards": [],
            "created_at": assistant_msg.created_at.isoformat(),
        }

    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    calcs = db.query(Calculation).filter(Calculation.workspace_id == workspace_id).all()
    conflicts = db.query(Conflict).filter(Conflict.workspace_id == workspace_id).all()
    findings = db.query(ComplianceFinding).filter(ComplianceFinding.workspace_id == workspace_id).all()
    q_total = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).count()

    search_query = _expand_query_for_rag(message)
    hits = hybrid_search(db, workspace_id, search_query, top_k=14)
    for h in hits[:6]:
        citations.append(
            {
                "ref": h.page_or_cell_ref or h.source_title,
                "source": h.source_title,
                "tier": h.evidence_tier,
                "score": h.rrf_score,
                "snippet": _clean_pdf_text(h.content)[:260],
            }
        )

    s1 = round(sum(c.result_value for c in calcs if c.scope == "Scope 1"), 2)
    s2_loc = round(sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "location"), 2)
    s2_mkt = round(sum(c.result_value for c in calcs if c.scope == "Scope 2" and c.method == "market"), 2)
    s3 = round(sum(c.result_value for c in calcs if c.scope == "Scope 3"), 2)
    intensity = round((s1 + s2_mkt) / ws.revenue_crore, 4) if ws.revenue_crore > 0 else 0.0

    is_summary_or_upload = any(
        k in low for k in ["summarize", "summary", "highlights", "key findings", "just uploaded", "overview", "what is in", "exact data", "table", "extracted metric"]
    )
    is_workflow_cmd = any(k in low for k in ["run all 12", "run workflow", "run agents", "auto-fill", "autofill"])
    is_ghg_query = any(k in low for k in ["scope", "emission", "ghg", "carbon", "calc", "co2"]) and not any(
        w in low for w in ["water", "target", "goal", "salary", "remuneration"]
    )
    is_compliance_query = any(k in low for k in ["compliance", "brsr", "gri", "ifrs", "esrs", "gap", "missing"])
    is_conflict_query = any(k in low for k in ["conflict", "mismatch", "discrepancy", "escalat"])

    if is_ghg_query and not is_summary_or_upload:
        agents_used.append("Calculation Agent")
        tables = _build_exact_data_tables(metrics, calcs, s1, s2_mkt, s2_loc, s3, intensity)
        if tables:
            cards.append(tables[0])

    if is_compliance_query:
        agents_used.append("Compliance Agent")
        if findings:
            cards.append(
                {
                    "title": f"Compliance Evaluation Table ({len(findings)} Clauses)",
                    "columns": ["Framework", "Clause", "Status", "Rationale & Evidence"],
                    "rows": [
                        [f.framework, f.clause, f.finding_status, f"{f.rationale} ({f.evidence_ref or 'None'})"]
                        for f in findings
                    ],
                }
            )

    if is_conflict_query:
        agents_used.append("Verification Agent")
        if conflicts:
            cards.append(
                {
                    "title": f"Detected Conflicts ({len(conflicts)})",
                    "columns": ["Metric", "Type", "Status", "Description"],
                    "rows": [[c.metric_key, c.conflict_type, c.status, c.description] for c in conflicts],
                }
            )

    reply_text: str | None = None
    if gemini_client.is_configured():
        try:
            context_payload = {
                "company": ws.company_name,
                "period": ws.reporting_period,
                "sources": [s.title for s in sources],
                "extracted_metrics": [
                    {"key": m.metric_key, "val": m.value, "unit": m.unit, "facility": m.facility, "ref": m.page_or_cell_ref, "label": m.raw_label}
                    for m in metrics[:30]
                ],
                "ghg_totals_tco2e": {"scope_1": s1, "scope_2_location": s2_loc, "scope_2_market": s2_mkt, "scope_3": s3},
                "conflicts": [{"metric": c.metric_key, "desc": c.description, "status": c.status} for c in conflicts],
                "compliance": [{"clause": f.clause, "status": f.finding_status, "rationale": f.rationale} for f in findings],
                "rag_hits": [
                    {"ref": h.page_or_cell_ref, "tier": h.evidence_tier, "content": _clean_pdf_text(h.content)[:900]}
                    for h in hits[:10]
                ],
            }
            res = gemini_client.generate_json(
                system_prompt=(
                    "You are Impactree ESG Copilot, an enterprise sustainability analyst. "
                    "Answer the user's question directly and clearly using ONLY context_payload. "
                    "Do not output unnecessary markdown asterisks; write clean natural prose and concise bullet lines with exact [Source#Ref] citations. "
                    "If an exact figure is not disclosed in the retrieved evidence (or resides in an external agreement), state that clearly and cite what IS disclosed. "
                    "Return JSON: {\"reply\": \"string\"}"
                ),
                user_prompt=json.dumps({"question": message, "context": context_payload}),
            )
            agents_used.append(f"Gemini ({res.model})")
            reply_text = (
                res.parsed_json.get("reply", res.text)
                if isinstance(res.parsed_json, dict)
                else res.text
            )
            if is_summary_or_upload or is_workflow_cmd:
                cards.extend(_build_exact_data_tables(metrics, calcs, s1, s2_mkt, s2_loc, s3, intensity))
                cards.append({"title": "Suggested Questions", "suggestions": _build_suggested_questions(metrics, calcs, findings)})
        except Exception:
            reply_text = None

    if reply_text is None:
        parts: list[str] = []
        if newly_indexed > 0:
            parts.append(f"Indexed {newly_indexed} newly uploaded file(s) and updated calculations & compliance checks.")

        if is_workflow_cmd:
            agents_used.extend(["Calculation Agent", "Compliance Agent", "Verification Agent"])
            parts.append(
                f"Completed the 12-agent analysis across {len(sources)} uploaded document(s) ({len(metrics)} normalized metrics, {q_total} checklist items, and {len(conflicts)} conflict(s)). Below is the exact extracted data table and suggested questions."
            )
            cards.extend(_build_exact_data_tables(metrics, calcs, s1, s2_mkt, s2_loc, s3, intensity))
            cards.append({"title": "Suggested Questions", "suggestions": _build_suggested_questions(metrics, calcs, findings)})
        elif is_summary_or_upload:
            agents_used.extend(["Document Extraction Agent", "Calculation Agent", "Compliance Agent"])
            meta_bits = []
            for s in sources[:3]:
                meta = s.extraction_metadata or {}
                m_count = db.query(ExtractedMetric).filter(ExtractedMetric.source_id == s.id).count()
                c_count = db.query(EvidenceChunk).filter(EvidenceChunk.source_id == s.id).count()
                if meta.get("total_pages"):
                    meta_bits.append(f"{s.title} ({meta['total_pages']} pages, {c_count} chunks, {m_count} metrics)")
                else:
                    meta_bits.append(f"{s.title} ({s.source_kind}, {c_count} chunks, {m_count} metrics)")
            parts.append(
                f"Uploaded & analyzed {', '.join(meta_bits)}.\n"
                "Below are the exact extracted metrics and calculated GHG inventory from your document, plus suggested questions you can ask right away:"
            )
            cards.extend(_build_exact_data_tables(metrics, calcs, s1, s2_mkt, s2_loc, s3, intensity))
            cards.append({"title": "Suggested Questions", "suggestions": _build_suggested_questions(metrics, calcs, findings)})
        elif is_ghg_query:
            src_names = ", ".join(s.title for s in sources[:2])
            parts.append(
                f"Deterministic GHG totals extracted from {src_names}:\n"
                f"- Scope 1 (Direct): {s1:,.2f} tCO2e\n"
                f"- Scope 2 (Market-Based): {s2_mkt:,.2f} tCO2e\n"
                f"- Scope 2 (Location-Based): {s2_loc:,.2f} tCO2e\n"
                f"- Scope 3 (Value Chain): {s3:,.2f} tCO2e\n"
                f"Calculated across {len(calcs)} audited calculation ledger entries."
            )
        elif is_conflict_query:
            if conflicts:
                lines = [f"- {c.metric_key} ({c.status}): {c.description}" for c in conflicts]
                parts.append(f"Found {len(conflicts)} data conflict(s) requiring human verification:\n" + "\n".join(lines))
            else:
                parts.append("No cross-source data conflicts were detected across your uploaded documents.")
        elif is_compliance_query:
            lines = [f"- {f.clause} ({f.finding_status}): {f.rationale}" for f in findings[:6]]
            parts.append("Compliance evaluation summary:\n" + "\n".join(lines))
        else:
            ext_answer, ext_cards = _build_extractive_answer(message, hits, metrics, sources, ws)
            parts.append(ext_answer)
            cards.extend(ext_cards)

        reply_text = "\n\n".join(parts)

    # Strip any stray literal ** markdown markers if any remain
    clean_reply = reply_text.replace("**", "")

    assistant_msg = ChatMessage(
        workspace_id=workspace_id,
        role="assistant",
        content=clean_reply,
        citations=citations[:5],
        agents_used=list(dict.fromkeys(agents_used)),
        cards=cards,
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    return {
        "id": assistant_msg.id,
        "role": assistant_msg.role,
        "content": assistant_msg.content,
        "citations": assistant_msg.citations,
        "agents_used": assistant_msg.agents_used,
        "cards": assistant_msg.cards,
        "created_at": assistant_msg.created_at.isoformat(),
    }

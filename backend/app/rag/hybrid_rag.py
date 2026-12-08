import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import EvidenceChunk, Source
from app.llm.gemini_client import gemini_client


@dataclass
class RankedEvidence:
    chunk_id: str
    source_id: str
    source_title: str
    content: str
    evidence_tier: str
    company: str | None
    period: str | None
    facility: str | None
    page_or_cell_ref: str | None
    semantic_score: float
    keyword_score: float
    rrf_score: float
    is_duplicate: bool


def normalize_content_hash(content: str) -> str:
    canonical = re.sub(r"\s+", " ", content.strip().lower())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def chunk_text(text_content: str, max_chars: int = 1400, overlap: int = 200) -> list[str]:
    """Split text cleanly along line/word boundaries so chunks never start or end mid-word."""
    text_content = text_content.strip()
    if not text_content:
        return []
    if len(text_content) <= max_chars:
        return [text_content]

    chunks: list[str] = []
    start = 0
    n = len(text_content)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            # Prefer snapping back to a newline, sentence end, or space
            nl = text_content.rfind("\n", start + max_chars // 2, end)
            sp = text_content.rfind(" ", start + max_chars // 2, end)
            if nl != -1:
                end = nl + 1
            elif sp != -1:
                end = sp + 1

        chunk = text_content[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break

        next_start = max(start + 1, end - overlap)
        # Snap next_start forward to a clean word/line boundary so it never cuts inside a word
        while next_start < n and text_content[next_start - 1] not in (" ", "\n", "\t"):
            next_start += 1
        start = next_start
    return chunks


def index_source_chunks(
    db: Session,
    workspace_id: str,
    source_id: str,
    company: str,
    raw_chunks: list[dict[str, Any]],
    evidence_tier: str = "primary",
    default_period: str = "FY 2025-26",
    default_facility: str = "Corporate",
) -> dict[str, int]:
    """
    Embed and store evidence chunks with duplicate detection.
    Duplicate evidence is tagged (is_duplicate=True) rather than counted as independent confirmation.
    """
    expanded: list[dict[str, Any]] = []
    for item in raw_chunks:
        for sub in chunk_text(item["content"]):
            expanded.append(
                {
                    "content": sub,
                    "page_or_cell_ref": item.get("page_or_cell_ref", ""),
                    "period": item.get("period") or default_period,
                    "facility": item.get("facility") or default_facility,
                }
            )

    if not expanded:
        return {"indexed": 0, "duplicates_detected": 0}

    # Pre-fetch existing hashes in workspace to detect duplicates
    existing_rows = (
        db.query(EvidenceChunk.id, EvidenceChunk.content_hash)
        .filter(EvidenceChunk.workspace_id == workspace_id, EvidenceChunk.is_duplicate == False)  # noqa: E712
        .all()
    )
    hash_to_id: dict[str, str] = {h: cid for cid, h in existing_rows}

    vectors = gemini_client.embed_texts([c["content"] for c in expanded])
    indexed = 0
    duplicates = 0

    for idx, (chunk_dict, vec) in enumerate(zip(expanded, vectors)):
        c_hash = normalize_content_hash(chunk_dict["content"])
        dup_of = hash_to_id.get(c_hash)
        is_dup = dup_of is not None
        if is_dup:
            duplicates += 1

        chunk_obj = EvidenceChunk(
            workspace_id=workspace_id,
            source_id=source_id,
            chunk_index=idx,
            content=chunk_dict["content"],
            content_hash=c_hash,
            is_duplicate=is_dup,
            duplicate_of_id=dup_of,
            evidence_tier=evidence_tier,
            company=company,
            period=chunk_dict["period"],
            facility=chunk_dict["facility"],
            page_or_cell_ref=chunk_dict["page_or_cell_ref"],
            embedding=vec,
        )
        db.add(chunk_obj)
        db.flush()
        if not is_dup:
            hash_to_id[c_hash] = chunk_obj.id
        indexed += 1

    db.commit()
    return {"indexed": indexed, "duplicates_detected": duplicates}


def _cosine_similarity(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return max(0.0, dot / (na * nb))


STOPWORDS = {
    "what", "is", "the", "in", "on", "of", "for", "and", "or", "to", "a", "an",
    "past", "last", "year", "years", "how", "much", "many", "tell", "me", "about",
    "are", "our", "we", "have", "has", "was", "were", "with", "from", "by", "this",
    "that", "which", "please", "give", "show", "find", "based", "uploaded", "doc",
}


def _extract_query_terms(query: str) -> list[str]:
    raw_terms = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", query) if len(t) > 1]
    filtered = [t for t in raw_terms if t not in STOPWORDS]
    expanded = list(filtered or raw_terms)
    # Helpful ESG domain synonyms for water/energy/emissions/workforce questions
    syn_map = {
        "water": ["water", "freshwater", "wastewater", "rainwater", "liters", "kl", "mld", "consumption", "withdrawal"],
        "used": ["consumption", "consumed", "withdrawal", "demand", "usage", "treated"],
        "use": ["consumption", "consumed", "withdrawal", "demand", "usage"],
        "energy": ["energy", "electricity", "renewable", "mwh", "kwh", "solar"],
        "emission": ["emissions", "ghg", "scope", "tco2e", "carbon"],
        "emissions": ["emissions", "ghg", "scope", "tco2e", "carbon"],
        "employee": ["workforce", "employees", "women", "diversity", "safety", "ltifr"],
        "employees": ["workforce", "employees", "women", "diversity", "safety", "ltifr"],
        "waste": ["waste", "landfill", "recycled", "hazardous", "plastic"],
    }
    for t in list(expanded):
        for s in syn_map.get(t, []):
            if s not in expanded:
                expanded.append(s)
    return expanded[:14]


def _keyword_bm25_lite(query: str, doc: str) -> float:
    q_terms = set(_extract_query_terms(query))
    if not q_terms:
        return 0.0
    d_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9_]+", doc)]
    if not d_tokens:
        return 0.0
    d_set = set(d_tokens)
    overlap = len(q_terms & d_set)
    tf_bonus = sum(min(d_tokens.count(t), 4) for t in (q_terms & d_set))
    num_bonus = 0.25 if re.search(r"\d[\d,.]*\s*(?:kl|mld|liters|mwh|kwh|tco2e|%|tonnes)", doc, re.I) else 0.0
    return (overlap / len(q_terms)) + 0.05 * tf_bonus + num_bonus


def hybrid_search(
    db: Session,
    workspace_id: str,
    query: str,
    top_k: int = 8,
    period: str | None = None,
    company: str | None = None,
    facility: str | None = None,
    evidence_tier: str | None = None,
    exclude_duplicates: bool = True,
    query_embedding: list[float] | None = None,
) -> list[RankedEvidence]:
    """
    Hybrid semantic + keyword retrieval using Reciprocal Rank Fusion (RRF),
    with metadata filters and primary-evidence prioritization.
    """
    q_vec = query_embedding if query_embedding is not None else gemini_client.embed_texts([query])[0]
    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"

    if is_pg:
        # Native PostgreSQL pgvector + tsvector hybrid query
        # Build OR-joined tsquery tokens from content words + domain synonyms
        q_tokens = _extract_query_terms(query)
        q_or_terms = " | ".join(q_tokens) if q_tokens else "esg"
        filters = ["ec.workspace_id = :wid"]
        params: dict[str, Any] = {
            "wid": workspace_id,
            "q_vec": str(q_vec),
            "q_or": q_or_terms,
            "limit_n": max(top_k * 4, 24),
        }
        if exclude_duplicates:
            filters.append("ec.is_duplicate = FALSE")
        if period and period != "ALL":
            filters.append("ec.period = :period")
            params["period"] = period
        if company and company != "ALL":
            filters.append("ec.company = :company")
            params["company"] = company
        if facility and facility != "ALL":
            filters.append("ec.facility = :facility")
            params["facility"] = facility
        if evidence_tier and evidence_tier != "ALL":
            filters.append("ec.evidence_tier = :tier")
            params["tier"] = evidence_tier

        where_sql = " AND ".join(filters)
        sql = text(
            f"""
            WITH sem AS (
                SELECT ec.id,
                       1 - (ec.embedding <=> CAST(:q_vec AS vector)) AS sem_score,
                       ROW_NUMBER() OVER (ORDER BY ec.embedding <=> CAST(:q_vec AS vector) ASC) AS sem_rank
                FROM evidence_chunks ec
                WHERE {where_sql} AND ec.embedding IS NOT NULL
                LIMIT :limit_n
            ),
            kw AS (
                SELECT ec.id,
                       ts_rank_cd(ec.search_tsv, to_tsquery('english', :q_or)) AS kw_score,
                       ROW_NUMBER() OVER (ORDER BY ts_rank_cd(ec.search_tsv, to_tsquery('english', :q_or)) DESC) AS kw_rank
                FROM evidence_chunks ec
                WHERE {where_sql} AND ec.search_tsv @@ to_tsquery('english', :q_or)
                LIMIT :limit_n
            )
            SELECT ec.id, ec.source_id, s.title, ec.content, ec.evidence_tier,
                   ec.company, ec.period, ec.facility, ec.page_or_cell_ref, ec.is_duplicate,
                   COALESCE(sem.sem_score, 0.0) AS sem_score,
                   COALESCE(kw.kw_score, 0.0) AS kw_score,
                   (COALESCE(1.0 / (60 + sem.sem_rank), 0.0) + COALESCE(1.0 / (60 + kw.kw_rank), 0.0))
                   * (CASE WHEN ec.evidence_tier = 'primary' THEN 1.15 ELSE 1.0 END) AS rrf_score
            FROM evidence_chunks ec
            JOIN sources s ON s.id = ec.source_id
            LEFT JOIN sem ON sem.id = ec.id
            LEFT JOIN kw ON kw.id = ec.id
            WHERE (sem.id IS NOT NULL OR kw.id IS NOT NULL)
            ORDER BY rrf_score DESC
            LIMIT :top_k
            """
        )
        params["top_k"] = top_k
        rows = db.execute(sql, params).fetchall()
        return [
            RankedEvidence(
                chunk_id=r[0],
                source_id=r[1],
                source_title=r[2],
                content=r[3],
                evidence_tier=r[4],
                company=r[5],
                period=r[6],
                facility=r[7],
                page_or_cell_ref=r[8],
                is_duplicate=bool(r[9]),
                semantic_score=round(float(r[10]), 4),
                keyword_score=round(float(r[11]), 4),
                rrf_score=round(float(r[12]), 5),
            )
            for r in rows
        ]

    # Portable Python fallback for SQLite unit tests
    q_obj = db.query(EvidenceChunk, Source.title).join(Source, Source.id == EvidenceChunk.source_id).filter(
        EvidenceChunk.workspace_id == workspace_id
    )
    if exclude_duplicates:
        q_obj = q_obj.filter(EvidenceChunk.is_duplicate == False)  # noqa: E712
    if period and period != "ALL":
        q_obj = q_obj.filter(EvidenceChunk.period == period)
    if company and company != "ALL":
        q_obj = q_obj.filter(EvidenceChunk.company == company)
    if facility and facility != "ALL":
        q_obj = q_obj.filter(EvidenceChunk.facility == facility)
    if evidence_tier and evidence_tier != "ALL":
        q_obj = q_obj.filter(EvidenceChunk.evidence_tier == evidence_tier)

    candidates = q_obj.all()
    if not candidates:
        return []

    scored = []
    for chunk, title in candidates:
        s_score = _cosine_similarity(q_vec, chunk.embedding)
        k_score = _keyword_bm25_lite(query, chunk.content)
        scored.append((chunk, title, s_score, k_score))

    sem_sorted = {c[0].id: rank + 1 for rank, c in enumerate(sorted(scored, key=lambda x: x[2], reverse=True))}
    kw_sorted = {c[0].id: rank + 1 for rank, c in enumerate(sorted(scored, key=lambda x: x[3], reverse=True))}

    results: list[RankedEvidence] = []
    for chunk, title, s_score, k_score in scored:
        rrf = (1.0 / (60 + sem_sorted[chunk.id])) + (1.0 / (60 + kw_sorted[chunk.id]))
        if chunk.evidence_tier == "primary":
            rrf *= 1.15
        results.append(
            RankedEvidence(
                chunk_id=chunk.id,
                source_id=chunk.source_id,
                source_title=title,
                content=chunk.content,
                evidence_tier=chunk.evidence_tier,
                company=chunk.company,
                period=chunk.period,
                facility=chunk.facility,
                page_or_cell_ref=chunk.page_or_cell_ref,
                semantic_score=round(s_score, 4),
                keyword_score=round(k_score, 4),
                rrf_score=round(rrf, 5),
                is_duplicate=chunk.is_duplicate,
            )
        )
    results.sort(key=lambda x: x.rrf_score, reverse=True)
    return results[:top_k]

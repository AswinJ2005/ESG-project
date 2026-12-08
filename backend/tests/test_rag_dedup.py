from app.db.models import Source
from app.rag.hybrid_rag import hybrid_search, index_source_chunks


def test_hybrid_rag_dedup_and_filtering(db_session, workspace):
    s1 = Source(workspace_id=workspace.id, title="Primary_BRSR.pdf", source_kind="pdf_digital", evidence_tier="primary")
    s2 = Source(workspace_id=workspace.id, title="Web_Mirror.html", source_kind="web_page", evidence_tier="secondary")
    db_session.add_all([s1, s2])
    db_session.commit()
    db_session.refresh(s1)
    db_session.refresh(s2)

    dup_text = "Chennai Plant grid electricity consumption in FY 2025-26 was 11,450 MWh."
    stats1 = index_source_chunks(
        db_session,
        workspace.id,
        s1.id,
        workspace.company_name,
        [{"content": dup_text, "page_or_cell_ref": "Primary_BRSR.pdf#p12", "period": "FY 2025-26", "facility": "Chennai Facility"}],
        evidence_tier="primary",
    )
    assert stats1["indexed"] == 1
    assert stats1["duplicates_detected"] == 0

    stats2 = index_source_chunks(
        db_session,
        workspace.id,
        s2.id,
        workspace.company_name,
        [{"content": dup_text, "page_or_cell_ref": "https://example.com/esg", "period": "FY 2025-26", "facility": "Chennai Facility"}],
        evidence_tier="secondary",
    )
    assert stats2["duplicates_detected"] == 1

    hits = hybrid_search(db_session, workspace.id, "Chennai grid electricity MWh", facility="Chennai Facility")
    assert len(hits) == 1
    assert hits[0].evidence_tier == "primary"
    assert hits[0].is_duplicate is False

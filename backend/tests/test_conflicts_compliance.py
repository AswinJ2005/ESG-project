from app.db.models import ExtractedMetric, Source
from app.engines.compliance_engine import evaluate_compliance
from app.engines.conflict_engine import detect_conflicts, resolve_conflict


def test_conflict_escalation_and_resolution(db_session, workspace):
    src = Source(workspace_id=workspace.id, title="Mixed.pdf", source_kind="pdf_digital", evidence_tier="primary")
    db_session.add(src)
    db_session.commit()
    db_session.refresh(src)

    db_session.add_all([
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="grid_electricity",
            raw_label="Pune Grid Electricity Actual",
            value=4680000.0,
            unit="kWh",
            normalized_value=4680.0,
            normalized_unit="MWh",
            facility="Pune Facility",
            data_quality="actual",
            page_or_cell_ref="Workbook.xlsx#Sheet2!D14",
        ),
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="grid_electricity",
            raw_label="Pune Grid Electricity Estimated",
            value=4210.0,
            unit="MWh",
            normalized_value=4210.0,
            normalized_unit="MWh",
            facility="Pune Facility",
            data_quality="estimated",
            page_or_cell_ref="Scan_Q4.pdf#p1",
        ),
    ])
    db_session.commit()

    conflicts = detect_conflicts(db_session, workspace.id)
    assert len(conflicts) == 1
    assert conflicts[0].status == "escalated"
    assert conflicts[0].conflict_type == "actual_vs_estimated"

    resolved = resolve_conflict(db_session, conflicts[0].id, "approve_a", "Verified via metered Excel", "Auditor")
    assert resolved.status == "resolved"
    assert resolved.resolved_by == "Auditor"


def test_compliance_separates_missing_from_non_compliance(db_session, workspace):
    src = Source(workspace_id=workspace.id, title="BRSR.pdf", source_kind="pdf_digital", evidence_tier="primary")
    db_session.add(src)
    db_session.commit()
    db_session.refresh(src)

    # Pune water ZLD reuse is 68% (< 95% threshold => Non-Compliance), LTIFR is 0.14 (<= 0.5 => Compliant)
    # Scope 3 Cat 11 has no data => Missing Disclosure; IFRS S2 Cat 15 => Not Applicable for Manufacturing
    db_session.add_all([
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="water_recycled",
            raw_label="Pune ZLD Water Reuse",
            value=68.0,
            unit="%",
            normalized_value=68.0,
            normalized_unit="%",
            facility="Pune Facility",
            page_or_cell_ref="BRSR.pdf#p58",
        ),
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="ltifr",
            raw_label="Employee LTIFR",
            value=0.14,
            unit="%",
            normalized_value=0.14,
            normalized_unit="rate",
            facility="Corporate",
            page_or_cell_ref="BRSR.pdf#p42",
        ),
    ])
    db_session.commit()

    findings = evaluate_compliance(db_session, workspace.id)
    statuses = {f.clause: f.finding_status for f in findings}
    assert statuses["BRSR Principle 6, Q4"] == "Non-Compliance"
    assert statuses["BRSR Principle 3, Q11"] == "Compliant"
    assert statuses["GRI 305-3"] == "Missing Disclosure"
    assert statuses["IFRS S2 Para 29(a)(iii)"] == "Not Applicable"

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Conflict, ExtractedMetric


def detect_conflicts(db: Session, workspace_id: str, clear_unresolved: bool = True) -> list[Conflict]:
    """
    Detect mismatched values across period, boundary, unit, and actual vs estimated.
    Escalates conflicts and NEVER silently picks one value.
    """
    if clear_unresolved:
        db.query(Conflict).filter(
            Conflict.workspace_id == workspace_id,
            Conflict.status != "resolved",
        ).delete()
        db.commit()

    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    grouped: dict[tuple[str, str], list[ExtractedMetric]] = defaultdict(list)
    for m in metrics:
        # Skip generic percentage ratios/targets and future target years (e.g., 2030/2050) from conflict checks
        if m.unit == "%" or m.metric_key in ("renewable_electricity_share", "emissions_reduction_target"):
            continue
        if m.reporting_year in ("2030", "2040", "2050"):
            continue
        grouped[(m.metric_key, m.facility)].append(m)

    detected: list[Conflict] = []
    for (m_key, facility), group in grouped.items():
        if len(group) < 2:
            continue

        # Compare pairs within same metric + facility
        anchor = group[0]
        for other in group[1:]:
            if anchor.page_or_cell_ref == other.page_or_cell_ref and anchor.value == other.value:
                continue

            c_type = None
            desc = ""
            a_val = anchor.normalized_value if anchor.normalized_value is not None else anchor.value
            b_val = other.normalized_value if other.normalized_value is not None else other.value
            a_unit = anchor.normalized_unit or anchor.unit
            b_unit = other.normalized_unit or other.unit

            if anchor.reporting_year != other.reporting_year:
                c_type = "period"
                desc = (
                    f"Reporting period mismatch for {m_key} at {facility}: "
                    f"{anchor.reporting_year} ({anchor.value:g} {anchor.unit}) vs "
                    f"{other.reporting_year} ({other.value:g} {other.unit})."
                )
            elif anchor.boundary != other.boundary:
                c_type = "boundary"
                desc = (
                    f"Organizational boundary mismatch for {m_key} at {facility}: "
                    f"{anchor.boundary} vs {other.boundary}."
                )
            elif anchor.data_quality != other.data_quality:
                c_type = "actual_vs_estimated"
                desc = (
                    f"Actual vs. Estimated mismatch for {m_key} at {facility}: "
                    f"{anchor.data_quality} ({a_val:g} {a_unit}) vs {other.data_quality} ({b_val:g} {b_unit})."
                )
            elif a_unit == b_unit and max(abs(a_val), abs(b_val), 1e-9) > 0:
                rel_diff = abs(a_val - b_val) / max(abs(a_val), abs(b_val), 1e-9)
                if rel_diff > 0.03:
                    unit_flag = "unit" if anchor.unit.lower() != other.unit.lower() else "value_mismatch"
                    c_type = unit_flag
                    desc = (
                        f"{'Unit & value' if unit_flag == 'unit' else 'Value'} discrepancy ({rel_diff*100:.1f}% delta) "
                        f"for {m_key} at {facility}: {anchor.value:g} {anchor.unit} ({a_val:g} {a_unit}) "
                        f"vs {other.value:g} {other.unit} ({b_val:g} {b_unit})."
                    )

            if c_type:
                conflict = Conflict(
                    workspace_id=workspace_id,
                    metric_key=m_key,
                    conflict_type=c_type,
                    description=desc,
                    candidate_a={
                        "value": anchor.value,
                        "unit": anchor.unit,
                        "normalized_value": a_val,
                        "normalized_unit": a_unit,
                        "year": anchor.reporting_year,
                        "data_quality": anchor.data_quality,
                        "boundary": anchor.boundary,
                        "ref": anchor.page_or_cell_ref,
                    },
                    candidate_b={
                        "value": other.value,
                        "unit": other.unit,
                        "normalized_value": b_val,
                        "normalized_unit": b_unit,
                        "year": other.reporting_year,
                        "data_quality": other.data_quality,
                        "boundary": other.boundary,
                        "ref": other.page_or_cell_ref,
                    },
                    status="escalated",
                )
                db.add(conflict)
                detected.append(conflict)
                break  # one escalated conflict per (metric, facility) group per pass

    db.commit()
    return detected


def resolve_conflict(
    db: Session,
    conflict_id: str,
    action: str,
    note: str,
    reviewer: str = "Sustainability Lead",
) -> Conflict:
    """Resolve or request evidence on an escalated conflict with audit metadata."""
    conflict = db.query(Conflict).filter(Conflict.id == conflict_id).first()
    if not conflict:
        raise ValueError(f"Conflict {conflict_id} not found")

    if action == "request_evidence":
        conflict.status = "evidence_requested"
        conflict.resolution_note = note or "Requested primary metered documentation from facility."
    elif action in ("approve_a", "approve_b", "resolved"):
        conflict.status = "resolved"
        conflict.resolution_note = note or f"Verified via {action}"
        conflict.resolved_by = reviewer
        conflict.resolved_at = datetime.now(timezone.utc)
    else:
        raise ValueError(f"Invalid conflict action: {action}")

    db.commit()
    db.refresh(conflict)
    return conflict

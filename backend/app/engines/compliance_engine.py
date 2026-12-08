from typing import Any

from sqlalchemy.orm import Session

from app.db.models import ComplianceFinding, ExtractedMetric, QuestionnaireItem, Workspace

# Configurable ESG Framework Rules (BRSR, GRI, IFRS S2, ESRS, GHG Protocol)
FRAMEWORK_RULES: list[dict[str, Any]] = [
    {
        "framework": "BRSR",
        "clause": "BRSR Principle 6, Q1",
        "requirement": "Total Scope 1 & Scope 2 GHG emissions and intensity per rupee of turnover",
        "metric_keys": ["scope_1_emissions", "scope_2_emissions", "scope_2_location_emissions", "scope_2_market_emissions", "grid_electricity", "diesel_combustion"],
        "applicable_sectors": ["ALL"],
        "materiality": "High",
        "threshold_check": None,
    },
    {
        "framework": "BRSR",
        "clause": "BRSR Principle 6, Q4",
        "requirement": "Zero Liquid Discharge (ZLD) water reuse >= 95% in water-stressed sites",
        "metric_keys": ["water_recycled"],
        "applicable_sectors": ["Manufacturing", "Chemicals", "Textiles", "Industrial", "Enterprise"],
        "materiality": "High",
        "threshold_check": ("min", 95.0, "Water reuse below 95% ZLD regulatory threshold."),
    },
    {
        "framework": "BRSR",
        "clause": "BRSR Principle 3, Q11",
        "requirement": "Employee & worker safety: Lost Time Injury Frequency Rate (LTIFR <= 0.5)",
        "metric_keys": ["ltifr"],
        "applicable_sectors": ["ALL"],
        "materiality": "High",
        "threshold_check": ("max", 0.5, "LTIFR exceeds internal/industry safety benchmark of 0.5."),
    },
    {
        "framework": "GRI",
        "clause": "GRI 305-3",
        "requirement": "Scope 3 indirect GHG emissions (Value Chain / Cat 11)",
        "metric_keys": ["scope_3_emissions", "use_of_sold_products", "scope_3_cat11"],
        "applicable_sectors": ["ALL"],
        "materiality": "Medium",
        "threshold_check": None,
    },
    {
        "framework": "IFRS S2",
        "clause": "IFRS S2 Para 29(a)(iii)",
        "requirement": "Scope 3 Category 15 Financed Emissions (Asset Management / Banking)",
        "metric_keys": ["financed_emissions"],
        "applicable_sectors": ["Financial Services", "Banking", "Insurance"],
        "materiality": "High",
        "threshold_check": None,
    },
    {
        "framework": "ESRS",
        "clause": "ESRS E1-5",
        "requirement": "Energy consumption mix and renewable energy share",
        "metric_keys": ["grid_electricity", "renewable_electricity", "renewable_electricity_share"],
        "applicable_sectors": ["ALL"],
        "materiality": "High",
        "threshold_check": None,
    },
    {
        "framework": "GHG Protocol",
        "clause": "GHG-S2 Quality Criteria",
        "requirement": "Dual reporting of both Location-Based and Market-Based Scope 2 emissions",
        "metric_keys": ["grid_electricity", "scope_2_location_emissions", "scope_2_market_emissions"],
        "applicable_sectors": ["ALL"],
        "materiality": "High",
        "threshold_check": None,
    },
]


def evaluate_compliance(db: Session, workspace_id: str, clear_existing: bool = True) -> list[ComplianceFinding]:
    """
    Evaluate applicability, materiality, and evidence presence to cleanly separate
    a Missing Disclosure from a true Non-Compliance Finding.
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise ValueError(f"Workspace {workspace_id} not found")

    if clear_existing:
        db.query(ComplianceFinding).filter(ComplianceFinding.workspace_id == workspace_id).delete()
        db.commit()

    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    metrics_by_key: dict[str, list[ExtractedMetric]] = {}
    for m in metrics:
        metrics_by_key.setdefault(m.metric_key, []).append(m)

    questions = db.query(QuestionnaireItem).filter(QuestionnaireItem.workspace_id == workspace_id).all()
    findings: list[ComplianceFinding] = []

    for rule in FRAMEWORK_RULES:
        sectors = rule["applicable_sectors"]
        applicable = ("ALL" in sectors) or (ws.industry_sector in sectors)

        if not applicable:
            f = ComplianceFinding(
                workspace_id=workspace_id,
                framework=rule["framework"],
                clause=rule["clause"],
                requirement=rule["requirement"],
                applicable=False,
                materiality="N/A",
                finding_status="Not Applicable",
                rationale=f"Excluded cleanly: applies to {sectors}, whereas entity sector is {ws.industry_sector}.",
                evidence_ref="Workspace Sector Profile",
            )
            db.add(f)
            findings.append(f)
            continue

        matched_metrics: list[ExtractedMetric] = []
        for mk in rule["metric_keys"]:
            matched_metrics.extend(metrics_by_key.get(mk, []))

        if not matched_metrics:
            # Check if answered in questionnaire text
            answered_q = next(
                (q for q in questions if rule["clause"].split(",")[0].lower() in (q.question_code + " " + q.prompt).lower() and q.status in ("approved", "auto_filled")),
                None,
            )
            if answered_q:
                f = ComplianceFinding(
                    workspace_id=workspace_id,
                    framework=rule["framework"],
                    clause=rule["clause"],
                    requirement=rule["requirement"],
                    applicable=True,
                    materiality=rule["materiality"],
                    finding_status="Compliant",
                    rationale="Verified via mapped questionnaire evidence.",
                    evidence_ref=str((answered_q.citations or [{}])[0].get("ref", "Questionnaire")),
                )
            else:
                f = ComplianceFinding(
                    workspace_id=workspace_id,
                    framework=rule["framework"],
                    clause=rule["clause"],
                    requirement=rule["requirement"],
                    applicable=True,
                    materiality=rule["materiality"],
                    finding_status="Missing Disclosure",
                    rationale="Applicable & material, but no primary or secondary source evidence was found. Flagged as data gap—not a non-compliance violation.",
                    evidence_ref="None",
                )
            db.add(f)
            findings.append(f)
            continue

        # Evidence exists: evaluate deterministic threshold if present
        check = rule["threshold_check"]
        primary_m = matched_metrics[0]
        if check:
            op, limit, breach_msg = check
            val = primary_m.normalized_value if primary_m.normalized_value is not None else primary_m.value
            failed = (op == "min" and val < limit) or (op == "max" and val > limit)
            if failed:
                f = ComplianceFinding(
                    workspace_id=workspace_id,
                    framework=rule["framework"],
                    clause=rule["clause"],
                    requirement=rule["requirement"],
                    applicable=True,
                    materiality=rule["materiality"],
                    finding_status="Non-Compliance",
                    rationale=f"{breach_msg} Observed value: {val:g} {primary_m.unit} ({primary_m.facility}).",
                    evidence_ref=primary_m.page_or_cell_ref,
                )
                db.add(f)
                findings.append(f)
                continue

        f = ComplianceFinding(
            workspace_id=workspace_id,
            framework=rule["framework"],
            clause=rule["clause"],
            requirement=rule["requirement"],
            applicable=True,
            materiality=rule["materiality"],
            finding_status="Compliant",
            rationale=f"Evidence verified ({primary_m.value:g} {primary_m.unit}) and within policy thresholds.",
            evidence_ref=primary_m.page_or_cell_ref,
        )
        db.add(f)
        findings.append(f)

    db.commit()
    return findings

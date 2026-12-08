from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Calculation, EmissionFactor, ExtractedMetric, Workspace
from app.extraction.normalizer import normalize_unit_value


def _to_tco2e(activity_val: float, factor: EmissionFactor) -> float:
    raw_emissions = activity_val * factor.factor_value
    if factor.numerator_unit.lower() == "kgco2e":
        return round(raw_emissions / 1000.0, 4)
    return round(raw_emissions, 4)


def run_deterministic_calculations(
    db: Session,
    workspace_id: str,
    clear_existing: bool = True,
) -> dict[str, Any]:
    """
    Deterministic Calculation Guardrail:
    Computes Scope 1, Scope 2 (location & market-based), Scope 3, and Intensity KPIs
    using unit conversions and versioned emission factors. Never uses LLM-only math.
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise ValueError(f"Workspace {workspace_id} not found")

    if clear_existing:
        db.query(Calculation).filter(Calculation.workspace_id == workspace_id).delete()
        db.commit()

    metrics = db.query(ExtractedMetric).filter(ExtractedMetric.workspace_id == workspace_id).all()
    factors = {(f.factor_key, f.method): f for f in db.query(EmissionFactor).all()}

    created_calcs: list[Calculation] = []
    scope_totals = {
        "Scope 1": 0.0,
        "Scope 2 (Location)": 0.0,
        "Scope 2 (Market)": 0.0,
        "Scope 3": 0.0,
    }

    # Deduplicate identical metric+facility+ref entries before summing
    seen_metric_sigs: set[tuple[str, str, str, float]] = set()

    for m in metrics:
        sig = (m.metric_key, m.facility, m.page_or_cell_ref, m.value)
        if sig in seen_metric_sigs:
            continue
        seen_metric_sigs.add(sig)

        norm_val, norm_unit = normalize_unit_value(m.value, m.unit, m.metric_key)

        if m.metric_key == "grid_electricity" and norm_unit == "MWh":
            # Compute BOTH Location-Based and Market-Based Scope 2
            loc_f = factors.get(("grid_electricity", "location"))
            mkt_f = factors.get(("grid_electricity", "market"))
            if loc_f:
                res_loc = _to_tco2e(norm_val, loc_f)
                scope_totals["Scope 2 (Location)"] += res_loc
                calc_loc = Calculation(
                    workspace_id=workspace_id,
                    metric_name=f"Grid Electricity ({m.facility})",
                    scope="Scope 2",
                    method="location",
                    facility=m.facility,
                    raw_input_summary=f"{m.value:g} {m.unit}",
                    normalized_activity_value=norm_val,
                    normalized_activity_unit=norm_unit,
                    factor_id=loc_f.id,
                    factor_reference=f"{loc_f.factor_value} {loc_f.numerator_unit}/{loc_f.denominator_unit} ({loc_f.version})",
                    formula=f"{norm_val:g} {norm_unit} * {loc_f.factor_value}",
                    result_value=res_loc,
                    result_unit="tCO2e",
                    citation_ref=m.page_or_cell_ref,
                )
                db.add(calc_loc)
                created_calcs.append(calc_loc)
            if mkt_f:
                res_mkt = _to_tco2e(norm_val, mkt_f)
                scope_totals["Scope 2 (Market)"] += res_mkt
                calc_mkt = Calculation(
                    workspace_id=workspace_id,
                    metric_name=f"Grid Electricity Market ({m.facility})",
                    scope="Scope 2",
                    method="market",
                    facility=m.facility,
                    raw_input_summary=f"{m.value:g} {m.unit}",
                    normalized_activity_value=norm_val,
                    normalized_activity_unit=norm_unit,
                    factor_id=mkt_f.id,
                    factor_reference=f"{mkt_f.factor_value} {mkt_f.numerator_unit}/{mkt_f.denominator_unit} ({mkt_f.version})",
                    formula=f"{norm_val:g} {norm_unit} * {mkt_f.factor_value}",
                    result_value=res_mkt,
                    result_unit="tCO2e",
                    citation_ref=m.page_or_cell_ref,
                )
                db.add(calc_mkt)
                created_calcs.append(calc_mkt)

        elif m.metric_key == "renewable_electricity" and norm_unit == "MWh":
            ppa_f = factors.get(("renewable_ppa_irec", "market"))
            if ppa_f:
                res_ppa = _to_tco2e(norm_val, ppa_f)
                # Market-based offsets grid electricity when PPA/I-REC is documented
                calc_ppa = Calculation(
                    workspace_id=workspace_id,
                    metric_name=f"Renewable PPA / I-REC ({m.facility})",
                    scope="Scope 2",
                    method="market",
                    facility=m.facility,
                    raw_input_summary=f"{m.value:g} {m.unit}",
                    normalized_activity_value=norm_val,
                    normalized_activity_unit=norm_unit,
                    factor_id=ppa_f.id,
                    factor_reference=f"{ppa_f.factor_value} {ppa_f.numerator_unit}/{ppa_f.denominator_unit} ({ppa_f.version})",
                    formula=f"{norm_val:g} {norm_unit} * {ppa_f.factor_value}",
                    result_value=res_ppa,
                    result_unit="tCO2e",
                    citation_ref=m.page_or_cell_ref,
                )
                db.add(calc_ppa)
                created_calcs.append(calc_ppa)

        elif (m.metric_key, "standard") in factors:
            f = factors[(m.metric_key, "standard")]
            res = _to_tco2e(norm_val, f)
            if f.scope in scope_totals:
                scope_totals[f.scope] += res
            divisor_note = " / 1000" if f.numerator_unit.lower() == "kgco2e" else ""
            calc_obj = Calculation(
                workspace_id=workspace_id,
                metric_name=f"{m.metric_key.replace('_', ' ').title()} ({m.facility})",
                scope=f.scope,
                method=f.method,
                facility=m.facility,
                raw_input_summary=f"{m.value:g} {m.unit}",
                normalized_activity_value=norm_val,
                normalized_activity_unit=norm_unit,
                factor_id=f.id,
                factor_reference=f"{f.factor_value} {f.numerator_unit}/{f.denominator_unit} ({f.version})",
                formula=f"({norm_val:g} {norm_unit} * {f.factor_value}){divisor_note}",
                result_value=res,
                result_unit="tCO2e",
                citation_ref=m.page_or_cell_ref,
            )
            db.add(calc_obj)
            created_calcs.append(calc_obj)

    # Also include directly disclosed Scope 1/2/3 tCO2e metrics when no raw activity calculation exists for that scope
    direct_scope_map = {
        "scope_1_emissions": ("Scope 1", "standard"),
        "scope_2_location_emissions": ("Scope 2", "location"),
        "scope_2_market_emissions": ("Scope 2", "market"),
        "scope_2_emissions": ("Scope 2", "market"),
        "scope_3_emissions": ("Scope 3", "standard"),
    }
    for m in metrics:
        if m.metric_key not in direct_scope_map:
            continue
        scope_label, method_label = direct_scope_map[m.metric_key]
        norm_val, norm_unit = normalize_unit_value(m.value, m.unit, m.metric_key)
        if norm_unit != "tCO2e":
            continue
        # Only use direct disclosed total if no activity-computed total exists yet for that scope+method
        bucket_key = "Scope 2 (Location)" if (scope_label == "Scope 2" and method_label == "location") else ("Scope 2 (Market)" if scope_label == "Scope 2" else scope_label)
        if scope_totals[bucket_key] > 0:
            continue
        scope_totals[bucket_key] += norm_val
        calc_dir = Calculation(
            workspace_id=workspace_id,
            metric_name=f"Direct Reported {scope_label} ({m.facility})",
            scope=scope_label,
            method=method_label,
            facility=m.facility,
            raw_input_summary=f"{m.value:g} {m.unit}",
            normalized_activity_value=norm_val,
            normalized_activity_unit="tCO2e",
            factor_id=None,
            factor_reference="Direct Audited Disclosure (Unit Normalized)",
            formula=f"{m.value:g} {m.unit} -> {norm_val:g} tCO2e",
            result_value=round(norm_val, 4),
            result_unit="tCO2e",
            citation_ref=m.page_or_cell_ref,
        )
        db.add(calc_dir)
        created_calcs.append(calc_dir)

    # Intensity KPI (Scope 1 + Scope 2 Market per Revenue Crore)
    total_s1_s2_mkt = round(scope_totals["Scope 1"] + scope_totals["Scope 2 (Market)"], 4)
    rev = ws.revenue_crore or 1.0
    intensity = round(total_s1_s2_mkt / rev, 4)

    db.commit()
    return {
        "calculations_count": len(created_calcs),
        "scope_1_tco2e": round(scope_totals["Scope 1"], 2),
        "scope_2_location_tco2e": round(scope_totals["Scope 2 (Location)"], 2),
        "scope_2_market_tco2e": round(scope_totals["Scope 2 (Market)"], 2),
        "scope_3_tco2e": round(scope_totals["Scope 3"], 2),
        "total_market_tco2e": round(
            scope_totals["Scope 1"] + scope_totals["Scope 2 (Market)"] + scope_totals["Scope 3"], 2
        ),
        "emission_intensity_tco2e_per_crore": intensity,
    }


def simulate_deterministic_formula(activity_value: float, unit: str, factor_key: str, version: str | None = None, db: Session | None = None) -> dict[str, Any]:
    """Direct deterministic formula calculator exposed for interactive API & unit checks."""
    norm_val, norm_unit = normalize_unit_value(activity_value, unit, factor_key)
    factor: EmissionFactor | None = None
    if db is not None:
        q = db.query(EmissionFactor).filter(EmissionFactor.factor_key == factor_key)
        if version:
            q = q.filter(EmissionFactor.version == version)
        factor = q.first()

    f_val = factor.factor_value if factor else 0.716
    num_u = factor.numerator_unit if factor else "tCO2e"
    ver = factor.version if factor else (version or "CEA v19.0 (2024)")
    result = (norm_val * f_val) / 1000.0 if num_u.lower() == "kgco2e" else (norm_val * f_val)
    return {
        "raw_input": f"{activity_value} {unit}",
        "normalized_activity": norm_val,
        "normalized_unit": norm_unit,
        "factor_value": f_val,
        "factor_version": ver,
        "result_tco2e": round(result, 4),
    }

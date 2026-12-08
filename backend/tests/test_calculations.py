from app.db.models import ExtractedMetric, Source
from app.engines.calculation_engine import (
    run_deterministic_calculations,
    simulate_deterministic_formula,
)


def test_deterministic_scope_1_2_3_and_intensity(db_session, workspace):
    src = Source(workspace_id=workspace.id, title="Energy.xlsx", source_kind="excel", evidence_tier="primary")
    db_session.add(src)
    db_session.commit()
    db_session.refresh(src)

    db_session.add_all([
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="grid_electricity",
            raw_label="Chennai Grid Electricity",
            value=11450000.0,
            unit="kWh",
            normalized_value=11450.0,
            normalized_unit="MWh",
            facility="Chennai Facility",
            page_or_cell_ref="Energy.xlsx#Energy!C3",
        ),
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="diesel_combustion",
            raw_label="Chennai DG Diesel",
            value=420.0,
            unit="KL",
            normalized_value=420000.0,
            normalized_unit="L",
            facility="Chennai Facility",
            page_or_cell_ref="BRSR.pdf#p1",
        ),
        ExtractedMetric(
            workspace_id=workspace.id,
            source_id=src.id,
            metric_key="business_air_travel",
            raw_label="Corporate Air Travel",
            value=1850000.0,
            unit="pkm",
            normalized_value=1850000.0,
            normalized_unit="pkm",
            facility="Corporate",
            page_or_cell_ref="BRSR.pdf#p2",
        ),
    ])
    db_session.commit()

    summary = run_deterministic_calculations(db_session, workspace.id)
    assert summary["scope_2_location_tco2e"] == round(11450.0 * 0.716, 2)
    assert summary["scope_2_market_tco2e"] == round(11450.0 * 0.716, 2)
    assert summary["scope_1_tco2e"] == round((420000.0 * 2.687) / 1000.0, 2)
    assert summary["scope_3_tco2e"] == round((1850000.0 * 0.152) / 1000.0, 2)
    assert summary["emission_intensity_tco2e_per_crore"] > 0


def test_formula_simulator(db_session):
    res = simulate_deterministic_formula(11450000, "kWh", "grid_electricity", "CEA v19.0 (2024)", db_session)
    assert res["normalized_activity"] == 11450.0
    assert res["normalized_unit"] == "MWh"
    assert res["result_tco2e"] == round(11450.0 * 0.716, 4)

from pathlib import Path

from app.extraction.normalizer import extract_metrics_from_text_block
from app.extraction.universal_parser import (
    parse_any_document,
    parse_questionnaire_upload,
)
from evaluation.ground_truth_dataset import create_sample_esg_bundle


def test_universal_extraction_formats(tmp_path: Path):
    bundle = create_sample_esg_bundle(tmp_path, question_count=320)

    # 1. PDF
    pdf_res = parse_any_document(tmp_path / "Public_BRSR_Sustainability_Report_FY25_26.pdf")
    assert pdf_res.source_kind == "pdf_digital"
    assert pdf_res.extraction_metadata["total_pages"] == 2
    assert any(m.metric_key == "diesel_combustion" and m.normalized_value == 420000.0 for m in pdf_res.metrics)

    # 2. Multi-sheet Excel: merged cells, hidden sheet, formulas
    xlsx_res = parse_any_document(tmp_path / "Facility_Energy_GHG_Workbook_FY25_26.xlsx")
    assert xlsx_res.source_kind == "excel"
    assert "Hidden_Audit_Notes" in xlsx_res.extraction_metadata["hidden_sheets"]
    assert xlsx_res.extraction_metadata["merged_ranges"] >= 1
    assert xlsx_res.extraction_metadata["formulas_detected"] >= 1
    assert any(m.metric_key == "natural_gas" and m.value == 12000.0 for m in xlsx_res.metrics)

    # 3. Word (.docx)
    docx_res = parse_any_document(tmp_path / "Corporate_Safety_DEI_Policy_2026.docx")
    assert docx_res.source_kind == "docx"
    assert docx_res.extraction_metadata["tables"] == 1
    assert any(m.metric_key == "women_workforce" and m.value == 31.5 for m in docx_res.metrics)

    # 4. Scanned Image OCR
    img_res = parse_any_document(tmp_path / "Pune_Utility_Invoice_Scan_FY25_26.png")
    assert img_res.source_kind == "image_ocr"
    assert len(img_res.chunks) == 1
    assert any("4210" in c.content for c in img_res.chunks)

    # 5. Column-agnostic 300+ question CSV
    q_bytes = Path(bundle["questionnaire_path"]).read_bytes()
    qs = parse_questionnaire_upload(q_bytes, "ESG_Questionnaire_300_Questions.csv")
    assert len(qs) == 320
    assert qs[0]["question_code"] == "BRSR-P6-E1"


def test_multicolumn_infographic_and_wrapped_renewable_percentage():
    sample_pdf_text = """
99% 81.8%
waste diverted of electricity for our India
from landfills operations comes from
renewable sources

Scope 2
81.8% of electricity for our
India operations comes from
renewable sources.

We have diverted 99% of waste from landfills during the year.
100% of wastewater in our campuses is recycled • Ensure zero waste to landfill
"""
    recs = extract_metrics_from_text_block(sample_pdf_text, "report.pdf#p18")
    renew = [r for r in recs if r.metric_key == "renewable_electricity_share"]
    waste = [r for r in recs if r.metric_key == "waste_diverted"]
    water = [r for r in recs if r.metric_key == "water_recycled"]
    assert len(renew) == 1 and renew[0].value == 81.8
    assert len(waste) == 1 and waste[0].value == 99.0
    assert len(water) == 1 and water[0].value == 100.0

    # Multi-metric single paragraph line should isolate each metric cleanly
    single_line = (
        "Annual Disclosure: Scope 1 direct emissions 1250 tCO2e. "
        "Scope 2 market-based emissions 3400 tCO2e. "
        "Renewable electricity share 75%. Wastewater recycled 100%."
    )
    single_recs = extract_metrics_from_text_block(single_line, "doc.txt#L1")
    by_key = {r.metric_key: r.value for r in single_recs}
    assert by_key["scope_1_emissions"] == 1250.0
    assert by_key["scope_2_market_emissions"] == 3400.0
    assert by_key["renewable_electricity_share"] == 75.0
    assert by_key["water_recycled"] == 100.0

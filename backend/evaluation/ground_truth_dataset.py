import csv
import io
from pathlib import Path
from typing import Any

import docx
import fitz
import openpyxl
from PIL import Image, ImageDraw, ImageFont

# Ground-truth ESG benchmark figures representing real public BRSR/GRI-style disclosures
GROUND_TRUTH_METRICS = [
    {"metric_key": "grid_electricity", "facility": "Chennai Facility", "value": 11450.0, "unit": "MWh"},
    {"metric_key": "grid_electricity", "facility": "Pune Facility", "value": 4680.0, "unit": "MWh"},
    {"metric_key": "diesel_combustion", "facility": "Chennai Facility", "value": 420000.0, "unit": "L"},
    {"metric_key": "business_air_travel", "facility": "Corporate", "value": 1850000.0, "unit": "pkm"},
    {"metric_key": "water_recycled", "facility": "Pune Facility", "value": 68.0, "unit": "%"},
    {"metric_key": "ltifr", "facility": "Corporate", "value": 0.14, "unit": "rate"},
]

GROUND_TRUTH_QA = [
    ("BRSR-P6-E1", "BRSR", "Emissions", "What are total Scope 2 emissions (Market-Based) for FY 2025-26?", "11,549.28", True),
    ("BRSR-P6-E2", "BRSR", "Emissions", "What are total Scope 2 emissions (Location-Based) for FY 2025-26?", "11,549.28", True),
    ("BRSR-P6-E3", "BRSR", "Emissions", "What are total Scope 1 direct GHG emissions from diesel combustion?", "1,128.54", True),
    ("GRI-302-1", "GRI", "Energy", "What is the grid electricity consumption at Chennai Facility?", "11,450", True),
    ("GRI-305-3", "GRI", "Emissions", "What are total Scope 3 GHG emissions from business air travel?", "281.2", True),
    ("BRSR-P3-11", "BRSR", "Safety", "What is the employee Lost Time Injury Frequency Rate (LTIFR)?", "0.14", True),
    ("BRSR-P6-W4", "BRSR", "Water", "What is the Zero Liquid Discharge (ZLD) water reuse percentage at Pune Facility?", "68", True),
    ("ESRS-E1-11", "ESRS", "Product", "What are Scope 3 Category 11 emissions from use of sold products?", "Missing Disclosure", False),
]


def create_sample_esg_bundle(target_dir: Path, question_count: int = 300) -> dict[str, Any]:
    """
    Create genuine multi-format ESG test files (Digital PDF, Multi-Sheet Excel with merged cells,
    hidden sheet & formulas, Word .docx, Scanned Invoice PNG, and a 300-question CSV).
    """
    target_dir.mkdir(parents=True, exist_ok=True)
    files_created: list[str] = []

    # 1. Digital PDF (BRSR Sustainability Report)
    pdf_path = target_dir / "Public_BRSR_Sustainability_Report_FY25_26.pdf"
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text(
        (50, 60),
        "ANNUAL BRSR SUSTAINABILITY REPORT - FY 2025-26\n\n"
        "Energy & Direct Combustion Disclosures:\n"
        "Diesel combustion at Chennai Facility in FY 2025-26: 420 KL (420,000 Litres)\n"
        "Renewable solar PPA electricity generated at Chennai Facility: 2,100 MWh\n"
        "Pune Facility Water Recycled / ZLD reuse ratio: 68 %\n",
        fontsize=11,
    )
    p2 = doc.new_page()
    p2.insert_text(
        (50, 60),
        "Workforce Safety & Value Chain Travel (FY 2025-26):\n"
        "Employee Lost Time Injury Frequency Rate (LTIFR): 0.14 %\n"
        "Corporate Business Air Travel distance: 1,850,000 pkm\n",
        fontsize=11,
    )
    doc.save(pdf_path)
    doc.close()
    files_created.append(str(pdf_path))

    # 2. Multi-Sheet Excel (merged cells + hidden sheet + formulas)
    xlsx_path = target_dir / "Facility_Energy_GHG_Workbook_FY25_26.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Energy_Data"
    ws.merge_cells("A1:D1")
    ws["A1"] = "FY 2025-26 Facility Electricity Ledger"
    ws.append(["Facility", "Q1_Q2_kWh", "Q3_Q4_kWh", "Total_kWh_Formula"])
    ws.append(["Chennai Facility", 5450000, 6000000, "=SUM(B3:C3)"])
    ws.append(["Chennai Grid Electricity Total: 11,450 MWh in FY 2025-26", "", "", ""])
    ws.append(["Pune Facility Grid Electricity: 4,680,000 kWh in FY 2025-26 (actual metered)", "", "", ""])

    ws_hidden = wb.create_sheet("Hidden_Audit_Notes")
    ws_hidden.sheet_state = "hidden"
    ws_hidden["A1"] = "Bengaluru HQ natural gas consumption in FY 2025-26: 12,000 m3"
    wb.save(xlsx_path)
    files_created.append(str(xlsx_path))

    # 3. Word (.docx) HR & Safety Policy
    docx_path = target_dir / "Corporate_Safety_DEI_Policy_2026.docx"
    wdoc = docx.Document()
    wdoc.add_heading("Corporate Safety & Diversity Report FY 2025-26", level=1)
    wdoc.add_paragraph("Women representation across permanent workforce in FY 2025-26: 31.5 %")
    tbl = wdoc.add_table(rows=2, cols=3)
    tbl.cell(0, 0).text = "Metric"
    tbl.cell(0, 1).text = "Value"
    tbl.cell(0, 2).text = "Period"
    tbl.cell(1, 0).text = "Safety Training Hours"
    tbl.cell(1, 1).text = "42,500 hours"
    tbl.cell(1, 2).text = "FY 2025-26"
    wdoc.save(docx_path)
    files_created.append(str(docx_path))

    # 4. Scanned Utility Invoice PNG (triggers RapidOCR + creates Pune electricity conflict with Excel!)
    scan_path = target_dir / "Pune_Utility_Invoice_Scan_FY25_26.png"
    img = Image.new("RGB", (1200, 320), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=26)
    draw.text(
        (40, 40),
        "MSEDCL ELECTRICITY UTILITY INVOICE - FY 2025-26\n"
        "Facility: Pune Facility\n"
        "Grid Electricity Consumed (estimated): 4210 MWh\n",
        fill=(0, 0, 0),
        font=font,
    )
    img.save(scan_path)
    files_created.append(str(scan_path))

    # 5. 300-Question ESG Questionnaire CSV (mix of BRSR, GRI, IFRS S2, ESRS)
    q_path = target_dir / "ESG_Questionnaire_300_Questions.csv"
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Item_Ref", "Standard_Name", "Topic_Area", "Disclosure_Question"])
    for code, fw, cat, prompt, _, _ in GROUND_TRUTH_QA:
        writer.writerow([code, fw, cat, prompt])

    templates = [
        ("BRSR", "Energy", "Report grid electricity consumption at Chennai Facility for FY 2025-26."),
        ("GRI", "Emissions", "Disclose Scope 1 diesel combustion emissions for Chennai Facility."),
        ("IFRS S2", "Climate", "Provide Scope 2 market-based GHG emissions in tCO2e."),
        ("ESRS", "Water", "State Zero Liquid Discharge water reuse percentage at Pune Facility."),
        ("BRSR", "Social", "Report women workforce diversity percentage and safety training hours."),
        ("GRI", "Supply Chain", "Disclose Scope 3 business air travel emissions in tCO2e."),
        ("ESRS", "Product", "Provide Scope 3 Category 11 emissions from use of sold products."),
    ]
    for i in range(len(GROUND_TRUTH_QA) + 1, question_count + 1):
        fw, cat, txt = templates[(i - 1) % len(templates)]
        writer.writerow([f"{fw.replace(' ', '')}-Q{i:03d}", fw, cat, f"[{i}] {txt}"])

    q_path.write_text(buf.getvalue(), encoding="utf-8")
    files_created.append(str(q_path))

    return {
        "files": files_created,
        "questionnaire_path": str(q_path),
        "question_count": question_count,
    }

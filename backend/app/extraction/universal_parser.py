import csv
import gc
import hashlib
import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import docx
import fitz  # PyMuPDF
import openpyxl
import pdfplumber

from app.extraction.normalizer import NormalizedMetricRecord, extract_metrics_from_text_block
from app.llm.gemini_client import gemini_client

_ocr_engine = None
_ocr_attempted = False


def _get_ocr_engine():
    """Lazy-load RapidOCR on first image/scanned page so server startup stays fast & low-RAM."""
    global _ocr_engine, _ocr_attempted
    if not _ocr_attempted:
        _ocr_attempted = True
        try:
            from rapidocr_onnxruntime import RapidOCR

            _ocr_engine = RapidOCR()
        except Exception:
            _ocr_engine = None
    return _ocr_engine


@dataclass
class ExtractedChunkData:
    content: str
    page_or_cell_ref: str
    facility: str = "Corporate"
    period: str = "FY 2025-26"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class UniversalParseResult:
    title: str
    source_kind: str
    content_hash: str
    chunks: list[ExtractedChunkData]
    metrics: list[NormalizedMetricRecord]
    extraction_metadata: dict[str, Any]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_ocr_on_image_bytes(img_bytes: bytes) -> tuple[str, float]:
    # On memory-constrained hosts like Render Free (512 MB), use Gemini Vision when available
    # to avoid loading ~250 MB local ONNX weights into container memory.
    if os.getenv("RENDER") and gemini_client.is_configured():
        try:
            vis = gemini_client.extract_image_text_vision(img_bytes, mime_type="image/png")
            parsed = vis.parsed_json if isinstance(vis.parsed_json, dict) else {}
            txt = parsed.get("text", vis.text)
            if txt and txt.strip():
                return txt, 0.90
        except Exception:
            pass

    ocr_engine = _get_ocr_engine()
    if ocr_engine is not None:
        try:
            result, _ = ocr_engine(img_bytes)
            if result:
                lines = [item[1] for item in result if len(item) >= 2]
                confs = [float(item[2]) for item in result if len(item) >= 3]
                avg_conf = sum(confs) / len(confs) if confs else 0.85
                text = "\n".join(lines)
                if len(text.strip()) >= 20 and avg_conf >= 0.65:
                    return text, avg_conf
        except Exception:
            pass

    if gemini_client.is_configured():
        try:
            vis = gemini_client.extract_image_text_vision(img_bytes, mime_type="image/png")
            parsed = vis.parsed_json if isinstance(vis.parsed_json, dict) else {}
            return parsed.get("text", vis.text), 0.90
        except Exception:
            pass
    return "", 0.0


def parse_pdf(file_path: Path) -> UniversalParseResult:
    """Parse digital & scanned PDFs with low-RAM streaming for multi-hundred-page reports."""
    doc = fitz.open(str(file_path))
    total_pages = len(doc)
    chunks: list[ExtractedChunkData] = []
    metrics: list[NormalizedMetricRecord] = []
    scanned_pages = 0
    tables_count = 0

    use_plumber = total_pages <= 15
    plumber_pdf = pdfplumber.open(str(file_path)) if use_plumber else None
    try:
        for idx in range(total_pages):
            page_num = idx + 1
            ref = f"{file_path.name}#p{page_num}"
            page = doc[idx]
            text = page.get_text("text").strip()
            conf = 0.96
            is_scanned = False

            table_texts: list[str] = []
            if plumber_pdf is not None and idx < len(plumber_pdf.pages):
                p_page = plumber_pdf.pages[idx]
                tables = p_page.extract_tables() or []
                for t_idx, tbl in enumerate(tables, start=1):
                    tables_count += 1
                    rows_str = [" | ".join(str(c or "").strip() for c in row) for row in tbl if row]
                    if rows_str:
                        table_texts.append(f"[Table {t_idx}]\n" + "\n".join(rows_str))
                p_page.flush_cache()
            else:
                # Native C PyMuPDF table extraction keeps RAM tiny on large 100+ page reports
                try:
                    found = page.find_tables()
                    for t_idx, tbl in enumerate(found.tables, start=1):
                        tables_count += 1
                        rows_data = tbl.extract() or []
                        rows_str = [" | ".join(str(c or "").strip() for c in row) for row in rows_data if row]
                        if rows_str:
                            table_texts.append(f"[Table {t_idx}]\n" + "\n".join(rows_str))
                except Exception:
                    pass

            combined_text = text
            if table_texts:
                combined_text = (combined_text + "\n\n" + "\n\n".join(table_texts)).strip()

            # OCR fallback for scanned pages; avoid heavy OCR on decorative divider pages in large digital PDFs
            should_ocr = len(combined_text) < 40 and (
                total_pages <= 15 or (bool(page.get_images()) and scanned_pages < 4)
            )
            if should_ocr:
                is_scanned = True
                scanned_pages += 1
                pix = page.get_pixmap(dpi=150)
                ocr_text, ocr_conf = _run_ocr_on_image_bytes(pix.tobytes("png"))
                pix = None
                if ocr_text:
                    combined_text = ocr_text
                    conf = ocr_conf or 0.88

            if combined_text:
                chunks.append(
                    ExtractedChunkData(
                        content=combined_text,
                        page_or_cell_ref=ref,
                        metadata={"page": page_num, "scanned_ocr": is_scanned},
                    )
                )
                metrics.extend(
                    extract_metrics_from_text_block(
                        combined_text,
                        page_or_cell_ref=ref,
                        base_confidence=conf,
                    )
                )

            if page_num % 20 == 0:
                fitz.TOOLS.store_shrink(100)
                gc.collect()
    finally:
        if plumber_pdf is not None:
            plumber_pdf.close()
        doc.close()
        gc.collect()

    source_kind = "pdf_scanned" if scanned_pages > 0 and scanned_pages == total_pages else "pdf_digital"
    return UniversalParseResult(
        title=file_path.name,
        source_kind=source_kind,
        content_hash=_sha256_file(file_path),
        chunks=chunks,
        metrics=metrics,
        extraction_metadata={
            "total_pages": total_pages,
            "scanned_ocr_pages": scanned_pages,
            "tables_extracted": tables_count,
        },
    )


def parse_excel(file_path: Path) -> UniversalParseResult:
    """Dual-pass openpyxl parser: resolves merged cells, reads hidden sheets, and captures formulas + values."""
    raw_bytes = file_path.read_bytes()
    wb_formulas = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False)
    wb_values = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)

    chunks: list[ExtractedChunkData] = []
    metrics: list[NormalizedMetricRecord] = []
    hidden_sheets: list[str] = []
    merged_count = 0
    formula_count = 0

    for sheet_name in wb_formulas.sheetnames:
        ws_f = wb_formulas[sheet_name]
        ws_v = wb_values[sheet_name]
        is_hidden = ws_f.sheet_state != "visible"
        if is_hidden:
            hidden_sheets.append(sheet_name)

        # Build merged-cell lookup so merged headers/facilities propagate to every cell in range
        merged_val_map: dict[tuple[int, int], Any] = {}
        for m_range in ws_f.merged_cells.ranges:
            merged_count += 1
            top_val = ws_v.cell(m_range.min_row, m_range.min_col).value
            if top_val is None:
                top_val = ws_f.cell(m_range.min_row, m_range.min_col).value
            for r in range(m_range.min_row, m_range.max_row + 1):
                for c in range(m_range.min_col, m_range.max_col + 1):
                    merged_val_map[(r, c)] = top_val

        sheet_lines: list[str] = []
        headers: list[str] = []
        for r_idx in range(1, ws_f.max_row + 1):
            row_vals: list[str] = []
            row_formula_notes: list[str] = []
            for c_idx in range(1, ws_f.max_column + 1):
                raw_f = ws_f.cell(r_idx, c_idx).value
                raw_v = ws_v.cell(r_idx, c_idx).value
                val = raw_v if raw_v is not None else merged_val_map.get((r_idx, c_idx), raw_f)
                if isinstance(raw_f, str) and raw_f.startswith("="):
                    formula_count += 1
                    col_letter = openpyxl.utils.get_column_letter(c_idx)
                    row_formula_notes.append(f"{sheet_name}!{col_letter}{r_idx}={raw_f}")
                row_vals.append(str(val).strip() if val is not None else "")

            if not any(row_vals):
                continue
            if r_idx == 1 or not headers:
                headers = row_vals
            line = " | ".join(v for v in row_vals if v)
            if row_formula_notes:
                line += f" [Formulas: {', '.join(row_formula_notes)}]"
            cell_ref = f"{file_path.name}#{sheet_name}!R{r_idx}"
            sheet_lines.append(line)

            metrics.extend(
                extract_metrics_from_text_block(
                    line,
                    page_or_cell_ref=cell_ref,
                    base_confidence=0.98 if not is_hidden else 0.94,
                )
            )

        if sheet_lines:
            chunks.append(
                ExtractedChunkData(
                    content=f"[Sheet: {sheet_name} | state={ws_f.sheet_state}]\n" + "\n".join(sheet_lines),
                    page_or_cell_ref=f"{file_path.name}#{sheet_name}",
                    metadata={"sheet_state": ws_f.sheet_state, "hidden": is_hidden},
                )
            )

    return UniversalParseResult(
        title=file_path.name,
        source_kind="excel",
        content_hash=_sha256_bytes(raw_bytes),
        chunks=chunks,
        metrics=metrics,
        extraction_metadata={
            "sheets_total": len(wb_formulas.sheetnames),
            "hidden_sheets": hidden_sheets,
            "merged_ranges": merged_count,
            "formulas_detected": formula_count,
        },
    )


def parse_docx(file_path: Path) -> UniversalParseResult:
    """Parse Word (.docx) paragraphs and nested tables with section/table cell references."""
    raw_bytes = file_path.read_bytes()
    document = docx.Document(io.BytesIO(raw_bytes))
    chunks: list[ExtractedChunkData] = []
    metrics: list[NormalizedMetricRecord] = []

    para_lines = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    if para_lines:
        para_text = "\n".join(para_lines)
        ref = f"{file_path.name}#Paragraphs"
        chunks.append(ExtractedChunkData(content=para_text, page_or_cell_ref=ref))
        metrics.extend(extract_metrics_from_text_block(para_text, page_or_cell_ref=ref, base_confidence=0.94))

    for t_idx, table in enumerate(document.tables, start=1):
        rows_text: list[str] = []
        for r_idx, row in enumerate(table.rows, start=1):
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            line = " | ".join(cells)
            rows_text.append(line)
            ref = f"{file_path.name}#Table{t_idx}!R{r_idx}"
            metrics.extend(extract_metrics_from_text_block(line, page_or_cell_ref=ref, base_confidence=0.95))
        if rows_text:
            chunks.append(
                ExtractedChunkData(
                    content=f"[Word Table {t_idx}]\n" + "\n".join(rows_text),
                    page_or_cell_ref=f"{file_path.name}#Table{t_idx}",
                )
            )

    return UniversalParseResult(
        title=file_path.name,
        source_kind="docx",
        content_hash=_sha256_bytes(raw_bytes),
        chunks=chunks,
        metrics=metrics,
        extraction_metadata={
            "paragraphs": len(para_lines),
            "tables": len(document.tables),
        },
    )


def parse_image_scan(file_path: Path) -> UniversalParseResult:
    """Parse standalone scanned invoice/document images via RapidOCR + Gemini Vision fallback."""
    raw_bytes = file_path.read_bytes()
    text, conf = _run_ocr_on_image_bytes(raw_bytes)
    ref = f"{file_path.name}#OCR"
    chunks = [ExtractedChunkData(content=text, page_or_cell_ref=ref, metadata={"ocr": True})] if text else []
    metrics = extract_metrics_from_text_block(text, page_or_cell_ref=ref, base_confidence=conf or 0.88) if text else []
    return UniversalParseResult(
        title=file_path.name,
        source_kind="image_ocr",
        content_hash=_sha256_bytes(raw_bytes),
        chunks=chunks,
        metrics=metrics,
        extraction_metadata={"ocr_confidence": round(conf, 3)},
    )


def parse_any_document(file_path: Path) -> UniversalParseResult:
    """Dispatch document to the appropriate universal parser by file extension."""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return parse_pdf(file_path)
    if ext in (".xlsx", ".xlsm"):
        return parse_excel(file_path)
    if ext == ".docx":
        return parse_docx(file_path)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".tiff"):
        return parse_image_scan(file_path)

    # Plain text / CSV / JSON fallback
    raw_bytes = file_path.read_bytes()
    text = raw_bytes.decode("utf-8", errors="replace")
    ref = f"{file_path.name}#L1"
    return UniversalParseResult(
        title=file_path.name,
        source_kind="text",
        content_hash=_sha256_bytes(raw_bytes),
        chunks=[ExtractedChunkData(content=text, page_or_cell_ref=ref)],
        metrics=extract_metrics_from_text_block(text, page_or_cell_ref=ref, base_confidence=0.92),
        extraction_metadata={"bytes": len(raw_bytes)},
    )


def parse_questionnaire_upload(file_bytes: bytes, filename: str) -> list[dict[str, str]]:
    """
    Parse CSV or XLSX questionnaires of 300-1,000+ rows WITHOUT relying on fixed column names.
    Semantically infers question text, code, framework, and category columns.
    """
    rows: list[list[str]] = []
    ext = Path(filename).suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            vals = [str(c).strip() if c is not None else "" for c in row]
            if any(vals):
                rows.append(vals)
    else:
        text = file_bytes.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text, newline=""))
        for row in reader:
            vals = [c.strip() for c in row]
            if any(vals):
                rows.append(vals)

    if not rows:
        return []

    headers = [h.lower() for h in rows[0]]
    data_rows = rows[1:] if len(rows) > 1 else rows

    def find_col(keywords: list[str], default_idx: int | None = None) -> int | None:
        for idx, h in enumerate(headers):
            if any(kw in h for kw in keywords):
                return idx
        return default_idx

    q_col = find_col(["question", "prompt", "disclosure", "indicator", "metric", "description", "requirement"])
    if q_col is None:
        # Pick the column with the longest average text length!
        col_count = max(len(r) for r in data_rows)
        avg_lens = []
        for c in range(col_count):
            lengths = [len(r[c]) for r in data_rows[:25] if c < len(r)]
            avg_lens.append((sum(lengths) / max(len(lengths), 1), c))
        q_col = max(avg_lens)[1]

    code_col = find_col(["code", "id", "ref", "number", "clause"])
    fw_col = find_col(["framework", "standard", "pillar", "taxonomy"])
    cat_col = find_col(["category", "topic", "theme", "section", "principle"])

    items: list[dict[str, str]] = []
    for idx, r in enumerate(data_rows, start=1):
        prompt = r[q_col] if q_col < len(r) else ""
        if len(prompt) < 4:
            continue
        code = (r[code_col] if code_col is not None and code_col < len(r) and r[code_col] else f"Q-{idx:03d}")
        fw = (r[fw_col] if fw_col is not None and fw_col < len(r) and r[fw_col] else "BRSR")
        cat = (r[cat_col] if cat_col is not None and cat_col < len(r) and r[cat_col] else "ESG")
        items.append(
            {
                "question_code": code[:64],
                "framework": fw[:64],
                "category": cat[:128],
                "prompt": prompt,
            }
        )
    return items

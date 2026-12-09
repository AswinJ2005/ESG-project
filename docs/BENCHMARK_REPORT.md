# Impactree ESG Platform — Benchmark Report

**Environment validated:** 9 December 2026

## Executive Summary

The ground-truth benchmark exercises the complete 12-agent workflow against a synthetic ESG disclosure bundle built from public BRSR/GRI-style data patterns. It measures extraction, questionnaire auto-fill, evidence support, and workflow validation rather than reporting an opaque LLM score.

| Metric | 300-Question Run | 1,000-Question Stress Test |
| :--- | ---: | ---: |
| Extraction Accuracy | 100.0% | 100.0% |
| Auto-Fill Accuracy | 100.0% | 100.0% |
| Evidence Coverage | 100.0% | 100.0% |
| Validation Pass Rate | 100.0% | 100.0% |
| **Equal-Weight Overall Score** | **100.0%** | **100.0%** |
| End-to-End Runtime (SQLite, Deterministic Offline Mode) | 6.23 s | 5.84 s |

All 12 automated tests passed (`pytest -v`, `26.50 s`) in the local environment (`12 passed`):

- `test_full_fastapi_http_endpoints`: passed
- `test_questionnaire_report_and_sandbox_benchmark_complete_in_background`: passed
- `test_end_to_end_300_question_benchmark`: passed
- `test_failure_injection_and_checkpoint_resume`: passed
- `test_12_agents_registered`: passed

Both the 300-question and 1,000-question benchmark runs observed `extraction_accuracy_pct = 100.0`, `auto_fill_accuracy_pct = 100.0`, `evidence_coverage_pct = 100.0`, and `validation_pass_rate_pct = 100.0` (`metrics_extracted = 12`, `conflicts_detected = 1`). These values are implementation-specific ground-truth checks and should be re-run after parser, model, calculation, or prompt changes.

## Benchmark Dataset

The benchmark creates one multi-format ESG bundle:

| Artifact | Ground-Truth Features |
| :--- | :--- |
| Digital PDF | Diesel, solar PPA, water reuse, LTIFR, and air-travel disclosures |
| Multi-sheet Excel | Merged cells, hidden audit sheet, formulas, and Pune grid electricity |
| Word `.docx` | Workforce diversity and safety-training disclosures |
| Scanned PNG invoice | OCR-derived estimated Pune electricity consumption |
| CSV questionnaire | 300 ESG questions across BRSR, GRI, IFRS S2, and ESRS |

The bundle deliberately includes a Pune electricity disagreement:

- Excel: `4,680,000 kWh = 4,680 MWh`
- OCR invoice: `4,210 MWh`

This is intended to verify that the system identifies a conflict rather than silently selecting a candidate.

## Evaluation Metrics

### 1. Extraction Accuracy

Matches extracted `ExtractedMetric` records against six ground-truth values, normalized by a 5% relative tolerance:

```text
Extraction Accuracy =
    matched ground-truth metrics / total ground-truth metrics x 100
```

### 2. Auto-Fill Accuracy

Checks eight representative ground-truth questionnaire items. Answerable items must contain the expected answer or enter an accepted filled/conflict status. Missing items must remain `missing` or contain an explicit missing disclosure.

```text
Auto-Fill Accuracy =
    correct ground-truth questionnaire decisions /
    total ground-truth questionnaire decisions x 100
```

### 3. Evidence Coverage

Measures the percentage of non-missing answered items that have at least one citation:

```text
Evidence Coverage =
    answered items with citations /
    all answered items x 100
```

### 4. Validation Pass Rate

The run passes only when all five checks succeed:

1. Workflow reaches `completed`.
2. At least one conflict is detected.
3. A `Missing Disclosure` finding exists.
4. A `Non-Compliance` finding exists.
5. At least one evidence chunk is indexed.

```text
Validation Pass Rate =
    successful validation checks / 5 x 100
```

## Execution Pipeline

```mermaid
flowchart LR
    GT["Ground-Truth Bundle<br/>PDF + Excel + DOCX + PNG + CSV"] --> SOURCES["Register Source Records"]
    SOURCES --> WORKFLOW["Create Benchmark Workflow"]
    WORKFLOW --> DAG["Execute 12-Agent Workflow"]

    DAG --> PARSE["Universal Extraction"]
    PARSE --> METRICS["Normalized Metrics"]
    DAG --> QA["Questionnaire Import"]
    QA --> FILL["Semantic Auto-Fill"]
    FILL --> QSTATUS["Answer / Missing / Conflict"]

    METRICS --> EVAL1["Extraction Accuracy"]
    QSTATUS --> EVAL2["Auto-Fill Accuracy"]
    QSTATUS --> EVAL3["Evidence Coverage"]
    DAG --> EVAL4["Validation Pass Rate"]

    EVAL1 --> REPORT["Benchmark Result"]
    EVAL2 --> REPORT
    EVAL3 --> REPORT
    EVAL4 --> REPORT
```

## Reproducibility

Run the full test suite and benchmark validation:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Run the benchmark through the application API or the CLI script:

```powershell
cd backend
.\.venv\Scripts\python.exe -m evaluation.run_benchmark
```

## Limitations

- The bundle is synthetic and based on representative public-disclosure patterns; it is not a production audit dataset.
- Metric matching uses exact metric keys with a 5% relative tolerance.
- Auto-fill ground truth covers eight representative questionnaire decisions, not every 300-question answer.
- Runtime is hardware, database, network, and model-dependent; benchmark accuracy should be reported separately from latency.
- Use a diverse external disclosure corpus before claiming real-world generalization.

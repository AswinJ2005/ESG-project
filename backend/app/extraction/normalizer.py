import re
from dataclasses import dataclass
from typing import Any

from pint import UnitRegistry

ureg = UnitRegistry()
# Define custom ESG domain aliases safely
for definition in [
    "tCO2e = 1000 * kg = tonne_co2e",
    "kgCO2e = 1 * kg = kg_co2e",
    "KL = 1000 * liter = kiloliter",
    "ML = 1000000 * liter = megaliter",
    "pkm = 1 * meter",
    "tkm = 1 * meter",
]:
    try:
        ureg.define(definition)
    except Exception:
        pass


METRIC_PATTERNS: list[tuple[str, list[str], str]] = [
    ("scope_1_emissions", ["scope 1", "scope-1", "direct ghg", "direct emissions"], "tCO2e"),
    ("scope_2_location_emissions", ["scope 2 location", "location-based", "location based"], "tCO2e"),
    ("scope_2_market_emissions", ["scope 2 market", "market-based", "market based"], "tCO2e"),
    ("scope_2_emissions", ["scope 2", "scope-2", "indirect ghg"], "tCO2e"),
    ("scope_3_emissions", ["scope 3", "scope-3", "value chain emissions"], "tCO2e"),
    ("grid_electricity", ["electricity", "grid power", "kwh", "mwh", "gwh"], "MWh"),
    ("renewable_electricity", ["solar", "wind", "renewable electricity", "renewable energy", "ppa", "i-rec", "green power"], "MWh"),
    ("diesel_combustion", ["diesel", "hsd", "dg set", "generator fuel"], "L"),
    ("natural_gas", ["natural gas", "png", "cng"], "m3"),
    ("water_withdrawal", ["water withdrawal", "water consumption", "freshwater", "groundwater"], "KL"),
    ("water_recycled", ["water recycled", "water reused", "zld", "zero liquid discharge", "wastewater recycled", "wastewater"], "%"),
    ("waste_diverted", ["waste diverted", "diverted from landfills", "from landfills", "waste recycled", "zero waste to landfill"], "%"),
    ("waste_generated", ["hazardous waste", "non-hazardous waste", "solid waste", "total waste", "e-waste"], "tonne"),
    ("ltifr", ["ltifr", "lost time injury"], "rate"),
    ("women_workforce", ["women representation", "women workforce", "women in workforce", "female workforce", "gender diversity", "women in the workforce"], "%"),
    ("training_hours", ["training hours", "learning hours", "volunteering hours"], "hours"),
    ("business_air_travel", ["air travel", "flight", "passenger-km", "pkm"], "pkm"),
    ("road_freight_hdv", ["freight", "logistics", "tkm", "tonne-km"], "tkm"),
]

UNIT_REGEX = re.compile(
    r"([-+]?\d[\d,]*(?:\.\d+)?)\s*"
    r"(GWh|MWh|kWh|MU|GJ|TJ|t\s*CO2e|MT\s*CO2e|kg\s*CO2e|tCO2e|kgCO2e|MTCO2e|KL|ML|m3|Litres|Liters|Litre|Liter|tonnes|tonne|MT|kg|pkm|tkm|hours|%|rate)(?=\s|$|[.,;)*])",
    re.IGNORECASE,
)
YEAR_REGEX = re.compile(r"\b(FY\s*20\d{2}(?:-\d{2,4})?|20\d{2})\b", re.IGNORECASE)


@dataclass
class NormalizedMetricRecord:
    metric_key: str
    raw_label: str
    value: float
    unit: str
    normalized_value: float
    normalized_unit: str
    reporting_year: str
    facility: str
    boundary: str
    data_quality: str
    page_or_cell_ref: str
    confidence: float


def infer_metric_key(label: str) -> str:
    low = label.lower()
    for key, keywords, _ in METRIC_PATTERNS:
        if any(kw in low for kw in keywords):
            return key
    slug = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    return slug[:64] or "esg_metric"


def normalize_unit_value(value: float, unit: str, metric_key: str) -> tuple[float, str]:
    u = unit.strip()
    u_low = re.sub(r"\s+", "", u.lower())
    if u_low == "kwh":
        return round(value / 1000.0, 6), "MWh"
    if u_low == "mwh":
        return round(value, 6), "MWh"
    if u_low in ("gwh", "mu"):
        return round(value * 1000.0, 6), "MWh"
    if u_low == "gj":
        return round(value * 0.277778, 6), "MWh"
    if u_low == "tj":
        return round(value * 277.778, 6), "MWh"
    if u_low in ("kl", "m3"):
        if "diesel" in metric_key or "fuel" in metric_key:
            return round(value * 1000.0, 6), "L"
        return round(value, 6), "KL"
    if u_low == "ml":
        return round(value * 1000.0, 6), "KL"
    if u_low in ("l", "litre", "liter", "litres", "liters"):
        return round(value, 6), "L"
    if u_low == "kgco2e":
        return round(value / 1000.0, 6), "tCO2e"
    if u_low in ("tco2e", "mtco2e"):
        return round(value, 6), "tCO2e"
    if u_low == "kg":
        return round(value / 1000.0, 6), "tonne"
    if u_low in ("tonne", "tonnes", "mt"):
        return round(value, 6), "tonne"
    return round(value, 6), u


def detect_facility(text: str, default_facility: str = "Corporate") -> str:
    low = text.lower()
    for candidate in ["Chennai", "Pune", "Bengaluru", "Bangalore", "Mumbai", "Hyderabad", "Delhi", "Gujarat", "Plant A", "Plant B"]:
        if candidate.lower() in low:
            return f"{candidate} Facility" if "plant" not in candidate.lower() else candidate
    return default_facility


def detect_year(text: str, default_year: str = "FY 2025-26") -> str:
    m = YEAR_REGEX.search(text)
    if m:
        return m.group(1).upper().replace("  ", " ")
    return default_year


def detect_data_quality(text: str) -> str:
    low = text.lower()
    if any(w in low for w in ["estimated", "estimate", "projected", "proxy", "extrapolated"]):
        return "estimated"
    return "actual"


def extract_metrics_from_text_block(
    text: str,
    page_or_cell_ref: str,
    default_year: str = "FY 2025-26",
    default_facility: str = "Corporate",
    base_confidence: float = 0.92,
) -> list[NormalizedMetricRecord]:
    """Extract normalized ESG metrics from text lines or table cells with line-context fallback."""
    records: list[NormalizedMetricRecord] = []
    lines = text.splitlines()
    prev_line = ""
    for idx, line in enumerate(lines):
        line_clean = line.strip()
        if not line_clean or len(line_clean) < 3:
            continue
        matches = list(UNIT_REGEX.finditer(line_clean))
        if not matches:
            prev_line = line_clean
            continue

        next_1 = lines[idx + 1].strip() if (idx + 1 < len(lines) and len(lines[idx + 1].strip()) < 70) else ""
        next_2 = lines[idx + 2].strip() if (idx + 2 < len(lines) and len(lines[idx + 2].strip()) < 50) else ""
        next_phrase = f"{next_1} {next_2}".strip()

        # In PDF cards, "11,483 tCO2e *" is often immediately followed by "Scope 1\nemissions"
        line_without_val = re.sub(UNIT_REGEX, "", line_clean).strip(" *-|")
        has_alpha = any(c.isalpha() for c in line_without_val)

        # Skip multi-column bare KPI number rows (e.g. "99% 81.8%") whose labels below
        # are interleaved across visual columns; clean full-sentence disclosures give unambiguous labels.
        if not has_alpha and len(matches) > 1:
            prev_line = line_clean
            continue

        if not has_alpha and next_phrase and any(k in next_phrase.lower() for k in ["scope", "emission", "water", "energy", "electricity", "waste", "women", "ltifr"]):
            context_text = f"{line_clean} {next_phrase}".strip()
        elif not has_alpha and prev_line:
            context_text = f"{prev_line} {line_clean}".strip()
        elif len(matches) == 1 and next_1 and not line_clean.endswith((".", "!", "?", ";")) and not UNIT_REGEX.search(next_1):
            parts = [line_clean, next_1]
            if not next_1.endswith((".", "!", "?", ";")) and next_2 and not UNIT_REGEX.search(next_2):
                parts.append(next_2)
            context_text = " ".join(parts).strip()
        else:
            context_text = line_clean
        prev_line = line_clean

        # Skip noisy bare percentages that lack any meaningful ESG label
        if not any(c.isalpha() for c in context_text):
            continue

        facility = detect_facility(context_text, default_facility)
        year = detect_year(context_text, default_year)
        quality = detect_data_quality(context_text)
        base_metric_key = infer_metric_key(context_text)
        if re.fullmatch(r"[\d_]+", base_metric_key):
            continue

        known_keys = {k for k, _, _ in METRIC_PATTERNS}
        for m_idx, m in enumerate(matches):
            raw_num = m.group(1).replace(",", "")
            try:
                val = float(raw_num)
            except ValueError:
                continue
            unit = m.group(2)

            if len(matches) > 1:
                seg_start = matches[m_idx - 1].end() if m_idx > 0 else 0
                seg_end = matches[m_idx + 1].start() if (m_idx + 1 < len(matches)) else len(context_text)
                local_slice = context_text[seg_start:seg_end]
                rel_pos = m.start() - seg_start
                # Further narrow along sentence/bullet boundaries (e.g. ". " or " • ") if present
                left_bound = max((local_slice.rfind(sep, 0, rel_pos) for sep in (". ", "; ", "• ")), default=-1)
                if left_bound != -1:
                    local_slice = local_slice[left_bound + 2 :]
                    rel_pos -= left_bound + 2
                right_cands = [local_slice.find(sep, rel_pos) for sep in (". ", "; ", "• ")]
                right_cands = [p for p in right_cands if p != -1]
                if right_cands:
                    local_slice = local_slice[: min(right_cands)]
                local_ctx = local_slice.strip(" .;,•") or context_text
                metric_key = infer_metric_key(local_ctx)
            else:
                local_ctx = context_text
                metric_key = base_metric_key

            # Never confuse percentage ratios (e.g., "81.8% renewable share" or "90% reduction target")
            # with physical electricity (MWh) or emissions (tCO2e)
            if unit == "%":
                if metric_key in ("grid_electricity", "renewable_electricity"):
                    low_ctx = local_ctx.lower()
                    if any(k in low_ctx for k in ("renewable", "solar", "wind", "re100", "clean electricity", "green power", "i-rec", "ppa")):
                        metric_key = "renewable_electricity_share"
                    else:
                        continue
                elif metric_key in ("scope_1_emissions", "scope_2_location_emissions", "scope_2_market_emissions", "scope_2_emissions", "scope_3_emissions"):
                    metric_key = "emissions_reduction_target"
                elif metric_key not in known_keys:
                    continue
            # Ensure electricity metric doesn't accidentally label hours/rates
            if unit.lower() in ("hours", "rate") and metric_key == "grid_electricity":
                metric_key = "training_hours" if unit.lower() == "hours" else "ltifr"
            norm_val, norm_unit = normalize_unit_value(val, unit, metric_key)
            records.append(
                NormalizedMetricRecord(
                    metric_key=metric_key,
                    raw_label=local_ctx[:180],
                    value=val,
                    unit=unit,
                    normalized_value=norm_val,
                    normalized_unit=norm_unit,
                    reporting_year=year,
                    facility=facility,
                    boundary="Operational Control",
                    data_quality=quality,
                    page_or_cell_ref=page_or_cell_ref,
                    confidence=round(base_confidence - (0.04 if quality == "estimated" else 0.0), 3),
                )
            )
    return records

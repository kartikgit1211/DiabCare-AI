"""Extract structured lab parameters, units, reference ranges, flags, and metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from blood_analysis.analyzer import load_parameters_catalog
from blood_analysis.units import convert_parameter_value

_UNIT_PATTERN = (
    r"(%|mmol/mol|mmol/L|mg/dL|umol/L|µmol/L|mL/min/1\.73\s*m2|mL/min|g/dL|gm/dL|mg/g)"
)
_RANGE_PATTERN = r"((?:<|<=|>|>=)?\s*\d+(?:\.\d+)?\s*(?:[-–to]+\s*\d+(?:\.\d+)?)?)"


@dataclass
class ExtractedParameter:
    """Extracted parameter candidate awaiting mandatory patient verification."""

    param_key: str
    display_name: str
    raw_label: str
    extracted_value: float
    unit: str
    reference_range: str | None
    flag: str | None  # "H" | "L" | None
    source: str       # "digital" | "ocr"
    confidence: float # 0.0 - 100.0
    plausible: bool
    plausibility_note: str | None
    bbox: tuple[int, int, int, int] | None = None
    page_index: int = 0


@dataclass
class ReportExtractionResult:
    """Complete extraction output for a blood report."""

    report_date: str | None
    lab_name: str | None
    extracted_patient_name: str | None  # Used for mismatch warning ONLY; never stored
    parameters: list[ExtractedParameter]
    warnings: list[str]


def _match_canonical_parameter(text_lower: str, catalog: dict[str, Any]) -> tuple[str, str] | None:
    """Match longest synonym in parameters.json against lowercased text."""
    best_match: tuple[int, str, str] | None = None
    for key, meta in catalog["parameters"].items():
        for syn in meta["synonyms"]:
            pattern = rf"(?<![a-z0-9]){re.escape(syn.lower())}(?![a-z0-9])"
            if re.search(pattern, text_lower):
                if best_match is None or len(syn) > best_match[0]:
                    best_match = (len(syn), key, syn)
    if best_match is None:
        return None
    return best_match[1], best_match[2]


def check_plausibility(
    param_key: str, value: float, unit: str | None, catalog: dict[str, Any]
) -> tuple[bool, str | None]:
    """Validate extracted number against physiological plausibility bounds in canonical units."""
    meta = catalog["parameters"].get(param_key)
    if not meta:
        return True, None
    canon_unit = meta["canonical_unit"]
    check_val = float(value)
    if unit and canon_unit:
        try:
            check_val, _ = convert_parameter_value(param_key, check_val, unit, canon_unit)
        except ValueError:
            pass
    low, high = meta["plausible_range"]
    if check_val < low or check_val > high:
        return (
            False,
            f"Implausible value ({value} {unit or canon_unit}; expected {low}–{high} {canon_unit}). Please verify.",
        )
    return True, None


def _extract_metadata(lines: list[str]) -> tuple[str | None, str | None, str | None]:
    report_date = None
    lab_name = None
    patient_name = None

    for line in lines[:25]:
        low = line.lower()
        if lab_name is None and any(
            kw in low for kw in ("diagnostics", "laboratory", "pathology", "labs", "hospital", "clinic")
        ):
            lab_name = line.strip()[:150]
        if report_date is None:
            m_date = re.search(
                r"(?:date|reported|collected)\s*[:\-]?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{4}-\d{2}-\d{2})",
                line,
                re.IGNORECASE,
            )
            if m_date:
                report_date = m_date.group(1)
        if patient_name is None:
            m_name = re.search(
                r"(?:patient\s*name|name)\s*[:\-]\s*([A-Za-z][A-Za-z\s\.]{1,60})",
                line,
                re.IGNORECASE,
            )
            if m_name:
                candidate = re.split(r"\s{2,}|age|sex|gender|id\b", m_name.group(1), flags=re.I)[0]
                patient_name = candidate.strip(" .:-")
    return report_date, lab_name, patient_name


def _parse_line_for_parameter(
    line_text: str,
    catalog: dict[str, Any],
    source: str,
    confidence: float,
    bbox: tuple[int, int, int, int] | None = None,
    page_index: int = 0,
) -> ExtractedParameter | None:
    matched = _match_canonical_parameter(line_text.lower(), catalog)
    if matched is None:
        return None
    param_key, syn = matched
    meta = catalog["parameters"][param_key]

    # Look after the matched label for numeric value, optional flag, unit, and ref range
    idx = line_text.lower().find(syn.lower())
    tail = line_text[idx + len(syn) :]
    val_match = re.search(r"[:\-\s]*([+-]?\d+(?:\.\d+)?)", tail)
    if not val_match:
        return None

    value = float(val_match.group(1))
    after_val = tail[val_match.end() :]

    unit_match = re.search(_UNIT_PATTERN, after_val, re.IGNORECASE)
    unit = unit_match.group(1) if unit_match else meta["canonical_unit"]

    flag_match = re.search(r"(?<![A-Za-z])(H|L|HIGH|LOW)(?![A-Za-z])", after_val, re.IGNORECASE)
    flag = None
    if flag_match:
        flag = "H" if flag_match.group(1).upper().startswith("H") else "L"

    ref_search_area = after_val[unit_match.end() :] if unit_match else after_val
    range_match = re.search(_RANGE_PATTERN, ref_search_area)
    ref_range = range_match.group(1).strip() if range_match else None

    plausible, plaus_note = check_plausibility(param_key, value, unit, catalog)

    return ExtractedParameter(
        param_key=param_key,
        display_name=meta["display_name"],
        raw_label=syn,
        extracted_value=value,
        unit=unit,
        reference_range=ref_range,
        flag=flag,
        source=source,
        confidence=confidence,
        plausible=plausible,
        plausibility_note=plaus_note,
        bbox=bbox,
        page_index=page_index,
    )


def extract_report_parameters(
    digital_lines: list[str] | None = None,
    tables: list[list[list[str]]] | None = None,
    ocr_lines_by_page: list[list[dict]] | None = None,
    catalog: dict[str, Any] | None = None,
) -> ReportExtractionResult:
    """Extract canonical lab parameters from digital tables/lines and/or OCR lines."""
    catalog = catalog or load_parameters_catalog()
    found: dict[str, ExtractedParameter] = {}
    warnings: list[str] = []

    all_text_lines: list[str] = list(digital_lines or [])
    if ocr_lines_by_page:
        for page_lines in ocr_lines_by_page:
            all_text_lines.extend(item["text"] for item in page_lines)

    report_date, lab_name, patient_name = _extract_metadata(all_text_lines)

    # 1. Digital tables first (highest structural accuracy)
    for table in tables or []:
        for row in table:
            joined = " ".join(cell for cell in row if cell)
            parsed = _parse_line_for_parameter(joined, catalog, source="digital", confidence=98.0)
            if parsed and parsed.param_key not in found:
                found[parsed.param_key] = parsed

    # 2. Digital text lines
    for line in digital_lines or []:
        parsed = _parse_line_for_parameter(line, catalog, source="digital", confidence=95.0)
        if parsed and parsed.param_key not in found:
            found[parsed.param_key] = parsed

    # 3. OCR lines (with bbox and Tesseract confidence)
    for page_idx, page_lines in enumerate(ocr_lines_by_page or []):
        for item in page_lines:
            parsed = _parse_line_for_parameter(
                item["text"],
                catalog,
                source="ocr",
                confidence=float(item.get("confidence", 0.0)),
                bbox=item.get("bbox"),
                page_index=page_idx,
            )
            if parsed and parsed.param_key not in found:
                found[parsed.param_key] = parsed

    for item in found.values():
        if not item.plausible and item.plausibility_note:
            warnings.append(f"{item.display_name}: {item.plausibility_note}")

    return ReportExtractionResult(
        report_date=report_date,
        lab_name=lab_name,
        extracted_patient_name=patient_name,
        parameters=list(found.values()),
        warnings=warnings,
    )

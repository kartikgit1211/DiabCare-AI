"""Clinical threshold interpretation engine running exclusively on patient-verified values."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blood_analysis.units import convert_parameter_value

PARAMETERS_PATH = Path(__file__).resolve().parent / "parameters.json"


def load_parameters_catalog() -> dict[str, Any]:
    """Load canonical parameters, synonyms, plausible ranges, and citations."""
    return json.loads(PARAMETERS_PATH.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class ParameterInterpretation:
    """Screening interpretation for one verified blood/urine parameter."""

    param_key: str
    display_name: str
    verified_value: float | None
    canonical_unit: str
    status: str  # "normal" | "borderline" | "abnormal" | "insufficient"
    explanation: str
    citation: str


def _parse_lab_range(ref_range: str | None) -> tuple[float | None, float | None]:
    """Parse common lab reference range formats like '70 - 100', '< 200', '>= 40'."""
    if not ref_range:
        return None, None
    cleaned = ref_range.strip().replace(",", "")
    between = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
    if between:
        return float(between.group(1)), float(between.group(2))
    upper = re.match(r"^(?:<|<=|up to)\s*(\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
    if upper:
        return None, float(upper.group(1))
    lower = re.match(r"^(?:>|>=)\s*(\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
    if lower:
        return float(lower.group(1)), None
    return None, None


def interpret_parameter(
    param_key: str,
    verified_value: float | None,
    unit: str | None = None,
    lab_reference_range: str | None = None,
    is_ogtt_2hr: bool = False,
    catalog: dict[str, Any] | None = None,
) -> ParameterInterpretation:
    """
    Interpret a single patient-verified laboratory value using documented clinical thresholds.

    Always frames findings as screening indicators, never a clinical diagnosis.
    """
    catalog = catalog or load_parameters_catalog()
    meta = catalog["parameters"].get(param_key, {})
    display = meta.get("display_name", param_key)
    canon_unit = meta.get("canonical_unit", unit or "")
    citations = catalog["citations"]

    if verified_value is None:
        return ParameterInterpretation(
            param_key=param_key,
            display_name=display,
            verified_value=None,
            canonical_unit=canon_unit,
            status="insufficient",
            explanation="No verified value available for this parameter.",
            citation="N/A",
        )

    val = float(verified_value)
    if unit and canon_unit:
        try:
            val, _ = convert_parameter_value(param_key, val, unit, canon_unit)
        except ValueError:
            pass

    # 1. ADA Glycemic Categories (Standards of Care 2024/2025)
    if param_key == "hba1c":
        if val < 5.7:
            return ParameterInterpretation(
                param_key, display, val, "%", "normal",
                "HbA1c is below 5.7% (normal screening range). Note: HbA1c can be unreliable in anemia, hemoglobin variants, recent transfusion, pregnancy, or advanced kidney disease.",
                citations["glycemic"],
            )
        if val < 6.5:
            return ParameterInterpretation(
                param_key, display, val, "%", "borderline",
                "HbA1c 5.7%–6.4% falls in the prediabetes screening indicator range. Confirmatory testing and lifestyle counselling with a physician are recommended.",
                citations["glycemic"],
            )
        return ParameterInterpretation(
            param_key, display, val, "%", "abnormal",
            "HbA1c ≥ 6.5% is a diabetes-range screening indicator. Formal diagnosis requires clinical evaluation and confirmatory testing unless unequivocal hyperglycemia is present.",
            citations["glycemic"],
        )

    if param_key == "fasting_glucose":
        if val < 100.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "normal",
                "Fasting glucose < 100 mg/dL is within the normal screening range.",
                citations["glycemic"],
            )
        if val < 126.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "borderline",
                "Fasting glucose 100–125 mg/dL falls in the impaired fasting glucose (prediabetes) screening indicator range.",
                citations["glycemic"],
            )
        return ParameterInterpretation(
            param_key, display, val, "mg/dL", "abnormal",
            "Fasting glucose ≥ 126 mg/dL is a diabetes-range screening indicator; confirmatory testing with a clinician is recommended.",
            citations["glycemic"],
        )

    if param_key == "postprandial_glucose":
        if not is_ogtt_2hr:
            if val < 140.0:
                status = "normal"
            elif val < 200.0:
                status = "borderline"
            else:
                status = "abnormal"
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", status,
                "Postprandial blood sugar is a helpful monitoring indicator, but it is NOT a formal ADA diagnostic criterion unless measured as a standardized 2-hour 75 g OGTT.",
                citations["glycemic"],
            )
        if val < 140.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "normal",
                "2-hour 75 g OGTT < 140 mg/dL is within the normal screening range.",
                citations["glycemic"],
            )
        if val < 200.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "borderline",
                "2-hour 75 g OGTT 140–199 mg/dL falls in the impaired glucose tolerance (prediabetes) screening indicator range.",
                citations["glycemic"],
            )
        return ParameterInterpretation(
            param_key, display, val, "mg/dL", "abnormal",
            "2-hour 75 g OGTT ≥ 200 mg/dL is a diabetes-range screening indicator; confirmatory clinical evaluation is recommended.",
            citations["glycemic"],
        )

    if param_key == "random_glucose":
        if val >= 200.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "abnormal",
                "Random glucose ≥ 200 mg/dL is an elevated screening indicator; with classic hyperglycemic symptoms it meets ADA criteria and requires prompt physician review.",
                citations["glycemic"],
            )
        if val >= 140.0:
            return ParameterInterpretation(
                param_key, display, val, "mg/dL", "borderline",
                "Random glucose 140–199 mg/dL may warrant fasting glucose or HbA1c screening depending on meal timing.",
                citations["glycemic"],
            )
        return ParameterInterpretation(
            param_key, display, val, "mg/dL", "normal",
            "Random glucose < 140 mg/dL (non-diagnostic alone; confirm with fasting glucose or HbA1c if symptomatic).",
            citations["glycemic"],
        )

    # 2. KDIGO Kidney Categories
    if param_key == "egfr":
        if val >= 90.0:
            return ParameterInterpretation(param_key, display, val, "mL/min/1.73m2", "normal", "KDIGO G1 (≥ 90): Normal or high eGFR.", citations["kidney"])
        if val >= 60.0:
            return ParameterInterpretation(param_key, display, val, "mL/min/1.73m2", "borderline", "KDIGO G2 (60–89): Mildly decreased eGFR relative to young adult reference; interpret alongside urine albumin.", citations["kidney"])
        if val >= 45.0:
            return ParameterInterpretation(param_key, display, val, "mL/min/1.73m2", "abnormal", "KDIGO G3a (45–59): Mildly to moderately decreased eGFR; clinician evaluation recommended.", citations["kidney"])
        if val >= 30.0:
            return ParameterInterpretation(param_key, display, val, "mL/min/1.73m2", "abnormal", "KDIGO G3b (30–44): Moderately to severely decreased eGFR; prompt clinician review recommended.", citations["kidney"])
        return ParameterInterpretation(param_key, display, val, "mL/min/1.73m2", "abnormal", "KDIGO G4/G5 (< 30): Severely decreased kidney function indicator; urgent specialist/physician evaluation recommended.", citations["kidney"])

    if param_key == "urine_acr":
        if val < 30.0:
            return ParameterInterpretation(param_key, display, val, "mg/g", "normal", "KDIGO A1 (< 30 mg/g): Normal to mildly increased urine albumin-to-creatinine ratio.", citations["kidney"])
        if val <= 300.0:
            return ParameterInterpretation(param_key, display, val, "mg/g", "borderline", "KDIGO A2 (30–300 mg/g): Moderately increased albuminuria indicator; repeat confirmation recommended.", citations["kidney"])
        return ParameterInterpretation(param_key, display, val, "mg/g", "abnormal", "KDIGO A3 (> 300 mg/g): Severely increased albuminuria indicator; physician review recommended.", citations["kidney"])

    # 3. Lab reference range first for lipids, creatinine, BUN, hemoglobin; cited fallback if absent
    low, high = _parse_lab_range(lab_reference_range)
    if low is not None or high is not None:
        if (low is not None and val < low) or (high is not None and val > high):
            return ParameterInterpretation(
                param_key, display, val, canon_unit, "abnormal",
                f"Outside lab reference range ({lab_reference_range}). Discuss with your physician.",
                "Laboratory-supplied reference range",
            )
        return ParameterInterpretation(
            param_key, display, val, canon_unit, "normal",
            f"Within lab reference range ({lab_reference_range}).",
            "Laboratory-supplied reference range",
        )

    # Cited fallbacks
    if param_key in ("total_cholesterol", "ldl_cholesterol", "triglycerides"):
        norm_max = float(meta["fallback_normal_max"])
        bord_max = float(meta["fallback_borderline_max"])
        if val < norm_max:
            return ParameterInterpretation(param_key, display, val, "mg/dL", "normal", f"Below fallback threshold ({norm_max} mg/dL).", citations["lipids_fallback"])
        if val <= bord_max:
            return ParameterInterpretation(param_key, display, val, "mg/dL", "borderline", f"Borderline elevated ({norm_max}–{bord_max} mg/dL fallback range).", citations["lipids_fallback"])
        return ParameterInterpretation(param_key, display, val, "mg/dL", "abnormal", f"Elevated (> {bord_max} mg/dL fallback threshold).", citations["lipids_fallback"])

    if param_key == "hdl_cholesterol":
        min_ok = float(meta["fallback_normal_min"])
        if val >= min_ok:
            return ParameterInterpretation(param_key, display, val, "mg/dL", "normal", f"HDL ≥ {min_ok} mg/dL (fallback threshold).", citations["lipids_fallback"])
        return ParameterInterpretation(param_key, display, val, "mg/dL", "borderline", f"Low HDL (< {min_ok} mg/dL fallback threshold).", citations["lipids_fallback"])

    if param_key in ("serum_creatinine", "bun", "hemoglobin"):
        fb_low, fb_high = meta["fallback_range"]
        cit = citations["cbc_fallback"] if param_key == "hemoglobin" else "Standard adult clinical reference fallback (verify against lab-specific range)."
        if val < fb_low or val > fb_high:
            extra = " Note: Low hemoglobin (anemia) can distort HbA1c accuracy." if param_key == "hemoglobin" and val < fb_low else ""
            return ParameterInterpretation(param_key, display, val, canon_unit, "abnormal", f"Outside fallback reference range ({fb_low}–{fb_high} {canon_unit}).{extra}", cit)
        return ParameterInterpretation(param_key, display, val, canon_unit, "normal", f"Within fallback reference range ({fb_low}–{fb_high} {canon_unit}).", cit)

    return ParameterInterpretation(param_key, display, val, canon_unit, "insufficient", "No documented threshold available.", "N/A")


def analyze_verified_parameters(
    verified_rows: list[dict[str, Any]],
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full screening interpretation over verified blood report parameters."""
    catalog = catalog or load_parameters_catalog()
    interpretations = [
        interpret_parameter(
            param_key=row["param_key"],
            verified_value=row.get("verified_value"),
            unit=row.get("unit"),
            lab_reference_range=row.get("reference_range"),
            is_ogtt_2hr=bool(row.get("is_ogtt_2hr", False)),
            catalog=catalog,
        )
        for row in verified_rows
    ]

    notes = [
        "All findings are screening indicators only — NOT a medical diagnosis. Confirmation with a qualified physician and repeat testing is normally required.",
        "HbA1c can be unreliable in anemia, hemoglobin variants, recent blood transfusion, pregnancy, and chronic kidney disease.",
        "Postprandial blood glucose is NOT a formal diagnostic criterion unless obtained as a standardized 2-hour 75 g OGTT.",
    ]

    return {
        "parameters": [item.__dict__ for item in interpretations],
        "clinical_notes": notes,
    }

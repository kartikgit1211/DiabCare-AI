"""Bidirectional clinical chemistry unit conversions with primary citations."""

from __future__ import annotations

# Conversion factors verified against AMA Manual of Style / JAMA SI reference tables:
# - Glucose: mg/dL * 0.0555 = mmol/L (molar mass 180.16 g/mol -> 1/18.016 ≈ 0.0555)
# - Cholesterol (Total, HDL, LDL): mg/dL * 0.0259 = mmol/L (1/38.67 ≈ 0.0259)
# - Triglycerides: mg/dL * 0.0113 = mmol/L (1/88.57 ≈ 0.0113)
# - Creatinine: mg/dL * 88.40 = umol/L (10000 / 113.12 ≈ 88.40)
# - HbA1c: IFCC mmol/mol = (NGSP % - 2.15) * 10.929 (NGSP/IFCC master equation)

GLUCOSE_MGDL_TO_MMOLL = 0.0555
CHOLESTEROL_MGDL_TO_MMOLL = 0.0259
TRIGLYCERIDES_MGDL_TO_MMOLL = 0.0113
CREATININE_MGDL_TO_UMOLL = 88.40
HBA1C_SLOPE = 10.929
HBA1C_INTERCEPT = 2.15


def _norm_unit(unit: str | None) -> str:
    if not unit:
        return ""
    return unit.strip().lower().replace("µ", "u").replace(" ", "")


def convert_parameter_value(
    param_key: str, value: float, from_unit: str | None, to_unit: str
) -> tuple[float, str]:
    """Convert value between conventional and SI units for supported analytes."""
    src = _norm_unit(from_unit)
    dst = _norm_unit(to_unit)

    if not src or src == dst:
        return float(value), to_unit

    if param_key in ("fasting_glucose", "postprandial_glucose", "random_glucose"):
        if src == "mg/dl" and dst == "mmol/l":
            return round(value * GLUCOSE_MGDL_TO_MMOLL, 4), "mmol/L"
        if src == "mmol/l" and dst == "mg/dl":
            return round(value / GLUCOSE_MGDL_TO_MMOLL, 2), "mg/dL"

    if param_key in ("total_cholesterol", "hdl_cholesterol", "ldl_cholesterol"):
        if src == "mg/dl" and dst == "mmol/l":
            return round(value * CHOLESTEROL_MGDL_TO_MMOLL, 4), "mmol/L"
        if src == "mmol/l" and dst == "mg/dl":
            return round(value / CHOLESTEROL_MGDL_TO_MMOLL, 2), "mg/dL"

    if param_key == "triglycerides":
        if src == "mg/dl" and dst == "mmol/l":
            return round(value * TRIGLYCERIDES_MGDL_TO_MMOLL, 4), "mmol/L"
        if src == "mmol/l" and dst == "mg/dl":
            return round(value / TRIGLYCERIDES_MGDL_TO_MMOLL, 2), "mg/dL"

    if param_key == "serum_creatinine":
        if src == "mg/dl" and dst == "umol/l":
            return round(value * CREATININE_MGDL_TO_UMOLL, 2), "umol/L"
        if src == "umol/l" and dst == "mg/dl":
            return round(value / CREATININE_MGDL_TO_UMOLL, 3), "mg/dL"

    if param_key == "hba1c":
        if src == "%" and dst == "mmol/mol":
            return round((value - HBA1C_INTERCEPT) * HBA1C_SLOPE, 2), "mmol/mol"
        if src == "mmol/mol" and dst == "%":
            return round((value / HBA1C_SLOPE) + HBA1C_INTERCEPT, 2), "%"

    if param_key == "hemoglobin" and src in ("g/dl", "gm/dl") and dst in ("g/dl", "gm/dl"):
        return float(value), "g/dL"

    if param_key == "egfr" and dst.startswith("ml/min"):
        return float(value), "mL/min/1.73m2"

    raise ValueError(f"Unsupported unit conversion for {param_key}: '{from_unit}' -> '{to_unit}'.")

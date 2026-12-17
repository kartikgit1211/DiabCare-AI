"""Patient health trend extraction, small-sample suppression, and same-eye progression."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.models.blood import BloodReport
from app.models.retinal import RetinalImage
from app.models.screening import ScreeningAssessment
from blood_analysis.units import convert_parameter_value


def _in_date_window(dt: datetime, start: date | None, end: date | None) -> bool:
    d = dt.date()
    if start and d < start:
        return False
    if end and d > end:
        return False
    return True


def build_patient_trends(
    patient_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """
    Build time-series data strictly for patient_id with clinical guardrails:
    - Never draw trend lines with < 2 points (`show_trend_line: false`).
    - Compare retinal progression strictly within the same eye side (left vs right).
    - Include natural laboratory variation disclaimer.
    """
    reports = (
        BloodReport.query.filter_by(patient_id=patient_id, status="verified")
        .order_by(BloodReport.verified_at.asc(), BloodReport.created_at.asc())
        .all()
    )

    series: dict[str, list[dict[str, Any]]] = {
        "hba1c": [],
        "fasting_glucose": [],
        "postprandial_glucose": [],
        "egfr": [],
    }
    canon_units = {
        "hba1c": "%",
        "fasting_glucose": "mg/dL",
        "postprandial_glucose": "mg/dL",
        "egfr": "mL/min/1.73m2",
    }

    for rep in reports:
        ts = rep.verified_at or rep.created_at
        if not _in_date_window(ts, start_date, end_date):
            continue
        for param in rep.parameters:
            if param.param_key in series and param.verified_value is not None:
                val = float(param.verified_value)
                try:
                    val, _ = convert_parameter_value(
                        param.param_key, val, param.unit, canon_units[param.param_key]
                    )
                except ValueError:
                    pass
                series[param.param_key].append(
                    {"date": ts.strftime("%Y-%m-%d"), "value": round(val, 2)}
                )

    retinal_imgs = (
        RetinalImage.query.filter_by(patient_id=patient_id)
        .order_by(RetinalImage.created_at.asc())
        .all()
    )
    retinal_by_eye: dict[str, list[dict[str, Any]]] = {"left": [], "right": []}
    for img in retinal_imgs:
        if not _in_date_window(img.created_at, start_date, end_date):
            continue
        if img.prediction and img.prediction.outcome == "graded" and img.prediction.predicted_grade is not None:
            retinal_by_eye.setdefault(img.eye_side, []).append(
                {
                    "date": img.created_at.strftime("%Y-%m-%d"),
                    "grade": int(img.prediction.predicted_grade),
                    "grade_name": img.prediction.grade_name,
                }
            )

    progression_flags: dict[str, str | None] = {"left": None, "right": None}
    for eye in ("left", "right"):
        pts = retinal_by_eye.get(eye, [])
        if len(pts) >= 2:
            prev_g, curr_g = pts[-2]["grade"], pts[-1]["grade"]
            if curr_g > prev_g:
                progression_flags[eye] = f"{eye.upper()} eye grade increased from {prev_g} to {curr_g}."
            elif curr_g < prev_g:
                progression_flags[eye] = f"{eye.upper()} eye grade decreased from {prev_g} to {curr_g}."
            else:
                progression_flags[eye] = f"{eye.upper()} eye grade stable at {curr_g}."

    stages = (
        ScreeningAssessment.query.filter_by(patient_id=patient_id)
        .order_by(ScreeningAssessment.created_at.asc())
        .all()
    )
    stage_history = [
        {"date": s.created_at.strftime("%Y-%m-%d"), "stage": s.stage, "title": s.stage_title}
        for s in stages
        if _in_date_window(s.created_at, start_date, end_date)
    ]

    return {
        "blood_series": {
            key: {
                "points": pts,
                "show_trend_line": len(pts) >= 2,
                "unit": canon_units[key],
            }
            for key, pts in series.items()
        },
        "retinal_by_eye": retinal_by_eye,
        "retinal_progression_flags": progression_flags,
        "stage_history": {
            "points": stage_history,
            "show_trend_line": len(stage_history) >= 2,
        },
        "variation_note": (
            "Individual blood readings fluctuate naturally due to hydration, diet, lab assay variation, and timing. "
            "Small changes should not be over-interpreted without a clinician; trend lines are shown only when at least 2 readings exist."
        ),
    }

"""Service bridging patient records, IDRS questionnaire, and five-level priority evaluation."""

from __future__ import annotations

import json
from typing import Any

from app.extensions import db
from app.models.blood import BloodReport
from app.models.retinal import RetinalImage
from app.models.screening import ScreeningAssessment
from app.models.user import User
from app.services.audit import log_event
from blood_analysis.units import convert_parameter_value
from screening.engine import ScreeningInputs, evaluate_screening_priority
from screening.idrs import compute_idrs


def _latest_verified_blood_values(patient_id: int) -> dict[str, float]:
    reports = (
        BloodReport.query.filter_by(patient_id=patient_id, status="verified")
        .order_by(BloodReport.verified_at.desc(), BloodReport.created_at.desc())
        .all()
    )
    values: dict[str, float] = {}
    for rep in reports:
        for param in rep.parameters:
            if param.verified_value is None:
                continue
            key = param.param_key
            if key == "postprandial_glucose" and not param.is_ogtt_2hr:
                # Non-OGTT postprandial glucose is not a formal ADA diagnostic input
                continue
            target_key = "ogtt_2hr_glucose" if key == "postprandial_glucose" else key
            if target_key in values:
                continue
            val = float(param.verified_value)
            canon_map = {
                "hba1c": "%",
                "fasting_glucose": "mg/dL",
                "postprandial_glucose": "mg/dL",
                "random_glucose": "mg/dL",
                "egfr": "mL/min/1.73m2",
                "urine_acr": "mg/g",
            }
            if key in canon_map and param.unit:
                try:
                    val, _ = convert_parameter_value(key, val, param.unit, canon_map[key])
                except ValueError:
                    pass
            values[target_key] = val
    return values


def _latest_retinal_status(patient_id: int) -> tuple[int | None, str | None]:
    img = (
        RetinalImage.query.filter_by(patient_id=patient_id)
        .order_by(RetinalImage.created_at.desc())
        .first()
    )
    if img is None or img.prediction is None:
        return None, None
    return img.prediction.predicted_grade, img.prediction.outcome


def run_patient_screening_assessment(
    patient: User,
    classic_symptoms: bool = False,
    idrs_params: dict[str, Any] | None = None,
) -> ScreeningAssessment:
    """Gather latest verified blood + retinal inputs, evaluate rules, and store immutable snapshot."""
    blood_vals = _latest_verified_blood_values(patient.id)
    dr_grade, dr_outcome = _latest_retinal_status(patient.id)
    known_dm = bool(patient.patient_profile and patient.patient_profile.known_diabetes)

    idrs_score = None
    if idrs_params and all(
        idrs_params.get(k) not in (None, "")
        for k in ("age_years", "sex", "waist_cm", "physical_activity", "family_history")
    ):
        idrs_res = compute_idrs(
            age_years=int(idrs_params["age_years"]),
            sex=str(idrs_params["sex"]),
            waist_cm=float(idrs_params["waist_cm"]),
            physical_activity=str(idrs_params["physical_activity"]),
            family_history=str(idrs_params["family_history"]),
        )
        idrs_score = idrs_res.total_score

    inp = ScreeningInputs(
        hba1c=blood_vals.get("hba1c"),
        fasting_glucose=blood_vals.get("fasting_glucose"),
        ogtt_2hr_glucose=blood_vals.get("ogtt_2hr_glucose"),
        random_glucose=blood_vals.get("random_glucose"),
        classic_symptoms=classic_symptoms,
        egfr=blood_vals.get("egfr"),
        urine_acr=blood_vals.get("urine_acr"),
        dr_grade=dr_grade,
        dr_outcome=dr_outcome,
        known_diabetes=known_dm,
        idrs_score=idrs_score,
    )
    res = evaluate_screening_priority(inp)

    record = ScreeningAssessment(
        patient_id=patient.id,
        stage=res.stage,
        stage_title=res.stage_title,
        status=res.status,
        provisional=res.provisional,
        triggered_rules=json.dumps(res.triggered_rules),
        inputs_snapshot=json.dumps(
            {
                **inp.to_snapshot(),
                "inputs_used": res.inputs_used,
            }
        ),
        missing_inputs=json.dumps(res.inputs_missing),
        conflicts_json=json.dumps(res.conflicts),
        why_text=res.why,
        next_step=res.next_step,
        rules_version=res.rules_version,
        idrs_score=idrs_score,
        dr_grade_separate=dr_grade if dr_outcome == "graded" else None,
    )
    db.session.add(record)
    db.session.flush()

    log_event(
        action="screening.assessed",
        resource_type="screening_assessment",
        resource_id=record.id,
        details={"stage": res.stage, "status": res.status, "rules": res.triggered_rules},
        actor=patient,
        commit=False,
    )
    db.session.commit()
    return record

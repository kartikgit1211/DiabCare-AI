"""Transparent, rule-based five-level screening priority evaluation engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RULES_PATH = Path(__file__).resolve().parent / "rules.yaml"


def load_screening_rules(path: Path | None = None) -> dict[str, Any]:
    """Load human-readable YAML screening rules."""
    target = path or RULES_PATH
    with target.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@dataclass
class ScreeningInputs:
    """Normalized inputs snapshot evaluated by the priority scale engine."""

    hba1c: float | None = None
    fasting_glucose: float | None = None
    ogtt_2hr_glucose: float | None = None
    random_glucose: float | None = None
    classic_symptoms: bool = False
    egfr: float | None = None
    urine_acr: float | None = None
    dr_grade: int | None = None
    dr_outcome: str | None = None  # "graded" | "abstained" | "model_unavailable" | None
    known_diabetes: bool = False
    idrs_score: int | None = None

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "hba1c": self.hba1c,
            "fasting_glucose": self.fasting_glucose,
            "ogtt_2hr_glucose": self.ogtt_2hr_glucose,
            "random_glucose": self.random_glucose,
            "classic_symptoms": self.classic_symptoms,
            "egfr": self.egfr,
            "urine_acr": self.urine_acr,
            "dr_grade": self.dr_grade,
            "dr_outcome": self.dr_outcome,
            "known_diabetes": self.known_diabetes,
            "idrs_score": self.idrs_score,
        }


@dataclass
class ScreeningResult:
    """Structured output returned by the five-level screening priority engine."""

    stage: int  # 0 = insufficient, 1..5 = screening priority levels
    stage_title: str
    status: str  # "final" | "provisional" | "insufficient"
    provisional: bool
    triggered_rules: list[str]
    inputs_used: list[str]
    inputs_missing: list[str]
    conflicts: list[str]
    why: str
    next_step: str
    rules_version: str
    framing_notice: str
    limitations: list[str] = field(default_factory=list)


def _derive_flags(inp: ScreeningInputs) -> dict[str, Any]:
    has_diabetes_indicator = any(
        [
            inp.hba1c is not None and inp.hba1c >= 6.5,
            inp.fasting_glucose is not None and inp.fasting_glucose >= 126.0,
            inp.ogtt_2hr_glucose is not None and inp.ogtt_2hr_glucose >= 200.0,
            inp.random_glucose is not None and inp.random_glucose >= 200.0 and inp.classic_symptoms,
        ]
    )
    has_prediabetes_indicator = any(
        [
            inp.hba1c is not None and 5.7 <= inp.hba1c < 6.5,
            inp.fasting_glucose is not None and 100.0 <= inp.fasting_glucose < 126.0,
            inp.ogtt_2hr_glucose is not None and 140.0 <= inp.ogtt_2hr_glucose < 200.0,
        ]
    )
    has_glycemic_data = any(
        v is not None
        for v in (inp.hba1c, inp.fasting_glucose, inp.ogtt_2hr_glucose, inp.random_glucose)
    )
    all_glycemic_normal = has_glycemic_data and not has_diabetes_indicator and not has_prediabetes_indicator

    egfr_low = inp.egfr is not None and inp.egfr < 60.0
    egfr_severe = inp.egfr is not None and inp.egfr < 30.0
    albuminuria_flag = inp.urine_acr is not None and inp.urine_acr >= 30.0
    dr_graded = inp.dr_outcome == "graded" and inp.dr_grade is not None
    dr_grade = inp.dr_grade if dr_graded else None

    complication_count = int(dr_graded and dr_grade >= 1) + int(egfr_low) + int(albuminuria_flag)

    return {
        "has_diabetes_indicator": has_diabetes_indicator,
        "has_prediabetes_indicator": has_prediabetes_indicator,
        "has_glycemic_data": has_glycemic_data,
        "all_glycemic_normal": all_glycemic_normal,
        "egfr_low": egfr_low,
        "egfr_severe": egfr_severe,
        "albuminuria_flag": albuminuria_flag,
        "dr_graded": dr_graded,
        "dr_grade": dr_grade,
        "complication_count": complication_count,
        "idrs_high_risk": inp.idrs_score is not None and inp.idrs_score >= 60,
    }


def evaluate_screening_priority(
    inp: ScreeningInputs, rules_cfg: dict[str, Any] | None = None
) -> ScreeningResult:
    """Evaluate screening priority rules transparently without defaulting missing inputs to safe."""
    cfg = rules_cfg or load_screening_rules()
    rules_by_id = {r["id"]: r for r in cfg["rules"]}
    flags = _derive_flags(inp)

    inputs_used: list[str] = []
    inputs_missing: list[str] = []

    checks = [
        ("HbA1c", inp.hba1c is not None),
        ("Fasting glucose", inp.fasting_glucose is not None),
        ("2-hour OGTT glucose", inp.ogtt_2hr_glucose is not None),
        ("Random glucose", inp.random_glucose is not None),
        ("eGFR", inp.egfr is not None),
        ("Urine ACR", inp.urine_acr is not None),
        ("Retinal DR grade", flags["dr_graded"]),
        ("Indian Diabetes Risk Score (IDRS)", inp.idrs_score is not None),
    ]
    for label, present in checks:
        (inputs_used if present else inputs_missing).append(label)
    if inp.known_diabetes:
        inputs_used.append("Known diabetes (self-reported)")

    limitations = [
        "This five-level scale is an application-specific screening-priority aid, NOT an official medical staging system.",
        "DR grading is shown separately from glucose interpretation and reflects fundus photography only (no macular edema OCT).",
        "Absence of abnormal findings in available inputs never guarantees absence of disease.",
    ]

    # Case 0: Insufficient data
    if not flags["has_glycemic_data"] and not flags["dr_graded"] and inp.egfr is None and inp.urine_acr is None and not inp.known_diabetes and inp.idrs_score is None:
        return ScreeningResult(
            stage=0,
            stage_title="Insufficient data",
            status="insufficient",
            provisional=True,
            triggered_rules=["INSUFFICIENT_DATA"],
            inputs_used=inputs_used,
            inputs_missing=inputs_missing,
            conflicts=[],
            why="No verified blood values, graded retinal scan, or risk score were provided.",
            next_step="Upload and verify a blood report, complete a retinal scan, or fill the IDRS questionnaire.",
            rules_version=cfg["rules_version"],
            framing_notice=cfg["framing_notice"].strip(),
            limitations=limitations,
        )

    conflicts: list[str] = []
    dr_grade = flags["dr_grade"]

    if dr_grade is not None and dr_grade >= 2 and flags["all_glycemic_normal"] and not inp.known_diabetes:
        conflicts.append(
            f"Normal glucose values alongside DR Grade {dr_grade}: other causes of retinopathy exist (or glycemic control changed recently); specialist review is essential."
        )

    if (
        (flags["egfr_low"] or flags["albuminuria_flag"])
        and flags["all_glycemic_normal"]
        and not inp.known_diabetes
    ):
        conflicts.append(
            "Reduced kidney function or albuminuria with normal glucose values: non-diabetic kidney causes exist; physician evaluation is recommended."
        )

    triggered: list[str] = []
    chosen_rule: dict[str, Any] | None = None

    # Evaluate rules from highest priority (Stage 5) down to Stage 1
    if dr_grade is not None and dr_grade >= 3:
        triggered.append("R5_ADVANCED_DR")
        chosen_rule = rules_by_id["R5_ADVANCED_DR"]
    elif dr_grade is not None and dr_grade >= 2 and (flags["egfr_severe"] or flags["complication_count"] >= 2):
        triggered.append("R5_MULTI_COMPLICATION")
        chosen_rule = rules_by_id["R5_MULTI_COMPLICATION"]
    elif dr_grade in (1, 2) and not flags["has_glycemic_data"] and not inp.known_diabetes:
        triggered.append("R4_RETINAL_WITHOUT_GLUCOSE")
        chosen_rule = rules_by_id["R4_RETINAL_WITHOUT_GLUCOSE"]
    elif (flags["has_diabetes_indicator"] or inp.known_diabetes) and (
        dr_grade in (1, 2) or flags["egfr_low"] or flags["albuminuria_flag"]
    ):
        triggered.append("R4_DIABETES_WITH_COMPLICATION")
        chosen_rule = rules_by_id["R4_DIABETES_WITH_COMPLICATION"]
    elif flags["has_diabetes_indicator"]:
        triggered.append("R3_DIABETES_INDICATORS")
        chosen_rule = rules_by_id["R3_DIABETES_INDICATORS"]
    elif (flags["has_prediabetes_indicator"] or flags["idrs_high_risk"]) and not flags["has_diabetes_indicator"]:
        triggered.append("R2_INCREASED_RISK")
        chosen_rule = rules_by_id["R2_INCREASED_RISK"]
    elif (
        (flags["all_glycemic_normal"] or (not flags["has_glycemic_data"] and dr_grade == 0))
        and not flags["egfr_low"]
        and not flags["albuminuria_flag"]
        and not inp.known_diabetes
        and (dr_grade is None or dr_grade == 0)
    ):
        triggered.append("R1_LOW_CONCERN")
        chosen_rule = rules_by_id["R1_LOW_CONCERN"]

    # Handle edge cases such as known_diabetes with normal glucose & no complications -> Stage 3 monitoring
    if chosen_rule is None:
        if inp.known_diabetes:
            triggered.append("R3_DIABETES_INDICATORS")
            chosen_rule = {
                "stage": 3,
                "title": "Diabetes indicators (self-reported known diabetes)",
                "explanation": "Self-reported known diabetes with currently controlled or unmeasured glucose values and no recorded retinal/kidney complications.",
                "next_step": "Continue regular physician follow-up and routine retinal/kidney screening.",
            }
        elif flags["egfr_low"] or flags["albuminuria_flag"]:
            triggered.append("R4_DIABETES_WITH_COMPLICATION")
            chosen_rule = {
                "stage": 4,
                "title": "Possible complications (kidney marker flagged)",
                "explanation": "Abnormal kidney marker (eGFR < 60 or urine ACR >= 30 mg/g) detected without diabetic-range glucose.",
                "next_step": "Consult a physician promptly to evaluate kidney findings.",
            }
        else:
            # e.g., only IDRS < 60 provided with no glucose/retinal tests
            return ScreeningResult(
                stage=0,
                stage_title="Insufficient data",
                status="insufficient",
                provisional=True,
                triggered_rules=["INSUFFICIENT_DATA"],
                inputs_used=inputs_used,
                inputs_missing=inputs_missing,
                conflicts=conflicts,
                why="Only partial risk-questionnaire or non-glycemic data was provided; blood glucose/HbA1c or retinal screening is needed.",
                next_step="Complete fasting glucose / HbA1c testing or upload a retinal scan.",
                rules_version=cfg["rules_version"],
                framing_notice=cfg["framing_notice"].strip(),
                limitations=limitations,
            )

    # Provisional whenever key core screening modalities are missing (or retinal abstained/unavailable)
    provisional = (not flags["has_glycemic_data"]) or (not flags["dr_graded"]) or (inp.egfr is None)
    status = "provisional" if provisional else "final"

    why_parts = [chosen_rule["explanation"]]
    if provisional:
        why_parts.append(
            f"Marked PROVISIONAL because key screening inputs are missing ({', '.join(inputs_missing)})."
        )
    if conflicts:
        why_parts.extend(conflicts)

    return ScreeningResult(
        stage=int(chosen_rule["stage"]),
        stage_title=chosen_rule["title"],
        status=status,
        provisional=provisional,
        triggered_rules=triggered,
        inputs_used=inputs_used,
        inputs_missing=inputs_missing,
        conflicts=conflicts,
        why=" ".join(why_parts),
        next_step=chosen_rule["next_step"],
        rules_version=cfg["rules_version"],
        framing_notice=cfg["framing_notice"].strip(),
        limitations=limitations,
    )

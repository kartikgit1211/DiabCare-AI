"""Indian Diabetes Risk Score (IDRS) and Asian-Indian BMI helpers."""

from __future__ import annotations

from dataclasses import dataclass

# Source: Mohan V, Deepa R, Deepa M, Somannavar S, Datta M.
# "A simplified Indian Diabetes Risk Score for screening for undiagnosed diabetic subjects."
# J Assoc Physicians India (JAPI). 2005;53:759-763 (CURES-24, MDRF Chennai).

IDRS_CITATION = (
    "Mohan V et al., J Assoc Physicians India (2005) 53:759-763 (CURES-24, MDRF)."
)
ASIAN_BMI_CITATION = (
    "WHO Asia-Pacific / Indian Consensus Guidelines (Misra et al., JAPI 2009): "
    "Overweight >= 23.0 kg/m2, Obese >= 25.0 kg/m2."
)


@dataclass(frozen=True)
class IDRSResult:
    """Computed IDRS score and breakdown."""

    total_score: int
    risk_category: str  # "low" | "moderate" | "high"
    breakdown: dict[str, int]
    citation: str = IDRS_CITATION


def compute_idrs(
    age_years: int,
    sex: str,
    waist_cm: float,
    physical_activity: str,
    family_history: str,
) -> IDRSResult:
    """
    Compute the exact 0-100 Mohan et al. (2005) Indian Diabetes Risk Score.

    Args:
        age_years: Age in completed years.
        sex: "male" or "female".
        waist_cm: Waist circumference in centimeters.
        physical_activity: One of:
            - "regular_exercise_and_strenuous_work" (0 pts)
            - "regular_exercise_or_moderate_work" (20 pts)
            - "sedentary_no_exercise" (30 pts)
        family_history: One of:
            - "none" (0 pts)
            - "one_parent" (10 pts)
            - "both_parents" (20 pts)
    """
    # 1. Age
    if age_years < 35:
        age_pts = 0
    elif age_years <= 49:
        age_pts = 20
    else:
        age_pts = 30

    # 2. Abdominal obesity (sex-specific waist circumference)
    sex_norm = sex.strip().lower()
    if sex_norm not in ("male", "female"):
        raise ValueError("sex must be 'male' or 'female' for IDRS waist circumference.")

    if sex_norm == "male":
        if waist_cm < 90.0:
            waist_pts = 0
        elif waist_cm < 100.0:
            waist_pts = 10
        else:
            waist_pts = 20
    else:
        if waist_cm < 80.0:
            waist_pts = 0
        elif waist_cm < 90.0:
            waist_pts = 10
        else:
            waist_pts = 20

    # 3. Physical activity
    act_map = {
        "regular_exercise_and_strenuous_work": 0,
        "regular_exercise_or_moderate_work": 20,
        "sedentary_no_exercise": 30,
    }
    if physical_activity not in act_map:
        raise ValueError(f"Unsupported physical_activity value: {physical_activity}")
    act_pts = act_map[physical_activity]

    # 4. Family history
    fam_map = {
        "none": 0,
        "one_parent": 10,
        "both_parents": 20,
    }
    if family_history not in fam_map:
        raise ValueError(f"Unsupported family_history value: {family_history}")
    fam_pts = fam_map[family_history]

    total = age_pts + waist_pts + act_pts + fam_pts
    if total < 30:
        cat = "low"
    elif total < 60:
        cat = "moderate"
    else:
        cat = "high"

    return IDRSResult(
        total_score=total,
        risk_category=cat,
        breakdown={
            "age": age_pts,
            "abdominal_obesity": waist_pts,
            "physical_activity": act_pts,
            "family_history": fam_pts,
        },
    )


def classify_asian_bmi(weight_kg: float, height_cm: float) -> tuple[float, str, str]:
    """Compute BMI and classify using Asian-Indian consensus cutoffs."""
    if weight_kg <= 0 or height_cm <= 0:
        raise ValueError("Weight and height must be positive.")
    height_m = height_cm / 100.0
    bmi = round(weight_kg / (height_m**2), 2)
    if bmi < 18.5:
        cat = "underweight"
    elif bmi < 23.0:
        cat = "normal"
    elif bmi < 25.0:
        cat = "overweight"
    else:
        cat = "obese"
    return bmi, cat, ASIAN_BMI_CITATION

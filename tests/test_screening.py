"""Phase 4 tests: IDRS scoring, all five-level screening rules, boundaries, missing data, conflicts."""


from app.models.screening import ScreeningAssessment
from screening.engine import ScreeningInputs, evaluate_screening_priority
from screening.idrs import classify_asian_bmi, compute_idrs
from tests.conftest import create_user, extract_csrf_token, login_via_client


def test_idrs_exact_scoring_mohan_2005():
    # Age 52 (30) + Male waist 102cm (20) + sedentary (30) + both parents (20) = 100 High
    high = compute_idrs(52, "male", 102.0, "sedentary_no_exercise", "both_parents")
    assert high.total_score == 100
    assert high.risk_category == "high"

    # Age 30 (0) + Female waist 75cm (0) + regular+strenuous (0) + none (0) = 0 Low
    low = compute_idrs(30, "female", 75.0, "regular_exercise_and_strenuous_work", "none")
    assert low.total_score == 0
    assert low.risk_category == "low"

    # Age 40 (20) + Female waist 85cm (10) + moderate (20) + none (0) = 50 Moderate
    mod = compute_idrs(40, "female", 85.0, "regular_exercise_or_moderate_work", "none")
    assert mod.total_score == 50
    assert mod.risk_category == "moderate"

    bmi, cat, _ = classify_asian_bmi(68.0, 170.0)  # 23.53 -> overweight under Asian Indian cutoffs
    assert cat == "overweight"
    assert bmi == 23.53


def test_screening_rules_stages_0_to_5():
    # Stage 0: Insufficient data (never defaults to Stage 1)
    s0 = evaluate_screening_priority(ScreeningInputs())
    assert s0.stage == 0
    assert s0.status == "insufficient"

    # Stage 1 final: normal glucose + DR grade 0 + eGFR >= 60
    s1_final = evaluate_screening_priority(
        ScreeningInputs(hba1c=5.3, fasting_glucose=90.0, egfr=95.0, dr_grade=0, dr_outcome="graded")
    )
    assert s1_final.stage == 1
    assert s1_final.provisional is False
    assert s1_final.status == "final"

    # Stage 1 provisional when retinal scan missing
    s1_prov = evaluate_screening_priority(ScreeningInputs(hba1c=5.2, fasting_glucose=88.0, egfr=95.0))
    assert s1_prov.stage == 1
    assert s1_prov.provisional is True
    assert "Retinal DR grade" in s1_prov.inputs_missing

    # Stage 2: Prediabetes or IDRS >= 60 with no diabetes-range value
    s2_predm = evaluate_screening_priority(ScreeningInputs(hba1c=5.9))
    assert s2_predm.stage == 2
    s2_idrs = evaluate_screening_priority(ScreeningInputs(fasting_glucose=92.0, idrs_score=70))
    assert s2_idrs.stage == 2

    # Stage 3: Diabetes indicator
    s3 = evaluate_screening_priority(ScreeningInputs(hba1c=6.5))
    assert s3.stage == 3

    # Stage 3 random glucose >= 200 requires classic symptoms
    s_rand_no_sym = evaluate_screening_priority(ScreeningInputs(random_glucose=220.0, classic_symptoms=False))
    assert s_rand_no_sym.stage != 3
    s_rand_sym = evaluate_screening_priority(ScreeningInputs(random_glucose=220.0, classic_symptoms=True))
    assert s_rand_sym.stage == 3

    # Stage 4: Diabetes indicator + DR grade 1-2 or eGFR < 60 or albuminuria
    s4_dm_ckd = evaluate_screening_priority(ScreeningInputs(hba1c=7.1, egfr=52.0))
    assert s4_dm_ckd.stage == 4
    # Stage 4: DR grade 1-2 with no glucose data
    s4_ret_only = evaluate_screening_priority(ScreeningInputs(dr_grade=2, dr_outcome="graded"))
    assert s4_ret_only.stage == 4

    # Stage 5: DR grade 3 or 4
    s5_dr3 = evaluate_screening_priority(ScreeningInputs(dr_grade=3, dr_outcome="graded"))
    assert s5_dr3.stage == 5

    # Stage 5: Two+ complications with DR grade >= 2 (e.g. DR 2 + eGFR < 30)
    s5_multi = evaluate_screening_priority(
        ScreeningInputs(hba1c=8.2, dr_grade=2, dr_outcome="graded", egfr=25.0)
    )
    assert s5_multi.stage == 5


def test_screening_conflict_handling():
    # Normal glucose with DR grade 3 -> Stage 5 + explicit conflict explanation
    res = evaluate_screening_priority(
        ScreeningInputs(hba1c=5.2, fasting_glucose=85.0, dr_grade=3, dr_outcome="graded")
    )
    assert res.stage == 5
    assert len(res.conflicts) >= 1
    assert "other causes of retinopathy" in res.conflicts[0].lower()


def test_screening_route_persists_immutable_history(client, app):
    with app.app_context():
        pat = create_user("screen_pat@example.com", "Pass12345", "patient", "Kiran Rao")
        pat_id = pat.id

    login_via_client(client, "screen_pat@example.com", "Pass12345")
    page = client.get("/patient/screening")
    assert page.status_code == 200
    assert b"NOT an official medical staging system" in page.data
    token = extract_csrf_token(page.data)

    resp = client.post(
        "/patient/screening",
        data={
            "csrf_token": token,
            "age_years": "55",
            "sex": "male",
            "waist_cm": "102",
            "physical_activity": "sedentary_no_exercise",
            "family_history": "one_parent",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Level 2" in resp.data

    with app.app_context():
        rows = ScreeningAssessment.query.filter_by(patient_id=pat_id).all()
        assert len(rows) == 1
        assert rows[0].stage == 2
        assert rows[0].idrs_score == 90

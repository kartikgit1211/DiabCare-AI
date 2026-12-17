"""Phase 3 tests: blood extraction, unit conversion, plausibility, verification, and thresholds."""

from io import BytesIO

import pytest
import reportlab.pdfgen.canvas as rl_canvas
from cryptography.fernet import Fernet

from app.models.blood import BloodReport
from blood_analysis.analyzer import interpret_parameter
from blood_analysis.benchmark import run_benchmark
from blood_analysis.parameter_extractor import check_plausibility, extract_report_parameters
from blood_analysis.units import convert_parameter_value
from tests.conftest import create_user, extract_csrf_token, login_via_client


def _make_digital_lab_pdf(lines: list[str]) -> bytes:
    buf = BytesIO()
    c = rl_canvas.Canvas(buf)
    y = 780
    for line in lines:
        c.drawString(50, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def test_unit_conversions_bidirectional():
    # Glucose mg/dL <-> mmol/L
    val_mmol, unit_mmol = convert_parameter_value("fasting_glucose", 126.0, "mg/dL", "mmol/L")
    assert unit_mmol == "mmol/L"
    assert abs(val_mmol - 6.993) < 0.05
    back_mg, _ = convert_parameter_value("fasting_glucose", val_mmol, "mmol/L", "mg/dL")
    assert abs(back_mg - 126.0) < 0.5

    # Cholesterol mg/dL <-> mmol/L
    chol_mmol, _ = convert_parameter_value("total_cholesterol", 200.0, "mg/dL", "mmol/L")
    chol_back, _ = convert_parameter_value("total_cholesterol", chol_mmol, "mmol/L", "mg/dL")
    assert abs(chol_back - 200.0) < 1.0

    # Triglycerides mg/dL <-> mmol/L
    tg_mmol, _ = convert_parameter_value("triglycerides", 150.0, "mg/dL", "mmol/L")
    tg_back, _ = convert_parameter_value("triglycerides", tg_mmol, "mmol/L", "mg/dL")
    assert abs(tg_back - 150.0) < 1.0

    # Creatinine mg/dL <-> umol/L
    cr_umol, _ = convert_parameter_value("serum_creatinine", 1.2, "mg/dL", "umol/L")
    assert abs(cr_umol - 106.08) < 0.2
    cr_back, _ = convert_parameter_value("serum_creatinine", cr_umol, "umol/L", "mg/dL")
    assert abs(cr_back - 1.2) < 0.02

    # HbA1c % <-> mmol/mol
    a1c_ifcc, _ = convert_parameter_value("hba1c", 6.5, "%", "mmol/mol")
    assert abs(a1c_ifcc - 47.54) < 0.3
    a1c_back, _ = convert_parameter_value("hba1c", a1c_ifcc, "mmol/mol", "%")
    assert abs(a1c_back - 6.5) < 0.05


def test_synonym_extraction_and_plausibility():
    lines = [
        "Apex Diagnostics Laboratory",
        "Date: 2026-12-10",
        "Patient Name: Ramesh Pawar",
        "Glycosylated Hemoglobin: 6.8 % (4.0 - 5.6) H",
        "FBS: 132 mg/dL (70 - 100) H",
        "PPBS: 185 mg/dL (< 140) H",
        "S. Creatinine: 1.1 mg/dL (0.6 - 1.3)",
        "Microalbumin/Creatinine Ratio: 45 mg/g (< 30) H",
    ]
    res = extract_report_parameters(digital_lines=lines)
    by_key = {p.param_key: p for p in res.parameters}
    assert res.lab_name == "Apex Diagnostics Laboratory"
    assert res.report_date == "2026-12-10"
    assert res.extracted_patient_name == "Ramesh Pawar"
    assert by_key["hba1c"].extracted_value == 6.8
    assert by_key["hba1c"].flag == "H"
    assert by_key["fasting_glucose"].extracted_value == 132.0
    assert by_key["postprandial_glucose"].extracted_value == 185.0
    assert by_key["serum_creatinine"].extracted_value == 1.1
    assert by_key["urine_acr"].extracted_value == 45.0

    from blood_analysis.analyzer import load_parameters_catalog

    cat = load_parameters_catalog()
    ok, _ = check_plausibility("hba1c", 6.8, "%", cat)
    bad, note = check_plausibility("hba1c", 48.0, "%", cat)
    assert ok is True
    assert bad is False
    assert note is not None


@pytest.mark.parametrize(
    ("key", "val", "expected_status"),
    [
        ("hba1c", 5.6, "normal"),
        ("hba1c", 5.7, "borderline"),
        ("hba1c", 6.4, "borderline"),
        ("hba1c", 6.5, "abnormal"),
        ("fasting_glucose", 99.0, "normal"),
        ("fasting_glucose", 100.0, "borderline"),
        ("fasting_glucose", 125.0, "borderline"),
        ("fasting_glucose", 126.0, "abnormal"),
    ],
)
def test_clinical_threshold_boundaries(key, val, expected_status):
    res = interpret_parameter(key, val)
    assert res.status == expected_status


def test_blood_upload_mandatory_verification_and_encryption(client, app):
    app.config["FILE_ENCRYPTION_KEY"] = Fernet.generate_key().decode("utf-8")

    with app.app_context():
        pat = create_user("blood_pat@example.com", "Pass12345", "patient", "Sita Kulkarni")
        create_user("blood_other@example.com", "Pass12345", "patient", "Other User")
        pat_id = pat.id

    login_via_client(client, "blood_pat@example.com", "Pass12345")
    up_page = client.get("/patient/blood/upload")
    token = extract_csrf_token(up_page.data)

    pdf_bytes = _make_digital_lab_pdf(
        [
            "City Pathology Laboratory",
            "Patient Name: Different Name",
            "HbA1c: 6.1 % (4.0 - 5.6)",
            "Fasting Blood Sugar: 112 mg/dL (70 - 100)",
        ]
    )
    resp = client.post(
        "/patient/blood/upload",
        data={"csrf_token": token, "report": (BytesIO(pdf_bytes), "lab_report.pdf")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/verify" in resp.location

    with app.app_context():
        rep = BloodReport.query.filter_by(patient_id=pat_id).first()
        assert rep is not None
        assert rep.status == "pending_verification"
        assert rep.is_encrypted is True
        assert rep.name_mismatch_warning is True
        rep_id = rep.id
        a1c_param = next(p for p in rep.parameters if p.param_key == "hba1c")
        fbs_param = next(p for p in rep.parameters if p.param_key == "fasting_glucose")
        a1c_id, fbs_id = a1c_param.id, fbs_param.id

    # Cannot skip verification to view result
    skip_resp = client.get(f"/patient/blood/{rep_id}", follow_redirects=False)
    assert skip_resp.status_code == 302
    assert "/verify" in skip_resp.location

    # Encrypted crop route serves valid PNG
    crop_resp = client.get(f"/patient/blood/crop/{a1c_id}")
    assert crop_resp.status_code == 200
    assert crop_resp.data.startswith(b"\x89PNG")

    # Verify and correct HbA1c from 6.1 -> 6.6
    verify_page = client.get(f"/patient/blood/{rep_id}/verify")
    v_token = extract_csrf_token(verify_page.data)
    post_verify = client.post(
        f"/patient/blood/{rep_id}/verify",
        data={
            "csrf_token": v_token,
            f"val_{a1c_id}": "6.6",
            f"unit_{a1c_id}": "%",
            f"ref_{a1c_id}": "4.0 - 5.6",
            f"val_{fbs_id}": "112",
            f"unit_{fbs_id}": "mg/dL",
            f"ref_{fbs_id}": "70 - 100",
        },
        follow_redirects=True,
    )
    assert post_verify.status_code == 200
    assert b"Abnormal" in post_verify.data
    assert b"Borderline" in post_verify.data

    with app.app_context():
        rep = BloodReport.query.get(rep_id)
        assert rep.status == "verified"
        a1c_after = next(p for p in rep.parameters if p.param_key == "hba1c")
        assert a1c_after.extracted_value == 6.1
        assert a1c_after.verified_value == 6.6
        assert a1c_after.interpretation_status == "abnormal"

    # Cross-patient permission check
    out_tok = extract_csrf_token(client.get("/patient/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": out_tok})
    login_via_client(client, "blood_other@example.com", "Pass12345")
    assert client.get(f"/patient/blood/{rep_id}").status_code == 404
    assert client.get(f"/patient/blood/{rep_id}/verify").status_code == 404


def test_benchmark_empty_folder_does_not_fabricate(tmp_path):
    res = run_benchmark(tmp_path / "empty_samples", tmp_path / "out")
    assert res["reports_evaluated"] == 0
    assert res["status"] in ("no_samples", "empty_folder")

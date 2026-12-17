"""Phase 6 tests: appointments state machine, consent, doctor observations, PDF, trends."""

from datetime import UTC, datetime, timedelta

from app.extensions import db
from app.models.blood import BloodParameter, BloodReport
from app.models.clinical import Appointment, DoctorObservation
from app.models.retinal import RetinalImage, RetinalPrediction
from app.services.clinical import request_appointment, transition_appointment_status
from app.services.consent import grant_consent
from app.services.trends import build_patient_trends
from tests.conftest import create_user, extract_csrf_token, login_via_client


def test_appointment_state_machine_and_permissions(client, app):
    with app.app_context():
        pat = create_user("appt_pat@example.com", "Pass12345", "patient", "Pat Appt")
        doc = create_user("appt_doc@example.com", "Pass12345", "doctor", "Doc Appt", approval_status="approved")
        appt = request_appointment(
            pat, doc.id, "Follow-up retinal check", datetime.now(UTC) + timedelta(days=3)
        )
        assert appt.status == "requested"
        appt_id = appt.id

        # Patient cannot confirm their own appointment
        try:
            transition_appointment_status(appt, "confirmed", actor=pat)
            raised = False
        except PermissionError:
            raised = True
        assert raised is True

        # Doctor confirms, then completes; declined -> confirmed must fail
        transition_appointment_status(appt, "confirmed", actor=doc, doctor_note="Bring lab report")
        assert appt.status == "confirmed"
        transition_appointment_status(appt, "completed", actor=doc)
        assert appt.status == "completed"

        try:
            transition_appointment_status(appt, "confirmed", actor=doc)
            invalid_raised = False
        except ValueError:
            invalid_raised = True
        assert invalid_raised is True
        assert Appointment.query.get(appt_id).status == "completed"


def test_doctor_observation_separate_and_pdf_generation(client, app):
    with app.app_context():
        pat = create_user("pdf_pat@example.com", "Pass12345", "patient", "PDF Patient")
        doc = create_user("pdf_doc@example.com", "Pass12345", "doctor", "PDF Doc", approval_status="approved")
        pat_id = pat.id
        doc_id = doc.id

    # Doctor without consent denied from adding observation or viewing patient
    login_via_client(client, "pdf_doc@example.com", "Pass12345")
    assert client.get(f"/doctor/patients/{pat_id}").status_code == 403

    # Grant consent
    with app.app_context():
        grant_consent(pat_id, doc_id, scope="all_screening", duration_days=30)

    detail = client.get(f"/doctor/patients/{pat_id}")
    assert detail.status_code == 200
    tok = extract_csrf_token(detail.data)
    obs_resp = client.post(
        f"/doctor/patients/{pat_id}/observe",
        data={
            "csrf_token": tok,
            "observation_text": "Reviewed HbA1c and advised dilated eye exam.",
            "recommendations": "Repeat HbA1c in 3 months.",
        },
        follow_redirects=True,
    )
    assert obs_resp.status_code == 200
    assert b"Doctor-confirmed" in obs_resp.data

    with app.app_context():
        obs = DoctorObservation.query.filter_by(patient_id=pat_id).first()
        assert obs is not None
        assert obs.confirmed_label == "Doctor-confirmed"

    # Patient downloads PDF report (non-empty, valid PDF header)
    doc_out = extract_csrf_token(client.get("/doctor/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": doc_out})
    login_via_client(client, "pdf_pat@example.com", "Pass12345")
    pdf_resp = client.get("/patient/report.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")
    assert len(pdf_resp.data) > 1500


def test_trends_owner_only_and_small_sample_and_same_eye_rule(client, app):
    with app.app_context():
        pat1 = create_user("tr_p1@example.com", "Pass12345", "patient", "Trend P1")
        pat2 = create_user("tr_p2@example.com", "Pass12345", "patient", "Trend P2")

        # Seed 1 HbA1c reading for pat1 -> show_trend_line must be False
        r1 = BloodReport(
            patient_id=pat1.id,
            original_filename="r1.pdf",
            storage_path="uploads/blood/r1.pdf",
            sha256="a" * 64,
            file_type="pdf",
            status="verified",
            verified_at=datetime.now(UTC) - timedelta(days=30),
        )
        db.session.add(r1)
        db.session.flush()
        db.session.add(
            BloodParameter(
                blood_report_id=r1.id,
                param_key="hba1c",
                display_name="HbA1c",
                extracted_value=6.2,
                verified_value=6.2,
                unit="%",
            )
        )

        # Seed left eye then right eye scans -> same-eye progression needs >= 2 of SAME eye
        im_l = RetinalImage(
            patient_id=pat1.id,
            eye_side="left",
            original_filename="l.png",
            storage_path="uploads/retinal/l.png",
            sha256="b" * 64,
            quality_score=0.9,
            quality_passed=True,
        )
        im_r = RetinalImage(
            patient_id=pat1.id,
            eye_side="right",
            original_filename="r.png",
            storage_path="uploads/retinal/r.png",
            sha256="c" * 64,
            quality_score=0.9,
            quality_passed=True,
        )
        db.session.add_all([im_l, im_r])
        db.session.flush()
        db.session.add(RetinalPrediction(retinal_image_id=im_l.id, outcome="graded", predicted_grade=1, grade_name="Mild NPDR"))
        db.session.add(RetinalPrediction(retinal_image_id=im_r.id, outcome="graded", predicted_grade=2, grade_name="Moderate NPDR"))
        db.session.commit()

        t1 = build_patient_trends(pat1.id)
        assert t1["blood_series"]["hba1c"]["show_trend_line"] is False
        assert t1["retinal_progression_flags"]["left"] is None
        assert t1["retinal_progression_flags"]["right"] is None

        # Patient 2's trends endpoint must contain 0 of Patient 1's points
        pat2_id = pat2.id
        assert build_patient_trends(pat2_id)["blood_series"]["hba1c"]["points"] == []

    login_via_client(client, "tr_p1@example.com", "Pass12345")
    api_resp = client.get("/patient/api/trends")
    assert api_resp.status_code == 200
    assert len(api_resp.get_json()["blood_series"]["hba1c"]["points"]) == 1

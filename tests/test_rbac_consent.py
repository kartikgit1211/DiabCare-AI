"""Role-based access control, consent enforcement, and audit logging tests."""

from datetime import timedelta

from app.extensions import db
from app.models.audit import AuditLog
from app.models.consent import PatientConsent
from app.models.user import utcnow
from tests.conftest import create_user, extract_csrf_token, login_via_client


def test_role_isolation_blocks_cross_role_access(client, app):
    with app.app_context():
        create_user("pat@example.com", "Pass12345", "patient", "Pat User")
        create_user("doc@example.com", "Pass12345", "doctor", "Doc User", approval_status="approved")
        create_user("adm@example.com", "Pass12345", "admin", "Adm User")

    # Patient cannot access doctor or admin portals
    login_via_client(client, "pat@example.com", "Pass12345")
    assert client.get("/doctor/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403

    token = extract_csrf_token(client.get("/patient/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": token})

    # Doctor cannot access patient or admin portals
    login_via_client(client, "doc@example.com", "Pass12345")
    assert client.get("/patient/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403

    token = extract_csrf_token(client.get("/doctor/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": token})

    # Admin cannot access patient or doctor clinical portals
    login_via_client(client, "adm@example.com", "Pass12345")
    assert client.get("/patient/dashboard").status_code == 403
    assert client.get("/doctor/dashboard").status_code == 403


def test_doctor_without_consent_is_denied_and_logged(client, app):
    with app.app_context():
        patient = create_user("p_noconsent@example.com", "Pass12345", "patient", "Patient A")
        create_user("d_noconsent@example.com", "Pass12345", "doctor", "Doctor A", approval_status="approved")
        patient_id = patient.id

    login_via_client(client, "d_noconsent@example.com", "Pass12345")
    resp = client.get(f"/doctor/patients/{patient_id}")
    assert resp.status_code == 403

    with app.app_context():
        denied_log = AuditLog.query.filter_by(action="access.denied.no_consent").first()
        assert denied_log is not None
        assert denied_log.resource_id == str(patient_id)


def test_consent_grant_access_and_revocation_flow(client, app):
    with app.app_context():
        patient = create_user("p_flow@example.com", "Pass12345", "patient", "Meera Joshi")
        doctor = create_user(
            "d_flow@example.com", "Pass12345", "doctor", "Vikram Kulkarni", approval_status="approved"
        )
        patient_id = patient.id
        doctor_id = doctor.id

    # Patient grants consent via UI form
    login_via_client(client, "p_flow@example.com", "Pass12345")
    consent_page = client.get("/patient/consents")
    assert consent_page.status_code == 200
    token = extract_csrf_token(consent_page.data)

    grant_resp = client.post(
        "/patient/consents",
        data={
            "csrf_token": token,
            "doctor_id": str(doctor_id),
            "scope": "all_screening",
            "duration_days": "30",
            "notes": "Initial retinal check",
        },
        follow_redirects=True,
    )
    assert grant_resp.status_code == 200
    assert b"Consent granted" in grant_resp.data

    with app.app_context():
        consent = PatientConsent.query.filter_by(patient_id=patient_id, doctor_id=doctor_id).first()
        assert consent is not None
        assert consent.is_currently_active is True
        consent_id = consent.id

    # Patient logs out
    logout_token = extract_csrf_token(client.get("/patient/consents").data)
    client.post("/auth/logout", data={"csrf_token": logout_token})

    # Doctor sees patient and can open record
    login_via_client(client, "d_flow@example.com", "Pass12345")
    doc_dash = client.get("/doctor/dashboard")
    assert doc_dash.status_code == 200
    assert b"Meera Joshi" in doc_dash.data

    detail = client.get(f"/doctor/patients/{patient_id}")
    assert detail.status_code == 200
    assert b"Meera Joshi" in detail.data

    with app.app_context():
        view_log = AuditLog.query.filter_by(action="doctor.view_patient").first()
        assert view_log is not None

    # Doctor logs out, patient revokes consent
    doc_logout = extract_csrf_token(client.get("/doctor/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": doc_logout})

    login_via_client(client, "p_flow@example.com", "Pass12345")
    revoke_token = extract_csrf_token(client.get("/patient/consents").data)
    revoke_resp = client.post(
        f"/patient/consents/{consent_id}/revoke",
        data={"csrf_token": revoke_token},
        follow_redirects=True,
    )
    assert revoke_resp.status_code == 200
    assert b"revoked" in revoke_resp.data.lower()

    pat_logout = extract_csrf_token(client.get("/patient/consents").data)
    client.post("/auth/logout", data={"csrf_token": pat_logout})

    # Doctor is immediately denied after revocation
    login_via_client(client, "d_flow@example.com", "Pass12345")
    denied_after_revoke = client.get(f"/doctor/patients/{patient_id}")
    assert denied_after_revoke.status_code == 403


def test_expired_consent_denies_doctor(client, app):
    with app.app_context():
        patient = create_user("p_exp@example.com", "Pass12345", "patient", "Expired Patient")
        doctor = create_user(
            "d_exp@example.com", "Pass12345", "doctor", "Expired Doc", approval_status="approved"
        )
        now = utcnow()
        db.session.add(
            PatientConsent(
                patient_id=patient.id,
                doctor_id=doctor.id,
                scope="all_screening",
                status="active",
                granted_at=now - timedelta(days=10),
                expires_at=now - timedelta(minutes=1),
            )
        )
        db.session.commit()
        patient_id = patient.id

    login_via_client(client, "d_exp@example.com", "Pass12345")
    assert client.get(f"/doctor/patients/{patient_id}").status_code == 403

"""CSRF protection and API health endpoint tests."""

from tests.conftest import create_user, login_via_client


def test_csrf_required_on_state_changing_endpoints(client, app):
    with app.app_context():
        patient = create_user("csrf_pat@example.com", "Pass12345", "patient", "CSRF Patient")
        doctor = create_user(
            "csrf_doc@example.com", "Pass12345", "doctor", "CSRF Doc", approval_status="pending"
        )
        doc_profile_id = doctor.doctor_profile.id
        patient_id = patient.id

    # Login POST without CSRF token must fail with 400
    resp_login = client.post(
        "/auth/login",
        data={"email": "csrf_pat@example.com", "password": "Pass12345"},
    )
    assert resp_login.status_code == 400

    # Patient registration POST without CSRF token must fail with 400
    resp_reg = client.post(
        "/auth/register/patient",
        data={"full_name": "Test", "email": "x@example.com", "password": "Password123", "confirm_password": "Password123"},
    )
    assert resp_reg.status_code == 400

    # Authenticated POSTs without CSRF token must fail with 400
    login_via_client(client, "csrf_pat@example.com", "Pass12345")
    assert client.post("/auth/logout").status_code == 400
    assert client.post("/patient/consents", data={"doctor_id": str(patient_id)}).status_code == 400

    # Unauthenticated admin POST without CSRF token also rejected with 400 before view runs
    assert client.post(f"/admin/doctors/{doc_profile_id}/approve").status_code == 400


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "service": "DiabCare AI"}

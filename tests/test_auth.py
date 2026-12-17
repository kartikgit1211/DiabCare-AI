"""Authentication, registration, lockout, idle timeout, and throttling tests."""

from datetime import UTC, datetime, timedelta

from app.models.audit import AuditLog
from app.models.user import User
from tests.conftest import create_user, extract_csrf_token, login_via_client


def test_patient_registration_and_login(client, app):
    page = client.get("/auth/register/patient")
    assert page.status_code == 200
    token = extract_csrf_token(page.data)

    resp = client.post(
        "/auth/register/patient",
        data={
            "csrf_token": token,
            "full_name": "Asha Patil",
            "email": "asha@example.com",
            "state": "Maharashtra",
            "city": "Pune",
            "pincode": "411001",
            "known_diabetes": "y",
            "password": "StrongPassword123",
            "confirm_password": "StrongPassword123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/auth/login" in resp.location

    with app.app_context():
        user = User.query.filter_by(email="asha@example.com").first()
        assert user is not None
        assert user.role == "patient"
        assert user.password_hash.startswith("scrypt:")
        assert user.patient_profile is not None
        assert user.patient_profile.known_diabetes is True

    login_resp = login_via_client(client, "asha@example.com", "StrongPassword123")
    assert login_resp.status_code == 302
    assert "/patient/dashboard" in login_resp.location

    # Verify secure session cookie attributes
    set_cookie_headers = login_resp.headers.getlist("Set-Cookie")
    session_cookie = next(h for h in set_cookie_headers if "diabcare_session=" in h)
    assert "HttpOnly" in session_cookie
    assert "SameSite=Lax" in session_cookie

    dash = client.get("/patient/dashboard")
    assert dash.status_code == 200
    assert b"Asha Patil" in dash.data


def test_doctor_registration_pending_until_admin_approves(client, app):
    page = client.get("/auth/register/doctor")
    assert page.status_code == 200
    token = extract_csrf_token(page.data)

    resp = client.post(
        "/auth/register/doctor",
        data={
            "csrf_token": token,
            "full_name": "Rohan Deshmukh",
            "email": "rohan.doc@example.com",
            "registration_number": "MMC-991122",
            "medical_council": "Maharashtra Medical Council",
            "specialization": "Ophthalmology",
            "city": "Mumbai",
            "state": "Maharashtra",
            "password": "DoctorPass123",
            "confirm_password": "DoctorPass123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302

    # Pending doctor is blocked from signing in
    blocked = login_via_client(client, "rohan.doc@example.com", "DoctorPass123")
    assert blocked.status_code == 403
    assert b"pending manual approval" in blocked.data

    # Admin approves doctor
    with app.app_context():
        create_user("admin@example.com", "AdminPass123", "admin", "System Admin")
        doc = User.query.filter_by(email="rohan.doc@example.com").first()
        doc_profile_id = doc.doctor_profile.id

    admin_login = login_via_client(client, "admin@example.com", "AdminPass123")
    assert admin_login.status_code == 302
    assert "/admin/dashboard" in admin_login.location

    admin_dash = client.get("/admin/dashboard")
    admin_token = extract_csrf_token(admin_dash.data)
    approve_resp = client.post(
        f"/admin/doctors/{doc_profile_id}/approve",
        data={"csrf_token": admin_token},
        follow_redirects=False,
    )
    assert approve_resp.status_code == 302

    # Admin logs out, then approved doctor logs in
    logout_token = extract_csrf_token(client.get("/admin/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": logout_token})

    doc_login = login_via_client(client, "rohan.doc@example.com", "DoctorPass123")
    assert doc_login.status_code == 302
    assert "/doctor/dashboard" in doc_login.location


def test_account_lockout_after_repeated_failed_logins(client, app):
    with app.app_context():
        create_user("patient1@example.com", "CorrectPass123", "patient", "Patient One")

    for _ in range(4):
        resp = login_via_client(client, "patient1@example.com", "WrongPassword")
        assert resp.status_code == 401

    # 5th failed attempt triggers lock; 6th attempt gets HTTP 423 even with correct password
    fifth = login_via_client(client, "patient1@example.com", "WrongPassword")
    assert fifth.status_code == 401

    sixth = login_via_client(client, "patient1@example.com", "CorrectPass123")
    assert sixth.status_code == 423

    with app.app_context():
        lock_log = AuditLog.query.filter_by(action="auth.login.locked").first()
        assert lock_log is not None


def test_login_rate_limiting(client, app):
    with app.app_context():
        create_user("ratelimit@example.com", "Pass123456", "patient", "Rate User")

    page = client.get("/auth/login")
    token = extract_csrf_token(page.data)

    statuses = []
    for _ in range(11):
        resp = client.post(
            "/auth/login",
            data={"email": "ratelimit@example.com", "password": "wrong", "csrf_token": token},
        )
        statuses.append(resp.status_code)

    assert 429 in statuses


def test_idle_session_timeout(client, app):
    with app.app_context():
        create_user("idle@example.com", "IdlePass123", "patient", "Idle Patient")

    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(seconds=5)
    login_via_client(client, "idle@example.com", "IdlePass123")

    with client.session_transaction() as sess:
        sess["last_activity_ts"] = (datetime.now(UTC) - timedelta(seconds=30)).timestamp()

    resp = client.get("/patient/dashboard", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.location

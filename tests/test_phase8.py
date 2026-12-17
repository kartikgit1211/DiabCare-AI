"""Phase 8 tests: DPDP export, erasure removing files, security headers, TOTP 2FA, and i18n."""

from io import BytesIO

import pyotp

from app.models.retinal import RetinalImage
from app.models.user import User
from app.services.storage import resolve_private_path
from tests.conftest import create_user, extract_csrf_token, login_via_client
from tests.test_retinal import _encode_png_bytes, _make_synthetic_fundus_array


def test_security_headers_present(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert "Content-Security-Policy" in resp.headers


def test_dpdp_export_and_account_erasure_removes_files(client, app):
    with app.app_context():
        pat = create_user("erase_me@example.com", "Pass12345", "patient", "Erase Patient")
        pat_id = pat.id

    login_via_client(client, "erase_me@example.com", "Pass12345")
    up_tok = extract_csrf_token(client.get("/patient/retinal/upload").data)
    png_bytes = _encode_png_bytes(_make_synthetic_fundus_array(size=128))
    client.post(
        "/patient/retinal/upload",
        data={"csrf_token": up_tok, "eye_side": "left", "image": (BytesIO(png_bytes), "eye.png")},
        content_type="multipart/form-data",
    )

    with app.app_context():
        img = RetinalImage.query.filter_by(patient_id=pat_id).first()
        assert img is not None
        disk_path = resolve_private_path(img.storage_path)
        assert disk_path.exists()

    # Export JSON
    exp = client.get("/patient/privacy/export.json")
    assert exp.status_code == 200
    assert exp.get_json()["account"]["email"] == "erase_me@example.com"

    # Erase account -> deletes DB user + private disk file
    priv_page = client.get("/patient/privacy")
    del_tok = extract_csrf_token(priv_page.data)
    del_resp = client.post(
        "/patient/privacy/delete-account",
        data={"csrf_token": del_tok, "confirm_delete": "DELETE"},
        follow_redirects=False,
    )
    assert del_resp.status_code == 302
    assert not disk_path.exists()

    with app.app_context():
        assert User.query.get(pat_id) is None


def test_optional_totp_2fa_for_admin(client, app):
    with app.app_context():
        create_user("2fa_admin@example.com", "AdminPass123", "admin", "2FA Admin")

    login_via_client(client, "2fa_admin@example.com", "AdminPass123")
    setup_page = client.get("/auth/2fa/setup")
    assert setup_page.status_code == 200
    tok = extract_csrf_token(setup_page.data)

    with app.app_context():
        admin_user = User.query.filter_by(email="2fa_admin@example.com").first()
        secret = admin_user.totp_secret
        code = pyotp.TOTP(secret).now()

    en = client.post("/auth/2fa/setup", data={"csrf_token": tok, "code": code}, follow_redirects=False)
    assert en.status_code == 302

    # Logout, then login requires 2FA verification
    out_tok = extract_csrf_token(client.get("/admin/dashboard").data)
    client.post("/auth/logout", data={"csrf_token": out_tok})

    step1 = login_via_client(client, "2fa_admin@example.com", "AdminPass123")
    assert step1.status_code == 302
    assert "/auth/2fa/verify" in step1.location

    v_page = client.get("/auth/2fa/verify")
    v_tok = extract_csrf_token(v_page.data)
    code2 = pyotp.TOTP(secret).now()
    step2 = client.post(
        "/auth/2fa/verify", data={"csrf_token": v_tok, "code": code2}, follow_redirects=False
    )
    assert step2.status_code == 302
    assert "/admin/dashboard" in step2.location


def test_language_switch_hindi_and_marathi(client):
    home = client.get("/")
    tok = extract_csrf_token(home.data)
    hi_resp = client.post("/auth/language/hi", data={"csrf_token": tok}, follow_redirects=True)
    assert hi_resp.status_code == 200
    assert 'lang="hi"' in hi_resp.data.decode("utf-8")

    mr_resp = client.post("/auth/language/mr", data={"csrf_token": tok}, follow_redirects=True)
    assert mr_resp.status_code == 200
    assert 'lang="mr"' in mr_resp.data.decode("utf-8")

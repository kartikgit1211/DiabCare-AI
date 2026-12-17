"""Shared pytest fixtures for DiabCare AI."""

import re

import pytest

from app import create_app
from app.extensions import db, limiter
from app.models.user import DoctorProfile, PatientProfile, User


@pytest.fixture()
def app(tmp_path):
    """Create a fresh isolated Flask app and in-memory SQLite DB per test."""
    test_app = create_app("testing")
    test_app.config.update(
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'test.db'}",
        WTF_CSRF_ENABLED=True,
        RATELIMIT_ENABLED=True,
    )

    with test_app.app_context():
        limiter.reset()
        db.create_all()

    yield test_app

    with test_app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Flask test client."""
    return app.test_client()


def extract_csrf_token(html_bytes: bytes) -> str:
    """Extract CSRF token hidden input value from rendered HTML."""
    html = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert match is not None, "CSRF token input not found in HTML response."
    return match.group(1)


def create_user(
    email: str,
    password: str,
    role: str,
    full_name: str,
    approval_status: str = "approved",
) -> User:
    """Helper to seed a user and associated role profile in the test DB."""
    user = User(email=email.lower(), role=role, full_name=full_name)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    if role == "patient":
        db.session.add(
            PatientProfile(user_id=user.id, state="Maharashtra", district="Pune", city="Pune")
        )
    elif role == "doctor":
        db.session.add(
            DoctorProfile(
                user_id=user.id,
                registration_number=f"MMC-{user.id:05d}",
                medical_council="Maharashtra Medical Council",
                specialization="Ophthalmology",
                approval_status=approval_status,
            )
        )
    db.session.commit()
    return user


def login_via_client(client, email: str, password: str):
    """Perform a full CSRF-protected login POST."""
    page = client.get("/auth/login")
    token = extract_csrf_token(page.data)
    return client.post(
        "/auth/login",
        data={"email": email, "password": password, "csrf_token": token},
        follow_redirects=False,
    )

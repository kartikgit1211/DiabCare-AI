# Architectural Decisions Log

## 1. Password Hashing: Werkzeug `scrypt`
- **Decision:** Hash all user passwords with `werkzeug.security.generate_password_hash(..., method="scrypt")`.
- **Alternatives Considered:** `argon2-cffi`, `bcrypt`, `pbkdf2:sha256`.
- **Reason:** Python 3.12's standard `hashlib.scrypt` backs Werkzeug's `scrypt` natively with strong memory-hard resistance and zero extra C-extension build dependencies on Windows.

## 2. Database Strategy: PostgreSQL + PostGIS Target with SQLite Dev/Test Fallback
- **Decision:** Configure `docker-compose.yml` and `ProductionConfig` for PostgreSQL 15 + PostGIS (`DATABASE_URL`), while allowing `DevelopmentConfig` (when `DATABASE_URL` is unset) and `TestingConfig` to use SQLite.
- **Alternatives Considered:** Requiring a live PostgreSQL instance for every local test run.
- **Reason:** Enables fast, isolated, zero-setup `pytest` execution and Phase 1 development in environments without Docker or local Postgres running, while preserving PostgreSQL + PostGIS readiness for production and Phase 5 spatial queries.

## 3. Explicit Inactivity Timeout Enforcement
- **Decision:** Track `session["last_activity_ts"]` in `@app.before_request` alongside Flask's `PERMANENT_SESSION_LIFETIME` and `SESSION_REFRESH_EACH_REQUEST = True`.
- **Alternatives Considered:** Relying solely on browser cookie `Expires` timestamp.
- **Reason:** Server-side timestamp checking guarantees deterministic expiry even if a client replays an older cookie and makes idle timeout directly verifiable in automated `pytest` tests.

## 4. Manual Admin Approval for Doctors
- **Decision:** New doctor accounts are created with `DoctorProfile.approval_status = "pending"` and blocked from sign-in (`403`) until an admin explicitly clicks Approve.
- **Alternatives Considered:** Auto-approving doctors upon registration or claiming automated medical council lookup.
- **Reason:** No live NMC/State Medical Council verification API exists for this academic project; explicit manual admin review prevents unauthorized access and keeps UI claims honest.

## 5. Time-Bounded, Scoped, Revocable Patient Consent
- **Decision:** Implement `patient_consents` with `scope`, `status`, `granted_at`, `expires_at`, and `revoked_at`, enforced via the `@consent_required` decorator on doctor patient-view routes.
- **Alternatives Considered:** Permanent doctor-patient links or soft-delete flags without expiry.
- **Reason:** Aligns with data-minimisation and consent withdrawal principles; patients control exact access windows and can revoke immediately, with every grant, revocation, view, and denial written to `audit_logs`.

## 6. Per-Request App Context in Pytest Fixtures
- **Decision:** Limit `app` fixture context managers in `tests/conftest.py` to setup (`db.create_all()`) and teardown (`db.drop_all()`), rather than keeping an outer `app_context()` open across multiple HTTP requests.
- **Alternatives Considered:** Yielding inside `with test_app.app_context():`.
- **Reason:** `Flask-WTF` caches the generated CSRF token on `flask.g` (which lives on the app context); keeping one outer context open caused `generate_csrf()` after `/auth/logout` (`session.clear()`) to reuse the stale `g.csrf_token` without re-populating `session["csrf_token"]`. Closing the setup context mirrors real request lifecycles.

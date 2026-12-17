# DiabCare AI — Development Status

**Current Phase:** Phase 1 — Foundation (Completed, awaiting approval for Phase 2)  
**Last Updated:** 2026-12-17

---

## Completed
- **Project Skeleton & Configuration:** Application factory (`app/__init__.py`), environment-based config classes (`DevelopmentConfig`, `TestingConfig`, `ProductionConfig` in `config.py`), `.env.example`, `pyproject.toml`, `docker-compose.yml` (PostgreSQL 15 + PostGIS), and Alembic migrations (`migrations/`).
- **Database Models:** `users`, `patient_profiles`, `doctor_profiles`, `patient_consents`, and `audit_logs` with foreign keys, indexes, and UTC timestamps.
- **Authentication & Security:** Patient registration, doctor registration (defaulting to `pending` status for manual admin approval), `scrypt` password hashing (`werkzeug.security`), `HttpOnly`/`SameSite=Lax` session cookies, inactivity idle timeout (`before_request`), login rate limiting (`10 per minute` via `Flask-Limiter`), 5-attempt account lockout (`423`), and CSRF protection (`Flask-WTF`).
- **Role-Based Access & Consent:** `role_required` and `consent_required` decorators (`app/services/decorators.py`), grant/revoke consent workflow with scope and expiry (`app/services/consent.py`), and immutable audit logging (`app/services/audit.py`).
- **Base UI:** Responsive Bootstrap 5 layout with CSS design tokens (`app/static/css/tokens.css`, `main.css`), WCAG AA contrast, icon + text status chips, academic non-diagnostic disclaimer banner/footer, and `Flask-Babel` `_()` translation wrappers on UI strings.

---

## Pending (Upcoming Phases)
- **Phase 2:** Retinal DR detection (data prep, CLAHE preprocessing, quality gate, EfficientNetB0 training/evaluation, calibration, Grad-CAM, app upload/result pages).
- **Phase 3:** Blood report OCR & parameter interpretation (`pdfplumber`, PyMuPDF, Tesseract, `parameters.json`, unit conversions, mandatory verification UI, `analyzer.py`, `benchmark.py`).
- **Phase 4:** Five-level screening priority scale (`screening/rules.yaml`, `engine.py`, IDRS).
- **Phase 5:** India-wide GIS healthcare facility finder (OSM import, PostGIS spatial search, OSRM routing, accessibility analysis).
- **Phase 6:** Patient dashboard trends, appointments, doctor observations, ReportLab PDF export, reminders.
- **Phase 7:** RAG-based educational chatbot with safety filters.
- **Phase 8:** Privacy/security hardening, Docker full stack, CI, Hindi/Marathi translations, final report & viva materials.

---

## Dependencies & Environment Notes
- Installed in `venv/` (`Python 3.12.4`): `Flask`, `SQLAlchemy`, `Flask-SQLAlchemy`, `Flask-Migrate`, `Flask-Login`, `Flask-WTF`, `WTForms`, `email-validator`, `Flask-Limiter`, `Flask-Caching`, `Flask-Babel`, `python-dotenv`, `psycopg[binary]`, `pytest`, `ruff`.
- `docker` and `psql` were not present on `PATH` in the current local environment; `docker-compose.yml` is configured for PostgreSQL 15 + PostGIS (`postgis/postgis:15-3.4`), while local Phase 1 development and `pytest` run against SQLite when `DATABASE_URL` is unset.

---

## Test & Verification Results
- **Lint (`ruff check app tests config.py run.py`):** Passed (`All checks passed!`).
- **Automated Tests (`pytest -v`):** **11 passed in 6.03s** (`tests/test_auth.py`, `tests/test_rbac_consent.py`, `tests/test_csrf.py`), covering patient/doctor registration, manual admin approval, account lockout, login rate limiting (`429`), idle timeout, CSRF rejection (`400`), cross-role isolation (`403`), consent grant/revocation/expiry, and `/api/health`.
- **Live Server Smoke Check:** `run.py` started locally and returned HTTP `200` on `/api/health`, `/`, and `/auth/login`.

---

## Known Issues & Minor Warnings
- `WTForms 3.3.2` emits a `DeprecationWarning` regarding `SelectField` choices tuple handling (planned change in WTForms 3.4); does not affect current behaviour.
- `Flask-Limiter` uses `memory://` storage by default for local dev/testing; production deployments with multiple workers should configure a shared Redis URI via `RATELIMIT_STORAGE_URI`.

# Code Map — Phase 1 Files

- **`config.py`**: Defines `BaseConfig`, `DevelopmentConfig`, `TestingConfig`, and `ProductionConfig` with environment-driven database URIs, secure cookie settings, idle timeout, rate-limit storage, and Babel locale defaults.
- **`run.py`**: Loads `.env` via `python-dotenv` and creates the WSGI/dev Flask app instance via `create_app()`.
- **`pyproject.toml`**: Configures `pytest` (`pythonpath = ["."]`, `testpaths = ["tests"]`) and `ruff` linting/formatting rules targeting Python 3.11+.
- **`requirements.txt`**: Lists the pinned-range Python dependencies used in Phase 1 (`Flask`, `SQLAlchemy`, `Flask-Migrate`, `Flask-Login`, `Flask-WTF`, `Flask-Limiter`, `Flask-Caching`, `Flask-Babel`, `psycopg[binary]`, `pytest`, `ruff`).
- **`docker-compose.yml`**: Defines the PostgreSQL 15 + PostGIS (`postgis/postgis:15-3.4`) database service with healthcheck and persistent volume.
- **`app/__init__.py`**: Implements `create_app()`, binds extensions, sets up `login_manager.user_loader`, enforces server-side idle session timeout, injects the academic disclaimer, and registers blueprints and error handlers.
- **`app/extensions.py`**: Instantiates `db`, `migrate`, `login_manager`, `csrf`, `limiter`, `cache`, and `babel` without binding them to an app yet.
- **`app/models/__init__.py`**: Re-exports `User`, `PatientProfile`, `DoctorProfile`, `PatientConsent`, and `AuditLog` for Alembic and application imports.
- **`app/models/user.py`**: Defines `User` (`scrypt` password hashing, lockout helper, `is_approved_doctor`), `PatientProfile`, `DoctorProfile` (`pending`/`approved`/`rejected`), and UTC normalization helpers.
- **`app/models/consent.py`**: Defines `PatientConsent` with scope, status, `granted_at`, `expires_at`, `revoked_at`, composite lookup index, and `is_currently_active`.
- **`app/models/audit.py`**: Defines the `AuditLog` table for immutable traceability of auth, consent, approval, and record-access events.
- **`app/services/audit.py`**: Provides `log_event()` to persist audit records with automatic actor/IP capture and sensitive-key redaction.
- **`app/services/consent.py`**: Provides `has_active_consent()`, `get_consented_patients_for_doctor()`, `grant_consent()`, and `revoke_consent()`.
- **`app/services/decorators.py`**: Provides `role_required(*allowed_roles)` (including approved-doctor check) and `consent_required()` decorators with `403` denial and audit logging.
- **`app/auth/__init__.py` & `forms.py` & `routes.py`**: Implements `/auth/login` (throttled + lockout), `/auth/register/patient`, `/auth/register/doctor` (pending approval), `/auth/logout`, and `/auth/language/<lang>`.
- **`app/patient/__init__.py` & `forms.py` & `routes.py`**: Implements `/patient/dashboard`, `/patient/consents` (grant new consent), and `/patient/consents/<id>/revoke`.
- **`app/doctor/__init__.py` & `routes.py`**: Implements `/doctor/dashboard` (consented patients only) and `/doctor/patients/<patient_id>` protected by `@consent_required`.
- **`app/admin/__init__.py` & `routes.py`**: Implements `/admin/dashboard` (non-PHI metrics + doctor approval/rejection + user activation toggle) and paginated `/admin/audit-logs`.
- **`app/api/__init__.py` & `routes.py`**: Exposes `/api/health` returning JSON liveness status.
- **`app/static/css/tokens.css` & `main.css`**: Defines CSS design-token variables (white/teal/light-blue/navy WCAG AA palette) and accessible component/status-chip styles.
- **`app/templates/`**: Contains `base.html`, `landing.html`, `auth/*`, `patient/*`, `doctor/*`, `admin/*`, and `errors/*` (`403`, `404`, `429`, `500`), all using `Flask-Babel` `_()` strings.
- **`migrations/`**: Alembic migration environment and `3b8af8bfdf1f_initial_phase_1_core_tables.py` creating all five Phase 1 tables.
- **`tests/conftest.py` & `test_auth.py` & `test_rbac_consent.py` & `test_csrf.py`**: Automated pytest fixtures and test suites covering auth, lockout, throttling, idle timeout, RBAC, consent grant/revoke/expiry, audit logs, CSRF, and health endpoint.

---

# Code Map — Phase 2 Files

- **`ml/retinal/config.yaml`**: Central YAML configuration for image size, CLAHE/normalization flags, quality-gate thresholds, two-stage training hyperparameters, calibration defaults, artifact paths, and ICO follow-up text.
- **`ml/retinal/preprocessing.py`**: Shared validation/decoding (`strip_exif_and_decode`, magic-byte check), fundus tone sanity check, black-border cropping, LAB CLAHE, `preprocess_fundus_image()`, and training-only Keras augmentation layers.
- **`ml/retinal/quality.py`**: Computes Laplacian blur variance, brightness exposure, and field-of-view coverage against `config.yaml` thresholds, returning a structured `QualityReport`.
- **`ml/retinal/train.py`**: Implements two-stage EfficientNetB0 transfer learning (`build_retinal_model`, `train_model`), balanced class weights, regression-threshold optimization, training curves, and CLI ablation flags (`--no-clahe`, `--head-type`).
- **`ml/retinal/evaluate.py`**: Evaluates held-out APTOS test and optional external IDRiD splits for accuracy, per-class metrics, macro-F1, QWK, referable DR AUC/sens/spec, 95% bootstrap CIs, confusion matrices, and `metrics.json`.
- **`ml/retinal/calibrate.py`**: Fits validation temperature scaling (`fit_temperature`), computes ECE before/after, generates reliability and coverage-vs-accuracy curves, and writes `calibration.json`.
- **`ml/retinal/gradcam.py`**: Computes Grad-CAM heatmaps and `COLORMAP_JET` overlays over nested EfficientNetB0 or flat Keras convolutional models.
- **`ml/retinal/failure_analysis.py`**: Identifies top confident errors, confused grade pairs, and quality correlations on an evaluation split, outputting `failure_analysis.md`.
- **`ml/retinal/predict.py`**: Runs end-to-end CPU inference (preprocessing, quality gate, calibrated confidence, abstention, Grad-CAM) and cleanly signals `model_unavailable` if weights are absent.
- **`scripts/prepare_data.py`**: Deduplicates APTOS 2019 images via perceptual hashing (`phash`), generates class distribution plots, writes stratified 70/15/15 splits, and prepares optional IDRiD external manifests.
- **`docs/DATA_SOURCES.md`**: Records APTOS 2019, IDRiD, and ICO guideline sources, download steps, licences/terms, and verification status.
- **`app/models/retinal.py`**: Defines `ModelVersion`, `RetinalImage`, and `RetinalPrediction` SQLAlchemy tables with foreign keys and `(patient_id, created_at)` indexing.
- **`app/services/storage.py`**: Writes private UUID files under `instance/uploads/` (outside `static/`), returns SHA-256 hashes, and safely resolves private paths.
- **`app/services/retinal.py`**: Orchestrates upload validation, EXIF stripping, private storage, ML prediction, `ModelVersion` sync, DB persistence, and audit logging.
- **`app/templates/patient/retinal_upload.html` & `retinal_result.html`**: Accessible upload form and result view displaying quality gate status, Chart.js calibrated probabilities, Grad-CAM overlay, `metrics.json` summary, and disclaimers.
- **`tests/test_retinal.py`**: Tests preprocessing determinism, quality gate on blur/dark/FOV images, EfficientNetB0 Grad-CAM shape, probability sum-to-1 and abstention contracts, calibration/metrics math, EXIF stripping, and access permissions.

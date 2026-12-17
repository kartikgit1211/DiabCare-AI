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

---

## Phase 2 Decisions

## 7. Shared Preprocessing Function Returning Both Display RGB and Model Float32 Tensor
- **Decision:** `preprocess_fundus_image()` in `ml/retinal/preprocessing.py` performs black-border cropping, resizing, and LAB CLAHE once, returning `(display_rgb_uint8, model_input_float32)`.
- **Alternatives Considered:** Separate PIL preprocessing in Flask vs OpenCV `tf.data` logic in `train.py`.
- **Reason:** Prevents training-serving skew; both `train.py` (via `tf.py_function`) and `predict.py` call the exact same function, and `display_rgb_uint8` doubles as the base image for Grad-CAM overlays.

## 8. LAB Lightness CLAHE vs RGB/Green-Channel Equalization
- **Decision:** Apply CLAHE to the `L` (lightness) channel in LAB color space, with `local_color_norm` available as a config flag.
- **Alternatives Considered:** Histogram equalization on RGB channels or green-channel-only replacement.
- **Reason:** Enhances microaneurysm/hemorrhage contrast under uneven fundus illumination while preserving natural retinal color cues for EfficientNetB0 ImageNet features.

## 9. Post-Hoc Temperature Scaling & Dual Abstention Rule
- **Decision:** Calibrate softmax probabilities using scalar temperature `T` fitted on validation NLL (`ml/retinal/calibrate.py`) and abstain whenever `not quality.passed` OR `calibrated_confidence < threshold`.
- **Alternatives Considered:** Accepting raw softmax argmax regardless of image quality or entropy.
- **Reason:** Neural networks are often overconfident on blurry or out-of-distribution fundus photos; gating on both objective image quality and calibrated confidence prevents misleading high-confidence grades on unusable images.

## 10. Honest "Model Not Available" Fallback When Weights Are Missing
- **Decision:** If `ml/artifacts/efficientnet_b0_dr.keras` does not exist, `predict_retinal_image()` still computes image quality and returns `outcome="model_unavailable"`, rendered as `"Model not available"` in the UI.
- **Alternatives Considered:** Shipping dummy random predictions or hardcoded metrics.
- **Reason:** Strictly adheres to the truthfulness rule: never fabricate predictions or metrics before real GPU training/evaluation is completed.

---

## Phase 3–8 Decisions

## 11. Mandatory Verification Before Blood Analysis & Immutable Extracted Values
- **Decision:** Store `extracted_value` and `verified_value` in separate columns of `blood_parameters` and block `/patient/blood/<id>` until `report.status == "verified"`.
- **Alternatives Considered:** Analyzing raw OCR output immediately with an optional edit button.
- **Reason:** Prevents OCR misreads (e.g., decimal drops) from silently feeding clinical threshold explanations or the five-level priority scale.

## 12. Declarative YAML Screening Rules (`screening/rules.yaml`)
- **Decision:** Separate rule thresholds, explanations, and draft review status into `screening/rules.yaml` evaluated by `screening/engine.py`.
- **Alternatives Considered:** Hardcoding `if/elif` rules inside Flask routes.
- **Reason:** Clinicians and examiners can audit every rule condition and source citation without reading Python code.

## 13. Dual Spatial Query Path (PostGIS `ST_DWithin` / SQLite Bbox + Haversine)
- **Decision:** Inspect `db.engine.dialect.name` in `gis/facility_search.py` to execute `ST_DWithin` on PostgreSQL+PostGIS and bounding-box prefilter + exact Haversine on SQLite.
- **Alternatives Considered:** Pure PostGIS-only queries that fail in SQLite unit tests.
- **Reason:** Keeps production spatially indexed while allowing zero-setup `pytest` execution and CI testing.

## 14. FAISS on Linux + Exact NumPy Inner-Product Fallback on Windows
- **Decision:** Use `faiss.IndexFlatIP` on Linux/Docker (`USE_FAISS=1`) and exact NumPy dot-product search on Windows (`win32`) in `chatbot/rag.py`, with TF-IDF default embeddings (`USE_SENTENCE_TRANSFORMERS=0` offline).
- **Alternatives Considered:** Requiring `faiss-cpu` and HuggingFace model downloads unconditionally on import.
- **Reason:** Avoids a Windows `0xc0000008` DLL load conflict alongside TensorFlow/PyTorch and ensures offline deterministic RAG retrieval in tests/CI.

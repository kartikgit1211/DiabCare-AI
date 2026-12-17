# DiabCare AI — Development Status

**Current Phase:** Phase 2 — Retinal DR Detection (Completed, awaiting approval for Phase 3)  
**Last Updated:** 2026-12-18

---

## Completed
- **Phase 1 (Foundation):** Application factory, `Development`/`Testing`/`Production` configs, PostgreSQL+PostGIS Docker Compose, Alembic migrations, `users`/`patient_profiles`/`doctor_profiles`/`patient_consents`/`audit_logs` models, `scrypt` auth, lockout, rate limiting, CSRF, role & consent decorators, audit logs, accessible base UI.
- **Phase 2 (Retinal DR Detection):**
  - **Data Preparation:** [scripts/prepare_data.py](scripts/prepare_data.py) and [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) with APTOS 2019 & IDRiD manual/Kaggle setup, pHash near-duplicate removal, class distribution plotting, and stratified 70/15/15 splits.
  - **Shared Preprocessing & Quality Gate:** [ml/retinal/preprocessing.py](ml/retinal/preprocessing.py) (magic-byte check, EXIF stripping, fundus tone/FOV check, black-border crop, resize, LAB CLAHE, optional Kaggle-style local color normalization, train-only Keras augmentations) and [ml/retinal/quality.py](ml/retinal/quality.py) (Laplacian blur variance, brightness exposure, FOV coverage).
  - **Training, Evaluation, Calibration, Grad-CAM, Failure Analysis:** [ml/retinal/train.py](ml/retinal/train.py) (two-stage EfficientNetB0 transfer learning + CLAHE/regression ablations), [ml/retinal/evaluate.py](ml/retinal/evaluate.py) (accuracy, precision/recall/F1, macro-F1, QWK, one-vs-rest sens/spec, referable DR AUC, 95% bootstrap CIs, IDRiD zero-retraining external eval -> `metrics.json`), [ml/retinal/calibrate.py](ml/retinal/calibrate.py) (temperature scaling, ECE, reliability diagram, coverage-vs-accuracy abstention curve), [ml/retinal/gradcam.py](ml/retinal/gradcam.py), [ml/retinal/failure_analysis.py](ml/retinal/failure_analysis.py), and [ml/retinal/predict.py](ml/retinal/predict.py).
  - **App Integration:** `model_versions`, `retinal_images`, and `retinal_predictions` tables ([app/models/retinal.py](app/models/retinal.py)), private UUID storage outside `static/` ([app/services/storage.py](app/services/storage.py)), upload & result views ([app/patient/routes.py](app/patient/routes.py), [app/doctor/routes.py](app/doctor/routes.py)) showing `"Model not available"` when weights are absent, abstention banner on low-quality/low-confidence scans, Chart.js calibrated probabilities, Grad-CAM disclaimer, and ICO follow-up notes marked for clinician review.

---

## Pending (Upcoming Phases)
- **Phase 3:** Blood report OCR & parameter interpretation (`pdfplumber`, PyMuPDF, Tesseract, `parameters.json`, unit conversions, mandatory verification UI, `analyzer.py`, `benchmark.py`).
- **Phase 4:** Five-level screening priority scale (`screening/rules.yaml`, `engine.py`, IDRS).
- **Phase 5:** India-wide GIS healthcare facility finder (OSM import, PostGIS spatial search, OSRM routing, accessibility analysis).
- **Phase 6:** Patient dashboard trends, appointments, doctor observations, ReportLab PDF export, reminders.
- **Phase 7:** RAG-based educational chatbot with safety filters.
- **Phase 8:** Privacy/security hardening, Docker full stack, CI, Hindi/Marathi translations, final report & viva materials.

---

## Dependencies & Environment Notes
- Added in `venv/` (`Python 3.12.4`): `tensorflow 2.19.1`, `opencv-python-headless 4.14.0.94`, `scikit-learn 1.10.0`, `numpy 2.1.3`, `pandas 2.3.3`, `matplotlib 3.11.2`, `Pillow 11.3.0`, `PyYAML 6.0.5`, `imagehash 4.3.2`.
- **Training & Datasets:** APTOS 2019, IDRiD, and trained weights (`ml/artifacts/efficientnet_b0_dr.keras`, `metrics.json`) are not present locally (no local GPU). Run `scripts/prepare_data.py`, `ml/retinal/train.py`, `ml/retinal/calibrate.py`, and `ml/retinal/evaluate.py` on Colab/Kaggle GPU and place artifacts into `ml/artifacts/`. Until then, the app runs honestly in `"Model not available"` mode.

---

## Test & Verification Results
- **Lint (`ruff check app ml scripts tests config.py run.py`):** Passed (`All checks passed!`).
- **Automated Tests (`pytest -v`):** **16 passed in 25.47s** (`tests/test_auth.py`, `tests/test_rbac_consent.py`, `tests/test_csrf.py`, `tests/test_retinal.py`), verifying preprocessing determinism, fundus sanity check, blur/dark/FOV quality gate, nested EfficientNetB0 Grad-CAM shape, unit-sum probability contract, abstention paths, `"Model not available"` fallback, calibration/metrics math, EXIF stripping, magic-byte/size/type rejection, and patient/doctor consent permissions.
- **Live Server Smoke Check:** `run.py` started locally and returned HTTP `200` on `/api/health`, `/`, and `/auth/login`.

---

## Known Issues & Minor Warnings
- `WTForms 3.3.2` emits a `SelectField` tuple choices `DeprecationWarning`; `Pillow 11.3` emits a `mode="RGB"` `DeprecationWarning`; `Keras` emits an `inputs` structure `UserWarning` during nested `backbone_extractor` call in Grad-CAM. None affect runtime correctness.
- ICO follow-up guideline text in `ml/retinal/config.yaml` is marked **UNVERIFIED — needs clinician review** prior to final presentation.

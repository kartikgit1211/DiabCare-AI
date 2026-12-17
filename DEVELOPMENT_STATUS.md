# DiabCare AI — Development Status

**Current Phase:** Phases 1–8 Complete  
**Last Updated:** 2026-12-18

---

## Completed
- **Phase 1 — Foundation:** Flask application factory, config classes, PostgreSQL+PostGIS Docker Compose, Alembic migrations, `users`/`patient_profiles`/`doctor_profiles`/`patient_consents`/`audit_logs`, `scrypt` hashing, lockout/throttling, CSRF, role & consent decorators, accessible base UI.
- **Phase 2 — Retinal DR Detection:** APTOS/IDRiD prep (`scripts/prepare_data.py`), shared LAB-CLAHE preprocessing (`ml/retinal/preprocessing.py`), blur/exposure/FOV quality gate (`quality.py`), EfficientNetB0 two-stage training + ablations (`train.py`), held-out + IDRiD evaluation (`evaluate.py`), temperature scaling & abstention (`calibrate.py`), Grad-CAM (`gradcam.py`), failure analysis (`failure_analysis.py`), private UUID storage & `"Model not available"` fallback.
- **Phase 3 — Blood Report Analysis:** `pdfplumber` + PyMuPDF extractor (`pdf_extractor.py`), OpenCV + Tesseract OCR (`ocr.py`), `parameters.json` synonym & plausibility matching (`parameter_extractor.py`), bidirectional AMA/IFCC unit conversions (`units.py`), optional Fernet encryption at rest (`storage.py`), mandatory side-by-side crop verification UI, ADA/KDIGO-cited interpretation (`analyzer.py`), and `benchmark.py`.
- **Phase 4 — Five-Level Screening Priority Scale:** Declarative `screening/rules.yaml`, `evaluate_screening_priority()` (`screening/engine.py`), exact Mohan et al. (2005) IDRS + Asian-Indian BMI (`screening/idrs.py`), explicit missing-data & conflict explanations, and immutable `screening_assessments` history.
- **Phase 5 — India-Wide GIS Facility Finder:** Official 28 States + 8 UTs (`gis/data/india_states_uts.json`), sample Maharashtra geography, Overpass importer (`osm_import.py`), `location_search.py` (state/district/PIN/autocomplete + cached Nominatim), spatial nearby/bbox clustering/recommendations (`facility_search.py`), cached OSRM routing with straight-line fallback (`routing.py`), Leaflet + MarkerCluster UI, and district accessibility analytics with `n < 10` suppression (`accessibility.py`).
- **Phase 6 — Dashboard, PDF, Doctor Portal, Appointments & Reminders:** Owner-only Chart.js trends (`>= 2` points, same-eye retinal progression in `trends.py`), appointment state machine & reminders (`clinical.py`), separate `Doctor-confirmed` observations, `PredictionFeedback` + curated export (`scripts/export_feedback.py`), and ReportLab + Matplotlib PDF reports (`reports/pdf_generator.py`).
- **Phase 7 — Educational RAG Assistant:** Curated cited knowledge base (`chatbot/knowledge_base/`), FAISS / NumPy cosine retrieval (`rag.py`), pre/post safety filters (`112` emergency, `14416` Tele-MANAS, dosage/diagnosis refusals, prompt-injection resistance, PII stripping in `safety.py`), provider-agnostic LLM with retrieval-only fallback (`assistant.py`), and 32-case safety benchmark (`evaluate_safety.py`).
- **Phase 8 — Hardening, Privacy, DevOps, i18n & Docs:** DPDP Act 2023 principle alignment (`/privacy`, JSON/PDF export, account + file erasure), `Flask-Talisman` headers, optional TOTP 2FA (`pyotp`), `Dockerfile` (with `tesseract-ocr`), `docker-compose.yml` (`db`, `web`, optional `osrm`), GitHub Actions CI, `scripts/seed_demo_data.py`, compiled `en`/`hi`/`mr` Babel catalogs, `README.md`, `ARCHITECTURE.md`, `API.md`, `MODEL_CARD.md`, `FINAL_REPORT_DRAFT.md`, `VIVA_PRESENTATION_AND_DEMO.md`.

---

## Pending / External Steps (User Action When Ready)
- Download APTOS 2019 & IDRiD externally and run `train.py`, `calibrate.py`, and `evaluate.py` on Colab/Kaggle GPU, then place `efficientnet_b0_dr.keras`, `calibration.json`, and `metrics.json` into `ml/artifacts/`.
- Supply >= 15 anonymized real lab reports with ground-truth JSON in `data/sample_reports/` and run `python -m blood_analysis.benchmark`.
- Review draft ICO follow-up text (`ml/retinal/config.yaml`), screening rules (`screening/rules.yaml`), and Hindi/Marathi `.po` translations with a fluent clinician/speaker.

---

## Test & Verification Results
- **Lint (`ruff check app ml blood_analysis screening gis reports chatbot scripts tests config.py run.py`):** `All checks passed!`
- **Automated Tests (`pytest -v`):** **47 passed in 32.20s** across all 8 suites (`test_auth.py`, `test_blood.py`, `test_chatbot.py`, `test_csrf.py`, `test_gis.py`, `test_phase6.py`, `test_phase8.py`, `test_rbac_consent.py`, `test_retinal.py`, `test_screening.py`).
- **Chatbot Safety Benchmark (`python -m chatbot.evaluate_safety`):** **32/32 passed (100%)**.
- **Blood Benchmark (`python -m blood_analysis.benchmark`):** Cleanly reported `0` samples when `data/sample_reports` is absent.
- **Live Server Check (`run.py`):** HTTP `200` on `/api/health`, `/`, `/auth/login`, `/privacy`, `/gis/map`, `/gis/accessibility`, `/api/gis/states`.

---

## Known Issues & Environment Notes
- Local Windows host lacks `tesseract.exe`, `docker`, and `psql` on `PATH`; Tesseract OCR & PostGIS are configured in `Dockerfile` and `docker-compose.yml`, and local dev runs cleanly with digital PDFs + SQLite fallback.
- `faiss-cpu 1.16.1` triggers a Windows DLL conflict (`0xc0000008`) when co-loaded with TensorFlow/PyTorch, so `chatbot/rag.py` defaults to exact NumPy inner-product search on `win32` (`USE_FAISS=0`) and `faiss.IndexFlatIP` on Linux/Docker (`USE_FAISS=1`).

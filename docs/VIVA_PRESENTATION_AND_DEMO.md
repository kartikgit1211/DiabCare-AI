# Viva Presentation Outline & 10-Minute Demo Script

## Slide Outline (14 Slides)
1. **Title & Disclaimer:** DiabCare AI — Academic Diabetes & Retinal Screening Support for India.
2. **Problem Statement & Motivation:** Screening gaps in India, uncalibrated AI risks, fragmented lab/eye/clinic workflows.
3. **System Architecture:** Flask Factory + Blueprints, PostgreSQL/PostGIS, ML, OCR, Rule Engine, RAG, ReportLab.
4. **Database & Privacy Design:** ER overview, EXIF stripping, Fernet encryption, DPDP-aligned erasure & export.
5. **Authentication, Consent & Audit Logs:** `scrypt` hashing, manual admin doctor approval, scoped/expiring consent, `audit_logs`.
6. **Retinal DR Pipeline:** pHash deduplication, shared LAB CLAHE, blur/exposure/FOV quality gate, EfficientNetB0 two-stage training.
7. **Calibration, Abstention & Grad-CAM:** Temperature scaling, coverage-vs-accuracy trade-off, honest `"Model not available"` fallback.
8. **Blood Report OCR & Mandatory Verification:** `pdfplumber`/PyMuPDF + OpenCV/Tesseract, `parameters.json`, unit conversions, side-by-side crop verification.
9. **Five-Level Screening Priority Scale:** `rules.yaml`, Mohan et al. IDRS, missing-data & conflict handling, non-staging disclaimer.
10. **India-Wide GIS Facility Finder:** 28 States + 8 UTs, PostGIS `ST_DWithin`/Haversine, OSRM routing fallback, recommendation weights.
11. **District Healthcare Accessibility Analytics:** Travel-time bands, OSM completeness audit, small-group suppression (`n < 10`).
12. **Patient Trends, Doctor Portal & PDF Reports:** Same-eye progression check, `>= 2` readings rule, appointment state machine, ReportLab PDF.
13. **Safety-Filtered RAG Educational Assistant:** FAISS retrieval, pre/post filters (`112`, `14416`), prompt-injection resistance, 100% safety eval pass rate.
14. **Testing Summary, Limitations & Future Scope:** `pytest` software tests vs ML evaluation vs clinical validation.

---

## 10-Minute Live Demo Script
- **Min 0–2 (Auth & Consent):** Log in as Admin -> show pending doctor approval & audit logs. Log in as Demo Patient -> show consent grant to Demo Doctor.
- **Min 2–4 (Retinal Screening):** Upload synthetic fundus image -> show EXIF strip, quality gate score, `"Model not available"` (or Grad-CAM + probabilities if weights are loaded).
- **Min 4–6 (Blood Report Verification & Priority Scale):** Upload digital lab PDF -> show mandatory verification screen with crop -> correct HbA1c -> view ADA/KDIGO status chips -> run Five-Level Priority Scale with IDRS.
- **Min 6–8 (India Map & Accessibility):** Open `/gis/map` -> select Maharashtra / Pune / PIN `411001` -> run recommendation & OSRM/fallback directions -> open `/gis/accessibility`.
- **Min 8–10 (Trends, PDF & Chatbot):** Show `/patient/trends`, download ReportLab PDF (`/patient/report.pdf`), and ask `/patient/chatbot` one educational question + one dosage refusal / emergency `112` safety test.

## Fallback Plan During Viva
- **If internet/OSRM/tiles are unavailable:** Show cached/local API JSON results, straight-line Haversine routing fallback, and pre-rendered accessibility charts.
- **If Tesseract or GPU weights are absent on demo laptop:** Digital PDF extraction runs without Tesseract, and retinal screening cleanly demonstrates quality gating + `"Model not available"` without crashing; show Colab evaluation plots (`metrics.json`, confusion matrices) offline.

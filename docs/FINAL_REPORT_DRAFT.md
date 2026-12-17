# Final-Year CS Engineering Project Report Draft — DiabCare AI

> **Note on Citations:** Only verified primary sources checked during development are cited below. Additional literature survey papers to be expanded by the student are marked **`[TO VERIFY]`**.

---

## Abstract
DiabCare AI is a full-stack web screening-support platform built for academic demonstration in India. It integrates (1) diabetic retinopathy (DR) grading from retinal fundus photography using EfficientNetB0 transfer learning, temperature-scaled calibration, quality-gated abstention, and Grad-CAM attention overlays; (2) laboratory blood report extraction via digital PDF parsing and OpenCV+Tesseract OCR with a mandatory patient verification step; (3) a transparent, YAML-driven five-level screening priority scale incorporating the Indian Diabetes Risk Score (IDRS); and (4) an India-wide OpenStreetMap/PostGIS healthcare facility finder with OSRM road routing and district-level accessibility analytics. Designed around privacy-by-design and consent-enforced access control, the system explicitly frames all outputs as non-diagnostic screening indicators.

## 1. Introduction
Diabetes mellitus and its microvascular complications—particularly diabetic retinopathy and diabetic kidney disease—pose a major public health burden in India, where screening access is uneven across urban and rural districts. Early triage tools can help organize patient lab reports, highlight screening indicators, and connect individuals to eye care and diabetes clinics.

## 2. Problem Statement
Existing standalone prototypes often suffer from uncalibrated AI overconfidence on blurry retinal images, unverified OCR lab numbers, opaque black-box risk scores, lack of patient consent controls, and static/fabricated hospital lists. DiabCare AI addresses these gaps in one cohesive, verifiable, open-source-aligned academic architecture.

## 3. Objectives
1. Build role-based authentication and time-bounded, revocable patient consent with immutable audit logging.
2. Implement an EfficientNetB0 retinal DR screening pipeline with quality gating, calibration, abstention, Grad-CAM, and external validation support.
3. Build a hybrid PDF/OCR lab extractor with unit conversions and mandatory patient verification prior to ADA/KDIGO threshold interpretation.
4. Design a transparent, rule-based five-level screening priority scale with IDRS integration.
5. Implement an India-wide GIS healthcare facility finder (all 28 states and 8 UTs) with spatial search, OSRM routing fallback, and district accessibility analysis.
6. Provide patient trend dashboards, doctor review portals, ReportLab PDF export, and a safety-filtered RAG educational assistant.

## 4. Literature Review
- **ADA Standards of Care in Diabetes (2024/2025):** Defines glycemic diagnostic thresholds for HbA1c, FPG, and 2-hour 75 g OGTT.
- **ICO Guidelines for Diabetic Eye Care (2017):** Defines ICDR DR severity grades (0–4), referral thresholds (Moderate NPDR+), and re-examination intervals.
- **KDIGO Clinical Practice Guideline for CKD (2024):** Classifies eGFR (`G1`–`G5`) and Urine ACR (`A1`–`A3`).
- **Mohan et al., JAPI (2005):** Introduced the Indian Diabetes Risk Score (IDRS) from the CURES-24 cohort in Chennai (`0`–`100` scale, high risk `>= 60`).
- **EfficientNet (Tan & Le, 2019) & Grad-CAM (Selvaraju et al., 2017):** `[TO VERIFY exact bibliographic details before final submission]`.
- **APTOS 2019 & IDRiD Datasets (Porwal et al., 2018):** `[TO VERIFY exact IEEE DataPort DOI before final submission]`.

## 5. Existing Systems
Existing apps typically focus on a single modality (only retinal classification or only glucose logging), omit quality gates/abstention, lack mandatory OCR verification, or rely on static mock hospital tables.

## 6. Proposed System
A modular Flask + SQLAlchemy + PostGIS web platform separating ML training/evaluation (`ml/`), OCR/interpretation (`blood_analysis/`), declarative triage rules (`screening/`), GIS search/routing (`gis/`), PDF generation (`reports/`), and RAG safety (`chatbot/`).

## 7. Feasibility Study
- **Technical:** Runs training on GPU (Colab/Kaggle) and serves lightweight CPU inference, OCR, spatial queries, and FAISS retrieval inside standard Python 3.12 / Docker containers.
- **Operational & Ethical:** Framed strictly as a screening-support academic tool; manual admin approval for doctors; DPDP Act 2023 principle alignment (design only).

## 8. System Architecture
See [ARCHITECTURE.md](ARCHITECTURE.md) for the full Mermaid component diagram.

## 9. Data Flow Diagrams (DFD)
- **Level 0:** Patient/Doctor/Admin <-> DiabCare AI <-> PostgreSQL/PostGIS & Private Storage (`instance/uploads/`).
- **Level 1:** Upload -> Validation & EXIF Strip -> Quality Gate / OCR -> Mandatory Verification -> Rule Engine -> PDF / Doctor Review.

## 10. UML Diagrams
- **Use-Case:** Patient (upload, verify, consent, map, chatbot, PDF), Doctor (approve-gated review, observe, appointments), Admin (approve doctors, audit logs).
- **Activity & Sequence:** Consent grant -> Doctor views patient -> Audit log written -> Patient revokes -> Immediate `403`.

## 11. ER Diagram & 12. Database Design
See [ARCHITECTURE.md](ARCHITECTURE.md) ER diagram and `app/models/` (`users`, `patient_profiles`, `doctor_profiles`, `patient_consents`, `audit_logs`, `model_versions`, `retinal_images`, `retinal_predictions`, `blood_reports`, `blood_parameters`, `screening_assessments`, GIS tables, `appointments`, `reminders`, `doctor_observations`, `prediction_feedback`, `chatbot_conversations`, `chatbot_messages`).

## 13. Algorithms
- **Retinal DR:** Two-stage EfficientNetB0 transfer learning, pHash deduplication, LAB CLAHE, Laplacian variance blur gate, NLL temperature scaling, Grad-CAM.
- **Blood Extraction:** `pdfplumber`/PyMuPDF + OpenCV deskew/adaptive threshold + Tesseract `image_to_data` + regex/table synonym matcher + AMA SI unit conversion.
- **Screening Priority:** Declarative rule evaluator (`screening/engine.py`) + Mohan et al. IDRS.
- **GIS:** Haversine great-circle distance, PostGIS `ST_DWithin` / bounding-box spatial filter, OSRM routing with straight-line fallback, small-group suppression (`n < 10`).

## 14. Implementation
Detailed file-by-file summary maintained in [CODE_MAP.md](CODE_MAP.md).

## 15. Testing
Software testing (`pytest` unit & integration suites) is kept strictly separate from ML evaluation (`evaluate.py`) and clinical validation (not performed). All `pytest` runs execute against synthetic fixtures (`is_synthetic=True`).

## 16. Results & 17. Failure Analysis
- Measured software test and chatbot safety benchmark pass rates are recorded directly from `pytest` and `chatbot/evaluate_safety.py`.
- Model metrics (`metrics.json`), confusion matrices, calibration curves, and `failure_analysis.md` are populated directly by running `evaluate.py`, `calibrate.py`, and `failure_analysis.py` on APTOS 2019 and IDRiD.

## 18. Limitations
- Not clinically validated; not a medical device; cannot diagnose.
- Fundus photography cannot assess Diabetic Macular Edema (DME) thickness/OCT.
- OpenStreetMap facility coverage across India is uneven; OSRM demo server is rate-limited.
- Tesseract OCR requires clean scans and manual patient verification.

## 19. Future Scope
- Formal prospective clinical validation with ethics committee oversight.
- TFLite quantization for offline Android screening.
- Self-hosted regional OSRM + full India PIN/GeoJSON import + ABDM sandbox integration.

## 20. Conclusion
DiabCare AI demonstrates how transparent ML calibration, human-in-the-loop OCR verification, explainable triage rules, consent-enforced access, and open geospatial data can be engineered responsibly into an end-to-end screening-support platform.

## 21. References
1. American Diabetes Association. *Standards of Care in Diabetes — Diagnosis and Classification of Diabetes*, 2024/2025.
2. International Council of Ophthalmology (ICO). *ICO Guidelines for Diabetic Eye Care*, 2017.
3. KDIGO CKD Work Group. *KDIGO 2024 Clinical Practice Guideline for the Evaluation and Management of Chronic Kidney Disease*, 2024.
4. Mohan V, Deepa R, Deepa M, Somannavar S, Datta M. "A simplified Indian Diabetes Risk Score for screening for undiagnosed diabetic subjects." *J Assoc Physicians India (JAPI)*, 2005;53:759-763.
5. AMA Manual of Style — SI Clinical Chemistry Conversion Factors (Glucose, Lipids, Creatinine).
6. Ministry of Health & Family Welfare (India) — Tele-MANAS (`14416`) and National Emergency (`112`).
7. `[TO VERIFY]` Tan M, Le QV. EfficientNet (ICML 2019).
8. `[TO VERIFY]` Selvaraju RR et al. Grad-CAM (ICCV 2017).
9. `[TO VERIFY]` Porwal P et al. Indian Diabetic Retinopathy Image Dataset (IDRiD), IEEE DataPort, 2018.

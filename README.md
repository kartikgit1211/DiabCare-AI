# DiabCare AI

An academic final-year CS engineering web platform supporting **diabetic retinopathy (DR) screening**, **blood report OCR & interpretation**, a **transparent five-level screening priority scale**, and an **India-wide GIS healthcare facility finder**.

> **Disclaimer:** DiabCare AI is an academic demonstration and screening-support tool ONLY. It is **NOT** a medical device, **NOT** clinically validated, and does **NOT** diagnose. Always consult a qualified doctor.

---

## Core Modules
1. **Retinal DR Screening (`ml/retinal/`):** Shared LAB-CLAHE preprocessing, blur/exposure/FOV quality gate, EfficientNetB0 two-stage transfer learning, temperature-scaled calibration, confidence/quality abstention, Grad-CAM attention overlays, and `metrics.json`-driven reporting.
2. **Blood Report Analysis (`blood_analysis/`):** `pdfplumber` + PyMuPDF digital/raster extraction, OpenCV + Tesseract OCR with word bounding boxes, canonical synonym mapping (`parameters.json`), bidirectional SI/conventional unit conversions, mandatory side-by-side patient verification, and ADA/KDIGO-cited interpretation.
3. **Five-Level Screening Priority Scale (`screening/`):** Human-readable YAML rules (`rules.yaml`), Mohan et al. (2005) Indian Diabetes Risk Score (IDRS), explicit missing-data & conflict explanations.
4. **India-Wide GIS Facility Finder (`gis/`):** All 28 States and 8 Union Territories, district/city/PIN/GPS search, PostGIS `ST_DWithin` (or SQLite Haversine fallback), OSRM road routing with straight-line fallback, transparent weighted recommendations, and district-level accessibility analytics with small-group privacy suppression (`n < 10`).
5. **Doctor Portal, Trends, PDF & Assistant (`app/`, `reports/`, `chatbot/`):** Admin-approved doctors, revocable scoped patient consents, appointment requests, Chart.js trends (strictly owner-only, `>= 2` points, same-eye retinal progression), ReportLab PDF reports, and a FAISS RAG educational chatbot with pre/post safety filters (`112` emergency, `14416` Tele-MANAS).

---

## Local Setup (Windows / Linux)

```bash
python -m venv venv
# Windows: .\venv\Scripts\activate  |  Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
flask --app run.py db upgrade
```

### Seed Clearly Labelled Synthetic Demo Data
```bash
python scripts/seed_demo_data.py
```
Creates clearly flagged `is_synthetic=True` demo accounts (`demo.patient@diabcare.local` / `DemoPatient123!`, `demo.doctor@diabcare.local` / `DemoDoctor123!`, `demo.admin@diabcare.local` / `DemoAdmin123!`), synthetic reports, and sample facilities.

### Run Locally
```bash
python run.py
```
Visit `http://127.0.0.1:5000`.

### Docker Compose (App + PostgreSQL/PostGIS + Optional OSRM)
```bash
docker compose up --build
# Optional regional OSRM routing service:
docker compose --profile osrm up
```

---

## Training, Evaluation & Data Import Commands
- **Retinal Data Splits:** `python scripts/prepare_data.py --aptos-dir data/raw/aptos2019 --idrid-dir data/raw/idrid`
- **Train Model (on GPU/Colab):** `python ml/retinal/train.py`
- **Calibrate Validation Temperature:** `python ml/retinal/calibrate.py`
- **Evaluate Internal + External IDRiD:** `python ml/retinal/evaluate.py`
- **Failure Analysis:** `python ml/retinal/failure_analysis.py`
- **Blood Extraction Benchmark:** `python blood_analysis/benchmark.py --samples-dir data/sample_reports`
- **Import OpenStreetMap Facilities (e.g. Maharashtra):** `python gis/osm_import.py --state Maharashtra`
- **Chatbot Safety Evaluation:** `python chatbot/evaluate_safety.py`

---

## Testing & Linting
```bash
ruff check app ml blood_analysis screening gis reports chatbot scripts tests config.py run.py
pytest -v
```

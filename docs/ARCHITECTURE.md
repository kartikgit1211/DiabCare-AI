# System Architecture & Entity-Relationship Design

## High-Level Architecture

```mermaid
flowchart LR
    U["Patient / Doctor / Admin Browser"] -->|"HTTPS + CSRF + Session Cookie"| F["Flask App Factory (Talisman, Limiter, Babel, Login)"]
    F --> BP["Blueprints: auth / patient / doctor / admin / gis / api"]
    BP --> SEC["Services: Consent, Audit, Storage (Fernet), Trends, Clinical"]
    BP --> ML["ml/retinal: Preprocessing, Quality Gate, EfficientNetB0, Grad-CAM"]
    BP --> BLD["blood_analysis: pdfplumber, PyMuPDF, OpenCV+Tesseract OCR, Analyzer"]
    BP --> SCR["screening: rules.yaml + IDRS Engine"]
    BP --> GIS["gis: OSM Importer, Spatial Search, OSRM Router, Accessibility"]
    BP --> RAG["chatbot: Safety Filters + FAISS RAG + Provider-Agnostic LLM"]
    BP --> PDF["reports: ReportLab + Matplotlib PDF"]
    SEC --> DB["PostgreSQL 15 + PostGIS (SQLite fallback in local dev/test)"]
    SEC --> PRIV["instance/uploads/ (Private Storage outside static/)"]
```

## Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o| patient_profiles : has
    users ||--o| doctor_profiles : has
    users ||--o{ patient_consents : grants_or_receives
    users ||--o{ audit_logs : triggers
    users ||--o{ retinal_images : uploads
    retinal_images ||--o| retinal_predictions : produces
    model_versions ||--o{ retinal_predictions : versions
    users ||--o{ blood_reports : uploads
    blood_reports ||--o{ blood_parameters : contains
    users ||--o{ screening_assessments : evaluates
    users ||--o{ doctor_observations : writes_or_receives
    users ||--o{ appointments : books_or_reviews
    users ||--o{ reminders : schedules
    users ||--o{ chatbot_conversations : owns
    chatbot_conversations ||--o{ chatbot_messages : contains
    indian_states ||--o{ indian_districts : contains
    healthcare_facilities ||--o{ facility_specialties : offers
```

"""Seed clearly labelled synthetic demo data (is_synthetic=True) for academic demos."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app import create_app
from app.extensions import db
from app.models.blood import BloodParameter, BloodReport
from app.models.gis import HealthcareFacility
from app.models.screening import ScreeningAssessment
from app.models.user import DoctorProfile, PatientProfile, User
from app.services.consent import grant_consent
from gis.boundaries import load_sample_maharashtra_geography
from gis.osm_import import import_overpass_elements


def seed_demo() -> None:
    """Populate synthetic demo accounts, lab reports, and sample facilities."""
    load_sample_maharashtra_geography()

    admin = User.query.filter_by(email="demo.admin@diabcare.local").first()
    if admin is None:
        admin = User(
            email="demo.admin@diabcare.local",
            role="admin",
            full_name="Demo System Admin",
            is_synthetic=True,
        )
        admin.set_password("DemoAdmin123!")
        db.session.add(admin)

    doc = User.query.filter_by(email="demo.doctor@diabcare.local").first()
    if doc is None:
        doc = User(
            email="demo.doctor@diabcare.local",
            role="doctor",
            full_name="Dr. Ananya Deshmukh (Demo)",
            is_synthetic=True,
        )
        doc.set_password("DemoDoctor123!")
        db.session.add(doc)
        db.session.flush()
        db.session.add(
            DoctorProfile(
                user_id=doc.id,
                registration_number="DEMO-MMC-001",
                medical_council="Maharashtra Medical Council (Demo)",
                specialization="Ophthalmology",
                city="Pune",
                state="Maharashtra",
                approval_status="approved",
            )
        )

    pat = User.query.filter_by(email="demo.patient@diabcare.local").first()
    if pat is None:
        pat = User(
            email="demo.patient@diabcare.local",
            role="patient",
            full_name="Demo Patient",
            is_synthetic=True,
        )
        pat.set_password("DemoPatient123!")
        db.session.add(pat)
        db.session.flush()
        db.session.add(
            PatientProfile(
                user_id=pat.id,
                state="Maharashtra",
                district="Pune",
                city="Pune",
                pincode="411001",
                known_diabetes=False,
            )
        )
    db.session.commit()

    grant_consent(pat.id, doc.id, scope="all_screening", duration_days=30, notes="Demo consent")

    if BloodReport.query.filter_by(patient_id=pat.id).count() == 0:
        for days_ago, a1c, fbs in [(60, 6.1, 114.0), (5, 6.4, 121.0)]:
            rep = BloodReport(
                patient_id=pat.id,
                original_filename=f"demo_synthetic_report_{days_ago}d.pdf",
                storage_path="uploads/blood/demo_synthetic.pdf",
                sha256="0" * 64,
                file_type="pdf",
                status="verified",
                verified_at=datetime.now(UTC) - timedelta(days=days_ago),
                is_synthetic=True,
            )
            db.session.add(rep)
            db.session.flush()
            db.session.add_all(
                [
                    BloodParameter(
                        blood_report_id=rep.id,
                        param_key="hba1c",
                        display_name="HbA1c (Glycated Hemoglobin)",
                        extracted_value=a1c,
                        verified_value=a1c,
                        unit="%",
                        source="synthetic_demo",
                        interpretation_status="borderline",
                        interpretation_text="DEMO SYNTHETIC DATA: Prediabetes screening range.",
                    ),
                    BloodParameter(
                        blood_report_id=rep.id,
                        param_key="fasting_glucose",
                        display_name="Fasting Plasma Glucose (FPG / FBS)",
                        extracted_value=fbs,
                        verified_value=fbs,
                        unit="mg/dL",
                        source="synthetic_demo",
                        interpretation_status="borderline",
                        interpretation_text="DEMO SYNTHETIC DATA: Impaired fasting glucose range.",
                    ),
                ]
            )

    if ScreeningAssessment.query.filter_by(patient_id=pat.id).count() == 0:
        db.session.add(
            ScreeningAssessment(
                patient_id=pat.id,
                stage=2,
                stage_title="Increased risk",
                status="provisional",
                provisional=True,
                triggered_rules='["R2_INCREASED_RISK"]',
                inputs_snapshot='{"hba1c": 6.4, "fasting_glucose": 121.0}',
                missing_inputs='["Retinal DR grade", "eGFR"]',
                why_text="DEMO SYNTHETIC DATA: Prediabetes-range HbA1c and fasting glucose without diabetes-range values.",
                next_step="Discuss confirmatory testing with your physician.",
                rules_version="1.0.0-draft",
                is_synthetic=True,
            )
        )

    if HealthcareFacility.query.count() == 0:
        import_overpass_elements(
            [
                {
                    "type": "node",
                    "id": 90001,
                    "lat": 18.5204,
                    "lon": 73.8567,
                    "tags": {"name": "Demo Pune Eye Hospital", "amenity": "hospital", "healthcare:speciality": "ophthalmology"},
                },
                {
                    "type": "node",
                    "id": 90002,
                    "lat": 18.5280,
                    "lon": 73.8470,
                    "tags": {"name": "Demo Pune Diabetes Centre", "amenity": "clinic", "healthcare:speciality": "diabetology"},
                },
            ],
            state_name="Maharashtra",
            default_district="Pune",
        )
        for fac in HealthcareFacility.query.all():
            fac.is_synthetic = True
            fac.verification_status = "DEMO MODE - synthetic sample"

    db.session.commit()


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        seed_demo()
        print("Seeded clearly labelled synthetic demo data (is_synthetic=True).")

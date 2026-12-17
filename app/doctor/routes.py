"""Doctor portal routes (consented patients only)."""

from flask import abort, render_template
from flask_login import current_user

from app.doctor import doctor_bp
from app.extensions import db
from app.models.user import User
from app.services.audit import log_event
from app.services.consent import get_consented_patients_for_doctor
from app.services.decorators import consent_required, role_required


@doctor_bp.route("/dashboard")
@role_required("doctor")
def dashboard():
    active_consents = get_consented_patients_for_doctor(current_user.id)
    return render_template(
        "doctor/dashboard.html",
        active_consents=active_consents,
        doctor_profile=current_user.doctor_profile,
    )


@doctor_bp.route("/patients/<int:patient_id>")
@consent_required(patient_arg="patient_id")
def view_patient(patient_id: int):
    patient = db.session.get(User, patient_id)
    if patient is None or patient.role != "patient":
        abort(404)

    log_event(
        action="doctor.view_patient",
        resource_type="patient_record",
        resource_id=patient.id,
        actor=current_user,
    )
    return render_template("doctor/patient_detail.html", patient=patient)

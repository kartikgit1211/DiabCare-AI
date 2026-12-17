"""Doctor portal routes (consented patients only)."""

from flask import abort, render_template, send_file
from flask_login import current_user

from app.doctor import doctor_bp
from app.extensions import db
from app.models.retinal import RetinalImage
from app.models.user import User
from app.services.audit import log_event
from app.services.consent import get_consented_patients_for_doctor, has_active_consent
from app.services.decorators import consent_required, role_required
from app.services.storage import resolve_private_path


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

    can_view_retinal = has_active_consent(
        doctor_id=current_user.id, patient_id=patient_id, required_scope="retinal_only"
    )
    retinal_images = (
        RetinalImage.query.filter_by(patient_id=patient_id)
        .order_by(RetinalImage.created_at.desc())
        .all()
        if can_view_retinal
        else []
    )

    log_event(
        action="doctor.view_patient",
        resource_type="patient_record",
        resource_id=patient.id,
        actor=current_user,
    )
    return render_template(
        "doctor/patient_detail.html",
        patient=patient,
        can_view_retinal=can_view_retinal,
        retinal_images=retinal_images,
    )


@doctor_bp.route("/patients/<int:patient_id>/retinal/<int:image_id>/image")
@consent_required(scope="retinal_only", patient_arg="patient_id")
def view_patient_retinal_image(patient_id: int, image_id: int):
    record = RetinalImage.query.filter_by(id=image_id, patient_id=patient_id).first()
    if record is None:
        abort(404)
    return send_file(resolve_private_path(record.storage_path), mimetype="image/png")


@doctor_bp.route("/patients/<int:patient_id>/retinal/<int:image_id>/gradcam")
@consent_required(scope="retinal_only", patient_arg="patient_id")
def view_patient_retinal_gradcam(patient_id: int, image_id: int):
    record = RetinalImage.query.filter_by(id=image_id, patient_id=patient_id).first()
    if record is None or record.prediction is None or not record.prediction.gradcam_path:
        abort(404)
    return send_file(resolve_private_path(record.prediction.gradcam_path), mimetype="image/png")

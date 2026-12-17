"""Doctor portal routes (consented patients only)."""

from datetime import UTC, datetime
from io import BytesIO

from flask import abort, flash, redirect, render_template, request, send_file, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.doctor import doctor_bp
from app.extensions import db
from app.models.blood import BloodReport
from app.models.clinical import Appointment, DoctorObservation
from app.models.retinal import RetinalImage
from app.models.screening import ScreeningAssessment
from app.models.user import User
from app.services.audit import log_event
from app.services.clinical import (
    add_doctor_observation,
    record_prediction_feedback,
    transition_appointment_status,
)
from app.services.consent import get_consented_patients_for_doctor, has_active_consent
from app.services.decorators import consent_required, role_required
from app.services.storage import resolve_private_path
from reports.pdf_generator import generate_patient_pdf_report


@doctor_bp.route("/dashboard")
@role_required("doctor")
def dashboard():
    active_consents = get_consented_patients_for_doctor(current_user.id)
    appointments = (
        Appointment.query.filter_by(doctor_id=current_user.id)
        .order_by(Appointment.preferred_datetime.asc())
        .all()
    )
    return render_template(
        "doctor/dashboard.html",
        active_consents=active_consents,
        appointments=appointments,
        doctor_profile=current_user.doctor_profile,
    )


@doctor_bp.route("/appointments/<int:appt_id>/status", methods=["POST"])
@role_required("doctor")
def update_appointment(appt_id: int):
    appt = Appointment.query.filter_by(id=appt_id, doctor_id=current_user.id).first_or_404()
    new_status = request.form.get("status", "").strip()
    note = request.form.get("doctor_note")
    sched_str = (request.form.get("scheduled_datetime") or "").strip()
    sched_dt = datetime.fromisoformat(sched_str).replace(tzinfo=UTC) if sched_str else None
    try:
        transition_appointment_status(
            appt, new_status, actor=current_user, doctor_note=note, scheduled_dt=sched_dt
        )
        flash(_("Appointment updated."), "success")
    except (ValueError, PermissionError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("doctor.dashboard"))


@doctor_bp.route("/patients/<int:patient_id>")
@consent_required(patient_arg="patient_id")
def view_patient(patient_id: int):
    patient = db.session.get(User, patient_id)
    if patient is None or patient.role != "patient":
        abort(404)

    can_view_retinal = has_active_consent(
        doctor_id=current_user.id, patient_id=patient_id, required_scope="retinal_only"
    )
    can_view_blood = has_active_consent(
        doctor_id=current_user.id, patient_id=patient_id, required_scope="blood_only"
    )
    retinal_images = (
        RetinalImage.query.filter_by(patient_id=patient_id)
        .order_by(RetinalImage.created_at.desc())
        .all()
        if can_view_retinal
        else []
    )
    blood_reports = (
        BloodReport.query.filter_by(patient_id=patient_id, status="verified")
        .order_by(BloodReport.created_at.desc())
        .all()
        if can_view_blood
        else []
    )
    assessments = (
        ScreeningAssessment.query.filter_by(patient_id=patient_id)
        .order_by(ScreeningAssessment.created_at.desc())
        .all()
    )
    observations = (
        DoctorObservation.query.filter_by(patient_id=patient_id)
        .order_by(DoctorObservation.created_at.desc())
        .all()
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
        can_view_blood=can_view_blood,
        retinal_images=retinal_images,
        blood_reports=blood_reports,
        assessments=assessments,
        observations=observations,
    )


@doctor_bp.route("/patients/<int:patient_id>/observe", methods=["POST"])
@consent_required(patient_arg="patient_id")
def add_observation(patient_id: int):
    text = (request.form.get("observation_text") or "").strip()
    recs = request.form.get("recommendations")
    if not text:
        flash(_("Observation text cannot be empty."), "warning")
        return redirect(url_for("doctor.view_patient", patient_id=patient_id))
    add_doctor_observation(
        doctor=current_user,
        patient_id=patient_id,
        observation_text=text,
        recommendations=recs,
    )
    flash(_("Doctor-confirmed observation recorded separately from AI results."), "success")
    return redirect(url_for("doctor.view_patient", patient_id=patient_id))


@doctor_bp.route("/patients/<int:patient_id>/retinal/<int:prediction_id>/feedback", methods=["POST"])
@consent_required(scope="retinal_only", patient_arg="patient_id")
def submit_prediction_feedback(patient_id: int, prediction_id: int):
    try:
        corrected = int(request.form["corrected_grade"])
        comment = request.form.get("comment")
        record_prediction_feedback(
            doctor=current_user,
            prediction_id=prediction_id,
            corrected_grade=corrected,
            comment=comment,
        )
        flash(_("Prediction feedback recorded for future curated review."), "info")
    except (ValueError, KeyError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("doctor.view_patient", patient_id=patient_id))


@doctor_bp.route("/patients/<int:patient_id>/report.pdf")
@consent_required(scope="all_screening", patient_arg="patient_id")
def download_patient_pdf(patient_id: int):
    patient = db.session.get(User, patient_id)
    if patient is None or patient.role != "patient":
        abort(404)
    pdf_bytes = generate_patient_pdf_report(patient)
    log_event(
        action="doctor.report_pdf_downloaded",
        resource_type="patient_report",
        resource_id=patient.id,
        actor=current_user,
    )
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"diabcare_patient_{patient.id}_report.pdf",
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

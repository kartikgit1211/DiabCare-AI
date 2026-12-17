"""Patient dashboard, consent management, and retinal screening routes."""

import json

from flask import abort, current_app, flash, redirect, render_template, send_file, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.models.consent import PatientConsent
from app.models.retinal import RetinalImage
from app.models.user import DoctorProfile, User
from app.patient import patient_bp
from app.patient.forms import GrantConsentForm, RetinalUploadForm
from app.services.consent import grant_consent, revoke_consent
from app.services.decorators import role_required
from app.services.retinal import process_retinal_upload
from app.services.storage import resolve_private_path
from ml.retinal.predict import load_metrics_summary


@patient_bp.route("/dashboard")
@role_required("patient")
def dashboard():
    consents = (
        PatientConsent.query.filter_by(patient_id=current_user.id)
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    active_count = sum(1 for c in consents if c.is_currently_active)
    recent_retinal = (
        RetinalImage.query.filter_by(patient_id=current_user.id)
        .order_by(RetinalImage.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "patient/dashboard.html",
        profile=current_user.patient_profile,
        active_consent_count=active_count,
        recent_retinal=recent_retinal,
    )


@patient_bp.route("/consents", methods=["GET", "POST"])
@role_required("patient")
def consents():
    approved_doctors = (
        User.query.join(DoctorProfile, DoctorProfile.user_id == User.id)
        .filter(
            User.role == "doctor",
            User.is_active.is_(True),
            DoctorProfile.approval_status == "approved",
        )
        .order_by(User.full_name.asc())
        .all()
    )

    form = GrantConsentForm()
    form.doctor_id.choices = [
        (
            doc.id,
            f"Dr. {doc.full_name} — {doc.doctor_profile.specialization}"
            + (f" ({doc.doctor_profile.city})" if doc.doctor_profile.city else ""),
        )
        for doc in approved_doctors
    ]

    if form.validate_on_submit():
        try:
            grant_consent(
                patient_id=current_user.id,
                doctor_id=form.doctor_id.data,
                scope=form.scope.data,
                duration_days=form.duration_days.data,
                notes=form.notes.data.strip() if form.notes.data else None,
                actor=current_user,
            )
            flash(_("Consent granted to the selected doctor."), "success")
            return redirect(url_for("patient.consents"))
        except ValueError as exc:
            flash(str(exc), "danger")

    existing_consents = (
        PatientConsent.query.filter_by(patient_id=current_user.id)
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    return render_template(
        "patient/consents.html",
        form=form,
        consents=existing_consents,
        has_approved_doctors=len(approved_doctors) > 0,
    )


@patient_bp.route("/consents/<int:consent_id>/revoke", methods=["POST"])
@role_required("patient")
def revoke(consent_id: int):
    revoked = revoke_consent(
        consent_id=consent_id,
        patient_id=current_user.id,
        actor=current_user,
    )
    if revoked is None:
        flash(_("Consent record not found."), "warning")
    else:
        flash(_("Consent revoked immediately."), "info")
    return redirect(url_for("patient.consents"))


@patient_bp.route("/retinal/upload", methods=["GET", "POST"])
@role_required("patient")
def retinal_upload():
    form = RetinalUploadForm()
    if form.validate_on_submit():
        try:
            image_record = process_retinal_upload(
                patient_id=current_user.id,
                file_storage=form.image.data,
                eye_side=form.eye_side.data,
                captured_on=form.captured_on.data,
                max_bytes=int(current_app.config.get("RETINAL_MAX_BYTES", 10 * 1024 * 1024)),
            )
            flash(_("Retinal image processed."), "success")
            return redirect(url_for("patient.retinal_result", image_id=image_record.id))
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template("patient/retinal_upload.html", form=form)


def _build_retinal_view_context(image_record: RetinalImage) -> dict:
    pred = image_record.prediction
    probabilities = (
        json.loads(pred.probabilities_json) if pred and pred.probabilities_json else None
    )
    quality_reasons = (
        json.loads(image_record.quality_reasons_json)
        if image_record.quality_reasons_json
        else []
    )
    metrics_summary = load_metrics_summary()
    return {
        "image": image_record,
        "prediction": pred,
        "probabilities": probabilities,
        "quality_reasons": quality_reasons,
        "metrics_summary": metrics_summary,
    }


@patient_bp.route("/retinal/<int:image_id>")
@role_required("patient")
def retinal_result(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None:
        abort(404)
    ctx = _build_retinal_view_context(image_record)
    return render_template("patient/retinal_result.html", **ctx)


@patient_bp.route("/retinal/<int:image_id>/image")
@role_required("patient")
def retinal_image_file(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None:
        abort(404)
    path = resolve_private_path(image_record.storage_path)
    return send_file(path, mimetype="image/png")


@patient_bp.route("/retinal/<int:image_id>/gradcam")
@role_required("patient")
def retinal_gradcam_file(image_id: int):
    image_record = RetinalImage.query.filter_by(id=image_id, patient_id=current_user.id).first()
    if image_record is None or image_record.prediction is None or not image_record.prediction.gradcam_path:
        abort(404)
    path = resolve_private_path(image_record.prediction.gradcam_path)
    return send_file(path, mimetype="image/png")

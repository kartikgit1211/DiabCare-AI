"""Patient dashboard and consent management routes."""

from flask import flash, redirect, render_template, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.models.consent import PatientConsent
from app.models.user import DoctorProfile, User
from app.patient import patient_bp
from app.patient.forms import GrantConsentForm
from app.services.consent import grant_consent, revoke_consent
from app.services.decorators import role_required


@patient_bp.route("/dashboard")
@role_required("patient")
def dashboard():
    consents = (
        PatientConsent.query.filter_by(patient_id=current_user.id)
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    active_count = sum(1 for c in consents if c.is_currently_active)
    return render_template(
        "patient/dashboard.html",
        profile=current_user.patient_profile,
        active_consent_count=active_count,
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

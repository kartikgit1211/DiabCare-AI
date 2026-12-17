"""Admin dashboard, manual doctor approval, user management, and audit log routes."""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import current_user

from app.admin import admin_bp
from app.extensions import db
from app.models.audit import AuditLog
from app.models.user import DoctorProfile, User, utcnow
from app.services.audit import log_event
from app.services.decorators import role_required


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    # Admin sees only account metadata and aggregated counts (never individual medical records)
    doctors = (
        DoctorProfile.query.join(User, DoctorProfile.user_id == User.id)
        .order_by(DoctorProfile.created_at.desc())
        .all()
    )
    users = User.query.order_by(User.created_at.desc()).all()
    counts = {
        "patients": User.query.filter_by(role="patient").count(),
        "doctors_approved": DoctorProfile.query.filter_by(approval_status="approved").count(),
        "doctors_pending": DoctorProfile.query.filter_by(approval_status="pending").count(),
        "audit_events": AuditLog.query.count(),
    }
    return render_template(
        "admin/dashboard.html",
        doctors=doctors,
        users=users,
        counts=counts,
    )


@admin_bp.route("/doctors/<int:doctor_profile_id>/approve", methods=["POST"])
@role_required("admin")
def approve_doctor(doctor_profile_id: int):
    profile = db.session.get(DoctorProfile, doctor_profile_id)
    if profile is None:
        abort(404)

    profile.approval_status = "approved"
    profile.approved_by_id = current_user.id
    profile.approved_at = utcnow()
    profile.rejection_reason = None

    log_event(
        action="admin.doctor.approved",
        resource_type="doctor_profile",
        resource_id=profile.id,
        details={"doctor_user_id": profile.user_id},
        actor=current_user,
        commit=False,
    )
    db.session.commit()
    flash(_("Doctor account manually approved."), "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/doctors/<int:doctor_profile_id>/reject", methods=["POST"])
@role_required("admin")
def reject_doctor(doctor_profile_id: int):
    profile = db.session.get(DoctorProfile, doctor_profile_id)
    if profile is None:
        abort(404)

    reason = (request.form.get("reason") or "").strip()[:255] or None
    profile.approval_status = "rejected"
    profile.approved_by_id = current_user.id
    profile.approved_at = utcnow()
    profile.rejection_reason = reason

    log_event(
        action="admin.doctor.rejected",
        resource_type="doctor_profile",
        resource_id=profile.id,
        details={"doctor_user_id": profile.user_id},
        actor=current_user,
        commit=False,
    )
    db.session.commit()
    flash(_("Doctor registration marked as rejected."), "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/toggle-active", methods=["POST"])
@role_required("admin")
def toggle_user_active(user_id: int):
    target = db.session.get(User, user_id)
    if target is None:
        abort(404)
    if target.id == current_user.id:
        flash(_("You cannot deactivate your own administrator account."), "warning")
        return redirect(url_for("admin.dashboard"))

    target.is_active = not target.is_active
    log_event(
        action="admin.user.status_changed",
        resource_type="user",
        resource_id=target.id,
        details={"is_active": target.is_active},
        actor=current_user,
        commit=False,
    )
    db.session.commit()
    flash(_("User account status updated."), "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/audit-logs")
@role_required("admin")
def audit_logs():
    page = request.args.get("page", 1, type=int)
    pagination = AuditLog.query.order_by(AuditLog.created_at.desc()).paginate(
        page=page, per_page=25, error_out=False
    )
    return render_template("admin/audit_logs.html", pagination=pagination)

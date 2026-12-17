"""Role-based access control and patient-consent route decorators."""

from functools import wraps

from flask import abort
from flask_login import current_user, login_required

from app.services.audit import log_event
from app.services.consent import has_active_consent


def role_required(*allowed_roles: str):
    """Restrict access to authenticated users with an allowed, active role."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            if not current_user.is_active:
                abort(403)
            if current_user.role not in allowed_roles:
                log_event(
                    action="access.denied.role",
                    resource_type="route",
                    details={"required_roles": list(allowed_roles)},
                )
                abort(403)
            # Doctors must be manually approved by an admin before accessing doctor routes
            if current_user.role == "doctor" and not current_user.is_approved_doctor:
                log_event(
                    action="access.denied.unapproved_doctor",
                    resource_type="doctor_profile",
                    resource_id=current_user.id,
                )
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def consent_required(scope: str | None = None, patient_arg: str = "patient_id"):
    """Require an approved doctor to hold active patient consent before viewing records."""

    def decorator(view_func):
        @wraps(view_func)
        @role_required("doctor")
        def wrapped(*args, **kwargs):
            patient_id = kwargs.get(patient_arg)
            if patient_id is None:
                abort(400)
            if not has_active_consent(
                doctor_id=current_user.id,
                patient_id=int(patient_id),
                required_scope=scope,
            ):
                log_event(
                    action="access.denied.no_consent",
                    resource_type="patient_record",
                    resource_id=patient_id,
                    details={"required_scope": scope or "any"},
                )
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator

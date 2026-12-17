"""Audit logging service for security and medical-access traceability."""

import json
from typing import Any

from flask import has_request_context, request
from flask_login import current_user

from app.extensions import db
from app.models.audit import AuditLog

_REDACTED_KEYS = {"password", "password_hash", "token", "secret", "csrf_token"}


def _sanitize_details(details: dict[str, Any] | None) -> str | None:
    if not details:
        return None
    cleaned = {
        key: ("[REDACTED]" if key.lower() in _REDACTED_KEYS else value)
        for key, value in details.items()
    }
    return json.dumps(cleaned, default=str, sort_keys=True)


def log_event(
    action: str,
    resource_type: str,
    resource_id: str | int | None = None,
    details: dict[str, Any] | None = None,
    actor: Any = None,
    commit: bool = True,
) -> AuditLog:
    """Persist an immutable audit log entry for the given action."""
    if actor is None and has_request_context() and getattr(current_user, "is_authenticated", False):
        actor = current_user

    actor_id = getattr(actor, "id", None) if actor is not None else None
    actor_role = getattr(actor, "role", None) if actor is not None else None
    ip_address = request.remote_addr if has_request_context() else None

    entry = AuditLog(
        actor_user_id=actor_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=_sanitize_details(details),
        ip_address=ip_address,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry

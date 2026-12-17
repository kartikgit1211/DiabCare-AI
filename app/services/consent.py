"""Consent management and verification helpers."""

from datetime import timedelta

from app.extensions import db
from app.models.consent import PatientConsent
from app.models.user import User, utcnow
from app.services.audit import log_event


def has_active_consent(
    doctor_id: int,
    patient_id: int,
    required_scope: str | None = None,
) -> bool:
    """Return True if doctor has an active, non-expired consent from patient."""
    consents = (
        PatientConsent.query.filter_by(
            patient_id=patient_id,
            doctor_id=doctor_id,
            status="active",
        )
        .filter(PatientConsent.revoked_at.is_(None))
        .all()
    )
    for consent in consents:
        if not consent.is_currently_active:
            continue
        if required_scope is None or consent.scope == "all_screening" or consent.scope == required_scope:
            return True
    return False


def get_consented_patients_for_doctor(doctor_id: int) -> list[PatientConsent]:
    """Return active non-expired consents granted to a doctor, newest first."""
    consents = (
        PatientConsent.query.filter_by(doctor_id=doctor_id, status="active")
        .filter(PatientConsent.revoked_at.is_(None))
        .order_by(PatientConsent.granted_at.desc())
        .all()
    )
    return [c for c in consents if c.is_currently_active]


def grant_consent(
    patient_id: int,
    doctor_id: int,
    scope: str,
    duration_days: int,
    notes: str | None = None,
    actor: User | None = None,
) -> PatientConsent:
    """Grant time-bounded consent from patient to an approved doctor."""
    doctor = db.session.get(User, doctor_id)
    if doctor is None or not doctor.is_approved_doctor:
        raise ValueError("Target doctor does not exist or is not approved.")

    # Supersede any prior active consent for the same pair and scope to keep one active grant
    existing = PatientConsent.query.filter_by(
        patient_id=patient_id,
        doctor_id=doctor_id,
        status="active",
    ).all()
    now = utcnow()
    for prior in existing:
        prior.status = "revoked"
        prior.revoked_at = now

    consent = PatientConsent(
        patient_id=patient_id,
        doctor_id=doctor_id,
        scope=scope,
        status="active",
        granted_at=now,
        expires_at=now + timedelta(days=duration_days),
        notes=notes,
    )
    db.session.add(consent)
    db.session.flush()

    log_event(
        action="consent.granted",
        resource_type="patient_consent",
        resource_id=consent.id,
        details={"doctor_id": doctor_id, "scope": scope, "duration_days": duration_days},
        actor=actor,
        commit=False,
    )
    db.session.commit()
    return consent


def revoke_consent(
    consent_id: int,
    patient_id: int,
    actor: User | None = None,
) -> PatientConsent | None:
    """Revoke an existing consent owned by patient_id."""
    consent = PatientConsent.query.filter_by(id=consent_id, patient_id=patient_id).first()
    if consent is None:
        return None
    if consent.status != "revoked":
        consent.status = "revoked"
        consent.revoked_at = utcnow()
        log_event(
            action="consent.revoked",
            resource_type="patient_consent",
            resource_id=consent.id,
            details={"doctor_id": consent.doctor_id},
            actor=actor,
            commit=False,
        )
        db.session.commit()
    return consent

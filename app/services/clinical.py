"""Appointments state machine, doctor observations, feedback, and simple reminders."""

from __future__ import annotations

import os
import smtplib
from datetime import datetime
from email.message import EmailMessage

from app.extensions import db
from app.models.clinical import (
    APPOINTMENT_TRANSITIONS,
    Appointment,
    DoctorObservation,
    PredictionFeedback,
    Reminder,
)
from app.models.retinal import RetinalPrediction
from app.models.user import User
from app.services.audit import log_event


def request_appointment(
    patient: User,
    doctor_id: int,
    reason: str,
    preferred_dt: datetime,
) -> Appointment:
    """Create a patient appointment request in 'requested' state (never pre-confirmed)."""
    doctor = db.session.get(User, doctor_id)
    if doctor is None or not doctor.is_approved_doctor:
        raise ValueError("Selected doctor is not an approved clinician.")

    appt = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        reason=reason.strip()[:255],
        preferred_datetime=preferred_dt,
        status="requested",
    )
    db.session.add(appt)
    db.session.flush()
    log_event(
        action="appointment.requested",
        resource_type="appointment",
        resource_id=appt.id,
        details={"doctor_id": doctor.id},
        actor=patient,
        commit=False,
    )
    db.session.commit()
    return appt


def transition_appointment_status(
    appointment: Appointment,
    new_status: str,
    actor: User,
    doctor_note: str | None = None,
    scheduled_dt: datetime | None = None,
) -> Appointment:
    """Enforce the appointment state machine and role permissions."""
    if new_status not in APPOINTMENT_TRANSITIONS.get(appointment.status, set()):
        raise ValueError(
            f"Invalid appointment status transition: '{appointment.status}' -> '{new_status}'."
        )

    # Only the assigned doctor can confirm, decline, reschedule, or complete
    if new_status in ("confirmed", "declined", "rescheduled", "completed"):
        if actor.id != appointment.doctor_id or actor.role != "doctor":
            raise PermissionError("Only the assigned doctor can confirm or update this appointment.")
    elif new_status == "cancelled":
        if actor.id not in (appointment.patient_id, appointment.doctor_id):
            raise PermissionError("Unauthorized to cancel this appointment.")

    appointment.status = new_status
    if doctor_note is not None:
        appointment.doctor_note = doctor_note.strip()[:255] or None
    if scheduled_dt is not None:
        appointment.scheduled_datetime = scheduled_dt

    log_event(
        action=f"appointment.{new_status}",
        resource_type="appointment",
        resource_id=appointment.id,
        actor=actor,
        commit=False,
    )
    db.session.commit()
    return appointment


def add_doctor_observation(
    doctor: User,
    patient_id: int,
    observation_text: str,
    recommendations: str | None = None,
    screening_assessment_id: int | None = None,
) -> DoctorObservation:
    """Persist a Doctor-confirmed clinical note separately from AI results."""
    obs = DoctorObservation(
        patient_id=patient_id,
        doctor_id=doctor.id,
        screening_assessment_id=screening_assessment_id,
        confirmed_label="Doctor-confirmed",
        observation_text=observation_text.strip(),
        recommendations=recommendations.strip() if recommendations else None,
    )
    db.session.add(obs)
    db.session.flush()
    log_event(
        action="doctor.observation_added",
        resource_type="doctor_observation",
        resource_id=obs.id,
        details={"patient_id": patient_id},
        actor=doctor,
        commit=False,
    )
    db.session.commit()
    return obs


def record_prediction_feedback(
    doctor: User,
    prediction_id: int,
    corrected_grade: int,
    comment: str | None = None,
) -> PredictionFeedback:
    """Store doctor correction on a retinal prediction (never triggers automatic retraining)."""
    pred = db.session.get(RetinalPrediction, prediction_id)
    if pred is None:
        raise ValueError("Retinal prediction not found.")

    fb = PredictionFeedback(
        retinal_prediction_id=pred.id,
        doctor_id=doctor.id,
        original_grade=pred.predicted_grade,
        corrected_grade=int(corrected_grade),
        comment=comment.strip() if comment else None,
        curated_for_export=False,
    )
    db.session.add(fb)
    db.session.flush()
    log_event(
        action="doctor.prediction_feedback",
        resource_type="retinal_prediction",
        resource_id=pred.id,
        details={"original": pred.predicted_grade, "corrected": corrected_grade},
        actor=doctor,
        commit=False,
    )
    db.session.commit()
    return fb


def create_reminder(
    patient: User,
    reminder_type: str,
    title: str,
    remind_at: datetime,
    notes: str | None = None,
) -> Reminder:
    """Create a patient-defined screening or user-entered medication reminder."""
    allowed_types = {"blood_test", "eye_exam", "appointment", "follow_up", "user_medication_note"}
    if reminder_type not in allowed_types:
        raise ValueError("Invalid reminder type.")

    rem = Reminder(
        patient_id=patient.id,
        reminder_type=reminder_type,
        title=title.strip()[:150],
        remind_at=remind_at,
        notes=notes.strip()[:255] if notes else None,
    )
    db.session.add(rem)
    db.session.commit()
    return rem


def send_reminder_email_if_configured(recipient_email: str, subject: str, body: str) -> bool:
    """Send optional reminder email when SMTP_HOST is configured in environment."""
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        return False
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_pass = os.environ.get("SMTP_PASSWORD")
    sender = os.environ.get("SMTP_FROM", smtp_user or "noreply@diabcare.local")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient_email
    msg.set_content(body)

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
    return True

"""Clinical workflow models: doctor observations, feedback, appointments, and reminders."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import User, utcnow

APPOINTMENT_TRANSITIONS = {
    "requested": {"confirmed", "declined", "rescheduled", "cancelled"},
    "confirmed": {"completed", "rescheduled", "cancelled"},
    "rescheduled": {"confirmed", "completed", "cancelled"},
    "declined": set(),
    "completed": set(),
    "cancelled": set(),
}


class PredictionFeedback(db.Model):
    """Doctor correction/feedback on a retinal prediction (never auto-retrained)."""

    __tablename__ = "prediction_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    retinal_prediction_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retinal_predictions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    original_grade: Mapped[int | None] = mapped_column(Integer, nullable=True)
    corrected_grade: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    curated_for_export: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    doctor: Mapped[User] = relationship(foreign_keys=[doctor_id])


class DoctorObservation(db.Model):
    """Doctor-confirmed clinical observations stored separately from AI predictions."""

    __tablename__ = "doctor_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    screening_assessment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("screening_assessments.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_label: Mapped[str] = mapped_column(
        String(40), default="Doctor-confirmed", nullable=False
    )
    observation_text: Mapped[str] = mapped_column(Text, nullable=False)
    recommendations: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])
    doctor: Mapped[User] = relationship(foreign_keys=[doctor_id])


class Appointment(db.Model):
    """Patient appointment request with a registered approved doctor."""

    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    preferred_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_datetime: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20), default="requested", nullable=False, index=True
    )
    doctor_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])
    doctor: Mapped[User] = relationship(foreign_keys=[doctor_id])


class Reminder(db.Model):
    """Simple patient reminders (screening, appointment, or user-entered medication note)."""

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reminder_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])

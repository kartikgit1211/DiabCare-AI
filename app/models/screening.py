"""Screening assessments history model."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import User, utcnow


class ScreeningAssessment(db.Model):
    """Immutable snapshot of a five-level screening priority assessment."""

    __tablename__ = "screening_assessments"
    __table_args__ = (
        Index("ix_screening_assessments_patient_created", "patient_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_title: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # final|provisional|insufficient
    provisional: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    triggered_rules: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    missing_inputs: Mapped[str] = mapped_column(Text, nullable=False)
    conflicts_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    why_text: Mapped[str] = mapped_column(Text, nullable=False)
    next_step: Mapped[str] = mapped_column(Text, nullable=False)
    rules_version: Mapped[str] = mapped_column(String(40), nullable=False)
    idrs_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dr_grade_separate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])

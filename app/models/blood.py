"""Blood report uploads, extracted vs verified parameters, and analysis results."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import User, utcnow


class BloodReport(db.Model):
    """Private metadata and verification state for an uploaded lab report."""

    __tablename__ = "blood_reports"
    __table_args__ = (
        Index("ix_blood_reports_patient_created", "patient_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_encrypted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    report_date_str: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lab_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    # Only mismatch boolean is recorded; extracted patient name is never persisted
    name_mismatch_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default="pending_verification", nullable=False, index=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])
    parameters: Mapped[list["BloodParameter"]] = relationship(
        back_populates="blood_report",
        cascade="all, delete-orphan",
        order_by="BloodParameter.id.asc()",
    )


class BloodParameter(db.Model):
    """Single blood/urine analyte preserving both raw extracted and patient-verified values."""

    __tablename__ = "blood_parameters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    blood_report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("blood_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    param_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    extracted_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    verified_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(40), nullable=False)
    reference_range: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lab_flag: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    source_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    plausible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    crop_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_ogtt_2hr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    interpretation_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    interpretation_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    citation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    blood_report: Mapped[BloodReport] = relationship(back_populates="parameters")

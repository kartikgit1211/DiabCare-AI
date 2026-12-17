"""Retinal image storage, model version, and DR prediction models."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import User, utcnow


class ModelVersion(db.Model):
    """Registered ML model version and its evaluated metrics snapshot."""

    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    version_tag: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    backbone: Mapped[str] = mapped_column(String(80), nullable=False, default="EfficientNetB0")
    input_size: Mapped[int] = mapped_column(Integer, nullable=False, default=224)
    metrics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class RetinalImage(db.Model):
    """Private metadata for an uploaded retinal fundus image."""

    __tablename__ = "retinal_images"
    __table_args__ = (
        Index("ix_retinal_images_patient_created", "patient_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    eye_side: Mapped[str] = mapped_column(String(10), nullable=False)
    captured_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    quality_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    quality_reasons_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])
    prediction: Mapped["RetinalPrediction | None"] = relationship(
        back_populates="retinal_image",
        uselist=False,
        cascade="all, delete-orphan",
    )


class RetinalPrediction(db.Model):
    """Model output, calibrated probabilities, abstention reason, and Grad-CAM reference."""

    __tablename__ = "retinal_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    retinal_image_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retinal_images.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    model_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True
    )
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    predicted_grade: Mapped[int | None] = mapped_column(Integer, nullable=True)
    grade_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    probabilities_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    calibrated_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    abstention_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    followup_recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    gradcam_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    inference_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    retinal_image: Mapped[RetinalImage] = relationship(back_populates="prediction")
    model_version: Mapped[ModelVersion | None] = relationship(foreign_keys=[model_version_id])

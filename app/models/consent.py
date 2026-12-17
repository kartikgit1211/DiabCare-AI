"""Patient-to-doctor data access consent model."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import User, ensure_utc, utcnow

CONSENT_SCOPES = (
    ("all_screening", "All screening records (retinal, blood, priority scale)"),
    ("retinal_only", "Retinal screening records only"),
    ("blood_only", "Blood report analyses only"),
)


class PatientConsent(db.Model):
    """Explicit, time-bounded, revocable patient consent for a doctor."""

    __tablename__ = "patient_consents"
    __table_args__ = (
        Index("ix_patient_consents_lookup", "patient_id", "doctor_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope: Mapped[str] = mapped_column(String(50), default="all_screening", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    patient: Mapped[User] = relationship(foreign_keys=[patient_id])
    doctor: Mapped[User] = relationship(foreign_keys=[doctor_id])

    @property
    def is_currently_active(self) -> bool:
        """Return True only if consent is active and not yet expired."""
        expires_at = ensure_utc(self.expires_at)
        return (
            self.status == "active"
            and self.revoked_at is None
            and expires_at is not None
            and expires_at > utcnow()
        )

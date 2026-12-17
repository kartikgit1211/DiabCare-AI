"""GIS models for Indian geography, healthcare facilities, data sources, and aggregates."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.user import utcnow


class IndianState(db.Model):
    """Official list of 28 Indian States and 8 Union Territories."""

    __tablename__ = "indian_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    area_type: Mapped[str] = mapped_column(String(10), nullable=False)  # state | ut
    centroid_lat: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_lon: Mapped[float] = mapped_column(Float, nullable=False)


class IndianDistrict(db.Model):
    """District reference entries linked to states/UTs."""

    __tablename__ = "indian_districts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    state_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("indian_states.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    centroid_lat: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_lon: Mapped[float] = mapped_column(Float, nullable=False)

    state: Mapped[IndianState] = relationship(foreign_keys=[state_id])


class IndianPincode(db.Model):
    """India Post PIN code approximate centroid entries."""

    __tablename__ = "indian_pincodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pincode: Mapped[str] = mapped_column(String(10), unique=True, nullable=False, index=True)
    state_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    district_name: Mapped[str] = mapped_column(String(120), nullable=False)
    office_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    centroid_lat: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_lon: Mapped[float] = mapped_column(Float, nullable=False)
    is_approximate: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class IndianCity(db.Model):
    """Imported cities, towns, and settlement points for autocomplete and accessibility sampling."""

    __tablename__ = "indian_cities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    state_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    district_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    place_type: Mapped[str] = mapped_column(String(40), default="city", nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)


class GeographicBoundary(db.Model):
    """Simplified GeoJSON boundaries for zoom-tiered map rendering."""

    __tablename__ = "geographic_boundaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # state | district
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    parent_name: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    geojson_text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    official_boundary_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class HealthcareCategory(db.Model):
    """Controlled healthcare facility categories."""

    __tablename__ = "healthcare_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)


class HealthcareFacility(db.Model):
    """Healthcare facility record imported from OpenStreetMap or documented open registries."""

    __tablename__ = "healthcare_facilities"
    __table_args__ = (
        Index("ix_facilities_state_dist_cat", "state", "district", "category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    ownership: Mapped[str] = mapped_column(String(30), default="unknown", nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    district: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    address: Mapped[str | None] = mapped_column(String(400), nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="OpenStreetMap")
    source_ref_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    category_basis: Mapped[str] = mapped_column(
        String(30), nullable=False, default="osm_tag"
    )  # osm_tag | name_inferred
    verification_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="unverified - community data"
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    specialties: Mapped[list["FacilitySpecialty"]] = relationship(
        back_populates="facility", cascade="all, delete-orphan"
    )


class FacilitySpecialty(db.Model):
    """Normalized specialties associated with a healthcare facility."""

    __tablename__ = "facility_specialties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("healthcare_facilities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    specialty: Mapped[str] = mapped_column(String(80), nullable=False)

    facility: Mapped[HealthcareFacility] = relationship(back_populates="specialties")


class FacilityDataSource(db.Model):
    """Provenance and license registry for imported GIS datasets."""

    __tablename__ = "facility_data_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    url: Mapped[str] = mapped_column(String(255), nullable=False)
    licence: Mapped[str] = mapped_column(String(120), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class GeographicAggregate(db.Model):
    """Aggregated district-level indicators with small-group privacy suppression."""

    __tablename__ = "geographic_aggregates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(30), nullable=False, index=True)  # district | state
    area: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    n: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

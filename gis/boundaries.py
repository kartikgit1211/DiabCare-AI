"""Reference geography loader (28 states + 8 UTs, districts, PIN codes, GeoJSON boundaries)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shapely.geometry import mapping, shape

from app.extensions import db
from app.models.gis import (
    GeographicBoundary,
    HealthcareCategory,
    IndianCity,
    IndianDistrict,
    IndianPincode,
    IndianState,
)

GIS_DATA_DIR = Path(__file__).resolve().parent / "data"

HEALTHCARE_CATEGORIES = [
    ("eye_hospital", "Eye Hospital / Ophthalmology"),
    ("diabetes_centre", "Diabetes / Endocrinology Centre"),
    ("hospital", "General / Multi-Specialty Hospital"),
    ("clinic", "Clinic / Doctors"),
    ("phc_chc", "PHC / CHC / District Hospital"),
    ("diagnostic_lab", "Diagnostic Laboratory"),
]


def load_states_and_uts_into_db(data_path: Path | None = None) -> int:
    """Load the official 28 states and 8 union territories from JSON into indian_states."""
    target = data_path or (GIS_DATA_DIR / "india_states_uts.json")
    items = json.loads(target.read_text(encoding="utf-8"))
    created = 0

    for slug, label in HEALTHCARE_CATEGORIES:
        if HealthcareCategory.query.filter_by(slug=slug).first() is None:
            db.session.add(HealthcareCategory(slug=slug, display_name=label))

    for item in items:
        existing = IndianState.query.filter_by(name=item["name"]).first()
        if existing is None:
            db.session.add(
                IndianState(
                    name=item["name"],
                    code=item["code"],
                    area_type=item["area_type"],
                    centroid_lat=float(item["lat"]),
                    centroid_lon=float(item["lon"]),
                )
            )
            created += 1

    db.session.commit()
    return created


def load_sample_maharashtra_geography(sample_path: Path | None = None) -> dict[str, int]:
    """Load documented Maharashtra sample district centroids, cities, and PIN centroids."""
    load_states_and_uts_into_db()
    target = sample_path or (GIS_DATA_DIR / "maharashtra_sample.json")
    data = json.loads(target.read_text(encoding="utf-8"))
    state_obj = IndianState.query.filter_by(name=data["state"]).first()
    if state_obj is None:
        return {"districts": 0, "pincodes": 0, "cities": 0}

    counts = {"districts": 0, "pincodes": 0, "cities": 0}
    for d in data["districts"]:
        if (
            IndianDistrict.query.filter_by(state_id=state_obj.id, name=d["name"]).first()
            is None
        ):
            db.session.add(
                IndianDistrict(
                    state_id=state_obj.id,
                    name=d["name"],
                    centroid_lat=float(d["lat"]),
                    centroid_lon=float(d["lon"]),
                )
            )
            counts["districts"] += 1

        if IndianPincode.query.filter_by(pincode=d["pincode"]).first() is None:
            db.session.add(
                IndianPincode(
                    pincode=d["pincode"],
                    state_name=data["state"],
                    district_name=d["name"],
                    office_name=f"{d['name']} GPO",
                    centroid_lat=float(d["lat"]),
                    centroid_lon=float(d["lon"]),
                    is_approximate=True,
                )
            )
            counts["pincodes"] += 1

        if (
            IndianCity.query.filter_by(name=d["name"], state_name=data["state"]).first()
            is None
        ):
            db.session.add(
                IndianCity(
                    name=d["name"],
                    state_name=data["state"],
                    district_name=d["name"],
                    place_type="city",
                    lat=float(d["lat"]),
                    lon=float(d["lon"]),
                )
            )
            counts["cities"] += 1

    db.session.commit()
    return counts


def import_geojson_boundaries(
    geojson_path: Path,
    level: str,
    name_prop: str,
    parent_prop: str | None = None,
    source_name: str = "Open GeoJSON Boundary Dataset",
    official_boundary_verified: bool = False,
    simplify_tolerance: float = 0.01,
) -> int:
    """
    Import simplified state/district GeoJSON polygons.

    Note: External datasets must be checked against India's official external boundaries;
    official_boundary_verified stays False unless explicitly verified.
    """
    fc: dict[str, Any] = json.loads(geojson_path.read_text(encoding="utf-8"))
    imported = 0
    for feat in fc.get("features", []):
        props = feat.get("properties") or {}
        name = str(props.get(name_prop, "")).strip()
        if not name or not feat.get("geometry"):
            continue
        geom = shape(feat["geometry"]).simplify(simplify_tolerance, preserve_topology=True)
        simplified_feat = {
            "type": "Feature",
            "properties": {"name": name},
            "geometry": mapping(geom),
        }
        parent = str(props.get(parent_prop, "")).strip() if parent_prop else None

        existing = GeographicBoundary.query.filter_by(level=level, name=name).first()
        if existing is None:
            db.session.add(
                GeographicBoundary(
                    level=level,
                    name=name,
                    parent_name=parent,
                    geojson_text=json.dumps(simplified_feat),
                    source=source_name,
                    official_boundary_verified=official_boundary_verified,
                )
            )
            imported += 1

    db.session.commit()
    return imported

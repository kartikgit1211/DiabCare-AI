"""District-level healthcare accessibility analysis, data-quality audit, and suppressed heatmaps."""

from __future__ import annotations

import os
from typing import Any

import requests
from sqlalchemy import func

from app.extensions import db
from app.models.gis import (
    GeographicAggregate,
    HealthcareFacility,
    IndianDistrict,
    IndianState,
)
from app.models.screening import ScreeningAssessment
from app.models.user import PatientProfile, User
from gis.facility_search import haversine_km

USER_AGENT = "DiabCare-AI/1.0 (Academic Diabetes Screening Project; contact: academic-demo@localhost)"
DEFAULT_MIN_GROUP_SIZE = 10


def classify_time_band(minutes: float | None) -> str:
    """Bucket travel time into documented accessibility bands."""
    if minutes is None:
        return "unknown"
    if minutes < 30.0:
        return "< 30 min"
    if minutes < 60.0:
        return "30–60 min"
    if minutes <= 120.0:
        return "60–120 min"
    return "> 120 min"


def compute_state_data_quality(state_name: str) -> dict[str, Any]:
    """Compute per-district counts and missing-field completeness for imported OSM data."""
    facilities = HealthcareFacility.query.filter_by(state=state_name).all()
    total = len(facilities)
    if total == 0:
        return {
            "state": state_name,
            "total_facilities": 0,
            "missing_phone_pct": 100.0,
            "missing_address_pct": 100.0,
            "missing_pincode_pct": 100.0,
            "coverage_note": "No facilities imported for this state yet. OpenStreetMap coverage in India is uneven; 'not mapped' does not mean 'does not exist'.",
            "by_district": [],
        }

    missing_phone = sum(1 for f in facilities if not f.phone)
    missing_addr = sum(1 for f in facilities if not f.address)
    missing_pin = sum(1 for f in facilities if not f.pincode)

    by_dist: dict[str, int] = {}
    for f in facilities:
        d = f.district or "Unspecified"
        by_dist[d] = by_dist.get(d, 0) + 1

    return {
        "state": state_name,
        "total_facilities": total,
        "missing_phone_pct": round(100.0 * missing_phone / total, 1),
        "missing_address_pct": round(100.0 * missing_addr / total, 1),
        "missing_pincode_pct": round(100.0 * missing_pin / total, 1),
        "coverage_note": "OpenStreetMap coverage across Indian districts is uneven; 'not mapped' does not mean 'does not exist'.",
        "by_district": [
            {"district": k, "count": v}
            for k, v in sorted(by_dist.items(), key=lambda kv: kv[1], reverse=True)
        ],
    }


def _osrm_table_travel_minutes(
    orig_lat: float,
    orig_lon: float,
    dest_lat: float,
    dest_lon: float,
    osrm_base_url: str | None = None,
) -> tuple[float, str]:
    """Query OSRM table/route service when configured; fall back to conservative 35 km/h road estimate."""
    base = (osrm_base_url or os.environ.get("OSRM_BASE_URL") or "").strip().rstrip("/")
    if base:
        try:
            url = (
                f"{base}/table/v1/driving/"
                f"{orig_lon:.6f},{orig_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
            )
            resp = requests.get(
                url,
                params={"sources": "0", "destinations": "1"},
                headers={"User-Agent": USER_AGENT},
                timeout=4,
            )
            if resp.status_code == 200:
                durations = resp.json().get("durations") or []
                if durations and durations[0] and durations[0][0] is not None:
                    return round(float(durations[0][0]) / 60.0, 1), "osrm_table"
        except Exception:
            pass

    # Fallback when self-hosted OSRM is not running: Haversine * 1.3 detour factor at 35 km/h
    dist_km = haversine_km(orig_lat, orig_lon, dest_lat, dest_lon)
    est_min = round((dist_km * 1.30 / 35.0) * 60.0, 1)
    return est_min, "estimated_fallback"


def compute_state_accessibility(
    state_name: str = "Maharashtra",
    osrm_base_url: str | None = None,
) -> dict[str, Any]:
    """Compute district accessibility bands, category splits, and eye-care travel times."""
    state = IndianState.query.filter_by(name=state_name).first()
    if state is None:
        return {"state": state_name, "districts": [], "band_counts": {}}

    districts = IndianDistrict.query.filter_by(state_id=state.id).order_by(IndianDistrict.name.asc()).all()
    eye_facilities = HealthcareFacility.query.filter_by(
        state=state_name, category="eye_hospital"
    ).all()
    all_facilities = HealthcareFacility.query.filter_by(state=state_name).all()

    rows: list[dict[str, Any]] = []
    band_counts = {"< 30 min": 0, "30–60 min": 0, "60–120 min": 0, "> 120 min": 0, "unknown": 0}

    for dist in districts:
        dist_facs = [f for f in all_facilities if (f.district or "").lower() == dist.name.lower()]
        govt_cnt = sum(1 for f in dist_facs if f.ownership == "government")
        priv_cnt = sum(1 for f in dist_facs if f.ownership == "private")
        phc_cnt = sum(1 for f in dist_facs if f.category == "phc_chc")
        lab_cnt = sum(1 for f in dist_facs if f.category == "diagnostic_lab")

        nearest_eye = None
        min_km = None
        for ef in eye_facilities:
            km = haversine_km(dist.centroid_lat, dist.centroid_lon, ef.latitude, ef.longitude)
            if min_km is None or km < min_km:
                min_km = km
                nearest_eye = ef

        if nearest_eye is not None:
            travel_min, time_source = _osrm_table_travel_minutes(
                dist.centroid_lat,
                dist.centroid_lon,
                nearest_eye.latitude,
                nearest_eye.longitude,
                osrm_base_url=osrm_base_url,
            )
            band = classify_time_band(travel_min)
        else:
            travel_min = None
            time_source = "none_mapped"
            band = "unknown"

        band_counts[band] = band_counts.get(band, 0) + 1
        rows.append(
            {
                "district": dist.name,
                "lat": dist.centroid_lat,
                "lon": dist.centroid_lon,
                "total_facilities": len(dist_facs),
                "government_count": govt_cnt,
                "private_count": priv_cnt,
                "phc_chc_count": phc_cnt,
                "lab_count": lab_cnt,
                "nearest_eye_facility": nearest_eye.name if nearest_eye else None,
                "nearest_eye_km": round(min_km, 2) if min_km is not None else None,
                "travel_minutes": travel_min,
                "time_source": time_source,
                "time_band": band,
            }
        )

    return {
        "state": state_name,
        "districts": rows,
        "band_counts": band_counts,
        "limitation_note": (
            "Accessibility depends on OpenStreetMap completeness; unmapped clinics are not counted ('not mapped' does not mean 'does not exist')."
        ),
    }


def compute_suppressed_district_aggregates(
    min_group_size: int = DEFAULT_MIN_GROUP_SIZE,
    include_synthetic: bool = True,
) -> list[dict[str, Any]]:
    """
    Aggregate screening metrics at district level ONLY, suppressing groups with n < min_group_size.

    Never exposes names, addresses, or individual records.
    """
    q = (
        db.session.query(
            PatientProfile.district,
            func.count(ScreeningAssessment.id).label("n"),
            func.avg(ScreeningAssessment.stage).label("avg_stage"),
            func.max(db.cast(ScreeningAssessment.is_synthetic, db.Integer)).label("has_synth"),
        )
        .join(User, User.id == PatientProfile.user_id)
        .join(ScreeningAssessment, ScreeningAssessment.patient_id == User.id)
        .filter(PatientProfile.district.isnot(None))
    )
    if not include_synthetic:
        q = q.filter(ScreeningAssessment.is_synthetic.is_(False))

    grouped = q.group_by(PatientProfile.district).all()
    out: list[dict[str, Any]] = []
    for row in grouped:
        n = int(row.n)
        suppressed = n < min_group_size
        out.append(
            {
                "district": row.district,
                "n": n if not suppressed else None,
                "avg_stage": round(float(row.avg_stage), 2) if (not suppressed and row.avg_stage is not None) else None,
                "suppressed": suppressed,
                "is_synthetic": bool(row.has_synth),
                "note": f"Suppressed (n < {min_group_size})" if suppressed else "Aggregated",
            }
        )

    # Also include stored GeographicAggregate entries if populated by seed/admin scripts
    stored = GeographicAggregate.query.filter_by(level="district").all()
    for s in stored:
        if s.suppressed or s.n < min_group_size:
            out.append(
                {
                    "district": s.area,
                    "n": None,
                    "avg_stage": None,
                    "suppressed": True,
                    "is_synthetic": s.is_synthetic,
                    "note": f"Suppressed (n < {min_group_size})",
                }
            )
        else:
            out.append(
                {
                    "district": s.area,
                    "n": s.n,
                    "avg_stage": s.value,
                    "suppressed": False,
                    "is_synthetic": s.is_synthetic,
                    "note": s.metric,
                }
            )
    return out

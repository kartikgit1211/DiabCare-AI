"""Spatial nearby search, viewport bbox clustering, and transparent facility recommendations."""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import func, text

from app.extensions import db
from app.models.gis import HealthcareFacility

# Transparent recommendation scoring weights (higher = stronger preference)
RECOMMENDATION_WEIGHTS = {
    "distance_weight": 0.50,
    "category_match_weight": 0.35,
    "verified_weight": 0.10,
    "ownership_weight": 0.05,
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _serialize_facility(fac: HealthcareFacility, distance_km: float | None = None) -> dict[str, Any]:
    return {
        "id": fac.id,
        "name": fac.name,
        "category": fac.category,
        "ownership": fac.ownership,
        "state": fac.state,
        "district": fac.district,
        "city": fac.city,
        "pincode": fac.pincode,
        "address": fac.address,
        "lat": fac.latitude,
        "lon": fac.longitude,
        "phone": fac.phone,
        "website": fac.website,
        "source": fac.source,
        "category_basis": fac.category_basis,
        "verification_status": fac.verification_status,
        "is_synthetic": fac.is_synthetic,
        "distance_km": round(distance_km, 2) if distance_km is not None else None,
        "distance_type": "straight_line" if distance_km is not None else None,
    }


def search_nearby_facilities(
    lat: float,
    lon: float,
    radius_km: float = 25.0,
    category: str | None = None,
    ownership: str | None = None,
    text_query: str | None = None,
    page: int = 1,
    per_page: int = 20,
) -> dict[str, Any]:
    """
    Search healthcare facilities within radius_km ordered by straight-line distance.

    Uses PostGIS ST_DWithin on PostgreSQL, and a bounding-box prefilter + Haversine on SQLite.
    """
    radius_km = max(1.0, min(float(radius_km), 200.0))
    page = max(1, int(page))
    per_page = max(1, min(int(per_page), 50))

    query = HealthcareFacility.query
    if category and category != "all":
        query = query.filter(HealthcareFacility.category == category)
    if ownership and ownership != "all":
        query = query.filter(HealthcareFacility.ownership == ownership)
    if text_query:
        q = f"%{text_query.strip()}%"
        query = query.filter(
            (HealthcareFacility.name.ilike(q))
            | (HealthcareFacility.city.ilike(q))
            | (HealthcareFacility.district.ilike(q))
        )

    dialect = db.engine.dialect.name
    if dialect == "postgresql":
        # PostGIS spatial index query when running against PostgreSQL + PostGIS
        meters = radius_km * 1000.0
        query = query.filter(
            text(
                "ST_DWithin("
                "ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, "
                ":meters)"
            ).bindparams(lon=lon, lat=lat, meters=meters)
        )
        candidates = query.all()
    else:
        lat_delta = radius_km / 111.0
        lon_delta = radius_km / max(111.0 * abs(math.cos(math.radians(lat))), 20.0)
        candidates = query.filter(
            HealthcareFacility.latitude.between(lat - lat_delta, lat + lat_delta),
            HealthcareFacility.longitude.between(lon - lon_delta, lon + lon_delta),
        ).all()

    within: list[tuple[float, HealthcareFacility]] = []
    for fac in candidates:
        dist = haversine_km(lat, lon, fac.latitude, fac.longitude)
        if dist <= radius_km:
            within.append((dist, fac))

    within.sort(key=lambda pair: pair[0])
    total = len(within)
    start = (page - 1) * per_page
    end = start + per_page

    return {
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": max(1, math.ceil(total / per_page)),
        "items": [_serialize_facility(fac, dist) for dist, fac in within[start:end]],
    }


def search_bbox_facilities(
    min_lat: float,
    min_lon: float,
    max_lat: float,
    max_lon: float,
    zoom: int = 10,
    cap: int = 150,
    category: str | None = None,
) -> dict[str, Any]:
    """Return grid clusters at low zoom (< 10) or capped facility points at high zoom."""
    cap = max(1, min(int(cap), 250))
    q = HealthcareFacility.query.filter(
        HealthcareFacility.latitude.between(min_lat, max_lat),
        HealthcareFacility.longitude.between(min_lon, max_lon),
    )
    if category and category != "all":
        q = q.filter(HealthcareFacility.category == category)

    if zoom < 10:
        # Grid aggregation (0.5-degree cells) so India-wide zoom never dumps all rows
        rows = q.with_entities(
            (func.round(HealthcareFacility.latitude * 2.0) / 2.0).label("clat"),
            (func.round(HealthcareFacility.longitude * 2.0) / 2.0).label("clon"),
            func.count(HealthcareFacility.id).label("cnt"),
        ).group_by("clat", "clon").limit(cap).all()
        return {
            "mode": "clusters",
            "items": [
                {"lat": float(r.clat), "lon": float(r.clon), "count": int(r.cnt)}
                for r in rows
            ],
        }

    facilities = q.limit(cap).all()
    return {
        "mode": "points",
        "capped_at": cap,
        "items": [_serialize_facility(f) for f in facilities],
    }


def recommend_facilities(
    lat: float,
    lon: float,
    radius_km: float = 50.0,
    dr_abnormal_or_uncertain: bool = False,
    diabetes_range_blood: bool = False,
    needs_lab_tests: bool = False,
    prefer_government: bool = False,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """
    Score and rank nearby facilities transparently using documented config weights.

    Never claims doctor availability, appointment slots, beds, or opening hours.
    """
    nearby = search_nearby_facilities(lat, lon, radius_km=radius_km, page=1, per_page=50)["items"]

    preferred_categories: list[str] = []
    if dr_abnormal_or_uncertain:
        preferred_categories.extend(["eye_hospital", "hospital"])
    if diabetes_range_blood:
        preferred_categories.extend(["diabetes_centre", "hospital", "clinic"])
    if needs_lab_tests:
        preferred_categories.append("diagnostic_lab")
    if not preferred_categories:
        preferred_categories = ["hospital", "clinic", "phc_chc"]

    scored: list[dict[str, Any]] = []
    for item in nearby:
        dist = float(item["distance_km"]) if item["distance_km"] is not None else float(radius_km)
        dist_score = max(0.0, 1.0 - (dist / max(radius_km, 1.0)))

        reasons: list[str] = [f"Located {dist:.1f} km away (straight-line)"]
        cat = item["category"]
        if cat == preferred_categories[0]:
            cat_score = 1.0
            reasons.append(f"Primary specialty match ({cat.replace('_', ' ')})")
        elif cat in preferred_categories:
            cat_score = 0.7
            reasons.append(f"Relevant care category ({cat.replace('_', ' ')})")
        else:
            cat_score = 0.25

        ver_score = 1.0 if "unverified" not in item["verification_status"].lower() else 0.0
        if ver_score > 0:
            reasons.append("Verified facility record")

        own_score = 1.0 if (prefer_government and item["ownership"] == "government") else 0.3
        if prefer_government and item["ownership"] == "government":
            reasons.append("Government / public facility preference matched")

        total_score = (
            RECOMMENDATION_WEIGHTS["distance_weight"] * dist_score
            + RECOMMENDATION_WEIGHTS["category_match_weight"] * cat_score
            + RECOMMENDATION_WEIGHTS["verified_weight"] * ver_score
            + RECOMMENDATION_WEIGHTS["ownership_weight"] * own_score
        )
        enriched = dict(item)
        enriched["recommendation_score"] = round(total_score, 4)
        enriched["why_recommended"] = "; ".join(reasons)
        scored.append(enriched)

    scored.sort(key=lambda r: r["recommendation_score"], reverse=True)
    return scored[:limit]

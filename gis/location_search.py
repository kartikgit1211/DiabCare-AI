"""State, district, PIN code, city autocomplete, and polite Nominatim fallback."""

from __future__ import annotations

import time
from typing import Any

import requests

from app.extensions import cache
from app.models.gis import IndianCity, IndianDistrict, IndianPincode, IndianState

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "DiabCare-AI/1.0 (Academic Diabetes Screening Project; contact: academic-demo@localhost)"
_LAST_NOMINATIM_CALL = 0.0


def list_states() -> list[dict[str, Any]]:
    """Return all 28 states and 8 union territories sorted alphabetically."""
    rows = IndianState.query.order_by(IndianState.name.asc()).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "code": r.code,
            "area_type": r.area_type,
            "lat": r.centroid_lat,
            "lon": r.centroid_lon,
        }
        for r in rows
    ]


def list_districts(state_name: str) -> list[dict[str, Any]]:
    """Return districts belonging to state_name."""
    state = IndianState.query.filter_by(name=state_name).first()
    if state is None:
        return []
    rows = IndianDistrict.query.filter_by(state_id=state.id).order_by(IndianDistrict.name.asc()).all()
    return [
        {"id": r.id, "name": r.name, "lat": r.centroid_lat, "lon": r.centroid_lon} for r in rows
    ]


def lookup_pincode(pincode: str) -> dict[str, Any] | None:
    """Resolve a 6-digit Indian PIN code to an approximate post-office centroid."""
    cleaned = (pincode or "").strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return None
    row = IndianPincode.query.filter_by(pincode=cleaned).first()
    if row is None:
        return None
    return {
        "pincode": row.pincode,
        "state": row.state_name,
        "district": row.district_name,
        "office_name": row.office_name,
        "lat": row.centroid_lat,
        "lon": row.centroid_lon,
        "is_approximate": True,
        "label": f"{row.pincode} ({row.district_name}, {row.state_name} — approximate location)",
    }


def autocomplete_places(query: str, limit: int = 10, allow_nominatim: bool = False) -> list[dict[str, Any]]:
    """Autocomplete cities and PIN codes from DB first, with optional rate-limited Nominatim fallback."""
    q = (query or "").strip()
    if len(q) < 2:
        return []

    results: list[dict[str, Any]] = []
    if q.isdigit():
        pins = (
            IndianPincode.query.filter(IndianPincode.pincode.startswith(q))
            .limit(limit)
            .all()
        )
        for p in pins:
            results.append(
                {
                    "label": f"{p.pincode} — {p.district_name}, {p.state_name} (approximate)",
                    "lat": p.centroid_lat,
                    "lon": p.centroid_lon,
                    "source": "pincode_directory",
                    "approximate": True,
                }
            )
        return results[:limit]

    cities = (
        IndianCity.query.filter(IndianCity.name.ilike(f"%{q}%"))
        .order_by(IndianCity.name.asc())
        .limit(limit)
        .all()
    )
    for c in cities:
        results.append(
            {
                "label": f"{c.name}, {c.state_name}",
                "lat": c.lat,
                "lon": c.lon,
                "source": "local_places",
                "approximate": False,
            }
        )

    if not results and allow_nominatim:
        nom = geocode_nominatim_cached(q)
        if nom:
            results.extend(nom[:limit])

    return results[:limit]


@cache.memoize(timeout=86400)
def geocode_nominatim_cached(query: str) -> list[dict[str, Any]]:
    """Low-volume, cached Nominatim fallback throttled to <= 1 request per second."""
    global _LAST_NOMINATIM_CALL
    elapsed = time.monotonic() - _LAST_NOMINATIM_CALL
    if elapsed < 1.05:
        time.sleep(1.05 - elapsed)

    _LAST_NOMINATIM_CALL = time.monotonic()
    try:
        resp = requests.get(
            NOMINATIM_URL,
            params={"q": f"{query}, India", "format": "json", "limit": 5, "countrycodes": "in"},
            headers={"User-Agent": USER_AGENT},
            timeout=5,
        )
        if resp.status_code != 200:
            return []
        return [
            {
                "label": item.get("display_name", query),
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "source": "nominatim",
                "approximate": True,
            }
            for item in resp.json()
        ]
    except Exception:
        return []

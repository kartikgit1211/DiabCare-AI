"""OSRM road routing client with caching and straight-line Haversine fallback."""

from __future__ import annotations

import os
from typing import Any

import requests

from app.extensions import cache
from gis.facility_search import haversine_km

DEFAULT_OSRM_URL = "https://router.project-osrm.org"
USER_AGENT = "DiabCare-AI/1.0 (Academic Diabetes Screening Project; contact: academic-demo@localhost)"


def build_external_navigation_url(dest_lat: float, dest_lon: float) -> str:
    """Build an external OpenStreetMap directions link from coordinates."""
    return f"https://www.openstreetmap.org/directions?to={dest_lat:.6f}%2C{dest_lon:.6f}"


@cache.memoize(timeout=3600)
def get_route_info(
    orig_lat: float,
    orig_lon: float,
    dest_lat: float,
    dest_lon: float,
    osrm_base_url: str | None = None,
) -> dict[str, Any]:
    """
    Fetch road distance/duration from OSRM; fall back cleanly to straight-line Haversine.

    Always labels 'distance_mode' so the UI never confuses straight-line with road distance.
    """
    base = (osrm_base_url or os.environ.get("OSRM_BASE_URL") or DEFAULT_OSRM_URL).rstrip("/")
    straight_km = round(haversine_km(orig_lat, orig_lon, dest_lat, dest_lon), 2)
    nav_url = build_external_navigation_url(dest_lat, dest_lon)

    url = (
        f"{base}/route/v1/driving/"
        f"{orig_lon:.6f},{orig_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
    )
    try:
        resp = requests.get(
            url,
            params={"overview": "full", "geometries": "geojson"},
            headers={"User-Agent": USER_AGENT},
            timeout=4,
        )
        if resp.status_code == 200:
            data = resp.json()
            routes = data.get("routes") or []
            if routes:
                route = routes[0]
                return {
                    "distance_mode": "osrm_road",
                    "distance_label": "Road distance (OSRM)",
                    "distance_km": round(float(route["distance"]) / 1000.0, 2),
                    "duration_min": round(float(route["duration"]) / 60.0, 1),
                    "straight_line_km": straight_km,
                    "geometry": route.get("geometry"),
                    "navigation_url": nav_url,
                }
    except Exception:
        pass

    return {
        "distance_mode": "straight_line_fallback",
        "distance_label": "Straight-line distance (OSRM routing unavailable)",
        "distance_km": straight_km,
        "duration_min": None,
        "straight_line_km": straight_km,
        "geometry": {
            "type": "LineString",
            "coordinates": [[orig_lon, orig_lat], [dest_lon, dest_lat]],
        },
        "navigation_url": nav_url,
    }

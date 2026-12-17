"""OpenStreetMap Overpass / offline extract facility importer with honest provenance."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import requests

from app.extensions import db
from app.models.gis import FacilityDataSource, FacilitySpecialty, HealthcareFacility

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "DiabCare-AI/1.0 (Academic Diabetes Screening Project; contact: academic-demo@localhost)"

_EYE_KEYWORDS = ("eye", "netralaya", "retina", "ophthalm", "drishti", "vision", "netra")
_DIABETES_KEYWORDS = ("diabetes", "diabetic", "endocrine", "endocrinology", "sugar clinic")
_PHC_KEYWORDS = ("phc", "primary health", "chc", "community health", "district hospital", "sub district")
_LAB_KEYWORDS = ("diagnostic", "pathology", "laboratory", "lab", "blood bank")


def classify_osm_element(tags: dict[str, Any], name: str) -> tuple[str, str, list[str]]:
    """
    Determine (category, category_basis, specialties) from OSM tags or name heuristics.

    Anything inferred solely from facility name is explicitly marked 'name_inferred'.
    """
    speciality_raw = str(tags.get("healthcare:speciality", "")).lower()
    healthcare_tag = str(tags.get("healthcare", "")).lower()
    amenity_tag = str(tags.get("amenity", "")).lower()
    name_low = name.lower()

    specialties: list[str] = [
        s.strip() for s in speciality_raw.split(";") if s.strip()
    ]

    if "ophthalmology" in speciality_raw:
        return "eye_hospital", "osm_tag", specialties
    if any(k in speciality_raw for k in ("diabetology", "endocrinology")):
        return "diabetes_centre", "osm_tag", specialties
    if healthcare_tag == "laboratory":
        return "diagnostic_lab", "osm_tag", specialties

    # Name heuristics when explicit speciality tags are absent
    if any(kw in name_low for kw in _EYE_KEYWORDS):
        return "eye_hospital", "name_inferred", specialties or ["ophthalmology (inferred)"]
    if any(kw in name_low for kw in _DIABETES_KEYWORDS):
        return "diabetes_centre", "name_inferred", specialties or ["diabetology (inferred)"]
    if any(kw in name_low for kw in _LAB_KEYWORDS):
        return "diagnostic_lab", "name_inferred", specialties
    if any(kw in name_low for kw in _PHC_KEYWORDS):
        return "phc_chc", "name_inferred", specialties

    if amenity_tag == "hospital" or healthcare_tag == "hospital":
        return "hospital", "osm_tag", specialties
    if amenity_tag in ("clinic", "doctors") or healthcare_tag in ("clinic", "doctor", "centre"):
        return "clinic", "osm_tag", specialties

    return "clinic", "name_inferred", specialties


def _infer_ownership(tags: dict[str, Any], name: str) -> str:
    op_type = str(tags.get("operator:type", "")).lower()
    if op_type in ("government", "public"):
        return "government"
    if op_type in ("private", "ngo", "religious"):
        return op_type
    low = name.lower()
    if any(k in low for k in ("government", "govt", "district hospital", "phc", "chc", "civil hospital", "esi")):
        return "government"
    return "unknown"


def register_osm_source() -> None:
    """Ensure OpenStreetMap attribution & licence metadata exist in facility_data_sources."""
    if FacilityDataSource.query.filter_by(name="OpenStreetMap").first() is None:
        db.session.add(
            FacilityDataSource(
                name="OpenStreetMap",
                url="https://www.openstreetmap.org/copyright",
                licence="ODbL (Open Database License)",
                notes="Community-contributed map data; coverage across Indian districts is uneven.",
            )
        )
        db.session.commit()


def import_overpass_elements(
    elements: list[dict[str, Any]],
    state_name: str,
    default_district: str | None = None,
) -> int:
    """Parse Overpass JSON elements and upsert into healthcare_facilities."""
    register_osm_source()
    imported = 0

    for el in elements:
        tags = el.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue

        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lon is None:
            continue

        ref_id = f"osm:{el.get('type', 'node')}:{el.get('id')}"
        if HealthcareFacility.query.filter_by(source_ref_id=ref_id).first() is not None:
            continue

        category, basis, specs = classify_osm_element(tags, name)
        ownership = _infer_ownership(tags, name)
        address_parts = [
            tags.get("addr:street"),
            tags.get("addr:suburb"),
            tags.get("addr:city") or tags.get("addr:town"),
            tags.get("addr:district") or default_district,
            tags.get("addr:postcode"),
        ]
        address = ", ".join(str(p).strip() for p in address_parts if p) or None

        facility = HealthcareFacility(
            name=name[:255],
            category=category,
            ownership=ownership,
            state=state_name,
            district=(tags.get("addr:district") or default_district),
            city=(tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village")),
            pincode=(str(tags.get("addr:postcode"))[:10] if tags.get("addr:postcode") else None),
            address=address[:400] if address else None,
            latitude=float(lat),
            longitude=float(lon),
            phone=(str(tags.get("phone") or tags.get("contact:phone"))[:80] if (tags.get("phone") or tags.get("contact:phone")) else None),
            website=(str(tags.get("website") or tags.get("contact:website"))[:255] if (tags.get("website") or tags.get("contact:website")) else None),
            source="OpenStreetMap",
            source_ref_id=ref_id,
            category_basis=basis,
            verification_status="unverified - community data",
        )
        db.session.add(facility)
        db.session.flush()
        for sp in specs:
            db.session.add(FacilitySpecialty(facility_id=facility.id, specialty=sp[:80]))
        imported += 1

    db.session.commit()
    return imported


def fetch_state_facilities_overpass(
    state_name: str,
    timeout_s: int = 90,
    retries: int = 2,
) -> list[dict[str, Any]]:
    """Query Overpass API politely (throttled with identifying User-Agent) for one state."""
    query = f"""
    [out:json][timeout:{timeout_s}];
    area["name"="{state_name}"]["admin_level"="4"]->.searchArea;
    (
      node["amenity"~"hospital|clinic|doctors"](area.searchArea);
      way["amenity"~"hospital|clinic|doctors"](area.searchArea);
      node["healthcare"](area.searchArea);
      way["healthcare"](area.searchArea);
    );
    out center tags;
    """
    headers = {"User-Agent": USER_AGENT}
    for attempt in range(retries + 1):
        resp = requests.post(OVERPASS_URL, data={"data": query}, headers=headers, timeout=timeout_s + 10)
        if resp.status_code == 200:
            return resp.json().get("elements", [])
        if attempt < retries:
            time.sleep(3 * (attempt + 1))
    resp.raise_for_status()
    return []


# Optional external connectors (disabled by default; require API credentials / registration)
def import_ogd_connector(*_args, **_kwargs) -> None:
    """Placeholder connector for data.gov.in OGD datasets (disabled by default; requires OGD_API_KEY)."""
    raise NotImplementedError("OGD connector is disabled by default; configure OGD_API_KEY first.")


def import_abdm_hfr_connector(*_args, **_kwargs) -> None:
    """Placeholder connector for ABDM Health Facility Registry (disabled by default; requires ABDM sandbox registration)."""
    raise NotImplementedError("ABDM HFR connector requires official sandbox registration and credentials.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Import OSM healthcare facilities for an Indian state.")
    parser.add_argument("--state", required=True, help="State name, e.g. Maharashtra")
    parser.add_argument("--json-file", type=Path, default=None, help="Offline Overpass JSON file")
    args = parser.parse_args()

    from app import create_app

    app = create_app()
    with app.app_context():
        if args.json_file:
            elements = json.loads(args.json_file.read_text(encoding="utf-8")).get("elements", [])
        else:
            elements = fetch_state_facilities_overpass(args.state)
        count = import_overpass_elements(elements, state_name=args.state)
        print(f"Imported {count} OpenStreetMap facilities for {args.state}.")


if __name__ == "__main__":
    main()

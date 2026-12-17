"""JSON API endpoints (health check and GIS spatial search)."""

import json

from flask import jsonify, request
from flask_login import current_user

from app.api import api_bp
from app.extensions import cache, limiter
from app.models.gis import GeographicBoundary, HealthcareFacility, IndianState
from app.models.screening import ScreeningAssessment
from gis.boundaries import load_states_and_uts_into_db
from gis.facility_search import (
    recommend_facilities,
    search_bbox_facilities,
    search_nearby_facilities,
)
from gis.location_search import autocomplete_places, list_districts, list_states, lookup_pincode
from gis.routing import get_route_info


@api_bp.route("/health")
def health():
    """Lightweight liveness check."""
    return jsonify({"status": "ok", "service": "DiabCare AI"}), 200


@api_bp.route("/gis/states")
@cache.cached(timeout=600)
def gis_states():
    if IndianState.query.count() == 0:
        load_states_and_uts_into_db()
    return jsonify({"states": list_states()}), 200


@api_bp.route("/gis/districts")
def gis_districts():
    state_name = request.args.get("state", "").strip()
    if not state_name:
        return jsonify({"districts": []}), 200
    return jsonify({"state": state_name, "districts": list_districts(state_name)}), 200


@api_bp.route("/gis/pincode/<pincode>")
@limiter.limit("30 per minute")
def gis_pincode(pincode: str):
    cleaned = pincode.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return jsonify({"error": "Invalid PIN code. Expected 6 digits."}), 400
    res = lookup_pincode(cleaned)
    if res is None:
        return jsonify({"error": f"PIN code {cleaned} was not found in the imported directory."}), 404
    return jsonify(res), 200


@api_bp.route("/gis/autocomplete")
@limiter.limit("60 per minute")
def gis_autocomplete():
    q = request.args.get("q", "").strip()
    allow_nom = request.args.get("nominatim", "0") == "1"
    return jsonify({"results": autocomplete_places(q, allow_nominatim=allow_nom)}), 200


@api_bp.route("/gis/nearby")
@limiter.limit("60 per minute")
def gis_nearby():
    try:
        lat = float(request.args["lat"])
        lon = float(request.args["lon"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Valid numeric 'lat' and 'lon' query parameters are required."}), 400

    radius = float(request.args.get("radius", 25))
    category = request.args.get("category")
    ownership = request.args.get("ownership")
    text_query = request.args.get("q")
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 20))

    res = search_nearby_facilities(
        lat=lat,
        lon=lon,
        radius_km=radius,
        category=category,
        ownership=ownership,
        text_query=text_query,
        page=page,
        per_page=per_page,
    )
    return jsonify(res), 200


@api_bp.route("/gis/bbox")
@limiter.limit("60 per minute")
def gis_bbox():
    try:
        min_lat = float(request.args["min_lat"])
        min_lon = float(request.args["min_lon"])
        max_lat = float(request.args["max_lat"])
        max_lon = float(request.args["max_lon"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Bounding box parameters min_lat, min_lon, max_lat, max_lon are required."}), 400

    zoom = int(request.args.get("zoom", 10))
    cap = int(request.args.get("cap", 150))
    category = request.args.get("category")
    return jsonify(
        search_bbox_facilities(
            min_lat=min_lat,
            min_lon=min_lon,
            max_lat=max_lat,
            max_lon=max_lon,
            zoom=zoom,
            cap=cap,
            category=category,
        )
    ), 200


@api_bp.route("/gis/facility/<int:facility_id>")
def gis_facility_detail(facility_id: int):
    fac = HealthcareFacility.query.get(facility_id)
    if fac is None:
        return jsonify({"error": "Facility not found."}), 404
    return jsonify(
        {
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
        }
    ), 200


@api_bp.route("/gis/route")
@limiter.limit("30 per minute")
def gis_route():
    try:
        o_lat = float(request.args["orig_lat"])
        o_lon = float(request.args["orig_lon"])
        d_lat = float(request.args["dest_lat"])
        d_lon = float(request.args["dest_lon"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "orig_lat, orig_lon, dest_lat, dest_lon are required."}), 400
    return jsonify(get_route_info(o_lat, o_lon, d_lat, d_lon)), 200


@api_bp.route("/gis/recommend")
@limiter.limit("30 per minute")
def gis_recommend():
    try:
        lat = float(request.args["lat"])
        lon = float(request.args["lon"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "lat and lon are required."}), 400

    radius = float(request.args.get("radius", 50))
    dr_abn = request.args.get("dr_abnormal", "0") == "1"
    dm_blood = request.args.get("dm_blood", "0") == "1"
    needs_lab = request.args.get("needs_lab", "0") == "1"
    prefer_govt = request.args.get("prefer_govt", "0") == "1"

    # Optionally incorporate authenticated patient's latest screening context
    if getattr(current_user, "is_authenticated", False) and current_user.role == "patient":
        latest = (
            ScreeningAssessment.query.filter_by(patient_id=current_user.id)
            .order_by(ScreeningAssessment.created_at.desc())
            .first()
        )
        if latest:
            if latest.dr_grade_separate is not None and latest.dr_grade_separate >= 1:
                dr_abn = True
            if latest.stage >= 3:
                dm_blood = True
            if latest.provisional:
                needs_lab = True

    recs = recommend_facilities(
        lat=lat,
        lon=lon,
        radius_km=radius,
        dr_abnormal_or_uncertain=dr_abn,
        diabetes_range_blood=dm_blood,
        needs_lab_tests=needs_lab,
        prefer_government=prefer_govt,
    )
    return jsonify({"recommendations": recs}), 200


@api_bp.route("/gis/boundaries")
def gis_boundaries():
    level = request.args.get("level", "state")
    parent = request.args.get("parent")
    q = GeographicBoundary.query.filter_by(level=level)
    if parent:
        q = q.filter_by(parent_name=parent)
    features = [json.loads(b.geojson_text) for b in q.all()]
    return jsonify({"type": "FeatureCollection", "features": features}), 200

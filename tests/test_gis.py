"""Phase 5 tests: GIS states/UTs, Haversine, nearby, bbox, PIN, OSRM fallback, recommendation, suppression."""

from unittest.mock import patch

from app.extensions import db
from app.models.gis import IndianState
from app.models.screening import ScreeningAssessment
from gis.accessibility import compute_suppressed_district_aggregates
from gis.boundaries import load_sample_maharashtra_geography
from gis.facility_search import haversine_km, recommend_facilities, search_bbox_facilities
from gis.osm_import import import_overpass_elements
from tests.conftest import create_user


def _seed_sample_facilities():
    load_sample_maharashtra_geography()
    elements = [
        {
            "type": "node",
            "id": 1001,
            "lat": 18.5204,
            "lon": 73.8567,
            "tags": {"name": "Pune Netralaya Eye Hospital", "amenity": "hospital", "healthcare:speciality": "ophthalmology"},
        },
        {
            "type": "node",
            "id": 1002,
            "lat": 18.5310,
            "lon": 73.8440,
            "tags": {"name": "Deccan Diabetes Care", "amenity": "clinic", "healthcare:speciality": "diabetology"},
        },
        {
            "type": "node",
            "id": 1003,
            "lat": 18.5500,
            "lon": 73.8900,
            "tags": {"name": "Sassoon Government Hospital", "amenity": "hospital", "operator:type": "government"},
        },
        {
            "type": "node",
            "id": 1004,
            "lat": 19.0760,
            "lon": 72.8777,
            "tags": {"name": "Mumbai Retina Centre", "amenity": "clinic"},
        },
    ]
    import_overpass_elements(elements, state_name="Maharashtra", default_district="Pune")


def test_haversine_known_city_pair():
    # Mumbai (19.0760, 72.8777) to Pune (18.5204, 73.8567) ~ 118–121 km straight-line
    km = haversine_km(19.0760, 72.8777, 18.5204, 73.8567)
    assert 115.0 <= km <= 125.0


def test_states_uts_count_and_pincode_lookup(client, app):
    with app.app_context():
        load_sample_maharashtra_geography()
        assert IndianState.query.count() == 36

    resp_states = client.get("/api/gis/states")
    assert resp_states.status_code == 200
    assert len(resp_states.get_json()["states"]) == 36

    resp_dist = client.get("/api/gis/districts?state=Maharashtra")
    assert resp_dist.status_code == 200
    assert len(resp_dist.get_json()["districts"]) >= 5

    ok_pin = client.get("/api/gis/pincode/411001")
    assert ok_pin.status_code == 200
    assert ok_pin.get_json()["is_approximate"] is True

    bad_pin = client.get("/api/gis/pincode/ABC12")
    assert bad_pin.status_code == 400
    missing_pin = client.get("/api/gis/pincode/999999")
    assert missing_pin.status_code == 404


def test_nearby_filter_pagination_bbox_and_recommendations(client, app):
    with app.app_context():
        _seed_sample_facilities()

    # Radius 10 km around Pune should exclude Mumbai (~119 km away)
    res_10 = client.get("/api/gis/nearby?lat=18.5204&lon=73.8567&radius=10&page=1&per_page=2")
    assert res_10.status_code == 200
    body = res_10.get_json()
    assert body["total"] == 3
    assert len(body["items"]) == 2
    assert all("Mumbai" not in it["name"] for it in body["items"])

    # Category filter
    res_eye = client.get("/api/gis/nearby?lat=18.5204&lon=73.8567&radius=50&category=eye_hospital")
    assert res_eye.get_json()["total"] == 1
    assert res_eye.get_json()["items"][0]["name"] == "Pune Netralaya Eye Hospital"

    # Empty radius message
    res_empty = client.get("/api/gis/nearby?lat=10.0&lon=76.0&radius=5")
    assert res_empty.get_json()["total"] == 0

    # Bbox cap and clustering
    with app.app_context():
        clust = search_bbox_facilities(15.0, 70.0, 22.0, 80.0, zoom=6, cap=10)
        assert clust["mode"] == "clusters"
        pts = search_bbox_facilities(18.0, 73.0, 19.0, 74.5, zoom=12, cap=2)
        assert pts["mode"] == "points"
        assert len(pts["items"]) <= 2

        # Recommendation puts eye hospital first when dr_abnormal_or_uncertain=True
        recs_eye = recommend_facilities(18.5204, 73.8567, radius_km=25, dr_abnormal_or_uncertain=True)
        assert recs_eye[0]["category"] == "eye_hospital"
        assert "why_recommended" in recs_eye[0]


def test_osrm_failure_fallback_and_accessibility_suppression(client, app):
    with app.app_context():
        _seed_sample_facilities()

    with patch("gis.routing.requests.get", side_effect=OSError("OSRM unreachable")):
        route_resp = client.get("/api/gis/route?orig_lat=18.5204&orig_lon=73.8567&dest_lat=19.0760&dest_lon=72.8777")
        assert route_resp.status_code == 200
        rdata = route_resp.get_json()
        assert rdata["distance_mode"] == "straight_line_fallback"
        assert rdata["duration_min"] is None
        assert 115.0 <= rdata["distance_km"] <= 125.0

    # Accessibility page renders
    assert client.get("/gis/accessibility?state=Maharashtra").status_code == 200
    assert client.get("/gis/map").status_code == 200

    # Small group suppression (n < 10)
    with app.app_context():
        pat = create_user("gis_pat@example.com", "Pass12345", "patient", "GIS Patient")
        db.session.add(
            ScreeningAssessment(
                patient_id=pat.id,
                stage=2,
                stage_title="Increased risk",
                status="provisional",
                provisional=True,
                triggered_rules="[]",
                inputs_snapshot="{}",
                missing_inputs="[]",
                why_text="test",
                next_step="test",
                rules_version="1.0",
                is_synthetic=True,
            )
        )
        db.session.commit()
        agg = compute_suppressed_district_aggregates(min_group_size=10)
        pune_row = next(r for r in agg if r["district"] == "Pune")
        assert pune_row["suppressed"] is True
        assert pune_row["n"] is None

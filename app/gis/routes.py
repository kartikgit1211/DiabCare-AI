"""Web routes for the India-wide healthcare facility finder and accessibility analytics."""

from flask import abort, render_template, request

from app.gis import gis_bp
from app.models.gis import HealthcareFacility, IndianState
from gis.accessibility import (
    compute_state_accessibility,
    compute_state_data_quality,
    compute_suppressed_district_aggregates,
)
from gis.boundaries import HEALTHCARE_CATEGORIES, load_states_and_uts_into_db
from gis.location_search import list_states


@gis_bp.route("/map")
def india_map():
    if IndianState.query.count() == 0:
        load_states_and_uts_into_db()
    states = list_states()
    return render_template(
        "gis/india_map.html",
        states=states,
        categories=HEALTHCARE_CATEGORIES,
    )


@gis_bp.route("/facilities/<int:facility_id>")
def facility_detail(facility_id: int):
    facility = HealthcareFacility.query.get(facility_id)
    if facility is None:
        abort(404)
    nav_url = f"https://www.openstreetmap.org/directions?to={facility.latitude:.6f}%2C{facility.longitude:.6f}"
    return render_template(
        "gis/facility_detail.html",
        facility=facility,
        navigation_url=nav_url,
    )


@gis_bp.route("/accessibility")
def accessibility():
    if IndianState.query.count() == 0:
        load_states_and_uts_into_db()
    states = list_states()
    selected_state = request.args.get("state", "Maharashtra")
    analysis = compute_state_accessibility(state_name=selected_state)
    data_quality = compute_state_data_quality(state_name=selected_state)
    suppressed_screening = compute_suppressed_district_aggregates(min_group_size=10)
    return render_template(
        "gis/accessibility.html",
        states=states,
        selected_state=selected_state,
        analysis=analysis,
        data_quality=data_quality,
        suppressed_screening=suppressed_screening,
    )

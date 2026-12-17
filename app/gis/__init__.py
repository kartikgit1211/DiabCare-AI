"""GIS web pages blueprint (India facility map, facility details, accessibility analytics)."""

from flask import Blueprint

gis_bp = Blueprint("gis", __name__, url_prefix="/gis")

from app.gis import routes

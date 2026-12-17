"""Core API endpoints (health check)."""

from flask import jsonify

from app.api import api_bp


@api_bp.route("/health")
def health():
    """Lightweight liveness check."""
    return jsonify({"status": "ok", "service": "DiabCare AI"}), 200

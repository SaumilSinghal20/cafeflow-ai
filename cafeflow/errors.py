"""JSON error envelope: {"error": "message"} — same shape the existing
frontend already reads. Extra fields only where useful (deposit amount)."""
from flask import jsonify


def error(message, status=400, **extra):
    body = {"error": message}
    body.update(extra)
    return jsonify(body), status


def json_body(request):
    """Parsed JSON dict or {} — never raises on malformed input."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}

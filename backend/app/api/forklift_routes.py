# ==============================================================================
# File: app/api/forklift_routes.py
# Description: Forklift Asset Management & Real-Time State Endpoints.
# Purpose: Provides RESTful querying and management of warehouse forklifts,
#          including real-time interpolated coordinates, operational status,
#          assigned operators, battery health, and historical breadcrumb paths.
# ==============================================================================

from flask import Blueprint, request, jsonify
from datetime import datetime, timezone, timedelta

from app.core.logger import log_event
from app.core.database import db
from app.models.forklift import Forklift, ForkliftTrack, VibrationReading
from app.positioning.engine import positioning_engine
from app.positioning.signal_buffer import signal_buffer

IST = timezone(timedelta(hours=5, minutes=30))
forklift_bp = Blueprint("forklifts", __name__, url_prefix="/api/forklifts")
legacy_forklift_bp = Blueprint("legacy_forklift", __name__, url_prefix="/api/forklift")
position_bp = Blueprint("position", __name__, url_prefix="/api/position")


@position_bp.route("/latest", methods=["GET"])
def get_latest_position_global():
    """Returns the instantaneous position from the positioning engine."""
    pos = positioning_engine.get_current_position()
    if pos and pos.get("x") is not None:
        return jsonify({
            "status": "success",
            "position": {
                "x": pos["x"],
                "y": pos["y"],
                "speed": pos.get("speed_mps", 0.0),
                "accuracy": pos.get("accuracy_meters", 1.0),
                "confidence": pos.get("confidence", 80.0),
                "gateway_count": pos.get("gateway_count", 0),
                "method": pos.get("method", "kalman"),
                "is_moving": pos.get("is_moving", False),
                "status": pos.get("status", "idle"),
                "timestamp": pos.get("timestamp"),
            }
        }), 200
    return jsonify({"status": "no_data", "position": None, "message": "No position data available"}), 200


@position_bp.route("/accuracy", methods=["GET"])
def get_position_accuracy():
    """Returns positioning accuracy telemetry."""
    pos = positioning_engine.get_current_position()
    return jsonify({
        "status": "success",
        "accuracy_meters": pos.get("accuracy_meters", 1.5) if pos else 2.0,
        "confidence": pos.get("confidence", 75.0) if pos else 50.0,
        "method": pos.get("method", "kalman") if pos else "uninitialized",
    }), 200


@forklift_bp.route("", methods=["GET"])
@legacy_forklift_bp.route("", methods=["GET"])
def get_all_forklifts():
    """
    Returns all registered forklifts enriched with real-time positions
    from the in-memory positioning engine.
    """
    try:
        with db.connection_context():
            forklifts = list(Forklift.select())
            
        result = []
        for f in forklifts:
            data = f.to_dict()
            pos = positioning_engine.get_current_position(f.forklift_id)
            if pos:
                data["current_position"] = {
                    "x": pos["x"],
                    "y": pos["y"],
                    "speed_mps": pos["speed_mps"],
                    "is_moving": pos["is_moving"],
                    "status": pos["status"],
                    "loaded_sku": pos.get("loaded_sku"),
                    "last_updated": pos["last_updated"],
                }
                data["x"] = pos["x"]
                data["y"] = pos["y"]
                data["speed"] = pos["speed_mps"]
            result.append(data)

        return jsonify({"forklifts": result, "count": len(result)}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to list forklifts: {e}", "ForkliftAPI")
        return jsonify({"error": "Database query failed"}), 500


@forklift_bp.route("/<forklift_id>", methods=["GET"])
@legacy_forklift_bp.route("/<forklift_id>", methods=["GET"])
def get_forklift_details(forklift_id: str):
    """Returns single forklift record with live telemetry."""
    try:
        with db.connection_context():
            forklift = Forklift.get_or_none(Forklift.forklift_id == forklift_id)
            if not forklift:
                # If forklift doesn't exist yet, auto-create standard forklift
                forklift = Forklift.create(
                    forklift_id=forklift_id,
                    name=forklift_id,
                    battery_level=95,
                    status="idle",
                )

            data = forklift.to_dict()
            pos = positioning_engine.get_current_position(forklift_id)
            if pos:
                data["current_position"] = pos
                data["x"] = pos["x"]
                data["y"] = pos["y"]
                data["speed"] = pos["speed_mps"]

        return jsonify({"forklift": data}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to get forklift details: {e}", "ForkliftAPI")
        return jsonify({"error": "Internal error"}), 500


@forklift_bp.route("/<forklift_id>/location/current", methods=["GET"])
@legacy_forklift_bp.route("/<forklift_id>/location/current", methods=["GET"])
def get_forklift_location_current(forklift_id: str):
    """Returns current location coordinates for a forklift."""
    pos = positioning_engine.get_current_position(forklift_id)
    if pos:
        return jsonify({
            "forklift_id": forklift_id,
            "location": {"x": pos["x"], "y": pos["y"]},
            "speed": pos.get("speed_mps", 0.0),
            "confidence": pos.get("confidence", 80.0),
            "timestamp": pos.get("timestamp"),
            "status": "success",
        }), 200
    return jsonify({"forklift_id": forklift_id, "location": {"x": 2.5, "y": 2.5}, "status": "default"}), 200


@forklift_bp.route("/<forklift_id>/vibration/current", methods=["GET"])
@legacy_forklift_bp.route("/<forklift_id>/vibration/current", methods=["GET"])
def get_forklift_vibration_current(forklift_id: str):
    """Returns current vibration and IMU acceleration readings."""
    latest_imu = signal_buffer.get_latest_imu(max_age=2.0)
    if latest_imu:
        ax, ay, az, mag = latest_imu
        return jsonify({
            "forklift_id": forklift_id,
            "vibration": round(abs(mag - 1.0), 3),
            "ax": round(ax, 3),
            "ay": round(ay, 3),
            "az": round(az, 3),
            "magnitude": round(mag, 3),
            "status": "normal" if abs(mag - 1.0) < 0.5 else "warning",
            "timestamp": datetime.now(IST).isoformat(),
        }), 200

    # Fallback to database
    with db.connection_context():
        latest = VibrationReading.select().where(VibrationReading.forklift_id == forklift_id).order_by(VibrationReading.timestamp.desc()).first()
        if latest:
            return jsonify({
                "forklift_id": forklift_id,
                "vibration": round(latest.shock_magnitude_g, 3),
                "ax": latest.acceleration_x,
                "ay": latest.acceleration_y,
                "az": latest.acceleration_z,
                "magnitude": latest.shock_magnitude_g,
                "status": "normal",
                "timestamp": latest.timestamp.isoformat(),
            }), 200

    return jsonify({
        "forklift_id": forklift_id,
        "vibration": 0.05,
        "ax": 0.01,
        "ay": 0.01,
        "az": 1.0,
        "magnitude": 1.0,
        "status": "normal",
        "timestamp": datetime.now(IST).isoformat(),
    }), 200


@forklift_bp.route("/<forklift_id>/vibration/anomalies", methods=["GET"])
@legacy_forklift_bp.route("/<forklift_id>/vibration/anomalies", methods=["GET"])
def get_forklift_vibration_anomalies(forklift_id: str):
    """Returns detected shock anomalies for the forklift."""
    try:
        with db.connection_context():
            readings = (
                VibrationReading.select()
                .where(VibrationReading.forklift_id == forklift_id, VibrationReading.is_impact == True)
                .order_by(VibrationReading.timestamp.desc())
                .limit(50)
            )
            anomalies = [r.to_dict() for r in readings]
        return jsonify({"forklift_id": forklift_id, "anomalies": anomalies, "count": len(anomalies)}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to fetch vibration anomalies: {e}", "ForkliftAPI")
        return jsonify({"anomalies": []}), 200


@forklift_bp.route("", methods=["POST"])
@legacy_forklift_bp.route("", methods=["POST"])
def register_forklift():
    """Registers a new forklift asset in the system."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Missing JSON payload"}), 400

    forklift_id = data.get("forklift_id")
    name = data.get("name", forklift_id)

    if not forklift_id:
        return jsonify({"error": "forklift_id is required"}), 400

    try:
        with db.connection_context():
            existing = Forklift.get_or_none(Forklift.forklift_id == forklift_id)
            if existing:
                return jsonify({"error": f"Forklift '{forklift_id}' already exists"}), 409

            battery = int(data.get("battery_level", data.get("battery_percentage", 100)))
            forklift = Forklift.create(
                forklift_id=forklift_id,
                name=name,
                battery_level=battery,
                status=data.get("status", "idle"),
            )
            return jsonify({"forklift": forklift.to_dict()}), 201

    except Exception as e:
        log_event("ERROR", f"Failed to create forklift: {e}", "ForkliftAPI")
        return jsonify({"error": "Database insert failed"}), 500


@forklift_bp.route("/<forklift_id>/status", methods=["PATCH"])
@legacy_forklift_bp.route("/<forklift_id>/status", methods=["PATCH"])
def update_forklift_status(forklift_id: str):
    """Updates forklift status (idle, loaded, maintenance, etc.)."""
    data = request.get_json(silent=True)
    if not data or "status" not in data:
        return jsonify({"error": "status field is required"}), 400

    new_status = data.get("status")

    try:
        with db.connection_context():
            forklift = Forklift.get_or_none(Forklift.forklift_id == forklift_id)
            if not forklift:
                return jsonify({"error": f"Forklift '{forklift_id}' not found"}), 404

            forklift.status = new_status
            if "loaded_sku" in data:
                forklift.carrying_item_id = data.get("loaded_sku")
                forklift.is_carrying = bool(data.get("loaded_sku"))
            forklift.save()

            positioning_engine.set_forklift_status(forklift_id, new_status, forklift.carrying_item_id)

        return jsonify({"forklift": forklift.to_dict()}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to update forklift status: {e}", "ForkliftAPI")
        return jsonify({"error": "Database update failed"}), 500


@forklift_bp.route("/<forklift_id>/history", methods=["GET"])
@legacy_forklift_bp.route("/<forklift_id>/history", methods=["GET"])
def get_forklift_history(forklift_id: str):
    """
    Returns recent coordinates breadcrumbs for path reconstruction.
    Query param: ?limit=100 (default 100, max 500).
    """
    limit = min(int(request.args.get("limit", 100)), 500)

    try:
        with db.connection_context():
            forklift = Forklift.get_or_none(Forklift.forklift_id == forklift_id)
            if not forklift:
                return jsonify({"forklift_id": forklift_id, "track_count": 0, "trail": [], "positions": []}), 200

            tracks = (
                ForkliftTrack.select()
                .where(ForkliftTrack.forklift == forklift)
                .order_by(ForkliftTrack.timestamp.desc())
                .limit(limit)
            )
            trail = [t.to_dict() for t in tracks]
            trail.reverse()  # Chronological order

        return jsonify({
            "forklift_id": forklift_id,
            "track_count": len(trail),
            "trail": trail,
            "positions": trail,
        }), 200

    except Exception as e:
        log_event("ERROR", f"Failed to fetch track history: {e}", "ForkliftAPI")
        return jsonify({"error": "Database query failed"}), 500


@forklift_bp.route("/<forklift_id>/image", methods=["POST"])
@legacy_forklift_bp.route("/<forklift_id>/image", methods=["POST"])
def upload_forklift_image_alias(forklift_id: str):
    """
    Backward-compatible image ingestion endpoint for legacy ESP32-CAM firmware.
    Forwards frame directly to central in-memory camera relay.
    """
    from app.services.camera_stream import camera_relay

    if "image" in request.files:
        file = request.files["image"]
        frame_bytes = file.read()
    else:
        frame_bytes = request.get_data()

    if not frame_bytes:
        return jsonify({"error": "Empty frame data"}), 400

    camera_relay.update_frame(frame_bytes)
    return jsonify({"status": "received", "forklift_id": forklift_id, "size_bytes": len(frame_bytes)}), 200

# ==============================================================================
# File: app/api/sensor_routes.py
# Description: Environmental & DHT Sensor Query Endpoints.
# Purpose: Serves real-time and historical temperature/humidity readings to
#          the frontend dashboard, fulfilling all legacy and revised contracts.
# ==============================================================================

from flask import Blueprint, jsonify, request
from datetime import datetime, timedelta, timezone

from app.core.database import db
from app.models.sensor import SensorReading
from app.core.logger import log_event

IST = timezone(timedelta(hours=5, minutes=30))

sensor_bp = Blueprint("sensor", __name__, url_prefix="/api/sensors")
dht_bp = Blueprint("dht", __name__, url_prefix="/api/dht")


def get_latest_sensor_reading():
    """Helper to query the latest sensor reading from SQLite."""
    try:
        with db.connection_context():
            reading = (
                SensorReading.select()
                .order_by(SensorReading.timestamp.desc())
                .first()
            )
            return reading.to_dict() if reading else None
    except Exception as e:
        log_event("ERROR", f"Failed to fetch latest sensor reading: {e}", "SensorAPI")
        return None


# ==============================================================================
# /api/sensors endpoints (called by WarehouseEnvironment.tsx)
# ==============================================================================

@sensor_bp.route("/environment/current", methods=["GET"])
def get_current_environment():
    """Get latest warehouse temperature and humidity."""
    reading = get_latest_sensor_reading()
    if reading:
        return jsonify(reading), 200
    return jsonify({
        "message": "No sensor data available",
        "temperature": None,
        "humidity": None,
        "timestamp": None,
        "status": "unavailable",
    }), 200


@sensor_bp.route("/environment/history", methods=["GET"])
def get_environment_history():
    """Get historical warehouse sensor data."""
    try:
        hours = int(request.args.get("hours", 24))
        limit = min(int(request.args.get("limit", 1000)), 2000)

        current_time = datetime.now(IST)
        start_time = current_time - timedelta(hours=hours)

        with db.connection_context():
            readings = list(
                SensorReading.select()
                .where(SensorReading.timestamp >= start_time)
                .order_by(SensorReading.timestamp.desc())
                .limit(limit)
            )

        data = [r.to_dict() for r in readings]
        return jsonify({"count": len(data), "data": data}), 200
    except Exception as e:
        log_event("ERROR", f"Error in get_environment_history: {e}", "SensorAPI")
        return jsonify({"error": str(e), "data": [], "count": 0}), 200


@sensor_bp.route("/environment/stats", methods=["GET"])
def get_environment_stats():
    """Get statistical summary of environment data."""
    try:
        hours = int(request.args.get("hours", 24))
        current_time = datetime.now(IST)
        start_time = current_time - timedelta(hours=hours)

        with db.connection_context():
            readings = list(
                SensorReading.select()
                .where(SensorReading.timestamp >= start_time)
            )

        if not readings:
            # Return empty nominal statistics if no records logged yet
            return jsonify({
                "temperature": None,
                "humidity": None,
                "period_hours": hours,
                "sample_count": 0,
                "status": "no_data",
            }), 200

        temps = [r.temperature_celsius for r in readings]
        humids = [r.humidity_percent for r in readings]

        latest = readings[0]
        stats = {
            "temperature": {
                "current": round(latest.temperature_celsius, 1),
                "min": round(min(temps), 1),
                "max": round(max(temps), 1),
                "avg": round(sum(temps) / len(temps), 1),
            },
            "humidity": {
                "current": round(latest.humidity_percent, 1),
                "min": round(min(humids), 1),
                "max": round(max(humids), 1),
                "avg": round(sum(humids) / len(humids), 1),
            },
            "period_hours": hours,
            "sample_count": len(readings),
        }
        return jsonify(stats), 200
    except Exception as e:
        log_event("ERROR", f"Error in get_environment_stats: {e}", "SensorAPI")
        return jsonify({"error": str(e)}), 500


@sensor_bp.route("/environment", methods=["POST"])
def add_environment_data():
    """Manual or agent insertion of environmental telemetry."""
    data = request.get_json(silent=True) or {}
    temp = data.get("temperature")
    hum = data.get("humidity")
    sensor_id = data.get("sensor_id", "manual_entry")

    if temp is None or hum is None:
        return jsonify({"error": "temperature and humidity are required"}), 400

    try:
        with db.connection_context():
            reading = SensorReading.create(
                sensor_id=sensor_id,
                temperature_celsius=float(temp),
                humidity_percent=float(hum),
            )
            return jsonify({"status": "created", "reading": reading.to_dict()}), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==============================================================================
# /api/dht endpoints (called by DHTSensorWidget.tsx & WarehouseEnvironment.tsx)
# ==============================================================================

@dht_bp.route("/temperature", methods=["GET"])
def get_temperature():
    """Get the latest temperature received from the DHT sensor."""
    reading = get_latest_sensor_reading()
    if reading:
        return jsonify({
            "temperature": reading.get("temperature"),
            "unit": "celsius",
            "timestamp": reading.get("timestamp"),
            "status": "success",
        }), 200
    return jsonify({"temperature": None, "unit": "celsius", "timestamp": None, "status": "unavailable"}), 200


@dht_bp.route("/humidity", methods=["GET"])
def get_humidity():
    """Get the latest humidity received from the DHT sensor."""
    reading = get_latest_sensor_reading()
    if reading:
        return jsonify({
            "humidity": reading.get("humidity"),
            "unit": "percent",
            "timestamp": reading.get("timestamp"),
            "status": "success",
        }), 200
    return jsonify({"humidity": None, "unit": "percent", "timestamp": None, "status": "unavailable"}), 200


@dht_bp.route("/reading", methods=["GET"])
def get_dht_reading():
    """Get combined temperature and humidity reading."""
    reading = get_latest_sensor_reading()
    if reading:
        return jsonify({
            "temperature": reading.get("temperature"),
            "humidity": reading.get("humidity"),
            "timestamp": reading.get("timestamp"),
            "status": "success",
            "source": reading.get("sensor_id", "rpi_dht11"),
            "sensor_id": reading.get("sensor_id", "rpi_dht11"),
        }), 200
    return jsonify({
        "temperature": None,
        "humidity": None,
        "timestamp": None,
        "status": "unavailable",
        "source": None,
        "note": "Awaiting initial Raspberry Pi DHT11 reading",
    }), 200


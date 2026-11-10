# ==============================================================================
# File: app/api/telemetry_routes.py
# Description: IoT Gateway & Environmental Telemetry Ingestion Endpoints.
# Purpose: High-speed ingestion for phone BLE gateway RSSI signals, Arduino IMU
#          vibration data, and Raspberry Pi DHT11 environmental readings.
#          Routes data directly to in-memory buffers to eliminate DB lock contention.
# ==============================================================================

import time
from flask import Blueprint, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.positioning.signal_buffer import signal_buffer
from app.safety.impact_detector import impact_detector
from app.safety.environmental import environmental_monitor
from app.models.sensor import SensorReading
from app.models.forklift import VibrationReading
from app.api.rssi_routes import record_rssi_packet

telemetry_bp = Blueprint("telemetry", __name__, url_prefix="/api/telemetry")

# Rate-limiting state for telemetry logging to avoid flooding memory buffers
_last_gateway_log_time = {}
_gateway_packet_count = {}


@telemetry_bp.route("/gateway", methods=["POST"])
def ingest_gateway_telemetry():
    """
    Receives BLE beacon RSSI and IMU acceleration packet from an Android phone gateway.
    Payload:
    {
        "gateway_id": "phone_1",
        "forklift_id": "forklift_1",
        "rssi": -65.2,
        "ax": 0.05,
        "ay": 0.02,
        "az": 0.98,
        "magnitude": 0.98,
        "battery": 88
    }
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Invalid or missing JSON payload"}), 400

    gateway_id = data.get("gateway_id")
    forklift_id = data.get("forklift_id", "forklift_1")
    rssi = data.get("rssi")

    if not gateway_id or rssi is None:
        return jsonify({"error": "gateway_id and rssi are required"}), 400

    try:
        rssi_float = float(rssi)
    except (ValueError, TypeError):
        return jsonify({"error": "rssi must be a valid float"}), 400

    socketio = telemetry_bp.socketio if hasattr(telemetry_bp, "socketio") else None

    # 1. Non-blocking ingestion into RAM ring buffer, auto-detection check, rolling log, and rssi_update broadcast
    record_rssi_packet(gateway_id, forklift_id, rssi_float, socketio=socketio)

    # 2. Check for embedded IMU acceleration telemetry
    ax = data.get("ax")
    ay = data.get("ay")
    az = data.get("az")
    magnitude = data.get("magnitude")

    if ax is not None and ay is not None and az is not None:
        try:
            ax_f, ay_f, az_f = float(ax), float(ay), float(az)
            mag_f = float(magnitude) if magnitude is not None else None
            signal_buffer.record_imu(forklift_id, ax_f, ay_f, az_f, mag_f)

            # Evaluate impact against safety thresholds
            socketio = telemetry_bp.socketio if hasattr(telemetry_bp, "socketio") else None
            impact_detector.evaluate_acceleration(
                forklift_id=forklift_id,
                ax=ax_f,
                ay=ay_f,
                az=az_f,
                magnitude=mag_f,
                socketio=socketio,
            )
        except (ValueError, TypeError) as e:
            log_event("WARNING", f"Malformed IMU data from gateway {gateway_id}: {e}", "TelemetryAPI")

    # 3. Live WebSocket broadcast & throttled dashboard logging
    socketio = telemetry_bp.socketio if hasattr(telemetry_bp, "socketio") else None
    now = time.time()
    last_log_t = _last_gateway_log_time.get(gateway_id, 0.0)
    pkt_count = _gateway_packet_count.get(gateway_id, 0) + 1
    _gateway_packet_count[gateway_id] = pkt_count

    if socketio and ax is not None and ay is not None and az is not None:
        try:
            socketio.emit(
                "gateway_telemetry",
                {
                    "gateway_id": gateway_id,
                    "forklift_id": forklift_id,
                    "rssi": rssi_float,
                    "ax": float(ax),
                    "ay": float(ay),
                    "az": float(az),
                    "magnitude": float(magnitude) if magnitude is not None else None,
                    "battery": data.get("battery"),
                    "packet_count": pkt_count,
                },
                namespace="/",
            )
        except Exception:
            pass

    if now - last_log_t >= 1.0 or pkt_count == 1:
        _last_gateway_log_time[gateway_id] = now
        imu_str = (
            f" | IMU: [{float(ax):.2f}, {float(ay):.2f}, {float(az):.2f}]g (|a|={float(magnitude):.2f}g)"
            if (ax is not None and magnitude is not None)
            else ""
        )
        log_event(
            "INFO",
            f"Gateway '{gateway_id}' -> '{forklift_id}' | RSSI: {rssi_float:.1f} dBm{imu_str} (pkt #{pkt_count})",
            "GatewayTelemetry",
            data={
                "gateway_id": gateway_id,
                "forklift_id": forklift_id,
                "rssi": rssi_float,
                "ax": ax,
                "ay": ay,
                "az": az,
                "magnitude": magnitude,
            },
        )

    return jsonify({"status": "recorded", "gateway_id": gateway_id}), 200


@telemetry_bp.route("/dht", methods=["POST"])
def ingest_dht_telemetry():
    """
    Receives ambient temperature and humidity metrics from the Raspberry Pi daemon.
    Payload:
    {
        "sensor_id": "rpi_warehouse_1",
        "temperature": 24.5,
        "humidity": 55.2
    }
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Invalid or missing JSON payload"}), 400

    sensor_id = data.get("sensor_id", "rpi_sensor_1")
    temp = data.get("temperature")
    hum = data.get("humidity")

    if temp is None or hum is None:
        return jsonify({"error": "temperature and humidity are required"}), 400

    try:
        temp_f = float(temp)
        hum_f = float(hum)
    except (ValueError, TypeError):
        return jsonify({"error": "temperature and humidity must be numeric"}), 400

    # 1. Persist to database
    try:
        with db.connection_context():
            reading = SensorReading.create(
                sensor_id=sensor_id,
                temperature_celsius=temp_f,
                humidity_percent=hum_f,
            )
            reading_dict = reading.to_dict()

    except Exception as e:
        log_event("ERROR", f"Failed to persist DHT reading: {e}", "TelemetryAPI")
        return jsonify({"error": "Database error"}), 500

    # 2. Check safety thresholds & alert if out of bounds
    socketio = telemetry_bp.socketio if hasattr(telemetry_bp, "socketio") else None
    environmental_monitor.evaluate_reading(
        sensor_id=sensor_id,
        temperature=temp_f,
        humidity=hum_f,
        socketio=socketio,
    )

    # 3. Log structured climate event for dashboard and observability
    log_event(
        "INFO",
        f"DHT Climate '{sensor_id}' -> Temp: {temp_f:.1f}°C | Humidity: {hum_f:.1f}%",
        "DHTSensor",
        data={"sensor_id": sensor_id, "temperature": temp_f, "humidity": hum_f},
    )

    # 4. Broadcast real-time environmental update to frontend
    if socketio:
        socketio.emit("sensor_telemetry", reading_dict)

    return jsonify({"status": "recorded", "reading": reading_dict}), 200

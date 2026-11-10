# ==============================================================================
# File: app/api/rssi_routes.py
# Description: BLE RSSI Telemetry, Anchor Node Proxies & Position Triggers.
# Purpose: Fulfills all legacy frontend `/api/rssi/*` route contracts for RSSI
#          monitoring, gateway positioning, setup initialization, and accuracy.
# ==============================================================================

import math
import time
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.models.gateway import GatewayNode, SystemSetting
from app.positioning.engine import positioning_engine
from app.positioning.signal_buffer import signal_buffer

IST = timezone(timedelta(hours=5, minutes=30))
rssi_bp = Blueprint("rssi", __name__, url_prefix="/api/rssi")

# Rolling in-memory history of submitted RSSI packets for the RSSI table view
_rssi_history_log = []
_MAX_HISTORY = 500


def record_rssi_packet(
    gateway_id: str,
    forklift_id: str,
    rssi: float,
    socketio=None,
    timestamp: float = None,
) -> dict:
    """
    Central helper for processing an RSSI packet from any route.
    1. Buffers reading in RAM for trilateration.
    2. Auto-detects and provisions new gateway anchor nodes with geometry-aware default positions.
    3. Maintains rolling in-memory history log for frontend RSSI table.
    4. Emits real-time WebSocket events ('rssi_update', 'gateway_discovered', 'gateway_updated').
    """
    now_iso = datetime.now(IST).isoformat()
    record = {
        "id": len(_rssi_history_log) + 1,
        "gateway_id": gateway_id,
        "forklift_id": forklift_id,
        "rssi": round(float(rssi), 1),
        "timestamp": now_iso,
    }
    _rssi_history_log.append(record)
    if len(_rssi_history_log) > _MAX_HISTORY:
        _rssi_history_log.pop(0)

    # Ingest into signal buffer
    signal_buffer.record_rssi(gateway_id, forklift_id, float(rssi), timestamp=timestamp)

    # Auto-detection check in database
    try:
        with db.connection_context():
            node = GatewayNode.get_or_none(GatewayNode.gateway_id == gateway_id)
            if node is None:
                # Gateway not found -> Auto-detect and assign default position!
                room_dims = SystemSetting.get_room_dimensions()
                w = float(room_dims.get("width", 5.0))
                l = float(room_dims.get("length", 5.0))

                existing_count = GatewayNode.select().count()
                default_positions = [
                    {"x": round(0.25 * w, 2), "y": round(0.25 * l, 2), "z": 1.2},  # 1st: NW
                    {"x": round(0.75 * w, 2), "y": round(0.25 * l, 2), "z": 1.2},  # 2nd: NE
                    {"x": round(0.50 * w, 2), "y": round(0.75 * l, 2), "z": 1.2},  # 3rd: S (Triangle)
                    {"x": round(0.25 * w, 2), "y": round(0.75 * l, 2), "z": 1.2},  # 4th: SW
                    {"x": round(0.75 * w, 2), "y": round(0.75 * l, 2), "z": 1.2},  # 5th: SE
                ]

                if existing_count < len(default_positions):
                    pos = default_positions[existing_count]
                else:
                    angle = (existing_count * 2.0 * math.pi) / 8.0
                    pos = {
                        "x": round(0.5 * w + 0.35 * w * math.cos(angle), 2),
                        "y": round(0.5 * l + 0.35 * l * math.sin(angle), 2),
                        "z": 1.2,
                    }

                friendly_name = gateway_id.replace('_', ' ').title()
                node = GatewayNode.create(
                    gateway_id=gateway_id,
                    name=friendly_name,
                    location_x=pos["x"],
                    location_y=pos["y"],
                    location_z=pos["z"],
                    is_active=True,
                    last_seen=datetime.now(IST),
                )
                positioning_engine.invalidate_gateway_cache()
                node_dict = node.to_dict()

                log_event(
                    "INFO",
                    f"Auto-detected BLE gateway '{gateway_id}' -> Assigned default position ({pos['x']}, {pos['y']}, {pos['z']})m",
                    "GatewayDiscovery",
                    data={"gateway_id": gateway_id, "position": pos},
                )

                if socketio:
                    try:
                        socketio.emit("gateway_discovered", node_dict, namespace="/")
                        socketio.emit("gateway_updated", node_dict, namespace="/")
                    except Exception:
                        pass
            else:
                # Existing gateway: update last_seen and active status
                node.last_seen = datetime.now(IST)
                node.is_active = True
                node.save()
    except Exception as e:
        log_event("WARNING", f"Gateway auto-provisioning check failed: {e}", "RssiAPI")

    if socketio:
        try:
            socketio.emit("rssi_update", {"reading": record}, namespace="/")
        except Exception:
            pass

    return record


@rssi_bp.route("/setup", methods=["GET"])
def setup_gateways():
    """Initializes or resets default gateway anchor positions."""
    try:
        room_dims = SystemSetting.get_room_dimensions()
        room_w = float(room_dims.get("width", 5.0))
        room_l = float(room_dims.get("length", 5.0))
        defaults = [
            {"id": "phone_1", "name": "Phone 1 (NW)", "x": round(room_w * 0.25, 2), "y": round(room_l * 0.25, 2), "z": 1.2},
            {"id": "phone_2", "name": "Phone 2 (NE)", "x": round(room_w * 0.75, 2), "y": round(room_l * 0.25, 2), "z": 1.2},
            {"id": "phone_3", "name": "Phone 3 (SW)", "x": round(room_w * 0.25, 2), "y": round(room_l * 0.75, 2), "z": 1.2},
            {"id": "phone_4", "name": "Phone 4 (SE)", "x": round(room_w * 0.75, 2), "y": round(room_l * 0.75, 2), "z": 1.2},
        ]
        created_list = []
        with db.connection_context():
            for d in defaults:
                node, _ = GatewayNode.get_or_create(
                    gateway_id=d["id"],
                    defaults={
                        "name": d["name"],
                        "location_x": d["x"],
                        "location_y": d["y"],
                        "location_z": d["z"],
                        "is_active": True,
                    },
                )
                created_list.append(node.to_dict())

        positioning_engine.invalidate_gateway_cache()
        return jsonify({
            "status": "success",
            "message": "Gateways initialized",
            "gateways": created_list,
        }), 200
    except Exception as e:
        log_event("ERROR", f"Error in /api/rssi/setup: {e}", "RssiAPI")
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("", methods=["POST"])
@rssi_bp.route("/", methods=["POST"])
def submit_rssi():
    """Ingests RSSI reading from mobile or test script and triggers positioning."""
    data = request.get_json(silent=True) or {}
    gateway_id = data.get("gateway_id")
    rssi = data.get("rssi")
    forklift_id = data.get("forklift_id", "forklift_001")

    if not gateway_id or rssi is None:
        return jsonify({"error": "gateway_id and rssi are required"}), 400

    try:
        rssi_f = float(rssi)
        socketio = rssi_bp.socketio if hasattr(rssi_bp, "socketio") else None

        record = record_rssi_packet(gateway_id, forklift_id, rssi_f, socketio=socketio)

        # Calculate latest position
        pos = positioning_engine.get_current_position()

        return jsonify({
            "status": "success",
            "message": "RSSI reading recorded",
            "rssi_record": record,
            "position": pos,
        }), 200
    except Exception as e:
        log_event("ERROR", f"Error submitting RSSI: {e}", "RssiAPI")
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("/gateways", methods=["GET"])
@rssi_bp.route("/gateways/list", methods=["GET"])
def get_all_gateways():
    """Returns all gateway positions for the canvas layout."""
    try:
        with db.connection_context():
            nodes = list(GatewayNode.select())
            gws = [n.to_dict() for n in nodes]
        return jsonify({
            "status": "success",
            "count": len(gws),
            "gateways": gws,
        }), 200
    except Exception as e:
        return jsonify({"error": str(e), "gateways": [], "count": 0}), 500


@rssi_bp.route("/gateways/<gateway_id>", methods=["GET"])
def get_single_gateway(gateway_id):
    """Returns details for a specific gateway."""
    try:
        with db.connection_context():
            node = GatewayNode.get_or_none(GatewayNode.gateway_id == gateway_id)
            if not node:
                return jsonify({"error": "Gateway not found"}), 404
            return jsonify(node.to_dict()), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("/gateways/<gateway_id>", methods=["PUT"])
def update_gateway(gateway_id):
    """Updates gateway position (e.g. from canvas drag-and-drop)."""
    data = request.get_json(silent=True) or {}
    try:
        with db.connection_context():
            node, _ = GatewayNode.get_or_create(gateway_id=gateway_id)
            if "name" in data:
                node.name = data["name"]
            loc = data.get("location") or {}
            if "x" in loc:
                node.location_x = float(loc["x"])
            elif "location_x" in data:
                node.location_x = float(data["location_x"])
            if "y" in loc:
                node.location_y = float(loc["y"])
            elif "location_y" in data:
                node.location_y = float(data["location_y"])
            if "z" in loc:
                node.location_z = float(loc["z"])
            elif "location_z" in data:
                node.location_z = float(data["location_z"])
            if "is_active" in data:
                node.is_active = bool(data["is_active"])

            node.save()
            positioning_engine.invalidate_gateway_cache()
            node_dict = node.to_dict()

            socketio = rssi_bp.socketio if hasattr(rssi_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateway_updated", node_dict, namespace="/")
                except Exception:
                    pass

            return jsonify(node_dict), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("/gateways/<gateway_id>", methods=["DELETE"])
def delete_gateway(gateway_id):
    """Deletes a gateway anchor."""
    try:
        with db.connection_context():
            node = GatewayNode.get_or_none(GatewayNode.gateway_id == gateway_id)
            if node:
                node.delete_instance()
                positioning_engine.invalidate_gateway_cache()

                socketio = rssi_bp.socketio if hasattr(rssi_bp, "socketio") else None
                if socketio:
                    try:
                        socketio.emit("gateway_deleted", {"gateway_id": gateway_id}, namespace="/")
                    except Exception:
                        pass

                return jsonify({"status": "success", "message": f"Gateway {gateway_id} deleted"}), 200
            return jsonify({"status": "not_found", "message": "Gateway not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("/gateways/add", methods=["POST"])
def add_or_update_gateway():
    """Adds or updates gateway from simple form fields."""
    data = request.get_json(silent=True) or {}
    name = data.get("name") or data.get("gateway_id")
    if not name:
        return jsonify({"error": "name is required"}), 400

    gid = data.get("gateway_id") or name.lower().replace(" ", "_")
    try:
        with db.connection_context():
            node, _ = GatewayNode.get_or_create(gateway_id=gid)
            node.name = name
            node.location_x = float(data.get("location_x", data.get("x", 0.0)))
            node.location_y = float(data.get("location_y", data.get("y", 0.0)))
            node.location_z = float(data.get("location_z", data.get("z", 1.2)))
            node.is_active = True
            node.save()
            positioning_engine.invalidate_gateway_cache()
            node_dict = node.to_dict()

            socketio = rssi_bp.socketio if hasattr(rssi_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateway_updated", node_dict, namespace="/")
                except Exception:
                    pass
            node_dict = node.to_dict()

        return jsonify({
            "status": "success",
            "message": "Gateway configured",
            "gateway": node_dict,
        }), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@rssi_bp.route("/history", methods=["GET"])
def get_rssi_history():
    """Returns recent RSSI history."""
    limit = min(int(request.args.get("limit", 100)), 500)
    readings = list(reversed(_rssi_history_log[-limit:]))
    return jsonify({
        "count": len(readings),
        "readings": readings,
    }), 200


@rssi_bp.route("/position/latest", methods=["GET"])
def get_latest_position():
    """Returns latest calculated coordinates."""
    pos = positioning_engine.get_current_position()
    if pos and pos.get("x") is not None:
        return jsonify({
            "status": "success",
            "message": "Position retrieved",
            "position": {
                "forklift_id": pos.get("forklift_id", "forklift_001"),
                "x": pos["x"],
                "y": pos["y"],
                "z": 0.0,
                "accuracy": pos.get("accuracy_meters", 1.0),
                "speed": pos.get("speed_mps", 0.0),
                "confidence": pos.get("confidence", 85.0),
                "gateway_count": pos.get("gateway_count", 0),
                "method": pos.get("method", "kalman"),
                "timestamp": pos.get("timestamp"),
            },
        }), 200
    return jsonify({
        "message": "No position data available",
        "position": None,
    }), 200


@rssi_bp.route("/position/calculate", methods=["POST"])
def calculate_position_now():
    """Forces an immediate positioning estimation cycle."""
    pos = positioning_engine.get_current_position()
    return jsonify({
        "status": "success",
        "position": pos or {"x": 2.5, "y": 2.5, "accuracy": 1.0},
    }), 200


@rssi_bp.route("/debug", methods=["GET"])
def get_debug_info():
    """Returns internal buffer and engine diagnostic metrics."""
    return jsonify({
        "status": "online",
        "active_gateways": signal_buffer.get_active_gateways(),
        "current_position": positioning_engine.get_current_position(),
        "imu_variance": signal_buffer.get_imu_variance(),
    }), 200


# ==============================================================================
# File: app/api/gateway_routes.py
# Description: BLE Gateway Anchor Nodes, Dynamic Room Geometry & Calibration Endpoints.
# Purpose: Provides RESTful querying and configuration of fixed phone gateway
#          spatial coordinates (x, y, z), dynamic room dimensions, per-mobile RF
#          calibration parameters, and auto-layout geometry calculators.
# ==============================================================================

import math
from flask import Blueprint, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.models.gateway import GatewayNode, SystemSetting
from app.positioning.engine import positioning_engine

gateway_bp = Blueprint("gateways", __name__, url_prefix="/api/gateways")


@gateway_bp.route("", methods=["GET"])
def get_gateways():
    """Returns all configured gateway nodes, their coordinates, and per-mobile calibration."""
    try:
        with db.connection_context():
            nodes = list(GatewayNode.select())
            result = [n.to_dict() for n in nodes]
        return jsonify({"gateways": result}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve gateways: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("", methods=["POST"])
def register_or_update_gateway():
    """
    Registers or updates a gateway's physical anchor coordinates and calibration.
    Payload:
    {
        "gateway_id": "phone_1",
        "name": "North Wall Anchor",
        "x": 2.0,
        "y": 8.0,
        "z": 2.5,
        "tx_power": -68.5,        (optional per-mobile calibration)
        "path_loss_n": 2.05,      (optional per-mobile calibration)
        "noise_sigma": 2.2,       (optional per-mobile noise spread)
        "is_active": true
    }
    """
    data = request.get_json(silent=True)
    if not data or not data.get("gateway_id"):
        return jsonify({"error": "gateway_id is required"}), 400

    gid = data["gateway_id"]
    try:
        with db.connection_context():
            node, created = GatewayNode.get_or_create(
                gateway_id=gid,
                defaults={
                    "name": data.get("name", gid),
                    "location_x": float(data.get("x", 0.0)),
                    "location_y": float(data.get("y", 0.0)),
                    "location_z": float(data.get("z", 2.5)),
                    "calibrated_tx_power": float(data["tx_power"]) if "tx_power" in data else None,
                    "calibrated_path_loss_n": float(data["path_loss_n"]) if "path_loss_n" in data else None,
                    "calibrated_noise_sigma": float(data["noise_sigma"]) if "noise_sigma" in data else 2.5,
                    "is_active": bool(data.get("is_active", True)),
                },
            )
            if not created:
                if "name" in data:
                    node.name = data["name"]
                if "x" in data:
                    node.location_x = float(data["x"])
                if "y" in data:
                    node.location_y = float(data["y"])
                if "z" in data:
                    node.location_z = float(data["z"])
                if "is_active" in data:
                    node.is_active = bool(data["is_active"])
                if "tx_power" in data:
                    node.calibrated_tx_power = float(data["tx_power"]) if data["tx_power"] is not None else None
                if "path_loss_n" in data:
                    node.calibrated_path_loss_n = float(data["path_loss_n"]) if data["path_loss_n"] is not None else None
                if "noise_sigma" in data:
                    node.calibrated_noise_sigma = float(data["noise_sigma"]) if data["noise_sigma"] is not None else 2.5
                node.save()

            positioning_engine.invalidate_gateway_cache()
            node_dict = node.to_dict()

            socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateway_updated", node_dict, namespace="/")
                except Exception:
                    pass

        log_event("INFO", f"Configured gateway '{gid}' at ({node.location_x}, {node.location_y})", "GatewayAPI")
        return jsonify({"gateway": node_dict}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to save gateway: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("/<gateway_id>", methods=["DELETE"])
def delete_gateway(gateway_id: str):
    """Deletes a gateway node from the active registry."""
    try:
        with db.connection_context():
            deleted = GatewayNode.delete().where(GatewayNode.gateway_id == gateway_id).execute()
        if deleted:
            positioning_engine.invalidate_gateway_cache()
            socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateway_deleted", {"gateway_id": gateway_id}, namespace="/")
                except Exception:
                    pass
            log_event("INFO", f"Deleted gateway '{gateway_id}'", "GatewayAPI")
            return jsonify({"status": "deleted", "gateway_id": gateway_id}), 200
        return jsonify({"error": f"Gateway '{gateway_id}' not found"}), 404
    except Exception as e:
        log_event("ERROR", f"Failed to delete gateway: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("/<gateway_id>/calibrate", methods=["POST"])
def calibrate_gateway(gateway_id: str):
    """
    Calibrates an individual mobile phone gateway.
    Supports either:
      Mode A (Direct params):
        { "tx_power": -68.5, "path_loss_n": 2.1, "noise_sigma": 2.5 }
      Mode B (Fitting from measured distance & RSSI points):
        { "samples": [ {"distance": 1.0, "rssi": -68.0}, {"distance": 2.0, "rssi": -75.0} ] }
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Payload required"}), 400

    try:
        with db.connection_context():
            node = GatewayNode.get_or_none(GatewayNode.gateway_id == gateway_id)
            if not node:
                return jsonify({"error": f"Gateway '{gateway_id}' not found"}), 404

            # Reset to global defaults if requested
            if data.get("reset"):
                node.calibrated_tx_power = None
                node.calibrated_path_loss_n = None
                node.calibrated_noise_sigma = 2.5
                node.save()
                positioning_engine.invalidate_gateway_cache()
                node_dict = node.to_dict()
                socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
                if socketio:
                    try:
                        socketio.emit("gateway_updated", node_dict, namespace="/")
                    except Exception:
                        pass
                log_event("INFO", f"Reset calibration for gateway '{gateway_id}' to global defaults", "GatewayAPI")
                return jsonify({"status": "reset", "gateway": node_dict}), 200

            # Mode A: Direct values
            if "tx_power" in data or "path_loss_n" in data or "noise_sigma" in data:
                if "tx_power" in data:
                    node.calibrated_tx_power = float(data["tx_power"]) if data["tx_power"] is not None else None
                if "path_loss_n" in data:
                    node.calibrated_path_loss_n = float(data["path_loss_n"]) if data["path_loss_n"] is not None else None
                if "noise_sigma" in data:
                    node.calibrated_noise_sigma = float(data["noise_sigma"]) if data["noise_sigma"] is not None else 2.5
                node.save()
                positioning_engine.invalidate_gateway_cache()
                node_dict = node.to_dict()

                socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
                if socketio:
                    try:
                        socketio.emit("gateway_updated", node_dict, namespace="/")
                    except Exception:
                        pass

                log_event("INFO", f"Calibrated gateway '{gateway_id}' directly: P0={node.calibrated_tx_power}, n={node.calibrated_path_loss_n}, sigma={node.calibrated_noise_sigma}", "GatewayAPI")
                return jsonify({"status": "calibrated", "gateway": node_dict}), 200

            # Mode B: Curve fitting from empirical samples
            samples = data.get("samples", [])
            if len(samples) < 2:
                return jsonify({"error": "At least 2 distance/rssi samples required for curve fitting"}), 400

            # Fit RSSI = A - 10 * n * log10(d)
            # y = RSSI, x = -10 * log10(d)
            # y = n * x + A
            xs = []
            ys = []
            for s in samples:
                d = float(s.get("distance", 0.0))
                r = float(s.get("rssi", -100.0))
                if d <= 0.05 or r >= 0:
                    continue
                xs.append(-10.0 * math.log10(d))
                ys.append(r)

            if len(xs) < 2:
                return jsonify({"error": "Valid positive distances required"}), 400

            m = len(xs)
            mean_x = sum(xs) / m
            mean_y = sum(ys) / m

            denom = sum((x - mean_x) ** 2 for x in xs)
            if abs(denom) < 1e-6:
                # All points at same distance: fit only A
                n_fit = 2.0
                a_fit = mean_y - n_fit * mean_x
            else:
                n_fit = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
                # Clamp n to physical bounds [1.2, 4.5]
                n_fit = max(1.2, min(4.5, n_fit))
                a_fit = mean_y - n_fit * mean_x

            # Calculate residual standard deviation (noise sigma)
            residuals = [y - (n_fit * x + a_fit) for x, y in zip(xs, ys)]
            sigma = math.sqrt(sum(res ** 2 for res in residuals) / m)
            sigma = max(1.0, min(8.0, sigma))

            node.calibrated_tx_power = round(a_fit, 2)
            node.calibrated_path_loss_n = round(n_fit, 3)
            node.calibrated_noise_sigma = round(sigma, 2)
            node.save()
            positioning_engine.invalidate_gateway_cache()
            node_dict = node.to_dict()

            socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateway_updated", node_dict, namespace="/")
                except Exception:
                    pass

            log_event("INFO", f"Calibrated gateway '{gateway_id}' from {m} samples: P0={node.calibrated_tx_power}, n={node.calibrated_path_loss_n}, sigma={node.calibrated_noise_sigma}", "GatewayAPI")
            return jsonify({
                "status": "calibrated",
                "fit_summary": {
                    "samples_used": m,
                    "tx_power_1m": node.calibrated_tx_power,
                    "path_loss_n": node.calibrated_path_loss_n,
                    "noise_sigma": node.calibrated_noise_sigma,
                },
                "gateway": node_dict
            }), 200

    except Exception as e:
        log_event("ERROR", f"Failed to calibrate gateway: {e}", "GatewayAPI")
        return jsonify({"error": f"Calibration failed: {e}"}), 500


@gateway_bp.route("/room", methods=["GET"])
def get_room_dimensions():
    """Returns dynamic room dimensions (width, length)."""
    try:
        with db.connection_context():
            dims = SystemSetting.get_room_dimensions()
        return jsonify({"room": dims}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to get room dimensions: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("/room", methods=["POST", "PUT"])
def set_room_dimensions():
    """
    Sets dynamic room dimensions.
    Payload: { "width": 5.0, "length": 5.0 }
    """
    data = request.get_json(silent=True)
    if not data or "width" not in data or "length" not in data:
        return jsonify({"error": "width and length required"}), 400

    try:
        w = max(1.0, float(data["width"]))
        l = max(1.0, float(data["length"]))
        with db.connection_context():
            SystemSetting.set_room_dimensions(w, l)
        log_event("INFO", f"Updated room dimensions to {w:.2f}m x {l:.2f}m", "GatewayAPI")
        return jsonify({"status": "updated", "room": {"width": w, "length": l}}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to set room dimensions: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("/auto-layout", methods=["POST"])
def calculate_auto_layout():
    """
    Calculates optimal anchor placements for arbitrary room dimensions and phone counts.
    Payload:
    {
        "width": 5.0,                         (optional, defaults to stored room width)
        "length": 5.0,                        (optional, defaults to stored room length)
        "gateway_ids": ["phone_1", "phone_2", "phone_3", "phone_4"], (or "count": 4)
        "shape": "auto" | "quadrants" | "triangle" | "pentagon" | "grid",
        "apply": false                        (if true, saves new coordinates directly to database)
    }
    """
    data = request.get_json(silent=True) or {}

    with db.connection_context():
        current_room = SystemSetting.get_room_dimensions()

    w = float(data.get("width", current_room["width"]))
    l = float(data.get("length", current_room["length"]))
    shape = data.get("shape", "auto").lower()
    apply_to_db = bool(data.get("apply", False))

    # Determine gateway list
    if "gateway_ids" in data and isinstance(data["gateway_ids"], list):
        gw_ids = [str(gid) for gid in data["gateway_ids"]]
    else:
        with db.connection_context():
            active_nodes = list(GatewayNode.select().where(GatewayNode.is_active == True))
            if active_nodes:
                gw_ids = [n.gateway_id for n in active_nodes]
            else:
                count = int(data.get("count", 4))
                gw_ids = [f"phone_{i+1}" for i in range(count)]

    n = len(gw_ids)
    if n < 3:
        return jsonify({"error": "At least 3 gateways required for positioning layout"}), 400

    coords = []

    # Case 1: 3 Gateways (Inscribed Triangle)
    if (shape == "triangle") or (shape == "auto" and n == 3):
        # 3 points forming an inscribed triangle with safe wall margin
        coords = [
            {"x": round(0.20 * w, 2), "y": round(0.20 * l, 2)},
            {"x": round(0.80 * w, 2), "y": round(0.20 * l, 2)},
            {"x": round(0.50 * w, 2), "y": round(0.80 * l, 2)},
        ]

    # Case 2: 5 Gateways (Pentagon)
    elif (shape == "pentagon") or (shape == "auto" and n == 5):
        # Inscribed regular pentagon centered at (W/2, L/2)
        cx, cy = 0.5 * w, 0.5 * l
        rx, ry = 0.35 * w, 0.35 * l
        for k in range(5):
            theta = math.pi / 2.0 + k * (2.0 * math.pi / 5.0)
            coords.append({
                "x": round(cx + rx * math.cos(theta), 2),
                "y": round(cy + ry * math.sin(theta), 2),
            })

    # Case 3: 4 Gateways (Quadrant Centers)
    elif (shape == "quadrants") or (shape == "auto" and n == 4):
        coords = [
            {"x": round(0.25 * w, 2), "y": round(0.25 * l, 2)},
            {"x": round(0.75 * w, 2), "y": round(0.25 * l, 2)},
            {"x": round(0.25 * w, 2), "y": round(0.75 * l, 2)},
            {"x": round(0.75 * w, 2), "y": round(0.75 * l, 2)},
        ]

    # Case 4: General Grid Tessellation (6, 8, etc.)
    else:
        # Determine best grid decomposition kx * ky >= n matching aspect ratio
        aspect = w / max(0.1, l)
        best_kx, best_ky = 2, 2
        min_waste = 999
        for kx in range(1, n + 1):
            ky = math.ceil(n / kx)
            if kx * ky >= n:
                ratio_diff = abs((kx / ky) - aspect)
                waste = (kx * ky - n) + ratio_diff
                if waste < min_waste:
                    min_waste = waste
                    best_kx, best_ky = kx, ky

        # Generate center points for the grid cells
        grid_points = []
        for j in range(best_ky):
            y_pos = (2 * j + 1) * l / (2 * best_ky)
            for i in range(best_kx):
                x_pos = (2 * i + 1) * w / (2 * best_kx)
                grid_points.append({"x": round(x_pos, 2), "y": round(y_pos, 2)})

        coords = grid_points[:n]

    # Map coordinates to gateway IDs
    layout_result = []
    for i, gid in enumerate(gw_ids):
        pos = coords[i] if i < len(coords) else {"x": round(0.5 * w, 2), "y": round(0.5 * l, 2)}
        layout_result.append({
            "gateway_id": gid,
            "x": pos["x"],
            "y": pos["y"],
            "z": 2.5,
        })

    # Apply directly to database if requested
    if apply_to_db:
        try:
            with db.connection_context():
                for item in layout_result:
                    node, _ = GatewayNode.get_or_create(gateway_id=item["gateway_id"])
                    node.location_x = item["x"]
                    node.location_y = item["y"]
                    node.location_z = item["z"]
                    node.is_active = True
                    node.save()
            positioning_engine.invalidate_gateway_cache()
            socketio = gateway_bp.socketio if hasattr(gateway_bp, "socketio") else None
            if socketio:
                try:
                    socketio.emit("gateways_reloaded", {"layout": layout_result}, namespace="/")
                except Exception:
                    pass
            log_event("INFO", f"Applied auto-layout to {len(layout_result)} gateways", "GatewayAPI")
        except Exception as e:
            log_event("ERROR", f"Failed to apply auto-layout to database: {e}", "GatewayAPI")
            return jsonify({"error": "Failed to persist auto-layout"}), 500

    return jsonify({
        "status": "success",
        "room": {"width": w, "length": l},
        "applied_to_db": apply_to_db,
        "layout": layout_result,
    }), 200


@gateway_bp.route("/settings", methods=["GET"])
def get_settings():
    """Returns persistent system settings."""
    try:
        with db.connection_context():
            settings = list(SystemSetting.select())
            result = {s.key: s.get_setting(s.key) for s in settings}
        return jsonify({"settings": result}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve settings: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500


@gateway_bp.route("/settings/<key>", methods=["POST", "PUT"])
def set_setting(key: str):
    """Sets a persistent system setting."""
    data = request.get_json(silent=True)
    if data is None or "value" not in data:
        return jsonify({"error": "value field required"}), 400

    try:
        with db.connection_context():
            SystemSetting.set_setting(key, data["value"])
        log_event("INFO", f"Updated system setting '{key}'", "GatewayAPI")
        return jsonify({"status": "updated", "key": key, "value": data["value"]}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to set setting: {e}", "GatewayAPI")
        return jsonify({"error": "Database error"}), 500

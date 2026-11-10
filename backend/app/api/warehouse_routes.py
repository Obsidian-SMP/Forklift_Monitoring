# ==============================================================================
# File: app/api/warehouse_routes.py
# Description: Warehouse Floorplan Map Image Endpoints.
# Purpose: Manages floorplan background image persistence for canvas overlay.
# ==============================================================================

import json
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.models.gateway import SystemSetting

IST = timezone(timedelta(hours=5, minutes=30))
warehouse_bp = Blueprint("warehouse", __name__, url_prefix="/api/warehouse")


@warehouse_bp.route("/map", methods=["GET"])
def get_warehouse_map():
    """Get the current uploaded warehouse map image."""
    try:
        with db.connection_context():
            map_raw = SystemSetting.get_setting("warehouse_map_data", None)
            if not map_raw:
                return jsonify({"error": "No map uploaded"}), 404

            map_data = json.loads(map_raw) if isinstance(map_raw, str) else map_raw
            return jsonify({
                "id": 1,
                "image_data": map_data.get("image_data"),
                "width": map_data.get("width", 10.0),
                "height": map_data.get("height", 10.0),
                "created_at": map_data.get("created_at", datetime.now(IST).isoformat()),
            }), 200
    except Exception as e:
        log_event("ERROR", f"Error retrieving warehouse map: {e}", "WarehouseAPI")
        return jsonify({"error": str(e)}), 500


@warehouse_bp.route("/map", methods=["POST"])
def upload_warehouse_map():
    """Upload or replace current warehouse map image."""
    try:
        data = request.get_json(silent=True) or {}
        image_data = data.get("image_data")
        if not image_data or not isinstance(image_data, str) or not image_data.startswith("data:image"):
            return jsonify({"error": "Invalid or missing image_data (must be base64 data URI)"}), 400

        width = float(data.get("width", 10.0))
        height = float(data.get("height", 10.0))

        record = {
            "image_data": image_data,
            "width": width,
            "height": height,
            "created_at": datetime.now(IST).isoformat(),
        }

        with db.connection_context():
            SystemSetting.set_setting("warehouse_map_data", json.dumps(record))

        log_event("INFO", "Warehouse floorplan map updated", "WarehouseAPI")
        return jsonify({
            "message": "Warehouse map uploaded successfully",
            "id": 1,
            "created_at": record["created_at"],
        }), 201
    except Exception as e:
        log_event("ERROR", f"Error uploading warehouse map: {e}", "WarehouseAPI")
        return jsonify({"error": str(e)}), 500


@warehouse_bp.route("/map", methods=["DELETE"])
def delete_warehouse_map():
    """Delete the warehouse map image."""
    try:
        with db.connection_context():
            setting = SystemSetting.get_or_none(SystemSetting.key == "warehouse_map_data")
            if setting:
                setting.delete_instance()
                return jsonify({"message": "Warehouse map deleted"}), 200
            return jsonify({"error": "No map to delete"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==============================================================================
# File: app/api/alert_routes.py
# Description: Safety Alarms & Incident Management Endpoints.
# Purpose: Provides retrieval, acknowledgement workflows, statistics, and threshold
#          settings for safety alerts, geofence breaches, and collision impacts.
# ==============================================================================

from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify

from app.core.config import Config
from app.core.logger import log_event
from app.core.database import db
from app.models.alert import SafetyAlert
from app.models.gateway import SystemSetting

IST = timezone(timedelta(hours=5, minutes=30))
alert_bp = Blueprint("alerts", __name__, url_prefix="/api/alerts")


@alert_bp.route("", methods=["GET"])
def get_alerts():
    """
    Returns safety alerts with optional unacknowledged filter.
    Query params:
      - unack_only: bool (default false)
      - limit: int (default 50, max 200)
    """
    unack_only = request.args.get("unack_only", "false").lower() == "true"
    limit = min(int(request.args.get("limit", 50)), 200)

    try:
        with db.connection_context():
            query = SafetyAlert.select().order_by(SafetyAlert.created_at.desc())
            if unack_only:
                query = query.where(SafetyAlert.is_acknowledged == False)

            alerts = [a.to_dict() for a in query.limit(limit)]

        return jsonify({"alerts": alerts, "count": len(alerts)}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to retrieve alerts: {e}", "AlertAPI")
        return jsonify({"error": "Database error"}), 500


@alert_bp.route("/<alert_id>/ack", methods=["POST"])
@alert_bp.route("/<alert_id>/acknowledge", methods=["POST"])
def acknowledge_alert(alert_id: str):
    """Marks a safety alert as acknowledged by the operator."""
    try:
        with db.connection_context():
            alert = SafetyAlert.get_or_none(SafetyAlert.alert_id == alert_id)
            if not alert:
                return jsonify({"error": f"Alert '{alert_id}' not found"}), 404

            alert.is_acknowledged = True
            alert.acknowledged_at = datetime.now(IST)
            alert.save()

            alert_dict = alert.to_dict()

        log_event("INFO", f"Alert '{alert_id}' acknowledged by operator", "AlertAPI")

        socketio = alert_bp.socketio if hasattr(alert_bp, "socketio") else None
        if socketio:
            socketio.emit("alert_acknowledged", alert_dict)

        return jsonify({"alert": alert_dict, "status": "acknowledged"}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to acknowledge alert: {e}", "AlertAPI")
        return jsonify({"error": "Database error"}), 500


def _parse_created_at(val):
    """Safely converts a datetime object or ISO string to a timezone-aware datetime."""
    if not val:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=IST)
    if isinstance(val, str):
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=IST)
        except Exception:
            try:
                dt = datetime.strptime(val[:19], "%Y-%m-%d %H:%M:%S")
                return dt.replace(tzinfo=IST)
            except Exception:
                return None
    return None


@alert_bp.route("/statistics", methods=["GET"])
def get_alert_statistics():
    """Returns alert counts grouped by severity and acknowledgement status."""
    try:
        with db.connection_context():
            all_alerts = list(SafetyAlert.select())
            
        now = datetime.now(IST)
        total = len(all_alerts)
        unack = sum(1 for a in all_alerts if not a.is_acknowledged)
        critical = sum(1 for a in all_alerts if a.severity == "critical")
        warning = sum(1 for a in all_alerts if a.severity in ("warning", "high", "medium"))
        info = sum(1 for a in all_alerts if a.severity in ("info", "low"))
        
        def is_recent(a):
            dt = _parse_created_at(a.created_at)
            return dt is not None and (now - dt).total_seconds() < 86400

        recent_24h = sum(1 for a in all_alerts if is_recent(a))

        return jsonify({
            "total": total,
            "unacknowledged": unack,
            "critical": critical,
            "warning": warning,
            "info": info,
            "by_severity": {
                "critical": critical,
                "high": sum(1 for a in all_alerts if a.severity == "high"),
                "medium": sum(1 for a in all_alerts if a.severity in ("medium", "warning")),
                "low": sum(1 for a in all_alerts if a.severity == "low"),
                "info": info,
            },
            "recent_24h": recent_24h,
            "status": "success",
        }), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve alert statistics: {e}", "AlertAPI")
        return jsonify({"error": "Database error"}), 500


@alert_bp.route("/settings", methods=["GET"])
def get_alert_settings():
    """Returns persistent safety alert thresholds and notification settings."""
    default_settings = {
        "vibration_impact_threshold_g": Config.VIBRATION_IMPACT_THRESHOLD_G,
        "max_speed_threshold_mps": Config.MAX_SPEED_THRESHOLD_MPS,
        "temp_min_celsius": Config.TEMP_MIN_CELSIUS,
        "temp_max_celsius": Config.TEMP_MAX_CELSIUS,
        "humidity_min_percent": Config.HUMIDITY_MIN_PERCENT,
        "humidity_max_percent": Config.HUMIDITY_MAX_PERCENT,
        "low_stock_threshold": 10,
        "confidence_threshold": 0.75,
        "enabled_alerts": {
            "inventory_detected": True,
            "inventory_mismatch": True,
            "forklift_entry": True,
            "forklift_exit": True,
            "forklift_in_zone": True,
            "low_inventory": True,
            "out_of_stock": True,
            "item_added": True,
            "high_detection_confidence": True,
            "low_detection_confidence": True,
        },
        "notification_channels": {
            "in_app": True,
            "email": True,
            "sms": False,
            "whatsapp": True,
        },
        "notification_recipients": {
            "email": [],
            "sms": [],
        },
    }
    try:
        with db.connection_context():
            settings = SystemSetting.get_setting("safety_alert_settings", default_settings)
            # Ensure all keys from default_settings exist
            for k, v in default_settings.items():
                if k not in settings:
                    settings[k] = v
        res = dict(settings)
        res["settings"] = settings
        res["status"] = "success"
        return jsonify(res), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve alert settings: {e}", "AlertAPI")
        res = dict(default_settings)
        res["settings"] = default_settings
        return jsonify(res), 200


@alert_bp.route("/settings", methods=["POST", "PUT"])
def update_alert_settings():
    """Updates persistent safety alert thresholds."""
    data = request.get_json(silent=True) or {}
    try:
        with db.connection_context():
            current = SystemSetting.get_setting("safety_alert_settings", {})
            current.update(data)
            SystemSetting.set_setting("safety_alert_settings", current)
        log_event("INFO", f"Updated safety alert settings: {data}", "AlertAPI")
        res = dict(current)
        res["status"] = "updated"
        res["settings"] = current
        return jsonify(res), 200
    except Exception as e:
        log_event("ERROR", f"Failed to update alert settings: {e}", "AlertAPI")
        return jsonify({"error": "Database error"}), 500

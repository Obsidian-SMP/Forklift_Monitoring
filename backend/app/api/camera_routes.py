# ==============================================================================
# File: app/api/camera_routes.py
# Description: Camera Video Relay & Snapshot Streaming Endpoints.
# Purpose: Serves low-latency MJPEG video streams and raw/annotated JPEG frames
#          directly to browser dashboards from the in-memory camera relay buffer.
#          Decouples the ESP32-CAM hardware from multiple browser viewers.
# ==============================================================================

import time
from flask import Blueprint, Response, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.models.forklift import Forklift
from app.services.camera_stream import camera_relay
from app.vision.yolo_worker import vision_detector

camera_bp = Blueprint("camera", __name__, url_prefix="/api/camera")

_last_frame_log_time = 0.0
_frame_packet_count = 0


@camera_bp.route("/stream", methods=["GET"])
def live_mjpeg_stream():
    """
    Streams live MJPEG video to web browsers.
    Query params:
      - fps: Frame rate limit (default 10.0, min 1.0, max 30.0)
      - annotate: Whether to show YOLO bounding boxes and ROI (default true)
    """
    fps = min(max(float(request.args.get("fps", 10.0)), 1.0), 30.0)
    annotate = request.args.get("annotate", "true").lower() in ("true", "1", "yes")

    return Response(
        camera_relay.generate_mjpeg_stream(fps=fps, annotate=annotate),
        mimetype="multipart/x-mixed-replace; boundary=warehouse_frame_boundary",
    )


@camera_bp.route("/snapshot", methods=["GET"])
def get_snapshot():
    """Returns the latest single JPEG frame from the camera buffer."""
    annotate = request.args.get("annotate", "true").lower() in ("true", "1", "yes")
    frame_bytes = (
        camera_relay.get_latest_annotated_frame() if annotate else camera_relay.get_latest_frame()
    )
    if not frame_bytes:
        frame_bytes = camera_relay.get_latest_frame()

    if not frame_bytes:
        frame_bytes = camera_relay._generate_standby_frame()

    return Response(frame_bytes, mimetype="image/jpeg")


@camera_bp.route("/frame", methods=["POST"])
def ingest_pushed_frame():
    """
    Alternative ingestion endpoint if ESP32-CAM is configured to push
    frames via HTTP POST instead of laptop pulling via GET.
    Accepts raw binary JPEG or multipart/form-data.
    """
    if "image" in request.files:
        file = request.files["image"]
        frame_bytes = file.read()
    else:
        frame_bytes = request.get_data()

    if not frame_bytes:
        return jsonify({"error": "Empty frame data"}), 400

    camera_relay.update_frame(frame_bytes)

    global _last_frame_log_time, _frame_packet_count
    _frame_packet_count += 1
    now = time.time()
    if now - _last_frame_log_time >= 2.0 or _frame_packet_count == 1:
        _last_frame_log_time = now
        log_event(
            "INFO",
            f"ESP32-CAM frame pushed ({len(frame_bytes)} bytes, frame #{_frame_packet_count})",
            "CAMERA",
            data={"size_bytes": len(frame_bytes), "frame_num": _frame_packet_count},
        )

    return jsonify({"status": "received", "size_bytes": len(frame_bytes)}), 200


@camera_bp.route("/register", methods=["POST", "GET"])
def register_esp32_ip():
    """
    Auto-registration endpoint hit by ESP32-CAM upon boot/Wi-Fi connection.
    Automatically connects laptop background pull consumer to ESP32 stream.
    """
    data = request.get_json(silent=True) or {}
    esp_ip = (
        data.get("ip")
        or request.args.get("ip")
        or request.headers.get("X-Forwarded-For", request.remote_addr)
    )

    if esp_ip:
        if "," in esp_ip:
            esp_ip = esp_ip.split(",")[0].strip()

        stream_url = f"http://{esp_ip}"
        camera_relay.set_stream_url(stream_url)
        camera_relay.start_consumer()
        log_event(
            "INFO",
            f"ESP32-CAM registered at http://{esp_ip} - Stream consumer active",
            "CAMERA",
            data={"ip": esp_ip, "stream_url": stream_url},
        )
        return jsonify({"status": "registered", "stream_url": stream_url}), 200

    return jsonify({"error": "Unable to determine ESP32 IP address"}), 400


@camera_bp.route("/status", methods=["GET"])
def get_camera_status():
    """Returns real-time diagnostics of the camera relay and vision pipeline."""
    now = time.time()
    last_frame_ago = (
        round(now - camera_relay._last_frame_time, 1)
        if camera_relay._last_frame_time > 0
        else None
    )

    raw_detections = camera_relay.get_latest_detections()
    clean_detections = []
    for d in raw_detections:
        try:
            clean_detections.append(
                {
                    "class_name": str(d.get("class_name", "")),
                    "confidence": float(d.get("confidence", 0.0)),
                    "bbox": [int(x) for x in d.get("bbox", [])],
                    "center": [int(c) for c in d.get("center", [0, 0])],
                    "is_in_fork_roi": bool(d.get("is_in_fork_roi", False)),
                }
            )
        except Exception:
            pass

    return jsonify(
        {
            "online": bool(camera_relay.is_camera_online()),
            "stream_url": str(camera_relay._stream_url),
            "last_frame_seconds_ago": last_frame_ago,
            "model_name": str(vision_detector.model_name),
            "classes": [str(c) for c in vision_detector.classes],
            "latest_detections": clean_detections,
        }
    ), 200


# ==============================================================================
# Legacy Forklift-Specific Camera Aliases
# ==============================================================================

@camera_bp.route("/forklifts", methods=["GET"])
def list_camera_forklifts():
    """List all registered forklifts with camera status (legacy contract)."""
    is_online = camera_relay.is_camera_online()
    ip = camera_relay._stream_url.replace("http://", "").split("/")[0] if camera_relay._stream_url else None
    
    known_ids = set()
    items = []
    try:
        with db.connection_context():
            db_forklifts = list(Forklift.select())
            for f in db_forklifts:
                fid = str(f.forklift_id)
                known_ids.add(fid)
                items.append({
                    "id": fid,
                    "ip": ip,
                    "status": "online" if is_online else "offline",
                    "stream_url": f"/api/camera/{fid}/stream" if ip else "/api/camera/stream",
                })
    except Exception:
        pass

    # Ensure frontend default IDs are present for backward compatibility
    for fallback_id in ["forklift_1", "forklift-001"]:
        if fallback_id not in known_ids:
            items.append({
                "id": fallback_id,
                "ip": ip,
                "status": "online" if is_online else "offline",
                "stream_url": f"/api/camera/{fallback_id}/stream" if ip else "/api/camera/stream",
            })
            known_ids.add(fallback_id)

    return jsonify({"forklifts": items}), 200


@camera_bp.route("/<forklift_id>/status", methods=["GET"])
def get_forklift_camera_status(forklift_id):
    """Camera status for a specific forklift."""
    is_online = camera_relay.is_camera_online()
    now = time.time()
    last_frame_ago = (
        round(now - camera_relay._last_frame_time, 1)
        if camera_relay._last_frame_time > 0
        else None
    )
    return jsonify({
        "status": "online" if is_online else "offline",
        "forklift_id": forklift_id,
        "camera": {
            "online": is_online,
            "stream_url": str(camera_relay._stream_url),
            "last_frame_seconds_ago": last_frame_ago,
        },
        "timestamp": time.time(),
    }), 200


@camera_bp.route("/<forklift_id>/stream", methods=["GET"])
def forklift_live_stream(forklift_id):
    """Live stream proxy for a specific forklift."""
    fps = min(max(float(request.args.get("fps", 10.0)), 1.0), 30.0)
    annotate = request.args.get("annotate", "true").lower() in ("true", "1", "yes")
    return Response(
        camera_relay.generate_mjpeg_stream(fps=fps, annotate=annotate),
        mimetype="multipart/x-mixed-replace; boundary=warehouse_frame_boundary",
    )


@camera_bp.route("/<forklift_id>/latest", methods=["GET"])
@camera_bp.route("/<forklift_id>/frame", methods=["GET"])
def get_forklift_snapshot(forklift_id):
    """Latest image snapshot for a specific forklift."""
    annotate = request.args.get("annotate", "true").lower() in ("true", "1", "yes")
    frame_bytes = (
        camera_relay.get_latest_annotated_frame() if annotate else camera_relay.get_latest_frame()
    )
    if not frame_bytes:
        frame_bytes = camera_relay.get_latest_frame()
    if not frame_bytes:
        frame_bytes = camera_relay._generate_standby_frame()
    return Response(frame_bytes, mimetype="image/jpeg")


@camera_bp.route("/<forklift_id>/register", methods=["POST"])
def register_forklift_camera(forklift_id):
    """Register camera for a specific forklift."""
    data = request.get_json(silent=True) or {}
    esp_ip = data.get("ip") or request.args.get("ip")
    if esp_ip:
        stream_url = f"http://{esp_ip}"
        camera_relay.set_stream_url(stream_url)
        camera_relay.start_consumer()
        return jsonify({"status": "registered", "forklift_id": forklift_id, "stream_url": stream_url}), 200
    return jsonify({"error": "ip is required"}), 400


@camera_bp.route("/<forklift_id>/unregister", methods=["POST"])
def unregister_forklift_camera(forklift_id):
    """Unregister camera for a specific forklift."""
    camera_relay.stop_consumer()
    return jsonify({"status": "unregistered", "forklift_id": forklift_id}), 200


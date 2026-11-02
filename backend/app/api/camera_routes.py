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

        stream_url = f"http://{esp_ip}:80/"
        camera_relay.set_stream_url(stream_url)
        camera_relay.start_consumer()
        log_event(
            "INFO",
            f"ESP32-CAM auto-registered at http://{esp_ip}:80/ - Stream consumer started",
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

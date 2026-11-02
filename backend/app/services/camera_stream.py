# ==============================================================================
# File: app/services/camera_stream.py
# Description: High-Performance In-Memory Camera Frame Relay & Stream Consumer.
# Purpose: Manages live MJPEG stream ingestion from the ESP32-CAM into laptop
#          RAM. Feeds the YOLOv8 vision pipeline and relays live video to multiple
#          browser viewers with zero lag and zero ESP32 socket starvation.
# ==============================================================================

import time
import threading
from datetime import datetime
from typing import Optional, Generator, List, Dict, Any
import requests
import cv2
import numpy as np

from app.core.config import Config
from app.core.logger import log_event


class CameraStreamRelay:
    """
    Manages non-blocking video ingestion and distribution.
    Maintains the newest raw and annotated JPEG in RAM so the ESP32-CAM only ever serves ONE client.
    """

    def __init__(self):
        self._latest_jpeg: Optional[bytes] = None
        self._latest_annotated_jpeg: Optional[bytes] = None
        self._latest_detections: List[Dict[str, Any]] = []
        self._last_frame_time: float = 0.0
        self._standby_cache: Optional[bytes] = None
        self._last_standby_time: float = 0.0
        self._lock = threading.Lock()

        self.running = False
        self._consumer_thread: Optional[threading.Thread] = None
        self._stream_url: str = Config.ESP32_STREAM_URL

    def set_stream_url(self, url: str):
        """Updates target camera URL (e.g. when auto-discovered via HTTP)."""
        clean_url = url.strip()
        if not clean_url.endswith("/"):
            clean_url += "/"
        if self._stream_url != clean_url:
            self._stream_url = clean_url
            log_event("INFO", f"ESP32-CAM stream URL set to: {self._stream_url}", "CAMERA")
            if self.running:
                self.stop_consumer()
                self.start_consumer()


    def update_frame(self, jpeg_bytes: bytes):
        """Receives and buffers a JPEG frame pushed from ESP32-CAM or consumer thread."""
        with self._lock:
            self._latest_jpeg = jpeg_bytes
            self._last_frame_time = time.time()

    def update_annotated_frame(self, jpeg_bytes: bytes, detections: list):
        """Buffers JPEG frame annotated with YOLO bounding boxes and ROI."""
        with self._lock:
            self._latest_annotated_jpeg = jpeg_bytes
            self._latest_detections = detections

    def get_latest_frame(self) -> Optional[bytes]:
        """Returns the freshest in-memory raw JPEG frame."""
        with self._lock:
            return self._latest_jpeg

    def get_latest_annotated_frame(self) -> Optional[bytes]:
        """Returns the freshest in-memory YOLO-annotated JPEG frame."""
        with self._lock:
            return self._latest_annotated_jpeg

    def get_latest_detections(self) -> List[Dict[str, Any]]:
        """Returns the latest detection list from YOLOv8."""
        with self._lock:
            return list(self._latest_detections)

    def is_camera_online(self, max_timeout: float = 4.0) -> bool:
        """Checks if frames have been received within the timeout window."""
        with self._lock:
            if self._latest_jpeg is None:
                return False
            return (time.time() - self._last_frame_time) <= max_timeout

    def start_consumer(self):
        """Starts background stream puller if Pattern B (pull stream) is enabled."""
        if self.running:
            return
        self.running = True
        self._consumer_thread = threading.Thread(target=self._pull_mjpeg_loop, daemon=True)
        self._consumer_thread.start()
        log_event("INFO", "CAMERA", "Background camera stream consumer thread started")

    def stop_consumer(self):
        """Stops background puller."""
        self.running = False
        if self._consumer_thread:
            self._consumer_thread.join(timeout=1.5)
        log_event("INFO", "CAMERA", "Camera stream consumer stopped")

    def _pull_mjpeg_loop(self):
        """
        Continuously reads multipart MJPEG stream from ESP32-CAM port 80.
        Includes robust JPEG boundary parsing and seamless fallback to /capture snapshots.
        """
        last_log_time = 0.0

        while self.running:
            url = self._stream_url
            try:
                # 1. Attempt persistent MJPEG stream connection
                now = time.time()
                if now - last_log_time >= 15.0:
                    log_event("INFO", f"Connecting to ESP32 stream: {url}", "CAMERA")
                    last_log_time = now

                with requests.get(url, stream=True, timeout=(3.0, 5.0)) as response:
                    if response.status_code == 200:
                        bytes_buffer = b""
                        for chunk in response.iter_content(chunk_size=4096):
                            if not self.running:
                                break
                            bytes_buffer += chunk

                            # Search for JPEG Start of Image (SOI) marker: \xff\xd8
                            start = bytes_buffer.find(b"\xff\xd8")
                            if start != -1:
                                # Trim any leading boundary text or previous frame fragments
                                bytes_buffer = bytes_buffer[start:]
                                # Search for JPEG End of Image (EOI) marker: \xff\xd9
                                end = bytes_buffer.find(b"\xff\xd9")
                                if end != -1:
                                    jpeg_data = bytes_buffer[: end + 2]
                                    bytes_buffer = bytes_buffer[end + 2 :]
                                    self.update_frame(jpeg_data)
                            elif len(bytes_buffer) > 200_000:
                                # Discard buffer if no JPEG SOI marker found after 200KB
                                bytes_buffer = b""
                        continue

            except Exception as exc:
                now = time.time()
                if now - last_log_time >= 15.0:
                    log_event("WARNING", f"MJPEG stream dropped ({exc}). Attempting snapshot fallback...", "CAMERA")
                    last_log_time = now

            # 2. Fallback: Rapid snapshot polling (/capture) if persistent stream drops
            base_url = url.rstrip("/")
            capture_url = f"{base_url}/capture"
            for _ in range(5):
                if not self.running:
                    break
                try:
                    cap_res = requests.get(capture_url, timeout=2.0)
                    if cap_res.status_code == 200 and len(cap_res.content) > 1000:
                        self.update_frame(cap_res.content)
                        time.sleep(0.1)  # ~10 FPS snapshot polling
                except Exception:
                    time.sleep(0.5)
                    break

            time.sleep(1.0)


    def _generate_standby_frame(self) -> bytes:
        """Generates an informative dark standby screen when no live camera is connected."""
        now = time.time()
        if self._standby_cache and (now - self._last_standby_time) < 0.5:
            return self._standby_cache

        img = np.zeros((480, 640, 3), dtype=np.uint8)
        img[:] = (20, 24, 34)  # Slate dark background

        # Subtle grid
        for x in range(0, 640, 40):
            cv2.line(img, (x, 0), (x, 480), (28, 34, 48), 1)
        for y in range(0, 480, 40):
            cv2.line(img, (0, y), (640, y), (28, 34, 48), 1)

        # Border
        cv2.rectangle(img, (16, 16), (624, 464), (55, 65, 81), 2)

        # Content
        cv2.putText(img, "WAREHOUSE IOT VISION RELAY", (36, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (147, 197, 253), 2)
        cv2.putText(img, "ESP32-CAM: STANDBY", (36, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (244, 63, 94), 2)
        cv2.putText(img, "Awaiting camera connection or pushed frames...", (36, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (209, 213, 219), 1)
        
        cv2.putText(img, f"Stream Target: {self._stream_url}", (36, 270), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (156, 163, 175), 1)
        cv2.putText(img, "Push Endpoint: POST http://<laptop_ip>:5000/api/camera/frame", (36, 305), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (107, 114, 128), 1)

        now_str = datetime.now().strftime("%H:%M:%S")
        cv2.putText(img, f"STANDBY PULSE - {now_str}", (36, 440), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (100, 116, 139), 1)

        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            self._standby_cache = enc.tobytes()
            self._last_standby_time = now
            return self._standby_cache
        return b""

    def generate_mjpeg_stream(
        self, fps: float = 10.0, annotate: bool = True
    ) -> Generator[bytes, None, None]:
        """
        Serves an MJPEG video stream directly from laptop RAM to any browser client.
        Supports unlimited simultaneous viewers without overloading the ESP32.
        """
        boundary = b"--warehouse_frame_boundary\r\n"
        interval = 1.0 / max(1.0, min(30.0, fps))

        while True:
            if self.is_camera_online(max_timeout=4.0):
                frame = (
                    self.get_latest_annotated_frame() if annotate else self.get_latest_frame()
                )
                if frame is None:
                    frame = self.get_latest_frame()
            else:
                frame = self._generate_standby_frame()

            if frame is not None:
                yield (
                    boundary
                    + b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(frame)}\r\n\r\n".encode()
                    + frame
                    + b"\r\n"
                )

            time.sleep(interval)

    # Backward-compatible alias
    generate_browser_mjpeg = generate_mjpeg_stream


# Global camera stream relay instance
camera_relay = CameraStreamRelay()

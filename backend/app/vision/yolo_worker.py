# ==============================================================================
# File: app/vision/yolo_worker.py
# Description: YOLOv8 Computer Vision Worker with Region of Interest (ROI) Masking.
# Purpose: Detects pallets, boxes, and obstacles from video frames. Implements
#          Paper 3's ROI masking to prevent false detections from background racks.
# ==============================================================================

import os
import sys
import cv2
import functools
import numpy as np
from pathlib import Path
from typing import List, Dict, Any, Optional

# Ensure Anaconda/Miniconda packages (Ultralytics >= 8.3.0 for YOLO11/C3k2) are accessible
# without hardcoding a specific user's path. Override with CONDA_SITE_PACKAGES if needed.
_py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
_conda_candidates = [
    os.getenv("CONDA_SITE_PACKAGES", ""),
    str(Path.home() / "anaconda3" / "Lib" / "site-packages"),
    str(Path.home() / "miniconda3" / "Lib" / "site-packages"),
    str(Path.home() / "anaconda3" / "lib" / _py_ver / "site-packages"),
    str(Path.home() / "miniconda3" / "lib" / _py_ver / "site-packages"),
]
for _candidate in _conda_candidates:
    if _candidate and os.path.exists(_candidate) and _candidate not in sys.path:
        sys.path.insert(0, _candidate)
        break

# Fix PyTorch 2.6+ breaking change (weights_only=True default prevents loading custom models)
try:
    import torch
    if hasattr(torch, "load"):
        _orig_torch_load = torch.load
        torch.load = functools.partial(_orig_torch_load, weights_only=False)
except Exception:
    pass

from app.core.config import Config
from app.core.logger import log_event

# Optional import of Ultralytics
try:
    from ultralytics import YOLO
    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False


class YoloVisionDetector:
    """
    Performs object detection using YOLOv8 with ROI spatial filtering.
    """

    def __init__(self, model_path: Optional[str] = None):
        self.model = None
        self.classes: List[str] = []
        self.model_name = "none"

        target_model = model_path or Config.YOLO_MODEL_PATH
        self._load_model(target_model)

    def _load_model(self, model_path: str):
        if not ULTRALYTICS_AVAILABLE:
            log_event("WARNING", "YOLO", "Ultralytics is not installed. Vision AI disabled.")
            return

        try:
            # Fallback path check: if specified path doesn't exist, check standard locations
            resolved_path = model_path
            if not os.path.exists(resolved_path):
                # Try looking in backend directory or relative
                backend_path = os.path.join(str(Config.BASE_DIR), os.path.basename(model_path))
                if os.path.exists(backend_path):
                    resolved_path = backend_path
                else:
                    resolved_path = "yolov8n.pt"

            log_event("INFO", "YOLO", f"Loading YOLO model: {resolved_path}")
            self.model = YOLO(resolved_path)
            self.model_name = os.path.basename(resolved_path)
            self.classes = list(self.model.names.values())
            log_event("INFO", "YOLO", f"YOLO model loaded with {len(self.classes)} classes: {self.classes}")
        except Exception as exc:
            log_event("WARNING", "YOLO", f"Failed to load primary model {model_path}: {exc}. Trying yolov8n.pt fallback...")
            try:
                fallback_path = "yolov8n.pt"
                self.model = YOLO(fallback_path)
                self.model_name = "yolov8n.pt"
                self.classes = list(self.model.names.values())
                log_event("INFO", "YOLO", f"Fallback yolov8n.pt loaded with {len(self.classes)} classes")
            except Exception as f_exc:
                log_event("ERROR", "YOLO", f"Fallback YOLO model load failed: {f_exc}")
                self.model = None

    def detect(self, image_bgr: np.ndarray) -> List[Dict[str, Any]]:
        """
        Runs object detection and evaluates bounding boxes against the Pallet ROI.
        
        Args:
            image_bgr: OpenCV BGR image matrix
            
        Returns:
            List of detected item dictionaries with bounding box and ROI flag.
        """
        if self.model is None or image_bgr is None:
            return []

        h, w = image_bgr.shape[:2]
        
        # Calculate pixel coordinates of the Region of Interest (Paper 3)
        # ROI_PALLET_MASK = [ymin, xmin, ymax, xmax] as fractions
        roi_ymin, roi_xmin, roi_ymax, roi_xmax = Config.ROI_PALLET_MASK
        roi_px_ymin = int(roi_ymin * h)
        roi_px_xmin = int(roi_xmin * w)
        roi_px_ymax = int(roi_ymax * h)
        roi_px_xmax = int(roi_xmax * w)

        detections = []
        try:
            results = self.model.predict(
                source=image_bgr,
                conf=Config.AI_CONFIDENCE_THRESHOLD,
                iou=Config.AI_IOU_THRESHOLD,
                verbose=False,
                device="cpu",  # Laptop CPU or CUDA if available
            )

            for result in results:
                if not hasattr(result, "boxes") or result.boxes is None:
                    continue

                for box in result.boxes:
                    cls_id = int(box.cls[0].cpu().numpy())
                    conf = float(box.conf[0].cpu().numpy())
                    x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
                    class_name = self.classes[cls_id] if cls_id < len(self.classes) else f"class_{cls_id}"

                    # Calculate center point of detected bounding box
                    center_x = int((x1 + x2) // 2)
                    center_y = int((y1 + y2) // 2)

                    # Evaluate if detection is inside the active fork/load zone (ROI)
                    is_in_roi = bool(
                        roi_px_xmin <= center_x <= roi_px_xmax
                        and roi_px_ymin <= center_y <= roi_px_ymax
                    )

                    detections.append(
                        {
                            "class_name": str(class_name),
                            "confidence": float(round(conf, 2)),
                            "bbox": [int(x1), int(y1), int(x2 - x1), int(y2 - y1)],
                            "center": [int(center_x), int(center_y)],
                            "is_in_fork_roi": is_in_roi,
                        }
                    )

        except Exception as exc:
            log_event("ERROR", "YOLO", f"Inference execution error: {exc}")

        return detections

    @staticmethod
    def draw_annotations(
        image_bgr: np.ndarray,
        detections: List[Dict[str, Any]],
        show_roi: bool = True,
    ) -> np.ndarray:
        """
        Renders bounding boxes and ROI outline on an image copy for visual evidence.
        """
        annotated = image_bgr.copy()
        h, w = annotated.shape[:2]

        # Draw ROI boundary in translucent amber if requested
        if show_roi:
            roi_ymin, roi_xmin, roi_ymax, roi_xmax = Config.ROI_PALLET_MASK
            x1, y1 = int(roi_xmin * w), int(roi_ymin * h)
            x2, y2 = int(roi_xmax * w), int(roi_ymax * h)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (255, 165, 0), 1)
            cv2.putText(
                annotated,
                "FORK ACTIVE ROI",
                (x1 + 6, y1 + 18),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (255, 165, 0),
                1,
            )

        # Draw detected objects
        for det in detections:
            x, y, bw, bh = det["bbox"]
            color = (0, 255, 0) if det.get("is_in_fork_roi", False) else (180, 180, 180)
            class_name = det.get("class_name", "object")
            confidence = det.get("confidence", 0.0)
            cv2.rectangle(annotated, (x, y), (x + bw, y + bh), color, 2)
            label = f"{class_name} {confidence*100:.0f}%"
            cv2.putText(
                annotated,
                label,
                (x, max(15, y - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                color,
                2,
            )

        return annotated


# Global vision detector instance
vision_detector = YoloVisionDetector()

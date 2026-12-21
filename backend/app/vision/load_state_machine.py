# ==============================================================================
# File: app/vision/load_state_machine.py
# Description: M/N-K Sliding Window Forklift Load & Dropoff State Machine (Paper 5).
# Purpose: Completely eliminates duplicate detection storms. Automatically verifies
#          when an item is loaded onto or unloaded from the forklift, updates the
#          inventory ledger with real pickup/dropoff coordinates, and syncs stock.
# ==============================================================================

import os
import cv2
import time
import uuid
import threading
import numpy as np
from collections import deque
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from app.core.config import Config
from app.core.logger import log_event
from app.positioning.engine import positioning_engine
from app.services.camera_stream import camera_relay
from app.vision.yolo_worker import vision_detector
from app.models.forklift import Forklift
from app.models.inventory import InventoryItem, InventoryTransaction, DetectedPallet
from app.models.zone import WarehouseZone

IST = timezone(timedelta(hours=5, minutes=30))


class LoadUnloadStateMachine:
    """
    Implements Zhao et al. (IEEE JIOT 2020) M/N-K Sliding Window State Machine
    fused with Spatial Warehouse Geofence Zones (Paper 4 & 5):
    - INBOUND DOCK: Pickup triggers automated CHECK-IN (+1 warehouse stock, new sequential SKU).
    - STORAGE RACK: Dropoff triggers PUT-AWAY (+1 shelf count, in_stock status).
    - STORAGE RACK: Pickup triggers RETRIEVAL / RELOCATION (transitions existing SKU to in_transit).
    - OUTBOUND DOCK: Dropoff triggers automated CHECK-OUT / DISPATCH (-1 warehouse stock, dispatched).
    - VELOCITY INTERLOCK: Suppresses false loads/unloads while vehicle is driving (> 0.35 m/s).
    """

    def __init__(
        self,
        n_window: int = None,
        m_threshold: int = None,
        k_disappear: int = None,
    ):
        self.N = n_window or Config.LOAD_WINDOW_N
        self.M = m_threshold or Config.LOAD_THRESHOLD_M
        self.K = k_disappear or Config.UNLOAD_WINDOW_K

        # Sliding binary window for recent detections in the fork ROI: deque of 1 (seen) or 0 (miss)
        self.history_window = deque(maxlen=self.N)
        self.consecutive_misses = 0

        # Current forklift load state
        self.is_loaded = False
        self.current_loaded_sku: Optional[str] = None
        self.current_loaded_category: Optional[str] = None
        self.pickup_coords: Optional[Dict[str, float]] = None
        self.pickup_zone_id: Optional[str] = None

        self.socketio_instance: Any = None
        self.lock = threading.Lock()

    def set_socketio(self, socketio):
        """Attaches WebSocket instance for broadcasting load/unload events."""
        self.socketio_instance = socketio

    def _match_zone(self, x: float, y: float) -> Optional[WarehouseZone]:
        """Finds the active warehouse zone containing coordinates (x, y) using ray-casting."""
        try:
            zones = list(WarehouseZone.select().where(WarehouseZone.is_active == True))
            for z in zones:
                if z.contains_point(x, y):
                    return z
        except Exception as e:
            log_event("WARNING", "ZONE_MATCH", f"Error matching zone for ({x}, {y}): {e}")
        return None

    def get_inventory_tallies(self) -> Dict[str, Any]:
        """Calculates real-time active stock, in-transit items, dispatched counts, and zone breakdown."""
        try:
            in_stock_query = list(InventoryItem.select().where(InventoryItem.status == "in_stock"))
            in_transit_query = list(InventoryItem.select().where(InventoryItem.status == "in_transit"))
            dispatched_query = list(InventoryItem.select().where(InventoryItem.status == "dispatched"))

            total_in_stock = sum(it.quantity for it in in_stock_query)
            total_in_transit = sum(it.quantity for it in in_transit_query)
            total_dispatched = len(dispatched_query)

            # By category breakdown
            by_category = {}
            for it in InventoryItem.select():
                cat = it.category or "unknown"
                if cat not in by_category:
                    by_category[cat] = {"in_stock": 0, "in_transit": 0, "dispatched": 0, "total": 0}
                if it.status == "in_stock":
                    by_category[cat]["in_stock"] += it.quantity
                elif it.status == "in_transit":
                    by_category[cat]["in_transit"] += it.quantity
                elif it.status == "dispatched":
                    by_category[cat]["dispatched"] += 1
                by_category[cat]["total"] += it.quantity

            # By zone breakdown
            by_zone = {}
            zones = list(WarehouseZone.select().where(WarehouseZone.is_active == True))
            for z in zones:
                zone_items = [it.to_dict() for it in in_stock_query if it.zone == z.zone_id]
                by_zone[z.zone_id] = {
                    "name": z.name,
                    "type": z.zone_type,
                    "count": sum(i["quantity"] for i in zone_items),
                    "items": zone_items,
                }

            return {
                "total_warehouse_stock": total_in_stock,
                "total_in_transit": total_in_transit,
                "total_dispatched": total_dispatched,
                "by_category": by_category,
                "by_zone": by_zone,
            }
        except Exception as e:
            log_event("ERROR", "TALLY", f"Failed to compute inventory tallies: {e}")
            return {
                "total_warehouse_stock": 0,
                "total_in_transit": 0,
                "total_dispatched": 0,
                "by_category": {},
                "by_zone": {},
            }

    def process_frame_detections(
        self,
        raw_bgr_image: np.ndarray,
        detections: list,
    ):
        """
        Evaluates detected items against the M/N-K sliding window state machine
        with velocity interlocks to prevent false triggers during vehicle motion.
        """
        roi_detections = [d for d in detections if d.get("is_in_fork_roi", False)]

        # Query live vehicle speed from EKF positioning engine
        pos = positioning_engine.get_current_position() or {}
        speed = float(pos.get("speed_mps", pos.get("speed", 0.0)) or 0.0)

        with self.lock:
            if roi_detections:
                primary = roi_detections[0]
                category = primary["class_name"]
                conf = primary["confidence"]

                self.history_window.append(1)
                self.consecutive_misses = 0

                # EVALUATE LOAD TRANSITION
                if not self.is_loaded:
                    seen_count = sum(self.history_window)
                    if seen_count >= self.M and len(self.history_window) >= self.M:
                        # Velocity Interlock: vehicle must be stationary or creeping (< 0.35 m/s)
                        if speed > 0.35:
                            log_event("DEBUG", "STATE_MACHINE", f"Load suppressed: vehicle in motion ({speed:.2f} m/s)")
                        else:
                            self._handle_load_event(category, conf, raw_bgr_image, primary)

            else:
                self.history_window.append(0)
                self.consecutive_misses += 1

                # EVALUATE UNLOAD TRANSITION
                if self.is_loaded:
                    if self.consecutive_misses >= self.K:
                        # Velocity Interlock: vehicle must be stationary (< 0.35 m/s) to drop goods
                        if speed > 0.35:
                            log_event("DEBUG", "STATE_MACHINE", f"Unload suppressed: vehicle in motion ({speed:.2f} m/s)")
                        else:
                            self._handle_unload_event(raw_bgr_image)

    def _handle_load_event(
        self,
        category: str,
        confidence: float,
        image_bgr: np.ndarray,
        detection_info: Dict[str, Any],
    ):
        """Executes load workflow: evaluates pickup zone for Check-In vs Relocation."""
        self.is_loaded = True
        self.consecutive_misses = 0

        pos = positioning_engine.get_current_position() or {}
        pick_x = float(pos.get("x", 0.0) or 0.0)
        pick_y = float(pos.get("y", 0.0) or 0.0)
        self.pickup_coords = {"x": pick_x, "y": pick_y}

        now_dt = datetime.now(IST)

        # Match pickup zone
        pickup_zone = self._match_zone(pick_x, pick_y)
        zone_id = pickup_zone.zone_id if pickup_zone else "general_floor"
        zone_name = pickup_zone.name if pickup_zone else "Warehouse Floor"
        zone_type = pickup_zone.zone_type if pickup_zone else "floor"
        self.pickup_zone_id = zone_id

        # Determine workflow: Check-In vs Retrieval/Relocation
        is_check_in = (zone_type == "loading") or ("inbound" in zone_id.lower()) or ("dock" in zone_id.lower() and "outbound" not in zone_id.lower())
        is_storage = (zone_type == "storage") or ("storage" in zone_id.lower()) or ("rack" in zone_id.lower())

        item = None
        tx_type = "pickup"
        tx_notes = ""

        try:
            if is_check_in:
                # -------------------------------------------------------------
                # WORKFLOW 1: INBOUND CHECK-IN (Brand new goods entering warehouse)
                # -------------------------------------------------------------
                existing_count = InventoryItem.select().where(InventoryItem.category == category).count()
                sku = f"{category.upper()}-{str(existing_count + 1).zfill(3)}"
                tx_type = "check_in"
                tx_notes = f"Check-In: Received at {zone_name} via Vision State Machine"

                os.makedirs(Config.INVENTORY_IMAGES_FOLDER, exist_ok=True)
                img_filename = f"{sku}_checkin_{int(time.time())}.jpg"
                img_path = os.path.join(Config.INVENTORY_IMAGES_FOLDER, img_filename)
                annotated = vision_detector.draw_annotations(image_bgr, [detection_info])
                cv2.imwrite(img_path, annotated)
                img_url = f"/uploads/inventory/{img_filename}"

                item = InventoryItem.create(
                    item_id=sku,
                    item_name=f"{category.replace('_', ' ').title()}",
                    category=category,
                    quantity=1,
                    status="in_transit",
                    zone=zone_id,
                    shelf="Inbound Staging",
                    position_x=pick_x,
                    position_y=pick_y,
                    image_url=img_url,
                    placed_at=now_dt,
                )
                self.current_loaded_sku = sku
                self.current_loaded_category = category

                log_event("INFO", "CHECK_IN", f"CHECK-IN: Registered {sku} ({category}) at {zone_name} ({pick_x:.2f}m, {pick_y:.2f}m)")

            elif is_storage:
                # -------------------------------------------------------------
                # WORKFLOW 2: STORAGE RETRIEVAL (Moving existing stored item)
                # -------------------------------------------------------------
                item = (
                    InventoryItem.select()
                    .where(
                        (InventoryItem.category == category)
                        & (InventoryItem.status == "in_stock")
                        & (InventoryItem.zone == zone_id)
                    )
                    .order_by(InventoryItem.last_updated.desc())
                    .first()
                )

                if item:
                    sku = item.item_id
                    item.status = "in_transit"
                    item.save()
                    tx_type = "pickup"
                    tx_notes = f"Retrieved {sku} from {zone_name} for movement"
                    self.current_loaded_sku = sku
                    self.current_loaded_category = category
                    img_url = item.image_url or f"/uploads/inventory/stored_{sku}.jpg"
                    log_event("INFO", "STORAGE_PICKUP", f"Retrieved stored {sku} from {zone_name} ({pick_x:.2f}m, {pick_y:.2f}m)")
                else:
                    existing_count = InventoryItem.select().where(InventoryItem.category == category).count()
                    sku = f"{category.upper()}-{str(existing_count + 1).zfill(3)}"
                    tx_type = "pickup"
                    tx_notes = f"Picked up uncataloged {sku} in {zone_name}"

                    os.makedirs(Config.INVENTORY_IMAGES_FOLDER, exist_ok=True)
                    img_filename = f"{sku}_pickup_{int(time.time())}.jpg"
                    img_path = os.path.join(Config.INVENTORY_IMAGES_FOLDER, img_filename)
                    annotated = vision_detector.draw_annotations(image_bgr, [detection_info])
                    cv2.imwrite(img_path, annotated)
                    img_url = f"/uploads/inventory/{img_filename}"

                    item = InventoryItem.create(
                        item_id=sku,
                        item_name=f"{category.replace('_', ' ').title()}",
                        category=category,
                        quantity=1,
                        status="in_transit",
                        zone=zone_id,
                        shelf=zone_name,
                        position_x=pick_x,
                        position_y=pick_y,
                        image_url=img_url,
                        placed_at=now_dt,
                    )
                    self.current_loaded_sku = sku
                    self.current_loaded_category = category

            else:
                # -------------------------------------------------------------
                # WORKFLOW 3: GENERAL FLOOR PICKUP
                # -------------------------------------------------------------
                existing_count = InventoryItem.select().where(InventoryItem.category == category).count()
                sku = f"{category.upper()}-{str(existing_count + 1).zfill(3)}"
                tx_type = "pickup"
                tx_notes = f"Picked up {sku} from floor ({pick_x:.2f}m, {pick_y:.2f}m)"

                os.makedirs(Config.INVENTORY_IMAGES_FOLDER, exist_ok=True)
                img_filename = f"{sku}_pickup_{int(time.time())}.jpg"
                img_path = os.path.join(Config.INVENTORY_IMAGES_FOLDER, img_filename)
                annotated = vision_detector.draw_annotations(image_bgr, [detection_info])
                cv2.imwrite(img_path, annotated)
                img_url = f"/uploads/inventory/{img_filename}"

                item = InventoryItem.create(
                    item_id=sku,
                    item_name=f"{category.replace('_', ' ').title()}",
                    category=category,
                    quantity=1,
                    status="in_transit",
                    zone="general_floor",
                    shelf="Warehouse Floor",
                    position_x=pick_x,
                    position_y=pick_y,
                    image_url=img_url,
                    placed_at=now_dt,
                )
                self.current_loaded_sku = sku
                self.current_loaded_category = category

            # Update forklift status to 'carrying'
            fk, _ = Forklift.get_or_create(forklift_id="forklift_1")
            fk.is_carrying = True
            fk.carrying_item_id = self.current_loaded_sku
            fk.status = "carrying"
            fk.save()

            # Record transaction audit
            if item:
                InventoryTransaction.create(
                    transaction_id=str(uuid.uuid4())[:8],
                    item=item,
                    forklift_id="forklift_1",
                    transaction_type=tx_type,
                    quantity=1,
                    from_x=pick_x,
                    from_y=pick_y,
                    to_x=None,
                    to_y=None,
                    image_url=img_url,
                    notes=tx_notes,
                    timestamp=now_dt,
                )

            # Persist DetectedPallet record
            DetectedPallet.create(
                detection_id=str(uuid.uuid4())[:8],
                object_type=category,
                forklift_id="forklift_1",
                forklift_x=pick_x,
                forklift_y=pick_y,
                confidence_score=confidence,
                bounding_box=str(detection_info["bbox"]),
                photo_url=img_url or "/uploads/inventory/placeholder.jpg",
                status="loaded",
                detected_at=now_dt,
            )

            # Broadcast WebSocket event & auto-tallies
            if self.socketio_instance is not None:
                payload = {
                    "sku": self.current_loaded_sku,
                    "category": category,
                    "pickup_coords": self.pickup_coords,
                    "zone": zone_name,
                    "is_check_in": is_check_in,
                    "image_url": img_url,
                }
                self.socketio_instance.emit("inventory_loaded", payload, namespace="/")
                if is_check_in:
                    self.socketio_instance.emit("inventory_check_in", payload, namespace="/")
                # Push updated live stock tallies
                tallies = self.get_inventory_tallies()
                self.socketio_instance.emit("inventory_tally_updated", tallies, namespace="/")

        except Exception as exc:
            log_event("ERROR", "OPERATIONS", f"Failed to record load event: {exc}")

    def _handle_unload_event(self, image_bgr: np.ndarray):
        """Executes unload workflow: evaluates destination zone for Put-Away vs Check-Out."""
        self.is_loaded = False
        sku = self.current_loaded_sku
        from_coords = self.pickup_coords or {"x": 0.0, "y": 0.0}

        pos = positioning_engine.get_current_position() or {}
        drop_x = float(pos.get("x", 0.0) or 0.0)
        drop_y = float(pos.get("y", 0.0) or 0.0)

        # Match dropoff zone
        drop_zone = self._match_zone(drop_x, drop_y)
        zone_id = drop_zone.zone_id if drop_zone else "general_floor"
        zone_name = drop_zone.name if drop_zone else "Warehouse Floor"
        zone_type = drop_zone.zone_type if drop_zone else "floor"

        is_dispatch = (zone_type == "dispatch") or ("outbound" in zone_id.lower()) or ("shipping" in zone_id.lower()) or ("dispatch" in zone_id.lower())
        is_storage = (zone_type == "storage") or ("storage" in zone_id.lower()) or ("rack" in zone_id.lower())

        now_dt = datetime.now(IST)

        try:
            item = None
            if sku:
                item = InventoryItem.get_or_none(InventoryItem.item_id == sku)

            if is_dispatch:
                # -------------------------------------------------------------
                # WORKFLOW 1: OUTBOUND CHECK-OUT / DISPATCH (Goods leaving warehouse)
                # -------------------------------------------------------------
                if item:
                    item.status = "dispatched"
                    item.dispatched_at = now_dt
                    item.position_x = drop_x
                    item.position_y = drop_y
                    item.zone = zone_id
                    item.shelf = zone_name
                    item.quantity = 0  # Deducted from warehouse active stock
                    item.last_updated = now_dt
                    item.save()

                    InventoryTransaction.create(
                        transaction_id=str(uuid.uuid4())[:8],
                        item=item,
                        forklift_id="forklift_1",
                        transaction_type="dispatch",
                        quantity=1,
                        from_x=from_coords.get("x"),
                        from_y=from_coords.get("y"),
                        to_x=drop_x,
                        to_y=drop_y,
                        image_url=item.image_url,
                        notes=f"Check-Out: Dispatched via {zone_name}",
                        timestamp=now_dt,
                    )

                log_event("INFO", "CHECK_OUT", f"CHECK-OUT: Dispatched {sku} via {zone_name} ({drop_x:.2f}m, {drop_y:.2f}m)")

                if self.socketio_instance is not None:
                    self.socketio_instance.emit(
                        "inventory_dispatched",
                        {
                            "sku": sku,
                            "drop_coords": {"x": drop_x, "y": drop_y},
                            "zone": zone_name,
                        },
                        namespace="/",
                    )

            elif is_storage:
                # -------------------------------------------------------------
                # WORKFLOW 2: STORAGE PUT-AWAY (Placed into rack bin / shelf)
                # -------------------------------------------------------------
                if item:
                    item.status = "in_stock"
                    item.position_x = drop_x
                    item.position_y = drop_y
                    item.zone = zone_id
                    item.shelf = zone_name
                    item.quantity = 1
                    item.last_updated = now_dt
                    item.save()

                    InventoryTransaction.create(
                        transaction_id=str(uuid.uuid4())[:8],
                        item=item,
                        forklift_id="forklift_1",
                        transaction_type="dropoff",
                        quantity=1,
                        from_x=from_coords.get("x"),
                        from_y=from_coords.get("y"),
                        to_x=drop_x,
                        to_y=drop_y,
                        image_url=item.image_url,
                        notes=f"Put-Away: Placed into {zone_name} (Shelf {zone_name})",
                        timestamp=now_dt,
                    )

                log_event("INFO", "PUT_AWAY", f"PUT-AWAY: Stored {sku} in {zone_name} ({drop_x:.2f}m, {drop_y:.2f}m)")

                if self.socketio_instance is not None:
                    self.socketio_instance.emit(
                        "inventory_unloaded",
                        {
                            "sku": sku,
                            "drop_coords": {"x": drop_x, "y": drop_y},
                            "zone": zone_name,
                        },
                        namespace="/",
                    )

            else:
                # -------------------------------------------------------------
                # WORKFLOW 3: GENERAL FLOOR DROPOFF
                # -------------------------------------------------------------
                if item:
                    item.status = "in_stock"
                    item.position_x = drop_x
                    item.position_y = drop_y
                    item.zone = "general_floor"
                    item.shelf = "Warehouse Floor"
                    item.quantity = 1
                    item.last_updated = now_dt
                    item.save()

                    InventoryTransaction.create(
                        transaction_id=str(uuid.uuid4())[:8],
                        item=item,
                        forklift_id="forklift_1",
                        transaction_type="dropoff",
                        quantity=1,
                        from_x=from_coords.get("x"),
                        from_y=from_coords.get("y"),
                        to_x=drop_x,
                        to_y=drop_y,
                        image_url=item.image_url,
                        notes=f"Placed on Warehouse Floor at ({drop_x:.2f}m, {drop_y:.2f}m)",
                        timestamp=now_dt,
                    )

                if self.socketio_instance is not None:
                    self.socketio_instance.emit(
                        "inventory_unloaded",
                        {
                            "sku": sku,
                            "drop_coords": {"x": drop_x, "y": drop_y},
                            "zone": "Warehouse Floor",
                        },
                        namespace="/",
                    )

            # Update forklift status to 'idle'
            fk, _ = Forklift.get_or_create(forklift_id="forklift_1")
            fk.is_carrying = False
            fk.carrying_item_id = None
            fk.status = "idle"
            fk.save()

            # Push live stock tallies after unload
            if self.socketio_instance is not None:
                tallies = self.get_inventory_tallies()
                self.socketio_instance.emit("inventory_tally_updated", tallies, namespace="/")

        except Exception as exc:
            log_event("ERROR", "OPERATIONS", f"Failed to record unload event: {exc}")

        # Reset load state
        self.current_loaded_sku = None
        self.current_loaded_category = None
        self.pickup_coords = None
        self.pickup_zone_id = None


# Global state machine instance
load_state_machine = LoadUnloadStateMachine()


class VisionBackgroundWorker:
    """
    Dedicated worker thread running YOLOv8 detection and M/N-K state tracking
    without interfering with live MJPEG video delivery.
    """

    def __init__(self, fps: float = None):
        self.fps = fps or Config.AI_INFERENCE_FPS
        self.interval = 1.0 / max(1.0, self.fps)
        self.running = False
        self.thread: Optional[threading.Thread] = None

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.thread.start()
        log_event("INFO", "VISION_WORKER", f"Vision worker started at {self.fps} FPS")

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.5)
        log_event("INFO", "VISION_WORKER", "Vision worker stopped")

    def _worker_loop(self):
        while self.running:
            start_time = time.time()
            try:
                jpeg_bytes = camera_relay.get_latest_frame()
                if jpeg_bytes is not None:
                    # Decode from memory
                    np_arr = np.frombuffer(jpeg_bytes, np.uint8)
                    frame_bgr = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)

                    if frame_bgr is not None:
                        # 1. Run YOLO detection with ROI masking
                        detections = vision_detector.detect(frame_bgr)

                        # 2. Render visual bounding boxes and ROI for the live annotated stream
                        annotated_bgr = vision_detector.draw_annotations(frame_bgr, detections, show_roi=True)
                        ok, buf = cv2.imencode(".jpg", annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                        if ok:
                            camera_relay.update_annotated_frame(buf.tobytes(), detections)

                        # 3. Broadcast real-time detection metrics to React frontend
                        socketio = getattr(load_state_machine, "socketio_instance", None)
                        if socketio is not None:
                            try:
                                socketio.emit(
                                    "camera_detections",
                                    {
                                        "detections": detections,
                                        "count": len(detections),
                                        "timestamp": time.time(),
                                        "loaded_sku": load_state_machine.current_loaded_sku,
                                        "is_loaded": load_state_machine.is_loaded,
                                    },
                                    namespace="/",
                                )
                            except Exception:
                                pass

                        # 4. Feed into M/N-K Sliding Window State Machine
                        load_state_machine.process_frame_detections(frame_bgr, detections)

            except Exception as exc:
                log_event("ERROR", "VISION_WORKER", f"Worker frame iteration error: {exc}")

            elapsed = time.time() - start_time
            sleep_time = max(0.01, self.interval - elapsed)
            time.sleep(sleep_time)


# Global vision background worker instance
vision_worker = VisionBackgroundWorker()

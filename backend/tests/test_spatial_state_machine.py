# ==============================================================================
# File: backend/tests/test_spatial_state_machine.py
# Description: Automated Test Suite for Pure Vision + Spatial State Machine.
# ==============================================================================

import os
import sys
import unittest
import numpy as np

# Ground sys.path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# Ensure Anaconda site-packages is accessible
_CONDA = r"C:\Users\Sherley\anaconda3\Lib\site-packages"
if os.path.exists(_CONDA) and _CONDA not in sys.path:
    sys.path.insert(0, _CONDA)

from app.core.database import init_db, db
from app.models.zone import WarehouseZone
from app.models.inventory import InventoryItem, InventoryTransaction, DetectedPallet
from app.models.forklift import Forklift
from app.positioning.engine import positioning_engine
from app.vision.load_state_machine import LoadUnloadStateMachine


class TestPureVisionSpatialStateMachine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.test_db_path = os.path.join(backend_dir, "test_spatial_vision.db")
        if os.path.exists(cls.test_db_path):
            try:
                os.remove(cls.test_db_path)
            except Exception:
                pass

        init_db(cls.test_db_path)

        with db.connection_context():
            # Seed 3 Standard Operational Zones
            # 1. Inbound Receiving Dock (x: 0.2-1.8, y: 0.2-1.8)
            z_in = WarehouseZone.create(
                zone_id="zone_inbound_dock",
                name="Inbound Receiving Dock",
                zone_type="loading",
                color="#3b82f6",
                notify_on_entry=False,
                is_active=True,
            )
            z_in.set_points([{"x": 0.2, "y": 0.2}, {"x": 1.8, "y": 0.2}, {"x": 1.8, "y": 1.8}, {"x": 0.2, "y": 1.8}])
            z_in.save()

            # 2. Central Storage Racks (x: 2.2-4.8, y: 1.8-4.8)
            z_store = WarehouseZone.create(
                zone_id="zone_storage_racks",
                name="Central Racking Bay A",
                zone_type="storage",
                color="#10b981",
                notify_on_entry=False,
                is_active=True,
            )
            z_store.set_points([{"x": 2.2, "y": 1.8}, {"x": 4.8, "y": 1.8}, {"x": 4.8, "y": 4.8}, {"x": 2.2, "y": 4.8}])
            z_store.save()

            # 3. Outbound Shipping Dock (x: 0.2-1.8, y: 3.2-4.8)
            z_out = WarehouseZone.create(
                zone_id="zone_outbound_dock",
                name="Outbound Shipping Dock",
                zone_type="dispatch",
                color="#f59e0b",
                notify_on_entry=False,
                is_active=True,
            )
            z_out.set_points([{"x": 0.2, "y": 3.2}, {"x": 1.8, "y": 3.2}, {"x": 1.8, "y": 4.8}, {"x": 0.2, "y": 4.8}])
            z_out.save()

            # Seed default Forklift
            Forklift.create(
                forklift_id="forklift_1",
                name="Warehouse Forklift #1",
                battery_level=100,
                status="idle",
                current_x=1.0,
                current_y=1.0,
            )

    @classmethod
    def tearDownClass(cls):
        try:
            if os.path.exists(cls.test_db_path):
                os.remove(cls.test_db_path)
        except Exception:
            pass

    def setUp(self):
        # Fresh state machine with N=3, M=2, K=2 for fast deterministic testing
        self.sm = LoadUnloadStateMachine(n_window=3, m_threshold=2, k_disappear=2)
        self.dummy_img = np.zeros((480, 640, 3), dtype=np.uint8)
        with db.connection_context():
            InventoryItem.delete().execute()
            InventoryTransaction.delete().execute()
            DetectedPallet.delete().execute()

    def _set_forklift_state(self, x: float, y: float, speed: float = 0.0):
        positioning_engine._current_state = {
            "forklift_id": "forklift_1",
            "x": x,
            "y": y,
            "z": 0.0,
            "vx": 0.0,
            "vy": 0.0,
            "speed_mps": speed,
            "speed": speed,
            "is_moving": speed > 0.05,
            "confidence": 0.95,
            "accuracy_meters": 0.2,
            "status": "idle",
        }

    def test_01_inbound_check_in(self):
        """Pick up an unknown item at Inbound Dock -> triggers automated CHECK-IN."""
        self._set_forklift_state(x=1.0, y=1.0, speed=0.0)

        det = [{
            "class_name": "red_box",
            "confidence": 0.92,
            "bbox": [100, 200, 150, 150],
            "is_in_fork_roi": True,
        }]

        # Frame 1
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertFalse(self.sm.is_loaded)

        # Frame 2 (Threshold M=2 reached)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertTrue(self.sm.is_loaded)
        self.assertIsNotNone(self.sm.current_loaded_sku)
        self.assertTrue(self.sm.current_loaded_sku.startswith("RED_BOX"))

        # Verify Database
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == self.sm.current_loaded_sku)
            self.assertIsNotNone(item)
            self.assertEqual(item.status, "in_transit")
            self.assertEqual(item.category, "red_box")

            # Verify Check-In Transaction
            tx = InventoryTransaction.select().where(
                (InventoryTransaction.item == item) & (InventoryTransaction.transaction_type == "check_in")
            ).first()
            self.assertIsNotNone(tx)
            self.assertIn("Check-In", tx.notes)

    def test_02_storage_put_away(self):
        """Pick up at inbound dock, drive to storage racks and unload -> triggers PUT-AWAY."""
        # Step 1: Pick up at Inbound Dock
        self._set_forklift_state(x=1.0, y=1.0, speed=0.0)
        det = [{
            "class_name": "red_box",
            "confidence": 0.92,
            "bbox": [100, 200, 150, 150],
            "is_in_fork_roi": True,
        }]
        self.sm.process_frame_detections(self.dummy_img, det)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertTrue(self.sm.is_loaded)
        carried_sku = self.sm.current_loaded_sku

        # Step 2: Drive to Central Storage Bay A (x: 3.5, y: 3.5)
        self._set_forklift_state(x=3.5, y=3.5, speed=0.0)

        # Step 3: Unload (2 consecutive misses)
        self.sm.process_frame_detections(self.dummy_img, [])
        self.assertTrue(self.sm.is_loaded)  # Miss 1 of 2
        self.sm.process_frame_detections(self.dummy_img, [])
        self.assertFalse(self.sm.is_loaded) # Miss 2 of 2 -> UNLOAD!

        # Verify Database: item status is in_stock in Central Racking Bay A
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == carried_sku)
            self.assertIsNotNone(item)
            self.assertEqual(item.status, "in_stock")
            self.assertEqual(item.zone, "zone_storage_racks")
            self.assertEqual(item.shelf, "Central Racking Bay A")
            self.assertAlmostEqual(item.position_x, 3.5, places=1)
            self.assertAlmostEqual(item.position_y, 3.5, places=1)

            # Verify Dropoff Transaction
            tx = InventoryTransaction.select().where(
                (InventoryTransaction.item == item) & (InventoryTransaction.transaction_type == "dropoff")
            ).first()
            self.assertIsNotNone(tx)
            self.assertIn("Put-Away", tx.notes)

        # Verify Tallies
        tallies = self.sm.get_inventory_tallies()
        self.assertGreaterEqual(tallies["total_warehouse_stock"], 1)
        self.assertEqual(tallies["total_in_transit"], 0)
        self.assertIn("zone_storage_racks", tallies["by_zone"])
        self.assertGreaterEqual(tallies["by_zone"]["zone_storage_racks"]["count"], 1)

    def test_03_storage_retrieval_no_duplicate_storm(self):
        """Pick up stored item in Storage Rack -> reuses existing SKU instead of creating duplicate."""
        with db.connection_context():
            InventoryItem.create(
                item_id="RED_BOX-001",
                item_name="Red Box 001",
                category="red_box",
                quantity=1,
                status="in_stock",
                zone="zone_storage_racks",
                shelf="Central Racking Bay A",
                position_x=3.5,
                position_y=3.5,
            )
            initial_count = InventoryItem.select().where(InventoryItem.category == "red_box").count()

        # Forklift at storage racks (x: 3.5, y: 3.5)
        self._set_forklift_state(x=3.5, y=3.5, speed=0.0)

        det = [{
            "class_name": "red_box",
            "confidence": 0.94,
            "bbox": [100, 200, 150, 150],
            "is_in_fork_roi": True,
        }]

        # 2 frames to trigger LOAD
        self.sm.process_frame_detections(self.dummy_img, det)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertTrue(self.sm.is_loaded)

        with db.connection_context():
            # Verify total red_box count did NOT increase
            final_count = InventoryItem.select().where(InventoryItem.category == "red_box").count()
            self.assertEqual(final_count, initial_count)

            # Carried SKU is the existing RED_BOX-001
            self.assertEqual(self.sm.current_loaded_sku, "RED_BOX-001")
            item = InventoryItem.get_or_none(InventoryItem.item_id == self.sm.current_loaded_sku)
            self.assertIsNotNone(item)
            self.assertEqual(item.status, "in_transit")

    def test_04_outbound_dispatch(self):
        """Pick up item and drop at Outbound Shipping Dock -> triggers CHECK-OUT / DISPATCH."""
        with db.connection_context():
            InventoryItem.create(
                item_id="RED_BOX-001",
                item_name="Red Box 001",
                category="red_box",
                quantity=1,
                status="in_stock",
                zone="zone_storage_racks",
                shelf="Central Racking Bay A",
                position_x=3.5,
                position_y=3.5,
            )

        # Pick up the red box from storage
        self._set_forklift_state(x=3.5, y=3.5, speed=0.0)
        det = [{
            "class_name": "red_box",
            "confidence": 0.94,
            "bbox": [100, 200, 150, 150],
            "is_in_fork_roi": True,
        }]
        self.sm.process_frame_detections(self.dummy_img, det)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertTrue(self.sm.is_loaded)
        carried_sku = self.sm.current_loaded_sku
        self.assertEqual(carried_sku, "RED_BOX-001")

        # Move to Outbound Shipping Dock (x: 1.0, y: 4.0)
        self._set_forklift_state(x=1.0, y=4.0, speed=0.0)

        # Unload
        self.sm.process_frame_detections(self.dummy_img, [])
        self.sm.process_frame_detections(self.dummy_img, [])
        self.assertFalse(self.sm.is_loaded)

        # Verify Database: item is DISPATCHED, quantity is 0
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == carried_sku)
            self.assertIsNotNone(item)
            self.assertEqual(item.status, "dispatched")
            self.assertEqual(item.quantity, 0)
            self.assertIsNotNone(item.dispatched_at)

            # Verify Dispatch Transaction
            tx = InventoryTransaction.select().where(
                (InventoryTransaction.item == item) & (InventoryTransaction.transaction_type == "dispatch")
            ).first()
            self.assertIsNotNone(tx)
            self.assertIn("Check-Out", tx.notes)

        # Verify Tallies: active stock decremented, dispatched incremented
        tallies = self.sm.get_inventory_tallies()
        self.assertGreaterEqual(tallies["total_dispatched"], 1)

    def test_05_velocity_interlock(self):
        """Moving vehicle (> 0.35 m/s) suppresses false load and false unload."""
        # 1. Test Load Suppression while moving
        self._set_forklift_state(x=1.0, y=1.0, speed=0.85)  # Driving at 0.85 m/s
        det = [{
            "class_name": "blue_box",
            "confidence": 0.95,
            "bbox": [100, 200, 150, 150],
            "is_in_fork_roi": True,
        }]

        # Send multiple detection frames
        for _ in range(5):
            self.sm.process_frame_detections(self.dummy_img, det)

        # Must still be UNLOADED because forklift is moving!
        self.assertFalse(self.sm.is_loaded)

        # 2. Once forklift stops, load triggers
        self._set_forklift_state(x=1.0, y=1.0, speed=0.0)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.sm.process_frame_detections(self.dummy_img, det)
        self.assertTrue(self.sm.is_loaded)

        # 3. Test Unload Suppression while moving
        self._set_forklift_state(x=3.0, y=3.0, speed=0.75)  # Driving fast
        for _ in range(5):
            self.sm.process_frame_detections(self.dummy_img, [])

        # Must still be LOADED because goods cannot drop while driving!
        self.assertTrue(self.sm.is_loaded)


if __name__ == "__main__":
    unittest.main()

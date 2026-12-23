import unittest

from flask import Flask

from app.models import DetectedObject, Inventory, WarehouseEntry, db, init_db
from app.models.database import migrate_legacy_object_types
from app.routes.inventory_routes import get_warehouse_stats
from app.services.alerts_service import AlertsService
from app.utils.object_types import display_object_id, normalize_object_type


class ObjectTypeNormalizationTests(unittest.TestCase):
    def setUp(self):
        init_db(':memory:')

    def tearDown(self):
        db.close()

    def test_normalizes_black_box_names_and_ids_for_display(self):
        self.assertEqual(normalize_object_type('Black Box'), 'bottle')
        self.assertEqual(normalize_object_type('black_box'), 'bottle')
        self.assertEqual(normalize_object_type('red_box'), 'red_box')
        self.assertEqual(display_object_id('black_box-004'), 'bottle-004')

    def test_migration_normalizes_legacy_records_without_changing_ids(self):
        db.create_tables([DetectedObject, WarehouseEntry], safe=True)
        detected = DetectedObject.create(
            object_id='black_box-004',
            object_type='black_box',
        )
        spaced_type_detection = DetectedObject.create(
            object_id='legacy-object-005',
            object_type='Black Box',
        )
        missing_type_detection = DetectedObject.create(
            object_id='black_box-006',
            object_type=None,
        )
        inventory = Inventory.create(
            item_id='black_box-004',
            item_name='Black Box',
            category='Black',
            quantity=1,
            unit='box',
        )

        migrate_legacy_object_types()

        migrated_detection = DetectedObject.get_by_id(detected.id)
        migrated_spaced_type = DetectedObject.get_by_id(spaced_type_detection.id)
        migrated_missing_type = DetectedObject.get_by_id(missing_type_detection.id)
        migrated_inventory = Inventory.get_by_id(inventory.id)
        self.assertEqual(migrated_detection.object_type, 'bottle')
        self.assertEqual(migrated_spaced_type.object_type, 'bottle')
        self.assertEqual(migrated_missing_type.object_type, 'bottle')
        self.assertEqual(migrated_inventory.item_id, 'black_box-004')
        self.assertEqual(migrated_inventory.item_name, 'Bottle')
        self.assertEqual(migrated_inventory.category, 'Bottle')
        self.assertEqual(migrated_inventory.unit, 'bottle')

        detection_alerts = AlertsService.get_detected_object_alerts()
        self.assertTrue(detection_alerts)
        self.assertTrue(all('Black Box' not in alert['message'] for alert in detection_alerts))
        self.assertIn('bottle-004', {alert['source'] for alert in detection_alerts})

        inventory_alert = AlertsService.get_inventory_alerts(
            inventory_items=[migrated_inventory],
        )[0]
        self.assertIn('Bottle', inventory_alert['message'])
        self.assertEqual(inventory_alert['source'], 'bottle-004')
        self.assertEqual(inventory_alert['metadata']['item_id'], 'black_box-004')

    def test_warehouse_stats_include_legacy_records_in_bottle_counts(self):
        db.create_tables([DetectedObject, WarehouseEntry], safe=True)
        DetectedObject.create(
            object_id='black_box-legacy',
            object_type='Black Box',
            status='detected',
        )
        DetectedObject.create(
            object_id='bottle-current',
            object_type='bottle',
            status='detected',
        )

        with Flask(__name__).app_context():
            response, status_code = get_warehouse_stats()

        self.assertEqual(status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload['detection_statistics']['bottles_detected'], 2)
        self.assertEqual(payload['warehouse_statistics']['bottles_in_warehouse'], 2)
        self.assertNotIn('black_boxes_detected', payload['detection_statistics'])


if __name__ == '__main__':
    unittest.main()

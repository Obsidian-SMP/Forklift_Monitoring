import copy
import unittest
from unittest.mock import patch

from app.models import Inventory, init_db
from app.models.database import db
from app.routes import alerts_routes
from app.services.alerts_service import AlertsService


class InventoryAlertNotificationTests(unittest.TestCase):
    def setUp(self):
        init_db(':memory:')
        self.original_settings = copy.deepcopy(alerts_routes.ALERT_SETTINGS)
        alerts_routes.ALERT_SETTINGS.update({
            'low_stock_threshold': 3,
            'warehouse_capacity': 30,
            'notification_channels': {
                'in_app': True,
                'email': True,
                'sms': False,
                'whatsapp': True,
            },
            'notification_recipients': {
                'email': ['operator@example.com'],
                'sms': ['+15551234567'],
            },
        })
        for alert_type in alerts_routes.INVENTORY_NOTIFICATION_TYPES:
            alerts_routes.ALERT_SETTINGS['enabled_alerts'][alert_type] = True
        alerts_routes.ANNOUNCED_ALERTS.clear()
        self.send_notification = patch.object(
            alerts_routes.notification_service,
            'send_alert_notification',
            return_value={
                'all_success': True,
                'success_count': 1,
                'total_count': 1,
            },
        )
        self.send_notification.start()

    def tearDown(self):
        self.send_notification.stop()
        alerts_routes.ALERT_SETTINGS.clear()
        alerts_routes.ALERT_SETTINGS.update(self.original_settings)
        alerts_routes.ANNOUNCED_ALERTS.clear()
        db.close()

    def test_inventory_thresholds_and_warehouse_total_alert(self):
        Inventory.create(item_id='low', item_name='Low stock', quantity=3)
        Inventory.create(item_id='empty', item_name='Empty stock', quantity=0)
        Inventory.create(item_id='normal', item_name='Normal stock', quantity=20)

        alerts = AlertsService.get_inventory_alerts(
            low_stock_threshold=3,
            warehouse_capacity=30,
        )

        self.assertEqual(
            {alert['type'] for alert in alerts},
            {'low_inventory', 'out_of_stock'},
        )

        Inventory.create(item_id='capacity', item_name='Capacity stock', quantity=7)
        alerts = AlertsService.get_inventory_alerts(
            low_stock_threshold=3,
            warehouse_capacity=30,
        )
        full_alert = next(alert for alert in alerts if alert['type'] == 'inventory_full')
        self.assertEqual(full_alert['metadata']['total_quantity'], 30)

    def test_notifications_send_once_per_state_and_reset_when_normal(self):
        item = Inventory.create(item_id='box-1', item_name='Box', quantity=3)

        first = alerts_routes._process_inventory_state_notifications()
        second = alerts_routes._process_inventory_state_notifications()

        self.assertEqual(first['processed'], 2)
        self.assertEqual(second['processed'], 0)
        self.assertEqual(
            {
                call.kwargs['force_channels'][0]
                for call in alerts_routes.notification_service.send_alert_notification.call_args_list
            },
            {'email', 'whatsapp'},
        )

        item.quantity = 4
        item.save()
        alerts_routes._process_inventory_state_notifications()

        item.quantity = 3
        item.save()
        third = alerts_routes._process_inventory_state_notifications()

        self.assertEqual(third['processed'], 2)
        self.assertEqual(
            alerts_routes.notification_service.send_alert_notification.call_count,
            4,
        )


if __name__ == '__main__':
    unittest.main()

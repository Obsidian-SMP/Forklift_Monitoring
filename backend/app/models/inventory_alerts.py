from datetime import datetime

from peewee import CharField, DateTimeField, IntegerField, Model

from .database import db


class InventoryAlertSettings(Model):
    id = IntegerField(primary_key=True, default=1)
    low_stock_threshold = IntegerField(default=3)
    warehouse_capacity = IntegerField(default=30)

    class Meta:
        database = db
        table_name = 'inventory_alert_settings'


class InventoryAlertNotificationState(Model):
    alert_key = CharField(primary_key=True)
    current_state = CharField(default='normal')
    email_attempted_state = CharField(default='normal')
    whatsapp_attempted_state = CharField(default='normal')
    updated_at = DateTimeField(default=datetime.utcnow)

    class Meta:
        database = db
        table_name = 'inventory_alert_notification_states'

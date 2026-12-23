from peewee import SqliteDatabase, fn
import os
from app.utils.object_types import LEGACY_BOTTLE_OBJECT_TYPES

# Global database instance with WAL mode for concurrent writes
db = SqliteDatabase(None, pragmas={
    'journal_mode': 'wal',  # Write-Ahead Logging for concurrent access
    'cache_size': -1024 * 64,  # 64MB cache
    'foreign_keys': 1,
    'ignore_check_constraints': 0,
    'synchronous': 1,  # NORMAL mode (faster than FULL, still safe)
    'busy_timeout': 10000  # 10 second timeout for lock retries
})

def init_db(database_path):
    """Initialize SQLite database"""
    db.init(database_path, pragmas={
        'journal_mode': 'wal',
        'cache_size': -1024 * 64,
        'foreign_keys': 1,
        'ignore_check_constraints': 0,
        'synchronous': 1,
        'busy_timeout': 10000
    })
    
    # Import all models
    from app.models.sensor_data import WarehouseSensor
    from app.models.forklift import Forklift, ForkliftLocation, VibrationData
    from app.models.inventory import Inventory, InventoryTransaction
    from app.models.ble_rssi import WiFiGateway, BLERSSIData, GatewayRSSICalibration
    from app.models.warehouse import WarehouseMap
    from app.models.alert_event import AlertEvent
    from app.models.inventory_alerts import (
        InventoryAlertSettings,
        InventoryAlertNotificationState,
    )
    
    # Create tables if they don't exist
    db.create_tables([
        WarehouseSensor,
        Forklift,
        ForkliftLocation,
        VibrationData,
        Inventory,
        InventoryTransaction,
        WiFiGateway,
        GatewayRSSICalibration,
        BLERSSIData,
        WarehouseMap,
        AlertEvent,
        InventoryAlertSettings,
        InventoryAlertNotificationState,
    ], safe=True)

    migrate_legacy_object_types()
    
    print(f"✓ SQLite database initialized: {database_path}")

def migrate_legacy_object_types():
    """Normalize legacy detection records while keeping their IDs stable."""
    from app.models.inventory import DetectedObject, Inventory

    if db.table_exists(DetectedObject._meta.table_name):
        legacy_object_type = (
            fn.LOWER(DetectedObject.object_type).in_(LEGACY_BOTTLE_OBJECT_TYPES)
            | (
                DetectedObject.object_type.is_null()
                & DetectedObject.object_id.startswith('black_box-')
            )
        )
        DetectedObject.update(object_type='bottle').where(legacy_object_type).execute()

    legacy_inventory_item = (
        Inventory.item_id.startswith('black_box-')
        | fn.LOWER(Inventory.item_name).in_(['black_box', 'black box'])
    )
    Inventory.update(
        item_name='Bottle',
        category='Bottle',
        unit='bottle',
    ).where(legacy_inventory_item).execute()

# ==============================================================================
# File: app/models/gateway.py
# Description: BLE Gateway Configuration & Persistent System Settings Models.
# Purpose: Persists mobile phone gateway 3D anchor coordinates, calibration
#          parameters, and operator settings (notifications, warehouse layout).
# ==============================================================================

import json
from datetime import datetime, timezone, timedelta
from peewee import Model, CharField, FloatField, BooleanField, DateTimeField, TextField
from app.core.database import db, to_iso


IST = timezone(timedelta(hours=5, minutes=30))


class GatewayNode(Model):
    """
    Physical coordinates and calibration values of the Android BLE gateway phones.
    """

    gateway_id = CharField(unique=True, index=True)  # e.g., 'phone_1', 'phone_2'
    name = CharField(default="BLE Gateway")
    location_x = FloatField(default=0.0)
    location_y = FloatField(default=0.0)
    location_z = FloatField(default=2.5)  # Mounting height in meters

    # Per-gateway calibration overrides (falls back to global config if null)
    calibrated_tx_power = FloatField(null=True)
    calibrated_path_loss_n = FloatField(null=True)
    calibrated_noise_sigma = FloatField(null=True, default=2.5)

    is_active = BooleanField(default=True)
    last_seen = DateTimeField(default=lambda: datetime.now(IST))
    created_at = DateTimeField(default=lambda: datetime.now(IST))

    class Meta:
        database = db
        table_name = "gateway_nodes"

    def to_dict(self):
        loc = {
            "x": round(self.location_x, 2),
            "y": round(self.location_y, 2),
            "z": round(self.location_z, 2),
        }
        clean_name = (
            self.name.replace("(Auto-Detected)", "")
            .replace("(auto-detected)", "")
            .strip()
            if self.name
            else "BLE Gateway"
        )
        return {
            "id": self.id,
            "gateway_id": self.gateway_id,
            "name": clean_name,
            "location": loc,
            "position": loc,
            "location_x": round(self.location_x, 2),
            "location_y": round(self.location_y, 2),
            "location_z": round(self.location_z, 2),
            "calibration": {
                "tx_power": self.calibrated_tx_power,
                "path_loss_n": self.calibrated_path_loss_n,
                "noise_sigma": self.calibrated_noise_sigma if self.calibrated_noise_sigma is not None else 2.5,
            },
            "is_active": self.is_active,
            "last_seen": to_iso(self.last_seen),
        }



class SystemSetting(Model):
    """
    Persistent key-value configuration store.
    Eliminates the previous bug where alert settings reset on backend restart.
    """

    key = CharField(unique=True, index=True)
    value_json = TextField(default="{}")
    updated_at = DateTimeField(default=lambda: datetime.now(IST))

    class Meta:
        database = db
        table_name = "system_settings"

    @classmethod
    def get_setting(cls, key: str, default=None):
        """Retrieves a setting by key, parsing JSON safely."""
        record = cls.get_or_none(cls.key == key)
        if not record:
            return default
        try:
            return json.loads(record.value_json)
        except (ValueError, TypeError):
            return default

    @classmethod
    def set_setting(cls, key: str, value):
        """Persists a setting key-value pair as JSON."""
        val_str = json.dumps(value)
        record, created = cls.get_or_create(key=key, defaults={"value_json": val_str})
        if not created:
            record.value_json = val_str
            record.updated_at = datetime.now(IST)
            record.save()

    @classmethod
    def get_room_dimensions(cls) -> dict:
        """Returns dynamic room dimensions {width, length} in meters."""
        from app.core.config import Config
        default_dim = {
            "width": Config.WAREHOUSE_WIDTH_METERS,
            "length": Config.WAREHOUSE_LENGTH_METERS,
        }
        dim = cls.get_setting("room_dimensions", default_dim)
        if not isinstance(dim, dict) or "width" not in dim or "length" not in dim:
            return default_dim
        return {
            "width": float(dim.get("width", Config.WAREHOUSE_WIDTH_METERS)),
            "length": float(dim.get("length", Config.WAREHOUSE_LENGTH_METERS)),
        }

    @classmethod
    def set_room_dimensions(cls, width: float, length: float):
        """Updates persistent dynamic room dimensions."""
        cls.set_setting("room_dimensions", {
            "width": max(1.0, float(width)),
            "length": max(1.0, float(length)),
        })

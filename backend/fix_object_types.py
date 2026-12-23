#!/usr/bin/env python3
"""Fix object_type field for existing detected objects by extracting from object_id"""

from app.models import db, DetectedObject
from app.utils.object_types import (
    BOTTLE_OBJECT_TYPES,
    LEGACY_BOTTLE_OBJECT_TYPES,
    normalize_object_type,
)
from peewee import fn

def fix_object_types():
    """Populate object_type field from object_id for existing records"""
    db.init('warehouse_iot.db')
    db.connect()
    
    try:
        # Get all objects with NULL object_type
        objects = DetectedObject.select().where(DetectedObject.object_type.is_null())
        
        updated_count = 0
        for obj in objects:
            # Extract type from the legacy object ID and normalize its label.
            if obj.object_id and '-' in obj.object_id:
                object_type = normalize_object_type(
                    obj.object_id.rsplit('-', 1)[0]
                )
                obj.object_type = object_type
                obj.save()
                updated_count += 1
                print(f"Updated {obj.object_id} -> type: {object_type}")

        legacy_objects = DetectedObject.select().where(
            fn.LOWER(DetectedObject.object_type).in_(LEGACY_BOTTLE_OBJECT_TYPES)
        )
        for obj in legacy_objects:
            obj.object_type = 'bottle'
            obj.save()
            updated_count += 1
        
        print(f"\n✓ Updated {updated_count} records")
        
        # Show statistics
        print("\nObject type statistics:")
        print(f"  Red boxes: {DetectedObject.select().where(DetectedObject.object_type == 'red_box').count()}")
        print(f"  Blue boxes: {DetectedObject.select().where(DetectedObject.object_type == 'blue_box').count()}")
        print(f"  Bottles: {DetectedObject.select().where(fn.LOWER(DetectedObject.object_type).in_(BOTTLE_OBJECT_TYPES)).count()}")
        print(f"  Other types: {DetectedObject.select().where(~fn.LOWER(DetectedObject.object_type).in_(['red_box', 'blue_box', *BOTTLE_OBJECT_TYPES]) & DetectedObject.object_type.is_null(False)).count()}")
        print(f"  Still NULL: {DetectedObject.select().where(DetectedObject.object_type.is_null()).count()}")
        
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()

if __name__ == '__main__':
    print("Fixing object_type fields for existing detected objects...\n")
    fix_object_types()

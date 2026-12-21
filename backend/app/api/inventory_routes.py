# ==============================================================================
# File: app/api/inventory_routes.py
# Description: Warehouse Inventory Ledger, Detected Objects & Stats Endpoints.
# Purpose: Provides catalog querying, stock status management, transaction
#          audit ledger, and computer vision detected-object endpoints.
# ==============================================================================

import uuid
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify

from app.core.logger import log_event
from app.core.database import db
from app.models.inventory import InventoryItem, InventoryTransaction, DetectedPallet
from app.positioning.engine import positioning_engine
from app.vision.load_state_machine import load_state_machine

IST = timezone(timedelta(hours=5, minutes=30))
inventory_bp = Blueprint("inventory", __name__, url_prefix="/api/inventory")


# ==============================================================================
# Core Inventory Catalog
# ==============================================================================

@inventory_bp.route("", methods=["GET"])
@inventory_bp.route("/", methods=["GET"])
def get_inventory():
    """Returns inventory items with optional filtering by status, category, or search term."""
    status_filter = request.args.get("status")
    category_filter = request.args.get("category")
    search = request.args.get("search", "").strip().lower()

    try:
        with db.connection_context():
            query = InventoryItem.select()
            if status_filter:
                query = query.where(InventoryItem.status == status_filter)
            if category_filter:
                query = query.where(InventoryItem.category == category_filter)

            items = []
            for item in query:
                if search and search not in item.item_id.lower() and search not in item.item_name.lower():
                    continue
                items.append(item.to_dict())

        return jsonify({"inventory": items, "count": len(items)}), 200

    except Exception as e:
        log_event("ERROR", f"Failed to retrieve inventory: {e}", "InventoryAPI")
        return jsonify({"error": "Database error", "inventory": []}), 500


@inventory_bp.route("", methods=["POST"])
@inventory_bp.route("/", methods=["POST"])
def create_inventory_item():
    """Creates a new inventory item in the catalog."""
    data = request.get_json(silent=True) or {}
    item_id = data.get("item_id") or data.get("sku")
    if not item_id:
        return jsonify({"error": "item_id (or sku) is required"}), 400

    item_id = str(item_id).strip()
    item_name = data.get("item_name") or data.get("name", item_id)

    try:
        with db.connection_context():
            existing = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if existing:
                return jsonify({"error": f"Item with ID '{item_id}' already exists"}), 409

            item = InventoryItem.create(
                item_id=item_id,
                item_name=item_name,
                category=data.get("category", "box"),
                quantity=int(data.get("quantity", 1)),
                unit=data.get("unit", "boxes"),
                zone=data.get("zone", data.get("current_zone", "Aisle-1")),
                shelf=data.get("shelf", data.get("current_shelf", "Shelf-A")),
                status=data.get("status", "in_stock"),
                position_x=float(data.get("position_x", 0.0)),
                position_y=float(data.get("position_y", 0.0)),
            )
            item_dict = item.to_dict()

        log_event("INFO", f"Registered new inventory item ID '{item_id}'", "InventoryAPI", data=item_dict)
        return jsonify({"item": item_dict, "status": "created"}), 201

    except Exception as e:
        log_event("ERROR", f"Failed to create inventory item: {e}", "InventoryAPI")
        return jsonify({"error": "Database error"}), 500


@inventory_bp.route("/<item_id>", methods=["GET"])
def get_inventory_item(item_id):
    """Get single inventory item by ID."""
    try:
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if not item:
                return jsonify({"error": "Item not found"}), 404
            return jsonify({"item": item.to_dict()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/<item_id>", methods=["PUT"])
def update_inventory_item(item_id):
    """Update inventory item properties."""
    data = request.get_json(silent=True) or {}
    try:
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if not item:
                return jsonify({"error": "Item not found"}), 404

            if "item_name" in data:
                item.item_name = data["item_name"]
            if "category" in data:
                item.category = data["category"]
            if "quantity" in data:
                item.quantity = int(data["quantity"])
            if "status" in data:
                item.status = data["status"]
            if "zone" in data:
                item.zone = data["zone"]
            if "shelf" in data:
                item.shelf = data["shelf"]
            if "position_x" in data:
                item.position_x = float(data["position_x"])
            if "position_y" in data:
                item.position_y = float(data["position_y"])

            item.last_updated = datetime.now(IST)
            item.save()
            return jsonify({"status": "updated", "item": item.to_dict()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/<item_id>", methods=["DELETE"])
def delete_inventory_item(item_id):
    """Delete an inventory item."""
    try:
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if not item:
                return jsonify({"message": "Item not found"}), 404
            item.delete_instance(recursive=True)
            log_event("INFO", f"Deleted inventory item '{item_id}'", "InventoryAPI")
            return jsonify({"message": "Item deleted successfully"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/<item_id>/dispatch", methods=["POST"])
def dispatch_inventory_item(item_id):
    """Dispatch an inventory item."""
    try:
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if not item:
                return jsonify({"message": "Item not found"}), 404

            item.status = "dispatched"
            item.dispatched_at = datetime.now(IST)
            item.quantity = max(0, item.quantity - 1)
            item.save()

            # Also update linked detected pallet if any
            pallet = DetectedPallet.get_or_none(DetectedPallet.detection_id == item_id)
            if pallet:
                pallet.status = "dispatched"
                pallet.save()

            log_event("INFO", f"Dispatched inventory item '{item_id}'", "InventoryAPI")
            return jsonify({"message": "Item dispatched successfully", "item": item.to_dict()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==============================================================================
# Transactions Ledger
# ==============================================================================

@inventory_bp.route("/transactions", methods=["GET"])
def get_transactions():
    """Returns audit trail of pickup and dropoff transactions."""
    limit = min(int(request.args.get("limit", 50)), 200)
    try:
        with db.connection_context():
            txs = (
                InventoryTransaction.select()
                .order_by(InventoryTransaction.timestamp.desc())
                .limit(limit)
            )
            result = [t.to_dict() for t in txs]
        return jsonify({"transactions": result, "count": len(result)}), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve transactions: {e}", "InventoryAPI")
        return jsonify({"error": "Database error", "transactions": []}), 500


@inventory_bp.route("/transactions", methods=["POST"])
def create_transaction():
    """Create a new transaction record."""
    data = request.get_json(silent=True) or {}
    item_id = data.get("item_id")
    forklift_id = data.get("forklift_id", "forklift_001")
    tx_type = data.get("transaction_type") or data.get("type", "pickup")

    if not item_id:
        return jsonify({"error": "item_id is required"}), 400

    try:
        with db.connection_context():
            item = InventoryItem.get_or_none(InventoryItem.item_id == item_id)
            if not item:
                return jsonify({"error": "Item not found"}), 404

            tx = InventoryTransaction.create(
                transaction_id=f"tx_{uuid.uuid4().hex[:8]}",
                item=item,
                forklift_id=forklift_id,
                transaction_type=tx_type,
                quantity=int(data.get("quantity", 1)),
                from_x=data.get("from_x"),
                from_y=data.get("from_y"),
                to_x=data.get("to_x"),
                to_y=data.get("to_y"),
                notes=data.get("notes"),
            )
            return jsonify({"status": "created", "transaction": tx.to_dict()}), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==============================================================================
# Detected Objects (Computer Vision Pallets)
# ==============================================================================

@inventory_bp.route("/detected-objects", methods=["GET"])
@inventory_bp.route("/detected_pallets", methods=["GET"])
def get_detected_objects():
    """Returns detected objects for vision and inventory sync."""
    status = request.args.get("status")
    forklift_id = request.args.get("forklift_id")
    limit = min(int(request.args.get("limit", 100)), 500)

    try:
        with db.connection_context():
            query = DetectedPallet.select()
            if status:
                query = query.where(DetectedPallet.status == status)
            if forklift_id:
                query = query.where(DetectedPallet.forklift_id == forklift_id)

            pallets = list(
                query.order_by(DetectedPallet.detected_at.desc()).limit(limit)
            )
            result = [p.to_dict() for p in pallets]

        return jsonify({
            "count": len(result),
            "objects": result,
            "detected_pallets": result,
        }), 200
    except Exception as e:
        log_event("ERROR", f"Failed to retrieve detected objects: {e}", "InventoryAPI")
        return jsonify({"error": str(e), "objects": [], "count": 0}), 500


@inventory_bp.route("/detected-objects/<object_id>", methods=["GET"])
def get_detected_object(object_id):
    """Get single detected object by ID."""
    try:
        with db.connection_context():
            pallet = DetectedPallet.get_or_none(DetectedPallet.detection_id == object_id)
            if not pallet:
                return jsonify({"error": "Object not found"}), 404
            return jsonify({"object": pallet.to_dict()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/detected-objects/<object_id>", methods=["PUT"])
def update_detected_object(object_id):
    """Update status of detected object ('placed', 'dispatched', etc.)."""
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")

    try:
        with db.connection_context():
            pallet = DetectedPallet.get_or_none(DetectedPallet.detection_id == object_id)
            if not pallet:
                return jsonify({"error": "Object not found"}), 404

            if new_status:
                pallet.status = new_status
                pallet.save()

            log_event("INFO", f"Updated detected object '{object_id}' status to '{new_status}'", "InventoryAPI")
            return jsonify({"status": "updated", "object": pallet.to_dict()}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/detected-objects/<object_id>", methods=["DELETE"])
def delete_detected_object(object_id):
    """Delete single detected object."""
    try:
        with db.connection_context():
            pallet = DetectedPallet.get_or_none(DetectedPallet.detection_id == object_id)
            if not pallet:
                return jsonify({"message": "Object not found"}), 404
            pallet.delete_instance()
            log_event("INFO", f"Deleted detected object '{object_id}'", "InventoryAPI")
            return jsonify({"message": "Object deleted successfully"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/detected-objects/delete-all", methods=["DELETE"])
def delete_all_detected_objects():
    """Bulk delete all detected objects."""
    try:
        with db.connection_context():
            count = DetectedPallet.delete().execute()
            log_event("WARNING", f"Deleted all {count} detected objects", "InventoryAPI")
            return jsonify({"message": f"Deleted {count} objects"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/test-detect", methods=["POST"])
def test_detect():
    """Simulates a pallet detection for manual UI testing."""
    import random
    data = request.get_json(silent=True) or {}
    color = data.get("object_type", random.choice(["red_box", "blue_box", "black_box"]))
    forklift_id = data.get("forklift_id", "forklift_001")

    # Get current forklift position
    pos = positioning_engine.get_current_position() or {"x": 2.5, "y": 2.5}
    fx = pos.get("x", 2.5)
    fy = pos.get("y", 2.5)

    obj_id = f"{color}_{uuid.uuid4().hex[:6]}"

    try:
        with db.connection_context():
            pallet = DetectedPallet.create(
                detection_id=obj_id,
                object_type=color,
                forklift_id=forklift_id,
                forklift_x=fx,
                forklift_y=fy,
                confidence_score=0.92,
                bounding_box="[100, 100, 200, 200]",
                photo_url="/api/camera/snapshot",
                status="detected",
            )
            pallet_dict = pallet.to_dict()

        log_event("INFO", f"Simulated detection of {color} at ({fx:.2f}, {fy:.2f})", "VisionAPI", data=pallet_dict)
        return jsonify({
            "status": "success",
            "message": f"Detected {color}",
            "is_new": True,
            "object": pallet_dict,
        }), 201
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==============================================================================
# Warehouse & General Statistics
# ==============================================================================

@inventory_bp.route("/tally", methods=["GET"])
def get_inventory_tally():
    """Returns real-time auto-tallied stock numbers by category, status, and zone."""
    try:
        tallies = load_state_machine.get_inventory_tallies()
        return jsonify(tallies), 200
    except Exception as e:
        log_event("ERROR", f"Error in /tally endpoint: {e}", "InventoryAPI")
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/warehouse-stats", methods=["GET"])
def get_warehouse_stats():
    """Returns aggregated inventory statistics by box category and warehouse status."""
    try:
        with db.connection_context():
            total_items = InventoryItem.select().count()
            in_stock_items = InventoryItem.select().where(InventoryItem.status == "in_stock").count()

            total_detected = DetectedPallet.select().count()
            red_detected = DetectedPallet.select().where(DetectedPallet.object_type == "red_box").count()
            blue_detected = DetectedPallet.select().where(DetectedPallet.object_type == "blue_box").count()
            black_detected = DetectedPallet.select().where(DetectedPallet.object_type == "black_box").count()

            warehouse_statuses = ["detected", "placed"]
            red_in_wh = DetectedPallet.select().where(
                (DetectedPallet.object_type == "red_box") & (DetectedPallet.status.in_(warehouse_statuses))
            ).count()
            blue_in_wh = DetectedPallet.select().where(
                (DetectedPallet.object_type == "blue_box") & (DetectedPallet.status.in_(warehouse_statuses))
            ).count()
            black_in_wh = DetectedPallet.select().where(
                (DetectedPallet.object_type == "black_box") & (DetectedPallet.status.in_(warehouse_statuses))
            ).count()

        return jsonify({
            "warehouse_events": {
                "entries": red_detected + blue_detected + black_detected,
                "exits": 0,
                "net_objects": red_in_wh + blue_in_wh + black_in_wh,
            },
            "detection_statistics": {
                "total_detected": total_detected,
                "red_boxes_detected": red_detected,
                "blue_boxes_detected": blue_detected,
                "black_boxes_detected": black_detected,
            },
            "warehouse_statistics": {
                "red_boxes_in_warehouse": red_in_wh,
                "blue_boxes_in_warehouse": blue_in_wh,
                "black_boxes_in_warehouse": black_in_wh,
                "total_in_warehouse": red_in_wh + blue_in_wh + black_in_wh,
            },
            "inventory": {
                "total_items": total_items,
                "in_stock": in_stock_items,
                "mismatches": 0,
            },
        }), 200
    except Exception as e:
        log_event("ERROR", f"Error in warehouse-stats: {e}", "InventoryAPI")
        return jsonify({"error": str(e)}), 500


@inventory_bp.route("/general-statistics", methods=["GET"])
def get_general_statistics():
    """Returns general inventory and detection statistics for charts and summaries."""
    period = request.args.get("period", "day")
    now = datetime.now(IST)

    if period == "day":
        start_time = now - timedelta(days=1)
        period_label = "per day"
    elif period == "month":
        start_time = now - timedelta(days=30)
        period_label = "per month (30 days average)"
    elif period == "year":
        start_time = now - timedelta(days=365)
        period_label = "per year (365 days average)"
    else:
        start_time = now - timedelta(days=1)
        period_label = "per day"

    try:
        with db.connection_context():
            def count_boxes(color, statuses):
                return DetectedPallet.select().where(
                    (DetectedPallet.object_type == color) &
                    (DetectedPallet.status.in_(statuses)) &
                    (DetectedPallet.detected_at >= start_time)
                ).count()

            entering_statuses = ["detected", "placed"]
            red_in = count_boxes("red_box", entering_statuses)
            blue_in = count_boxes("blue_box", entering_statuses)
            black_in = count_boxes("black_box", entering_statuses)
            total_in = red_in + blue_in + black_in

            exiting_statuses = ["dispatched"]
            red_out = count_boxes("red_box", exiting_statuses)
            blue_out = count_boxes("blue_box", exiting_statuses)
            black_out = count_boxes("black_box", exiting_statuses)
            total_out = red_out + blue_out + black_out

            total_items = InventoryItem.select().count()
            total_movement = total_in + total_out

            div = 30 if period == "month" else (365 if period == "year" else 1)

        return jsonify({
            "period": period,
            "period_label": period_label,
            "time_range": {
                "start": start_time.isoformat(),
                "end": now.isoformat(),
            },
            "entering": {
                "red_boxes": red_in,
                "blue_boxes": blue_in,
                "black_boxes": black_in,
                "total": total_in,
            },
            "exiting": {
                "red_boxes": red_out,
                "blue_boxes": blue_out,
                "black_boxes": black_out,
                "total": total_out,
            },
            "statistics": {
                "total_movement": total_movement,
                "entering_percentage": round((total_in / total_movement * 100), 1) if total_movement > 0 else 0,
                "exiting_percentage": round((total_out / total_movement * 100), 1) if total_movement > 0 else 0,
                "avg_entering": round(total_in / div, 2),
                "avg_exiting": round(total_out / div, 2),
                "net_change": total_in - total_out,
            },
            "total_items": total_items,
            "total_detected": total_in + total_out,
        }), 200
    except Exception as e:
        log_event("ERROR", f"Error in general-statistics: {e}", "InventoryAPI")
        return jsonify({"error": str(e)}), 500

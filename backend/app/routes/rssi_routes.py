"""
RSSI Routes for Mobile App Gateway Integration
Handles Bluetooth RSSI data from mobile phones and calculates forklift positions
Enhanced with new positioning engine (WLS + EKF)
"""

from flask import Blueprint, jsonify, request
from datetime import datetime, timedelta
import logging
import math
from app.models import BLERSSIData, GatewayRSSICalibration, WiFiGateway
from app.services.positioning_engine import (
    activate_positioning_client,
    deactivate_positioning_client,
    get_positioning_engine,
)
from app import socketio
from app.gateway_config import GATEWAYS

rssi_bp = Blueprint('rssi', __name__)
logger = logging.getLogger(__name__)


@rssi_bp.route('/gateways/<gateway_id>/calibration', methods=['GET'])
def get_gateway_calibration(gateway_id):
    try:
        gateway = WiFiGateway.get_or_none(WiFiGateway.gateway_id == gateway_id)
        if gateway is None:
            return jsonify({'error': 'Gateway not found'}), 404

        calibration = GatewayRSSICalibration.get_or_none(
            GatewayRSSICalibration.gateway_id == gateway_id
        )
        return jsonify({
            'gateway_id': gateway_id,
            'calibration': calibration.to_dict() if calibration else None
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/gateways/<gateway_id>/calibration', methods=['POST'])
def save_gateway_calibration(gateway_id):
    try:
        gateway = WiFiGateway.get_or_none(WiFiGateway.gateway_id == gateway_id)
        if gateway is None:
            return jsonify({'error': 'Gateway not found'}), 404

        data = request.get_json(silent=True) or {}
        samples = data.get('samples')
        if not isinstance(samples, list) or len(samples) < 3:
            return jsonify({'error': 'Provide at least 3 calibration samples'}), 400

        points = []
        for sample in samples:
            if not isinstance(sample, dict):
                return jsonify({'error': 'Each sample must include distance_m and rssi_dbm'}), 400
            try:
                distance = float(sample.get('distance_m'))
                rssi = float(sample.get('rssi_dbm'))
            except (TypeError, ValueError):
                return jsonify({'error': 'Sample distances and RSSI values must be numeric'}), 400

            if not (0 < distance <= 100) or not (-120 <= rssi <= 0):
                return jsonify({'error': 'Distances must be 0-100m and RSSI must be -120 to 0 dBm'}), 400
            points.append((distance, rssi))

        if len({round(distance, 6) for distance, _ in points}) < 3:
            return jsonify({'error': 'Samples must include at least 3 distinct distances'}), 400

        log_distances = [math.log10(distance) for distance, _ in points]
        mean_log_distance = sum(log_distances) / len(points)
        mean_rssi = sum(rssi for _, rssi in points) / len(points)
        denominator = sum((value - mean_log_distance) ** 2 for value in log_distances)
        if denominator <= 1e-12:
            return jsonify({'error': 'Calibration distances are too similar to fit'}), 400

        slope = sum(
            (log_distance - mean_log_distance) * (rssi - mean_rssi)
            for log_distance, (_, rssi) in zip(log_distances, points)
        ) / denominator
        tx_power = mean_rssi - slope * mean_log_distance
        path_loss_n = -slope / 10.0
        if not (-120 <= tx_power <= 0) or not (0.5 <= path_loss_n <= 6.0):
            return jsonify({
                'error': 'Fitted values are outside expected ranges; check the measured distances and RSSI samples'
            }), 400

        rmse = (
            sum(
                (rssi - (tx_power - 10.0 * path_loss_n * log_distance)) ** 2
                for log_distance, (_, rssi) in zip(log_distances, points)
            ) / len(points)
        ) ** 0.5

        calibration = GatewayRSSICalibration.get_or_none(
            GatewayRSSICalibration.gateway_id == gateway_id
        )
        if calibration is None:
            calibration = GatewayRSSICalibration.create(
                gateway_id=gateway_id,
                tx_power=tx_power,
                path_loss_n=path_loss_n,
                rmse=rmse,
                sample_count=len(points),
                updated_at=datetime.utcnow()
            )
        else:
            calibration.tx_power = tx_power
            calibration.path_loss_n = path_loss_n
            calibration.rmse = rmse
            calibration.sample_count = len(points)
            calibration.updated_at = datetime.utcnow()
            calibration.save()

        engine = get_positioning_engine()
        engine.last_gateway_update = None

        return jsonify({
            'status': 'success',
            'calibration': calibration.to_dict()
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/setup', methods=['GET'])
def setup_gateways():
    """
    Initialize gateways in database from gateway_config.py
    Call this once at startup to create gateway entries
    """
    try:
        created = []
        for gateway_id, gateway_info in GATEWAYS.items():
            gw, is_new = WiFiGateway.get_or_create(
                gateway_id=gateway_id,
                defaults={
                    'name': gateway_info['name'],
                    'location_x': gateway_info['position']['x'],
                    'location_y': gateway_info['position']['y'],
                    'location_z': gateway_info['position']['z'],
                    'is_active': 'true' if gateway_info['is_active'] else 'false'
                }
            )
            created.append(gw.to_dict())
        
        return jsonify({
            'status': 'success',
            'message': f'{len(created)} gateways initialized',
            'gateways': created
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@rssi_bp.route('', methods=['POST'])
def receive_rssi():
    """
    Receive RSSI data from mobile app gateway
    
    Expected JSON:
    {
        "gateway_id": "phone_1",
        "rssi": -65
    }
    
    Optional:
    {
        "gateway_id": "phone_2",
        "rssi": -55,
        "forklift_id": "forklift_001"  # Default if not provided
    }
    """
    gateway_id = None
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'No JSON data provided'}), 400
        
        gateway_id = data.get('gateway_id')
        rssi = data.get('rssi')
        forklift_id = data.get('forklift_id', 'forklift_001')
        
        if not gateway_id or rssi is None:
            return jsonify({'error': 'Missing gateway_id or rssi'}), 400
        
        # Validate RSSI is in reasonable range
        if not isinstance(rssi, int) or rssi > 0 or rssi < -120:
            return jsonify({'error': 'RSSI must be between -120 and 0 dBm'}), 400
        
        # Store RSSI reading with retry logic for concurrent writes
        import time
        max_retries = 3
        retry_delay = 0.1  # 100ms
        
        for attempt in range(max_retries):
            try:
                ble_reading = BLERSSIData.create(
                    gateway_id=gateway_id,
                    forklift_id=forklift_id,
                    rssi=rssi,
                    timestamp=datetime.utcnow()
                )
                # Add to positioning engine for real-time processing
                engine = get_positioning_engine()
                engine.add_rssi_sample(gateway_id, rssi, datetime.utcnow())
                
                logger.debug(
                    "RSSI accepted gateway_id=%s forklift_id=%s rssi_dbm=%d",
                    gateway_id,
                    forklift_id,
                    rssi
                )
                socketio.emit('rssi_update', {
                    'reading': ble_reading.to_dict()
                }, namespace='/')
                break  # Success, exit retry loop
            except Exception as db_error:
                if 'database is locked' in str(db_error) and attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    retry_delay *= 2  # Exponential backoff
                    continue
                else:
                    logger.exception(
                        "RSSI persistence failed gateway_id=%s attempt=%d",
                        gateway_id,
                        attempt + 1
                    )
                    return jsonify({'error': f'Failed to store RSSI: {str(db_error)}'}), 500
        
        # Update gateway last_seen timestamp (don't create duplicates if gateway already exists)
        try:
            # Check if gateway already exists by gateway_id (case-insensitive)
            gateway = WiFiGateway.select().where(
                WiFiGateway.gateway_id.collate('NOCASE') == gateway_id.strip()
            ).first()
            
            if gateway:
                # Gateway exists - only update last_seen and active status (DO NOT change position)
                gateway.last_seen = datetime.utcnow()
                gateway.is_active = 'true'
                gateway.save()
            else:
                # Gateway doesn't exist - create with default position (0,0)
                # This should only happen when Android app connects for the first time
                gateway = WiFiGateway.create(
                    gateway_id=gateway_id.strip(),
                    name=f'Gateway {gateway_id}',
                    location_x=0.0,
                    location_y=0.0,
                    location_z=1.5,
                    is_active='true',
                    last_seen=datetime.utcnow()
                )
                logger.info(
                    "Auto-created gateway gateway_id=%s location=(0,0); configure its surveyed position",
                    gateway_id
                )
        except Exception as gw_error:
            logger.warning(
                "Gateway heartbeat update failed gateway_id=%s error=%s",
                gateway_id,
                gw_error
            )
        
        # Get latest position from positioning engine (non-blocking)
        try:
            engine = get_positioning_engine()
            position = engine.get_latest_position()
        except Exception as pos_error:
            logger.warning("Latest position lookup failed: %s", pos_error)
            position = None
        
        # Return response with optional position data
        return jsonify({
            'status': 'success',
            'message': 'RSSI received and processed',
            'rssi': rssi,
            'gateway_id': gateway_id,
            'forklift_id': forklift_id,
            'position': position if position else None,
            'timestamp': datetime.utcnow().isoformat() + 'Z'
        }), 201
    
    except Exception as e:
        logger.exception("RSSI request failed gateway_id=%s", gateway_id)
        return jsonify({'error': f'Server error: {str(e)}'}), 500


@rssi_bp.route('/gateways', methods=['GET'])
def get_all_gateways():
    """Get all gateway configurations"""
    try:
        gateways = list(WiFiGateway.select())
        return jsonify({
            'count': len(gateways),
            'gateways': [g.to_dict() for g in gateways]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/gateways/<gateway_id>', methods=['GET'])
def get_gateway(gateway_id):
    """Get specific gateway details"""
    try:
        gateway = WiFiGateway.get(WiFiGateway.gateway_id == gateway_id)
        return jsonify(gateway.to_dict()), 200
    except:
        return jsonify({'message': 'Gateway not found'}), 404


@rssi_bp.route('/gateways/<gateway_id>', methods=['PUT'])
def update_gateway(gateway_id):
    """Update gateway configuration"""
    try:
        data = request.get_json()
        gateway = WiFiGateway.get(WiFiGateway.gateway_id == gateway_id)
        
        if 'name' in data:
            gateway.name = data['name']
        if 'location_x' in data:
            gateway.location_x = data['location_x']
        if 'location_y' in data:
            gateway.location_y = data['location_y']
        if 'location_z' in data:
            gateway.location_z = data['location_z']
        if 'is_active' in data:
            gateway.is_active = 'true' if data['is_active'] else 'false'
        
        gateway.save()
        return jsonify(gateway.to_dict()), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@rssi_bp.route('/gateways/<gateway_id>', methods=['DELETE'])
def delete_gateway(gateway_id):
    """Delete a gateway"""
    try:
        gateway = WiFiGateway.get(WiFiGateway.gateway_id == gateway_id)
        gateway_name = gateway.name
        gateway.delete_instance()
        return jsonify({
            'status': 'success',
            'message': f'Gateway "{gateway_name}" deleted successfully'
        }), 200
    except WiFiGateway.DoesNotExist:
        return jsonify({'error': 'Gateway not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@rssi_bp.route('/debug', methods=['GET'])
def debug_info():
    """Debug endpoint to see current system state"""
    try:
        # Get all gateways
        gateways = list(WiFiGateway.select())
        gateway_info = [{
            'gateway_id': g.gateway_id,
            'name': g.name,
            'position': {'x': g.location_x, 'y': g.location_y, 'z': g.location_z},
            'is_active': g.is_active,
            'last_seen': g.last_seen.isoformat() if g.last_seen else None
        } for g in gateways]
        
        # Get recent RSSI data (last 30 seconds)
        cutoff = datetime.utcnow() - timedelta(seconds=30)
        recent_rssi = list(BLERSSIData.select().where(
            BLERSSIData.timestamp >= cutoff
        ).order_by(BLERSSIData.timestamp.desc()))
        
        rssi_info = [{
            'gateway_id': r.gateway_id,
            'forklift_id': r.forklift_id,
            'rssi': r.rssi,
            'timestamp': r.timestamp.isoformat()
        } for r in recent_rssi]
        
        # Get the current in-memory position; travelled-path storage is disabled.
        position_info = get_positioning_engine().get_latest_position()
        
        return jsonify({
            'gateways': gateway_info,
            'recent_rssi_count': len(rssi_info),
            'recent_rssi': rssi_info,
            'latest_position': position_info,
            'system_time': datetime.utcnow().isoformat()
        }), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/history', methods=['GET'])
def get_rssi_history():
    """
    Get RSSI history for a forklift - OPTIMIZED
    
    Query params:
    - forklift_id: (default: forklift_001)
    - hours: (default: 1) - how many hours back
    - limit: (default: 50) - max records (reduced from 100)
    """
    try:
        forklift_id = request.args.get('forklift_id', 'forklift_001')
        hours = int(request.args.get('hours', 1))
        limit = int(request.args.get('limit', 50))  # Reduced default from 100
        
        # Cap limit at 100 to prevent excessive data transfer
        limit = min(limit, 100)
        
        start_time = datetime.utcnow() - timedelta(hours=hours)
        
        # Optimized query - only fetch required fields and order DESC for latest first
        readings = list(BLERSSIData.select(
            BLERSSIData.id,
            BLERSSIData.gateway_id,
            BLERSSIData.forklift_id,
            BLERSSIData.rssi,
            BLERSSIData.timestamp
        ).where(
            (BLERSSIData.forklift_id == forklift_id) &
            (BLERSSIData.timestamp >= start_time)
        ).order_by(BLERSSIData.timestamp.desc()).limit(limit))
        
        return jsonify({
            'forklift_id': forklift_id,
            'count': len(readings),
            'period_hours': hours,
            'readings': [r.to_dict() for r in readings]
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/position/latest', methods=['GET'])
def get_latest_position():
    """
    Get the latest calculated position
    Faster than querying database, uses in-memory cache from positioning engine
    """
    try:
        engine = get_positioning_engine()
        position = engine.get_latest_position()
        
        if position:
            return jsonify({
                'status': 'success',
                'position': position
            }), 200
        else:
            return jsonify({
                'status': 'no_data',
                'message': 'No position calculated yet (waiting for RSSI data)',
                'position': None
            }), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/positioning/session', methods=['POST', 'DELETE'])
def positioning_session():
    """Keep position calculations active only while a tracking page is open."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON object is required'}), 400

    client_id = data.get('client_id')
    if not isinstance(client_id, str) or not client_id.strip() or len(client_id) > 128:
        return jsonify({'error': 'A valid client_id is required'}), 400

    if request.method == 'POST':
        active_clients = activate_positioning_client(client_id)
        return jsonify({
            'status': 'active',
            'active_clients': active_clients
        }), 200

    active_clients = deactivate_positioning_client(client_id)
    return jsonify({
        'status': 'inactive',
        'active_clients': active_clients
    }), 200


@rssi_bp.route('/position/calculate', methods=['POST'])
def calculate_position_now():
    """
    Manually trigger position calculation using the unified PositioningEngine
    
    JSON body (optional):
    {
        "forklift_id": "forklift_001"
    }
    """
    try:
        engine = get_positioning_engine()
        if not engine.running:
            return jsonify({
                'status': 'inactive',
                'message': 'Open RSSI Monitor or Path Tracking to enable positioning'
            }), 409
        position = engine._calculate_position()
        
        if position:
            return jsonify({
                'status': 'success',
                'position': position
            }), 200
        else:
            return jsonify({
                'status': 'insufficient_data',
                'message': 'Not enough active gateway readings for trilateration'
            }), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@rssi_bp.route('/gateways/add', methods=['POST'])
def add_or_update_gateway():
    """
    Add a new gateway or update an existing gateway's position
    
    JSON body:
    {
        "name": "phone_1",              // Required: Gateway name (unique identifier)
        "location_x": 10.5,              // Required: X position in meters
        "location_y": 20.3,              // Required: Y position in meters
        "location_z": 1.2,               // Optional: Z position/height in meters (default: 0)
        "gateway_id": "phone_1"          // Optional: Use name as gateway_id if not provided
    }
    
    Response:
    - If name exists: Updates position and returns updated gateway
    - If name is new: Creates new gateway and returns it
    """
    try:
        data = request.get_json()
        
        # Validate required fields
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        name = data.get('name', '').strip()
        location_x = data.get('location_x')
        location_y = data.get('location_y')
        location_z = data.get('location_z', 0.0)
        
        # Validate inputs
        if not name:
            return jsonify({'error': 'Gateway name is required'}), 400
        if location_x is None or location_y is None:
            return jsonify({'error': 'location_x and location_y are required'}), 400
        
        try:
            location_x = float(location_x)
            location_y = float(location_y)
            location_z = float(location_z)
        except (ValueError, TypeError):
            return jsonify({'error': 'Coordinates must be numeric values'}), 400
        
        # Use name as gateway_id if not provided
        gateway_id = data.get('gateway_id', name).strip()
        name = name.strip()
        
        # Check if gateway with this gateway_id OR name already exists (case-insensitive to prevent duplicates)
        existing = None
        try:
            # First check by gateway_id (case-insensitive)
            existing = WiFiGateway.select().where(
                WiFiGateway.gateway_id.collate('NOCASE') == gateway_id
            ).first()
        except Exception:
            pass
        
        if not existing:
            try:
                # If not found by gateway_id, check by name (case-insensitive)
                existing = WiFiGateway.select().where(
                    WiFiGateway.name.collate('NOCASE') == name
                ).first()
            except Exception:
                pass
        
        if existing:
            # Update existing gateway (found by either gateway_id or name)
            # Keep the original gateway_id casing from database, just update position
            existing.name = name  # Update name to match user input
            existing.location_x = location_x
            existing.location_y = location_y
            existing.location_z = location_z
            existing.is_active = True
            existing.last_seen = datetime.utcnow()
            existing.save()
            
            print(f"✅ Updated gateway '{existing.gateway_id}' → position: ({location_x}, {location_y}, {location_z})")
            
            return jsonify({
                'status': 'updated',
                'message': f'Gateway "{name}" position updated',
                'gateway': existing.to_dict()
            }), 200
        
        # Create new gateway (not found by gateway_id or name)
        new_gateway = WiFiGateway.create(
            gateway_id=gateway_id,
            name=name,
            location_x=location_x,
            location_y=location_y,
            location_z=location_z,
            is_active=True,
            last_seen=datetime.utcnow()
        )
        
        print(f"✅ Created new gateway '{gateway_id}' → position: ({location_x}, {location_y}, {location_z})")
        
        return jsonify({
            'status': 'created',
            'message': f'Gateway "{name}" created successfully',
            'gateway': new_gateway.to_dict()
        }), 201
        
    except Exception as e:
        import traceback
        print(f"❌ Error adding/updating gateway: {e}")
        traceback.print_exc()
        return jsonify({'error': f'Failed to add/update gateway: {str(e)}'}), 500


@rssi_bp.route('/gateways/list', methods=['GET'])
def list_all_gateways():
    """
    Get all gateways with their current status and positions
    """
    try:
        gateways = WiFiGateway.select()
        gateway_list = [gw.to_dict() for gw in gateways]
        
        return jsonify({
            'status': 'success',
            'count': len(gateway_list),
            'gateways': gateway_list
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

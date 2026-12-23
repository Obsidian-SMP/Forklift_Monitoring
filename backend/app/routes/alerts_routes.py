"""
Alerts and Notifications Routes
Real-time alerts from warehouse data
"""

from flask import Blueprint, jsonify, request
from datetime import datetime, timedelta
import json
import threading
from app.services.alerts_service import AlertsService
from app.services.notification_service import notification_service
from app import socketio
from app.models import (
    Inventory,
    DetectedObject,
    WarehouseEntry,
    InventoryTransaction,
    AlertEvent,
    InventoryAlertSettings,
    InventoryAlertNotificationState,
)

alerts_bp = Blueprint('alerts', __name__)

# Store alert settings in memory (in production, use database)
ALERT_SETTINGS = {
    'low_stock_threshold': 3,
    'warehouse_capacity': 30,
    'confidence_threshold': 0.75,
    'enabled_alerts': {
        'inventory_detected': True,
        'inventory_mismatch': True,
        'forklift_entry': True,
        'forklift_exit': True,
        'forklift_in_zone': True,
        'low_inventory': True,
        'out_of_stock': True,
        'inventory_full': True,
        'item_added': True,
        'high_detection_confidence': True,
        'low_detection_confidence': True,
    },
    'notification_channels': {
        'in_app': True,
        'email': True,
        'sms': False,
        'whatsapp': True,
    },
    'notification_recipients': {
        'email': [],
        'sms': []
    }
}

INVENTORY_NOTIFICATION_TYPES = {
    'low_inventory',
    'inventory_full',
    'out_of_stock',
}
INVENTORY_NOTIFICATION_CHANNELS = ('email', 'whatsapp')
INVENTORY_NOTIFICATION_LOCK = threading.Lock()
ANNOUNCED_ALERTS = set()


def load_inventory_alert_settings():
    with INVENTORY_NOTIFICATION_LOCK:
        settings, _ = InventoryAlertSettings.get_or_create(
            id=1,
            defaults={
                'low_stock_threshold': 3,
                'warehouse_capacity': 30,
            },
        )
        ALERT_SETTINGS['low_stock_threshold'] = settings.low_stock_threshold
        ALERT_SETTINGS['warehouse_capacity'] = settings.warehouse_capacity
    return settings


def _inventory_alert_key(alert):
    if alert.get('type') == 'inventory_full':
        return 'warehouse:total'
    item_id = (alert.get('metadata') or {}).get('item_id')
    return f'item:{item_id}' if item_id is not None else None


def _process_inventory_state_notifications():
    """Send only inventory-state alerts, once per state transition and channel."""
    settings = load_inventory_alert_settings()
    items = list(Inventory.select())
    current_states = {
        f'item:{item.item_id}': (
            'out_of_stock' if item.quantity <= 0 else
            'low_inventory' if item.quantity <= settings.low_stock_threshold else
            'normal'
        )
        for item in items
    }

    total_quantity = sum(item.quantity for item in items)
    current_states['warehouse:total'] = (
        'inventory_full'
        if total_quantity >= settings.warehouse_capacity
        else 'normal'
    )

    inventory_alerts = AlertsService.get_inventory_alerts(
        low_stock_threshold=settings.low_stock_threshold,
        warehouse_capacity=settings.warehouse_capacity,
        inventory_items=items,
    )
    alerts_by_key = {
        key: alert
        for alert in inventory_alerts
        if alert.get('type') in INVENTORY_NOTIFICATION_TYPES
        for key in [_inventory_alert_key(alert)]
        if key is not None
    }
    delivery_attempts = []
    now = datetime.utcnow()

    with INVENTORY_NOTIFICATION_LOCK:
        states_by_key = {
            state.alert_key: state
            for state in InventoryAlertNotificationState.select()
        }

        # Clear prior transition markers after a condition returns to normal.
        for key, state in states_by_key.items():
            if current_states.get(key, 'normal') == 'normal':
                state.current_state = 'normal'
                state.email_attempted_state = 'normal'
                state.whatsapp_attempted_state = 'normal'
                state.updated_at = now
                state.save()

        recipients = ALERT_SETTINGS.get('notification_recipients', {})
        channels = ALERT_SETTINGS.get('notification_channels', {})

        for key, alert in alerts_by_key.items():
            if not ALERT_SETTINGS['enabled_alerts'].get(alert['type'], True):
                continue

            state = states_by_key.get(key)
            if state is None:
                state = InventoryAlertNotificationState.create(alert_key=key)
                states_by_key[key] = state

            state.current_state = alert['type']
            for channel in INVENTORY_NOTIFICATION_CHANNELS:
                recipient_key = 'sms' if channel == 'whatsapp' else 'email'
                channel_state = f'{channel}_attempted_state'
                if (
                    not channels.get(channel, False)
                    or not recipients.get(recipient_key)
                    or getattr(state, channel_state) == alert['type']
                ):
                    continue

                # Persist the attempt before sending so concurrent requests and
                # restarts cannot repeatedly deliver the same state.
                setattr(state, channel_state, alert['type'])
                delivery_attempts.append((alert, channel))

            state.updated_at = now
            state.save()

    results = []
    for alert, channel in delivery_attempts:
        try:
            result = notification_service.send_alert_notification(
                alert,
                ALERT_SETTINGS,
                force_channels=[channel],
            )
            results.append({
                'alert_id': alert['id'],
                'type': alert['type'],
                'channel': channel,
                'success': result.get('all_success', False),
                'result': result,
            })
        except Exception as exc:
            print(
                f"Failed to send {channel} {alert['type']} notification "
                f"for {alert['id']}: {exc}"
            )
            results.append({
                'alert_id': alert['id'],
                'type': alert['type'],
                'channel': channel,
                'success': False,
                'error': str(exc),
            })

    return {
        'processed': len(results),
        'results': results,
    }


def process_alert_notifications(alerts, include_inventory_notifications=False):
    """
    Emit in-app alerts and optionally process inventory-state notifications.
    
    Args:
        alerts: List of alert dictionaries
        
    Returns:
        Dict with notification results
    """
    for alert in alerts:
        alert_id = alert.get('id')
        
        if alert_id and alert_id not in ANNOUNCED_ALERTS:
            socketio.emit('alert_received', alert)
            ANNOUNCED_ALERTS.add(alert_id)

    if include_inventory_notifications:
        return _process_inventory_state_notifications()
    return {'processed': 0, 'results': []}


@alerts_bp.route('/zone', methods=['POST'])
def create_zone_alert():
    """Record and notify a map danger-zone entry."""
    try:
        data = request.get_json(silent=True) or {}
        zone_id = str(data.get('zone_id', '')).strip()
        zone_name = str(data.get('zone_name', '')).strip()
        forklift_id = str(data.get('forklift_id', 'forklift_001')).strip()
        position = data.get('position') or {}

        if not zone_id or not zone_name or not forklift_id:
            return jsonify({'error': 'zone_id, zone_name and forklift_id are required'}), 400

        event_timestamp = datetime.utcnow()
        alert_id = (
            f'alert-zone-{forklift_id}-{zone_id}-'
            f'{int(event_timestamp.timestamp())}'
        )

        alert = AlertEvent.create(
            alert_id=alert_id,
            alert_type='forklift_in_zone',
            severity='high',
            message=f'Forklift {forklift_id} entered danger zone: {zone_name}',
            source=forklift_id,
            timestamp=event_timestamp,
            metadata_json=json.dumps({
                'forklift_id': forklift_id,
                'zone_id': zone_id,
                'zone': zone_name,
                'position': position,
            }),
        )
        alert_data = alert.to_alert()
        process_alert_notifications([alert_data])
        return jsonify(alert_data), 201
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500



@alerts_bp.route('/', methods=['GET'], strict_slashes=False)
def get_alerts():
    """Get all real alerts from warehouse data"""
    try:
        load_inventory_alert_settings()
        # Get query parameters
        severity = request.args.get('severity')
        alert_type = request.args.get('type')
        source = request.args.get('source')
        limit = int(request.args.get('limit', 100))
        
        filters = {
            'severity': severity,
            'type': alert_type,
            'source': source,
            'limit': limit,
            'low_stock_threshold': ALERT_SETTINGS['low_stock_threshold'],
            'warehouse_capacity': ALERT_SETTINGS['warehouse_capacity'],
        }
        
        # Get alerts from service with error handling
        try:
            alerts = AlertsService.get_all_alerts(filters)
        except Exception as e:
            print(f"Error getting alerts from service: {e}")
            alerts = []
        
        # Filter by enabled alerts
        alerts = [a for a in alerts if ALERT_SETTINGS['enabled_alerts'].get(a.get('type', ''), True)]
        
        # Inventory notifications run independently of the alert-list filters.
        notification_result = process_alert_notifications(
            alerts,
            include_inventory_notifications=True,
        )
        
        return jsonify({
            'count': len(alerts),
            'alerts': alerts,
            'settings': ALERT_SETTINGS,
            'notifications_sent': notification_result['processed']
        }), 200
    except Exception as e:
        print(f"Error in get_alerts: {str(e)}")
        return jsonify({
            'count': 0,
            'alerts': [],
            'settings': ALERT_SETTINGS,
            'error': str(e)
        }), 200


@alerts_bp.route('/<alert_id>', methods=['GET'])
def get_alert(alert_id):
    """Get specific alert details"""
    try:
        alerts = AlertsService.get_all_alerts({'limit': 1000})
        alert = next((a for a in alerts if a['id'] == alert_id), None)
        
        if alert:
            return jsonify(alert), 200
        return jsonify({'message': 'Alert not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@alerts_bp.route('/statistics', methods=['GET'])
def get_alert_statistics():
    """Get alert statistics and summary"""
    try:
        load_inventory_alert_settings()
        alerts = AlertsService.get_all_alerts({
            'limit': 1000,
            'low_stock_threshold': ALERT_SETTINGS['low_stock_threshold'],
            'warehouse_capacity': ALERT_SETTINGS['warehouse_capacity'],
        })
        
        # Calculate statistics with error handling
        stats = {
            'total': len(alerts),
            'by_severity': {
                'critical': 0,
                'high': 0,
                'medium': 0,
                'low': 0,
                'info': 0,
            },
            'by_type': {},
            'recent_24h': 0
        }
        
        # Count by severity and type
        for alert in alerts:
            severity = alert.get('severity', 'info')
            alert_type = alert.get('type', 'unknown')
            
            # Increment severity count
            if severity in stats['by_severity']:
                stats['by_severity'][severity] += 1
            
            # Increment type count
            if alert_type not in stats['by_type']:
                stats['by_type'][alert_type] = 0
            stats['by_type'][alert_type] += 1
            
            # Count recent 24h alerts
            try:
                timestamp_str = alert.get('timestamp', '')
                if timestamp_str:
                    alert_time = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
                    if alert_time > datetime.utcnow() - timedelta(hours=24):
                        stats['recent_24h'] += 1
            except:
                pass  # Skip timestamp parsing errors
        
        return jsonify(stats), 200
    except Exception as e:
        print(f"Error in get_alert_statistics: {str(e)}")
        # Return default stats even on error
        return jsonify({
            'total': 0,
            'by_severity': {'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'info': 0},
            'by_type': {},
            'recent_24h': 0,
            'error': str(e)
        }), 200



@alerts_bp.route('/settings', methods=['GET'])
def get_alert_settings():
    """Get alert configuration settings"""
    try:
        load_inventory_alert_settings()
        return jsonify(ALERT_SETTINGS), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@alerts_bp.route('/settings', methods=['PUT'])
def update_alert_settings():
    """Update alert configuration settings"""
    try:
        global ALERT_SETTINGS
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({'error': 'Settings must be a JSON object'}), 400

        low_stock_threshold = data.get('low_stock_threshold')
        warehouse_capacity = data.get('warehouse_capacity')
        if low_stock_threshold is not None and (
            isinstance(low_stock_threshold, bool)
            or not isinstance(low_stock_threshold, int)
            or low_stock_threshold < 0
        ):
            return jsonify({'error': 'low_stock_threshold must be a non-negative integer'}), 400
        if warehouse_capacity is not None and (
            isinstance(warehouse_capacity, bool)
            or not isinstance(warehouse_capacity, int)
            or warehouse_capacity < 1
        ):
            return jsonify({'error': 'warehouse_capacity must be a positive integer'}), 400

        persisted_settings = load_inventory_alert_settings()
        
        # Track if recipients were updated
        recipients_updated = False
        old_recipients = ALERT_SETTINGS['notification_recipients'].copy()
        
        # Update allowed fields
        if low_stock_threshold is not None:
            ALERT_SETTINGS['low_stock_threshold'] = low_stock_threshold
            persisted_settings.low_stock_threshold = low_stock_threshold
        
        if warehouse_capacity is not None:
            ALERT_SETTINGS['warehouse_capacity'] = warehouse_capacity
            persisted_settings.warehouse_capacity = warehouse_capacity

        if low_stock_threshold is not None or warehouse_capacity is not None:
            persisted_settings.save()
        
        if 'confidence_threshold' in data:
            ALERT_SETTINGS['confidence_threshold'] = data['confidence_threshold']
        
        if 'enabled_alerts' in data:
            ALERT_SETTINGS['enabled_alerts'].update(data['enabled_alerts'])
        
        if 'notification_channels' in data:
            ALERT_SETTINGS['notification_channels'].update(data['notification_channels'])
        
        if 'notification_recipients' in data:
            ALERT_SETTINGS['notification_recipients'].update(data['notification_recipients'])
            recipients_updated = True
        
        response_data = {
            'message': 'Settings updated',
            'settings': ALERT_SETTINGS
        }
        
        # Send test notifications when recipients are updated
        if recipients_updated:
            test_results = send_test_notifications_for_new_recipients(
                old_recipients,
                ALERT_SETTINGS['notification_recipients']
            )
            response_data['test_notifications'] = test_results
        
        return jsonify(response_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


def send_test_notifications_for_new_recipients(old_recipients: dict, new_recipients: dict) -> dict:
    """
    Send test notifications to newly added recipients
    
    Args:
        old_recipients: Previous recipient list
        new_recipients: Updated recipient list
        
    Returns:
        Dict with test notification results
    """
    results = {}
    
    # Check for new emails
    old_emails = set(old_recipients.get('email', []))
    new_emails = set(new_recipients.get('email', []))
    added_emails = new_emails - old_emails
    
    # Check for new phone numbers
    old_phones = set(old_recipients.get('sms', []))
    new_phones = set(new_recipients.get('sms', []))
    added_phones = new_phones - old_phones
    
    # Send test email to new email addresses
    for email in added_emails:
        subject = "✅ Warehouse Alert System - Email Configured"
        body = (
            "Hello!\n\n"
            "This is a confirmation that your email address has been successfully "
            "added to the warehouse alert notification system.\n\n"
            "You will now receive alert notifications for:\n"
            "- Low inventory alerts\n"
            "- Out of stock alerts\n"
            "- Warehouse inventory full alerts\n\n"
            "If you did not request this, please contact your system administrator.\n\n"
            "Best regards,\n"
            "Warehouse IoT System"
        )
        result = notification_service.send_email(email, subject, body)
        results[f'email_test_{email}'] = result
    
    # Send test WhatsApp to new phone numbers
    for phone in added_phones:
        message = (
            "✅ Warehouse Alert System\n\n"
            "Your phone number has been successfully added to receive alert notifications.\n\n"
            "You will receive alerts for:\n"
            "• Low inventory\n"
            "• Out of stock\n"
            "• Warehouse inventory full\n\n"
            "This is a test message to confirm delivery."
        )
        result = notification_service.send_whatsapp(phone, message)
        results[f'whatsapp_test_{phone}'] = result
    
    return {
        'emails_tested': list(added_emails),
        'phones_tested': list(added_phones),
        'results': results,
        'success_count': sum(1 for r in results.values() if r.get('success', False)),
        'total_count': len(results)
    }


@alerts_bp.route('/settings/alert-type/<alert_type>', methods=['PUT'])
def toggle_alert_type(alert_type):
    """Enable/disable specific alert type"""
    try:
        global ALERT_SETTINGS
        data = request.get_json()
        
        if alert_type in ALERT_SETTINGS['enabled_alerts']:
            ALERT_SETTINGS['enabled_alerts'][alert_type] = data.get('enabled', False)
            return jsonify({
                'message': f'Alert type {alert_type} updated',
                'enabled': ALERT_SETTINGS['enabled_alerts'][alert_type]
            }), 200
        
        return jsonify({'message': 'Alert type not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@alerts_bp.route('/send-notification', methods=['POST'])
def send_notification():
    """Send notification for an alert"""
    try:
        data = request.get_json(silent=True) or {}
        alert = data.get('alert')
        if not isinstance(alert, dict):
            return jsonify({'error': 'Alert data required'}), 400
        if alert.get('type') not in INVENTORY_NOTIFICATION_TYPES:
            return jsonify({'error': 'Only inventory state alerts can be sent externally'}), 400

        channels = data.get('channels') or [
            channel for channel in INVENTORY_NOTIFICATION_CHANNELS
            if ALERT_SETTINGS['notification_channels'].get(channel, False)
        ]
        if not isinstance(channels, list):
            return jsonify({'error': 'channels must be a list'}), 400
        channels = [
            channel for channel in dict.fromkeys(channels)
            if channel in INVENTORY_NOTIFICATION_CHANNELS
        ]
        if not channels:
            return jsonify({'error': 'No email or WhatsApp channels are enabled'}), 400

        notifications = notification_service.send_alert_notification(
            alert,
            ALERT_SETTINGS,
            force_channels=channels,
        )
        
        return jsonify({
            'message': 'Notifications sent',
            'notifications': notifications
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@alerts_bp.route('/inventory-analytics', methods=['GET'])
def get_inventory_analytics():
    """Get inventory statistics and analytics"""
    try:
        load_inventory_alert_settings()
        # Get inventory statistics
        total_items = Inventory.select().count()
        in_stock = Inventory.select().where(Inventory.status == 'in_stock').count()
        in_transit = Inventory.select().where(Inventory.status == 'in_transit').count()
        out_of_stock = Inventory.select().where(Inventory.quantity == 0).count()
        low_stock = Inventory.select().where(
            (Inventory.quantity > 0) & (Inventory.quantity <= ALERT_SETTINGS['low_stock_threshold'])
        ).count()
        
        # Category breakdown
        categories = {}
        for item in Inventory.select():
            category = item.category or 'Uncategorized'
            if category not in categories:
                categories[category] = {'total': 0, 'quantity': 0}
            categories[category]['total'] += 1
            categories[category]['quantity'] += item.quantity
        
        # Status breakdown
        status_breakdown = {
            'in_stock': in_stock,
            'in_transit': in_transit,
            'out_of_stock': out_of_stock
        }
        
        # Supplied vs Remaining
        all_items = list(Inventory.select())
        total_quantity_remaining = sum(item.quantity for item in all_items)
        
        # Get recent transactions to estimate supplied
        total_supplied = 0
        try:
            recent_transactions = list(InventoryTransaction.select().order_by(
                InventoryTransaction.timestamp.desc()
            ).limit(100))
            for trans in recent_transactions:
                if trans.transaction_type in ['dispatch', 'exit']:
                    total_supplied += trans.quantity
        except:
            # If transactions table doesn't exist, estimate from warehouse events
            try:
                exits = WarehouseEntry.select().where(
                    WarehouseEntry.event_type == 'exit'
                )
                for event in exits:
                    total_supplied += event.object_count
            except:
                total_supplied = 0
        
        return jsonify({
            'summary': {
                'total_items': total_items,
                'total_quantity_remaining': total_quantity_remaining,
                'total_supplied': total_supplied,
                'out_of_stock': out_of_stock,
                'low_stock': low_stock
            },
            'status_breakdown': status_breakdown,
            'categories': categories,
            'threshold_settings': {
                'low_stock_threshold': ALERT_SETTINGS['low_stock_threshold'],
                'warehouse_capacity': ALERT_SETTINGS['warehouse_capacity'],
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== NOTIFICATION TEST ENDPOINTS ====================

@alerts_bp.route('/test/sms', methods=['POST'])
def test_sms():
    """Test SMS notification"""
    try:
        data = request.get_json() or {}
        recipients = ALERT_SETTINGS['notification_recipients'].get('sms', [])
        to = data.get('to') or (recipients[0] if recipients else None)
        if not to:
            return jsonify({'error': 'Provide a phone number or add a WhatsApp recipient'}), 400
        message = data.get('message', 'Test SMS from Warehouse IoT System')
        
        result = notification_service.send_sms(to, message)
        
        return jsonify({
            'success': result.get('success', False),
            'result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200 if result.get('success') else 500
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500


@alerts_bp.route('/test/whatsapp', methods=['POST'])
def test_whatsapp():
    """Test WhatsApp notification"""
    try:
        data = request.get_json() or {}
        recipients = ALERT_SETTINGS['notification_recipients'].get('sms', [])
        to = data.get('to') or (recipients[0] if recipients else None)
        if not to:
            return jsonify({'error': 'Provide a phone number or add a WhatsApp recipient'}), 400
        message = data.get('message', '🚨 Test WhatsApp message from Warehouse IoT System\n\nThis is a test notification.')
        
        result = notification_service.send_whatsapp(to, message)
        
        return jsonify({
            'success': result.get('success', False),
            'result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200 if result.get('success') else 500
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500


@alerts_bp.route('/test/email', methods=['POST'])
def test_email():
    """Test Email notification"""
    try:
        data = request.get_json() or {}
        recipients = ALERT_SETTINGS['notification_recipients'].get('email', [])
        to = data.get('to') or (recipients[0] if recipients else None)
        if not to:
            return jsonify({'error': 'Provide an email address or add an email recipient'}), 400
        subject = data.get('subject', 'Test Email from Warehouse IoT System')
        body = data.get('body', 'This is a test email notification from the Warehouse IoT System.\n\nIf you received this, email notifications are working correctly.')
        
        result = notification_service.send_email(to, subject, body)
        
        return jsonify({
            'success': result.get('success', False),
            'result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200 if result.get('success') else 500
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500


@alerts_bp.route('/test/notification', methods=['POST'])
def test_full_notification():
    """Test full alert notification (simulates real alert)"""
    try:
        data = request.get_json() or {}
        
        # Create a test alert
        test_alert = {
            'id': f"test-alert-{datetime.utcnow().timestamp()}",
            'type': data.get('type', 'low_inventory'),
            'severity': data.get('severity', 'medium'),
            'message': data.get('message', 'Test alert: Low inventory detected for Box-Red items'),
            'source': 'test',
            'timestamp': datetime.utcnow().isoformat(),
            'metadata': {'test': True}
        }
        if test_alert['type'] not in INVENTORY_NOTIFICATION_TYPES:
            return jsonify({
                'error': 'Only inventory state alert types can be tested',
                'success': False,
            }), 400
        
        # Get channels to test (or use all enabled)
        force_channels = data.get('channels')  # e.g., ['email', 'whatsapp']
        if force_channels is None:
            force_channels = [
                channel for channel in INVENTORY_NOTIFICATION_CHANNELS
                if ALERT_SETTINGS['notification_channels'].get(channel, False)
            ]
        elif isinstance(force_channels, list):
            force_channels = [
                channel for channel in dict.fromkeys(force_channels)
                if channel in INVENTORY_NOTIFICATION_CHANNELS
            ]
        else:
            return jsonify({'error': 'channels must be a list', 'success': False}), 400
        if not force_channels:
            return jsonify({'error': 'No email or WhatsApp channels selected', 'success': False}), 400
        
        # Send notification
        result = notification_service.send_alert_notification(
            test_alert, 
            ALERT_SETTINGS,
            force_channels
        )
        
        return jsonify({
            'success': result.get('all_success', False),
            'alert': test_alert,
            'notification_result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500


@alerts_bp.route('/send-notification', methods=['POST'])
def send_alert_notification():
    """Send notification for a specific alert"""
    try:
        data = request.get_json() or {}
        
        if not data.get('alert'):
            return jsonify({'error': 'Alert data required', 'success': False}), 400
        
        alert_data = data['alert']
        if not isinstance(alert_data, dict):
            return jsonify({'error': 'Alert data must be an object', 'success': False}), 400
        if alert_data.get('type') not in INVENTORY_NOTIFICATION_TYPES:
            return jsonify({
                'error': 'Only inventory state alerts can be sent externally',
                'success': False,
            }), 400

        force_channels = data.get('channels')
        if force_channels is None:
            force_channels = [
                channel for channel in INVENTORY_NOTIFICATION_CHANNELS
                if ALERT_SETTINGS['notification_channels'].get(channel, False)
            ]
        elif isinstance(force_channels, list):
            force_channels = [
                channel for channel in dict.fromkeys(force_channels)
                if channel in INVENTORY_NOTIFICATION_CHANNELS
            ]
        else:
            return jsonify({'error': 'channels must be a list', 'success': False}), 400
        if not force_channels:
            return jsonify({'error': 'No email or WhatsApp channels selected', 'success': False}), 400
        
        # Send notification
        result = notification_service.send_alert_notification(
            alert_data, 
            ALERT_SETTINGS,
            force_channels
        )
        
        return jsonify({
            'success': result.get('all_success', False),
            'result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500


@alerts_bp.route('/process-notifications', methods=['POST'])
def process_notifications():
    """Process current alerts and send notifications for high-priority ones"""
    try:
        load_inventory_alert_settings()
        # Get current alerts
        filters = {
            'limit': 100,
            'low_stock_threshold': ALERT_SETTINGS['low_stock_threshold'],
            'warehouse_capacity': ALERT_SETTINGS['warehouse_capacity'],
        }
        
        alerts = AlertsService.get_all_alerts(filters)
        alerts = [a for a in alerts if ALERT_SETTINGS['enabled_alerts'].get(a.get('type', ''), True)]
        
        # Process and send notifications
        result = process_alert_notifications(
            alerts,
            include_inventory_notifications=True,
        )
        
        return jsonify({
            'success': True,
            'total_alerts': len(alerts),
            'notification_result': result,
            'timestamp': datetime.utcnow().isoformat()
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e), 'success': False}), 500

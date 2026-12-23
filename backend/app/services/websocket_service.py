import logging

logger = logging.getLogger(__name__)


def broadcast_update(socketio, event, data, room=None):
    """
    Broadcast an update to connected clients or a specific room
    
    Args:
        socketio: SocketIO instance
        event: Event name (e.g., 'warehouse_sensor', 'forklift_location')
        data: Data to broadcast
    """
    try:
        if room:
            socketio.emit(event, data, namespace='/', to=room)
        else:
            socketio.emit(event, data, namespace='/')
        logger.debug("Broadcasted %s to Socket.IO clients", event)
    except Exception as e:
        logger.error(f"Error broadcasting {event}: {e}")

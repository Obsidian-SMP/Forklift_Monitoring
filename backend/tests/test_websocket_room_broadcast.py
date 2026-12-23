import unittest
from unittest.mock import Mock

from app.services.websocket_service import broadcast_update


class WebSocketRoomBroadcastTests(unittest.TestCase):
    def test_broadcast_targets_requested_room(self):
        socketio = Mock()
        payload = {'temperature': 24.5, 'humidity': 48.0}

        broadcast_update(
            socketio,
            'warehouse_sensor',
            payload,
            room='warehouse_environment'
        )

        socketio.emit.assert_called_once_with(
            'warehouse_sensor',
            payload,
            namespace='/',
            to='warehouse_environment'
        )

    def test_broadcast_without_room_remains_global(self):
        socketio = Mock()
        payload = {'status': 'active'}

        broadcast_update(socketio, 'forklift_status', payload)

        socketio.emit.assert_called_once_with(
            'forklift_status',
            payload,
            namespace='/'
        )


if __name__ == '__main__':
    unittest.main()

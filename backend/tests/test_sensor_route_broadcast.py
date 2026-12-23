import unittest
from unittest.mock import patch

from flask import Flask

from app.routes import sensor_routes


class SensorRouteBroadcastTests(unittest.TestCase):
    def test_remote_sensor_post_is_broadcast_to_environment_room(self):
        reading = {
            'id': 1,
            'temperature': 24.5,
            'humidity': 48.0,
            'sensor_id': 'dht11_gpio21',
            'timestamp': '2026-12-23T12:00:00+05:30',
        }

        class FakeSensor:
            def to_dict(self):
                return reading

        app = Flask(__name__)
        with app.test_request_context(
            '/api/sensors/environment',
            method='POST',
            json={
                'temperature': 24.5,
                'humidity': 48.0,
                'sensor_id': 'dht11_gpio21',
            },
        ):
            with patch.object(
                sensor_routes.WarehouseSensor,
                'create',
                return_value=FakeSensor(),
            ), patch.object(sensor_routes, 'broadcast_update') as broadcast:
                response, status = sensor_routes.add_environment_data()

        self.assertEqual(status, 201)
        self.assertEqual(response.get_json(), reading)
        broadcast.assert_called_once_with(
            sensor_routes.socketio,
            'warehouse_sensor',
            {
                **reading,
                'status': 'success',
                'source': 'raspberry_pi',
            },
            room='warehouse_environment',
        )


if __name__ == '__main__':
    unittest.main()

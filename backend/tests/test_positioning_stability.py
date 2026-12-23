import math
import time
import unittest
from unittest.mock import patch

import numpy as np

from app.services.ekf_filter import ExtendedKalmanFilter
from app.services.positioning_engine import (
    POSITIONING_CLIENT_TIMEOUT_SECONDS,
    PositioningEngine,
)
from app.services.trilateration_wls import WLSTrilateration


class PositioningStabilityTests(unittest.TestCase):
    def setUp(self):
        self.solver = WLSTrilateration(tx_power=-60, n_los=2.0, n_nlos=2.0)
        self.gateway_params = [
            {'tx_power': -60, 'n_los': 2.0, 'n_nlos': 2.0}
            for _ in range(4)
        ]

    def test_triplet_solver_rejects_one_bad_gateway_range(self):
        gateways = [
            (0.0, 0.0, 0.0),
            (10.0, 0.0, 0.0),
            (0.0, 10.0, 0.0),
            (10.0, 10.0, 0.0),
        ]
        expected = (3.0, 4.0)
        distances = [
            math.hypot(expected[0] - x, expected[1] - y)
            for x, y, _ in gateways
        ]
        rssi = [-60 - 20 * math.log10(distance) for distance in distances]
        rssi[-1] += 12.0

        result = self.solver.calculate_position(
            gateways, rssi, self.gateway_params
        )

        self.assertEqual(result['method'], 'robust_triplet')
        self.assertLess(math.hypot(result['x'] - expected[0], result['y'] - expected[1]), 1.0)

    def test_sparse_grid_uses_predicted_position_to_resolve_ambiguity(self):
        gateways = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)]
        expected = (4.0, 3.0)
        distances = [
            math.hypot(expected[0] - x, expected[1] - y)
            for x, y, _ in gateways
        ]
        rssi = [-60 - 20 * math.log10(distance) for distance in distances]

        result = self.solver.calculate_position(
            gateways,
            rssi,
            self.gateway_params[:2],
            prior_position=(3.8, 2.8)
        )

        self.assertEqual(result['method'], 'grid_bayes')
        self.assertLess(math.hypot(result['x'] - expected[0], result['y'] - expected[1]), 1.0)

    def test_filter_rejects_large_position_jump(self):
        tracker = ExtendedKalmanFilter(dt=0.5, process_noise=0.3, measurement_noise=9.0)
        tracker.update(2.0, 3.0, measurement_accuracy=2.0)
        tracker.predict(dt=0.5)
        before = np.asarray(tracker.get_position())

        tracker.update(20.0, 20.0, measurement_accuracy=2.0)

        after = np.asarray(tracker.get_position())
        self.assertFalse(tracker.last_measurement_accepted)
        self.assertLess(float(np.linalg.norm(after - before)), 0.01)

    def test_filter_reduces_stationary_position_jitter(self):
        rng = np.random.default_rng(42)
        readings = np.asarray([
            (5.0 + rng.normal(0.0, 1.2), 5.0 + rng.normal(0.0, 1.2))
            for _ in range(40)
        ])
        tracker = ExtendedKalmanFilter(dt=0.5, process_noise=0.3, measurement_noise=9.0)
        tracker.update(*readings[0], measurement_accuracy=2.0)
        filtered = [tracker.get_position()]

        for reading in readings[1:]:
            tracker.predict(dt=0.5)
            tracker.update(*reading, measurement_accuracy=2.0)
            filtered.append(tracker.get_position())

        raw_jitter = float(np.mean(np.std(readings, axis=0)))
        filtered_jitter = float(np.mean(np.std(np.asarray(filtered), axis=0)))
        self.assertLess(filtered_jitter, raw_jitter * 0.75)

    def test_positioning_engine_runs_only_for_active_page_leases(self):
        started_threads = []

        class FakeThread:
            def __init__(self, target, daemon):
                self.target = target
                self.daemon = daemon

            def start(self):
                started_threads.append(self)

        engine = PositioningEngine()
        self.assertFalse(engine.running)
        with patch('app.services.positioning_engine.threading.Thread', FakeThread):
            self.assertEqual(engine.activate_client('rssi-page'), 1)
            self.assertEqual(engine.activate_client('tracking-page'), 2)
            self.assertEqual(len(started_threads), 1)

            self.assertEqual(engine.deactivate_client('rssi-page'), 1)
            self.assertTrue(engine._has_active_clients())
            self.assertEqual(engine.deactivate_client('tracking-page'), 0)
            self.assertFalse(engine._has_active_clients())
            self.assertFalse(engine.running)

            self.assertEqual(engine.activate_client('closed-tab'), 1)
            engine._active_clients['closed-tab'] = (
                time.monotonic() - POSITIONING_CLIENT_TIMEOUT_SECONDS - 1
            )
            self.assertFalse(engine._has_active_clients())
            self.assertFalse(engine.running)
            self.assertEqual(len(started_threads), 2)


if __name__ == '__main__':
    unittest.main()

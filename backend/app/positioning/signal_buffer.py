# ==============================================================================
# File: app/positioning/signal_buffer.py
# Description: Thread-Safe In-Memory Signal Ring Buffer for BLE RSSI & IMU Data.
# Purpose: Replaces slow, blocking SQLite database writes with ultra-fast RAM
#          sliding buffers (<0.1ms ingestion) for mobile gateway telemetry,
#          windowed median filtering, physical RSSI cutoff gating, and IMU
#          variance calculations for Zero-Velocity Updates (ZUPT).
# ==============================================================================

import time
import threading
import numpy as np
from collections import defaultdict, deque
from typing import Dict, List, Optional, Tuple

from app.core.config import Config


class SignalRingBuffer:
    """
    High-speed, thread-safe memory buffer managing incoming RSSI and IMU data
    from distributed Android gateway phones.
    """

    def __init__(
        self,
        capacity: int = 30,
        max_age_seconds: Optional[float] = None,
        cutoff_rssi: Optional[float] = None,
    ):
        self.capacity = capacity
        self.max_age_seconds = (
            max_age_seconds if max_age_seconds is not None else Config.RSSI_MAX_AGE_SECONDS
        )
        self.cutoff_rssi = (
            cutoff_rssi if cutoff_rssi is not None else Config.BLE_RSSI_CUTOFF_DBM
        )
        self.lock = threading.Lock()

        # { gateway_id: deque([ (timestamp, rssi, accel_tuple), ... ], maxlen=capacity) }
        self._buffers: Dict[str, deque] = defaultdict(lambda: deque(maxlen=self.capacity))

        # IMU sample history for sliding-window variance: deque([ (timestamp, ax, ay, az, magnitude), ... ])
        self._imu_history: deque = deque(maxlen=60)

        # Latest raw IMU reading from forklift: (timestamp, ax, ay, az, magnitude)
        self._latest_imu: Optional[Tuple[float, float, float, float, float]] = None

    def add_reading(
        self,
        gateway_id: str,
        rssi: float,
        accel: Optional[Tuple[float, float, float]] = None,
        timestamp: Optional[float] = None,
    ):
        """
        Appends a new gateway observation in RAM.

        Args:
            gateway_id: Gateway identifier (e.g. 'phone_1')
            rssi: Signal strength in dBm (-100 to -30)
            accel: Optional 3-axis accelerometer tuple (ax, ay, az) in g
            timestamp: Epoch timestamp in seconds (defaults to time.time())
        """
        now = timestamp or time.time()

        with self.lock:
            self._buffers[gateway_id].append((now, rssi, accel))
            if accel is not None:
                ax, ay, az = accel
                mag = float(np.sqrt(ax * ax + ay * ay + az * az))
                self._latest_imu = (now, ax, ay, az, mag)
                self._imu_history.append((now, ax, ay, az, mag))

    def record_rssi(
        self,
        gateway_id: str,
        forklift_id: str,
        rssi: float,
        timestamp: Optional[float] = None,
    ):
        """Convenience alias for recording gateway RSSI."""
        self.add_reading(gateway_id=gateway_id, rssi=rssi, timestamp=timestamp)

    def record_imu(
        self,
        forklift_id: str,
        ax: float,
        ay: float,
        az: float,
        magnitude: Optional[float] = None,
        timestamp: Optional[float] = None,
    ):
        """Convenience alias for recording forklift IMU acceleration."""
        now = timestamp or time.time()
        mag = magnitude if magnitude is not None else float(np.sqrt(ax * ax + ay * ay + az * az))
        with self.lock:
            self._latest_imu = (now, ax, ay, az, mag)
            self._imu_history.append((now, ax, ay, az, mag))

    def get_latest_imu(
        self, max_age: float = 1.0
    ) -> Optional[Tuple[float, float, float, float]]:
        """
        Returns freshest IMU readings: (ax, ay, az, magnitude) if within max_age.
        """
        with self.lock:
            if self._latest_imu is None:
                return None
            ts, ax, ay, az, mag = self._latest_imu
            if time.time() - ts <= max_age:
                return (ax, ay, az, mag)
            return None

    def get_imu_variance(
        self,
        window_seconds: float = 0.5,
        now_timestamp: Optional[float] = None,
    ) -> Tuple[Optional[Tuple[float, float, float]], float, bool]:
        """
        Computes accelerometer sliding-window variance to detect if forklift is stationary.

        Returns:
            Tuple of:
            - mean_accel: (mean_ax, mean_ay, mean_az) in g, or None if insufficient samples
            - variance_magnitude: Variance of acceleration magnitude in g^2
            - is_stationary: True if variance < 0.02 g^2 (indicates zero motion / parked)
        """
        now = now_timestamp or time.time()
        with self.lock:
            recent_samples = [
                s for s in self._imu_history if (now - s[0]) <= window_seconds
            ]

        if len(recent_samples) < 3:
            # Fall back to latest IMU magnitude check if available
            latest = self.get_latest_imu(max_age=window_seconds)
            if latest is not None:
                # Check horizontal magnitude around zero
                ax, ay, az, mag = latest
                h_mag = float(np.hypot(ax, ay))
                is_stat = h_mag < 0.05
                return ((ax, ay, az), 0.001 if is_stat else 0.05, is_stat)
            return (None, 999.0, False)

        mags = [s[4] for s in recent_samples]
        var_mag = float(np.var(mags))

        mean_ax = float(np.mean([s[1] for s in recent_samples]))
        mean_ay = float(np.mean([s[2] for s in recent_samples]))
        mean_az = float(np.mean([s[3] for s in recent_samples]))

        # Variance threshold: 0.02 g^2 reliably separates stationary sensor noise from movement
        is_stationary = var_mag < 0.02

        return ((mean_ax, mean_ay, mean_az), var_mag, is_stationary)

    def get_gateway_signals_classified(
        self,
        known_gateway_ids: Optional[List[str]] = None,
        cutoff_rssi: Optional[float] = None,
        window_seconds: Optional[float] = None,
        now_timestamp: Optional[float] = None,
    ) -> Tuple[Dict[str, float], List[str]]:
        """
        Extracts filtered median RSSI for gateways within the time window and classifies
        them into active (heard, above cutoff) vs. silent (out-of-range or missing).

        Args:
            known_gateway_ids: Complete list of active gateway IDs in database.
            cutoff_rssi: dBm threshold (default: Config.BLE_RSSI_CUTOFF_DBM ~ -92 dBm).
            window_seconds: Window duration (default: 1.5s).
            now_timestamp: Optional reference timestamp (defaults to time.time()).

        Returns:
            Tuple of:
            - active_signals: { gateway_id: filtered_rssi_dBm } for gateways >= cutoff_rssi
            - silent_gateway_ids: List of gateway IDs that are unheard or below cutoff
        """
        now = now_timestamp or time.time()
        win = window_seconds if window_seconds is not None else self.max_age_seconds
        cutoff = cutoff_rssi if cutoff_rssi is not None else self.cutoff_rssi

        active_signals: Dict[str, float] = {}
        all_known = set(known_gateway_ids or [])

        with self.lock:
            for gateway_id, ring in self._buffers.items():
                valid_rssis = [
                    rssi for (ts, rssi, _) in ring if (now - ts) <= win
                ]

                if not valid_rssis:
                    continue

                count = len(valid_rssis)
                if count == 1:
                    med_val = float(valid_rssis[0])
                elif count == 2:
                    med_val = float(np.mean(valid_rssis))
                else:
                    # Median of freshest up to 5 samples in window (reduces dynamic motion lag to <0.2s)
                    recent = valid_rssis[-5:]
                    med_val = float(np.median(recent))

                # Physical range gating: only accept if signal is within trustworthy cutoff
                if med_val >= cutoff:
                    active_signals[gateway_id] = med_val

        # Gateways that are silent or weaker than cutoff
        heard_ids = set(active_signals.keys())
        silent_gateway_ids = list(all_known - heard_ids)

        return active_signals, silent_gateway_ids

    def get_active_gateway_signals(self) -> Dict[str, float]:
        """
        Backwards-compatible convenience method.
        Extracts smoothed, filtered RSSI values for all gateways with recent data.
        """
        active, _ = self.get_gateway_signals_classified()
        return active

    def clear(self):
        """Clears all buffered gateway signals and IMU history."""
        with self.lock:
            self._buffers.clear()
            self._imu_history.clear()
            self._latest_imu = None


# Global signal buffer instance
signal_buffer = SignalRingBuffer()

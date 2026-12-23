"""
Robust BLE RSSI Position Solver
Uses triplet-consensus range fitting and a bounded grid likelihood for sparse anchors.
"""

import numpy as np
import math
from itertools import combinations
from typing import List, Dict, Optional, Tuple


class WLSTrilateration:
    """
    Robust range-based solver for BLE positioning with sparse-anchor fallback.
    """
    
    def __init__(self, tx_power=-55, n_los=2.0, n_nlos=3.5, los_threshold=-70):
        """
        Initialize WLS trilateration
        
        Args:
            tx_power: Transmit power at 1 meter (calibrated for Arduino Nano 33 IoT)
            n_los: Path loss exponent for line-of-sight
            n_nlos: Path loss exponent for non-line-of-sight
            los_threshold: RSSI threshold for LOS detection (dBm)
        """
        self.tx_power = tx_power
        self.n_los = n_los
        self.n_nlos = n_nlos
        self.los_threshold = los_threshold
    
    def rssi_to_distance(
        self,
        rssi: float,
        tx_power: Optional[float] = None,
        n_los: Optional[float] = None,
        n_nlos: Optional[float] = None,
        adaptive: bool = True
    ) -> float:
        """
        Convert RSSI to distance using log-distance path loss model

        Args:
            rssi: RSSI value in dBm
            tx_power: Transmit power at 1 meter for this specific gateway (default: self.tx_power)
            n_los: Path loss exponent for LOS for this specific gateway (default: self.n_los)
            adaptive: Use adaptive path loss exponent (LOS vs NLOS)

        Returns:
            Distance in meters
        """
        actual_tx_power = tx_power if tx_power is not None else self.tx_power
        actual_n_los = n_los if n_los is not None else self.n_los
        actual_n_nlos = n_nlos if n_nlos is not None else self.n_nlos

        # Adaptive path loss exponent
        if adaptive:
            n = actual_n_los if rssi > self.los_threshold else actual_n_nlos
        else:
            n = actual_n_los

        # Calculate distance with smooth minimum
        exponent = (actual_tx_power - rssi) / (10.0 * n)
        distance = 10.0 ** exponent

        # Clamp to reasonable physical bounds (0.1m to 50.0m)
        return float(np.clip(distance, 0.1, 50.0))

    def calculate_position(
        self,
        gateway_positions: List[Tuple[float, float, float]],
        rssi_values: List[float],
        gateway_params: Optional[List[Dict]] = None,
        prior_position: Optional[Tuple[float, float]] = None
    ) -> Optional[Dict]:
        """
        Calculate position using robust range fitting or a bounded grid likelihood.

        Args:
            gateway_positions: List of (x, y, z) tuples for each gateway
            rssi_values: List of RSSI values corresponding to each gateway
            gateway_params: Optional list of per-gateway parameter dicts {'tx_power': float, 'n_los': float}
            prior_position: Predicted position used to resolve sparse-grid ambiguity

        Returns:
            Dictionary with position, accuracy, method, or None if calculation fails
        """
        n_gateways = len(gateway_positions)

        if n_gateways != len(rssi_values):
            return None

        if n_gateways < 2:
            return None

        distances = []
        for i, rssi in enumerate(rssi_values):
            params = gateway_params[i] if gateway_params and i < len(gateway_params) else {}
            distances.append(self.rssi_to_distance(
                rssi,
                tx_power=params.get('tx_power'),
                n_los=params.get('n_los'),
                n_nlos=params.get('n_nlos')
            ))

        anchors = np.asarray(gateway_positions, dtype=float)[:, :2]
        ranges = np.asarray(distances, dtype=float)
        if n_gateways == 2:
            return self._grid_bayes(
                anchors, rssi_values, gateway_params, prior_position
            )
        return self._robust_triplet(
            anchors, ranges, rssi_values, prior_position
        )

    def _robust_triplet(
        self,
        anchors: np.ndarray,
        ranges: np.ndarray,
        rssi_values: List[float],
        prior_position: Optional[Tuple[float, float]]
    ) -> Optional[Dict]:
        """Use triplet candidates followed by a robust range-residual refinement."""
        selected = np.argsort(ranges)[:6]
        candidates = []
        for indices in combinations(selected, 3):
            triplet = anchors[list(indices)]
            triplet_ranges = ranges[list(indices)]
            matrix = 2.0 * (triplet[1:] - triplet[0])
            rhs = (
                triplet_ranges[0] ** 2
                - triplet_ranges[1:] ** 2
                + np.sum(triplet[1:] ** 2, axis=1)
                - np.sum(triplet[0] ** 2)
            )
            if np.linalg.matrix_rank(matrix) < 2:
                continue
            candidate = np.linalg.lstsq(matrix, rhs, rcond=None)[0]
            residuals = np.linalg.norm(anchors - candidate, axis=1) - ranges
            absolute_residuals = np.sort(np.abs(residuals))
            consensus_count = max(3, len(absolute_residuals) - 1)
            score = float(np.mean(absolute_residuals[:consensus_count]))
            if prior_position is not None:
                score += 0.01 * float(np.linalg.norm(candidate - np.asarray(prior_position)))
            candidates.append((score, candidate, indices))

        if not candidates:
            return None

        _, position, consensus = min(candidates, key=lambda item: item[0])
        initial_residuals = np.linalg.norm(anchors - position, axis=1) - ranges
        residual_center = float(np.median(initial_residuals))
        mad = float(np.median(np.abs(initial_residuals - residual_center)))
        inlier_limit = max(0.75, 2.5 * 1.4826 * mad)
        inliers = np.abs(initial_residuals - residual_center) <= inlier_limit
        inliers[list(consensus)] = True
        inlier_anchors = anchors[inliers]
        inlier_ranges = ranges[inliers]

        iterations = 0
        for iterations in range(1, 21):
            deltas = position - inlier_anchors
            calculated_ranges = np.maximum(np.linalg.norm(deltas, axis=1), 1e-6)
            residuals = calculated_ranges - inlier_ranges
            jacobian = deltas / calculated_ranges[:, None]
            step = np.linalg.lstsq(
                jacobian, -residuals, rcond=None
            )[0]
            position = position + 0.8 * step
            if np.linalg.norm(step) < 0.01:
                break

        residuals = np.linalg.norm(inlier_anchors - position, axis=1) - inlier_ranges
        rmse = float(np.sqrt(np.mean(residuals ** 2)))
        return {
            'x': float(position[0]),
            'y': float(position[1]),
            'z': 0.0,
            'accuracy': max(1.5, rmse),
            'gateway_count': len(anchors),
            'method': 'robust_triplet',
            'iterations': iterations,
            'average_rssi': float(np.mean(rssi_values))
        }

    def _grid_bayes(
        self,
        anchors: np.ndarray,
        rssi_values: List[float],
        gateway_params: Optional[List[Dict]],
        prior_position: Optional[Tuple[float, float]]
    ) -> Optional[Dict]:
        """Estimate sparse-anchor positions with a warehouse-bounded RSSI likelihood grid."""
        from app.gateway_config import WAREHOUSE_DIMENSIONS

        grid_step = 0.25
        width = float(WAREHOUSE_DIMENSIONS['width_x'])
        length = float(WAREHOUSE_DIMENSIONS['length_y'])
        x_values = np.arange(0.0, width + grid_step / 2.0, grid_step)
        y_values = np.arange(0.0, length + grid_step / 2.0, grid_step)
        grid_x, grid_y = np.meshgrid(x_values, y_values)
        log_likelihood = np.zeros(grid_x.shape, dtype=float)

        for index, (anchor, rssi) in enumerate(zip(anchors, rssi_values)):
            params = gateway_params[index] if gateway_params and index < len(gateway_params) else {}
            tx_power = float(params.get('tx_power', self.tx_power))
            n_los = float(params.get('n_los', self.n_los))
            n_nlos = float(params.get('n_nlos', self.n_nlos))
            path_loss_n = n_los if rssi > self.los_threshold else n_nlos
            distances = np.maximum(
                np.sqrt((grid_x - anchor[0]) ** 2 + (grid_y - anchor[1]) ** 2),
                0.1
            )
            expected_rssi = tx_power - 10.0 * path_loss_n * np.log10(distances)
            sigma_db = max(4.0, float(params.get('rssi_sigma_db', 6.0)))
            log_likelihood -= 0.5 * ((rssi - expected_rssi) / sigma_db) ** 2

        if prior_position is not None:
            prior_x, prior_y = prior_position
            motion_sigma = 2.0
            log_likelihood -= 0.5 * (
                ((grid_x - prior_x) ** 2 + (grid_y - prior_y) ** 2)
                / motion_sigma ** 2
            )

        probabilities = np.exp(log_likelihood - np.max(log_likelihood))
        total_probability = float(np.sum(probabilities))
        if not math.isfinite(total_probability) or total_probability <= 0:
            return None
        probabilities /= total_probability

        peak_index = np.unravel_index(np.argmax(probabilities), probabilities.shape)
        peak_x = grid_x[peak_index]
        peak_y = grid_y[peak_index]
        local_mask = (grid_x - peak_x) ** 2 + (grid_y - peak_y) ** 2 <= 2.0 ** 2
        local_probabilities = probabilities * local_mask
        local_total = float(np.sum(local_probabilities))
        if local_total <= 0:
            return None
        local_probabilities /= local_total
        x = float(np.sum(grid_x * local_probabilities))
        y = float(np.sum(grid_y * local_probabilities))
        spread = float(np.sqrt(np.sum(
            ((grid_x - x) ** 2 + (grid_y - y) ** 2) * local_probabilities
        )))

        return {
            'x': x,
            'y': y,
            'z': 0.0,
            'accuracy': max(1.5, spread),
            'gateway_count': len(anchors),
            'method': 'grid_bayes',
            'average_rssi': float(np.mean(rssi_values))
        }
    
    def calculate_gdop(self, gateway_positions: List[Tuple[float, float, float]], test_position: Tuple[float, float]) -> float:
        """
        Calculate Geometric Dilution of Precision (GDOP) at a test position
        Lower GDOP = better accuracy
        
        Args:
            gateway_positions: List of (x, y, z) gateway positions
            test_position: (x, y) position to test
        
        Returns:
            GDOP value (2-5 = good, 5-10 = fair, >10 = poor)
        """
        n = len(gateway_positions)
        if n < 3:
            return 999.0  # Invalid
        
        tx, ty = test_position
        
        # Build geometry matrix
        G = []
        for gx, gy, gz in gateway_positions:
            dx = tx - gx
            dy = ty - gy
            dist = math.sqrt(dx**2 + dy**2) + 1e-6
            G.append([dx/dist, dy/dist])
        
        G = np.array(G)
        
        try:
            # GDOP = sqrt(trace((G^T * G)^-1))
            GtG_inv = np.linalg.inv(G.T @ G)
            gdop = math.sqrt(np.trace(GtG_inv))
            return float(gdop)
        except:
            return 999.0

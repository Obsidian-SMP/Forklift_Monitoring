# ==============================================================================
# File: app/positioning/trilateration.py
# Description: Generalized Spatial Positioning Solvers.
# Purpose: Implements:
#          1. Multi-Gateway Zhao RRW + Park & Lee Incenter Trilateration (K >= 3)
#             for arbitrary phone counts (triangles, pentagons, grids, etc.)
#             using per-mobile RF calibration parameters (tx_power, path_loss_n).
#          2. Dynamic Parameterized Grid Bayes Likelihood (K <= 2) leveraging
#             both distance rings from heard phones and "informative silence"
#             penalties from unheard phones to eliminate 1D collapsing.
# ==============================================================================

import math
import itertools
from typing import Dict, List, Optional, Tuple, Any
from app.core.config import Config


def rssi_to_distance(
    rssi: float,
    tx_power: Optional[float] = None,
    path_loss_n: Optional[float] = None,
) -> float:
    """
    Converts RSSI (dBm) to distance (meters) using continuous log-distance path loss.
    Supports individual per-mobile calibration overrides (P0, n).
    """
    p0 = tx_power if tx_power is not None else Config.BLE_TX_POWER_1M
    n = path_loss_n if path_loss_n is not None else Config.BLE_PATH_LOSS_EXPONENT

    # d = 10 ^ ((P0 - RSSI) / (10 * n))
    exponent = (p0 - rssi) / (10.0 * n)
    distance = math.pow(10.0, exponent)

    # Clamp to reasonable physical bounds (0.1m to 40m)
    return max(0.1, min(40.0, distance))


def calculate_triangle_incenter(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
) -> Tuple[float, float]:
    """
    Computes the geometric incenter of a triangle with vertices p1, p2, p3.
    Formula: Incenter = (a*p1 + b*p2 + c*p3) / (a + b + c)
    where a, b, c are the lengths of the opposing edges.
    """
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3

    # Side lengths
    a = math.hypot(x2 - x3, y2 - y3)  # Opposite p1
    b = math.hypot(x1 - x3, y1 - y3)  # Opposite p2
    c = math.hypot(x1 - x2, y1 - y2)  # Opposite p3

    perimeter = a + b + c
    if perimeter < 1e-6:
        # Collinear or degenerate: return centroid fallback
        return ((x1 + x2 + x3) / 3.0, (y1 + y2 + y3) / 3.0)

    incenter_x = (a * x1 + b * x2 + c * x3) / perimeter
    incenter_y = (a * y1 + b * y2 + c * y3) / perimeter

    return (incenter_x, incenter_y)


def unified_3point_incenter_trilateration(
    c_a: Tuple[float, float], r_a: float,
    c_b: Tuple[float, float], r_b: float,
    c_c: Tuple[float, float], r_c: float,
) -> Tuple[float, float]:
    """
    Implements Section II-B of Park & Lee (IEEE ICTC 2021):
    Consistently resolves position for all cases whether circles overlap or not.
    """
    circles = [(c_a, r_a), (c_b, r_b), (c_c, r_c)]
    sub_incenters: List[Tuple[float, float]] = []

    pairs = [
        (0, 1, 2),  # Circle A, Circle B -> Circle C
        (1, 2, 0),  # Circle B, Circle C -> Circle A
        (0, 2, 1),  # Circle A, Circle C -> Circle B
    ]

    for idx_a, idx_b, idx_c in pairs:
        (xa, ya), ra = circles[idx_a]
        (xb, yb), rb = circles[idx_b]
        (xc, yc), rc = circles[idx_c]

        # Distance between circle centers A and B
        dab = math.hypot(xb - xa, yb - ya)
        if dab < 1e-6:
            dab = 1e-6

        # Unit vector from A to B
        u_ab_x = (xb - xa) / dab
        u_ab_y = (yb - ya) / dab

        # Intersection point on Circle A along center line towards B
        p_ab = (xa + ra * u_ab_x, ya + ra * u_ab_y)

        # Intersection point on Circle B along center line towards A
        p_ba = (xb - rb * u_ab_x, yb - rb * u_ab_y)

        # Midpoint of chord segment
        p_m_ab = ((p_ab[0] + p_ba[0]) / 2.0, (p_ab[1] + p_ba[1]) / 2.0)

        # Vector from opposite circle C center to midpoint
        dc_m = math.hypot(p_m_ab[0] - xc, p_m_ab[1] - yc)
        if dc_m < 1e-6:
            dc_m = 1e-6
        u_cm_x = (p_m_ab[0] - xc) / dc_m
        u_cm_y = (p_m_ab[1] - yc) / dc_m

        # Intersection point on Circle C along line towards midpoint
        p_m_ab_c = (xc + rc * u_cm_x, yc + rc * u_cm_y)

        # Incenter of triangle formed by p_ab, p_ba, and p_m_ab_c
        sub_incenter = calculate_triangle_incenter(p_ab, p_ba, p_m_ab_c)
        sub_incenters.append(sub_incenter)

    # Final position is the incenter of the triangle connecting the 3 incenters
    final_pos = calculate_triangle_incenter(
        sub_incenters[0], sub_incenters[1], sub_incenters[2]
    )

    # Refine with regularized Levenberg-Marquardt least squares seeded by stable incenter
    refined_pos = refine_incenter_least_squares(
        final_pos,
        [((c_a[0], c_a[1]), r_a), ((c_b[0], c_b[1]), r_b), ((c_c[0], c_c[1]), r_c)],
    )
    return refined_pos


def refine_incenter_least_squares(
    initial_pos: Tuple[float, float],
    circles: List[Tuple[Tuple[float, float], float]],
    max_iter: int = 6,
) -> Tuple[float, float]:
    """
    Polishes the Park & Lee geometric incenter estimate using regularized
    Levenberg-Marquardt least-squares iterations.
    Eliminates geometric centroid bias near perimeter and ensures sub-millimeter
    convergence on clean signals.
    Only adopts the refined estimate if it strictly reduces the residual sum of squares.
    """
    x, y = initial_pos
    best_x, best_y = x, y
    best_rss = sum((math.hypot(x - c[0][0], y - c[0][1]) - c[1]) ** 2 for c in circles)

    for _ in range(max_iter):
        J = []
        r = []
        for (cx, cy), d in circles:
            dist = math.hypot(x - cx, y - cy)
            if dist < 1e-6:
                dist = 1e-6
            J.append([(x - cx) / dist, (y - cy) / dist])
            r.append(dist - d)

        lambda_reg = 0.3
        jt_j = [
            [sum(J[i][0] ** 2 for i in range(len(J))) + lambda_reg, sum(J[i][0] * J[i][1] for i in range(len(J)))],
            [sum(J[i][1] * J[i][0] for i in range(len(J))), sum(J[i][1] ** 2 for i in range(len(J))) + lambda_reg],
        ]
        jt_r = [
            sum(J[i][0] * r[i] for i in range(len(J))),
            sum(J[i][1] * r[i] for i in range(len(J))),
        ]
        det = jt_j[0][0] * jt_j[1][1] - jt_j[0][1] * jt_j[1][0]
        if abs(det) < 1e-9:
            break

        dx = -(jt_j[1][1] * jt_r[0] - jt_j[0][1] * jt_r[1]) / det
        dy = -(-jt_j[1][0] * jt_r[0] + jt_j[0][0] * jt_r[1]) / det

        x += dx * 0.7
        y += dy * 0.7

        rss = sum((math.hypot(x - c[0][0], y - c[0][1]) - c[1]) ** 2 for c in circles)
        if rss < best_rss:
            best_rss = rss
            best_x, best_y = x, y

        if dx * dx + dy * dy < 1e-6:
            break

    return (best_x, best_y)


def solve_zhao_rrw_incenter(
    items: List[Tuple[Tuple[float, float], float, float, Dict[str, Any]]],
) -> Tuple[float, float, float]:
    """
    Generalized Zhao (IEEE JIOT 2020) Residual Redundancy Weighting (RRW)
    combined with Park & Lee Incenter Trilateration for arbitrary N >= 3 anchors.
    
    Args:
        items: List of ((x, y), distance, rssi, gw_dict) sorted by distance.
        
    Returns:
        Tuple of (estimated_x, estimated_y, rmse_accuracy_meters)
    """
    n_anchors = len(items)

    # If more than 6 anchors, pick top 6 strongest to cap combinations at C(6, 3) = 20
    candidate_items = items[:6] if n_anchors > 6 else items
    k_candidates = len(candidate_items)

    # If exactly 3 anchors: exactly 1 triplet
    if k_candidates == 3:
        p = unified_3point_incenter_trilateration(
            candidate_items[0][0], candidate_items[0][1],
            candidate_items[1][0], candidate_items[1][1],
            candidate_items[2][0], candidate_items[2][1],
        )
        res = [
            abs(math.hypot(p[0] - it[0][0], p[1] - it[0][1]) - it[1])
            for it in candidate_items
        ]
        accuracy = float(math.sqrt(sum(r * r for r in res) / 3.0))
        return (p[0], p[1], accuracy)

    # K >= 4: Generate all triplet combinations C(k, 3)
    triplets = list(itertools.combinations(range(k_candidates), 3))
    estimates: List[Tuple[float, float]] = []
    weights: List[float] = []

    for i1, i2, i3 in triplets:
        p = unified_3point_incenter_trilateration(
            candidate_items[i1][0], candidate_items[i1][1],
            candidate_items[i2][0], candidate_items[i2][1],
            candidate_items[i3][0], candidate_items[i3][1],
        )
        # Residual error (RRES) of this triplet estimate evaluated against ALL candidate anchors
        rres = sum(
            (math.hypot(p[0] - gw[0][0], p[1] - gw[0][1]) - gw[1]) ** 2
            for gw in candidate_items
        ) / float(k_candidates)

        # Zhao Inverse-Residual Weight: w = 1 / (RRES + eps)
        w = 1.0 / (rres + 0.05)
        estimates.append(p)
        weights.append(w)

    total_w = sum(weights)
    if total_w < 1e-6:
        # Fallback to simple average
        final_x = sum(p[0] for p in estimates) / len(estimates)
        final_y = sum(p[1] for p in estimates) / len(estimates)
    else:
        final_x = sum(p[0] * w for p, w in zip(estimates, weights)) / total_w
        final_y = sum(p[1] * w for p, w in zip(estimates, weights)) / total_w

    # Refine multi-anchor consensus against all candidates
    final_x, final_y = refine_incenter_least_squares(
        (final_x, final_y),
        [((gw[0][0], gw[0][1]), gw[1]) for gw in candidate_items],
    )

    # Final residual RMSE against all anchors
    residuals = [
        abs(math.hypot(final_x - gw[0][0], final_y - gw[0][1]) - gw[1])
        for gw in candidate_items
    ]
    accuracy = float(math.sqrt(sum(r * r for r in residuals) / len(residuals)))

    return (final_x, final_y, accuracy)


def solve_grid_bayes(
    heard_gateways: List[Dict[str, Any]],
    silent_gateways: List[Dict[str, Any]],
    room_width: float,
    room_length: float,
    step_meters: float = 0.25,
    cutoff_distance: float = 2.2,
) -> Tuple[float, float, float]:
    """
    Analytic Dynamic Grid Bayes Likelihood for sparse situations (1 or 2 anchors heard).
    Fuses:
      1. Gaussian log-likelihood for heard phones using per-mobile (P0_i, n_i, sigma_i).
      2. Negative "Informative Silence" log-penalty for silent phones based on distance vs cutoff.
    
    Returns:
        Tuple of (estimated_x, estimated_y, estimated_accuracy_meters)
    """
    w = max(1.0, room_width)
    l = max(1.0, room_length)
    step = max(0.1, step_meters)

    # Discretize room into grid points
    nx = max(3, int(math.ceil(w / step)))
    ny = max(3, int(math.ceil(l / step)))

    best_log_l = -1e9
    grid_cells: List[Tuple[float, float]] = []
    log_likelihoods: List[float] = []

    for j in range(ny + 1):
        cy = min(l, j * step)
        for i in range(nx + 1):
            cx = min(w, i * step)
            grid_cells.append((cx, cy))

            cell_log_l = 0.0

            # 1. Heard Gateways: Gaussian observation likelihood
            for gw in heard_gateways:
                gx, gy = gw["x"], gw["y"]
                r_meas = gw["rssi"]
                p0 = gw.get("tx_power") or Config.BLE_TX_POWER_1M
                n = gw.get("path_loss_n") or Config.BLE_PATH_LOSS_EXPONENT
                sigma = gw.get("noise_sigma") or 2.5

                d = math.hypot(cx - gx, cy - gy)
                d = max(0.1, d)

                # Expected RSSI from path loss model
                mu_rssi = p0 - 10.0 * n * math.log10(d)

                # Normal log-likelihood: -0.5 * ((r - mu) / sigma)^2 - log(sigma)
                z = (r_meas - mu_rssi) / sigma
                cell_log_l += -0.5 * (z * z) - math.log(sigma)

            # 2. Silent Gateways: Negative "Informative Silence" penalty
            for gw in silent_gateways:
                gx, gy = gw["x"], gw["y"]
                d = math.hypot(cx - gx, cy - gy)

                # Logistic miss probability centered at cutoff distance
                # If d is small (e.g. 0.8m), p_miss ~ 0.02 (heavy penalty: shouldn't be silent)
                # If d is large (e.g. 3.0m), p_miss ~ 0.95 (expected to be silent)
                p_miss = 1.0 / (1.0 + math.exp(-2.5 * (d - cutoff_distance)))
                p_miss = max(0.01, min(0.99, p_miss))
                cell_log_l += math.log(p_miss)

            log_likelihoods.append(cell_log_l)
            if cell_log_l > best_log_l:
                best_log_l = cell_log_l

    # Numerical stability: shift log-likelihoods by max
    weights = [math.exp(ll - best_log_l) for ll in log_likelihoods]
    total_w = sum(weights)

    if total_w < 1e-12:
        # Fallback to room center
        return (w / 2.0, l / 2.0, max(w, l) * 0.5)

    est_x = sum(c[0] * wt for c, wt in zip(grid_cells, weights)) / total_w
    est_y = sum(c[1] * wt for c, wt in zip(grid_cells, weights)) / total_w

    # Posterior standard deviation as accuracy estimate
    var_dist = sum(
        ((c[0] - est_x) ** 2 + (c[1] - est_y) ** 2) * wt
        for c, wt in zip(grid_cells, weights)
    ) / total_w
    accuracy = float(math.sqrt(max(0.1, var_dist)))

    return (est_x, est_y, accuracy)


class UnifiedTrilaterationSolver:
    """
    High-level positioning engine managing arbitrary phone counts (N >= 1),
    dynamic room dimensions, per-mobile RF calibration, and hybrid solvers.
    """

    @staticmethod
    def solve(
        gateways_data: List[Dict[str, Any]],
        silent_gateways_data: Optional[List[Dict[str, Any]]] = None,
        room_width: Optional[float] = None,
        room_length: Optional[float] = None,
    ) -> Optional[Tuple[float, float, float, str]]:
        """
        Solves 2D target position given active and silent gateway data.
        
        Args:
            gateways_data: List of dicts for heard gateways:
                { 'gateway_id', 'x', 'y', 'rssi', 'tx_power', 'path_loss_n', 'noise_sigma' }
            silent_gateways_data: Optional list of dicts for unheard gateways:
                { 'gateway_id', 'x', 'y', 'tx_power', 'path_loss_n', 'noise_sigma' }
            room_width: Room width in meters (defaults to Config)
            room_length: Room length in meters (defaults to Config)
                
        Returns:
            Tuple (x, y, accuracy_meters, method) or None if no gateways heard.
        """
        n_active = len(gateways_data)
        if n_active == 0:
            return None

        w = room_width if room_width is not None else Config.WAREHOUSE_WIDTH_METERS
        l = room_length if room_length is not None else Config.WAREHOUSE_LENGTH_METERS
        silent = silent_gateways_data or []

        # Convert RSSIs to distances using per-mobile calibration
        items = []
        for gw in gateways_data:
            dist = rssi_to_distance(
                gw["rssi"],
                tx_power=gw.get("tx_power"),
                path_loss_n=gw.get("path_loss_n"),
            )
            items.append(((gw["x"], gw["y"]), dist, gw["rssi"], gw))

        # Sort by distance ascending (nearest / cleanest signals first)
        items.sort(key=lambda item: item[1])

        # CASE 1: K >= 3 Active Gateways -> Generalized Zhao RRW Incenter Trilateration
        if n_active >= 3:
            tx, ty, accuracy = solve_zhao_rrw_incenter(items)
            return (tx, ty, accuracy, "zhao_rrw_incenter")

        # CASE 2: K = 1 or 2 Active Gateways -> Dynamic Parameterized Grid Bayes
        # Leverages heard distance circles combined with silent gateway negative exclusion
        tx, ty, accuracy = solve_grid_bayes(
            heard_gateways=gateways_data,
            silent_gateways=silent,
            room_width=w,
            room_length=l,
            step_meters=0.25,
            cutoff_distance=Config.BLE_CUTOFF_DISTANCE_METERS,
        )
        return (tx, ty, accuracy, "grid_bayes")

# ==============================================================================
# File: backend/tests/test_phase1_positioning.py
# Description: Phase 1 Positioning Engine & Dynamic Topologies Test Suite.
# Purpose: Validates:
#          1. Dynamic Room Dimensions & Auto-Layout Generator (Triangle, Pentagon, Quadrants)
#          2. Individual Per-Mobile RF Calibration (Direct & Sample Curve Fitting)
#          3. Windowed Signal Buffer with Physical Range Cutoff & Silence Detection
#          4. Generalized Zhao RRW + Park & Lee Incenter Trilateration (N >= 3)
#          5. Dynamic Parameterized Grid Bayes Likelihood (N = 1, 2) with Silence Penalty
#          6. IMU Variance Zero-Velocity Updates (ZUPT) and Soft-Wall Bounding
# ==============================================================================

import os
import sys
import math
import time

# Ensure UTF-8 output on Windows terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.core.config import Config
from app.core.database import init_db, db
from app.models.gateway import GatewayNode, SystemSetting
from app.positioning.signal_buffer import signal_buffer
from app.positioning.trilateration import UnifiedTrilaterationSolver
from app.positioning.ekf import FusedExtendedKalmanFilter
from app.positioning.engine import positioning_engine


def run_positioning_tests():
    print("\n" + "=" * 75)
    print("  [PHASE 1] DYNAMIC INDOOR POSITIONING & PER-MOBILE CALIBRATION TEST SUITE")
    print("=" * 75)

    test_db_path = str(Config.BASE_DIR / "warehouse_iot_test_phase1.db")
    init_db(test_db_path)
    passed = 0
    total = 6

    # --------------------------------------------------------------------------
    # TEST 1: Dynamic Room Dimensions & Auto-Layout Generator
    # --------------------------------------------------------------------------
    print("\n[TEST 1] Testing Dynamic Room Geometry & Auto-Layout Calculator...")
    SystemSetting.set_room_dimensions(4.5, 6.0)
    dims = SystemSetting.get_room_dimensions()
    assert abs(dims["width"] - 4.5) < 1e-4 and abs(dims["length"] - 6.0) < 1e-4, "Room dimension mismatch"

    # Test auto-layout for Pentagon (5 phones)
    from flask import Flask
    from app.api import register_blueprints
    from flask_socketio import SocketIO
    test_app = Flask(__name__)
    test_app.config["TESTING"] = True
    sock = SocketIO(test_app, cors_allowed_origins="*")
    register_blueprints(test_app, sock)
    client = test_app.test_client()

    res = client.post("/api/gateways/auto-layout", json={
        "width": 5.0, "length": 5.0, "gateway_ids": ["p1", "p2", "p3", "p4", "p5"],
        "shape": "pentagon", "apply": False
    })
    pent_layout = res.json["layout"]
    assert len(pent_layout) == 5, f"Expected 5 pentagon vertices, got {len(pent_layout)}"
    print(f"  -> Generated 5-node Pentagon layout on 5.0m x 5.0m: {[(p['x'], p['y']) for p in pent_layout]}")
    print("  [PASS] Dynamic room dimensions and auto-layout generator verified.")
    passed += 1

    # --------------------------------------------------------------------------
    # TEST 2: Individual Per-Mobile RF Calibration Curve Fitting
    # --------------------------------------------------------------------------
    print("\n[TEST 2] Testing Individual Per-Mobile RF Calibration (Least-Squares Curve Fitting)...")
    GatewayNode.get_or_create(gateway_id="phone_1", defaults={"name": "Phone 1", "location_x": 0.0, "location_y": 0.0, "location_z": 1.0})
    # Simulate a phone with true P0 = -68.0 dBm and n = 2.1
    # At d=1.0m: -68.0 dBm; at d=2.0m: -68 - 10*2.1*log10(2) = -74.3 dBm
    cal_res = client.post("/api/gateways/phone_1/calibrate", json={
        "samples": [
            {"distance": 1.0, "rssi": -68.2},
            {"distance": 1.5, "rssi": -71.8},
            {"distance": 2.0, "rssi": -74.5},
        ]
    })
    fit = cal_res.json["fit_summary"]
    fitted_p0 = fit["tx_power_1m"]
    fitted_n = fit["path_loss_n"]
    assert -70.0 <= fitted_p0 <= -66.0, f"Fitted P0 out of range: {fitted_p0}"
    assert 1.8 <= fitted_n <= 2.3, f"Fitted n out of range: {fitted_n}"
    print(f"  -> Fitted Phone 1: P0={fitted_p0} dBm, n={fitted_n}, sigma={fit['noise_sigma']} dB")
    print("  [PASS] Empirical logarithmic curve fitting calibrates individual mobile handsets accurately.")
    passed += 1

    # --------------------------------------------------------------------------
    # TEST 3: Windowed Signal Buffer with Physical Range Cutoff & Silence Gating
    # --------------------------------------------------------------------------
    print("\n[TEST 3] Testing Signal Buffer Windowing & Physical 2m Cutoff Gating...")
    signal_buffer.clear()
    # gw1: strong (-62 dBm -> inside ~1.0m trustworthy sweet spot)
    signal_buffer.record_rssi("phone_1", "forklift_1", -62.0)
    # gw2: weak (-82 dBm -> outside 2m cutoff threshold)
    signal_buffer.record_rssi("phone_2", "forklift_1", -82.0)
    # phone_3 and phone_4: no signal (silent)

    active, silent = signal_buffer.get_gateway_signals_classified(
        known_gateway_ids=["phone_1", "phone_2", "phone_3", "phone_4"],
        cutoff_rssi=-78.0
    )
    assert "phone_1" in active, "phone_1 should be active"
    assert "phone_2" in silent, "phone_2 should be classified as silent due to -82 dBm cutoff"
    assert "phone_3" in silent and "phone_4" in silent, "Missing phones must be classified as silent"
    print(f"  -> Active (Trustworthy <= 2m): {active}")
    print(f"  -> Silent (Out-of-Range / Unheard): {silent}")
    print("  [PASS] Physical range cutoff prevents noisy distance inflation.")
    passed += 1

    # --------------------------------------------------------------------------
    # TEST 4: Generalized Zhao RRW Incenter Trilateration (Triangle & Pentagon)
    # --------------------------------------------------------------------------
    print("\n[TEST 4] Testing Generalized Zhao RRW Incenter (N=3 Triangle & N=5 Pentagon)...")
    # A. 3 Phones in a Triangle
    tri_anchors = [
        {"x": 1.0, "y": 1.0, "rssi": -67.0, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 4.0, "y": 1.0, "rssi": -69.0, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 2.5, "y": 4.0, "rssi": -68.0, "tx_power": -68.0, "path_loss_n": 2.0},
    ]
    x_tri, y_tri, acc_tri, m_tri = UnifiedTrilaterationSolver.solve(tri_anchors)
    assert m_tri == "zhao_rrw_incenter", f"Expected zhao_rrw_incenter, got {m_tri}"
    assert 1.5 <= x_tri <= 3.5 and 1.5 <= y_tri <= 3.0, f"Triangle position off: ({x_tri}, {y_tri})"
    print(f"  -> Triangle (3 phones) solution: ({x_tri:.2f}m, {y_tri:.2f}m), RMSE accuracy: {acc_tri:.2f}m")

    # B. 5 Phones in a Pentagon
    pent_anchors = [
        {"x": 2.50, "y": 4.25, "rssi": -67.5, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 0.84, "y": 3.04, "rssi": -71.0, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 1.47, "y": 1.08, "rssi": -74.0, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 3.53, "y": 1.08, "rssi": -74.5, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 4.16, "y": 3.04, "rssi": -70.5, "tx_power": -68.0, "path_loss_n": 2.0},
    ]
    x_pent, y_pent, acc_pent, m_pent = UnifiedTrilaterationSolver.solve(pent_anchors)
    assert m_pent == "zhao_rrw_incenter", f"Expected zhao_rrw_incenter, got {m_pent}"
    assert 2.0 <= x_pent <= 3.0 and 2.5 <= y_pent <= 3.5, f"Pentagon position off: ({x_pent}, {y_pent})"
    print(f"  -> Pentagon (5 phones) solution: ({x_pent:.2f}m, {y_pent:.2f}m), RMSE accuracy: {acc_pent:.2f}m")
    print("  [PASS] Generalized Zhao RRW Incenter successfully localizes arbitrary polygons.")
    passed += 1

    # --------------------------------------------------------------------------
    # TEST 5: Dynamic Parameterized Grid Bayes (1 Heard + 3 Silent)
    # --------------------------------------------------------------------------
    print("\n[TEST 5] Testing Dynamic Parameterized Grid Bayes with Informative Silence...")
    # Car is near Phone 1 at (1.25, 1.25). Only Phone 1 is heard.
    # Phone 2 (3.75, 1.25), Phone 3 (1.25, 3.75), Phone 4 (3.75, 3.75) are silent!
    heard = [{"x": 1.25, "y": 1.25, "rssi": -65.0, "tx_power": -68.0, "path_loss_n": 2.0, "noise_sigma": 2.0}]
    silent_gws = [
        {"x": 3.75, "y": 1.25, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 1.25, "y": 3.75, "tx_power": -68.0, "path_loss_n": 2.0},
        {"x": 3.75, "y": 3.75, "tx_power": -68.0, "path_loss_n": 2.0},
    ]
    x_b, y_b, acc_b, m_b = UnifiedTrilaterationSolver.solve(
        gateways_data=heard,
        silent_gateways_data=silent_gws,
        room_width=5.0,
        room_length=5.0
    )
    assert m_b == "grid_bayes", f"Expected grid_bayes, got {m_b}"
    # Position must be resolved strictly to Quadrant 1 (close to 1.25, 1.25)
    assert 0.5 <= x_b <= 2.0 and 0.5 <= y_b <= 2.0, f"Bayes position failed to resolve to Quadrant 1: ({x_b}, {y_b})"
    print(f"  -> Grid Bayes resolved single-phone ambiguity to ({x_b:.2f}m, {y_b:.2f}m) using 3 silent exclusion zones")
    print("  [PASS] Informative silence resolves 2D circular ambiguity without 3rd anchor.")
    passed += 1

    # --------------------------------------------------------------------------
    # TEST 6: IMU Variance ZUPT & Soft-Wall Kinematic Clamping
    # --------------------------------------------------------------------------
    print("\n[TEST 6] Testing IMU Variance ZUPT (Stationary Clamp) & Dynamic Wall Bounding...")
    signal_buffer.clear()
    # Simulate parked forklift with near-zero acceleration variance
    signal_buffer.record_imu("forklift_1", 0.01, 0.01, 1.00)
    signal_buffer.record_imu("forklift_1", 0.02, 0.01, 0.99)
    signal_buffer.record_imu("forklift_1", 0.01, 0.02, 1.00)
    mean_a, var_a, is_stat = signal_buffer.get_imu_variance(window_seconds=0.5)
    assert is_stat is True, f"Expected stationary True, got {is_stat} (var={var_a})"

    # Test EKF ZUPT clamping
    ekf = FusedExtendedKalmanFilter(dt=0.2)
    ekf.update(1.5, 1.5)
    ekf.x[2] = 1.2  # inject noisy velocity vx
    ekf.x[3] = -0.8 # inject noisy velocity vy
    ekf.apply_zupt()
    assert abs(ekf.x[2]) < 1e-6 and abs(ekf.x[3]) < 1e-6, "ZUPT failed to clamp velocity to 0"

    # Test soft-wall bounding on 5.0m x 5.0m room
    ekf.x[0] = 5.8  # beyond right wall
    ekf.x[1] = -0.5 # beyond bottom wall
    ekf.clamp_to_bounds(room_width=5.0, room_length=5.0, margin=0.1)
    assert ekf.x[0] == 4.9, f"Expected clamped x=4.9, got {ekf.x[0]}"
    assert ekf.x[1] == 0.1, f"Expected clamped y=0.1, got {ekf.x[1]}"
    print(f"  -> IMU Variance={var_a:.2e} g^2 -> Stationary Flag={is_stat} -> ZUPT velocity clamped to (0.0, 0.0)")
    print(f"  -> Out-of-bounds state (5.8m, -0.5m) clamped cleanly to ({ekf.x[0]}m, {ekf.x[1]}m)")
    print("  [PASS] Zero-Velocity Updates freeze stationary jitter and wall clamping prevents wall breaching.")
    passed += 1

    print("\n" + "=" * 75)
    print(f"  ALL {passed}/{total} PHASE 1 POSITIONING & CALIBRATION TESTS PASSED SUCCESSFULLY!")
    print("=" * 75 + "\n")

    try:
        db.close()
        for ext in ["", "-wal", "-shm"]:
            fpath = test_db_path + ext
            if os.path.exists(fpath):
                os.remove(fpath)
    except Exception:
        pass


if __name__ == "__main__":
    run_positioning_tests()


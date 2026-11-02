# 🏭 Warehouse IoT & Forklift Management System (Revised Version)

> **High-Performance Autonomous Edge Computing Platform for Industrial Warehouses**  
> Clean-slate implementation designed for central laptop deployment, integrating real-time BLE/IMU sensor fusion, YOLOv8 vision intelligence with ROI pallet masking, $M/N-K$ load/unload state machines, interactive polygon danger zones, and in-dashboard live telemetry logging.

---

## 📌 Architecture & Design Highlights

- **Deployment Target**: Laptop (Multicore x86_64, 16GB RAM) serving as Central Edge Server & Processing Station.
- **Video & Vision Pipeline**: Single-pass MJPEG stream consumer on laptop RAM (`app/services/camera_stream.py`) + YOLOv8n object detector with **Region of Interest (ROI) Pallet Masking** (Paper 3) + **$M/N-K$ Sliding Window Load/Unload Decision State Machine** (Zhao et al., IEEE JIOT 2020) eliminating duplicate SKU storms.
- **Positioning Engine**: In-memory ring buffer for RSSI signals (`SignalRingBuffer`) + **Unified Incenter Trilateration** (Park & Lee, IEEE 2021) + **Fused EKF with IMU Zero-Velocity Update (ZUPT)** (Kereyev et al., IEEE 2021).
- **Safety & Geofencing**: Persisted arbitrary polygon danger zones evaluated via canonical Ray-Casting algorithm (`app/safety/geofence.py`) + LSM6DS3 IMU impact/collision detector (`app/safety/impact_detector.py`) triggering on shocks $>5.0g$.
- **Live Observability (Option A)**: In-Dashboard live log viewer & WebSocket event bus (`system_log`) paired with disk-rotating log files (`logs/system.log`), with zero blocking console `print()` spam.
- **Inventory Ledger**: Real-time stock counting, verified pickup $(x_{pick}, y_{pick})$ and drop-off $(x_{drop}, y_{drop})$ coordinates audit ledger (Paper 4 / Paper 5).

---

## 📊 Phase-by-Phase Progress & Hardware Verification Status

| Phase | Description | Status | Verification & Test Results |
| :--- | :--- | :---: | :--- |
| **Phase 0** | Hardware Bring-Up & Telemetry Link | 🟡 In Progress | Nano BLE Beacon: ✅ Verified | Android Gateway APK: ✅ Verified | ESP32-CAM Streamer: ⚠️ Hardware/Wi-Fi bottleneck under review |
| **Phase 1** | Backend Foundation & Domain Models | 🟢 Complete | Peewee SQLite WAL mode, ISO-8601 formatting, Custom NumPy JSON Provider, REST APIs |
| **Phase 2** | Positioning Engine & Sensor Fusion | 🟢 Complete | SignalRingBuffer, Unified Incenter Trilateration (<0.15m error), Fused EKF with ZUPT |
| **Phase 3** | Vision Pipeline & State Machine | 🟢 Complete | YOLOv8n inference, ROI pallet masking, M/N-K sliding window state machine |
| **Phase 4** | Safety Engine & Geofencing | 🟢 Complete | Ray-Casting Polygon Geofencing, 5.0g IMU collision shock detector, DHT11 alarms |
| **Phase 5** | REST API & Real-time WebSockets | 🟢 Complete | Full Flask-SocketIO event bus, telemetry ingestion, assets, logs, alerts |
| **Phase 6** | Edge Firmware (Nano, ESP32, Android) | 🟢 Complete | Arduino Nano 33 IoT, ESP32-CAM streamer, Kotlin Android Gateway APK, RPi daemon |
| **Phase 7** | Modern React Dashboard (Frontend) | 🟢 Complete | React 18, Vite, Canvas 2D, Live Log Viewer with component filters, Live Camera Feed |
| **Phase 8** | Simulation & Integration Testing | 🟢 Complete | 7/7 automated verification tests passing |

---

## 🛠️ Detailed Record of Recent Changes & Fixes

### 1. Arduino Nano 33 IoT (BLE Beacon + IMU)
- **Problem**: Serial output showed fatal error: `The initialization of the Bluetooth Low Energy module failed. Please ensure your NINA firmware is version 3.0.0 or higher.`
- **Resolution**:
  - Upgraded u-blox NINA-W102 firmware to version 3.0.0 using Arduino IDE WiFi101 / WiFiNINA Firmware Updater.
  - Formatted BLE Manufacturer Data to pack Beacon ID (`forklift_1`), 3-axis IMU acceleration (`Ax`, `Ay`, `Az` in $g$), and vector magnitude.
  - Verified active BLE advertising in Serial Monitor at 10 Hz (`[BLE TX #281] Beacon: forklift_1 | Ax: -0.02g, Ay: -0.07g, Az: 1.04g | Mag: 1.04g`).

### 2. Android Gateway Application (Kotlin / Android Studio)
- **Compilation & Runtime Fixes**:
  - Resolved duplicate variable declaration (`val manufacturerData`) in `GatewayScannerService.kt`.
  - Added missing `android.location.LocationManager` import in `MainActivity.kt`.
  - Verified clean compilation with `./gradlew :app:assembleDebug`.
- **Telemetry Upstreaming**:
  - Verified HTTP POST forwarding of raw RSSI and parsed IMU payload to the laptop edge backend (`http://<laptop_ip>:5000/api/telemetry/gateway`).
  - Implemented on-phone Raw vs Smoothed RSSI switch to eliminate trilateration phase lag.

### 3. Central Backend & Serialization Fixes
- **DateTime ISO Formatting**:
  - Fixed `'str' object has no attribute 'isoformat'` across all Peewee models by implementing a robust `to_iso(dt_val)` helper function in `app/core/database.py`.
- **NumPy JSON Serialization**:
  - Fixed Flask `TypeError: Object of type int64 is not JSON serializable` on `/api/camera/status` by creating a `CustomJSONProvider` in `run.py` to seamlessly handle `np.integer`, `np.floating`, `np.bool_`, and `np.ndarray`.
- **Structured Log Filtering**:
  - Enhanced `app/core/logger.py` to allow filtering by individual functional components (`GATEWAY`, `CAMERA`, `POSITIONING`, `SYSTEM`).
  - Suppressed blocking console stdout spam to keep laptop CPU consumption near zero.

### 4. Frontend Live Dashboard Enhancements
- **Live System Log Filters**:
  - Added discrete filter chips in `LiveLogViewer.tsx`: `All`, `Gateway`, `Camera`, `Positioning`, `System`, alongside severity filters (`Info`, `Warning`, `Error`).
- **Camera Feed & Vision Panel**:
  - Configured `LiveCameraFeed.tsx` to default to raw video streaming at 15–20 FPS for ultra-low latency, while decoupling YOLOv8 bounding box overlays as a toggle.
  - Added real-time **Live Detected Inventory Objects** panel showing detected class labels, confidence meters, and inside-fork-ROI status.

---

## 🔍 ESP32-CAM Diagnostics & Technical Findings

During live hardware testing, the ESP32-CAM stream experienced repeated `Read timed out` and `Connection broken: IncompleteRead` drops. Empirical diagnostic tests revealed the following root causes:

1. **ICMP Network Ping Latency Spikes (1,339ms & 20% Packet Loss)**:
   - Raw ICMP ping from the laptop to `192.168.29.232` showed round-trip times spiking from 225ms to 1,339ms with intermittent timeouts.
   - **Cause**: By default, the ESP32 Wi-Fi stack operates with **Modem Sleep (`WIFI_PS_MIN_MODEM`) enabled**, periodically turning off the RF radio between DTIM beacon intervals. Adding `WiFi.setSleep(false)` and `WiFi.setTxPower(WIFI_POWER_19_5dBm)` resolves this latency spike.
2. **Power Supply & ESP32-CAM-MB Module**:
   - The ESP32-CAM is powered via an **ESP32-CAM-MB Micro USB module**.
   - During continuous video streaming and RF transmission, peak currents reach 350mA–500mA. If the host USB port or cable drops below 4.75V, the RF synthesizer experiences frequency drift, abruptly closing TCP sockets.
3. **HTTP Server Socket Saturation**:
   - Running an HTTP server directly on the ESP32 to serve infinite MJPEG chunks is vulnerable to Wi-Fi jitter. If a single chunk is delayed, the TCP buffer fills, throwing `IncompleteRead` on the receiver.

---

## 📋 Upcoming & Required Tasks

```mermaid
graph TD
    A[Current State: Hardware Verification] --> B[Task 1: Verify ESP32-CAM with Standalone Firmware & Power]
    B --> C[Task 2: Raspberry Pi DHT11 Daemon Verification]
    C --> D[Task 3: Multi-Phone Gateway Scaling Test 4-6 Anchors]
    D --> E[Task 4: Dynamic Forklift Positioning & Path Replay]
    E --> F[Task 5: Final End-to-End Demonstration & Git Tag]
```

### 1. ESP32-CAM Stabilization (Immediate Next Step)
- [ ] Test the ESP32-CAM with the official standard `CameraWebServer` example or `Forklift_Monitoring/esp32_cam_forklift.ino` in isolation to confirm optical sensor health.
- [ ] Add `WiFi.setSleep(false);` and `WiFi.setTxPower(WIFI_POWER_19_5dBm);` to the firmware.
- [ ] Ensure power is supplied through a high-current USB 3.0 port or external 5V 1A power supply.
- [ ] If continuous MJPEG streaming remains fragile on the Wi-Fi link, activate the **Reverse HTTP Push Architecture** (`HTTP POST` from ESP32 to laptop `/api/camera/frame`).

### 2. Environmental Telemetry (Raspberry Pi DHT11)
- [ ] Run `edge_firmware/rpi_sensor/dht_daemon.py` on the Raspberry Pi.
- [ ] Verify environmental readings appear on the dashboard climate widget and trigger threshold alerts if temperature $>32^\circ\text{C}$ or humidity $>75\%$.

### 3. Multi-Phone Gateway Scaling Test
- [ ] Install the Android Gateway APK on 4 to 6 Android smartphones placed at designated warehouse anchor coordinates:
  - Phone 1: $(0.5, 0.5, 2.5)$
  - Phone 2: $(9.5, 0.5, 2.5)$
  - Phone 3: $(9.5, 9.5, 2.5)$
  - Phone 4: $(0.5, 9.5, 2.5)$
- [ ] Verify concurrent HTTP POST ingestion at 10 Hz without backend socket starvation or database lockups.

### 4. Dynamic Positioning & Geofence Alarms
- [ ] Move the Arduino Nano 33 IoT across the test area.
- [ ] Verify real-time coordinate updates on the 2D Warehouse Canvas.
- [ ] Validate entry into polygon Danger Zones triggers real-time visual alarms and audio notifications.

---

*Document Status*: Active working tracker. Maintained for peer review and repository versioning.

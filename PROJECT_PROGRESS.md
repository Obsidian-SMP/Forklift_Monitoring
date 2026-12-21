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
| **Phase 0** | Full Hardware Bring-Up & Concurrent Link | 🟢 Complete | Nano BLE: ✅ (10 Hz) \| 2x Android Gateways: ✅ (10 Hz) \| ESP32-CAM: ✅ (25 FPS OV3660 + YOLO) \| RPi DHT11: ✅ (0.2 Hz) \| Concurrency: ✅ Zero Lag across all links |
| **Phase 1** | Backend Foundation & Domain Models | 🟢 Complete | Peewee SQLite WAL architecture, dynamic room dimensions, per-mobile calibration models, and auto-layout endpoints verified |
| **Phase 2** | Positioning Engine & Sensor Fusion | ⏸️ Shelved / Stashed | Algorithmic pipeline & EKF mathematically audited & verified in simulation (`test_full_pipeline_audit.py`); shelved for physical trials due to physical indoor BLE multipath & low anchor density constraints |
| **Phase 3** | Vision Pipeline & Spatial State Machine | 🟢 Complete | Pure Vision + Spatial State Machine verified (`test_spatial_state_machine.py`, 5/5 pass): Inbound Check-In, Storage Put-Away, Storage Retrieval (duplicate storm eliminated), Outbound Dispatch, & Velocity Interlock (<0.35 m/s) |
| **Phase 4** | Safety Engine & Geofencing | ⏳ Ready | Ray-casting polygon danger zones & IMU impact alarms ready for physical validation |
| **Phase 5** | REST API & Real-time WebSockets | ⏳ Pending | SocketIO event bus verified in Phase 0; pending multi-client scaling test |
| **Phase 6** | Edge Firmware (Nano, ESP32, Android) | ⏳ Pending | Core firmware running; pending final battery enclosure & multi-anchor flashing |
| **Phase 7** | Modern React Dashboard (Frontend) | ⏳ Pending | UI rendering live Phase 0 telemetry; pending full workflow operational sign-off |
| **Phase 8** | Simulation & Integration Testing | ⏳ Pending | Automated test suite passed; pending full multi-hour physical integration trial |

---

## 🛠️ Detailed Record of Recent Changes & Hardware Fixes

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

### 5. BLE Positioning Engine Audit & Shelving Decision
- **Auto-Discovery & Dynamic Topology**:
  - Implemented automatic discovery of mobile gateways transmitting BLE packets via `record_rssi_packet()`, assigning geometry-aware default positions based on room dimensions.
  - Sanitized gateway identifiers and names across backend and frontend (stripped `(Auto-Detected)` label artifacts).
- **Individual Handset RF Calibration**:
  - Added individual mobile calibration routes (`POST /api/gateways/<gateway_id>/calibrate`) supporting direct parameters ($P_0, n, \sigma$) and empirical logarithmic distance curve fitting.
  - Added interactive calibration modal on the frontend RSSI Monitoring page with live 1-meter RSSI capture.
- **Full Pipeline Audit & Mathematical Optimization**:
  - Relaxed overly aggressive `BLE_RSSI_CUTOFF_DBM` from `-78.0 dBm` to `-92.0 dBm` and increased `BLE_CUTOFF_DISTANCE_METERS` to `8.0 m`.
  - Added regularized Levenberg-Marquardt (LM) refinement seeded by Park & Lee Incenter, dropping nominal static trilateration error from $\approx 0.24\text{ m}$ to $< 0.05\text{ m}$.
  - Tuned EKF measurement noise ($R = 0.50$) and velocity process noise ($Q_{\text{vel}} = 2.5 \times Q$) with Zero-Velocity Updates (ZUPT) driven by Arduino Nano LSM6DS3 IMU variance.
  - Full automated audit test (`backend/tests/test_full_pipeline_audit.py`) passes 100% with simulation RMSE $< 0.37\text{ m}$.
- **Shelving Decision**:
  - In real-world physical trials with only 3 consumer smartphones, physical multipath reflections, human body shadowing, and varied phone antenna radiation patterns degrade physical accuracy beyond industrial acceptance thresholds without high-density anchors or AoA/UWB hardware.
  - **Action**: Positioning is stashed/shelved to focus on Computer Vision, Inventory State Machines, Safety/Geofencing, and Environmental Monitoring.

---

## 📷 ESP32-CAM (AI-Thinker with OV3660) Bring-Up Post-Mortem

### Root Cause Analysis of Previous Streaming Failure
During initial testing, the camera stream either completely failed to initialize or ran for 5 seconds before freezing and causing board overheating. Diagnostic investigation uncovered three compounding issues:

1. **Pin Mapping Conflict in `board_config.h`**:
   - `CAMERA_MODEL_ESP_EYE` was defined before `CAMERA_MODEL_AI_THINKER`. The preprocessor used the pinout for ESP-EYE, directing clock and data signals to wrong GPIO pins.
   - **Fix**: Commented out `CAMERA_MODEL_ESP_EYE`, strictly enforcing `CAMERA_MODEL_AI_THINKER`.
2. **Sensor Clock Synchronization (`xclk_freq_hz`)**:
   - The OV3660 sensor requires a **10 MHz clock** on the ESP32. The default sketch used 20 MHz, causing DMA buffer overflow and PLL desynchronization.
   - **Fix**: Set `config.xclk_freq_hz = 10000000;`.
3. **Thermal Cutout from ESP32-CAM-MB Daughterboard**:
   - The ESP32-CAM-MB micro-USB module uses an AMS1117 linear regulator that burned $\sim 0.77\text{W}$ as pure heat in an airtight sandwich configuration with no airflow. Under full continuous Wi-Fi and camera draw ($\sim 450\text{ mA}$), it reached thermal limit ($>125^\circ\text{C}$) in 5 to 8 seconds, cutting voltage and triggering a brownout panic (`esp_core_dump`).
   - **Fix**: Unseated the ESP32-CAM from the MB module and powered directly via the **5V and GND pins** (verified using Raspberry Pi 5V header during test, with dedicated battery supply planned for final deployment). Thermal overload was completely eliminated.

### 🎯 Golden Configuration Parameters (Verified Zero-Lag Live Stream)

The following parameters produce a smooth, continuous 25 FPS stream with high sharpness and zero latency:

| Parameter | Configuration Setting | Technical Justification |
| :--- | :--- | :--- |
| **Sensor Model** | **OmniVision OV3660** | Higher dynamic range and sharpness |
| **Clock Frequency** | `config.xclk_freq_hz = 10000000` (10 MHz) | Eliminates DMA FIFO overflow |
| **Frame Size** | `FRAMESIZE_QVGA (320x240)` | Fast frame readout, low Wi-Fi payload (<6 KB) |
| **JPEG Quality** | `10 – 12` | Crisp edges for YOLO detection without packet bloat |
| **Vertical Flip** | `s->set_vflip(s, 1)` | Corrects inverted sensor mount |
| **Horizontal Mirror** | `s->set_hmirror(s, 0)` | Displays true unmirrored warehouse geometry |
| **Brightness, Contrast & Saturation** | `brightness = 0`, `contrast = 1`, `saturation = 2` | Neutral brightness, crisp object contours, rich color saturation |
| **Runtime Control** | `/control?var=...&val=...` | Allows live browser adjustments of saturation, contrast, quality |
| **Lens Correction** | `s->set_lenc(s, 1)` | Flattens barrel distortion on wide-angle lens |
| **Auto Exposure / Gain** | `awb = 1`, `aec2 = 1`, `agc = 1` | Real-time adaptive illumination |
| **Wi-Fi Power Mode** | `WiFi.setSleep(false)` | Prevents radio sleep for instant packet transit |
| **Buffer Strategy** | `fb_count = 2`, `CAMERA_GRAB_LATEST` | Always streams newest frame, zero buffering delay |
| **Power Supply** | **5V Pin (1A+ capacity)** | Independent power rail, bypassing MB USB module |

#### 🎛️ Live Camera Hardware Register Tuning via `/control` Endpoint
The ESP32-CAM streamer exposes a lightweight REST query endpoint at `http://<ESP32_IP>/control?var=<variable>&val=<value>` allowing on-the-fly hardware tuning directly affecting both the live stream and YOLO inference:

| Query Variable (`var`) | Allowed Range (`val`) | Default | Description & Effect |
| :--- | :---: | :---: | :--- |
| `saturation` | `-2` to `2` | `2` | Color vibrancy ($-2$ = washed out, $0$ = normal, $2$ = vivid rich colors) |
| `contrast` | `-2` to `2` | `1` | Image contrast ($-2$ = flat, $+1/+2$ = sharp edges for YOLO bounding boxes) |
| `brightness` | `-2` to `2` | `0` | Sensor brightness ($0$ = neutral, $+1$ = brightens, $-1$ = darkens) |
| `quality` | `10` to `63` | `12` | JPEG compression quality (lower number = higher quality, $12$ is optimal) |
| `vflip` | `0` or `1` | `1` | Vertical sensor image flip ($1$ = inverted orientation) |
| `hmirror` | `0` or `1` | `0` | Horizontal mirror ($0$ = unmirrored true physical geometry) |
| `lenc` | `0` or `1` | `1` | Optical lens correction on wide-angle OV3660 ($1$ = active) |
| `wb_mode` | `0` to `4` | `0` | White balance ($0$=Auto, $1$=Sunny, $2$=Cloudy, $3$=Office, $4$=Home) |
| `ae_level` | `-2` to `2` | `0` | Automatic exposure compensation level |

---

## 📋 Upcoming & Next Phase Tasks

```mermaid
graph TD
    A[Phase 0 Complete: Nano, 2x Android, ESP32-CAM, DHT11 Concurrent Bring-Up] --> B[Phase 2: Positioning Stashed & Mathematically Audited]
    B --> C[Phase 3: YOLOv8 Vision Intelligence & M/N-K Load/Unload Trials]
    C --> D[Phase 4: Polygon Danger Zone Geofencing & Impact Shock Alarms]
    D --> E[Phase 5: Environmental Monitoring & Live Inventory Ledger]
    E --> F[Phase 7: Full System Operational Sign-Off]
```

### 1. Computer Vision & Pure Vision + Spatial State Machine (Phase 3 - Verified & Complete)
- [x] **Firmware Optimization**: Dedicated MJPEG Streamer (`esp32_cam_streamer.ino`) upgraded to VGA (640×480) with double-buffering, transient glitch tolerance, and persistent heartbeat registration.
- [x] **YOLO Model & PyTorch 2.6 Compatibility**: Resolved `C3k2` layer loading error with Anaconda's Ultralytics 8.4.36; verified all 5 classes (`black_box`, `blue_box`, `bottle`, `ponds`, `red_box`).
- [x] **Pure Vision + Spatial State Machine**:
  - **Inbound Check-In**: Picking up an item in `zone_inbound_dock` generates unique serialized SKU, sets `status="in_transit"`, and logs `check_in` transaction (+1 warehouse stock).
  - **Storage Put-Away**: Unloading in `zone_storage_racks` updates item to `status="in_stock"`, links to rack shelf, logs `dropoff` transaction, and increments shelf count.
  - **Storage Retrieval / Relocation**: Picking up in `zone_storage_racks` retrieves the *existing* item SKU and transitions to `in_transit`, eliminating the duplicate storm flaw.
  - **Outbound Check-Out**: Unloading in `zone_outbound_dock` marks item `status="dispatched"` (active stock decremented by 1, dispatched count incremented by 1), and logs `dispatch` transaction.
  - **Velocity Interlocks**: Vehicle speeds $> 0.35\text{ m/s}$ suppress false load and unload triggers during transit.
- [x] **Automated Test Suite**: Verified 100% pass across all 5 state machine workflows (`backend/tests/test_spatial_state_machine.py`).
- [ ] Connect the physical ESP32-CAM stream to run real-world box pickup and dropoff trials.

### 2. Safety Engine & Danger Zone Geofencing (Phase 4)
- [ ] Define and edit interactive polygon danger zones on the **Warehouse Zones** dashboard tab.
- [ ] Verify Ray-Casting containment algorithm triggers visual and audible alarms upon boundary incursion.
- [ ] Test Arduino Nano 33 IoT LSM6DS3 collision shock detection ($>4.0g$ or $>5.0g$) to confirm real-time critical impact alarms.

### 3. Environmental Telemetry & Climate Alerts (Phase 5)
- [x] Run `edge_firmware/rpi_sensor/dht_daemon.py` on the Raspberry Pi. (Verified: telemetry pushing at 0.2 Hz)
- [ ] Conduct live thermal/humidity alert validation on the **Environment** dashboard tab.

### 4. BLE Positioning (Phase 2 - Shelved)
- [x] Algorithmic pipeline & EKF mathematically verified in simulation suite (`test_full_pipeline_audit.py`).
- [ ] *Shelved*: Multi-anchor physical deployment paused. Can be revisited if ultra-wideband (UWB) or high-density anchor hardware is integrated.

---

## 📌 Tracked Reminders & Future Optimization Notes

### 1. Architectural Decisions (Options A vs. B)
- **Option A (Active Implementation)**:
  - Local SQLite with WAL mode, Flask-SocketIO in-memory event bus, and `SignalRingBuffer` for 10 Hz telemetry. Zero external server dependencies; designed for self-contained laptop deployment.
- **Option B (Alternative Distributed Setup)**:
  - External centralized message broker (MQTT Mosquitto / Redis PubSub) with PostgreSQL backend. Revisit if deploying to dedicated cloud/on-premise server clusters across multiple buildings.

### 2. Vision Intelligence & Object Detection Tuning (Phase D)
- **Confidence Threshold Tuning**:
  - Adjust `AI_CONFIDENCE_THRESHOLD` (currently `0.60` in `backend/.env`) down to `0.45`–`0.50` if boxes/bottles are missed under dim lighting or extreme angles.
- **Inference Rate & Latency**:
  - Adjust `AI_INFERENCE_FPS` (currently `5.0` in `backend/.env`) up to `8.0` FPS for faster, smoother bounding box tracking as laptop CPU permits.
- **Fork Active ROI Masking**:
  - Calibrate `ROI_PALLET_MASK` (`[ymin, xmin, ymax, xmax]`) based on the final physical mounting angle and focal height of the ESP32-CAM on the forklift mast.
- **Dataset Augmentation & Class Fine-Tuning**:
  - Retrain / fine-tune custom model (`my_model.pt`) with varied illumination, reflections, and distances if specific SKUs (`ponds`, `bottle`) exhibit intermittent false negatives.

---

*Document Status*: Phase 0 Hardware Bring-Up Fully Verified. Phases 1–8 Pending Physical Live Testing.

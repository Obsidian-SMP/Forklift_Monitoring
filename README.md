# 🏭 Warehouse IoT & Forklift Tracking System (Revised Version)

> **High-Performance Autonomous Edge Computing Platform for Industrial Warehouses**  
> A clean-slate, research-grounded warehouse management and safety platform featuring real-time BLE & IMU sensor fusion, YOLOv8 vision intelligence with ROI pallet masking, $M/N-K$ load/unload state machines, interactive polygon danger zones, and in-dashboard live telemetry logging.

---

## 📑 Table of Contents
1. [Architectural Overview](#-architectural-overview)
2. [Research Papers & Theoretical Grounding](#-research-papers--theoretical-grounding)
3. [Technology Stack](#-technology-stack)
4. [Repository Structure](#-repository-structure)
5. [Quickstart Guide](#-quickstart-guide)
   - [Central Edge Backend](#1-central-edge-backend)
   - [Modern React Dashboard](#2-modern-react-dashboard)
   - [Edge Hardware & Firmware](#3-edge-hardware--firmware)
6. [Core System Engines](#-core-system-engines)
   - [Positioning & Sensor Fusion Engine](#positioning--sensor-fusion-engine)
   - [Vision & Load State Machine](#vision--load-state-machine)
   - [Safety & Polygon Geofence Engine](#safety--polygon-geofence-engine)
   - [In-Dashboard Observability & Logging](#in-dashboard-observability--logging)
7. [REST API & WebSocket Specifications](#-rest-api--websocket-specifications)
8. [Hardware Bring-Up & Troubleshooting Guide](#-hardware-bring-up--troubleshooting-guide)

---

## 🏛️ Architectural Overview

The system operates on an **In-Memory Central Relay Architecture** where a central laptop acts as the high-throughput edge processing hub, decoupling microcontroller edge sensors from web client demands.

```mermaid
graph TD
    subgraph EdgeHardware [Physical Edge Hardware]
        Nano[Arduino Nano 33 IoT<br/>Forklift Beacon + LSM6DS3 IMU] -->|BLE Adv Packets 10 Hz| PhoneGW[Android Phone Gateways<br/>Perimeter Anchors]
        PhoneGW -->|HTTP POST JSON| BackendAPI[Central Laptop Backend<br/>Flask + SocketIO :5000]
        
        ESP32[ESP32-CAM<br/>AI-Thinker CIF Streamer] -->|MJPEG Stream :80| CamConsumer[In-Memory Camera Relay<br/>app/services/camera_stream.py]
        
        RPi[Raspberry Pi 4<br/>DHT11 Environmental Sensor] -->|HTTP POST :5000| BackendAPI
    end

    subgraph LaptopBackend [Central Processing Station]
        BackendAPI --> SigBuf[(SignalRingBuffer<br/>Thread-Safe RAM Buffer)]
        SigBuf --> PosEngine[Positioning Coordinator<br/>5 Hz Background Daemon]
        PosEngine --> Trilat[Unified Incenter Trilateration<br/>Park & Lee IEEE 2021]
        Trilat --> EKF[Fused Extended Kalman Filter<br/>IMU ZUPT Correction]
        EKF --> SafetyEngine[Safety & Geofencing<br/>Ray-Casting Point-in-Polygon]
        
        CamConsumer --> YOLO[YOLOv8 Object Detector<br/>ROI Pallet Masking]
        YOLO --> StateMachine[M/N-K Decision State Machine<br/>Zhao et al. IEEE JIOT 2020]
        StateMachine --> InvLedger[(Peewee SQLite DB<br/>WAL Mode + ISO-8601)]
    end

    subgraph FrontendWeb [React 18 Dashboard :3000]
        BackendAPI -->|WebSocket Events| LiveUI[Modern Dashboard Shell]
        LiveUI --> Canvas2D[Interactive Warehouse 2D Canvas<br/>60 FPS Lerp Smoothing]
        LiveUI --> LiveFeed[Live Video Stream & Detection Cards]
        LiveUI --> LogTerminal[Real-time In-Dashboard Log Terminal]
        LiveUI --> AlertDrawer[Safety Alerts & Collision Alarms]
    end
```

---

## 🔬 Research Papers & Theoretical Grounding

This project directly implements the mathematical formulations and state machines from 5 landmark academic papers:

1. **Park & Lee (IEEE 2021)**: *Unified Incenter Trilateration for Indoor Localization*
   - Replaces collinear matrix-inversion singularity failures with geometric incenter weighting of intersecting distance circles, ensuring guaranteed convergence.
2. **Kereyev et al. (IEEE 2021)**: *Extended Kalman Filter with Zero-Velocity Update (ZUPT)*
   - Fuses high-frequency IMU linear acceleration ($a_x, a_y, a_z$) with noisy RSSI-derived coordinates, clamping drift whenever stationary acceleration variance drops below $\sigma_{thresh}$.
3. **Zhao et al. (IEEE JIOT 2020)**: *$M/N-K$ Sliding Window Decision Model for Industrial Asset State Classification*
   - Requires $M$ detections out of $N$ consecutive camera frames to enter the `carrying` state, and $K$ consecutive negative frames to confirm `unload`, eliminating false-positive inventory duplicate storms.
4. **Pallet & Fork ROI Masking (Paper 3)**:
   - Bounds computer vision inference to an adaptive Region of Interest (ROI) polygon surrounding the forklift tines, ignoring background warehouse clutter and stationary racks.
5. **Geospatial Stock Audit Ledger (Paper 4 / Paper 5)**:
   - Automatically commits exact coordinate tuples $(x_{pick}, y_{pick})$ and $(x_{drop}, y_{drop})$ to an immutable SQLite audit trail upon load state transitions.

---

## 💻 Technology Stack

### Backend & Edge Server
- **Language**: Python 3.11+
- **Web & Socket Framework**: Flask 3.0, Flask-SocketIO 5.3, Werkzeug, Simple-WebSocket
- **Database & ORM**: Peewee ORM with SQLite in **WAL (Write-Ahead Logging)** mode, 64MB cache, and 10s busy timeout
- **Computer Vision & AI**: Ultralytics YOLOv8n, OpenCV (`cv2`), NumPy
- **Scientific Computing**: SciPy, FilterPy

### Frontend Dashboard
- **Framework**: React 18 with TypeScript
- **Bundler & Dev Server**: Vite 5
- **Styling**: Tailwind CSS, PostCSS, Lucide Icons
- **Real-Time Client**: Socket.IO Client 4.8, Axios

### Edge Devices & Microcontrollers
- **Forklift Beacon**: Arduino Nano 33 IoT (Arm Cortex-M0+ ATSAMD21G18 with u-blox NINA-W102 BLE module and LSM6DS3 6-axis IMU)
- **Vision Streamer**: AI-Thinker ESP32-CAM (Dual-core Xtensa 32-bit LX6, OV2640 / OV3660 camera sensor, 4MB PSRAM)
- **Perimeter Anchors**: Android Smartphones (Android 8.0+ / API 26–34, Kotlin, Android BLE Scanner API)
- **Climate Monitor**: Raspberry Pi 4 Model B (Linux, Adafruit DHT11 sensor library, Python daemon)

---

## 📂 Repository Structure

```text
Revised_Version/
├── PROJECT_PROGRESS.md           # Master development tracker, hardware status & roadmap
├── README.md                     # Comprehensive project documentation (this file)
├── .gitignore                    # Optimized ignore rules for Python, Node, Android, and DB
│
├── backend/                      # Central Laptop Edge Processing Server
│   ├── run.py                    # Server entrypoint, CustomJSONProvider & SocketIO bootstrap
│   ├── requirements.txt          # Python dependency specifications
│   ├── yolov8n.pt                # YOLOv8 pre-trained model weights
│   ├── warehouse_iot_revised.db  # SQLite database (WAL mode)
│   ├── app/
│   │   ├── api/                  # REST API Blueprints (telemetry, forklift, zone, inventory, logs)
│   │   ├── core/                 # Config, database initialization, structured logger
│   │   ├── models/               # Peewee domain models (Zone, Forklift, Item, Alert, Sensor)
│   │   ├── positioning/          # SignalRingBuffer, Incenter Trilateration, Fused EKF
│   │   ├── safety/               # Ray-Casting Point-in-Polygon Geofence, 5.0g Impact Detector
│   │   ├── services/             # CameraStreamRelay in-memory buffer
│   │   └── vision/               # YOLOv8 worker, M/N-K Load State Machine
│   ├── logs/                     # Rotating file logs (system.log)
│   └── tests/                    # Automated unit, system, and hardware telemetry test suites
│
├── frontend/                     # Modern React 18 + Vite Web Dashboard
│   ├── package.json              # NPM dependencies & scripts
│   ├── vite.config.ts            # Vite proxy configuration to backend port 5000
│   └── src/
│       ├── App.tsx               # Dashboard shell with responsive navigation
│       ├── components/           # UI widgets (WarehouseCanvas, LiveCameraFeed, LiveLogViewer)
│       ├── services/             # Socket.IO & Axios API clients
│       └── types/                # TypeScript domain type definitions
│
└── edge_firmware/                # Firmware & mobile applications
    ├── README.md                 # Edge hardware wiring & setup guide
    ├── arduino_nano/             # Arduino Nano 33 IoT BLE + IMU firmware (.ino)
    ├── esp32_cam/                # ESP32-CAM low-latency streamer (.ino)
    ├── rpi_sensor/               # Raspberry Pi DHT11 Python daemon
    └── android_gateway/          # Android Studio Kotlin Gateway APK project
```

---

## 🚀 Quickstart Guide

### 1. Central Edge Backend

```powershell
# Navigate to the backend directory
cd d:\sam\Projects\Major_Project\Project\Revised_Version\backend

# (Optional) Create and activate a Python virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# Install required dependencies
pip install -r requirements.txt

# Start the edge server
python run.py
```
*The server will boot on `http://0.0.0.0:5000` with the SQLite database seeded and daemons active.*

### 2. Modern React Dashboard

```powershell
# Navigate to the frontend directory
cd d:\sam\Projects\Major_Project\Project\Revised_Version\frontend

# Install dependencies (only required once)
npm install

# Start the Vite development server
npm run dev
```
*Open `http://localhost:3000` in your browser to view the live dashboard.*

### 3. Edge Hardware & Firmware

Detailed setup guides for each microcontroller are provided in [edge_firmware/README.md](file:///d:/sam/Projects/Major_Project/Project/Revised_Version/edge_firmware/README.md).

1. **Arduino Nano 33 IoT**: Open `edge_firmware/arduino_nano/ble_beacon_imu/ble_beacon_imu.ino` in Arduino IDE, select board `Arduino NANO 33 IoT`, and upload via USB.
2. **Android Gateway**: Open `edge_firmware/android_gateway` in Android Studio, install the APK on an Android smartphone, configure the Laptop IP (`http://<LAPTOP_IP>:5000`), and tap **Start Scanner**.
3. **ESP32-CAM**: Open `edge_firmware/esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino`, select board `AI Thinker ESP32-CAM`, set partition scheme to `Huge APP (3MB)`, and flash via an ESP32-CAM-MB module.

---

## ⚙️ Core System Engines

### Positioning & Sensor Fusion Engine
- **In-Memory Ring Buffer (`signal_buffer.py`)**: Thread-safe ingestion of high-speed RSSI packets ($10\text{ Hz}$) from perimeter phone gateways.
- **Trilateration (`trilateration.py`)**: Computes initial $(x, y)$ coordinate fixes using geometric incenter weighting.
- **Extended Kalman Filter (`ekf.py`)**: State vector $\mathbf{x} = [x, y, v_x, v_y]^T$. Fuses trilateration measurements with linear acceleration from the forklift's LSM6DS3 accelerometer. Applies a Zero-Velocity Update (ZUPT) when $|a| \approx 1.0g$ and variance is near zero.

### Vision & Load State Machine
- **YOLOv8 Worker (`yolo_worker.py`)**: Ingests video frames from the in-memory RAM relay at 5 FPS on CPU.
- **ROI Pallet Masking**: Restricts classification to the fork elevation zone, preventing background objects from triggering false detections.
- **$M/N-K$ State Machine (`load_state_machine.py`)**:
  - `idle` $\rightarrow$ `carrying`: Requires $\ge M$ detections in a window of $N$ frames (default: $3/5$).
  - `carrying` $\rightarrow$ `idle`: Requires $K$ consecutive empty frames (default: $5$).
  - Updates the inventory item status, records transaction coordinate logs, and snaps proof photos stored in `backend/uploads/inventory/`.

### Safety & Polygon Geofence Engine
- **Ray-Casting Point-in-Polygon (`geofence.py`)**: Evaluates forklift coordinates against arbitrary polygons defined on the 2D canvas. Emits critical alerts on breach.
- **Vibration & Collision Detector (`impact_detector.py`)**: Evaluates the acceleration vector magnitude $|a| = \sqrt{a_x^2 + a_y^2 + a_z^2}$. Triggers instant collision alerts if shock exceeds $5.0g$.

### In-Dashboard Observability & Logging
- Built to satisfy high industrial audit standards without blocking the CPU.
- Emits structured events over WebSockets to `LiveLogViewer.tsx` with instant component-level filtering (`GATEWAY`, `CAMERA`, `POSITIONING`, `SYSTEM`).
- Maintains an in-memory ring buffer of 1,000 log events while archiving to `logs/system.log`.

---

## 📡 REST API & WebSocket Specifications

### Key REST Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/telemetry/gateway` | Ingests RSSI and IMU acceleration from Android phone gateways |
| `POST` | `/api/telemetry/dht` | Ingests ambient temperature and humidity from Raspberry Pi |
| `GET` | `/api/forklift/status` | Current forklift state, battery, coordinates, and loaded SKU |
| `GET` | `/api/forklift/history` | Coordinate breadcrumbs for path replay |
| `GET` | `/api/zones` | Fetches all persisted polygon geofence zones |
| `POST` | `/api/zones` | Creates or updates an arbitrary polygon danger/storage zone |
| `GET` | `/api/inventory` | Real-time catalog of all warehouse stock items |
| `GET` | `/api/inventory/transactions` | Immutable audit trail with pickup/drop-off coordinates |
| `GET` | `/api/camera/stream` | Multi-client MJPEG video stream served from laptop RAM |
| `GET` | `/api/camera/status` | Camera connectivity, active YOLO model, and detected objects |
| `GET` | `/api/logs` | Query in-memory system event ring buffer |
| `GET` | `/api/health` | Comprehensive server health, uptime, and engine status |

### Real-Time WebSocket Events

- `forklift_position`: Emitted at 5 Hz with smoothed $(x, y)$, heading, velocity, and current zone.
- `camera_detections`: Emitted upon each vision frame with detected bounding boxes, confidence, and ROI status.
- `system_log`: Broadcasts new structured log messages to the dashboard terminal.
- `safety_alert`: Instant critical push notification upon zone breaches, shocks $>5.0g$, or climate excursions.

---

## 🛠️ Hardware Bring-Up & Troubleshooting Guide

### 1. ESP32-CAM Wi-Fi Latency & Socket Dropouts
- **Symptom**: `Read timed out` or `ChunkedEncodingError: IncompleteRead` in backend logs.
- **Diagnosis**: ICMP ping to the ESP32 reveals latency spikes up to $1,339\text{ ms}$ caused by Wi-Fi Modem Sleep.
- **Fix**:
  1. Add `WiFi.setSleep(false);` and `WiFi.setTxPower(WIFI_POWER_19_5dBm);` in `setup()`.
  2. Ensure power is supplied via a dedicated 5V 1A adapter or high-power USB 3.0 port. Low voltage from USB hubs causes the RF synthesizer to drop packets.
  3. Set resolution to `FRAMESIZE_CIF` (400x296) with `config.jpeg_quality = 14` to keep frames under 8 KB.

### 2. Arduino Nano 33 IoT BLE Initialization Failure
- **Symptom**: `The initialization of the Bluetooth Low Energy module failed.`
- **Fix**: Use the Arduino IDE **WiFi101 / WiFiNINA Firmware Updater** tool to flash the u-blox NINA firmware to version **3.0.0** or higher.

### 3. Android Gateway BLE Scanning Issues
- **Symptom**: App compiles but does not discover the forklift beacon.
- **Fix**: Ensure Android Location Services (GPS) are turned **ON** in phone settings. Android BLE scanning requires fine location permissions to return manufacturer data.

---

## 📄 License & Attribution

Developed for academic and industrial research in warehouse automation and edge computing.  
All algorithmic citations reference published IEEE and ACM literature as documented above.


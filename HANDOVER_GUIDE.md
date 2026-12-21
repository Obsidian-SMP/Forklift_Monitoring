# Warehouse IoT & Forklift Management System — Handover & Run Guide

Complete step-by-step guide to set up, configure IP addresses, flash edge devices, and run every component of the **Revised Version** from scratch on any laptop and Wi-Fi network.

---

## 1. Architecture & Ports Overview

| Component | Location | Default Port / Rate | Talks To |
| :--- | :--- | :--- | :--- |
| **Central Backend (Flask + Socket.IO + YOLO)** | `backend/run.py` | TCP `5000` | Pulls video from ESP32-CAM; receives HTTP POSTs from RPi DHT & Android gateways; serves React UI |
| **Frontend Dashboard (React 18 + Vite)** | `frontend/` | TCP `8081` | Connects to backend REST API & WebSockets (`http://<LAPTOP_IP>:5000`) |
| **ESP32-CAM (OV3660 Streamer)** | `edge_firmware/esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino` | TCP `80` (MJPEG) | Auto-registers with backend `POST/GET http://<LAPTOP_IP>:5000/api/camera/register` |
| **Raspberry Pi DHT11 Daemon** | `edge_firmware/rpi_sensor/dht_daemon.py` | 0.2 Hz (every 5s) | POSTs to `http://<LAPTOP_IP>:5000/api/telemetry/dht` |
| **Arduino Nano 33 IoT (BLE + IMU)** | `edge_firmware/arduino_nano/ble_beacon_imu/ble_beacon_imu.ino` | 10 Hz BLE adv. | Broadcasts `forklift_1` + accelerometer payload over BLE (no Wi-Fi / IP needed) |
| **Android BLE Gateways** *(optional / shelved Phase 2)* | `edge_firmware/android_gateway/` | ~10 Hz HTTP | POSTs RSSI + IMU to `http://<LAPTOP_IP>:5000/api/telemetry/gateway` |

> **Important:** All Wi-Fi devices (laptop, ESP32-CAM, Raspberry Pi, Android phones) **must be on the same local Wi-Fi network** (with AP/client isolation disabled).

---

## 2. Master IP & Configuration Checklist

Whenever you move to a **new laptop**, **new Wi-Fi router**, or **new network**, find your laptop's LAN IPv4 address first:

- **Windows:** `ipconfig` → copy **IPv4 Address** under *Wireless LAN adapter Wi-Fi* (e.g., `192.168.29.217`)
- **Linux / macOS:** `ip a` or `ifconfig`

Then update these exact locations:

| # | File / Place | Setting | Value to Put | Required? |
| :---: | :--- | :--- | :--- | :---: |
| **1** | [`backend/.env`](backend/.env) | `ESP32_STREAM_URL` | `http://<ESP32_IP>` *(leave blank `""` to rely on ESP32 auto-registration)* | **Yes** |
| **2** | [`edge_firmware/esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino`](edge_firmware/esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino) (lines 25–31) | `WIFI_SSID`, `WIFI_PASSWORD`, `LAPTOP_IP`, `LAPTOP_PORT` | Your Wi-Fi credentials & `<LAPTOP_IP>` (port `5000`) — **re-flash after editing** | **Yes** |
| **3** | **Raspberry Pi DHT daemon CLI** ([`edge_firmware/rpi_sensor/dht_daemon.py`](edge_firmware/rpi_sensor/dht_daemon.py)) | `--laptop-ip` (or default on line 99) | Pass `--laptop-ip <LAPTOP_IP>` when starting (no code edit required) | **Yes** |
| **4** | **Frontend** ([`frontend/vite.config.ts`](frontend/vite.config.ts)) | Auto-detected LAN IP (ignores `169.254.*`) | Usually **no edit needed**. To override manually, create `Revised_Version/.env` with `SERVER_IP=<LAPTOP_IP>`, `SERVER_PORT=5000`, `VITE_PORT=8081` | Optional |
| **5** | **Android Gateway App UI** *(only if testing BLE positioning)* | Laptop IP & Port fields in app | Enter `<LAPTOP_IP>` and `5000` inside the app (defaults in `SettingsManager.kt` line 22 & `MainActivity.kt` line 211 are `192.168.1.50`) | Optional |
| **6** | [`backend/app/vision/yolo_worker.py`](backend/app/vision/yolo_worker.py) (lines 16–29) | `CONDA_SITE_PACKAGES` env var | Auto-detects `~/anaconda3` or `~/miniconda3` site-packages (no hardcoded user path). Set `CONDA_SITE_PACKAGES` only if your Ultralytics `>=8.3.0` env lives elsewhere | Optional |
| **7** | [`frontend/src/pages/ForkliftMonitor.tsx`](frontend/src/pages/ForkliftMonitor.tsx) (line 475) | Tip banner text | Cosmetic text showing `http://192.168.29.232/` — safe to leave or update to match your ESP32 IP | Cosmetic |

> **Security & Repo Notes Before Handover / Git Push:**
> - `backend/my_model.pt` (5.14 MB custom model) **is tracked** in git via the `!backend/my_model.pt` exception in `.gitignore`, so it comes included with a clone. Stock `yolov8n.pt` stays ignored.
> - `backend/.env` is currently tracked by git — be careful not to commit production secrets.
> - `esp32_cam_streamer.ino` currently contains hardcoded Wi-Fi credentials (`WIFI_SSID` / `WIFI_PASSWORD`). Replace them with placeholders before pushing to a public repository.

---

## 3. Prerequisites & First-Time Setup

### A. Central Laptop (Windows / Linux)
- **Python 3.10–3.12** (Anaconda recommended if using existing YOLO11 model — requires `ultralytics>=8.3.0` for `C3k2` layer support).
- **Node.js 18+** and `npm`.
- **Windows Firewall:** Allow inbound **TCP port `5000`** on your Private network profile so the ESP32-CAM, Raspberry Pi, and Android phones can reach the backend.
- **Model file:** Place `my_model.pt` inside `Revised_Version/backend/` (or update `YOLO_MODEL_PATH` in `backend/.env`).

### B. Install Backend Dependencies
```bash
cd Revised_Version/backend
pip install -r requirements.txt
pip install "ultralytics>=8.3.0"   # Required for my_model.pt (C3k2 architecture)
```
> If `backend/.env` does not exist, copy `backend/.env.example` to `backend/.env` and fill in `ESP32_STREAM_URL`.

### C. Install Frontend Dependencies
```bash
cd Revised_Version/frontend
npm install
```

### D. Raspberry Pi (DHT11)
```bash
pip3 install requests adafruit-circuitpython-dht
```

---

## 4. Exact Startup Order (Every Session)

Run each component in its own terminal window in this order:

### Step 1 — Start the Central Backend Server (Port `5000`)
```bash
cd Revised_Version/backend
python run.py
```
Wait until you see the startup banner (`Backend running on: http://0.0.0.0:5000`).  
- The SQLite WAL database (`warehouse_iot_revised.db`) is created and seeded automatically on first run with:
  - Forklift: `forklift_1`
  - Zones: `zone_inbound_dock`, `zone_storage_racks`, `zone_outbound_dock`, `zone_danger_vault`
- Note: Terminal output only prints `WARNING` / `ERROR` to avoid console lag. Watch live events in the dashboard **System Logs** tab or in `backend/logs/system.log`.
- Verify YOLO loaded cleanly by checking `backend/logs/system.log` for:
  ```text
  YOLO model loaded with 5 classes: ['black_box', 'blue_box', 'bottle', 'ponds', 'red_box']
  ```

### Step 2 — Start the Frontend Dashboard (Port `8081`)
```bash
cd Revised_Version/frontend
npm run dev
```
Open the URL printed by Vite (default: `http://localhost:8081/` or `http://<LAPTOP_IP>:8081/`).
> **Note:** `backend/run.py` prints `http://localhost:3000` in its startup banner (legacy text), but Vite actually serves on **port `8081`**. Also verify your terminal output says `Backend API: http://<LAPTOP_LAN_IP>:5000/api` (not a `169.254.*` virtual adapter IP).

### Step 3 — Start the Raspberry Pi DHT11 Telemetry Daemon
On the Raspberry Pi (replace `<LAPTOP_IP>` with your laptop's IPv4):
```bash
cd Revised_Version/edge_firmware/rpi_sensor
python3 dht_daemon.py --laptop-ip <LAPTOP_IP> --port 5000 --pin 4
```
- **Different GPIO pin?** Change `--pin 4` to your actual wiring (e.g., `--pin 21`).
- **No physical DHT11 connected (demo/testing)?** Add `--simulate` to send synthetic room data:
  ```bash
  python3 dht_daemon.py --laptop-ip <LAPTOP_IP> --port 5000 --simulate
  ```
- Expected output every 5 seconds: `TX OK -> Temp: 24.1°C, Humidity: 53.0%`

### Step 4 — Power On the ESP32-CAM
1. Power the AI-Thinker ESP32-CAM directly via its **5V & GND pins** (1A+ supply). **Do not** stream continuously through the ESP32-CAM-MB USB board (it overheats and browns out).
2. If you flashed it with the right `WIFI_SSID`, `WIFI_PASSWORD`, and `LAPTOP_IP`, it will automatically:
   - Connect to Wi-Fi and start its MJPEG server on **Port 80** (`http://<ESP32_IP>/`)
   - Auto-register with `http://<LAPTOP_IP>:5000/api/camera/register?ip=<ESP32_IP>`
   - Retry registration in its 15-second heartbeat if the backend was started after the camera.
3. Open **Forklift Monitor** (`/forklifts`) on the dashboard.
   - **Important:** Do **not** keep `http://<ESP32_IP>/` open directly in another browser tab while using the backend relay — the ESP32-CAM only handles **1 HTTP stream client at a time**. Use the dashboard's **AI Annotated** or **Raw Relay** mode instead (or click **Direct Hardware** only for quick debugging).

### Step 5 — Power On Arduino Nano 33 IoT *(Optional for Vision-Only Testing)*
- Simply power via USB or battery. It immediately advertises BLE beacon `forklift_1` with packed LSM6DS3 acceleration data at 10 Hz. No IP configuration required.

### Step 6 — Start Android BLE Gateways *(Optional — Phase 2 Positioning is Shelved)*
1. Open the **Warehouse Gateway** app on each phone.
2. Enter:
   - Anchor ID: `phone_1`, `phone_2`, `phone_3`, ...
   - Laptop IP: `<LAPTOP_IP>`, Port: `5000`
   - Target Beacon: `forklift_1`
   - Mode: `Live Raw RSSI`
3. Tap **START GATEWAY SCANNER**.

---

## 5. Flashing Firmware (Only If Changing Code / Wi-Fi / New Hardware)

### ESP32-CAM (`esp32_cam_streamer.ino`)
1. Open `Revised_Version/edge_firmware/esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino` in Arduino IDE.
2. Edit lines 25–34:
   - `WIFI_SSID` / `WIFI_PASSWORD`
   - `LAPTOP_IP` / `LAPTOP_PORT` (`5000`)
   - `FORKLIFT_ID` (default `"forklift_1"`)
3. Board settings:
   - Board: **AI Thinker ESP32-CAM**
   - CPU Frequency: **240 MHz**
   - Partition Scheme: **Huge APP (3MB No OTA / 1MB SPIFFS)**
4. Flash via ESP32-CAM-MB (or FTDI adapter), open Serial Monitor at `115200` baud to verify its assigned IP and `[Backend] Auto-registration succeeded (HTTP 200)`.
5. Unseat from the MB board and power via clean **5V / GND** pins for continuous streaming.

*(Optional runtime camera tuning: hit `http://<ESP32_IP>/control?var=<name>&val=<value>` — e.g., `saturation=2`, `contrast=1`, `brightness=0`, `quality=14`, `framesize=8` for VGA / `5` for QVGA, `vflip=1`, `hmirror=0`.)*

### Arduino Nano 33 IoT (`ble_beacon_imu.ino`)
1. Open `Revised_Version/edge_firmware/arduino_nano/ble_beacon_imu/ble_beacon_imu.ino` in Arduino IDE.
2. Install libraries: `ArduinoBLE`, `Arduino_LSM6DS3`.
3. Select Board: **Arduino NANO 33 IoT** and flash via USB.
4. *(If BLE fails to start, update u-blox NINA-W102 firmware to v3.0.0+ via Arduino IDE Firmware Updater.)*

### Android Gateway APK (`edge_firmware/android_gateway/`)
1. Open `Revised_Version/edge_firmware/android_gateway` in Android Studio (Gradle Sync uses AGP 8.2.2, Kotlin 1.9.22).
2. Always edit Kotlin files under **`app/src/main/java/com/warehouse/iot/gateway/`** (the duplicate `.kt` files at the root of `android_gateway/` are legacy copies).
3. Build via **Build → Build APK(s)** or run `./gradlew :app:assembleDebug`.

---

## 6. Key Backend Environment Settings (`backend/.env`)

```ini
HOST=0.0.0.0
PORT=5000
DEBUG=False
SECRET_KEY=warehouse-iot-secret-key-laptop
CORS_ORIGINS=*

# ESP32-CAM Target Stream URL (auto-updated when camera hits /api/camera/register)
ESP32_STREAM_URL=http://192.168.29.232

# Computer Vision & YOLO Settings
YOLO_MODEL_PATH=my_model.pt
AI_CONFIDENCE_THRESHOLD=0.60   # Lower to 0.45-0.50 if items miss in dim lighting
AI_IOU_THRESHOLD=0.45
AI_INFERENCE_FPS=5.0           # Raise to 8.0 if laptop CPU has headroom

# Positioning Engine (Shelved Phase 2)
BLE_TX_POWER_1M=-69.2
BLE_PATH_LOSS_EXPONENT=2.0
RSSI_MAX_AGE_SECONDS=1.5
BLE_RSSI_CUTOFF_DBM=-92.0
BLE_CUTOFF_DISTANCE_METERS=8.0
POSITIONING_INTERVAL_SECONDS=0.2
EKF_PROCESS_NOISE=0.50
EKF_MEASUREMENT_NOISE=0.50
WAREHOUSE_WIDTH_METERS=5.0
WAREHOUSE_LENGTH_METERS=5.0
```

> Active Fork ROI mask (`ROI_PALLET_MASK = [0.35, 0.05, 1.0, 0.95]`) and load/unload M/N-K window (`LOAD_WINDOW_N=5`, `LOAD_THRESHOLD_M=3`, `UNLOAD_WINDOW_K=5`) can also be tuned in [`backend/app/core/config.py`](backend/app/core/config.py) or via `.env`.

---

## 7. Quick Verification & Automated Tests

Run from `Revised_Version/backend`:

```bash
# Verify Pure Vision + Spatial State Machine (5/5 should pass)
python -m unittest tests/test_spatial_state_machine.py

# Verify BLE/EKF simulation pipeline (shelved Phase 2)
python tests/test_full_pipeline_audit.py
```

### Live Endpoints to Sanity-Check in Browser / `curl`
- Camera status & latest YOLO detections: `http://localhost:5000/api/camera/status`
- Live annotated MJPEG stream: `http://localhost:5000/api/camera/stream?annotate=true`
- Inventory tally by zone/status: `http://localhost:5000/api/inventory/tally`
- Alert statistics: `http://localhost:5000/api/alerts/statistics`
- ESP32-CAM health check: `http://<ESP32_IP>/status`

---

## 8. Common Troubleshooting

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| **`Can't get attribute 'C3k2'`** when loading `my_model.pt` | Installed `ultralytics` is older than `8.3.0` | Upgrade `ultralytics>=8.3.0` (or set `CONDA_SITE_PACKAGES` to a Conda env that has it) |
| **Backend logs keep showing `Connecting to ESP32 stream: http://...:81/stream`** | Old backend process still running before Port 80 fix, or wrong port | Stop all `python run.py` processes and restart `python run.py` (Port 80 `/` is now probed first) |
| **Stream works at `http://<ESP32_IP>/` in browser but not in dashboard** | ESP32-CAM only allows 1 active HTTP stream client | Close the direct browser tab so the backend relay can claim the camera, then refresh **Forklift Monitor** |
| **Frontend can't reach backend (`ERR_CONNECTION_REFUSED` / wrong IP)** | Vite picked a virtual adapter or backend isn't running | Check Vite console `Backend API:` URL; if wrong, create `Revised_Version/.env` with `SERVER_IP=<LAPTOP_IP>` |
| **RPi DHT / Android gateway gets connection timeout** | Windows Firewall blocking port `5000` or AP isolation on Wi-Fi | Add inbound TCP rule for port `5000` on Windows Firewall; disable guest/client isolation |
| **ESP32-CAM freezes after 5–8 seconds or resets** | Powered via ESP32-CAM-MB micro-USB board (thermal brownout) | Remove from MB board and power directly via `5V` & `GND` pins (1A+ regulated supply) |
| **Active `/forklifts` route doesn't reflect edits** | Editing `ForkliftMonitoring.tsx` (legacy page) instead of `ForkliftMonitor.tsx` | Route `/forklifts` in `frontend/src/App.tsx` renders **`ForkliftMonitor.tsx`** |

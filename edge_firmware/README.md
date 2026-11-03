# 📡 Edge Firmware & Hardware Setup Guide

> Comprehensive instructions for deploying the 4 edge nodes in the Warehouse IoT system.

---

## 1. 📷 ESP32-CAM (AI-Thinker with OV3660) Video Streamer
- **File**: `esp32_cam/esp32_cam_streamer/esp32_cam_streamer.ino`
- **Role**: Dedicated low-latency MJPEG video streaming server running on Port 80.
- **Key Hardware & Firmware Calibrations**:
  - **Power Delivery**: Must be powered via external **5V & GND pins** (1A+ capacity). Do NOT stream continuously using the ESP32-CAM-MB micro-USB module, as its AMS1117 regulator hits thermal cutout (>125°C) within 5–8 seconds under streaming loads.
  - **Clock Frequency**: Configured to **10 MHz** (`config.xclk_freq_hz = 10000000`). Essential for OV3660 to prevent DMA FIFO buffer overflows.
  - **Resolution & Frame Rate**: Set to **QVGA (320x240)** with JPEG Quality 12, delivering ultra-smooth 25 FPS stream with <50ms latency.
  - **Color & Lens Tuning**: Pre-configured with Vertical Flip (`vflip = 1`), True Geometry (`hmirror = 0`), Lens Correction (`lenc = 1`), and calibrated brightness/saturation.
  - **Wi-Fi Power Mode**: Disabled Wi-Fi modem sleep (`WiFi.setSleep(false)`) to guarantee zero-lag live packets.
- **Setup**:
  1. Open `esp32_cam_streamer/esp32_cam_streamer.ino` in Arduino IDE.
  2. Select Board: **AI Thinker ESP32-CAM** (CPU Frequency: 240MHz, Partition Scheme: Huge APP 3MB).
  3. Ensure in `board_config.h` that ONLY `#define CAMERA_MODEL_AI_THINKER` is active.
  4. Flash firmware. Once uploaded, unseat from the MB programmer and connect to clean 5V/GND power.
  5. Open Serial Monitor or inspect router DHCP for assigned IP (e.g., `http://192.168.29.232`).

---

## 2. 🧭 Arduino Nano 33 IoT (BLE Beacon + IMU Vibration)
- **File**: `arduino_nano/ble_beacon_imu.ino`
- **Role**: Forklift tracking beacon and real-time collision/vibration monitor.
- **Key Architectural Fix**:
  - **Solved the single-role dilemma**: Previously, acting as a BLE peripheral blocked IMU reads, and connection-oriented GATT led to frequent disconnection freezes.
  - **Solution**: Reads onboard LSM6DS3 3-axis accelerometer ($a_x, a_y, a_z$) every 100ms and encodes acceleration components and magnitude $|a|$ directly into the **BLE Manufacturer Advertising Data payload** (`Company ID: 0xFFFF`).
  - Scanning Android phone gateways receive both the **RSSI signal strength** and the **instantaneous acceleration** in a single scan packet without establishing a BLE connection!
- **Setup**:
  1. Open `ble_beacon_imu.ino` in Arduino IDE.
  2. Install libraries: `ArduinoBLE` and `Arduino_LSM6DS3`.
  3. Select Board: **Arduino NANO 33 IoT**.
  4. Flash firmware via USB.
  5. Mount securely on the forklift chassis.

---

## 3. 🌡️ Raspberry Pi 4 (DHT11 Ambient Telemetry)
- **File**: `rpi_sensor/dht_daemon.py`
- **Role**: Ambient temperature and humidity monitoring daemon.
- **Workflow**:
  - Reads DHT11 on GPIO 4 every 5 seconds.
  - Formats JSON payload and POSTs to `http://<LAPTOP_IP>:5000/api/telemetry/dht`.
- **Setup on Raspberry Pi**:
  ```bash
  # Install required libraries
  pip3 install requests adafruit-circuitpython-dht

  # Launch the daemon targeting the laptop's Wi-Fi IP
  python3 dht_daemon.py --laptop-ip 192.168.1.50 --port 5000 --pin 4
  ```

---

## 4. 📱 Android Phone BLE Gateways (Industrial HUD App)
- **Directory**: `android_gateway/`
- **Role**: Fixed warehouse anchors that continuously scan for the forklift's BLE beacon and forward RSSI + IMU acceleration to the laptop backend.
- **Key Enhancements Over Legacy App**:
  - **Material 3 Dark Slate Theme**: High-contrast industrial UI with dedicated signal HUD cards, progress bars, and status badges.
  - **Live Raw RSSI by Default**: Sends instantaneous raw RSSI upstream at 10 Hz directly into the laptop's EKF positioning engine, eliminating the 1.5–2.5s phase lag that previously caused position jumping.
  - **Configurable Smoothing Switch**: User can toggle between **Live Raw RSSI** and **Smoothed Moving Average** (window of 5) on the fly.
  - **Live IMU Acceleration Readout**: Real-time on-screen telemetry showing $a_x, a_y, a_z$ and total vector magnitude $|a|$ decoded from the Arduino advertising packet.
  - **Upstream Latency & HTTP Status Gauge**: Displays live round-trip latency in milliseconds and HTTP 200 OK / error badges.
  - **SDK 34 & Android 12–14 Compliant**: Declares explicit Bluetooth Scan permissions without the `neverForLocation` restriction so that indoor positioning beacons are discovered accurately.
- **How to Build & Deploy with Android Studio**:
  1. Open Android Studio.
  2. Select **Open** and choose the `Revised_Version/edge_firmware/android_gateway` directory.
  3. Wait for Gradle Sync to complete (uses Android Gradle Plugin 8.2.2 with Kotlin 1.9.22).
  4. Connect your phone via USB with USB Debugging enabled, or build an APK via **Build > Build Bundle(s) / APK(s) > Build APK(s)**.
  5. Install and launch the **Warehouse Gateway** app.
- **Phone Setup in Warehouse**:
  1. Mount 3 or 4 phones at warehouse corners (e.g. $(0.5, 0.5)$, $(9.5, 0.5)$, $(9.5, 9.5)$, $(0.5, 9.5)$).
  2. Configure:
     - Anchor ID: `phone_1`, `phone_2`, `phone_3`, `phone_4`
     - Laptop IP: e.g. `192.168.1.50`, Port: `5000`
     - Target Beacon: `forklift_1`
     - Mode: `Live Raw RSSI`
  3. Tap **START GATEWAY SCANNER**.


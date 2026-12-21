// ==============================================================================
// File: edge_firmware/esp32_cam/esp32_cam_streamer.ino
// Description: Dedicated Ultra-Low-Latency MJPEG Video Server for AI-Thinker ESP32-CAM.
// Purpose: Solves frame freezes, socket exhaustion, DMA buffer starvation, and brownouts.
//          - Operates as a high-speed MJPEG HTTP server on Port 80.
//          - Central laptop relay pulls frames at high FPS and redistributes to YOLOv8 & Web clients.
//          - Sends lightweight auto-registration ping to backend upon boot.
//          - Implements non-blocking Wi-Fi reconnection watchdog and PSRAM optimization.
// ==============================================================================

#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_timer.h"
#include "img_converters.h"
#include "fb_gfx.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"
#include "esp_http_server.h"

// =============================================================================
// 1. HARDWARE & NETWORK CONFIGURATION (Single Place to Edit for ESP32)
// =============================================================================
// Wi-Fi Access Point Credentials:
const char* WIFI_SSID     = "JioFiber-ief7I";
const char* WIFI_PASSWORD = "Aengirief7Ichaic";

// Central Laptop Backend IP & Port for optional auto-registration ping:
// (Leave as "" if you prefer connecting strictly via the dashboard or .env)
const char* LAPTOP_IP   = "192.168.29.217";
const int   LAPTOP_PORT = 5000;

// Identifier for this forklift asset:
const char* FORKLIFT_ID = "forklift_1";
// =============================================================================

// -----------------------------------------------------------------------------
// 2. AI-Thinker ESP32-CAM Pin Definitions
// -----------------------------------------------------------------------------
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

// Onboard Hardware LEDs
#define FLASH_LED_PIN      4   // Bright white flash LED (Active HIGH)
#define STATUS_LED_PIN    33   // Small red indicator LED on back (Active LOW)

// -----------------------------------------------------------------------------
// 3. HTTP Server & MJPEG Constants
// -----------------------------------------------------------------------------
#define PART_BOUNDARY "123456789000000000000987654321"
static const char* _STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* _STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char* _STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

httpd_handle_t stream_httpd = NULL;

// Non-blocking loop timing tracking
unsigned long lastHeartbeatTime = 0;
unsigned long lastWifiCheckTime = 0;
bool flashLedState = false;
bool isRegisteredWithBackend = false;

// -----------------------------------------------------------------------------
// 4. MJPEG Live Stream Request Handler
// -----------------------------------------------------------------------------
static esp_err_t stream_handler(httpd_req_t *req) {
    camera_fb_t * fb = NULL;
    esp_err_t res = ESP_OK;
    size_t _jpg_buf_len = 0;
    uint8_t * _jpg_buf = NULL;
    char part_buf[64];

    res = httpd_resp_set_type(req, _STREAM_CONTENT_TYPE);
    if (res != ESP_OK) {
        return res;
    }


    // Allow CORS headers so browser dashboards or laptop services can stream directly
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_hdr(req, "Cache-Control", "no-cache, no-store, must-revalidate");
    httpd_resp_set_hdr(req, "Pragma", "no-cache");

    int consecutive_failed_frames = 0;

    while (true) {
        fb = esp_camera_fb_get();
        if (!fb) {
            consecutive_failed_frames++;
            if (consecutive_failed_frames >= 4) {
                Serial.println("[Camera] Error: Consecutive frame buffer acquisition failures. Ending stream.");
                res = ESP_FAIL;
                break;
            }
            delay(15);
            continue;
        }
        consecutive_failed_frames = 0;

        if (fb->format != PIXFORMAT_JPEG) {
            bool converted = frame2jpg(fb, 80, &_jpg_buf, &_jpg_buf_len);
            esp_camera_fb_return(fb);
            fb = NULL;
            if (!converted) {
                Serial.println("[Camera] Error: Non-JPEG conversion failed");
                res = ESP_FAIL;
            }
        } else {
            _jpg_buf_len = fb->len;
            _jpg_buf = fb->buf;
        }

        if (res == ESP_OK) {
            res = httpd_resp_send_chunk(req, _STREAM_BOUNDARY, strlen(_STREAM_BOUNDARY));
        }
        if (res == ESP_OK) {
            size_t hlen = snprintf(part_buf, sizeof(part_buf), _STREAM_PART, _jpg_buf_len);
            res = httpd_resp_send_chunk(req, part_buf, hlen);
        }
        if (res == ESP_OK) {
            res = httpd_resp_send_chunk(req, (const char *)_jpg_buf, _jpg_buf_len);
        }

        if (fb) {
            esp_camera_fb_return(fb);
            fb = NULL;
            _jpg_buf = NULL;
        } else if (_jpg_buf) {
            free(_jpg_buf);
            _jpg_buf = NULL;
        }

        if (res != ESP_OK) {
            // Client closed connection or network socket reset
            break;
        }

        // Yield 20ms to allow Wi-Fi MAC layer and TCP buffer to flush without packet queue congestion
        delay(20);
    }

    return res;
}


// -----------------------------------------------------------------------------
// 5. Instant Snapshot Handler (Single JPEG)
// -----------------------------------------------------------------------------
static esp_err_t capture_handler(httpd_req_t *req) {
    camera_fb_t * fb = esp_camera_fb_get();
    if (!fb) {
        Serial.println("[Camera] Error: Snapshot capture failed");
        httpd_resp_send_500(req);
        return ESP_FAIL;
    }

    httpd_resp_set_type(req, "image/jpeg");
    httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");

    esp_err_t res = httpd_resp_send(req, (const char *)fb->buf, fb->len);
    esp_camera_fb_return(fb);
    return res;
}

// -----------------------------------------------------------------------------
// 6. System Status Handler (JSON Diagnostic Data)
// -----------------------------------------------------------------------------
static esp_err_t status_handler(httpd_req_t *req) {
    char json_buf[256];
    sensor_t *s = esp_camera_sensor_get();
    int pid = (s != NULL) ? s->id.PID : 0;

    snprintf(json_buf, sizeof(json_buf),
        "{\"status\":\"online\",\"forklift_id\":\"%s\",\"ip\":\"%s\",\"rssi\":%d,\"free_heap\":%u,\"sensor_pid\":%d,\"uptime_sec\":%lu}",
        FORKLIFT_ID, WiFi.localIP().toString().c_str(), WiFi.RSSI(), esp_get_free_heap_size(), pid, millis() / 1000
    );

    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    return httpd_resp_send(req, json_buf, strlen(json_buf));
}

// -----------------------------------------------------------------------------
// 7. Flashlight Remote Toggle Handler
// -----------------------------------------------------------------------------
static esp_err_t flash_handler(httpd_req_t *req) {
    char param[32];
    if (httpd_req_get_url_query_str(req, param, sizeof(param)) == ESP_OK) {
        char value[8];
        if (httpd_query_key_value(param, "state", value, sizeof(value)) == ESP_OK) {
            flashLedState = (strcmp(value, "1") == 0 || strcasecmp(value, "on") == 0);
            digitalWrite(FLASH_LED_PIN, flashLedState ? HIGH : LOW);
        }
    }
    char resp[64];
    snprintf(resp, sizeof(resp), "{\"flashlight\":%s}", flashLedState ? "true" : "false");
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    return httpd_resp_send(req, resp, strlen(resp));
}

// -----------------------------------------------------------------------------
// 8. Live Camera Parameter Control Handler (/control?var=saturation&val=2)
// -----------------------------------------------------------------------------
static esp_err_t control_handler(httpd_req_t *req) {
    char param[64];
    if (httpd_req_get_url_query_str(req, param, sizeof(param)) != ESP_OK) {
        httpd_resp_send_404(req);
        return ESP_FAIL;
    }

    char variable[32] = {0};
    char value[32] = {0};

    if (httpd_query_key_value(param, "var", variable, sizeof(variable)) != ESP_OK ||
        httpd_query_key_value(param, "val", value, sizeof(value)) != ESP_OK) {
        httpd_resp_send_404(req);
        return ESP_FAIL;
    }

    int val = atoi(value);
    sensor_t *s = esp_camera_sensor_get();
    if (!s) {
        httpd_resp_send_500(req);
        return ESP_FAIL;
    }

    int res = 0;
    if (strcmp(variable, "saturation") == 0)       res = s->set_saturation(s, val);
    else if (strcmp(variable, "contrast") == 0)    res = s->set_contrast(s, val);
    else if (strcmp(variable, "brightness") == 0)  res = s->set_brightness(s, val);
    else if (strcmp(variable, "quality") == 0)     res = s->set_quality(s, val);
    else if (strcmp(variable, "vflip") == 0)       res = s->set_vflip(s, val);
    else if (strcmp(variable, "hmirror") == 0)     res = s->set_hmirror(s, val);
    else if (strcmp(variable, "lenc") == 0)        res = s->set_lenc(s, val);
    else if (strcmp(variable, "special_effect") == 0) res = s->set_special_effect(s, val);
    else if (strcmp(variable, "wb_mode") == 0)     res = s->set_wb_mode(s, val);
    else if (strcmp(variable, "ae_level") == 0)    res = s->set_ae_level(s, val);
    else if (strcmp(variable, "framesize") == 0)   res = s->set_framesize(s, (framesize_t)val);
    else {
        res = -1;
    }

    if (res < 0) {
        httpd_resp_send_500(req);
        return ESP_FAIL;
    }

    char resp[128];
    snprintf(resp, sizeof(resp), "{\"status\":\"ok\",\"variable\":\"%s\",\"value\":%d}", variable, val);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    return httpd_resp_send(req, resp, strlen(resp));
}

// -----------------------------------------------------------------------------
// 8. Start HTTP Streaming Server
// -----------------------------------------------------------------------------
void startCameraServer() {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = 80;
    config.ctrl_port = 32768;
    config.max_open_sockets = 4;
    config.lru_purge_enable = true;
    config.recv_wait_timeout = 4;
    config.send_wait_timeout = 4;

    httpd_uri_t stream_uri = {
        .uri       = "/",
        .method    = HTTP_GET,
        .handler   = stream_handler,
        .user_ctx  = NULL
    };

    httpd_uri_t capture_uri = {
        .uri       = "/capture",
        .method    = HTTP_GET,
        .handler   = capture_handler,
        .user_ctx  = NULL
    };

    httpd_uri_t status_uri = {
        .uri       = "/status",
        .method    = HTTP_GET,
        .handler   = status_handler,
        .user_ctx  = NULL
    };

    httpd_uri_t flash_uri = {
        .uri       = "/flash",
        .method    = HTTP_GET,
        .handler   = flash_handler,
        .user_ctx  = NULL
    };

    httpd_uri_t control_uri = {
        .uri       = "/control",
        .method    = HTTP_GET,
        .handler   = control_handler,
        .user_ctx  = NULL
    };

    if (httpd_start(&stream_httpd, &config) == ESP_OK) {
        httpd_register_uri_handler(stream_httpd, &stream_uri);
        httpd_register_uri_handler(stream_httpd, &capture_uri);
        httpd_register_uri_handler(stream_httpd, &status_uri);
        httpd_register_uri_handler(stream_httpd, &flash_uri);
        httpd_register_uri_handler(stream_httpd, &control_uri);
        Serial.println("[Server] MJPEG Streamer online on Port 80 (/ , /capture, /status, /flash, /control)");
    } else {
        Serial.println("[Server] Fatal: Failed to start HTTP server!");
    }
}

// -----------------------------------------------------------------------------
// 9. Auto-Register with Laptop Backend
// -----------------------------------------------------------------------------
void registerWithLaptopBackend() {
    if (WiFi.status() != WL_CONNECTED || strlen(LAPTOP_IP) == 0) {
        return;
    }

    Serial.printf("[Backend] Registering camera with laptop at http://%s:%d...\n", LAPTOP_IP, LAPTOP_PORT);
    HTTPClient http;
    String url = String("http://") + LAPTOP_IP + ":" + LAPTOP_PORT + "/api/camera/register?ip=" + WiFi.localIP().toString();

    http.begin(url);
    http.setTimeout(2500); // Short non-blocking timeout
    int httpCode = http.GET();

    if (httpCode == 200 || httpCode == 201) {
        Serial.printf("[Backend] Auto-registration succeeded (HTTP %d)\n", httpCode);
        isRegisteredWithBackend = true;
    } else {
        Serial.printf("[Backend] Note: Backend ping timed out or offline (%s). Will continue streaming on Port 80.\n", http.errorToString(httpCode).c_str());
        isRegisteredWithBackend = false;
    }
    http.end();
}

// -----------------------------------------------------------------------------
// 10. Hardware Initialization (setup)
// -----------------------------------------------------------------------------
void setup() {
    // Disable brownout detector to prevent reboot cycles on Wi-Fi transmission power spikes
    WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

    Serial.begin(115200);
    Serial.setDebugOutput(false);
    delay(500);

    Serial.println("\n========================================================");
    Serial.println("  WAREHOUSE IOT - ESP32-CAM DEDICATED STREAMER");
    Serial.printf("  Forklift Asset ID: %s\n", FORKLIFT_ID);
    Serial.println("========================================================");

    // Initialize LEDs
    pinMode(FLASH_LED_PIN, OUTPUT);
    digitalWrite(FLASH_LED_PIN, LOW); // Flashlight OFF

    pinMode(STATUS_LED_PIN, OUTPUT);
    digitalWrite(STATUS_LED_PIN, HIGH); // Red status LED OFF (Active LOW)

    // Camera Configuration
    camera_config_t config;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer = LEDC_TIMER_0;
    config.pin_d0 = Y2_GPIO_NUM;
    config.pin_d1 = Y3_GPIO_NUM;
    config.pin_d2 = Y4_GPIO_NUM;
    config.pin_d3 = Y5_GPIO_NUM;
    config.pin_d4 = Y6_GPIO_NUM;
    config.pin_d5 = Y7_GPIO_NUM;
    config.pin_d6 = Y8_GPIO_NUM;
    config.pin_d7 = Y9_GPIO_NUM;
    config.pin_xclk = XCLK_GPIO_NUM;
    config.pin_pclk = PCLK_GPIO_NUM;
    config.pin_vsync = VSYNC_GPIO_NUM;
    config.pin_href = HREF_GPIO_NUM;
    config.pin_sccb_sda = SIOD_GPIO_NUM;
    config.pin_sccb_scl = SIOC_GPIO_NUM;
    config.pin_pwdn = PWDN_GPIO_NUM;
    config.pin_reset = RESET_GPIO_NUM;

    // CRITICAL STABILITY FIX: 10MHz XCLK prevents OV3660/OV2640 clock synchronization failures
    config.xclk_freq_hz = 10000000;
    config.pixel_format = PIXFORMAT_JPEG;

    // PSRAM & DMA Buffer Allocation
    if (psramFound()) {
        Serial.println("[Camera] PSRAM detected (4MB). Configuring VGA (640x480) for high-precision YOLO vision.");
        config.frame_size = FRAMESIZE_VGA;     // 640x480: Native YOLO resolution with sharp edge detection
        config.jpeg_quality = 14;              // Optimal balance of visual sharpness & low latency
        config.fb_count = 2;                   // Double buffering
        config.grab_mode = CAMERA_GRAB_LATEST; // Drops stale frames for 0-latency live view
        config.fb_location = CAMERA_FB_IN_PSRAM;
    } else {
        Serial.println("[Camera] Warning: PSRAM not found! Falling back to QVGA (320x240) in internal DRAM.");
        config.frame_size = FRAMESIZE_QVGA;
        config.jpeg_quality = 14;
        config.fb_count = 1;
        config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
        config.fb_location = CAMERA_FB_IN_DRAM;
    }

    // Initialize Camera
    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        Serial.printf("[Camera] FATAL: Initialization failed with error 0x%x\n", err);
        // Fast blink red LED to signal fatal camera error
        while (true) {
            digitalWrite(STATUS_LED_PIN, LOW);
            delay(100);
            digitalWrite(STATUS_LED_PIN, HIGH);
            delay(100);
        }
    }
    Serial.println("[Camera] Initialized successfully!");

    // Sensor Configuration & Image Orientation (Calibrated for OV3660)
    sensor_t *s = esp_camera_sensor_get();
    if (s != NULL) {
        if (s->id.PID == OV3660_PID) {
            Serial.println("[Camera] Detected OV3660 sensor. Applying color & saturation calibration.");
            s->set_brightness(s, 0);   // Neutral brightness (fixes washed out white tint)
            s->set_contrast(s, 1);     // Crisp contrast for clear object contours
            s->set_saturation(s, 2);   // Rich color saturation (+2 brings out vibrant reds, blues, blacks)
        }
        // Proven stable orientation and optical corrections:
        s->set_vflip(s, 1);            // V-Flip ON
        s->set_hmirror(s, 0);          // H-Mirror OFF (unmirrored text & geometry)
        s->set_lenc(s, 1);             // Lens correction ON
    }

    // Connect to Wi-Fi
    WiFi.setSleep(false); // CRITICAL: Disable modem sleep to prevent 200ms latency spikes
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    Serial.printf("[Wi-Fi] Connecting to '%s'...", WIFI_SSID);
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.println("\n[Wi-Fi] Connected successfully!");
        Serial.print("  ESP32-CAM Local IP: http://");
        Serial.println(WiFi.localIP());
        Serial.printf("  Wi-Fi RSSI Signal: %d dBm\n", WiFi.RSSI());

        // Solid red LED indicator on successful connection
        digitalWrite(STATUS_LED_PIN, LOW);
    } else {
        Serial.println("\n[Wi-Fi] Connection timed out! Continuing in background reconnect mode...");
    }

    // Start MJPEG Video Server on Port 80
    startCameraServer();

    // Auto-register IP with Central Laptop Backend
    registerWithLaptopBackend();

    Serial.println("\n========================================================");
    Serial.println("  SYSTEM READY - Live Stream Active");
    Serial.printf("  Stream URL:   http://%s/\n", WiFi.localIP().toString().c_str());
    Serial.printf("  Snapshot URL: http://%s/capture\n", WiFi.localIP().toString().c_str());
    Serial.printf("  Status URL:   http://%s/status\n", WiFi.localIP().toString().c_str());
    Serial.println("========================================================\n");
}

// -----------------------------------------------------------------------------
// 11. Main Loop (Non-blocking watchdog & heartbeat)
// -----------------------------------------------------------------------------
void loop() {
    unsigned long now = millis();

    // 1. Wi-Fi Reconnect Watchdog (Every 10 seconds if disconnected)
    if (now - lastWifiCheckTime >= 10000) {
        lastWifiCheckTime = now;
        if (WiFi.status() != WL_CONNECTED) {
            Serial.println("[Wi-Fi Watchdog] Connection lost. Attempting reconnect...");
            WiFi.disconnect();
            WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
            digitalWrite(STATUS_LED_PIN, HIGH); // Turn off red LED
            isRegisteredWithBackend = false;    // Reset registration flag
        } else {
            digitalWrite(STATUS_LED_PIN, LOW);  // Turn on red LED
        }
    }

    // 2. Heartbeat Diagnostics & Backend Registration Retry (Every 15 seconds)
    if (now - lastHeartbeatTime >= 15000) {
        lastHeartbeatTime = now;
        if (WiFi.status() == WL_CONNECTED) {
            Serial.printf("[Heartbeat] IP: %s | RSSI: %d dBm | Free Heap: %u bytes\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI(), esp_get_free_heap_size()
            );

            // Auto-retry registration if backend was offline during initial boot
            if (!isRegisteredWithBackend) {
                registerWithLaptopBackend();
            }
        } else {
            Serial.println("[Heartbeat] Wi-Fi: Disconnected (reconnecting...)");
        }
    }

    // Sleep briefly to yield CPU time to FreeRTOS networking tasks
    delay(200);
}

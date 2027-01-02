// ===================== OPTIMASI MEMORI COMPILER (TANPA platform.txt) =====================
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC optimize("Os")
#endif

// ===================== MODE EKSEKUSI =====================
// 0 = Tes lokal saja (VL53L0X + PIR + Relay/LED)
// 1 = Aktifkan Wi-Fi + Azure IoT Hub MQTT
#define ENABLE_AZURE_MQTT 1

#include <Wire.h>
#include <VL53L0X.h>

#if ENABLE_AZURE_MQTT
#include <ESP8266WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#endif

// ===================== KONFIGURASI PIN =====================
constexpr uint8_t PIN_PIR = D7;           // GPIO13: OUT sensor PIR
constexpr uint8_t PIN_RELAY_IN = D0;      // GPIO16: jalur fisik tunggal ke modul relay / LED

constexpr uint8_t PIN_TOF_IN_XSHUT = D5;
constexpr uint8_t PIN_TOF_OUT_XSHUT = D6;

constexpr uint8_t ADDR_TOF_IN = 0x30;
constexpr uint8_t ADDR_TOF_OUT = 0x31;

// ===================== KONFIGURASI RELAY & DETEKSI =====================
constexpr bool RELAY_ACTIVE_LOW = true;      // ubah ke false jika relay active-HIGH
constexpr uint16_t DIST_THRESHOLD_MM = 600;  // ambang deteksi lewat pintu
constexpr unsigned long CROSS_COOLDOWN_MS = 350;
constexpr unsigned long PIR_WINDOW_MS = 3000;
constexpr unsigned long STATE_TIMEOUT_MS = 2000;
constexpr unsigned long TELEMETRY_INTERVAL_MS = 10000;
constexpr unsigned long RECONNECT_INTERVAL_MS = 5000;

// ===================== KONFIGURASI AZURE =====================
#if ENABLE_AZURE_MQTT
const char* WIFI_SSID = "iPhoneadam";
const char* WIFI_PASSWORD = "adam0109";

const char* MQTT_HOST = "IoTHUBKel7.device.azure-devices.net";
constexpr uint16_t MQTT_PORT = 8883;
const char* MQTT_USER = "IoTHUBKel7.device.azure-devices.net/OccupancyKel7/?api-version=2021-04-12";
const char* MQTT_PASS = "SharedAccessSignature sr=IoTHUBKel7.device.azure-devices.net%2Fdevices%2FOccupancyKel7&sig=20z29tRZNNyqRz0og4FqptWp5FDVaMdOYrmfScx1vCU%3D&se=1801356291";
const char* MQTT_TOPIC = "devices/OccupancyKel7/messages/events/";
const char* MQTT_CLIENT_ID = "OccupancyKel7";

WiFiClientSecure wifiClient;
PubSubClient mqttClient(wifiClient);
unsigned long lastReconnectAttemptMs = 0;
#endif

// ===================== OBJEK & STATE =====================
VL53L0X tofIn;
VL53L0X tofOut;
bool tofReady = false;

int occupancy = 0;
int lastPublishedOccupancy = -1;

unsigned long lastPirHighMs = 0;
unsigned long lastCrossingMs = 0;
unsigned long lastTelemetryMs = 0;
unsigned long stateStartMs = 0;

enum CrossState : uint8_t {
  IDLE,
  IN_FIRST,
  OUT_FIRST
};
CrossState crossState = IDLE;

// ===================== HELPER RELAY =====================
inline void setRelayOn(bool on) {
  if (RELAY_ACTIVE_LOW) {
    if (on) {
      pinMode(PIN_RELAY_IN, OUTPUT);
      digitalWrite(PIN_RELAY_IN, LOW);   // ON: tarik ke GND (0V)
    } else {
      pinMode(PIN_RELAY_IN, INPUT);      // OFF: putus arus (high-impedance)
    }
  } else {
    pinMode(PIN_RELAY_IN, OUTPUT);
    digitalWrite(PIN_RELAY_IN, on ? HIGH : LOW);
  }
}

inline void syncActuatorWithOccupancy() {
  setRelayOn(occupancy > 0);
}

// ===================== INIT DUAL VL53L0X =====================
bool initDualTof() {
  pinMode(PIN_TOF_IN_XSHUT, OUTPUT);
  pinMode(PIN_TOF_OUT_XSHUT, OUTPUT);

  // Tahan kedua sensor dalam kondisi mati (LOW)
  digitalWrite(PIN_TOF_IN_XSHUT, LOW);
  digitalWrite(PIN_TOF_OUT_XSHUT, LOW);
  delay(50);

  // Bangunkan sensor IN terlebih dahulu
  digitalWrite(PIN_TOF_IN_XSHUT, HIGH);
  delay(50);
  tofIn.setTimeout(500);
  if (!tofIn.init()) {
    Serial.println(F("[ERR] VL53L0X IN gagal init"));
    return false;
  }
  tofIn.setAddress(ADDR_TOF_IN);
  Serial.println(F("[OK] VL53L0X IN siap di 0x30"));

  // Bangunkan sensor OUT
  digitalWrite(PIN_TOF_OUT_XSHUT, HIGH);
  delay(50);
  tofOut.setTimeout(500);
  if (!tofOut.init()) {
    Serial.println(F("[ERR] VL53L0X OUT gagal init"));
    return false;
  }
  tofOut.setAddress(ADDR_TOF_OUT);
  Serial.println(F("[OK] VL53L0X OUT siap di 0x31"));

  tofIn.startContinuous();
  tofOut.startContinuous();
  Serial.println(F("[OK] Dual VL53L0X siap (0x30 & 0x31)"));
  return true;
}

// ===================== WIFI & AZURE MQTT =====================
#if ENABLE_AZURE_MQTT
void connectWiFiAndMqtt() {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.print(F("[WIFI] Menghubungkan ke "));
    Serial.println(WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
      delay(300);
      Serial.print('.');
    }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
      Serial.print(F("[WIFI] Terhubung! IP="));
      Serial.println(WiFi.localIP());
    } else {
      Serial.println(F("[WIFI] Gagal terhubung."));
      return;
    }
  }

  if (!mqttClient.connected()) {
    Serial.print(F("[MQTT] Konek ke Azure IoT Hub... "));
    wifiClient.setInsecure();
    mqttClient.setServer(MQTT_HOST, MQTT_PORT);
    mqttClient.setBufferSize(512);

    if (mqttClient.connect(MQTT_CLIENT_ID, MQTT_USER, MQTT_PASS)) {
      Serial.println(F("BERHASIL!"));
    } else {
      Serial.print(F("GAGAL, rc="));
      Serial.println(mqttClient.state());
    }
  }
}

void publishTelemetry(const char* eventType) {
  if (!mqttClient.connected()) {
    Serial.println(F("[MQTT] Lewati kirim (belum terhubung)"));
    return;
  }

  char payload[144];
  snprintf(
    payload,
    sizeof(payload),
    "{\"occupancy\":%d,\"relay\":\"%s\",\"event\":\"%s\",\"uptime_ms\":%lu}",
    occupancy,
    (occupancy > 0) ? "ON" : "OFF",
    eventType,
    millis());

  bool ok = mqttClient.publish(MQTT_TOPIC, payload);
  Serial.print(ok ? F("[PUB OK] ") : F("[PUB FAIL] "));
  Serial.println(payload);
}
#endif

// ===================== SETUP =====================
void setup() {
  Serial.begin(115200);
  delay(300);

  pinMode(PIN_PIR, INPUT);

  occupancy = 0;
  syncActuatorWithOccupancy();

  Wire.begin();  // SDA = D2, SCL = D1
  tofReady = initDualTof();

#if ENABLE_AZURE_MQTT
  connectWiFiAndMqtt();
#endif

  if (tofReady) {
    Serial.println(F("[READY] OccupancyKel7 boot selesai (semua sensor OK)"));
  } else {
    Serial.println(F("[WARN] OccupancyKel7 boot selesai tapi sensor belum lengkap!"));
  }
}

// ===================== LOOP =====================
void loop() {
  // Jangan baca sensor jika salah satu gagal init agar tidak memicu reset/WDT
  if (!tofReady) {
    delay(1000);
    return;
  }

  unsigned long now = millis();

#if ENABLE_AZURE_MQTT
  if (!mqttClient.connected()) {
    if (now - lastReconnectAttemptMs >= RECONNECT_INTERVAL_MS) {
      lastReconnectAttemptMs = now;
      connectWiFiAndMqtt();
    }
  } else {
    mqttClient.loop();
  }
#endif

  if (digitalRead(PIN_PIR) == HIGH) {
    lastPirHighMs = now;
  }

  uint16_t distIn = tofIn.readRangeContinuousMillimeters();
  uint16_t distOut = tofOut.readRangeContinuousMillimeters();

  if (tofIn.timeoutOccurred() || tofOut.timeoutOccurred()) {
    yield();
    return;
  }

  bool trigIn = (distIn > 0 && distIn < DIST_THRESHOLD_MM);
  bool trigOut = (distOut > 0 && distOut < DIST_THRESHOLD_MM);

  if (now - lastCrossingMs > CROSS_COOLDOWN_MS) {
    if (crossState == IDLE) {
      if (trigIn && !trigOut) {
        crossState = IN_FIRST;
        stateStartMs = now;
      } else if (trigOut && !trigIn) {
        crossState = OUT_FIRST;
        stateStartMs = now;
      }
    } else if (crossState == IN_FIRST && trigOut) {
      occupancy++;
      lastCrossingMs = now;
      crossState = IDLE;
      syncActuatorWithOccupancy();
      Serial.print(F("[ENTRY] occupancy="));
      Serial.println(occupancy);
#if ENABLE_AZURE_MQTT
      publishTelemetry("entry");
      lastPublishedOccupancy = occupancy;
#endif
    } else if (crossState == OUT_FIRST && trigIn) {
      if (occupancy > 0) occupancy--;
      lastCrossingMs = now;
      crossState = IDLE;
      syncActuatorWithOccupancy();
      Serial.print(F("[EXIT] occupancy="));
      Serial.println(occupancy);
#if ENABLE_AZURE_MQTT
      publishTelemetry("exit");
      lastPublishedOccupancy = occupancy;
#endif
    }
  }

  if (crossState != IDLE && (now - stateStartMs > STATE_TIMEOUT_MS)) {
    crossState = IDLE;
  }

#if ENABLE_AZURE_MQTT
  if (mqttClient.connected() && (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS || occupancy != lastPublishedOccupancy)) {
    lastTelemetryMs = now;
    lastPublishedOccupancy = occupancy;
    publishTelemetry("heartbeat");
  }
#endif

  delay(20);
}
/*
 * SOIL SENSE - Smart Soil Moisture Monitoring System
 * Target Board : Arduino Uno (ATmega328P)
 * Communication: USB Serial (9600 baud), newline-delimited JSON (1 object/line)
 *
 * Hardware Connections (Using ONLY Arduino Uno, Soil Moisture Sensor, DHT11):
 *   Soil Moisture Sensor:
 *     - VCC        -> Arduino 5V (via breadboard power rail)
 *     - GND        -> Arduino GND (via breadboard ground rail)
 *     - AO / SIG   -> Arduino Analog Pin A0
 *
 *   DHT11 Temperature & Humidity Sensor:
 *     - VCC / +    -> Arduino 5V (via breadboard power rail)
 *     - GND / -    -> Arduino GND (via breadboard ground rail)
 *     - DATA / OUT -> Arduino Digital Pin 2
 *
 * Required Arduino IDE Library:
 *   1. Open Arduino IDE -> Tools -> Manage Libraries... (or Sketch -> Include Library -> Manage Libraries...)
 *   2. Search for "DHT sensor library" by Adafruit and click Install.
 *   3. When prompted to install dependencies ("Adafruit Unified Sensor"), click "Install All".
 *
 * Output Format (sent once every ~2 seconds, strictly JSON only):
 *   Valid reading:
 *     {"soil_raw":650,"temperature":28.4,"humidity":65.0}
 *   Graceful DHT11 read failure (soil_raw still transmitted accurately):
 *     {"soil_raw":650,"temperature":null,"humidity":null,"error":"DHT11_READ_FAILED"}
 */

#include "DHT.h"

// Pin Assignments
#define SOIL_PIN A0
#define DHT_PIN  2
#define DHT_TYPE DHT11

// Serial & Sampling Configuration
const long SERIAL_BAUD_RATE = 9600;
const unsigned long SAMPLE_INTERVAL_MS = 2000UL;
const int SOIL_ADC_SAMPLES = 5;

DHT dht(DHT_PIN, DHT_TYPE);
unsigned long lastSampleTime = 0UL;
bool firstSampleDone = false;

/**
 * Reads the analog soil moisture sensor using oversampling to reduce ADC jitter.
 * Returns an integer in the 10-bit ADC range [0, 1023].
 */
int readSoilRaw() {
  // Discard first conversion after multiplexer settle
  (void)analogRead(SOIL_PIN);
  delay(2);

  long sum = 0;
  for (int i = 0; i < SOIL_ADC_SAMPLES; i++) {
    sum += analogRead(SOIL_PIN);
    if (i + 1 < SOIL_ADC_SAMPLES) {
      delay(2);
    }
  }

  int averaged = (int)((sum + (SOIL_ADC_SAMPLES / 2)) / SOIL_ADC_SAMPLES);
  if (averaged < 0) return 0;
  if (averaged > 1023) return 1023;
  return averaged;
}

/**
 * Validates DHT11 readings against physical sensor bounds.
 */
bool isValidDhtReading(float temperature, float humidity) {
  if (isnan(temperature) || isnan(humidity)) {
    return false;
  }
  if (humidity < 0.0f || humidity > 100.0f) {
    return false;
  }
  if (temperature < -40.0f || temperature > 85.0f) {
    return false;
  }
  return true;
}

void emitSensorJson() {
  int soilRaw = readSoilRaw();
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature(); // Celsius

  bool dhtOk = isValidDhtReading(temperature, humidity);

  // Build strict single-line JSON output with zero extraneous debug output
  Serial.print(F("{\"soil_raw\":"));
  Serial.print(soilRaw);

  if (dhtOk) {
    Serial.print(F(",\"temperature\":"));
    Serial.print(temperature, 1);
    Serial.print(F(",\"humidity\":"));
    Serial.print(humidity, 1);
    Serial.println(F("}"));
  } else {
    Serial.print(F(",\"temperature\":null,\"humidity\":null,\"error\":\"DHT11_READ_FAILED\"}"));
    Serial.println();
  }
}

void setup() {
  pinMode(SOIL_PIN, INPUT);
  Serial.begin(SERIAL_BAUD_RATE);
  dht.begin();

  // Record boot timestamp; DHT11 requires ~1.5-2.0s after power-up before first valid query
  lastSampleTime = millis();
}

void loop() {
  unsigned long now = millis();

  if (!firstSampleDone) {
    // Wait 2 seconds after boot so DHT11 stabilizes before first reading
    if (now - lastSampleTime >= SAMPLE_INTERVAL_MS) {
      firstSampleDone = true;
      lastSampleTime = now;
      emitSensorJson();
    }
    return;
  }

  if (now - lastSampleTime >= SAMPLE_INTERVAL_MS) {
    lastSampleTime = now;
    emitSensorJson();
  }
}

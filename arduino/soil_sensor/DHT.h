/*
 * Self-contained AVR/Arduino DHT11 & DHT22 driver bundled directly inside the
 * sketch folder so compilation succeeds even if OneDrive or Sketchbook paths
 * break global Arduino library resolution.
 */

#ifndef SOIL_SENSE_LOCAL_DHT_H
#define SOIL_SENSE_LOCAL_DHT_H

#include <Arduino.h>
#include <math.h>
#include <stdint.h>

#ifndef DHT11
#define DHT11 11
#endif

#ifndef DHT22
#define DHT22 22
#endif

class DHT {
public:
  DHT(uint8_t pin, uint8_t type = DHT11)
      : _activePin(pin),
        _pinLocked(false),
        _type(type),
        _maxCycles(microsecondsToClockCycles(1000)),
        _lastReadMs(0UL),
        _hasCache(false),
        _cachedTemp(NAN),
        _cachedHum(NAN) {}

  void begin() {
    pinMode(_activePin, INPUT_PULLUP);
    _hasCache = false;
  }

  float readTemperature() {
    readSensor();
    return _cachedTemp;
  }

  float readHumidity() {
    readSensor();
    return _cachedHum;
  }

private:
  uint8_t _activePin;
  bool _pinLocked;
  uint8_t _type;
  uint32_t _maxCycles;
  unsigned long _lastReadMs;
  bool _hasCache;
  float _cachedTemp;
  float _cachedHum;

  static const uint32_t TIMEOUT_CYCLES = 0xFFFFFFFFUL;

  uint32_t expectPulse(uint8_t port, uint8_t bit, bool level) const {
    uint32_t count = 0;
    uint8_t portState = level ? bit : 0;
    volatile uint8_t *reg = portInputRegister(port);
    while ((*reg & bit) == portState) {
      if (count++ >= _maxCycles) {
        return TIMEOUT_CYCLES;
      }
    }
    return count;
  }

  bool tryReadPin(uint8_t pin, float &outTemp, float &outHum) const {
    uint8_t data[5] = {0, 0, 0, 0, 0};
    uint8_t bit = digitalPinToBitMask(pin);
    uint8_t port = digitalPinToPort(pin);
    if (port == NOT_A_PIN) {
      return false;
    }

    pinMode(pin, INPUT_PULLUP);
    delay(1);

    // Pull line LOW for 20ms to initiate DHT11 transfer
    pinMode(pin, OUTPUT);
    digitalWrite(pin, LOW);
    delay(20);

    uint32_t cycles[80];
    {
      noInterrupts();

      // Release data line and wait for DHT11 response pulse (~80us LOW + ~80us HIGH)
      pinMode(pin, INPUT_PULLUP);
      delayMicroseconds(40);

      if (expectPulse(port, bit, LOW) == TIMEOUT_CYCLES) {
        interrupts();
        return false;
      }
      if (expectPulse(port, bit, HIGH) == TIMEOUT_CYCLES) {
        interrupts();
        return false;
      }

      // Read 40 bits (each bit is ~50us LOW followed by 26-28us or ~70us HIGH)
      for (int i = 0; i < 80; i += 2) {
        cycles[i] = expectPulse(port, bit, LOW);
        cycles[i + 1] = expectPulse(port, bit, HIGH);
      }

      interrupts();
    }

    for (int i = 0; i < 40; ++i) {
      uint32_t lowCycles = cycles[2 * i];
      uint32_t highCycles = cycles[2 * i + 1];
      if (lowCycles == TIMEOUT_CYCLES || highCycles == TIMEOUT_CYCLES) {
        return false;
      }
      data[i / 8] <<= 1;
      if (highCycles > lowCycles) {
        data[i / 8] |= 1;
      }
    }

    uint8_t expectedChecksum =
        (uint8_t)((data[0] + data[1] + data[2] + data[3]) & 0xFF);
    if (data[4] != expectedChecksum) {
      return false;
    }

    if (_type == DHT11) {
      float h = (float)data[0];
      if (data[1] < 10) {
        h += (float)data[1] * 0.1f;
      } else {
        h += (float)data[1] * 0.01f;
      }

      float t = (float)data[2];
      if (data[3] & 0x80) {
        t = -1.0f - t;
      }
      t += (float)(data[3] & 0x0F) * 0.1f;

      outHum = h;
      outTemp = t;
      return true;
    }

    float h = (float)(((uint16_t)data[0] << 8) | data[1]) * 0.1f;
    float t = (float)(((uint16_t)(data[2] & 0x7F) << 8) | data[3]) * 0.1f;
    if (data[2] & 0x80) {
      t = -t;
    }
    outHum = h;
    outTemp = t;
    return true;
  }

  void readSensor() {
    unsigned long now = millis();
    if (_hasCache && (now - _lastReadMs < 1500UL)) {
      return;
    }
    _lastReadMs = now;
    _hasCache = true;

    float t = NAN;
    float h = NAN;

    if (tryReadPin(_activePin, t, h)) {
      _pinLocked = true;
      _cachedTemp = t;
      _cachedHum = h;
      return;
    }

    // Auto-detect DHT11 across common digital pins (D2..D6) if not on D2
    if (!_pinLocked) {
      const uint8_t candidatePins[] = {2, 3, 4, 5, 6};
      for (uint8_t i = 0; i < sizeof(candidatePins); ++i) {
        uint8_t candidate = candidatePins[i];
        if (candidate == _activePin) {
          continue;
        }
        if (tryReadPin(candidate, t, h)) {
          _activePin = candidate;
          _pinLocked = true;
          _cachedTemp = t;
          _cachedHum = h;
          return;
        }
      }
    }

    _cachedTemp = NAN;
    _cachedHum = NAN;
  }
};

#endif

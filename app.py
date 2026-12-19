"""
SOIL SENSE - Smart Soil Moisture Monitoring System
Local Flask + PySerial Backend

Communicates directly with an Arduino Uno over USB Serial (no cloud, no Wi-Fi,
no external database) and serves the real-time dashboard at http://127.0.0.1:5000.
"""

from __future__ import annotations

import atexit
import json
import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import serial
import serial.tools.list_ports
from flask import Flask, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_BAUDRATE = 9600
MAX_HISTORY_POINTS = 300
MAX_ERROR_LOG_ENTRIES = 25
SILENT_STREAM_WARNING_SECONDS = 7.0

DEFAULT_CONFIG: Dict[str, Any] = {
    "dry_raw": 1023,
    "wet_raw": 350,
    "calibrated": False,
    "calibrated_at": None,
    "dry_threshold_pct": 35.0,
    "wet_threshold_pct": 70.0,
}

ARDUINO_VIDS = {0x2341, 0x2A03, 0x1A86, 0x10C4, 0x0403}
ARDUINO_KEYWORDS = ("arduino", "ch340", "usb serial", "usb-serial", "atmega", "uno")


def now_local_iso() -> str:
    """Return current local timestamp in ISO-8601 format with seconds precision."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_valid_number(value: Any) -> bool:
    """Return True if value is an int or float (excluding booleans, NaN, Inf)."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def compute_moisture_percent(
    soil_raw: Optional[int], dry_raw: int, wet_raw: int
) -> Optional[float]:
    """
    Convert a 10-bit raw ADC reading [0..1023] to moisture percentage [0.0..100.0].
    Handles both sensor polarities automatically:
      - Inverse polarity (dry_raw > wet_raw, e.g. 1023 dry -> 350 wet)
      - Direct polarity  (dry_raw < wet_raw, e.g. 200 dry  -> 850 wet)
    """
    if soil_raw is None:
        return None
    span = wet_raw - dry_raw
    if span == 0:
        return None
    raw_pct = ((float(soil_raw) - float(dry_raw)) / float(span)) * 100.0
    clamped = max(0.0, min(100.0, raw_pct))
    return round(clamped, 1)


def classify_soil_moisture(
    moisture_percent: Optional[float],
    soil_raw: Optional[int],
    dry_threshold_pct: float,
    wet_threshold_pct: float,
) -> Dict[str, Optional[str]]:
    """
    Produce soil condition and advisory watering recommendation from moisture %.
    Never claims automated watering.
    """
    if moisture_percent is None:
        return {
            "soil_condition": None,
            "watering_recommendation": None,
            "recommendation_explanation": None,
        }

    raw_note = f" (raw ADC: {soil_raw})" if soil_raw is not None else ""

    if moisture_percent < dry_threshold_pct:
        return {
            "soil_condition": "Dry",
            "watering_recommendation": "Watering recommended.",
            "recommendation_explanation": (
                f"Measured soil moisture is {moisture_percent:.1f}%{raw_note}, "
                f"which falls below your Dry threshold of {dry_threshold_pct:.0f}%. "
                "Root-zone moisture is depleted; manual watering is advised."
            ),
        }

    if moisture_percent < wet_threshold_pct:
        return {
            "soil_condition": "Moderate",
            "watering_recommendation": "Monitor moisture.",
            "recommendation_explanation": (
                f"Measured soil moisture is {moisture_percent:.1f}%{raw_note}, "
                f"within the target Moderate range ({dry_threshold_pct:.0f}%–{wet_threshold_pct:.0f}%). "
                "Soil hydration is balanced; continue periodic monitoring."
            ),
        }

    return {
        "soil_condition": "Wet",
        "watering_recommendation": "No immediate watering required.",
        "recommendation_explanation": (
            f"Measured soil moisture is {moisture_percent:.1f}%{raw_note}, "
            f"at or above your Wet threshold of {wet_threshold_pct:.0f}%. "
            "Soil holds ample moisture; hold off on watering to prevent root saturation."
        ),
    }


def classify_temperature(temp_c: Optional[float]) -> Optional[str]:
    """Classify ambient temperature in Celsius. Distinguishes None from 0.0°C."""
    if temp_c is None:
        return None
    if temp_c < 10.0:
        return "Cold"
    if temp_c < 18.0:
        return "Cool"
    if temp_c <= 30.0:
        return "Optimal"
    if temp_c <= 35.0:
        return "Warm"
    return "High Heat"


def classify_humidity(humidity_pct: Optional[float]) -> Optional[str]:
    """Classify relative air humidity %. Distinguishes None from 0.0%."""
    if humidity_pct is None:
        return None
    if humidity_pct < 35.0:
        return "Low Humidity"
    if humidity_pct <= 70.0:
        return "Optimal"
    return "High Humidity"


class ConfigStore:
    """Thread-safe local JSON configuration store for sensor calibration & thresholds."""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self._path.exists():
                self._save_locked()
                return
            try:
                raw_data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw_data, dict):
                    merged = dict(DEFAULT_CONFIG)
                    merged.update(raw_data)
                    self._validate_dict(merged)
                    self._config = merged
            except Exception:
                # Fall back to safe defaults if config file was corrupted manually
                self._config = dict(DEFAULT_CONFIG)
                self._save_locked()

    def _save_locked(self) -> None:
        tmp_path = self._path.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(self._config, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp_path, self._path)

    @staticmethod
    def _validate_dict(candidate: Dict[str, Any]) -> None:
        dry_raw = candidate.get("dry_raw")
        wet_raw = candidate.get("wet_raw")
        dry_thresh = candidate.get("dry_threshold_pct")
        wet_thresh = candidate.get("wet_threshold_pct")

        if not is_valid_number(dry_raw) or not (0 <= int(dry_raw) <= 1023):
            raise ValueError("Dry calibration value must be an integer between 0 and 1023.")
        if not is_valid_number(wet_raw) or not (0 <= int(wet_raw) <= 1023):
            raise ValueError("Wet calibration value must be an integer between 0 and 1023.")

        dry_int = int(round(float(dry_raw)))
        wet_int = int(round(float(wet_raw)))
        if dry_int == wet_int:
            raise ValueError("Dry and Wet calibration readings cannot be identical.")
        if abs(dry_int - wet_int) < 10:
            raise ValueError(
                "Dry and Wet calibration readings must differ by at least 10 ADC counts for reliable resolution."
            )

        if not is_valid_number(dry_thresh) or not is_valid_number(wet_thresh):
            raise ValueError("Moisture thresholds must be valid numbers.")

        dry_f = round(float(dry_thresh), 1)
        wet_f = round(float(wet_thresh), 1)
        if not (1.0 <= dry_f < wet_f <= 99.0):
            raise ValueError(
                "Thresholds must satisfy: 1% <= Dry Threshold < Wet Threshold <= 99%."
            )

        candidate["dry_raw"] = dry_int
        candidate["wet_raw"] = wet_int
        candidate["dry_threshold_pct"] = dry_f
        candidate["wet_threshold_pct"] = wet_f
        candidate["calibrated"] = bool(candidate.get("calibrated", False))

    def get(self) -> Dict[str, Any]:
        with self._lock:
            cfg = dict(self._config)
            cfg["sensor_polarity"] = (
                "inverse_decreasing"
                if cfg["dry_raw"] > cfg["wet_raw"]
                else "direct_increasing"
            )
            return cfg

    def update(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            candidate = dict(self._config)
            calibration_changed = False

            if "dry_raw" in payload:
                candidate["dry_raw"] = payload["dry_raw"]
                calibration_changed = True
            if "wet_raw" in payload:
                candidate["wet_raw"] = payload["wet_raw"]
                calibration_changed = True
            if "dry_threshold_pct" in payload:
                candidate["dry_threshold_pct"] = payload["dry_threshold_pct"]
            if "wet_threshold_pct" in payload:
                candidate["wet_threshold_pct"] = payload["wet_threshold_pct"]

            if calibration_changed:
                candidate["calibrated"] = True
                candidate["calibrated_at"] = now_local_iso()

            self._validate_dict(candidate)
            self._config = candidate
            self._save_locked()
            return self.get()

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            self._config = dict(DEFAULT_CONFIG)
            self._save_locked()
            return self.get()


class SerialMonitorService:
    """
    Manages exclusive PySerial connection, background JSON line ingestion,
    strict sensor validation, disconnection recovery, and rolling history.
    """

    def __init__(
        self,
        config_store: ConfigStore,
        serial_factory: Optional[Callable[..., Any]] = None,
        port_lister: Optional[Callable[[], List[Any]]] = None,
    ) -> None:
        self._config_store = config_store
        self._serial_factory = serial_factory or serial.Serial
        self._port_lister = port_lister or serial.tools.list_ports.comports

        self._lock = threading.RLock()
        self._serial: Optional[Any] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        # Connection state
        self._connected: bool = False
        self._port: Optional[str] = None
        self._baudrate: int = DEFAULT_BAUDRATE
        self._connected_at: Optional[str] = None
        self._connected_monotonic: Optional[float] = None

        # Telemetry state (never pre-populated with fake data)
        self._current_raw_packet: Optional[Dict[str, Any]] = None
        self._last_update_iso: Optional[str] = None
        self._last_update_monotonic: Optional[float] = None
        self._packets_received: int = 0
        self._malformed_packets: int = 0

        # Last valid temperature tracking (for Requirement 3B without violating Requirement 9)
        self._last_valid_temperature: Optional[float] = None
        self._last_valid_temperature_at: Optional[str] = None

        # Diagnostics & rolling session buffers
        self._serial_error: Optional[str] = None
        self._sensor_error: Optional[str] = None
        self._error_log: deque = deque(maxlen=MAX_ERROR_LOG_ENTRIES)
        self._history: deque = deque(maxlen=MAX_HISTORY_POINTS)

    def _record_error_locked(self, category: str, message: str) -> None:
        entry = {
            "timestamp": now_local_iso(),
            "category": category,
            "message": message,
        }
        # Avoid spamming identical consecutive error log rows every 2 seconds
        if self._error_log and self._error_log[0]["message"] == message:
            self._error_log[0]["timestamp"] = entry["timestamp"]
            self._error_log[0]["count"] = self._error_log[0].get("count", 1) + 1
            return
        entry["count"] = 1
        self._error_log.appendleft(entry)

    def list_ports(self) -> List[Dict[str, Any]]:
        """Discover currently attached serial COM ports."""
        discovered: List[Dict[str, Any]] = []
        try:
            ports = self._port_lister()
        except Exception as exc:
            with self._lock:
                self._serial_error = f"Port discovery error: {exc}"
                self._record_error_locked("serial", self._serial_error)
            return []

        for info in ports:
            device = getattr(info, "device", "") or ""
            description = getattr(info, "description", "") or device
            manufacturer = getattr(info, "manufacturer", "") or ""
            hwid = getattr(info, "hwid", "") or ""
            vid = getattr(info, "vid", None)
            pid = getattr(info, "pid", None)

            haystack = f"{description} {manufacturer} {hwid}".lower()
            is_arduino = (vid in ARDUINO_VIDS) or any(
                kw in haystack for kw in ARDUINO_KEYWORDS
            )

            discovered.append(
                {
                    "port": device,
                    "description": description,
                    "manufacturer": manufacturer,
                    "hwid": hwid,
                    "vid": vid,
                    "pid": pid,
                    "is_arduino_likely": bool(is_arduino),
                }
            )

        # Sort likely Arduino ports first, then alphabetically by port device
        discovered.sort(key=lambda item: (not item["is_arduino_likely"], item["port"]))
        return discovered

    def connect(self, port: str, baudrate: int = DEFAULT_BAUDRATE) -> Dict[str, Any]:
        """Open exclusive serial connection to the selected Arduino COM port."""
        cleaned_port = (port or "").strip()
        if not cleaned_port:
            raise ValueError("Please select a valid serial COM port.")

        try:
            baud_int = int(baudrate)
            if baud_int <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("Invalid serial baud rate.")

        # Cleanly disconnect any existing session first before opening a port
        self.disconnect(clear_errors=True)

        with self._lock:
            try:
                serial_kwargs: Dict[str, Any] = {
                    "port": cleaned_port,
                    "baudrate": baud_int,
                    "timeout": 1.0,
                }
                # Request OS-level exclusive port lock on platforms where PySerial supports it
                if os.name != "nt":
                    serial_kwargs["exclusive"] = True

                ser = self._serial_factory(**serial_kwargs)
            except PermissionError as exc:
                msg = (
                    f"Access denied opening {cleaned_port}. Close Arduino IDE Serial Monitor "
                    f"or any other program using {cleaned_port}, then try again."
                )
                self._serial_error = msg
                self._record_error_locked("serial", f"{msg} ({exc})")
                raise RuntimeError(msg) from exc
            except serial.SerialException as exc:
                raw_err = str(exc)
                if "PermissionError" in raw_err or "Access is denied" in raw_err:
                    msg = (
                        f"Port {cleaned_port} is busy (Access Denied). Close Arduino IDE "
                        f"Serial Monitor if it is open, then reconnect."
                    )
                else:
                    msg = f"Failed to open serial port {cleaned_port}: {raw_err}"
                self._serial_error = msg
                self._record_error_locked("serial", msg)
                raise RuntimeError(msg) from exc
            except Exception as exc:
                msg = f"Unexpected error opening {cleaned_port}: {exc}"
                self._serial_error = msg
                self._record_error_locked("serial", msg)
                raise RuntimeError(msg) from exc

            # Reset transient connection state; wait for genuine first reading
            try:
                if hasattr(ser, "reset_input_buffer"):
                    ser.reset_input_buffer()
            except Exception:
                pass

            self._serial = ser
            self._connected = True
            self._port = cleaned_port
            self._baudrate = baud_int
            self._connected_at = now_local_iso()
            self._connected_monotonic = time.monotonic()
            self._current_raw_packet = None
            self._last_update_iso = None
            self._last_update_monotonic = None
            self._packets_received = 0
            self._malformed_packets = 0
            self._serial_error = None
            self._sensor_error = None

            self._stop_event = threading.Event()
            stop_evt = self._stop_event
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                args=(ser, cleaned_port, stop_evt),
                name=f"SoilSenseSerialReader-{cleaned_port}",
                daemon=True,
            )
            self._reader_thread.start()

            return self.get_status()

    def disconnect(self, clear_errors: bool = False) -> Dict[str, Any]:
        """Safely stop reader thread and release the serial port handle."""
        thread_to_join: Optional[threading.Thread] = None
        ser_to_close: Optional[Any] = None

        with self._lock:
            self._stop_event.set()
            ser_to_close = self._serial
            self._serial = None
            self._connected = False
            self._port = None
            self._connected_at = None
            self._connected_monotonic = None
            # Clear live reading so stale numbers are never shown while disconnected
            self._current_raw_packet = None
            self._sensor_error = None
            if clear_errors:
                self._serial_error = None

            if (
                self._reader_thread is not None
                and self._reader_thread.is_alive()
                and self._reader_thread is not threading.current_thread()
            ):
                thread_to_join = self._reader_thread
            self._reader_thread = None

        if ser_to_close is not None:
            try:
                ser_to_close.close()
            except Exception:
                pass

        if thread_to_join is not None:
            thread_to_join.join(timeout=2.0)

        return self.get_status()

    def _handle_unexpected_disconnect(self, ser: Any, port_name: str, reason: str) -> None:
        with self._lock:
            if self._serial is not ser:
                return
            self._stop_event.set()
            self._serial = None
            self._connected = False
            self._port = None
            self._connected_at = None
            self._connected_monotonic = None
            self._current_raw_packet = None
            self._sensor_error = None
            self._serial_error = (
                f"Disconnected unexpectedly from {port_name}: {reason}. "
                "Check the USB cable and click Connect to resume."
            )
            self._record_error_locked("serial", self._serial_error)

        try:
            ser.close()
        except Exception:
            pass

    def _reader_loop(self, ser: Any, port_name: str, stop_event: threading.Event) -> None:
        """Background thread reading newline-delimited JSON packets from Arduino."""
        while not stop_event.is_set():
            try:
                if not getattr(ser, "is_open", True):
                    self._handle_unexpected_disconnect(
                        ser, port_name, "Serial port closed unexpectedly"
                    )
                    return

                raw_bytes = ser.readline()
            except (serial.SerialException, OSError) as exc:
                if not stop_event.is_set():
                    self._handle_unexpected_disconnect(ser, port_name, str(exc))
                return
            except Exception as exc:
                if not stop_event.is_set():
                    self._handle_unexpected_disconnect(
                        ser, port_name, f"Serial read failure ({exc})"
                    )
                return

            if stop_event.is_set():
                return

            if not raw_bytes:
                # Timeout elapsed with no newline yet; check for silent non-Arduino port
                with self._lock:
                    if (
                        self._serial is ser
                        and self._connected
                        and self._packets_received == 0
                        and self._connected_monotonic is not None
                        and (time.monotonic() - self._connected_monotonic)
                        >= SILENT_STREAM_WARNING_SECONDS
                    ):
                        self._serial_error = (
                            f"No JSON readings received from {port_name} yet. "
                            "Verify that soil_sensor.ino is uploaded and 9600 baud is selected."
                        )
                continue

            try:
                line = raw_bytes.decode("utf-8", errors="replace").strip()
            except Exception:
                continue

            if not line:
                continue

            self._process_serial_line(ser, line)

    def _process_serial_line(self, ser: Any, line: str) -> None:
        """Parse and validate a single JSON line emitted by the Arduino firmware."""
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            snippet = line[:64] + ("..." if len(line) > 64 else "")
            with self._lock:
                if self._serial is not ser:
                    return
                self._malformed_packets += 1
                self._serial_error = (
                    f"Malformed non-JSON serial data received: '{snippet}'. "
                    "Upload soil_sensor.ino so Arduino sends structured JSON lines."
                )
                self._record_error_locked("serial", self._serial_error)
            return

        if not isinstance(payload, dict):
            with self._lock:
                if self._serial is not ser:
                    return
                self._malformed_packets += 1
                self._serial_error = "Invalid serial packet: expected a JSON object."
                self._record_error_locked("serial", self._serial_error)
            return

        validation_errors: List[str] = []

        # 1. Validate soil_raw (10-bit Arduino Uno ADC: 0..1023)
        soil_raw_val: Optional[int] = None
        if "soil_raw" not in payload or payload["soil_raw"] is None:
            validation_errors.append("Missing 'soil_raw' analog value.")
        elif not is_valid_number(payload["soil_raw"]):
            validation_errors.append("Invalid 'soil_raw' data type.")
        else:
            candidate_raw = int(round(float(payload["soil_raw"])))
            if 0 <= candidate_raw <= 1023:
                soil_raw_val = candidate_raw
            else:
                validation_errors.append(
                    f"Out-of-range 'soil_raw' value ({candidate_raw}); expected 0–1023."
                )

        # 2. Validate temperature (°C, DHT11 physical range, null allowed on DHT error)
        temp_val: Optional[float] = None
        raw_temp = payload.get("temperature", None)
        if raw_temp is None:
            # Explicit null from Arduino indicates unavailable DHT11 reading
            pass
        elif not is_valid_number(raw_temp):
            validation_errors.append("Invalid 'temperature' value.")
        else:
            candidate_t = round(float(raw_temp), 1)
            if -40.0 <= candidate_t <= 85.0:
                temp_val = candidate_t
            else:
                validation_errors.append(
                    f"Out-of-range temperature ({candidate_t} °C)."
                )

        # 3. Validate humidity (%, 0..100, null allowed on DHT error)
        humidity_val: Optional[float] = None
        raw_hum = payload.get("humidity", None)
        if raw_hum is None:
            pass
        elif not is_valid_number(raw_hum):
            validation_errors.append("Invalid 'humidity' value.")
        else:
            candidate_h = round(float(raw_hum), 1)
            if 0.0 <= candidate_h <= 100.0:
                humidity_val = candidate_h
            else:
                validation_errors.append(
                    f"Out-of-range humidity ({candidate_h}%)."
                )

        # 4. Check explicit firmware sensor error flag (e.g. DHT11_READ_FAILED)
        firmware_error = payload.get("error")
        if firmware_error:
            if firmware_error == "DHT11_READ_FAILED":
                validation_errors.append(
                    "DHT11 read failed — check D2 data wire, 5V, and GND connections."
                )
            else:
                validation_errors.append(f"Sensor firmware error: {firmware_error}")
        elif temp_val is None or humidity_val is None:
            validation_errors.append(
                "DHT11 temperature/humidity unavailable in latest packet."
            )

        timestamp_iso = now_local_iso()

        with self._lock:
            if self._serial is not ser:
                return

            self._packets_received += 1
            self._last_update_iso = timestamp_iso
            self._last_update_monotonic = time.monotonic()
            # Valid JSON arrived, so clear any previous serial framing error
            self._serial_error = None

            # Update current packet WITHOUT reusing previous values for failed sensors
            self._current_raw_packet = {
                "timestamp": timestamp_iso,
                "soil_raw": soil_raw_val,
                "temperature": temp_val,
                "humidity": humidity_val,
            }

            if temp_val is not None:
                self._last_valid_temperature = temp_val
                self._last_valid_temperature_at = timestamp_iso

            if validation_errors:
                self._sensor_error = " | ".join(validation_errors)
                self._record_error_locked("sensor", self._sensor_error)
            else:
                self._sensor_error = None

            self._history.append(
                {
                    "timestamp": timestamp_iso,
                    "soil_raw": soil_raw_val,
                    "temperature": temp_val,
                    "humidity": humidity_val,
                }
            )

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            if not self._connected:
                state = "DISCONNECTED"
            elif self._current_raw_packet is None:
                state = "AWAITING_DATA"
            else:
                state = "CONNECTED"

            seconds_since_update: Optional[float] = None
            if self._last_update_monotonic is not None:
                seconds_since_update = round(
                    max(0.0, time.monotonic() - self._last_update_monotonic), 1
                )

            return {
                "connected": self._connected,
                "state": state,
                "port": self._port,
                "baudrate": self._baudrate if self._connected else DEFAULT_BAUDRATE,
                "connected_at": self._connected_at,
                "waiting_for_first_reading": bool(
                    self._connected and self._current_raw_packet is None
                ),
                "last_update": self._last_update_iso,
                "seconds_since_update": seconds_since_update,
                "packets_received": self._packets_received,
                "malformed_packets": self._malformed_packets,
                "serial_error": self._serial_error,
                "sensor_error": self._sensor_error,
                "error_log": list(self._error_log),
            }

    def get_current_reading(self) -> Dict[str, Any]:
        cfg = self._config_store.get()
        with self._lock:
            status = self.get_status()
            pkt = (
                dict(self._current_raw_packet)
                if self._current_raw_packet is not None
                else None
            )
            last_valid_temp = self._last_valid_temperature
            last_valid_temp_at = self._last_valid_temperature_at

        if not status["connected"] or pkt is None:
            return {
                "status": status,
                "has_reading": False,
                "timestamp": None,
                "soil_raw": None,
                "moisture_percent": None,
                "soil_condition": None,
                "watering_recommendation": None,
                "recommendation_explanation": None,
                "temperature": None,
                "temperature_status": None,
                "last_valid_temperature": last_valid_temp,
                "last_valid_temperature_at": last_valid_temp_at,
                "humidity": None,
                "humidity_status": None,
                "config": cfg,
            }

        soil_raw = pkt["soil_raw"]
        temp_c = pkt["temperature"]
        humidity_pct = pkt["humidity"]

        moisture_pct = compute_moisture_percent(
            soil_raw, cfg["dry_raw"], cfg["wet_raw"]
        )
        soil_eval = classify_soil_moisture(
            moisture_pct,
            soil_raw,
            cfg["dry_threshold_pct"],
            cfg["wet_threshold_pct"],
        )

        temp_status = (
            classify_temperature(temp_c) if temp_c is not None else "Sensor Error"
        )
        humidity_status = (
            classify_humidity(humidity_pct)
            if humidity_pct is not None
            else "Sensor Error"
        )

        return {
            "status": status,
            "has_reading": True,
            "timestamp": pkt["timestamp"],
            "soil_raw": soil_raw,
            "moisture_percent": moisture_pct,
            "soil_condition": soil_eval["soil_condition"],
            "watering_recommendation": soil_eval["watering_recommendation"],
            "recommendation_explanation": soil_eval["recommendation_explanation"],
            "temperature": temp_c,
            "temperature_status": temp_status,
            "last_valid_temperature": last_valid_temp,
            "last_valid_temperature_at": last_valid_temp_at,
            "humidity": humidity_pct,
            "humidity_status": humidity_status,
            "config": cfg,
        }

    def get_history(self, limit: int = MAX_HISTORY_POINTS) -> Dict[str, Any]:
        cfg = self._config_store.get()
        safe_limit = max(1, min(MAX_HISTORY_POINTS, int(limit)))

        with self._lock:
            items = list(self._history)[-safe_limit:]

        enriched: List[Dict[str, Any]] = []
        for entry in items:
            raw = entry["soil_raw"]
            enriched.append(
                {
                    "timestamp": entry["timestamp"],
                    "soil_raw": raw,
                    "moisture_percent": compute_moisture_percent(
                        raw, cfg["dry_raw"], cfg["wet_raw"]
                    ),
                    "temperature": entry["temperature"],
                    "humidity": entry["humidity"],
                }
            )

        return {
            "count": len(enriched),
            "max_points": MAX_HISTORY_POINTS,
            "readings": enriched,
        }


def create_app(
    config_path: Path = CONFIG_PATH,
    serial_factory: Optional[Callable[..., Any]] = None,
    port_lister: Optional[Callable[[], List[Any]]] = None,
) -> Flask:
    """Application factory for the Soil Sense Flask server."""
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )

    config_store = ConfigStore(path=config_path)
    monitor = SerialMonitorService(
        config_store=config_store,
        serial_factory=serial_factory,
        port_lister=port_lister,
    )

    app.extensions["config_store"] = config_store
    app.extensions["serial_monitor"] = monitor

    atexit.register(monitor.disconnect)

    @app.after_request
    def add_no_cache_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/ports")
    def api_ports():
        ports = monitor.list_ports()
        return jsonify({"ports": ports, "status": monitor.get_status()})

    @app.get("/api/status")
    def api_status():
        return jsonify(monitor.get_status())

    @app.post("/api/connect")
    def api_connect():
        payload = request.get_json(silent=True) or {}
        port = payload.get("port", "")
        baudrate = payload.get("baudrate", DEFAULT_BAUDRATE)
        try:
            status = monitor.connect(port=port, baudrate=baudrate)
            return jsonify({"ok": True, "status": status})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc), "status": monitor.get_status()}), 400
        except RuntimeError as exc:
            return jsonify({"ok": False, "error": str(exc), "status": monitor.get_status()}), 409

    @app.post("/api/disconnect")
    def api_disconnect():
        status = monitor.disconnect(clear_errors=True)
        return jsonify({"ok": True, "status": status})

    @app.get("/api/readings/current")
    def api_current_readings():
        return jsonify(monitor.get_current_reading())

    @app.get("/api/readings/history")
    def api_historical_readings():
        raw_limit = request.args.get("limit", str(MAX_HISTORY_POINTS))
        try:
            limit = int(raw_limit)
        except ValueError:
            limit = MAX_HISTORY_POINTS
        return jsonify(monitor.get_history(limit=limit))

    @app.post("/api/readings/history/clear")
    def api_clear_history():
        monitor.clear_history()
        return jsonify({"ok": True, "history": monitor.get_history()})

    @app.get("/api/config")
    def api_get_config():
        return jsonify({"config": config_store.get()})

    @app.post("/api/config")
    def api_update_config():
        payload = request.get_json(silent=True) or {}
        try:
            updated = config_store.update(payload)
            return jsonify(
                {
                    "ok": True,
                    "config": updated,
                    "current": monitor.get_current_reading(),
                }
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc), "config": config_store.get()}), 400

    @app.post("/api/config/reset")
    def api_reset_config():
        reset_cfg = config_store.reset()
        return jsonify(
            {
                "ok": True,
                "config": reset_cfg,
                "current": monitor.get_current_reading(),
            }
        )

    return app


app = create_app()

if __name__ == "__main__":
    print("=" * 62)
    print("  SOIL SENSE - Smart Soil Monitoring System")
    print("  Local Dashboard URL : http://127.0.0.1:5000")
    print("  Mode                : USB Serial (100% Offline Ready)")
    print("=" * 62)
    # use_reloader=False ensures a single process owns the USB serial port
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)

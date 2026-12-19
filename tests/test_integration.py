"""
Automated Frontend + Backend Integration Tests for SOIL SENSE.

NOTE: All serial tests in this suite use a simulated in-memory PySerial stream
(SimulatedSerialPort) rather than physical Arduino Uno hardware.
"""

from __future__ import annotations

import queue
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import serial

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app


class SimulatedSerialPort:
    """Thread-safe simulated PySerial object feeding raw bytes to SerialMonitorService."""

    def __init__(self, port: str, baudrate: int = 9600, timeout: float = 1.0, **kwargs):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.is_open = True
        self._rx_queue: "queue.Queue[object]" = queue.Queue()

    def push_line(self, text: str) -> None:
        if not text.endswith("\n"):
            text += "\n"
        self._rx_queue.put(text.encode("utf-8"))

    def trigger_usb_disconnect(self) -> None:
        self._rx_queue.put(
            serial.SerialException("ClearCommError failed: USB device unplugged")
        )

    def reset_input_buffer(self) -> None:
        while not self._rx_queue.empty():
            try:
                self._rx_queue.get_nowait()
            except queue.Empty:
                break

    def readline(self) -> bytes:
        if not self.is_open:
            raise serial.SerialException("Port is closed")
        try:
            item = self._rx_queue.get(timeout=0.08)
        except queue.Empty:
            return b""
        if isinstance(item, Exception):
            self.is_open = False
            raise item
        return item  # type: ignore[return-value]

    def close(self) -> None:
        self.is_open = False


class SoilSenseIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self._tmp_dir.name) / "config.json"
        self.active_sim_serial: SimulatedSerialPort | None = None

        def fake_serial_factory(**kwargs):
            port = kwargs.get("port", "COM9")
            if port == "COM_BUSY":
                raise serial.SerialException("could not open port 'COM_BUSY': Access is denied.")
            self.active_sim_serial = SimulatedSerialPort(**kwargs)
            return self.active_sim_serial

        def fake_port_lister():
            return [
                SimpleNamespace(
                    device="COM3",
                    description="Arduino Uno (COM3)",
                    manufacturer="Arduino LLC",
                    hwid="USB VID:PID=2341:0043",
                    vid=0x2341,
                    pid=0x0043,
                ),
                SimpleNamespace(
                    device="COM1",
                    description="Communications Port (COM1)",
                    manufacturer="Standard",
                    hwid="ACPI\\PNP0501",
                    vid=None,
                    pid=None,
                ),
            ]

        self.app = create_app(
            config_path=self.config_path,
            serial_factory=fake_serial_factory,
            port_lister=fake_port_lister,
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.client.post("/api/disconnect")
        self._tmp_dir.cleanup()

    def _wait_until(self, predicate, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.03)
        self.fail("Timed out waiting for asynchronous serial condition")

    def test_01_offline_dashboard_html_and_local_assets(self) -> None:
        """Verify HTML and static vendor bundles load locally with zero external CDNs."""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("SOIL SENSE", html)
        self.assertIn("Smart Soil Monitoring System", html)

        # Ensure zero external http/https script or stylesheet URLs exist in index.html
        external_refs = re.findall(r'(?:src|href)=["\']https?://[^"\']+["\']', html)
        self.assertEqual(external_refs, [], f"Found unexpected external CDN refs: {external_refs}")

        for asset in (
            "/static/css/style.css",
            "/static/js/dashboard.js",
            "/static/vendor/chart.umd.min.js",
            "/static/vendor/lucide.min.js",
        ):
            asset_res = self.client.get(asset)
            self.assertEqual(asset_res.status_code, 200, f"Missing asset {asset}")
            self.assertGreater(len(asset_res.data), 1000)
            asset_res.close()

    def test_02_disconnected_state_never_fabricates_readings(self) -> None:
        """Verify initial state is DISCONNECTED with null measurements."""
        data = self.client.get("/api/readings/current").get_json()
        self.assertEqual(data["status"]["state"], "DISCONNECTED")
        self.assertFalse(data["status"]["connected"])
        self.assertFalse(data["has_reading"])
        self.assertIsNone(data["soil_raw"])
        self.assertIsNone(data["moisture_percent"])
        self.assertIsNone(data["temperature"])
        self.assertIsNone(data["humidity"])

    def test_03_port_discovery_and_busy_port_handling(self) -> None:
        """Verify Arduino port discovery sorting and clear error on busy COM port."""
        ports_res = self.client.get("/api/ports").get_json()
        self.assertEqual(len(ports_res["ports"]), 2)
        self.assertEqual(ports_res["ports"][0]["port"], "COM3")
        self.assertTrue(ports_res["ports"][0]["is_arduino_likely"])

        busy_res = self.client.post("/api/connect", json={"port": "COM_BUSY", "baudrate": 9600})
        self.assertEqual(busy_res.status_code, 409)
        self.assertIn("Serial Monitor", busy_res.get_json()["error"])

    def test_04_loading_state_valid_json_zero_values_and_dht_failure(self) -> None:
        """Verify loading state, valid packets, 0 vs null distinction, and non-silent failure."""
        conn_res = self.client.post("/api/connect", json={"port": "COM3", "baudrate": 9600})
        self.assertEqual(conn_res.status_code, 200)

        # Immediately after connecting, before first packet: AWAITING_DATA loading state
        initial = self.client.get("/api/readings/current").get_json()
        self.assertEqual(initial["status"]["state"], "AWAITING_DATA")
        self.assertTrue(initial["status"]["waiting_for_first_reading"])
        self.assertFalse(initial["has_reading"])

        assert self.active_sim_serial is not None

        # Push valid JSON packet
        self.active_sim_serial.push_line('{"soil_raw":650,"temperature":28.4,"humidity":65.0}')
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["packets_received"] == 1
        )

        cur = self.client.get("/api/readings/current").get_json()
        self.assertEqual(cur["status"]["state"], "CONNECTED")
        self.assertTrue(cur["has_reading"])
        self.assertEqual(cur["soil_raw"], 650)
        self.assertAlmostEqual(cur["moisture_percent"], 55.4, places=1)
        self.assertEqual(cur["soil_condition"], "Moderate")
        self.assertEqual(cur["watering_recommendation"], "Monitor moisture.")
        self.assertEqual(cur["temperature"], 28.4)
        self.assertEqual(cur["temperature_status"], "Optimal")
        self.assertEqual(cur["humidity"], 65.0)
        self.assertEqual(cur["humidity_status"], "Optimal")

        # Push valid ZERO readings (must NOT be treated as unavailable!)
        self.active_sim_serial.push_line('{"soil_raw":0,"temperature":0.0,"humidity":0.0}')
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["packets_received"] == 2
        )

        zero_cur = self.client.get("/api/readings/current").get_json()
        self.assertEqual(zero_cur["soil_raw"], 0)
        self.assertEqual(zero_cur["temperature"], 0.0)
        self.assertEqual(zero_cur["temperature_status"], "Cold")
        self.assertEqual(zero_cur["humidity"], 0.0)
        self.assertEqual(zero_cur["humidity_status"], "Low Humidity")

        # Push DHT11 failure packet: must NOT silently keep previous 0.0°C reading!
        self.active_sim_serial.push_line(
            '{"soil_raw":950,"temperature":null,"humidity":null,"error":"DHT11_READ_FAILED"}'
        )
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["packets_received"] == 3
        )

        failed_cur = self.client.get("/api/readings/current").get_json()
        self.assertEqual(failed_cur["soil_raw"], 950)
        self.assertEqual(failed_cur["soil_condition"], "Dry")
        self.assertEqual(failed_cur["watering_recommendation"], "Watering recommended.")
        self.assertIsNone(failed_cur["temperature"])
        self.assertEqual(failed_cur["temperature_status"], "Sensor Error")
        self.assertEqual(failed_cur["last_valid_temperature"], 0.0)
        self.assertIsNone(failed_cur["humidity"])
        self.assertEqual(failed_cur["humidity_status"], "Sensor Error")
        self.assertIn("DHT11", failed_cur["status"]["sensor_error"])

        hist = self.client.get("/api/readings/history").get_json()
        self.assertEqual(hist["count"], 3)
        self.assertIsNone(hist["readings"][-1]["temperature"])

    def test_05_both_calibration_polarities_and_persistence(self) -> None:
        """Verify calibration works for both decreasing-with-moisture and increasing-with-moisture probes."""
        self.client.post("/api/connect", json={"port": "COM3", "baudrate": 9600})
        assert self.active_sim_serial is not None
        self.active_sim_serial.push_line('{"soil_raw":550,"temperature":24.0,"humidity":52.0}')
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["packets_received"] == 1
        )

        # 1. Direct polarity sensor (raw INCREASES with moisture: 200 dry -> 900 wet)
        cal_res = self.client.post("/api/config", json={"dry_raw": 200, "wet_raw": 900})
        self.assertEqual(cal_res.status_code, 200)
        cal_json = cal_res.get_json()
        self.assertTrue(cal_json["config"]["calibrated"])
        self.assertEqual(cal_json["config"]["sensor_polarity"], "direct_increasing")
        # (550 - 200) / (900 - 200) = 350 / 700 = 50.0%
        self.assertEqual(cal_json["current"]["moisture_percent"], 50.0)

        # 2. Inverse polarity sensor (raw DECREASES with moisture: 900 dry -> 200 wet)
        inv_res = self.client.post("/api/config", json={"dry_raw": 900, "wet_raw": 200})
        self.assertEqual(inv_res.status_code, 200)
        self.assertEqual(inv_res.get_json()["config"]["sensor_polarity"], "inverse_decreasing")
        self.assertEqual(inv_res.get_json()["current"]["moisture_percent"], 50.0)

        # 3. Reset calibration
        rst_res = self.client.post("/api/config/reset")
        self.assertEqual(rst_res.status_code, 200)
        self.assertFalse(rst_res.get_json()["config"]["calibrated"])

    def test_06_malformed_serial_and_unexpected_usb_disconnect_recovery(self) -> None:
        """Verify malformed non-JSON lines and unexpected USB unplug + reconnect."""
        self.client.post("/api/connect", json={"port": "COM3", "baudrate": 9600})
        assert self.active_sim_serial is not None

        # Simulate old plain-text sketch line
        self.active_sim_serial.push_line("----- SENSOR READINGS -----")
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["malformed_packets"] == 1
        )
        st = self.client.get("/api/status").get_json()
        self.assertIn("Malformed non-JSON", st["serial_error"])

        # Simulate unexpected USB cable unplug
        self.active_sim_serial.trigger_usb_disconnect()
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["state"] == "DISCONNECTED"
        )
        disc_cur = self.client.get("/api/readings/current").get_json()
        self.assertFalse(disc_cur["status"]["connected"])
        self.assertFalse(disc_cur["has_reading"])
        self.assertIn("Disconnected unexpectedly", disc_cur["status"]["serial_error"])

        # Reconnect without restarting server
        reconn = self.client.post("/api/connect", json={"port": "COM3", "baudrate": 9600})
        self.assertEqual(reconn.status_code, 200)
        assert self.active_sim_serial is not None
        self.active_sim_serial.push_line('{"soil_raw":400,"temperature":26.0,"humidity":60.0}')
        self._wait_until(
            lambda: self.client.get("/api/status").get_json()["state"] == "CONNECTED"
        )
        live_after_reconn = self.client.get("/api/readings/current").get_json()
        self.assertEqual(live_after_reconn["soil_condition"], "Wet")
        self.assertEqual(
            live_after_reconn["watering_recommendation"],
            "No immediate watering required.",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

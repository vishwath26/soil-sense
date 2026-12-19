# SOIL SENSE — Smart Soil Monitoring System

A real-time, 100% locally hosted IoT Soil Moisture, Temperature, and Air Humidity Monitoring Web Application designed for **Arduino Uno over USB Serial**.

Built to operate completely **offline without Wi-Fi, cloud services, external databases, or extra hardware**:

```text
Arduino Uno (A0 Soil Probe + D2 DHT11)
        │  USB Cable (9600 baud, newline-delimited JSON)
        ▼
Python Flask + PySerial Backend (127.0.0.1:5000)
        │  Local Loopback HTTP REST API
        ▼
SOIL SENSE Web Dashboard (HTML5 + CSS3 + Vanilla JS + Bundled Chart.js & Lucide)
```

---

## 1. Hardware Components Used

This project uses **only** the following components:

1. **Arduino Uno**
2. **Soil Moisture Sensor** (analog output module or capacitive analog probe)
3. **DHT11 Temperature & Humidity Sensor**
4. **Breadboard**
5. **Jumper Wires**
6. **USB Type-A/Type-C to Type-B Cable** (connected directly to your laptop)

---

## 2. Project Structure

```text
soil-sense/
├── app.py                   # Flask web server, PySerial manager & validation engine
├── launch.py                # One-command launcher (starts server + opens browser)
├── start.bat                # Windows double-click startup script
├── start.sh                 # macOS / Linux startup script
├── requirements.txt         # Minimal Python dependencies (flask, pyserial)
├── config.json              # Auto-generated local calibration & threshold config
├── arduino/
│   └── soil_sensor/
│       ├── soil_sensor.ino  # Structured JSON Arduino Uno firmware
│       └── DHT.h            # Self-contained AVR DHT11/DHT22 driver
├── templates/
│   └── index.html           # Soil Sense responsive dashboard template
├── static/
│   ├── css/
│   │   └── style.css        # Modern dark-forest & clean neutral AgTech styles
│   ├── js/
│   │   └── dashboard.js     # Real-time polling, gauge, Chart.js & calibration UI
│   └── vendor/              # Locally bundled offline frontend libraries
│       ├── chart.umd.min.js # Chart.js v4 (works 100% without internet)
│       └── lucide.min.js    # Lucide icons bundle (works 100% without internet)
└── tests/
    └── test_integration.py  # Automated simulated-serial & API integration tests
```

---

## 3. Breadboard Wiring Instructions

> **Safety First:** Unplug the Arduino USB cable from your laptop while wiring components on the breadboard.

### Step A — Breadboard Power Rails
Because both the Soil Moisture Sensor and the DHT11 require **5V** and **GND**, distribute power across the breadboard rails:

| Arduino Uno Pin | Breadboard Destination |
| :--- | :--- |
| **`5V`** | Breadboard **`+` (Red) Power Rail** |
| **`GND`** | Breadboard **`-` (Blue/Black) Ground Rail** |

### Step B — Soil Moisture Sensor Wiring
> **Important:** If your soil sensor includes a small 4-pin comparator board (`VCC`, `GND`, `DO`, `AO`) wired to a 2-prong probe, connect the two probe pins to the comparator input pins (polarity does not matter for the 2-prong fork), and wire **`AO` (Analog Output)** — *not `DO`* — to Arduino **`A0`**.

| Soil Moisture Sensor Pin | Connect To |
| :--- | :--- |
| **`VCC`** | Breadboard **`+` (5V) Rail** |
| **`GND`** | Breadboard **`-` (GND) Rail** |
| **`AO`** / **`SIG`** / **`AOUT`** | Arduino Analog Pin **`A0`** |
| **`DO`** *(if present)* | Leave unconnected |

### Step C — DHT11 Temperature & Humidity Sensor Wiring
Most DHT11 modules come mounted on a 3-pin breakout PCB (`VCC/+`, `DATA/OUT/S`, `GND/-`) with an onboard pull-up resistor.

| DHT11 Module Pin | Connect To |
| :--- | :--- |
| **`VCC`** / **`+`** | Breadboard **`+` (5V) Rail** |
| **`DATA`** / **`OUT`** / **`S`** | Arduino Digital Pin **`2`** (`D2`) |
| **`GND`** / **`-`** | Breadboard **`-` (GND) Rail** |

*(Note: If you have a bare 4-pin blue DHT11 housing without a PCB, facing the front grille from left to right: Pin 1 = `5V`, Pin 2 = `Digital Pin 2`, Pin 3 = Unused, Pin 4 = `GND`.)*

---

## 4. Uploading the Arduino Firmware

1. Connect your **Arduino Uno** to your laptop via the USB cable.
2. Open **Arduino IDE** (v2.x or v1.8.x).
3. **Install the DHT11 Library** *(one-time setup inside Arduino IDE)*:
   - Open **Tools → Manage Libraries...** (or click the **Library Manager** books icon on the left sidebar).
   - Search for **`DHT sensor library`** by **Adafruit**.
   - Click **Install**.
   - When prompted *"Install library dependencies (`Adafruit Unified Sensor`)?"*, click **Install All**.
4. Open [`arduino/soil_sensor/soil_sensor.ino`](arduino/soil_sensor/soil_sensor.ino) in Arduino IDE.
5. Select your board and port:
   - **Tools → Board → Arduino AVR Boards → Arduino Uno**
   - **Tools → Port → `COMx (Arduino Uno)`** (note the COM port number, e.g., `COM3` or `COM4`).
6. Click the **Upload (`→`)** button and wait for **"Done uploading."**
7. *(Optional Verification)* Open **Tools → Serial Monitor**, set baud rate to **`9600 baud`**, and confirm you see clean JSON lines every 2 seconds:
   ```json
   {"soil_raw":650,"temperature":28.4,"humidity":65.0}
   ```
8. **CRITICAL:** **Close the Arduino IDE Serial Monitor** (or close Arduino IDE) after verifying! Only one program can hold a USB serial COM port open at a time.

---

## 5. Python Setup & Launching the Application

### Option A — Quick Launch on Windows (Recommended)
Double-click **`start.bat`** inside the `soil-sense` folder (or run it in PowerShell/Command Prompt):

```powershell
cd soil-sense
.\start.bat
```

`start.bat` automatically verifies/installs `flask` and `pyserial`, launches the backend server, and opens **`http://127.0.0.1:5000`** in your browser.

### Option B — Manual Command-Line Launch
1. Open a terminal inside `soil-sense/`:
   ```powershell
   cd soil-sense
   ```
2. Install dependencies *(only needed once)*:
   ```powershell
   python -m pip install -r requirements.txt
   ```
3. Launch the application:
   ```powershell
   python launch.py
   ```
   *(Or run `python app.py` and open `http://127.0.0.1:5000` manually in any web browser.)*

---

## 6. Connecting & Calibrating Your Soil Sensor

### Connecting to the Arduino
1. At the top of the **SOIL SENSE** dashboard, locate the **Arduino USB Serial Link** bar.
2. Click **Scan Ports** if you plugged in the Arduino after opening the page.
3. Choose your Arduino COM port from the dropdown (ports matching Arduino USB identifiers are tagged **`[Arduino]`**).
4. Ensure **`9600 baud`** is selected and click **Connect**.
5. Within ~2 seconds (after the Arduino Uno finishes its standard USB serial reset), live readings and charts begin updating automatically.

### Practical Sensor Calibration Procedure
Different soil probes (resistive vs. capacitive) and different soil mixes (sandy loam, potting mix, clay) produce very different raw analog readings. Some probes output **lower values in wet soil** (e.g., `1023` dry → `350` wet), while others output **higher values in wet soil** (e.g., `200` dry → `850` wet). **Soil Sense supports both automatically.**

1. **Record Dry Soil Reference (`0%`):**
   - Insert the clean, wiped probe into a sample of **completely dry soil** (the actual soil type your plant grows in).
   - Wait 5–10 seconds for the **Raw Soil Sensor Signal** card to stabilize.
   - In the **Soil Sensor Calibration** panel, click **Capture Live** under *Dry Soil Reference (0% Moisture)*.
2. **Record Wet Soil Reference (`100%`):**
   - Water a soil sample thoroughly until it reaches **sufficiently wet field capacity** (evenly saturated after excess surface water drains).
   - Insert the probe to the same depth and wait 5–10 seconds for the raw ADC reading to settle.
   - Click **Capture Live** under *Wet Soil Reference (100% Moisture)*.
3. **Save Calibration:**
   - Check the **Resulting Live Moisture** preview and click **Save Calibration**.
   - Your calibration points and thresholds are saved locally in `soil-sense/config.json` and persist across restarts.
4. **Adjust Plant Thresholds *(Optional)*:**
   - In the **Watering Recommendation** card, customize **Dry Below (%)** and **Wet At or Above (%)** for your specific crop or houseplant and click **Apply Thresholds**.
   - *Note:* Watering recommendations are **advisory only**; this system monitors soil health and does not automatically irrigate plants.

---

## 7. Backend REST API Summary

| Endpoint | Method | Purpose |
| :--- | :---: | :--- |
| `/` | `GET` | Serves the Soil Sense web dashboard |
| `/api/ports` | `GET` | Lists available USB serial COM ports on the laptop |
| `/api/status` | `GET` | Returns connection status, active port, packet counts & error logs |
| `/api/connect` | `POST` | Opens exclusive PySerial connection (`{"port": "COM3", "baudrate": 9600}`) |
| `/api/disconnect` | `POST` | Safely stops the serial reader thread and closes the COM port |
| `/api/readings/current` | `GET` | Returns current validated readings, status badges, and watering recommendation |
| `/api/readings/history` | `GET` | Returns rolling in-memory session telemetry history (`?limit=300`) |
| `/api/readings/history/clear` | `POST` | Clears current session historical chart buffer |
| `/api/config` | `GET` / `POST` | Reads or updates local sensor calibration and condition thresholds |
| `/api/config/reset` | `POST` | Resets calibration and thresholds back to baseline defaults |

---

## 8. Troubleshooting Guide

| Symptom / Error Message | Cause | Solution |
| :--- | :--- | :--- |
| **`Access denied opening COMx` / `Port is busy`** | Another application holds an exclusive lock on the serial port. | Close **Arduino IDE Serial Monitor** (and Serial Plotter), or any other terminal holding `COMx`, then click **Connect** again. |
| **`No USB serial ports detected`** | USB cable disconnected, power-only USB cable used, or missing USB-serial driver on clone Uno boards. | Check the USB cable connection. Open Windows **Device Manager → Ports (COM & LPT)**. If an unknown `USB2.0-Serial` device appears on a clone Uno, install the **CH340 USB driver**. |
| **`Malformed non-JSON serial data received`** | The Arduino is still running an older text-printing sketch (e.g., `----- SENSOR READINGS -----`) or wrong baud rate. | Upload [`arduino/soil_sensor/soil_sensor.ino`](arduino/soil_sensor/soil_sensor.ino) to the Arduino Uno and keep the dashboard set to **`9600 baud`**. |
| **Temperature & Humidity show `Unavailable` / `DHT11 read failed`** | Loose jumper wire on Pin `D2`, swapped `5V`/`GND`, or bare 4-pin DHT11 missing pull-up. | Verify DHT11 `VCC -> 5V`, `GND -> GND`, and `DATA -> Digital Pin 2`. Notice that **Soil Moisture (`A0`) continues working normally** even if the DHT11 wire comes loose. |
| **Raw soil value stays stuck at `1023` or `0`** | Analog wire connected to wrong pin, or connected to `DO` (Digital Output) instead of `AO` (Analog Output). | Confirm the sensor's **`AO`** pin goes to Arduino **`A0`**, and `VCC`/`GND` are firmly seated in the powered breadboard rails. |
| **`Disconnected unexpectedly from COMx`** | USB cable bumped or unplugged during live monitoring. | Re-seat the USB cable, click **Scan Ports**, and click **Connect** — no server restart is needed. |

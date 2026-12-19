/* ==========================================================================
   SOIL SENSE — Smart Soil Monitoring System
   Frontend Telemetry Controller (Vanilla JS + Chart.js + Lucide)
   Strictly renders real Arduino serial readings — zero fabricated data.
   ========================================================================== */

(function () {
  "use strict";

  const POLL_INTERVAL_MS = 1500;
  const PORT_SCAN_INTERVAL_MS = 6000;

  // Application state
  const state = {
    connected: false,
    connState: "DISCONNECTED", // DISCONNECTED | AWAITING_DATA | CONNECTED
    activePort: null,
    latestSoilRaw: null,
    config: {
      dry_raw: 1023,
      wet_raw: 350,
      calibrated: false,
      dry_threshold_pct: 35,
      wet_threshold_pct: 70,
    },
    configInputsInitialized: false,
    gaugeLength: 0,
    charts: {
      moisture: null,
      temperature: null,
      humidity: null,
    },
    pollBusy: false,
  };

  // Cached DOM Elements
  const el = {
    liveDateTime: document.getElementById("liveDateTime"),
    navConnectionBadge: document.getElementById("navConnectionBadge"),
    navConnectionText: document.getElementById("navConnectionText"),
    deckStatusTag: document.getElementById("deckStatusTag"),
    connectionHint: document.getElementById("connectionHint"),
    portSelect: document.getElementById("portSelect"),
    baudSelect: document.getElementById("baudSelect"),
    refreshPortsBtn: document.getElementById("refreshPortsBtn"),
    connectBtn: document.getElementById("connectBtn"),
    disconnectBtn: document.getElementById("disconnectBtn"),
    serialErrorBanner: document.getElementById("serialErrorBanner"),
    serialErrorMessage: document.getElementById("serialErrorMessage"),

    calibrationModeText: document.getElementById("calibrationModeText"),
    soilConditionBadge: document.getElementById("soilConditionBadge"),
    gaugeValuePath: document.getElementById("gaugeValuePath"),
    moistureGaugeValue: document.getElementById("moistureGaugeValue"),
    moistureGaugeSubtext: document.getElementById("moistureGaugeSubtext"),
    legendDryThresh: document.getElementById("legendDryThresh"),
    legendModRange: document.getElementById("legendModRange"),
    legendWetThresh: document.getElementById("legendWetThresh"),

    tempStatusBadge: document.getElementById("tempStatusBadge"),
    tempValue: document.getElementById("tempValue"),
    tempUnit: document.getElementById("tempUnit"),
    tempHint: document.getElementById("tempHint"),
    lastValidTemp: document.getElementById("lastValidTemp"),

    humidityStatusBadge: document.getElementById("humidityStatusBadge"),
    humidityValue: document.getElementById("humidityValue"),
    humidityUnit: document.getElementById("humidityUnit"),
    humidityHint: document.getElementById("humidityHint"),

    rawSensorValue: document.getElementById("rawSensorValue"),
    adcFillBar: document.getElementById("adcFillBar"),
    adcDryMarker: document.getElementById("adcDryMarker"),
    adcWetMarker: document.getElementById("adcWetMarker"),
    adcLiveNeedle: document.getElementById("adcLiveNeedle"),
    adcPolarityNote: document.getElementById("adcPolarityNote"),

    recConditionBadge: document.getElementById("recConditionBadge"),
    recBanner: document.getElementById("recBanner"),
    recHeadline: document.getElementById("recHeadline"),
    recExplanation: document.getElementById("recExplanation"),

    thresholdForm: document.getElementById("thresholdForm"),
    dryThresholdInput: document.getElementById("dryThresholdInput"),
    wetThresholdInput: document.getElementById("wetThresholdInput"),
    thresholdSaveMsg: document.getElementById("thresholdSaveMsg"),

    calStatusBadge: document.getElementById("calStatusBadge"),
    calibrationForm: document.getElementById("calibrationForm"),
    dryRawInput: document.getElementById("dryRawInput"),
    wetRawInput: document.getElementById("wetRawInput"),
    captureDryBtn: document.getElementById("captureDryBtn"),
    captureWetBtn: document.getElementById("captureWetBtn"),
    calPolarityPreview: document.getElementById("calPolarityPreview"),
    calResultPreview: document.getElementById("calResultPreview"),
    calibrationSaveMsg: document.getElementById("calibrationSaveMsg"),
    resetCalibrationBtn: document.getElementById("resetCalibrationBtn"),

    historyCountBadge: document.getElementById("historyCountBadge"),
    clearHistoryBtn: document.getElementById("clearHistoryBtn"),
    moistureChartEmpty: document.getElementById("moistureChartEmpty"),
    temperatureChartEmpty: document.getElementById("temperatureChartEmpty"),
    humidityChartEmpty: document.getElementById("humidityChartEmpty"),

    sysConnStatus: document.getElementById("sysConnStatus"),
    sysPacketsCount: document.getElementById("sysPacketsCount"),
    sysSerialPort: document.getElementById("sysSerialPort"),
    sysBaudRate: document.getElementById("sysBaudRate"),
    sysLastUpdate: document.getElementById("sysLastUpdate"),
    sysUpdateAge: document.getElementById("sysUpdateAge"),
    sysErrorSummary: document.getElementById("sysErrorSummary"),
    sysMalformedCount: document.getElementById("sysMalformedCount"),
    errorLogPanel: document.getElementById("errorLogPanel"),
    errorLogList: document.getElementById("errorLogList"),
  };

  /* ------------------------------------------------------------------------
     Utility Helpers
     ------------------------------------------------------------------------ */

  function isPresentNumber(val) {
    return typeof val === "number" && Number.isFinite(val);
  }

  function formatShortTime(isoStr) {
    if (!isoStr) return "--";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    return dt.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    });
  }

  function updateClock() {
    const now = new Date();
    const datePart = now.toLocaleDateString([], {
      weekday: "short",
      year: "numeric",
      month: "short",
      day: "2-digit",
    });
    const timePart = now.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    });
    el.liveDateTime.textContent = `${datePart} • ${timePart}`;
  }

  function setBadge(badgeEl, text, variant) {
    badgeEl.textContent = text;
    badgeEl.className = `status-badge status-badge--${variant}`;
  }

  function showFeedback(targetEl, message, isError = false) {
    targetEl.textContent = message;
    targetEl.className = isError
      ? "save-feedback save-feedback--error"
      : "save-feedback";
    if (message) {
      window.clearTimeout(targetEl._hideTimer);
      targetEl._hideTimer = window.setTimeout(() => {
        targetEl.textContent = "";
      }, 4500);
    }
  }

  async function apiFetch(url, options = {}) {
    const fetchOpts = Object.assign(
      {
        headers: { "Content-Type": "application/json" },
      },
      options
    );
    const response = await fetch(url, fetchOpts);
    const data = await response.json();
    if (!response.ok) {
      const errMsg = data && data.error ? data.error : `HTTP ${response.status}`;
      throw new Error(errMsg);
    }
    return data;
  }

  /* ------------------------------------------------------------------------
     SVG Circular Gauge Initialization & Rendering
     ------------------------------------------------------------------------ */

  function initGauge() {
    const pathLen = el.gaugeValuePath.getTotalLength();
    state.gaugeLength = pathLen;
    el.gaugeValuePath.style.strokeDasharray = `${pathLen} ${pathLen}`;
    el.gaugeValuePath.style.strokeDashoffset = `${pathLen}`;
  }

  function setGaugePercent(pct, condition) {
    const len = state.gaugeLength || el.gaugeValuePath.getTotalLength();
    if (!isPresentNumber(pct)) {
      el.gaugeValuePath.style.strokeDashoffset = `${len}`;
      el.gaugeValuePath.style.stroke = "#94a3b8";
      return;
    }
    const clamped = Math.max(0, Math.min(100, pct));
    const offset = len * (1 - clamped / 100);
    el.gaugeValuePath.style.strokeDashoffset = `${offset}`;

    if (condition === "Dry") {
      el.gaugeValuePath.style.stroke = "#dc2626";
    } else if (condition === "Moderate") {
      el.gaugeValuePath.style.stroke = "#d97706";
    } else {
      el.gaugeValuePath.style.stroke = "#16794b";
    }
  }

  /* ------------------------------------------------------------------------
     Chart.js Initialization (3 Historical Monitoring Charts)
     ------------------------------------------------------------------------ */

  function createTelemetryChart(canvasId, label, borderColor, fillRgba, yBounds) {
    if (typeof Chart === "undefined") return null;
    const ctx = document.getElementById(canvasId);
    if (!ctx) return null;

    const yScale = {
      grid: { color: "rgba(15, 41, 30, 0.06)" },
      ticks: {
        color: "#687c71",
        font: { size: 11 },
      },
    };
    if (yBounds) {
      yScale.min = yBounds.min;
      yScale.max = yBounds.max;
    } else {
      yScale.suggestedMin = 10;
      yScale.suggestedMax = 40;
    }

    return new Chart(ctx, {
      type: "line",
      data: {
        labels: [],
        datasets: [
          {
            label: label,
            data: [],
            borderColor: borderColor,
            backgroundColor: fillRgba,
            borderWidth: 2.2,
            pointRadius: 2,
            pointHoverRadius: 4,
            fill: true,
            tension: 0.25,
            // Do NOT bridge across failed/null sensor readings
            spanGaps: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: {
          mode: "index",
          intersect: false,
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: "#0f291e",
            titleColor: "#f2f7f4",
            bodyColor: "#dcfce7",
            padding: 10,
            cornerRadius: 8,
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              color: "#687c71",
              maxTicksLimit: 6,
              maxRotation: 0,
              font: { size: 10 },
            },
          },
          y: yScale,
        },
      },
    });
  }

  function initCharts() {
    state.charts.moisture = createTelemetryChart(
      "moistureChart",
      "Soil Moisture (%)",
      "#16794b",
      "rgba(22, 121, 75, 0.12)",
      { min: 0, max: 100 }
    );

    state.charts.temperature = createTelemetryChart(
      "temperatureChart",
      "Temperature (°C)",
      "#d97706",
      "rgba(217, 119, 6, 0.12)",
      null
    );

    state.charts.humidity = createTelemetryChart(
      "humidityChart",
      "Air Humidity (%)",
      "#0d9488",
      "rgba(13, 148, 136, 0.12)",
      { min: 0, max: 100 }
    );
  }

  function updateCharts(historyPayload) {
    const readings = (historyPayload && historyPayload.readings) || [];
    const maxPoints = (historyPayload && historyPayload.max_points) || 300;
    el.historyCountBadge.textContent = `${readings.length} / ${maxPoints} samples`;

    const labels = readings.map((r) => formatShortTime(r.timestamp));
    const moistureSeries = readings.map((r) =>
      isPresentNumber(r.moisture_percent) ? r.moisture_percent : null
    );
    const tempSeries = readings.map((r) =>
      isPresentNumber(r.temperature) ? r.temperature : null
    );
    const humiditySeries = readings.map((r) =>
      isPresentNumber(r.humidity) ? r.humidity : null
    );

    const hasMoisture = moistureSeries.some(isPresentNumber);
    const hasTemp = tempSeries.some(isPresentNumber);
    const hasHumidity = humiditySeries.some(isPresentNumber);

    el.moistureChartEmpty.classList.toggle("hidden", hasMoisture);
    el.temperatureChartEmpty.classList.toggle("hidden", hasTemp);
    el.humidityChartEmpty.classList.toggle("hidden", hasHumidity);

    if (state.charts.moisture) {
      state.charts.moisture.data.labels = labels;
      state.charts.moisture.data.datasets[0].data = moistureSeries;
      state.charts.moisture.update("none");
    }
    if (state.charts.temperature) {
      state.charts.temperature.data.labels = labels;
      state.charts.temperature.data.datasets[0].data = tempSeries;
      state.charts.temperature.update("none");
    }
    if (state.charts.humidity) {
      state.charts.humidity.data.labels = labels;
      state.charts.humidity.data.datasets[0].data = humiditySeries;
      state.charts.humidity.update("none");
    }
  }

  /* ------------------------------------------------------------------------
     Serial Port Discovery & Connection Management
     ------------------------------------------------------------------------ */

  async function scanPorts(preserveSelection = true) {
    try {
      const data = await apiFetch("/api/ports");
      const ports = data.ports || [];
      const currentVal = preserveSelection ? el.portSelect.value : "";

      el.portSelect.innerHTML = "";

      if (ports.length === 0) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "No USB serial ports detected";
        el.portSelect.appendChild(opt);
      } else {
        ports.forEach((p) => {
          const opt = document.createElement("option");
          opt.value = p.port;
          const tag = p.is_arduino_likely ? " [Arduino]" : "";
          opt.textContent = `${p.port} — ${p.description}${tag}`;
          el.portSelect.appendChild(opt);
        });

        if (state.activePort && ports.some((p) => p.port === state.activePort)) {
          el.portSelect.value = state.activePort;
        } else if (currentVal && ports.some((p) => p.port === currentVal)) {
          el.portSelect.value = currentVal;
        } else {
          el.portSelect.value = ports[0].port;
        }
      }
    } catch (err) {
      renderSerialError(`Unable to list serial ports: ${err.message}`);
    }
  }

  async function handleConnect() {
    const selectedPort = el.portSelect.value;
    const selectedBaud = parseInt(el.baudSelect.value, 10) || 9600;
    if (!selectedPort) {
      renderSerialError(
        "No serial COM port selected. Plug in your Arduino Uno via USB and click Scan Ports."
      );
      return;
    }

    el.connectBtn.disabled = true;
    try {
      await apiFetch("/api/connect", {
        method: "POST",
        body: JSON.stringify({ port: selectedPort, baudrate: selectedBaud }),
      });
      await pollTelemetry();
    } catch (err) {
      renderSerialError(err.message);
      await pollTelemetry();
    }
  }

  async function handleDisconnect() {
    el.disconnectBtn.disabled = true;
    try {
      await apiFetch("/api/disconnect", { method: "POST" });
      await pollTelemetry();
    } catch (err) {
      renderSerialError(err.message);
    }
  }

  function renderSerialError(message) {
    if (message) {
      el.serialErrorMessage.textContent = message;
      el.serialErrorBanner.classList.remove("hidden");
    } else {
      el.serialErrorMessage.textContent = "";
      el.serialErrorBanner.classList.add("hidden");
    }
  }

  /* ------------------------------------------------------------------------
     Calibration & Threshold Preview + Persistence
     ------------------------------------------------------------------------ */

  function computeLocalMoisturePreview(rawVal, dryRaw, wetRaw) {
    if (!isPresentNumber(rawVal)) return null;
    if (!isPresentNumber(dryRaw) || !isPresentNumber(wetRaw) || dryRaw === wetRaw) {
      return null;
    }
    const pct = ((rawVal - dryRaw) / (wetRaw - dryRaw)) * 100;
    return Math.round(Math.max(0, Math.min(100, pct)) * 10) / 10;
  }

  function updateCalibrationPreviewUI() {
    const dryVal = parseInt(el.dryRawInput.value, 10);
    const wetVal = parseInt(el.wetRawInput.value, 10);

    if (Number.isNaN(dryVal) || Number.isNaN(wetVal) || dryVal === wetVal) {
      el.calPolarityPreview.textContent = "Invalid (Dry and Wet cannot match)";
      el.calResultPreview.textContent = "--";
      return;
    }

    if (dryVal > wetVal) {
      el.calPolarityPreview.textContent =
        "Inverse (raw decreases as moisture increases)";
    } else {
      el.calPolarityPreview.textContent =
        "Direct (raw increases as moisture increases)";
    }

    if (isPresentNumber(state.latestSoilRaw)) {
      const previewPct = computeLocalMoisturePreview(
        state.latestSoilRaw,
        dryVal,
        wetVal
      );
      el.calResultPreview.textContent = isPresentNumber(previewPct)
        ? `${previewPct.toFixed(1)}% (from raw ${state.latestSoilRaw})`
        : "--";
    } else {
      el.calResultPreview.textContent = "-- (Connect Arduino for live preview)";
    }
  }

  function syncConfigToUI(cfg) {
    if (!cfg) return;
    state.config = cfg;

    // Populate inputs once on startup or after explicit save/reset so typing isn't clobbered
    if (!state.configInputsInitialized) {
      el.dryRawInput.value = cfg.dry_raw;
      el.wetRawInput.value = cfg.wet_raw;
      el.dryThresholdInput.value = cfg.dry_threshold_pct;
      el.wetThresholdInput.value = cfg.wet_threshold_pct;
      state.configInputsInitialized = true;
    }

    // Update threshold legends
    const dryT = Math.round(cfg.dry_threshold_pct);
    const wetT = Math.round(cfg.wet_threshold_pct);
    el.legendDryThresh.textContent = dryT;
    el.legendModRange.textContent = `${dryT}–${wetT}`;
    el.legendWetThresh.textContent = wetT;

    // Update ADC scale markers
    const dryPos = Math.max(0, Math.min(100, (cfg.dry_raw / 1023) * 100));
    const wetPos = Math.max(0, Math.min(100, (cfg.wet_raw / 1023) * 100));
    el.adcDryMarker.style.left = `${dryPos}%`;
    el.adcWetMarker.style.left = `${wetPos}%`;
    el.adcPolarityNote.textContent = `Active calibration: Dry ${cfg.dry_raw} → Wet ${cfg.wet_raw}`;

    if (cfg.calibrated) {
      el.calibrationModeText.textContent = `Custom Calibrated (${cfg.dry_raw} → ${cfg.wet_raw})`;
      setBadge(el.calStatusBadge, "Sensor Calibrated", "green");
    } else {
      el.calibrationModeText.textContent = "Baseline Preset — Calibrate Sensor";
      setBadge(el.calStatusBadge, "Uncalibrated Preset", "amber");
    }

    updateCalibrationPreviewUI();
  }

  /* ------------------------------------------------------------------------
     Dashboard Rendering (Strictly Honest States)
     ------------------------------------------------------------------------ */

  function renderConnectionControls(status) {
    state.connected = Boolean(status.connected);
    state.connState = status.state || "DISCONNECTED";
    state.activePort = status.port || null;

    el.portSelect.disabled = state.connected;
    el.baudSelect.disabled = state.connected;
    el.refreshPortsBtn.disabled = state.connected;
    el.connectBtn.disabled = state.connected;
    el.disconnectBtn.disabled = !state.connected;

    renderSerialError(status.serial_error || null);

    if (status.state === "CONNECTED") {
      el.navConnectionBadge.className = "conn-pill conn-pill--connected";
      el.navConnectionText.textContent = `CONNECTED • ${status.port}`;
      el.deckStatusTag.className = "deck-tag deck-tag--connected";
      el.deckStatusTag.textContent = "RECEIVING LIVE DATA";
      el.connectionHint.textContent = `Streaming newline-delimited JSON from ${status.port} at ${status.baudrate} baud.`;
    } else if (status.state === "AWAITING_DATA") {
      el.navConnectionBadge.className = "conn-pill conn-pill--awaiting";
      el.navConnectionText.textContent = `CONNECTING • ${status.port}`;
      el.deckStatusTag.className = "deck-tag deck-tag--awaiting";
      el.deckStatusTag.textContent = "WAITING FOR FIRST READING";
      el.connectionHint.textContent = `Opened ${status.port}. Waiting ~2 seconds for Arduino Uno reboot and initial sensor packet...`;
    } else {
      el.navConnectionBadge.className = "conn-pill conn-pill--disconnected";
      el.navConnectionText.textContent = "DISCONNECTED";
      el.deckStatusTag.className = "deck-tag deck-tag--disconnected";
      el.deckStatusTag.textContent = "DISCONNECTED";
      el.connectionHint.textContent =
        "Select your Arduino Uno COM port and click Connect. Close Arduino IDE Serial Monitor before connecting.";
    }
  }

  function renderCurrentReading(payload) {
    const status = payload.status;
    renderConnectionControls(status);
    syncConfigToUI(payload.config);

    // Last successful temperature metadata (always clearly labeled with timestamp)
    if (isPresentNumber(payload.last_valid_temperature)) {
      el.lastValidTemp.textContent = `${payload.last_valid_temperature.toFixed(1)} °C at ${formatShortTime(
        payload.last_valid_temperature_at
      )}`;
    } else {
      el.lastValidTemp.textContent = "None recorded yet";
    }

    const canCaptureLive =
      status.state === "CONNECTED" && isPresentNumber(payload.soil_raw);
    el.captureDryBtn.disabled = !canCaptureLive;
    el.captureWetBtn.disabled = !canCaptureLive;

    // CASE 1: DISCONNECTED — Never show placeholder numbers as measurements
    if (!status.connected) {
      state.latestSoilRaw = null;
      setGaugePercent(null, null);
      el.moistureGaugeValue.textContent = "--";
      el.moistureGaugeSubtext.textContent = "DISCONNECTED";
      setBadge(el.soilConditionBadge, "Disconnected", "neutral");

      el.tempValue.textContent = "--";
      el.tempValue.classList.remove("metric-reading__number--unavailable");
      el.tempUnit.classList.remove("hidden");
      el.tempHint.textContent = "Arduino disconnected";
      setBadge(el.tempStatusBadge, "Disconnected", "neutral");

      el.humidityValue.textContent = "--";
      el.humidityValue.classList.remove("metric-reading__number--unavailable");
      el.humidityUnit.classList.remove("hidden");
      el.humidityHint.textContent = "Arduino disconnected";
      setBadge(el.humidityStatusBadge, "Disconnected", "neutral");

      el.rawSensorValue.textContent = "--";
      el.adcFillBar.style.width = "0%";
      el.adcLiveNeedle.classList.add("hidden");

      setBadge(el.recConditionBadge, "Disconnected", "neutral");
      el.recBanner.className = "rec-callout rec-callout--neutral";
      el.recHeadline.textContent = "Arduino Uno is disconnected";
      el.recExplanation.textContent =
        "Connect your Arduino Uno over USB serial to measure soil moisture and receive watering recommendations.";

      updateCalibrationPreviewUI();
      renderSystemDiagnostics(status);
      return;
    }

    // CASE 2: CONNECTED BUT AWAITING FIRST VALID PACKET (Loading state)
    if (!payload.has_reading) {
      state.latestSoilRaw = null;
      setGaugePercent(null, null);
      el.moistureGaugeValue.textContent = "...";
      el.moistureGaugeSubtext.textContent = "Loading first reading...";
      setBadge(el.soilConditionBadge, "Loading...", "amber");

      el.tempValue.textContent = "...";
      el.tempValue.classList.remove("metric-reading__number--unavailable");
      el.tempUnit.classList.add("hidden");
      el.tempHint.textContent = "Waiting for initial DHT11 sample...";
      setBadge(el.tempStatusBadge, "Loading...", "amber");

      el.humidityValue.textContent = "...";
      el.humidityValue.classList.remove("metric-reading__number--unavailable");
      el.humidityUnit.classList.add("hidden");
      el.humidityHint.textContent = "Waiting for initial DHT11 sample...";
      setBadge(el.humidityStatusBadge, "Loading...", "amber");

      el.rawSensorValue.textContent = "...";
      el.adcFillBar.style.width = "0%";
      el.adcLiveNeedle.classList.add("hidden");

      setBadge(el.recConditionBadge, "Loading...", "amber");
      el.recBanner.className = "rec-callout rec-callout--neutral";
      el.recHeadline.textContent = "Waiting for first sensor reading...";
      el.recExplanation.textContent =
        "Serial link established. Waiting for the Arduino Uno to complete its 2-second sampling cycle.";

      updateCalibrationPreviewUI();
      renderSystemDiagnostics(status);
      return;
    }

    // CASE 3: LIVE TELEMETRY RECEIVED
    // 3A. Soil Moisture & Raw ADC (handles 0 properly!)
    if (isPresentNumber(payload.soil_raw)) {
      state.latestSoilRaw = payload.soil_raw;
      el.rawSensorValue.textContent = String(payload.soil_raw);
      const rawPctWidth = Math.max(
        0,
        Math.min(100, (payload.soil_raw / 1023) * 100)
      );
      el.adcFillBar.style.width = `${rawPctWidth}%`;
      el.adcLiveNeedle.style.left = `${rawPctWidth}%`;
      el.adcLiveNeedle.classList.remove("hidden");
    } else {
      state.latestSoilRaw = null;
      el.rawSensorValue.textContent = "ERR";
      el.adcFillBar.style.width = "0%";
      el.adcLiveNeedle.classList.add("hidden");
    }

    if (isPresentNumber(payload.moisture_percent)) {
      const pct = payload.moisture_percent;
      const cond = payload.soil_condition;
      setGaugePercent(pct, cond);
      el.moistureGaugeValue.textContent = `${pct.toFixed(1)}%`;
      el.moistureGaugeSubtext.textContent = `Condition: ${cond}`;

      const condVariant =
        cond === "Dry" ? "red" : cond === "Moderate" ? "amber" : "green";
      setBadge(el.soilConditionBadge, cond, condVariant);
      setBadge(el.recConditionBadge, `${cond} Soil`, condVariant);

      const bannerVariant =
        cond === "Dry" ? "dry" : cond === "Moderate" ? "moderate" : "wet";
      el.recBanner.className = `rec-callout rec-callout--${bannerVariant}`;
      el.recHeadline.textContent = payload.watering_recommendation;
      el.recExplanation.textContent = payload.recommendation_explanation;
    } else {
      setGaugePercent(null, null);
      el.moistureGaugeValue.textContent = "Unavailable";
      el.moistureGaugeSubtext.textContent = "Invalid soil reading";
      setBadge(el.soilConditionBadge, "Sensor Error", "red");
      setBadge(el.recConditionBadge, "Unavailable", "red");
      el.recBanner.className = "rec-callout rec-callout--neutral";
      el.recHeadline.textContent = "Soil moisture reading unavailable";
      el.recExplanation.textContent =
        "Check the soil moisture sensor A0 analog jumper wire and calibration configuration.";
    }

    // 3B. Temperature (Distinguishes 0.0°C from null/unavailable!)
    if (isPresentNumber(payload.temperature)) {
      el.tempValue.textContent = payload.temperature.toFixed(1);
      el.tempValue.classList.remove("metric-reading__number--unavailable");
      el.tempUnit.classList.remove("hidden");
      el.tempHint.textContent = `Live reading at ${formatShortTime(payload.timestamp)}`;

      const tStat = payload.temperature_status || "Optimal";
      const tVariant =
        tStat === "Optimal"
          ? "green"
          : tStat === "High Heat" || tStat === "Cold"
          ? "red"
          : "amber";
      setBadge(el.tempStatusBadge, tStat, tVariant);
    } else {
      el.tempValue.textContent = "Unavailable";
      el.tempValue.classList.add("metric-reading__number--unavailable");
      el.tempUnit.classList.add("hidden");
      el.tempHint.textContent = "DHT11 read failed — check D2 wiring";
      setBadge(el.tempStatusBadge, "Sensor Error", "red");
    }

    // 3C. Air Humidity (Distinguishes 0.0% from null/unavailable!)
    if (isPresentNumber(payload.humidity)) {
      el.humidityValue.textContent = payload.humidity.toFixed(1);
      el.humidityValue.classList.remove("metric-reading__number--unavailable");
      el.humidityUnit.classList.remove("hidden");
      el.humidityHint.textContent = `Live reading at ${formatShortTime(payload.timestamp)}`;

      const hStat = payload.humidity_status || "Optimal";
      const hVariant = hStat === "Optimal" ? "teal" : "amber";
      setBadge(el.humidityStatusBadge, hStat, hVariant);
    } else {
      el.humidityValue.textContent = "Unavailable";
      el.humidityValue.classList.add("metric-reading__number--unavailable");
      el.humidityUnit.classList.add("hidden");
      el.humidityHint.textContent = "DHT11 read failed — check D2 wiring";
      setBadge(el.humidityStatusBadge, "Sensor Error", "red");
    }

    updateCalibrationPreviewUI();
    renderSystemDiagnostics(status);
  }

  function renderSystemDiagnostics(status) {
    if (status.state === "CONNECTED") {
      el.sysConnStatus.textContent = "CONNECTED (Streaming)";
      el.sysConnStatus.className = "sys-item__value sys-item__value--ok";
    } else if (status.state === "AWAITING_DATA") {
      el.sysConnStatus.textContent = "CONNECTED (Awaiting First Packet)";
      el.sysConnStatus.className = "sys-item__value";
    } else {
      el.sysConnStatus.textContent = "DISCONNECTED";
      el.sysConnStatus.className = "sys-item__value";
    }

    el.sysPacketsCount.textContent = `${status.packets_received || 0} valid JSON packets received`;
    el.sysSerialPort.textContent = status.port || "None";
    el.sysBaudRate.textContent = status.connected
      ? `Active: ${status.baudrate} baud (8N1)`
      : "Target: 9600 baud (8N1)";

    if (status.last_update) {
      el.sysLastUpdate.textContent = formatShortTime(status.last_update);
      el.sysUpdateAge.textContent = isPresentNumber(status.seconds_since_update)
        ? `${status.seconds_since_update.toFixed(1)}s ago`
        : "Updated just now";
    } else {
      el.sysLastUpdate.textContent = "No readings yet";
      el.sysUpdateAge.textContent = status.connected
        ? "Waiting for Arduino stream..."
        : "Connect Arduino to start";
    }

    const activeError = status.serial_error || status.sensor_error;
    if (activeError) {
      el.sysErrorSummary.textContent = activeError;
      el.sysErrorSummary.className = "sys-item__value sys-item__value--err";
    } else {
      el.sysErrorSummary.textContent = "No active errors";
      el.sysErrorSummary.className = "sys-item__value sys-item__value--ok";
    }
    el.sysMalformedCount.textContent = `${status.malformed_packets || 0} malformed serial lines ignored`;

    const logEntries = status.error_log || [];
    if (logEntries.length === 0) {
      el.errorLogPanel.classList.add("hidden");
      el.errorLogList.innerHTML = "";
    } else {
      el.errorLogPanel.classList.remove("hidden");
      el.errorLogList.innerHTML = "";
      logEntries.slice(0, 6).forEach((entry) => {
        const li = document.createElement("li");
        const repeatTag = entry.count > 1 ? ` (x${entry.count})` : "";
        li.textContent = `[${formatShortTime(entry.timestamp)}] [${entry.category.toUpperCase()}] ${entry.message}${repeatTag}`;
        el.errorLogList.appendChild(li);
      });
    }
  }

  /* ------------------------------------------------------------------------
     Periodic Telemetry Polling Loop
     ------------------------------------------------------------------------ */

  async function pollTelemetry() {
    if (state.pollBusy) return;
    state.pollBusy = true;
    try {
      const [currentData, historyData] = await Promise.all([
        apiFetch("/api/readings/current"),
        apiFetch("/api/readings/history"),
      ]);
      renderCurrentReading(currentData);
      updateCharts(historyData);
    } catch (err) {
      renderSerialError(
        `Local Flask backend unreachable (${err.message}). Verify python app.py is running.`
      );
    } finally {
      state.pollBusy = false;
    }
  }

  /* ------------------------------------------------------------------------
     Form & Button Event Bindings
     ------------------------------------------------------------------------ */

  function bindEvents() {
    el.refreshPortsBtn.addEventListener("click", () => scanPorts(true));
    el.connectBtn.addEventListener("click", handleConnect);
    el.disconnectBtn.addEventListener("click", handleDisconnect);

    el.dryRawInput.addEventListener("input", updateCalibrationPreviewUI);
    el.wetRawInput.addEventListener("input", updateCalibrationPreviewUI);

    el.captureDryBtn.addEventListener("click", () => {
      if (isPresentNumber(state.latestSoilRaw)) {
        el.dryRawInput.value = state.latestSoilRaw;
        updateCalibrationPreviewUI();
        showFeedback(
          el.calibrationSaveMsg,
          `Captured dry raw reading (${state.latestSoilRaw}). Click Save Calibration to persist.`
        );
      }
    });

    el.captureWetBtn.addEventListener("click", () => {
      if (isPresentNumber(state.latestSoilRaw)) {
        el.wetRawInput.value = state.latestSoilRaw;
        updateCalibrationPreviewUI();
        showFeedback(
          el.calibrationSaveMsg,
          `Captured wet raw reading (${state.latestSoilRaw}). Click Save Calibration to persist.`
        );
      }
    });

    el.calibrationForm.addEventListener("submit", async (evt) => {
      evt.preventDefault();
      const dryVal = parseInt(el.dryRawInput.value, 10);
      const wetVal = parseInt(el.wetRawInput.value, 10);
      try {
        const res = await apiFetch("/api/config", {
          method: "POST",
          body: JSON.stringify({ dry_raw: dryVal, wet_raw: wetVal }),
        });
        state.configInputsInitialized = false;
        syncConfigToUI(res.config);
        showFeedback(
          el.calibrationSaveMsg,
          "Calibration saved locally to config.json."
        );
        await pollTelemetry();
      } catch (err) {
        showFeedback(el.calibrationSaveMsg, err.message, true);
      }
    });

    el.resetCalibrationBtn.addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/config/reset", { method: "POST" });
        state.configInputsInitialized = false;
        syncConfigToUI(res.config);
        showFeedback(
          el.calibrationSaveMsg,
          "Reset calibration & thresholds to baseline preset."
        );
        await pollTelemetry();
      } catch (err) {
        showFeedback(el.calibrationSaveMsg, err.message, true);
      }
    });

    el.thresholdForm.addEventListener("submit", async (evt) => {
      evt.preventDefault();
      const dryT = parseFloat(el.dryThresholdInput.value);
      const wetT = parseFloat(el.wetThresholdInput.value);
      try {
        const res = await apiFetch("/api/config", {
          method: "POST",
          body: JSON.stringify({
            dry_threshold_pct: dryT,
            wet_threshold_pct: wetT,
          }),
        });
        state.configInputsInitialized = false;
        syncConfigToUI(res.config);
        showFeedback(el.thresholdSaveMsg, "Thresholds saved.");
        await pollTelemetry();
      } catch (err) {
        showFeedback(el.thresholdSaveMsg, err.message, true);
      }
    });

    el.clearHistoryBtn.addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/readings/history/clear", {
          method: "POST",
        });
        updateCharts(res.history);
      } catch (err) {
        renderSerialError(`Failed to clear history: ${err.message}`);
      }
    });
  }

  /* ------------------------------------------------------------------------
     Bootstrap
     ------------------------------------------------------------------------ */

  async function init() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      window.lucide.createIcons();
    }
    updateClock();
    window.setInterval(updateClock, 1000);

    initGauge();
    initCharts();
    bindEvents();

    await scanPorts(false);
    await pollTelemetry();

    window.setInterval(pollTelemetry, POLL_INTERVAL_MS);
    window.setInterval(() => {
      if (!state.connected) {
        scanPorts(true);
      }
    }, PORT_SCAN_INTERVAL_MS);
  }

  document.addEventListener("DOMContentLoaded", init);
})();

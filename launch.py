"""
SOIL SENSE — One-Command Local Application Launcher
Starts the Flask + PySerial server on http://127.0.0.1:5000 and opens the
default web browser automatically once the local socket is ready.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser

HOST = "127.0.0.1"
PORT = 5000
DASHBOARD_URL = f"http://{HOST}:{PORT}"


def _open_browser_when_ready() -> None:
    """Wait until Flask accepts local TCP connections, then open browser."""
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((HOST, PORT), timeout=0.4):
                webbrowser.open(DASHBOARD_URL)
                return
        except OSError:
            time.sleep(0.2)


def main() -> int:
    try:
        from app import app
    except ImportError as exc:
        print(f"[ERROR] Missing Python dependency: {exc}", file=sys.stderr)
        print(
            "Install required packages with:\n"
            "  python -m pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    no_browser = "--no-browser" in sys.argv
    if not no_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            name="SoilSenseBrowserLauncher",
            daemon=True,
        ).start()

    print("=" * 64)
    print("  SOIL SENSE — Smart Soil Monitoring System")
    print(f"  Dashboard URL : {DASHBOARD_URL}")
    print("  Transport     : Arduino Uno -> USB Serial -> Flask -> Browser")
    print("  Network Mode  : 100% Local Offline (No Wi-Fi / Cloud Required)")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 64)

    app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

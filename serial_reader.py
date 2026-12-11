"""Thread-safe background serial reader for ESP32-S3 geolocation JSON acquisition."""

from __future__ import annotations

import atexit
import threading
from datetime import datetime
from typing import Any

import serial
from serial.tools import list_ports

from evidence_utils import parse_serial_line

DEFAULT_PORT = "COM6"
DEFAULT_BAUDRATE = 115200
MAX_STATUS_LOG = 50


def list_available_ports() -> list[dict[str, str]]:
    """Detect available serial COM ports sorted by device name."""
    ports: list[dict[str, str]] = []
    for port_info in list_ports.comports():
        ports.append(
            {
                "device": port_info.device,
                "description": port_info.description or "Serial Port",
                "hwid": port_info.hwid or "",
            }
        )
    ports.sort(key=lambda item: item["device"])
    return ports


class SerialEvidenceReader:
    """Non-blocking background serial listener compatible with Streamlit reruns."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._serial: serial.Serial | None = None

        self._is_running: bool = False
        self._connected: bool = False
        self._port: str | None = None
        self._baudrate: int = DEFAULT_BAUDRATE

        self._hardware_mode: str = "UNKNOWN"
        self._gps_status: str = "IDLE"
        self._satellites: int | None = None
        self._gps_chars: int | None = None
        self._last_error: str | None = None
        self._last_activity: str | None = None

        self._records: list[dict[str, Any]] = []
        self._status_log: list[dict[str, Any]] = []
        self._malformed_count: int = 0
        self._version: int = 0

        atexit.register(self.stop)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._is_running

    def start(self, port: str, baudrate: int = DEFAULT_BAUDRATE) -> tuple[bool, str]:
        """Open the selected COM port and start the background reader thread."""
        clean_port = (port or "").strip()
        if not clean_port:
            return False, "Please select or enter a valid COM port."

        self.stop()

        try:
            ser = serial.Serial(
                port=clean_port,
                baudrate=baudrate,
                timeout=0.5,
            )
        except serial.SerialException as exc:
            message = f"Unable to open {clean_port}: {exc}"
            with self._lock:
                self._connected = False
                self._is_running = False
                self._last_error = message
                self._version += 1
            return False, message
        except OSError as exc:
            message = f"OS error opening {clean_port}: {exc}"
            with self._lock:
                self._connected = False
                self._is_running = False
                self._last_error = message
                self._version += 1
            return False, message

        self._stop_event.clear()
        with self._lock:
            self._serial = ser
            self._port = clean_port
            self._baudrate = baudrate
            self._connected = True
            self._is_running = True
            self._last_error = None
            self._gps_status = "LISTENING"
            self._version += 1

        self._thread = threading.Thread(
            target=self._read_loop,
            name=f"GeoTraceSerial-{clean_port}",
            daemon=True,
        )
        self._thread.start()
        return True, f"Connected to {clean_port} at {baudrate} baud."

    def stop(self) -> None:
        """Stop background capture and release the COM port cleanly."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        self._close_serial()
        with self._lock:
            self._is_running = False
            self._connected = False
            if self._gps_status == "LISTENING":
                self._gps_status = "IDLE"
            self._version += 1

    def _close_serial(self) -> None:
        with self._lock:
            ser = self._serial
            self._serial = None
        if ser is not None:
            try:
                if ser.is_open:
                    ser.close()
            except (serial.SerialException, OSError):
                pass

    def _read_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                with self._lock:
                    ser = self._serial
                if ser is None or not ser.is_open:
                    break

                try:
                    raw_bytes = ser.readline()
                except (serial.SerialException, OSError) as exc:
                    with self._lock:
                        self._last_error = (
                            f"Serial connection lost on {self._port}: {exc}"
                        )
                        self._connected = False
                        self._is_running = False
                        self._gps_status = "DISCONNECTED"
                        self._version += 1
                    break

                if not raw_bytes:
                    continue

                line = raw_bytes.decode("utf-8", errors="replace").strip()
                if not line:
                    continue

                self._handle_line(line)
        finally:
            self._close_serial()
            with self._lock:
                self._is_running = False
                self._connected = False
                self._version += 1

    def _handle_line(self, line: str) -> None:
        parsed = parse_serial_line(line)
        now_label = datetime.now().strftime("%H:%M:%S")

        with self._lock:
            self._last_activity = now_label
            kind = parsed["kind"]

            if kind == "status":
                if parsed["mode"]:
                    self._hardware_mode = parsed["mode"]
                if parsed["status"]:
                    self._gps_status = parsed["status"]
                if parsed["satellites"] is not None:
                    self._satellites = parsed["satellites"]
                if parsed["gps_chars"] is not None:
                    self._gps_chars = parsed["gps_chars"]

                self._status_log.append(
                    {
                        "time": now_label,
                        "status": parsed["status"],
                        "mode": parsed["mode"],
                        "satellites": parsed["satellites"],
                        "gps_chars": parsed["gps_chars"],
                    }
                )
                if len(self._status_log) > MAX_STATUS_LOG:
                    self._status_log = self._status_log[-MAX_STATUS_LOG:]

            elif kind == "evidence":
                record = parsed["record"]
                self._records.append(record)
                if self._hardware_mode == "UNKNOWN":
                    self._hardware_mode = record["source"]
                elif record["source"] in ("SIMULATED", "LIVE_GPS"):
                    self._hardware_mode = record["source"]

                if record["source"] == "LIVE_GPS":
                    self._gps_status = "GPS_FIX_ACTIVE"
                elif record["source"] == "SIMULATED":
                    self._gps_status = "SIMULATED_STREAM"

            else:
                self._malformed_count += 1
                self._status_log.append(
                    {
                        "time": now_label,
                        "status": "INVALID_RECORD",
                        "mode": None,
                        "satellites": None,
                        "gps_chars": None,
                        "error": parsed["error"],
                    }
                )
                if len(self._status_log) > MAX_STATUS_LOG:
                    self._status_log = self._status_log[-MAX_STATUS_LOG:]

            self._version += 1

    def clear_session(self) -> None:
        """Clear captured records, status history, and error counters."""
        with self._lock:
            self._records = []
            self._status_log = []
            self._malformed_count = 0
            self._last_error = None
            if not self._connected:
                self._hardware_mode = "UNKNOWN"
                self._gps_status = "IDLE"
                self._satellites = None
                self._gps_chars = None
            self._version += 1

    def get_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of reader state and captured records."""
        with self._lock:
            return {
                "is_running": self._is_running,
                "connected": self._connected,
                "port": self._port,
                "baudrate": self._baudrate,
                "hardware_mode": self._hardware_mode,
                "gps_status": self._gps_status,
                "satellites": self._satellites,
                "gps_chars": self._gps_chars,
                "last_error": self._last_error,
                "last_activity": self._last_activity,
                "records": list(self._records),
                "status_log": list(self._status_log),
                "malformed_count": self._malformed_count,
                "version": self._version,
            }

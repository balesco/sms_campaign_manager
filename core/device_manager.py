"""
Device Manager – manages lifecycle of GSM devices across threads.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from threading import Thread, Event
from typing import Callable

from core.serial_manager import (
    SerialPort, list_ports, ATError, DEFAULT_BAUDRATE, DEFAULT_TIMEOUT,
)
from database import db_manager as db

logger = logging.getLogger(__name__)

POLL_INTERVAL = 15   # seconds between signal refreshes
SCAN_INTERVAL = 10   # seconds between port scans


@dataclass
class DeviceInfo:
    port: str
    manufacturer: str = ""
    model: str = ""
    imei: str = ""
    phone_number: str = ""
    status: str = "disconnected"   # disconnected / connecting / ready / busy / error
    signal: int = 0
    error: str = ""
    ati: str = ""

    @property
    def display_name(self) -> str:
        if self.model:
            return f"{self.model} ({self.port})"
        return self.port


class DeviceWorker:
    """Owns a SerialPort and keeps it alive in a background thread."""

    def __init__(self, port: str,
                 baudrate: int = DEFAULT_BAUDRATE, timeout: float = DEFAULT_TIMEOUT,
                 on_status_change: Callable[[DeviceInfo], None] | None = None,
                 log_callback: Callable[[str, str, str], None] | None = None) -> None:
        self.info = DeviceInfo(port=port)
        self._serial = SerialPort(
            port, baudrate=baudrate, timeout=timeout,
            log_callback=lambda d, t: log_callback(port, d, t) if log_callback else None
        )
        self._on_status = on_status_change
        self._stop = Event()
        self._busy = Event()   # set while sending SMS
        self._thread: Thread | None = None

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._stop.clear()
        self._thread = Thread(target=self._run, name=f"device-{self.info.port}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._serial.close()
        self._update_status("disconnected")

    def send_sms(self, phone: str, message: str) -> str:
        """Thread-safe SMS send. Returns modem response."""
        self._busy.set()
        self._update_status("busy")
        try:
            resp = self._serial.send_sms(phone, message)
            self._update_status("ready")
            return resp
        except ATError:
            # Modem is alive but rejected this specific command (e.g. bad
            # number, network busy) — the device itself is still usable.
            self._update_status("ready")
            raise
        except Exception:
            # Real connection loss (timeout, port gone, etc.) — the device
            # isn't usable until it reconnects.
            self._update_status("error")
            raise
        finally:
            self._busy.clear()

    @property
    def is_ready(self) -> bool:
        return self.info.status == "ready" and not self._busy.is_set()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _run(self) -> None:
        self._update_status("connecting")
        try:
            self._serial.open()
            if not self._serial.ping():
                self._update_status("error", "No AT response")
                return
            info = self._serial.get_info()
            self.info.manufacturer = info.get("manufacturer", "")
            self.info.model = info.get("model", "")
            self.info.imei = info.get("imei", "")
            self.info.phone_number = info.get("phone_number", "")
            self.info.ati = info.get("ati", "")
            self.info.signal = self._serial.get_signal()
            self._update_status("ready")
            db.upsert_device(
                self.info.port,
                manufacturer=self.info.manufacturer,
                model=self.info.model,
                imei=self.info.imei,
                phone_number=self.info.phone_number,
                status="ready",
                signal_strength=self.info.signal,
            )
            # Keep-alive loop
            while not self._stop.is_set():
                time.sleep(POLL_INTERVAL)
                if self._stop.is_set():
                    break
                if not self._busy.is_set():
                    try:
                        self.info.signal = self._serial.get_signal()
                        self._emit()
                    except Exception:
                        self._update_status("error", "Connection lost")
                        break
        except Exception as exc:
            logger.exception("Device %s error: %s", self.info.port, exc)
            self._update_status("error", str(exc))
        finally:
            self._serial.close()

    def _update_status(self, status: str, error: str = "") -> None:
        self.info.status = status
        self.info.error = error
        db.upsert_device(self.info.port, status=status)
        self._emit()

    def _emit(self) -> None:
        if self._on_status:
            try:
                self._on_status(self.info)
            except Exception:
                pass


class DeviceManager:
    """Central registry of all DeviceWorkers. Scans ports automatically."""

    def __init__(self,
                 on_device_update: Callable[[DeviceInfo], None] | None = None,
                 log_callback: Callable[[str, str, str], None] | None = None,
                 baudrate: int | None = None, timeout: float | None = None) -> None:
        self._workers: dict[str, DeviceWorker] = {}
        self._on_update = on_device_update
        self._log_cb = log_callback
        self._scan_stop = Event()
        self._scan_thread: Thread | None = None
        self._baudrate = baudrate or int(db.get_setting("serial_baudrate", str(DEFAULT_BAUDRATE)))
        self._timeout = timeout or float(db.get_setting("serial_timeout", str(DEFAULT_TIMEOUT)))

    def update_serial_settings(self, baudrate: int, timeout: float) -> None:
        """Apply new baudrate/timeout to future connections (existing ones are unaffected)."""
        self._baudrate = baudrate
        self._timeout = timeout

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start_scanning(self) -> None:
        self._scan_stop.clear()
        self._scan_thread = Thread(target=self._scan_loop, name="port-scanner", daemon=True)
        self._scan_thread.start()

    def stop_all(self) -> None:
        self._scan_stop.set()
        for w in list(self._workers.values()):
            w.stop()
        self._workers.clear()

    def connect_port(self, port: str) -> None:
        if port not in self._workers:
            worker = DeviceWorker(port, baudrate=self._baudrate, timeout=self._timeout,
                                  on_status_change=self._on_update,
                                  log_callback=self._log_cb)
            self._workers[port] = worker
            worker.start()

    def disconnect_port(self, port: str) -> None:
        worker = self._workers.pop(port, None)
        if worker:
            worker.stop()

    # ── Queries ───────────────────────────────────────────────────────────────

    def get_ready_devices(self) -> list[DeviceWorker]:
        return [w for w in self._workers.values() if w.is_ready]

    def get_all_infos(self) -> list[DeviceInfo]:
        return [w.info for w in self._workers.values()]

    def get_worker(self, port: str) -> DeviceWorker | None:
        return self._workers.get(port)

    # ── Port scanning ─────────────────────────────────────────────────────────

    def _scan_loop(self) -> None:
        while not self._scan_stop.is_set():
            self._scan_once()
            self._scan_stop.wait(timeout=SCAN_INTERVAL)

    def _scan_once(self) -> None:
        available = set(list_ports())
        connected = set(self._workers.keys())

        # Remove gone ports
        for port in connected - available:
            logger.info("Port %s disappeared", port)
            self.disconnect_port(port)

        # Notify about new ports (don't auto-connect — let user decide)
        for port in available - connected:
            if self._on_update:
                info = DeviceInfo(port=port, status="available")
                try:
                    self._on_update(info)
                except Exception:
                    pass

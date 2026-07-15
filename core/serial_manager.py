"""
Serial Manager – low-level AT command communication via pySerial.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from core.sms_pdu import build_message_pdus

try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

logger = logging.getLogger(__name__)

DEFAULT_BAUDRATE = 115200
DEFAULT_TIMEOUT = 5.0
AT_DELAY = 0.3


class ATError(Exception):
    """Raised when the modem returns an error response."""


class SerialPort:
    """Wraps a single serial connection and provides AT command helpers."""

    def __init__(self, port: str, baudrate: int = DEFAULT_BAUDRATE,
                 timeout: float = DEFAULT_TIMEOUT,
                 log_callback: Callable[[str, str], None] | None = None) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self._serial: "serial.Serial | None" = None
        self._log_cb = log_callback  # fn(direction, text)

    # ── Connection ────────────────────────────────────────────────────────────

    def open(self) -> None:
        if not SERIAL_AVAILABLE:
            raise RuntimeError("pySerial is not installed.")
        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            timeout=self.timeout,
            write_timeout=self.timeout,
        )
        self._serial.flushInput()
        self._serial.flushOutput()

    def close(self) -> None:
        if self._serial and self._serial.is_open:
            self._serial.close()
        self._serial = None

    @property
    def is_open(self) -> bool:
        return self._serial is not None and self._serial.is_open

    # ── Raw I/O ───────────────────────────────────────────────────────────────

    def _write(self, data: bytes) -> None:
        if not self.is_open:
            raise RuntimeError(f"Port {self.port} is not open.")
        self._serial.write(data)  # type: ignore[union-attr]
        self._serial.flush()      # type: ignore[union-attr]

    def _read_until(self, terminator: bytes = b"\r\nOK\r\n",
                    error_markers: tuple[bytes, ...] = (b"ERROR",),
                    timeout: float | None = None) -> str:
        deadline = time.time() + (timeout or self.timeout)
        buf = b""
        while time.time() < deadline:
            if self._serial and self._serial.in_waiting:  # type: ignore[union-attr]
                chunk = self._serial.read(self._serial.in_waiting)  # type: ignore[union-attr]
                buf += chunk
                if terminator in buf:
                    break
                for err in error_markers:
                    if err in buf:
                        break
            else:
                time.sleep(0.05)
        return buf.decode("utf-8", errors="replace")

    # ── AT Helpers ────────────────────────────────────────────────────────────

    def send_command(self, cmd: str, timeout: float | None = None,
                     wait_for: str = "OK") -> str:
        full_cmd = cmd.strip() + "\r\n"
        self._log(">", cmd)
        self._write(full_cmd.encode("utf-8"))
        time.sleep(AT_DELAY)
        # The AT+CMGS prompt is "\r\n> " (no trailing CRLF after '>'), unlike
        # every other response which ends in "<text>\r\n" — match it raw.
        terminator = b">" if wait_for == ">" else (wait_for + "\r\n").encode()
        response = self._read_until(
            terminator=terminator,
            timeout=timeout
        )
        self._log("<", response.strip())
        if "ERROR" in response:
            raise ATError(f"Command '{cmd}' failed: {response.strip()}")
        return response.strip()

    def send_sms(self, phone: str, message: str) -> str:
        """
        Send an SMS via PDU mode. Messages longer than one segment (160
        GSM 7-bit chars / 70 UCS-2 chars) are automatically split into
        concatenated parts (UDH) that the recipient's phone reassembles.
        Returns the last part's modem confirmation string.
        """
        self.send_command("AT+CMGF=0")  # PDU mode
        pdus = build_message_pdus(phone, message)
        last_response = ""
        for seq, (pdu_hex, tpdu_len) in enumerate(pdus, start=1):
            self.send_command(f"AT+CMGS={tpdu_len}",
                              wait_for=">", timeout=10.0)  # prompt
            payload = pdu_hex.encode("ascii") + b"\x1a"
            self._log(">", f"[PDU {seq}/{len(pdus)}] {pdu_hex} [CTRL-Z]")
            self._write(payload)
            response = self._read_until(
                terminator=b"+CMGS:",
                error_markers=(b"ERROR",),
                timeout=30.0
            )
            self._log("<", response.strip())
            if "ERROR" in response:
                raise ATError(
                    f"SMS send failed (part {seq}/{len(pdus)}): {response.strip()}"
                )
            last_response = response.strip()
        return last_response

    def ping(self) -> bool:
        """Return True if modem responds to AT."""
        try:
            resp = self.send_command("AT", timeout=2.0)
            return "OK" in resp
        except Exception:
            return False

    def get_info(self) -> dict[str, str]:
        """Query modem identification data."""
        def safe(cmd: str) -> str:
            try:
                r = self.send_command(cmd, timeout=3.0)
                lines = [l.strip() for l in r.splitlines() if l.strip() and l.strip() not in ("OK", cmd)]
                return lines[0] if lines else ""
            except Exception:
                return ""

        ati = safe("ATI")
        manufacturer = safe("AT+CGMI")
        model = safe("AT+CGMM")
        if not manufacturer and ati:
            # Some modems don't support AT+CGMI but include it in ATI's banner.
            manufacturer = ati.splitlines()[0] if ati else ""

        return {
            "ati": ati,
            "manufacturer": manufacturer,
            "model": model,
            "imei": safe("AT+CGSN"),
            "phone_number": safe("AT+CNUM"),
        }

    def get_signal(self) -> int:
        """Return signal strength 0-31 (99 = unknown)."""
        try:
            resp = self.send_command("AT+CSQ", timeout=3.0)
            for part in resp.split():
                if "," in part:
                    val = int(part.split(",")[0].replace("+CSQ:", "").strip())
                    return val
        except Exception:
            pass
        return 0

    def _log(self, direction: str, text: str) -> None:
        logger.debug("[%s] %s %s", self.port, direction, text)
        if self._log_cb:
            try:
                self._log_cb(direction, text)
            except Exception:
                pass


# ── Port Discovery ─────────────────────────────────────────────────────────────

def list_ports() -> list[str]:
    """Return a list of available COM/serial port names."""
    if not SERIAL_AVAILABLE:
        return []
    ports = serial.tools.list_ports.comports()
    return sorted(p.device for p in ports)


def detect_gsm_ports() -> list[str]:
    """Filter ports that respond to AT command."""
    results = []
    for port in list_ports():
        sp = SerialPort(port, timeout=2.0)
        try:
            sp.open()
            if sp.ping():
                results.append(port)
        except Exception:
            pass
        finally:
            sp.close()
    return results

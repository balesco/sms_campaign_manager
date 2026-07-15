"""
Devices Page – scan, connect, and monitor GSM devices.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QScrollArea, QSizePolicy,
)

from core.device_manager import DeviceManager, DeviceInfo
from core.campaign_engine import CampaignEngine
from core.serial_manager import list_ports


SIGNAL_BARS = ["▁", "▃", "▅", "▇", "█"]

def signal_bar(strength: int) -> str:
    """Map 0-31 to visual bar."""
    if strength == 0 or strength == 99:
        return "✗"
    idx = min(4, strength * 5 // 32)
    return SIGNAL_BARS[idx]

STATUS_COLORS = {
    "ready": "#34d399",
    "connecting": "#fbbf24",
    "busy": "#f97316",
    "error": "#f87171",
    "disconnected": "#64748b",
    "available": "#94a3b8",
}


class DeviceCard(QFrame):
    def __init__(self, info: DeviceInfo, on_connect, on_disconnect, parent=None):
        super().__init__(parent)
        self.port = info.port
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self.setFixedHeight(130)
        self.setStyleSheet("""
            QFrame {
                background: #1e293b;
                border-radius: 12px;
                border: 1px solid #334155;
            }
        """)
        self._build(info)

    def _build(self, info: DeviceInfo):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 16, 16, 16)
        layout.setSpacing(16)

        # Status dot
        color = STATUS_COLORS.get(info.status, "#64748b")
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {color}; font-size: 22px;")
        dot.setFixedWidth(28)
        layout.addWidget(dot)
        self._dot = dot

        # Info block
        info_block = QVBoxLayout()
        info_block.setSpacing(2)

        self._name_label = QLabel(info.display_name)
        self._name_label.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self._name_label.setStyleSheet("color: #f1f5f9;")

        self._detail_label = QLabel(self._detail_text(info))
        self._detail_label.setStyleSheet("color: #94a3b8; font-size: 11px;")

        self._status_label = QLabel(info.status.capitalize())
        self._status_label.setStyleSheet(f"color: {color}; font-size: 11px;")

        info_block.addWidget(self._name_label)
        info_block.addWidget(self._detail_label)
        info_block.addWidget(self._status_label)
        layout.addLayout(info_block, 1)

        # Signal
        self._signal_label = QLabel(signal_bar(info.signal))
        self._signal_label.setFont(QFont("Segoe UI", 18))
        self._signal_label.setStyleSheet("color: #60a5fa;")
        self._signal_label.setToolTip(f"Signal: {info.signal}/31")
        layout.addWidget(self._signal_label)

        # Action button
        if info.status in ("available", "disconnected", "error"):
            btn = QPushButton("Connecter")
            btn.clicked.connect(lambda: self._on_connect(self.port))
        else:
            btn = QPushButton("Déconnecter")
            btn.clicked.connect(lambda: self._on_disconnect(self.port))

        btn.setFixedWidth(110)
        btn.setFixedHeight(34)
        btn.setStyleSheet("""
            QPushButton {
                background: #3b82f6;
                color: white;
                border-radius: 7px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover { background: #2563eb; }
        """)
        layout.addWidget(btn)
        self._btn = btn

    @staticmethod
    def _detail_text(info: DeviceInfo) -> str:
        parts = []
        if info.imei:
            parts.append(f"IMEI: {info.imei}")
        if info.phone_number:
            parts.append(info.phone_number)
        if info.manufacturer:
            parts.append(info.manufacturer)
        return "  •  ".join(parts) if parts else info.port

    def update_info(self, info: DeviceInfo):
        color = STATUS_COLORS.get(info.status, "#64748b")
        self._dot.setStyleSheet(f"color: {color}; font-size: 22px;")
        self._name_label.setText(info.display_name)
        self._detail_label.setText(self._detail_text(info))
        self._status_label.setText(info.status.capitalize())
        self._status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._signal_label.setText(signal_bar(info.signal))
        self._signal_label.setToolTip(f"Signal: {info.signal}/31")


class DevicesPage(QWidget):

    def __init__(self, device_manager: DeviceManager,
                 campaign_engine: CampaignEngine, signals, **kwargs):
        super().__init__()
        self._dm = device_manager
        self._cards: dict[str, DeviceCard] = {}
        self._build_ui()

        # Refresh ports every few seconds
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._scan_ports)
        self._timer.start(5000)
        self._scan_ports()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Appareils GSM")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")

        scan_btn = QPushButton("🔍  Scanner les ports")
        scan_btn.clicked.connect(self._scan_ports)
        scan_btn.setFixedHeight(36)
        scan_btn.setStyleSheet("""
            QPushButton {
                background: #3b82f6; color: white;
                border-radius: 8px; font-weight: bold;
                padding: 0 16px;
            }
            QPushButton:hover { background: #2563eb; }
        """)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(scan_btn)
        layout.addLayout(header)

        # Subtitle
        sub = QLabel("Les appareils GSM connectés via USB apparaissent ici. Cliquez sur 'Connecter' pour initialiser.")
        sub.setStyleSheet("color: #64748b; font-size: 12px;")
        layout.addWidget(sub)

        # Scroll area for cards
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._cards_container = QWidget()
        self._cards_layout = QVBoxLayout(self._cards_container)
        self._cards_layout.setSpacing(12)
        self._cards_layout.addStretch()
        scroll.setWidget(self._cards_container)
        layout.addWidget(scroll)

        self._empty_label = QLabel("Aucun port COM détecté.\nBranchez un téléphone GSM via USB et cliquez sur Scanner.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setStyleSheet(
            "color: #64748b; background: #1e293b; border-radius: 12px;"
            "padding: 40px; border: 1px solid #334155; font-size: 13px;"
        )
        layout.addWidget(self._empty_label)

    def _scan_ports(self):
        ports = list_ports()
        self._empty_label.setVisible(len(ports) == 0)

        for port in ports:
            if port not in self._cards:
                info = DeviceInfo(port=port, status="available")
                worker = self._dm.get_worker(port)
                if worker:
                    info = worker.info
                card = DeviceCard(info, self._connect, self._disconnect)
                self._cards[port] = card
                self._cards_layout.insertWidget(self._cards_layout.count() - 1, card)

        # Remove cards for ports no longer present
        for port in list(self._cards.keys()):
            if port not in ports:
                card = self._cards.pop(port)
                self._cards_layout.removeWidget(card)
                card.deleteLater()

    def _connect(self, port: str):
        self._dm.connect_port(port)

    def _disconnect(self, port: str):
        self._dm.disconnect_port(port)
        if port in self._cards:
            self._cards[port].update_info(DeviceInfo(port=port, status="disconnected"))

    def on_device_update(self, info: DeviceInfo):
        if info.port in self._cards:
            self._cards[info.port].update_info(info)
        else:
            self._scan_ports()

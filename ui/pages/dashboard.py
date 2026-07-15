"""
Dashboard Page – live overview of devices, campaigns, and stats.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QGridLayout, QScrollArea,
)

CARD_COLUMNS = 4

from core.device_manager import DeviceManager, DeviceInfo
from core.campaign_engine import CampaignEngine, CampaignProgress
from database import db_manager as db


def _stat_card(title: str, value: str, color: str = "#60a5fa") -> QFrame:
    card = QFrame()
    card.setStyleSheet(f"""
        QFrame {{
            background: #1e293b;
            border-radius: 12px;
            border: 1px solid #334155;
        }}
    """)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 16, 20, 16)

    val_label = QLabel(value)
    val_label.setFont(QFont("Segoe UI", 28, QFont.Weight.Bold))
    val_label.setStyleSheet(f"color: {color};")

    title_label = QLabel(title)
    title_label.setStyleSheet("color: #94a3b8; font-size: 12px;")

    layout.addWidget(val_label)
    layout.addWidget(title_label)
    card.setMinimumWidth(160)
    return card


class DashboardPage(QWidget):

    def __init__(self, device_manager: DeviceManager,
                 campaign_engine: CampaignEngine, signals, **kwargs):
        super().__init__()
        self._dm = device_manager
        self._ce = campaign_engine
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(24)

        # Title
        title = QLabel("Tableau de bord")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")
        layout.addWidget(title)

        # Stat cards grid
        cards_grid = QGridLayout()
        cards_grid.setSpacing(16)

        self._card_devices = _stat_card("Appareils connectés", "0", "#34d399")
        self._card_campaigns = _stat_card("Campagnes actives", "0", "#60a5fa")
        self._card_sent = _stat_card("SMS envoyés", "0", "#a78bfa")
        self._card_failed = _stat_card("SMS échoués", "0", "#f87171")
        self._card_pending = _stat_card("En attente", "0", "#fbbf24")
        self._card_mpm = _stat_card("Messages/minute", "0", "#38bdf8")
        self._card_eta = _stat_card("Temps restant estimé", "—", "#fb923c")

        cards = [self._card_devices, self._card_campaigns, self._card_sent,
                 self._card_failed, self._card_pending, self._card_mpm, self._card_eta]
        for i, card in enumerate(cards):
            cards_grid.addWidget(card, i // CARD_COLUMNS, i % CARD_COLUMNS)

        layout.addLayout(cards_grid)

        # Active campaigns section
        section_title = QLabel("Campagnes en cours")
        section_title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        section_title.setStyleSheet("color: #cbd5e1; margin-top: 8px;")
        layout.addWidget(section_title)

        self._campaigns_area = QLabel("Aucune campagne active.")
        self._campaigns_area.setStyleSheet(
            "color: #64748b; background: #1e293b; border-radius: 10px;"
            "padding: 24px; border: 1px solid #334155;"
        )
        self._campaigns_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._campaigns_area)

        # Devices section
        section_title2 = QLabel("Appareils")
        section_title2.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        section_title2.setStyleSheet("color: #cbd5e1; margin-top: 8px;")
        layout.addWidget(section_title2)

        self._devices_area = QLabel("Aucun appareil connecté. Allez dans 'Appareils' pour scanner.")
        self._devices_area.setStyleSheet(
            "color: #64748b; background: #1e293b; border-radius: 10px;"
            "padding: 24px; border: 1px solid #334155;"
        )
        self._devices_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._devices_area)
        layout.addStretch()

        self._refresh_stats()

    def _refresh_stats(self):
        campaigns = db.get_all_campaigns()
        active = [c for c in campaigns if c["status"] == "running"]
        sent_total = sum(c.get("sent", 0) for c in campaigns)
        failed_total = sum(c.get("failed", 0) for c in campaigns)
        pending_total = sum(
            c.get("total", 0) - c.get("sent", 0) - c.get("failed", 0)
            for c in active
        )

        ready = len(self._dm.get_ready_devices())
        self._set_card(self._card_devices, str(ready))
        self._set_card(self._card_campaigns, str(len(active)))
        self._set_card(self._card_sent, str(sent_total))
        self._set_card(self._card_failed, str(failed_total))
        self._set_card(self._card_pending, str(max(0, pending_total)))

    @staticmethod
    def _set_card(card: QFrame, value: str):
        label = card.findChild(QLabel)
        if label:
            label.setText(value)

    def on_device_update(self, info: DeviceInfo):
        self._refresh_stats()
        infos = self._dm.get_all_infos()
        if infos:
            lines = []
            for i in infos:
                status_icon = {"ready": "🟢", "connecting": "🟡",
                               "busy": "🟠", "error": "🔴"}.get(i.status, "⚪")
                lines.append(f"{status_icon}  {i.display_name}  —  {i.status.capitalize()}")
            self._devices_area.setText("\n".join(lines))
        else:
            self._devices_area.setText("Aucun appareil connecté. Allez dans 'Appareils' pour scanner.")

    def on_campaign_progress(self, prog: CampaignProgress):
        self._refresh_stats()
        if prog.status == "running":
            self._campaigns_area.setText(
                f"Campagne #{prog.campaign_id}  —  "
                f"{prog.sent}/{prog.total} envoyés  •  "
                f"{prog.messages_per_minute} msg/min  •  "
                f"ETA {self._format_eta(prog.estimated_seconds)}"
            )
            self._set_card(self._card_mpm, str(prog.messages_per_minute))
            self._set_card(self._card_eta, self._format_eta(prog.estimated_seconds))
        else:
            self._campaigns_area.setText("Aucune campagne active.")
            self._set_card(self._card_mpm, "0")
            self._set_card(self._card_eta, "—")

    @staticmethod
    def _format_eta(seconds: float) -> str:
        seconds = int(seconds)
        if seconds <= 0:
            return "—"
        m, s = divmod(seconds, 60)
        return f"{m}m{s:02d}s" if m else f"{s}s"

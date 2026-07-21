"""
Main Window – PySide6 application shell with sidebar navigation.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QObject
from PySide6.QtGui import QFont, QIcon, QColor, QPalette
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QPushButton, QLabel, QStackedWidget, QFrame, QApplication,
    QSizePolicy,
)

from core.device_manager import DeviceManager, DeviceInfo
from core.campaign_engine import CampaignEngine, CampaignProgress
from database import db_manager as db

from ui.pages.dashboard import DashboardPage
from ui.pages.devices import DevicesPage
from ui.pages.contacts import ContactsPage
from ui.pages.campaigns import CampaignsPage
from ui.pages.logs import LogsPage
from ui.pages.settings import SettingsPage


# ── Signals bridge (cross-thread safe) ────────────────────────────────────────

class AppSignals(QObject):
    device_updated = Signal(object)        # DeviceInfo
    campaign_progress = Signal(object)     # CampaignProgress
    log_added = Signal(str, str, str)      # port, direction, text


# ── Sidebar button ─────────────────────────────────────────────────────────────

class NavButton(QPushButton):
    def __init__(self, icon_text: str, label: str, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self._icon_text = icon_text
        self._label = label
        self._build()
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _build(self):
        self.setText(f"  {self._icon_text}  {self._label}")
        self.setFont(QFont("Segoe UI", 10))
        self.setStyleSheet("""
            QPushButton {
                text-align: left;
                padding: 10px 16px;
                border: none;
                border-radius: 8px;
                color: #94a3b8;
                background: transparent;
                font-size: 13px;
            }
            QPushButton:hover {
                background: rgba(255,255,255,0.07);
                color: #e2e8f0;
            }
            QPushButton:checked {
                background: rgba(59,130,246,0.2);
                color: #60a5fa;
                font-weight: bold;
            }
        """)


# ── Main Window ────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):

    PAGES = [
        ("📊", "Tableau de bord", DashboardPage),
        ("📱", "Appareils",       DevicesPage),
        ("👥", "Contacts",        ContactsPage),
        ("📨", "Campagnes",       CampaignsPage),
        ("📋", "Journaux",        LogsPage),
        ("⚙️", "Paramètres",     SettingsPage),
    ]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("SMS Campaign Manager")
        self.setMinimumSize(1100, 700)
        self.resize(1280, 800)

        # Core services
        self.signals = AppSignals()
        self.device_manager = DeviceManager(
            on_device_update=lambda info: self.signals.device_updated.emit(info),
            log_callback=lambda port, d, t: self.signals.log_added.emit(port, d, t),
        )
        self.campaign_engine = CampaignEngine(
            device_manager=self.device_manager,
            on_progress=lambda p: self.signals.campaign_progress.emit(p),
        )

        self._apply_dark_theme()
        self._build_ui()
        self._connect_signals()

        # Start background scanning
        self.device_manager.start_scanning()

    def _apply_dark_theme(self):
        app = QApplication.instance()
        palette = QPalette()
        bg = QColor("#0f172a")
        surface = QColor("#1e293b")
        text = QColor("#e2e8f0")
        palette.setColor(QPalette.ColorRole.Window, bg)
        palette.setColor(QPalette.ColorRole.WindowText, text)
        palette.setColor(QPalette.ColorRole.Base, surface)
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#263348"))
        palette.setColor(QPalette.ColorRole.Text, text)
        palette.setColor(QPalette.ColorRole.Button, surface)
        palette.setColor(QPalette.ColorRole.ButtonText, text)
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#3b82f6"))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        app.setPalette(palette)
        app.setStyleSheet("""
            QScrollBar:vertical { background: #1e293b; width: 8px; border-radius: 4px; }
            QScrollBar::handle:vertical { background: #475569; border-radius: 4px; min-height: 20px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
            QScrollBar:horizontal { background: #1e293b; height: 8px; border-radius: 4px; }
            QScrollBar::handle:horizontal { background: #475569; border-radius: 4px; min-width: 20px; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
            QToolTip { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; padding: 4px; }
        """)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Sidebar ──────────────────────────────────────────────────────────
        sidebar = QFrame()
        sidebar.setFixedWidth(220)
        sidebar.setStyleSheet("background: #0f172a; border-right: 1px solid #1e293b;")
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 20, 12, 20)
        sb_layout.setSpacing(4)

        # Logo
        logo = QLabel("📡 SMS Manager")
        logo.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        logo.setStyleSheet("color: #60a5fa; padding: 8px 4px 20px 4px;")
        sb_layout.addWidget(logo)

        # Nav buttons
        self._nav_buttons: list[NavButton] = []
        self._stack = QStackedWidget()
        self._pages: list[QWidget] = []

        for icon, label, PageClass in self.PAGES:
            btn = NavButton(icon, label)
            sb_layout.addWidget(btn)
            self._nav_buttons.append(btn)

            page = PageClass(
                device_manager=self.device_manager,
                campaign_engine=self.campaign_engine,
                signals=self.signals,
            )
            self._stack.addWidget(page)
            self._pages.append(page)

            btn.clicked.connect(lambda checked, b=btn: self._navigate(b))

        sb_layout.addStretch()

        # Status bar at bottom of sidebar
        self._status_label = QLabel("● Scanning…")
        self._status_label.setStyleSheet("color: #64748b; font-size: 11px; padding: 4px;")
        sb_layout.addWidget(self._status_label)

        root.addWidget(sidebar)
        root.addWidget(self._stack)

        # Select first page
        self._nav_buttons[0].setChecked(True)
        self._stack.setCurrentIndex(0)

    def _connect_signals(self):
        self.signals.device_updated.connect(self._on_device_update)
        self.signals.campaign_progress.connect(self._on_campaign_progress)
        self.signals.log_added.connect(self._on_log_added)

    def _navigate(self, clicked_btn: NavButton):
        for i, btn in enumerate(self._nav_buttons):
            btn.setChecked(btn is clicked_btn)
            if btn is clicked_btn:
                self._stack.setCurrentIndex(i)
                page = self._pages[i]
                if hasattr(page, "on_page_shown"):
                    page.on_page_shown()

    def _on_device_update(self, info: DeviceInfo):
        count = len([w for w in self.device_manager._workers.values() if w.info.status == "ready"])
        self._status_label.setText(f"● {count} appareil(s) connecté(s)")

        # Forward to relevant pages
        for page in self._pages:
            if hasattr(page, "on_device_update"):
                page.on_device_update(info)

    def _on_campaign_progress(self, prog: CampaignProgress):
        for page in self._pages:
            if hasattr(page, "on_campaign_progress"):
                page.on_campaign_progress(prog)

    def _on_log_added(self, port: str, direction: str, text: str):
        db.insert_log(
            level="DEBUG",
            message=text,
            module="serial",
            device_port=port,
            direction=direction,
        )
        for page in self._pages:
            if hasattr(page, "on_log_added"):
                page.on_log_added(port, direction, text)

    def closeEvent(self, event):
        self.device_manager.stop_all()
        super().closeEvent(event)

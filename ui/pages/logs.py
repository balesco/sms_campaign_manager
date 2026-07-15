"""
Logs Page – real-time AT command log viewer.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QTextCursor, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QComboBox, QCheckBox,
)

from database import db_manager as db

MAX_DISPLAY = 1000


class LogsPage(QWidget):

    def __init__(self, device_manager, campaign_engine, signals, **kwargs):
        super().__init__()
        self._auto_scroll = True
        self._build_ui()
        self._load_logs()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        # Header
        header = QHBoxLayout()
        title = QLabel("Journaux AT")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")

        self._port_filter = QComboBox()
        self._port_filter.addItem("Tous les ports")
        self._port_filter.setStyleSheet(
            "background: #1e293b; border: 1px solid #334155; border-radius: 6px;"
            "padding: 4px 10px; color: #e2e8f0; min-width: 140px;"
        )
        self._port_filter.currentTextChanged.connect(self._load_logs)

        auto_scroll_cb = QCheckBox("Défilement auto")
        auto_scroll_cb.setChecked(True)
        auto_scroll_cb.setStyleSheet("color: #94a3b8;")
        auto_scroll_cb.toggled.connect(lambda v: setattr(self, "_auto_scroll", v))

        clear_btn = QPushButton("🗑  Effacer")
        clear_btn.setFixedHeight(32)
        clear_btn.setStyleSheet("""
            QPushButton { background: #475569; color: white; border-radius: 6px; padding: 0 12px; }
            QPushButton:hover { background: #64748b; }
        """)
        clear_btn.clicked.connect(self._clear_logs)

        header.addWidget(title)
        header.addStretch()
        header.addWidget(QLabel("Port:"))
        header.addWidget(self._port_filter)
        header.addWidget(auto_scroll_cb)
        header.addWidget(clear_btn)
        layout.addLayout(header)

        # Log display
        self._log_view = QTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setFont(QFont("Consolas", 11))
        self._log_view.setStyleSheet("""
            QTextEdit {
                background: #0a0f1e;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 10px;
                padding: 12px;
            }
        """)
        layout.addWidget(self._log_view)

    def _load_logs(self):
        port_filter = self._port_filter.currentText()
        port = "" if port_filter == "Tous les ports" else port_filter
        logs = db.get_logs(limit=MAX_DISPLAY, device_port=port)

        self._log_view.clear()
        for log in reversed(logs):
            self._append_log_entry(log)

        if self._auto_scroll:
            self._log_view.moveCursor(QTextCursor.MoveOperation.End)

        # Update port filter options
        if self._port_filter.count() == 1:
            all_logs = db.get_logs(limit=500)
            ports = sorted({l["device_port"] for l in all_logs if l.get("device_port")})
            for p in ports:
                if self._port_filter.findText(p) == -1:
                    self._port_filter.addItem(p)

    def _append_log_entry(self, log: dict):
        direction = log.get("direction", "")
        message = log.get("message", "")
        port = log.get("device_port", "")
        level = log.get("level", "DEBUG")
        ts = log.get("created_at", "")[:19]

        if direction == ">":
            color = "#60a5fa"   # sent = blue
            prefix = f"[{ts}][{port}] >> "
        elif direction == "<":
            color = "#34d399"   # received = green
            prefix = f"[{ts}][{port}] << "
        elif level == "ERROR":
            color = "#f87171"
            prefix = f"[{ts}][{port}] !! "
        else:
            color = "#94a3b8"
            prefix = f"[{ts}][{port}]    "

        cursor = self._log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        fmt = cursor.charFormat()
        fmt.setForeground(QColor(color))
        cursor.setCharFormat(fmt)
        cursor.insertText(prefix + message + "\n")

    def _clear_logs(self):
        db.clear_logs()
        self._log_view.clear()

    def on_log_added(self, port: str, direction: str, text: str):
        """Called from main window when a new log entry arrives."""
        import datetime
        log = {
            "direction": direction,
            "message": text,
            "device_port": port,
            "level": "DEBUG",
            "created_at": datetime.datetime.now().isoformat(),
        }
        self._append_log_entry(log)
        if self._auto_scroll:
            self._log_view.moveCursor(QTextCursor.MoveOperation.End)

        # Add port to filter if new
        if port and self._port_filter.findText(port) == -1:
            self._port_filter.addItem(port)

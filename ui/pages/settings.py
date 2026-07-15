"""
Settings Page – application configuration.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QCheckBox, QFrame, QFormLayout, QLineEdit,
    QGroupBox, QMessageBox,
)

from pathlib import Path
from database import db_manager as db
from database.db_manager import get_db_path


def _group(title: str) -> tuple[QGroupBox, QFormLayout]:
    g = QGroupBox(title)
    g.setStyleSheet("""
        QGroupBox { color: #94a3b8; font-size: 12px; border: 1px solid #334155;
                    border-radius: 10px; margin-top: 12px; padding: 12px; }
        QGroupBox::title { subcontrol-origin: margin; left: 12px; color: #60a5fa; }
    """)
    form = QFormLayout(g)
    form.setSpacing(10)
    form.setContentsMargins(16, 20, 16, 16)
    return g, form


INPUT_STYLE = (
    "background: #0f172a; border: 1px solid #334155; border-radius: 7px;"
    "padding: 6px 10px; color: #e2e8f0;"
)


class SettingsPage(QWidget):

    def __init__(self, device_manager, campaign_engine, signals, **kwargs):
        super().__init__()
        self._dm = device_manager
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(20)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        title = QLabel("Paramètres")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")
        layout.addWidget(title)

        # Serial port settings
        grp_serial, form_serial = _group("Ports série")
        self._baud_spin = QSpinBox()
        self._baud_spin.setRange(9600, 921600)
        self._baud_spin.setValue(int(db.get_setting("serial_baudrate", "115200")))
        self._baud_spin.setSingleStep(9600)
        self._baud_spin.setStyleSheet(INPUT_STYLE)
        form_serial.addRow("Débit (baud)", self._baud_spin)

        self._timeout_spin = QSpinBox()
        self._timeout_spin.setRange(1, 30)
        self._timeout_spin.setValue(int(float(db.get_setting("serial_timeout", "5"))))
        self._timeout_spin.setSuffix(" s")
        self._timeout_spin.setStyleSheet(INPUT_STYLE)
        form_serial.addRow("Timeout", self._timeout_spin)
        layout.addWidget(grp_serial)

        serial_note = QLabel("S'applique aux prochaines connexions (les appareils déjà connectés ne sont pas affectés).")
        serial_note.setStyleSheet("color: #64748b; font-size: 11px;")
        serial_note.setWordWrap(True)
        layout.addWidget(serial_note)

        # Phone number defaults
        grp_phone, form_phone = _group("Numéros de téléphone")
        self._country_code_input = QLineEdit()
        self._country_code_input.setPlaceholderText("+235")
        self._country_code_input.setText(db.get_setting("default_country_code", "+235"))
        self._country_code_input.setStyleSheet(INPUT_STYLE)
        form_phone.addRow("Code pays par défaut", self._country_code_input)
        layout.addWidget(grp_phone)

        phone_note = QLabel(
            "Ajouté automatiquement aux numéros importés (CSV/XLSX) ou ajoutés "
            "manuellement qui n'ont pas déjà un indicatif international."
        )
        phone_note.setStyleSheet("color: #64748b; font-size: 11px;")
        phone_note.setWordWrap(True)
        layout.addWidget(phone_note)

        # Campaign defaults
        grp_camp, form_camp = _group("Campagnes (par défaut)")
        self._delay_spin = QSpinBox()
        self._delay_spin.setRange(1, 120)
        self._delay_spin.setValue(int(db.get_setting("campaign_delay", "3")))
        self._delay_spin.setSuffix(" s")
        self._delay_spin.setStyleSheet(INPUT_STYLE)
        form_camp.addRow("Délai entre envois", self._delay_spin)

        self._retry_spin = QSpinBox()
        self._retry_spin.setRange(1, 10)
        self._retry_spin.setValue(int(db.get_setting("campaign_retry", "3")))
        self._retry_spin.setStyleSheet(INPUT_STYLE)
        form_camp.addRow("Tentatives max", self._retry_spin)
        layout.addWidget(grp_camp)

        # Save button
        save_btn = QPushButton("💾  Enregistrer")
        save_btn.setFixedHeight(36)
        save_btn.setStyleSheet("""
            QPushButton { background: #3b82f6; color: white; border-radius: 8px;
                          font-weight: bold; padding: 0 20px; }
            QPushButton:hover { background: #2563eb; }
        """)
        save_btn.clicked.connect(self._save)
        save_row = QHBoxLayout()
        save_row.addWidget(save_btn)
        save_row.addStretch()
        layout.addLayout(save_row)

        # Database info
        grp_db, form_db = _group("Base de données")
        db_path_label = QLabel(str(get_db_path()))
        db_path_label.setStyleSheet("color: #64748b; font-size: 11px; font-family: monospace;")
        db_path_label.setWordWrap(True)
        form_db.addRow("Emplacement", db_path_label)
        layout.addWidget(grp_db)

        # About
        grp_about, form_about = _group("À propos")
        form_about.addRow("Application", QLabel("SMS Campaign Manager"))
        form_about.addRow("Version", QLabel("1.0.0"))
        form_about.addRow("Technologie", QLabel("Python 3.12 • PySide6 • SQLite • pySerial"))
        for i in range(form_about.rowCount()):
            lbl = form_about.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if lbl and lbl.widget():
                lbl.widget().setStyleSheet("color: #94a3b8;")
        layout.addWidget(grp_about)
        layout.addStretch()

    def _save(self):
        code = self._country_code_input.text().strip() or "+235"
        if not code.startswith("+"):
            code = f"+{code}"

        db.set_setting("serial_baudrate", str(self._baud_spin.value()))
        db.set_setting("serial_timeout", str(self._timeout_spin.value()))
        db.set_setting("default_country_code", code)
        db.set_setting("campaign_delay", str(self._delay_spin.value()))
        db.set_setting("campaign_retry", str(self._retry_spin.value()))
        self._country_code_input.setText(code)
        self._dm.update_serial_settings(self._baud_spin.value(), self._timeout_spin.value())
        QMessageBox.information(
            self, "Réglages enregistrés",
            "Les réglages ont été sauvegardés.\nLe débit/timeout s'appliquera aux prochaines "
            "connexions d'appareils, le code pays aux prochains imports/ajouts de contacts, "
            "et les délais/tentatives seront les valeurs par défaut des nouvelles campagnes."
        )

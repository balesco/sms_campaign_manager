"""
Campaigns Page – create and manage SMS campaigns.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QFrame, QScrollArea, QSplitter,
    QSpinBox, QLineEdit, QListWidget, QListWidgetItem,
    QProgressBar, QMessageBox, QSizePolicy, QComboBox,
)

from core.device_manager import DeviceManager, DeviceInfo, DeviceWorker
from core.campaign_engine import CampaignEngine, CampaignProgress
from core.template_engine import extract_variables, render, find_unknown_variables
from core.sms_pdu import count_parts
from database import db_manager as db


def _btn(text: str, color: str = "#3b82f6", hover: str = "#2563eb") -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(36)
    b.setStyleSheet(f"""
        QPushButton {{ background: {color}; color: white; border-radius: 8px;
                       font-weight: bold; padding: 0 16px; }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:disabled {{ background: #334155; color: #64748b; }}
    """)
    return b


class CampaignEditor(QFrame):
    """Left panel: compose message and set campaign options."""

    def __init__(self, on_preview, on_group_change=None, parent=None):
        super().__init__(parent)
        self._on_preview = on_preview
        self._on_group_change = on_group_change
        self._available_vars: list[str] = []
        self.setStyleSheet("background: #1e293b; border-radius: 12px; border: 1px solid #334155;")
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        # Campaign name
        lbl = QLabel("Nom de la campagne")
        lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(lbl)
        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("Ex: Formation Python Juillet 2026")
        self._name_input.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 8px;"
            "padding: 8px 12px; color: #e2e8f0;"
        )
        layout.addWidget(self._name_input)

        # Recipient group
        lbl_group = QLabel("Destinataires")
        lbl_group.setStyleSheet("color: #94a3b8; font-size: 12px; margin-top: 6px;")
        layout.addWidget(lbl_group)
        self._group_combo = QComboBox()
        self._group_combo.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 8px;"
            "padding: 6px 10px; color: #e2e8f0;"
        )
        self._group_combo.currentIndexChanged.connect(
            lambda: self._on_group_change() if self._on_group_change else None
        )
        layout.addWidget(self._group_combo)

        # Template editor
        lbl2 = QLabel("Message template")
        lbl2.setStyleSheet("color: #94a3b8; font-size: 12px; margin-top: 6px;")
        layout.addWidget(lbl2)

        self._editor = QTextEdit()
        self._editor.setPlaceholderText(
            "Bonjour %name%,\n\nMerci pour votre inscription à %formation%.\nÀ le %date%.\n\nCordialement."
        )
        self._editor.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 8px;"
            "padding: 10px; color: #e2e8f0; font-family: 'Consolas'; font-size: 13px;"
        )
        self._editor.setMinimumHeight(160)
        self._editor.textChanged.connect(self._on_text_change)
        layout.addWidget(self._editor)

        # Variable browser
        lbl3 = QLabel("Variables disponibles (double-clic pour insérer)")
        lbl3.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(lbl3)

        self._var_list = QListWidget()
        self._var_list.setFixedHeight(80)
        self._var_list.setStyleSheet("""
            QListWidget { background: #0f172a; border: 1px solid #334155;
                          border-radius: 8px; color: #60a5fa; font-family: monospace; }
            QListWidget::item:hover { background: #1e293b; }
        """)
        self._var_list.itemDoubleClicked.connect(self._insert_variable)
        layout.addWidget(self._var_list)

        # Unknown vars warning
        self._warn_label = QLabel()
        self._warn_label.setStyleSheet("color: #f87171; font-size: 11px;")
        self._warn_label.setWordWrap(True)
        self._warn_label.hide()
        layout.addWidget(self._warn_label)

        # Device selection
        lbl4 = QLabel("Appareils à utiliser pour l'envoi")
        lbl4.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(lbl4)

        self._device_list = QListWidget()
        self._device_list.setFixedHeight(90)
        self._device_list.setStyleSheet("""
            QListWidget { background: #0f172a; border: 1px solid #334155;
                          border-radius: 8px; color: #e2e8f0; }
            QListWidget::item:hover { background: #1e293b; }
        """)
        layout.addWidget(self._device_list)

        # Options row
        opts_row = QHBoxLayout()
        opts_row.setSpacing(16)

        lbl_delay = QLabel("Délai (s)")
        lbl_delay.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self._delay_spin = QSpinBox()
        self._delay_spin.setRange(1, 60)
        self._delay_spin.setValue(int(db.get_setting("campaign_delay", "3")))
        self._delay_spin.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 6px;"
            "padding: 4px 8px; color: #e2e8f0;"
        )

        lbl_retry = QLabel("Tentatives")
        lbl_retry.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self._retry_spin = QSpinBox()
        self._retry_spin.setRange(1, 10)
        self._retry_spin.setValue(int(db.get_setting("campaign_retry", "3")))
        self._retry_spin.setStyleSheet(self._delay_spin.styleSheet())

        opts_row.addWidget(lbl_delay)
        opts_row.addWidget(self._delay_spin)
        opts_row.addStretch()
        opts_row.addWidget(lbl_retry)
        opts_row.addWidget(self._retry_spin)
        layout.addLayout(opts_row)

        # SMS count info
        self._sms_info = QLabel("")
        self._sms_info.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self._sms_info)

    def set_devices(self, infos: list[DeviceInfo]):
        checked_ports = {
            self._device_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self._device_list.count())
            if self._device_list.item(i).checkState() == Qt.CheckState.Checked
        }
        self._device_list.clear()
        ready = [i for i in infos if i.status == "ready"]
        for info in ready:
            item = QListWidgetItem(f"📱  {info.display_name}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = (not checked_ports) or (info.port in checked_ports)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, info.port)
            self._device_list.addItem(item)
        if not ready:
            placeholder = QListWidgetItem("Aucun appareil prêt — connectez-en un dans 'Appareils'.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self._device_list.addItem(placeholder)

    def set_groups(self, groups: list[dict]):
        current = self._group_combo.currentData() if self._group_combo.count() else None
        self._group_combo.blockSignals(True)
        self._group_combo.clear()
        self._group_combo.addItem("Tous les contacts", None)
        for g in groups:
            self._group_combo.addItem(f"{g['name']} ({g['contact_count']})", g["id"])
        idx = self._group_combo.findData(current)
        self._group_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._group_combo.blockSignals(False)

    def get_selected_group(self) -> int | None:
        return self._group_combo.currentData()

    def get_selected_devices(self) -> list[str]:
        ports = []
        for i in range(self._device_list.count()):
            item = self._device_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                port = item.data(Qt.ItemDataRole.UserRole)
                if port:
                    ports.append(port)
        return ports

    def set_available_vars(self, columns: list[str]):
        self._available_vars = columns
        self._var_list.clear()
        for col in columns:
            item = QListWidgetItem(f"%{col}%")
            self._var_list.addItem(item)

    def _insert_variable(self, item: QListWidgetItem):
        self._editor.insertPlainText(item.text())
        self._editor.setFocus()

    def _on_text_change(self):
        text = self._editor.toPlainText()
        unknowns = find_unknown_variables(text, self._available_vars)
        if unknowns:
            self._warn_label.setText(f"⚠ Variables inconnues: {', '.join(f'%{v}%' for v in unknowns)}")
            self._warn_label.show()
        else:
            self._warn_label.hide()

        char_count = len(text)
        sms_count = count_parts(text) if text else 1
        self._sms_info.setText(f"{char_count} caractères • {sms_count} SMS")
        self._on_preview()

    def get_template(self) -> str:
        return self._editor.toPlainText()

    def get_name(self) -> str:
        return self._name_input.text().strip()

    def get_delay(self) -> int:
        return self._delay_spin.value()

    def get_retry(self) -> int:
        return self._retry_spin.value()


class CampaignList(QFrame):
    """Right panel: list of past/active campaigns with progress."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: #1e293b; border-radius: 12px; border: 1px solid #334155;")
        self._campaign_widgets: dict[int, QWidget] = {}
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QLabel("Campagnes")
        header.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        header.setStyleSheet("color: #f1f5f9;")
        layout.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        self._inner = QWidget()
        self._inner_layout = QVBoxLayout(self._inner)
        self._inner_layout.setSpacing(8)
        self._inner_layout.addStretch()
        scroll.setWidget(self._inner)
        layout.addWidget(scroll)

    def refresh(self, campaigns: list[dict], callbacks: dict):
        # Clear existing
        while self._inner_layout.count() > 1:
            item = self._inner_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._campaign_widgets.clear()

        for camp in campaigns:
            card = self._make_card(camp, callbacks)
            self._campaign_widgets[camp["id"]] = card
            self._inner_layout.insertWidget(0, card)

    @staticmethod
    def _action_btn(text: str, color: str, hover: str) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(28)
        b.setStyleSheet(f"""
            QPushButton {{ background: {color}; color: white; border-radius: 6px; font-size: 11px; }}
            QPushButton:hover {{ background: {hover}; }}
        """)
        return b

    def _make_card(self, camp: dict, callbacks: dict) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background: #0f172a; border-radius: 10px; border: 1px solid #334155;")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(6)

        header_row = QHBoxLayout()
        name = QLabel(camp["name"])
        name.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        name.setStyleSheet("color: #f1f5f9;")

        status_colors = {
            "running": "#34d399", "completed": "#60a5fa",
            "failed": "#f87171", "draft": "#94a3b8", "cancelled": "#64748b",
            "paused": "#fbbf24",
        }
        status_lbl = QLabel(camp["status"].capitalize())
        status_lbl.setStyleSheet(f"color: {status_colors.get(camp['status'], '#94a3b8')}; font-size: 11px;")

        header_row.addWidget(name)
        header_row.addStretch()
        header_row.addWidget(status_lbl)
        cl.addLayout(header_row)

        total = camp.get("total", 0)
        sent = camp.get("sent", 0)
        failed = camp.get("failed", 0)
        percent = int((sent + failed) / total * 100) if total > 0 else 0

        bar = QProgressBar()
        bar.setValue(percent)
        bar.setFixedHeight(6)
        bar.setTextVisible(False)
        bar.setStyleSheet("""
            QProgressBar { background: #1e293b; border-radius: 3px; border: none; }
            QProgressBar::chunk { background: #3b82f6; border-radius: 3px; }
        """)
        cl.addWidget(bar)

        info = QLabel(f"✅ {sent}  ❌ {failed}  📋 {total}")
        info.setStyleSheet("color: #64748b; font-size: 11px;")
        cl.addWidget(info)

        status = camp["status"]
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        if status == "running":
            pause_btn = self._action_btn("⏸  Pause", "#f59e0b", "#d97706")
            pause_btn.clicked.connect(lambda: callbacks["pause"](camp["id"]))
            stop_btn = self._action_btn("⏹  Annuler", "#ef4444", "#dc2626")
            stop_btn.clicked.connect(lambda: callbacks["stop"](camp["id"]))
            btn_row.addWidget(pause_btn)
            btn_row.addWidget(stop_btn)
        elif status in ("paused", "cancelled", "failed"):
            resume_btn = self._action_btn("▶  Reprendre", "#34d399", "#10b981")
            resume_btn.clicked.connect(lambda: callbacks["resume"](camp["id"]))
            del_btn = self._action_btn("🗑  Supprimer", "#475569", "#64748b")
            del_btn.clicked.connect(lambda: callbacks["delete"](camp["id"]))
            btn_row.addWidget(resume_btn)
            btn_row.addWidget(del_btn)
        else:  # completed / draft
            del_btn = self._action_btn("🗑  Supprimer", "#475569", "#64748b")
            del_btn.clicked.connect(lambda: callbacks["delete"](camp["id"]))
            btn_row.addWidget(del_btn)

        cl.addLayout(btn_row)
        return card

    def update_progress(self, prog: CampaignProgress):
        card = self._campaign_widgets.get(prog.campaign_id)
        if not card:
            return
        bar = card.findChild(QProgressBar)
        if bar:
            bar.setValue(int(prog.percent))
        label = card.findChildren(QLabel)
        for lbl in label:
            if "✅" in lbl.text():
                lbl.setText(f"✅ {prog.sent}  ❌ {prog.failed}  📋 {prog.total}")
                break


class CampaignsPage(QWidget):

    def __init__(self, device_manager: DeviceManager,
                 campaign_engine: CampaignEngine, signals, **kwargs):
        super().__init__()
        self._dm = device_manager
        self._ce = campaign_engine
        self._preview_contact: dict | None = None
        self._build_ui()
        self._refresh_campaigns()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Campagnes SMS")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")
        self._launch_btn = _btn("🚀  Lancer la campagne", "#34d399", "#10b981")
        self._launch_btn.clicked.connect(self._launch_campaign)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self._launch_btn)
        layout.addLayout(header)

        # Splitter: editor | preview + list
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setStyleSheet("QSplitter::handle { background: #334155; }")

        # Editor
        self._editor = CampaignEditor(on_preview=self._update_preview,
                                      on_group_change=self._on_group_change)
        splitter.addWidget(self._editor)

        # Right panel
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        # Preview
        preview_frame = QFrame()
        preview_frame.setStyleSheet("background: #1e293b; border-radius: 12px; border: 1px solid #334155;")
        pfl = QVBoxLayout(preview_frame)
        pfl.setContentsMargins(16, 14, 16, 14)
        pfl.setSpacing(8)

        preview_header = QHBoxLayout()
        preview_title = QLabel("Aperçu du message")
        preview_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        preview_title.setStyleSheet("color: #f1f5f9;")

        # Contact selector for preview
        self._preview_combo = QComboBox()
        self._preview_combo.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 6px;"
            "padding: 4px 8px; color: #e2e8f0;"
        )
        self._preview_combo.currentIndexChanged.connect(self._update_preview)
        preview_header.addWidget(preview_title)
        preview_header.addStretch()
        preview_header.addWidget(self._preview_combo)
        pfl.addLayout(preview_header)

        self._preview_text = QLabel("Saisissez un message…")
        self._preview_text.setWordWrap(True)
        self._preview_text.setStyleSheet(
            "background: #0f172a; border-radius: 8px; padding: 12px;"
            "color: #e2e8f0; font-size: 13px; border: 1px solid #334155;"
        )
        self._preview_text.setMinimumHeight(100)
        pfl.addWidget(self._preview_text)

        self._char_label = QLabel("")
        self._char_label.setStyleSheet("color: #64748b; font-size: 11px;")
        pfl.addWidget(self._char_label)

        right_layout.addWidget(preview_frame)

        self._campaign_list = CampaignList()
        right_layout.addWidget(self._campaign_list, 1)

        splitter.addWidget(right)
        splitter.setSizes([600, 500])
        layout.addWidget(splitter, 1)

        self._refresh_groups()
        self._load_preview_contacts()
        self._load_columns()
        self._refresh_devices()

    def on_page_shown(self):
        """Called by MainWindow whenever this tab becomes visible — contacts
        or groups may have changed on the Contacts page in the meantime."""
        self._refresh_groups()
        self._load_preview_contacts()
        self._load_columns()

    def _refresh_devices(self):
        self._editor.set_devices(self._dm.get_all_infos())

    def _refresh_groups(self):
        self._editor.set_groups(db.get_all_groups())

    def on_device_update(self, info: DeviceInfo):
        self._refresh_devices()

    def _on_group_change(self):
        self._load_preview_contacts()
        self._load_columns()
        self._update_preview()

    def _load_columns(self):
        contacts = db.get_all_contacts(group_id=self._editor.get_selected_group())
        if contacts:
            fixed = {"id", "phone", "group_id"}
            cols = ["phone"] + [k for k in contacts[0] if k not in fixed]
            self._editor.set_available_vars(cols)

    def _load_preview_contacts(self):
        contacts = db.get_all_contacts(group_id=self._editor.get_selected_group())[:20]
        self._preview_combo.clear()
        self._preview_contacts = contacts
        for c in contacts:
            label = c.get("phone", "")
            for k, v in c.items():
                if k not in ("id", "phone", "group_id") and v:
                    label = f"{v} ({c['phone']})"
                    break
            self._preview_combo.addItem(label)

    def _update_preview(self):
        template = self._editor.get_template()
        idx = self._preview_combo.currentIndex()
        if idx >= 0 and idx < len(self._preview_contacts):
            ctx = self._preview_contacts[idx]
        else:
            ctx = {}
        rendered = render(template, ctx)
        self._preview_text.setText(rendered or "Saisissez un message…")
        n = len(rendered)
        sms_n = count_parts(rendered) if rendered else 1
        self._char_label.setText(f"{n} caractères • {sms_n} SMS par destinataire")

    def _launch_campaign(self):
        name = self._editor.get_name()
        template = self._editor.get_template().strip()

        if not name:
            QMessageBox.warning(self, "Champ manquant", "Veuillez entrer un nom de campagne.")
            return
        if not template:
            QMessageBox.warning(self, "Message vide", "Le message ne peut pas être vide.")
            return

        group_id = self._editor.get_selected_group()
        contacts = db.get_all_contacts(group_id=group_id)
        if not contacts:
            msg = "Aucun contact dans ce groupe." if group_id else "Importez des contacts d'abord."
            QMessageBox.warning(self, "Aucun contact", msg)
            return

        selected_ports = self._editor.get_selected_devices()
        if not selected_ports:
            QMessageBox.warning(self, "Aucun appareil sélectionné",
                                "Sélectionnez au moins un appareil GSM prêt.")
            return
        devices = [self._dm.get_worker(p) for p in selected_ports]
        devices = [d for d in devices if d is not None and d.is_ready]
        if not devices:
            QMessageBox.warning(self, "Aucun appareil", "Connectez au moins un appareil GSM.")
            return

        # Confirm
        if group_id:
            group_label = next(
                (g["name"] for g in db.get_all_groups() if g["id"] == group_id),
                "groupe sélectionné"
            )
        else:
            group_label = "tous les contacts"
        reply = QMessageBox.question(
            self, "Confirmer le lancement",
            f"Envoyer '{name}' à {len(contacts)} contacts ({group_label}) "
            f"via {len(devices)} appareil(s) ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # Build recipients
        campaign_id = db.create_campaign(
            name, template,
            delay=self._editor.get_delay(),
            retry=self._editor.get_retry()
        )
        recipients = []
        for c in contacts:
            ctx = {k: v for k, v in c.items() if k not in ("id", "group_id")}
            msg = render(template, ctx)
            recipients.append({
                "contact_id": c.get("id"),
                "phone": c["phone"],
                "message": msg,
            })
        db.insert_recipients(campaign_id, recipients)

        self._ce.start_campaign(campaign_id, device_ports=[d.info.port for d in devices])
        self._refresh_campaigns()
        QMessageBox.information(self, "Campagne lancée",
                                f"Campagne #{campaign_id} démarrée avec {len(recipients)} messages.")

    def _pause_campaign(self, campaign_id: int):
        self._ce.pause_campaign(campaign_id)
        QTimer.singleShot(500, self._refresh_campaigns)

    def _resume_campaign(self, campaign_id: int):
        # Resume with whatever devices are ready right now — not necessarily
        # the ones originally selected, since a lot may have changed since.
        if not self._dm.get_ready_devices():
            QMessageBox.warning(
                self, "Aucun appareil connecté",
                "Connectez au moins un appareil GSM prêt avant de reprendre cette campagne."
            )
            return
        self._ce.resume_campaign(campaign_id)
        QTimer.singleShot(500, self._refresh_campaigns)

    def _stop_campaign(self, campaign_id: int):
        self._ce.stop_campaign(campaign_id)
        QTimer.singleShot(500, self._refresh_campaigns)

    def _delete_campaign(self, campaign_id: int):
        reply = QMessageBox.question(
            self, "Confirmer la suppression",
            "Supprimer cette campagne et tout son historique d'envoi ? Cette action est irréversible.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self._ce.is_running(campaign_id):
            self._ce.stop_campaign(campaign_id)
        db.delete_campaign(campaign_id)
        self._refresh_campaigns()

    def _refresh_campaigns(self):
        campaigns = db.get_all_campaigns()
        self._campaign_list.refresh(campaigns, {
            "pause": self._pause_campaign,
            "resume": self._resume_campaign,
            "stop": self._stop_campaign,
            "delete": self._delete_campaign,
        })
        self._refresh_groups()
        self._load_preview_contacts()
        self._load_columns()

    def on_campaign_progress(self, prog: CampaignProgress):
        self._campaign_list.update_progress(prog)
        if prog.status in ("completed", "cancelled", "failed", "paused"):
            QTimer.singleShot(1000, self._refresh_campaigns)

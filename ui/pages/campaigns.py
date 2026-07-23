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
    QDialog, QTableWidget, QTableWidgetItem, QHeaderView,
)

from core.device_manager import DeviceManager, DeviceInfo, DeviceWorker
from core.campaign_engine import CampaignEngine, CampaignProgress
from core.template_engine import extract_variables, render, find_unknown_variables
from core.sms_pdu import count_parts
from utils.validators import is_valid_phone, normalize_phone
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
        sent = camp.get("sent_count", camp.get("sent", 0))
        failed = camp.get("failed_count", camp.get("failed", 0))
        pending_count = camp.get("pending_count", 0)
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
        else:
            # Whether "Reprendre" shows depends on real pending recipients,
            # not the stored status — a paused/cancelled campaign that had
            # already finished sending everything has nothing left to resume.
            if pending_count > 0:
                resume_btn = self._action_btn("▶  Reprendre", "#34d399", "#10b981")
                resume_btn.clicked.connect(lambda: callbacks["resume"](camp["id"]))
                btn_row.addWidget(resume_btn)
            if failed > 0:
                failed_btn = self._action_btn(f"❌  Échecs ({failed})", "#7f1d1d", "#991b1b")
                failed_btn.clicked.connect(lambda: callbacks["view_failed"](camp["id"]))
                btn_row.addWidget(failed_btn)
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


class FailedRecipientsDialog(QDialog):
    """Lists the failed recipients of a campaign, lets the user fix a bad
    phone number inline, and requeues the selected ones for resending."""

    def __init__(self, campaign_id: int, on_resend, parent=None):
        super().__init__(parent)
        self._campaign_id = campaign_id
        self._on_resend = on_resend
        self._recipients: list[dict] = []
        self.setWindowTitle("Messages échoués")
        self.resize(720, 460)
        self.setStyleSheet("background: #0f172a; color: #e2e8f0;")
        self._build()
        self._load()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        title = QLabel("Messages échoués")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")
        layout.addWidget(title)

        info = QLabel("Corrigez le numéro si besoin, cochez les messages à renvoyer, puis validez.")
        info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["", "Téléphone", "Message", "Erreur"])
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(1, 150)
        self._table.setStyleSheet("""
            QTableWidget { background: #1e293b; border: 1px solid #334155; border-radius: 8px;
                           gridline-color: #334155; color: #e2e8f0; }
            QHeaderView::section { background: #0f172a; color: #94a3b8; border: none; padding: 6px; }
        """)
        layout.addWidget(self._table, 1)

        btn_row = QHBoxLayout()
        select_all_btn = QPushButton("Tout sélectionner")
        select_all_btn.setStyleSheet("color: #94a3b8; background: transparent; border: none;")
        select_all_btn.clicked.connect(self._select_all)
        btn_row.addWidget(select_all_btn)
        btn_row.addStretch()
        close_btn = QPushButton("Fermer")
        close_btn.setFixedHeight(36)
        close_btn.setStyleSheet(
            "QPushButton { background: #334155; color: #e2e8f0; border-radius: 8px; padding: 0 16px; }"
            "QPushButton:hover { background: #475569; }"
        )
        close_btn.clicked.connect(self.reject)
        resend_btn = _btn("📤  Renvoyer la sélection", "#34d399", "#10b981")
        resend_btn.clicked.connect(self._resend_selected)
        btn_row.addWidget(close_btn)
        btn_row.addWidget(resend_btn)
        layout.addLayout(btn_row)

    def _load(self):
        self._recipients = db.get_failed_recipients(self._campaign_id)
        self._table.setRowCount(len(self._recipients))
        for row, r in enumerate(self._recipients):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Unchecked)
            self._table.setItem(row, 0, chk)

            phone_item = QTableWidgetItem(r["phone"])
            self._table.setItem(row, 1, phone_item)

            msg_item = QTableWidgetItem(r["message"])
            msg_item.setFlags(msg_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 2, msg_item)

            err_item = QTableWidgetItem(r.get("error_message") or "")
            err_item.setFlags(err_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 3, err_item)

        if not self._recipients:
            self._table.setRowCount(1)
            placeholder = QTableWidgetItem("Aucun message échoué pour cette campagne.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self._table.setItem(0, 0, placeholder)
            self._table.setSpan(0, 0, 1, 4)

    def _select_all(self):
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            if item and (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                item.setCheckState(Qt.CheckState.Checked)

    def _resend_selected(self):
        ids_to_resend: list[int] = []
        invalid: list[str] = []

        for row, r in enumerate(self._recipients):
            chk_item = self._table.item(row, 0)
            if not chk_item or chk_item.checkState() != Qt.CheckState.Checked:
                continue
            phone_item = self._table.item(row, 1)
            new_phone = normalize_phone(phone_item.text())
            if not is_valid_phone(new_phone):
                invalid.append(phone_item.text().strip() or "(vide)")
                continue
            if new_phone != r["phone"]:
                db.update_recipient_phone(r["id"], new_phone)
            db.requeue_recipient(r["id"])
            ids_to_resend.append(r["id"])

        if invalid:
            QMessageBox.warning(
                self, "Numéros invalides",
                "Ces numéros sont invalides et n'ont pas été renvoyés :\n" + "\n".join(invalid)
            )

        if not ids_to_resend:
            return

        self._on_resend(ids_to_resend)
        self.accept()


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

    def _view_failed(self, campaign_id: int):
        def on_resend(recipient_ids: list[int]):
            if self._ce.is_running(campaign_id):
                QMessageBox.information(
                    self, "Campagne en cours",
                    "Cette campagne est en cours d'envoi. Les messages corrigés ont été remis "
                    "en attente et seront envoyés via le bouton 'Reprendre' une fois l'envoi "
                    "actuel terminé."
                )
                self._refresh_campaigns()
                return
            if not self._dm.get_ready_devices():
                QMessageBox.warning(
                    self, "Aucun appareil connecté",
                    "Les messages ont été remis en attente, mais aucun appareil GSM n'est prêt. "
                    "Connectez-en un puis cliquez sur 'Reprendre'."
                )
                self._refresh_campaigns()
                return
            self._ce.resume_campaign(campaign_id)
            QTimer.singleShot(500, self._refresh_campaigns)

        dialog = FailedRecipientsDialog(campaign_id, on_resend, parent=self)
        dialog.exec()
        self._refresh_campaigns()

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
            "view_failed": self._view_failed,
        })
        self._refresh_groups()
        self._load_preview_contacts()
        self._load_columns()

    def on_campaign_progress(self, prog: CampaignProgress):
        self._campaign_list.update_progress(prog)
        if prog.status in ("completed", "cancelled", "failed", "paused"):
            QTimer.singleShot(1000, self._refresh_campaigns)

"""
Contacts Page – import, view, and manage recipient contacts.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QSortFilterProxyModel, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableView, QHeaderView, QFileDialog, QMessageBox,
    QDialog, QComboBox, QFormLayout, QDialogButtonBox,
    QLineEdit, QFrame, QSizePolicy, QListWidget, QListWidgetItem, QInputDialog,
)

from database import db_manager as db
from utils.validators import (
    validate_contacts, is_valid_phone, normalize_phone, apply_default_country_code,
)

try:
    import pandas as pd
    PANDAS_OK = True
except ImportError:
    PANDAS_OK = False


# ── Contact table model ────────────────────────────────────────────────────────

class ContactTableModel(QAbstractTableModel):

    FIXED_COLS = ["ID", "Téléphone"]

    def __init__(self, contacts: list[dict], parent=None):
        super().__init__(parent)
        self._contacts = contacts
        self._extra_cols: list[str] = []
        if contacts:
            fixed = {"id", "phone", "group_id"}
            self._extra_cols = [k for k in contacts[0] if k not in fixed]
        self._headers = self.FIXED_COLS + [c.capitalize() for c in self._extra_cols]

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._contacts)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self._headers)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._contacts[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(row.get("id", ""))
            if col == 1:
                return row.get("phone", "")
            key = self._extra_cols[col - 2] if col - 2 < len(self._extra_cols) else ""
            return str(row.get(key, ""))
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor("#e2e8f0")
        if role == Qt.ItemDataRole.BackgroundRole:
            return QColor("#1e293b") if index.row() % 2 == 0 else QColor("#263348")
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self._headers[section] if section < len(self._headers) else ""
        return None

    def get_contact(self, row: int) -> dict:
        return self._contacts[row]

    def get_columns(self) -> list[str]:
        fixed = ["phone"]
        return fixed + self._extra_cols


# ── Column mapping dialog ──────────────────────────────────────────────────────

class ColumnMappingDialog(QDialog):
    """Let user map CSV columns → phone + optional variables, and assign a group."""

    def __init__(self, columns: list[str], existing_groups: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Mappage des colonnes")
        self.setMinimumWidth(420)
        self._columns = columns
        self._existing_groups = existing_groups or []
        self._combos: dict[str, QComboBox] = {}
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 20, 24, 20)

        info = QLabel("Associez la colonne 'Numéro de téléphone'.\nLes autres colonnes seront des variables.")
        info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(info)

        form = QFormLayout()
        form.setSpacing(10)

        combo = QComboBox()
        for c in self._columns:
            combo.addItem(c)
        # Auto-select likely phone column
        for i, c in enumerate(self._columns):
            if any(kw in c.lower() for kw in ("phone", "tel", "mobile", "numéro", "numero", "gsm")):
                combo.setCurrentIndex(i)
                break
        self._combos["phone"] = combo
        form.addRow("📞  Numéro de téléphone *", combo)

        self._group_combo = QComboBox()
        self._group_combo.setEditable(True)
        self._group_combo.addItem("")
        for g in self._existing_groups:
            self._group_combo.addItem(g)
        form.addRow("🏷  Groupe (existant ou nouveau)", self._group_combo)

        layout.addLayout(form)

        self._btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._btn_box.accepted.connect(self.accept)
        self._btn_box.rejected.connect(self.reject)
        layout.addWidget(self._btn_box)

    def get_mapping(self) -> dict[str, str]:
        return {k: c.currentText() for k, c in self._combos.items()}

    def get_group_name(self) -> str:
        return self._group_combo.currentText().strip()


# ── Manual contact dialog ──────────────────────────────────────────────────────

class AddContactDialog(QDialog):
    """Add a single recipient manually, matching the existing variable columns."""

    def __init__(self, existing_columns: list[str], existing_groups: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ajouter un contact")
        self.setMinimumWidth(380)
        self._fields: dict[str, QLineEdit] = {}
        self._existing_groups = existing_groups or []
        self._build(existing_columns)

    def _build(self, existing_columns: list[str]):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(24, 20, 24, 20)

        form = QFormLayout()
        form.setSpacing(10)

        phone_input = QLineEdit()
        phone_input.setPlaceholderText("+23566000000")
        self._fields["phone"] = phone_input
        form.addRow("📞  Téléphone *", phone_input)

        extra_cols = [c for c in existing_columns if c not in ("phone", "id", "group_id", "groupe")]
        if not extra_cols:
            extra_cols = ["nom"]
        for col in extra_cols:
            inp = QLineEdit()
            self._fields[col] = inp
            form.addRow(f"{col.capitalize()}", inp)

        self._group_combo = QComboBox()
        self._group_combo.setEditable(True)
        self._group_combo.addItem("")
        for g in self._existing_groups:
            self._group_combo.addItem(g)
        form.addRow("🏷  Groupe", self._group_combo)

        layout.addLayout(form)

        self._error_label = QLabel()
        self._error_label.setStyleSheet("color: #f87171; font-size: 11px;")
        self._error_label.hide()
        layout.addWidget(self._error_label)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(self._on_accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _on_accept(self):
        phone = self._fields["phone"].text().strip()
        if not is_valid_phone(phone):
            self._error_label.setText("Numéro de téléphone invalide.")
            self._error_label.show()
            return
        self.accept()

    def get_contact(self) -> dict:
        contact = {k: v.text().strip() for k, v in self._fields.items()}
        contact["phone"] = normalize_phone(contact["phone"])
        return {k: v for k, v in contact.items() if v}

    def get_group_name(self) -> str:
        return self._group_combo.currentText().strip()


# ── Group management dialog ────────────────────────────────────────────────────

class GroupManagerDialog(QDialog):
    """Rename or delete existing groups. Deleting a group never deletes its
    contacts — they simply become ungrouped."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Gérer les groupes")
        self.setMinimumSize(420, 380)
        self._changed = False
        self._build()
        self._reload()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        info = QLabel(
            "Renommer ou supprimer un groupe. Supprimer un groupe ne supprime "
            "pas ses contacts — ils redeviennent simplement 'sans groupe'."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(info)

        self._list = QListWidget()
        self._list.setStyleSheet("""
            QListWidget { background: #0f172a; border: 1px solid #334155;
                          border-radius: 8px; color: #e2e8f0; }
            QListWidget::item { padding: 6px; }
            QListWidget::item:selected { background: rgba(59,130,246,0.25); }
        """)
        layout.addWidget(self._list, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        rename_btn = QPushButton("✏️  Renommer")
        rename_btn.clicked.connect(self._rename_selected)
        rename_btn.setStyleSheet(
            "QPushButton { background: #3b82f6; color: white; border-radius: 7px; padding: 8px 14px; }"
            "QPushButton:hover { background: #2563eb; }"
        )
        delete_btn = QPushButton("🗑  Supprimer")
        delete_btn.clicked.connect(self._delete_selected)
        delete_btn.setStyleSheet(
            "QPushButton { background: #ef4444; color: white; border-radius: 7px; padding: 8px 14px; }"
            "QPushButton:hover { background: #dc2626; }"
        )
        btn_row.addWidget(rename_btn)
        btn_row.addWidget(delete_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(self.accept)
        layout.addWidget(close_box)

    def _reload(self):
        self._list.clear()
        for g in db.get_all_groups():
            item = QListWidgetItem(f"{g['name']}  ({g['contact_count']} contact(s))")
            item.setData(Qt.ItemDataRole.UserRole, (g["id"], g["name"]))
            self._list.addItem(item)
        if self._list.count() == 0:
            placeholder = QListWidgetItem("Aucun groupe pour l'instant.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(placeholder)

    def _selected_group(self):
        item = self._list.currentItem()
        if not item or not item.data(Qt.ItemDataRole.UserRole):
            QMessageBox.information(self, "Aucune sélection", "Sélectionnez un groupe dans la liste.")
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _rename_selected(self):
        sel = self._selected_group()
        if not sel:
            return
        gid, name = sel
        new_name, ok = QInputDialog.getText(self, "Renommer le groupe", "Nouveau nom :", text=name)
        new_name = new_name.strip()
        if ok and new_name and new_name != name:
            db.rename_group(gid, new_name)
            self._changed = True
            self._reload()

    def _delete_selected(self):
        sel = self._selected_group()
        if not sel:
            return
        gid, name = sel
        reply = QMessageBox.question(
            self, "Confirmer",
            f"Supprimer le groupe « {name} » ?\nLes contacts resteront, "
            f"mais ne seront plus rattachés à aucun groupe.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            db.delete_group(gid)
            self._changed = True
            self._reload()

    def has_changes(self) -> bool:
        return self._changed


# ── Contacts Page ─────────────────────────────────────────────────────────────

class ContactsPage(QWidget):

    def __init__(self, device_manager, campaign_engine, signals, **kwargs):
        super().__init__()
        self._contacts: list[dict] = []
        self._column_names: list[str] = []
        self._build_ui()
        self._load_contacts()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Contacts")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        title.setStyleSheet("color: #f1f5f9;")

        self._count_label = QLabel("0 contact(s)")
        self._count_label.setStyleSheet("color: #64748b; font-size: 13px;")

        btn_add = self._import_btn("➕  Ajouter", self._add_contact)
        btn_csv = self._import_btn("📂  Importer CSV", self._import_csv)
        btn_xlsx = self._import_btn("📊  Importer XLSX", self._import_xlsx)
        btn_groups = self._import_btn("🏷  Groupes", self._manage_groups)
        btn_delete = self._import_btn("🗑  Supprimer", self._delete_selected)
        btn_clear = QPushButton("🗑  Effacer tout")
        btn_clear.clicked.connect(self._clear_all)
        btn_clear.setFixedHeight(34)
        btn_clear.setStyleSheet("""
            QPushButton { background: #ef4444; color: white; border-radius: 7px;
                          font-weight: bold; padding: 0 12px; }
            QPushButton:hover { background: #dc2626; }
        """)

        header.addWidget(title)
        header.addWidget(self._count_label)
        header.addStretch()
        header.addWidget(btn_add)
        header.addWidget(btn_csv)
        header.addWidget(btn_xlsx)
        header.addWidget(btn_groups)
        header.addWidget(btn_delete)
        header.addWidget(btn_clear)
        layout.addLayout(header)

        # Search bar + group filter
        search_row = QHBoxLayout()
        search_row.setSpacing(10)

        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍  Rechercher par numéro ou nom…")
        self._search.setStyleSheet("""
            QLineEdit { background: #1e293b; border: 1px solid #334155;
                        border-radius: 8px; padding: 8px 12px; color: #e2e8f0; }
        """)
        self._search.textChanged.connect(self._on_search)
        search_row.addWidget(self._search, 1)

        self._group_filter = QComboBox()
        self._group_filter.setStyleSheet(
            "background: #1e293b; border: 1px solid #334155; border-radius: 8px;"
            "padding: 6px 10px; color: #e2e8f0; min-width: 180px;"
        )
        self._group_filter.currentIndexChanged.connect(self._on_group_filter_change)
        search_row.addWidget(self._group_filter)

        layout.addLayout(search_row)

        # Table
        self._table = QTableView()
        self._table.setStyleSheet("""
            QTableView { background: #1e293b; border: 1px solid #334155;
                         border-radius: 10px; gridline-color: #334155; }
            QHeaderView::section { background: #0f172a; color: #94a3b8;
                                   padding: 8px; border: none; font-weight: bold; }
        """)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(False)
        layout.addWidget(self._table)

    @staticmethod
    def _import_btn(text: str, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.clicked.connect(slot)
        btn.setFixedHeight(34)
        btn.setStyleSheet("""
            QPushButton { background: #3b82f6; color: white; border-radius: 7px;
                          font-weight: bold; padding: 0 12px; }
            QPushButton:hover { background: #2563eb; }
        """)
        return btn

    def _load_contacts(self):
        self._refresh_group_filter()
        gid = self._group_filter.currentData()
        self._contacts = db.get_all_contacts(group_id=gid)
        self._refresh_table()

    def _refresh_group_filter(self):
        current = self._group_filter.currentData() if self._group_filter.count() else None
        self._group_filter.blockSignals(True)
        self._group_filter.clear()
        self._group_filter.addItem("Tous les groupes", None)
        for g in db.get_all_groups():
            self._group_filter.addItem(f"{g['name']} ({g['contact_count']})", g["id"])
        idx = self._group_filter.findData(current)
        self._group_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self._group_filter.blockSignals(False)

    def _on_group_filter_change(self):
        gid = self._group_filter.currentData()
        self._contacts = db.get_all_contacts(group_id=gid)
        self._refresh_table()

    def _refresh_table(self):
        self._count_label.setText(f"{len(self._contacts)} contact(s)")
        model = ContactTableModel(self._contacts)
        proxy = QSortFilterProxyModel()
        proxy.setSourceModel(model)
        proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        proxy.setFilterKeyColumn(-1)
        self._table.setModel(proxy)
        self._proxy_model = proxy
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def _on_search(self, text: str):
        if hasattr(self, "_proxy_model"):
            self._proxy_model.setFilterFixedString(text)

    def _import_csv(self):
        if not PANDAS_OK:
            QMessageBox.critical(self, "Erreur", "pandas n'est pas installé.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Importer CSV", "", "CSV (*.csv)")
        if path:
            self._import_file(path, "csv")

    def _import_xlsx(self):
        if not PANDAS_OK:
            QMessageBox.critical(self, "Erreur", "pandas / openpyxl ne sont pas installés.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Importer XLSX", "", "Excel (*.xlsx *.xls)")
        if path:
            self._import_file(path, "xlsx")

    def _import_file(self, path: str, fmt: str):
        try:
            if fmt == "csv":
                df = pd.read_csv(path, dtype=str)
            else:
                df = pd.read_excel(path, dtype=str)
            df.columns = [c.strip().lower() for c in df.columns]
            columns = list(df.columns)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Impossible de lire le fichier:\n{exc}")
            return

        # Column mapping
        existing_groups = [g["name"] for g in db.get_all_groups()]
        dlg = ColumnMappingDialog(columns, existing_groups, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        mapping = dlg.get_mapping()
        phone_col = mapping["phone"]
        group_name = dlg.get_group_name()
        group_id = db.get_or_create_group(group_name) if group_name else None

        # Build contacts list
        records = []
        for _, row in df.iterrows():
            contact = {"phone": str(row.get(phone_col, "")).strip()}
            for col in columns:
                if col != phone_col:
                    contact[col] = str(row.get(col, "")).strip()
            records.append(contact)

        # Validate — numbers without a country code get the default one prepended
        default_code = db.get_setting("default_country_code", "+235")
        valid, invalid, dupes = validate_contacts(records, default_country_code=default_code)
        msg = f"{len(valid)} contacts valides importés."
        if invalid:
            msg += f"\n{len(invalid)} numéros invalides ignorés."
        if dupes:
            msg += f"\n{len(dupes)} doublons ignorés."

        db.insert_contacts(valid, group_id=group_id)
        self._load_contacts()

        # Store column names for template engine
        extra = [c for c in columns if c != phone_col]
        self._column_names = ["phone"] + extra

        QMessageBox.information(self, "Importation terminée", msg)

    def _add_contact(self):
        existing_groups = [g["name"] for g in db.get_all_groups()]
        dlg = AddContactDialog(self.get_column_names(), existing_groups, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        contact = dlg.get_contact()
        if not contact.get("phone"):
            return
        default_code = db.get_setting("default_country_code", "+235")
        contact["phone"] = apply_default_country_code(contact["phone"], default_code)
        group_name = dlg.get_group_name()
        group_id = db.get_or_create_group(group_name) if group_name else None
        db.insert_contacts([contact], group_id=group_id)
        self._load_contacts()

    def _manage_groups(self):
        dlg = GroupManagerDialog(self)
        dlg.exec()
        if dlg.has_changes():
            self._load_contacts()

    def _clear_all(self):
        reply = QMessageBox.question(
            self, "Confirmer", "Supprimer tous les contacts ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            db.delete_all_contacts()
            self._load_contacts()

    def _delete_selected(self):
        sel = self._table.selectionModel().selectedRows()
        if not sel:
            QMessageBox.information(self, "Aucune sélection", "Veuillez sélectionner au moins un contact.")
            return

        ids = []
        model: ContactTableModel = self._proxy_model.sourceModel()
        for idx in sel:
            src = self._proxy_model.mapToSource(idx)
            try:
                contact = model.get_contact(src.row())
                cid = int(contact.get("id", 0))
                if cid:
                    ids.append(cid)
            except Exception:
                continue

        if not ids:
            QMessageBox.information(self, "Erreur", "Impossible de déterminer l'ID des contacts sélectionnés.")
            return

        reply = QMessageBox.question(
            self, "Confirmer", f"Supprimer {len(ids)} contact(s) sélectionné(s) ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        for cid in ids:
            db.delete_contact(cid)
        self._load_contacts()

    def get_column_names(self) -> list[str]:
        """Return available column names for template variables."""
        if self._contacts:
            fixed = {"id", "phone", "group_id", "groupe"}
            return ["phone"] + [k for k in self._contacts[0] if k not in fixed]
        return ["phone"]

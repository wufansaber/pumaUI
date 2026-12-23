from __future__ import annotations

import json
import os
import random
import tempfile
import time
from copy import deepcopy
from fnmatch import fnmatchcase
from pathlib import Path
from uuid import uuid4

from ...qt_compat import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QBrush,
    QColor,
    QIcon,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPrintDialog,
    QPainter,
    QPen,
    QPixmap,
    QPrinter,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSize,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimer,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ..wafer_alignment.dialogs import (
    AlignmentMenuDialog,
    AutoSiteAlignmentParametersDialog,
    LowMagDieCornerImageDialog,
)
from ..lot_plan import lot_plan_runtime_permissions
from ..nanopoint_tuning import update_reported_counts
from .models import (
    scan_progress,
    apply_high_defect_abort,
    default_job,
    default_run_setup,
    effective_wafer_defect_limit,
    inspection_abort_settings,
    RESULTS300_ROOT,
    wafer_id_same_for_repeats,
    format_elapsed,
    generate_inspection_result,
    manual_alignment_enabled,
    current_temporary_alignment,
    recipe_alignment_without_temporary,
    remember_temporary_alignment,
    temporary_alignment_enabled,
    matching_result_ids,
    transfer_prerequisite_errors,
    validate_run_setup,
)


def _exec(dialog):
    return dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


def wafer_presence_from_runtime(runtime):
    """Slots that contain a wafer, and the slot currently on the chuck."""
    runtime = runtime or {}
    port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
    slot_states = runtime.get("slot_states") or {}
    port_slots = slot_states.get(port)
    if port_slots is None:
        port_slots = slot_states.get(str(port), {})
    present = []
    loaded_slot = None
    for key, state in dict(port_slots or {}).items():
        try:
            number = int(key)
        except (TypeError, ValueError):
            continue
        text = str(state)
        if text in {"Present", "Loaded", "Aligned", "Loading", "Aligning", "Unloading"}:
            present.append(number)
        if text in {"Loaded", "Aligned"}:
            loaded_slot = number
    wafer_loaded = bool(runtime.get("wafer_loaded"))
    source = runtime.get("wafer_source_slot")
    if wafer_loaded and source not in (None, ""):
        try:
            loaded_slot = int(source)
        except (TypeError, ValueError):
            loaded_slot = None
        if loaded_slot is not None and loaded_slot not in present:
            present.append(loaded_slot)
    return sorted(set(present)), loaded_slot, wafer_loaded


def simulate_cassette_slots():
    """Random cassette slots that already contain a wafer. Independent of the chuck."""
    count = random.randint(1, 8)
    return sorted(random.sample(range(1, 26), count))


def _run_test_label(test, index):
    name = str(test.get("name") or f"Test {index + 1}")
    orientation = str(test.get("orientation") or "")
    short = next(
        (label for label in ("Down", "Up", "Left", "Right") if orientation.lower().startswith(label.lower())),
        "",
    )
    if not short and "(" in orientation:
        short = orientation.split("(", 1)[0].strip()
    return f"{name} ({short})" if short else name


def _lot_groups(results):
    groups = {}
    order = []
    for item in results or []:
        lot_id = str(item.get("lot_id") or "").strip()
        if not lot_id:
            continue
        if lot_id not in groups:
            groups[lot_id] = []
            order.append(lot_id)
        groups[lot_id].append(item)
    return [(lot_id, groups[lot_id]) for lot_id in order]


class RunLotResultsDialog(QDialog):
    """Select Lot Results browser used by Run One Wafer."""

    def __init__(self, results=None, parent=None):
        super().__init__(parent)
        self.results = list(results or [])
        self.selected_lot_id = ""
        self.selected_wafer_id = ""
        self.use_wafer = False
        self.folder_path = r"e:\Data\KTINSPTR\Usr\Results300"
        self._source = "Lot Results"
        self._lots = []
        self.setWindowTitle("Select Lot Results")
        self.resize(980, 640)
        self.setStyleSheet(
            "QDialog { background: #e7e1d4; }"
            "QLabel { background: transparent; color: #1c1c1c; }"
            "QPushButton { background: #f4f1ea; border: 1px solid #8d8a82; min-height: 24px; padding: 2px 10px; }"
            "QPushButton:checked { background: #d9e6f5; border: 1px solid #3d74b8; }"
            "QLineEdit, QComboBox, QTableWidget { background: #ffffff; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        root.addLayout(self._toolbar())
        body = QHBoxLayout()
        body.setSpacing(6)
        body.addWidget(self._source_rail())
        body.addWidget(self._center(), 1)
        body.addWidget(self._wafer_panel())
        root.addLayout(body, 1)
        self._reload()

    def _toolbar(self):
        tools = QHBoxLayout()
        self.results_button = QPushButton("Results")
        self.results_button.setCheckable(True)
        self.results_button.setChecked(True)
        tools.addWidget(self.results_button)
        self.search_button = QPushButton("Search")
        self.search_button.setCheckable(True)
        self.search_button.toggled.connect(self._search_toggled)
        tools.addWidget(self.search_button)
        folder = QPushButton("Folder...")
        folder.clicked.connect(self._choose_folder)
        tools.addWidget(folder)
        info = QPushButton("Info")
        info.clicked.connect(self._show_info)
        tools.addWidget(info)
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete_lot)
        tools.addWidget(delete)
        tools.addStretch(1)
        self.search_frame = QWidget()
        search_row = QHBoxLayout(self.search_frame)
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.addWidget(QLabel("Find"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Lot result name")
        self.search.textChanged.connect(self._reload)
        search_row.addWidget(self.search, 1)
        self.search_frame.setVisible(False)
        tools.addWidget(self.search_frame, 1)
        return tools

    def _source_rail(self):
        rail = QFrame()
        rail.setFixedWidth(118)
        rail.setStyleSheet("QFrame { background: #efe8d8; border: 1px solid #b7b1a4; }")
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(8)
        self.lot_source = QPushButton("Lot Results")
        self.recent_source = QPushButton("Recent Items")
        self.folder_source = QPushButton("Recipes300")
        for button, source in (
            (self.lot_source, "Lot Results"),
            (self.recent_source, "Recent Items"),
            (self.folder_source, "Folder"),
        ):
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, name=source: self._set_source(name))
            layout.addWidget(button)
        self.lot_source.setChecked(True)
        layout.addStretch(1)
        return rail

    def _center(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.lot_table = QTableWidget(0, 4)
        self.lot_table.setHorizontalHeaderLabels(["Nº", "Name", "Last Modified", "Status"])
        self._prepare_table(self.lot_table)
        self.lot_table.currentCellChanged.connect(self._lot_changed)
        layout.addWidget(self.lot_table, 1)
        self.lot_summary = QLabel("0 Items")
        layout.addWidget(self.lot_summary)
        self.wafer_table = QTableWidget(0, 5)
        self.wafer_table.setHorizontalHeaderLabels(
            ["Slot", "Repeat", "Wafer Id", "Status", "Defect Count"]
        )
        self._prepare_table(self.wafer_table)
        self.wafer_table.currentCellChanged.connect(lambda *_args: self._refresh_side())
        layout.addWidget(self.wafer_table)
        self.wafer_summary = QLabel("0 Items")
        layout.addWidget(self.wafer_summary)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Lot Result Name"))
        self.lot_name = QLineEdit()
        name_row.addWidget(self.lot_name, 1)
        name_row.addWidget(QLabel("Type"))
        self.lot_type = QComboBox()
        self.lot_type.addItems(["", "Patterned"])
        name_row.addWidget(self.lot_type)
        layout.addLayout(name_row)
        self.path_label = QLabel(f"Path  {self.folder_path}")
        layout.addWidget(self.path_label)
        buttons = QHBoxLayout()
        review = QPushButton("Review Only")
        review.clicked.connect(self._accept_review)
        use = QPushButton("Use Wafer")
        use.clicked.connect(self._accept_use_wafer)
        self.loaded_wafer = QRadioButton("Loaded")
        self.loaded_wafer.setChecked(True)
        self.inspected_wafer = QRadioButton("Inspected")
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(review)
        buttons.addWidget(use)
        buttons.addWidget(self.loaded_wafer)
        buttons.addWidget(self.inspected_wafer)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        return panel

    def _wafer_panel(self):
        panel = QFrame()
        panel.setFixedWidth(168)
        panel.setStyleSheet("QFrame { background: #d9d3c6; border-left: 1px solid #b7b1a4; }")
        layout = QVBoxLayout(panel)
        self.wafer_mark = QLabel("Wafer")
        self.wafer_mark.setAlignment(Qt.AlignCenter)
        self.wafer_mark.setFixedSize(92, 92)
        self.wafer_mark.setStyleSheet(
            "background: #4d4d4d; color: #d0d0d0; border: 1px solid #2d2d2d; border-radius: 46px;"
        )
        layout.addWidget(self.wafer_mark, 0, Qt.AlignHCenter)
        self.port_label = QLabel("Port  -")
        self.slot_label = QLabel("Slot  -")
        self.state_label = QLabel("State  -")
        self.alignment_label = QLabel("Alignment  -")
        self.angle_label = QLabel("Align. Angle  -")
        self.diameter_label = QLabel("Diameter  -")
        self.type_label = QLabel("Type  -")
        for label in (
            self.port_label,
            self.slot_label,
            self.state_label,
            self.alignment_label,
            self.angle_label,
            self.diameter_label,
            self.type_label,
        ):
            layout.addWidget(label)
        layout.addStretch(1)
        show = QPushButton("Show Wafer")
        show.clicked.connect(self._refresh_side)
        layout.addWidget(show)
        return panel

    def _prepare_table(self, table):
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        table.setMinimumHeight(140)

    def _search_toggled(self, checked):
        self.search_frame.setVisible(checked)
        if checked:
            self.search.setFocus()
        else:
            self.search.clear()

    def _set_source(self, source):
        self._source = source
        self.lot_source.setChecked(source == "Lot Results")
        self.recent_source.setChecked(source == "Recent Items")
        self.folder_source.setChecked(source == "Folder")
        self._reload()

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Browse for Folder", self.folder_path)
        if folder:
            self.folder_path = folder
            self.path_label.setText(f"Path  {self._current_path()}")

    def _current_lot(self):
        row = self.lot_table.currentRow()
        if 0 <= row < len(self._lots):
            return self._lots[row]
        return None

    def _current_wafer(self):
        lot = self._current_lot()
        if lot is None:
            return None
        row = self.wafer_table.currentRow()
        wafers = lot[1]
        if 0 <= row < len(wafers):
            return wafers[row]
        return wafers[0] if wafers else None

    def _current_path(self):
        wafer = self._current_wafer()
        if wafer and wafer.get("path"):
            return str(wafer.get("path"))
        name = self.lot_name.text().strip()
        return str(Path(self.folder_path) / name) if name else self.folder_path

    def _reload(self, *_args):
        query = self.search.text().strip().lower() if hasattr(self, "search") else ""
        lots = []
        for lot_id, wafers in _lot_groups(self.results):
            if self._source == "Recent Items" and not any(item.get("review_recent") for item in wafers):
                continue
            if query and query not in lot_id.lower():
                continue
            lots.append((lot_id, wafers))
        self._lots = lots
        self.lot_table.setRowCount(0)
        for index, (lot_id, wafers) in enumerate(lots, start=1):
            row = self.lot_table.rowCount()
            self.lot_table.insertRow(row)
            modified = max((str(item.get("created") or item.get("completed") or "") for item in wafers), default="")
            status = "Pass" if any(str(item.get("status")) in {"Pass", "Complete"} for item in wafers) else str(wafers[0].get("status") or "")
            values = [str(index), lot_id, modified, status]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3 and status == "Pass":
                    item.setForeground(Qt.darkGreen)
                self.lot_table.setItem(row, column, item)
        self.lot_summary.setText(f"{len(lots)} Items")
        if lots:
            self.lot_table.selectRow(0)
        else:
            self._fill_wafers(None)

    def _lot_changed(self, row, _column, _previous_row, _previous_column):
        lot = self._lots[row] if 0 <= row < len(self._lots) else None
        self._fill_wafers(lot)

    def _fill_wafers(self, lot):
        wafers = lot[1] if lot else []
        self.lot_name.setText(lot[0] if lot else "")
        self.wafer_table.setRowCount(0)
        for wafer in wafers:
            row = self.wafer_table.rowCount()
            self.wafer_table.insertRow(row)
            status = "Pass" if str(wafer.get("status")) in {"Pass", "Complete"} else str(wafer.get("status") or "")
            values = [
                str(wafer.get("slot") or ""),
                str(wafer.get("repeat") or wafer.get("repeat_count") or ""),
                str(wafer.get("wafer_id") or ""),
                status,
                str(wafer.get("defect_count") or 0),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3 and status == "Pass":
                    item.setForeground(Qt.darkGreen)
                self.wafer_table.setItem(row, column, item)
        if wafers:
            self.wafer_table.selectRow(0)
        orientation = ""
        tests = ""
        if wafers:
            orientation = str(wafers[0].get("wafer_orientation") or wafers[0].get("orientation") or "")
            selected = wafers[0].get("selected_tests") or []
            tests = str(len(selected)) if isinstance(selected, list) else ""
        detail = f"{len(wafers)} Items"
        if orientation:
            detail += f"   Wafer Orientation: {orientation}"
        if tests:
            detail += f"   Tests: {tests}"
        self.wafer_summary.setText(detail)
        self.path_label.setText(f"Path  {self._current_path()}")
        self._refresh_side()

    def _refresh_side(self, *_args):
        wafer = self._current_wafer() or {}
        self.port_label.setText(f"Port  {wafer.get('port') or '-'}")
        self.slot_label.setText(f"Slot  {wafer.get('slot') or '-'}")
        state = wafer.get("state") or ("Loaded" if wafer else "-")
        self.state_label.setText(f"State  {state}")
        self.alignment_label.setText(f"Alignment  {wafer.get('alignment') or ('Aligned' if wafer else '-')}")
        self.angle_label.setText(f"Align. Angle  {wafer.get('align_angle') or wafer.get('wafer_orientation') or '-'}")
        self.diameter_label.setText(f"Diameter  {wafer.get('diameter') or ('300 mm' if wafer else '-')}")
        self.type_label.setText(f"Type  {wafer.get('wafer_type') or ('Patterned' if wafer else '-')}")
        self.path_label.setText(f"Path  {self._current_path()}")

    def _show_info(self):
        lot = self._current_lot()
        if lot is None:
            return
        wafers = lot[1]
        QMessageBox.information(
            self,
            "Lot Information",
            f"Lot: {lot[0]}\nWafers: {len(wafers)}\n"
            f"Path: {self._current_path()}\n"
            "Selecting this lot result uses the existing file. "
            "The next inspection overwrites that file.",
        )

    def _delete_lot(self):
        lot = self._current_lot()
        if lot is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete",
            f"Remove {lot[0]} from this list?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.results = [item for item in self.results if str(item.get("lot_id") or "").strip() != lot[0]]
        self._reload()

    def _accept_review(self):
        name = self.lot_name.text().strip()
        if not name:
            return
        self.selected_lot_id = name
        self.selected_wafer_id = ""
        self.use_wafer = False
        self.accept()

    def _accept_use_wafer(self):
        name = self.lot_name.text().strip()
        if not name:
            return
        wafer = self._current_wafer() or {}
        self.selected_lot_id = name
        self.selected_wafer_id = str(wafer.get("wafer_id") or "")
        self.use_wafer = True
        self.accept()


class RunOneWaferDialog(QDialog):
    def __init__(self, recipe, previous=None, results=None, parent=None, *, loaded_wafer_id=""):
        super().__init__(parent)
        self.recipe = recipe
        self.state = default_run_setup(recipe)
        if isinstance(previous, dict):
            self.state.update(deepcopy(previous))
        self.loaded_wafer_id = str(loaded_wafer_id or "")
        self.state["lot_id"] = ""
        self.state["wafer_id"] = self.loaded_wafer_id
        self.results = list(results or [])
        self._browsed_lot_id = ""
        self._results_path = ""
        self.result_setup = None
        self.test_checks = {}
        self.setWindowTitle("Run One Wafer Lot Plan")
        self.setMinimumSize(540, 560)
        self.resize(580, 600)
        self.setStyleSheet(
            "QDialog { background: #e6e2d4; }"
            "QLabel, QCheckBox, QRadioButton { background: transparent; color: #1c1c1c; }"
            "QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled { color: #9a9a9a; }"
            "QLineEdit, QSpinBox { background: #ffffff; border: 1px solid #7d7d7d; min-height: 20px; }"
            "QListWidget { background: #ffffff; border: 1px solid #8d8d8d; }"
            "QPushButton { background: #f7f4ee; border: 1px solid #8d8a82; min-height: 26px;"
            " padding: 2px 12px; }"
            "QPushButton:default { border: 1px solid #3d74b8; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        identity = QGridLayout()
        identity.setHorizontalSpacing(8)
        identity.setVerticalSpacing(8)
        self.lot_id = QLineEdit(self.state.get("lot_id", ""))
        self.wafer_id = QLineEdit(self.state.get("wafer_id", ""))
        identity.addWidget(QLabel("Lot Id"), 0, 0)
        identity.addWidget(self.lot_id, 0, 1)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse_result)
        identity.addWidget(browse, 0, 2)
        identity.addWidget(QLabel("Wafer Id"), 1, 0)
        identity.addWidget(self.wafer_id, 1, 1)
        identity.setColumnStretch(1, 1)
        root.addLayout(identity)

        body = QHBoxLayout()
        body.setSpacing(18)
        tests_column = QVBoxLayout()
        tests_column.setSpacing(6)
        tests_column.addWidget(QLabel("Tests to Run"))
        self.test_list = QListWidget()
        self.test_list.setMinimumHeight(250)
        self.test_list.setFocusPolicy(Qt.NoFocus)
        selected = set(self.state.get("selected_tests", []))
        plan_permissions = lot_plan_runtime_permissions(recipe.get("lot_plan"), runtime_mode=True)
        for index, test in enumerate(recipe.get("tests", [])):
            if test.get("mode") == "No Test":
                continue
            name = test.get("name", f"Test {index + 1}")
            check = QCheckBox(_run_test_label(test, index))
            check.setChecked(name in selected)
            check.setEnabled(plan_permissions["assignments"])
            self.test_checks[name] = check
            check.toggled.connect(self._refresh_transfer_availability)
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 24))
            item.setFlags(Qt.NoItemFlags)
            self.test_list.addItem(item)
            self.test_list.setItemWidget(item, check)
        tests_column.addWidget(self.test_list, 1)
        selectors = QHBoxLayout()
        select_all = QPushButton("All")
        select_all.setFixedWidth(72)
        select_all.clicked.connect(lambda: self._set_tests_checked(True))
        select_none = QPushButton("None")
        select_none.setFixedWidth(72)
        select_none.clicked.connect(lambda: self._set_tests_checked(False))
        selectors.addWidget(select_all)
        selectors.addWidget(select_none)
        selectors.addStretch(1)
        tests_column.addLayout(selectors)
        body.addLayout(tests_column, 1)

        options = QVBoxLayout()
        options.setSpacing(6)
        self.repeat_test = QCheckBox("Repeat Runs")
        self.repeat_test.setChecked(bool(self.state.get("repeat_test")))
        self.repeat_test.setEnabled(plan_permissions["settings"])
        self._repeat_count_allowed = bool(
            plan_permissions["settings"] or plan_permissions["repeat_count"]
        )
        repeat_row = QHBoxLayout()
        repeat_row.setContentsMargins(18, 0, 0, 0)
        self.repeat_count_label = QLabel("Repeat Count")
        self.repeat_count = QSpinBox()
        self.repeat_count.setRange(1, 999)
        self.repeat_count.setFixedWidth(64)
        self.repeat_count.setValue(max(1, int(self.state.get("repeat_count", 1))))
        self.repeat_test.toggled.connect(self._sync_repeat_count)
        repeat_row.addWidget(self.repeat_count_label)
        repeat_row.addWidget(self.repeat_count)
        repeat_row.addStretch(1)
        self.repeat_wafer_note = QLabel(self._repeat_wafer_note_text())
        self.repeat_wafer_note.setWordWrap(True)
        self.repeat_wafer_note.setVisible(self.repeat_test.isChecked())
        self.auto_transfer = QCheckBox("Auto Transfer")
        self.auto_transfer.setChecked(bool(self.state.get("auto_transfer")))
        self.transfer_host = QLineEdit(self.state.get("transfer_host", ""), self)
        self.transfer_host.hide()
        self.transfer_host.setEnabled(self.auto_transfer.isChecked())
        self.auto_transfer.toggled.connect(self.transfer_host.setEnabled)
        self.transfer_patches = QCheckBox("Transfer Patches")
        self.transfer_patches.setChecked(bool(self.state.get("transfer_patches")))
        self.transfer_hi_res = QCheckBox("Transfer Hi-Res Images")
        self.transfer_hi_res.setChecked(bool(self.state.get("transfer_hi_res")))
        self.instant_review = QCheckBox("Instant Review")
        self.instant_review.setChecked(bool(self.state.get("instant_review", True)))
        self.collect_sensitivity = QCheckBox("Collect Sensitivity Data")
        recipe_collects = any(
            int((((test.get("sensitivity") or {}).get("runtime_alignment") or {}).get("collect_vo_sensitive_data") or 0)) == 1
            for test in recipe.get("tests", [])
            if isinstance(test, dict)
        )
        collect_default = bool(self.state.get("collect_sensitivity_data")) or (
            recipe_collects and not isinstance(previous, dict)
        )
        self.collect_sensitivity.setChecked(collect_default or bool(self.state.get("osts_data")))
        self.sensitivity_tuner_data = QRadioButton("Sensitivity Tuner Data")
        self.osts_data = QRadioButton("OSTS Data")
        if self.state.get("osts_data"):
            self.osts_data.setChecked(True)
        elif self.collect_sensitivity.isChecked():
            self.sensitivity_tuner_data.setChecked(True)
        self.sensitivity_tuner_data.setEnabled(self.collect_sensitivity.isChecked())
        self.osts_data.setEnabled(self.collect_sensitivity.isChecked())
        self.collect_sensitivity.toggled.connect(self._set_sensitivity_mode)
        self.backup = QCheckBox("Backup Lot Result", self)
        self.backup.setChecked(bool(self.state.get("backup_lot_result")))
        self.backup.setEnabled(plan_permissions["settings"])
        self.backup.hide()
        options.addWidget(self.repeat_test)
        options.addLayout(repeat_row)
        options.addWidget(self.repeat_wafer_note)
        options.addSpacing(8)
        options.addLayout(self._ruled_heading(self.collect_sensitivity))
        radios = QVBoxLayout()
        radios.setContentsMargins(18, 0, 0, 0)
        radios.setSpacing(2)
        radios.addWidget(self.sensitivity_tuner_data)
        self.np_hot_scan = QCheckBox("NP Setup Scan (Hot Scan)")
        self.np_hot_scan.setToolTip("Collect weak NP signals at 0.1 × local noise for tuning. The recipe is unchanged.")
        self.np_tests = {test.get("name", "Test 1") for test in recipe.get("tests", [])
                         if (test.get("nano_point_templates") or {}).get("poi_search_complete")}
        if self.np_tests:
            radios.addWidget(self.np_hot_scan)
            self.sensitivity_tuner_data.toggled.connect(self._refresh_transfer_availability)
            if (recipe.get("xp_offline") or {}).get("mode") == "Hot Scan":
                self.collect_sensitivity.setChecked(True)
                self.np_hot_scan.setChecked(True)
        else:
            self.np_hot_scan.hide()
        radios.addWidget(self.osts_data)
        options.addLayout(radios)
        options.addSpacing(16)
        options.addLayout(self._ruled_heading(QLabel("Options")))
        options.addWidget(self.auto_transfer)
        options.addWidget(self.transfer_patches)
        options.addWidget(self.transfer_hi_res)
        options.addWidget(self.instant_review)
        self.transfer_requirements = QLabel()
        self.transfer_requirements.setWordWrap(True)
        self.transfer_requirements.setStyleSheet("color: #555149;")
        options.addWidget(self.transfer_requirements)
        options.addStretch(1)
        body.addLayout(options, 1)
        root.addLayout(body, 1)
        self._sync_repeat_count()
        self._refresh_transfer_availability()

        self.validation = QLabel()
        self.validation.setStyleSheet("color: #a41515; font-weight: bold;")
        root.addWidget(self.validation)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.setSpacing(8)
        buttons.addStretch(1)
        run = QPushButton("Run One Wafer")
        run.setDefault(True)
        run.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(run)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        root.addLayout(buttons)
        self.lot_id.setFocus()

    def sizeHint(self):
        return QSize(580, 600)

    def _ruled_heading(self, title):
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(title)
        rule = QFrame()
        rule.setFrameShape(QFrame.HLine)
        rule.setFrameShadow(QFrame.Plain)
        rule.setStyleSheet("color: #b0b0b0;")
        row.addWidget(rule, 1)
        return row

    def _set_tests_checked(self, checked):
        for check in self.test_checks.values():
            if check.isEnabled():
                check.setChecked(bool(checked))

    def _repeat_wafer_note_text(self):
        if wafer_id_same_for_repeats(
            self.recipe.get("_inspection_config"),
            self.recipe.get("_config_path"),
        ):
            return "Wafer ID stays the same for each repeat."
        return "The repeat number is appended to the Wafer ID."

    def _sync_repeat_count(self, *_args):
        enabled = self.repeat_test.isChecked() and self._repeat_count_allowed
        self.repeat_count.setEnabled(enabled)
        self.repeat_count_label.setEnabled(enabled)
        if hasattr(self, "repeat_wafer_note"):
            self.repeat_wafer_note.setVisible(self.repeat_test.isChecked())

    def _set_sensitivity_mode(self, checked):
        self.sensitivity_tuner_data.setEnabled(bool(checked))
        self.osts_data.setEnabled(bool(checked))
        if checked and not self.osts_data.isChecked():
            self.sensitivity_tuner_data.setChecked(True)
        if not checked:
            self.osts_data.setChecked(False)
            self.sensitivity_tuner_data.setChecked(False)

    def _refresh_transfer_availability(self, *_args):
        selected = [name for name, check in self.test_checks.items() if check.isChecked()]
        if hasattr(self, "np_hot_scan"):
            self.np_hot_scan.setEnabled(bool(self.np_tests.intersection(selected))
                                        and self.collect_sensitivity.isChecked()
                                        and self.sensitivity_tuner_data.isChecked())
        patch_errors = transfer_prerequisite_errors(
            {"transfer_patches": True}, self.recipe, selected
        )
        hi_res_errors = transfer_prerequisite_errors(
            {"transfer_hi_res": True}, self.recipe, selected
        )
        self.transfer_patches.setEnabled(not patch_errors)
        self.transfer_hi_res.setEnabled(not hi_res_errors)
        self.transfer_patches.setToolTip("\n".join(patch_errors))
        self.transfer_hi_res.setToolTip("\n".join(hi_res_errors))
        if patch_errors:
            self.transfer_patches.setChecked(False)
        if hi_res_errors:
            self.transfer_hi_res.setChecked(False)
        messages = []
        if patch_errors:
            messages.append("Patch transfer unavailable: " + "; ".join(patch_errors))
        if hi_res_errors:
            messages.append("Hi-res transfer unavailable: " + "; ".join(hi_res_errors))
        self.transfer_requirements.setText("\n".join(messages))
        self.transfer_requirements.setVisible(bool(messages))

    def _browse_result(self):
        dialog = RunLotResultsDialog(self.results, self)
        if _exec(dialog) != QDialog.Accepted:
            return
        self._browsed_lot_id = dialog.selected_lot_id
        self._results_path = dialog._current_path()
        self.lot_id.setText(dialog.selected_lot_id)
        if dialog.use_wafer:
            self.wafer_id.setText(dialog.selected_wafer_id)

    def _collect(self):
        return {
            "lot_id": self.lot_id.text().strip(),
            "wafer_id": self.wafer_id.text().strip() or self.loaded_wafer_id,
            "loaded_on_chuck": bool(self.loaded_wafer_id),
            "selected_tests": [name for name, check in self.test_checks.items() if check.isChecked()],
            "repeat_test": self.repeat_test.isChecked(),
            "repeat_count": self.repeat_count.value() if self.repeat_test.isChecked() else 1,
            "auto_transfer": self.auto_transfer.isChecked(),
            "transfer_host": self.transfer_host.text().strip(),
            "transfer_patches": self.transfer_patches.isChecked(),
            "transfer_hi_res": self.transfer_hi_res.isChecked(),
            "instant_review": self.instant_review.isChecked(),
            "results_path": self._results_path or (
                f"{RESULTS300_ROOT}\\{self.lot_id.text().strip()}" if self.lot_id.text().strip() else ""
            ),
            "collect_sensitivity_data": self.collect_sensitivity.isChecked(),
            "np_hot_scan": self.np_hot_scan.isEnabled() and self.np_hot_scan.isChecked(),
            "osts_data": self.collect_sensitivity.isChecked() and self.osts_data.isChecked(),
            "backup_lot_result": self.backup.isChecked(),
        }

    def _finish(self):
        state = self._collect()
        errors = validate_run_setup(state, self.recipe)
        if errors:
            self.validation.setText("; ".join(errors))
            return
        existing_ids = matching_result_ids(self.results, state["lot_id"])
        if existing_ids and state["lot_id"] != self._browsed_lot_id:
            answer = QMessageBox.question(
                self,
                "Overwrite Lot Results File",
                "A lot results file with this Lot ID already exists. Overwrite the existing results?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        state["overwrite_result_ids"] = existing_ids
        self.result_setup = state
        self.accept()


class PrintOnRunDialog(QDialog):
    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        current = settings if isinstance(settings, dict) else {}
        self.result_settings = None
        self.setWindowTitle("Print on Run")
        grid = QGridLayout(self)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        self.wafer_map = QCheckBox("Print wafer map after each test")
        self.wafer_map.setChecked(bool(current.get("wafer_map_after_each_test", False)))
        self.run_log = QCheckBox("Print log file after the whole run")
        self.run_log.setChecked(bool(current.get("run_log_after_run", False)))
        self.ok = QPushButton("OK")
        self.ok.setFixedWidth(75)
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._finish)
        self.cancel = QPushButton("Cancel")
        self.cancel.setFixedWidth(75)
        self.cancel.clicked.connect(self.reject)
        grid.addWidget(self.wafer_map, 0, 0)
        grid.addWidget(self.ok, 0, 1)
        grid.addWidget(self.run_log, 1, 0)
        grid.addWidget(self.cancel, 1, 1)
        grid.setColumnStretch(0, 1)

    def _finish(self):
        self.result_settings = {
            "wafer_map_after_each_test": self.wafer_map.isChecked(),
            "run_log_after_run": self.run_log.isChecked(),
        }
        self.accept()


def _abort_run_icon():
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#e10600"))
    painter.drawEllipse(1, 1, 30, 30)
    painter.setPen(QPen(QColor("white"), 4))
    painter.drawLine(9, 9, 23, 23)
    painter.drawLine(23, 9, 9, 23)
    painter.end()
    return pixmap


class AbortRunDialog(QDialog):
    OPTIONS = [
        "Abort entire run",
        "Abort this Wafer/Repeat and continue with next Wafer/Repeat",
        "Abort this Inspection and continue with next Inspection",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.selection = ""
        self.abort_hi_res = True
        self.complete_all_tests = False
        self.abort_hrdc = False
        self.setWindowTitle("Abort Run")
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        body = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(_abort_run_icon())
        icon.setFixedSize(36, 36)
        icon.setAlignment(Qt.AlignTop)
        body.addWidget(icon, 0, Qt.AlignTop)
        options = QGroupBox("Abort Options")
        options.setStyleSheet("QGroupBox { color: #1a4f9c; font-weight: bold; }")
        form = QVBoxLayout(options)
        self.radios = []
        for index, text in enumerate(self.OPTIONS):
            radio = QRadioButton(text)
            radio.setChecked(index == 0)
            radio.setStyleSheet("font-weight: normal; color: black;")
            radio.toggled.connect(lambda checked, current=radio: self._exclusive(current, checked))
            self.radios.append(radio)
            form.addWidget(radio)
        checks = QHBoxLayout()
        self.hi_res = QCheckBox("Abort Hi-Res image grab")
        self.hi_res.setChecked(True)
        self.hi_res.setStyleSheet("font-weight: normal; color: black;")
        self.complete_tests = QCheckBox("Complete all tests for wafer/repeat")
        self.complete_tests.setStyleSheet("font-weight: normal; color: black;")
        checks.addWidget(self.hi_res)
        checks.addWidget(self.complete_tests)
        checks.addStretch(1)
        form.addLayout(checks)
        self.hrdc = QCheckBox("Abort HRDC")
        self.hrdc.setStyleSheet("font-weight: normal; color: black;")
        form.addWidget(self.hrdc)
        body.addWidget(options, 1)
        root.addLayout(body)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(75)
        ok.setDefault(True)
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(75)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        root.addLayout(buttons)

    def _exclusive(self, current, checked):
        if checked:
            for radio in self.radios:
                if radio is not current:
                    radio.setChecked(False)

    def _finish(self):
        self.selection = next((radio.text() for radio in self.radios if radio.isChecked()), self.OPTIONS[0])
        self.abort_hi_res = self.hi_res.isChecked()
        self.complete_all_tests = self.complete_tests.isChecked()
        self.abort_hrdc = self.hrdc.isChecked()
        self.accept()


class AlignmentFailedDialog(QDialog):
    """Prompt shown when automatic alignment or registration fails during a run."""

    def __init__(self, parent=None, *, kind="alignment", seconds=None, temporary=False):
        super().__init__(parent)
        self.temporary = bool(temporary)
        self.kind = "registration" if kind == "registration" else "alignment"
        self.choice = ""
        if seconds is None:
            seconds = 20 if self.temporary else 25
        self.remaining = max(1, int(seconds))
        self._timer_stopped = False
        self.setWindowTitle("Alignment Failed" if self.temporary or self.kind != "registration" else "Registration Failed")
        self.setMinimumWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(12)
        if self.temporary:
            message = QLabel(
                "Alignment failed with registration error.\n"
                "Would you like to perform Temporary Manual Alignment and reuse\n"
                "the alignment results to align the next wafer in the lot?"
            )
        else:
            action = "Manual Registration" if self.kind == "registration" else "Manual Alignment"
            failed = "Registration failed." if self.kind == "registration" else "Alignment failed."
            message = QLabel(
                f"{failed}\n"
                f"Would you like to perform {action}?\n"
                "No will unload the wafer and continue with next wafer."
            )
        message.setWordWrap(True)
        root.addWidget(message)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        yes = QPushButton("Yes")
        yes.setFixedWidth(80)
        yes.setDefault(True)
        yes.clicked.connect(self._yes)
        no = QPushButton("No")
        no.setFixedWidth(80)
        no.clicked.connect(self._no)
        buttons.addWidget(yes)
        buttons.addWidget(no)
        buttons.addStretch(1)
        root.addLayout(buttons)
        bar = QFrame()
        bar.setFrameShape(QFrame.StyledPanel)
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 6, 8, 6)
        self.countdown = QLabel()
        bar_layout.addWidget(self.countdown, 1)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setFixedWidth(64)
        self.stop_button.clicked.connect(self._stop)
        bar_layout.addWidget(self.stop_button)
        root.addWidget(bar)
        self._refresh_countdown()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._timer_stopped and self.choice == "" and not self.timer.isActive():
            self.timer.start(1000)

    def _refresh_countdown(self):
        self.countdown.setText(
            f"The system will automatically unload the wafer in {self.remaining} seconds."
        )

    def _tick(self):
        if self._timer_stopped or self.choice:
            return
        self.remaining -= 1
        if self.remaining <= 0:
            self.timer.stop()
            self.choice = "timeout"
            self.accept()
            return
        self._refresh_countdown()

    def _stop(self):
        self._timer_stopped = True
        self.timer.stop()
        self.stop_button.setEnabled(False)
        self.countdown.setText("Automatic unload is stopped.")

    def _yes(self):
        self.timer.stop()
        self.choice = "yes"
        self.accept()

    def _no(self):
        self.timer.stop()
        self.choice = "no"
        self.accept()


class RunStatusDialog(QDialog):
    def __init__(self, recipe, setup, *, snapshot_callback=None, print_settings=None, parent=None, auto_start=True):
        super().__init__(parent)
        self.recipe = recipe
        self.setup = deepcopy(setup)
        self.snapshot_callback = snapshot_callback
        self.print_settings = dict(print_settings or {})
        self.print_jobs = []
        self.print_notices = []
        self._printed_tests = set()
        self.blank_wafer = (recipe.get("wafer_properties") or {}).get("type") == "Blank"
        self._run_log_printed = False
        self.results = []
        self.progress_value = 0
        self.paused = False
        self.pending_pause = False
        self.pending_abort = ""
        self.pending_complete_tests = False
        self.snapshot_open = False
        self.pending_next_repeat = False
        self.auto_start = auto_start
        self._repeat_started = time.monotonic()
        self.failure_checked = False
        self.finished = False
        self.current_repeat = 1
        self.total_repeats = setup.get("repeat_count", 1) if setup.get("repeat_test") else 1
        abort_settings = inspection_abort_settings(
            recipe.get("_inspection_config"),
            recipe.get("_config_path"),
        )
        self.defect_limit = effective_wafer_defect_limit(
            recipe,
            abort_settings["wafer_max_defect_count"],
        )
        self.swath_limit = (
            abort_settings["die_swath_defect_count_limit"]
            if abort_settings["die_swath_limit_enabled"]
            else None
        )
        self.swath_time_limit = (
            abort_settings["die_swath_time_limit"]
            if abort_settings["die_swath_limit_enabled"]
            else None
        )
        self.setWindowTitle("Run Status")
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.resize(780, 610)
        self.setMinimumSize(700, 560)
        root = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setStyleSheet("font-size: 14px; font-weight: bold;")
        root.addWidget(self.heading)
        details = QGridLayout()
        details.addWidget(QLabel("Lot ID"), 0, 0)
        details.addWidget(QLabel(setup.get("lot_id", "")), 0, 1)
        details.addWidget(QLabel("Wafer ID"), 1, 0)
        details.addWidget(QLabel(setup.get("wafer_id", "") or "Auto"), 1, 1)
        details.addWidget(QLabel("Inspection"), 2, 0)
        details.addWidget(QLabel(recipe.get("inspection", "")), 2, 1)
        root.addLayout(details)
        root.addWidget(QLabel("Test Information"))
        self.test_information = QTableWidget(0, 3)
        self.test_information.setHorizontalHeaderLabels(
            ["Test", "Classifier", "Feature Vector"]
        )
        self.test_information.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.test_information.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.test_information.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.test_information.verticalHeader().setVisible(False)
        selected_tests = set(setup.get("selected_tests") or [])
        for index, test in enumerate(recipe.get("tests", []), 1):
            name = test.get("name", f"Test {index}")
            if test.get("mode") == "No Test" or (selected_tests and name not in selected_tests):
                continue
            chain = (test.get("nef") or {}).get("classifiers") or []
            ido_active = bool(
                test.get("run_ido")
                or (test.get("run_nef") and any(item.get("type") == "iDO" for item in chain))
            )
            row = self.test_information.rowCount()
            self.test_information.insertRow(row)
            self.test_information.setItem(row, 0, QTableWidgetItem(name))
            self.test_information.setItem(
                row, 1, QTableWidgetItem("iDO Active" if ido_active else "None")
            )
            self.test_information.setItem(
                row,
                2,
                QTableWidgetItem(
                    test.get("feature_vector_version", "3.0A")
                    if test.get("save_feature_vectors")
                    else "Not Saved"
                ),
            )
        self.test_information.resizeRowsToContents()
        table_height = self.test_information.horizontalHeader().height() + 8
        table_height += sum(
            self.test_information.rowHeight(row)
            for row in range(self.test_information.rowCount())
        )
        self.test_information.setFixedHeight(min(250, max(96, table_height)))
        root.addWidget(self.test_information)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        root.addWidget(self.progress)
        self.message = QLabel("Preparing wafer..." if self.blank_wafer else "Preparing wafer and alignment...")
        root.addWidget(self.message)
        self.defects = QLabel("Defects detected: 0")
        root.addWidget(self.defects)
        self.log = QTableWidget(0, 2)
        self.log.setHorizontalHeaderLabels(["Progress", "Run Event"])
        self.log.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.log.verticalHeader().setVisible(False)
        root.addWidget(self.log, 1)
        buttons = QHBoxLayout()
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self._toggle_pause)
        self.snapshot_button = QPushButton("Snapshot Review")
        self.snapshot_button.clicked.connect(self._snapshot)
        self.abort_button = QPushButton("Cancel...")
        self.abort_button.clicked.connect(self._abort)
        self.finish_button = QPushButton("Finish")
        self.finish_button.setEnabled(False)
        self.finish_button.clicked.connect(self.accept)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.snapshot_button)
        self.has_np = any((test.get("nano_point_templates") or {}).get("poi_search_complete")
                          and test.get("name") in self._inspection_test_names() for test in recipe.get("tests", []))
        if self.has_np:
            self.np_counts = QPushButton("NP Counts")
            self.np_counts.setToolTip("Show current detections by test and NP Image Template")
            self.np_menu = QMenu(self.np_counts)
            self.np_menu.aboutToShow.connect(self._show_np_counts)
            self.np_counts.setMenu(self.np_menu)
            buttons.addWidget(self.np_counts)
        buttons.addStretch(1)
        buttons.addWidget(self.abort_button)
        buttons.addWidget(self.finish_button)
        root.addLayout(buttons)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._advance)
        self._refresh_heading()
        self._append_log("Run initialized")
        if auto_start:
            self.timer.start(90)

    def _refresh_heading(self):
        self.heading.setText(f"Inspecting wafer - repeat {self.current_repeat} of {self.total_repeats}")

    def _append_log(self, message):
        row = self.log.rowCount()
        self.log.insertRow(row)
        self.log.setItem(row, 0, QTableWidgetItem(f"{self.progress_value}%"))
        self.log.setItem(row, 1, QTableWidgetItem(message))
        self.log.scrollToBottom()

    def _inspection_test_names(self):
        names = []
        for row in range(self.test_information.rowCount()):
            item = self.test_information.item(row, 0)
            if item and item.text():
                names.append(item.text())
        if names:
            return names
        return [name for name in (self.setup.get("selected_tests") or []) if name]

    def _printed_test_names(self):
        return [
            name for name in self._inspection_test_names()
            if (self.current_repeat, name) in self._printed_tests
        ]

    def _print_completed_tests(self):
        """Print the wafer map as each test finishes. Notices must not stop the next job."""
        if self.finished or not self.print_settings.get("wafer_map_after_each_test"):
            return
        names = self._inspection_test_names()
        if not names or self.progress_value < 16:
            return
        for index, name in enumerate(names):
            key = (self.current_repeat, name)
            if key in self._printed_tests:
                continue
            threshold = 16 + int(84 * (index + 1) / len(names))
            if self.progress_value < threshold:
                continue
            self._printed_tests.add(key)
            self._submit_print_job(
                "wafer_map",
                f"Wafer map after {name}",
                [
                    f"Lot: {self.setup.get('lot_id', '')}",
                    f"Wafer: {self.setup.get('wafer_id', '')}",
                    f"Repeat: {self.current_repeat}",
                    f"Test: {name}",
                    "Wafer map",
                ],
            )

    def _print_run_log(self):
        if self._run_log_printed:
            return
        self._run_log_printed = True
        lines = []
        for row in range(self.log.rowCount()):
            progress = self.log.item(row, 0)
            event = self.log.item(row, 1)
            lines.append(
                f"{progress.text() if progress else ''}  {event.text() if event else ''}"
            )
        self._submit_print_job("run_log", "Run log", lines)

    def _submit_print_job(self, kind, title, lines):
        job = {"kind": kind, "title": title, "lines": list(lines)}
        try:
            job["path"] = self._send_to_printer(title, lines)
        except Exception as exc:
            job["error"] = str(exc)
            self.print_jobs.append(job)
            self._append_log(f"Print on Run: {title} could not be sent")
            self._show_print_notice(title)
            return
        self.print_jobs.append(job)
        self._append_log(f"Print on Run: {title} printed")
        self._show_print_notice(title)

    def _send_to_printer(self, title, lines):
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(title)
        path = None
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not self._default_printer_name():
            folder = Path(tempfile.gettempdir()) / "Puma9980UI" / "PrintOnRun"
            folder.mkdir(parents=True, exist_ok=True)
            safe = "".join(character if character.isalnum() or character in "-_" else "_" for character in title)
            path = folder / f"{safe[:40]}-{len(self.print_jobs) + 1}.pdf"
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(str(path))
        else:
            printer.setPrinterName(self._default_printer_name())
        painter = QPainter(printer)
        try:
            if not painter.isActive():
                return str(path) if path else ""
            y = 100
            for line in [title, *lines]:
                painter.drawText(80, y, str(line))
                y += 48
        finally:
            if painter.isActive():
                painter.end()
        return str(path) if path else ""

    def _default_printer_name(self):
        try:
            from PySide6.QtPrintSupport import QPrinterInfo
        except ImportError:
            from PyQt5.QtPrintSupport import QPrinterInfo
        info = QPrinterInfo.defaultPrinter()
        if info is not None and not info.isNull() and info.printerName():
            return info.printerName()
        available = QPrinterInfo.availablePrinters()
        if available and available[0].printerName():
            return available[0].printerName()
        return ""

    def _show_print_notice(self, title):
        """Network-printer completion notices stack and stay non-modal so the run keeps printing."""
        notice = QMessageBox(self)
        notice.setIcon(QMessageBox.Information)
        notice.setWindowTitle("Print on Run")
        notice.setText(f"Print job done.\n\n{title}")
        notice.setModal(False)
        notice.setWindowModality(Qt.NonModal)
        notice.show()
        self.print_notices.append(notice)

    def _advance(self):
        if self.paused or self.finished:
            return
        names = self._inspection_test_names()
        step = 4 if self.progress_value < 16 else max(1, 4 // max(1, len(names)))
        self.progress_value = min(100, self.progress_value + step)
        self.progress.setValue(self.progress_value)
        estimated = int((56 + self.current_repeat * 17) * self.progress_value / 100)
        self.defects.setText(f"Defects detected: {estimated}")
        if self.progress_value >= 16 and not self.failure_checked:
            self.failure_checked = True
            if not self.blank_wafer and not self._recover_startup_failure():
                return
        if self.progress_value >= 16 and self.pending_abort:
            if self.pending_complete_tests and self.progress_value < 100:
                self.message.setText("Abort requested; remaining tests for this wafer will finish first.")
            else:
                selection = self.pending_abort
                self.pending_abort = ""
                self.pending_complete_tests = False
                self._apply_abort_selection(selection)
                return
        if self.progress_value >= 16 and self.pending_pause:
            self.pending_pause = False
            self.paused = True
            self.pause_button.setText("Continue")
            self.message.setText("Wafer loaded; run paused by operator." if self.blank_wafer else "Alignment completed; run paused by operator.")
            self._append_log(self.message.text())
            return
        if self.progress_value < 16:
            self.message.setText("Loading wafer..." if self.blank_wafer else "Loading and aligning wafer...")
        elif names and (len(names) > 1 or self.progress_value < 88) and self.progress_value < 100:
            index, _ = scan_progress(self.progress_value, len(names))
            self.message.setText(f"Scan {index+1}/{len(names)} - {names[index]}: collecting defects...")
        else:
            self.message.setText("Applying wafer post processing...")
        if self.progress_value in (16, 40, 64, 88):
            self._append_log(self.message.text())
        self._print_completed_tests()
        if estimated >= self.defect_limit:
            result = generate_inspection_result(self.recipe, self.setup, repeat_index=self.current_repeat)
            self._append_result(apply_high_defect_abort(
                result,
                self.defect_limit,
                swath_limit=self.swath_limit,
                swath_time_limit=self.swath_time_limit,
            ))
            self._append_log(f"High defect count limit reached ({self.defect_limit})")
            self._complete()
            return
        if self.progress_value >= 100:
            result = generate_inspection_result(self.recipe, self.setup, repeat_index=self.current_repeat)
            for test_name in self._printed_test_names():
                result["run_log"].append({
                    "time": result.get("completed", ""),
                    "level": "Info",
                    "message": f"Print on Run: wafer map printed after {test_name}",
                })
            self._append_result(result)
            if self.snapshot_open:
                self.pending_next_repeat = self.current_repeat < self.total_repeats
                self.timer.stop()
                self._notify_lot_finished_during_snapshot()
                if not self.pending_next_repeat:
                    self._complete()
            elif self.current_repeat < self.total_repeats:
                self._start_next_repeat()
            else:
                self._complete()

    def _append_result(self, result):
        update_reported_counts(result)
        for entry in result.get("nanopoint_execution", []):
            for name, count in entry["reported_counts"].items():
                self._append_log(f"{entry['test']} / {name} — NP detected {entry['counts'][name]}, reported {count}")
        started = getattr(self, "_repeat_started", None)
        if started is not None:
            result["duration"] = format_elapsed(time.monotonic() - started)
        captured = self.setup.get("temporary_alignment_captured")
        applied = self.setup.get("temporary_alignment")
        if isinstance(captured, dict) and captured:
            result["temporary_alignment"] = deepcopy(captured)
        elif isinstance(applied, dict) and applied:
            result["temporary_alignment"] = deepcopy(applied)
        self.results.append(result)
        return result

    def _start_next_repeat(self):
        self.pending_next_repeat = False
        self._repeat_started = time.monotonic()
        self.current_repeat += 1
        self.progress_value = 0
        self.progress.setValue(0)
        self._refresh_heading()
        self._append_log("Starting next repeat")
        if self.auto_start and not self.timer.isActive():
            self.timer.start(90)

    def _notify_lot_finished_during_snapshot(self):
        if getattr(self, "_snapshot_lot_notice_shown", False):
            return
        self._snapshot_lot_notice_shown = True
        self.message.setText(
            "The lot has finished. The run cannot proceed to the next lot while Snapshot Review is open."
        )
        self._append_log(self.message.text())
        QMessageBox.information(self, "Snapshot Review", self.message.text())

    def _complete(self):
        self.timer.stop()
        self.finished = True
        if self.snapshot_open:
            self.message.setText(
                "The lot has finished. The run cannot proceed to the next lot while Snapshot Review is open."
            )
        elif self.results and self.results[-1].get("status") == "High Defect Abort":
            self.message.setText("Inspection stopped after reaching the wafer defect limit.")
        elif self.results and self.results[-1].get("status") == "Failed":
            reason = self.results[-1].get("failure_reason") or "Inspection run failed."
            if "run the inspection again" not in reason:
                reason = f"{reason} Correct the problem and run the inspection again."
            self.message.setText(reason)
        elif self.results and self.results[-1].get("status") == "Aborted":
            if "abort" not in self.message.text().lower():
                self.message.setText("Inspection run aborted by operator.")
        else:
            self.message.setText("Inspection run completed successfully.")
        self.defects.setText(f"Defects detected: {sum(item['defect_count'] for item in self.results)}")
        self._append_log("Inspection complete")
        if self.print_settings.get("run_log_after_run") and self.results:
            self.results[-1].setdefault("run_log", []).append({
                "time": self.results[-1].get("completed", ""),
                "level": "Info",
                "message": "Print on Run: run log printed after run completion",
            })
            self._print_run_log()
        self.pause_button.setEnabled(False)
        self.abort_button.setEnabled(False)
        self.snapshot_button.setText("Review Results")
        self.finish_button.setEnabled(True)
        self._allow_close()

    def _allow_close(self):
        self.setWindowFlag(Qt.WindowCloseButtonHint, True)
        if self.isVisible():
            self.show()

    def _toggle_pause(self):
        if self.finished:
            return
        if self.progress_value < 16 and not self.paused:
            self.pending_pause = not self.pending_pause
            self.pause_button.setText("Pause Pending" if self.pending_pause else "Pause")
            self.message.setText(
                "Pause requested; loading will complete first." if self.blank_wafer else "Pause requested; alignment will complete first."
                if self.pending_pause else "Pause request cancelled."
            )
            self._append_log(self.message.text())
            return
        self.paused = not self.paused
        self.pause_button.setText("Continue" if self.paused else "Pause")
        self.message.setText("Run paused by operator." if self.paused else "Run continued.")
        self._append_log(self.message.text())

    def _snapshot(self):
        if not self.snapshot_callback:
            return
        self.snapshot_open = True
        try:
            self.snapshot_callback(
                self._snapshot_result(),
                not self.finished,
                self._snapshot_result,
            )
        finally:
            self.snapshot_open = False
            if self.pending_next_repeat and not self.finished:
                self._start_next_repeat()

    def _show_np_counts(self):
        self.np_menu.clear()
        for entry in self._snapshot_result().get("nanopoint_execution", []):
            self.np_menu.addSection(entry["test"])
            for name, count in entry["counts"].items():
                self.np_menu.addAction(f"{name}    {count}").setEnabled(False)
        if self.np_menu.isEmpty():
            self.np_menu.addAction("No active NP templates").setEnabled(False)

    def _snapshot_result(self):
        if self.finished and self.results:
            snapshot = deepcopy(self.results[-1])
            snapshot["snapshot_complete"] = True
            snapshot["machine_free"] = True
            return snapshot
        snapshot = generate_inspection_result(
            self.recipe,
            self.setup,
            repeat_index=self.current_repeat,
            status="Running",
            progress=self.progress_value if self.has_np else None,
        )
        if not self.has_np:
            keep = max(1, int(len(snapshot["defects"]) * max(self.progress_value, 4) / 100))
            snapshot["defects"] = snapshot["defects"][:keep]
        snapshot["defect_count"] = len(snapshot["defects"])
        update_reported_counts(snapshot)
        snapshot["snapshot_complete"] = False
        # Swathing ends as post-processing begins. The machine can be free
        # before the wafer data is complete.
        snapshot["machine_free"] = self.progress_value >= 88
        return snapshot

    def _abort(self):
        dialog = AbortRunDialog(self)
        if _exec(dialog) != QDialog.Accepted:
            return
        selection = dialog.selection
        self._append_log(selection)
        if getattr(dialog, "abort_hi_res", False):
            self.setup["transfer_hi_res"] = False
            self.setup["abort_hi_res"] = True
            self._append_log("Abort Hi-Res image grab")
        if getattr(dialog, "abort_hrdc", False):
            self.setup["abort_hrdc"] = True
            self._append_log("Abort HRDC")
        if getattr(dialog, "complete_all_tests", False) and self.progress_value < 100:
            self.pending_abort = selection
            self.pending_complete_tests = True
            self.message.setText("Abort requested; remaining tests for this wafer will finish first.")
            self._append_log(self.message.text())
            return
        if self.progress_value < 16:
            self.pending_abort = selection
            self.message.setText("Cancel requested; loading will complete first." if self.blank_wafer else "Cancel requested; alignment will complete first.")
            self._append_log(self.message.text())
            return
        self._apply_abort_selection(selection)

    def _apply_abort_selection(self, selection):
        if selection in ("Abort Entire Run", "Abort entire run"):
            self.timer.stop()
            self._append_result(
                generate_inspection_result(
                    self.recipe,
                    self.setup,
                    repeat_index=self.current_repeat,
                    status="Aborted",
                )
            )
            self.finished = True
            self.message.setText("Inspection run aborted by operator.")
            self.pause_button.setEnabled(False)
            self.snapshot_button.setEnabled(False)
            self.abort_button.setEnabled(False)
            self.finish_button.setEnabled(True)
            self._allow_close()
        elif selection in (
            "Abort Current Wafer/Repeat and Continue",
            "Abort this Wafer/Repeat and continue with next Wafer/Repeat",
        ):
            self._append_result(
                generate_inspection_result(
                    self.recipe,
                    self.setup,
                    repeat_index=self.current_repeat,
                    status="Aborted",
                )
            )
            if self.current_repeat < self.total_repeats:
                self.current_repeat += 1
                self.progress_value = 0
                self.progress.setValue(0)
                self.failure_checked = False
                self._refresh_heading()
                self.message.setText("Current wafer/repeat aborted; continuing with the next wafer/repeat.")
                self._append_log(self.message.text())
            else:
                self._complete()
        elif selection == "Abort Hi-Res Image Grab":
            self.setup["transfer_hi_res"] = False
            self.message.setText("Hi-Res image grab disabled; inspection continues.")
        else:
            self._append_result(
                generate_inspection_result(
                    self.recipe,
                    self.setup,
                    repeat_index=self.current_repeat,
                    status="Aborted",
                )
            )
            self.message.setText("Current inspection aborted; continuing with the next inspection.")
            self._append_log(self.message.text())
            self._complete()

    def _manual_alignment_allowed(self):
        preferences = self.recipe.get("_inspection_config")
        config_path = self.recipe.get("_config_path")
        if preferences or config_path:
            return manual_alignment_enabled(preferences, config_path)
        return bool(
            self.setup.get(
                "manual_alignment_enabled",
                self.recipe.get("manual_alignment_enabled", False),
            )
        )

    def _temporary_alignment_allowed(self):
        preferences = self.recipe.get("_inspection_config")
        config_path = self.recipe.get("_config_path")
        if preferences or config_path:
            return temporary_alignment_enabled(preferences, config_path)
        return bool(self.setup.get("temporary_alignment_enabled", False))

    def _apply_temporary_alignment(self):
        """Reuse a die origin captured earlier in this lot. The recipe is not changed."""
        if not self._temporary_alignment_allowed():
            return False
        stored = current_temporary_alignment(
            self.setup.get("lot_id", ""),
            self.recipe.get("inspection") or self.recipe.get("id") or "",
        )
        if not stored:
            return False
        self.setup["temporary_alignment"] = stored
        self.setup["manual_recovery"] = {
            "kind": "registration",
            "saved_to_recipe": False,
            "temporary_alignment": True,
        }
        self._append_log(
            "Temporary alignment parameters stored for this lot were used. "
            "The recipe alignment image was not changed."
        )
        self.message.setText("Temporary alignment applied; inspection continues.")
        return True

    def _recover_startup_failure(self):
        failure = str(self.setup.get("simulate_failure", "")).strip().lower()
        if failure not in ("alignment", "registration"):
            return True
        if failure == "registration" and self._apply_temporary_alignment():
            return True
        label = "wafer alignment" if failure == "alignment" else "wafer registration"
        if not self._manual_alignment_allowed():
            return self._unload_failed_wafer(
                label,
                not_inspected=True,
                detail="Manual recovery is disabled (DO_MANUAL_ALIGNMENT = 0).",
            )
        if failure == "registration" and self._temporary_alignment_allowed():
            prompt = AlignmentFailedDialog(self, temporary=True)
            if _exec(prompt) != QDialog.Accepted or prompt.choice != "yes":
                return self._unload_failed_wafer(label)
            if not self._begin_temporary_alignment():
                return self._unload_failed_wafer(label)
            self.message.setText("Temporary manual alignment completed; inspection continues.")
            self._append_log(self.message.text())
            return True
        prompt = AlignmentFailedDialog(self, kind=failure)
        if _exec(prompt) != QDialog.Accepted or prompt.choice != "yes":
            return self._unload_failed_wafer(label)
        if not self._begin_manual_recovery(failure):
            return self._unload_failed_wafer(label)
        self.message.setText(f"Manual {label} completed; inspection continues.")
        self._append_log(self.message.text())
        return True

    def _begin_temporary_alignment(self):
        """Registration failure: parameters, then the Alignment screen.

        Cancel stops the process. OK opens Alignment. Results are kept with
        the lot result and reused for the same inspection later in the job.
        The inspection recipe file is not changed.
        """
        optics_defined = any(
            isinstance(test, dict) and test.get("mode") not in (None, "", "No Test")
            for test in self.recipe.get("tests") or []
        )
        parameters = AutoSiteAlignmentParametersDialog(
            self,
            test_optics_defined=optics_defined,
        )
        if _exec(parameters) != QDialog.Accepted:
            self._append_log("Temporary alignment cancelled.")
            return False
        use_primary = bool(parameters.production_optics.isChecked())
        stored_alignment = deepcopy(self.recipe.get("alignment") or {})
        mode = str(stored_alignment.get("mode") or "DF").strip().upper()
        if mode not in {"DF", "BF"}:
            mode = "DF"
        screen = AlignmentMenuDialog(
            self,
            {
                **stored_alignment,
                "mode": mode,
                "_manual_alignment_enabled": True,
                "_alignment_failed": True,
                "_registration_failed": True,
                "_temporary_alignment_enabled": True,
                "pixel_size": parameters.pixel_size.currentText(),
                "alignment_channel": parameters.channel.currentText(),
            },
        )
        screen.setWindowTitle("Alignment")
        _exec(screen)
        recovered = bool((screen.alignment_result or {}).get("aligned"))
        if (self.recipe.get("alignment") or {}) != stored_alignment:
            self.recipe["alignment"] = deepcopy(stored_alignment)
        if not recovered:
            self._append_log("Temporary alignment stopped before the wafer was aligned.")
            return False
        payload = {
            "source": "temporary_manual_alignment",
            "inspection": str(self.recipe.get("inspection") or self.recipe.get("id") or ""),
            "alignment_image_saved": True,
            "pixel_size": parameters.pixel_size.currentText(),
            "channel": parameters.channel.currentText(),
            "optics_to_use": "Primary Production Test" if use_primary else "User defined",
            "primary_production_test": parameters.production_test.currentText() if use_primary else "",
            "keep_old_wafer_center": bool(parameters.keep_center.isChecked()),
            "alignment": recipe_alignment_without_temporary(screen.alignment_result),
        }
        remember_temporary_alignment(payload, self.setup.get("lot_id", ""))
        self.setup["temporary_alignment_captured"] = payload
        self.setup["manual_recovery"] = {
            "kind": "registration",
            "saved_to_recipe": False,
            "temporary_alignment": True,
            "stored_in_lot_result": True,
        }
        self._append_log(
            "Temporary alignment results stored for this inspection. "
            "Subsequent wafers in the job queue use these results."
        )
        return True

    def _begin_manual_recovery(self, failure):
        """Run manual alignment or registration without writing the recipe."""
        stored_alignment = deepcopy(self.recipe.get("alignment") or {})
        self._enable_remote_optics()
        if failure == "alignment":
            if not stored_alignment.get("sites_defined"):
                QMessageBox.warning(
                    self,
                    "Manual Wafer Alignment",
                    "The selected recipe has no stored alignment sites.",
                )
                return False
            mode = str(stored_alignment.get("mode") or "DF").strip().upper()
            if mode not in {"DF", "BF"}:
                mode = "DF"
            dialog = AlignmentMenuDialog(
                self,
                {
                    **stored_alignment,
                    "mode": mode,
                    "_start_manual_alignment": True,
                    "_manual_alignment_enabled": True,
                    "_alignment_failed": True,
                },
            )
            _exec(dialog)
            recovered = bool((dialog.alignment_result or {}).get("aligned"))
        else:
            proceed = QMessageBox.question(
                self,
                "Registration Failed",
                "Registration part of the alignment process failed.\n"
                "Do you want to ignore it by manually selecting the die corner?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if proceed != QMessageBox.Yes:
                QMessageBox.warning(
                    self,
                    "Alignment Failed",
                    "Registration part of the alignment process failed. "
                    "The acquired die corner image did not match the die corner image stored in the recipe.",
                )
                return False
            self._enable_remote_optics()
            dialog = LowMagDieCornerImageDialog("Select Die Origin", self)
            dialog.setWindowTitle("Manual Wafer Registration - Select Die Origin")
            recovered = _exec(dialog) == QDialog.Accepted
            if recovered and self._temporary_alignment_allowed():
                origin = getattr(dialog, "marked_position", None)
                view = getattr(dialog, "image_view", None)
                if origin is None and view is not None:
                    origin = tuple(view.crosshair_position)
                payload = {
                    "source": "manual_registration",
                    "alignment_image_saved": True,
                    "die_origin": (
                        [float(origin[0]), float(origin[1])] if origin is not None else None
                    ),
                }
                remember_temporary_alignment(payload, self.setup.get("lot_id", ""))
                self.setup["temporary_alignment_captured"] = dict(payload)
                self._append_log(
                    "Manual die origin stored temporarily for the remaining wafers in this lot."
                )
        if recovered and (self.recipe.get("alignment") or {}) != stored_alignment:
            self.recipe["alignment"] = deepcopy(stored_alignment)
        if recovered:
            self.setup["manual_recovery"] = {
                "kind": failure,
                "saved_to_recipe": False,
            }
        return bool(recovered)

    def _enable_remote_optics(self):
        parent = self.parent()
        while parent is not None:
            store = getattr(parent, "recipe_store", None)
            communication = {}
            if store is not None:
                communication = (store.get_preferences() or {}).get("communication") or {}
            if communication.get("control_mode") == "Remote" and hasattr(parent, "enable_optics_for_manual_alignment"):
                parent.enable_optics_for_manual_alignment()
                return
            parent = parent.parent() if hasattr(parent, "parent") else None

    def _unload_failed_wafer(self, label, *, not_inspected=False, detail=""):
        result = generate_inspection_result(
            self.recipe,
            self.setup,
            repeat_index=self.current_repeat,
            status="Failed",
        )
        reason = f"Automatic {label} failed. The wafer was unloaded"
        if not_inspected:
            reason += " and not inspected"
        reason += "."
        if detail:
            reason += f" {detail}"
        else:
            reason += " Correct the problem and run the inspection again."
        result["failure_reason"] = reason
        result["run_log"].append({
            "time": result.get("created", ""),
            "level": "Error",
            "message": result["failure_reason"],
        })
        self._append_result(result)
        self._append_log(f"Wafer unloaded after {label} failure. Continuing with the next wafer.")
        if self.current_repeat < self.total_repeats:
            self.current_repeat += 1
            self.progress_value = 0
            self.progress.setValue(0)
            self.failure_checked = False
            self._refresh_heading()
            self.message.setText("Wafer unloaded. Continuing with the next wafer.")
            return False
        self._complete()
        return False

    def _record_startup_failure(self, label, detail=""):
        result = generate_inspection_result(
            self.recipe,
            self.setup,
            repeat_index=self.current_repeat,
            status="Failed",
        )
        result["failure_reason"] = f"Automatic {label} failed"
        if detail:
            result["failure_reason"] += f"; {detail}"
        result["run_log"].append({
            "time": result.get("created", ""),
            "level": "Error",
            "message": result["failure_reason"],
        })
        self._append_result(result)
        self._complete()
        self.message.setText(f"Inspection failed: {label} was not recovered.")
        return False

    def closeEvent(self, event):
        if not self.finished:
            event.ignore()
            return
        self.timer.stop()
        event.accept()


class JobSetupDialog(QDialog):
    """Inspection list cache survives until Reset List or the program exits."""

    _inspection_cache_ids: list = []
    PAGE_TITLES = (
        "Job Setup Wizard - Select Inspection.",
        "Job Setup Wizard - Cassette Data Specification.",
        "Job Setup Wizard - Lot Plan and Wafer ID Specification.",
        "Job Setup Wizard - Lot ID Specification.",
    )

    def __init__(
        self,
        recipes,
        job=None,
        parent=None,
        *,
        view_only=False,
        material_id_system=False,
        wafer_loaded=False,
        check_cassette_map=True,
        wafer_id_system=False,
        wafer_id_read_enable=False,
        job_run_order="BOTTOM_UP",
        present_slots=None,
        loaded_slot=None,
    ):
        super().__init__(parent)
        self.recipes = [recipe for recipe in recipes if recipe.get("status") == "Valid"] or list(recipes)
        self.job = deepcopy(job) if isinstance(job, dict) else None
        self.result_job = None
        self._updating = False
        self._advanced = False
        self.material_id_system = bool(material_id_system)
        self.wafer_loaded = bool(wafer_loaded)
        self.check_cassette_map = bool(check_cassette_map)
        self.wafer_id_system = bool(wafer_id_system)
        self.wafer_id_read_enable = bool(wafer_id_read_enable)
        self.job_run_order = str(job_run_order or "BOTTOM_UP").upper()
        self.present_slots = {int(slot) for slot in (present_slots or [])}
        self.loaded_slot = int(loaded_slot) if loaded_slot else (1 if self.wafer_loaded else None)
        self.skip_cassette = self.wafer_loaded or (not self.check_cassette_map and not self.material_id_system)
        self.read_only = bool(
            view_only
            or (self.job or {}).get("remote")
            or (self.job or {}).get("material_associated")
            or (self.job or {}).get("status") == "Running"
        )
        self._repeat_overridden = False
        self._slot_clipboard = None
        self.lot_option_checks = {}
        self._browsed_lots = set()
        self.setWindowTitle(self.PAGE_TITLES[0])
        self.resize(960, 760)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.addTab(self._inspection_page(), "1. Select Inspection")
        self.tabs.addTab(self._cassette_page(), "2. Cassette Data")
        self.tabs.addTab(self._lot_plan_page(), "3. Lot Plan / Wafer ID")
        self.tabs.addTab(self._lot_id_page(), "4. Lot ID / Settings")
        root.addWidget(self.tabs, 1)
        self.validation = QLabel()
        self.validation.setStyleSheet("color: #a41515; font-weight: bold;")
        root.addWidget(self.validation)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.back_button = QPushButton("< Back")
        self.back_button.clicked.connect(self._back)
        self.next_button = QPushButton("Next >")
        self.next_button.clicked.connect(self._next)
        buttons.addWidget(self.back_button)
        buttons.addWidget(self.next_button)
        self.back_button.setVisible(False)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self._finish)
        self.finish_button.setEnabled(not self.read_only)
        self.finish_button.setVisible(False)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.help_button = QPushButton("Help")
        self.help_button.clicked.connect(self._help)
        for button in (self.finish_button, self.cancel_button, self.help_button):
            button.setFixedWidth(75)
            buttons.addWidget(button)
        root.addLayout(buttons)
        self.tabs.currentChanged.connect(self._navigation_state)
        self._navigation_state(0)
        self._selected_changed()
        if self.read_only:
            for control in (
                self.available_recipe, self.inspection_list, self.primary, self.material,
                self.cassette, self.cassette_mode, self.slot_order, self.slot_order_edit, self.use_map, self.map_table,
                self.repeat_count, self.read_wafer_id, self.plan_table, self.lot_table,
                self.browse_lot_button,
                self.auto_transfer, self.transfer_patches, self.transfer_hi_res, self.instant_review,
                self.inspection_name, self.inspection_table, self.add_button, self.delete_button,
                self.reset_button, self.browse_button, self.all_tests, self.all_slots, self.add_inspection_button,
            ):
                control.setEnabled(False)

    def _inspection_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox("Inspection List")
        group_layout = QVBoxLayout(group)
        group_layout.addWidget(QLabel("Please choose an inspection from the list."))
        self.inspection_table = QTableWidget(10, 3)
        self.inspection_table.setHorizontalHeaderLabels(["Inspection", "Device ID", "Step ID"])
        self.inspection_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.inspection_table.verticalHeader().setVisible(True)
        self.inspection_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.inspection_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.inspection_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.inspection_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.inspection_table.customContextMenuRequested.connect(self._inspection_menu)
        self.inspection_table.itemSelectionChanged.connect(self._inspection_chosen)
        self.inspection_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inspection_table.setStyleSheet(
            "QTableWidget::item:selected { background: #5c5c5c; color: white; }"
        )
        group_layout.addWidget(self.inspection_table, 1)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Inspection Name"))
        self.inspection_name = QLineEdit()
        self.inspection_name.setPlaceholderText("Type a recipe name")
        self.inspection_name.textChanged.connect(self._inspection_name_changed)
        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self._browse_inspection)
        name_row.addWidget(self.inspection_name, 1)
        name_row.addWidget(self.browse_button)
        group_layout.addLayout(name_row)
        self.inspection_matches = QListWidget()
        self.inspection_matches.setMaximumHeight(120)
        self.inspection_matches.hide()
        self.inspection_matches.itemClicked.connect(self._choose_inspection_match)
        group_layout.addWidget(self.inspection_matches)
        self._filling_inspection_name = False
        command_row = QHBoxLayout()
        command_row.addStretch(1)
        self.add_button = QPushButton("Add to List")
        self.delete_button = QPushButton("Delete from List")
        self.reset_button = QPushButton("Reset List")
        self.add_button.clicked.connect(self._add_inspection)
        self.delete_button.clicked.connect(self._delete_inspection)
        self.reset_button.clicked.connect(self._reset_inspections)
        for button in (self.add_button, self.delete_button, self.reset_button):
            command_row.addWidget(button)
        command_row.addStretch(1)
        group_layout.addLayout(command_row)
        layout.addWidget(group, 1)
        self.available_recipe = QComboBox()
        self.available_recipe.addItems([recipe.get("inspection", "New") for recipe in self.recipes])
        self.available_recipe.hide()
        self.primary = QComboBox()
        self.inspection = self.primary
        self.primary.hide()
        self.primary.currentIndexChanged.connect(self._primary_changed)
        self.inspection_list = QListWidget()
        self.inspection_list.hide()
        requested = self._initial_inspection_ids()
        self.inspection_list.itemChanged.connect(self._selected_changed)
        for recipe in self.recipes:
            item = QListWidgetItem(recipe.get("inspection", "New"))
            item.setData(Qt.UserRole, recipe.get("id"))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if recipe.get("id") in requested else Qt.Unchecked)
            self.inspection_list.addItem(item)
        return page

    def _initial_inspection_ids(self):
        if self.job:
            requested = {
                item for item in (
                    self.job.get("inspection_ids") or [self.job.get("recipe_id")]
                )
                if item
            }
            return requested
        known = {recipe.get("id") for recipe in self.recipes}
        cached = [item for item in type(self)._inspection_cache_ids if item in known]
        return set(cached)

    def _cassette_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        top = QHBoxLayout()
        top.addWidget(QLabel("Use Cassette"))
        self.cassette_mode = QComboBox()
        self.cassette_mode.addItems(["Use Material ID", "Port 1", "Port 2"])
        saved_mode = (self.job or {}).get("cassette_mode")
        if saved_mode == "Pod 1":
            saved_mode = "Port 1"
        if saved_mode in ("Use Material ID", "Port 1", "Port 2"):
            self.cassette_mode.setCurrentText(saved_mode)
        elif (self.job or {}).get("material_id") or not self.job or (self.job or {}).get("status") == "Waiting for Material":
            self.cassette_mode.setCurrentText("Use Material ID")
        else:
            self.cassette_mode.setCurrentText((self.job or {}).get("cassette", "Port 1"))
        self.cassette_mode.currentTextChanged.connect(self._cassette_mode_changed)
        self.material = QLineEdit((self.job or {}).get("material_id", ""))
        top.addWidget(self.cassette_mode)
        top.addWidget(QLabel("Material ID"))
        top.addWidget(self.material, 1)
        layout.addLayout(top)
        self.cassette = QComboBox()
        self.cassette.addItems(["Port 1", "Port 2", "Port 3", "Pod 1"])
        saved_cassette = (self.job or {}).get("cassette", "Port 1")
        if saved_cassette in ("Port 1", "Port 2", "Port 3", "Pod 1"):
            self.cassette.setCurrentText(saved_cassette)
        self.slot_order = QComboBox()
        self.slot_order.addItems(["Bottom Up", "Top Down", "Random"])
        saved_order = (self.job or {}).get("slot_order")
        if saved_order:
            self.slot_order.setCurrentText(saved_order)
        else:
            self.slot_order.setCurrentText({"TOP_DOWN": "Top Down", "RANDOM": "Random"}.get(self.job_run_order, "Bottom Up"))
        group = QGroupBox("Cassette Map")
        group_layout = QVBoxLayout(group)
        self.use_map = QCheckBox("Use this Map")
        self.use_map.setChecked(bool((self.job or {}).get("use_expected_map", False)))
        self.use_map.toggled.connect(lambda *_args: self._paint_map_rows())
        self.map_table = QTableWidget(26, 2)
        self.map_table.setHorizontalHeaderLabels(["Slot", "Expected Cassette Map"])
        self.map_table.verticalHeader().setVisible(False)
        self.map_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.map_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.map_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.map_table.cellClicked.connect(self._map_cell_clicked)
        self.map_table.setFixedWidth(280)
        self.map_table.setSpan(0, 0, 1, 2)
        self.map_table.setCellWidget(0, 0, self.use_map)
        self.map_table.setRowHeight(0, 26)
        stored_slots = set((self.job or {}).get("expected_cassette_map") or [])
        self.map_checks = {}
        for row, slot in enumerate(range(25, 0, -1), start=1):
            slot_item = QTableWidgetItem(str(slot))
            slot_item.setFlags(slot_item.flags() & ~Qt.ItemIsEditable)
            slot_item.setTextAlignment(Qt.AlignCenter)
            self.map_table.setItem(row, 0, slot_item)
            check = QCheckBox(self.map_table)
            check.setChecked(slot in stored_slots)
            check.hide()
            self.map_checks[slot] = check
            self.map_table.setItem(row, 1, QTableWidgetItem(""))
        self.map_table.setColumnWidth(0, 48)
        self.map_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        group_layout.addWidget(self.map_table, 0, Qt.AlignHCenter)
        layout.addWidget(group, 1)
        self._cassette_mode_changed(self.cassette_mode.currentText())
        self._paint_map_rows()
        return page

    def _lot_plan_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        group = QGroupBox("Lot Plan")
        group_layout = QVBoxLayout(group)
        top = QGridLayout()
        top.addWidget(QLabel("Use Cassette:"), 0, 0)
        top.addWidget(self.cassette, 0, 1)
        top.addWidget(QLabel("All Slots:"), 0, 2)
        self.all_slots = QComboBox()
        self.all_slots.currentIndexChanged.connect(self._apply_all_slots)
        top.addWidget(self.all_slots, 0, 3)
        self.all_tests = QCheckBox("All Tests")
        self.all_tests.setChecked(True)
        self.all_tests.toggled.connect(self._apply_all_tests)
        top.addWidget(self.all_tests, 1, 0, 1, 2)
        top.addWidget(QLabel("Slot Order"), 1, 2)
        self.slot_order_edit = QLineEdit()
        self.slot_order_edit.editingFinished.connect(self._apply_slot_order_text)
        top.addWidget(self.slot_order_edit, 1, 3)
        self.read_wafer_id = QCheckBox("Read Wafer ID")
        self.read_wafer_id.setChecked(bool((self.job or {}).get("read_wafer_id", False)))
        self.read_wafer_id.setVisible(self.wafer_id_system and self.wafer_id_read_enable)
        top.addWidget(self.read_wafer_id, 2, 0, 1, 2)
        self.repeat_count_label = QLabel("Repeat Count")
        self.repeat_count = QSpinBox()
        self.repeat_count.setRange(1, 999)
        self.repeat_count.setFixedWidth(64)
        self.repeat_count.setValue(max(1, int((self.job or {}).get("setup", {}).get("repeat_count", 1) or 1)))
        self.repeat_count.valueChanged.connect(self._apply_master_repeat)
        top.addWidget(self.repeat_count_label, 2, 2)
        top.addWidget(self.repeat_count, 2, 3)
        group_layout.addLayout(top)
        self.plan_table = QTableWidget()
        self.plan_table.verticalHeader().setVisible(False)
        self.plan_table.verticalHeader().setDefaultSectionSize(22)
        self.plan_table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.plan_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.plan_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plan_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.plan_table.setWordWrap(False)
        self.plan_table.setStyleSheet(
            "QTableWidget::item { padding: 0px; }"
            "QLineEdit, QComboBox { min-height: 16px; max-height: 18px; padding: 0 2px; }"
        )
        self.plan_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.plan_table.customContextMenuRequested.connect(self._lot_plan_menu)
        self.plan_table.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.plan_table.horizontalHeader().customContextMenuRequested.connect(self._test_header_menu)
        group_layout.addWidget(self.plan_table, 1)
        commands = QHBoxLayout()
        self.advanced_button = QPushButton("Show Advanced Columns >>")
        self.advanced_button.clicked.connect(self._toggle_advanced)
        commands.addStretch(1)
        commands.addWidget(self.advanced_button)
        batch = QGroupBox("Batch Mode")
        batch_layout = QHBoxLayout(batch)
        self.add_inspection_button = QPushButton("Add Inspection...")
        self.add_inspection_button.clicked.connect(self._add_inspection_batch)
        batch_layout.addWidget(self.add_inspection_button)
        commands.addWidget(batch)
        group_layout.addLayout(commands)
        layout.addWidget(group, 1)
        return page

    def _lot_id_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.lot_map_group = QGroupBox("Inspection - Lot ID Map")
        group_layout = QVBoxLayout(self.lot_map_group)
        group_layout.addWidget(QLabel(
            "Enter Lot ID for each inspection or double click on the selected row to browse for Lot Ids."
        ))
        self.lot_table = QTableWidget(0, 7)
        self.lot_table.setHorizontalHeaderLabels([
            "Inspection",
            "Lot ID",
            "Result File Action",
            "Auto Transfer",
            "Transfer Patches",
            "Transfer Hi-Res",
            "Instant Review",
        ])
        self.lot_table.verticalHeader().setVisible(True)
        self.lot_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.lot_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.lot_table.itemDoubleClicked.connect(self._browse_lot_id)
        header = self.lot_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        group_layout.addWidget(self.lot_table, 1)
        layout.addWidget(self.lot_map_group, 1)
        setup = (self.job or {}).get("setup", {})
        settings = QGroupBox("Job Settings For All Lots")
        grid = QGridLayout(settings)
        self.auto_transfer = QCheckBox("Auto Transfer")
        self.auto_transfer.setChecked(bool(setup.get("auto_transfer", True)))
        self.transfer_patches = QCheckBox("Transfer Patches")
        self.transfer_patches.setChecked(bool(setup.get("transfer_patches", False)))
        self.instant_review = QCheckBox("Instant Review")
        self.instant_review.setChecked(bool(setup.get("instant_review", False)))
        self.transfer_hi_res = QCheckBox("Transfer Hi-Res Images")
        self.transfer_hi_res.setChecked(bool(setup.get("transfer_hi_res", False)))
        grid.addWidget(self.auto_transfer, 0, 0)
        grid.addWidget(self.transfer_patches, 0, 1)
        grid.addWidget(self.instant_review, 1, 0)
        grid.addWidget(self.transfer_hi_res, 1, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(settings)
        bottom.addStretch(1)
        browse_column = QVBoxLayout()
        browse_column.addWidget(QLabel("Browse for existing Lot Ids"))
        self.browse_lot_button = QPushButton("Browse...")
        self.browse_lot_button.clicked.connect(self._browse_lot_id)
        browse_column.addWidget(self.browse_lot_button, 0, Qt.AlignRight)
        bottom.addLayout(browse_column)
        layout.addLayout(bottom)
        self.transfer_requirements = QLabel()
        self.transfer_requirements.setWordWrap(True)
        self.transfer_requirements.setStyleSheet("color: #555149;")
        layout.addWidget(self.transfer_requirements)
        for key, box in (
            ("auto_transfer", self.auto_transfer),
            ("transfer_patches", self.transfer_patches),
            ("transfer_hi_res", self.transfer_hi_res),
            ("instant_review", self.instant_review),
        ):
            box.toggled.connect(lambda checked, option=key: self._apply_lot_option(option, checked))
        return page

    def _selected_recipes(self):
        ids = [
            self.inspection_list.item(row).data(Qt.UserRole)
            for row in range(self.inspection_list.count())
            if self.inspection_list.item(row).checkState() == Qt.Checked
        ]
        return [recipe for recipe in self.recipes if recipe.get("id") in ids]

    def _recipe_path(self, recipe):
        device = str(recipe.get("device") or "")
        step = str(recipe.get("step") or "")
        name = str(recipe.get("inspection") or "")
        if device or step:
            return f"{device}\\{step}\\{name}"
        return name

    def _recipe_from_name(self, text):
        raw = str(text or "").strip()
        if not raw:
            return None
        for recipe in self.recipes:
            if raw == self._recipe_path(recipe) or raw.lower() == str(recipe.get("inspection") or "").lower():
                return recipe
        return None

    def _fuzzy_recipe_score(self, recipe, query):
        needle = str(query or "").strip().lower()
        if not needle:
            return 0
        fields = [
            str(recipe.get("inspection") or ""),
            str(recipe.get("device") or ""),
            str(recipe.get("step") or ""),
            self._recipe_path(recipe),
        ]
        best = 0
        for field in fields:
            lowered = field.lower()
            if not lowered:
                continue
            if lowered == needle:
                best = max(best, 300)
            elif lowered.startswith(needle):
                best = max(best, 200)
            elif needle in lowered:
                best = max(best, 120 - lowered.find(needle))
            elif self._fuzzy_subsequence(needle, lowered):
                best = max(best, 40)
        return best

    @staticmethod
    def _fuzzy_subsequence(needle, haystack):
        index = 0
        for char in needle:
            index = haystack.find(char, index)
            if index < 0:
                return False
            index += 1
        return True

    def _set_inspection_name(self, text):
        self._filling_inspection_name = True
        self.inspection_name.setText(text)
        if hasattr(self, "inspection_matches"):
            self.inspection_matches.hide()
        self._filling_inspection_name = False
        self._update_add_enabled()

    def _inspection_name_changed(self, text):
        self._update_add_enabled()
        if self._filling_inspection_name or not hasattr(self, "inspection_matches"):
            return
        self._show_inspection_matches(text)

    def _show_inspection_matches(self, text):
        query = str(text or "").strip()
        self.inspection_matches.clear()
        if not query:
            self.inspection_matches.hide()
            return
        ranked = [
            (self._fuzzy_recipe_score(recipe, query), recipe)
            for recipe in self.recipes
        ]
        ranked = [item for item in ranked if item[0] > 0]
        ranked.sort(key=lambda item: (-item[0], str(item[1].get("inspection") or "").lower()))
        if not ranked:
            self.inspection_matches.hide()
            return
        for _score, recipe in ranked[:12]:
            item = QListWidgetItem(self._recipe_path(recipe))
            item.setData(Qt.UserRole, recipe.get("id"))
            self.inspection_matches.addItem(item)
        self.inspection_matches.show()

    def _choose_inspection_match(self, item):
        if item is None:
            return
        recipe_id = item.data(Qt.UserRole)
        recipe = next((recipe for recipe in self.recipes if recipe.get("id") == recipe_id), None)
        if recipe is None:
            return
        self._set_inspection_name(self._recipe_path(recipe))

    def _attached_recipe_store(self):
        widget = self.parent()
        while widget is not None:
            store = getattr(widget, "recipe_store", None) or getattr(widget, "store", None)
            if store is not None and hasattr(store, "list_recipes") and hasattr(store, "recipes_root"):
                return store
            widget = widget.parent() if hasattr(widget, "parent") else None
        return None

    def _adopt_browsed_recipe(self, chosen):
        recipe = {
            "id": chosen.get("id") or str(chosen.get("path") or chosen.get("inspection") or "browsed"),
            "inspection": chosen.get("inspection") or "New",
            "device": chosen.get("device", ""),
            "step": chosen.get("step", ""),
            "status": chosen.get("status") or "Valid",
            "tests": chosen.get("tests") or [{"name": "Test 1", "mode": "Random"}],
        }
        self.recipes.append(recipe)
        item = QListWidgetItem(recipe["inspection"])
        item.setData(Qt.UserRole, recipe["id"])
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        self.inspection_list.addItem(item)
        return recipe

    def _check_recipe(self, recipe_id, checked):
        for row in range(self.inspection_list.count()):
            item = self.inspection_list.item(row)
            if item.data(Qt.UserRole) == recipe_id:
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
                return

    def _highlighted_recipe_id(self):
        row = self.inspection_table.currentRow() if hasattr(self, "inspection_table") else -1
        if row < 0:
            return None
        item = self.inspection_table.item(row, 0)
        return item.data(Qt.UserRole) if item is not None else None

    def _add_inspection(self):
        recipe = self._recipe_from_name(self.inspection_name.text())
        if recipe is None:
            row = self.available_recipe.currentIndex()
            if 0 <= row < self.inspection_list.count():
                self.inspection_list.item(row).setCheckState(Qt.Checked)
            return
        recipe_id = recipe.get("id")
        self._check_recipe(recipe_id, True)
        if recipe_id not in type(self)._inspection_cache_ids:
            type(self)._inspection_cache_ids.append(recipe_id)
        index = self.primary.findData(recipe_id)
        if index >= 0:
            self.primary.setCurrentIndex(index)

    def _delete_inspection(self):
        recipe_id = self._highlighted_recipe_id()
        if not recipe_id and self.inspection_list.currentRow() >= 0:
            recipe_id = self.inspection_list.item(self.inspection_list.currentRow()).data(Qt.UserRole)
        if not recipe_id:
            return
        self._check_recipe(recipe_id, False)
        type(self)._inspection_cache_ids = [
            item for item in type(self)._inspection_cache_ids if item != recipe_id
        ]

    def _reset_inspections(self):
        type(self)._inspection_cache_ids = []
        self._updating = True
        for row in range(self.inspection_list.count()):
            self.inspection_list.item(row).setCheckState(Qt.Unchecked)
        self._updating = False
        self._selected_changed()

    def _browse_inspection(self):
        from ..select_inspection import OpenInspectionRecipeDialog

        store = self._attached_recipe_store()
        dialog = OpenInspectionRecipeDialog(
            self,
            recipe_store=store,
            recipe=self._recipe() or None,
            recipes=None if store is not None else [dict(item) for item in self.recipes],
            bind_folders=store is not None,
        )
        if _exec(dialog) != QDialog.Accepted or not getattr(dialog, "selected_recipe", None):
            return
        chosen = dialog.selected_recipe
        recipe = next(
            (item for item in self.recipes if chosen.get("id") and item.get("id") == chosen.get("id")),
            None,
        )
        if recipe is None:
            recipe = self._recipe_from_name(chosen.get("inspection")) or self._recipe_from_name(self._recipe_path(chosen))
        if recipe is None:
            recipe = self._adopt_browsed_recipe(chosen)
        self._set_inspection_name(self._recipe_path(recipe))
        self._add_inspection()

    def _inspection_menu(self, position):
        menu = QMenu(self)
        menu.addAction("Add to List", self._add_inspection)
        menu.addAction("Delete from List", self._delete_inspection)
        menu.addAction("Reset List", self._reset_inspections)
        menu.addAction("Set as Primary", self._set_highlighted_primary)
        menu.exec(self.inspection_table.viewport().mapToGlobal(position))

    def _set_highlighted_primary(self):
        recipe_id = self._highlighted_recipe_id()
        index = self.primary.findData(recipe_id) if recipe_id else -1
        if index >= 0:
            self.primary.setCurrentIndex(index)

    def _update_add_enabled(self):
        if not hasattr(self, "add_button"):
            return
        recipe = self._recipe_from_name(self.inspection_name.text())
        listed = {item.get("id") for item in self._selected_recipes()} if hasattr(self, "inspection_list") else set()
        self.add_button.setEnabled(bool(recipe) and recipe.get("id") not in listed and not self.read_only)

    def _sync_inspection_table(self):
        if not hasattr(self, "inspection_table"):
            return
        selected = self._selected_recipes()
        rows = max(10, len(selected))
        self.inspection_table.blockSignals(True)
        self.inspection_table.setRowCount(rows)
        primary_id = self.primary.currentData()
        select_row = 0
        for row in range(rows):
            recipe = selected[row] if row < len(selected) else None
            values = [
                recipe.get("inspection", "") if recipe else "",
                recipe.get("device", "") if recipe else "",
                recipe.get("step", "") if recipe else "",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if recipe:
                    item.setData(Qt.UserRole, recipe.get("id"))
                self.inspection_table.setItem(row, column, item)
            if recipe and recipe.get("id") == primary_id:
                select_row = row
        if selected:
            self.inspection_table.selectRow(select_row)
            self._set_inspection_name(self._recipe_path(selected[select_row]))
        self.inspection_table.blockSignals(False)
        self._update_add_enabled()

    def _inspection_chosen(self):
        if self._updating:
            return
        recipe_id = self._highlighted_recipe_id()
        if not recipe_id:
            self._update_add_enabled()
            return
        self._updating = True
        index = self.primary.findData(recipe_id)
        if index >= 0:
            self.primary.setCurrentIndex(index)
        recipe = next((item for item in self.recipes if item.get("id") == recipe_id), None)
        if recipe is not None:
            self._set_inspection_name(self._recipe_path(recipe))
        self._updating = False
        self._update_add_enabled()

    def _primary_changed(self, *_args):
        if self._updating:
            return
        self._sync_inspection_table()

    def _selected_changed(self, *_args):
        if self._updating:
            return
        selected = self._selected_recipes()
        current_id = self.primary.currentData() if hasattr(self, "primary") else None
        self._updating = True
        self.primary.clear()
        for recipe in selected:
            self.primary.addItem(recipe.get("inspection", "New"), recipe.get("id"))
        requested = (self.job or {}).get("primary_inspection_id") or (self.job or {}).get("recipe_id")
        index = self.primary.findData(current_id or requested)
        self.primary.setCurrentIndex(index if index >= 0 else 0)
        self._updating = False
        self._sync_inspection_table()
        self._rebuild_lot_plan(selected)
        self._rebuild_lot_ids(selected)
        self._refresh_transfer_availability(selected)

    def _refresh_transfer_availability(self, selected=None):
        if not hasattr(self, "transfer_patches"):
            return
        selected = selected if selected is not None else self._selected_recipes()
        patch_errors = []
        hi_res_errors = []
        for recipe in selected:
            names = [
                test.get("name", "Test")
                for test in recipe.get("tests", [])
                if test.get("mode") != "No Test"
            ]
            prefix = recipe.get("inspection", "Inspection")
            patch_errors.extend(
                f"{prefix}: {message}"
                for message in transfer_prerequisite_errors(
                    {"transfer_patches": True}, recipe, names
                )
            )
            hi_res_errors.extend(
                f"{prefix}: {message}"
                for message in transfer_prerequisite_errors(
                    {"transfer_hi_res": True}, recipe, names
                )
            )
        self.transfer_patches.setEnabled(bool(selected) and not patch_errors and not self.read_only)
        self.transfer_hi_res.setEnabled(bool(selected) and not hi_res_errors and not self.read_only)
        self.transfer_patches.setToolTip("\n".join(patch_errors))
        self.transfer_hi_res.setToolTip("\n".join(hi_res_errors))
        if patch_errors:
            self.transfer_patches.setChecked(False)
        if hi_res_errors:
            self.transfer_hi_res.setChecked(False)
        messages = []
        if patch_errors:
            messages.append("Patch transfer unavailable: " + "; ".join(patch_errors))
        if hi_res_errors:
            messages.append("Hi-res transfer unavailable: " + "; ".join(hi_res_errors))
        self.transfer_requirements.setText("\n".join(messages))
        self.transfer_requirements.setVisible(bool(messages))

    def _map_changed(self, slot, checked):
        if hasattr(self, "plan_checks") and slot in self.plan_checks:
            self.plan_checks[slot].setChecked(checked)

    def _rebuild_lot_plan(self, selected):
        if not hasattr(self, "plan_table"):
            return
        previous = {item.get("slot"): item for item in (self.job or {}).get("slot_plans", [])}
        test_columns = []
        for recipe in selected:
            for test in recipe.get("tests", []):
                if test.get("mode") != "No Test":
                    test_columns.append((recipe, test.get("name", "Test")))
        self.plan_test_columns = test_columns
        test_count = max((len(self._recipe_tests(recipe)) for recipe in selected), default=0)
        self.plan_table.setColumnCount(6 + test_count)
        for column in range(self.plan_table.columnCount()):
            self.plan_table.setColumnHidden(column, False)
        self.plan_table.setRowCount(25)
        headers = ["Slot", "", "Wafer Id", "Run Order", "Inspection"]
        headers.extend(str(index) for index in range(1, test_count + 1))
        headers.append("Repeat")
        self.plan_table.setHorizontalHeaderLabels(headers)
        self.plan_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plan_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.plan_table.setWordWrap(False)
        header = self.plan_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(22)
        self.test_column = 5
        self.repeat_column = 5 + test_count
        self.plan_table.setColumnHidden(self.repeat_column, not self._advanced)
        self.plan_checks = {}
        self.plan_wafer_ids = {}
        self.plan_repeats = {}
        self.plan_run_orders = {}
        self.plan_inspections = {}
        self.plan_test_checks = {}
        self.plan_visible_tests = {}
        if hasattr(self, "all_slots"):
            self.all_slots.blockSignals(True)
            self.all_slots.clear()
            self.all_slots.addItem("")
            for recipe in selected:
                self.all_slots.addItem(recipe.get("inspection", "New"), recipe.get("id"))
            self.all_slots.setCurrentIndex(0)
            self.all_slots.blockSignals(False)
        if not self._repeat_overridden:
            self.repeat_count.blockSignals(True)
            self.repeat_count.setValue(self._default_repeat_count())
            self.repeat_count.blockSignals(False)
        for row, slot in enumerate(range(25, 0, -1)):
            stored = previous.get(slot, {})
            use = QCheckBox(self)
            # State holders only. The table paints slot state and owns its visible controls.
            use.hide()
            mapped = self.map_checks.get(slot).isChecked() if slot in getattr(self, "map_checks", {}) else False
            use.blockSignals(True)
            use.setChecked(bool(stored) or mapped)
            if self.wafer_loaded and self.loaded_slot:
                use.setEnabled(slot == self.loaded_slot and not self.read_only)
                use.setChecked(slot == self.loaded_slot)
            elif self.present_slots:
                use.setEnabled(slot in self.present_slots and not self.read_only)
                if slot not in self.present_slots:
                    use.setChecked(False)
            use.blockSignals(False)
            use.toggled.connect(lambda _checked, s=slot: self._slot_toggled(s))
            self.plan_checks[slot] = use
            slot_item = QTableWidgetItem(str(slot))
            slot_item.setFlags(slot_item.flags() & ~Qt.ItemIsEditable)
            slot_item.setTextAlignment(Qt.AlignCenter)
            self.plan_table.setItem(row, 0, slot_item)
            presence = QLabel()
            presence.setAlignment(Qt.AlignCenter)
            loaded_here = self.wafer_loaded and slot == self.loaded_slot
            if slot in self.present_slots or loaded_here:
                presence.setPixmap(self._wafer_icon(loaded_here).pixmap(14, 14))
            self.plan_table.setCellWidget(row, 1, presence)
            wafer_id = QLineEdit(str(stored.get("wafer_id", "")))
            wafer_id.setMinimumWidth(0)
            has_wafer = loaded_here or slot in self.present_slots or not (self.present_slots or self.wafer_loaded)
            wafer_id.setEnabled(has_wafer and not self.read_only)
            self.plan_wafer_ids[slot] = wafer_id
            self.plan_table.setCellWidget(row, 2, wafer_id)
            order = QLabel("")
            order.setAlignment(Qt.AlignCenter)
            self.plan_run_orders[slot] = order
            self.plan_table.setCellWidget(row, 3, order)
            inspection = QComboBox()
            inspection.setMinimumWidth(0)
            inspection.setMinimumContentsLength(0)
            size_policy = getattr(getattr(QComboBox, "SizeAdjustPolicy", QComboBox), "AdjustToMinimumContentsLengthWithIcon", None)
            if size_policy is not None:
                inspection.setSizeAdjustPolicy(size_policy)
            stored_ids = list(stored.get("inspection_ids") or [])
            inspection.blockSignals(True)
            inspection.addItem("", None)
            for recipe in selected:
                inspection.addItem(recipe.get("inspection", "New"), recipe.get("id"))
            if has_wafer and stored_ids:
                found = inspection.findData(stored_ids[0])
                if found >= 0:
                    inspection.setCurrentIndex(found)
            else:
                inspection.setCurrentIndex(0)
            inspection.setEnabled(has_wafer and not self.read_only)
            inspection.blockSignals(False)
            inspection.currentIndexChanged.connect(lambda _index, s=slot: self._slot_inspection_changed(s))
            self.plan_inspections[slot] = inspection
            self.plan_table.setCellWidget(row, 4, inspection)
            stored_tests = stored.get("tests") or {}
            stored_inspections = set(stored_ids) if stored_ids else set()
            for recipe, test_name in test_columns:
                check = QCheckBox(self)
                check.hide()
                configured = stored_tests.get(recipe.get("id"))
                check.setChecked(recipe.get("id") in stored_inspections and (configured is None or test_name in configured))
                self.plan_test_checks[(slot, recipe.get("id"), test_name)] = check
            visible = []
            for index in range(test_count):
                box = QCheckBox()
                box.toggled.connect(lambda checked, s=slot, i=index: self._visible_test_toggled(s, i, checked))
                holder = QWidget()
                holder_layout = QHBoxLayout(holder)
                holder_layout.setContentsMargins(0, 0, 0, 0)
                holder_layout.setAlignment(Qt.AlignCenter)
                holder_layout.addWidget(box)
                visible.append(box)
                self.plan_table.setCellWidget(row, self.test_column + index, holder)
            self.plan_visible_tests[slot] = visible
            self._bind_slot_tests(slot)
            repeat = QSpinBox()
            repeat.setRange(1, 999)
            repeat.setValue(int(stored.get("repeat_count", self.repeat_count.value())))
            self.plan_repeats[slot] = repeat
            self.plan_table.setCellWidget(row, self.repeat_column, repeat)
            self.plan_table.setRowHeight(row, 22)
        self._fit_lot_plan_columns()
        if (self.job or {}).get("remote"):
            self.slot_order.setCurrentText("Random")
            sequence = ",".join(
                str(item.get("slot")) for item in (self.job or {}).get("slot_plans") or []
            )
            if sequence:
                self.slot_order_edit.setText(sequence)
        self._refresh_run_order()

    def _primary_repeat_count(self, recipe=None):
        recipe = self._recipe() if recipe is None else recipe
        plan = (recipe or {}).get("lot_plan") or {}
        values = []
        for value in (plan.get("repeat_counts") or {}).values():
            try:
                values.append(int(value))
            except (TypeError, ValueError):
                continue
        if values:
            return max(1, max(values))
        try:
            return max(1, int(plan.get("repeat_count", 1) or 1))
        except (TypeError, ValueError):
            return 1

    def _default_repeat_count(self):
        plans = (self.job or {}).get("slot_plans") or []
        planned = []
        for item in plans:
            try:
                planned.append(int(item.get("repeat_count", 1)))
            except (TypeError, ValueError):
                continue
        if self.job and planned:
            return max(1, max(planned))
        return self._primary_repeat_count()

    def _apply_master_repeat(self, value):
        if self._updating:
            return
        self._repeat_overridden = True
        for slot, repeat in getattr(self, "plan_repeats", {}).items():
            check = self.plan_checks.get(slot)
            if check is not None and check.isEnabled():
                repeat.setValue(int(value))

    def _slot_at_row(self, row):
        item = self.plan_table.item(row, 0) if hasattr(self, "plan_table") else None
        if item is None:
            return None
        try:
            return int(item.text())
        except (TypeError, ValueError):
            return None

    def _lot_plan_menu(self, position):
        index = self.plan_table.indexAt(position)
        if not index.isValid() or index.column() != 0:
            return
        slot = self._slot_at_row(index.row())
        if slot is None:
            return
        menu = QMenu(self)
        menu.addAction("Copy", lambda: self._copy_slot(slot))
        paste = menu.addAction("Paste", lambda: self._paste_slot(slot))
        paste.setEnabled(bool(self._slot_clipboard) and self.plan_checks[slot].isEnabled())
        menu.addAction("Populate", lambda: self._populate_from_slot(slot))
        menu.exec(self.plan_table.viewport().mapToGlobal(position))

    def _test_header_menu(self, position):
        if not hasattr(self, "test_column"):
            return
        column = self.plan_table.horizontalHeader().logicalIndexAt(position)
        if not (self.test_column <= column < self.repeat_column):
            return
        index = column - self.test_column
        menu = QMenu(self)
        menu.addAction("Select All", lambda: self._set_test_column(index, True))
        menu.addAction("Deselect All", lambda: self._set_test_column(index, False))
        menu.exec(self.plan_table.horizontalHeader().mapToGlobal(position))

    def _set_test_column(self, index, checked):
        for slot, boxes in getattr(self, "plan_visible_tests", {}).items():
            check = self.plan_checks.get(slot)
            if check is None or not check.isEnabled() or not (0 <= index < len(boxes)):
                continue
            if boxes[index].isEnabled():
                boxes[index].setChecked(bool(checked))

    def _copy_slot(self, slot):
        combo = self.plan_inspections.get(slot)
        tests = {
            (recipe_id, name): check.isChecked()
            for (item_slot, recipe_id, name), check in self.plan_test_checks.items()
            if item_slot == slot
        }
        self._slot_clipboard = {
            "wafer_id": self.plan_wafer_ids[slot].text(),
            "inspection_id": combo.currentData() if combo is not None else None,
            "repeat_count": self.plan_repeats[slot].value(),
            "checked": self.plan_checks[slot].isChecked(),
            "tests": tests,
        }

    def _paste_slot(self, slot):
        if not self._slot_clipboard or not self.plan_checks[slot].isEnabled():
            return
        self._write_slot_plan(slot, self._slot_clipboard)
        self._refresh_run_order()

    def _populate_from_slot(self, slot):
        self._copy_slot(slot)
        for other, check in self.plan_checks.items():
            if check.isEnabled():
                self._write_slot_plan(other, self._slot_clipboard)
        self._refresh_run_order()

    def _write_slot_plan(self, slot, clip):
        wafer_id = self.plan_wafer_ids.get(slot)
        if wafer_id is not None and wafer_id.isEnabled():
            wafer_id.setText(clip.get("wafer_id", ""))
        combo = self.plan_inspections.get(slot)
        if combo is not None:
            found = combo.findData(clip.get("inspection_id"))
            if found >= 0:
                combo.setCurrentIndex(found)
        repeat = self.plan_repeats.get(slot)
        if repeat is not None:
            repeat.setValue(int(clip.get("repeat_count", 1)))
        check = self.plan_checks.get(slot)
        if check is not None and check.isEnabled():
            check.setChecked(bool(clip.get("checked")))
        for (recipe_id, name), checked in (clip.get("tests") or {}).items():
            model = self.plan_test_checks.get((slot, recipe_id, name))
            if model is not None:
                model.setChecked(bool(checked))
        self._bind_slot_tests(slot)

    def _fit_lot_plan_columns(self):
        table = getattr(self, "plan_table", None)
        if table is None or not hasattr(self, "test_column") or getattr(self, "_fitting_plan", False):
            return
        self._fitting_plan = True
        try:
            self._apply_lot_plan_column_widths(table)
        finally:
            self._fitting_plan = False

    def _apply_lot_plan_column_widths(self, table):
        test_count = self.repeat_column - self.test_column
        viewport = table.viewport().width()
        if viewport < 240:
            viewport = max(self.width() - 72, 760)
        slot_w, presence_w, order_w, test_w = 40, 24, 68, 34
        repeat_hidden = table.isColumnHidden(self.repeat_column)
        repeat_w = 0 if repeat_hidden else 58
        fixed = slot_w + presence_w + order_w + (test_w * test_count) + repeat_w
        remain = max(viewport - fixed - 4, 180)
        wafer_w = max(72, remain * 2 // 5)
        inspection_w = remain - wafer_w
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        table.setColumnWidth(0, slot_w)
        table.setColumnWidth(1, presence_w)
        table.setColumnWidth(2, wafer_w)
        table.setColumnWidth(3, order_w)
        table.setColumnWidth(4, max(inspection_w, 120))
        for index in range(test_count):
            table.setColumnWidth(self.test_column + index, max(test_w, 36))
        if not repeat_hidden:
            table.setColumnWidth(self.repeat_column, repeat_w)
        header_height = header.height() or header.sizeHint().height() or 24
        table.setMinimumHeight(header_height + 8 * 22 + 2)
        table.setMaximumHeight(header_height + table.verticalHeader().length() + 2)

    def _wafer_icon(self, loaded):
        pixmap = QPixmap(14, 14)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#3cba3c") if loaded else QColor("#8d8d8d"))
        painter.drawEllipse(1, 1, 12, 12)
        painter.end()
        return QIcon(pixmap)

    def _slot_toggled(self, _slot):
        if self._updating:
            return
        self._refresh_run_order()

    def _slot_sequence(self, text):
        slots = []
        for token in str(text or "").replace(" ", "").split(","):
            if not token:
                continue
            try:
                if "-" in token:
                    start_text, end_text = token.split("-", 1)
                    start, end = int(start_text), int(end_text)
                    step = 1 if start <= end else -1
                    slots.extend(range(start, end + step, step))
                else:
                    slots.append(int(token))
            except ValueError:
                continue
        return [slot for slot in slots if 1 <= slot <= 25]

    def _ordered_slots(self):
        checked = [slot for slot, check in self.plan_checks.items() if check.isChecked()]
        if self.slot_order.currentText() == "Random":
            requested = [slot for slot in self._slot_sequence(self.slot_order_edit.text()) if slot in checked]
            return requested + [slot for slot in checked if slot not in requested]
        if self.slot_order.currentText() == "Top Down":
            return sorted(checked, reverse=True)
        return sorted(checked)

    def _refresh_run_order(self):
        if not hasattr(self, "plan_run_orders"):
            return
        order = self._ordered_slots()
        self.slot_order_edit.blockSignals(True)
        self.slot_order_edit.setText(",".join(str(slot) for slot in order))
        self.slot_order_edit.blockSignals(False)
        for slot, label in self.plan_run_orders.items():
            label.setText(str(order.index(slot) + 1) if slot in order else "")

    def _apply_slot_order_text(self):
        if self._updating:
            return
        slots = self._slot_sequence(self.slot_order_edit.text())
        if not slots:
            return
        ascending = slots == sorted(slots)
        descending = slots == sorted(slots, reverse=True)
        self._updating = True
        if len(slots) > 1 and descending and not ascending:
            self.slot_order.setCurrentText("Top Down")
        elif len(slots) > 1 and not ascending:
            self.slot_order.setCurrentText("Random")
        elif self.job_run_order == "TOP_DOWN":
            self.slot_order.setCurrentText("Top Down")
        elif self.job_run_order == "RANDOM":
            self.slot_order.setCurrentText("Random")
        else:
            self.slot_order.setCurrentText("Bottom Up")
        for slot, check in self.plan_checks.items():
            if check.isEnabled():
                check.setChecked(slot in slots)
        self._updating = False
        self._refresh_run_order()

    def _apply_all_slots(self):
        if self._updating or not hasattr(self, "all_slots"):
            return
        recipe_id = self.all_slots.currentData()
        if not recipe_id:
            return
        self._updating = True
        for slot, check in self.plan_checks.items():
            combo = self.plan_inspections.get(slot)
            allowed = check.isEnabled() and (
                slot in self.present_slots or (self.wafer_loaded and slot == self.loaded_slot) or not (self.present_slots or self.wafer_loaded)
            )
            if not allowed:
                if combo is not None:
                    combo.setCurrentIndex(0)
                continue
            check.setChecked(True)
            if combo is not None:
                found = combo.findData(recipe_id)
                if found >= 0:
                    combo.setCurrentIndex(found)
            self._bind_slot_tests(slot)
        self._updating = False
        self._apply_all_tests(self.all_tests.isChecked())
        self._refresh_run_order()

    def _recipe_tests(self, recipe):
        return [
            test for test in (recipe or {}).get("tests", [])
            if isinstance(test, dict) and test.get("mode") != "No Test"
        ]

    def _bind_slot_tests(self, slot):
        boxes = self.plan_visible_tests.get(slot) or []
        combo = self.plan_inspections.get(slot)
        recipe_id = combo.currentData() if combo is not None else None
        recipe = next((item for item in self.recipes if item.get("id") == recipe_id), None)
        tests = self._recipe_tests(recipe)
        for index, box in enumerate(boxes):
            box.blockSignals(True)
            if index < len(tests):
                name = tests[index].get("name", "Test")
                model = self.plan_test_checks.get((slot, recipe_id, name))
                box.setEnabled(not self.read_only)
                box.setToolTip(f"{recipe.get('inspection', '')} / {name}")
                box.setProperty("recipe_id", recipe_id)
                box.setProperty("test_name", name)
                box.setChecked(bool(model is not None and model.isChecked()))
            else:
                box.setEnabled(False)
                box.setChecked(False)
                box.setToolTip("")
                box.setProperty("recipe_id", "")
                box.setProperty("test_name", "")
            box.blockSignals(False)

    def _visible_test_toggled(self, slot, index, checked):
        boxes = self.plan_visible_tests.get(slot) or []
        if not (0 <= index < len(boxes)):
            return
        recipe_id = boxes[index].property("recipe_id")
        name = boxes[index].property("test_name")
        model = self.plan_test_checks.get((slot, recipe_id, name))
        if model is not None:
            model.setChecked(bool(checked))
        if not checked and hasattr(self, "all_tests") and self.all_tests.isChecked():
            self.all_tests.blockSignals(True)
            self.all_tests.setChecked(False)
            self.all_tests.blockSignals(False)

    def _apply_all_tests(self, checked):
        if not hasattr(self, "plan_test_checks"):
            return
        if not checked:
            return
        for (slot, _recipe_id, _name), check in self.plan_test_checks.items():
            if self.plan_checks.get(slot) and self.plan_checks[slot].isChecked():
                chosen = self.plan_inspections.get(slot)
                chosen_id = chosen.currentData() if chosen is not None else None
                check.setChecked(chosen_id == _recipe_id)
        for slot in list(getattr(self, "plan_visible_tests", {})):
            self._bind_slot_tests(slot)

    def _slot_inspection_changed(self, slot):
        if self._updating:
            return
        if self.all_tests.isChecked():
            combo = self.plan_inspections.get(slot)
            recipe_id = combo.currentData() if combo is not None else None
            for (item_slot, item_recipe, _name), check in self.plan_test_checks.items():
                if item_slot == slot:
                    check.setChecked(item_recipe == recipe_id)
        self._bind_slot_tests(slot)

    def _add_inspection_batch(self):
        self._browse_inspection()

    def _toggle_advanced(self):
        self._advanced = not self._advanced
        if hasattr(self, "repeat_column"):
            self.plan_table.setColumnHidden(self.repeat_column, not self._advanced)
            self._fit_lot_plan_columns()
        self.advanced_button.setText("Hide Advanced Columns <<" if self._advanced else "Show Advanced Columns >>")

    def _cassette_mode_changed(self, text):
        use_id = text == "Use Material ID"
        if hasattr(self, "material"):
            self.material.setEnabled(use_id and not self.read_only)
        if not use_id and hasattr(self, "cassette") and text:
            self.cassette.setCurrentText(text)

    def _map_cell_clicked(self, row, column):
        if row < 1 or column != 1 or not self.use_map.isChecked() or self.read_only:
            return
        slot = 26 - row
        check = self.map_checks.get(slot)
        if check is None:
            return
        check.setChecked(not check.isChecked())
        self._paint_map_rows()

    def _paint_map_rows(self):
        if not hasattr(self, "map_table"):
            return
        enabled = self.use_map.isChecked()
        for row, slot in enumerate(range(25, 0, -1), start=1):
            item = self.map_table.item(row, 1)
            if item is None:
                continue
            marked = bool(self.map_checks.get(slot) and self.map_checks[slot].isChecked())
            if not enabled:
                item.setBackground(QBrush(QColor("#b5b5b5")))
                item.setText("")
            elif marked:
                item.setBackground(QBrush(QColor("#f7f7f7")))
                item.setText("Wafer")
            else:
                item.setBackground(QBrush(QColor("#ffffff")))
                item.setText("")

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self._place_map_checkbox()
        self._fit_lot_plan_columns()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_map_checkbox()
        self._fit_lot_plan_columns()

    def _place_map_checkbox(self):
        return

    def _centered_check(self, box):
        holder = QWidget()
        holder_layout = QHBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.setAlignment(Qt.AlignCenter)
        holder_layout.addWidget(box)
        return holder

    def _apply_lot_option(self, key, checked):
        if self._updating:
            return
        self._updating = True
        for checks in self.lot_option_checks.values():
            box = checks.get(key)
            if box is not None:
                box.setChecked(bool(checked))
        self._updating = False

    def _lot_option_checked(self, recipe_id, key):
        box = (self.lot_option_checks.get(recipe_id) or {}).get(key)
        if box is not None:
            return box.isChecked()
        return bool(getattr(self, key, None) and getattr(self, key).isChecked())

    def _sync_lot_option_group(self, key):
        if self._updating:
            return
        boxes = [
            checks.get(key)
            for checks in self.lot_option_checks.values()
            if checks.get(key) is not None
        ]
        group = getattr(self, key, None)
        if group is None or not boxes:
            return
        group.blockSignals(True)
        group.setChecked(all(box.isChecked() for box in boxes))
        group.blockSignals(False)

    def _rebuild_lot_ids(self, selected):
        if not hasattr(self, "lot_table"):
            return
        existing = (self.job or {}).get("lot_ids") or {}
        saved_actions = (self.job or {}).get("result_file_actions") or {}
        saved_options = (self.job or {}).get("inspection_options") or {}
        fallback = (self.job or {}).get("setup", {}).get("lot_id", "")
        self.lot_option_checks = {}
        self.lot_table.setRowCount(0)
        option_keys = ("auto_transfer", "transfer_patches", "transfer_hi_res", "instant_review")
        for recipe in selected:
            row = self.lot_table.rowCount()
            self.lot_table.insertRow(row)
            path = "\\".join(
                part for part in (recipe.get("device"), recipe.get("step"), recipe.get("inspection", "New")) if part
            )
            name = QTableWidgetItem(path or recipe.get("inspection", "New"))
            name.setData(Qt.UserRole, recipe.get("id"))
            name.setFlags(name.flags() & ~Qt.ItemIsEditable)
            self.lot_table.setItem(row, 0, name)
            lot_text = str(existing.get(recipe.get("id"), fallback))
            lot_item = QTableWidgetItem(lot_text)
            lot_item.setFlags((lot_item.flags() | Qt.ItemIsEnabled | Qt.ItemIsSelectable) & ~Qt.ItemIsEditable)
            lot_field = QLineEdit(lot_text)
            lot_field.setFrame(False)
            lot_field.setReadOnly(self.read_only)
            lot_field.textChanged.connect(lambda value, item=lot_item: item.setText(value))
            self.lot_table.setItem(row, 1, lot_item)
            self.lot_table.setCellWidget(row, 1, lot_field)
            action = QComboBox()
            action.addItems(["Create New", "Overwrite", "Append"])
            stored_action = saved_actions.get(recipe.get("id"))
            if stored_action:
                found = action.findText(stored_action)
                if found >= 0:
                    action.setCurrentIndex(found)
            self.lot_table.setCellWidget(row, 2, action)
            options = saved_options.get(recipe.get("id")) or {}
            self.lot_option_checks[recipe.get("id")] = {}
            for column, key in enumerate(option_keys, start=3):
                box = QCheckBox()
                box.setChecked(bool(options.get(key, getattr(self, key).isChecked())))
                box.toggled.connect(lambda _checked, option=key: self._sync_lot_option_group(option))
                self.lot_option_checks[recipe.get("id")][key] = box
                self.lot_table.setCellWidget(row, column, self._centered_check(box))

    def _browse_lot_id(self, *_args):
        if self.read_only or not hasattr(self, "lot_table"):
            return
        row = self.lot_table.currentRow()
        if row < 0 and self.lot_table.rowCount():
            self.lot_table.selectRow(0)
            row = 0
        if row < 0:
            return
        results = []
        parent = self.parent()
        store = getattr(parent, "store", None) or getattr(parent, "recipe_store", None)
        if store is not None and hasattr(store, "result_summaries"):
            results = store.result_summaries()
        elif store is not None and hasattr(store, "list_results"):
            results = store.list_results()
        dialog = RunLotResultsDialog(results, self)
        if _exec(dialog) != QDialog.Accepted or not dialog.selected_lot_id:
            return
        lot_item = self.lot_table.item(row, 1)
        if lot_item is not None:
            lot_item.setText(dialog.selected_lot_id)
        lot_field = self.lot_table.cellWidget(row, 1)
        if isinstance(lot_field, QLineEdit):
            lot_field.setText(dialog.selected_lot_id)
        action = self.lot_table.cellWidget(row, 2)
        if action is not None:
            action.setCurrentText("Overwrite")
        recipe_id = self.lot_table.item(row, 0).data(Qt.UserRole)
        self._browsed_lots.add(recipe_id)

    def _visible_pages(self):
        pages = [0, 1, 2, 3]
        if self.skip_cassette:
            pages.remove(1)
        return pages

    def _navigation_state(self, index):
        pages = self._visible_pages()
        if index not in pages:
            self.tabs.setCurrentIndex(pages[0])
            return
        position = pages.index(index)
        self.back_button.setVisible(position > 0)
        self.back_button.setEnabled(position > 0)
        last = position == len(pages) - 1
        self.next_button.setVisible(not last)
        self.next_button.setEnabled(not last)
        self.finish_button.setVisible(last)
        self.setWindowTitle(self.PAGE_TITLES[index])
        if index == 1:
            self._place_map_checkbox()

    def _next(self):
        self.validation.clear()
        current = self.tabs.currentIndex()
        if current == 0 and not self._selected_recipes():
            self.validation.setText("Select an inspection in the list before continuing")
            return
        if current == 0 and self.inspection_table.currentRow() < 0:
            self.validation.setText("Select an inspection in the list before continuing")
            return
        pages = self._visible_pages()
        position = pages.index(current) if current in pages else 0
        if position + 1 < len(pages):
            self.tabs.setCurrentIndex(pages[position + 1])

    def _back(self):
        pages = self._visible_pages()
        current = self.tabs.currentIndex()
        position = pages.index(current) if current in pages else 0
        if position > 0:
            self.tabs.setCurrentIndex(pages[position - 1])

    def _help(self):
        messages = {
            0: "Add inspections to the list. The highlighted inspection is the primary inspection and runs first. The list is kept until Reset List or the program exits.",
            1: "Choose Use Material ID or a cassette. Select Use this Map to mark the slots expected to contain wafers. A loaded cassette that does not match that map is unloaded.",
            2: "Select inspections and tests for each wafer. Repeat Count applies to every selected slot. Right-click a slot number to Copy, Paste, or Populate. Right-click a test heading to Select All or Deselect All. Wafer IDs for empty slots are disabled.",
            3: "Enter a Lot ID for each inspection. Result File Action shows whether the results file is created, overwritten, or appended. Job Settings For All Lots apply Auto Transfer, Transfer Patches, Transfer Hi-Res Images, and Instant Review to every inspection.",
        }
        QMessageBox.information(self, "Help", messages.get(self.tabs.currentIndex(), "Job Setup Wizard"))

    def _recipe(self):
        recipe_id = self.primary.currentData()
        return next((recipe for recipe in self.recipes if recipe.get("id") == recipe_id), {})

    @staticmethod
    def _parse_slots(text):
        slots = set()
        for token in text.replace(" ", "").split(","):
            if not token:
                continue
            if "-" in token:
                start, end = token.split("-", 1)
                slots.update(range(int(start), int(end) + 1))
            else:
                slots.add(int(token))
        return sorted(item for item in slots if 1 <= item <= 25)

    def _finish(self):
        selected = self._selected_recipes()
        recipe = self._recipe()
        if not selected or not recipe:
            self.validation.setText("Select at least one inspection and a primary inspection")
            self.tabs.setCurrentIndex(0)
            return
        lot_ids = {}
        result_actions = {}
        for row in range(self.lot_table.rowCount()):
            recipe_id = self.lot_table.item(row, 0).data(Qt.UserRole)
            lot_id = self.lot_table.item(row, 1).text().strip()
            if not lot_id:
                self.validation.setText("A Lot ID is required for every inspection")
                self.tabs.setCurrentIndex(3)
                return
            lot_ids[recipe_id] = lot_id
            result_actions[recipe_id] = self.lot_table.cellWidget(row, 2).currentText()
        inspection_options = {
            recipe_id: {
                key: self._lot_option_checked(recipe_id, key)
                for key in ("auto_transfer", "transfer_patches", "transfer_hi_res", "instant_review")
            }
            for recipe_id in lot_ids
        }
        slot_plans = []
        for slot in self._ordered_slots():
            if not self.plan_checks[slot].isChecked():
                continue
            tests = {}
            inspection_ids = []
            chosen = self.plan_inspections.get(slot)
            chosen_id = chosen.currentData() if chosen is not None else None
            for selected_recipe in selected:
                recipe_id = selected_recipe.get("id")
                if chosen_id and recipe_id != chosen_id:
                    continue
                names = [
                    test.get("name", "Test")
                    for test in selected_recipe.get("tests", [])
                    if test.get("mode") != "No Test"
                    and self.plan_test_checks[(slot, recipe_id, test.get("name", "Test"))].isChecked()
                ]
                if names:
                    inspection_ids.append(recipe_id)
                    tests[recipe_id] = names
            if inspection_ids:
                slot_plans.append({
                    "slot": slot,
                    "wafer_id": self.plan_wafer_ids[slot].text().strip(),
                    "repeat_count": self.plan_repeats[slot].value(),
                    "inspection_ids": inspection_ids,
                    "tests": tests,
                })
        if not slot_plans:
            self.validation.setText("Select at least one wafer slot and inspection test")
            self.tabs.setCurrentIndex(2)
            return
        transfer_errors = []
        for selected_recipe in selected:
            transfer_setup = {
                "transfer_patches": self._lot_option_checked(selected_recipe.get("id"), "transfer_patches"),
                "transfer_hi_res": self._lot_option_checked(selected_recipe.get("id"), "transfer_hi_res"),
            }
            selected_test_names = sorted({
                test_name
                for plan in slot_plans
                for test_name in plan["tests"].get(selected_recipe.get("id"), [])
            })
            transfer_errors.extend(
                f"{selected_recipe.get('inspection', 'Inspection')}: {message}"
                for message in transfer_prerequisite_errors(
                    transfer_setup, selected_recipe, selected_test_names
                )
            )
        if transfer_errors:
            self.validation.setText("; ".join(transfer_errors))
            self.tabs.setCurrentIndex(3)
            return
        result = self.job or default_job(recipe)
        setup = default_run_setup(recipe)
        setup.update(result.get("setup", {}))
        setup.update({
            "lot_id": lot_ids[recipe.get("id")],
            "repeat_test": any(item["repeat_count"] > 1 for item in slot_plans),
            "repeat_count": max(item["repeat_count"] for item in slot_plans),
            "auto_transfer": self._lot_option_checked(recipe.get("id"), "auto_transfer"),
            "transfer_patches": self._lot_option_checked(recipe.get("id"), "transfer_patches"),
            "transfer_hi_res": self._lot_option_checked(recipe.get("id"), "transfer_hi_res"),
            "instant_review": self._lot_option_checked(recipe.get("id"), "instant_review"),
        })
        inspection_ids = [item.get("id") for item in selected]
        material = self.material.text().strip()
        mode = self.cassette_mode.currentText()
        if mode == "Use Material ID":
            cassette = self.cassette.currentText()
            assigned = bool(material)
        else:
            cassette = mode
            assigned = True
        if self.wafer_loaded:
            status = "Ready to Run"
        elif assigned:
            status = "Waiting for Start"
        else:
            status = "Waiting for Material"
        result.update({
            "inspection": recipe.get("inspection", ""),
            "recipe_id": recipe.get("id", ""),
            "inspection_ids": inspection_ids,
            "primary_inspection_id": recipe.get("id", ""),
            "device": recipe.get("device", ""),
            "step": recipe.get("step", ""),
            "material_id": material,
            "material_associated": bool(material),
            "cassette": cassette,
            "cassette_mode": mode,
            "slots": [item["slot"] for item in slot_plans],
            "cassette_slots": sorted(self.present_slots),
            "slot_order": self.slot_order.currentText(),
            "slot_sequence": self.slot_order_edit.text().strip(),
            "slot_plans": slot_plans,
            "use_expected_map": self.use_map.isChecked(),
            "expected_cassette_map": [slot for slot, check in self.map_checks.items() if check.isChecked()],
            "read_wafer_id": self.read_wafer_id.isChecked() and not self.read_wafer_id.isHidden(),
            "lot_ids": lot_ids,
            "result_file_actions": result_actions,
            "inspection_options": inspection_options,
            "confirm_result_action": bool(self._browsed_lots),
            "setup": setup,
            "status": status,
        })
        self.result_job = result
        self.accept()


def lot_result_file_name(result):
    """Lot Results file name shown in Open Lot Result and Select Lot."""
    explicit = result.get("file_name") or result.get("result_file") or result.get("path") or ""
    if explicit:
        return Path(str(explicit)).name
    lot = str(result.get("lot_id") or "LotResult").strip() or "LotResult"
    wafer = str(result.get("wafer_id") or "").strip()
    stem = f"{lot}_{wafer}" if wafer else lot
    return f"{stem}.001"


class RunLogDialog(QDialog):
    """Current Log viewer. Figure 9-21."""

    COLUMNS = (
        "Message",
        "Time stamp",
        "Application",
        "Category",
        "Thread",
        "User",
        "Error Code",
        "Machine",
    )

    def __init__(self, title, entries, parent=None):
        super().__init__(parent)
        self.log_title = title
        self.entries = deepcopy(entries)
        self.printed_path = ""
        self.printed_text = ""
        self.setWindowTitle("KLA-Tencor Log Viewer [Connected to - localhost]")
        self.resize(980, 560)
        layout = QVBoxLayout(self)
        menu = QMenuBar(self)
        file_menu = menu.addMenu("File")
        file_menu.addAction("Print...", self._print)
        file_menu.addAction("Print View", self._print)
        edit_menu = menu.addMenu("Edit")
        edit_menu.addAction("Copy", self._copy_selection)
        menu.addMenu("View")
        menu.addMenu("Computer")
        menu.addMenu("Tools")
        help_menu = menu.addMenu("Help")
        help_menu.addAction("About Log Viewer", self._about)
        layout.setMenuBar(menu)
        heading = QLabel(title)
        heading.setStyleSheet("font-size: 14px; font-weight: bold;")
        self.heading = heading
        layout.addWidget(heading)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for entry in self.entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, value in enumerate(self._entry_values(entry)):
                self.table.setItem(row, column, QTableWidgetItem(value))
        layout.addWidget(self.table, 1)
        self.print_button = QPushButton("Print")
        self.print_button.clicked.connect(self._print)
        self.ok_button = QPushButton("OK")
        self.ok_button.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.print_button)
        row.addWidget(self.ok_button)
        layout.addLayout(row)

    @staticmethod
    def _entry_values(entry):
        entry = entry or {}
        message = str(entry.get("message") or entry.get("detail") or "")
        timestamp = str(entry.get("time") or entry.get("timestamp") or entry.get("created") or "")
        application = str(entry.get("application") or "PumaUI")
        category = str(entry.get("category") or entry.get("level") or entry.get("severity") or "Info")
        thread = str(entry.get("thread") or "")
        user = str(entry.get("user") or "Operator")
        error_code = entry.get("error_code")
        if error_code in (None, ""):
            error_code = "0x0"
        machine = str(entry.get("machine") or "PUMA9980")
        return (message, timestamp, application, category, thread, user, str(error_code), machine)

    def _printable_lines(self):
        lines = [self.log_title, "=" * max(1, len(str(self.log_title)))]
        lines.extend("\t".join(self._entry_values(entry)) for entry in self.entries)
        return lines

    def _copy_selection(self):
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        lines = []
        for row in rows:
            cells = []
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                cells.append(item.text() if item else "")
            lines.append("\t".join(cells))
        if lines:
            QApplication.clipboard().setText("\n".join(lines))

    def _about(self):
        QMessageBox.information(self, "Log Viewer", "Connected to localhost.")

    def _print(self):
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(self.log_title or "Current Log")
        setup = QPrintDialog(printer, self)
        setup.setWindowTitle("Print Setup")
        accepted = (setup.exec() if hasattr(setup, "exec") else setup.exec_()) == QDialog.Accepted
        if not accepted:
            return
        target = setup.printer() if hasattr(setup, "printer") else printer
        self._paint_log(target)

    def _paint_log(self, printer):
        path = ""
        if hasattr(printer, "outputFileName"):
            path = str(printer.outputFileName() or "")
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" and not path:
            folder = Path(tempfile.gettempdir()) / "Puma9980UI" / "RunLog"
            folder.mkdir(parents=True, exist_ok=True)
            path = str(folder / "current-log.pdf")
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(path)
        painter = QPainter(printer)
        try:
            if painter.isActive():
                y = 80
                for line in self._printable_lines():
                    painter.drawText(60, y, str(line)[:240])
                    y += 36
        finally:
            if painter.isActive():
                painter.end()
        self.printed_text = "\n".join(self._printable_lines())
        if hasattr(printer, "outputFileName"):
            path = str(printer.outputFileName() or path)
        self.printed_path = path


class OpenLotResultRunLogDialog(QDialog):
    def __init__(self, results, parent=None, title="Open Lot Result"):
        super().__init__(parent)
        self.results = list(results or [])
        self.visible_results = []
        self.selected_result = None
        self.setWindowTitle(title)
        self.resize(820, 500)
        root = QVBoxLayout(self)
        heading = QLabel("Open Lot Result - View Run Log" if title == "Open Lot Result" else title)
        heading.setStyleSheet("font-size: 14px; font-weight: bold;")
        root.addWidget(heading)
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Find"))
        self.search = QLineEdit("*")
        self.search.setPlaceholderText("Use wildcards, for example * or S*")
        self.search.textChanged.connect(self._refresh)
        search_row.addWidget(self.search, 1)
        self.match_count = QLabel()
        search_row.addWidget(self.match_count)
        root.addLayout(search_row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["File Name", "Lot ID", "Wafer ID", "Inspection", "Created"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.horizontalHeader().setSectionsClickable(True)
        self.table.horizontalHeader().setSortIndicator(4, Qt.DescendingOrder)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_by_column)
        self.table.doubleClicked.connect(self._finish)
        root.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        open_button = QPushButton("OK")
        open_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(open_button)
        buttons.addWidget(cancel)
        root.addLayout(buttons)
        self._refresh()

    def _refresh(self, *_args):
        query = self.search.text().strip() or "*"
        pattern = query if any(character in query for character in "*?[") else f"*{query}*"
        pattern = pattern.casefold()
        self.visible_results = [
            result
            for result in self.results
            if any(
                fnmatchcase(str(value).casefold(), pattern)
                for value in (
                    lot_result_file_name(result),
                    result.get("lot_id", ""),
                    result.get("wafer_id", ""),
                    result.get("inspection", ""),
                )
            )
        ]
        self._apply_result_sort()
        self.table.setRowCount(0)
        for result in self.visible_results:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                lot_result_file_name(result),
                result.get("lot_id", ""),
                result.get("wafer_id", ""),
                result.get("inspection", ""),
                result.get("created", ""),
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        if self.visible_results:
            self.table.selectRow(0)
        self.match_count.setText(f"{len(self.visible_results)} result(s)")

    def _result_sort_value(self, result, column):
        if column == 0:
            return lot_result_file_name(result).casefold()
        if column == 1:
            return str(result.get("lot_id", "")).casefold()
        if column == 2:
            return str(result.get("wafer_id", "")).casefold()
        if column == 3:
            return str(result.get("inspection", "")).casefold()
        return str(result.get("created") or result.get("completed") or "")

    def _apply_result_sort(self):
        header = self.table.horizontalHeader()
        column = header.sortIndicatorSection()
        if column < 0:
            column = 4
        reverse = header.sortIndicatorOrder() == Qt.DescendingOrder
        self.visible_results.sort(key=lambda result: self._result_sort_value(result, column), reverse=reverse)

    def _sort_by_column(self, column):
        header = self.table.horizontalHeader()
        if header.sortIndicatorSection() == column:
            order = Qt.AscendingOrder if header.sortIndicatorOrder() == Qt.DescendingOrder else Qt.DescendingOrder
        else:
            order = Qt.DescendingOrder if column == 4 else Qt.AscendingOrder
        header.setSortIndicator(column, order)
        self._refresh()

    def _finish(self, *_args):
        row = self.table.currentRow()
        if not 0 <= row < len(self.visible_results):
            QMessageBox.information(self, "Open Lot Result", "Select a Lot Result to view its run log.")
            return
        self.selected_result = self.visible_results[row]
        self.accept()


class _QueuePortPanel(QFrame):
    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumHeight(150)
        layout = QVBoxLayout(self)
        title = QLabel(name)
        title.setAlignment(Qt.AlignRight | Qt.AlignTop)
        layout.addWidget(title)
        self.mark = QLabel()
        self.mark.setFixedSize(54, 54)
        layout.addWidget(self.mark, 0, Qt.AlignLeft)
        self.inspection = QLabel("Inspection:")
        self.inspection_state = QLabel("Inspection State:")
        self.port_state = QLabel("Port State:")
        self.material_id = QLabel("Material ID:")
        for label in (self.inspection, self.inspection_state, self.port_state, self.material_id):
            layout.addWidget(label)
        layout.addStretch(1)

    def set_state(self, *, inspection="", inspection_state="NotInUse", port_state="ReadyToLoad", material_id="", attention=False, highlighted=False):
        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#202020"), 3))
        self.wafer_color = "#0033e6" if inspection_state == "Inspecting" or highlighted else "#111111"
        painter.setBrush(QColor(self.wafer_color))
        painter.drawEllipse(4, 4, 40, 40)
        painter.end()
        self.mark.setPixmap(pixmap)
        self.inspection.setText(f"Inspection: {inspection}")
        self.inspection_state.setText(f"Inspection State: {inspection_state}")
        self.port_state.setText(f"Port State: {port_state}")
        self.material_id.setText(f"Material ID: {material_id}")
        self.setStyleSheet("QFrame { background: #f6e27a; }" if attention else "QFrame { background: #f3f0e4; }")


class InspectionJobQueueDialog(QDialog):
    def __init__(
        self,
        store,
        recipes,
        *,
        run_callback=None,
        parent=None,
        material_id_system=False,
        wafer_on_chuck=False,
        alarm=False,
        ports=None,
        check_cassette_map=True,
        wafer_id_system=False,
        wafer_id_read_enable=False,
        job_run_order="BOTTOM_UP",
        present_slots=None,
        loaded_slot=None,
    ):
        super().__init__(parent)
        self.store = store
        self.recipes = recipes
        self.run_callback = run_callback
        self.material_id_system = bool(material_id_system)
        self.wafer_on_chuck = bool(wafer_on_chuck)
        self.alarm = bool(alarm)
        self.check_cassette_map = bool(check_cassette_map)
        self.wafer_id_system = bool(wafer_id_system)
        self.wafer_id_read_enable = bool(wafer_id_read_enable)
        self.job_run_order = str(job_run_order or "BOTTOM_UP")
        self.present_slots = list(present_slots or [])
        self.loaded_slot = loaded_slot
        self.ports = list(ports) if ports else [
            {"name": "Port 1", "material_id": "", "loaded": False},
            {"name": "Port 2", "material_id": "", "loaded": False},
        ]
        self.visible_jobs = []
        self._starting = False
        self._autostart_id = ""
        self._pending_runnable = []
        self.setWindowTitle("Inspection Job Queue")
        self.resize(760, 640)
        root = QVBoxLayout(self)
        ports_row = QHBoxLayout()
        self.port_panels = [_QueuePortPanel(port.get("name") or "Port") for port in self.ports[:2]]
        for panel in self.port_panels:
            ports_row.addWidget(panel, 1)
        root.addLayout(ports_row)
        root.addWidget(QLabel("Job Queue"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Status", "Inspection", "Device ID", "Step ID", "Lot ID"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.itemDoubleClicked.connect(lambda *_args: self._edit())
        self.table.itemSelectionChanged.connect(self._job_selection_changed)
        root.addWidget(self.table, 1)
        self.add_button = QPushButton("Add Job")
        self.remove_button = QPushButton("Remove Job(s)")
        self.view_button = QPushButton("View Job")
        self.start_button = QPushButton("Start Job")
        self.cancel_button = QPushButton("Cancel Job")
        self.log_button = QPushButton("View Job Run Log")
        self.purge_button = QPushButton("Purge Queue")
        self.import_button = QPushButton("Import Job...")
        for button, callback in (
            (self.add_button, self._add),
            (self.remove_button, self._remove),
            (self.view_button, self._view),
            (self.start_button, self._start),
            (self.cancel_button, self._cancel),
            (self.log_button, self._run_log),
            (self.purge_button, self._purge),
            (self.import_button, self._import),
        ):
            button.clicked.connect(callback)
        commands = QHBoxLayout()
        commands.addWidget(self._button_group([self.add_button, self.remove_button, self.view_button]))
        commands.addWidget(self._button_group([self.start_button, self.cancel_button, self.log_button]))
        commands.addWidget(self._button_group([self.purge_button, self.import_button]))
        commands.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        commands.addWidget(close, 0, Qt.AlignBottom)
        root.addLayout(commands)
        self.current_state = QLabel()
        self.cassette_state = QLabel()
        self._refresh()

    def _button_group(self, buttons):
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 8, 8, 8)
        for button in buttons:
            layout.addWidget(button)
        return frame

    def _cassette_loaded(self):
        return self.wafer_on_chuck or any(port.get("loaded") for port in self.ports)

    def _loaded_without_reader(self):
        return (not self.material_id_system) and self._cassette_loaded()

    def _match_material(self):
        if not self.material_id_system:
            return
        jobs = self.store.list_jobs()
        for port in self.ports:
            material = str(port.get("material_id") or "")
            if not material or not port.get("loaded"):
                continue
            for job in jobs:
                if str(job.get("material_id") or "") != material or job.get("material_associated"):
                    continue
                if job.get("status") not in ("Waiting for Material", "Waiting for Start", "Ready to Run"):
                    continue
                job["material_associated"] = True
                job["cassette"] = port.get("name") or job.get("cassette", "")
                if job.get("status") == "Waiting for Material":
                    job["status"] = "Ready to Run"
                self.store.save_job(job)

    def _refresh(self):
        self._match_material()
        self.visible_jobs = self.store.list_jobs()
        row_count = max(6, len(self.visible_jobs))
        self.table.setRowCount(row_count)
        running = next((job for job in self.visible_jobs if job.get("status") == "Running"), None)
        for row in range(row_count):
            job = self.visible_jobs[row] if row < len(self.visible_jobs) else None
            setup = (job or {}).get("setup") or {}
            values = ["", "", "", "", ""]
            if job:
                values = [
                    job.get("status", ""),
                    job.get("inspection", ""),
                    job.get("device", ""),
                    job.get("step", ""),
                    setup.get("lot_id", ""),
                ]
            active = job is not None and job.get("status") == "Running"
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if active:
                    item.setBackground(QBrush(QColor("#000000")))
                    item.setForeground(QBrush(QColor("#ffffff")))
                self.table.setItem(row, column, item)
        selected_row = self.visible_jobs.index(running) if running in self.visible_jobs else (0 if self.visible_jobs else -1)
        self.table.blockSignals(True)
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        self.table.blockSignals(False)
        self._show_ports(self._selected() if selected_row >= 0 else None)
        running_now = running is not None
        self.start_button.setEnabled(not running_now)
        self.purge_button.setEnabled(bool(self.visible_jobs) and not running_now)

    def _job_selection_changed(self):
        self._show_ports(self._selected())

    def _show_ports(self, selected):
        attention = self.alarm
        for index, panel in enumerate(self.port_panels):
            port = self.ports[index] if index < len(self.ports) else {}
            name = port.get("name") or f"Port {index + 1}"
            cassette = str((selected or {}).get("cassette") or "")
            chosen = selected is not None and cassette == name
            inspecting = chosen and selected.get("status") == "Running"
            loaded = bool(port.get("loaded") or inspecting)
            idle_material = bool(port.get("loaded")) and not inspecting
            if idle_material or self.alarm:
                attention = True
            panel.set_state(
                inspection=selected.get("inspection", "") if chosen else "",
                inspection_state=(
                    "Inspecting" if inspecting else selected.get("status", "") if chosen else "NotInUse"
                ),
                port_state="CarrierPresentAndUnclamped" if loaded else "ReadyToLoad",
                material_id=str(
                    (selected.get("material_id") or port.get("material_id") or "")
                    if chosen else (port.get("material_id") or "")
                ),
                attention=idle_material or self.alarm,
                highlighted=chosen,
            )
        if selected:
            self.current_state.setText(
                f"{selected.get('inspection', '')} | {selected.get('material_id') or 'No material'} | {selected.get('status', '')}"
            )
            self.cassette_state.setText(
                f"{selected.get('cassette', '')}; slots {', '.join(str(item) for item in selected.get('slots', []))}"
            )
        else:
            self.current_state.setText("System ready; no material associated")
            self.cassette_state.setText("Ports available")
        return attention

    def _selected(self):
        row = self.table.currentRow()
        return self.visible_jobs[row] if 0 <= row < len(self.visible_jobs) else None

    def _selected_jobs(self):
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [self.visible_jobs[row] for row in rows if 0 <= row < len(self.visible_jobs)]

    def _add(self):
        if not self.material_id_system and not self._cassette_loaded():
            QMessageBox.warning(
                self,
                "Inspection Job Queue",
                "Load a cassette before queueing an inspection job. This system has no material ID reader.",
            )
            return
        slots = simulate_cassette_slots()
        self.present_slots = list(slots)
        self.loaded_slot = None
        dialog = self._wizard(present_slots=slots)
        if _exec(dialog) == QDialog.Accepted and dialog.result_job:
            saved = self.store.save_job(dialog.result_job)
            self._refresh()
            match = next(
                (index for index, item in enumerate(self.visible_jobs) if item.get("id") == saved.get("id")),
                None,
            )
            if match is not None:
                self.table.selectRow(match)

    def _remove(self):
        jobs = self._selected_jobs()
        if not jobs:
            return
        if any(job.get("status") == "Running" for job in jobs):
            QMessageBox.warning(self, "Inspection Job Queue", "A running job cannot be removed.")
            return
        answer = QMessageBox.question(
            self,
            "Remove Inspection Job",
            f"Remove {len(jobs)} selected inspection job(s) from the queue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        for job in jobs:
            self._drop_job(job)
        self._refresh()

    def _edit(self):
        job = self._selected()
        if not job:
            return
        if job.get("remote") or job.get("material_associated") or job.get("status") not in ("Waiting for Material", "Waiting for Start"):
            QMessageBox.information(self, "Inspection Job Queue", "This job is read-only because it is remote, associated with material, or already running.")
            self._view()
            return
        dialog = self._wizard(job)
        if _exec(dialog) == QDialog.Accepted and dialog.result_job:
            self.store.save_job(dialog.result_job)
            self._refresh()

    def _view(self):
        job = self._selected()
        if not job:
            return
        _exec(self._wizard(job, view_only=True))

    def _context_menu(self, position):
        if not self._selected():
            return
        menu = QMenu(self)
        menu.addAction("Edit Job", self._edit)
        menu.addAction("View Job", self._view)
        menu.addAction("Start Job", self._start)
        menu.addAction("Cancel Job", self._cancel)
        menu.addSeparator()
        menu.addAction("View Job Run Log", self._run_log)
        menu.addAction("Remove Job(s)", self._remove)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _start(self):
        if self._starting:
            return
        job = self._selected()
        if not job or job.get("status") in ("Running", "Complete", "Cancelled"):
            return
        if not job.get("material_id") and not self._loaded_without_reader():
            QMessageBox.warning(
                self,
                "Inspection Job Queue",
                "This job is waiting for material. Associate a Material ID before starting the queue.",
            )
            return
        if self._loaded_without_reader():
            loaded = next((port for port in self.ports if port.get("loaded")), None)
            if loaded and not job.get("material_associated"):
                job["material_associated"] = True
                job["cassette"] = loaded.get("name") or job.get("cassette") or "Port 1"
                if job.get("status") == "Waiting for Material":
                    job["status"] = "Waiting for Start"
                self.store.save_job(job)
        start_index = self.visible_jobs.index(job)
        runnable = [
            item
            for item in self.visible_jobs[start_index:]
            if item.get("status") in ("Ready to Run", "Waiting for Start")
            and (item.get("material_id") or (self._loaded_without_reader() and item.get("material_associated")))
        ]
        if self.isVisible():
            self._pending_runnable = list(runnable)
            self.accept()
            return
        self._starting = True
        try:
            self._run_ready_jobs(runnable)
        finally:
            self._starting = False

    def _wizard(self, job=None, view_only=False, present_slots=None):
        if present_slots is None and isinstance(job, dict):
            present_slots = job.get("cassette_slots") or job.get("slots") or []
        if present_slots is None:
            present_slots = []
        return JobSetupDialog(
            self.recipes,
            job,
            self,
            view_only=view_only,
            material_id_system=self.material_id_system,
            wafer_loaded=False,
            check_cassette_map=self.check_cassette_map,
            wafer_id_system=self.wafer_id_system,
            wafer_id_read_enable=self.wafer_id_read_enable,
            job_run_order=self.job_run_order,
            present_slots=present_slots,
            loaded_slot=None,
        )

    def _drop_job(self, job):
        remove = getattr(self.store, "remove_job", None)
        if callable(remove):
            remove(job.get("id"))
            return
        jobs = getattr(self.store, "jobs", None)
        if isinstance(jobs, list) and job in jobs:
            jobs.remove(job)

    def _start_saved_job(self, job):
        if not isinstance(job, dict):
            return
        if job.get("status") not in ("Ready to Run", "Waiting for Start"):
            return
        if not job.get("material_id") and not self._loaded_without_reader():
            return
        match = next(
            (index for index, item in enumerate(self.visible_jobs) if item.get("id") == job.get("id")),
            None,
        )
        if match is None:
            return
        self.table.selectRow(match)
        self._start()

    def request_cassette_unload(self, port_name):
        name = port_name or "Port 1"
        affected = [
            job for job in self.visible_jobs
            if job.get("status") not in ("Complete", "Cancelled", "Failed")
            and (job.get("cassette") in (name, "", None) or job.get("status") == "Running")
        ]
        if not affected:
            self._mark_port_unloaded(name)
            return "unloaded"
        choice = self._unload_choice()
        if choice == "Cancel":
            return "cancel"
        if choice == "Delete and Unload":
            for job in affected:
                self._drop_job(job)
        else:
            for job in affected:
                if job.get("status") == "Running":
                    job["status"] = "Waiting for Material"
                job["material_associated"] = False
                self.store.save_job(job)
        self._mark_port_unloaded(name)
        self._refresh()
        return "delete" if choice == "Delete and Unload" else "keep"

    def _unload_choice(self):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Inspection Job Queue")
        box.setText(
            "A queued cassette was disturbed, removed, or an unload was requested. "
            "Cancel the action, delete the inspection and unload, or keep the inspection and unload."
        )
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.addButton("Delete and Unload", QMessageBox.DestructiveRole)
        box.addButton("Keep and Unload", QMessageBox.AcceptRole)
        _exec(box)
        clicked = box.clickedButton()
        return clicked.text() if clicked is not None else "Cancel"

    def _mark_port_unloaded(self, name):
        for port in self.ports:
            if port.get("name") == name:
                port["loaded"] = False
                port["material_id"] = ""

    def _confirm_result_file(self, job):
        if not job.get("confirm_result_action"):
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Lot Results File")
        box.setText(
            "A lot results file already exists, or the lot plan no longer matches that file. "
            "Append or Overwrite the lot results file?"
        )
        append = box.addButton("Append", QMessageBox.AcceptRole)
        overwrite = box.addButton("Overwrite", QMessageBox.AcceptRole)
        cancel = box.addButton("Cancel", QMessageBox.RejectRole)
        _exec(box)
        chosen = box.clickedButton()
        if chosen is cancel or chosen is None:
            return False
        action = "Append" if chosen is append else "Overwrite"
        actions = dict(job.get("result_file_actions") or {})
        for recipe_id in list(job.get("inspection_ids") or []) or [job.get("recipe_id")]:
            if recipe_id:
                actions[recipe_id] = action
        job["result_file_actions"] = actions
        job["confirm_result_action"] = False
        return True

    def _expected_map_rejects(self, job):
        if not job.get("use_expected_map"):
            return False
        try:
            expected = {int(slot) for slot in job.get("expected_cassette_map") or []}
            recorded = job.get("cassette_slots")
            source = recorded if recorded else self.present_slots
            present = {int(slot) for slot in source}
        except (TypeError, ValueError):
            return False
        if not present or expected == present:
            return False
        QMessageBox.warning(
            self,
            "Inspection Job Queue",
            "The loaded cassette does not match the Expected Cassette Map. The cassette will be unloaded.",
        )
        name = job.get("cassette") or "Port 1"
        for port in self.ports:
            if port.get("name") == name:
                port["loaded"] = False
                port["material_id"] = ""
        job["status"] = "Waiting for Material"
        self.store.save_job(job)
        self._refresh()
        return True

    def _run_ready_jobs(self, runnable):
        for queued_job in runnable:
            if self._expected_map_rejects(queued_job):
                continue
            if not self._confirm_result_file(queued_job):
                continue
            if self.wafer_on_chuck and not queued_job.get("cassette_slots"):
                queued_job["chuck_wafer_only"] = True
                queued_job["unload_when_complete"] = False
            queued_job["status"] = "Running"
            self.store.save_job(queued_job)
            self._refresh()
            try:
                results = self.run_callback(queued_job) if self.run_callback else []
            except Exception as exc:
                results = [{
                    "status": "Failed",
                    "run_log": [{
                        "time": "",
                        "level": "Error",
                        "message": f"Job failed: {exc}",
                    }],
                }]
            result_statuses = {result.get("status") for result in results or []}
            if "Failed" in result_statuses or "Aborted" in result_statuses:
                queued_job["status"] = "Failed"
            elif "High Defect Abort" in result_statuses:
                queued_job["status"] = "Complete with Errors"
            else:
                queued_job["status"] = "Complete" if results else "Cancelled"
            queued_job["run_log"] = [
                entry
                for result in (results or [])
                for entry in result.get("run_log", [])
            ]
            if queued_job["status"] in ("Failed", "Complete with Errors"):
                queued_job["run_log"].append({
                    "time": "",
                    "level": "Warning",
                    "message": (
                        "An error occurred during this job. "
                        "The next job in the queue will continue. Check the Run Log."
                    ),
                })
            self.store.save_job(queued_job)
            self._refresh()

    def _cancel(self):
        job = self._selected()
        if not job or job.get("status") == "Complete":
            return
        job["status"] = "Cancelled"
        self.store.save_job(job)
        self._refresh()

    def _run_log(self):
        job = self._selected()
        if not job:
            return
        _exec(RunLogDialog(job.get("inspection", "Inspection Job"), job.get("run_log", []), self))

    def _purge(self):
        active = [job for job in self.visible_jobs if job.get("status") == "Running"]
        if active:
            QMessageBox.warning(self, "Inspection Job Queue", "Running jobs cannot be purged.")
            return
        answer = QMessageBox.question(
            self,
            "Purge Inspection Queue",
            "Remove all inspection jobs from the queue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.store.purge_jobs()
        self._refresh()

    def _import(self):
        filename, _selected = QFileDialog.getOpenFileName(
            self, "Import Job", "", "Inspection Job (*.json)"
        )
        if not filename:
            return
        try:
            payload = json.loads(Path(filename).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            QMessageBox.warning(self, "Import Job", str(exc))
            return
        if not isinstance(payload, dict):
            QMessageBox.warning(self, "Import Job", "The job file must contain one inspection job.")
            return
        payload.setdefault("id", uuid4().hex)
        payload.setdefault("status", "Waiting for Material")
        payload.setdefault("remote", False)
        payload.setdefault("material_associated", False)
        payload.setdefault("setup", {})
        self.store.save_job(payload)
        self._refresh()

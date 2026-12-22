from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import os
from pathlib import Path

from ...qt_compat import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QEventLoop,
    QFileDialog,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
)
from ...recipe_store import RecipeStore
from ...widgets import ClassicButton
from ..run_control.models import lot_result_name_limit
from ..results_review.dialogs import SelectLotResultsDialog
from ..results_review.models import import_klarf_text


def wafer_results(parsed):
    """Split the converted lot before saving. Defect IDs can repeat across wafers."""
    records = {wafer: [] for wafer in parsed["wafer_ids"]}
    for defect in parsed["defects"]:
        records[defect["wafer_id"]].append(defect)
    for wafer, defects in records.items():
        yield dict(
            parsed, wafer_id=wafer, wafer_ids=[wafer], slot=parsed["wafer_slots"].get(wafer, ""),
            source_lot_id=parsed["lot_id"], defects=defects, defect_count=len(defects),
            selected_tests=list(dict.fromkeys(d["test"] for d in defects if d.get("test"))),
            review_log=[f"Converted {len(defects)} defects from KLARF for wafer {wafer}."],
        )


class SelectDefectDataDialog(QDialog):
    def __init__(self, attached_data=None, parent=None, *, store=None):
        super().__init__(parent)
        self.store = store or getattr(parent, "recipe_store", None) or RecipeStore()
        self.on_attachment_changed = None
        self.attached_data = dict(attached_data or {})
        self.changed = False
        self.setWindowTitle("Select Defect Data")
        self.resize(330, 355)
        self.setStyleSheet(
            "QDialog { background: #d7d4c9; font-family: Arial; font-size: 10px; }"
            "QPushButton { min-height: 30px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        title = QLabel("Attach defect data for Setup-Review")
        title.setStyleSheet("font-weight: 700;")
        layout.addWidget(title)
        select_lot = ClassicButton("Select Lot", arrow=True)
        select_lot.clicked.connect(self._select_lot)
        layout.addWidget(select_lot)
        import_klarf = ClassicButton("Import KLARF", arrow=True)
        import_klarf.clicked.connect(self._import_klarf)
        layout.addWidget(import_klarf)
        self.detach_button = ClassicButton("Detach Defect Data")
        self.detach_button.clicked.connect(self._detach)
        layout.addWidget(self.detach_button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setFrameStyle(QLabel.Panel | QLabel.Sunken)
        self.status.setMinimumHeight(58)
        layout.addWidget(self.status)
        layout.addStretch(1)
        end = ClassicButton("End")
        end.clicked.connect(self.accept)
        layout.addWidget(end)
        self.commands = (select_lot, import_klarf, self.detach_button, end)
        self._refresh_status()

    @contextmanager
    def _busy(self, message):
        for button in self.commands:
            button.setEnabled(False)
        try:
            self.status.setText(message)
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
            yield
        finally:
            for button in self.commands:
                button.setEnabled(True)
            self._refresh_status()

    def _select_lot(self):
        dialog = SelectLotResultsDialog(
            self.store, getattr(self.parentWidget(), "current_recipe", None), self, attach_only=True
        )
        if dialog.exec() == QDialog.Accepted and dialog.selected_result:
            self._attach(dialog.selected_result)

    def _attach(self, lot):
        if not lot.get("defects"):
            QMessageBox.warning(self, "Select Wafer", "The selected wafer has no defects.")
            return
        with self._busy("Attaching Lot Result..."):
            self.attached_data = {
                key: deepcopy(lot[key]) for key in (
                    "lot_id", "wafer_id", "step", "device", "inspection", "status", "source_format",
                    "inspection_geometry", "selected_tests", "defects", "die_pitch_x", "die_pitch_y",
                    "wafer_diameter_mm", "sample_center_x", "sample_center_y", "die_origin_x", "die_origin_y",
                    "source_path", "source_lot_id", "slot", "wafer_orientation", "defect_record_spec",
                    "source_defect_columns", "class_lookup", "sample_test_plan", "die_image_path", "die_image_paths",
                ) if key in lot
            }
            self.attached_data.update(
                type="Lot Result", name=lot.get("lot_id") or lot.get("inspection", ""),
                source=lot.get("id"), wafer=lot.get("wafer_id", ""), coordinate_space="wafer",
                defect_count=len(lot["defects"]), attached=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
            self.changed = True

    def _import_klarf(self):
        configured = os.environ.get("PUMA_KLARF_DIR") or self.store.get_preferences().get("klarf_dir")
        directory = Path(configured) if configured else self.store.path.parent / "KlarfDir"
        if not configured:
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(self, "Open KLARF", str(exc))
                return
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open KLARF", str(directory), "KLARF Files (*.klarf *.001 *.txt);;All Files (*)",
        )
        if not filename:
            return
        save_dialog = SaveImportedLotResultDialog(Path(filename).stem, self)
        if save_dialog.exec() != QDialog.Accepted:
            return
        name = save_dialog.name_edit.text().strip()
        try:
            with self._busy(f"Converting KLARF to {name}..."):
                text = Path(filename).read_text(encoding="utf-8", errors="replace")
                parsed = import_klarf_text(text, source_path=filename)
                saved = self.store.save_imported_lot(name, list(wafer_results(parsed)))
        except (OSError, ValueError, OverflowError) as exc:
            QMessageBox.warning(self, "Import KLARF", str(exc))
            return
        by_wafer = {record["wafer_id"]: record for record in saved}
        wafer_dialog = SelectImportedWaferDialog(list(by_wafer), self, result=parsed)
        if wafer_dialog.exec() == QDialog.Accepted:
            self._attach(by_wafer[wafer_dialog.selected_wafer])

    def _detach(self):
        if not self.attached_data:
            return
        answer = QMessageBox.question(
            self,
            "Detach Defect Data",
            "Detach the currently attached defect data from this recipe?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.attached_data = {}
            self.changed = True
            self._refresh_status()

    def _refresh_status(self):
        if self.attached_data:
            self.status.setText(
                f"Attached: {self.attached_data.get('name', '')}\n"
                f"Wafer: {self.attached_data.get('wafer_id', '')}    "
                f"Defects: {len(self.attached_data.get('defects', []))}"
            )
        else:
            self.status.setText("No defect data attached.")
        self.detach_button.setEnabled(bool(self.attached_data))
        if self.on_attachment_changed:
            self.on_attachment_changed(self.attached_data)


class SaveImportedLotResultDialog(SelectLotResultsDialog):
    def __init__(self, default_name: str, parent=None):
        store = getattr(parent, "store", None) or RecipeStore()
        super().__init__(store, parent=parent, attach_only=True, save_name=default_name)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    def _open(self, *_args):
        self._accept()

    def _accept(self):
        name = self.name_edit.text().strip()
        limit = lot_result_name_limit(self.store.get_preferences(), self.store.path.with_name("config.xml"))
        if not name:
            error = "Lot Result Name is required."
        elif len(name) > limit:
            error = f"Lot result names can contain at most {limit} characters."
        elif any(str(item.get("lot_id", "")).casefold() == name.casefold()
                 for item in self.store.result_summaries()):
            error = "This Lot Result Name is already in use. Enter a new name."
        else:
            self.accept()
            return
        QMessageBox.warning(self, "Save Lot Results", error)
        self.name_edit.setFocus()


class SelectImportedWaferDialog(QDialog):
    def __init__(self, wafer_ids, parent=None, *, result=None):
        super().__init__(parent)
        self.setWindowTitle("Select Wafer")
        self.resize(820, 480)
        result = result or {}
        self.wafer_ids = list(dict.fromkeys(str(item) for item in wafer_ids if str(item).strip()))
        self.selected_wafer = ""
        self.slots = result.get("wafer_slots") or {}
        self.has_counts = "defects" in result
        layout = QVBoxLayout(self)
        fields = QGridLayout()
        for row, (title, key) in enumerate((
            ("Inspection Name", "inspection"), ("Device ID", "device"), ("Step ID", "step"), ("Slot ID", "slot")
        )):
            fields.addWidget(QLabel(title), row, 0)
            field = QLineEdit(str(result.get(key, "")))
            field.setReadOnly(True)
            fields.addWidget(field, row, 1)
            if key == "slot":
                self.slot_edit = field
        layout.addLayout(fields)
        counts = {wafer: Counter() for wafer in self.wafer_ids}
        for defect in result.get("defects") or []:
            wafer = defect.get("wafer_id") or result.get("wafer_id")
            if wafer in counts:
                counts[wafer][str(defect.get("test") or "")] += 1
        tests = [str(test) for test in result.get("selected_tests", []) if test]
        labels = [f"Test {key}" if key.isdigit() else key for key in tests]
        self.table = QTableWidget(len(self.wafer_ids), 3 + len(tests))
        self.table.setHorizontalHeaderLabels(["Slot No.", "Total", "Wafer ID", *labels])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setMinimumSectionSize(78)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for row, wafer in enumerate(self.wafer_ids):
            bins = counts[wafer]
            values = [self.slots.get(wafer, ""), sum(bins.values()), wafer, *(bins[key] for key in tests)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, column, item)
        self.table.currentCellChanged.connect(self._select_row)
        self.table.cellDoubleClicked.connect(lambda *_: self._accept())
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        ok = QPushButton("OK")
        ok.clicked.connect(self._accept)
        ok.setEnabled(bool(self.wafer_ids))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        if self.wafer_ids:
            self.table.selectRow(next((i for i, key in enumerate(self.wafer_ids) if counts[key]), 0))

    def _select_row(self, row, *_args):
        self.selected_wafer = self.wafer_ids[row] if row >= 0 else ""
        self.slot_edit.setText(str(self.slots.get(self.selected_wafer, "")))

    def _accept(self):
        if not self.selected_wafer:
            return
        if self.has_counts and self.table.item(self.table.currentRow(), 1).text() == "0":
            QMessageBox.warning(self, "Select Wafer", "Select a wafer with defect data.")
            return
        self.accept()

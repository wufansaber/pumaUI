"""Recipe-level NanoPoint design file selection and inspection steps."""

from copy import deepcopy
from pathlib import Path

from ...qt_compat import (
    QAbstractItemView, QColor, QComboBox, QDialog, QFileDialog, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPainter, QPushButton, QRectF, QTableWidget, QTableWidgetItem,
    Qt, QVBoxLayout, QWidget,
)
from ..nanopoint_design import read_npca


def _table(*headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(29)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
    table.setAlternatingRowColors(True)
    return table


def _check(checked, editable=True):
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable |
                  (Qt.ItemIsUserCheckable if editable else Qt.NoItemFlags))
    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return item


def _buttons(dialog, accept, *extra):
    row = QHBoxLayout()
    row.addStretch()
    dialog.ok_button = QPushButton("OK")
    dialog.ok_button.setDefault(True)
    dialog.ok_button.clicked.connect(accept)
    cancel = QPushButton("Cancel")
    cancel.clicked.connect(dialog.reject)
    for button in (*extra, dialog.ok_button, cancel):
        button.setMinimumWidth(104)
        row.addWidget(button)
    row.addStretch()
    return row


class LayoutPreview(QWidget):
    def __init__(self, die_size):
        super().__init__()
        self.die_size = die_size
        self.groups = {}
        self.setMinimumSize(165, 145)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101418"))
        if self.groups:
            width, height = self.die_size
            scale = min((self.width() - 24) / max(1, width), (self.height() - 24) / max(1, height))
            w, h = width * scale, height * scale
            x, y = (self.width() - w) / 2, (self.height() - h) / 2
            painter.setPen(QColor("#dedede"))
            painter.drawRect(QRectF(x, y, w, h))
            for i, group in enumerate(self.groups.values()):
                color = QColor.fromHsv((i * 83 + 54) % 360, 175, 215)
                for left, top, rw, rh in group["areas"]:
                    painter.fillRect(QRectF(x + left*w, y + top*h, rw*w, rh*h), color)
            painter.fillRect(QRectF(x, y + h - 5, 5, 5), QColor("#ff3939"))
        painter.end()


class DesignFileBrowser(QDialog):
    def __init__(self, device, die_size, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Design File Browser")
        self.resize(820, 550)
        self.device = device
        self.records = {}
        self.selected_file = None
        layout = QGridLayout(self)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 2)
        layout.setRowStretch(3, 1)
        layout.setRowStretch(5, 1)
        layout.addWidget(QLabel("Devices"), 0, 0)
        self.devices = QListWidget()
        layout.addWidget(self.devices, 1, 0, 3, 1)
        layout.addWidget(QLabel("Layout Preview"), 4, 0)
        self.preview = LayoutPreview(die_size)
        layout.addWidget(self.preview, 5, 0)
        header = QHBoxLayout()
        header.addWidget(QLabel("Inspection Step"))
        self.step = QComboBox()
        header.addWidget(self.step, 1)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        header.addWidget(browse)
        layout.addLayout(header, 0, 1)
        layout.addWidget(QLabel("NPCA File"), 1, 1)
        self.filename = QLineEdit()
        self.filename.setReadOnly(True)
        layout.addWidget(self.filename, 2, 1)
        self.table = _table("Name", "Version", "Modified")
        self.table.setColumnWidth(1, 80)
        self.table.setColumnWidth(2, 155)
        layout.addWidget(self.table, 3, 1, 3, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message, 6, 0, 1, 2)
        layout.addLayout(_buttons(self, self._accept), 7, 0, 1, 2)
        self.devices.currentTextChanged.connect(self._show_device)
        self.table.currentCellChanged.connect(self._show_file)
        self.step.currentTextChanged.connect(self._preview)
        # Local simulator content is available even before the first attachment.
        from ...demo_content import bundled_demo_root
        for path in (bundled_demo_root() / "design").glob("*.mcarlf"):
            self._load([path])
        self.records.update({item["path"]: item for item in files})
        self._refresh_devices()

    def _browse(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Open NPCA", "", "NPCA Files (*.mcarlf *.rlf *.rdf *.json *.xml)")
        if paths:
            loaded = self._load(paths)
            if loaded:
                self._refresh_devices(loaded[0])
            else:
                self.table.setCurrentCell(-1, -1)
                self._show_file()

    def _load(self, paths):
        loaded = []
        for path in paths:
            try:
                record = read_npca(path)
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Design File Browser", f"{Path(path).name}\n{error}")
                continue
            self.records[record["path"]] = record
            loaded.append(record)
        return loaded

    @staticmethod
    def _device(record):
        return record["device"] or "[Unspecified]"

    def _refresh_devices(self, preferred=None):
        names = sorted({self._device(r) for r in self.records.values()})
        name = self._device(preferred) if preferred else self.device
        self.devices.blockSignals(True)
        self.devices.clear()
        self.devices.addItems(names)
        self.devices.setCurrentRow(names.index(name) if name in names else 0)
        self.devices.blockSignals(False)
        self._show_device(self.devices.currentItem().text() if names else "", preferred)

    def _show_device(self, device, preferred=None):
        self.rows = [r for r in self.records.values() if self._device(r) == device]
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        for row, record in enumerate(self.rows):
            for col, key in enumerate(("name", "version", "modified")):
                cell = QTableWidgetItem(record[key])
                cell.setToolTip(record["path"])
                self.table.setItem(row, col, cell)
        if self.rows:
            self.table.selectRow(self.rows.index(preferred) if preferred else 0)
        self.table.blockSignals(False)
        self._show_file()

    def _show_file(self):
        row = self.table.currentRow()
        record = self.rows[row] if row >= 0 else None
        self.step.clear()
        self.filename.setText(record["path"] if record else "")
        self.filename.setCursorPosition(0)
        self.filename.setToolTip(self.filename.text())
        message = "Click Browse to load an NPCA design file."
        valid = bool(record)
        if record:
            self.step.addItems(list(record["steps"]))
            self.step.setCurrentText(record["step"])
            device = record["device"]
            message = "Select the required inspection step."
            if device and self.device and device.casefold() != self.device.casefold():
                message = f"This file is for {device}. The current recipe uses {self.device}."
                valid = False
            elif not device:
                message = "Device not supplied in this export. Check the file against the current recipe."
        self.message.setText(message)
        self.ok_button.setEnabled(valid)
        self._preview()

    def _preview(self):
        row = self.table.currentRow()
        self.preview.groups = self.rows[row]["steps"].get(self.step.currentText(), {}) if row >= 0 else {}
        self.preview.update()

    def _accept(self):
        if self.ok_button.isEnabled() and self.step.currentText():
            self.selected_file = deepcopy(self.rows[self.table.currentRow()])
            self.selected_file["step"] = self.step.currentText()
            self.accept()


class CareAreaGroupsBrowser(QDialog):
    def __init__(self, record, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Care Area Groups Browser")
        self.resize(440, 465)
        self.record = record
        self.result_groups = {}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter Inspection Step Name"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("New inspection step")
        layout.addWidget(self.name)
        label = QLabel(f"Care Area Groups available for {Path(record['path']).name}")
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addWidget(QLabel("Select Care Area Groups for current Inspection Step"))
        self.groups = QListWidget()
        layout.addWidget(self.groups)
        for step, groups in record["steps"].items():
            if step in record.get("custom_steps", []):
                continue
            for name, group in groups.items():
                item = QListWidgetItem(f"{name}  ({step})")
                item.setData(Qt.UserRole, (step, name))
                active = name in selected and group == record["steps"][record["step"]].get(name)
                item.setCheckState(Qt.Checked if active else Qt.Unchecked)
                self.groups.addItem(item)
        layout.addLayout(_buttons(self, self._accept))

    def _accept(self):
        name = self.name.text().strip()
        if not name or name.casefold() in {s.casefold() for s in self.record["steps"]}:
            QMessageBox.warning(self, self.windowTitle(), "Enter a unique inspection step name.")
            return
        groups = {}
        for i in range(self.groups.count()):
            item = self.groups.item(i)
            if item.checkState() == Qt.Checked:
                step, cag = item.data(Qt.UserRole)
                if cag in groups:
                    QMessageBox.warning(self, self.windowTitle(), f"Select only one definition for {cag}.")
                    return
                groups[cag] = deepcopy(self.record["steps"][step][cag])
        if not groups:
            QMessageBox.warning(self, self.windowTitle(), "Select at least one Care Area Group.")
            return
        self.result_groups = groups
        self.accept()


class NPCASelectionDialog(QDialog):
    REGISTER = 2

    def __init__(self, page):
        super().__init__(page)
        self.setWindowTitle("NP Design Care Area Selection")
        self.resize(830, 690)
        self.page = page
        self.files = deepcopy(page.npca_files)
        self.record = None
        self.selections = {}
        self.existing = {g["name"] for g in page.state["groups"]}
        self.removed = False
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.open_button = QPushButton("Open NPCA...")
        self.open_button.clicked.connect(self._open)
        row.addWidget(self.open_button)
        row.addStretch()
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self._remove)
        row.addWidget(self.remove_button)
        layout.addLayout(row)
        layout.addWidget(QLabel("Available NPCA Files in Recipe"))
        self.table = _table("RLF", "Registration Source", "Registered")
        self.table.setColumnWidth(1, 275)
        self.table.setColumnWidth(2, 116)
        self.table.currentCellChanged.connect(self._select_file)
        layout.addWidget(self.table, 1)
        details = QGridLayout()
        self.filename = QLabel()
        self.used_by = QLabel()
        for i, (key, value) in enumerate((("Selected NPCA", self.filename), ("NPCA Used by", self.used_by))):
            value.setWordWrap(True)
            value.setTextFormat(Qt.PlainText)
            details.addWidget(QLabel(key), i, 0)
            details.addWidget(value, i, 1, 1, 3)
        details.addWidget(QLabel("Inspection Step"), 2, 0)
        self.step = QComboBox()
        self.step.currentTextChanged.connect(self._show_groups)
        details.addWidget(self.step, 2, 1)
        self.custom_button = QPushButton("Custom...")
        self.custom_button.clicked.connect(self._custom)
        details.addWidget(self.custom_button, 2, 2)
        details.setColumnStretch(1, 2)
        details.setColumnStretch(3, 1)
        layout.addLayout(details)
        row = QHBoxLayout()
        row.addWidget(QLabel("Select Care Area Groups"))
        self.toggle_button = QPushButton("Select/Deselect All")
        self.toggle_button.clicked.connect(self._toggle_all)
        row.addWidget(self.toggle_button)
        row.addStretch()
        layout.addLayout(row)
        self.groups = _table("Care Area Groups", "Selected")
        self.groups.itemChanged.connect(self._remember)
        layout.addWidget(self.groups, 1)
        self.register_button = QPushButton("Register NPCA")
        self.register_button.clicked.connect(self._register)
        layout.addLayout(_buttons(self, self._accept, self.register_button))
        self._refresh(0)

    def _sources(self, record):
        sources = {}
        reference = self.page.npca_reference
        if reference:
            sources[reference] = {"reference": reference}
        for item in self.files:
            if item is not record and item["registration_source"] == "Manual" and item["registration"]:
                sources[item["path"]] = item["registration"]
        return sources

    def _refresh(self, row):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.files))
        for i, record in enumerate(self.files):
            cell = QTableWidgetItem(Path(record["path"]).name)
            cell.setToolTip(record["path"])
            self.table.setItem(i, 0, cell)
            source = QComboBox()
            source.addItem("Manual", "Manual")
            for path in self._sources(record):
                source.addItem(Path(path).name, path)
                source.setItemData(source.count() - 1, path, Qt.ToolTipRole)
            key = record["registration_source"]
            if source.findData(key) < 0:
                source.addItem(Path(key).name + " (saved)", key)
            source.setCurrentIndex(source.findData(key))
            source.setToolTip(key)
            source.currentIndexChanged.connect(lambda index, r=i, box=source: self._source_changed(r, box.itemData(index)))
            self.table.setCellWidget(i, 1, source)
            self.table.setItem(i, 2, _check(bool(record["registration"]), editable=False))
        if self.files:
            self.table.selectRow(min(row, len(self.files) - 1))
        self.table.blockSignals(False)
        self._select_file()

    def _select_file(self):
        row = self.table.currentRow()
        self.record = self.files[row] if row >= 0 else None
        for control in (self.remove_button, self.custom_button, self.step, self.toggle_button, self.register_button):
            control.setEnabled(bool(self.record))
        self.ok_button.setEnabled(bool(self.record) or self.removed)
        self.step.blockSignals(True)
        self.step.clear()
        if self.record:
            path = self.record["path"]
            self.filename.setText(Path(path).name)
            self.filename.setToolTip(path)
            users = list(self.page.npca_users.get(path, []))
            if any(g.get("npca_path") == path for g in self.page.state["groups"]):
                users.insert(0, self.page.test_name)
            self.used_by.setText(", ".join(users) or "—")
            self.step.addItems(list(self.record["steps"]))
            self.step.setCurrentText(self.record["step"])
            manual = self.record["registration_source"] == "Manual"
            self.register_button.setEnabled(manual)
            self.register_button.setToolTip("" if manual else "Choose Manual to mark registration sites.")
            self.register_button.setText("Correct Registration..." if self.record["registration"] else "Register NPCA")
        else:
            self.filename.setText("Click Open NPCA to select a design file.")
            self.filename.setToolTip("")
            self.used_by.clear()
        self.step.blockSignals(False)
        self._show_groups(self.step.currentText())

    def _show_groups(self, step):
        self.groups.blockSignals(True)
        self.groups.setRowCount(0)
        if self.record and step:
            self.record["step"] = step
            groups = self.record["steps"][step]
            selected = self.selections.setdefault((self.record["path"], step), set(groups) - self.existing)
            self.groups.setRowCount(len(groups))
            for i, name in enumerate(groups):
                item = QTableWidgetItem(name)
                if name in self.existing:
                    item.setToolTip("A group with this name already exists in the current test.")
                self.groups.setItem(i, 0, item)
                self.groups.setItem(i, 1, _check(name in selected))
        self.groups.blockSignals(False)

    def selected_groups(self):
        return [self.groups.item(i, 0).text() for i in range(self.groups.rowCount())
                if self.groups.item(i, 1).checkState() == Qt.Checked]

    def _remember(self):
        if self.record:
            self.selections[self.record["path"], self.record["step"]] = set(self.selected_groups())

    def _toggle_all(self):
        checked = len(self.selected_groups()) != self.groups.rowCount()
        self.groups.blockSignals(True)
        for i in range(self.groups.rowCount()):
            self.groups.item(i, 1).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.groups.blockSignals(False)
        self._remember()

    def _open(self):
        browser = DesignFileBrowser(self.page.npca_device, self.page.state["die_size_um"], self.files, self)
        if browser.exec() != QDialog.Accepted:
            return
        record = browser.selected_file
        for row, existing in enumerate(self.files):
            if existing["path"] == record["path"]:
                if record["steps"] != existing["steps"]:
                    QMessageBox.warning(self, self.windowTitle(), "Remove the previous version before replacing it.")
                    return
                existing["step"] = record["step"]
                self._refresh(row)
                return
        self.files.append(record)
        self._refresh(len(self.files) - 1)

    def _custom(self):
        browser = CareAreaGroupsBrowser(self.record, self.selected_groups(), self)
        if browser.exec() == QDialog.Accepted:
            name = browser.name.text().strip()
            self.record["steps"][name] = browser.result_groups
            self.record.setdefault("custom_steps", []).append(name)
            self.step.addItem(name)
            self.step.setCurrentText(name)

    def _source_changed(self, row, key):
        record = self.files[row]
        if record["registration_source"] != key:
            record["registration_source"] = key
            record["registration"] = deepcopy(self._sources(record).get(key))
        self._refresh(row)

    def _register(self):
        # Suspend the selector so registration can use the entire Care Areas workspace.
        self.done(self.REGISTER)

    def _remove(self):
        row = self.table.currentRow()
        if QMessageBox.question(
            self, "Remove NPCA", f"Remove {self.filename.text()} from this recipe?\n"
            "Imported groups will retain their current data. The source file will not be deleted.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            path = self.files.pop(row)["path"]
            self.selections = {k: v for k, v in self.selections.items() if k[0] != path}
            self.removed = True
            self._refresh(row)
            if self.record:
                # Removing a file must not import the next row's default selection.
                self.selections[self.record["path"], self.record["step"]] = set()
                self._show_groups(self.record["step"])

    def _accept(self):
        names = self.selected_groups()
        if names and self.record["device"] and self.page.npca_device and (
                self.record["device"].casefold() != self.page.npca_device.casefold()):
            QMessageBox.warning(self, self.windowTitle(), "Select a file for the current recipe device.")
            return
        if not names and not self.removed and not any(
            old["path"] == new["path"] and (old["registration"], old["registration_source"]) !=
            (new["registration"], new["registration_source"])
            for old, new in zip(self.page.npca_files, self.files)
        ):
            QMessageBox.warning(self, self.windowTitle(), "Select at least one Care Area Group.")
            return
        if self.existing.intersection(names):
            QMessageBox.warning(self, self.windowTitle(), "Each group must have a unique name.")
            return
        self.accept()


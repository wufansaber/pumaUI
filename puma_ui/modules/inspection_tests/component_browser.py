"""Local Care Area component selection for the Tests editor."""

from fnmatch import fnmatchcase
from pathlib import Path

from ...qt_compat import (
    QAbstractItemView, QCheckBox, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QStyle, QTableWidget, QTableWidgetItem, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, Qt,
)


class CareAreaComponentBrowser(QWidget):
    """Show the component library, using the import dialog's saved bundle indexes."""

    def __init__(self, bundles, library_path, recipe, on_selection):
        super().__init__()
        self.on_selection = on_selection
        self.library_path = str(library_path)
        self.diameter = (recipe.get("wafer_properties") or {}).get("diameter") or "300 mm"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.latest_production = QCheckBox("Show Latest Production")
        layout.addWidget(self.latest_production, 0, Qt.AlignRight)
        panes = QHBoxLayout()
        panes.setSpacing(6)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(20)
        self.files = QTableWidget(0, 3)
        self.files.setHorizontalHeaderLabels(["Component", "Last Modified", "Approval Code"])
        self.files.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.files.setSelectionMode(QAbstractItemView.SingleSelection)
        self.files.setShowGrid(False)
        self.files.verticalHeader().hide()
        self.files.verticalHeader().setDefaultSectionSize(24)
        header = self.files.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.Stretch)
        panes.addWidget(self.tree, 1)
        panes.addWidget(self.files, 2)
        layout.addLayout(panes, 1)
        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.device_id = QLineEdit()
        self.step_id = QLineEdit()
        self.step_id.setEnabled(False)
        self.recipe_component = QLineEdit("*")
        self.diameter_label = QLabel()
        self.version = QLabel()
        self.path_label = QLineEdit()
        self.path_label.setReadOnly(True)
        self.path_label.setStyleSheet("background: transparent; border: none;")
        for row, label in enumerate(("Device ID:", "Recipe Component:", "Wafer Diameter:", "Path:")):
            form.addWidget(QLabel(label), row, 0, Qt.AlignRight)
        form.addWidget(self.device_id, 0, 1)
        form.addWidget(QLabel("Step ID:"), 0, 2, Qt.AlignRight)
        form.addWidget(self.step_id, 0, 3)
        form.addWidget(self.recipe_component, 1, 1, 1, 3)
        form.addWidget(self.diameter_label, 2, 1)
        form.addWidget(QLabel("Version:"), 2, 2, Qt.AlignRight)
        form.addWidget(self.version, 2, 3)
        form.addWidget(self.path_label, 3, 1, 1, 4)
        form.setColumnStretch(4, 1)
        layout.addLayout(form)

        self.bundles = bundles
        local = QTreeWidgetItem(self.tree, ["Local"])
        local.setIcon(0, self.style().standardIcon(QStyle.SP_ComputerIcon))
        folders = {}
        for bundle in self.bundles.values():
            device = self._device(bundle)
            if device not in folders:
                folder = QTreeWidgetItem(local, [device])
                folder.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon))
                folders[device] = folder
        local.setExpanded(True)
        self.tree.currentItemChanged.connect(self._folder_changed)
        self.files.currentCellChanged.connect(self._select)
        self.latest_production.toggled.connect(self._filter)
        self.device_id.textEdited.connect(self._filter)
        self.recipe_component.textEdited.connect(self._name_edited)
        self.tree.setCurrentItem(folders.get(recipe.get("device")) or local.child(0) or local)

    @staticmethod
    def _device(bundle):
        return str(bundle.get("device") or "Components")

    def _folder_changed(self, folder, previous):
        if folder is not None:
            self.device_id.setText(folder.text(0) if folder.parent() else "")
            self._name_edited("*")

    def _name_edited(self, pattern):
        self.pattern = pattern
        self._filter()

    def _filter(self):
        self.files.blockSignals(True)
        self.files.setRowCount(0)
        self.files.blockSignals(False)
        self._select(-1)
        self.recipe_component.setText(self.pattern)
        device = self.device_id.text().strip().casefold() or "*"
        pattern = self.pattern.strip().casefold() or "*"
        for index, bundle in self.bundles.items():
            name = bundle["filename"]
            approval = bundle.get("approval") or "Engineering"
            if self.latest_production.isChecked() and approval != "Production":
                continue
            if not (fnmatchcase(self._device(bundle).casefold(), device)
                    and fnmatchcase(name.casefold(), pattern)):
                continue
            row = self.files.rowCount()
            self.files.insertRow(row)
            for col, value in enumerate((name, bundle.get("created", ""), approval)):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                item.setData(Qt.UserRole, index)
                self.files.setItem(row, col, item)
            if name.casefold() == pattern:
                self.files.setCurrentCell(row, 0)

    def _select(self, row):
        index = self.files.item(row, 0).data(Qt.UserRole) if row >= 0 else 0
        self.on_selection(index)
        bundle = self.bundles.get(index, {})
        if bundle:
            self.recipe_component.setText(bundle["filename"])
        self.step_id.setText(str(bundle.get("step") or ""))
        self.diameter_label.setText(str(bundle.get("wafer_diameter") or self.diameter))
        self.version.setText(str(bundle.get("version") or "Latest"))
        path = self.library_path
        if bundle:
            path += "  /  " + bundle["filename"]
        self.path_label.setText(path)
        self.path_label.setToolTip(path)

    def external_file(self, path):
        self.files.blockSignals(True)
        self.files.setCurrentCell(-1, -1)
        self.files.blockSignals(False)
        self._select(-1)
        self.recipe_component.setText(Path(path).name)
        self.path_label.setText(path)
        self.path_label.setToolTip(path)

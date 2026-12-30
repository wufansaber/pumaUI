from __future__ import annotations

from copy import deepcopy
from html import escape
from pathlib import Path
import re
import tempfile
from typing import Optional

from ...machine_profile import UI_VERSION
from ...qt_compat import (
    QAbstractItemView,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QDesktopServices,
    QPainter,
    QPen,
    QPixmap,
    QPrintDialog,
    QRadioButton,
    QSize,
    QStyle,
    QTextDocument,
    QTextEdit,
    QUrl,
    QPrinter,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...recipe_store import HISTORY_COLUMNS, HISTORY_NOTICE, RecipeStore, history_rows
from ...widgets import ClassicButton
from ..care_area_components import check_die_size, die_size_um, recipe_die_size_um
from ..run_control.models import maximum_tests_in_recipe
from ..wafer_post_processing import validate_wpp
from .save_inspection_dialog import SaveInspectionDialog


BASE_COMPONENT_NAMES = ["Wafer Layout", "Alignment", "Data Analysis", "Lot Plan"]


def component_names_for_recipe(recipe: dict, *, test_count: int | None = None) -> list[str]:
    count = max(1, int(test_count if test_count is not None else len(recipe.get("tests") or [])))
    names = list(BASE_COMPONENT_NAMES)
    for number in range(1, count + 1):
        names.extend(
            [
                f"Test {number}",
                f"{number}-Care Area",
                f"{number}-Sensitivity",
                f"{number}-Sample Plan",
            ]
        )
    return names


COMPONENT_NAMES = component_names_for_recipe({})


def _reset_imported_care_checks(care, bundle, recipe):
    source_id = bundle.get("source_recipe_id")
    if source_id and recipe.get("id"):
        same_recipe = source_id == recipe["id"]
    else:
        # Bundles saved before source IDs were recorded use the full recipe path.
        same_recipe = bool(bundle.get("source_recipe")) and (
            bundle["source_recipe"], bundle.get("device"), bundle.get("step")
        ) == (recipe.get("inspection"), recipe.get("device"), recipe.get("step"))
    if same_recipe:
        return False
    changed = False
    for index, group in enumerate(care.get("groups") or [], 1):
        # These regions are located by their parent groups or image templates.
        if group.get("derived_operation") or group.get("kind") in {
            "NP Image Care Area", "Horizontal Page Break", "Vertical Page Break"
        }:
            continue
        group.setdefault("name", f"Care Area {index}")
        group.pop("registration", None)
        group.update(imported_component=bundle["filename"], registered=False, verified=False,
                     status="Needs registration and verification")
        changed = True
    return changed


def _test_component_parts(name: str):
    if name.startswith("Test "):
        try:
            return int(name.split()[-1]) - 1, "test"
        except ValueError:
            return None
    for suffix, key in (
        ("-Care Area", "care_areas"),
        ("-Sensitivity", "sensitivity"),
        ("-Sample Plan", "sample_plan"),
    ):
        if name.endswith(suffix):
            try:
                return int(name[: -len(suffix)]) - 1, key
            except ValueError:
                return None
    return None


def component_value(recipe: dict, name: str):
    direct_keys = {
        "Wafer Layout": "wafer_map",
        "Alignment": "alignment",
        "Data Analysis": "wafer_post_processing",
        "Lot Plan": "lot_plan",
    }
    if name in direct_keys:
        return deepcopy(recipe.get(direct_keys[name]) or {})
    parts = _test_component_parts(name)
    if parts is None:
        return None
    index, key = parts
    tests = recipe.get("tests") or []
    if index < 0 or index >= len(tests):
        return None
    test = tests[index]
    return deepcopy(test if key == "test" else test.get(key) or {})


def component_status(recipe: dict, name: str) -> tuple[bool, str]:
    value = component_value(recipe, name)
    if not value:
        return False, "Component is not defined"
    if name == "Wafer Layout":
        ready = bool(value.get("die_pattern_defined")) or (
            recipe.get("wafer_properties") or {}
        ).get("type") == "Blank"
    elif name == "Alignment":
        ready = bool(value.get("sites_defined"))
    elif name == "Data Analysis":
        active_tests = [
            test for test in recipe.get("tests", [])
            if test.get("mode") != "No Test"
        ]
        ready = not validate_wpp(value, len(active_tests))
    elif name == "Lot Plan":
        ready = bool(recipe.get("lot_plan_valid")) or bool(value.get("assignments"))
    else:
        parts = _test_component_parts(name)
        index, key = parts
        test = (recipe.get("tests") or [])[index]
        if key == "test":
            ready = test.get("status") == "Valid"
        elif key == "care_areas":
            ready = bool(value.get("groups"))
        elif key == "sensitivity":
            ready = bool(value.get("regions"))
        else:
            ready = bool(value) and not value.get("validation_errors")
    return ready, "" if ready else "Not valid for Run"


def component_file_name(component_name: str, base_name: str) -> str:
    """Wafer components use the recipe file name. Test components append the test number."""
    parts = _test_component_parts(component_name)
    if parts is None:
        return base_name
    index, _key = parts
    return f"{base_name}{index + 1}"


def component_display_name(component_name: str) -> str:
    if component_name.startswith("Test "):
        return component_name
    for suffix, label in (
        ("-Care Area", "Care Area"),
        ("-Sensitivity", "Sensitivity"),
        ("-Sample Plan", "Sample Plan"),
    ):
        if component_name.endswith(suffix):
            return label
    return component_name


def _dialog_style() -> str:
    # The window tone is per dialog (the callers replace the base colour); every
    # control inside is styled by puma_ui.theme so the dialogs match the shell.
    return """
        QDialog { background: #d8ead4; }
    """


class RecipeGenerationDialog(QDialog):
    def __init__(self, has_recipe: bool, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.action = ""
        self.setWindowTitle("Inspection Recipe Setup")
        self.setFixedSize(280, 390)
        self.setStyleSheet(_dialog_style().replace("#d8ead4", "#d7d4c9"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        title = QLabel("Create or modify an inspection recipe")
        title.setStyleSheet("font-weight: 700;")
        layout.addWidget(title)

        actions = [
            ("New Inspection", "new", True),
            ("Save Copy As...", "copy", has_recipe),
            ("Create Derivative", "derivative", has_recipe),
            ("Import Recipe", "import", True),
            ("Extract Components", "extract", has_recipe),
            ("Insert Components", "insert", has_recipe),
            ("Recipe History", "history", True),
        ]
        for label, action, enabled in actions:
            button = ClassicButton(label, arrow=action in {"import", "extract", "insert"})
            button.setEnabled(enabled)
            button.clicked.connect(lambda checked=False, value=action: self._choose(value))
            layout.addWidget(button)
        layout.addStretch(1)
        close = ClassicButton("End")
        close.clicked.connect(self.reject)
        layout.addWidget(close)

    def _choose(self, action: str):
        self.action = action
        self.accept()


class RecipeStatusInformationDialog(QDialog):
    """Figure 3-130. Reasons a recipe is incomplete, nonoptimal, or valid with warnings."""

    def __init__(self, heading: str, lines: list[str], parent=None):
        super().__init__(parent)
        self.detail_text = heading if not lines else heading + "\n" + "\n".join(lines)
        self.setWindowTitle("Recipe Status Information")
        self.setMinimumWidth(520)
        self.setStyleSheet(
            "QDialog { background: #fff6b8; }"
            "QLabel { background: transparent; color: #16181c; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 12)
        layout.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel(heading)
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700;")
        header.addWidget(title, 1)
        close = QPushButton("X")
        close.setFixedSize(22, 22)
        close.setToolTip("Close")
        close.setStyleSheet(
            "QPushButton { color: #c40000; background: transparent; border: none;"
            " font-weight: 700; min-height: 18px; min-width: 18px; padding: 0; }"
        )
        close.clicked.connect(self.accept)
        header.addWidget(close, alignment=Qt.AlignTop)
        layout.addLayout(header)
        for line in lines:
            bullet = QLabel(f"•  {line}")
            bullet.setWordWrap(True)
            layout.addWidget(bullet)
        layout.addStretch(1)


class OverwriteConfirmationDialog(QDialog):
    """Figure 3-131. Save overwrites the existing inspection recipe. Cancel leaves it."""

    def __init__(self, parent=None, *, target=None):
        super().__init__(parent)
        self.setWindowTitle("Overwrite Confirmation")
        self.setMinimumSize(460, 260)
        self.setStyleSheet("QDialog { background: #e7e4dc; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)
        body = QHBoxLayout()
        body.setSpacing(18)
        picture = QLabel()
        picture.setPixmap(_overwrite_document_pixmap())
        picture.setFixedSize(150, 130)
        body.addWidget(picture, alignment=Qt.AlignTop)
        message = QLabel("Overwrite existing\ninspection recipe?")
        message.setAlignment(Qt.AlignCenter)
        message.setStyleSheet("font-size: 13px;")
        body.addWidget(message, 1)
        layout.addLayout(body, 1)
        if target:
            destination = QLabel()
            destination.setTextFormat(Qt.PlainText)
            destination.setText(" / ".join(target[key] for key in ("device", "step", "inspection")))
            destination.setAlignment(Qt.AlignCenter)
            destination.setWordWrap(True)
            destination.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(destination)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save = QPushButton("Save")
        save.setFixedSize(96, 32)
        save.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedSize(96, 32)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addSpacing(12)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)


def _overwrite_document_pixmap() -> QPixmap:
    pixmap = QPixmap(140, 120)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("#8a8680"), 1))
    painter.setBrush(QColor("#f7f7f5"))
    painter.drawRoundedRect(18, 8, 78, 96, 2, 2)
    painter.setPen(QPen(QColor("#b9b6ae"), 1))
    for offset in range(18, 90, 7):
        painter.drawLine(28, offset, 84, offset)
    painter.setPen(QPen(QColor("#c4a15a"), 2))
    painter.setBrush(QColor("#e6c36a"))
    painter.drawLine(96, 78, 124, 96)
    painter.drawEllipse(112, 88, 16, 10)
    painter.end()
    return pixmap


class InspectionPropertiesDialog(QDialog):
    def __init__(self, recipe: dict, history_callback=None, parent=None):
        super().__init__(parent)
        self.result_values = None
        self.original_name = str(recipe.get("inspection", "New"))
        self.setWindowTitle("Inspection Properties")
        self.setFixedSize(620, 440)
        self.setStyleSheet(_dialog_style().replace("#d8ead4", "#efede2"))

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)

        title = QLabel("Inspection Properties")
        title.setStyleSheet("font-size: 13px; font-weight: 700; text-decoration: underline;")
        root.addWidget(title)

        identity = QFrame()
        identity.setFrameShape(QFrame.StyledPanel)
        form = QGridLayout(identity)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        self.name_edit = QLineEdit(self.original_name)
        self.device_edit = QLineEdit(str(recipe.get("device", "Device1")))
        self.step_edit = QLineEdit(str(recipe.get("step", "Layer1")))
        self.type_combo = QComboBox()
        self.type_combo.addItems(["Normal", "Derivative", "Imported"])
        self.type_combo.setCurrentText(str(recipe.get("recipe_type", "Normal")))
        self.approval_combo = QComboBox()
        self.approval_combo.addItems(["Engineering", "Production", "Development"])
        self.approval_combo.setCurrentText(str(recipe.get("approval", "Engineering")))
        for row, (label, widget) in enumerate([
            ("Recipe Name:", self.name_edit),
            ("Device Name:", self.device_edit),
            ("Layer Name:", self.step_edit),
            ("Recipe Type:", self.type_combo),
            ("Approval:", self.approval_combo),
        ]):
            form.addWidget(QLabel(label), row, 0, alignment=Qt.AlignRight)
            form.addWidget(widget, row, 1)
        root.addWidget(identity)

        details = QGridLayout()
        for row, (label, value) in enumerate([
            ("Creation Time:", recipe.get("date_created", "-")),
            ("Last Modification:", recipe.get("last_modified", "-")),
            ("Software Version:", recipe.get("software_version", UI_VERSION)),
            ("Load/Save Status:", recipe.get("status", "Incomplete")),
        ]):
            details.addWidget(QLabel(label), row, 0, alignment=Qt.AlignRight)
            value_label = QLabel(str(value or "-"))
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            details.addWidget(value_label, row, 1)
        root.addLayout(details)

        footer = QHBoxLayout()
        history = QPushButton("History Log")
        history.setEnabled(history_callback is not None)
        if history_callback is not None:
            history.clicked.connect(history_callback)
        footer.addWidget(history)
        footer.addStretch(1)
        apply_button = QPushButton("Apply")
        apply_button.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(apply_button)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _accept(self):
        name = self.name_edit.text().strip()
        device = self.device_edit.text().strip()
        step = self.step_edit.text().strip()
        if not name or not device or not step:
            QMessageBox.warning(self, "Inspection Properties", "Recipe, Device, and Layer names are required.")
            return
        if name.startswith("_") and name != self.original_name:
            QMessageBox.warning(
                self,
                "Inspection Properties",
                "Recipe names beginning with an underscore are reserved for default files.",
            )
            return
        if len(name) > 80:
            QMessageBox.warning(self, "Inspection Properties", "Recipe names can contain at most 80 characters.")
            return
        self.result_values = {
            "inspection": name,
            "device": device,
            "step": step,
            "recipe_type": self.type_combo.currentText(),
            "approval": self.approval_combo.currentText(),
        }
        self.accept()


IMPORT_RECIPE_SOURCES = (
    {
        "kind": "puma",
        "source_tool": "Puma 9980",
        "origin_tool": "Puma 9980",
        "inspection": "Deep_9980",
        "device": "Device1",
        "step": "Layer1",
    },
    {
        "kind": "brightfield",
        "source_tool": "Brightfield Tool",
        "origin_tool": "Brightfield",
        "inspection": "105_Non_UV",
        "device": "xyz",
        "step": "RLT",
    },
)


def _green_check_image() -> str:
    path = Path(tempfile.gettempdir()) / "puma_ui_green_check.png"
    if not path.exists():
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#1f8a32"), 1))
        painter.setBrush(QColor("#2f9e3f"))
        painter.drawRoundedRect(1, 1, 14, 14, 2, 2)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(4, 8, 7, 12)
        painter.drawLine(7, 12, 12, 4)
        painter.end()
        pixmap.save(str(path), "PNG")
    return path.as_posix()


class ImportRecipeSourceDialog(QDialog):
    """Choose a recipe from another Puma 9980 tool or from a Brightfield tool."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected = None
        self.setWindowTitle("Import Recipe")
        self.setFixedSize(520, 280)
        self.setStyleSheet(_dialog_style().replace("#d8ead4", "#efede2"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        note = QLabel(
            "Select a recipe from another Puma 9980 tool or from a Brightfield tool."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(len(IMPORT_RECIPE_SOURCES), 4)
        self.table.setHorizontalHeaderLabels(["Recipe", "Device", "Layer", "Source"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.doubleClicked.connect(self._accept)
        for row, source in enumerate(IMPORT_RECIPE_SOURCES):
            for column, key in enumerate(("inspection", "device", "step", "source_tool")):
                self.table.setItem(row, column, QTableWidgetItem(source[key]))
        self.table.selectRow(0)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        browse = QPushButton("Browse recipe.json...")
        browse.clicked.connect(self._browse_recipe)
        buttons.addWidget(browse)
        buttons.addStretch(1)
        open_button = QPushButton("Open")
        open_button.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(open_button)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _browse_recipe(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Simulator Recipe", "", "Simulator recipe (recipe.json)")
        if path:
            self.selected = {"kind": "simulator", "path": path}
            self.accept()

    def _accept(self):
        row = self.table.currentRow()
        if row < 0:
            return
        self.selected = dict(IMPORT_RECIPE_SOURCES[row])
        self.accept()


class RecipeImportDialog(QDialog):
    """Brightfield recipe component picker."""

    def __init__(self, parent=None, device="xyz", layer="RLT", recipe="105_Non_UV"):
        super().__init__(parent)
        self.result_values = None
        self.source_tool = "Brightfield Tool"
        self.setWindowTitle("Puma Recipe Import")
        self.setFixedSize(440, 500)
        check_image = _green_check_image()
        self.setStyleSheet(
            "QDialog { background: #efe8d4; color: #111111; font-family: Arial; font-size: 11px; }"
            "QLabel#identityName { min-width: 72px; }"
            "QLineEdit#recipeIdentity { background: transparent; border: none; min-height: 18px; }"
            "QGroupBox { color: #1d4f9c; font-weight: 600; border: 1px solid #9a9a9a;"
            " border-radius: 6px; margin-top: 12px; padding: 12px 8px 8px 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
            "QCheckBox { spacing: 8px; color: #111111; font-weight: 400; }"
            "QCheckBox::indicator { width: 16px; height: 16px; }"
            "QCheckBox::indicator:unchecked { background: white; border: 1px solid #6a6a6a; }"
            f"QCheckBox::indicator:checked {{ image: url({check_image}); }}"
            "QPushButton { background: #f7f7f7; border: 1px solid #7f9db9; border-radius: 3px;"
            " min-height: 32px; padding: 2px 10px; font-weight: 600; }"
            "QPushButton:default { border: 2px solid #3d6ea5; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)

        identity = QGridLayout()
        identity.setHorizontalSpacing(12)
        identity.setVerticalSpacing(4)
        self.device_name = QLineEdit(device)
        self.step_name = QLineEdit(layer)
        self.recipe_name = QLineEdit(recipe)
        for row, (label, widget) in enumerate(
            (("Device:", self.device_name), ("Layer:", self.step_name), ("Recipe:", self.recipe_name))
        ):
            name = QLabel(label)
            name.setObjectName("identityName")
            widget.setObjectName("recipeIdentity")
            identity.addWidget(name, row, 0, alignment=Qt.AlignLeft)
            identity.addWidget(widget, row, 1)
        layout.addLayout(identity)

        self.component_checks = []
        components = QGroupBox("Select Recipe Components:")
        component_row = QHBoxLayout(components)
        component_row.setContentsMargins(12, 16, 12, 10)
        left = QVBoxLayout()
        left.setSpacing(8)
        for name in ("Registration", "Wafer layout", "Data Analysis", "Lot Plan"):
            left.addWidget(self._component_check(name))
        left.addStretch(1)
        tests = QGroupBox("Test Components:")
        test_layout = QVBoxLayout(tests)
        test_layout.setContentsMargins(10, 16, 10, 10)
        test_layout.setSpacing(8)
        self.test_data_check = self._component_check("Test Data")
        self.test_data_check.toggled.connect(self._sync_test_components)
        test_layout.addWidget(self.test_data_check)
        self.care_areas_check = self._component_check("Care Areas")
        self.sample_plan_check = self._component_check("Sample Plan")
        for box in (self.care_areas_check, self.sample_plan_check):
            nested = QHBoxLayout()
            nested.setContentsMargins(22, 0, 0, 0)
            nested.addWidget(box)
            test_layout.addLayout(nested)
        test_layout.addStretch(1)
        component_row.addLayout(left, 1)
        component_row.addWidget(tests, 1)
        layout.addWidget(components, 1)

        buttons = QGridLayout()
        buttons.setHorizontalSpacing(16)
        buttons.setVerticalSpacing(10)
        select_all = QPushButton("Select All Components")
        select_all.clicked.connect(lambda: self._set_components(True))
        unselect_all = QPushButton("Unselect All Components")
        unselect_all.clicked.connect(lambda: self._set_components(False))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        import_button = QPushButton("Import")
        import_button.setDefault(True)
        import_button.clicked.connect(self._accept)
        buttons.addWidget(select_all, 0, 0)
        buttons.addWidget(unselect_all, 0, 1)
        buttons.addWidget(cancel, 1, 0)
        buttons.addWidget(import_button, 1, 1)
        layout.addLayout(buttons)

    def _component_check(self, name: str) -> QCheckBox:
        check = QCheckBox(name)
        check.setChecked(True)
        self.component_checks.append(check)
        return check

    def _set_components(self, checked: bool):
        for box in self.component_checks:
            box.setEnabled(True)
            box.setChecked(checked)
        self._sync_test_components()

    def _sync_test_components(self):
        enabled = self.test_data_check.isChecked()
        for box in (self.care_areas_check, self.sample_plan_check):
            box.setEnabled(enabled)

    def _accept(self):
        if not self.recipe_name.text().strip():
            QMessageBox.warning(self, "Puma Recipe Import", "Recipe Name is required.")
            return
        selected = [
            box.text()
            for box in self.component_checks
            if box.isChecked() and box.isEnabled()
        ]
        if not selected:
            QMessageBox.warning(self, "Puma Recipe Import", "Select at least one recipe component.")
            return
        self.result_values = {
            "inspection": self.recipe_name.text().strip(),
            "device": self.device_name.text().strip() or "xyz",
            "step": self.step_name.text().strip() or "RLT",
            "source_tool": self.source_tool,
            "kind": "brightfield",
            "components": {name: {"imported": True} for name in selected},
        }
        self.accept()


class ExtractComponentDialog(QDialog):
    def __init__(self, store: RecipeStore, recipe: dict, parent=None):
        super().__init__(parent)
        self.store = store
        self.recipe = recipe
        self.extracted_filename = ""
        self.component_names = component_names_for_recipe(recipe)
        self.setWindowTitle("Extract Component")
        self.setFixedSize(690, 560)
        self.setStyleSheet(
            _dialog_style()
            + "QTableWidget { background: #ffffff; gridline-color: #b5b5b5; }"
            + "QTableWidget::item { padding: 2px 6px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 18, 28, 16)

        details = QGridLayout()
        details.setHorizontalSpacing(12)
        details.setVerticalSpacing(2)
        for row, (name, value) in enumerate(
            [
                ("Device:", recipe.get("device", "")),
                ("Layer:", recipe.get("step", "")),
                ("Recipe:", recipe.get("inspection", "")),
            ]
        ):
            details.addWidget(QLabel(name), row, 0)
            details.addWidget(QLabel(value or "-"), row, 1)
        layout.addLayout(details)

        self.table = QTableWidget(len(self.component_names), 3)
        self.table.setHorizontalHeaderLabels(["", "Component Filename", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(True)
        self.checks = []
        for row, component_name in enumerate(self.component_names):
            check = QCheckBox(component_name)
            ready, status = component_status(recipe, component_name)
            check.setChecked(ready)
            check.setEnabled(ready)
            if _test_component_parts(component_name) and not component_name.startswith("Test "):
                check.setStyleSheet("QCheckBox { margin-left: 18px; }")
            self.table.setCellWidget(row, 0, check)
            filename_item = QTableWidgetItem("")
            filename_item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, 1, filename_item)
            status_item = QTableWidgetItem(status)
            status_item.setFlags(Qt.ItemIsEnabled)
            status_item.setBackground(QColor("#e4e4e4"))
            self.table.setItem(row, 2, status_item)
            self.checks.append(check)
        layout.addWidget(self.table, 1)

        file_row = QHBoxLayout()
        file_row.addWidget(QLabel("Component File:"))
        self.filename_combo = QComboBox()
        self.filename_combo.setEditable(True)
        for bundle in store.list_component_bundles():
            self.filename_combo.addItem(bundle.get("filename", ""))
        self.filename_combo.setEditText(recipe.get("inspection", "Recipe"))
        self.filename_edit = self.filename_combo.lineEdit()
        self.filename_edit.setMaxLength(255)
        self.filename_edit.textChanged.connect(self._refresh_component_filenames)
        file_row.addWidget(self.filename_combo, 1)
        layout.addLayout(file_row)
        self._refresh_component_filenames(self.filename_edit.text())

        self.validity_note = QLabel(
            "Part of the recipe is not valid for Run. "
            "Those components are disabled and noted in the Status column."
        )
        self.validity_note.setWordWrap(True)
        self.validity_note.setVisible(any(not box.isEnabled() for box in self.checks))
        layout.addWidget(self.validity_note)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Components:"))
        select_all = QPushButton("Select All")
        select_all.clicked.connect(lambda: self._set_all_checks(True))
        unselect_all = QPushButton("Unselect All")
        unselect_all.clicked.connect(lambda: self._set_all_checks(False))
        controls.addWidget(select_all)
        controls.addWidget(unselect_all)
        controls.addStretch(1)
        layout.addLayout(controls)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        extract = QPushButton("Extract")
        extract.clicked.connect(self._extract)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(extract)
        buttons.addWidget(close)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _set_all_checks(self, checked: bool):
        for box in self.checks:
            if box.isEnabled() or not checked:
                box.setChecked(checked)

    def _refresh_component_filenames(self, text: str):
        base_name = text.strip() or self.recipe.get("inspection", "Recipe")
        for row, name in enumerate(self.component_names):
            item = self.table.item(row, 1)
            if item is not None:
                item.setText(component_file_name(name, base_name))

    def _extract(self):
        filename = self.filename_edit.text().strip()
        if not filename:
            QMessageBox.warning(self, "Extract Component", "Component File is required.")
            return
        if len(filename) > 255:
            QMessageBox.warning(
                self,
                "Extract Component",
                "The component file name can contain at most 255 characters.",
            )
            return
        selected = [box.text() for box in self.checks if box.isChecked() and box.isEnabled()]
        if not selected:
            QMessageBox.warning(self, "Extract Component", "Select at least one component.")
            return
        existing = next(
            (item for item in self.store.list_component_bundles() if item.get("filename") == filename),
            None,
        )
        if existing is not None:
            replaced = "\n".join(
                f'{component_display_name(name)}--"{component_file_name(name, filename)}"'
                for name in selected
            )
            answer = QMessageBox.question(
                self,
                "Puma",
                "The following existing components will be replaced. Do you want to continue?\n\n"
                f"{replaced}",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        source_components = self.recipe.get("components", {})
        components = {}
        for name in selected:
            value = component_value(self.recipe, name)
            components[name] = deepcopy(
                value if value is not None
                else source_components.get(name, {"source": self.recipe.get("inspection", "")})
            )
        bundle = self.store.save_component_bundle(filename, self.recipe, components)
        self.extracted_filename = filename
        if filename not in [
            self.filename_combo.itemText(index) for index in range(self.filename_combo.count())
        ]:
            self.filename_combo.addItem(filename)
        for row, box in enumerate(self.checks):
            if box.isChecked() and box.isEnabled():
                status_item = self.table.item(row, 2)
                status_item.setText("Extraction succeeded")
                status_item.setToolTip(f"{filename} v{bundle['version']}")
                status_item.setBackground(QColor("#ffffff"))
        if any(name in ("Alignment", "Wafer Layout") for name in selected):
            QMessageBox.information(
                self,
                "Extract Component",
                "Alignment and/or Wafer Layout components were extracted. "
                "After these components are imported, adjust the die corner. "
                "An incompatibility can shift the die grid and related data such as Care Areas.",
            )


class OpenRecipeComponentDialog(QDialog):
    """Browse a saved component file for one recipe component type."""

    def __init__(self, store: RecipeStore, component_name: str, recipe: dict, parent=None):
        super().__init__(parent)
        self.store = store
        self.component_name = component_name
        self.recipe = recipe
        self.selected_bundle = None
        label = component_display_name(component_name)
        self.setWindowTitle(f"Open Recipe Component - {label}")
        self.resize(760, 560)
        self.setStyleSheet(
            "QDialog { background: #d9d9d9; color: #111111; font-family: Arial; font-size: 11px; }"
            "QTreeWidget, QListWidget, QLineEdit { background: white; border: 1px solid #8a8a8a; }"
            "QPushButton { min-width: 78px; min-height: 26px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)

        latest_row = QHBoxLayout()
        latest_row.addStretch(1)
        self.latest_production = QCheckBox("Show Latest Production")
        self.latest_production.toggled.connect(self._fill_tree)
        latest_row.addWidget(self.latest_production)
        layout.addLayout(latest_row)

        panes = QHBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(240)
        self.tree.currentItemChanged.connect(self._tree_changed)
        panes.addWidget(self.tree, 1)
        self.files = QListWidget()
        self.files.currentRowChanged.connect(self._file_changed)
        panes.addWidget(self.files, 1)
        layout.addLayout(panes, 1)

        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        self.device_id = QLineEdit(str(recipe.get("device", "")))
        self.step_id = QLineEdit(str(recipe.get("step", "")))
        self.recipe_component = QLineEdit("*")
        form.addWidget(QLabel("Device ID:"), 0, 0, alignment=Qt.AlignRight)
        form.addWidget(self.device_id, 0, 1)
        form.addWidget(QLabel("Step ID:"), 0, 2, alignment=Qt.AlignRight)
        form.addWidget(self.step_id, 0, 3)
        form.addWidget(QLabel("Recipe Component:"), 1, 0, alignment=Qt.AlignRight)
        form.addWidget(self.recipe_component, 1, 1, 1, 3)
        layout.addLayout(form)

        diameter = (recipe.get("wafer_properties") or {}).get("diameter") or "300 mm"
        self.diameter_label = f"Wafer Diameter: {diameter}"
        self.meta = QLabel(self.diameter_label)
        layout.addWidget(self.meta)
        self.path_label = QLabel(f"Component library: {self.store.path}")
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.path_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._bundles = []
        self._fill_tree()

    def _matching_bundles(self):
        bundles = [
            bundle for bundle in self.store.list_component_bundles()
            if self.component_name in (bundle.get("components") or {})
        ]
        if self.latest_production.isChecked() and bundles:
            bundles = sorted(bundles, key=lambda item: item.get("created", ""))[-1:]
        return bundles

    def _fill_tree(self):
        self.tree.clear()
        self.files.clear()
        self.recipe_component.setText("*")
        self._bundles = self._matching_bundles()
        computer = self.style().standardIcon(QStyle.SP_ComputerIcon)
        folder_icon = self.style().standardIcon(QStyle.SP_DirIcon)
        local = QTreeWidgetItem(["Local"])
        local.setIcon(0, computer)
        local.setExpanded(True)
        grouped = {}
        for bundle in self._bundles:
            device = bundle.get("device") or self.device_id.text() or "Components"
            grouped.setdefault(device, []).append(bundle)
        for device, bundles in grouped.items():
            folder = QTreeWidgetItem([str(device)])
            folder.setIcon(0, folder_icon)
            folder.setData(0, Qt.UserRole, [item.get("filename", "") for item in bundles])
            local.addChild(folder)
        rds = QTreeWidgetItem(["RDS"])
        rds.setIcon(0, computer)
        self.tree.addTopLevelItem(local)
        self.tree.addTopLevelItem(rds)
        if local.childCount():
            self.tree.setCurrentItem(local.child(0))

    def _tree_changed(self, current, _previous):
        self.meta.setText(self.diameter_label)
        self.files.clear()
        self.recipe_component.setText("*")
        if current is None:
            return
        filenames = current.data(0, Qt.UserRole) or []
        for filename in filenames:
            self.files.addItem(str(filename))

    def _file_changed(self, row: int):
        if row < 0:
            return
        filename = self.files.item(row).text()
        self.recipe_component.setText(filename)
        bundle = next(item for item in self._bundles if item["filename"] == filename)
        self.meta.setText(
            f"{self.diameter_label}      Version: {bundle.get('version', 1)}"
            f"      Source: {bundle.get('source_recipe', '')}"
        )

    def _accept(self):
        filename = self.recipe_component.text().strip()
        bundle = next((item for item in self._bundles if item.get("filename") == filename), None)
        if bundle is None:
            QMessageBox.warning(self, self.windowTitle(), "Select a component file.")
            return
        self.selected_bundle = bundle
        self.accept()


class _ComponentFilenameField(QWidget):
    def __init__(self, combo: QComboBox, browse, select_row):
        super().__init__()
        self.combo = combo
        self.browse = browse
        self.select_row = select_row
        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(2)
        self.display = QLineEdit()
        self.display.setReadOnly(True)
        self.display.setStyleSheet("QLineEdit { background: white; border: none; }")
        self.display.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.arrow = QPushButton()
        self.arrow.setFixedSize(18, 18)
        self.arrow.setIcon(self.style().standardIcon(QStyle.SP_ArrowDown))
        self.arrow.setToolTip("Open Recipe Component")
        self.arrow.setVisible(False)
        self.arrow.clicked.connect(browse)
        layout.addWidget(self.display, 1)
        layout.addWidget(self.arrow, 0, Qt.AlignTop)
        combo.currentIndexChanged.connect(self.sync_display)
        self.sync_display()

    def sync_display(self):
        bundle = self.combo.currentData()
        if not bundle:
            self.display.clear()
            self.setToolTip("")
            return
        device = bundle.get("device") or ""
        step = bundle.get("step") or ""
        location = f"{device}\\{step}\\" if device or step else ""
        self.display.setText(f"[L] {location}{bundle['filename']} (v{bundle.get('version', 1)})")
        self.setToolTip(self.display.text())

    def set_arrow_visible(self, visible: bool):
        self.arrow.setVisible(bool(visible))

    def mousePressEvent(self, event):
        self.select_row()
        super().mousePressEvent(event)


class InsertComponentDialog(QDialog):
    def __init__(self, store: RecipeStore, recipe: dict, parent=None):
        super().__init__(parent)
        self.store = store
        self.recipe = recipe
        self.result_recipe = None
        self._listed_tests: list[int] = []
        self.filename_fields = []
        self.setWindowTitle("Insert Component")
        self.setFixedSize(720, 610)
        self.setStyleSheet(
            _dialog_style().replace("#d8ead4", "#efe6d2")
            + "QTableWidget { background: #efe6d2; gridline-color: #b7b7b7; }"
            + "QHeaderView::section { background: #efe6d2; font-weight: 700; border: 1px solid #b7b7b7; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)

        details = QGridLayout()
        for row, (name, value) in enumerate(
            [
                ("Device:", recipe.get("device", "")),
                ("Layer:", recipe.get("step", "")),
                ("Recipe:", recipe.get("inspection", "")),
            ]
        ):
            details.addWidget(QLabel(name), row, 0)
            details.addWidget(QLabel(value), row, 1)
        layout.addLayout(details)

        add_frame = QFrame()
        add_frame.setFrameShape(QFrame.Box)
        add_row = QHBoxLayout(add_frame)
        add_row.setContentsMargins(6, 6, 6, 6)
        add_test = QPushButton("Add Test")
        add_test.clicked.connect(self._add_test)
        self.test_count = QSpinBox()
        self.maximum_tests = maximum_tests_in_recipe(store)
        self.test_count.setRange(1, max(self.maximum_tests, len(recipe.get("tests") or [])))
        self.test_count.setValue(1)
        add_row.addWidget(add_test)
        add_row.addWidget(self.test_count)
        add_row.addStretch(1)
        add_wrap = QHBoxLayout()
        add_wrap.addWidget(add_frame)
        add_wrap.addStretch(1)
        layout.addLayout(add_wrap)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", "Component Filename", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.currentCellChanged.connect(
            lambda row, _column, _previous, _previous_column: self._show_filename_arrow(row)
        )
        self.component_combos = []
        self._populate_component_rows()
        layout.addWidget(self.table, 1)

        layout.addWidget(QLabel("Inspection Status:"))
        self.status = QLabel("")
        self.status.setFrameShape(QFrame.Panel)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(78)
        self.status.setStyleSheet("QLabel { background: white; border: 1px solid #8a8a8a; }")
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        insert = QPushButton("Insert")
        insert.clicked.connect(self._insert)
        close = QPushButton("Close")
        close.clicked.connect(self._close)
        buttons.addWidget(insert)
        buttons.addWidget(close)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _add_test(self):
        number = self.test_count.value()
        if number not in self._listed_tests:
            self._listed_tests.append(number)
        self.test_count.setValue(min(self.test_count.maximum(), number + 1))
        self._populate_component_rows()

    def _close(self):
        if self.result_recipe is not None:
            self.accept()
        else:
            self.reject()

    def _component_names(self) -> list[str]:
        names = list(BASE_COMPONENT_NAMES)
        for number in self._listed_tests:
            names.extend(
                [
                    f"Test {number}",
                    f"{number}-Care Area",
                    f"{number}-Sensitivity",
                    f"{number}-Sample Plan",
                ]
            )
        return names

    def _populate_component_rows(self):
        selected = {}
        for row, combo in enumerate(getattr(self, "component_combos", [])):
            item = self.table.item(row, 0)
            bundle = combo.currentData()
            if item is not None and bundle:
                selected[item.text()] = bundle.get("filename", "")
        names = self._component_names()
        bundles = self.store.list_component_bundles()
        self.table.setRowCount(len(names))
        self.component_combos = []
        self.filename_fields = []
        for row, name in enumerate(names):
            name_item = QTableWidgetItem(name)
            name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(row, 0, name_item)
            combo = QComboBox(self)
            combo.hide()
            combo.addItem("", None)
            for bundle in bundles:
                if name in bundle.get("components", {}):
                    combo.addItem(bundle.get("filename", ""), bundle)
            if selected.get(name):
                combo.setCurrentText(selected[name])
            field = _ComponentFilenameField(
                combo,
                lambda _checked=False, active_row=row: self._browse_component(active_row),
                lambda active_row=row: self._select_filename_row(active_row),
            )
            self.table.setCellWidget(row, 1, field)
            status_item = QTableWidgetItem("")
            status_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            status_item.setBackground(QColor("#d0d0d0"))
            self.table.setItem(row, 2, status_item)
            self.component_combos.append(combo)
            self.filename_fields.append(field)
        self.table.clearSelection()
        self._show_filename_arrow(-1)

    def _select_filename_row(self, row: int):
        self._show_filename_arrow(row)

    def _show_filename_arrow(self, row: int):
        for index, field in enumerate(self.filename_fields):
            field.set_arrow_visible(index == row)

    def _browse_component(self, row: int):
        name_item = self.table.item(row, 0)
        if name_item is None:
            return
        dialog = OpenRecipeComponentDialog(self.store, name_item.text(), self.recipe, self)
        if dialog.exec() != QDialog.Accepted or dialog.selected_bundle is None:
            return
        filename = dialog.selected_bundle.get("filename", "")
        combo = self.component_combos[row]
        index = combo.findText(filename)
        if index < 0:
            combo.addItem(filename, dialog.selected_bundle)
            index = combo.findText(filename)
        combo.setCurrentIndex(index)
        self.filename_fields[row].sync_display()

    def _update_instruction_status(self):
        self.status.setText("")

    def _update_component_status(self, row: int):
        if row < len(self.filename_fields):
            self.filename_fields[row].sync_display()

    def _insert(self):
        updated = deepcopy(self.result_recipe or self.recipe)
        components = deepcopy(updated.get("components", {}))
        versions = updated.setdefault("component_versions", {})
        blank = (updated.get("wafer_properties") or {}).get("type") == "Blank"
        tests = list(updated.get("tests", []))
        selected_count = 0
        geometry_changed = False
        for row, combo in enumerate(self.component_combos):
            bundle = combo.currentData()
            if not bundle:
                continue
            component_name = self.table.item(row, 0).text()
            value = bundle.get("components", {}).get(component_name)
            if value is None:
                self.table.item(row, 2).setText("Component is not compatible")
                continue
            value = deepcopy(value)
            direct_keys = {
                "Wafer Layout": "wafer_map",
                "Alignment": "alignment",
                "Data Analysis": "wafer_post_processing",
                "Lot Plan": "lot_plan",
            }
            if component_name in direct_keys:
                key = direct_keys[component_name]
                if component_name in {"Wafer Layout", "Alignment"} and updated.get(key) != value:
                    geometry_changed = True
                if key == "wafer_map" and (updated.get(key) or {}).get("die_corner_adjustment_required"):
                    geometry_changed = True
                updated[key] = value
            else:
                parts = _test_component_parts(component_name)
                if parts is None:
                    self.table.item(row, 2).setText("Component is not compatible")
                    continue
                index, key = parts
                creating = index >= len(tests) or tests[index].get("mode") == "No Test"
                if creating and sum(t.get("mode") != "No Test" for t in tests) >= self.maximum_tests:
                    self.table.item(row, 2).setText(f"Maximum tests per recipe: {self.maximum_tests}")
                    continue
                if key == "test" and value.get("mode") == "Test" and not blank:
                    self.table.item(row, 2).setText("Test mode requires a Blank wafer")
                    continue
                care = value if key == "care_areas" else value.get("care_areas") if key == "test" else None
                if care:
                    if care.get("groups") and care.get("coordinate_space", "die") != ("wafer" if blank else "die"):
                        self.table.item(row, 2).setText("Care Area wafer type mismatch")
                        continue
                    if care.get("groups") and not blank:
                        try:
                            target = recipe_die_size_um(updated, tests[index] if index < len(tests) else None)
                            if check_die_size(die_size_um(care), target):
                                care["die_size_um"] = list(target)
                        except ValueError as error:
                            status = self.table.item(row, 2)
                            status.setText(str(error))
                            status.setToolTip(str(error))
                            continue
                    care.pop("setup_review_defects", None)
                    care.pop("setup_review_filtered", None)
                    if _reset_imported_care_checks(care, bundle, updated) and key == "test":
                        value.update(status="Incomplete", light_trained=False)
                        value.setdefault("light_training", {})["trained"] = False
                while len(tests) <= index:
                    tests.append({"name": f"Test {len(tests) + 1}", "mode": "No Test", "status": "Undefined"})
                if key == "test":
                    tests[index] = value
                    for suffix in ("Care Area", "Sensitivity", "Sample Plan"):
                        versions.pop(f"{index+1}-{suffix}", None)
                        components.pop(f"{index+1}-{suffix}", None)
                else:
                    if creating:
                        tests[index]["mode"] = "Test" if blank else "Random"
                    tests[index][key] = value
                    tests[index]["status"] = "Incomplete"
                    if key == "care_areas":
                        tests[index]["light_trained"] = False
                        tests[index].setdefault("light_training", {})["trained"] = False
                updated["test_setup_valid"] = False
            components[component_name] = deepcopy(value)
            versions[component_name] = {
                "id": bundle.get("id", ""),
                "filename": bundle["filename"],
                "version": bundle.get("version", 1),
                "source_recipe": bundle.get("source_recipe", ""),
                "created": bundle.get("created", ""),
            }
            status_item = self.table.item(row, 2)
            status_item.setText("Insertion succeeded")
            status_item.setToolTip(f"{bundle['filename']} v{bundle.get('version', 1)}")
            status_item.setBackground(QColor("#d0d0d0"))
            selected_count += 1
        if selected_count == 0:
            if any(combo.currentData() for combo in self.component_combos):
                self.status.setText("The selected components are not valid for insertion.")
            else:
                QMessageBox.warning(self, "Insert Component", "Select at least one component file.")
            return
        updated["components"] = components
        updated["tests"] = tests
        if geometry_changed and not blank:
            wafer_map = dict(updated.get("wafer_map", {}))
            wafer_map["die_corner_adjustment_required"] = True
            updated["wafer_map"] = wafer_map
        updated["dirty"] = True
        updated["status"] = "Incomplete"
        updated["state"] = (
            "Inserted Alignment/Wafer Layout components. The die grid and Care Areas can shift. "
            "Adjust Die Corner before running. Review Load/Save Status and save the recipe."
            if geometry_changed and not blank
            else "Recipe components inserted. Review Load/Save Status and save the recipe."
        )
        self.result_recipe = updated
        self.status.setText(updated["state"])


class RecipeHistoryDialog(QDialog):
    """Display and print the same chronological snapshot, even after another save."""

    def __init__(self, store: RecipeStore, inspection: str = "", parent=None, *, recipe=None):
        super().__init__(parent)
        entries = store.recipe_history(recipe) if recipe is not None else store.history(inspection)
        self.rows = list(history_rows(entries))
        self.inspection = (recipe or {}).get("inspection") or inspection or "All Inspections"
        self.setWindowTitle(f"Recipe History for {self.inspection}")
        self.resize(1140, 570)
        self.setMinimumSize(680, 340)
        self.setStyleSheet(
            "QDialog { background: #ece9d8; }"
            "QFrame#historyPaper { background: white; border: 1px solid #96958a; }"
            "QLabel, QTableWidget, QHeaderView::section { background: white; color: #181818; }"
            "QTableWidget { border: none; selection-background-color: #dce9f7; selection-color: black; }"
            "QHeaderView::section { border: none; border-bottom: 1px solid #333; padding: 6px; }"
            "QTableWidget::item { padding: 6px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        paper = QFrame()
        paper.setObjectName("historyPaper")
        body = QVBoxLayout(paper)
        body.setContentsMargins(12, 12, 12, 10)
        notice = QLabel(HISTORY_NOTICE)
        notice.setStyleSheet("font-weight: bold;")
        body.addWidget(notice)
        self.context = self.inspection
        if recipe is not None:
            self.context += f"    Device: {recipe.get('device', '')}    Step: {recipe.get('step', '')}"
        caption = QLabel(f"{self.context}    Records: {len(self.rows)}")
        caption.setTextFormat(Qt.PlainText)
        caption.setWordWrap(True)
        caption.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(caption)

        self.table = QTableWidget(len(self.rows), len(HISTORY_COLUMNS))
        self.table.setHorizontalHeaderLabels(HISTORY_COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for row, values in enumerate(self.rows):
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.table.ensurePolished()
        self.table.resizeColumnsToContents()
        comment = len(HISTORY_COLUMNS) - 1
        for column in range(comment):
            self.table.setColumnWidth(column, self.table.columnWidth(column) + 20)
        self.table.setColumnWidth(comment, 270)
        header.setStretchLastSection(True)
        header.sectionResized.connect(self._resize_comments)
        self.table.resizeRowsToContents()
        body.addWidget(self.table, 1)
        if not self.rows:
            body.addWidget(QLabel("No recorded history for this inspection."))
        layout.addWidget(paper, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.print_button = QPushButton("Print")
        self.print_button.setFixedSize(100, 30)
        self.print_button.clicked.connect(self._print_history)
        buttons.addWidget(self.print_button)
        buttons.addSpacing(12)
        ok = QPushButton("OK")
        ok.setFixedSize(100, 30)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _resize_comments(self, column, old_size, new_size):
        if column == self.table.columnCount() - 1:
            self.table.resizeRowsToContents()

    def _history_document(self):
        # Flow each entry onto as many pages as needed, including multiline comments.
        document = QTextDocument()
        document.setDefaultStyleSheet(
            "body { font-family: Arial; font-size: 10pt; }"
            "h2 { font-size: 14pt; } p { margin: 3pt 0; }"
            ".comment { white-space: pre-wrap; margin: 0; }"
        )
        parts = [
            f"<h2>{escape(self.windowTitle())}</h2>",
            f"<p>{HISTORY_NOTICE}</p>",
            f"<p>{escape(self.context)} &nbsp; Records: {len(self.rows)}</p>",
        ]
        for values in self.rows:
            fields = [f"<b>{label}</b> {escape(str(value))}"
                      for label, value in zip(HISTORY_COLUMNS, values)]
            parts.append("<hr><p>" + " &nbsp; ".join(fields[:4]) + "</p>")
            parts.append("<p>" + " &nbsp; ".join(fields[4:8]) + "</p>")
            for line in fields[8].split("\n"):
                parts.append(f"<p class='comment'>{line or '&nbsp;'}</p>")
        document.setHtml("".join(parts))
        return document

    def _print_history(self):
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(self.windowTitle())
        dialog = QPrintDialog(printer, self)
        if dialog.exec() == QDialog.Accepted:
            self._history_document().print_(printer)

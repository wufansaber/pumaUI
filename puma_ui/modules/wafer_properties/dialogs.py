from __future__ import annotations

from copy import deepcopy
from typing import Optional

from ...qt_compat import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...widgets import ClassicButton, SubmenuButtonRow


DEFAULT_WAFER_PROPERTIES = {
    "orientation": "Down (180 deg.)",
    "type": "Patterned",
    "laser_power_sensitive": True,
    "laser_power_factor": "0.03500",
    "layer": "_KT_Low_Power [ 0.03500 ]",
    "dark_wafer_auto_focus": True,
    "wafer_darkness_level": "Dark",
    "layer_types": [
        {"name": "_KT_Low_Power", "laser_power_limit": 0.035},
        {"name": "9000 Power Limit", "laser_power_limit": 0.121},
        {"name": "9000 Dose Limit", "laser_power_limit": 0.242},
    ],
}

ORIENTATION_CHOICES = (
    "Up (0 deg.)",
    "Right (90 deg.)",
    "Down (180 deg.)",
    "Left (270 deg.)",
)


def canonical_orientation(value) -> str:
    """Orientation combo text. Short labels such as Down or DOWN map to it."""
    text = str(value or "").strip()
    for choice in ORIENTATION_CHOICES:
        if text == choice:
            return choice
    lowered = text.lower()
    if "270" in lowered or lowered.startswith("left"):
        return "Left (270 deg.)"
    if "90" in lowered or lowered.startswith("right"):
        return "Right (90 deg.)"
    if "180" in lowered or "down" in lowered:
        return "Down (180 deg.)"
    if lowered.startswith("up") or lowered in {"0", "0 deg", "0 deg.", "0°"}:
        return "Up (0 deg.)"
    return "Down (180 deg.)"


def canonical_laser_factor(value) -> str:
    try:
        return f"{float(value):.5f}"
    except (TypeError, ValueError):
        return "0.03500"


def canonical_darkness(value) -> str:
    """Slider label. Legacy Level 1 / 0 means Dark; Level 2 / 100 means Darkest."""
    text = str(value if value is not None else "").strip().lower()
    if text in {"darkest", "level 2", "2", "100"}:
        return "Darkest"
    if text in {"", "dark", "level 1", "1", "0", "none"}:
        return "Dark"
    try:
        return "Darkest" if float(value) >= 50 else "Dark"
    except (TypeError, ValueError):
        return "Dark"


def layer_display_text(layer) -> str:
    """Combo text for a layer. A missing power limit keeps the name alone."""
    record = layer if isinstance(layer, dict) else {}
    name = str(record.get("name", "")).strip()
    limit = record.get("laser_power_limit")
    if limit in (None, ""):
        return name or "-"
    try:
        return f"{name} [ {float(limit):.5f} ]"
    except (TypeError, ValueError):
        return name or "-"


def canonical_layer(value, layer_types) -> str:
    """Combo text for a stored layer. Unknown layers keep their recipe text."""
    text = str("-" if value in (None, "") else value).strip() or "-"
    if text == "-":
        return "-"
    name = text.split(" [", 1)[0].strip()
    for layer in layer_types or []:
        if str(layer.get("name", "")).strip() == name:
            try:
                return layer_display_text(layer)
            except (KeyError, TypeError, ValueError):
                return text
    return text


def normalize_wafer_properties(properties=None) -> dict:
    """Recipe wafer properties in the same words the Wafer Properties dialog shows.

    Missing keys keep the overview defaults. Passing None returns the dialog
    defaults used when the dialog is opened on its own.
    """
    if properties is None:
        return deepcopy(DEFAULT_WAFER_PROPERTIES)
    source = deepcopy(properties) if isinstance(properties, dict) else {}
    source.pop("orientation_changed", None)
    source.pop("type_changed", None)
    layers = deepcopy(source.get("layer_types") or DEFAULT_WAFER_PROPERTIES["layer_types"])
    if "laser_power_sensitive" in source:
        sensitive = bool(source.get("laser_power_sensitive"))
    else:
        sensitive = True
    if "dark_wafer_auto_focus" in source:
        dark = bool(source.get("dark_wafer_auto_focus"))
    else:
        dark = False
    result = source
    result.update(
        {
            "orientation": canonical_orientation(source.get("orientation", "Down (180 deg.)")),
            "type": "Blank" if str(source.get("type", "Patterned")).strip().lower() == "blank" else "Patterned",
            "laser_power_sensitive": sensitive,
            "laser_power_factor": canonical_laser_factor(source.get("laser_power_factor", "0.03500")),
            "dark_wafer_auto_focus": dark,
            "wafer_darkness_level": canonical_darkness(source.get("wafer_darkness_level", "Dark")),
            "layer_types": layers,
            "layer": canonical_layer(source.get("layer", "-"), layers),
        }
    )
    return result


class WaferMenuDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Wafer")
        self.setFixedWidth(148)
        self.open_wafer_properties = False
        self.open_alignment = False
        self.open_wafer_map = False
        self.open_select_defect_data = False
        self.setStyleSheet(
            """
            QDialog {
                background: #cfcbc2;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 14, 6, 12)
        layout.setSpacing(8)

        for label, arrow, handler in (
            ("Wafer\nProperties", False, self._accept_properties),
            ("Alignment", True, self._accept_alignment),
            ("Wafer Map", True, self._accept_wafer_map),
            ("Select Defect\nData", True, self._accept_select_defect_data),
        ):
            button = ClassicButton(label)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(handler)
            layout.addWidget(SubmenuButtonRow(button, arrow))
        layout.addStretch(1)

    def _accept_properties(self):
        self.open_wafer_properties = True
        self.accept()

    def _accept_alignment(self):
        self.open_alignment = True
        self.accept()

    def _accept_wafer_map(self):
        self.open_wafer_map = True
        self.accept()

    def _accept_select_defect_data(self):
        self.open_select_defect_data = True
        self.accept()


class WaferPropertiesDialog(QDialog):
    def __init__(self, properties=None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Wafer Properties")
        self.properties = normalize_wafer_properties(
            None if properties is None else properties
        )
        self.result_properties = None
        self._original_orientation = self.properties["orientation"]
        self._original_type = self.properties["type"]
        self._laser_scale = 10000000
        self._laser_min = 0.0023455
        self._laser_max = 3.8278574
        self._last_laser_factor = self._laser_min
        self.setFixedSize(560, 640)
        self._build_ui()
        self._load_properties()
        self._update_enabled_state()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #d0ccc2;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QComboBox, QLineEdit {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 24px;
            }
            QSlider#laserPowerSlider::groove:horizontal {
                height: 16px;
                background: #ed1c24;
                border: 1px solid #7b7b7b;
            }
            QSlider#laserPowerSlider::handle:horizontal {
                width: 12px;
                margin: -4px 0;
                background: #f1f1f1;
                border: 1px solid #777777;
            }
            QSlider#laserPowerSlider::sub-page:horizontal {
                background: #ed1c24;
            }
            QSlider#laserPowerSlider::add-page:horizontal {
                background: #ed1c24;
            }
            QSlider#darkLevelSlider::groove:horizontal {
                height: 4px;
                background: #777777;
                border: 1px solid #b8b8b8;
            }
            QSlider#darkLevelSlider::handle:horizontal {
                width: 12px;
                height: 18px;
                margin: -8px 0;
                background: #e8e8e8;
                border: 1px solid #777777;
            }
            QPushButton {
                background: #e7e5dc;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 10px;
            }
            QFrame#groupBox {
                border: 1px solid #8f8b82;
                background: #d0ccc2;
            }
            QLabel#groupTitle {
                background: #d0ccc2;
                padding: 0 4px;
            }
            """
        )

        main = QVBoxLayout(self)
        main.setContentsMargins(22, 24, 22, 18)
        main.setSpacing(16)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setColumnStretch(0, 1)
        form.setColumnStretch(1, 1)

        form.addWidget(QLabel("Orientation:"), 0, 0, alignment=Qt.AlignRight)
        self.orientation_combo = QComboBox()
        self.orientation_combo.addItems(["Up (0 deg.)", "Right (90 deg.)", "Down (180 deg.)", "Left (270 deg.)"])
        form.addWidget(self.orientation_combo, 0, 1)

        form.addWidget(QLabel("Type:"), 1, 0, alignment=Qt.AlignRight)
        self.type_combo = QComboBox()
        self.type_combo.addItems(["Patterned", "Blank"])
        form.addWidget(self.type_combo, 1, 1)
        main.addLayout(form)
        main.addSpacing(28)

        main.addWidget(self._laser_power_group())
        main.addWidget(self._dark_wafer_group())
        main.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedSize(94, 30)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedSize(94, 30)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addSpacing(42)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        main.addLayout(buttons)

    def _laser_power_group(self) -> QWidget:
        group = QFrame()
        group.setObjectName("groupBox")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 4, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.laser_power_sensitive = QCheckBox("Laser Power Sensitive")
        self.laser_power_sensitive.toggled.connect(self._update_enabled_state)
        header.addWidget(self.laser_power_sensitive)
        header.addStretch(1)
        layout.addLayout(header)

        row = QGridLayout()
        row.setHorizontalSpacing(10)
        row.setVerticalSpacing(4)
        row.addWidget(QLabel("Laser Power Factor:"), 0, 0)
        self.laser_power_slider = QSlider(Qt.Horizontal)
        self.laser_power_slider.setObjectName("laserPowerSlider")
        self.laser_power_slider.setFixedSize(190, 22)
        self.laser_power_slider.setRange(
            int(self._laser_min * self._laser_scale),
            int(self._laser_max * self._laser_scale),
        )
        self.laser_power_slider.valueChanged.connect(self._laser_slider_changed)
        row.addWidget(self.laser_power_slider, 1, 0)
        row.addWidget(QLabel("Current Setting:"), 0, 1)
        self.laser_power_factor = QLineEdit()
        self.laser_power_factor.setFixedWidth(120)
        self.laser_power_factor.editingFinished.connect(self._laser_text_changed)
        row.addWidget(self.laser_power_factor, 1, 1)
        row.addWidget(QLabel("J/cm^2"), 1, 2)
        layout.addLayout(row)

        layout.addWidget(QLabel("Selecting new Layer:"))
        layer_row = QGridLayout()
        layer_row.setHorizontalSpacing(6)
        layer_row.addWidget(QLabel("Layer [ Laser Power Limit, J/cm^2 ]:"), 0, 0, 1, 2)
        self.layer_combo = QComboBox()
        self.layer_combo.currentIndexChanged.connect(self._layer_changed)
        layer_row.addWidget(self.layer_combo, 1, 0, 1, 2)
        layout.addLayout(layer_row)

        self.layer_notice = QLabel("* Layer does not exist in the template list")
        layout.addWidget(self.layer_notice)

        edit = QPushButton("Edit Settings...")
        edit.setFixedWidth(220)
        edit.clicked.connect(self._open_layer_database)
        layout.addWidget(edit, alignment=Qt.AlignHCenter)

        self.laser_widgets = [self.laser_power_slider, self.laser_power_factor, self.layer_combo, edit]
        return group

    def _dark_wafer_group(self) -> QWidget:
        group = QFrame()
        group.setObjectName("groupBox")
        layout = QGridLayout(group)
        layout.setContentsMargins(14, 4, 14, 12)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(8)

        self.dark_wafer_auto_focus = QCheckBox("Dark Wafer Auto Focus Setting")
        self.dark_wafer_auto_focus.toggled.connect(self._update_enabled_state)
        layout.addWidget(self.dark_wafer_auto_focus, 0, 0, 1, 3)

        layout.addWidget(QLabel("Wafer Darkness Level:"), 1, 0, alignment=Qt.AlignRight)
        dark_slider_area = QVBoxLayout()
        self.dark_level_slider = QSlider(Qt.Horizontal)
        self.dark_level_slider.setObjectName("darkLevelSlider")
        self.dark_level_slider.setRange(0, 100)
        self.dark_level_slider.setSingleStep(1)
        self.dark_level_slider.setPageStep(10)
        self.dark_level_slider.setFixedWidth(160)
        self.dark_level_slider.valueChanged.connect(self._dark_slider_changed)
        dark_slider_area.addWidget(self.dark_level_slider)
        dark_labels = QHBoxLayout()
        dark_labels.addWidget(QLabel("Dark"))
        dark_labels.addStretch(1)
        dark_labels.addWidget(QLabel("Darkest"))
        dark_slider_area.addLayout(dark_labels)
        layout.addLayout(dark_slider_area, 1, 1)
        self.dark_level_value = QLabel("Dark")
        self.dark_level_value.setFixedWidth(56)
        layout.addWidget(self.dark_level_value, 1, 2)
        self.dark_widgets = [self.dark_level_slider, self.dark_level_value]
        return group

    def _load_properties(self):
        self.orientation_combo.setCurrentText(self.properties["orientation"])
        self.type_combo.setCurrentText(self.properties["type"])
        self.laser_power_sensitive.setChecked(bool(self.properties["laser_power_sensitive"]))
        self._set_laser_factor(float(self.properties["laser_power_factor"]))
        self._reload_layers(self.properties.get("layer_types"), self._layer_name(self.properties.get("layer")))
        self._select_recipe_layer(self.properties.get("layer"))
        if (self.layer_combo.currentData() or {}).get("unlisted"):
            self._set_laser_factor(float(self.properties["laser_power_factor"]))
        self.dark_wafer_auto_focus.setChecked(bool(self.properties["dark_wafer_auto_focus"]))
        self.dark_level_slider.setValue(100 if self.properties["wafer_darkness_level"] == "Darkest" else 0)
        self._dark_slider_changed(self.dark_level_slider.value())

    def _update_enabled_state(self):
        laser_enabled = self.laser_power_sensitive.isChecked()
        for widget in self.laser_widgets:
            widget.setEnabled(laser_enabled)
        dark_enabled = self.dark_wafer_auto_focus.isChecked()
        for widget in self.dark_widgets:
            widget.setEnabled(dark_enabled)

    def _open_layer_database(self):
        current = self.layer_combo.currentData() or {}
        recipe_layer_text = str(self.properties.get("layer", "")).strip()
        recipe_layer_name = recipe_layer_text.split(" [", 1)[0].strip()
        try:
            recipe_layer_limit = float(
                recipe_layer_text.split("[", 1)[1].split("]", 1)[0].strip()
            )
        except (IndexError, TypeError, ValueError):
            recipe_layer_limit = float(self.properties.get("laser_power_factor", 0.0))
        recipe_layer = (
            {"name": recipe_layer_name, "laser_power_limit": recipe_layer_limit}
            if recipe_layer_name
            else None
        )
        dialog = EditLayerDatabaseDialog(
            self.properties.get("layer_types"),
            current.get("name"),
            self,
            current_layer=recipe_layer,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_layers is not None:
            self.properties["layer_types"] = deepcopy(dialog.result_layers)
            self._reload_layers(dialog.result_layers, dialog.selected_layer_name)

    @staticmethod
    def _layer_name(layer_text) -> str:
        return str(layer_text or "").split(" [", 1)[0].strip()

    @staticmethod
    def _layer_text(layer):
        return layer_display_text(layer)

    def _select_recipe_layer(self, layer_text):
        text = str(layer_text or "-")
        for index in range(self.layer_combo.count()):
            if self.layer_combo.itemText(index) == text:
                self.layer_combo.setCurrentIndex(index)
                self._sync_layer_notice()
                return
        self.layer_combo.blockSignals(True)
        self.layer_combo.insertItem(
            0,
            text,
            {"name": self._layer_name(text) or text, "laser_power_limit": None, "unlisted": True},
        )
        self.layer_combo.setCurrentIndex(0)
        self.layer_combo.blockSignals(False)
        self._sync_layer_notice()

    def _sync_layer_notice(self):
        if not hasattr(self, "layer_notice"):
            return
        data = self.layer_combo.currentData() or {}
        self.layer_notice.setVisible(bool(data.get("unlisted")) or self.layer_combo.currentText() == "-")

    def _reload_layers(self, layers=None, selected_name=None):
        layers = deepcopy(layers or DEFAULT_WAFER_PROPERTIES["layer_types"])
        if not selected_name and self.layer_combo.currentData():
            selected_name = self.layer_combo.currentData().get("name")
        self.layer_combo.blockSignals(True)
        self.layer_combo.clear()
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            self.layer_combo.addItem(self._layer_text(layer), layer)
        match = next(
            (index for index in range(self.layer_combo.count())
             if (self.layer_combo.itemData(index) or {}).get("name") == selected_name),
            0,
        )
        self.layer_combo.setCurrentIndex(match)
        self.layer_combo.blockSignals(False)
        self._layer_changed(match)

    def _layer_changed(self, index):
        self._sync_layer_notice()
        layer = self.layer_combo.itemData(index) if index >= 0 else None
        if (
            not layer
            or layer.get("unlisted")
            or layer.get("laser_power_limit") in (None, "")
            or not hasattr(self, "laser_power_factor")
        ):
            return
        limit = float(layer.get("laser_power_limit", self._laser_max))
        try:
            current = float(self.laser_power_factor.text())
        except ValueError:
            current = limit
        if current > limit:
            self._set_laser_factor(limit)

    def _set_laser_factor(self, factor: float):
        bounded = min(max(factor, self._laser_min), self._laser_max)
        self._last_laser_factor = bounded
        self.laser_power_slider.blockSignals(True)
        self.laser_power_slider.setValue(int(bounded * self._laser_scale))
        self.laser_power_slider.blockSignals(False)
        self.laser_power_factor.setText(f"{bounded:.5f}")

    def _laser_slider_changed(self, value: int):
        factor = value / self._laser_scale
        self._last_laser_factor = factor
        self.laser_power_factor.setText(f"{factor:.5f}")

    def _laser_text_changed(self):
        try:
            factor = float(self.laser_power_factor.text().strip())
        except ValueError:
            factor = None
        if factor is None or factor < self._laser_min or factor > self._laser_max:
            QMessageBox.warning(
                self,
                "Invalid Value",
                "Laser Power Factor value out of range.\n"
                "Value reset to previous value.\n"
                "Please enter a value between 0.0023455 and 3.8278574.",
            )
            self._set_laser_factor(self._last_laser_factor)
            return
        self._set_laser_factor(factor)

    def _dark_slider_changed(self, value: int):
        self.dark_level_value.setText("Darkest" if value >= 50 else "Dark")

    def _accept(self):
        factor_text = self.laser_power_factor.text().strip()
        try:
            factor = float(factor_text)
        except ValueError:
            QMessageBox.warning(self, "Laser Power Factor", "Laser Power Factor must be a number.")
            return
        if factor < self._laser_min or factor > self._laser_max:
            QMessageBox.warning(
                self,
                "Invalid Value",
                "Laser Power Factor value out of range.\n"
                "Value reset to previous value.\n"
                "Please enter a value between 0.0023455 and 3.8278574.",
            )
            self._set_laser_factor(self._last_laser_factor)
            return

        orientation_changed = self.orientation_combo.currentText() != self._original_orientation
        type_changed = self.type_combo.currentText() != self._original_type
        if orientation_changed:
            proceed = QMessageBox.question(
                self,
                "Wafer Orientation Change",
                "Alignment data will be lost and some recipe data will be modified "
                "for the new orientation.\nDo you want to save the Inspection?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if proceed != QMessageBox.Yes:
                return
        if (
            type_changed
            and self._original_type == "Patterned"
            and self.type_combo.currentText() == "Blank"
        ):
            proceed = QMessageBox.warning(
                self,
                "Invalidate Tests",
                "Changing the wafer settings will invalidate all tests.\n"
                "Proceed with these changes?",
                QMessageBox.Ok | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            if proceed != QMessageBox.Ok:
                return

        self.result_properties = {
            "orientation": self.orientation_combo.currentText(),
            "type": self.type_combo.currentText(),
            "laser_power_sensitive": self.laser_power_sensitive.isChecked(),
            "laser_power_factor": factor_text,
            "layer": self.layer_combo.currentText(),
            "layer_types": [
                deepcopy(data)
                for index in range(self.layer_combo.count())
                if isinstance(data := self.layer_combo.itemData(index), dict)
                and not data.get("unlisted")
                and data.get("laser_power_limit") not in (None, "")
            ],
            "dark_wafer_auto_focus": self.dark_wafer_auto_focus.isChecked(),
            "wafer_darkness_level": self.dark_level_value.text(),
            "orientation_changed": orientation_changed,
            "type_changed": type_changed,
        }
        self.accept()


class LayerSettingDialog(QDialog):
    def __init__(self, layer=None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.result_layer = None
        self.setWindowTitle("Modify a Layer" if layer else "Add a Layer")
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Layer Name"), 0, 0)
        self.name = QLineEdit(str((layer or {}).get("name", "")))
        self.name.setMaxLength(32)
        layout.addWidget(self.name, 0, 1)
        layout.addWidget(QLabel("Laser Power Limit"), 1, 0)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0.0, 10.0)
        self.limit.setDecimals(7)
        try:
            self.limit.setValue(float((layer or {}).get("laser_power_limit", 0.035)))
        except (TypeError, ValueError):
            self.limit.setValue(0.035)
        layout.addWidget(self.limit, 1, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        layout.addLayout(buttons, 2, 0, 1, 2)

    def _finish(self):
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, "Layer", "Layer name is required.")
            return
        self.result_layer = {"name": name, "laser_power_limit": self.limit.value()}
        self.accept()


class EditLayerDatabaseDialog(QDialog):
    def __init__(
        self,
        layers=None,
        selected_layer_name=None,
        parent: Optional[QWidget] = None,
        *,
        current_layer=None,
    ):
        super().__init__(parent)
        self.layers = deepcopy(layers or DEFAULT_WAFER_PROPERTIES["layer_types"])
        self.selected_layer_name = selected_layer_name
        self.current_layer = deepcopy(current_layer) if current_layer else None
        self.result_layers = None
        self.setWindowTitle("Edit Layer Database")
        self.setFixedSize(520, 620)
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #eeeadd;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QPushButton {
                background: #e7e5dc;
                border: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 10px;
            }
            QTableWidget {
                background: white;
                border: 1px solid #8f8b82;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 36, 34, 24)
        layout.setSpacing(14)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Layer", "Laser Power Limit"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self._modify())
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        add = QPushButton("Add...")
        add.clicked.connect(self._add)
        self.modify_button = QPushButton("Modify...")
        self.delete_button = QPushButton("Delete")
        self.modify_button.clicked.connect(self._modify)
        self.delete_button.clicked.connect(self._delete)
        actions.addWidget(add)
        actions.addWidget(self.modify_button)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.add_current = QPushButton("Add Current Recipe's Setting")
        self.add_current.clicked.connect(self._add_current_layer)
        layout.addWidget(self.add_current, alignment=Qt.AlignHCenter)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(90)
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(90)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addSpacing(28)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._refresh()

    def _refresh(self, selected_name=None):
        selected_name = selected_name or self.selected_layer_name
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        selected_row = -1
        for layer in self.layers:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(layer.get("name", ""))))
            limit = layer.get("laser_power_limit")
            try:
                limit_text = f"{float(limit):.7f}"
            except (TypeError, ValueError):
                limit_text = ""
            self.table.setItem(row, 1, QTableWidgetItem(limit_text))
            if layer["name"] == selected_name:
                selected_row = row
        self.table.blockSignals(False)
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        self._selection_changed()
        current_name = str((self.current_layer or {}).get("name", "")).strip()
        self.add_current.setEnabled(
            bool(current_name)
            and not any(layer.get("name") == current_name for layer in self.layers)
        )

    def _selected_row(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _selection_changed(self):
        enabled = self._selected_row() >= 0
        self.modify_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)

    def _insert_layer(self, layer, replace_row=None):
        name = str(layer.get("name", "")).strip()
        limit = float(layer.get("laser_power_limit", -1))
        if not name or len(name) > 32:
            QMessageBox.warning(self, "Layer", "Layer name must contain 1 to 32 characters.")
            return False
        if limit < 0 or limit > 10:
            QMessageBox.warning(self, "Layer", "Laser power limit must be between 0 and 10.")
            return False
        if any(item["name"] == name for index, item in enumerate(self.layers) if index != replace_row):
            QMessageBox.warning(self, "Layer", "Layer name must be unique.")
            return False
        normalized = {"name": name, "laser_power_limit": limit}
        if replace_row is None:
            self.layers.append(normalized)
        else:
            self.layers[replace_row] = normalized
        self.selected_layer_name = name
        self._refresh(name)
        return True

    def _add(self):
        dialog = LayerSettingDialog(parent=self)
        if (dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()) == QDialog.Accepted:
            self._insert_layer(dialog.result_layer)

    def _add_current_layer(self):
        if self.current_layer and self._insert_layer(self.current_layer):
            self.add_current.setEnabled(False)

    def _modify(self):
        row = self._selected_row()
        if row < 0:
            return
        dialog = LayerSettingDialog(self.layers[row], self)
        if (dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()) == QDialog.Accepted:
            self._insert_layer(dialog.result_layer, row)

    def _delete(self):
        row = self._selected_row()
        if row < 0:
            return
        self.layers.pop(row)
        if not self.layers:
            self.selected_layer_name = None
        elif row < len(self.layers):
            self.selected_layer_name = self.layers[row]["name"]
        else:
            self.selected_layer_name = self.layers[-1]["name"]
        self._refresh(self.selected_layer_name)

    def _finish(self):
        if not self.layers:
            QMessageBox.warning(self, "Layer Database", "At least one layer is required.")
            return
        row = self._selected_row()
        self.selected_layer_name = self.layers[row]["name"] if row >= 0 else self.layers[0]["name"]
        self.result_layers = deepcopy(self.layers)
        self.accept()

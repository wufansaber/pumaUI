from __future__ import annotations

from copy import deepcopy
import json
from math import hypot
from pathlib import Path
import re

from ...machine_profile import MIN_EDGE_UM
from .. import stage_link
from ..die_grid import InspectionGrid, edge_boundary_fraction
from ...qt_compat import (
    QPainterPath,
    QRectF,
    QCheckBox,
    QColor,
    QComboBox,
    QColorDialog,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QIcon,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPainter,
    QPen,
    QPixmap,
    QPushButton,
    QRadioButton,
    QRegion,
    QScrollArea,
    QSize,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


SELECTION_MODES = ["Primary Threshold", "Secondary Threshold", "Do Not Inspect", "Do Not Report"]
MODE_COLORS = {
    "Primary Threshold": "#6f7793",
    "Secondary Threshold": "#c99200",
    "Do Not Inspect": "#dadada",
    "Do Not Report": "#18ba42",
}


def _sample_plan_icon(kind: str, color: str = MODE_COLORS["Primary Threshold"]) -> QIcon:
    pixmap = QPixmap(42, 28)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    outline = QPen(QColor("#66645f"), 1)
    painter.setPen(outline)

    if kind in {"primary", "secondary"}:
        painter.setBrush(QColor(color))
        painter.drawRect(7, 5, 28, 18)
    elif kind in {"do_not_inspect", "do_not_report"}:
        mark = QColor("#ef6d82") if kind == "do_not_inspect" else QColor("#9a7a23")
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(mark, 1))
        painter.drawRect(8, 6, 11, 15)
        painter.drawRect(23, 6, 11, 15)
        if kind == "do_not_report":
            for left in (8, 23):
                painter.drawLine(left + 2, 8, left + 9, 19)
                painter.drawLine(left + 9, 8, left + 2, 19)
    elif kind == "entire":
        painter.setBrush(QColor(color))
        painter.drawEllipse(10, 2, 22, 22)
    elif kind == "edge":
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(10, 2, 22, 22)
        painter.setBrush(QColor(color))
        painter.drawRect(17, 2, 8, 5)
        painter.drawRect(17, 19, 8, 5)
        painter.drawRect(10, 9, 5, 8)
        painter.drawRect(27, 9, 5, 8)
    elif kind == "outside":
        painter.setBrush(QColor(color))
        painter.drawEllipse(9, 1, 24, 24)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(15, 7, 12, 12)
    elif kind == "inside":
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(9, 1, 24, 24)
        painter.setBrush(QColor(color))
        painter.drawEllipse(14, 6, 14, 14)
    elif kind == "rows":
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(9, 1, 24, 24)
        painter.setClipRegion(QRegion(9, 1, 24, 24, QRegion.Ellipse))
        painter.setPen(QPen(QColor(color), 3))
        for y_value in range(5, 24, 5):
            painter.drawLine(8, y_value, 34, y_value)
        painter.setClipping(False)
    elif kind == "store":
        painter.setBrush(QColor("#657888"))
        painter.drawRect(10, 2, 22, 23)
        painter.setBrush(QColor("#ffffff"))
        painter.drawRect(14, 5, 13, 7)
        painter.drawRect(15, 16, 12, 7)
    elif kind == "load":
        painter.setBrush(QColor("#bab8b0"))
        painter.drawEllipse(10, 2, 22, 22)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(21, 6, 21, 18)
        painter.drawLine(16, 14, 21, 19)
        painter.drawLine(26, 14, 21, 19)

    painter.end()
    return QIcon(pixmap)
DISPLAY_COLOR_DEFAULTS = {
    "Setup": {
        **MODE_COLORS,
        "Wafer Border": "#ffffff",
        "Origin Die": "#ff3030",
        "Reticle": "#18a6aa",
        "Edge Exclusion": "#ff3030",
    },
    "Run": {
        "Valid Die": "#6f7793",
        "Current Die": "#20b9ca",
        "Completed Die": "#18ba42",
        "Aborted Die": "#d64040",
    },
    "Review": {
        "Defect": "#2868d8",
        "Selected Defect": "#ffe000",
        "Marked Defect": "#ff3030",
        "Filtered Defect": "#8f8f8f",
    },
    "Alignment": {
        "Crosshair": "#00d060",
        "Site Marker": "#ff3030",
        "Die Grid": "#f0f0f0",
        "Image Background": "#315f72",
    },
}


def default_display_color_scheme():
    return {"name": "Default", "categories": deepcopy(DISPLAY_COLOR_DEFAULTS)}


def normalized_display_color_scheme(state=None):
    result = default_display_color_scheme()
    if isinstance(state, dict):
        result["name"] = str(state.get("name", "Default"))
        supplied = state.get("categories")
        if isinstance(supplied, dict):
            for category, values in supplied.items():
                if isinstance(values, dict):
                    result["categories"].setdefault(str(category), {}).update(
                        {str(name): str(color) for name, color in values.items()}
                    )
    return result


def serialize_display_color_scheme(state):
    return json.dumps(normalized_display_color_scheme(state), indent=2, sort_keys=True)


def parse_display_color_scheme(text):
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid color preference scheme") from exc
    result = normalized_display_color_scheme(parsed)
    invalid = [
        f"{category}/{name}"
        for category, values in result["categories"].items()
        for name, color in values.items()
        if not QColor(color).isValid()
    ]
    if invalid:
        raise ValueError(f"invalid colors: {', '.join(invalid)}")
    return result


def default_sample_plan() -> dict:
    return {
        "inspection_type": "Full Die",
        "partial_die_edge_exclusion_um": 3000.0,
        "selection_mode": "Primary Threshold",
        "coverage": 100.0,
        "coverage_basis": "Die Based",
        "edge_exclusion_enabled": False,
        "edge_exclusion_method": "In microns",
        "edge_exclusion_value": 3000.0,
        "allow_partial_die": False,
        "row_interval": 2,
        "row_offset": 0,
        "row_count": 1,
        "row_pattern_method": "Number of rows",
        "row_percentage": 50.0,
        "grid_pitch": 1,
        "grid_offset": 0,
        "overrides": {},
        "master_plans": {},
        "inspection_pattern": {"rows": 2, "columns": 2, "cells": [[True, True], [True, True]]},
        "colors": deepcopy(MODE_COLORS),
        "klarf_source": "",
    }


def normalized_sample_plan(state: dict | None) -> dict:
    result = default_sample_plan()
    if state:
        result.update(deepcopy(state))
    result["overrides"] = {
        str(key): value
        for key, value in deepcopy(result.get("overrides") or {}).items()
        if value in SELECTION_MODES and value != "Primary Threshold"
    }
    result["master_plans"] = deepcopy(result.get("master_plans") or {})
    result["inspection_pattern"] = deepcopy(
        result.get("inspection_pattern") or default_sample_plan()["inspection_pattern"]
    )
    result["colors"] = {**MODE_COLORS, **deepcopy(result.get("colors") or {})}
    if float(result.get("coverage", 100)) == 12.5:
        result["coverage"] = 12.0
    result["grid_offset"] = int(result.get("grid_offset", 0)) % max(
        1, int(result.get("grid_pitch", 1))
    )
    result["row_interval"] = max(1, int(result.get("row_interval", 2)))
    result["row_offset"] = max(0, int(result.get("row_offset", 0)))
    result["row_count"] = max(
        1, min(int(result.get("row_count", 1)), result["row_interval"])
    )
    result["row_percentage"] = max(
        1.0, min(100.0, float(result.get("row_percentage", 50.0)))
    )
    result["partial_die_edge_exclusion_um"] = float(result["partial_die_edge_exclusion_um"])
    return result


def sample_plan_rows(state: dict, grid=31) -> list[int]:
    interval = max(1, int(state.get("row_interval", 2)))
    start = max(0, min(grid - 1, int(state.get("row_offset", 0))))
    if state.get("row_pattern_method") == "Percentage":
        count = round(interval * float(state.get("row_percentage", 50.0)) / 100.0)
    else:
        count = int(state.get("row_count", 1))
    count = max(1, min(interval, count))
    return [
        row
        for row in range(start, grid)
        if (row - start) % interval < count
    ]


def parse_klarf_sample_plan(text):
    match = re.search(r"SampleTestPlan\s+\d+\s+(.*?);", text, re.I | re.S)
    if not match:
        return []
    return [
        [int(x), int(y)]
        for x, y in re.findall(r"(-?\d+)\s+(-?\d+)", match.group(1))
    ]


def pattern_overrides(pattern, grid=31, mode="Primary Threshold"):
    rows = max(1, int(pattern.get("rows", 1)))
    columns = max(1, int(pattern.get("columns", 1)))
    cells = pattern.get("cells") or [[True]]
    center = grid // 2
    overrides = {}
    for row in range(grid):
        for column in range(grid):
            if (
                hypot(column - center, row - center) <= center - 0.35
                and bool(cells[row % rows][column % columns])
            ):
                overrides[f"{column - center},{row - center}"] = mode
    return overrides


def klarf_overrides(sites, grid=31):
    center = grid // 2
    overrides = {}
    for row in range(grid):
        for column in range(grid):
            if hypot(column - center, row - center) <= center - 0.35:
                overrides[f"{column - center},{row - center}"] = "Do Not Inspect"
    for x, y in sites:
        key = f"{int(x)},{int(y)}"
        if key in overrides:
            overrides[key] = "Primary Threshold"
    return overrides


class SamplePlanDialog(QDialog):
    def __init__(self, state=None, inner_die_defined=False, parent=None, *, wafer_map=None, embedded=False):
        super().__init__(parent)
        self.state = normalized_sample_plan(state)
        layout = dict(wafer_map or {})
        layout.setdefault("inner_die_defined", inner_die_defined)
        self.grid = InspectionGrid(self.state, layout)
        self.state = self.grid.plan
        self.inner_die_defined = self.grid.inner_defined
        self.inner_shape = [self.grid.inner_rows, self.grid.inner_columns] if self.inner_die_defined else None
        # Default once for a new subdivision. Respect a subsequent explicit Full/Partial choice.
        if self.inner_die_defined and self.state.get("inner_die_shape") != self.inner_shape:
            self.state["inspection_type"] = "Inner Die"
        self.result_state = None
        self.changed = False
        self.last_action_message = ""
        self.setWindowTitle("Sample Plan")
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(1360, 760)
            self.setMinimumSize(1280, 680)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; font-family: Arial; font-size: 10px; }"
            "QPushButton { background: #e7e5dc; border: 1px solid #77736b; min-height: 27px; padding: 2px 8px; }"
            "QFrame#controls { background: #ddd9d0; border-left: 1px solid #99958c; }"
        )
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        self.command_buttons = {}

        center = QVBoxLayout()
        self.canvas = SamplePlanCanvas(self.state, self._canvas_changed, grid=self.grid)
        center.addWidget(self.canvas, 1)
        self.status = QLabel()
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        center.addWidget(self.status)
        footer = QHBoxLayout()
        self.undo_button = QPushButton("Undo")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.clicked.connect(self.canvas.redo)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(self.undo_button)
        footer.addWidget(self.redo_button)
        footer.addStretch(1)
        footer.addWidget(finish)
        footer.addWidget(cancel)
        center.addLayout(footer)
        root.addLayout(center, 1)
        self.settings_panel = self._settings_panel()
        if embedded:
            self.canvas.setMinimumSize(240, 240)
            controls = QScrollArea()
            controls.setFrameShape(QFrame.NoFrame)
            controls.setWidgetResizable(True)
            controls.setWidget(self.settings_panel)
            controls.setFixedWidth(self.settings_panel.width() + controls.verticalScrollBar().sizeHint().width())
            root.addWidget(controls)
        else:
            root.addWidget(self.settings_panel)
        self._sync_controls()
        self.changed = False
        self._refresh_status()

    @staticmethod
    def _section_label(text):
        label = QLabel(text)
        label.setStyleSheet(
            "font-weight: 700; color: #4d4b47; border-bottom: 1px solid #a6a299; padding: 2px 0;"
        )
        return label

    @staticmethod
    def _icon_button(label, icon_kind, handler, *, color=None, width=88, checkable=False):
        button = QToolButton()
        button.setText(label)
        button.setIcon(_sample_plan_icon(icon_kind, color or MODE_COLORS["Primary Threshold"]))
        button.setIconSize(QSize(42, 28))
        button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        button.setFixedSize(width, 58)
        button.setCheckable(checkable)
        if checkable:
            button.setAutoExclusive(True)
        button.clicked.connect(handler)
        return button

    def _settings_panel(self):
        panel = QFrame()
        panel.setObjectName("controls")
        panel.setFixedWidth(420)
        panel.setStyleSheet(
            "QToolButton { background: #e8e5dc; border: 1px solid transparent; padding: 1px; font-size: 10px; }"
            "QToolButton:hover { border-color: #8d8980; }"
            "QToolButton:checked { background: #ffffff; border-color: #5d8fc2; }"
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(4)

        heading = QHBoxLayout()
        heading.addWidget(QLabel("Choose Sample Options"))
        heading.addStretch(1)
        more_button = QPushButton("MORE")
        more_button.setFixedSize(62, 24)
        more_button.clicked.connect(self._more)
        heading.addWidget(more_button)
        self.command_buttons["More..."] = more_button
        layout.addLayout(heading)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Inspection Type"))
        self.inspection_type = QComboBox(panel)
        self.inspection_type.addItems(["Full Die", "Partial Die", "Inner Die"])
        inner_item = self.inspection_type.model().item(2)
        if inner_item is not None:
            inner_item.setEnabled(self.inner_die_defined)
        self.inspection_type.currentTextChanged.connect(self._set_inspection_type)
        self.inspection_type.hide()
        self.inspection_type_buttons = {}
        for name in ("Full Die", "Partial Die", "Inner Die"):
            button = QRadioButton(name)
            if name == "Partial Die" and not self.grid.allowed:
                button.setEnabled(False)
                button.setToolTip("Enable Allow Partial Die in Wafer Map > Edit Map first.")
            elif name == "Inner Die":
                button.setEnabled(self.inner_die_defined)
            button.toggled.connect(
                lambda checked, value=name: self.inspection_type.setCurrentText(value)
                if checked
                else None
            )
            self.inspection_type_buttons[name] = button
            type_row.addWidget(button)
        layout.addLayout(type_row)

        partial_row = QHBoxLayout()
        partial_row.addStretch(1)
        partial_row.addWidget(QLabel("Die edge exclusion boundary"))
        self.partial_boundary = QDoubleSpinBox()
        self.partial_boundary.setRange(-999999999, 999999999)
        self.partial_boundary.setKeyboardTracking(False)
        self.partial_boundary.setToolTip(f"Enter 0 to below {self.grid.limit:g} \u00b5m.")
        self.partial_boundary.setDecimals(0)
        self.partial_boundary.setSuffix(" \u00b5m")
        self.partial_boundary.setFixedWidth(114)
        self.partial_boundary.valueChanged.connect(self._partial_boundary_changed)
        partial_row.addWidget(self.partial_boundary)
        layout.addLayout(partial_row)

        layout.addWidget(self._section_label("Choose Mode"))
        # Keep threshold buttons and inspection type in separate Qt exclusive groups.
        mode_panel = QWidget()
        mode_row = QHBoxLayout(mode_panel)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(3)
        self.mode_buttons = []
        mode_icons = {
            "Primary Threshold": "primary",
            "Secondary Threshold": "secondary",
            "Do Not Inspect": "do_not_inspect",
            "Do Not Report": "do_not_report",
        }
        for mode in SELECTION_MODES:
            button = self._icon_button(
                mode,
                mode_icons[mode],
                lambda checked=False, value=mode: self._set_mode(value),
                color=MODE_COLORS[mode],
                width=95,
                checkable=True,
            )
            self.mode_buttons.append(button)
            mode_row.addWidget(button)
        layout.addWidget(mode_panel)

        layout.addWidget(self._section_label("Apply Mode to Annular"))
        annular_row = QHBoxLayout()
        annular_row.setSpacing(3)
        for label, icon_kind, handler in (
            ("Entire Wafer", "entire", self._entire_wafer),
            ("Edge Dies", "edge", self._edge),
            ("Outside Dies", "outside", self._outside),
            ("Inside Dies", "inside", self._inside),
        ):
            button = self._icon_button(label, icon_kind, handler, width=95)
            annular_row.addWidget(button)
            key = label.replace("Dies", "Die")
            self.command_buttons[key] = button
        self.command_buttons["Select Edge"] = self.command_buttons["Edge Die"]
        self.command_buttons["Select Outside"] = self.command_buttons["Outside Die"]
        self.command_buttons["Select Inside"] = self.command_buttons["Inside Die"]
        layout.addLayout(annular_row)

        edge_row = QHBoxLayout()
        self.edge_enabled = QCheckBox("Distance from wafer edge")
        self.edge_enabled.toggled.connect(self._edge_enabled_changed)
        edge_row.addWidget(self.edge_enabled)
        self.apply_edge_button = QPushButton("Apply")
        self.apply_edge_button.clicked.connect(self._apply_edge)
        self.edge_enabled.setToolTip(
            "Partial and Inner Die use the larger of this distance and the die edge exclusion boundary."
        )
        edge_row.addStretch(1)
        edge_row.addWidget(self.apply_edge_button)
        layout.addLayout(edge_row)
        self.edge_method = QComboBox()
        self.edge_method.addItems(["In microns", "As % of radius", "To current stage position"])
        self.edge_method.currentTextChanged.connect(self._edge_method_changed)
        layout.addWidget(self.edge_method)
        values = QHBoxLayout()
        self.edge_percent = QDoubleSpinBox()
        self.edge_percent.setDecimals(3)
        self.edge_percent.setRange(100 * MIN_EDGE_UM / self.grid.radius, 100)
        self.edge_percent.setSuffix(" %")
        self.edge_percent.valueChanged.connect(self._edge_percent_changed)
        values.addWidget(self.edge_percent)
        values.addWidget(QLabel("of radius ="))
        self.edge_value = QDoubleSpinBox()
        self.edge_value.setDecimals(0)
        self.edge_value.setRange(MIN_EDGE_UM, self.grid.radius)
        self.edge_value.setSuffix(" \u00b5m")
        self.edge_value.valueChanged.connect(self._edge_value_changed)
        values.addWidget(self.edge_value)
        layout.addLayout(values)

        layout.addWidget(self._section_label("Apply Mode to Die Rows"))
        rows_grid = QGridLayout()
        rows_grid.setHorizontalSpacing(5)
        rows_grid.addWidget(QLabel("Starting at row"), 0, 0)
        self.row_start = QSpinBox()
        self.row_start.setRange(1, self.grid.rows)
        self.row_start.valueChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_start, 0, 1)
        self.row_pattern = QComboBox()
        self.row_pattern.addItems(["Number of rows", "25% of rows", "50% of rows", "75% of rows"])
        self.row_pattern.currentTextChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_pattern, 0, 2, 1, 2)
        rows_grid.addWidget(QLabel("Inspect every"), 1, 0)
        self.row_count_control = QSpinBox()
        self.row_count_control.setRange(1, self.grid.rows)
        self.row_count_control.valueChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_count_control, 1, 1)
        rows_grid.addWidget(QLabel("out of"), 1, 2)
        self.row_interval_control = QSpinBox()
        self.row_interval_control.setRange(1, self.grid.rows)
        self.row_interval_control.valueChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_interval_control, 1, 3)
        rows_apply = self._icon_button("Apply", "rows", self._rows, width=64)
        rows_grid.addWidget(rows_apply, 0, 4, 2, 1)
        self.command_buttons["Apply Mode to Die Rows"] = rows_apply
        self.command_buttons["Row Pattern"] = rows_apply
        layout.addLayout(rows_grid)

        layout.addWidget(self._section_label("Master Sample Plan"))
        master_row = QHBoxLayout()
        store_button = self._icon_button("Store as Master Plan", "store", self._store_master, width=150)
        load_button = self._icon_button("Load Master Plan", "load", self._load_master, width=150)
        master_row.addWidget(store_button)
        master_row.addWidget(load_button)
        master_row.addStretch(1)
        self.command_buttons["Store as Master Plan"] = store_button
        self.command_buttons["Load Master Plan"] = load_button
        layout.addLayout(master_row)

        utility_row = QHBoxLayout()
        utility_row.addWidget(QLabel("Swath Coverage"))
        self.coverage = QComboBox()
        self.coverage.addItems(["100%", "50%", "25%", "12%"])
        self.coverage.currentTextChanged.connect(self._coverage_changed)
        utility_row.addWidget(self.coverage)
        self.coverage_basis = QComboBox()
        self.coverage_basis.addItems(["Die Based", "Reticle Based"])
        self.coverage_basis.currentTextChanged.connect(self._coverage_basis_changed)
        utility_row.addWidget(self.coverage_basis)
        layout.addLayout(utility_row)

        grid_row = QHBoxLayout()
        grid_row.addWidget(QLabel("Inspection Grid   Grid Pitch"))
        self.grid_pitch = QSpinBox()
        self.grid_pitch.setRange(1, 8)
        self.grid_pitch.valueChanged.connect(self._pitch_changed)
        grid_row.addWidget(self.grid_pitch)
        grid_row.addWidget(QLabel("Shift Grid"))
        self.grid_shift_left = QPushButton("< Left")
        self.grid_shift_left.setToolTip("Shift the inspection grid one die to the left")
        self.grid_shift_left.clicked.connect(lambda: self._shift_grid(-1))
        self.grid_shift_right = QPushButton("Right >")
        self.grid_shift_right.setToolTip("Shift the inspection grid one die to the right")
        self.grid_shift_right.clicked.connect(lambda: self._shift_grid(1))
        grid_row.addWidget(self.grid_shift_left)
        grid_row.addWidget(self.grid_shift_right)
        layout.addLayout(grid_row)
        layout.addStretch(1)
        return panel

    def _sync_controls(self):
        self.state["allow_partial_die"] = self.grid.allowed
        if not self.grid.allowed and self.state["inspection_type"] == "Partial Die":
            self.state["inspection_type"] = "Full Die"
        if not self.inner_die_defined and self.state["inspection_type"] == "Inner Die":
            self.state["inspection_type"] = "Full Die"
        self.inspection_type.setCurrentText(self.state["inspection_type"])
        for name, button in self.inspection_type_buttons.items():
            button.setChecked(name == self.state["inspection_type"])
        self._sync_boundary()
        for button in self.mode_buttons:
            button.setChecked(button.text() == self.state["selection_mode"])
        self.edge_enabled.blockSignals(True)
        self.edge_enabled.setChecked(bool(self.state["edge_exclusion_enabled"]))
        self.edge_enabled.blockSignals(False)
        coverage = float(self.state["coverage"])
        if self.coverage.findText(f"{coverage:g}%") < 0:
            self.coverage.addItem(f"{coverage:g}%")
        self.coverage.setCurrentText(f"{coverage:g}%")
        self.coverage_basis.setCurrentText(self.state.get("coverage_basis", "Die Based"))
        self.grid_pitch.setValue(int(self.state["grid_pitch"]))
        self.row_start.setValue(int(self.state.get("row_offset", 0)) + 1)
        self.row_count_control.setValue(int(self.state.get("row_count", 1)))
        self.row_interval_control.setValue(int(self.state.get("row_interval", 2)))
        if self.state.get("row_pattern_method") == "Percentage":
            self.row_pattern.setCurrentText(f"{float(self.state.get('row_percentage', 50)):g}% of rows")
        else:
            self.row_pattern.setCurrentText("Number of rows")
        self._update_edge_controls()

    def _sync_boundary(self):
        self.partial_boundary.setToolTip(f"The wafer edge exclusion is always at least {MIN_EDGE_UM} um.")
        self.partial_boundary.setEnabled(self.grid.partial or self.grid.inner)
        self.partial_boundary.setValue(self.grid.boundary_um)

    def _set_inspection_type(self, value):
        self.state["inspection_type"] = value
        if hasattr(self, "partial_boundary"):
            self._sync_boundary()
            self._update_edge_controls()
        self._changed()

    def _valid_boundary(self, value):
        if 0 <= value < self.grid.limit:
            return True
        QMessageBox.critical(
            self, "Puma 9xxx -- Msg C00200B3H (-1073610573)",
            f"Value {value:g} out of range: 0 to below {self.grid.limit:g}.",
        )
        return False

    def _partial_boundary_changed(self, value):
        if not self._valid_boundary(value):
            previous = self.grid.boundary_um
            self.partial_boundary.setValue(previous if 0 <= previous < self.grid.limit else 0)
            return
        self.state[self.grid.boundary_key] = float(value)
        self._changed()

    def _set_mode(self, value):
        self.state["selection_mode"] = value
        self._changed(repaint=False)

    def _edge_enabled_changed(self, checked):
        self.state["edge_exclusion_enabled"] = bool(checked)
        self.state["edge_exclusion_configured"] = True
        self._update_edge_controls()
        self._changed()

    def _edge_method_changed(self, method):
        distance = 1 - edge_boundary_fraction(self.state, self.grid.radius)
        if method == "To current stage position":
            self.state["stage_radius_fraction"] = min(
                1 - MIN_EDGE_UM / self.grid.radius, hypot(*stage_link.current_stage()) / self.grid.radius
            )
        self.state.update(edge_exclusion_method=method,
                          edge_exclusion_value=distance * (100 if method == "As % of radius" else self.grid.radius))
        self._update_edge_controls()
        self._changed()

    def _edge_percent_changed(self, value):
        self.state.update(edge_exclusion_method="As % of radius", edge_exclusion_value=float(value))
        self._update_edge_controls()
        self._changed()

    def _edge_value_changed(self, value):
        self.state.update(edge_exclusion_method="In microns", edge_exclusion_value=float(value))
        self._update_edge_controls()
        self._changed()

    def _coverage_changed(self, text):
        self.state["coverage"] = float(text.rstrip("%"))
        self._changed()

    def _coverage_basis_changed(self, value):
        self.state["coverage_basis"] = value
        self._changed()

    def _pitch_changed(self, value):
        self.state["grid_pitch"] = int(value)
        self.state["grid_offset"] %= int(value)
        self._changed()

    def _shift_grid(self, amount):
        pitch = max(1, int(self.state["grid_pitch"]))
        previous = int(self.state.get("grid_offset", 0))
        requested = (previous + amount) % pitch
        self.state["grid_offset"] = requested
        if pitch == 1:
            self.last_action_message = "Grid position cannot shift while Grid Pitch is 1."
        else:
            direction = "left" if amount < 0 else "right"
            self.last_action_message = (
                f"Inspection grid shifted {direction}; phase {requested + 1} of {pitch}."
            )
        self._changed()

    def _update_edge_controls(self):
        enabled = self.edge_enabled.isChecked()
        method = self.state["edge_exclusion_method"]
        self.edge_method.setVisible(not (self.grid.partial or self.grid.inner))
        self.edge_method.setEnabled(enabled)
        self.edge_method.blockSignals(True)
        self.edge_method.setCurrentText(method)
        self.edge_method.blockSignals(False)
        enabled = enabled and (self.grid.partial or self.grid.inner or method != "To current stage position")
        distance = 1 - edge_boundary_fraction(self.state, self.grid.radius)
        for control, scale in ((self.edge_percent, 100), (self.edge_value, self.grid.radius)):
            control.setEnabled(enabled)
            control.blockSignals(True)
            control.setValue(distance * scale)
            control.blockSignals(False)

    def _apply_edge(self):
        if self.grid.partial or self.grid.inner:
            self._edge()
        else:
            self.edge_enabled.setChecked(True)
            if self.edge_method.currentText() == "To current stage position":
                self._edge_method_changed(self.edge_method.currentText())
            self.canvas.apply_edge_exclusion()

    def _entire_wafer(self):
        self.canvas.apply_region("entire")

    def _edge(self):
        self.canvas.apply_region("edge")

    def _outside(self):
        if not self._require_edge_boundary():
            return
        self.canvas.apply_region("outside")

    def _inside(self):
        if not self._require_edge_boundary():
            return
        self.canvas.apply_region("inside")

    def _require_edge_boundary(self):
        if self.edge_enabled.isChecked():
            return True
        self.edge_enabled.setChecked(True)
        return True

    def _rows(self):
        self._row_controls_changed()
        self.canvas.apply_rows()

    def _row_controls_changed(self, _value=None):
        if not hasattr(self, "row_start"):
            return
        interval = self.row_interval_control.value()
        self.state["row_offset"] = self.row_start.value() - 1
        self.state["row_interval"] = interval
        self.state["row_count"] = min(self.row_count_control.value(), interval)
        pattern = self.row_pattern.currentText()
        if pattern == "Number of rows":
            self.state["row_pattern_method"] = "Number of rows"
        else:
            self.state["row_pattern_method"] = "Percentage"
            self.state["row_percentage"] = float(pattern.split("%", 1)[0])
        self._refresh_status()

    def _store_master(self):
        snapshot = deepcopy(self.state)
        snapshot.pop("master_plans", None)
        self.state["master_plans"] = {"Master Sample Plan": snapshot}
        self.changed = True
        self._refresh_status()
        QMessageBox.information(self, "Master Sample Plan", "The current sample plan was stored as the recipe master plan.")

    def _load_master(self):
        saved = self.state.get("master_plans", {}).get("Master Sample Plan")
        if saved is None:
            QMessageBox.information(self, "Master Sample Plan", "No master sample plan has been stored for this recipe.")
            return
        masters = deepcopy(self.state.get("master_plans", {}))
        self.state.clear()
        self.state.update(normalized_sample_plan(saved))
        self.state["master_plans"] = masters
        self.canvas.state = self.state
        self.canvas.clear_history()
        self._sync_controls()
        self._changed()

    def _more(self):
        dialog = MasterSamplePlanDialog(self.state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state.clear()
            self.state.update(dialog.result_state)
            self.canvas.state = self.state
            self.canvas.clear_history()
            self._sync_controls()
            self._changed()

    def _canvas_changed(self):
        self.changed = True
        self.last_action_message = self.canvas.last_action_message
        self._refresh_status()

    def _changed(self, repaint=True):
        self.changed = True
        if repaint:
            self.canvas.update()
        self._refresh_status()

    def _refresh_status(self):
        counts = {mode: 0 for mode in SELECTION_MODES}
        children = 0
        for cell in self.grid.cells():
            mode = self.grid.mode(*cell)
            counts[mode] += 1
            if self.grid.inner and mode != "Do Not Inspect":
                children += self.grid.inner_count(*cell)
        total = sum(counts.values())
        inspected = total - counts["Do Not Inspect"]
        self.undo_button.setEnabled(bool(self.canvas.history))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))
        self.status.setText(
            f"Total Valid Dies {total}   |   Total Inspectable Dies {inspected}   |   "
            f"Inspected {100 * inspected / max(total, 1):.1f}%   |   Coverage {float(self.state['coverage']):g}%\n"
            f"Primary {counts['Primary Threshold']}   |   Secondary {counts['Secondary Threshold']}   |   "
            f"Excluded {counts['Do Not Inspect']}   |   Do Not Report {counts['Do Not Report']}"
            + (f"   |   Complete Inner Dies {children}" if self.grid.inner else "")
            + (f"\n{self.last_action_message}" if self.last_action_message else "")
        )

    def _finish(self):
        if self.state["inspection_type"] == "Inner Die" and not self.inner_die_defined:
            QMessageBox.warning(
                self,
                "Sample Plan",
                "Define Inner Die during Wafer Map Setup before using Inner Die inspection.",
            )
            return
        if (self.grid.partial or self.grid.inner) and not self._valid_boundary(self.partial_boundary.value()):
            return
        self.state["inner_die_shape"] = self.inner_shape
        self.state["selected_count"] = inspectable_die_count(self.state, grid=self.grid)
        self.result_state = deepcopy(self.state)
        self.accept()


def inspectable_die_count(state, wafer_map=None, *, grid=None) -> int:
    grid = grid or InspectionGrid(state or {}, wafer_map)
    return sum(1 for _ in grid.cells(inspected=True))


class SamplePlanCanvas(QWidget):
    GRID = 31

    def __init__(self, state, on_change, parent=None, *, grid=None):
        super().__init__(parent)
        self.state = state
        self.on_change = on_change
        self.grid = grid or InspectionGrid(state)
        self.history = []
        self.redo_stack = []
        self.last_action_message = ""
        self.setMinimumSize(520, 520)

    def _geometry(self):
        side = min(self.width(), self.height()) - 26
        return (self.width() - side) / 2, (self.height() - side) / 2, side, side / self.GRID

    def _snapshot(self):
        self.history.append(deepcopy(self.state["overrides"]))
        self.history = self.history[-30:]
        self.redo_stack.clear()

    def clear_history(self):
        self.history.clear()
        self.redo_stack.clear()

    def _apply_cells(self, cells, action="Selection"):
        cells = [
            (col, row)
            for col, row in dict.fromkeys(cells)
            if self.grid.eligible(col, row)
        ]
        mode = self.state["selection_mode"]
        changed = 0
        for col, row in cells:
            key = self.grid.key(col, row)
            previous = self.state["overrides"].get(key, "Primary Threshold")
            if previous == mode:
                continue
            if not changed:
                self._snapshot()
            changed += 1
            if mode == "Primary Threshold":
                self.state["overrides"].pop(key, None)
            else:
                self.state["overrides"][key] = mode
        self.last_action_message = (
            f"{action}: applied {mode} to {len(cells)} die; {changed} changed."
        )
        self.update()
        self.on_change()

    def apply_region(self, region):
        grid = self.grid
        boundary = grid.radius * edge_boundary_fraction(self.state, grid.radius)
        if grid.partial or grid.inner:
            boundary = grid.inspection_radius
        cells = []
        for col, row in grid.cells():
            near, far = grid.distances(col, row)
            if (region == "entire"
                    or region == "inside" and far <= boundary
                    or region == "outside" and far > boundary
                    or region == "edge" and near < boundary < far):
                cells.append((col, row))
        labels = {
            "entire": "Entire Wafer",
            "inside": "Inside Die",
            "outside": "Outside Die",
            "edge": "Edge Die",
        }
        self._apply_cells(cells, labels.get(region, "Region"))

    def apply_rows(self):
        selected_rows = sample_plan_rows(self.state, self.grid.rows)
        cells = [
            (col, row)
            for row in selected_rows
            for col in range(self.grid.columns)
        ]
        self._apply_cells(cells, "Row Pattern")

    def apply_edge_exclusion(self):
        boundary = self.grid.radius * edge_boundary_fraction(self.state, self.grid.radius)
        cells = [cell for cell in self.grid.cells() if self.grid.distances(*cell)[1] > boundary]
        previous = self.state["selection_mode"]
        self.state["selection_mode"] = "Do Not Inspect"
        self._apply_cells(cells, "Edge Exclusion")
        self.state["selection_mode"] = previous

    def undo(self):
        if not self.history:
            self.last_action_message = "Undo: no earlier Sample Plan change."
            self.on_change()
            return
        self.redo_stack.append(deepcopy(self.state["overrides"]))
        self.state["overrides"] = self.history.pop()
        self.last_action_message = "Undo: restored the previous Sample Plan."
        self.update()
        self.on_change()

    def redo(self):
        if not self.redo_stack:
            self.last_action_message = "Redo: no later Sample Plan change."
            self.on_change()
            return
        self.history.append(deepcopy(self.state["overrides"]))
        self.state["overrides"] = self.redo_stack.pop()
        self.last_action_message = "Redo: reapplied the Sample Plan change."
        self.update()
        self.on_change()

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        x0, y0, side, _ = self._geometry()
        point = self.grid.locate(2 * (pos.x() - x0) / side - 1, 1 - 2 * (pos.y() - y0) / side)
        if point:
            self._apply_cells([point[:2]], "Die Selection")

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#7d7d7d"))
            x0, y0, side, _ = self._geometry()
            painter.setPen(QPen(QColor("#222222"), 1))
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(QRectF(x0, y0, side, side))
            paint_sample_grid(painter, self.grid, x0, y0, side)
        finally:
            painter.end()


def _paint_inner_die(painter, grid, col, row, rect):
    """White parent outlines, blue subdivisions. Fill only complete children."""
    w, h = rect.width() / grid.inner_columns, rect.height() / grid.inner_rows
    full = grid.distances(col, row)[1] <= grid.inspection_radius
    if full:
        painter.drawRect(rect)
        if min(w, h) < 2:
            return
    painter.save()
    painter.setPen(QPen(QColor("#243cc5"), 0))
    if full:
        lines = QPainterPath()
        for i in range(1, grid.inner_columns):
            x = rect.left() + i * w
            lines.moveTo(x, rect.top())
            lines.lineTo(x, rect.bottom())
        for j in range(1, grid.inner_rows):
            y = rect.top() + j * h
            lines.moveTo(rect.left(), y)
            lines.lineTo(rect.right(), y)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(lines)
    else:
        for j in range(grid.inner_rows):
            span = grid.inner_span(col, row, j)
            if not span:
                continue
            y = rect.top() + j * h
            if min(w, h) < 2:
                painter.fillRect(QRectF(rect.left() + span.start*w, y, len(span)*w, h), painter.brush())
            else:
                for i in span:
                    painter.drawRect(QRectF(rect.left() + i*w, y, w, h))
    painter.restore()


def paint_sample_grid(painter, grid, x0, y0, side, *, run=False):
    scale = side / grid.diameter
    cx, cy = x0 + side / 2, y0 + side / 2
    radius = grid.inspection_radius * scale
    clip = QPainterPath()
    clip.addEllipse(cx - radius, cy - radius, radius * 2, radius * 2)
    painter.save()
    painter.setClipPath(clip)
    colors = grid.plan.get("colors") or MODE_COLORS
    painter.setPen(QPen(QColor("#ffffff"), 1))
    for col, row in grid.cells(inspected=run):
        left, top = grid.corner(col, row)
        mode = grid.mode(col, row)
        painter.setBrush(QColor("#bfbfbf" if run else colors.get(mode, MODE_COLORS[mode])))
        rect = QRectF(cx + left * scale, cy + top * scale, grid.width * scale, grid.height * scale)
        if grid.inner:
            _paint_inner_die(painter, grid, col, row, rect)
        else:
            painter.drawRect(rect)
    pitch = max(1, int(grid.plan.get("grid_pitch", 1)))
    if pitch > 1:
        painter.setPen(QPen(QColor("#202020"), 2, Qt.DashLine))
        for index in range(int(grid.plan.get("grid_offset", 0)) % pitch, grid.columns, pitch):
            x = int(cx + (grid.left + index * grid.width) * scale)
            painter.drawLine(x, int(y0), x, int(y0 + side))
    painter.restore()
    if grid.plan.get("edge_exclusion_enabled") or grid.partial or grid.inner:
        if not (grid.partial or grid.inner):
            radius = side / 2 * edge_boundary_fraction(grid.plan, grid.radius)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#222222"), 1, Qt.DotLine))
        painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))


class RowPatternDialog(QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sample Plan Row Pattern")
        self.setFixedSize(600, 340)
        layout = QGridLayout(self)
        layout.setColumnMinimumWidth(0, 230)
        layout.setColumnMinimumWidth(1, 300)
        layout.addWidget(QLabel("Starting at Row:"), 0, 0)
        self.start_row = QSpinBox()
        self.start_row.setRange(1, SamplePlanCanvas.GRID)
        self.start_row.setValue(int(state.get("row_offset", 0)) + 1)
        layout.addWidget(self.start_row, 0, 1)
        layout.addWidget(QLabel("Pattern definition:"), 1, 0)
        self.method = QComboBox()
        self.method.addItems(["Number of rows", "Percentage"])
        self.method.setCurrentText(state.get("row_pattern_method", "Number of rows"))
        self.method.currentTextChanged.connect(self._sync_method)
        layout.addWidget(self.method, 1, 1)
        layout.addWidget(QLabel("Inspect rows:"), 2, 0)
        self.row_count = QSpinBox()
        self.row_count.setRange(1, 20)
        self.row_count.setValue(int(state.get("row_count", 1)))
        layout.addWidget(self.row_count, 2, 1)
        layout.addWidget(QLabel("Out of every rows:"), 3, 0)
        self.interval = QSpinBox()
        self.interval.setRange(1, 20)
        self.interval.setValue(int(state.get("row_interval", 2)))
        layout.addWidget(self.interval, 3, 1)
        layout.addWidget(QLabel("Rows to inspect:"), 4, 0)
        self.percentage = QDoubleSpinBox()
        self.percentage.setRange(1.0, 100.0)
        self.percentage.setSuffix(" %")
        self.percentage.setValue(float(state.get("row_percentage", 50.0)))
        layout.addWidget(self.percentage, 4, 1)
        finish = QPushButton("Apply")
        finish.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(finish, 6, 0)
        layout.addWidget(cancel, 6, 1)
        self._sync_method()

    def _sync_method(self):
        by_percentage = self.method.currentText() == "Percentage"
        self.row_count.setEnabled(not by_percentage)
        self.percentage.setEnabled(by_percentage)


class MasterSamplePlanDialog(QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.result_state = deepcopy(state)
        self.setWindowTitle("Sample Plan - More")
        self.resize(620, 500)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Master Sample Plan"))
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.addItems(sorted(self.result_state.get("master_plans", {}).keys()))
        layout.addWidget(self.name)
        actions = QHBoxLayout()
        store = QPushButton("Store")
        store.clicked.connect(self._store)
        load = QPushButton("Load")
        load.clicked.connect(self._load)
        actions.addWidget(store)
        actions.addWidget(load)
        layout.addLayout(actions)
        more_actions = QGridLayout()
        for index, (label, handler) in enumerate(
            (
                ("Die Inspection Pattern", self._pattern),
                ("Toggle Legend", self._legend),
                ("Customize Colors", self._colors),
                ("Import KLARF Sample Plan", self._import_klarf),
            )
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            more_actions.addWidget(button, index // 2, index % 2)
        layout.addLayout(more_actions)
        legend = QGridLayout()
        legend.addWidget(QLabel("Die Pattern / Legend"), 0, 0, 1, 2)
        for row, mode in enumerate(SELECTION_MODES, start=1):
            swatch = QFrame()
            swatch.setFixedSize(18, 18)
            swatch.setStyleSheet(f"background: {MODE_COLORS[mode]}; border: 1px solid #555;")
            legend.addWidget(swatch, row, 0)
            legend.addWidget(QLabel(mode), row, 1)
        layout.addLayout(legend)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _store(self):
        name = self.name.currentText().strip()
        if not name:
            QMessageBox.warning(self, "Master Sample Plan", "Enter a name for the master sample plan.")
            return
        snapshot = deepcopy(self.result_state)
        snapshot.pop("master_plans", None)
        self.result_state.setdefault("master_plans", {})[name] = snapshot
        if self.name.findText(name) < 0:
            self.name.addItem(name)

    def _load(self):
        name = self.name.currentText().strip()
        saved = self.result_state.get("master_plans", {}).get(name)
        if not saved:
            QMessageBox.warning(self, "Master Sample Plan", "Select a stored master sample plan.")
            return
        plans = deepcopy(self.result_state.get("master_plans", {}))
        self.result_state = normalized_sample_plan(saved)
        self.result_state["master_plans"] = plans

    def _pattern(self):
        dialog = DieInspectionPatternDialog(
            self.result_state.get("inspection_pattern"),
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.result_state["inspection_pattern"] = dialog.result_pattern
            self.result_state["overrides"].update(
                pattern_overrides(
                    dialog.result_pattern,
                    mode=self.result_state.get("selection_mode", "Primary Threshold"),
                )
            )

    def _legend(self):
        dialog = SamplePlanLegendDialog(self.result_state.get("colors"), self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _colors(self):
        dialog = SamplePlanColorsDialog(self.result_state.get("colors"), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.result_state["colors"] = dialog.result_colors

    def _import_klarf(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import KLARF Sample Plan",
            "",
            "KLARF Files (*.001 *.klarf);;All Files (*.*)",
        )
        if not path:
            return
        try:
            sites = parse_klarf_sample_plan(
                Path(path).read_text(encoding="utf-8", errors="ignore")
            )
        except OSError as exc:
            QMessageBox.warning(self, "Import KLARF Sample Plan", str(exc))
            return
        if not sites:
            QMessageBox.warning(
                self,
                "Import KLARF Sample Plan",
                "The selected file does not contain a SampleTestPlan section.",
            )
            return
        self.result_state["overrides"] = klarf_overrides(sites)
        self.result_state["klarf_source"] = path


class DieInspectionPatternDialog(QDialog):
    def __init__(self, pattern=None, parent=None):
        super().__init__(parent)
        pattern = deepcopy(pattern or default_sample_plan()["inspection_pattern"])
        self.result_pattern = pattern
        self.setWindowTitle("Die Inspection Pattern")
        self.resize(520, 460)
        layout = QVBoxLayout(self)
        size = QHBoxLayout()
        self.rows = QSpinBox()
        self.rows.setRange(1, 8)
        self.rows.setValue(int(pattern.get("rows", 2)))
        self.columns = QSpinBox()
        self.columns.setRange(1, 8)
        self.columns.setValue(int(pattern.get("columns", 2)))
        size.addWidget(QLabel("Rows:"))
        size.addWidget(self.rows)
        size.addWidget(QLabel("Columns:"))
        size.addWidget(self.columns)
        layout.addLayout(size)
        self.table = QTableWidget()
        self.table.horizontalHeader().setVisible(False)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)
        self.rows.valueChanged.connect(self._rebuild)
        self.columns.valueChanged.connect(self._rebuild)
        actions = QHBoxLayout()
        for text, handler in (
            ("Fill", lambda: self._set_all(True)),
            ("Clear", lambda: self._set_all(False)),
            ("Invert", self._invert),
            ("Delete", self._default),
        ):
            button = QPushButton(text)
            button.clicked.connect(handler)
            actions.addWidget(button)
        layout.addLayout(actions)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        apply_button = QPushButton("Apply Pattern")
        apply_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(apply_button)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self._rebuild()
        cells = pattern.get("cells") or []
        for row in range(min(self.rows.value(), len(cells))):
            for column in range(min(self.columns.value(), len(cells[row]))):
                self.table.item(row, column).setCheckState(
                    Qt.Checked if cells[row][column] else Qt.Unchecked
                )

    def _rebuild(self):
        previous = self._cells() if self.table.rowCount() else []
        self.table.setRowCount(self.rows.value())
        self.table.setColumnCount(self.columns.value())
        for row in range(self.rows.value()):
            for column in range(self.columns.value()):
                checked = (
                    previous[row][column]
                    if row < len(previous) and column < len(previous[row])
                    else True
                )
                item = QTableWidgetItem("")
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
                self.table.setItem(row, column, item)

    def _cells(self):
        return [
            [
                self.table.item(row, column).checkState() == Qt.Checked
                for column in range(self.table.columnCount())
            ]
            for row in range(self.table.rowCount())
        ]

    def _set_all(self, checked):
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                self.table.item(row, column).setCheckState(
                    Qt.Checked if checked else Qt.Unchecked
                )

    def _invert(self):
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                item.setCheckState(
                    Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked
                )

    def _default(self):
        self.rows.setValue(1)
        self.columns.setValue(1)
        self._set_all(True)

    def _finish(self):
        self.result_pattern = {
            "rows": self.rows.value(),
            "columns": self.columns.value(),
            "cells": self._cells(),
        }
        self.accept()


class SamplePlanLegendDialog(QDialog):
    def __init__(self, colors=None, parent=None):
        super().__init__(parent)
        colors = {**MODE_COLORS, **(colors or {})}
        self.setWindowTitle("Sample Plan Legend")
        self.setFixedSize(440, 320)
        layout = QGridLayout(self)
        for row, mode in enumerate(SELECTION_MODES):
            swatch = QFrame()
            swatch.setFixedSize(24, 24)
            swatch.setStyleSheet(
                f"background: {colors[mode]}; border: 1px solid #555;"
            )
            layout.addWidget(swatch, row, 0)
            layout.addWidget(QLabel(mode), row, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close, len(SELECTION_MODES), 1)


class SamplePlanColorsDialog(QDialog):
    def __init__(self, colors=None, parent=None):
        super().__init__(parent)
        if isinstance(colors, dict) and "categories" in colors:
            self.scheme = normalized_display_color_scheme(colors)
        else:
            self.scheme = default_display_color_scheme()
            self.scheme["categories"]["Setup"].update(colors or {})
        self.result_scheme = None
        self.result_colors = deepcopy(self.scheme["categories"]["Setup"])
        self._loading = False
        self.setWindowTitle("Color Preferences - Display")
        self.resize(720, 520)
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Scheme Name"), 0, 0)
        self.scheme_name = QLineEdit(self.scheme.get("name", "Default"))
        layout.addWidget(self.scheme_name, 0, 1)
        layout.addWidget(QLabel("Category"), 1, 0)
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.addItems(self.scheme["categories"].keys())
        self.category.currentTextChanged.connect(self._load_category)
        layout.addWidget(self.category, 1, 1)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Item", "Color"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self._choose_color)
        layout.addWidget(self.table, 2, 0, 1, 4)
        apply_button = QPushButton("Apply")
        apply_button.clicked.connect(self._capture_category)
        save_all = QPushButton("Save All")
        save_all.clicked.connect(self._save_all)
        load = QPushButton("Load .cps")
        load.clicked.connect(self._load_file)
        restore = QPushButton("Restore All")
        restore.clicked.connect(self._restore_all)
        restore_category = QPushButton("Restore Category")
        restore_category.clicked.connect(self._restore_category)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for column, button in enumerate(
            (apply_button, save_all, load, restore, restore_category, ok, cancel)
        ):
            layout.addWidget(button, 3 + column // 4, column % 4)
        self._load_category(self.category.currentText())

    def _capture_category(self):
        if self._loading:
            return True
        category = self.category.currentText().strip()
        if not category:
            QMessageBox.warning(self, "Color Preferences", "Enter a category name.")
            return False
        values = {}
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text().strip()
            color = self.table.item(row, 1).text().strip()
            if not name or not QColor(color).isValid():
                QMessageBox.warning(self, "Color Preferences", "Each item requires a valid color.")
                return False
            values[name] = color
        self.scheme["categories"][category] = values
        self.scheme["name"] = self.scheme_name.text().strip() or "Default"
        if self.category.findText(category) < 0:
            self.category.addItem(category)
        return True

    def _load_category(self, category):
        if not category:
            return
        values = self.scheme["categories"].get(category, {})
        self._loading = True
        self.table.setRowCount(len(values))
        for row, (name, color) in enumerate(values.items()):
            self.table.setItem(row, 0, QTableWidgetItem(name))
            item = QTableWidgetItem(color)
            item.setBackground(QColor(color))
            self.table.setItem(row, 1, item)
        self._loading = False

    def _choose_color(self, row, column):
        if column not in (0, 1):
            return
        color_item = self.table.item(row, 1)
        selected = QColorDialog.getColor(QColor(color_item.text()), self, "Change Color")
        if selected.isValid():
            color_item.setText(selected.name())
            color_item.setBackground(selected)

    def _restore_all(self):
        self.scheme = default_display_color_scheme()
        self.scheme_name.setText("Default")
        self.category.clear()
        self.category.addItems(self.scheme["categories"].keys())
        self._load_category(self.category.currentText())

    def _restore_category(self):
        category = self.category.currentText().strip()
        self.scheme["categories"][category] = deepcopy(DISPLAY_COLOR_DEFAULTS.get(category, {}))
        self._load_category(category)

    def _save_all(self):
        if not self._capture_category():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Color Preferences - Display", f"{self.scheme['name']}.cps", "Color Preference Scheme (*.cps)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".cps":
            target = target.with_suffix(".cps")
        try:
            target.write_text(serialize_display_color_scheme(self.scheme), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Color Preferences", str(exc))

    def _load_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Color Preferences - Display", "", "Color Preference Scheme (*.cps)"
        )
        if not path:
            return
        try:
            self.scheme = parse_display_color_scheme(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Color Preferences", str(exc))
            return
        self.scheme_name.setText(self.scheme["name"])
        self.category.clear()
        self.category.addItems(self.scheme["categories"].keys())
        self._load_category(self.category.currentText())

    def _finish(self):
        if not self._capture_category():
            return
        self.result_scheme = normalized_display_color_scheme(self.scheme)
        self.result_colors = deepcopy(self.result_scheme["categories"].get("Setup", MODE_COLORS))
        self.accept()

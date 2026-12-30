from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from math import hypot
from pathlib import Path
import re

from ...display_colors import (
    DISPLAY_COLOR_DEFAULTS, MODE_COLORS, default_display_color_scheme, display_colors, display_owner,
    normalized_display_color_scheme, parse_display_color_scheme, serialize_display_color_scheme,
)
from ...machine_profile import MIN_EDGE_UM
from ...recipe_store import klarf_directory
from ..die_grid import InspectionGrid, edge_boundary_fraction
from ..master_sample_plan import MASTER_NAME, TEST_LOCAL_PLANS, sample_plan_snapshot, stored_master
from ..swath_coverage import coverage_setting
from ...qt_compat import (
    QAbstractItemView,
    QBrush,
    QPainterPath,
    QRectF,
    QColor,
    QComboBox,
    QColorDialog,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPainter,
    QPen,
    QPixmap,
    QPushButton,
    QRadioButton,
    QRegion,
    QScrollArea,
    QSize,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QTimer,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


SELECTION_MODES = ["Primary Threshold", "Secondary Threshold", "Do Not Inspect", "Do Not Report"]
ROW_PRESETS = {
    "25% of rows": (1, 4),
    "50% of rows": (1, 2),
    "75% of rows": (3, 4),
    "100% of rows": (1, 1),
}
ROW_KEYS = ("row_offset", "row_count", "row_interval", "row_pattern_method", "row_percentage")
MAX_GRID_PITCH = 8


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
        mark = QColor(color)
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(mark, 1))
        painter.drawRect(8, 6, 11, 15)
        painter.drawRect(23, 6, 11, 15)
        if kind == "do_not_report":
            for left in (8, 23):
                painter.drawLine(left + 2, 8, left + 9, 19)
                painter.drawLine(left + 9, 8, left + 2, 19)
    elif kind in {"entire", "edge", "outside", "inside"}:
        white = QColor("#ffffff")
        if kind == "inside":
            painter.setBrush(white)
            painter.drawEllipse(8, 1, 26, 26)
        radius = 9 if kind == "inside" else 13
        disc = QRectF(21 - radius, 14 - radius, 2 * radius, 2 * radius)
        painter.setBrush(QColor(color))
        painter.drawEllipse(disc)
        if kind == "outside":
            painter.setBrush(white)
            painter.drawEllipse(13, 6, 16, 16)
        elif kind == "edge":
            # Stepped inner contour distinguishes row ends from a continuous band.
            for i, width in enumerate((6, 12, 16, 18, 16, 12, 6)):
                painter.fillRect(21 - width // 2, 4 + 3 * i, width, 3, white)
        else:
            clip = QPainterPath()
            clip.addEllipse(disc)
            painter.setClipPath(clip)
            painter.setPen(QPen(QColor(0, 0, 0, 36), 1))
            for offset in range(-12, 13, 4):
                painter.drawLine(21 + offset, 1, 21 + offset, 27)
                painter.drawLine(8, 14 + offset, 34, 14 + offset)
    elif kind == "rows":
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(9, 1, 24, 24)
        painter.setClipRegion(QRegion(9, 1, 24, 24, QRegion.Ellipse))
        painter.setPen(QPen(QColor(color), 3))
        for y_value in range(5, 24, 5):
            painter.drawLine(8, y_value, 34, y_value)
        painter.setClipping(False)
    elif kind == "store":
        painter.setBrush(QColor("#6c9fc7"))
        painter.drawRoundedRect(10, 2, 22, 23, 2, 2)
        painter.setBrush(QColor("#edf3f7"))
        painter.drawRect(14, 2, 13, 8)
        painter.fillRect(23, 3, 3, 6, QColor("#35526c"))
        painter.drawRect(14, 14, 14, 11)
        for y in (17, 20, 23):
            painter.drawLine(16, y, 26, y)
    elif kind == "load":
        painter.setBrush(QColor("#78d779"))
        painter.drawEllipse(9, 2, 24, 24)
        painter.setClipRegion(QRegion(10, 3, 22, 22, QRegion.Ellipse))
        painter.setPen(QPen(QColor("#489856"), 1))
        for offset in range(-8, 9, 4):
            painter.drawLine(21 + offset, 2, 21 + offset, 26)
            painter.drawLine(9, 14 + offset, 33, 14 + offset)

    painter.end()
    return QIcon(pixmap)


def default_sample_plan() -> dict:
    return {
        "inspection_type": "Full Die",
        "partial_die_edge_exclusion_um": float(MIN_EDGE_UM),
        "selection_mode": "Primary Threshold",
        "coverage": 100.0,
        "coverage_basis": "Die Based",
        "edge_exclusion_enabled": False,
        "edge_exclusion_method": "In microns",
        "edge_exclusion_value": 4500.0,
        "allow_partial_die": False,
        "row_interval": 2,
        "row_offset": 0,
        "row_count": 1,
        "row_pattern_method": "Number of rows",
        "row_percentage": 50.0,
        "grid_pitch": 1,
        "grid_offset": 0,
        "overrides": {},
        "inspection_pattern": {"rows": 2, "columns": 2, "cells": [[True, True], [True, True]]},
        "colors": deepcopy(MODE_COLORS),
        "klarf_source": "",
    }


def normalized_sample_plan(state: dict | None) -> dict:
    result = default_sample_plan()
    if state:
        result.update(deepcopy(state))
    if result["selection_mode"] not in SELECTION_MODES:
        result["selection_mode"] = "Primary Threshold"
    result["overrides"] = {
        str(key): value
        for key, value in deepcopy(result.get("overrides") or {}).items()
        if value in SELECTION_MODES and value != "Primary Threshold"
    }
    result["inspection_pattern"] = deepcopy(
        result.get("inspection_pattern") or default_sample_plan()["inspection_pattern"]
    )
    result["colors"] = {**MODE_COLORS, **deepcopy(result.get("colors") or {})}
    result["coverage"] = coverage_setting(result["coverage"])
    result["grid_pitch"] = min(MAX_GRID_PITCH, max(1, int(result["grid_pitch"] or 1)))
    result["grid_offset"] = int(result["grid_offset"] or 0) % result["grid_pitch"]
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


def _row_counts(state: dict) -> tuple[int, int]:
    interval = max(1, int(state.get("row_interval", 2)))
    if state.get("row_pattern_method") == "Percentage":
        count = round(interval * float(state.get("row_percentage", 50.0)) / 100.0)
    else:
        count = int(state.get("row_count", 1))
    return max(1, min(interval, count)), interval


def sample_plan_rows(state: dict, grid=31) -> list[int]:
    count, interval = _row_counts(state)
    start = max(0, min(grid - 1, int(state.get("row_offset", 0))))
    return [
        row
        for row in range(start, grid)
        if (row - start) % interval < count
    ]


def parse_klarf_sample_plan(text):
    match = re.search(r"(?:^|;)\s*SampleTestPlan\s+([0-9]+)\s+([^;]*);", text, re.I | re.M)
    if not match:
        return []
    # A truncated record must not silently turn a full scan into a partial one.
    fields = match.group(2).split()
    try:
        if len(fields) != 2 * int(match.group(1)) or any(not re.fullmatch(r"[+-]?[0-9]+", v) for v in fields):
            return []
        return [[int(fields[i]), int(fields[i + 1])] for i in range(0, len(fields), 2)]
    except ValueError:
        return []


def _store_klarf(directory, source, data):
    """Keep the validated bytes even if the source share changes after reading."""
    target = directory / source.name
    if source == target:
        return source
    index = 0
    while True:
        try:
            output = target.open("xb")
        except FileExistsError:
            if target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data:
                return target
            index += 1
            target = directory / f"{source.stem} ({index}){source.suffix}"
            continue
        try:
            with output:
                output.write(data)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return target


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


def _load_master_plan(current):
    plans = current.get("master_plans")
    saved = stored_master(plans)
    if saved is None:
        return None
    plan = normalized_sample_plan(sample_plan_snapshot(saved))
    for key in TEST_LOCAL_PLANS:
        if key in current:
            plan[key] = current[key]
    plan.update(master_plans=plans, loaded_from_master=True)
    return plan


class SamplePlanDialog(QDialog):
    def __init__(self, state=None, inner_die_defined=False, parent=None, *, wafer_map=None, embedded=False,
                 random_mode=False, klarf_dir=None):
        super().__init__(parent)
        self.klarf_dir = Path(klarf_dir) if klarf_dir else klarf_directory()
        self.state = normalized_sample_plan(state)
        self._local_scheme = None
        layout = dict(wafer_map or {})
        layout.setdefault("inner_die_defined", inner_die_defined)
        self.wafer_map = layout
        self.grid = InspectionGrid(self.state, layout)
        self.state = self.grid.plan
        self.random_mode = random_mode
        self.mode_chosen = False
        # Preserve any VI data from older recipes without editing it in Sample Plan.
        self.vi_plan = self.state.pop("vi_sample_plan", None)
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
            "QDialog { background: #e2e0d8; }"
            "QFrame#controls { background: #e1e1e5; border-left: 1px solid #aaa9a4; }"
            "QFrame#sampleOptions { background: #e1e1e5; }"
            "QFrame#controls QSpinBox, QFrame#controls QDoubleSpinBox, QFrame#controls QComboBox "
            "{ min-height: 20px; padding: 0 2px; }"
            "QFrame#controls QPushButton { min-height: 20px; padding: 1px 5px; }"
        )
        root = QHBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(0)
        self.command_buttons = {}

        center = QVBoxLayout()
        center.setSpacing(3)
        self.canvas = SamplePlanCanvas(self.state, self._canvas_changed, grid=self.grid)
        center.addWidget(self.canvas, 1)
        self.legend = SamplePlanLegendDialog(self.state["colors"], self)
        self.status = QLabel()
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        center.addWidget(self.status)
        self.guidance = QLabel()
        self.guidance.setAlignment(Qt.AlignCenter)
        self.guidance.setWordWrap(True)
        center.addWidget(self.guidance)
        footer = QHBoxLayout()
        footer.setContentsMargins(6, 0, 6, 4)
        self.undo_button = QPushButton("Undo")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.clicked.connect(self.canvas.redo)
        finish = self.finish_button = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for button in (finish, cancel):
            button.setMinimumWidth(92)
        footer.addWidget(self.undo_button)
        footer.addWidget(self.redo_button)
        footer.addStretch(1)
        footer.addWidget(finish)
        footer.addWidget(cancel)
        center.addLayout(footer)
        root.addLayout(center, 1)
        if embedded:
            self.canvas.setMinimumSize(240, 240)
        # Keep the master and grid controls reachable while scrolling the pattern editor.
        sidebar = QFrame()
        sidebar.setObjectName("controls")
        column = QVBoxLayout(sidebar)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.settings_panel = self._settings_panel()
        controls = self.settings_scroll = QScrollArea()
        controls.setFrameShape(QFrame.NoFrame)
        controls.setWidgetResizable(True)
        controls.setWidget(self.settings_panel)
        sidebar.setFixedWidth(self.settings_panel.minimumWidth() + controls.verticalScrollBar().sizeHint().width() + 1)
        column.addWidget(controls, 1)
        fixed = QVBoxLayout()
        fixed.setContentsMargins(8, 0, 8, 5)
        fixed.setSpacing(3)
        self._add_master_controls(fixed)
        self._add_grid_controls(fixed)
        column.addLayout(fixed)
        root.addWidget(sidebar)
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
        button.setFixedSize(width, 49)
        button.setCheckable(checkable)
        if checkable:
            button.setAutoExclusive(True)
        button.clicked.connect(handler)
        return button

    def _settings_panel(self):
        panel = QFrame()
        panel.setObjectName("sampleOptions")
        panel.setMinimumWidth(398)
        panel.setStyleSheet(
            "QToolButton { background: #f3f2ea; border: 1px solid transparent; padding: 0; font-size: 11px; }"
            "QToolButton:hover { border-color: #8d8980; }"
            "QToolButton:checked { background: #ffffff; border-color: #5d8fc2; }"
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 2, 8, 8)
        layout.setSpacing(3)

        heading = QHBoxLayout()
        self.heading = QLabel("Choose Sample Options")
        self.heading.setStyleSheet("font-weight: bold; color: #47464a;")
        heading.addWidget(self.heading)
        heading.addStretch(1)
        more_button = QPushButton("MORE")
        arrow = QPixmap(9, 5)
        arrow.fill(Qt.transparent)
        painter = QPainter(arrow)
        for y in range(5):
            painter.fillRect(y, y, 9 - 2 * y, 1, QColor("white"))
        painter.end()
        more_button.setLayoutDirection(Qt.RightToLeft)
        more_button.setIcon(QIcon(arrow))
        more_button.setIconSize(arrow.size())
        more_button.setFixedSize(72, 24)
        more_button.setStyleSheet(
            "QPushButton { color: white; font-weight: bold; border-radius: 3px;"
            " background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #9c9ba0, stop:1 #46454a); }"
            "QPushButton:hover, QPushButton:pressed { background: #55545b; }"
        )
        self.more_menu = QMenu(more_button)
        self.more_menu.setLayoutDirection(Qt.LeftToRight)
        self.more_menu.setStyleSheet(
            "QMenu { background: white; border: 1px solid #777; padding: 2px 0; }"
            "QMenu::item { padding: 5px 22px; }"
            "QMenu::separator { background: #aaa59a; height: 1px; margin: 3px 6px; }"
        )
        self.pattern_action = self.more_menu.addAction("Die Inspection Pattern")
        self.pattern_action.setCheckable(True)
        self.pattern_action.toggled.connect(self._show_pattern)
        self.more_menu.addSeparator()
        self.legend_action = self.more_menu.addAction("Toggle Legend")
        self.legend_action.setCheckable(True)
        self.legend_action.toggled.connect(self._toggle_legend)
        self.legend.finished.connect(lambda: self.legend_action.setChecked(False))
        self.more_menu.addAction("Customize Colors", self._customize_colors)
        self.more_menu.addSeparator()
        self.more_menu.addAction("Import KLARF Sample Plan", self._import_klarf)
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
                if not self.inner_die_defined:
                    button.setToolTip("Set rows and columns in Wafer Map > Define Inner Die first.")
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
        self.mode_icons = mode_icons
        for mode, width, tip in zip(SELECTION_MODES, (99, 111, 81, 81), (
                "Inspect using the primary algorithm parameters.",
                "Inspect using the secondary algorithm parameters.",
                "Skip these die during inspection.",
                "Scan these die but omit their results and area from the report.")):
            button = self._icon_button(
                mode,
                mode_icons[mode],
                lambda checked=False, value=mode: self._set_mode(value),
                color=self.state["colors"][mode],
                width=width,
                checkable=True,
            )
            self.mode_buttons.append(button)
            button.setToolTip(tip)
            mode_row.addWidget(button)
        layout.addWidget(mode_panel)

        layout.addWidget(self._section_label("Apply Mode to Annular"))
        annular_row = QHBoxLayout()
        annular_row.setSpacing(3)
        self.annular_buttons = {}
        for label, icon_kind, handler in (
            ("Entire Wafer", "entire", self._entire_wafer),
            ("Edge Dies", "edge", self._edge),
            ("Outside Dies", "outside", self._outside),
            ("Inside Dies", "inside", self._inside),
        ):
            button = self._icon_button(label, icon_kind, handler, width=92)
            button.setCheckable(True)
            self.annular_buttons[icon_kind] = button
            button.setStyleSheet(
                "QToolButton { background: #d9d7d0; border: 2px outset #eceae4; }"
                "QToolButton:hover { background: #eeede8; }"
                "QToolButton:checked { background: white; border: 2px solid #5d8fc2; }"
                "QToolButton:pressed { border-style: inset; }"
            )
            annular_row.addWidget(button)
            key = label.replace("Dies", "Die")
            self.command_buttons[key] = button
        self.command_buttons["Select Edge"] = self.command_buttons["Edge Die"]
        self.command_buttons["Select Outside"] = self.command_buttons["Outside Die"]
        self.command_buttons["Select Inside"] = self.command_buttons["Inside Die"]
        layout.addLayout(annular_row)

        self.annular_buttons["inside"].setToolTip("Apply the selected mode to die entirely inside the dotted circle.")
        self.annular_buttons["outside"].setToolTip("Apply the selected mode to die crossing or outside the dotted circle.")
        distance_row = QHBoxLayout()
        distance_row.setSpacing(4)
        distance_row.addWidget(QLabel("Distance from edge"))
        self.annular_percent = QDoubleSpinBox()
        self.annular_percent.setDecimals(3)
        self.annular_percent.setRange(0, 100)
        self.annular_percent.setAccessibleName("Percentage of radius")
        self.annular_percent.valueChanged.connect(
            lambda percent: self._set_annular_distance(self.grid.radius * percent / 100)
        )
        distance_row.addWidget(self.annular_percent, 1)
        distance_row.addWidget(QLabel("% of radius ="))
        self.annular_value = QDoubleSpinBox()
        self.annular_value.setDecimals(0)
        self.annular_value.setRange(0, self.grid.radius)
        self.annular_value.setAccessibleName("Distance from edge in microns")
        self.annular_value.valueChanged.connect(self._set_annular_distance)
        distance_row.addWidget(self.annular_value, 1)
        distance_row.addWidget(QLabel("µm"))
        layout.addLayout(distance_row)

        layout.addWidget(self._section_label("Apply Mode to Die Rows"))
        self._add_row_controls(layout)
        self.pattern_panel = DieInspectionPatternPanel(self.canvas.apply_pattern)
        self.pattern_panel.hide()
        layout.addWidget(self.pattern_panel)
        self._add_storage_controls(layout)
        self._add_vi_labels(layout)
        layout.addStretch(1)
        return panel

    def _add_storage_controls(self, layout):
        section, row = self._plan_section("Storage")
        layout.addWidget(section)
        storage = QPushButton("Storage Sample Plan")
        storage.setEnabled(False)
        apply = QPushButton("Apply Test Plan to Storage")
        apply.clicked.connect(self._apply_test_plan_to_storage)
        for button, stretch in ((storage, 9), (apply, 11)):
            button.setFixedHeight(32)
            button.setStyleSheet(
                "QPushButton { background: white; border: 1px solid #90a8be; border-radius: 3px; }"
                "QPushButton:hover { background: #e6f1ff; border-color: #578fc0; }"
                "QPushButton:pressed { background: #cddff3; }"
                "QPushButton:disabled { background: #ededed; color: #a3a3aa; border: none; }"
            )
            row.addWidget(button, stretch)
            self.command_buttons[button.text()] = button

    def _apply_test_plan_to_storage(self):
        plan = sample_plan_snapshot(self.state)
        plan["inner_die_shape"] = self.inner_shape
        plan["selected_count"] = inspectable_die_count(plan, grid=self.grid)
        if plan != self.state.get("storage_sample_plan"):
            self.canvas._snapshot()
            self.state["storage_sample_plan"] = plan
        self.last_action_message = f"Applied test plan to storage for {plan['selected_count']} die. Click Finish to keep it."
        self._changed(False)

    def _add_row_controls(self, layout):
        rows_grid = QGridLayout()
        rows_grid.setHorizontalSpacing(5)
        rows_grid.addWidget(QLabel("Starting at row"), 0, 0)
        self.row_start = QSpinBox()
        self.row_start.setRange(1, self.grid.rows)
        self.row_start.setToolTip("First wafer map row in the pattern. Row numbers start at 1.")
        rows_grid.addWidget(self.row_start, 0, 1)
        self.row_pattern = QComboBox()
        self.row_pattern.addItems(["Number of rows", *ROW_PRESETS])
        self.row_pattern.currentTextChanged.connect(self._select_row_preset)
        rows_grid.addWidget(self.row_pattern, 0, 2, 1, 2)
        rows_grid.addWidget(QLabel("Inspect every"), 1, 0)
        self.row_count_control = QSpinBox()
        self.row_count_control.setRange(1, max(4, self.grid.rows))
        self.row_count_control.setKeyboardTracking(False)
        self.row_count_control.valueChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_count_control, 1, 1)
        rows_grid.addWidget(QLabel("out of"), 1, 2)
        self.row_interval_control = QSpinBox()
        self.row_interval_control.setRange(1, max(4, self.grid.rows))
        self.row_interval_control.setKeyboardTracking(False)
        self.row_interval_control.valueChanged.connect(self._row_controls_changed)
        rows_grid.addWidget(self.row_interval_control, 1, 3)
        rows_apply = self._icon_button("Apply", "rows", self._rows, width=64)
        rows_apply.setCheckable(True)
        rows_apply.setToolTip("Primary and Secondary inspect only the rows in this pattern. "
                              "Do Not Inspect and Do Not Report change only the matching rows.")
        rows_grid.addWidget(rows_apply, 0, 4, 2, 1)
        self.command_buttons["Apply Mode to Die Rows"] = rows_apply
        self.command_buttons["Row Pattern"] = rows_apply
        layout.addLayout(rows_grid)

    @staticmethod
    def _plan_section(name):
        panel = QWidget()
        section = QVBoxLayout(panel)
        section.setContentsMargins(0, 0, 0, 0)
        section.setSpacing(4)
        heading = QHBoxLayout()
        title = QLabel(name)
        title.setStyleSheet("font-weight: bold; color: #4d4b47;")
        heading.addWidget(title)
        rule = QFrame()
        rule.setFixedHeight(2)
        rule.setStyleSheet("border-top: 1px solid #aaa; border-bottom: 1px solid #f4f4f4;")
        heading.addWidget(rule, 1)
        section.addLayout(heading)
        bar = QWidget()
        bar.setStyleSheet("background: #ededed; border: none;")
        bar.setFixedHeight(32)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        section.addWidget(bar)
        return panel, row

    def _add_vi_labels(self, layout):
        self.vi_section, row = self._plan_section("VI")
        for text, stretch in (("VI Sample Plan", 4), ("Apply Test Sample Plan to VI", 6)):
            label = QLabel(text)
            label.setAlignment(Qt.AlignCenter)
            label.setTextInteractionFlags(Qt.NoTextInteraction)
            row.addWidget(label, stretch)
        layout.addWidget(self.vi_section)

    def _add_master_controls(self, layout):
        layout.addWidget(self._section_label("Master Sample Plan"))
        master_row = QHBoxLayout()
        for label, icon, handler in (
            ("Store as Master Plan", "store", self._store_master),
            ("Load Master Plan", "load", self._load_master),
        ):
            button = self._icon_button(label, icon, handler, width=186)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            button.setIconSize(QSize(33, 22))
            button.setFixedHeight(30)
            master_row.addWidget(button)
            self.command_buttons[label] = button
        layout.addLayout(master_row)

    def _sync_master_buttons(self):
        store = self.command_buttons["Store as Master Plan"]
        load = self.command_buttons["Load Master Plan"]
        load.setEnabled(stored_master(self.state.get("master_plans")) is not None)
        store.setToolTip("Replace the recipe master with this test's sample plan.")
        if load.isEnabled():
            load.setToolTip("Apply a copy of the recipe master to this test.")
        else:
            load.setToolTip("Store a master in Test Sample Plan first.")

    def _add_grid_controls(self, layout):
        layout.addWidget(self._section_label("Inspection Grid"))
        grid_row = QHBoxLayout()
        grid_row.setContentsMargins(8, 0, 0, 0)
        grid_row.setSpacing(8)
        grid_row.addWidget(QLabel("Grid Pitch"))
        self.grid_pitch = QSpinBox()
        self.grid_pitch.setRange(1, MAX_GRID_PITCH)
        self.grid_pitch.setAccessibleName("Grid Pitch")
        self.grid_pitch.setToolTip("Number of die columns per inspection grid interval.")
        self.grid_pitch.setFixedWidth(62)
        self.grid_pitch.valueChanged.connect(self._pitch_changed)
        grid_row.addWidget(self.grid_pitch)
        grid_row.addStretch(1)
        grid_row.addWidget(QLabel("Shift Grid"))
        self.grid_shift_left = QPushButton("← Left")
        self.grid_shift_left.clicked.connect(lambda: self._shift_grid(-1))
        self.grid_shift_right = QPushButton("Right →")
        self.grid_shift_right.clicked.connect(lambda: self._shift_grid(1))
        for button in (self.grid_shift_left, self.grid_shift_right):
            button.setFixedWidth(68)
            grid_row.addWidget(button)
        layout.addLayout(grid_row)

    def _sync_grid_controls(self):
        pitch = self.state["grid_pitch"]
        blocked = self.grid_pitch.blockSignals(True)
        self.grid_pitch.setValue(pitch)
        self.grid_pitch.blockSignals(blocked)
        for button, direction in ((self.grid_shift_left, "left"), (self.grid_shift_right, "right")):
            button.setEnabled(pitch > 1)
            button.setToolTip(f"Shift the inspection grid one die to the {direction}."
                              if pitch > 1 else "Increase Grid Pitch above 1 to shift the grid.")

    def _sync_controls(self):
        self._sync_master_buttons()
        self._clear_annular_selection()
        self.mode_chosen = False
        self.state["allow_partial_die"] = self.grid.allowed
        if not self.grid.allowed and self.state["inspection_type"] == "Partial Die":
            self.state["inspection_type"] = "Full Die"
        if not self.inner_die_defined and self.state["inspection_type"] == "Inner Die":
            self.state["inspection_type"] = "Full Die"
        blocked = self.inspection_type.blockSignals(True)
        self.inspection_type.setCurrentText(self.state["inspection_type"])
        self.inspection_type.blockSignals(blocked)
        for name, button in self.inspection_type_buttons.items():
            button.setChecked(name == self.state["inspection_type"])
        self._sync_boundary()
        for button in self.mode_buttons:
            button.setChecked(button.text() == self.state["selection_mode"])
        self._sync_colors()
        self._sync_grid_controls()
        self._load_row_controls()
        self.pattern_panel.load(self.state["inspection_pattern"])
        self._sync_annular_distance()

    def _sync_boundary(self):
        target = ("die intersecting the inspection boundary" if self.grid.partial or self.grid.inner
                  else "the first and last valid die in each row")
        self.annular_buttons["edge"].setToolTip(
            f"Apply the selected mode to {target}. Other die keep their current settings."
        )
        self.partial_boundary.setToolTip(f"The wafer edge exclusion is always at least {MIN_EDGE_UM} um.")
        self.partial_boundary.setEnabled(self.grid.partial or self.grid.inner)
        blocked = self.partial_boundary.blockSignals(True)
        self.partial_boundary.setValue(self.grid.boundary_um)
        self.partial_boundary.blockSignals(blocked)

    def _set_inspection_type(self, value):
        self._clear_annular_selection()
        self.state["inspection_type"] = value
        if hasattr(self, "partial_boundary"):
            self._sync_boundary()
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

    def _sync_colors(self):
        colors = display_colors(self, "Setup", full=True) or self.state["colors"]
        self.canvas.display_colors = colors
        for button in self.mode_buttons:
            mode = button.text()
            icon = _sample_plan_icon(self.mode_icons[mode], colors[mode])
            button.setIcon(icon)
        self.legend.set_colors(colors)
        self.canvas.update()
        self._sync_annular_icons()

    def _sync_annular_icons(self):
        color = self.canvas.display_colors[self.state["selection_mode"]]
        for kind, button in self.annular_buttons.items():
            button.setIcon(_sample_plan_icon(kind, color))
        self.command_buttons["Row Pattern"].setIcon(_sample_plan_icon("rows", color))

    def _set_mode(self, value):
        first_selection = self.canvas.selection if not self.mode_chosen else None
        self.mode_chosen = True
        if not first_selection and self.state["selection_mode"] != value:
            self._clear_annular_selection()
        self.state["selection_mode"] = value
        self._sync_annular_icons()
        if first_selection:
            self.canvas.apply_region(first_selection.region)
            return
        self._changed()

    def _sync_annular_distance(self):
        distance = self.grid.radius - self.grid.annular_radius
        for control, value in ((self.annular_value, distance),
                               (self.annular_percent, distance * 100 / self.grid.radius)):
            # Reformatting the active spin box mid-keystroke swallows fractional input.
            if control.value() == round(value, control.decimals()):
                continue
            blocked = control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(blocked)

    def _set_annular_distance(self, distance):
        self.state["annular_distance_um"] = float(distance)
        self._sync_annular_distance()
        self.last_action_message = ""
        self._changed()

    def _pitch_changed(self, value):
        self.canvas._snapshot()
        self.state["grid_pitch"] = value
        self.state["grid_offset"] %= value
        self._sync_grid_controls()
        self.last_action_message = ("Grid Pitch 1. Die-to-die inspection." if value == 1 else
                                    f"Grid Pitch {value}. Dashed lines mark each group of {value} die columns.")
        self._changed()

    def _shift_grid(self, amount):
        pitch = self.state["grid_pitch"]
        if pitch == 1:
            return
        self.canvas._snapshot()
        self.state["grid_offset"] = (self.state["grid_offset"] + amount) % pitch
        direction = "left" if amount < 0 else "right"
        self.last_action_message = (
            f"Inspection grid shifted {direction}; phase {self.state['grid_offset'] + 1} of {pitch}."
        )
        self._changed()

    def _entire_wafer(self):
        self.canvas.apply_region("entire")

    def _edge(self):
        self.canvas.apply_region("edge")

    def _outside(self):
        self._select_annulus("outside")

    def _inside(self):
        self._select_annulus("inside")

    def _clear_annular_selection(self):
        self.canvas.selection = None
        self.last_action_message = ""
        self._sync_annular_buttons()

    def _sync_annular_buttons(self):
        active = self.canvas.selection
        selected = active.region if active else None
        for key, button in self.annular_buttons.items():
            button.setChecked(key == selected)
        self.command_buttons["Row Pattern"].setChecked(selected == "rows")

    def _select_annulus(self, region):
        # Allow the first inside/outside choice to be followed by a mode selection.
        # Later scope switches always use the current mode without an extra click.
        region_first = not self.mode_chosen and self.canvas.selection is None
        self.canvas.apply_region(region)
        if region_first:
            self.mode_chosen = False

    def _rows(self):
        count = self.row_count_control.value()
        interval = self.row_interval_control.value()
        self.canvas.apply_rows({
            "row_offset": self.row_start.value() - 1,
            "row_count": count,
            "row_interval": interval,
            "row_percentage": 100 * count / interval,
            "row_pattern_method": "Percentage" if self.row_pattern.currentText() in ROW_PRESETS else "Number of rows",
        })

    def _load_row_controls(self):
        self.row_start.setValue(int(self.state["row_offset"]) + 1)
        self._set_row_counts(*_row_counts(self.state))
        self._row_controls_changed()

    def _set_row_counts(self, count, interval):
        for control, value in ((self.row_count_control, count), (self.row_interval_control, interval)):
            blocked = control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(blocked)

    def _select_row_preset(self, label):
        if label in ROW_PRESETS:
            self._set_row_counts(*ROW_PRESETS[label])

    def _row_controls_changed(self, _value=None):
        count = self.row_count_control.value()
        interval = self.row_interval_control.value()
        if count > interval:
            count = interval = count if self.sender() == self.row_count_control else interval
            self._set_row_counts(count, interval)
        # Preserve the period: 2 out of 4 and 1 out of 2 cover different rows.
        label = next((name for name, pair in ROW_PRESETS.items() if pair == (count, interval)), "Number of rows")
        self.row_pattern.setCurrentText(label)

    def _store_master(self):
        self.state["master_plans"] = {MASTER_NAME: sample_plan_snapshot(self.state)}
        self._sync_master_buttons()
        self.last_action_message = "Master Sample Plan stored. Click Finish to keep it for this recipe."
        self._changed(False)

    def _load_master(self):
        loaded = _load_master_plan(self.state)
        if loaded is None:
            return
        self.state.clear()
        self.state.update(loaded)
        self.canvas.clear_history()
        self._sync_controls()
        self.last_action_message = "Master Sample Plan loaded into the current test."
        self._changed()

    def _more(self):
        button = self.command_buttons["More..."]
        anchor = button.mapToGlobal(button.rect().bottomRight())
        anchor.setX(anchor.x() + 1 - self.more_menu.sizeHint().width())
        anchor.setY(anchor.y() + 1)
        self.more_menu.popup(anchor)

    def _show_pattern(self, show):
        self.pattern_panel.setVisible(show)
        if show:
            # The scroll range changes when the settings layout expands.
            QTimer.singleShot(0, self._reveal_pattern)

    def _reveal_pattern(self):
        if self.pattern_panel.isVisible():
            self.settings_scroll.ensureWidgetVisible(self.pattern_panel, 0, 6)

    def _toggle_legend(self, show):
        if show and not self.legend.testAttribute(Qt.WA_Moved):
            # Leave the wafer and the mode buttons visible.
            corner = self.settings_scroll.mapToGlobal(self.settings_scroll.rect().bottomRight())
            self.legend.move(corner.x() - self.legend.width() - 8, corner.y() - self.legend.height() - 8)
        self.legend.setVisible(show)

    def hideEvent(self, event):
        self.legend_action.setChecked(False)
        super().hideEvent(event)

    def _customize_colors(self):
        owner = display_owner(self)
        current = owner.display_color_scheme if owner else self._local_scheme
        dialog = SamplePlanColorsDialog(current or self.state["colors"], self)
        dialog.on_apply = self._apply_display_colors
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        dialog.deleteLater()

    def _apply_display_colors(self, scheme):
        owner = display_owner(self)
        self.state["colors"] = deepcopy(scheme["categories"]["Setup"])
        if owner:
            owner.apply_display_colors(scheme)
        else:
            self._local_scheme = deepcopy(scheme)
            self._sync_colors()
        self._changed()

    def _import_klarf(self):
        try:
            self.klarf_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Import KLARF Sample Plan", str(exc))
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open", str(self.klarf_dir), "KLARF Files (*.001);;KLARF Files (*.klarf);;All Files (*.*)"
        )
        if not path:
            return
        source = Path(path)
        try:
            data = source.read_bytes()
            sites = parse_klarf_sample_plan(data.decode("utf-8-sig", errors="replace"))
        except OSError as exc:
            QMessageBox.warning(self, "Import KLARF Sample Plan", str(exc))
            return
        if not sites:
            QMessageBox.warning(self, "Import KLARF Sample Plan",
                                "No valid SampleTestPlan record found. Check the site count and coordinates.")
            return
        requested = {tuple(site) for site in sites}
        matches = [cell for cell in self.grid.cells() if self.grid.indices(*cell) in requested]
        if not matches:
            QMessageBox.warning(self, "Import KLARF Sample Plan", "No sites match the current wafer map.")
            return
        try:
            destination = _store_klarf(self.klarf_dir, source, data)
        except OSError as exc:
            QMessageBox.warning(self, "Import KLARF Sample Plan", str(exc))
            return
        self.canvas.import_sites(matches, str(destination))

    def _canvas_changed(self, *, restore_rows=False):
        if restore_rows:
            self._sync_grid_controls()
            self._load_row_controls()
            self.pattern_panel.load(self.state["inspection_pattern"])
        self.mode_chosen = True
        self._sync_annular_buttons()
        self.changed = True
        self.last_action_message = self.canvas.last_action_message
        self._refresh_status()

    def _changed(self, repaint=True):
        self.changed = True
        if repaint:
            self.canvas.update()
        self._refresh_status()

    def _refresh_status(self):
        self.vi_section.setVisible(bool(self.state.get("loaded_from_master")))
        counts = {mode: 0 for mode in SELECTION_MODES}
        children = 0
        for cell in self.grid.cells():
            mode = self.grid.mode(*cell)
            counts[mode] += 1
            if self.grid.inner and mode != "Do Not Inspect":
                children += self.grid.inner_count(*cell)
        self.legend.set_report_visible(counts["Do Not Report"] > 0 or self.state["selection_mode"] == "Do Not Report")
        total = sum(counts.values())
        inspected = total - counts["Do Not Inspect"]
        error, tip = ("", "")
        if self.random_mode:
            error, tip = self.grid.random_row_issues()
        self.guidance.setText(error or tip)
        self.guidance.setVisible(bool(error or tip))
        self.guidance.setStyleSheet("color: #a32722;" if error else "color: #705209;")
        self.finish_button.setEnabled(not error)
        self.undo_button.setEnabled(bool(self.canvas.history))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))
        self.status.setText(
            f"Total Valid Dies {total}   |   Total Inspectable Dies {inspected}   |   "
            f"Inspected {100 * inspected / max(total, 1):.1f}%   |   Coverage {float(self.state['coverage']):g}%\n"
            f"Primary {counts['Primary Threshold']}   |   Secondary {counts['Secondary Threshold']}   |   "
            f"Excluded {counts['Do Not Inspect']}   |   Do Not Report {counts['Do Not Report']}"
            + (f"   |   Complete Inner Dies {children}" if self.grid.inner else "")
            + "\n" + (self.last_action_message or "Click a die or drag across a group to apply the selected mode.")
        )

    def _finish(self):
        if self.random_mode and self.grid.random_row_issues()[0]:
            self._refresh_status()
            return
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
        if self.vi_plan is not None:
            self.result_state["vi_sample_plan"] = deepcopy(self.vi_plan)
        self.accept()


def inspectable_die_count(state, wafer_map=None, *, grid=None) -> int:
    grid = grid or InspectionGrid(state or {}, wafer_map)
    return sum(1 for _ in grid.cells(inspected=True))


@dataclass(frozen=True)
class _SampleSelection:
    region: str
    mode: str
    original: dict
    cells: frozenset


class SamplePlanCanvas(QWidget):
    GRID = 31

    def __init__(self, state, on_change, parent=None, *, grid=None):
        super().__init__(parent)
        self.state = state
        self.on_change = on_change
        self.grid = grid or InspectionGrid(state)
        self.display_colors = state.get("colors", {})
        self.selection = None
        self.history = []
        self.redo_stack = []
        self.last_action_message = ""
        self.setMinimumSize(520, 520)
        self.setMouseTracking(True)
        self.drag_start = self.drag_end = None

    def _geometry(self):
        side = min(self.width(), self.height()) - 26
        return (self.width() - side) / 2, (self.height() - side) / 2, side, side / self.GRID

    def _history_entry(self):
        keys = (*ROW_KEYS, "inspection_pattern", "klarf_source", "loaded_from_master",
                "grid_pitch", "grid_offset", "storage_sample_plan")
        return self.state["overrides"], self.selection, {key: self.state[key] for key in keys if key in self.state}

    def _snapshot(self):
        self.history.append(self._history_entry())
        self.history = self.history[-30:]
        self.redo_stack.clear()

    def clear_history(self):
        self.selection = None
        self.history.clear()
        self.redo_stack.clear()

    def _apply_cells(self, cells, action="Selection", *, region=None, pattern_settings=None):
        cells = frozenset(cell for cell in cells if self.grid.eligible(*cell))
        mode = self.state["selection_mode"]
        current = self.state["overrides"]
        # Consecutive scopes in one mode are alternatives. Rebuild from the assignments
        # that preceded the first click so a narrower scope restores all other dies.
        base = current
        if region and self.selection:
            base = self.selection.original
        updated = base.copy()
        # A threshold pattern defines the full scan. Exclusion and reporting
        # modes only modify the matched rows of the existing plan.
        if region in ("rows", "pattern") and mode in ("Primary Threshold", "Secondary Threshold"):
            for cell in self.grid.cells():
                if cell not in cells:
                    updated[self.grid.key(*cell)] = "Do Not Inspect"
        for col, row in cells:
            key = self.grid.key(col, row)
            if mode == "Primary Threshold":
                updated.pop(key, None)
            else:
                updated[key] = mode
        selection = _SampleSelection(region, mode, base, cells) if region else None
        changed = sum(current.get(key) != updated.get(key) for key in current.keys() | updated.keys())
        pattern_changed = pattern_settings and any(self.state.get(k) != v for k, v in pattern_settings.items())
        if changed or pattern_changed or (self.selection and selection and self.selection != selection):
            self._snapshot()
        if pattern_settings:
            self.state.update(pattern_settings)
        self.state["overrides"] = updated
        self.selection = selection
        self.last_action_message = (
            f"{action}: applied {mode} to {len(cells)} die; {changed} changed."
        )
        if region == "rows":
            self.last_action_message += f"  {len({row for _, row in cells})} rows selected."
        self.update()
        self.on_change()

    def apply_region(self, region):
        grid = self.grid
        if region == "entire":
            # Include previously skipped dies and respect the current inspection type.
            self._apply_cells(grid.cells(), "Entire Wafer", region=region)
            return
        if region == "edge":
            self._apply_cells(grid.edge_cells(), "Edge Die", region=region)
            return
        if region in ("inside", "outside"):
            boundary = grid.annular_radius
            inside = region == "inside"
            cells = (cell for cell in grid.cells() if (grid.distances(*cell)[1] <= boundary) == inside)
            self._apply_cells(cells, "Inside Die" if inside else "Outside Die", region=region)

    def apply_rows(self, settings=None):
        selected_rows = sample_plan_rows(settings or self.state, self.grid.rows)
        cells = [
            (col, row)
            for row in selected_rows
            for col in range(self.grid.columns)
        ]
        self._apply_cells(cells, "Row Pattern", region="rows", pattern_settings=settings)

    def apply_pattern(self, pattern):
        mask = pattern["cells"]
        cells = ((c, r) for c, r in self.grid.cells()
                 if mask[r % pattern["rows"]][c % pattern["columns"]])
        self._apply_cells(cells, "Die Inspection Pattern", region="pattern",
                          pattern_settings={"inspection_pattern": pattern})

    def import_sites(self, matches, path):
        self._snapshot()
        self.selection = None
        included = set(matches)
        self.state["overrides"] = {self.grid.key(*cell): "Do Not Inspect"
                                   for cell in self.grid.cells() if cell not in included}
        self.state.pop("loaded_from_master", None)
        self.state["klarf_source"] = path
        self.last_action_message = f"Imported {len(included)} die from {Path(path).name}."
        self.update()
        self.on_change()

    def _restore(self, source, destination):
        destination.append(self._history_entry())
        self.state["overrides"], selection, settings = source.pop()
        self.state.pop("loaded_from_master", None)
        self.state.pop("storage_sample_plan", None)
        self.state.update(settings)
        self.selection = selection if selection and selection.mode == self.state["selection_mode"] else None

    def undo(self):
        if not self.history:
            self.last_action_message = "Undo: no earlier Sample Plan change."
            self.on_change()
            return
        self._restore(self.history, self.redo_stack)
        self.last_action_message = "Undo: restored the previous Sample Plan."
        self.update()
        self.on_change(restore_rows=True)

    def redo(self):
        if not self.redo_stack:
            self.last_action_message = "Redo: no later Sample Plan change."
            self.on_change()
            return
        self._restore(self.redo_stack, self.history)
        self.last_action_message = "Redo: reapplied the Sample Plan change."
        self.update()
        self.on_change(restore_rows=True)

    def _map_position(self, pos):
        x0, y0, side, _ = self._geometry()
        return 2 * (pos.x() - x0) / side - 1, 1 - 2 * (pos.y() - y0) / side

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_start = self.drag_end = self._mouse_point(event)

    @staticmethod
    def _mouse_point(event):
        return event.position().toPoint() if hasattr(event, "position") else event.pos()

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            self.drag_end = self._mouse_point(event)
            self.update()
            return
        point = self.grid.locate(*self._map_position(self._mouse_point(event)))
        self.setToolTip(
            f"Die Column: {point[0]+1}, Die Row: {point[1]+1}  |  {self.grid.mode(*point[:2])}"
            if point else ""
        )

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag_start is None:
            return
        start, end = self.drag_start, self._mouse_point(event)
        self.drag_start = self.drag_end = None
        self.update()
        if (end - start).manhattanLength() < 4:
            point = self.grid.locate(*self._map_position(end))
            if point:
                self._apply_cells([point[:2]], "Die Selection")
            return
        a, b = (self.grid.recipe_position(*self._map_position(pos)) for pos in (start, end))
        left, right = sorted((a[0], b[0]))
        top, bottom = sorted((a[1], b[1]))
        self._apply_cells(((col, row) for row in range(max(0, top), min(bottom+1, self.grid.rows))
                           for col in range(max(0, left), min(right+1, self.grid.columns))), "Die Selection")

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            colors = {**DISPLAY_COLOR_DEFAULTS["Setup"], **self.display_colors}
            painter.fillRect(self.rect(), QColor(colors["Wafer Exterior"]))
            x0, y0, side, _ = self._geometry()
            painter.setPen(QPen(QColor(colors["Wafer Border"]), 1))
            painter.setBrush(QColor(colors["Wafer Interior"]))
            painter.drawEllipse(QRectF(x0, y0, side, side))
            paint_sample_grid(painter, self.grid, x0, y0, side, palette=colors,
                              selected=self.selection.cells if self.selection else None)
            if self.drag_start is not None:
                painter.setBrush(QColor(90, 161, 255, 55))
                painter.setPen(QPen(QColor("#162f66"), 1, Qt.DashLine))
                painter.drawRect(QRectF(self.drag_start, self.drag_end).normalized())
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


def _map_pen(colors, feature):
    style = {"Origin Die": Qt.DashLine, "Edge Exclusion": Qt.DotLine}.get(feature, Qt.SolidLine)
    return QPen(QColor(colors[feature]), 1, style)


def paint_inspection_grid(painter, plan, left, cell_width, columns, top, height):
    """Draw column boundaries inside the caller's wafer clip."""
    pitch = max(1, int(plan.get("grid_pitch") or 1))
    if pitch == 1:
        return
    offset = int(plan.get("grid_offset") or 0) % pitch
    lines = QPainterPath()
    for col in range(offset, columns, pitch):
        x = int(left + col * cell_width)
        lines.moveTo(x, top)
        lines.lineTo(x, top + height)
    painter.save()
    painter.setBrush(Qt.NoBrush)
    # Alternate light and dark marks to remain visible over streets and filled die.
    painter.setPen(QPen(QColor("#ffffff"), 1))
    painter.drawPath(lines)
    painter.setPen(QPen(QColor("#202020"), 1, Qt.DashLine))
    painter.drawPath(lines)
    painter.restore()


def paint_sample_grid(painter, grid, x0, y0, side, *, run=False, selected=None, palette=None):
    scale = side / grid.diameter
    cx, cy = x0 + side / 2, y0 + side / 2
    radius = grid.inspection_radius * scale
    clip = QPainterPath()
    clip.addEllipse(cx - radius, cy - radius, radius * 2, radius * 2)
    painter.save()
    painter.setClipPath(clip, Qt.IntersectClip)
    colors = {**DISPLAY_COLOR_DEFAULTS["Setup"], **(grid.plan.get("colors") or {}), **(palette or {})}
    fields = set()
    fw, fh = grid.reticle
    rx, ry = grid.reference
    street = QPen(QColor(colors["Street"]), 1)
    for col, row in grid.cells(inspected=run):
        left, top = grid.corner(col, row)
        mode = grid.mode(col, row)
        color = QColor((palette or {}).get("Valid Die", "#bfbfbf") if run else colors[mode])
        painter.setPen(street)
        painter.setBrush(color)
        rect = QRectF(cx + left * scale, cy + top * scale, grid.width * scale, grid.height * scale)
        if not run and mode in ("Do Not Report", "Do Not Inspect"):
            painter.setPen(QPen(color, 1))
            painter.setBrush(QBrush(color, Qt.DiagCrossPattern) if mode == "Do Not Report" else Qt.NoBrush)
            rect = rect.adjusted(1, 1, -1, -1) if min(rect.width(), rect.height()) > 3 else rect
        if not run and not (grid.partial or grid.inner) and (fw > 1 or fh > 1):
            fields.add((col - (col-rx) % fw, row - (row-ry-1) % fh))
        if grid.inner:
            _paint_inner_die(painter, grid, col, row, rect)
        else:
            painter.drawRect(rect)
    painter.setBrush(Qt.NoBrush)
    if selected:
        # Trace the perimeter even if all selected dies already use this threshold.
        contour = QPainterPath()
        w, h = grid.width * scale, grid.height * scale
        for col, row in selected:
            left, top = grid.corner(col, row)
            x, y = cx + left * scale, cy + top * scale
            if (col - 1, row) not in selected:
                contour.moveTo(x, y)
                contour.lineTo(x, y + h)
            if (col + 1, row) not in selected:
                contour.moveTo(x + w, y)
                contour.lineTo(x + w, y + h)
            if (col, row - 1) not in selected:
                contour.moveTo(x, y)
                contour.lineTo(x + w, y)
            if (col, row + 1) not in selected:
                contour.moveTo(x, y + h)
                contour.lineTo(x + w, y + h)
        painter.setPen(QPen(QColor(colors["Selected Die"]), 2))
        painter.drawPath(contour)
    painter.setPen(_map_pen(colors, "Reticle"))
    for cell in fields:
        left, top = grid.corner(*cell)
        painter.drawRect(QRectF(cx + left * scale, cy + top * scale,
                                fw * grid.width * scale, fh * grid.height * scale))
    if not run and grid.eligible(*grid.origin):
        left, top = grid.corner(*grid.origin)
        painter.setPen(_map_pen(colors, "Origin Die"))
        painter.drawRect(QRectF(cx + left * scale, cy + top * scale, grid.width * scale, grid.height * scale))
    paint_inspection_grid(painter, grid.plan, cx + grid.left * scale, grid.width * scale, grid.columns, y0, side)
    painter.restore()
    exclusion = grid.plan.get("edge_exclusion_enabled") or grid.partial or grid.inner
    if run and not exclusion:
        return
    if not exclusion:
        radius = grid.annular_radius * scale
    elif not (grid.partial or grid.inner):
        radius = side / 2 * edge_boundary_fraction(grid.plan, grid.radius)
    painter.setBrush(Qt.NoBrush)
    circle = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
    if not run:
        # The annular selection guide and the inspection limit can be different.
        guide = grid.annular_radius * scale
        if abs(guide - radius) >= 1:
            painter.setPen(QPen(QColor("#444444"), 1, Qt.DotLine))
            painter.drawEllipse(QRectF(cx - guide, cy - guide, guide * 2, guide * 2))
        painter.setPen(QPen(QColor(255, 255, 255, 150), 1))
        painter.drawEllipse(circle)
    painter.setPen(_map_pen(colors, "Edge Exclusion"))
    painter.drawEllipse(circle)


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
        self.setWindowTitle(MASTER_NAME)
        layout = QVBoxLayout(self)
        master_section = QWidget()
        master_layout = QVBoxLayout(master_section)
        master_layout.setContentsMargins(0, 0, 0, 0)
        master_layout.addWidget(QLabel(MASTER_NAME))
        self.name = QComboBox()
        self.name.setEditable(True)
        plans = self.result_state.get("master_plans") or {}
        saved = stored_master(plans)
        if saved:
            self.name.addItem(next(key for key in plans if plans[key] is saved))
        else:
            self.name.setEditText(MASTER_NAME)
        master_layout.addWidget(self.name)
        actions = QHBoxLayout()
        store = QPushButton("Store")
        store.clicked.connect(self._store)
        load = self.load_button = QPushButton("Load")
        load.setEnabled(saved is not None)
        load.clicked.connect(self._load)
        actions.addWidget(store)
        actions.addWidget(load)
        master_layout.addLayout(actions)
        layout.addWidget(master_section)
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
        self.result_state["master_plans"] = {name: sample_plan_snapshot(self.result_state)}
        self.name.clear()
        self.name.addItem(name)
        self.load_button.setEnabled(True)

    def _load(self):
        loaded = _load_master_plan(self.result_state)
        if loaded is None:
            return
        self.result_state = loaded
        self.name.setCurrentIndex(0)


class _PatternSlider(QSlider):
    def __init__(self, orientation, label):
        super().__init__(orientation)
        self.setAccessibleName(label)
        self.setRange(1, 20)
        self.setPageStep(1)
        if orientation == Qt.Horizontal:
            self.setFixedHeight(26)
        else:
            self.setInvertedAppearance(True)
            self.setFixedWidth(26)

    def paintEvent(self, event):
        super().paintEvent(event)
        # The application slider stylesheet suppresses native tick marks.
        painter = QPainter(self)
        painter.setPen(QColor("#97958c"))
        horizontal = self.orientation() == Qt.Horizontal
        length = self.width() if horizontal else self.height()
        for i in range(self.maximum()):
            pos = 6 + round(i * (length - 13) / (self.maximum() - 1))
            if horizontal:
                painter.drawLine(pos, 0, pos, 3)
            else:
                painter.drawLine(0, pos, 3, pos)
        painter.end()


class _PatternGrid(QWidget):
    def __init__(self, edited):
        super().__init__()
        self.cells = [[True]]
        self.edited = edited
        self.setMinimumSize(150, 128)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Inspection pattern die")
        self.setToolTip("Click a die to invert its setting.")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.white)
        rows, columns = len(self.cells), len(self.cells[0])
        for r, row in enumerate(self.cells):
            top, bottom = r * self.height() // rows, (r + 1) * self.height() // rows
            for c, selected in enumerate(row):
                left, right = c * self.width() // columns, (c + 1) * self.width() // columns
                color = QColor("#282832") if selected else QColor("#ffffff")
                painter.fillRect(left, top, right - left - 1, bottom - top - 1, color)
                painter.setPen(QColor("#888780"))
                painter.drawRect(left, top, right - left - 2, bottom - top - 2)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            row = self.cells[((event.pos().y() + 1) * len(self.cells) - 1) // self.height()]
            col = ((event.pos().x() + 1) * len(row) - 1) // self.width()
            row[col] = not row[col]
            self.edited()


def _pattern_icon(action):
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    if action == "Delete":
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#db1717"), 3))
        painter.drawLine(3, 3, 15, 15)
        painter.drawLine(3, 15, 15, 3)
    else:
        painter.fillRect(1, 1, 16, 16, Qt.black if action == "Fill" else Qt.white)
        if action == "Invert":
            for i in range(16):
                painter.fillRect(16 - i, 1 + i, i + 1, 1, Qt.black)
        painter.setPen(QColor("#777777"))
        painter.drawRect(1, 1, 15, 15)
    painter.end()
    return QIcon(pixmap)


class DieInspectionPatternPanel(QWidget):
    """Edit a local tile. Only Apply Pattern changes the wafer or its undo history."""

    def __init__(self, apply_pattern):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(SamplePlanDialog._section_label("Inspection Pattern"))
        body = QGridLayout()
        body.setSpacing(1)
        layout.addLayout(body)
        self.grid = _PatternGrid(self._edited)
        body.addWidget(self.grid, 2, 2)
        body.setColumnStretch(2, 1)
        self.columns = _PatternSlider(Qt.Horizontal, "Columns")
        self.rows = _PatternSlider(Qt.Vertical, "Rows")
        self.setStyleSheet(
            "QSlider::groove { background: #f7f7f7; border: 1px solid #b0aea6; }"
            "QSlider::groove:horizontal { height: 3px; }"
            "QSlider::groove:vertical { width: 3px; }"
            "QSlider::handle { background: #f1f3f0; border: 1px solid #818779; border-radius: 3px; }"
            "QSlider::handle:horizontal { width: 11px; margin: -7px 0; border-bottom: 3px solid #51a34a; }"
            "QSlider::handle:vertical { height: 11px; margin: 0 -7px; border-right: 3px solid #51a34a; }"
        )
        self.columns.valueChanged.connect(self._resize_grid)
        self.rows.valueChanged.connect(self._resize_grid)
        body.addWidget(self.columns, 0, 2)
        body.addWidget(self.rows, 2, 0)
        for direction, arrow, dx, dy in (
            ("left", Qt.LeftArrow, -1, 0), ("right", Qt.RightArrow, 1, 0),
            ("up", Qt.UpArrow, 0, -1), ("down", Qt.DownArrow, 0, 1),
        ):
            button = QToolButton()
            button.setArrowType(arrow)
            button.setFixedSize(14, 14)
            button.setToolTip(f"Shift pattern {direction}")
            button.setStyleSheet("QToolButton { background: transparent; color: #74736c; }"
                                 "QToolButton:hover { background: white; }")
            button.clicked.connect(lambda checked=False, x=dx, y=dy: self._shift(x, y))
            body.addWidget(button, 2 + dy, 2 + dx, Qt.AlignCenter)

        self.preset = QComboBox()
        self.preset.setAccessibleName("Inspection pattern")
        self.preset.addItems(["MyPattern", "Default"])
        self.preset.activated.connect(self._select_preset)
        body.addWidget(self.preset, 0, 4)
        actions = QVBoxLayout()
        actions.setSpacing(1)
        for label, callback in (
            ("Fill", lambda: self._set_all(True)),
            ("Clear", lambda: self._set_all(False)),
            ("Invert", lambda: self._set_all(None)),
            ("Delete", self._default),
        ):
            if label == "Delete":
                separator = QFrame()
                separator.setFrameShape(QFrame.HLine)
                actions.addWidget(separator)
            button = QPushButton(label)
            button.setIcon(_pattern_icon(label))
            button.setIconSize(QSize(18, 18))
            button.setStyleSheet("QPushButton { background: transparent; border: 1px solid transparent;"
                                 " text-align: left; padding-left: 9px; }"
                                 "QPushButton:hover { background: white; border-color: #8d8980; }")
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        self.apply_button = QPushButton("Apply Pattern")
        self.apply_button.setMinimumWidth(100)
        self.apply_pattern = apply_pattern
        self.apply_button.clicked.connect(self._apply)
        actions.addWidget(self.apply_button)
        body.addLayout(actions, 1, 4, 3, 1)

    def load(self, pattern):
        self.saved = pattern
        self._select_preset(0)

    def _select_preset(self, index):
        pattern = self.saved if index == 0 else default_sample_plan()["inspection_pattern"]
        for slider, key in ((self.rows, "rows"), (self.columns, "columns")):
            slider.blockSignals(True)
            slider.setValue(int(pattern.get(key, 2)))
            slider.blockSignals(False)
        self.grid.cells = pattern.get("cells") or []
        self._resize_grid()
        self.preset.setCurrentIndex(index)

    def _default(self):
        self._select_preset(1)

    def _apply(self):
        self.saved = self.pattern()
        self.apply_pattern(self.saved)

    def _resize_grid(self):
        old = self.grid.cells
        rows, columns = self.rows.value(), self.columns.value()
        self.grid.cells = [
            [bool(old[r][c]) if r < len(old) and c < len(old[r]) else True for c in range(columns)]
            for r in range(rows)
        ]
        self.rows.setToolTip(f"Rows: {rows}")
        self.columns.setToolTip(f"Columns: {columns}")
        self._edited()

    def _edited(self):
        self.preset.setCurrentIndex(0)
        self.grid.update()

    def _set_all(self, value):
        self.grid.cells = [[not cell if value is None else value for cell in row] for row in self.grid.cells]
        self._edited()

    def _shift(self, dx, dy):
        cells = self.grid.cells
        self.grid.cells = [row[-dx:] + row[:-dx] for row in cells[-dy:] + cells[:-dy]]
        self._edited()

    def pattern(self):
        return {"rows": self.rows.value(), "columns": self.columns.value(), "cells": deepcopy(self.grid.cells)}


def _legend_swatch(feature, colors):
    tile = QPixmap(20, 20)
    tile.fill(Qt.white)
    painter = QPainter(tile)
    painter.setPen(QPen(QColor("#333333"), 1))
    painter.drawRect(0, 0, 19, 19)
    if feature in ("Primary Threshold", "Secondary Threshold"):
        painter.fillRect(2, 2, 16, 16, QColor(colors[feature]))
    elif feature in ("Do Not Inspect", "Do Not Report"):
        color = QColor(colors[feature])
        painter.setPen(QPen(color, 1))
        if feature == "Do Not Report":
            painter.setBrush(QBrush(color, Qt.DiagCrossPattern))
        painter.drawRect(2, 2, 15, 15)
    elif feature == "Origin Die":
        painter.fillRect(3, 3, 14, 14, QColor(colors["Primary Threshold"]))
        painter.setPen(_map_pen(colors, feature))
        painter.drawRect(2, 2, 15, 15)
    elif feature == "Edge Exclusion":
        painter.fillRect(1, 1, 18, 18, QColor("#7d7d7d"))
        painter.setBrush(Qt.white)
        painter.setPen(_map_pen(colors, feature))
        painter.drawEllipse(2, 2, 15, 15)
    elif feature == "Reticle":
        painter.fillRect(3, 3, 6, 14, QColor("#bfbfbf"))
        painter.fillRect(10, 3, 7, 14, QColor("#bfbfbf"))
        painter.setPen(_map_pen(colors, feature))
        painter.drawRect(2, 2, 15, 15)
    painter.end()
    return tile


class SamplePlanLegendDialog(QDialog):
    def __init__(self, colors=None, parent=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint)
        self.setWindowTitle("Legend")
        self.setObjectName("sampleLegend")
        self.setStyleSheet(
            "QDialog#sampleLegend { background: #0759da; border: 1px solid #003fc3; }"
            "QLabel#legendTitle { color: white; font-weight: bold; font-size: 14px; }"
            "QFrame#legendBody { background: white; border: 2px inset #dadada; }"
            "QFrame#legendBody QLabel { color: black; background: white; font-size: 14px; }"
            "QToolButton#legendClose { background: #e74820; color: white; border: 1px solid white;"
            " border-radius: 2px; font-size: 16px; font-weight: bold; padding: 0; }"
            "QToolButton#legendClose:hover { background: #ff6029; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3, 0, 3, 3)
        layout.setSpacing(0)
        self.setProperty("spacingNormalized", True)
        title = QHBoxLayout()
        title.setContentsMargins(5, 3, 5, 3)
        self.title = QLabel("Legend")
        self.title.setObjectName("legendTitle")
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        title.addWidget(self.title, 1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("legendClose")
        self.close_button.setText("×")
        self.close_button.setAccessibleName("Close")
        self.close_button.setToolTip("Close")
        self.close_button.setFixedSize(18, 18)
        self.close_button.clicked.connect(self.close)
        title.addWidget(self.close_button)
        layout.addLayout(title)
        body = QFrame()
        body.setObjectName("legendBody")
        layout.addWidget(body, 1)
        rows = QGridLayout(body)
        rows.setContentsMargins(9, 7, 12, 9)
        rows.setHorizontalSpacing(3)
        rows.setVerticalSpacing(2)
        self.icons = {}
        self.labels = {}
        for row, (feature, text) in enumerate((
            ("Primary Threshold", "Die to Inspect with Primary Threshold"),
            ("Secondary Threshold", "Die to Inspect with Secondary Threshold"),
            ("Do Not Inspect", "Die to Not Inspect"),
            ("Do Not Report", "Die to Not Report"),
            ("Origin Die", "Origin Die"),
            ("Edge Exclusion", "Edge Exclusion Boundary"),
            ("Reticle", "Reticle"),
        )):
            self.icons[feature] = QLabel()
            self.labels[feature] = QLabel(text)
            rows.addWidget(self.icons[feature], row, 0)
            rows.addWidget(self.labels[feature], row, 1)
        rows.addWidget(QLabel("VI Storage Enabled Die."), len(self.icons), 1)
        rows.setColumnStretch(1, 1)
        rows.setRowStretch(len(self.icons) + 1, 1)
        self.set_colors(colors)
        self.set_report_visible(False)
        self.setMinimumSize(350, 236)
        self.adjustSize()

    def set_colors(self, colors):
        palette = {**DISPLAY_COLOR_DEFAULTS["Setup"], **(colors or {})}
        for feature, icon in self.icons.items():
            icon.setPixmap(_legend_swatch(feature, palette))

    def set_report_visible(self, visible):
        self.icons["Do Not Report"].setVisible(visible)
        self.labels["Do Not Report"].setVisible(visible)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.title.geometry().contains(event.pos()):
            self.windowHandle().startSystemMove()
        else:
            super().mousePressEvent(event)


_ITEM_NAMES = {
    "Primary Threshold": "Die to Inspect with Primary Threshold",
    "Secondary Threshold": "Die to Inspect with Secondary Threshold",
    "Do Not Inspect": "Die to Not Inspect",
    "Do Not Report": "Die to Not Report",
    "Edge Exclusion": "Edge Exclusion Boundary",
}


def _preference_icon(name, colors):
    if name in (*SELECTION_MODES, "Origin Die", "Reticle", "Edge Exclusion") and "Primary Threshold" in colors:
        return QIcon(_legend_swatch(name, colors))
    tile = QPixmap(20, 20)
    tile.fill(Qt.white)
    painter = QPainter(tile)
    painter.setPen(QPen(QColor("#444444"), 1))
    painter.drawRect(0, 0, 19, 19)
    color = QColor(colors[name])
    if name.startswith("Wafer "):
        painter.fillRect(1, 1, 18, 18, QColor(colors.get("Wafer Exterior", "#808080")))
        painter.setPen(QPen(QColor(colors.get("Wafer Border", "#222222")), 1))
        painter.setBrush(QColor(colors.get("Wafer Interior", "#ffffff")))
        painter.drawEllipse(1, 1, 17, 17)
    elif name in ("Stage Mark", "Marked Site", "Actual Die Corner", "Care Area Corner Mark",
                  "Crosshair", "Site Marker"):
        painter.setPen(QPen(color, 2))
        painter.drawLine(10, 1, 10, 18)
        painter.drawLine(1, 10, 18, 10)
    elif name in ("Die Definition Grid", "Die Grid"):
        painter.setPen(QPen(color, 1))
        for offset in (5, 10, 15):
            painter.drawLine(offset, 1, offset, 18)
            painter.drawLine(1, offset, 18, offset)
    elif name in ("Selected Die", "Reference die for reticles"):
        painter.fillRect(1, 1, 18, 18, QColor(colors.get("Valid Die", "#c0c0c0")))
        painter.setPen(QPen(color, 2, Qt.DotLine if name.startswith("Reference") else Qt.SolidLine))
        painter.drawRect(2, 2, 15, 15)
    elif name == "Street":
        painter.fillRect(1, 1, 18, 18, QColor(colors.get("Valid Die", "#c0c0c0")))
        painter.fillRect(1, 8, 18, 4, color)
    else:
        painter.fillRect(1, 1, 18, 18, color)
    painter.end()
    return QIcon(tile)


class SamplePlanColorsDialog(QDialog):
    def __init__(self, colors=None, parent=None):
        super().__init__(parent)
        if isinstance(colors, dict) and "categories" in colors:
            self.scheme = normalized_display_color_scheme(colors)
        else:
            self.scheme = default_display_color_scheme()
            self.scheme["categories"]["Setup"].update(colors or {})
        self.original = deepcopy(self.scheme)
        self.category_defaults = {**deepcopy(self.original["categories"]), **DISPLAY_COLOR_DEFAULTS}
        self.result_scheme = None
        self.result_colors = deepcopy(self.scheme["categories"]["Setup"])
        self.on_apply = None
        self.setWindowTitle("Color Preferences - Display")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setObjectName("colorPreferences")
        self.setProperty("spacingNormalized", True)
        self.setStyleSheet(
            "QDialog#colorPreferences { background: #ece9d8; border: 2px solid #0759da; }"
            "QLabel#colorTitle { color: white; font-weight: bold; font-size: 15px; padding-left: 6px; }"
            "QFrame#colorHeader { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            " stop:0 #2086ff,stop:0.2 #0759da,stop:0.8 #0051d7,stop:1 #1581f5); }"
            "QToolButton#colorClose { background: #da3b18; color: white; border: 1px solid white;"
            " border-radius: 2px; font-size: 18px; font-weight: bold; padding: 0; }"
            "QToolButton#colorClose:hover { background: #ff6030; }"
            "QTableWidget#items { background: white; border: 1px solid #7995b2; font-size: 13px; }"
            "QTableWidget#items::item { padding: 0 3px; }"
            "QTableWidget#items QHeaderView::section { background: #ece9d8; padding: 3px 6px;"
            " font-size: 13px; font-weight: normal; border: 1px outset #eeeeea; }"
            "QDialog#colorPreferences QPushButton { border: 1px solid #32577b; border-radius: 3px;"
            " background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 white,stop:1 #e6e5de);"
            " font-size: 13px; padding: 3px 6px; }"
            "QDialog#colorPreferences QPushButton:hover { border: 1px solid #1266d5; background: #eff7ff; }"
            "QDialog#colorPreferences QPushButton:pressed { background: #cbd9ea; }"
        )
        self.resize(735, 548)
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(0)
        header = QFrame()
        header.setObjectName("colorHeader")
        title = QHBoxLayout(header)
        title.setContentsMargins(0, 4, 4, 4)
        self.title = QLabel(self.windowTitle())
        self.title.setObjectName("colorTitle")
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        title.addWidget(self.title, 1)
        close = QToolButton()
        close.setText("×")
        close.setObjectName("colorClose")
        close.setAccessibleName("Close")
        close.setFixedSize(23, 23)
        close.clicked.connect(self.reject)
        title.addWidget(close)
        root.addWidget(header)
        layout = QGridLayout()
        layout.setContentsMargins(14, 14, 17, 14)
        layout.setHorizontalSpacing(16)
        layout.setVerticalSpacing(22)
        root.addLayout(layout, 1)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("items")
        self.table.setHorizontalHeaderLabels(["Item", "Category", "Color"])
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.table.setIconSize(QSize(19, 19))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(20)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 116)
        self.table.setColumnWidth(2, 106)
        self.table.cellDoubleClicked.connect(self._choose_color)
        layout.addWidget(self.table, 0, 0)
        layout.setColumnStretch(0, 1)
        right = QVBoxLayout()
        right.setSpacing(9)
        right.addWidget(QLabel("Category"))
        self.category = QComboBox()
        self.category.setAccessibleName("Category")
        self.category.setFixedWidth(151)
        self.category.setMinimumHeight(26)
        self.category.activated.connect(self._category_action)
        self.category.currentIndexChanged.connect(self._load_category)
        right.addWidget(self.category)
        right.addStretch(1)
        self._button(right, "Restore Defaults", self._restore_defaults)
        right.addStretch(1)
        self._button(right, "Restore Category", self._restore_category)
        right.addSpacing(17)
        save = self._button(right, "Save All", self._save_all)
        save.setToolTip("Save all categories as a .cps file. Set COLOR_PREF_FILE_DISPLAY in config.xml to use it at startup.")
        self._button(right, "Restore All", self._restore_all)
        layout.addLayout(right, 0, 1)
        bottom = QHBoxLayout()
        self._button(bottom, "OK", self._finish).setDefault(True)
        bottom.addStretch()
        self._button(bottom, "Apply", self._apply)
        bottom.addStretch()
        self._button(bottom, "Cancel", self.reject)
        layout.addLayout(bottom, 1, 0)
        self._populate("Setup")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.pos().y() < self.title.height() + 10:
            self.windowHandle().startSystemMove()
        else:
            super().mousePressEvent(event)

    @staticmethod
    def _button(layout, label, callback):
        button = QPushButton(label)
        button.setMinimumSize(90, 27)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def _populate(self, category):
        self.category.blockSignals(True)
        self.category.clear()
        for name in self.scheme["categories"]:
            self.category.addItem(name, name)
        self.category.insertSeparator(self.category.count())
        self.category.addItems(["New Category…", "Load .cps…"])
        self.category.setCurrentIndex(max(0, self.category.findData(category)))
        self.category.blockSignals(False)
        self._load_category()

    def _category_action(self, index):
        if self.category.itemData(index) is not None:
            return
        self.category.setCurrentIndex(self.category.findData(self.current))
        if index == self.category.count() - 1:
            self._load_file()
            return
        name, ok = QInputDialog.getText(self, "New Category", f"Copy {self.current} colors into category")
        if not ok:
            return
        name = name.strip()
        if not name or self.category.findText(name) >= 0:
            QMessageBox.warning(self, "Color Preferences", "Enter a unique category name.")
            return
        self.scheme["categories"][name] = deepcopy(self.scheme["categories"][self.current])
        self.category_defaults[name] = deepcopy(self.scheme["categories"][name])
        self._populate(name)

    def _load_category(self):
        category = self.category.currentData()
        if not category:
            return
        self.current = category
        values = self.scheme["categories"][category]
        self.table.setRowCount(len(values))
        for row, (name, value) in enumerate(values.items()):
            label = _ITEM_NAMES.get(name, name)
            item = QTableWidgetItem(_preference_icon(name, values), label)
            item.setData(Qt.UserRole, name)
            item.setToolTip(label)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(category))
            sample = QPixmap(18, 18)
            sample.fill(QColor(value))
            painter = QPainter(sample)
            painter.setPen(QColor("#888888"))
            painter.drawRect(0, 0, 17, 17)
            painter.end()
            default = DISPLAY_COLOR_DEFAULTS.get(category, {}).get(name)
            swatch = QTableWidgetItem(QIcon(sample), "App Value" if value == default else QColor(value).name())
            swatch.setToolTip(value)
            self.table.setItem(row, 2, swatch)

    def _choose_color(self, row, column):
        item = self.table.item(row, 0)
        key = item.data(Qt.UserRole)
        values = self.scheme["categories"][self.current]
        selected = QColorDialog.getColor(QColor(values[key]), self, f"Change Color - {item.text()} ({self.current})")
        if selected.isValid():
            values[key] = selected.name()
            self._load_category()
            self.table.selectRow(row)

    def _restore_defaults(self):
        self.scheme = default_display_color_scheme()
        self._populate(self.current)

    def _restore_category(self):
        self.scheme["categories"][self.current] = deepcopy(self.category_defaults[self.current])
        self._load_category()

    def _restore_all(self):
        self.scheme = deepcopy(self.original)
        self._populate(self.current)

    def _save_all(self):
        chooser = QFileDialog(self, "Save Color Preferences - Display")
        chooser.setOption(QFileDialog.DontUseNativeDialog, True)
        chooser.setAcceptMode(QFileDialog.AcceptSave)
        chooser.setNameFilter("Color Preference Schemes (*.cps)")
        chooser.setDefaultSuffix("cps")
        chooser.selectFile(f"{self.scheme['name']}.cps")
        hint = QLabel("To make this the default color scheme, set COLOR_PREF_FILE_DISPLAY "
                      "in config.xml to the saved file path.")
        hint.setWordWrap(True)
        layout = chooser.layout()
        layout.addWidget(hint, layout.rowCount(), 1, 1, layout.columnCount() - 1)
        result = chooser.exec() if hasattr(chooser, "exec") else chooser.exec_()
        chooser.deleteLater()
        if result != QDialog.Accepted or not chooser.selectedFiles():
            return
        target = Path(chooser.selectedFiles()[0])
        if target.suffix.lower() != ".cps":
            target = Path(str(target) + ".cps")
            if target.exists() and QMessageBox.question(
                self, "Save Color Preferences - Display", f"Replace {target.name}?"
            ) != QMessageBox.Yes:
                return
        try:
            target.write_text(serialize_display_color_scheme({**self.scheme, "name": target.stem}), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Color Preferences", str(exc))
            return
        self.scheme["name"] = target.stem

    def _load_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Color Preferences - Display", "", "Color Preference Schemes (*.cps)"
        )
        if not path:
            return
        try:
            self.scheme = parse_display_color_scheme(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Color Preferences", str(exc))
            return
        for name, colors in self.scheme["categories"].items():
            self.category_defaults.setdefault(name, deepcopy(colors))
        self._populate(self.current)

    def _apply(self):
        self.result_scheme = deepcopy(self.scheme)
        self.result_colors = deepcopy(self.result_scheme["categories"]["Setup"])
        if self.on_apply:
            self.on_apply(self.result_scheme)

    def _finish(self):
        self._apply()
        self.accept()

from __future__ import annotations

from copy import deepcopy
from typing import Optional

from ...machine_profile import DEFAULT_SCAN_LINE, INSPECTION_SAMPLE_RATES, NORMAL_SAMPLE_RATE, SCAN_LINES, scan_line
from .simulated_images import pixmap_for_alignment_image
from .wafer_field import field_crop, motion_arrow_icon, stage_on_photo, wafer_field_pixmap, wafer_microns_per_pixel
from ..optics import draw_sizing_ruler, magnification, shade_preview
from ..optics_files import default_inspection_optics_files, validate_name
from ..iris import IrisDelegate
from ... import theme
from ...qt_compat import (
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenuBar,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPushButton,
    QRadioButton,
    QSize,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QTimer,
    QVBoxLayout,
    QWidget,
)


SIMULATED_ALIGNMENT_IMAGES = [
    "Sim Cross Mark 1 (DF)",
    "Sim Cross Mark 2 (DF)",
    "Sim Cross Mark 3 (BF)",
    "Sim Cross Mark Offset",
]
CHANNEL_IMAGES = ("1 (Left)", "2 (Right)", "3 (Center)")


def _transport_icon(kind: str) -> QIcon:
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        if kind == "stop":
            painter.setBrush(QColor("#8d897f"))
            painter.drawRect(4, 4, 10, 10)
        else:
            painter.setBrush(QColor("#8d897f") if kind == "play" else QColor("#00b4c8"))
            path = QPainterPath()
            if kind == "previous":
                path.moveTo(13, 3)
                path.lineTo(4, 9)
                path.lineTo(13, 15)
            elif kind == "next":
                path.moveTo(5, 3)
                path.lineTo(14, 9)
                path.lineTo(5, 15)
            else:
                path.moveTo(5, 3)
                path.lineTo(14, 9)
                path.lineTo(5, 15)
            path.closeSubpath()
            painter.drawPath(path)
    finally:
        painter.end()
    return QIcon(pixmap)


def _order_icon(kind: str) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#222222"))
        path = QPainterPath()
        if kind in ("top", "up"):
            path.moveTo(8, 3)
            path.lineTo(13, 10)
            path.lineTo(3, 10)
        else:
            path.moveTo(3, 6)
            path.lineTo(13, 6)
            path.lineTo(8, 13)
        path.closeSubpath()
        painter.drawPath(path)
        if kind in ("top", "bottom"):
            painter.drawRect(3, 1 if kind == "top" else 14, 10, 2)
    finally:
        painter.end()
    return QIcon(pixmap)


class ImageDisplayWindow(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        embedded: bool = False,
        alignment_mode: str = "DF",
    ):
        super().__init__(parent)
        self.embedded = bool(embedded)
        self.alignment_mode = "BF" if str(alignment_mode).upper() == "BF" else "DF"
        self.bf_magnification = "Low Mag"
        self.setWindowTitle("Image Display Window")
        if self.embedded:
            self.setWindowFlags(Qt.Widget)
            self.setMinimumSize(0, 0)
        else:
            self.resize(960, 790)
            self.setMinimumSize(900, 700)
            self.setSizeGripEnabled(True)
        self.image_count = 0
        self.available_images = list(SIMULATED_ALIGNMENT_IMAGES)
        self.cycle_images = ["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)", "Sim Cross Mark 3 (BF)"]
        self.cycle_delay_seconds = 1.0
        self.use_current_optics_for_alignment = False
        self.alignment_optics_override = None
        self.alignment_optics_consumer = None
        self.machine_optics_changed = None
        self.loaded_optics_source = "Current Machine"
        self.channel_color_maps = {name: ("0", "4096") for name in CHANNEL_IMAGES}
        self._loading_color_map = False
        self.advanced_optics_state = None
        self.captured_images = {}
        self.stage_position_changed = None
        self._optics_notify = False
        self.cycle_timer = QTimer(self)
        self.cycle_timer.timeout.connect(self._cycle_next_image)
        self._build_ui()
        self.set_alignment_mode(self.alignment_mode)
        self.machine_optics = deepcopy(self.optics_snapshot())
        from ..stage_link import subscribe

        self._stage_listener = self._on_linked_stage
        subscribe(self._stage_listener)

    def showEvent(self, event):
        super().showEvent(event)
        owner = self.parentWidget()
        while owner is not None:
            if hasattr(owner, "_sync_camera_optics"):
                owner._sync_camera_optics()
                break
            owner = owner.parentWidget()

    def set_toolbar_optics(self, settings, ruler, defect):
        # Review optics are independent of the alignment channel configuration.
        self.viewport.toolbar_optics = dict(settings)
        self.viewport.show_ruler = ruler
        self.viewport.review_defect = defect
        self.viewport.update()

    def _on_linked_stage(self, x_value, y_value):
        self.apply_stage(x_value, y_value, from_link=True)

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #c9c5bb;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QMenuBar {
                background: #d7d4cc;
                border-bottom: 1px solid #8c8982;
            }
            QMenuBar::item {
                padding: 2px 7px;
            }
            QPushButton {
                background: #e5e2d8;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 22px;
                padding: 1px 8px;
            }
            QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {
                color: #8d8a83;
                background: #d2cec4;
            }
            QPushButton:checked {
                background: #c7d9e8;
                border: 1px solid #3b6e91;
                font-weight: 700;
            }
            QFrame#toolStrip, QFrame#leftPanel, QFrame#statusStrip {
                background: #c9c5bb;
                border: 1px solid #8f8b82;
            }
            QFrame#groupPanel {
                background: #c9c5bb;
                border: 1px solid #8f8b82;
            }
            QComboBox, QLineEdit, QSpinBox {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 20px;
            }
            QTableWidget {
                background: #f4f4f0;
                border: 1px solid #77736b;
                gridline-color: #9d9990;
            }
            """
        )

        root = QVBoxLayout(self)
        inset = 0 if self.embedded else 8
        root.setContentsMargins(inset, inset, inset, inset)
        root.setSpacing(2 if self.embedded else theme.SPACE["sm"])

        self.window_menu_bar = self._menu_bar()
        root.addWidget(self.window_menu_bar)
        root.addWidget(self._tool_strip())

        content = QHBoxLayout()
        content.setSpacing(theme.PANE_GAP)
        content.addWidget(self._left_panel(), 0)
        content.addWidget(self._image_panel(), 1)
        root.addLayout(content, 1)
        status = QHBoxLayout()
        status.addWidget(self._status_strip())
        if self.isSizeGripEnabled():
            status.addSpacing(theme.SPACE["md"])
        root.addLayout(status)
        self._connect_optics_notifications()
        self._sync_step_controls()
        self._display_current_image(self.current_image.currentText())

    def _menu_bar(self) -> QMenuBar:
        menu = QMenuBar()
        file_menu = menu.addMenu("File")
        file_menu.addAction("Save Current Image...", self._save_current_image)
        view_menu = menu.addMenu("View")
        view_menu.addAction("Image Display").setEnabled(False)
        actions_menu = menu.addMenu("Actions")
        actions_menu.addAction("Acquire", self._acquire_image)
        actions_menu.addAction("Cycle Image Setup...", self._open_cycle_image_setup)
        actions_menu.addAction("Advanced Optics...", self._open_advanced_optics)
        stage_menu = menu.addMenu("Move Stage")
        stage_menu.addAction("Move to Origin", self._reset_stage)
        color_menu = menu.addMenu("Color")
        color_menu.addAction("Toggle Target Highlight", self._toggle_highlight)
        zoom_menu = menu.addMenu("Zoom")
        for percent in (50, 100, 200):
            zoom_menu.addAction(f"{percent}%", lambda checked=False, value=percent: self._set_zoom(value))
        help_menu = menu.addMenu("Help")
        help_menu.addAction(
            "Image Display Help",
            lambda: QMessageBox.information(
                self,
                "Image Display Help",
                "Acquire grabs one image for each channel selected in the On column. "
                "Use Current Image, the arrow buttons, and Start or Stop to view those images. "
                "The ... button opens Cycle Image Setup. "
                "Use for Alignment applies these inspection optics to alignment. "
                "Optics changes apply to the next acquired image.",
            ),
        )
        return menu

    def _tool_strip(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("toolStrip")
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(5, 3, 5, 3)
        layout.setSpacing(6)

        tools = [
            (QStyle.SP_DialogSaveButton, "Save Current Image", self._save_current_image),
            (QStyle.SP_DirOpenIcon, "Acquire Image", self._acquire_image),
            (QStyle.SP_FileDialogDetailedView, "Advanced Optics", self._open_advanced_optics),
            (QStyle.SP_ArrowUp, "Previous Image", self._show_previous_image),
            (QStyle.SP_ArrowDown, "Next Image", self._show_next_image),
        ]
        for icon, tooltip, handler in tools:
            button = QPushButton("")
            button.setFixedSize(26, 24)
            button.setIcon(self.style().standardIcon(icon))
            button.setToolTip(tooltip)
            button.clicked.connect(handler)
            layout.addWidget(button)

        self.center_image_button = QPushButton("Center Image")
        self.center_image_button.setFixedWidth(82)
        self.center_image_button.clicked.connect(lambda: self._set_zoom(100))
        layout.addWidget(self.center_image_button)
        layout.addWidget(QLabel("X:"))
        self.x_edit = QLineEdit("0.000")
        self.x_edit.setFixedWidth(88)
        layout.addWidget(self.x_edit)
        layout.addWidget(QLabel("Y:"))
        self.y_edit = QLineEdit("0.000")
        self.y_edit.setFixedWidth(88)
        layout.addWidget(self.y_edit)
        layout.addWidget(StagePositionWidget())
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItems(["50 %", "100 %", "200 %"])
        self.zoom_combo.setCurrentText("100 %")
        self.zoom_combo.setFixedWidth(62)
        self.zoom_combo.currentTextChanged.connect(
            lambda text: self._set_zoom(int(text.split()[0]))
        )
        layout.addWidget(self.zoom_combo)
        zoom_button = QPushButton("Zoom (%)")
        zoom_button.setFixedWidth(76)
        zoom_button.clicked.connect(lambda: self._set_zoom(100))
        layout.addWidget(zoom_button)
        layout.addStretch(1)
        return strip

    def _left_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("leftPanel")
        panel.setFixedWidth(316 if self.embedded else 340)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.relative_motion_panel = self._relative_motion_panel()
        self.optics_panel = self._optics_panel()
        layout.addWidget(self.relative_motion_panel, 0)
        layout.addWidget(self.optics_panel, 1)
        return panel

    def _relative_motion_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        panel.setFixedHeight(150 if self.embedded else 236)
        layout = QVBoxLayout(panel)
        if self.embedded:
            layout.setContentsMargins(6, 3, 6, 4)
            layout.setSpacing(2)
        else:
            layout.setContentsMargins(8, 4, 8, 8)
            layout.setSpacing(6)
        layout.addWidget(QLabel("Relative Motion"))

        grid = QGridLayout()
        grid.setSpacing(1)
        side = 22 if self.embedded else 36
        moves = [
            (0, 0, -1, -1),
            (0, 1, 0, -1),
            (0, 2, 1, -1),
            (1, 0, -1, 0),
            (1, 2, 1, 0),
            (2, 0, -1, 1),
            (2, 1, 0, 1),
            (2, 2, 1, 1),
        ]
        arrow_style = (
            "QPushButton { background: #d9d6cc; border: 1px solid #8d897f; padding: 1px; }"
            "QPushButton:pressed { background: #c5d7ee; }"
        )
        for row, column, dx, dy in moves:
            button = QPushButton("")
            button.setFixedSize(side, side)
            button.setIcon(motion_arrow_icon(dx, dy))
            button.setIconSize(QSize(side - 6, side - 6))
            button.setStyleSheet(arrow_style)
            button.clicked.connect(lambda checked=False, dx=dx, dy=dy: self._move_stage(dx, dy))
            grid.addWidget(button, row, column)
        center = QFrame()
        center.setFixedSize(side, side)
        center.setStyleSheet("background: #d9d6cc; border: 1px solid #8d897f;")
        grid.addWidget(center, 1, 1)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)

        fixed_row = QHBoxLayout()
        self.custom_step_radio = QRadioButton()
        fixed_row.addWidget(self.custom_step_radio)
        self.custom_motion_step = QDoubleSpinBox()
        self.custom_motion_step.setDecimals(6)
        self.custom_motion_step.setRange(0.0, 100000.0)
        self.custom_motion_step.setValue(100.0)
        self.custom_motion_step.setSuffix(" µm")
        fixed_row.addWidget(self.custom_motion_step, 1)
        layout.addLayout(fixed_row)

        step_row = QHBoxLayout()
        self.preset_step_radio = QRadioButton()
        self.preset_step_radio.setChecked(True)
        step_row.addWidget(self.preset_step_radio)
        self.motion_step = QComboBox()
        self.motion_step.addItems(["500 µm", "250 µm", "100 µm", "50 µm"])
        step_row.addWidget(self.motion_step, 1)
        layout.addLayout(step_row)
        layout.addStretch(1)
        return panel

    def _optics_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        layout = QVBoxLayout(panel)
        if self.embedded:
            layout.setContentsMargins(6, 5, 6, 5)
            layout.setSpacing(2)
        else:
            layout.setContentsMargins(8, 10, 8, 8)
            layout.setSpacing(5)

        form = QGridLayout()
        form.setHorizontalSpacing(5)
        form.setVerticalSpacing(2 if self.embedded else 4)
        self.optics_controls = {}
        for row, (label, values) in enumerate(
            [
                ("Pixel Size:", SCAN_LINES),
                ("Sample Rate:", list(INSPECTION_SAMPLE_RATES)),
                ("Incidence:", ["Oblique", "Normal"]),
                ("Polarization:", ["P-POL", "S-POL", "C-POL"]),
            ]
        ):
            form.addWidget(QLabel(label), row, 0)
            combo = QComboBox()
            combo.addItems(values)
            combo.setFixedWidth(118)
            form.addWidget(combo, row, 1)
            self.optics_controls[label.rstrip(":")] = combo
        self.optics_controls["Sample Rate"].setCurrentText(NORMAL_SAMPLE_RATE)
        form.addWidget(QLabel("Focus Offset:"), 4, 0)
        self.optics_focus = QLineEdit("0.000 um")
        self.optics_focus.setFixedWidth(80)
        form.addWidget(self.optics_focus, 4, 1)
        layout.addLayout(form)

        self.optics_table = QTableWidget(3, 7)
        self.optics_table.setHorizontalHeaderLabels(["Ch", "On", "Pol", "Light", "IRIS", "Mode", "Use FF"])
        self.optics_table.setStyleSheet(
            "QTableWidget { font-size: 11px; }"
            "QTableWidget::item, QHeaderView::section { padding: 0 1px; }"
        )
        header = self.optics_table.horizontalHeader()
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setDefaultSectionSize(32)
        header.setStretchLastSection(True)
        row_height = 18 if self.embedded else 22
        header.setFixedHeight(row_height)
        rows_header = self.optics_table.verticalHeader()
        rows_header.setVisible(False)
        rows_header.setMinimumSectionSize(row_height)
        rows_header.setDefaultSectionSize(row_height)
        # Keep all three channels visible even when long mode names need a scrollbar.
        table_height = 4 * row_height + 2 * self.optics_table.frameWidth()
        scroll = self.optics_table.horizontalScrollBar()
        self.optics_table.setFixedHeight(table_height)
        scroll.rangeChanged.connect(
            lambda low, high: self.optics_table.setFixedHeight(
                table_height + (scroll.sizeHint().height() if high > low else 0)
            )
        )
        rows = [
            ["1", "", "None", "10.00", "OPEN", "DDark", ""],
            ["2", "", "None", "10.00", "OPEN", "DDark", ""],
            ["3", "", "None", "10.00", "OPEN", "Dark", ""],
        ]
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (1, 6):
                    item.setCheckState(Qt.Checked if column == 1 else Qt.Unchecked)
                    item.setText("")
                self.optics_table.setItem(row, column, item)
        self.iris_delegate = IrisDelegate(
            self.optics_table, self.optics_controls["Pixel Size"], self.optics_controls["Incidence"]
        )
        layout.addWidget(self.optics_table)

        buttons = QHBoxLayout()
        advanced = QPushButton("Advanced Optics...")
        advanced.setMinimumWidth(118)
        advanced.clicked.connect(self._open_advanced_optics)
        buttons.addWidget(advanced)
        self.use_for_alignment_button = QPushButton("Use for Alignment...")
        self.use_for_alignment_button.setMinimumWidth(118)
        self.use_for_alignment_button.clicked.connect(self._use_for_alignment)
        buttons.addWidget(self.use_for_alignment_button)
        layout.addLayout(buttons)

        layout.addSpacing(2 if self.embedded else 10)
        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Optics Source:"))
        self.optics_source = QComboBox()
        self.optics_source.addItems(
            ["Current Machine", "Alignment", "Test 1 Optics", "Test 2 Optics", "Test 3 Optics"]
        )
        source_row.addWidget(self.optics_source)
        load = QPushButton("Load")
        load.setFixedWidth(50)
        load.clicked.connect(self._load_optics_source)
        source_row.addWidget(load)
        layout.addLayout(source_row)
        return panel

    def _image_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)

        view_mode_row = QHBoxLayout()
        view_mode_row.setSpacing(6)
        view_mode_row.addWidget(QLabel("Image Display"))
        view_mode_row.addStretch(1)
        self.bf_magnification_panel = QWidget()
        magnification_layout = QHBoxLayout(self.bf_magnification_panel)
        magnification_layout.setContentsMargins(0, 0, 0, 0)
        magnification_layout.setSpacing(2)
        magnification_layout.addWidget(QLabel("Magnification:"))
        self.low_mag_button = QPushButton("Low Mag")
        self.high_mag_button = QPushButton("High Mag")
        for button in (self.low_mag_button, self.high_mag_button):
            button.setCheckable(True)
            button.setFixedWidth(72)
            magnification_layout.addWidget(button)
        self.low_mag_button.clicked.connect(lambda: self._set_bf_magnification("Low Mag"))
        self.high_mag_button.clicked.connect(lambda: self._set_bf_magnification("High Mag"))
        view_mode_row.addWidget(self.bf_magnification_panel)
        layout.addLayout(view_mode_row)

        viewport_row = QHBoxLayout()
        self.viewport = ImageViewport(compact=self.embedded)
        viewport_row.addWidget(self.viewport, 1)
        self.intensity_scale = IntensityScale(compact=self.embedded)
        self.intensity_scale.upper_limit.textChanged.connect(self.viewport.update)
        self.intensity_scale.lower_limit.textChanged.connect(self.viewport.update)
        self.intensity_scale.upper_limit.textChanged.connect(self._remember_channel_color_map)
        self.intensity_scale.lower_limit.textChanged.connect(self._remember_channel_color_map)
        viewport_row.addWidget(self.intensity_scale, 0)
        layout.addLayout(viewport_row, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        acquire = QPushButton("Acquire")
        acquire.setFixedWidth(88)
        acquire.clicked.connect(self._acquire_image)
        bottom.addWidget(acquire)
        bottom.addWidget(QLabel("Current\nImage:"))
        self.current_image = QComboBox()
        self.current_image.addItems(self.available_images)
        self.current_image.currentTextChanged.connect(self._display_current_image)
        bottom.addWidget(self.current_image, 1)

        self.previous_image_button = self._image_transport_button(
            "previous", "Previous Image", self._show_previous_image
        )
        self.start_cycle_button = self._image_transport_button(
            "play", "Start Cycling", self._start_cycling
        )
        self.stop_cycle_button = self._image_transport_button(
            "stop", "Stop Cycling", self._stop_cycling
        )
        self.stop_cycle_button.setEnabled(False)
        self.next_image_button = self._image_transport_button(
            "next", "Next Image", self._show_next_image
        )
        for button in (
            self.previous_image_button,
            self.start_cycle_button,
            self.stop_cycle_button,
            self.next_image_button,
        ):
            bottom.addWidget(button)

        more = QPushButton("...")
        more.setToolTip("Cycle Image Setup")
        more.setFixedSize(36, 26)
        more.clicked.connect(self._open_cycle_image_setup)
        bottom.addWidget(more)
        layout.addLayout(bottom)
        return panel

    def _image_transport_button(self, kind: str, tooltip: str, handler) -> QPushButton:
        button = QPushButton("")
        button.setToolTip(tooltip)
        button.setIcon(_transport_icon(kind))
        button.setIconSize(QSize(16, 16))
        button.setFixedSize(30, 26)
        button.clicked.connect(handler)
        return button

    def _status_strip(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("statusStrip")
        strip.setFixedHeight(20)
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(QLabel("For Help, press F1"))
        layout.addStretch(1)
        self.status_label = QLabel("X =")
        layout.addWidget(self.status_label)
        self.cursor_x_label = QLabel("X =")
        self.cursor_y_label = QLabel("Y =")
        self.cursor_intensity_label = QLabel("Intensity =")
        layout.addWidget(self.cursor_x_label)
        layout.addWidget(self.cursor_y_label)
        layout.addWidget(self.cursor_intensity_label)
        return strip

    def _move_stage(self, dx: int, dy: int):
        if self.custom_step_radio.isChecked():
            step = self.custom_motion_step.value()
        else:
            step_text = self.motion_step.currentText().split()[0]
            step = float(step_text)
        x = self._field_value(self.x_edit) + dx * step
        y = self._field_value(self.y_edit) + dy * step
        self.apply_stage(x, y)
        self.status_label.setText(f"Stage X = {x:.3f} um   Y = {y:.3f} um")

    def set_scribe_view(self, active, *, marks=()):
        """Keep the live wafer photo and overlay only confirmed scribe marks."""
        view = self.viewport
        view.scribe_view = bool(active)
        if active:
            view.follow_stage = True
        view.scribe_marks = [tuple(point) for point in marks]
        view.update()

    def apply_stage(self, x_value, y_value, from_link=False):
        x_number = float(x_value)
        y_number = float(y_value)
        self.x_edit.setText(f"{x_number:.3f}")
        self.y_edit.setText(f"{y_number:.3f}")
        if hasattr(self, "viewport"):
            self.viewport.set_stage(x_number, y_number)
        if not from_link:
            from ..stage_link import publish

            publish(x_number, y_number, origin=getattr(self, "_stage_listener", None))
        callback = getattr(self, "stage_position_changed", None)
        if callable(callback) and not getattr(self, "_reporting_stage", False):
            self._reporting_stage = True
            try:
                callback(x_number, y_number)
            finally:
                self._reporting_stage = False

    def _reset_stage(self):
        self.apply_stage(0.0, 0.0)
        self.status_label.setText("Stage X = 0.000 um   Y = 0.000 um")

    def _toggle_highlight(self):
        self.viewport.highlight = not self.viewport.highlight
        self.viewport.update()

    def _set_zoom(self, percent: int):
        percent = min(200, max(50, int(percent)))
        self.viewport.zoom_percent = percent
        if hasattr(self, "zoom_combo") and self.zoom_combo.currentText() != f"{percent} %":
            self.zoom_combo.blockSignals(True)
            self.zoom_combo.setCurrentText(f"{percent} %")
            self.zoom_combo.blockSignals(False)
        self.viewport.update()
        if hasattr(self, "status_label"):
            self.status_label.setText(f"Image zoom {percent}%")

    def _save_current_image(self):
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Save Current Image",
            "image-display.png",
            "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
        )
        if not filename:
            return
        if not self.viewport.grab().save(filename):
            QMessageBox.warning(self, "Save Current Image", "The image could not be saved.")
            return
        self.status_label.setText(f"Saved image to {filename}")

    def _enabled_channel_images(self) -> list:
        enabled = []
        for row, name in enumerate(CHANNEL_IMAGES):
            item = self.optics_table.item(row, 1) if hasattr(self, "optics_table") else None
            if item is not None and item.checkState() == Qt.Checked:
                enabled.append(name)
        return enabled

    def _acquire_image(self):
        enabled = self._enabled_channel_images()
        if not enabled:
            QMessageBox.warning(
                self,
                "Acquire",
                "Select at least one channel in the On column.",
            )
            return
        x = self._field_value(self.x_edit)
        y = self._field_value(self.y_edit)
        snapshot = deepcopy(self.optics_snapshot())
        snapshot["toolbar_optics"] = self.viewport.toolbar_optics.copy()
        for name in enabled:
            channel_snapshot = deepcopy(snapshot)
            channel_snapshot["channel"] = name
            self.captured_images[name] = {"optics": channel_snapshot, "x": x, "y": y, "channel": name}
            if name not in self.available_images:
                self.available_images.append(name)
            if self.current_image.findText(name) < 0:
                self.current_image.addItem(name)
        self.image_count += 1
        self.current_image.setCurrentText(enabled[0])
        self._display_current_image(enabled[0])
        self.status_label.setText(
            f"Acquired {len(enabled)} image(s) at X = {x:.3f} um, Y = {y:.3f} um using "
            f"{snapshot['pixel_size']}, {snapshot['incidence']}, {snapshot['polarization']}    "
            f"IRIS (1 / 2 / 3)  {' / '.join(c['iris'] for c in snapshot['channels'])}"
        )
        self.viewport.highlight = not self.viewport.highlight
        self.viewport.update()

    def _display_current_image(self, image_name: str):
        self._show_channel_color_map(image_name)
        capture = self.captured_images.get(image_name) if hasattr(self, "captured_images") else None
        if capture:
            self.viewport.set_capture(image_name, capture)
            if hasattr(self, "status_label"):
                optics = capture["optics"]
                channel = capture.get("channel") or image_name
                self.status_label.setText(
                    f"{channel} at X = {capture['x']:.3f} um, Y = {capture['y']:.3f} um "
                    f"using {optics['pixel_size']}, {optics['incidence']}, {optics['polarization']}    "
                    f"IRIS (1 / 2 / 3)  {' / '.join(c['iris'] for c in optics['channels'])}"
                )
            return
        self.viewport.clear_capture()
        self.viewport.set_image(image_name)
        if image_name and hasattr(self, "status_label"):
            photo = self.viewport.simulated_pixmap
            if photo is not None and not photo.isNull():
                self.status_label.setText(f"Viewing simulated image {image_name}")
            else:
                self.status_label.setText(f"Viewing {image_name}")

    def set_alignment_mode(self, mode: str):
        self.alignment_mode = "BF" if str(mode).upper() == "BF" else "DF"
        if hasattr(self, "bf_magnification_panel"):
            self.bf_magnification_panel.setVisible(self.alignment_mode == "BF")
            self.low_mag_button.setChecked(self.bf_magnification == "Low Mag")
            self.high_mag_button.setChecked(self.bf_magnification == "High Mag")
        if hasattr(self, "viewport"):
            self.viewport.set_alignment_view(self.alignment_mode, self.bf_magnification)
        if hasattr(self, "current_image"):
            target_image = (
                "Sim Cross Mark 3 (BF)"
                if self.alignment_mode == "BF"
                else "Sim Cross Mark 1 (DF)"
            )
            self.current_image.setCurrentText(target_image)
        if hasattr(self, "status_label"):
            photo = getattr(getattr(self, "viewport", None), "simulated_pixmap", None)
            image_name = self.current_image.currentText() if hasattr(self, "current_image") else ""
            if photo is not None and not photo.isNull():
                self.status_label.setText(f"Viewing simulated image {image_name}")
            else:
                suffix = f" - {self.bf_magnification}" if self.alignment_mode == "BF" else ""
                self.status_label.setText(f"{self.alignment_mode} image display{suffix}")

    def _set_bf_magnification(self, magnification: str):
        self.bf_magnification = "High Mag" if magnification == "High Mag" else "Low Mag"
        self.low_mag_button.setChecked(self.bf_magnification == "Low Mag")
        self.high_mag_button.setChecked(self.bf_magnification == "High Mag")
        self.viewport.set_alignment_view("BF", self.bf_magnification)
        self.status_label.setText(f"BF image display - {self.bf_magnification}")

    def _show_previous_image(self):
        self._select_relative_image(-1)

    def _show_next_image(self):
        self._select_relative_image(1)

    def _select_relative_image(self, direction: int):
        total = self.current_image.count()
        if total <= 0:
            return
        next_index = (self.current_image.currentIndex() + direction) % total
        self.current_image.setCurrentIndex(next_index)

    def _start_cycling(self):
        if not self.cycle_images:
            self.cycle_images = [self.current_image.itemText(index) for index in range(self.current_image.count())]
        if not self.cycle_images:
            return
        if self.current_image.currentText() not in self.cycle_images:
            self.current_image.setCurrentText(self.cycle_images[0])
        self.cycle_timer.start(max(100, int(self.cycle_delay_seconds * 1000)))
        self.start_cycle_button.setEnabled(False)
        self.stop_cycle_button.setEnabled(True)
        self.status_label.setText("Cycling images")

    def _stop_cycling(self):
        self.cycle_timer.stop()
        self.start_cycle_button.setEnabled(True)
        self.stop_cycle_button.setEnabled(False)
        self.status_label.setText("Image cycling stopped")

    def _cycle_next_image(self):
        if not self.cycle_images:
            self._stop_cycling()
            return
        current = self.current_image.currentText()
        try:
            current_cycle_index = self.cycle_images.index(current)
        except ValueError:
            current_cycle_index = -1
        next_image = self.cycle_images[(current_cycle_index + 1) % len(self.cycle_images)]
        self.current_image.setCurrentText(next_image)

    def _open_cycle_image_setup(self):
        dialog = CycleImageSetupDialog(
            self.available_images,
            self.cycle_images,
            self.cycle_delay_seconds,
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.cycle_images = dialog.result_cycle_images
            self.cycle_delay_seconds = dialog.result_delay_seconds
            if dialog.play_requested:
                self._start_cycling()

    def set_inspection_pixel(self, pixel):
        control = self.optics_controls["Pixel Size"]
        line = scan_line(pixel)
        if line in SCAN_LINES:
            if self.advanced_optics_state:
                self.advanced_optics_state.setdefault("current", {})["pixel_size"] = line
            control.setCurrentText(line)
        else:
            self.status_label.setText(f"Unsupported scan line {pixel}. Current optics retained.")

    def apply_inspection_profile(self, name, values):
        snapshot = self.optics_snapshot()
        snapshot.update(
            pixel_size=values["pixel_size"],
            sample_rate=values["sample_rate"],
            incidence=values["beam_incidence"],
            polarization=values["polarization"],
            focus=f"{values['focus_offset']:.3f} um",
            advanced={"named_setting": name, "current": deepcopy(values), "configured": True},
            source="Current Machine",
        )
        for channel, row in zip(snapshot["channels"], values.get("channels", [])):
            if len(row) == 7:
                channel.update(
                    on=row[1]["checked"], polarization=row[2]["text"], light=row[3]["text"],
                    iris=row[4]["text"], mode=row[5]["text"], use_ff=row[6]["checked"],
                )
        self.apply_machine_optics(snapshot)

    def _open_advanced_optics(self):
        state = deepcopy(self.advanced_optics_state or {})
        dialog = AdvancedOpticsDialog(self, state=state)
        dialog.pixel_size.setCurrentText(self.optics_controls["Pixel Size"].currentText())
        dialog.beam_incidence.setCurrentText(self.optics_controls["Incidence"].currentText())
        for row in range(3):
            dialog.channel_table.item(row, 4).setText(self.optics_table.item(row, 4).text())
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_settings:
            self.advanced_optics_state = deepcopy(dialog.result_settings)
            values = dialog.result_settings["current"]
            self.set_inspection_pixel(values["pixel_size"])
            self.optics_controls["Incidence"].setCurrentText(values["beam_incidence"])
            for row, channel in enumerate(values["channels"]):
                self.optics_table.item(row, 4).setText(channel[4]["text"])
            self.status_label.setText("Optics settings will be used for the next acquired image.")

    def _load_optics_source(self):
        source = self.optics_source.currentText()
        notify = self._optics_notify
        self._optics_notify = False
        try:
            if source == "Current Machine" and getattr(self, "machine_optics", None):
                self.apply_optics_snapshot(self.machine_optics)
                self.loaded_optics_source = "Current Machine"
            else:
                if not self._apply_named_optics_source(source):
                    return
        finally:
            self._optics_notify = notify
        self.status_label.setText(f"Loaded optics from {source}")

    def _apply_named_optics_source(self, source: str):
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "current_recipe"):
            owner = owner.parentWidget()
        recipe = getattr(owner, "current_recipe", None) or {}
        channels = []
        if source == "Alignment":
            values = {
                "Pixel Size": DEFAULT_SCAN_LINE,
                "Sample Rate": "1.6",
                "Incidence": "Normal",
                "Polarization": "S-POL",
                "focus": "0.125 um",
                "lights": ["7.40", "7.40", "2.30"],
            }
        else:
            values = {
                "Pixel Size": DEFAULT_SCAN_LINE,
                "Sample Rate": NORMAL_SAMPLE_RATE,
                "Incidence": "Oblique",
                "Polarization": "P-POL",
                "focus": "0.000 um",
                "lights": ["10.00", "10.00", "10.00"],
            }
        if source == "Alignment":
            alignment = recipe.get("alignment") or {}
            if alignment.get("mode", "DF") == "DF":
                values["Pixel Size"] = alignment.get("pixel_size") or values["Pixel Size"]
        elif source.startswith("Test "):
            test_number = int(source.split()[1])
            tests = recipe.get("tests") or []
            if test_number <= len(tests):
                test = tests[test_number - 1]
                optics = test.get("inspection_optics") or {}
                values["Sample Rate"] = optics.get("sample_rate", NORMAL_SAMPLE_RATE)
                values["focus"] = f"{float(test.get('focus_offset', 0)):.3f} um"
                channels = test.get("channels") or []
                for i, channel in enumerate(channels[:3]):
                    values["lights"][i] = f"{float(channel.get('light_level', 10)):.2f}"
                values["Pixel Size"] = optics.get("pixel_size", DEFAULT_SCAN_LINE)
                values["Incidence"] = optics.get("incidence_angle", values["Incidence"])
                values["Polarization"] = optics.get("incident_polarization", values["Polarization"])
        line = scan_line(values["Pixel Size"])
        if line not in SCAN_LINES:
            self.status_label.setText(f"Unsupported scan line {line}. Current optics retained.")
            return False
        values["Pixel Size"] = line
        self.advanced_optics_state = None
        self._set_sample_rate(values["Sample Rate"])
        for name, control in self.optics_controls.items():
            control.setCurrentText(values[name])
        self.optics_focus.setText(values["focus"])
        for row, light in enumerate(values["lights"]):
            channel = channels[row] if row < len(channels) else {}
            self.optics_table.item(row, 1).setCheckState(Qt.Checked if channel.get("enabled", True) else Qt.Unchecked)
            self.optics_table.item(row, 2).setText(channel.get("polarization", "S" if source == "Alignment" else "None"))
            self.optics_table.item(row, 3).setText(light)
            self.optics_table.item(row, 4).setText(channel.get("iris", "OPEN"))
            self.optics_table.item(row, 5).setText(channel.get("imaging_mode", "DDark" if row < 2 else "Dark"))
            use_ff = channel.get("use_fourier_filter", source == "Alignment")
            self.optics_table.item(row, 6).setCheckState(Qt.Checked if use_ff else Qt.Unchecked)
        self.iris_delegate.refresh()
        self.loaded_optics_source = source
        return True

    def _set_sample_rate(self, rate):
        # Alignment and historical snapshots can have rates outside the Tests list.
        combo = self.optics_controls["Sample Rate"]
        combo.clear()
        combo.addItems(INSPECTION_SAMPLE_RATES)
        if rate not in INSPECTION_SAMPLE_RATES:
            combo.addItem(rate)
        combo.setCurrentText(rate)

    def _sync_step_controls(self):
        custom = self.custom_step_radio.isChecked()
        self.custom_motion_step.setEnabled(custom)
        self.motion_step.setEnabled(not custom)

    def _connect_optics_notifications(self):
        for control in self.optics_controls.values():
            control.currentTextChanged.connect(self._optics_settings_changed)
        self.optics_focus.editingFinished.connect(self._optics_settings_changed)
        self.optics_table.itemChanged.connect(self._optics_settings_changed)
        self.custom_step_radio.toggled.connect(lambda _checked: self._sync_step_controls())
        self.preset_step_radio.toggled.connect(lambda _checked: self._sync_step_controls())
        self._optics_notify = True

    def _optics_settings_changed(self, *_args):
        if not getattr(self, "_optics_notify", False) or not hasattr(self, "status_label"):
            return
        self.status_label.setText("Optics settings will be used for the next acquired image.")
        if self.advanced_optics_state:
            self.advanced_optics_state.setdefault("current", {})["pixel_size"] = self.optics_controls["Pixel Size"].currentText()
        if self.loaded_optics_source == "Current Machine":
            self.machine_optics = deepcopy(self.optics_snapshot())
            listener = getattr(self, "machine_optics_changed", None)
            if callable(listener):
                listener(self, self.machine_optics)

    def optics_snapshot(self) -> dict:
        channels = []
        for row in range(self.optics_table.rowCount()):
            channels.append(
                {
                    "on": self.optics_table.item(row, 1).checkState() == Qt.Checked,
                    "polarization": self.optics_table.item(row, 2).text(),
                    "light": self.optics_table.item(row, 3).text(),
                    "iris": self.optics_table.item(row, 4).text(),
                    "mode": self.optics_table.item(row, 5).text(),
                    "use_ff": self.optics_table.item(row, 6).checkState() == Qt.Checked,
                }
            )
        return {
            "pixel_size": self.optics_controls["Pixel Size"].currentText(),
            "sample_rate": self.optics_controls["Sample Rate"].currentText(),
            "incidence": self.optics_controls["Incidence"].currentText(),
            "polarization": self.optics_controls["Polarization"].currentText(),
            "focus": self.optics_focus.text(),
            "channels": channels,
            "advanced": deepcopy(self.advanced_optics_state),
            "source": self.loaded_optics_source,
        }

    def apply_optics_snapshot(self, snapshot: dict):
        notify = self._optics_notify
        self._optics_notify = False
        try:
            self.set_inspection_pixel(snapshot["pixel_size"])
            self._set_sample_rate(snapshot["sample_rate"])
            self.optics_controls["Incidence"].setCurrentText(snapshot["incidence"])
            self.optics_controls["Polarization"].setCurrentText(snapshot["polarization"])
            self.optics_focus.setText(snapshot["focus"])
            for row, channel in enumerate(snapshot.get("channels") or []):
                if row >= self.optics_table.rowCount():
                    break
                self.optics_table.item(row, 1).setCheckState(
                    Qt.Checked if channel.get("on", True) else Qt.Unchecked
                )
                self.optics_table.item(row, 2).setText(str(channel.get("polarization", "S")))
                self.optics_table.item(row, 3).setText(str(channel.get("light", "9.99")))
                self.optics_table.item(row, 4).setText(str(channel.get("iris", "OPEN")))
                self.optics_table.item(row, 5).setText(str(channel.get("mode", "DDark")))
                self.optics_table.item(row, 6).setCheckState(
                    Qt.Checked if channel.get("use_ff", True) else Qt.Unchecked
                )
            self.iris_delegate.refresh()
            self.advanced_optics_state = deepcopy(snapshot.get("advanced"))
            self.loaded_optics_source = str(snapshot.get("source") or self.loaded_optics_source)
        finally:
            self._optics_notify = notify

    def _report_image_cursor(self, x_value: float, y_value: float):
        seed = int(abs(x_value) * 17 + abs(y_value) * 31)
        capture = getattr(self.viewport, "capture", None)
        if capture:
            seed += sum(ord(character) for character in str(capture["optics"].get("pixel_size", "")))
        lower = self.intensity_scale.lower_value()
        upper = self.intensity_scale.upper_value()
        span = abs(upper - lower)
        intensity = min(lower, upper) + (seed % (span + 1))
        self.cursor_x_label.setText(f"X = {x_value:.0f}")
        self.cursor_y_label.setText(f"Y = {y_value:.0f}")
        self.cursor_intensity_label.setText(f"Intensity = {intensity}")

    def _channel_for_image(self, image_name: str) -> str:
        for name in CHANNEL_IMAGES:
            if image_name == name:
                return name
        return ""

    def _show_channel_color_map(self, image_name: str):
        channel = self._channel_for_image(image_name)
        if not channel or not hasattr(self, "intensity_scale"):
            return
        lower, upper = self.channel_color_maps.get(channel, ("0", "4096"))
        self._loading_color_map = True
        try:
            if self.intensity_scale.lower_limit.text() != lower:
                self.intensity_scale.lower_limit.setText(lower)
            if self.intensity_scale.upper_limit.text() != upper:
                self.intensity_scale.upper_limit.setText(upper)
        finally:
            self._loading_color_map = False

    def _remember_channel_color_map(self, *_args):
        if self._loading_color_map or not hasattr(self, "current_image"):
            return
        channel = self._channel_for_image(self.current_image.currentText())
        if not channel:
            return
        self.channel_color_maps[channel] = (
            self.intensity_scale.lower_limit.text(),
            self.intensity_scale.upper_limit.text(),
        )

    def apply_machine_optics(self, snapshot: dict):
        line = scan_line(snapshot.get("pixel_size"))
        if line not in SCAN_LINES:
            self.status_label.setText(f"Unsupported scan line {line}. Current optics retained.")
            return
        self.machine_optics = dict(deepcopy(snapshot), pixel_size=line)
        if not hasattr(self, "optics_controls"):
            return
        self.apply_optics_snapshot(self.machine_optics)
        self.loaded_optics_source = "Current Machine"
        if hasattr(self, "optics_source") and self.optics_source.currentText() != "Current Machine":
            self.optics_source.blockSignals(True)
            self.optics_source.setCurrentText("Current Machine")
            self.optics_source.blockSignals(False)
        if hasattr(self, "status_label"):
            self.status_label.setText("Optics updated from the current machine state")

    def _use_for_alignment(self):
        snapshot = deepcopy(self.optics_snapshot())
        self.use_current_optics_for_alignment = True
        self.alignment_optics_override = snapshot
        consumer = getattr(self, "alignment_optics_consumer", None)
        if callable(consumer):
            consumer(snapshot)
        self.status_label.setText("Current inspection optics are used for alignment")

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key_Left:
            self._show_previous_image()
            event.accept()
            return
        if event.key() == Qt.Key_Right:
            self._show_next_image()
            event.accept()
            return
        super().keyPressEvent(event)

    @staticmethod
    def _field_value(field: QLineEdit) -> float:
        try:
            return float(field.text())
        except ValueError:
            return 0.0


class CycleImageSetupDialog(QDialog):
    def __init__(
        self,
        available_images,
        cycle_images,
        delay_seconds: float,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Cycle Image Setup")
        self.setFixedSize(780, 620)
        self.available_images = list(available_images)
        self.initial_cycle_images = [image for image in cycle_images if image in self.available_images]
        self.result_cycle_images = list(self.initial_cycle_images)
        self.result_delay_seconds = delay_seconds
        self.play_requested = False
        self._build_ui(delay_seconds)

    def _build_ui(self, delay_seconds: float):
        self.setStyleSheet(
            """
            QDialog {
                background: #ece9d8;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QPushButton {
                background: #f1efe3;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 10px;
            }
            QListWidget, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #7f9db9;
            }
            QFrame#mainGroup, QFrame#delayGroup, QFrame#orderGroup {
                border: 1px solid #c6c2b7;
                background: #e7e4dc;
            }
            QLabel[groupTitle="true"] {
                color: #454743;
                font-weight: 600;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        main_group = QFrame()
        main_group.setObjectName("mainGroup")
        main_layout = QVBoxLayout(main_group)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(8)
        main_layout.addWidget(QLabel("Add image(s) from Image List to Cycle List to cycle:"))

        columns = QGridLayout()
        columns.setHorizontalSpacing(12)
        columns.setVerticalSpacing(6)
        columns.addWidget(QLabel("Images List"), 0, 0, alignment=Qt.AlignCenter)
        columns.addWidget(QLabel("Cycle List"), 0, 2, alignment=Qt.AlignCenter)

        self.images_list = QListWidget()
        self.cycle_list = QListWidget()
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(2, 1)
        columns.setRowStretch(1, 1)
        self._populate_lists()
        columns.addWidget(self.images_list, 1, 0)

        transfer = QVBoxLayout()
        transfer.addStretch(1)
        add = QPushButton("Add >>")
        remove = QPushButton("<< Remove")
        add.setFixedWidth(95)
        remove.setFixedWidth(95)
        add.clicked.connect(self._add_selected_images)
        remove.clicked.connect(self._remove_selected_images)
        transfer.addWidget(add)
        transfer.setSpacing(8)
        transfer.addWidget(remove)
        transfer.addStretch(1)
        columns.addLayout(transfer, 1, 1)
        columns.addWidget(self.cycle_list, 1, 2)
        columns.addWidget(self._order_panel(), 1, 3)
        main_layout.addLayout(columns)
        root.addWidget(main_group, 1)

        delay_group = QFrame()
        delay_group.setObjectName("delayGroup")
        delay_title = QLabel("Cycle Delay Time (sec)")
        delay_title.setProperty("groupTitle", True)
        delay_layout = QHBoxLayout(delay_group)
        delay_layout.setContentsMargins(12, 8, 12, 8)
        delay_layout.addWidget(delay_title)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setDecimals(1)
        self.delay_spin.setRange(0.1, 60.0)
        self.delay_spin.setSingleStep(0.1)
        self.delay_spin.setValue(delay_seconds)
        self.delay_spin.setSuffix(" sec")
        self.delay_spin.setFixedWidth(150)
        delay_layout.addWidget(self.delay_spin)
        delay_layout.addStretch(1)
        root.addWidget(delay_group)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        ok = QPushButton("OK")
        play = QPushButton("Play")
        cancel = QPushButton("Cancel")
        ok.setFixedWidth(98)
        play.setFixedWidth(98)
        cancel.setFixedWidth(98)
        ok.clicked.connect(self._accept_without_play)
        play.clicked.connect(self._accept_and_play)
        cancel.clicked.connect(self.reject)
        footer.addWidget(ok)
        footer.addWidget(play)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _order_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("orderGroup")
        title = QLabel("Set Order")
        title.setProperty("groupTitle", True)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setAlignment(Qt.AlignCenter)
        layout.addWidget(title, 0, Qt.AlignHCenter)
        layout.setSpacing(6)
        buttons = [
            ("cycleOrderTop", "top", "Move to top", self._move_selected_to_top),
            ("cycleOrderUp", "up", "Move up", lambda: self._move_selected(-1)),
            ("cycleOrderDown", "down", "Move down", lambda: self._move_selected(1)),
            ("cycleOrderBottom", "bottom", "Move to bottom", self._move_selected_to_bottom),
        ]
        for object_name, kind, tooltip, handler in buttons:
            button = QPushButton("")
            button.setObjectName(object_name)
            button.setToolTip(tooltip)
            button.setIcon(_order_icon(kind))
            button.setIconSize(QSize(14, 14))
            button.setFixedSize(28, 26)
            button.clicked.connect(handler)
            layout.addWidget(button, 0, Qt.AlignHCenter)
        return panel

    def _populate_lists(self):
        cycle_set = set(self.initial_cycle_images)
        self.images_list.clear()
        self.cycle_list.clear()
        self.images_list.addItems([image for image in self.available_images if image not in cycle_set])
        self.cycle_list.addItems(self.initial_cycle_images)
        if self.images_list.count():
            self.images_list.setCurrentRow(0)
        if self.cycle_list.count():
            self.cycle_list.setCurrentRow(0)

    def _add_selected_images(self):
        for item in self.images_list.selectedItems():
            row = self.images_list.row(item)
            taken = self.images_list.takeItem(row)
            self.cycle_list.addItem(taken.text())
        if self.cycle_list.count():
            self.cycle_list.setCurrentRow(self.cycle_list.count() - 1)

    def _remove_selected_images(self):
        for item in self.cycle_list.selectedItems():
            row = self.cycle_list.row(item)
            taken = self.cycle_list.takeItem(row)
            self.images_list.addItem(taken.text())
        if self.images_list.count():
            self.images_list.setCurrentRow(self.images_list.count() - 1)

    def _move_selected(self, delta: int):
        row = self.cycle_list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.cycle_list.count():
            return
        item = self.cycle_list.takeItem(row)
        self.cycle_list.insertItem(target, item)
        self.cycle_list.setCurrentRow(target)

    def _move_selected_to_top(self):
        row = self.cycle_list.currentRow()
        if row <= 0:
            return
        item = self.cycle_list.takeItem(row)
        self.cycle_list.insertItem(0, item)
        self.cycle_list.setCurrentRow(0)

    def _move_selected_to_bottom(self):
        row = self.cycle_list.currentRow()
        last = self.cycle_list.count() - 1
        if row < 0 or row >= last:
            return
        item = self.cycle_list.takeItem(row)
        self.cycle_list.addItem(item)
        self.cycle_list.setCurrentRow(last)

    def _accept_without_play(self):
        self.play_requested = False
        self._capture_results()
        self.accept()

    def _accept_and_play(self):
        self.play_requested = True
        self._capture_results()
        self.accept()

    def _capture_results(self):
        self.result_cycle_images = [self.cycle_list.item(index).text() for index in range(self.cycle_list.count())]
        self.result_delay_seconds = self.delay_spin.value()


class AdvancedOpticsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, state: Optional[dict] = None):
        super().__init__(parent)
        self.initial_state = deepcopy(state or {})
        owner = parent
        while owner is not None and not hasattr(owner, "inspection_optics_files"):
            owner = owner.parentWidget()
        self.catalog = getattr(owner, "inspection_optics_files", None)
        defaults = default_inspection_optics_files()
        self.profiles = deepcopy(dict(self.catalog) if self.catalog is not None else defaults)
        for name, values in self.initial_state.get("profiles", {}).items():
            if name not in defaults:
                self.profiles.setdefault(name, deepcopy(values))
        self.applied_settings = deepcopy(self.initial_state.get("current", {}))
        self.result_settings = None
        self.setWindowTitle("Advanced Inspection Optics Settings")
        self.setMinimumSize(680, 500)
        self._build_ui()
        if self.applied_settings:
            self._apply_snapshot(self.applied_settings)

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #cfcac1;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QPushButton {
                background: #e7e4da;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 1px 12px;
            }
            QComboBox, QLineEdit, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 21px;
            }
            QTableWidget {
                background: #f5f5f2;
                border: 1px solid #77736b;
                gridline-color: #9c988f;
            }
            QFrame#namedSettings {
                border: 1px solid #a8a49a;
                background: #e7e4dc;
            }
            QLabel#groupTitle { font-weight: 600; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        root.addLayout(self._settings_form())
        root.addWidget(self._channel_table())
        root.addStretch(1)
        root.addWidget(self._named_settings_panel())
        root.addLayout(self._footer())

    def _settings_form(self) -> QGridLayout:
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        form.setColumnMinimumWidth(0, 155)
        form.setColumnMinimumWidth(1, 28)

        rows = [
            ("Pixel Size:", "magnifier", self._combo(SCAN_LINES, 132)),
            ("Sample Rate:", "rate", self._combo(INSPECTION_SAMPLE_RATES, 132)),
            ("Beam Incidence:", "beam", self._combo(["Oblique", "Normal"], 132)),
            ("Polarization:", "polar", self._combo(["P-POL", "S-POL", "C-POL"], 132)),
        ]
        self.pixel_size = rows[0][2]
        self.sample_rate = rows[1][2]
        self.sample_rate.setCurrentText(NORMAL_SAMPLE_RATE)
        self.beam_incidence = rows[2][2]
        self.polarization = rows[3][2]
        for row, (label, icon, control) in enumerate(rows):
            form.addWidget(QLabel(label), row, 0, alignment=Qt.AlignRight | Qt.AlignVCenter)
            form.addWidget(OpticsIcon(icon), row, 1, alignment=Qt.AlignCenter)
            form.addWidget(control, row, 2)

        form.addWidget(QLabel("Focus Offset:"), 4, 0, alignment=Qt.AlignRight | Qt.AlignVCenter)
        form.addWidget(OpticsIcon("focus"), 4, 1, alignment=Qt.AlignCenter)
        self.focus_offset = QDoubleSpinBox()
        self.focus_offset.setDecimals(3)
        self.focus_offset.setRange(-50.0, 50.0)
        self.focus_offset.setSingleStep(0.125)
        self.focus_offset.setValue(0.0)
        self.focus_offset.setSuffix(" um")
        self.focus_offset.setFixedWidth(82)
        form.addWidget(self.focus_offset, 4, 2)
        form.setColumnStretch(3, 1)
        return form

    def _channel_table(self) -> QTableWidget:
        self.channel_table = QTableWidget(3, 7)
        self.channel_table.setHorizontalHeaderLabels(
            ["Channel", "Enable", "Polarization", "Light Level", "IRIS", "Imaging Mode", "Use Fourier Filter"]
        )
        self.channel_table.verticalHeader().setVisible(False)
        self.channel_table.verticalHeader().setDefaultSectionSize(27)
        self.channel_table.setFixedHeight(116)
        rows = [
            ["1 (Left)", "", "None", "10.00", "OPEN", "DoubleDarkField", ""],
            ["2 (Right)", "", "None", "10.00", "OPEN", "DoubleDarkField", ""],
            ["3 (Center)", "", "None", "10.00", "OPEN", "DarkField", ""],
        ]
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in [1, 6]:
                    item.setText("")
                    item.setCheckState(Qt.Checked if column == 1 else Qt.Unchecked)
                self.channel_table.setItem(row, column, item)
        self.iris_delegate = IrisDelegate(self.channel_table, self.pixel_size, self.beam_incidence)
        self.channel_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.channel_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.channel_table.setColumnWidth(4, 92)
        self.channel_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.channel_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        return self.channel_table

    def _named_settings_panel(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        title = QLabel("Inspection Optics Named Settings")
        title.setObjectName("groupTitle")
        self.named_settings_title = title

        panel = QFrame()
        panel.setObjectName("namedSettings")
        content = QVBoxLayout(panel)
        content.setContentsMargins(12, 8, 12, 12)
        content.addWidget(title)
        panel_layout = QHBoxLayout()
        panel_layout.setSpacing(8)
        content.addLayout(panel_layout)
        self.named_settings = QComboBox()
        self.named_settings.setEditable(True)
        self.named_settings.addItems(["", "Current Machine", "Alignment Default"])
        for name in sorted(self.profiles):
            if self.named_settings.findText(name) < 0:
                self.named_settings.addItem(name)
        self.named_settings.setInsertPolicy(QComboBox.NoInsert)
        self.named_settings.setFixedWidth(184)
        panel_layout.addWidget(self.named_settings)
        more = QPushButton("...")
        more.setFixedWidth(26)
        more.setToolTip("Browse Inspection Optics named settings")
        more.clicked.connect(self.named_settings.showPopup)
        panel_layout.addWidget(more)
        panel_layout.addStretch(1)
        load = QPushButton("Load")
        save = QPushButton("Save")
        delete = QPushButton("Delete")
        load.clicked.connect(self._load_named_setting)
        save.clicked.connect(self._save_named_setting)
        delete.clicked.connect(self._delete_named_setting)
        for button in [load, save, delete]:
            button.setFixedWidth(70)
            panel_layout.addWidget(button)
        layout.addWidget(panel)
        return wrapper

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(theme.SPACE["md"])
        footer.addStretch(1)
        apply_button = QPushButton("Apply")
        apply_button.setMinimumWidth(theme.BUTTON_MIN_WIDTH)
        apply_button.clicked.connect(self._apply)
        footer.addWidget(apply_button)
        ok = QPushButton("OK")
        ok.setMinimumWidth(theme.BUTTON_MIN_WIDTH)
        ok.clicked.connect(self._accept)
        footer.addWidget(ok)
        cancel = QPushButton("Cancel")
        cancel.setMinimumWidth(theme.BUTTON_MIN_WIDTH)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        return footer

    @staticmethod
    def _combo(values, width: int) -> QComboBox:
        combo = QComboBox()
        combo.addItems(values)
        combo.setFixedWidth(width)
        return combo

    def _set_named_setting(self, value: str):
        index = self.named_settings.findText(value)
        if index < 0:
            self.named_settings.addItem(value)
            index = self.named_settings.findText(value)
        self.named_settings.setCurrentIndex(index)

    def _save_named_setting(self):
        value = self.named_settings.currentText().strip()
        if not value:
            QMessageBox.warning(self, "Inspection Optics Named Settings", "Enter a name before saving.")
            return
        settings = self._snapshot()
        try:
            validate_name(value, default_inspection_optics_files())
            if self.catalog is not None:
                self.catalog.save(value, settings)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Inspection Optics Named Settings", str(error))
            return
        self.profiles[value] = settings
        self._set_named_setting(value)

    def _delete_named_setting(self):
        name = self.named_settings.currentText().strip()
        index = self.named_settings.findText(name)
        if index <= 0 or name not in self.profiles:
            return
        answer = QMessageBox.question(
            self,
            "Delete Inspection Optics",
            f"Delete the Inspection Optics setting '{name}'?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            try:
                if self.catalog is not None:
                    self.catalog.delete(name)
            except OSError as error:
                QMessageBox.warning(self, "Inspection Optics Named Settings", str(error))
                return
            self.profiles.pop(name, None)
            self.named_settings.removeItem(index)

    def _load_named_setting(self):
        name = self.named_settings.currentText().strip()
        settings = self.profiles.get(name)
        if settings:
            self._apply_snapshot(settings)
        elif name == "Alignment Default":
            self._apply_snapshot({
                "pixel_size": DEFAULT_SCAN_LINE,
                "sample_rate": NORMAL_SAMPLE_RATE,
                "beam_incidence": "Oblique",
                "polarization": "P-POL",
                "focus_offset": 0.0,
            })
        elif name == "Current Machine" and self.applied_settings:
            self._apply_snapshot(self.applied_settings)

    def _snapshot(self) -> dict:
        channels = []
        for row in range(self.channel_table.rowCount()):
            values = []
            for column in range(self.channel_table.columnCount()):
                item = self.channel_table.item(row, column)
                values.append({
                    "text": item.text(),
                    "checked": item.checkState() == Qt.Checked if column in (1, 6) else None,
                })
            channels.append(values)
        return {
            "pixel_size": self.pixel_size.currentText(),
            "sample_rate": self.sample_rate.currentText(),
            "beam_incidence": self.beam_incidence.currentText(),
            "polarization": self.polarization.currentText(),
            "focus_offset": self.focus_offset.value(),
            "channels": channels,
        }

    def _apply_snapshot(self, settings: dict):
        controls = {
            "pixel_size": self.pixel_size,
            "sample_rate": self.sample_rate,
            "beam_incidence": self.beam_incidence,
            "polarization": self.polarization,
        }
        for key, control in controls.items():
            value = settings.get(key)
            if key == "pixel_size" and value:
                value = scan_line(value)
            if value and control.findText(str(value)) >= 0:
                control.setCurrentText(str(value))
        if "focus_offset" in settings:
            self.focus_offset.setValue(float(settings["focus_offset"]))
        channels = settings.get("channels") or []
        for row, values in enumerate(channels[: self.channel_table.rowCount()]):
            for column, value in enumerate(values[: self.channel_table.columnCount()]):
                item = self.channel_table.item(row, column)
                if not item or not isinstance(value, dict):
                    continue
                item.setText(str(value.get("text", item.text())))
                if column in (1, 6) and value.get("checked") is not None:
                    item.setCheckState(Qt.Checked if value["checked"] else Qt.Unchecked)
        self.iris_delegate.refresh()

    def _apply(self):
        self.applied_settings = self._snapshot()
        self.setWindowTitle("Advanced Inspection Optics Settings - Applied")

    def _accept(self):
        self._apply()
        self.result_settings = {
            "named_setting": self.named_settings.currentText().strip() or "Current Machine",
            "current": deepcopy(self.applied_settings),
            "profiles": deepcopy(self.profiles),
            "configured": True,
        }
        self.accept()


class OpticsIcon(QWidget):
    def __init__(self, kind: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(24, 22)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            if self.kind == "magnifier":
                painter.setBrush(QColor("#4859dc"))
                painter.setPen(QPen(QColor("#111111"), 1))
                painter.drawEllipse(4, 3, 11, 11)
                painter.drawLine(13, 13, 20, 20)
                painter.setPen(QPen(QColor("#ffffff"), 1))
                painter.drawEllipse(6, 5, 6, 6)
            elif self.kind == "rate":
                painter.setPen(QPen(QColor("#111111"), 1))
                for x in [5, 10, 15, 20]:
                    painter.drawLine(x, 5, x, 17)
                painter.drawLine(3, 11, 22, 11)
            elif self.kind == "beam":
                painter.setPen(QPen(QColor("#1d42d2"), 2))
                painter.drawLine(4, 7, 13, 16)
                painter.setPen(QPen(QColor("#d4bd00"), 3))
                painter.drawLine(12, 15, 20, 15)
            elif self.kind == "polar":
                painter.setPen(QPen(QColor("#111111"), 1))
                for x in [5, 9, 13, 17, 21]:
                    painter.drawArc(x - 2, 6, 4, 10, 90 * 16, 180 * 16)
            elif self.kind == "focus":
                painter.setPen(QPen(QColor("#111111"), 1))
                painter.drawLine(12, 2, 12, 20)
                painter.drawLine(4, 11, 20, 11)
                painter.setBrush(QColor("#0b8f24"))
                painter.drawEllipse(9, 8, 6, 6)
        finally:
            painter.end()


class StagePositionWidget(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(88, 30)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor("#c224ca"))
            painter.setPen(QPen(QColor("#c224ca"), 1))
            painter.drawEllipse(5, 6, 23, 23)
            painter.setPen(QPen(QColor("#0000cc"), 4))
            painter.drawLine(31, 18, 74, 18)
            painter.drawLine(74, 11, 84, 18)
            painter.drawLine(84, 18, 74, 25)
        finally:
            painter.end()


class ImageViewport(QWidget):
    def __init__(self, parent: Optional[QWidget] = None, *, compact: bool = False):
        super().__init__(parent)
        if compact:
            self.setMinimumSize(320, 400)
        else:
            self.setMinimumSize(432, 480)
        self.toolbar_optics = {}
        self.show_ruler = False
        self.review_defect = None
        self.highlight = False
        self.current_image_name = ""
        self.simulated_pixmap = None
        self.zoom_percent = 100
        self.alignment_mode = "DF"
        self.bf_magnification = "Low Mag"
        self.capture = None
        self.stage_x = 0.0
        self.stage_y = 0.0
        self.follow_stage = True
        self.scribe_view = False
        self.scribe_marks = []
        self.setMouseTracking(True)

    def set_stage(self, x_value: float, y_value: float):
        x_number = float(x_value)
        y_number = float(y_value)
        moved = abs(x_number - self.stage_x) > 0.001 or abs(y_number - self.stage_y) > 0.001
        self.stage_x = x_number
        self.stage_y = y_number
        if moved:
            self.follow_stage = True
        self.update()

    def set_image(self, image_name: str):
        self.capture = None
        self.current_image_name = image_name
        self.simulated_pixmap = pixmap_for_alignment_image(image_name)
        self.highlight = image_name.endswith("(Center)") or self._is_simulated_alignment_image()
        self.update()

    def set_capture(self, image_name: str, capture: dict):
        self.current_image_name = image_name
        self.capture = capture
        self.follow_stage = False
        self.simulated_pixmap = None
        self.highlight = True
        self.update()

    def clear_capture(self):
        self.capture = None

    def image_rect(self):
        return self.rect().adjusted(36, 20, -34, -18)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        display = self._owning_display()
        rect = self.image_rect()
        if display is not None and rect.width() > 0 and rect.height() > 0:
            display._report_image_cursor(pos.x() - rect.left(), pos.y() - rect.top())
        super().mouseMoveEvent(event)

    def _owning_display(self):
        widget = self.parent()
        while widget is not None:
            if hasattr(widget, "_report_image_cursor") and hasattr(widget, "optics_snapshot"):
                return widget
            widget = widget.parent()
        return None

    def set_alignment_view(self, mode: str, magnification: str = "Low Mag"):
        self.alignment_mode = "BF" if str(mode).upper() == "BF" else "DF"
        self.bf_magnification = "High Mag" if magnification == "High Mag" else "Low Mag"
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#c9c5bb"))

            rect = self.image_rect()
            painter.fillRect(rect, self._background_for_image())
            reference_um = self._paint_wafer_field(painter, rect)
            if reference_um is not None:
                shade_preview(painter, rect, self.toolbar_optics)
            elif self.capture:
                self._paint_simulated_alignment_image(painter, rect)
            elif self.simulated_pixmap is not None and not self.simulated_pixmap.isNull():
                self._paint_simulated_photo(painter, rect)
            elif self._is_simulated_alignment_image():
                self._paint_simulated_alignment_image(painter, rect)
            self._draw_axes(painter, rect)

            center_x = rect.left() + rect.width() // 2
            center_y = rect.top() + rect.height() // 2
            painter.setPen(QPen(QColor("#2530d4"), 1))
            painter.drawLine(center_x - 28, center_y, center_x + 28, center_y)
            painter.drawLine(center_x, center_y - 28, center_x, center_y + 28)
            self._draw_wafer_center_mark(painter, rect)
            if self.show_ruler:
                draw_sizing_ruler(
                    painter, rect, center_x, center_y, self.review_defect, reference_um=reference_um,
                )
            if self.highlight:
                painter.setPen(QPen(QColor("#8a8a8a"), 1))
                painter.drawEllipse(center_x - 5, center_y - 5, 10, 10)
        finally:
            painter.end()

    def _photo_layout(self):
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, "current_recipe"):
            owner = owner.parentWidget()
        layout = (getattr(owner, "current_recipe", None) or {}).get("wafer_map") or {}
        if (layout.get("photo_file") == "silicon_wafer.jpg" and layout.get("die_corner_stage")
                and layout.get("die_pitch_width") and layout.get("die_pitch_height")):
            return layout
        return None

    def _draw_scribe_marks(self, painter, rect, field, left, top, width, height):
        painter.save()
        painter.setClipRect(rect)
        for label, point in zip(("1st scribe site", "2nd scribe site"), self.scribe_marks):
            photo_x, photo_y = stage_on_photo(*point, field.width(), field.height(), self._photo_layout())
            x = round(rect.left() + (photo_x - left) * rect.width() / width)
            y = round(rect.top() + (photo_y - top) * rect.height() / height)
            if not rect.contains(x, y):
                continue
            painter.setPen(QPen(QColor("#ff3030"), 2))
            painter.drawLine(x - 10, y, x + 10, y)
            painter.drawLine(x, y - 10, x, y + 10)
            painter.drawText(x + 14, y - 12, label)
        painter.restore()

    def _draw_axes(self, painter: QPainter, rect):
        """Origin at the top-left. X increases right, Y increases down, ticks every 50."""
        painter.setPen(QPen(QColor("#1e28b8"), 1))
        painter.drawRect(rect)
        step = 50
        x_value = 0
        while x_value <= rect.width():
            x = rect.left() + x_value
            painter.drawLine(x, rect.top() - 4, x, rect.top())
            painter.drawLine(x, rect.bottom(), x, rect.bottom() + 4)
            label = str(x_value)
            painter.drawText(x - 10, rect.top() - 6, label)
            painter.drawText(x - 10, rect.bottom() + 14, label)
            x_value += step
        y_value = 0
        while y_value <= rect.height():
            y = rect.top() + y_value
            painter.drawLine(rect.left() - 4, y, rect.left(), y)
            painter.drawLine(rect.right(), y, rect.right() + 4, y)
            label = str(y_value)
            painter.drawText(rect.left() - 32, y + 4, label)
            painter.drawText(rect.right() + 6, y + 4, label)
            y_value += step

    def _draw_wafer_center_mark(self, painter: QPainter, rect):
        """Red horizontal and green vertical cross at the wafer center.

        The camera travels with the stage, so this fixed wafer point shifts
        opposite the Move Stage arrow.
        """
        point = self._wafer_center_point(rect)
        if point is None:
            return
        px, py = point
        if px < rect.left() - 14 or px > rect.right() + 14 or py < rect.top() - 14 or py > rect.bottom() + 14:
            return
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QPen(QColor("#e10600"), 2))
        painter.drawLine(int(px) - 11, int(py), int(px) + 11, int(py))
        painter.setPen(QPen(QColor("#21b14a"), 2))
        painter.drawLine(int(px), int(py) - 11, int(px), int(py) + 11)
        painter.restore()

    def _stage_view_point(self, rect):
        """Where the shared stage sits on the complete wafer in this view."""
        field = wafer_field_pixmap()
        if field is not None and not field.isNull():
            field_width = field.width()
            field_height = field.height()
        else:
            field_width, field_height = 2400, 2400
        if rect.width() < 2 or rect.height() < 2:
            return None
        stage_x, stage_y = self._view_stage()
        photo_x, photo_y = stage_on_photo(stage_x, stage_y, field_width, field_height, self._photo_layout())
        left, top, source_width, source_height = field_crop(
            stage_x,
            stage_y,
            field_width,
            field_height,
            rect.width(),
            rect.height(),
            self._optical_zoom(),
            layout=self._photo_layout(),
            high_mag=self.alignment_mode == "BF" and self.bf_magnification == "High Mag",
        )
        if source_width <= 0 or source_height <= 0:
            return None
        return (
            rect.left() + (photo_x - left) / source_width * rect.width(),
            rect.top() + (photo_y - top) / source_height * rect.height(),
        )

    def _wafer_center_point(self, rect):
        field = wafer_field_pixmap()
        if field is not None and not field.isNull():
            field_width = field.width()
            field_height = field.height()
        else:
            field_width, field_height = 2400, 2400
        if rect.width() < 2 or rect.height() < 2 or field_width < 2 or field_height < 2:
            return None
        stage_x, stage_y = self._view_stage()
        left, top, source_width, source_height = field_crop(
            stage_x,
            stage_y,
            field_width,
            field_height,
            rect.width(),
            rect.height(),
            self._optical_zoom(),
            layout=self._photo_layout(),
            high_mag=self.alignment_mode == "BF" and self.bf_magnification == "High Mag",
        )
        if source_width <= 0 or source_height <= 0:
            return None
        cx, cy = stage_on_photo(0, 0, field_width, field_height, self._photo_layout())
        return (
            rect.left() + (cx - left) / source_width * rect.width(),
            rect.top() + (cy - top) / source_height * rect.height(),
        )

    def _view_stage(self) -> tuple[float, float]:
        if self.capture and not self.follow_stage:
            return float(self.capture.get("x", 0.0)), float(self.capture.get("y", 0.0))
        return self.stage_x, self.stage_y

    def _optical_zoom(self):
        return round(self.zoom_percent * magnification(self.toolbar_optics) / 5)

    def _paint_wafer_field(self, painter: QPainter, rect) -> float | None:
        field = wafer_field_pixmap()
        if field is None or field.isNull() or rect.width() < 2 or rect.height() < 2:
            return None
        stage_x, stage_y = self._view_stage()
        left, top, source_width, source_height = field_crop(
            stage_x,
            stage_y,
            field.width(),
            field.height(),
            rect.width(),
            rect.height(),
            self._optical_zoom(),
            layout=self._photo_layout(),
            high_mag=self.alignment_mode == "BF" and self.bf_magnification == "High Mag",
        )
        offset = abs(self.toolbar_optics.get("focus_offset", 0))
        if offset:
            # Approximate defocus on the crop only. Keep marks and axes sharp.
            factor = 1 + min(15, offset)
            crop = field.copy(left, top, source_width, source_height)
            blurred = crop.scaled(
                max(1, round(source_width / factor)), max(1, round(source_height / factor)),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation,
            )
            painter.save()
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(rect, blurred)
            painter.restore()
        else:
            painter.drawPixmap(
                rect.left(), rect.top(), rect.width(), rect.height(),
                field, left, top, source_width, source_height,
            )
        if self.scribe_view and self.scribe_marks:
            self._draw_scribe_marks(painter, rect, field, left, top, source_width, source_height)
        return wafer_microns_per_pixel(field.width(), field.height(), self._photo_layout()) * source_width / rect.width()

    def _paint_simulated_photo(self, painter: QPainter, rect):
        scaled = self.simulated_pixmap.scaled(
            rect.size(),
            Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation,
        )
        painter.save()
        painter.setClipRect(rect)
        painter.drawPixmap(
            rect.center().x() - scaled.width() // 2,
            rect.center().y() - scaled.height() // 2,
            scaled,
        )
        painter.restore()
        center_x = rect.center().x()
        center_y = rect.center().y()
        painter.setPen(QPen(QColor("#39ff6a"), 2))
        painter.drawLine(center_x - 36, center_y, center_x + 36, center_y)
        painter.drawLine(center_x, center_y - 36, center_x, center_y + 36)
        painter.setPen(QPen(QColor("#f4f4f4"), 1))
        painter.drawText(rect.left() + 12, rect.bottom() - 16, "Simulated alignment image")

    def _is_simulated_alignment_image(self) -> bool:
        return self.current_image_name.startswith("Sim Cross Mark")

    def _paint_simulated_alignment_image(self, painter: QPainter, rect):
        seed_text = self.current_image_name
        if self.capture:
            optics = self.capture.get("optics") or {}
            seed_text += "|".join(
                [
                    str(optics.get("pixel_size", "")),
                    str(optics.get("sample_rate", "")),
                    str(optics.get("incidence", "")),
                    str(optics.get("polarization", "")),
                    str(optics.get("focus", "")),
                    str(self.capture.get("x", "")),
                    str(self.capture.get("y", "")),
                ]
            )
            for channel in optics.get("channels") or []:
                seed_text += f"{channel.get('on')}|{channel.get('light')}|{channel.get('mode')}|{channel.get('use_ff')}"
        seed = sum(ord(character) for character in seed_text)
        dark_field = self.alignment_mode != "BF" and (
            "(DF)" in self.current_image_name or "Capture" in self.current_image_name
        )
        base = QColor("#242424") if dark_field else QColor("#e7e7e2")
        street = QColor("#080808") if not dark_field else QColor("#5a5a5a")
        die_fill = QColor("#b9bab5") if not dark_field else QColor("#333333")
        mark_color = QColor("#f1f1eb") if dark_field else QColor("#1c1c1c")
        glow_color = QColor("#6bd66d") if dark_field else QColor("#4b7fff")

        painter.fillRect(rect, base)
        magnification_factor = 1.0
        if self.alignment_mode == "BF":
            magnification_factor = 2.25 if self.bf_magnification == "High Mag" else 0.85
        die_w = max(32, int((rect.width() // 8) * magnification_factor))
        die_h = max(28, int((rect.height() // 9) * magnification_factor))
        offset_x = seed % die_w
        offset_y = (seed // 3) % die_h

        for x in range(rect.left() - offset_x, rect.right(), die_w):
            painter.fillRect(x, rect.top(), 4, rect.height(), street)
        for y in range(rect.top() - offset_y, rect.bottom(), die_h):
            painter.fillRect(rect.left(), y, rect.width(), 4, street)

        painter.setPen(QPen(QColor("#6f6f6a") if not dark_field else QColor("#424242"), 1, Qt.DotLine))
        for x in range(rect.left() + die_w // 2 - offset_x, rect.right(), die_w):
            painter.drawLine(x, rect.top(), x, rect.bottom())
        for y in range(rect.top() + die_h // 2 - offset_y, rect.bottom(), die_h):
            painter.drawLine(rect.left(), y, rect.right(), y)

        for index in range(120):
            x = rect.left() + ((seed * 17 + index * 37) % max(1, rect.width()))
            y = rect.top() + ((seed * 29 + index * 19) % max(1, rect.height()))
            noise_value = 85 + ((seed + index * 23) % 90)
            painter.setPen(QPen(QColor(noise_value, noise_value, noise_value), 1))
            painter.drawPoint(x, y)

        mark_x = rect.left() + int(rect.width() * (0.48 + ((seed % 9) - 4) * 0.006))
        mark_y = rect.top() + int(rect.height() * (0.50 + (((seed // 7) % 9) - 4) * 0.006))
        mark_extent = 72 if self.alignment_mode == "BF" and self.bf_magnification == "High Mag" else 46
        painter.setPen(QPen(mark_color, 9))
        painter.drawLine(mark_x - mark_extent, mark_y, mark_x + mark_extent, mark_y)
        painter.drawLine(mark_x, mark_y - mark_extent, mark_x, mark_y + mark_extent)
        painter.setPen(QPen(base, 3))
        painter.drawLine(mark_x - 20, mark_y, mark_x + 20, mark_y)
        painter.drawLine(mark_x, mark_y - 20, mark_x, mark_y + 20)

        painter.setPen(QPen(glow_color, 1))
        painter.drawRect(mark_x - 64, mark_y - 64, 128, 128)
        painter.setPen(QPen(QColor("#2530d4"), 1))
        painter.drawLine(mark_x - 22, mark_y, mark_x + 22, mark_y)
        painter.drawLine(mark_x, mark_y - 22, mark_x, mark_y + 22)

        painter.setPen(QPen(die_fill, 1))
        painter.drawText(rect.left() + 12, rect.bottom() - 34, "Synthetic wafer image data")
        view_name = (
            f"BF {self.bf_magnification}"
            if self.alignment_mode == "BF"
            else "DF Single Mag"
        )
        painter.drawText(
            rect.left() + 12,
            rect.bottom() - 18,
            f"{view_name} | Cross mark X {mark_x - rect.center().x()} px, Y {mark_y - rect.center().y()} px",
        )
        if self.capture:
            optics = self.capture.get("optics") or {}
            painter.drawText(
                rect.left() + 12,
                rect.top() + 36,
                f"Snapshot X {float(self.capture.get('x', 0.0)):.3f}  "
                f"Y {float(self.capture.get('y', 0.0)):.3f}  "
                f"{optics.get('pixel_size', '')}  {optics.get('incidence', '')}",
            )

    def _background_for_image(self) -> QColor:
        if self.alignment_mode == "BF":
            return QColor("#dbe5e8" if self.bf_magnification == "Low Mag" else "#c8d9de")
        if self.current_image_name.endswith("(Left)"):
            return QColor("#fffdf7")
        if self.current_image_name.endswith("(Right)"):
            return QColor("#f7fbff")
        if self.current_image_name.endswith("(Center)"):
            return QColor("#ffffff")
        return QColor("#fbfbfb")


class IntensityScale(QWidget):
    def __init__(self, parent: Optional[QWidget] = None, *, compact: bool = False):
        super().__init__(parent)
        self.setFixedWidth(72)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.upper_limit = QLineEdit("4096")
        self.lower_limit = QLineEdit("0")
        for edit in (self.upper_limit, self.lower_limit):
            edit.setAlignment(Qt.AlignRight)
            edit.setFixedHeight(20)
            edit.setFixedWidth(56)
        self.upper_limit.setToolTip("Upper display limit")
        self.lower_limit.setToolTip("Lower display limit")
        self.bar = _IntensityBar()
        if compact:
            self.bar.setMinimumHeight(360)
        else:
            self.bar.setMinimumHeight(480)
        layout.addWidget(self.upper_limit)
        layout.addWidget(self.bar, 1)
        layout.addWidget(self.lower_limit)
        self.upper_limit.textChanged.connect(self.bar.update)
        self.lower_limit.textChanged.connect(self.bar.update)

    def upper_value(self) -> int:
        return self._limit_value(self.upper_limit, 4096)

    def lower_value(self) -> int:
        return self._limit_value(self.lower_limit, 0)

    @staticmethod
    def _limit_value(edit: QLineEdit, fallback: int) -> int:
        text = edit.text().strip()
        if text in {"", "-", "+"}:
            return fallback
        try:
            return int(text)
        except ValueError:
            return fallback


class _IntensityBar(QWidget):
    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#c9c5bb"))
            top = 2
            left = 26
            height = max(1, self.height() - 4)
            width = 18
            for offset in range(height):
                ratio = offset / max(1, height - 1)
                painter.fillRect(left, top + offset, width, 1, self._color_at(ratio))
            painter.setPen(QPen(QColor("#77736b"), 1))
            painter.drawRect(left, top, width, height)
        finally:
            painter.end()

    @staticmethod
    def _color_at(ratio: float) -> QColor:
        if ratio < 0.2:
            return QColor(255, int(255 * ratio / 0.2), 255)
        if ratio < 0.4:
            return QColor(255, int(255 - 255 * (ratio - 0.2) / 0.2), 0)
        if ratio < 0.65:
            return QColor(0, int(200 - 120 * (ratio - 0.4) / 0.25), 220)
        return QColor(0, int(90 - 90 * (ratio - 0.65) / 0.35), int(220 - 160 * (ratio - 0.65) / 0.35))

from __future__ import annotations

from copy import deepcopy
from math import exp, hypot, isfinite

from ...machine_profile import DEFAULT_LIGHT_LEVEL, MAX_LIGHT_LEVEL, MIN_LIGHT_LEVEL
from ...widgets import ClassicButton, NavigationPanel, SubmenuButtonRow
from ..die_grid import care_rectangles, wafer_care_area
from .. import stage_link
from ..wafer_alignment.dialogs import alignment_stage_step, install_alignment_move_pad
from .measuring_tape import wafer_origin_um
from .select_die import SelectDieDialog, StageJoystick
from ...qt_compat import (
    QAbstractItemView,
    QBrush,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QPainter,
    QPen,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QRectF,
    QSlider,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...simulation_imaging import paint_simulated_die


def light_channel_metrics(channel: dict | None) -> dict:
    """Values shown for one channel in Light Training and Recipe Overview.

    Camera gain is the stored EDR. PILO noise uses the stored value when the
    recipe has one, otherwise the same remainder the training table derives
    from the light level.
    """

    def number(value, fallback=None):
        if value in (None, ""):
            return fallback
        try:
            return float(value)
        except (TypeError, ValueError):
            return fallback

    channel = channel or {}
    light = number(channel.get("light_level"), 0.0)
    gain = number(channel.get("edr"), number(channel.get("camera_gain"), 1.0))
    noise = number(channel.get("pilo_noise"), max(0.0, 10.0 - light))
    exposure = number(channel.get("exposure"), None)
    return {
        "light_level": f"{light:.2f}",
        "camera_gain": f"{gain:.2f}",
        "pilo_noise": f"{noise:.2f}",
        "exposure": None if exposure is None else f"{exposure:.2f}",
    }


def light_level_editor(value):
    """Display legacy values unchanged, then enforce Table 4-2 on the first edit."""
    level = float(value)
    spin = QDoubleSpinBox()
    spin.setDecimals(2)
    spin.setRange(min(MIN_LIGHT_LEVEL, level), max(MAX_LIGHT_LEVEL, level))
    spin.setValue(level)
    if not MIN_LIGHT_LEVEL <= level <= MAX_LIGHT_LEVEL:
        spin.setToolTip("Saved level outside the current range. Enter a value from 8 to 200.")
        spin.setKeyboardTracking(False)

        def restore_range():
            spin.valueChanged.disconnect(restore_range)
            spin.setRange(MIN_LIGHT_LEVEL, MAX_LIGHT_LEVEL)
            spin.setToolTip("")

        spin.valueChanged.connect(restore_range)
    return spin


def default_light_training_state() -> dict:
    return {
        "trained": False,
        "noise_box": [0.28, 0.30, 0.30, 0.10],
        "noise_box_group": "",
        "active_regions": [],
        "active_regions_enabled": False,
        "active_reference_die": [0, 0],
        "algorithm": "Puma Illumination Level Optimization",
        "dynamic_range": "Extended",
        "endpoint_mode": "Auto",
        "high_endpoint": 3480,
        "density": 0.001,
        "capture_noise_box_image": True,
        "focus_offset_um": 0.0,
        "focus_trained": False,
        "sample_dies": [[0, 0]],
        "channels": [
            {"name": name, "light_level": DEFAULT_LIGHT_LEVEL, "exposure": 1.0, "edr": 16.0}
            for name in ("1 (Left)", "2 (Right)", "3 (Center)")
        ],
    }


def normalized_light_training_state(state: dict | None) -> dict:
    result = default_light_training_state()
    if isinstance(state, dict):
        result.update(deepcopy(state))
    try:
        density = float(result.get("density", 0.001))
    except (TypeError, ValueError):
        density = 0.001
    result["density"] = density if 0.0 < density <= 1.0 else 0.001
    result["capture_noise_box_image"] = bool(
        result.get("capture_noise_box_image", True)
    )
    try:
        result["focus_offset_um"] = float(result.get("focus_offset_um", 0.0))
    except (TypeError, ValueError):
        result["focus_offset_um"] = 0.0
    result["focus_trained"] = bool(result.get("focus_trained", False))
    return result


def _contains(outer, inner) -> bool:
    ox, oy, ow, oh = [float(value) for value in outer[:4]]
    ix, iy, iw, ih = [float(value) for value in inner[:4]]
    return ix >= ox and iy >= oy and ix + iw <= ox + ow and iy + ih <= oy + oh


def _intersects(first, second) -> bool:
    ax, ay, aw, ah = [float(value) for value in first[:4]]
    bx, by, bw, bh = [float(value) for value in second[:4]]
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def _training_rectangles(care_areas, group):
    return care_rectangles({"care_areas": {
        "coordinate_space": care_areas.get("coordinate_space"), "groups": [group],
    }})[0]


def eligible_light_training_groups(care_areas) -> list[str]:
    return [
        group.get("name", "")
        for group in (care_areas or {}).get("groups", [])
        if group.get("enabled", True)
        and _training_rectangles(care_areas, group)
        and "Page Break" not in group.get("kind", "")
    ]


def _page_breaks(care_areas):
    return [area for group in care_areas.get("groups", [])
            if "Page Break" in group.get("kind", "") for area in group.get("areas", [])]


def validate_light_training_state(
    state,
    focus_mode="Median Die",
    care_areas=None,
    die_size_um=(5100.0, 16600.0),
):
    state = normalized_light_training_state(state)
    errors = []
    if not state.get("sample_dies"):
        errors.append("select at least one Light Level training die")
    if state.get("active_regions_enabled") and focus_mode != "Active Die":
        errors.append("Active Regions require Focus Mode Active Die")
    if state.get("active_regions_enabled") and not state.get("active_regions"):
        errors.append("enabled Active Regions require at least one region")
    for index, region in enumerate(state.get("active_regions", []), start=1):
        try:
            x, y, width, height = [float(value) for value in region[:4]]
        except (TypeError, ValueError):
            errors.append(f"Active Region {index} requires numeric geometry")
            continue
        if not all(map(isfinite, (x, y, width, height))) or width <= 0 or height <= 0:
            errors.append(f"Active Region {index} requires positive width and height")
        elif x < 0 or y < 0 or x + width > 1 or y + height > 1:
            errors.append(f"Active Region {index} must remain inside the die")
    if state.get("algorithm", "").startswith("Puma"):
        if not state.get("noise_box"):
            errors.append("PILO requires a Light Training Noise Box")
        else:
            x, y, width, height = [float(value) for value in state["noise_box"]]
            if not all(map(isfinite, (x, y, width, height))) or width <= 0 or height <= 0:
                errors.append("PILO Noise Box requires a positive width and height")
                return errors
            die_width_um, die_height_um = [
                max(1.0, float(value)) for value in die_size_um[:2]
            ]
            if width * die_width_um > 2000.0 or height * die_height_um > 2000.0:
                errors.append("PILO Noise Box exceeds the 2000 x 2000 um limit")
            if x < 0 or y < 0 or x + width > 1 or y + height > 1:
                errors.append("Light Training Noise Box must remain inside the die")
            if care_areas is not None:
                if care_areas.get("coordinate_space") == "wafer":
                    far_x = max(abs(x - 0.5), abs(x + width - 0.5))
                    far_y = max(abs(y - 0.5), abs(y + height - 0.5))
                    if hypot(far_x, far_y) > 0.5:
                        errors.append("PILO Noise Box must remain inside the wafer")
                excluded = care_rectangles({"care_areas": care_areas})[1]
                if any(_intersects(rect, state["noise_box"]) for rect in _page_breaks(care_areas)):
                    errors.append("PILO Noise Box must not include a Page Break")
                elif any(_intersects(rect, state["noise_box"]) for rect in excluded):
                    errors.append("PILO Noise Box overlaps an excluded area")
                group_name = state.get("noise_box_group", "")
                eligible = eligible_light_training_groups(care_areas)
                if not group_name and len(eligible) == 1:
                    group_name = eligible[0]
                group = next(
                    (
                        item for item in care_areas.get("groups", [])
                        if item.get("name") == group_name
                    ),
                    None,
                )
                if group_name not in eligible or group is None:
                    errors.append(
                        "select an enabled Care Area for the PILO Noise Box"
                    )
                elif not any(_contains(area, state["noise_box"]) for area in _training_rectangles(care_areas, group)):
                    errors.append("PILO Noise Box must remain inside the selected Care Area")
    return errors


class _LightWorkspace(QDialog):
    """Keep the current editor mounted while a nested training step is active."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.page_title = QLabel()
        self.page_title.setStyleSheet("background: #ddd9d0; padding: 5px 10px; font-weight: bold;")
        self.page_title.hide()
        layout.addWidget(self.page_title)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self.main_page = QWidget()
        self.pages.addWidget(self.main_page)
        self.child_page = None

    def _open_page(self, page, apply):
        focus = self.focusWidget()
        page.setWindowFlags(Qt.Widget)
        self.child_page = page
        self.page_title.setText(page.windowTitle())
        self.page_title.show()
        self.pages.addWidget(page)

        def leave(result):
            self.child_page = None
            self.page_title.hide()
            self.pages.setCurrentWidget(self.main_page)
            self.pages.removeWidget(page)
            page.deleteLater()
            if result == QDialog.Accepted:
                apply(page)
            if focus is not None:
                focus.setFocus()

        page.finished.connect(leave)
        self.pages.setCurrentWidget(page)

    def reject(self):
        if self.child_page is not None:
            self.child_page.reject()
            return
        super().reject()


class LightTrainingDialog(_LightWorkspace):
    def __init__(
        self,
        state=None,
        test_name="Test 1",
        focus_mode="Median Die",
        care_areas=None,
        die_size_um=(5100.0, 16600.0),
        parent=None,
        *,
        wafer_map=None,
        orientation=180,
        fourier_ready=True,
    ):
        super().__init__(parent)
        self.fourier_ready = fourier_ready
        self.wafer_map = wafer_map or {}
        self.orientation = orientation
        self.state = normalized_light_training_state(state)
        self.test_name = str(test_name or "Test 1")
        self.focus_mode = focus_mode
        self.care_areas = deepcopy(care_areas) if care_areas is not None else None
        self.die_size_um = [float(value) for value in die_size_um[:2]]
        eligible = eligible_light_training_groups(self.care_areas)
        if eligible and self.state.get("noise_box_group") not in eligible:
            self.state["noise_box_group"] = eligible[0]
        self.result_state = None
        self.changed = False
        self.workflow_active = False
        self.box_ready = False
        self.training_step_finished = False
        self.first_corner = None
        self.stage_position = (
            float(self.state["noise_box"][0]),
            float(self.state["noise_box"][1]),
        )
        self._loading_noise_coordinates = False
        self.setWindowTitle("Light Training")
        self.resize(1320, 780)
        self.setMinimumSize(980, 540)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; font-family: Arial; font-size: 10px; }"
            "QFrame#summary { background: #efede5; border: 1px solid #8c8982; }"
            "QTableWidget { background: #efefec; border: 1px solid #77736b; gridline-color: #aaa69d; }"
        )
        root = QHBoxLayout(self.main_page)
        root.setContentsMargins(0, 0, 9, 0)
        sidebar = NavigationPanel()
        commands = sidebar.layout()
        self.active_region_button = ClassicButton("Active Region")
        self.active_region_button.setEnabled(self.focus_mode == "Active Die")
        self.active_region_button.clicked.connect(self._active_regions)
        self.active_region_button.setToolTip(
            "Select Active Die in Tests > Focus Mode to define focus regions."
        )
        self.focus_wizard_button = ClassicButton("Focus Wizard")
        self.focus_wizard_button.clicked.connect(self._focus_wizard)
        self.auto_light_button = ClassicButton("Auto Light")
        self.auto_light_button.clicked.connect(self._auto_light)
        self.set_light_box_button = ClassicButton("Set Light Box")
        self.set_light_box_button.clicked.connect(self._noise_box)
        self.light_level_button = ClassicButton("Light Level\nTraining")
        self.light_level_button.clicked.connect(self._noise_box)
        commands.addWidget(SubmenuButtonRow(self.light_level_button))
        self.histogram_button = QPushButton("Histogram")
        self.histogram_button.clicked.connect(self._histogram)
        self.sample_plan_button = QPushButton("Light Level Sample Plan")
        self.sample_plan_button.clicked.connect(self._sample_plan)
        self.setup_commands = []
        for button in (
            self.active_region_button,
            self.focus_wizard_button,
            self.auto_light_button,
            self.set_light_box_button,
        ):
            row = SubmenuButtonRow(button, button is self.active_region_button)
            commands.addWidget(row)
            self.setup_commands.append(row)
        self.training_histogram = ClassicButton("Histogram")
        self.training_histogram.clicked.connect(self._histogram)
        self.training_sample_plan = ClassicButton("Light Level\nSample Plan")
        self.training_sample_plan.clicked.connect(self._sample_plan)
        self.training_commands = [SubmenuButtonRow(self.training_histogram),
                                  SubmenuButtonRow(self.training_sample_plan)]
        for row in self.training_commands:
            commands.addWidget(row)
        commands.addStretch(1)
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge_stage)
        self.joystick_timer = StageJoystick(self, self._nudge_stage)
        commands.addWidget(self.move_pad)
        commands.addSpacing(16)
        self.end_button = ClassicButton("End")
        self.end_button.clicked.connect(self._end)
        commands.addWidget(SubmenuButtonRow(self.end_button))
        root.addWidget(sidebar)

        content = QVBoxLayout()
        content.setContentsMargins(0, 9, 0, 9)
        header = QHBoxLayout()
        title = QLabel("Light Level Training")
        title.setStyleSheet("font-size: 14px; font-weight: 700;")
        self.current_test_label = QLabel(f"Current Test: {self.test_name}")
        self.current_test_label.setStyleSheet("font-size: 12px; font-weight: 700;")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.current_test_label)
        content.addLayout(header)

        training_body = QHBoxLayout()
        self.preview = LightPreview(
            self.state,
            self.care_areas,
            self._stage_moved,
            self._box_drawn,
        )
        self.preview.stage_position = self.stage_position
        training_body.addWidget(self.preview, 1)

        details_panel = QFrame()
        details_panel.setFixedWidth(365)
        details = QVBoxLayout(details_panel)
        details.setContentsMargins(0, 0, 0, 0)
        details.addWidget(QLabel("Light Level Values"))
        self.channel_table = QTableWidget(3, 3)
        self.channel_table.setHorizontalHeaderLabels(
            [item["name"] for item in self.state["channels"]]
        )
        self.channel_table.setVerticalHeaderLabels(
            ["Light Level", "Camera Gain", "PILO Noise"]
        )
        self.channel_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.channel_table.setFixedHeight(124)
        details.addWidget(self.channel_table)

        analysis_buttons = QHBoxLayout()
        analysis_buttons.addWidget(self.histogram_button)
        analysis_buttons.addWidget(self.sample_plan_button)
        details.addLayout(analysis_buttons)

        noise_frame = QFrame()
        noise_frame.setFrameShape(QFrame.StyledPanel)
        noise_layout = QGridLayout(noise_frame)
        noise_layout.addWidget(QLabel("Noise Box"), 0, 0, 1, 4)
        self.noise_controls = []
        for column, label in enumerate(("X1 (um)", "Y1 (um)", "X2 (um)", "Y2 (um)")):
            control = QDoubleSpinBox()
            dimension = self.die_size_um[column % 2]
            control.setRange(0.0, dimension)
            control.setDecimals(2)
            control.setSingleStep(10.0)
            control.valueChanged.connect(self._noise_coordinates_changed)
            self.noise_controls.append(control)
            noise_layout.addWidget(QLabel(label), 1, column)
            noise_layout.addWidget(control, 2, column)
        self.noise_size_label = QLabel()
        noise_layout.addWidget(self.noise_size_label, 3, 0, 1, 4)
        self.noise_group = QComboBox()
        self.noise_group.addItems(eligible)
        self.noise_group.setCurrentText(self.state.get("noise_box_group", ""))
        self.noise_group.currentTextChanged.connect(self._noise_group_changed)
        noise_layout.addWidget(QLabel("Care Area:"), 4, 0)
        noise_layout.addWidget(self.noise_group, 4, 1, 1, 3)
        self.capture_noise_box = QCheckBox("Enable Noise Box Image Capture for Current Recipe")
        self.capture_noise_box.setChecked(self.state["capture_noise_box_image"])
        self.capture_noise_box.toggled.connect(self._capture_noise_box_changed)
        noise_layout.addWidget(self.capture_noise_box, 5, 0, 1, 4)
        details.addWidget(noise_frame)

        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.instructions.setFrameShape(QFrame.StyledPanel)
        self.instructions.setMinimumHeight(68)
        self.instructions.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.instructions.setStyleSheet("background: white; border: 1px solid #aaa69d; padding: 5px;")
        self.instructions.setText(
            "Click Light Level Training to mark a Noise Box in the selected Care Area, "
            "or use Auto Light for automatic placement."
        )
        details.addWidget(self.instructions, 1)
        training_body.addWidget(details_panel)
        content.addLayout(training_body, 1)

        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setMinimumHeight(54)
        self.summary.setWordWrap(True)
        content.addWidget(self.summary)
        self.stage_prompt = QLabel()
        self.stage_prompt.setStyleSheet("background: white; border: 1px solid #aaa69d; padding: 3px 5px;")
        content.addWidget(self.stage_prompt)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        content.addWidget(self.progress)

        buttons = QHBoxLayout()
        self.back_mark_button = QPushButton("<< Back")
        self.back_mark_button.clicked.connect(self._back_mark)
        self.mark_button = QPushButton("Mark >")
        self.mark_button.clicked.connect(self._mark_corner)
        self.next_mark_button = QPushButton("Next >>")
        self.next_mark_button.clicked.connect(self._mark_corner)
        self.advanced_button = QPushButton("Advanced...")
        self.advanced_button.clicked.connect(self._advanced)
        self.train_button = QPushButton("Train Light")
        self.train_button.clicked.connect(self._train)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self._complete_training_step)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        legend = QPushButton("Legend")
        legend.clicked.connect(self._show_legend)
        for button in (
            self.back_mark_button,
            self.mark_button,
            self.next_mark_button,
            self.advanced_button,
            self.train_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.finish_button)
        buttons.addWidget(cancel)
        buttons.addWidget(legend)
        content.addLayout(buttons)
        root.addLayout(content, 1)
        self._sync_noise_controls()
        self._refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.joystick_timer.activate()

    def hideEvent(self, event):
        self.joystick_timer.stop()
        super().hideEvent(event)

    def _active_regions(self):
        if self.focus_mode != "Active Die":
            return
        dialog = ActiveRegionsDialog(
            self.state["active_regions"],
            self.state["active_regions_enabled"],
            self,
            test_name=self.test_name, die_size_um=self.die_size_um,
            reference_die=self.state["active_reference_die"], wafer_map=self.wafer_map,
            orientation=self.orientation,
        )

        def apply(dialog):
            changes = dict(active_regions=deepcopy(dialog.result_regions),
                           active_regions_enabled=dialog.enable.isChecked(),
                           active_reference_die=list(dialog.reference_die))
            if all(self.state.get(key) == value for key, value in changes.items()):
                return
            self.state.update(changes)
            self.state["trained"] = False
            self.training_step_finished = False
            self.changed = True
            self._refresh()

        self._open_page(dialog, apply)

    def _focus_wizard(self):
        dialog = FocusWizardDialog(
            self.state.get("focus_offset_um", 0.0),
            self.state.get("channels", []),
            self,
        )

        def apply(dialog):
            self.state["focus_offset_um"] = dialog.result_offset
            self.state["focus_trained"] = True
            self.state["trained"] = False
            self.training_step_finished = False
            self.changed = True
            self.instructions.setText(
                f"Focus Wizard applied {dialog.result_offset:+.3f} um. "
                "Run Auto Light or Train Light to refresh the channel levels."
            )
            self._refresh()

        self._open_page(dialog, apply)

    def _auto_light(self):
        if self.state.get("algorithm", "").startswith("Puma") and self.care_areas is not None:
            eligible = eligible_light_training_groups(self.care_areas)
            if not eligible:
                self.instructions.setText("Define an enabled Care Area before running Auto Light.")
                return
            group = next(
                item
                for item in self.care_areas.get("groups", [])
                if item.get("name") == self.noise_group.currentText()
            )
            x, y, width, height = max(
                _training_rectangles(self.care_areas, group),
                key=wafer_care_area if self.care_areas.get("coordinate_space") == "wafer"
                else lambda area: float(area[2]) * float(area[3]),
            )[:4]
            box_width = min(float(width) * 0.45, 1800.0 / self.die_size_um[0])
            box_height = min(float(height) * 0.45, 1800.0 / self.die_size_um[1])
            self.state["noise_box_group"] = group["name"]
            if self.care_areas.get("coordinate_space") == "wafer":
                # A drawn rectangle may straddle the rim. Fit the box towards the wafer center.
                for _ in range(24):
                    left = min(max(x, 0.5 - box_width / 2), x + width - box_width)
                    top = min(max(y, 0.5 - box_height / 2), y + height - box_height)
                    if hypot(abs(left + box_width/2 - 0.5) + box_width/2,
                             abs(top + box_height/2 - 0.5) + box_height/2) <= 0.5:
                        break
                    box_width /= 2
                    box_height /= 2
            else:
                left = float(x) + (float(width) - box_width) / 2
                top = float(y) + (float(height) - box_height) / 2
            self._set_noise_box([left, top, box_width, box_height])
        self._train(automatic=True)
        if self.state.get("trained"):
            self.instructions.setText(
                "Auto Light selected a valid Light Box and optimized all enabled channels."
            )
            self._refresh()

    def _noise_box(self):
        groups = eligible_light_training_groups(self.care_areas)
        if self.care_areas is not None and not groups:
            self.instructions.setText("Define an enabled Care Area before marking the PILO Noise Box.")
            return
        self.workflow_active = True
        self.box_ready = False
        self.training_step_finished = False
        self.first_corner = None
        self.preview.first_corner = None
        self._show_marking_instructions()
        self._stage_moved(self.stage_position)
        self._refresh_workflow_controls()

    def _show_marking_instructions(self):
        guidance = (
            "Use a Fourier-filtered array. Keep the PILO Noise Box inside the selected Care Area "
            "and clear of Page Breaks. If no filtered array is available, choose Legacy Light Training in Advanced."
            if self.state["algorithm"].startswith("Puma") else "Use the selected Care Area."
        )
        self.instructions.setText(
            f"{guidance}\n\n1. Use Move Stage or the joystick and mark the upper-left corner.\n"
            "2. Mark the lower-right corner.\n3. Click Train Light, then Finish and End."
        )

    def _stage_moved(self, position):
        self.stage_position = position
        self.preview.stage_position = position
        self.preview.update()
        if self.workflow_active:
            corner = "upper-left" if self.first_corner is None else "lower-right"
            self.stage_prompt.setText(
                f"Mark the {corner} corner of the Noise Box.     "
                f"X = {position[0] * self.die_size_um[0]:.2f} µm     "
                f"Y = {position[1] * self.die_size_um[1]:.2f} µm"
            )

    def _nudge_stage(self, dx, dy):
        if self.child_page is not None:
            return
        step = alignment_stage_step(self.move_pad.step.currentText())
        width, height = self.die_size_um
        self._stage_moved((
            max(0.0, min(1.0, self.stage_position[0] + dx * step / width)),
            max(0.0, min(1.0, self.stage_position[1] + dy * step / height)),
        ))

    def _mark_corner(self):
        if not self.workflow_active:
            self._noise_box()
            return
        if self.first_corner is None:
            self.first_corner = self.stage_position
            self.box_ready = False
            self.preview.first_corner = self.first_corner
            self.preview.update()
            self._stage_moved(self.stage_position)
            self._show_marking_instructions()
            self._refresh_workflow_controls()
            return
        x1, y1 = self.first_corner
        x2, y2 = self.stage_position
        if x2 <= x1 or y2 <= y1:
            self.instructions.setText("The second corner must be below and to the right of the first corner.")
            return
        self.first_corner = None
        self.preview.first_corner = None
        self._set_noise_box([x1, y1, x2 - x1, y2 - y1])
        self._show_marking_instructions()
        self.stage_prompt.setText("Noise Box marked. Review the coordinates and click Train Light.")

    def _back_mark(self):
        if self.first_corner is not None:
            self.first_corner = None
            self.preview.first_corner = None
            self._stage_moved(self.stage_position)
            self._show_marking_instructions()
        else:
            self.workflow_active = False
            self.instructions.setText("Select Light Level Training to mark the Noise Box.")
        self.preview.update()
        self._refresh_workflow_controls()

    def _box_drawn(self, region):
        self.workflow_active = True
        self.first_corner = None
        self.preview.first_corner = None
        self._set_noise_box(region)
        self._stage_moved(self.preview.stage_position)
        self._show_marking_instructions()
        self.stage_prompt.setText("Noise Box drawn. Review the coordinates and click Train Light.")
        self._refresh_workflow_controls()

    def _set_noise_box(self, region):
        self.box_ready = True
        self.state["noise_box"] = [float(value) for value in region]
        self.state["trained"] = False
        self.training_step_finished = False
        self.changed = True
        self._sync_noise_controls()
        self._refresh()

    def _sync_noise_controls(self):
        self._loading_noise_coordinates = True
        x, y, width, height = self.state["noise_box"]
        values = (
            x * self.die_size_um[0],
            y * self.die_size_um[1],
            (x + width) * self.die_size_um[0],
            (y + height) * self.die_size_um[1],
        )
        for control, value in zip(self.noise_controls, values):
            control.setValue(value)
        self.noise_size_label.setText(
            f"Width x Height: {width * self.die_size_um[0]:.2f} x "
            f"{height * self.die_size_um[1]:.2f} µm"
        )
        self._loading_noise_coordinates = False

    def _noise_coordinates_changed(self, *_args):
        if self._loading_noise_coordinates:
            return
        x1, y1, x2, y2 = [control.value() for control in self.noise_controls]
        self.state["trained"] = False
        self.training_step_finished = False
        self.box_ready = x2 > x1 and y2 > y1
        if x2 <= x1 or y2 <= y1:
            self.noise_size_label.setText("The end point must be below and right of the start.")
            self._refresh()
            return
        self.state["noise_box"] = [
            x1 / self.die_size_um[0],
            y1 / self.die_size_um[1],
            (x2 - x1) / self.die_size_um[0],
            (y2 - y1) / self.die_size_um[1],
        ]
        self.changed = True
        self.noise_size_label.setText(f"Width x Height: {x2 - x1:.2f} x {y2 - y1:.2f} µm")
        self._refresh()

    def _noise_group_changed(self, value):
        self.state["noise_box_group"] = value
        self.state["trained"] = False
        self.training_step_finished = False
        self.changed = True
        if self.workflow_active:
            self.first_corner = self.preview.first_corner = None
            self.box_ready = False
            self._stage_moved(self.stage_position)
            self._show_marking_instructions()
        self._refresh()

    def _capture_noise_box_changed(self, checked):
        self.state["capture_noise_box_image"] = bool(checked)
        self.changed = True

    def _histogram(self):
        if not self.state["trained"]:
            self.instructions.setText("Train the light level before opening the histogram.")
            return
        dialog = LightHistogramDialog(
            self.state["channels"],
            dynamic_range=self.state["dynamic_range"],
            algorithm=self.state["algorithm"],
            endpoint_mode=self.state["endpoint_mode"],
            high_endpoint=self.state["high_endpoint"],
            test_name=self.test_name,
            sample_dies=self.state["sample_dies"],
            parent=self,
        )

        def apply(dialog):
            self.state["channels"] = dialog.result_channels
            self.state["sample_dies"] = dialog.result_sample_dies
            self.changed = True
            self._refresh()

        self._open_page(dialog, apply)

    def _sample_plan(self):
        dialog = LightSamplePlanDialog(
            self.state["sample_dies"],
            test_name=self.test_name,
            parent=self,
        )

        def apply(dialog):
            self.state["sample_dies"] = dialog.result_dies
            self.state["trained"] = False
            self.training_step_finished = False
            self.changed = True
            self._refresh()

        self._open_page(dialog, apply)

    def _advanced(self):
        dialog = AdvancedLightOptionsDialog(self.state, self)

        def apply(dialog):
            self.state.update(dialog.result_options)
            self.state["trained"] = False
            self.training_step_finished = False
            self.changed = True
            self._refresh()

        self._open_page(dialog, apply)

    def _train(self, *, automatic=False):
        if self.first_corner is not None or (self.workflow_active and not self.box_ready):
            self.instructions.setText("Mark both corners of the Noise Box before training.")
            return
        x1, y1, x2, y2 = [control.value() for control in self.noise_controls]
        if x2 <= x1 or y2 <= y1:
            self.instructions.setText("Enter a valid upper-left and lower-right corner before training.")
            return
        errors = validate_light_training_state(
            self.state,
            self.focus_mode,
            self.care_areas,
            self.die_size_um,
        )
        if not automatic and not self.fourier_ready and self.state["algorithm"].startswith("Puma"):
            errors.append("Complete Fourier Filter Training before manual PILO training. "
                          "For an unfiltered area, choose Legacy Light Training in Advanced.")
        if errors:
            self.state["trained"] = False
            self.training_step_finished = False
            self.progress.setValue(0)
            self.instructions.setText("\n".join(errors))
            self.stage_prompt.setText("Training could not start. Review the settings on the right.")
            self._refresh()
            return
        self.progress.setValue(0)
        multiplier = 1.12 if self.state["algorithm"].startswith("Puma") else 1.04
        for index, channel in enumerate(self.state["channels"]):
            channel["light_level"] = max(MIN_LIGHT_LEVEL, round((7.8 - index * 1.85) * multiplier, 2))
            channel["exposure"] = round(0.92 + index * 0.11, 2)
            channel["edr"] = round(15.5 + index * 0.8, 2)
            self.progress.setValue((index + 1) * 33)
        self.progress.setValue(100)
        self.state["trained"] = True
        self.training_step_finished = False
        self.changed = True
        self.stage_prompt.setText("Light levels trained. Review the results and click Finish.")
        self.instructions.setText("Click Finish, then End to keep the results. Cancel restores the original settings.")
        self._refresh()

    def _refresh(self):
        status = "Valid" if self.state["trained"] else "Training required"
        values = ", ".join(f"CH{i + 1} {item['light_level']:.2f}" for i, item in enumerate(self.state["channels"]))
        self.summary.setText(
            f"Algorithm: {self.state['algorithm']} | Dynamic Range: {self.state['dynamic_range']}\n"
            f"Training die: {len(self.state['sample_dies'])} | Focus: "
            f"{self.state['focus_offset_um']:+.3f} um | Light Levels: {values} | Status: {status}"
        )
        for column, channel in enumerate(self.state["channels"]):
            metrics = light_channel_metrics(channel)
            for row, key in enumerate(("light_level", "camera_gain", "pilo_noise")):
                item = QTableWidgetItem(metrics[key])
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.channel_table.setItem(row, column, item)
        self.preview.state = self.state
        self.preview.care_areas = self.care_areas
        self.preview.update()
        self._refresh_workflow_controls()

    def _refresh_workflow_controls(self):
        marking = self.workflow_active
        ready = not marking or (self.box_ready and self.first_corner is None)
        trained = bool(self.state.get("trained")) and ready
        for row in self.setup_commands:
            row.setVisible(not marking)
        for row in self.training_commands:
            row.setVisible(marking)
        self.light_level_button.setEnabled(not marking)
        self.summary.setVisible(not marking)
        self.stage_prompt.setVisible(marking)
        self.histogram_button.setVisible(not marking)
        self.sample_plan_button.setVisible(not marking)
        self.training_histogram.setEnabled(trained)
        self.training_sample_plan.setEnabled(ready)
        self.train_button.setEnabled(ready)
        if not trained:
            self.progress.setValue(0)
        self.preview.marking = marking
        self.preview.show_noise_box = ready
        self.preview.update()
        self.histogram_button.setEnabled(trained)
        self.finish_button.setEnabled(trained)
        self.end_button.setEnabled(trained and self.training_step_finished)
        self.back_mark_button.setEnabled(self.workflow_active)
        self.mark_button.setEnabled(self.workflow_active)
        self.next_mark_button.setEnabled(self.workflow_active)

    def _show_legend(self):
        self.instructions.setText("Gray: Care Area\nYellow: Noise Box\nGreen: Active Region\nRed crosshair: stage position")

    def _complete_training_step(self):
        if not self.state.get("trained") or (self.workflow_active and not self.box_ready):
            self.instructions.setText("Click Train Light and complete training before Finish.")
            return
        self.training_step_finished = True
        self.workflow_active = False
        self.first_corner = None
        self.preview.first_corner = None
        self.instructions.setText(
            "Light Level Training is finished. Review Histogram or Sample Plan if needed, "
            "then click End to retain the results. Cancel keeps the previous settings."
        )
        self.preview.update()
        self._refresh_workflow_controls()

    def _end(self):
        if not self.state.get("trained") or not self.training_step_finished:
            self.instructions.setText("Complete Light Level Training and click Finish before End.")
            return
        self.result_state = deepcopy(self.state)
        self.accept()


class FocusWizardDialog(QDialog):
    def __init__(self, current_offset=0.0, channels=None, parent=None):
        super().__init__(parent)
        self.current_offset = float(current_offset)
        self.channels = deepcopy(channels or [])
        self.result_offset = self.current_offset
        self.setWindowTitle("Focus Wizard")
        self.resize(620, 430)

        layout = QVBoxLayout(self)
        title = QLabel("Automatic Focus Sweep")
        title.setStyleSheet("font-size: 14px; font-weight: 700;")
        layout.addWidget(title)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Current Focus Offset:"))
        self.current = QDoubleSpinBox()
        self.current.setRange(-50.0, 50.0)
        self.current.setDecimals(3)
        self.current.setSingleStep(0.01)
        self.current.setSuffix(" um")
        self.current.setValue(self.current_offset)
        controls.addWidget(self.current)
        controls.addWidget(QLabel("Sweep Step:"))
        self.step = QDoubleSpinBox()
        self.step.setRange(0.01, 5.0)
        self.step.setDecimals(3)
        self.step.setSingleStep(0.01)
        self.step.setSuffix(" um")
        self.step.setValue(0.05)
        controls.addWidget(self.step)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.results = QTableWidget(9, 4)
        self.results.setHorizontalHeaderLabels(
            ["Focus Offset (um)", "Contrast", "Sharpness", "Result"]
        )
        for column, width in enumerate((145, 115, 115, 100)):
            self.results.setColumnWidth(column, width)
        layout.addWidget(self.results, 1)

        self.summary = QLabel(
            "Run the sweep to measure nine focus positions around the current offset."
        )
        self.summary.setWordWrap(True)
        self.summary.setFrameShape(QFrame.StyledPanel)
        self.summary.setMinimumHeight(48)
        layout.addWidget(self.summary)

        buttons = QHBoxLayout()
        self.run_button = QPushButton("Run Focus Sweep")
        self.run_button.clicked.connect(self._run)
        self.apply_button = QPushButton("Apply Best Focus")
        self.apply_button.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.run_button)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self._run()

    def _run(self):
        center = self.current.value()
        step = self.step.value()
        average_light = (
            sum(float(channel.get("light_level", 0.0)) for channel in self.channels)
            / max(1, len(self.channels))
        )
        target = center + max(-0.15, min(0.15, (average_light - 5.5) * 0.08))
        samples = []
        width = max(0.04, step * 1.8)
        for row in range(9):
            offset = center + (row - 4) * step
            sharpness = 100.0 * exp(-((offset - target) / width) ** 2)
            contrast = 42.0 + sharpness * 0.54
            samples.append((sharpness, offset))
            for column, value in enumerate(
                (f"{offset:+.3f}", f"{contrast:.2f}", f"{sharpness:.2f}", "")
            ):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.results.setItem(row, column, item)
        _, self.result_offset = max(samples)
        best_row = min(
            range(9),
            key=lambda row: abs(
                float(self.results.item(row, 0).text()) - self.result_offset
            ),
        )
        self.results.setItem(best_row, 3, QTableWidgetItem("Best"))
        self.results.selectRow(best_row)
        self.summary.setText(
            f"Sweep complete. Best focus: {self.result_offset:+.3f} um at "
            f"sharpness {samples[best_row][0]:.2f}."
        )

    def _accept(self):
        if self.results.item(0, 0) is None:
            self._run()
        self.accept()


class LightPreview(QWidget):
    def __init__(self, state, care_areas=None, on_stage_moved=None, on_box_drawn=None, parent=None):
        super().__init__(parent)
        self.state = state
        self.care_areas = care_areas
        self.on_stage_moved = on_stage_moved or (lambda position: None)
        self.on_box_drawn = on_box_drawn or (lambda region: None)
        self.marking = False
        self.show_noise_box = True
        self.stage_position = (0.28, 0.30)
        self.first_corner = None
        self.drag_start = None
        self.setMinimumSize(480, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def _point(self, event):
        return event.position() if hasattr(event, "position") else event.pos()

    def _normalized(self, point):
        return (
            max(0.0, min(1.0, float(point.x()) / max(1, self.width()))),
            max(0.0, min(1.0, float(point.y()) / max(1, self.height()))),
        )

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self.drag_start = self._normalized(self._point(event))
        self.stage_position = self.drag_start
        self.on_stage_moved(self.stage_position)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        self.stage_position = self._normalized(self._point(event))
        self.on_stage_moved(self.stage_position)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag_start is None:
            return
        end = self._normalized(self._point(event))
        start = self.drag_start
        self.drag_start = None
        self.stage_position = end
        if abs(end[0] - start[0]) >= 0.01 and abs(end[1] - start[1]) >= 0.01:
            self.on_box_drawn(
                [
                    min(start[0], end[0]),
                    min(start[1], end[1]),
                    abs(end[0] - start[0]),
                    abs(end[1] - start[1]),
                ]
            )
        else:
            self.on_stage_moved(self.stage_position)
        self.update()

    def _draw_box(self, painter, area, pen, brush):
        x, y, width, height = area[:4]
        painter.setPen(pen)
        painter.setBrush(brush)
        painter.drawRect(
            int(x * self.width()),
            int(y * self.height()),
            max(1, int(width * self.width())),
            max(1, int(height * self.height())),
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            paint_simulated_die(painter, self.rect(), channel=2, brightfield=True)
            painter.setPen(QPen(QColor("#777777"), 1))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            for group in (self.care_areas or {}).get("groups", []):
                if not group.get("enabled", True):
                    continue
                page_break = "Page Break" in group.get("kind", "")
                selected = self.marking and group.get("name") == self.state.get("noise_box_group")
                for area in group.get("areas", []):
                    self._draw_box(
                        painter,
                        area,
                        QPen(QColor("#ec50de"), 2, Qt.DashLine) if selected
                        else QPen(QColor("#c049c9" if page_break else "#9a9a9a"), 2),
                        QColor(192, 73, 201, 60) if page_break else QColor(165, 165, 165, 90),
                    )
            if self.show_noise_box:
                self._draw_box(painter, self.state["noise_box"], QPen(QColor("#352e04"), 1),
                               QColor(151, 133, 0, 195))
                self._draw_box(painter, self.state["noise_box"], QPen(QColor("#ffed87"), 1),
                               QBrush(QColor("#fff2ac"), Qt.BDiagPattern))
            for region in self.state.get("active_regions", []):
                self._draw_box(
                    painter,
                    region,
                    QPen(QColor("#22a850"), 2),
                    QColor(34, 205, 96, 55),
                )
            if self.drag_start is not None or self.first_corner is not None:
                start, end = self.first_corner or self.drag_start, self.stage_position
                self._draw_box(
                    painter,
                    [
                        min(start[0], end[0]),
                        min(start[1], end[1]),
                        abs(end[0] - start[0]),
                        abs(end[1] - start[1]),
                    ],
                    QPen(QColor("#ffcf20"), 2),
                    QColor(255, 207, 32, 45),
                )
            painter.setPen(QPen(QColor("#e53935"), 2))
            cross_x = int(self.stage_position[0] * self.width())
            cross_y = int(self.stage_position[1] * self.height())
            painter.drawLine(cross_x - 10, cross_y, cross_x + 10, cross_y)
            painter.drawLine(cross_x, cross_y - 10, cross_x, cross_y + 10)
            if self.first_corner is not None:
                painter.setPen(QPen(QColor("#1554ef"), 2))
                first_x = int(self.first_corner[0] * self.width())
                first_y = int(self.first_corner[1] * self.height())
                painter.drawLine(first_x - 8, first_y, first_x + 8, first_y)
                painter.drawLine(first_x, first_y - 8, first_x, first_y + 8)
        finally:
            painter.end()


class ActiveRegionCanvas(QWidget):
    def __init__(self, regions, on_drawn, on_selected, parent=None, *, die_size_um=(1, 1), on_stage=None):
        super().__init__(parent)
        self.die_size_um = die_size_um
        self.on_stage = on_stage
        self.stage_position = (0.0, 0.0)
        self.suggestion = None
        self.regions = regions
        self.on_drawn = on_drawn
        self.on_selected = on_selected
        self.selected_index = -1
        self.drag_start = None
        self.drag_current = None
        self.setMinimumSize(460, 420)

    def _die_geometry(self):
        width, height = self.die_size_um
        scale = min((self.width() - 36) / width, (self.height() - 36) / height)
        w, h = width * scale, height * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _normalized_point(self, point):
        die = self._die_geometry()
        x = max(0.0, min(1.0, (point.x() - die.x()) / die.width()))
        y = max(0.0, min(1.0, (point.y() - die.y()) / die.height()))
        return x, y

    def _point_in_die(self, point):
        return self._die_geometry().contains(point)

    def _region_at(self, point):
        x, y = self._normalized_point(point)
        for index in reversed(range(len(self.regions))):
            rx, ry, width, height = self.regions[index]
            if rx <= x <= rx + width and ry <= y <= ry + height:
                return index
        return -1

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = event.position() if hasattr(event, "position") else event.pos()
        if not self._point_in_die(point):
            return
        self.drag_start = self._normalized_point(point)
        self.drag_current = self.drag_start
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        point = event.position() if hasattr(event, "position") else event.pos()
        self.drag_current = self._normalized_point(point)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag_start is None:
            return
        point = event.position() if hasattr(event, "position") else event.pos()
        end = self._normalized_point(point)
        start = self.drag_start
        self.drag_start = None
        self.drag_current = None
        x = min(start[0], end[0])
        y = min(start[1], end[1])
        width = abs(end[0] - start[0])
        height = abs(end[1] - start[1])
        if width < 0.01 or height < 0.01:
            if self.on_stage:
                self.on_stage(*end)
            index = self._region_at(point)
            if index >= 0 and self.suggestion is None:
                self.on_selected(index)
            self.update()
            return
        self.on_drawn([x, y, width, height])
        self.update()

    def _draw_region(self, painter, region, pen, brush):
        die = self._die_geometry()
        x, y, width, height = region
        painter.setPen(pen)
        painter.setBrush(brush)
        painter.drawRect(QRectF(die.x() + x * die.width(), die.y() + y * die.height(),
                                width * die.width(), height * die.height()))

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#656565"))
            die = self._die_geometry()
            paint_simulated_die(painter, die.toRect(), channel=2, brightfield=True)
            painter.fillRect(die, QColor(201, 198, 202, 175))
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(die)
            for index, region in enumerate(self.regions):
                selected = index == self.selected_index
                self._draw_region(
                    painter,
                    region,
                    QPen(QColor("#f9d531" if selected else "#f3f1ed"), 2 if selected else 1),
                    QColor(255, 216, 25, 170) if selected else QColor(49, 49, 255, 145),
                )
            if self.suggestion is not None:
                self._draw_region(painter, self.suggestion, QPen(QColor("#ffff79"), 2, Qt.DashLine),
                                  QColor(255, 219, 44, 80))
            if self.drag_start is not None and self.drag_current is not None:
                start, end = self.drag_start, self.drag_current
                self._draw_region(
                    painter,
                    [
                        min(start[0], end[0]),
                        min(start[1], end[1]),
                        abs(end[0] - start[0]),
                        abs(end[1] - start[1]),
                    ],
                    QPen(QColor("#ffcf20"), 2),
                    QColor(255, 207, 32, 45),
                )
            x, y = self.stage_position
            cx, cy = round(die.x() + x * die.width()), round(die.y() + y * die.height())
            painter.setPen(QPen(QColor("#ef2018"), 2))
            painter.drawLine(cx - 12, cy, cx + 12, cy)
            painter.drawLine(cx, cy - 12, cx, cy + 12)
        finally:
            painter.end()


class ActiveRegionsDialog(_LightWorkspace):
    def __init__(self, regions, enabled, parent=None, *, test_name="Test 1",
                 die_size_um=(5100.0, 16600.0), reference_die=None, wafer_map=None, orientation=180):
        super().__init__(parent)
        self.result_regions = deepcopy(regions or [])
        self.selected_index = 0 if self.result_regions else -1
        self.die_size_um = tuple(map(float, die_size_um))
        self.reference_die = tuple(reference_die or (0, 0))
        self.previous_stage = None
        self.wafer_map = wafer_map or {}
        self.orientation = orientation
        self.origin = wafer_origin_um(self._die_state(), self.wafer_map)
        self._loading = False
        self._requested_size = None
        self.setWindowTitle("Active Region")
        self.resize(1200, 740)
        self.setStyleSheet("""
            QDialog { background: #d5d2ca; }
            QLabel#testTitle { font-weight: bold; border: 1px solid #928f85; padding: 6px; }
            QLabel#instructions { background: white; border: 1px solid #aaa69d; padding: 8px; }
            QTableWidget { background: white; gridline-color: #aaa69d; }
        """)
        root = QHBoxLayout(self.main_page)
        root.setContentsMargins(0, 0, 9, 0)
        sidebar = NavigationPanel()
        commands = sidebar.layout()
        self.reference_button = ClassicButton("Reference Die")
        self.reference_button.clicked.connect(self._reference_die)
        self.die_label = QLabel()
        self.die_label.setAlignment(Qt.AlignCenter)
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge)
        self.end_button = ClassicButton("End")
        self.end_button.clicked.connect(self._finish)
        commands.addWidget(SubmenuButtonRow(self.reference_button))
        commands.addWidget(self.die_label)
        commands.addStretch()
        commands.addWidget(self.move_pad)
        commands.addSpacing(16)
        commands.addWidget(SubmenuButtonRow(self.end_button))
        root.addWidget(sidebar)

        center = QVBoxLayout()
        center.setContentsMargins(0, 9, 0, 9)
        self.canvas = ActiveRegionCanvas(self.result_regions, self._region_drawn, self._select_region,
                                         self, die_size_um=self.die_size_um, on_stage=self._move_stage)
        center.addWidget(self.canvas, 1)
        actions = QHBoxLayout()
        actions.addStretch()
        self.mark_button = QPushButton("Mark")
        self.mark_button.clicked.connect(self._mark)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        for button in (self.mark_button, self.cancel_button):
            button.setFixedSize(120, 38)
            actions.addWidget(button)
        actions.addStretch()
        center.addLayout(actions)
        root.addLayout(center, 1)

        side = QWidget()
        side.setFixedWidth(360)
        panel = QVBoxLayout(side)
        panel.setContentsMargins(0, 9, 0, 9)
        self.test_label = QLabel(test_name)
        self.test_label.setAlignment(Qt.AlignCenter)
        self.test_label.setObjectName("testTitle")
        panel.addWidget(self.test_label)
        group = QGroupBox("Active Region")
        editor = QVBoxLayout(group)
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.instructions.setObjectName("instructions")
        editor.addWidget(self.instructions)
        full_die = QCheckBox("Use Full Die")
        full_die.setChecked(True)
        full_die.setEnabled(False)
        editor.addWidget(full_die)
        self.enable = QCheckBox("Enable")
        self.enable.setToolTip("Use these focus regions during inspection. Clear to keep the definitions only.")
        self.enable.setChecked(bool(enabled))
        editor.addWidget(self.enable)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", "Start Point", "End Point"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setColumnWidth(0, 40)
        for column in (1, 2):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setMinimumHeight(140)
        self.table.setMaximumHeight(222)
        self.table.currentCellChanged.connect(self._table_selection_changed)
        editor.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.delete_button = QPushButton("Delete")
        self.delete_all_button = QPushButton("Delete All")
        for button, handler in ((self.new_button, self._new), (self.delete_button, self._delete),
                                (self.delete_all_button, self._delete_all)):
            button.clicked.connect(handler)
            buttons.addWidget(button)
        editor.addLayout(buttons)
        panel.addWidget(group, 1)
        info = QGroupBox("Die coordinates (µm)")
        fields = QGridLayout(info)
        self.position_label = QLabel()
        self.suggestion_label = QLabel()
        self.suggestion_label.setWordWrap(True)
        fields.addWidget(self.position_label, 0, 0, 1, 2)
        fields.addWidget(self.suggestion_label, 1, 0, 1, 2)
        self.coordinate_controls = []
        for row, label in enumerate(("X (%)", "Y (%)", "Width (%)", "Height (%)"), start=2):
            control = QDoubleSpinBox()
            control.setDecimals(5)
            control.setSingleStep(0.5)
            control.setRange(0, 100)
            control.setKeyboardTracking(False)
            control.valueChanged.connect(self._coordinates_changed)
            fields.addWidget(QLabel(label), row, 0)
            fields.addWidget(control, row, 1)
            self.coordinate_controls.append(control)
        panel.addWidget(info)
        root.addWidget(side)
        self.joystick_timer = StageJoystick(self, self._nudge)
        self._refresh()

    def _die_state(self):
        return dict(die_size_um=self.die_size_um, selected_die=self.reference_die)

    def showEvent(self, event):
        super().showEvent(event)
        self.previous_stage = stage_link.current_stage()
        stage_link.subscribe(self._follow_stage)
        self.joystick_timer.activate()
        self._move_stage(0, 0)

    def hideEvent(self, event):
        self.joystick_timer.stop()
        stage_link.unsubscribe(self._follow_stage)
        if self.previous_stage is not None and self.result() != QDialog.Accepted:
            stage_link.publish(*self.previous_stage)
        self.previous_stage = None
        super().hideEvent(event)

    def _reference_die(self):
        dialog = SelectDieDialog(self._die_state(), self.wafer_map, self.orientation, self)
        dialog.setWindowTitle("Reference Die")
        self.joystick_timer.stop()

        def apply(dialog):
            if dialog.selected_die is not None:
                self.reference_die = tuple(dialog.selected_die)
                self.origin = wafer_origin_um(self._die_state(), self.wafer_map)
                self._move_stage(0, 0)

        self._open_page(dialog, apply)
        dialog.finished.connect(lambda _: self.joystick_timer.activate())

    def _move_stage(self, x, y):
        w, h = self.die_size_um
        left, top = self.origin
        stage_link.publish(left + min(1, max(0, x)) * w, top + min(1, max(0, y)) * h, force=True)

    def _follow_stage(self, x, y):
        if self.child_page is not None:
            return
        w, h = self.die_size_um
        left, top = self.origin
        self.canvas.stage_position = (min(1, max(0, (x - left) / w)), min(1, max(0, (y - top) / h)))
        self.die_label.setText(f"Col {self.reference_die[0]}, Row {self.reference_die[1]}")
        u, v = self.canvas.stage_position
        self.position_label.setText(f"Stage    X = {u*w:.3f}    Y = {v*h:.3f}")
        if self.canvas.suggestion is not None:
            self._suggest()
        self.canvas.update()

    def _nudge(self, dx, dy):
        step = alignment_stage_step(self.move_pad.step.currentText())
        x, y = self.canvas.stage_position
        w, h = self.die_size_um
        self._move_stage(x + dx * step / w, y + dy * step / h)

    def keyPressEvent(self, event):
        moves = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if event.key() in moves:
            self._nudge(*moves[event.key()])
        else:
            super().keyPressEvent(event)

    def _new(self):
        self._requested_size = (1, 1)
        self.canvas.suggestion = []
        self._suggest()
        self._refresh()

    def _suggest(self):
        x, y = self.canvas.stage_position
        w, h = self.die_size_um
        width, height = self._requested_size
        self.canvas.suggestion = [x, y, min(width, 1-x), min(height, 1-y)]
        self.suggestion_label.setText(f"Suggested maximum    {(1-x)*w:.3f} × {(1-y)*h:.3f} µm")
        self.mark_button.setEnabled(min(self.canvas.suggestion[2:]) > 0)
        self._sync_coordinates()
        self.canvas.update()

    def _mark(self):
        if self.canvas.suggestion and self.mark_button.isEnabled():
            self.result_regions.append(self.canvas.suggestion)
            self.canvas.suggestion = None
            self._refresh(len(self.result_regions) - 1)

    def reject(self):
        if self.canvas.suggestion is not None:
            self.canvas.suggestion = None
            self._refresh()
            return
        super().reject()

    def _region_drawn(self, region):
        if self.canvas.suggestion is not None:
            self._requested_size = region[2:]
            self._move_stage(*region[:2])
        else:
            self.result_regions.append(region)
            self._refresh(len(self.result_regions) - 1)

    def _select_region(self, index):
        if 0 <= index < len(self.result_regions) and self.canvas.suggestion is None:
            self._refresh(index)

    def _table_selection_changed(self, current_row, *_):
        if not self._loading:
            self._select_region(current_row)

    def _sync_coordinates(self):
        self._loading = True
        region = self.canvas.suggestion
        if region is None and self.selected_index >= 0:
            region = self.result_regions[self.selected_index]
        for i, control in enumerate(self.coordinate_controls):
            control.setEnabled(region is not None)
            control.setValue(region[i] * 100 if region else 0)
        self._loading = False

    def _coordinates_changed(self, *_args):
        if self._loading:
            return
        x, y, width, height = [control.value() / 100 for control in self.coordinate_controls]
        if self.canvas.suggestion is not None:
            if self.sender() in self.coordinate_controls[2:]:
                self._requested_size = (width, height)
            self._move_stage(x, y)
        elif self.selected_index >= 0:
            self.result_regions[self.selected_index] = [x, y, min(width, 1-x), min(height, 1-y)]
            self._refresh()

    def _delete(self):
        if self.selected_index >= 0:
            self.result_regions.pop(self.selected_index)
            if not self.result_regions:
                self.enable.setChecked(False)
            self._refresh()

    def _delete_all(self):
        self.result_regions.clear()
        self.enable.setChecked(False)
        self._refresh()

    def _refresh(self, selected_index=None):
        if selected_index is not None:
            self.selected_index = selected_index
        count = len(self.result_regions)
        self.selected_index = min(self.selected_index, count - 1)
        pending = self.canvas.suggestion is not None
        self._loading = True
        self.table.setRowCount(count)
        w, h = self.die_size_um
        for row, (x, y, width, height) in enumerate(self.result_regions):
            points = [str(row + 1), f"X={x*w:.3f}\nY={y*h:.3f}", f"X={(x+width)*w:.3f}\nY={(y+height)*h:.3f}"]
            for col, value in enumerate(points):
                item = QTableWidgetItem(value)
                self.table.setItem(row, col, item)
            number = QLabel(str(row + 1))
            number.setAlignment(Qt.AlignCenter)
            color = "#ffdb28" if row == self.selected_index else "#ffeed0"
            number.setStyleSheet(f"background: {color}; color: black;")
            number.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.table.setCellWidget(row, 0, number)
        if self.selected_index >= 0:
            self.table.selectRow(self.selected_index)
        self._loading = False
        self.canvas.selected_index = self.selected_index
        self.canvas.update()
        self.table.setEnabled(not pending)
        self.delete_button.setEnabled(bool(count) and not pending)
        self.delete_all_button.setEnabled(bool(count) and not pending)
        self.new_button.setEnabled(not pending)
        self.end_button.setEnabled(not pending)
        self.reference_button.setEnabled(not pending)
        if pending:
            self.instructions.setText("Move to the upper-left corner. Adjust the suggested size or drag a box, then click Mark.")
        else:
            self.instructions.setText("Define active regions to address defocus in the die. Click New or drag a rectangle.")
            self.suggestion_label.setText("Start and end points are relative to the die.")
            self.mark_button.setEnabled(False)
        self._sync_coordinates()

    def _finish(self):
        if self.canvas.suggestion is not None:
            return
        for x, y, width, height in self.result_regions:
            if width <= 0 or height <= 0 or x < 0 or y < 0 or x + width > 1 or y + height > 1:
                self.instructions.setText("Every Active Region must have positive size and remain inside the die.")
                return
        if self.enable.isChecked() and not self.result_regions:
            self.instructions.setText("Create at least one Active Region before enabling this option.")
            return
        self.accept()


class NoiseBoxDialog(QDialog):
    def __init__(
        self,
        noise_box,
        parent=None,
        *,
        group_names=None,
        selected_group="",
        die_size_um=(5100.0, 16600.0),
    ):
        super().__init__(parent)
        self.result_box = list(noise_box or [0.28, 0.30, 0.30, 0.10])
        self.result_group = selected_group
        self.die_size_um = [max(1.0, float(value)) for value in die_size_um[:2]]
        self.setWindowTitle("Light Level Training - Noise Box")
        self.setFixedSize(470, 330)
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Mark the upper-left and lower-right corners of the noise box."), 0, 0, 1, 2)
        self.group = QComboBox()
        self.group.addItems(list(group_names or []))
        self.group.setCurrentText(selected_group)
        self.group.setEnabled(bool(group_names))
        layout.addWidget(QLabel("Care Area:"), 1, 0)
        layout.addWidget(self.group, 1, 1)
        self.controls = []
        dimensions = [
            self.die_size_um[0], self.die_size_um[1],
            self.die_size_um[0], self.die_size_um[1],
        ]
        for row, (label, value, dimension) in enumerate(
            zip(["X (um):", "Y (um):", "Width (um):", "Height (um):"], self.result_box, dimensions),
            start=2,
        ):
            control = QDoubleSpinBox()
            control.setRange(0.0, dimension)
            control.setSingleStep(10.0)
            control.setDecimals(1)
            control.setValue(float(value) * dimension)
            self.controls.append(control)
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        self.instructions = QLabel("PILO noise boxes are limited to 2000 x 2000 um and must remain inside the selected Care Area.")
        self.instructions.setWordWrap(True)
        layout.addWidget(self.instructions, 6, 0, 1, 2)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(finish, 7, 0)
        layout.addWidget(cancel, 7, 1)

    def _finish(self):
        x_um, y_um, width_um, height_um = [control.value() for control in self.controls]
        if width_um > 2000.0 or height_um > 2000.0:
            self.instructions.setText("The PILO noise box exceeds the 2000 x 2000 um limit.")
            return
        x = x_um / self.die_size_um[0]
        y = y_um / self.die_size_um[1]
        width = width_um / self.die_size_um[0]
        height = height_um / self.die_size_um[1]
        if x + width > 1.0 or y + height > 1.0:
            self.instructions.setText("The noise box must stay inside the die.")
            return
        self.result_box = [x, y, width, height]
        self.result_group = self.group.currentText()
        self.accept()


class AdvancedLightOptionsDialog(QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.result_options = None
        self.setWindowTitle("Advanced Light Options")
        outer = QVBoxLayout(self)
        panel = QGroupBox("Training parameters")
        panel.setFixedSize(560, 350)
        outer.addWidget(panel, 0, Qt.AlignCenter)
        layout = QGridLayout(panel)
        self.algorithm = QComboBox()
        self.algorithm.addItems([
            "Puma Illumination Level Optimization",
            "Legacy Light Training",
        ])
        self.algorithm.setCurrentText(state["algorithm"])
        self.dynamic_range = QComboBox()
        self.dynamic_range.addItems(["Extended", "Exposure Control"])
        self.dynamic_range.setCurrentText(state["dynamic_range"])
        self.endpoint_mode = QComboBox()
        self.endpoint_mode.addItems(["Auto", "Manual"])
        self.endpoint_mode.setCurrentText(state["endpoint_mode"])
        self.high_endpoint = QSpinBox()
        self.high_endpoint.setRange(1, 4095)
        self.high_endpoint.setValue(int(state["high_endpoint"]))
        self.density = QDoubleSpinBox()
        self.density.setRange(0.0001, 1.0)
        self.density.setDecimals(4)
        self.density.setSingleStep(0.0001)
        self.density.setValue(float(state["density"]))
        rows = [
            ("Setup Exposure Scheme:", self.algorithm),
            ("Dynamic Range:", self.dynamic_range),
            ("Endpoint Mode:", self.endpoint_mode),
            ("High Endpoint:", self.high_endpoint),
            ("High Density:", self.density),
        ]
        for row, (label, control) in enumerate(rows):
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        self.endpoint_mode.currentTextChanged.connect(
            lambda value: self.high_endpoint.setEnabled(value == "Manual")
        )
        self.high_endpoint.setEnabled(self.endpoint_mode.currentText() == "Manual")
        note = QLabel("Extended dynamic range is recommended for new array and logic recipes.")
        note.setWordWrap(True)
        layout.addWidget(note, 5, 0, 1, 2)
        ok = QPushButton("OK")
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(ok, 6, 0)
        layout.addWidget(cancel, 6, 1)

    def _accept(self):
        self.result_options = {
            "algorithm": self.algorithm.currentText(),
            "dynamic_range": self.dynamic_range.currentText(),
            "endpoint_mode": self.endpoint_mode.currentText(),
            "high_endpoint": self.high_endpoint.value(),
            "density": self.density.value(),
        }
        self.accept()


class LightHistogramDialog(_LightWorkspace):
    def __init__(
        self,
        channels,
        dynamic_range="Extended",
        algorithm="Puma Illumination Level Optimization",
        endpoint_mode="Auto",
        high_endpoint=3480,
        test_name="Test 1",
        sample_dies=None,
        parent=None,
    ):
        super().__init__(parent)
        self.result_channels = deepcopy(channels)
        self.result_sample_dies = deepcopy(sample_dies or [[0, 0]])
        self.setWindowTitle("Light Level Histogram")
        self.resize(1120, 700)
        self.test_name = test_name
        layout = QVBoxLayout(self.main_page)
        body = QHBoxLayout()

        self.tabs = QTabWidget()
        self.plots = []
        for channel in self.result_channels:
            plot = HistogramPlot([channel])
            self.plots.append(plot)
            self.tabs.addTab(plot, channel["name"])
        self.plot = self.plots[0]
        body.addWidget(self.tabs, 1)

        details = QFrame()
        details.setFixedWidth(365)
        details_layout = QVBoxLayout(details)
        current_test = QLabel(f"Current Test: {test_name}")
        current_test.setStyleSheet("font-size: 13px; font-weight: 700;")
        details_layout.addWidget(current_test)
        self.value_table = QTableWidget(3, len(self.result_channels))
        self.value_table.setHorizontalHeaderLabels(
            [item["name"] for item in self.result_channels]
        )
        self.value_table.setVerticalHeaderLabels(
            ["Light Level", "Camera Gain", "PILO Noise"]
        )
        self.value_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.value_table.setFixedHeight(124)
        details_layout.addWidget(self.value_table)

        controls = QGridLayout()
        self.levels = []
        self.exposures = []
        for column, channel in enumerate(self.result_channels):
            controls.addWidget(QLabel(channel["name"]), 0, column)
            level = light_level_editor(channel["light_level"])
            exposure = QDoubleSpinBox()
            exposure.setRange(0.1, 16.0)
            exposure.setValue(float(channel["exposure"]))
            exposure.setVisible(dynamic_range != "Extended")
            self.levels.append(level)
            self.exposures.append(exposure)
            controls.addWidget(level, 1, column)
            controls.addWidget(exposure, 2, column)
        details_layout.addWidget(QLabel("Light Level / Exposure Control"))
        details_layout.addLayout(controls)
        algorithm_summary = QLabel(
            f"Light Level Algorithm\nAlgorithm Type: {algorithm}\n"
            f"Endpoint Mode: {endpoint_mode}\nEndpoints: High {high_endpoint}"
        )
        algorithm_summary.setFrameShape(QFrame.StyledPanel)
        algorithm_summary.setWordWrap(True)
        details_layout.addWidget(algorithm_summary)
        instructions = QLabel(
            "1. Change Light Level or Exposure Control values.\n"
            "2. Click Analyze to redraw every channel histogram.\n"
            "3. Finish saves the analyzed values; Cancel restores the originals."
        )
        instructions.setFrameShape(QFrame.StyledPanel)
        instructions.setWordWrap(True)
        details_layout.addWidget(instructions, 1)
        body.addWidget(details)
        layout.addLayout(body, 1)

        buttons = QHBoxLayout()
        self.analyze_button = QPushButton("Analyze")
        self.analyze_button.clicked.connect(self._analyze)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        sample_plan = QPushButton("Sample Plan")
        sample_plan.clicked.connect(self._sample_plan)
        buttons.addWidget(self.analyze_button)
        buttons.addStretch(1)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        buttons.addWidget(sample_plan)
        layout.addLayout(buttons)
        self._refresh_values()

    def _analyze(self):
        for index, channel in enumerate(self.result_channels):
            channel["light_level"] = self.levels[index].value()
            channel["exposure"] = self.exposures[index].value()
        for index, plot in enumerate(self.plots):
            plot.channels = [self.result_channels[index]]
            plot.update()
        self._refresh_values()

    def _refresh_values(self):
        for column, channel in enumerate(self.result_channels):
            metrics = light_channel_metrics(channel)
            for row, key in enumerate(("light_level", "camera_gain", "pilo_noise")):
                item = QTableWidgetItem(metrics[key])
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.value_table.setItem(row, column, item)

    def _sample_plan(self):
        dialog = LightSamplePlanDialog(self.result_sample_dies, parent=self, test_name=self.test_name)

        def apply(dialog):
            self.result_sample_dies = dialog.result_dies

        self._open_page(dialog, apply)

    def _finish(self):
        self._analyze()
        self.accept()


class HistogramPlot(QWidget):
    def __init__(self, channels, parent=None):
        super().__init__(parent)
        self.channels = channels
        self.setMinimumHeight(330)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#f5f5f2"))
            painter.setPen(QPen(QColor("#555555"), 1))
            margin = 40
            painter.drawLine(margin, self.height() - margin, self.width() - 20, self.height() - margin)
            painter.drawLine(margin, 20, margin, self.height() - margin)
            colors = ["#215fd5", "#d33131", "#159447"]
            width = max(1, self.width() - margin - 24)
            height = max(1, self.height() - 70)
            for channel_index, channel in enumerate(self.channels):
                scale = min(1.4, float(channel["light_level"]) / 8.0)
                painter.setPen(QPen(QColor(colors[channel_index]), 2))
                previous = None
                for x in range(width):
                    normalized = x / max(1, width - 1)
                    peak = 0.28 + channel_index * 0.20
                    value = exp(-((normalized - peak) ** 2) / 0.012) * scale
                    point = (margin + x, self.height() - margin - int(value * height * 0.72))
                    if previous:
                        painter.drawLine(previous[0], previous[1], point[0], point[1])
                    previous = point
        finally:
            painter.end()


class LightSamplePlanDialog(QDialog):
    def __init__(self, sample_dies, parent=None, test_name="Test 1"):
        super().__init__(parent)
        self.result_dies = deepcopy(sample_dies or [[0, 0]])
        self.setWindowTitle("Light Level Sample Plan")
        self.resize(1120, 740)
        outer = QVBoxLayout(self)
        root = QHBoxLayout()
        self.canvas = LightDieCanvas(self.result_dies)
        root.addWidget(self.canvas, 1)

        controls_frame = QFrame()
        controls_frame.setFixedWidth(330)
        controls = QVBoxLayout(controls_frame)
        current_test = QLabel(f"Current Test: {test_name}")
        current_test.setStyleSheet("font-size: 13px; font-weight: 700;")
        controls.addWidget(current_test)
        controls.addWidget(QLabel("Selection Mode"))
        for mode in ["Toggle", "Add", "Remove", "Set Reference Die"]:
            button = QRadioButton(mode)
            button.setChecked(mode == "Toggle")
            button.toggled.connect(
                lambda checked, value=mode: setattr(self.canvas, "mode", value)
                if checked
                else None
            )
            controls.addWidget(button)
        all_die = QPushButton("Set All Die to Selection Mode")
        all_die.clicked.connect(self.canvas.apply_all)
        controls.addWidget(all_die)
        controls.addSpacing(10)

        self.edge_enabled = QCheckBox("Edge Exclusion")
        self.edge_enabled.toggled.connect(self._edge_controls_changed)
        controls.addWidget(self.edge_enabled)
        self.edge_units = QComboBox()
        self.edge_units.addItems(["In microns", "As % of radius"])
        controls.addWidget(self.edge_units)
        self.edge = QDoubleSpinBox()
        self.edge.setRange(0.0, 150000.0)
        self.edge.setValue(3000.0)
        controls.addWidget(self.edge)
        self.apply_edge_button = QPushButton("Apply")
        self.apply_edge_button.clicked.connect(self._apply_edge_exclusion)
        controls.addWidget(self.apply_edge_button)
        outside = QPushButton("Set Outside Die to Selection Mode")
        outside.clicked.connect(lambda: self.canvas.apply_edge(self._edge_percent(), True))
        inside = QPushButton("Set Inside Die to Selection Mode")
        inside.clicked.connect(lambda: self.canvas.apply_edge(self._edge_percent(), False))
        controls.addWidget(outside)
        controls.addWidget(inside)
        legend = QLabel(
            "Legend\nMagenta: Light Training Die\nCyan: Reference Die\n"
            "Gray: Reticle\nDashed circle: Edge Exclusion Boundary"
        )
        legend.setFrameShape(QFrame.StyledPanel)
        controls.addWidget(legend)
        controls.addStretch(1)
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        controls.addWidget(self.instructions)
        self.count = QLabel()
        controls.addWidget(self.count)
        root.addWidget(controls_frame)
        outer.addLayout(root, 1)

        self.canvas.on_change = self._refresh_count
        buttons = QHBoxLayout()
        self.undo_button = QPushButton("<< Undo")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo >>")
        self.redo_button.clicked.connect(self.canvas.redo)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.undo_button)
        buttons.addWidget(self.redo_button)
        buttons.addStretch(1)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        outer.addLayout(buttons)
        self._edge_controls_changed(False)
        self._refresh_count()

    def _refresh_count(self):
        self.count.setText(
            f"Selected die for Light Training: {len(self.canvas.selected)}"
        )
        self.undo_button.setEnabled(bool(self.canvas.undo_stack))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))

    def _edge_controls_changed(self, enabled):
        self.edge_units.setEnabled(enabled)
        self.edge.setEnabled(enabled)
        self.apply_edge_button.setEnabled(enabled)

    def _edge_percent(self):
        if self.edge_units.currentText() == "As % of radius":
            return min(50.0, self.edge.value())
        return min(50.0, self.edge.value() / 150000.0 * 100.0)

    def _apply_edge_exclusion(self):
        self.canvas.edge_exclusion_percent = self._edge_percent()
        self.canvas.update()

    def _finish(self):
        if not self.canvas.selected:
            self.instructions.setText("Select at least one training die.")
            return
        self.result_dies = [list(item) for item in sorted(self.canvas.selected)]
        self.accept()


class LightDieCanvas(QWidget):
    GRID = 21

    def __init__(self, selected, parent=None):
        super().__init__(parent)
        self.selected = {tuple(item) for item in selected}
        self.mode = "Toggle"
        self.reference_die = (0, 0)
        self.edge_exclusion_percent = 0.0
        self.undo_stack = []
        self.redo_stack = []
        self.on_change = lambda: None
        self.setMinimumSize(480, 480)

    def _snapshot(self):
        return (set(self.selected), self.reference_die)

    def _record_change(self):
        self.undo_stack.append(self._snapshot())
        self.redo_stack.clear()

    def _restore(self, snapshot):
        self.selected = set(snapshot[0])
        self.reference_die = snapshot[1]
        self.update()
        self.on_change()

    def _geometry(self):
        side = min(self.width(), self.height()) - 24
        return (self.width() - side) / 2, (self.height() - side) / 2, side, side / self.GRID

    def _valid(self, col, row):
        center = (self.GRID - 1) / 2
        return hypot(col - center, row - center) <= center - 0.3

    def _die(self, col, row):
        center = self.GRID // 2
        return col - center, row - center

    def _apply(self, die):
        if self.mode == "Toggle":
            self.selected.remove(die) if die in self.selected else self.selected.add(die)
        elif self.mode == "Add":
            self.selected.add(die)
        elif self.mode == "Remove":
            self.selected.discard(die)
        else:
            self.reference_die = die
            self.selected.add(die)

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        x0, y0, side, cell = self._geometry()
        col = int((pos.x() - x0) / cell)
        row = int((pos.y() - y0) / cell)
        if 0 <= col < self.GRID and 0 <= row < self.GRID and self._valid(col, row):
            self._record_change()
            self._apply(self._die(col, row))
            self.update()
            self.on_change()

    def apply_all(self):
        self._record_change()
        for row in range(self.GRID):
            for col in range(self.GRID):
                if self._valid(col, row):
                    self._apply(self._die(col, row))
        self.update()
        self.on_change()

    def apply_edge(self, exclusion_percent, outside):
        self._record_change()
        center = (self.GRID - 1) / 2
        boundary = 1.0 - exclusion_percent / 100.0
        for row in range(self.GRID):
            for col in range(self.GRID):
                if not self._valid(col, row):
                    continue
                is_outside = hypot(col - center, row - center) / center >= boundary
                if is_outside == outside:
                    self._apply(self._die(col, row))
        self.update()
        self.on_change()

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self._snapshot())
        self._restore(self.undo_stack.pop())

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self._snapshot())
        self._restore(self.redo_stack.pop())

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#7b7b7b"))
            x0, y0, side, cell = self._geometry()
            painter.setBrush(QColor("#f8f8f6"))
            painter.setPen(QPen(QColor("#4f4f4f"), 1))
            painter.drawEllipse(int(x0), int(y0), int(side), int(side))
            for row in range(self.GRID):
                for col in range(self.GRID):
                    if not self._valid(col, row):
                        continue
                    die = self._die(col, row)
                    if die == self.reference_die:
                        color = QColor("#20d8de")
                    elif die in self.selected:
                        color = QColor("#d849e5")
                    else:
                        color = QColor("#eeeeee")
                    painter.setBrush(color)
                    painter.setPen(QPen(QColor("#b0b0b0"), 1))
                    painter.drawRect(
                        int(x0 + col * cell),
                        int(y0 + row * cell),
                        max(1, int(cell - 1)),
                        max(1, int(cell - 1)),
                    )
            if self.edge_exclusion_percent > 0:
                inset = side * self.edge_exclusion_percent / 100.0
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#252525"), 1, Qt.DashLine))
                painter.drawEllipse(
                    int(x0 + inset),
                    int(y0 + inset),
                    max(1, int(side - 2 * inset)),
                    max(1, int(side - 2 * inset)),
                )
        finally:
            painter.end()

from __future__ import annotations

from copy import deepcopy
from typing import Optional

from ...machine_profile import DEFAULT_SCAN_LINE, SCAN_LINES, scan_line
from ..optics import PIXEL_SIZES
from ..klarf_output import ORIENTATIONS, orientation_degrees
from ..image_display.dialog import AdvancedOpticsDialog, ImageDisplayWindow, SIMULATED_ALIGNMENT_IMAGES
from ...display_colors import display_colors
from ...qt_compat import (
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenuBar,
    QMessageBox,
    QPainter,
    QPen,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSize,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTimer,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...widgets import ClassicButton, wafer_disk_with_notch


EXISTING_ALIGNMENT_SITES_PROMPT = (
    "You already have valid Alignment Sites. Reselection of Alignment sites requires\n"
    "that you select your Old Die Origin, or your old High Mag Alignment Site (if available).\n\n"
    "Accurate reselection of this point is very important for ensuring that\n"
    "your wafer map and test data to be reused correctly!\n\n"
    "Do you want to proceed?"
)

ALIGNMENT_SITE_PATTERNS = (
    "Random geometry corner",
    "Array corner",
    "Bow-tie (DSW)",
    "Repeating geometry",
)


def alignment_site_verdict(pattern: str, mode: str = "DF") -> tuple[bool, str]:
    """Darkfield site rules for the Puma 9980. Brightfield may use a bow-tie."""
    kind = str(pattern or "").strip().lower()
    darkfield = str(mode or "DF").upper() != "BF"
    if "bow" in kind:
        if darkfield:
            return (
                False,
                "The bow-tie pattern on DSW is not a good alignment site on a Darkfield tool. Do not select this site.",
            )
        return True, "The bow-tie pattern can be used on a Brightfield tool."
    if "array" in kind:
        return (
            False,
            "Corners of array geometry are not recommended. The repeating signal is a poor alignment target.",
        )
    if "repeat" in kind:
        return False, "Do not select a site close to repeating geometry."
    if "random" in kind:
        if darkfield:
            return True, "Random geometry corners are recommended alignment targets on Darkfield."
        return True, "A random geometry corner is a valid Brightfield alignment target."
    return True, "Select a unique site with enough pattern in the optics state used for alignment."


ALIGNMENT_QUALITY_ROWS = ("correlation", "uniqueness", "sharpness", "feature")
ALIGNMENT_QUALITY_COLUMNS = ("align", "x_reg", "y_reg")
DEFAULT_ALIGNMENT_QUALITY_TARGETS = {
    "correlation": {"align": 71.0, "x_reg": None, "y_reg": None},
    "uniqueness": {"align": 61.0, "x_reg": 10.0, "y_reg": 10.0},
    "sharpness": {"align": 81.0, "x_reg": 30.0, "y_reg": 30.0},
    "feature": {"align": 18386415.0, "x_reg": 16757116.0, "y_reg": 16447263.0},
}


def evaluate_alignment_quality(scores: dict, targets: dict) -> dict:
    """Compare every applicable alignment score with its configured target."""
    checks = {}
    passed = 0
    applicable = 0
    for metric in ALIGNMENT_QUALITY_ROWS:
        checks[metric] = {}
        for axis in ALIGNMENT_QUALITY_COLUMNS:
            target = (targets.get(metric) or {}).get(axis)
            actual = (scores.get(metric) or {}).get(axis)
            if target is None:
                checks[metric][axis] = None
                continue
            applicable += 1
            meets_target = actual is not None and float(actual) >= float(target)
            checks[metric][axis] = meets_target
            passed += int(meets_target)
    return {
        "checks": checks,
        "passed": passed,
        "applicable": applicable,
        "qualified": applicable > 0 and passed == applicable,
    }


def simulated_alignment_candidate_scores(
    candidate_number: int,
    targets: dict,
    *,
    use_pattern_matching: bool = True,
    high_precision_alignment: bool = False,
) -> dict:
    """Create deterministic image-quality measurements for the hardware simulator."""
    candidate_number = max(1, int(candidate_number))
    base_factor = 0.91 + 0.045 * candidate_number
    offsets = {
        "correlation": {"align": 0.020 if use_pattern_matching else -0.035},
        "uniqueness": {
            "align": 0.015 if use_pattern_matching else -0.025,
            "x_reg": 0.015,
            "y_reg": 0.005,
        },
        "sharpness": {"align": 0.010, "x_reg": 0.000, "y_reg": 0.010},
        "feature": {"align": 0.015, "x_reg": 0.005, "y_reg": 0.010},
    }
    if high_precision_alignment:
        for metric in ("uniqueness", "sharpness", "feature"):
            offsets[metric]["x_reg"] = offsets[metric].get("x_reg", 0.0) + 0.020
            offsets[metric]["y_reg"] = offsets[metric].get("y_reg", 0.0) + 0.020

    scores = {}
    for metric in ALIGNMENT_QUALITY_ROWS:
        scores[metric] = {}
        for axis in ALIGNMENT_QUALITY_COLUMNS:
            target = (targets.get(metric) or {}).get(axis)
            if target is None:
                scores[metric][axis] = None
                continue
            factor = base_factor + (offsets.get(metric) or {}).get(axis, 0.0)
            value = float(target) * factor
            scores[metric][axis] = round(value) if metric == "feature" else round(value, 2)
    return scores


class AlignmentMenuDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, alignment_state: Optional[dict] = None):
        super().__init__(parent)
        self.alignment_state = dict(alignment_state or {})
        self.is_derivative = bool(self.alignment_state.pop("_derivative", False))
        self.test_optics_defined = bool(self.alignment_state.pop("_test_optics_defined", False))
        self.manual_alignment_enabled = bool(self.alignment_state.pop("_manual_alignment_enabled", False))
        self._start_manual_alignment = bool(self.alignment_state.pop("_start_manual_alignment", False))
        self._production_manual_recovery = self._start_manual_alignment
        self.alignment_failed = bool(self.alignment_state.pop("_alignment_failed", False))
        self.registration_failed = bool(self.alignment_state.pop("_registration_failed", False))
        self.temporary_alignment_enabled = bool(
            self.alignment_state.pop("_temporary_alignment_enabled", False)
        )
        self.orientation = str(orientation_degrees(self.alignment_state.pop("_orientation", "180")))
        self.orientation_states = self.alignment_state.pop("_orientation_states", {})
        self.orientation_states[self.orientation] = self.alignment_state
        self.switch_orientation = None
        self.alignment_result = None
        self.setWindowTitle("Alignment")
        self.resize(1480, 760)
        self.setStyleSheet(
            """
            QDialog {
                background: #eeece6;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QLabel#alignmentTitle {
                color: #111111;
                font-size: 18px;
                font-weight: 700;
            }
            QLabel#alignmentSectionTitle {
                color: #222222;
                font-size: 11px;
                font-weight: 700;
            }
            QLabel#alignmentStatus {
                color: #3f4a4f;
                font-size: 10px;
            }
            QFrame#alignmentSummary {
                background: #e2dfd7;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #88847c;
                border-bottom: 1px solid #88847c;
            }
            QLabel[summaryLabel="true"] {
                color: #55514a;
                font-size: 9px;
            }
            QLabel[summaryValue="true"] {
                color: #111111;
                font-size: 11px;
                font-weight: 700;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.image_display_button = ClassicButton("Image\nDisplay")
        self.image_display_button.clicked.connect(self._open_image_display)
        self.set_optics_button = ClassicButton("Set Optics\nand Retrain")
        self.set_optics_button.clicked.connect(self._set_optics_and_retrain)
        self.qualify_button = ClassicButton("Qualify with\nTest Optics")
        self.qualify_button.clicked.connect(self._open_qualify_with_test_optics)
        self.manual_button = ClassicButton("Manual\nAlignment")
        self.manual_button.clicked.connect(self._open_manual_alignment)
        self.image_display_button.hide()

        self.workspace_splitter = QSplitter(Qt.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(False)
        self.workspace_splitter.setHandleWidth(5)

        active_state = self.alignment_result or self.alignment_state
        self.image_display = ImageDisplayWindow(
            self,
            embedded=True,
            alignment_mode=str(active_state.get("mode", "DF")),
        )
        self.bind_image_display(self.image_display)
        self.image_display.hide()
        self.action_rail = self._alignment_button_rail()
        self.die_corner_page = AutoSiteSelectionDialog(self, embedded=True)
        self.die_corner_page.right_panel.layout().insertWidget(0, self._orientation_group())
        self.die_corner_page.completion_callback = self._apply_die_corner_result
        self.die_corner_page.stage_moved = self._sync_die_corner_stage
        self.image_display.stage_position_changed = self._mirror_image_display_stage
        self.die_corner_page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.workspace_splitter.addWidget(self.action_rail)
        self.workspace_splitter.addWidget(self.die_corner_page)
        self.workspace_splitter.setStretchFactor(0, 0)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes([148, 1330])
        layout.addWidget(self.workspace_splitter, 1)
        self._refresh_action_states()

    def _orientation_group(self):
        group = QGroupBox("Orientation")
        layout = QGridLayout(group)
        layout.addWidget(QLabel("Edit/Define Orientation:"), 0, 0, 1, 2)
        self.orientation_combo = QComboBox()
        self.orientation_combo.addItems(ORIENTATIONS)
        self.orientation_combo.setCurrentIndex(int(self.orientation) // 90)
        self.orientation_combo.currentIndexChanged.connect(self._change_orientation)
        layout.addWidget(self.orientation_combo, 0, 2, 1, 2)
        self.orientation_status = {}
        for index, label in enumerate(ORIENTATIONS):
            name = label.split()[0]
            row, column = 1 + index // 2, 2 * (index % 2)
            layout.addWidget(QLabel(name + ":"), row, column)
            value = QLabel()
            value.setFrameStyle(QFrame.Panel | QFrame.Sunken)
            value.setAlignment(Qt.AlignCenter)
            layout.addWidget(value, row, column + 1)
            self.orientation_status[name] = value
        return group

    def _change_orientation(self, index):
        target = str(index * 90)
        if target == self.orientation:
            return
        answer = QMessageBox.question(
            self, "Change Orientation for New Alignment",
            "Press OK to rotate the wafer and automatically align it\n"
            "if the alignment sites are defined.  Press Cancel to set\n"
            "the orientation back to before.",
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok,
        )
        state = None
        if answer == QMessageBox.Ok:
            if self.switch_orientation:
                state = self.switch_orientation(target)
            else:
                state = deepcopy(self.orientation_states.get(target, {}))
                state["aligned"] = bool(state.get("sites_defined"))
        if state is None:
            self.orientation_combo.blockSignals(True)
            self.orientation_combo.setCurrentIndex(int(self.orientation) // 90)
            self.orientation_combo.blockSignals(False)
            return
        self.orientation = target
        self.alignment_state = state
        self.alignment_result = None
        self._alignment_parameters = None
        self.die_corner_page.reset_steps()
        self._refresh_action_states()
        self._set_alignment_status("Wafer aligned" if state.get("aligned") else "Define alignment sites")

    def _alignment_menu(self) -> QMenuBar:
        menu = QMenuBar(self)
        view_menu = menu.addMenu("View")
        view_menu.addAction("Image Display", self._show_image_display_window)
        return menu

    def show_stored_alignment_image(self, x_value, y_value, image_name: str):
        window = self._show_image_display_window()
        if window is None:
            return None
        if image_name:
            if window.current_image.findText(image_name) < 0:
                window.current_image.addItem(image_name)
            window.current_image.setCurrentText(image_name)
        window.apply_stage(x_value, y_value)
        window.raise_()
        return window

    def _show_image_display_window(self):
        existing = getattr(self, "image_display_window", None)
        if existing is not None:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    self._set_alignment_status("Image Display window opened")
                    return existing
            except RuntimeError:
                existing = None
        source = self.image_display
        owner = self.window() if self.window() is not None else self
        window = ImageDisplayWindow(owner, alignment_mode=source.alignment_mode)
        window.setSizeGripEnabled(True)
        window.set_alignment_mode(source.alignment_mode)
        window.apply_stage(source.x_edit.text(), source.y_edit.text())
        window.apply_optics_snapshot(source.optics_snapshot())
        window.machine_optics = deepcopy(source.machine_optics)
        self.bind_image_display(window)
        window.stage_position_changed = self._mirror_image_display_stage
        window._acquire_image()
        window.show()
        self.image_display_window = window
        self._set_alignment_status("Image Display window opened")
        return window

    def bind_image_display(self, display):
        display.alignment_optics_consumer = self.apply_alignment_optics_override
        display.machine_optics_changed = self.sync_image_display_machine_optics

    def apply_alignment_optics_override(self, snapshot):
        state = dict(self.alignment_result or self.alignment_state)
        state["alignment_optics"] = deepcopy(snapshot)
        if scan_line(snapshot.get("pixel_size")) in SCAN_LINES:
            state["pixel_size"] = scan_line(snapshot["pixel_size"])
        state["optics_source"] = "Current inspection optics"
        self.alignment_result = state

    def sync_image_display_machine_optics(self, origin, snapshot):
        for display in (
            getattr(self, "image_display", None),
            getattr(self, "image_display_window", None),
        ):
            if display is None or display is origin:
                continue
            display.apply_machine_optics(snapshot)

    def _camera_windows(self):
        found = []
        candidates = [getattr(self, "image_display_window", None)]
        host = self.window()
        if host is not None:
            candidates.append(getattr(host, "image_display_window", None))
        for window in candidates:
            if window is None or window in found or window is getattr(self, "image_display", None):
                continue
            found.append(window)
        return found

    def _sync_die_corner_stage(self, x_value: float, y_value: float):
        self._mirror_image_display_stage(x_value, y_value)

    def _mirror_image_display_stage(self, x_value: float, y_value: float):
        if getattr(self, "_syncing_stage", False):
            return
        self._syncing_stage = True
        try:
            if hasattr(self, "image_display"):
                self.image_display.apply_stage(x_value, y_value)
            for window in self._camera_windows():
                try:
                    window.apply_stage(x_value, y_value)
                except RuntimeError:
                    if getattr(self, "image_display_window", None) is window:
                        self.image_display_window = None
            page = getattr(self, "die_corner_page", None)
            if page is not None:
                page.wafer_view.set_stage(x_value, y_value, notify=False)
            sites = getattr(self, "select_sites_dialog", None)
            if sites is not None:
                try:
                    current_x, current_y = sites.wafer_view.stage_position
                    if abs(current_x - float(x_value)) > 0.0001 or abs(current_y - float(y_value)) > 0.0001:
                        sites._set_stage_position(x_value, y_value, sync_image_display=True, publish=False)
                except RuntimeError:
                    self.select_sites_dialog = None
        finally:
            self._syncing_stage = False

    def _has_alignment_sites(self) -> bool:
        return bool(
            self.alignment_state.get("sites_defined")
            or (self.alignment_result and self.alignment_result.get("sites_defined"))
        )

    def _refresh_action_states(self):
        has_sites = self._has_alignment_sites()
        self.orientation_states[self.orientation] = self.alignment_result or self.alignment_state
        for index, value in enumerate(self.orientation_status.values()):
            defined = self.orientation_states.get(str(index * 90), {}).get("sites_defined")
            value.setText("Valid" if defined else "Undefined")
        self.die_corner_page.wafer_view.orientation = int(self.orientation)
        self.die_corner_page.wafer_view.update()
        self.align_wafer_button.setEnabled(True)
        self.set_optics_button.setEnabled(True)
        self.qualify_button.setEnabled(True)
        self.manual_button.setEnabled(True)
        state = self.alignment_result or self.alignment_state
        if hasattr(self, "image_display"):
            self.image_display.set_alignment_mode(str(state.get("mode", "DF")))
        if hasattr(self, "summary_values"):
            self.summary_values["sites"].setText("Defined" if has_sites else "Not Defined")
            self.summary_values["mode"].setText(str(state.get("mode", "-")))
            self.summary_values["method"].setText(str(state.get("method", "-")))
            self.summary_values["aligned"].setText(
                "Aligned" if state.get("aligned") else "Not Aligned"
            )

    def _set_alignment_status(self, status: str):
        self.setWindowTitle(f"Alignment - {status}")
        if hasattr(self, "status_label"):
            self.status_label.setText(status)

    def _open_auto_site_selection(self):
        if self._has_alignment_sites():
            proceed = QMessageBox.question(
                self,
                "Select Alignment Sites",
                EXISTING_ALIGNMENT_SITES_PROMPT,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if proceed != QMessageBox.Yes:
                self._set_alignment_status("Auto Site Selection cancelled")
                return

        parameters = AutoSiteAlignmentParametersDialog(
            self,
            test_optics_defined=self.test_optics_defined,
        )
        parameter_result = parameters.exec() if hasattr(parameters, "exec") else parameters.exec_()
        if parameter_result != QDialog.Accepted:
            self._set_alignment_status("Auto Site Selection parameters cancelled")
            return

        self._alignment_parameters = parameters
        page = self.die_corner_page
        page.keep_old_wafer_center = parameters.keep_old_wafer_center
        page.reset_steps()
        page.wafer_view.setFocus()
        self._set_alignment_status("Select the die corner on the main page")

    def _apply_die_corner_result(self, dialog):
        parameters = getattr(self, "_alignment_parameters", None)
        if parameters is None:
            pixel_size = DEFAULT_SCAN_LINE
            channel = "3 (Center)"
            use_primary = False
            production_test = ""
            keep_center = True
        else:
            pixel_size = parameters.pixel_size.currentText()
            channel = parameters.channel.currentText()
            use_primary = bool(parameters.use_primary_production_test)
            production_test = parameters.production_test.currentText() if use_primary else ""
            keep_center = bool(parameters.keep_old_wafer_center)
        qualified = bool(dialog.quality_result.get("qualified"))
        sites = [list(point) for point in getattr(dialog, "selected_sites", [])]
        if len(sites) < 2:
            sites = [[-1800.0, 1200.0], [-800.0, 1200.0]]
        self.alignment_result = dict(self.alignment_state)
        self.alignment_result.update({
            "sites_defined": True,
            "mode": "DF",
            "method": "Automatic",
            "aligned": True,
            "qualified": qualified,
            "status": "Qualified" if qualified else "Nonoptimal",
            "site_coordinates": sites,
            "site_images": ["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)"],
            "high_precision": dialog.high_precision_alignment,
            "quality": dialog.quality_result,
            "scores": {self.orientation: dialog.overview_scores("DF")},
            "pixel_size": pixel_size,
            "alignment_channel": channel,
            "optics_to_use": "Primary Production Test" if use_primary else "User defined",
            "primary_production_test": production_test,
            "keep_old_wafer_center": keep_center,
        })
        self._refresh_action_states()
        self._set_alignment_status("Alignment menu")

    def _alignment_button_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("alignmentButtonRail")
        rail.setFixedWidth(148)
        rail.setStyleSheet(
            """
            QFrame#alignmentButtonRail {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(8, 14, 6, 12)
        layout.setSpacing(8)
        self.auto_site_button = ClassicButton("Auto Site\nSelection")
        self.auto_site_button.clicked.connect(self._open_auto_site_selection)
        self.select_sites_button = ClassicButton("Select Sites")
        self.select_sites_button.clicked.connect(self._open_select_sites)
        self.align_wafer_button = ClassicButton("Align Wafer")
        self.align_wafer_button.clicked.connect(self._align_wafer)
        for button in (
            self.auto_site_button,
            self.select_sites_button,
            self.align_wafer_button,
            self.set_optics_button,
            self.qualify_button,
            self.manual_button,
        ):
            button.setFixedHeight(40)
            button.show()
            layout.addWidget(button)
        layout.addStretch(1)
        self.end_button = ClassicButton("End")
        self.end_button.setFixedHeight(40)
        self.end_button.clicked.connect(lambda: self.accept() if self.alignment_result else self.reject())
        layout.addWidget(self.end_button)
        return rail

    def _open_image_display(self):
        self._show_image_display_window()

    def _open_select_sites(self):
        if self._has_alignment_sites():
            proceed = QMessageBox.question(
                self,
                "Select Alignment Sites",
                EXISTING_ALIGNMENT_SITES_PROMPT,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if proceed != QMessageBox.Yes:
                self._set_alignment_status("Select Sites cancelled")
                return

        if self.is_derivative:
            self._open_derivative_site_selection()
            return

        dialog = AlignmentImagingModeDialog(
            self,
            test_optics_defined=self.test_optics_defined,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            stored_sites = self.alignment_state.get("site_coordinates")
            if self._has_alignment_sites() and not stored_sites:
                stored_sites = [[-1800.0, 1200.0], [-800.0, 1200.0]]
            sites = SelectAlignmentSitesDialog(
                dialog.selected_mode,
                self,
                existing_sites=stored_sites,
                existing_images=self.alignment_state.get("site_images"),
                bf_dual_magnification=dialog.bf_dual_magnification,
            )
            site_result = sites.exec() if hasattr(sites, "exec") else sites.exec_()
            if site_result == QDialog.Accepted:
                self.alignment_result = {
                    "sites_defined": True,
                    "aligned": True,
                    "mode": dialog.selected_mode,
                    "method": "Interactive",
                    "site_coordinates": [list(point) for point in sites.marked_sites],
                    "site_images": list(sites.site_images),
                    "alignment_site_images": [
                        dict(record) for record in sites.saved_site_images if record
                    ],
                    "high_precision": sites.high_precision_alignment,
                    "bf_dual_magnification": sites.bf_dual_magnification,
                    "pixel_size": dialog.df_pixel_size,
                    "alignment_channel": dialog.df_channel,
                    "optics_to_use": "User defined" if dialog.df_user_defined else "Primary Production Test",
                    "bf_low_pixel_size": dialog.bf_low_pixel_size,
                    "bf_high_pixel_size": dialog.bf_high_pixel_size,
                    "bf_low_focus": dialog.bf_low_focus,
                    "bf_high_focus": dialog.bf_high_focus,
                    "bf_low_aperture": dialog.bf_low_aperture,
                    "bf_high_aperture": dialog.bf_high_aperture,
                }
                self._set_alignment_status(f"Sites aligned ({dialog.selected_mode})")
                self._refresh_action_states()
                self.accept()
            else:
                self._set_alignment_status(f"Select Sites ready ({dialog.selected_mode})")

    def _stored_stage_point(self, *keys: str, fallback: tuple[float, float]) -> tuple[float, float]:
        for key in keys:
            point = self.alignment_state.get(key)
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                return float(point[0]), float(point[1])
        return fallback

    def _open_derivative_site_selection(self):
        parameters = AlignmentParametersDialog(
            "DF",
            self,
            test_optics_defined=self.test_optics_defined,
            reselection=True,
        )
        result = parameters.exec() if hasattr(parameters, "exec") else parameters.exec_()
        if result != QDialog.Accepted:
            self._set_alignment_status("Alignment parameters cancelled")
            return
        stored_sites = self.alignment_state.get("site_coordinates")
        if self._has_alignment_sites() and not stored_sites:
            stored_sites = [[-1800.0, 1200.0], [-800.0, 1200.0]]
        first_site = (-1800.0, 1200.0)
        if stored_sites:
            first_site = (float(stored_sites[0][0]), float(stored_sites[0][1]))
        old_origin = self._stored_stage_point(
            "die_origin",
            "old_die_origin",
            fallback=(first_site[0] - 600.0, first_site[1] - 400.0),
        )
        old_corner = self._stored_stage_point(
            "die_corner",
            "old_die_corner",
            fallback=first_site,
        )
        sites = SelectAlignmentSitesDialog(
            "DF",
            self,
            existing_sites=stored_sites,
            existing_images=self.alignment_state.get("site_images"),
            derivative_reselection=True,
            old_die_origin=old_origin,
            old_die_corner=old_corner,
        )
        site_result = sites.exec() if hasattr(sites, "exec") else sites.exec_()
        if site_result != QDialog.Accepted or not sites.derivative_origin_reselected:
            self._set_alignment_status("Derivative origin reselection cancelled")
            return
        origin = sites.reselected_origin or old_origin
        self.alignment_result = {
            "sites_defined": True,
            "mode": "DF",
            "method": "Interactive",
            "site_coordinates": [list(point) for point in sites.marked_sites],
            "site_images": list(sites.site_images),
            "alignment_site_images": [
                dict(record) for record in sites.saved_site_images if record
            ],
            "high_precision": sites.high_precision_alignment,
            "bf_dual_magnification": False,
            "pixel_size": parameters.pixel_size.currentText(),
            "alignment_channel": parameters.channel.currentText(),
            "optics_to_use": (
                "Primary Production Test"
                if parameters.production_optics.isChecked()
                else "User defined"
            ),
            "primary_production_test": (
                parameters.production_test.currentText()
                if parameters.production_optics.isChecked()
                else ""
            ),
            "relearn": parameters.relearn.isChecked(),
            "derivative_origin_reselection_required": True,
            "derivative_origin_reselected": True,
            "derivative_reference": sites.derivative_reference,
            "apply_site_offset": sites.apply_site_offset,
            "die_origin": [origin[0], origin[1]],
        }
        self._set_alignment_status("Derivative die origin reselected")
        self._refresh_action_states()
        self.accept()

    def _open_qualify_with_test_optics(self):
        if not self._has_alignment_sites() or not self.test_optics_defined:
            QMessageBox.warning(
                self,
                "Qualify with Test Optics",
                "Define alignment sites and at least one Test Optics setup before qualification.",
            )
            return
        dialog = QualifyWithTestOpticsDialog(self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            self._set_alignment_status("Qualify with Test Optics cancelled")
            return
        keep_new_data = QMessageBox.question(
            self,
            "Qualify with Test Optics",
            "Alignment qualification is complete.\n\n"
            "Do you want to keep the new alignment data?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        suffix = "with Re-learn" if dialog.relearn_enabled else "without Re-learn"
        optics_source = (
            f"Primary Production Test {dialog.selected_production_test}"
            if dialog.use_primary_production_test
            else "User defined optics"
        )
        if keep_new_data != QMessageBox.Yes:
            self._set_alignment_status(
                f"Qualified using {optics_source} {suffix}, new data discarded"
            )
            return
        self.alignment_result = dict(self.alignment_result or self.alignment_state)
        self.alignment_result.update({
            "sites_defined": True,
            "qualified": True,
            "status": "Qualified",
            "method": "Qualify with Test Optics",
            "relearn": bool(dialog.relearn_enabled),
            "pixel_size": dialog.selected_pixel_size,
            "alignment_channel": dialog.selected_channel,
            "optics_to_use": (
                "Primary Production Test"
                if dialog.use_primary_production_test
                else "User defined"
            ),
            "primary_production_test": (
                dialog.selected_production_test
                if dialog.use_primary_production_test
                else ""
            ),
        })
        self._refresh_action_states()
        self._set_alignment_status(
            f"Qualified using {optics_source} {suffix}, new data retained"
        )
        self.accept()

    def _align_wafer(self):
        if not self.alignment_state.get("sites_defined") and not self.alignment_result:
            QMessageBox.warning(
                self,
                "Align Wafer",
                "No stored alignment sites are available. Select alignment sites first.",
            )
            return
        run = AlignmentRunDialog(self)
        result = run.exec() if hasattr(run, "exec") else run.exec_()
        if result != QDialog.Accepted:
            return
        if not run.simulate_registration_failure.isChecked():
            self.alignment_result = dict(self.alignment_result or self.alignment_state)
            self.alignment_result.update({"aligned": True, "last_result": "Alignment successful"})
            QMessageBox.information(self, "Align Wafer", "Wafer alignment completed successfully.")
            self._set_alignment_status("Wafer aligned")
            self._refresh_action_states()
            self.accept()
            return

        error = (
            "Registration part of the alignment process failed. "
            "The acquired die corner image did not match the die corner image stored in the recipe."
        )
        if self.manual_alignment_enabled and self.temporary_alignment_enabled:
            self._offer_temporary_alignment(error)
            return
        if self.manual_alignment_enabled:
            manual = QMessageBox.question(
                self,
                "Registration Failed",
                "Registration part of the alignment process failed.\n"
                "Do you want to ignore it by manually selecting the die corner?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if manual == QMessageBox.Yes:
                self._complete_manual_die_origin()
                return
        QMessageBox.warning(self, "Alignment Failed", error)
        self._set_alignment_status("Registration failed")
        self._refresh_action_states()

    def _offer_temporary_alignment(self, error):
        """Figure 3-94, then Alignment Parameters, then back to this Alignment screen."""
        from ..run_control.dialogs import AlignmentFailedDialog

        prompt = AlignmentFailedDialog(self, temporary=True)
        prompt_result = prompt.exec() if hasattr(prompt, "exec") else prompt.exec_()
        if prompt_result != QDialog.Accepted or prompt.choice != "yes":
            QMessageBox.warning(self, "Alignment Failed", error)
            self._set_alignment_status("Registration failed")
            self._refresh_action_states()
            return
        parameters = AutoSiteAlignmentParametersDialog(
            self,
            test_optics_defined=self.test_optics_defined,
        )
        parameters_result = parameters.exec() if hasattr(parameters, "exec") else parameters.exec_()
        if parameters_result != QDialog.Accepted:
            self._set_alignment_status("Temporary alignment cancelled")
            self._refresh_action_states()
            return
        use_primary = bool(parameters.production_optics.isChecked())
        self.temporary_parameters = {
            "pixel_size": parameters.pixel_size.currentText(),
            "channel": parameters.channel.currentText(),
            "optics_to_use": "Primary Production Test" if use_primary else "User defined",
            "primary_production_test": parameters.production_test.currentText() if use_primary else "",
            "keep_old_wafer_center": bool(parameters.keep_center.isChecked()),
            "inspection": str(self.alignment_state.get("inspection") or ""),
        }
        self._remember_temporary_alignment(None)
        self.alignment_result = dict(self.alignment_result or self.alignment_state)
        self.alignment_result.update({
            "temporary_alignment": True,
            "alignment_image_saved": True,
            "pixel_size": self.temporary_parameters["pixel_size"],
            "alignment_channel": self.temporary_parameters["channel"],
            "optics_to_use": self.temporary_parameters["optics_to_use"],
            "keep_old_wafer_center": self.temporary_parameters["keep_old_wafer_center"],
        })
        self._set_alignment_status(
            "Temporary alignment parameters selected. Adjust alignment sites on the Alignment screen."
        )
        self._refresh_action_states()

    def _complete_manual_die_origin(self):
        corner = LowMagDieCornerImageDialog("Select Die Origin", self)
        corner.setWindowTitle("Manual Wafer Registration - Select Die Origin")
        corner_result = corner.exec() if hasattr(corner, "exec") else corner.exec_()
        if corner_result == QDialog.Accepted:
            origin = corner.marked_position
            if origin is None and getattr(corner, "image_view", None) is not None:
                origin = tuple(corner.image_view.crosshair_position)
            self.alignment_result = dict(self.alignment_result or self.alignment_state)
            update = {
                "aligned": True,
                "manual_registration": True,
                "last_result": "Registration completed by manual die-origin selection",
            }
            status = "Manual registration complete"
            if self._remember_temporary_alignment(origin):
                update["temporary_alignment"] = True
                update["alignment_image_saved"] = True
                if origin is not None:
                    update["temporary_die_origin"] = [float(origin[0]), float(origin[1])]
                status = (
                    "Manual registration complete. "
                    "Die origin stored for the remaining wafers in the lot."
                )
            self.alignment_result.update(update)
            self._set_alignment_status(status)
            self._refresh_action_states()
            self.accept()
            return
        QMessageBox.warning(
            self,
            "Alignment Failed",
            "Registration part of the alignment process failed. "
            "The acquired die corner image did not match the die corner image stored in the recipe.",
        )
        self._set_alignment_status("Registration failed")
        self._refresh_action_states()

    def _remember_temporary_alignment(self, origin, sites=None):
        """Save runtime alignment parameters when the multi-wafer tag is 1.

        The recipe's stored die-corner image is left unchanged.
        """
        if not self.temporary_alignment_enabled:
            return False
        from ..run_control.models import remember_temporary_alignment

        payload = {
            "source": "manual_alignment" if sites is not None else "manual_registration",
            "alignment_image_saved": True,
            "die_origin": (
                [float(origin[0]), float(origin[1])] if origin is not None else None
            ),
        }
        if sites is not None:
            payload["sites"] = [list(point) for point in sites]
        parameters = getattr(self, "temporary_parameters", None)
        if isinstance(parameters, dict):
            payload.update(parameters)
            payload["source"] = "temporary_manual_alignment"
        remember_temporary_alignment(payload)
        return True

    def _set_optics_and_retrain(self):
        if not self._has_alignment_sites():
            QMessageBox.warning(
                self,
                "Set Optics and Retrain",
                "Define alignment sites before changing and retraining alignment optics.",
            )
            return
        state = self.alignment_result or self.alignment_state
        dialog = AlignmentParametersDialog(state.get("mode", "DF"), self)
        dialog.pixel_size.setCurrentText(scan_line(state.get("pixel_size", DEFAULT_SCAN_LINE)))
        dialog.channel.setCurrentText(state.get("alignment_channel") or "3 (Center)")
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.alignment_result = dict(state)
            pixel = dialog.pixel_size.currentText()
            self.alignment_result.update(
                optics_retrained=True, sites_defined=True, pixel_size=pixel,
                alignment_channel=dialog.channel.currentText(),
            )
            if state.get("alignment_optics"):
                self.alignment_result["alignment_optics"] = dict(state["alignment_optics"], pixel_size=pixel)
            self.image_display.set_inspection_pixel(pixel)
            self._refresh_action_states()
            self._set_alignment_status("Optics updated and retrained")

    def _open_manual_alignment(self):
        if not (self.manual_alignment_enabled and self.alignment_failed):
            QMessageBox.warning(
                self,
                "Manual Alignment",
                "Manual alignment is available only when it is enabled and wafer alignment has failed.",
            )
            return
        proceed = QMessageBox.question(
            self,
            "Manual Alignment",
            "Selected Manual Alignment sites will not be saved to the inspection file.\n"
            "Do you want to proceed?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if proceed != QMessageBox.Yes:
            if self._production_manual_recovery:
                self.reject()
            return
        available = self.alignment_state.get("sites_defined") or (
            self.alignment_result and self.alignment_result.get("sites_defined")
        )
        stored_sites = self.alignment_state.get("site_coordinates") or (
            (self.alignment_result or {}).get("site_coordinates")
        )
        if not available and not stored_sites:
            QMessageBox.warning(
                self,
                "Manual Alignment",
                "The selected recipe has no stored alignment data.",
            )
            if self._production_manual_recovery:
                self.reject()
            return
        if not stored_sites:
            stored_sites = [[-1800.0, 1200.0], [-800.0, 1200.0]]
        mode = str(self.alignment_state.get("mode") or "DF").strip().upper()
        if mode not in {"DF", "BF"}:
            mode = "DF"
        dialog = SelectAlignmentSitesDialog(
            mode,
            self,
            existing_sites=stored_sites,
            existing_images=self.alignment_state.get("site_images"),
            manual_alignment=True,
        )
        dialog.setWindowTitle("Manual Wafer Alignment")
        dialog.prepare_manual_alignment()
        dialog.alignment_order.setChecked(True)
        dialog.alignment_order.setEnabled(False)
        dialog.alignment_order.setToolTip(
            f"{mode} is the primary alignment mode stored in the recipe. "
            "Manual alignment uses this mode and its stored template."
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            if self._production_manual_recovery:
                self.reject()
            return
        sites = [list(point) for point in dialog.marked_sites]
        use_temporary_alignment = bool(
            self.registration_failed and self.temporary_alignment_enabled
        )
        self.alignment_result = dict(self.alignment_result or self.alignment_state)
        self.alignment_result.update(
            {
                "sites_defined": True,
                "aligned": True,
                "method": "Manual",
                "site_coordinates": sites,
                "site_images": list(dialog.site_images),
                "temporary_alignment": use_temporary_alignment,
            }
        )
        status = "Manual alignment complete"
        if use_temporary_alignment:
            self.alignment_result["temporary_sites"] = sites
            self.alignment_result["alignment_image_saved"] = True
            self._remember_temporary_alignment(None, sites)
            status = (
                "Manual alignment complete. "
                "Parameters stored for the remaining wafers in the lot."
            )
        self._set_alignment_status(status)
        self._refresh_action_states()
        if self._production_manual_recovery:
            self.accept()

    def showEvent(self, event):
        super().showEvent(event)
        if self._start_manual_alignment:
            self._start_manual_alignment = False
            QTimer.singleShot(0, self._open_manual_alignment)

    def _set_title_status(self, action: str):
        self._set_alignment_status(f"{action} selected")


class AlignmentRunDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Align Wafer")
        self.setFixedSize(410, 220)
        self.setStyleSheet(
            "QDialog { background: #efede2; font-family: Arial; font-size: 10px; }"
            "QPushButton { min-width: 88px; min-height: 25px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 18)
        title = QLabel("Run alignment using the stored recipe sites")
        title.setStyleSheet("font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(QLabel("The simulator can exercise the manual registration recovery path."))
        self.simulate_registration_failure = QCheckBox("Simulate registration matching failure")
        layout.addWidget(self.simulate_registration_failure)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        align = QPushButton("Align")
        align.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(align)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)


class AlignmentImagingModeDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        test_optics_defined: bool = False,
    ):
        super().__init__(parent)
        self.test_optics_defined = test_optics_defined
        self.setWindowTitle("Alignment Imaging mode")
        self.setFixedSize(560, 248)
        self.selected_mode = "DF"
        self.bf_dual_magnification = True
        self.df_pixel_size = DEFAULT_SCAN_LINE
        self.df_channel = "3 (Center)"
        self.df_user_defined = True
        self.bf_low_pixel_size = "1.000 (10X)"
        self.bf_high_pixel_size = "0.200 (50X)"
        self.bf_low_focus = 0.0
        self.bf_high_focus = 0.0
        self.bf_low_aperture = 20
        self.bf_high_aperture = 20
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #c8c4ba;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 11px;
            }
            QPushButton {
                background: #eceae2;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #6d6962;
                border-bottom: 1px solid #6d6962;
                min-height: 28px;
                min-width: 88px;
                padding: 2px 16px;
            }
            QLabel {
                color: #111111;
                background: transparent;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)
        description = QLabel(
            "Please select which optics mode you would like to define alignment sites for\n"
            "- Select <DF> if you want to use DF optics only.\n"
            "- Select <BF> if you want to use BF optics only.\n"
            "- Select <DF> complete the alignment site setup, return to this step and\n"
            "select <BF> if you want to use DF as the primary alignment method and\n"
            "BF as the backup method.\n\n"
            "Please be aware that inspection throughput may be affected if <BF> is selected."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        df = QPushButton("DF")
        df.setFixedSize(96, 32)
        df.clicked.connect(lambda: self._open_parameters("DF"))
        bf = QPushButton("BF")
        bf.setFixedSize(96, 32)
        bf.clicked.connect(lambda: self._open_parameters("BF"))
        buttons.addWidget(df)
        buttons.addSpacing(28)
        buttons.addWidget(bf)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _open_parameters(self, mode: str):
        dialog = (
            BFAlignmentParametersDialog(self)
            if mode == "BF"
            else AlignmentParametersDialog(
                mode,
                self,
                test_optics_defined=self.test_optics_defined,
            )
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.selected_mode = mode
            if mode == "BF":
                self.bf_dual_magnification = dialog.dual_mag.isChecked()
                self.bf_low_pixel_size = dialog.low_pixel.currentText()
                self.bf_high_pixel_size = dialog.high_pixel.currentText()
                self.bf_low_focus = dialog.low_focus.value()
                self.bf_high_focus = dialog.high_focus.value()
                self.bf_low_aperture = dialog.low_aperture.value()
                self.bf_high_aperture = dialog.high_aperture.value()
            else:
                self.df_pixel_size = dialog.pixel_size.currentText()
                self.df_channel = dialog.channel.currentText()
                self.df_user_defined = dialog.user_defined.isChecked()
            self.accept()


def _link_production_scan_line(page):
    """Show the saved scan line when the operator chooses production optics."""
    owner = page.parentWidget()
    while owner is not None and not hasattr(owner, "current_recipe"):
        owner = owner.parentWidget()
    tests = (getattr(owner, "current_recipe", None) or {}).get("tests") or []
    if not tests:
        return
    selector = getattr(page, "production_test", None)

    def refresh():
        index = selector.currentIndex() if selector is not None else 0
        if page.production_optics.isChecked() and 0 <= index < len(tests):
            optics = tests[index].get("inspection_optics") or {}
            line = scan_line(optics.get("pixel_size", DEFAULT_SCAN_LINE))
            if line in SCAN_LINES:
                page.pixel_size.setCurrentText(line)

    page.production_optics.toggled.connect(refresh)
    if selector is not None:
        selector.currentIndexChanged.connect(refresh)
    refresh()


def _edit_alignment_scan_line(page):
    state = deepcopy(getattr(page, "advanced_optics_state", None) or {})
    state.setdefault("current", {})["pixel_size"] = page.pixel_size.currentText()
    dialog = AdvancedOpticsDialog(page, state=state)
    result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
    if result == QDialog.Accepted and dialog.result_settings:
        page.advanced_optics_state = deepcopy(dialog.result_settings)
        page.user_defined.setChecked(True)
        page.pixel_size.setCurrentText(dialog.result_settings["current"]["pixel_size"])


class AlignmentParametersDialog(QDialog):
    def __init__(
        self,
        mode: str = "DF",
        parent: Optional[QWidget] = None,
        test_optics_defined: bool = False,
        reselection: bool = False,
    ):
        super().__init__(parent)
        self.mode = mode
        self.test_optics_defined = test_optics_defined
        self.reselection = bool(reselection)
        self.setWindowTitle("Alignment Parameters")
        self.setFixedSize(520, 430) if self.reselection else self.setFixedSize(460, 360)
        self._build_ui()
        _link_production_scan_line(self)

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #c8c4ba;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 11px;
            }
            QPushButton {
                background: #eceae2;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #6d6962;
                border-bottom: 1px solid #6d6962;
                min-height: 26px;
                padding: 2px 12px;
            }
            QComboBox {
                background: #ffffff;
                border: 1px solid #6d6962;
                min-height: 22px;
                padding-left: 4px;
            }
            QGroupBox {
                border: 1px solid #7d7972;
                margin-top: 10px;
                background: #c8c4ba;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QRadioButton { background: transparent; spacing: 6px; }
            QRadioButton:disabled { color: #8a8680; }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._optics_group())
        row.addWidget(self._optics_used_group(), 0, Qt.AlignTop)
        root.addLayout(row)
        if self.reselection:
            self.production_optics.setEnabled(True)
            self.production_optics.setChecked(True)
            production_row = QHBoxLayout()
            production_row.addStretch(1)
            production_row.addWidget(QLabel("Primary Production Test:"))
            self.production_test = QComboBox()
            self.production_test.addItems(["1", "2", "3"])
            self.production_test.setFixedWidth(88)
            production_row.addWidget(self.production_test)
            production_row.addStretch(1)
            root.addLayout(production_row)
            self.user_defined.toggled.connect(self._sync_reselection_optics)
            self.production_optics.toggled.connect(self._sync_reselection_optics)
            self._sync_reselection_optics()
        root.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedSize(96, 30)
        ok.clicked.connect(self.accept)
        footer.addWidget(ok)
        footer.addSpacing(48)
        cancel = QPushButton("Cancel")
        cancel.setFixedSize(96, 30)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        footer.addStretch(1)
        root.addLayout(footer)

    def _optics_group(self) -> QGroupBox:
        group = QGroupBox("Optics")
        group.setFixedSize(230, 236)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(6)
        layout.addWidget(QLabel("Pixel Size"))
        self.pixel_size = QComboBox()
        self.pixel_size.addItems(SCAN_LINES)
        layout.addWidget(self.pixel_size)
        layout.addSpacing(8)
        layout.addWidget(QLabel("Channel Used\nfor Alignment:"))
        self.channel = QComboBox()
        self.channel.addItems(["3 (Center)", "1 (Left)", "2 (Right)"])
        layout.addWidget(self.channel)
        layout.addSpacing(8)
        advanced = QPushButton("Advanced Optics...")
        advanced.setObjectName("advancedOptics")
        advanced.setFixedHeight(28)
        advanced.clicked.connect(self._open_advanced_optics)
        layout.addWidget(advanced)
        layout.addStretch(1)
        return group

    def _optics_used_group(self) -> QGroupBox:
        group = QGroupBox("Optics to be used")
        group.setFixedSize(180, 196 if self.reselection else 150)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 12, 8, 8)
        layout.setSpacing(4)
        self.user_defined = QRadioButton("User defined")
        self.user_defined.setChecked(True)
        self.production_optics = QRadioButton("Primary\nProduction\nTest's")
        self.production_optics.setEnabled(self.test_optics_defined)
        layout.addWidget(self.user_defined)
        layout.addWidget(self.production_optics)
        if self.reselection:
            self.relearn = QCheckBox("Re-learn")
            self.relearn.setChecked(False)
            layout.addSpacing(8)
            layout.addWidget(self.relearn)
        layout.addStretch(1)
        return group

    def _sync_reselection_optics(self):
        if not self.reselection or not hasattr(self, "production_test"):
            return
        self.production_test.setEnabled(self.production_optics.isChecked())

    def _open_advanced_optics(self):
        _edit_alignment_scan_line(self)


class AutoSiteAlignmentParametersDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        test_optics_defined: bool = False,
    ):
        super().__init__(parent)
        self.test_optics_defined = test_optics_defined
        self.setWindowTitle("Alignment Parameters")
        self.setFixedSize(468, 448)
        self.keep_old_wafer_center = True
        self.use_primary_production_test = False
        self._build_ui()
        _link_production_scan_line(self)
        self._update_production_enabled()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #c8c4ba;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 11px;
            }
            QPushButton {
                background: #eceae2;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #6d6962;
                border-bottom: 1px solid #6d6962;
                min-height: 26px;
                padding: 2px 14px;
            }
            QComboBox {
                background: #ffffff;
                border: 1px solid #6d6962;
                min-height: 22px;
                padding-left: 4px;
            }
            QComboBox:disabled {
                color: #6f6b64;
                background: #d7d3ca;
            }
            QGroupBox {
                border: 1px solid #7d7972;
                margin-top: 10px;
                background: #c8c4ba;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QRadioButton, QCheckBox {
                background: transparent;
                spacing: 6px;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 16, 28, 18)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(self._optics_group())
        top.addWidget(self._optics_used_group(), 0, Qt.AlignTop)
        root.addLayout(top)

        production_row = QHBoxLayout()
        production_row.setContentsMargins(8, 6, 8, 0)
        production_row.addWidget(QLabel("Primary Production Test:"))
        production_row.addSpacing(18)
        self.production_test = QComboBox()
        self.production_test.addItems(["1", "2", "3"])
        self.production_test.setFixedWidth(92)
        production_row.addWidget(self.production_test)
        production_row.addStretch(1)
        root.addLayout(production_row)

        self.keep_center = QCheckBox("Keep Old Wafer Center")
        self.keep_center.setChecked(True)
        root.addWidget(self.keep_center)

        warning = QLabel(
            "If you uncheck this box\n"
            "- Use EDIT MAP to verify die map.\n"
            "- Verify all test sample plans.\n"
            "- DSA may not work."
        )
        warning.setContentsMargins(22, 0, 0, 0)
        root.addWidget(warning)
        root.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedSize(96, 30)
        ok.clicked.connect(self._accept_parameters)
        footer.addWidget(ok)
        footer.addSpacing(64)
        cancel = QPushButton("Cancel")
        cancel.setFixedSize(96, 30)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        footer.addStretch(1)
        root.addLayout(footer)

    def _optics_group(self) -> QGroupBox:
        group = QGroupBox("Optics")
        group.setFixedSize(230, 228)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(6)
        layout.addWidget(QLabel("Pixel Size"))
        self.pixel_size = QComboBox()
        self.pixel_size.addItems(SCAN_LINES)
        layout.addWidget(self.pixel_size)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Channel Used\nfor Alignment:"))
        self.channel = QComboBox()
        self.channel.addItems(["3 (Center)", "1 (Left)", "2 (Right)"])
        layout.addWidget(self.channel)
        layout.addSpacing(8)
        advanced = QPushButton("Advanced Optics...")
        advanced.setFixedHeight(28)
        advanced.clicked.connect(self._open_advanced_optics)
        layout.addWidget(advanced)
        layout.addStretch(1)
        return group

    def _optics_used_group(self) -> QGroupBox:
        group = QGroupBox("Optics to be used")
        group.setFixedSize(168, 148)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 14, 8, 8)
        layout.setSpacing(4)
        self.user_defined = QRadioButton("User defined")
        self.user_defined.setChecked(True)
        self.production_optics = QRadioButton("Primary\nProduction\nTest's")
        self.production_optics.setEnabled(self.test_optics_defined)
        self.user_defined.toggled.connect(self._update_production_enabled)
        self.production_optics.toggled.connect(self._update_production_enabled)
        layout.addWidget(self.user_defined)
        layout.addWidget(self.production_optics)
        layout.addStretch(1)
        return group

    def _update_production_enabled(self):
        if hasattr(self, "production_test"):
            self.production_test.setEnabled(
                self.test_optics_defined and self.production_optics.isChecked()
            )

    def _open_advanced_optics(self):
        _edit_alignment_scan_line(self)

    def _accept_parameters(self):
        self.keep_old_wafer_center = self.keep_center.isChecked()
        self.use_primary_production_test = self.production_optics.isChecked()
        self.accept()


class BFAlignmentParametersDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("BF Alignment Parameters")
        self.setFixedSize(540, 560)
        self._build_ui()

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
                padding: 2px 10px;
            }
            QComboBox, QDoubleSpinBox, QSpinBox {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 22px;
            }
            QComboBox:disabled {
                background: #d5d1c8;
                color: #7d7972;
            }
            QGroupBox {
                border: 1px solid #7d7972;
                margin-top: 10px;
                background: #c8c4ba;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 4px;
            }
            QGroupBox:disabled { color: #8a8680; }
            QRadioButton { background: transparent; spacing: 6px; }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        root.addWidget(self._alignment_type_group())
        optics_row = QHBoxLayout()
        optics_row.setSpacing(12)
        self.low_mag_group = self._optics_group("Optics - Low Mag", "1.000 (10X)")
        self.high_mag_group = self._optics_group("Optics - High Mag", "0.200 (50X)")
        optics_row.addWidget(self.low_mag_group)
        optics_row.addWidget(self.high_mag_group)
        root.addLayout(optics_row)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(92)
        ok.clicked.connect(self.accept)
        footer.addWidget(ok)
        footer.addSpacing(48)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(92)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        footer.addStretch(1)
        root.addLayout(footer)

    def _alignment_type_group(self) -> QGroupBox:
        group = QGroupBox("Alignment Type")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 12, 10, 8)
        self.dual_mag = QRadioButton("Standard Dual Magnification (low/high)")
        self.dual_mag.setChecked(True)
        self.single_mag = QRadioButton("Single Magnification (low=high)")
        self.dual_mag.toggled.connect(self._update_magnification_mode)
        layout.addWidget(self.dual_mag)
        layout.addWidget(self.single_mag)
        return group

    def _optics_group(self, title_text: str, pixel_size: str) -> QGroupBox:
        group = QGroupBox(title_text)
        group.setFixedWidth(236)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(4)

        layout.addWidget(QLabel("Imaging Mode"))
        imaging = QComboBox()
        imaging.addItem("BrightField")
        imaging.setEnabled(False)
        layout.addWidget(imaging)

        layout.addWidget(QLabel("Pixel Size"))
        pixel = QComboBox()
        pixel.addItems(PIXEL_SIZES)
        pixel.setCurrentText(pixel_size)
        layout.addWidget(pixel)

        layout.addWidget(QLabel("Focus Offset"))
        focus = QDoubleSpinBox()
        focus.setDecimals(3)
        focus.setRange(-50.0, 50.0)
        focus.setSingleStep(0.001)
        focus.setValue(0.000)
        focus.setSuffix(" μm")
        layout.addWidget(focus)

        layout.addWidget(QLabel("Aperture"))
        aperture = QSpinBox()
        aperture.setRange(0, 100)
        aperture.setValue(20)
        aperture.setSuffix(" %")
        layout.addWidget(aperture)

        advanced = QPushButton("Advanced Settings")
        advanced.clicked.connect(self._open_advanced_optics)
        layout.addWidget(advanced)
        if "Low" in title_text:
            self.low_imaging = imaging
            self.low_pixel = pixel
            self.low_focus = focus
            self.low_aperture = aperture
        else:
            self.high_imaging = imaging
            self.high_pixel = pixel
            self.high_focus = focus
            self.high_aperture = aperture
        return group

    def _update_magnification_mode(self, dual_enabled: bool):
        self.high_mag_group.setEnabled(dual_enabled)

    def _open_advanced_optics(self):
        dialog = AdvancedOpticsDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


class QualifyWithTestOpticsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Alignment Parameters")
        self.setFixedSize(610, 465)
        self.relearn_enabled = False
        self.use_primary_production_test = True
        self.advanced_optics_state = None
        self._build_ui()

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
                min-height: 26px;
                padding: 2px 12px;
            }
            QComboBox {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 24px;
            }
            QComboBox:disabled, QPushButton:disabled {
                color: #8a867e;
                background: #d8d4ca;
            }
            QFrame#parameterGroup {
                border: 1px solid #8f8b82;
                background: #cfcac1;
            }
            QLabel#groupTitle {
                background: #cfcac1;
                padding: 0 4px;
                font-weight: 600;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(70, 34, 70, 28)
        root.setSpacing(18)

        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self._optics_group())
        right = QVBoxLayout()
        right.addWidget(self._optics_used_group())
        self.relearn = QCheckBox("Re-learn")
        self.relearn.setEnabled(True)
        right.addSpacing(16)
        right.addWidget(self.relearn)
        right.addStretch(1)
        top.addLayout(right)
        root.addLayout(top)

        production_row = QHBoxLayout()
        production_row.addStretch(1)
        production_row.addWidget(QLabel("Primary Production Test:"))
        self.production_test = QComboBox()
        self.production_test.addItems(["1", "2", "3"])
        self.production_test.setFixedWidth(100)
        production_row.addWidget(self.production_test)
        production_row.addStretch(1)
        root.addLayout(production_row)
        self._update_optics_source()
        _link_production_scan_line(self)
        root.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(112)
        ok.clicked.connect(self._accept_parameters)
        footer.addWidget(ok)
        footer.addSpacing(64)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(112)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        footer.addStretch(1)
        root.addLayout(footer)

    def _optics_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedSize(230, 260)
        title = QLabel("Optics")
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.setFixedSize(60, 18)
        title.move(12, -1)
        title.raise_()

        layout = QVBoxLayout(group)
        layout.setContentsMargins(20, 20, 20, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Pixel Size"))
        self.pixel_size = QComboBox()
        self.pixel_size.addItems(SCAN_LINES)
        self.pixel_size.setFixedWidth(170)
        layout.addWidget(self.pixel_size)
        layout.addSpacing(8)

        layout.addWidget(QLabel("Channel Used\nfor Alignment:"))
        self.channel = QComboBox()
        self.channel.addItems(["3 (Center)", "1 (Left)", "2 (Right)"])
        self.channel.setFixedWidth(170)
        layout.addWidget(self.channel)
        layout.addSpacing(8)

        self.advanced_button = QPushButton("Advanced Optics...")
        self.advanced_button.setFixedWidth(170)
        self.advanced_button.clicked.connect(self._open_advanced_optics)
        layout.addWidget(self.advanced_button)
        layout.addStretch(1)
        return group

    def _optics_used_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedSize(195, 145)
        title = QLabel("Optics to be used")
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.setFixedSize(115, 18)
        title.move(12, -1)
        title.raise_()

        layout = QVBoxLayout(group)
        layout.setContentsMargins(18, 18, 10, 12)
        self.user_defined = QRadioButton("User defined")
        self.production_optics = QRadioButton("Primary\nProduction\nTest's")
        self.production_optics.setChecked(True)
        self.user_defined.toggled.connect(self._update_optics_source)
        self.production_optics.toggled.connect(self._update_optics_source)
        layout.addWidget(self.user_defined)
        layout.addWidget(self.production_optics)
        layout.addStretch(1)
        return group

    def _update_optics_source(self):
        use_user_defined = self.user_defined.isChecked()
        self.pixel_size.setEnabled(use_user_defined)
        self.advanced_button.setEnabled(True)
        self.advanced_button.setToolTip(
            "Edit user-defined alignment optics."
            if use_user_defined
            else "Open a copy of the selected production test optics; applying changes uses User defined optics."
        )
        if hasattr(self, "production_test"):
            self.production_test.setEnabled(not use_user_defined)

    def _open_advanced_optics(self):
        _edit_alignment_scan_line(self)

    def _accept_parameters(self):
        self.relearn_enabled = self.relearn.isChecked()
        self.use_primary_production_test = self.production_optics.isChecked()
        self.selected_production_test = self.production_test.currentText()
        self.selected_pixel_size = self.pixel_size.currentText()
        self.selected_channel = self.channel.currentText()
        self.accept()


class AlignmentSettingsDialog(QDialog):
    def __init__(
        self,
        use_pattern_matching: bool = True,
        high_precision_alignment: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Alignment Settings")
        self.setFixedSize(390, 190)
        self.use_pattern_matching = use_pattern_matching
        self.high_precision_alignment = high_precision_alignment
        self._build_ui()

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
                padding: 2px 18px;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(42, 28, 42, 20)
        layout.setSpacing(10)

        self.pattern_matching = QCheckBox("Use Pattern Matching for die corner selection")
        self.pattern_matching.setChecked(self.use_pattern_matching)
        layout.addWidget(self.pattern_matching)

        self.high_precision = QCheckBox("High Precision Alignment")
        self.high_precision.setChecked(self.high_precision_alignment)
        self.high_precision.setEnabled(True)
        layout.addWidget(self.high_precision)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(100)
        ok.clicked.connect(self._accept_settings)
        footer.addWidget(ok)
        footer.addSpacing(46)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(100)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        footer.addStretch(1)
        layout.addStretch(1)
        layout.addLayout(footer)

    def _accept_settings(self):
        self.use_pattern_matching = self.pattern_matching.isChecked()
        self.high_precision_alignment = self.high_precision.isChecked()
        self.accept()


class AlignmentSiteImageView(QWidget):
    """Saved alignment-site snapshot: green field, red cross, and the site corner."""

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, False)
            painter.fillRect(self.rect(), QColor(display_colors(self, "Alignment").get("Image Background", "#2f6b5c")))
            width = max(self.width(), 1)
            height = max(self.height(), 1)
            if getattr(self, "photo_rect", None):
                from ...photo_wafer import photo
                painter.drawImage(self.rect(), photo().copy(*self.photo_rect))
                painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Crosshair", "#d51010")), 1))
                painter.drawLine(width//2, 0, width//2, height)
                painter.drawLine(0, height//2, width, height//2)
                return
            for index in range(520):
                x = (index * 37 + 11) % width
                y = (index * 19 + 7) % height
                shade = 70 + (index * 17) % 50
                painter.setPen(QPen(QColor(shade, shade + 18, shade), 1))
                painter.drawPoint(x, y)
            cross_x = int(width * 0.47)
            cross_y = int(height * 0.56)
            painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Crosshair", "#d51010")), 2))
            painter.drawLine(cross_x, 2, cross_x, int(height * 0.70))
            painter.drawLine(2, cross_y, int(width * 0.70), cross_y)
            pad_left = int(width * 0.64)
            pad_top = int(height * 0.70)
            painter.fillRect(pad_left, pad_top, width - pad_left, height - pad_top, QColor("#e4e4e4"))
            painter.setPen(QPen(QColor("#7eb0c4"), 3))
            painter.drawLine(pad_left, pad_top, width - 2, pad_top)
            painter.drawLine(pad_left, pad_top, pad_left, height - 2)
        finally:
            painter.end()


class AlignmentSiteImageDialog(QDialog):
    def __init__(self, record: dict, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.record = dict(record)
        self.setWindowTitle("Alignment Site Image")
        self.setFixedSize(340, 320)
        self.setStyleSheet("QDialog { background: #d7d3cb; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        frame = QFrame()
        frame.setStyleSheet("QFrame { background: #f4f4f4; border: 1px solid #111111; }")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        self.view = AlignmentSiteImageView()
        self.view.photo_rect = record.get("photo_rect")
        frame_layout.addWidget(self.view)
        close = QPushButton("X")
        close.setParent(self.view)
        close.setFixedSize(18, 16)
        close.setStyleSheet(
            "QPushButton { background: #f7f7f7; color: #d00000; border: 1px solid #888888;"
            " font-weight: 700; padding: 0; min-height: 14px; max-height: 16px; }"
        )
        close.clicked.connect(self.accept)
        self._close_button = close
        layout.addWidget(frame)
        caption = QLabel(
            f"{self.record.get('name', 'Alignment Site')}    "
            f"X {float(self.record.get('x', 0.0)):.3f}    "
            f"Y {float(self.record.get('y', 0.0)):.3f}"
        )
        layout.addWidget(caption)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_close_button()

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self._place_close_button()

    def _place_close_button(self):
        button = getattr(self, "_close_button", None)
        view = getattr(self, "view", None)
        if button is None or view is None:
            return
        button.move(max(0, view.width() - button.width() - 4), 4)
        button.raise_()


class SelectAlignmentSitesDialog(QDialog):
    def __init__(
        self,
        mode: str,
        parent: Optional[QWidget] = None,
        existing_sites: Optional[list] = None,
        existing_images: Optional[list[str]] = None,
        bf_dual_magnification: bool = True,
        derivative_reselection: bool = False,
        old_die_origin: Optional[tuple[float, float]] = None,
        old_die_corner: Optional[tuple[float, float]] = None,
        manual_alignment: bool = False,
    ):
        super().__init__(parent)
        self.mode = mode
        self.manual_alignment = bool(manual_alignment)
        self.sites_changed = False
        self.original_sites = []
        self.derivative_reselection = bool(derivative_reselection)
        self.old_die_origin = tuple(old_die_origin) if old_die_origin is not None else (-2400.0, 800.0)
        self.old_die_corner = tuple(old_die_corner) if old_die_corner is not None else (-1800.0, 1200.0)
        self.derivative_reference = ""
        self.apply_site_offset = False
        self.derivative_origin_reselected = False
        self.reselected_origin: Optional[tuple[float, float]] = None
        self.die_corner_image = None
        self.bf_dual_magnification = bool(bf_dual_magnification) if mode == "BF" else False
        self._reset_site_data(existing_sites, existing_images)
        self.setWindowTitle("Select Alignment Sites")
        self.resize(1200, 680)
        self.setMinimumSize(640, 420)
        self._build_ui()
        self._load_existing_sites()
        self._refresh_state()
        host = self._alignment_host()
        if host is not None:
            host.select_sites_dialog = self
            self.finished.connect(self._release_alignment_host)
        self.finished.connect(self._close_die_corner_image)

    def _reset_site_data(self, existing_sites, existing_images):
        self.marked_sites = [
            (float(point[0]), float(point[1]))
            for point in (existing_sites or [])[:2]
            if isinstance(point, (list, tuple)) and len(point) >= 2
        ]
        images = list(existing_images or [])[:2]
        default_images = (
            ["Sim Cross Mark 3 (BF)", "Sim Cross Mark Offset (BF)"]
            if self.mode == "BF"
            else SIMULATED_ALIGNMENT_IMAGES[:2]
        )
        self.site_images = []
        for index in range(2):
            image_name = images[index] if index < len(images) else ""
            image_matches_mode = (
                "(BF" in image_name
                if self.mode == "BF"
                else bool(image_name) and "(BF" not in image_name
            )
            self.site_images.append(image_name if image_matches_mode else default_images[index])
        self.current_site_index = 0
        self.focus_offset = 0.000
        self.aligned = False
        self.simulated_images = (
            ["Sim Cross Mark 3 (BF)", "Sim Cross Mark Offset (BF)"]
            if self.mode == "BF"
            else [*SIMULATED_ALIGNMENT_IMAGES[:2], SIMULATED_ALIGNMENT_IMAGES[3]]
        )
        self.current_simulated_image = self.simulated_images[0]
        self.generated_image_count = 0
        self.site_patterns = ["", ""]
        self.saved_site_images = [None, None]
        for index, point in enumerate(self.marked_sites[:2]):
            self.saved_site_images[index] = self._site_image_record(index, point[0], point[1])
        self.inspection_image_acquired = False
        self.use_pattern_matching = True
        self.high_precision_alignment = False
        self.old_first_site = None
        self.reselected_first_site = None

    def _alignment_host(self):
        parent = self.parent()
        while parent is not None and not isinstance(parent, AlignmentMenuDialog):
            parent = parent.parent()
        return parent

    def _release_alignment_host(self, *_args):
        host = self._alignment_host()
        if host is not None and getattr(host, "select_sites_dialog", None) is self:
            host.select_sites_dialog = None

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        host = self.window()
        if host is None or host is self:
            return
        available = host.size()
        width = min(self.width(), max(640, available.width() - 16))
        height = min(self.height(), max(420, available.height() - 16))
        if width != self.width() or height != self.height():
            self.resize(width, height)

    def _load_existing_sites(self):
        self.wafer_view.marked_sites = list(self.marked_sites)
        for row, (x_value, y_value) in enumerate(self.marked_sites):
            self.site_table.setItem(row, 1, QTableWidgetItem(f"{x_value:.3f}"))
            self.site_table.setItem(row, 2, QTableWidgetItem(f"{y_value:.3f}"))
            self.site_table.setItem(row, 3, QTableWidgetItem(self.site_images[row]))
        self._sync_site_readouts()
        self.original_sites = [tuple(point) for point in self.marked_sites]
        if self.marked_sites:
            self.wafer_view.stage_position = self.marked_sites[0]
        self._sync_image_display_from_stage()

    def prepare_manual_alignment(self):
        """Move to the first stored site and show that image on the video monitor."""
        if self.marked_sites:
            self.current_site_index = 0
            self._set_stage_position(*self.marked_sites[0])
        image_name = self.site_images[0] if self.site_images else ""
        host = self._alignment_host()
        if host is not None and hasattr(host, "show_stored_alignment_image") and self.marked_sites:
            x_value, y_value = self.marked_sites[0]
            host.show_stored_alignment_image(x_value, y_value, image_name)
        self.status_label.setText(
            "Stage is at the first stored alignment site. The Image window shows the stored alignment image."
        )

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #cfcbc2;
                color: #16181c;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 11px;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #f6f3ec, stop:1 #e3dfd6);
                border: 1px solid #4a4741;
                border-radius: 2px;
                min-height: 22px;
                padding: 2px 10px;
                color: #16181c;
            }
            QPushButton:disabled {
                color: #74746f;
                background: #e1ded6;
            }
            QFrame#rightPanel, QFrame#bottomPanel {
                border: 1px solid #a8a49a;
                background: #e7e4dc;
            }
            QGroupBox {
                background: #e7e4dc;
                border: 1px solid #a8a49a;
                margin-top: 10px;
                color: #16181c;
                font-weight: 700;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 4px;
            }
            QTableWidget {
                background: #ffffff;
                alternate-background-color: #f6f4ef;
                gridline-color: #d6d2c7;
                border: 1px solid #6e6b64;
            }
            QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {
                background: #ffffff;
                border: 1px solid #5c5852;
                min-height: 20px;
                color: #16181c;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.workspace_splitter = QSplitter(Qt.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(False)
        self.workspace_splitter.setHandleWidth(5)

        selection_workspace = QWidget()
        content = QHBoxLayout(selection_workspace)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        self.wafer_view = AlignmentSiteCanvas(self)
        content.addWidget(self.wafer_view, 1)
        from ..stage_link import subscribe

        self._stage_listener = self._on_linked_stage
        subscribe(self._stage_listener)
        content.addWidget(self._right_panel())

        self.image_display = ImageDisplayWindow(
            self,
            embedded=True,
            alignment_mode=self.mode,
        )
        self.image_display.hide()
        self.image_display.current_image.currentTextChanged.connect(
            self._image_display_selection_changed
        )
        self.image_display.x_edit.textChanged.connect(self._sync_stage_from_image_display)
        self.image_display.y_edit.textChanged.connect(self._sync_stage_from_image_display)
        if self.image_display.current_image.findText(self.current_simulated_image) >= 0:
            self.image_display.current_image.setCurrentText(self.current_simulated_image)

        self.workspace_splitter.setHandleWidth(0)
        self.workspace_splitter.addWidget(selection_workspace)
        root.addWidget(self.workspace_splitter, 1)

        cursor_bar = QFrame()
        cursor_bar.setObjectName("bottomPanel")
        cursor_row = QHBoxLayout(cursor_bar)
        cursor_row.setContentsMargins(8, 4, 8, 4)
        cursor_row.addStretch(1)
        cursor_row.addWidget(QLabel("Cursor X:"))
        self.cursor_x = QLineEdit("0.00")
        self.cursor_y = QLineEdit("0.00")
        for field in (self.cursor_x, self.cursor_y):
            field.setReadOnly(True)
            field.setFixedWidth(72)
            field.setAlignment(Qt.AlignRight)
        cursor_row.addWidget(self.cursor_x)
        cursor_row.addSpacing(18)
        cursor_row.addWidget(QLabel("Cursor Y:"))
        cursor_row.addWidget(self.cursor_y)
        cursor_row.addStretch(1)
        self.cursor_label = QLabel()
        self.cursor_label.hide()
        cursor_row.addWidget(self.cursor_label)
        root.addWidget(cursor_bar)

        bottom = QFrame()
        bottom.setObjectName("bottomPanel")
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(8, 4, 8, 6)
        bottom_layout.setSpacing(2)
        self.imaging_heading = QLabel("DF Single Mag")
        self.imaging_heading.setAlignment(Qt.AlignCenter)
        self.imaging_heading.setStyleSheet("font-weight: 600;")
        bottom_layout.addWidget(self.imaging_heading)
        self.instruction_label = QLabel()
        self.instruction_label.setWordWrap(True)
        self.instruction_label.setAlignment(Qt.AlignCenter)
        bottom_layout.addWidget(self.instruction_label)
        bottom_layout.addWidget(self._alignment_guidelines())
        root.addWidget(bottom)

        footer = QHBoxLayout()
        self.prev_button = QPushButton("<< Prev")
        self.prev_button.clicked.connect(self._prev_site)
        footer.addWidget(self.prev_button)
        self.mark_button = QPushButton("Mark Site")
        self.mark_button.clicked.connect(self._mark_site)
        footer.addWidget(self.mark_button)
        self.next_button = QPushButton("Next >>")
        self.next_button.clicked.connect(self._next_site)
        footer.addWidget(self.next_button)
        self.align_button = QPushButton("Align")
        self.align_button.clicked.connect(self._align_sites)
        footer.addWidget(self.align_button)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self._finish_sites)
        footer.addWidget(self.finish_button)
        footer.addSpacing(12)
        footer.addWidget(QLabel("Focus Offset"))
        self.focus_spin = QDoubleSpinBox()
        self.focus_spin.setDecimals(3)
        self.focus_spin.setRange(-5.000, 5.000)
        self.focus_spin.setSingleStep(0.001)
        self.focus_spin.setSuffix(" μm")
        self.focus_spin.setFixedWidth(110)
        self.focus_spin.valueChanged.connect(self._set_focus_from_spin)
        footer.addWidget(self.focus_spin)
        focus_button = QPushButton("Focus Offset")
        focus_button.clicked.connect(lambda: self.focus_spin.setFocus())
        footer.addWidget(focus_button)
        footer.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self._select_sites_orientation_group())
        layout.addWidget(self._alignment_order_group())
        layout.addWidget(self._first_stage_group())
        layout.addWidget(self._second_stage_group())
        layout.addWidget(self._derived_site_group())
        layout.addWidget(self._target_quality_group())

        acquire_row = QHBoxLayout()
        acquire = QPushButton("Acquire Image")
        acquire.clicked.connect(self._acquire_inspection_image)
        acquire_row.addWidget(acquire)
        acquire_row.addStretch(1)
        acquire_row.addWidget(QLabel("Legend"))
        layout.addLayout(acquire_row)
        layout.addWidget(self._site_legend())
        self.sim_image_label = QLabel()
        self.sim_image_label.setWordWrap(True)
        layout.addWidget(self.sim_image_label)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        layout.addStretch(1)

        self.site_table = QTableWidget(2, 4)
        self.site_table.setHorizontalHeaderLabels(["Site", "X", "Y", "Image"])
        self.site_table.verticalHeader().setVisible(False)
        for row in range(2):
            self.site_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            for column in range(1, 4):
                self.site_table.setItem(row, column, QTableWidgetItem(""))
        self.site_table.cellClicked.connect(self._select_site_table_row)
        self.site_table.hide()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setFixedWidth(318)
        scroll.setWidget(panel)
        return scroll

    def _readout(self, text: str = "0.00") -> QLineEdit:
        field = QLineEdit(text)
        field.setReadOnly(True)
        field.setFixedWidth(58)
        field.setAlignment(Qt.AlignRight)
        return field

    def _select_sites_orientation_group(self) -> QGroupBox:
        group = QGroupBox("Orientation")
        layout = QGridLayout(group)
        layout.setContentsMargins(8, 12, 8, 8)
        layout.setHorizontalSpacing(4)
        layout.setVerticalSpacing(4)
        layout.addWidget(QLabel("Edit/Define Orientation:"), 0, 0, 1, 2)
        self.orientation = QComboBox()
        self.orientation.addItems(ORIENTATIONS)
        host = self._alignment_host()
        self.orientation.setCurrentIndex(int(host.orientation) // 90 if host else 2)
        self.orientation.setEnabled(not (self.manual_alignment or self.derivative_reselection))
        self.orientation.currentTextChanged.connect(self._orientation_changed)
        layout.addWidget(self.orientation, 0, 2, 1, 2)
        layout.addWidget(QLabel("Recipe Orientation:"), 1, 0, 1, 2)
        self.same_as_first_test = QRadioButton("Same as First Test")
        self.same_as_first_test.setChecked(True)
        layout.addWidget(self.same_as_first_test, 1, 2, 1, 2)
        self.recipe_orientation_choice = QRadioButton("Down (180 deg.)")
        layout.addWidget(self.recipe_orientation_choice, 2, 0, 1, 2)
        self.recipe_orientation = QComboBox()
        self.recipe_orientation.addItems([
            "Down (180 deg.)",
            "Up (0 deg.)",
            "Right (90 deg.)",
            "Left (270 deg.)",
        ])
        self.recipe_orientation.setEnabled(False)
        self.same_as_first_test.toggled.connect(self._recipe_orientation_toggled)
        self.recipe_orientation.currentTextChanged.connect(self._orientation_changed)
        layout.addWidget(self.recipe_orientation, 2, 2, 1, 2)
        self.orientation_status = {}
        self.orientation_checks = {}
        for index, name in enumerate(("Up", "Right", "Down", "Left")):
            row = 3 + index // 2
            column = (index % 2) * 2
            check = QCheckBox(f"{name}:")
            self.orientation_checks[name] = check
            layout.addWidget(check, row, column)
            state = QPushButton("Undefined")
            state.setEnabled(False)
            state.setFixedWidth(78)
            self.orientation_status[name] = state
            layout.addWidget(state, row, column + 1)
        self.delete_alignment_button = QPushButton("Delete Alignment")
        self.delete_alignment_button.setEnabled(False)
        layout.addWidget(self.delete_alignment_button, 5, 0, 1, 2)
        self.settings_button = QPushButton("Settings...")
        self.settings_button.clicked.connect(self._open_alignment_settings)
        layout.addWidget(self.settings_button, 5, 2, 1, 2)
        self.high_precision_status = QLabel("High Precision Alignment: Off")
        self.high_precision_status.setWordWrap(True)
        layout.addWidget(self.high_precision_status, 6, 0, 1, 4)
        self._orientation_changed(self.orientation.currentText())
        return group

    def _recipe_orientation_toggled(self, same_as_first: bool):
        self.recipe_orientation.setEnabled(not same_as_first)
        source = self.orientation.currentText() if same_as_first else self.recipe_orientation.currentText()
        self._orientation_changed(source)

    def _orientation_changed(self, text: str):
        host = self._alignment_host()
        if host is not None:
            if self.orientation.currentIndex() != host.orientation_combo.currentIndex():
                if self.marked_sites != self.original_sites:
                    QMessageBox.warning(self, "Select Alignment Sites", "Finish or cancel site edits before rotating.")
                else:
                    host.orientation_combo.setCurrentIndex(self.orientation.currentIndex())
                if self.orientation.currentIndex() != host.orientation_combo.currentIndex():
                    self.orientation.blockSignals(True)
                    self.orientation.setCurrentIndex(host.orientation_combo.currentIndex())
                    self.orientation.blockSignals(False)
                    return
                state = host.alignment_state
                self._reset_site_data(state.get("site_coordinates"), state.get("site_images"))
                self.aligned = bool(state.get("aligned") and len(self.marked_sites) == 2)
                self.wafer_view.stage_position = (0.0, 0.0)
                for row in range(2):
                    for col in range(1, 4):
                        self.site_table.setItem(row, col, QTableWidgetItem(""))
                self._load_existing_sites()
                self._refresh_state()
                self.wafer_view.update()
            for name, button in self.orientation_status.items():
                button.setText(host.orientation_status[name].text())
            return
        if self.same_as_first_test.isChecked():
            text = self.orientation.currentText()
        elif self.recipe_orientation_choice.isChecked():
            text = self.recipe_orientation.currentText()
        selected = str(text).split(" ", 1)[0]
        for name, button in self.orientation_status.items():
            button.setText("Valid" if name == selected else "Undefined")

    def _alignment_order_group(self) -> QGroupBox:
        group = QGroupBox("Alignment Order")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 10, 8, 8)
        self.alignment_order = QCheckBox(self.mode)
        self.alignment_order.setChecked(True)
        layout.addWidget(self.alignment_order)
        return group

    def _second_stage_group(self) -> QGroupBox:
        group = QGroupBox("Second Stage")
        layout = QGridLayout(group)
        layout.setContentsMargins(8, 12, 8, 8)
        self.second_site1_x = self._readout()
        self.second_site1_y = self._readout()
        self.second_site2_x = self._readout()
        self.second_site2_y = self._readout()
        self._add_site_row(layout, 0, "Site 1", self.second_site1_x, self.second_site1_y, open_image=False)
        self._add_site_row(layout, 1, "Site 2", self.second_site2_x, self.second_site2_y, open_image=False)
        return group

    def _first_stage_group(self) -> QGroupBox:
        group = QGroupBox("First Stage")
        layout = QGridLayout(group)
        layout.setContentsMargins(8, 12, 8, 8)
        self.site1_x = self._readout()
        self.site1_y = self._readout()
        self.site2_x = self._readout()
        self.site2_y = self._readout()
        self._add_site_row(layout, 0, "Site 1", self.site1_x, self.site1_y)
        self._add_site_row(layout, 1, "Site 2", self.site2_x, self.site2_y)
        return group

    def _add_site_row(
        self,
        layout: QGridLayout,
        row: int,
        title: str,
        x_field: QLineEdit,
        y_field: QLineEdit,
        open_image: bool = True,
    ):
        button = QPushButton(title)
        button.setFlat(True)
        if open_image:
            button.clicked.connect(lambda _checked=False, site_row=row: self._select_site_table_row(site_row, 3))
        layout.addWidget(button, row, 0)
        layout.addWidget(QLabel("X:"), row, 1)
        layout.addWidget(x_field, row, 2)
        layout.addWidget(QLabel("Y:"), row, 3)
        layout.addWidget(y_field, row, 4)
        layout.addWidget(QLabel("μm"), row, 5)

    def _derived_site_group(self) -> QGroupBox:
        group = QGroupBox("Derived Site")
        layout = QHBoxLayout(group)
        layout.setContentsMargins(8, 12, 8, 8)
        self.derived_x = self._readout()
        self.derived_y = self._readout()
        layout.addWidget(QLabel("X:"))
        layout.addWidget(self.derived_x)
        layout.addWidget(QLabel("Y:"))
        layout.addWidget(self.derived_y)
        layout.addWidget(QLabel("μm"))
        layout.addStretch(1)
        return group

    def _target_quality_group(self) -> QGroupBox:
        group = QGroupBox("Target Quality Scores:")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 12, 6, 6)
        self.quality_table = QTableWidget(3, 4)
        self.quality_table.setHorizontalHeaderLabels(["", "Align", "X Reg", "Y Reg"])
        self.quality_table.verticalHeader().setVisible(False)
        self.quality_table.setFixedHeight(112)
        for row, label in enumerate(("Uniqueness", "Sharpness", "Feature")):
            self.quality_table.setItem(row, 0, QTableWidgetItem(label))
            for column in range(1, 4):
                self.quality_table.setItem(row, column, QTableWidgetItem(""))
        layout.addWidget(self.quality_table)
        return group

    def _site_legend(self) -> QWidget:
        legend = QWidget()
        layout = QGridLayout(legend)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(2)
        entries = (
            ("#ff2d2d", "Current Position"),
            ("#20b64a", "Single Mag Site"),
            ("#e10600", "Old First Site"),
            ("#14913a", "Reselected First Site"),
        )
        for index, (color, label) in enumerate(entries):
            swatch = QLabel("■")
            swatch.setStyleSheet(f"color: {color}; font-size: 14px;")
            layout.addWidget(swatch, index // 2, (index % 2) * 2)
            layout.addWidget(QLabel(label), index // 2, (index % 2) * 2 + 1)
        return legend

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_F7:
            self._adjust_focus(-0.001)
            return
        if key == Qt.Key_F8:
            self._adjust_focus(0.001)
            return
        step = self._stage_step()
        if key == Qt.Key_Left:
            self.move_stage(-step, 0)
            return
        if key == Qt.Key_Right:
            self.move_stage(step, 0)
            return
        if key == Qt.Key_Up:
            self.move_stage(0, -step)
            return
        if key == Qt.Key_Down:
            self.move_stage(0, step)
            return
        super().keyPressEvent(event)

    def _stage_step(self) -> float:
        pad = getattr(getattr(self, "wafer_view", None), "move_pad", None)
        if pad is not None:
            return float(pad.step.currentText().split()[0])
        return 10.0

    def _on_linked_stage(self, x_value, y_value):
        current = self.wafer_view.stage_position
        if abs(current[0] - float(x_value)) <= 0.0001 and abs(current[1] - float(y_value)) <= 0.0001:
            self.wafer_view.update()
            return
        self._set_stage_position(x_value, y_value, sync_image_display=False, publish=False)

    def move_stage(self, dx: float, dy: float):
        x_value, y_value = self.wafer_view.stage_position
        self._set_stage_position(x_value + dx, y_value + dy)

    def _set_stage_position(
        self,
        x_value: float,
        y_value: float,
        *,
        sync_image_display: bool = True,
        publish: bool = True,
    ):
        self.wafer_view.stage_position = (float(x_value), float(y_value))
        if sync_image_display:
            self._sync_image_display_from_stage()
        self.wafer_view.update()
        self._refresh_state()
        image = getattr(self, "die_corner_image", None)
        if image is not None:
            try:
                image.follow_stage(float(x_value), float(y_value))
            except RuntimeError:
                self.die_corner_image = None
        if not publish:
            return
        from ..stage_link import publish as publish_stage

        publish_stage(float(x_value), float(y_value), origin=getattr(self, "_stage_listener", None))
        host = self._alignment_host()
        if host is None or getattr(host, "_syncing_stage", False):
            return
        host.select_sites_dialog = self
        host._mirror_image_display_stage(float(x_value), float(y_value))

    def _select_site_table_row(self, row: int, column: int = 0):
        if row < 0 or row >= len(self.marked_sites):
            return
        self.current_site_index = row
        image_name = self.site_images[row] if row < len(self.site_images) else ""
        if image_name and self.image_display.current_image.findText(image_name) >= 0:
            self.image_display.current_image.setCurrentText(image_name)
        x_value, y_value = self.marked_sites[row]
        self._set_stage_position(x_value, y_value)
        if column == 3:
            self._show_saved_site_image(row)

    def _site_image_record(self, row: int, x_value: float, y_value: float) -> dict:
        state = getattr(self.parent(), "alignment_state", {})
        for record in state.get("alignment_site_images", []):
            if record.get("photo_rect") and (record["x"], record["y"]) == (x_value, y_value):
                return dict(record)
        return {
            "name": f"Alignment Site {row + 1} ({self.mode})",
            "x": float(x_value),
            "y": float(y_value),
            "mode": self.mode,
        }

    def _show_saved_site_image(self, row: int):
        record = self.saved_site_images[row] if row < len(self.saved_site_images) else None
        if not record:
            return
        dialog = AlignmentSiteImageDialog(record, self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _set_focus_from_spin(self, value: float):
        self.focus_offset = value
        self.wafer_view.focus_offset = value
        self._refresh_state()
        self.wafer_view.update()

    def _adjust_focus(self, delta: float):
        self.focus_spin.setValue(self.focus_spin.value() + delta)

    def _alignment_guidelines(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        title = QLabel("Site Pattern")
        title.setStyleSheet("color: #1641d8;")
        layout.addWidget(title)
        self.site_pattern = QComboBox()
        self.site_pattern.addItems(list(ALIGNMENT_SITE_PATTERNS))
        self.site_pattern.currentTextChanged.connect(self._site_pattern_changed)
        layout.addWidget(self.site_pattern)
        self.site_guidance = QLabel()
        self.site_guidance.setWordWrap(True)
        layout.addWidget(self.site_guidance)
        self._site_pattern_changed(self.site_pattern.currentText())
        return box

    def _site_pattern_changed(self, pattern: str):
        acceptable, message = alignment_site_verdict(pattern, self.mode)
        color = "#1d6b32" if acceptable else "#9a2b2b"
        if hasattr(self, "site_guidance"):
            self.site_guidance.setText(message)
            self.site_guidance.setStyleSheet(f"color: {color};")

    def _acquire_inspection_image(self):
        self.inspection_image_acquired = True
        if hasattr(self, "image_display"):
            self._open_image_display()
        self._generate_simulated_image()
        self.instruction_label.setText(
            "Inspection image acquired. Confirm the site is unique inside the blue alignment box, then click Mark Site."
        )

    def _mark_site(self):
        if (
            self.derivative_reselection
            and self.derivative_reference
            and not self.derivative_origin_reselected
        ):
            x_value, y_value = self.wafer_view.stage_position
            if not self._inside_alignment_box(x_value, y_value):
                QMessageBox.warning(
                    self,
                    "Alignment Site Boundary",
                    "Select the die origin inside the blue alignment box.",
                )
                return
            self.reselected_origin = (x_value, y_value)
            self.derivative_origin_reselected = True
            image = getattr(self, "die_corner_image", None)
            if image is not None:
                image.marked_position = image.image_view.crosshair_position
                image._refresh_status(marked=True)
            self._refresh_state()
            return
        pattern = self.site_pattern.currentText() if hasattr(self, "site_pattern") else "Random geometry corner"
        acceptable, message = alignment_site_verdict(pattern, self.mode)
        if not acceptable:
            QMessageBox.warning(self, "Alignment Site", message)
            return
        x_value, y_value = self.wafer_view.stage_position
        if not self._inside_alignment_box(x_value, y_value):
            QMessageBox.warning(
                self,
                "Alignment Site Boundary",
                "Select the alignment site inside the blue alignment box.",
            )
            return
        row = self.current_site_index
        if row == 1:
            if not self.marked_sites:
                QMessageBox.warning(self, "Select Alignment Sites", "Mark alignment site #1 before selecting site #2.")
                return
            first_x, first_y = self.marked_sites[0]
            if x_value - first_x < 200:
                QMessageBox.warning(
                    self,
                    "Alignment Site Limit",
                    "The second alignment site must be at least one die width to the right of the first site, and at least 200 µm away, inside the blue alignment box.",
                )
                return
            if abs(y_value - first_y) > 2500:
                QMessageBox.warning(
                    self,
                    "Alignment Site Limit",
                    "Select the same high contrast area on an adjacent die.",
                )
                return

        image_name = self.current_simulated_image
        if row == 0 and self.marked_sites:
            self.old_first_site = self.marked_sites[0]
            self.reselected_first_site = (x_value, y_value)
        if row < len(self.marked_sites):
            self.marked_sites[row] = (x_value, y_value)
        else:
            self.marked_sites.append((x_value, y_value))
        self.site_images[row] = image_name
        if row < len(self.saved_site_images):
            self.saved_site_images[row] = self._site_image_record(row, x_value, y_value)
        if row < len(self.site_patterns):
            self.site_patterns[row] = pattern
        self.aligned = False
        self.wafer_view.marked_sites = list(self.marked_sites)
        self.site_table.setItem(row, 1, QTableWidgetItem(f"{x_value:.3f}"))
        self.site_table.setItem(row, 2, QTableWidgetItem(f"{y_value:.3f}"))
        self.site_table.setItem(row, 3, QTableWidgetItem(image_name))
        self._sync_site_readouts()
        self._advance_simulated_image()
        if self.manual_alignment and self.original_sites:
            stored = self.original_sites[row] if row < len(self.original_sites) else None
            if stored is None or abs(stored[0] - x_value) > 0.001 or abs(stored[1] - y_value) > 0.001:
                self.sites_changed = True
        self._refresh_state()
        self.wafer_view.update()
        if self.manual_alignment and row == 0 and len(self.marked_sites) >= 1:
            self.current_site_index = 1
            self._move_stage_to_current_site()

    def _prev_site(self):
        if self.current_site_index == 0:
            return
        self.current_site_index = 0
        self._move_stage_to_current_site()
        self._refresh_state()

    def _next_site(self):
        if self.current_site_index == 0:
            if len(self.marked_sites) < 1:
                QMessageBox.warning(self, "Select Alignment Sites", "Mark alignment site #1 before continuing.")
                return
            self.current_site_index = 1
            self._move_stage_to_current_site()
            self._refresh_state()
            return
        if len(self.marked_sites) < 2:
            QMessageBox.warning(self, "Select Alignment Sites", "Mark alignment site #2 before continuing.")
            return
        self._align_sites()

    def _move_stage_to_current_site(self):
        if self.current_site_index < len(self.marked_sites):
            self._set_stage_position(*self.marked_sites[self.current_site_index])
        elif self.current_site_index == 1 and self.marked_sites:
            first_x, first_y = self.marked_sites[0]
            self._set_stage_position(first_x + 1000.0, first_y)

    def _align_sites(self):
        if len(self.marked_sites) < 2:
            QMessageBox.warning(self, "Select Alignment Sites", "Mark two alignment sites before clicking Align.")
            return
        if not self._has_valid_second_site():
            return
        self.aligned = True
        suffix = " using High Precision Alignment" if self.high_precision_alignment else ""
        magnification = " at Low and High magnification" if self.mode == "BF" and self.bf_dual_magnification else ""
        self.status_label.setText(
            f"Wafer scanned. Alignment completed{suffix}{magnification} and site coordinates/images recorded."
        )
        self._refresh_state()
        self.wafer_view.update()
        if self.derivative_reselection and not self.derivative_reference:
            self._prompt_derived_site()

    def _finish_sites(self):
        if len(self.marked_sites) < 2:
            QMessageBox.warning(self, "Select Alignment Sites", "Mark both alignment sites before clicking Finish.")
            return
        if not self._has_valid_second_site():
            return
        if not self.aligned:
            self._align_sites()
        if not self.aligned:
            return
        if self.derivative_reselection and not self.derivative_origin_reselected:
            QMessageBox.warning(
                self,
                "Select Alignment Sites",
                "Reselect the die origin from the old inspection and click Mark Site before Finish.",
            )
            return
        self.accept()

    def _has_valid_second_site(self) -> bool:
        first_x, first_y = self.marked_sites[0]
        second_x, second_y = self.marked_sites[1]
        if second_x - first_x < 200:
            QMessageBox.warning(
                self,
                "Alignment Site Limit",
                "Alignment site #2 must remain at least 200 µm to the right of site #1.",
            )
            return False
        if abs(second_y - first_y) > 2500:
            QMessageBox.warning(
                self,
                "Alignment Site Limit",
                "Alignment site #2 must remain in the same high contrast area on an adjacent die.",
            )
            return False
        return True

    def _prompt_derived_site(self):
        dialog = DerivedSiteSelectionDialog(self, has_old_corner=True)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            self.aligned = False
            self.derivative_reference = ""
            self.status_label.setText("Derived site selection cancelled. Align again to continue.")
            self._refresh_state()
            return
        self.derivative_reference = dialog.selected_choice
        self.apply_site_offset = bool(dialog.apply_site_offset)
        target = (
            self.old_die_origin
            if self.derivative_reference == "Select Die Origin"
            else self.old_die_corner
        )
        self._set_stage_position(*target)
        self._show_old_die_corner_image()

    def _show_old_die_corner_image(self):
        self._close_die_corner_image()
        window = LowMagDieCornerImageDialog(self.derivative_reference or "Select Die Origin", self)
        window.setWindowModality(Qt.NonModal)
        window.setModal(False)
        self.die_corner_image = window
        x_value, y_value = self.wafer_view.stage_position
        window.bind_stage(x_value, y_value)
        window.show()
        window.raise_()

    def _close_die_corner_image(self, *_args):
        image = getattr(self, "die_corner_image", None)
        self.die_corner_image = None
        if image is None:
            return
        try:
            image.close()
        except RuntimeError:
            pass

    def _inside_alignment_box(self, x_value: float, y_value: float) -> bool:
        return self.wafer_view.stage_inside_alignment_box(x_value, y_value)

    def _open_alignment_settings(self):
        dialog = AlignmentSettingsDialog(
            self.use_pattern_matching,
            self.high_precision_alignment,
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.use_pattern_matching = dialog.use_pattern_matching
            self.high_precision_alignment = dialog.high_precision_alignment
            state = "enabled" if self.high_precision_alignment else "off"
            self.high_precision_status.setText(f"High Precision Alignment: {state}")
            self.status_label.setText(
                "High Precision Alignment is enabled for MTO and derived alignments."
                if self.high_precision_alignment
                else "High Precision Alignment is off."
            )

    def _open_image_display(self):
        self.image_display.hide()
        self.image_display.viewport.update()
        self.status_label.setText("Inspection image acquired for the current stage position.")

    def _sync_stage_from_image_display(self, _text: str = ""):
        try:
            position = (
                float(self.image_display.x_edit.text()),
                float(self.image_display.y_edit.text()),
            )
        except (AttributeError, ValueError):
            return
        if position == self.wafer_view.stage_position:
            return
        self._set_stage_position(*position, sync_image_display=False)

    def _sync_image_display_from_stage(self):
        if not hasattr(self, "image_display"):
            return
        x_value, y_value = self.wafer_view.stage_position
        for field, value in (
            (self.image_display.x_edit, x_value),
            (self.image_display.y_edit, y_value),
        ):
            field.blockSignals(True)
            field.setText(f"{value:.3f}")
            field.blockSignals(False)
        self.image_display.viewport.set_stage(x_value, y_value)
        self.image_display.status_label.setText(
            f"Stage X = {x_value:.3f} um   Y = {y_value:.3f} um"
        )

    def _image_display_selection_changed(self, image_name: str):
        if not image_name:
            return
        self.current_simulated_image = image_name
        if hasattr(self, "sim_image_label"):
            self.sim_image_label.setText(f"Current Image: {image_name}")
        if hasattr(self, "status_label"):
            self.status_label.setText("Inspection image selected in the right workspace.")

    def _generate_simulated_image(self):
        self.generated_image_count += 1
        x_value, y_value = self.wafer_view.stage_position
        image_name = f"Sim Cross Mark Capture {self.generated_image_count} ({x_value:.0f},{y_value:.0f})"
        self.simulated_images.append(image_name)
        self.current_simulated_image = image_name
        if self.image_display.current_image.findText(image_name) < 0:
            self.image_display.available_images.append(image_name)
            self.image_display.current_image.addItem(image_name)
        self.image_display.current_image.setCurrentText(image_name)
        self.status_label.setText("Synthetic wafer cross-mark image generated for the current stage position.")
        self._refresh_state()

    def _advance_simulated_image(self):
        if not self.simulated_images:
            return
        try:
            index = self.simulated_images.index(self.current_simulated_image)
        except ValueError:
            index = -1
        self.current_simulated_image = self.simulated_images[(index + 1) % len(self.simulated_images)]
        if self.image_display.current_image.findText(self.current_simulated_image) >= 0:
            self.image_display.current_image.setCurrentText(self.current_simulated_image)

    def _sync_site_readouts(self):
        fields = ((self.site1_x, self.site1_y), (self.site2_x, self.site2_y))
        for index, (x_field, y_field) in enumerate(fields):
            if index < len(self.marked_sites):
                x_field.setText(f"{self.marked_sites[index][0]:.2f}")
                y_field.setText(f"{self.marked_sites[index][1]:.2f}")
            else:
                x_field.setText("0.00")
                y_field.setText("0.00")
        if len(self.marked_sites) >= 2:
            derived_x = (self.marked_sites[0][0] + self.marked_sites[1][0]) / 2.0
            derived_y = (self.marked_sites[0][1] + self.marked_sites[1][1]) / 2.0
            self.derived_x.setText(f"{derived_x:.2f}")
            self.derived_y.setText(f"{derived_y:.2f}")
        else:
            self.derived_x.setText("0.00")
            self.derived_y.setText("0.00")
        second_fields = (
            (self.second_site1_x, self.second_site1_y),
            (self.second_site2_x, self.second_site2_y),
        )
        record_second_stage = self.mode == "BF" and self.bf_dual_magnification and self.aligned
        for index, (x_field, y_field) in enumerate(second_fields):
            if record_second_stage and index < len(self.marked_sites):
                x_field.setText(f"{self.marked_sites[index][0]:.2f}")
                y_field.setText(f"{self.marked_sites[index][1]:.2f}")
            else:
                x_field.setText("0.00")
                y_field.setText("0.00")

    def _imaging_heading_text(self) -> str:
        if self.mode == "BF" and self.bf_dual_magnification:
            return "BF Low/High Mag"
        if self.mode == "BF":
            return "BF Single Mag"
        return "DF Single Mag"

    def _refresh_quality_scores(self):
        x_value, y_value = self.wafer_view.stage_position
        near_origin = abs(x_value) < 1.0 and abs(y_value) < 1.0
        uniqueness = 0.0 if near_origin else min(99.0, abs(x_value) / 80.0)
        sharpness = int(12_000_000 + abs(x_value) * 17 + abs(y_value) * 13)
        feature = 0.0 if near_origin else abs(y_value) / 10.0
        y_reg = (f"{uniqueness:.2f}", str(sharpness), f"{feature:.2f}")
        for row, value in enumerate(y_reg):
            self.quality_table.item(row, 3).setText(value)
            align_text = ""
            x_reg_text = ""
            if self.aligned and self.marked_sites:
                first_x, first_y = self.marked_sites[0]
                align_text = f"{min(99.0, 40.0 + abs(first_x) / 200.0):.2f}"
                x_reg_text = f"{min(99.0, abs(first_y) / 100.0):.2f}"
            self.quality_table.item(row, 1).setText(align_text if row == 0 else "")
            self.quality_table.item(row, 2).setText(x_reg_text if row == 0 else "")
        if self.aligned:
            self.quality_table.item(1, 1).setText(f"{sharpness}")
            self.quality_table.item(2, 1).setText(f"{feature:.2f}")

    def _refresh_state(self):
        x_value, y_value = self.wafer_view.stage_position
        self.cursor_x.setText(f"{x_value:.2f}")
        self.cursor_y.setText(f"{y_value:.2f}")
        self.cursor_label.setText(
            f"Cursor X: {x_value:.3f} um    Cursor Y: {y_value:.3f} um    Focus Offset: {self.focus_offset:.3f} um"
        )
        self.sim_image_label.setText(f"Current Image: {self.current_simulated_image}")
        self.site_table.selectRow(self.current_site_index)
        self.imaging_heading.setText(self._imaging_heading_text())
        self._sync_site_readouts()
        self._refresh_quality_scores()
        magnification_note = ""
        if self.mode == "BF" and self.bf_dual_magnification:
            magnification_note = (
                " Select these sites at Low Magnification. Align records the same sites at High Magnification."
            )
        elif self.mode == "BF":
            magnification_note = " Brightfield uses a single magnification for both sites."
        if self.aligned and self.derivative_reselection and self.derivative_reference and not self.derivative_origin_reselected:
            instruction = (
                "Cursor returned to the original die corner. Its image is in the Low Mag Die Corner Image window. "
                "Move the stage until the crosshair is on the old die origin, click Mark Site, then click Finish."
            )
            self.status_label.setText("Reselect the die origin from the old inspection.")
        elif self.aligned and self.derivative_reselection and self.derivative_origin_reselected:
            instruction = "Die origin reselected. Click Finish to return to the Alignment menu."
            self.status_label.setText("Current inspection updated with the reselected die origin.")
        elif self.aligned and self.manual_alignment:
            instruction = (
                "The wafer is aligned to the selected sites. Click Finish. "
                "The Alignment menu becomes active."
            )
        elif self.aligned:
            instruction = (
                "Alignment completed. Site coordinates and images are stored. Click Finish."
                + magnification_note
            )
        elif self.current_site_index == 0 and len(self.marked_sites) == 0:
            instruction = (
                "Select first alignment site. Use Stage Movement Control to select a unique site. Click Mark Site.\n"
                "Press Ctrl + Left Mouse click to snap to the nearest point/corner."
                + magnification_note
            )
            self.status_label.setText("Select alignment site #1.")
        elif self.current_site_index == 0 and self.manual_alignment:
            instruction = (
                "The stage is at the first stored alignment site. "
                "If it is acceptable, click Next without changing it. "
                "To adjust it, move the crosshair and click Mark Site. "
                "The stage then moves to the second site. Click Prev to repeat a site."
            )
            self.status_label.setText("Review the first stored alignment site.")
        elif self.current_site_index == 0:
            instruction = (
                "Site 1 is stored. Click Next to keep it and continue to site 2. "
                "Move the stage and click Mark Site to adjust it. Click Cancel to start over."
                + magnification_note
            )
            self.status_label.setText("Review or adjust alignment site #1.")
        elif len(self.marked_sites) < 2:
            instruction = (
                "Drive to the same high-contrast area of an adjacent die, at least one die width and 200 µm "
                "to the right of the first site, inside the blue alignment box. Click Mark Site.\n"
                "For die smaller than 1500 µm, the second site may be two or more die widths to the right. "
                "Click Prev to return to site 1."
                + magnification_note
            )
            self.status_label.setText("Select alignment site #2.")
        elif self.manual_alignment and self.sites_changed:
            instruction = (
                "A stored site was changed. Click Align, then Finish. "
                "Click Prev to repeat a previous site."
            )
            self.status_label.setText("Site changed. Align before finishing.")
        elif self.manual_alignment:
            instruction = (
                "The stage is at the second stored alignment site. "
                "If it is acceptable, click Next and the wafer is aligned. "
                "To adjust it, move the crosshair and click Mark Site, then click Align."
            )
            self.status_label.setText("Review the second stored alignment site.")
        else:
            instruction = (
                "Both sites are marked. Click Align to scan, or click Finish to proceed beyond site 2. "
                "Click Prev to reselect a previous site, then click Mark Site to adjust it. Click Cancel to start over."
                + magnification_note
            )
            self.status_label.setText("Ready to align or finish.")
        self.instruction_label.setText(instruction)
        self.prev_button.setEnabled(self.current_site_index > 0)
        self.next_button.setEnabled(
            (self.current_site_index == 0 and len(self.marked_sites) >= 1)
            or (self.current_site_index == 1 and len(self.marked_sites) >= 2 and not self.aligned)
        )
        self.align_button.setEnabled(len(self.marked_sites) == 2 and not self.aligned)
        self.finish_button.setEnabled(len(self.marked_sites) == 2)

    def note_snap(self):
        self.status_label.setText("Ctrl+click snap applied to nearest point/corner.")


def alignment_stage_step(text: str) -> float:
    """Read a Move Stage step from a preset label or a typed number."""
    number = []
    for char in str(text).replace(",", "."):
        if char.isdigit() or char in ".-":
            number.append(char)
        elif number:
            break
    try:
        value = float("".join(number))
    except ValueError:
        return 10.0
    return value if value > 0 else 10.0


def install_alignment_move_pad(pad: QFrame, nudge) -> None:
    """Compact Move Stage pad in the main-window colors."""
    pad.setObjectName("alignmentMoveStage")
    pad.setFixedSize(128, 206)
    pad.setStyleSheet(
        """
        QFrame#alignmentMoveStage {
            background: #e7e4dc;
            border: 1px solid #4a4741;
            border-radius: 2px;
        }
        QFrame#alignmentMoveStage QLabel {
            color: #16181c;
            background: transparent;
            border: none;
            font-size: 11px;
            font-weight: 600;
            min-height: 16px;
            max-height: 16px;
            padding: 0;
        }
        QFrame#alignmentMoveStage QComboBox#moveStageStep {
            background: #ffffff;
            color: #16181c;
            border: 1px solid #5c5852;
            min-height: 22px;
            max-height: 22px;
            padding: 0 4px;
            margin: 0;
            font-size: 11px;
        }
        QFrame#alignmentMoveStage QComboBox#moveStageStep QLineEdit {
            background: #ffffff;
            color: #16181c;
            border: none;
            padding: 0 2px;
            min-height: 18px;
            max-height: 18px;
            font-size: 11px;
        }
        QFrame#alignmentMoveStage QPushButton#moveStageArrow {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #f6f3ec, stop:1 #e3dfd6);
            color: #16181c;
            border: 1px solid #4a4741;
            border-radius: 2px;
            padding: 0;
            margin: 0;
            min-width: 22px;
            max-width: 22px;
            min-height: 22px;
            max-height: 22px;
        }
        QFrame#alignmentMoveStage QPushButton#moveStageArrow:pressed {
            background: #d6d2c7;
        }
        QFrame#alignmentMoveStage QPushButton#moveStageGo {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #f6f3ec, stop:1 #e3dfd6);
            color: #16181c;
            border: 1px solid #4a4741;
            border-radius: 2px;
            padding: 0;
            margin: 0;
            min-height: 22px;
            max-height: 22px;
            font-size: 11px;
            font-weight: 600;
        }
        QFrame#alignmentMoveStage QPushButton#moveStageGo:pressed {
            background: #d6d2c7;
        }
        QWidget#moveStageFooter {
            background: transparent;
            border: none;
        }
        """
    )
    layout = QVBoxLayout(pad)
    layout.setContentsMargins(8, 6, 8, 8)
    layout.setSpacing(0)
    title = QLabel("Move Stage")
    title.setFixedHeight(16)
    layout.addWidget(title)
    layout.addSpacing(4)

    from ..image_display.wafer_field import motion_arrow_icon

    grid = QGridLayout()
    grid.setHorizontalSpacing(4)
    grid.setVerticalSpacing(4)
    side = 22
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
    pad.arrow_buttons = {}
    for row, column, dx, dy in moves:
        button = QPushButton("")
        button.setObjectName("moveStageArrow")
        button.setFixedSize(side, side)
        button.setStyleSheet(
            "QPushButton { min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;"
            " padding: 0; margin: 0; }"
        )
        button.setIcon(motion_arrow_icon(dx, dy))
        button.setIconSize(QSize(side - 6, side - 6))
        button.clicked.connect(lambda checked=False, dx=dx, dy=dy: nudge(dx, dy))
        pad.arrow_buttons[(dx, dy)] = button
        grid.addWidget(button, row, column)
    layout.addLayout(grid)
    layout.addSpacing(12)

    footer = QWidget(pad)
    footer.setObjectName("moveStageFooter")
    footer_layout = QVBoxLayout(footer)
    footer_layout.setContentsMargins(0, 0, 0, 0)
    footer_layout.setSpacing(6)
    pad.step = QComboBox()
    pad.step.setObjectName("moveStageStep")
    pad.step.setEditable(True)
    pad.step.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    pad.step.addItems(["10 μm", "50 μm", "100 μm"])
    pad.step.setCurrentText("10 μm")
    pad.step.setFixedHeight(22)
    pad.step.setStyleSheet(
        "QComboBox { min-height: 22px; max-height: 22px; padding: 0 4px; margin: 0; }"
    )
    pad.step.setToolTip("Choose a step or type a distance in μm")
    footer_layout.addWidget(pad.step)
    pad.go = QPushButton(">>")
    pad.go.setObjectName("moveStageGo")
    pad.go.setFixedHeight(22)
    pad.go.setStyleSheet(
        "QPushButton { min-height: 22px; max-height: 22px; padding: 0; margin: 0; font-size: 11px; font-weight: 600; }"
    )
    pad.go.clicked.connect(lambda: nudge(1, 0))
    footer_layout.addWidget(pad.go)
    layout.addWidget(footer)


class _SelectSitesMovePad(QFrame):
    """Move Stage pad for Select Sites. Arrows move the crosshair on this wafer."""

    def __init__(self, view: "AlignmentSiteCanvas"):
        super().__init__(view)
        self.view = view
        install_alignment_move_pad(self, self._nudge)

    def _nudge(self, dx: int, dy: int):
        step = alignment_stage_step(self.step.currentText())
        self.view.dialog.move_stage(dx * step, dy * step)


def alignment_box_for(center_x: float, center_y: float, side: float) -> tuple[int, int, int, int]:
    """Blue site boundary, centered on the wafer. Same box on every alignment page."""
    width = side * 0.60
    height = side * 0.34
    left = center_x - width / 2.0
    top = center_y - height / 2.0
    return int(left), int(top), max(1, int(width)), max(1, int(height))


class AlignmentSiteCanvas(QWidget):
    def __init__(self, dialog: SelectAlignmentSitesDialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.stage_position = (0.0, 0.0)
        self.marked_sites: list[tuple[float, float]] = []
        self.focus_offset = 0.000
        self.setMinimumSize(620, 540)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.move_pad = _SelectSitesMovePad(self)
        self.move_pad.move(6, 6)
        self.move_pad.raise_()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = self._event_position(event)
        stage_position = self._stage_from_screen(point.x(), point.y())
        if event.modifiers() & Qt.ControlModifier:
            x_value, y_value = stage_position
            stage_position = (round(x_value / 100.0) * 100.0, round(y_value / 100.0) * 100.0)
            self.dialog.note_snap()
        self.dialog._set_stage_position(*stage_position)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "move_pad"):
            self.move_pad.move(6, max(6, self.height() - self.move_pad.height() - 6))
            self.move_pad.raise_()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#858583"))

            margin = 24
            size = min(self.width() - 48, self.height() - 72)
            left = margin
            top = 16
            if self.width() > size + 48:
                left = (self.width() - size) // 2
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#666666"), 1))
            painter.drawPath(wafer_disk_with_notch(left, top, size, self.dialog.orientation.currentIndex() * 90))

            box_left, box_top, box_width, box_height = self._alignment_box_rect()
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Die Grid", "#2f4bff")), 1))
            painter.drawRect(box_left, box_top, box_width, box_height)

            def draw_square(stage_point, color: str):
                if not stage_point:
                    return
                x_screen, y_screen = self._screen_from_stage(*stage_point)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(color), 2))
                painter.drawRect(x_screen - 6, y_screen - 6, 12, 12)

            draw_square(getattr(self.dialog, "old_first_site", None), "#e10600")
            draw_square(getattr(self.dialog, "reselected_first_site", None), "#14913a")

            for index, (x_value, y_value) in enumerate(self.marked_sites, start=1):
                x_screen, y_screen = self._screen_from_stage(x_value, y_value)
                painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Site Marker", "#20b64a")), 2))
                painter.drawLine(x_screen - 9, y_screen, x_screen + 9, y_screen)
                painter.drawLine(x_screen, y_screen - 9, x_screen, y_screen + 9)
                painter.drawText(x_screen + 7, y_screen - 7, str(index))

            x_screen, y_screen = self._screen_from_stage(*self.stage_position)
            painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Crosshair", "#ff2d2d")), 1))
            painter.drawLine(x_screen - 12, y_screen, x_screen + 12, y_screen)
            painter.drawLine(x_screen, y_screen - 12, x_screen, y_screen + 12)
        finally:
            painter.end()

    def _wafer_geometry(self) -> tuple[float, float, float]:
        margin = 24
        size = min(self.width() - 48, self.height() - 72)
        left = margin if self.width() <= size + 48 else (self.width() - size) // 2
        top = 16
        return left + size / 2.0, top + size / 2.0, float(max(size, 1))

    def _field_size(self) -> tuple[float, float]:
        from ..image_display.wafer_field import wafer_field_pixmap

        field = wafer_field_pixmap()
        if field is not None and not field.isNull():
            return max(float(field.width()), 1.0), max(float(field.height()), 1.0)
        return 2400.0, 2400.0

    def _screen_from_stage(self, x_value: float, y_value: float) -> tuple[int, int]:
        center_x, center_y, side = self._wafer_geometry()
        view_x, view_y = self._stage_to_view(x_value, y_value, center_x, center_y, side)
        return int(view_x), int(view_y)

    def _stage_from_screen(self, x_screen: float, y_screen: float) -> tuple[float, float]:
        from ..stage_link import stage_from_screen

        center_x, center_y, side = self._wafer_geometry()
        radius = max(side / 2.0, 1.0)
        return stage_from_screen(x_screen, y_screen, center_x, center_y, radius)

    def alignment_box(self, center_x: float, center_y: float, side: float) -> tuple[int, int, int, int]:
        return alignment_box_for(center_x, center_y, side)

    def _alignment_box_rect(self) -> tuple[int, int, int, int]:
        return self.alignment_box(*self._wafer_geometry())

    def stage_inside_alignment_box(self, stage_x: Optional[float] = None, stage_y: Optional[float] = None) -> bool:
        center_x, center_y, side = self._wafer_geometry()
        left, top, width, height = self.alignment_box(center_x, center_y, side)
        x_value = self.stage_position[0] if stage_x is None else float(stage_x)
        y_value = self.stage_position[1] if stage_y is None else float(stage_y)
        view_x, view_y = self._stage_to_view(x_value, y_value, center_x, center_y, side)
        return left <= view_x <= left + width and top <= view_y <= top + height

    def _stage_to_view(self, stage_x: float, stage_y: float, center_x: float, center_y: float, side: float):
        from ..stage_link import screen_from_stage

        return screen_from_stage(stage_x, stage_y, center_x, center_y, side / 2.0)

    @staticmethod
    def _event_position(event):
        return event.position() if hasattr(event, "position") else event.pos()


class DerivedSiteSelectionDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        has_old_corner: bool = False,
    ):
        super().__init__(parent)
        self.has_old_corner = bool(has_old_corner)
        self.selected_choice = "Select Die Origin"
        self.apply_site_offset = False
        self.setWindowTitle("Derived Site Selection")
        self.setFixedSize(360, 310)
        self._build_ui()

    def _build_ui(self):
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
                padding: 2px 18px;
            }
            QFrame#choiceGroup {
                border: 1px solid #d8d2bc;
                background: #ece9d8;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 28, 26, 20)
        root.setSpacing(16)

        group = QFrame()
        group.setObjectName("choiceGroup")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(22, 18, 22, 16)
        title = QLabel("Choices")
        title.setStyleSheet("color: #1641d8; font-size: 13px;")
        layout.addWidget(title)

        self.old_corner = QRadioButton("Select Old Die Corner")
        self.old_corner.setEnabled(self.has_old_corner)
        self.old_corner.toggled.connect(self._refresh_site_offset)
        layout.addWidget(self.old_corner)
        self.die_origin = QRadioButton("Select Die Origin")
        self.die_origin.setChecked(True)
        self.die_origin.toggled.connect(self._refresh_site_offset)
        layout.addWidget(self.die_origin)
        self.site_offset = QCheckBox("Apply Site Offset")
        layout.addWidget(self.site_offset)
        self._refresh_site_offset()
        root.addWidget(group)

        ok = QPushButton("OK")
        ok.setFixedWidth(130)
        ok.clicked.connect(self._accept_choice)
        root.addWidget(ok, alignment=Qt.AlignCenter)

    def _accept_choice(self):
        self.selected_choice = "Select Die Origin" if self.die_origin.isChecked() else "Select Old Die Corner"
        self.apply_site_offset = self.site_offset.isChecked()
        self.accept()

    def _refresh_site_offset(self, *_args):
        enabled = self.has_old_corner and self.old_corner.isChecked()
        self.site_offset.setEnabled(enabled)
        if not enabled:
            self.site_offset.setChecked(False)


class LowMagDieCornerImageDialog(QDialog):
    def __init__(self, selection_mode: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.selection_mode = selection_mode
        self.marked_position: Optional[tuple[float, float]] = None
        self.setWindowTitle("Low Mag Die Corner Image")
        self.setFixedSize(430, 420)
        self._build_ui()
        self._refresh_status()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #e7e5d5;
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
                min-height: 22px;
                padding: 2px 10px;
            }
            QComboBox {
                background: #ffffff;
                border: 1px solid #8f8b82;
                min-height: 20px;
            }
            QFrame#statusStrip {
                background: #d5d1c7;
                border: 1px solid #aaa69c;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("Zoom:"))
        self.zoom = QComboBox()
        self.zoom.addItems(["100", "150", "200", "Fit"])
        self.zoom.setFixedWidth(66)
        toolbar.addWidget(self.zoom)
        toolbar.addStretch(1)
        root.addLayout(toolbar)

        self.image_view = LowMagDieCornerCanvas(self)
        root.addWidget(self.image_view, 1)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        buttons = QHBoxLayout()
        mark = QPushButton("Mark Site")
        mark.clicked.connect(self._mark_site)
        buttons.addWidget(mark)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self._finish)
        buttons.addWidget(self.finish_button)
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        root.addLayout(buttons)

        strip = QFrame()
        strip.setObjectName("statusStrip")
        strip.setFixedHeight(22)
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(6, 0, 6, 0)
        strip_layout.addWidget(QLabel("Use mouse or arrow keys to move the crosshair."))
        root.addWidget(strip)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Left:
            self.image_view.move_crosshair(-5, 0)
            return
        if key == Qt.Key_Right:
            self.image_view.move_crosshair(5, 0)
            return
        if key == Qt.Key_Up:
            self.image_view.move_crosshair(0, -5)
            return
        if key == Qt.Key_Down:
            self.image_view.move_crosshair(0, 5)
            return
        super().keyPressEvent(event)

    def bind_stage(self, x_value: float, y_value: float):
        self._stage_origin = (float(x_value), float(y_value))
        self.image_view.place_near_center()
        self.image_view.home_position = self.image_view.crosshair_position
        self._refresh_status()

    def follow_stage(self, x_value: float, y_value: float):
        origin = getattr(self, "_stage_origin", None)
        home = getattr(self.image_view, "home_position", None)
        if origin is None or home is None:
            return
        from ..image_display.wafer_field import UM_PER_PIXEL

        self.image_view.crosshair_position = (
            home[0] + (float(x_value) - origin[0]) / UM_PER_PIXEL,
            home[1] + (float(y_value) - origin[1]) / UM_PER_PIXEL,
        )
        self.image_view._clamp_crosshair()
        self._refresh_status(marked=self.marked_position is not None)
        self.image_view.update()

    def _mark_site(self):
        self.marked_position = self.image_view.crosshair_position
        self._refresh_status(marked=True)

    def _finish(self):
        if self.marked_position is None:
            QMessageBox.warning(self, "Low Mag Die Corner Image", "Mark the die origin site before clicking Finish.")
            return
        self.accept()

    def _refresh_status(self, marked: bool = False):
        x_value, y_value = self.image_view.crosshair_position
        prefix = "Marked" if marked else "Reselect"
        self.status_label.setText(
            f"{prefix} the die origin from the old inspection. "
            f"Crosshair X: {x_value:.0f}, Y: {y_value:.0f}"
        )


class LowMagDieCornerCanvas(QWidget):
    def __init__(self, dialog: LowMagDieCornerImageDialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.crosshair_position = (105.0, 85.0)
        self.setMinimumSize(340, 245)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def move_crosshair(self, dx: float, dy: float):
        x_value, y_value = self.crosshair_position
        self.crosshair_position = (x_value + dx, y_value + dy)
        self._clamp_crosshair()
        self.dialog._refresh_status()
        self.update()
        parent = self.dialog.parent()
        if isinstance(parent, SelectAlignmentSitesDialog):
            from ..image_display.wafer_field import UM_PER_PIXEL

            parent.move_stage(float(dx) * UM_PER_PIXEL, float(dy) * UM_PER_PIXEL)

    def place_near_center(self):
        image_rect = self._image_rect()
        self.crosshair_position = (
            image_rect.left() + image_rect.width() * 0.48,
            image_rect.top() + image_rect.height() * 0.46,
        )
        self._clamp_crosshair()
        self.update()

    def mousePressEvent(self, event):
        point = event.position() if hasattr(event, "position") else event.pos()
        self.crosshair_position = (point.x(), point.y())
        self._clamp_crosshair()
        self.dialog._refresh_status()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#e7e5d5"))
            image_rect = self._image_rect()
            painter.fillRect(image_rect, QColor("#061cff"))
            x_value, y_value = self.crosshair_position
            x_value = max(image_rect.left(), min(image_rect.right(), x_value))
            y_value = max(image_rect.top(), min(image_rect.bottom(), y_value))
            painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Crosshair", "#00e060")), 2))
            painter.drawLine(int(x_value) - 55, int(y_value), int(x_value) + 55, int(y_value))
            painter.drawLine(int(x_value), int(y_value) - 55, int(x_value), int(y_value) + 55)
        finally:
            painter.end()

    def _image_rect(self):
        image_rect = self.rect().adjusted(8, 8, -8, -8)
        image_rect.setWidth(min(180, max(1, image_rect.width())))
        image_rect.setHeight(min(160, max(1, image_rect.height())))
        return image_rect

    def _clamp_crosshair(self):
        image_rect = self._image_rect()
        x_value, y_value = self.crosshair_position
        self.crosshair_position = (
            max(image_rect.left(), min(image_rect.right(), x_value)),
            max(image_rect.top(), min(image_rect.bottom(), y_value)),
        )


class AutoSiteSelectionDialog(QDialog):
    TARGET_LOCATIONS = [
        ("low", "-71453.063", "66000.750"),
        ("low", "-64475.969", "55930.938"),
        ("high", "-71453.006", "66000.702"),
    ]

    def __init__(self, parent: Optional[QWidget] = None, embedded: bool = False):
        super().__init__(parent)
        self.embedded = bool(embedded)
        self.completion_callback = None
        self.keep_old_wafer_center = True
        self.setWindowTitle("Select Die Corner View")
        if self.embedded:
            self.setWindowFlags(Qt.Widget)
            self.setMinimumSize(720, 520)
        else:
            self.resize(1360, 760)
            self.setMinimumSize(1240, 680)
        self.corner_count = 0
        self.use_pattern_matching = True
        self.high_precision_alignment = False
        self.quality_targets = {
            metric: dict(values)
            for metric, values in DEFAULT_ALIGNMENT_QUALITY_TARGETS.items()
        }
        self.quality_candidates = []
        self.quality_result = {}
        self.selected_sites = []
        self._build_ui()
        self.quality_table.itemChanged.connect(self._quality_target_changed)
        self._refresh_step_state()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #cfcbc2;
                color: #16181c;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 11px;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #f6f3ec, stop:1 #e3dfd6);
                border: 1px solid #4a4741;
                border-radius: 2px;
                min-height: 22px;
                padding: 2px 10px;
                color: #16181c;
            }
            QPushButton:disabled, QLineEdit:disabled {
                color: #74746f;
                background: #e1ded6;
            }
            QFrame#rightPanel, QFrame#instructionPanel, QFrame#targetPanel {
                border: 1px solid #a8a49a;
                background: #e7e4dc;
            }
            QLabel[blueTitle="true"] {
                color: #2f5fb3;
                background: transparent;
            }
            QTableWidget {
                background: #ffffff;
                alternate-background-color: #f6f4ef;
                border: 1px solid #6e6b64;
                gridline-color: #d6d2c7;
            }
            QLineEdit, QComboBox, QSpinBox {
                background: #ffffff;
                border: 1px solid #5c5852;
                color: #16181c;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        body = QHBoxLayout()
        body.setSpacing(8)
        self.wafer_view = DieCornerSelectionView(self)
        if self.embedded:
            self.wafer_view.setMinimumSize(480, 360)
        body.addWidget(self.wafer_view, 1)
        self.right_panel = self._right_panel()
        body.addWidget(self.right_panel, 0)
        root.addLayout(body, 1)

        root.addWidget(self._instruction_panel())
        root.addLayout(self._footer())

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        panel.setFixedWidth(320 if self.embedded else 600)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)
        layout.addWidget(self._target_location_panel())
        self.order_panel = self._alignment_order_panel()
        if self.embedded:
            self.order_panel.hide()
        else:
            layout.addWidget(self.order_panel)
        layout.addSpacing(12)
        quality_tables = QHBoxLayout()
        quality_tables.setSpacing(10)
        target_column = QVBoxLayout()
        target_column.setSpacing(3)
        target_title = QLabel("Target Quality Scores:")
        target_title.setToolTip("Each applicable measured score must be greater than or equal to its target.")
        target_column.addWidget(target_title)
        self.quality_table = self._quality_table()
        target_column.addWidget(self.quality_table)
        quality_tables.addLayout(target_column)
        candidate_column = QVBoxLayout()
        candidate_column.setSpacing(3)
        candidate_column.addWidget(QLabel("Selected Candidate Scores"))
        self.candidate_quality_table = self._quality_table(editable=False)
        candidate_column.addWidget(self.candidate_quality_table)
        if not self.embedded:
            quality_tables.addLayout(candidate_column)
        else:
            self.candidate_quality_table.hide()
        layout.addLayout(quality_tables)
        self.quality_status = QLabel("Waiting for die-corner selection")
        self.quality_status.setWordWrap(True)
        self.quality_status.setToolTip(
            "PASS requires every applicable Correlation, Uniqueness, Sharpness, and Feature score to meet its target."
        )
        layout.addWidget(self.quality_status)
        layout.addStretch(1)
        legend_title = QLabel("Legend")
        legend_title.setAlignment(Qt.AlignCenter)
        layout.addWidget(legend_title)
        layout.addWidget(self._legend_panel())
        self.event_log = QTableWidget(2, 1)
        self.event_log.horizontalHeader().setVisible(False)
        self.event_log.verticalHeader().setVisible(False)
        self.event_log.setFixedHeight(58)
        self.event_log.setItem(0, 0, QTableWidgetItem(""))
        self.event_log.setItem(1, 0, QTableWidgetItem(""))
        layout.addWidget(self.event_log)
        return panel

    def _alignment_order_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("targetPanel")
        layout = QGridLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(5)
        layout.addWidget(QLabel("Alignment Order"), 0, 0, 1, 2)
        df = QCheckBox("DF")
        df.setChecked(True)
        layout.addWidget(df, 1, 0)
        settings = QPushButton("Settings...")
        settings.setFixedWidth(92)
        settings.clicked.connect(self._open_alignment_settings)
        layout.addWidget(settings, 1, 1)
        layout.addWidget(QLabel("Desired Candidates"), 2, 0)
        self.desired_candidates = QSpinBox()
        self.desired_candidates.setRange(1, 9)
        self.desired_candidates.setValue(3)
        self.desired_candidates.setToolTip(
            "Number of candidate target images acquired by Auto Site Selection."
        )
        self.desired_candidates.valueChanged.connect(self._desired_candidate_count_changed)
        layout.addWidget(self.desired_candidates, 2, 1)
        return panel

    def _target_location_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("targetPanel")
        layout = QGridLayout(panel)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(6)
        title = QLabel("Target Location")
        title.setProperty("blueTitle", True)
        layout.addWidget(title, 0, 0, 1, 2)
        layout.addWidget(QLabel("Low Mag"), 0, 2, 1, 2, Qt.AlignLeft)
        layout.addWidget(QLabel("X:"), 1, 0)
        self.low_x_location = self._disabled_location("")
        layout.addWidget(self.low_x_location, 1, 1)
        layout.addWidget(QLabel("Y:"), 1, 2)
        self.low_y_location = self._disabled_location("")
        layout.addWidget(self.low_y_location, 1, 3)
        layout.addWidget(QLabel("High Mag"), 2, 2, 1, 2, Qt.AlignLeft)
        layout.addWidget(QLabel("X:"), 3, 0)
        self.high_x_location = self._disabled_location("")
        layout.addWidget(self.high_x_location, 3, 1)
        layout.addWidget(QLabel("Y:"), 3, 2)
        self.high_y_location = self._disabled_location("")
        layout.addWidget(self.high_y_location, 3, 3)
        return panel

    @staticmethod
    def _disabled_location(value: str) -> QLineEdit:
        field = QLineEdit(value)
        field.setEnabled(False)
        field.setFixedWidth(54)
        return field

    def _quality_table(self, *, editable: bool = True) -> QTableWidget:
        table = QTableWidget(4, 3)
        table.setHorizontalHeaderLabels(["Align", "X Reg", "Y Reg"])
        table.setVerticalHeaderLabels(["Correlation", "Uniqueness", "Sharpness", "Feature"])
        table.setFixedHeight(112)
        table.setFixedWidth(286)
        for row in range(4):
            table.setRowHeight(row, 20)
            for column in range(3):
                item = QTableWidgetItem("")
                if not editable:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(row, column, item)
        table.setItem(0, 1, QTableWidgetItem("N/A"))
        table.setItem(0, 2, QTableWidgetItem("N/A"))
        if not editable:
            for column in (1, 2):
                item = table.item(0, column)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        else:
            for column in (1, 2):
                item = table.item(0, column)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        table.verticalHeader().setFixedWidth(92)
        for column in range(3):
            table.setColumnWidth(column, 58)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return table

    def _legend_panel(self) -> QWidget:
        panel = QWidget()
        grid = QGridLayout(panel)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(1)
        items = [
            ("#e10600", "Current Position"),
            ("#21b14a", "Single Mag Site"),
            ("#f3e27a", "Old First Site"),
            ("#168a32", "Reselected First Site"),
            ("#d8c48a", "Street Point"),
        ]
        for index, (color, text) in enumerate(items):
            marker = QLabel("")
            marker.setFixedSize(12, 12)
            marker.setStyleSheet(f"background: {color}; border: 1px solid #555555;")
            grid.addWidget(marker, index // 2, (index % 2) * 2)
            grid.addWidget(QLabel(text), index // 2, (index % 2) * 2 + 1)
        return panel

    def _instruction_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("instructionPanel")
        panel.setFixedHeight(62)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 4, 6, 4)
        self.mag_label = QLabel("DF Single Mag")
        self.mag_label.setAlignment(Qt.AlignCenter)
        self.instruction_label = QLabel("")
        self.instruction_label.setAlignment(Qt.AlignCenter)
        self.instruction_label.setWordWrap(True)
        layout.addWidget(self.mag_label)
        layout.addWidget(self.instruction_label)
        return panel

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.prev_button = QPushButton("<< Prev")
        self.prev_button.setEnabled(False)
        self.prev_button.clicked.connect(self._previous_step)
        self.mark_button = QPushButton("Mark Die Corner")
        self.mark_button.clicked.connect(self._mark_die_corner)
        mark_width = self.mark_button.fontMetrics().horizontalAdvance("Mark Die Corner") + 28
        self.mark_button.setMinimumWidth(max(148, mark_width))
        advanced = QPushButton("Advanced...")
        advanced.setToolTip("Advanced Inspection Optics Settings")
        advanced.clicked.connect(self._open_advanced_inspection_optics)
        self.next_button = QPushButton("Next >>")
        self.next_button.clicked.connect(self._next_step)
        self.finish_button = QPushButton("Finish")
        self.finish_button.setEnabled(False)
        self.finish_button.clicked.connect(self._finish_selection)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self._cancel_selection)

        for button in [self.prev_button, advanced, self.next_button, self.finish_button, cancel]:
            button.setFixedWidth(96)
        footer.addWidget(self.prev_button)
        footer.addWidget(self.mark_button)
        footer.addWidget(advanced)
        footer.addWidget(self.next_button)
        footer.addWidget(self.finish_button)
        footer.addStretch(1)
        footer.addWidget(cancel)
        return footer

    def reset_steps(self):
        self.corner_count = 0
        self.quality_result = {}
        self.quality_candidates = []
        self.wafer_view.marked_points = []
        self.wafer_view.marked_corners = 0
        self._set_selected_sites([])
        self.wafer_view.crosshair_offset = (0.0, 0.0)
        self.wafer_view.update()
        self._clear_target_quality_scores()
        self._update_target_location()
        self.event_log.setItem(0, 0, QTableWidgetItem(""))
        self.event_log.setItem(1, 0, QTableWidgetItem(""))
        self._refresh_step_state()

    def _finish_selection(self):
        if self.embedded and callable(self.completion_callback):
            self.completion_callback(self)
            return
        self.accept()

    def _cancel_selection(self):
        if self.embedded:
            parent = self.parent()
            while parent is not None and not isinstance(parent, AlignmentMenuDialog):
                parent = parent.parent()
            if parent is not None:
                parent.reject()
                return
        self.reject()

    def _mark_die_corner(self):
        if self.corner_count >= 3:
            return
        if not self.wafer_view.stage_inside_alignment_box():
            QMessageBox.warning(
                self,
                "Alignment Site Boundary",
                "Select the die corner inside the blue alignment box.",
            )
            return
        self.corner_count += 1
        self.wafer_view.record_mark()
        self.wafer_view.show_move_stage = True
        self._update_target_location()
        self.wafer_view.update()
        if self.corner_count == 1:
            self.event_log.setItem(0, 0, QTableWidgetItem("The die corner is marked."))
        elif self.corner_count == 2:
            self.event_log.setItem(
                0, 0, QTableWidgetItem("The street is marked and Select Second Die Corner view is displayed.")
            )
        else:
            self.event_log.setItem(
                1, 0, QTableWidgetItem("The second die corner is marked and Auto Site Selection begins.")
            )
            self._populate_target_quality_scores()
        self._refresh_step_state()

    def _previous_step(self):
        if self.corner_count <= 0:
            return
        self.corner_count -= 1
        self.wafer_view.undo_mark()
        self.wafer_view.show_move_stage = True
        self._clear_target_quality_scores()
        self._update_target_location()
        self.event_log.setItem(0, 0, QTableWidgetItem("Previous die corner step restored."))
        self.event_log.setItem(1, 0, QTableWidgetItem(""))
        self.wafer_view.update()
        self._refresh_step_state()

    def _open_alignment_settings(self):
        dialog = AlignmentSettingsDialog(
            self.use_pattern_matching,
            self.high_precision_alignment,
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.use_pattern_matching = dialog.use_pattern_matching
            self.high_precision_alignment = dialog.high_precision_alignment
            state = "enabled" if self.high_precision_alignment else "disabled"
            self.event_log.setItem(0, 0, QTableWidgetItem(f"High Precision Alignment {state}."))
            if self.corner_count >= 3:
                self._run_quality_selection()

    def _open_advanced_inspection_optics(self):
        dialog = AdvancedOpticsDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.event_log.setItem(0, 0, QTableWidgetItem("Advanced Inspection Optics Settings closed."))

    def _next_step(self):
        if self.corner_count < 3:
            self.event_log.setItem(0, 0, QTableWidgetItem("Mark the first corner, street corner, and second die corner before continuing."))
            return
        self.finish_button.setEnabled(True)
        self.next_button.setEnabled(False)
        self.mark_button.setEnabled(False)
        self.instruction_label.setText("Die corners selected. Click Finish to complete automatic alignment site selection.")

    def _refresh_step_state(self):
        self.prev_button.setEnabled(self.corner_count > 0)
        self.next_button.setEnabled(True)
        self.finish_button.setEnabled(False)
        self.mark_button.setEnabled(self.corner_count < 3)
        snap = "Alternatively, use CTRL+click to snap to the nearest point/corner."
        if self.corner_count == 0:
            self.setWindowTitle("Select Die Corner View")
            self.instruction_label.setText(
                "Select first die corner. 1) Use the Move Stage control to select the lower left corner of a die. "
                f"{snap} 2) Click Mark Die Corner."
            )
        elif self.corner_count == 1:
            self.setWindowTitle("Select Die Corner View")
            self.instruction_label.setText(
                "The die corner is marked. Use the Move Stage control to select the lower left corner of the die "
                "that is diagonally adjacent and to the right of the first die (down one row and one die to the right). "
                f"{snap} Then click Mark Die Corner."
            )
        elif self.corner_count == 2:
            self.setWindowTitle("Select Second Die Corner")
            self.instruction_label.setText(
                "Select second die corner. 1) Use Stage Movement Control to select the lower left corner of the die "
                "diagonally adjacent to the upper-right corner of the first die. 2) Click Mark Die Corner.\n"
                "(For derivative recipe: you can press Ctrl + Left Mouse click to snap to the nearest point/corner)"
            )
        else:
            self.setWindowTitle("Auto Site Selection")
            if self.selected_sites:
                self.instruction_label.setText(
                    "Auto Site Selection is complete. Sites 1 and 2 are selected and marked. "
                    "The run depends on the Target Quality Scores thresholds and the number of Desired Candidates. "
                    "When you are satisfied with the target site quality, click Finish. "
                    "The Alignment menu is displayed."
                )
            else:
                self.instruction_label.setText(
                    "The second die corner is marked and Auto Site Selection begins. "
                    "This depends on the Target Quality Scores thresholds and the number of Desired Candidates."
                )
            self.finish_button.setEnabled(bool(self.selected_sites))

    def _populate_target_quality_scores(self):
        self.quality_table.blockSignals(True)
        for row, metric in enumerate(ALIGNMENT_QUALITY_ROWS):
            for column, axis in enumerate(ALIGNMENT_QUALITY_COLUMNS):
                value = self.quality_targets[metric][axis]
                text = "N/A" if value is None else self._format_quality_value(metric, value)
                item = QTableWidgetItem(text)
                if value is None:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.quality_table.setItem(row, column, item)
        self.quality_table.blockSignals(False)
        self._run_quality_selection()

    def _clear_target_quality_scores(self):
        self.quality_table.blockSignals(True)
        for row in range(4):
            for column in range(3):
                self.quality_table.setItem(row, column, QTableWidgetItem(""))
        for column in (1, 2):
            item = QTableWidgetItem("N/A")
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.quality_table.setItem(0, column, item)
        self.quality_table.blockSignals(False)
        self._clear_candidate_quality_scores()

    def _quality_target_changed(self):
        if self.corner_count < 3:
            return
        targets = self._read_quality_targets()
        if targets is None:
            self.quality_status.setText("INVALID TARGET - enter a positive numeric value in every applicable cell")
            self.quality_status.setStyleSheet("color: #b42318; font-weight: 700;")
            self._set_selected_sites([])
            return
        self.quality_targets = targets
        self._run_quality_selection()

    def _desired_candidate_count_changed(self):
        if self.corner_count >= 3:
            self._run_quality_selection()

    def _read_quality_targets(self) -> Optional[dict]:
        targets = {}
        for row, metric in enumerate(ALIGNMENT_QUALITY_ROWS):
            targets[metric] = {}
            for column, axis in enumerate(ALIGNMENT_QUALITY_COLUMNS):
                if metric == "correlation" and axis != "align":
                    targets[metric][axis] = None
                    continue
                item = self.quality_table.item(row, column)
                try:
                    value = float((item.text() if item else "").replace(",", ""))
                except ValueError:
                    return None
                if value <= 0:
                    return None
                targets[metric][axis] = value
        return targets

    def _run_quality_selection(self):
        targets = self._read_quality_targets()
        if targets is None:
            return
        self.quality_targets = targets
        candidates = []
        for candidate_number in range(1, self.desired_candidates.value() + 1):
            scores = simulated_alignment_candidate_scores(
                candidate_number,
                targets,
                use_pattern_matching=self.use_pattern_matching,
                high_precision_alignment=self.high_precision_alignment,
            )
            evaluation = evaluate_alignment_quality(scores, targets)
            candidates.append(
                {
                    "candidate": candidate_number,
                    "scores": scores,
                    "evaluation": evaluation,
                }
            )
        selected = max(candidates, key=self._candidate_rank)
        self.quality_candidates = candidates
        self.quality_result = {
            "targets": {metric: dict(values) for metric, values in targets.items()},
            "desired_candidates": self.desired_candidates.value(),
            "candidates": candidates,
            "selected_candidate": selected["candidate"],
            "scores": selected["scores"],
            "evaluation": selected["evaluation"],
            "qualified": selected["evaluation"]["qualified"],
        }
        self._mark_selected_sites(selected)
        self._display_candidate_quality(selected)
        self._refresh_step_state()

    def _candidate_rank(self, candidate: dict):
        evaluation = candidate["evaluation"]
        ratios = []
        for metric in ALIGNMENT_QUALITY_ROWS:
            for axis in ALIGNMENT_QUALITY_COLUMNS:
                target = self.quality_targets[metric][axis]
                actual = candidate["scores"][metric][axis]
                if target is not None and actual is not None:
                    ratios.append(float(actual) / float(target))
        return evaluation["passed"], sum(ratios)

    def _display_candidate_quality(self, selected: dict):
        scores = selected["scores"]
        checks = selected["evaluation"]["checks"]
        for row, metric in enumerate(ALIGNMENT_QUALITY_ROWS):
            for column, axis in enumerate(ALIGNMENT_QUALITY_COLUMNS):
                value = scores[metric][axis]
                item = QTableWidgetItem(
                    "N/A" if value is None else self._format_quality_value(metric, value)
                )
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                passed = checks[metric][axis]
                if passed is not None:
                    item.setBackground(QColor("#d7ecd3" if passed else "#f1cbc6"))
                    target = self.quality_targets[metric][axis]
                    comparison = ">=" if passed else "<"
                    item.setToolTip(
                        f"Measured {self._format_quality_value(metric, value)} {comparison} "
                        f"target {self._format_quality_value(metric, target)}"
                    )
                self.candidate_quality_table.setItem(row, column, item)
        evaluation = selected["evaluation"]
        result = "PASS" if evaluation["qualified"] else "NOT QUALIFIED"
        self.quality_status.setText(
            f"Candidate {selected['candidate']} of {self.desired_candidates.value()} | "
            f"{result} - {evaluation['passed']}/{evaluation['applicable']} targets met"
        )
        self.quality_status.setStyleSheet(
            "color: #176b2c; font-weight: 700;"
            if evaluation["qualified"]
            else "color: #b42318; font-weight: 700;"
        )
        self.event_log.setItem(
            1,
            0,
            QTableWidgetItem(
                f"Candidate {selected['candidate']} selected; "
                f"{evaluation['passed']}/{evaluation['applicable']} quality targets met. "
                "Sites 1 and 2 are marked."
            ),
        )

    def _sites_for_candidate(self, candidate_number: int) -> list[tuple[float, float]]:
        """Place the two alignment sites from the marked die and the chosen candidate."""
        points = self.wafer_view.marked_points
        if len(points) >= 3:
            x1, y1 = points[0]
            x2, y2 = points[2]
            span = abs(x2 - x1) + abs(y2 - y1)
        else:
            x1 = y1 = x2 = y2 = 0.0
            span = 0.0
        if span < 50.0:
            shift = (max(1, int(candidate_number)) - 1) * 120.0
            return [(-1800.0 + shift, 1200.0), (-800.0 + shift, 1200.0)]
        dx, dy = x2 - x1, y2 - y1
        length = max((dx * dx + dy * dy) ** 0.5, 1.0)
        offset = 400.0 + (max(1, int(candidate_number)) - 1) * 80.0
        px, py = -dy / length * offset, dx / length * offset
        return [
            (x1 + dx * 0.28 + px, y1 + dy * 0.28 + py),
            (x1 + dx * 0.72 + px, y1 + dy * 0.72 + py),
        ]

    def _mark_selected_sites(self, selected: dict):
        sites = self._sites_for_candidate(selected["candidate"])
        self.quality_result["sites"] = [list(point) for point in sites]
        self._set_selected_sites(sites)

    def _set_selected_sites(self, sites):
        self.selected_sites = [tuple(point) for point in sites]
        if hasattr(self, "wafer_view"):
            self.wafer_view.selected_sites = list(self.selected_sites)
            self.wafer_view.update()

    def _clear_candidate_quality_scores(self):
        self.quality_candidates = []
        self.quality_result = {}
        self._set_selected_sites([])
        for row, metric in enumerate(ALIGNMENT_QUALITY_ROWS):
            for column, axis in enumerate(ALIGNMENT_QUALITY_COLUMNS):
                text = "N/A" if metric == "correlation" and axis != "align" else ""
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.candidate_quality_table.setItem(row, column, item)
        self.quality_status.setText("Waiting for die-corner selection")
        self.quality_status.setStyleSheet("")

    @staticmethod
    def _format_quality_value(metric: str, value: float) -> str:
        if metric == "feature":
            return f"{int(round(float(value)))}"
        return f"{float(value):.2f}"

    def overview_scores(self, mode: str = "DF") -> dict:
        scores = self.quality_result.get("scores") or {}

        def row_text(metric: str) -> str:
            values = scores.get(metric) or {}
            return " / ".join(
                "N/A" if values.get(axis) is None else self._format_quality_value(metric, values[axis])
                for axis in ALIGNMENT_QUALITY_COLUMNS
            )

        return {
            "type": mode,
            "df_scores": "Align / X Reg / Y Reg",
            "correlation": row_text("correlation"),
            "uniqueness": row_text("uniqueness"),
            "sharpness": row_text("sharpness"),
            "features": row_text("feature"),
        }

    def _update_target_location(self):
        self.low_x_location.setText("")
        self.low_y_location.setText("")
        self.high_x_location.setText("")
        self.high_y_location.setText("")
        if self.corner_count <= 0:
            return
        mag, x_value, y_value = self.TARGET_LOCATIONS[min(self.corner_count, 3) - 1]
        if mag == "low":
            self.low_x_location.setText(x_value)
            self.low_y_location.setText(y_value)
        else:
            self.high_x_location.setText(x_value)
            self.high_y_location.setText(y_value)

    def _snap_to_nearest_corner(self):
        self.event_log.setItem(0, 0, QTableWidgetItem("Ctrl+click snap applied to nearest point/corner."))


class DieCornerSelectionView(QWidget):
    WAFER_RADIUS_UM = 150000.0

    def __init__(self, dialog: Optional[AutoSiteSelectionDialog] = None):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(650, 560)
        self.marked_corners = 0
        self.marked_points = []
        self.selected_sites = []
        self.stage_x = 0.0
        self.stage_y = 0.0
        self.crosshair_offset = (0.0, 0.0)
        from ..stage_link import subscribe

        self._stage_listener = self._on_linked_stage
        subscribe(self._stage_listener)
        self.show_move_stage = True
        self.move_pad = _DieCornerMovePad(self)
        self.move_pad.show()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.LeftButton and event.modifiers() & Qt.ControlModifier:
            if self.dialog:
                self.dialog._snap_to_nearest_corner()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#858583"))

            center_x, center_y, side = self._wafer_geometry()
            wafer_rect = (
                center_x - side / 2.0,
                center_y - side / 2.0,
                side,
                side,
            )
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#666666"), 1))
            painter.drawPath(wafer_disk_with_notch(
                wafer_rect[0], wafer_rect[1], side, getattr(self, "orientation", 180)
            ))
            self._draw_wafer_center_mark(painter, center_x, center_y)
            box_left, box_top, box_width, box_height = self.alignment_box(center_x, center_y, side)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(display_colors(self, "Alignment").get("Die Grid", "#2f4bff")), 1))
            painter.drawRect(box_left, box_top, box_width, box_height)

            cursor_x, cursor_y = self.cursor_point(center_x, center_y, side)
            self._draw_corner_marker(painter, int(cursor_x), int(cursor_y), "#f05050")

            for index, point in enumerate(self.marked_points[:3]):
                mark_x, mark_y = self._stage_to_view(point[0], point[1], center_x, center_y, side)
                if index == 1:
                    self._draw_street_marker(painter, int(mark_x), int(mark_y), "#d8c48a")
                else:
                    color = "#f05050" if index == 0 else "#00b050"
                    self._draw_corner_marker(painter, int(mark_x), int(mark_y), color)

            for index, point in enumerate(getattr(self, "selected_sites", []), start=1):
                site_x, site_y = self._stage_to_view(point[0], point[1], center_x, center_y, side)
                self._draw_site_marker(painter, int(site_x), int(site_y), index)

        finally:
            painter.end()

    def _on_linked_stage(self, x_value, y_value):
        self.set_stage(x_value, y_value, notify=False)

    def set_stage(self, x_value: float, y_value: float, notify: bool = True):
        x_number = float(x_value)
        y_number = float(y_value)
        if abs(x_number - self.stage_x) < 0.0001 and abs(y_number - self.stage_y) < 0.0001:
            return
        self.stage_x = x_number
        self.stage_y = y_number
        self.update()
        callback = getattr(self.dialog, "stage_moved", None) if self.dialog is not None else None
        if notify and callable(callback):
            callback(x_number, y_number)

    def record_mark(self):
        self.marked_points.append((self.stage_x, self.stage_y))
        self.marked_corners = len(self.marked_points)
        self.update()

    @staticmethod
    def _draw_site_marker(painter: QPainter, x: int, y: int, number: int):
        painter.setPen(QPen(QColor("#21b14a"), 2))
        painter.drawLine(x - 9, y, x + 9, y)
        painter.drawLine(x, y - 9, x, y + 9)
        painter.drawText(x + 7, y - 7, str(number))

    def undo_mark(self):
        if self.marked_points:
            self.marked_points.pop()
        self.marked_corners = len(self.marked_points)
        self.update()

    def alignment_box(self, center_x: float, center_y: float, side: float):
        return alignment_box_for(center_x, center_y, side)

    def stage_inside_alignment_box(self, stage_x: Optional[float] = None, stage_y: Optional[float] = None) -> bool:
        center_x, center_y, side = self._wafer_geometry()
        left, top, width, height = self.alignment_box(center_x, center_y, side)
        x_value, y_value = self._stage_to_view(
            self.stage_x if stage_x is None else stage_x,
            self.stage_y if stage_y is None else stage_y,
            center_x,
            center_y,
            side,
        )
        return left <= x_value <= left + width and top <= y_value <= top + height

    def _view_to_stage(self, view_x: float, view_y: float, center_x: float, center_y: float, side: float):
        from ..stage_link import stage_from_screen

        return stage_from_screen(view_x, view_y, center_x, center_y, side / 2.0)

    def die_frame_for(self, center_x: float, center_y: float, side: float):
        if len(self.marked_points) < 3:
            return None
        x1, y1 = self._stage_to_view(self.marked_points[0][0], self.marked_points[0][1], center_x, center_y, side)
        x2, y2 = self._stage_to_view(self.marked_points[2][0], self.marked_points[2][1], center_x, center_y, side)
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        if right - left < 2 or bottom - top < 2:
            return None
        return int(left), int(top), int(right - left), int(bottom - top)

    def cursor_point(self, center_x: float, center_y: float, side: float):
        return self._stage_to_view(self.stage_x, self.stage_y, center_x, center_y, side)

    def _wafer_geometry(self):
        pad = getattr(self, "move_pad", None)
        pad_span = (pad.width() + 18) if pad is not None else 18
        bounds = self.rect().adjusted(pad_span, 10, -12, -10)
        if bounds.width() < 80 or bounds.height() < 80:
            bounds = self.rect().adjusted(8, 8, -8, -8)
        side = float(min(bounds.width(), bounds.height()))
        center_x = bounds.x() + bounds.width() / 2.0
        center_y = bounds.y() + bounds.height() / 2.0
        return center_x, center_y, side

    def _stage_to_view(self, stage_x: float, stage_y: float, center_x: float, center_y: float, side: float):
        """Place a stage point on the wafer circle in the same microns as Camera Image."""
        from ..stage_link import screen_from_stage

        return screen_from_stage(stage_x, stage_y, center_x, center_y, side / 2.0)

    @staticmethod
    def _draw_wafer_center_mark(painter: QPainter, center_x: float, center_y: float):
        painter.setPen(QPen(QColor("#e10600"), 2))
        painter.drawLine(int(center_x) - 11, int(center_y), int(center_x) + 11, int(center_y))
        painter.setPen(QPen(QColor("#21b14a"), 2))
        painter.drawLine(int(center_x), int(center_y) - 11, int(center_x), int(center_y) + 11)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        pad = getattr(self, "move_pad", None)
        if pad is not None:
            pad.move(8, max(8, self.height() - pad.height() - 8))
            pad.raise_()

    @staticmethod
    def _die_rect(center_x: int, center_y: int, wafer_side: int):
        width = int(wafer_side * 0.72)
        height = int(wafer_side * 0.36)
        return center_x - width // 2, center_y - height // 2, width, height

    @staticmethod
    def _draw_corner_marker(painter: QPainter, x: int, y: int, color: str):
        painter.setPen(QPen(QColor(color), 2))
        painter.drawLine(x - 8, y, x + 8, y)
        painter.drawLine(x, y - 8, x, y + 8)

    @staticmethod
    def _draw_street_marker(painter: QPainter, x: int, y: int, color: str):
        painter.setPen(QPen(QColor(color), 2))
        painter.drawLine(x - 10, y, x + 10, y)
        painter.drawLine(x, y - 10, x, y + 10)
        painter.drawLine(x - 10, y + 10, x + 10, y + 10)

class _DieCornerMovePad(QFrame):
    """Move Stage pad for die-corner selection. Arrows match Camera Image."""

    def __init__(self, view: DieCornerSelectionView):
        super().__init__(view)
        self.view = view
        install_alignment_move_pad(self, self._nudge)

    def _nudge(self, dx: int, dy: int):
        step = alignment_stage_step(self.step.currentText())
        self.view.set_stage(self.view.stage_x + dx * step, self.view.stage_y + dy * step)

from __future__ import annotations

from copy import deepcopy
from typing import Optional

from ..image_display.dialog import AdvancedOpticsDialog, ImageDisplayWindow, SIMULATED_ALIGNMENT_IMAGES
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
from ...widgets import ClassicButton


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
        self.alignment_failed = bool(self.alignment_state.pop("_alignment_failed", False))
        self.registration_failed = bool(self.alignment_state.pop("_registration_failed", False))
        self.temporary_alignment_enabled = bool(
            self.alignment_state.pop("_temporary_alignment_enabled", False)
        )
        self.orientation = str(self.alignment_state.pop("_orientation", "180"))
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
        for button in (
            self.image_display_button,
            self.set_optics_button,
            self.qualify_button,
            self.manual_button,
        ):
            button.hide()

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

    def _alignment_menu(self) -> QMenuBar:
        menu = QMenuBar(self)
        view_menu = menu.addMenu("View")
        view_menu.addAction("Image Display", self._show_image_display_window)
        return menu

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
        finally:
            self._syncing_stage = False

    def _has_alignment_sites(self) -> bool:
        return bool(
            self.alignment_state.get("sites_defined")
            or (self.alignment_result and self.alignment_result.get("sites_defined"))
        )

    def _refresh_action_states(self):
        has_sites = self._has_alignment_sites()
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
            pixel_size = "SL610"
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
        self.alignment_result = dict(self.alignment_state)
        self.alignment_result.update({
            "sites_defined": True,
            "mode": "DF",
            "method": "Automatic",
            "qualified": qualified,
            "status": "Qualified" if qualified else "Nonoptimal",
            "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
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
                background: #e7e3d4;
                border: 1px solid #111111;
            }
            QPushButton#alignmentRailButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #ffffff, stop:1 #d9d5c8);
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #6e6a62;
                border-bottom: 1px solid #6e6a62;
                color: #111111;
                font-size: 11px;
                padding: 4px 6px;
            }
            QPushButton#alignmentRailButton:hover {
                border-color: #2f5fb3;
            }
            QPushButton#alignmentRailButton:pressed {
                background: #d0ccc0;
            }
            """
        )
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(10, 14, 10, 14)
        layout.setSpacing(18)
        self.auto_site_button = QPushButton("Auto Site\nSelection")
        self.auto_site_button.clicked.connect(self._open_auto_site_selection)
        self.select_sites_button = QPushButton("Select Sites")
        self.select_sites_button.clicked.connect(self._open_select_sites)
        self.align_wafer_button = QPushButton("Align Wafer")
        self.align_wafer_button.clicked.connect(self._align_wafer)
        for button in (self.auto_site_button, self.select_sites_button, self.align_wafer_button):
            button.setObjectName("alignmentRailButton")
            button.setFixedHeight(48)
            layout.addWidget(button)
        layout.addStretch(1)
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
                    "mode": dialog.selected_mode,
                    "method": "Interactive",
                    "site_coordinates": [list(point) for point in sites.marked_sites],
                    "site_images": list(sites.site_images),
                    "alignment_site_images": [
                        dict(record) for record in sites.saved_site_images if record
                    ],
                    "high_precision": sites.high_precision_alignment,
                    "bf_dual_magnification": sites.bf_dual_magnification,
                }
                if self.is_derivative:
                    derived = DerivedSiteSelectionDialog(
                        self,
                        has_old_corner=self._has_alignment_sites(),
                    )
                    derived_result = derived.exec() if hasattr(derived, "exec") else derived.exec_()
                    if derived_result != QDialog.Accepted:
                        self.alignment_result = None
                        self._set_alignment_status("Derivative reference selection cancelled")
                        self._refresh_action_states()
                        return
                    corner = LowMagDieCornerImageDialog(derived.selected_choice, self)
                    corner_result = corner.exec() if hasattr(corner, "exec") else corner.exec_()
                    if corner_result != QDialog.Accepted:
                        self.alignment_result = None
                        self._set_alignment_status("Derivative origin reselection cancelled")
                        self._refresh_action_states()
                        return
                    self.alignment_result["derivative_origin_reselected"] = True
                    self.alignment_result["derivative_reference"] = derived.selected_choice
                    self.alignment_result["apply_site_offset"] = derived.apply_site_offset
                    self._set_alignment_status(
                        f"Derivative site selected ({dialog.selected_mode})"
                    )
                else:
                    self._set_alignment_status(f"Sites aligned ({dialog.selected_mode})")
                self._refresh_action_states()
                self.accept()
            else:
                self._set_alignment_status(f"Select Sites ready ({dialog.selected_mode})")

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
        if result == QDialog.Accepted:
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
            data_state = "new data retained" if keep_new_data == QMessageBox.Yes else "new data discarded"
            self._set_alignment_status(
                f"Qualified using {optics_source} {suffix}, {data_state}"
            )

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

        manual = QMessageBox.question(
            self,
            "Registration Failed",
            "Registration part of the alignment process failed.\n"
            "Do you want to ignore it by manually selecting the die corner?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if manual != QMessageBox.Yes:
            self._set_alignment_status("Registration failed")
            return
        corner = LowMagDieCornerImageDialog("Select Die Origin", self)
        corner.setWindowTitle("Manual Wafer Registration - Select Die Origin")
        corner_result = corner.exec() if hasattr(corner, "exec") else corner.exec_()
        if corner_result == QDialog.Accepted:
            self.alignment_result = dict(self.alignment_result or self.alignment_state)
            self.alignment_result.update(
                {
                    "aligned": True,
                    "manual_registration": True,
                    "last_result": "Registration completed by manual die-origin selection",
                }
            )
            self._set_alignment_status("Manual registration complete")
            self._refresh_action_states()
            self.accept()

    def _set_optics_and_retrain(self):
        if not self._has_alignment_sites():
            QMessageBox.warning(
                self,
                "Set Optics and Retrain",
                "Define alignment sites before changing and retraining alignment optics.",
            )
            return
        dialog = AlignmentParametersDialog(self.alignment_state.get("mode", "DF"), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.alignment_result = dict(self.alignment_result or self.alignment_state)
            self.alignment_result.update({"optics_retrained": True, "sites_defined": True})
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
        available = self.alignment_state.get("sites_defined") or (
            self.alignment_result and self.alignment_result.get("sites_defined")
        )
        if not available:
            QMessageBox.warning(
                self,
                "Manual Alignment",
                "Manual alignment requires a saved recipe with stored alignment data.",
            )
            return
        proceed = QMessageBox.question(
            self,
            "Manual Alignment Alert",
            "The selected manual alignment sites will not be saved to the inspection file.\n\n"
            "Continue with manual alignment?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if proceed != QMessageBox.Yes:
            return
        stored_sites = self.alignment_state.get("site_coordinates")
        if not stored_sites:
            stored_sites = [[-1800.0, 1200.0], [-800.0, 1200.0]]
        dialog = SelectAlignmentSitesDialog(
            self.alignment_state.get("mode", "DF"),
            self,
            existing_sites=stored_sites,
            existing_images=self.alignment_state.get("site_images"),
        )
        dialog.setWindowTitle("Manual Wafer Alignment")
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        use_temporary_alignment = False
        if self.registration_failed and self.temporary_alignment_enabled:
            temporary = QMessageBox.question(
                self,
                "Temporary Alignment",
                "Use these manual alignment parameters for the remaining wafers in the lot?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            use_temporary_alignment = temporary == QMessageBox.Yes
        self.alignment_result = dict(self.alignment_result or self.alignment_state)
        self.alignment_result.update(
            {
                "sites_defined": True,
                "aligned": True,
                "method": "Manual",
                "site_coordinates": [list(point) for point in dialog.marked_sites],
                "site_images": list(dialog.site_images),
                "temporary_alignment": use_temporary_alignment,
            }
        )
        self._set_alignment_status("Manual alignment complete")
        self._refresh_action_states()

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
            self.accept()


class AlignmentParametersDialog(QDialog):
    def __init__(
        self,
        mode: str = "DF",
        parent: Optional[QWidget] = None,
        test_optics_defined: bool = False,
    ):
        super().__init__(parent)
        self.mode = mode
        self.test_optics_defined = test_optics_defined
        self.setWindowTitle("Alignment Parameters")
        self.setFixedSize(520, 400)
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
        root.setContentsMargins(70, 28, 70, 28)
        root.setSpacing(18)

        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self._optics_group())
        row.addWidget(self._optics_used_group())
        root.addLayout(row)
        root.addStretch(1)

        footer = QHBoxLayout()
        ok = QPushButton("OK")
        ok.setFixedWidth(112)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(112)
        cancel.clicked.connect(self.reject)
        footer.addStretch(1)
        footer.addWidget(ok)
        footer.addSpacing(54)
        footer.addWidget(cancel)
        footer.addStretch(1)
        root.addLayout(footer)

    def _optics_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedSize(215, 255)
        title = QLabel("Optics")
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.move(12, -1)

        layout = QVBoxLayout(group)
        layout.setContentsMargins(18, 20, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Pixel Size"))
        pixel = QComboBox()
        pixel.addItems(["SL610", "SL8685", "SL8686"])
        pixel.setFixedWidth(170)
        layout.addWidget(pixel)
        layout.addSpacing(8)

        layout.addWidget(QLabel("Channel Used\nfor Alignment:"))
        channel = QComboBox()
        channel.addItems(["3 (Center)", "1 (Left)", "2 (Right)"])
        channel.setFixedWidth(170)
        layout.addWidget(channel)
        layout.addSpacing(8)

        advanced = QPushButton("Advanced Optics...")
        advanced.setFixedWidth(170)
        advanced.clicked.connect(self._open_advanced_optics)
        layout.addWidget(advanced)
        layout.addStretch(1)
        return group

    def _optics_used_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedSize(165, 140)
        title = QLabel("Optics to be used")
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.move(12, -1)

        layout = QVBoxLayout(group)
        layout.setContentsMargins(18, 18, 10, 12)
        user_defined = QRadioButton("User defined")
        user_defined.setChecked(True)
        layout.addWidget(user_defined)
        production = QRadioButton("Primary\nProduction\nTest's")
        production.setEnabled(self.test_optics_defined)
        self.production_optics = production
        layout.addWidget(production)
        layout.addStretch(1)
        return group

    def _open_advanced_optics(self):
        dialog = AdvancedOpticsDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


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
        self.pixel_size.addItems(["SL610", "SL8685", "SL8686"])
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
        dialog = AdvancedOpticsDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _accept_parameters(self):
        self.keep_old_wafer_center = self.keep_center.isChecked()
        self.use_primary_production_test = self.production_optics.isChecked()
        self.accept()


class BFAlignmentParametersDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("BF Alignment Parameters")
        self.setFixedSize(430, 500)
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
        root.setContentsMargins(18, 28, 18, 18)
        root.setSpacing(12)

        root.addWidget(self._alignment_type_group())
        optics_row = QHBoxLayout()
        optics_row.setSpacing(28)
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

    def _alignment_type_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedHeight(92)
        title = QLabel("Alignment Type")
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.move(12, -1)

        layout = QVBoxLayout(group)
        layout.setContentsMargins(18, 18, 12, 10)
        self.dual_mag = QRadioButton("Standard Dual Magnification (low/high)")
        self.dual_mag.setChecked(True)
        self.single_mag = QRadioButton("Single Magnification (low=high)")
        self.dual_mag.toggled.connect(self._update_magnification_mode)
        layout.addWidget(self.dual_mag)
        layout.addWidget(self.single_mag)
        return group

    def _optics_group(self, title_text: str, pixel_size: str) -> QFrame:
        group = QFrame()
        group.setObjectName("parameterGroup")
        group.setFixedSize(170, 220)
        title = QLabel(title_text)
        title.setObjectName("groupTitle")
        title.setParent(group)
        title.move(12, -1)

        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 18, 14, 12)
        layout.setSpacing(5)

        layout.addWidget(QLabel("Imaging Mode"))
        imaging = QComboBox()
        imaging.addItem("BrightField")
        imaging.setEnabled(False)
        layout.addWidget(imaging)

        layout.addWidget(QLabel("Pixel Size"))
        pixel = QComboBox()
        pixel.addItems([pixel_size, "0.500 (20X)", "0.100 (100X)"])
        layout.addWidget(pixel)

        layout.addWidget(QLabel("Focus Offset"))
        focus = QDoubleSpinBox()
        focus.setDecimals(3)
        focus.setRange(-50.0, 50.0)
        focus.setSingleStep(0.001)
        focus.setValue(0.000)
        focus.setSuffix(" um")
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
        self.pixel_size.addItems(["SL610", "SL8685", "SL8686"])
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
        dialog = AdvancedOpticsDialog(self, state=self.advanced_optics_state)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.result_settings:
            return
        self.advanced_optics_state = dict(dialog.result_settings)
        self.user_defined.setChecked(True)
        pixel_size = (dialog.result_settings.get("current") or {}).get("pixel_size")
        if pixel_size and self.pixel_size.findText(str(pixel_size)) >= 0:
            self.pixel_size.setCurrentText(str(pixel_size))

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
            painter.fillRect(self.rect(), QColor("#2f6b5c"))
            width = max(self.width(), 1)
            height = max(self.height(), 1)
            for index in range(520):
                x = (index * 37 + 11) % width
                y = (index * 19 + 7) % height
                shade = 70 + (index * 17) % 50
                painter.setPen(QPen(QColor(shade, shade + 18, shade), 1))
                painter.drawPoint(x, y)
            cross_x = int(width * 0.47)
            cross_y = int(height * 0.56)
            painter.setPen(QPen(QColor("#d51010"), 2))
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
    ):
        super().__init__(parent)
        self.mode = mode
        self.bf_dual_magnification = bool(bf_dual_magnification) if mode == "BF" else False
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
        self.setWindowTitle("Select Alignment Sites")
        self.resize(1820, 780)
        self.setMinimumSize(1400, 680)
        self._build_ui()
        self._load_existing_sites()
        self._refresh_state()

    def _load_existing_sites(self):
        self.wafer_view.marked_sites = list(self.marked_sites)
        for row, (x_value, y_value) in enumerate(self.marked_sites):
            self.site_table.setItem(row, 1, QTableWidgetItem(f"{x_value:.3f}"))
            self.site_table.setItem(row, 2, QTableWidgetItem(f"{y_value:.3f}"))
            self.site_table.setItem(row, 3, QTableWidgetItem(self.site_images[row]))
            self.quality_table.setItem(row, 1, QTableWidgetItem(f"{x_value:.1f}"))
            self.quality_table.setItem(row, 2, QTableWidgetItem(f"{y_value:.1f}"))
        if self.marked_sites:
            self.wafer_view.stage_position = self.marked_sites[0]
        self._sync_image_display_from_stage()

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
            QFrame#rightPanel, QFrame#bottomPanel {
                border: 1px solid #b8b3a5;
                background: #ece9d8;
            }
            QTableWidget {
                background: #fbfaf0;
                gridline-color: #bdb8aa;
            }
            QDoubleSpinBox, QComboBox {
                background: #ffffff;
                border: 1px solid #8f8b82;
                min-height: 20px;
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
        content.addWidget(self._right_panel())

        self.image_display = ImageDisplayWindow(
            self.workspace_splitter,
            embedded=True,
            alignment_mode=self.mode,
        )
        self.image_display.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.image_display.current_image.currentTextChanged.connect(
            self._image_display_selection_changed
        )
        self.image_display.x_edit.textChanged.connect(self._sync_stage_from_image_display)
        self.image_display.y_edit.textChanged.connect(self._sync_stage_from_image_display)
        if self.image_display.current_image.findText(self.current_simulated_image) >= 0:
            self.image_display.current_image.setCurrentText(self.current_simulated_image)

        self.workspace_splitter.addWidget(selection_workspace)
        self.workspace_splitter.addWidget(self.image_display)
        self.workspace_splitter.setStretchFactor(0, 1)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes([900, 900])
        root.addWidget(self.workspace_splitter, 1)

        bottom = QFrame()
        bottom.setObjectName("bottomPanel")
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(8, 4, 8, 4)
        bottom_layout.setSpacing(4)
        self.cursor_label = QLabel()
        bottom_layout.addWidget(self.cursor_label)
        self.instruction_label = QLabel()
        self.instruction_label.setWordWrap(True)
        bottom_layout.addWidget(self.instruction_label)
        root.addWidget(bottom)

        footer = QHBoxLayout()
        self.prev_button = QPushButton("<< Prev")
        self.prev_button.clicked.connect(self._prev_site)
        footer.addWidget(self.prev_button)
        self.mark_button = QPushButton("Mark Site >>")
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
        footer.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        panel.setFixedWidth(250)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        layout.addWidget(self._select_sites_orientation_group())
        layout.addWidget(self._alignment_guidelines())

        title = QLabel("Site Coordinates")
        title.setStyleSheet("color: #1641d8;")
        layout.addWidget(title)
        self.site_table = QTableWidget(2, 4)
        self.site_table.setHorizontalHeaderLabels(["Site", "X", "Y", "Image"])
        self.site_table.verticalHeader().setVisible(False)
        self.site_table.setFixedHeight(92)
        for row in range(2):
            self.site_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            for column in range(1, 4):
                self.site_table.setItem(row, column, QTableWidgetItem(""))
        self.site_table.cellClicked.connect(self._select_site_table_row)
        layout.addWidget(self.site_table)

        focus_title = QLabel("Focus Offset")
        focus_title.setStyleSheet("color: #1641d8;")
        layout.addWidget(focus_title)
        focus_row = QHBoxLayout()
        self.focus_spin = QDoubleSpinBox()
        self.focus_spin.setDecimals(3)
        self.focus_spin.setRange(-5.000, 5.000)
        self.focus_spin.setSingleStep(0.001)
        self.focus_spin.setSuffix(" um")
        self.focus_spin.valueChanged.connect(self._set_focus_from_spin)
        focus_row.addWidget(self.focus_spin)
        focus_button = QPushButton("Focus Offset")
        focus_button.clicked.connect(lambda: self.focus_spin.setFocus())
        focus_row.addWidget(focus_button)
        layout.addLayout(focus_row)

        self.sim_image_label = QLabel()
        self.sim_image_label.setWordWrap(True)
        layout.addWidget(self.sim_image_label)
        generate_image = QPushButton("Acquire Sim Image")
        generate_image.clicked.connect(self._generate_simulated_image)
        layout.addWidget(generate_image)

        quality = QLabel("Alignment Quality")
        quality.setStyleSheet("color: #1641d8;")
        layout.addWidget(quality)
        self.quality_table = QTableWidget(3, 3)
        self.quality_table.setHorizontalHeaderLabels(["Site", "X", "Y"])
        self.quality_table.verticalHeader().setVisible(False)
        self.quality_table.setFixedHeight(96)
        for row, label in enumerate(["First", "Second", "Result"]):
            self.quality_table.setItem(row, 0, QTableWidgetItem(label))
            self.quality_table.setItem(row, 1, QTableWidgetItem(""))
            self.quality_table.setItem(row, 2, QTableWidgetItem(""))
        layout.addWidget(self.quality_table)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        layout.addStretch(1)

        legend = QLabel(
            "<span style='color:#ff2d2d'>□</span> Current Position<br>"
            "<span style='color:#20b64a'>□</span> Marked Site<br>"
            "<span style='color:#6266ff'>□</span> Alignment Box"
        )
        layout.addWidget(legend)
        return panel

    def _select_sites_orientation_group(self) -> QFrame:
        group = QFrame()
        group.setObjectName("rightPanel")
        layout = QGridLayout(group)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setHorizontalSpacing(4)
        layout.setVerticalSpacing(4)

        title = QLabel("Orientation")
        title.setStyleSheet("color: #111111; font-weight: 600;")
        layout.addWidget(title, 0, 0, 1, 4)

        layout.addWidget(QLabel("Edit/Define Orientation:"), 1, 0, 1, 2)
        orientation = QComboBox()
        orientation.addItems(["Down (180 deg.)"])
        orientation.setEnabled(False)
        layout.addWidget(orientation, 1, 2, 1, 2)

        same = QRadioButton("Same as First Test")
        same.setChecked(True)
        layout.addWidget(same, 2, 0, 1, 4)
        down = QRadioButton("Down (180 deg.)")
        down.setEnabled(False)
        layout.addWidget(down, 3, 0, 1, 4)

        orientations = [("Up:", "Undefined"), ("Right:", "Undefined"), ("Down:", "Valid"), ("Left:", "Undefined")]
        for index, (label, state) in enumerate(orientations):
            row = 4 + index // 2
            column = (index % 2) * 2
            check = QCheckBox(label)
            layout.addWidget(check, row, column)
            state_button = QPushButton(state)
            state_button.setFixedWidth(72)
            state_button.setEnabled(False)
            layout.addWidget(state_button, row, column + 1)

        delete_alignment = QPushButton("Delete Alignment")
        delete_alignment.setEnabled(False)
        layout.addWidget(delete_alignment, 6, 0, 1, 2)
        settings = QPushButton("Settings...")
        settings.clicked.connect(self._open_alignment_settings)
        layout.addWidget(settings, 6, 2, 1, 2)

        self.high_precision_status = QLabel("High Precision Alignment: Off")
        self.high_precision_status.setStyleSheet("color: #1641d8;")
        layout.addWidget(self.high_precision_status, 7, 0, 1, 4)
        return group

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_F7:
            self._adjust_focus(-0.001)
            return
        if key == Qt.Key_F8:
            self._adjust_focus(0.001)
            return
        if key == Qt.Key_Left:
            self.move_stage(-100, 0)
            return
        if key == Qt.Key_Right:
            self.move_stage(100, 0)
            return
        if key == Qt.Key_Up:
            self.move_stage(0, 100)
            return
        if key == Qt.Key_Down:
            self.move_stage(0, -100)
            return
        super().keyPressEvent(event)

    def move_stage(self, dx: float, dy: float):
        x_value, y_value = self.wafer_view.stage_position
        self._set_stage_position(x_value + dx, y_value + dy)

    def _set_stage_position(
        self,
        x_value: float,
        y_value: float,
        *,
        sync_image_display: bool = True,
    ):
        self.wafer_view.stage_position = (float(x_value), float(y_value))
        if sync_image_display:
            self._sync_image_display_from_stage()
        self.wafer_view.update()
        self._refresh_state()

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
        acquire = QPushButton("Acquire Inspection Image")
        acquire.clicked.connect(self._acquire_inspection_image)
        layout.addWidget(acquire)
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
            self.image_display.viewport.setFocus()
            self.image_display.viewport.update()
        self.instruction_label.setText(
            "Inspection image acquired. Confirm the site is unique in Darkfield before marking it."
            if self.mode != "BF"
            else "Inspection image acquired. Confirm the site has a unique pattern before marking it."
        )

    def _mark_site(self):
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
                    "The second alignment site must be at least 200 um to the right of the first site.",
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
        self.quality_table.setItem(row, 1, QTableWidgetItem(f"{x_value:.1f}"))
        self.quality_table.setItem(row, 2, QTableWidgetItem(f"{y_value:.1f}"))
        self.quality_table.setItem(2, 1, QTableWidgetItem(""))
        self.quality_table.setItem(2, 2, QTableWidgetItem(""))
        self._advance_simulated_image()
        self._refresh_state()
        self.wafer_view.update()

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
        self.quality_table.setItem(2, 1, QTableWidgetItem("Scanned"))
        result = "High Precision" if self.high_precision_alignment else "Complete"
        self.quality_table.setItem(2, 2, QTableWidgetItem(result))
        suffix = " using High Precision Alignment" if self.high_precision_alignment else ""
        self.status_label.setText(f"Wafer scanned. Alignment completed{suffix} and site coordinates/images recorded.")
        self._refresh_state()
        self.wafer_view.update()

    def _finish_sites(self):
        if len(self.marked_sites) < 2:
            QMessageBox.warning(self, "Select Alignment Sites", "Mark both alignment sites before clicking Finish.")
            return
        if not self._has_valid_second_site():
            return
        if not self.aligned:
            self._align_sites()
        self.accept()

    def _has_valid_second_site(self) -> bool:
        first_x, first_y = self.marked_sites[0]
        second_x, second_y = self.marked_sites[1]
        if second_x - first_x < 200:
            QMessageBox.warning(
                self,
                "Alignment Site Limit",
                "Alignment site #2 must remain at least 200 um to the right of site #1.",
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

    @staticmethod
    def _inside_alignment_box(x_value: float, y_value: float) -> bool:
        return -5000.0 <= x_value <= 5000.0 and -5000.0 <= y_value <= 5000.0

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
            state = "On" if self.high_precision_alignment else "Off"
            self.high_precision_status.setText(f"High Precision Alignment: {state}")
            self.status_label.setText(f"High Precision Alignment {state.lower()}.")

    def _open_image_display(self):
        sizes = self.workspace_splitter.sizes()
        if len(sizes) == 2 and sizes[1] < 500:
            total = max(sum(sizes), 1400)
            self.workspace_splitter.setSizes([total // 2, total - total // 2])
        self.image_display.viewport.setFocus()
        self.image_display.viewport.update()
        self.status_label.setText("Image Display active in the right workspace.")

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

    def _refresh_state(self):
        x_value, y_value = self.wafer_view.stage_position
        self.cursor_label.setText(
            f"Cursor X: {x_value:.3f} um    Cursor Y: {y_value:.3f} um    Focus Offset: {self.focus_offset:.3f} um"
        )
        self.sim_image_label.setText(f"Current Image: {self.current_simulated_image}")
        self.site_table.selectRow(self.current_site_index)
        if self.aligned:
            instruction = "Alignment completed. Click Finish to return to the Alignment menu."
        elif self.current_site_index == 0 and len(self.marked_sites) == 0:
            instruction = (
                "Select alignment site #1 inside the blue alignment box. Move the stage/crosshair, "
                "then click Mark Site."
            )
            self.status_label.setText("Select alignment site #1.")
        elif self.current_site_index == 0:
            instruction = (
                "Alignment site #1 is selected. Click Next to keep it, or move the stage and click Mark Site "
                "to reselect/adjust this site."
            )
            self.status_label.setText("Review or adjust alignment site #1.")
        elif len(self.marked_sites) < 2:
            instruction = (
                "Select alignment site #2 on the same high contrast area of an adjacent die at least 200 um "
                "to the right of site #1, then click Mark Site."
            )
            self.status_label.setText("Select alignment site #2.")
        else:
            instruction = (
                "Alignment site #2 is selected. Click Finish to proceed beyond site #2, click Align to scan now, "
                "or click Prev to reselect a previous site."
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


class AlignmentSiteCanvas(QWidget):
    def __init__(self, dialog: SelectAlignmentSitesDialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.stage_position = (-1800.0, 1200.0)
        self.marked_sites: list[tuple[float, float]] = []
        self.focus_offset = 0.000
        self.setMinimumSize(620, 540)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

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
            wafer_rect = (left, top, size, size)
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#666666"), 1))
            painter.drawEllipse(*wafer_rect)

            box_left = left + int(size * 0.20)
            box_top = top + int(size * 0.30)
            box_width = int(size * 0.60)
            box_height = int(size * 0.34)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#6266ff"), 1))
            painter.drawRect(box_left, box_top, box_width, box_height)

            painter.setPen(QPen(QColor("#c9c9c9"), 1, Qt.DotLine))
            for index in range(1, 12):
                x_line = box_left + index * box_width // 12
                y_line = box_top + index * box_height // 12
                painter.drawLine(x_line, box_top, x_line, box_top + box_height)
                painter.drawLine(box_left, y_line, box_left + box_width, y_line)

            for index, (x_value, y_value) in enumerate(self.marked_sites, start=1):
                x_screen, y_screen = self._screen_from_stage(x_value, y_value)
                painter.setPen(QPen(QColor("#20b64a"), 2))
                painter.drawLine(x_screen - 9, y_screen, x_screen + 9, y_screen)
                painter.drawLine(x_screen, y_screen - 9, x_screen, y_screen + 9)
                painter.drawText(x_screen + 7, y_screen - 7, str(index))

            x_screen, y_screen = self._screen_from_stage(*self.stage_position)
            painter.setPen(QPen(QColor("#ff2d2d"), 1))
            painter.drawLine(x_screen - 12, y_screen, x_screen + 12, y_screen)
            painter.drawLine(x_screen, y_screen - 12, x_screen, y_screen + 12)
            painter.setPen(QPen(QColor("#111111"), 1))
            if self.dialog.mode == "BF" and self.dialog.bf_dual_magnification:
                imaging_label = "BF Standard Dual Magnification (Low/High)"
            else:
                imaging_label = f"{self.dialog.mode} Single Magnification"
            painter.drawText(left, top + size + 22, imaging_label)
            painter.drawText(left, top + size + 40, "Blue box marks valid alignment target area. Ctrl+click snaps to nearest point/corner.")
        finally:
            painter.end()

    def _screen_from_stage(self, x_value: float, y_value: float) -> tuple[int, int]:
        margin = 24
        size = min(self.width() - 48, self.height() - 72)
        left = margin if self.width() <= size + 48 else (self.width() - size) // 2
        top = 16
        box_left = left + int(size * 0.20)
        box_top = top + int(size * 0.30)
        box_width = int(size * 0.60)
        box_height = int(size * 0.34)
        x_screen = box_left + int((x_value + 5000.0) / 10000.0 * box_width)
        y_screen = box_top + int((5000.0 - y_value) / 10000.0 * box_height)
        return x_screen, y_screen

    def _stage_from_screen(self, x_screen: float, y_screen: float) -> tuple[float, float]:
        margin = 24
        size = min(self.width() - 48, self.height() - 72)
        left = margin if self.width() <= size + 48 else (self.width() - size) // 2
        top = 16
        box_left = left + int(size * 0.20)
        box_top = top + int(size * 0.30)
        box_width = int(size * 0.60)
        box_height = int(size * 0.34)
        x_clamped = max(box_left, min(box_left + box_width, x_screen))
        y_clamped = max(box_top, min(box_top + box_height, y_screen))
        x_value = ((x_clamped - box_left) / box_width) * 10000.0 - 5000.0
        y_value = 5000.0 - ((y_clamped - box_top) / box_height) * 10000.0
        return x_value, y_value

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
        zoom = QComboBox()
        zoom.addItems(["100", "150", "200", "Fit"])
        zoom.setFixedWidth(66)
        toolbar.addWidget(zoom)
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
            image_rect = self.rect().adjusted(0, 0, -4, -44)
            image_rect.setWidth(min(180, image_rect.width()))
            image_rect.setHeight(min(160, image_rect.height()))
            painter.fillRect(image_rect, QColor("#061cff"))

            painter.setPen(QPen(QColor("#6dff6d"), 1))
            for x_offset in range(18, image_rect.width(), 28):
                painter.drawLine(image_rect.left() + x_offset, image_rect.top(), image_rect.left() + x_offset, image_rect.bottom())
            for y_offset in range(18, image_rect.height(), 28):
                painter.drawLine(image_rect.left(), image_rect.top() + y_offset, image_rect.right(), image_rect.top() + y_offset)

            x_value, y_value = self.crosshair_position
            x_value = max(image_rect.left(), min(image_rect.right(), x_value))
            y_value = max(image_rect.top(), min(image_rect.bottom(), y_value))
            painter.setPen(QPen(QColor("#00e060"), 2))
            painter.drawLine(int(x_value) - 55, int(y_value), int(x_value) + 55, int(y_value))
            painter.drawLine(int(x_value), int(y_value) - 55, int(x_value), int(y_value) + 55)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawText(image_rect.left() + 8, image_rect.bottom() + 20, "Old die origin image")
            painter.drawText(image_rect.left() + 8, image_rect.bottom() + 36, "Click Mark Site after reselecting the origin.")
        finally:
            painter.end()

    def _clamp_crosshair(self):
        image_rect = self.rect().adjusted(0, 0, -4, -44)
        image_rect.setWidth(min(180, image_rect.width()))
        image_rect.setHeight(min(160, image_rect.height()))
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
        self._build_ui()
        self.quality_table.itemChanged.connect(self._quality_target_changed)
        self._refresh_step_state()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #e8e4d3;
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
                min-height: 22px;
                padding: 2px 10px;
            }
            QPushButton:disabled, QLineEdit:disabled {
                color: #8f8b82;
                background: #ded9c8;
            }
            QFrame#rightPanel, QFrame#instructionPanel {
                border: 1px solid #c8c1aa;
                background: #e8e4d3;
            }
            QFrame#targetPanel {
                border: 1px solid #d8d1ba;
                background: #e8e4d3;
            }
            QLabel[blueTitle="true"] {
                color: #0a55e5;
                background: #e8e4d3;
            }
            QTableWidget {
                background: #f7f5e9;
                border: 1px solid #c8c1aa;
                gridline-color: #d2ccb8;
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
        body.addWidget(self._right_panel(), 0)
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
        layout.addWidget(title, 0, 0, 1, 4)
        layout.addWidget(QLabel("Low Mag"), 0, 2, alignment=Qt.AlignCenter)
        layout.addWidget(QLabel("X:"), 1, 0)
        self.low_x_location = self._disabled_location("")
        layout.addWidget(self.low_x_location, 1, 1)
        layout.addWidget(QLabel("Y:"), 1, 2)
        self.low_y_location = self._disabled_location("")
        layout.addWidget(self.low_y_location, 1, 3)
        layout.addWidget(QLabel("High Mag"), 2, 2, alignment=Qt.AlignCenter)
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
            self.instruction_label.setText(
                "The second die corner is marked and Auto Site Selection begins. "
                "This depends on the Target Quality Scores thresholds and the number of Desired Candidates. "
                "When you are satisfied with the target site quality, click Finish. "
                "The Alignment menu is displayed."
            )
            self.finish_button.setEnabled(True)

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
        self._display_candidate_quality(selected)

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
                f"{evaluation['passed']}/{evaluation['applicable']} quality targets met."
            ),
        )

    def _clear_candidate_quality_scores(self):
        self.quality_candidates = []
        self.quality_result = {}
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
        self.stage_x = 0.0
        self.stage_y = 0.0
        self.crosshair_offset = (0.0, 0.0)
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
            painter.drawEllipse(
                int(wafer_rect[0]),
                int(wafer_rect[1]),
                int(wafer_rect[2]),
                int(wafer_rect[3]),
            )

            painter.setBrush(QColor("#858583"))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(int(center_x) - 7, int(wafer_rect[1] + side) - 8, 14, 10)
            self._draw_wafer_center_mark(painter, center_x, center_y)

            cursor_x, cursor_y = self.cursor_point(center_x, center_y, side)
            self._draw_corner_marker(painter, int(cursor_x), int(cursor_y), "#f05050")

            for index, point in enumerate(self.marked_points[:3]):
                mark_x, mark_y = self._stage_to_view(point[0], point[1], center_x, center_y, side)
                if index == 1:
                    self._draw_street_marker(painter, int(mark_x), int(mark_y), "#d8c48a")
                else:
                    color = "#f05050" if index == 0 else "#00b050"
                    self._draw_corner_marker(painter, int(mark_x), int(mark_y), color)

            die_rect = self.die_frame_for(center_x, center_y, side)
            if die_rect is not None:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#6266ff"), 1))
                painter.drawRect(*die_rect)

        finally:
            painter.end()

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

    def undo_mark(self):
        if self.marked_points:
            self.marked_points.pop()
        self.marked_corners = len(self.marked_points)
        self.update()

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
        """Place a stage point on the wafer circle using Camera Image coordinates.

        Camera Image looks at photo center + stage / UM_PER_PIXEL. The circle is that
        same wafer, so the cross and the camera share one coordinate system.
        """
        from ..image_display.wafer_field import UM_PER_PIXEL, wafer_field_pixmap

        field = wafer_field_pixmap()
        if field is not None and not field.isNull():
            field_w = max(float(field.width()), 1.0)
            field_h = max(float(field.height()), 1.0)
        else:
            field_w = field_h = 2400.0
        radius = side / 2.0
        return (
            center_x + (float(stage_x) / UM_PER_PIXEL) / (field_w / 2.0) * radius,
            center_y + (float(stage_y) / UM_PER_PIXEL) / (field_h / 2.0) * radius,
        )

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
    """Blue Move Stage pad. Only the eight arrows match Camera Image."""

    def __init__(self, view: DieCornerSelectionView):
        super().__init__(view)
        self.view = view
        self.setFixedSize(136, 196)
        self.setStyleSheet(
            "QFrame { background: #3156e8; border: 1px solid #1d3e9a; }"
            "QComboBox { background: #ffffff; color: #111111; min-height: 22px; max-height: 22px; }"
            "QPushButton#moveStageGo {"
            " background: #f4f7ff; color: #111111; border: 1px solid #1d3e9a;"
            " min-height: 22px; max-height: 22px; padding: 0;"
            "}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(6)
        title = QLabel("Move Stage")
        title.setStyleSheet("color: white; background: transparent; border: none; font-size: 9px;")
        layout.addWidget(title)

        from ..image_display.wafer_field import motion_arrow_icon

        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        side = 26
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
            "QPushButton { background: #d9d6cc; border: 1px solid #8d897f; padding: 0;"
            " min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; }"
            "QPushButton:pressed { background: #c5d7ee; }"
        )
        self.arrow_buttons = {}
        for row, column, dx, dy in moves:
            button = QPushButton("")
            button.setFixedSize(side, side)
            button.setIcon(motion_arrow_icon(dx, dy))
            button.setIconSize(QSize(side - 6, side - 6))
            button.setStyleSheet(arrow_style)
            button.clicked.connect(lambda checked=False, dx=dx, dy=dy: self._nudge(dx, dy))
            self.arrow_buttons[(dx, dy)] = button
            grid.addWidget(button, row, column)
        layout.addLayout(grid)
        self.step = QComboBox()
        self.step.addItems(["10 μm", "50 μm", "100 μm"])
        self.step.setFixedHeight(22)
        layout.addWidget(self.step)
        self.go = QPushButton(">>")
        self.go.setObjectName("moveStageGo")
        self.go.setFixedHeight(22)
        self.go.clicked.connect(lambda: self._nudge(1, 0))
        layout.addWidget(self.go)

    def _nudge(self, dx: int, dy: int):
        step = float(self.step.currentText().split()[0])
        self.view.set_stage(self.view.stage_x + dx * step, self.view.stage_y + dy * step)

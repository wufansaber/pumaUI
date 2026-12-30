from __future__ import annotations

from math import floor, hypot
from typing import Optional

from ...machine_profile import MIN_DIE_UM, MIN_EDGE_UM, die_size_error
from .. import stage_link
from ..klarf_output import ORIENTATIONS, basis_pitch, orientation_degrees
from ..die_grid import InspectionGrid, WAFER_DIAMETER_UM, _die_grid_geometry, centered_die_origin, die_grid_dimensions
from ..reticle import reticle_boundaries
from .geometry import adjusted_tests

from ...theme import CONTROL_HEIGHT, FONT_STACK, PALETTE, TYPE
from ...widgets import paint_wafer_notch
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
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextEdit,
    QPushButton,
    QRadioButton,
    QRegion,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    Qt,
    QVBoxLayout,
    QWidget,
)


def wafer_map_chrome() -> str:
    """Same shell, buttons and section color as the main window."""
    return f"""
    QDialog {{
        background: {PALETTE["window"]};
        color: {PALETTE["ink"]};
        font-family: {FONT_STACK};
        font-size: {TYPE["body"]}px;
    }}
    QPushButton {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 #f7f4ec, stop:1 #ddd8cc);
        border: 1px solid #4a4741;
        border-radius: 2px;
        min-height: {CONTROL_HEIGHT}px;
        padding: 2px 12px;
        color: {PALETTE["ink"]};
    }}
    QPushButton:hover {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 #ffffff, stop:1 #efeae0);
        border-color: {PALETTE["accent"]};
    }}
    QPushButton:pressed {{
        background: #d6d2c7;
        border-color: #4c4943;
    }}
    QPushButton:disabled {{
        color: #8b8b86;
        background: #dedad1;
        border-color: #b0aca2;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background: {PALETTE["field"]};
        border: 1px solid #5c5852;
        border-radius: 2px;
        color: {PALETTE["ink"]};
        min-height: 20px;
        padding: 2px 6px;
    }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: #74746f;
        background: #f0eee8;
    }}
    QFrame#leftRail {{
        background: {PALETTE["window"]};
        border: none;
        border-right: 2px solid #77746c;
    }}
    QFrame#rightPanel, QFrame#sitePanel, QFrame#groupPanel, QFrame#legendBox, QFrame#instructionPanel {{
        background: {PALETTE["panel"]};
        border: 1px solid {PALETTE["line"]};
    }}
    QFrame#messageBox {{
        background: {PALETTE["field"]};
        border: 1px solid {PALETTE["line"]};
    }}
    QLabel[blueTitle="true"] {{
        color: {PALETTE["accent"]};
        background: {PALETTE["panel"]};
        font-weight: 600;
        padding: 0 4px;
    }}
    QLabel[role="section"] {{
        font-size: {TYPE["subtitle"]}px;
        font-weight: 700;
        color: {PALETTE["ink"]};
        background: transparent;
    }}
    QLabel[role="caption"] {{
        font-size: {TYPE["small"]}px;
        color: {PALETTE["muted"]};
        background: transparent;
    }}
    """


class WaferMapSetupDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, state: Optional[dict] = None):
        super().__init__(parent)
        self.setWindowTitle("Wafermap View")
        self.resize(1160, 820)
        self.setMinimumSize(720, 480)
        self.die_pattern_defined = False
        self.die_pitch_width = 0.0
        self.die_pitch_height = 0.0
        self.die_value_mode = "wafer_map"
        self.die_count = 0
        self.scribe_lines_defined = False
        self.scribe_x = 0.0
        self.scribe_y = 0.0
        self.invalid_die = set()
        self.origin_die = (28, 28)
        self.allow_partial_die = True
        self.edge_distance_um = None
        self.die_corner_adjustment_required = False
        self.adjusted_die_corner = (28, 28)
        self.adjust_die_corner_mode = ""
        self.corner_page = None
        self.die_corner_offset_um = (0.0, 0.0)
        self.on_corner_committed = None
        self.reticle_qualification = False
        self.reticle_width = 1
        self.reticle_height = 1
        self.reference_die = (29, 9)
        self.inner_die_rows = 1
        self.inner_die_columns = 1
        self.inner_die_defined = False
        self.klarf_die_basis = "Recipe Die"
        self.klarf_orientation = "As Inspected"
        self.klarf_custom = {}
        self.wafer_diameter_mm = 300.0
        self.changed = False
        self._initial_state = dict(state or {})
        self._build_ui()
        self.die_value_sites = []
        self._restore_state(self._initial_state)
        self.die_values_redefined = False
        self._refresh_menu_states()
        self.changed = False

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())

        root = QGridLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)
        self.left_rail = self._left_menu()
        root.addWidget(self.left_rail, 0, 0, 3, 1)
        self.wafer_canvas = WaferMapCanvas()
        self.wafer_canvas.stage_changed = self.set_stage_position
        root.addWidget(self.wafer_canvas, 0, 1)
        self.site_instruction = QLabel("")
        self.site_instruction.setAlignment(Qt.AlignCenter)
        self.site_instruction.setWordWrap(True)
        self.site_instruction.hide()
        root.addWidget(self.site_instruction, 1, 1)
        self.site_footer = self._site_footer()
        self.site_footer.hide()
        root.addWidget(self.site_footer, 2, 1)
        self.right_panel = self._right_panel()
        root.addWidget(self.right_panel, 0, 2, 3, 1)
        self.site_panel = self._site_selection_panel()
        self.site_panel.hide()
        root.addWidget(self.site_panel, 0, 3, 3, 1)
        root.setColumnStretch(1, 1)
        root.setRowStretch(0, 1)
        self.edit_map_page = None
        self.reticle_page = None
        self.site_selection_active = False
        self.stage_position = (0.0, 0.0)
        self.marked_points = []
        self.scribe_selection_active = False
        self.scribe_marks = []
        self._syncing_stage = False
        self._camera = None
        self._camera_high_mag = False
        from ..stage_link import subscribe

        self._stage_listener = self._on_linked_stage
        subscribe(self._stage_listener)

    def _on_linked_stage(self, x_value, y_value):
        self.set_stage_position(x_value, y_value, source="link")

    def _left_menu(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("leftRail")
        rail.setFixedWidth(112)
        rail.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        menu_actions = [
            ("Die Values", self._open_die_values, True),
            ("Scribe Lines", self._open_scribe_lines, True),
            ("Define Inner\nDie", self._open_inner_die, True),
            ("Edit Map", self._open_edit_map, True),
            ("Reticle Size", self._open_reticle_size, True),
            ("Adjust Die\nCorner", self._open_adjust_die_corner, True),
            ("Registration\nSite", self._open_registration_site, True),
        ]
        self.menu_buttons = {}
        for text, handler, enabled in menu_actions:
            button = QPushButton(text)
            button.setEnabled(enabled)
            button.setFixedHeight(38)
            if handler:
                button.clicked.connect(handler)
            layout.addWidget(button)
            self.menu_buttons[text.replace("\n", " ")] = button

        layout.addStretch(1)
        self.end_button = QPushButton("End")
        self.end_button.setFixedHeight(34)
        self.end_button.clicked.connect(self._finish_setup)
        layout.addWidget(self.end_button)
        return rail

    def _refresh_menu_states(self):
        if not hasattr(self, "menu_buttons"):
            return
        for name in ["Scribe Lines", "Define Inner Die", "Edit Map", "Reticle Size", "Adjust Die Corner"]:
            self.menu_buttons[name].setEnabled(True)
        if hasattr(self, "advanced_button"):
            self.advanced_button.setEnabled(bool(self.die_pattern_defined))

    def _require_die_pattern(self, action: str) -> bool:
        if self.die_pattern_defined:
            return True
        QMessageBox.information(
            self,
            action,
            "Define Die Values first. This function is available after the die pattern has been created.",
        )
        return False

    def _open_registration_site(self):
        QMessageBox.information(
            self,
            "Registration Site",
            "Registration Site setup is completed from Wafer > Alignment or Design Registration.",
        )

    def _finish_setup(self):
        if self.die_corner_adjustment_required and self.ask_adjustment(self):
            self._begin_corner_adjustment()
            return
        if self.die_pattern_defined and not self.scribe_lines_defined and not self.die_corner_adjustment_required:
            proceed = QMessageBox.warning(
                self,
                "Scribe Lines",
                "Scribe size is 0. Defining scribe lines is strongly recommended.\n"
                "Continue without defining scribe lines?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if proceed != QMessageBox.Yes:
                return
        self.accept()

    def _open_die_values(self):
        if self.die_pattern_defined:
            result = QMessageBox.warning(
                self,
                "Puma 9xxx -- Msg 40020041H (1073872961)",
                "A die pattern is already defined for this inspection.\n"
                "Redefining the die pattern may reset reticle data and\n"
                "invalidate all tests in the inspection. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if result != QMessageBox.Yes:
                self.setWindowTitle("Wafermap View - Existing die pattern retained")
                return

        dialog = SpecifyDieValuesDialog(self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return

        error = die_size_error(dialog.x_pitch.value(), dialog.y_pitch.value())
        if dialog.use_die_pitch.isChecked() and error:
            QMessageBox.warning(
                self,
                "Specify Die Values",
                error,
            )
            return

        mode = "die_pitch" if dialog.use_die_pitch.isChecked() else "wafer_map"
        if mode == "die_pitch":
            if self.site_selection_active:
                self._leave_site_selection()
            self.wafer_canvas.die_corner_stage = self._known_die_corner()
            self._apply_die_values(mode, dialog.x_pitch.value(), dialog.y_pitch.value())
            self.setWindowTitle("Wafermap View")
            return
        self._begin_wafer_map_sites()

    def _open_scribe_lines(self):
        if not self._require_die_pattern("Scribe Lines"):
            return
        if self.site_selection_active:
            self._leave_site_selection()
        self._begin_scribe_lines()

    def _can_edit_grid(self, action):
        if (self.edit_map_page is not None or self.reticle_page is not None or self.corner_page is not None
                or self.site_selection_active or self.scribe_selection_active):
            return False
        if not self.die_pattern_defined:
            self.site_instruction.setText(f"Define Die Values first to {action}.")
            self.site_instruction.show()
            self.menu_buttons["Die Values"].setFocus()
            return False
        return True

    def _show_grid_editor(self, editor, on_finish):
        self.left_rail.hide()
        self.wafer_canvas.hide()
        self.right_panel.hide()
        self.layout().addWidget(editor, 0, 0, 3, 4)
        editor.finished.connect(on_finish)
        editor.show()
        self.setWindowTitle("Wafermap View - " + editor.windowTitle())

    def _restore_grid_view(self, editor, button):
        self.layout().removeWidget(editor)
        editor.deleteLater()
        self.left_rail.show()
        self.wafer_canvas.show()
        self.right_panel.show()
        self.menu_buttons[button].setFocus()
        self.setWindowTitle("Wafermap View")

    def _open_edit_map(self):
        if not self._can_edit_grid("edit the wafer map"):
            return
        self._apply_camera_preset("DefaultSetupLowMag")
        editor = EditMapDialog(
            self,
            invalid_die=self.invalid_die,
            origin_die=self.origin_die,
            allow_partial_die=self.allow_partial_die,
            pitch_width=self.die_pitch_width,
            pitch_height=self.die_pitch_height,
        )
        if self.edge_distance_um is not None:
            editor.edge_enabled.setChecked(True)
            editor.edge_micron_value.setValue(round(self.edge_distance_um))
            editor._apply_edge_boundary()
        self.edit_map_page = editor
        self._show_grid_editor(editor, self._leave_edit_map)
        editor.toggle_mode.setFocus()

    def _leave_edit_map(self, result):
        editor = self.edit_map_page
        if editor is None:
            return
        if result == QDialog.Accepted:
            self.edge_distance_um = (
                editor.canvas.diameter / 2 - editor.canvas.edge_radius
                if editor.canvas.show_edge_boundary else None
            )
            self.wafer_canvas.die_corner_stage = editor.canvas.origin_corner()
            self._apply_edit_map(
                editor.valid_die_count,
                editor.canvas.invalid_die,
                editor.canvas.origin_die,
                editor.allow_partial.isChecked(),
            )
        self.edit_map_page = None
        self._restore_grid_view(editor, "Edit Map")

    def _open_reticle_size(self):
        if not self._can_edit_grid("define the reticle size"):
            return
        self.reticle_page = ReticleSizeDialog(
            self,
            reticle_qualification=self.reticle_qualification,
            reticle_width=self.reticle_width,
            reticle_height=self.reticle_height,
            reference_die=self.reference_die,
            invalid_die=self.invalid_die,
            origin_die=self.origin_die,
            pitch_width=self.die_pitch_width,
            pitch_height=self.die_pitch_height,
        )
        self._show_grid_editor(self.reticle_page, self._leave_reticle_size)
        self.reticle_page.reticle_qualification.setFocus()

    def _leave_reticle_size(self, result):
        editor = self.reticle_page
        if editor is None:
            return
        if result == QDialog.Accepted:
            self._apply_reticle_size(
                editor.reticle_qualification.isChecked(),
                editor.reticle_width.value(),
                editor.reticle_height.value(),
                editor.canvas.reference_die,
            )
        self.reticle_page = None
        self._restore_grid_view(editor, "Reticle Size")

    def _open_inner_die(self):
        if not self._require_die_pattern("Define Inner Die"):
            return
        dialog = SpecifyInnerDieValuesDialog(self.inner_die_rows, self.inner_die_columns, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        self.inner_die_rows = dialog.rows.value()
        self.inner_die_columns = dialog.columns.value()
        self.inner_die_defined = True
        self._refresh_inner_die_label()
        self.changed = True
        self.setWindowTitle("Wafermap View - Inner Die values specified")

    def _refresh_inner_die_label(self):
        self.inner_die_label.setText(f"Inner Die: {self.inner_die_rows} rows x {self.inner_die_columns} columns")
        self.inner_die_label.setVisible(self.inner_die_defined)

    def _open_advanced(self):
        dialog = AdvancedDataOutputParametersDialog(
            self.klarf_die_basis,
            self.klarf_orientation,
            self,
            wafer_map=self.result_state(),
            source_orientation=self.wafer_canvas.fiducial_orientation,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.klarf_die_basis = dialog.die_basis.currentText()
            self.klarf_orientation = dialog.orientation.currentText()
            self.klarf_custom = dialog.custom_settings()
            self.changed = True
            self.setWindowTitle("Wafermap View - Advanced data output updated")

    @staticmethod
    def ask_adjustment(parent):
        return QMessageBox.question(
            parent, "Puma 9xxx -- Msg 80160101H (-2146041599)",
            "You need to adjust the die corner because the recipe components\n"
            "inserted may be incompatible. This can cause care areas to shift.\n"
            "Would you like to adjust die corner now?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        ) == QMessageBox.Yes

    def _open_adjust_die_corner(self):
        if not self._require_die_pattern("Adjust Die Corner"):
            return
        if self.die_corner_adjustment_required:
            if not self.ask_adjustment(self):
                return
        else:
            result = QMessageBox.warning(
                self,
                "Puma 9xxx -- Msg 40020041H (1073872961)",
                "A die pattern is already defined for this inspection.\n"
                "Redefining the die pattern will invalidate all tests\n"
                "in the inspection.  Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if result != QMessageBox.Yes:
                return
        self._begin_corner_adjustment()

    def _begin_corner_adjustment(self):
        if not self._can_edit_grid("adjust the die corner"):
            return
        if self.die_pitch_width <= 0 or self.die_pitch_height <= 0:
            self.site_instruction.setText("Define X and Y die pitch before adjusting the corner.")
            self.site_instruction.show()
            return
        options = AdjustDieCornerOptionsDialog(self)
        option_result = options.exec() if hasattr(options, "exec") else options.exec_()
        if option_result != QDialog.Accepted:
            return
        mode = "shift" if options.shift_die_corner.isChecked() else "change"
        if mode == "change" and not self.scribe_lines_defined:
            QMessageBox.warning(
                self,
                "Adjust Die Corner",
                "Change Die Corner requires scribe lines to be defined.",
            )
            return

        host = self._ancestor_with("open_image_display")
        if host is not None:
            host.open_image_display()
            self.attach_camera(self._camera_window())
        previous = self.wafer_canvas.die_corner_stage
        if previous is None:
            previous = self._known_die_corner()
        self.set_stage_position(*previous)
        self.corner_page = AdjustDieCornerViewDialog(mode, previous, self.invalid_die, self.origin_die, self)
        self._show_grid_editor(self.corner_page, self._leave_corner_adjustment)
        self.corner_page.mark_button.setFocus()

    def _leave_corner_adjustment(self, result):
        editor = self.corner_page
        self.corner_page = None
        self._restore_grid_view(editor, "Adjust Die Corner")
        if result != QDialog.Accepted:
            return
        dx, dy = editor.offset_um
        self.die_corner_offset_um = (dx, dy)
        self.wafer_canvas.die_corner_stage = editor.marked_position
        self.die_value_sites = [(x + dx, y + dy) for x, y in self.die_value_sites]
        self._apply_adjust_die_corner(editor.mode, self.origin_die)
        self.die_count = self.wafer_canvas.count_valid_die()
        self.wafer_canvas.die_count = self.die_count
        self.number_die_label.setText(f"Number of Die on Wafer:  {self.die_count}")
        if self.on_corner_committed:
            self.on_corner_committed(editor.updated_tests)

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        panel.setFixedWidth(248)
        panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self._die_pitch_summary_group())
        layout.addWidget(self._reticle_size_group())
        self.number_die_label = QLabel("Number of Die on Wafer:  0")
        self.number_die_label.setWordWrap(True)
        layout.addWidget(self.number_die_label)
        self.wafer_diameter_label = QLabel("Wafer Diameter:  300 mm")
        self.wafer_diameter_label.setWordWrap(True)
        layout.addWidget(self.wafer_diameter_label)
        self.advanced_button = QPushButton("Advanced...")
        self.advanced_button.clicked.connect(self._open_advanced)
        self.advanced_button.setFixedWidth(88)
        self.advanced_button.setEnabled(False)
        layout.addWidget(self.advanced_button, alignment=Qt.AlignRight)
        self.inner_die_label = QLabel("Inner Die: 1 column x 1 row", panel)
        self.inner_die_label.hide()
        layout.insertWidget(2, self.inner_die_label)
        self.scribe_x_label = QLabel("", panel)
        self.scribe_y_label = QLabel("", panel)
        self.scribe_x_label.hide()
        self.scribe_y_label.hide()
        layout.addStretch(1)
        layout.addWidget(self._legend_panel())
        return panel

    def set_wafer_context(self, orientation=180, mark="Notched", diameter_mm=300):
        """Blank wafer follows the recipe mark and the loaded wafer's direction."""
        try:
            self.wafer_diameter_mm = float(diameter_mm)
        except (TypeError, ValueError):
            self.wafer_diameter_mm = 300.0
        from ..stage_link import set_wafer_diameter_um

        set_wafer_diameter_um(self.wafer_diameter_mm * 1000.0)
        self.wafer_canvas.diameter = stage_link.wafer_diameter_um()
        self._refresh_diameter_label()
        self.wafer_canvas.set_wafer_fiducial(orientation, mark)
        self.wafer_canvas.update()

    def _refresh_diameter_label(self):
        value = float(getattr(self, "wafer_diameter_mm", 300) or 300)
        shown = f"{int(value)} mm" if value == int(value) else f"{value:g} mm"
        self.wafer_diameter_label.setText(f"Wafer Diameter:  {shown}")

    def _summary_field(self, title: str) -> QWidget:
        holder = QFrame()
        holder.setObjectName("groupPanel")
        inner = QVBoxLayout(holder)
        inner.setContentsMargins(8, 6, 8, 8)
        inner.setSpacing(4)
        caption = QLabel(title)
        caption.setProperty("blueTitle", True)
        inner.addWidget(caption)
        value = QLabel("")
        value.setMinimumHeight(22)
        value.setStyleSheet(
            f"background: {PALETTE['field']}; border: 1px solid {PALETTE['line_dark']}; color: {PALETTE['ink']};"
        )
        inner.addWidget(value)
        holder.value_label = value
        return holder

    def _die_pitch_summary_group(self) -> QFrame:
        group = self._summary_field("Die Pitch (μm)")
        self.die_pitch_value = group.value_label
        self.die_pitch_width_label = self.die_pitch_value
        self.die_pitch_height_label = self.die_pitch_value
        return group

    def _reticle_size_group(self) -> QFrame:
        group = self._summary_field("Reticle Size")
        self.reticle_size_value = group.value_label
        return group

    def _site_footer(self) -> QWidget:
        footer = QWidget()
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.site_back_button = QPushButton("<< Back")
        self.site_back_button.setFixedWidth(80)
        self.site_back_button.clicked.connect(self._site_back)
        self.site_mark_button = QPushButton("Mark Site >>")
        self.site_mark_button.setFixedWidth(95)
        self.site_mark_button.clicked.connect(self._mark_current_site)
        self.site_next_button = QPushButton("Next >>")
        self.site_next_button.setFixedWidth(80)
        self.site_next_button.clicked.connect(self._site_next)
        self.site_finish_button = QPushButton("Finish")
        self.site_finish_button.setFixedWidth(80)
        self.site_finish_button.clicked.connect(self._finish_site_selection)
        self.site_cancel_button = QPushButton("Cancel")
        self.site_cancel_button.setFixedWidth(80)
        self.site_cancel_button.clicked.connect(self._cancel_site_selection)
        layout.addWidget(self.site_back_button)
        layout.addWidget(self.site_mark_button)
        layout.addStretch(1)
        layout.addWidget(self.site_next_button)
        layout.addStretch(1)
        layout.addWidget(self.site_finish_button)
        layout.addStretch(1)
        layout.addWidget(self.site_cancel_button)
        return footer

    def _site_selection_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("sitePanel")
        panel.setFixedWidth(280)
        panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        pitch = QGridLayout()
        pitch.addWidget(QLabel("Die Pitch (μm)"), 0, 0, 1, 2)
        pitch.addWidget(QLabel("X"), 1, 0)
        pitch.addWidget(QLabel("Y"), 1, 1)
        self.site_pitch_width = QLabel("")
        self.site_pitch_height = QLabel("")
        pitch.addWidget(self.site_pitch_width, 2, 0)
        pitch.addWidget(self.site_pitch_height, 2, 1)
        layout.addLayout(pitch)
        self.site_low_labels = []
        self.site_high_labels = []
        for title, store in (("Low Mag Sites", self.site_low_labels), ("High Mag Sites", self.site_high_labels)):
            layout.addWidget(QLabel(title))
            for _ in range(3):
                row = QHBoxLayout()
                x_label = QLabel("")
                y_label = QLabel("")
                row.addWidget(QLabel("X"))
                row.addWidget(x_label, 1)
                row.addWidget(QLabel("Y"))
                row.addWidget(y_label, 1)
                layout.addLayout(row)
                store.append((x_label, y_label))
        layout.addWidget(QLabel("Die Corner Offset"))
        self.site_offset_value = QLabel("")
        layout.addWidget(self.site_offset_value)
        self.site_details = QLabel("")
        self.site_details.setWordWrap(True)
        layout.addWidget(self.site_details, 1)
        return panel

    def _ancestor_with(self, name: str):
        widget = self
        while widget is not None:
            if hasattr(widget, name):
                return widget
            widget = widget.parentWidget()
        return None

    def _known_die_corner(self):
        """Upper-left die corner already chosen during alignment, in stage microns."""
        host = self._ancestor_with("current_recipe")
        recipe = getattr(host, "current_recipe", None) or {}
        alignment = recipe.get("alignment") or {}
        for key in ("die_corner", "die_origin"):
            point = alignment.get(key)
            parsed = self._stage_pair(point)
            if parsed is not None:
                return parsed
        sites = alignment.get("site_coordinates") or []
        if sites:
            parsed = self._stage_pair(sites[0])
            if parsed is not None:
                return parsed
        return (0.0, 0.0)

    @staticmethod
    def _stage_pair(point):
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            return None
        try:
            return (float(point[0]), float(point[1]))
        except (TypeError, ValueError):
            return None

    def _apply_camera_preset(self, name):
        host = self._ancestor_with("_apply_review_preset")
        if host is not None:
            host._apply_review_preset(name)
        elif self.site_selection_active and name in ("DefaultSetupLowMag", "DefaultSetupHighMag"):
            # Standalone die selection only supports the original digital zoom.
            self._set_camera_zoom(200 if name.endswith("HighMag") else 100)

    def _begin_wafer_map_sites(self):
        self._apply_camera_preset("DefaultSetupLowMag")
        self.site_selection_active = True
        self.marked_points = []
        self.die_corner_marked = False
        self.stage_position = (0.0, 0.0)
        self.left_rail.hide()
        self.right_panel.hide()
        self.site_panel.show()
        self.site_instruction.show()
        self.site_footer.show()
        self.wafer_canvas.set_site_selection(True)
        window = self._camera_window()
        self.attach_camera(window)
        if window is not None and hasattr(window, "x_edit"):
            try:
                self.set_stage_position(float(window.x_edit.text()), float(window.y_edit.text()), source="camera")
            except (TypeError, ValueError):
                pass
        self._refresh_site_state(moved=False)
        self.setWindowTitle("Wafermap View")

    def _leave_site_selection(self):
        if self._camera_high_mag:
            self._apply_camera_preset("DefaultSetupLowMag")
            self._camera_high_mag = False
        self.site_selection_active = False
        self.wafer_canvas.set_site_selection(False)
        self.site_panel.hide()
        self.site_instruction.hide()
        self.site_footer.hide()
        self.left_rail.show()
        self.right_panel.show()

    def set_stage_position(self, x_value, y_value, source="map"):
        """Shared stage position in microns. Map and camera stay on the same point."""
        try:
            x_number = float(x_value)
            y_number = float(y_value)
        except (TypeError, ValueError):
            return
        self.stage_position = (x_number, y_number)
        self.wafer_canvas.set_stage(x_number, y_number)
        if self.corner_page is not None:
            self.corner_page.canvas.set_stage(x_number, y_number)
        if source in ("camera", "link") or self._syncing_stage:
            return
        from ..stage_link import publish

        publish(x_number, y_number, origin=getattr(self, "_stage_listener", None))
        window = self._camera_window()
        if window is None or not hasattr(window, "apply_stage"):
            return
        self._syncing_stage = True
        try:
            window.apply_stage(x_number, y_number)
        finally:
            self._syncing_stage = False

    def attach_camera(self, window):
        if window is None:
            return
        self._camera = window
        if getattr(window, "_wafer_map_stage_page", None) is self:
            return
        previous = getattr(window, "stage_position_changed", None)

        def relay(x_value, y_value, previous=previous, page=self):
            if callable(previous):
                previous(x_value, y_value)
            page.set_stage_position(x_value, y_value, source="camera")

        window.stage_position_changed = relay
        window._wafer_map_stage_page = self

    def _camera_window(self):
        host = self._ancestor_with("image_display_window")
        hosted = getattr(host, "image_display_window", None) if host is not None else None
        return hosted or getattr(self, "_camera", None)

    def _set_camera_zoom(self, percent: int):
        window = self._camera_window()
        if window is not None and hasattr(window, "_set_zoom"):
            window._set_zoom(percent)

    def set_map_zoom(self, scale: float):
        self.wafer_canvas.view_scale = max(1.0, float(scale))
        self.wafer_canvas.update()

    def _mark_current_site(self):
        if self.scribe_selection_active:
            self._mark_scribe_site()
            return
        if not self.site_selection_active:
            return
        if len(self.marked_points) >= 6:
            self._mark_die_corner_correction()
            return
        self.marked_points.append(self.stage_position)
        self._refresh_site_state(moved=True)

    def _mark_die_corner_correction(self):
        if self.die_corner_marked or len(self.marked_points) < 6:
            return
        origin = self.marked_points[0]
        dx = self.stage_position[0] - origin[0]
        dy = self.stage_position[1] - origin[1]
        self.die_corner_marked = True
        self.site_offset_value.setText(f"X: {dx:.3f}    Y: {dy:.3f}")
        self.site_mark_button.setEnabled(False)

    def _site_back(self):
        if self.scribe_selection_active:
            self._scribe_back()
            return
        if not self.marked_points:
            return
        self.marked_points.pop()
        self.die_corner_marked = False
        self.site_offset_value.setText("")
        self._refresh_site_state(moved=False)

    def _site_next(self):
        if len(self.marked_points) >= 6:
            self._finish_site_selection()
        elif len(self.marked_points) >= 3:
            self.site_instruction.setText("High magnification reselection is active. Mark the three high mag sites.")

    def _finish_site_selection(self):
        if self.scribe_selection_active:
            self._finish_scribe_lines()
            return
        if len(self.marked_points) < 6:
            return
        x1, y1 = self.marked_points[0]
        x2, y2 = self.marked_points[1]
        width, height = abs(x2 - x1), abs(y2 - y1)
        if error := die_size_error(width, height):
            self.site_instruction.setText(error + " Use Back to reselect the second site.")
            return
        self.wafer_canvas.die_corner_stage = (x1, y1)
        self._apply_die_values("wafer_map", width, height)
        self.die_value_sites = [(x1, y1), (x2, y2)]
        self._leave_site_selection()
        self.setWindowTitle("Wafermap View")

    def _cancel_site_selection(self):
        if self.scribe_selection_active:
            self._cancel_scribe_lines()
            return
        if not self.site_selection_active:
            return
        result = QMessageBox.warning(
            self,
            "Puma 9xxx -- Msg 4002003BH (1073872955)",
            "Discard new die values?",
            QMessageBox.Ok | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if result != QMessageBox.Ok:
            return
        self._leave_site_selection()
        self.setWindowTitle("Wafermap View - New die values discarded")

    def _refresh_site_state(self, moved: bool):
        count = len(self.marked_points)
        self._fill_site_labels()
        if count >= 2:
            x1, y1 = self.marked_points[0]
            x2, y2 = self.marked_points[1]
            self.site_pitch_width.setText(f"{abs(x2 - x1):.3f}")
            self.site_pitch_height.setText(f"{abs(y2 - y1):.3f}")
        else:
            self.site_pitch_width.setText("")
            self.site_pitch_height.setText("")
        if moved and count == 2:
            self.set_stage_position(*self._predicted_third_site())
        if moved and count == 3:
            self.set_stage_position(*self.marked_points[0])
        high_mag = 3 <= count < 6
        self.wafer_canvas.show_partial_die_grid = count >= 2
        self.wafer_canvas.high_magnification = high_mag
        self.wafer_canvas.site_marks = list(self.marked_points)
        self.wafer_canvas.update()
        if high_mag != self._camera_high_mag:
            self._apply_camera_preset("DefaultSetupHighMag" if high_mag else "DefaultSetupLowMag")
        self._camera_high_mag = high_mag
        self.site_back_button.setEnabled(count > 0)
        self.site_next_button.setEnabled(count >= 3)
        self.site_finish_button.setEnabled(count >= 6)
        self.site_mark_button.setEnabled(not self.die_corner_marked)
        if count < 3:
            self.site_instruction.setText(f"Select the {self._ordinal(count + 1)} low mag site.")
            if count == 0:
                details = (
                    "Use the joystick, Move Stage, or Shift-click the wafermap to move to the upper-left portion of the wafer. "
                    "Position the crosshair on the upper-left corner of a die, then click Mark Site."
                )
            elif count == 1:
                details = (
                    "Move to the die immediately below and to the right of the previously selected die. "
                    "Position the crosshair on the upper-left corner of that die, then click Mark Site."
                )
            else:
                details = (
                    "Use Stage Movement Control to drive to the upper-left corner of the die in the "
                    "lowermost-right portion of the generated grid. Position the crosshairs, then "
                    'mark the position using the "Mark Site" button.'
                )
        elif count == 3:
            self.site_instruction.setText("Select the first high mag site.")
            details = (
                "The crosshair has returned to the first low-mag site and high magnification is active. "
                "Place the crosshair at the same geometry and click Mark Site."
            )
        elif count < 6:
            self.site_instruction.setText(f"Select the {self._ordinal(count - 2)} high mag site.")
            details = (
                "Place the crosshair at the exact geometry that defines the upper-left corner of the die and click Mark Site."
            )
        else:
            self.site_instruction.setText("If you wish to correct the die corner – mark it, else select Finish.")
            details = "Finish saves the marked positions. The same site can be reselected later with Adjust Die Corner."
        self.site_details.setText(details)

    def _fill_site_labels(self):
        for index, labels in enumerate(self.site_low_labels):
            point = self.marked_points[index] if index < len(self.marked_points) else None
            labels[0].setText("" if point is None else f"{point[0]:.3f}")
            labels[1].setText("" if point is None else f"{point[1]:.3f}")
        for index, labels in enumerate(self.site_high_labels):
            point = self.marked_points[index + 3] if index + 3 < len(self.marked_points) else None
            labels[0].setText("" if point is None else f"{point[0]:.3f}")
            labels[1].setText("" if point is None else f"{point[1]:.3f}")

    def _predicted_third_site(self):
        x1, y1 = self.marked_points[0]
        x2, y2 = self.marked_points[1]
        dx, dy = x2 - x1, y2 - y1
        if abs(dx) < 1.0 and abs(dy) < 1.0:
            dx, dy = 1000.0, 1000.0
        radius = 150000.0
        steps = 1
        while steps < 80:
            nx = x1 + (steps + 1) * dx
            ny = y1 + (steps + 1) * dy
            if nx * nx + ny * ny > radius * radius:
                break
            steps += 1
        return (x1 + steps * dx, y1 + steps * dy)

    @staticmethod
    def _ordinal(value: int) -> str:
        return {1: "first", 2: "second", 3: "third"}.get(value, str(value))

    def _apply_die_values(self, mode: str, pitch_width: float, pitch_height: float):
        self.changed = True
        self.die_values_redefined = self.die_pattern_defined
        self.die_pattern_defined = True
        self.invalid_die.clear()
        self.site_instruction.hide()
        self.die_value_sites = []
        # A newly confirmed die grid has no measured scribe widths yet.
        self.scribe_lines_defined = False
        self.scribe_x = self.scribe_y = 0.0
        self.scribe_x_label.clear()
        self.scribe_y_label.clear()
        self.die_value_mode = mode
        self.die_pitch_width = pitch_width
        self.die_pitch_height = pitch_height
        columns, rows = die_grid_dimensions(pitch_width, pitch_height, self.wafer_canvas.diameter)
        self.origin_die = centered_die_origin(columns, rows)
        self.reference_die = self.origin_die
        self.adjusted_die_corner = self.origin_die
        self.adjust_die_corner_mode = self.wafer_canvas.adjust_die_corner_mode = ""
        self.die_corner_offset_um = (0.0, 0.0)
        self.die_count = self._estimate_die_count(pitch_width, pitch_height, self.wafer_canvas.diameter)
        self.die_pitch_value.setText(f"{pitch_width:.3f}  x  {pitch_height:.3f}")
        self.number_die_label.setText(f"Number of Die on Wafer:  {self.die_count}")
        self._refresh_diameter_label()
        self.wafer_canvas.set_die_values(pitch_width, pitch_height, self.die_count, mode)
        self._apply_reticle_size(False, 1, 1, self.origin_die)
        self._refresh_menu_states()

    def _apply_scribe_lines(self, scribe_x: float, scribe_y: float):
        self.changed = True
        self.scribe_lines_defined = True
        self.scribe_x = scribe_x
        self.scribe_y = scribe_y
        self.scribe_x_label.setText(f"{scribe_x:.3f} um")
        self.scribe_y_label.setText(f"{scribe_y:.3f} um")
        self.wafer_canvas.set_scribe_lines(scribe_x, scribe_y)

    def _scribe_anchor(self):
        """Default zoom is the second die-value point, otherwise the origin die corner."""
        sites = getattr(self, "die_value_sites", None) or []
        if len(sites) >= 2:
            return sites[1]
        corner = self.wafer_canvas.die_corner_stage
        if corner is not None:
            return corner
        return self._known_die_corner()

    def _begin_scribe_lines(self):
        self._apply_camera_preset("DefaultScribeLinesDefinitionHighMag")
        self.scribe_selection_active = True
        self.scribe_marks = []
        self.left_rail.hide()
        self.right_panel.hide()
        self.site_panel.hide()
        self.site_instruction.show()
        self.site_footer.show()
        self.site_next_button.hide()
        anchor = self._scribe_anchor()
        self.wafer_canvas.set_scribe_mode(True)
        host = self._ancestor_with("open_image_display")
        if host is not None:
            host.open_image_display()
        self.attach_camera(self._camera_window())
        self.set_stage_position(*anchor)
        self._set_camera_scribe(True)
        self._refresh_scribe_state()
        self.setWindowTitle("Wafermap View")

    def _leave_scribe_lines(self):
        self.scribe_selection_active = False
        self.scribe_marks = []
        self.wafer_canvas.set_scribe_mode(False)
        self._set_camera_scribe(False)
        self.site_instruction.hide()
        self.site_footer.hide()
        self.site_next_button.show()
        self.left_rail.show()
        self.right_panel.show()

    def _mark_scribe_site(self):
        if len(self.scribe_marks) >= 2:
            return
        self.scribe_marks.append(self.stage_position)
        self.wafer_canvas.scribe_marks = list(self.scribe_marks)
        self._set_camera_scribe(True)
        self._refresh_scribe_state()

    def _scribe_back(self):
        if not self.scribe_marks:
            return
        self.scribe_marks.pop()
        self.wafer_canvas.scribe_marks = list(self.scribe_marks)
        self._set_camera_scribe(True)
        self._refresh_scribe_state()

    def _finish_scribe_lines(self):
        if len(self.scribe_marks) < 2:
            return
        x1, y1 = self.scribe_marks[0]
        x2, y2 = self.scribe_marks[1]
        scribe_x = abs(x2 - x1)
        scribe_y = abs(y2 - y1)
        self._leave_scribe_lines()
        self._apply_scribe_lines(scribe_x, scribe_y)
        self.setWindowTitle("Wafermap View - Scribe Lines setup completed")

    def _cancel_scribe_lines(self):
        self._leave_scribe_lines()
        self.setWindowTitle("Wafermap View")

    def _refresh_scribe_state(self):
        count = len(self.scribe_marks)
        self.site_back_button.setEnabled(count > 0)
        self.site_mark_button.setEnabled(count < 2)
        self.site_finish_button.setEnabled(count >= 2)
        if count == 0:
            self.site_instruction.setText(
                "Select the first site. Position the crosshair over the upper-left corner of the bottom right die, then click Mark Site."
            )
        elif count == 1:
            self.site_instruction.setText(
                "Select the second site. Position the crosshair over the lower-right corner of the upper-left die, then click Mark Site."
            )
        else:
            self.site_instruction.setText(
                "Scribe Lines setup Completed. Click Back to redefine a selected site or Finish to return."
            )
        self.wafer_canvas.update()

    def _set_camera_scribe(self, active: bool):
        window = self._camera_window()
        if window is None or not hasattr(window, "set_scribe_view"):
            return
        window.set_scribe_view(active, marks=self.scribe_marks if active else ())

    def _apply_edit_map(self, die_count: int, invalid_die, origin_die, allow_partial_die: bool):
        self.changed = True
        self.die_count = die_count
        self.invalid_die = set(invalid_die)
        self.origin_die = origin_die
        self.allow_partial_die = allow_partial_die
        self.number_die_label.setText(f"Number of Die on Wafer:  {self.die_count}")
        self._refresh_diameter_label()
        self.wafer_canvas.set_edit_map_state(self.die_count, self.invalid_die, self.origin_die, self.allow_partial_die)

    def _apply_reticle_size(self, enabled: bool, width: int, height: int, reference_die):
        self.changed = True
        self.reticle_qualification = enabled
        if not enabled:
            width = height = 1
        self.reticle_width = width
        self.reticle_height = height
        self.reference_die = reference_die
        self.reticle_size_value.setText(f"{int(width)} x {int(height)}" if enabled else "")
        self.wafer_canvas.set_reticle_state(enabled, width, height, reference_die)

    def _apply_adjust_die_corner(self, mode: str, die_corner):
        self.changed = True
        self.adjust_die_corner_mode = mode
        self.adjusted_die_corner = die_corner
        self.die_corner_adjustment_required = False
        self.wafer_canvas.set_adjust_die_corner_state(mode, die_corner)

    def _restore_state(self, state: dict):
        self.photo_metadata = {k: state[k] for k in (
            "photo_file", "photo_rect", "photo_diameter_px", "photo_center_px", "pitch_px", "diameter_um"
        ) if k in state}
        self.edge_distance_um = state.get("edge_distance_um")
        if not state:
            return
        self.die_pattern_defined = state.get("die_pattern_defined", self.die_pattern_defined)
        width = float(state.get("die_pitch_width", 0.0))
        height = float(state.get("die_pitch_height", 0.0))
        if width > 0 and height > 0:
            self._apply_die_values(state.get("die_value_mode", "wafer_map"), width, height)
        sites = state.get("die_value_sites")
        if isinstance(sites, (list, tuple)) and len(sites) >= 2:
            pair = [self._stage_pair(point) for point in sites[:2]]
            if None not in pair:
                self.die_value_sites = pair
        corner = self._stage_pair(state.get("die_corner_stage"))
        if corner is not None:
            self.wafer_canvas.die_corner_stage = corner
            self.wafer_canvas.update()
        if state.get("scribe_lines_defined"):
            self._apply_scribe_lines(float(state.get("scribe_x", 0.0)), float(state.get("scribe_y", 0.0)))
        if any(key in state for key in ("die_count", "invalid_die", "origin_die", "allow_partial_die")):
            self._apply_edit_map(
                int(state.get("die_count", self.die_count)),
                {tuple(item) for item in state.get("invalid_die", [])},
                tuple(state.get("origin_die", self.origin_die)),
                bool(state.get("allow_partial_die", self.allow_partial_die)),
            )
        if any(key in state for key in ("reticle_qualification", "reticle_width", "reticle_height")):
            self._apply_reticle_size(
                bool(state.get("reticle_qualification", False)),
                int(state.get("reticle_width", 1)),
                int(state.get("reticle_height", 1)),
                tuple(state.get("reference_die", self.reference_die)),
            )
        self.inner_die_rows = int(state.get("inner_die_rows", 1))
        self.inner_die_columns = int(state.get("inner_die_columns", 1))
        self.inner_die_defined = bool(state.get("inner_die_defined", False))
        self.klarf_die_basis = state.get("klarf_die_basis", "Recipe Die")
        self.klarf_orientation = state.get("klarf_orientation", "As Inspected")
        self.klarf_custom = {key: state[key] for key in AdvancedDataOutputParametersDialog.CUSTOM_FIELDS
                             if key in state}
        self.die_corner_adjustment_required = bool(
            state.get("die_corner_adjustment_required", self.die_corner_adjustment_required)
        )
        self.die_corner_offset_um = self._stage_pair(state.get("die_corner_offset_um")) or (0.0, 0.0)
        self.adjust_die_corner_mode = state.get("adjust_die_corner_mode", "")
        self.adjusted_die_corner = tuple(
            state.get("adjusted_die_corner", self.adjusted_die_corner)
        )
        if self.adjust_die_corner_mode:
            self.wafer_canvas.set_adjust_die_corner_state(
                self.adjust_die_corner_mode,
                self.adjusted_die_corner,
            )
        self._refresh_inner_die_label()

    def result_state(self) -> dict:
        return {
            **self.photo_metadata,
            "die_pattern_defined": self.die_pattern_defined,
            "die_value_mode": self.die_value_mode,
            "die_pitch_width": self.die_pitch_width,
            "die_pitch_height": self.die_pitch_height,
            "die_value_sites": [list(point) for point in self.die_value_sites],
            "die_corner_stage": (
                list(self.wafer_canvas.die_corner_stage) if self.wafer_canvas.die_corner_stage else None
            ),
            "die_count": self.die_count,
            "scribe_lines_defined": self.scribe_lines_defined,
            "scribe_x": self.scribe_x,
            "scribe_y": self.scribe_y,
            "invalid_die": [list(item) for item in sorted(self.invalid_die)],
            "origin_die": list(self.origin_die),
            "allow_partial_die": self.allow_partial_die,
            "edge_distance_um": self.edge_distance_um,
            "reticle_qualification": self.reticle_qualification,
            "reticle_width": self.reticle_width,
            "reticle_height": self.reticle_height,
            "reference_die": list(self.reference_die),
            "inner_die_rows": self.inner_die_rows,
            "inner_die_columns": self.inner_die_columns,
            "inner_die_defined": self.inner_die_defined,
            "klarf_die_basis": self.klarf_die_basis,
            "klarf_orientation": self.klarf_orientation,
            **self.klarf_custom,
            "die_corner_adjustment_required": self.die_corner_adjustment_required,
            "adjust_die_corner_mode": self.adjust_die_corner_mode,
            "die_corner_offset_um": list(self.die_corner_offset_um),
            "adjusted_die_corner": list(self.adjusted_die_corner),
        }

    @staticmethod
    def _estimate_die_count(pitch_width: float, pitch_height: float, diameter=WAFER_DIAMETER_UM) -> int:
        radius = diameter / 2
        count = 0
        columns, rows = die_grid_dimensions(pitch_width, pitch_height, diameter)
        for col in range(columns):
            for row in range(rows):
                left = (col - columns / 2) * pitch_width
                top = (row - rows / 2) * pitch_height
                right = left + pitch_width
                bottom = top + pitch_height
                nearest_x = max(left, min(0.0, right))
                nearest_y = max(top, min(0.0, bottom))
                if nearest_x * nearest_x + nearest_y * nearest_y <= radius * radius:
                    count += 1
        return count

    def _empty_group(self, title: str) -> QFrame:
        group = QFrame()
        group.setObjectName("groupPanel")
        group.setFixedHeight(52)
        label = QLabel(title)
        label.setProperty("blueTitle", True)
        label.setParent(group)
        label.move(8, -1)
        return group

    def _legend_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QLabel("Legend")
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)
        box = QFrame()
        box.setObjectName("legendBox")
        grid = QGridLayout(box)
        grid.setContentsMargins(6, 4, 6, 4)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(3)
        items = [
            ("#d5d5d5", "Valid Die"),
            ("#f2d0d0", "Origin Die"),
            ("#3e8d9c", "Reticle"),
            ("#e7c8c8", "Reference die for reticles"),
        ]
        for index, (color, text) in enumerate(items):
            marker = QLabel("")
            marker.setFixedSize(13, 13)
            marker.setStyleSheet(f"background: {color}; border: 1px solid #555555;")
            row = index // 2
            column = (index % 2) * 2
            grid.addWidget(marker, row, column, alignment=Qt.AlignTop)
            item_label = QLabel(text)
            item_label.setProperty("role", "caption")
            item_label.setWordWrap(True)
            grid.addWidget(item_label, row, column + 1)
        layout.addWidget(box)
        return panel


class SpecifyInnerDieValuesDialog(QDialog):
    def __init__(self, rows: int = 1, columns: int = 1, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Specify Inner Die Values")
        self.setFixedSize(360, 220)
        self.setStyleSheet(wafer_map_chrome())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 20)
        description = QLabel("Specify the number of equal inner die within each recipe die.")
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QGridLayout()
        self.rows = QSpinBox()
        self.rows.setRange(1, 100)
        self.rows.setValue(rows)
        self.columns = QSpinBox()
        self.columns.setRange(1, 100)
        self.columns.setValue(columns)
        form.addWidget(QLabel("Rows:"), 0, 0, alignment=Qt.AlignRight)
        form.addWidget(self.rows, 0, 1)
        form.addWidget(QLabel("Columns:"), 1, 0, alignment=Qt.AlignRight)
        form.addWidget(self.columns, 1, 1)
        layout.addLayout(form)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)


class AdvancedDataOutputParametersDialog(QDialog):
    CUSTOM_FIELDS = (
        "klarf_use_pitch", "klarf_pitch_width", "klarf_pitch_height", "klarf_scale_defect_coordinates",
        "klarf_use_sample_center", "klarf_center_x", "klarf_center_y",
    )

    def __init__(self, die_basis, orientation, parent=None, *, wafer_map=None, source_orientation=180):
        super().__init__(parent)
        self.setWindowTitle("Advanced Data Output Parameters")
        self.setStyleSheet(wafer_map_chrome() + """
            QGroupBox QLabel:disabled, QGroupBox QCheckBox:disabled { color: #64625d; }
            QGroupBox QDoubleSpinBox:disabled { color: #64625d; }
        """)
        self.setMinimumWidth(364)
        self.wafer_map = wafer_map or {}
        self.grid = InspectionGrid({}, self.wafer_map)
        self.source = orientation_degrees(source_orientation)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(9)
        self.die_basis = QComboBox()
        self.die_basis.addItems(["Die", "Reticle", "Inner Die"])
        if wafer_map is not None and not self.grid.inner_defined:
            self.die_basis.model().item(2).setEnabled(False)
            if die_basis == "Inner Die":
                die_basis = "Die"
        self.die_basis.setCurrentText("Die" if die_basis == "Recipe Die" else die_basis)
        self.orientation = QComboBox()
        self.orientation.addItems(ORIENTATIONS)
        self.orientation.setCurrentIndex(orientation_degrees(orientation, self.source) // 90)
        for label, control in (("Generate KLARF based on:", self.die_basis),
                               ("Transfer KLARF data with orientation:", self.orientation)):
            layout.addWidget(QLabel(label))
            control.setAccessibleName(label)
            layout.addWidget(control)

        self.use_pitch = QGroupBox("Apply user defined pitch")
        self.use_pitch.setCheckable(True)
        pitch = QGridLayout(self.use_pitch)
        self.pitch_width = self._field(pitch, 0, "Width", 0.001)
        self.pitch_height = self._field(pitch, 1, "Height", 0.001)
        self.scale_defects = QCheckBox("Scale defect coordinates")
        self.scale_defects.setChecked(bool(self.wafer_map.get("klarf_scale_defect_coordinates")))
        pitch.addWidget(self.scale_defects, 2, 0, 1, 2)
        self.use_pitch.setChecked(bool(self.wafer_map.get("klarf_use_pitch")))
        layout.addWidget(self.use_pitch)

        self.use_center = QGroupBox("Apply user defined sample center")
        self.use_center.setCheckable(True)
        center = QGridLayout(self.use_center)
        self.center_x = self._field(center, 0, "X")
        self.center_y = self._field(center, 1, "Y")
        self.center_x.setValue(float(self.wafer_map.get("klarf_center_x", 0)))
        self.center_y.setValue(float(self.wafer_map.get("klarf_center_y", 0)))
        self.use_center.setChecked(bool(self.wafer_map.get("klarf_use_sample_center")))
        layout.addWidget(self.use_center)

        self._update_pitch()
        if self.use_pitch.isChecked():
            self.pitch_width.setValue(float(self.wafer_map.get("klarf_pitch_width", self.pitch_width.value())))
            self.pitch_height.setValue(float(self.wafer_map.get("klarf_pitch_height", self.pitch_height.value())))
        self.die_basis.currentIndexChanged.connect(self._update_pitch)
        self.orientation.currentIndexChanged.connect(self._update_pitch)
        self.use_pitch.toggled.connect(self._update_pitch)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    @staticmethod
    def _field(form, row, name, minimum=-1000000.0):
        field = QDoubleSpinBox()
        field.setDecimals(3)
        field.setRange(minimum, 1000000.0)
        field.setSuffix(" \u00b5m")
        field.setAccessibleName(name)
        form.addWidget(QLabel(name + ":"), row, 0)
        form.addWidget(field, row, 1)
        form.setColumnStretch(1, 1)
        return field

    def _update_pitch(self):
        if self.use_pitch.isChecked() or not self.grid.defined:
            return
        w, h = basis_pitch(self.grid, self.wafer_map, self.die_basis.currentText())
        if (self.orientation.currentIndex() - self.source // 90) % 2:
            w, h = h, w
        self.pitch_width.setValue(w)
        self.pitch_height.setValue(h)

    def custom_settings(self):
        return {
            "klarf_use_pitch": self.use_pitch.isChecked(),
            "klarf_pitch_width": self.pitch_width.value(),
            "klarf_pitch_height": self.pitch_height.value(),
            "klarf_scale_defect_coordinates": self.scale_defects.isChecked(),
            "klarf_use_sample_center": self.use_center.isChecked(),
            "klarf_center_x": self.center_x.value(),
            "klarf_center_y": self.center_y.value(),
        }


class SpecifyDieValuesDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Specify Die Values")
        self.setFixedSize(430, 248)
        self._build_ui()
        self._update_die_pitch_enabled()

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())

        root = QVBoxLayout(self)
        root.setContentsMargins(54, 28, 28, 18)
        root.setSpacing(10)

        self.use_wafer_map = QRadioButton("Use Wafer Map")
        self.use_wafer_map.setChecked(True)
        self.use_wafer_map.toggled.connect(self._update_die_pitch_enabled)
        root.addWidget(self.use_wafer_map)

        self.use_die_pitch = QRadioButton("Use Die Pitch")
        self.use_die_pitch.toggled.connect(self._update_die_pitch_enabled)
        root.addWidget(self.use_die_pitch)

        pitch_grid = QGridLayout()
        pitch_grid.setContentsMargins(28, 0, 0, 0)
        pitch_grid.setHorizontalSpacing(8)
        pitch_grid.setVerticalSpacing(8)
        self.x_label = QLabel("X:")
        self.y_label = QLabel("Y:")
        pitch_grid.addWidget(self.x_label, 0, 0, alignment=Qt.AlignRight)
        self.x_pitch = self._pitch_field()
        pitch_grid.addWidget(self.x_pitch, 0, 1)
        pitch_grid.addWidget(self.y_label, 1, 0, alignment=Qt.AlignRight)
        self.y_pitch = self._pitch_field()
        pitch_grid.addWidget(self.y_pitch, 1, 1)
        root.addLayout(pitch_grid)
        root.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(110)
        ok.clicked.connect(self.accept)
        footer.addWidget(ok)
        footer.addSpacing(24)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(110)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        root.addLayout(footer)

    @staticmethod
    def _pitch_field() -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setRange(0.001, 100000.0)
        field.setDecimals(3)
        field.setValue(MIN_DIE_UM)
        field.setSuffix(" μm")
        field.setFixedWidth(126)
        return field

    def _update_die_pitch_enabled(self):
        enabled = hasattr(self, "use_die_pitch") and self.use_die_pitch.isChecked()
        if hasattr(self, "x_pitch"):
            self.x_pitch.setEnabled(enabled)
            self.y_pitch.setEnabled(enabled)
            self.x_label.setEnabled(enabled)
            self.y_label.setEnabled(enabled)


class WaferMapSiteSelectionDialog(QDialog):
    LOW_MAG_POINTS = [
        (-71453.063, 66000.750),
        (-64475.969, 55930.938),
        (64200.125, -65440.000),
    ]
    HIGH_MAG_POINTS = [
        (-71453.006, 66000.702),
        (-64475.910, 55930.880),
        (64200.080, -65439.940),
    ]

    def __init__(
        self,
        mode: str = "wafer_map",
        pitch_width: float = 6977.094,
        pitch_height: float = 10069.813,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Specify Die Values - Select Wafer Map Sites")
        self.resize(1120, 880)
        self.setMinimumSize(1000, 700)
        self.mode = mode
        self.pitch_width = pitch_width
        self.pitch_height = pitch_height
        self.low_mag_required = 1 if mode == "die_pitch" else 3
        self.high_mag_required = 3
        self.mark_count = 0
        self.die_corner_marked = False
        self._build_ui()
        self._refresh_state()

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        body = QHBoxLayout()
        body.setSpacing(8)
        self.canvas = WaferMapSiteCanvas()
        self.canvas.low_mag_required = self.low_mag_required
        self.canvas.pitch_width = self.pitch_width
        self.canvas.pitch_height = self.pitch_height
        body.addWidget(self.canvas, 1)
        body.addWidget(self._right_panel(), 0)
        root.addLayout(body, 1)
        root.addWidget(self._instruction_panel())
        root.addLayout(self._footer())

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setFixedWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self._die_pitch_panel())
        layout.addWidget(self._site_panel("Low Mag Sites (μm)", "low"))
        layout.addWidget(self._site_panel("High Mag Sites (μm)", "high"))
        layout.addWidget(self._offset_group())
        layout.addStretch(1)
        layout.addWidget(self._legend_panel())
        layout.addWidget(self._detailed_instructions_panel())
        return panel

    def _die_pitch_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        title = QLabel("Die Pitch (μm)")
        title.setProperty("blueTitle", True)
        layout = QGridLayout(panel)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.addWidget(title, 0, 0, 1, 4)
        self.pitch_width_label = QLabel("")
        self.pitch_height_label = QLabel("")
        layout.addWidget(QLabel("Width:"), 1, 0)
        layout.addWidget(self.pitch_width_label, 1, 1)
        layout.addWidget(QLabel("Height:"), 1, 2)
        layout.addWidget(self.pitch_height_label, 1, 3)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        return panel

    def _offset_group(self) -> QFrame:
        panel = self._empty_group("Die Corner Offset (μm)")
        self.offset_value = QLabel("", panel)
        panel.layout().addWidget(self.offset_value)
        return panel

    def _site_panel(self, title: str, prefix: str) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        title_label = QLabel(title)
        title_label.setProperty("blueTitle", True)
        layout = QGridLayout(panel)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setVerticalSpacing(4)
        layout.addWidget(title_label, 0, 0, 1, 5)
        layout.setColumnStretch(2, 1)
        layout.setColumnStretch(4, 1)
        labels = []
        for index in range(3):
            row = index + 1
            layout.addWidget(QLabel(f"Site {index + 1}:"), row, 0)
            x_label = QLabel("")
            y_label = QLabel("")
            layout.addWidget(QLabel("X:"), row, 1)
            layout.addWidget(x_label, row, 2)
            layout.addWidget(QLabel("Y:"), row, 3)
            layout.addWidget(y_label, row, 4)
            labels.append((x_label, y_label))
        if prefix == "low":
            self.low_site_labels = labels
        else:
            self.high_site_labels = labels
        return panel

    def _empty_group(self, title: str) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        title_label = QLabel(title)
        title_label.setProperty("blueTitle", True)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(4)
        layout.addWidget(title_label)
        return panel

    def _legend_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QLabel("Legend")
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)
        box = QFrame()
        box.setObjectName("groupPanel")
        grid = QGridLayout(box)
        grid.setContentsMargins(6, 4, 6, 4)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(2)
        items = [
            ("#ff6666", "Stage Mark"),
            ("#4c58ff", "Marked Site"),
            ("#31c96b", "Actual Die Corner"),
            ("#333333", "Die Definition Grid"),
        ]
        for index, (color, text) in enumerate(items):
            marker = QLabel("")
            marker.setFixedSize(11, 11)
            marker.setStyleSheet(f"background: {color}; border: 1px solid #555555;")
            row = index // 2
            column = (index % 2) * 2
            grid.addWidget(marker, row, column)
            grid.addWidget(QLabel(text), row, column + 1)
        layout.addWidget(box)
        return panel

    def _detailed_instructions_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("instructionPanel")
        panel.setFixedHeight(140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 4, 8, 8)
        title = QLabel("Detailed Instructions")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        self.detailed_instructions = QLabel("")
        self.detailed_instructions.setWordWrap(True)
        self.detailed_instructions.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(self.detailed_instructions, 1)
        return panel

    def _instruction_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("instructionPanel")
        panel.setFixedHeight(28)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 4, 4, 4)
        self.step_instruction = QLabel("")
        self.step_instruction.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.step_instruction)
        return panel

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(10)
        back = QPushButton("<< Back")
        back.setFixedWidth(80)
        back.clicked.connect(self._go_back)
        self.back_button = back
        self.mark_button = QPushButton("Mark Site >>")
        self.mark_button.setFixedWidth(95)
        self.mark_button.clicked.connect(self._mark_site)
        self.next_button = QPushButton("Next >>")
        self.next_button.setFixedWidth(80)
        self.next_button.clicked.connect(self._next_step)
        self.finish_button = QPushButton("Finish")
        self.finish_button.setFixedWidth(80)
        self.finish_button.clicked.connect(self._finish_selection)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(80)
        cancel.clicked.connect(self._cancel_selection)
        footer.addWidget(back)
        footer.addWidget(self.mark_button)
        footer.addStretch(1)
        footer.addWidget(self.next_button)
        footer.addStretch(1)
        footer.addWidget(self.finish_button)
        footer.addStretch(1)
        footer.addWidget(cancel)
        return footer

    def _mark_site(self):
        if self.mark_count >= self._total_required_sites():
            self._mark_die_corner_correction()
            return
        self.mark_count += 1
        self.canvas.mark_count = self.mark_count
        if self.mark_count <= self.low_mag_required:
            point = self.LOW_MAG_POINTS[self.mark_count - 1]
            labels = self.low_site_labels[self.mark_count - 1]
        else:
            high_index = self.mark_count - self.low_mag_required - 1
            point = self.HIGH_MAG_POINTS[high_index]
            labels = self.high_site_labels[high_index]
        labels[0].setText(f"{point[0]:.3f}")
        labels[1].setText(f"{point[1]:.3f}")
        self.canvas.update()
        self._refresh_state()

    def _go_back(self):
        if self.mark_count <= 0:
            return
        self.mark_count -= 1
        self.canvas.mark_count = self.mark_count
        self.die_corner_marked = False
        self.offset_value.setText("")
        self._clear_site_labels_after(self.mark_count)
        self.canvas.update()
        self._refresh_state()

    def _mark_die_corner_correction(self):
        if self.mode != "wafer_map" or self.die_corner_marked:
            return
        dx = self.HIGH_MAG_POINTS[0][0] - self.LOW_MAG_POINTS[0][0]
        dy = self.HIGH_MAG_POINTS[0][1] - self.LOW_MAG_POINTS[0][1]
        self.die_corner_marked = True
        self.offset_value.setText(f"X: {dx:.3f}    Y: {dy:.3f}")
        self.mark_button.setEnabled(False)

    def _next_step(self):
        if self.mark_count >= self._total_required_sites():
            self._finish_selection()
        elif self.mark_count >= self.low_mag_required:
            self.step_instruction.setText("High magnification reselection is active. Mark the three high mag sites.")

    def _finish_selection(self):
        self.setWindowTitle("Specify Die Values - Sites saved")
        self.accept()

    def _cancel_selection(self):
        result = QMessageBox.warning(
            self,
            "Puma 9xxx -- Msg 4002003BH (1073872955)",
            "Discard new die values?",
            QMessageBox.Ok | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if result == QMessageBox.Ok:
            self.reject()

    def _clear_site_labels_after(self, mark_count: int):
        for index, labels in enumerate(self.low_site_labels, start=1):
            if index > mark_count or index > self.low_mag_required:
                labels[0].setText("")
                labels[1].setText("")
        for high_index, labels in enumerate(self.high_site_labels, start=1):
            absolute_index = self.low_mag_required + high_index
            if absolute_index > mark_count:
                labels[0].setText("")
                labels[1].setText("")

    def _refresh_state(self):
        if self.mode == "die_pitch":
            self.canvas.show_partial_die_grid = self.mark_count >= 1
            self.canvas.high_magnification = False
        else:
            self.canvas.show_partial_die_grid = self.mark_count >= 2
            self.canvas.high_magnification = (
                self.low_mag_required <= self.mark_count < self._total_required_sites()
            )
        self._refresh_pitch_labels()
        self.canvas.update()
        self.back_button.setEnabled(self.mark_count > 0)
        self.next_button.setEnabled(self.mark_count >= self.low_mag_required)
        self.finish_button.setEnabled(self.mark_count >= self._total_required_sites())
        self.mark_button.setEnabled(not self.die_corner_marked)
        if self.mark_count < self.low_mag_required:
            target = self.mark_count + 1
            self.step_instruction.setText(f"Select the {self._ordinal(target)} low mag site.")
            if self.mode == "die_pitch":
                self.detailed_instructions.setText(
                    "Select the first low-mag site. After that site is marked, the computer draws a partial grid of the die. "
                    "Only this first low-mag site and three high-mag sites are required."
                )
            elif self.mark_count == 0:
                self.detailed_instructions.setText(
                    "Use the joystick, Move Stage, or Shift-click the wafermap to move to the upper-left portion of the wafer. "
                    "Position the crosshair on the upper-left corner of a die, then click Mark Site."
                )
            elif self.mark_count == 1:
                self.detailed_instructions.setText(
                    "Move to the die immediately below and to the right of the previously selected die. "
                    "Position the crosshair on the upper-left corner of that die, then click Mark Site."
                )
            else:
                self.detailed_instructions.setText(
                    "Use Stage Movement Control to drive to the upper-left corner of the die in the "
                    "lowermost-right portion of the generated grid. Position the crosshairs, then "
                    'mark the position using the "Mark Site" button.'
                )
        elif self.mark_count == self.low_mag_required:
            if self.mode == "wafer_map":
                self.step_instruction.setText("Select the first high mag site.")
                self.detailed_instructions.setText(
                    "The crosshair has returned to the first low-mag site and high magnification is active. "
                    "Place the crosshair at the same geometry and click Mark Site."
                )
            else:
                self.step_instruction.setText(
                    "The first low-mag site is restored and high magnification is active. Select the first high mag site."
                )
                self.detailed_instructions.setText(
                    "The first low-mag site is selected. A partial grid of the die is drawn on the wafermap display. "
                    "High magnification is active. Mark the three high-mag sites."
                )
        elif self.mark_count < self._total_required_sites():
            target = self.mark_count - self.low_mag_required + 1
            self.step_instruction.setText(f"Select the {self._ordinal(target)} high mag site.")
            self.detailed_instructions.setText(
                "Place the crosshair at the exact geometry that defines the upper-left corner of the die and click Mark Site."
            )
        elif self.mode == "wafer_map":
            self.step_instruction.setText(
                "If you wish to correct the die corner – mark it, else select Finish."
            )
            self.detailed_instructions.setText(
                "Finish saves the marked positions. The same site can be reselected later with Adjust Die Corner."
            )
        else:
            self.step_instruction.setText("All three high mag sites are selected. Click Finish.")
            self.detailed_instructions.setText("Wafer map site selection is complete.")
            self.mark_button.setEnabled(False)

    def _refresh_pitch_labels(self):
        if self.mode == "wafer_map" and self.mark_count < 2:
            self.pitch_width_label.setText("")
            self.pitch_height_label.setText("")
            return
        if self.mode == "wafer_map":
            x1, y1 = self.LOW_MAG_POINTS[0]
            x2, y2 = self.LOW_MAG_POINTS[1]
            self.pitch_width = abs(x2 - x1)
            self.pitch_height = abs(y2 - y1)
        self.pitch_width_label.setText(f"{self.pitch_width:.3f}")
        self.pitch_height_label.setText(f"{self.pitch_height:.3f}")

    def _total_required_sites(self) -> int:
        return self.low_mag_required + self.high_mag_required

    @staticmethod
    def _ordinal(value: int) -> str:
        return {1: "first", 2: "second", 3: "third"}.get(value, str(value))


def paint_shared_stage(painter: QPainter, center_x: float, center_y: float, radius_px: float, color="#d00000"):
    """Red cross at the shared stage point. The same microns as Camera Image."""
    from ..stage_link import current_stage, screen_from_stage

    stage_x, stage_y = current_stage()
    px, py = screen_from_stage(stage_x, stage_y, center_x, center_y, radius_px)
    painter.setPen(QPen(QColor(color), 2))
    painter.drawLine(int(px) - 14, int(py), int(px) + 14, int(py))
    painter.drawLine(int(px), int(py) - 14, int(px), int(py) + 14)


class WaferMapSiteCanvas(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        from ..stage_link import follow_shared_stage

        follow_shared_stage(self)
        self.mark_count = 0
        self.low_mag_required = 3
        self.show_partial_die_grid = False
        self.high_magnification = False
        self.pitch_width = 6977.094
        self.pitch_height = 10069.813
        self.setMinimumSize(660, 560)

    def layout_geometry(self):
        rect = self.rect().adjusted(32, 20, -32, -28)
        side = min(rect.width(), rect.height())
        cx = rect.center().x()
        cy = rect.center().y()
        wafer_x = cx - side // 2
        wafer_y = cy - side // 2
        radius = side / 2.0

        pitch_ratio = self.pitch_height / max(self.pitch_width, 1.0)
        pitch_ratio = max(0.45, min(2.2, pitch_ratio))
        cell_width = max(12.0, side / 28.0)
        cell_height = max(12.0, cell_width * pitch_ratio)

        x_lines = []
        offset = 0
        while cx + offset * cell_width <= wafer_x + side:
            x_lines.append(cx + offset * cell_width)
            if offset:
                x_lines.append(cx - offset * cell_width)
            offset += 1
        y_lines = []
        offset = 0
        while cy + offset * cell_height <= wafer_y + side:
            y_lines.append(cy + offset * cell_height)
            if offset:
                y_lines.append(cy - offset * cell_height)
            offset += 1

        usable_radius = radius - max(cell_width, cell_height) * 0.75
        diagonal_step = 1
        while (
            ((diagonal_step + 1) * cell_width) ** 2
            + ((diagonal_step + 1) * cell_height) ** 2
            <= usable_radius ** 2
        ):
            diagonal_step += 1
        first_step = max(2, diagonal_step // 2)
        selection_points = [
            (cx - first_step * cell_width, cy - first_step * cell_height),
            (cx - (first_step - 1) * cell_width, cy - (first_step - 1) * cell_height),
            (cx + diagonal_step * cell_width, cy + diagonal_step * cell_height),
        ]
        return {
            "wafer": (wafer_x, wafer_y, side, side),
            "center": (cx, cy),
            "radius": radius,
            "cell": (cell_width, cell_height),
            "x_lines": sorted(x_lines),
            "y_lines": sorted(y_lines),
            "selection_points": selection_points,
        }

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor(PALETTE["window"]))
            if self.high_magnification:
                focus_x, focus_y = self._focus_point(self.layout_geometry())
                painter.save()
                painter.translate(self.width() / 2.0, self.height() / 2.0)
                painter.scale(2.5, 2.5)
                painter.translate(-focus_x, -focus_y)
                self._paint_sites(painter)
                painter.restore()
            else:
                self._paint_sites(painter)
        finally:
            painter.end()

    def _focus_point(self, geometry):
        points = geometry["selection_points"]
        if self.mark_count < self.low_mag_required:
            return points[min(self.mark_count, len(points) - 1)]
        return points[(self.mark_count - self.low_mag_required) % len(points)]

    def _paint_sites(self, painter: QPainter):
        geometry = self.layout_geometry()
        wafer_x, wafer_y, side, _ = geometry["wafer"]
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(QColor("#555555"), 1))
        painter.drawEllipse(wafer_x, wafer_y, side, side)

        painter.save()
        painter.setClipRegion(QRegion(wafer_x, wafer_y, side, side, QRegion.Ellipse))
        if self.show_partial_die_grid:
            if self.low_mag_required == 1:
                self._draw_partial_die_grid(painter, geometry)
            else:
                self._draw_definition_grid(painter, geometry)
        painter.restore()

        paint_wafer_notch(painter, wafer_x, wafer_y, side, 180, "#858583")

        self._draw_crosshair(painter, geometry)
        paint_shared_stage(painter, geometry["center"][0], geometry["center"][1], geometry["radius"])

    def _draw_partial_die_grid(self, painter: QPainter, geometry):
        """Die Pitch shows only a local die grid after the first low-mag site."""
        cell_width, cell_height = geometry["cell"]
        origin_x, origin_y = geometry["selection_points"][0]
        painter.setPen(QPen(QColor("#333333"), 1))
        painter.setBrush(QColor(220, 220, 220, 120))
        for column in range(4):
            for row in range(3):
                painter.drawRect(
                    int(origin_x + column * cell_width),
                    int(origin_y + row * cell_height),
                    max(1, int(cell_width) - 1),
                    max(1, int(cell_height) - 1),
                )

    def _draw_definition_grid(self, painter: QPainter, geometry):
        """Wafer Map draws the calculated die grid from the first site through the third."""
        cell_width, cell_height = geometry["cell"]
        origin_x, origin_y = geometry["selection_points"][0]
        end_x, end_y = geometry["selection_points"][2]
        left, right = (origin_x, end_x) if origin_x <= end_x else (end_x, origin_x)
        top, bottom = (origin_y, end_y) if origin_y <= end_y else (end_y, origin_y)
        painter.setPen(QPen(QColor("#8a8a8a"), 1, Qt.DotLine))
        painter.setBrush(Qt.NoBrush)
        x = left
        while x <= right + 0.5:
            painter.drawLine(int(x), int(top), int(x), int(bottom))
            x += cell_width
        y = top
        while y <= bottom + 0.5:
            painter.drawLine(int(left), int(y), int(right), int(y))
            y += cell_height

    def _draw_grid(self, painter: QPainter, geometry):
        wafer_x, wafer_y, side, _ = geometry["wafer"]
        painter.setPen(QPen(QColor("#333333"), 1, Qt.DotLine))
        for px in geometry["x_lines"]:
            painter.drawLine(int(px), wafer_y, int(px), wafer_y + side)
        for py in geometry["y_lines"]:
            painter.drawLine(wafer_x, int(py), wafer_x + side, int(py))

    def _draw_selection_sites(self, painter: QPainter, geometry):
        wafer_x, wafer_y, side, _ = geometry["wafer"]
        points = geometry["selection_points"]
        label_origin = (wafer_x + int(side * 0.17), wafer_y + int(side * 0.43))
        painter.setPen(QPen(QColor("#111111"), 1))
        painter.drawText(label_origin[0] - 8, label_origin[1], "Selection")
        painter.drawText(label_origin[0] + 2, label_origin[1] + 16, "Sites")
        completed = min(self.mark_count, self.low_mag_required)
        for index, (px, py) in enumerate(points, start=1):
            if index > self.low_mag_required:
                continue
            is_visible = index <= completed or index == completed + 1
            if not is_visible:
                continue
            line_color = QColor("#ff0000") if index <= completed else QColor("#d78585")
            painter.setPen(QPen(line_color, 3 if index <= completed else 1, Qt.SolidLine))
            painter.drawLine(label_origin[0] + 46, label_origin[1] - 4, int(px), int(py))
            painter.setPen(QPen(line_color, 2))
            painter.drawLine(int(px - 7), int(py), int(px + 7), int(py))
            painter.drawLine(int(px), int(py - 7), int(px), int(py + 7))
            painter.setPen(QPen(QColor("#0000aa"), 1))
            painter.drawText(int(px - 6), int(py - 9), str(index))

    def _draw_crosshair(self, painter: QPainter, geometry):
        points = geometry["selection_points"]
        if self.mark_count < self.low_mag_required:
            px, py = points[self.mark_count]
        else:
            high_index = (self.mark_count - self.low_mag_required) % 3
            px, py = points[high_index]
        painter.setPen(QPen(QColor("#ff5050"), 1))
        painter.drawLine(int(px - 10), int(py), int(px + 10), int(py))
        painter.drawLine(int(px), int(py - 10), int(px), int(py + 10))
        painter.setPen(QPen(QColor("#30c95b"), 1))
        painter.drawLine(int(px - 4), int(py + 8), int(px + 10), int(py + 8))
        painter.drawLine(int(px + 3), int(py + 1), int(px + 3), int(py + 15))


class ScribeLinesSetupDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Scribe Lines")
        self.resize(780, 650)
        self.setMinimumSize(720, 600)
        self.mark_count = 0
        self.scribe_x = 0.0
        self.scribe_y = 0.0
        self.stage_position = (0.0, 0.0)
        self.marked_points = []
        self._build_ui()
        self._refresh_state()

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)
        self.canvas = ScribeLinesCanvas()
        root.addWidget(self.canvas, 1)
        root.addWidget(self._instruction_panel())
        root.addLayout(self._footer())

    def _instruction_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("instructionPanel")
        panel.setFixedHeight(48)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 4, 6, 4)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.message)
        return panel

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.back_button = QPushButton("<< Back")
        self.back_button.setFixedWidth(84)
        self.back_button.clicked.connect(self._back)
        self.mark_button = QPushButton("Mark Site >>")
        self.mark_button.setFixedWidth(100)
        self.mark_button.clicked.connect(self._mark_site)
        self.finish_button = QPushButton("Finish")
        self.finish_button.setFixedWidth(84)
        self.finish_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(84)
        cancel.clicked.connect(self.reject)
        footer.addWidget(self.back_button)
        footer.addWidget(self.mark_button)
        footer.addStretch(1)
        footer.addWidget(self.finish_button)
        footer.addWidget(cancel)
        return footer

    def set_stage(self, x_value, y_value):
        self.stage_position = (float(x_value), float(y_value))
        self.canvas.stage_position = self.stage_position
        self.canvas.update()

    def _mark_site(self):
        if self.mark_count >= 2:
            return
        self.marked_points.append(self.stage_position)
        self.mark_count = len(self.marked_points)
        self.canvas.mark_count = self.mark_count
        self.canvas.marked_points = list(self.marked_points)
        if self.mark_count == 2:
            x1, y1 = self.marked_points[0]
            x2, y2 = self.marked_points[1]
            self.scribe_x = abs(x2 - x1)
            self.scribe_y = abs(y2 - y1)
        self.canvas.update()
        self._refresh_state()

    def _back(self):
        if self.mark_count <= 0:
            return
        if self.marked_points:
            self.marked_points.pop()
        self.mark_count = len(self.marked_points)
        self.canvas.mark_count = self.mark_count
        self.canvas.marked_points = list(self.marked_points)
        self.canvas.update()
        self._refresh_state()

    def _finish(self):
        if self.mark_count < 2:
            QMessageBox.warning(self, "Scribe Lines", "Mark both scribe line sites before clicking Finish.")
            return
        self.accept()

    def _refresh_state(self):
        self.back_button.setEnabled(self.mark_count > 0)
        self.finish_button.setEnabled(self.mark_count >= 2)
        self.mark_button.setEnabled(self.mark_count < 2)
        if self.mark_count == 0:
            self.message.setText(
                "Select the first site. Position the crosshair over the upper-left corner of the bottom right die, then click Mark Site."
            )
        elif self.mark_count == 1:
            self.message.setText(
                "Select the second site. Position the crosshair over the lower-right corner of the upper-left die, then click Mark Site."
            )
        else:
            self.message.setText("Scribe Lines setup Completed. Click Back to redefine a selected site or Finish to return.")


class ScribeLinesCanvas(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        from ..stage_link import follow_shared_stage

        follow_shared_stage(self)
        self.mark_count = 0
        self.stage_position = (0.0, 0.0)
        self.marked_points = []
        self.setMinimumSize(620, 500)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor(PALETTE["window"]))
            rect = self.rect().adjusted(36, 28, -36, -28)
            side = min(rect.width(), rect.height())
            x = rect.center().x() - side // 2
            y = rect.center().y() - side // 2
            painter.fillRect(x, y, side, side, QColor("#ffffff"))
            painter.setPen(QPen(QColor("#555555"), 1))
            painter.drawRect(x, y, side, side)
            paint_shared_stage(painter, x + side / 2.0, y + side / 2.0, side / 2.0)

            street = int(side * 0.25)
            center_x = x + side // 2
            center_y = y + side // 2
            self._draw_die(painter, x, y, center_x - x - street // 2, center_y - y - street // 2)
            self._draw_die(painter, center_x + street // 2, y, x + side - center_x - street // 2, center_y - y - street // 2)
            self._draw_die(painter, x, center_y + street // 2, center_x - x - street // 2, y + side - center_y - street // 2)
            self._draw_die(
                painter,
                center_x + street // 2,
                center_y + street // 2,
                x + side - center_x - street // 2,
                y + side - center_y - street // 2,
            )

            first_site = (center_x + street // 2 - 8, center_y + street // 2 + 4)
            second_site = (center_x - street // 2 + 8, center_y - street // 2 - 4)
            self._draw_crosshair(painter, first_site, "1st scribe site", self.mark_count >= 1, label_side=1)
            self._draw_crosshair(painter, second_site, "2nd scribe site", self.mark_count >= 2, label_side=-1)
        finally:
            painter.end()

    @staticmethod
    def _draw_die(painter: QPainter, x: int, y: int, width: int, height: int):
        painter.setBrush(QColor("#bfbfbf"))
        painter.setPen(QPen(QColor("#000000"), 5))
        painter.drawRect(x, y, width, height)
        label_w = 48
        label_h = 30
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(QColor("#000000"), 2))
        painter.drawRect(x + width // 2 - label_w // 2, y + height // 2 - label_h // 2, label_w, label_h)
        painter.drawText(x + width // 2 - 12, y + height // 2 + 4, "Die")

    def _draw_crosshair(self, painter: QPainter, point, label: str, marked: bool, label_side: int):
        px, py = point
        painter.setPen(QPen(QColor("#ff0000"), 8))
        painter.drawLine(px - 30, py, px + 30, py)
        painter.drawLine(px, py - 30, px, py + 30)
        if marked:
            painter.setPen(QPen(QColor("#0044cc"), 2))
            painter.drawEllipse(px - 14, py - 14, 28, 28)
        label_x = px + (70 if label_side > 0 else -160)
        label_y = py - 25
        painter.setPen(QPen(QColor("#111111"), 1))
        painter.drawText(label_x, label_y, label)
        painter.drawLine(label_x + (5 if label_side < 0 else -8), label_y + 8, px, py)


class EditMapDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        valid_die_count: Optional[int] = None,
        invalid_die=None,
        origin_die=(28, 28),
        allow_partial_die: bool = True,
        pitch_width: float = 0.0,
        pitch_height: float = 0.0,
    ):
        super().__init__(parent)
        self.setWindowTitle("Edit Map")
        if isinstance(parent, WaferMapSetupDialog):
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(1200, 940)
        self.valid_die_count = valid_die_count
        self.initial_invalid_die = set(invalid_die or set())
        self.initial_origin_die = origin_die
        self.initial_allow_partial_die = allow_partial_die
        self.pitch_width = float(pitch_width)
        self.pitch_height = float(pitch_height)
        self._history = []
        self._redo_history = []
        self._build_ui()
        self._update_edge_controls()

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)
        body = QHBoxLayout()
        body.setSpacing(8)
        self.canvas = EditMapCanvas(
            self,
            self.initial_invalid_die,
            self.initial_origin_die,
            allow_partial_die=self.initial_allow_partial_die,
            pitch_width=self.pitch_width,
            pitch_height=self.pitch_height,
        )
        if self.valid_die_count is None:
            self.valid_die_count = self.canvas.valid_die_count()
        left = QVBoxLayout()
        left.addWidget(self.canvas, 1)
        left.addLayout(self._footer())
        left.addWidget(self._instructions())
        body.addLayout(left, 1)
        panel = self._right_panel()
        controls = QScrollArea()
        controls.setFrameShape(QFrame.NoFrame)
        controls.setWidgetResizable(True)
        controls.setWidget(panel)
        panel_width = max(panel.minimumWidth(), panel.sizeHint().width())
        controls.setFixedWidth(panel_width + controls.verticalScrollBar().sizeHint().width())
        body.addWidget(controls)
        root.addLayout(body, 1)

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        panel.setMinimumWidth(235)
        panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)
        layout.addWidget(self._selection_mode_panel())
        layout.addWidget(self._distance_panel())
        remove = QPushButton("Remove Outside Die")
        remove.clicked.connect(self._remove_outside_die)
        layout.addWidget(remove)
        add = QPushButton("Add Inside Die")
        add.clicked.connect(self._add_inside_die)
        layout.addWidget(add)
        layout.addSpacing(18)
        self.allow_partial = QCheckBox("Allow Partial Die")
        self.allow_partial.setChecked(self.initial_allow_partial_die)
        self.allow_partial.toggled.connect(self._set_allow_partial_die)
        layout.addWidget(self.allow_partial)
        layout.addStretch(1)
        self.zoom = QSpinBox()
        self.zoom.setRange(100, 800)
        self.zoom.setSingleStep(25)
        self.zoom.setSuffix(" %")
        self.zoom.valueChanged.connect(self.canvas.set_zoom)
        layout.addWidget(QLabel("Wafermap Zoom"))
        layout.addWidget(self.zoom)
        reset = QPushButton("Reset Wafermap Zoom")
        reset.clicked.connect(lambda: self.zoom.setValue(100))
        layout.addWidget(reset)
        layout.addWidget(self._legend_panel())
        return panel

    def _selection_mode_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        title = QLabel("Selection Mode")
        title.setProperty("blueTitle", True)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 3, 8, 8)
        layout.addWidget(title)
        self.toggle_mode = QRadioButton("Toggle")
        self.toggle_mode.setChecked(True)
        self.add_mode = QRadioButton("Add (Set to Valid)")
        self.remove_mode = QRadioButton("Remove (Set to Invalid)")
        self.origin_mode = QRadioButton("Set Origin Die")
        for radio in [self.toggle_mode, self.add_mode, self.remove_mode, self.origin_mode]:
            layout.addWidget(radio)
        select_stage = QPushButton("Select Die at Stage Position")
        select_stage.clicked.connect(self._select_die_at_stage_position)
        layout.addWidget(select_stage)
        return panel

    def _distance_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("groupPanel")
        title = QLabel("Distance from wafer edge")
        title.setProperty("blueTitle", True)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 3, 8, 8)
        header = QHBoxLayout()
        header.addWidget(title)
        self.edge_enabled = QCheckBox()
        self.edge_enabled.toggled.connect(self._update_edge_controls)
        self.edge_enabled.setAccessibleName(title.text())
        header.addWidget(self.edge_enabled)
        layout.addLayout(header)
        self.edge_microns = QRadioButton("In microns")
        self.edge_microns.setChecked(True)
        values = QGridLayout()
        values.addWidget(self.edge_microns, 0, 0)
        layout.addLayout(values)
        self.edge_micron_value = QSpinBox()
        self.edge_micron_value.setRange(MIN_EDGE_UM, int(self.canvas.diameter / 2))
        self.edge_micron_value.setValue(3000)
        values.addWidget(self.edge_micron_value, 0, 1)
        self.edge_percent = QRadioButton("As % of radius")
        values.addWidget(self.edge_percent, 1, 0)
        self.edge_percent_value = QDoubleSpinBox()
        self.edge_percent_value.setDecimals(3)
        self.edge_percent_value.setRange(200 * MIN_EDGE_UM / self.canvas.diameter, 100)
        self.edge_percent_value.setValue(2)
        self.edge_percent_value.setSuffix(" %")
        values.addWidget(self.edge_percent_value, 1, 1)
        self.edge_stage = QRadioButton("To current stage position")
        layout.addWidget(self.edge_stage)
        self.apply_edge = QPushButton("Apply")
        self.apply_edge.clicked.connect(self._apply_edge_boundary)
        layout.addWidget(self.apply_edge, alignment=Qt.AlignCenter)
        return panel

    def _legend_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        items = [
            ("#ff6b6b", "Stage Mark"),
            ("#c0c0c0", "Valid Die"),
            ("#808080", "Origin Die"),
            ("#ffffff", "Invalid Die"),
        ]
        for index, (color, label) in enumerate(items):
            marker = QLabel("")
            marker.setFixedSize(12, 12)
            marker.setStyleSheet(f"background: {color}; border: 1px solid #555555;")
            grid.addWidget(marker, index, 0)
            grid.addWidget(QLabel(label), index, 1)
        layout.addLayout(grid)
        return panel

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        self.undo_button = QPushButton("<< Undo")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self._undo)
        self.redo_button = QPushButton("Redo >>")
        self.redo_button.setEnabled(False)
        self.redo_button.clicked.connect(self._redo)
        footer.addWidget(self.undo_button)
        footer.addWidget(self.redo_button)
        self.valid_die_label = QLabel(f"Total valid die on wafer       {self.valid_die_count}")
        self.valid_die_label.setWordWrap(True)
        self.valid_die_label.setAlignment(Qt.AlignCenter)
        footer.addWidget(self.valid_die_label, 1)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(finish)
        footer.addWidget(cancel)
        return footer

    def _instructions(self) -> QLabel:
        label = QLabel(
            "Click a die or drag a rectangle to apply the selection mode.\n"
            "Shift + drag to zoom. Shift + click to move the stage. Ctrl + click to snap to a die corner."
        )
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignCenter)
        return label

    def _update_edge_controls(self, checked=None):
        enabled = hasattr(self, "edge_enabled") and self.edge_enabled.isChecked()
        for widget_name in [
            "edge_microns",
            "edge_micron_value",
            "edge_percent",
            "edge_percent_value",
            "edge_stage",
            "apply_edge",
        ]:
            if hasattr(self, widget_name):
                getattr(self, widget_name).setEnabled(enabled)

        if not enabled:
            self.canvas.set_edge_boundary(False)

    def _apply_edge_boundary(self):
        if not self.edge_enabled.isChecked():
            return
        radius = self.canvas.diameter / 2
        if self.edge_percent.isChecked():
            radius *= 1 - self.edge_percent_value.value() / 100
        elif self.edge_stage.isChecked():
            radius = min(radius, hypot(*stage_link.current_stage()))
        else:
            radius -= self.edge_micron_value.value()
        self.canvas.set_edge_boundary(True, radius_um=radius)

    def _apply_die_action(self, die=None):
        die = die or self.canvas.stage_die
        if die is not None:
            self._apply_die_rect_action([die])

    def _apply_die_rect_action(self, dies):
        if not dies:
            return
        before = self._snapshot()
        if self.origin_mode.isChecked():
            self.canvas.set_origin_die(dies[0])
            self._commit_edit(before)
            return
        delta = 0
        for die in dies:
            if self.add_mode.isChecked():
                delta += self.canvas.set_die_valid(die, True, refresh=False)
            elif self.remove_mode.isChecked():
                delta += self.canvas.set_die_valid(die, False, refresh=False)
            else:
                delta += self.canvas.toggle_die(die, refresh=False)
        self.valid_die_count += delta
        self.canvas.update()
        self._commit_edit(before)

    def _select_die_at_stage_position(self):
        self._apply_die_action()

    def _remove_outside_die(self):
        before = self._snapshot()
        removed = self.canvas.remove_outside_die()
        self.valid_die_count = max(0, self.valid_die_count - removed)
        self._commit_edit(before)

    def _add_inside_die(self):
        before = self._snapshot()
        added = self.canvas.add_inside_die()
        self.valid_die_count += added
        self._commit_edit(before)

    def _set_allow_partial_die(self, enabled: bool):
        if not hasattr(self, "canvas") or self.canvas.allow_partial_die == enabled:
            return
        before = self._snapshot()
        self.canvas.set_allow_partial_die(enabled)
        self.valid_die_count = self.canvas.valid_die_count()
        self._commit_edit(before)

    def _snapshot(self):
        return {
            "invalid_die": set(self.canvas.invalid_die),
            "origin_die": tuple(self.canvas.origin_die),
            "valid_die_count": self.valid_die_count,
            "allow_partial_die": self.canvas.allow_partial_die,
        }

    def _commit_edit(self, before):
        if before != self._snapshot():
            self._history.append(before)
            self._redo_history.clear()
            self._update_valid_die_count()
            self._update_history_buttons()

    def _restore_snapshot(self, state):
        self.canvas.invalid_die = set(state["invalid_die"])
        self.canvas.origin_die = tuple(state["origin_die"])
        self.canvas.allow_partial_die = bool(state["allow_partial_die"])
        self.allow_partial.blockSignals(True)
        self.allow_partial.setChecked(self.canvas.allow_partial_die)
        self.allow_partial.blockSignals(False)
        self.valid_die_count = int(state["valid_die_count"])
        self.canvas.update()
        self._update_valid_die_count()
        self._update_history_buttons()

    def _undo(self):
        if not self._history:
            return
        self._redo_history.append(self._snapshot())
        self._restore_snapshot(self._history.pop())

    def _redo(self):
        if not self._redo_history:
            return
        self._history.append(self._snapshot())
        self._restore_snapshot(self._redo_history.pop())

    def _update_history_buttons(self):
        self.undo_button.setEnabled(bool(self._history))
        self.redo_button.setEnabled(bool(self._redo_history))

    def _update_valid_die_count(self):
        self.valid_die_label.setText(f"Total valid die on wafer       {self.valid_die_count}")

    def _finish(self):
        self._update_valid_die_count()
        self.accept()


class EditMapCanvas(QWidget):
    def __init__(
        self,
        dialog: EditMapDialog,
        invalid_die=None,
        origin_die=(28, 28),
        *,
        pitch_width: float = 0.0,
        pitch_height: float = 0.0,
        allow_partial_die: bool = True,
    ):
        super().__init__(dialog)
        self.dialog = dialog
        stage_link.follow_shared_stage(self)
        self.setMinimumSize(320, 280)
        page = dialog.parentWidget()
        self.diameter = getattr(getattr(page, "wafer_canvas", None), "diameter", WAFER_DIAMETER_UM)
        self.corner = getattr(getattr(page, "wafer_canvas", None), "die_corner_stage", None)
        self.zoom_factor = 1.0
        self.zoom_focus = (0.0, 0.0)
        self._build_stage_panel()
        self.pitch_width = float(pitch_width)
        self.pitch_height = float(pitch_height)
        self.columns, self.rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        self.anchor_die = self._bounded_die(origin_die)
        self.origin_die = self._bounded_die(origin_die)
        self.invalid_die = set(invalid_die or set())
        self.allow_partial_die = bool(allow_partial_die)
        self.show_edge_boundary = False
        self.edge_radius = self.diameter / 2
        self.drag_start = None
        self.drag_current = None

    def _bounded_die(self, die):
        col, row = die
        return (
            max(0, min(self.columns - 1, int(col))),
            max(0, min(self.rows - 1, int(row))),
        )

    def origin_corner(self):
        if self.corner is None:
            return None
        return tuple(value + (new - old) * pitch for value, new, old, pitch in zip(
            self.corner, self.origin_die, self.anchor_die, (self.pitch_width, self.pitch_height)
        ))

    def _grid_geometry(self, x, y, side):
        return _die_grid_geometry(x, y, side, self.diameter, self.columns, self.rows,
                                  self.pitch_width, self.pitch_height, self.corner, self.anchor_die)

    def _die_center_inside_wafer(self, col: int, row: int, x: int, y: int, side: int) -> bool:
        return self._die_in_wafer(col, row, x, y, side)

    def _die_bounds(self, col: int, row: int, x: int, y: int, side: int):
        grid_x, grid_y, cell_w, cell_h = self._grid_geometry(x, y, side)
        left = grid_x + col * cell_w
        top = grid_y + row * cell_h
        return left, top, left + cell_w, top + cell_h

    @staticmethod
    def _rect_intersects_circle(bounds, center_x: float, center_y: float, radius: float) -> bool:
        left, top, right, bottom = bounds
        nearest_x = max(left, min(center_x, right))
        nearest_y = max(top, min(center_y, bottom))
        return (nearest_x - center_x) ** 2 + (nearest_y - center_y) ** 2 < radius ** 2

    @staticmethod
    def _rect_inside_circle(bounds, center_x: float, center_y: float, radius: float) -> bool:
        left, top, right, bottom = bounds
        return all(
            (corner_x - center_x) ** 2 + (corner_y - center_y) ** 2 <= radius ** 2
            for corner_x, corner_y in (
                (left, top),
                (right, top),
                (left, bottom),
                (right, bottom),
            )
        )

    def _die_in_wafer(self, col: int, row: int, x: int, y: int, side: int) -> bool:
        bounds = self._die_bounds(col, row, x, y, side)
        center_x = x + side / 2
        center_y = y + side / 2
        radius = side / 2
        if self.allow_partial_die:
            return self._rect_intersects_circle(bounds, center_x, center_y, radius)
        return self._rect_inside_circle(bounds, center_x, center_y, radius)

    def _die_inside_radius(self, col: int, row: int, x: int, y: int, side: int, radius: float) -> bool:
        return self._rect_inside_circle(
            self._die_bounds(col, row, x, y, side),
            x + side / 2,
            y + side / 2,
            radius,
        )

    def valid_die_count(self) -> int:
        x, y, side = 0, 0, self.diameter
        return sum(
            1
            for col in range(self.columns)
            for row in range(self.rows)
            if self._die_in_wafer(col, row, x, y, side) and (col, row) not in self.invalid_die
        )

    def set_allow_partial_die(self, enabled: bool):
        self.allow_partial_die = bool(enabled)
        self.update()

    def _build_stage_panel(self):
        panel = self.stage_panel = QFrame(self)
        panel.setStyleSheet("""
            QFrame { background: #1146bc; color: white; }
            QPushButton { padding: 0; min-height: 24px; color: #1537aa; }
        """)
        layout = QGridLayout(panel)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(1)
        layout.addWidget(QLabel("Move Stage"), 0, 0, 1, 3)
        for index, arrow in enumerate("\u2196\u2191\u2197\u2190 \u2192\u2199\u2193\u2198"):
            if index == 4:
                continue
            row, col = divmod(index, 3)
            button = QPushButton(arrow)
            button.setAutoDefault(False)
            button.setAutoRepeat(True)
            button.setFixedWidth(30)
            button.clicked.connect(lambda checked=False, dx=col-1, dy=row-1: self._step_stage(dx, dy))
            layout.addWidget(button, row + 1, col)
        self.step_mode = QComboBox()
        self.step_mode.addItems(["Move by Die", "1000 um", "100 um"])
        layout.addWidget(self.step_mode, 4, 0, 1, 3)
        panel.setFixedSize(panel.sizeHint())

    def resizeEvent(self, event):
        self.stage_panel.move(16, self.height() - self.stage_panel.height() - 16)

    def _step_stage(self, dx, dy):
        _, _, w, h = self._grid_geometry(0, 0, self.diameter)
        mode = self.step_mode.currentIndex()
        if mode:
            w = h = (1000, 100)[mode - 1]
        sx, sy = stage_link.current_stage()
        self._move_stage(sx + dx * w, sy + dy * h)

    def _move_stage(self, sx, sy):
        if hypot(sx, sy) > self.diameter / 2:
            return
        page = self.dialog.parentWidget()
        if isinstance(page, WaferMapSetupDialog):
            page.set_stage_position(sx, sy)
        else:
            stage_link.publish(sx, sy)

    @property
    def stage_die(self):
        sx, sy = stage_link.current_stage()
        x, y, side = self._wafer_geometry()
        return self._die_at_position((x + side * (0.5 + sx / self.diameter),
                                      y + side * (0.5 + sy / self.diameter)))

    def set_zoom(self, percent):
        self.zoom_factor = percent / 100
        if percent == 100:
            self.zoom_focus = (0.0, 0.0)
        self.update()

    def _point_um(self, px, py):
        x, y, side = self._wafer_geometry()
        return (((px - x) / side - 0.5) * self.diameter,
                ((py - y) / side - 0.5) * self.diameter)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.modifiers = event.modifiers()
            self.drag_start = self.drag_current = self._event_position(event)

    def mouseMoveEvent(self, event):
        if self.drag_start:
            self.drag_current = self._event_position(event)
            self.update()

    def mouseReleaseEvent(self, event):
        if not self.drag_start or event.button() != Qt.LeftButton:
            return
        end = self._event_position(event)
        start = self.drag_start
        self.drag_start = self.drag_current = None
        width, height = abs(end[0] - start[0]), abs(end[1] - start[1])
        click = max(width, height) < 5
        if self.modifiers & Qt.ShiftModifier:
            if click:
                self._move_stage(*self._point_um(*end))
            else:
                focus = self._point_um((start[0]+end[0])/2, (start[1]+end[1])/2)
                if hypot(*focus) <= self.diameter / 2:
                    self.zoom_focus = focus
                    scale = min(self.width()/max(width, 1), self.height()/max(height, 1))
                    self.dialog.zoom.setValue(round(100 * self.zoom_factor * scale))
        elif self.modifiers & Qt.ControlModifier:
            gx, gy, w, h = self._grid_geometry(*self._wafer_geometry())
            px = gx + round((end[0] - gx) / w) * w
            py = gy + round((end[1] - gy) / h) * h
            self._move_stage(*self._point_um(px, py))
        elif click:
            die = self._die_at_position(end)
            if die is not None:
                self.dialog._apply_die_action(die)
        else:
            self.dialog._apply_die_rect_action(self._dies_in_screen_rect(start, end))
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor(display_colors(self, "Setup").get("Wafer Exterior", "#808080")))
            x, y, side = self._wafer_geometry()
            painter.setBrush(QColor(display_colors(self, "Setup").get("Wafer Interior", "#ffffff")))
            painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Wafer Border", "#555555")), 1))
            painter.drawEllipse(x, y, side, side)
            self._draw_die_grid(painter, x, y, side)
            if self.show_edge_boundary:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Edge Exclusion", "#333333")), 2, Qt.DotLine))
                inset = round(side * (0.5 - self.edge_radius / self.diameter))
                painter.drawEllipse(x + inset, y + inset, side - inset * 2, side - inset * 2)
            self._draw_drag_rect(painter)
            paint_shared_stage(painter, x + side / 2.0, y + side / 2.0, side / 2.0)
        finally:
            painter.end()

    def _wafer_geometry(self):
        side = round((min(self.width(), self.height()) - 40) * self.zoom_factor)
        x = round((self.width() - side) / 2 - self.zoom_focus[0] * side / self.diameter)
        y = round((self.height() - side) / 2 - self.zoom_focus[1] * side / self.diameter)
        return x, y, side

    @staticmethod
    def _event_position(event):
        if hasattr(event, "position"):
            point = event.position()
            return int(point.x()), int(point.y())
        point = event.pos()
        return point.x(), point.y()

    def _die_at_position(self, position):
        x, y, side = self._wafer_geometry()
        px, py = position
        if not (x <= px <= x + side and y <= py <= y + side):
            return None
        center_x = x + side / 2
        center_y = y + side / 2
        if (px - center_x) ** 2 + (py - center_y) ** 2 > (side / 2) ** 2:
            return None
        grid_x, grid_y, cell_w, cell_h = self._grid_geometry(x, y, side)
        col = floor((px - grid_x) / cell_w + 1e-10)
        row = floor((py - grid_y) / cell_h + 1e-10)
        if 0 <= col < self.columns and 0 <= row < self.rows and self._die_in_wafer(col, row, x, y, side):
            return col, row
        return None

    def _dies_in_screen_rect(self, start, end):
        left = min(start[0], end[0])
        right = max(start[0], end[0])
        top = min(start[1], end[1])
        bottom = max(start[1], end[1])
        x, y, side = self._wafer_geometry()
        grid_x, grid_y, cell_w, cell_h = self._grid_geometry(x, y, side)
        dies = []
        for row in range(self.rows):
            for col in range(self.columns):
                cx = grid_x + (col + 0.5) * cell_w
                cy = grid_y + (row + 0.5) * cell_h
                if left <= cx <= right and top <= cy <= bottom:
                    if self._die_in_wafer(col, row, x, y, side):
                        dies.append((col, row))
        return dies

    def _draw_die_grid(self, painter: QPainter, x: int, y: int, side: int):
        grid_x, grid_y, cell_w, cell_h = self._grid_geometry(x, y, side)
        colors = display_colors(self, "Setup")
        painter.save()
        painter.setClipRegion(QRegion(x, y, side, side, QRegion.Ellipse))
        for row in range(self.rows):
            for col in range(self.columns):
                if not self._die_in_wafer(col, row, x, y, side):
                    continue
                color = (QColor(colors.get("Invalid Die", "#ffffff")) if (col, row) in self.invalid_die
                         else QColor(colors.get("Valid Die", "#c0c0c0")))
                painter.fillRect(
                    int(grid_x + col * cell_w),
                    int(grid_y + row * cell_h),
                    max(1, int(cell_w) - 1),
                    max(1, int(cell_h) - 1),
                    color,
                )
        col, row = self.origin_die
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(colors.get("Origin Die", "#303030")), 1, Qt.DashLine))
        painter.drawRect(round(grid_x + col * cell_w), round(grid_y + row * cell_h),
                         max(2, int(cell_w)-1), max(2, int(cell_h)-1))
        painter.restore()

    def _draw_drag_rect(self, painter: QPainter):
        if not self.drag_start or not self.drag_current:
            return
        left = min(self.drag_start[0], self.drag_current[0])
        top = min(self.drag_start[1], self.drag_current[1])
        width = abs(self.drag_current[0] - self.drag_start[0])
        height = abs(self.drag_current[1] - self.drag_start[1])
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#2b5fd9"), 1, Qt.DashLine))
        painter.drawRect(left, top, width, height)

    def toggle_stage_die(self) -> int:
        return self.toggle_die(self.stage_die)

    def toggle_die(self, die, refresh: bool = True) -> int:
        if die is None:
            return 0
        if die in self.invalid_die:
            self.invalid_die.remove(die)
            if refresh:
                self.update()
            return 1
        self.invalid_die.add(die)
        if refresh:
            self.update()
        return -1

    def set_stage_die_valid(self, valid: bool) -> int:
        return self.set_die_valid(self.stage_die, valid)

    def set_die_valid(self, die, valid: bool, refresh: bool = True) -> int:
        if die is None:
            return 0
        if valid and die in self.invalid_die:
            self.invalid_die.remove(die)
            if refresh:
                self.update()
            return 1
        if not valid and die not in self.invalid_die:
            self.invalid_die.add(die)
            if refresh:
                self.update()
            return -1
        return 0

    def set_origin_at_stage(self):
        self.set_origin_die(self.stage_die)

    def set_origin_die(self, die):
        if die is None:
            return
        self.origin_die = self._bounded_die(die)
        self.update()

    def set_edge_boundary(self, enabled: bool, margin_cells=0, *, radius_um=None):
        self.show_edge_boundary = enabled
        if radius_um is None:
            _, _, w, h = self._grid_geometry(0, 0, self.diameter)
            radius_um = self.diameter / 2 - margin_cells * min(w, h)
        limit = self.diameter / 2 - (MIN_EDGE_UM if enabled else 0)
        self.edge_radius = max(0, min(limit, radius_um))
        self.update()

    def remove_outside_die(self) -> int:
        added = 0
        x, y, side = 0, 0, self.diameter
        exclusion_radius = self.edge_radius
        for col in range(self.columns):
            for row in range(self.rows):
                inside_wafer = self._die_in_wafer(col, row, x, y, side)
                inside_boundary = self._die_inside_radius(col, row, x, y, side, exclusion_radius)
                if inside_wafer and not inside_boundary:
                    if (col, row) not in self.invalid_die:
                        self.invalid_die.add((col, row))
                        added += 1
        self.update()
        return added

    def add_inside_die(self) -> int:
        x, y, side = 0, 0, self.diameter
        exclusion_radius = self.edge_radius
        restored = {
            die
            for die in self.invalid_die
            if self._die_in_wafer(die[0], die[1], x, y, side)
            and self._die_inside_radius(die[0], die[1], x, y, side, exclusion_radius)
        }
        self.invalid_die.difference_update(restored)
        self.update()
        return len(restored)


class AdjustDieCornerOptionsDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Adjust Die Corner")
        self.setFixedSize(260, 170)
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        group = QFrame()
        group.setObjectName("groupPanel")
        title = QLabel("Adjust Die Corner Options")
        title.setProperty("blueTitle", True)
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(12, 4, 12, 10)
        group_layout.addWidget(title)
        self.shift_die_corner = QRadioButton("Shift Die Corner")
        self.change_die_corner = QRadioButton("Change Die Corner")
        self.change_die_corner.setChecked(True)
        group_layout.addWidget(self.shift_die_corner)
        group_layout.addWidget(self.change_die_corner)
        root.addWidget(group)
        footer = QHBoxLayout()
        ok = QPushButton("OK")
        ok.setFixedWidth(92)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(92)
        cancel.clicked.connect(self.reject)
        footer.addWidget(ok)
        footer.addStretch(1)
        footer.addWidget(cancel)
        root.addLayout(footer)


class AdjustDieCornerNotificationDialog(QDialog):
    def __init__(self, mode: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Puma 9xxx -- Msg 80150390H (-2146106480)")
        self.setFixedSize(520, 360)
        self.mode = mode
        self._build_ui()
        self._set_details_visible(False)

    def _build_ui(self):
        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 12)
        root.setSpacing(10)

        top = QHBoxLayout()
        icon = QLabel("!")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(48, 48)
        icon.setStyleSheet(
            f"background: {PALETTE['warning']}; color: #ffffff; border: 1px solid {PALETTE['line_dark']};"
            " border-radius: 2px; font-size: 22px; font-weight: 700;"
        )
        top.addWidget(icon)
        message_frame = QFrame()
        message_frame.setObjectName("messageBox")
        message_layout = QVBoxLayout(message_frame)
        message_layout.setContentsMargins(8, 8, 8, 8)
        self.message = QLabel(
            "Adjust Die Corner changes the die grid and related test geometry. "
            "Verify Care Areas, Light Focus, Sample Plan and Edit Map before running. "
            "Click More >> to review the affected components and warnings."
        )
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        message_layout.addWidget(self.message)
        top.addWidget(message_frame, 1)
        root.addLayout(top, 1)

        buttons = QHBoxLayout()
        self.write_button = QPushButton("Write to File")
        self.write_button.clicked.connect(self._write_to_file)
        ok = QPushButton("OK")
        ok.setFixedWidth(96)
        ok.clicked.connect(self.accept)
        self.more_button = QPushButton("More >>")
        self.more_button.setFixedWidth(96)
        self.more_button.clicked.connect(self._toggle_details)
        buttons.addWidget(self.write_button)
        buttons.addStretch(1)
        buttons.addWidget(ok)
        buttons.addStretch(1)
        buttons.addWidget(self.more_button)
        root.addLayout(buttons)

        self.details_frame = QFrame()
        self.details_frame.setObjectName("messageBox")
        details_layout = QVBoxLayout(self.details_frame)
        details_layout.setContentsMargins(8, 8, 8, 8)
        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(90)
        self.details.setPlainText(getattr(self.parentWidget(), "adjustment_details", "")
                                  or "Verify the die grid, scribe lines and test geometry.")
        details_layout.addWidget(self.details)
        root.addWidget(self.details_frame)

    def _toggle_details(self):
        self._set_details_visible(not self.details_frame.isVisible())

    def _set_details_visible(self, visible: bool):
        self.details_frame.setVisible(visible)
        self.more_button.setText("<< Less" if visible else "More >>")

    def _write_to_file(self):
        path = "adjust_die_corner_notification.txt"
        with open(path, "w", encoding="utf-8") as file:
            file.write(self.message.text().replace("<br>", "\n"))
            file.write("\n\n")
            file.write(self.details.toPlainText())
        self.setWindowTitle(f"Puma 9xxx -- Notification written to {path}")


class AdjustDieCornerViewDialog(QDialog):
    def __init__(self, mode, initial_die_corner=(0.0, 0.0), invalid_die=None,
                 origin_die=(28, 28), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Adjust Die Corner")
        self.page = parent if isinstance(parent, WaferMapSetupDialog) else None
        if self.page:
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(980, 760)
        self.mode = mode
        self.previous = tuple(initial_die_corner)
        self.marked_position = None
        self.offset_um = None
        self.updated_tests = None
        self.setStyleSheet(wafer_map_chrome())
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        left = QVBoxLayout()
        self.canvas = WaferMapCanvas(self)
        source = self.page.wafer_canvas if self.page else None
        if source:
            self.canvas.diameter = source.diameter
            self.canvas.set_wafer_fiducial(source.fiducial_orientation, source.fiducial_mark)
            self.canvas.set_die_values(source.pitch_width, source.pitch_height, source.die_count, source.definition_mode)
            self.canvas.set_edit_map_state(source.die_count, invalid_die, origin_die, self.page.allow_partial_die)
            self.canvas.die_corner_stage = self.previous
            self.canvas.stage_changed = self.page.set_stage_position
        else:
            self.canvas.stage_changed = self._move_standalone
        self.canvas.set_stage(*self.previous)
        self.canvas.move_pad.show()
        left.addWidget(self.canvas, 1)
        footer = QHBoxLayout()
        self.mark_button = QPushButton("Mark")
        self.mark_button.clicked.connect(self._mark_corner)
        self.finish_button = QPushButton("Finish")
        self.finish_button.setEnabled(False)
        self.finish_button.clicked.connect(self._finish)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        footer.addStretch()
        footer.addWidget(self.mark_button)
        footer.addWidget(self.finish_button)
        footer.addStretch()
        footer.addWidget(self.cancel_button)
        left.addLayout(footer)
        root.addLayout(left, 1)
        right = QVBoxLayout()
        self.old_corner = self._coordinate_row(right, "Previous Die Corner")
        self.old_corner.setText(self._coordinates(self.previous))
        self.new_corner = self._coordinate_row(right, "New Die Corner")
        self.offset_label = self._coordinate_row(right, "Die Corner Offset")
        right.addWidget(QLabel("High Mag Die Corner Image"))
        self.reference_image = QLabel()
        self.reference_image.setFixedSize(136, 136)
        self._show_reference()
        right.addWidget(self.reference_image)
        right.addStretch()
        right.addWidget(QLabel("Detailed Instructions"), alignment=Qt.AlignCenter)
        instructions = QTextEdit()
        instructions.setReadOnly(True)
        instructions.setMaximumHeight(122)
        instructions.setMinimumHeight(65)
        instructions.setPlainText(
            "1. Move the crosshair with Move Stage, Camera Image or Shift + click.\n"
            "2. Click Mark, then Finish.\n3. " + (
                "Shift moves the grid and test regions together." if mode == "shift" else
                "Change moves the grid while keeping test regions at their physical positions."
            )
        )
        right.addWidget(instructions, 1)
        self.message = QLabel("Mark the actual die corner.")
        self.message.setWordWrap(True)
        right.addWidget(self.message)
        panel = QWidget()
        panel.setLayout(right)
        panel.setFixedWidth(270)
        root.addWidget(panel)

    @staticmethod
    def _coordinate_row(layout, title):
        group = QFrame()
        group.setObjectName("groupPanel")
        row = QVBoxLayout(group)
        row.setContentsMargins(6, 3, 6, 4)
        label = QLabel(title + " (\u00b5m)")
        label.setProperty("blueTitle", True)
        row.addWidget(label)
        value = QLabel("")
        value.setAlignment(Qt.AlignCenter)
        row.addWidget(value)
        layout.addWidget(group)
        return value

    @staticmethod
    def _coordinates(point):
        return f"X  {point[0]:.3f}      Y  {point[1]:.3f}"

    def _move_standalone(self, x, y):
        stage_link.publish(x, y)
        self.canvas.set_stage(x, y)

    def _show_reference(self):
        from ..image_display.wafer_field import field_crop, wafer_field_pixmap

        photo = wafer_field_pixmap()
        image = QPixmap(136, 136)
        image.fill(QColor("#102894"))
        painter = QPainter(image)
        try:
            if photo is not None and not photo.isNull():
                crop = field_crop(*self.previous, photo.width(), photo.height(), 136, 136, high_mag=True)
                painter.drawPixmap(0, 0, 136, 136, photo, *crop)
            painter.setPen(QPen(QColor("#00e3ef"), 2))
            painter.drawLine(14, 68, 122, 68)
            painter.drawLine(68, 14, 68, 122)
        finally:
            painter.end()
        self.reference_image.setPixmap(image)

    def _mark_corner(self):
        point = self.canvas.stage_position
        if hypot(*point) > self.canvas.diameter / 2:
            QMessageBox.warning(self, self.windowTitle(), "Mark a point on the wafer.")
            return
        self.marked_position = point
        self.offset_um = tuple(new - old for new, old in zip(point, self.previous))
        self.new_corner.setText(self._coordinates(point))
        self.offset_label.setText(self._coordinates(self.offset_um))
        self.canvas.marked_corner = point
        self.canvas.update()
        self.finish_button.setEnabled(True)
        self.message.setText("Click Finish to review, or Mark to replace the point.")

    def _finish(self):
        if self.marked_position is None:
            return
        host = self.page._ancestor_with("current_recipe") if self.page else None
        tests = host.current_recipe.get("tests", []) if host else []
        indexes = range(len(tests))
        if host and hasattr(host, "_active_orientation_key"):
            key = host._active_orientation_key()
            indexes = [i for i, test in enumerate(tests)
                       if str(host._orientation_degrees(test.get("orientation", key))) == key]
        pitch = (self.canvas.pitch_width or 1, self.canvas.pitch_height or 1)
        try:
            self.updated_tests, self.adjustment_details = adjusted_tests(
                tests, indexes, self.mode, self.offset_um, pitch,
            )
        except (ValueError, TypeError, KeyError) as error:
            QMessageBox.warning(self, self.windowTitle(), f"Cannot adjust test geometry: {error}")
            return
        # The application allows interaction with other windows while dialogs are open.
        # Keep the marked point fixed through both steps of this review.
        self.mark_button.setEnabled(False)
        self.finish_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        try:
            notice = AdjustDieCornerNotificationDialog(self.mode, self)
            if notice.exec() != QDialog.Accepted:
                return
            result = QMessageBox.question(
                self, "Change die corner confirmation", "Do you want to commit the changes?",
                QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok,
            )
        finally:
            self.mark_button.setEnabled(True)
            self.finish_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
        if result == QMessageBox.Ok:
            self.accept()
        else:
            self.message.setText("No changes committed. Adjust the position and mark again.")


class _ReticleDimension(QLineEdit):
    """Keep invalid input visible until the operator corrects it."""

    def __init__(self, maximum, value):
        super().__init__()
        self._maximum = maximum
        self.setFixedWidth(43)
        self.setAlignment(Qt.AlignRight)
        self.setValue(value)

    def maximum(self):
        return self._maximum

    def setValue(self, value):
        self.setText(str(min(self._maximum, max(1, int(value)))))

    def value(self):
        text = self.text().strip()
        if text.isascii() and text.isdecimal() and len(text) <= 9:
            number = int(text)
            if 1 <= number <= self._maximum:
                return number
        return None


class ReticleSizeDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        reticle_qualification: bool = False,
        reticle_width: int = 1,
        reticle_height: int = 1,
        reference_die=(29, 9),
        invalid_die=None,
        origin_die=(28, 28),
        max_width: Optional[int] = None,
        max_height: Optional[int] = None,
        pitch_width: float = 0.0,
        pitch_height: float = 0.0,
    ):
        super().__init__(parent)
        self.setWindowTitle("Reticle Qualification/Definition")
        if isinstance(parent, WaferMapSetupDialog):
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(1160, 820)
        self.reference_selected = bool(reticle_qualification)
        self.setStyleSheet(wafer_map_chrome())
        self.canvas = ReticleSizeCanvas(
            self, reference_die, invalid_die or set(), origin_die,
            pitch_width=pitch_width, pitch_height=pitch_height,
        )
        self.max_width = max(1, min(max_width or self.canvas.columns, self.canvas.columns))
        self.max_height = max(1, min(max_height or self.canvas.rows, self.canvas.rows))
        self._initial_reference = self.canvas.reference_die
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(10)
        left = QVBoxLayout()
        left.addWidget(self.canvas, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 12, 0, 12)
        footer.addStretch(1)
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self._finish)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        for button in (self.finish_button, self.cancel_button):
            button.setFixedWidth(82)
            button.setAutoDefault(False)
            footer.addWidget(button)
        footer.setSpacing(24)
        footer.addStretch(1)
        left.addLayout(footer)
        root.addLayout(left, 1)
        root.addWidget(self._right_panel(reticle_qualification, reticle_width, reticle_height))
        self._refresh_reference_label()
        self._update_reticle_from_controls()

    def _right_panel(self, qualification: bool, width: int, height: int) -> QFrame:
        panel = QFrame()
        panel.setMinimumWidth(282)
        panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        definition = QFrame()
        definition.setObjectName("groupPanel")
        grid = QGridLayout(definition)
        grid.setContentsMargins(10, 4, 10, 12)
        grid.setVerticalSpacing(14)
        title = QLabel("Reticle Definition")
        title.setProperty("blueTitle", True)
        grid.addWidget(title, 0, 0, 1, 4)
        self.reticle_qualification = QCheckBox("Reticle Qualification")
        self.reticle_qualification.setChecked(qualification)
        grid.addWidget(self.reticle_qualification, 1, 0, 1, 4)
        grid.addWidget(QLabel("Reticle Size ( Width x Height ):"), 2, 0)
        self.reticle_width = _ReticleDimension(self.max_width, width if qualification else 1)
        self.reticle_height = _ReticleDimension(self.max_height, height if qualification else 1)
        grid.addWidget(self.reticle_width, 2, 1)
        grid.addWidget(QLabel("x"), 2, 2, alignment=Qt.AlignCenter)
        grid.addWidget(self.reticle_height, 2, 3)
        grid.addWidget(QLabel("Reference Die (Row, Column):"), 3, 0)
        self.reference_die_label = QLabel("")
        self.reference_die_label.setFrameStyle(QFrame.Panel | QFrame.Sunken)
        self.reference_die_label.setMargin(3)
        grid.addWidget(self.reference_die_label, 3, 1, 1, 3, alignment=Qt.AlignLeft)
        layout.addWidget(definition)
        self.reticle_qualification.toggled.connect(self._toggle_qualification)
        for field, name in ((self.reticle_width, "Width"), (self.reticle_height, "Height")):
            field.setAccessibleName("Reticle " + name)
            field.textChanged.connect(self._update_reticle_from_controls)
            field.returnPressed.connect(self._validate_dimensions)
        layout.addWidget(QLabel("Legend"), alignment=Qt.AlignCenter)
        layout.addWidget(self._legend_panel())
        layout.addStretch(1)
        layout.addWidget(QLabel("Detailed Instructions"), alignment=Qt.AlignCenter)
        self.instructions = QLabel()
        self.instructions.setObjectName("reticleInstructions")
        self.instructions.setStyleSheet("QLabel#reticleInstructions { background: white; border: 1px solid #8d9cb0; }")
        self.instructions.setMargin(6)
        self.instructions.setWordWrap(True)
        self.instructions.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.instructions.setMinimumHeight(86)
        layout.addWidget(self.instructions)
        return panel

    def _legend_panel(self):
        panel = QFrame()
        panel.setObjectName("reticleLegend")
        panel.setStyleSheet("QFrame#reticleLegend { background: white; border: 1px solid #8d9cb0; }")
        grid = QGridLayout(panel)
        grid.setContentsMargins(6, 6, 6, 6)
        items = (
            ("white", "1px solid #d00000", "Stage Mark"),
            ("#c0c0c0", "1px solid #666666", "Valid Die"),
            ("#c0c0c0", "1px dashed black", "Origin Die"),
            ("#c0c0c0", "1px dashed red", "Reference die for reticles"),
            ("#c0c0c0", "2px solid #165f65", "Reticle"),
        )
        for index, (color, border, text) in enumerate(items):
            row, col = divmod(index, 2)
            marker = QLabel("+" if index == 0 else "")
            marker.setAlignment(Qt.AlignCenter)
            marker.setFixedSize(15, 15)
            marker.setStyleSheet(f"background: {color}; border: {border}; color: red;")
            grid.addWidget(marker, row, col * 2)
            grid.addWidget(QLabel(text), row, col * 2 + 1)
        grid.setRowStretch(3, 1)
        panel.setMinimumHeight(100)
        return panel

    def _invalid_dimension(self):
        for field, name in ((self.reticle_width, "width"), (self.reticle_height, "height")):
            if field.value() is None:
                return field, f"Enter an integer from 1 to {field.maximum()} for reticle {name}."
        return None

    def _validate_dimensions(self):
        error = self._invalid_dimension()
        if error:
            field, message = error
            QMessageBox.warning(self, self.windowTitle(), message)
            field.setFocus()
            field.selectAll()
            return False
        return True

    def set_reference_die(self, die):
        if not self.reticle_qualification.isChecked() or not self._validate_dimensions():
            return
        self.canvas.reference_die = die
        self.reference_selected = True
        self._refresh_reference_label()
        self._update_reticle_from_controls()

    def _finish(self):
        if self.reticle_qualification.isChecked():
            if not self._validate_dimensions():
                return
            if not self.reference_selected:
                QMessageBox.warning(self, self.windowTitle(), "Click a die to mark the reference die before finishing.")
                return
        self.accept()

    def _refresh_reference_label(self):
        col, row = self.canvas.reference_die
        self.reference_die_label.setText(f"{row}, {col}")

    def _toggle_qualification(self, enabled):
        if not enabled:
            self.reference_selected = False
            self.canvas.reference_die = self._initial_reference
            self._refresh_reference_label()
            self.reticle_width.setValue(1)
            self.reticle_height.setValue(1)
        self._update_reticle_from_controls()

    def _update_reticle_from_controls(self):
        enabled = self.reticle_qualification.isChecked()
        self.reticle_width.setEnabled(enabled)
        self.reticle_height.setEnabled(enabled)
        error = self._invalid_dimension()
        self.canvas.reticle_enabled = enabled and self.reference_selected and not error
        self.canvas.reticle_width = self.reticle_width.value() or 1
        self.canvas.reticle_height = self.reticle_height.value() or 1
        self.instructions.setText(error[1] if error else (
            "Enter the reticle width and height and click on a die for the reference die "
            "(lower left corner) for reticles."
        ))
        self.canvas.update()

    def reject(self):
        result = QMessageBox.information(
            self,
            "Puma 9xxx -- Msg 4002004AH (1073872970)",
            "Changes during this session will be discarded. Continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if result == QMessageBox.Yes:
            super().reject()


def _paint_reticle_fields(painter, wafer, grid, dimensions, reference, width, height, color="#165f65"):
    x, y, side = wafer
    gx, gy, w, h = grid
    columns, rows = dimensions
    vertical, horizontal = reticle_boundaries(columns, rows, reference, width, height)
    painter.save()
    painter.setClipRegion(QRegion(x, y, side, side, QRegion.Ellipse))
    painter.setRenderHint(QPainter.Antialiasing, False)
    painter.setPen(QPen(QColor(color), 0))
    for col in vertical:
        px = round(gx + col * w)
        painter.drawLine(px, round(gy), px, round(gy + rows * h))
    for row in horizontal:
        py = round(gy + row * h)
        painter.drawLine(round(gx), py, round(gx + columns * w), py)
    painter.restore()


def _paint_die_outline(painter, grid, die, color, inset=1):
    gx, gy, w, h = grid
    col, row = die
    left, top = round(gx + col * w), round(gy + row * h)
    right, bottom = round(gx + (col + 1) * w), round(gy + (row + 1) * h)
    painter.setPen(QPen(QColor(color), 1, Qt.DashLine))
    painter.setBrush(Qt.NoBrush)
    painter.drawRect(left + inset, top + inset, max(1, right-left-2*inset), max(1, bottom-top-2*inset))


class ReticleSizeCanvas(QWidget):
    def __init__(self, dialog, reference_die, invalid_die, origin_die, *, pitch_width=0.0, pitch_height=0.0):
        super().__init__(dialog)
        self.dialog = dialog
        stage_link.follow_shared_stage(self)
        self.setMinimumSize(320, 280)
        source = getattr(dialog.parentWidget(), "wafer_canvas", None)
        self.diameter = getattr(source, "diameter", WAFER_DIAMETER_UM)
        self.corner = getattr(source, "die_corner_stage", None)
        self.orientation = getattr(source, "fiducial_orientation", 180)
        self.pitch_width = float(pitch_width)
        self.pitch_height = float(pitch_height)
        self.columns, self.rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        self.reference_die = self._bounded_die(reference_die)
        self.invalid_die = set(invalid_die)
        self.origin_die = self._bounded_die(origin_die)
        self.reticle_enabled = False
        self.reticle_width = 1
        self.reticle_height = 1

    def _bounded_die(self, die):
        col, row = die
        return (
            max(0, min(self.columns - 1, int(col))),
            max(0, min(self.rows - 1, int(row))),
        )

    def _grid_geometry(self, x, y, side):
        return _die_grid_geometry(x, y, side, self.diameter, self.columns, self.rows,
                                  self.pitch_width, self.pitch_height, self.corner, self.origin_die)

    def _wafer_geometry(self):
        side = min(self.width(), self.height()) - 36
        return (self.width() - side) // 2, (self.height() - side) // 2, side

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.dialog.reticle_qualification.isChecked():
            die = self._die_at_position(EditMapCanvas._event_position(event))
            if die is not None:
                self.dialog.set_reference_die(die)

    def _die_at_position(self, position):
        x, y, side = self._wafer_geometry()
        px, py = position
        if hypot(px - x - side / 2, py - y - side / 2) > side / 2:
            return None
        gx, gy, w, h = self._grid_geometry(x, y, side)
        col, row = floor((px - gx) / w), floor((py - gy) / h)
        if 0 <= col < self.columns and 0 <= row < self.rows:
            return col, row
        return None

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#808080"))
            painter.setPen(QPen(QColor("#444444"), 1))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            wafer = self._wafer_geometry()
            x, y, side = wafer
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(x, y, side, side)
            grid = self._grid_geometry(x, y, side)
            gx, gy, w, h = grid
            painter.save()
            painter.setClipRegion(QRegion(x, y, side, side, QRegion.Ellipse))
            # Clip edge dies to the wafer. Invalid die retain their place in the field lattice.
            valid = QColor("#c0c0c0")
            for row in range(self.rows):
                top = round(gy + row * h)
                bottom = round(gy + (row + 1) * h)
                for col in range(self.columns):
                    if (col, row) in self.invalid_die:
                        continue
                    left = round(gx + col * w)
                    right = round(gx + (col + 1) * w)
                    painter.fillRect(left, top, max(1, right-left-1), max(1, bottom-top-1), valid)
            if self.reticle_enabled:
                _paint_reticle_fields(painter, wafer, grid, (self.columns, self.rows),
                                       self.reference_die, self.reticle_width, self.reticle_height,
                                       display_colors(self, "Setup").get("Reticle", "#165f65"))
            _paint_die_outline(painter, grid, self.origin_die, display_colors(self, "Setup").get("Origin Die", "#222222"))
            if self.reticle_enabled:
                inset = 2 if self.reference_die == self.origin_die else 1
                _paint_die_outline(painter, grid, self.reference_die, display_colors(self, "Setup").get("Reference die for reticles", "#e00000"), inset)
            painter.restore()
            paint_shared_stage(painter, x + side/2, y + side/2, side/2)
            # Only mark the rim, so the fiducial does not cover the partial fields.
            dx, dy = {0: (0, -1), 90: (1, 0), 180: (0, 1), 270: (-1, 0)}[self.orientation]
            notch_x = round(x + side * (1 + dx) / 2)
            notch_y = round(y + side * (1 + dy) / 2)
            painter.setBrush(QColor("#808080"))
            painter.setPen(QPen(QColor("#444444"), 1))
            painter.drawEllipse(notch_x - 4, notch_y - 4, 8, 8)
        finally:
            painter.end()


class _WaferMapMovePad(QFrame):
    """Move Stage pad. Up decreases stage Y, matching the camera arrows."""

    def __init__(self, canvas: QWidget):
        super().__init__(canvas)
        from puma_ui.modules.wafer_alignment.dialogs import install_alignment_move_pad

        self.canvas = canvas
        install_alignment_move_pad(self, self._nudge)

    def _nudge(self, dx: int, dy: int):
        from puma_ui.modules.wafer_alignment.dialogs import alignment_stage_step

        step = alignment_stage_step(self.step.currentText())
        x_value, y_value = self.canvas.stage_position
        if callable(self.canvas.stage_changed):
            self.canvas.stage_changed(x_value + dx * step, y_value + dy * step)


class WaferMapCanvas(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.diameter = WAFER_DIAMETER_UM
        self.grid_defined = False
        self.pitch_width = 0.0
        self.pitch_height = 0.0
        self.die_count = 0
        self.definition_mode = ""
        self.scribe_lines_defined = False
        self.scribe_x = 0.0
        self.scribe_y = 0.0
        self.edit_map_applied = False
        self.invalid_die = set()
        self.origin_die = (28, 28)
        self.allow_partial_die = True
        self.reticle_enabled = False
        self.reticle_width = 1
        self.reticle_height = 1
        self.reference_die = (9, 29)
        self.adjust_die_corner_mode = ""
        self.adjusted_die_corner = (28, 28)
        self.fiducial_orientation = 180
        self.fiducial_mark = "notch"
        self.die_corner_stage = None
        self.marked_corner = None
        self.stage_position = (0.0, 0.0)
        self.stage_changed = None
        self.view_scale = 1.0
        self.site_selection = False
        self.site_marks = []
        self.show_partial_die_grid = False
        self.high_magnification = False
        self.scribe_mode = False
        self.scribe_marks = []
        self._drag_origin = None
        self.move_pad = _WaferMapMovePad(self)
        self.move_pad.hide()

    def set_wafer_fiducial(self, orientation=180, mark="notch"):
        """0 is up, 90 right, 180 down, 270 left. A flat mark draws a chord; otherwise a notch."""
        text = str(mark or "notch").lower()
        try:
            degrees = int(str(orientation).split()[0]) % 360
        except (TypeError, ValueError):
            degrees = 180
        self.fiducial_orientation = degrees if degrees in (0, 90, 180, 270) else 180
        self.fiducial_mark = "flat" if "flat" in text else "notch"
        self.update()

    def set_die_values(self, pitch_width: float, pitch_height: float, die_count: int, mode: str):
        self.grid_defined = True
        self.scribe_lines_defined = False
        self.scribe_x = self.scribe_y = 0.0
        self.pitch_width = pitch_width
        self.pitch_height = pitch_height
        self.die_count = die_count
        self.definition_mode = mode
        self.edit_map_applied = False
        self.invalid_die.clear()
        self.origin_die = centered_die_origin(*die_grid_dimensions(pitch_width, pitch_height, self.diameter))
        self.reference_die = self.origin_die
        self.update()

    def set_scribe_lines(self, scribe_x: float, scribe_y: float):
        self.scribe_lines_defined = True
        self.scribe_x = scribe_x
        self.scribe_y = scribe_y
        self.update()

    def set_edit_map_state(self, die_count: int, invalid_die, origin_die, allow_partial_die: bool):
        self.grid_defined = True
        self.edit_map_applied = True
        self.die_count = die_count
        self.invalid_die = set(invalid_die)
        self.origin_die = origin_die
        self.allow_partial_die = allow_partial_die
        if not self.definition_mode:
            self.definition_mode = "wafer_map"
        self.update()

    def set_reticle_state(self, enabled: bool, width: int, height: int, reference_die):
        self.grid_defined = True
        self.reticle_enabled = enabled
        self.reticle_width = max(1, width)
        self.reticle_height = max(1, height)
        self.reference_die = reference_die
        if not self.definition_mode:
            self.definition_mode = "wafer_map"
        self.update()

    def set_adjust_die_corner_state(self, mode: str, die_corner):
        self.grid_defined = True
        self.edit_map_applied = True
        self.adjust_die_corner_mode = mode
        self.adjusted_die_corner = die_corner
        if not self.definition_mode:
            self.definition_mode = "wafer_map"
        self.update()

    def count_valid_die(self):
        cols, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        radius = self.diameter / 2
        gx, gy, w, h = _die_grid_geometry(-radius, -radius, self.diameter, self.diameter, cols, rows,
                                          self.pitch_width, self.pitch_height, self.die_corner_stage, self.origin_die)
        inside = (EditMapCanvas._rect_intersects_circle if self.allow_partial_die
                  else EditMapCanvas._rect_inside_circle)
        return sum(
            1 for col in range(cols) for row in range(rows)
            if (col, row) not in self.invalid_die and
            inside((gx + col*w, gy + row*h, gx + (col+1)*w, gy + (row+1)*h), 0, 0, radius)
        )

    def set_stage(self, x_value: float, y_value: float):
        self.stage_position = (float(x_value), float(y_value))
        self.update()

    def set_site_selection(self, active: bool):
        self.site_selection = bool(active)
        self._show_move_pad()
        if not self.site_selection:
            self.site_marks = []
            self.show_partial_die_grid = False
            self.high_magnification = False
        self.update()

    def set_scribe_mode(self, active: bool):
        self.scribe_mode = bool(active)
        if self.scribe_mode:
            self.view_scale = max(self.view_scale, 8.0)
        else:
            self.view_scale = 1.0
            self.scribe_marks = []
        self._show_move_pad()
        self.update()

    def _show_move_pad(self):
        self.move_pad.setVisible(self.site_selection or self.scribe_mode)
        if self.move_pad.isVisible():
            self._place_move_pad()
            self.move_pad.raise_()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place_move_pad()

    def _place_move_pad(self):
        self.move_pad.move(12, max(12, self.height() - self.move_pad.height() - 12))

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() != Qt.LeftButton:
            return
        point = event.position() if hasattr(event, "position") else event.pos()
        if event.modifiers() & Qt.ShiftModifier:
            stage_x, stage_y = self._stage_from_screen(point.x(), point.y())
            if callable(self.stage_changed):
                self.stage_changed(stage_x, stage_y)
            return
        if not self.site_selection:
            return
        self._drag_origin = (point.x(), point.y())

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self._drag_origin is None:
            return
        point = event.position() if hasattr(event, "position") else event.pos()
        x1, y1 = self._drag_origin
        self._drag_origin = None
        width = abs(point.x() - x1)
        height = abs(point.y() - y1)
        if width < 12 or height < 12 or not self.site_selection:
            return
        stage_x, stage_y = self._stage_from_screen((x1 + point.x()) / 2, (y1 + point.y()) / 2)
        self.view_scale = max(self.view_scale, min(self.width() / width, self.height() / height))
        if callable(self.stage_changed):
            self.stage_changed(stage_x, stage_y)
        self.update()

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key_Escape:
            self.view_scale = 1.0
            self.update()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor(PALETTE["window"]))
            painter.save()
            self._apply_view_transform(painter)

            frame = self.rect().adjusted(8, 8, -8, -8)
            side = min(frame.width(), frame.height())
            x = frame.center().x() - side // 2
            y = frame.center().y() - side // 2
            painter.fillRect(x, y, side, side, QColor(display_colors(self, "Setup").get("Wafer Exterior", "#858583")))
            painter.setPen(QPen(QColor("#4f4f4f"), 1))
            painter.drawRect(x, y, side, side)

            wafer_side = int(side * 0.93)
            wafer_x = x + (side - wafer_side) // 2
            wafer_y = y + (side - wafer_side) // 2
            if y + side - (wafer_y + wafer_side) > 4:
                wafer_y += 4
            painter.setBrush(QColor(display_colors(self, "Setup").get("Wafer Interior", "#ffffff")))
            painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Wafer Border", "#5e5e5e")), 1))
            painter.drawEllipse(wafer_x, wafer_y, wafer_side, wafer_side)
            if self.grid_defined:
                self._draw_die_grid(painter, wafer_x, wafer_y, wafer_side)
                if self.scribe_lines_defined and not (self.site_selection or self.scribe_mode):
                    self._draw_scribe_lines(painter, wafer_x, wafer_y, wafer_side)
                if self.reticle_enabled:
                    self._draw_reticle_fields(painter, wafer_x, wafer_y, wafer_side)
                self._draw_origin_and_reticle(painter, wafer_x, wafer_y, wafer_side)
                if self.adjust_die_corner_mode or self.marked_corner is not None:
                    self._draw_adjusted_die_corner(painter, wafer_x, wafer_y, wafer_side)
            self._paint_blank_fiducial(painter, wafer_x, wafer_y, wafer_side)
            if self.site_selection:
                self._draw_marked_sites(painter, wafer_x, wafer_y, wafer_side)
            elif self.grid_defined or self.scribe_mode:
                paint_shared_stage(
                    painter,
                    wafer_x + wafer_side / 2.0,
                    wafer_y + wafer_side / 2.0,
                    wafer_side / 2.0,
                    display_colors(self, "Setup").get("Stage Mark", "#d00000"),
                )
                if self.scribe_mode:
                    self._draw_scribe_marks(painter)
            painter.restore()
        finally:
            painter.end()

    def _draw_scribe_marks(self, painter: QPainter):
        labels = ("1st scribe site", "2nd scribe site")
        for index, point in enumerate(self.scribe_marks):
            px, py = self._screen_from_stage(*point)
            painter.setPen(QPen(QColor("#d00000"), 2))
            painter.drawLine(int(px) - 8, int(py), int(px) + 8, int(py))
            painter.drawLine(int(px), int(py) - 8, int(px), int(py) + 8)
            painter.setPen(QPen(QColor("#111111"), 1))
            painter.drawText(int(px) + 12, int(py) - 8, labels[index])

    def _wafer_geometry(self):
        frame = self.rect().adjusted(8, 8, -8, -8)
        side = min(frame.width(), frame.height())
        x = frame.center().x() - side // 2
        y = frame.center().y() - side // 2
        wafer_side = int(side * 0.93)
        wafer_x = x + (side - wafer_side) // 2
        wafer_y = y + (side - wafer_side) // 2
        if y + side - (wafer_y + wafer_side) > 4:
            wafer_y += 4
        return wafer_x, wafer_y, wafer_side

    def _view_scale(self) -> float:
        scale = max(1.0, float(self.view_scale))
        if self.high_magnification:
            scale = max(scale, 8.0)
        return scale

    def _apply_view_transform(self, painter: QPainter):
        scale = self._view_scale()
        if scale <= 1.01:
            return
        focus_x, focus_y = self._screen_from_stage(*self.stage_position)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(scale, scale)
        painter.translate(-focus_x, -focus_y)

    def _screen_from_stage(self, stage_x: float, stage_y: float):
        from ..stage_link import screen_from_stage

        wafer_x, wafer_y, wafer_side = self._wafer_geometry()
        radius = wafer_side / 2
        return screen_from_stage(stage_x, stage_y, wafer_x + radius, wafer_y + radius, radius)

    def _stage_from_screen(self, screen_x: float, screen_y: float):
        scale = self._view_scale()
        if scale > 1.01:
            focus_x, focus_y = self._screen_from_stage(*self.stage_position)
            screen_x = focus_x + (float(screen_x) - self.width() / 2) / scale
            screen_y = focus_y + (float(screen_y) - self.height() / 2) / scale
        from ..stage_link import stage_from_screen

        wafer_x, wafer_y, wafer_side = self._wafer_geometry()
        radius = max(wafer_side / 2, 1.0)
        return stage_from_screen(screen_x, screen_y, wafer_x + radius, wafer_y + radius, radius)

    def _grid_origin(self, wafer_x, wafer_y, wafer_side, cell_w, cell_h, columns, rows):
        if self.die_corner_stage is not None:
            corner_x, corner_y = self._screen_from_stage(*self.die_corner_stage)
            origin_col, origin_row = self.origin_die
            return corner_x - origin_col * cell_w, corner_y - origin_row * cell_h
        return (
            wafer_x + wafer_side / 2 - columns * cell_w / 2,
            wafer_y + wafer_side / 2 - rows * cell_h / 2,
        )

    def _draw_marked_sites(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        if self.show_partial_die_grid and len(self.site_marks) >= 2:
            self._draw_live_die_grid(painter, wafer_x, wafer_y, wafer_side)
        painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Marked Site", "#111111")), 1))
        for index, point in enumerate(self.site_marks, start=1):
            px, py = self._screen_from_stage(*point)
            painter.drawLine(int(px) - 7, int(py), int(px) + 7, int(py))
            painter.drawLine(int(px), int(py) - 7, int(px), int(py) + 7)
            painter.drawText(int(px) + 8, int(py) - 4, str(index))
        px, py = self._screen_from_stage(*self.stage_position)
        painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Stage Mark", "#d00000")), 2))
        painter.drawLine(int(px) - 14, int(py), int(px) + 14, int(py))
        painter.drawLine(int(px), int(py) - 14, int(px), int(py) + 14)

    def _draw_live_die_grid(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        x1, y1 = self._screen_from_stage(*self.site_marks[0])
        x2, y2 = self._screen_from_stage(*self.site_marks[1])
        cell_w = x2 - x1
        cell_h = y2 - y1
        if abs(cell_w) < 2 and abs(cell_h) < 2:
            return
        radius = wafer_side / 2
        center_x = wafer_x + radius
        center_y = wafer_y + radius
        painter.save()
        painter.setClipRegion(QRegion(wafer_x, wafer_y, wafer_side, wafer_side, QRegion.Ellipse))
        painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Die Definition Grid", "#8a8a8a")), 1, Qt.DotLine))
        steps = 40
        for column in range(-steps, steps + 1):
            x = x1 + column * cell_w
            if (x - center_x) ** 2 <= radius * radius:
                painter.drawLine(int(x), int(center_y - radius), int(x), int(center_y + radius))
        for row in range(-steps, steps + 1):
            y = y1 + row * cell_h
            if (y - center_y) ** 2 <= radius * radius:
                painter.drawLine(int(center_x - radius), int(y), int(center_x + radius), int(y))
        painter.restore()

    def _paint_blank_fiducial(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        """Cut the recipe notch or flat out of the white wafer so the gray field shows through."""
        direction = {0: (0.0, -1.0), 90: (1.0, 0.0), 180: (0.0, 1.0), 270: (-1.0, 0.0)}[
            self.fiducial_orientation
        ]
        dx, dy = direction
        px, py = -dy, dx
        radius = wafer_side / 2
        center_x = wafer_x + radius
        center_y = wafer_y + radius
        if self.fiducial_mark == "flat":
            depth = wafer_side * 0.045
            inner = radius - depth
            half = (max(radius * radius - inner * inner, 0.0) ** 0.5) + 2
        else:
            depth = wafer_side * 0.028
            half = wafer_side * 0.045
            inner = radius - depth
        reach = radius + 6
        path = QPainterPath()
        if self.fiducial_mark == "flat":
            path.moveTo(center_x + dx * inner + px * half, center_y + dy * inner + py * half)
            path.lineTo(center_x + dx * reach + px * half, center_y + dy * reach + py * half)
            path.lineTo(center_x + dx * reach - px * half, center_y + dy * reach - py * half)
            path.lineTo(center_x + dx * inner - px * half, center_y + dy * inner - py * half)
        else:
            path.moveTo(center_x + dx * reach + px * half, center_y + dy * reach + py * half)
            path.lineTo(center_x + dx * inner, center_y + dy * inner)
            path.lineTo(center_x + dx * reach - px * half, center_y + dy * reach - py * half)
        path.closeSubpath()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(display_colors(self, "Setup").get("Wafer Exterior", "#858583")))
        painter.drawPath(path)
        painter.restore()

    def _draw_die_grid(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        cols, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        cell_w = wafer_side * max(self.pitch_width, 1.0) / self.diameter
        cell_h = wafer_side * max(self.pitch_height, 1.0) / self.diameter
        center_x = wafer_x + wafer_side / 2
        center_y = wafer_y + wafer_side / 2
        grid_x, grid_y = self._grid_origin(wafer_x, wafer_y, wafer_side, cell_w, cell_h, cols, rows)
        radius = wafer_side / 2
        painter.save()
        painter.setClipRegion(QRegion(wafer_x, wafer_y, wafer_side, wafer_side, QRegion.Ellipse))
        # Adjacent cells share one grid edge, without a white gutter.
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Die Definition Grid", "#aaaaaa")), 0))
        painter.setBrush(QColor("#eeeeee"))
        inside = (EditMapCanvas._rect_intersects_circle if self.allow_partial_die
                  else EditMapCanvas._rect_inside_circle)
        for col in range(cols):
            for row in range(rows):
                die_x = grid_x + col * cell_w
                die_y = grid_y + row * cell_h
                bounds = (die_x, die_y, die_x + cell_w, die_y + cell_h)
                if inside(bounds, center_x, center_y, radius):
                    if self.edit_map_applied and (col, row) in self.invalid_die:
                        continue
                    left, top = round(die_x), round(die_y)
                    painter.drawRect(left, top, round(die_x + cell_w) - left, round(die_y + cell_h) - top)
        painter.restore()

    def _draw_origin_and_reticle(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        columns, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        cell_w = wafer_side * max(self.pitch_width, 1.0) / self.diameter
        cell_h = wafer_side * max(self.pitch_height, 1.0) / self.diameter
        grid_x, grid_y = self._grid_origin(wafer_x, wafer_y, wafer_side, cell_w, cell_h, columns, rows)
        grid = (grid_x, grid_y, cell_w, cell_h)
        painter.save()
        painter.setClipRegion(QRegion(wafer_x, wafer_y, wafer_side, wafer_side, QRegion.Ellipse))
        _paint_die_outline(painter, grid, self.origin_die, display_colors(self, "Setup").get("Origin Die", "#222222"))
        if self.reticle_enabled:
            inset = 2 if self.reference_die == self.origin_die else 1
            _paint_die_outline(painter, grid, self.reference_die, display_colors(self, "Setup").get("Reference die for reticles", "#e00000"), inset)
        painter.restore()

    def _draw_scribe_lines(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        columns, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        scale = wafer_side / self.diameter
        cell_w, cell_h = self.pitch_width * scale, self.pitch_height * scale
        grid_x, grid_y = self._grid_origin(wafer_x, wafer_y, wafer_side, cell_w, cell_h, columns, rows)
        painter.save()
        painter.setClipRegion(QRegion(wafer_x, wafer_y, wafer_side, wafer_side, QRegion.Ellipse))
        # Center each street on the shared die edge, even with an offset Mark Site.
        if self.scribe_x > 0:
            painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Street", "#ffffff")), max(2, round(self.scribe_x * scale))))
            for col in range(1, columns):
                x = round(grid_x + col * cell_w)
                painter.drawLine(x, round(grid_y), x, round(grid_y + rows * cell_h))
        if self.scribe_y > 0:
            painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Street", "#ffffff")), max(2, round(self.scribe_y * scale))))
            for row in range(1, rows):
                y = round(grid_y + row * cell_h)
                painter.drawLine(round(grid_x), y, round(grid_x + columns * cell_w), y)
        painter.restore()

    def _draw_reticle_fields(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        columns, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        cell_w = wafer_side * max(self.pitch_width, 1.0) / self.diameter
        cell_h = wafer_side * max(self.pitch_height, 1.0) / self.diameter
        grid_x, grid_y = self._grid_origin(wafer_x, wafer_y, wafer_side, cell_w, cell_h, columns, rows)
        _paint_reticle_fields(
            painter, (wafer_x, wafer_y, wafer_side), (grid_x, grid_y, cell_w, cell_h),
            (columns, rows), self.reference_die, self.reticle_width, self.reticle_height,
            display_colors(self, "Setup").get("Reticle", "#165f65"),
        )

    def _draw_adjusted_die_corner(self, painter: QPainter, wafer_x: int, wafer_y: int, wafer_side: int):
        columns, rows = die_grid_dimensions(self.pitch_width, self.pitch_height, self.diameter)
        cell_w = wafer_side * max(self.pitch_width, 1.0) / self.diameter
        cell_h = wafer_side * max(self.pitch_height, 1.0) / self.diameter
        grid_x, grid_y = self._grid_origin(wafer_x, wafer_y, wafer_side, cell_w, cell_h, columns, rows)
        point = self.marked_corner or self.die_corner_stage
        if point is not None:
            px, py = map(round, self._screen_from_stage(*point))
        else:
            col, row = self.adjusted_die_corner
            px = round(grid_x + col * cell_w)
            py = round(grid_y + row * cell_h)
        painter.setPen(QPen(QColor(display_colors(self, "Setup").get("Actual Die Corner", "#31c96b")), 2))
        painter.drawLine(px - 12, py, px + 12, py)
        painter.drawLine(px, py - 12, px, py + 12)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(px - 9, py - 9, 18, 18)

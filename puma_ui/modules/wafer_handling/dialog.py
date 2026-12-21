from __future__ import annotations

from typing import Dict, Optional

from ...qt_compat import (
    QApplication,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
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
    QScrollArea,
    QSize,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QTimer,
    Qt,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from ...widgets import StatusDot, WaferDisk, paint_slot_wafer_symbol, wafer_disk_with_notch, wafer_thumbnail_kind
from ..wafer_properties.dialogs import DEFAULT_WAFER_PROPERTIES, EditLayerDatabaseDialog
from ..system_status.dialog import normalize_transfer_settings
from .operation import TimedWaferOperation, WaferOperationStatusDialog, operation_status_text, semi_wafer_id

LOAD_PORTS = (1, 2)
_LAMP_ON = "#3cbf4a"
_LAMP_OFF = "#6a6a6a"


def _loaded_wafer_symbol(origin_x: float, origin_y: float, size: float, orientation: int):
    """Green loaded-wafer disk with a small V notch at the current orientation."""
    return wafer_disk_with_notch(origin_x, origin_y, size, orientation)


def _lamp_style(lit: bool) -> str:
    color = _LAMP_ON if lit else _LAMP_OFF
    return f"background: {color}; border-radius: 5px; border: 1px solid #3a3a3a;"


def _operation_icon(kind: str, size: int = 28) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    if kind == "load":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1a1a1a"))
        painter.drawEllipse(4, 4, size - 8, size - 8)
    elif kind == "load-align":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1a1a1a"))
        painter.drawEllipse(4, 4, size - 8, size - 8)
        painter.setPen(QPen(QColor("#e8e8e8"), 2))
        painter.drawLine(8, size // 2 - 3, size - 8, size // 2 - 3)
        painter.drawLine(8, size // 2 + 3, size - 8, size // 2 + 3)
    elif kind == "align":
        painter.setPen(QPen(QColor("#8a8a8a"), 3, Qt.SolidLine, Qt.FlatCap))
        painter.drawLine(5, size // 2 - 4, size - 5, size // 2 - 4)
        painter.drawLine(5, size // 2 + 4, size - 5, size // 2 + 4)
    elif kind == "unload":
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#8a8a8a"), 2))
        painter.drawEllipse(2, 2, size - 4, size - 4)
    painter.end()
    return QIcon(pixmap)


class _OrientationMark(QWidget):
    """Gray wafer disk whose notch shows Up, Right, Down, or Left."""

    def __init__(self, angle: int, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.angle = angle
        self.chosen = False
        self.radio = None
        self.setFixedSize(42, 30)

    def set_chosen(self, chosen: bool):
        if self.chosen != chosen:
            self.chosen = chosen
            self.update()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if self.radio is not None and self.radio.isEnabled():
            self.radio.click()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        size = 26.0
        origin_x = (self.width() - size) / 2
        origin_y = 1.0
        path = _loaded_wafer_symbol(origin_x, origin_y, size, self.angle)
        painter.setPen(QPen(QColor("#222222"), 1))
        painter.setBrush(QColor("#242424") if self.chosen else QColor("#8d8d8d"))
        painter.drawPath(path)
        painter.end()


class MatchingStack(QStackedWidget):
    def sizeHint(self):  # noqa: N802 - Qt override
        return self._largest("sizeHint")

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return self._largest("minimumSizeHint")

    def _largest(self, method: str) -> QSize:
        result = QSize(0, 0)
        for index in range(self.count()):
            result = result.expandedTo(getattr(self.widget(index), method)())
        return result


def recipe_laser_power_sensitive(recipe) -> Optional[bool]:
    """The Wafer Properties mark, or None when the recipe does not set one."""
    properties = (recipe or {}).get("wafer_properties") if isinstance(recipe, dict) else None
    if isinstance(properties, dict) and "laser_power_sensitive" in properties:
        return bool(properties.get("laser_power_sensitive"))
    return None


def config_laser_power_sensitive(preferences=None, config_path=None) -> bool:
    from ..run_control.models import config_tag

    value = config_tag(preferences, "LASER_POWER_SENSITIVE", "1", config_path)
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def default_laser_power_sensitive(
    *,
    wafer_loaded: bool,
    wafer_sensitive: Optional[bool],
    recipe,
    config_sensitive: bool,
) -> bool:
    """Checkbox default for Wafer Handling.

    A loaded wafer with no recipe mark uses the wafer. Otherwise a recipe mark
    wins. With neither a wafer nor a recipe mark, Config.xml supplies the value.
    """
    mark = recipe_laser_power_sensitive(recipe)
    if wafer_loaded and mark is None:
        if wafer_sensitive is None:
            return bool(config_sensitive)
        return bool(wafer_sensitive)
    if mark is not None:
        return mark
    return bool(config_sensitive)


def new_recipe_laser_power_sensitive(
    *,
    wafer_loaded: bool,
    wafer_sensitive: Optional[bool],
    config_sensitive: bool,
) -> bool:
    """New inspection recipes follow the loaded wafer, otherwise Config.xml."""
    if wafer_loaded and wafer_sensitive is not None:
        return bool(wafer_sensitive)
    return bool(config_sensitive)


SELECT_LASER_SENSITIVE_WARNING = (
    "Setting wafer laser power sensitive relocates reference die and may cause light retrain."
)
CLEAR_LASER_SENSITIVE_WARNING = (
    "Marking wafer laser power insensitive may cause damage to the wafer!"
)


class WaferIdEntryDialog(QDialog):
    """Prompt for a wafer ID after a read failure, or unload the wafer."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.wafer_id = ""
        self.continue_load = False
        self.setWindowTitle("Wafer ID")
        self.resize(420, 160)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Wafer ID read failed. Enter the correct wafer ID and continue, or unload the wafer."
        ))
        self.editor = QLineEdit()
        layout.addWidget(self.editor)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        continue_button = QPushButton("Continue")
        continue_button.clicked.connect(self._continue)
        unload_button = QPushButton("Unload")
        unload_button.clicked.connect(self.reject)
        buttons.addWidget(continue_button)
        buttons.addWidget(unload_button)
        layout.addLayout(buttons)

    def _continue(self):
        text = self.editor.text().strip()
        if not text:
            return
        self.wafer_id = text
        self.continue_load = True
        self.accept()


class WaferHandlingDialog(QDialog):
    def __init__(
        self,
        parent: Optional[QWidget] = None,
        selected_port: int = 1,
        state: Optional[dict] = None,
        recipe: Optional[dict] = None,
        operation_duration_ms: int = 10000,
        operation_timeout_ms: int = 12000,
        transfer_settings: Optional[dict] = None,
        wafer_id_settings: Optional[dict] = None,
        config_laser_sensitive: Optional[bool] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Wafer Handling")
        self.resize(960, 720)
        self.setMinimumSize(720, 520)
        self.selected_port = selected_port if selected_port in LOAD_PORTS else 1
        self.carrier_loaded = {1: True, 2: False}
        self.carrier_mapped = {1: True, 2: False}
        self.selected_slots = {1: 25, 2: None}
        self.slot_states = {
            1: {slot: "Present" for slot in range(1, 26)},
            2: {slot: "Absent" for slot in range(1, 26)},
        }
        self.wafer_ids = {1: {}, 2: {}}
        self.wafer_loaded = False
        self.wafer_aligned = False
        self.wafer_source_port = None
        self.wafer_source_slot = None
        self.read_wafer_id = False
        alignment = (recipe or {}).get("alignment") or {}
        self.alignment_sites_defined = True if recipe is None else (
            bool(alignment.get("sites_defined"))
            and (
                not alignment.get("derivative_origin_reselection_required")
                or alignment.get("derivative_origin_reselected")
            )
        )
        self.wafer_type = (recipe or {}).get("wafer_properties", {}).get("type", "Patterned")
        self._recipe = recipe if isinstance(recipe, dict) else None
        self.recipe_laser_mark = recipe_laser_power_sensitive(self._recipe)
        self.config_laser_sensitive = True if config_laser_sensitive is None else bool(config_laser_sensitive)
        self.wafer_laser_sensitive = None
        self.recovered_port = None
        self.recovered_slot = None
        self.layer_types = [dict(layer) for layer in DEFAULT_WAFER_PROPERTIES["layer_types"]]
        if isinstance(state, dict):
            self.selected_port = int(state.get("selected_port", self.selected_port))
            if self.selected_port not in LOAD_PORTS:
                self.selected_port = 1
            for key, value in (state.get("carrier_loaded") or {}).items():
                port_number = int(key)
                if port_number in self.carrier_loaded:
                    self.carrier_loaded[port_number] = bool(value)
            mapped = state.get("carrier_mapped") or {}
            for port in LOAD_PORTS:
                if port in mapped or str(port) in mapped:
                    self.carrier_mapped[port] = bool(mapped.get(port, mapped.get(str(port))))
                else:
                    self.carrier_mapped[port] = bool(self.carrier_loaded[port])
                if not self.carrier_loaded[port]:
                    self.carrier_mapped[port] = False
            for key, value in (state.get("selected_slots") or {}).items():
                port_number = int(key)
                if port_number in self.selected_slots:
                    self.selected_slots[port_number] = value
            self.wafer_loaded = bool(state.get("wafer_loaded", False))
            self.wafer_aligned = bool(state.get("wafer_aligned", False)) and self.wafer_loaded
            for port, slots in (state.get("slot_states") or {}).items():
                port_number = int(port)
                if port_number not in self.slot_states:
                    continue
                self.slot_states[port_number].update({int(slot): value for slot, value in slots.items()})
            for port, identifiers in (state.get("wafer_ids") or {}).items():
                port_number = int(port)
                if port_number not in self.wafer_ids:
                    continue
                self.wafer_ids[port_number].update({int(slot): value for slot, value in identifiers.items()})
            source_port = state.get("wafer_source_port")
            self.wafer_source_port = source_port if source_port in LOAD_PORTS else None
            self.wafer_source_slot = state.get("wafer_source_slot") if self.wafer_source_port else None
            if "laser_power_sensitive" in state:
                self.wafer_laser_sensitive = bool(state.get("laser_power_sensitive"))
            if state.get("recovered_slot") is not None:
                self.recovered_slot = int(state.get("recovered_slot"))
                recovered_port = state.get("recovered_port")
                self.recovered_port = recovered_port if recovered_port in LOAD_PORTS else None
        runtime_state = state or {}
        self.read_wafer_id = bool(runtime_state.get("read_wafer_id", False))
        self.required_orientation = str(runtime_state.get("required_orientation", "180"))
        self.last_transfer_outcome = str(runtime_state.get("last_transfer_outcome", "Idle"))
        self.last_transfer_error = str(runtime_state.get("last_transfer_error", ""))
        self.wafer_id_settings = wafer_id_settings if isinstance(wafer_id_settings, dict) else {}
        self.wafer_id_fail = bool(runtime_state.get("wafer_id_read_fails", False))
        self.wafer_id_edit_on_failure = bool(self.wafer_id_settings.get("edit_on_failure"))
        self.wafer_id_continue_on_failure = bool(self.wafer_id_settings.get("continue_on_failure"))
        if self.wafer_id_settings and (
            self.wafer_id_settings.get("read_enable")
            or self.wafer_id_settings.get("operator_load_read")
        ):
            self.read_wafer_id = True
        self.recipe_laser_sensitive = default_laser_power_sensitive(
            wafer_loaded=self.wafer_loaded,
            wafer_sensitive=self.wafer_laser_sensitive,
            recipe=self._recipe,
            config_sensitive=self.config_laser_sensitive,
        )
        self._laser_baseline = self.recipe_laser_mark if self.recipe_laser_mark is not None else self.recipe_laser_sensitive
        self.transfer_settings = normalize_transfer_settings(transfer_settings)
        self.manual_transfers = {}
        self.transfer_blink_on = False
        self._build_ui()
        self.operation = TimedWaferOperation(
            self,
            duration_ms=operation_duration_ms,
            timeout_ms=operation_timeout_ms,
            on_progress=self._operation_progress,
            on_active_changed=self._operation_active_changed,
        )
        self._sequence = None
        self._sequence_timer = QTimer(self)
        self._sequence_timer.setInterval(40)
        self._sequence_timer.timeout.connect(self._tick_slot_animation)
        self._transfer_clock = QTimer(self)
        self._transfer_clock.setInterval(1000)
        self._transfer_clock.timeout.connect(self._tick_manual_transfer)
        self._blink_clock = QTimer(self)
        self._blink_clock.setInterval(400)
        self._blink_clock.timeout.connect(self._tick_transfer_blink)
        self._refresh_all()
        self._fit_within_host()

    def result_state(self) -> dict:
        state = {
            "selected_port": self.selected_port,
            "carrier_loaded": dict(self.carrier_loaded),
            "carrier_mapped": dict(self.carrier_mapped),
            "selected_slots": dict(self.selected_slots),
            "slot_states": {port: dict(slots) for port, slots in self.slot_states.items()},
            "wafer_ids": {port: dict(values) for port, values in self.wafer_ids.items()},
            "wafer_loaded": self.wafer_loaded,
            "wafer_aligned": self.wafer_aligned,
            "wafer_source_port": self.wafer_source_port,
            "wafer_source_slot": self.wafer_source_slot,
            "read_wafer_id": self.read_wafer_id,
            "wafer_id_read_fails": self.wafer_id_fail,
            "required_orientation": self.orientation_combo.currentText(),
            "last_transfer_outcome": self.last_transfer_outcome,
            "last_transfer_error": self.last_transfer_error,
        }
        if self.wafer_laser_sensitive is not None:
            state["laser_power_sensitive"] = self.wafer_laser_sensitive
        if self.recovered_slot is not None:
            state["recovered_port"] = self.recovered_port
            state["recovered_slot"] = self.recovered_slot
        return state

    def _publish_runtime_state(self):
        """Copy the chuck state to the main window while this dialog is still open."""
        host = self.parent()
        while host is not None and not hasattr(host, "wafer_runtime_state"):
            host = host.parent()
        if host is None:
            return
        host.wafer_runtime_state = self.result_state()
        refresh = getattr(host, "_refresh_wafer_status", None)
        if callable(refresh):
            refresh()

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog {
                background: #c9c5bb;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QPushButton {
                background: #e7e5dc;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 7px;
            }
            QPushButton:checked {
                background: #ffffff;
                border: 2px solid #2b5fd9;
            }
            QFrame#loadPort {
                background: #aaa9a6;
                border-left: 5px solid #777777;
                border-right: 5px solid #777777;
                border-bottom: 14px solid #777777;
            }
            QLabel#portTab {
                background: #eeeeee;
                border: 1px solid #777777;
                border-radius: 4px;
                font-weight: 600;
                padding: 1px 24px;
            }
            QLabel[section="true"] {
                font-weight: 600;
            }
            QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 22px;
            }
            """
        )

        main = QVBoxLayout(self)
        main.setContentsMargins(10, 10, 10, 10)
        main.setSpacing(8)

        content = QHBoxLayout()
        content.setSpacing(8)
        self.port_panels: Dict[int, PortPanel] = {}
        for port_number in LOAD_PORTS:
            panel = PortPanel(port_number, self)
            self.port_panels[port_number] = panel
            content.addWidget(panel, 1)
        # Keep the commands at their natural height even on smaller host screens.
        controls = QScrollArea()
        controls.setFrameShape(QFrame.NoFrame)
        controls.setWidgetResizable(True)
        controls.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        controls.setFixedWidth(302)
        controls.setWidget(self._right_controls())
        controls.widget().setAutoFillBackground(False)
        content.addWidget(controls)
        main.addLayout(content, 1)

        footer = QHBoxLayout()
        self.help_button = QPushButton("?")
        self.help_button.setFixedSize(30, 30)
        self.help_button.setStyleSheet(
            "border-radius: 14px; background: #2f5dd2; color: white; font-weight: 700;"
        )
        self.help_button.clicked.connect(self._show_help)
        footer.addWidget(self.help_button)
        footer.addStretch(1)
        close = QPushButton("Close")
        close.setFixedSize(110, 30)
        close.clicked.connect(self._close_dialog)
        footer.addWidget(close)
        footer.addStretch(1)
        self.advanced_button = QPushButton("Advanced")
        self.advanced_button.setCheckable(True)
        self.advanced_button.clicked.connect(self._toggle_advanced)
        footer.addWidget(self.advanced_button)
        main.addLayout(footer)

    def _right_controls(self) -> QWidget:
        panel = QFrame()
        panel.setMinimumWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self._transfer_mode_row())
        layout.addWidget(self._wafer_operations())
        layout.addWidget(self._wafer_state_panel())
        layout.addWidget(self._orientation_panel())
        self.advanced_laser_panel = self._laser_panel()
        self.advanced_dark_panel = self._dark_wafer_panel()
        layout.addWidget(self.advanced_laser_panel)
        layout.addWidget(self.advanced_dark_panel)
        self.advanced_sim_panel = self._simulation_panel()
        self.advanced_sim_panel.setVisible(False)
        layout.addWidget(self.advanced_sim_panel)
        layout.addStretch(1)
        return panel

    def _wafer_operations(self) -> QWidget:
        group = QGroupBox("Wafer Operations")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(4, 5, 4, 4)
        layout.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.load_wafer_button = self._operation_button("Load\nWafer", "load")
        self.load_wafer_button.setToolTip("Load Wafer")
        self.load_wafer_button.clicked.connect(self._load_wafer)
        self.load_align_button = self._operation_button("Load +\nAlign", "load-align")
        self.load_align_button.setToolTip("Load + Align Wafer")
        self.load_align_button.clicked.connect(self._load_and_align)
        self.align_button = self._operation_button("Align", "align")
        self.align_button.clicked.connect(self._align_wafer)
        row.addWidget(self.load_wafer_button)
        row.addWidget(self.load_align_button)
        row.addWidget(self.align_button)
        layout.addLayout(row)

        self.unload_wafer_button = QPushButton("Unload Wafer")
        self.unload_wafer_button.setIcon(_operation_icon("unload", 22))
        self.unload_wafer_button.setIconSize(QSize(20, 20))
        self.unload_wafer_button.setMinimumHeight(32)
        self.unload_wafer_button.clicked.connect(self._unload_wafer)
        layout.addWidget(self.unload_wafer_button)

        self.recovery_button = QPushButton("Automatic Wafer Recovery")
        self.recovery_button.setToolTip(
            "Use only when Unload Wafer cannot return the wafer. "
            "The robot maps the selected carrier and stores the slot number."
        )
        self.recovery_button.setIcon(self._recovery_icon())
        self.recovery_button.setIconSize(QSize(18, 18))
        self.recovery_button.clicked.connect(self._automatic_recovery)
        layout.addWidget(self.recovery_button)

        self.operation_status = QLabel("", self)
        self.operation_status.hide()
        return group

    def _operation_button(self, label: str, icon_name: str) -> QToolButton:
        button = QToolButton()
        button.setText(label)
        button.setIcon(_operation_icon(icon_name, 30))
        button.setIconSize(QSize(26, 26))
        button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        button.setMinimumHeight(62)
        button.setAutoRaise(False)
        button.setStyleSheet(
            """
            QToolButton {
                background: #eceae0;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                padding: 3px 1px;
                color: #111111;
                font-size: 9px;
            }
            QToolButton:disabled {
                color: #8a8a8a;
                background: #d8d5cc;
            }
            """
        )
        return button

    def _transfer_mode_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Transfer Mode"))
        self.transfer_mode = QComboBox()
        self.transfer_mode.addItems(["Manual", "Auto"])
        self.transfer_mode.blockSignals(True)
        self.transfer_mode.setCurrentText(self.transfer_settings.get("mode", "Manual"))
        self.transfer_mode.blockSignals(False)
        self.transfer_mode.currentTextChanged.connect(self._transfer_mode_changed)
        layout.addWidget(self.transfer_mode, 1)
        return row

    def _transfer_mode_changed(self, text: str):
        self.transfer_settings["mode"] = "Auto" if text == "Auto" else "Manual"
        self._refresh_all()

    def _simulation_panel(self) -> QWidget:
        group = QFrame()
        group.setStyleSheet("QFrame { border: 1px solid #8f8b82; }")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        title = QLabel("Simulator Transfer")
        title.setProperty("section", True)
        layout.addWidget(title)

        self.read_id_check = QCheckBox("Read Wafer ID during prealignment")
        self.read_id_check.setChecked(self.read_wafer_id)
        self.read_id_check.toggled.connect(self._read_wafer_id_toggled)
        layout.addWidget(self.read_id_check)
        self.wafer_id_fail_check = QCheckBox("Simulate Wafer ID read failure")
        self.wafer_id_fail_check.setChecked(self.wafer_id_fail)
        self.wafer_id_fail_check.toggled.connect(lambda checked: setattr(self, "wafer_id_fail", checked))
        layout.addWidget(self.wafer_id_fail_check)

        simulation = QHBoxLayout()
        simulation.addWidget(QLabel("Simulation:"))
        self.failure_mode = QComboBox()
        self.failure_mode.addItems(TimedWaferOperation.MODES)
        self.failure_mode.setToolTip("Choose the result for the next wafer transfer")
        simulation.addWidget(self.failure_mode, 1)
        layout.addLayout(simulation)
        return group

    def _recovery_icon(self) -> QIcon:
        pixmap = QPixmap(18, 18)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#e10600"))
        painter.drawEllipse(0, 0, 18, 18)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(9, 4, 9, 14)
        painter.drawLine(4, 9, 14, 9)
        painter.end()
        return QIcon(pixmap)

    def _wafer_state_panel(self) -> QWidget:
        panel = QFrame()
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.wafer_disk = WaferDisk()
        layout.addWidget(self.wafer_disk)
        self.wafer_state = QLabel()
        self.wafer_state.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(self.wafer_state, 1)
        return panel

    def _orientation_panel(self) -> QWidget:
        panel = QFrame()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(QLabel("Required Orientation:"))
        row = QHBoxLayout()
        row.setSpacing(2)
        self.orientation_buttons = []
        choices = ((0, "Up"), (90, "Right"), (180, "Down"), (270, "Left"))
        for angle, name in choices:
            column = QVBoxLayout()
            column.setSpacing(0)
            mark = _OrientationMark(angle, panel)
            column.addWidget(mark, alignment=Qt.AlignHCenter)
            caption = QLabel(f"{name}\n({angle}°)")
            caption.setAlignment(Qt.AlignHCenter)
            caption.setStyleSheet("font-size: 9px;")
            column.addWidget(caption)
            button = QRadioButton(panel)
            button.setProperty("angle", str(angle))
            button.mark = mark
            mark.radio = button
            button.clicked.connect(lambda checked=False, value=str(angle): self._set_orientation(value))
            column.addWidget(button, alignment=Qt.AlignHCenter)
            row.addLayout(column, 1)
            self.orientation_buttons.append(button)
        layout.addLayout(row)
        self.orientation_combo = QComboBox(panel)
        self.orientation_combo.addItems(["0", "90", "180", "270"])
        self.orientation_combo.setCurrentText(self.required_orientation)
        self.orientation_combo.currentTextChanged.connect(self._orientation_combo_changed)
        self.orientation_combo.hide()
        return panel

    def _laser_panel(self) -> QWidget:
        panel = QFrame()
        layout = QGridLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(4)
        layout.setColumnStretch(0, 1)
        self.laser_sensitive = QCheckBox("Laser Power Sensitive")
        self.laser_sensitive.setChecked(self.recipe_laser_sensitive)
        self.laser_sensitive.toggled.connect(self._laser_sensitive_changed)
        layout.addWidget(self.laser_sensitive, 0, 0, 1, 2)
        layout.addWidget(QLabel("Laser Power Factor"), 1, 0)
        unit = QLabel("J/cm²")
        unit.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(unit, 1, 1)
        self.laser_factor = QSlider(Qt.Horizontal)
        self.laser_factor.setObjectName("laserFactor")
        self.laser_factor.setRange(0, 3828)
        self.laser_factor.setValue(350)
        self.laser_factor.setStyleSheet(
            "QSlider#laserFactor::groove:horizontal {"
            " height: 4px; background: #e8e8e8; border: 1px solid #8a8a8a;"
            "}"
            "QSlider#laserFactor::handle:horizontal {"
            " width: 8px; margin: -7px 0; background: #f7f7f7; border: 1px solid #666666;"
            "}"
        )
        slider_column = QVBoxLayout()
        slider_column.setSpacing(1)
        slider_column.setContentsMargins(0, 2, 0, 0)
        slider_column.addWidget(self.laser_factor)
        red_line = QFrame()
        red_line.setFixedHeight(3)
        red_line.setStyleSheet("background: #e10600; border: none;")
        slider_column.addWidget(red_line)
        layout.addLayout(slider_column, 2, 0)
        self.laser_factor_value = QDoubleSpinBox()
        self.laser_factor_value.setDecimals(4)
        self.laser_factor_value.setRange(0.0, 0.3828)
        self.laser_factor_value.setSingleStep(0.0001)
        self.laser_factor_value.setValue(0.0350)
        self.laser_factor_value.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        self.laser_factor_value.setFixedWidth(78)
        self.laser_factor_value.setAlignment(Qt.AlignRight)
        layout.addWidget(self.laser_factor_value, 2, 1)
        self.laser_factor.valueChanged.connect(self._laser_factor_changed)
        self.laser_factor_value.valueChanged.connect(self._laser_factor_edited)
        layout.addWidget(QLabel("Layer and Power Limit"), 3, 0, 1, 2)
        self.layer_combo = QComboBox()
        self._refresh_layer_combo()
        layout.addWidget(self.layer_combo, 4, 0)
        layer_more = QPushButton("...")
        layer_more.setFixedWidth(30)
        layer_more.setToolTip("Edit layer database")
        layer_more.clicked.connect(self._open_layer_database)
        layout.addWidget(layer_more, 4, 1)
        return panel

    def _dark_wafer_panel(self) -> QWidget:
        panel = QFrame()
        layout = QGridLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(2)
        self.dark_wafer = QCheckBox("Dark Wafer Auto Focus Setting")
        self.dark_wafer.setChecked(False)
        self.dark_wafer.toggled.connect(self._dark_wafer_toggled)
        layout.addWidget(self.dark_wafer, 0, 0, 1, 2)
        self.dark_level_caption = QLabel("Wafer Darkness\nLevel")
        layout.addWidget(self.dark_level_caption, 1, 0, 2, 1, alignment=Qt.AlignRight | Qt.AlignVCenter)
        self.dark_level_slider = QSlider(Qt.Horizontal)
        self.dark_level_slider.setObjectName("darkLevel")
        self.dark_level_slider.setRange(0, 100)
        self.dark_level_slider.setValue(12)
        self.dark_level_slider.setStyleSheet(
            "QSlider#darkLevel::groove:horizontal { height: 4px; background: #d8d8d8; border: 1px solid #8a8a8a; }"
            "QSlider#darkLevel::handle:horizontal {"
            " width: 8px; margin: -7px 0; background: #f7f7f7; border: 1px solid #666666;"
            "}"
            "QSlider#darkLevel:disabled::groove:horizontal { background: #c8c8c8; border: 1px solid #b4b4b4; }"
            "QSlider#darkLevel:disabled::handle:horizontal { background: #d2d2d2; border: 1px solid #b4b4b4; }"
        )
        layout.addWidget(self.dark_level_slider, 1, 1)
        labels = QHBoxLayout()
        self.dark_label_dark = QLabel("Dark")
        self.dark_label_darkest = QLabel("Darkest")
        labels.addWidget(self.dark_label_dark)
        labels.addStretch(1)
        labels.addWidget(self.dark_label_darkest)
        layout.addLayout(labels, 2, 1)
        self._dark_wafer_toggled(False)
        return panel

    def _dark_wafer_toggled(self, checked: bool):
        self.dark_level_slider.setEnabled(checked)
        color = "#111111" if checked else "#9a9a9a"
        for widget in (self.dark_level_caption, self.dark_label_dark, self.dark_label_darkest):
            widget.setEnabled(checked)
            widget.setStyleSheet(f"color: {color};")

    def select_port(self, port_number: int):
        self.selected_port = port_number
        self._refresh_all()
        self._set_status(f"Port {port_number} selected.")

    def load_carrier(self, port_number: int):
        pending = self.manual_transfers.get(port_number)
        if pending and pending["kind"] == "load":
            pending["placed"] = True
            self._set_status(f"Carrier placed on Port {port_number}.")
            self._refresh_all()
            return
        if pending:
            self._set_status("Finish or abort the manual transfer on this port first.")
            return
        if self._manual_timers_apply() and not self.carrier_loaded[port_number]:
            self.selected_port = port_number
            self._begin_manual_transfer(port_number, "load", placed=True)
            return
        self.carrier_loaded[port_number] = True
        self.carrier_mapped[port_number] = True
        self.slot_states[port_number] = {slot: "Present" for slot in range(1, 26)}
        if self.selected_slots[port_number] is None:
            self.selected_slots[port_number] = 25
        self.select_port(port_number)
        self._set_status(f"Carrier loaded and mapped on Port {port_number}.")

    def unload_carrier(self, port_number: int):
        if self.wafer_loaded and self.wafer_source_port == port_number:
            QMessageBox.warning(
                self, "Unload Carrier",
                "Never remove a carrier while a wafer from that carrier is on the chuck. "
                "Unload the wafer before removing the carrier.",
            )
            self._set_status("Carrier unload blocked while its wafer is on the chuck.")
            return
        pending = self.manual_transfers.get(port_number)
        if pending and pending["kind"] == "unload":
            pending["placed"] = True
            self._set_status(f"Carrier removed from Port {port_number}.")
            self._refresh_all()
            return
        if pending:
            self._set_status("Finish or abort the manual transfer on this port first.")
            return
        if self._manual_timers_apply() and self.carrier_loaded[port_number]:
            self._begin_manual_transfer(port_number, "unload", placed=True)
            return
        self._apply_carrier_unloaded(port_number)
        self._set_status(f"Carrier unloaded from Port {port_number}.")

    def _apply_carrier_loaded(self, port_number: int):
        self.carrier_loaded[port_number] = True
        self.carrier_mapped[port_number] = True
        self.slot_states[port_number] = {slot: "Present" for slot in range(1, 26)}
        if self.selected_slots[port_number] is None:
            self.selected_slots[port_number] = 25

    def _apply_carrier_unloaded(self, port_number: int):
        self.carrier_loaded[port_number] = False
        self.carrier_mapped[port_number] = False
        self.selected_slots[port_number] = None
        self.slot_states[port_number] = {slot: "Absent" for slot in range(1, 26)}
        self._refresh_all()

    def _manual_timers_apply(self) -> bool:
        return bool(self.transfer_settings.get("timers_enabled"))

    def _pushbutton_present(self) -> bool:
        return self._manual_timers_apply() and bool(self.transfer_settings.get("load_port_ui_present"))

    def _completion_seconds(self, kind: str) -> int:
        key = "load_seconds" if kind == "load" else "unload_seconds"
        return int(self.transfer_settings.get(key, 0))

    def manual_pushbutton_enabled(self, port_number: int) -> bool:
        if not self._pushbutton_present():
            return False
        if self._sequence_active:
            return False
        if port_number in self.manual_transfers:
            return True
        if self.transfer_settings.get("mode") != "Manual":
            return False
        if self.carrier_loaded[port_number]:
            return not (self.wafer_loaded and self.wafer_source_port == port_number)
        return True

    def _begin_manual_transfer(self, port_number: int, kind: str, *, placed: bool) -> bool:
        if port_number in self.manual_transfers:
            self._set_status("A manual transfer is already in progress on this port.")
            return False
        if self._completion_seconds(kind) == 0 and not self._pushbutton_present():
            name = "LOAD_TRANSFER_COMPLETION_TIMER" if kind == "load" else "UNLOAD_TRANSFER_COMPLETION_TIMER"
            self._set_status(
                f"{name} can be 0 only when the Manual Transfer Pushbutton is present."
            )
            return False
        if kind == "unload" and self.wafer_loaded and self.wafer_source_port == port_number:
            self._set_status("Carrier unload blocked while its wafer is on the chuck.")
            return False
        self.manual_transfers[port_number] = {"kind": kind, "elapsed": 0.0, "placed": placed}
        self._ensure_transfer_clocks()
        seconds = self._completion_seconds(kind)
        if seconds > 0:
            self._set_status(
                f"Manual {kind} transfer started on Port {port_number}. Completes in {seconds} seconds."
            )
        else:
            self._set_status(
                f"Manual {kind} transfer started on Port {port_number}. "
                "Push Manual Transfer after the carrier moves to complete it."
            )
        self._refresh_all()
        return True

    def _ensure_transfer_clocks(self):
        self.transfer_blink_on = True
        if not self._blink_clock.isActive():
            self._blink_clock.start()
        if any(self._completion_seconds(item["kind"]) > 0 for item in self.manual_transfers.values()):
            if not self._transfer_clock.isActive():
                self._transfer_clock.start()

    def _stop_transfer_clocks_if_idle(self):
        if self.manual_transfers:
            return
        self._transfer_clock.stop()
        self._blink_clock.stop()
        self.transfer_blink_on = False

    def _tick_manual_transfer(self):
        self.advance_manual_transfer(1)

    def _tick_transfer_blink(self):
        self.transfer_blink_on = not self.transfer_blink_on
        self._refresh_all()

    def advance_manual_transfer(self, seconds: float):
        completed = []
        for port_number, transfer in self.manual_transfers.items():
            transfer["elapsed"] = float(transfer["elapsed"]) + float(seconds)
            limit = self._completion_seconds(transfer["kind"])
            if limit > 0 and transfer["elapsed"] >= limit:
                completed.append(port_number)
        for port_number in completed:
            self._complete_manual_transfer(port_number)
        self._stop_transfer_clocks_if_idle()
        self._refresh_all()

    def _complete_manual_transfer(self, port_number: int):
        transfer = self.manual_transfers.pop(port_number, None)
        if not transfer:
            return
        if transfer["kind"] == "load":
            self._apply_carrier_loaded(port_number)
            self._set_status(f"Manual load transfer completed on Port {port_number}.")
        elif self.wafer_loaded and self.wafer_source_port == port_number:
            self._set_status("Carrier unload blocked while its wafer is on the chuck.")
        else:
            self._apply_carrier_unloaded(port_number)
            self._set_status(f"Manual unload transfer completed on Port {port_number}.")
        self._stop_transfer_clocks_if_idle()
        self._refresh_all()

    def _abort_manual_transfer(self, port_number: int):
        self.manual_transfers.pop(port_number, None)
        self._stop_transfer_clocks_if_idle()
        self._set_status(f"Manual transfer aborted on Port {port_number}.")
        self._refresh_all()

    def push_manual_transfer(self, port_number: int):
        if not self.manual_pushbutton_enabled(port_number):
            return
        pending = self.manual_transfers.get(port_number)
        if pending is None:
            kind = "unload" if self.carrier_loaded[port_number] else "load"
            self._begin_manual_transfer(port_number, kind, placed=False)
            return
        abort_limit = int(self.transfer_settings.get("abort_seconds", 0))
        can_abort = not pending["placed"] and (abort_limit == 0 or pending["elapsed"] < abort_limit)
        if can_abort:
            self._abort_manual_transfer(port_number)
            return
        self._complete_manual_transfer(port_number)

    def _prompt_wafer_id(self):
        dialog = WaferIdEntryDialog(self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.continue_load:
            return dialog.wafer_id, True
        return "", False

    def _release_loaded_wafer(self, port: int, slot: int):
        self.wafer_loaded = False
        self.wafer_aligned = False
        self.wafer_source_port = None
        self.wafer_source_slot = None
        self.slot_states[port][slot] = "Present"
        self.last_transfer_outcome = "Wafer ID Failure"
        self.operation_status.setText("Present")
        self._refresh_all()
        self._publish_runtime_state()

    def _mock_wafer_id(self, port: int, slot: int) -> str:
        return semi_wafer_id(port, slot)

    def _read_wafer_id_toggled(self, checked: bool):
        self.read_wafer_id = checked
        self._refresh_all()

    def _assign_wafer_id(self, port: int, slot: int) -> bool:
        if not self.read_wafer_id:
            return True
        if self.wafer_id_fail:
            return self._resolve_wafer_id_failure(port, slot)
        self.wafer_ids[port][slot] = self._mock_wafer_id(port, slot)
        return True

    def _resolve_wafer_id_failure(self, port: int, slot: int) -> bool:
        if self.wafer_id_edit_on_failure:
            entered, continue_load = self._prompt_wafer_id()
            if continue_load and str(entered).strip():
                self.wafer_ids[port][slot] = str(entered).strip()
                return True
            self._release_loaded_wafer(port, slot)
            self._set_status("Wafer unloaded after wafer ID read failure.")
            return False
        if self.wafer_id_continue_on_failure:
            self.wafer_ids[port][slot] = ""
            self._set_status("Wafer ID read failed. Continuing without a wafer ID.")
            return True
        self._release_loaded_wafer(port, slot)
        self._set_status("Wafer unloaded after wafer ID read failure.")
        return False

    def select_slot(self, port_number: int, slot: int):
        if not self.carrier_loaded[port_number]:
            self._set_status(f"Load a carrier on Port {port_number} before selecting a wafer.")
            return
        self.selected_slots[port_number] = slot
        self.select_port(port_number)
        self._set_status(f"Port {port_number}, Slot {slot} selected.")

    def _load_wafer(self):
        slot = self.selected_slots[self.selected_port]
        if not self.carrier_loaded[self.selected_port] or not self.carrier_mapped[self.selected_port] or slot is None:
            self._set_status("Select a mapped wafer before loading.")
            return False
        if self.wafer_loaded:
            self._set_status("Unload the wafer on the chuck before loading another wafer.")
            return False
        if self.slot_states[self.selected_port].get(slot) not in {"Present", "Loaded", "Aligned"}:
            self._set_status("The selected carrier slot does not contain a wafer.")
            return False
        return self._start_load_operation(align=False)

    def _load_and_align(self):
        if not self.alignment_sites_defined or self.wafer_type == "Blank":
            self._set_status("Load and Align requires a patterned recipe with defined alignment sites.")
            return
        return self._start_load_operation(align=True)

    def _start_load_operation(self, *, align: bool) -> bool:
        port = self.selected_port
        slot = self.selected_slots[port]
        if self.operation.active or self._sequence_active:
            self._set_status("A wafer operation is already in progress.")
            return False
        if self.wafer_loaded:
            self._set_status("Unload the wafer on the chuck before loading another wafer.")
            return False
        if not self.carrier_loaded[port] or not self.carrier_mapped[port] or slot is None:
            self._set_status("Select a mapped wafer before loading.")
            return False
        if self.slot_states[port].get(slot) not in {"Present", "Loaded", "Aligned"}:
            self._set_status("The selected carrier slot does not contain a wafer.")
            return False

        if self._immediate_failure():
            return False
        phases = ["Loading", "Aligning"] if align else ["Loading"]

        def finish():
            self.wafer_loaded = True
            self.wafer_aligned = align
            self.wafer_source_port = port
            self.wafer_source_slot = slot
            self.slot_states[port][slot] = "Aligned" if align else "Loaded"
            self.wafer_laser_sensitive = self.laser_sensitive.isChecked()
            if not self._assign_wafer_id(port, slot):
                return
            self.last_transfer_outcome = "Completed"
            self.last_transfer_error = ""
            if align:
                self._prepare_simulated_alignment_image()
            final = "Aligned" if align else "Loaded"
            self.operation_status.setText(final)
            self._refresh_all()
            self._publish_runtime_state()
            result = "Loaded and aligned wafer" if align else "Loaded wafer"
            self._set_status(f"{result} from Port {port}, Slot {slot}.")

        self._play_slot_animation(port, slot, phases, finish)
        return True

    def _immediate_failure(self) -> bool:
        mode = self.failure_mode.currentText() if hasattr(self, "failure_mode") else "Normal"
        if mode == "Timeout":
            self._operation_failed("Timed Out", "WH-TIMEOUT-001")
            return True
        if mode == "Transfer Exception":
            self._operation_failed("Transfer Exception", "WH-TRANSFER-001")
            return True
        return False

    def load_selected_wafer(self, port_number: int):
        self.select_port(port_number)
        return self._load_wafer()

    def unload_selected_wafer(self, port_number: int):
        self.select_port(port_number)
        slot = self.selected_slots.get(port_number)
        if not (
            self.wafer_loaded
            and self.wafer_source_port == port_number
            and self.wafer_source_slot == slot
        ):
            self._set_status("Select the loaded wafer before unloading it.")
            return False
        return self._unload_wafer()

    def _operation_progress(self, state: dict):
        if not hasattr(self, "operation_status"):
            return
        if state["active"]:
            self.operation_status.setText("Loading")
        elif state["outcome"] == "Completed":
            self.operation_status.setText("Loaded")

    def _operation_active_changed(self, active: bool):
        if active:
            return
        self._refresh_all()

    def _operation_failed(self, outcome: str, error_code: str):
        self.last_transfer_outcome = outcome
        self.last_transfer_error = error_code
        self.operation_status.setText(f"{outcome}: {error_code}. Wafer state was not changed.")
        self._set_status(f"{outcome} ({error_code}); wafer transfer terminated safely.")

    def _abort_operation(self):
        self.operation.abort()

    def _close_dialog(self):
        if self._terminate_operation_for_close():
            self.accept()

    def _terminate_operation_for_close(self) -> bool:
        if self._sequence_active:
            self.finish_slot_animation()
        if not self.operation.active:
            return True
        answer = QMessageBox.question(
            self,
            "Terminate Wafer Operation",
            "A wafer operation is still running. Abort it and close Wafer Handling?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return False
        self.operation.abort()
        return True

    def closeEvent(self, event):  # noqa: N802 - Qt override
        if self._terminate_operation_for_close():
            self._publish_runtime_state()
            event.accept()
        else:
            event.ignore()

    def _align_wafer(self):
        if not self.wafer_loaded:
            self._set_status("Load a wafer before alignment.")
            return False
        if not self.alignment_sites_defined or self.wafer_type == "Blank":
            self._set_status("Alignment requires a patterned recipe with defined alignment sites.")
            return False
        if self.operation.active or self._sequence_active:
            self._set_status("A wafer operation is already in progress.")
            return False
        port = self.wafer_source_port
        slot = self.wafer_source_slot

        def finish():
            self.wafer_aligned = True
            self.slot_states[port][slot] = "Aligned"
            self._prepare_simulated_alignment_image()
            self.operation_status.setText("Aligned")
            self._refresh_all()
            self._publish_runtime_state()
            self._set_status("Wafer aligned. Simulated alignment image ready.")

        self._play_slot_animation(port, slot, ["Aligning"], finish)
        return True

    def _prepare_simulated_alignment_image(self):
        from ..image_display.simulated_images import ensure_simulated_alignment_images

        ensure_simulated_alignment_images()

    def _unload_wafer(self):
        if not self.wafer_loaded:
            self._set_status("No wafer is loaded.")
            return False
        if self.operation.active or self._sequence_active:
            self._set_status("A wafer operation is already in progress.")
            return False
        port = self.wafer_source_port
        slot = self.wafer_source_slot

        def finish():
            if port is not None and slot is not None:
                self.slot_states[port][slot] = "Present"
            self.wafer_loaded = False
            self.wafer_aligned = False
            self.wafer_source_port = None
            self.wafer_source_slot = None
            self.last_transfer_outcome = "Completed"
            self.last_transfer_error = ""
            self.operation_status.setText("Unloaded")
            self._refresh_all()
            self._publish_runtime_state()
            self._set_status("Wafer unloaded.")

        self._play_slot_animation(port, slot, ["Unloading"], finish)
        return True

    def _play_slot_animation(self, port: int, slot: int, phases: list, finish):
        self._sequence_timer.stop()
        self._sequence = {
            "port": port,
            "slot": slot,
            "phases": list(phases),
            "index": 0,
            "elapsed_ms": 0,
            "previous_state": self.slot_states[port].get(slot, "Present"),
            "finish": finish,
        }
        self.slot_states[port][slot] = phases[0]
        self.operation_status.setText(phases[0])
        self._set_status(operation_status_text(phases[0], 0, self._slot_phase_ms()))
        self._refresh_all()
        if self.operation.duration_ms == 0:
            self._complete_slot_animation()
            return
        self._show_operation_status(phases[0], 0)
        self._sequence_timer.start()

    def _tick_slot_animation(self):
        sequence = self._sequence
        if not sequence:
            self._sequence_timer.stop()
            return
        sequence["elapsed_ms"] += self._sequence_timer.interval()
        phase_index = min(
            len(sequence["phases"]) - 1,
            sequence["elapsed_ms"] // self._slot_phase_ms(),
        )
        port = sequence["port"]
        slot = sequence["slot"]
        if phase_index != sequence["index"]:
            sequence["index"] = phase_index
            self.slot_states[port][slot] = sequence["phases"][phase_index]
            self.operation_status.setText(sequence["phases"][phase_index])
            self._set_status(sequence["phases"][phase_index])
            self._refresh_all()
        phase_elapsed = sequence["elapsed_ms"] - phase_index * self._slot_phase_ms()
        self._set_status(operation_status_text(sequence["phases"][phase_index], phase_elapsed, self._slot_phase_ms()))
        self._show_operation_status(sequence["phases"][phase_index], phase_elapsed)
        row = self.port_panels[port].slot_buttons[slot]
        row.pulse = min(1.0, phase_elapsed / 360.0)
        row.update()
        if sequence["elapsed_ms"] >= len(sequence["phases"]) * self._slot_phase_ms():
            self._sequence_timer.stop()
            self._complete_slot_animation()

    def _slot_phase_ms(self) -> int:
        return 800

    def advance_slot_animation(self):
        """Move the slot caption to the next word. Used by workflow tests."""
        sequence = self._sequence
        if not sequence:
            return
        self._sequence_timer.stop()
        sequence["index"] += 1
        if sequence["index"] >= len(sequence["phases"]):
            self._complete_slot_animation()
            return
        phase = sequence["phases"][sequence["index"]]
        self.slot_states[sequence["port"]][sequence["slot"]] = phase
        self.operation_status.setText(phase)
        self._set_status(phase)
        sequence["elapsed_ms"] = sequence["index"] * self._slot_phase_ms()
        self._refresh_all()
        self._sequence_timer.start()

    def finish_slot_animation(self):
        """Skip the remaining slot captions and apply the finished wafer state."""
        if not self._sequence:
            return
        self._sequence_timer.stop()
        self._complete_slot_animation()

    def _show_operation_status(self, phase: str, phase_elapsed: int):
        if not hasattr(self, "operation_status_dialog"):
            self.operation_status_dialog = WaferOperationStatusDialog(self._cancel_slot_animation, self)
        self.operation_status_dialog.show_message(
            operation_status_text(phase, phase_elapsed, self._slot_phase_ms())
        )

    def _hide_operation_status(self):
        dialog = getattr(self, "operation_status_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.hide()

    def _cancel_slot_animation(self):
        sequence = self._sequence
        if not sequence:
            self._hide_operation_status()
            return
        self._sequence_timer.stop()
        self._sequence = None
        port = sequence["port"]
        slot = sequence["slot"]
        self.slot_states[port][slot] = sequence.get("previous_state", "Present")
        self.operation_status.setText("Cancelled")
        self._hide_operation_status()
        self._refresh_all()
        self._set_status("Wafer operation cancelled.")

    def _complete_slot_animation(self):
        sequence = self._sequence
        self._sequence = None
        self._sequence_timer.stop()
        self._hide_operation_status()
        if sequence:
            sequence["finish"]()

    @property
    def _sequence_active(self) -> bool:
        return self._sequence is not None

    def _map_carrier_for_recovery(self, port: int):
        """The recovery robot maps the selected carrier before placing the wafer."""
        self.carrier_loaded[port] = True
        self.carrier_mapped[port] = True
        for slot in range(1, 26):
            if self.slot_states[port].get(slot) in {None, "Absent"}:
                self.slot_states[port][slot] = "Present"
        if self.selected_slots.get(port) is None:
            self.selected_slots[port] = 25

    def _automatic_recovery(self):
        if not self.wafer_loaded:
            self._set_status("Automatic recovery found no wafer on the chuck.")
            return False
        if self.operation.active or self._sequence_active:
            self._set_status("A wafer operation is already in progress.")
            return False
        port = self.selected_port if self.selected_port in LOAD_PORTS else 1
        slot = self.wafer_source_slot
        if slot is None:
            slot = self.selected_slots.get(port) or self.recovered_slot or 25
        slot = int(slot)
        source_port = self.wafer_source_port
        source_slot = self.wafer_source_slot
        self._map_carrier_for_recovery(port)
        self.recovered_port = port
        self.recovered_slot = slot

        def finish():
            if (
                source_port in LOAD_PORTS
                and source_slot is not None
                and (source_port != port or int(source_slot) != slot)
            ):
                self.slot_states[source_port][int(source_slot)] = "Absent"
            self.slot_states[port][slot] = "Present"
            self.wafer_loaded = False
            self.wafer_aligned = False
            self.wafer_source_port = None
            self.wafer_source_slot = None
            self.recovered_port = port
            self.recovered_slot = slot
            self.last_transfer_outcome = "Completed"
            self.last_transfer_error = ""
            self.operation_status.setText("Unloaded")
            self._refresh_all()
            self._publish_runtime_state()
            self._set_status(
                f"Automatic wafer recovery stored slot {slot} and returned the wafer to Port {port}."
            )

        self._play_slot_animation(port, slot, ["Unloading"], finish)
        return True

    def _laser_sensitive_changed(self, checked):
        if checked == self._laser_baseline:
            if self.wafer_loaded:
                self.wafer_laser_sensitive = checked
            return
        if checked:
            QMessageBox.warning(
                self,
                "Selecting Laser Power Sensitive - Warning",
                SELECT_LASER_SENSITIVE_WARNING,
            )
        else:
            QMessageBox.warning(
                self,
                "Clearing Laser Power Sensitive - Warning",
                CLEAR_LASER_SENSITIVE_WARNING,
            )
        if self.wafer_loaded:
            self.wafer_laser_sensitive = checked

    def _set_orientation(self, label: str):
        degrees = label.split("(")[-1].rstrip(")")
        self.orientation_combo.setCurrentText(degrees)
        self._refresh_orientation_buttons()
        self._set_status(f"Required orientation changed to {degrees} deg.")

    def _orientation_combo_changed(self, value: str):
        self._refresh_orientation_buttons()
        if hasattr(self, "_sequence"):
            for panel in self.port_panels.values():
                panel.refresh()
            self._refresh_wafer_state()
        self._set_status(f"Change Orientation option set to {value} deg.")

    def _toggle_advanced(self):
        visible = self.advanced_button.isChecked()
        self.advanced_sim_panel.setVisible(visible)
        state = "shown" if visible else "hidden"
        self._set_status(f"Advanced options {state}.")

    def _laser_factor_changed(self, value: int):
        factor = value / 10000
        if abs(self.laser_factor_value.value() - factor) > 0.00005:
            self.laser_factor_value.blockSignals(True)
            self.laser_factor_value.setValue(factor)
            self.laser_factor_value.blockSignals(False)

    def _laser_factor_edited(self, factor: float):
        factor = min(0.3828, max(0.0, float(factor)))
        slider_value = int(round(factor * 10000))
        if self.laser_factor.value() != slider_value:
            self.laser_factor.blockSignals(True)
            self.laser_factor.setValue(slider_value)
            self.laser_factor.blockSignals(False)

    def _refresh_layer_combo(self, selected_name: Optional[str] = None):
        if not hasattr(self, "layer_combo"):
            return
        current_name = selected_name or self._layer_name(self.layer_combo.currentText())
        self.layer_combo.clear()
        for layer in self.layer_types:
            self.layer_combo.addItem(
                f"{layer['name']} ({float(layer['laser_power_limit']):.4f})"
            )
        for index, layer in enumerate(self.layer_types):
            if layer["name"] == current_name:
                self.layer_combo.setCurrentIndex(index)
                break

    def _open_layer_database(self):
        selected_name = self._layer_name(self.layer_combo.currentText())
        dialog = EditLayerDatabaseDialog(self.layer_types, selected_name, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_layers:
            self.layer_types = [dict(layer) for layer in dialog.result_layers]
            self._refresh_layer_combo(dialog.selected_layer_name)
            self._set_status("Layer database updated.")

    def _show_help(self):
        QMessageBox.information(
            self,
            "Wafer Handling Help",
            "Select a wafer slot, then click Load Wafer. Load + Align Wafer is available only "
            "when the inspection recipe has defined alignment points. Unload Wafer shows "
            "Unloading a Wafer until the wafer is back in the carrier. Use Automatic Wafer "
            "Recovery only when Unload Wafer cannot return the wafer. Do not remove a carrier "
            "while its wafer is on the chuck.",
        )

    def _refresh_all(self):
        for panel in self.port_panels.values():
            panel.refresh()
        self._refresh_orientation_buttons()
        self._refresh_wafer_controls()
        self._refresh_wafer_state()

    def _refresh_orientation_buttons(self):
        current = self.orientation_combo.currentText()
        for button in self.orientation_buttons:
            chosen = str(button.property("angle")) == current
            button.setChecked(chosen)
            button.mark.set_chosen(chosen)

    def _refresh_wafer_controls(self):
        active = (hasattr(self, "operation") and self.operation.active) or self._sequence_active
        has_selected_wafer = self.carrier_loaded[self.selected_port] and self.selected_slots[self.selected_port] is not None
        self.load_wafer_button.setEnabled(has_selected_wafer and not self.wafer_loaded and not active)
        can_align = self.alignment_sites_defined and self.wafer_type != "Blank"
        self.load_align_button.setEnabled(has_selected_wafer and not self.wafer_loaded and can_align and not active)
        self.align_button.setEnabled(self.wafer_loaded and can_align and not active)
        self.unload_wafer_button.setEnabled(self.wafer_loaded and not active)
        self.recovery_button.setEnabled(self.wafer_loaded and not active)
        self.failure_mode.setEnabled(not active)
        for button in self.orientation_buttons:
            button.setEnabled(not active)
        self.orientation_combo.setEnabled(not active)

    def _layer_name(self, text: str) -> str:
        for separator in ("(", "["):
            if separator in text:
                return text.split(separator)[0].strip()
        return text.strip()

    def _refresh_wafer_state(self):
        port = self.selected_port
        slot = self.selected_slots.get(port)
        slot_state = "Absent" if slot is None else self.slot_states[port].get(slot, "Absent")
        kind = wafer_thumbnail_kind(slot_state)
        angle = int(self.orientation_combo.currentText() or 0)
        self.wafer_disk.set_state(kind, angle)
        if kind in {"loaded", "aligned"}:
            rows = [
                ("Port", str(port)),
                ("Slot", str(slot)),
                ("State", "Loaded"),
                ("Alignment", "Aligned" if kind == "aligned" else "-"),
                ("Align. Angle", str(angle) if kind == "aligned" else "-"),
                ("Diameter", "300 mm"),
                ("Type", str(self.wafer_type)),
            ]
        else:
            rows = [
                ("Port", "-"),
                ("Slot", "-"),
                ("State", "Not Loaded"),
                ("Alignment", "-"),
                ("Align. Angle", "-"),
                ("Diameter", "-"),
                ("Type", "-"),
            ]
        self.wafer_state.setText(self._wafer_state_table(rows))

    def _wafer_state_table(self, rows) -> str:
        lines = ["<table cellspacing='0' cellpadding='0'>"]
        for name, value in rows:
            emphasis = "font-weight:700;" if value == "Not Loaded" else ""
            lines.append(
                f"<tr><td align='right' style='padding:0 8px 1px 0;'>{name}</td>"
                f"<td style='{emphasis}'>{value}</td></tr>"
            )
        lines.append("</table>")
        return "".join(lines)

    def _set_status(self, message: str):
        self.setWindowTitle(f"Wafer Handling - {message}")

    def _fit_within_host(self):
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        parent = self.parentWidget()
        limit_w = parent.width() if parent is not None and parent.width() > 0 else 0
        limit_h = parent.height() if parent is not None and parent.height() > 0 else 0
        if available is not None:
            limit_w = min(limit_w, available.width()) if limit_w else available.width()
            limit_h = min(limit_h, available.height()) if limit_h else available.height()
        if limit_w <= 0 or limit_h <= 0:
            return
        design_w, design_h = 960, 720
        scale = min(1.0, limit_w / design_w, limit_h / design_h)
        self.setMaximumSize(limit_w, limit_h)
        self.resize(max(640, int(design_w * scale)), max(480, int(design_h * scale)))

    def showEvent(self, event):  # noqa: N802 - Qt override
        self._fit_within_host()
        super().showEvent(event)


class SlotRow(QWidget):
    """One cassette slot: number, wafer symbol, and the slot bar."""

    def __init__(self, slot: int, on_select, parent=None):
        super().__init__(parent)
        self.slot = slot
        self.on_select = on_select
        self.wafer_state = "Absent"
        self.selected = False
        self.wafer_id = ""
        self.orientation = 180
        self.pulse = 1.0
        self.setMinimumHeight(14)
        self.setMaximumHeight(18)
        self.setCursor(Qt.PointingHandCursor)

    def set_state(self, state: str, selected: bool, wafer_id: str, orientation: int = 180):
        if state != self.wafer_state:
            self.pulse = 0.0 if state in {"Loading", "Aligning", "Unloading"} else 1.0
        self.wafer_state = state
        self.selected = selected
        self.wafer_id = wafer_id
        self.orientation = int(orientation)
        self.setToolTip(
            f"Slot {self.slot}: {state}" + (f"; Wafer ID {wafer_id}" if wafer_id else "")
        )
        self.update()

    def caption_text(self) -> str:
        captions = {
            "Loading": "Loading",
            "Aligning": "Aligning",
            "Unloading": "Unloading",
            "Loaded": "Loaded",
            "Aligned": "Aligned",
        }
        if self.wafer_state in {"Loading", "Aligning", "Unloading"}:
            return captions[self.wafer_state]
        if self.wafer_id and self.wafer_state in {"Loaded", "Aligned"}:
            return self.wafer_id
        return captions.get(self.wafer_state, "")

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.on_select(self.slot)
        super().mousePressEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QColor("#222222"))
            if self.height() < 16:
                font = painter.font()
                font.setPixelSize(11)
                painter.setFont(font)
            painter.drawText(0, 0, 18, self.height(), int(Qt.AlignRight | Qt.AlignVCenter), str(self.slot))

            circle_size = 12
            circle_x = 22
            circle_y = (self.height() - circle_size) // 2
            paint_slot_wafer_symbol(
                painter, circle_x, circle_y, circle_size, self.wafer_state, self.orientation
            )

            bar = self.rect().adjusted(38, 2, -4, -2)
            painter.setPen(QPen(QColor("#1d4f9c") if self.selected else QColor("#8a8a8a"), 1))
            painter.setBrush(QColor("#d7e4f8") if self.selected else QColor("#f4f4f4"))
            painter.drawRoundedRect(bar, 3, 3)
            caption = self.caption_text()
            if caption:
                painter.setPen(QColor("#111111"))
                font = painter.font()
                font.setPixelSize(9)
                painter.setFont(font)
                if self.wafer_state in {"Loading", "Aligning", "Unloading"}:
                    painter.setOpacity(0.25 + 0.75 * self.pulse)
                    shift = int((1.0 - self.pulse) * 16)
                    painter.drawText(bar.adjusted(shift, 0, 0, 0), int(Qt.AlignCenter), caption)
                else:
                    painter.drawText(bar, int(Qt.AlignCenter), caption)
        finally:
            painter.end()


class PortPanel(QFrame):
    def __init__(self, port_number: int, dialog: WaferHandlingDialog):
        super().__init__(dialog)
        self.port_number = port_number
        self.dialog = dialog
        self.slot_buttons = {}
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        commands = QHBoxLayout()
        self.load_button = QPushButton("Load")
        self.load_button.setIcon(self._cassette_icon())
        self.load_button.clicked.connect(lambda: self.dialog.load_carrier(self.port_number))
        self.unload_button = QPushButton("Unload")
        self.unload_button.setIcon(self._cassette_icon())
        self.unload_button.clicked.connect(lambda: self.dialog.unload_carrier(self.port_number))
        self.transfer_button = QPushButton("Manual Transfer")
        self.transfer_button.clicked.connect(lambda: self.dialog.push_manual_transfer(self.port_number))
        self.transfer_button.setVisible(False)
        commands.addWidget(self.load_button)
        commands.addWidget(self.unload_button)
        layout.addLayout(commands)
        layout.addWidget(self.transfer_button)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self.port_mark = QLabel("▶")
        self.port_mark.setStyleSheet("color: #2b5fd9; font-size: 13px; font-weight: 700;")
        self.port_mark.setFixedWidth(20)
        self.port_tab = QPushButton(f"Port {self.port_number}")
        self.port_tab.setCheckable(True)
        self.port_tab.clicked.connect(lambda: self.dialog.select_port(self.port_number))
        tab_row.addStretch(1)
        tab_row.addWidget(self.port_mark)
        tab_row.addWidget(self.port_tab)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)

        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.cassette_stack = MatchingStack()
        self.cassette_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        cassette = QFrame()
        cassette.setObjectName("loadPort")
        cassette.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        cassette.setStyleSheet(
            "QFrame#loadPort { background: #d4d4d4; border-left: 5px solid #6e6e6e; "
            "border-right: 5px solid #6e6e6e; border-bottom: 8px solid #6e6e6e; }"
        )
        cassette_layout = QVBoxLayout(cassette)
        cassette_layout.setContentsMargins(6, 2, 6, 2)
        cassette_layout.setSpacing(2)
        slots_page = QWidget()
        slots_page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        slots_layout = QVBoxLayout(slots_page)
        slots_layout.setContentsMargins(0, 0, 0, 0)
        slots_layout.setSpacing(0)
        for slot in range(25, 0, -1):
            row = SlotRow(slot, lambda value, port=self.port_number: self.dialog.select_slot(port, value))
            slots_layout.addWidget(row)
            self.slot_buttons[slot] = row
        empty = QFrame()
        empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        empty.setStyleSheet("background: #b9b9b9; border: none;")
        # Short windows must scroll the slot rows instead of stacking their hit areas.
        slot_view = QScrollArea()
        slot_view.setFrameShape(QFrame.NoFrame)
        slot_view.setWidgetResizable(True)
        slot_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        slot_view.setWidget(slots_page)
        slots_page.setAutoFillBackground(False)
        self.cassette_stack.addWidget(slot_view)
        self.cassette_stack.addWidget(empty)
        cassette_layout.addWidget(self.cassette_stack, 1)
        lamps = QHBoxLayout()
        lamps.setSpacing(6)
        lamps.addStretch(1)
        self.carrier_lamps = []
        for _ in range(2):
            lamp = QLabel()
            lamp.setFixedSize(10, 10)
            lamps.addWidget(lamp)
            self.carrier_lamps.append(lamp)
        lamps.addStretch(1)
        cassette_layout.addLayout(lamps)
        layout.addWidget(cassette, 1)

        self.carrier_state = QLabel()
        self.carrier_state.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.carrier_state.setWordWrap(True)
        self.carrier_state.setMinimumHeight(6 * self.carrier_state.fontMetrics().lineSpacing())
        layout.addWidget(self.carrier_state)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.LeftButton:
            self.dialog.select_port(self.port_number)
        super().mousePressEvent(event)

    def refresh(self):
        selected_port = self.dialog.selected_port == self.port_number
        carrier_loaded = self.dialog.carrier_loaded[self.port_number]
        selected_slot = self.dialog.selected_slots[self.port_number]
        self.port_tab.setChecked(selected_port)
        self.port_tab.setText(f"Port {self.port_number}")
        self.port_mark.setVisible(selected_port)
        wafer_from_port = self.dialog.wafer_loaded and self.dialog.wafer_source_port == self.port_number
        busy = self.dialog._sequence_active
        mapped = carrier_loaded and bool(self.dialog.carrier_mapped[self.port_number])
        self.load_button.setEnabled(not carrier_loaded and not busy)
        self.unload_button.setEnabled(carrier_loaded and not busy and not wafer_from_port)
        self._refresh_transfer_button(busy)
        self.cassette_stack.setCurrentIndex(0 if mapped else 1)
        self.carrier_lamps[0].setStyleSheet(_lamp_style(carrier_loaded))
        self.carrier_lamps[1].setStyleSheet(_lamp_style(mapped))
        for slot, row in self.slot_buttons.items():
            row.setEnabled(carrier_loaded)
            state = self.dialog.slot_states[self.port_number].get(slot, "Absent")
            wafer_id = ""
            if state in {"Loaded", "Aligned"}:
                wafer_id = self.dialog.wafer_ids[self.port_number].get(slot, "")
            row.set_state(
                state,
                carrier_loaded and selected_slot == slot,
                wafer_id,
                int(self.dialog.orientation_combo.currentText() or 0),
            )
        if carrier_loaded and mapped:
            carrier_state = "Mapped"
            port_state = "Carrier Present & Unclamped"
            transfer = "Carrier Allocated to Equipment"
        elif carrier_loaded:
            carrier_state = "Present"
            port_state = "Carrier Present & Unclamped"
            transfer = "Ready to Unload"
        else:
            carrier_state = "No Cassette"
            port_state = "Ready to Load"
            transfer = "Ready to Load"
        pending = self.dialog.manual_transfers.get(self.port_number)
        if pending:
            transfer = "Manual Load" if pending["kind"] == "load" else "Manual Unload"
            if pending["placed"]:
                transfer += " / Carrier Moved"
        self.carrier_state.setText(
            f"Carrier State   {carrier_state}\n"
            f"Port State      {port_state}\n"
            f"Transfer State  {transfer}\n"
            "Port Size       300 mm"
        )

    def _refresh_transfer_button(self, busy: bool):
        del busy
        present = self.dialog._pushbutton_present()
        self.transfer_button.setVisible(present)
        if not present:
            self.transfer_button.setEnabled(False)
            self.transfer_button.setProperty("lit", False)
            self.transfer_button.setProperty("blinking", False)
            return
        pending = self.port_number in self.dialog.manual_transfers
        enabled = self.dialog.manual_pushbutton_enabled(self.port_number)
        blinking = pending
        lit = enabled and (not pending or self.dialog.transfer_blink_on)
        self.transfer_button.setEnabled(enabled)
        self.transfer_button.setProperty("lit", bool(lit))
        self.transfer_button.setProperty("blinking", bool(blinking))
        if lit:
            self.transfer_button.setStyleSheet(
                "background: #b7e38a; border: 2px solid #2f7d32; font-weight: 700;"
            )
        else:
            self.transfer_button.setStyleSheet(
                "background: #d8d5cc; color: #8a8a8a; border: 1px solid #8a8a8a;"
            )

    def _cassette_icon(self) -> QIcon:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setPen(QPen(QColor("#8a3e00"), 1))
        painter.setBrush(QColor("#e36c12"))
        painter.drawRoundedRect(1, 1, 14, 14, 2, 2)
        painter.end()
        return QIcon(pixmap)

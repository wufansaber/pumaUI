from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import shutil
import time
from typing import List, Tuple

from .machine_profile import DEFAULT_SCAN_LINE, UI_VERSION
from .config import MAIN_WINDOW_FRACTION
from .display_colors import display_colors, initial_display_scheme
from .demo_content import (
    ensure_demo_recipe,
    ensure_demo_review_results,
    ensure_virtual_figure_recipe,
    prepare_loaded_recipe,
)
from .modules.configure_overview import DEFAULT_VISIBLE_RECIPE_PARAMETERS, SelectVisibleRecipeParametersDialog
from .modules.defect_data import SelectDefectDataDialog, SelectImportedWaferDialog
from .modules.design_based_binning import DBBSetupDialog, DBBViewDialog, DBCSetupDialog, DesignRegistrationDialog, normalized_dbb_state
from .modules.image_display import ImageDisplayWindow
from .modules.optics import OpticsControls, PIXEL_SIZES
from .modules.optics_files import OpticsFiles, default_inspection_optics_files
from .modules.results_review.dialogs import AdvancedReviewOpticsSettingsDialog, default_review_optics_files
from .modules.inspection_matching import InspectionMatchingUtilityDialog
from .modules.inspection_tests import SamplePlanColorsDialog, TestsSetupDialog
from .modules.inspection_tests.fourier import fourier_channel_training_score
from .modules.inspection_tests.light_training import (
    light_channel_metrics, noise_box_image, regional_light_rows,
)
from .modules.die_grid import InspectionGrid, care_rectangles, inspection_layout
from .modules.inspection_tests.sample_plan import inspectable_die_count, paint_sample_grid
from .modules.lot_plan import LotPlanDialog, update_lot_plan_tests, validate_lot_plan
from .modules.results_review import (
    KlarfMatchDialog,
    ReviewWorkspace,
    SelectLotResultsDialog,
    import_klarf_text,
    recipe_from_klarf,
)
from .modules.results_review.icons import icon as review_icon
from .modules.results_review.models import upgrade_sensitivity_recipe, version_match_errors
from .modules.run_control import (
    InspectionJobQueueDialog,
    OpenLotResultRunLogDialog,
    PrintOnRunDialog,
    RunLogDialog,
    RunOneWaferDialog,
    RunStatusDialog,
    backup_more_lot_results_enabled,
    config_tag,
    default_slot_wafer_id,
    format_elapsed,
    generate_inspection_result,
    job_execution_plan,
    lot_wafer_statistics,
    manual_alignment_enabled,
    recipe_alignment_without_temporary,
    temporary_alignment_enabled,
    run_reference_results,
)
from .modules.run_control.models import (
    cag_mapping_enabled, machine_setup_errors, maximum_nef_classifiers, maximum_tests_in_recipe, minimum_fill_gap_um,
    orientation_setup_errors, recipe_for_test, scan_progress,
)
from .modules.run_control.setup_view import (
    RunCommandPage,
    SetupRunLotSummary,
    SetupRunPage,
    SetupRunStatusWindow,
    inspecting_status_message,
    inspecting_swath,
)
from .modules.sizing import SizingRecipeDialog, SizingSetupTool
from .modules.system_status import (
    AlarmCenterDialog,
    ClickAndMarkConfigurationDialog,
    CommunicationStatusDialog,
    DataTransferQueueDialog,
    DeleteInspectionsDialog,
    EquipmentConstantsDialog,
    E84RealTimeSignalDialog,
    ErrorMessageDialog,
    FileAdministrationDialog,
    InitializeSubsystemsDialog,
    LotSummaryDialog,
    PreventiveMaintenanceDialog,
    RenameLotDialog,
    SendLotsDialog,
    SoftwareOptionsDialog,
    SystemLogDialog,
    TransferConfigurationDialog,
    WaferHandlerConfigDialog,
    load_port_transfer_settings,
    wafer_id_session_settings,
    BackupArchiveRestoreDialog,
    CarrierManagementDialog,
    ControlJobManagementDialog,
    DiskAdminDialog,
    ERCManagerDialog,
    LoadPortIndicatorDialog,
    LogSettingsDialog,
    SecsOperationsDialog,
    SignalTowerDialog,
    SubstrateTrackingDialog,
    ToolsConfigurationDialog,
    UserAdministrationDialog,
    UserPreferencesDialog,
    control_job_access,
    normalized_system_admin_state,
    normalized_communication_status,
    normalized_data_transfer,
)
from .modules.wafer_post_processing import WaferPostProcessingDialog
from .modules.recipe_lifecycle import (
    ExtractComponentDialog,
    ImportRecipeSourceDialog,
    InspectionPropertiesDialog,
    InsertComponentDialog,
    RecipeGenerationDialog,
    RecipeHistoryDialog,
    OverwriteConfirmationDialog,
    RecipeImportDialog,
    SaveInspectionDialog,
)
from .modules.select_inspection import OpenInspectionRecipeDialog
from .modules.wafer_alignment import AlignmentMenuDialog
from .modules.wafer_handling import WaferHandlingDialog
from .modules.wafer_handling.dialog import (
    config_laser_power_sensitive,
    new_recipe_laser_power_sensitive,
)
from .modules.wafer_map import WaferMapSetupDialog
from .modules.wafer_properties import WaferPropertiesDialog
from .modules.wafer_properties.dialogs import normalize_wafer_properties
from .modules.xp_offline import (
    CAGEditorDialog,
    GDS2CAConverterDialog,
    ManualAssistDialog,
    RDSManagerDialog,
    RecipeComparatorDialog,
    RegistrationSiteLibraryDialog,
    XPRecipeGeneratorDialog,
    apply_component_to_recipe,
    normalized_xp_state,
)
from .recipe_store import RecipeStore, klarf_directory, recipe_folder_for, recipe_key
from .qt_compat import (
    QAction,
    QApplication,
    QColor,
    QComboBox,
    QDoubleSpinBox,
    QDialog,
    QDesktopServices,
    QEasingCurve,
    QEventLoop,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QIcon,
    QLabel,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPrintDialog,
    QPrinter,
    QPropertyAnimation,
    QPushButton,
    QRectF,
    QScrollArea,
    QSize,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QToolBar,
    QTimer,
    Qt,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from . import theme
from .widgets import (
    ActionLabel,
    ClassicButton,
    DieCornerMap,
    EmptyScrollTrack,
    FullscreenWindowAdapter,
    NavigationPanel,
    OverviewWaferMap,
    SectionBox,
    StatusDot,
    SubmenuButtonRow,
    WindowCaptionButtons,
    wafer_disk_with_notch,
)


class DieCornerImage(QWidget):
    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#5f8790"))
            painter.setPen(QPen(QColor("#527780"), 1))
            for offset in range(0, self.width(), 7):
                painter.drawLine(offset, 0, offset + self.height(), self.height())
            corner_x = int(self.width() * 0.48)
            corner_y = int(self.height() * 0.49)
            painter.setBrush(QColor("#c8c2e8"))
            painter.setPen(QPen(QColor("#8d85bb"), 2))
            painter.drawRect(corner_x, corner_y, self.width(), self.height())
            painter.setPen(QPen(QColor("#42505f"), 3))
            painter.drawLine(corner_x, corner_y, corner_x, self.height())
            painter.drawLine(corner_x, corner_y, self.width(), corner_y)
            painter.setPen(QPen(QColor("#00a040"), 2))
            painter.drawLine(corner_x - 28, corner_y, corner_x + 28, corner_y)
            painter.drawLine(corner_x, corner_y - 28, corner_x, corner_y + 28)
            painter.setPen(QPen(QColor("#b8b8b8"), 2))
            painter.drawEllipse(self.width() - 18, self.height() - 18, 8, 8)
            painter.drawLine(self.width() - 12, self.height() - 12, self.width() - 6, self.height() - 6)
        finally:
            painter.end()


class DieCornerZoomDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Die Corner Image")
        self.setFixedSize(820, 570)
        self.setStyleSheet(
            """
            QDialog {
                background: #ffffff;
                color: #111111;
                font-family: Arial, Helvetica, sans-serif;
            }
            QLabel {
                font-size: 22px;
                font-weight: 700;
            }
            QPushButton#closeButton {
                background: #c93b31;
                border: 1px solid #ffffff;
                color: #ffffff;
                font-size: 18px;
                font-weight: 700;
                padding: 0;
            }
            """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 18, 18)
        root.setSpacing(10)

        header = QHBoxLayout()
        low_title = QLabel("Low Mag Image")
        high_title = QLabel("High Mag Image")
        header.addWidget(low_title)
        header.addStretch(1)
        header.addWidget(high_title)
        header.addSpacing(150)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(54)
        body.addWidget(DieCornerImage(255), alignment=Qt.AlignBottom)

        high_frame = QFrame()
        high_frame.setFixedWidth(456)
        high_layout = QVBoxLayout(high_frame)
        high_layout.setContentsMargins(0, 0, 0, 0)
        high_layout.setSpacing(4)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_button = QPushButton("x")
        close_button.setObjectName("closeButton")
        close_button.setFixedSize(28, 28)
        close_button.clicked.connect(self.accept)
        close_row.addWidget(close_button)
        high_layout.addLayout(close_row)
        image_row = QHBoxLayout()
        image_row.setContentsMargins(0, 0, 0, 0)
        image_row.addWidget(DieCornerImage(440))
        high_layout.addLayout(image_row)
        body.addWidget(high_frame, alignment=Qt.AlignTop)
        root.addLayout(body, 1)


class WaferMapImage(QWidget):
    def __init__(self, size: int = 460, blank: bool = False, parent=None):
        super().__init__(parent)
        self.blank = blank
        self.setFixedSize(size, size)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(), QColor("#ffffff"))
            rect = self.rect().adjusted(16, 16, -26, -26)
            side = min(rect.width(), rect.height())
            x = rect.center().x() - side // 2
            y = rect.center().y() - side // 2
            painter.setBrush(QColor("#ffffff" if self.blank else "#f7f7f7"))
            painter.setPen(QPen(QColor("#c8c8c8" if self.blank else "#b0b0b0"), 2))
            painter.drawEllipse(x, y, side, side)
            if self.blank:
                return

            center_x = x + side / 2
            center_y = y + side / 2
            radius = side / 2
            step = max(4, side // 48)
            painter.setPen(QPen(QColor("#c5c5c5"), 1))
            for offset in range(step, side, step):
                x_line = x + offset
                dx = x_line - center_x
                y_extent = int((radius * radius - dx * dx) ** 0.5) if abs(dx) <= radius else 0
                painter.drawLine(x_line, int(center_y - y_extent), x_line, int(center_y + y_extent))
                y_line = y + offset
                dy = y_line - center_y
                x_extent = int((radius * radius - dy * dy) ** 0.5) if abs(dy) <= radius else 0
                painter.drawLine(int(center_x - x_extent), y_line, int(center_x + x_extent), y_line)

            painter.setPen(QPen(QColor("#00a040"), 3))
            painter.drawLine(int(center_x), int(center_y - 10), int(center_x), int(center_y + 10))
            painter.drawLine(int(center_x - 10), int(center_y), int(center_x + 10), int(center_y))
            painter.setPen(QPen(QColor("#b8b8b8"), 3))
            painter.drawEllipse(self.width() - 34, self.height() - 34, 13, 13)
            painter.drawLine(self.width() - 24, self.height() - 24, self.width() - 14, self.height() - 14)
        finally:
            painter.end()


class WaferMapZoomDialog(QDialog):
    def __init__(self, parent=None, blank: bool = False):
        super().__init__(parent)
        self.blank = blank
        self.setWindowTitle("Wafer Map Image")
        self.setFixedSize(560, 610)
        from .modules.wafer_map.dialog import wafer_map_chrome

        self.setStyleSheet(wafer_map_chrome())
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 18, 18, 18)
        header = QHBoxLayout()
        title = QLabel("Wafer Map Image")
        title.setProperty("role", "section")
        header.addWidget(title)
        header.addStretch(1)
        close_button = QPushButton("x")
        close_button.setObjectName("closeButton")
        close_button.clicked.connect(self.accept)
        header.addWidget(close_button)
        root.addLayout(header)
        root.addWidget(WaferMapImage(500, blank=blank), alignment=Qt.AlignCenter)


class CareAreasPreview(QWidget):
    def __init__(self, width: int = 150, height: int = 148, zoom_callback=None, parent=None, show_magnifier: bool = True):
        super().__init__(parent)
        self.zoom_callback = zoom_callback
        self.show_magnifier = show_magnifier
        self.setFixedSize(width, height)
        self.setMouseTracking(True)
        self.rectangles = ([], [])
        self.wafer = False
        self.aspect = 1.0

    def set_test(self, test):
        state = test.get("care_areas") or {}
        self.rectangles = care_rectangles(test)
        self.wafer = state.get("coordinate_space") == "wafer"
        width, height = state.get("die_size_um") or (5100, 16600)
        self.aspect = 1.0 if self.wafer else max(1, float(width)) / max(1, float(height))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            available = self.width() - (28 if self.show_magnifier else 8)
            height = min(self.height() - 8, available / self.aspect)
            width = height * self.aspect
            left, top = (available - width) / 2 + 4, (self.height() - height) / 2
            outline = QPainterPath()
            bounds = QRectF(left, top, width, height)
            if self.wafer:
                outline.addEllipse(bounds)
            else:
                outline.addRect(bounds)
            painter.fillPath(outline, QColor("#ffffff"))
            painter.save()
            painter.setClipPath(outline)
            for rectangles, color in zip(self.rectangles, ("#919508", "#424846")):
                for x, y, w, h in rectangles:
                    painter.fillRect(QRectF(left + x * width, top + y * height,
                                            max(1, w * width), max(1, h * height)), QColor(color))
            painter.restore()
            painter.setPen(QPen(QColor("#888888"), 1))
            painter.drawPath(outline)
            if self.show_magnifier:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#8a8a8a"), 1.4))
                glass_x = self.width() - 20
                glass_y = self.height() - 22
                painter.drawEllipse(glass_x, glass_y, 10, 10)
                painter.drawLine(glass_x + 8, glass_y + 8, glass_x + 14, glass_y + 14)
        finally:
            painter.end()

    def _over_magnifier(self, pos) -> bool:
        return self.show_magnifier and pos.x() >= self.width() - 28 and pos.y() >= self.height() - 30

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self.zoom_callback and self._over_magnifier(pos):
            self.zoom_callback()
        if event is not None:
            event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self.setCursor(Qt.PointingHandCursor if self._over_magnifier(pos) else Qt.ArrowCursor)


class SamplePlanPreview(QWidget):
    grid = None

    def __init__(self, size: int = 168, zoom_callback=None, parent=None, show_magnifier: bool = True):
        super().__init__(parent)
        self.zoom_callback = zoom_callback
        self.show_magnifier = show_magnifier
        self.setFixedSize(size, size)
        self.setMouseTracking(True)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            right_margin = 28 if self.show_magnifier else 8
            bottom_margin = 22 if self.show_magnifier else 8
            rect = self.rect().adjusted(4, 2, -right_margin, -bottom_margin)
            side = min(rect.width(), rect.height())
            x = rect.left() + max(0, (rect.width() - side) // 2)
            y = rect.top()
            center_x = x + side / 2
            center_y = y + side / 2
            radius = side / 2
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(180, 180, 180, 40))
            painter.drawEllipse(int(x) + 3, int(y) + 3, side, side)
            clip = QPainterPath()
            clip.addEllipse(x, y, side, side)
            painter.setClipPath(clip)
            painter.fillRect(int(x), int(y), side, side, QColor("#e6e9f0"))
            if self.grid:
                paint_sample_grid(painter, self.grid, x, y, side, palette=display_colors(self, "Setup"))
            painter.setClipping(False)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#d5d5d5"), 3))
            painter.drawEllipse(int(x), int(y), side, side)
            painter.setPen(QPen(QColor("#b7b7b7"), 1))
            painter.drawEllipse(int(x), int(y), side, side)
            if self.show_magnifier:
                painter.setPen(QPen(QColor("#8a8a8a"), 1.4))
                glass_x = self.width() - 20
                glass_y = self.height() - 20
                painter.drawEllipse(glass_x, glass_y, 10, 10)
                painter.drawLine(glass_x + 8, glass_y + 8, glass_x + 14, glass_y + 14)
        finally:
            painter.end()

    def _over_magnifier(self, pos) -> bool:
        return self.show_magnifier and pos.x() >= self.width() - 28 and pos.y() >= self.height() - 28

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self.zoom_callback and self._over_magnifier(pos):
            self.zoom_callback()
        if event is not None:
            event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self.setCursor(Qt.PointingHandCursor if self._over_magnifier(pos) else Qt.ArrowCursor)


class LightChannelValues(QWidget):
    """Keep the three overview columns aligned even for short values such as -1."""

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.columns = [QLabel() for _ in range(3)]
        for label in self.columns:
            label.setAlignment(Qt.AlignCenter)
            layout.addWidget(label, 1)

    def set_rows(self, rows):
        for i, label in enumerate(self.columns):
            label.setText("\n".join(row[i] if i < len(row) else "" for row in rows))

    def text(self):
        lines = [label.text().split("\n") for label in self.columns]
        return "\n".join("    ".join(row).rstrip() for row in zip(*lines))


class NoiseBoxStrip(QWidget):
    """Stacked PILO noise-box images shown in the recipe overview."""

    def __init__(self, zoom_callback=None, parent=None, show_magnifier: bool = True):
        super().__init__(parent)
        self.zoom_callback = zoom_callback
        self.show_magnifier = show_magnifier
        self.images = []
        self.setFixedSize(78 if show_magnifier else 150, 118 if show_magnifier else 220)
        self.setMouseTracking(True)
        if show_magnifier:
            self.setToolTip("Click the magnifier to view the PILO Noise Box images")

    def _over_magnifier(self, pos) -> bool:
        return self.show_magnifier and pos.x() >= self.width() - 24 and pos.y() >= self.height() - 24

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            left = 8
            top = 4
            width = self.width() - (28 if self.show_magnifier else 16)
            bar_height = max(8, (self.height() - 14) // 3)
            for index, image in enumerate(self.images):
                y = top + index * (bar_height + 2)
                painter.drawImage(QRectF(left, y, width, bar_height), image)
                painter.setPen(QPen(QColor("#6a6a6a"), 1))
                painter.drawRect(left, y, width, bar_height)
            if self.show_magnifier:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#8a8a8a"), 1.4))
                glass_x = self.width() - 18
                glass_y = self.height() - 18
                painter.drawEllipse(glass_x, glass_y, 9, 9)
                painter.drawLine(glass_x + 7, glass_y + 7, glass_x + 13, glass_y + 13)
        finally:
            painter.end()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self.zoom_callback and self._over_magnifier(pos):
            self.zoom_callback()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self.setCursor(Qt.PointingHandCursor if self._over_magnifier(pos) else Qt.ArrowCursor)


class OverviewPreviewDialog(QDialog):
    def __init__(self, title: str, preview: QWidget, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(
            "QDialog { background: #ffffff; font-family: Arial; } "
            "QLabel { font-size: 18px; font-weight: 700; } "
            "QPushButton { min-width: 80px; min-height: 26px; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)
        root.addWidget(QLabel(title))
        root.addWidget(preview, alignment=Qt.AlignCenter)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        root.addWidget(close_button, alignment=Qt.AlignRight)
        self.adjustSize()


class _HistoryLogIcon(QWidget):
    """Small document icon that opens the Recipe History Log."""

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback
        self.setFixedSize(16, 16)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Open Recipe History Log")

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#2f5fbf"), 1))
            painter.setBrush(QColor("#f7f8ff"))
            painter.drawRect(2, 1, 10, 13)
            painter.setPen(QPen(QColor("#2f5fbf"), 1))
            painter.drawLine(4, 5, 10, 5)
            painter.drawLine(4, 8, 10, 8)
            painter.drawLine(4, 11, 8, 11)
        finally:
            painter.end()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if self.callback:
            self.callback()
        if event is not None:
            event.accept()


class PumaMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Wafer Inspection System - Puma 9980 UI")
        self.setWindowIcon(self._wafer_handling_icon())
        self._resize_for_screen(default_width=1600, default_height=900, minimum_width=1180, minimum_height=720)
        self.visible_recipe_parameters = dict(DEFAULT_VISIBLE_RECIPE_PARAMETERS)
        self.recipe_store = RecipeStore(default_recipes=OpenInspectionRecipeDialog.RECIPES)
        self.display_color_scheme = initial_display_scheme(self.recipe_store)
        self.recipe_store.purge_jobs()
        ensure_demo_recipe(self.recipe_store, persist=False)
        ensure_virtual_figure_recipe(self.recipe_store, persist=False)
        stored_overview_parameters = self.recipe_store.get_preferences().get(
            "visible_recipe_parameters", {}
        )
        if isinstance(stored_overview_parameters, dict):
            self.visible_recipe_parameters.update(stored_overview_parameters)
        self.current_recipe = self.recipe_store.new_recipe()
        self._recipe_loaded_from_library = False
        self.wafer_runtime_state = {
            "selected_port": 1,
            "carrier_loaded": {1: True, 2: False},
            "selected_slots": {1: 25, 2: None},
            "wafer_loaded": False,
            "wafer_aligned": False,
            "required_orientation": "180",
        }
        self._apply_new_recipe_laser_default(self.current_recipe)
        self.recipe_overview_sections = {}
        self.recipe_overview_groups = {}
        self.recipe_overview_rows = {}
        self.overview_action_labels = {}
        self.overview_status_dots = {}
        self._navigation_history = ["home"]
        self._navigation_index = 0
        self._active_route_key = "home"
        self.die_layout_labels = {}
        self.test_overview_labels = {}
        self.test_overview_contexts = []
        self.selected_test_index = 0
        self.alignment_context_active = False
        self.image_display_window = None
        self.optics_engaged = True
        self.optics_applied_settings = {}
        self.ruler_visible = False
        self.wafermap_image_acquired = False
        self.wafermap_image_visible = False
        self.setup_toolbar_user_visible = True
        self.review_toolbar_visible = True
        self.review_image_toolbar_visible = True
        self.alarm_events = []
        self._build_menus()
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()
        self._navigate_to("home", record=False)
        self._apply_recipe_overview_visibility()
        self._set_current_recipe(self.current_recipe, message="New inspection loaded")
        self.setStyleSheet(
            """
            QMainWindow, QWidget#root {
                background: #cfcbc2;
                color: #16181c;
            }
            QMenuBar {
                background: #d7d4cc;
                border-bottom: 1px solid #8c8982;
                padding: 1px 6px;
            }
            QMenuBar::item {
                padding: 4px 10px;
            }
            QToolBar {
                background: #c9c5bc;
                border-top: 1px solid #f8f8f8;
                border-bottom: 1px solid #79766e;
                spacing: 4px;
                padding: 3px 8px;
            }
            QToolBar QComboBox, QToolBar QSpinBox, QToolBar QDoubleSpinBox {
                min-height: 20px;
                max-height: 22px;
                padding: 0 3px;
                font-size: 10px;
            }
            QStatusBar {
                background: #d8d5cc;
                border-top: 1px solid #8f8b82;
                font-size: 10px;
            }
            """
        )
        self.fullscreen_adapter = FullscreenWindowAdapter(self, base=(1600, 900))
        # Full screen drops the native title bar, so the main window needs its
        # own minimize / restore / close controls in the top-right corner.
        self.window_buttons = WindowCaptionButtons(self, self)
        self.menuBar().setCornerWidget(self.window_buttons, Qt.TopRightCorner)
        self.window_buttons.sync()
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.timeout.connect(self.window_buttons.sync)

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        timer = getattr(self, "_caption_timer", None)
        if timer is not None:
            # Deferred: resizing the menu bar corner widget while Windows is
            # still dispatching the window-state change aborts the process.
            timer.start(0)

    def _resize_for_screen(
        self,
        default_width: int,
        default_height: int,
        minimum_width: int,
        minimum_height: int,
    ):
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(default_width, default_height)
            self.setMinimumSize(minimum_width, minimum_height)
            return

        available = screen.availableGeometry()
        width = min(default_width, max(minimum_width, int(available.width() * MAIN_WINDOW_FRACTION)))
        height = min(default_height, max(minimum_height, int(available.height() * MAIN_WINDOW_FRACTION)))
        self.resize(width, height)
        self.setMinimumSize(minimum_width, minimum_height)
        self.move(
            available.x() + (available.width() - width) // 2,
            available.y() + (available.height() - height) // 2,
        )

    def _build_menus(self):
        menu = self.menuBar()
        file_menu = menu.addMenu("File")
        new_inspection = QAction("New Inspection", self)
        new_inspection.setShortcut("Ctrl+N")
        new_inspection.triggered.connect(self.new_inspection)
        file_menu.addAction(new_inspection)
        save_inspection = QAction("Save Inspection", self)
        save_inspection.setShortcut("Ctrl+I")
        save_inspection.triggered.connect(self.save_inspection)
        file_menu.addAction(save_inspection)
        save_as = QAction("Save Inspection As...", self)
        save_as.triggered.connect(lambda: self.save_inspection(save_copy=True))
        file_menu.addAction(save_as)
        open_inspection = QAction("Open Inspection...", self)
        open_inspection.triggered.connect(lambda: self._navigate_to("select_inspection"))
        file_menu.addAction(open_inspection)
        inspection_properties = QAction("Inspection Properties...", self)
        inspection_properties.triggered.connect(
            lambda: self._navigate_to("inspection_properties")
        )
        file_menu.addAction(inspection_properties)
        print_window = QAction("Print Window", self)
        print_window.setShortcut("Ctrl+P")
        print_window.triggered.connect(self.print_current_view)
        file_menu.addAction(print_window)
        file_admin = QAction("FileAdmin Utility...", self)
        file_admin.triggered.connect(self.open_file_admin_utility)
        file_menu.addAction(file_admin)
        log_off = QAction("Log Off", self)
        log_off.triggered.connect(self.log_off_user)
        file_menu.addAction(log_off)
        file_menu.addSeparator()
        shutdown = QAction("Shutdown Application...", self)
        shutdown.setShortcut("Ctrl+Q")
        shutdown.triggered.connect(self.request_shutdown)
        file_menu.addAction(shutdown)

        edit_menu = menu.addMenu("Edit")
        extract = QAction("Extract Component", self)
        extract.triggered.connect(self.extract_components)
        edit_menu.addAction(extract)
        insert = QAction("Insert Component", self)
        insert.triggered.connect(self.insert_components)
        edit_menu.addAction(insert)
        edit_menu.addSeparator()
        self.copy_test_action = QAction("Copy Test", self)
        self.copy_test_action.setEnabled(False)
        self.copy_test_action.triggered.connect(self._copy_active_test)
        edit_menu.addAction(self.copy_test_action)
        self.paste_test_action = QAction("Paste Test", self)
        self.paste_test_action.setEnabled(False)
        self.paste_test_action.triggered.connect(self._paste_active_test)
        edit_menu.addAction(self.paste_test_action)
        edit_menu.addSeparator()
        self.copy_sample_plan_action = QAction("Copy Sample Plan", self)
        self.copy_sample_plan_action.setShortcut("Ctrl+Shift+C")
        self.copy_sample_plan_action.setEnabled(False)
        self.copy_sample_plan_action.triggered.connect(self._copy_active_sample_plan)
        edit_menu.addAction(self.copy_sample_plan_action)
        self.paste_sample_plan_action = QAction("Paste Sample Plan", self)
        self.paste_sample_plan_action.setShortcut("Ctrl+Shift+V")
        self.paste_sample_plan_action.setEnabled(False)
        self.paste_sample_plan_action.triggered.connect(self._paste_active_sample_plan)
        edit_menu.addAction(self.paste_sample_plan_action)

        optics_menu = menu.addMenu("Optics")
        review_optics = QAction("Advanced Review Optics Settings", self)
        review_optics.triggered.connect(self.open_review_optics)
        optics_menu.addAction(review_optics)

        setup_menu = menu.addMenu("Set Up")
        select_inspection = QAction("Select Inspection", self)
        select_inspection.triggered.connect(lambda: self._navigate_to("select_inspection"))
        setup_menu.addAction(select_inspection)
        wafer_menu = setup_menu.addMenu("Wafer")
        wafer_properties = QAction("Wafer Properties", self)
        wafer_properties.triggered.connect(lambda: self._navigate_to("wafer_properties"))
        wafer_menu.addAction(wafer_properties)
        alignment = QAction("Alignment", self)
        alignment.triggered.connect(lambda: self._navigate_to("alignment"))
        wafer_menu.addAction(alignment)
        wafermap = QAction("Wafermap", self)
        wafermap.triggered.connect(lambda: self._navigate_to("wafer_map"))
        wafer_menu.addAction(wafermap)
        registration_sites = QAction("Registration Site...", self)
        registration_sites.triggered.connect(
            lambda: self._navigate_to("registration_sites")
        )
        wafer_menu.addAction(registration_sites)
        self.design_registration_action = QAction("Design Registration...", self)
        self.design_registration_action.triggered.connect(self.open_design_registration)
        wafer_menu.addAction(self.design_registration_action)
        self.dbc_setup_action = QAction("DBC Setup...", self)
        self.dbc_setup_action.triggered.connect(self.open_dbc_setup)
        wafer_menu.addAction(self.dbc_setup_action)
        select_defect_data = QAction("Select Defect Data", self)
        select_defect_data.triggered.connect(
            lambda: self._navigate_to("select_defect_data")
        )
        wafer_menu.addAction(select_defect_data)
        tests_action = QAction("Tests", self)
        tests_action.triggered.connect(lambda: self._navigate_to("tests"))
        setup_menu.addAction(tests_action)
        lot_plan = QAction("Lot Plan", self)
        lot_plan.triggered.connect(lambda: self._navigate_to("lot_plan"))
        setup_menu.addAction(lot_plan)
        wafer_post_processing = QAction("Wafer Post Processing", self)
        wafer_post_processing.triggered.connect(
            lambda: self._navigate_to("wafer_post_processing")
        )
        setup_menu.addAction(wafer_post_processing)
        xp_generation = QAction("Recipe Generation...", self)
        xp_generation.setToolTip(
            "Define AutoLearn-Ready recipes. Recipe Generation is part of the XP option."
        )
        xp_generation.triggered.connect(self.open_xp_recipe_generation)
        setup_run_menu = setup_menu.addMenu("Setup Run")
        run_one = QAction("Run One Wafer", self)
        run_one.triggered.connect(self.open_run_one_wafer)
        setup_run_menu.addAction(run_one)
        setup_run_menu.addAction("View Current Run Log", self.open_current_run_log)
        self.snapshot_review_action = QAction("Snapshot Review", self)
        self.snapshot_review_action.setEnabled(False)
        self.snapshot_review_action.triggered.connect(self.open_latest_snapshot)
        setup_run_menu.addAction(self.snapshot_review_action)
        setup_menu.addAction(save_inspection)
        setup_menu.addAction(xp_generation)
        end_setup = QAction("End", self)
        end_setup.setToolTip("Return to the main menu.")
        end_setup.triggered.connect(lambda: self._navigate_to("home"))
        setup_menu.addAction(end_setup)
        self.dbb_setup_action = QAction("Design Based Binning...", self)
        self.dbb_setup_action.triggered.connect(self.open_dbb_setup)
        setup_menu.addAction(self.dbb_setup_action)
        sizing_recipe = QAction("Sizing...", self)
        sizing_recipe.triggered.connect(self.open_sizing_recipe_setup)
        setup_menu.addAction(sizing_recipe)

        run_menu = menu.addMenu("Run")
        queue = QAction("Inspection Queue", self)
        queue.triggered.connect(self.open_job_queue)
        run_menu.addAction(queue)
        self.run_lot_plan_action = QAction("Lot Plan", self)
        self.run_lot_plan_action.triggered.connect(self.open_run_lot_plan)
        run_menu.addAction(self.run_lot_plan_action)
        self.run_snapshot_review_action = QAction("Snapshot Review", self)
        self.run_snapshot_review_action.setEnabled(False)
        self.run_snapshot_review_action.triggered.connect(self.open_latest_snapshot)
        run_menu.addAction(self.run_snapshot_review_action)
        run_menu.addAction("View Run Log", lambda: self.open_system_log("run", "Open Lot Result"))
        review_result = QAction("Review Wafer", self)
        review_result.triggered.connect(self.open_review_results)
        run_menu.addAction(review_result)

        review_menu = menu.addMenu("Review")
        select_lot = QAction("Select Lot Results", self)
        select_lot.triggered.connect(self.open_review_results)
        review_menu.addAction(select_lot)
        import_klarf = QAction("Import KLARF...", self)
        import_klarf.triggered.connect(self.import_review_klarf)
        review_menu.addAction(import_klarf)
        sizing_setup = QAction("Sizing Setup Tool...", self)
        sizing_setup.triggered.connect(self.open_sizing_setup)
        review_menu.addAction(sizing_setup)
        dbb_view = QAction("DBB View...", self)
        dbb_view.triggered.connect(self.open_dbb_view)
        review_menu.addAction(dbb_view)
        review_menu.addSeparator()
        review_menu.addAction(
            "Adjust Defect Location...",
            lambda: self.open_review_results(initial_action="adjust_defect_location"),
        )
        review_menu.addAction(
            "Adjust Die Origin...",
            lambda: self.open_review_results(initial_action="adjust_die_origin"),
        )
        review_menu.addAction(
            "Optics Selector...",
            lambda: self.open_review_results(initial_action="optics_selector"),
        )
        review_menu.addAction(
            "Sensitivity Tuner...",
            lambda: self.open_review_results(initial_action="sensitivity_tuner"),
        )

        view_menu = menu.addMenu("View")
        reset_zoom = QAction("Reset Wafermap Zoom", self)
        reset_zoom.setShortcut("Ctrl+R")
        reset_zoom.triggered.connect(self.reset_wafermap_zoom)
        view_menu.addAction(reset_zoom)
        self.wafermap_image_menu = view_menu.addMenu("Wafermap Image")
        self.toggle_wafermap_image_action = self.wafermap_image_menu.addAction(
            "Toggle WaferMap Image"
        )
        self.toggle_wafermap_image_action.setCheckable(True)
        self.toggle_wafermap_image_action.setEnabled(False)
        self.toggle_wafermap_image_action.triggered.connect(
            self.toggle_wafermap_image_from_menu
        )
        self.acquire_wafermap_image_action = self.wafermap_image_menu.addAction(
            "Acquire", self.acquire_wafermap_image
        )
        view_menu.addAction("Images", self.open_last_alignment_swath_image)
        toolbars_menu = view_menu.addMenu("Toolbars")
        self.standard_toolbar_action = QAction("Standard Toolbar", self)
        self.standard_toolbar_action.setCheckable(True)
        self.standard_toolbar_action.setChecked(True)
        self.standard_toolbar_action.toggled.connect(
            lambda visible: self._set_toolbar_group_visible("standard", visible)
        )
        toolbars_menu.addAction(self.standard_toolbar_action)
        self.optics_toolbar_action = QAction("Optics Toolbar", self)
        self.optics_toolbar_action.setCheckable(True)
        self.optics_toolbar_action.setChecked(True)
        self.optics_toolbar_action.toggled.connect(
            lambda visible: self._set_toolbar_group_visible("optics", visible)
        )
        toolbars_menu.addAction(self.optics_toolbar_action)
        self.setup_toolbar_action = QAction("Setup Toolbar", self)
        self.setup_toolbar_action.setCheckable(True)
        self.setup_toolbar_action.setChecked(True)
        self.setup_toolbar_action.toggled.connect(self._set_setup_toolbar_user_visible)
        toolbars_menu.addAction(self.setup_toolbar_action)
        self.review_toolbar_action = QAction("Review Toolbar", self)
        self.review_toolbar_action.setCheckable(True)
        self.review_toolbar_action.setChecked(True)
        self.review_toolbar_action.toggled.connect(self._set_review_toolbar_visible)
        toolbars_menu.addAction(self.review_toolbar_action)
        self.review_image_toolbar_action = QAction("Review Image Toolbar", self)
        self.review_image_toolbar_action.setCheckable(True)
        self.review_image_toolbar_action.setChecked(True)
        self.review_image_toolbar_action.toggled.connect(self._set_review_image_toolbar_visible)
        toolbars_menu.addAction(self.review_image_toolbar_action)
        self.navigation_bar_action = QAction("Navigation Bar", self)
        self.navigation_bar_action.setCheckable(True)
        self.navigation_bar_action.setChecked(True)
        self.navigation_bar_action.toggled.connect(self._set_navigation_bar_visible)
        toolbars_menu.addAction(self.navigation_bar_action)
        self.status_bar_action = QAction("Status Bar", self)
        self.status_bar_action.setCheckable(True)
        self.status_bar_action.setChecked(True)
        self.status_bar_action.toggled.connect(self._set_status_bar_visible)
        view_menu.addAction(self.status_bar_action)
        self.image_display_action = QAction("Image Display", self)
        self.image_display_action.setEnabled(True)
        self.image_display_action.triggered.connect(self.open_image_display)
        view_menu.addAction(self.image_display_action)
        recipe_history = QAction("Recipe History", self)
        recipe_history.triggered.connect(self.show_recipe_history)
        view_menu.addAction(recipe_history)
        self.lot_summary_action = QAction("Lot Summary", self)
        self.lot_summary_action.setCheckable(True)
        self.lot_summary_action.setChecked(False)
        self.lot_summary_action.toggled.connect(self._toggle_lot_summary_view)
        view_menu.addAction(self.lot_summary_action)
        click_and_mark = QAction("Click and Mark Configuration...", self)
        click_and_mark.triggered.connect(self.open_click_and_mark_configuration)
        view_menu.addAction(click_and_mark)
        view_menu.addAction("Camera Image", self.open_image_display)
        self.edit_care_areas_action = view_menu.addAction(
            "Edit Care Areas Toolbar",
            lambda: self._navigate_to("test_care_areas"),
        )
        view_menu.aboutToShow.connect(self._refresh_care_area_action)
        view_logs = view_menu.addMenu("Logs")
        self._populate_log_menu(view_logs)
        view_menu.addSeparator()

        utilities_menu = menu.addMenu("Utilities")
        initialize = QAction("Initialize System...", self)
        initialize.triggered.connect(self.open_initialize_system)
        utilities_menu.addAction(initialize)
        maintenance = QAction("Preventive Maintenance...", self)
        maintenance.triggered.connect(self.open_preventive_maintenance)
        utilities_menu.addAction(maintenance)
        utility_logs = utilities_menu.addMenu("View Logs")
        self._populate_log_menu(utility_logs)
        show_options = QAction("Show Options", self)
        show_options.triggered.connect(self.open_software_options)
        utilities_menu.addAction(show_options)
        e84_signals = QAction("E84 Real-time Signal Display...", self)
        e84_signals.triggered.connect(self.open_e84_signal_display)
        utilities_menu.addAction(e84_signals)
        inspection_matching = QAction("Inspection Matching Utility...", self)
        inspection_matching.triggered.connect(self.open_inspection_matching)
        utilities_menu.addAction(inspection_matching)
        equipment_constants = QAction("Equipment Constants...", self)
        equipment_constants.triggered.connect(self.open_equipment_constants)
        utilities_menu.addAction(equipment_constants)
        utilities_menu.addSeparator()
        delete_inspections = QAction("Delete Inspections...", self)
        delete_inspections.triggered.connect(self.open_delete_inspections)
        utilities_menu.addAction(delete_inspections)
        erc_manager = QAction("ERC Manager...", self)
        erc_manager.triggered.connect(self.open_erc_manager)
        utilities_menu.addAction(erc_manager)
        send_lots = QAction("Send Lots...", self)
        send_lots.triggered.connect(self.open_send_lots)
        utilities_menu.addAction(send_lots)
        rename_lot = QAction("Rename Lot...", self)
        rename_lot.triggered.connect(self.open_rename_lot)
        utilities_menu.addAction(rename_lot)
        recipe_comparator = QAction("Recipe Comparator...", self)
        recipe_comparator.triggered.connect(self.open_recipe_comparator)
        utilities_menu.addAction(recipe_comparator)
        gds2ca_converter = QAction("GDS2CA Converter...", self)
        gds2ca_converter.triggered.connect(self.open_gds2ca_converter)
        utilities_menu.addAction(gds2ca_converter)

        tools_menu = menu.addMenu("Tools")
        sizing_tool = QAction("Sizing Setup Tool...", self)
        sizing_tool.triggered.connect(self.open_sizing_setup)
        tools_menu.addAction(sizing_tool)
        control_jobs = QAction("Control Job Management...", self)
        control_jobs.triggered.connect(self.open_control_job_management)
        tools_menu.addAction(control_jobs)
        substrate_tracking = QAction("Substrate Tracking...", self)
        substrate_tracking.setShortcut("Ctrl+J")
        substrate_tracking.triggered.connect(self.open_substrate_tracking)
        tools_menu.addAction(substrate_tracking)
        carrier_management = QAction("Carrier Management...", self)
        carrier_management.setShortcut("Ctrl+K")
        carrier_management.triggered.connect(self.open_carrier_management)
        tools_menu.addAction(carrier_management)
        rds_manager = QAction("Recipe Distribution System...", self)
        rds_manager.triggered.connect(self.open_rds_manager)
        tools_menu.addAction(rds_manager)
        manual_assist = QAction("Manual Assist for AutoDerivative...", self)
        manual_assist.triggered.connect(self.open_manual_assist)
        tools_menu.addAction(manual_assist)
        tools_menu.addAction("Laser Maintenance...", self.open_laser_maintenance)
        diagnostics = QAction("Diagnostics GUI...", self)
        diagnostics.setShortcut("Ctrl+G")
        diagnostics.triggered.connect(self.open_diagnostics_gui)
        tools_menu.addAction(diagnostics)
        smart_diagnostics = QAction("Smart Diagnostics GUI...", self)
        smart_diagnostics.setShortcut("Ctrl+T")
        smart_diagnostics.triggered.connect(self.open_smart_diagnostics_gui)
        tools_menu.addAction(smart_diagnostics)
        tools_menu.addAction("GDS2CA Converter...", self.open_gds2ca_converter)
        tools_menu.addAction("CAG Editor...", self.open_cag_editor)
        data_transfer = tools_menu.addMenu("Data Transfer")
        transfer_configuration = QAction("View Configuration", self)
        transfer_configuration.triggered.connect(self.open_transfer_configuration)
        data_transfer.addAction(transfer_configuration)
        transfer_queue = QAction("Show Queue", self)
        transfer_queue.triggered.connect(self.open_transfer_queue)
        data_transfer.addAction(transfer_queue)
        data_transfer.addSeparator()
        self.transfer_service_action = QAction("Shut Down", self)
        self.transfer_service_action.triggered.connect(self.toggle_transfer_service)
        data_transfer.addAction(self.transfer_service_action)
        secs_menu = tools_menu.addMenu("SECS")
        self.secs_enable_action = QAction("Enable Communication", self)
        self.secs_enable_action.triggered.connect(lambda: self.set_secs_communication(True))
        secs_menu.addAction(self.secs_enable_action)
        self.secs_disable_action = QAction("Disable Communication", self)
        self.secs_disable_action.triggered.connect(lambda: self.set_secs_communication(False))
        secs_menu.addAction(self.secs_disable_action)
        secs_menu.addSeparator()
        self.secs_offline_action = QAction("Offline Equipment", self)
        self.secs_offline_action.triggered.connect(lambda: self.set_secs_control_mode("Offline"))
        secs_menu.addAction(self.secs_offline_action)
        self.secs_remote_action = QAction("Online/Remote Mode", self)
        self.secs_remote_action.triggered.connect(lambda: self.set_secs_control_mode("Remote"))
        secs_menu.addAction(self.secs_remote_action)
        self.secs_local_action = QAction("Online/Local Mode", self)
        self.secs_local_action.triggered.connect(lambda: self.set_secs_control_mode("Local"))
        secs_menu.addAction(self.secs_local_action)
        secs_menu.addSeparator()
        self.secs_e10_action = QAction("Set E10 States...", self)
        self.secs_e10_action.setShortcut("Ctrl+Shift+F")
        self.secs_e10_action.triggered.connect(
            lambda: self.open_secs_operations(initial_tab=0, require_communication=False)
        )
        secs_menu.addAction(self.secs_e10_action)
        secs_menu.addAction("Set Equipment Constants...", self.open_equipment_constants)
        self.secs_host_message_action = QAction("Send Message To Host...", self)
        self.secs_host_message_action.triggered.connect(
            lambda: self.open_secs_operations(initial_tab=1)
        )
        secs_menu.addAction(self.secs_host_message_action)
        self.secs_sync_clock_action = QAction("Synchronize Clock", self)
        self.secs_sync_clock_action.triggered.connect(self.synchronize_host_clock)
        secs_menu.addAction(self.secs_sync_clock_action)
        secs_menu.addSeparator()
        self.secs_upload_action = QAction("ProcessProgram Upload", self)
        self.secs_upload_action.triggered.connect(
            lambda: self.open_secs_operations(initial_tab=2, program_direction="Upload to Host")
        )
        secs_menu.addAction(self.secs_upload_action)
        self.secs_download_action = QAction("ProcessProgram Download", self)
        self.secs_download_action.triggered.connect(
            lambda: self.open_secs_operations(initial_tab=2, program_direction="Download from Host")
        )
        secs_menu.addAction(self.secs_download_action)
        preferences = tools_menu.addMenu("Preferences")
        user_preferences = QAction("Change User Preferences...", self)
        user_preferences.triggered.connect(self.open_user_preferences)
        preferences.addAction(user_preferences)
        print_on_run = QAction("Print on Run", self)
        print_on_run.triggered.connect(self.open_print_on_run)
        preferences.addAction(print_on_run)
        display_colors = QAction("Change Default Colors", self)
        display_colors.triggered.connect(self.open_display_colors)
        preferences.addAction(display_colors)
        system_security = tools_menu.addMenu("System Security")
        user_admin = QAction("User Administration...", self)
        user_admin.triggered.connect(self.open_user_administration)
        system_security.addAction(user_admin)
        group_admin = QAction("Group Administration...", self)
        group_admin.triggered.connect(lambda: self.open_user_administration(group_tab=True))
        system_security.addAction(group_admin)
        system_security.addAction("Log Off", self.log_off_user)
        signal_tower = tools_menu.addMenu("Signal Tower")
        signal_tower.addAction("Configuration...", self.open_signal_tower_configuration)
        signal_tower.addAction("Control...", self.open_signal_tower_control)
        load_port_lights = QAction("Load Port Indicator Lights...", self)
        load_port_lights.triggered.connect(self.open_load_port_indicators)
        tools_menu.addAction(load_port_lights)
        self.e116_action = QAction("E116 EPT Enabled", self)
        self.e116_action.setCheckable(True)
        self.e116_action.triggered.connect(self.toggle_e116)
        tools_menu.addAction(self.e116_action)
        log_settings = QAction("Log Settings...", self)
        log_settings.triggered.connect(self.open_log_settings)
        tools_menu.addAction(log_settings)
        backup_restore = QAction("Backup / Archive / Restore...", self)
        backup_restore.triggered.connect(self.open_backup_archive_restore)
        tools_menu.addAction(backup_restore)
        disk_admin = QAction("Disk Admin...", self)
        disk_admin.triggered.connect(self.open_disk_admin)
        tools_menu.addAction(disk_admin)
        tools_configure = QAction("Tools Configure...", self)
        tools_configure.triggered.connect(self.open_tools_configuration)
        tools_menu.addAction(tools_configure)
        wafer_handling = QAction("Wafer Handling", self)
        wafer_handling.setShortcut("Ctrl+W")
        wafer_handling.triggered.connect(self.open_wafer_handling)
        tools_menu.addAction(wafer_handling)
        self.alarm_action = QAction("Alarm Alert", self)
        self.alarm_action.setEnabled(True)
        self.alarm_action.triggered.connect(self.open_alarm_center)
        tools_menu.addAction(self.alarm_action)
        help_menu = menu.addMenu("Help")
        self.user_manual_action = QAction("User Manual", self)
        self.user_manual_action.setShortcut("F1")
        self.user_manual_action.triggered.connect(self.open_user_manual)
        help_menu.addAction(self.user_manual_action)
        help_menu.addAction(
            "About Puma 9980 UI Simulator",
            lambda: QMessageBox.information(
                self,
                "About Puma 9980 UI Simulator",
                f"Puma 9980 training simulator  |  Target UI {UI_VERSION}\n"
                "Workflow reference: v9.8.306 user manual. "
                "Equipment motion, optics, inspection, and factory communication are simulated.",
            ),
        )
        for hidden_menu in (setup_menu, run_menu, review_menu, utilities_menu):
            hidden_menu.menuAction().setVisible(False)
        self._top_level_menus = (
            file_menu,
            edit_menu,
            optics_menu,
            view_menu,
            tools_menu,
            help_menu,
        )
        for top_menu, shortcut in (
            (file_menu, "Alt+F"),
            (edit_menu, "Alt+E"),
            (optics_menu, "Alt+O"),
            (view_menu, "Alt+V"),
            (tools_menu, "Alt+T"),
            (help_menu, "Alt+H"),
        ):
            top_menu.menuAction().setShortcut(shortcut)
        self._top_level_menu_actions = tuple(menu.actions())
        self._refresh_transfer_service_action()
        self._refresh_secs_communication_action()
        self._refresh_e116_action()

    def request_shutdown(self):
        choice = QMessageBox.question(
            self,
            "Shutdown Application",
            "Exit the Puma 9980 UI simulator? Equipment power-off remains an operator and hardware procedure.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if choice == QMessageBox.Yes:
            self.close()

    def _populate_log_menu(self, menu):
        entries = (
            ("Run Log", "run", "Select Lot"),
            ("Daily Logs", "daily", None),
            ("Recipe History", "recipe", None),
            ("Flight Logs", "flight", None),
        )
        for label, kind, picker in entries:
            action = QAction(label, self)
            action.triggered.connect(
                lambda _checked=False, value=kind, title=picker: self.open_system_log(value, title)
            )
            menu.addAction(action)

    def _blank_icon(self) -> tuple[QPixmap, QPainter]:
        pixmap = QPixmap(24, 24)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        return pixmap, painter

    def _pixel_icon(self) -> tuple[QPixmap, QPainter]:
        pixmap = QPixmap(24, 24)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setPen(Qt.NoPen)
        return pixmap, painter

    def _wafer_handling_icon(self) -> QIcon:
        pixmap, painter = self._pixel_icon()
        painter.setBrush(QColor("#c0c0c0"))
        painter.drawRect(1, 1, 22, 22)
        painter.setBrush(QColor("#ffffff"))
        painter.drawRect(1, 1, 21, 1)
        painter.drawRect(1, 2, 1, 20)
        painter.setBrush(QColor("#808080"))
        painter.drawRect(21, 2, 1, 20)
        painter.drawRect(2, 21, 19, 1)
        painter.setBrush(QColor("#202020"))
        painter.drawRect(22, 2, 1, 21)
        painter.drawRect(2, 22, 21, 1)
        painter.setBrush(QColor("#111111"))
        painter.drawRect(6, 4, 12, 15)
        painter.setBrush(QColor("#008000"))
        painter.drawRect(7, 5, 10, 3)
        painter.setBrush(QColor("#111111"))
        painter.drawRect(10, 6, 4, 2)
        bands = (
            (8, "#8a8a8a"),
            (9, "#6a6a6a"),
            (10, "#007000"),
            (11, "#008000"),
            (12, "#7a7a7a"),
            (13, "#5e5e5e"),
            (14, "#006000"),
            (15, "#008000"),
            (16, "#707070"),
            (17, "#909090"),
        )
        for y, color in bands:
            painter.setBrush(QColor(color))
            painter.drawRect(7, y, 10, 1)
        painter.end()
        return self._color_icon(pixmap)

    def _job_queue_icon(self) -> QIcon:
        pixmap, painter = self._pixel_icon()
        painter.setBrush(QColor("#000000"))
        painter.drawRect(1, 1, 22, 22)
        painter.setBrush(QColor("#f3f0e4"))
        painter.drawRect(2, 2, 19, 19)
        painter.setBrush(QColor("#6a675c"))
        painter.drawRect(4, 4, 17, 17)
        painter.setBrush(QColor("#f7f4ea"))
        painter.drawRect(4, 4, 15, 15)
        painter.setBrush(QColor("#ffff00"))
        painter.drawRect(6, 6, 12, 12)
        painter.setBrush(QColor("#1c1a00"))
        painter.drawRect(6, 6, 12, 2)
        painter.setBrush(QColor("#e2c400"))
        painter.drawRect(7, 6, 9, 1)
        painter.setBrush(QColor("#00d400"))
        painter.drawEllipse(7, 9, 10, 4)
        painter.setPen(QPen(QColor("#8a7830"), 1))
        painter.setBrush(QColor("#fff4b0"))
        painter.drawEllipse(7, 13, 10, 3)
        painter.setBrush(QColor("#fff8c8"))
        painter.drawEllipse(8, 16, 8, 3)
        painter.end()
        return self._color_icon(pixmap)

    def _paint_light_hand(self, painter: QPainter):
        painter.setPen(QPen(QColor("#444444"), 1))
        painter.setBrush(QColor("#ececec"))
        painter.drawRoundedRect(6, 11, 11, 8, 2, 2)
        painter.drawRoundedRect(13, 4, 4, 11, 1, 1)
        painter.drawRoundedRect(8, 8, 3, 6, 1, 1)

    def _toolbar_icon(self, kind: str) -> QIcon:
        # Setup names buttons by their action. The icon shows the current state.
        if kind == "disengage_optics":
            return review_icon("optics_engaged", 24)
        if kind == "engage_optics":
            return review_icon("optics_disengaged", 24)
        if kind == "apply_optics":
            return review_icon("optics_apply", 24)
        if kind == "wafer_handling":
            return self._wafer_handling_icon()
        if kind == "job_queue":
            return self._job_queue_icon()
        if kind == "alarm":
            return self._alarm_alert_icon(False)
        pixmap, painter = self._blank_icon()
        if kind == "print":
            painter.setPen(QPen(QColor("#555555"), 1))
            painter.setBrush(QColor("#f7f7f7"))
            painter.drawRect(8, 2, 8, 5)
            painter.setBrush(QColor("#c4c4c4"))
            painter.drawRoundedRect(4, 6, 16, 10, 1, 1)
            painter.setBrush(QColor("#f7f7f7"))
            painter.drawRect(8, 13, 8, 7)
            painter.drawLine(6, 10, 18, 10)
        elif kind == "manual":
            painter.setPen(QPen(QColor("#6a6a6a"), 1))
            painter.setBrush(QColor("#d4d4d4"))
            painter.drawRect(2, 2, 20, 20)
            painter.setPen(QPen(QColor("#ffffff"), 1))
            painter.drawLine(3, 3, 20, 3)
            painter.drawLine(3, 4, 3, 20)
            painter.setPen(QPen(QColor("#5a5a5a"), 1))
            painter.drawLine(4, 21, 21, 21)
            painter.drawLine(21, 4, 21, 21)
            mark = QPainterPath()
            mark.moveTo(8, 10)
            mark.cubicTo(8, 4, 17, 4, 16.5, 9)
            mark.cubicTo(16, 13, 12.5, 12.5, 12, 16)
            painter.setPen(QPen(QColor("#111111"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(mark)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#111111"))
            painter.drawEllipse(10, 18, 3, 3)
        elif kind == "pixel_size":
            painter.setPen(QPen(QColor("#222222"), 1.2))
            painter.setBrush(QColor("#3a5ad6"))
            painter.drawEllipse(3, 3, 12, 12)
            painter.setBrush(QColor("#dce6ff"))
            painter.drawEllipse(6, 6, 5, 5)
            painter.setPen(QPen(QColor("#222222"), 2))
            painter.drawLine(13, 13, 20, 20)
        elif kind == "imaging_mode":
            for index, color in enumerate(("#1aa0e8", "#f08a12", "#222222")):
                painter.setPen(QPen(QColor("#222222"), 1))
                painter.setBrush(QColor(color))
                painter.drawRect(5 + index * 5, 4, 4, 16)
        elif kind == "aperture":
            painter.setPen(QPen(QColor("#444444"), 1))
            painter.setBrush(QColor("#b0b0b0"))
            painter.drawEllipse(3, 3, 18, 18)
            painter.setBrush(QColor("#4a4a4a"))
            for turn in range(6):
                blade = QPainterPath()
                blade.moveTo(12, 12)
                blade.arcTo(3, 3, 18, 18, turn * 60, 28)
                blade.closeSubpath()
                painter.drawPath(blade)
            painter.setBrush(QColor("#111111"))
            painter.drawEllipse(9, 9, 6, 6)
        elif kind == "illumination":
            painter.setPen(QPen(QColor("#333333"), 1.1))
            painter.setBrush(QColor("#fff6c8"))
            painter.drawEllipse(7, 2, 10, 13)
            painter.setBrush(QColor("#d0d0d0"))
            painter.drawRect(9, 14, 6, 3)
            painter.drawRect(10, 17, 4, 3)
        elif kind == "manual_light":
            self._paint_light_hand(painter)
        elif kind == "auto_light":
            self._paint_light_hand(painter)
            painter.setPen(QPen(QColor("#e10600"), 2))
            painter.drawLine(4, 4, 20, 20)
            painter.drawLine(20, 4, 4, 20)
        elif kind == "focus_offset":
            painter.setPen(QPen(QColor("#222222"), 1.2))
            painter.drawLine(12, 2, 12, 22)
            painter.drawLine(2, 12, 22, 12)
            painter.setBrush(QColor("#1fa83a"))
            painter.setPen(QPen(QColor("#145214"), 1))
            painter.drawEllipse(7, 7, 10, 10)
        elif kind == "advanced_optics":
            painter.setPen(QPen(QColor("#666666"), 1))
            painter.setBrush(QColor("#d0d0d0"))
            painter.drawRect(5, 6, 14, 12)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#222222"))
            for x in (8, 11, 14):
                painter.drawEllipse(x, 11, 2, 2)
        elif kind == "ruler":
            painter.setPen(QPen(QColor("#333333"), 1))
            painter.setBrush(QColor("#d8d8d8"))
            painter.drawRect(2, 8, 20, 8)
            for x in range(4, 21, 3):
                painter.drawLine(x, 8, x, 12 if x % 6 else 14)
        elif kind == "run_wafer":
            painter.setPen(QPen(QColor("#333333"), 1))
            painter.setBrush(QColor("#f0d040"))
            painter.drawRect(10, 2, 4, 5)
            flask = QPainterPath()
            flask.moveTo(8, 7)
            flask.lineTo(16, 7)
            flask.lineTo(20, 21)
            flask.lineTo(4, 21)
            flask.closeSubpath()
            painter.setBrush(QColor("#2fbe3a"))
            painter.drawPath(flask)
        elif kind == "review_wafer":
            painter.setPen(QPen(QColor("#146622"), 1.2))
            painter.setBrush(QColor("#3ad04a"))
            painter.drawEllipse(2, 2, 14, 14)
            painter.setPen(QPen(QColor("#1a3ea8"), 1))
            painter.setBrush(QColor("#3a62e0"))
            painter.drawEllipse(5, 5, 7, 7)
            painter.setPen(QPen(QColor("#333333"), 2))
            painter.drawLine(14, 14, 21, 21)
        elif kind == "wafermap_image":
            painter.setPen(QPen(QColor("#146622"), 1))
            painter.setBrush(QColor("#2fbe3a"))
            painter.drawEllipse(3, 3, 18, 18)
            painter.setPen(QPen(QColor("#1a4ad0"), 2))
            painter.drawLine(12, 10, 12, 17)
            painter.setBrush(QColor("#1a4ad0"))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(11, 6, 3, 3)
        elif kind == "wafermap_zoom":
            painter.setPen(QPen(QColor("#146622"), 1))
            painter.setBrush(QColor("#2fbe3a"))
            painter.drawEllipse(2, 2, 20, 20)
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(7, 12, 11, 16)
            painter.drawLine(11, 16, 17, 8)
        elif kind == "rotate_wafer":
            painter.setPen(QPen(QColor("#146622"), 1))
            painter.setBrush(QColor("#2fbe3a"))
            painter.drawEllipse(2, 2, 20, 20)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#ffffff"), 1.8))
            painter.drawArc(6, 6, 12, 12, 45 * 16, 270 * 16)
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(Qt.NoPen)
            painter.drawPolygon([self._point(16, 6), self._point(20, 8), self._point(15, 11)])
        painter.end()
        return self._color_icon(pixmap)

    def _color_icon(self, pixmap: QPixmap) -> QIcon:
        icon = QIcon()
        try:
            normal, disabled, off = QIcon.Mode.Normal, QIcon.Mode.Disabled, QIcon.State.Off
        except AttributeError:
            normal, disabled, off = QIcon.Normal, QIcon.Disabled, QIcon.Off
        icon.addPixmap(pixmap, normal, off)
        icon.addPixmap(pixmap, disabled, off)
        return icon

    def _alarm_alert_icon(self, active: bool) -> QIcon:
        pixmap, painter = self._blank_icon()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 45))
        painter.drawPolygon([self._point(13, 5), self._point(23, 22), self._point(4, 22)])
        painter.setPen(QPen(QColor("#222222"), 1.2))
        painter.setBrush(QColor("#ffe14a") if active else QColor("#9a9a9a"))
        painter.drawPolygon([self._point(12, 2), self._point(22, 21), self._point(2, 21)])
        painter.setPen(QPen(QColor("#111111"), 2))
        painter.drawLine(12, 8, 12, 14)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#111111"))
        painter.drawEllipse(11, 16, 3, 3)
        painter.end()
        return self._color_icon(pixmap)

    @staticmethod
    def _point(x: int, y: int):
        try:
            from PySide6.QtCore import QPoint
        except ImportError:
            from PyQt5.QtCore import QPoint
        return QPoint(x, y)

    def _add_tool_button(self, toolbar: QToolBar, kind: str, tooltip: str, callback=None) -> QPushButton:
        button = QPushButton("")
        button.setIcon(self._toolbar_icon(kind))
        button.setIconSize(QSize(24, 24))
        button.setToolTip(tooltip)
        button.setFixedSize(32, 30)
        button.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid transparent;"
            " border-radius: 2px; padding: 1px; }"
            "QPushButton:hover { background: #f2efe7; border-color: #8f8b82; }"
            "QPushButton:pressed, QPushButton:checked { background: #dbe6f9;"
            " border-color: #2f5fb3; }"
            "QPushButton:disabled { background: transparent; border-color: transparent; }"
        )
        if callback is None:
            button.clicked.connect(lambda checked=False, text=tooltip: self._toolbar_status(text))
        else:
            button.clicked.connect(lambda checked=False, cb=callback: cb())
        button.toolbar_action = toolbar.addWidget(button)
        return button

    def _toolbar_status(self, text: str):
        self.statusBar().showMessage(text)

    def _current_toolbar_optics(self):
        values = self.toolbar_optics.values(self.automatic_light)
        # Retain the original Setup field names for existing callers.
        values["automatic_light"] = values["light_automatic"]
        values["illumination_level"] = values["light_level"]
        return values

    def _sync_camera_optics(self):
        settings = self.optics_applied_settings
        ruler = self.ruler_visible
        defect = None
        for review in self.findChildren(ReviewWorkspace):
            if review.isVisible() and hasattr(review, "image_widgets") and review._machine_is_free():
                settings = review.review_optics_state
                ruler = review.sizing_ruler_button.isChecked()
                defect = review.image_widgets[0].defect
                break
        for camera in self.findChildren(ImageDisplayWindow):
            camera.set_toolbar_optics(settings, ruler, defect)

    def _load_toolbar_optics(self, values):
        self.toolbar_optics.load(values)
        self.aperture_button.setEnabled(self.imaging_mode_combo.currentText() != "DarkField")
        self.automatic_light = bool(values.get("light_automatic", True))
        self._sync_optics_button_visibility()

    def _apply_review_preset(self, name):
        values = self.review_optics_files.get(name)
        if values is None:
            self._toolbar_status(f"{name}.xml is unavailable. Current optics retained.")
            return
        self._load_toolbar_optics(values)
        self._commit_toolbar_optics()

    def set_test_optics_pixel(self, pixel):
        # Inspection SL identifiers have no calibrated mapping to camera magnifications.
        self.inspection_pixel_size = pixel
        for camera in self.findChildren(ImageDisplayWindow):
            camera.set_inspection_pixel(pixel)

    def _reset_toolbar_optics(self, recipe):
        self.inspection_pixel_size = None
        self._set_optics_engaged(True)
        self.ruler_button.setChecked(False)
        self.ruler_visible = False
        values = recipe.get("review_optics") or {}
        # Older recipes stored the separate SL channel dialog here.
        if values.get("pixel_size") not in PIXEL_SIZES:
            values = self.review_optics_files.get("DefaultReview", self._default_toolbar_optics)
        self._load_toolbar_optics(values)
        self._commit_toolbar_optics()

    def _change_imaging_mode(self, mode):
        self.toolbar_optics.change_mode(mode)
        self.aperture_button.setEnabled(mode != "DarkField")
        self._optics_control_changed()

    def _commit_toolbar_optics(self):
        self.optics_applied_settings = self._current_toolbar_optics()
        self._sync_camera_optics()

    def _show_toolbar_button(self, button, visible: bool):
        button.setVisible(visible)
        action = getattr(button, "toolbar_action", None)
        if action is not None:
            action.setVisible(visible)

    def _sync_optics_button_visibility(self):
        engaged = bool(getattr(self, "optics_engaged", True))
        automatic = bool(getattr(self, "automatic_light", True))
        self._show_toolbar_button(self.disengage_optics_button, engaged)
        self._show_toolbar_button(self.engage_optics_button, not engaged)
        self._show_toolbar_button(self.manual_light_button, not automatic)
        self._show_toolbar_button(self.auto_light_button, automatic)

    def _set_optics_engaged(self, engaged: bool):
        if engaged and not self.optics_engaged:
            self._load_toolbar_optics(self.optics_applied_settings)
        self.optics_engaged = engaged
        self._sync_optics_button_visibility()
        self.apply_optics_button.setEnabled(not engaged)
        self._toolbar_status(
            "Optics engaged; toolbar changes apply immediately"
            if engaged
            else "Optics disengaged; click Apply Optics Settings to commit changes"
        )

    def _optics_control_changed(self, *args):
        if self.optics_engaged:
            self._commit_toolbar_optics()
            self._toolbar_status("Optics setting applied")
        else:
            self._toolbar_status("Optics setting pending; click Apply Optics Settings")

    def _apply_toolbar_optics(self):
        if self.optics_engaged:
            return
        self._commit_toolbar_optics()
        self._toolbar_status("Disengaged optics settings applied")

    def _set_automatic_light(self, automatic: bool):
        self.automatic_light = automatic
        self._sync_optics_button_visibility()
        self.illumination_spin.setEnabled(not automatic)
        if hasattr(self, "optics_applied_settings"):
            self._optics_control_changed()

    def _toggle_ruler(self):
        self.ruler_visible = self.ruler_button.isChecked()
        self._sync_camera_optics()
        self._toolbar_status(f"Ruler {'ON' if self.ruler_visible else 'OFF'}")

    def _toggle_wafermap_image(self):
        self.toggle_wafermap_image_from_menu(self.wafermap_image_button.isChecked())

    def _active_care_editor(self):
        stack = getattr(self, "workspace_stack", None)
        page = stack.currentWidget() if stack is not None else None
        return page.care_area_page if isinstance(page, TestsSetupDialog) else None

    def _tests_page_changed(self, page):
        if page.care_area_page is not None:
            editor = page.care_area_page
            editor.view_menu_bar.hide()
            editor.macro_view_action.changed.connect(self._sync_wafermap_image_controls)
            editor.acquire_macro_action.changed.connect(self._sync_wafermap_image_controls)
        self._sync_wafermap_image_controls()
        if self._active_route_key == "tests":
            self._update_navigation_strip("tests")

    def _set_navigation_bar_visible(self, visible: bool):
        if hasattr(self, "navigation_strip_widget"):
            self.navigation_strip_widget.setVisible(bool(visible))

    def _set_setup_toolbar_visible(self, visible: bool):
        visible = bool(visible) and self.setup_toolbar_user_visible
        if hasattr(self, "setup_toolbar_separator"):
            self.setup_toolbar_separator.setVisible(bool(visible))
        for action in getattr(self, "setup_toolbar_actions", []):
            action.setVisible(bool(visible))
        for widget in getattr(self, "setup_toolbar_widgets", []):
            widget.setVisible(bool(visible))
        self._sync_wafermap_image_controls()

    def _set_setup_toolbar_user_visible(self, visible: bool):
        self.setup_toolbar_user_visible = bool(visible)
        self._set_setup_toolbar_visible(self._active_route_key != "home")

    def _set_toolbar_group_visible(self, group: str, visible: bool):
        for action in getattr(self, f"{group}_toolbar_actions", []):
            action.setVisible(bool(visible))
        for widget in getattr(self, f"{group}_toolbar_widgets", []):
            widget.setVisible(bool(visible))
        if group == "optics" and visible and hasattr(self, "disengage_optics_button"):
            self._sync_optics_button_visibility()

    def _set_status_bar_visible(self, visible: bool):
        if self.statusBar() is not None:
            self.statusBar().setVisible(bool(visible))

    def _set_review_toolbar_visible(self, visible: bool):
        self.review_toolbar_visible = bool(visible)
        for workspace in self.findChildren(ReviewWorkspace):
            workspace.set_review_toolbar_visible(visible)

    def _set_review_image_toolbar_visible(self, visible: bool):
        self.review_image_toolbar_visible = bool(visible)
        for workspace in self.findChildren(ReviewWorkspace):
            workspace.set_review_image_toolbar_visible(visible)

    def reset_wafermap_zoom(self):
        editor = self._active_care_editor()
        if editor:
            editor._fit_die_view()
        if hasattr(self, "wafermap_zoom_combo"):
            self.wafermap_zoom_combo.setCurrentText("100")
        self.statusBar().showMessage("Wafermap zoom reset to 100%", 4000)

    def _apply_wafermap_zoom(self, text: str):
        try:
            percent = float(text)
        except (TypeError, ValueError):
            return
        if percent <= 0:
            return
        editor = self._active_care_editor()
        if editor:
            editor.set_zoom_percent(round(percent))
            return
        page = getattr(self, "workspace_pages", {}).get("wafer_map")
        if page is not None and hasattr(page, "set_map_zoom"):
            page.set_map_zoom(100.0 / percent)

    def acquire_wafermap_image(self):
        editor = self._active_care_editor()
        if editor:
            editor.acquire_macro_action.trigger()
            return
        self.wafermap_image_acquired = True
        self.wafermap_image_visible = True
        self._sync_wafermap_image_controls()
        self.statusBar().showMessage("Wafermap MacroView image acquired and displayed", 4000)

    def toggle_wafermap_image_from_menu(self, checked=None):
        editor = self._active_care_editor()
        if editor:
            action = editor.macro_view_action
            if action.isEnabled():
                action.setChecked(checked if isinstance(checked, bool) else not action.isChecked())
            return
        if not self.wafermap_image_acquired:
            self.wafermap_image_visible = False
            self._sync_wafermap_image_controls()
            self.statusBar().showMessage(
                "Acquire a wafermap image before displaying it",
                4000,
            )
            return
        self.wafermap_image_visible = (
            bool(checked)
            if isinstance(checked, bool)
            else not self.wafermap_image_visible
        )
        self._sync_wafermap_image_controls()
        self.statusBar().showMessage(
            f"Wafermap image {'ON' if self.wafermap_image_visible else 'OFF'}",
            4000,
        )

    def _sync_wafermap_image_controls(self):
        editor = self._active_care_editor()
        available = editor.macro_view_action.isEnabled() if editor else self.wafermap_image_acquired
        visible = editor.macro_view_action.isChecked() if editor else self.wafermap_image_visible
        if hasattr(self, "acquire_wafermap_image_action"):
            self.acquire_wafermap_image_action.setEnabled(not editor or editor.acquire_macro_action.isEnabled())
        if hasattr(self, "wafermap_image_button"):
            self.wafermap_image_button.blockSignals(True)
            self.wafermap_image_button.setEnabled(available)
            self.wafermap_image_button.setChecked(visible)
            self.wafermap_image_button.blockSignals(False)
        if hasattr(self, "toggle_wafermap_image_action"):
            self.toggle_wafermap_image_action.blockSignals(True)
            self.toggle_wafermap_image_action.setEnabled(available)
            self.toggle_wafermap_image_action.setChecked(visible)
            self.toggle_wafermap_image_action.blockSignals(False)

    def _change_toolbar_magnification(self, direction: int):
        if self.pixel_size_combo.isEnabled():
            index = self.pixel_size_combo.currentIndex() + direction
            self.pixel_size_combo.setCurrentIndex(max(0, min(self.pixel_size_combo.count() - 1, index)))

    def _install_global_optics_shortcuts(self):
        shortcuts = (
            ("F3", lambda: self._change_toolbar_magnification(1)),
            ("F4", lambda: self._change_toolbar_magnification(-1)),
            ("F5", lambda: self.illumination_spin.isEnabled() and self.illumination_spin.stepUp()),
            ("F6", lambda: self.illumination_spin.isEnabled() and self.illumination_spin.stepDown()),
            ("F7", lambda: self.focus_offset_spin.stepUp()),
            ("F8", lambda: self.focus_offset_spin.stepDown()),
        )
        self.global_optics_shortcuts = []
        for shortcut, callback in shortcuts:
            action = QAction(self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            self.addAction(action)
            self.global_optics_shortcuts.append(action)

    def print_current_view(self):
        log = getattr(self, "_displayed_run_log", None)
        if log is not None and log.isVisible():
            log._print()
            return
        printer = QPrinter(QPrinter.HighResolution)
        dialog = QPrintDialog(printer, self)
        if dialog.exec() != QDialog.Accepted:
            return
        snapshot = self.grab()
        painter = QPainter(printer)
        target = painter.viewport()
        scaled = snapshot.scaled(target.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        painter.drawPixmap(target.x(), target.y(), scaled)
        painter.end()
        self._toolbar_status("Current view sent to printer")

    def open_user_manual(self):
        manual_path = Path(__file__).resolve().parents[1] / "docs" / "OPERATOR_GUIDE.md"
        if not manual_path.exists():
            QMessageBox.warning(self, "User Manual", f"Operator guide not found:\n{manual_path}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(manual_path))):
            QMessageBox.warning(self, "User Manual", "Unable to open the operator guide.")

    def _show_home_view(self):
        self._activate_workspace_page("home")
        self.statusBar().showMessage("Main menu")

    def _show_setup_view(self):
        self._activate_workspace_page("setup")
        selected_test = f"Test {getattr(self, 'selected_test_index', 0) + 1}"
        for name, section in self.recipe_overview_sections.items():
            section.set_expanded(name in {"Recipe Properties", "Wafer Layout", selected_test})
        self.overview_scroll.verticalScrollBar().setValue(0)
        self.overview_scroll.horizontalScrollBar().setValue(0)
        self.statusBar().showMessage("Main recipe overview")

    def _navigation_routes(self):
        return {
            "home": ("Home", None, self._show_home_view),
            "setup": ("Setup", "home", self._show_setup_view),
            "select_inspection": ("Select Inspection", "setup", self.open_inspection_recipe),
            "inspection_properties": (
                "Inspection Properties", "setup", self.open_inspection_properties,
            ),
            "wafer": ("Wafer", "setup", self._show_wafer_level),
            "wafer_properties": ("Wafer Properties", "wafer", self.open_wafer_properties),
            "alignment": ("Alignment", "wafer", self.open_alignment_menu),
            "registration_sites": (
                "Registration Sites", "wafer", self.open_registration_site_library,
            ),
            "wafer_map": ("Wafer Map", "wafer", self.open_wafer_map),
            "select_defect_data": (
                "Select Defect Data", "wafer", self.open_select_defect_data,
            ),
            "tests": ("Tests", "setup", self.open_tests_setup),
            "test_fourier_filter": (
                "Fourier Filter Training", "tests",
                lambda: self.open_tests_setup(initial_module="fourier_filter"),
            ),
            "test_light_level": (
                "Light Training", "tests",
                lambda: self.open_tests_setup(initial_module="light_level"),
            ),
            "test_sensitivity": (
                "Sensitivity Setup", "tests",
                lambda: self.open_tests_setup(initial_module="sensitivity"),
            ),
            "test_defect_filters": (
                "Defect Filters", "tests",
                lambda: self.open_tests_setup(initial_module="defect_filters"),
            ),
            "test_care_areas": (
                "Care Areas", "tests",
                lambda: self.open_tests_setup(initial_module="care_areas"),
            ),
            "test_sample_plan": (
                "Sample Plan", "tests",
                lambda: self.open_tests_setup(initial_module="sample_plan"),
            ),
            "lot_plan": ("Lot Plan", "setup", self.open_lot_plan),
            "wafer_post_processing": (
                "Wafer Post Processing", "setup", self.open_wafer_post_processing,
            ),
            "setup_run": ("Setup Run", "setup", self._show_setup_run_page),
            "recipe_generation": (
                "Recipe Generation", "setup", self.open_xp_recipe_generation,
            ),
        }

    def _navigate_to(self, route_key: str, *, record: bool = True):
        if route_key in ("test_sample_plan", "test_fourier_filter", "test_care_areas", "test_light_level",
                         "test_sensitivity"):
            return self.open_tests_setup(initial_module=route_key.removeprefix("test_"))
        if route_key == "select_inspection":
            return self.open_inspection_recipe()
        if route_key == "home" and self._active_route_key != "home":
            answer = QMessageBox.question(
                self,
                "End Setup",
                "Exit the current Set Up session and return to the Main Menu?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return False
        if getattr(self, "_wafer_drawer_open", False):
            self._set_wafer_drawer_expanded(False)
        routes = self._navigation_routes()
        if route_key not in routes:
            return
        previous_route = self._active_route_key
        history_appended = False
        if record:
            self._navigation_history = self._navigation_history[: self._navigation_index + 1]
            if self._navigation_history[-1] != route_key:
                self._navigation_history.append(route_key)
                self._navigation_index = len(self._navigation_history) - 1
                history_appended = True
        self._update_navigation_strip(route_key)
        if route_key in {"home", "setup"}:
            routes[route_key][2]()
            return self.workspace_pages[route_key]
        if (route_key == "tests" and "tests" in self.workspace_pages
                and self._effective_wafer_map_state().get("die_corner_adjustment_required")
                and WaferMapSetupDialog.ask_adjustment(self)):
            return self._open_required_corner()
        if self._activate_workspace_page(route_key):
            return self.workspace_pages[route_key]
        result = routes[route_key][2]()
        if result is False:
            if history_appended:
                self._navigation_history.pop()
                self._navigation_index = len(self._navigation_history) - 1
            self._activate_workspace_page(previous_route)
            self._update_navigation_strip(previous_route)
        return result

    def _activate_workspace_page(self, route_key: str) -> bool:
        if not hasattr(self, "workspace_pages"):
            return False
        page = self.workspace_pages.get(route_key)
        if page is None:
            return False
        if isinstance(page, TestsSetupDialog):
            page._refresh_external_wafer_context()
        self.workspace_stack.setCurrentWidget(page)
        page.show()
        self._active_route_key = route_key
        if hasattr(self, "left_navigation"):
            self.left_navigation.setVisible(route_key not in {"home", "run_commands"} and not self._active_care_editor())
        self._set_setup_toolbar_visible(route_key not in {"home", "run_commands"})
        self._update_wafer_drawer_selection(route_key)
        if route_key == "setup_run":
            self._refresh_setup_run_page()
            self._show_setup_run_overlays()
        else:
            self._hide_setup_run_overlays()
            if route_key == "run_commands":
                self._refresh_run_command_page()
        return True

    def _show_workspace_dialog(
        self,
        route_key: str,
        dialog: QDialog,
        *,
        on_accept=None,
        on_reject=None,
        return_route: str | None = None,
    ):
        existing = self.workspace_pages.get(route_key)
        if existing is not None and existing is not dialog:
            self.workspace_stack.removeWidget(existing)
            existing.deleteLater()

        dialog.setParent(self.workspace_stack)
        dialog.setWindowFlags(Qt.Widget)
        dialog.setMinimumSize(0, 0)
        dialog.setMaximumSize(16777215, 16777215)
        dialog.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.workspace_pages[route_key] = dialog
        self.workspace_stack.addWidget(dialog)
        self.workspace_stack.setCurrentWidget(dialog)
        self._active_route_key = route_key

        completed = {"value": False}

        def finish_page(result):
            if completed["value"] or self.workspace_pages.get(route_key) is not dialog:
                return
            completed["value"] = True
            accepted = result == QDialog.Accepted
            callback = on_accept if accepted else on_reject
            next_route = callback(dialog) if callback else None
            if self.workspace_pages.get(route_key) is dialog:
                self.workspace_pages.pop(route_key, None)
            self.workspace_stack.removeWidget(dialog)
            dialog.setParent(None)
            dialog.deleteLater()
            target = next_route or return_route
            if target is None:
                target = self._navigation_routes().get(route_key, (None, "setup", None))[1]
            self._navigate_to(target or "setup")

        dialog.finished.connect(finish_page)
        dialog.show()
        dialog.setFocus()
        return dialog

    def _navigate_history(self, offset: int):
        if offset < 0 and self._close_active_test_editor():
            return
        target = self._navigation_index + offset
        if target < 0 or target >= len(self._navigation_history):
            return
        previous = self._navigation_index
        self._navigation_index = target
        result = self._navigate_to(self._navigation_history[target], record=False)
        if result is False:
            self._navigation_index = previous
            self._update_navigation_strip(self._navigation_history[previous])

    def _sync_test_edit_actions(self, route_key=None):
        page = getattr(self, "workspace_pages", {}).get("tests")
        active = (
            (route_key or self._active_route_key) == "tests"
            and isinstance(page, TestsSetupDialog)
            and page.pages.currentWidget() is page.summary_page
        )
        defined = active and page.tests[page.current_test]["mode"] != "No Test"
        self.copy_test_action.setEnabled(defined)
        self.paste_test_action.setEnabled(active and page.can_paste_test())
        self.copy_sample_plan_action.setEnabled(defined)
        self.paste_sample_plan_action.setEnabled(defined and page.sample_plan_clipboard is not None)

    def _update_navigation_strip(self, route_key: str | None = None):
        if not hasattr(self, "back_button"):
            return
        route_key = route_key or self._navigation_history[self._navigation_index]
        if hasattr(self, "copy_test_action"):
            page = self.workspace_pages.get("tests") if hasattr(self, "workspace_pages") else None
            if route_key == "tests" and getattr(page, "sample_plan_page", None) is not None:
                route_key = "test_sample_plan"
            elif route_key == "tests" and getattr(page, "fourier_page", None) is not None:
                route_key = "test_fourier_filter"
            elif route_key == "tests" and getattr(page, "care_area_page", None) is not None:
                route_key = "test_care_areas"
            elif route_key == "tests" and getattr(page, "light_training_page", None) is not None:
                route_key = "test_light_level"
            elif route_key == "tests" and getattr(page, "sensitivity_menu_active", False):
                route_key = "test_sensitivity"
            if hasattr(self, "left_navigation"):
                self.left_navigation.setVisible(route_key not in {
                    "home", "run_commands", "test_care_areas", "test_light_level", "test_sensitivity",
                })
            self._sync_test_edit_actions(route_key)
        self.home_button.setChecked(route_key == "home")
        self._rebuild_breadcrumb(route_key)
        self.back_button.setEnabled(self._navigation_index > 0)
        self.forward_button.setEnabled(
            self._navigation_index < len(self._navigation_history) - 1
        )
        self.back_button.setIcon(self._nav_arrow_icon("left", self.back_button.isEnabled()))
        self.forward_button.setIcon(self._nav_arrow_icon("right", self.forward_button.isEnabled()))
        self.back_button.setToolTip(
            "Navigate back in history of the visited views."
            if self.back_button.isEnabled()
            else "No previous view"
        )
        self.forward_button.setToolTip(
            "Previous: navigate forward in history of the visited views."
            if self.forward_button.isEnabled()
            else "No next view in navigation history"
        )
        self._sync_left_nav_selection(route_key)

    def _left_nav_key_for_route(self, route_key: str) -> str | None:
        if route_key in {"wafer", "wafer_properties", "alignment", "registration_sites", "wafer_map", "select_defect_data"}:
            return "wafer"
        if route_key == "tests" or route_key.startswith("test_"):
            return "tests"
        if route_key in {"lot_plan", "wafer_post_processing", "setup_run", "recipe_generation", "select_inspection"}:
            return route_key
        return None

    def _sync_left_nav_selection(self, route_key: str | None = None):
        if not hasattr(self, "left_nav_buttons"):
            return
        route_key = route_key or self._active_route_key
        selected = self._left_nav_key_for_route(route_key)
        if getattr(self, "_wafer_drawer_open", False):
            selected = "wafer"
        for key, button in self.left_nav_buttons.items():
            button.setChecked(key == selected)

    def _breadcrumb_chain(self, route_key: str):
        routes = self._navigation_routes()
        chain = []
        seen = set()
        key = route_key
        while key and key != "home" and key not in seen and key in routes:
            seen.add(key)
            label, parent, _handler = routes[key]
            chain.append((key, label))
            key = parent
        chain.reverse()
        return chain

    def _rebuild_breadcrumb(self, route_key: str):
        if not hasattr(self, "context_navigation_layout"):
            return
        kept = {self.setup_breadcrumb, self.parent_breadcrumb, self.current_view_label}
        while self.context_navigation_layout.count():
            item = self.context_navigation_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget not in kept:
                widget.deleteLater()
        chain = self._breadcrumb_chain(route_key)
        used = []
        for index, (key, label) in enumerate(chain):
            leaf = index == len(chain) - 1
            if key == "setup":
                button = self.setup_breadcrumb
            elif leaf:
                button = self.current_view_label
            else:
                button = self.parent_breadcrumb
            button.setText(label)
            button.setProperty("routeKey", key)
            button.setChecked(leaf)
            button.setToolTip("Current menu" if leaf else f"Go to {label}")
            used.append(button)
        for button in kept:
            if button not in used:
                button.hide()
                button.setChecked(False)
        self.context_navigation.setVisible(bool(used))
        for index, button in enumerate(used):
            if index:
                self.context_navigation_layout.addWidget(self._breadcrumb_chevron())
            self.context_navigation_layout.addWidget(button)
            button.show()

    def _breadcrumb_chevron(self) -> QLabel:
        chevron = QLabel()
        chevron.setPixmap(self._nav_arrow_icon("right").pixmap(QSize(8, 8)))
        chevron.setFixedSize(12, 20)
        chevron.setAlignment(Qt.AlignCenter)
        return chevron

    def _open_parent_breadcrumb(self):
        route_key = self.parent_breadcrumb.property("routeKey")
        if route_key:
            self._navigate_to(str(route_key))

    def _close_active_test_editor(self):
        page = self.workspace_stack.currentWidget()
        if isinstance(page, TestsSetupDialog):
            editor = (page.sensitivity_editor or page.light_training_page or page.fourier_page
                      or page.sample_plan_page or page.care_area_page)
            if editor is not None:
                editor.reject()
                return True
            if page.sensitivity_menu_active:
                page.close_sensitivity_menu()
                return True
        return False

    def _open_breadcrumb_target(self):
        button = self.sender()
        route_key = button.property("routeKey") if button is not None else None
        if route_key == "tests":
            page = self.workspace_stack.currentWidget()
            if isinstance(page, TestsSetupDialog) and page.sensitivity_menu_active:
                page.close_sensitivity_menu()
                return
            if self._close_active_test_editor():
                return
        if route_key:
            self._navigate_to(str(route_key))

    def _open_navigate_menu(self):
        self.statusBar().showMessage("Navigate is not available yet.", 3000)

    def _nav_arrow_icon(self, direction: str, enabled: bool = True) -> QIcon:
        pixmap = QPixmap(12, 12)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#222222" if enabled else "#8a8a8a"))
        if direction == "left":
            points = [(2, 6), (10, 1), (10, 11)]
        elif direction == "down":
            points = [(6, 10), (1, 3), (11, 3)]
        else:
            points = [(10, 6), (2, 1), (2, 11)]
        path = QPainterPath()
        path.moveTo(*points[0])
        path.lineTo(*points[1])
        path.lineTo(*points[2])
        path.closeSubpath()
        painter.drawPath(path)
        painter.end()
        return QIcon(pixmap)

    def _nav_home_icon(self) -> QIcon:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#222222"), 1.1))
        painter.setBrush(QColor("#f7f4ee"))
        roof = QPainterPath()
        roof.moveTo(8, 1.5)
        roof.lineTo(14.5, 7.5)
        roof.lineTo(1.5, 7.5)
        roof.closeSubpath()
        painter.drawPath(roof)
        painter.setBrush(QColor("#f7f4ee"))
        painter.drawRect(4, 7, 8, 7)
        painter.setBrush(QColor("#222222"))
        painter.setPen(Qt.NoPen)
        painter.drawRect(7, 10, 2, 4)
        painter.end()
        return QIcon(pixmap)

    def _build_toolbar(self):
        toolbar = QToolBar("Toolbar")
        self.main_toolbar = toolbar
        toolbar.setIconSize(QSize(24, 24))
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        standard_buttons = [
            self._add_tool_button(
                toolbar,
                "wafer_handling",
                "Wafer and Cassette Handling: load and unload cassettes and wafers.",
                self.open_wafer_handling,
            ),
            self._add_tool_button(
                toolbar,
                "job_queue",
                "Inspection Job Queue: add, remove, edit, start, or stop jobs, and view the job run log.",
                self.open_job_queue,
            ),
            self._add_tool_button(
                toolbar,
                "print",
                "Print View: print the current view. The Print dialog sets up printer output.",
                self.print_current_view,
            ),
            self._add_tool_button(
                toolbar,
                "manual",
                "User Manual: open the software user manual.",
                self.open_user_manual,
            ),
        ]
        self.alarm_button = self._add_tool_button(
            toolbar,
            "alarm",
            "Alarm Alert: open interlock and alarm status. No active alarms.",
            self.open_alarm_center,
        )
        standard_buttons.append(self.alarm_button)
        self.alarm_button.setEnabled(True)
        self.standard_toolbar_separator = toolbar.addSeparator()
        self.standard_toolbar_actions = [
            *(button.toolbar_action for button in standard_buttons),
            self.standard_toolbar_separator,
        ]
        self.standard_toolbar_widgets = list(standard_buttons)

        self.disengage_optics_button = self._add_tool_button(
            toolbar,
            "disengage_optics",
            "Optics Engaged. Changes apply immediately. Click to disengage.",
            lambda: self._set_optics_engaged(False),
        )
        self.engage_optics_button = self._add_tool_button(
            toolbar,
            "engage_optics",
            "Optics Disengaged. Click Apply to commit changes or re-engage to discard them.",
            lambda: self._set_optics_engaged(True),
        )
        self.apply_optics_button = self._add_tool_button(
            toolbar,
            "apply_optics",
            "Apply Optics Settings: apply the pending optics changes together.",
            self._apply_toolbar_optics,
        )
        self.pixel_size_button = self._add_tool_button(
            toolbar, "pixel_size", "Pixel Size: select a pixel size for the inspection.", lambda: self.pixel_size_combo.setFocus()
        )
        self.pixel_size_combo = QComboBox()
        self.pixel_size_combo.addItems(PIXEL_SIZES)
        self.pixel_size_combo.setFixedWidth(104)
        self.pixel_size_combo.setToolTip("Pixel Size")
        self.pixel_size_combo_action = toolbar.addWidget(self.pixel_size_combo)

        self.imaging_mode_button = self._add_tool_button(
            toolbar,
            "imaging_mode",
            "Imaging Mode: select Darkfield or Brightfield.",
            lambda: self.imaging_mode_combo.setFocus(),
        )
        self.imaging_mode_combo = QComboBox()
        self.imaging_mode_combo.addItems(["BrightField", "DarkField"])
        self.imaging_mode_combo.setFixedWidth(118)
        self.imaging_mode_combo.setToolTip("Imaging Mode")
        self.imaging_mode_combo_action = toolbar.addWidget(self.imaging_mode_combo)

        self.aperture_button = self._add_tool_button(
            toolbar, "aperture", "Aperture: adjust the amount of light.", lambda: self.aperture_spin.setFocus()
        )
        self.aperture_spin = QSpinBox()
        self.aperture_spin.setRange(0, 100)
        self.aperture_spin.setValue(20)
        self.aperture_spin.setSuffix(" %")
        self.aperture_spin.setFixedWidth(72)
        self.aperture_spin.setToolTip("Aperture")
        self.aperture_spin_action = toolbar.addWidget(self.aperture_spin)

        self.illumination_button = self._add_tool_button(
            toolbar,
            "illumination",
            "Illumination Level: manual or automatic light-level selection.",
            lambda: self.illumination_spin.setFocus(),
        )
        self.manual_light_button = self._add_tool_button(
            toolbar,
            "manual_light",
            "Manual Light Activated: click to switch the light to automatic.",
            lambda: self._set_automatic_light(True),
        )
        self.auto_light_button = self._add_tool_button(
            toolbar,
            "auto_light",
            "Automatic Light Activated: the light-level menu is disabled. Click to allow manual light setting.",
            lambda: self._set_automatic_light(False),
        )
        self.illumination_spin = QSpinBox()
        self.illumination_spin.setRange(0, 255)
        self.illumination_spin.setValue(100)
        self.illumination_spin.setFixedWidth(52)
        self.illumination_spin.setToolTip("Illumination Level")
        self.illumination_spin_action = toolbar.addWidget(self.illumination_spin)
        self.focus_offset_button = self._add_tool_button(
            toolbar,
            "focus_offset",
            "Focus Offset: set the focus offset. The default is 0.000 μm.",
            lambda: self.focus_offset_spin.setFocus(),
        )
        self.focus_offset_spin = QDoubleSpinBox()
        self.focus_offset_spin.setDecimals(3)
        self.focus_offset_spin.setRange(-1000, 1000)
        self.focus_offset_spin.setSingleStep(1)
        self.focus_offset_spin.setValue(0)
        self.focus_offset_spin.setSuffix(" μm")
        self.focus_offset_spin.setFixedWidth(84)
        self.focus_offset_spin.setToolTip("Focus Offset")
        self.focus_offset_spin_action = toolbar.addWidget(self.focus_offset_spin)
        self.advanced_optics_button = self._add_tool_button(
            toolbar, "advanced_optics", "Advanced Optics Settings: open the advanced optics dialog.", self.open_review_optics
        )
        self.ruler_button = self._add_tool_button(
            toolbar, "ruler", "Sizing Ruler. Show a dimension box on the camera image.", self._toggle_ruler
        )
        self.ruler_button.setCheckable(True)

        optics_buttons = [
            self.disengage_optics_button,
            self.engage_optics_button,
            self.apply_optics_button,
            self.pixel_size_button,
            self.imaging_mode_button,
            self.aperture_button,
            self.illumination_button,
            self.manual_light_button,
            self.auto_light_button,
            self.focus_offset_button,
            self.advanced_optics_button,
            self.ruler_button,
        ]
        self.optics_toolbar_actions = [
            *(button.toolbar_action for button in optics_buttons),
            self.pixel_size_combo_action,
            self.imaging_mode_combo_action,
            self.aperture_spin_action,
            self.illumination_spin_action,
            self.focus_offset_spin_action,
        ]
        self.optics_toolbar_widgets = [
            *optics_buttons,
            self.pixel_size_combo,
            self.imaging_mode_combo,
            self.aperture_spin,
            self.illumination_spin,
            self.focus_offset_spin,
        ]

        self.setup_toolbar_separator = toolbar.addSeparator()
        self.run_wafer_button = self._add_tool_button(
            toolbar,
            "run_wafer",
            "Run One Wafer: open the lot plan, select tests, and run one wafer.",
            self.open_run_one_wafer,
        )
        self.review_wafer_button = self._add_tool_button(
            toolbar,
            "review_wafer",
            "Review Wafer: review, sort, and classify defects for a wafer that just finished.",
            self.open_review_results,
        )
        self.wafermap_image_button = self._add_tool_button(
            toolbar,
            "wafermap_image",
            "Toggle Wafermap Image: turn the MacroView background on or off.",
            self._toggle_wafermap_image,
        )
        self.wafermap_image_button.setCheckable(True)
        self.wafermap_image_button.setEnabled(False)
        self.wafermap_zoom_button = self._add_tool_button(
            toolbar,
            "wafermap_zoom",
            "Wafermap Zoom: reset the wafermap zoom to 100%.",
            self.reset_wafermap_zoom,
        )

        self.wafermap_zoom_combo = QComboBox()
        self.wafermap_zoom_combo.addItems(["100", "75", "50", "25"])
        self.wafermap_zoom_combo.setFixedWidth(66)
        self.wafermap_zoom_combo.setToolTip("Wafermap Zoom")
        self.wafermap_zoom_combo.currentTextChanged.connect(self._apply_wafermap_zoom)
        self.wafermap_zoom_combo_action = toolbar.addWidget(self.wafermap_zoom_combo)
        self.rotate_wafer_button = self._add_tool_button(
            toolbar,
            "rotate_wafer",
            "Rotate Wafer: rotate the wafer to the specified test orientation.",
            self._rotate_selected_test,
        )
        self.setup_toolbar_actions = [
            self.run_wafer_button.toolbar_action,
            self.review_wafer_button.toolbar_action,
            self.wafermap_image_button.toolbar_action,
            self.wafermap_zoom_button.toolbar_action,
            self.wafermap_zoom_combo_action,
            self.rotate_wafer_button.toolbar_action,
        ]
        self.setup_toolbar_widgets = [
            self.run_wafer_button,
            self.review_wafer_button,
            self.wafermap_image_button,
            self.wafermap_zoom_button,
            self.wafermap_zoom_combo,
            self.rotate_wafer_button,
        ]

        self.toolbar_optics = OpticsControls(
            self.pixel_size_combo, self.imaging_mode_combo, self.aperture_spin,
            self.illumination_spin, self.focus_offset_spin,
        )
        self.review_optics_files = OpticsFiles(self.recipe_store, "Review", default_review_optics_files())
        self.inspection_optics_files = OpticsFiles(
            self.recipe_store, "Inspection", default_inspection_optics_files(),
        )
        self.inspection_pixel_size = None
        self.imaging_mode_combo.currentTextChanged.connect(self._change_imaging_mode)
        for control in (
            self.pixel_size_combo,
            self.aperture_spin,
            self.illumination_spin,
            self.focus_offset_spin,
        ):
            if isinstance(control, QComboBox):
                control.currentTextChanged.connect(self._optics_control_changed)
            else:
                control.valueChanged.connect(self._optics_control_changed)
        self._set_automatic_light(True)
        self._set_optics_engaged(True)
        self._apply_review_preset("DefaultReview")
        self._default_toolbar_optics = self._current_toolbar_optics()
        self._install_global_optics_shortcuts()

    def _build_central(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        self.navigation_strip_widget = self._navigation_strip()
        main_layout.addWidget(self.navigation_strip_widget)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.left_navigation = self._left_navigation()
        body.addWidget(self.left_navigation)
        body.addWidget(self._wafer_navigation_drawer())
        self.overview_scroll = QScrollArea()
        self.overview_scroll.setWidgetResizable(True)
        self.overview_scroll.setFrameShape(QFrame.NoFrame)
        self.overview_scroll.setWidget(self._recipe_overview())
        self.home_page = self._main_menu_home()
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.currentChanged.connect(self._sync_wafermap_image_controls)
        self.workspace_stack.setObjectName("workspaceStack")
        self.workspace_stack.addWidget(self.home_page)
        self.workspace_stack.addWidget(self.overview_scroll)
        self.workspace_pages = {
            "home": self.home_page,
            "setup": self.overview_scroll,
        }
        self.workspace_stack.setCurrentWidget(self.home_page)
        body.addWidget(self.workspace_stack, 1)
        main_layout.addLayout(body, 1)

    def _navigation_strip(self) -> QWidget:
        strip = QFrame()
        strip.setObjectName("navigationBar")
        strip.setFixedHeight(34)
        strip.setStyleSheet(
            """
            QFrame#navigationBar {
                background: #8d8d8d;
                border: 1px solid #111111;
            }
            QFrame#navigationBar QPushButton {
                background: #ece8df;
                border: 1px solid #6d6a62;
                border-top-color: #ffffff;
                border-left-color: #ffffff;
                color: #1a1a1a;
                padding: 0px 9px;
                min-height: 22px;
                min-width: 0px;
            }
            QFrame#navigationBar QPushButton:hover {
                background: #f7f4ee;
            }
            QFrame#navigationBar QPushButton:checked {
                background: #ffffff;
                border-bottom: 2px solid #2f5fb3;
            }
            QFrame#navigationBar QPushButton:disabled {
                color: #7d7d7d;
                background: #dcd8ce;
            }
            QFrame#navigationBar QLabel {
                background: transparent;
                border: none;
            }
            QFrame#navSeparator {
                background: #5c5c5c;
                border: 1px solid #3c3c3c;
            }
            """
        )
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(6, 4, 8, 4)
        layout.setSpacing(4)

        self.back_button = QPushButton("Back")
        self.back_button.setIcon(self._nav_arrow_icon("left", False))
        self.back_button.setIconSize(QSize(10, 10))
        self.back_button.clicked.connect(lambda: self._navigate_history(-1))
        layout.addWidget(self.back_button)

        self.forward_button = QPushButton()
        self.forward_button.setAccessibleName("Previous")
        self.forward_button.setIcon(self._nav_arrow_icon("right", False))
        self.forward_button.setIconSize(QSize(10, 10))
        self.forward_button.setFixedSize(26, 22)
        self.forward_button.clicked.connect(lambda: self._navigate_history(1))
        layout.addWidget(self.forward_button)

        separator = QFrame()
        separator.setObjectName("navSeparator")
        separator.setFixedSize(8, 22)
        layout.addWidget(separator)

        self.home_button = QPushButton()
        self.home_button.setIcon(self._nav_home_icon())
        self.home_button.setIconSize(QSize(16, 16))
        self.home_button.setFixedSize(26, 22)
        self.home_button.setCheckable(True)
        self.home_button.setToolTip("Return to the Main menu")
        self.home_button.clicked.connect(lambda: self._navigate_to("home"))
        layout.addWidget(self.home_button)

        self.setup_breadcrumb = QPushButton("Setup")
        self.setup_breadcrumb.setCheckable(True)
        self.setup_breadcrumb.setProperty("routeKey", "setup")
        self.setup_breadcrumb.clicked.connect(self._open_breadcrumb_target)
        self.parent_breadcrumb = QPushButton()
        self.parent_breadcrumb.setCheckable(True)
        self.parent_breadcrumb.clicked.connect(self._open_breadcrumb_target)
        self.parent_breadcrumb.hide()
        self.current_view_label = QPushButton()
        self.current_view_label.setCheckable(True)
        self.current_view_label.setToolTip("Current menu")
        self.current_view_label.clicked.connect(self._open_breadcrumb_target)
        self.current_view_label.hide()

        self.context_navigation = QWidget()
        self.context_navigation_layout = QHBoxLayout(self.context_navigation)
        self.context_navigation_layout.setContentsMargins(2, 0, 2, 0)
        self.context_navigation_layout.setSpacing(2)
        self.context_navigation.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.context_navigation.hide()
        layout.addWidget(self.context_navigation)
        layout.addStretch(1)

        self.navigate_button = QPushButton("Navigate")
        self.navigate_button.setIcon(self._nav_arrow_icon("down"))
        self.navigate_button.setIconSize(QSize(10, 10))
        self.navigate_button.setToolTip("Navigate")
        self.navigate_button.clicked.connect(self._open_navigate_menu)
        layout.addWidget(self.navigate_button)

        self.configure_button = QPushButton("Configure", strip)
        self.configure_button.setToolTip("Select visible Recipe Overview parameters")
        self.configure_button.clicked.connect(self._configure_recipe_overview)
        self.configure_button.hide()

        self._update_navigation_strip("home")
        return strip

    def _configure_recipe_overview(self):
        if self._active_route_key != "setup":
            self._navigate_to("setup")
        self.configure_recipe_overview()

    def _left_navigation(self) -> QWidget:
        panel = NavigationPanel()
        layout = panel.layout()

        items = [
            ("Select\nInspection", False, True, "select_inspection", "Select an inspection recipe file."),
            ("Wafer", True, True, "wafer", "Select wafer orientation and type (patterned or blank), perform wafer alignment, and define a wafermap."),
            ("Tests", True, True, "tests", "Define parameters for each test, define Care Areas, set light and focus and define a sample plan."),
            ("Lot Plan", False, True, "lot_plan", "Define a lot plan by assigning tests and the number of repeats for the wafers you want to inspect in each carrier."),
            ("Wafer Post\nProcessing", False, True, "wafer_post_processing", "Set up defect clustering, sampling, and repeater defect analysis parameters."),
            ("Setup Run", True, True, "setup_run", "Run one wafer and review results during setup."),
            ("Save\nInspection", False, True, None, "Name and save recipes to the system."),
            ("Recipe Generation", False, True, "recipe_generation", "Define AutoLearn-Ready recipes. Recipe Generation is part of the XP option."),
        ]
        self.left_nav_buttons = {}
        for label, arrow, enabled, route_key, tip in items:
            button = ClassicButton(label)
            button.setEnabled(enabled)
            button.setFocusPolicy(Qt.NoFocus)
            button.setToolTip(tip)
            button.setCheckable(route_key is not None)
            if route_key == "wafer":
                button.clicked.connect(self.open_wafer_menu)
                self.wafer_button = button
            elif route_key == "setup_run":
                button.clicked.connect(self.open_setup_run_menu)
            elif route_key == "recipe_generation":
                button.clicked.connect(self.open_xp_recipe_generation)
            elif route_key:
                button.clicked.connect(
                    lambda checked=False, key=route_key: self._navigate_to(key)
                )
            elif label == "Save\nInspection":
                button.clicked.connect(self.save_inspection)
            if route_key:
                self.left_nav_buttons[route_key] = button
            if label == "Tests":
                self.tests_button = button
            if label == "Lot Plan":
                self.lot_plan_button = button
            if label == "Wafer Post\nProcessing":
                self.wafer_post_processing_button = button
            if label == "Setup Run":
                self.setup_run_button = button
            if label == "Save\nInspection":
                self.save_inspection_button = button
            layout.addWidget(SubmenuButtonRow(button, arrow))

        layout.addStretch(1)
        end = ClassicButton("End")
        end.setFixedHeight(40)
        end.setToolTip("Return to the main menu.")
        end.clicked.connect(lambda: self._navigate_to("home"))
        self.end_button = end
        layout.addWidget(SubmenuButtonRow(end))
        return panel

    def _wafer_navigation_drawer(self) -> QWidget:
        drawer = QFrame()
        drawer.setObjectName("waferNavigationDrawer")
        drawer.setMinimumWidth(0)
        drawer.setMaximumWidth(0)
        drawer.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        drawer.setStyleSheet(
            """
            QFrame#waferNavigationDrawer {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )

        layout = QVBoxLayout(drawer)
        layout.setContentsMargins(8, 14, 6, 12)
        layout.setSpacing(8)

        self.wafer_drawer_buttons = {}
        for label, arrow, route_key in (
            ("Wafer\nProperties", False, "wafer_properties"),
            ("Alignment", True, "alignment"),
            ("Wafer Map", True, "wafer_map"),
            ("Select Defect\nData", True, "select_defect_data"),
        ):
            button = ClassicButton(label)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCheckable(True)
            button.setToolTip(f"Open {label.replace(chr(10), ' ')}")
            button.clicked.connect(
                lambda checked=False, key=route_key: self._open_wafer_drawer_route(key)
            )
            self.wafer_drawer_buttons[route_key] = button
            layout.addWidget(SubmenuButtonRow(button, arrow))
        layout.addStretch(1)

        self._wafer_drawer_open = False
        self.wafer_drawer = drawer
        self.wafer_drawer_animation = QPropertyAnimation(drawer, b"maximumWidth", self)
        self.wafer_drawer_animation.setDuration(180)
        self.wafer_drawer_animation.setEasingCurve(QEasingCurve.OutCubic)
        self.wafer_drawer_animation.valueChanged.connect(self._match_wafer_drawer_width)
        self.wafer_drawer_animation.finished.connect(self._finish_wafer_drawer_animation)
        drawer.hide()
        return drawer

    def _open_wafer_drawer_route(self, route_key: str):
        self._set_wafer_drawer_expanded(False)
        self._navigate_to(route_key)

    def _update_wafer_drawer_selection(self, route_key: str):
        for key, button in getattr(self, "wafer_drawer_buttons", {}).items():
            button.setChecked(key == route_key)

    def _set_wafer_drawer_expanded(self, expanded: bool):
        if not hasattr(self, "wafer_drawer"):
            return
        self._wafer_drawer_open = bool(expanded)
        self._sync_left_nav_selection()
        self._update_wafer_drawer_selection(self._active_route_key)
        self.wafer_drawer_animation.stop()
        if expanded:
            self.wafer_drawer.show()
        self.wafer_drawer_animation.setStartValue(self.wafer_drawer.maximumWidth())
        self.wafer_drawer_animation.setEndValue(self._navigation_panel_width() if expanded else 0)
        self.wafer_drawer_animation.start()

    def _navigation_panel_width(self) -> int:
        panel = getattr(self, "left_navigation", None)
        if panel is not None:
            fixed = panel.maximumWidth()
            if 80 <= fixed < 10000:
                return int(fixed)
        return 148

    def _match_wafer_drawer_width(self, value):
        if not hasattr(self, "wafer_drawer"):
            return
        width = max(0, int(value))
        self.wafer_drawer.setMinimumWidth(width)

    def _finish_wafer_drawer_animation(self):
        if not self._wafer_drawer_open:
            self.wafer_drawer.hide()

    def _main_menu_home(self) -> QWidget:
        page = QWidget()
        page.setObjectName("mainMenuHome")
        page.setStyleSheet(
            """
            QWidget#mainMenuHome {
                background: #eeece6;
            }
            QLabel#mainMenuTitle {
                color: #16181c;
                font-size: 18px;
                font-weight: 700;
            }
            QLabel#mainMenuSubtitle {
                color: #5f605c;
                font-size: 11px;
            }
            QLabel#mainMenuSectionTitle {
                color: #2a2c30;
                font-size: 12px;
                font-weight: 700;
            }
            QFrame#homeCommandBand {
                background: #e2dfd6;
                border-top: 1px solid #ffffff;
                border-bottom: 1px solid #a8a49a;
                border-radius: 3px;
            }
            QPushButton[homeCommand="true"] {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #f6f3ec, stop:1 #e3dfd6);
                border: 1px solid #4a4741;
                border-radius: 3px;
                min-width: 0px;
                min-height: 58px;
                padding: 6px 18px;
                text-align: left;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton[homeCommand="true"]:hover {
                background: #fbf9f3;
                border-color: #2f5fb3;
                border-left: 3px solid #2f5fb3;
            }
            QPushButton[homeCommand="true"]:pressed {
                background: #d9d5cb;
            }
            QFrame#homeStatusBand {
                background: #f6f4ef;
                border: 1px solid #b3afa4;
                border-radius: 3px;
            }
            QLabel[homeLabel="true"] {
                color: #5f605c;
            }
            QLabel[homeValue="true"] {
                font-weight: 600;
                color: #16181c;
            }
            """
        )
        root = QVBoxLayout(page)
        root.setContentsMargins(28, 22, 28, 24)
        root.setSpacing(14)

        title = QLabel("Main Menu")
        title.setObjectName("mainMenuTitle")
        root.addWidget(title)

        subtitle = QLabel(
            "Set up an inspection recipe, run the tool, or review stored results."
        )
        subtitle.setObjectName("mainMenuSubtitle")
        root.addWidget(subtitle)

        commands = QFrame()
        commands.setObjectName("homeCommandBand")
        command_layout = QHBoxLayout(commands)
        command_layout.setContentsMargins(18, 16, 18, 16)
        command_layout.setSpacing(12)

        setup = QPushButton("Set Up")
        setup.setProperty("homeCommand", True)
        setup.setIcon(self.style().standardIcon(QStyle.SP_FileDialogDetailedView))
        setup.setToolTip("Open the Set Up menu. Choose Select Inspection to open an existing recipe.")
        setup.clicked.connect(self.open_setup_menu)
        self.home_setup_button = setup
        command_layout.addWidget(setup)

        run = QPushButton("Run")
        run.setProperty("homeCommand", True)
        run.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        run.setToolTip("Inspection Queue, View Run Log, and Snapshot Review")
        run.clicked.connect(self.show_run_command_column)
        command_layout.addWidget(run)

        review = QPushButton("Review")
        review.setProperty("homeCommand", True)
        review.setIcon(self.style().standardIcon(QStyle.SP_FileDialogContentsView))
        review.setToolTip("Select and review inspection results")
        review.clicked.connect(self.open_review_results)
        command_layout.addWidget(review)

        utilities = QPushButton("Utilities")
        utilities.setProperty("homeCommand", True)
        utilities.setIcon(self.style().standardIcon(QStyle.SP_ComputerIcon))
        utilities.setToolTip("Open system utility functions")
        utilities_menu = QMenu(utilities)
        utilities_menu.addAction("Initialize System...", self.open_initialize_system)
        utilities_menu.addAction("Communication Status...", self.open_communication_status)
        utilities_menu.addAction("Equipment Constants...", self.open_equipment_constants)
        utilities_menu.addAction("System Log", lambda: self.open_system_log("System"))
        utilities_menu.addAction("User Preferences...", self.open_user_preferences)
        utilities.setMenu(utilities_menu)
        command_layout.addWidget(utilities)
        for button in (setup, run, review, utilities):
            button.setIconSize(QSize(22, 22))
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setMinimumWidth(150)
        root.addWidget(commands)

        status_title = QLabel("Current Inspection")
        status_title.setObjectName("mainMenuSectionTitle")
        root.addWidget(status_title)
        status_band = QFrame()
        status_band.setObjectName("homeStatusBand")
        status_layout = QGridLayout(status_band)
        status_layout.setContentsMargins(18, 14, 18, 14)
        status_layout.setHorizontalSpacing(12)
        status_layout.setVerticalSpacing(8)
        self.home_status_labels = {}
        for index, (label, key) in enumerate(
            (
                ("Inspection", "inspection"),
                ("Device", "device"),
                ("Process Step", "step"),
                ("Recipe Status", "recipe_status"),
                ("Wafer State", "wafer_state"),
                ("Stored Results", "results"),
            )
        ):
            row, column = divmod(index, 3)
            label_widget = QLabel(f"{label}:")
            label_widget.setProperty("homeLabel", True)
            status_layout.addWidget(
                label_widget, row, column * 2, Qt.AlignLeft | Qt.AlignVCenter
            )
            value = QLabel("-")
            value.setProperty("homeValue", True)
            self.home_status_labels[key] = value
            status_layout.addWidget(
                value, row, column * 2 + 1, Qt.AlignLeft | Qt.AlignVCenter
            )
        for column in (0, 2, 4):
            status_layout.setColumnMinimumWidth(column, 108)
        for column in (1, 3, 5):
            status_layout.setColumnStretch(column, 1)
        root.addWidget(status_band)
        root.addStretch(1)
        return page

    def _recipe_overview(self) -> QWidget:
        area = QWidget()
        layout = QVBoxLayout(area)
        layout.setContentsMargins(18, 12, 16, 16)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 2)
        top_row.setSpacing(12)
        title = QLabel("Recipe Overview")
        theme.role_label(title, "title")
        top_row.addWidget(title, 0, Qt.AlignVCenter)
        top_row.addStretch(1)
        self.configure_button.setParent(area)
        self.configure_button.setCursor(Qt.PointingHandCursor)
        self.configure_button.setStyleSheet("")
        self.configure_button.setMinimumHeight(26)
        self.configure_button.show()
        top_row.addWidget(self.configure_button, 0, Qt.AlignRight)
        layout.addLayout(top_row)

        recipe_properties = self._recipe_properties_box()
        wafer_layout = self._wafer_layout_box()
        recipe_properties.set_expanded(False)
        wafer_layout.set_expanded(False)
        layout.addWidget(recipe_properties)
        layout.addWidget(wafer_layout)

        self.test_overview_container = QWidget()
        self.test_overview_layout = QVBoxLayout(self.test_overview_container)
        self.test_overview_layout.setContentsMargins(0, 0, 0, 0)
        self.test_overview_layout.setSpacing(10)
        layout.addWidget(self.test_overview_container)

        self.wafer_post_processing_overview = self._wafer_post_processing_box()
        self.wafer_post_processing_overview.set_expanded(False)
        layout.addWidget(self.wafer_post_processing_overview)
        self._sync_recipe_test_sections(self.current_recipe.get("tests", []))
        layout.addStretch(1)
        return area

    def _recipe_properties_box(self) -> QWidget:
        box = SectionBox("Recipe Properties")
        self.recipe_overview_sections["Recipe Properties"] = box
        self.recipe_property_labels = {}
        self.creation_property_labels = {}
        self.load_save_status_labels = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 18)
        grid.setColumnStretch(1, 25)
        grid.setColumnStretch(2, 57)
        box.layout.addLayout(grid)

        self._add_group(
            grid,
            0,
            "Inspection Properties",
            [
                ("Recipe Name", "Vert_Seg0123"),
                ("Device Name", "Device1"),
                ("Layer Name", "Layer1"),
                ("Recipe Type", "Normal"),
                ("Approval", "Engineering"),
            ],
        )
        self._add_group(
            grid,
            1,
            "Creation Properties",
            [
                ("Creation Time", "2011-03-31 23:49:06"),
                ("Last Modification", "2011-09-01 09:27:57"),
                ("Software Version", UI_VERSION),
                ("History Log", ""),
            ],
        )
        self._add_group(
            grid,
            2,
            "Load/Save Status",
            [("Validation Status", "<b>Valid recipe:</b> The recipe successfully passed validation on<br>9/1/2011")],
            with_status=True,
        )
        validation_row = self.recipe_overview_rows.get("Validation Status")
        if validation_row is not None:
            validation_row.show()
        self._equalize_overview_modules(
            [
                self.recipe_overview_groups.get("Inspection Properties"),
                self.recipe_overview_groups.get("Creation Properties"),
                self.recipe_overview_groups.get("Load/Save Status"),
            ]
        )
        if validation_row is not None:
            validation_row.hide()
        return box

    def _lock_overview_module(self, group: QFrame):
        """Keep a module at the height of its full content for every recipe state."""
        hint = group.sizeHint()
        group.setMinimumHeight(max(group.minimumHeight(), hint.height()))

    def _equalize_overview_modules(self, groups):
        present = [group for group in groups if group is not None]
        for group in present:
            self._lock_overview_module(group)
        if not present:
            return
        height = max(group.minimumHeight() for group in present)
        for group in present:
            group.setMinimumHeight(height)

    def _set_overview_divider(self, group: QFrame, divided: bool):
        group.setObjectName("overviewColumn")
        group.setFrameShape(QFrame.NoFrame)
        border = "border-right: 1px solid #9c998f;" if divided else "border: none;"
        group.setStyleSheet(
            "QFrame#overviewColumn { background: transparent; border: none; " + border + " }"
        )

    def _overview_heading(self, title: str, display_text: str | None = None) -> QLabel:
        actions = {
            "Inspection Properties": lambda: self._navigate_to("inspection_properties"),
            "Wafer Properties": lambda: self._navigate_to("wafer_properties"),
            "Alignment": lambda: self._navigate_to("alignment"),
            "Registration Sites": lambda: self._navigate_to("registration_sites"),
            "Die Layout": lambda: self._navigate_to("wafer_map"),
            "Wafer Map": lambda: self._navigate_to("wafer_map"),
            "Design Files": lambda: self.open_design_registration(),
            "Test Properties": lambda: self._navigate_to("tests"),
            "Inspection Optics": lambda: self._navigate_to("tests"),
            "Collection Optics": lambda: self._navigate_to("tests"),
            "Illumination Level Optimization": lambda: self._navigate_to("test_light_level"),
            "Fourier Filter": lambda: self._navigate_to("test_fourier_filter"),
            "Light Level Sensitivity": lambda: self._navigate_to("test_light_level"),
            "Sensitivity": lambda: self._navigate_to("test_sensitivity"),
            "Defect Filters": lambda: self._navigate_to("test_defect_filters"),
            "Care Areas": lambda: self._navigate_to("test_care_areas"),
            "Sample Plan": lambda: self._navigate_to("test_sample_plan"),
            "Wafer Post Processing": lambda: self._navigate_to("wafer_post_processing"),
        }
        context = getattr(self, "_building_test_context", None)
        if context is not None and title in {
            "Test Properties", "Inspection Optics", "Collection Optics",
            "Illumination Level Optimization", "Fourier Filter",
            "Light Level Sensitivity", "Sensitivity", "Defect Filters",
            "Care Areas", "Sample Plan",
        }:
            modules = {
                "Illumination Level Optimization": "light_level",
                "Fourier Filter": "fourier_filter",
                "Light Level Sensitivity": "light_level",
                "Sensitivity": "sensitivity",
                "Defect Filters": "defect_filters",
                "Care Areas": "care_areas",
                "Sample Plan": "sample_plan",
            }
            callback = lambda checked=False, index=context["index"], module=modules.get(title): self.open_tests_setup(
                initial_module=module,
                initial_test_index=index,
            )
        else:
            callback = actions.get(title)
        if title == "Alignment" and callback:
            callback = self._guard_loaded_link("Alignment", callback)
        elif callback and title in self._LOADED_ALIGNED_OVERVIEW_LINKS:
            callback = self._guard_loaded_aligned_link(title, callback)
        label = ActionLabel(display_text or title, callback)
        label.setProperty("heading", True)
        if callback:
            tip = f"Open {display_text or title}"
            if title == "Alignment":
                tip += ". Available after a wafer is loaded. Blank wafers skip alignment."
            elif title == "Care Areas":
                tip += ". Patterned wafers require loading, alignment and Die Values."
            elif title in self._LOADED_ALIGNED_OVERVIEW_LINKS:
                tip += ". Patterned wafers must be loaded and aligned."
            label.setToolTip(tip)
            if context is not None:
                self.overview_action_labels[(title, context["index"])] = label
                if context["index"] == 0:
                    self.overview_action_labels[title] = label
            else:
                self.overview_action_labels[title] = label
        return label

    def _wafer_layout_box(self) -> QWidget:
        box = SectionBox("Wafer Layout")
        self.recipe_overview_sections["Wafer Layout"] = box
        self.wafer_property_labels = {}
        self.design_file_labels = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(4)
        for column, stretch in enumerate((22, 12, 13, 17, 18, 19, 14)):
            grid.setColumnStretch(column, stretch)
        self.wafer_layout_grid = grid
        box.layout.addLayout(grid)

        self._add_group(
            grid,
            0,
            "Wafer Properties",
            [
                ("Diameter", "300 mm"),
                ("Wafer Type", "Patterned"),
                ("Orientation", "Down (180 deg.)"),
                ("Align Mark", "Notched"),
                ("Laser Power Sensitive", "Yes"),
                ("Dark Wafer", "No"),
                ("Wafer Darkness Level", "Dark"),
                ("Laser Power Factor", "0.03500"),
                ("Layer", "-"),
            ],
            with_status=True,
        )
        self._add_alignment_group(grid, 1)
        self._add_registration_sites_group(grid, 2)
        self._add_group(
            grid,
            3,
            "Die Layout",
            [
                ("Die Width", "0 um"),
                ("Die Height", "0 um"),
                ("Reticle Size", "Not used"),
                ("Street Size", "Not Defined"),
                ("Inner Die", "No"),
                ("Valid Dies", "0"),
            ],
            with_status=True,
        )
        self._add_die_corner_group(grid, 4)
        self._add_wafer_map_group(grid, 5)
        self._add_group(grid, 6, "Design Files", [("Selected RDF", "-")])
        self._equalize_overview_modules(
            [
                self.recipe_overview_groups.get(name)
                for name in (
                    "Wafer Properties",
                    "Alignment",
                    "Registration Sites",
                    "Die Layout",
                    "Die Corner",
                    "Wafer Map",
                    "Design Files",
                )
            ]
        )
        return box

    def _test_one_box(self, index: int = 0) -> QWidget:
        section_name = f"Test {index + 1}"
        box = SectionBox(section_name)
        self.recipe_overview_sections[section_name] = box
        context = {
            "index": index,
            "section": box,
            "labels": {},
            "groups": {},
            "collection": {"channels": [], "polarization": [], "iris": []},
            "light_level": {},
            "care_area_border": None,
            "care_area_group_count": None,
            "sample_plan_label": None,
            "sample_plan_dies": None,
        }
        self._building_test_context = context
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(18)
        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 1)
        box.layout.addLayout(grid)

        self._add_test_group(
            grid,
            0,
            0,
            "Test Properties",
            [
                ("Test Name", "Test 1"),
                ("Orientation", "180°"),
                ("Light Trained", "Trained on tool"),
                ("Save Patch Images", "Yes"),
                ("Save Feature Vectors", "Yes"),
                ("iDO Classifier", "-"),
                ("RBB Recipe", "-"),
                ("Dynamic Range", "Extended"),
            ],
            width=245,
        )
        self._add_test_group(
            grid,
            0,
            1,
            "Inspection Optics",
            [
                ("Magnification\n(Pixel Size)", DEFAULT_SCAN_LINE),
                ("Focus Offset", "0 um"),
                ("Polarization", "P-POL"),
                ("Incidence Angle", "Oblique"),
                ("Speed", "High Throughput Mode"),
            ],
            width=270,
        )
        self._add_collection_optics_group(grid, 0, 2)
        self._add_test_group(
            grid,
            0,
            3,
            "Illumination Level Optimization",
            [("Noise Boxes", "-")],
            width=245,
            push_to_bottom=True,
        )
        self._add_test_group(
            grid,
            0,
            4,
            "Fourier Filter",
            [
                ("1 (Left)", "On"),
                ("Training Results", "0.0"),
                ("", ""),
                ("2 (Right)", "On"),
                ("Training Results", "0.0"),
                ("", ""),
                ("3 (Center)", "On"),
                ("Training Results", "0.0"),
            ],
            width=220,
        )
        self._add_light_level_group(grid, 1, 0)
        self._add_test_group(
            grid,
            1,
            1,
            "Sensitivity",
            [
                ("Channel 1 (Left)", ""),
                ("Selected Algorithms", "HLAT"),
                ("", ""),
                ("Channel 2 (Right)", ""),
                ("Selected Algorithms", "HLAT"),
                ("", ""),
                ("Channel 3 (Center)", ""),
                ("Selected Algorithms", "HLAT"),
                ("", ""),
                ("Defined Regions", "R1, R2, R3"),
                ("Segmentation", "In Use"),
            ],
            width=255,
        )
        self._add_test_group(
            grid,
            1,
            2,
            "Defect Filters",
            [
                ("Region :", "R1"),
                ("Filters Defined", "No"),
                ("", ""),
                ("Region :", "R2"),
                ("Filters Defined", "No"),
                ("", ""),
                ("Region :", "R3"),
                ("Filters Defined", "No"),
                ("", ""),
                ("Region :", "R4"),
                ("Filters Defined", "No"),
                ("", ""),
                ("Region :", "R5"),
                ("Filters Defined", "No"),
            ],
            width=160,
        )
        illumination = context["groups"]["Illumination Level Optimization"]
        noise_preview = NoiseBoxStrip(zoom_callback=lambda i=context["index"]: self.open_noise_box_zoom(i))
        noise_preview.hide()
        context["noise_box_preview"] = noise_preview
        illumination.layout().insertWidget(1, noise_preview, alignment=Qt.AlignHCenter)
        self._add_care_areas_group(grid, 1, 3)
        self._add_sample_plan_group(grid, 1, 4)
        self._building_test_context = None
        self.test_overview_contexts.append(context)
        self._equalize_overview_modules(
            [context["groups"].get(name) for name in (
                "Test Properties",
                "Inspection Optics",
                "Collection Optics",
                "Illumination Level Optimization",
                "Fourier Filter",
            )]
        )
        self._equalize_overview_modules(
            [context["groups"].get(name) for name in (
                "Light Level Sensitivity",
                "Sensitivity",
                "Defect Filters",
                "Care Areas",
                "Sample Plan",
            )]
        )
        if index == 0:
            self.test_overview_labels = context["labels"]
            self.collection_overview_labels = context["collection"]
            self.light_level_overview_labels = context["light_level"]
            self.care_area_border_label = context["care_area_border"]
            self.care_area_group_count_label = context["care_area_group_count"]
            self.sample_plan_overview_label = context["sample_plan_label"]
            self.sample_plan_dies_label = context["sample_plan_dies"]
        return box

    def _sync_recipe_test_sections(self, tests):
        while self.test_overview_layout.count():
            item = self.test_overview_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for name in [key for key in self.recipe_overview_sections if key.startswith("Test ")]:
            del self.recipe_overview_sections[name]
        self.test_overview_contexts = []
        self.overview_care_previews = []
        displayed_tests = list(tests or [{}])
        for index, _test in enumerate(displayed_tests):
            section = self._test_one_box(index)
            section.set_expanded(index == min(self.selected_test_index, len(displayed_tests) - 1))
            self.test_overview_layout.addWidget(section)

    def _wafer_post_processing_box(self) -> QWidget:
        box = SectionBox("Wafer Post Processing")
        self.recipe_overview_sections["Wafer Post Processing"] = box
        group = QFrame()
        self.recipe_overview_groups["Processing Summary"] = group
        grid = QGridLayout(group)
        grid.setContentsMargins(6, 0, 12, 6)
        grid.setHorizontalSpacing(12)
        heading = self._overview_heading("Wafer Post Processing", "Processing Summary")
        grid.addWidget(heading, 0, 0, 1, 2)
        self.wpp_overview_labels = {}
        for row, label in enumerate(
            ("Processing Status", "Template", "Enabled Operations", "Execution Order"),
            start=1,
        ):
            holder = QWidget()
            holder_layout = QHBoxLayout(holder)
            holder_layout.setContentsMargins(0, 0, 0, 0)
            name = QLabel(label)
            name.setMinimumWidth(118)
            value = QLabel("-")
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            holder_layout.addWidget(name)
            holder_layout.addWidget(value, 1)
            grid.addWidget(holder, row, 0, 1, 2)
            self.wpp_overview_labels[label] = value
            self.recipe_overview_rows[label] = holder
        box.layout.addWidget(group)
        return box

    def _add_test_group(
        self,
        grid: QGridLayout,
        row_index: int,
        column: int,
        title: str,
        rows: List[Tuple[str, str]],
        *,
        width: int,
        push_to_bottom: bool = False,
    ):
        group = QFrame()
        context = self._building_test_context
        context["groups"][title] = group
        if context["index"] == 0:
            self.recipe_overview_groups[title] = group
        group.setMinimumWidth(width)
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, column < 4)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        layout.setSpacing(4)
        title_label = self._overview_heading(title)
        layout.addWidget(title_label)
        if push_to_bottom:
            layout.addStretch(1)
        for label, value in rows:
            if not label and not value:
                layout.addSpacing(10)
                continue
            line = QHBoxLayout()
            line.setSpacing(8)
            name = QLabel(label)
            name.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            name.setMinimumWidth(104)
            val = QLabel(value)
            val.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            val.setWordWrap(True)
            if label:
                context["labels"].setdefault(title, {}).setdefault(label, []).append(val)
            line.addWidget(name)
            line.addWidget(val)
            line.addStretch(1)
            if title == "Defect Filters" and label:
                holder = QWidget()
                holder.setLayout(line)
                context.setdefault("defect_filter_rows", {}).setdefault(label, []).append(holder)
                layout.addWidget(holder)
            else:
                layout.addLayout(line)
        if not push_to_bottom:
            layout.addStretch(1)
        grid.addWidget(group, row_index, column)

    def _add_collection_optics_group(self, grid: QGridLayout, row_index: int, column: int):
        group = QFrame()
        context = self._building_test_context
        context["groups"]["Collection Optics"] = group
        if context["index"] == 0:
            self.recipe_overview_groups["Collection Optics"] = group
        group.setMinimumWidth(210)
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        layout.setSpacing(4)
        title = self._overview_heading("Collection Optics")
        layout.addWidget(title)
        collection_labels = context["collection"]
        for channel in ["Channel 1 (Left)", "Channel 2 (Right)", "Channel 3 (Center)"]:
            channel_label = QLabel(f"{channel}  On")
            collection_labels["channels"].append(channel_label)
            layout.addWidget(channel_label)
            for label, value in [("Polarization", "None"), ("Iris", "Open")]:
                line = QHBoxLayout()
                name = QLabel(label)
                name.setMinimumWidth(92)
                line.addWidget(name)
                value_label = QLabel(value)
                collection_labels[label.lower()].append(value_label)
                line.addWidget(value_label)
                line.addStretch(1)
                layout.addLayout(line)
            layout.addSpacing(10)
        layout.addStretch(1)
        grid.addWidget(group, row_index, column)

    def _add_light_level_group(self, grid: QGridLayout, row_index: int, column: int):
        group = QFrame()
        context = self._building_test_context
        context["groups"]["Light Level Sensitivity"] = group
        if context["index"] == 0:
            self.recipe_overview_groups["Light Level Sensitivity"] = group
        group.setMinimumWidth(245)
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        layout.setSpacing(4)
        title = self._overview_heading("Light Level Sensitivity", "Light Level")
        layout.addWidget(title)
        light_labels = context["light_level"]
        context["light_names"] = {}
        metrics = QGridLayout()
        metrics.setColumnStretch(1, 1)
        for i, key in enumerate(("Channels", "Light Levels", "Camera Gains", "PILO Noise Values",
                                 "Exposures", "EDR")):
            name = QLabel(key)
            context["light_names"][key] = name
            light_labels[key] = LightChannelValues()
            metrics.addWidget(name, i, 0)
            metrics.addWidget(light_labels[key], i, 1)
        light_labels["Channels"].set_rows([["CH1", "CH2", "CH3"]])
        layout.addLayout(metrics)
        layout.addStretch(1)
        grid.addWidget(group, row_index, column)

    def _add_overview_metric_form(self, layout, rows):
        form = QGridLayout()
        form.setContentsMargins(0, 6, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(3)
        form.setColumnStretch(1, 1)
        value_labels = []
        for row_index, (name, value) in enumerate(rows):
            name_label = QLabel(name)
            name_label.setStyleSheet("color: #4a4a4a; background: transparent;")
            value_label = QLabel(value)
            value_label.setStyleSheet("color: #111111; background: transparent;")
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addWidget(name_label, row_index, 0, Qt.AlignLeft | Qt.AlignVCenter)
            form.addWidget(value_label, row_index, 1, Qt.AlignLeft | Qt.AlignVCenter)
            value_labels.append(value_label)
        layout.addLayout(form)
        return value_labels

    def _add_care_areas_group(self, grid: QGridLayout, row_index: int, column: int):
        group = QFrame()
        context = self._building_test_context
        context["groups"]["Care Areas"] = group
        if context["index"] == 0:
            self.recipe_overview_groups["Care Areas"] = group
        group.setMinimumWidth(196)
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 8, 0)
        layout.setSpacing(2)
        title = self._overview_heading("Care Areas")
        layout.addWidget(title)
        preview = CareAreasPreview(
            zoom_callback=lambda index=context["index"]: self.open_care_area_zoom(index)
        )
        context["care_preview"] = preview
        preview.setToolTip("Olive = Care Area, gray = Don't Care Area. Click the magnifier to enlarge.")
        self.overview_care_previews.append(preview)
        layout.addWidget(preview, alignment=Qt.AlignLeft | Qt.AlignTop)
        border_label, group_count_label = self._add_overview_metric_form(
            layout,
            [("CA Border", "10.00 μm × 5.00 μm"), ("Group Count", "5")],
        )
        context["care_area_border"] = border_label
        context["care_area_group_count"] = group_count_label
        layout.addStretch(1)
        grid.addWidget(group, row_index, column)

    def _add_sample_plan_group(self, grid: QGridLayout, row_index: int, column: int):
        group = QFrame()
        context = self._building_test_context
        context["groups"]["Sample Plan"] = group
        if context["index"] == 0:
            self.recipe_overview_groups["Sample Plan"] = group
        group.setMinimumWidth(230)
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, False)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 8, 0)
        layout.setSpacing(2)
        title = self._overview_heading("Sample Plan")
        layout.addWidget(title)
        preview = SamplePlanPreview(zoom_callback=title.callback)
        context["sample_plan_preview"] = preview
        preview.setToolTip("Click the magnifier to open Sample Plan in Tests")
        layout.addWidget(preview, alignment=Qt.AlignLeft | Qt.AlignTop)
        sample_label, dies_label = self._add_overview_metric_form(
            layout,
            [("Inspection Type", "Full Die"), ("Total Inspectable Dies", "4180")],
        )
        context["sample_plan_label"] = sample_label
        context["sample_plan_dies"] = dies_label
        layout.addStretch(1)
        grid.addWidget(group, row_index, column)

    def _add_group(
        self,
        grid: QGridLayout,
        column: int,
        title: str,
        rows: List[Tuple[str, str]],
        *,
        with_status: bool = False,
    ):
        group = QFrame()
        self.recipe_overview_groups[title] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, title not in {"Load/Save Status", "Design Files"})
        if title == "Wafer Properties":
            group.setMinimumWidth(168)
        elif title == "Die Layout":
            group.setMinimumWidth(132)
        elif title == "Inspection Properties":
            group.setMinimumWidth(148)
        elif title == "Creation Properties":
            group.setMinimumWidth(196)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 0, 10, 0)
        layout.setSpacing(3)

        header = QHBoxLayout()
        display = "Custom Files" if title == "Design Files" else None
        title_label = self._overview_heading(title, display)
        header.addWidget(title_label)
        if with_status:
            status_dot = StatusDot()
            self.overview_status_dots[title] = status_dot
            header.addWidget(status_dot)
        header.addStretch(1)
        layout.addLayout(header)
        content_layout = layout
        if title == "Load/Save Status":
            content_row = QHBoxLayout()
            content_row.setContentsMargins(0, 4, 0, 0)
            content_row.setSpacing(8)
            content_host = QWidget()
            content_layout = QVBoxLayout(content_host)
            content_layout.setContentsMargins(0, 0, 0, 0)
            content_layout.setSpacing(3)
            content_row.addWidget(content_host, 1)
            self.load_save_status_scroll = EmptyScrollTrack()
            content_row.addWidget(self.load_save_status_scroll)
            layout.addLayout(content_row, 1)
            self.load_save_status_combo = QComboBox()
            self.load_save_status_combo.addItems(["Incomplete", "Valid", "Nonoptimal", "Invalid"])
            self.load_save_status_combo.setFixedWidth(148)
            self.load_save_status_combo.setToolTip("Load/Save Status")
            content_layout.addWidget(self.load_save_status_combo)

        for label, value in rows:
            row = QHBoxLayout()
            row.setSpacing(8)
            row_holder = QWidget()
            row_holder.setLayout(row)
            name = QLabel(label)
            name.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            if title == "Inspection Properties":
                name_width = 78
            elif title == "Creation Properties":
                name_width = 112
            elif title == "Wafer Properties":
                name_width = 118
                name.setWordWrap(True)
                name.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            elif title in {"Die Layout", "Design Files"}:
                name_width = 72
            else:
                name_width = 94
            name.setFixedWidth(name_width)
            val = (
                ActionLabel(value, lambda: self.show_recipe_history())
                if label == "History Log"
                else QLabel(value)
            )
            val.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            val.setMinimumWidth(0)
            val.setAlignment(Qt.AlignLeft | (Qt.AlignTop if title == "Wafer Properties" else Qt.AlignVCenter))
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if label == "History Log":
                name.setText("")
                name.setFixedWidth(0)
                name.setMinimumWidth(0)
                icon = _HistoryLogIcon(lambda: self.show_recipe_history())
                row.insertWidget(0, icon)
                val.setText("History Log")
                val.setStyleSheet("text-decoration: underline;")
                val.setToolTip(
                    "Open Recipe History Log: version, date, tool ID, software version, "
                    "optics type/subtype, user, event, and comment."
                )
                self.overview_action_labels["History Log"] = val
            if label == "Validation Status":
                name.setText("")
                name.setFixedWidth(0)
                name.setMinimumWidth(0)
                row.setSpacing(0)
                row.setContentsMargins(0, 0, 0, 0)
                val.setMinimumWidth(0)
                val.setWordWrap(True)
                val.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                row_holder.hide()
            self._remember_recipe_overview_label(title, label, val)
            if label:
                self.recipe_overview_rows[label] = row_holder
            row.addWidget(name)
            row.addWidget(val)
            content_layout.addWidget(row_holder)

        content_layout.addStretch(1)
        grid.addWidget(group, 0, column)

    def _add_alignment_group(self, grid: QGridLayout, column: int):
        group = QFrame()
        self.recipe_overview_groups["Alignment"] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        group.setMinimumWidth(92)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        layout.setSpacing(3)

        header = QHBoxLayout()
        title = self._overview_heading("Alignment")
        header.addWidget(title)
        status_dot = StatusDot()
        self.overview_status_dots["Alignment"] = status_dot
        header.addWidget(status_dot)
        header.addStretch(1)
        layout.addLayout(header)

        self.alignment_overview_labels = {}
        self.alignment_angle_labels = {}
        self.alignment_detail_widgets = []
        self.extra_alignment_sections = {}
        for angle in (180, 90, 0, 270):
            section = layout
            if angle in (0, 270):
                container = QWidget()
                self.extra_alignment_sections[angle] = container
                section = QVBoxLayout(container)
                section.setContentsMargins(0, 0, 0, 0)
                section.setSpacing(3)
                layout.addWidget(container)
            angle_label = QLabel(f"Type at {angle}°")
            angle_label.setStyleSheet("font-weight: 600;")
            section.addWidget(angle_label)
            self.alignment_angle_labels[angle] = angle_label
            self.alignment_detail_widgets.append(angle_label)
            for field in ("Type", "DF Scores", "Uniqueness", "Sharpness", "Features"):
                row = QHBoxLayout()
                row.setSpacing(5)
                holder = QWidget()
                holder.setLayout(row)
                name = QLabel(field)
                name.setMinimumWidth(72)
                value = QLabel("-")
                value.setTextInteractionFlags(Qt.TextSelectableByMouse)
                row.addWidget(name)
                row.addWidget(value, 1)
                section.addWidget(holder)
                self.alignment_detail_widgets.append(holder)
                self.alignment_overview_labels[(angle, field)] = value
            if angle == 180:
                layout.addSpacing(8)
        layout.addStretch(1)
        grid.addWidget(group, 0, column)

    def _mini_table(self, title: str, header_row: List[str], rows: List[Tuple[str, str]]) -> QWidget:
        table = QWidget()
        layout = QVBoxLayout(table)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        if title:
            label = QLabel(title)
            label.setStyleSheet("font-weight: 600;")
            layout.addWidget(label)
        header = QLabel("    ".join(header_row))
        header.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(header)
        for name, value in rows:
            row = QHBoxLayout()
            row.setSpacing(5)
            name_label = QLabel(name)
            name_label.setMinimumWidth(70)
            name_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            value_label = QLabel(value)
            value_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            row.addWidget(name_label)
            row.addWidget(value_label)
            layout.addLayout(row)
        return table

    def _add_registration_sites_group(self, grid: QGridLayout, column: int):
        group = QFrame()
        self.recipe_overview_groups["Registration Sites"] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        group.setMinimumWidth(108)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        layout.setSpacing(5)
        title = self._overview_heading("Registration Sites")
        layout.addWidget(title)
        layout.addStretch(1)
        self.registration_site_overview_labels = []
        self.registration_site_rows = []
        for label, value in [
            ("Defined Sites", "None at 180"),
            ("Defined Sites", "None at 90"),
        ]:
            row = QHBoxLayout()
            row.setSpacing(5)
            holder = QWidget()
            holder.setLayout(row)
            name = QLabel(label)
            name.setMinimumWidth(76)
            name.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            value_label = QLabel(value)
            self.registration_site_overview_labels.append(value_label)
            value_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            row.addWidget(name)
            row.addWidget(value_label)
            layout.addWidget(holder)
            self.registration_site_rows.append(holder)
        grid.addWidget(group, 0, column)

    def _add_die_corner_group(self, grid: QGridLayout, column: int):
        group = QFrame()
        self.recipe_overview_groups["Die Corner"] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        group.setMinimumWidth(90)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        title = self._overview_heading("Die Corner")
        layout.addWidget(title)
        self.die_corner_map = DieCornerMap()
        self.die_corner_map.zoom_callback = self.open_die_corner_zoom
        self.die_corner_map.setToolTip("Click to view enlarged die corner image")
        layout.addWidget(self.die_corner_map, alignment=Qt.AlignLeft)
        layout.addStretch(1)
        grid.addWidget(group, 0, column)

    def _remember_recipe_overview_label(self, title: str, label: str, value_label: QLabel):
        if not label:
            return
        if title == "Inspection Properties":
            self.recipe_property_labels[label] = value_label
        elif title == "Creation Properties":
            self.creation_property_labels[label] = value_label
        elif title == "Load/Save Status":
            self.load_save_status_labels[label] = value_label
        elif title == "Wafer Properties":
            self.wafer_property_labels[label] = value_label
        elif title == "Die Layout":
            self.die_layout_labels[label] = value_label
        elif title == "Design Files":
            self.design_file_labels[label] = value_label

    def _add_empty_status_group(self, grid: QGridLayout, column: int, title: str):
        group = QFrame()
        self.recipe_overview_groups[title] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, True)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(6, 0, 12, 0)
        header = QHBoxLayout()
        label = QLabel(title)
        label.setProperty("heading", True)
        header.addWidget(label)
        header.addWidget(StatusDot())
        header.addStretch(1)
        layout.addLayout(header)
        layout.addStretch(1)
        grid.addWidget(group, 0, column)

    def _add_wafer_map_group(self, grid: QGridLayout, column: int):
        group = QFrame()
        self.recipe_overview_groups["Wafer Map"] = group
        group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._set_overview_divider(group, False)
        group.setMinimumWidth(150)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 0, 4, 0)
        header = QHBoxLayout()
        title = self._overview_heading("Wafer Map")
        header.addWidget(title)
        status_dot = StatusDot()
        self.overview_status_dots["Wafer Map"] = status_dot
        header.addWidget(status_dot)
        header.addStretch(1)
        layout.addLayout(header)
        self.overview_wafer_map = OverviewWaferMap()
        self.overview_wafer_map.zoom_callback = self.open_wafer_map_zoom
        self.overview_wafer_map.setToolTip("Click to view enlarged wafer map image")
        layout.addWidget(self.overview_wafer_map, alignment=Qt.AlignHCenter)
        layout.addStretch(1)
        grid.addWidget(group, 0, column)

    def _build_statusbar(self):
        status = QStatusBar()
        self.setStatusBar(status)
        status.setSizeGripEnabled(False)
        status.setStyleSheet("QStatusBar { background: #d8d5cc; } QStatusBar::item { border: none; }")

        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(8, 1, 10, 1)
        row.setSpacing(8)

        help_label = QLabel("For Help, press F1")
        help_label.setStyleSheet("background: transparent; border: none; color: #111111;")
        row.addWidget(help_label)

        rule = QFrame()
        rule.setFixedWidth(1)
        rule.setStyleSheet("background: #8a867e; border: none;")
        row.addWidget(rule)

        self.inspection_status_label = QLabel("Inspection: New    Device: -    Step: -")
        self.inspection_status_label.setAlignment(Qt.AlignCenter)
        self.inspection_status_label.setMinimumWidth(320)
        self.inspection_status_label.setToolTip("Inspection name / Device ID / Step ID")
        self.inspection_status_label.setStyleSheet(
            "background: #eceae3; color: #111111;"
            "border-top: 1px solid #7d796f; border-left: 1px solid #7d796f;"
            "border-right: 1px solid #ffffff; border-bottom: 1px solid #ffffff;"
            "padding: 1px 12px;"
        )
        row.addWidget(self.inspection_status_label, 1)
        self.attached_lot_label = QLabel()
        self.attached_lot_label.setTextFormat(Qt.PlainText)
        self.attached_lot_label.setStyleSheet(self.inspection_status_label.styleSheet())
        self.attached_lot_label.setMaximumWidth(300)
        self.attached_lot_label.hide()
        row.addWidget(self.attached_lot_label)

        self.wafer_status_symbol = QLabel()
        self.wafer_status_symbol.setFixedSize(24, 24)
        self.secs_status_symbol = QLabel()
        self.secs_status_symbol.setFixedSize(24, 24)
        self.ilink_status_symbol = QLabel()
        self.ilink_status_symbol.setFixedSize(24, 24)
        for symbol in (self.wafer_status_symbol, self.secs_status_symbol, self.ilink_status_symbol):
            symbol.setAlignment(Qt.AlignCenter)
            row.addWidget(symbol)

        num_lock = QLabel("NUM")
        num_lock.setAlignment(Qt.AlignCenter)
        num_lock.setStyleSheet(
            "background: transparent; border: none; border-left: 1px solid #8a867e;"
            "padding-left: 8px; color: #111111;"
        )
        row.addWidget(num_lock)
        status.addPermanentWidget(holder, 1)

        self.wafer_status_label = QLabel(status)
        self.wafer_status_label.hide()
        self.secs_status_label = QLabel(status)
        self.secs_status_label.hide()
        self.ilink_status_label = QLabel(status)
        self.ilink_status_label.hide()
        self.dbb_status_label = QLabel("DBB ACTIVE", status)
        self.dbb_status_label.hide()
        self._refresh_wafer_status()
        self._refresh_communication_status()
        self._refresh_alarm_alert_state()

    def _status_symbol_pixmap(self, kind: str, state: str) -> QPixmap:
        if kind == "wafer":
            return self._wafer_status_pixmap(state)
        if kind == "secs":
            return self._secs_status_pixmap(state)
        return self._ilink_status_pixmap(state)

    def _wafer_orientation(self) -> tuple[int, str]:
        try:
            degrees = int(str(self.wafer_runtime_state.get("required_orientation") or "180").split()[0])
        except ValueError:
            degrees = 180
        names = {0: "up", 90: "right", 180: "down", 270: "left"}
        return degrees % 360, names.get(degrees % 360, f"{degrees} deg")

    def _wafer_status_pixmap(self, state: str) -> QPixmap:
        pixmap = QPixmap(22, 22)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        if state == "empty":
            painter.setPen(QPen(QColor("#8a8a8a"), 1.4))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(3, 3, 16, 16)
            painter.end()
            return pixmap
        orientation, _name = self._wafer_orientation()
        painter.setPen(QPen(QColor("#1d7a28"), 1))
        painter.setBrush(QColor("#3ad63a"))
        painter.drawPath(wafer_disk_with_notch(2, 2, 18, orientation))
        if state == "aligned":
            painter.setPen(QPen(QColor("#f4fff4"), 1.6))
            painter.drawLine(6, 9, 16, 9)
            painter.drawLine(6, 13, 16, 13)
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#143018"))
            painter.drawEllipse(9, 9, 4, 4)
        painter.end()
        return pixmap

    def _secs_hook_path(self) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(4, 2)
        path.lineTo(16, 2)
        path.lineTo(16, 10)
        path.lineTo(10, 10)
        path.lineTo(10, 6)
        path.lineTo(7, 6)
        path.lineTo(7, 15)
        path.lineTo(4, 15)
        path.closeSubpath()
        head = QPainterPath()
        head.moveTo(2, 14)
        head.lineTo(9, 14)
        head.lineTo(5.5, 19)
        head.closeSubpath()
        path.addPath(head)
        return path

    def _secs_status_pixmap(self, state: str) -> QPixmap:
        pixmap = QPixmap(22, 22)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        green = QColor("#1f9a32")
        if state == "remote":
            painter.setPen(QPen(QColor("#146622"), 1))
            painter.setBrush(green)
            painter.drawPath(self._secs_hook_path())
        elif state == "local":
            painter.setPen(QPen(green, 1.6))
            painter.setBrush(QColor("#ffffff"))
            painter.drawPath(self._secs_hook_path())
        elif state == "offline":
            painter.setPen(QPen(QColor("#6d6a62"), 1.6))
            painter.setBrush(QColor("#ffffff"))
            painter.drawPath(self._secs_hook_path())
        elif state == "disabled":
            painter.setPen(QPen(QColor("#1d3f86"), 1))
            painter.setBrush(QColor("#2f5fbf"))
            painter.drawPath(self._secs_hook_path())
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#e10600"), 2))
            painter.drawEllipse(2, 2, 18, 18)
            painter.drawLine(4, 18, 18, 4)
        else:
            painter.setPen(QPen(QColor("#e10600"), 2))
            painter.drawLine(2, 3, 2, 18)
            painter.drawLine(19, 3, 19, 18)
            painter.setPen(QPen(QColor("#146622"), 1))
            painter.setBrush(green)
            painter.drawRect(5, 4, 4, 13)
            painter.drawRect(12, 4, 4, 8)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#e10600"))
            painter.drawRect(10, 8, 2, 5)
        painter.end()
        return pixmap

    def _ilink_frame(self, painter: QPainter, fill: QColor, border: QColor):
        painter.setPen(QPen(border, 1.6))
        painter.setBrush(fill)
        painter.drawRect(3, 3, 16, 16)

    def _ilink_arrow_path(self) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(5.7, 14.1)
        path.lineTo(10.5, 9.3)
        path.lineTo(9.3, 8.1)
        path.lineTo(16.4, 5.6)
        path.lineTo(13.9, 12.7)
        path.lineTo(12.7, 11.5)
        path.lineTo(7.9, 16.3)
        path.closeSubpath()
        return path

    def _ilink_arrow(self, painter: QPainter, color: QColor, filled: bool):
        painter.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
        painter.setBrush(color if filled else Qt.NoBrush)
        painter.drawPath(self._ilink_arrow_path())

    def _ilink_status_pixmap(self, state: str) -> QPixmap:
        pixmap = QPixmap(22, 22)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        green = QColor("#1f9a32")
        gray = QColor("#d5d5d5")
        if state == "ready":
            self._ilink_frame(painter, gray, green)
            self._ilink_arrow(painter, green, False)
        elif state == "progress":
            self._ilink_frame(painter, gray, green)
            self._ilink_arrow(painter, green, True)
        elif state == "warning":
            self._ilink_frame(painter, gray, green)
            arrow = self._ilink_arrow_path()
            painter.save()
            painter.setClipPath(arrow)
            painter.setPen(Qt.NoPen)
            painter.setBrush(green)
            painter.drawRect(0, 0, 22, 22)
            painter.setBrush(QColor("#e0b000"))
            painter.drawRect(8, 0, 14, 12)
            painter.setBrush(QColor("#e10600"))
            painter.drawRect(12, 0, 10, 8)
            painter.restore()
        elif state == "shutdown":
            self._ilink_frame(painter, QColor("#e8e8e8"), QColor("#6a6a6a"))
            self._ilink_arrow(painter, QColor("#2f5fbf"), True)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#e10600"), 2))
            painter.drawEllipse(2, 2, 18, 18)
            painter.drawLine(4, 18, 18, 4)
        else:
            self._ilink_frame(painter, gray, QColor("#6a6a6a"))
            painter.setPen(Qt.NoPen)
            painter.setBrush(green)
            lower = QPainterPath()
            lower.moveTo(4, 12)
            lower.lineTo(4, 18)
            lower.lineTo(10, 18)
            lower.closeSubpath()
            painter.drawPath(lower)
            painter.setBrush(QColor("#d24a4a"))
            upper = QPainterPath()
            upper.moveTo(12, 4)
            upper.lineTo(18, 4)
            upper.lineTo(18, 10)
            upper.closeSubpath()
            painter.drawPath(upper)
            painter.setPen(QPen(QColor("#e10600"), 1.6))
            painter.drawLine(9, 13, 13, 9)
        painter.end()
        return pixmap

    def open_setup_menu(self):
        """Main Menu Set Up opens the Set Up menu. Select Inspection opens a recipe."""
        return self._navigate_to("setup")

    def open_inspection_recipe(self):
        dialog = OpenInspectionRecipeDialog(
            self,
            recipe_store=self.recipe_store,
            wafer_state=self.wafer_runtime_state,
            recipe=self.current_recipe,
        )
        dialog.setWindowModality(Qt.ApplicationModal)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self._apply_selected_inspection(dialog)
        self._sync_left_nav_selection()
        return dialog

    def _apply_selected_inspection(self, dialog):
        if dialog.selected_recipe:
            recipe = prepare_loaded_recipe(dialog.selected_recipe)
            recipe["dirty"] = False
            self._recipe_loaded_from_library = True
            self._reset_wafer_alignment(recipe)
            self._reset_toolbar_optics(recipe)
            self._set_current_recipe(recipe, message=f"Loaded recipe {recipe['inspection']}")

    def _reset_wafer_alignment(self, recipe):
        active_orientation = recipe.get(
            "active_setup_orientation",
            self._orientation_degrees(
                (recipe.get("wafer_properties") or {}).get(
                    "orientation", "Down (180 deg.)"
                )
            ),
        )
        self.wafer_runtime_state["required_orientation"] = str(
            self._orientation_degrees(active_orientation)
        )
        self.wafer_runtime_state["wafer_aligned"] = False
        source_port = self.wafer_runtime_state.get("wafer_source_port")
        source_slot = self.wafer_runtime_state.get("wafer_source_slot")
        slot_states = self.wafer_runtime_state.get("slot_states") or {}
        port_slots = slot_states.get(source_port)
        if port_slots is None:
            port_slots = slot_states.get(str(source_port), {})
        if source_slot is not None and port_slots.get(source_slot) == "Aligned":
            port_slots[source_slot] = "Loaded"
        elif source_slot is not None and port_slots.get(str(source_slot)) == "Aligned":
            port_slots[str(source_slot)] = "Loaded"

    def _reset_new_inspection(self, recipe):
        from .modules import stage_link

        # Discard cached editors before evaluating readiness for the new recipe.
        handling = getattr(self, "_wafer_handling_dialog", None)
        if handling is not None:
            if not handling.close():
                return False
            self._sync_live_wafer_handling()
            self._wafer_handling_dialog = None
        self._recipe_loaded_from_library = False
        self._reset_wafer_alignment(recipe)
        self.selected_test_index = 0
        self.alignment_context_active = False
        self._single_run_summary = None
        self._queue_run_summary = None
        self._set_lot_summary_checked(False)
        summary = getattr(self, "setup_run_lot_summary", None)
        if summary is not None:
            summary.hide()

        # Alignment can open its own camera separate from the toolbar camera.
        cameras = [view for view in self.findChildren(ImageDisplayWindow) if not view.embedded]
        camera_geometry = None
        for camera in cameras:
            camera.stage_position_changed = None
            camera.cycle_timer.stop()
            if camera.isVisible():
                camera_geometry = camera.geometry()
            camera.hide()
            camera.deleteLater()
        self.image_display_window = None

        for key, page in list(self.workspace_pages.items()):
            if isinstance(page, QDialog):
                self.workspace_pages.pop(key)
                self.workspace_stack.removeWidget(page)
                page.deleteLater()

        self._reset_toolbar_optics(recipe)
        self._apply_new_recipe_laser_default(recipe)
        self._set_current_recipe(recipe, message="Inspection: New")
        self._navigation_history = ["home", "setup"]
        self._navigation_index = 1
        self._navigate_to("setup", record=False)
        self._refresh_wafer_status()
        stage_link.set_wafer_diameter_um(self._wafer_diameter_mm() * 1000)
        stage_link.publish(0.0, 0.0, force=True)
        if camera_geometry is not None:
            self.open_image_display()
            self.image_display_window.setGeometry(camera_geometry)
        return True

    def _has_loaded_recipe(self, recipe=None):
        recipe = recipe or self.current_recipe
        recipe_id = recipe.get("id", "")
        return bool(recipe_id and self.recipe_store.get_recipe(recipe_id) is not None)

    def _should_confirm_discard_inspection(self) -> bool:
        recipe = self.current_recipe or {}
        if self._has_loaded_recipe(recipe):
            return bool(recipe.get("dirty"))
        if recipe.get("inspection") not in {None, "", "New"}:
            return True
        return bool(recipe.get("tests") or recipe.get("components"))

    def new_inspection(self, checked: bool = False):
        if self._should_confirm_discard_inspection():
            answer = QMessageBox.question(
                self,
                "New Inspection",
                "The current inspection contains unsaved changes. Create a new inspection?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return False
        prompt = QMessageBox(self)
        prompt.setIcon(QMessageBox.Question)
        prompt.setWindowTitle("New Inspection")
        prompt.setText("Create a new inspection?")
        prompt.setInformativeText("The default inspection parameter file will be loaded.")
        prompt.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        prompt.setDefaultButton(QMessageBox.Ok)
        prompt_result = prompt.exec() if hasattr(prompt, "exec") else prompt.exec_()
        if prompt_result != QMessageBox.Ok:
            return False
        if not self._reset_new_inspection(self.recipe_store.new_recipe()):
            return False
        self.statusBar().showMessage("Inspection: New")
        return True

    def _confirm_recipe_destination(self, target):
        key = recipe_key(target)
        existing = next((item for item in self.recipe_store.list_recipes() if recipe_key(item) == key), None)
        folder = recipe_folder_for(target, self.recipe_store.recipes_root)
        if existing is None and not folder.exists():
            return True, None
        overwrite = OverwriteConfirmationDialog(self, target=target)
        result = overwrite.exec() if hasattr(overwrite, "exec") else overwrite.exec_()
        return result == QDialog.Accepted, existing["id"] if existing else None

    def save_inspection(self, checked: bool = False, *, save_copy: bool = False):
        source = dict(self.current_recipe)
        dialog = SaveInspectionDialog(
            source,
            save_copy=save_copy,
            recipe_store=self.recipe_store,
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.recipe_values:
            return False
        confirmed, overwrite_recipe_id = self._confirm_recipe_destination(dialog.recipe_values)
        if not confirmed:
            return False
        if isinstance(getattr(dialog, "context_save_source", None), dict):
            source = dialog.context_save_source
        self._apply_save_inspection(
            dialog,
            source=source,
            save_copy=save_copy,
            overwrite_recipe_id=overwrite_recipe_id,
        )
        return True

    def _apply_save_inspection(
        self,
        dialog,
        *,
        source,
        save_copy,
        overwrite_recipe_id=None,
    ):
        if not dialog.recipe_values:
            return
        # Saving to a different device, step or name must keep the original library entry.
        stored = self.recipe_store.get_recipe(source.get("id"))
        recipe = deepcopy(source)
        new_destination = stored and recipe_key(stored) != recipe_key(dialog.recipe_values)
        if save_copy or new_destination:
            recipe.pop("id", None)
            recipe.pop("date_created", None)
            recipe["recent"] = True
        if overwrite_recipe_id is not None:
            recipe["id"] = overwrite_recipe_id
            existing = self.recipe_store.get_recipe(overwrite_recipe_id)
            if existing:
                recipe["date_created"] = existing["date_created"]
        recipe.update(dialog.recipe_values)
        recipe["path"] = str(recipe_folder_for(recipe, self.recipe_store.recipes_root))
        if recipe.get("status") == "Incomplete" and recipe.get("inspection") != "New":
            recipe["state"] = recipe.get("state") or "Recipe setup is incomplete."
        try:
            saved = self.recipe_store.save_recipe(
                recipe,
                event="Save Inspection As" if save_copy else "Save Inspection",
                detail=recipe.get("comments", ""),
            )
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Save Inspection", f"Could not save inspection.\n{error}")
            return
        self._set_current_recipe(saved, message=f"Saved inspection {saved['inspection']}")

    def open_recipe_generation(self):
        dialog = RecipeGenerationDialog(bool(self.current_recipe), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            self._sync_left_nav_selection()
            return False
        self._apply_recipe_generation_action(dialog)
        self._sync_left_nav_selection()
        return False

    def _apply_recipe_generation_action(self, dialog):
        action = dialog.action
        if action == "new":
            self.new_inspection()
        elif action == "copy":
            self.save_inspection(save_copy=True)
        elif action == "derivative":
            self.create_derivative_inspection()
        elif action == "import":
            self.import_recipe()
        elif action == "extract":
            self.extract_components()
        elif action == "insert":
            self.insert_components()
        elif action == "history":
            self.show_recipe_history()

    def _xp_offline_state(self):
        return normalized_xp_state(self.recipe_store.get_preferences().get("xp_offline"))

    def _save_xp_offline_state(self, state, detail="XP Offline Setup updated"):
        normalized = normalized_xp_state(state)
        self.recipe_store.update_preferences({"xp_offline": normalized})
        self.recipe_store.record_utility_event("XP Offline Setup", detail)
        return normalized

    def open_registration_site_library(self):
        dialog = RegistrationSiteLibraryDialog(self.current_recipe, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_recipe:
            self._set_current_recipe(dialog.result_recipe, message="Registration site library updated; save required")
        return False

    def open_xp_recipe_generation(self):
        state = self._xp_offline_state()
        if not state["offline_setup_enabled"]:
            QMessageBox.information(self, "XP Offline Setup", "Enable XP Offline Setup before using Recipe Generation.")
            self._sync_left_nav_selection()
            return False
        dialog = XPRecipeGeneratorDialog(self.recipe_store, self.current_recipe, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.generated_recipes:
            self._save_xp_offline_state(state, f"Generated {len(dialog.generated_recipes)} AutoLearn-Ready recipe(s)")
            self.statusBar().showMessage(f"Generated {len(dialog.generated_recipes)} AutoLearn-Ready recipe(s)", 7000)
        self._sync_left_nav_selection()
        return False

    def open_manual_assist(self):
        dialog = ManualAssistDialog(self._xp_offline_state(), self.current_recipe, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        self._save_xp_offline_state(dialog.result_state, "Manual Assist configuration updated")
        if dialog.result_recipe:
            self._set_current_recipe(dialog.result_recipe, message=dialog.result_recipe.get("state", "AutoLearn state updated"))

    def open_rds_manager(self):
        dialog = RDSManagerDialog(self.recipe_store, self.current_recipe, self._xp_offline_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            events = len(dialog.result_state.get("distribution_events", []))
            self._save_xp_offline_state(dialog.result_state, f"RDS updated; {events} distribution event(s)")
            self.statusBar().showMessage("RDS version and distribution records saved (simulated)", 6000)

    def open_recipe_comparator(self):
        state = self._xp_offline_state()
        dialog = RecipeComparatorDialog(self.recipe_store.list_recipes(), state.get("rds_versions", []), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            for recipe in dialog.result_recipes:
                self.recipe_store.save_recipe(recipe, event="Recipe Comparator Save")
            self.statusBar().showMessage(f"Recipe Comparator saved {len(dialog.result_recipes)} recipe(s)", 6000)

    def open_gds2ca_converter(self):
        dialog = GDS2CAConverterDialog(self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.result_component:
            return
        updated = deepcopy(self.current_recipe)
        updated.setdefault("gds2ca_components", []).append(deepcopy(dialog.result_component))
        if updated.get("tests"):
            try:
                updated = apply_component_to_recipe(updated, dialog.result_component)
            except ValueError as error:
                QMessageBox.warning(self, "Import GDS2CA Component", str(error))
                return
        updated["dirty"] = True
        self._set_current_recipe(updated, message="GDS2CA Care Area component generated and imported; save required")

    def open_cag_editor(self):
        groups = []
        seen = set()
        for test in self.current_recipe.get("tests", []):
            for group in (test.get("care_areas") or {}).get("groups", []):
                key = (group.get("name"), group.get("cag_code"))
                if key not in seen:
                    seen.add(key); groups.append(deepcopy(group))
        if not groups:
            QMessageBox.information(self, "CAG Editor", "No Care Area groups are available in the current recipe.")
            return
        dialog = CAGEditorDialog(groups, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_groups is None:
            return
        mapping = {group.get("name"): group.get("cag_code") for group in dialog.result_groups}
        updated = deepcopy(self.current_recipe)
        for test in updated.get("tests", []):
            for group in (test.get("care_areas") or {}).get("groups", []):
                if group.get("name") in mapping: group["cag_code"] = mapping[group.get("name")]
        updated["dirty"] = True
        self._set_current_recipe(updated, message="CAG Codes updated; save required")

    def create_derivative_inspection(self):
        source = dict(self.current_recipe)
        dialog = SaveInspectionDialog(
            source,
            derivative=True,
            recipe_store=self.recipe_store,
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.recipe_values:
            return
        confirmed, existing_id = self._confirm_recipe_destination(dialog.recipe_values)
        if not confirmed:
            return
        recipe = self.recipe_store.duplicate_recipe(
            source,
            dialog.recipe_values["inspection"],
            derivative=True,
        )
        if existing_id:
            recipe["id"] = existing_id
        recipe.update(dialog.recipe_values)
        recipe["path"] = str(
            self.recipe_store.path.parent
            / "Recipes"
            / recipe["device"]
            / recipe["step"]
            / recipe["inspection"]
        )
        saved = self.recipe_store.save_recipe(recipe, event="Create Derivative")
        self._set_current_recipe(saved, message=f"Created derivative inspection {saved['inspection']}")
        QMessageBox.information(
            self,
            "Derivative Inspection",
            "Reselect the first alignment site or die origin before running this derivative inspection.",
        )

    def import_recipe(self):
        chooser = ImportRecipeSourceDialog(self)
        chosen = chooser.exec() if hasattr(chooser, "exec") else chooser.exec_()
        if chosen != QDialog.Accepted or not chooser.selected:
            return
        source = chooser.selected
        if source["kind"] == "simulator":
            if not self._import_simulator_recipe(Path(source["path"])):
                return
        elif source["kind"] == "brightfield":
            dialog = RecipeImportDialog(
                self,
                device=source["device"],
                layer=source["step"],
                recipe=source["inspection"],
            )
            result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if result != QDialog.Accepted or not dialog.result_values:
                return
            values = dialog.result_values
            self._save_imported_recipe(values)
            QMessageBox.warning(
                self,
                "Puma Recipe Import",
                "The Brightfield recipe has been translated for this Puma 9980.\n\n"
                "Click OK to return to the Setup menu, then continue with Loading Wafers.",
            )
        else:
            values = {
                "inspection": source["inspection"],
                "device": source["device"],
                "step": source["step"],
                "source_tool": source["source_tool"],
                "kind": "puma",
                "components": {
                    name: {"imported": True}
                    for name in (
                        "Registration",
                        "Wafer layout",
                        "Data Analysis",
                        "Lot Plan",
                        "Test Data",
                        "Care Areas",
                        "Sample Plan",
                    )
                },
            }
            self._save_imported_recipe(values)
            QMessageBox.information(
                self,
                "Recipe Translation",
                "The recipe was created on another tool and has been translated to work on this machine.",
            )
        self._navigate_to("setup")

    def _import_simulator_recipe(self, path):
        """Bring across the test settings and portable image IDs, never the source path or ID."""
        try:
            recipe = json.loads(path.read_text(encoding="utf-8-sig"))
            if (not isinstance(recipe, dict)
                    or not all(isinstance(recipe.get(k), str) and recipe[k].strip()
                               for k in ("device", "step", "inspection"))
                    or not isinstance(recipe.get("tests"), list)
                    or not all(isinstance(test, dict) for test in recipe["tests"])):
                raise ValueError("Select recipe.json from a simulator recipe folder.")
            recipe.pop("id", None)
            recipe.pop("path", None)
            recipe = prepare_loaded_recipe(recipe)
            confirmed, existing_id = self._confirm_recipe_destination(recipe)
            if not confirmed:
                return False
            if existing_id:
                recipe["id"] = existing_id
            saved = self.recipe_store.save_recipe(recipe, event="Import Recipe")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
            QMessageBox.warning(self, "Import Recipe", f"Could not import simulator recipe.\n{error}")
            return False
        self._discard_geometry_pages(include_map=True)
        self._recipe_loaded_from_library = True
        self._reset_wafer_alignment(saved)
        self._reset_toolbar_optics(saved)
        self._set_current_recipe(saved, message=f"Imported recipe {saved['inspection']}")
        return True

    def _save_imported_recipe(self, values):
        selected = values.get("components") or {}
        recipe = self.recipe_store.new_recipe()
        recipe["inspection"] = values["inspection"]
        recipe["device"] = values["device"]
        recipe["step"] = values["step"]
        recipe["recipe_type"] = "Imported"
        recipe["status"] = "Incomplete"
        recipe["source_tool"] = values.get("source_tool", "")
        recipe["imported_components"] = list(selected)
        if values.get("kind") == "brightfield":
            recipe["state"] = (
                "Brightfield recipe imported. Review the translated components before loading wafers."
            )
        else:
            recipe["state"] = (
                "The recipe was created on another tool and has been translated to work on this machine."
            )
        if "Registration" in selected or "Alignment" in selected:
            recipe["alignment"] = {"sites_defined": True, "imported": True, "mode": "DF", "status": "Incomplete"}
        if "Wafer layout" in selected or "Wafer Layout" in selected:
            recipe["wafer_map"] = {"die_pattern_defined": True, "imported": True, "status": "Incomplete"}
        if {"Registration", "Wafer layout", "Wafer Layout", "Alignment"}.intersection(selected):
            recipe.setdefault("wafer_map", {})["die_corner_adjustment_required"] = True
            recipe["state"] += " Adjust Die Corner before running."
        if "Data Analysis" in selected:
            recipe["data_analysis"] = {"imported": True}
        if "Lot Plan" in selected:
            recipe["lot_plan"] = {"imported": True, "assignments": []}
        if "Test Data" in selected:
            recipe["tests"] = [{
                "name": "Test 1",
                "mode": "Random",
                "status": "Incomplete",
                "imported": True,
                "care_areas": {"groups": [{"name": "R1"}]} if "Care Areas" in selected else {},
                "sample_plan": {"inspection_type": "Full Die", "imported": True} if "Sample Plan" in selected else {},
            }]
        recipe["path"] = str(
            self.recipe_store.path.parent
            / "Recipes"
            / recipe["device"]
            / recipe["step"]
            / recipe["inspection"]
        )
        saved = self.recipe_store.save_recipe(recipe, event="Import Recipe")
        self._discard_geometry_pages(include_map=True)
        self._set_current_recipe(saved, message=f"Imported recipe {saved['inspection']}")

    def extract_components(self):
        stored = self.recipe_store.get_recipe(self.current_recipe.get("id", ""))
        if stored is None or self.current_recipe.get("dirty"):
            answer = QMessageBox.question(
                self,
                "Extract Component",
                "The current inspection must be saved before components can be extracted.\n\n"
                "Save it now?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer != QMessageBox.Yes or not self.save_inspection():
                return
            stored = self.recipe_store.get_recipe(self.current_recipe.get("id", ""))
            if stored is None or self.current_recipe.get("dirty"):
                return
        dialog = ExtractComponentDialog(self.recipe_store, self.current_recipe, self)
        if not any(box.isEnabled() for box in dialog.checks):
            QMessageBox.warning(
                self,
                "Extract Component",
                "This saved recipe has no components that are valid for Run.",
            )
            return
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if dialog.extracted_filename:
            self.statusBar().showMessage(f"Extracted component file {dialog.extracted_filename}")

    def insert_components(self):
        dialog = InsertComponentDialog(self.recipe_store, self.current_recipe, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_recipe:
            if (dialog.result_recipe.get("wafer_map") or {}).get("die_corner_adjustment_required"):
                self._discard_geometry_pages(include_map=True)
                self._detach_defect_data_for_geometry_change(dialog.result_recipe)
                self._store_active_orientation_setup(dialog.result_recipe)
            elif dialog.result_recipe.get("tests") != self.current_recipe.get("tests"):
                self._discard_geometry_pages()
            self._set_current_recipe(dialog.result_recipe, message="Recipe components inserted; save required")

    def _discard_geometry_pages(self, *, include_map=False):
        # Old editors must not overwrite geometry after component replacement.
        for key, page in list(self.workspace_pages.items()):
            if isinstance(page, TestsSetupDialog) or (include_map and key in {"alignment", "wafer_map"}):
                self.workspace_pages.pop(key)
                self.workspace_stack.removeWidget(page)
                page.deleteLater()
                if self._active_route_key == key:
                    self._navigate_to("setup")

    def _open_required_corner(self):
        page = self._navigate_to("wafer_map")
        if isinstance(page, WaferMapSetupDialog):
            if page.corner_page is None:
                page._begin_corner_adjustment()
        return page

    def show_recipe_history(self, checked=False, *, recipe=None):
        target = self.current_recipe if recipe is None else recipe
        dialog = RecipeHistoryDialog(self.recipe_store, parent=self, recipe=target)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        return dialog

    def _select_recipe_history(self):
        picker = OpenInspectionRecipeDialog(
            self, recipe_store=self.recipe_store, show_wafer=False, selection_only=True,
        )
        result = picker.exec() if hasattr(picker, "exec") else picker.exec_()
        if result != QDialog.Accepted or not picker.selected_recipe:
            return None
        return self.show_recipe_history(recipe=picker.selected_recipe)

    def open_inspection_properties(self):
        dialog = InspectionPropertiesDialog(
            self.current_recipe,
            history_callback=self.show_recipe_history,
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.result_values:
            return False
        updated = dict(self.current_recipe)
        changed = any(updated.get(key) != value for key, value in dialog.result_values.items())
        updated.update(dialog.result_values)
        if changed:
            updated["dirty"] = True
            self._set_current_recipe(updated, message="Inspection properties updated; save required")
        return False

    def _set_current_recipe(self, recipe: dict, *, message: str = ""):
        self.current_recipe = dict(recipe)
        # Only clear an incomplete state that was caused by orientation setup itself.
        if recipe.get("orientation_setups") and recipe.get("test_setup_valid") and (
            recipe.get("status") == "Valid" or recipe.get("orientation_setup_pending")
        ):
            errors = orientation_setup_errors(recipe, recipe.get("tests", []))
            if errors:
                self.current_recipe.update(status="Incomplete", state=" ".join(errors), orientation_setup_pending=True)
            elif self.current_recipe.pop("orientation_setup_pending", False):
                self.current_recipe.update(status="Valid", state="Recipe is Valid")
        self._show_attached_lot(self.current_recipe.get("defect_data"))
        self._apply_recipe_to_overview(self.current_recipe)
        self._refresh_home_status()
        inspection_name = self.current_recipe.get("inspection") or "New"
        device_name = self.current_recipe.get("device") or "-"
        step_name = self.current_recipe.get("step") or "-"
        self.inspection_status_label.setText(
            f"Inspection: {inspection_name}    Device: {device_name}    Step: {step_name}"
        )
        dirty = bool(self.current_recipe.get("dirty"))
        wafer = self.current_recipe.get("wafer_properties", {})
        wafer_type = wafer.get("type", "Patterned")
        alignment_state = self.current_recipe.get("alignment", {})
        derivative_reference_ready = (
            not alignment_state.get("derivative_origin_reselection_required")
            or alignment_state.get("derivative_origin_reselected")
        )
        alignment_ready = bool(alignment_state.get("sites_defined")) and derivative_reference_ready
        wafer_map = self.current_recipe.get("wafer_map", {})
        die_corner_ready = not wafer_map.get("die_corner_adjustment_required", False)
        map_ready = bool(wafer_map.get("die_pattern_defined")) and die_corner_ready
        dbb_state = normalized_dbb_state(self.current_recipe.get("dbb"))
        design_ready = (
            alignment_ready
            and bool(wafer_map.get("reticle_qualification"))
            and bool(self.current_recipe.get("pixel_perfect_enabled", True))
        )
        self.design_registration_action.setEnabled(True)
        self.dbc_setup_action.setEnabled(True)
        self.dbb_setup_action.setEnabled(True)
        server_status = dbb_state.get("server_status", "Active (simulated)")
        self.dbb_status_label.setText(
            "DBB ACTIVE" if server_status == "Active (simulated)"
            else ("DBB INACTIVE" if server_status == "Inactive" else "DBB STOPPED")
        )
        self.dbb_status_label.setStyleSheet(
            f"background: {'#63c96b' if server_status == 'Active (simulated)' else '#e0b55a' if server_status == 'Inactive' else '#d56a62'}; "
            "border: 1px solid #7c786f;"
        )
        image_key = (recipe.get("id"), recipe.get("device"), recipe.get("step"), recipe.get("inspection"),
                     wafer_type, wafer_map.get("die_pattern_defined"),
                     wafer_map.get("die_pitch_width"), wafer_map.get("die_pitch_height"),
                     self._active_orientation_key(recipe))
        if image_key != getattr(self, "_wafermap_image_key", None):
            self._wafermap_image_key = image_key
            self.wafermap_image_acquired = False
            self.wafermap_image_visible = False
        self._sync_wafermap_image_controls()
        self._tests_setup_ready = self._tests_setup_access_ready(self.current_recipe)
        self.tests_button.setEnabled(True)
        defined_tests = [
            test for test in self.current_recipe.get("tests", [])
            if test.get("mode") != "No Test"
        ]
        self.lot_plan_button.setEnabled(True)
        self.run_lot_plan_action.setEnabled(True)
        lot_plan = self.current_recipe.get("lot_plan", {})
        has_assignments = any(lot_plan.get("assignments", {}).values())
        self.wafer_post_processing_button.setEnabled(True)
        wafer_setup_ready = wafer_type == "Blank" or (alignment_ready and map_ready)
        orientation_setups_ready = self._all_test_orientation_setups_ready(
            self.current_recipe
        )
        run_ready = bool(defined_tests) and orientation_setups_ready and (
            self.current_recipe.get("status") == "Valid"
            or (
                bool(self.current_recipe.get("test_setup_valid"))
                and wafer_setup_ready
            )
        )
        self._run_setup_ready = run_ready and (wafer_type == "Blank" or die_corner_ready)
        self.setup_run_button.setEnabled(True)
        self.run_wafer_button.setEnabled(True)
        self.review_wafer_button.setEnabled(True)
        self._refresh_snapshot_review_action()
        self.save_inspection_button.setStyleSheet(
            "border: 2px solid #d39a00;" if dirty else ""
        )
        if message:
            self.statusBar().showMessage(message)

    def _tests_setup_access_ready(self, recipe=None):
        recipe = recipe or self.current_recipe
        wafer = recipe.get("wafer_properties") or {}
        if wafer.get("type", "Patterned") == "Blank":
            return True
        wafer_map = self._effective_wafer_map_state(recipe)
        alignment = self._effective_alignment_state(recipe)
        derivative_reference_ready = (
            not alignment.get("derivative_origin_reselection_required")
            or alignment.get("derivative_origin_reselected")
        )
        setup_complete = (
            bool(alignment.get("sites_defined"))
            and derivative_reference_ready
            and bool(wafer_map.get("die_pattern_defined"))
        )
        if setup_complete or recipe.get("status") == "Valid":
            return True
        recipe_id = recipe.get("id", "")
        return bool(recipe_id and self.recipe_store.get_recipe(recipe_id) is not None)

    def _effective_alignment_state(self, recipe=None):
        recipe = recipe or self.current_recipe
        alignment = dict(recipe.get("alignment") or {})
        if recipe is not self.current_recipe:
            return alignment
        page = self.workspace_pages.get("alignment")
        live_result = getattr(page, "alignment_result", None)
        if live_result:
            alignment.update(dict(live_result))
        return alignment

    def _effective_wafer_map_state(self, recipe=None):
        recipe = recipe or self.current_recipe
        if (recipe.get("wafer_properties") or {}).get("type") == "Blank":
            return {}
        wafer_map = dict(recipe.get("wafer_map") or {})
        if recipe is not self.current_recipe:
            return wafer_map
        page = self.workspace_pages.get("wafer_map")
        if page is not None and getattr(page, "changed", False):
            live_state = page.result_state()
            if live_state:
                wafer_map.update(dict(live_state))
        return wafer_map

    def _test_stage_orientation(self, recipe):
        runtime = self.wafer_runtime_state
        if runtime.get("wafer_loaded") and runtime.get("required_orientation") not in (None, ""):
            return self._orientation_label(runtime["required_orientation"])
        return self._orientation_label(self._active_orientation_key(recipe))

    def _rotate_selected_test(self):
        page = self.workspace_stack.currentWidget()
        if isinstance(page, TestsSetupDialog):
            page._refresh_external_wafer_context()
            page.rotate_to_current_test()
        else:
            self.open_wafer_handling()

    def _rotate_for_test(self, orientation):
        target = str(self._orientation_degrees(orientation))
        recipe = self.current_recipe
        if target != self._active_orientation_key(recipe):
            # An open geometry editor belongs to the old orientation. Never apply its
            # pending edits to the new profile or silently discard them.
            for key in ("alignment", "wafer_map"):
                page = self.workspace_pages.get(key)
                if getattr(page, "changed", False) or getattr(page, "alignment_result", None):
                    QMessageBox.warning(
                        self, "Rotate Wafer",
                        "Finish or cancel pending Alignment or Wafer Map edits before rotating the wafer.",
                    )
                    return False
            for key in ("alignment", "wafer_map"):
                page = self.workspace_pages.pop(key, None)
                if page is not None:
                    self.workspace_stack.removeWidget(page)
                    page.deleteLater()
            self._switch_orientation_setup(recipe, target)
        recipe["active_setup_orientation"] = target
        self._reset_wafer_alignment(recipe)
        self._refresh_wafer_status()
        self._set_current_recipe(recipe, message=f"Wafer rotated to {self._orientation_label(target)}.")
        return True

    def _test_development_context(self, recipe=None):
        recipe = recipe or self.current_recipe
        wafer = recipe.get("wafer_properties") or {}
        alignment = self._effective_alignment_state(recipe)
        wafer_map = self._effective_wafer_map_state(recipe)
        derivative_ready = (
            not alignment.get("derivative_origin_reselection_required")
            or alignment.get("derivative_origin_reselected")
        )
        geometry_ready = bool(wafer_map.get("die_pattern_defined")) and not wafer_map.get(
            "die_corner_adjustment_required", False
        )
        configured_in_session = (
            bool(alignment.get("sites_defined"))
            and derivative_ready
            and geometry_ready
        )
        live_alignment_page = self.workspace_pages.get("alignment") if recipe is self.current_recipe else None
        live_alignment_result = getattr(live_alignment_page, "alignment_result", None) or {}
        runtime_ready = bool(
            self.wafer_runtime_state.get("wafer_loaded")
            and (
                self.wafer_runtime_state.get("wafer_aligned")
                or live_alignment_result.get("aligned")
            )
        )
        if wafer.get("type", "Patterned") == "Blank":
            layout = inspection_layout(recipe)
            return {
                "stage_orientation": self._test_stage_orientation(recipe),
                "wafer_loaded": bool(self.wafer_runtime_state.get("wafer_loaded")),
                "wafer_aligned": False,
                "wafer_geometry_defined": False,
                "wafer_map": layout,
                "die_size_um": (layout["diameter_um"], layout["diameter_um"]),
                "defect_data": {},
            }
        if self._recipe_loaded_from_library:
            ready = configured_in_session and runtime_ready
        else:
            ready = configured_in_session or runtime_ready
        return {
            "stage_orientation": self._test_stage_orientation(recipe),
            "wafer_loaded": ready,
            "wafer_aligned": ready,
            # A completed setup permits offline development, but cannot stand in
            # for a loaded, aligned wafer when opening the Care Areas editor.
            "stage_ready": runtime_ready,
            "wafer_geometry_defined": geometry_ready,
            "wafer_map": inspection_layout({**recipe, "wafer_map": wafer_map}),
            "orientation_maps": {
                self._orientation_label(key): inspection_layout({**recipe, "wafer_map": profile.get("wafer_map")})
                for key, profile in (recipe.get("orientation_setups") or {}).items()
                if key != self._active_orientation_key(recipe)
            },
            "defect_data": recipe.get("npi_source_data", recipe.get("defect_data")) or {},
            "die_size_um": (
                float(wafer_map.get("die_pitch_width") or 5100.0),
                float(wafer_map.get("die_pitch_height") or 16600.0),
            ),
        }

    def _test_development_wafer_ready(self, recipe=None):
        return bool(self._test_development_context(recipe)["wafer_aligned"])

    def _care_area_wafer_issue(self):
        context = self._test_development_context()
        return TestsSetupDialog.care_area_wafer_issue(
            self._current_wafer_properties().get("type", "Patterned"),
            context["wafer_loaded"],
            context["wafer_aligned"] and context.get("stage_ready", False),
            context["wafer_geometry_defined"],
        )

    def _refresh_care_area_action(self):
        issue = self._care_area_wafer_issue()
        self.edit_care_areas_action.setEnabled(not issue)
        self.edit_care_areas_action.setStatusTip(issue)

    def _refresh_home_status(self):
        if not hasattr(self, "home_status_labels"):
            return
        recipe = self.current_recipe
        runtime = self.wafer_runtime_state
        if runtime.get("wafer_loaded"):
            wafer_state = "Loaded and aligned" if runtime.get("wafer_aligned") else "Loaded"
        else:
            wafer_state = "Not loaded"
        values = {
            "inspection": recipe.get("inspection") or "New",
            "device": recipe.get("device") or "-",
            "step": recipe.get("step") or "-",
            "recipe_status": recipe.get("status") or "Incomplete",
            "wafer_state": wafer_state,
            "results": str(self.recipe_store.result_count()),
        }
        for key, value in values.items():
            self.home_status_labels[key].setText(str(value))

    def open_wafer_menu(self):
        if (self._wafer_drawer_open and self._effective_wafer_map_state().get("die_corner_adjustment_required")
                and WaferMapSetupDialog.ask_adjustment(self)):
            return self._open_required_corner()
        self._set_wafer_drawer_expanded(not self._wafer_drawer_open)
        self.statusBar().showMessage(
            "Wafer setup drawer expanded"
            if self._wafer_drawer_open
            else "Wafer setup drawer collapsed",
            3000,
        )
        return self.wafer_drawer

    def _show_wafer_level(self):
        self._activate_workspace_page("setup")
        self._active_route_key = "wafer"
        if not self._wafer_drawer_open:
            self._set_wafer_drawer_expanded(True)
        else:
            self._sync_left_nav_selection("wafer")
        self.statusBar().showMessage("Wafer", 3000)
        return self.wafer_drawer

    def _show_attached_lot(self, data):
        data = data or {}
        name = data.get("name") or data.get("lot_id") or ""
        self.attached_lot_label.setText(name)
        self.attached_lot_label.setToolTip(f"{name}    Wafer: {data.get('wafer_id', '')}")
        self.attached_lot_label.setVisible(bool(name))

    def open_select_defect_data(self):
        dialog = SelectDefectDataDialog(self.current_recipe.get("defect_data"), self)
        dialog.on_attachment_changed = self._show_attached_lot
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            self._show_attached_lot(self.current_recipe.get("defect_data"))
        if result == QDialog.Accepted and dialog.changed:
            self._replace_defect_data(self.current_recipe, dialog.attached_data)
            self.current_recipe["dirty"] = True
            attached = dialog.attached_data.get("name", "None") if dialog.attached_data else "None"
            self._set_current_recipe(
                self.current_recipe,
                message=f"Attached defect data: {attached}; save required",
            )
        dialog.deleteLater()
        return False

    def open_tests_setup(
        self,
        checked: bool = False,
        *,
        initial_module: str | None = None,
        initial_test_index: int | None = None,
    ):
        if initial_module == "care_areas":
            issue = self._care_area_wafer_issue()
            if issue:
                self.statusBar().showMessage(issue)
                return False
        if initial_module in ("sample_plan", "fourier_filter", "care_areas", "light_level", "sensitivity"):
            # The overview and the Tests menu share one set of pending test edits.
            page = self._navigate_to("tests")
            if isinstance(page, TestsSetupDialog):
                if page.pages.currentWidget() is not page.summary_page:
                    return page
                if initial_test_index is not None:
                    page.current_test = min(max(initial_test_index, 0), len(page.tests) - 1)
                    page._refresh_current_test()
                if initial_module == "fourier_filter":
                    page._fourier_training()
                elif initial_module == "care_areas":
                    page._care_areas()
                elif initial_module == "light_level":
                    page._light_training()
                elif initial_module == "sensitivity":
                    page.open_sensitivity_setup()
                else:
                    page._sample_plan()
            return page
        wafer_map = self._effective_wafer_map_state(self.current_recipe)
        pending_corner = wafer_map.get("die_corner_adjustment_required")
        if pending_corner and WaferMapSetupDialog.ask_adjustment(self):
            return self._open_required_corner()
        self._tests_setup_ready = self._tests_setup_access_ready(self.current_recipe)
        if not self._tests_setup_ready and not pending_corner:
            QMessageBox.warning(
                self,
                "Tests",
                "Align the wafer and define the wafer map before setting up patterned-wafer tests.",
            )
            return False
        wafer = self.current_recipe.get("wafer_properties", self._current_wafer_properties())
        development_context = self._test_development_context(self.current_recipe)
        development_wafer_ready = development_context["wafer_aligned"]
        dialog = TestsSetupDialog(
            self.current_recipe.get("tests", []),
            master_sample_plan=self.current_recipe.get("master_sample_plan"),
            images_root=self.recipe_store.images_root,
            klarf_dir=klarf_directory(self.recipe_store),
            npca_files=self.current_recipe.get("npca_files"),
            recipe_device=self.current_recipe.get("device", ""),
            design_registration=self.current_recipe.get("dbb"),
            maximum_tests=maximum_tests_in_recipe(self.recipe_store),
            maximum_classifiers=maximum_nef_classifiers(self.recipe_store),
            fill_min_gap_um=minimum_fill_gap_um(self.recipe_store),
            optics_files=self.inspection_optics_files,
            wafer_type=wafer.get("type", "Patterned"),
            wafer_orientation=self._orientation_label(
                self.current_recipe.get("alignment_master_orientation", self._current_wafer_properties()["orientation"])
            ),
            stage_orientation=development_context["stage_orientation"],
            rotate_stage=self._rotate_for_test,
            inner_die_defined=bool(wafer_map.get("inner_die_defined", False)),
            wafer_loaded=development_context["wafer_loaded"],
            wafer_aligned=development_wafer_ready,
            wafer_geometry_defined=development_context["wafer_geometry_defined"],
            die_size_um=development_context["die_size_um"],
            defect_data=development_context["defect_data"],
            wafer_context_provider=self._test_development_context,
            initial_module=initial_module,
            initial_test_index=(
                self.selected_test_index
                if initial_test_index is None
                else initial_test_index
            ),
            parent=self,
        )
        dialog.pages.currentChanged.connect(lambda _index: self._tests_page_changed(dialog))
        dialog.test_menus.currentChanged.connect(lambda _index: self._tests_page_changed(dialog))
        if initial_module is None:
            dialog.on_edit_state_changed = self._sync_test_edit_actions
        route_key = "test_defect_filters" if initial_module == "defect_filters" else "tests"
        page = self._show_workspace_dialog(
            route_key,
            dialog,
            on_accept=self._apply_tests_setup,
            return_route="tests" if initial_module else "setup",
        )
        self._sync_test_edit_actions()
        return page

    def _copy_active_test(self):
        page = self.workspace_pages.get("tests")
        if isinstance(page, TestsSetupDialog) and page.copy_current_test():
            self.statusBar().showMessage("Current test copied", 3000)

    def _paste_active_test(self):
        page = self.workspace_pages.get("tests")
        if isinstance(page, TestsSetupDialog) and page.paste_current_test():
            self.statusBar().showMessage("Copied test parameters pasted", 3000)

    def _copy_active_sample_plan(self):
        page = self.workspace_pages.get("tests")
        if isinstance(page, TestsSetupDialog) and page.copy_current_sample_plan():
            self.statusBar().showMessage(
                f"Sample plan copied from Test {page.current_test + 1}. Select the target test and press Ctrl+Shift+V.", 5000
            )

    def _paste_active_sample_plan(self):
        page = self.workspace_pages.get("tests")
        if isinstance(page, TestsSetupDialog) and page.paste_current_sample_plan():
            self.statusBar().showMessage(f"Sample plan pasted into Test {page.current_test + 1}.", 3000)

    def _apply_tests_setup(self, dialog):
        self.selected_test_index = dialog.current_test
        if getattr(dialog, "stage_rotation_performed", False) and not getattr(dialog, "rotate_stage", None):
            if not self._rotate_for_test(dialog.stage_orientation):
                return
        if dialog.result_tests is not None:
            previous_tests = self.current_recipe.get("tests", [])
            self.current_recipe["tests"] = dialog.result_tests
            if getattr(dialog, "master_sample_plan", None):
                self.current_recipe["master_sample_plan"] = deepcopy(dialog.master_sample_plan)
            if getattr(dialog, "has_npca_catalog", False):
                self.current_recipe["npca_files"] = deepcopy(dialog.npca_files)
            self._sync_poi_attachment(self.current_recipe, previous_tests, dialog.current_test)
            plan = self.current_recipe.get("lot_plan")
            if plan and hasattr(dialog, "original_names") and (dialog.changed or previous_tests != dialog.result_tests):
                updated = update_lot_plan_tests(plan, dialog.original_names, dialog.result_tests)
                self.current_recipe["lot_plan"] = updated
                self.current_recipe["lot_plan_valid"] = not validate_lot_plan(updated)
            if dialog.changed or dialog.result_tests != previous_tests or not self.current_recipe.get("test_setup_valid"):
                self.current_recipe["dirty"] = True
                defined = [test for test in dialog.result_tests if test.get("mode") != "No Test"]
                invalid = [test for test in defined if test.get("status") != "Valid"]
                tests_valid = bool(defined) and not invalid
                setup_errors = orientation_setup_errors(self.current_recipe, defined)
                self.current_recipe["orientation_setup_pending"] = bool(tests_valid and setup_errors)
                self.current_recipe["test_setup_valid"] = tests_valid
                self.current_recipe["status"] = (
                    "Valid" if tests_valid and not setup_errors else "Incomplete"
                )
                if not defined:
                    state = "No inspection tests are defined."
                elif invalid:
                    state = (
                        f"{len(defined)} test(s) defined; {len(invalid)} require additional setup. "
                        "Open the Tests view to review validation details."
                    )
                elif setup_errors:
                    state = " ".join(setup_errors)
                else:
                    state = f"{len(defined)} inspection test(s) passed validation."
                self.current_recipe["state"] = state
                self._set_current_recipe(
                    self.current_recipe,
                    message="Inspection test parameters updated; save required",
                )

    def open_lot_plan(self):
        return self._edit_lot_plan(runtime_mode=False, embedded=True)

    def open_run_lot_plan(self):
        self._edit_lot_plan(runtime_mode=True)

    def _edit_lot_plan(self, *, runtime_mode, embedded=False):
        defined = [
            test for test in self.current_recipe.get("tests", [])
            if test.get("mode") != "No Test"
        ]
        if not defined and not self._has_loaded_recipe():
            QMessageBox.warning(self, "Lot Plan", "Define at least one inspection test before creating a Lot Plan.")
            return False
        names = [test.get("name", f"Test {index + 1}") for index, test in enumerate(defined)]
        dialog = LotPlanDialog(
            names,
            self.current_recipe.get("lot_plan"),
            self,
            runtime_mode=runtime_mode,
        )
        if embedded:
            return self._show_workspace_dialog(
                "lot_plan",
                dialog,
                on_accept=lambda page: self._apply_lot_plan(page, runtime_mode=False),
                return_route="setup",
            )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        self._apply_lot_plan(dialog, runtime_mode=runtime_mode)

    def _apply_lot_plan(self, dialog, *, runtime_mode):
        if dialog.result_state is None:
            return
        self.current_recipe["lot_plan"] = dialog.result_state
        self.current_recipe["lot_plan_valid"] = True
        self.current_recipe["dirty"] = True
        assignments = sum(
            len(items) for items in dialog.result_state.get("assignments", {}).values()
        )
        source = "Run" if runtime_mode else "Set Up"
        self.current_recipe["state"] = (
            f"Lot Plan contains {assignments} wafer/test assignment(s); last edited from {source}."
        )
        self._set_current_recipe(
            self.current_recipe,
            message="Lot Plan updated; save required",
        )

    def open_wafer_post_processing(self):
        lot_plan = self.current_recipe.get("lot_plan", {})
        if (
            not any(lot_plan.get("assignments", {}).values())
            and not self._has_loaded_recipe()
        ):
            QMessageBox.warning(
                self,
                "Wafer Post Processing",
                "Assign at least one wafer/test combination in the Lot Plan first.",
            )
            return False
        defined_tests = [
            test for test in self.current_recipe.get("tests", [])
            if test.get("mode") != "No Test"
        ]
        test_names = [
            str(test.get("name") or f"Test {index}")
            for index, test in enumerate(defined_tests, start=1)
        ]
        dialog = WaferPostProcessingDialog(
            self.current_recipe.get("wafer_post_processing"),
            cag_mapping_enabled=cag_mapping_enabled(
                self.recipe_store.get_preferences(), self.recipe_store.path.with_name("config.xml")
            ),
            test_count=len(test_names),
            tests=test_names,
            parent=self,
        )
        return self._show_workspace_dialog(
            "wafer_post_processing",
            dialog,
            on_accept=self._apply_wafer_post_processing,
            return_route="setup",
        )

    def _apply_wafer_post_processing(self, dialog):
        if dialog.result_state is None:
            return
        self.current_recipe["wafer_post_processing"] = dialog.result_state
        self.current_recipe["wpp_valid"] = True
        self.current_recipe["dirty"] = True
        enabled = sum(
            1 for operation in dialog.result_state.get("operations", [])
            if operation.get("enabled")
        )
        self.current_recipe["state"] = f"Wafer Post Processing has {enabled} enabled operation(s)."
        self._set_current_recipe(
            self.current_recipe,
            message="Wafer Post Processing updated; save required",
        )

    def _setup_run_blocked_reason(self):
        if self._effective_wafer_map_state().get("die_corner_adjustment_required"):
            return "Adjust Die Corner in Wafer Map before running this inspection."
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if communication["control_mode"] == "Remote":
            return (
                "Setup Run is available only in Local control mode. "
                "Switch to Online/Local in Tools > SECS."
            )
        if not getattr(self, "_run_setup_ready", False):
            if (self.current_recipe.get("wafer_properties") or {}).get("type") == "Blank":
                return "Complete inspection test validation before running."
            if self.current_recipe.get("orientation_setups"):
                errors = orientation_setup_errors(self.current_recipe, self.current_recipe.get("tests", []))
                if errors:
                    return "\n".join(errors)
            return "Complete wafer alignment, wafer map, and inspection test validation before running."
        return ""

    def open_setup_run_menu(self):
        if self._setup_run_blocked_reason():
            return self._show_setup_run_page()
        if self._active_route_key != "setup_run":
            self._navigation_history = self._navigation_history[: self._navigation_index + 1]
            if not self._navigation_history or self._navigation_history[-1] != "setup_run":
                self._navigation_history.append("setup_run")
                self._navigation_index = len(self._navigation_history) - 1
        return self._show_setup_run_page()

    def _show_setup_run_page(self):
        reason = self._setup_run_blocked_reason()
        if reason:
            QMessageBox.warning(self, "Run One Wafer", reason)
            return False
        if getattr(self, "_wafer_drawer_open", False):
            self._set_wafer_drawer_expanded(False)
        self._ensure_setup_run_page()
        self._activate_workspace_page("setup_run")
        self._update_navigation_strip("setup_run")
        return self.workspace_pages["setup_run"]

    def _ensure_setup_run_page(self):
        page = self.workspace_pages.get("setup_run")
        if isinstance(page, SetupRunPage):
            return page
        page = SetupRunPage(
            self.open_run_one_wafer,
            self.open_current_run_log,
            self.open_latest_snapshot,
            self.workspace_stack,
        )
        self.setup_run_menu_panel = page.menu_panel
        self.setup_run_run_button = page.run_button
        self.setup_run_log_button = page.log_button
        self.setup_run_snapshot_button = page.snapshot_button
        self.setup_run_canvas = page.canvas
        self.setup_run_info = page.info_panel
        self.workspace_pages["setup_run"] = page
        self.workspace_stack.addWidget(page)
        return page

    def _run_surface_page(self):
        pages = getattr(self, "workspace_pages", {}) or {}
        key = getattr(self, "_run_surface", None) or "setup_run"
        page = pages.get(key)
        if page is not None and hasattr(page, "canvas"):
            return page
        page = pages.get("setup_run")
        return page if page is not None and hasattr(page, "canvas") else None

    def _refresh_setup_run_page(self):
        pages = getattr(self, "workspace_pages", {}) or {}
        if getattr(self, "_run_surface", None) == "run_commands":
            setup = pages.get("setup_run")
            if isinstance(setup, SetupRunPage):
                setup.canvas.set_scan(0, [])
            self._paint_run_page(self._run_surface_page())
            return
        page = pages.get("setup_run")
        if not isinstance(page, SetupRunPage):
            return
        self._paint_run_page(page)
        run_page = pages.get("run_commands")
        if run_page is not None and hasattr(run_page, "canvas"):
            run_page.canvas.set_scan(0, [])

    def _paint_run_page(self, page):
        if page is None or not hasattr(page, "canvas") or not hasattr(page, "info_panel"):
            return
        recipe = getattr(self, "current_recipe", {}) or {}
        runtime = dict(getattr(self, "wafer_runtime_state", {}) or {})
        active = getattr(self, "active_run_dialog", None)
        running = active is not None and not getattr(active, "finished", True)
        if running:
            shown = dict(getattr(active, "recipe", None) or recipe)
            shown["run_setup"] = dict(getattr(active, "setup", {}) or {})
            slot = shown["run_setup"].get("slot")
            if slot not in (None, ""):
                runtime["wafer_source_slot"] = slot
                runtime["selected_port"] = runtime.get("selected_port") or 1
            recipe = shown
        summary = self._setup_run_live_summary(recipe)
        if running and summary.get("scan_test"):
            test = next((t for t in recipe.get("tests", []) if t.get("name") == summary["scan_test"]), {})
            recipe = recipe_for_test(recipe, test)
            if test.get("orientation") not in (None, ""):
                recipe = {**recipe, "active_setup_orientation": test["orientation"]}
        swath = summary.get("scan_swath", 0) if running else 0
        setup = recipe.get("run_setup") or {}
        plan = self._setup_run_sample_plan(recipe, summary.get("scan_test"))
        signature = (
            running,
            self._recipe_wafer_fiducial(recipe),
            summary.get("scan_test"),
            bool(getattr(active, "paused", False)) if running else False,
            bool(getattr(active, "pending_abort", False)) if running else False,
            swath,
            id(plan) if isinstance(plan, dict) else 0,
            summary.get("progress_message"),
            summary.get("lot"),
            summary.get("wafer"),
            summary.get("merged"),
            summary.get("test"),
            summary.get("passed"),
            summary.get("failed"),
            summary.get("inspected"),
            summary.get("total"),
            summary.get("test_index"),
            summary.get("elapsed"),
            summary.get("density"),
            summary.get("defective_die"),
            tuple(summary.get("test_defects") or ()),
            runtime.get("wafer_source_slot"),
            str(setup.get("wafer_id") or ""),
            str(setup.get("lot_id") or ""),
        )
        if signature == getattr(page, "_run_paint_signature", None):
            return
        page._run_paint_signature = signature
        page.info_panel.apply_context(recipe, runtime, summary)
        page.canvas.set_sample_plan(plan)
        page.canvas.set_wafer_fiducial(*self._recipe_wafer_fiducial(recipe))
        if running:
            page.canvas.set_scan(swath, self._active_scan_defects(active),
                                 aborting=bool(getattr(active, "pending_abort", False)))
        else:
            page.canvas.set_scan(0, [])
        status = getattr(self, "setup_run_status_window", None)
        if status is not None:
            status.apply_progress(summary.get("progress_message", "Ready."))
            active = getattr(self, "active_run_dialog", None)
            running = active is not None and not getattr(active, "finished", True)
            if running:
                status.pause_button.setText("Continue" if getattr(active, "paused", False) else "Pause")
        lot_summary = getattr(self, "setup_run_lot_summary", None)
        if lot_summary is not None:
            lot_summary.apply_context(recipe, runtime, summary)

    def _setup_run_live_summary(self, recipe):
        summary = {
            "lot": 0,
            "wafer": 0,
            "merged": 0,
            "test": 0,
            "passed": 0,
            "failed": 0,
            "inspected": 0,
            "total": 1,
            "slot_defects": 0,
            "progress_message": "Ready.",
        }
        active = getattr(self, "active_run_dialog", None)
        if active is not None and not getattr(active, "finished", True):
            progress = getattr(active, "progress_value", 0)
            names = []
            if hasattr(active, "_inspection_test_names"):
                names = [name for name in active._inspection_test_names() if name]
            index, local_progress = scan_progress(progress, len(names))
            test_index = index + 1 if names else ""
            active_name = names[index] if names else None
            job = getattr(self, "_job_scan", None) or {}
            prior = int(job.get("lot_defects") or 0)
            self._active_scan_defects(active)
            scanned = getattr(self, "_scan_result", None) or {}
            swath = inspecting_swath(local_progress)
            minimum_y = 2.0 if swath <= 0 else 1 - 2 * ((min(31, swath) - 0.5) / 31)
            completed = set(names[:index])
            visible_defects = [
                defect for defect in scanned.get("defects") or []
                if defect.get("test") in completed or (
                    defect.get("test") == active_name and float(defect.get("y", 0)) >= minimum_y
                )
            ]
            stats = lot_wafer_statistics(
                visible_defects, scanned.get("selected_tests") or names,
                getattr(active, "recipe", None) or recipe,
            )
            started = getattr(active, "_repeat_started", None)
            elapsed = format_elapsed(time.monotonic() - started) if started is not None else "00:00:00"
            setup = getattr(active, "setup", {}) or {}
            slot = setup.get("slot")
            current = {
                "slot": slot,
                "wafer_id": str(setup.get("wafer_id") or "") or default_slot_wafer_id(slot),
                "defects": stats["defect_count"],
                "density": stats["density"],
                "area": stats["area"],
                "defective_die": stats["defective_die"],
                "defective_die_percent": stats["defective_die_percent"],
                "tests": stats["tests"],
                "time": elapsed,
                "test_defects": stats["test_defects"],
                "passed": True,
            }
            held_rows = []
            held_summary = getattr(self, "_queue_run_summary", None) or {}
            for item in held_summary.get("wafers") or []:
                try:
                    same_slot = slot not in (None, "") and int(item.get("slot")) == int(slot)
                except (TypeError, ValueError):
                    same_slot = False
                if not same_slot:
                    held_rows.append(item)
            if slot not in (None, ""):
                held_rows.append(current)
            visible = stats["defect_count"]
            summary.update(
                lot=prior + visible,
                wafer=visible,
                test=stats["test_defects"][index] if index < len(stats["test_defects"]) else 0,
                scan_test=active_name,
                scan_swath=swath,
                slot_defects=visible,
                passed=int(job.get("passed") or 0),
                failed=int(job.get("failed") or 0),
                inspected=int(job.get("completed") or 0),
                total=int(job.get("total") or summary["total"]),
                test_index=test_index,
                test_total=len(stats["test_names"]) if stats["test_names"] else (len(names) if names else ""),
                test_names=stats["test_names"],
                test_defects=stats["test_defects"],
                density=stats["density"],
                area=stats["area"],
                defective_die=stats["defective_die"],
                defective_die_percent=stats["defective_die_percent"],
                elapsed=elapsed,
                wafer_time=elapsed,
                wafers=held_rows,
                scheduled_slots=held_summary.get("scheduled_slots") or [],
                progress_message=(
                    (f"Scan {index + 1}/{len(names)} - {active_name}   " if len(names) > 1 and swath else "")
                    + inspecting_status_message(local_progress)
                ),
            )
            return summary
        held = getattr(self, "_queue_run_summary", None)
        if held:
            return dict(held)
        single = getattr(self, "_single_run_summary", None)
        if single:
            return dict(single)
        result = self._latest_setup_run_result(recipe)
        if not result:
            return summary
        count = int(result.get("defect_count") or 0)
        status = str(result.get("status") or "")
        failed = status in {"Failed", "Aborted", "High Defect Abort"}
        summary.update(
            lot=count,
            wafer=count,
            test=count,
            slot_defects=count,
            inspected=1,
            failed=1 if failed else 0,
            passed=0 if failed else 1,
            wafer_status="Fail" if failed else "Pass",
            failure_reason=(
                (
                    str(result.get("failure_reason") or "Inspection run failed.").rstrip(".")
                    + ". Correct the problem and run the inspection again."
                )
                if status == "Failed" and "run the inspection again" not in str(result.get("failure_reason") or "")
                else (result.get("failure_reason") or "Run aborted.")
            ) if failed else "",
            progress_message="Inspection complete.",
        )
        return summary

    def _latest_setup_run_result(self, recipe):
        lot_id = str((recipe.get("run_setup") or {}).get("lot_id") or "").strip()
        if not lot_id or not hasattr(self, "recipe_store"):
            return None
        matches = [
            item for item in self.recipe_store.result_summaries()
            if str(item.get("lot_id") or "").strip() == lot_id
        ]
        return matches[-1] if matches else None

    def _show_setup_run_overlays(self):
        if not hasattr(self, "setup_run_status_window"):
            self.setup_run_status_window = SetupRunStatusWindow(self)
            self.setup_run_status_window.pause_button.clicked.connect(self._pause_setup_run)
            self.setup_run_status_window.cancel_button.clicked.connect(self._cancel_setup_run)
            self._setup_run_overlay_timer = QTimer(self)
            self._setup_run_overlay_timer.setInterval(200)
            self._setup_run_overlay_timer.timeout.connect(self._refresh_setup_run_page)
        self.setup_run_status_window.show()
        self.setup_run_status_window.raise_()
        self._ensure_lot_summary()
        if getattr(self, "lot_summary_action", None) is not None and self.lot_summary_action.isChecked():
            self.setup_run_lot_summary.show()
            self.setup_run_lot_summary.raise_()
        self._position_setup_run_overlays()
        if not self._setup_run_overlay_timer.isActive():
            self._setup_run_overlay_timer.start()

    def _hide_setup_run_overlays(self):
        active = getattr(self, "active_run_dialog", None)
        if active is not None and not getattr(active, "finished", True):
            return
        timer = getattr(self, "_setup_run_overlay_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        status = getattr(self, "setup_run_status_window", None)
        if status is not None:
            status.hide()

    def _set_lot_summary_checked(self, checked):
        action = getattr(self, "lot_summary_action", None)
        if action is None or action.isChecked() == bool(checked):
            return
        action.blockSignals(True)
        action.setChecked(bool(checked))
        action.blockSignals(False)

    def _ensure_lot_summary(self):
        summary = getattr(self, "setup_run_lot_summary", None)
        if summary is None:
            summary = SetupRunLotSummary(self)
            self.setup_run_lot_summary = summary
        self.queue_lot_summary = summary
        return summary

    def _toggle_lot_summary_view(self, visible):
        summary = self._ensure_lot_summary()
        if visible:
            self._ensure_setup_run_page()
            self._refresh_setup_run_page()
            summary.show()
            summary.raise_()
            summary.activateWindow()
        else:
            summary.hide()

    def _position_setup_run_overlays(self):
        page = self._run_surface_page()
        canvas = getattr(page, "canvas", None) if page is not None else None
        if canvas is None or not canvas.isVisible():
            canvas = getattr(self, "setup_run_canvas", None)
        status = getattr(self, "setup_run_status_window", None)
        summary = getattr(self, "setup_run_lot_summary", None)
        if canvas is None or status is None or summary is None or not canvas.isVisible():
            return
        origin = canvas.mapToGlobal(canvas.rect().topLeft())
        status.move(
            origin.x() + max(0, (canvas.width() - status.width()) // 2),
            origin.y() + max(36, int(canvas.height() * 0.16)),
        )
        summary.move(origin.x() + 8, origin.y() + max(24, canvas.height() - summary.height() - 8))

    def _operate_run_status(self, status):
        """Show the small Run Status popup while the inspection engine advances."""
        if getattr(self, "_run_pump_active", False):
            return
        self._run_pump_active = True
        try:
            self._pump_run_status(status)
        finally:
            self._run_pump_active = False

    def _pump_run_status(self, status):
        surface = getattr(self, "_run_surface", None) or "setup_run"
        if surface == "run_commands":
            self._ensure_run_command_page()
            self._activate_workspace_page("run_commands")
            self._update_navigation_strip("run_commands")
        else:
            self._ensure_setup_run_page()
            self._activate_workspace_page("setup_run")
            self._update_navigation_strip("setup_run")
        host = self._run_surface_page()
        for key in ("setup_run", "run_commands"):
            other = self.workspace_pages.get(key) if hasattr(self, "workspace_pages") else None
            if other is not None and other is not host and hasattr(other, "canvas"):
                other.canvas.set_scan(0, [])
        self._show_setup_run_overlays()
        popup = self.setup_run_status_window
        popup.apply_progress("Inspecting...")
        popup.pause_button.setText("Pause")
        popup.show()
        popup.raise_()
        popup.activateWindow()
        popup.setWindowModality(Qt.NonModal)
        loop = QEventLoop(popup)
        finished_early = {"value": False}
        watcher = QTimer(popup)

        def watch():
            if getattr(status, "finished", False):
                watcher.stop()
                popup._closing_for_completion = True
                finished_early["value"] = True
                loop.quit()
                return
            page = self._run_surface_page()
            if page is not None and page.isVisible():
                self._position_setup_run_overlays()
                self._refresh_setup_run_page()
            else:
                popup.apply_progress(inspecting_status_message(getattr(status, "progress_value", 0)))

        watcher.timeout.connect(watch)
        watcher.start(100)
        if not getattr(status, "finished", False):
            loop.exec()
        elif not finished_early["value"]:
            popup._closing_for_completion = True
        watcher.stop()
        popup._closing_for_completion = False
        popup.hide()
        page = self._run_surface_page()
        if page is not None and hasattr(page, "canvas"):
            page.canvas.set_scan(0, [])

    def _active_scan_defects(self, active):
        setup = getattr(active, "setup", {}) or {}
        key = (
            id(active),
            getattr(active, "current_repeat", 1),
            setup.get("lot_id"),
            setup.get("wafer_id"),
        )
        if getattr(self, "_scan_defect_key", None) != key:
            result = generate_inspection_result(
                getattr(active, "recipe", {}) or {},
                setup,
                repeat_index=getattr(active, "current_repeat", 1),
                status="Running",
            )
            self._scan_result = result
            self._scan_points_by_test = {}
            for defect in result.get("defects") or []:
                self._scan_points_by_test.setdefault(defect["test"], []).append(
                    (float(defect.get("x", 0.0)), float(defect.get("y", 0.0)))
                )
            self._scan_defect_key = key
        names = (getattr(self, "_scan_result", None) or {}).get("selected_tests") or []
        if not names:
            return getattr(self, "_scan_defect_points", [])
        index, _ = scan_progress(getattr(active, "progress_value", 0), len(names))
        return self._scan_points_by_test.get(names[index], [])

    def _pause_setup_run(self):
        dialog = getattr(self, "active_run_dialog", None)
        if dialog is None or getattr(dialog, "finished", True):
            return
        dialog._toggle_pause()
        self.setup_run_status_window.pause_button.setText(dialog.pause_button.text())

    def _cancel_setup_run(self):
        dialog = getattr(self, "active_run_dialog", None)
        if dialog is None or getattr(dialog, "finished", True):
            return
        dialog._abort()

    def _recipe_wafer_fiducial(self, recipe):
        """Notch or flat direction from the recipe shown on the run map."""
        recipe = recipe or {}
        properties = recipe.get("wafer_properties") or {}
        orientation = recipe.get("active_setup_orientation")
        if orientation in (None, ""):
            orientation = properties.get("orientation", "Down (180 deg.)")
        mark = properties.get("align_mark") or properties.get("fiducial") or "Notched"
        return self._orientation_degrees(orientation), mark

    def _wafer_map_fiducial(self):
        """Recipe mark, with the loaded wafer's angle when a wafer is on the chuck."""
        orientation, mark = self._recipe_wafer_fiducial(self.current_recipe)
        runtime = getattr(self, "wafer_runtime_state", {}) or {}
        if runtime.get("wafer_loaded"):
            loaded = runtime.get("required_orientation")
            if loaded not in (None, ""):
                orientation = self._orientation_degrees(loaded)
        return orientation, mark

    def _wafer_diameter_mm(self) -> float:
        properties = self._current_wafer_properties()
        raw = properties.get("diameter_mm")
        if raw in (None, ""):
            raw = properties.get("diameter", 300)
        text = str(raw).lower().replace("mm", "").strip()
        try:
            return float(text)
        except ValueError:
            return 300.0

    def _setup_run_sample_plan(self, recipe, test_name=None):
        tests = [
            test for test in (recipe or {}).get("tests") or []
            if isinstance(test, dict) and test.get("mode") != "No Test"
        ]
        selected = next(
            (
                test for test in tests
                if (test.get("name") == test_name if test_name else
                    str(test.get("name") or "").replace(" ", "").lower() == "test1")
            ),
            tests[0] if tests else None,
        )
        plan = (selected or {}).get("sample_plan")
        if isinstance(plan, dict) and (
            plan.get("inspection_type") in ("Partial Die", "Inner Die")
            or recipe.get("orientation_setups")
        ):
            return {**plan, "_wafer_map": inspection_layout(recipe_for_test(recipe, selected))}
        return plan if isinstance(plan, dict) else None

    def open_current_run_log(self):
        active = getattr(self, "active_run_dialog", None)
        if active is not None and getattr(active, "log", None) is not None and not active.finished:
            entries = []
            for row in range(active.log.rowCount()):
                progress = active.log.item(row, 0)
                message = active.log.item(row, 1)
                entries.append({
                    "time": progress.text() if progress else "",
                    "level": "Info",
                    "message": message.text() if message else "",
                })
            return self._present_current_log("Current Run Log", entries)
        return self.open_system_log("run", "Open Lot Result")

    def _loaded_chuck_wafer_id(self):
        runtime = getattr(self, "wafer_runtime_state", {}) or {}
        if not runtime.get("wafer_loaded"):
            return ""
        slot = runtime.get("wafer_source_slot")
        if slot in (None, ""):
            port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
            selected = runtime.get("selected_slots") or {}
            slot = selected.get(port, selected.get(str(port)))
        return default_slot_wafer_id(slot)

    def open_run_one_wafer(self):
        if getattr(self, "_run_pump_active", False):
            QMessageBox.information(self, "Run One Wafer", "An inspection is already running.")
            return False
        reason = self._setup_run_blocked_reason()
        if reason:
            QMessageBox.warning(self, "Run One Wafer", reason)
            return False
        existing = getattr(self, "run_one_wafer_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
        run_recipe = deepcopy(self.current_recipe)
        run_recipe["_inspection_config"] = self.recipe_store.get_preferences()
        run_recipe["_config_path"] = str(self.recipe_store.path.with_name("config.xml"))
        dialog = RunOneWaferDialog(
            run_recipe,
            self.current_recipe.get("run_setup"),
            self.recipe_store.result_summaries(),
            self,
            loaded_wafer_id=self._loaded_chuck_wafer_id(),
        )
        dialog.setWindowModality(Qt.WindowModal)
        dialog.finished.connect(
            lambda result, current=dialog: self._complete_run_one_wafer(current, result)
        )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        self.run_one_wafer_dialog = dialog
        return dialog

    def _complete_run_one_wafer(self, dialog, result):
        if getattr(self, "run_one_wafer_dialog", None) is dialog:
            self.run_one_wafer_dialog = None
        if result == QDialog.Accepted:
            self._apply_run_setup(dialog)

    def _apply_run_setup(self, dialog):
        if dialog.result_setup is None:
            return
        if self._effective_wafer_map_state().get("die_corner_adjustment_required"):
            QMessageBox.warning(self, "Run One Wafer", self._setup_run_blocked_reason())
            return
        self.current_recipe["run_setup"] = dialog.result_setup
        self.current_recipe["dirty"] = True
        self._set_current_recipe(self.current_recipe, message="Run plan accepted; inspection starting")
        run_recipe = deepcopy(self.current_recipe)
        run_recipe["_previous_results"] = run_reference_results(
            self.recipe_store, run_recipe, dialog.result_setup
        )
        run_recipe["_inspection_config"] = self.recipe_store.get_preferences()
        run_recipe["_config_path"] = str(self.recipe_store.path.with_name("config.xml"))
        status = RunStatusDialog(
            run_recipe,
            dialog.result_setup,
            snapshot_callback=self._open_snapshot_review,
            print_settings=self.recipe_store.get_preferences().get("print_on_run", {}),
            parent=self,
        )
        self.active_run_dialog = status
        self._refresh_snapshot_review_action()
        self._operate_run_status(status)
        self.active_run_dialog = None
        self._refresh_snapshot_review_action()
        if not status.results:
            return
        overwrite_ids = dialog.result_setup.get("overwrite_result_ids", [])
        if overwrite_ids:
            preferences = self.recipe_store.get_preferences()
            config_path = self.recipe_store.path.with_name("config.xml")
            backup = backup_more_lot_results_enabled(preferences, config_path)
            dialog.result_setup["backup_lot_result"] = backup
            saved_results = self.recipe_store.overwrite_results(
                overwrite_ids,
                status.results,
                backup=backup,
            )
        else:
            saved_results = [self.recipe_store.save_result(item) for item in status.results]
        self._remember_single_wafer_summary(run_recipe, dialog.result_setup, saved_results or status.results)
        self._queue_unavailable_auto_transfers(saved_results, dialog.result_setup)
        if saved_results:
            self.current_recipe["last_result_id"] = saved_results[-1]["id"]
            self.current_recipe["state"] = (
                f"Last run {saved_results[-1]['status'].lower()}; "
                f"{sum(item['defect_count'] for item in saved_results)} defects detected."
            )
            self._set_current_recipe(self.current_recipe, message="Inspection results saved")
            slot = (getattr(self, "wafer_runtime_state", {}) or {}).get("wafer_source_slot")
            self._ensure_setup_run_page()
            self._activate_workspace_page("setup_run")
            self._present_queue_lot_summary(
                {
                    "setup": dialog.result_setup,
                    "cassette_slots": [slot] if slot not in (None, "") else [],
                    "device": self.current_recipe.get("device", ""),
                    "step": self.current_recipe.get("step", ""),
                    "inspection": self.current_recipe.get("inspection", ""),
                },
                self.current_recipe,
                saved_results,
            )
            if dialog.result_setup.get("instant_review") and saved_results[-1].get("status") == "Complete":
                self.open_review_results(result=saved_results[-1], instant=True)

    def _queue_unavailable_auto_transfers(self, results, setup):
        if not setup.get("auto_transfer"):
            return
        transfer_state = normalized_data_transfer(
            self.recipe_store.get_preferences().get("data_transfer")
        )
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        available = transfer_state["running"] and communication["ilink_enabled"]
        existing_result_ids = {
            item.get("result_id") for item in self.recipe_store.list_transfer_items()
        }
        for result in results:
            if available or result.get("status") != "Complete" or result.get("id") in existing_result_ids:
                continue
            transfer = dict(result.get("transfer", {}))
            transfer["state"] = "Queued"
            result["transfer"] = transfer
            self.recipe_store.save_result(result)
            self.recipe_store.save_transfer_item({
                "result_id": result.get("id"),
                "lot_id": result.get("lot_id", ""),
                "wafer_id": result.get("wafer_id", ""),
                "destination": setup.get("transfer_host") or transfer_state["analysis_system"],
                "status": "Pending",
                "error": "ILink unavailable" if not communication["ilink_enabled"] else "Transfer service stopped",
            })
            self.recipe_store.record_utility_event(
                "Data Transfer",
                f"Lot {result.get('lot_id', '')}, wafer {result.get('wafer_id', '')} queued for transfer",
                severity="Warning",
            )

    def _open_snapshot_review(self, result, snapshot_mode=True, update_callback=None):
        self.open_review_results(
            result=result,
            snapshot_mode=snapshot_mode,
            snapshot_update_callback=update_callback,
        )

    def open_latest_snapshot(self):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if communication["control_mode"] == "Remote":
            QMessageBox.information(
                self,
                "Snapshot Review",
                "Snapshot Review is unavailable while SECS control mode is Remote.",
            )
            return
        active = getattr(self, "active_run_dialog", None)
        if active and not active.finished:
            active._snapshot()
            return
        QMessageBox.information(
            self,
            "Snapshot Review",
            "Snapshot Review is available while an inspection run is in progress.",
        )

    def _snapshot_review_available(self) -> bool:
        active = getattr(self, "active_run_dialog", None)
        running = active is not None and not getattr(active, "finished", True)
        if not running or not hasattr(self, "recipe_store"):
            return False
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        return communication.get("control_mode") != "Remote"

    def _refresh_snapshot_review_action(self):
        enabled = self._snapshot_review_available()
        if hasattr(self, "snapshot_review_action"):
            self.snapshot_review_action.setEnabled(enabled)
        run_snapshot = getattr(self, "run_snapshot_review_action", None)
        if run_snapshot is not None:
            run_snapshot.setEnabled(enabled)
        run_column_snapshot = getattr(self, "run_command_snapshot_button", None)
        if run_column_snapshot is not None:
            run_column_snapshot.setEnabled(enabled)
        button = getattr(self, "setup_run_snapshot_button", None)
        if button is not None:
            button.setEnabled(enabled)

    def open_review_results(
        self,
        checked=False,
        *,
        result=None,
        snapshot_mode=False,
        snapshot_update_callback=None,
        initial_action=None,
        instant=False,
    ):
        if result is not None and not snapshot_mode:
            result = self._result_with_matching_versions(result)
            if result is None:
                return None
        elif result is None and not snapshot_mode:
            ensure_demo_review_results(self.recipe_store)
        workspace = ReviewWorkspace(
            result,
            store=self.recipe_store,
            current_recipe=self.current_recipe,
            snapshot_mode=snapshot_mode,
            snapshot_update_callback=snapshot_update_callback,
            parent=self,
        )
        workspace.set_review_toolbar_visible(self.review_toolbar_visible)
        workspace.set_review_image_toolbar_visible(self.review_image_toolbar_visible)
        if instant:
            workspace.setWindowTitle("Setup Review")
        if initial_action:
            QTimer.singleShot(0, lambda: workspace.open_manual_tool(initial_action))
        workspace.exec() if hasattr(workspace, "exec") else workspace.exec_()
        return workspace

    def _result_with_matching_versions(self, result):
        while result is not None:
            errors = version_match_errors(result, self.current_recipe)
            if not errors:
                return result
            QMessageBox.warning(self, "Version ID Mismatch", "\n".join(errors))
            dialog = SelectLotResultsDialog(self.recipe_store, self.current_recipe, self)
            accepted = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if accepted != QDialog.Accepted or dialog.selected_result is None:
                return None
            result = dialog.selected_result
        return None

    def open_dbb_view(self, checked=False, *, result=None):
        if result is None:
            ensure_demo_review_results(self.recipe_store)
            selection = SelectLotResultsDialog(self.recipe_store, self.current_recipe, self)
            selected = selection.exec() if hasattr(selection, "exec") else selection.exec_()
            if selected != QDialog.Accepted or selection.selected_result is None:
                return
            result = selection.selected_result
        dbb_state = result.get("dbb_recipe") or self.current_recipe.get("dbb") or {}
        if not normalized_dbb_state(dbb_state).get("enabled"):
            QMessageBox.information(self, "DBB View", "The selected result was not created with Design Based Binning enabled.")
            return
        dialog = DBBViewDialog(result, dbb_state, self)
        accepted = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if accepted == QDialog.Accepted:
            self.recipe_store.save_result(dialog.result_data)
            self.statusBar().showMessage("DBB analysis and sampling changes saved", 6000)

    def open_sizing_setup(self):
        workspace = SizingSetupTool(self.recipe_store, parent=self)
        workspace.exec() if hasattr(workspace, "exec") else workspace.exec_()
        self.statusBar().showMessage("Sizing Setup Tool closed; workspace saved", 5000)

    def open_sizing_recipe_setup(self):
        dialog = SizingRecipeDialog(self.current_recipe.get("sizing"), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_recipe:
            recipe = deepcopy(self.current_recipe)
            recipe["sizing"] = dialog.result_recipe
            recipe["dirty"] = True
            self._set_current_recipe(recipe, message="Sizing recipe updated; save required")

    def import_review_klarf(self):
        klarf_dir = self.recipe_store.path.parent / "KlarfDir"
        klarf_dir.mkdir(parents=True, exist_ok=True)
        filename, _selected = QFileDialog.getOpenFileName(
            self,
            "Open",
            str(klarf_dir if any(klarf_dir.iterdir()) else Path.home()),
            "KLARF Files (*.klarf *.001 *.txt);;All Files (*)",
        )
        if not filename:
            return
        source = Path(filename)
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
            destination = klarf_dir / source.name
            if source.resolve() != destination.resolve():
                shutil.copy2(source, destination)
            parsed = import_klarf_text(text, source_path=str(destination))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import KLARF", str(exc))
            return
        matched_recipe = recipe_from_klarf(parsed)
        existing_recipe = self.recipe_store.get_recipe(matched_recipe["id"])
        if existing_recipe is None:
            self.recipe_store.save_recipe(
                matched_recipe,
                event="Import KLARF",
                detail=f"Created from {source.name}",
            )
        else:
            upgraded = upgrade_sensitivity_recipe(existing_recipe, matched_recipe)
            if upgraded is not existing_recipe:
                self.recipe_store.save_recipe(
                    upgraded,
                    event="Import KLARF",
                    detail="Added Sensitivity Tuner setup",
                )
                matched_recipe = upgraded
        QMessageBox.information(
            self,
            "Import KLARF",
            "The KLARF was imported. Select a matching recipe or results file.",
        )
        while True:
            recipes = self.recipe_store.list_recipes()
            if not any(item.get("id") == self.current_recipe.get("id") for item in recipes):
                recipes.append(self.current_recipe)
            match_dialog = KlarfMatchDialog(
                recipes,
                self.recipe_store.list_results(),
                self,
                preferred_id=matched_recipe["id"],
            )
            if (match_dialog.exec() if hasattr(match_dialog, "exec") else match_dialog.exec_()) != QDialog.Accepted:
                return
            try:
                imported = import_klarf_text(text, match_dialog.selected_match, source_path=str(destination))
                break
            except ValueError as exc:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Warning)
                box.setWindowTitle("Import KLARF")
                box.setText(str(exc))
                box.setInformativeText("Select another recipe or results file, or cancel the import.")
                retry = box.addButton("Select Another", QMessageBox.AcceptRole)
                box.addButton("Cancel", QMessageBox.RejectRole)
                box.exec() if hasattr(box, "exec") else box.exec_()
                if box.clickedButton() is not retry:
                    return
        wafer_ids = imported.get("wafer_ids") or [imported.get("wafer_id", "ImportedWafer")]
        wafer_dialog = SelectImportedWaferDialog(wafer_ids, self, result=imported)
        if (wafer_dialog.exec() if hasattr(wafer_dialog, "exec") else wafer_dialog.exec_()) != QDialog.Accepted:
            return
        imported["wafer_id"] = wafer_dialog.selected_wafer
        imported["slot"] = imported.get("wafer_slots", {}).get(wafer_dialog.selected_wafer, "")
        imported["defects"] = [
            defect for defect in imported.get("defects", [])
            if not defect.get("wafer_id") or defect.get("wafer_id") == wafer_dialog.selected_wafer
        ]
        imported["defect_count"] = len(imported["defects"])
        imported["review_mode"] = "Review Only"
        chosen = match_dialog.selected_match or {}
        if not chosen.get("lot_id"):
            stored_recipe = self.recipe_store.get_recipe(chosen.get("id")) or chosen
            self._set_current_recipe(stored_recipe, message="")
        imported = self.recipe_store.save_result(imported)
        self.statusBar().showMessage(
            f"KLARF matched to {imported.get('inspection', '')}. Wafer {imported.get('wafer_id', '')} is ready for review.",
            6000,
        )
        self.open_review_results(result=imported)

    def _remember_single_wafer_summary(self, recipe, setup, results):
        results = list(results or [])
        if not results:
            return
        last = results[-1]
        shown_setup = dict(setup or {})
        names = self._summary_test_names(recipe, shown_setup, last)
        row = self._summary_wafer_row(last, names)
        slot = shown_setup.get("slot") or row.get("slot")
        complete = last.get("status") == "Complete"
        self._single_run_summary = {
            "lot": int(last.get("defect_count") or 0),
            "wafer": int(last.get("defect_count") or 0),
            "merged": 0,
            "test": int(last.get("defect_count") or 0),
            "passed": 1 if complete else 0,
            "failed": 0 if complete else 1,
            "inspected": 1,
            "total": 1,
            "slot_defects": last.get("defect_count", ""),
            "wafer_status": "Pass" if complete else "Fail",
            "failure_reason": last.get("failure_reason", ""),
            "elapsed": last.get("duration") or "00:00:00",
            "wafer_time": last.get("duration") or "",
            "lot_id": shown_setup.get("lot_id", ""),
            "test_names": names,
            "test_defects": row.get("test_defects") or [],
            "density": row.get("density", ""),
            "area": row.get("area", ""),
            "defective_die": row.get("defective_die", ""),
            "defective_die_percent": row.get("defective_die_percent", ""),
            "wafers": [row] if slot not in (None, "") else [],
            "scheduled_slots": [slot] if slot not in (None, "") else [],
            "progress_message": "Inspection complete." if complete else "Inspection finished with errors.",
        }

    def _summary_test_names(self, recipe, setup, result):
        names = [
            str(name)
            for name in (
                (result or {}).get("test_names")
                or (result or {}).get("selected_tests")
                or (setup or {}).get("selected_tests")
                or []
            )
            if str(name).strip()
        ]
        if names:
            return names
        return [
            str(test.get("name"))
            for test in (recipe or {}).get("tests") or []
            if isinstance(test, dict) and test.get("mode") != "No Test" and str(test.get("name") or "").strip()
        ]

    def _summary_wafer_row(self, item, test_names):
        item = item or {}
        stored_names = [str(name) for name in (item.get("test_names") or item.get("selected_tests") or test_names)]
        stored_counts = list(item.get("test_defects") or [])
        fields = item
        if not stored_counts and item.get("defects"):
            stats = lot_wafer_statistics(item.get("defects"), stored_names or test_names, None)
            stored_names = stats["test_names"] or stored_names
            stored_counts = stats["test_defects"]
            fields = {**item, **stats, "defect_count": item.get("defect_count", stats["defect_count"])}
        by_name = {
            name: stored_counts[index]
            for index, name in enumerate(stored_names)
            if index < len(stored_counts)
        }
        slot = item.get("slot", "")
        return {
            "slot": slot,
            "wafer_id": str(item.get("wafer_id") or "") or default_slot_wafer_id(slot),
            "defects": fields.get("defect_count", ""),
            "merged": item.get("merged_count", ""),
            "density": fields.get("density", ""),
            "area": fields.get("area", ""),
            "defective_die": fields.get("defective_die", ""),
            "defective_die_percent": fields.get("defective_die_percent", ""),
            "tests": fields.get("tests", len(test_names)),
            "time": item.get("duration") or "",
            "test_names": list(test_names),
            "test_defects": [by_name.get(name, 0) for name in test_names],
            "passed": item.get("status") == "Complete",
            "dropout": bool(item.get("dropout_defects")),
        }

    def _present_queue_lot_summary(self, job, recipe, results):
        summary = self._ensure_lot_summary()
        passed = sum(1 for item in results if item.get("status") == "Complete")
        failed = sum(1 for item in results if item.get("status") not in ("Complete", ""))
        repeating = any(int(item.get("repeat_index") or 1) > 1 for item in results) or bool(
            (job.get("setup") or {}).get("repeat_test")
        )
        last = results[-1] if results else {}
        shown = deepcopy(recipe or {})
        setup = deepcopy(job.get("setup") or {})
        configured_lot = str((job.get("lot_ids") or {}).get(shown.get("id"), "") or setup.get("lot_id") or "")
        setup["lot_id"] = str(last.get("lot_id") or configured_lot)
        setup["wafer_id"] = str(last.get("wafer_id") or "") or default_slot_wafer_id(last.get("slot"))
        shown["inspection"] = str(shown.get("inspection") or shown.get("name") or last.get("inspection") or "")
        shown["device"] = str(shown.get("device") or last.get("device") or "")
        shown["step"] = str(shown.get("step") or last.get("step") or "")
        shown["run_setup"] = setup
        test_names = self._summary_test_names(shown, setup, last)
        repeats = []
        if repeating:
            for item in results:
                row = self._summary_wafer_row(item, test_names)
                row["repeat"] = item.get("repeat_index", 1)
                repeats.append(row)
        defect_total = sum(int(item.get("defect_count") or 0) for item in results)
        wafers = [self._summary_wafer_row(item, test_names) for item in results]
        slot_count = len(job.get("cassette_slots") or job.get("slots") or [])
        total = max(slot_count or 1, len(results) or 1)
        successful = bool(results) and all(item.get("status") == "Complete" for item in results)
        if not results:
            progress_message = "Inspecting..."
        elif successful:
            progress_message = "Inspection complete."
        else:
            progress_message = "Inspection finished with errors."
        display = {
            "lot": defect_total,
            "wafer": defect_total,
            "merged": 0,
            "test": defect_total,
            "passed": passed,
            "failed": failed,
            "inspected": len(results),
            "total": total,
            "slot_defects": last.get("defect_count", 0 if results else ""),
            "wafer_status": "Fail" if last and last.get("status") not in ("Complete",) else "Pass",
            "failure_reason": last.get("failure_reason", ""),
            "elapsed": last.get("duration") or "00:00:00",
            "lot_id": setup.get("lot_id", ""),
            "test_names": test_names,
            "test_defects": list((wafers[-1].get("test_defects") if wafers else []) or []),
            "density": last.get("density", ""),
            "area": last.get("area", ""),
            "defective_die": last.get("defective_die", ""),
            "defective_die_percent": last.get("defective_die_percent", ""),
            "wafer_time": last.get("duration") or "",
            "wafers": wafers,
            "scheduled_slots": list(job.get("cassette_slots") or job.get("slots") or []),
            "active_slot": None if results else last.get("slot"),
            "repeats": repeats or None,
            "test_count": len(test_names) or 1,
            "progress_message": progress_message,
        }
        self._queue_run_summary = display
        summary.apply_context(
            shown,
            {"wafer_source_slot": last.get("slot"), "selected_port": 1},
            display,
        )
        if getattr(self, "lot_summary_action", None) is not None and self.lot_summary_action.isChecked():
            summary.show()
            summary.raise_()
        active = getattr(self, "active_run_dialog", None)
        running = active is not None and not getattr(active, "finished", True)
        pages = []
        setup_page = self.workspace_pages.get("setup_run") if hasattr(self, "workspace_pages") else None
        if isinstance(setup_page, SetupRunPage):
            pages.append(setup_page)
        if getattr(self, "_run_surface", None) == "run_commands":
            run_page = self.workspace_pages.get("run_commands") if hasattr(self, "workspace_pages") else None
            if run_page is not None and hasattr(run_page, "info_panel") and run_page not in pages:
                pages.insert(0, run_page)
        context = {"wafer_source_slot": last.get("slot"), "selected_port": 1}
        for page in pages:
            page.info_panel.apply_context(shown, context, display)
            if not running:
                page.canvas.set_scan(0, [])
        status = getattr(self, "setup_run_status_window", None)
        if status is not None and not running:
            status.apply_progress(display["progress_message"])

    def _run_queued_job(self, job):
        recipes = self.recipe_store.list_recipes()
        if not any(item.get("id") == self.current_recipe.get("id") for item in recipes):
            recipes.append(self.current_recipe)
        by_id = {recipe.get("id"): recipe for recipe in recipes}
        results = []
        plan = job_execution_plan(job, recipes)
        if job.get("chuck_wafer_only"):
            plan = plan[:1]
        for item in plan:
            source = by_id[item["recipe_id"]]
            pending = self._effective_wafer_map_state(source).get("die_corner_adjustment_required")
            if source.get("id") == self.current_recipe.get("id"):
                pending = pending or self._effective_wafer_map_state().get("die_corner_adjustment_required")
            if pending:
                QMessageBox.warning(self, "Run", "Adjust Die Corner and save the recipe before running this inspection.")
                return []
            issues = machine_setup_errors(source, item["selected_tests"])
            if issues:
                QMessageBox.warning(self, "Run", source.get("inspection", "") + "\n" + "\n".join(issues))
                return []
        self._run_surface = "run_commands"
        self._ensure_run_command_page()
        self._activate_workspace_page("run_commands")
        self._update_navigation_strip("run_commands")
        if plan:
            self._present_queue_lot_summary(job, by_id.get(plan[0]["recipe_id"], self.current_recipe), [])
        self._job_scan = {
            "total": len(plan) or 1,
            "completed": 0,
            "passed": 0,
            "failed": 0,
            "lot_defects": 0,
        }
        try:
            return self._run_queued_job_wafers(job, plan, by_id, results)
        finally:
            self._job_scan = None
            self._run_surface = None

    def _run_queued_job_wafers(self, job, plan, by_id, results):
        for index, item in enumerate(plan):
            recipe = deepcopy(by_id.get(item["recipe_id"], self.current_recipe))
            setup = deepcopy(job.get("setup", {}))
            setup.update({
                "lot_id": item["lot_id"],
                "wafer_id": str(item.get("wafer_id") or "").strip() or default_slot_wafer_id(item.get("slot")),
                "slot": item["slot"],
                "selected_tests": item["selected_tests"],
                "repeat_test": item["repeat_count"] > 1,
                "repeat_count": item["repeat_count"],
                "unload_wafer_in_repeat_mode": False if job.get("unload_when_complete") is False else setup.get("unload_wafer_in_repeat_mode", False),
            })
            recipe["_previous_results"] = run_reference_results(self.recipe_store, recipe, setup)
            recipe["_inspection_config"] = self.recipe_store.get_preferences()
            recipe["_config_path"] = str(self.recipe_store.path.with_name("config.xml"))
            status = RunStatusDialog(
                recipe,
                setup,
                snapshot_callback=self._open_snapshot_review,
                print_settings=self.recipe_store.get_preferences().get("print_on_run", {}),
                parent=self,
            )
            self.active_run_dialog = status
            self._refresh_snapshot_review_action()
            try:
                self._operate_run_status(status)
                wafer_results = list(status.results)
            except Exception as exc:
                wafer_results = [{
                    "lot_id": setup.get("lot_id", ""),
                    "wafer_id": setup.get("wafer_id", ""),
                    "status": "Failed",
                    "defect_count": 0,
                    "defects": [],
                    "run_log": [{
                        "time": "",
                        "level": "Error",
                        "message": f"Wafer inspection failed: {exc}",
                    }],
                }]
            finally:
                self.active_run_dialog = None
                self._refresh_snapshot_review_action()
            for result in wafer_results:
                result["slot"] = item["slot"]
            if job.get("chuck_wafer_only"):
                for result in wafer_results:
                    result.setdefault("run_log", []).append({
                        "time": result.get("completed", ""),
                        "level": "Info",
                        "message": (
                            "Inspection finished on the wafer already loaded on the chuck. "
                            "The wafer was not unloaded."
                        ),
                    })
            if index < len(plan) - 1:
                for result in wafer_results:
                    if result.get("status") in ("Failed", "Aborted", "High Defect Abort"):
                        result.setdefault("run_log", []).append({
                            "time": result.get("completed", ""),
                            "level": "Warning",
                            "message": "Inspection error recorded. Continuing with the next wafer.",
                        })
            results.extend(self.recipe_store.save_result(result) for result in wafer_results)
            scan = getattr(self, "_job_scan", None)
            if isinstance(scan, dict):
                failed_wafer = any(item.get("status") not in ("Complete",) for item in wafer_results)
                scan["completed"] = index + 1
                scan["lot_defects"] = sum(int(item.get("defect_count") or 0) for item in results)
                if failed_wafer:
                    scan["failed"] += 1
                else:
                    scan["passed"] += 1
            self._present_queue_lot_summary(job, recipe, results)
        return results

    def show_run_command_column(self):
        page = self._ensure_run_command_page()
        self._activate_workspace_page("run_commands")
        self._update_navigation_strip("run_commands")
        self._refresh_snapshot_review_action()
        self._refresh_run_command_page()
        return page

    def _refresh_run_command_page(self):
        page = self.workspace_pages.get("run_commands") if hasattr(self, "workspace_pages") else None
        if not isinstance(page, RunCommandPage):
            return
        self._paint_run_page(page)

    def _ensure_run_command_page(self):
        page = self.workspace_pages.get("run_commands") if hasattr(self, "workspace_pages") else None
        if isinstance(page, RunCommandPage):
            return page
        page = RunCommandPage(
            self.open_job_queue,
            lambda: self.open_system_log("run"),
            self.open_latest_snapshot,
            self.workspace_stack,
        )
        self.run_command_snapshot_button = page.snapshot_button
        self.workspace_pages["run_commands"] = page
        self.workspace_stack.addWidget(page)
        return page

    def open_job_queue(self):
        recipes = self.recipe_store.list_recipes()
        if not any(item.get("id") == self.current_recipe.get("id") for item in recipes):
            recipes.append(self.current_recipe)
        runtime = getattr(self, "wafer_runtime_state", {}) or {}
        preferences = self.recipe_store.get_preferences()
        config_path = self.recipe_store.path.with_name("config.xml")
        material_system = config_tag(preferences, "MATERIAL_ID_SYSTEM", "0", config_path) == "1"
        loaded = bool(runtime.get("wafer_loaded") or runtime.get("carrier_loaded"))
        dialog = InspectionJobQueueDialog(
            self.recipe_store,
            recipes,
            run_callback=self._run_queued_job,
            parent=self,
            material_id_system=material_system,
            wafer_on_chuck=bool(runtime.get("wafer_loaded")),
            alarm=bool(runtime.get("alarm")),
            check_cassette_map=config_tag(preferences, "CheckCassetteMap", "1", config_path) == "1",
            wafer_id_system=config_tag(preferences, "WAFER_ID_SYSTEM", "0", config_path) == "1",
            wafer_id_read_enable=config_tag(preferences, "WaferIdReadEnable", "0", config_path) == "1",
            job_run_order=config_tag(preferences, "JOB_RUN_ORDER", "BOTTOM_UP", config_path),
            ports=[
                {
                    "name": "Port 1",
                    "material_id": str(runtime.get("material_id") or ""),
                    "loaded": loaded,
                },
                {"name": "Port 2", "material_id": "", "loaded": False},
            ],
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        pending = list(getattr(dialog, "_pending_runnable", []) or [])
        dialog._pending_runnable = []
        if pending and getattr(self, "_run_pump_active", False):
            QMessageBox.information(self, "Inspection Job Queue", "An inspection is already running.")
            pending = []
        if pending:
            dialog._run_ready_jobs(pending)
            self._return_to_job_queue = True
            summary = self._ensure_lot_summary()
            if not self.lot_summary_action.isChecked():
                self.lot_summary_action.setChecked(True)
            summary.show()
            summary.raise_()
            summary.activateWindow()
        self._set_current_recipe(self.current_recipe)

    def _lot_summary_closed(self):
        if not getattr(self, "_return_to_job_queue", False):
            return
        self._return_to_job_queue = False
        QTimer.singleShot(0, self.open_job_queue)

    def open_initialize_system(self):
        if self.wafer_runtime_state.get("wafer_loaded"):
            QMessageBox.warning(
                self,
                "Initialize System",
                "Unload the wafer from the stage before initializing any subsystem.",
            )
            return
        dialog = InitializeSubsystemsDialog(self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.result_subsystems:
            return
        if "Wafer Handling" in dialog.result_subsystems:
            self.wafer_runtime_state["wafer_loaded"] = False
            self.wafer_runtime_state["wafer_aligned"] = False
        if "Stage and Alignment" in dialog.result_subsystems:
            self.wafer_runtime_state["wafer_aligned"] = False
        detail = ", ".join(dialog.result_subsystems)
        self.recipe_store.record_utility_event("Initialization", f"Initialized: {detail}")
        self._set_current_recipe(self.current_recipe)
        self.statusBar().showMessage(f"Initialization completed (simulated): {detail}", 7000)

    def open_preventive_maintenance(self):
        state = self.recipe_store.get_preferences().get("preventive_maintenance", {})
        dialog = PreventiveMaintenanceDialog(state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self.recipe_store.update_preferences({"preventive_maintenance": dialog.result_state})
            done = len(dialog.result_state.get("completed", {}))
            self.recipe_store.record_utility_event(
                "Preventive Maintenance",
                f"{dialog.result_state['interval']} checklist saved with {done} completed task(s)",
            )
            self.statusBar().showMessage("Preventive maintenance checklist saved", 5000)

    def open_file_admin_utility(self):
        dialog = FileAdministrationDialog(self.recipe_store, self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _open_diagnostics_surface(self, title: str, smart: bool = False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(620, 360)
        layout = QVBoxLayout(dialog)
        if not smart:
            menu_bar = QMenuBar(dialog)
            tools_menu = menu_bar.addMenu("Tools")
            config_editor = tools_menu.addAction("Config Editor...")
            config_editor.triggered.connect(self._open_wafer_handler_config)
            layout.addWidget(menu_bar)
        heading = QLabel(title)
        heading.setStyleSheet("font-size: 14px; font-weight: bold;")
        layout.addWidget(heading)
        description = QLabel(
            "Simulator diagnostics expose software state only. Password-protected hardware "
            "service commands, sensors, and actuator tests remain outside the simulator."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        state = QLabel(
            f"Mode: {'guided fault isolation' if smart else 'configuration and subsystem diagnostics'}\n"
            f"Wafer loaded: {'Yes' if self.wafer_runtime_state.get('wafer_loaded') else 'No'}\n"
            f"Wafer aligned: {'Yes' if self.wafer_runtime_state.get('wafer_aligned') else 'No'}\n"
            f"Active alarms: {sum(1 for item in self.alarm_events if item.get('status') == 'Active')}"
        )
        layout.addWidget(state)
        buttons = QHBoxLayout()
        alarms = QPushButton("Interlock and Alarm Status...")
        alarms.clicked.connect(lambda: (dialog.accept(), self.open_alarm_center()))
        initialize = QPushButton("Initialize System...")
        initialize.clicked.connect(lambda: (dialog.accept(), self.open_initialize_system()))
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        buttons.addWidget(alarms)
        buttons.addWidget(initialize)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addStretch(1)
        layout.addLayout(buttons)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _open_wafer_handler_config(self):
        preferences = self.recipe_store.get_preferences()
        config_path = self.recipe_store.path.with_name("config.xml")
        dialog = WaferHandlerConfigDialog(preferences, config_path, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_config is not None:
            self.recipe_store.update_preferences({"config_xml": dialog.result_config})
            self.statusBar().showMessage("Wafer Handler configuration saved", 5000)

    def open_diagnostics_gui(self):
        self._open_diagnostics_surface("Diagnostics GUI")

    def open_smart_diagnostics_gui(self):
        self._open_diagnostics_surface("Smart Diagnostics GUI", smart=True)

    def open_laser_maintenance(self):
        state = self.recipe_store.get_preferences().get("laser_maintenance", {})
        dialog = QDialog(self)
        dialog.setWindowTitle("Laser Site Change Maintenance Schedule")
        dialog.resize(560, 280)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Laser Site Change Maintenance Schedule"))
        status = QLabel(
            f"Site changes recorded: {int(state.get('site_changes', 0))}\n"
            f"Last action: {state.get('last_action', 'Never')}\n"
            "Physical laser site selection and laser power verification are equipment operations."
        )
        status.setWordWrap(True)
        layout.addWidget(status)
        buttons = QHBoxLayout()
        record = QPushButton("Record Site Change")
        record.clicked.connect(dialog.accept)
        close = QPushButton("Close")
        close.clicked.connect(dialog.reject)
        buttons.addWidget(record)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addStretch(1)
        layout.addLayout(buttons)
        accepted = (dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()) == QDialog.Accepted
        if accepted:
            state = {
                **state,
                "site_changes": int(state.get("site_changes", 0)) + 1,
                "last_action": "Recorded in current simulator session",
            }
            self.recipe_store.update_preferences({"laser_maintenance": state})
            self.statusBar().showMessage("Laser maintenance record updated", 5000)

    def _present_current_log(self, title, entries):
        log = RunLogDialog(title, entries, self)
        self._displayed_run_log = log
        try:
            log.exec() if hasattr(log, "exec") else log.exec_()
        finally:
            if getattr(self, "_displayed_run_log", None) is log:
                self._displayed_run_log = None
        return log

    def _daily_log_entries(self):
        entries = []
        for item in self.recipe_store.utility_events():
            entries.append({
                "time": item.get("timestamp", ""),
                "message": item.get("message", ""),
                "category": item.get("category") or "Daily",
                "level": item.get("severity", "Info"),
                "application": "PumaUI",
            })
        directory = self.recipe_store.path.parent / "Daily Logs"
        if directory.is_dir():
            for path in sorted(directory.glob("*.txt")):
                try:
                    text = path.read_text(encoding="utf-8").strip()
                except OSError:
                    text = ""
                stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                entries.append({
                    "time": stamp,
                    "message": text or path.name,
                    "category": "Daily Log",
                    "application": "PumaUI",
                    "file_name": path.name,
                })
        return entries

    def open_system_log(self, kind, picker_title=None):
        titles = {
            "run": "Run Log",
            "daily": "Daily Logs",
            "flight": "Flight Recorder Logs",
        }
        if kind == "run":
            selector = OpenLotResultRunLogDialog(
                self.recipe_store.result_summaries(),
                self,
                title=picker_title or "Open Lot Result",
            )
            result = selector.exec() if hasattr(selector, "exec") else selector.exec_()
            if result != QDialog.Accepted or not selector.selected_result:
                return None
            selected = selector.selected_result
            if selected.get("id") and "run_log" not in selected:
                full = self.recipe_store.get_result(selected["id"])
                if full:
                    selected = full
            title = f"Current Log - {selected.get('lot_id', 'Inspection Run')}"
            entries = selected.get("run_log", [])
            if not entries:
                entries = [{
                    "time": selected.get("created", ""),
                    "level": selected.get("status", "Complete"),
                    "message": (
                        f"Wafer {selected.get('wafer_id', '')}; "
                        f"inspection {selected.get('inspection', '')}; "
                        f"defects {selected.get('defect_count', len(selected.get('defects', [])))}"
                    ),
                }]
            return self._present_current_log(title, entries)
        if kind == "daily":
            return self._present_current_log("Daily Log", self._daily_log_entries())
        if kind == "recipe":
            return self._select_recipe_history()
        entries = self.recipe_store.utility_events()
        entries.extend(
            {
                "timestamp": job.get("created", ""),
                "category": "Inspection Job",
                "severity": job.get("status", "Queued"),
                "message": job.get("name", job.get("lot_id", "")),
            }
            for job in self.recipe_store.list_jobs()
        )
        dialog = SystemLogDialog(titles.get(kind, "System Logs"), entries, self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def open_software_options(self):
        dialog = SoftwareOptionsDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def open_e84_signal_display(self):
        existing = getattr(self, "e84_signal_window", None)
        if existing is not None and existing.isVisible():
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()
            return
        enabled = bool(self.recipe_store.get_preferences().get("e84_enabled", False))
        self.e84_signal_window = E84RealTimeSignalDialog(enabled, self)
        self.e84_signal_window.enabled.toggled.connect(
            lambda value: self.recipe_store.update_preferences({"e84_enabled": bool(value)})
        )
        self.e84_signal_window.showMaximized()

    def show_system_error(self, message: str, related_data: str = ""):
        log_directory = self.recipe_store.path.parent / "Daily Logs"
        dialog = ErrorMessageDialog(message, related_data, log_directory, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if dialog.saved_path:
            self.recipe_store.record_utility_event(
                "System Error",
                f"{message}; saved to {dialog.saved_path}",
                severity="Error",
            )
        return result

    def open_inspection_matching(self):
        preferences = self.recipe_store.get_preferences()
        dialog = InspectionMatchingUtilityDialog(
            self.recipe_store.list_results(),
            preferences.get("inspection_matching", {}),
            self,
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.recipe_store.update_preferences({"inspection_matching": deepcopy(dialog.settings)})

    def open_equipment_constants(self):
        state = self.recipe_store.get_preferences().get("equipment_constants", {})
        dialog = EquipmentConstantsDialog(state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_constants is not None:
            self.recipe_store.update_preferences({"equipment_constants": dialog.result_constants})
            self.recipe_store.record_utility_event("Equipment Constants", "SECS equipment constants updated")
            self.statusBar().showMessage("Equipment Constants updated", 5000)

    def open_lot_summary(self):
        dialog = LotSummaryDialog(self.recipe_store.result_summaries(), self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def open_click_and_mark_configuration(self):
        state = self.recipe_store.get_preferences().get("click_and_mark", {})
        dialog = ClickAndMarkConfigurationDialog(state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_settings is not None:
            self.recipe_store.update_preferences({"click_and_mark": dialog.result_settings})
            self.statusBar().showMessage("Click and Mark configuration updated", 5000)

    def open_delete_inspections(self):
        dialog = DeleteInspectionsDialog(
            self.recipe_store.list_recipes(),
            current_recipe_id=self.current_recipe.get("id", ""),
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or not dialog.result_ids:
            return
        deleted = sum(1 for recipe_id in dialog.result_ids if self.recipe_store.delete_recipe(recipe_id))
        self.recipe_store.record_utility_event("Delete Inspections", f"Deleted {deleted} inspection recipe(s)")
        self.statusBar().showMessage(f"Deleted {deleted} inspection recipe(s)", 5000)

    def open_send_lots(self):
        transfer_state = normalized_data_transfer(
            self.recipe_store.get_preferences().get("data_transfer")
        )
        dialog = SendLotsDialog(
            self.recipe_store.result_summaries(),
            default_destination=transfer_state["analysis_system"],
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_selection is None:
            return
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        available = transfer_state["running"] and communication["ilink_enabled"]
        selected_lots = set(dialog.result_selection["lot_ids"])
        destination = dialog.result_selection["destination"]
        queued = 0
        transferred = 0
        queued_result_ids = {item.get("result_id") for item in self.recipe_store.list_transfer_items()}
        for result_item in self.recipe_store.list_results():
            if result_item.get("lot_id") not in selected_lots:
                continue
            transfer = dict(result_item.get("transfer", {}))
            transfer.update({"host": destination, "state": "Transferred" if available else "Queued"})
            result_item["transfer"] = transfer
            self.recipe_store.save_result(result_item)
            if available:
                transferred += 1
            elif result_item.get("id") not in queued_result_ids:
                self.recipe_store.save_transfer_item({
                    "result_id": result_item.get("id"),
                    "lot_id": result_item.get("lot_id", ""),
                    "wafer_id": result_item.get("wafer_id", ""),
                    "destination": destination,
                    "status": "Pending",
                    "error": "ILink unavailable" if not communication["ilink_enabled"] else "Transfer service stopped",
                })
                queued += 1
        message = (
            f"Transferred {transferred} result file(s) (simulated)"
            if available
            else f"Queued {queued} result file(s); Data Transfer is unavailable"
        )
        self.recipe_store.record_utility_event(
            "Data Transfer",
            message,
            severity="Info" if available else "Warning",
        )
        self.statusBar().showMessage(message, 7000)

    def open_rename_lot(self):
        lot_names = [item.get("lot_id", "") for item in self.recipe_store.result_summaries()]
        dialog = RenameLotDialog(lot_names, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_names is None:
            return
        old_name, new_name = dialog.result_names
        changed = self.recipe_store.rename_lot(old_name, new_name)
        self.recipe_store.record_utility_event(
            "Rename Lot",
            f"Renamed {old_name} to {new_name}; updated {changed} stored item(s)",
        )
        self.statusBar().showMessage(f"Lot {old_name} renamed to {new_name}", 5000)

    def _system_admin_state(self):
        return normalized_system_admin_state(
            self.recipe_store.get_preferences().get("system_admin")
        )

    def _save_system_admin_state(self, state, message="System administration settings updated"):
        normalized = normalized_system_admin_state(state)
        self.recipe_store.update_preferences({"system_admin": normalized})
        self.recipe_store.record_utility_event("System Administration", message)
        self._refresh_e116_action()
        self.statusBar().showMessage(message, 6000)

    def open_erc_manager(self):
        state = self._system_admin_state()
        dialog = ERCManagerDialog(
            self.recipe_store.list_recipes(),
            state.get("erc_catalog"),
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_catalog is not None:
            state["erc_catalog"] = dialog.result_catalog
            self._save_system_admin_state(
                state,
                f"ERC cleanup completed; deleted {dialog.deleted_count} ERC(s)",
            )

    def open_control_job_management(self):
        preferences = self.recipe_store.get_preferences()
        state = normalized_system_admin_state(preferences.get("system_admin"))
        enabled, reason = control_job_access(
            state,
            normalized_communication_status(preferences.get("communication")),
            preferences.get("equipment_constants", {}),
        )
        dialog = ControlJobManagementDialog(
            self.recipe_store.list_jobs(), enabled=enabled, reason=reason, parent=self
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_jobs is not None and enabled:
            self.recipe_store.purge_jobs()
            for job in dialog.result_jobs:
                self.recipe_store.save_job(job)
            self.recipe_store.record_utility_event(
                "Control Job Management", "Control and Process Job states updated"
            )

    def open_substrate_tracking(self):
        state = self._system_admin_state()
        dialog = SubstrateTrackingDialog(
            self.wafer_runtime_state,
            enabled=state["e87_enabled"],
            parent=self,
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def open_carrier_management(self):
        state = self._system_admin_state()
        dialog = CarrierManagementDialog(
            self.wafer_runtime_state,
            enabled=state["e87_enabled"],
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self.wafer_runtime_state.update(dialog.result_state)
            self._set_current_recipe(self.current_recipe)

    def open_user_administration(self, group_tab=False):
        state = self._system_admin_state()
        dialog = UserAdministrationDialog(state, self)
        if group_tab:
            dialog.tabs.setCurrentIndex(1)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "System Security settings updated")

    def log_off_user(self):
        state = self._system_admin_state()
        previous = state["security"].get("current_user", "")
        state["security"]["current_user"] = ""
        self._save_system_admin_state(state, f"User {previous or 'current user'} logged off")

    def open_signal_tower_configuration(self):
        dialog = SignalTowerDialog(self._system_admin_state(), parent=self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "Signal Tower configuration saved")

    def open_signal_tower_control(self):
        dialog = SignalTowerDialog(self._system_admin_state(), control_only=True, parent=self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "Signal Tower control state applied (simulated)")

    def open_load_port_indicators(self):
        dialog = LoadPortIndicatorDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "Load Port Indicator configuration saved")

    def _refresh_e116_action(self):
        if hasattr(self, "e116_action"):
            self.e116_action.blockSignals(True)
            self.e116_action.setChecked(self._system_admin_state()["e116_enabled"])
            self.e116_action.blockSignals(False)

    def toggle_e116(self, enabled):
        state = self._system_admin_state()
        state["e116_enabled"] = bool(enabled)
        self._save_system_admin_state(
            state,
            f"E116 Equipment Performance Tracking {'enabled' if enabled else 'disabled'}",
        )

    def open_user_preferences(self):
        dialog = UserPreferencesDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "User Preferences updated")

    def open_log_settings(self):
        dialog = LogSettingsDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "Diagnostic Log Settings updated")

    def open_backup_archive_restore(self):
        dialog = BackupArchiveRestoreDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(
                dialog.result_state,
                f"{dialog.result_action} completed for simulator data",
            )

    def open_disk_admin(self):
        dialog = DiskAdminDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            action = "run completed" if dialog.run_now else "schedule updated"
            self._save_system_admin_state(dialog.result_state, f"Disk Admin {action}")

    def open_tools_configuration(self):
        dialog = ToolsConfigurationDialog(self._system_admin_state(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "Remote Tool List updated")

    def _refresh_secs_communication_action(self):
        if not hasattr(self, "secs_enable_action"):
            return
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        enabled = bool(communication["secs_enabled"])
        mode = communication["control_mode"]
        remote = enabled and mode == "Remote"
        self.secs_enable_action.setEnabled(not enabled)
        self.secs_disable_action.setEnabled(enabled and not remote)
        self.secs_offline_action.setEnabled(enabled and not remote and mode != "Offline")
        self.secs_remote_action.setEnabled(enabled and not remote and mode != "Remote")
        self.secs_local_action.setEnabled(enabled and mode != "Local")
        self.secs_e10_action.setEnabled(True)
        for action in (
            self.secs_host_message_action,
            self.secs_sync_clock_action,
            self.secs_upload_action,
            self.secs_download_action,
        ):
            action.setEnabled(enabled)

    def set_secs_communication(self, enabled):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        enabled = bool(enabled)
        if communication["secs_enabled"] == enabled:
            return False
        if not enabled and communication["control_mode"] == "Remote":
            self.statusBar().showMessage(
                "Switch to Online/Local Mode before disabling SECS communication",
                5000,
            )
            return False
        communication["secs_enabled"] = enabled
        if not enabled:
            communication["control_mode"] = "Local"
        self.recipe_store.update_preferences({"communication": communication})
        state = "enabled" if enabled else "disabled"
        self.recipe_store.record_utility_event("SECS", f"Communication {state}")
        self._refresh_secs_communication_action()
        self._refresh_communication_status()
        self.statusBar().showMessage(f"SECS communication {state} (simulated)", 5000)
        return True

    def toggle_secs_communication(self):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        return self.set_secs_communication(not communication["secs_enabled"])

    def enable_optics_for_manual_alignment(self):
        """Remote manual alignment may change optics for this wafer only."""
        action = getattr(self, "optics_toolbar_action", None)
        if action is not None:
            action.setChecked(True)
        for widget in getattr(self, "optics_toolbar_widgets", []):
            widget.setEnabled(True)
        self._load_toolbar_optics(self._current_toolbar_optics())
        self.apply_optics_button.setEnabled(not self.optics_engaged)

    def set_secs_control_mode(self, mode):
        requested_mode = {"Remote": "Remote", "Offline": "Offline"}.get(mode, "Local")
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if not communication["secs_enabled"]:
            self.statusBar().showMessage(
                "Enable SECS communication before changing the control mode",
                5000,
            )
            return False
        if communication["control_mode"] == "Remote" and requested_mode != "Local":
            self.statusBar().showMessage(
                "Remote SECS control can only be switched to Online/Local Mode",
                5000,
            )
            return False
        if communication["control_mode"] == requested_mode:
            self._refresh_secs_communication_action()
            return True
        communication["control_mode"] = requested_mode
        self.recipe_store.update_preferences({"communication": communication})
        label = {
            "Remote": "Online/Remote",
            "Offline": "Offline",
        }.get(requested_mode, "Online/Local")
        self.recipe_store.record_utility_event("SECS", f"Control mode changed to {label}")
        self._refresh_secs_communication_action()
        self._refresh_communication_status()
        self.statusBar().showMessage(f"SECS {label} (simulated)", 5000)
        return True

    def synchronize_host_clock(self):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if not communication["secs_enabled"]:
            QMessageBox.information(
                self,
                "SECS Operations",
                "Enable SECS communication before synchronizing the host clock.",
            )
            return
        state = self._system_admin_state()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        state.setdefault("host_messages", []).append(
            {"time": timestamp, "message": "Clock synchronized with simulated host"}
        )
        self._save_system_admin_state(state, f"SECS host clock synchronized at {timestamp}")

    def open_secs_operations(self, initial_tab=None, require_communication=True, program_direction=None):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if require_communication and not communication["secs_enabled"]:
            QMessageBox.information(
                self,
                "SECS Operations",
                "Enable SECS communication before sending host messages or process programs.",
            )
            return
        dialog = SecsOperationsDialog(
            self._system_admin_state(),
            recipes=self.recipe_store.list_recipes(),
            parent=self,
            program_direction=program_direction,
        )
        if initial_tab is not None:
            dialog.tabs.setCurrentIndex(max(0, min(dialog.tabs.count() - 1, int(initial_tab))))
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self._save_system_admin_state(dialog.result_state, "SECS operation queued to simulated host")

    def _refresh_transfer_service_action(self):
        if not hasattr(self, "transfer_service_action"):
            return
        state = normalized_data_transfer(self.recipe_store.get_preferences().get("data_transfer"))
        self.transfer_service_action.setText("Shut Down" if state["running"] else "Start Up")

    def open_transfer_configuration(self):
        state = self.recipe_store.get_preferences().get("data_transfer", {})
        dialog = TransferConfigurationDialog(state, self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def open_transfer_queue(self):
        before = {item.get("id") for item in self.recipe_store.list_transfer_items()}
        state = self.recipe_store.get_preferences().get("data_transfer", {})
        dialog = DataTransferQueueDialog(self.recipe_store.list_transfer_items(), state, self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        after = {item.get("id") for item in dialog.result_items}
        for item_id in before - after:
            self.recipe_store.remove_transfer_item(item_id)
        for item in dialog.result_items:
            self.recipe_store.save_transfer_item(item)
        self._refresh_communication_status()

    def toggle_transfer_service(self):
        state = normalized_data_transfer(self.recipe_store.get_preferences().get("data_transfer"))
        state["running"] = not state["running"]
        self.recipe_store.update_preferences({"data_transfer": state})
        label = "started" if state["running"] else "stopped"
        self.recipe_store.record_utility_event("Data Transfer", f"Data Transfer service {label}")
        self._refresh_transfer_service_action()
        self._refresh_communication_status()
        self.statusBar().showMessage(f"Data Transfer service {label} (simulated)", 5000)

    def open_alarm_center(self):
        communication = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        dialog = AlarmCenterDialog(
            self.alarm_events,
            self,
            control_mode=communication["control_mode"],
            remote_clear_allowed=self._remote_clear_alarms_allowed(),
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.alarm_events = list(dialog.result_alarms)
        active = sum(1 for item in self.alarm_events if item.get("status") == "Active")
        self._refresh_alarm_alert_state()
        self.statusBar().showMessage(f"Alarm Center closed; {active} active alert(s)")

    def _remote_clear_alarms_allowed(self):
        preferences = self.recipe_store.get_preferences()
        equipment = preferences.get("equipment_constants", {})
        if not bool(equipment.get("remote_clear_alarms", True)):
            return False
        security = self._system_admin_state()["security"]
        if not security.get("enabled", True):
            return True
        current_user = security.get("current_user", "")
        user = next(
            (item for item in security.get("users", []) if item.get("username") == current_user),
            None,
        )
        levels = {"Operator": 0, "Engineer": 1, "Expert": 2, "System Administrator": 3}
        required = security.get("privileges", {}).get("Remote Mode Clear Alarms", "Expert")
        return bool(user) and levels.get(user.get("access", "Operator"), 0) >= levels.get(required, 2)

    def _refresh_alarm_alert_state(self):
        active = sum(1 for item in self.alarm_events if item.get("status") == "Active")
        enabled = active > 0
        if hasattr(self, "alarm_action"):
            self.alarm_action.setEnabled(True)
        if hasattr(self, "alarm_button"):
            self.alarm_button.setEnabled(True)
            self.alarm_button.setToolTip(
                f"Alarm Alert: open interlock and alarm status. {active} active alarm(s)."
                if enabled
                else "Alarm Alert: open interlock and alarm status. No active alarms."
            )
            self.alarm_button.setIcon(self._alarm_alert_icon(enabled))

    def set_alarm_event(
        self,
        name: str,
        *,
        category="SECS",
        clearable=True,
        active=True,
        description="",
        corrective_action="",
    ):
        event = next((item for item in self.alarm_events if item.get("name") == name), None)
        if event is None:
            event = {"name": name}
            self.alarm_events.append(event)
        event.update(
            {
                "category": category,
                "clearable": bool(clearable),
                "status": "Active" if active else "Inactive",
                "description": description,
                "corrective_action": corrective_action,
            }
        )
        self._refresh_alarm_alert_state()

    def _refresh_wafer_status(self):
        if hasattr(self, "edit_care_areas_action") and hasattr(self, "workspace_pages"):
            self._refresh_care_area_action()
        for page in getattr(self, "workspace_pages", {}).values():
            if isinstance(page, TestsSetupDialog):
                page._refresh_external_wafer_context()
        if not hasattr(self, "wafer_status_symbol"):
            return
        loaded = bool(self.wafer_runtime_state.get("wafer_loaded"))
        aligned = bool(self.wafer_runtime_state.get("wafer_aligned"))
        state = "aligned" if loaded and aligned else "loaded" if loaded else "empty"
        port = self.wafer_runtime_state.get("wafer_source_port") or self.wafer_runtime_state.get("selected_port", "-")
        selected_slots = self.wafer_runtime_state.get("selected_slots", {})
        slot = self.wafer_runtime_state.get("wafer_source_slot") or selected_slots.get(port, "-")
        tooltip = "No wafer is loaded on the stage."
        if aligned:
            tooltip = f"Wafer Aligned\nPort {port}, Slot {slot}"
        elif loaded:
            tooltip = f"Wafer Loaded\nPort {port}, Slot {slot}"
        self.wafer_status_symbol.setPixmap(self._status_symbol_pixmap("wafer", state))
        self.wafer_status_symbol.setProperty("statusState", state)
        self.wafer_status_symbol.setToolTip(tooltip)
        self.wafer_status_label.setText("Wafer ALIGNED" if aligned else "Wafer LOADED" if loaded else "Wafer EMPTY")
        self.wafer_status_label.setToolTip(tooltip)

    def _refresh_communication_status(self):
        if not hasattr(self, "secs_status_label"):
            return
        state = normalized_communication_status(
            self.recipe_store.get_preferences().get("communication")
        )
        if not state["secs_enabled"]:
            secs_state, secs_text = "disabled", "SECS DISABLED"
            secs_tip = "ISECS: SECS host communication is disabled."
        elif not state.get("secs_connected", True):
            secs_state, secs_text = "disconnected", "SECS DISCONNECTED"
            secs_tip = "ISECS: SECS disconnected."
        elif state["control_mode"] == "Remote":
            secs_state, secs_text = "remote", "SECS REMOTE"
            secs_tip = "ISECS: SECS Online Remote. Switch to Online/Local Mode from Tools > SECS."
        elif state["control_mode"] == "Offline":
            secs_state, secs_text = "offline", "SECS OFFLINE"
            secs_tip = "ISECS: SECS communication is enabled and the equipment is offline."
        else:
            secs_state, secs_text = "local", "SECS LOCAL"
            secs_tip = "ISECS: SECS Online Local."
        self.secs_status_symbol.setPixmap(self._status_symbol_pixmap("secs", secs_state))
        self.secs_status_symbol.setProperty("statusState", secs_state)
        self.secs_status_symbol.setToolTip(secs_tip)
        self.secs_status_label.setText(secs_text)
        self.secs_status_label.setToolTip(secs_tip)

        transfer = normalized_data_transfer(
            self.recipe_store.get_preferences().get("data_transfer")
        )
        queue = self.recipe_store.list_transfer_items()
        has_progress = any(item.get("status") in {"In Progress", "Transferring"} for item in queue)
        has_failure = any(item.get("status") == "Failed" for item in queue)
        if not transfer["running"] or not state["ilink_enabled"]:
            ilink_state, ilink_text = "shutdown", "ILink SHUTDOWN"
            ilink_tip = "ILink Data Transfer Shutdown. Data transfer was shut down from Tools > Data Transfer."
        elif not state.get("ilink_connected", True):
            ilink_state, ilink_text = "failure", "ILink FAILURE"
            ilink_tip = "ILink Data Transfer Failure. Check connectivity, configuration, translator, or data."
        elif has_progress:
            ilink_state, ilink_text = "progress", "ILink TRANSFER"
            ilink_tip = "ILink Data Transfer in Progress. The Inspector/ILink is currently transferring data."
        elif has_failure:
            ilink_state, ilink_text = "warning", "ILink WARNING"
            ilink_tip = "ILink ready for Data Transfer. Check the transfer dialog for past failures."
        else:
            ilink_state, ilink_text = "ready", "ILink READY"
            ilink_tip = "ILink ready for Data Transfer. The Inspector/ILink is ready to receive a request for data transfer."
        self.ilink_status_symbol.setPixmap(self._status_symbol_pixmap("ilink", ilink_state))
        self.ilink_status_symbol.setProperty("statusState", ilink_state)
        self.ilink_status_symbol.setToolTip(ilink_tip)
        self.ilink_status_label.setText(ilink_text)
        self.ilink_status_label.setToolTip(ilink_tip)
        self._refresh_snapshot_review_action()

    def open_communication_status(self):
        state = self.recipe_store.get_preferences().get("communication")
        dialog = CommunicationStatusDialog(state, self)
        if (dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()) == QDialog.Accepted:
            self.recipe_store.update_preferences({"communication": dialog.result_status})
            self._refresh_secs_communication_action()
            self._refresh_communication_status()
            self.statusBar().showMessage("SECS / ILink simulation status updated", 5000)

    def open_print_on_run(self):
        settings = self.recipe_store.get_preferences().get("print_on_run", {})
        dialog = PrintOnRunDialog(settings, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_settings is not None:
            self.recipe_store.update_preferences({"print_on_run": dialog.result_settings})
            self.statusBar().showMessage("Print on Run preferences updated", 5000)

    def open_display_colors(self):
        dialog = SamplePlanColorsDialog(self.display_color_scheme, self)
        dialog.on_apply = self.apply_display_colors
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        dialog.deleteLater()

    def apply_display_colors(self, scheme):
        from .modules.inspection_tests.sample_plan import SamplePlanDialog

        self.recipe_store.update_preferences({"display_colors": scheme})
        self.display_color_scheme = deepcopy(scheme)
        for plan in self.findChildren(SamplePlanDialog):
            plan._sync_colors()
        self.update()
        self.statusBar().showMessage("Display color preferences updated", 5000)

    def _sync_live_wafer_handling(self):
        dialog = getattr(self, "_wafer_handling_dialog", None)
        if dialog is None:
            return
        try:
            self.wafer_runtime_state = dialog.result_state()
        except RuntimeError:
            self._wafer_handling_dialog = None

    def _update_alignment_runtime(self, aligned):
        runtime = self.wafer_runtime_state
        runtime["required_orientation"] = self._active_orientation_key()
        runtime["wafer_aligned"] = bool(runtime.get("wafer_loaded") and aligned)
        port, slot = runtime.get("wafer_source_port"), runtime.get("wafer_source_slot")
        slots = runtime.get("slot_states") or {}
        states = slots.get(port) or slots.get(str(port)) or {}
        key = slot if slot in states else str(slot)
        if states.get(key) in ("Loaded", "Aligned"):
            states[key] = "Aligned" if runtime["wafer_aligned"] else "Loaded"
        handling = getattr(self, "_wafer_handling_dialog", None)
        if handling is not None:
            handling.orientation_combo.setCurrentText(runtime["required_orientation"])
            handling.wafer_aligned = runtime["wafer_aligned"]
            handling.alignment_sites_defined = bool(self.current_recipe["alignment"].get("sites_defined"))
            handling.slot_states = deepcopy(slots)
            handling._refresh_all()
        self._refresh_wafer_status()

    def open_alignment_menu(self):
        self._sync_live_wafer_handling()
        wafer_type = self._current_wafer_properties().get("type", "Patterned")
        if wafer_type == "Blank":
            QMessageBox.information(
                self,
                "Wafer Alignment",
                "Blank wafers do not require alignment. Continue with Inspection Setup.",
            )
            return False
        if not self.wafer_runtime_state.get("wafer_loaded"):
            QMessageBox.warning(
                self,
                "Wafer Alignment",
                "Load a wafer onto the stage before opening Alignment.",
            )
            return False
        self.alignment_context_active = True
        self.image_display_action.setEnabled(True)
        alignment_state = dict(self.current_recipe.get("alignment", {}))
        if self.current_recipe.get("status") == "Valid" and not self.current_recipe.get("orientation_setups"):
            alignment_state.setdefault("sites_defined", True)
            alignment_state.setdefault("mode", "DF")
        alignment_state["_derivative"] = bool(
            self.current_recipe.get("recipe_type") == "Derivative"
            or self.current_recipe.get("derived_from")
        )
        alignment_state["_test_optics_defined"] = any(
            test.get("mode") != "No Test" for test in self.current_recipe.get("tests", [])
        )
        config_path = self.recipe_store.path.with_name("config.xml")
        alignment_state["_manual_alignment_enabled"] = manual_alignment_enabled(
            self.recipe_store.get_preferences(),
            config_path,
        )
        alignment_state["_alignment_failed"] = bool(
            self.current_recipe.get("alignment_failed", False)
        )
        alignment_state["_registration_failed"] = (
            self.current_recipe.get("alignment_failure_kind") == "registration"
        )
        alignment_state["_temporary_alignment_enabled"] = temporary_alignment_enabled(
            self.recipe_store.get_preferences(),
            config_path,
        )
        alignment_state["_orientation"] = self._active_orientation_key(self.current_recipe)
        alignment_state["_orientation_states"] = {
            key: profile.get("alignment") or {}
            for key, profile in (self.current_recipe.get("orientation_setups") or {}).items()
        }
        alignment = AlignmentMenuDialog(alignment_state=alignment_state)
        preset = self.inspection_optics_files.get("DefaultAlignmentLowMag")
        if preset:
            self.inspection_pixel_size = None
            alignment.image_display.apply_inspection_profile("DefaultAlignmentLowMag", preset)
            camera = self._live_image_display()
            if camera is not None:
                camera.apply_inspection_profile("DefaultAlignmentLowMag", preset)

        def save_alignment(page):
            if page.alignment_result:
                self.current_recipe["alignment"] = recipe_alignment_without_temporary(
                    page.alignment_result
                )
                self._store_active_orientation_setup(self.current_recipe)
                if self.current_recipe.get("dbb", {}).get("registered"):
                    self.current_recipe["dbb"]["registered"] = False
                    self.current_recipe["dbb"]["registration_verified"] = False
                self.current_recipe["dirty"] = True

        def switch_orientation(target):
            old_map = self.workspace_pages.get("wafer_map")
            if getattr(old_map, "changed", False):
                QMessageBox.warning(alignment, "Wafer Map", "Finish or cancel pending Wafer Map edits before rotating.")
                return None
            if old_map is not None:
                self.workspace_pages.pop("wafer_map")
                self.workspace_stack.removeWidget(old_map)
                old_map.deleteLater()
            save_alignment(alignment)
            recipe = self.current_recipe
            self._switch_orientation_setup(recipe, target)
            recipe["alignment_master_orientation"] = target
            state = recipe["alignment"]
            aligned = bool(state.get("sites_defined"))
            if state:
                state["aligned"] = aligned
            self._update_alignment_runtime(aligned)
            message = "Wafer aligned." if aligned else "Define alignment sites."
            self._set_current_recipe(recipe, message=f"{self._orientation_label(target)} - {message}")
            tests = self.workspace_pages.get("tests")
            if isinstance(tests, TestsSetupDialog):
                tests.wafer_orientation = self._orientation_label(target)
                tests._refresh_external_wafer_context()
            return deepcopy(state)

        alignment.switch_orientation = switch_orientation

        def apply_alignment(page):
            if page.alignment_result:
                save_alignment(page)
                self._update_alignment_runtime(page.alignment_result.get("aligned"))
                self._set_current_recipe(
                    self.current_recipe,
                    message="Wafer alignment complete. Proceed to Wafer Map setup.",
                )
            else:
                self.statusBar().showMessage("Wafer Alignment closed without changes", 5000)
            return "setup"

        self.statusBar().showMessage(
            "Wafer Alignment opened in the main workspace."
        )
        return self._show_workspace_dialog(
            "alignment",
            alignment,
            on_accept=apply_alignment,
            return_route="setup",
        )

    def open_wafer_properties(self):
        dialog = WaferPropertiesDialog(self._current_wafer_properties(), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_properties:
            old_orientation = self._current_wafer_properties().get("orientation", "Down (180 deg.)")
            properties = deepcopy(dialog.result_properties)
            orientation_changed = properties.pop("orientation_changed", False)
            type_changed = properties.pop("type_changed", False)
            updated = deepcopy(self.current_recipe)
            merged = deepcopy(updated.get("wafer_properties") or {})
            merged.update(properties)
            updated["wafer_properties"] = normalize_wafer_properties(merged)
            self._apply_wafer_property_dependencies(
                updated, orientation_changed=orientation_changed, type_changed=type_changed,
                old_orientation=old_orientation,
            )
            updated["dirty"] = True
            if orientation_changed:
                degrees = self._orientation_degrees(properties["orientation"])
                suggested = deepcopy(updated)
                suggested["inspection"] = f"{self.current_recipe.get('inspection', 'Recipe')}_{degrees}"
                save_dialog = SaveInspectionDialog(
                    suggested,
                    recipe_store=self.recipe_store,
                    parent=self,
                )
                save_result = save_dialog.exec() if hasattr(save_dialog, "exec") else save_dialog.exec_()
                if save_result != QDialog.Accepted or not save_dialog.recipe_values:
                    self.statusBar().showMessage("Wafer orientation change cancelled; original recipe retained")
                    return False
                confirmed, existing_id = self._confirm_recipe_destination(save_dialog.recipe_values)
                if not confirmed:
                    self.statusBar().showMessage("Wafer orientation change cancelled; original recipe retained")
                    return False
                saved = self.recipe_store.duplicate_recipe(
                    updated, save_dialog.recipe_values["inspection"], derivative=False,
                )
                if existing_id:
                    saved["id"] = existing_id
                saved.update(save_dialog.recipe_values)
                saved["path"] = str(
                    self.recipe_store.path.parent / "Recipes" / saved["device"]
                    / saved["step"] / saved["inspection"]
                )
                saved = self.recipe_store.save_recipe(
                    saved, event="Save Rotated Inspection",
                    detail=f"Wafer orientation changed to {degrees} degrees",
                )
                self._discard_geometry_pages(include_map=True)
                self._set_current_recipe(saved, message=f"Saved rotated inspection {saved['inspection']}")
                return False
            if type_changed:
                self._discard_geometry_pages(include_map=True)
            self._set_current_recipe(updated, message="Updated wafer properties; save required")
        return False

    def open_wafer_map(self):
        self._sync_live_wafer_handling()
        wafer_type = self._current_wafer_properties().get("type", "Patterned")
        if wafer_type == "Blank":
            QMessageBox.information(
                self,
                "Wafermap",
                "Blank wafers do not require a wafermap. Continue with Inspection Setup.",
            )
            return False
        previous_map = deepcopy(self.current_recipe.get("wafer_map") or {})
        dialog = WaferMapSetupDialog(self, state=previous_map)
        recipe_id = self.current_recipe.get("id")

        def commit_corner(tests):
            if self.workspace_pages.get("wafer_map") is not dialog or self.current_recipe.get("id") != recipe_id:
                return
            self._discard_geometry_pages()
            self.current_recipe["tests"] = tests
            self.current_recipe["test_setup_valid"] = False
            self.current_recipe["status"] = "Incomplete"
            self.current_recipe["state"] = "Die corner adjusted. Verify test geometry and sample plan."
            self._apply_wafer_map(dialog, previous_map)
            previous_map.clear()
            previous_map.update(dialog.result_state())
            dialog.changed = False

        dialog.on_corner_committed = commit_corner
        orientation, mark = self._wafer_map_fiducial()
        dialog.set_wafer_context(orientation, mark, self._wafer_diameter_mm())
        from puma_ui.modules.stage_link import current_stage

        stage_x, stage_y = current_stage()
        dialog.set_stage_position(stage_x, stage_y, source="link")
        self.statusBar().showMessage("Wafermap View displayed")
        return self._show_workspace_dialog(
            "wafer_map",
            dialog,
            on_accept=lambda page: self._apply_wafer_map(page, previous_map),
            on_reject=self._close_wafer_map,
            return_route="setup",
        )

    def _apply_wafer_map(self, dialog, previous_map):
        if dialog.changed:
            updated_map = dialog.result_state()
            if dialog.die_values_redefined:
                self._discard_geometry_pages()
                for test in self.current_recipe.get("tests", []):
                    if test.get("mode") != "No Test":
                        test["status"] = "Incomplete"
                self.current_recipe["test_setup_valid"] = False
                self.current_recipe["status"] = "Incomplete"
                self.current_recipe["state"] = "Die pattern redefined. Validate inspection tests."
                dialog.die_values_redefined = False
            self.current_recipe["wafer_map"] = updated_map
            self._store_active_orientation_setup(self.current_recipe)
            if previous_map != updated_map and self.current_recipe.get("dbb", {}).get("registered"):
                self.current_recipe["dbb"]["registered"] = False
                self.current_recipe["dbb"]["registration_verified"] = False
            defect_data_detached = self._detach_defect_data_for_geometry_change(
                self.current_recipe,
                previous_map,
                updated_map,
            )
            self.current_recipe["dirty"] = True
            message = "Wafermap updated; save required"
            if defect_data_detached:
                message += ". Attached defect data was detached after the geometry change"
            self._set_current_recipe(self.current_recipe, message=message)

    def _close_wafer_map(self, dialog):
        self.statusBar().showMessage("Wafermap View closed")

    def open_design_registration(self):
        wafer_map = self.current_recipe.get("wafer_map", {})
        prerequisites = []
        if not self.current_recipe.get("alignment", {}).get("sites_defined"):
            prerequisites.append("wafer alignment")
        if not wafer_map.get("reticle_qualification"):
            prerequisites.append("reticle boundary")
        if not self.current_recipe.get("pixel_perfect_enabled", True):
            prerequisites.append("Pixel Perfect")
        if prerequisites and not self._has_loaded_recipe():
            QMessageBox.warning(
                self,
                "Design Registration",
                "Complete or enable the following before Design Registration: " + ", ".join(prerequisites),
            )
            return
        dialog = DesignRegistrationDialog(
            self.current_recipe.get("dbb"),
            recipe_device=self.current_recipe.get("device", ""),
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self.current_recipe["dbb"] = dialog.result_state
            self.current_recipe["dirty"] = True
            self._set_current_recipe(self.current_recipe, message="Design Registration verified; save required")

    def open_dbc_setup(self):
        state = normalized_dbb_state(self.current_recipe.get("dbb"))
        if not state["registered"] and not self._has_loaded_recipe():
            QMessageBox.warning(self, "DBC Setup", "Complete Design Registration before editing DBC examples.")
            return
        dialog = DBCSetupDialog(state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self.current_recipe["dbb"] = dialog.result_state
            self.current_recipe["dirty"] = True
            self._set_current_recipe(self.current_recipe, message="DBC examples and bins updated; save required")

    def open_dbb_setup(self):
        state = normalized_dbb_state(self.current_recipe.get("dbb"))
        if not state["registered"] and not self._has_loaded_recipe():
            QMessageBox.warning(self, "Design Based Binning", "Complete Design Registration before DBB setup.")
            return
        dialog = DBBSetupDialog(state, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_state is not None:
            self.current_recipe["dbb"] = dialog.result_state
            self.current_recipe["dirty"] = True
            enabled = "enabled" if dialog.result_state["enabled"] else "disabled"
            self._set_current_recipe(self.current_recipe, message=f"Design Based Binning {enabled}; save required")

    def open_die_corner_zoom(self):
        dialog = DieCornerZoomDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.statusBar().showMessage("Die Corner high mag image closed")

    def open_wafer_map_zoom(self):
        blank = bool(getattr(getattr(self, "overview_wafer_map", None), "blank", False))
        dialog = WaferMapZoomDialog(self, blank=blank)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.statusBar().showMessage("Wafer Map image closed")

    def open_noise_box_zoom(self, index=0):
        preview = self.test_overview_contexts[index]["noise_box_preview"]
        expand = preview.width() == 78
        preview.setFixedSize(158 if expand else 78, 220 if expand else 118)
        preview.setToolTip("Click the magnifier to restore the preview" if expand
                           else "Click the magnifier to view the PILO Noise Box images")

    def open_care_area_zoom(self, index=0):
        source = self.test_overview_contexts[index]["care_preview"]
        preview = CareAreasPreview(460, 460, show_magnifier=False)
        preview.rectangles = source.rectangles
        preview.wafer = source.wafer
        preview.aspect = source.aspect
        dialog = OverviewPreviewDialog(
            f"Test {index + 1} - Care Areas (Read Only)",
            preview,
            self,
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        self.statusBar().showMessage("Care Area image closed")

    def _config_laser_power_sensitive(self) -> bool:
        preferences = self.recipe_store.get_preferences()
        config_path = self.recipe_store.path.with_name("config.xml")
        return config_laser_power_sensitive(preferences, config_path)

    def _apply_new_recipe_laser_default(self, recipe: dict):
        runtime = self.wafer_runtime_state or {}
        wafer_loaded = bool(runtime.get("wafer_loaded"))
        wafer_sensitive = runtime.get("laser_power_sensitive") if wafer_loaded and "laser_power_sensitive" in runtime else None
        properties = recipe.setdefault("wafer_properties", {})
        properties["laser_power_sensitive"] = new_recipe_laser_power_sensitive(
            wafer_loaded=wafer_loaded,
            wafer_sensitive=None if wafer_sensitive is None else bool(wafer_sensitive),
            config_sensitive=self._config_laser_power_sensitive(),
        )

    def open_wafer_handling(self):
        existing = getattr(self, "_wafer_handling_dialog", None)
        if existing is not None:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    self._sync_live_wafer_handling()
                    return existing
            except RuntimeError:
                self._wafer_handling_dialog = None
        preferences = self.recipe_store.get_preferences()
        config_path = self.recipe_store.path.with_name("config.xml")
        dialog = WaferHandlingDialog(
            self,
            state=self.wafer_runtime_state,
            recipe=self.current_recipe,
            transfer_settings=load_port_transfer_settings(preferences, config_path),
            wafer_id_settings=wafer_id_session_settings(
                preferences,
                preferences.get("equipment_constants"),
                config_path,
            ),
            config_laser_sensitive=self._config_laser_power_sensitive(),
        )
        self._wafer_handling_dialog = dialog
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if getattr(self, "_wafer_handling_dialog", None) is not dialog:
            return
        self._wafer_handling_dialog = None
        result_state = dialog.result_state()
        if result_state is not None:
            self.wafer_runtime_state = result_state
        self._refresh_home_status()
        self._refresh_wafer_status()
        self.statusBar().showMessage("Wafer Handling closed")

    def open_image_display(self):
        self.alignment_context_active = True
        existing = self._live_image_display()
        if existing is not None:
            self._attach_wafer_map_camera(existing)
            existing.show()
            existing.raise_()
            existing.activateWindow()
            self.statusBar().showMessage("Image Display Window opened")
            return

        window = ImageDisplayWindow(self)
        window.setWindowModality(Qt.NonModal)
        window.setSizeGripEnabled(True)
        alignment_page = getattr(self, "workspace_pages", {}).get("alignment")
        source = getattr(alignment_page, "image_display", None)
        if source is None:
            from puma_ui.modules.stage_link import current_stage

            stage_x, stage_y = current_stage()
            window.apply_stage(stage_x, stage_y, from_link=True)
        if source is not None:
            try:
                window.set_alignment_mode(source.alignment_mode)
                window.apply_stage(source.x_edit.text(), source.y_edit.text())
                window.apply_optics_snapshot(source.optics_snapshot())
                window.machine_optics = deepcopy(source.machine_optics)
                alignment_page.bind_image_display(window)
                alignment_page.image_display_window = window
                window.stage_position_changed = alignment_page._mirror_image_display_stage
                window._acquire_image()
            except RuntimeError:
                pass
        self.image_display_window = window
        if self.inspection_pixel_size:
            window.set_inspection_pixel(self.inspection_pixel_size)
        window.show()
        window.raise_()
        window.activateWindow()
        try:
            self._attach_wafer_map_camera(window)
        except RuntimeError:
            pass
        self.statusBar().showMessage("Image Display Window opened")

    def _live_image_display(self):
        window = getattr(self, "image_display_window", None)
        if window is None:
            return None
        try:
            window.isVisible()
        except RuntimeError:
            self.image_display_window = None
            return None
        return window

    def _attach_wafer_map_camera(self, window):
        page = getattr(self, "workspace_pages", {}).get("wafer_map")
        if page is None or not hasattr(page, "attach_camera"):
            return
        page.attach_camera(window)
        if not hasattr(window, "x_edit"):
            return
        try:
            page.set_stage_position(float(window.x_edit.text()), float(window.y_edit.text()), source="camera")
        except (TypeError, ValueError):
            return

    def open_last_alignment_swath_image(self):
        alignment = self.current_recipe.get("alignment") or {}
        images = list(alignment.get("site_images") or [])
        label = images[-1] if images else "Last Alignment Swath (simulated)"
        window = ImageDisplayWindow(self, alignment_mode=alignment.get("mode", "DF"))
        window.setWindowTitle("Last Alignment Swath Image")
        if window.current_image.findText(label) < 0:
            window.current_image.addItem(label)
        window.current_image.setCurrentText(label)
        window._display_current_image(label)
        window.show()
        self.alignment_swath_window = window
        self.statusBar().showMessage("Last Alignment Swath Image opened")
        return window

    def open_review_optics(self):
        def install(values):
            self._load_toolbar_optics(values)
            self._commit_toolbar_optics()
            if self.current_recipe.get("review_optics") != values:
                self.current_recipe["review_optics"] = dict(values)
                self.current_recipe["dirty"] = True
                self._set_current_recipe(self.current_recipe, message="Review optics updated; save required")

        dialog = AdvancedReviewOpticsSettingsDialog(
            self.toolbar_optics.values(self.automatic_light), self.review_optics_files,
            self, on_apply=install,
        )
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def configure_recipe_overview(self):
        test_count = max(1, len(self.current_recipe.get("tests") or []))
        dialog = SelectVisibleRecipeParametersDialog(
            self.visible_recipe_parameters,
            self,
            test_count=test_count,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and dialog.result_parameters:
            self.visible_recipe_parameters = dialog.result_parameters
            self.recipe_store.update_preferences(
                {"visible_recipe_parameters": self.visible_recipe_parameters}
            )
            self._apply_recipe_overview_visibility()
            self.statusBar().showMessage("Updated visible recipe parameters")

    def _apply_recipe_overview_visibility(self):
        for name, widget in self.recipe_overview_sections.items():
            widget.setVisible(self.visible_recipe_parameters.get(name, True))
        for name, widget in self.recipe_overview_groups.items():
            widget.setVisible(self.visible_recipe_parameters.get(name, True))
        for context in self.test_overview_contexts:
            for name, widget in context["groups"].items():
                widget.setVisible(self.visible_recipe_parameters.get(name, True))
        for name, widget in self.recipe_overview_rows.items():
            widget.setVisible(self.visible_recipe_parameters.get(name, True))

    def _apply_recipe_to_overview(self, recipe):
        recipe_status = recipe.get("status", "Incomplete")
        load_save_status = "Nonoptimal" if recipe.get("dirty") and recipe_status == "Valid" else recipe_status
        recipe_updates = {
            "Recipe Name": recipe.get("inspection", ""),
            "Device Name": recipe.get("device", ""),
            "Layer Name": recipe.get("step", ""),
            "Recipe Type": recipe.get("recipe_type", ""),
            "Approval": recipe.get("approval", ""),
        }
        creation_updates = {
            "Creation Time": recipe.get("date_created", ""),
            "Last Modification": recipe.get("last_modified", ""),
            "Software Version": recipe.get("software_version", ""),
        }
        status_updates = {
            "Validation Status": self._load_save_status_definition(recipe, load_save_status),
        }

        self._set_label_group_values(self.recipe_property_labels, recipe_updates)
        self._set_label_group_values(self.creation_property_labels, creation_updates)
        self._set_label_group_values(self.load_save_status_labels, status_updates)
        stored_wafer_properties = recipe.get("wafer_properties")
        recipe["wafer_properties"] = normalize_wafer_properties(stored_wafer_properties or {})
        self._apply_wafer_properties(recipe["wafer_properties"])
        wafer_map = recipe.get("wafer_map") or {}
        self._apply_wafer_map_to_overview(wafer_map)
        tests = list(recipe.get("tests") or [{}])
        self.selected_test_index = min(self.selected_test_index, len(tests) - 1)
        self._sync_recipe_test_sections(tests)
        for index, test in enumerate(tests):
            self._apply_test_to_overview(test, index)
        self._apply_wafer_post_processing_to_overview(recipe)
        self._apply_recipe_overview_visibility()
        self._sync_blank_recipe_overview(recipe)

        alignment = recipe.get("alignment") or {}
        self._apply_alignment_to_overview(recipe)
        self._apply_registration_sites_to_overview(recipe)
        self._set_label_group_values(
            self.design_file_labels,
            {"Selected RDF": (recipe.get("dbb") or {}).get("rdf_file") or "-"},
        )
        derivative_reference_pending = (
            alignment.get("derivative_origin_reselection_required")
            and not alignment.get("derivative_origin_reselected")
        )
        alignment_status = self._overview_component_status(
            None if derivative_reference_pending else alignment.get("status"),
            ready=(
                bool(alignment.get("sites_defined"))
                and not derivative_reference_pending
            ),
            invalid=bool(recipe.get("alignment_failed")),
        )
        wafer_properties = recipe.get("wafer_properties") or {}
        blank_wafer = wafer_properties.get("type") == "Blank"
        die_ready = blank_wafer or bool(wafer_map.get("die_pattern_defined"))
        geometry_invalid = bool(wafer_map.get("die_corner_adjustment_required"))
        die_status = self._overview_component_status(
            wafer_map.get("die_layout_status"),
            ready=die_ready,
            invalid=geometry_invalid,
        )
        map_status = self._overview_component_status(
            wafer_map.get("status"),
            ready=die_ready,
            invalid=geometry_invalid,
        )
        if blank_wafer:
            alignment_status = die_status = map_status = "Valid"
        wafer_status = "valid" if recipe.get("status") == "Valid" and stored_wafer_properties else "incomplete"
        if hasattr(self, "load_save_status_combo"):
            combo_index = self.load_save_status_combo.findText(str(load_save_status or "Incomplete"))
            self.load_save_status_combo.setCurrentIndex(combo_index if combo_index >= 0 else 0)
        for name, status in {
            "Load/Save Status": load_save_status,
            "Wafer Properties": wafer_status,
            "Alignment": alignment_status,
            "Die Layout": die_status,
            "Wafer Map": map_status,
        }.items():
            dot = self.overview_status_dots.get(name)
            if dot:
                dot.set_status(status)

    _LOADED_ALIGNED_OVERVIEW_LINKS = {
        "Die Layout",
        "Wafer Map",
        "Fourier Filter",
        "Illumination Level Optimization",
        "Light Level Sensitivity",
        "Care Areas",
    }

    def _wafer_is_loaded_and_aligned(self) -> bool:
        runtime = getattr(self, "wafer_runtime_state", None) or {}
        return bool(runtime.get("wafer_loaded") and runtime.get("wafer_aligned"))

    def _guard_loaded_link(self, title: str, callback):
        def open_link(*_args, title=title, callback=callback):
            if not (getattr(self, "wafer_runtime_state", None) or {}).get("wafer_loaded"):
                self.statusBar().showMessage(f"Load a wafer before opening {title}.")
                return
            return callback()

        return open_link

    def _guard_loaded_aligned_link(self, title: str, callback):
        def open_link(*_args, title=title, callback=callback):
            if title == "Care Areas":
                issue = self._care_area_wafer_issue()
                if issue:
                    self.statusBar().showMessage(issue)
                    return
                return callback()
            if (self.current_recipe.get("wafer_properties") or {}).get("type") == "Blank":
                return callback()
            if not self._wafer_is_loaded_and_aligned():
                self.statusBar().showMessage(
                    f"Load and align the wafer before opening {title}."
                )
                return
            return callback()

        return open_link

    @staticmethod
    def _overview_component_status(explicit_status, *, ready: bool, invalid: bool = False) -> str:
        text = str(explicit_status or "").strip().lower().replace(" ", "")
        if invalid or any(word in text for word in ("invalid", "failed", "error")):
            return "Invalid"
        if "nonoptimal" in text or "non-optimal" in text:
            return "Nonoptimal"
        if ready or any(word in text for word in ("valid", "complete", "qualified", "passed")):
            return "Valid"
        return "Incomplete"

    def _apply_alignment_to_overview(self, recipe):
        active = self._active_orientation_key(recipe)
        profiles = recipe.get("orientation_setups") or {}
        for angle in self.alignment_angle_labels:
            profile = recipe if str(angle) == active else profiles.get(str(angle)) or {}
            alignment = profile.get("alignment") or {}
            scores = alignment.get("scores") or (recipe.get("alignment") or {}).get("scores") or {}
            angle_data = scores.get(str(angle)) or scores.get(angle) or {}
            mode = angle_data.get("type") or angle_data.get("mode")
            if not mode and alignment.get("sites_defined"):
                mode = alignment.get("mode")
            if angle in (0, 270):
                self.extra_alignment_sections[angle].setVisible(
                    not self._overview_is_blank_recipe(recipe) and bool(angle_data or alignment.get("sites_defined"))
                )
            values = {
                "Type": mode or "-",
                "DF Scores": angle_data.get("df_scores") or "-",
                "Uniqueness": angle_data.get("uniqueness") or "-",
                "Sharpness": angle_data.get("sharpness") or "-",
                "Features": angle_data.get("features") or "-",
            }
            for field, value in values.items():
                label = self.alignment_overview_labels.get((angle, field))
                if label is not None:
                    label.setText(str(value))
                    label.setToolTip(str(value))
            header = getattr(self, "alignment_angle_labels", {}).get(angle)
            if header is not None:
                header.setText(
                    f"Type {mode} at {angle}°" if mode else f"Type at {angle}°"
                )

    def _apply_registration_sites_to_overview(self, recipe):
        sites = list(recipe.get("registration_sites") or [])
        if not sites:
            sites = list((recipe.get("xp_offline") or {}).get("registration_sites") or [])
        counts = {180: 0, 90: 0}
        for site in sites:
            orientation = str(site.get("orientation", site.get("angle", 180)))
            angle = 90 if "90" in orientation else 180
            counts[angle] += 1
        for index, angle in enumerate((180, 90)):
            if index < len(self.registration_site_overview_labels):
                count = counts[angle]
                self.registration_site_overview_labels[index].setText(
                    f"{count} at {angle}°" if count else f"None at {angle}°"
                )

    @staticmethod
    def _overview_orientation(value) -> str:
        text = str(value or "-")
        if "270" in text:
            return "270°"
        if "180" in text or text.lower() == "down":
            return "180°"
        if "90" in text:
            return "90°"
        if text in {"0", "0°"} or text.lower().startswith("up"):
            return "0°"
        return text

    @staticmethod
    def _wafer_map_length(value) -> str:
        """Same 3-decimal length text the wafer map screen prints."""
        try:
            return f"{float(value):.3f}"
        except (TypeError, ValueError):
            return "0.000"

    @staticmethod
    def _overview_focus_offset(test, optics) -> str:
        if isinstance(test, dict) and "focus_offset" in test:
            value = test.get("focus_offset")
        else:
            value = (optics or {}).get("focus_offset", 0)
        try:
            return f"{float(value):.3f} um"
        except (TypeError, ValueError):
            return f"{value} um"

    @staticmethod
    def _overview_rbb_recipe(test) -> str:
        recipe_name = str((test or {}).get("rbb_recipe") or "").strip()
        if recipe_name:
            return recipe_name
        classifier = (test or {}).get("dbb_classifier") or {}
        if isinstance(classifier, dict):
            return str(classifier.get("name") or "-")
        return str(classifier) if classifier else "-"

    @staticmethod
    def _overview_selected_algorithms(sensitivity, channel_index: int) -> str:
        names = []
        for region in ((sensitivity or {}).get("regions") or {}).values():
            for name, settings in (region.get("algorithms") or {}).items():
                if not isinstance(settings, dict) or not settings.get("run"):
                    continue
                segment_run = settings.get("segment_run") or []
                channel_flags = [
                    channel.get("Sensitivity")
                    for channel in segment_run
                    if isinstance(channel, dict) and "Sensitivity" in channel
                ]
                if channel_flags and any(channel_flags) and channel_index < len(segment_run):
                    flags = segment_run[channel_index]
                    if isinstance(flags, dict) and "Sensitivity" in flags and not flags["Sensitivity"]:
                        continue
                if name not in names:
                    names.append(name)
        return ", ".join(names) or "-"

    @staticmethod
    def _overview_number(value, decimals=1):
        try:
            return f"{float(value):,.{decimals}f}"
        except (TypeError, ValueError):
            return "-"

    def _apply_wafer_map_to_overview(self, wafer_map):
        wafer_map = wafer_map or {}
        has_die = any(
            wafer_map.get(key) not in (None, "")
            for key in ("die_pitch_width", "die_pitch_height", "scribe_x", "scribe_y", "die_count")
        ) or bool(wafer_map.get("die_pattern_defined"))
        if not has_die:
            updates = {
                "Die Width": "0.000 um",
                "Die Height": "0.000 um",
                "Reticle Size": "Not used",
                "Street Size": "Not Defined",
                "Inner Die": "No",
                "Valid Dies": "0",
            }
        else:
            pitch_width = self._wafer_map_length(wafer_map.get("die_pitch_width"))
            pitch_height = self._wafer_map_length(wafer_map.get("die_pitch_height"))
            scribe_x = wafer_map.get("scribe_x")
            scribe_y = wafer_map.get("scribe_y")
            if scribe_x in (None, "") and scribe_y in (None, ""):
                street = "Not Defined"
            else:
                street = (
                    f"{self._wafer_map_length(scribe_x)} um x "
                    f"{self._wafer_map_length(scribe_y)} um"
                )
            reticle = (
                f"{wafer_map.get('reticle_width', 1)} x {wafer_map.get('reticle_height', 1)}"
                if wafer_map.get("reticle_qualification")
                else "Not used"
            )
            updates = {
                "Die Width": f"{pitch_width} um",
                "Die Height": f"{pitch_height} um",
                "Reticle Size": reticle,
                "Street Size": street,
                "Inner Die": "Yes" if wafer_map.get("inner_die_defined") else "No",
                "Valid Dies": str(wafer_map.get("die_count", 0)),
            }
        self._set_label_group_values(self.die_layout_labels, updates)

    def _test_overview_values(self, group, label, test_index=0):
        if test_index >= len(self.test_overview_contexts):
            return []
        labels = self.test_overview_contexts[test_index]["labels"]
        return labels.get(group, {}).get(label, [])

    def _set_test_overview_value(self, group, label, value, index=0, *, test_index=0):
        labels = self._test_overview_values(group, label, test_index)
        if index < len(labels):
            labels[index].setText(str(value))
            labels[index].setToolTip(str(value))

    def _apply_test_to_overview(self, test, test_index=0):
        context = self.test_overview_contexts[test_index]
        context["care_preview"].set_test(test)
        present = bool(test)
        optics = test.get("inspection_optics") or {}
        channels = list(test.get("channels") or [])
        light_training = test.get("light_training") or {}
        care_areas = test.get("care_areas") or {}
        sample_plan = test.get("sample_plan") or {}
        sensitivity = test.get("sensitivity") or {}

        ido = test.get("ido_classifier") or {}
        ido_name = ido.get("name", "-") if isinstance(ido, dict) else str(ido or "-")
        properties = {
            "Test Name": test.get("name", "No Test"),
            "Orientation": self._overview_orientation(test.get("orientation")) if present else "-",
            "Light Trained": (
                "Not trained" if not test.get("light_trained")
                else "Trained on simulator" if light_training.get("training_source") == "simulator"
                else "Trained on tool"
            ),
            "Save Patch Images": "Yes" if test.get("save_image_patches") else "No",
            "Save Feature Vectors": "Yes" if test.get("save_feature_vectors") else "No",
            "iDO Classifier": ido_name,
            "RBB Recipe": self._overview_rbb_recipe(test),
            "Dynamic Range": light_training.get("dynamic_range", "Extended") if present else "-",
        }
        for label, value in properties.items():
            self._set_test_overview_value(
                "Test Properties", label, value, test_index=test_index
            )

        inspection_optics = {
            "Magnification\n(Pixel Size)": optics.get("pixel_size", "-"),
            "Focus Offset": self._overview_focus_offset(test, optics) if present else "-",
            "Polarization": optics.get("incident_polarization", "-"),
            "Incidence Angle": optics.get("incidence_angle", "-"),
            "Speed": optics.get("speed", "-"),
        }
        for label, value in inspection_optics.items():
            self._set_test_overview_value(
                "Inspection Optics", label, value, test_index=test_index
            )

        algorithm = str(light_training.get("algorithm") or "")
        legacy = algorithm == "Legacy Light Training"
        box = light_training.get("captured_noise_box" if legacy else "noise_box") or []
        noise_defined = len(box) == 4 and box[2] > 0 and box[3] > 0 and (
            bool(str(light_training.get("noise_box_group") or "").strip())
            or bool(light_training.get("trained"))
        )
        recipe_saved = not bool((self.current_recipe or {}).get("dirty"))
        show_noise_images = (
            present
            and (algorithm.startswith("Puma") or legacy)
            and noise_defined
            and light_training.get("capture_noise_box_image", True)
            and (recipe_saved or light_training.get("trained"))
        )
        noise_preview = context.get("noise_box_preview")
        self._set_test_overview_value(
            "Illumination Level Optimization", "Noise Boxes",
            "CH1, CH2, CH3" if show_noise_images else "-", test_index=test_index,
        )
        if noise_preview is not None:
            noise_preview.images = [
                noise_box_image(channel, box, test.get("care_areas")) for channel in (1, 2, 3)
            ] if show_noise_images else []
            noise_preview.setVisible(show_noise_images)
            noise_preview.update()

        for index in range(3):
            channel = channels[index] if index < len(channels) else {}
            channel_name = channel.get("name", f"{index + 1}")
            enabled = "On" if channel.get("enabled") else "Off"
            collection = context["collection"]
            if index < len(collection.get("channels", [])):
                collection["channels"][index].setText(f"Channel {channel_name} {enabled}")
                collection["polarization"][index].setText(channel.get("polarization", "-"))
                collection["iris"][index].setText(str(channel.get("iris", "-")))
            fourier_label = f"{index + 1} ({['Left', 'Right', 'Center'][index]})"
            self._set_test_overview_value(
                "Fourier Filter", fourier_label,
                "On" if channel.get("use_fourier_filter") else "Off",
                test_index=test_index,
            )
            self._set_test_overview_value(
                "Fourier Filter", "Training Results",
                fourier_channel_training_score(test.get("fourier"), index + 1),
                index,
                test_index=test_index,
            )

        light_channels = list(light_training.get("channels") or channels)[:3]
        light_metrics = [light_channel_metrics(item) for item in light_channels]

        light = context["light_level"]
        light["Light Levels"].set_rows([[m["light_level"] for m in light_metrics] or ["-"]])
        light["Camera Gains"].set_rows([[m["camera_gain"] for m in light_metrics] or ["-"]])
        light["PILO Noise Values"].set_rows([["-1" if legacy else m["pilo_noise"] for m in light_metrics]])
        exposure_mode = light_training.get("dynamic_range") == "Exposure Control"
        rows = list(regional_light_rows(light_channels, exposure_mode))
        for key in ("Exposures", "EDR"):
            name, value = context["light_names"][key], context["light_level"][key]
            active = exposure_mode if key == "Exposures" else not exposure_mode and bool(rows)
            name.setVisible(active)
            value.setVisible(active)
            if not active:
                value.set_rows([])
            elif rows:
                prefix = "Exposures (%)" if exposure_mode else "EDR"
                name.setText("\n".join(f"{prefix}  {region}" for region, _ in rows))
                value.set_rows([values for _, values in rows])
            else:
                name.setText(key)
                value.set_rows([[m["exposure"] or "-" for m in light_metrics] or ["-"]])
        for labels in (context["light_names"], context["light_level"]):
            labels["PILO Noise Values"].setVisible(algorithm.startswith("Puma") or legacy)

        regions = sensitivity.get("regions") or {}
        region_names = list(regions) or ["-"]
        for index in range(3):
            self._set_test_overview_value(
                "Sensitivity", "Selected Algorithms",
                self._overview_selected_algorithms(sensitivity, index),
                index,
                test_index=test_index,
            )
        self._set_test_overview_value(
            "Sensitivity", "Defined Regions", ", ".join(region_names),
            test_index=test_index,
        )
        segmentation = test.get("segmentation") or {}
        self._set_test_overview_value(
            "Sensitivity", "Segmentation", "In Use" if segmentation.get("valid") else "Not in use",
            test_index=test_index,
        )

        defect_filter = sensitivity.get("defect_filters") or {}
        filters_defined = any(
            bool(value) for key, value in defect_filter.items()
            if key != "run_process_noise_filter" and isinstance(value, (int, float))
        ) or bool(defect_filter.get("run_process_noise_filter"))
        visible_regions = [name for name in region_names if name and name != "-"]
        if not visible_regions:
            visible_regions = ["-"]
        region_rows = context.get("defect_filter_rows", {}).get("Region :", [])
        filter_rows = context.get("defect_filter_rows", {}).get("Filters Defined", [])
        for index in range(len(region_rows)):
            shown = index < len(visible_regions)
            region_rows[index].setVisible(shown)
            if index < len(filter_rows):
                filter_rows[index].setVisible(shown)
            if not shown:
                continue
            self._set_test_overview_value(
                "Defect Filters", "Region :", visible_regions[index], index,
                test_index=test_index,
            )
            self._set_test_overview_value(
                "Defect Filters", "Filters Defined", "Yes" if filters_defined else "No", index,
                test_index=test_index,
            )

        border = care_areas.get("border") or {}
        if present and border:
            border_text = "{x} μm × {y} μm".format(
                x=self._overview_number(border.get("x"), 2),
                y=self._overview_number(border.get("y"), 2),
            )
        else:
            border_text = "-"
        context["care_area_border"].setText(border_text)
        if "groups" in care_areas:
            group_count = len(list(care_areas.get("groups") or []))
        elif care_areas.get("group_count") not in (None, ""):
            group_count = care_areas.get("group_count")
        else:
            group_count = "-"
        context["care_area_group_count"].setText(str(group_count))
        blank = (self.current_recipe.get("wafer_properties") or {}).get("type") == "Blank"
        if present and blank and not care_areas.get("groups"):
            context["care_area_border"].setText("-")
            context["care_area_group_count"].setToolTip("Optional. The entire wafer is used by default.")
        else:
            context["care_area_group_count"].setToolTip("")
        if present and blank and "selected_count" not in sample_plan:
            context["sample_plan_label"].setText("Entire Wafer")
            context["sample_plan_dies"].setText("-")
            context["sample_plan_preview"].grid = None
            context["sample_plan_preview"].update()
            return
        context["sample_plan_label"].setText(
            str(sample_plan.get("inspection_type", "-") if present else "-")
        )
        preview = context["sample_plan_preview"]
        preview.grid = InspectionGrid(sample_plan, inspection_layout(self.current_recipe or {})) if present else None
        preview.update()
        context["sample_plan_dies"].setText(
            str(inspectable_die_count(sample_plan, grid=preview.grid)) if present else "-"
        )

    def _apply_wafer_post_processing_to_overview(self, recipe):
        state = recipe.get("wafer_post_processing") or {}
        enabled = [
            str(item.get("name", "")).strip()
            for item in state.get("operations", [])
            if item.get("enabled") and str(item.get("name", "")).strip()
        ]
        configured = bool(state)
        status = (
            "Valid" if recipe.get("wpp_valid")
            else "Incomplete" if configured
            else "Not configured"
        )
        updates = {
            "Processing Status": status,
            "Template": state.get("template_name") or "Default",
            "Enabled Operations": str(len(enabled)),
            "Execution Order": " -> ".join(enabled) if enabled else "None",
        }
        self._set_label_group_values(self.wpp_overview_labels, updates)

    def _set_label_group_values(self, label_map, values):
        for key, value in values.items():
            label = label_map.get(key)
            if label:
                display_value = str(value)
                label.setText(display_value)
                label.setToolTip(display_value)

    def _current_wafer_properties(self):
        """Stored wafer properties, using the same text the properties dialog shows."""
        return normalize_wafer_properties(self.current_recipe.get("wafer_properties") or {})

    @staticmethod
    def _orientation_degrees(orientation):
        text = str(orientation).lower()
        for value in (270, 180, 90, 0):
            if str(value) in text:
                return value
        if "left" in text:
            return 270
        if "right" in text:
            return 90
        if "down" in text:
            return 180
        if "up" in text:
            return 0
        return 180

    @classmethod
    def _orientation_label(cls, orientation):
        return {
            0: "Up (0 deg.)",
            90: "Right (90 deg.)",
            180: "Down (180 deg.)",
            270: "Left (270 deg.)",
        }[cls._orientation_degrees(orientation)]

    def _active_orientation_key(self, recipe=None):
        recipe = recipe or self.current_recipe
        value = recipe.get("active_setup_orientation")
        if value in (None, ""):
            value = (recipe.get("wafer_properties") or {}).get("orientation")
        if value in (None, ""):
            value = self.wafer_runtime_state.get("required_orientation", "180")
        return str(self._orientation_degrees(value))

    def _store_active_orientation_setup(self, recipe, orientation=None):
        key = str(
            self._orientation_degrees(
                orientation if orientation is not None else self._active_orientation_key(recipe)
            )
        )
        profiles = deepcopy(recipe.get("orientation_setups") or {})
        profiles[key] = {
            "alignment": deepcopy(recipe.get("alignment") or {}),
            "wafer_map": deepcopy(recipe.get("wafer_map") or {}),
        }
        recipe["orientation_setups"] = profiles
        recipe["active_setup_orientation"] = key
        return key

    def _switch_orientation_setup(self, recipe, target_orientation):
        source_key = self._active_orientation_key(recipe)
        self._store_active_orientation_setup(recipe, source_key)
        target_key = str(self._orientation_degrees(target_orientation))
        profile = (recipe.get("orientation_setups") or {}).get(target_key)
        if profile:
            recipe["alignment"] = deepcopy(profile.get("alignment") or {})
            recipe["wafer_map"] = deepcopy(profile.get("wafer_map") or {})
        else:
            recipe["alignment"] = {}
            recipe["wafer_map"] = {}
        recipe["active_setup_orientation"] = target_key
        if source_key != target_key:
            self._detach_defect_data_for_geometry_change(recipe)
        recipe["dirty"] = True

    def _all_test_orientation_setups_ready(self, recipe):
        return not orientation_setup_errors(recipe, recipe.get("tests", []))

    @staticmethod
    def _rotate_point(point, side, turns):
        x, y = point
        for _ in range(turns % 4):
            x, y = side - 1 - y, x
        return [x, y]

    @staticmethod
    def _rotate_unit_rect(area, turns):
        x, y, width, height = [float(value) for value in area[:4]]
        for _ in range(turns % 4):
            x, y, width, height = 1.0 - y - height, x, height, width
        return [x, y, width, height] + list(area[4:])

    @staticmethod
    def _sync_poi_attachment(recipe, previous_tests, current_test):
        """Attach a new search lot without losing the original hot spot source."""
        def lots(tests):
            return [(test.get("nano_point_templates") or {}).get("poi_lot") for test in tests]

        previous = lots(previous_tests)
        current = lots(recipe["tests"])
        changes = [i for i, lot in enumerate(current) if lot and lot not in previous]
        if changes:
            index = current_test if current_test in changes else changes[-1]
            recipe.setdefault("npi_source_data", recipe.get("defect_data") or {})
            recipe["defect_data"] = current[index]
        elif "npi_source_data" in recipe and recipe.get("defect_data") not in current:
            recipe["defect_data"] = recipe.pop("npi_source_data")

    @staticmethod
    def _replace_defect_data(recipe, attachment):
        recipe.pop("npi_source_data", None)
        recipe["defect_data"] = dict(attachment)
        # Defect IDs are local to a wafer. Keep completed areas but never reuse old selections.
        for test in recipe.get("tests") or []:
            care = test.get("care_areas") or {}
            care.pop("setup_review_defects", None)
            care.pop("setup_review_filtered", None)

    @staticmethod
    def _detach_defect_data_for_geometry_change(recipe, previous_map=None, updated_map=None):
        if not recipe.get("defect_data"):
            return False
        if previous_map is not None and updated_map is not None:
            geometry_keys = {
                "die_value_mode", "die_pitch_width", "die_pitch_height", "origin_die", "die_corner_stage",
                "adjust_die_corner_mode", "adjusted_die_corner", "inner_die_rows",
                "inner_die_columns",
            }
            if all(previous_map.get(key) == updated_map.get(key) for key in geometry_keys):
                return False
        PumaMainWindow._replace_defect_data(recipe, {})
        return True

    def _apply_wafer_property_dependencies(
        self, recipe, *, orientation_changed, type_changed, old_orientation=None,
    ):
        properties = recipe.get("wafer_properties") or {}
        old_orientation = old_orientation or self._current_wafer_properties().get(
            "orientation", "Down (180 deg.)"
        )
        old_degrees = self._orientation_degrees(old_orientation)
        new_degrees = self._orientation_degrees(properties.get("orientation"))
        turns = ((new_degrees - old_degrees) // 90) % 4
        tests = [t for t in recipe.get("tests") or [] if t.get("mode") != "No Test"]
        if orientation_changed:
            recipe.pop("alignment_master_orientation", None)
            self._detach_defect_data_for_geometry_change(recipe)
            alignment = recipe.setdefault("alignment", {})
            alignment.update({"sites_defined": False, "trained": False, "status": "Incomplete"})
            wafer_map = recipe.setdefault("wafer_map", {})
            coordinates = list(wafer_map.get("invalid_die") or [])
            for name in ("origin_die", "reference_die", "adjusted_die_corner"):
                if wafer_map.get(name):
                    coordinates.append(wafer_map[name])
            side = max([55] + [int(max(point)) for point in coordinates if len(point) >= 2]) + 1
            for name in ("origin_die", "reference_die", "adjusted_die_corner"):
                point = wafer_map.get(name)
                if point and len(point) >= 2:
                    wafer_map[name] = self._rotate_point(point[:2], side, turns)
            wafer_map["invalid_die"] = [
                self._rotate_point(point[:2], side, turns)
                for point in wafer_map.get("invalid_die") or [] if len(point) >= 2
            ]
            if turns % 2:
                wafer_map["reticle_width"], wafer_map["reticle_height"] = (
                    wafer_map.get("reticle_height", 1), wafer_map.get("reticle_width", 1),
                )
            wafer_map["geometry_rotation_degrees"] = (
                int(wafer_map.get("geometry_rotation_degrees", 0)) + turns * 90
            ) % 360
            for test in tests:
                test["fourier_trained"] = False
                test["light_trained"] = False
                if test.get("fourier"):
                    test["fourier"].update(trained=False, analysis_valid=False)
                if test.get("light_training"):
                    test["light_training"]["trained"] = False
                test["status"] = "Incomplete"
                care_areas = test.setdefault("care_areas", {})
                for group in care_areas.get("groups") or []:
                    group["areas"] = [
                        self._rotate_unit_rect(area, turns)
                        for area in group.get("areas") or [] if len(area) >= 4
                    ]
                    aca = group.get("aca") or {}
                    for name in ("search_area", "training_area"):
                        area = aca.get(name)
                        if area and len(area) >= 4:
                            aca[name] = self._rotate_unit_rect(area, turns)
                care_areas["geometry_rotation_degrees"] = (
                    int(care_areas.get("geometry_rotation_degrees", 0)) + turns * 90
                ) % 360
        if type_changed:
            self._detach_defect_data_for_geometry_change(recipe)
            for test in tests:
                test["light_trained"] = False
                test.setdefault("light_training", {})["trained"] = False
                test["status"] = "Incomplete"
                test["validation_errors"] = ["Wafer type changed; test setup must be reviewed."]
        if orientation_changed or type_changed:
            recipe["test_setup_valid"] = False
            recipe["status"] = "Incomplete"
            recipe["state"] = "Wafer properties changed; affected setup components require review."

    def _load_save_status_definition(self, recipe, status: str) -> str:
        normalized = str(status or "Incomplete")
        if normalized == "Valid":
            validated_on = recipe.get("validation_date") or recipe.get("last_modified") or ""
            when = f" on {validated_on}" if validated_on else ""
            return f"<b>Valid recipe:</b> The recipe successfully passed validation{when}."
        if normalized == "Nonoptimal":
            return (
                "<b>Nonoptimal:</b> The recipe can be used, but one or more parameters are not optimal."
            )
        if normalized == "Invalid":
            detail = recipe.get("state") or "The recipe failed validation."
            return f"<b>Invalid:</b> {detail}"
        detail = recipe.get("state") or "Recipe setup is not complete."
        return f"<b>Incomplete:</b> {detail}"

    def _new_recipe_has_completed_content(self, recipe) -> bool:
        recipe = recipe or {}
        name = str(recipe.get("inspection") or "").strip()
        if name and name != "New":
            return True
        if str(recipe.get("status") or "") in {"Valid", "Nonoptimal", "Invalid"}:
            return True
        if (recipe.get("alignment") or {}).get("sites_defined"):
            return True
        wafer_map = recipe.get("wafer_map") or {}
        if wafer_map.get("die_pattern_defined"):
            return True
        for test in recipe.get("tests") or []:
            if test.get("name") or str(test.get("status") or "") == "Valid":
                return True
        return False

    def _recipe_shows_identity(self, recipe=None) -> bool:
        recipe = recipe if recipe is not None else self.current_recipe
        if not self._overview_is_blank_recipe(recipe):
            return True
        return self._new_recipe_has_completed_content(recipe or {})

    def _overview_is_blank_recipe(self, recipe=None) -> bool:
        recipe = recipe if recipe is not None else self.current_recipe
        if self._recipe_loaded_from_library:
            return False
        return not self._has_loaded_recipe(recipe or {})

    def _sync_blank_recipe_overview(self, recipe):
        blank = self._overview_is_blank_recipe(recipe)
        show_identity = self._recipe_shows_identity(recipe)
        if not show_identity:
            for key in ("Recipe Name", "Device Name", "Layer Name"):
                label = self.recipe_property_labels.get(key)
                if label is not None:
                    label.setText("")
                    label.setToolTip("")
        if hasattr(self, "load_save_status_combo"):
            self.load_save_status_combo.hide()
        validation_row = self.recipe_overview_rows.get("Validation Status")
        if validation_row is not None:
            validation_row.setVisible(
                show_identity and self.visible_recipe_parameters.get("Validation Status", True)
            )
        if hasattr(self, "load_save_status_scroll"):
            self.load_save_status_scroll.setVisible(True)
        load_save_dot = self.overview_status_dots.get("Load/Save Status")
        if load_save_dot is not None:
            load_save_dot.setVisible(show_identity)
        for widget in getattr(self, "alignment_detail_widgets", []):
            widget.setVisible(not blank)
        for widget in getattr(self, "registration_site_rows", []):
            widget.setVisible(not blank)
        for name in ("Laser Power Factor", "Layer"):
            row = self.recipe_overview_rows.get(name)
            if row is not None:
                row.setVisible(
                    (not blank) and self.visible_recipe_parameters.get(name, True)
                )
        wafer_map = getattr(self, "overview_wafer_map", None)
        if wafer_map is not None:
            wafer_map.setVisible(True)
            wafer_map.set_blank(blank)
        design = self.recipe_overview_groups.get("Design Files")
        wafer_grid = getattr(self, "wafer_layout_grid", None)
        if design is not None and wafer_grid is not None:
            show_design = self.visible_recipe_parameters.get("Design Files", True)
            design.setVisible(show_design)
            design.setMaximumWidth(16777215 if show_design else 0)
            wafer_grid.setColumnStretch(6, 14 if show_design else 0)
        wafer_map_group = self.recipe_overview_groups.get("Wafer Map")
        if wafer_map_group is not None:
            self._set_overview_divider(
                wafer_map_group,
                design is not None and not design.isHidden(),
            )
        for widget in (
            getattr(self, "die_corner_map", None),
            *getattr(self, "overview_care_previews", []),
        ):
            if widget is not None:
                widget.setVisible(not blank)

    def _apply_wafer_properties(self, properties):
        normalized = normalize_wafer_properties(properties or {})
        diameter = normalized.get("diameter")
        if isinstance(diameter, (int, float)):
            diameter = f"{float(diameter):g} mm"
        elif diameter in (None, ""):
            diameter_mm = normalized.get("diameter_mm")
            diameter = f"{float(diameter_mm):g} mm" if diameter_mm not in (None, "") else "300 mm"
        updates = {
            "Diameter": str(diameter),
            "Wafer Type": normalized["type"],
            "Orientation": normalized["orientation"],
            "Align Mark": str(normalized.get("align_mark") or normalized.get("notch") or "Notched"),
            "Laser Power Sensitive": "Yes" if normalized["laser_power_sensitive"] else "No",
            "Laser Power Factor": normalized["laser_power_factor"],
            "Layer": normalized["layer"],
            "Dark Wafer": "Yes" if normalized["dark_wafer_auto_focus"] else "No",
            "Wafer Darkness Level": normalized["wafer_darkness_level"],
        }
        self._set_label_group_values(self.wafer_property_labels, updates)

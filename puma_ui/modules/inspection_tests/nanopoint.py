from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from ...photo_wafer import die_rect, photo_die
from ...qt_compat import (
    QAbstractItemView,
    QBrush,
    QCheckBox,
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
    QImage,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPainter,
    QPen,
    QPixmap,
    QPushButton,
    QRectF,
    QScrollArea,
    QSlider,
    QSize,
    QSplitter,
    QStackedWidget,
    QSpinBox,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTimer,
    QToolButton,
    QTransform,
    Qt,
    QVBoxLayout,
    QWidget,
)

from .nanopoint_images import aligned_area, correlate, normalized_box, sem_image, snapshot_images
from ..die_grid import InspectionGrid
from .nanopoint_search import (
    assign_target_ids, build_run_recipe, build_search_recipe, search_variants, stored_image, template_id,
    centered_box, difference_image, display_image, grab_die_patch, measure_wafer, patch_images, pixel_box, search_template,
)


MAX_NANOPOINT_TARGETS = 30
FLIP_BUTTONS = {"Flip H": "Horizontal", "Flip V": "Vertical", "Flip Both": "Both"}
IMAGE_MODES = ("Test", "Reference", "Difference")
BOX_COLORS = {"care_area": "#ffe000", "noise_box": "#ef3636", "poi_box": "#10a345", "sem": "#2858ff"}


def _preview_axes(template):
    variants = template.get("flips") or []
    direction = variants[-1] if variants else None
    return direction in ("Horizontal", "Both"), direction in ("Vertical", "Both")


def nanopoint_tool_icon(name):
    pixmap = QPixmap(26, 26)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#57554f"), 1))
    if name in ("Search POI", "Finish", "Cancel", "Information"):
        painter.setRenderHint(QPainter.Antialiasing)
        color = {"Cancel": "#c93327", "Information": "#2259ad"}.get(name, "#258c30")
        painter.setPen(QPen(QColor(color), 1))
        painter.setBrush(QColor(color))
        painter.drawEllipse(2, 2, 22, 22)
        painter.setPen(QPen(QColor("white"), 2))
        if name == "Finish":
            painter.drawLine(7, 13, 11, 17)
            painter.drawLine(11, 17, 19, 8)
        elif name == "Cancel":
            painter.drawLine(8, 8, 18, 18)
            painter.drawLine(8, 18, 18, 8)
        elif name == "Information":
            painter.drawLine(13, 7, 13, 8)
            painter.drawLine(13, 11, 13, 19)
        else:
            for x in range(9):
                painter.drawLine(10 + x, 8 + x * 5 // 8, 10 + x, 18 - x * 5 // 8)
    elif name == "Reference Die":
        painter.setBrush(QColor("#f9f9f6"))
        painter.drawEllipse(2, 2, 22, 22)
        painter.setPen(QColor("#bcbeb9"))
        for x in (7, 11, 15, 19):
            painter.drawLine(x, 6, x, 20)
            painter.drawLine(6, x, 20, x)
        painter.fillRect(11, 11, 5, 5, QColor("#37ab39"))
    elif name == "Grab Images":
        painter.setBrush(QColor("#babbb9"))
        painter.drawRect(6, 4, 8, 5)
        painter.drawRect(2, 7, 22, 15)
        painter.setBrush(QColor("#444752"))
        painter.drawEllipse(8, 9, 10, 10)
        painter.fillRect(11, 11, 3, 3, QColor("#e6f2fe"))
    elif name == "Mark":
        painter.setBrush(QColor("#e7efec"))
        painter.drawRect(3, 3, 18, 19)
        painter.setBrush(QColor("#56bcae"))
        painter.drawRect(5, 5, 14, 5)
        painter.setBrush(QColor("#51b84c"))
        painter.drawEllipse(14, 14, 9, 9)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(16, 18, 18, 20)
        painter.drawLine(18, 20, 22, 15)
    elif name == "Import":
        painter.setBrush(QColor("#c69a5a"))
        painter.drawRect(4, 14, 18, 8)
        painter.setPen(QPen(QColor("#338fbd"), 3))
        painter.drawLine(13, 2, 13, 16)
        painter.drawLine(8, 11, 13, 16)
        painter.drawLine(18, 11, 13, 16)
    elif name == "Delete":
        painter.setBrush(QColor("#8c9b0d"))
        painter.drawRect(3, 4, 13, 17)
        painter.setBrush(QColor("#e5221c"))
        painter.setPen(QPen(QColor("#e5221c"), 1))
        painter.drawEllipse(11, 10, 13, 13)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(14, 16, 21, 16)
    elif name.startswith("Flip"):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(13, 13)
        if name == "Flip V":
            painter.rotate(90)
        painter.setPen(QPen(QColor("#c04c4e"), 1, Qt.DashLine))
        if name == "Flip Both":
            painter.drawLine(-10, 10, 10, -10)
        else:
            painter.drawLine(0, -12, 0, 12)
        painter.setPen(QPen(QColor("#494944"), 3))
        for sign in (-1, 1):
            y = -sign if name == "Flip Both" else 1
            painter.drawLine(sign * 10, -8 * y, sign * 5, -4 * y)
            painter.drawLine(sign * 5, -4 * y, sign * 5, 8 * y)
    elif name.startswith("Zoom"):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#bb7341"), 4))
        painter.drawLine(4, 22, 11, 15)
        painter.setPen(QPen(QColor("#3b729e"), 1))
        painter.setBrush(QColor("#bde5fa"))
        painter.drawEllipse(8, 2, 16, 16)
        painter.setPen(QPen(QColor("#205987"), 2))
        if name == "Zoom to Fit":
            painter.drawRect(12, 6, 8, 8)
        else:
            painter.drawLine(12, 10, 20, 10)
            if name == "Zoom In":
                painter.drawLine(16, 6, 16, 14)
    elif name == "Magnifier":
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#404b57"), 2))
        painter.setBrush(QColor("#e1effb"))
        for x in (3, 15):
            painter.drawLine(x + 7, 14, x + 3, 5)
            painter.drawEllipse(x, 11, 8, 9)
        painter.drawLine(11, 14, 15, 14)
    elif name == "Magnifier Grid":
        painter.setPen(QPen(QColor("#385c82"), 1))
        painter.fillRect(4, 4, 18, 18, QColor("#e2eaf5"))
        for i in range(4, 23, 6):
            painter.drawLine(i, 4, i, 22)
            painter.drawLine(4, i, 22, i)
    elif name == "Blink":
        painter.fillRect(4, 2, 18, 22, QColor("#333333"))
        for y in (4, 14):
            painter.fillRect(8, y, 10, 8, QColor("#edefed"))
        for y in range(4, 23, 4):
            for x in (5, 19):
                painter.fillRect(x, y, 2, 2, QColor("#fefefe"))
    elif name == "Draw CA":
        painter.fillRect(2, 4, 22, 18, QColor("#494944"))
        painter.setPen(QPen(QColor("#aaa9a3"), 1))
        for y in (6, 10, 16, 20):
            painter.drawLine(3, y, 22, y)
        painter.setPen(QPen(QColor(BOX_COLORS["care_area"]), 2))
        painter.drawRect(7, 7, 12, 12)
        painter.drawLine(4, 13, 9, 13)
        painter.drawLine(17, 13, 22, 13)
    elif name == "Edit Box":
        red = QColor("#ce2721")
        painter.setPen(QPen(red, 1))
        painter.drawRect(3, 12, 11, 11)
        for x in (3, 14):
            for y in (12, 23):
                painter.fillRect(x - 1, y - 1, 3, 3, red)
        painter.setPen(QPen(QColor("#222222"), 1))
        painter.translate(18, 7)
        for _ in range(4):
            painter.drawLine(0, 0, 0, -6)
            painter.drawLine(-2, -4, 0, -6)
            painter.drawLine(2, -4, 0, -6)
            painter.rotate(90)
    elif name == "Reset Boxes":
        painter.setRenderHint(QPainter.Antialiasing)
        painter.drawEllipse(3, 3, 20, 20)
        for start in (1, 21):
            painter.drawLine(start, 13, start + 4, 13)
            painter.drawLine(13, start, 13, start + 4)
        painter.setPen(QPen(QColor("#e8322d"), 2, Qt.DashLine))
        painter.drawRect(7, 7, 12, 12)
    painter.end()
    return QIcon(pixmap)


def nanopoint_thumbnail_icon(template):
    pixmap = QPixmap(100, 48)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    for left, image in zip((0, 52), patch_images(template)):
        thumb = image.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        painter.drawImage(left + (48 - thumb.width()) // 2, (48 - thumb.height()) // 2,
                          thumb.mirrored(*_preview_axes(template)))
    if template.get("has_sem_image"):
        painter.setPen(QPen(QColor("#55d88b"), 1))
        painter.drawRect(70, 17, 10, 14)
    painter.end()
    return QIcon(pixmap)


def default_nanopoint_state():
    return {
        "defect_source": "",
        "reference_die": [0, 0],
        "templates": [],
        "images_grabbed": False,
        "valid": True,
        "image_type": "Test",
        "show_ca": True,
        "show_noise": True,
        "show_poi": True,
        "false_colors": False,
        "auto_scale": True,
        "zoom": 100,
        "mca_size": 5,
        "noise_box_size": 64,
        "noise_multiplier": 3.0,
        "sem_opacity": 60,
        "show_sem_bounding_box": True,
        "magnifier": False,
        "magnifier_grid": False,
        "poi_search_complete": False,
        "marked_defects": [],
        "color_scale_min": 0,
        "color_scale_max": 4000,
    }


def sem_scale(template, source, optical):
    if source.isNull() or optical.isNull():
        return 1.
    fov = float(template["sem"]["fov_um"])
    return fov / float(template.get("optical_fov_um") or 25.) * optical.width() / source.width()


def default_sem_state():
    return {
        "path": "",
        "visible": False,
        "fov_um": 25.0,
        "rotation": 0,
        "care_area": [],
        "matches": [],
        "selected_match": -1,
        "correlated": False,
    }


def normalize_nanopoint_state(state):
    result = default_nanopoint_state()
    if isinstance(state, dict):
        result.update(deepcopy(state))
    result["templates"] = deepcopy(result.get("templates") or [])
    result["marked_defects"] = deepcopy(result.get("marked_defects") or [])
    for template in result["templates"]:
        sem = default_sem_state()
        sem.update(deepcopy(template.get("sem") or {}))
        template["sem"] = sem
        template["has_sem_image"] = bool(template.get("has_sem_image") or sem.get("path"))
        template.setdefault("care_area", centered_box(result["mca_size"]))
        template.setdefault("noise_box", centered_box(result["noise_box_size"]))
        template.setdefault("poi_box", centered_box(63))
    die = result.get("reference_die") or [0, 0]
    result["reference_die"] = [int(die[0]), int(die[1])]
    return result


def validate_nanopoint_state(state):
    state = normalize_nanopoint_state(state)
    errors = []
    if not 5 <= int(state.get("mca_size", 5)) <= 21:
        errors.append("NanoPoint MCA size must be between 5 and 21")
    if not 48 <= int(state.get("noise_box_size", 64)) <= 80:
        errors.append("NanoPoint noise box size must be between 48 and 80")
    if len(state["templates"]) > MAX_NANOPOINT_TARGETS:
        errors.append("NanoPoint Image Templates supports at most 30 target types")
    names = []
    for index, template in enumerate(state["templates"], start=1):
        name = str(template.get("name", "")).strip()
        if not name:
            errors.append(f"template {index} requires a name")
        names.append(name.casefold())
        for field in ("confidence", "uniqueness"):
            value = float(template.get(field, 0))
            if not 0 <= value <= 1:
                errors.append(f"template {index} {field} must be between 0 and 1")
        threshold = float(template.get("search_threshold", 0.75))
        if not 0.5 <= threshold <= 1:
            errors.append(f"template {index} search threshold must be between 0.5 and 1")
    if len(names) != len(set(names)):
        errors.append("NanoPoint template names must be unique")
    if state["templates"] and not state.get("defect_source"):
        errors.append("select defect data for NanoPoint Image Templates")
    if state["templates"] and not state.get("images_grabbed"):
        errors.append("grab images for all NanoPoint templates")
    if state["templates"] and not state.get("valid", True):
        errors.append("NanoPoint Image Template data is invalid and must be recreated")
    return errors


def sem_correlation_candidates(care_area):
    """Legacy geometry-only demo for callers without image data."""
    x, y, width, height = [float(value) for value in care_area[:4]]
    candidates = []
    for index, (dx, dy, score) in enumerate(((0.0, 0.0, 0.96), (-0.04, 0.02, 0.88), (0.05, -0.03, 0.81))):
        nx = min(max(0.0, x + dx), max(0.0, 1.0 - width))
        ny = min(max(0.0, y + dy), max(0.0, 1.0 - height))
        candidates.append({"name": f"Match {index + 1}", "score": score, "area": [nx, ny, width, height]})
    return candidates


def apply_sem_correlation(template, care_area, selected_match=0):
    result = deepcopy(template)
    sem = default_sem_state()
    sem.update(deepcopy(result.get("sem") or {}))
    if sem.get("path") or (result.get("images") or {}).get("sem"):
        result["sem"] = sem
        source, optical = sem_image(result), patch_images(result)[0]
        sem["box"] = list(care_area)
        matches = correlate(source, optical, care_area, result.get("mca_size", 5),
                            sem_scale(result, source, optical))
    else:
        matches = sem_correlation_candidates(care_area)
    if not 0 <= int(selected_match) < len(matches):
        raise ValueError("select a valid SEM correlation result")
    sem["matches"] = matches
    result["sem"] = sem
    return accept_sem_correlation_match(result, selected_match)


def accept_sem_correlation_match(template, selected_match):
    result = deepcopy(template)
    sem = default_sem_state()
    sem.update(deepcopy(result.get("sem") or {}))
    matches = deepcopy(sem.get("matches") or [])
    selected_match = int(selected_match)
    if not 0 <= selected_match < len(matches):
        raise ValueError("select a valid SEM correlation result")
    sem.update(
        {
            "care_area": deepcopy(matches[selected_match]["area"]),
            "matches": matches,
            "selected_match": selected_match,
            "correlated": True,
        }
    )
    result["sem"] = sem
    result["care_area"] = list(sem["care_area"])
    return result


def imported_template(number, care_area_names, defect=None):
    defect = defect if isinstance(defect, dict) else {}
    defect_id = int(defect.get("id", number))
    x = float(defect.get("x", defect.get("x_rel", number - 1)))
    y = float(defect.get("y", defect.get("y_rel", number - 1)))
    sem = default_sem_state()
    sem["path"] = str(defect.get("sem_path") or "")
    sem["fov_um"] = float(defect.get("sem_fov_um") or 25)
    optical_fov = float(defect.get("optical_fov_um") or 25)
    if not all(.1 <= fov <= 10000 for fov in (optical_fov, sem["fov_um"])):
        raise ValueError("Field of view must be between 0.1 and 10000 microns.")
    return {
        "name": str(defect.get("name") or f"Defect_{defect_id}"),
        "confidence": 0.0,
        "uniqueness": 0.0,
        "search_threshold": 0.75,
        "search": True,
        "class_code": int(defect.get("class_code") or 0),
        "location": [x, y],
        "die_pixel": defect.get("die_pixel"),
        "defect_die": ([int(defect["die_x"]), int(defect["die_y"])]
                       if all(defect.get(k) is not None for k in ("die_x", "die_y")) else None),
        "difference_path": str(defect.get("difference_path") or ""),
        "linked_care_area": "",
        "image_path": str(defect.get("image_path") or ""),
        "reference_path": str(defect.get("reference_path") or ""),
        "golden_path": str(defect.get("golden_path") or ""),
        "care_area": centered_box(5),
        "noise_box": centered_box(64),
        "poi_box": centered_box(63),
        "flips": [],
        "source_defect_id": defect_id,
        "has_patch_images": bool(defect.get("has_image", defect.get("image_path"))),
        "optical_fov_um": optical_fov,
        "has_sem_image": bool(sem["path"] or defect.get("has_sem_image")),
        "sem": sem,
    }


class TemplatesGrid(QTableWidget):
    """Keep the image pair in view when the template pane is narrow."""

    def __init__(self):
        super().__init__(0, 9)
        self._column_mode = None
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._size_columns()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._size_columns()

    def _size_columns(self):
        available = self.viewport().width()
        if available < 520:
            mode = "narrow"
        elif available < 566:
            mode = "small"
        elif available < 715:
            mode = "compact"
        else:
            mode = "wide"
        if self._column_mode == mode:
            return
        self._column_mode = mode
        compact = mode != "wide"
        headers = (
            ("Name", "Name"),
            ("Conf." if compact else "Confidence\nScore", "Confidence Score (0–1)"),
            ("Unique" if compact else "Uniqueness\nScore", "Uniqueness Score (0–1)"),
            ("Search\nThr." if compact else "Search\nThreshold", "Search Threshold (0.5–1)"),
            ("Search", "Search"),
            ("Class\nCode", "Class Code"),
            ("Location", "Location"),
            ("Image", "Image"),
            ("Linked Care Area", "Linked Care Area"),
        )
        widths = {
            "narrow": (74, 45, 51, 50, 50, 42, 87, 70, 135),
            "small": (80, 45, 51, 50, 50, 42, 94, 108, 135),
            "compact": (87, 47, 55, 54, 54, 45, 112, 112, 135),
            "wide": (110, 81, 82, 70, 54, 46, 148, 112, 135),
        }[mode]
        thumb_width = min(100, widths[7] - 10)
        self.setIconSize(QSize(thumb_width, round(thumb_width * 0.48)))
        for column, (label, tooltip) in enumerate(headers):
            item = QTableWidgetItem(label)
            item.setToolTip(tooltip)
            self.setHorizontalHeaderItem(column, item)
            self.setColumnWidth(column, widths[column])


class NanoPointImageTemplatesDialog(QDialog):
    def __init__(
        self,
        state=None,
        care_area_names=None,
        *,
        defect_data=None,
        wafer_loaded=False,
        wafer_aligned=False,
        light_trained=False,
        premap_defined=False,
        test_name="Test 1",
        wafer_map=None,
        orientation="Down",
        embedded=False,
        parent=None,
    ):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.state = normalize_nanopoint_state(state)
        self.care_area_names = list(care_area_names or [])
        self.wafer_map = dict(wafer_map or {})
        self.orientation = orientation
        self.reference_die_page = None
        self.recipe_store = getattr(parent.window(), "recipe_store", None) if parent else None
        self.defect_data = {}
        if self.state.get("lot_source"):
            from ...recipe_store import RecipeStore
            self.recipe_store = self.recipe_store or RecipeStore()
            self.defect_data = self.recipe_store.get_result(self.state["lot_source"]) or {}
        elif not self.state.get("file_source") and not self.state.get("source_detached"):
            self.defect_data = deepcopy(defect_data or {})
        self.wafer_loaded = bool(wafer_loaded)
        self.wafer_aligned = bool(wafer_aligned)
        self.light_trained = bool(light_trained)
        self.premap_defined = bool(premap_defined)
        self.test_name = str(test_name or "Test 1")
        if self.defect_data and not self.state.get("defect_source"):
            self.state["defect_source"] = str(
                self.defect_data.get("path") or self.defect_data.get("name") or "Attached Lot Result"
            )
            for key in ("die_image_path", "die_image_paths"):
                if self.defect_data.get(key):
                    self.state[key] = self.defect_data[key]
        if not self.state["marked_defects"] and not self.state.get("marks_reviewed"):
            self.state["marked_defects"] = [d for d in self.defect_data.get("defects", []) if d.get("marked")]
        self.result_state = None
        self.flip_rows = {}
        self.sem_draft = None
        self._loading = False
        self.blink_timer = QTimer(self)
        self.blink_timer.setInterval(600)
        self.blink_timer.timeout.connect(self._blink_step)
        self.blink_sequence = IMAGE_MODES
        self._before_sem = "Test"
        self.setWindowTitle("NP Image Templates")
        self.resize(1500, 860)
        self.setMinimumSize(760, 450)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; color: #111111; font-family: 'Segoe UI'; font-size: 9pt; }"
            "QWidget { color: #111111; }"
            "QPushButton { background: #e8e6dd; border: 1px solid #77736b; min-height: 24px; padding: 2px 7px; }"
            "QPushButton:hover { background: #f4f2eb; }"
            "QPushButton:checked { background: #b4c7e4; border-color: #506b93; }"
            "QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit { background: #ffffff; color: #111111; border: 1px solid #8c8982; min-height: 22px; }"
            "QSpinBox, QDoubleSpinBox, QSpinBox QLineEdit, QDoubleSpinBox QLineEdit { padding: 0px; min-height: 20px; }"
            "QSpinBox QLineEdit, QDoubleSpinBox QLineEdit { border: none; }"
            "QTableWidget { background: #f4f3ef; color: #111111; gridline-color: #aaa69d; }"
            "QHeaderView::section { background: #dad7cf; color: #111111; border: 1px solid #9a968d; padding: 3px; }"
            "QFrame#npPanel { border: 1px solid #8c8982; background: #ddd9d0; }"
            "QFrame#npPanel QCheckBox { spacing: 3px; }"
            "QFrame#npPanel QPushButton { padding: 2px 4px; }"
            "QPushButton#npTemplateAction { padding: 1px 4px; min-height: 24px; }"
            "QPushButton#npFlip { padding: 1px; min-width: 22px; min-height: 24px; }"
            "QLabel#npHeading { font-weight: 600; }"
            "QWidget#npSemTools QPushButton { padding: 1px 4px; min-height: 26px; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        self.workspace = QSplitter(Qt.Vertical)
        self.workspace.setChildrenCollapsible(False)
        self.panes = QSplitter(Qt.Horizontal)
        self.panes.setChildrenCollapsible(False)
        for layout in (self._templates_pane(), self._image_pane()):
            self.panes.addWidget(self._scroll_panel(layout))
        self.panes.setSizes([705, 795])
        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(3)
        editor_layout.addWidget(self.panes, 1)
        self.information_panel = QLabel()
        self.information_panel.setObjectName("npPanel")
        self.information_panel.setMargin(6)
        self.information_panel.setTextFormat(Qt.PlainText)
        self.information_panel.setWordWrap(True)
        self.information_panel.hide()
        editor_layout.addWidget(self.information_panel)
        self.workspace.addWidget(editor)
        toolbar = self._scroll_panel(self._generic_controls())
        toolbar.setMinimumHeight(69)
        self.workspace.addWidget(toolbar)
        self.workspace.setSizes([760, 72])
        self.workspace.setStretchFactor(0, 1)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.workspace)
        root.addWidget(self.pages)
        self._refresh()

    @staticmethod
    def _scroll_panel(layout):
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(4)
        content = QWidget()
        content.setLayout(layout)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        scroll.setMinimumWidth(220)
        return scroll

    def _templates_pane(self):
        layout = QVBoxLayout()
        self.template_toolbar = QHBoxLayout()
        self.template_toolbar.setSpacing(2)
        self.template_toolbar.addStrut(31)
        self.template_title = QLabel(f"{self.test_name} - Templates")
        self.template_title.setObjectName("npHeading")
        self.template_toolbar.addWidget(self.template_title)
        self.template_toolbar.addSpacing(2)
        self.template_buttons = {}
        for text, handler, icon_name in (
            ("Mark HotSpots", self._mark_hotspots, "Mark"),
            ("Import Marked", self._import_marked, "Import"),
            ("Delete", self._delete, "Delete"),
        ):
            button = QPushButton(text)
            button.setObjectName("npTemplateAction")
            button.setIcon(nanopoint_tool_icon(icon_name))
            button.setIconSize(QSize(16, 16))
            button.setFixedHeight(28)
            button.clicked.connect(handler)
            self.template_buttons[text] = button
            self.template_toolbar.addWidget(button)
        self.template_toolbar.addSpacing(2)
        self.template_toolbar.addWidget(QLabel("Flip:"))
        for text, direction in FLIP_BUTTONS.items():
            button = QPushButton("")
            button.setObjectName("npFlip")
            button.setAccessibleName(text)
            button.setToolTip(f"Flip {direction} — toggle this search variant and preview it")
            button.setCheckable(True)
            button.setIcon(nanopoint_tool_icon(text))
            button.setIconSize(QSize(20, 20))
            button.setFixedSize(26, 28)
            button.clicked.connect(lambda checked=False, value=direction: self._flip(value))
            self.template_buttons[text] = button
            self.template_toolbar.addWidget(button)
        self.template_toolbar.addStretch(1)
        layout.addLayout(self.template_toolbar)
        self.table = TemplatesGrid()
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._template_menu)
        self.table.itemSelectionChanged.connect(self._update_template_buttons)
        self.table.itemChanged.connect(self._item_changed)
        self.table.currentCellChanged.connect(
            lambda _row, _column, _previous_row, _previous_column: self._selection_changed()
        )
        layout.addWidget(self.table)
        return layout

    def _image_pane(self):
        layout = QVBoxLayout()
        self.image_toolbar = QHBoxLayout()
        self.image_toolbar.setSpacing(4)
        title = QLabel("Template Image")
        title.setObjectName("npHeading")
        self.image_toolbar.addWidget(title)
        self.image_type = QComboBox()
        self.image_type.addItems(["Test", "Reference", "Difference", "Golden Image", "SEM"])
        self.image_type.setCurrentText(
            "Golden Image" if self.state["image_type"] == "Golden" else self.state["image_type"]
        )
        self.image_type.currentTextChanged.connect(self._image_changed)
        self.image_type.setVisible(False)
        def tool(name):
            button = QPushButton()
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.setIcon(nanopoint_tool_icon(name))
            button.setIconSize(QSize(22, 22))
            button.setFixedSize(34, 31)
            self.image_toolbar.addWidget(button)
            return button

        self.zoom_out = tool("Zoom Out")
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setMaximumWidth(150)
        self.zoom.setRange(25, 300)
        self.zoom.setValue(int(self.state["zoom"]))
        self.zoom.setAccessibleName("Template image zoom")
        self.zoom.valueChanged.connect(self._zoom_changed)
        self.image_toolbar.addWidget(self.zoom, 1)
        self.zoom_in = tool("Zoom In")
        self.zoom_out.clicked.connect(lambda: self.zoom.setValue(self.zoom.value() - 25))
        self.zoom_in.clicked.connect(lambda: self.zoom.setValue(self.zoom.value() + 25))
        self.fit_button = tool("Zoom to Fit")
        self.fit_button.clicked.connect(self._fit_images)
        self.magnifier_button = tool("Magnifier")
        self.magnifier_grid_button = tool("Magnifier Grid")
        for button, key in ((self.magnifier_button, "magnifier"),
                            (self.magnifier_grid_button, "magnifier_grid")):
            button.setCheckable(True)
            button.setChecked(bool(self.state.get(key)))
            button.toggled.connect(lambda checked, field=key: self._set_option(field, checked))
        self.blink_button = QToolButton()
        self.blink_button.setText("Blink")
        self.blink_button.setIcon(nanopoint_tool_icon("Blink"))
        self.blink_button.setIconSize(QSize(22, 22))
        self.blink_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.blink_button.setPopupMode(QToolButton.MenuButtonPopup)
        self.blink_button.setCheckable(True)
        self.blink_button.toggled.connect(self._toggle_blink)
        blink_menu = QMenu(self.blink_button)
        self.blink_actions = {}
        for sequence in (IMAGE_MODES[:2], IMAGE_MODES[::2], IMAGE_MODES[1:], IMAGE_MODES):
            action = blink_menu.addAction(" / ".join(sequence))
            action.setCheckable(True)
            action.setChecked(sequence == self.blink_sequence)
            action.triggered.connect(lambda checked=False, modes=sequence: self._start_blink(modes))
            self.blink_actions[sequence] = action
        blink_menu.addSeparator()
        blink_menu.addAction("Stop Blink", lambda: self.blink_button.setChecked(False))
        self.blink_button.setMenu(blink_menu)
        self.image_toolbar.addWidget(self.blink_button)
        self.image_toolbar.addStretch()
        layout.addLayout(self.image_toolbar)

        self.image_headers = QHBoxLayout()
        self.image_headers.setSpacing(4)
        self.image_headers.addSpacing(36)
        self.image_headers.addWidget(QLabel("Defect Image"), 0, Qt.AlignRight)
        self.image_mode_buttons = {}
        for mode in IMAGE_MODES:
            button = QPushButton(mode)
            button.setCheckable(True)
            button.clicked.connect(
                lambda checked=False, value=mode: self._choose_image(value)
            )
            self.image_mode_buttons[mode] = button
            self.image_headers.addWidget(button)
        self.right_header = QLabel("Golden Image")
        self.right_header.setAlignment(Qt.AlignCenter)
        self.image_headers.addWidget(self.right_header, 1)
        layout.addLayout(self.image_headers)
        self.sem_toolbar = QWidget()
        self.sem_toolbar.setObjectName("npSemTools")
        tools = QHBoxLayout(self.sem_toolbar)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(3)
        tools.addWidget(QLabel("SEM Zoom"))
        self.sem_zoom = QSlider(Qt.Horizontal)
        self.sem_zoom.setRange(25, 400)
        self.sem_zoom.setValue(self.state.get("sem_zoom", 100))
        self.sem_zoom.valueChanged.connect(lambda value: self._set_numeric("sem_zoom", value))
        for text, delta in (("−", -25), ("+", 25), ("Fit", 0)):
            button = QPushButton(text)
            button.setFixedSize(32, 30)
            button.clicked.connect(lambda checked=False, step=delta: self._zoom_sem(step))
            tools.addWidget(button)
            if delta < 0:
                tools.addWidget(self.sem_zoom, 1)
        fov_button = QPushButton("FOV...")
        fov_button.setToolTip("Field of View Settings")
        fov_button.clicked.connect(self._sem_fov)
        tools.addWidget(fov_button)
        self.sem_fov_value = QDoubleSpinBox()
        self.sem_fov_value.setFixedWidth(102)
        self.sem_fov_value.setRange(0.1, 10000.)
        self.sem_fov_value.setSuffix(" µm")
        self.sem_fov_value.setKeyboardTracking(False)
        self.sem_fov_value.valueChanged.connect(self._set_sem_fov)
        tools.addWidget(self.sem_fov_value)
        for text, angle in (("−90°", -90), ("+90°", 90)):
            button = QPushButton(text)
            button.clicked.connect(lambda checked=False, degrees=angle: self._rotate_sem(degrees))
            tools.addWidget(button)
        self.draw_sem_button = QPushButton("Draw CA")
        self.draw_sem_button.setAccessibleName("Draw Care Area on SEM")
        self.draw_sem_button.setToolTip("Draw Care Area on SEM")
        self.draw_sem_button.setIcon(nanopoint_tool_icon("Draw CA"))
        self.draw_sem_button.clicked.connect(self._draw_sem_care_area)
        tools.addWidget(self.draw_sem_button)
        self.sem_toolbar.hide()
        layout.addWidget(self.sem_toolbar)

        image_workspace = QHBoxLayout()
        image_workspace.setSpacing(4)
        self.vertical_tools = QVBoxLayout()
        self.vertical_tools.setSpacing(4)
        self.box_target = QComboBox()
        self.box_target.addItems(["Care Area", "Noise", "POI"])
        self.box_target.setVisible(False)
        self.edit_box_button = QPushButton("")
        self.edit_box_button.setAccessibleName("Edit Box")
        self.edit_box_button.setToolTip("Edit Box")
        self.edit_box_button.setIcon(nanopoint_tool_icon("Edit Box"))
        edit_menu = QMenu(self.edit_box_button)
        for target in ("Care Area", "Noise", "POI"):
            edit_menu.addAction(
                target,
                lambda checked=False, value=target: self._edit_selected_box(value),
            )
        self.edit_box_button.setMenu(edit_menu)
        self.draw_ca_button = QPushButton("")
        self.draw_ca_button.setAccessibleName("Draw CA")
        self.draw_ca_button.setToolTip("Draw Care Area")
        self.draw_ca_button.setIcon(nanopoint_tool_icon("Draw CA"))
        self.draw_ca_button.clicked.connect(self._draw_ca)
        self.reset_boxes_button = QPushButton("")
        self.reset_boxes_button.setAccessibleName("Reset Boxes")
        self.reset_boxes_button.setToolTip("Reset Boxes")
        self.reset_boxes_button.setIcon(nanopoint_tool_icon("Reset Boxes"))
        self.reset_boxes_button.clicked.connect(self._reset_boxes)
        for button in (self.edit_box_button, self.draw_ca_button, self.reset_boxes_button):
            button.setIconSize(QSize(24, 24))
            button.setFixedSize(36, 34)
            self.vertical_tools.addWidget(button)
        self.vertical_tools.addStretch(1)
        image_workspace.addLayout(self.vertical_tools)
        self.image_splitter = QSplitter(Qt.Horizontal)
        self.image_splitter.setChildrenCollapsible(False)
        self.preview = NanoPointPreview(self.state, self._box_changed)
        self.golden_preview = NanoPointPreview(self.state, forced_image_type="Golden")
        self.image_splitter.addWidget(self.preview)
        self.image_splitter.addWidget(self.golden_preview)
        self.image_splitter.setSizes([320, 320])
        image_workspace.addWidget(self.image_splitter, 1)
        layout.addLayout(image_workspace, 1)

        self.bottom_panels = QHBoxLayout()
        self.bottom_panels.setSpacing(2)
        self.template_parameters_panel = QFrame()
        self.template_parameters_panel.setObjectName("npPanel")
        parameters = QVBoxLayout(self.template_parameters_panel)
        parameters.setContentsMargins(3, 4, 3, 4)
        parameters.setSpacing(3)
        parameters.addWidget(QLabel("Template Parameters", objectName="npHeading"))
        self.show_ca = QCheckBox("Care Area")
        self.show_noise = QCheckBox("Noise")
        self.show_poi = QCheckBox("POI")
        self.false_colors = QCheckBox("False Colors")
        self.auto_scale = QCheckBox("Auto Scale")
        self.show_sem_box = QCheckBox("SEM Bounding Box")
        for check, key in (
            (self.show_ca, "show_ca"),
            (self.show_noise, "show_noise"),
            (self.show_poi, "show_poi"),
            (self.false_colors, "false_colors"),
            (self.auto_scale, "auto_scale"),
            (self.show_sem_box, "show_sem_bounding_box"),
        ):
            check.setChecked(bool(self.state[key]))
            check.toggled.connect(lambda value, field=key: self._set_option(field, value))
        for check, color in zip((self.show_ca, self.show_noise, self.show_poi, self.show_sem_box),
                                BOX_COLORS.values()):
            swatch = QPixmap(14, 14)
            swatch.fill(Qt.transparent)
            painter = QPainter(swatch)
            painter.setPen(QPen(QColor(color), 2))
            painter.drawRect(1, 1, 12, 12)
            painter.end()
            check.setIcon(QIcon(swatch))
            check.setIconSize(QSize(14, 14))
            parameters.addWidget(check)
        sizes = QGridLayout()
        sizes.setHorizontalSpacing(3)
        sizes.addWidget(QLabel("MCA"), 0, 0)
        self.mca_size = QSpinBox()
        self.mca_size.setFixedWidth(42)
        self.mca_size.setRange(5, 21)
        self.mca_size.setValue(int(self.state.get("mca_size", 5)))
        self.mca_size.valueChanged.connect(lambda value: self._set_numeric("mca_size", value))
        sizes.addWidget(self.mca_size, 0, 1)
        sizes.addWidget(QLabel("Noise"), 0, 2)
        self.noise_box_size = QSpinBox()
        self.noise_box_size.setFixedWidth(42)
        self.noise_box_size.setRange(48, 80)
        self.noise_box_size.setValue(int(self.state.get("noise_box_size", 64)))
        self.noise_box_size.valueChanged.connect(
            lambda value: self._set_numeric("noise_box_size", value)
        )
        sizes.addWidget(self.noise_box_size, 0, 3)
        parameters.addLayout(sizes)
        self.bottom_panels.addWidget(self.template_parameters_panel, 34)

        self.scores_panel = QFrame()
        self.scores_panel.setObjectName("npPanel")
        scores = QGridLayout(self.scores_panel)
        scores.setContentsMargins(3, 4, 3, 4)
        scores.setSpacing(3)
        scores.addWidget(QLabel("Scores", objectName="npHeading"), 0, 0, 1, 2)
        scores.addWidget(QLabel("Confidence"), 1, 0)
        self.confidence_value = QLabel("-")
        self.confidence_value.setStyleSheet("color: #176c36;")
        scores.addWidget(self.confidence_value, 1, 1)
        scores.addWidget(QLabel("Uniqueness"), 2, 0)
        self.uniqueness_value = QLabel("-")
        self.uniqueness_value.setStyleSheet("color: #a63732;")
        scores.addWidget(self.uniqueness_value, 2, 1)
        search_threshold_label = QLabel("Search Thr.")
        search_threshold_label.setToolTip("Search Threshold")
        scores.addWidget(search_threshold_label, 3, 0)
        self.search_threshold = QDoubleSpinBox()
        self.search_threshold.setRange(0.5, 1.0)
        self.search_threshold.setDecimals(2)
        self.search_threshold.setSingleStep(0.01)
        self.search_threshold.setFixedWidth(54)
        self.search_threshold.valueChanged.connect(self._search_threshold_changed)
        scores.addWidget(self.search_threshold, 3, 1)
        scores.addWidget(QLabel("Noise ×"), 4, 0)
        self.noise_multiplier = QDoubleSpinBox()
        self.noise_multiplier.setFixedWidth(54)
        self.noise_multiplier.setDecimals(1)
        self.noise_multiplier.setRange(.1, 100)
        self.noise_multiplier.setSingleStep(.1)
        self.noise_multiplier.setValue(self.state["noise_multiplier"])
        self.noise_multiplier.setToolTip("Detection threshold in multiples of local RMS noise")
        self.noise_multiplier.valueChanged.connect(lambda value: self.state.update(noise_multiplier=value))
        scores.addWidget(self.noise_multiplier, 4, 1)
        self.bottom_panels.addWidget(self.scores_panel, 22)

        self.colors_panel = QFrame()
        self.colors_panel.setObjectName("npPanel")
        colors = QGridLayout(self.colors_panel)
        colors.setContentsMargins(3, 4, 3, 4)
        colors.setSpacing(2)
        colors.addWidget(QLabel("Colorscale", objectName="npHeading"), 0, 0, 1, 2)
        colors.addWidget(self.false_colors, 1, 0, 1, 2)
        colors.addWidget(self.auto_scale, 2, 0, 1, 2)
        self.color_low = QSlider(Qt.Horizontal)
        self.color_scale = QSlider(Qt.Horizontal)
        self.color_min = QSpinBox()
        self.color_max = QSpinBox()
        for index, (slider, spin, key) in enumerate(((self.color_low, self.color_min, "color_scale_min"),
                                                    (self.color_scale, self.color_max, "color_scale_max"))):
            spin.setMinimumWidth(48)
            spin.setKeyboardTracking(False)
            for widget in (slider, spin):
                widget.setRange(0, 4095)
                widget.setToolTip("Difference image " + ("minimum" if index == 0 else "maximum"))
                widget.setAccessibleName(widget.toolTip())
                widget.valueChanged.connect(lambda value, field=key: self._set_color_limit(field, value))
            colors.addWidget(slider, 3 + index, 0, 1, 2)
            colors.addWidget(spin, 5, index)
        self._sync_colors()
        self.bottom_panels.addWidget(self.colors_panel, 19)

        self.sem_panel = QFrame()
        self.sem_panel.setObjectName("npPanel")
        sem_controls = QVBoxLayout(self.sem_panel)
        sem_controls.setContentsMargins(3, 4, 3, 4)
        sem_controls.setSpacing(6)
        sem_controls.addStretch()
        self.browse_sem_button = QPushButton("Browse SEM Image...")
        self.browse_sem_button.clicked.connect(self._browse_sem)
        self.show_sem_button = QPushButton("Show SEM Image")
        self.show_sem_button.clicked.connect(self._show_sem)
        for button in (self.browse_sem_button, self.show_sem_button):
            button.setFixedHeight(32)
            sem_controls.addWidget(button)
        sem_controls.addStretch()
        self.bottom_panels.addWidget(self.sem_panel, 25)
        layout.addLayout(self.bottom_panels)

        self.sem_detail_widget = QWidget()
        sem_detail = QVBoxLayout(self.sem_detail_widget)
        sem_detail.setContentsMargins(0, 0, 0, 0)
        sem_detail.setSpacing(4)
        matches, overlay = QHBoxLayout(), QHBoxLayout()
        for row in (matches, overlay):
            row.setSpacing(4)
            sem_detail.addLayout(row)
        matches.addWidget(QLabel("Match Results"))
        self.sem_match = QComboBox()
        self.sem_match.setMinimumContentsLength(12)
        self.sem_match.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.sem_match.currentIndexChanged.connect(self._sem_match_changed)
        matches.addWidget(self.sem_match, 1)
        self.use_match = QPushButton("Use Selected Care Area")
        self.use_match.clicked.connect(self._use_sem_care_area)
        matches.addWidget(self.use_match)
        self.align_button = QPushButton("Align Manually")
        self.align_button.clicked.connect(self._align_manually)
        matches.addWidget(self.align_button)
        self.cancel_alignment = QPushButton("Cancel Alignment")
        self.cancel_alignment.clicked.connect(self._cancel_alignment)
        self.overlay = QCheckBox("SEM Image Overlay")
        self.overlay.setChecked(self.state.get("sem_overlay", False))
        self.overlay.toggled.connect(lambda value: self._set_numeric("sem_overlay", value))
        overlay.addWidget(self.overlay)
        overlay.addSpacing(8)
        overlay.addWidget(QLabel("Opacity"))
        self.sem_opacity = QSlider(Qt.Horizontal)
        self.sem_opacity.setRange(0, 100)
        self.sem_opacity.setValue(int(self.state.get("sem_opacity", 60)))
        self.sem_opacity.valueChanged.connect(
            lambda value: self._set_numeric("sem_opacity", value)
        )
        overlay.addWidget(self.sem_opacity, 1)
        overlay.addWidget(self.cancel_alignment)
        self.sem_detail_widget.setVisible(False)
        layout.addWidget(self.sem_detail_widget)
        self.details = QLabel("Select a template to inspect its image parameters.")
        self.details.setWordWrap(True)
        self.details.setMinimumHeight(self.details.fontMetrics().height())
        layout.addWidget(self.details)
        return layout

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep both toolbars and all four parameter panels in their original rows.
        compact = event.size().width() < 1140
        if compact == getattr(self, "_compact_controls", False):
            return
        self._compact_controls = compact
        inset = 1 if compact else 3
        for panel in (self.template_parameters_panel, self.scores_panel, self.colors_panel, self.sem_panel):
            panel.layout().setContentsMargins(inset, 4, inset, 4)
            panel.setStyleSheet("QWidget { font-size: 11px; }" if compact else "")
        for button in self.template_buttons.values():
            if button.text():
                button.setStyleSheet("QPushButton#npTemplateAction { font-size: 11px; padding: 1px 2px; }"
                                     if compact else "")
        self.template_title.setStyleSheet("font-size: 11px;" if compact else "")

    def _generic_controls(self):
        layout = QVBoxLayout()
        self.generic_toolbar = QHBoxLayout()
        self.generic_toolbar.setSpacing(7)

        def control(name, callback, *, icon_only=False, split=False, icon=None):
            if split:
                button = QToolButton()
                button.setPopupMode(QToolButton.MenuButtonPopup)
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                button.setMenu(QMenu(button))
                button.setStyleSheet(
                    "QToolButton { background: #e8e6dd; border: 1px solid #77736b; padding: 2px 6px; }"
                    "QToolButton:hover { background: #f4f2eb; }"
                    "QToolButton::menu-button { width: 16px; border-left: 1px solid #aaa69d; }"
                )
            else:
                button = QPushButton()
            button.setAccessibleName(name)
            button.setToolTip(name)
            if not icon_only:
                button.setText(name)
            button.setIcon(icon or nanopoint_tool_icon(name))
            button.setIconSize(QSize(23, 23))
            button.setFixedHeight(34)
            button.clicked.connect(callback)
            self.generic_toolbar.addWidget(button)
            return button

        self.select_source_button = control(
            "Select Defect Data", self._select_defect_data, icon_only=True, split=True,
            icon=self.style().standardIcon(QStyle.SP_DirOpenIcon),
        )
        self.select_source_button.setFixedWidth(54)
        self.select_source_button.menu().addAction("Select Defect Data...", self._select_defect_data)
        self.select_source_button.menu().addAction("Select Lots...", self._select_defect_data)
        for title, key in (("Import Patch Images", "import_patch"), ("Import SEM Images", "import_sem")):
            action = self.select_source_button.menu().addAction(title)
            action.setCheckable(True)
            action.setChecked(self.state.get(key, True))
            action.toggled.connect(lambda value, option=key: self.state.update({option: value}))
        self.select_source_button.menu().addAction("Open JSON or KLARF...", self._select_source)
        self.review_button = control("Review", self._review, icon=nanopoint_tool_icon("Mark"))
        self.review_button.setMaximumWidth(max(100, self.review_button.sizeHint().width()))
        self.reference_die_button = control("Reference Die", self._reference_die, icon_only=True)
        self.generic_toolbar.addStretch(1)
        self.grab_button = control("Grab Images", self._grab_images, split=True)
        self.grab_button.menu().addAction("Grab Missing Images", lambda: self._grab_images(False))
        self.grab_button.menu().addAction("Re-Grab all Images", lambda: self._grab_images(True))
        self.search_poi_button = control("Search POI", self._search_poi)
        self.finish_button = control("Finish", self._finish)
        self.cancel_button = control("Cancel", self.reject)
        self.generic_toolbar.addStretch(1)
        self.information_button = control("Information", self._information, icon_only=True)
        self.information_button.setCheckable(True)
        for button in (self.reference_die_button, self.information_button):
            button.setFixedWidth(40)
        for button in (self.grab_button, self.search_poi_button, self.finish_button, self.cancel_button):
            button.setMaximumWidth(max(154, self.grab_button.sizeHint().width() + 8))
            self.generic_toolbar.setStretchFactor(button, 1)
        self.source = QLabel()
        self.source.setTextFormat(Qt.PlainText)
        self.source.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        status = QHBoxLayout()
        self.auto_ca = QCheckBox("Create Care Areas from POI")
        self.auto_ca.setChecked(self.state.get("auto_create_ca", True))
        self.auto_ca.toggled.connect(self._auto_ca_changed)
        status.addWidget(self.auto_ca)
        status.addWidget(self.source, 1)
        layout.addLayout(status)
        layout.addLayout(self.generic_toolbar)
        return layout

    def _mark_hotspots(self):
        if self.state.get("file_source") and not self.defect_data:
            self.defect_data = self._read_source(self.state["defect_source"]) or {}
            if not self.defect_data:
                return
        defects = self.defect_data.get("defects") or []
        if not defects:
            QMessageBox.warning(
                self,
                "Mark HotSpots",
                "Select defect data containing defects before marking hotspots.",
            )
            return
        from ..results_review.dialogs import ReviewWorkspace

        marks = {d["id"] for d in self.state["marked_defects"] if d.get("marked")}
        rows = [dict(d, marked=d["id"] in marks) for d in defects]
        dialog = ReviewWorkspace(
            dict(self.defect_data, defects=rows, defect_count=len(rows)),
            setup_review=True, parent=self,
        )
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            # Keep marks outside the current filter, without copying other Review edits.
            marks = {d["id"] for d in dialog.result["defects"] if d.get("marked")}
            if not marks:
                marks = set(dialog.selected_ids)
            self.state["marked_defects"] = [dict(d, marked=True) for d in rows if d["id"] in marks]
            self.state["marks_reviewed"] = True
            self._update_template_buttons()
        finally:
            dialog.deleteLater()

    def _selected_rows(self):
        return sorted(index.row() for index in self.table.selectionModel().selectedRows()
                      if index.row() not in self.flip_rows)

    def _current_target(self):
        row = self.table.currentRow()
        return self.flip_rows.get(row, (row, None))

    def _update_template_buttons(self):
        if self._loading:
            return
        self._update_status()
        templates = self.state["templates"]
        rows = self._selected_rows()
        can_review = bool(self.defect_data.get("defects") or self.state.get("file_source"))
        self.template_buttons["Mark HotSpots"].setEnabled(can_review)
        self.review_button.setEnabled(bool(can_review or self.state.get("poi_lot") or not self.state.get("source_detached")))
        self.review_button.setToolTip("Review POI locations" if self.state.get("poi_lot") else "Review")
        imported = {t.get("source_defect_id") for t in templates}
        available = any(d.get("marked") and int(d.get("id", -1)) not in imported
                        for d in self.state["marked_defects"])
        self.template_buttons["Import Marked"].setEnabled(
            available and len(templates) < MAX_NANOPOINT_TARGETS
        )
        self.template_buttons["Delete"].setEnabled(bool(rows))
        for label, variant in FLIP_BUTTONS.items():
            button = self.template_buttons[label]
            button.setEnabled(bool(rows))
            button.setChecked(bool(rows) and all(variant in templates[i].get("flips", []) for i in rows))

    def _template_menu(self, position):
        row = self.table.rowAt(position.y())
        if row < 0:
            return
        if row not in self._selected_rows():
            self.table.selectRow(row)
        menu = QMenu(self.table)
        for label, direction in FLIP_BUTTONS.items():
            button = self.template_buttons[label]
            action = menu.addAction(button.icon(), f"Flip {direction}", button.click)
            action.setCheckable(True)
            action.setChecked(button.isChecked())
        menu.addSeparator()
        delete = self.template_buttons["Delete"]
        menu.addAction(delete.icon(), "Delete", delete.click)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.table.viewport().mapToGlobal(position))


    def _import_marked(self):
        marked = [
            defect
            for defect in self.state.get("marked_defects", [])
            if defect.get("marked")
        ]
        if not marked:
            QMessageBox.warning(
                self,
                "Import Marked",
                "Mark one or more defects in Review before importing templates.",
            )
            return
        existing_ids = {
            int(template.get("source_defect_id", -1))
            for template in self.state["templates"]
        }
        additions = []
        for defect in marked:
            defect_id = int(defect.get("id", -1))
            if defect_id not in existing_ids:
                additions.append(defect)
                existing_ids.add(defect_id)
        if not additions:
            QMessageBox.information(
                self,
                "Import Marked",
                "All marked defects are already present in the template list.",
            )
            return
        available = MAX_NANOPOINT_TARGETS - len(self.state["templates"])
        if available <= 0:
            QMessageBox.warning(
                self,
                "Import Marked",
                "The maximum of 30 NanoPoint target types has been reached.",
            )
            return
        try:
            pending = [imported_template(len(self.state["templates"]) + i, self.care_area_names, d)
                       for i, d in enumerate(additions[:available], 1)]
        except (TypeError, ValueError, OverflowError) as error:
            QMessageBox.warning(self, "Import Marked", str(error))
            return
        for defect, template in zip(additions, pending):
            if not self.state.get("import_patch", True):
                template.update(image_path="", reference_path="", difference_path="", golden_path="", has_patch_images=False)
            if not self.state.get("import_sem", True):
                template.update(sem=default_sem_state(), has_sem_image=False)
            for key in ("image_path", "reference_path", "golden_path", "difference_path"):
                if template[key]:
                    template[key] = str(self._image_root() / template[key])
            if template["sem"]["path"]:
                template["sem"]["path"] = str(self._image_root() / template["sem"]["path"])
            snapshot_images(template)
            if defect.get("sem_bounding_box") and template["images"].get("sem"):
                try:
                    template["sem"]["bounding_box"] = normalized_box(defect["sem_bounding_box"], sem_image(template))
                except (ValueError, TypeError):
                    QMessageBox.warning(self, "SEM Image", "Invalid SEM bounding box. Draw the area manually.")
            self._set_default_boxes(template)
            self.state["templates"].append(template)
        if len(additions) > available:
            QMessageBox.information(
                self,
                "Import Marked",
                f"Imported {available} targets; the 30-target limit was reached.",
            )
        self.state["images_grabbed"] = False
        self.state["poi_search_complete"] = False
        self._refresh()
        if self.state["templates"]:
            self.table.selectRow(len(self.state["templates"]) - 1)

    def _delete(self):
        rows = self._selected_rows()
        if not rows:
            return
        templates = self.state["templates"]
        for row in reversed(rows):
            templates.pop(row)
        if not templates:
            self.state.update(images_grabbed=False, poi_search_complete=False)
        elif self.state.get("poi_search_complete"):
            self.state["poi_lot"] = self._poi_lot(self.state)
        self._refresh()
        if templates:
            self.table.selectRow(min(rows[0], len(templates) - 1))

    def _flip(self, direction):
        rows = self._selected_rows()
        if not rows:
            return
        templates = self.state["templates"]
        remove = all(direction in templates[row].get("flips", []) for row in rows)
        self._loading = True
        for row in rows:
            template = templates[row]
            flips = template.setdefault("flips", [])
            if direction in flips:
                flips.remove(direction)
            if not remove:
                flips.append(direction)
            else:
                template.get("flip_search", {}).pop(direction, None)
        self._loading = False
        self._invalidate_search()
        self._refresh()
        if not remove and len(rows) > 1:
            # Preview the last applied transform for the multi-selection.
            self.preview.variant = self.golden_preview.variant = direction


    def _select_defect_data(self):
        from ..defect_data.dialogs import SelectDefectDataDialog

        attached = self.defect_data
        if self.state.get("file_source"):
            attached = dict(attached, name=Path(self.state["defect_source"]).name)
        dialog = SelectDefectDataDialog(attached, parent=self, store=self.recipe_store)
        try:
            if dialog.exec() == QDialog.Accepted and dialog.changed:
                self.recipe_store = dialog.store
                self._apply_source(dialog.attached_data)
        finally:
            dialog.deleteLater()

    def _select_source(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Defect Data",
            "",
            "Lot Results (*.json *.klarf *.001);;All Files (*.*)",
        )
        if not path:
            return
        data = self._read_source(path)
        if not data:
            return
        self._apply_source(data, path)

    def _apply_source(self, data, path=""):
        lot = None if path else data.get("source")
        if (path and self.state.get("file_source") and path == self.state["defect_source"]
                or lot and lot == self.state.get("lot_source")):
            return
        if self.state["templates"] and QMessageBox.question(
            self, "Select Defect Data",
            "Changing the source clears this draft's templates and POI results. Continue?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.blink_button.setChecked(False)
        self.defect_data = deepcopy(data)
        source = path or data.get("name") or data.get("lot_id") or lot or ""
        self.state.update(defect_source=source, file_source=bool(path), lot_source=lot,
                          source_detached=not data, templates=[], valid=True,
                          die_image_path=data.get("die_image_path", ""),
                          die_image_paths=data.get("die_image_paths", {}),
                          marked_defects=[d for d in data.get("defects", []) if d.get("marked")], marks_reviewed=False,
                          images_grabbed=False, poi_search_complete=False)
        self._refresh()

    def _image_root(self):
        path = self.state["defect_source"]
        if not self.state.get("file_source"):
            path = self.defect_data.get("source_path") or path
        return Path(path).parent

    def _read_source(self, path):
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            if path.lower().endswith(".json"):
                data = json.loads(text)
            else:
                from ..results_review.models import import_klarf_text
                data = import_klarf_text(text, source_path=path)
            if not isinstance(data, dict) or not data.get("defects") or not all(
                isinstance(d, dict) for d in data["defects"]
            ):
                raise ValueError("No defect records found.")
            if data.get("die_image_path") and not isinstance(data["die_image_path"], str):
                raise ValueError("Expected a die image path.")
            paths = data.get("die_image_paths", {})
            if not isinstance(paths, dict) or not all(isinstance(p, str) and p for p in paths.values()):
                raise ValueError("Expected a map of die indices to image paths.")
            for index, defect in enumerate(data["defects"], 1):
                defect["id"] = int(defect.get("id", index))
                imported_template(index, self.care_area_names, defect)
            return data
        except (OSError, TypeError, ValueError, OverflowError) as error:
            QMessageBox.warning(self, "Select Defect Data", str(error))
            return None

    def _review(self):
        from ..results_review.dialogs import ReviewWorkspace
        if self.state.get("poi_lot") and self.state["poi_search_complete"]:
            dialog = ReviewWorkspace(deepcopy(self.state["poi_lot"]), setup_review=True, parent=self)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
            return
        if not self.defect_data and not self.state.get("file_source"):
            self._select_defect_data()
        if self.defect_data or self.state.get("file_source"):
            self._mark_hotspots()

    def _auto_ca_changed(self, checked):
        self.state["auto_create_ca"] = checked
        self._refresh_locations()

    def _poi_lot(self, state):
        grid = InspectionGrid({}, self.wafer_map)
        col, row = state["reference_die"]
        left, top = grid.corner(grid.origin[0] + col, grid.origin[1] - row)
        name = f"POI - {self.test_name}"
        defects = []
        for t in state["templates"]:
            for site in t.get("poi_sites", []):
                v = site["variant"]
                if v not in search_variants(t):
                    continue
                u, y, w, h = site["area"]
                defects.append(dict(
                    id=len(defects)+1, test=self.test_name, die_x=col, die_y=row,
                    x=(left+(u+w/2)*grid.width)/grid.radius, y=-(top+(y+h/2)*grid.height)/grid.radius,
                    npi_target_id=t["target_id"], npi_template_id=template_id(t, v), npi_cag_id=t["cag_id"],
                    npi_template=t["name"] if v == "Original" else f"{t['name']} ({v} Flip)",
                    npi_variant=v, npi_confidence=site["score"], npi_pixel=site["pixel"],
                    npi_poi_pixel=site.get("poi_pixel"), signal=site["signal"], class_code=t.get("class_code", 0),
                    size_um=0., marked=False, reviewed=False,
                ))
        return dict(name=name, lot_id=name, type="Lot Result", source_format="NPI", coordinate_space="wafer",
                    wafer_id=self.defect_data.get("wafer_id", "1"), defects=defects, defect_count=len(defects),
                    inspection_geometry={"layout": deepcopy(self.wafer_map)}, selected_tests=[self.test_name])

    def _reference_die(self):
        from .select_die import SelectDieDialog

        if self.reference_die_page is not None:
            return
        size = [self.wafer_map.get(key, 0) for key in ("die_pitch_width", "die_pitch_height")]
        state = {"selected_die": self.state["reference_die"], "die_size_um": size}
        self.blink_button.setChecked(False)
        page = SelectDieDialog(state, self.wafer_map, self.orientation, self.pages,
                               die_images=self.state.get("die_image_paths"))
        self.reference_die_page = page
        page.finished.connect(self._leave_reference_die)
        self.pages.addWidget(page)
        self.pages.setCurrentWidget(page)
        page.canvas.setFocus()

    def _leave_reference_die(self, result):
        page = self.reference_die_page
        self.reference_die_page = None
        self.pages.setCurrentWidget(self.workspace)
        self.pages.removeWidget(page)
        page.deleteLater()
        self.reference_die_button.setFocus()
        if result != QDialog.Accepted or not page.selected_die or page.selected_die == page.old_die:
            return
        self.state.update(reference_die=list(page.selected_die), images_grabbed=False, poi_search_complete=False)
        for template in self.state["templates"]:
            template.update(has_patch_images=False, confidence=0.0, uniqueness=0.0)
            for key in ("poi_sites", "poi_matches", "grabbed_patch", "grabbed_reference"):
                template.pop(key, None)
        self._refresh()

    def _grab_images(self, regrab_all=False):
        if not (
            self.wafer_loaded
            and self.wafer_aligned
            and self.light_trained
            and self.premap_defined
        ):
            QMessageBox.warning(
                self,
                "Grab Images",
                "Load and align the wafer, define Premap, and complete Light Level Training before grabbing images.",
            )
            return
        if not self.state["templates"]:
            QMessageBox.warning(self, "Grab Images", "Import at least one marked hotspot first.")
            return
        if not self.state["defect_source"]:
            QMessageBox.warning(self, "Grab Images", "Select defect data first.")
            return
        if not self._check_patches(self.state["templates"]):
            return
        pending = [t for t in self.state["templates"]
                   if regrab_all or not t.get("has_patch_images") or not self.state["valid"]
                   or (t.get("die_pixel") is not None and not t.get("grabbed_patch"))]
        if not pending and self.state["images_grabbed"]:
            return
        try:
            die = self._read_reference_die()
            patches = {}
            for index, template in enumerate(pending):
                if template.get("die_pixel") is not None:
                    if die is None:
                        raise ValueError("Provide a die image to grab from die_pixel coordinates.")
                    defect_die = template.get("defect_die")
                    paths = self.state.get("die_image_paths") or {}
                    path = paths.get(",".join(map(str, defect_die))) if defect_die else None
                    if defect_die and paths and not path:
                        raise ValueError(f"Missing defect die image for {defect_die}.")
                    source = QImage(str(self._image_root() / path)) if path else die
                    if not path and defect_die and self.state.get("photo_rect"):
                        source = photo_die({"photo_rect": die_rect(*defect_die)})
                    if source.size() != die.size():
                        raise ValueError("Defect and reference die images must have the same size.")
                    patches[index] = (grab_die_patch(source, template), grab_die_patch(die, template))
        except ValueError as error:
            QMessageBox.warning(self, "Grab Images", str(error))
            return
        for index, template in enumerate(pending):
            snapshot_images(template, replace=regrab_all)
            template["sem"].update(matches=[], selected_match=-1, correlated=False, care_area=[])
            template.pop("patch_matches", None)
            reset_boxes = not self.state["valid"]
            if index in patches:
                old_size = patch_images(template)[0].size()
                template["grabbed_patch"], reference = patches[index]
                if template.get("defect_die") or not template.get("reference_path"):
                    template["grabbed_reference"] = reference
                reset_boxes = reset_boxes or old_size != patch_images(template)[0].size()
            if reset_boxes:
                self._set_default_boxes(template)
            template["confidence"] = template["uniqueness"] = 0.0
            if index in patches and template["images"].get("test"):
                patch = stored_image(template, "test")
                matches = correlate(patch, patch_images(template)[0],
                                    centered_box(self.state["mca_size"], patch.width(), patch.height()),
                                    self.state["mca_size"])
                template["patch_matches"] = matches
                if matches:
                    template.update(care_area=matches[0]["area"], confidence=matches[0]["score"],
                                    uniqueness=round(1/len(matches), 4))
            template.pop("poi_sites", None)
            template.pop("poi_matches", None)
            template["has_patch_images"] = True
            if template.get("has_sem_image"):
                template.setdefault("sem", default_sem_state())
        self.state["images_grabbed"] = True
        self.state["valid"] = True
        self._invalidate_search()
        self._refresh()
        QMessageBox.information(
            self,
            "Grab Images",
            (
                "All Test, Reference, Difference, and available SEM images were re-acquired."
                if regrab_all
                else "Missing Test, Reference, Difference, and available SEM images were stored with the templates."
            ),
        )

    def _selected_box_key(self):
        return {
            "Care Area": "care_area",
            "Noise": "noise_box",
            "POI": "poi_box",
        }[self.box_target.currentText()]

    def _edit_box(self, *, draw=False):
        template = self._selected_template()
        if template is None:
            return
        key = self._selected_box_key()
        self.blink_button.setChecked(False)
        {"care_area": self.show_ca, "noise_box": self.show_noise, "poi_box": self.show_poi}[key].setChecked(True)
        self.preview.begin_edit(key, draw)
        self.details.setText("Drag to draw a Care Area." if draw else
                             f"Drag inside {self.box_target.currentText()} to move it, or drag an edge to resize.")

    def _edit_selected_box(self, target):
        self.box_target.setCurrentText(target)
        self._edit_box()

    def _draw_ca(self):
        self.box_target.setCurrentText("Care Area")
        self._edit_box(draw=True)

    def _reset_boxes(self):
        template = self._selected_template()
        if template is None:
            return
        self._set_default_boxes(template)
        template["sem"].update(correlated=False, selected_match=-1)
        self._invalidate_search()
        self.preview.begin_edit(None)
        self.preview.update()
        self._selection_changed()

    def _set_default_boxes(self, template):
        image, _ = patch_images(template)
        for key, size in (("care_area", self.state["mca_size"]), ("noise_box", self.state["noise_box_size"]),
                          ("poi_box", 63)):
            template[key] = centered_box(size, image.width(), image.height())

    def _box_changed(self, key, region):
        template = self._selected_template()
        if template is None:
            return
        if key == "sem_box":
            template["sem"]["box"] = list(region)
            self._correlate_sem(template)
            return
        template[key] = list(region)
        if key == "care_area":
            template["sem"].update(correlated=False, selected_match=-1)
        self._invalidate_search()
        self.preview.begin_edit(None)
        self._selection_changed()

    def _choose_image(self, mode):
        self.blink_button.setChecked(False)
        if self.image_type.currentText() == "SEM":
            self._before_sem = mode
            self._image_changed("SEM")
            return
        self.image_type.setCurrentText(mode)
        self.image_mode_buttons[mode].setChecked(True)

    def _start_blink(self, sequence):
        self.blink_sequence = sequence
        for modes, action in self.blink_actions.items():
            action.setChecked(modes == sequence)
        self.blink_button.setChecked(True)
        self.image_type.setCurrentText(sequence[0])
        self.blink_timer.start()

    def _toggle_blink(self, enabled):
        if enabled:
            self.preview.begin_edit(None)
            self.blink_timer.start()
            self._blink_step()
        else:
            self.blink_timer.stop()

    def _blink_step(self):
        sequence = self.blink_sequence
        current = self.image_type.currentText()
        self.image_type.setCurrentText(sequence[(sequence.index(current) + 1) % len(sequence)]
                                       if current in sequence else sequence[0])

    def _selected_template(self, *, require_sem=False):
        row = self.table.currentRow()
        if not 0 <= row < len(self.state["templates"]):
            QMessageBox.information(self, "NanoPoint Image Templates", "Select a template first.")
            return None
        template = self.state["templates"][row]
        if require_sem and not template.get("has_sem_image"):
            QMessageBox.information(self, "SEM Image", "The selected template has no SEM image.")
            return None
        return template

    def _browse_sem(self):
        template = self._selected_template()
        if template is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Browse SEM Image",
            "",
            "SEM Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;All Files (*.*)",
        )
        if path:
            if QImage(path).isNull():
                QMessageBox.warning(self, "SEM Image", f"Cannot read SEM image: {path}")
                return
            template["sem"] = dict(default_sem_state(), path=path)
            template["has_sem_image"] = True
            template.setdefault("images", {}).pop("sem", None)
            snapshot_images(template)
            self.preview.clear_cache()
            self._selection_changed()

    def _show_sem(self):
        template = self._selected_template(require_sem=True)
        if template is None:
            return
        self.image_type.setCurrentText(self._before_sem if self.image_type.currentText() == "SEM" else "SEM")

    def _sem_fov(self):
        template = self._selected_template(require_sem=True)
        if template is None:
            return
        dialog = SemFovDialog(template.setdefault("sem", default_sem_state()).get("fov_um", 25.0), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self._set_sem_fov(dialog.fov.value())

    def _zoom_sem(self, step):
        if not step:
            self.preview.focus_point = (.5, .5)
            self.preview.update()
        self.sem_zoom.setValue(self.sem_zoom.value() + step if step else 100)

    def _set_sem_fov(self, value):
        template = self._selected_template(require_sem=True)
        if template is not None:
            template["sem"]["fov_um"] = float(value)
            self._sem_geometry_changed(template)

    def _rotate_sem(self, degrees=90):
        template = self._selected_template(require_sem=True)
        if template is None:
            return
        sem = template["sem"]
        sem["rotation"] = (int(sem.get("rotation", 0)) + degrees) % 360
        for key in ("bounding_box", "box"):
            if sem.get(key):
                x, y, w, h = sem[key]
                sem[key] = [1-y-h, x, h, w] if degrees > 0 else [y, 1-x-w, h, w]
        self._sem_geometry_changed(template)

    def _sem_geometry_changed(self, template):
        if self.sem_draft is not None:
            self._correlate_sem(template)
        else:
            template["sem"].update(matches=[], selected_match=-1, correlated=False)
            self._selection_changed()

    def _draw_sem_care_area(self):
        template = self._selected_template(require_sem=True)
        if template is None or self.sem_draft is not None:
            return
        self.image_type.setCurrentText("SEM")
        sem = template["sem"]
        self.sem_draft = deepcopy(sem)
        sem["box"] = list(sem.get("box") or sem.get("bounding_box") or [.45, .45, .1, .1])
        self._correlate_sem(template)

    def _correlate_sem(self, template):
        self.preview.on_landmark = self.golden_preview.on_landmark = None
        sem = template["sem"]
        source, optical = sem_image(template), patch_images(template)[0]
        scale = sem_scale(template, source, optical)
        matches = correlate(source, optical, sem["box"], self.state["mca_size"], scale)
        sem.update(matches=matches, selected_match=0 if matches else -1, correlated=False)
        self._selection_changed()
        self.details.setText("Move or resize the yellow SEM box. Select a match or align manually."
                             if matches else "No reliable match. Adjust the SEM box or align manually.")

    def _align_manually(self):
        template = self._selected_template(require_sem=True)
        sem = template["sem"]
        source, optical = sem_image(template), patch_images(template)[0]
        scale = sem_scale(template, source, optical)
        self._choose_image("Test")
        self.preview.begin_edit(None)
        self.details.setText("Click a recognizable feature in the SEM image on the right.")

        def pick_sem(point):
            self.details.setText("Click the corresponding feature in the optical image on the left.")

            def pick_optical(target):
                x, y, w, h = sem["box"]
                u = target[0] + (x+w/2-point[0])*source.width()*scale/optical.width()
                v = target[1] + (y+h/2-point[1])*source.height()*scale/optical.height()
                if not (0 <= u <= 1 and 0 <= v <= 1):
                    self.details.setText("Projected area outside the optical image. Choose another optical point.")
                    self.golden_preview.on_landmark = pick_optical
                    return
                area = aligned_area((u, v), optical, self.state["mca_size"])
                matches = [m for m in sem["matches"] if m["name"] != "Manual"]
                matches.append(dict(name="Manual", area=area, landmarks=[point, target]))
                sem.update(matches=matches, selected_match=len(matches)-1)
                self._selection_changed()
                self.details.setText("Check the green optical box, then use the selected Care Area.")

            self.golden_preview.on_landmark = pick_optical

        self.golden_preview.on_landmark = None
        self.preview.on_landmark = pick_sem

    def _sem_match_changed(self, index):
        if index >= 0 and self.sem_draft is not None:
            self._selected_template()["sem"]["selected_match"] = int(index)
            self.golden_preview.update()

    def _end_alignment(self):
        self.preview.on_landmark = self.golden_preview.on_landmark = None
        self.sem_draft = None
        self.preview.begin_edit(None)
        self._selection_changed()

    def _cancel_alignment(self):
        if self.sem_draft is not None:
            self._selected_template()["sem"] = self.sem_draft
            self._end_alignment()

    def _use_sem_care_area(self):
        selected = self.sem_match.currentIndex()
        if self.sem_draft is None or selected < 0:
            return
        template = self._selected_template(require_sem=True)
        template.update(accept_sem_correlation_match(template, selected))
        self._invalidate_search()
        self._end_alignment()

    def _check_patches(self, templates):
        for template in templates:
            for key in ("image_path", "reference_path"):
                path = template.get(key)
                if path and stored_image(template, "test" if key == "image_path" else "reference").isNull():
                    QMessageBox.warning(self, "NP Image Templates", f"Cannot read image: {path}")
                    return False
        return True

    def _read_reference_die(self):
        if self.state.get("photo_rect"):
            return photo_die({"photo_rect": die_rect(*self.state["reference_die"])})
        paths = self.state.get("die_image_paths") or {}
        if not isinstance(paths, dict) or not all(isinstance(p, str) and p for p in paths.values()):
            raise ValueError("Expected a map of die indices to image paths.")
        key = ",".join(map(str, self.state["reference_die"]))
        source_path = paths.get(key) if paths else self.state.get("die_image_path")
        if paths and not source_path:
            raise ValueError(f"Select a reference die with an image. Missing die {key}.")
        if not source_path:
            return None
        path = self._image_root() / source_path
        die = QImage(str(path))
        if die.isNull():
            raise ValueError(f"Cannot read die image: {path}")
        return die

    def _search_poi(self):
        searchable = [item for item in self.state["templates"] if search_variants(item)]
        if not searchable or not self.state.get("images_grabbed") or not self.state["valid"]:
            QMessageBox.warning(self, "Search POI", "Grab images for at least one searchable template first.")
            return
        if not self._check_patches(searchable):
            return
        try:
            die = self._read_reference_die()
            search = build_search_recipe(self.state)
        except ValueError as error:
            QMessageBox.warning(self, "Search POI", str(error))
            return
        self._invalidate_search()
        paths = self.state.get("die_image_paths")
        root = self._image_root()
        total = 0
        reserved = {name.casefold() for name in self.care_area_names}
        for template in self.state["templates"]:
            if not search_variants(template):
                template.pop("poi_matches", None)
                template.pop("poi_sites", None)
        for template, target in zip(searchable, search["templates"]):
            sites = search_template(template, die, target)
            template["poi_sites"] = sites
            template["poi_matches"] = [s["pixel"] for s in sites]
            template["confidence"] = max((s["score"] for s in sites), default=0.0)
            template["uniqueness"] = round(1 / len(sites), 4) if sites else 0.0
            total += len(sites)
            if not sites:
                template["linked_care_area"] = ""
                continue
            base = template.get("linked_care_area") or f"CA_{template['name']}"
            name = base
            suffix = 1
            while name.casefold() in reserved:
                name = f"{base}_{suffix}"
                suffix += 1
            template["linked_care_area"] = name
            reserved.add(name.casefold())
        if paths:
            try:
                measure_wafer(searchable, {k: root / p for k, p in paths.items()}, die.size())
            except ValueError as error:
                QMessageBox.warning(self, "Search POI", str(error))
                return
        self.state["poi_search_complete"] = True
        self.state["tbi_poi_search_recipe"] = search
        self.state["poi_lot"] = self._poi_lot(self.state)
        build_run_recipe(self.state)
        self._refresh()
        source = "reference die" if die is not None else "simulated die"
        QMessageBox.information(self, "Search POI", f"{total} POI locations found on the {source}.")

    def _information(self):
        self.information_panel.setVisible(self.information_button.isChecked())

    def _update_status(self):
        state = self.state
        templates = state["templates"]
        selected = [t for t in templates if search_variants(t)]
        ready = state["images_grabbed"] and state["valid"]
        self.grab_button.setEnabled(bool(templates and state["defect_source"]))
        self.search_poi_button.setEnabled(bool(ready and selected))
        source = Path(state["defect_source"]).name if state["defect_source"] else "Not selected"
        col, row = state["reference_die"]
        kind = "Reference die" if state.get("die_image_path") or state.get("die_image_paths") else "Simulated die"
        self.source.setText(f"Defect Source: {source}    |    {kind}: Col {col}, Row {row}")
        self.source.setToolTip(state["defect_source"])
        matches = (state.get("poi_lot") or {}).get("defect_count", 0)
        result = str(matches) if state["poi_search_complete"] else "Not searched"
        mca, noise = state["mca_size"], state["noise_box_size"]
        marked = sum(bool(d.get("marked")) for d in state["marked_defects"])
        tbi = ("Run recipe ready" if selected and state["poi_search_complete"] else
               "Search POI required" if ready and selected else "No active targets" if not selected else "Grab images")
        self.information_panel.setText(
            f"{self.test_name}    |    Reference Die: ({col}, {row})    |    Marked: {marked}"
            f"    |    Templates: {len(templates)} / {MAX_NANOPOINT_TARGETS}    |    Search: {len(selected)}\n"
            f"Images: {'Ready' if ready else 'Not grabbed'}    |    MCA Size: {mca} x {mca} px"
            f"    |    Noise Box: {noise} x {noise} px    |    POI Matches: {result}"
            f"    |    TBI: {tbi}"
        )

    def _set_option(self, key, value):
        self.state[key] = bool(value)
        if key == "magnifier_grid" and value:
            self.magnifier_button.setChecked(True)
        if key == "magnifier" and not value:
            self.magnifier_grid_button.setChecked(False)
        if key in ("auto_scale", "false_colors"):
            self._sync_colors()
        self.preview.update()
        self.golden_preview.update()

    def _set_color_limit(self, key, value):
        if key == "color_scale_min":
            self.state[key] = min(value, self.state["color_scale_max"] - 1)
        else:
            self.state[key] = max(value, self.state["color_scale_min"] + 1)
        self._sync_colors(update_gradient=False)
        self.preview.update()

    def _sync_colors(self, *, update_gradient=True):
        lo = min(4094, max(0, int(self.state["color_scale_min"])))
        hi = min(4095, max(lo + 1, int(self.state["color_scale_max"])))
        self.state.update(color_scale_min=lo, color_scale_max=hi)
        for widgets, value in (((self.color_min, self.color_low), lo), ((self.color_max, self.color_scale), hi)):
            for control in widgets:
                control.blockSignals(True)
                if control is self.color_min:
                    control.setRange(0, hi - 1)
                elif control is self.color_max:
                    control.setRange(lo + 1, 4095)
                control.setValue(value)
                control.setEnabled(not self.state["auto_scale"])
                control.blockSignals(False)
        if not update_gradient:
            return
        gradient = ("stop:0 blue, stop:0.25 cyan, stop:0.5 lime, stop:0.75 yellow, stop:1 red"
                    if self.state["false_colors"] else "stop:0 black, stop:1 white")
        for slider in (self.color_low, self.color_scale):
            slider.setStyleSheet("QSlider::groove:horizontal { height: 6px; background: "
                                  "qlineargradient(x1:0,y1:0,x2:1,y2:0," + gradient + "); }")

    def _set_numeric(self, key, value):
        self.state[key] = int(value)
        if key in ("mca_size", "noise_box_size"):
            box = "care_area" if key == "mca_size" else "noise_box"
            for template in self.state["templates"]:
                image, _ = patch_images(template)
                x, y, w, h = template[box]
                template[box] = centered_box(value, image.width(), image.height(), (x + w / 2, y + h / 2))
            self._invalidate_search()
            self._selection_changed()
        self.preview.update()
        self.golden_preview.update()

    def _search_threshold_changed(self, value):
        row = self.table.currentRow()
        if self._loading or not 0 <= row < len(self.state["templates"]):
            return
        self.state["templates"][row]["search_threshold"] = float(value)
        item = self.table.item(row, 3)
        if item is not None:
            self._loading = True
            item.setText(f"{float(value):.3f}")
            self._loading = False
            self._sync_flip_labels()
        self._invalidate_search()

    def _invalidate_search(self):
        self.state.pop("poi_lot", None)
        self.state.pop("tbi_poi_search_recipe", None)
        self.state.pop("tbi_run_recipe", None)
        if self.state["poi_search_complete"]:
            self.state["poi_search_complete"] = False
            self._refresh_locations()
            self._update_template_buttons()

    def _image_changed(self, value):
        row, variant = self._current_target()
        template = (
            self.state["templates"][row]
            if 0 <= row < len(self.state["templates"])
            else None
        )
        if value == "SEM":
            if template is None or variant or not template.get("has_sem_image"):
                self.image_type.blockSignals(True)
                self.image_type.setCurrentText("Test")
                self.image_type.blockSignals(False)
                value = "Test"
        for item in self.state["templates"]:
            item.setdefault("sem", default_sem_state())["visible"] = False
        if value == "SEM" and template is not None:
            template.setdefault("sem", default_sem_state())["visible"] = True
        if value == "SEM" and self.state["image_type"] in IMAGE_MODES:
            self._before_sem = self.state["image_type"]
        self.state["image_type"] = "Golden" if value == "Golden Image" else value
        for mode, button in getattr(self, "image_mode_buttons", {}).items():
            button.blockSignals(True)
            button.setChecked((self._before_sem if value == "SEM" else value) == mode)
            button.blockSignals(False)
        sem_visible = value == "SEM"
        editing = self.sem_draft is not None
        left = self.golden_preview if sem_visible else self.preview
        if self.image_splitter.widget(0) is not left:
            self.image_splitter.insertWidget(0, left)
        self.golden_preview.forced_image_type = self._before_sem if sem_visible else "Golden"
        self.right_header.setText("SEM Image" if sem_visible else "Golden Image")
        self.sem_toolbar.setVisible(sem_visible)
        self.panes.widget(0).setEnabled(not editing)
        self.workspace.widget(1).setEnabled(not editing)
        self.image_type.setEnabled(not editing)
        if sem_visible or template is None:
            self.blink_button.setChecked(False)
            self.preview.begin_edit("sem_box" if editing else None)
        self.show_sem_box.setEnabled(sem_visible)
        self.browse_sem_button.setEnabled(template is not None and not variant and not editing)
        has_sem = bool(template and template.get("has_sem_image") and not variant)
        self.show_sem_button.setEnabled(has_sem and not editing)
        self.draw_sem_button.setEnabled(has_sem and not editing)
        self.cancel_alignment.setEnabled(editing)
        self.sem_match.setEnabled(editing)
        self.align_button.setEnabled(editing and not self.preview._current_image().isNull()
                                     and not self.golden_preview._current_image().isNull())
        for control in (self.edit_box_button, self.draw_ca_button, self.reset_boxes_button, self.blink_button):
            control.setEnabled(template is not None and not sem_visible and not variant)
        self.search_threshold.setEnabled(template is not None and not variant and not editing)
        for control in (self.mca_size, self.noise_box_size, self.noise_multiplier):
            control.setEnabled(not variant and not editing)
        if hasattr(self, "sem_detail_widget"):
            self.sem_detail_widget.setVisible(sem_visible)
        if hasattr(self, "show_sem_button"):
            self.show_sem_button.setText("Hide SEM Image" if sem_visible else "Show SEM Image")
        self.preview.update()
        self.golden_preview.update()

    def _fit_images(self):
        for preview in (self.preview, self.golden_preview):
            if preview is self.preview and self.state["image_type"] == "SEM":
                continue
            preview.focus_point = (.5, .5)
            preview.update()
        self.zoom.setValue(100)

    def _zoom_changed(self, value):
        self.state["zoom"] = int(value)
        self.zoom.setToolTip(f"{value}%")
        self.preview.update()
        self.golden_preview.update()

    def _selection_changed(self):
        if self._loading:
            return
        self._update_template_buttons()
        row, variant = self._current_target()
        if self.preview.selected != row or self.preview.variant != variant:
            self.preview.begin_edit(None)
            self.preview.focus_point = self.golden_preview.focus_point = (.5, .5)
        self.preview.variant = self.golden_preview.variant = variant
        self.preview.selected = row
        self.golden_preview.selected = row
        self._image_changed(self.image_type.currentText())
        if not 0 <= row < len(self.state["templates"]):
            self.confidence_value.setText("-")
            self.uniqueness_value.setText("-")
            self.details.setText("Select a template to inspect its image parameters.")
            return
        template = self.state["templates"][row]
        sem = template.setdefault("sem", default_sem_state())
        self.sem_fov_value.blockSignals(True)
        self.sem_fov_value.setValue(float(sem["fov_um"]))
        self.sem_fov_value.blockSignals(False)
        self.sem_match.blockSignals(True)
        self.sem_match.clear()
        for match in sem.get("matches", []):
            label = match["name"]
            if "score" in match:
                label += f"  {match['score']:.1%}"
            self.sem_match.addItem(label)
        selected = int(sem.get("selected_match", -1))
        if 0 <= selected < self.sem_match.count():
            self.sem_match.setCurrentIndex(selected)
        self.sem_match.blockSignals(False)
        self.use_match.setEnabled(self.sem_draft is not None and self.sem_match.count() > 0)
        self.confidence_value.setText(f"{float(template.get('confidence', 0)):.2f}")
        self.uniqueness_value.setText(f"{float(template.get('uniqueness', 0)):.2f}")
        self.search_threshold.blockSignals(True)
        self.search_threshold.setValue(float(template.get("search_threshold", 0.75)))
        self.search_threshold.blockSignals(False)
        image, _ = patch_images(template)
        for check, label, key in ((self.show_ca, "Care Area", "care_area"),
                                  (self.show_noise, "Noise", "noise_box"), (self.show_poi, "POI", "poi_box")):
            x, y, w, h = pixel_box(template[key], image)
            check.setText(f"{label}  {w}×{h} px @ {x},{y}")
        self.details.setText(
            f"Reference Die: {self.state['reference_die']}    "
            f"Location: {template.get('location')}    "
            f"Variants: {', '.join(template.get('flips', [])) or 'Original'}    "
            f"SEM FOV: {float(sem.get('fov_um', 25.0)):g} um    "
            f"Rotation: {int(sem.get('rotation', 0))} deg    "
            f"Correlation: {'Accepted' if sem.get('correlated') else 'Not accepted'}"
        )

    def _item_changed(self, item):
        if not self._loading and item.row() in self.flip_rows and item.column() == 4:
            parent, variant = self.flip_rows[item.row()]
            template = self.state["templates"][parent]
            enabled = item.checkState() == Qt.Checked
            template.setdefault("flip_search", {})[variant] = enabled
            if enabled:
                self._invalidate_search()
            elif self.state.get("poi_search_complete"):
                self.state["poi_lot"] = self._poi_lot(self.state)
            self._refresh_locations()
            self._update_status()
            return
        if self._loading or item.row() >= len(self.state["templates"]):
            return
        template = self.state["templates"][item.row()]
        try:
            if item.column() == 0:
                template["name"] = item.text().strip()
            elif item.column() == 3:
                threshold = float(item.text())
                if not .5 <= threshold <= 1:
                    raise ValueError
                template["search_threshold"] = threshold
            elif item.column() == 4:
                template["search"] = item.checkState() == Qt.Checked
        except ValueError:
            QMessageBox.warning(self, "Template Settings", "Search Threshold must be between 0.5 and 1.")
            self._refresh()
            return
        if item.column() in (0, 3):
            self._sync_flip_labels()
        if item.column() in (3, 4):
            searched = (self.state.get("tbi_poi_search_recipe") or {}).get("templates", [])
            original_searched = any(t["target_id"] == template["target_id"] and
                                    "Original" in t.get("template_ids", ["Original"]) for t in searched)
            if item.column() == 3 or (template["search"] and not original_searched):
                self._invalidate_search()
            self._refresh_locations()
            self._selection_changed()
        if self.state["poi_search_complete"]:
            self.state["poi_lot"] = self._poi_lot(self.state)
            self._update_status()

    def _sync_flip_labels(self):
        self._loading = True
        for row, (parent, variant) in self.flip_rows.items():
            t = self.state["templates"][parent]
            self.table.item(row, 0).setText(f"{t['name']} ({variant})")
            self.table.item(row, 3).setText(f"{t['search_threshold']:.3f}")
        self._loading = False

    def _refresh_locations(self):
        self._loading = True
        for row in range(self.table.rowCount()):
            index, variant = self.flip_rows.get(row, (row, "Original"))
            template = self.state["templates"][index]
            current = self.state["poi_search_complete"] and variant in search_variants(template)
            matches = [s["pixel"] for s in template.get("poi_sites", []) if s["variant"] == variant] if current else []
            location = self.table.item(row, 6)
            if matches:
                points = [f"({x}, {y})" for x, y in matches]
                location.setText(points[0] + (f"  +{len(points) - 1}" if len(points) > 1 else ""))
                location.setToolTip("POI (pixels)\n" + "\n".join(points))
            else:
                point = template.get("location") or []
                text = "(" + ", ".join(f"{float(v):.3f}" for v in point) + ")" if point else ""
                location.setText(text)
                location.setToolTip(f"Source location {text}" if text else "")
            care = self.table.item(row, 8)
            linked = self.auto_ca.isChecked() or template.get("npi_manual")
            name = template.get("linked_care_area", "") if current and linked and template.get("poi_sites", True) else ""
            care.setText(name)
            care.setToolTip(name)
            care.setBackground(QBrush() if name else QBrush(QColor("#d2d2cf"), Qt.BDiagPattern))
        self._loading = False

    def _refresh(self):
        if not self.state["images_grabbed"]:
            self.state.pop("poi_lot", None)
            self.state["poi_search_complete"] = False
            self.state.pop("tbi_run_recipe", None)
            self.state.pop("tbi_poi_search_recipe", None)
        self._loading = True
        self.preview.clear_cache()
        self.golden_preview.clear_cache()
        templates = self.state["templates"]
        assign_target_ids(self.state)
        variants = [(i, v) for i, t in enumerate(templates) for v in t.get("flips", [])]
        self.flip_rows = dict(enumerate(variants, len(templates)))
        self.table.setRowCount(len(templates) + len(variants))
        for row in range(self.table.rowCount()):
            index, variant = self.flip_rows.get(row, (row, None))
            template = templates[index]
            values = [
                template.get("name", ""),
                f"{float(template.get('confidence', 0)):.3f}",
                f"{float(template.get('uniqueness', 0)):.3f}",
                f"{float(template.get('search_threshold', 0.75)):.3f}",
                "",
                str(template.get("class_code", 0)),
                "",
                "",
                "",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (0, 5):
                    item.setToolTip(value)
                if column == 0:
                    item.setToolTip(f"{value}  ·  Template ID {template_id(template, variant or 'Original')}")
                if variant or column not in (0, 3):
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if column in (1, 2, 3, 5, 6):
                    item.setTextAlignment(Qt.AlignCenter)
                if column == 7:
                    item.setIcon(nanopoint_thumbnail_icon(dict(template, flips=[variant] if variant else [])))
                if column == 4:
                    item.setCheckState(Qt.Checked if (variant or "Original") in search_variants(template) else Qt.Unchecked)
                self.table.setItem(row, column, item)
            self.table.setRowHeight(row, 56)
        self._sync_flip_labels()
        self._refresh_locations()
        self.preview.state = self.state
        self.golden_preview.state = self.state
        self.preview.update()
        self.golden_preview.update()
        if self.state["templates"] and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self._selection_changed()

    def _finish(self):
        if self.sem_draft is not None:
            return
        errors = validate_nanopoint_state(self.state)
        if errors:
            QMessageBox.warning(self, "NanoPoint Image Templates", "\n".join(errors))
            return
        self.result_state = deepcopy(self.state)
        if self.result_state["poi_search_complete"]:
            self.result_state["poi_lot"] = self._poi_lot(self.result_state)
        if not self.auto_ca.isChecked():
            for t in self.result_state["templates"]:
                if not t.get("npi_manual"):
                    t.update(group_created=False, linked_care_area="")
        if self.result_state["images_grabbed"] and any(search_variants(t) for t in self.result_state["templates"]):
            search = self.result_state.get("tbi_poi_search_recipe")
            if search is None:
                if not self._check_patches([t for t in self.result_state["templates"] if search_variants(t)]):
                    self.result_state = None
                    return
                try:
                    search = build_search_recipe(self.result_state)
                except ValueError as error:
                    self.result_state = None
                    QMessageBox.warning(self, "NanoPoint Image Templates", str(error))
                    return
                self.result_state["tbi_poi_search_recipe"] = search
            selected = {t["target_id"]: t for t in self.result_state["templates"] if search_variants(t)}
            search["templates"] = [dict(t, name=selected[t["target_id"]]["name"]) for t in search["templates"]
                                   if t["target_id"] in selected]
            build_run_recipe(self.result_state)
        else:
            self.result_state.pop("tbi_poi_search_recipe", None)
            self.result_state.pop("tbi_run_recipe", None)
        for template in self.result_state["templates"]:
            if "poi_sites" in template:
                template["poi_sites"] = [s for s in template["poi_sites"] if s["variant"] in search_variants(template)]
                template["poi_matches"] = [s["pixel"] for s in template["poi_sites"]]
            if not self.state["poi_search_complete"] or not search_variants(template):
                template.pop("poi_matches", None)
                template.pop("poi_sites", None)
        self.accept()

    def done(self, result):
        self.blink_timer.stop()
        if hasattr(self, "blink_button"):
            self.blink_button.blockSignals(True)
            self.blink_button.setChecked(False)
            self.blink_button.blockSignals(False)
        super().done(result)


class ReferenceDieDialog(QDialog):
    def __init__(self, die, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reference Die")
        self.setFixedSize(360, 190)
        layout = QGridLayout(self)
        self.column = QSpinBox()
        self.column.setRange(-999, 999)
        self.column.setValue(int(die[0]))
        self.row = QSpinBox()
        self.row.setRange(-999, 999)
        self.row.setValue(int(die[1]))
        layout.addWidget(QLabel("Column:"), 0, 0)
        layout.addWidget(self.column, 0, 1)
        layout.addWidget(QLabel("Row:"), 1, 0)
        layout.addWidget(self.row, 1, 1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(ok, 2, 0)
        layout.addWidget(cancel, 2, 1)


class SemFovDialog(QDialog):
    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SEM FOV Settings")
        self.setFixedSize(330, 150)
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Field of View (um)"), 0, 0)
        self.fov = QDoubleSpinBox()
        self.fov.setRange(0.1, 10000.0)
        self.fov.setDecimals(2)
        self.fov.setValue(float(value))
        layout.addWidget(self.fov, 0, 1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(ok, 1, 0)
        layout.addWidget(cancel, 1, 1)


class NanoPointPreview(QWidget):
    def __init__(self, state, on_box_changed=None, parent=None, *, forced_image_type=None):
        super().__init__(parent)
        self.state = state
        self.on_box_changed = on_box_changed
        self.forced_image_type = forced_image_type
        self.variant = None
        self.selected = -1
        self.editing_box = None
        self.on_landmark = None
        self.pointer = None
        self.focus_point = (.5, .5)
        self.begin_edit(None)
        self.clear_cache()
        self.setMouseTracking(True)
        self.setMinimumSize(120, 150)
        self.setStatusTip("Click a point to center the zoom. Use Zoom to Fit to reset.")
        tile = QPixmap(20, 20)
        tile.fill(QColor("#f5f5f5"))
        painter = QPainter(tile)
        for offset in (0, 10):
            painter.fillRect(offset, offset, 10, 10, QColor("#d1d1d1"))
        painter.end()
        self.background = QBrush(tile)

    def clear_cache(self):
        self._cache_key = None
        self._image = QImage()

    def _current_image(self):
        if not 0 <= self.selected < len(self.state["templates"]):
            return QImage()
        template = self.state["templates"][self.selected]
        mode = self.forced_image_type or self.state["image_type"]
        sem = template.get("sem") or {}
        scale = tuple(self.state.get(k) for k in (
            "false_colors", "auto_scale", "color_scale_min", "color_scale_max"
        )) if mode == "Difference" else ()
        key = (self.selected, mode, self._axes(), scale, sem.get("path"), sem.get("rotation"))
        if key == self._cache_key:
            return self._image
        if mode == "SEM":
            image = sem_image(template)
        elif mode == "Golden" and template.get("golden_path"):
            image = stored_image(template, "golden")
        else:
            test, ref = patch_images(template)
            if mode == "Difference":
                diff = stored_image(template, "difference") if not template.get("grabbed_patch") else QImage()
                image = display_image(difference_image(test, ref) if diff.isNull() else diff, self.state)
            elif mode in ("Golden", "Reference"):
                image = ref
            else:
                image = test
        self._image = image.mirrored(*self._axes()) if any(self._axes()) else image
        self._cache_key = key
        return self._image

    def begin_edit(self, key, draw=False):
        self.editing_box = key
        self.draw_new = draw
        self.drag_start = None
        self.draft = None
        self.setCursor(Qt.CrossCursor if key else Qt.ArrowCursor)
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self._current_image().isNull():
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        left, top, width, height = self._view_rect()
        if not QRectF(left, top, width, height).contains(pos.x(), pos.y()):
            return
        if self.on_landmark:
            callback, self.on_landmark = self.on_landmark, None
            callback(self._view_to_normalized(pos.x(), pos.y()))
            return
        if not self.editing_box:
            self.focus_point = ((pos.x() - left) / width, (pos.y() - top) / height)
            self.update()
            return
        self.drag_start = self._view_to_normalized(pos.x(), pos.y())
        template = self.state["templates"][self.selected]
        self.base_box = template["sem"]["box"] if self.editing_box == "sem_box" else template[self.editing_box]
        x, y, w, h = self.base_box
        u, v = self.drag_start
        self.draft = None
        self.drag_mode = "draw"
        if not self.draw_new:
            # Reserve the center for moving even when a 5-pixel MCA is very small.
            tx, ty = min(5 / width, w / 4), min(5 / height, h / 4)
            if not (x - tx <= u <= x + w + tx and y - ty <= v <= y + h + ty):
                if self.editing_box == "sem_box":
                    return
                self.drag_start = None
                return
            horizontal = "l" if u <= x + tx else "r" if u >= x + w - tx else ""
            vertical = "t" if v <= y + ty else "b" if v >= y + h - ty else ""
            self.drag_mode = horizontal + vertical or "move"

    def _drag_region(self, pos):
        u, v = self._view_to_normalized(pos.x(), pos.y())
        a, b = self.drag_start
        if self.drag_mode == "draw":
            return [min(a, u), min(b, v), abs(u - a), abs(v - b)]
        x, y, w, h = self.base_box
        if self.drag_mode == "move":
            return [max(0, min(1 - w, x + u - a)), max(0, min(1 - h, y + v - b)), w, h]
        right, bottom = x + w, y + h
        if "l" in self.drag_mode:
            x = u
        if "r" in self.drag_mode:
            right = u
        if "t" in self.drag_mode:
            y = v
        if "b" in self.drag_mode:
            bottom = v
        return [x, y, right - x, bottom - y]

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        self.pointer = (pos.x(), pos.y())
        if self.drag_start is not None:
            self.draft = self._drag_region(pos)
        if self.drag_start is not None or self.state.get("magnifier"):
            self.update()

    def leaveEvent(self, event):
        self.pointer = None
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.drag_start is None or event.button() != Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        region = self._drag_region(pos)
        self.draft = self.drag_start = None
        image = self._current_image()
        if (region[2] * image.width() >= 1 and region[3] * image.height() >= 1
                and self.on_box_changed and region != self.base_box):
            self.on_box_changed(self.editing_box, region)
        self.update()

    def _draw_lens(self, painter, image, view):
        if not self.pointer or not self.state.get("magnifier") or self.drag_start is not None:
            return
        x, y = self.pointer
        if not view.contains(x, y):
            return
        size = min(144, min(self.width(), self.height()) // 2)
        left = min(max(1, x - size / 2), self.width() - size - 1)
        top = y + 16 if y + size + 16 < self.height() else max(1, y - size - 16)
        lens = QRectF(left, top, size, size)
        painter.save()
        painter.setClipRect(lens)
        painter.fillRect(lens, self.background)
        # Keep the pixel under the pointer at the center, even at image boundaries.
        factor = max(2., 8 * image.width() / view.width())
        pitch = view.width() * factor / image.width()
        ox = lens.center().x() - (x - view.left()) * factor
        oy = lens.center().y() - (y - view.top()) * factor
        painter.drawImage(QRectF(ox, oy, view.width() * factor, view.height() * factor), image)
        if self.state.get("magnifier_grid"):
            painter.setPen(QPen(QColor(140, 160, 180, 170), 1))
            for i in range(int(size / pitch) + 1):
                gx = int(left + (ox - left) % pitch + i * pitch)
                gy = int(top + (oy - top) % pitch + i * pitch)
                painter.drawLine(gx, int(top), gx, int(top + size))
                painter.drawLine(int(left), gy, int(left + size), gy)
        painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#365b83"), 2))
        painter.drawRect(lens)


    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), self.background)
            if not 0 <= self.selected < len(self.state["templates"]):
                return
            image = self._current_image()
            mode = self.forced_image_type or self.state["image_type"]
            if image.isNull():
                painter.drawText(self.rect(), Qt.AlignCenter, f"{mode} image unavailable")
                return
            view = QRectF(*self._view_rect())
            painter.drawImage(view, image)
            template = self.state["templates"][self.selected]
            painter.setBrush(Qt.NoBrush)
            sem = template["sem"]
            if mode == "SEM":
                if self.state.get("show_sem_bounding_box") and sem.get("bounding_box"):
                    painter.setPen(QPen(QColor(BOX_COLORS["sem"]), 2))
                    self._draw_normalized_box(painter, sem["bounding_box"])
                if sem.get("box"):
                    painter.setPen(QPen(QColor("#ffe900"), 2))
                    self._draw_normalized_box(painter, self.draft or sem["box"])
                self._draw_lens(painter, image, view)
                return
            selected = sem.get("selected_match", -1)
            if (self.state["image_type"] == "SEM" and self.state.get("sem_overlay") and sem.get("box")
                    and 0 <= selected < len(sem["matches"])):
                overlay = sem_image(template)
                scale = sem_scale(template, overlay, image)
                w = overlay.width() * scale * view.width() / image.width()
                h = overlay.height() * scale * view.height() / image.height()
                sx, sy, sw, sh = sem["box"]
                x, y, mw, mh = sem["matches"][selected]["area"]
                dx = view.x() + (x + mw/2)*view.width() - (sx + sw/2)*w
                dy = view.y() + (y + mh/2)*view.height() - (sy + sh/2)*h
                painter.save()
                painter.setClipRect(view)
                painter.setOpacity(self.state.get("sem_opacity", 60)/100)
                painter.drawImage(QRectF(dx, dy, w, h), overlay)
                painter.restore()
            for key, option in (("noise_box", "show_noise"), ("care_area", "show_ca"), ("poi_box", "show_poi")):
                if not self.state.get(option):
                    continue
                painter.setPen(QPen(QColor(BOX_COLORS[key]), 1))
                region = template[key]
                if self.editing_box == key and self.draft:
                    region = self.draft
                self._draw_normalized_box(painter, region)
                if self.editing_box == key and not self.draw_new:
                    x, y, w, h = self._region_view_rect(region)
                    for cx in (x, x + w):
                        for cy in (y, y + h):
                            painter.fillRect(cx - 2, cy - 2, 4, 4, QColor(BOX_COLORS[key]))
            if mode != "SEM" and self.state["image_type"] == "SEM":
                for index, match in enumerate(sem.get("matches") or []):
                    selected = index == sem.get("selected_match")
                    painter.setPen(QPen(QColor("#00ff66" if selected else "#ffcc00"), 2 if selected else 1))
                    self._draw_normalized_box(painter, match["area"])
            self._draw_lens(painter, image, view)
        finally:
            painter.end()


    def _draw_normalized_box(self, painter, region):
        painter.drawRect(*self._region_view_rect(region))

    def _view_rect(self):
        key = "sem_zoom" if (self.forced_image_type or self.state["image_type"]) == "SEM" else "zoom"
        zoom = max(0.25, float(self.state.get(key, 100)) / 100)
        width = max(1.0, float(self.width()) * zoom)
        height = max(1.0, float(self.height()) * zoom)
        image = self._current_image()
        if not image.isNull():
            factor = min(width / image.width(), height / image.height())
            width, height = factor * image.width(), factor * image.height()
        def origin(pane, span, focus):
            if span <= pane:
                return (pane - span) / 2
            return max(pane - span, min(0, pane / 2 - span * focus))

        return (origin(self.width(), width, self.focus_point[0]),
                origin(self.height(), height, self.focus_point[1]), width, height)

    def _region_view_rect(self, region):
        x, y, width, height = [float(value) for value in region[:4]]
        horizontal, vertical = self._axes()
        if horizontal:
            x = 1 - x - width
        if vertical:
            y = 1 - y - height
        left, top, view_width, view_height = self._view_rect()
        return (
            int(left + x * view_width),
            int(top + y * view_height),
            max(1, int(width * view_width)),
            max(1, int(height * view_height)),
        )

    def _axes(self):
        if self.variant:
            return self.variant in ("Horizontal", "Both"), self.variant in ("Vertical", "Both")
        if self.state.get("image_type") == "SEM":
            return False, False
        return False, False

    def _view_to_normalized(self, x, y):
        left, top, view_width, view_height = self._view_rect()
        u = max(0.0, min(1.0, (float(x) - left) / view_width))
        v = max(0.0, min(1.0, (float(y) - top) / view_height))
        horizontal, vertical = self._axes()
        return (1 - u if horizontal else u, 1 - v if vertical else v)

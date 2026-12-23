from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
from random import Random
from pathlib import Path
import xml.etree.ElementTree as ET

from .. import stage_link
from ..die_grid import InspectionGrid, excluded_group, wafer_care_area
from ..nanopoint_design import DESIGN_MODES, NP_DESIGN, NP_IMAGE, nanopoint_care_issue, read_rlf
from .copy_fill import automatic_fill, contains_area, exclusion_copies, repeat_block
from .die_view_show import DieViewShowMenu, paint_rulers
from .measuring_tape import TapeLegend, TapeReading, paint_tape, wafer_origin_um
from .select_die import SelectDieDialog, StageJoystick
from .sensitivity import SensitivityDialog, remap_sensitivity_region
from ... import theme
from ...machine_profile import COPY_FILL_MIN_GAP_UM
from ...qt_compat import (
    QAbstractItemView,
    QAction,
    QApplication,
    QBrush,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QEvent,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QLabel,
    QLineEdit,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPainter,
    QPainterPath,
    QRectF,
    QPen,
    QPixmap,
    QPushButton,
    QRadioButton,
    QScrollBar,
    QSlider,
    QSize,
    QSplitter,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimer,
    QToolButton,
    QToolTip,
    Qt,
    QVBoxLayout,
    QWidget,
)


GROUP_COLORS = ["#878900", "#c68f0a", "#dc5c74", "#7bcb55", "#8f76d7", "#e88432"]
MAX_THRESHOLD_REGIONS = 32


def threshold_colors(state):
    colors = {item["name"]: GROUP_COLORS[i % len(GROUP_COLORS)]
              for i, item in enumerate(state["thresholds"])}
    colors["Do Not Inspect"] = "#252525"
    return colors


def die_view_icon(name):
    pixmap = QPixmap(48, 48)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    if name in ("Zoom In", "Zoom Out"):
        painter.setPen(QPen(QColor("#ae5633"), 4, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(4, 20, 10, 14)
        painter.setPen(QPen(QColor("#e59666"), 1))
        painter.drawLine(3, 19, 9, 13)
        painter.setPen(QPen(QColor("#477992"), 1))
        painter.setBrush(QColor("#a8dfff"))
        painter.drawEllipse(8, 2, 14, 14)
        painter.setPen(QPen(QColor("#f2fbff"), 1))
        painter.drawArc(10, 4, 10, 10, 60 * 16, 95 * 16)
        painter.setPen(QPen(QColor("#27577a"), 2))
        painter.drawLine(11, 9, 19, 9)
        if name == "Zoom In":
            painter.drawLine(15, 5, 15, 13)
    elif name == "Zoom to Fit":
        painter.setBrush(QColor("#373737"))
        painter.setPen(QPen(QColor("#777777"), 1))
        painter.drawEllipse(2, 2, 20, 20)
        painter.setPen(QPen(QColor("#39c532"), 2))
        painter.drawLine(6, 18, 18, 6)
        for x, y, step in ((6, 18, 4), (18, 6, -4)):
            painter.drawLine(x, y, x + step, y)
            painter.drawLine(x, y, x, y - step)
    elif name in ("Undo", "Redo"):
        if name == "Redo":
            painter.translate(24, 0)
            painter.scale(-1, 1)
        path = QPainterPath()
        path.moveTo(2, 10)
        path.lineTo(11, 2)
        path.lineTo(11, 7)
        path.cubicTo(22, 7, 23, 15, 20, 21)
        path.quadTo(18, 13, 11, 13)
        path.lineTo(11, 18)
        path.closeSubpath()
        painter.fillPath(path, QColor("#466a9f"))
    elif name == "Measuring Tape Tool":
        painter.setPen(QPen(QColor("#39342b"), 1))
        painter.setBrush(QColor("#f2c216"))
        painter.drawRect(12, 16, 10, 4)
        painter.drawLine(22, 15, 22, 22)
        painter.setBrush(QColor("#d83419"))
        painter.drawRoundedRect(2, 4, 15, 16, 6, 6)
        painter.setBrush(QColor("#292929"))
        painter.drawEllipse(4, 7, 10, 10)
        painter.drawRect(11, 2, 4, 4)
        painter.setPen(QPen(QColor("#9ea4aa"), 1))
        painter.drawLine(6, 10, 12, 14)
    elif name in {"Show", "Visible"}:
        painter.setPen(QPen(QColor("#494837"), 1))
        if name == "Show":
            painter.setBrush(QColor("#929200"))
            painter.drawRect(1, 2, 14, 14)
        else:
            painter.translate(-2, -3)
        painter.setBrush(QColor("#f7f7fa"))
        painter.drawEllipse(4, 10, 19, 11)
        painter.setBrush(QColor("#879dcc"))
        painter.drawEllipse(9, 11, 9, 9)
        painter.setBrush(QColor("#252535"))
        painter.drawEllipse(12, 14, 3, 3)
    painter.end()
    return QIcon(pixmap)


def care_area_hand_icon():
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#34322e"), 1))
    painter.setBrush(QColor("#f0c44c"))
    painter.drawRect(5, 7, 8, 8)
    painter.drawRect(11, 4, 5, 3)
    painter.drawRect(3, 8, 3, 3)
    painter.drawLine(6, 15, 12, 15)
    painter.end()
    return QIcon(pixmap)


def care_area_group_icon(kind):
    pixmap = QPixmap(28, 28)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#4d4b45"), 1))
    color = QColor("#8b8f08") if kind != "DCA" else QColor("#424846")
    painter.setBrush(color)
    if kind == "ACA":
        for row in range(3):
            for column in range(3):
                painter.drawRect(7 + column * 5, 8 + row * 5, 4, 4)
    else:
        painter.drawRect(7, 8, 15, 15)
    if kind == "Derived":
        painter.setBrush(QColor("#3294d0"))
        painter.drawEllipse(5, 17, 7, 7)
    painter.setPen(QPen(QColor("#f4e500"), 2))
    for x1, y1, x2, y2 in (
        (8, 1, 8, 13),
        (2, 7, 14, 7),
        (4, 3, 12, 11),
        (12, 3, 4, 11),
    ):
        painter.drawLine(x1, y1, x2, y2)
    painter.end()
    return QIcon(pixmap)


def care_area_command_icon(command):
    pixmap = QPixmap(26, 26)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#55534d"), 1))
    if command in {"Overwrite", "Finish", "Cancel"}:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#d13427" if command == "Cancel" else "#369819"))
        painter.drawEllipse(1, 1, 24, 24)
        painter.setPen(QPen(QColor("white"), 3, Qt.SolidLine, Qt.RoundCap))
        if command == "Overwrite":
            painter.drawLine(13, 6, 13, 14)
            painter.drawPoint(13, 19)
        elif command == "Finish":
            painter.drawLine(6, 13, 11, 18)
            painter.drawLine(11, 18, 20, 8)
        else:
            painter.drawLine(8, 8, 18, 18)
            painter.drawLine(8, 18, 18, 8)
    elif command in {"New Threshold", "Edit Threshold"}:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor("#fffef9"))
        painter.drawRect(3, 2, 15, 21)
        if command == "New Threshold":
            painter.setPen(QPen(QColor("#b19509"), 1))
            painter.setBrush(QColor("#ffdf28"))
            star = QPainterPath()
            for i in range(10):
                angle = math.pi * i / 5
                radius = 9 if i % 2 == 0 else 4
                point = (16 + radius * math.sin(angle), 14 - radius * math.cos(angle))
                if i == 0:
                    star.moveTo(*point)
                else:
                    star.lineTo(*point)
            star.closeSubpath()
            painter.drawPath(star)
        else:
            for y in (6, 10, 14):
                painter.drawLine(6, y, 14, y)
            painter.setPen(QPen(QColor("#514a39"), 5))
            painter.drawLine(8, 20, 21, 7)
            painter.setPen(QPen(QColor("#efbe36"), 4))
            painter.drawLine(10, 18, 20, 8)
            painter.setPen(QPen(QColor("#c9332a"), 4))
            painter.drawLine(21, 7, 23, 5)
    elif command == "Delete Threshold":
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#cf3026"), 3, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(4, 4, 22, 22)
        painter.drawLine(4, 22, 22, 4)
    elif command == "Edit":
        painter.setBrush(QColor("#84920e"))
        painter.drawRect(3, 4, 13, 17)
        painter.setPen(QPen(QColor("#d7db72"), 1))
        for offset in range(4, 17, 4):
            painter.drawLine(offset, 5, min(16, offset + 9), 18)
        painter.setPen(QPen(QColor("#e11d16"), 2))
        painter.drawLine(19, 13, 19, 23)
        painter.drawLine(14, 18, 24, 18)
    elif command == "Delete":
        painter.setBrush(QColor("#84920e"))
        painter.drawRect(3, 4, 13, 17)
        painter.setBrush(QColor("#e5221c"))
        painter.setPen(QPen(QColor("#e5221c"), 1))
        painter.drawEllipse(11, 10, 13, 13)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(14, 16, 21, 16)
    elif command == "Cut":
        painter.setPen(QPen(QColor("#6b6a65"), 2))
        painter.drawEllipse(3, 17, 5, 5)
        painter.drawEllipse(11, 17, 5, 5)
        painter.drawLine(6, 18, 14, 4)
        painter.drawLine(13, 18, 7, 4)
    elif command in {"Copy", "Paste"}:
        painter.setBrush(QColor("#f4f3ee"))
        painter.drawRect(5, 4, 12, 16)
        painter.drawRect(9, 7, 12, 16)
        if command == "Paste":
            painter.setBrush(QColor("#a9aaa5"))
            painter.drawRect(4, 2, 12, 5)
    elif command == "Import":
        painter.setBrush(QColor("#c99b59"))
        painter.drawRect(5, 14, 16, 8)
        painter.setPen(QPen(QColor("#37a94d"), 3))
        painter.drawLine(13, 3, 13, 16)
        painter.drawLine(8, 11, 13, 16)
        painter.drawLine(18, 11, 13, 16)
    elif command in {"Promote", "Demote"}:
        painter.setBrush(QColor("#f0f0ec"))
        painter.drawRect(3, 2, 15, 21)
        painter.setPen(QPen(QColor("#617895"), 2))
        for y in (7, 11, 15):
            painter.drawLine(6, y, 15, y)
        arrow_y = 7 if command == "Promote" else 17
        painter.drawLine(17, arrow_y, 24, arrow_y)
        painter.drawLine(20, arrow_y - 3, 24, arrow_y)
        painter.drawLine(20, arrow_y + 3, 24, arrow_y)
    painter.end()
    return QIcon(pixmap)


def component_groups(path, step):
    """Read normalized rectangles from simulator-exported JSON components."""
    if Path(path).suffix.lower() != ".json":
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    steps = data.get("inspection_steps") or data.get("steps") or {}
    source = steps.get(step, {}) if steps else data
    entries = (source.get("groups") or source.get("cags") or []) if isinstance(source, dict) else source
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        areas = entry.get("areas", [])
        for area in areas:
            if (not isinstance(area, list) or len(area) < 4 or
                    any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in area[:4])
                    or min(area[2:4]) <= 0):
                raise ValueError(f"Invalid rectangle in {entry['name']}.")
        values = {key: entry[key] for key in ("areas", "cag_code", "gds_layer", "data_type",
                                              "region_id", "priority", "threshold") if key in entry}
        if entry.get("kind") == "DCA":
            values.update(kind="DCA", threshold="Do Not Inspect")
        if data.get("format") == "Puma GDS2CA Component":
            values["gds2ca_component_id"] = data.get("id")
        result[str(entry["name"]).strip()] = values
    return result


def care_area_file_metadata(path: str) -> dict:
    file_path = Path(path)
    if file_path.suffix.lower() == ".rlf":
        return {step: list(groups) for step, groups in read_rlf(file_path).items()}
    fallback = {"Current Step": [file_path.stem or "Imported CAG"]}
    try:
        if file_path.suffix.lower() == ".json":
            payload = json.loads(file_path.read_text(encoding="utf-8"))
            steps = payload.get("inspection_steps") or payload.get("steps")
            if isinstance(steps, dict):
                result = {}
                for step, groups in steps.items():
                    values = groups.get("groups", groups) if isinstance(groups, dict) else groups
                    result[str(step)] = [
                        str(item.get("name", "")).strip() if isinstance(item, dict) else str(item).strip()
                        for item in (values or [])
                    ]
                result = {key: [name for name in value if name] for key, value in result.items()}
                if any(result.values()):
                    return result
            groups = payload.get("groups") or payload.get("cags") or []
            names = [
                str(item.get("name", "")).strip() if isinstance(item, dict) else str(item).strip()
                for item in groups
            ]
            names = [name for name in names if name]
            return {str(payload.get("inspection_step") or "Current Step"): names} if names else fallback
        if file_path.suffix.lower() == ".xml":
            root = ET.parse(file_path).getroot()
            result = {}
            for element in root.iter():
                tag = element.tag.rsplit("}", 1)[-1].lower()
                if "cag" not in tag and "careareagroup" not in tag:
                    continue
                name = str(element.get("name") or element.get("id") or "").strip()
                if not name:
                    continue
                step = str(element.get("step") or element.get("inspectionStep") or "Current Step")
                result.setdefault(step, []).append(name)
            return result or fallback
    except (OSError, ValueError, ET.ParseError, TypeError):
        return fallback
    return fallback


def default_care_area_state() -> dict:
    return {
        "selected_die": [0, 0],
        "groups": [],
        "thresholds": [{
            "name": "Default",
            "algorithm": "HLAT",
            "channels": [1, 2, 3],
            "minimum_size": 0.12,
            "threshold": 45.0,
        }],
        "border": {"x": 2.0, "y": 2.0},
        "die_size_um": [5100.0, 16600.0],
        "always_use_default_expansion_order": True,
        "expansion_order": ["Default"],
        "image_opacity": 100,
        "die_image_opacity": 100,
        "care_area_opacity": 100,
        "defect_opacity": 100,
        "setup_review_defects": [],
    }


def is_gds_group(group):
    return bool("gds_layer" in group or group.get("gds2ca_component_id")
                or group.get("kind") == "GDS2CA")


def imported_group(group):
    kind = group.get("kind")
    return (is_gds_group(group) or bool(group.get("imported_component"))
            or kind in {"Imported", "NP Design Care Area"}
            or (kind not in {"Derived", "NP Image Care Area"} and bool(group.get("source"))))


# Older recipes and GDS2CA components may only have a status string.
_CARE_CHECKS = {
    "V*R*": (False, False), "Needs registration and verification": (False, False),
    "V*R": (True, False), "V*": (True, False), "Needs verification": (True, False),
    "VR*": (False, True), "R*": (False, True), "Needs registration": (False, True),
    "VR": (True, True), "OK": (True, True),
}


def care_area_checks(group):
    default = not imported_group(group)
    registered, verified = _CARE_CHECKS.get(group.get("status"), (default, default))
    return group.get("registered", registered), group.get("verified", verified)


def minimum_area_size(state):
    border = state.get("border") or {}
    return 2 * float(border.get("x", 0)), 2 * float(border.get("y", 0))


def area_too_small(rect, die_size, minimum):
    return any(value < limit and not math.isclose(value, limit, rel_tol=1e-12)
               for value, limit in zip((rect[2] * die_size[0], rect[3] * die_size[1]), minimum))


def care_area_status(group, state):
    """Derive the display value without overwriting registration or training data."""
    registered, verified = care_area_checks(group)
    code = ("" if verified else "V") + ("" if registered else "R")
    text = {"VR": "Registration and verification required.",
            "V": "Registered. Verification required.",
            "R": "Verified. Registration required.",
            "": "Care Area is valid."}[code]
    detail = group.get("status")
    if detail and detail not in _CARE_CHECKS and detail not in ("T", "T*"):
        # Keep specific ACA training, page break and NanoPoint rescan instructions.
        text = detail
        if not code or group.get("requires_rescan"):
            code = detail
    minimum = minimum_area_size(state)
    if any(area_too_small(rect, state["die_size_um"], minimum)
           for rect in group.get("areas", []) if len(rect) >= 4):
        message = (f"Rectangle too small. Minimum width {minimum[0]:g} µm, "
                   f"minimum height {minimum[1]:g} µm (2 × Care Area Border).")
        return "T", message + ("\n" + text if code else "")
    return code or "OK", text


class _ThresholdNameDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.decorationPosition = QStyleOptionViewItem.Right


class _CareStatusDelegate(QStyledItemDelegate):
    """Draw the small red prohibition mark beside each unmet requirement."""

    def paint(self, painter, option, index):
        code = index.data()
        if code not in ("VR", "V", "R", "T"):
            return super().paint(painter, option, index)
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        cell.text = ""
        style = cell.widget.style() if cell.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, cell, painter, cell.widget)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(cell.font)
        ink = cell.palette.highlightedText() if cell.state & QStyle.State_Selected else cell.palette.text()
        width = min(cell.rect.width() / len(code), cell.fontMetrics.height() + 6)
        left = cell.rect.center().x() - len(code) * width / 2
        y = cell.rect.center().y()
        for letter in code:
            painter.setPen(ink.color())
            painter.drawText(QRectF(left, y - 11, width - 8, 20), Qt.AlignCenter, letter)
            painter.setPen(QPen(QColor("#eb1616"), 1.6))
            painter.setBrush(Qt.NoBrush)
            x = left + width - 9
            painter.drawEllipse(QRectF(x, y, 8, 8))
            painter.drawLine(round(x + 1), y + 7, round(x + 7), y + 1)
            left += width
        painter.restore()


def normalized_care_area_state(state: dict | None) -> dict:
    result = default_care_area_state()
    if isinstance(state, dict):
        result.update(deepcopy(state))
        if "image_opacity" in state and "care_area_opacity" not in state:
            result["care_area_opacity"] = int(state["image_opacity"])
    result["groups"] = deepcopy(result.get("groups") or [])
    result["thresholds"] = deepcopy(result.get("thresholds") or default_care_area_state()["thresholds"])
    names = [item["name"] for item in result["thresholds"]]
    order = [name for name in result.get("expansion_order", []) if name in names]
    result["expansion_order"] = order + [name for name in names if name not in order]
    refresh_derived_groups(result["groups"])
    return result


def apply_care_area_offset(
    groups,
    indexes,
    offset_x_um,
    offset_y_um,
    die_size_um=(5100.0, 16600.0),
):
    try:
        die_width_um, die_height_um = [float(value) for value in die_size_um[:2]]
    except (TypeError, ValueError):
        raise ValueError("die size must contain numeric X and Y dimensions") from None
    if die_width_um <= 0 or die_height_um <= 0:
        raise ValueError("die size must be greater than zero")
    offset_x = float(offset_x_um) / die_width_um
    offset_y = float(offset_y_um) / die_height_um
    result = deepcopy(groups)
    for index in indexes:
        if not 0 <= index < len(result):
            continue
        moved = []
        for area in result[index].get("areas", []):
            x, y, width, height = area[:4]
            nx = float(x) + float(offset_x)
            ny = float(y) + float(offset_y)
            if nx < 0 or ny < 0 or nx + width > 1 or ny + height > 1:
                raise ValueError("offset moves a Care Area outside the die")
            moved.append([nx, ny, width, height] + list(area[4:]))
        result[index]["areas"] = moved
        result[index]["offset"] = [
            float(result[index].get("offset", [0, 0])[0]) + float(offset_x),
            float(result[index].get("offset", [0, 0])[1]) + float(offset_y),
        ]
        previous_um = result[index].get("offset_um", [0, 0])
        result[index]["offset_um"] = [
            float(previous_um[0]) + float(offset_x_um),
            float(previous_um[1]) + float(offset_y_um),
        ]
    return result


def grow_shrink_areas(areas, margins):
    left, top, right, bottom = [float(value) for value in margins]
    result = []
    for area in areas:
        x, y, width, height = [float(value) for value in area[:4]]
        nx = max(0.0, x - left)
        ny = max(0.0, y - top)
        end_x = min(1.0, x + width + right)
        end_y = min(1.0, y + height + bottom)
        if end_x > nx and end_y > ny:
            result.append([nx, ny, end_x - nx, end_y - ny] + list(area[4:]))
    return result


def intersect_care_areas(first, second):
    result = []
    for left in first:
        ax, ay, aw, ah = [float(value) for value in left[:4]]
        for right in second:
            bx, by, bw, bh = [float(value) for value in right[:4]]
            x = max(ax, bx)
            y = max(ay, by)
            end_x = min(ax + aw, bx + bw)
            end_y = min(ay + ah, by + bh)
            if end_x > x and end_y > y:
                result.append([x, y, end_x - x, end_y - y])
    return result


def refresh_derived_groups(groups):
    by_name = {group.get("name"): group for group in groups}
    for _ in range(len(groups)):
        changed = False
        for group in groups:
            operation = group.get("derived_operation")
            parents = [by_name.get(name) for name in group.get("parents", [])]
            if operation == "grow_shrink" and parents and parents[0]:
                areas = grow_shrink_areas(
                    parents[0].get("areas", []),
                    group.get("margins", [0, 0, 0, 0]),
                )
            elif operation == "intersection" and len(parents) == 2 and all(parents):
                areas = intersect_care_areas(
                    parents[0].get("areas", []), parents[1].get("areas", [])
                )
            else:
                continue
            if areas != group.get("areas", []):
                group["areas"] = areas
                changed = True
        if not changed:
            break


def delete_groups_with_descendants(groups, indexes):
    remove_names = {
        groups[index].get("name")
        for index in indexes
        if 0 <= index < len(groups)
    }
    changed = True
    while changed:
        changed = False
        for group in groups:
            if group.get("name") in remove_names:
                continue
            parents = list(group.get("parents", []))
            if group.get("parent"):
                parents.append(group.get("parent"))
            if any(parent in remove_names for parent in parents):
                remove_names.add(group.get("name"))
                changed = True
    return [group for group in groups if group.get("name") not in remove_names]


def generate_page_break_groups(search_area, training_area, parent_name="ACA"):
    sx, sy, sw, sh = [float(value) for value in search_area]
    tx, ty, tw, th = [float(value) for value in training_area]
    if sw <= 0 or sh <= 0 or tw <= 0 or th <= 0:
        raise ValueError("search and training areas must have positive dimensions")
    if tx < sx or ty < sy or tx + tw > sx + sw or ty + th > sy + sh:
        raise ValueError("training area must remain inside the ACA search area")
    thickness = min(0.01, tw / 8, th / 8)
    vertical_positions = []
    x = tx
    while x > sx + thickness:
        vertical_positions.append(x)
        x -= tw
    x = tx + tw
    while x < sx + sw - thickness:
        vertical_positions.append(x)
        x += tw
    vertical = [[x, sy, thickness, sh] for x in sorted(vertical_positions)]
    horizontal_positions = []
    y = ty
    while y > sy + thickness:
        horizontal_positions.append(y)
        y -= th
    y = ty + th
    while y < sy + sh - thickness:
        horizontal_positions.append(y)
        y += th
    horizontal = [[sx, y, sw, thickness] for y in sorted(horizontal_positions)]
    common = {
        "threshold": "Do Not Inspect",
        "status": "OK",
        "enabled": True,
        "show": True,
        "registered": True,
        "verified": True,
        "parent": parent_name,
        "do_not_inspect": True,
    }
    return [
        {
            **common,
            "name": f"{parent_name} Horizontal Page Break",
            "kind": "Horizontal Page Break",
            "cag_code": 0,
            "areas": horizontal,
        },
        {
            **common,
            "name": f"{parent_name} Vertical Page Break",
            "kind": "Vertical Page Break",
            "cag_code": 0,
            "areas": vertical,
        },
    ]


def aca_dram_example():
    """Return a deterministic repeating-cell example for ACA training and QA."""
    return {
        "name": "DRAM Array Example",
        "search_area": [0.08, 0.10, 0.84, 0.80],
        "training_area": [0.08, 0.10, 0.14, 0.16],
        "use_test_optics": True,
        "skip_fourier_filter": False,
        "cib_parameters": {
            "clip": 4.0,
            "offset": 0.0,
            "l0": 1.0,
            "k": 1.0,
        },
    }


def is_page_break_group(group):
    return group.get("kind") in {"Horizontal Page Break", "Vertical Page Break"}


def move_page_break(groups, source_index, area_index, target_index=None):
    result = deepcopy(groups)
    if not 0 <= source_index < len(result) or not is_page_break_group(result[source_index]):
        raise ValueError("select a Horizontal or Vertical Page Break group")
    source = result[source_index]
    areas = source.get("areas", [])
    if not 0 <= area_index < len(areas):
        raise ValueError("select a Page Break to move")
    if target_index is None:
        matching = sum(1 for item in result if item.get("kind") == source.get("kind")) + 1
        target = deepcopy(source)
        target["name"] = f"{source['kind']} {matching}"
        target["areas"] = []
        result.append(target)
        target_index = len(result) - 1
    if not 0 <= target_index < len(result) or target_index == source_index:
        raise ValueError("select a different Page Break group")
    target = result[target_index]
    if target.get("kind") != source.get("kind"):
        raise ValueError("Page Breaks can only move between groups of the same orientation")
    target.setdefault("areas", []).append(areas.pop(area_index))
    return result, target_index


def repeat_page_break(areas, search_area=None):
    result = deepcopy(areas)
    if len(result) < 2:
        raise ValueError("create two Page Breaks before using Repeat Page Break")
    previous, current = result[-2][:4], result[-1][:4]
    candidate = [
        float(current[0]) + float(current[0]) - float(previous[0]),
        float(current[1]) + float(current[1]) - float(previous[1]),
        float(current[2]),
        float(current[3]),
    ]
    bx, by, bw, bh = [float(value) for value in (search_area or [0, 0, 1, 1])]
    if (
        candidate[0] < bx
        or candidate[1] < by
        or candidate[0] + candidate[2] > bx + bw
        or candidate[1] + candidate[3] > by + bh
    ):
        raise ValueError("repeated Page Break falls outside the ACA search area")
    result.append(candidate)
    return result


def sort_page_break_groups(groups, indexes, separation_um, die_size_um=(5100.0, 16600.0)):
    result = deepcopy(groups)
    selected = sorted({int(index) for index in indexes})
    if not selected or any(not 0 <= index < len(result) for index in selected):
        raise ValueError("select at least one Page Break group")
    source_groups = [result[index] for index in selected]
    if any(not is_page_break_group(group) for group in source_groups):
        raise ValueError("only Page Break groups can be sorted")
    kind = source_groups[0].get("kind")
    if any(group.get("kind") != kind for group in source_groups):
        raise ValueError("sort Horizontal and Vertical Page Break groups separately")
    dimension = float(die_size_um[0] if kind == "Vertical Page Break" else die_size_um[1])
    if dimension <= 0 or float(separation_um) < 0:
        raise ValueError("enter a valid Page Break size separation")
    axis = 2 if kind == "Vertical Page Break" else 3
    tolerance = float(separation_um) / dimension
    areas = sorted(
        (deepcopy(area) for group in source_groups for area in group.get("areas", [])),
        key=lambda area: float(area[axis]),
    )
    bins = []
    for area in areas:
        if not bins or abs(float(area[axis]) - float(bins[-1][0][axis])) > tolerance:
            bins.append([area])
        else:
            bins[-1].append(area)
    insert_at = selected[0]
    for index in reversed(selected):
        result.pop(index)
    base = deepcopy(source_groups[0])
    replacements = []
    for number, grouped_areas in enumerate(bins, start=1):
        group = deepcopy(base)
        group["name"] = f"{kind} {number}"
        group["areas"] = grouped_areas
        replacements.append(group)
    result[insert_at:insert_at] = replacements
    return result


def combine_page_break_groups(groups, indexes, group_numbers):
    result = deepcopy(groups)
    selected = sorted({int(index) for index in indexes})
    if not selected or any(not 0 <= index < len(result) for index in selected):
        raise ValueError("select at least one Page Break group")
    source_groups = [result[index] for index in selected]
    if any(not is_page_break_group(group) for group in source_groups):
        raise ValueError("only Page Break groups can be combined")
    kind = source_groups[0].get("kind")
    if any(group.get("kind") != kind for group in source_groups):
        raise ValueError("combine Horizontal and Vertical Page Break groups separately")

    buckets = {}
    for index, group in zip(selected, source_groups):
        number = max(1, int(group_numbers.get(index, 1)))
        buckets.setdefault(number, []).append(group)

    insert_at = selected[0]
    for index in reversed(selected):
        result.pop(index)
    replacements = []
    for number in sorted(buckets):
        combined = deepcopy(buckets[number][0])
        combined["name"] = f"{kind} {number}"
        combined["areas"] = [
            deepcopy(area)
            for group in buckets[number]
            for area in group.get("areas", [])
        ]
        replacements.append(combined)
    result[insert_at:insert_at] = replacements
    return result


def care_area_coverage_report(groups):
    report = []
    for group in groups:
        defined = sum(float(area[2]) * float(area[3]) for area in group.get("areas", []))
        border_loss = min(defined, len(group.get("areas", [])) * 0.0004)
        inspected = max(0.0, defined - border_loss)
        report.append(
            {
                "name": group.get("name", "Care Area"),
                "defined_percent": min(100.0, defined * 100),
                "inspected_percent": min(100.0, inspected * 100),
            }
        )
    return report


class SetupReviewDefectsDialog(QDialog):
    def __init__(self, defects, previous=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Setup-Review - Defect Data")
        self.resize(700, 430)
        previous_marks = {
            int(item.get("id", 0)): bool(item.get("marked"))
            for item in (previous or [])
        }
        self.defects = deepcopy(defects)
        self.result_defects = []
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Marked", "Defect ID", "X", "Y", "Class Code"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for defect in self.defects:
            row = self.table.rowCount()
            self.table.insertRow(row)
            mark = QTableWidgetItem("")
            mark.setCheckState(
                Qt.Checked if previous_marks.get(int(defect.get("id", 0)), False) else Qt.Unchecked
            )
            self.table.setItem(row, 0, mark)
            for column, key in enumerate(("id", "x", "y", "class_code"), start=1):
                self.table.setItem(row, column, QTableWidgetItem(str(defect.get(key, ""))))
        if self.table.rowCount():
            self.table.selectRow(0)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        mark_selected = QPushButton("Mark Selected Defects")
        mark_selected.clicked.connect(lambda: self._set_selected_mark(True))
        clear_marks = QPushButton("Clear Marks")
        clear_marks.clicked.connect(self._clear_marks)
        finish = QPushButton("End")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(mark_selected)
        buttons.addWidget(clear_marks)
        buttons.addStretch(1)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _set_selected_mark(self, marked: bool):
        for model_index in self.table.selectionModel().selectedRows():
            self.table.item(model_index.row(), 0).setCheckState(
                Qt.Checked if marked else Qt.Unchecked
            )

    def _clear_marks(self):
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(Qt.Unchecked)

    def _finish(self):
        self.result_defects = []
        for row, defect in enumerate(self.defects):
            item = deepcopy(defect)
            item["marked"] = self.table.item(row, 0).checkState() == Qt.Checked
            self.result_defects.append(item)
        self.accept()


def setup_review_positions(attachment, wafer_map, die_size):
    """Keep Review in wafer coordinates and project each DOI onto the Die View."""
    width, height = die_size
    if width <= 0 or height <= 0:
        return [], {}
    layout = (attachment.get("inspection_geometry") or {}).get("layout") or wafer_map or {}
    grid = InspectionGrid({}, dict(layout, die_pitch_width=width, die_pitch_height=height))
    rows, positions = [], {}
    for source in attachment.get("defects") or []:
        defect = dict(source)
        try:
            key = defect["id"]
            if "xrel" in defect and "yrel" in defect:
                # KLARF measures microns from the lower-left, the canvas from the upper-left.
                u, v = float(defect["xrel"]) / width, 1 - float(defect["yrel"]) / height
                if not (attachment.get("die_pitch_x") and attachment.get("die_pitch_y")
                        and attachment.get("wafer_diameter_mm")):
                    left, top = grid.corner(grid.origin[0] + int(defect.get("die_x", 0)),
                                            grid.origin[1] - int(defect.get("die_y", 0)))
                    defect.update(x=(left + u * width) / grid.radius, y=-(top + v * height) / grid.radius)
            elif attachment.get("coordinate_space") == "wafer" or attachment.get("inspection_geometry"):
                _, _, u, v = grid.recipe_position(float(defect["x"]), float(defect["y"]))
            else:
                # Older Setup attachments stored fractions in the Die View itself.
                u, v = float(defect["x"]), float(defect["y"])
            if not (0 <= u <= 1 and 0 <= v <= 1):
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        positions[key] = {"id": key, "x": u, "y": v}
        rows.append(defect)
    return rows, positions


class HotSpotInstructionsDialog(QDialog):
    def __init__(self, die_size, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Instructions")
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Specify size of CA to be drawn around hot spots"), 0, 0, 1, 4)
        self.width_um, self.height_um = QDoubleSpinBox(), QDoubleSpinBox()
        for column, label, field, limit, initial in (
            (0, "CA - Width", self.width_um, die_size[0], 9.750),
            (2, "Height", self.height_um, die_size[1], 7.280),
        ):
            field.setDecimals(3)
            field.setRange(0.001, limit)
            field.setSingleStep(0.001)
            field.setSuffix(" µm")
            field.setValue(initial)
            layout.addWidget(QLabel(label), 1, column)
            layout.addWidget(field, 1, column + 1)
        done = QPushButton("Done")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(done, 0, 4)
        layout.addWidget(cancel, 1, 4)


@dataclass(frozen=True)
class _CornerMark:
    position: tuple[float, float]


@dataclass
class _FillEdit:
    """A geometry undo entry with the range needed to revise or repeat its block."""
    groups: list
    start: int
    block_size: int
    point: tuple[float, float]
    config: dict
    endpoints_only: bool = False


class CareAreasDialog(QDialog):
    ZOOM_PERCENTAGES = (25, 50, 75, 100, 150, 200, 300, 400, 800, 1600, 3200, 6400, 12800, 20900)

    def __init__(
        self,
        state=None,
        *,
        can_overwrite=False,
        overwrite_modes=(),
        fill_min_gap_um=COPY_FILL_MIN_GAP_UM,
        sensitivity_state=None,
        segmentation_state=None,
        feature_vector_version="3.0A",
        test_mode="Random",
        defect_data=None,
        wafer_map=None,
        wafer_aligned=False,
        test_name="Test 1",
        orientation=180,
        embedded=False,
        parent=None,
    ):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.state = normalized_care_area_state(state)
        # Stage test-level settings separately from the layout copied by Overwrite All.
        self.test_parameters = {"feature_vector_version": feature_vector_version}
        if sensitivity_state is not None:
            self.test_parameters["sensitivity"] = deepcopy(sensitivity_state)
        if segmentation_state is not None:
            self.test_parameters["segmentation"] = deepcopy(segmentation_state)
        self.blank_wafer = self.state.get("coordinate_space") == "wafer"
        self.view_name = "Wafer View" if self.blank_wafer else "Die View"
        self.test_mode = test_mode
        self.defect_data = deepcopy(defect_data or {})
        self.wafer_aligned = bool(wafer_aligned)
        self.wafer_map = wafer_map or {}
        self.orientation = orientation
        if not self.blank_wafer:
            width, height = self.state["die_size_um"]
            self.state["die_size_um"] = [
                float(self.wafer_map.get("die_pitch_width") or width),
                float(self.wafer_map.get("die_pitch_height") or height),
            ]
        self.review_rows, self.defect_positions = setup_review_positions(
            self.defect_data, self.wafer_map, self.state["die_size_um"]
        )
        self.state["setup_review_defects"] = [
            {**self.defect_positions[d["id"]], "marked": bool(d.get("marked")), "selected": bool(d.get("selected"))}
            for d in self.state["setup_review_defects"] if d.get("id") in self.defect_positions
        ]
        self.test_name = str(test_name or "Test 1")
        self.result_state = None
        self.overwrite_all = False
        self.changed = False
        self.active_group = -1
        self.group_clipboard = None
        self.area_started = False
        self.redrawing_group = False
        self.area_edit_snapshot = None
        self.joystick_timer = StageJoystick(self, self._step_stage)
        self._stage_listener = self._follow_stage
        self.fill_configuration = None
        self.fill_min_gap_um = fill_min_gap_um
        self.dca_start = None
        self.grow_shrink_editor = None
        self.grow_shrink_parent_name = ""
        self.grow_shrink_disabled_states = {}
        self.can_overwrite = bool(can_overwrite)
        self.overwrite_modes = tuple(overwrite_modes)
        self._loading = False
        self.setWindowTitle("Care Areas")
        self.resize(1440, 860)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; font-family: Arial; font-size: 10px; }"
            "QFrame#pane QPushButton { min-width: 0px; min-height: 22px; padding: 2px 4px; }"
            "QFrame#pane QPushButton::menu-indicator { width: 7px; right: 2px; }"
            "QFrame#pane QComboBox { min-height: 20px; padding: 1px 2px; }"
            "QTableWidget { background: #f0efeb; gridline-color: #aaa69d; }"
            "QHeaderView::section { background: #dad7cf; border: 1px solid #9a968d; padding: 3px; }"
            "QFrame#pane { border: 1px solid #a8a49a; background: #e7e4dc; }"
        )
        self.select_die_page = None
        self.pages = QStackedWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)
        self.editor_page = QWidget()
        self.pages.addWidget(self.editor_page)
        root = QVBoxLayout(self.editor_page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(theme.PANE_GAP)
        self.view_menu_bar = QMenuBar()
        view_menu = self.view_menu_bar.addMenu("View")
        view_menu.addAction("Reset Wafermap Zoom", self._fit_die_view)
        wafermap_image_menu = view_menu.addMenu("Wafermap Image")
        self.macro_view_action = wafermap_image_menu.addAction(
            "Toggle WaferMap Image"
        )
        self.acquire_macro_action = wafermap_image_menu.addAction("Acquire")
        self.macro_view_action.setCheckable(True)
        self.macro_view_action.setChecked(False)
        self.macro_view_action.setEnabled(False)
        self.macro_view_action.toggled.connect(self._toggle_macro_image)
        self.acquire_macro_action.triggered.connect(self._acquire)
        root.addWidget(self.view_menu_bar)
        self.area_warning = QFrame()
        self.area_warning.setObjectName("areaWarning")
        self.area_warning.setStyleSheet(
            "QFrame#areaWarning { background: #ffd4d1; border: 1px solid #c95048; }"
            "QFrame#areaWarning QLabel { color: #73170e; font-weight: bold; }"
        )
        warning_layout = QHBoxLayout(self.area_warning)
        warning_layout.setContentsMargins(8, 3, 4, 3)
        self.warning_text = QLabel()
        self.warning_text.setWordWrap(True)
        self.warning_text.setAlignment(Qt.AlignCenter)
        warning_layout.addWidget(self.warning_text, 1)
        self.close_warning = QToolButton()
        self.close_warning.setText("×")
        self.close_warning.setAccessibleName("Dismiss warning")
        self.close_warning.clicked.connect(self.area_warning.hide)
        warning_layout.addWidget(self.close_warning)
        self.warning_timer = QTimer(self)
        self.warning_timer.setSingleShot(True)
        self.warning_timer.timeout.connect(self.area_warning.hide)
        self.area_warning.hide()
        root.addWidget(self.area_warning)
        self.panes = QSplitter(Qt.Horizontal)
        self.panes.addWidget(self._die_view())
        self.panes.widget(0).setMinimumWidth(555)
        self.right_panes = QSplitter(Qt.Vertical)
        self.right_panes.setMinimumWidth(425)
        self.right_panes.addWidget(self._groups_pane())
        self.right_panes.addWidget(self._sensitivity_pane())
        self.right_panes.setChildrenCollapsible(False)
        self.right_panes.setSizes([530, 470])
        self.panes.addWidget(self.right_panes)
        self.panes.setChildrenCollapsible(False)
        self.panes.setSizes([1280, 720])
        root.addWidget(self.panes, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(8, 0, 8, 8)
        footer.setSpacing(theme.PANE_GAP)
        self.info = QLabel(f"Select a Care Area type, then drag over the {self.view_name}.")
        skipped = len(self.defect_data.get("defects") or []) - len(self.review_rows)
        if skipped:
            self.info.setText(f"Skipped {skipped} defects with missing or out-of-die coordinates.")
        elif self.review_rows:
            self.info.setText("Use Review to mark defects. Scroll over a defect to zoom.")
        self.info.setWordWrap(True)
        footer.addWidget(self.review_button)
        footer.addWidget(self.info, 1)
        self.overwrite_finish_button = QPushButton("Finish && Overwrite All Tests")
        self.overwrite_finish_button.setAutoDefault(False)
        self.overwrite_finish_button.setToolTip(
            "Replace Care Area groups and threshold names in other defined tests with the same "
            "orientation. Sensitivity settings are not copied."
        )
        self.overwrite_finish_button.setEnabled(self.can_overwrite)
        self.overwrite_finish_button.clicked.connect(lambda: self._finish(True))
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(lambda: self._finish(False))
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        for button, icon in ((self.overwrite_finish_button, "Overwrite"),
                             (self.finish_button, "Finish"), (self.cancel_button, "Cancel")):
            button.setIcon(care_area_command_icon(icon))
            button.setIconSize(QSize(20, 20))
            button.setMinimumSize(108, 32)
            footer.addWidget(button)
        root.addLayout(footer)
        self._refresh()

    def _die_view(self):
        pane = QFrame()
        pane.setObjectName("pane")
        layout = QVBoxLayout(pane)
        self.die_view_layout = layout
        layout.setContentsMargins(4, 4, 4, 4)
        self.die_toolbar = QFrame()
        self.die_toolbar.setObjectName("dieToolbar")
        self.die_toolbar.setStyleSheet(
            "QFrame#dieToolbar { border: 1px solid #aaa69e; background: "
            "qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #f1efe9,stop:1 #cecac2); }"
            "QToolButton { padding: 1px; }"
        )
        toolbar = QHBoxLayout(self.die_toolbar)
        toolbar.setContentsMargins(5, 1, 3, 1)
        toolbar.setSpacing(2)
        toolbar.addWidget(QLabel(self.view_name))
        toolbar.addSpacing(6)
        toolbar.addWidget(QLabel("Zoom:"))

        def tool(name):
            button = QToolButton()
            button.setAutoRaise(True)
            button.setIcon(die_view_icon(name))
            button.setIconSize(QSize(23, 23))
            button.setFixedSize(28, 28)
            button.setAccessibleName(name)
            button.setToolTip(name)
            toolbar.addWidget(button)
            return button

        self.zoom_out_button = tool("Zoom Out")
        # Use equal slider travel for each doubling, including at high magnification.
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setAccessibleName("Die View zoom")
        self.zoom_slider.setRange(
            math.floor(100 * math.log2(self.ZOOM_PERCENTAGES[0] / 100)),
            math.ceil(100 * math.log2(self.ZOOM_PERCENTAGES[-1] / 100)),
        )
        self.zoom_slider.setMaximumWidth(150)
        self.zoom_slider.setMinimumWidth(55)
        toolbar.addWidget(self.zoom_slider, 1)
        self.zoom_in_button = tool("Zoom In")
        self.zoom_value = QComboBox()
        self.zoom_value.setAccessibleName("Zoom value")
        self.zoom_value.setEditable(True)
        self.zoom_value.lineEdit().setReadOnly(True)
        self.zoom_value.setFixedWidth(76)
        self.zoom_value.addItems([f"{percent}%" for percent in self.ZOOM_PERCENTAGES])
        toolbar.addWidget(self.zoom_value)
        self.fit_button = tool("Zoom to Fit")
        self.undo_button = tool("Undo")
        self.redo_button = tool("Redo")
        self.undo_button.clicked.connect(self._undo)
        self.redo_button.clicked.connect(self._redo)
        toolbar.addStretch(2)
        self.measure_button = tool("Measuring Tape Tool")
        self.measure_button.setCheckable(True)
        self.measure_button.toggled.connect(self._toggle_measurement)
        self.show_button = QToolButton()
        self.show_button.setIcon(die_view_icon("Show"))
        self.show_button.setIconSize(QSize(23, 23))
        self.show_button.setText("Show")
        self.show_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.show_button.setPopupMode(QToolButton.InstantPopup)
        self.show_button.setAutoRaise(True)
        self.acquire_macro_action.setEnabled(not self.blank_wafer)
        self.show_button.setMenu(self._show_menu())
        toolbar.addWidget(self.show_button)
        self.review_button = QPushButton("Review")
        self.review_button.setEnabled(bool(self.review_rows) and self.wafer_aligned)
        if not self.defect_data:
            self.review_button.setToolTip("Attach defect data before opening Setup-Review.")
        elif not self.review_rows:
            self.review_button.setToolTip("No attached defects have usable die coordinates.")
        elif not self.wafer_aligned:
            self.review_button.setToolTip("Align the wafer before opening Setup-Review.")
        self.review_button.clicked.connect(self._open_setup_review)
        layout.addWidget(self.die_toolbar)
        self.canvas = CareAreaCanvas(
            self.state,
            self._area_added,
            self._area_selected,
            self._measurement_completed,
            wafer_map=self.wafer_map,
            defects=self._display_defects(),
            on_zoom=self.set_zoom_percent,
            on_stage_moved=self._stage_moved,
            on_position_inspected=self._position_inspected,
        )
        self.zoom_slider.valueChanged.connect(
            lambda tick: self.set_zoom_percent(round(100 * 2 ** (tick / 100)))
        )
        self.zoom_value.currentTextChanged.connect(self._select_zoom)
        self.zoom_out_button.clicked.connect(lambda: self.set_zoom_percent(round(self.canvas.zoom * 80)))
        self.zoom_in_button.clicked.connect(lambda: self.set_zoom_percent(round(self.canvas.zoom * 125)))
        self.set_zoom_percent(100)
        self.fit_button.clicked.connect(self._fit_die_view)
        viewport = QGridLayout()
        viewport.setSpacing(0)
        viewport.addWidget(self.canvas, 0, 0)
        viewport.addWidget(self.canvas.horizontal_scroll, 1, 0)
        viewport.addWidget(self.canvas.vertical_scroll, 0, 1)
        layout.addLayout(viewport, 1)
        self.navigation_info = QLabel()
        self.navigation_info.setWordWrap(True)
        layout.addWidget(self.navigation_info)
        self.tape_legend = TapeLegend()
        self.tape_legend.hide()
        layout.addWidget(self.tape_legend)
        self.stage_controls = QWidget()
        stage = QHBoxLayout(self.stage_controls)
        stage.setContentsMargins(0, 0, 0, 0)
        stage.setSpacing(3)
        stage.addWidget(QLabel("Move Stage"))
        self.stage_step = QComboBox()
        self.stage_step.setAccessibleName("Move Stage step")
        self.stage_step.addItem("1% of die" if not self.blank_wafer else "1% of wafer", None)
        for step in (0.1, 0.5, 1, 2, 5, 10, 50, 100, 500):
            self.stage_step.addItem(f"{step} µm", step)
        stage.addWidget(self.stage_step)
        self.move_stage_buttons = {}
        for direction, icon, dx, dy in (
            ("Left", QStyle.SP_ArrowLeft, -1, 0),
            ("Up", QStyle.SP_ArrowUp, 0, -1),
            ("Down", QStyle.SP_ArrowDown, 0, 1),
            ("Right", QStyle.SP_ArrowRight, 1, 0),
        ):
            button = QPushButton()
            button.setFixedSize(28, 28)
            button.setIcon(self.style().standardIcon(icon))
            button.setAccessibleName(f"Move stage {direction.lower()}")
            button.setToolTip(f"Move stage {direction.lower()}")
            button.clicked.connect(
                lambda checked=False, move_x=dx, move_y=dy: self._step_stage(move_x, move_y)
            )
            self.move_stage_buttons[direction] = button
            stage.addWidget(button)
        self.center_stage_button = QPushButton("Center")
        self.center_stage_button.setFixedWidth(52)
        self.center_stage_button.setAccessibleName("Center stage")
        self.center_stage_button.setToolTip("Move stage to die center")
        self.center_stage_button.clicked.connect(self._center_stage)
        stage.addWidget(self.center_stage_button)
        stage.addStretch()
        self.macro_view_button = QPushButton("MacroView")
        self.macro_view_button.setCheckable(True)
        self.macro_view_button.setEnabled(False)
        self.macro_view_button.setToolTip("Toggle WaferMap Image (View > Wafermap Image > Acquire)")
        self.macro_view_button.toggled.connect(self.macro_view_action.setChecked)
        self.macro_view_action.toggled.connect(self.macro_view_button.setChecked)
        self.macro_view_button.setVisible(not self.blank_wafer)
        stage.addWidget(self.macro_view_button)
        layout.addWidget(self.stage_controls)
        self.edit_care_area_panel = QFrame()
        self.edit_care_area_panel.setObjectName("pane")
        edit = QGridLayout(self.edit_care_area_panel)
        edit.setContentsMargins(8, 5, 8, 5)
        edit.setHorizontalSpacing(8)
        edit.setVerticalSpacing(4)
        edit_title = QLabel("Edit Care Area")
        edit_title.setStyleSheet("font-weight: 600;")
        edit.addWidget(edit_title, 0, 0, 1, 5)
        self.edit_instruction = QLabel(
            "Move stage to the beginning of the care area and click Start Care Area, "
            "or click Fill to fill the region with care areas."
        )
        self.edit_instruction.setWordWrap(True)
        edit.addWidget(self.edit_instruction, 1, 0, 1, 5)

        self.undo_area_button = QPushButton("Undo")
        self.undo_area_button.setIcon(die_view_icon("Undo"))
        self.undo_area_button.clicked.connect(self._undo)
        edit.addWidget(self.undo_area_button, 2, 0)
        self.start_area_button = QPushButton("Start Care Area")
        self.start_area_button.setIcon(care_area_hand_icon())
        self.start_area_button.clicked.connect(self._start_area)
        edit.addWidget(self.start_area_button, 2, 1)
        self.start_dca = QCheckBox("Start Area begins a\nnew Don't Care Area")
        self.start_dca.toggled.connect(self._toggle_dca)
        edit.addWidget(self.start_dca, 2, 2, 1, 2)
        self.redo_area_button = QPushButton("Redo")
        self.redo_area_button.setIcon(die_view_icon("Redo"))
        self.redo_area_button.clicked.connect(self._redo)
        edit.addWidget(self.redo_area_button, 2, 4)

        self.fill_button = QPushButton("Fill")
        self.fill_button.setIcon(care_area_hand_icon())
        self.fill_button.clicked.connect(self._fill)
        edit.addWidget(self.fill_button, 3, 0)
        self.no_fill_button = QPushButton("No Fill")
        self.no_fill_button.setToolTip("Keep only the upper-left and lower-right rectangles of the last fill.")
        self.no_fill_button.setIcon(care_area_hand_icon())
        self.no_fill_button.clicked.connect(self._no_fill)
        edit.addWidget(self.no_fill_button, 3, 1)
        self.fill_settings_button = QPushButton("Fill Settings")
        self.fill_settings_button.clicked.connect(self._fill_settings)
        edit.addWidget(self.fill_settings_button, 3, 2)

        self.finish_area_button = QPushButton("Done")
        self.finish_area_button.setIcon(care_area_command_icon("Finish"))
        self.finish_area_button.setEnabled(False)
        self.finish_area_button.clicked.connect(self._finish_area)
        edit.addWidget(self.finish_area_button, 1, 5)
        self.cancel_area_button = QPushButton("Cancel")
        self.cancel_area_button.setIcon(care_area_command_icon("Cancel"))
        self.cancel_area_button.clicked.connect(self._cancel_area_edit)
        edit.addWidget(self.cancel_area_button, 2, 5)
        edit.setColumnStretch(3, 1)
        layout.addWidget(self.edit_care_area_panel)
        self._update_edit_controls()
        return pane

    def _show_menu(self):
        def toggle(title, callback, checked=True):
            action = QAction(title, self.show_button)
            action.setCheckable(True)
            action.setChecked(checked)
            action.toggled.connect(callback)
            return action

        self.show_rulers_action = toggle("Show rulers", self._set_ruler_visibility, False)
        self.show_tooltips_action = toggle("Show position tool tips", self._set_tooltip_visibility)
        self.show_info_action = toggle("Show information bar", self._update_information_bar)
        self.show_image_action = toggle("Show Die Image", self._set_image_visibility, not self.blank_wafer)
        self.show_image_action.setEnabled(not self.blank_wafer)
        self.show_care_areas_action = toggle("Show Care Areas", self._set_care_area_visibility)
        self.show_defects_action = toggle(
            "Show Defects", self._set_defect_visibility, self.state.get("show_defects", True)
        )
        menu = DieViewShowMenu(
            self.show_button,
            [("rulers", self.show_rulers_action), ("tips", self.show_tooltips_action),
             ("info", self.show_info_action)],
            [("die_image", "Die Image", self.show_image_action),
             ("care_area", "Care Area", self.show_care_areas_action),
             ("defect", "Defects", self.show_defects_action)],
            self.state, self._set_layer_opacity,
        )
        self.opacity_sliders = menu.sliders
        return menu

    def _update_information_bar(self):
        visible = self.show_info_action.isChecked()
        measuring = self.canvas.measurement_enabled
        self.navigation_info.setVisible(visible and not measuring)
        self.tape_legend.setVisible(visible and measuring)

    def _groups_pane(self):
        pane = QFrame()
        pane.setObjectName("pane")
        layout = QVBoxLayout(pane)
        self.group_buttons = {}
        self.more_button = QPushButton("More...")
        more_menu = QMenu(self.more_button)
        self.more_actions = {}
        more_actions = [
            ("Setup Care Area Border", lambda: self._more("Setup Care Area Border")),
            ("Select Die", lambda: self._more("Select Die")),
            ("Re-Register", self._register_group),
            ("Verify Group", self._verify_group),
            ("Mark Group as Verified", self._mark_verified),
            ("Apply Offset", self._apply_offset),
            ("Edit Page Breaks", self._edit_page_breaks),
            ("Sort PageBreak Group", self._sort_page_breaks),
            ("Area Defined in Each CAG report", self._show_cag_report),
            ("Image Display Window", self._open_image_display),
            ("Die, Border, and Display Options...", lambda: self._more()),
        ]
        for label, handler in more_actions:
            if self.blank_wafer and label in {"Image Display Window", "Select Die"}:
                continue
            action = more_menu.addAction(label, handler)
            self.more_actions[label] = action
            if label == "Image Display Window":
                self.image_display_action = action
        self.more_button.setMenu(more_menu)
        self.group_header = QHBoxLayout()
        self.group_header.addWidget(QLabel(f"{self.test_name} - Care Area Groups"))
        self.group_header.addStretch(1)
        self.group_header.addWidget(self.more_button)
        layout.addLayout(self.group_header)

        self.group_command_grid = QGridLayout()
        self.group_command_grid.setHorizontalSpacing(3)
        self.group_command_grid.setVerticalSpacing(5)
        primary_actions = [
            ("CA", lambda: self._new_group("CA")),
            ("DCA", lambda: self._new_group("DCA")),
            ("ACA", self._new_auto_group),
            ("Derived", self._derived_group),
            ("Entire Wafer" if self.blank_wafer else "Entire Die", self._entire_die),
        ]
        for column, (label, handler) in enumerate(primary_actions):
            button = QPushButton(label)
            button.setIcon(care_area_group_icon(label))
            button.setIconSize(QSize(18, 18))
            if label == "Derived":
                menu = QMenu(button)
                self.grow_action = menu.addAction("Grow / Shrink", handler)
                self.intersect_action = menu.addAction("Intersect", handler)
                self.hot_spots_action = menu.addAction("Hot Spots", self._hot_spots)
                menu.aboutToShow.connect(self._update_derived_actions)
                button.setMenu(menu)
            else:
                button.clicked.connect(handler)
            self.group_buttons[label] = button
            start, span = [(0, 1), (1, 1), (2, 2), (4, 2), (6, 1)][column]
            self.group_command_grid.addWidget(button, 0, start, 1, span)

        edit_actions = [
            ("Edit", self._edit_group),
            ("Delete", self._delete_group),
            ("Cut", self._cut_group),
            ("Copy", self._copy_group),
            ("Paste", self._paste_group),
            ("Register", self._register_group),
            ("Import", self._import_group),
        ]
        for column, (label, handler) in enumerate(edit_actions):
            icon_only = label in {"Cut", "Copy", "Paste"}
            button = QPushButton("" if icon_only else label)
            if label != "Register":
                button.setIcon(care_area_command_icon(label))
                button.setIconSize(QSize(18, 18))
            button.setAccessibleName(label)
            button.setToolTip(label)
            if label == "Paste":
                button.setEnabled(False)
            button.clicked.connect(handler)
            self.group_buttons[label] = button
            self.group_command_grid.addWidget(button, 1, column)
        self.promote_button = QPushButton("")
        self.promote_button.setAccessibleName("Promote")
        self.promote_button.setToolTip("Promote selected Care Area Group")
        self.promote_button.setIcon(care_area_command_icon("Promote"))
        self.promote_button.setIconSize(QSize(18, 18))
        self.promote_button.setFixedWidth(28)
        self.promote_button.clicked.connect(lambda: self._move_group(-1))
        self.group_command_grid.addWidget(self.promote_button, 0, 7)
        self.demote_button = QPushButton("")
        self.demote_button.setAccessibleName("Demote")
        self.demote_button.setToolTip("Demote selected Care Area Group")
        self.demote_button.setIcon(care_area_command_icon("Demote"))
        self.demote_button.setIconSize(QSize(18, 18))
        self.demote_button.setFixedWidth(28)
        self.demote_button.clicked.connect(lambda: self._move_group(1))
        self.group_command_grid.addWidget(self.demote_button, 1, 7)
        layout.addLayout(self.group_command_grid)
        self.groups = QTableWidget(0, 7)
        self.groups.setItemDelegateForColumn(2, _CareStatusDelegate(self.groups))
        self.groups.setHorizontalHeaderLabels(
            ["Name", "Threshold", "Status", "Enabled", "CAG Code", "Show", "Count"]
        )
        self.groups.verticalHeader().hide()
        self.groups.verticalHeader().setDefaultSectionSize(28)
        header = self.groups.horizontalHeader()
        header.setMinimumSectionSize(34)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in enumerate((90, 52, 54, 66, 40, 44), start=1):
            self.groups.setColumnWidth(col, width)
            self.groups.horizontalHeaderItem(col).setToolTip(self.groups.horizontalHeaderItem(col).text())
        self.groups.horizontalHeaderItem(4).setToolTip(
            "CAG Code (1–32000). Use the same code for all groups of one device. 0 is unassigned."
        )
        self.groups.setEditTriggers(QAbstractItemView.SelectedClicked | QAbstractItemView.DoubleClicked
                                    | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self.groups.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.groups.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.groups.setContextMenuPolicy(Qt.CustomContextMenu)
        self.groups.customContextMenuRequested.connect(self._show_group_menu)
        self.groups.itemSelectionChanged.connect(self._group_selected)
        self.groups.itemChanged.connect(self._group_item_changed)
        self.groups.cellClicked.connect(self._group_cell_clicked)
        self.group_tabs = QTabWidget()
        self.group_tabs.setTabPosition(QTabWidget.South)
        self.group_tabs.setStyleSheet("QTabWidget::tab-bar { alignment: center; }")
        self.group_tabs.addTab(self.groups, "Care Areas")
        self.advanced_groups = QTableWidget(0, 3)
        self.advanced_groups.setHorizontalHeaderLabels(["Name", "Threshold", "PDA Care Area"])
        self.advanced_groups.verticalHeader().hide()
        self.advanced_groups.verticalHeader().setDefaultSectionSize(28)
        self.advanced_groups.setEditTriggers(self.groups.editTriggers())
        self.advanced_groups.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.advanced_groups.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.advanced_groups.currentCellChanged.connect(self._advanced_selection_changed)
        self.group_tabs.currentChanged.connect(self._sync_group_tab)
        self.advanced_groups.itemChanged.connect(self._advanced_group_changed)
        self.group_tabs.addTab(self.advanced_groups, "Advanced")
        layout.addWidget(self.group_tabs, 1)
        return pane

    def _save_area_edit_snapshot(self):
        # Undo entries are themselves snapshots. Retain both stacks on local Cancel.
        self.area_edit_snapshot = (
            deepcopy(self.state["groups"]), self.active_group,
            self.canvas.history.copy(), self.canvas.redo_stack.copy(),
            self.stage_step.currentIndex(),
        )

    def _begin_area_edit(self):
        if self.area_edit_snapshot is None:
            self._save_area_edit_snapshot()
        self.canvas.redo_stack.clear()
        self.fill_configuration = None
        self.area_started = True
        self.canvas.drawing_enabled = True
        self.measure_button.setChecked(False)
        self.start_dca.setChecked(False)
        if self.stage_step.currentIndex() == 0:
            self.stage_step.setCurrentIndex(self.stage_step.findData(2))
        if self.isVisible():
            self._connect_area_stage()
        self._update_edit_controls()

    def _warn_area(self, text):
        self.warning_text.setText(text)
        self.area_warning.show()
        self.warning_timer.start(6000)

    def _valid_corner(self, position):
        if self.blank_wafer:
            return True
        if any(min(fraction, 1 - fraction) * size < 1.0 - 1e-9
               for fraction, size in zip(position, self.state["die_size_um"])):
            self._warn_area("Care areas cannot be defined within 1.000 microns of the edge. "
                            "The mark was not set.")
            return False
        return True

    def _start_area(self):
        if self.active_group < 0:
            return
        if not self.area_started:
            self._begin_area_edit()
        self.measure_button.setChecked(False)
        point = self.canvas.stage_position or (0.5, 0.5)
        if not self._valid_corner(point):
            return
        corner = self.canvas.first_corner
        if corner is None:
            self.canvas.history.append(_CornerMark(point))
            self.canvas.redo_stack.clear()
            self.area_warning.hide()
            self.info.setText("First corner marked. Move the stage to the lower-right corner.")
            self._update_edit_controls()
            self.canvas.update()
            return
        width, height = point[0] - corner[0], point[1] - corner[1]
        if width <= 0 or height <= 0:
            self._warn_area("Select a lower-right corner below and to the right of the first mark.")
            return
        self._area_added([*corner, width, height], corner)

    def _end_area_edit(self):
        self._disconnect_area_stage()
        self.area_warning.hide()
        self.stage_step.setCurrentIndex(self.area_edit_snapshot[-1])
        self.fill_configuration = None
        self.area_edit_snapshot = None
        self.area_started = False
        self.dca_start = None
        self.start_dca.setChecked(False)
        self.redrawing_group = False
        self.canvas.drawing_enabled = False
        self.canvas.start = self.canvas.current = None
        self.canvas.update()

    def _finish_area(self):
        if not self.area_started or self.canvas.first_corner is not None:
            return
        # Outside the wizard, Undo/Redo should operate on complete rectangles only.
        for stack in (self.canvas.history, self.canvas.redo_stack):
            stack[:] = [entry.groups if isinstance(entry, _FillEdit) else entry
                        for entry in stack if not isinstance(entry, _CornerMark)]
        self._end_area_edit()
        self.info.setText("Care Area group stored. Click its name to rename it or Finish to return to Tests.")
        self._update_edit_controls()

    def _cancel_area_edit(self):
        if self.area_edit_snapshot is not None:
            (self.state["groups"], self.active_group,
             self.canvas.history, self.canvas.redo_stack, _) = self.area_edit_snapshot
            self._end_area_edit()
        self.info.setText("Care Area edit canceled; the previous definition was restored.")
        self._refresh()

    def _toggle_dca(self, checked):
        if not self.area_started or self.active_group < 0:
            self.dca_start = None
            return
        areas = self.state["groups"][self.active_group]["areas"]
        self.dca_start = len(areas) if checked else None
        self._update_edit_controls()

    def _update_edit_controls(self):
        if not hasattr(self, "start_area_button"):
            return
        has_group = 0 <= self.active_group < len(self.state["groups"])
        area_count = len(self.state["groups"][self.active_group].get("areas", [])) if has_group else 0
        excluding = self.dca_start is not None
        pending = self.canvas.first_corner is not None
        drag_action = "draw area" if self.canvas.drawing_enabled else "zoom"
        gesture = ("Click or Shift+click · move stage" if pending else
                   f"Drag · {drag_action}    Shift+click · move stage")
        self.navigation_info.setText(
            f"{gesture}    Wheel · zoom    Middle drag · pan    Ctrl+click · snap"
        )
        self.edit_care_area_panel.setVisible(has_group and self.area_started and self.grow_shrink_editor is None)
        self.start_area_button.setText("Finish Care Area" if pending else "Start Care Area")
        if pending:
            instruction = "Move the stage to the lower-right corner and click Finish Care Area."
        elif excluding:
            instruction = ("Mark a rectangle inside a Care Area. Click Fill to copy the exclusion "
                           "to each Care Area in this group.")
        elif self.last_fill:
            instruction = ("Click No Fill to keep only the upper-left and lower-right rectangles, "
                           "Fill Settings to revise the fill, or Done to finish."
                           if not self.last_fill.endpoints_only else
                           "Only the two end rectangles remain. Click Done to finish.")
        elif area_count and not self.redrawing_group:
            instruction = ("Move below and to the right of the last corner and click Fill to repeat the area, "
                           "or click Start Care Area to mark a new rectangle.")
        else:
            instruction = "Move the stage to the upper-left corner and click Start Care Area."
            if self.redrawing_group:
                instruction += " Drag inside a rectangle to redraw it."
        self.edit_instruction.setText(instruction)
        self.finish_area_button.setEnabled(self.area_started and area_count > 0 and not pending)
        self.cancel_area_button.setEnabled(
            self.area_started or self.area_edit_snapshot is not None
        )
        baseline = len(self.area_edit_snapshot[2]) if self.area_edit_snapshot else 0
        for button in (self.undo_area_button, self.undo_button):
            button.setEnabled(len(self.canvas.history) > baseline)
        for button in (self.redo_area_button, self.redo_button):
            button.setEnabled(bool(self.canvas.redo_stack))
        self.fill_button.setEnabled(has_group and area_count > 0 and not pending
                                    and (not excluding or area_count > self.dca_start))
        self.fill_settings_button.setEnabled(has_group and area_count > 0 and not pending and not excluding)
        last = self.last_fill
        self.no_fill_button.setEnabled(bool(last and not excluding and not last.endpoints_only
                                           and area_count - last.start >= 2))
        self.start_dca.setEnabled(has_group and self.area_started and area_count > 0 and not pending
                                  and self.state["groups"][self.active_group].get("kind") != "DCA")
        if hasattr(self, "finish_button"):
            self.finish_button.setEnabled(not self.area_started and self.grow_shrink_editor is None
                                          and self.panes.isEnabled())
            self.overwrite_finish_button.setEnabled(self.finish_button.isEnabled() and self.can_overwrite)
        if hasattr(self, "groups"):
            self._update_group_commands()

    def _update_group_commands(self):
        if self.grow_shrink_editor is not None:
            return
        groups = self.state["groups"]
        indexes = self._selected_group_indexes()
        selected = [groups[i] for i in indexes]
        single = len(selected) == 1
        group = selected[0] if single else {}
        kind = group.get("kind")
        gds = is_gds_group(group)
        imported = imported_group(group)
        manual = kind != "NP Image Care Area" and not group.get("derived_operation")
        registered, verified = care_area_checks(group)
        editable = single and manual
        copyable = bool(selected) and all(g.get("derived_operation") != "intersection" for g in selected)
        unlocked = not self.area_started
        conditions = {
            "Edit": editable, "Delete": bool(selected), "Copy": copyable, "Cut": copyable,
            "Paste": bool(self.group_clipboard),
            "Register": editable and imported and not registered,
            "Derived": len(selected) in (1, 2) or bool(self._marked_defects()),
        }
        for name, button in self.group_buttons.items():
            button.setEnabled(unlocked and conditions.get(name, True))
        self.promote_button.setEnabled(unlocked and single and self.active_group > 0)
        self.demote_button.setEnabled(unlocked and single and self.active_group < len(groups) - 1)
        self.more_button.setEnabled(unlocked)
        self.group_tabs.setEnabled(unlocked)
        manual_area = editable and kind != "ACA" and not is_page_break_group(group)
        self.start_area_button.setEnabled(manual_area)
        if not manual_area:
            self.fill_button.setEnabled(False)
            self.no_fill_button.setEnabled(False)
            self.fill_settings_button.setEnabled(False)
        actions = {
            "Re-Register": editable and gds and registered,
            "Verify Group": editable and imported and registered,
            "Mark Group as Verified": editable and imported and not verified,
            "Apply Offset": bool(selected) and all(g.get("kind") != "NP Image Care Area"
                                                   and g.get("derived_operation") != "intersection" for g in selected),
            "Edit Page Breaks": single and (kind == "ACA" or is_page_break_group(group)),
            "Sort PageBreak Group": bool(selected) and all(is_page_break_group(g) for g in selected),
        }
        for name, available in actions.items():
            self.more_actions[name].setEnabled(bool(unlocked and available))

    def _toggle_measurement(self, enabled):
        self.canvas.measurement_enabled = bool(enabled)
        self.canvas.start = self.canvas.current = None
        self.canvas.clear_tape()
        self.canvas.sync_scrollbars()
        self._update_information_bar()
        self.stage_controls.setVisible(not enabled)
        self.canvas.setCursor(Qt.CrossCursor if enabled else Qt.ArrowCursor)
        if enabled:
            self.canvas.drawing_enabled = False
            self.canvas.setFocus()
        else:
            self.canvas.drawing_enabled = self.area_started
            self.info.setText(self.edit_instruction.text() if self.area_started else f"{self.view_name} ready.")
        self.canvas.update()

    def _measurement_completed(self, reading):
        self.tape_legend.set_reading(reading)
        if reading is None:
            self.info.setText("Left-click to anchor the first point.")
        elif not reading.distance:
            self.info.setText("Click the second point to finish measuring.")
        else:
            self.info.setText(f"Distance {reading.distance:.2f} µm")

    def _set_image_visibility(self, visible):
        self.canvas.show_image = bool(visible)
        self.canvas.update()

    def _toggle_macro_image(self, visible):
        if visible:
            self.show_image_action.setChecked(True)
        self.canvas.macro_image_visible = bool(visible and self.canvas.image_acquired)
        self.canvas.sync_scrollbars()
        self.canvas.update()
        self.info.setText(
            "WaferMap image displayed in MacroView."
            if visible
            else "WaferMap image hidden; live Die View remains active."
        )

    def _open_image_display(self):
        host = self.window()
        if hasattr(host, "open_image_display"):
            host.open_image_display()
            return
        from ..image_display import ImageDisplayWindow
        if not hasattr(self, "_image_window"):
            self._image_window = ImageDisplayWindow(self)
        self._image_window.show()
        self._image_window.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        if self.area_started:
            self._connect_area_stage()

    def hideEvent(self, event):
        self._disconnect_area_stage()
        super().hideEvent(event)

    def _connect_area_stage(self):
        stage_link.subscribe(self._stage_listener)
        self.joystick_timer.activate()

    def _disconnect_area_stage(self):
        stage_link.unsubscribe(self._stage_listener)
        self.joystick_timer.stop()

    def _follow_stage(self, x, y):
        left, top = wafer_origin_um(self.state, self.wafer_map)
        width, height = self.state["die_size_um"]
        self.canvas.set_stage_position((x - left) / width, (y - top) / height, notify=False)

    def _stage_moved(self, position):
        if self.area_started:
            left, top = wafer_origin_um(self.state, self.wafer_map)
            width, height = self.state["die_size_um"]
            stage_link.publish(left + position[0] * width, top + position[1] * height,
                               origin=self._stage_listener)
        if self.blank_wafer:
            position = (position[0] - 0.5, 0.5 - position[1])
        x_um = position[0] * self.state["die_size_um"][0]
        y_um = position[1] * self.state["die_size_um"][1]
        self.info.setText(f"Stage position: X {x_um:.2f} um, Y {y_um:.2f} um")

    def _position_inspected(self, position):
        self.info.setText(self.canvas._position_text(position).replace("\n", " | "))

    def _step_stage(self, dx, dy):
        if self.canvas.measurement_enabled or not self.panes.isEnabled():
            return
        step = self.stage_step.currentData()
        width, height = self.state["die_size_um"]
        x, y = self.canvas.stage_position or (0.5, 0.5)
        self.canvas.set_stage_position(x + dx * (step / width if step else .01),
                                       y + dy * (step / height if step else .01))

    def _center_stage(self):
        self.canvas.set_stage_position(0.5, 0.5)

    def _select_zoom(self, text):
        if text.endswith("%") and text[:-1].isdigit():
            self.set_zoom_percent(int(text[:-1]))

    def set_zoom_percent(self, percent):
        low, high = self.ZOOM_PERCENTAGES[0], self.ZOOM_PERCENTAGES[-1]
        percent = min(high, max(low, percent))
        self.canvas.set_zoom(percent)
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(round(100 * math.log2(self.canvas.zoom)) if percent < high
                                  else self.zoom_slider.maximum())
        self.zoom_slider.blockSignals(False)
        self.zoom_value.blockSignals(True)
        self.zoom_value.setCurrentIndex(self.zoom_value.findText(f"{percent}%"))
        self.zoom_value.setEditText(f"x{percent / 100:g}")
        self.zoom_value.setToolTip(f"{percent}% — Mouse wheel zooms at the pointer")
        self.zoom_value.blockSignals(False)
        self.zoom_out_button.setEnabled(percent > low)
        self.zoom_in_button.setEnabled(percent < high)

    def _fit_die_view(self):
        self.canvas.view_center = (0.5, 0.5)
        self.set_zoom_percent(100)
        self.info.setText(f"{self.view_name} fitted to the current pane.")

    def _set_care_area_visibility(self, visible):
        self.canvas.show_care_areas = bool(visible)
        self.canvas.update()

    def _set_defect_visibility(self, visible):
        self.state["show_defects"] = bool(visible)
        self.canvas.show_defects = bool(visible)
        self.canvas.update()

    def _set_ruler_visibility(self, visible):
        self.canvas.show_rulers = bool(visible)
        margin = self.canvas.fontMetrics().height() + 8 if visible else 0
        self.canvas.setContentsMargins(margin, margin, 0, 0)
        self.canvas.sync_scrollbars()

    def _set_tooltip_visibility(self, visible):
        self.canvas.show_position_tooltips = bool(visible)
        if not visible:
            QToolTip.hideText()

    def _set_layer_opacity(self, value, layer="care_area"):
        self.state[f"{layer}_opacity"] = int(value)
        if layer == "care_area":
            self.state["image_opacity"] = int(value)
        self.opacity_sliders[layer].setValue(int(value))
        self.canvas.update()

    def _display_defects(self):
        returned = self.state["setup_review_defects"]
        if returned or self.state.get("setup_review_filtered"):
            return returned
        return list(self.defect_positions.values())

    def _open_setup_review(self):
        if not self.review_rows or not self.wafer_aligned:
            return
        from ..results_review.dialogs import ReviewWorkspace

        previous = self.state["setup_review_defects"]
        marks = {d["id"] for d in previous if d.get("marked")}
        rows = [dict(d, marked=d["id"] in marks) for d in self.review_rows]
        dialog = ReviewWorkspace(
            dict(self.defect_data, defects=rows, defect_count=len(rows)),
            current_recipe={"wafer_map": self.wafer_map}, setup_review=True, parent=self,
        )
        dialog.selected_ids = {d["id"] for d in previous if d.get("selected")}
        if self.state.get("setup_review_filtered"):
            dialog.filters["include_ids"] = [d["id"] for d in previous] or [-1]
            dialog._refresh_defects()
        dialog._publish_selection()
        try:
            if dialog.exec() != QDialog.Accepted:
                return
            selected = dialog.selected_ids
            visible = dialog.visible_defects
            filtered = len(visible) != len(rows)
            returned = [
                {**self.defect_positions[d["id"]], "marked": bool(d.get("marked")),
                 "selected": d["id"] in selected}
                for d in visible if d["id"] in self.defect_positions
                and (d.get("marked") or d["id"] in selected or filtered)
            ]
        finally:
            dialog.deleteLater()
        self.state["setup_review_filtered"] = filtered
        self.state["setup_review_defects"] = returned
        self.canvas.defects = self._display_defects()
        self.canvas.update()
        self._update_derived_actions()
        self._update_group_commands()
        count = sum(d["marked"] for d in returned)
        self.info.setText(f"{count} marked DOI(s). Use Derived > Hot Spots to create Care Areas."
                          if count else "Mark defects in Review to enable Derived > Hot Spots.")
        self.changed = True

    def _marked_defects(self):
        if not self.wafer_aligned or not self.review_rows:
            return []
        return [d for d in self.state["setup_review_defects"] if d.get("marked")]

    def _update_derived_actions(self):
        count = len(self._selected_group_indexes())
        self.grow_action.setEnabled(count == 1)
        self.intersect_action.setEnabled(count == 2)
        self.hot_spots_action.setEnabled(bool(self._marked_defects()))

    def _hot_spots(self):
        defects = self._marked_defects()
        if not defects:
            return
        die_width, die_height = self.state["die_size_um"]
        dialog = HotSpotInstructionsDialog((die_width, die_height), self)
        if dialog.exec() != QDialog.Accepted:
            return
        width = dialog.width_um.value() / die_width
        height = dialog.height_um.value() / die_height
        areas = []
        for defect in defects:
            x = min(1 - width, max(0, defect["x"] - width / 2))
            y = min(1 - height, max(0, defect["y"] - height / 2))
            areas.append([x, y, width, height, defect["id"]])
        groups = self.state["groups"]
        existing = {group["name"] for group in groups}
        name = "Hot Spot"
        suffix = 1
        while name in existing:
            name = f"Hot Spot{suffix}"
            suffix += 1
        self._finish_area()
        self.canvas.history.append(deepcopy(groups))
        self.canvas.redo_stack.clear()
        self.active_group = len(groups)
        groups.append({
            "name": name, "kind": "Derived", "source": "Setup-Review marked defects",
            "threshold": self.state["thresholds"][0]["name"], "cag_code": len(groups) + 1,
            "enabled": True, "show": True, "registered": True, "verified": True,
            "status": "OK", "areas": areas,
        })
        self._changed(f"Created {len(areas)} Hot Spot Care Area(s) from marked DOI(s).")

    def _edit_group(self):
        row = self.groups.currentRow()
        if row < 0:
            QMessageBox.information(
                self,
                "Edit Care Area Group",
                "Select a Care Area Group to edit.",
            )
            return
        group = self.state["groups"][row]
        if group.get("kind") == "ACA" or is_page_break_group(group):
            self.active_group = row
            self._edit_page_breaks()
            return
        self.active_group = row
        self.redrawing_group = True
        self._begin_area_edit()
        self.info.setText(f"Editing {group['name']}.")

    def _sensitivity_pane(self):
        pane = QFrame()
        pane.setObjectName("pane")
        layout = QVBoxLayout(pane)
        self.sensitivity_content = QWidget()
        sensitivity_layout = QVBoxLayout(self.sensitivity_content)
        sensitivity_layout.setContentsMargins(0, 0, 0, 0)
        sensitivity_layout.addWidget(QLabel("Sensitivity"))
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("Threshold"))
        self.threshold_buttons = {}
        for label, handler in [
            ("New", self._add_threshold),
            ("Edit", self._edit_threshold),
            ("Delete", self._delete_threshold),
        ]:
            if label == "Delete":
                buttons.addStretch()
            button = QPushButton(label)
            button.setAccessibleName(f"{label} Threshold")
            button.setIcon(care_area_command_icon(button.accessibleName()))
            button.setIconSize(QSize(20, 20))
            self.threshold_buttons[label] = button
            button.clicked.connect(handler)
            buttons.addWidget(button)
        self.threshold_buttons["Edit"].setToolTip("Edit Thresholds — Sensitivity Parameters")
        sensitivity_layout.addLayout(buttons)
        self.thresholds = QTableWidget(0, 1)
        self.thresholds.setHorizontalHeaderLabels(["Name"])
        self.thresholds.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.thresholds.setColumnWidth(0, 160)
        self.thresholds.verticalHeader().hide()
        self.thresholds.verticalHeader().setDefaultSectionSize(28)
        self.thresholds.setItemDelegate(_ThresholdNameDelegate(self.thresholds))
        self.thresholds.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.thresholds.setSelectionMode(QAbstractItemView.SingleSelection)
        self.thresholds.setEditTriggers(self.groups.editTriggers())
        self.thresholds.itemChanged.connect(self._threshold_name_changed)
        self.thresholds.itemSelectionChanged.connect(self._update_threshold_buttons)
        sensitivity_layout.addWidget(self.thresholds, 1)
        layout.addWidget(self.sensitivity_content, 1)
        self.workflow_help = QLabel()
        self.workflow_help.setWordWrap(True)
        self.workflow_help.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.workflow_help.setVisible(False)
        layout.addWidget(self.workflow_help, 1)
        return pane

    def _append_group(self, kind):
        threshold = self.state["thresholds"][0]["name"]
        valid = kind not in {"Derived", "Imported"}
        self.state["groups"].append(
            {
                "name": f"{kind} {len(self.state['groups']) + 1}",
                "kind": kind,
                "threshold": "Do Not Inspect" if kind == "DCA" else threshold,
                "status": "OK" if valid else "Needs registration and verification",
                "enabled": True,
                "cag_code": len(self.state["groups"]) + 1,
                "show": True,
                "areas": [],
                "registered": valid,
                "verified": valid,
            }
        )
        self.active_group = len(self.state["groups"]) - 1

    def _new_group(self, kind):
        self._save_area_edit_snapshot()
        self._append_group(kind)
        self._begin_area_edit()
        if not self.blank_wafer:
            self.canvas.set_stage_position(.23, .35)
        self._changed(f"{kind} group created. Position the crosshair and click Start Care Area.")

    def _new_auto_group(self):
        existing_names = {group.get("name") for group in self.state["groups"]}
        name = "ACA"
        suffix = 2
        while name in existing_names:
            name = f"ACA {suffix}"
            suffix += 1
        dialog = AutoCareAreaDialog(name=name, parent=self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        group_name = dialog.name.text().strip() or name
        if group_name in existing_names:
            QMessageBox.warning(self, "Auto Care Area", "Each group must have a unique name.")
            return
        generated = bool(dialog.result_generated)
        group = {
            "name": group_name,
            "kind": "ACA",
            "threshold": self.state["thresholds"][0]["name"],
            "status": (
                "OK"
                if generated
                else (
                    "Training Area Defined - Page Break generation required"
                    if dialog.training_defined
                    else "Search Area Defined - Training required"
                )
            ),
            "enabled": True,
            "cag_code": len(self.state["groups"]) + 1,
            "show": True,
            "areas": [dialog.search_area()],
            "registered": True,
            "verified": generated,
            "aca": {
            "search_area": dialog.search_area(),
            "training_area": dialog.training_area() if dialog.training_defined else [],
            "use_test_optics": dialog.use_test_optics.isChecked(),
            "skip_fourier_filter": dialog.skip_fourier.isChecked(),
            "cib_parameters": deepcopy(dialog.cib_parameters),
            "page_breaks_generated": generated,
            },
        }
        self.state["groups"].append(group)
        self.state["groups"].extend(deepcopy(dialog.result_generated_groups))
        self.active_group = self.state["groups"].index(group)
        self.canvas.drawing_enabled = False
        if generated:
            self._changed("Auto Care Area and horizontal/vertical Page Break groups generated.")
        else:
            self._changed("ACA Search Area stored. Select Edit to continue training.")

    def _derived_group(self):
        indexes = self._selected_group_indexes()
        if len(indexes) == 2:
            parents = [self.state["groups"][index] for index in indexes]
            if any(group.get("derived_operation") == "intersection" for group in parents):
                QMessageBox.warning(
                    self,
                    "Intersect Care Area",
                    "Select two ordinary or Page Break Care Area Groups.",
                )
                return
            self._append_group("Derived")
            group = self.state["groups"][self.active_group]
            group.update({
                "name": f"{parents[0]['name']}_{parents[1]['name']}_Intersect",
                "derived_operation": "intersection",
                "parents": [parents[0]["name"], parents[1]["name"]],
                "registered": True,
                "verified": True,
                "status": "OK",
            })
            self._changed("Intersection Care Area Group created from the two selected groups.")
            return
        if len(indexes) != 1:
            QMessageBox.information(
                self,
                "Derived Care Area",
                "Select one group for Grow/Shrink or two groups for Intersection.",
            )
            return
        parent_group = self.state["groups"][indexes[0]]
        if not parent_group.get("areas"):
            QMessageBox.warning(
                self,
                "Grow/Shrink Care Area",
                "Define at least one Care Area in the selected parent group first.",
            )
            return
        self._open_grow_shrink_editor(parent_group)

    def _open_grow_shrink_editor(self, parent_group):
        self.measure_button.setChecked(False)
        self._close_grow_shrink_editor()
        self.grow_shrink_parent_name = str(parent_group.get("name", "Care Area"))
        self.grow_shrink_editor = GrowShrinkCareAreaDialog(
            self.grow_shrink_parent_name,
            die_size_um=self.state.get("die_size_um", [5100.0, 16600.0]),
            embedded=True,
            stage_position_provider=lambda: self.canvas.stage_position or (0.5, 0.5),
            on_measure=self._grow_shrink_measure_started,
            on_preview=self._grow_shrink_preview,
            on_measurement_completed=self._grow_shrink_measurement_completed,
            on_done=self._commit_grow_shrink,
            on_cancel=self._close_grow_shrink_editor,
            parent=self,
        )
        self.edit_care_area_panel.setVisible(False)
        self.die_view_layout.addWidget(self.grow_shrink_editor)
        self.grow_shrink_editor.show()
        self.sensitivity_content.setVisible(False)
        self.workflow_help.setText(
            "Grow & Shrink\n\n"
            "Grow - Enter a positive value to grow an edge.\n\n"
            "Shrink - Enter a negative value to shrink an edge.\n\n"
            "Measure - Press the Measure button for an edge, mark the first site, "
            "move the stage, and mark the second site."
        )
        self.workflow_help.setVisible(True)
        locked_widgets = [
            self.measure_button,
            self.undo_button,
            self.redo_button,
            *self.group_buttons.values(),
            self.promote_button,
            self.demote_button,
            self.more_button,
            self.group_tabs,
            self.overwrite_finish_button,
            self.finish_button,
            self.cancel_button,
        ]
        self.grow_shrink_disabled_states = {
            widget: widget.isEnabled() for widget in locked_widgets
        }
        for widget in locked_widgets:
            widget.setEnabled(False)
        self.canvas.drawing_enabled = False
        self._grow_shrink_preview(self.grow_shrink_editor.margins())
        self.info.setText(
            f"Editing Grow/Shrink Group from parent {self.grow_shrink_parent_name}."
        )

    def _grow_shrink_parent(self):
        return next(
            (
                group
                for group in self.state["groups"]
                if group.get("name") == self.grow_shrink_parent_name
            ),
            None,
        )

    def _grow_shrink_preview(self, margins):
        parent_group = self._grow_shrink_parent()
        self.canvas.derived_preview = (
            grow_shrink_areas(parent_group.get("areas", []), margins)
            if parent_group
            else []
        )
        self.canvas.update()

    def _grow_shrink_measure_started(self, side):
        parent_group = self._grow_shrink_parent()
        areas = parent_group.get("areas", []) if parent_group else []
        if not areas:
            return
        x, y, width, height = [float(value) for value in areas[0][:4]]
        positions = {
            "Left": (x, y + height / 2),
            "Top": (x + width / 2, y),
            "Right": (x + width, y + height / 2),
            "Bottom": (x + width / 2, y + height),
        }
        self.canvas.set_stage_position(*positions[side])
        self.canvas.last_measurement = None
        self.info.setText(
            f"{side} edge measurement: mark the first site, move the stage, then mark the second site."
        )

    def _grow_shrink_measurement_completed(self, side, first, second, value):
        self.canvas.last_measurement = (first, second)
        self.canvas.update()
        self.info.setText(
            f"{side} edge adjustment measured: {value:.2f} um."
        )

    def _commit_grow_shrink(self, name, margins):
        parent_group = self._grow_shrink_parent()
        if parent_group is None:
            QMessageBox.warning(
                self,
                "Grow/Shrink Care Area",
                "The selected parent Care Area Group is no longer available.",
            )
            self._close_grow_shrink_editor()
            return
        if any(group.get("name") == str(name).strip() for group in self.state["groups"]):
            QMessageBox.warning(
                self,
                "Grow/Shrink Care Area",
                "Each Care Area Group must have a unique name.",
            )
            return
        derived_areas = grow_shrink_areas(parent_group.get("areas", []), margins)
        if not derived_areas:
            QMessageBox.warning(
                self,
                "Grow/Shrink Care Area",
                "The edge adjustments remove every Care Area. Reduce the shrink values.",
            )
            return
        self._append_group("Derived")
        group = self.state["groups"][self.active_group]
        group.update({
            "name": str(name).strip(),
            "derived_operation": "grow_shrink",
            "parents": [parent_group["name"]],
            "margins": [float(value) for value in margins],
            "registered": True,
            "verified": True,
            "status": "OK",
        })
        self._close_grow_shrink_editor()
        self._changed("Grow/Shrink Care Area Group created from the selected parent.")

    def _close_grow_shrink_editor(self):
        editor = self.grow_shrink_editor
        self.grow_shrink_editor = None
        self.grow_shrink_parent_name = ""
        if editor is not None:
            editor.hide()
            editor.setParent(None)
            editor.deleteLater()
        if hasattr(self, "canvas"):
            self.canvas.derived_preview = []
            self.canvas.last_measurement = None
            self.canvas.update()
        if hasattr(self, "sensitivity_content"):
            self.sensitivity_content.setVisible(True)
        if hasattr(self, "workflow_help"):
            self.workflow_help.setVisible(False)
        for widget, enabled in self.grow_shrink_disabled_states.items():
            widget.setEnabled(enabled)
        self.grow_shrink_disabled_states = {}

    def _entire_die(self):
        self._append_group("CA")
        group = self.state["groups"][self.active_group]
        if self.blank_wafer:
            group["name"] = "Entire Wafer"
            group["areas"] = [[0.0, 0.0, 1.0, 1.0]]
            self._changed("Entire wafer assigned to the current Care Area group.")
            return
        group["name"] = "Entire Die"
        group["entire_die"] = True
        group["areas"] = [[0.0, 0.0, 1.0, 1.0]]
        self._changed("Entire die assigned to the current Care Area group.")

    def _area_added(self, rect, origin=None):
        if self.blank_wafer and wafer_care_area(rect) <= 0:
            self.info.setText("Draw a rectangle that intersects the wafer.")
            return
        if self.active_group < 0:
            self._new_group("CA")
        if origin is not None and (not self._valid_corner(rect[:2]) or
                                   not self._valid_corner((rect[0] + rect[2], rect[1] + rect[3]))):
            return
        if area_too_small(rect, self.state["die_size_um"], minimum_area_size(self.state)):
            self._warn_area("Care Area width and height must each be at least twice the configured Care Area Border.")
            return
        areas = self.state["groups"][self.active_group]["areas"]
        if self.dca_start is not None:
            if not any("DCA" not in a[4:] and contains_area(a, rect) for a in areas):
                self._warn_area("Define the Don't Care Area completely inside a Care Area.")
                return
            rect = list(rect) + ["DCA"]
        self.area_warning.hide()
        if origin is not None:
            self.canvas.history.append(deepcopy(self.state["groups"]))
            self.canvas.redo_stack.clear()
        if self.redrawing_group and origin is not None and self.dca_start is None:
            for index, area in enumerate(areas):
                x, y, w, h = area[:4]
                if x <= origin[0] <= x + w and y <= origin[1] <= y + h:
                    areas[index] = rect if len(rect) > 4 else rect + area[4:]
                    self._changed("Care Area rectangle updated.")
                    return
        areas.append(rect)
        self._changed("Care Area corners stored.")

    def _advanced_group_changed(self, item):
        if not self._loading and item.column() == 0 and 0 <= item.row() < self.groups.rowCount():
            # Reuse the Care Areas name validation and update derived group references.
            self.groups.item(item.row(), 0).setText(item.text())

    def _area_selected(self, group_index):
        if self.group_tabs.isEnabled() and 0 <= group_index < self.groups.rowCount():
            self.groups.selectRow(group_index)

    @property
    def last_fill(self):
        history = self.canvas.history
        if self.area_started and history and isinstance(history[-1], _FillEdit):
            return history[-1]
        return None

    def _fill_settings(self):
        if not self.area_started or not self.fill_settings_button.isEnabled():
            return
        last = self.last_fill
        dialog = CopyFillDialog(self)
        config = last.config if last else self.fill_configuration
        if config:
            dialog.set_configuration(config)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        updated = dialog.configuration()
        if last:
            self._apply_fill(last.point, updated, revise=True)
        else:
            self.fill_configuration = updated
            self.info.setText("Position the crosshair at the lower-right limit and click Fill.")

    def _fill(self):
        if not self.area_started or not self.fill_button.isEnabled():
            return
        if self.dca_start is not None:
            self._fill_exclusions()
            return
        point = self.canvas.stage_position
        if point is None or not self._valid_corner(point):
            return
        last = self.last_fill
        if last and (point == last.point or any(new < old for new, old in zip(point, last.point))):
            self._warn_area("Move below and to the right of the previous Fill mark to repeat this block.")
            return
        self._apply_fill(point, self.fill_configuration)

    def _fill_exclusions(self):
        areas = self.state["groups"][self.active_group]["areas"]
        try:
            copies = exclusion_copies(areas, self.dca_start)
        except ValueError as error:
            self._warn_area(str(error))
            return
        self.area_warning.hide()
        if not copies:
            self.info.setText("All Care Areas already contain these exclusions.")
            return
        self.canvas.history.append(deepcopy(self.state["groups"]))
        self.canvas.redo_stack.clear()
        areas.extend(copies)
        self._changed(f"Added {len(copies)} Don't Care Area(s) at matching offsets.")

    def _apply_fill(self, point, config, *, revise=False):
        group = self.state["groups"][self.active_group]
        areas = group["areas"]
        last = self.last_fill
        # Earlier, independently drawn rectangles do not belong to the repeat unit.
        start = last.start if last else len(areas) - 1
        source = areas[start:start + last.block_size] if revise else areas[start:]
        try:
            image = None if self.blank_wafer else self.canvas.die_image.toImage()
            minimum = tuple(self.fill_min_gap_um / size for size in self.state["die_size_um"])
            config = automatic_fill(source, point, image, minimum_gap=minimum, settings=config)
            copies = repeat_block(source, point, config)
        except ValueError as error:
            self._warn_area(str(error))
            return
        self.area_warning.hide()
        if revise and copies == areas[start:] and config == last.config:
            return
        self.canvas.history.append(_FillEdit(deepcopy(self.state["groups"]), start, len(source), point, config))
        self.canvas.redo_stack.clear()
        self.fill_configuration = None
        group["areas"] = areas[:start] + copies
        self._changed(f"Fill: {config['rows']} rows × {config['columns']} columns. "
                      f"{len(group['areas'])} rectangles in {group['name']}.")

    def _no_fill(self):
        last = self.last_fill
        if not last or not self.no_fill_button.isEnabled():
            return
        group = self.state["groups"][self.active_group]
        areas = group["areas"]
        self.area_warning.hide()
        if len(areas) - last.start == 2:
            # A two-site fill has no intermediate rectangles to undo.
            last.endpoints_only = True
            self.info.setText("Only the upper-left and lower-right rectangles are present.")
            self._update_edit_controls()
            return
        self.canvas.history.append(deepcopy(self.state["groups"]))
        self.canvas.redo_stack.clear()
        # repeat_block emits rows from top to bottom and columns from left to
        # right, so even nested fills start and end at the two outer corners.
        group["areas"] = areas[:last.start + 1] + areas[-1:]
        self._changed("No Fill retained only the upper-left and lower-right rectangles of the last fill.")

    def _undo(self):
        if self.canvas.undo():
            self.area_warning.hide()
            self.active_group = min(self.active_group, len(self.state["groups"]) - 1)
            if self.dca_start is not None:
                areas = self.state["groups"][self.active_group]["areas"] if self.active_group >= 0 else []
                if len(areas) < self.dca_start:
                    self.start_dca.setChecked(False)
            self.changed = True
            self.info.setText("Previous Care Area edit restored.")
            self._refresh()

    def _redo(self):
        if self.canvas.redo():
            self.area_warning.hide()
            self.changed = True
            self.info.setText("Most recently undone Care Area edit restored.")
            self._refresh()

    def _mark_verified(self):
        if not self.more_actions["Mark Group as Verified"].isEnabled():
            return
        group = self.state["groups"][self.active_group]
        registered, _ = care_area_checks(group)
        group.update(verified=True, status="OK" if registered else "Needs registration")
        self._changed("Care Area Group marked as verified." +
                      ("" if registered else " Registration is still required."))

    def _show_group_menu(self, position):
        if not self.group_tabs.isEnabled():
            return
        row = self.groups.rowAt(position.y())
        if row >= 0:
            self.groups.selectRow(row)
        menu = QMenu(self)
        mark_verified = menu.addAction("Mark Group as Verified")
        menu.addSeparator()
        visibility_heading = menu.addAction("Care Area Group Visibility")
        visibility_heading.setEnabled(False)
        show_all = menu.addAction("Show All")
        hide_all = menu.addAction("Hide All")
        menu.addSeparator()
        delete_all = menu.addAction("Delete All Groups")
        has_groups = bool(self.state["groups"])
        mark_verified.setEnabled(row >= 0 and self.more_actions["Mark Group as Verified"].isEnabled())
        delete_all.setEnabled(has_groups)
        show_all.setEnabled(has_groups)
        hide_all.setEnabled(has_groups)
        point = self.groups.viewport().mapToGlobal(position)
        action = menu.exec(point) if hasattr(menu, "exec") else menu.exec_(point)
        menu.deleteLater()
        if action == mark_verified:
            self._mark_verified()
        elif action == delete_all:
            answer = QMessageBox.question(
                self,
                "Delete All Groups",
                "Delete all defined Care Area Groups?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer == QMessageBox.Yes:
                self.state["groups"] = []
                self.active_group = -1
                self.canvas.history.clear()
                self.canvas.redo_stack.clear()
                self._changed("All Care Area Groups deleted.")
        elif action in {show_all, hide_all}:
            visible = action == show_all
            if visible:
                self.show_care_areas_action.setChecked(True)
            for group in self.state["groups"]:
                group["show"] = visible
            self._changed("All Care Area Groups shown." if visible else "All Care Area Groups hidden.")

    def _delete_group(self):
        indexes = self._selected_group_indexes()
        if not indexes:
            return
        answer = QMessageBox.question(
            self,
            "Delete Care Area Group",
            "Delete the selected group(s) and all dependent derived groups?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.state["groups"] = delete_groups_with_descendants(
                self.state["groups"], indexes
            )
            self.active_group = min(min(indexes), len(self.state["groups"]) - 1)
            self._changed("Selected Care Area Groups and dependent groups deleted.")

    def _copy_group(self):
        indexes = self._selected_group_indexes()
        if not indexes:
            return
        if any(
            self.state["groups"][index].get("derived_operation") == "intersection"
            for index in indexes
        ):
            QMessageBox.information(
                self, "Copy", "Intersection Care Area Groups cannot be copied or cut."
            )
            return
        self.group_clipboard = deepcopy(
            [self.state["groups"][index] for index in indexes]
        )
        self._update_group_commands()

    def _cut_group(self):
        indexes = self._selected_group_indexes()
        if not indexes:
            return
        self.group_clipboard = None
        self._copy_group()
        if not self.group_clipboard:
            return
        self.state["groups"] = delete_groups_with_descendants(self.state["groups"], indexes)
        self.active_group = min(min(indexes), len(self.state["groups"]) - 1)
        self._changed("Care Area Group selection cut.")

    def _paste_group(self):
        if not self.group_clipboard:
            QMessageBox.information(self, "Paste", "Copy or cut a Care Area Group first.")
            return
        source = self.group_clipboard if isinstance(self.group_clipboard, list) else [self.group_clipboard]
        if any(group.get("kind") in (NP_DESIGN, NP_IMAGE) or group.get("npi_template") for group in source):
            issue = nanopoint_care_issue(self.test_mode, self.state["groups"] + source)
            if issue:
                QMessageBox.warning(self, "Paste", issue)
                return
        existing = {group.get("name") for group in self.state["groups"]}
        for source_group in source:
            group = deepcopy(source_group)
            base = f"{group['name']} Copy"
            name = base
            suffix = 2
            while name in existing:
                name = f"{base} {suffix}"
                suffix += 1
            group["name"] = name
            group["parents"] = []
            group.pop("derived_operation", None)
            group["cag_code"] = len(self.state["groups"]) + 1
            self.state["groups"].append(group)
            existing.add(name)
        self.active_group = len(self.state["groups"]) - 1
        self._changed(f"{len(source)} Care Area Group(s) pasted.")

    def _move_group(self, offset):
        target = self.active_group + offset
        if self.active_group < 0 or target < 0 or target >= len(self.state["groups"]):
            return
        groups = self.state["groups"]
        groups[self.active_group], groups[target] = groups[target], groups[self.active_group]
        for priority, group in enumerate(groups, 1):
            if "priority" in group:
                group["priority"] = priority
        self.active_group = target
        self._changed("Care Area priority updated.")

    def _register_group(self):
        if self.active_group < 0:
            return
        group = self.state["groups"][self.active_group]
        if group.get("derived_operation") == "intersection":
            QMessageBox.information(
                self, "Register Group", "Intersection groups do not require registration."
            )
            return
        if group.get("kind") == "NP Image Care Area":
            QMessageBox.information(
                self,
                "Register Group",
                "NP Image Care Area Groups are positioned by the image-template search and cannot be registered here.",
            )
            return
        registered, verified = care_area_checks(group)
        # A manual verification can precede the first registration. A new
        # registration of an already registered group requires a fresh check.
        keep_verified = verified and not registered
        if group.get("kind") == "NP Design Care Area":
            dialog = DesignCareAreaRegistrationDialog(group.get("registration"), self)
            result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if result != QDialog.Accepted:
                return
            group["registration"] = dialog.result_registration
        elif imported_group(group):
            areas = group.get("areas") or []
            registration = group.get("registration") or {}
            if areas and "site" not in registration:
                registration = {"site": areas[0][:2]}
            dialog = RegisterCareAreaGroupDialog(registration, self)
            result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if result != QDialog.Accepted:
                return
            # The simulated registration dialog marks the first rectangle's corner.
            # Re-register against the last mark so the same site never shifts twice.
            if areas:
                before = registration["site"]
                after = dialog.result_registration["site"]
                dx, dy = (new - old for old, new in zip(before, after))
                if dx or dy:
                    size = self.state["die_size_um"]
                    try:
                        moved = apply_care_area_offset([group], [0], dx * size[0], dy * size[1], size)
                    except ValueError as error:
                        QMessageBox.warning(self, "Register Care Area Group", str(error))
                        return
                    group["areas"] = moved[0]["areas"]
            group["registration"] = dialog.result_registration
        else:
            return
        group.update(registered=True, verified=keep_verified,
                     status="OK" if keep_verified else "Needs verification")
        self._changed("Care Area Group registered and verified." if keep_verified else
                      "Care Area Group registered. Verify the group before finishing.")

    def _verify_group(self):
        if self.active_group < 0:
            return
        group = self.state["groups"][self.active_group]
        if group.get("derived_operation") == "intersection":
            QMessageBox.information(
                self, "Verify Group", "Intersection groups do not require verification."
            )
            return
        if group.get("kind") == "NP Image Care Area":
            QMessageBox.information(
                self,
                "Verify Group",
                "NP Image Care Area Groups cannot be verified manually.",
            )
            return
        if not care_area_checks(group)[0]:
            QMessageBox.warning(self, "Verify Group", "Register the Care Area Group before verification.")
            return
        dialog = VerifyCareAreaDialog(group.get("areas", []), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        group.update({"verified": True, "status": "OK"})
        self._changed(f"{len(group.get('areas', []))} Care Area corners verified.")

    def _selected_group_indexes(self):
        rows = self.groups.selectionModel().selectedRows()
        count = len(self.state["groups"])
        return sorted({row.row() for row in rows if row.row() < count}) or (
            [self.active_group] if 0 <= self.active_group < count else []
        )

    def _apply_offset(self):
        indexes = self._selected_group_indexes()
        if not indexes:
            return
        if any(
            self.state["groups"][index].get("kind") == "NP Image Care Area"
            or self.state["groups"][index].get("derived_operation") == "intersection"
            for index in indexes
        ):
            QMessageBox.information(
                self,
                "Apply Offset",
                "Offsets cannot be applied to NP Image or Intersection Care Area Groups.",
            )
            return
        dialog = ApplyOffsetDialog(
            self.state["groups"],
            indexes,
            self.state.get("die_size_um", [5100.0, 16600.0]),
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        self.state["groups"] = dialog.result_groups
        self._changed(f"Offset applied to {len(indexes)} Care Area Group(s).")

    def _edit_page_breaks(self):
        if self.active_group < 0:
            return
        group = self.state["groups"][self.active_group]
        if is_page_break_group(group):
            parent = next(
                (item for item in self.state["groups"] if item.get("name") == group.get("parent")),
                {},
            )
            dialog = PageBreakEditDialog(
                self.state["groups"],
                self.active_group,
                (parent.get("aca") or {}).get("search_area", [0, 0, 1, 1]),
                self,
            )
            result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if result == QDialog.Accepted:
                self.state["groups"] = dialog.result_groups
                self.active_group = min(dialog.active_group, len(self.state["groups"]) - 1)
                self._changed("Page Break edits stored.")
            return
        if group.get("kind") != "ACA":
            QMessageBox.information(self, "Page Breaks", "Select an Auto Care Area group.")
            return
        aca = group.get("aca") or {}
        parent_name = group["name"]
        existing_children = [
            item for item in self.state["groups"] if item.get("parent") == parent_name
        ]
        dialog = AutoCareAreaDialog(
            name=group.get("name", "ACA"),
            search_area=aca.get("search_area", group.get("areas", [[0.1, 0.1, 0.8, 0.8]])[0]),
            training_area=aca.get("training_area") or None,
            use_test_optics=aca.get("use_test_optics", False),
            skip_fourier=aca.get("skip_fourier_filter", False),
            generated=bool(existing_children) and aca.get("page_breaks_generated", True),
            cib_parameters=aca.get("cib_parameters"),
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        new_name = dialog.name.text().strip() or parent_name
        if new_name != parent_name and new_name in {
            item.get("name") for item in self.state["groups"]
        }:
            QMessageBox.warning(self, "Auto Care Area", "Each group must have a unique name.")
            return
        regenerate = bool(
            dialog.result_generated
            and (dialog.generation_requested or not existing_children)
        )
        if regenerate and existing_children:
            answer = QMessageBox.question(
                self,
                "Regenerate Page Breaks",
                "Existing Page Breaks will be deleted and regenerated. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        geometry_changed = (
            list(aca.get("search_area", [])) != dialog.search_area()
            or list(aca.get("training_area", []))
            != (dialog.training_area() if dialog.training_defined else [])
        )
        if regenerate:
            self.state["groups"] = [
                item for item in self.state["groups"]
                if item.get("parent") != parent_name
            ]
        group = next(item for item in self.state["groups"] if item is group)
        group["name"] = new_name
        group["areas"] = [dialog.search_area()]
        group["aca"] = {
            "search_area": dialog.search_area(),
            "training_area": dialog.training_area() if dialog.training_defined else [],
            "use_test_optics": dialog.use_test_optics.isChecked(),
            "skip_fourier_filter": dialog.skip_fourier.isChecked(),
            "cib_parameters": deepcopy(dialog.cib_parameters),
            "page_breaks_generated": bool(dialog.result_generated),
        }
        if regenerate:
            group["status"] = "OK"
            group["verified"] = True
            self.state["groups"].extend(deepcopy(dialog.result_generated_groups))
        elif dialog.result_generated and existing_children:
            group["status"] = "OK"
            group["verified"] = True
            group["aca"]["page_breaks_generated"] = True
        elif geometry_changed and existing_children:
            group["status"] = "Page Break regeneration required"
            group["verified"] = False
            for child in existing_children:
                child["status"] = "Stale - regenerate required"
        else:
            group["status"] = (
                "Training Area Defined - Page Break generation required"
                if dialog.training_defined
                else "Search Area Defined - Training required"
            )
            group["verified"] = False
        if new_name != parent_name:
            for child in self.state["groups"]:
                if child.get("parent") == parent_name:
                    child["parent"] = new_name
                    if child.get("name", "").startswith(parent_name):
                        child["name"] = new_name + child["name"][len(parent_name):]
        self.active_group = self.state["groups"].index(group)
        self._changed(
            "Page Break groups regenerated."
            if regenerate
            else "ACA definition stored. Select Edit to continue training or regenerate Page Breaks."
        )

    def _sort_page_breaks(self):
        indexes = self._selected_group_indexes()
        if not indexes or any(not is_page_break_group(self.state["groups"][index]) for index in indexes):
            QMessageBox.information(self, "Sort Page Break Groups", "Select Page Break groups of one orientation.")
            return
        dialog = PageBreakSortingDialog(self.state["groups"], indexes, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        try:
            if dialog.combine_groups.isChecked():
                self.state["groups"] = combine_page_break_groups(
                    self.state["groups"], indexes, dialog.group_numbers()
                )
            else:
                self.state["groups"] = sort_page_break_groups(
                    self.state["groups"],
                    indexes,
                    dialog.separation.value(),
                    self.state.get("die_size_um", [5100.0, 16600.0]),
                )
        except ValueError as exc:
            QMessageBox.warning(self, "Sort Page Break Groups", str(exc))
            return
        self.active_group = min(indexes)
        self._changed("Page Break groups sorted by size.")

    def _show_cag_report(self):
        dialog = CareAreaCoverageDialog(care_area_coverage_report(self.state["groups"]), self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _import_issue(self, kind):
        if kind not in (NP_DESIGN, NP_IMAGE):
            return ""
        if kind == NP_DESIGN and (not self.wafer_aligned or not self.panes.isEnabled() or self.blank_wafer):
            return "Load and align a patterned wafer before importing NP Design Care Areas."
        return nanopoint_care_issue(self.test_mode, self.state["groups"], adding=kind)

    def _import_group(self):
        dialog = CareAreaImportDialog(self.test_mode, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        kind = dialog.import_type.currentText()
        if issue := self._import_issue(kind):
            QMessageBox.warning(self, "Import Care Area Group", issue)
            return
        path = dialog.path.text().strip()
        step = dialog.step.text().strip()
        names = dialog.selected_groups()
        existing = {g["name"] for g in self.state["groups"]}
        if existing.intersection(names) or len(set(names)) != len(names):
            QMessageBox.warning(self, "Import Care Area Group", "Each group must have a unique name.")
            return
        try:
            components = {}
            if Path(path).suffix.lower() == ".rlf":
                if kind != NP_DESIGN:
                    raise ValueError("Select NP Design Care Area to import an RLF layout.")
                components = read_rlf(path).get(step, {})
                if not names or any(name not in components for name in names):
                    raise ValueError("Select a step and mapped CAG from the current RLF file.")
            elif kind in ("Care Area Component", NP_DESIGN):
                components = component_groups(path, step)
        except (OSError, TypeError, ValueError, AttributeError) as error:
            QMessageBox.warning(self, "Import Care Area Group", str(error))
            return
        image_cag = kind == NP_IMAGE
        for name in names:
            self._append_group(kind if kind != "Care Area Component" else "Imported")
            group = self.state["groups"][self.active_group]
            group.update(
                {
                    "name": name,
                    "source": path,
                    "inspection_step": step,
                    "registration_source": dialog.registration_source.currentText(),
                    "status": "OK" if image_cag else "Needs registration and verification",
                    "registered": image_cag,
                    "verified": image_cag,
                    "requires_rescan": False,
                    "areas": [] if kind == NP_DESIGN else [[0.12, 0.12, 0.30, 0.30]],
                }
            )
            group.update(components.get(name, {}))
            if kind == NP_DESIGN:
                group["kind"] = NP_DESIGN
        self._changed(
            "NP Image Care Area Groups imported from template search."
            if image_cag
            else "Imported Care Area Groups require registration and verification."
        )

    def _set_reference_die(self, selected_die):
        if list(selected_die) == self.state["selected_die"]:
            return
        self.clear_macro_image()
        if self.canvas.measurement_enabled:
            self.canvas.clear_tape()
        self.state["selected_die"] = list(selected_die)

    def _select_die(self):
        if self.select_die_page is not None or self.blank_wafer or not self.panes.isEnabled():
            return
        page = SelectDieDialog(self.state, self.wafer_map, self.orientation, self.pages)
        self.select_die_page = page
        page.finished.connect(self._leave_select_die)
        self.acquire_macro_action.setEnabled(False)
        self.macro_view_action.setEnabled(False)
        self.pages.addWidget(page)
        self.pages.setCurrentWidget(page)
        page.canvas.setFocus()

    def _leave_select_die(self, result):
        page = self.select_die_page
        if page is None:
            return
        self.select_die_page = None
        self.pages.setCurrentWidget(self.editor_page)
        self.pages.removeWidget(page)
        if result == QDialog.Accepted and page.selected_die is not None:
            self._set_reference_die(page.selected_die)
            left, top = page.grid.corner(*page.canvas.selected)
            stage = page.canvas.stage
            self.canvas.set_stage_position((stage.x() - left) / page.grid.width,
                                           (stage.y() - top) / page.grid.height)
            self._changed(f"Reference die selected. {page.new_field.text()}")
        self.acquire_macro_action.setEnabled(self.panes.isEnabled() and not self.blank_wafer)
        self.macro_view_action.setEnabled(self.canvas.image_acquired)
        self.canvas.setFocus()
        page.deleteLater()

    def reject(self):
        if self.select_die_page is not None:
            self.select_die_page.reject()
            return
        super().reject()

    def _more(self, section=None):
        if section == "Select Die":
            self._select_die()
            return
        dialog = CareAreaOptionsDialog(self.state, self, section=section)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["border"] = {"x": dialog.border_x.value(), "y": dialog.border_y.value()}
            if not section:
                self._set_reference_die([dialog.die_x.value(), dialog.die_y.value()])
                self._set_layer_opacity(dialog.opacity.value(), "die_image")
                self.state["always_use_default_expansion_order"] = dialog.always_default.isChecked()
                self.state["expansion_order"] = dialog.expansion_order()
            self._changed(f"{section or 'Care Area Options'} updated.")

    def _sync_group_tab(self, tab):
        if tab == 1 and self.active_group >= 0:
            self.advanced_groups.selectRow(self.active_group)

    def _advanced_selection_changed(self, row, column, previous_row, previous_column):
        if not self._loading and row >= 0:
            self.groups.selectRow(row)

    def _group_selected(self):
        if self._loading:
            return
        rows = self.groups.selectionModel().selectedRows()
        self.active_group = rows[0].row() if rows else -1
        if self.group_tabs.currentIndex() == 1:
            if self.active_group < 0:
                self.advanced_groups.clearSelection()
            elif self.advanced_groups.currentRow() != self.active_group:
                self.advanced_groups.selectRow(self.active_group)
        self.canvas.active_group = self.active_group
        self._update_edit_controls()
        self._update_derived_actions()
        self.canvas.update()

    def _group_cell_clicked(self, row, column):
        if column == 5:
            group = self.state["groups"][row]
            self._show_group(row, not group.get("show", group.get("enabled", True)))
            self.changed = True
            self.canvas.update()

    def _show_group(self, row, visible):
        self.state["groups"][row]["show"] = visible
        item = self.groups.item(row, 5)
        item.setIcon(die_view_icon("Visible") if visible else QIcon())
        item.setToolTip("Hide group" if visible else "Show group")

    def _group_item_changed(self, item):
        if self._loading or item.row() >= len(self.state["groups"]):
            return
        group = self.state["groups"][item.row()]
        if item.column() == 0:
            old_name = group["name"]
            new_name = item.text().strip() or old_name
            if new_name != old_name and new_name in {
                entry.get("name") for entry in self.state["groups"]
            }:
                QMessageBox.warning(self, "Care Area Group", "Each group must have a unique name.")
                self._refresh()
                return
            group["name"] = new_name
            self._loading = True
            item.setText(new_name)
            item.setToolTip(new_name)
            advanced_name = self.advanced_groups.item(item.row(), 0)
            advanced_name.setText(new_name)
            advanced_name.setToolTip(new_name)
            self._loading = False
            # Undoing geometry must not roll back a subsequent Name edit.
            for snapshot in [self.state["groups"], *self.canvas.history, *self.canvas.redo_stack]:
                if isinstance(snapshot, _CornerMark):
                    continue
                if isinstance(snapshot, _FillEdit):
                    snapshot = snapshot.groups
                for child in snapshot:
                    if child.get("name") == old_name:
                        child["name"] = new_name
                    if child.get("parents"):
                        child["parents"] = [
                            new_name if parent == old_name else parent for parent in child["parents"]
                        ]
                    if child.get("parent") == old_name:
                        child["parent"] = new_name
        elif item.column() == 3:
            group["enabled"] = item.checkState() == Qt.Checked
            self._show_group(item.row(), group["enabled"])
        elif item.column() == 4:
            try:
                code = int(item.text())
            except ValueError:
                code = -1
            if not 0 <= code <= 32000:
                item.setText(str(group.get("cag_code", 0)))
                self._warn_area("Enter a CAG Code from 1 to 32000, or 0 for unassigned.")
                return
            group["cag_code"] = code
        else:
            return
        self.changed = True
        refresh_derived_groups(self.state["groups"])
        self.canvas.update()

    def _selected_threshold_row(self):
        selected = self.thresholds.selectedItems()
        return selected[0].row() if selected else -1

    def _threshold_in_use(self, name):
        return any(group.get("threshold") == name for group in self.state["groups"])

    def _update_threshold_buttons(self):
        if self._loading:
            return
        thresholds = self.state["thresholds"]
        row = self._selected_threshold_row()
        self.threshold_buttons["New"].setEnabled(len(thresholds) < MAX_THRESHOLD_REGIONS)
        self.threshold_buttons["Edit"].setEnabled(row >= 0)
        self.threshold_buttons["Delete"].setEnabled(
            row > 0 and not self._threshold_in_use(thresholds[row]["name"])
        )

    def _add_threshold(self):
        thresholds = self.state["thresholds"]
        if len(thresholds) >= MAX_THRESHOLD_REGIONS:
            QMessageBox.warning(self, "Sensitivity", f"A maximum of {MAX_THRESHOLD_REGIONS} threshold regions is supported.")
            return
        names = {entry["name"].casefold() for entry in thresholds}
        number = 1
        while f"r{number}" in names:
            number += 1
        threshold = default_care_area_state()["thresholds"][0]
        threshold["name"] = f"R{number}"
        thresholds.append(threshold)
        self.state["expansion_order"].append(threshold["name"])
        self._changed("Threshold created.")
        self.thresholds.setCurrentCell(len(thresholds) - 1, 0)
        self.thresholds.setFocus()

    def _threshold_name_changed(self, item):
        if not self._loading and item.row() >= 0:
            self._update_threshold(item.row(), {"name": item.text()})

    def _edit_threshold(self):
        row = self._selected_threshold_row()
        if row < 0:
            return
        dialog = ThresholdDialog(
            self.state["thresholds"][row], self,
            region_names=[item["name"] for item in self.state["thresholds"]],
            sensitivity_state=self.test_parameters.get("sensitivity"),
            segmentation_state=self.test_parameters.get("segmentation"),
            feature_vector_version=self.test_parameters["feature_vector_version"],
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        self.test_parameters.update(
            sensitivity=dialog.result_state,
            segmentation=dialog.result_segmentation_state,
            feature_vector_version=dialog.result_feature_vector_version,
        )
        self._update_threshold(row, dialog.result_threshold)

    def _update_threshold(self, row, changes):
        thresholds = self.state["thresholds"]
        old_name = thresholds[row]["name"]
        name = changes["name"].strip()
        if not name or name.casefold() == "do not inspect" or any(
            i != row and entry["name"].casefold() == name.casefold()
            for i, entry in enumerate(thresholds)
        ):
            self._loading = True
            self.thresholds.item(row, 0).setText(old_name)
            self._loading = False
            QMessageBox.warning(self, "Sensitivity", "Enter a unique, non-empty threshold name. Do Not Inspect is reserved.")
            return
        if name != old_name:
            self._replace_threshold_references(old_name, name)
            remap_sensitivity_region(self.test_parameters, old_name, name)
            self.state["expansion_order"] = [
                name if entry == old_name else entry for entry in self.state["expansion_order"]
            ]
        thresholds[row].update(changes, name=name)
        self._changed("Threshold updated.")

    def _replace_threshold_references(self, old_name, new_name):
        # Undo, Cancel and Paste can restore group snapshots without restoring thresholds.
        snapshots = [self.state["groups"], *self.canvas.history, *self.canvas.redo_stack]
        if self.area_edit_snapshot:
            groups, _, history, redo, *_ = self.area_edit_snapshot
            snapshots.extend([groups, *history, *redo])
        if self.group_clipboard:
            snapshots.append(self.group_clipboard if isinstance(self.group_clipboard, list) else [self.group_clipboard])
        for groups in snapshots:
            if isinstance(groups, _CornerMark):
                continue
            if isinstance(groups, _FillEdit):
                groups = groups.groups
            for group in groups:
                if group.get("threshold") == old_name:
                    group["threshold"] = new_name

    def _delete_threshold(self):
        row = self._selected_threshold_row()
        if row <= 0:
            QMessageBox.information(self, "Sensitivity", "The default threshold cannot be deleted.")
            return
        name = self.state["thresholds"][row]["name"]
        if self._threshold_in_use(name):
            QMessageBox.warning(self, "Sensitivity", "This threshold is assigned to a Care Area Group.")
            return
        self.state["thresholds"].pop(row)
        remap_sensitivity_region(self.test_parameters, name, None)
        self._replace_threshold_references(name, self.state["thresholds"][0]["name"])
        self.state["expansion_order"] = [
            item for item in self.state["expansion_order"] if item != name
        ]
        self._changed("Threshold deleted.")
        self.thresholds.setCurrentCell(min(row, self.thresholds.rowCount() - 1), 0)

    def _set_group_threshold(self, index, value):
        if self._loading or not 0 <= index < len(self.state["groups"]):
            return
        group = self.state["groups"][index]
        if group.get("kind") == "DCA" or group.get("threshold") == value:
            return
        group["threshold"] = value
        for table in (self.groups, self.advanced_groups):
            table.cellWidget(index, 1).setCurrentText(value)
        self.advanced_groups.item(index, 1).setText(value)
        self._update_threshold_buttons()
        self.canvas.update()
        self.changed = True

    def update_access(self, issue, aligned):
        self.wafer_aligned = aligned
        if issue:
            if self.select_die_page is not None:
                self.select_die_page.reject()
            self.clear_macro_image()
            self.info.setText(issue)
        elif not self.panes.isEnabled():
            self.info.setText(f"{self.view_name} ready.")
        self.panes.setEnabled(not issue)
        self.acquire_macro_action.setEnabled(not issue and not self.blank_wafer and self.select_die_page is None)
        self.finish_button.setEnabled(not issue and not self.area_started)
        self.overwrite_finish_button.setEnabled(self.finish_button.isEnabled() and self.can_overwrite)
        self.review_button.setEnabled(not issue and aligned and bool(self.review_rows))

    def clear_macro_image(self):
        self.macro_view_action.setChecked(False)
        self.macro_view_action.setEnabled(False)
        self.macro_view_button.setEnabled(False)
        self.canvas.image_acquired = False
        self.canvas.macro_image = QPixmap()

    def _acquire(self):
        if self.blank_wafer or not self.isEnabled():
            return
        self.canvas.macro_image = self.canvas.build_macro_image()
        self.canvas.image_acquired = True
        self.macro_view_button.setEnabled(True)
        self.macro_view_action.setEnabled(True)
        self.macro_view_action.setChecked(True)
        self.canvas.update()
        self.info.setText("MacroView image acquired.")

    def _refresh(self):
        self._loading = True
        self.groups.setRowCount(len(self.state["groups"]))
        self.advanced_groups.setRowCount(len(self.state["groups"]))
        swatches = {}
        for name, color in threshold_colors(self.state).items():
            swatch = QPixmap(10, 16)
            swatch.fill(QColor(color))
            swatches[name] = QIcon(swatch)
        readonly = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        for row, group in enumerate(self.state["groups"]):
            is_dca = group.get("kind") == "DCA"
            assigned = "Do Not Inspect" if is_dca else group.get("threshold") or next(iter(swatches))
            for table in (self.groups, self.advanced_groups):
                name = QTableWidgetItem(group["name"])
                name.setToolTip(group["name"])
                if group.get("design_mappings"):
                    name.setToolTip("\n".join(
                        f"{entry['layout']} / {entry['layer']} → {group['name']}"
                        for entry in group["design_mappings"]
                    ))
                if group.get("kind") == "NP Image Care Area":
                    badge = QPixmap(24, 24)
                    badge.fill(QColor("#16604e"))
                    painter = QPainter(badge)
                    painter.setPen(QColor("#ffffff"))
                    font = painter.font()
                    font.setBold(True)
                    font.setPixelSize(13)
                    painter.setFont(font)
                    painter.drawText(badge.rect(), Qt.AlignCenter, "NP")
                    painter.end()
                    name.setIcon(QIcon(badge))
                    name.setToolTip("NP Image Care Area — " + group["name"])
                table.setItem(row, 0, name)
                threshold = QComboBox()
                threshold.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                threshold.view().setMinimumWidth(142)
                for label, icon in swatches.items():
                    threshold.addItem(icon, label)
                if assigned not in swatches:
                    threshold.addItem(assigned)
                threshold.setEnabled(not is_dca)
                threshold.setCurrentText(assigned)
                threshold.setToolTip(assigned)
                threshold.currentTextChanged.connect(threshold.setToolTip)
                threshold.currentTextChanged.connect(
                    lambda value, index=row: self._set_group_threshold(index, value)
                )
                table.setCellWidget(row, 1, threshold)
            code, status_text = care_area_status(group, self.state)
            status = QTableWidgetItem(code)
            status.setFlags(readonly)
            status.setToolTip(status_text)
            status.setData(Qt.AccessibleTextRole, status_text)
            self.groups.setItem(row, 2, status)
            enabled = QTableWidgetItem("")
            enabled.setFlags(readonly | Qt.ItemIsUserCheckable)
            enabled.setCheckState(Qt.Checked if group.get("enabled", True) else Qt.Unchecked)
            self.groups.setItem(row, 3, enabled)
            self.groups.setItem(row, 4, QTableWidgetItem(str(group.get("cag_code", 0))))
            shown = QTableWidgetItem("")
            shown.setFlags(readonly)
            self.groups.setItem(row, 5, shown)
            self._show_group(row, group.get("show", group.get("enabled", True)))
            count = QTableWidgetItem(str(len(group.get("areas", []))))
            count.setFlags(readonly)
            self.groups.setItem(row, 6, count)
            for column in (2, 4, 6):
                self.groups.item(row, column).setTextAlignment(Qt.AlignCenter)
            # Keep the underlying item readable for keyboard navigation and accessibility.
            threshold_item = QTableWidgetItem(assigned)
            threshold_item.setFlags(readonly)
            self.advanced_groups.setItem(row, 1, threshold_item)
            pda = QComboBox()
            pda.setToolTip("Include or exclude this group in Pixel Design Align (PDA) for this test.")
            pda.addItems(["Include", "Exclude"])
            pda.setCurrentText("Include" if group.get("pda_care_area", False) else "Exclude")
            pda.currentTextChanged.connect(
                lambda value, index=row: self._set_group_pda(index, value)
            )
            self.advanced_groups.setCellWidget(row, 2, pda)
        self.thresholds.setRowCount(len(self.state["thresholds"]))
        for row, threshold in enumerate(self.state["thresholds"]):
            item = self.thresholds.item(row, 0)
            if item is None:
                item = QTableWidgetItem()
                self.thresholds.setItem(row, 0, item)
            item.setText(threshold["name"])
            item.setIcon(swatches[threshold["name"]])
            item.setToolTip(f"{threshold['name']} — {threshold.get('algorithm', 'HLAT')} "
                            f"({float(threshold.get('threshold', 0)):g})")
        if self.thresholds.currentRow() < 0:
            self.thresholds.setCurrentCell(0, 0)
        self._loading = False
        self._update_threshold_buttons()
        if 0 <= self.active_group < self.groups.rowCount():
            self.groups.selectRow(self.active_group)
            self._sync_group_tab(self.group_tabs.currentIndex())
        else:
            self.groups.clearSelection()
            self.advanced_groups.clearSelection()
        self.canvas.active_group = self.active_group
        self.canvas.update()
        self._update_edit_controls()
        self._update_derived_actions()

    def _set_group_pda(self, index, value):
        if 0 <= index < len(self.state["groups"]):
            self.state["groups"][index]["pda_care_area"] = value == "Include"
            self.changed = True

    def _changed(self, message):
        self.changed = True
        self.info.setText(message)
        refresh_derived_groups(self.state["groups"])
        self._refresh()

    def _finish(self, overwrite):
        if overwrite and not self.can_overwrite:
            return
        modes = (self.test_mode, *self.overwrite_modes) if overwrite else (self.test_mode,)
        for mode in modes:
            if issue := nanopoint_care_issue(mode, self.state["groups"]):
                QMessageBox.warning(self, "Care Areas", issue)
                return
        if not self.state["groups"]:
            answer = QMessageBox.question(
                self,
                "Care Areas",
                "No Care Area Groups are defined. Finish anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self.overwrite_all = overwrite
        self.result_state = deepcopy(self.state)
        self.accept()


class CareAreaCanvas(QWidget):
    def __init__(
        self,
        state,
        on_added,
        on_selected,
        on_measured=None,
        *,
        wafer_map=None,
        defects=None,
        on_stage_moved=None,
        on_zoom=None,
        on_position_inspected=None,
        parent=None,
    ):
        super().__init__(parent)
        self.state = state
        self.on_added = on_added
        self.on_selected = on_selected
        self.on_measured = on_measured
        self.wafer_map = wafer_map or {}
        self.setFocusPolicy(Qt.StrongFocus)
        self.on_stage_moved = on_stage_moved
        self.on_zoom = on_zoom
        self.view_center = (0.5, 0.5)
        self.on_position_inspected = on_position_inspected
        self.active_group = -1
        self.drawing_enabled = False
        self.image_acquired = False
        self.macro_image_visible = False
        self.show_image = self.state.get("coordinate_space") != "wafer"
        self.show_care_areas = True
        self.show_defects = self.state.get("show_defects", True)
        self.show_rulers = False
        self.show_position_tooltips = True
        self.defects = deepcopy(defects or [])
        self.measurement_enabled = False
        self.zoom = 1.0
        self.start = None
        self.current = None
        self.last_measurement = None
        self.tape_reading = None
        self._tape_anchor = None
        self._tape_pointer = None
        self._tape_modifiers = Qt.NoModifier
        self._pan_origin = None
        self.stage_position = None
        self.derived_preview = []
        self.history = []
        self.redo_stack = []
        self.die_image = self._build_simulated_die_image(1200, 1200)
        self.macro_image = QPixmap()
        self.setMinimumSize(240, 160)
        self.horizontal_scroll = QScrollBar(Qt.Horizontal, self)
        self.vertical_scroll = QScrollBar(Qt.Vertical, self)
        for bar in (self.horizontal_scroll, self.vertical_scroll):
            bar.setRange(0, 0)
            bar.valueChanged.connect(self._scroll_view)

    @staticmethod
    def _build_simulated_die_image(width, height):
        image = QPixmap(width, height)
        image.fill(QColor("#111719"))
        painter = QPainter(image)

        # Low-contrast process texture keeps the view photographic without using noise.
        for row in range(0, height, 5):
            shade = 22 + (row * 17 % 19)
            painter.setPen(QPen(QColor(shade, shade + 3, shade + 5), 1))
            painter.drawLine(0, row, width, row)
        for column in range(0, width, 13):
            shade = 36 + (column * 11 % 16)
            painter.setPen(QPen(QColor(shade, shade + 4, shade + 6), 1))
            painter.drawLine(column, 0, column, height)

        # Scribe lanes and alignment marks divide the simulated die into process blocks.
        painter.fillRect(574, 0, 52, height, QColor("#080b0c"))
        painter.fillRect(0, 746, width, 42, QColor("#090c0d"))
        painter.setPen(QPen(QColor("#bac9c7"), 3))
        painter.drawLine(590, 18, 590, 95)
        painter.drawLine(552, 57, 628, 57)
        painter.drawLine(18, 766, 95, 766)
        painter.drawLine(57, 728, 57, 804)

        # Dense memory array: repeated word/bit lines and periodic sense-amplifier blocks.
        painter.fillRect(42, 48, 492, 650, QColor("#1b2528"))
        for y in range(58, 698, 9):
            tone = QColor("#789494") if (y // 9) % 4 else QColor("#b7cbc8")
            painter.setPen(QPen(tone, 1))
            painter.drawLine(48, y, 528, y)
        for x in range(52, 530, 16):
            painter.setPen(QPen(QColor("#405c62"), 2 if x % 64 == 4 else 1))
            painter.drawLine(x, 52, x, 694)
        for bank_y in range(120, 690, 142):
            painter.fillRect(46, bank_y, 484, 13, QColor("#d0d9d2"))
            painter.fillRect(46, bank_y + 4, 484, 3, QColor("#5a7879"))

        # Logic routing: irregular metal tracks, vias, and standard-cell rows.
        painter.fillRect(658, 46, 500, 660, QColor("#172125"))
        route_colors = ("#829fa1", "#c0cfca", "#54777d")
        for index, y in enumerate(range(68, 700, 28)):
            start = 670 + ((index * 67) % 130)
            end = 1138 - ((index * 43) % 110)
            painter.setPen(QPen(QColor(route_colors[index % 3]), 4))
            painter.drawLine(start, y, end, y)
            if index % 2 == 0:
                x = start + (end - start) // 3
                painter.drawLine(x, y, x, min(704, y + 52))
        for index, x in enumerate(range(680, 1140, 37)):
            painter.setBrush(QColor("#d5ddd6") if index % 3 else QColor("#759395"))
            painter.setPen(QPen(QColor("#283b3e"), 1))
            for y in range(82 + index % 4 * 13, 690, 84):
                painter.drawRect(x, y, 7, 7)

        # Lower blocks represent contact arrays and analog/periphery structures.
        painter.fillRect(44, 826, 450, 320, QColor("#202a2c"))
        for y in range(846, 1130, 23):
            for x in range(62, 478, 23):
                tone = 174 + ((x + y) % 38)
                painter.fillRect(x, y, 7, 7, QColor(tone, tone, tone - 5))
                painter.setPen(QPen(QColor("#607579"), 1))
                painter.drawRect(x - 3, y - 3, 13, 13)
        painter.fillRect(660, 826, 496, 320, QColor("#182326"))
        painter.setBrush(Qt.NoBrush)
        for inset in range(0, 130, 18):
            painter.setPen(QPen(QColor(73 + inset, 100 + inset // 2, 104 + inset // 2), 4))
            painter.drawRect(684 + inset, 850 + inset // 2, 440 - inset * 2, 270 - inset)
        painter.setBrush(QColor("#b8cbc6"))
        for x in range(700, 1110, 52):
            painter.drawRect(x, 1100, 22, 15)

        # A few deterministic bright anomalies make defect overlays feel grounded.
        painter.setPen(QPen(QColor("#eef7e9"), 2))
        for x, y in ((214, 243), (447, 582), (786, 337), (1003, 618), (317, 963)):
            painter.drawLine(x - 7, y, x + 7, y)
            painter.drawLine(x, y - 7, x, y + 7)
            painter.drawEllipse(x - 3, y - 3, 6, 6)
        painter.end()
        return image

    def build_macro_image(self):
        # Simulate scattered light from edges of the same die shown in live view.
        width_um, height_um = self.state["die_size_um"]
        scale = 384 / max(width_um, height_um, 1)
        width, height = (max(2, round(size * scale)) for size in (width_um, height_um))
        image = self.die_image.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).toImage()
        noise = Random(str(self.state["selected_die"]))
        previous = None
        for y in range(height):
            row = [image.pixelColor(x, y).green() for x in range(width)]
            for x, value in enumerate(row):
                edge = abs(value - row[max(0, x - 1)]) + abs(value - (previous or row)[x])
                intensity = min(255, round((value * 0.25 + 3 * edge) * noise.uniform(0.5, 1.5)))
                image.setPixel(x, y, 0xff000000 | intensity * 0x010101)
            previous = row
        return QPixmap.fromImage(image)

    def _view_size(self):
        viewport = self.contentsRect()
        width, height = viewport.width(), viewport.height()
        if self.state.get("coordinate_space") == "wafer":
            width = height = min(width, height)
        elif self.macro_image_visible:
            fitted = self.macro_image.size().scaled(viewport.size(), Qt.KeepAspectRatio)
            width, height = fitted.width(), fitted.height()
        return max(1, width * self.zoom), max(1, height * self.zoom)

    def sync_scrollbars(self):
        center_point = []
        viewport = self.contentsRect()
        for bar, center, extent, visible in zip(
            (self.horizontal_scroll, self.vertical_scroll), self.view_center,
            self._view_size(), (viewport.width(), viewport.height())
        ):
            bar.blockSignals(True)
            # In tape mode the image edge can reach the viewport centre, even at Fit.
            bar.setRange(0, round(extent) if self.measurement_enabled else max(0, round(extent - visible)))
            bar.setPageStep(visible)
            # Keep subpixel precision when wheel zoom is anchored on a defect.
            edge = 0.0 if self.measurement_enabled else min(0.5, visible / (2 * extent))
            center = min(1 - edge, max(edge, center))
            center_point.append(center)
            bar.setValue(round((center - edge) * extent))
            bar.blockSignals(False)
        self.view_center = tuple(center_point)
        self.update()

    def _scroll_view(self):
        self.view_center = tuple(
            (bar.value() + (0 if self.measurement_enabled else bar.pageStep() / 2)) / extent
            if bar.maximum() else 0.5
            for bar, extent in zip((self.horizontal_scroll, self.vertical_scroll), self._view_size())
        )
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_scrollbars()

    def set_zoom(self, value):
        self.zoom = value / 100.0
        self.sync_scrollbars()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if not delta or not self.on_zoom or self.start is not None or self._pan_origin is not None:
            return super().wheelEvent(event)
        pos = event.position() if hasattr(event, "position") else event.pos()
        anchor = self._from_view(pos.x(), pos.y())
        self.on_zoom(round(self.zoom * (125 if delta > 0 else 80)))
        after = self._from_view(pos.x(), pos.y())
        self.view_center = tuple(
            center + before - now
            for center, before, now in zip(self.view_center, anchor, after)
        )
        self.sync_scrollbars()
        event.accept()

    def _view_geometry(self):
        width, height = self._view_size()
        viewport = self.contentsRect()
        return (
            viewport.x() + viewport.width() / 2 - self.view_center[0] * width,
            viewport.y() + viewport.height() / 2 - self.view_center[1] * height,
            width,
            height,
        )

    def _to_view(self, x, y):
        left, top, width, height = self._view_geometry()
        return left + float(x) * width, top + float(y) * height

    def _from_view(self, x, y):
        left, top, width, height = self._view_geometry()
        return (
            max(0.0, min(1.0, (float(x) - left) / width)),
            max(0.0, min(1.0, (float(y) - top) / height)),
        )

    def _position_text(self, position):
        left, top = wafer_origin_um(self.state, self.wafer_map)
        w, h = self.state["die_size_um"]
        x, y = position[0] * w, position[1] * h
        wafer = f"Wafer position: X {left + x:.2f} µm, Y {-top - y:.2f} µm"
        if self.state.get("coordinate_space") == "wafer":
            return wafer
        col, row = self.state["selected_die"]
        return (f"{wafer}\nDie index: ({col}, {row})\n"
                f"Die position: X {x:.2f} µm, Y {h - y:.2f} µm")

    def set_stage_position(self, x, y, *, notify=True):
        self.stage_position = (
            max(0.0, min(1.0, float(x))),
            max(0.0, min(1.0, float(y))),
        )
        if self.drawing_enabled and not QRectF(self.contentsRect()).contains(*self._to_view(*self.stage_position)):
            self.view_center = self.stage_position
            self.sync_scrollbars()
        if notify and self.on_stage_moved:
            self.on_stage_moved(self.stage_position)
        self.update()
        return self.stage_position

    def clear_tape(self):
        self.last_measurement = self.tape_reading = None
        self._tape_anchor = self._tape_pointer = self._pan_origin = None
        self._tape_modifiers = Qt.NoModifier
        self.setMouseTracking(False)
        if self.on_measured:
            self.on_measured(None)
        self.update()

    def keyPressEvent(self, event):
        if self.measurement_enabled and event.key() == Qt.Key_Space:
            if not event.isAutoRepeat():
                self.clear_tape()
                self.setCursor(Qt.CrossCursor)
            event.accept()
            return
        if self._set_tape_modifier(event, True):
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if self._set_tape_modifier(event, False):
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._tape_modifiers = Qt.NoModifier
        super().focusOutEvent(event)

    def _set_tape_modifier(self, event, pressed):
        if not self.measurement_enabled or event.key() not in (Qt.Key_Shift, Qt.Key_Control):
            return False
        modifier = Qt.ShiftModifier if event.key() == Qt.Key_Shift else Qt.ControlModifier
        if pressed:
            self._tape_modifiers |= modifier
        else:
            self._tape_modifiers &= ~modifier
        # Refresh the free endpoint even when the pointer has not moved.
        if self._tape_pointer is not None:
            self._update_tape(self._pointer_point(self._tape_pointer, self._tape_modifiers))
        return True

    def _snap_points(self):
        yield self.stage_position or (0.5, 0.5)
        for _, group in self._visible_groups():
            for x, y, width, height, *_ in group.get("areas", []):
                yield from ((x, y), (x + width, y), (x, y + height), (x + width, y + height))
        if self.show_defects:
            for defect in self.defects:
                yield defect["x"], defect["y"]

    def _pointer_point(self, pos, modifiers):
        point = self._from_view(pos.x(), pos.y())
        if self.measurement_enabled:
            modifiers |= self._tape_modifiers
        if modifiers & Qt.ControlModifier:
            width, height = self._view_size()
            nearest = 10 ** 2
            snapped = point
            for u, v in self._snap_points():
                d2 = ((u - point[0]) * width) ** 2 + ((v - point[1]) * height) ** 2
                if d2 <= nearest and 0 <= u <= 1 and 0 <= v <= 1:
                    nearest, snapped = d2, (u, v)
            point = snapped
        wafer = self.state.get("coordinate_space") == "wafer"
        if self._tape_anchor is not None and modifiers & Qt.ShiftModifier:
            ax, ay = self._tape_anchor
            x, y = self._to_view(ax, ay)
            horizontal = abs(pos.x() - x) >= abs(pos.y() - y)
            fixed, moving = (ay, point[0]) if horizontal else (ax, point[1])
            if wafer:
                # Clip along the chosen axis, not radially away from the anchor.
                half = math.sqrt(max(0.0, 0.25 - (fixed - 0.5) ** 2))
                moving = min(0.5 + half, max(0.5 - half, moving))
            return (moving, fixed) if horizontal else (fixed, moving)
        if wafer:
            u, v = point[0] - 0.5, point[1] - 0.5
            radius = math.hypot(u, v)
            if radius > 0.5:
                point = 0.5 + u / (2 * radius), 0.5 + v / (2 * radius)
        return point

    def _update_tape(self, point):
        self.last_measurement = (self._tape_anchor, point)
        self.tape_reading = TapeReading.measure(self._tape_anchor, point, self.state, self.wafer_map)
        if self.on_measured:
            self.on_measured(self.tape_reading)
        self.update()

    def _pan_view(self, pos, modifiers):
        origin, center, _ = self._pan_origin
        dx, dy = pos.x() - origin.x(), pos.y() - origin.y()
        if modifiers & Qt.ShiftModifier:
            if abs(dx) > abs(dy):
                dy = 0
            else:
                dx = 0
        width, height = self._view_size()
        self.view_center = center[0] - dx / width, center[1] - dy / height
        self.sync_scrollbars()

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            pos = event.pos()
            if (self.show_position_tooltips and not self.measurement_enabled
                    and self.start is None and self._pan_origin is None
                    and self.contentsRect().contains(pos)
                    and QRectF(*self._view_geometry()).contains(pos)):
                position = self._from_view(pos.x(), pos.y())
                if (self.state.get("coordinate_space") != "wafer"
                        or math.hypot(position[0] - .5, position[1] - .5) <= .5):
                    QToolTip.showText(event.globalPos(), self._position_text(position), self)
                    return True
            QToolTip.hideText()
            event.ignore()
            return True
        return super().event(event)

    def _inspect_point(self, pos, position):
        if self.show_position_tooltips:
            point = pos.toPoint() if hasattr(pos, "toPoint") else pos
            QToolTip.showText(self.mapToGlobal(point), self._position_text(position), self)
            if self.on_position_inspected:
                self.on_position_inspected(position)
        for group_index, group in self._visible_groups():
            for x, y, width, height, *_ in group.get("areas", []):
                if x <= position[0] <= x + width and y <= position[1] <= y + height:
                    self.on_selected(group_index)
                    return

    def _zoom_corner(self, pos):
        bounds = QRectF(self.contentsRect()).intersected(QRectF(*self._view_geometry()))
        return (max(bounds.left(), min(bounds.right(), pos.x())),
                max(bounds.top(), min(bounds.bottom(), pos.y())))

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        if self._pan_origin is not None or self.start is not None:
            return
        if event.button() == Qt.MiddleButton or (
            self.measurement_enabled and event.button() == Qt.RightButton
        ):
            if self.measurement_enabled:
                self.setFocus()
            self._tape_pointer = None
            self._pan_origin = (pos, self.view_center, event.button())
            self.setCursor(Qt.ClosedHandCursor)
            return
        if (event.button() != Qt.LeftButton or not QRectF(self.contentsRect()).contains(pos)
                or not QRectF(*self._view_geometry()).contains(pos)):
            return
        position = self._pointer_point(pos, event.modifiers())
        if self.measurement_enabled:
            self.setFocus()
            # Anchor exactly once per click, using the modifiers at press time.
            self._tape_pointer = None
            starting = self._tape_anchor is None
            if starting:
                self._tape_anchor = position
            self._update_tape(position)
            if not starting:
                self._tape_anchor = None
            self.setMouseTracking(starting)
            return
        if event.modifiers() & Qt.ShiftModifier or self.first_corner is not None:
            self.set_stage_position(*position)
            return
        # Delay selection until release so dragging across a group only zooms.
        self.start = self._to_view(*position) if self.drawing_enabled else (pos.x(), pos.y())
        self.current = self.start

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        if self._pan_origin is not None:
            self._pan_view(pos, event.modifiers())
        elif self.measurement_enabled and self._tape_anchor is not None:
            self._tape_pointer = pos
            self._update_tape(self._pointer_point(pos, event.modifiers()))
        elif self.start:
            self.current = (self._to_view(*self._pointer_point(pos, event.modifiers()))
                            if self.drawing_enabled else self._zoom_corner(pos))
            self.update()

    def mouseReleaseEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        if self._pan_origin is not None and event.button() == self._pan_origin[2]:
            self._pan_view(pos, event.modifiers())
            self._pan_origin = None
            self.setCursor(Qt.CrossCursor if self.measurement_enabled else Qt.ArrowCursor)
            return
        if self.measurement_enabled:
            return
        if not self.start or event.button() != Qt.LeftButton:
            return
        x1, y1 = self.start
        self.start = None
        self.current = None
        self.update()
        if not self.drawing_enabled:
            x2, y2 = self._zoom_corner(pos)
            dx, dy = abs(x2 - x1), abs(y2 - y1)
            if max(dx, dy) < 6:
                self._inspect_point(pos, self._pointer_point(pos, event.modifiers()))
            elif min(dx, dy) >= 6 and self.on_zoom:
                viewport = self.contentsRect()
                scale = min(viewport.width() / dx, viewport.height() / dy)
                self.view_center = self._from_view((x1 + x2) / 2, (y1 + y2) / 2)
                self.on_zoom(round(100 * self.zoom * scale))
            return
        end_position = self._pointer_point(pos, event.modifiers())
        x2, y2 = self._to_view(*end_position)
        start_position = self._from_view(x1, y1)
        if abs(x2 - x1) < 6 or abs(y2 - y1) < 6:
            self.set_stage_position(*end_position)
            return
        self.set_stage_position(*end_position)
        self.on_added([
            min(start_position[0], end_position[0]),
            min(start_position[1], end_position[1]),
            abs(end_position[0] - start_position[0]),
            abs(end_position[1] - start_position[1]),
        ], start_position)

    @property
    def first_corner(self):
        if self.history and isinstance(self.history[-1], _CornerMark):
            return self.history[-1].position
        return None

    def _restore_edit(self, source, target):
        if not source:
            return False
        entry = source.pop()
        if isinstance(entry, _CornerMark):
            target.append(entry)
        elif isinstance(entry, _FillEdit):
            self.state["groups"], entry.groups = entry.groups, self.state["groups"]
            target.append(entry)
        else:
            target.append(deepcopy(self.state["groups"]))
            self.state["groups"] = entry
        self.update()
        return True

    def undo(self):
        return self._restore_edit(self.history, self.redo_stack)

    def redo(self):
        return self._restore_edit(self.redo_stack, self.history)

    def _visible_groups(self):
        if self.show_care_areas:
            for index, group in enumerate(self.state["groups"]):
                if group.get("show", group.get("enabled", True)):
                    yield index, group

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            macro_visible = self.image_acquired and self.macro_image_visible
            painter.fillRect(self.rect(), QColor("#646464" if macro_visible else "#71848b"))
            view_left, view_top, view_width, view_height = self._view_geometry()
            if self.state.get("coordinate_space") == "wafer":
                outline = QPainterPath()
                outline.addEllipse(QRectF(view_left, view_top, view_width, view_height))
                painter.fillPath(outline, QColor("#d8dedc"))
                painter.setClipPath(outline)
            else:
                painter.fillRect(QRectF(view_left, view_top, view_width, view_height), QColor("#c2c2c2"))
                if self.show_image:
                    image_opacity = max(
                        0,
                        min(100, int(self.state.get("die_image_opacity", 100))),
                    )
                    painter.save()
                    painter.setOpacity(image_opacity / 100.0)
                    painter.drawPixmap(
                        int(view_left),
                        int(view_top),
                        int(view_width),
                        int(view_height),
                        self.macro_image if macro_visible else self.die_image,
                    )
                    painter.restore()
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#d8dedc"), 1))
                painter.drawRect(
                    int(view_left),
                    int(view_top),
                    int(view_width),
                    int(view_height),
                )
            if self.show_image and not macro_visible and self.state.get("coordinate_space") != "wafer":
                grid_color = QColor("#9db0b3")
                grid_color.setAlpha(image_opacity)
                painter.setPen(QPen(grid_color, 1))
                spacing = max(12, int(28 * self.zoom))
                first_x = int(view_left) % spacing
                first_y = int(view_top) % spacing
                for x in range(first_x, self.width(), spacing):
                    painter.drawLine(x, 0, x, self.height())
                for y in range(first_y, self.height(), spacing):
                    painter.drawLine(0, y, self.width(), y)
            painter.save()
            painter.setOpacity(max(0, min(100, self.state.get("care_area_opacity", 100))) / 100)
            colors = threshold_colors(self.state)
            for index, group in reversed(list(self._visible_groups())):
                color = QColor(colors.get(group.get("threshold"), GROUP_COLORS[0]))
                current = index == self.active_group
                painter.setPen(QPen(QColor("#232323") if current else color, 1))
                for area in group.get("areas", []):
                    excluded = excluded_group(group) or "DCA" in area[4:]
                    painter.setBrush(QBrush(color, Qt.BDiagPattern if excluded else Qt.SolidPattern))
                    x, y, width, height = area[:4]
                    left, top = self._to_view(x, y)
                    right, bottom = self._to_view(x + width, y + height)
                    rect = QRectF(left, top, max(1, right - left), max(1, bottom - top))
                    if "DCA" in area[4:]:
                        painter.fillRect(rect, QColor("#353c42"))
                        painter.setBrush(QBrush(QColor("#afb9bf"), Qt.BDiagPattern))
                    elif current and not excluded:
                        painter.fillRect(rect, color)
                        painter.setBrush(QBrush(QColor("#ffffff"), Qt.FDiagPattern))
                    painter.drawRect(rect)
            for area in self.derived_preview if self.show_care_areas else ():
                x, y, width, height = [float(value) for value in area[:4]]
                left, top = self._to_view(x, y)
                right, bottom = self._to_view(x + width, y + height)
                rect_left = int(left)
                rect_top = int(top)
                rect_width = max(1, int(right - left))
                rect_height = max(1, int(bottom - top))
                painter.save()
                painter.setClipRect(rect_left, rect_top, rect_width, rect_height)
                preview_fill = QColor("#20b9ca")
                preview_fill.setAlpha(65)
                painter.setBrush(preview_fill)
                painter.setPen(QPen(QColor("#17d9ef"), 3))
                painter.drawRect(rect_left, rect_top, rect_width, rect_height)
                painter.setPen(QPen(QColor("#d8ffff"), 1))
                for offset in range(-rect_height, rect_width, 9):
                    painter.drawLine(
                        rect_left + offset,
                        rect_top,
                        rect_left + offset + rect_height,
                        rect_top + rect_height,
                    )
                painter.restore()
            painter.restore()
            if self.show_defects:
                defect_color = QColor("#ff00d4")
                defect_color.setAlpha(
                    int(255 * max(0, min(100, int(self.state.get("defect_opacity", 100)))) / 100)
                )
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(defect_color, 2))
                for defect in self.defects:
                    try:
                        x = float(defect.get("x", defect.get("x_rel", -1)))
                        y = float(defect.get("y", defect.get("y_rel", -1)))
                    except (TypeError, ValueError):
                        continue
                    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                        continue
                    view_x, view_y = self._to_view(x, y)
                    cx, cy = round(view_x), round(view_y)
                    if defect.get("marked"):
                        painter.drawRect(cx - 4, cy - 4, 8, 8)
                    else:
                        painter.drawLine(cx - 5, cy, cx + 5, cy)
                        painter.drawLine(cx, cy - 5, cx, cy + 5)
            if self.first_corner is not None:
                x, y = map(round, self._to_view(*self.first_corner))
                painter.setPen(QPen(QColor("#143aff"), 2))
                painter.drawLine(x - 6, y, x + 6, y)
                painter.drawLine(x, y - 6, x, y + 6)
            if self.stage_position is not None or self.state.get("coordinate_space") != "wafer":
                x, y = self._to_view(*(self.stage_position or (0.5, 0.5)))
                x = int(x)
                y = int(y)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#f04435"), 1))
                painter.drawEllipse(x - 7, y - 7, 14, 14)
                painter.drawLine(x - 12, y, x + 12, y)
                painter.drawLine(x, y - 12, x, y + 12)
            if self.tape_reading is not None:
                start, end = self.last_measurement
                painter.setClipping(False)
                paint_tape(painter, QRectF(self.contentsRect()), self._to_view(*start),
                           self._to_view(*end), self.tape_reading)
            elif self.last_measurement:
                start, end = self.last_measurement
                x1, y1 = self._to_view(*start)
                x2, y2 = self._to_view(*end)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#ffe044"), 2))
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
                painter.drawEllipse(int(x1) - 3, int(y1) - 3, 6, 6)
                painter.drawEllipse(int(x2) - 3, int(y2) - 3, 6, 6)
            if self.start and self.current:
                x1, y1 = self.start
                x2, y2 = self.current
                painter.setBrush(Qt.NoBrush)
                color = "#ff3030" if self.drawing_enabled else "#005ca8"
                painter.setPen(QPen(QColor(color), 2, Qt.DashLine))
                painter.drawRect(
                    int(min(x1, x2)),
                    int(min(y1, y2)),
                    int(abs(x2 - x1)),
                    int(abs(y2 - y1)),
                )
            if self.show_rulers:
                paint_rulers(painter, self.rect(), self._view_geometry(), self.state,
                             self.contentsMargins().left())
        finally:
            painter.end()


class ThresholdDialog(SensitivityDialog):
    """Full Test sensitivity editor with the selected Care Area's threshold details."""

    def __init__(
        self, threshold, parent=None, *, region_names=None, sensitivity_state=None,
        segmentation_state=None, feature_vector_version="3.0A",
    ):
        selected_name = threshold.get("name", "Threshold")
        super().__init__(
            sensitivity_state, region_names or [selected_name], parent,
            feature_vector_version=feature_vector_version,
            segmentation_state=segmentation_state,
        )
        self._select_region(selected_name)
        self.other_names = {name.casefold() for name in self.state["regions"] if name != selected_name}
        self.result_threshold = None
        details = QWidget()
        layout = QGridLayout(details)
        layout.setColumnStretch(4, 1)
        layout.setRowStretch(6, 1)
        layout.addWidget(QLabel(f"Care Area threshold settings for {selected_name}"), 0, 0, 1, 4)
        self.name = QLineEdit(selected_name)
        self.name.setMinimumWidth(260)
        self.threshold_algorithm = QComboBox()
        self.threshold_algorithm.addItems(["HLAT", "NanoPoint", "MDS", "BHLAT", "SLAT"])
        self.threshold_algorithm.setCurrentText(threshold.get("algorithm", "HLAT"))
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0.0, 1000.0)
        self.threshold.setValue(float(threshold.get("threshold", 45.0)))
        self.minimum_size = QDoubleSpinBox()
        self.minimum_size.setRange(0.01, 1000.0)
        self.minimum_size.setDecimals(3)
        self.minimum_size.setValue(float(threshold.get("minimum_size", 0.12)))
        rows = [
            ("Threshold Name:", self.name),
            ("Selected Algorithm:", self.threshold_algorithm),
            ("Detection Threshold:", self.threshold),
            ("Minimum Defect Size:", self.minimum_size),
        ]
        for row, (label, control) in enumerate(rows, start=1):
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1, 1, 3)
        layout.addWidget(QLabel("Channels:"), 5, 0)
        selected = threshold.get("channels", [1, 2, 3])
        self.channels = []
        for index in range(3):
            check = QCheckBox(str(index + 1))
            check.setChecked(index + 1 in selected)
            self.channels.append(check)
            layout.addWidget(check, 5, index + 1)
        self.details_tab = self.tabs.addTab(details, "Care Area Threshold")
        self.tabs.setCurrentIndex(1)

    def _finish(self):
        self._accept()

    def _accept(self):
        channels = [
            index + 1 for index, check in enumerate(self.channels) if check.isChecked()
        ]
        name = self.name.text().strip()
        if not name or name.casefold() in self.other_names | {"do not inspect"} or not channels:
            self.tabs.setCurrentIndex(self.details_tab)
            QMessageBox.warning(
                self,
                "Sensitivity",
                "Enter a unique name and select at least one channel.",
            )
            return
        self.result_threshold = {
            "name": name,
            "algorithm": self.threshold_algorithm.currentText(),
            "channels": channels,
            "minimum_size": self.minimum_size.value(),
            "threshold": self.threshold.value(),
        }
        super()._finish()


class GrowShrinkCareAreaDialog(QDialog):
    SIDES = ("Left", "Top", "Right", "Bottom")

    def __init__(
        self,
        parent_name,
        margins=None,
        parent=None,
        *,
        die_size_um=None,
        embedded=False,
        stage_position_provider=None,
        on_measure=None,
        on_preview=None,
        on_measurement_completed=None,
        on_done=None,
        on_cancel=None,
    ):
        super().__init__(parent)
        self.parent_name = str(parent_name)
        self.die_size_um = (
            [float(value) for value in die_size_um[:2]]
            if die_size_um is not None
            else None
        )
        self.stage_position_provider = stage_position_provider
        self.on_measure = on_measure
        self.on_preview = on_preview
        self.on_measurement_completed = on_measurement_completed
        self.on_done = on_done
        self.on_cancel = on_cancel
        self.measurement_side = None
        self.measurement_anchor = None
        self.measurement_original_value = 0.0
        self.measurement_history = []
        self.setWindowTitle(f"Edit Grow/Shrink Group - {self.parent_name}")
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(620, 270)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        self.title_label = QLabel(
            f"Edit Grow/Shrink Group - Parent Group: {self.parent_name}"
        )
        self.title_label.setStyleSheet("font-weight: 600;")
        root.addWidget(self.title_label)

        self.parameter_widget = QWidget()
        parameters = QGridLayout(self.parameter_widget)
        parameters.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit(f"{self.parent_name} Grow-Shrink")
        parameters.addWidget(QLabel("Derived Group Name:"), 0, 0)
        parameters.addWidget(self.name, 0, 1, 1, 7)
        unit_text = "microns" if self.die_size_um else "normalized units"
        instructions = QLabel(
            f"Enter a positive value to grow an edge or a negative value to shrink it ({unit_text}). "
            "Use Measure to calculate a value from two stage positions."
        )
        instructions.setWordWrap(True)
        parameters.addWidget(instructions, 1, 0, 1, 8)

        initial_margins = list(margins or [0.01] * 4)
        self.controls = []
        self.control_by_side = {}
        self.measure_buttons = {}
        for index, (side, margin) in enumerate(zip(self.SIDES, initial_margins)):
            row = 2 + index // 2
            column = (index % 2) * 4
            parameters.addWidget(QLabel(side), row, column)
            control = QDoubleSpinBox()
            axis_size = self._axis_size(side)
            if self.die_size_um:
                control.setRange(-axis_size * 0.49, axis_size * 0.49)
                control.setDecimals(2)
                control.setSingleStep(0.5)
                control.setSuffix(" um")
                control.setValue(float(margin) * axis_size)
            else:
                control.setRange(-0.49, 0.49)
                control.setDecimals(4)
                control.setSingleStep(0.005)
                control.setValue(float(margin))
            control.setMinimumWidth(110)
            self.controls.append(control)
            self.control_by_side[side] = control
            parameters.addWidget(control, row, column + 1)
            measure = QPushButton("Measure")
            measure.setIcon(care_area_hand_icon())
            measure.clicked.connect(
                lambda checked=False, edge=side: self._begin_measure(edge)
            )
            self.measure_buttons[side] = measure
            parameters.addWidget(measure, row, column + 2)
            control.valueChanged.connect(self._notify_preview)
        root.addWidget(self.parameter_widget)

        self.measurement_widget = QWidget()
        measurement = QGridLayout(self.measurement_widget)
        measurement.setContentsMargins(0, 0, 0, 0)
        self.measurement_instruction = QLabel()
        self.measurement_instruction.setWordWrap(True)
        measurement.addWidget(self.measurement_instruction, 0, 0, 1, 3)
        self.measure_undo_button = QPushButton("Undo")
        self.measure_undo_button.setIcon(
            self.style().standardIcon(QStyle.SP_ArrowBack)
        )
        self.measure_undo_button.clicked.connect(self._undo_measurement)
        measurement.addWidget(self.measure_undo_button, 1, 0)
        self.mark_site_button = QPushButton("Mark First Site")
        self.mark_site_button.setIcon(care_area_hand_icon())
        self.mark_site_button.clicked.connect(self._mark_measurement_site)
        measurement.addWidget(self.mark_site_button, 1, 1)
        self.cancel_measure_button = QPushButton("Cancel Measure")
        self.cancel_measure_button.setIcon(
            self.style().standardIcon(QStyle.SP_DialogCancelButton)
        )
        self.cancel_measure_button.clicked.connect(self._cancel_measurement)
        measurement.addWidget(self.cancel_measure_button, 1, 2)
        self.measurement_widget.setVisible(False)
        root.addWidget(self.measurement_widget)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.done_button = QPushButton("Done")
        self.done_button.setIcon(
            self.style().standardIcon(QStyle.SP_DialogApplyButton)
        )
        self.done_button.clicked.connect(self._accept)
        actions.addWidget(self.done_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setIcon(
            self.style().standardIcon(QStyle.SP_DialogCancelButton)
        )
        self.cancel_button.clicked.connect(self._cancel)
        actions.addWidget(self.cancel_button)
        root.addLayout(actions)

    def _axis_size(self, side):
        if not self.die_size_um:
            return 1.0
        return self.die_size_um[0 if side in {"Left", "Right"} else 1]

    def margins(self):
        return [
            self.control_by_side[side].value() / self._axis_size(side)
            for side in self.SIDES
        ]

    def _notify_preview(self, _value=None):
        if self.on_preview:
            self.on_preview(self.margins())

    def _begin_measure(self, side):
        self.measurement_side = side
        self.measurement_anchor = None
        self.measurement_original_value = self.control_by_side[side].value()
        self.parameter_widget.setVisible(False)
        self.measurement_widget.setVisible(True)
        self.mark_site_button.setText("Mark First Site")
        self.measure_undo_button.setEnabled(bool(self.measurement_history))
        self.measurement_instruction.setText(
            f"Move the stage to the {side.lower()} edge of a care area and click Mark First Site."
        )
        if self.on_measure:
            self.on_measure(side)

    def _current_stage_position(self):
        if self.stage_position_provider:
            position = self.stage_position_provider()
            if position is not None:
                return tuple(float(value) for value in position[:2])
        return (0.5, 0.5)

    def _mark_measurement_site(self):
        if self.measurement_side is None:
            return
        position = self._current_stage_position()
        if self.measurement_anchor is None:
            self.measurement_anchor = position
            self.mark_site_button.setText("Mark Second Site")
            self.measurement_instruction.setText(
                "Move the stage outward to grow the edge or inward to shrink it, "
                "then click Mark Second Site."
            )
            self.measure_undo_button.setEnabled(True)
            return
        first = self.measurement_anchor
        second = position
        axis = 0 if self.measurement_side in {"Left", "Right"} else 1
        direction = -1.0 if self.measurement_side in {"Left", "Top"} else 1.0
        measured = direction * (second[axis] - first[axis]) * self._axis_size(
            self.measurement_side
        )
        control = self.control_by_side[self.measurement_side]
        previous = control.value()
        self.measurement_history.append((self.measurement_side, previous))
        control.setValue(measured)
        if self.on_measurement_completed:
            self.on_measurement_completed(
                self.measurement_side, first, second, measured
            )
        self._leave_measurement_mode()

    def _undo_measurement(self):
        if self.measurement_anchor is not None:
            self.measurement_anchor = None
            self.mark_site_button.setText("Mark First Site")
            self.measurement_instruction.setText(
                f"First site cleared. Move the stage to the {self.measurement_side.lower()} edge and mark it again."
            )
            self.measure_undo_button.setEnabled(bool(self.measurement_history))
            return
        if self.measurement_history:
            side, previous = self.measurement_history.pop()
            self.control_by_side[side].setValue(previous)
            self._notify_preview()

    def _cancel_measurement(self):
        if self.measurement_side is not None:
            self.control_by_side[self.measurement_side].setValue(
                self.measurement_original_value
            )
        self._leave_measurement_mode()
        self._notify_preview()

    def _leave_measurement_mode(self):
        self.measurement_side = None
        self.measurement_anchor = None
        self.measurement_widget.setVisible(False)
        self.parameter_widget.setVisible(True)

    def _cancel(self):
        if self.on_cancel:
            self.on_cancel()
        else:
            self.reject()

    def _accept(self):
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, "Grow/Shrink Care Area", "Enter a derived group name.")
            return
        if self.measurement_side is not None:
            QMessageBox.warning(
                self,
                "Grow/Shrink Care Area",
                "Mark the second site or cancel the active measurement before finishing.",
            )
            return
        if self.on_done:
            self.on_done(name, self.margins())
        else:
            self.accept()


class CopyFillDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Copy-Fill Settings")
        self.die_size = parent.state["die_size_um"] if parent else default_care_area_state()["die_size_um"]
        layout = QGridLayout(self)
        layout.setContentsMargins(30, 22, 24, 18)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(7)
        self.default_mode = QRadioButton("Default")
        self.count_mode = QRadioButton("Specify number of Rows/Columns")
        self.gap_mode = QRadioButton("Specify Gap Between Care Areas")
        for row, option in ((0, self.default_mode), (2, self.count_mode), (6, self.gap_mode)):
            layout.addWidget(option, row, 0, 1, 4)
        self.rows, self.columns = QSpinBox(), QSpinBox()
        self.gap_x, self.gap_y = QDoubleSpinBox(), QDoubleSpinBox()
        for count in (self.rows, self.columns):
            count.setRange(1, 10000)
        self.rows.setValue(2)
        for gap, size in zip((self.gap_x, self.gap_y), self.die_size):
            gap.setDecimals(3)
            gap.setRange(0.0, size)
            gap.setSingleStep(.001)
        for row, label, field, mode in (
            (3, "Row:", self.rows, self.count_mode),
            (4, "Column:", self.columns, self.count_mode),
            (7, "X:", self.gap_x, self.gap_mode),
            (8, "Y:", self.gap_y, self.gap_mode),
        ):
            field.setAccessibleName(label.rstrip(":"))
            field.setMinimumWidth(120)
            field.setEnabled(False)
            mode.toggled.connect(field.setEnabled)
            layout.addWidget(QLabel(label), row, 0, Qt.AlignRight | Qt.AlignVCenter)
            layout.addWidget(field, row, 1)
            if mode is self.gap_mode:
                layout.addWidget(QLabel("µm"), row, 2)
        self.default_mode.setChecked(True)
        for row in (1, 5, 9):
            layout.setRowMinimumHeight(row, 12)
        layout.setColumnMinimumWidth(0, 105)
        layout.setColumnStretch(3, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        buttons.addStretch()
        self.ok_button = QPushButton("OK")
        self.cancel_button = QPushButton("Cancel")
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        for button in (self.ok_button, self.cancel_button):
            button.setMinimumSize(94, 30)
            buttons.addWidget(button)
        layout.addLayout(buttons, 10, 0, 1, 4)
        self.resize(395, 386)

    def configuration(self):
        if self.count_mode.isChecked():
            return {"mode": "counts", "rows": self.rows.value(), "columns": self.columns.value()}
        if self.gap_mode.isChecked():
            return {"mode": "gap", "gap_x": self.gap_x.value() / self.die_size[0],
                    "gap_y": self.gap_y.value() / self.die_size[1]}
        return {"mode": "default"}

    def set_configuration(self, configuration):
        self.rows.setValue(configuration.get("rows", 2))
        self.columns.setValue(configuration.get("columns", 1))
        self.gap_x.setValue(configuration.get("gap_x", 0) * self.die_size[0])
        self.gap_y.setValue(configuration.get("gap_y", 0) * self.die_size[1])
        modes = {"counts": self.count_mode, "gap": self.gap_mode}
        modes.get(configuration.get("mode"), self.default_mode).setChecked(True)


class CareAreaImportDialog(QDialog):
    def __init__(self, test_mode, parent=None):
        super().__init__(parent)
        self.test_mode = test_mode
        self.setWindowTitle("Care Area Group Selection")
        self.resize(620, 470)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; color: #111111; font-family: 'Segoe UI'; font-size: 9pt; }"
            "QWidget { color: #111111; }"
            "QPushButton { background: #e8e6dd; border: 1px solid #77736b; min-height: 24px; padding: 2px 7px; }"
            "QComboBox, QLineEdit { background: #ffffff; color: #111111; border: 1px solid #8c8982; min-height: 22px; }"
            "QTableWidget { background: #f4f3ef; color: #111111; gridline-color: #aaa69d; }"
            "QHeaderView::section { background: #dad7cf; color: #111111; border: 1px solid #9a968d; padding: 3px; }"
        )
        self.groups_by_step = {}
        layout = QGridLayout(self)
        self.import_type = QComboBox()
        self.import_type.addItems(
            ["Care Area Component", NP_DESIGN, NP_IMAGE]
        )
        self.path = QLineEdit()
        self.browse_button = QPushButton("Open Component...")
        self.browse_button.clicked.connect(self._browse)
        self.step = QLineEdit("Current Step")
        self.step.textChanged.connect(self._populate_groups)
        self.registration_source = QComboBox()
        self.registration_source.addItems(["Recipe", "Manual"])
        layout.addWidget(QLabel("Import Type:"), 0, 0)
        layout.addWidget(self.import_type, 0, 1, 1, 2)
        layout.addWidget(QLabel("Design / Care Area File:"), 1, 0)
        layout.addWidget(self.path, 1, 1)
        layout.addWidget(self.browse_button, 1, 2)
        layout.addWidget(QLabel("Inspection Step:"), 2, 0)
        layout.addWidget(self.step, 2, 1, 1, 2)
        layout.addWidget(QLabel("Registration Source:"), 3, 0)
        layout.addWidget(self.registration_source, 3, 1, 1, 2)
        layout.addWidget(QLabel("Select Care Area Groups"), 4, 0, 1, 3)
        self.groups = QTableWidget(0, 3)
        self.groups.setHorizontalHeaderLabels(["Use", "CAG", "Registered"])
        self.groups.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.groups, 5, 0, 1, 3)
        select_all = QPushButton("Select/Deselect All")
        select_all.clicked.connect(self._toggle_all)
        self.requirements = QLabel()
        self.requirements.setWordWrap(True)
        self.requirements.setTextFormat(Qt.PlainText)
        self.ok_button = QPushButton("OK")
        self.ok_button.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(self.requirements, 6, 0, 1, 3)
        layout.addWidget(select_all, 7, 0)
        layout.addWidget(self.ok_button, 7, 1)
        layout.addWidget(cancel, 7, 2)
        self.import_type.currentTextChanged.connect(self._type_changed)
        self._type_changed(self.import_type.currentText())

    def _type_changed(self, kind):
        issue = self._issue(kind)
        self.requirements.setText(issue)
        self.requirements.setVisible(bool(issue))
        self.browse_button.setEnabled(not issue)
        self.ok_button.setEnabled(not issue)
        titles = {
            NP_DESIGN: "NP Design Care Area Selection",
            NP_IMAGE: "NP Image Care Area Selection",
        }
        self.setWindowTitle(titles.get(kind, "Open Recipe Component - Care Area"))
        self.browse_button.setText(
            "Open NPCA..." if kind in {NP_DESIGN, NP_IMAGE}
            else "Open Component..."
        )

    def selected_groups(self):
        return [
            self.groups.item(row, 1).text().strip()
            for row in range(self.groups.rowCount())
            if self.groups.item(row, 0).checkState() == Qt.Checked
        ]

    def _toggle_all(self):
        checked = not all(
            self.groups.item(row, 0).checkState() == Qt.Checked
            for row in range(self.groups.rowCount())
        )
        for row in range(self.groups.rowCount()):
            self.groups.item(row, 0).setCheckState(Qt.Checked if checked else Qt.Unchecked)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Design File Browser",
            "",
            "Care Area Files (*.json *.xml *.gds *.cbi *.rlf *.rdf);;All Files (*.*)",
        )
        if path:
            try:
                metadata = care_area_file_metadata(path)
            except (OSError, ValueError) as error:
                self.path.clear()
                self.groups_by_step = {}
                self.groups.setRowCount(0)
                QMessageBox.warning(self, "Design File Browser", str(error))
                return
            self.path.setText(path)
            self.groups_by_step = metadata
            first_step = next(iter(self.groups_by_step), "Current Step")
            self.step.setText(first_step)
            self._populate_groups(first_step)

    def _populate_groups(self, step):
        names = self.groups_by_step.get(str(step).strip(), [])
        self.groups.setRowCount(len(names))
        for row, name in enumerate(names):
            use = QTableWidgetItem("")
            use.setCheckState(Qt.Checked if row == 0 else Qt.Unchecked)
            self.groups.setItem(row, 0, use)
            self.groups.setItem(row, 1, QTableWidgetItem(name))
            registered = QTableWidgetItem("")
            registered.setFlags((registered.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
            registered.setCheckState(Qt.Unchecked)
            self.groups.setItem(row, 2, registered)

    def _issue(self, kind):
        if kind == NP_DESIGN and self.test_mode not in DESIGN_MODES:
            return "NP Design Care Area is available only for Random and Mixed Mode tests."
        if isinstance(self.parent(), CareAreasDialog):
            return self.parent()._import_issue(kind)
        return ""

    def _accept(self):
        if issue := self._issue(self.import_type.currentText()):
            QMessageBox.warning(self, "Care Area Group Selection", issue)
            return
        if not self.path.text().strip() or not self.step.text().strip():
            QMessageBox.warning(
                self,
                "Care Area Group Selection",
                "Select a file and an Inspection Step.",
            )
            return
        if not self.selected_groups():
            QMessageBox.warning(
                self,
                "Care Area Group Selection",
                "Select at least one Care Area Group.",
            )
            return
        self.accept()


class RegisterCareAreaGroupDialog(QDialog):
    def __init__(self, registration=None, parent=None):
        super().__init__(parent)
        registration = registration or {}
        self.result_registration = None
        self.marked = False
        self.setWindowTitle("Register Care Area Group")
        self.resize(460, 220)
        layout = QGridLayout(self)
        site = registration.get("site", [0.5, 0.5])
        self.site_x = QDoubleSpinBox()
        self.site_y = QDoubleSpinBox()
        for control, value in zip((self.site_x, self.site_y), site):
            control.setRange(0.0, 1.0)
            control.setDecimals(4)
            control.setValue(float(value))
        layout.addWidget(QLabel("Care Area corner X / Y:"), 0, 0)
        layout.addWidget(self.site_x, 0, 1)
        layout.addWidget(self.site_y, 0, 2)
        mark = QPushButton("Mark")
        mark.clicked.connect(self._mark)
        layout.addWidget(mark, 0, 3)
        self.status = QLabel("Mark the first Care Area corner to register the group.")
        layout.addWidget(self.status, 1, 0, 1, 4)
        self.done_button = QPushButton("Done")
        self.done_button.setEnabled(False)
        self.done_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(self.done_button, 2, 2)
        layout.addWidget(cancel, 2, 3)

    def _mark(self):
        self.marked = True
        self.done_button.setEnabled(True)
        self.status.setText("Registration corner marked. Click Done to store the registration.")

    def _finish(self):
        if not self.marked:
            QMessageBox.warning(self, "Register Care Area Group", "Mark the Care Area corner first.")
            return
        self.result_registration = {
            "site": [self.site_x.value(), self.site_y.value()],
            "registered": True,
        }
        self.accept()


class DesignCareAreaRegistrationDialog(QDialog):
    def __init__(self, registration=None, parent=None):
        super().__init__(parent)
        registration = registration or {}
        self.result_registration = None
        self.np_marked = False
        self.design_marked = False
        self.setWindowTitle("Register MCA with Design")
        self.resize(560, 330)
        layout = QGridLayout(self)
        self.np_x, self.np_y = self._point(registration.get("np_site", [0.2, 0.2]))
        self.design_x, self.design_y = self._point(
            registration.get("design_site", [0.2, 0.2])
        )
        layout.addWidget(QLabel("NPDCA Site X / Y:"), 0, 0)
        layout.addWidget(self.np_x, 0, 1)
        layout.addWidget(self.np_y, 0, 2)
        mark_np = QPushButton("Mark NPDCA Site")
        mark_np.clicked.connect(lambda: self._mark("np"))
        layout.addWidget(mark_np, 0, 3)
        layout.addWidget(QLabel("Design Site X / Y:"), 1, 0)
        layout.addWidget(self.design_x, 1, 1)
        layout.addWidget(self.design_y, 1, 2)
        mark_design = QPushButton("Mark Design Site")
        mark_design.clicked.connect(lambda: self._mark("design"))
        layout.addWidget(mark_design, 1, 3)
        self.status = QLabel("Mark corresponding sites in NPDCA and Design.")
        layout.addWidget(self.status, 2, 0, 1, 4)
        done = QPushButton("Done")
        done.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(done, 3, 2)
        layout.addWidget(cancel, 3, 3)

    @staticmethod
    def _point(values):
        controls = []
        for value in values:
            spin = QDoubleSpinBox()
            spin.setRange(0, 1)
            spin.setDecimals(4)
            spin.setValue(float(value))
            controls.append(spin)
        return controls

    def _mark(self, which):
        if which == "np":
            self.np_marked = True
        else:
            self.design_marked = True
        self.status.setText(
            f"NPDCA Site: {'Marked' if self.np_marked else 'Pending'}    "
            f"Design Site: {'Marked' if self.design_marked else 'Pending'}"
        )

    def _finish(self):
        if not self.np_marked or not self.design_marked:
            QMessageBox.warning(
                self,
                "Design Registration",
                "Mark both the NPDCA site and corresponding Design site.",
            )
            return
        self.result_registration = {
            "np_site": [self.np_x.value(), self.np_y.value()],
            "design_site": [self.design_x.value(), self.design_y.value()],
        }
        self.accept()


class VerifyCareAreaDialog(QDialog):
    def __init__(self, areas, parent=None):
        super().__init__(parent)
        self.total = len(areas)
        self.marked = 0
        self.setWindowTitle("Verify Care Area Group")
        self.setFixedSize(450, 240)
        layout = QVBoxLayout(self)
        self.status = QLabel()
        layout.addWidget(self.status)
        mark = QPushButton("Mark")
        mark.clicked.connect(self._mark)
        self.done_button = QPushButton("Done")
        self.done_button.setEnabled(self.total == 0)
        self.done_button.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(mark)
        row.addStretch(1)
        row.addWidget(self.done_button)
        row.addWidget(cancel)
        layout.addLayout(row)
        self._refresh()

    def _mark(self):
        self.marked = min(self.total, self.marked + 1)
        self.done_button.setEnabled(self.marked == self.total)
        self._refresh()

    def _refresh(self):
        self.status.setText(
            f"Mark lower corner for Care Area {min(self.marked + 1, self.total)} of {self.total}."
            if self.total
            else "No Care Area corners require verification."
        )


class AutoCareAreaPreview(QWidget):
    def __init__(self, on_stage_moved=None, parent=None):
        super().__init__(parent)
        self.on_stage_moved = on_stage_moved
        self.search_area = None
        self.training_area = None
        self.page_break_groups = []
        self.stage_position = [0.08, 0.10]
        self.pending_start = None
        self.setMinimumSize(500, 440)

    def set_regions(
        self,
        search_area,
        training_area,
        page_break_groups,
        *,
        pending_start=None,
    ):
        self.search_area = list(search_area) if search_area else None
        self.training_area = list(training_area) if training_area else None
        self.page_break_groups = deepcopy(page_break_groups)
        self.pending_start = list(pending_start) if pending_start else None
        self.update()

    def set_stage_position(self, x, y):
        self.stage_position = [
            min(1.0, max(0.0, float(x))),
            min(1.0, max(0.0, float(y))),
        ]
        self.update()

    def _geometry(self):
        margin = 22
        width = max(1, self.width() - margin * 2)
        height = max(1, self.height() - margin * 2)
        return margin, margin, width, height

    def _to_view(self, x, y):
        left, top, width, height = self._geometry()
        return left + x * width, top + y * height

    def _from_view(self, x, y):
        left, top, width, height = self._geometry()
        return (
            min(1.0, max(0.0, (x - left) / width)),
            min(1.0, max(0.0, (y - top) / height)),
        )

    def mousePressEvent(self, event):
        pos = event.position() if hasattr(event, "position") else event.pos()
        x, y = self._from_view(pos.x(), pos.y())
        self.set_stage_position(x, y)
        if self.on_stage_moved:
            self.on_stage_moved(x, y)

    def _draw_area(self, painter, area, color, width=2, fill_alpha=45):
        x, y, area_width, area_height = area[:4]
        left, top = self._to_view(x, y)
        right, bottom = self._to_view(x + area_width, y + area_height)
        fill = QColor(color)
        fill.setAlpha(fill_alpha)
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(color), width))
        painter.drawRect(
            int(left),
            int(top),
            max(1, int(right - left)),
            max(1, int(bottom - top)),
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#777975"))
        left, top, width, height = self._geometry()
        painter.fillRect(left, top, width, height, QColor("#b5b6b1"))
        painter.setPen(QPen(QColor("#8f908b"), 1))
        for column in range(1, 25):
            x = int(left + column * width / 25)
            painter.drawLine(x, top, x, top + height)
        for row in range(1, 17):
            y = int(top + row * height / 17)
            painter.drawLine(left, y, left + width, y)
        painter.setPen(QPen(QColor("#6b6c67"), 1))
        for row in range(0, 16, 2):
            for column in range(0, 24, 3):
                x = int(left + (column + 0.25) * width / 25)
                y = int(top + (row + 0.35) * height / 17)
                painter.drawRect(x, y, max(2, int(width / 80)), max(2, int(height / 60)))
        if self.search_area:
            self._draw_area(painter, self.search_area, "#47d1c8", 2, 38)
        if self.training_area:
            self._draw_area(painter, self.training_area, "#ffe21a", 3, 65)
        for group in self.page_break_groups:
            color = "#e31b23" if group.get("kind") == "Horizontal Page Break" else "#111111"
            for area in group.get("areas", []):
                self._draw_area(painter, area, color, 1, 140)
        if self.pending_start:
            x, y = self._to_view(*self.pending_start)
            painter.setPen(QPen(QColor("#2774d8"), 2))
            painter.drawEllipse(int(x) - 7, int(y) - 7, 14, 14)
        x, y = self._to_view(*self.stage_position)
        painter.setPen(QPen(QColor("#e31b23"), 2))
        painter.drawLine(int(x) - 10, int(y), int(x) + 10, int(y))
        painter.drawLine(int(x), int(y) - 10, int(x), int(y) + 10)
        painter.setPen(QPen(QColor("#f3f3ef"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(left, top, width, height)
        painter.end()


class AcaCibParametersDialog(QDialog):
    def __init__(self, parameters=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit ACA CIB Parameters")
        self.setFixedSize(430, 250)
        values = parameters or {}
        layout = QGridLayout(self)
        self.controls = {}
        for row, (key, label, minimum, maximum, default) in enumerate(
            (
                ("clip", "Clip:", 0.0, 100.0, 4.0),
                ("offset", "Offset:", -100.0, 100.0, 0.0),
                ("l0", "L0:", 0.0, 100.0, 1.0),
                ("k", "K:", 0.01, 100.0, 1.0),
            )
        ):
            control = QDoubleSpinBox()
            control.setRange(minimum, maximum)
            control.setDecimals(3)
            control.setValue(float(values.get(key, default)))
            self.controls[key] = control
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        note = QLabel("These parameters control periodic-boundary detection during ACA generation.")
        note.setWordWrap(True)
        layout.addWidget(note, 4, 0, 1, 2)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        layout.addLayout(buttons, 5, 0, 1, 2)

    def parameters(self):
        return {key: control.value() for key, control in self.controls.items()}


class AutoCareAreaDialog(QDialog):
    def __init__(
        self,
        name="ACA",
        search_area=None,
        training_area=None,
        use_test_optics=False,
        skip_fourier=False,
        generated=False,
        cib_parameters=None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Edit Auto Care Area")
        self.resize(1080, 680)
        self.search_defined = search_area is not None
        self.training_defined = training_area is not None
        self.generated = bool(generated and self.training_defined)
        self.generation_requested = False
        self.result_generated = False
        self.result_generated_groups = []
        self.pending_kind = None
        self.pending_start = None
        self.history = []
        self.redo_stack = []
        self._loading = True
        self.cib_parameters = deepcopy(cib_parameters or aca_dram_example()["cib_parameters"])

        root = QVBoxLayout(self)
        content = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Die View - ACA Search and Training Regions"))
        self.preview = AutoCareAreaPreview(self._preview_stage_moved)
        left.addWidget(self.preview, 1)
        legend = QLabel(
            "Cyan: Search Area   Yellow: ACA Training Area   Red/Black: Do Not Inspect Page Breaks"
        )
        legend.setWordWrap(True)
        left.addWidget(legend)
        content.addLayout(left, 3)

        panel = QGridLayout()
        self.name = QLineEdit(name)
        panel.addWidget(QLabel("Care Area Group:"), 0, 0)
        panel.addWidget(self.name, 0, 1, 1, 4)
        panel.addWidget(QLabel("Normalized die coordinates"), 1, 0, 1, 5)
        headers = ["", "X", "Y", "Width", "Height"]
        for column, text in enumerate(headers):
            panel.addWidget(QLabel(text), 2, column)
        self.search_controls = self._area_controls(search_area or [0.08, 0.10, 0.84, 0.80])
        self.training_controls = self._area_controls(training_area or [0.08, 0.10, 0.14, 0.16])
        for row, (label, controls) in enumerate(
            (("Search Area", self.search_controls), ("Training Area", self.training_controls)),
            start=3,
        ):
            panel.addWidget(QLabel(label), row, 0)
            for column, control in enumerate(controls, start=1):
                panel.addWidget(control, row, column)
        for control in self.search_controls:
            control.valueChanged.connect(lambda value: self._coordinates_changed("search"))
        for control in self.training_controls:
            control.valueChanged.connect(lambda value: self._coordinates_changed("training"))

        panel.addWidget(QLabel("Stage Cursor:"), 5, 0)
        self.stage_x = QDoubleSpinBox()
        self.stage_y = QDoubleSpinBox()
        for control, value in ((self.stage_x, 0.08), (self.stage_y, 0.10)):
            control.setRange(0.0, 1.0)
            control.setDecimals(3)
            control.setSingleStep(0.01)
            control.setValue(value)
            control.valueChanged.connect(self._stage_changed)
        panel.addWidget(QLabel("X"), 5, 1)
        panel.addWidget(self.stage_x, 5, 2)
        panel.addWidget(QLabel("Y"), 5, 3)
        panel.addWidget(self.stage_y, 5, 4)

        self.start_search_button = QPushButton("Start Search Area")
        self.start_search_button.clicked.connect(lambda: self._start_region("search"))
        self.finish_search_button = QPushButton("Finish Search Area")
        self.finish_search_button.clicked.connect(lambda: self._finish_region("search"))
        panel.addWidget(self.start_search_button, 6, 0, 1, 2)
        panel.addWidget(self.finish_search_button, 6, 2, 1, 3)
        self.start_training_button = QPushButton("Start ACA Training Area")
        self.start_training_button.clicked.connect(lambda: self._start_region("training"))
        self.finish_training_button = QPushButton("Finish ACA Training Area")
        self.finish_training_button.clicked.connect(lambda: self._finish_region("training"))
        panel.addWidget(self.start_training_button, 7, 0, 1, 2)
        panel.addWidget(self.finish_training_button, 7, 2, 1, 3)

        self.use_test_optics = QCheckBox("Use Test Optics")
        self.use_test_optics.setChecked(bool(use_test_optics))
        self.skip_fourier = QCheckBox("Skip Fourier Filter")
        self.skip_fourier.setChecked(bool(skip_fourier))
        self.use_test_optics.stateChanged.connect(self._option_changed)
        self.skip_fourier.stateChanged.connect(self._option_changed)
        self.name.textChanged.connect(self._name_changed)
        panel.addWidget(self.use_test_optics, 8, 0, 1, 2)
        panel.addWidget(self.skip_fourier, 8, 2, 1, 3)

        self.load_example_button = QPushButton("Load DRAM Example")
        self.load_example_button.setToolTip("Load a complete repeating-cell ACA case for validation")
        self.load_example_button.clicked.connect(self._load_example)
        self.edit_cib_button = QPushButton("Edit CIB Parameters...")
        self.edit_cib_button.clicked.connect(self._edit_cib_parameters)
        panel.addWidget(self.load_example_button, 9, 0, 1, 2)
        panel.addWidget(self.edit_cib_button, 9, 2, 1, 3)

        history_buttons = QHBoxLayout()
        self.undo_button = QPushButton("Undo")
        self.undo_button.clicked.connect(self._undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.clicked.connect(self._redo)
        history_buttons.addWidget(self.undo_button)
        history_buttons.addWidget(self.redo_button)
        panel.addLayout(history_buttons, 10, 0, 1, 2)
        self.generate_button = QPushButton("Generate Page Break")
        self.generate_button.clicked.connect(self._generate)
        panel.addWidget(self.generate_button, 10, 2, 1, 3)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(70)
        panel.addWidget(self.status, 11, 0, 1, 5)
        panel.setRowStretch(12, 1)
        content.addLayout(panel, 2)
        root.addLayout(content, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.done_button = QPushButton("Done")
        self.done_button.clicked.connect(self._done)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        actions.addWidget(self.done_button)
        actions.addWidget(self.cancel_button)
        root.addLayout(actions)

        self._loading = False
        if self.generated:
            try:
                self.result_generated_groups = generate_page_break_groups(
                    self.search_area(), self.training_area(), self.name.text().strip() or "ACA"
                )
            except ValueError:
                self.generated = False
                self.result_generated_groups = []
        self._update_workflow()

    @staticmethod
    def _area_controls(values):
        controls = []
        for value in values:
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1.0)
            spin.setDecimals(3)
            spin.setSingleStep(0.01)
            spin.setValue(float(value))
            controls.append(spin)
        return controls

    def search_area(self):
        return [control.value() for control in self.search_controls]

    def training_area(self):
        return [control.value() for control in self.training_controls]

    def _set_area(self, controls, area):
        self._loading = True
        for control, value in zip(controls, area):
            control.setValue(float(value))
        self._loading = False

    def _snapshot(self):
        return {
            "search_area": self.search_area(),
            "training_area": self.training_area(),
            "search_defined": self.search_defined,
            "training_defined": self.training_defined,
            "generated": self.generated,
            "groups": deepcopy(self.result_generated_groups),
            "cib_parameters": deepcopy(self.cib_parameters),
            "generation_requested": self.generation_requested,
            "pending_kind": self.pending_kind,
            "pending_start": deepcopy(self.pending_start),
            "stage": [self.stage_x.value(), self.stage_y.value()],
        }

    def _restore(self, snapshot):
        self._set_area(self.search_controls, snapshot["search_area"])
        self._set_area(self.training_controls, snapshot["training_area"])
        self.search_defined = snapshot["search_defined"]
        self.training_defined = snapshot["training_defined"]
        self.generated = snapshot["generated"]
        self.result_generated_groups = deepcopy(snapshot["groups"])
        self.cib_parameters = deepcopy(snapshot["cib_parameters"])
        self.generation_requested = snapshot["generation_requested"]
        self.pending_kind = snapshot["pending_kind"]
        self.pending_start = deepcopy(snapshot["pending_start"])
        self._loading = True
        self.stage_x.setValue(snapshot["stage"][0])
        self.stage_y.setValue(snapshot["stage"][1])
        self._loading = False
        self._update_workflow()

    def _remember(self):
        self.history.append(self._snapshot())
        self.redo_stack.clear()

    def _undo(self):
        if not self.history:
            return
        self.redo_stack.append(self._snapshot())
        self._restore(self.history.pop())

    def _redo(self):
        if not self.redo_stack:
            return
        self.history.append(self._snapshot())
        self._restore(self.redo_stack.pop())

    def _coordinates_changed(self, kind):
        if self._loading:
            return
        if kind == "search":
            self.search_defined = self.search_area()[2] > 0 and self.search_area()[3] > 0
        else:
            self.training_defined = self.training_area()[2] > 0 and self.training_area()[3] > 0
        self.generated = False
        self.generation_requested = False
        self.result_generated_groups = []
        self._update_workflow()

    def _option_changed(self, value=None):
        if self._loading:
            return
        self.generated = False
        self.generation_requested = False
        self.result_generated_groups = []
        self._update_workflow("Optics selection changed; regenerate Page Breaks to apply it.")

    def _name_changed(self, value):
        if self._loading or not self.generated:
            return
        parent_name = value.strip() or "ACA"
        for group in self.result_generated_groups:
            suffix = " Horizontal Page Break" if group.get("kind") == "Horizontal Page Break" else " Vertical Page Break"
            group["parent"] = parent_name
            group["name"] = parent_name + suffix

    def _stage_changed(self, value=None):
        if self._loading:
            return
        self.preview.set_stage_position(self.stage_x.value(), self.stage_y.value())

    def _preview_stage_moved(self, x, y):
        self._loading = True
        self.stage_x.setValue(x)
        self.stage_y.setValue(y)
        self._loading = False
        self.preview.set_stage_position(x, y)

    def _start_region(self, kind):
        if self.pending_kind:
            return
        self._remember()
        self.pending_kind = kind
        self.pending_start = [self.stage_x.value(), self.stage_y.value()]
        self.generated = False
        self.generation_requested = False
        self.result_generated_groups = []
        self._update_workflow()

    def _finish_region(self, kind):
        if self.pending_kind != kind or self.pending_start is None:
            return
        x1, y1 = self.pending_start
        x2, y2 = self.stage_x.value(), self.stage_y.value()
        area = [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
        if area[2] < 0.002 or area[3] < 0.002:
            QMessageBox.warning(
                self,
                "Auto Care Area",
                "Move the stage to a different lower corner before finishing the region.",
            )
            return
        self._remember()
        if kind == "search":
            self._set_area(self.search_controls, area)
            self.search_defined = True
            if self.training_defined:
                try:
                    generate_page_break_groups(area, self.training_area(), self.name.text().strip() or "ACA")
                except ValueError:
                    self.training_defined = False
        else:
            self._set_area(self.training_controls, area)
            self.training_defined = True
        self.pending_kind = None
        self.pending_start = None
        self.generated = False
        self.generation_requested = False
        self.result_generated_groups = []
        self._update_workflow()

    def _load_example(self):
        self._remember()
        example = aca_dram_example()
        self.name.setText(example["name"])
        self._set_area(self.search_controls, example["search_area"])
        self._set_area(self.training_controls, example["training_area"])
        self.search_defined = True
        self.training_defined = True
        self.use_test_optics.setChecked(example["use_test_optics"])
        self.skip_fourier.setChecked(example["skip_fourier_filter"])
        self.cib_parameters = deepcopy(example["cib_parameters"])
        self.pending_kind = None
        self.pending_start = None
        self.generated = False
        self.generation_requested = False
        self.result_generated_groups = []
        self._update_workflow("DRAM repeating-cell example loaded. Generate Page Breaks to analyze it.")

    def _edit_cib_parameters(self):
        dialog = AcaCibParametersDialog(self.cib_parameters, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self._remember()
            self.cib_parameters = dialog.parameters()
            self.generated = False
            self.generation_requested = False
            self.result_generated_groups = []
            self._update_workflow("CIB parameters updated; regenerate Page Breaks to apply them.")

    def _generate(self):
        if not self.search_defined or not self.training_defined:
            QMessageBox.warning(
                self,
                "Auto Care Area",
                "Define the Search Area and ACA Training Area before generating Page Breaks.",
            )
            return
        try:
            generated_groups = generate_page_break_groups(
                self.search_area(),
                self.training_area(),
                self.name.text().strip() or "ACA",
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Auto Care Area", str(exc))
            return
        self._remember()
        self.status.setText("Analyzing periodic boundaries and calculating Page Breaks...")
        QApplication.processEvents()
        self.result_generated_groups = generated_groups
        self.generated = True
        self.generation_requested = True
        self._update_workflow()

    def _done(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Auto Care Area", "Enter a Care Area Group name.")
            return
        if self.pending_kind:
            QMessageBox.warning(self, "Auto Care Area", "Finish or undo the active region first.")
            return
        if not self.search_defined:
            QMessageBox.warning(self, "Auto Care Area", "Define the Search Area before saving ACA.")
            return
        self.result_generated = bool(self.generated)
        self.accept()

    def _accept(self):
        self._generate()

    def _update_workflow(self, message=None):
        pending_search = self.pending_kind == "search"
        pending_training = self.pending_kind == "training"
        self.start_search_button.setEnabled(self.pending_kind is None)
        self.finish_search_button.setEnabled(pending_search)
        self.start_training_button.setEnabled(self.search_defined and self.pending_kind is None)
        self.finish_training_button.setEnabled(pending_training)
        self.generate_button.setEnabled(
            self.search_defined and self.training_defined and self.pending_kind is None
        )
        self.done_button.setEnabled(self.search_defined and self.pending_kind is None)
        self.undo_button.setEnabled(bool(self.history))
        self.redo_button.setEnabled(bool(self.redo_stack))
        if message is None:
            if pending_search:
                message = "Move the stage to the opposite Search Area corner, then click Finish Search Area."
            elif pending_training:
                message = "Move the stage to the opposite training-cell corner, then click Finish ACA Training Area."
            elif self.generated:
                horizontal = next(
                    (group for group in self.result_generated_groups if group["kind"] == "Horizontal Page Break"),
                    {"areas": []},
                )
                vertical = next(
                    (group for group in self.result_generated_groups if group["kind"] == "Vertical Page Break"),
                    {"areas": []},
                )
                message = (
                    f"Generation complete: {len(horizontal['areas'])} horizontal and "
                    f"{len(vertical['areas'])} vertical Do Not Inspect Page Breaks. Click Done to keep them."
                )
            elif self.training_defined:
                message = "Training Area defined. Generate Page Breaks, or click Done to save and continue later."
            elif self.search_defined:
                message = "Search Area defined. Mark the ACA Training Area, or click Done to continue later."
            else:
                message = "Mark the upper-left and lower-right corners of the ACA Search Area."
        self.status.setText(message)
        self.preview.set_stage_position(self.stage_x.value(), self.stage_y.value())
        self.preview.set_regions(
            self.search_area() if self.search_defined else None,
            self.training_area() if self.training_defined else None,
            self.result_generated_groups if self.generated else [],
            pending_start=self.pending_start,
        )


class CareAreaOffsetPreview(QWidget):
    def __init__(self, groups, indexes, die_size_um, parent=None):
        super().__init__(parent)
        self.groups = deepcopy(groups)
        self.indexes = list(indexes)
        self.die_size_um = list(die_size_um)
        self.offset_um = [0.0, 0.0]
        self.anchor_corner = "Upper-left"
        self.marked = False
        self.setMinimumSize(360, 280)

    def set_offset(self, x_um, y_um):
        self.offset_um = [float(x_um), float(y_um)]
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#777975"))
            margin = 16
            side = max(20, min(self.width(), self.height()) - margin * 2)
            left = (self.width() - side) // 2
            top = (self.height() - side) // 2
            painter.fillRect(left, top, side, side, QColor("#f5f5f2"))
            painter.setPen(QPen(QColor("#7b7972"), 1))
            painter.drawRect(left, top, side, side)
            dx = self.offset_um[0] / max(1.0, float(self.die_size_um[0]))
            dy = self.offset_um[1] / max(1.0, float(self.die_size_um[1]))
            selected_areas = [
                area
                for index in self.indexes
                if 0 <= index < len(self.groups)
                for area in self.groups[index].get("areas", [])
            ]
            for area in selected_areas:
                x, y, width, height = [float(value) for value in area[:4]]
                painter.setBrush(QColor(40, 156, 178, 90))
                painter.setPen(QPen(QColor("#277e8e"), 1))
                painter.drawRect(
                    int(left + x * side), int(top + y * side),
                    max(1, int(width * side)), max(1, int(height * side)),
                )
                painter.setBrush(QColor(227, 164, 20, 80))
                painter.setPen(QPen(QColor("#d08a00"), 2 if self.marked else 1, Qt.DashLine))
                painter.drawRect(
                    int(left + (x + dx) * side), int(top + (y + dy) * side),
                    max(1, int(width * side)), max(1, int(height * side)),
                )
            if selected_areas:
                x, y, width, height = [float(value) for value in selected_areas[0][:4]]
                corner = {
                    "Upper-left": (x, y),
                    "Upper-right": (x + width, y),
                    "Lower-left": (x, y + height),
                    "Lower-right": (x + width, y + height),
                }[self.anchor_corner]
                cx = int(left + (corner[0] + dx) * side)
                cy = int(top + (corner[1] + dy) * side)
                painter.setPen(QPen(QColor("#e3262e"), 2))
                painter.drawLine(cx - 9, cy, cx + 9, cy)
                painter.drawLine(cx, cy - 9, cx, cy + 9)
        finally:
            painter.end()


class ApplyOffsetDialog(QDialog):
    def __init__(self, groups, indexes, die_size_um, parent=None):
        super().__init__(parent)
        self.groups = deepcopy(groups)
        self.indexes = list(indexes)
        self.die_size_um = list(die_size_um)
        self.result_groups = None
        self.marked = False
        self.setWindowTitle("Apply Offset")
        self.resize(700, 430)
        layout = QGridLayout(self)
        self.preview = CareAreaOffsetPreview(groups, indexes, die_size_um, self)
        layout.addWidget(self.preview, 0, 0, 8, 1)
        title = QLabel("Move selected Care Area Group(s)")
        title.setStyleSheet("font-weight: 700;")
        layout.addWidget(title, 0, 1, 1, 2)
        self.anchor = QComboBox()
        self.anchor.addItems(["Upper-left", "Upper-right", "Lower-left", "Lower-right"])
        self.anchor.setEnabled(False)
        layout.addWidget(QLabel("Anchor:"), 1, 1)
        layout.addWidget(self.anchor, 1, 2)
        self.offset_x = QDoubleSpinBox()
        self.offset_y = QDoubleSpinBox()
        self.offset_x.setRange(-float(die_size_um[0]), float(die_size_um[0]))
        self.offset_y.setRange(-float(die_size_um[1]), float(die_size_um[1]))
        for control in (self.offset_x, self.offset_y):
            control.setDecimals(1)
            control.setSingleStep(1.0)
            control.setSuffix(" um")
            control.valueChanged.connect(self._offset_changed)
        layout.addWidget(QLabel("X Offset:"), 2, 1)
        layout.addWidget(self.offset_x, 2, 2)
        layout.addWidget(QLabel("Y Offset:"), 3, 1)
        layout.addWidget(self.offset_y, 3, 2)
        self.status = QLabel(
            "The red crosshair is the anchor of the first selected group. "
            "Set the target offset, then click Mark Site."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status, 4, 1, 1, 2)
        self.mark_button = QPushButton("Mark Site")
        self.mark_button.clicked.connect(self._mark_site)
        self.undo_button = QPushButton("Undo / Select Anchor")
        self.undo_button.clicked.connect(self._undo)
        self.done_button = QPushButton("Done")
        self.done_button.setEnabled(False)
        self.done_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(self.mark_button, 5, 1, 1, 2)
        layout.addWidget(self.undo_button, 6, 1, 1, 2)
        layout.addWidget(self.done_button, 7, 1)
        layout.addWidget(cancel, 7, 2)
        self.anchor.currentTextChanged.connect(self._anchor_changed)

    def _offset_changed(self):
        self.marked = False
        self.preview.marked = False
        self.preview.set_offset(self.offset_x.value(), self.offset_y.value())
        self.done_button.setEnabled(False)
        self.status.setText("Offset changed. Click Mark Site to store the target position.")

    def _anchor_changed(self, value):
        self.preview.anchor_corner = value
        self.preview.update()

    def _mark_site(self):
        try:
            self.result_groups = apply_care_area_offset(
                self.groups, self.indexes,
                self.offset_x.value(), self.offset_y.value(), self.die_size_um,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Apply Offset", str(exc))
            return
        self.marked = True
        self.preview.marked = True
        self.preview.update()
        self.done_button.setEnabled(True)
        self.status.setText("Site marked. Click Done to apply the offset, or Undo to revise it.")

    def _undo(self):
        self.result_groups = None
        self.marked = False
        self.preview.marked = False
        self.anchor.setEnabled(True)
        self.done_button.setEnabled(False)
        self.preview.update()
        self.status.setText("Select another anchor if needed, then click Mark Site again.")

    def _finish(self):
        if self.marked and self.result_groups is not None:
            self.accept()


class PageBreakEditDialog(QDialog):
    def __init__(self, groups, active_group, search_area=None, parent=None):
        super().__init__(parent)
        self.groups = deepcopy(groups)
        self.active_group = int(active_group)
        self.search_area = list(search_area or [0, 0, 1, 1])
        self.result_groups = None
        self.redo_stack = []
        self.setWindowTitle("Edit Page Break")
        self.resize(620, 470)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["X", "Y", "Width", "Height"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table)
        geometry = QGridLayout()
        self.geometry = []
        for column, label in enumerate(("Start X", "Start Y", "End X", "End Y")):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1.0)
            spin.setDecimals(4)
            spin.setSingleStep(0.005)
            geometry.addWidget(QLabel(label), 0, column)
            geometry.addWidget(spin, 1, column)
            self.geometry.append(spin)
        layout.addLayout(geometry)
        actions = QHBoxLayout()
        for label, handler in (
            ("Finish PageBreak", self._add),
            ("Undo", self._undo),
            ("Redo", self._redo),
            ("Repeat Page Break", self._repeat),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            actions.addWidget(button)
        layout.addLayout(actions)
        move = QHBoxLayout()
        move.addWidget(QLabel("Move selected Page Break to"))
        self.target = QComboBox()
        self._load_targets()
        move.addWidget(self.target, 1)
        move_button = QPushButton("Move Rect")
        move_button.clicked.connect(self._move)
        move.addWidget(move_button)
        layout.addLayout(move)
        footer = QHBoxLayout()
        footer.addStretch(1)
        done = QPushButton("Done")
        done.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(done)
        footer.addWidget(cancel)
        layout.addLayout(footer)
        self._refresh()

    def _group(self):
        return self.groups[self.active_group]

    def _load_targets(self):
        self.target.clear()
        self.target.addItem("Create PageBreak Group", None)
        kind = self._group().get("kind")
        for index, group in enumerate(self.groups):
            if index != self.active_group and group.get("kind") == kind:
                self.target.addItem(group.get("name", f"Group {index + 1}"), index)

    def _refresh(self):
        areas = self._group().get("areas", [])
        self.table.setRowCount(len(areas))
        for row, area in enumerate(areas):
            for column, value in enumerate(area[:4]):
                item = QTableWidgetItem(f"{float(value):.4f}")
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, column, item)
        if areas:
            self.table.selectRow(len(areas) - 1)

    def _add(self):
        x1, y1, x2, y2 = [control.value() for control in self.geometry]
        rect = [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
        if rect[2] <= 0 or rect[3] <= 0:
            QMessageBox.warning(self, "Edit Page Break", "Start and end points must define an area.")
            return
        bx, by, bw, bh = self.search_area
        if rect[0] < bx or rect[1] < by or rect[0] + rect[2] > bx + bw or rect[1] + rect[3] > by + bh:
            QMessageBox.warning(self, "Edit Page Break", "Page Break must remain inside the ACA search area.")
            return
        self._group().setdefault("areas", []).append(rect)
        self.redo_stack.clear()
        self._refresh()

    def _undo(self):
        areas = self._group().setdefault("areas", [])
        if areas:
            self.redo_stack.append(areas.pop())
            self._refresh()

    def _redo(self):
        if self.redo_stack:
            self._group().setdefault("areas", []).append(self.redo_stack.pop())
            self._refresh()

    def _repeat(self):
        try:
            self._group()["areas"] = repeat_page_break(self._group().get("areas", []), self.search_area)
        except ValueError as exc:
            QMessageBox.warning(self, "Repeat Page Break", str(exc))
            return
        self.redo_stack.clear()
        self._refresh()

    def _move(self):
        row = self.table.currentRow()
        try:
            self.groups, target = move_page_break(
                self.groups,
                self.active_group,
                row,
                self.target.currentData(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Move Page Break", str(exc))
            return
        self.active_group = target
        self.redo_stack.clear()
        self._load_targets()
        self._refresh()

    def _finish(self):
        self.result_groups = deepcopy(self.groups)
        self.accept()


class PageBreakSortingDialog(QDialog):
    def __init__(self, groups=None, indexes=None, parent=None):
        super().__init__(parent)
        self.source_groups = groups or []
        self.indexes = list(indexes or [])
        self.setWindowTitle("Page Break Sorting")
        self.resize(560, 390)
        layout = QGridLayout(self)
        layout.addWidget(QLabel("Size Separation Between Page Breaks (um)"), 0, 0)
        self.separation = QDoubleSpinBox()
        self.separation.setRange(0.0, 10000.0)
        self.separation.setDecimals(2)
        self.separation.setValue(2.0)
        layout.addWidget(self.separation, 0, 1)
        self.assignment_table = QTableWidget(len(self.indexes), 2)
        self.assignment_table.setHorizontalHeaderLabels(["Page Break Group", "Group Number"])
        self.assignment_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for row, index in enumerate(self.indexes):
            group = self.source_groups[index]
            name = QTableWidgetItem(str(group.get("name") or f"Page Break {index + 1}"))
            name.setFlags(name.flags() & ~Qt.ItemIsEditable)
            self.assignment_table.setItem(row, 0, name)
            number = QSpinBox()
            number.setRange(1, 999)
            number.setValue(row + 1)
            self.assignment_table.setCellWidget(row, 1, number)
        layout.addWidget(self.assignment_table, 1, 0, 1, 2)
        self.combine_groups = QCheckBox("Combine Groups with the same Group Number")
        layout.addWidget(self.combine_groups, 2, 0, 1, 2)
        update = QPushButton("Update")
        update.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(update, 3, 0)
        layout.addWidget(cancel, 3, 1)

    def group_numbers(self):
        return {
            index: self.assignment_table.cellWidget(row, 1).value()
            for row, index in enumerate(self.indexes)
        }


class CareAreaCoverageDialog(QDialog):
    def __init__(self, report, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Area Defined in Each CAG Report")
        self.resize(620, 420)
        layout = QVBoxLayout(self)
        table = QTableWidget(len(report), 3)
        table.setHorizontalHeaderLabels(
            ["Care Area Group", "Defined Area (%)", "Inspected Area (%)"]
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for row, record in enumerate(report):
            table.setItem(row, 0, QTableWidgetItem(record["name"]))
            table.setItem(row, 1, QTableWidgetItem(f"{record['defined_percent']:.3f}"))
            table.setItem(row, 2, QTableWidgetItem(f"{record['inspected_percent']:.3f}"))
        layout.addWidget(table)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignRight)


class CareAreaOptionsDialog(QDialog):
    def __init__(self, state, parent=None, *, section=None):
        super().__init__(parent)
        self.setWindowTitle(section or "Care Area Options")
        if section:
            self.resize(390, 145)
        else:
            self.resize(560, 540)
        layout = QGridLayout(self)
        self.die_x = QSpinBox()
        self.die_x.setRange(-999, 999)
        self.die_x.setValue(int(state.get("selected_die", [0, 0])[0]))
        self.die_y = QSpinBox()
        self.die_y.setRange(-999, 999)
        self.die_y.setValue(int(state.get("selected_die", [0, 0])[1]))
        self.border_x = QDoubleSpinBox()
        self.border_x.setRange(0.0, 1000.0)
        self.border_x.setValue(float(state.get("border", {}).get("x", 2.0)))
        self.border_y = QDoubleSpinBox()
        self.border_y.setRange(0.0, 1000.0)
        self.border_y.setValue(float(state.get("border", {}).get("y", 2.0)))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(int(state.get("die_image_opacity", 100)))
        rows = [
            ("Selected Die X:", self.die_x),
            ("Selected Die Y:", self.die_y),
            ("Care Area Border X (um):", self.border_x),
            ("Care Area Border Y (um):", self.border_y),
            ("MacroView opacity:", self.opacity),
        ]
        for row, (label, control) in enumerate(rows):
            if section and row not in (2, 3):
                continue
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(ok, 8, 0)
        layout.addWidget(cancel, 8, 1)
        if section:
            return
        self.always_default = QCheckBox("Always Use Default Order")
        self.always_default.setChecked(
            bool(state.get("always_use_default_expansion_order", True))
        )
        layout.addWidget(self.always_default, 5, 0, 1, 2)
        self.order_table = QTableWidget(0, 1)
        self.order_table.setHorizontalHeaderLabels(
            ["Expansion Order (least to most sensitive)"]
        )
        self.order_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        order = state.get("expansion_order") or [
            item["name"] for item in state.get("thresholds", [])
        ]
        self.order_table.setRowCount(len(order))
        for row, name in enumerate(order):
            self.order_table.setItem(row, 0, QTableWidgetItem(name))
        layout.addWidget(self.order_table, 6, 0, 1, 2)
        order_buttons = QHBoxLayout()
        self.move_up = QPushButton("Move Up")
        self.move_down = QPushButton("Move Down")
        default = QPushButton("Default Order")
        self.move_up.clicked.connect(lambda: self._move_order(-1))
        self.move_down.clicked.connect(lambda: self._move_order(1))
        default.clicked.connect(
            lambda: self._set_order([item["name"] for item in state.get("thresholds", [])])
        )
        for button in (self.move_up, self.move_down, default):
            order_buttons.addWidget(button)
        layout.addLayout(order_buttons, 7, 0, 1, 2)
        self.always_default.toggled.connect(self._toggle_order)
        self._toggle_order(self.always_default.isChecked())

    def expansion_order(self):
        return [
            self.order_table.item(row, 0).text()
            for row in range(self.order_table.rowCount())
        ]

    def _toggle_order(self, checked):
        self.order_table.setEnabled(not checked)
        self.move_up.setEnabled(not checked)
        self.move_down.setEnabled(not checked)

    def _set_order(self, names):
        self.order_table.setRowCount(len(names))
        for row, name in enumerate(names):
            self.order_table.setItem(row, 0, QTableWidgetItem(name))

    def _move_order(self, offset):
        row = self.order_table.currentRow()
        target = row + offset
        if row < 0 or target < 0 or target >= self.order_table.rowCount():
            return
        names = self.expansion_order()
        names[row], names[target] = names[target], names[row]
        self._set_order(names)
        self.order_table.selectRow(target)

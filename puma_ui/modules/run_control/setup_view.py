from __future__ import annotations

from math import hypot

from ...display_colors import display_colors
from ...qt_compat import (
    QAbstractItemView,
    QColor,
    QDialog,
    QFrame,
    QIcon,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...widgets import ClassicButton, SubmenuButtonRow
from ..die_grid import InspectionGrid
from ..inspection_tests.sample_plan import (
    edge_boundary_fraction, normalized_sample_plan, paint_inspection_grid, paint_sample_grid,
)
from .models import default_slot_wafer_id


class SetupRunWaferCanvas(QWidget):
    """Wafer map drawn from the current scan's layout and sample plan."""

    GRID = 31
    WAFER_BG = "#7d7d7d"
    DIE_COLOR = "#d0d0d0"
    DIE_SCALE = 0.90

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunCanvas")
        self.setMinimumSize(360, 360)
        self._cached_size = (0, 0)
        self._cache = QPixmap()
        self.sample_plan = normalized_sample_plan(None)
        self._plan_signature = None
        self.inspection_grid = None
        self._fiducial = (180, "notch")
        self._scan_swath = 0
        self._scan_abort = False
        self._scan_defects = []
        self._snapped_key = None
        self._snapped_points = []

    def set_sample_plan(self, state):
        if isinstance(state, dict) and state is getattr(self, "_plan_source", None):
            return
        plan = normalized_sample_plan(state if isinstance(state, dict) else None)
        signature = (
            plan.get("inspection_type"), plan.get("partial_die_edge_exclusion_um"),
            plan.get("inner_die_edge_exclusion_um"), plan.get("_wafer_map"), plan.get("edge_exclusion_configured"),
            tuple(sorted((plan.get("overrides") or {}).items())),
            bool(plan.get("edge_exclusion_enabled")),
            str(plan.get("edge_exclusion_method") or ""),
            float(plan.get("edge_exclusion_value") or 0),
            int(plan.get("grid_pitch") or 1),
            int(plan.get("grid_offset") or 0),
            tuple(sorted((plan.get("colors") or {}).items())),
        )
        self._plan_source = state if isinstance(state, dict) else None
        if signature == self._plan_signature:
            return
        self.sample_plan = plan
        layout = plan.get("_wafer_map") or {}
        use_map = (layout.get("die_pitch_width") and layout.get("die_pitch_height")
                   or plan.get("inspection_type") in ("Partial Die", "Inner Die"))
        self.inspection_grid = InspectionGrid(plan, layout) if use_map else None
        self._plan_signature = signature
        self._cached_size = (0, 0)
        self.update()

    def set_wafer_fiducial(self, orientation=180, mark="notch"):
        """Place the notch or flat at the recipe orientation. 0 is up, 180 is down."""
        try:
            orientation = int(orientation) % 360
        except (TypeError, ValueError):
            orientation = 180
        if orientation not in (0, 90, 180, 270):
            orientation = 180
        text = str(mark or "notch").lower()
        kind = "flat" if "flat" in text else "notch"
        if (orientation, kind) == self._fiducial:
            return
        self._fiducial = (orientation, kind)
        self._cached_size = (0, 0)
        self.update()

    def set_scan(self, swath, defects=None, *, aborting=False):
        """Show the current swath line and defects already passed by the scan."""
        try:
            swath = int(swath or 0)
        except (TypeError, ValueError):
            swath = 0
        points = []
        for point in defects or []:
            try:
                points.append((float(point[0]), float(point[1])))
            except (TypeError, ValueError, IndexError):
                continue
        if swath == self._scan_swath and points == self._scan_defects and self._scan_abort == aborting:
            return
        self._scan_abort = aborting
        if points != self._scan_defects:
            self._snapped_key = None
        self._scan_swath = swath
        self._scan_defects = points
        self.update()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        self._cached_size = (0, 0)
        super().resizeEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        colors = display_colors(self, "Run")
        size = (self.width(), self.height(), tuple(colors.items()), self._scan_swath if "Completed Die" in colors else 0)
        if self._cached_size != size or self._cache.isNull():
            self._cache = QPixmap(max(1, self.width()), max(1, self.height()))
            self._paint_map(QPainter(self._cache))
            self._cached_size = size
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, self._cache)
            if self._scan_swath:
                self._draw_scan(painter)
        finally:
            painter.end()

    def _paint_map(self, painter):
        try:
            self._draw_map(painter)
        finally:
            painter.end()

    def _draw_map(self, painter):
        plan = self.sample_plan
        colors = display_colors(self, "Run")
        background = QColor(self.WAFER_BG)
        painter.fillRect(self.rect(), background)
        side = min(self.width(), self.height()) - 26
        x0 = (self.width() - side) / 2
        y0 = (self.height() - side) / 2
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#c5c5c5"), 1))
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(int(x0), int(y0), int(side), int(side))
        painter.setRenderHint(QPainter.Antialiasing, False)
        if self.inspection_grid is not None:
            paint_sample_grid(painter, self.inspection_grid, x0, y0, side, run=True, palette=colors)
            if "Completed Die" in colors and self._scan_swath > 1:
                painter.save()
                painter.setClipRect(int(x0), int(y0), int(side), int(side * (self._scan_swath - 1) / self.GRID))
                paint_sample_grid(painter, self.inspection_grid, x0, y0, side, run=True,
                                  palette={"Valid Die": colors["Completed Die"]})
                painter.restore()
            self._paint_fiducial(painter, x0, y0, side, background)
            return
        die_side = side * self.DIE_SCALE
        die_x0 = x0 + (side - die_side) / 2
        die_y0 = y0 + (side - die_side) / 2
        cell = die_side / self.GRID
        center = (self.GRID - 1) / 2
        clip = QPainterPath()
        clip.addEllipse(x0, y0, side, side)
        painter.save()
        painter.setClipPath(clip)
        for row in range(self.GRID):
            for column in range(self.GRID):
                if hypot(column - center, row - center) > center - 0.35:
                    continue
                feature = "Completed Die" if "Completed Die" in colors and row + 1 < self._scan_swath else "Valid Die"
                painter.setBrush(QColor(colors.get(feature, self.DIE_COLOR)))
                painter.setPen(QPen(QColor("#ffffff"), 1))
                painter.drawRect(
                    int(die_x0 + column * cell),
                    int(die_y0 + row * cell),
                    max(1, int(cell - 1)),
                    max(1, int(cell - 1)),
                )
        paint_inspection_grid(painter, plan, die_x0, cell, self.GRID, y0, side)
        painter.restore()
        if plan.get("edge_exclusion_enabled"):
            fraction = edge_boundary_fraction(plan)
            inset = side * (1.0 - fraction) / 2
            painter.setPen(QPen(QColor("#ff3030"), 2, Qt.DotLine))
            painter.drawEllipse(
                int(x0 + inset),
                int(y0 + inset),
                int(side * fraction),
                int(side * fraction),
            )
        painter.setRenderHint(QPainter.Antialiasing, True)
        self._paint_fiducial(painter, x0, y0, side, background)

    def _paint_fiducial(self, painter, x0, y0, side, background):
        """Cut a notch or flat out of the white wafer so the gray surround shows through."""
        orientation, mark = self._fiducial
        direction = {0: (0.0, -1.0), 90: (1.0, 0.0), 180: (0.0, 1.0), 270: (-1.0, 0.0)}[orientation]
        dx, dy = direction
        px, py = -dy, dx
        radius = side / 2
        center_x = x0 + radius
        center_y = y0 + radius
        if mark == "flat":
            depth = side * 0.035
            half = (max(radius * radius - (radius - depth) ** 2, 0.0) ** 0.5) + 2
            inner = radius - depth
        else:
            depth = side * 0.04
            half = side * 0.055
            inner = radius - depth
        reach = radius + 4
        path = QPainterPath()
        if mark == "flat":
            path.moveTo(center_x + dx * inner + px * half, center_y + dy * inner + py * half)
            path.lineTo(center_x + dx * reach + px * half, center_y + dy * reach + py * half)
            path.lineTo(center_x + dx * reach - px * half, center_y + dy * reach - py * half)
            path.lineTo(center_x + dx * inner - px * half, center_y + dy * inner - py * half)
        else:
            path.moveTo(center_x + dx * reach + px * half, center_y + dy * reach + py * half)
            path.lineTo(center_x + dx * inner, center_y + dy * inner)
            path.lineTo(center_x + dx * reach - px * half, center_y + dy * reach - py * half)
        path.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(background)
        painter.drawPath(path)

    def _draw_scan(self, painter):
        side = min(self.width(), self.height()) - 26
        if side <= 4 or not self._scan_swath:
            return
        x0 = (self.width() - side) / 2
        y0 = (self.height() - side) / 2
        radius = side / 2
        center_x = x0 + radius
        center_y = y0 + radius
        fraction = (min(self.GRID, max(1, self._scan_swath)) - 0.5) / self.GRID
        line_y = y0 + fraction * side
        offset = line_y - center_y
        half_sq = radius * radius - offset * offset
        if half_sq > 0:
            half = half_sq ** 0.5
            feature = "Aborted Die" if self._scan_abort else "Current Die"
            painter.setPen(QPen(QColor(display_colors(self, "Run").get(feature, "#2f9a32")), 3))
            painter.drawLine(int(center_x - half), int(line_y), int(center_x + half), int(line_y))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1a4fbe"))
        for x_value, y_value in self.scan_marker_points():
            screen_x = center_x + x_value * radius
            screen_y = center_y - y_value * radius
            if screen_y > line_y:
                continue
            if hypot(screen_x - center_x, screen_y - center_y) > radius - 2:
                continue
            painter.drawRect(int(screen_x) - 2, int(screen_y) - 2, 5, 5)

    def scan_marker_points(self):
        """Place each mock defect on a die the sample plan will inspect."""
        signature = (self._plan_signature, tuple(self._scan_defects))
        if signature == self._snapped_key:
            return self._snapped_points
        if self.inspection_grid is not None:
            grid = self.inspection_grid
            self._snapped_key = signature
            self._snapped_points = [
                (x, y) for x, y in self._scan_defects
                if (point := grid.locate(x, y)) and grid.mode(*point[:2]) != "Do Not Inspect"
            ]
            return self._snapped_points
        if not self._die_index() or not self._scan_defects:
            self._snapped_key = signature
            self._snapped_points = []
            return []
        span = 2 * self.DIE_SCALE / self.GRID
        used = {}
        snapped = []
        for x_value, y_value in self._scan_defects:
            die = self._nearest_inspected_die(x_value, y_value)
            if die is None:
                continue
            die_x, die_y = die
            slot = used.get((die_x, die_y), 0)
            used[(die_x, die_y)] = slot + 1
            snapped.append((
                die_x + ((slot % 3) - 1) * span * 0.22,
                die_y + ((slot // 3) % 3 - 1) * span * 0.22,
            ))
        self._snapped_key = signature
        self._snapped_points = snapped
        return snapped

    def _die_index(self):
        """Map grid coordinates to inspected-die centers. Rebuilt only when the plan changes."""
        if getattr(self, "_die_index_key", None) == self._plan_signature and getattr(self, "_die_index_map", None) is not None:
            return self._die_index_map
        plan = self.sample_plan or {}
        overrides = plan.get("overrides") or {}
        center = (self.GRID - 1) / 2
        boundary = edge_boundary_fraction(plan) if plan.get("edge_exclusion_enabled") else None
        half_cell = (2 ** 0.5) * 0.5 / center
        mapping = {}
        for row in range(self.GRID):
            for column in range(self.GRID):
                if hypot(column - center, row - center) > center - 0.35:
                    continue
                key = f"{int(column - self.GRID // 2)},{int(row - self.GRID // 2)}"
                if overrides.get(key, "Primary Threshold") == "Do Not Inspect":
                    continue
                if boundary is not None and hypot(column - center, row - center) / center + half_cell >= boundary:
                    continue
                x_value = 2 * self.DIE_SCALE * ((column + 0.5) / self.GRID - 0.5)
                y_value = 2 * self.DIE_SCALE * (0.5 - (row + 0.5) / self.GRID)
                mapping[(column, row)] = (x_value, y_value)
        self._die_index_key = self._plan_signature
        self._die_index_map = mapping
        return mapping

    def _nearest_inspected_die(self, x_value, y_value):
        mapping = self._die_index()
        if not mapping:
            return None
        span = 2 * self.DIE_SCALE / self.GRID
        column = int(round((x_value / (2 * self.DIE_SCALE) + 0.5) * self.GRID - 0.5))
        row = int(round((0.5 - y_value / (2 * self.DIE_SCALE)) * self.GRID - 0.5))
        column = max(0, min(self.GRID - 1, column))
        row = max(0, min(self.GRID - 1, row))
        found = mapping.get((column, row))
        if found is not None:
            return found
        best = None
        best_distance = None
        for radius in range(1, self.GRID):
            ring_best = None
            ring_distance = None
            for column_offset in range(-radius, radius + 1):
                for row_offset in range(-radius, radius + 1):
                    if max(abs(column_offset), abs(row_offset)) != radius:
                        continue
                    point = mapping.get((column + column_offset, row + row_offset))
                    if point is None:
                        continue
                    distance = (point[0] - x_value) ** 2 + (point[1] - y_value) ** 2
                    if ring_distance is None or distance < ring_distance:
                        ring_distance = distance
                        ring_best = point
            if ring_best is not None and (best_distance is None or ring_distance < best_distance):
                best = ring_best
                best_distance = ring_distance
            if best is not None and best_distance <= ((radius + 1) * span) ** 2:
                return best
        return best


class SetupRunInfoPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunInfo")
        self.setFixedWidth(196)
        self.setStyleSheet(
            """
            QFrame#setupRunInfo { background: #e6e2d4; border-left: 1px solid #9a968c; }
            QLabel { background: transparent; color: #1c1c1c; }
            QGroupBox {
                background: #e6e2d4;
                border: 1px solid #8a8680;
                margin-top: 8px;
                font-weight: 600;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 3px; }
            QTableWidget { background: #f7f4ee; gridline-color: #b0ada4; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.cassette_value = self._kv(layout, "Cassette:")
        self.slot_value = self._kv(layout, "Slot:")
        self.wafer_value = self._kv(layout, "Wafer ID:")
        self.test_value = self._kv(layout, "Test ID:")
        self.total_tests_value = self._kv(layout, "Total Tests:")
        self.defect_table = self._value_table(["Lot", "Wafer", "Merged", "Test"])
        self.wafer_table = self._value_table(["Passed", "Failed", "Inspected", "Total"])
        layout.addWidget(self._group("Defects", self.defect_table))
        layout.addWidget(self._group("Wafers", self.wafer_table))
        legend = QVBoxLayout()
        legend.setContentsMargins(6, 4, 6, 6)
        legend.setSpacing(3)
        for color, shape, text in (
            ("#2f9a32", "bar", "Inspected Die"),
            ("#1a4fbe", "bar", "Swath Bar"),
            ("#1a4fbe", "square", "Unclassified Defect"),
            ("#2f9a32", "square", "Origin Die"),
            ("#6f8f90", "square", "Reticle"),
        ):
            legend.addWidget(self._legend_row(color, shape, text))
        legend_host = QWidget()
        legend_host.setLayout(legend)
        legend_box = self._group("Legend", legend_host)
        legend_box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        layout.addWidget(legend_box)
        layout.addStretch(1)

    def apply_context(self, recipe, runtime, summary=None):
        recipe = recipe or {}
        runtime = runtime or {}
        counts = summary or {}
        port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
        selected = runtime.get("selected_slots") or {}
        slot = runtime.get("wafer_source_slot")
        if slot in (None, ""):
            slot = selected.get(port, selected.get(str(port), ""))
        wafer_id = str((recipe.get("run_setup") or {}).get("wafer_id") or "") or default_slot_wafer_id(slot)
        tests = [
            test for test in recipe.get("tests", [])
            if isinstance(test, dict) and test.get("mode") != "No Test"
        ]
        self.cassette_value.setText(f"Port {port}")
        self.slot_value.setText("" if slot in (None, "") else str(slot))
        self.wafer_value.setText(wafer_id)
        if "test_index" in counts:
            test_index = counts.get("test_index")
            self.test_value.setText("" if test_index in (None, "") else str(test_index))
        else:
            self.test_value.setText("1" if tests else "")
        if counts.get("test_total") not in (None, ""):
            self.total_tests_value.setText(str(counts.get("test_total")))
        else:
            self.total_tests_value.setText(str(len(tests)))
        self._set_values(self.defect_table, [
            counts.get("lot", 0),
            counts.get("wafer", 0),
            counts.get("merged", 0),
            counts.get("test", 0),
        ])
        self._set_values(self.wafer_table, [
            counts.get("passed", 0),
            counts.get("failed", 0),
            counts.get("inspected", 0),
            counts.get("total", 1),
        ])

    def _kv(self, layout, label):
        row = QHBoxLayout()
        row.setSpacing(4)
        name = QLabel(label)
        name.setFixedWidth(78)
        value = QLabel("")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(name)
        row.addWidget(value, 1)
        layout.addLayout(row)
        return value

    def _value_table(self, labels):
        table = QTableWidget(len(labels), 2)
        table.horizontalHeader().setVisible(False)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setFocusPolicy(Qt.NoFocus)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_height = max(16, self.fontMetrics().height() + 4)
        table.verticalHeader().setDefaultSectionSize(row_height)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.horizontalHeader().setFixedHeight(0)
        for row, label in enumerate(labels):
            name = QTableWidgetItem(label)
            value = QTableWidgetItem("")
            value.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row, 0, name)
            table.setItem(row, 1, value)
            table.setRowHeight(row, row_height)
        table.setFixedHeight(table.frameWidth() * 2 + row_height * len(labels))
        return table

    def _set_values(self, table, values):
        for row, value in enumerate(values):
            item = table.item(row, 1)
            if item is None:
                item = QTableWidgetItem()
                table.setItem(row, 1, item)
            text = str(value)
            if item.text() != text:
                item.setText(text)
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def _group(self, title, body):
        box = QGroupBox(title)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(0)
        layout.addWidget(body)
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        return box

    def _legend_row(self, color, shape, text):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        swatch = QLabel()
        pixmap = QPixmap(18, 10)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        if shape == "bar":
            painter.drawRect(0, 3, 18, 4)
        else:
            painter.drawRect(4, 0, 10, 10)
        painter.end()
        swatch.setPixmap(pixmap)
        swatch.setFixedSize(18, 12)
        layout.addWidget(swatch)
        layout.addWidget(QLabel(text), 1)
        return row


def inspecting_swath(progress) -> int:
    """Swath number once wafer alignment has finished. Zero while still loading."""
    try:
        value = int(progress or 0)
    except (TypeError, ValueError):
        value = 0
    if value < 16:
        return 0
    return min(31, max(1, int(round(max(value - 16, 0) * 31 / 84)) or 1))


def inspecting_status_message(progress) -> str:
    """Operator Run Status text: loading first, then the current swath."""
    swath = inspecting_swath(progress)
    if not swath:
        return "Inspecting..."
    return f"Inspecting...Swath {swath} of 31."


class SetupRunStatusWindow(QDialog):
    """Small Run Status window shown during a single-wafer or queued inspection."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._closing_for_completion = False
        self.setWindowTitle("Run Status")
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setWindowModality(Qt.NonModal)
        self.setFixedSize(420, 112)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(12)
        self.message = QLabel("Ready.")
        self.message.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setFixedWidth(96)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setFixedWidth(96)
        buttons.addWidget(self.pause_button)
        buttons.addSpacing(18)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def apply_progress(self, message):
        self.message.setText(str(message or "Ready."))

    def closeEvent(self, event):  # noqa: N802 - Qt override
        parent = self.parent()
        active = getattr(parent, "active_run_dialog", None) if parent is not None else None
        if (
            active is not None
            and not getattr(active, "finished", True)
            and not self._closing_for_completion
        ):
            event.ignore()
            return
        super().closeEvent(event)


_LOT_SUMMARY_MARKS = {}


def lot_summary_mark(kind) -> QIcon:
    """Status mark used by the Lot Summary table and its legend."""
    cached = _LOT_SUMMARY_MARKS.get(kind)
    if cached is not None:
        return cached
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    if kind == "pass":
        painter.setPen(QPen(QColor("#1f8a1f"), 2))
        painter.drawLine(3, 8, 6, 12)
        painter.drawLine(6, 12, 13, 3)
    elif kind == "dropout":
        painter.setPen(QPen(QColor("#1f8a1f"), 2))
        painter.drawLine(2, 8, 5, 12)
        painter.drawLine(5, 12, 10, 4)
        painter.setPen(QPen(QColor("#1a4fbe"), 2))
        painter.drawLine(12, 3, 12, 9)
        painter.drawPoint(12, 12)
    elif kind == "fail":
        painter.setPen(QPen(QColor("#d31212"), 2))
        painter.drawLine(3, 3, 13, 13)
        painter.drawLine(13, 3, 3, 13)
    elif kind in ("prealigner", "scheduled", "inspecting"):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor({
            "prealigner": "#0b7a32",
            "scheduled": "#f2d000",
            "inspecting": "#8fd14f",
        }[kind]))
        painter.drawEllipse(2, 2, 12, 12)
    else:
        painter.setPen(QPen(QColor("#666666"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(2, 2, 12, 12)
    painter.end()
    icon = QIcon(pixmap)
    _LOT_SUMMARY_MARKS[kind] = icon
    return icon


class LotSummaryStatusLegendDialog(QDialog):
    """Legend for the marks shown beside each Lot Summary slot."""

    ROWS = (
        ("empty", "Wafer Not Scheduled For Run"),
        ("prealigner", "Wafer on PreAligner"),
        ("scheduled", "Wafer Scheduled For Run"),
        ("inspecting", "Lot/Wafer Being Inspected"),
        ("fail", "Lot/Wafer Inspection Failed"),
        ("pass", "Lot/Wafer Inspection Completed Successfully"),
        ("dropout", "Wafer Inspection Completed With DropOut Defects"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lot Summary Status Legend")
        self.setMinimumWidth(460)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        for kind, text in self.ROWS:
            row = QHBoxLayout()
            mark = QLabel()
            mark.setPixmap(lot_summary_mark(kind).pixmap(16, 16))
            mark.setFixedSize(20, 18)
            row.addWidget(mark)
            row.addWidget(QLabel(text), 1)
            root.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.setFixedWidth(90)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        buttons.addStretch(1)
        root.addLayout(buttons)


class SetupRunLotSummary(QDialog):
    """Lot Summary shown during and after a Setup Run inspection."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lot Summary")
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setWindowModality(Qt.NonModal)
        self.resize(640, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel("Carrier:"))
        self.carrier_value = QLabel("Port 1")
        header.addWidget(self.carrier_value)
        self.lot_name = QLabel("")
        self.lot_name.setAlignment(Qt.AlignCenter)
        header.addWidget(self.lot_name, 1)
        legend = QPushButton("Legend")
        legend.setFixedWidth(72)
        legend.clicked.connect(self._show_legend)
        header.addWidget(legend)
        root.addLayout(header)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(2)
        self.recipe_value = QLabel("")
        self.device_value = QLabel("")
        self.step_value = QLabel("")
        self.lot_value = QLabel("")
        for row, (label, value) in enumerate((
            ("Recipe:", self.recipe_value),
            ("Device ID:", self.device_value),
            ("Step ID:", self.step_value),
            ("Lot ID:", self.lot_value),
        )):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(value, row, 1)
        root.addLayout(form)
        self.time_value = QLabel("Time:  00:00:00")
        root.addWidget(self.time_value)
        self.area_value = QLabel("")
        self.tests_value = QLabel("")
        self.area_value.hide()
        self.tests_value.hide()
        root.addWidget(self.area_value)
        root.addWidget(self.tests_value)
        status_row = QHBoxLayout()
        self.status_mark = QLabel()
        self.status_mark.setFixedSize(28, 28)
        self.status_mark.setStyleSheet("background: #3cba3c; border-radius: 14px;")
        status_row.addWidget(self.status_mark)
        status_row.addWidget(QLabel("Slot:"))
        self.tally_value = QLabel("Pass/Fail/Left:  0 / 0 / 1")
        status_row.addWidget(self.tally_value, 1)
        root.addLayout(status_row)
        self.failure_note = QLabel("")
        self.failure_note.setWordWrap(True)
        self.failure_note.setStyleSheet("color: #9d1c1c;")
        root.addWidget(self.failure_note)
        self.slot_table = QTableWidget(25, 12)
        self.slot_table.verticalHeader().setVisible(False)
        self.slot_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.slot_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.slot_table.horizontalHeader().setStretchLastSection(True)
        self._standard_slot_headers()
        root.addWidget(self.slot_table, 1)

    def closeEvent(self, event):  # noqa: N802 - Qt override
        super().closeEvent(event)
        parent = self.parent()
        action = getattr(parent, "lot_summary_action", None) if parent is not None else None
        if action is not None and action.isChecked():
            action.blockSignals(True)
            action.setChecked(False)
            action.blockSignals(False)
        reopen = getattr(parent, "_lot_summary_closed", None) if parent is not None else None
        if callable(reopen):
            reopen()

    def _show_legend(self):
        dialog = LotSummaryStatusLegendDialog(self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _slot_mark(self, kind):
        return lot_summary_mark(kind)

    def _remembered(self, item, role, value):
        if item.data(role) == value:
            return True
        item.setData(role, value)
        return False

    def _apply_slot_mark(self, item, kind):
        if item is None or self._remembered(item, Qt.UserRole, kind):
            return
        item.setIcon(self._slot_mark(kind))

    def _apply_result_cell(self, cell, value, failed, reason):
        if cell is None:
            return
        if cell.text() != value:
            cell.setText(value)
        color = "#9d1c1c" if failed else "#000000"
        if self._remembered(cell, Qt.UserRole, color):
            return
        cell.setForeground(QColor(color))
        cell.setToolTip(reason if failed else "")

    def _slot_column_labels(self, test_names):
        return [
            "Slot No.",
            "Wafer ID",
            "Defects",
            "# Merged",
            "Density",
            "Area (cm²)",
            "# Def. Die",
            "% Def. Die",
            "# Tests",
            "Time",
            *[f"Def. {name}" for name in test_names],
        ]

    def _standard_slot_headers(self, test_names=None):
        labels = self._slot_column_labels(list(test_names or []))
        current = [
            self.slot_table.horizontalHeaderItem(column).text()
            if self.slot_table.horizontalHeaderItem(column) is not None else ""
            for column in range(self.slot_table.columnCount())
        ]
        if current == labels and self.slot_table.rowCount() == 25:
            return
        self.slot_table.setColumnCount(len(labels))
        self.slot_table.setHorizontalHeaderLabels(labels)
        if self.slot_table.rowCount() != 25:
            self.slot_table.setRowCount(25)
        for row, slot in enumerate(range(25, 0, -1)):
            slot_item = self.slot_table.item(row, 0) or QTableWidgetItem(str(slot))
            slot_item.setText(str(slot))
            slot_item.setIcon(self._slot_mark("empty"))
            self.slot_table.setItem(row, 0, slot_item)
            for column in range(1, len(labels)):
                if self.slot_table.item(row, column) is None:
                    self.slot_table.setItem(row, column, QTableWidgetItem(""))

    def apply_context(self, recipe, runtime, summary=None):
        table = self.slot_table
        table.setUpdatesEnabled(False)
        try:
            self._apply_lot_summary(recipe, runtime, summary)
        finally:
            table.setUpdatesEnabled(True)

    def _apply_lot_summary(self, recipe, runtime, summary=None):
        recipe = recipe or {}
        runtime = runtime or {}
        counts = summary or {}
        port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
        setup = recipe.get("run_setup") or {}
        recipe_name = str(recipe.get("inspection") or recipe.get("name") or "")
        device_id = str(recipe.get("device") or "")
        step_id = str(recipe.get("step") or "")
        lot_id = str(setup.get("lot_id") or counts.get("lot_id") or "")
        self.carrier_value.setText(f"Port {port}")
        self.lot_name.setText(lot_id or recipe_name)
        self.recipe_value.setText(recipe_name)
        self.device_value.setText(device_id)
        self.step_value.setText(step_id)
        self.lot_value.setText(lot_id)
        elapsed = str(counts.get("elapsed") or "00:00:00")
        self.time_value.setText(f"Time:  {elapsed}")
        repeats = counts.get("repeats")
        repeating = isinstance(repeats, list) and bool(repeats)
        self.area_value.setVisible(repeating)
        self.tests_value.setVisible(repeating)
        if repeating:
            self.area_value.setText(f"Area:  {counts.get('area', '')}")
            self.tests_value.setText(f"# Tests:  {counts.get('test_count', '')}")
            self._fill_repeat_rows(repeats)
        passed = int(counts.get("passed", 0))
        failed = int(counts.get("failed", 0))
        left = max(0, int(counts.get("total", 1)) - int(counts.get("inspected", 0)))
        self.tally_value.setText(f"Pass/Fail/Left:  {passed} / {failed} / {left}")
        wafer_failed = failed > 0 or str(counts.get("wafer_status") or "") == "Fail"
        header_kind = "fail" if wafer_failed else "pass"
        if getattr(self, "_header_mark", None) != header_kind:
            self._header_mark = header_kind
            self.status_mark.setPixmap(self._slot_mark(header_kind).pixmap(18, 18))
            self.status_mark.setStyleSheet("color: #d31212;" if wafer_failed else "color: #1f8a1f;")
        reason = str(counts.get("failure_reason") or "")
        if wafer_failed and not reason:
            reason = "Inspection run failed. Correct the problem and run the inspection again."
        self.failure_note.setText(reason if wafer_failed else "")
        slot = runtime.get("wafer_source_slot")
        selected = runtime.get("selected_slots") or {}
        if slot in (None, ""):
            slot = selected.get(port, selected.get(str(port), ""))
        wafer_id = str(setup.get("wafer_id") or "") or default_slot_wafer_id(slot)
        defects = counts.get("slot_defects", counts.get("wafer", ""))
        test_names = [str(name) for name in (counts.get("test_names") or setup.get("selected_tests") or [])]
        test_defects = list(counts.get("test_defects") or [])
        if repeating:
            return
        wafer_rows = {}
        for wafer in counts.get("wafers") or []:
            try:
                wafer_rows[int(wafer.get("slot"))] = wafer
            except (TypeError, ValueError):
                continue
        scheduled = set()
        for slot_number in counts.get("scheduled_slots") or []:
            try:
                scheduled.add(int(slot_number))
            except (TypeError, ValueError):
                continue
        try:
            active_slot = int(counts.get("active_slot"))
        except (TypeError, ValueError):
            active_slot = None
        self._standard_slot_headers(test_names)
        if wafer_rows:
            self._fill_standard_wafers(wafer_rows, scheduled, active_slot, reason, test_names)
            return
        for row in range(self.slot_table.rowCount()):
            item = self.slot_table.item(row, 0)
            current = item is not None and str(slot) != "" and item.text() == str(slot)
            values = [""] * (9 + len(test_names))
            if current:
                values = [
                    wafer_id,
                    "" if defects in ("", None) else str(defects),
                    str(counts.get("merged", 0)) if defects not in ("", None, 0, "0") else "",
                    str(counts.get("density", "")),
                    str(counts.get("area", "")),
                    str(counts.get("defective_die", "")),
                    str(counts.get("defective_die_percent", "")),
                    str(len(test_names)) if test_names else str(counts.get("test_count", "")),
                    str(counts.get("wafer_time") or counts.get("elapsed") or ""),
                    *[str(test_defects[index]) if index < len(test_defects) else "" for index in range(len(test_names))],
                ]
            if item is not None:
                if current and wafer_failed:
                    mark = "fail"
                elif current:
                    mark = "pass"
                elif active_slot is not None and item.text() == str(active_slot):
                    mark = "inspecting"
                elif item.text().isdigit() and int(item.text()) in scheduled:
                    mark = "scheduled"
                else:
                    mark = "empty"
                self._apply_slot_mark(item, mark)
            failed_row = bool(current and wafer_failed)
            for column, value in enumerate(values, start=1):
                self._apply_result_cell(
                    self.slot_table.item(row, column),
                    value,
                    failed_row,
                    reason or "Wafer failed",
                )

    def _fill_standard_wafers(self, wafer_rows, scheduled, active_slot, reason, test_names):
        for row in range(self.slot_table.rowCount()):
            item = self.slot_table.item(row, 0)
            if item is None or not item.text().isdigit():
                continue
            slot_number = int(item.text())
            wafer = wafer_rows.get(slot_number)
            values = [""] * (9 + len(test_names))
            if wafer:
                failed = not bool(wafer.get("passed", True))
                mark = "dropout" if wafer.get("dropout") and not failed else "fail" if failed else "pass"
                counts = list(wafer.get("test_defects") or [])
                wafer_id = str(wafer.get("wafer_id") or "") or default_slot_wafer_id(slot_number)
                values = [
                    wafer_id,
                    "" if wafer.get("defects") in ("", None) else str(wafer.get("defects")),
                    "" if wafer.get("merged") in ("", None) else str(wafer.get("merged")),
                    "" if wafer.get("density") in ("", None) else str(wafer.get("density")),
                    "" if wafer.get("area") in ("", None) else str(wafer.get("area")),
                    "" if wafer.get("defective_die") in ("", None) else str(wafer.get("defective_die")),
                    "" if wafer.get("defective_die_percent") in ("", None) else str(wafer.get("defective_die_percent")),
                    "" if wafer.get("tests") in ("", None) else str(wafer.get("tests")),
                    "" if wafer.get("time") in ("", None) else str(wafer.get("time")),
                    *["" if index >= len(counts) or counts[index] in ("", None) else str(counts[index]) for index in range(len(test_names))],
                ]
            elif active_slot == slot_number:
                mark = "inspecting"
                failed = False
            elif slot_number in scheduled:
                mark = "scheduled"
                failed = False
            else:
                mark = "empty"
                failed = False
            self._apply_slot_mark(item, mark)
            for column, value in enumerate(values, start=1):
                self._apply_result_cell(
                    self.slot_table.item(row, column),
                    value,
                    failed,
                    reason or "Wafer failed",
                )

    def _fill_repeat_rows(self, repeats):
        names = []
        for item in repeats:
            for name in item.get("test_names") or []:
                if name not in names:
                    names.append(name)
        if not names and repeats and repeats[0].get("test_defects"):
            names = [f"Test {index + 1}" for index in range(len(repeats[0].get("test_defects") or []))]
        self.slot_table.setColumnCount(8 + len(names))
        self.slot_table.setHorizontalHeaderLabels([
            "Slot No.",
            "Repeat",
            "Defects",
            "Density",
            "Time",
            "# Def. Die",
            "% Def. Die",
            "Area (cm²)",
            *[f"Def. {name}" for name in names],
        ])
        self.slot_table.setRowCount(len(repeats))
        for row, item in enumerate(repeats):
            passed = bool(item.get("passed", True))
            counts = list(item.get("test_defects") or [])
            values = [
                str(item.get("slot", "")),
                str(item.get("repeat", "")),
                str(item.get("defects", "")),
                str(item.get("density", "")),
                str(item.get("time", "")),
                str(item.get("defective_die", "")),
                str(item.get("defective_die_percent", "")),
                str(item.get("area", "")),
                *["" if index >= len(counts) else str(counts[index]) for index in range(len(names))],
            ]
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setIcon(self._slot_mark("pass" if passed else "fail"))
                if not passed:
                    cell.setForeground(QColor("#9d1c1c"))
                self.slot_table.setItem(row, column, cell)


class SetupRunPage(QWidget):
    def __init__(self, on_run, on_log, on_snapshot, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunPage")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.menu_panel = self._menu_column(on_run, on_log, on_snapshot)
        self.canvas = SetupRunWaferCanvas()
        self.info_panel = SetupRunInfoPanel()
        layout.addWidget(self.menu_panel)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.info_panel)

    def _menu_column(self, on_run, on_log, on_snapshot):
        panel = QFrame()
        panel.setObjectName("setupRunMenu")
        panel.setFixedWidth(148)
        panel.setStyleSheet(
            """
            QFrame#setupRunMenu {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 14, 6, 12)
        column.setSpacing(8)
        self.run_button = self._command("Run One\nWafer", on_run)
        self.log_button = self._command("View Current\nRun Log", on_log)
        self.snapshot_button = self._command("Snapshot\nReview", on_snapshot)
        column.addWidget(SubmenuButtonRow(self.run_button, False))
        column.addWidget(SubmenuButtonRow(self.log_button, False))
        column.addWidget(SubmenuButtonRow(self.snapshot_button, True))
        column.addStretch(1)
        return panel

    def _command(self, text, callback):
        button = ClassicButton(text)
        button.setFocusPolicy(Qt.NoFocus)
        button.clicked.connect(callback)
        return button


class RunCommandPage(QWidget):
    """Run workspace using the same map and side panel as Setup Run."""

    def __init__(self, on_queue, on_log, on_snapshot, parent=None):
        super().__init__(parent)
        self.setObjectName("runCommandPage")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.menu_panel = self._menu_column(on_queue, on_log, on_snapshot)
        self.canvas = SetupRunWaferCanvas()
        self.info_panel = SetupRunInfoPanel()
        layout.addWidget(self.menu_panel)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.info_panel)

    def _menu_column(self, on_queue, on_log, on_snapshot):
        panel = QFrame()
        panel.setObjectName("runCommandMenu")
        panel.setFixedWidth(148)
        panel.setStyleSheet(
            """
            QFrame#runCommandMenu {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 14, 6, 12)
        column.setSpacing(8)
        self.queue_button = ClassicButton("Inspection\nQueue")
        self.log_button = ClassicButton("View Run\nLog")
        self.snapshot_button = ClassicButton("Snapshot\nReview")
        self.snapshot_button.setEnabled(False)
        for button, callback in (
            (self.queue_button, on_queue),
            (self.log_button, on_log),
            (self.snapshot_button, on_snapshot),
        ):
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(callback)
        column.addWidget(SubmenuButtonRow(self.queue_button, False))
        column.addWidget(SubmenuButtonRow(self.log_button, False))
        column.addWidget(SubmenuButtonRow(self.snapshot_button, True))
        column.addStretch(1)
        return panel

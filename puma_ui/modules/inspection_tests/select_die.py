"""Reference die selection for Care Areas, in the current wafer's stage coordinates."""

from __future__ import annotations

import ctypes
import math
import sys

from ...qt_compat import (
    QColor, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QPainter, QPainterPath, QPen, QPixmap, QPointF, QPushButton,
    QRectF, Qt, QTimer, QVBoxLayout, QWidget,
)
from .. import stage_link
from ..die_grid import InspectionGrid
from ..klarf_output import orientation_degrees
from ..wafer_alignment.dialogs import alignment_stage_step, install_alignment_move_pad


def _joystick_direction():
    """Read only the primary Windows joystick's X/Y axes, with a central dead zone."""
    if sys.platform != "win32":
        return None
    # JOYINFOEX contains 13 DWORDs, starting with size, flags, X and Y.
    data = (ctypes.c_uint32 * 13)()
    data[0] = ctypes.sizeof(data)
    data[1] = 0x01 | 0x02  # JOY_RETURNX | JOY_RETURNY
    try:
        if ctypes.windll.winmm.joyGetPosEx(0, ctypes.byref(data)) != 0:
            return None
    except (OSError, AttributeError):
        return None
    return tuple(-1 if value < 16384 else 1 if value >= 49152 else 0 for value in data[2:4])


class StageJoystick(QTimer):
    """Nudge only the active view, after the joystick has returned to neutral."""
    def __init__(self, view, nudge):
        super().__init__(view)
        self.nudge = nudge
        self.timeout.connect(self.poll)

    def activate(self):
        self.ready = False
        if _joystick_direction() is not None:
            self.start(180)

    def poll(self):
        if not self.parent().isActiveWindow():
            self.ready = False
            return
        direction = _joystick_direction()
        if direction is None:
            self.stop()
        elif direction == (0, 0):
            self.ready = True
        elif self.ready:
            self.nudge(*direction)


def _mark(painter, point):
    painter.setPen(QPen(QColor("#d32c22"), 1.5))
    painter.drawLine(point - QPointF(10, 0), point + QPointF(10, 0))
    painter.drawLine(point - QPointF(0, 10), point + QPointF(0, 10))


def _outline(painter, rect, selected):
    painter.setPen(QPen(QColor("#00e7f5"), 2) if selected
                   else QPen(QColor("#171717"), 1.5, Qt.DotLine))
    painter.drawRect(rect)


class ReferenceDieMap(QWidget):
    def __init__(self, grid, orientation, on_pick):
        super().__init__()
        self.grid = grid
        self.orientation = orientation_degrees(orientation)
        self.on_pick = on_pick
        self.stage = QPointF()
        self.selected = None
        self.setMinimumSize(430, 380)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.setAccessibleName("Select Die wafer map")
        # Match Edit Map's physical boundary. Inspection sample plans may exclude
        # additional sites, but they do not change the wafer's valid die count.
        self.cells = set()
        for row in range(grid.rows):
            for col in range(grid.columns):
                if (col, row) in grid.invalid:
                    continue
                near, far = grid.distances(col, row)
                if far <= grid.radius or (grid.allowed and near < grid.radius):
                    self.cells.add((col, row))
        self._background = None

    def geometry_on_map(self):
        scale = (min(self.width(), self.height()) - 36) / self.grid.diameter
        return QPointF(self.width() / 2, self.height() / 2), scale

    def cell_rect(self, cell):
        center, scale = self.geometry_on_map()
        left, top = self.grid.corner(*cell)
        return QRectF(center.x() + left * scale, center.y() + top * scale,
                      self.grid.width * scale, self.grid.height * scale)

    def cell_at_stage(self, point):
        radius = self.grid.radius
        if math.hypot(point.x(), point.y()) > radius:
            return None
        col, row, _, _ = self.grid.recipe_position(point.x() / radius, -point.y() / radius)
        return (col, row) if (col, row) in self.cells else None

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        center, scale = self.geometry_on_map()
        pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        point = (pos - center) / scale
        cell = self.cell_at_stage(point)
        if cell is not None:
            corner = QPointF(*self.grid.corner(*cell))
            if not event.modifiers() & Qt.ShiftModifier and self.cell_at_stage(corner) == cell:
                point = corner
            self.on_pick(point)

    def _draw_wafer(self):
        ratio = self.devicePixelRatioF()
        image = QPixmap(self.size() * ratio)
        image.setDevicePixelRatio(ratio)
        image.fill(QColor("#818181"))
        painter = QPainter(image)
        try:
            center, scale = self.geometry_on_map()
            radius = self.grid.radius * scale
            wafer = QPainterPath()
            wafer.addEllipse(center, radius, radius)
            angle = math.radians(self.orientation)
            notch = QPainterPath()
            notch.addEllipse(center + QPointF(math.sin(angle), -math.cos(angle)) * radius, 4, 4)
            wafer = wafer.subtracted(notch)
            painter.fillPath(wafer, QColor("white"))
            painter.setClipPath(wafer)
            painter.setPen(QPen(QColor("#296463"), 0.8))
            painter.setBrush(QColor("#c3c5c5"))
            margin = min(0.9, min(self.grid.width, self.grid.height) * scale * .08)
            for cell in self.cells:
                painter.drawRect(self.cell_rect(cell).adjusted(margin, margin, -margin, -margin))
            painter.setClipping(False)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor("#252525"))
            painter.drawPath(wafer)
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        finally:
            painter.end()
        return image

    def resizeEvent(self, event):
        self._background = None
        super().resizeEvent(event)

    def paintEvent(self, event):
        if self._background is None or self._background.devicePixelRatio() != self.devicePixelRatioF():
            self._background = self._draw_wafer()
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, self._background)
            if self.selected is not None:
                _outline(painter, self.cell_rect(self.selected), True)
            origin = self.cell_rect(self.grid.origin)
            inset = min(2, origin.width() / 5, origin.height() / 5)
            _outline(painter, origin.adjusted(inset, inset, -inset, -inset), False)
            center, scale = self.geometry_on_map()
            _mark(painter, center + self.stage * scale)
        finally:
            painter.end()


class SelectDieDialog(QDialog):
    def __init__(self, state, wafer_map, orientation, parent=None, *, die_images=None):
        super().__init__(parent)
        # Both Care Areas and Light Training host this editor in a page stack.
        self.setWindowFlags(Qt.Widget)
        self.previous_stage = None
        self.setWindowTitle("Select Die")
        width, height = state["die_size_um"]
        self.grid = InspectionGrid({}, dict(wafer_map, die_pitch_width=width, die_pitch_height=height))
        self.old_die = tuple(state.get("selected_die") or (0, 0))
        self.selected_die = None
        self.die_images = die_images
        self.canvas = ReferenceDieMap(self.grid, orientation, self._move_stage)
        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        left.addWidget(self.canvas, 1)
        self.status = QLabel()
        self.status.setAlignment(Qt.AlignCenter)
        left.addWidget(self.status)
        buttons = QHBoxLayout()
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addStretch()
        for button in (self.ok, self.cancel_button):
            button.setMinimumWidth(96)
            buttons.addWidget(button)
        buttons.addStretch()
        left.addLayout(buttons)
        layout.addLayout(left, 1)
        side = QWidget()
        side.setFixedWidth(272)
        sidebar = QVBoxLayout(side)
        sidebar.setContentsMargins(0, 0, 0, 0)
        values = QGridLayout()
        self.old_field, self.new_field, self.total_field = QLineEdit(), QLineEdit(), QLineEdit()
        for i, (title, field) in enumerate((
            ("Old Selected Die", self.old_field), ("New Selected Die", self.new_field),
            ("Total Die on Wafer", self.total_field),
        )):
            field.setReadOnly(True)
            field.setAlignment(Qt.AlignCenter)
            field.setAccessibleName(title)
            values.addWidget(QLabel(title + ":"), i, 0)
            values.addWidget(field, i, 1)
        self.old_field.setText(self._label(self.old_die))
        self.total_field.setText(str(len(self.canvas.cells)))
        sidebar.addLayout(values)
        sidebar.addStretch()
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge)
        self.move_pad.step.insertItem(0, "1 die")
        self.move_pad.step.setCurrentIndex(0)
        sidebar.addWidget(self.move_pad, 0, Qt.AlignHCenter)
        sidebar.addStretch()
        sidebar.addWidget(self._legend())
        instructions = QGroupBox("Detailed Instructions")
        text = QLabel("Click a die to select it. Shift+click to position the stage precisely. "
                      "Use the joystick, arrow keys or Move Stage to adjust the crosshair.\n\n"
                      "Press OK to use the new die or Cancel to keep the previous die.")
        text.setWordWrap(True)
        QVBoxLayout(instructions).addWidget(text)
        sidebar.addWidget(instructions)
        sidebar.addStretch()
        layout.addWidget(side)
        ox, oy = self.grid.origin
        col, row = self.old_die
        cell = (ox + col, oy - row)
        point = QPointF(*self.grid.corner(*cell))
        if cell in self.canvas.cells and self.canvas.cell_at_stage(point) is None:
            # A partial die may have its upper-left corner outside the wafer.
            x, y = point.x(), point.y()
            point = QPointF(min(max(0, x), x + self.grid.width * .999999),
                            min(max(0, y), y + self.grid.height * .999999))
        self._follow_stage(point.x(), point.y())
        self.joystick_timer = StageJoystick(self, self._nudge)
        self.canvas.setFocus()

    @staticmethod
    def _label(die):
        return f"Col {die[0]}, Row {die[1]}" if die is not None else "—"

    @staticmethod
    def _legend():
        box = QGroupBox("Legend")
        layout = QGridLayout(box)
        for i, label in enumerate(("Stage Mark", "Valid Die", "Origin Die", "Selected Die")):
            swatch = QPixmap(22, 18)
            swatch.fill(QColor("#ffffff" if i == 0 else "#c3c5c5"))
            painter = QPainter(swatch)
            if i == 0:
                _mark(painter, QPointF(11, 9))
            elif i > 1:
                _outline(painter, QRectF(1, 1, 19, 15), i == 3)
            painter.end()
            icon = QLabel()
            icon.setPixmap(swatch)
            layout.addWidget(icon, i, 0)
            layout.addWidget(QLabel(label), i, 1)
        layout.setColumnStretch(1, 1)
        return box

    def showEvent(self, event):
        super().showEvent(event)
        self.previous_stage = stage_link.current_stage()
        stage_link.subscribe(self._follow_stage)
        self.joystick_timer.activate()
        if self.selected_die is not None:
            self._move_stage(self.canvas.stage)

    def hideEvent(self, event):
        self.joystick_timer.stop()
        stage_link.unsubscribe(self._follow_stage)
        if self.previous_stage is not None and self.result() != QDialog.Accepted:
            stage_link.publish(*self.previous_stage)
        self.previous_stage = None
        super().hideEvent(event)

    def _follow_stage(self, x, y):
        self.canvas.stage = QPointF(x, y)
        cell = self.canvas.cell_at_stage(self.canvas.stage)
        self.canvas.selected = cell
        self.selected_die = self.grid.indices(*cell) if cell is not None else None
        self.new_field.setText(self._label(self.selected_die))
        self.ok.setEnabled(cell is not None)
        self.status.setText("Select a new reference die" if cell is not None else
                            "Move to a valid die." if self.canvas.cells else "No valid die on this wafer.")
        if self.die_images and cell is not None and ",".join(map(str, self.selected_die)) not in self.die_images:
            self.ok.setEnabled(False)
            self.status.setText("No image for this die. Select a reference die with an image.")
        self.canvas.update()

    def _move_stage(self, point):
        stage_link.publish(point.x(), point.y(), force=True)

    def _nudge(self, dx, dy):
        step = self.move_pad.step.currentText()
        if step == "1 die":
            delta = QPointF(dx * self.grid.width, dy * self.grid.height)
        else:
            delta = QPointF(dx, dy) * alignment_stage_step(step)
        point = self.canvas.stage + delta
        if math.hypot(point.x(), point.y()) <= self.grid.radius:
            self._move_stage(point)

    def keyPressEvent(self, event):
        directions = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                      Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if event.key() in directions:
            self._nudge(*directions[event.key()])
            return
        super().keyPressEvent(event)

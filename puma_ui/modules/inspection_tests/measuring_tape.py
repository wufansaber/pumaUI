"""Physical dimensions and display of the Die View measuring tape."""
from __future__ import annotations

from dataclasses import dataclass
import math

from ...qt_compat import (
    QColor, QFrame, QHBoxLayout, QLabel, QPainter, QPen, QPixmap, QPointF,
    QRectF, QSizePolicy, Qt, QVBoxLayout,
)
from ..die_grid import InspectionGrid


def wafer_origin_um(state, wafer_map):
    """Top-left of the displayed die/wafer in the grid's Y-down coordinates."""
    w, h = state["die_size_um"]
    if state.get("coordinate_space") == "wafer":
        return -w / 2, -h / 2
    grid = InspectionGrid({}, dict(wafer_map, die_pitch_width=w, die_pitch_height=h))
    col, row = state.get("selected_die", (0, 0))
    return grid.corner(grid.origin[0] + col, grid.origin[1] - row)


@dataclass(frozen=True)
class TapeReading:
    first: tuple[float, float]
    second: tuple[float, float]
    width: float
    height: float
    distance: float
    angle: float

    @classmethod
    def measure(cls, start, end, state, wafer_map):
        w, h = state["die_size_um"]
        left, top = wafer_origin_um(state, wafer_map)
        # Canvas Y grows down. Wafer coordinates and polar angles use Y up.
        first = (left + start[0] * w, -top - start[1] * h)
        second = (left + end[0] * w, -top - end[1] * h)
        dx, dy = second[0] - first[0], second[1] - first[1]
        angle = math.degrees(math.atan2(dy, dx)) % 360
        return cls(first, second, abs(dx), abs(dy), math.hypot(dx, dy), angle)

    @property
    def area_text(self):
        area = self.width * self.height
        if area >= 1_000_000:
            return f"{area / 1_000_000:.3f} mm²"
        return f"{area:.2f} µm²"


def _anchor_icon(number):
    image = QPixmap(28, 32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#35332e"), 1.7))
    p.drawEllipse(13, 4, 5, 5)
    p.drawLine(15, 9, 15, 27)
    p.drawLine(10, 13, 20, 13)
    p.drawArc(4, 7, 22, 20, 180 * 16, 180 * 16)
    for x, step in ((4, 4), (26, -4)):
        p.drawLine(x, 17, x + step, 20)
        p.drawLine(x, 17, x - step // 2, 22)
    p.drawText(1, 11, str(number))
    p.end()
    return image


def _mouse_icon(action):
    image = QPixmap(18, 22)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#4a4945"), 1.2))
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(2, 1, 14, 20), 7, 7)
    if action == "move":
        p.drawLine(4, 11, 14, 11)
        p.drawLine(9, 5, 9, 17)
        for sign in (-1, 1):
            for side in (-1, 1):
                p.drawLine(9 + 5 * sign, 11, 9 + 3 * sign, 11 + 2 * side)
                p.drawLine(9, 11 + 6 * sign, 9 + 2 * side, 11 + 4 * sign)
    else:
        p.setBrush(QColor("#4099ed"))
        p.drawRoundedRect(QRectF(2 if action == "left" else 9, 2, 7, 8), 2, 2)
        p.drawLine(9, 1, 9, 10)
        p.drawLine(2, 10, 16, 10)
    p.end()
    return image


class TapeLegend(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("tapeLegend")
        self.setStyleSheet(
            "QFrame#tapeLegend { background: #d6d2ca; border: 1px solid #918e86; }"
            "QFrame#tapeLegend QLabel { background: transparent; color: #26241f; font-size: 11px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 3, 5, 4)
        layout.setSpacing(3)
        values = QHBoxLayout()
        values.setSpacing(4)
        layout.addLayout(values)
        self.fields = []
        for i in range(5):
            if i < 2:
                anchor = QLabel()
                anchor.setPixmap(_anchor_icon(i + 1))
                values.addWidget(anchor)
            field = QLabel()
            field.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            values.addWidget(field, 4 if i != 4 else 3)
            self.fields.append(field)
        hints = QFrame()
        hints.setObjectName("tapeHints")
        hints.setStyleSheet(
            "QFrame#tapeHints { border-top: 1px solid #a8a59e; }"
            "QFrame#tapeHints QLabel[keycap=true] { background: #faf9f5; "
            "border: 1px solid #918e86; border-radius: 3px; padding: 1px 3px; }"
        )
        row = QHBoxLayout(hints)
        row.setContentsMargins(0, 3, 0, 0)
        row.setSpacing(3)
        for key, mouse, label, tip in (
            ("Shift", "move", "Constrain move", "Shift + move: horizontal or vertical only"),
            ("", "right", "Pan", "Right drag: pan the view"),
            ("", "left", "Anchor", "Left click: anchor an endpoint"),
            ("Ctrl", "left", "Snap & anchor", "Ctrl + left click: snap to a point and anchor"),
            ("Space", "", "Clear", "Space: clear measurement and keep the tape active"),
        ):
            if row.count():
                row.addStretch()
            if key:
                cap = QLabel(key)
                cap.setProperty("keycap", True)
                cap.setToolTip(tip)
                row.addWidget(cap, 0, Qt.AlignVCenter)
            if mouse:
                icon = QLabel()
                icon.setPixmap(_mouse_icon(mouse))
                icon.setToolTip(tip)
                row.addWidget(icon)
            caption = QLabel(label)
            caption.setAccessibleName(tip)
            caption.setToolTip(tip)
            row.addWidget(caption)
        layout.addWidget(hints)
        self.set_reading(None)

    def set_reading(self, reading):
        texts = ["X: —\nY: —", "X: —\nY: —", "Width: —\nHeight: —", "Area: —\nDistance: —", "Angle: —\n"]
        if reading and reading.distance:
            texts = [
                f"X: {x:.1f} µm\nY: {y:.1f} µm" for x, y in (reading.first, reading.second)
            ] + [
                f"Width: {reading.width:.1f} µm\nHeight: {reading.height:.1f} µm",
                f"Area: {reading.area_text}\nDistance: {reading.distance:.1f} µm",
                f"Angle: {round(reading.angle, 1) % 360:.1f}°\n",
            ]
        elif reading:
            x, y = reading.first
            texts[0] = f"X: {x:.1f} µm\nY: {y:.1f} µm"
        for field, text in zip(self.fields, texts):
            field.setText(text)


def _draw_ruler(painter, start, end, distance):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if not distance or length < 1:
        return
    painter.save()
    painter.translate(*start)
    painter.rotate(math.degrees(math.atan2(dy, dx)))
    painter.setPen(QPen(QColor("#998a34"), 1))
    painter.setBrush(QColor("#fff58a"))
    painter.drawRect(QRectF(0, -9, length, 18))
    # Pick readable physical intervals, independent of the canvas aspect ratio.
    target = 72 * distance / length
    base = 10 ** math.floor(math.log10(target))
    major = next(n * base for n in (1, 2, 5, 10) if n * base >= target)
    step_px = major * length / distance / 10
    painter.setPen(QPen(QColor("#393622"), 1))
    for i in range(1, math.ceil(length / step_px)):
        x = i * step_px
        tick = 9 if i % 10 == 0 else 6 if i % 5 == 0 else 3
        painter.drawLine(QPointF(x, 9), QPointF(x, 9 - tick))
        if i % 10 == 0 and x < length - 22:
            painter.save()
            painter.translate(x, -2)
            if dx < 0:
                painter.rotate(180)
            painter.drawText(QRectF(-34, -7, 68, 14), Qt.AlignCenter, f"{i // 10 * major:g}")
            painter.restore()
    painter.restore()


def paint_tape(painter, bounds, start, end, reading):
    """Draw a ruler and non-overlapping dimension labels in viewport pixels."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    font = painter.font()
    font.setPixelSize(12)
    painter.setFont(font)
    x1, y1 = start
    x2, y2 = end
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    painter.setPen(QPen(QColor("#ff3030"), 1.5))
    painter.setBrush(Qt.NoBrush)
    if not reading.distance:
        painter.setBrush(QColor("#fff58a"))
        painter.drawEllipse(QPointF(x1, y1), 4, 4)
        painter.restore()
        return
    painter.drawRect(QRectF(left, top, right - left, bottom - top))
    _draw_ruler(painter, start, end, reading.distance)
    occupied = []

    def label(text, cx, cy):
        w = painter.fontMetrics().horizontalAdvance(text) + 12
        h = painter.fontMetrics().height() + 7
        x = min(bounds.width() - w - 3, max(3, cx - w / 2))
        y = min(bounds.height() - h - 3, max(3, cy - h / 2))
        for offset in (0, 1, -1, 2, -2, 3, -3):
            box = QRectF(x, y + offset * (h + 2), w, h)
            if not bounds.contains(box) or any(box.intersects(other) for other in occupied):
                continue
            occupied.append(box)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#ffb2b2"))
            painter.drawRoundedRect(box, 2, 2)
            painter.setPen(QColor("#241c19"))
            painter.drawText(box, Qt.AlignCenter, text)
            break

    if bounds.contains(QPointF(*end)):
        label(f"{reading.distance:.1f} µm", x2 + (53 if x2 >= x1 else -53), y2 + (18 if y2 >= y1 else -18))
    if reading.width and reading.height and bounds.intersects(QRectF(left, top, right - left, bottom - top)):
        center = (left + right) / 2
        label(f"{reading.width:.1f} µm", center, top - 18)
        label(f"{reading.height:.1f} µm", left - 50, (top + bottom) / 2)
        label(f"Area: {reading.area_text}", center, bottom + 28)
    painter.restore()

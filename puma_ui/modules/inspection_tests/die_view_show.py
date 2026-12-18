"""Die View display options and micron rulers."""
import math

from ...qt_compat import (
    QCheckBox, QColor, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
    QPainter, QPen, QPixmap, QSlider, Qt, QToolButton, QVBoxLayout, QWidgetAction,
)


def _symbol(name):
    pix = QPixmap(48, 48)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#57564d"), 1))
    if name == "rulers":
        p.fillRect(2, 2, 20, 6, Qt.white)
        p.fillRect(2, 2, 6, 20, Qt.white)
        for i in range(2, 23, 4):
            p.drawLine(i, 2, i, 5)
            p.drawLine(2, i, 5, i)
        p.drawText(8, 17, "µm")
    elif name == "tips":
        p.setBrush(QColor("#e1ecff"))
        p.setPen(QColor("#6284ab"))
        p.drawRoundedRect(2, 2, 20, 15, 3, 3)
        p.drawLine(6, 17, 6, 22)
        p.drawLine(6, 22, 12, 17)
    elif name == "die_image":
        p.fillRect(2, 2, 20, 20, Qt.white)
        for i in range(3, 22, 4):
            p.drawLine(2, i, 21, i)
            p.drawLine(i, 2, i, 22)
        p.fillRect(8, 8, 8, 8, Qt.black)
    elif name == "care_area":
        p.setBrush(QColor("#909000"))
        p.drawRect(2, 2, 20, 20)
    elif name == "defect":
        p.setBrush(Qt.white)
        p.setPen(QColor("#bec3cc"))
        p.drawEllipse(1, 1, 22, 22)
        for x, y in ((6, 6), (14, 6), (10, 10), (5, 13), (16, 13), (11, 16)):
            p.fillRect(x, y, 3, 3, QColor("#587fe8"))
    p.end()
    label = QLabel()
    label.setPixmap(pix)
    return label


def _check(action, text=None):
    box = QCheckBox(text or action.text())
    box.setAccessibleName(action.text())
    box.setChecked(action.isChecked())
    box.setEnabled(action.isEnabled())
    box.toggled.connect(action.setChecked)
    action.toggled.connect(box.setChecked)
    return box


class _OpacitySlider(QSlider):
    """Qt's stylesheet slider omits native tick marks on some platforms."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setPen(QColor("#a29f91"))
        for i in range(11):
            y = round(7 + i * (self.height() - 14) / 10)
            p.drawLine(self.width() - 8, y, self.width() - 4, y)
        p.end()


class DieViewShowMenu(QMenu):
    """Keep the menu open while comparing and adjusting overlapping layers."""

    def __init__(self, parent, options, layers, state, change_opacity):
        super().__init__(parent)
        self.panel = QFrame()
        self.panel.setObjectName("dieShowPanel")
        self.panel.setStyleSheet("""
            #dieShowPanel { background: #ede9d8; }
            #dieShowPanel QLabel, #dieShowPanel QCheckBox {
                background: transparent; border: none; color: #1d1c17;
            }
            #dieShowPanel :disabled { color: #85857c; }
            #dieShowPanel QToolButton {
                color: white; background: #ca4628; border: 2px solid white;
                border-radius: 4px; font-size: 18px; font-weight: bold;
            }
            #dieShowPanel QToolButton:hover { background: #f05f35; }
            #dieShowPanel QSlider::groove:vertical {
                width: 4px; background: white; border: 1px solid #aaa79b;
            }
            #dieShowPanel QSlider::handle:vertical {
                height: 12px; margin: 0 -9px; border: 1px solid #678563;
                border-left: 4px solid #45ad37; background: #fafbf7;
            }
            #dieShowPanel QSlider::handle:vertical:disabled {
                border-color: #afaeaa; background: #dfded8;
            }
        """)
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(10, 8, 8, 14)
        layout.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.checks = {}
        for row, (key, action) in enumerate(options):
            if key in ("rulers", "tips"):
                grid.addWidget(_symbol(key), row, 0)
            box = _check(action)
            self.checks[key] = box
            grid.addWidget(box, row, 1, Qt.AlignLeft)
        grid.setColumnStretch(1, 1)
        self.close_button = QToolButton()
        self.close_button.setText("×")
        self.close_button.setAccessibleName("Close Show menu")
        self.close_button.setFixedSize(26, 26)
        self.close_button.clicked.connect(self.close)
        grid.addWidget(self.close_button, 0, 2)
        layout.addLayout(grid)

        heading = QHBoxLayout()
        heading.addWidget(QLabel("Layers"))
        rule = QFrame()
        rule.setFrameShape(QFrame.HLine)
        heading.addWidget(rule, 1)
        layout.addLayout(heading)
        controls = QGridLayout()
        controls.setHorizontalSpacing(14)
        controls.setVerticalSpacing(10)
        self.sliders = {}
        for column, (key, title, action) in enumerate(layers):
            label = QHBoxLayout()
            label.setSpacing(5)
            label.addWidget(_symbol(key))
            label.addWidget(QLabel(title))
            controls.addLayout(label, 0, column, Qt.AlignCenter)
            box = _check(action, "Visible")
            self.checks[key] = box
            controls.addWidget(box, 1, column, Qt.AlignCenter)
            controls.addWidget(QLabel("Opacity:"), 2, column, Qt.AlignCenter)
            slider = _OpacitySlider(Qt.Vertical)
            slider.setAccessibleName(f"{title} opacity")
            slider.setRange(0, 100)
            slider.setValue(int(state.get(f"{key}_opacity", 100)))
            slider.setMinimumSize(44, 178)
            slider.setEnabled(box.isChecked() and box.isEnabled())
            box.toggled.connect(slider.setEnabled)
            slider.valueChanged.connect(lambda value, layer=key: change_opacity(value, layer))
            self.sliders[key] = slider
            controls.addWidget(slider, 3, column, Qt.AlignHCenter)
            controls.setColumnMinimumWidth(column, 92)
        controls.addWidget(QLabel("Opaque"), 3, 3, Qt.AlignTop)
        controls.addWidget(QLabel("Transparent"), 3, 3, Qt.AlignBottom)
        layout.addLayout(controls)
        panel_action = QWidgetAction(self)
        panel_action.setDefaultWidget(self.panel)
        self.addAction(panel_action)


def paint_rulers(painter, bounds, geometry, state, extent):
    """Anchor rulers at the viewport edges, using the same transform as the die."""
    left, top, width, height = geometry
    w, h = state["die_size_um"]
    wafer = state.get("coordinate_space") == "wafer"
    painter.save()
    painter.setClipping(False)
    painter.setPen(QColor("#35342c"))
    for vertical, start, span, size, length in (
        (False, left, width, w, bounds.width()),
        (True, top, height, h, bounds.height()),
    ):
        painter.save()
        if vertical:
            painter.translate(0, length)
            painter.rotate(-90)
            start = length - top - height
        painter.fillRect(0, 0, length, extent, QColor("#ede9d8"))
        painter.drawLine(0, extent - 1, length, extent - 1)
        # Keep major labels legible, even at maximum zoom.
        if size <= 0:
            painter.restore()
            continue
        scale = span / size
        target = max(60, painter.fontMetrics().horizontalAdvance(str(int(size))) + 22) / scale
        unit = 10 ** math.floor(math.log10(target))
        step = next(k * unit for k in (1, 2, 5, 10) if k * unit >= target)
        origin = start + (span / 2 if wafer else 0)
        spacing = scale * step / 5
        low, high = (0, length - extent) if vertical else (extent, length)
        first = math.ceil((max(low, start) - origin) / spacing)
        last = math.floor((min(high, start + span) - origin) / spacing)
        for tick in range(first, last + 1):
            x = round(origin + tick * spacing)
            major = tick % 5 == 0
            painter.drawLine(x, extent - (8 if major else 4), x, extent - 1)
            if major:
                label = f"{tick * step / 5:g}"
                if x + 2 + painter.fontMetrics().horizontalAdvance(label) < high:
                    painter.drawText(x + 2, extent - 7, label)
        painter.restore()
    painter.fillRect(0, 0, extent, extent, QColor("#dedaca"))
    painter.drawText(1, extent - 7, "µm")
    painter.restore()

"""Die selection shared by Light Level Training and its histogram."""

from collections import Counter
from math import hypot

from ...qt_compat import (
    QCheckBox, QColor, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QPainter, QPen, QPointF, QPushButton, QRadioButton,
    QRectF, Qt, QVBoxLayout, QWidget,
)
from ..die_grid import InspectionGrid
from ...photo_wafer import die_rect, photo
from ..reticle import reticle_dimensions


def sample_responses(dies, wafer_map):
    """Simulate a gradual change in reflectivity with position on the wafer.

    Count matching responses together so even a full wafer uses one image per
    channel. Both training and the histogram use the same site weights.
    """
    grid = InspectionGrid({}, wafer_map)
    responses = Counter()
    if (wafer_map or {}).get("photo_rect"):
        def brightness(x, y):
            patch = photo().copy(*die_rect(x, y)).scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            return patch.pixelColor(0, 0).green()
        reference = max(1, brightness(0, 0))
        return Counter(round(brightness(x, y) / reference, 3) for x, y in dies)
    for x, y in dies:
        left, top = grid.corner(grid.origin[0] + x, grid.origin[1] - y)
        u = (left + grid.width / 2) / grid.radius
        v = -(top + grid.height / 2) / grid.radius
        factor = 1 + .08 * (u * u + v * v) + .02 * u - .01 * v
        responses[round(factor, 3)] += 1
    return responses


class LightDieCanvas(QWidget):
    def __init__(self, selected, parent=None, *, wafer_map=None, settings=None):
        super().__init__(parent)
        layout = wafer_map or {}
        settings = settings or {}
        self.grid = grid = InspectionGrid({}, layout)
        self.cells = {grid.indices(c, r): (c, r) for c, r in grid.cells()}
        self.reticle = reticle_dimensions(layout)
        self.selected = {tuple(die) for die in selected if tuple(die) in self.cells}
        self.mode = "Toggle"
        reference = settings.get("reference_die")
        if reference is None and layout.get("reference_die"):
            reference = grid.indices(*layout["reference_die"])
        self.reference_die = tuple(reference or (0, 0))
        if self.reference_die not in self.cells:
            self.reference_die = min(self.cells, key=lambda d: hypot(*d), default=None)
        self.edge_exclusion_percent = settings.get("edge_percent", 0.0)
        self.undo_stack = []
        self.redo_stack = []
        self.on_change = lambda: None
        self.zoom = 1.0
        self.center = QPointF()
        self.drag = None
        self.setMinimumSize(340, 280)
        self.setCursor(Qt.CrossCursor)

    def _snapshot(self):
        return self.selected.copy(), self.reference_die, self.edge_exclusion_percent

    def _changed(self, before):
        if before == (self.selected, self.reference_die, self.edge_exclusion_percent):
            return
        self.undo_stack.append(before)
        self.redo_stack.clear()
        self.update()
        self.on_change()

    def _restore(self, source, destination):
        if source:
            destination.append(self._snapshot())
            self.selected, self.reference_die, self.edge_exclusion_percent = source.pop()
            self.update()
            self.on_change()

    def undo(self):
        self._restore(self.undo_stack, self.redo_stack)

    def redo(self):
        self._restore(self.redo_stack, self.undo_stack)

    def apply_selection(self, dies):
        before = self._snapshot()
        if self.mode == "Toggle":
            self.selected.symmetric_difference_update(dies)
        elif self.mode == "Add":
            self.selected.update(dies)
        elif self.mode == "Remove":
            self.selected.difference_update(dies)
        elif len(dies) == 1:
            self.reference_die = next(iter(dies))
        self._changed(before)

    def apply_all(self):
        self.apply_selection(self.cells.keys())

    def _inside(self, die):
        # Match Sample Plan: all four corners must be inside the boundary.
        boundary = self.grid.radius * (1 - self.edge_exclusion_percent / 100)
        return self.grid.distances(*self.cells[die])[1] <= boundary

    def set_boundary(self, percent):
        before = self._snapshot()
        self.edge_exclusion_percent = percent
        if percent:
            self.selected = {die for die in self.selected if self._inside(die)}
        self._changed(before)

    def apply_edge(self, outside):
        self.apply_selection({d for d in self.cells if self._inside(d) != outside})

    def _transform(self):
        scale = (min(self.width(), self.height()) - 24) * self.zoom / self.grid.diameter
        origin = QPointF(self.width() / 2, self.height() / 2) - self.center * scale
        return origin, scale

    def die_rect(self, die):
        origin, scale = self._transform()
        x, y = self.grid.corner(*self.cells[die])
        return QRectF(origin.x() + x * scale, origin.y() + y * scale,
                      self.grid.width * scale, self.grid.height * scale)

    def reset_zoom(self):
        self.zoom = 1.0
        self.center = QPointF()
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = QPointF(event.pos())
        self.drag = QRectF(point, point)
        self.zooming = bool(event.modifiers() & Qt.ShiftModifier)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.drag.setBottomRight(QPointF(event.pos()))
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is None or event.button() != Qt.LeftButton:
            return
        self.drag.setBottomRight(QPointF(event.pos()))
        rect = self.drag.normalized()
        self.drag = None
        self.update()
        origin, scale = self._transform()
        if self.zooming:
            if max(rect.width(), rect.height()) < 5:
                self.reset_zoom()
            elif min(rect.width(), rect.height()) >= 5:
                self.center = (rect.center() - origin) / scale
                self.zoom = min(40, self.zoom * min(self.width() / rect.width(),
                                                   self.height() / rect.height()))
            return
        if max(rect.width(), rect.height()) < 4 or self.mode == "Set Reference Die":
            point = (QPointF(event.pos()) - origin) / (scale * self.grid.radius)
            cell = self.grid.locate(point.x(), -point.y())
            if cell is not None:
                self.apply_selection({self.grid.indices(*cell[:2])})
        else:
            # A straight horizontal or vertical drag selects one row or column.
            rect = rect.adjusted(-.5, -.5, .5, .5)
            self.apply_selection({die for die in self.cells if rect.intersects(self.die_rect(die))})

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#808080"))
            origin, scale = self._transform()
            radius = self.grid.radius * scale
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor("#242424"), 1))
            painter.drawEllipse(origin, radius, radius)
            painter.setBrush(QColor("#808080"))
            painter.drawEllipse(origin + QPointF(0, radius), 3, 3)
            painter.setRenderHint(QPainter.Antialiasing, False)
            painter.setPen(Qt.NoPen)
            gap = min(2.0, scale * min(self.grid.width, self.grid.height) * .16)
            visible = QRectF(self.rect())
            for die, (col, row) in self.cells.items():
                x, y = self.grid.corner(col, row)
                rect = QRectF(origin.x() + x * scale, origin.y() + y * scale,
                              self.grid.width * scale, self.grid.height * scale)
                if not visible.intersects(rect):
                    continue
                color = "#00ebef" if die in self.selected else "#bfbfbf"
                painter.fillRect(rect.adjusted(gap, gap, -gap, -gap), QColor(color))
            painter.setBrush(Qt.NoBrush)
            if self.reference_die is not None:
                ref = self.die_rect(self.reference_die)
                cols, rows = self.reticle
                if (cols, rows) != (1, 1):
                    painter.setPen(QPen(QColor("#24565e"), 1))
                    painter.drawRect(QRectF(ref.left(), ref.bottom() - rows * ref.height(),
                                            cols * ref.width(), rows * ref.height()))
                painter.setPen(QPen(QColor("#ec16dc"), 1.5, Qt.DashLine))
                painter.drawRect(ref.adjusted(gap / 2, gap / 2, -gap / 2, -gap / 2))
            if self.edge_exclusion_percent:
                boundary = radius * (1 - self.edge_exclusion_percent / 100)
                painter.setPen(QPen(QColor("#303030"), 1.5, Qt.DashLine))
                painter.drawEllipse(origin, boundary, boundary)
            if self.drag is not None:
                painter.setPen(QPen(QColor("#173c83"), 1, Qt.DashLine))
                painter.setBrush(QColor(39, 103, 195, 45))
                painter.drawRect(self.drag.normalized())
            painter.setPen(QColor("#383838"))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        finally:
            painter.end()


class LightSamplePlanDialog(QDialog):
    def __init__(self, sample_dies, parent=None, test_name="Test 1", *, wafer_map=None, settings=None):
        super().__init__(parent)
        self.setWindowTitle("Light Level Sample Plan")
        self.resize(1120, 740)
        self.result_dies = None
        self.result_settings = None
        self.canvas = LightDieCanvas(sample_dies or [[0, 0]], wafer_map=wafer_map, settings=settings)
        layout = QGridLayout(self)
        layout.setContentsMargins(8, 5, 10, 5)
        layout.setColumnStretch(0, 1)
        layout.setRowStretch(0, 1)
        layout.addWidget(self.canvas, 0, 0)

        panel = QFrame()
        panel.setFixedWidth(282)
        panel.setStyleSheet(
            "QGroupBox { margin-top: 6px; padding-top: 9px; border: 1px solid #b9b6ab; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 7px; padding: 0 4px; color: #174eac; }"
        )
        controls = QVBoxLayout(panel)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(5)
        header = QHBoxLayout()
        header.addStretch()
        header.addWidget(QLabel("Current Test"))
        test = QLabel(test_name)
        test.setMinimumWidth(120)
        test.setStyleSheet("font-weight: bold; font-size: 14px; border: 1px inset #949187; padding: 4px;")
        header.addWidget(test)
        controls.addLayout(header)
        selection = QGroupBox("Selection Mode")
        modes = QVBoxLayout(selection)
        modes.setSpacing(4)
        self.mode_buttons = {}
        for mode, label in (("Toggle", "Toggle"), ("Add", "Add (To Light Training Group)"),
                            ("Remove", "Remove (From Light Training Group)"),
                            ("Set Reference Die", "Set Reference Die")):
            button = QRadioButton(label)
            button.setChecked(mode == "Toggle")
            button.toggled.connect(lambda checked, m=mode: self._set_mode(m) if checked else None)
            modes.addWidget(button, 0, Qt.AlignLeft)
            self.mode_buttons[mode] = button
        controls.addWidget(selection)
        self.all_die = QPushButton("Set All Die to Selection Mode")
        self.all_die.clicked.connect(self.canvas.apply_all)
        controls.addWidget(self.all_die, 0, Qt.AlignHCenter)

        self.edge_enabled = QCheckBox("Edge Exclusion")
        self.edge_enabled.setStyleSheet("color: #174eac;")
        controls.addWidget(self.edge_enabled)
        edge_group = QGroupBox("Distance from wafer edge")
        edge_layout = QGridLayout(edge_group)
        edge_layout.setVerticalSpacing(3)
        self.microns = QRadioButton("In microns")
        self.percent = QRadioButton("As % of radius")
        use_percent = (settings or {}).get("edge_unit") == "percent"
        self.microns.setChecked(not use_percent)
        self.percent.setChecked(use_percent)
        self.edge = QDoubleSpinBox()
        self.edge.setRange(0, self.canvas.grid.radius)
        self.edge.setSingleStep(100)
        self.edge_percent = QDoubleSpinBox()
        self.edge_percent.setRange(0, 100)
        self.edge_percent.setDecimals(4)
        self.edge_percent.setSingleStep(1)
        for row, (radio, field) in enumerate(((self.microns, self.edge), (self.percent, self.edge_percent))):
            edge_layout.addWidget(radio, row, 0, Qt.AlignLeft)
            edge_layout.addWidget(field, row, 1)
            field.valueChanged.connect(self._edge_edited)
        self.apply_edge_button = QPushButton("Apply")
        self.apply_edge_button.setToolTip("Remove selected die that cross or lie outside the boundary.")
        self.apply_edge_button.clicked.connect(self._apply_edge_exclusion)
        edge_layout.addWidget(self.apply_edge_button, 2, 1)
        controls.addWidget(edge_group)
        self.outside = QPushButton("Set Outside Die to Selection Mode")
        self.inside = QPushButton("Set Inside Die to Selection Mode")
        for outside, button in ((True, self.outside), (False, self.inside)):
            button.clicked.connect(lambda checked=False, outer=outside: self.canvas.apply_edge(outer))
            controls.addWidget(button)
        self.edge_enabled.toggled.connect(self._toggle_edge)
        self.percent.toggled.connect(self._edge_controls_changed)
        controls.addStretch()
        controls.addWidget(QLabel("Legend"), 0, Qt.AlignCenter)
        legend_frame = QFrame()
        legend_frame.setStyleSheet("QFrame#legend { background: white; border: 1px solid #989487; }")
        legend_frame.setObjectName("legend")
        legend = QGridLayout(legend_frame)
        legend.setContentsMargins(5, 6, 5, 6)
        legend.setSpacing(4)
        for i, (name, style) in enumerate((
            ("Light Training Die", "background: #00ebef; border: 1px solid #555;"),
            ("Reference Die", "background: #bfbfbf; border: 2px dashed #ec16dc;"),
            ("Reticle", "border: 2px solid #24565e;"),
            ("Edge Exclusion Boundary", "border: 1px dashed #303030; border-radius: 7px;"),
        )):
            mark = QLabel()
            mark.setFixedSize(14, 14)
            mark.setStyleSheet(style)
            col = 2 * (i % 2)
            legend.addWidget(mark, i // 2, col)
            legend.addWidget(QLabel(name), i // 2, col + 1)
        controls.addWidget(legend_frame)
        guidance = QLabel("For faster training, select a single row close to the wafer center.")
        guidance.setWordWrap(True)
        controls.addWidget(guidance)
        layout.addWidget(panel, 0, 1, 2, 1)

        footer = QVBoxLayout()
        footer.setSpacing(3)
        buttons = QHBoxLayout()
        self.undo_button = QPushButton("<< Undo")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo >>")
        self.redo_button.clicked.connect(self.canvas.redo)
        buttons.addWidget(self.undo_button)
        buttons.addWidget(self.redo_button)
        buttons.addStretch()
        for text, slot in (("Finish", self._finish), ("Cancel", self.reject)):
            button = QPushButton(text)
            button.setMinimumWidth(92)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch()
        footer.addLayout(buttons)
        self.instructions = QLabel()
        self.instructions.setAlignment(Qt.AlignCenter)
        footer.addWidget(self.instructions)
        count = QHBoxLayout()
        count.addStretch()
        count.addWidget(QLabel("Total Number of Die Selected for Light Training"))
        self.count = QLabel()
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.count.setFixedWidth(66)
        self.count.setStyleSheet("border: 1px inset #938f87; padding: 2px 5px;")
        count.addWidget(self.count)
        count.addStretch()
        footer.addLayout(count)
        layout.addLayout(footer, 1, 0)
        self.canvas.on_change = self._refresh_count
        self._shown_boundary = None
        self._refresh_count()

    def _set_mode(self, mode):
        self.canvas.mode = mode
        self._edge_controls_changed()

    def _refresh_count(self):
        self.count.setText(str(len(self.canvas.selected)))
        self.instructions.setText("Drag to select die. Shift + drag to zoom. Shift + click to fit the wafer.")
        self.undo_button.setEnabled(bool(self.canvas.undo_stack))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))
        percent = self.canvas.edge_exclusion_percent
        if self._shown_boundary == percent:
            return
        self._shown_boundary = percent
        for control, value in ((self.edge_enabled, percent > 0), (self.edge_percent, percent),
                               (self.edge, self.canvas.grid.radius * percent / 100)):
            control.blockSignals(True)
            if control is self.edge_enabled:
                control.setChecked(value)
            else:
                control.setValue(value)
            control.blockSignals(False)
        self._edge_controls_changed()

    def _toggle_edge(self, enabled):
        if not enabled:
            self.canvas.set_boundary(0)
        self._edge_controls_changed()

    def _edge_edited(self):
        radius = self.canvas.grid.radius
        if self.sender() is self.edge:
            control, value = self.edge_percent, 100 * self.edge.value() / radius
        else:
            control, value = self.edge, self.edge_percent.value() * radius / 100
        control.blockSignals(True)
        control.setValue(value)
        control.blockSignals(False)
        self._edge_controls_changed()

    def _edge_percent(self):
        if self.percent.isChecked():
            return self.edge_percent.value()
        return 100 * self.edge.value() / self.canvas.grid.radius

    def _edge_pending(self):
        return abs(self._edge_percent() - self.canvas.edge_exclusion_percent) >= .0001

    def _edge_controls_changed(self):
        enabled = self.edge_enabled.isChecked()
        for radio in (self.microns, self.percent):
            radio.setEnabled(enabled)
        self.edge.setEnabled(enabled and self.microns.isChecked())
        self.edge_percent.setEnabled(enabled and self.percent.isChecked())
        self.apply_edge_button.setEnabled(enabled)
        bulk = self.canvas.mode != "Set Reference Die"
        self.all_die.setEnabled(bulk)
        for button in (self.inside, self.outside):
            button.setEnabled(bulk and enabled and not self._edge_pending())

    def _apply_edge_exclusion(self):
        self.canvas.set_boundary(self._edge_percent())

    def _finish(self):
        if self.edge_enabled.isChecked() and self._edge_pending():
            self._apply_edge_exclusion()
        if not self.canvas.selected:
            self.instructions.setText("Select at least one training die.")
            return
        self.result_dies = [list(item) for item in sorted(self.canvas.selected)]
        self.result_settings = {
            "reference_die": list(self.canvas.reference_die),
            "edge_percent": self.canvas.edge_exclusion_percent,
            "edge_unit": "percent" if self.percent.isChecked() else "microns",
        }
        self.accept()


"""In-workspace NPCA design registration. Both maps use Y-down microns internally."""
from copy import deepcopy
import math
from pathlib import Path

from ...qt_compat import (
    QCheckBox, QColor, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPainter, QPen, QPointF,
    QPushButton, QRectF, QSplitter, Qt, QTransform, QVBoxLayout, QWidget,
)
from .. import stage_link
from ..design_based_binning.dialogs import (
    DesignRegistrationDialog, normalized_dbb_state, registration_site_count, validate_design_registration,
)
from ..die_grid import InspectionGrid
from ..wafer_alignment.dialogs import alignment_stage_step, install_alignment_move_pad
from .measuring_tape import wafer_origin_um
from .npca import LayoutPreview
from .select_die import ReferenceDieMap, StageJoystick, _mark

SITE_KEYS = ("rdf_sites", "low_mag_sites", "high_mag_sites")
SITE_LABELS = ("RDF", "Low Mag", "High Mag")
SITE_COLORS = ("#ffdc54", "#208620", "#2456df")


def alignment_transform(state, origin):
    """Fit the two point pairs, or use the known pitch / explicit offset strategy."""
    count = registration_site_count(state)
    if count == 2:
        r1, r2 = (QPointF(*p) for p in state["rdf_sites"][:2])
        w1, w2 = (QPointF(*p) for p in state["high_mag_sites"][:2])
        u, v = r2 - r1, w2 - w1
        norm = QPointF.dotProduct(u, u)
        if norm < 1e-12 or QPointF.dotProduct(v, v) < 1e-12:
            raise ValueError("Choose two distinct RDF and high-magnification sites.")
        a = QPointF.dotProduct(u, v) / norm
        b = (u.x() * v.y() - u.y() * v.x()) / norm
        return QTransform(
            a, b, -b, a, w1.x() - a*r1.x() + b*r1.y(), w1.y() - b*r1.x() - a*r1.y())
    transform = QTransform()
    if count == 1:
        transform.translate(*state["high_mag_sites"][0])
        transform.rotate(state["rotation"])
        width, height = state["die_size_um"]
        transform.scale(width / state["design_pitch_width_um"], height / state["design_pitch_height_um"])
        x, y = state["rdf_sites"][0]
        transform.translate(-x, -y)
    else:
        transform.translate(origin[0] + state["offset_x_um"], origin[1] + state["offset_y_um"])
        transform.rotate(state["rotation"])
        transform.scale(state["scale_x"], state["scale_y"])
    return transform


def _site(painter, pos, index, kind):
    painter.setPen(QPen(QColor(SITE_COLORS[kind]), 2))
    # Low and high magnification marks can refer to exactly the same point.
    radius = 8 if kind == 1 else 5
    painter.drawRect(QRectF(pos.x()-radius, pos.y()-radius, 2*radius, 2*radius))
    painter.drawText(pos + QPointF(10, 13 if kind == 1 else -5), str(index + 1))


class MapNavigation:
    """Zoom about the pointer and pan with the right mouse button or Pan tool."""
    def navigation(self, title):
        self.zoom = 1.0
        self.pan = QPointF()
        self.drag_at = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.setAccessibleName(title)
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(QLabel(title))
        self.pan_button = QPushButton("Pan")
        self.pan_button.setCheckable(True)
        self.pan_button.toggled.connect(lambda on: self.setCursor(Qt.OpenHandCursor if on else Qt.CrossCursor))
        row.addWidget(self.pan_button)
        self.percent = QComboBox()
        self.percent.addItems([f"{100 * 2**n}%" for n in range(10)])
        self.percent.activated.connect(lambda n: self.zoom_to(2**n))
        for text, action in (("−", lambda: self.zoom_to(self.zoom / 2)),
                             ("+", lambda: self.zoom_to(self.zoom * 2)), ("Fit", self.fit)):
            button = QPushButton(text)
            button.setFixedWidth(44 if text == "Fit" else 30)
            button.clicked.connect(action)
            row.addWidget(button)
            if text == "−":
                row.addWidget(self.percent)
        return row

    def fit(self):
        self.pan = QPointF()
        self.zoom_to(1)

    def zoom_to(self, value, focus=None):
        value = min(512, max(1, value))
        center = QPointF(self.width()/2, self.height()/2)
        offset = (focus if focus is not None else center) - center
        self.pan = offset + (self.pan - offset) * (value / self.zoom)
        self.zoom = value
        self.percent.setCurrentText(f"{int(value * 100)}%")
        self._background = None
        self.update()

    def wheelEvent(self, event):
        focus = event.position() if hasattr(event, "position") else event.posF()
        self.zoom_to(self.zoom * (2 if event.angleDelta().y() > 0 else .5), focus)

    def mousePressEvent(self, event):
        self.setFocus()
        pos = QPointF(event.pos())
        if event.button() == Qt.RightButton or self.pan_button.isChecked():
            self.drag_at = pos
            self.setCursor(Qt.ClosedHandCursor)
        elif event.button() == Qt.LeftButton:
            self.pick(pos)

    def mouseMoveEvent(self, event):
        if self.drag_at is not None:
            pos = QPointF(event.pos())
            self.pan += pos - self.drag_at
            self.drag_at = pos
            self._background = None
            self.update()

    def mouseReleaseEvent(self, event):
        self.drag_at = None
        self.setCursor(Qt.OpenHandCursor if self.pan_button.isChecked() else Qt.CrossCursor)


class DesignMap(MapNavigation, QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.point = QPointF()
        self.setMinimumSize(200, 180)

    def transform(self):
        width, height = self.page.size_um
        rotation = self.page.state["rotation"]
        w, h = (height, width) if rotation % 180 else (width, height)
        scale = min((self.width()-24)/w, (self.height()-24)/h) * self.zoom
        t = QTransform()
        t.translate(self.width()/2 + self.pan.x(), self.height()/2 + self.pan.y())
        t.rotate(rotation)
        t.scale(scale, scale)
        t.translate(-width/2, -height/2)
        return t

    def pick(self, pos):
        t = self.transform()
        point = t.inverted()[0].map(pos)
        if self.page.bounds.contains(point):
            if self.page.snap.isChecked():
                nearest = 9.0
                for _, rect in self.page.rectangles():
                    for corner in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                        delta = t.map(corner) - pos
                        distance = math.hypot(delta.x(), delta.y())
                        if distance < nearest:
                            point, nearest = corner, distance
            self.page.pick_design(point)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#050505"))
            t = self.transform()
            painter.fillRect(t.mapRect(self.page.bounds), QColor("#808080"))
            for color, rect in self.page.rectangles():
                box = t.mapRect(rect)
                painter.fillRect(box, color.darker(145))
                painter.setPen(QPen(color, 1))
                painter.drawRect(box)
            for i, point in enumerate(self.page.state["rdf_sites"]):
                _site(painter, t.map(QPointF(*point)), i, 0)
            _mark(painter, t.map(self.point))
        finally:
            painter.end()


class NPCARegistrationPage(QDialog):
    def __init__(self, care, record):
        super().__init__(care.pages)
        self.setWindowFlags(Qt.Widget)
        self.setWindowTitle("NPCA Design Registration")
        self.result_registration = None
        self.origin = wafer_origin_um(care.state, care.wafer_map)
        self.size_um = list(care.state["die_size_um"])
        self.bounds = QRectF(0, 0, *self.size_um)
        self.state = normalized_dbb_state(record.get("registration"))
        self.state.update(rdf_file=record["path"], inspection_layer=record["step"],
                          rdf_device=record["device"] or care.npca_device, die_size_um=self.size_um,
                          registered=False, registration_verified=False)
        self.state.setdefault("rotation", 0)
        self.groups = record["steps"][record["step"]]
        self.index = 0
        self.alignment = None
        self.design = DesignMap(self)
        grid = InspectionGrid({}, dict(care.wafer_map, die_pitch_width=self.size_um[0],
                                       die_pitch_height=self.size_um[1]))
        self.wafer = RegistrationWaferMap(self, grid, care.orientation)
        self.wafer.stage = QPointF(*stage_link.current_stage())
        self.previous_stage = None
        self.joystick = StageJoystick(self, self._nudge)
        root = QGridLayout(self)
        root.setContentsMargins(5, 5, 5, 5)
        root.setSpacing(5)
        self._sidebar(root)
        split = QSplitter(Qt.Horizontal)
        for canvas, title in ((self.design, "RDF"), (self.wafer, "Wafer")):
            pane = QWidget()
            layout = QVBoxLayout(pane)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            row = canvas.navigation(title)
            if canvas is self.design:
                row.addWidget(QLabel("Rotate"))
                self.rotation = QComboBox()
                self.rotation.addItems(["0", "90", "180", "270"])
                self.rotation.setCurrentText(str(self.state["rotation"]))
                self.rotation.currentTextChanged.connect(self._rotate)
                row.addWidget(self.rotation)
            else:
                self.overlay = QCheckBox("Overlay")
                self.overlay.toggled.connect(self._overlay_changed)
                row.addWidget(self.overlay)
            row.addStretch()
            layout.addLayout(row)
            layout.addWidget(canvas, 1)
            split.addWidget(pane)
        split.setSizes([560, 500])
        split.setChildrenCollapsible(False)
        root.addWidget(split, 0, 1)
        root.setRowStretch(0, 1)
        root.setColumnStretch(1, 1)
        self.readout = QLabel()
        self.readout.setTextFormat(Qt.PlainText)
        root.addWidget(self.readout, 1, 1)
        info = QHBoxLayout()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(46)
        self.message.setFrameShape(QFrame.StyledPanel)
        self.message.setMargin(4)
        info.addWidget(self.message, 1)
        legend = QGridLayout()
        for i, (title, color) in enumerate((("Current Position", "#d32c22"), ("Low Mag Site", SITE_COLORS[1]),
                                             ("High Mag Site", SITE_COLORS[2]), ("Design Reticle", "#df3629"))):
            row, col = divmod(i, 2)
            symbol = QLabel("+" if not i else "")
            symbol.setFixedSize(13, 13)
            symbol.setAlignment(Qt.AlignCenter)
            symbol.setStyleSheet(f"color: {color}; font-weight: bold;" if not i else f"border: 2px solid {color};")
            legend.addWidget(symbol, row, col*2)
            legend.addWidget(QLabel(title), row, col*2+1)
        info.addLayout(legend)
        root.addLayout(info, 2, 1)
        footer = QHBoxLayout()
        self.actions = {}
        for name, slot in (("<< Prev", lambda: self._go(self.index-1)), ("Mark Site >>", self._mark_site),
                           ("Advanced...", self._advanced), ("Align", self._align),
                           ("Next >>", lambda: self._go(self.index+1)), ("Lock", self._lock),
                           ("Verify", self._verify), ("Finish", self._finish), ("Cancel", self.reject)):
            button = QPushButton(name)
            button.setAutoDefault(False)
            button.setCheckable(name == "Lock")
            button.clicked.connect(slot)
            self.actions[name] = button
            footer.addWidget(button)
        root.addLayout(footer, 3, 0, 1, 2)
        self._go(0)

    def _sidebar(self, root):
        side = QWidget()
        side.setFixedWidth(157)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        preview = LayoutPreview(self.size_um)
        preview.groups = self.groups
        preview.setMinimumSize(110, 56)
        preview.setMaximumHeight(102)
        layout.addWidget(preview, 1)
        self.targets = QComboBox()
        self.targets.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.targets.addItem("Move To...")
        self.targets.addItems(list(self.groups))
        self.targets.activated.connect(self._target)
        layout.addWidget(self.targets)
        self.units = QComboBox()
        self.units.addItems(["Nanometer", "Micron"])
        self.units.currentIndexChanged.connect(self._readout)
        layout.addWidget(self.units)
        self.fields = []
        for axis in "XY":
            field = QDoubleSpinBox()
            field.setPrefix(axis + "  ")
            field.setDecimals(3)
            field.setKeyboardTracking(False)
            field.setAccessibleName("Design " + axis)
            self.fields.append(field)
            layout.addWidget(field)
        go = QPushButton("Go To")
        go.clicked.connect(self._goto)
        layout.addWidget(go)
        self.snap = QCheckBox("Snap to corner")
        self.snap.setChecked(True)
        layout.addWidget(self.snap)
        layout.addWidget(QLabel("Layers"))
        self.layers = QListWidget()
        self.layers.setMinimumHeight(46)
        for i, (name, group) in enumerate(self.groups.items()):
            item = QListWidgetItem(name)
            item.setCheckState(Qt.Checked)
            item.setToolTip("\n".join(f"{m['layout']} / {m['layer']}" for m in group.get("design_mappings", [])) or name)
            self.layers.addItem(item)
        self.layers.itemChanged.connect(self._layers_changed)
        layout.addWidget(self.layers, 2)
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge)
        layout.addWidget(self.move_pad, 0, Qt.AlignHCenter)
        root.addWidget(side, 0, 0, 3, 1)

    def rectangles(self):
        w, h = self.size_um
        for i, group in enumerate(self.groups.values()):
            if self.layers.item(i).checkState() != Qt.Checked:
                continue
            for x, y, width, height, *_ in group["areas"]:
                yield QColor.fromHsv((i * 83 + 54) % 360, 175, 215), QRectF(x*w, y*h, width*w, height*h)

    def _layers_changed(self):
        self.design.update()
        self.wafer.update()

    def _target(self, index):
        if not index:
            return
        areas = self.groups[self.targets.itemText(index)]["areas"]
        if not areas:
            self.message.setText("This CAG has no rectangle data in the design export.")
            return
        x, y, w, h = areas[0][:4]
        self.pick_design(QPointF((x+w/2)*self.size_um[0], (y+h/2)*self.size_um[1]))
        self._center(self.design, self.design.transform().map(self.design.point))

    @staticmethod
    def _center(canvas, point):
        canvas.pan += QPointF(canvas.width()/2, canvas.height()/2) - point
        canvas._background = None
        canvas.update()

    def _goto(self):
        divisor = 1000 if self.units.currentIndex() == 0 else 1
        self.pick_design(QPointF(*(field.value()/divisor for field in self.fields)))
        self._center(self.design, self.design.transform().map(self.design.point))

    def _readout(self):
        factor = 1000 if self.units.currentIndex() == 0 else 1
        unit = "nm" if factor == 1000 else "µm"
        x, y = self.design.point.x() * factor, self.design.point.y() * factor
        for field, span, value in zip(self.fields, self.size_um, (x, y)):
            field.setMaximum(span * factor)
            field.setValue(value)
        p = self.wafer.stage
        filename = Path(self.state["rdf_file"]).name
        self.readout.setText(f"RDF   X {x:.2f}   Y {y:.2f} {unit}     |     Wafer   X {p.x():.2f}   Y {p.y():.2f} µm"
                             f"     |     {self.state['strategy']}")
        self.readout.setToolTip(filename + " / " + self.state["inspection_layer"])

    def showEvent(self, event):
        super().showEvent(event)
        self.previous_stage = stage_link.current_stage()
        stage_link.subscribe(self._follow_stage)
        self.joystick.activate()
        self.pick_wafer(self.wafer.stage)

    def hideEvent(self, event):
        self.joystick.stop()
        stage_link.unsubscribe(self._follow_stage)
        if self.result_registration is None and self.previous_stage is not None:
            stage_link.publish(*self.previous_stage)
        self.previous_stage = None
        super().hideEvent(event)

    def _nudge(self, dx, dy):
        step = alignment_stage_step(self.move_pad.step.currentText())
        self.pick_wafer(self.wafer.stage + QPointF(dx, dy)*step)

    def pick_design(self, point):
        if self.actions["Lock"].isChecked():
            self.pick_wafer(self.alignment.map(point))
        else:
            self.design.point = point
            self._readout()
            self.design.update()

    def pick_wafer(self, point):
        if math.hypot(point.x(), point.y()) <= self.wafer.grid.radius:
            self._follow_stage(point.x(), point.y())
            if self.isVisible():
                stage_link.publish(point.x(), point.y(), origin=self._follow_stage)
        else:
            self.message.setText("Select a position inside the wafer.")

    def _follow_stage(self, x, y):
        self.wafer.stage = QPointF(x, y)
        if self.actions["Lock"].isChecked():
            self.design.point = self.alignment.inverted()[0].map(self.wafer.stage)
            self.design.update()
        self._readout()
        self.wafer.update()

    def _rotate(self, value):
        self.state["rotation"] = int(value)
        self.design.fit()
        self._invalidate()
        self._refresh()

    def _advanced(self):
        dialog = DesignRegistrationDialog(self.state, parent=self, advanced_only=True)
        if dialog.exec() == QDialog.Accepted:
            values = dialog.advanced_values()
            if any(self.state[k] != v for k, v in values.items()):
                self.state.update(values)
                for key in SITE_KEYS:
                    self.state[key] = []
                self._invalidate()
                self._go(0)

    def _invalidate(self):
        self.alignment = None
        self.state.update(registration_verified=False, registered=False)
        self.actions["Lock"].setChecked(False)
        self.overlay.setChecked(False)

    def _go(self, index):
        self.index = index
        site, kind = divmod(index, 3)
        if site < len(self.state["rdf_sites"]):
            self.design.point = QPointF(*self.state["rdf_sites"][site])
        points = self.state[SITE_KEYS[kind]]
        if kind and site < len(points):
            self.pick_wafer(QPointF(*points[site]))
        self._refresh()

    def _mark_site(self):
        site, kind = divmod(self.index, 3)
        point = self.wafer.stage if kind else self.design.point
        if kind and self.wafer.cell_at_stage(point) is None:
            self.message.setText("Select a position on a valid wafer die.")
            return
        if not kind and not self.bounds.contains(point):
            self.message.setText("Select a position inside the RDF.")
            return
        points = self.state[SITE_KEYS[kind]]
        value = [point.x(), point.y()]
        if site and value == list(points[0]):
            self.message.setText("Select a different second site.")
            return
        self._invalidate()
        points[site:site+1] = [value]
        self._go(min(self.index+1, 3*registration_site_count(self.state)-1))

    def _align(self):
        errors = validate_design_registration(dict(self.state, registration_verified=True))
        if errors:
            self.message.setText(errors[0])
            return
        try:
            self.alignment = alignment_transform(self.state, self.origin)
        except ValueError as error:
            self.message.setText(str(error))
            return
        self.wafer.frame_reticle(self.alignment.mapRect(self.bounds))
        self.overlay.setChecked(True)
        self._refresh()

    def _lock(self, checked):
        self.state["registration_verified"] = False
        if checked:
            self.overlay.setChecked(True)
            self._follow_stage(self.wafer.stage.x(), self.wafer.stage.y())
        self._refresh()

    def _overlay_changed(self):
        self.state["registration_verified"] = False
        self._refresh()

    def _verify(self):
        if not self.actions["Lock"].isChecked() or not self.overlay.isChecked():
            return
        errors = validate_design_registration(dict(self.state, registration_verified=True))
        if errors:
            self.message.setText(errors[0])
            return
        self.state["registration_verified"] = True
        self._refresh()

    def _finish(self):
        if not self.state["registration_verified"] or self.alignment is None:
            return
        t = self.alignment
        keys = ("rdf_file", "rdf_device", "inspection_layer", "die_size_um", "rotation",
                "kernel_size", "search_x_um", "search_y_um", "use_optics", "strategy",
                "design_pitch_width_um", "design_pitch_height_um", "offset_x_um", "offset_y_um",
                "scale_x", "scale_y", "registration_verified", *SITE_KEYS)
        self.result_registration = {k: deepcopy(self.state[k]) for k in keys}
        self.result_registration.update(registered=True, transform=[t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy()])
        self.accept()

    def _refresh(self):
        count = registration_site_count(self.state)
        site, kind = divmod(self.index, 3)
        ready = all(len(self.state[key]) >= count for key in SITE_KEYS)
        aligned = self.alignment is not None
        locked = self.actions["Lock"].isChecked()
        verified = self.state["registration_verified"]
        self.actions["<< Prev"].setEnabled(not locked and self.index > 0)
        self.actions["Next >>"].setEnabled(not locked and self.index+1 < count*3
                                           and site < len(self.state[SITE_KEYS[kind]]))
        self.actions["Mark Site >>"].setEnabled(not locked and bool(count))
        self.actions["Align"].setEnabled(ready and not aligned)
        self.actions["Lock"].setEnabled(aligned)
        self.actions["Verify"].setEnabled(locked and self.overlay.isChecked() and not verified)
        self.actions["Finish"].setEnabled(verified)
        self.overlay.setEnabled(aligned)
        self.rotation.setEnabled(not locked)
        if verified:
            text = "Registration verified. Click Finish to apply it to this NPCA."
        elif locked:
            text = "Check the corresponding sites with Overlay on, then click Verify."
        elif aligned:
            text = "Alignment calculated. Inspect the overlay and click Lock to link the crosshairs."
        elif not count:
            text = "Click Align to apply the design offsets and scales."
        else:
            target = "a unique feature on the design" if not kind else "the corresponding wafer position"
            text = f"Site {site+1} of {count} · {SITE_LABELS[kind]}   Select {target} and click Mark Site."
            if ready:
                text += " All sites marked. Click Align or revise a mark."
        self.message.setText(text)
        self._readout()
        self._layers_changed()


class RegistrationWaferMap(MapNavigation, ReferenceDieMap):
    def __init__(self, page, grid, orientation):
        super().__init__(grid, orientation, page.pick_wafer)
        self.page = page
        self.setMinimumSize(280, 200)

    def geometry_on_map(self):
        center, scale = super().geometry_on_map()
        return center + self.pan, scale * self.zoom

    def pick(self, pos):
        center, scale = self.geometry_on_map()
        self.on_pick((pos - center) / scale)

    def frame_reticle(self, rect):
        _, scale = super().geometry_on_map()
        ratio = min(self.width()/rect.width(), self.height()/rect.height()) * .8 / scale
        self.fit()
        self.zoom_to(2 ** math.floor(math.log2(ratio)))
        self.pan = -rect.center() * (scale * self.zoom)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            center, scale = self.geometry_on_map()
            if self.page.alignment is not None and self.page.overlay.isChecked():
                t = QTransform().translate(center.x(), center.y()).scale(scale, scale)
                painter.setWorldTransform(self.page.alignment * t)
                painter.setPen(QPen(QColor("#df3629"), 0))
                painter.drawRect(self.page.bounds)
                for color, rect in self.page.rectangles():
                    painter.setPen(QPen(color.darker(160), 0))
                    color.setAlpha(145)
                    painter.fillRect(rect, color)
                    painter.drawRect(rect)
                painter.resetTransform()
            for k in (1, 2):
                for i, point in enumerate(self.page.state[SITE_KEYS[k]]):
                    _site(painter, center + QPointF(*point)*scale, i, k)
            _mark(painter, center + self.stage*scale)
        finally:
            painter.end()

"""Two-site correction of a single NP Design Care Area in the existing Die View."""

from ...qt_compat import (
    QBrush, QColor, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPen,
    QPushButton, QRectF, QSize, Qt,
)


def design_rectangles(group, records):
    """Use the reference export when available, otherwise the original NPCA step."""
    step = group.get("inspection_step")
    for path in (group.get("registration_source"), group.get("npca_path")):
        record = next((item for item in records if item["path"] == path), None)
        if not record:
            continue
        steps = record["steps"]
        layers = steps.get(step) or steps.get(record.get("step"), {})
        areas = [area for layer in layers.values() for area in layer.get("areas", [])]
        if areas:
            return areas, path
    return [], ""


class NPCACorrectionPanel(QFrame):
    def __init__(self, canvas, group, records, offset_group, nudge):
        super().__init__()
        self.canvas = canvas
        self.group = group
        self.offset_group = offset_group
        self.design, path = design_rectangles(group, records)
        self.np_site = None
        self.preview = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._move_pad(nudge))
        box = QFrame()
        box.setObjectName("npCorrection")
        box.setMaximumWidth(600)
        row.addStretch()
        row.addWidget(box, 10)
        row.addStretch()
        self.setStyleSheet(
            "QFrame#npCorrection { background: #eae8e1; border: 1px solid #aaa69e; border-radius: 5px; }"
            "QLabel#heading { font-weight: bold; }"
        )
        layout = QGridLayout(box)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setVerticalSpacing(4)
        self.heading = QLabel()
        self.heading.setObjectName("heading")
        layout.addWidget(self.heading, 0, 0, 1, 3)
        self.instruction = QLabel()
        self.instruction.setWordWrap(True)
        layout.addWidget(self.instruction, 1, 0, 1, 3)
        self.back_button = QPushButton("Back")
        self.back_button.clicked.connect(self._back)
        self.mark_button = QPushButton()
        self.mark_button.clicked.connect(self._mark)
        self.done_button = QPushButton("Done")
        self.cancel_button = QPushButton("Cancel")
        for button in (self.back_button, self.mark_button, self.done_button, self.cancel_button):
            button.setMinimumSize(84, 28)
            button.setAutoDefault(False)
        layout.addWidget(self.back_button, 2, 0)
        layout.addWidget(self.mark_button, 2, 1)
        layout.setColumnStretch(2, 1)
        layout.addWidget(self.done_button, 0, 3, 2, 1)
        layout.addWidget(self.cancel_button, 2, 3)
        source = str(path).replace("\\", "/").split("/")[-1] if path else "Manual alignment · no design rectangles"
        self.rdf = QLabel("RDF Name: " + source)
        self.rdf.setTextFormat(Qt.PlainText)
        self.rdf.setToolTip(str(path))
        self.rdf.setWordWrap(True)
        self.rdf.setMinimumWidth(1)
        layout.addWidget(self.rdf, 3, 0, 1, 4)
        self._refresh()

    def _move_pad(self, nudge):
        from ..image_display.wafer_field import motion_arrow_icon

        pad = QFrame()
        grid = QGridLayout(pad)
        grid.setContentsMargins(2, 0, 2, 0)
        grid.setSpacing(2)
        grid.addWidget(QLabel("Move Stage"), 0, 0, 1, 3)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if not dx and not dy:
                    continue
                button = QPushButton()
                button.setFixedSize(26, 24)
                button.setStyleSheet("padding: 0; min-height: 22px;")
                button.setIcon(motion_arrow_icon(dx, dy))
                button.setIconSize(QSize(18, 18))
                button.setAccessibleName(f"Move stage X {dx}, Y {dy}")
                button.setAutoRepeat(True)
                button.clicked.connect(lambda checked=False, x=dx, y=dy: nudge(x, y))
                grid.addWidget(button, 2 + dy, 1 + dx)
        self.step = QComboBox()
        self.step.setAccessibleName("Correction stage step")
        for value in (0.1, 0.5, 1, 2, 5, 10, 50, 100, 500):
            self.step.addItem(f"{value} µm", value)
        self.step.setCurrentIndex(self.step.findData(2))
        grid.addWidget(self.step, 4, 0, 1, 3)
        return pad

    def _refresh(self):
        marked = self.np_site is not None
        ready = self.preview is not None
        step = 3 if ready else 2 if marked else 1
        self.heading.setText(f"Correct NP Design Care Area Registration    {step} / 3")
        self.back_button.setEnabled(marked)
        self.mark_button.setText("Mark Design Site" if marked else "Mark NPDCA Site")
        self.mark_button.setEnabled(not ready)
        self.done_button.setEnabled(ready)
        if ready:
            dx, dy = self.preview["npca_correction"]["offset_um"]
            text = (f"Verify alignment and press Done to apply.\n"
                    f"X {dx:+.3f} µm    Y {dy:+.3f} µm")
        elif marked and not self.design:
            text = "No design geometry available. Position the corresponding site manually."
        else:
            site = "the corresponding site in the design" if marked else "a site in the NP Design Care Area"
            text = f"Mark {site}.\nCtrl + left click snaps to the nearest corner."
        self.instruction.setText(text)
        self.canvas.update()

    def _mark(self):
        point = self.canvas.stage_position
        if point is None or self.preview is not None:
            return
        if self.np_site is None:
            width, height = self.canvas._view_size()
            if not any(x - 1 / width <= point[0] <= x + w + 1 / width
                       and y - 1 / height <= point[1] <= y + h + 1 / height
                       for x, y, w, h, *_ in self.group["areas"]):
                self.instruction.setText("Choose a site inside the selected NP Design Care Area.")
                return
            self.np_site = point
        else:
            delta = [(b - a) * size for a, b, size in zip(self.np_site, point, self.canvas.state["die_size_um"])]
            try:
                self.preview = self.offset_group([self.group], [0], *delta, self.canvas.state["die_size_um"])[0]
            except ValueError as error:
                self.instruction.setText(f"{error}. Choose another design site or go Back.")
                return
            self.preview["npca_correction"] = {
                "np_site": list(self.np_site), "design_site": list(point), "offset_um": delta,
            }
        self._refresh()

    def _back(self):
        if self.preview is not None:
            point = self.preview["npca_correction"]["design_site"]
            self.preview = None
        else:
            point = self.np_site
            self.np_site = None
        self.canvas.set_stage_position(*point)
        self._refresh()

    def nearest(self, point):
        areas = self.group["areas"] if self.np_site is None else self.design
        width, height = self.canvas._view_size()
        corners = ((u, v) for x, y, w, h, *_ in areas for u in (x, x + w) for v in (y, y + h))
        return min(corners, default=point, key=lambda p:
                   ((p[0] - point[0]) * width) ** 2 + ((p[1] - point[1]) * height) ** 2)

    def paint_overlay(self, painter):
        painter.save()
        left, top, width, height = self.canvas._view_geometry()
        painter.setClipRect(QRectF(left, top, width, height))

        viewport = QRectF(self.canvas.rect())

        def draw(areas, edge, fill, hatch):
            painter.setPen(QPen(QColor(edge), 1))
            brush = QBrush(QColor(edge), hatch)
            color = QColor(fill)
            for x, y, w, h, *_ in areas:
                rect = QRectF(left + x * width, top + y * height, w * width, h * height)
                if not rect.intersects(viewport):
                    continue
                painter.fillRect(rect, color)
                painter.fillRect(rect, brush)
                painter.drawRect(rect)

        painter.setBrush(Qt.NoBrush)
        if self.np_site is not None:
            draw(self.design, "#008d98", "#7024d9dd", Qt.BDiagPattern)
            draw((self.preview or self.group)["areas"], "#827207", "#60e4bd35", Qt.FDiagPattern)
            anchor = self.preview["npca_correction"]["design_site"] if self.preview else self.np_site
            x, y = map(round, self.canvas._to_view(*anchor))
            painter.setPen(QPen(QColor("#143aff"), 2))
            painter.drawLine(x - 6, y, x + 6, y)
            painter.drawLine(x, y - 6, x, y + 6)
        else:
            draw(self.group["areas"], "#008d98", "#21d1d2", Qt.BDiagPattern)
        painter.restore()

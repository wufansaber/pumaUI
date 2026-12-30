"""Single Die Inspection workspace for the current test."""
from copy import deepcopy
from math import isfinite
from pathlib import Path

from ...recipe_store import capture_paths, default_recipes_root
from ...qt_compat import (
    QAbstractItemView, QCheckBox, QColor, QComboBox, QDialog, QDoubleSpinBox, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QIcon, QImage, QLabel, QMessageBox, QPainter, QPen, QPixmap,
    QProgressBar, QPushButton, QRadioButton, QRectF, QRegion, QSizePolicy, QSlider, QMenu,
    QStyledItemDelegate,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QTransform, Qt,
    QVBoxLayout, QWidget,
)
from .care_areas import (care_area_command_icon, care_area_hand_icon, die_view_icon,
                         normalized_care_area_state, threshold_colors)
from .measuring_tape import TapeLegend
from .segment_map import SegmentMap, SegmentProfile, effective_channel, source_index
from .segmentation_grab import MarkSitesTools, SiteCanvas, _encode_image, _toolbar, load_capture
from .segmentation_view import SiteImageView, channel_tabs, region_masks, toolbar_action, zoom_controls
from .sdi_analysis import analyze_box, box_results, channel_image, image_boxes, measure_sdi_record, pixel_box, summarize_boxes
from .sdi_boxes import BoxEditor


class SDICanvas(SiteCanvas):
    boxes = ()
    proposal = None
    selected = None

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setClipRect(self.contentsRect())

        def mapped(box):
            x, y, w, h = box
            a, b = self._to_view(x, y)
            c, d = self._to_view(x+w, y+h)
            return QRectF(a, b, c-a, d-b)

        labels = []
        for number, (key, box) in enumerate(self.boxes, 1):
            rect = mapped(box)
            active = key == self.selected
            painter.setPen(QPen(QColor("#ff00db" if active else "#334ea4"), 2, Qt.DashLine))
            painter.drawRect(rect)
            label = QRectF(rect.center().x()-40, rect.center().y()+5, 80, 18)
            if active or not any(label.intersects(other) for other in labels):
                labels.append(label)
                painter.fillRect(label, QColor(25, 37, 73, 190))
                painter.setPen(Qt.white)
                painter.drawText(label, Qt.AlignCenter, f"Image box {number}")
        if self.proposal:
            painter.setPen(QPen(QColor("#00e8ff"), 2))
            painter.drawRect(mapped(self.proposal))
        painter.end()


class ScoreDelegate(QStyledItemDelegate):
    """Keep the score color visible even on the selected row."""
    def paint(self, painter, option, index):
        background = index.data(Qt.BackgroundRole)
        if background is None:
            return super().paint(painter, option, index)
        painter.save()
        painter.fillRect(option.rect, background)
        painter.setPen(Qt.black)
        painter.drawText(option.rect, Qt.AlignCenter, index.data())
        painter.restore()


def peak_graph(analysis):
    image = QImage(480, 288, QImage.Format_RGB32)
    image.fill(Qt.white)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    try:
        painter.setPen(QColor("#26374b"))
        painter.drawText(12, 21, "NCC")
        for value in range(-2, 3):
            y = 145 - value*48
            painter.setPen(QColor("#26374b"))
            painter.drawText(6, y+4, f"{value/2:.1f}")
            painter.setPen(QColor("#bac6cc" if value == 0 else "#e1e6eb"))
            painter.drawLine(44, y, 460, y)
        limit = max(len(values) for values, _ in analysis.curves)-1
        step = 416/max(limit, 1)
        painter.setPen(QColor("#26374b"))
        for i in range(5):
            lag = round(i*limit/4)
            painter.drawText(round(39+lag*step), 259, str(lag))
        painter.drawText(180, 280, "Cell pitch (pixels)")
        for i, (values, peak) in enumerate(analysis.curves):
            painter.setPen(QPen(QColor(("#095cb8", "#ba4116")[i]), 2))
            label = (f"{peak*analysis.scales[i]:.2f} µm   NCC {values[peak]:.3f}"
                     if peak else "No peak")
            painter.drawText(58+i*210, 21, "XY"[i]+"   "+label)
            for j in range(2, len(values)):
                painter.drawLine(round(44+(j-1)*step), round(145-values[j-1]*96),
                                 round(44+j*step), round(145-values[j]*96))
            if peak:
                painter.drawEllipse(round(44+peak*step)-4, round(145-values[peak]*96)-4, 8, 8)
    finally:
        painter.end()
    return image


class SDIPreview(SiteImageView):
    missing_capture = False

    def __init__(self, state, slider=None):
        super().__init__(slider or QSlider(Qt.Horizontal))
        self.channel = 1
        self.image_mode = "Original"
        self.set_mode(True)
        if slider is None:
            self.slider.setRange(25, 1600)
            self.fit()
            rect = pixel_box(state.get("image_box", [0, 0, 1, 1]))
            self.render_site(channel_image(state, rect, 1), QRegion(), {"show_care": False})

    @property
    def zoom(self):
        return self.slider.value()/100

    @property
    def magnifier_grid(self):
        return self.grid

    def paintEvent(self, event):
        if self.rendered is not None:
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.drawTiledPixmap(self.rect(), self.checker)
        if self.missing_capture:
            painter.fillRect(self.rect(), QColor("#efede2"))
            painter.drawText(self.rect().adjusted(6, 4, -6, -4), Qt.AlignCenter | Qt.TextWordWrap,
                             "SDI images unavailable.\nCopy the image folder to Images and reopen the recipe. "
                             "Hover for the folder path.")
        painter.end()


class ImageMode(QFrame):
    def __init__(self, change):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        self.modes = {}
        for name in ("Original", "Processed Image", "Graph with Peaks"):
            button = self.modes[name] = QRadioButton(name)
            layout.addWidget(button)
            button.clicked.connect(change)
        self.modes["Original"].setChecked(True)

    def currentText(self):
        return next(name for name, button in self.modes.items() if button.isChecked())

    def setCurrentText(self, name):
        self.modes[name].click()


class ScoreHeader(QHeaderView):
    """Share one heading over the three channel scores."""
    def paintEvent(self, event):
        super().paintEvent(event)
        left = self.sectionViewportPosition(3)
        right = self.sectionViewportPosition(6)
        rect = QRectF(left, 0, right-left, self.viewport().height()//2)
        painter = QPainter(self.viewport())
        painter.fillRect(rect, QColor("#e5e1d8"))
        painter.setPen(QColor("#b9b5ac"))
        painter.drawRect(rect)
        painter.setPen(QColor("#373737"))
        painter.drawText(rect, Qt.AlignCenter, "Feature Score")
        painter.end()


class SingleDieInspectionDialog(QDialog, MarkSitesTools):
    def __init__(self, state, care_groups, parent=None, *, care_state=None, regions=None,
                 die_size_um=None, wafer_map=None, test_number=1, images_root=None):
        super().__init__(parent)
        self.setWindowTitle("Single Die Inspection")
        self.images_root = Path(images_root) if images_root else default_recipes_root().parent / "Images"
        self.resize(1200, 700)
        self.result_state = deepcopy(state or {})
        self.groups = {g.get("name", f"CAG {i+1}"): g for i, g in enumerate(care_groups or [])}
        previous = self.result_state.get("groups", {})
        self.records = self.result_state["groups"] = {name: previous.get(name, {}) for name in self.groups}
        self.regions = regions or {}
        self.state = normalized_care_area_state(care_state or {"groups": list(self.groups.values())})
        if die_size_um and len(die_size_um) == 2 and min(die_size_um) > 0:
            self.state["die_size_um"] = list(die_size_um)
        elif min(self.state["die_size_um"]) <= 0:
            self.state["die_size_um"] = [1., 1.]
        if not self.state.get("photo_rect") and state and state.get("photo_rect"):
            self.state["photo_rect"] = state["photo_rect"]
        self.by_region = {}
        for name, group in self.groups.items():
            self.by_region.setdefault(group.get("threshold", ""), []).append(name)
        self.masks = region_masks(self.state, list(self.by_region)) if self.groups else {}
        self.current = None
        self.boxes = {n: image_boxes(self.records[n], g, self.result_state.get("image_box"))
                      for n, g in self.groups.items()}
        self.editing = False
        self.cache = {}
        self.capture_issue = ""
        self.zoom_history, self.zoom_forward = [], []
        self.tape_legend = TapeLegend()
        self.canvas = SDICanvas(self.state, [], wafer_map, self._position_changed,
                                self.set_zoom_percent, self.tape_legend.set_reading)
        self.canvas.show_image = False
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 3)
        root.setSpacing(4)
        panes = QSplitter(Qt.Horizontal)
        root.addWidget(panes, 1)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._mark_toolbar())
        self.box_editor = BoxEditor(self)
        self.move_pad = self.box_editor.move_pad
        viewport = QGridLayout()
        viewport.setSpacing(3)
        viewport.addWidget(self.canvas, 0, 0, 1, 2)
        viewport.addWidget(self.move_pad, 0, 0, 2, 1, Qt.AlignBottom | Qt.AlignLeft)
        viewport.addWidget(self.box_editor, 1, 1)
        viewport.setRowStretch(0, 1)
        viewport.setColumnStretch(1, 1)
        layout.addLayout(viewport, 1)
        self.navigation_info = QLabel("  Drag to zoom   •   Shift + click to move stage   •   Ctrl to snap"
                                      if self.groups else "  Define a Care Area before measuring cell size.")
        self.navigation_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.navigation_info)
        layout.addWidget(self.tape_legend)
        self._sync_zoom()
        self._update_view()
        panes.addWidget(left)
        right = QSplitter(Qt.Vertical)
        self.selection_panel = self._selection_panel(test_number)
        right.addWidget(self.selection_panel)
        right.addWidget(self._image_panel())
        right.setSizes([260, 360])
        panes.addWidget(right)
        right.setMinimumWidth(500)
        panes.setSizes([650, 550])
        panes.setChildrenCollapsible(False)
        right.setChildrenCollapsible(False)
        footer = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(120)
        self.progress.hide()
        footer.addWidget(self.progress)
        footer.addStretch()
        self.measure_button = QToolButton()
        self.measure_button.setText("Measure Cell Size")
        self.measure_button.setIcon(die_view_icon("Measuring Tape Tool"))
        self.measure_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.measure_button.setPopupMode(QToolButton.MenuButtonPopup)
        self.measure_button.setMinimumSize(170, 30)
        self.measure_button.setStyleSheet("""
            QToolButton { border: 1px solid #969288; border-radius: 3px; padding-right: 15px;
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #faf9f5,stop:1 #dfdbd0); }
            QToolButton::menu-button { width: 17px; border-left: 1px solid #aaa69d; }
            QToolButton:hover { background: #e3efff; }
            QToolButton:pressed { background: #cddff8; }
        """)
        menu = QMenu(self.measure_button)
        menu.setDefaultAction(menu.addAction("Grab Images", lambda: self._measure()))
        menu.addAction("Re-Grab Images", lambda: self._measure(True))
        self.measure_button.setMenu(menu)
        self.measure_button.clicked.connect(lambda: self._measure())
        footer.addWidget(self.measure_button)
        self.finish = QPushButton(care_area_command_icon("Finish"), "Finish")
        self.cancel = QPushButton(care_area_command_icon("Cancel"), "Cancel")
        self.finish.clicked.connect(self._finish)
        self.cancel.clicked.connect(self.reject)
        for button in (self.finish, self.cancel):
            button.setMinimumSize(130, 30)
            footer.addWidget(button)
        footer.addStretch()
        root.addLayout(footer)
        self._populate()
        self._refresh()

    def _selection_panel(self, number):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        bar, tools = _toolbar("Select Care Areas for SDI")
        for text, collapsed in (("Collapse", True), ("Expand", False)):
            btn = QToolButton()
            btn.setText(text)
            btn.setAutoRaise(True)
            btn.clicked.connect(lambda _, flag=collapsed: self._collapse(flag))
            tools.addWidget(btn)
        tools.addStretch()
        tools.addWidget(QLabel(f"Current Test: {number}"))
        layout.addWidget(bar)
        self.table = QTableWidget(0, 7)
        self.table.verticalHeader().hide()
        self.table.setHorizontalHeader(ScoreHeader(Qt.Horizontal, self.table))
        self.table.setHorizontalHeaderLabels(["Care Areas\nby Regions", "SDI", "Type", "\nCh1",
                                              "\nCh2", "\nCh3", "Minimal\nConsistency"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(28)
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in enumerate((34, 122, 42, 42, 42, 86), 1):
            self.table.setColumnWidth(col, width)
        for ch in range(1, 4):
            self.table.horizontalHeaderItem(ch+2).setToolTip(f"Feature Score • Channel {ch}")
            self.table.setItemDelegateForColumn(ch+2, ScoreDelegate(self.table))
        layout.addWidget(self.table)
        tools = QHBoxLayout()
        tools.addWidget(QLabel("  Modify image box:"))
        self.edit_box = QPushButton(care_area_hand_icon(), "Edit Box")
        self.edit_box.clicked.connect(self._edit_box)
        tools.addWidget(self.edit_box)
        self.box_choice = QComboBox()
        self.box_choice.setAccessibleName("Image box")
        self.box_choice.setMinimumWidth(108)
        self.box_choice.currentIndexChanged.connect(self._select_box)
        tools.addWidget(self.box_choice)
        tools.addStretch()
        self.advanced = QPushButton("Advanced")
        self.advanced.clicked.connect(self._sensitivity)
        tools.addWidget(self.advanced)
        layout.addLayout(tools)
        return panel

    def _image_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(1)
        layout.setContentsMargins(0, 0, 0, 0)
        self.image_channel = channel_tabs()
        layout.addWidget(self.image_channel, 0, Qt.AlignHCenter)
        bar, tools = _toolbar("Images")
        self.zoom = zoom_controls(tools, "SDI images", 25, 1600, 25)
        self.preview = SDIPreview(self.result_state, self.zoom)
        toolbar_action(tools, "Fit", self.preview.fit)
        self.magnifier = toolbar_action(tools, "Magnifier", self._lens, toggle=True)
        self.magnifier_grid = toolbar_action(tools, "Magnifier Grid", self._lens, toggle=True)
        layout.addWidget(bar)
        body = QHBoxLayout()
        body.addWidget(self.preview, 1)
        controls = QVBoxLayout()
        controls.setSpacing(1)
        body.addLayout(controls)
        layout.addLayout(body, 1)

        def checkbox(text, checked):
            button = QCheckBox(text)
            button.setChecked(checked)
            button.toggled.connect(self._update_image_preview)
            controls.addWidget(button)
            return button

        controls.addWidget(QLabel("Show:"))
        self.show_care_areas = checkbox("Care Areas", True)
        self.show_segmentation = checkbox("Segmentation", True)
        controls.addSpacing(4)
        controls.addWidget(QLabel("Show Image:"))
        self.image_mode = ImageMode(self._update_image_preview)
        controls.addWidget(self.image_mode)
        controls.addStretch()
        self.false_color = checkbox("False Colors", False)
        self.auto_scale = checkbox("Auto Scale", True)
        self.scale_values, self.scale_sliders = [], []
        scales = QGridLayout()
        scales.setSpacing(2)
        controls.addLayout(scales)
        for i, label in enumerate(("Minimum", "Maximum")):
            spin, slider = QSpinBox(), QSlider(Qt.Horizontal)
            for control in (spin, slider):
                control.setAccessibleName(label + " intensity")
                control.setRange(i, 4094+i)
                control.setValue(i*4095)
                control.setEnabled(False)
            slider.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            scales.addWidget(slider, 0, i)
            scales.addWidget(spin, 1, i)
            self.scale_values.append(spin)
            self.scale_sliders.append(slider)
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(self._scale_changed)
        self.image_channel.currentChanged.connect(self._update_image_preview)
        return panel

    def _lens(self):
        self.preview.grid = self.magnifier_grid.isChecked()
        self.preview.magnifier = self.magnifier.isChecked() or self.preview.grid
        self.preview.update()

    def _scale_changed(self):
        lo, hi = self.scale_values
        for control in (lo, self.scale_sliders[0]):
            control.setMaximum(hi.value()-1)
        for control in (hi, self.scale_sliders[1]):
            control.setMinimum(lo.value()+1)
        self._update_image_preview()

    def _populate(self):
        self.rows, self.headers = {}, {}
        colors = threshold_colors(self.state)
        for region, names in self.by_region.items():
            if region:
                row = self.table.rowCount()
                self.headers[region] = row
                self.table.insertRow(row)
                for col in range(7):
                    item = QTableWidgetItem("▼  "+region if col == 0 else "")
                    item.setBackground(QColor("#dbe8f7"))
                    self.table.setItem(row, col, item)
                if region in colors:
                    chip = QPixmap(10, 14)
                    chip.fill(QColor(colors[region]))
                    self.table.item(row, 0).setIcon(QIcon(chip))
                check = QCheckBox()
                check.setAccessibleName("SDI region " + region)
                check.clicked.connect(lambda value, r=region: self._enable_region(r, value))
                self.table.setCellWidget(row, 1, check)
            for name in names:
                row = self.table.rowCount()
                self.rows[name] = row
                self.table.insertRow(row)
                item = QTableWidgetItem("    "+name)
                item.setToolTip(name)
                self.table.setItem(row, 0, item)
                check = QCheckBox()
                check.setAccessibleName("SDI " + name)
                check.setChecked(bool(self.records[name].get("enabled")))
                check.toggled.connect(lambda value, n=name: self._set_group(n, "enabled", value))
                self.table.setCellWidget(row, 1, check)
                pattern = QComboBox()
                pattern.setAccessibleName("Pattern type " + name)
                pattern.addItems(["Unknown", "Force Horizontal", "Force Vertical", "Auto"])
                pattern.currentIndexChanged.connect(
                    lambda i, n=name, p=pattern: self._set_group(n, "pattern_type", p.itemText(i)) if i else None)
                self.table.setCellWidget(row, 2, pattern)
                self.table.setRowHeight(row, max(25, pattern.sizeHint().height()+2))
        self.table.currentCellChanged.connect(self._select_row)
        self.table.cellClicked.connect(self._toggle_header)
        if self.groups:
            first = next((n for n, r in self.records.items() if r.get("enabled")), next(iter(self.groups)))
            self.table.setCurrentCell(self.rows[first], 0)

    def _toggle_header(self, row, column):
        for region, header in self.headers.items():
            if header == row and column == 0:
                self._collapse(not self.table.isRowHidden(row+1), region)

    def _collapse(self, collapsed, only=None):
        for region, row in self.headers.items():
            if only is None or region == only:
                self.table.item(row, 0).setText(("▶  " if collapsed else "▼  ")+region)
                for name in self.by_region[region]:
                    self.table.setRowHidden(self.rows[name], collapsed)

    def _enable_region(self, region, enabled):
        for name in self.by_region[region]:
            self.table.cellWidget(self.rows[name], 1).setChecked(enabled)

    def _set_group(self, name, key, value):
        record = self.records[name]
        changed = record.get(key) != value
        record[key] = value
        if key == "pattern_type" and changed:
            self._invalidate(name, range(len(self.boxes[name])))
        self.table.setCurrentCell(self.rows[name], 0)
        self._refresh()

    def _invalidate(self, name, indices):
        record = self.records[name]
        results = self._box_results(name)
        for i in indices:
            self.cache.pop((name, i), None)
            results[i] = None
        record.update(needs_regrab=True, box_results=results)
        for field in ("feature_scores", "feature_score", "cell_pitch_x", "cell_pitch_y",
                      "detected_pattern_type", "minimum_consistency"):
            record.pop(field, None)
        self.progress.hide()

    def _box_results(self, name):
        return box_results(self.records[name], len(self.boxes[name]))

    def _show_boxes(self):
        boxes = self.box_editor.drafts if self.editing else self.boxes
        self.canvas.boxes = [((name, i), box) for name, items in boxes.items()
                             if self.records[name].get("enabled") for i, box in enumerate(items)]
        for number, ((name, index), _) in enumerate(self.canvas.boxes, 1):
            if name == self.current and index < self.box_choice.count():
                self.box_choice.setItemText(index, f"Image box {number}")
        self.canvas.selected = ((self.box_editor.name, self.box_editor.index) if self.editing
                                else (self.current, self.box_choice.currentIndex()))
        self.canvas.update()

    def _box_list(self, index=0):
        self.box_choice.blockSignals(True)
        self.box_choice.clear()
        if self.current:
            self.box_choice.addItems([f"Box {i+1}" for i in range(len(self.boxes[self.current]))])
            self.box_choice.setCurrentIndex(index)
        self.box_choice.blockSignals(False)
        self._select_box(index)

    def _select_box(self, index):
        if self.current and index >= 0:
            x, y, w, h = self.boxes[self.current][index]
            self.canvas.set_stage_position(x+w/2, y+h/2, notify=False)
        self.preview.fit()
        self._update_image_preview()

    def _position_changed(self, position):
        if self.editing:
            self.box_editor.move_to(position)
            return
        x, y = position
        for (name, index), (a, b, w, h) in self.canvas.boxes:
            if a <= x <= a+w and b <= y <= b+h:
                self._collapse(False, self.groups[name].get("threshold"))
                self.table.setCurrentCell(self.rows[name], 0)
                self.box_choice.setCurrentIndex(index)
                self.canvas.set_stage_position(x, y, notify=False)
                return
        for _, group in self.canvas._visible_groups():
            name = group.get("name")
            if name not in self.groups:
                continue
            if any(a <= x <= a+w and b <= y <= b+h for a, b, w, h, *_ in group.get("areas", [])):
                self._collapse(False, group.get("threshold"))
                self.table.setCurrentCell(self.rows[name], 0)
                self.canvas.set_stage_position(x, y, notify=False)
                break

    def _select_row(self, row, *_):
        self.current = next((name for name, i in self.rows.items() if i == row), None)
        self.canvas.active_group = next((i for i, group in enumerate(self.state["groups"])
                                         if group.get("name") == self.current), -1)
        self._box_list()

    @staticmethod
    def _measured(record):
        return record.get("feature_score") is not None and not record.get("needs_regrab")

    def _refresh(self):
        selected = [r for r in self.records.values() if r.get("enabled")]
        self.result_state["measured"] = bool(selected) and all(map(self._measured, selected))
        self.measure_button.setEnabled(bool(selected) and not self.capture_issue and not self.editing)
        self.measure_button.setToolTip(self.capture_issue or "Measure the selected care areas")
        self.advanced.setEnabled(bool(self.groups))
        for region, row in self.headers.items():
            states = [self.records[n].get("enabled") for n in self.by_region[region]]
            check = self.table.cellWidget(row, 1)
            check.setTristate(not all(states) and any(states))
            check.setCheckState(Qt.Checked if all(states) else Qt.PartiallyChecked if any(states) else Qt.Unchecked)
        for name, row in self.rows.items():
            record = self.records[name]
            pattern = self.table.cellWidget(row, 2)
            detected = record.get("detected_pattern_type", "Unknown")
            requested = record.get("pattern_type", "Auto")
            pattern.blockSignals(True)
            pattern.setItemText(0, detected)
            pattern.setCurrentIndex(0 if self._measured(record) or requested == "Auto" else pattern.findText(requested))
            pattern.blockSignals(False)
            pattern.setToolTip(f"Detected pattern: {detected}  •  Mode: {requested}")
            scores = record.get("feature_scores", [record.get("feature_score"), None, None])
            consistency = record.get("minimum_consistency") if len(self.boxes[name]) > 1 else None
            for col, value in enumerate([*scores, consistency], 3):
                if not record.get("enabled") or not self._measured(record):
                    value = None
                item = QTableWidgetItem(("-" if col == 6 else "") if value is None else
                                        format(value, ".3f" if col == 6 else ".1f"))
                item.setTextAlignment(Qt.AlignCenter)
                if col < 6 and value is not None:
                    item.setBackground(QColor("#38e644" if value >= 75 else "#ffdf31" if value >= 50 else "#ff4545"))
                    item.setForeground(QColor("#111111"))
                self.table.setItem(row, col, item)
        self._update_image_preview()

    def update_capture_access(self, issue):
        if issue != self.capture_issue:
            self.capture_issue = issue
            if issue and self.editing:
                self._end_edit(False)
            self._refresh()

    def _image_mask(self, rect, image):
        group = self.groups[self.current]
        region = self.masks[group.get("threshold", "")]
        areas = QRegion()
        for area in group.get("areas", []):
            areas |= QRegion(pixel_box(area))
        region = ((region & areas) if not areas.isEmpty() else QRegion(rect)) & QRegion(rect)
        # PySide resolves map(empty_region) to the polygon overload.
        if region.isEmpty():
            return QRegion()
        scale = QTransform.fromScale(image.width()/rect.width(), image.height()/rect.height())
        return scale.map(region.translated(-rect.x(), -rect.y()))

    def _update_image_preview(self):
        view = self.preview
        view.missing_capture = False
        view.channel = self.image_channel.currentIndex()+1
        view.image_mode = self.image_mode.currentText()
        graph = view.image_mode == "Graph with Peaks"
        for control in (self.show_care_areas, self.show_segmentation, self.false_color, self.auto_scale):
            control.setEnabled(not graph)
        for control in self.scale_values + self.scale_sliders:
            control.setEnabled(not self.auto_scale.isChecked() and not graph)
        name = self.current
        record = self.records.get(name, {})
        enabled = bool(record.get("enabled"))
        self.box_choice.setVisible(enabled and self.box_choice.count() > 1)
        self.edit_box.setEnabled(enabled and not self.capture_issue)
        self._show_boxes()
        index = self.box_choice.currentIndex()
        key = name, index
        available = self._measured(record) or (enabled and self._box_results(name)[index] is not None)
        if not enabled or not available:
            view.setToolTip("Select a Care Area and measure cell size to view images.")
            view.render_site(None, None, {})
            return
        box = self.boxes[name][index]
        result = self._box_results(name)[index] or record
        if key not in self.cache:
            if "image_set" in result or "pending_images" in result:
                originals = load_capture(result, self.images_root)
                if not originals:
                    paths = capture_paths(self.images_root, result.get("image_set"))
                    view.missing_capture = True
                    view.setToolTip(f"Expected Ch1.png, Ch2.png and Ch3.png in {paths[0].parent}"
                                    if paths else "Invalid SDI capture. Use Re-Grab Images.")
                    view.render_site(None, None, {})
                    return
                self.cache[key] = analyze_box(self.state, box, originals)
            else:
                self.cache[key] = analyze_box(self.state, box)
        images = self.cache[key]
        target = view.channel-1
        analysis = images[target]
        view.setToolTip("")
        if graph:
            view.image = view.rendered = peak_graph(analysis)
            view.update()
            return
        image = analysis.image
        if view.image_mode == "Processed Image":
            image = analysis.processed(result.get("axis", int(result.get("detected_pattern_type") == "Vertical")))
            if image is None:
                view.setToolTip("No repeat peak detected. Try another image box or pattern type.")
                view.render_site(None, None, {})
                return
        mask = self._image_mask(pixel_box(box), image)
        groups = None
        channels = self.regions.get(self.groups[name].get("threshold"), {}).get("channels", [])
        if self.show_segmentation.isChecked() and not mask.isEmpty() and target < len(channels):
            channel = effective_channel(channels, target)
            source = source_index(channels, target)
            if channel.get("type", "Off") != "Off" and channel.get("breaks") and source in range(3):
                profile = SegmentProfile()
                profile.analyze_image(images[source].image, mask)
                groups = SegmentMap(channel).classify(profile)
        settings = dict(show_care=self.show_care_areas.isChecked(), false_colors=self.false_color.isChecked(),
                        auto_scale=self.auto_scale.isChecked(), color_scale_min=self.scale_values[0].value(),
                        color_scale_max=self.scale_values[1].value())
        view.render_site(image, mask, settings, groups)

    def _save_boxes(self, name):
        boxes = self.boxes[name]
        self.records[name].update(image_box=boxes[0], image_boxes=boxes, box_count=len(boxes))

    def _measure(self, regrab=False):
        if self.capture_issue or self.editing:
            return
        pending = {n: self._box_results(n) for n, r in self.records.items() if r.get("enabled")}
        targets = [(n, i) for n, results in pending.items() for i, result in enumerate(results)
                   if regrab or result is None]
        if not targets:
            QMessageBox.information(self, "Single Die Inspection", "No selected groups need measurement.")
            return
        self.progress.show()
        self.progress.setValue(0)
        for step, (name, index) in enumerate(targets, 1):
            images = analyze_box(self.state, self.boxes[name][index])
            self.cache[name, index] = images
            result = dict(pattern_type=self.records[name].get("pattern_type", "Auto"))
            measure_sdi_record(result, images)
            result["pending_images"] = [_encode_image(analysis.image) for analysis in images]
            pending[name][index] = result
            self.progress.setValue(round(100*step/len(targets)))
        for name in dict.fromkeys(n for n, _ in targets):
            self._save_boxes(name)
            self.records[name]["box_results"] = pending[name]
            summarize_boxes(self.records[name])
        name, index = targets[0]
        self._collapse(False, self.groups[name].get("threshold"))
        self.table.setCurrentCell(self.rows[name], 0)
        self.box_choice.setCurrentIndex(index)
        self._refresh()

    def _edit_box(self):
        if self.editing or not self.current or self.capture_issue:
            return
        self.editing = True
        self.measure.setChecked(False)
        for widget in (self.selection_panel, self.finish, self.cancel, self.measure_button, self.measure):
            widget.setEnabled(False)
        self.box_editor.begin(self.current, self.box_choice.currentIndex())

    def _coordinates(self):
        editor = self.box_editor
        dialog = SDIImageBoxDialog(self.canvas.proposal, self)
        if dialog.exec() == QDialog.Accepted:
            editor.store(dialog.result_box)

    def _end_edit(self, save):
        name, index = self.box_editor.origin
        if save:
            for group, after in self.box_editor.drafts.items():
                before = self.boxes[group]
                changed = [i for i, box in enumerate(after) if i >= len(before) or
                           any(abs(a-b) > 1e-10 for a, b in zip(before[i], box))]
                if changed:
                    name, index = group, changed[0]
                    self.boxes[group] = after
                    self._invalidate(group, changed)
                    self._save_boxes(group)
        self.editing = False
        self.box_editor.hide()
        self.move_pad.hide()
        self.canvas.proposal = None
        for widget in (self.selection_panel, self.finish, self.cancel, self.measure):
            widget.setEnabled(True)
        self.table.setCurrentCell(self.rows[name], 0)
        self._box_list(index)
        self._refresh()

    def _sensitivity(self):
        dialog = SDISensitivityDialog(self.result_state.get("sensitivity"), list(self.groups), self)
        dialog.setWindowTitle("Advanced SDI Parameters")
        if dialog.exec() == QDialog.Accepted:
            self.result_state["sensitivity"] = dialog.result_state

    def _finish(self):
        if self.editing:
            return
        if any(r.get("enabled") and not self._measured(r) for r in self.records.values()):
            QMessageBox.warning(self, "Single Die Inspection",
                                "Measure Cell Size for every selected Care Area Group before Finish.")
            return
        self.accept()


class SDISensitivityDialog(QDialog):
    def __init__(self, state, region_names, parent=None):
        super().__init__(parent)
        self.result_state = deepcopy(state or {})
        self.setWindowTitle("SDI Sensitivity Parameters")
        self.resize(760, 380)
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Algorithm Parameters"))
        self.table = QTableWidget(len(region_names), 5)
        self.table.setHorizontalHeaderLabels(
            ["Select Region", "Run SDI", "Run CF SDI", "Secondary SDI", "Threshold"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for row, name in enumerate(region_names):
            record = self.result_state.setdefault(
                name,
                {
                    "run_sdi": False,
                    "run_cf_sdi": False,
                    "run_secondary_sdi": False,
                    "threshold": 45.0,
                },
            )
            self.table.setItem(row, 0, QTableWidgetItem(name))
            for column, key in enumerate(
                ("run_sdi", "run_cf_sdi", "run_secondary_sdi"), start=1
            ):
                control = QCheckBox()
                control.setChecked(bool(record.get(key)))
                self.table.setCellWidget(row, column, control)
            self.table.setItem(
                row, 4, QTableWidgetItem(f"{float(record.get('threshold', 45.0)):g}")
            )
        root.addWidget(self.table)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        root.addLayout(buttons)

    def _finish(self):
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text()
            try:
                threshold = float(self.table.item(row, 4).text())
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(self, "SDI Sensitivity", f"{name}: Threshold must be numeric.")
                return
            if not isfinite(threshold) or threshold < 0:
                QMessageBox.warning(self, "SDI Sensitivity", f"{name}: Enter a finite, non-negative threshold.")
                return
            self.result_state[name].update(
                {
                    "run_sdi": self.table.cellWidget(row, 1).isChecked(),
                    "run_cf_sdi": self.table.cellWidget(row, 2).isChecked(),
                    "run_secondary_sdi": self.table.cellWidget(row, 3).isChecked(),
                    "threshold": threshold,
                }
            )
        self.accept()


class SDIImageBoxDialog(QDialog):
    def __init__(self, box, parent=None):
        super().__init__(parent)
        self.result_box = list(box or [0.20, 0.20, 0.35, 0.35])
        self.setWindowTitle("Modify SDI Image Box")
        self.setFixedSize(430, 300)
        layout = QGridLayout(self)
        self.controls = []
        for row, (label, value) in enumerate(zip(["X:", "Y:", "Width:", "Height:"], self.result_box)):
            control = QDoubleSpinBox()
            control.setDecimals(5)
            control.setRange(0 if row < 2 else .00001, 1)
            control.setValue(float(value))
            self.controls.append(control)
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        layout.addWidget(QLabel("Coordinates are fractions of die width and height (0–1)."), 4, 0, 1, 2)
        mark = QPushButton("Mark and Advance")
        mark.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(mark, 5, 0)
        layout.addWidget(cancel, 5, 1)

    def _finish(self):
        x, y, width, height = [control.value() for control in self.controls]
        if x + width > 1.0 or y + height > 1.0:
            QMessageBox.warning(self, "SDI Image Box", "The image box must remain inside the die.")
            return
        self.result_box = [x, y, width, height]
        self.accept()

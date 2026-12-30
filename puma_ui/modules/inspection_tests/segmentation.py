from __future__ import annotations

from copy import deepcopy

from ...qt_compat import (
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QEvent,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QIcon, QTimer, QPixmap, QSize, QSizePolicy, QSplitter,
    QMessageBox,
    QPainter,
    QPen,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from .sdi import SingleDieInspectionDialog, SDISensitivityDialog, SDIPreview, SDIImageBoxDialog
from .segmentation_grab import SegmentationImageGrabDialog, load_site_images, _toolbar, _tool
from .care_areas import GROUP_COLORS as CARE_COLORS, care_area_command_icon, care_area_hand_icon
from .segment_map import (
    OWN, SegmentMap, SegmentProfile, configure_sources, effective_channel, source_error,
    source_index, valid_groups, validate_segmentation_regions,
)
from .segment_plot import SegmentationPlot, position_label
from .segmentation_view import (
    ContributingImages, LABELS, TYPES, SiteImageView, TypeSelector, region_masks,
    channel_tabs, site_mask, toolbar_action, zoom_controls,
)


def default_segmentation_state() -> dict:
    return {
        "sites": [],
        "regions": {},
        "sdi": {"groups": {}, "image_box": [0.20, 0.20, 0.35, 0.35]},
        "valid": False,
    }


def normalized_segmentation_state(state: dict | None) -> dict:
    result = default_segmentation_state()
    if isinstance(state, dict):
        result.update(deepcopy(state))
    result["sites"] = deepcopy(result.get("sites") or [])
    result["regions"] = deepcopy(result.get("regions") or {})
    result["sdi"] = deepcopy(result.get("sdi") or default_segmentation_state()["sdi"])
    return result


class SegmentationDialog(QDialog):
    def __init__(self, state=None, care_groups=None, wafer_ready=True, parent=None, *, images_root=None):
        super().__init__(parent)
        self.images_root = images_root
        self.state = normalized_segmentation_state(state)
        self.care_groups = deepcopy(care_groups or [])
        self.wafer_ready = bool(wafer_ready)
        self.result_state = None
        self.changed = False
        self.setWindowTitle("Segmentation")
        self.resize(900, 620)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; font-family: Arial; font-size: 10px; }"
            "QPushButton { background: #e8e6dd; border: 1px solid #77736b; min-height: 28px; padding: 3px 10px; }"
            "QFrame#summary { background: #efede5; border: 1px solid #8c8982; }"
        )
        root = QHBoxLayout(self)
        commands = QVBoxLayout()
        for label, handler in [
            ("Segmentation Image\nGrab", self._image_grab),
            ("Segmentation\nSetup", self._setup),
            ("Single Die\nInspection", self._sdi),
        ]:
            button = QPushButton(label)
            button.setFixedSize(250, 58)
            button.clicked.connect(handler)
            commands.addWidget(button)
            if label.startswith("Segmentation Image"):
                self.image_grab_button = button
                button.setEnabled(self.wafer_ready)
                button.setToolTip(
                    "" if self.wafer_ready else "Load and align the patterned wafer before grabbing images."
                )
            elif label.startswith("Single Die"):
                self.sdi_button = button
                button.setEnabled(self.wafer_ready)
                button.setToolTip(
                    "" if self.wafer_ready else "Load and align the patterned wafer in the test orientation before SDI setup."
                )
        commands.addStretch(1)
        root.addLayout(commands)
        content = QVBoxLayout()
        title = QLabel("Sensitivity Setup - Segmentation")
        title.setStyleSheet("font-size: 14px; font-weight: 700;")
        content.addWidget(title)
        self.preview = SegmentationSummary(self.state)
        content.addWidget(self.preview, 1)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setMinimumHeight(80)
        self.summary.setWordWrap(True)
        content.addWidget(self.summary)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        content.addLayout(buttons)
        root.addLayout(content, 1)
        self._refresh()

    def _image_grab(self):
        if not self.wafer_ready:
            QMessageBox.warning(
                self,
                "Segmentation Image Grab",
                "Load and align the patterned wafer before grabbing segmentation images.",
            )
            return
        dialog = SegmentationImageGrabDialog(
            self.state["sites"], self, care_state={"groups": self.care_groups}, images_root=self.images_root
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and (dialog.captured or dialog.result_sites != self.state["sites"]):
            self.state["sites"] = dialog.result_sites
            self.state["valid"] = False
            self.changed = True
            self._refresh()

    def _setup(self):
        if not any(load_site_images(site, self.images_root) for site in self.state["sites"]):
            QMessageBox.warning(self, "Segmentation Setup", "Grab at least one segmentation image first.")
            return
        dialog = SegmentationSetupDialog(
            self.state["regions"], self.care_groups, self, sites=self.state["sites"], images_root=self.images_root
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["regions"] = dialog.result_regions
            self.state["valid"] = not validate_segmentation_regions(self.state["regions"]) and any(
                channel.get("type", "Off") != "Off"
                for region in self.state["regions"].values()
                for channel in region.get("channels", [])
            )
            self.changed = True
            self._refresh()

    def _sdi(self):
        if not self.wafer_ready:
            QMessageBox.warning(
                self,
                "Single Die Inspection",
                "Load and align the patterned wafer in the test orientation before SDI setup.",
            )
            return
        dialog = SingleDieInspectionDialog(self.state["sdi"], self.care_groups, self,
                                           regions=self.state["regions"], images_root=self.images_root)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["sdi"] = dialog.result_state
            self.changed = True
            self._refresh()

    def _refresh(self):
        grabbed = sum(bool(load_site_images(site, self.images_root)) for site in self.state["sites"])
        configured = sum(
            any(channel.get("type", "Off") != "Off" for channel in region.get("channels", []))
            for region in self.state["regions"].values()
        )
        sdi_count = sum(bool(item.get("enabled")) for item in self.state["sdi"].get("groups", {}).values())
        self.summary.setText(
            f"Image Sites: {len(self.state['sites'])} | Images Grabbed: {grabbed}\n"
            f"Segmented Regions: {configured} | SDI Care Area Groups: {sdi_count} | "
            f"Status: {'Valid' if self.state['valid'] else 'Setup required'}"
        )
        self.preview.state = self.state
        self.preview.update()

    def _finish(self):
        self.result_state = deepcopy(self.state)
        self.accept()


class SegmentationSummary(QWidget):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setMinimumSize(500, 380)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#657a82"))
            painter.setPen(QPen(QColor("#87999f"), 1))
            for offset in range(0, self.width(), 24):
                painter.drawLine(offset, 0, offset, self.height())
            for offset in range(0, self.height(), 24):
                painter.drawLine(0, offset, self.width(), offset)
            for index, site in enumerate(self.state.get("sites", [])):
                x = int(site["x"] * self.width())
                y = int(site["y"] * self.height())
                painter.setBrush(QColor("#42d5eb" if site.get("grabbed") else "#ffdf00"))
                painter.setPen(QPen(QColor("#111111"), 1))
                painter.drawEllipse(x - 8, y - 8, 16, 16)
                painter.drawText(x + 10, y + 4, str(index + 1))
        finally:
            painter.end()


class SegmentationSetupDialog(QDialog):
    def __init__(self, regions, care_groups, parent=None, *, sites=None, images_root=None, care_state=None):
        super().__init__(parent)
        self.result_regions = deepcopy(regions or {})
        self.care_groups = care_groups or []
        self.current_region = ""
        self.current_channel = 0
        self.break_clipboard = None
        self._loading = False
        self.setWindowTitle("Segmentation Setup")
        self.resize(1150, 720)
        self.names = [g.get("name", f"Region {i+1}") for i, g in enumerate(self.care_groups)] or ["Default"]
        self.masks = region_masks(care_state, self.names)
        self.captures = []
        for number, site in enumerate(sites or [], 1):
            images = load_site_images(site, images_root)
            if images:
                self.captures.append((number, site, images))
        root = QVBoxLayout(self)
        root.setContentsMargins(3, 3, 3, 3)
        root.setSpacing(3)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)
        split.addWidget(self._region_panel())
        right = QWidget()
        work = QVBoxLayout(right)
        work.setContentsMargins(0, 0, 0, 0)
        work.setSpacing(1)
        self.channel = channel_tabs()
        self.channel.currentChanged.connect(self._channel_changed)
        work.addWidget(self.channel, 0, Qt.AlignHCenter)
        work.addWidget(self._image_panel(), 4)
        work.addWidget(self._map_panel(), 4)
        split.addWidget(right)
        split.setSizes([315, 835])
        footer = QHBoxLayout()
        footer.addStretch()
        for text, action in (("Finish", self._finish), ("Cancel", self.reject)):
            button = QPushButton(care_area_command_icon(text), text)
            button.setMinimumSize(130, 30)
            button.setIconSize(QSize(20, 20))
            button.clicked.connect(action)
            footer.addWidget(button)
        footer.addStretch()
        root.addLayout(footer)
        self.region_list.selectRow(0)

    def _region_panel(self):
        left = QSplitter(Qt.Vertical)
        left.setMinimumWidth(225)
        left.setChildrenCollapsible(False)
        panel, layout = self._panel()
        bar, tools = _toolbar("Select Region")
        tools.addStretch()
        layout.addWidget(bar)
        table = self.region_list = QTableWidget(len(self.names), 2)
        table.setHorizontalHeaderLabels(["Name", "Status"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(23)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for i, name in enumerate(self.names):
            icon = QPixmap(12, 14)
            icon.fill(QColor(CARE_COLORS[i % len(CARE_COLORS)]))
            table.setItem(i, 0, QTableWidgetItem(QIcon(icon), name))
            table.setItem(i, 1, QTableWidgetItem())
            self._status(i)
        table.currentCellChanged.connect(lambda row, *_: self._region_changed(self.names[row]) if row >= 0 else None)
        layout.addWidget(table)
        left.addWidget(panel)
        panel, layout = self._panel()
        bar, tools = _toolbar("Contributing Images")
        self.thumbnail_zoom = zoom_controls(tools, "Contributing Images", 50, 250, 25)
        layout.addWidget(bar)
        self.site_selector = ContributingImages(self._load_channel)
        self.thumbnail_zoom.valueChanged.connect(self.site_selector.resize_tiles)
        layout.addWidget(self.site_selector, 1)
        left.addWidget(panel)
        left.setSizes([200, 410])
        return left

    @staticmethod
    def _panel():
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(1)
        layout.setContentsMargins(0, 0, 0, 0)
        return widget, layout

    def _status(self, row):
        channels = self.result_regions.get(self.names[row], {}).get("channels", [])
        active = [c for c in channels if c.get("type", "Off") != "Off" and c.get("breaks")]
        kind = active[0]["type"] if active else "Off"
        text = LABELS[TYPES.index(kind)] if kind in TYPES else kind
        item = self.region_list.item(row, 1)
        item.setText(text if active else "No Segmentation")
        item.setToolTip(kind if active else "No Segmentation")

    def _image_panel(self):
        panel, layout = self._panel()
        bar, tools = _toolbar("Image View")
        self.zoom = zoom_controls(tools, "Image", 25, 1600, 25)
        self.image_view = SiteImageView(self.zoom)
        self.fit_button = toolbar_action(tools, "Fit", self.image_view.fit)
        self.magnifier = toolbar_action(tools, "Magnifier", self._lens_changed, toggle=True)
        self.magnifier_grid = toolbar_action(tools, "Magnifier Grid", self._lens_changed, toggle=True)
        tools.addStretch()
        layout.addWidget(bar)
        body = QHBoxLayout()
        body.setSpacing(3)
        layout.addLayout(body, 1)
        modes = QVBoxLayout()
        body.addLayout(modes)
        self.zoom_area = _tool(modes, "Zoom In", "Zoom In")
        self.scroll_image = _tool(modes, "Zoom In", "Scroll Image")
        self.scroll_image.setIcon(care_area_hand_icon())
        for button in (self.zoom_area, self.scroll_image):
            button.setCheckable(True)
            button.setAutoExclusive(True)
        self.zoom_area.setChecked(True)
        self.scroll_image.toggled.connect(self.image_view.set_mode)
        self.image_view.set_mode(False)
        modes.addStretch()
        body.addWidget(self.image_view, 1)
        controls = QVBoxLayout()
        controls.setSpacing(1)
        controls.addWidget(QLabel("Show"))
        self.show_care_areas = QCheckBox("Care Areas")
        self.show_segmentation = QCheckBox("Segmentation")
        for button in (self.show_care_areas, self.show_segmentation):
            button.setChecked(True)
            button.toggled.connect(self._render)
            controls.addWidget(button)
        controls.addStretch()
        self.false_colors = QCheckBox("False Colors")
        self.auto_scale = QCheckBox("Auto Scale")
        self.auto_scale.setChecked(True)
        controls.addWidget(self.false_colors)
        controls.addWidget(self.auto_scale)
        scale = QGridLayout()
        scale.setSpacing(2)
        self.scale_sliders, self.scale_values = [], []
        for index, value in enumerate((0, 4095)):
            slider, spin = QSlider(Qt.Horizontal), QSpinBox()
            for control in (slider, spin):
                control.setRange(0, 4095)
                control.setValue(value)
                control.setAccessibleName(("Minimum" if not index else "Maximum") + " display intensity")
                control.setEnabled(False)
            slider.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(self._scale_changed)
            self.scale_sliders.append(slider)
            self.scale_values.append(spin)
            scale.addWidget(slider, 0, index)
            scale.addWidget(spin, 1, index)
        controls.addLayout(scale)
        self.auto_scale.toggled.connect(self._scale_changed)
        self.false_colors.toggled.connect(self._render)
        side = QWidget()
        controls.setContentsMargins(3, 1, 3, 1)
        side.setLayout(controls)
        side.setFixedWidth(165)
        body.addWidget(side)
        return panel

    def _lens_changed(self):
        if self.sender() == self.magnifier_grid and self.magnifier_grid.isChecked():
            self.magnifier.setChecked(True)
        if not self.magnifier.isChecked():
            self.magnifier_grid.setChecked(False)
        self.image_view.magnifier = self.magnifier.isChecked()
        self.image_view.grid = self.magnifier_grid.isChecked()
        self.image_view.update()

    def _scale_changed(self):
        for control in self.scale_sliders + self.scale_values:
            control.setEnabled(not self.auto_scale.isChecked())
        low, high = self.scale_values
        low.setMaximum(high.value()-1)
        high.setMinimum(low.value()+1)
        for slider, spin in zip(self.scale_sliders, self.scale_values):
            slider.setRange(spin.minimum(), spin.maximum())
        self._render()

    def _render(self):
        settings = dict(auto_scale=self.auto_scale.isChecked(), false_colors=self.false_colors.isChecked(),
                        color_scale_min=self.scale_values[0].value(), color_scale_max=self.scale_values[1].value(),
                        show_care=self.show_care_areas.isChecked(), show_segments=self.show_segmentation.isChecked())
        view = self.image_view
        index = self.site_selector.currentIndex()
        if index < 0:
            view.render_site(None, None, settings)
            return
        _, _, images, mask = self.site_selector.entries[index]
        groups = None
        if settings["show_segments"] and self.plot.breaks:
            groups = self.plot.grid.classify(self.plot)
        view.render_site(images[self.current_channel], mask, settings, groups)

    def _map_panel(self):
        panel, layout = self._panel()
        bar, tools = _toolbar("Segmentation Map")
        self.break_buttons = {}
        for name, action in (("Copy", self._copy), ("Paste", self._paste),
                             ("Auto Breaks", self._auto_breaks), ("Delete All", self._delete_all)):
            self.break_buttons[name] = toolbar_action(tools, name, action)
        for name, axis in (("Cut Histogram", "Histogram"), ("Cut X Projection", "X"),
                           ("Cut Y Projection", "Y")):
            self.break_buttons[name] = toolbar_action(tools, name, lambda _, a=axis: self._add_break(a))
        self.map_toolbar = bar
        for name, button in self.break_buttons.items():
            button.setMinimumWidth(28)
            button.setToolTip(name)
        bar.installEventFilter(self)
        tools.addStretch()
        layout.addWidget(bar)
        row = QHBoxLayout()
        row.addWidget(QLabel("Segmentation Type"))
        self.segmentation_type = TypeSelector(self._type_changed)
        row.addWidget(self.segmentation_type)
        row.addStretch()
        layout.addLayout(row)
        body = QHBoxLayout()
        body.setSpacing(3)
        layout.addLayout(body, 1)
        graph, column = self._panel()
        body.addWidget(graph, 1)
        edit = QHBoxLayout()
        edit.setSpacing(3)
        edit.addStretch()
        self.position_label = QLabel("Break Position")
        self.break_position = QDoubleSpinBox()
        self.break_position.setAccessibleName("Break Position")
        self.break_position.valueChanged.connect(self._break_position_changed)
        edit.addWidget(self.position_label)
        edit.addWidget(self.break_position)
        self.break_buttons["Delete Break"] = toolbar_action(edit, "Delete", self._delete_break)
        self.group_label = QLabel("Segment grouping")
        edit.addWidget(self.group_label)
        self.group_buttons = []
        for number in range(8):
            button = QPushButton(str(number))
            button.setAutoDefault(False)
            button.setFixedSize(26, 23)
            button.setCheckable(True)
            button.setAccessibleName(f"Segment Group {number}")
            button.clicked.connect(lambda _, n=number: self._group_changed(n))
            self.group_buttons.append(button)
            edit.addWidget(button)
        self.group_alert = QLabel("!")
        self.group_alert.setAlignment(Qt.AlignCenter)
        self.group_alert.setFixedSize(24, 22)
        self.group_alert.setToolTip("Segment Group IDs must be consecutive from 0 to 7. Do not skip a number.")
        self.alert_timer = QTimer(self)
        self.alert_timer.setInterval(450)
        self.alert_timer.timeout.connect(self._flash_alert)
        edit.addWidget(self.group_alert)
        edit.addStretch()
        column.addLayout(edit)
        self.plot = SegmentationPlot()
        column.addWidget(self.plot, 1)
        controls = QVBoxLayout()
        controls.setContentsMargins(2, 0, 2, 0)
        controls.setSpacing(1)
        self.show_x_plot = QCheckBox("Show X Plot")
        self.show_y_plot = QCheckBox("Show Y Plot")
        self.color_segments = QCheckBox("Color Segments")
        for button, field in ((self.show_x_plot, "show_x"), (self.show_y_plot, "show_y"),
                              (self.color_segments, "color_segments")):
            button.setChecked(getattr(self.plot, field))
            button.toggled.connect(lambda value, key=field: self.plot.set_option(key, value))
            controls.addWidget(button)
        self.break_table = QTableWidget(0, 2)
        self.break_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.break_table.setHorizontalHeaderLabels(["Axis", "Position"])
        self.break_table.verticalHeader().hide()
        self.break_table.verticalHeader().setDefaultSectionSize(21)
        header = self.break_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        self.break_table.setMinimumHeight(55)
        self.break_table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.break_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.break_table.setSelectionMode(QTableWidget.SingleSelection)
        self.break_table.itemSelectionChanged.connect(self._break_selected)
        controls.addWidget(self.break_table, 1)
        self.plot.on_select = self._select_line
        self.plot.on_move = self._drag_break
        self.plot.on_cell = self._select_cell
        self.plot.on_group = self._group_changed
        self.group_id = QSpinBox()
        self.group_id.setRange(0, 7)
        self.group_id.setAccessibleName("Segment Group ID")
        self.group_id.valueChanged.connect(self._group_changed)
        group_row = QHBoxLayout()
        self.id_label = QLabel("Segment Group ID")
        group_row.addWidget(self.id_label)
        group_row.addWidget(self.group_id)
        controls.addLayout(group_row)
        self.projection_controls, projection = self._panel()
        controls.addWidget(self.projection_controls)
        self.source = QComboBox()
        self.source.currentTextChanged.connect(self._source_changed)
        self.source.setAccessibleName("Use Segments From")
        projection.addWidget(QLabel("Use Segments From"))
        projection.addWidget(self.source)
        projection.addWidget(QLabel("Projection Dilation"))
        self.dilation_x, self.dilation_y = QSpinBox(), QSpinBox()
        for axis, spin in (("X", self.dilation_x), ("Y", self.dilation_y)):
            spin.setRange(-64, 64)
            spin.setAccessibleName("Projection Dilation " + axis)
            spin.setToolTip("Positive expands bright segments. Negative expands dark segments.")
            spin.valueChanged.connect(self._dilation_changed)
            axis_row = QHBoxLayout()
            axis_label = QLabel(axis)
            axis_label.setFixedWidth(19)
            axis_label.setBuddy(spin)
            axis_row.addWidget(axis_label)
            axis_row.addWidget(spin, 1)
            projection.addLayout(axis_row)
        projection.addStretch()
        side = QWidget()
        side.setLayout(controls)
        side.setFixedWidth(165)
        body.addWidget(side)
        self.hint = QLabel()
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        row.addWidget(self.hint, 1)
        return panel

    def eventFilter(self, watched, event):
        if watched is getattr(self, "map_toolbar", None) and event.type() == QEvent.Resize:
            self._fit_map_toolbar()
        return super().eventFilter(watched, event)

    def _fit_map_toolbar(self):
        # Preserve the cut labels first, since both projection actions use scissors.
        layout = self.map_toolbar.layout()
        space = self.map_toolbar.width() - layout.itemAt(0).widget().sizeHint().width() - 12
        buttons = [button for name, button in self.break_buttons.items()
                   if name != "Delete Break" and not button.isHidden()]
        space -= len(buttons) * (28 + layout.spacing())
        for button in reversed(buttons):
            extra = button.fontMetrics().horizontalAdvance(button.text()) + 12
            if extra <= space:
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                space -= extra
            else:
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)

    def _ensure_region(self, name):
        region = self.result_regions.setdefault(name, {})
        channels = region.setdefault("channels", [])
        while len(channels) < 3:
            channels.append({"type": "Off", "breaks": [], "dilation": 0, "source": "Own Channel"})
        for channel in channels:
            channel.setdefault("breaks", [])
            channel.setdefault("type", "Off")
        return region

    def select_projection_channel(self):
        """Prefer a configured shared grid, then a PBS/MEBS grid with captured images."""
        candidates = []
        for row, name in enumerate(self.names):
            if not any(not site_mask(self.masks[name], site).isEmpty() for _, site, _ in self.captures):
                continue
            channels = self.result_regions.get(name, {}).get("channels", [])
            candidates.append((3, row, 0))
            for i, channel in enumerate(channels[:3]):
                if channel.get("type") in TYPES[2:]:
                    linked = source_index(channels, i) not in (None, i)
                    priority = 0 if linked else 1 if channel.get("breaks") else 2
                    candidates.append((priority, row, i))
        if candidates:
            _, row, channel = min(candidates)
            self.region_list.selectRow(row)
            self.channel.setCurrentIndex(channel)

    def _region_changed(self, name):
        if not name:
            return
        self.current_region = name
        self._ensure_region(name)
        entries = []
        for number, site, images in self.captures:
            mask = site_mask(self.masks[name], site)
            if not mask.isEmpty():
                entries.append((number, site, images, mask))
        self.site_selector.populate(entries, self.thumbnail_zoom.value())
        if not entries:
            self._load_channel()

    def _channel_changed(self, index):
        self.current_channel = max(0, index)
        self._load_channel()

    def _current(self):
        region = self._ensure_region(self.current_region or "Default")
        return region["channels"][self.current_channel]

    def _load_channel(self):
        if not self.current_region:
            return
        self._loading = True
        channels = self.result_regions[self.current_region]["channels"]
        target = self.current_channel
        configure_sources(self.source, channels, target)
        origin = source_index(channels, target)
        if origin is None:
            origin = target
        channel = effective_channel(channels, target)
        linked = self.plot.read_only = origin != target
        self.plot.drag = None
        if linked:
            self.plot.setToolTip(f"Edit the shared segmentation grid on Channel {origin+1}.")
        else:
            self.plot.setToolTip("Drag a break to move it. Select a segment number and press 0 to 7 to set its group.")
        self.segmentation_type.setCurrentText(channel["type"])
        self.segmentation_type.setEnabled(not linked)
        self.dilation_x.setValue(int(channel.get("dilation_x", channel.get("dilation", 0))))
        self.dilation_y.setValue(int(channel.get("dilation_y", 0)))
        self.hint.setText(source_error(channels, target, channel.get("source", OWN)))
        self.hint.setToolTip(self.hint.text())
        projection = channel["type"] in TYPES[2:]
        self.projection_controls.setVisible(projection or linked)
        for widget in (self.break_table, self.id_label, self.group_id):
            widget.setVisible(not projection and not linked)
        self.break_table.setEnabled(not linked)
        selected_row = self.break_table.currentRow()
        self.break_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.break_table.setRowCount(len(channel["breaks"]))
        for row, item in enumerate(channel["breaks"]):
            axis = item.get("axis", "")
            label = QTableWidgetItem("Hist" if axis == "Histogram" else axis)
            label.setToolTip(axis)
            self.break_table.setItem(row, 0, label)
            self.break_table.setItem(row, 1, QTableWidgetItem(position_label(item)))
        if channel["breaks"] and not linked:
            self.break_table.selectRow(min(max(0, selected_row), len(channel["breaks"]) - 1))
        self._loading = False
        index = self.site_selector.currentIndex()
        if index >= 0:
            _, site, images, mask = self.site_selector.entries[index]
            self.plot.set_site(site, origin+1, images[origin], mask)
        else:
            self.plot.image = self.plot.site_key = None
            self.plot.histogram = [0] * 256
            self.plot.projections = self.plot.edges = {}
        self.plot.set_channel(channel)
        self._check_groups()
        self._status(self.names.index(self.current_region))
        self._render()
        self.plot.update()
        self._update_break_actions(channel["type"])
        self._break_selected()

    def _update_break_actions(self, segmentation_type):
        median = segmentation_type == "Median Based Segmentation"
        projection = segmentation_type in {
            "Projection Based Segmentation",
            "Median-Edge Based Segmentation",
        }
        self.break_buttons["Cut Histogram"].setEnabled(median)
        self.break_buttons["Cut X Projection"].setEnabled(projection)
        self.break_buttons["Cut Y Projection"].setEnabled(projection)
        self.break_buttons["Auto Breaks"].setEnabled(segmentation_type == TYPES[2] and self.plot.image is not None)
        self.break_buttons["Cut Histogram"].setVisible(not projection)
        for axis in ("X", "Y"):
            self.break_buttons[f"Cut {axis} Projection"].setVisible(projection)
        self._fit_map_toolbar()
        self.show_x_plot.setEnabled(median or projection)
        self.show_y_plot.setEnabled(projection)
        self.dilation_x.setEnabled(projection)
        self.dilation_y.setEnabled(projection)
        self.break_buttons["Delete All"].setEnabled(bool(self.plot.breaks))
        self.break_buttons["Copy"].setEnabled(bool(self.plot.breaks))
        self.break_buttons["Paste"].setEnabled(bool(self.break_clipboard)
                                                and self.break_clipboard["type"] == segmentation_type)

        if self.plot.read_only:
            for button in self.break_buttons.values():
                button.setEnabled(False)

    def _flash_alert(self):
        color = "#ba1616" if "#ba1616" not in self.group_alert.styleSheet() else "#ee8420"
        self.group_alert.setStyleSheet(f"background: {color}; color: white; font-weight: bold;")

    def _check_groups(self):
        invalid = not valid_groups(self.plot.grid.groups)
        self.group_alert.setVisible(invalid)
        if invalid:
            self._flash_alert()
            self.alert_timer.start()
        else:
            self.alert_timer.stop()

    def _select_line(self, index):
        self.break_table.selectRow(index)
        self._break_selected()

    def _select_cell(self, index):
        self.break_table.clearSelection()
        self.plot.cell = index
        self._edit_controls()
        self.plot.setFocus()

    def _edit_controls(self):
        selected = self.plot.selected
        cell = self.plot.cell
        for widget in (self.position_label, self.break_position, self.break_buttons["Delete Break"]):
            widget.setVisible(selected >= 0)
            widget.setEnabled(selected >= 0)
        self.group_label.setVisible(cell >= 0)
        self.group_id.setEnabled(selected >= 0 or cell >= 0)
        if cell < 0 and selected >= 0:
            cell_index = self.plot.grid.high_side(selected)
        else:
            cell_index = cell
        group = self.plot.grid.groups[cell_index] if cell_index >= 0 else 0
        self.group_id.blockSignals(True)
        self.group_id.setValue(group)
        self.group_id.blockSignals(False)
        for n, button in enumerate(self.group_buttons):
            button.setVisible(cell >= 0)
            button.setChecked(n == group)
        self.plot.update()

    def _break_selected(self):
        if self._loading:
            return
        row = self.break_table.currentRow()
        grid = self.plot.grid
        enabled = not self.plot.read_only and 0 <= row < len(grid.breaks) and bool(self.break_table.selectedItems())
        self.plot.selected = row if enabled else -1
        self.plot.cell = -1
        self._edit_controls()
        if not enabled:
            return
        item = grid.breaks[row]
        hist = item["axis"] == "Histogram"
        self._position_scale = 4095 if hist else 1
        low, high = grid.limits(row)
        step = 1 if hist else .001
        spin = self.break_position
        spin.blockSignals(True)
        spin.setDecimals(0 if hist else 3)
        spin.setRange(round(low*self._position_scale, spin.decimals())+step,
                      round(high*self._position_scale, spin.decimals())-step)
        spin.setSingleStep(step)
        spin.setValue(item["position"]*self._position_scale)
        spin.blockSignals(False)

    def _drag_break(self, position):
        self.break_position.setValue(position*self._position_scale)

    def _break_position_changed(self, value):
        row = self.plot.selected
        if row < 0 or self._loading:
            return
        item = self.plot.breaks[row]
        item["position"] = value/self._position_scale
        self.break_table.item(row, 1).setText(position_label(item))
        self.plot.set_channel(self._current())
        self._render()

    def _group_changed(self, value):
        if self._loading or self.plot.read_only:
            return
        grid = self.plot.grid
        index = self.plot.cell
        if index < 0 and self.plot.selected >= 0:
            index = grid.high_side(self.plot.selected)
        if index >= 0:
            grid.groups[index] = int(value)
            grid.store()
            self._edit_controls()
            self._check_groups()
            self._render()

    def _type_changed(self, value):
        if self._loading:
            return
        region = self._ensure_region(self.current_region)
        active_types = {
            channel["type"] for channel in region["channels"]
            if channel["type"] != "Off" and channel is not self._current()
        }
        if value != "Off" and active_types and value not in active_types:
            QMessageBox.warning(
                self,
                "Segmentation Type",
                "All enabled channels in a region must use the same Segmentation Type.",
            )
            self._loading = True
            self.segmentation_type.setCurrentText(self._current()["type"])
            self._loading = False
            return
        current = self._current()
        if current["type"] != value:
            current.update(type=value, breaks=[], segment_groups=[0], source="Own Channel",
                           dilation=0, dilation_x=0, dilation_y=0)
            self._load_channel()

    def _source_changed(self, value):
        if self._loading:
            return
        channels = self.result_regions[self.current_region]["channels"]
        error = source_error(channels, self.current_channel, value)
        if not error:
            self._current()["source"] = value
        self._load_channel()
        if error:
            self.hint.setText(error)
            self.hint.setToolTip(error)

    def _dilation_changed(self, value):
        if not self._loading:
            values = dict(dilation=self.dilation_x.value(), dilation_x=self.dilation_x.value(),
                          dilation_y=self.dilation_y.value())
            self._current().update(values)
            self.plot.grid.channel.update(values)
            self._render()

    def _add_break(self, axis):
        channel = self._current()
        if channel["type"] == "Off":
            QMessageBox.warning(self, "Segmentation Map", "Select a Segmentation Type first.")
            return
        if channel["type"] == "Median Based Segmentation" and axis != "Histogram":
            QMessageBox.warning(self, "Segmentation Map", "Median-based segmentation uses Cut Histogram.")
            return
        if channel["type"] != "Median Based Segmentation" and axis == "Histogram":
            QMessageBox.warning(self, "Segmentation Map", "Projection-based segmentation uses Cut X or Cut Y Projection.")
            return
        if not SegmentMap(channel).insert(axis, cell=self.plot.cell):
            self.hint.setText("No space for another break.")
            return
        self._load_channel()
        self.break_table.selectRow(len(channel["breaks"]) - 1)

    def _auto_breaks(self):
        if self._current()["type"] != TYPES[2] or self.plot.image is None:
            return
        channel = self._current()
        channel.update(breaks=[], segment_groups=[0])
        for axis in ("X", "Y"):
            position, dilation = self.plot.estimate(axis)
            SegmentMap(channel).insert(axis, position)
            channel["dilation_" + axis.lower()] = dilation
        channel["dilation"] = channel["dilation_x"]
        self._load_channel()
        self.hint.setText("Single-site estimate. Review both axes.")
        self.hint.setToolTip("Review breaks and dilations on other sites before accepting these estimates.")

    def _delete_break(self):
        if self.plot.selected >= 0:
            self.plot.grid.remove(self.plot.selected)
            self._load_channel()

    def _delete_all(self):
        self._current().update(breaks=[], segment_groups=[0])
        self._load_channel()

    def _copy(self):
        self.break_clipboard = deepcopy(dict(type=self.plot.segmentation_type, breaks=self.plot.breaks,
                                             segment_groups=self.plot.grid.groups))
        self._update_break_actions(self._current()["type"])

    def _paste(self):
        if self.break_clipboard and self.break_clipboard["type"] == self._current()["type"]:
            self._current().update(deepcopy(self.break_clipboard))
            self._load_channel()

    def _finish(self):
        errors = validate_segmentation_regions(self.result_regions)
        if errors:
            QMessageBox.warning(self, "Segmentation Setup", "\n".join(errors))
            return
        self.accept()

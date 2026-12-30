"""Select die sites and review their simulated segmentation channel images."""

import base64
from math import ceil, log2

from ...qt_compat import (
    QAction, QBuffer, QCheckBox, QColor, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QIODevice,
    QHeaderView, QImage, QLabel, QMenu, QMessageBox, QPainter, QPen, QPixmap, QProgressBar,
    QPushButton, QScrollArea, QSize, QSizePolicy, QSlider, QSplitter, QTableWidget,
    QTableWidgetItem, QTimer, Qt, QToolButton, QVBoxLayout, QWidget,
)
from ...recipe_store import capture_paths, default_recipes_root
from ...simulation_imaging import simulated_die_image
from ...photo_wafer import photo_die
from ..wafer_alignment.dialogs import alignment_stage_step, install_alignment_move_pad
from .care_areas import (
    CareAreaCanvas, CareAreasDialog, care_area_command_icon, care_area_hand_icon, die_view_icon,
    normalized_care_area_state,
)
from .die_view_show import DieViewShowMenu
from .measuring_tape import TapeLegend
from .nanopoint import nanopoint_tool_icon


def site_bounds(site):
    """Coordinates in the shared 512-pixel die, including edge clamping."""
    x, y = (max(0, min(round(site[axis] * 512) - 48, 416)) for axis in ("x", "y"))
    return x, y, 96, 96


def site_image(site, channel):
    """Reproduce a captured crop from the recipe coordinates."""
    die = photo_die(site, channel) or simulated_die_image(channel)
    return die.copy(*site_bounds(site))


def _encode_image(image):
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError("Could not encode the channel image.")
    return base64.b64encode(buffer.data()).decode("ascii")


def load_capture(record, images_root):
    if "image_set" in record:
        paths = capture_paths(images_root or default_recipes_root().parent / "Images", record["image_set"])
        images = tuple(QImage(str(path), "PNG") for path in paths)
    else:
        try:
            images = tuple(QImage.fromData(base64.b64decode(data, validate=True), "PNG")
                           for data in record.get("pending_images", ()))
        except (ValueError, TypeError):
            return ()
    if len(images) != 3 or any(im.isNull() or im.size() != images[0].size() for im in images):
        return ()
    return images


def load_site_images(site, images_root):
    if not site.get("grabbed"):
        return ()
    if "image_set" in site or "pending_images" in site:
        images = load_capture(site, images_root)
    else:
        # Older simulator recipes only stored coordinates.
        images = tuple(site_image(site, channel) for channel in (1, 2, 3))
    if len(images) != 3 or any(image.size() != QSize(96, 96) for image in images):
        return ()
    return images


class SitePreview(QLabel):
    """A selectable stack of channel thumbnails for one marked site."""

    def __init__(self, row, select):
        super().__init__()
        self.row = row
        self.select = select
        self.setAlignment(Qt.AlignCenter)
        self.setAccessibleName(f"Site {row + 1}")
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.select(self.row)
        else:
            super().mousePressEvent(event)


class ImageGallery(QScrollArea):
    def __init__(self):
        super().__init__()
        self.tiles = []
        self.grid = QGridLayout()
        self.grid.setContentsMargins(3, 3, 3, 3)
        self.grid.setSpacing(4)
        contents = QWidget()
        contents.setLayout(self.grid)
        contents.setStyleSheet("background: white;")
        self.setWidget(contents)
        self.setStyleSheet("QScrollArea { background: white; border: 1px solid #aaa69d; }")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        if not self.tiles:
            self.widget().resize(0, 0)
            return
        columns = max(1, (self.viewport().width() - 2) // (self.tiles[0].width() + 4))
        for row, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, *divmod(row, columns))
            tile.show()
        self.grid.activate()
        self.widget().resize(self.grid.sizeHint())


class SiteCanvas(CareAreaCanvas):
    view_background = "#808080"

    def __init__(self, state, sites, wafer_map, on_position, on_zoom, on_measured):
        super().__init__(state, None, None, on_measured, wafer_map=wafer_map,
                         on_stage_moved=on_position, on_zoom=on_zoom)
        self.sites = sites
        self.selected_row = -1
        self.show_image = bool(state.get("photo_rect"))
        self.placing_groups = True
        self.horizontal_scroll.hide()
        self.vertical_scroll.hide()
        self.setContentsMargins(12, 12, 12, 12)
        self.setCursor(Qt.CrossCursor)
        self.before_drag = None

    @staticmethod
    def _build_simulated_die_image(width, height):
        return QPixmap.fromImage(simulated_die_image(1))

    def _view_size(self):
        rect = self.contentsRect()
        width, height = self.state["die_size_um"]
        scale = min(rect.width() / width, rect.height() / height) * self.zoom
        return max(1, width * scale), max(1, height * scale)

    def _inspect_point(self, pos, position):
        self.set_stage_position(*position)

    def _snap_points(self):
        yield from super()._snap_points()
        for site in self.sites:
            yield site["x"], site["y"]

    def mouseReleaseEvent(self, event):
        # Rectangle zoom changes the center before invoking the zoom callback.
        self.before_drag = self.view_center
        super().mouseReleaseEvent(event)
        self.before_drag = None

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setClipRect(self.contentsRect().adjusted(-6, -6, 6, 6))
        for index, site in enumerate(self.sites):
            x, y = map(round, self._to_view(site["x"], site["y"]))
            color = "#00ffff" if index == self.selected_row else "#ffdc26"
            painter.setPen(QPen(QColor("#171717"), 3))
            painter.drawRect(x - 5, y - 5, 10, 10)
            painter.setPen(QPen(QColor(color), 1))
            painter.drawRect(x - 5, y - 5, 10, 10)
            painter.fillRect(x + 9, y + 7, 24, 16, QColor("#292929"))
            painter.drawText(x + 12, y + 20, str(index + 1))
        painter.end()


def _toolbar(title):
    bar = QFrame()
    bar.setObjectName("siteToolbar")
    bar.setStyleSheet("""
        #siteToolbar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                       stop:0 #f3f1ec, stop:1 #cecbc4); border: 1px solid #aaa69d; }
        #siteToolbar QLabel { background: transparent; }
        #siteToolbar QLabel#title { padding: 0 8px; border-right: 1px solid #a49f97; font-weight: 600; }
    """)
    layout = QHBoxLayout(bar)
    layout.setContentsMargins(1, 1, 4, 1)
    layout.setSpacing(3)
    label = QLabel(title)
    label.setObjectName("title")
    layout.addWidget(label)
    return bar, layout


def _tool(layout, icon, name=None):
    button = QToolButton()
    button.setAutoRaise(True)
    button.setFixedSize(27, 27)
    button.setIcon(die_view_icon(icon))
    button.setIconSize(QSize(22, 22))
    button.setToolTip(name or icon)
    button.setAccessibleName(name or icon)
    layout.addWidget(button)
    return button


class MarkSitesTools:
    """Common die-map toolbar, zoom history, measurement and visibility controls."""
    def _mark_toolbar(self):
        bar, tools = _toolbar("Mark Sites")
        tools.addWidget(QLabel("Zoom"))
        self.zoom_out_button = _tool(tools, "Zoom Out")
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.sliderPressed.connect(self._start_zoom_drag)
        self.zoom_slider.setRange(-200, ceil(100 * log2(209)))
        self.zoom_slider.setMaximumWidth(148)
        self.zoom_slider.setAccessibleName("Mark Sites zoom")
        tools.addWidget(self.zoom_slider, 1)
        self.zoom_in_button = _tool(tools, "Zoom In")
        self.zoom_value = QComboBox()
        self.zoom_value.setEditable(True)
        self.zoom_value.lineEdit().setReadOnly(True)
        self.zoom_value.setFixedWidth(76)
        for percent in CareAreasDialog.ZOOM_PERCENTAGES:
            self.zoom_value.addItem(f"x{percent / 100:g}", percent)
        tools.addWidget(self.zoom_value)
        self.fit_button = _tool(tools, "Zoom to Fit")
        self.undo_button = _tool(tools, "Undo", "Previous zoom")
        self.redo_button = _tool(tools, "Redo", "Next zoom")
        self.undo_button.clicked.connect(lambda: self._restore_zoom(self.zoom_history, self.zoom_forward))
        self.redo_button.clicked.connect(lambda: self._restore_zoom(self.zoom_forward, self.zoom_history))
        self.zoom_in_button.clicked.connect(lambda: self.set_zoom_percent(self.canvas.zoom * 125))
        self.zoom_out_button.clicked.connect(lambda: self.set_zoom_percent(self.canvas.zoom * 80))
        self.zoom_value.currentIndexChanged.connect(lambda i: self.set_zoom_percent(self.zoom_value.itemData(i)))
        self.zoom_slider.valueChanged.connect(lambda v: self.set_zoom_percent(100 * 2 ** (v / 100)))
        self.fit_button.clicked.connect(lambda: self.set_zoom_percent(100, fit=True))
        tools.addStretch()
        self.measure = _tool(tools, "Measuring Tape Tool")
        self.measure.setCheckable(True)
        self.measure.toggled.connect(self._measurement)
        self.show_button = QToolButton()
        self.show_button.setText("Show")
        self.show_button.setIcon(die_view_icon("Show"))
        self.show_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.show_button.setPopupMode(QToolButton.InstantPopup)
        self.show_button.setAutoRaise(True)
        self.show_button.setMenu(self._show_menu())
        tools.addWidget(self.show_button)
        return bar

    def _start_zoom_drag(self):
        self._slider_recorded = False

    def _sync_zoom(self):
        percent = round(self.canvas.zoom * 100)
        for widget in (self.zoom_slider, self.zoom_value):
            widget.blockSignals(True)
        self.zoom_value.setCurrentIndex(self.zoom_value.findData(percent))
        self.zoom_value.setEditText(f"x{percent / 100:g}")
        self.zoom_slider.setValue(round(100 * log2(self.canvas.zoom)))
        for widget in (self.zoom_slider, self.zoom_value):
            widget.blockSignals(False)
        self.undo_button.setEnabled(bool(self.zoom_history))
        self.redo_button.setEnabled(bool(self.zoom_forward))
        self.zoom_out_button.setEnabled(percent > 25)
        self.zoom_in_button.setEnabled(percent < 20900)

    def set_zoom_percent(self, percent, *, fit=False):
        previous = (round(self.canvas.zoom * 100), self.canvas.before_drag or self.canvas.view_center)
        if fit:
            self.canvas.view_center = (0.5, 0.5)
        percent = max(25, min(20900, round(percent)))
        self.canvas.set_zoom(percent)
        if previous != (percent, self.canvas.view_center):
            if not self.zoom_slider.isSliderDown() or not self._slider_recorded:
                self.zoom_history.append(previous)
                self._slider_recorded = True
            self.zoom_forward.clear()
        self._sync_zoom()

    def _restore_zoom(self, source, destination):
        destination.append((round(self.canvas.zoom * 100), self.canvas.view_center))
        percent, self.canvas.view_center = source.pop()
        self.canvas.set_zoom(percent)
        self._sync_zoom()

    def _show_menu(self):
        def toggle(label, checked=True):
            action = QAction(label, self.show_button)
            action.setCheckable(True)
            action.setChecked(checked)
            action.toggled.connect(self._update_view)
            return action

        self.show_rulers_action = toggle("Show rulers", False)
        self.show_tooltips_action = toggle("Show position tooltips")
        self.show_info_action = toggle("Show information bar")
        self.show_image_action = toggle("Show Die Image", self.canvas.show_image)
        self.show_care_areas_action = toggle("Show Care Areas")
        menu = DieViewShowMenu(
            self.show_button,
            [("rulers", self.show_rulers_action), ("tips", self.show_tooltips_action),
             ("info", self.show_info_action)],
            [("die_image", "Die Image", self.show_image_action),
             ("care_area", "Care Area", self.show_care_areas_action)],
            self.state, self._set_layer_opacity,
        )
        self.opacity_sliders = menu.sliders
        self.show_menu = menu
        return menu

    def _set_layer_opacity(self, value, layer):
        self.state[f"{layer}_opacity"] = value
        self.canvas.update()

    def _update_view(self):
        self.canvas.show_rulers = self.show_rulers_action.isChecked()
        self.canvas.show_position_tooltips = self.show_tooltips_action.isChecked()
        self.canvas.show_image = self.show_image_action.isChecked()
        self.canvas.show_care_areas = self.show_care_areas_action.isChecked()
        margin = 28 if self.canvas.show_rulers else 12
        self.canvas.setContentsMargins(margin, margin, 12, 12)
        show_info = self.show_info_action.isChecked()
        self.navigation_info.setVisible(show_info and not self.measure.isChecked())
        self.tape_legend.setVisible(show_info and self.measure.isChecked())
        self.canvas.sync_scrollbars()

    def _measurement(self, enabled):
        self.canvas.measurement_enabled = enabled
        self.canvas.clear_tape()
        self._update_view()


class SegmentationImageGrabDialog(QDialog, MarkSitesTools):
    def __init__(self, sites, parent=None, *, care_state=None, wafer_map=None, die_size_um=None, images_root=None):
        super().__init__(parent)
        self.setWindowTitle("Segmentation Image Grab")
        self.resize(1120, 710)
        self.result_sites = [dict(site) for site in sites or []]
        self.patches = [load_site_images(site, images_root) for site in self.result_sites]
        for site, patches in zip(self.result_sites, self.patches):
            if not patches:
                site["grabbed"] = False
        self.capture_timer = QTimer(self)
        self.capture_timer.setInterval(240)
        self.capture_timer.timeout.connect(self._capture_channel)
        self.finished.connect(self.capture_timer.stop)
        self.targets = []
        self.capture_issue = ""
        self.captured = False
        self.state = normalized_care_area_state(care_state)
        if die_size_um:
            self.state["die_size_um"] = list(die_size_um)
        self.current_position = [0., 0.]
        self.zoom_history = []
        self.zoom_forward = []
        self.tape_legend = TapeLegend()
        self.canvas = SiteCanvas(self.state, self.result_sites, wafer_map, self._position_changed,
                                 self.set_zoom_percent, self._on_measured)
        self.canvas.set_stage_position(*self.current_position, notify=False)
        root = QVBoxLayout(self)
        root.setContentsMargins(3, 3, 3, 3)
        root.setSpacing(4)
        self.panes = QSplitter(Qt.Horizontal)
        self.panes.setChildrenCollapsible(False)
        self.panes.addWidget(self._mark_panel())
        self.right_panes = QSplitter(Qt.Vertical)
        self.right_panes.setChildrenCollapsible(False)
        self.right_panes.addWidget(self._site_panel())
        self.right_panes.addWidget(self._images_panel())
        self.right_panes.setSizes([280, 360])
        self.panes.addWidget(self.right_panes)
        self.panes.setSizes([820, 300])
        root.addWidget(self.panes, 1)
        root.addLayout(self._footer())
        self._refresh(0)
        self._sync_zoom()

    def _mark_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._mark_toolbar())
        viewport = QGridLayout()
        viewport.setContentsMargins(0, 0, 0, 0)
        viewport.addWidget(self.canvas, 0, 0)
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge)
        self.move_pad.step.insertItems(0, ["0.1 µm", "0.5 µm", "1 µm", "2 µm", "5 µm"])
        self.move_pad.step.setCurrentIndex(3)
        viewport.addWidget(self.move_pad, 0, 0, Qt.AlignBottom | Qt.AlignLeft)
        layout.addLayout(viewport, 1)
        self.instructions = QFrame()
        self.instructions.setObjectName("siteInstructions")
        self.instructions.setStyleSheet("#siteInstructions { background: #e4e0d8; border: 1px solid #928f86; border-radius: 9px; }")
        box = QVBoxLayout(self.instructions)
        box.setContentsMargins(12, 5, 12, 7)
        box.setSpacing(4)
        self.instructions_text = QLabel()
        self.instructions_text.setWordWrap(True)
        box.addWidget(self.instructions_text)
        row = QHBoxLayout()
        self.previous = QPushButton("Back")
        self.previous.clicked.connect(lambda: self._navigate_site(-1))
        self.mark = QPushButton(care_area_hand_icon(), "Mark New Site")
        self.mark.clicked.connect(self._mark)
        self.next_site = QPushButton("Next")
        self.next_site.clicked.connect(lambda: self._navigate_site(1))
        self.modify = QPushButton("Modify Site")
        self.modify.clicked.connect(self._modify)
        self.delete = QPushButton("Delete")
        self.delete.clicked.connect(self._delete)
        for button in (self.previous, self.mark, self.next_site, self.modify, self.delete):
            row.addWidget(button)
        box.addLayout(row)
        strip = QFrame()
        strip.setStyleSheet("QFrame#strip { background: #808080; }")
        strip.setObjectName("strip")
        bottom = QHBoxLayout(strip)
        bottom.setContentsMargins(4, 2, 4, 4)
        bottom.addWidget(self.instructions, 0, Qt.AlignCenter)
        layout.addWidget(strip)
        self.navigation_info = QLabel(" Drag to zoom     Middle drag to pan     Shift + click to move stage     Ctrl + click to snap")
        self.navigation_info.setMinimumHeight(22)
        self.navigation_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.navigation_info)
        layout.addWidget(self.tape_legend)
        self.tape_legend.hide()
        return panel


    def _on_measured(self, reading):
        self.tape_legend.set_reading(reading)
        self._image_status()

    def _nudge(self, dx, dy):
        step = alignment_stage_step(self.move_pad.step.currentText())
        width, height = self.state["die_size_um"]
        x, y = self.current_position
        self.canvas.set_stage_position(x + dx * step / width, y + dy * step / height)

    def _site_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar, tools = _toolbar("Selected Sites")
        bar.findChild(QLabel, "title").setWordWrap(True)
        self.delete_all = QPushButton("Delete All Sites")
        self.delete_all.clicked.connect(self._delete_all)
        tools.addWidget(self.delete_all)
        tools.addStretch()
        layout.addWidget(bar)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Name", "Coordinates (µm)"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.currentCellChanged.connect(self._select_site)
        self.table.cellClicked.connect(self._select_site)
        layout.addWidget(self.table)
        return panel

    def _position_changed(self, position):
        self.current_position = list(position)
        row = self.table.currentRow()
        if row >= 0 and not self.targets:
            site = self.result_sites[row]
            self.modify.setEnabled(tuple(position) != (site["x"], site["y"]))

    def _navigate_site(self, offset):
        self.table.selectRow(self.table.currentRow() + offset)

    def _select_site(self, row):
        self.canvas.selected_row = row
        self.previous.setEnabled(row > 0)
        self.next_site.setEnabled(0 <= row < len(self.result_sites) - 1)
        self.delete.setEnabled(row >= 0 and not self.targets)
        self.modify.setEnabled(False)
        if row >= 0:
            site = self.result_sites[row]
            self.canvas.set_stage_position(site["x"], site["y"])
        self.canvas.update()
        self._highlight_preview()

    def _select_preview(self, row):
        if self.table.currentRow() == row:
            self._select_site(row)
        else:
            self.table.selectRow(row)

    def _mark(self):
        x, y = self.current_position
        self.result_sites.append({"x": x, "y": y, "grabbed": False})
        self.patches.append(())
        self._refresh(len(self.result_sites) - 1)

    def _modify(self):
        row = self.table.currentRow()
        x, y = self.current_position
        self.result_sites[row].update(x=x, y=y, grabbed=False)
        for key in ("image_id", "image_set", "pending_images"):
            self.result_sites[row].pop(key, None)
        self.patches[row] = ()
        self._refresh(row)

    def _delete(self):
        row = self.table.currentRow()
        self.result_sites.pop(row)
        self.patches.pop(row)
        for number, site in enumerate(self.result_sites, 1):
            if site.get("grabbed"):
                site["image_id"] = f"SEG-{number:03d}"
        self._refresh(row)

    def _delete_all(self):
        self.result_sites.clear()
        self.patches.clear()
        self._refresh(-1)

    def update_capture_access(self, issue):
        self.capture_issue = issue
        if issue and self.targets:
            self._stop_capture()
            return
        self._update_instructions()
        for button in (self.grab, self.grab_options):
            button.setEnabled(bool(self.result_sites) and not issue and not self.targets)
            button.setToolTip(issue or ("Mark a site first." if not self.result_sites else ""))

    def _refresh(self, row):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.result_sites))
        width, height = self.state["die_size_um"]
        for i, site in enumerate(self.result_sites):
            name = QTableWidgetItem(f"Site {i + 1}")
            name.setToolTip(site.get("image_id", "Available") if site.get("grabbed") else "Unavailable")
            self.table.setItem(i, 0, name)
            coordinates = f"({site['x'] * width:.2f}, {(1 - site['y']) * height:.2f})"
            self.table.setItem(i, 1, QTableWidgetItem(coordinates))
        row = min(row, len(self.result_sites) - 1)
        if row >= 0:
            self.table.selectRow(row)
        self.table.blockSignals(False)
        self.delete_all.setEnabled(bool(self.result_sites))
        self.update_capture_access(self.capture_issue)
        self._refresh_image_summary()
        self._select_site(row)


    def _images_panel(self):
        panel = QWidget()
        panel.setMinimumWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        bar, tools = _toolbar("Images")
        tools.addWidget(QLabel("Zoom"))
        out_button = _tool(tools, "Zoom Out", "Zoom out of image")
        self.image_zoom = QSlider(Qt.Horizontal)
        self.image_zoom.setAccessibleName("Image zoom")
        self.image_zoom.setRange(50, 400)
        self.image_zoom.setValue(100)
        tools.addWidget(self.image_zoom, 1)
        in_button = _tool(tools, "Zoom In", "Zoom into image")
        out_button.clicked.connect(lambda: self.image_zoom.setValue(self.image_zoom.value() - 25))
        in_button.clicked.connect(lambda: self.image_zoom.setValue(self.image_zoom.value() + 25))
        self.image_zoom.valueChanged.connect(self._refresh_image_summary)
        layout.addWidget(bar)
        self.image_scroll = ImageGallery()
        self.previews = self.image_scroll.tiles
        self.preview = None
        layout.addWidget(self.image_scroll, 1)
        self.image_options = QWidget()
        options = QHBoxLayout(self.image_options)
        options.setContentsMargins(0, 0, 0, 0)
        self.image_channel = QComboBox()
        self.image_channel.addItems(["Channel 1", "Channel 2", "Channel 3", "All Channels"])
        self.image_channel.setCurrentIndex(3)
        self.image_mode = QComboBox()
        self.image_mode.addItems(["Raw", "Segmented", "Overlay", "Blink"])
        self.show_overlay = QCheckBox("Labels")
        self.show_overlay.setChecked(True)
        self.show_overlay.toggled.connect(self._refresh_image_summary)
        for combo in (self.image_channel, self.image_mode):
            combo.currentIndexChanged.connect(self._refresh_image_summary)
            options.addWidget(combo, 1)
        options.addWidget(self.show_overlay)
        layout.addWidget(self.image_options)
        self.images = QLabel()
        self.images.setAlignment(Qt.AlignCenter)
        self.images.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.images)
        self.blink = QTimer(self)
        self.blink.setInterval(500)
        self.blink.timeout.connect(self._refresh_image_summary)
        self.blink_on = False
        return panel

    def _image_status(self):
        reading = self.canvas.tape_reading
        status = f"{self.image_channel.currentText()}    Zoom {self.image_zoom.value()}%"
        if self.measure.isChecked():
            status += f"    Distance {reading.distance if reading else 0:.2f} µm"
        self.images.setText(status)

    def _highlight_preview(self):
        row = self.table.currentRow()
        self.preview = self.previews[row] if 0 <= row < len(self.previews) else None
        for index, tile in enumerate(self.previews):
            color = "#4575ad" if index == row else "transparent"
            tile.setStyleSheet(f"border: 1px solid {color};")
        if self.preview is not None:
            self.image_scroll.ensureWidgetVisible(self.preview, 0, 0)
        self._update_instructions()

    def _update_instructions(self):
        if self.targets:
            text = "Grabbing images. Click Abort to stop."
        elif self.capture_issue:
            text = self.capture_issue
        elif any(not images for images in self.patches):
            text = "Click Grab Images for unavailable sites."
        elif self.result_sites:
            text = "Select a site to modify or delete it."
        else:
            text = "Select a marked site to change its location."
        self.instructions_text.setText(
            "<b>Instructions</b><br>1. Position with Move Stage or Shift + click."
            "<br>2. Click Mark New Site to add the location.<br>3. " + text
        )

    def _thumbnail(self, row, channels, mode, width):
        height = width // 4 if len(channels) > 1 else width
        stride = height + 6
        pixmap = QPixmap(width, stride * len(channels) + 20)
        pixmap.fill(Qt.white)
        painter = QPainter(pixmap)
        try:
            if not self.patches[row]:
                painter.setPen(QColor("#646464"))
                painter.drawText(0, 0, width, pixmap.height() - 20, Qt.AlignCenter, "Unavailable")
            else:
                for index, channel in enumerate(channels):
                    patch = self.patches[row][channel - 1]
                    top = index * stride
                    # Keep the full-resolution patch in single-channel view.
                    if len(channels) > 1:
                        patch = patch.copy(0, 36, 96, 24)
                    painter.drawImage(0, top, patch.scaled(width, height))
                    if mode in ("Segmented", "Overlay"):
                        mask = patch.convertToFormat(QImage.Format_Mono, Qt.ThresholdDither)
                        mask.setColor(1, QColor("#00ffff").rgba())
                        painter.setOpacity(0.45 if mode == "Overlay" else 1.0)
                        painter.drawImage(0, top, mask.scaled(width, height))
                        painter.setOpacity(1.0)
                    if self.show_overlay.isChecked():
                        painter.fillRect(width - 32, top + height - 15, 32, 18, QColor("#36414c"))
                        painter.setPen(Qt.white)
                        painter.drawText(width - 32, top + height - 15, 32, 18, Qt.AlignCenter, f"Ch{channel}")
            painter.setPen(Qt.black)
            painter.drawText(0, pixmap.height() - 20, width, 20, Qt.AlignCenter, f"Site {row + 1}")
        finally:
            painter.end()
        return pixmap

    def _refresh_image_summary(self):
        available = any(self.patches)
        self.image_options.setVisible(available)
        self.images.setVisible(available)
        self._image_status()
        mode = self.image_mode.currentText()
        if available and mode == "Blink":
            self.blink_on = not self.blink_on
            self.blink.start()
            mode = "Segmented" if self.blink_on else "Raw"
        else:
            self.blink.stop()
        while len(self.previews) > len(self.result_sites):
            tile = self.previews.pop()
            self.image_scroll.grid.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        selected = self.image_channel.currentIndex() + 1
        channels = [selected] if selected <= 3 else [1, 2, 3]
        width = round(130 * self.image_zoom.value() / 100)
        for row in range(len(self.result_sites)):
            if row == len(self.previews):
                self.previews.append(SitePreview(row, self._select_preview))
            tile = self.previews[row]
            pixmap = self._thumbnail(row, channels, mode, width)
            tile.setPixmap(pixmap)
            tile.setFixedSize(pixmap.width() + 2, pixmap.height() + 2)
            tile.setAccessibleDescription("Available" if self.patches[row] else "Unavailable")
            tile.setToolTip("Select a channel to view the full image." if self.patches[row]
                            else "Unavailable. Click Grab Images to capture this site.")
        self.image_scroll.arrange()
        self._highlight_preview()

    def _footer(self):
        layout = QHBoxLayout()
        layout.addStretch()
        self.progress = QProgressBar()
        self.progress.setFixedWidth(132)
        self.abort = QPushButton(care_area_command_icon("Cancel"), "Abort")
        self.abort.clicked.connect(self._abort)
        for widget in (self.progress, self.abort):
            layout.addWidget(widget)
            widget.hide()
        split = QHBoxLayout()
        split.setSpacing(0)
        self.grab = QPushButton(nanopoint_tool_icon("Grab Images"), "Grab Images")
        self.grab.clicked.connect(lambda: self._grab(False))
        self.grab_options = QToolButton()
        self.grab_options.setAccessibleName("Grab options")
        self.grab_options.setPopupMode(QToolButton.InstantPopup)
        self.grab_options.setFixedSize(20, 30)
        menu = QMenu(self.grab_options)
        menu.addAction("Grab Missing Images", lambda: self._grab(False))
        menu.addAction("Re-Grab all Images", lambda: self._grab(True))
        self.grab_options.setMenu(menu)
        self.grab.setMinimumSize(116, 30)
        split.addWidget(self.grab)
        split.addWidget(self.grab_options)
        layout.addLayout(split)
        self.finish = QPushButton(care_area_command_icon("Finish"), "Finish")
        self.finish.clicked.connect(self._finish)
        cancel = QPushButton(care_area_command_icon("Cancel"), "Cancel")
        cancel.clicked.connect(self.reject)
        for button in (self.finish, cancel):
            button.setMinimumSize(120, 30)
            button.setIconSize(QSize(20, 20))
            layout.addWidget(button)
        layout.addStretch()
        return layout

    def _grab(self, regrab=False):
        if self.capture_issue or self.targets:
            return
        self.targets = [i for i, patches in enumerate(self.patches) if regrab or not patches]
        if not self.targets:
            self.instructions_text.setText(
                "All sites have images.<br>Use the arrow beside Grab Images to re-grab all images."
            )
            return
        self.channel_images = []
        self.completed = 0
        self.progress.setValue(0)
        self._set_busy(True)
        self.capture_timer.start()

    def _set_busy(self, busy):
        self.progress.setVisible(busy)
        self.abort.setVisible(busy)
        self.finish.setEnabled(not busy)
        self.mark.setEnabled(not busy)
        self.modify.setEnabled(False)
        self.delete.setEnabled(not busy and self.table.currentRow() >= 0)
        self.delete_all.setEnabled(not busy and bool(self.result_sites))
        self.update_capture_access(self.capture_issue)

    def _capture_channel(self):
        # Publish a site only once all three channels are ready. An interrupted
        # re-grab must leave the previous image set usable.
        row = self.targets[self.completed]
        site = self.result_sites[row]
        source = dict(site, photo_rect=self.state.get("photo_rect"))
        self.channel_images.append(site_image(source, len(self.channel_images) + 1))
        done = 3 * self.completed + len(self.channel_images)
        self.progress.setValue(100 * done // (3 * len(self.targets)))
        if len(self.channel_images) < 3:
            return
        try:
            encoded = [_encode_image(image) for image in self.channel_images]
        except ValueError as error:
            self._abort()
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        site.pop("image_set", None)
        if source.get("photo_rect"):
            site["photo_rect"] = source["photo_rect"]
        site.update(grabbed=True, image_id=f"SEG-{row + 1:03d}", pending_images=encoded)
        self.patches[row] = tuple(self.channel_images)
        self.captured = True
        self.completed += 1
        self.channel_images = []
        if self.completed == len(self.targets):
            self._stop_capture()

    def _stop_capture(self):
        self.capture_timer.stop()
        self.targets.clear()
        self.channel_images = []
        self._set_busy(False)
        self._refresh(self.table.currentRow())

    def _abort(self):
        self._stop_capture()
        self.instructions_text.setText("Image grab stopped. Completed sites have been retained.<br>"
                                       "Click Grab Images to acquire the missing images.")

    def _finish(self):
        if not self.result_sites:
            QMessageBox.warning(self, self.windowTitle(), "Mark at least one site before clicking Finish.")
        elif not all(site.get("grabbed") for site in self.result_sites):
            QMessageBox.warning(self, self.windowTitle(), "Grab images for every selected site before clicking Finish.")
        else:
            self.accept()

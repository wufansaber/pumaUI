"""Image tools shared by the region, site and segment displays in Segmentation Setup."""
from math import ceil

from ...qt_compat import (
    QColor, QFrame, QHBoxLayout, QImage, QPainter, QPen, QPixmap, QPointF, QRadioButton, QTabBar,
    QRectF, QRegion, QSize, QSizePolicy, QSlider, Qt, QToolButton, QWidget,
)
from ..die_grid import care_rectangles, inspection_group_masks
from .care_areas import care_area_command_icon, die_view_icon
from .nanopoint import nanopoint_tool_icon
from .nanopoint_search import display_image
from .segment_map import GROUP_COLORS, TYPES
from .segmentation_grab import ImageGallery, SitePreview, _tool, site_bounds

LABELS = ("Off", "Median", "Projection", "Median-edge-based")


def region_masks(care, names):
    """Rasterize on the same pixel centers and in the same priority order as the die view."""
    if not care or not care.get("groups"):
        return {name: QRegion(0, 0, 512, 512) for name in names}

    def rectangles(areas):
        region = QRegion()
        for x, y, w, h, *_ in areas:
            left, top, right, bottom = [ceil(v*512 - .5) for v in (x, y, x+w, y+h)]
            if right > left and bottom > top:
                region |= QRegion(left, top, right-left, bottom-top)
        return region

    masks = {name: QRegion() for name in names}
    remaining = QRegion(0, 0, 512, 512) - rectangles(care_rectangles({"care_areas": care})[1])
    for group, areas in inspection_group_masks(care):
        name = group.get("threshold") or names[0]
        if name not in masks:
            continue
        if group.get("npi_template") and group.get("enabled", True) and not group.get("requires_rescan"):
            masks[name] |= rectangles(group.get("areas", []))
        else:
            covered = remaining & rectangles(areas)
            masks[name] |= covered
            remaining -= covered
    return masks


def site_mask(region, site):
    x, y, w, h = site_bounds(site)
    return region.translated(-x, -y) & QRegion(0, 0, w, h)


def channel_tabs():
    tabs = QTabBar()
    tabs.setExpanding(False)
    tabs.setUsesScrollButtons(False)
    tabs.setElideMode(Qt.ElideNone)
    tabs.setStyleSheet("""
        QTabBar::tab {
            min-width: 98px;
            padding: 5px 12px;
            margin: 0 4px;
            border: 1px solid #a8a49a;
            border-bottom: none;
            background: #dcd8ce;
        }
        QTabBar::tab:selected {
            border-top: 2px solid #2f5fb3;
            background: #f4f1ea;
        }
    """)
    tabs.setAccessibleName("Image channel")
    for i in range(3):
        tabs.addTab(f"Channel {i+1}")
    return tabs


def zoom_controls(layout, name, minimum, maximum, step):
    out = _tool(layout, "Zoom Out", name + " zoom out")
    slider = QSlider(Qt.Horizontal)
    slider.setAccessibleName(name + " zoom")
    slider.setRange(minimum, maximum)
    slider.setValue(100)
    slider.setMaximumWidth(145)
    slider.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    slider.setMinimumWidth(40)
    layout.addWidget(slider, 1)
    plus = _tool(layout, "Zoom In", name + " zoom in")
    out.clicked.connect(lambda: slider.setValue(slider.value() - step))
    plus.clicked.connect(lambda: slider.setValue(slider.value() + step))
    return slider


def toolbar_action(layout, name, handler, *, toggle=False):
    button = QToolButton()
    button.setAutoRaise(True)
    button.setText(name)
    button.setIconSize(QSize(18, 18))
    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    if name.startswith("Magnifier"):
        icon = nanopoint_tool_icon(name)
    elif name == "Fit":
        icon = die_view_icon("Zoom to Fit")
    else:
        aliases = {"Delete All": "Delete", "Auto Breaks": "CAG Report"}
        icon = care_area_command_icon("Cut" if name.startswith("Cut") else aliases.get(name, name))
    button.setIcon(icon)
    button.setCheckable(toggle)
    (button.toggled if toggle else button.clicked).connect(handler)
    layout.addWidget(button)
    return button


class TypeSelector(QFrame):
    """Exclusive type controls with keyboard selection."""
    def __init__(self, change):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.buttons = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for label, value in zip(LABELS, TYPES):
            button = QRadioButton(label)
            button.setToolTip(value)
            button.clicked.connect(lambda _, v=value: change(v))
            row.addWidget(button)
            self.buttons.append(button)
        self.change = change
        self.buttons[0].setChecked(True)

    def findText(self, value):
        return TYPES.index(value) if value in TYPES else -1

    def currentText(self):
        return next(value for value, button in zip(TYPES, self.buttons) if button.isChecked())

    def setCurrentText(self, value):
        if value in TYPES and self.currentText() != value:
            self.buttons[TYPES.index(value)].setChecked(True)
            self.change(value)

    def keyPressEvent(self, event):
        index = self.findText(self.currentText())
        moves = {Qt.Key_Home: 0, Qt.Key_End: 3, Qt.Key_Down: index+1, Qt.Key_Up: index-1}
        if event.key() in moves:
            self.setCurrentText(TYPES[min(3, max(0, moves[event.key()]))])
        else:
            super().keyPressEvent(event)


class ContributingImages(ImageGallery):
    def __init__(self, selected):
        super().__init__()
        self.selected = selected
        self.entries = []
        self.index = -1
        self.setAccessibleName("Contributing Images")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

    def count(self):
        return len(self.entries)

    def currentIndex(self):
        return self.index

    def setCurrentIndex(self, index):
        if not 0 <= index < self.count():
            return
        self.index = index
        for i, tile in enumerate(self.tiles):
            tile.setStyleSheet("border: 2px solid #326ab4; background: #c9dafa;" if i == index
                               else "border: 2px solid transparent;")
        self.ensureWidgetVisible(self.tiles[index], 0, 0)
        self.selected()

    def populate(self, entries, zoom):
        old = self.entries[self.index][0] if self.index >= 0 else None
        self.entries = entries
        while self.tiles:
            tile = self.tiles.pop()
            self.grid.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.index = -1
        for index, (number, _, _, _) in enumerate(entries):
            tile = SitePreview(index, self.setCurrentIndex)
            tile.setAccessibleName(f"Site {number}")
            self.tiles.append(tile)
        self.resize_tiles(zoom)
        self.setCurrentIndex(next((i for i, e in enumerate(entries) if e[0] == old), 0))

    def resize_tiles(self, zoom):
        w = round(96 * zoom / 100)
        h = max(16, w // 4)
        for tile, (number, site, channels, _) in zip(self.tiles, self.entries):
            pixmap = QPixmap(w, 3*h+26)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            for i, image in enumerate(channels):
                y = i*(h+2)
                painter.drawImage(QRectF(0, y, w, h), image.copy(0, 36, 96, 24))
                painter.fillRect(w-28, y+h-15, 28, 15, QColor("#36414c"))
                painter.setPen(Qt.white)
                painter.drawText(w-28, y+h-15, 28, 15, Qt.AlignCenter, f"Ch{i+1}")
            painter.setPen(Qt.black)
            painter.drawText(0, 3*h+6, w, 20, Qt.AlignCenter, f"Site {number}")
            painter.end()
            tile.setFixedSize(w+10, pixmap.height()+8)
            tile.setPixmap(pixmap)
            tile.setToolTip(f"Site {number}  ({site['x']:.3f}, {site['y']:.3f})")
        self.arrange()
        if self.index >= 0:
            self.ensureWidgetVisible(self.tiles[self.index], 0, 0)


class SiteImageView(QWidget):
    """A single coordinate transform for the image, domain overlays and zoom tools."""
    def __init__(self, slider):
        super().__init__()
        self.setAccessibleName("Image View")
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)
        self.slider = slider
        slider.valueChanged.connect(self._zoom)
        self.image = None
        self.rendered = None
        self.focus = QPointF(.5, .5)
        self.drag = self.pointer = None
        self.pan = self.magnifier = self.grid = False
        self.checker = QPixmap(24, 24)
        self.checker.fill(Qt.white)
        painter = QPainter(self.checker)
        for i in (0, 12):
            painter.fillRect(i, i, 12, 12, QColor("#dadada"))
        painter.end()

    def fit(self):
        self.focus = QPointF(.5, .5)
        self.slider.setValue(100)
        self.update()

    def _zoom(self, value):
        self.slider.setToolTip(f"{value}%")
        if value <= 100:
            self.focus = QPointF(.5, .5)
        self.update()

    def view_rect(self):
        aspect = self.rendered.width()/self.rendered.height() if self.rendered else 1
        height = min(self.width()/aspect, self.height()) * self.slider.value() / 100
        width = height * aspect

        def origin(extent, size, center):
            if size <= extent:
                return (extent - size) / 2
            return max(extent - size, min(0., extent / 2 - size * center))
        return QRectF(origin(self.width(), width, self.focus.x()), origin(self.height(), height, self.focus.y()), width, height)

    def set_mode(self, pan):
        self.pan = pan
        self.drag = None
        self.setCursor(Qt.OpenHandCursor if pan else Qt.CrossCursor)

    def mousePressEvent(self, event):
        if self.image is not None and event.button() == Qt.LeftButton and self.view_rect().contains(QPointF(event.pos())):
            self.drag = self.pointer = QPointF(event.pos())
            if self.pan:
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        self.pointer = QPointF(event.pos())
        if self.drag is not None and self.pan:
            rect = self.view_rect()
            delta = self.pointer - self.drag
            center = QPointF(self.width()/2, self.height()/2) - rect.topLeft() - delta
            self.focus = QPointF(center.x()/rect.width(), center.y()/rect.height())
            self.drag = self.pointer
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is None:
            return
        self.mouseMoveEvent(event)
        if self.pan:
            self.setCursor(Qt.OpenHandCursor)
        else:
            rect = self.view_rect()
            selection = QRectF(self.drag, self.pointer).normalized().intersected(rect)
            if min(selection.width(), selection.height()) > 3:
                center = selection.center() - rect.topLeft()
                self.focus = QPointF(center.x()/rect.width(), center.y()/rect.height())
                self.slider.setValue(round(self.slider.value() * min(self.width()/selection.width(), self.height()/selection.height())))
        self.drag = None
        self.update()

    def leaveEvent(self, event):
        if self.drag is None:
            self.pointer = None
            self.update()

    def wheelEvent(self, event):
        self.slider.setValue(self.slider.value() + round(event.angleDelta().y()/120) * 25)
        event.accept()

    def render_site(self, image, region, settings, groups=None):
        self.image = image
        if image is None:
            self.rendered = None
            self.update()
            return
        mapped = display_image(image, settings).convertToFormat(QImage.Format_RGB32)
        painter = QPainter(mapped)
        try:
            if groups:
                painter.save()
                painter.setClipRegion(region)
                pens = [QColor(color) for color in GROUP_COLORS]
                for color in pens:
                    color.setAlpha(112)
                for y, row in enumerate(groups):
                    for x, group in enumerate(row):
                        if group is not None:
                            painter.setPen(pens[group % len(pens)])
                            painter.drawPoint(x, y)
                painter.restore()
            if settings["show_care"]:
                interior = region
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    interior = interior.intersected(region.translated(dx, dy))
                painter.setClipRegion(region - interior)
                painter.fillRect(mapped.rect(), QColor("#ffff00"))
        finally:
            painter.end()
        self.rendered = mapped
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            if self.rendered is None:
                painter.fillRect(self.rect(), Qt.white)
                return
            rect = self.view_rect()
            painter.drawTiledPixmap(self.rect(), self.checker)
            painter.drawImage(rect, self.rendered)
            if self.drag is not None and not self.pan:
                painter.setPen(QPen(Qt.white, 1, Qt.DashLine))
                painter.drawRect(QRectF(self.drag, self.pointer).normalized().intersected(rect))
            elif self.magnifier and self.pointer is not None and rect.contains(self.pointer):
                self._lens(painter, rect)
        finally:
            painter.end()

    def _lens(self, painter, rect):
        side = min(150, self.height() * .65, self.width() * .65)
        x, y = self.pointer.x(), self.pointer.y()
        lens = QRectF(max(0, min(self.width()-side, x-side/2)),
                      y+10 if y+side+10 < self.height() else max(0, y-side-10), side, side)
        scale = max(2., 9 * self.rendered.width() / rect.width())
        pitch = rect.width() * scale / self.rendered.width()
        start = lens.center() - (self.pointer - rect.topLeft()) * scale
        painter.save()
        painter.setClipRect(lens)
        painter.fillRect(lens, QColor("#383838"))
        painter.drawImage(QRectF(start.x(), start.y(), scale*rect.width(), scale*rect.height()), self.rendered)
        if self.grid:
            painter.setPen(QPen(QColor(180, 195, 210, 170), 1))
            for i in range(ceil(side/pitch)):
                gx = round(lens.x() + (start.x()-lens.x()) % pitch + i*pitch)
                gy = round(lens.y() + (start.y()-lens.y()) % pitch + i*pitch)
                painter.drawLine(gx, 0, gx, self.height())
                painter.drawLine(0, gy, self.width(), gy)
        painter.restore()
        painter.setPen(QPen(Qt.white, 2))
        painter.drawRect(lens)

"""Interactive break lines and segment labels in the Segmentation Map."""
from ...qt_compat import QColor, QPainter, QPainterPath, QPen, QPointF, QRectF, Qt, QWidget
from .segment_map import GROUP_COLORS, TYPES, SegmentMap, SegmentProfile


def position_label(item):
    value = item["position"]
    return str(round(value * 4095)) if item["axis"] == "Histogram" else f"{value:.3f}"


class SegmentationPlot(QWidget, SegmentProfile):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.segmentation_type = "Off"
        self.breaks = []
        self.selected = self.cell = -1
        self.drag = None
        self.read_only = False
        self.show_x = self.show_y = True
        self.color_segments = False
        self.setMinimumSize(200, 100)
        self.site_key = self.image = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Segmentation Map")

    def set_option(self, key, value):
        setattr(self, key, value)
        self.update()

    def set_site(self, site, channel, image, mask):
        key = (site["x"], site["y"], channel, image.cacheKey(), mask)
        if self.site_key != key:
            self.site_key = key
            self.analyze_image(image, mask)

    def set_channel(self, channel):
        self.segmentation_type = channel["type"]
        self.breaks = channel["breaks"]
        self.grid = SegmentMap(channel)
        self.update()

    def _bounds(self):
        return self.rect().adjusted(37 if self.segmentation_type in TYPES[2:] else 12, 22, -19, -22)

    def _cells(self):
        rect = self._bounds()
        for i, x, y, w, h in self.grid.cells():
            yield i, QRectF(rect.x()+x*rect.width(), rect.y()+y*rect.height(),
                            w*rect.width(), h*rect.height())

    def _position(self, point, axis):
        rect = self._bounds()
        return (1-(point.y()-rect.top())/rect.height() if axis == "X"
                else (point.x()-rect.left())/rect.width())

    def _hit(self, point):
        rect = self._bounds()
        candidates = []
        if rect.adjusted(-5, -5, 5, 5).contains(point):
            for i, item in enumerate(self.breaks):
                span = rect.height() if item["axis"] == "X" else rect.width()
                distance = abs(self._position(point, item["axis"])-item["position"]) * span
                if distance < 5:
                    candidates.append((distance, i))
        return min(candidates)[1] if candidates else None

    def mousePressEvent(self, event):
        if self.read_only or event.button() != Qt.LeftButton or not self.breaks:
            return
        self.setFocus()
        self.drag = self._hit(event.pos())
        if self.drag is not None:
            self.on_select(self.drag)
            return
        for index, cell in self._cells():
            if cell.contains(QPointF(event.pos())):
                self.on_cell(index)
                return

    def mouseMoveEvent(self, event):
        if self.read_only:
            self.setCursor(Qt.ArrowCursor)
            return
        if self.drag is not None:
            self.on_move(self._position(event.pos(), self.breaks[self.drag]["axis"]))
        else:
            row = self._hit(event.pos())
            self.setCursor(Qt.ArrowCursor if row is None else
                           Qt.SizeVerCursor if self.breaks[row]["axis"] == "X" else Qt.SizeHorCursor)

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            self.mouseMoveEvent(event)
            self.drag = None

    def keyPressEvent(self, event):
        if not self.read_only and self.cell >= 0 and Qt.Key_0 <= event.key() <= Qt.Key_7:
            self.on_group(event.key()-Qt.Key_0)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), Qt.white)
            if self.segmentation_type == "Off":
                return
            painter.setPen(QColor("#d4d8dd"))
            painter.drawRect(self._bounds())
            if self.breaks and self.color_segments:
                for index, cell in self._cells():
                    color = QColor(GROUP_COLORS[self.grid.groups[index] % 8])
                    color.setAlpha(72)
                    painter.fillRect(cell, color)
            if self.image is not None:
                self._signals(painter)
            for i, item in enumerate(self.breaks):
                self._line(painter, item, i == self.selected)
            if self.breaks:
                painter.setRenderHint(QPainter.Antialiasing)
                for index, cell in self._cells():
                    active = self.cell == index
                    r = min(11, max(6, min(cell.width(), cell.height())/2-1))
                    painter.setPen(QColor("#9faabd"))
                    painter.setBrush(QColor("#0a2963" if active else "#eff5ff"))
                    painter.drawEllipse(cell.center(), r, r)
                    painter.setPen(Qt.white if active else Qt.black)
                    painter.drawText(cell.toRect().adjusted(-8, -8, 8, 8), Qt.AlignCenter, str(self.grid.groups[index]))
        finally:
            painter.end()

    def _signals(self, painter):
        painter.save()
        rect = self._bounds()
        w, h = rect.width(), rect.height()
        painter.translate(rect.topLeft())
        if self.segmentation_type == TYPES[1]:
            painter.setPen(QColor("#24681a" if self.show_x else "#b4cab4"))
            painter.drawText(0, -22, w, 17, Qt.AlignCenter, "Intensity Histogram")
            peak = max(1, max(self.histogram))
            path = QPainterPath()
            path.moveTo(0, h)
            for i, count in enumerate(self.histogram):
                path.lineTo(i*w/255, h-count*h/peak)
            path.lineTo(w, h)
            painter.fillPath(path, QColor(46, 130, 31, 44 if self.show_x else 12))
            painter.drawPath(path)
        else:
            for axis, show, color in (("X", self.show_x, "#258418"), ("Y", self.show_y, "#dd3030")):
                painter.setOpacity(1 if show else .18)
                painter.setPen(QColor(color))
                painter.save()
                if axis == "Y":
                    painter.translate(w, 0)
                    painter.rotate(90)
                painter.drawText(0, -20, w if axis == "X" else h, 16, Qt.AlignCenter, f"{axis} Projection")
                painter.restore()
                prev = None
                data = self.signal(axis, self.segmentation_type)
                for i, value in enumerate(data):
                    if value is None:
                        prev = None
                        continue
                    t = (i+.5)/len(data)
                    x, y = (t, 1-value) if axis == "X" else (value, t)
                    point = QPointF(x*w, y*h)
                    if prev is not None:
                        painter.drawLine(prev, point)
                    else:
                        painter.drawPoint(point)
                    prev = point
        painter.restore()

    def _line(self, painter, item, selected):
        rect = self._bounds()
        p = item["position"]
        color = QColor("#008400" if item["axis"] == "X" else "#da1818")
        if item["axis"] == "X":
            y = rect.top()+round((1-p)*rect.height())
            ends = (rect.left(), y, rect.left()+rect.width(), y)
            box = (0, y-9, 36, 18)
        else:
            x = rect.left()+round(p*rect.width())
            ends = (x, rect.top(), x, rect.top()+rect.height())
            box = (max(0, min(x-19, self.width()-38)), rect.bottom()+3, 38, 18)
        if selected:
            painter.setPen(QPen(QColor(19, 56, 122, 80), 4))
            painter.drawLine(*ends)
            painter.fillRect(*box, QColor("#0b2b67"))
        painter.setPen(QPen(color, 1, Qt.DashLine))
        painter.drawLine(*ends)
        markers = QPainterPath()
        for x, y, sign in ((*ends[:2], -1), (*ends[2:], 1)):
            markers.moveTo(x, y)
            if item["axis"] == "X":
                markers.lineTo(x+4*sign, y-4)
                markers.lineTo(x+4*sign, y+4)
            else:
                markers.lineTo(x-4, y+4*sign)
                markers.lineTo(x+4, y+4*sign)
            markers.closeSubpath()
        painter.fillPath(markers, color)
        painter.setPen(Qt.white if selected else Qt.black)
        painter.drawText(*box, Qt.AlignCenter, position_label(item))

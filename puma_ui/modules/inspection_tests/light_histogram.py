"""Regional light histograms for the simulated inspection sensor."""

from math import ceil, floor, log10, sqrt
from random import Random

from ...qt_compat import QColor, QImage, QPainter, QPainterPath, QPen, QRectF, Qt, QWidget
from ..die_grid import care_rectangles


MAX_MAGNITUDE = 4095
BIN_WIDTH = 8
REGION_COLORS = ("#838600", "#bd8306", "#00a600", "#008fb3", "#8556ad", "#c54351", "#2053a4")


def _mask(size, areas, excluded, wafer):
    """Rasterize the union once per region, including subpixel care areas."""
    mask = bytearray(size * size)
    for rectangles, value in ((areas, 1), (excluded, 0)):
        for x, y, w, h in rectangles:
            left = max(0, floor(x * size))
            right = min(size, ceil((x + w) * size))
            if right <= left:
                continue
            fill = bytes([value]) * (right - left)
            for row in range(max(0, floor(y * size)), min(size, ceil((y + h) * size))):
                start = row * size
                mask[start + left:start + right] = fill
    if wafer:
        radius = size / 2
        for row in range(size):
            edge = round(radius - sqrt(radius ** 2 - (row + .5 - radius) ** 2))
            start = row * size
            mask[start:start + edge] = bytes(edge)
            mask[start + size - edge:start + size] = bytes(edge)
    return mask


def sample_regions(images, regions, care_areas):
    """Cache simulated pixel responses so changing controls reuses the same samples."""
    size = images[0].width()
    excluded = care_rectangles({"care_areas": care_areas})[1]
    masks = {name: _mask(size, areas, excluded, care_areas.get("coordinate_space") == "wafer")
             for name, areas in regions.items()}
    for index, image in enumerate(images):
        gray = image.convertToFormat(QImage.Format_Grayscale8)
        bits = gray.constBits()
        if hasattr(bits, "setsize"):  # PyQt5
            bits.setsize(gray.sizeInBytes())
        pixels = bytes(bits)
        # A repeatable triangular variation models illumination across the die.
        # Use sixteenth-gray units to preserve resolution when scaling to 12 bits.
        if care_areas.get("photo_rect"):
            responses = [v * 16 for v in pixels]
        else:
            rng = Random(index)
            a, b = rng.randbytes(size * size), rng.randbytes(size * size)
            responses = [v * (1024 + u - w) // 64 for v, u, w in zip(pixels, a, b)]
        channel = {}
        for name, mask in masks.items():
            counts = [0] * 5120
            for value, included in zip(responses, mask):
                if included:
                    counts[value] += 1
            channel[name] = [(value, n) for value, n in enumerate(counts) if n]
        yield channel


def analyze_regions(samples, channel, exposure_mode, die_responses, endpoint):
    """Return pixel counts per bin and the fraction above the endpoint for each region."""
    series, tails = {}, {}
    for name, responses in samples.items():
        if exposure_mode:
            factor = channel.get("region_exposures", {}).get(name, channel.get("exposure", 1))
        else:
            gain = channel.get("edr") or 1
            factor = channel.get("region_edr", {}).get(name, gain) / gain
        scale = channel["light_level"] * factor / 16
        bins = [0] * ((MAX_MAGNITUDE + 1) // BIN_WIDTH)
        above = 0
        for response, die_count in die_responses.items():
            site_scale = scale * response
            for value, count in responses:
                magnitude = round(value * site_scale)
                count *= die_count
                if magnitude > endpoint:
                    above += count
                bins[min(MAX_MAGNITUDE, max(0, magnitude)) // BIN_WIDTH] += count
        series[name] = bins
        total = sum(bins)
        tails[name] = above / total if total else None
    return series, tails


class HistogramPlot(QWidget):
    def __init__(self, endpoint, parent=None):
        super().__init__(parent)
        self.endpoint = endpoint
        self.series = {}
        self.tails = {}
        self.analyzed = False
        self.setMinimumSize(360, 280)

    def set_analysis(self, series, tails):
        self.analyzed = True
        self.series, self.tails = series, tails
        self.setToolTip("\n".join(
            f"{name}   {fraction:.3%} above {self.endpoint}" if fraction is not None
            else f"{name}   No inspected pixels" for name, fraction in tails.items()
        ))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            self._draw(painter)
        finally:
            painter.end()

    def _draw(self, painter):
        painter.fillRect(self.rect(), QColor("#d4d0c8"))
        painter.setPen(QColor("#191919"))
        font = painter.font()
        font.setBold(True)
        font.setPixelSize(13)
        painter.setFont(font)
        painter.drawText(0, 3, self.width(), 22, Qt.AlignCenter, "Histogram")
        painter.drawText(0, self.height() - 24, self.width(), 20, Qt.AlignCenter, "Pixel Magnitude")
        painter.save()
        painter.translate(12, self.height() / 2)
        painter.rotate(-90)
        painter.drawText(-100, -10, 200, 20, Qt.AlignCenter, "Number of Pixels")
        painter.restore()

        font.setBold(False)
        font.setPixelSize(10)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        peak = max((max(values) for values in self.series.values()), default=0)
        raw_step = max(1, peak / max(4, (self.height() - 80) // 26))
        decade = 10 ** floor(log10(raw_step))
        step = next(n * decade for n in (1, 2, 5, 10) if n * decade >= raw_step)
        maximum = max(step, ceil(peak / step) * step)
        left = 33 + metrics.horizontalAdvance(str(maximum))
        bottom = self.height() - 47
        right = self.width() - 22
        top = 34
        width, height = right - left, bottom - top
        painter.drawLine(left, top, left, bottom)
        painter.drawLine(left, bottom, right, bottom)
        for tick in range(0, maximum + 1, step):
            y = bottom - round(height * tick / maximum)
            painter.drawLine(left - 4, y, left, y)
            painter.drawText(19, y - 8, left - 26, 16, Qt.AlignRight | Qt.AlignVCenter, str(tick))
        x_step = 200 if width >= 680 else 400
        for tick in range(0, 4201, x_step):
            x = left + round(width * tick / 4200)
            painter.drawLine(x, bottom, x, bottom + 4)
            painter.drawText(x - 20, bottom + 5, 40, 16, Qt.AlignCenter, str(tick))
        if not peak:
            painter.drawText(left, top, width, height, Qt.AlignCenter,
                             "No inspected pixels." if self.analyzed else "Click Analyze to display all regions.")
            return

        painter.setPen(QPen(QColor("#ffeb00"), 2, Qt.DotLine))
        painter.drawLine(left + 2, top, left + 2, bottom)
        endpoint_x = left + round(width * self.endpoint / 4200)
        painter.drawLine(endpoint_x, top, endpoint_x, bottom)
        painter.setRenderHint(QPainter.Antialiasing)
        for index, values in enumerate(self.series.values()):
            color = REGION_COLORS[index % len(REGION_COLORS)]
            path = QPainterPath()
            path.moveTo(left, bottom)
            for i, count in enumerate(values):
                x = left + width * (i + .5) * BIN_WIDTH / 4200
                path.lineTo(x, bottom - height * count / maximum)
            painter.setPen(QPen(QColor(color), 1.2))
            painter.drawPath(path)
        # Position a compact legend in the upper right, away from the axis labels.
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        rows = max(1, height // 18)
        column_width = min(width // 3, 28 + max(metrics.horizontalAdvance(k) for k in self.series))
        for index, name in enumerate(self.series):
            x = right - (1 + index // rows) * column_width
            y = top + 4 + index % rows * 18
            color = QColor(REGION_COLORS[index % len(REGION_COLORS)])
            painter.fillRect(x, y + 3, 10, 10, color)
            painter.setPen(QColor("#202020"))
            painter.drawText(QRectF(x + 15, y, column_width - 15, 16), Qt.AlignVCenter,
                             metrics.elidedText(name, Qt.ElideRight, column_width - 15))

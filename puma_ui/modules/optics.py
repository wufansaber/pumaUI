"""Shared review optics controls and display-only simulation."""

from contextlib import contextmanager
from math import isfinite

from ..qt_compat import QColor, QPen, Qt


PIXEL_SIZES = (
    "2.000 (5X)",
    "1.000 (10X)",
    "0.200 (50X)",
    "0.1000 (100X)",
    "150X",  # The CTD does not specify a calibrated pixel pitch for this lens.
)


@contextmanager
def blocked(*controls):
    previous = [control.blockSignals(True) for control in controls]
    try:
        yield
    finally:
        for control, state in zip(controls, previous):
            control.blockSignals(state)


class OpticsControls:
    """Keep editable values separate from the last applied camera settings."""

    def __init__(self, pixel, mode, aperture, light, focus):
        self.pixel = pixel
        self.mode = mode
        self.aperture = aperture
        self.light = light
        self.focus = focus
        self.bright_aperture = 20

    def change_mode(self, mode):
        dark = mode == "DarkField"
        if dark:
            self.bright_aperture = self.aperture.value()
        with blocked(self.aperture):
            self.aperture.setEnabled(not dark)
            self.aperture.setValue(100 if dark else self.bright_aperture)

    def values(self, automatic):
        dark = self.mode.currentText() == "DarkField"
        return {
            "pixel_size": self.pixel.currentText(),
            "imaging_mode": self.mode.currentText(),
            "aperture": 100 if dark else self.aperture.value(),
            "brightfield_aperture": self.bright_aperture if dark else self.aperture.value(),
            "light_level": self.light.value(),
            "light_automatic": automatic,
            "focus_offset": self.focus.value(),
            "focus_step": self.focus.singleStep(),
        }

    def load(self, values):
        # Mode, aperture and light must never publish intermediate combinations.
        with blocked(self.pixel, self.mode, self.aperture, self.light, self.focus):
            self.pixel.setCurrentText(values.get("pixel_size", self.pixel.currentText()))
            dark = values.get("imaging_mode") == "DarkField"
            self.mode.setCurrentText("DarkField" if dark else "BrightField")
            aperture_key = "brightfield_aperture" if dark else "aperture"
            self.bright_aperture = int(values.get(aperture_key, 20))
            self.aperture.setEnabled(not dark)
            self.aperture.setValue(100 if dark else self.bright_aperture)
            self.light.setValue(int(values.get("light_level", 100)))
            self.light.setEnabled(not values.get("light_automatic", True))
            self.focus.setSingleStep(max(0.001, float(values.get("focus_step", 1.0))))
            self.focus.setValue(float(values.get("focus_offset", 0)))


def magnification(settings):
    return float(settings.get("pixel_size", PIXEL_SIZES[0]).split("(")[-1].split("X")[0])


def shade_preview(painter, rect, settings):
    """Approximate illumination on the preview without altering source images."""
    if not settings:
        return
    dark = settings["imaging_mode"] == "DarkField"
    level = 100 if settings["light_automatic"] else settings["light_level"]
    gain = level / 100 * (0.42 if dark else 1 + (settings["aperture"] - 20) / 100)
    if gain < 1:
        painter.fillRect(rect, QColor(0, 0, 0, round(255 * (1 - gain))))
    elif gain > 1:
        painter.fillRect(rect, QColor(255, 255, 255, round(255 * (1 - 1 / gain))))


def draw_sizing_ruler(painter, rect, x, y, defect, *, reference_um=None, scale=1.0):
    """Annotate reported dimensions. Never infer defect size from a simulated glyph."""
    def dimension(key):
        try:
            value = float(defect.get(key) or 0)
            return value if isfinite(value) and value > 0 else None
        except (TypeError, ValueError):
            return None

    defect = defect or {}
    width, height = dimension("xsize"), dimension("ysize")
    size = dimension("size_um")
    aspect = 2.0
    if width and height:
        label = f"{width:g} × {height:g} µm"
        aspect = max(0.5, min(3, width / height))
    elif size:
        label = f"{size:g} µm"
        aspect = 1.0
    elif reference_um:
        label = f"Ref. {56 * reference_um:.1f} µm"
    else:
        label = f"Ref. {2 * round(28 * scale)} px"
    if defect.get("id") is not None:
        label = f"D{defect['id']}  {label}"
    half_w = min(round(28 * scale), rect.width() // 3)
    half_h = min(round(half_w / aspect), rect.height() // 3)
    painter.save()
    painter.setClipRect(rect)
    painter.setPen(QPen(QColor("#ffed58"), 1))
    painter.drawRect(x - half_w, y - half_h, 2 * half_w, 2 * half_h)
    metrics = painter.fontMetrics()
    w, h = min(rect.width(), metrics.horizontalAdvance(label) + 8), metrics.height() + 4
    left = max(rect.left(), min(x - w // 2, rect.right() - w))
    top = y + half_h + 3
    if top + h > rect.bottom():
        top = max(rect.top(), y - half_h - h - 3)
    painter.fillRect(left, top, w, h, QColor(0, 0, 0, 195))
    painter.drawText(left, top, w, h, Qt.AlignCenter, label)
    painter.restore()

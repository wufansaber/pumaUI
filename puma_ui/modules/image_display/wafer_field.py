"""One complete wafer photograph for the Image Display camera.

silicon_wafer.jpg is a public-domain photograph of a whole patterned wafer
(Inductiveload, 2010). The disk is the real wafer: microns per pixel are the
wafer diameter divided by the disk, and a stage step of N microns moves N
microns on that same scale.
"""

from __future__ import annotations

from math import floor
from pathlib import Path

from ...qt_compat import QIcon, QPainter, QPixmap, Qt
from ..stage_link import wafer_diameter_um


PHOTO_DIR = Path(__file__).resolve().parent / "assets" / "wafer_photos"
WAFER_PHOTO = PHOTO_DIR / "silicon_wafer.jpg"
ARROW_DIR = Path(__file__).resolve().parent / "assets" / "stage_arrows"
# Magnified die-corner image only. The full-wafer camera uses wafer_microns_per_pixel.
UM_PER_PIXEL = 6.0

# Public-domain blue arrows (Wikimedia Commons, Arrow Blue * 001.svg).
_ARROW_FILES = {
    (0, -1): "Arrow_Blue_Up_001.svg",
    (1, -1): "Arrow_Blue_UpperRight_001.svg",
    (1, 0): "Arrow_Blue_Right_001.svg",
    (1, 1): "Arrow_Blue_LowerRight_001.svg",
    (0, 1): "Arrow_Blue_Down_001.svg",
    (-1, 1): "Arrow_Blue_LowerLeft_001.svg",
    (-1, 0): "Arrow_Blue_Left_001.svg",
    (-1, -1): "Arrow_Blue_UpperLeft_001.svg",
}

_field: QPixmap | None = None
_arrow_icons: dict[tuple[int, int], QIcon] = {}


def wafer_field_pixmap() -> QPixmap | None:
    global _field
    if _field is not None and not _field.isNull():
        return _field
    if not WAFER_PHOTO.is_file() or WAFER_PHOTO.stat().st_size < 20000:
        return None
    photo = QPixmap(str(WAFER_PHOTO))
    if photo.isNull():
        return None
    _field = photo
    return _field


def wafer_microns_per_pixel(field_width: float, field_height: float, layout=None) -> float:
    """Photo disk equals the wafer diameter. One pixel is that many microns."""
    if layout and layout.get("photo_diameter_px"):
        return layout["diameter_um"] / layout["photo_diameter_px"]
    disk = min(float(field_width), float(field_height))
    return wafer_diameter_um() / max(disk, 1.0)


def stage_on_photo(stage_x: float, stage_y: float, field_width: float, field_height: float, layout=None):
    """Stage microns on the complete-wafer photograph. Right is +X, down is +Y."""
    if layout and layout.get("photo_rect"):
        from ...photo_wafer import die_rect
        # Match the local street positions, including the skew of the camera.
        ox, oy = layout["die_corner_stage"]
        col = round((stage_x - ox) / layout["die_pitch_width"], 10)
        row = round((stage_y - oy) / layout["die_pitch_height"], 10)
        x, y, w, h = die_rect(floor(col), -floor(row))
        return x + (col % 1) * w, y + (row % 1) * h
    um = wafer_microns_per_pixel(field_width, field_height)
    return (
        float(field_width) / 2.0 + float(stage_x) / um,
        float(field_height) / 2.0 + float(stage_y) / um,
    )


def field_crop(
    stage_x: float,
    stage_y: float,
    field_width: int,
    field_height: int,
    view_width: int,
    view_height: int,
    zoom_percent: int = 100,
    high_mag: bool = False,
    layout=None,
) -> tuple[int, int, int, int]:
    """Viewport-sized window inside the one complete wafer photo.

    The picture keeps its original scale: at 100% one view pixel is one photo
    pixel, so the window shows only the current field. The rest of the wafer
    appears when the stage moves. Right increases X and looks further right.
    Up decreases Y and looks further up.
    """
    zoom = max(50, int(zoom_percent)) / 100.0
    if high_mag:
        zoom *= 2.0
    source_width = max(48, int(max(1, view_width) / zoom))
    source_height = max(48, int(max(1, view_height) / zoom))
    source_width = min(source_width, max(1, field_width))
    source_height = min(source_height, max(1, field_height))
    center_x, center_y = stage_on_photo(stage_x, stage_y, field_width, field_height, layout)
    left = int(center_x - source_width / 2.0)
    top = int(center_y - source_height / 2.0)
    left = max(0, min(left, field_width - source_width))
    top = max(0, min(top, field_height - source_height))
    return left, top, source_width, source_height


def motion_arrow_icon(dx: int, dy: int) -> QIcon:
    key = (int(dx), int(dy))
    cached = _arrow_icons.get(key)
    if cached is not None:
        return cached
    filename = _ARROW_FILES.get(key)
    icon = QIcon()
    if filename:
        pixmap = _render_arrow(ARROW_DIR / filename)
        if pixmap is not None and not pixmap.isNull():
            icon = QIcon(pixmap)
    _arrow_icons[key] = icon
    return icon


def _render_arrow(path: Path) -> QPixmap | None:
    if not path.is_file():
        return None
    svg = path.read_bytes().lstrip(b"\xef\xbb\xbf")
    try:
        from PySide6.QtSvg import QSvgRenderer
    except ImportError:
        pixmap = QPixmap(str(path))
        return None if pixmap.isNull() else pixmap
    renderer = QSvgRenderer(svg)
    if not renderer.isValid():
        return None
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        renderer.render(painter)
    finally:
        painter.end()
    return pixmap

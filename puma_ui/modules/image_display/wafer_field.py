"""One complete wafer photograph for the Image Display camera.

silicon_wafer.jpg is a public-domain photograph of a whole patterned wafer
(Inductiveload, 2010). The stage moves inside this single picture.
"""

from __future__ import annotations

from pathlib import Path

from ...qt_compat import QIcon, QPainter, QPixmap, Qt


PHOTO_DIR = Path(__file__).resolve().parent / "assets" / "wafer_photos"
WAFER_PHOTO = PHOTO_DIR / "silicon_wafer.jpg"
ARROW_DIR = Path(__file__).resolve().parent / "assets" / "stage_arrows"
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


def field_crop(
    stage_x: float,
    stage_y: float,
    field_width: int,
    field_height: int,
    view_width: int,
    view_height: int,
    zoom_percent: int = 100,
    high_mag: bool = False,
) -> tuple[int, int, int, int]:
    """Window inside the one wafer photo.

    The view travels along the arrow. Right increases X and looks further right.
    Up decreases Y and looks further up, so diagonal arrows stay on the same diagonal.
    """
    zoom = max(50, int(zoom_percent)) / 100.0
    if high_mag:
        zoom *= 2.0
    source_width = max(48, int(max(1, view_width) / zoom))
    source_height = max(48, int(max(1, view_height) / zoom))
    source_width = min(source_width, max(1, field_width))
    source_height = min(source_height, max(1, field_height))
    center_x = field_width / 2.0 + float(stage_x) / UM_PER_PIXEL
    center_y = field_height / 2.0 + float(stage_y) / UM_PER_PIXEL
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

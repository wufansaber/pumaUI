"""Image calibration for the bundled silicon_wafer.jpg only.

The photograph has no metrology scale. The recipe assumes a 300 mm wafer.
Pitch and skew were fitted to the dark streets of the 1732 x 1750 original.
"""
from functools import lru_cache
from math import sqrt

from .qt_compat import QImage, Qt
from .modules.image_display.wafer_field import WAFER_PHOTO
from .modules.die_grid import InspectionGrid, die_grid_dimensions

CENTER = (872, 870)
UM_PER_PX = 300000 / 1677
PITCH = (57.858, 66.34)
ORIGIN = (14, 12)
# Column 11, row 10 in the photographed array is the center reference die.
REFERENCE = (11, 10)


@lru_cache(maxsize=1)
def photo():
    image = QImage(str(WAFER_PHOTO))
    if (image.width(), image.height()) != (1732, 1750):
        raise ValueError("The calibrated silicon wafer photograph is missing or has changed size.")
    return image


def die_rect(dx=0, dy=0):
    col, row = REFERENCE[0] + dx, REFERENCE[1] - dy
    return [round(211.2 + PITCH[0]*col + .232*row),
            round(170.3 + PITCH[1]*row - .215*col), 58, 66]


def stage(x, y):
    return [round((v - c) * UM_PER_PX, 3) for v, c in zip((x, y), CENTER)]


def _profile(col, row):
    x, y, _, _ = die_rect(col - REFERENCE[0], REFERENCE[1] - row)
    image = photo()
    samples = [(image.pixel(x+i, y+j) >> 8) & 255
               for j in range(3, 63, 2) for i in range(3, 55, 2)]
    mean = sum(samples) / len(samples)
    norm = sqrt(sum((v-mean)**2 for v in samples))
    return [(v-mean)/max(1, norm) for v in samples]


@lru_cache(maxsize=1)
def matching_cells():
    # Correlate with a composite of unobstructed interior die. Blank margins,
    # clipped die and the three dark test structures do not match this pattern.
    profiles = [_profile(c, r) for r in (4, 8, 12, 15) for c in (5, 9, 13, 17)]
    template = [sum(values) for values in zip(*profiles)]
    norm = sqrt(sum(v*v for v in template))
    return frozenset((c+3, r+2) for r in range(21) for c in range(24)
                     if sum(a*b for a, b in zip(template, _profile(c, r))) / norm >= .65)


def photo_map():
    w, h = (round(p * UM_PER_PX, 3) for p in PITCH)
    x, y = stage(*die_rect()[:2])
    cols, rows = die_grid_dimensions(w, h)
    layout = dict(die_pattern_defined=True, die_value_mode="wafer_map",
                  die_pitch_width=w, die_pitch_height=h, diameter_um=300000,
                  die_corner_stage=[x, y], origin_die=list(ORIGIN), reference_die=list(ORIGIN),
                  die_value_sites=[[x, y], [round(x+w, 3), round(y+h, 3)]],
                  allow_partial_die=False, edge_distance_um=2000, scribe_lines_defined=True,
                  scribe_x=round(2*UM_PER_PX, 3), scribe_y=round(2*UM_PER_PX, 3),
                  reticle_qualification=True, reticle_width=3, reticle_height=1,
                  inner_die_defined=False, inner_die_rows=1, inner_die_columns=1,
                  klarf_die_basis="Recipe Die", klarf_orientation="As Inspected",
                  die_corner_adjustment_required=False, adjusted_die_corner=list(ORIGIN),
                  adjust_die_corner_mode="", die_corner_offset_um=[0, 0],
                  photo_rect=die_rect(), photo_file=WAFER_PHOTO.name,
                  photo_diameter_px=1677, photo_center_px=list(CENTER), pitch_px=list(PITCH))
    complete = matching_cells().intersection(InspectionGrid({}, layout).cells())
    layout["invalid_die"] = [[c, r] for r in range(rows) for c in range(cols) if (c, r) not in complete]
    layout["die_count"] = len(complete)
    return layout


@lru_cache(maxsize=24)
def _die(rect, channel):
    image = photo().copy(*rect)
    if channel:
        # The photo is RGB, not a three-detector acquisition. Use its individual
        # color planes as the three simulator inputs, without synthesizing texture.
        for y in range(image.height()):
            for x in range(image.width()):
                v = (image.pixel(x, y) >> (24 - 8*channel)) & 255
                image.setPixel(x, y, 0xff000000 | (v * 0x010101))
    return image.scaled(512, 512, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def photo_die(state, channel=0):
    rect = (state or {}).get("photo_rect")
    return _die(tuple(rect), channel) if rect else None

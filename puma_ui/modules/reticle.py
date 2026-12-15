"""Reticle geometry shared by the wafer map, repeater analysis and results review."""

from __future__ import annotations


def reticle_boundaries(columns, rows, reference, width, height):
    """Map rows grow down, so the bottom edge is below the lower-left reference die."""
    col, row = reference
    return range(col % width, columns + 1, width), range((row + 1) % height, rows + 1, height)


def reticle_dimensions(layout):
    if layout.get("reticle_qualification") is False:
        return 1, 1
    legacy = layout.get("reticle_size") or ()
    width = layout.get("reticle_width") or (legacy[0] if legacy else 1)
    height = layout.get("reticle_height") or (legacy[1] if len(legacy) > 1 else 1)
    return max(1, int(width)), max(1, int(height))


def reticle_indices(layout, die_x, die_y):
    """Return field and in-field indices for a defect relative to the wafer origin.

    Defect coordinates increase upwards along Y, opposite to the map's row indices.
    """
    width, height = reticle_dimensions(layout)
    origin = layout.get("origin_die")
    reference = layout.get("reference_die")
    if origin and reference and layout.get("reticle_qualification") is not False:
        die_x -= reference[0] - origin[0]
        die_y -= origin[1] - reference[1]
    field_x, local_x = divmod(die_x, width)
    field_y, local_y = divmod(die_y, height)
    return (field_x, field_y), (local_x, local_y)

"""Convert inspection coordinates to the grid selected in Wafer Map > Advanced."""

from math import isfinite

from .die_grid import InspectionGrid
from .reticle import reticle_dimensions, reticle_indices


MARKS = ("UP", "RIGHT", "DOWN", "LEFT")
ORIENTATIONS = tuple(f"{mark.title()} ({i * 90} deg.)" for i, mark in enumerate(MARKS))


def orientation_degrees(value, default=180):
    text = str(value).strip().upper()
    for i, mark in enumerate(MARKS):
        if text.startswith(mark):
            return i * 90
    try:
        degrees = float(text.split()[0])
    except (IndexError, ValueError):
        return default
    return int(degrees) if degrees in (0, 90, 180, 270) else default


def basis_pitch(grid, layout, basis):
    if basis == "Inner Die":
        if not grid.inner_defined:
            raise ValueError("Define Inner Die in Wafer Map before exporting Inner Die coordinates.")
        return grid.inner_width, grid.inner_height
    if basis == "Reticle":
        cols, rows = reticle_dimensions(layout)
        return grid.width * cols, grid.height * rows
    return grid.width, grid.height


class KlarfOutput:
    """Use the same zero-index cell throughout a clockwise wafer rotation."""

    def __init__(self, layout, source_orientation):
        self.grid = grid = InspectionGrid({}, layout)
        if not grid.defined:
            raise ValueError("KLARF grid output requires a defined die pitch.")
        self.basis = layout.get("klarf_die_basis", "Die")
        self.layout = dict(layout, origin_die=grid.origin)
        source = orientation_degrees(source_orientation)
        self.target = orientation_degrees(layout.get("klarf_orientation"), source)
        self.turns = ((self.target - source) % 360) // 90
        reference = grid.origin
        if self.basis == "Reticle" and layout.get("reticle_qualification") is not False:
            reference = layout.get("reference_die") or grid.origin
        x, top = grid.corner(*reference)
        y = -top - grid.height
        w, h = basis_pitch(grid, layout, self.basis)
        for _ in range(self.turns):
            # The lower-left corner after rotation was the lower-right corner.
            x, y = y, -x - w
            w, h = h, w
        self.origin = x, y
        self.native_pitch = self.pitch = w, h
        self.scale = False
        if layout.get("klarf_use_pitch"):
            self.pitch = float(layout["klarf_pitch_width"]), float(layout["klarf_pitch_height"])
            if not all(isfinite(p) and p > 0 for p in self.pitch):
                raise ValueError("KLARF pitch must be positive.")
            self.scale = bool(layout.get("klarf_scale_defect_coordinates"))
        self.center = (0, 0)
        if layout.get("klarf_use_sample_center"):
            self.center = float(layout.get("klarf_center_x", 0)), float(layout.get("klarf_center_y", 0))

    def headers(self):
        return [
            f"SampleSize 1 {self.grid.diameter / 1000:g};",
            f"OrientationMarkLocation {MARKS[self.target // 90]};",
            f"DiePitch {self.pitch[0]:.12g} {self.pitch[1]:.12g};",
            f"DieOrigin {self.origin[0]:.12g} {self.origin[1]:.12g};",
            f"SampleCenterLocation {self.center[0]:.12g} {self.center[1]:.12g};",
        ]

    def defect(self, item):
        if "x" not in item or "y" not in item:
            raise ValueError("KLARF grid output requires wafer coordinates for every defect.")
        grid = self.grid
        x, y = float(item["x"]), float(item["y"])
        col, row, u, v = grid.recipe_position(x, y)
        if self.basis == "Inner Die":
            ix, iy, _, _ = grid.inner_position(col, row, u, v)
        else:
            ix, iy = grid.indices(col, row)
            if self.basis == "Reticle":
                (ix, iy), _ = reticle_indices(self.layout, ix, iy)
        x, y = x * grid.radius, y * grid.radius
        for _ in range(self.turns):
            ix, iy = iy, -ix
            x, y = y, -x
        # Only use rounded grid fractions for cell membership, never for distances.
        w, h = self.native_pitch
        dx = x - self.origin[0] - ix * w
        dy = y - self.origin[1] - iy * h
        if self.scale:
            dx *= self.pitch[0] / w
            dy *= self.pitch[1] / h
        return dict(item, die_x=ix, die_y=iy, xrel=dx, yrel=dy)

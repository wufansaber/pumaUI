"""Wafer geometry in stage microns. Rows increase downwards, defect Y upwards."""

from math import asin, ceil, floor, hypot, sqrt

from ..machine_profile import MIN_EDGE_UM
from .reticle import reticle_dimensions

WAFER_DIAMETER_UM = 300000.0
PARTIAL_LIMIT_UM = 148500


def die_grid_dimensions(pitch_width: float, pitch_height: float, diameter=WAFER_DIAMETER_UM) -> tuple[int, int]:
    """Return the grid dimensions for the configured wafer."""
    if pitch_width <= 0 or pitch_height <= 0:
        return 58, 58
    return (
        max(1, min(250, int(ceil(diameter / pitch_width)))),
        max(1, min(250, int(ceil(diameter / pitch_height)))),
    )


def centered_die_origin(columns: int, rows: int) -> tuple[int, int]:
    return max(0, columns // 2), max(0, rows // 2)


def _die_grid_geometry(x, y, side, diameter, columns, rows, pitch_width, pitch_height, corner, anchor):
    scale = side / diameter
    w, h = (pitch_width * scale, pitch_height * scale) if pitch_width > 0 and pitch_height > 0 else (
        side / columns, side / rows
    )
    cx, cy = x + side / 2, y + side / 2
    if corner is not None:
        return cx + corner[0]*scale - anchor[0]*w, cy + corner[1]*scale - anchor[1]*h, w, h
    return cx - columns*w/2, cy - rows*h/2, w, h


def inspection_layout(recipe):
    wafer = recipe.get("wafer_properties") or {}
    layout = {} if wafer.get("type") == "Blank" else recipe.get("wafer_map") or {}
    raw = wafer.get("diameter_mm") or wafer.get("diameter")
    try:
        diameter = float(str(raw).lower().replace("mm", "").strip()) * 1000
    except ValueError:
        diameter = layout.get("diameter_um") or WAFER_DIAMETER_UM
    return {**layout, "diameter_um": diameter if diameter > 0 else WAFER_DIAMETER_UM}


def edge_boundary_fraction(state, wafer_radius_um=150000.0):
    method = state.get("edge_exclusion_method")
    value = float(state.get("edge_exclusion_value", 3000))
    if method == "As % of radius":
        fraction = 1 - value / 100
    elif method == "To current stage position":
        fraction = float(state.get("stage_radius_fraction", 0.78))
    else:
        fraction = 1 - value / wafer_radius_um
    return max(0.0, min(1.0 - MIN_EDGE_UM / wafer_radius_um, fraction))


def excluded_group(group):
    return (group.get("kind") == "DCA" or group.get("threshold") == "Do Not Inspect"
            or group.get("care") is False or group.get("type") in ("DCA", "Do Not Care", "DNCA")
            or "do not" in str(group.get("name", "")).lower())


def region_type(threshold):
    """Read the explicit region type, with a fallback for older recipe thresholds."""
    kind = str(threshold.get("region_type", "")).strip().casefold()
    if kind:
        return "Array" if kind in ("array", "array region") else "Logic"
    if "use_fourier_filter" in threshold:
        return "Array" if threshold["use_fourier_filter"] else "Logic"
    if (threshold.get("algorithm") == "ArrayMode"
            or threshold["name"].strip().casefold() in ("array", "array region")):
        return "Array"
    return "Logic"


def threshold_expansion_order(state, *, default=False):
    """Keep region order within each type unless overridden. Exclusions are never movable."""
    types = {t["name"]: region_type(t) for t in state.get("thresholds") or []
             if t["name"] != "Do Not Inspect"}
    names = list(types)
    if not default and not state.get("always_use_default_expansion_order", True):
        saved = state.get("expansion_order") or []
        names = list(dict.fromkeys([n for n in saved if n in types] + names))
    return sorted(names, key=lambda name: types[name] == "Array")


def inspection_rectangle(area, state, *, exclusion=False):
    """Inset care and expand exclusion masks without changing the drawn rectangle."""
    border = state.get("border")
    size = state.get("die_size_um")
    if not border or not size:
        return area[:4]
    dx = max(0.0, float(border.get("x", 0))) / float(size[0])
    dy = max(0.0, float(border.get("y", 0))) / float(size[1])
    x, y, w, h = area[:4]
    if exclusion:
        return [x - dx, y - dy, w + 2 * dx, h + 2 * dy]
    return [x + dx, y + dy, max(0, w - 2 * dx), max(0, h - 2 * dy)]


def inspection_group_masks(state):
    """Resolve threshold ownership without enlarging the combined inspection footprint.

    An earlier region can claim its drawn edge where a later region is already
    inspecting. A gap left by insufficient overlap must remain uninspected.
    """
    groups = state.get("groups") or []
    thresholds = state.get("thresholds") or []
    fallback = thresholds[0]["name"] if thresholds else None
    order = threshold_expansion_order(state)
    ranks = {name: i for i, name in enumerate(order)}
    by_rank = {}
    masks = [[] for _ in groups]
    drawn = [[] for _ in groups]
    for i, group in enumerate(groups):
        if (not group.get("enabled", True) or excluded_group(group) or group.get("npi_template")
                or "Page Break" in group.get("kind", "")):
            continue
        for area in group.get("areas") or []:
            if len(area) < 4 or "DCA" in area[4:] or area[2] <= 0 or area[3] <= 0:
                continue
            rect = inspection_rectangle(area, state)
            masks[i].append(rect)
            if rect[2] > 0 and rect[3] > 0 and rect != area[:4]:
                drawn[i].append(area[:4])
        if drawn[i]:
            rank = ranks.get(group.get("threshold") or fallback, len(order))
            by_rank.setdefault(rank, []).append(i)

    # Only transfer the shared border. The group grid still decides which
    # interior wins when both inset rectangles cover the same point.
    for rank in sorted(by_rank):
        current = by_rank.pop(rank)
        if not by_rank:
            break
        later = [j for indexes in by_rank.values() for j in indexes]
        lower = [rect for j in later for rect in masks[j]]
        interior = [rect for i in current for rect in masks[i]]
        claimed = []
        for i in current:
            shared = list(_layer_rectangles([(drawn[i], interior), (lower, [])], intersect=True))
            masks[i].extend(shared)
            claimed.extend(shared)
        if claimed:
            for j in later:
                masks[j] = list(_layer_rectangles([(masks[j], claimed)]))
    return zip(groups, masks)


def intersection_sources(parents, by_name):
    """Resolve nested intersections to the original CA or Page Break groups."""
    pending = list(parents)
    visited = set()
    sources = []
    while pending:
        group = pending.pop()
        if group.get("derived_operation") != "intersection":
            sources.append(group)
            continue
        if group.get("name") in visited:
            continue
        visited.add(group.get("name"))
        names = group.get("parents") or []
        if len(names) != 2 or any(name not in by_name for name in names):
            return []
        pending.extend(by_name[name] for name in names)
    return sources


def page_break_exclusions(groups, *, border_state=None):
    """Exclude active bands except for explicitly inspected crossings of their own groups."""
    parents = {g.get("name") for g in groups
               if g.get("kind") == "ACA" and g.get("enabled", True) and g.get("name")}
    bands = [g for g in groups if g.get("kind") in ("Horizontal Page Break", "Vertical Page Break")
             and g.get("enabled", True) and g.get("parent") in parents]
    if not bands:
        return []
    names = {g.get("name") for g in bands}
    by_name = {g.get("name"): g for g in groups}
    openings = {}
    for group in groups:
        if (group.get("derived_operation") != "intersection" or not group.get("enabled", True)
                or excluded_group(group)):
            continue
        sources = {g.get("name") for g in intersection_sources([group], by_name)}
        if len(sources) < 2 or not names.issuperset(sources):
            continue
        for area in group.get("areas", []):
            rect = inspection_rectangle(area, border_state) if border_state else area[:4]
            if rect[2] > 0 and rect[3] > 0:
                for name in sources:
                    openings.setdefault(name, []).append(rect)
    excluded = []
    for group in bands:
        areas = [a[:4] for a in group.get("areas") or [] if len(a) >= 4 and a[2] > 0 and a[3] > 0]
        if border_state:
            areas = [inspection_rectangle(a, border_state, exclusion=True) for a in areas]
        holes = openings.get(group.get("name"))
        excluded.extend(_layer_rectangles([(areas, holes)]) if holes else areas)
    return excluded


def care_rectangles(test, *, apply_border=False):
    care, excluded = [], []
    state = test.get("care_areas") or {}
    wafer = state.get("coordinate_space") == "wafer"
    if wafer and not state.get("groups"):
        return [[0.0, 0.0, 1.0, 1.0]], []
    groups = state.get("groups") or []
    excluded.extend(page_break_exclusions(groups, border_state=state if apply_border else None))
    for group in groups:
        if not group.get("enabled", True) or "Page Break" in group.get("kind", ""):
            continue
        skip = excluded_group(group)
        for area in group.get("areas") or []:
            if len(area) >= 4 and area[2] > 0 and area[3] > 0:
                if wafer and wafer_care_area(area) <= 0:
                    continue
                if skip or "DCA" in area[4:]:
                    excluded.append(inspection_rectangle(area, state, exclusion=True) if apply_border else area[:4])
                else:
                    care.append(inspection_rectangle(area, state) if apply_border else area[:4])
    return care, excluded


def inside_care_area(u, v, rectangles):
    care, excluded = rectangles

    def contains(rect):
        x, y, w, h = rect
        return x <= u < x + w and y <= v < y + h

    return not any(map(contains, excluded)) and (not care or any(map(contains, care)))


class InspectionGrid:
    """Use Edit Map pitch and origin, or the legacy 31x31 preview before setup."""

    def __init__(self, plan, layout=None):
        layout = layout or {}
        self.plan = plan
        if (layout.get("edge_distance_um") is not None and not plan.get("edge_exclusion_configured")
                and not plan.get("edge_exclusion_enabled")):
            self.plan = dict(plan, edge_exclusion_enabled=True, edge_exclusion_method="In microns",
                             edge_exclusion_value=layout["edge_distance_um"])
        self.diameter = float(layout.get("diameter_um") or WAFER_DIAMETER_UM)
        self.radius = self.diameter / 2
        w = float(layout.get("die_pitch_width") or 0)
        h = float(layout.get("die_pitch_height") or 0)
        self.defined = w > 0 and h > 0
        self.columns, self.rows = die_grid_dimensions(w, h, self.diameter) if self.defined else (31, 31)
        self.origin = layout.get("origin_die") or centered_die_origin(self.columns, self.rows)
        self.left, self.top, self.width, self.height = _die_grid_geometry(
            -self.radius, -self.radius, self.diameter, self.diameter, self.columns, self.rows,
            w, h, layout.get("die_corner_stage"), self.origin,
        )
        self.invalid = {tuple(cell) for cell in layout.get("invalid_die") or []}
        self.reticle = reticle_dimensions(layout)
        self.reference = layout.get("reference_die") or self.origin
        self.allowed = bool(layout.get("allow_partial_die", True))
        self.inner_columns = int(layout.get("inner_die_columns", 1))
        self.inner_rows = int(layout.get("inner_die_rows", 1))
        self.inner_defined = bool(layout.get("inner_die_defined")
                                  and 1 <= self.inner_columns <= 100 and 1 <= self.inner_rows <= 100)

    @property
    def inner(self):
        return self.inner_defined and self.plan.get("inspection_type") == "Inner Die"

    @property
    def boundary_key(self):
        return "inner_die_edge_exclusion_um" if self.inner else "partial_die_edge_exclusion_um"

    @property
    def boundary_um(self):
        return float(self.plan.get(self.boundary_key, 0 if self.inner else MIN_EDGE_UM))

    @property
    def inner_width(self):
        return self.width / self.inner_columns

    @property
    def inner_height(self):
        return self.height / self.inner_rows

    @property
    def partial(self):
        return self.allowed and self.plan.get("inspection_type") == "Partial Die"

    @property
    def limit(self):
        return min(PARTIAL_LIMIT_UM, self.radius)

    @property
    def annular_radius(self):
        """Reference circle for assigning modes. It never clips the inspection area."""
        distance = float(self.plan.get("annular_distance_um", self.radius * 0.03))
        return max(0.0, min(self.radius, self.radius - distance))

    @property
    def inspection_radius(self):
        # A zero die-specific boundary is valid. The hardware still excludes 2 mm.
        if not (self.partial or self.inner):
            return max(0.0, self.radius - MIN_EDGE_UM)
        distance = self.boundary_um
        if not 0 <= distance < self.limit:
            return 0.0
        radius = max(0.0, self.radius - max(distance, MIN_EDGE_UM))
        if self.plan.get("edge_exclusion_enabled"):
            radius = min(radius, self.radius * edge_boundary_fraction(self.plan, self.radius))
        return radius

    def indices(self, col, row):
        return col - self.origin[0], self.origin[1] - row

    def key(self, col, row):
        x, y = self.indices(col, row)
        return f"{x},{y}"

    def mode(self, col, row):
        return (self.plan.get("overrides") or {}).get(self.key(col, row), "Primary Threshold")

    def corner(self, col, row):
        return self.left + col * self.width, self.top + row * self.height

    def distances(self, col, row):
        x, y = self.corner(col, row)
        right, bottom = x + self.width, y + self.height
        near = hypot(max(0, x, -right), max(0, y, -bottom))
        far = hypot(max(abs(x), abs(right)), max(abs(y), abs(bottom)))
        return near, far

    def inner_span(self, col, row, inner_row):
        """Half-open range of complete children on this row of a recipe die."""
        x, y = self.corner(col, row)
        w, h = self.inner_width, self.inner_height
        top = y + inner_row * h
        far_y = max(abs(top), abs(top + h))
        radius = self.inspection_radius
        if far_y >= radius:
            return range(0)
        # Both horizontal corners must fit at the row's narrowest chord.
        half = sqrt(radius**2 - far_y**2)
        start = max(0, ceil((-half - x) / w - 1e-10))
        stop = min(self.inner_columns, floor((half - x) / w + 1e-10))
        return range(start, stop)

    def inner_count(self, col, row):
        if self.distances(col, row)[1] <= self.inspection_radius:
            return self.inner_columns * self.inner_rows
        return sum(len(self.inner_span(col, row, r)) for r in range(self.inner_rows))

    def _child_position(self, u, v):
        # At shared lines choose the cell to the right/below, as for recipe cells.
        # Remove conversion noise at integer boundaries before taking the floor.
        a = round(u * self.inner_columns, 10)
        b = round(v * self.inner_rows, 10)
        i = min(floor(a), self.inner_columns - 1)
        j = min(floor(b), self.inner_rows - 1)
        return i, j, a - i, b - j

    def inner_position(self, col, row, u, v):
        """Child indices and micron offsets from its lower left, in defect coordinates."""
        dx, dy = self.indices(col, row)
        i, j, du, dv = self._child_position(u, v)
        return (dx * self.inner_columns + i, dy * self.inner_rows + self.inner_rows - 1 - j,
                du * self.inner_width, (1 - dv) * self.inner_height)

    def eligible(self, col, row):
        if not (0 <= col < self.columns and 0 <= row < self.rows) or (col, row) in self.invalid:
            return False
        near, far = self.distances(col, row)
        if self.inner:
            if not self.allowed and far > self.radius:
                return False
            if far <= self.inspection_radius:
                return True
            return near < self.inspection_radius and any(
                self.inner_span(col, row, r) for r in range(self.inner_rows)
            )
        return near < self.inspection_radius if self.partial else far <= self.inspection_radius

    def cells(self, *, inspected=False):
        for row in range(self.rows):
            for col in range(self.columns):
                if self.eligible(col, row) and (not inspected or self.mode(col, row) != "Do Not Inspect"):
                    yield col, row

    def edge_cells(self):
        """Return the wafer edge for the active geometry, independent of assigned modes."""
        if self.partial or self.inner:
            radius = self.inspection_radius
            for cell in self.cells():
                near, far = self.distances(*cell)
                if near < radius < far:
                    yield cell
            return

        # Full Die has no clipped cells. Gaps inside a row do not create extra edges.
        for row in range(self.rows):
            for first in range(self.columns):
                if self.eligible(first, row):
                    yield first, row
                    break
            else:
                continue
            for last in range(self.columns - 1, first, -1):
                if self.eligible(last, row):
                    yield last, row
                    break

    def random_row_issues(self):
        """Longest consecutive scan in each occupied row, including unreported reference dies."""
        longest = {}
        previous = None
        length = 0
        for col, row in self.cells(inspected=True):
            length = length + 1 if previous == (col - 1, row) else 1
            longest[row + 1] = max(longest.get(row + 1, 0), length)
            previous = (col, row)
        if not longest:
            return "Random mode requires at least two adjacent die in a row.", ""
        short = [str(row) for row, count in longest.items() if count < 2]
        pairs = [str(row) for row, count in longest.items() if count == 2]
        def describe(rows):
            return ", ".join(rows[:8]) + (" ..." if len(rows) > 8 else ".")

        error = ("Random mode requires two adjacent die in each inspected row. Check row(s) "
                 + describe(short)) if short else ""
        tip = ("Three adjacent die are recommended in row(s) " + describe(pairs)) if pairs else ""
        return error, tip

    def recipe_position(self, x, y):
        """Convert normalized, Y-up defect coordinates into a map cell and die fractions."""
        u = round((x * self.radius - self.left) / self.width, 12)
        v = round((-y * self.radius - self.top) / self.height, 12)
        col, row = floor(u), floor(v)
        return col, row, u - col, v - row

    def locate(self, x, y):
        if hypot(x, y) * self.radius > self.inspection_radius:
            return None
        col, row, u, v = self.recipe_position(x, y)
        if not self.eligible(col, row):
            return None
        if self.inner:
            i, j, _, _ = self._child_position(u, v)
            if i not in self.inner_span(col, row, j):
                return None
        return col, row, u, v

    def sample_point(self, defect, rectangles):
        point = self.locate(float(defect["x"]), float(defect["y"]))
        if point is None:
            return "Do Not Inspect"
        col, row, u, v = point
        defect["die_x"], defect["die_y"] = self.indices(col, row)
        if self.inner_defined:
            ix, iy, _, _ = self.inner_position(col, row, u, v)
            defect.update(inner_die_x=ix, inner_die_y=iy)
        if self.partial or self.inner:
            defect["partial_die"] = self.distances(col, row)[1] > self.inspection_radius
        if not inside_care_area(u, v, rectangles):
            return "Do Not Inspect"
        return self.mode(col, row)

    def area_um2(self, col, row):
        radius = self.inspection_radius
        if self.distances(col, row)[1] <= radius:
            return self.width * self.height

        if self.inner:
            return self.inner_count(col, row) * self.inner_width * self.inner_height

        return circle_rectangle_area(radius, *self.corner(col, row), self.width, self.height)


def circle_rectangle_area(radius, x, y, width, height):
    """Area of an axis-aligned rectangle inside a circle centered at (0, 0)."""
    if radius <= 0 or width <= 0 or height <= 0:
        return 0.0

    def quadrant(x, y):
        # Signed area from (0,0) to (x,y) inside the disk.
        w, h = min(abs(x), radius), min(abs(y), radius)
        flat = min(w, sqrt(radius**2 - h**2))

        def integral(t):
            return (t * sqrt(radius**2 - t**2) + radius**2 * asin(t / radius)) / 2

        area = flat * h + integral(w) - integral(flat)
        return -area if x * y < 0 else area

    r, b = x + width, y + height
    return quadrant(r, b) - quadrant(x, b) - quadrant(r, y) + quadrant(x, y)


def wafer_care_area(rect):
    x, y, width, height = rect[:4]
    dx = max(0, x - 0.5, 0.5 - x - width)
    dy = max(0, y - 0.5, 0.5 - y - height)
    if dx * dx + dy * dy >= 0.25:
        return 0.0
    return circle_rectangle_area(0.5, x - 0.5, y - 0.5, width, height)


def wafer_coverage(care, excluded):
    """Union of wafer rectangles minus exclusions, clipped to the circular wafer."""
    if not care:
        return 0.0
    if len(care) == 1 and not excluded:
        return wafer_care_area(care[0])
    return wafer_layers_coverage([(care, excluded)])


def wafer_layers_coverage(layers):
    """Union after applying each test's exclusions only to its own areas."""
    return _layers_coverage(layers, wafer_care_area)


def die_coverage(care, excluded):
    """Fraction of a single die covered by at least one CA and no DCA."""
    def clipped_area(rect):
        x, y, w, h = rect
        return max(0, min(1, x+w) - max(0, x)) * max(0, min(1, y+h) - max(0, y))

    return _layers_coverage([(care, excluded)], clipped_area) if care else 0.0


def _layers_coverage(layers, rectangle_area):
    return sum((rectangle_area(rect) for rect in _layer_rectangles(layers)), 0.0)


def _layer_rectangles(layers, *, intersect=False):
    """Sweep the union or intersection of layers after per-layer exclusions."""
    combine = all if intersect else any
    events = []
    for index, (care, excluded) in enumerate(layers):
        for mask, rectangles in enumerate((care, excluded)):
            for x, y, w, h in rectangles:
                key = index, mask
                events.extend(((x, 1, y, y+h, key), (x+w, -1, y, y+h, key)))
    if not events:
        return
    events.sort()
    active = {}
    left = events[0][0]
    for right, delta, top, bottom, mask in events:
        if right > left and active:
            counts = [[0, 0] for _ in layers]
            previous = 0
            for (y, (index, excluded_band)), change in sorted(active.items()):
                if y > previous and combine(care and not excluded for care, excluded in counts):
                    yield [left, previous, right-left, y-previous]
                counts[index][excluded_band] += change
                previous = y
        for key, step in (((top, mask), delta), ((bottom, mask), -delta)):
            active[key] = active.get(key, 0) + step
            if not active[key]:
                del active[key]
        left = right


def inspection_geometry(layout, tests):
    """Keep the geometry used by the run, even if the recipe is edited before review."""
    fields = ("diameter_um", "die_pitch_width", "die_pitch_height", "origin_die", "die_corner_stage",
              "invalid_die", "allow_partial_die", "edge_distance_um", "inner_die_defined",
              "inner_die_columns", "inner_die_rows", "reticle_qualification", "reticle_width",
              "reticle_height", "reticle_size", "reference_die", "klarf_die_basis", "klarf_orientation",
              "klarf_use_pitch", "klarf_pitch_width", "klarf_pitch_height", "klarf_scale_defect_coordinates",
              "klarf_use_sample_center", "klarf_center_x", "klarf_center_y")
    keys = ("inspection_type", "partial_die_edge_exclusion_um", "inner_die_edge_exclusion_um",
            "annular_distance_um",
            "edge_exclusion_enabled",
            "edge_exclusion_method", "edge_exclusion_value", "stage_radius_fraction",
            "edge_exclusion_configured", "overrides")
    layers = {}
    for test in tests:
        plan = test.get("sample_plan") or {}
        if plan.get("inspection_type") not in ("Partial Die", "Inner Die"):
            continue
        care, excluded = care_rectangles(test, apply_border=True)
        layers[test.get("name", "Test 1")] = {
            "plan": {k: plan[k] for k in keys if k in plan}, "care": care, "excluded": excluded,
        }
    if not layers and not layout.get("inner_die_defined") and not layout.get("die_pitch_width"):
        return {}
    return {"layout": {k: layout[k] for k in fields if k in layout}, "layers": layers}

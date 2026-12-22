"""Copy & Fill geometry in die fractions. The stage mark bounds the last copy."""

import math


def contains_area(parent, area):
    x, y, width, height = parent[:4]
    left, top, w, h = area[:4]
    return (left >= x - 1e-12 and top >= y - 1e-12
            and left + w <= x + width + 1e-12 and top + h <= y + height + 1e-12)


def exclusion_copies(areas, start):
    """Translate the new exclusions from their parent CA to every other CA."""
    targets = [area for area in areas if "DCA" not in area[4:]]
    templates = {}
    occupied = set()
    for i, area in enumerate(areas):
        if "DCA" not in area[4:]:
            continue
        occupied.add(tuple(round(v, 12) for v in area[:4]))
        if i < start:
            continue
        parent = next((a for a in targets if contains_area(a, area)), None)
        if parent is None:
            raise ValueError("Define each Don't Care Area completely inside a Care Area.")
        offset = (area[0] - parent[0], area[1] - parent[1], *area[2:4])
        templates[tuple(round(v, 12) for v in offset)] = offset
    if not templates:
        raise ValueError("Mark a Don't Care Area inside a Care Area before clicking Fill.")
    copies = []
    for x, y, width, height, *_ in targets:
        for dx, dy, w, h in templates.values():
            if dx + w > width + 1e-12 or dy + h > height + 1e-12:
                raise ValueError("The exclusion does not fit in every Care Area. No copies were added.")
            rect = [x + dx, y + dy, w, h]
            key = tuple(round(v, 12) for v in rect)
            if key not in occupied:
                occupied.add(key)
                copies.append([*rect, "DCA"])
    return copies


def block_bounds(areas):
    return (min(a[0] for a in areas), min(a[1] for a in areas),
            max(a[0] + a[2] for a in areas), max(a[1] + a[3] for a in areas))


def _image_pitch(image, bounds, axis, available):
    """Find the first repeating offset of a textured patch on the simulated die."""
    if image is None or image.isNull():
        return None
    sizes = image.width(), image.height()
    pixels = sizes[axis]
    width = (bounds[axis + 2] - bounds[axis]) * pixels
    last = math.floor(available * pixels + 1e-9)
    if width < 3 or last <= 2 * width:
        return None

    def samples(i):
        start = bounds[i] * sizes[i]
        extent = (bounds[i + 2] - bounds[i]) * sizes[i]
        return [int(start + (n + .5) * extent / 9) for n in range(9)]

    # Compare along the direction of motion. Stripes parallel to it carry no
    # information about pitch. Use the backing image, never the painted marks.
    points = [(x, y) if axis == 0 else (y, x)
              for y in samples(1 - axis) for x in samples(axis)]
    values = [image.pixel(x, y) >> 8 & 255 for x, y in points]
    lines = [values[i:i + 9] for i in range(0, len(values), 9)]
    contrast = sum(max(line) - min(line) for line in lines) / len(lines)
    if contrast < 16:
        return None

    def matches(offset):
        dx, dy = (offset, 0) if axis == 0 else (0, offset)
        budget = contrast * .09 * len(points)
        for (x, y), value in zip(points, values):
            budget -= abs((image.pixel(x + dx, y + dy) >> 8 & 255) - value)
            if budget < 0:
                return False
        return True

    # A single matching site does not establish a period.
    for pitch in range(math.floor(width + 1e-9) + 1, last // 2 + 1):
        repeats = last // pitch
        if matches(pitch) and matches(2 * pitch) and (repeats == 2 or matches(repeats * pitch)):
            return pitch / pixels
    return None


def automatic_fill(areas, point, image=None, *, minimum_gap=(0, 0), settings=None):
    """Resolve a settings mode into counts and gaps in normalized die coordinates."""
    bounds = block_bounds(areas)
    settings = settings or {}
    mode = settings.get("mode", "default")
    config = {"mode": mode}
    for axis, count_key, gap_key in ((0, "columns", "gap_x"), (1, "rows", "gap_y")):
        size = bounds[axis + 2] - bounds[axis]
        travel = point[axis] - bounds[axis + 2]
        if size <= 0 or travel < -1e-12:
            raise ValueError("Move the crosshair below and to the right of the last corner, then click Fill.")
        travel = max(0.0, travel)
        if mode == "counts":
            count = settings[count_key]
            pitch = travel / (count - 1) if count > 1 else size
            if pitch < size - 1e-12:
                raise ValueError("The requested rows or columns would overlap. Reduce the count.")
        elif mode == "gap":
            pitch = size + settings[gap_key]
            count = 1 + math.floor(travel / pitch + 1e-9)
        else:
            minimum_pitch = size + minimum_gap[axis]
            count = 1 + math.floor(travel / minimum_pitch + 1e-9)
            pitch = travel / (count - 1) if count > 1 else size
            # Align to the simulated pattern only if it still fits the maximum count.
            period = _image_pitch(image, bounds, axis, travel)
            if period and minimum_pitch - 1e-12 <= period <= pitch + 1e-12:
                pitch = period
        config[count_key] = count
        config[gap_key] = max(0.0, pitch - size)
    return config


def repeat_block(areas, point, config):
    """Repeat every member, including exclusion tags, without clipping any rectangle."""
    left, top, right, bottom = block_bounds(areas)
    rows, columns = config["rows"], config["columns"]
    dx, dy = right - left + config["gap_x"], bottom - top + config["gap_y"]
    if rows == columns == 1:
        raise ValueError("There is no room for a separate copy. Move farther down and right or adjust Fill Settings.")
    if (right + (columns - 1) * dx > point[0] + 1e-9 or
            bottom + (rows - 1) * dy > point[1] + 1e-9):
        raise ValueError("The copies exceed the marked region. Reduce the counts or spacing in Fill Settings.")
    if rows * columns * len(areas) > 10000:
        raise ValueError("This fill exceeds 10,000 rectangles. Select a smaller region or increase spacing.")
    return [[x + col * dx, y + row * dy, *rest]
            for row in range(rows) for col in range(columns) for x, y, *rest in areas]

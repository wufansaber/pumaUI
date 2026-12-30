"""Wafer Scale Profile thresholds and shared WSP/GAP simulator image sampling."""
from functools import lru_cache
from math import isfinite, sqrt

from .die_grid import _layer_rectangles, care_rectangles


WSP_DEFAULTS = {"Mean Threshold": 4095.0, "Max Threshold": 4095.0}


def wsp_detected(candidate, parameters):
    try:
        mean = float(candidate.get("raw_mean_intensity", candidate.get("region_raw_mean")))
        pixel = float(candidate.get("raw_intensity", candidate.get("pixel_raw_intensity")))
        mean_limit = float(parameters["Mean Threshold"])
        pixel_limit = float(parameters["Max Threshold"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return False
    return (isfinite(mean) and isfinite(pixel)
            and mean > mean_limit >= 0 and pixel > pixel_limit >= 0)


def _local_noise(source, channel, rect, px, py):
    """Estimate normalized contrast around a candidate without counting its own signal."""
    left, top, width, height = rect
    shift = 24 - 8 * channel
    samples = [
        (source.pixel(x, y) >> shift) & 255
        for y in range(max(top, py - 1), min(top + height, py + 2))
        for x in range(max(left, px - 1), min(left + width, px + 2))
        if (x, y) != (px, py)
    ]
    if len(samples) < 2:
        return None
    mean = sum(samples) / len(samples)
    return sqrt(sum((v - mean) ** 2 for v in samples) / len(samples)) / 255


def intensity_sampler(test, layout, grid, masks):
    """Sample a channel before processing. Cache region means only for this scan."""
    from ..photo_wafer import CENTER, die_rect, photo
    from ..simulation_imaging import simulated_die_image

    wafer = (test.get("care_areas") or {}).get("coordinate_space") == "wafer"
    image = photo() if layout.get("photo_rect") else None
    _, exclusions = care_rectangles(test, apply_border=True)

    @lru_cache(maxsize=None)
    def ranges(region, width, height):
        def pixels(rectangles):
            for x, y, w, h in rectangles:
                left, top = max(0, int(x * width)), max(0, int(y * height))
                right = min(width, max(left + 1, round((x + w) * width)))
                bottom = min(height, max(top + 1, round((y + h) * height)))
                if right > left and bottom > top:
                    yield left, top, right - left, bottom - top

        # Earlier groups own overlaps, just as in the candidate assignment.
        layers = []
        excluded = list(pixels(exclusions))
        for group, rects in masks:
            if not rects:
                continue
            if (group.get("threshold") or region) == region:
                layers.append((pixels(rects), excluded.copy()))
            else:
                excluded.extend(pixels(rects))
        if not layers:
            layers.append(([(0, 0, width, height)], excluded))
        return list(_layer_rectangles(layers))

    @lru_cache(maxsize=None)
    def region_mean(region, channel, rect):
        left, top, width, height = rect
        source = image if image is not None else simulated_die_image(channel)
        shift = 24 - 8 * channel
        total = count = 0
        for x, y, w, h in ranges(region, width, height):
            for j in range(y, y + h):
                for i in range(x, x + w):
                    if wafer and ((i + .5) / width - .5)**2 + ((j + .5) / height - .5)**2 > .25:
                        continue
                    total += (source.pixel(left + i, top + j) >> shift) & 255
                    count += 1
        return total * 4095 / (count * 255) if count else None

    def measure(candidate, region, channel, *, wsp, local_noise):
        x, y = candidate["x"], candidate["y"]
        source = image if image is not None else simulated_die_image(channel)
        if wafer:
            u, v = (1 + x) / 2, (1 - y) / 2
        else:
            col, row, u, v = grid.recipe_position(x, y)
        if image is None:
            rect = (0, 0, source.width(), source.height())
        elif wafer:
            size = int(layout.get("photo_diameter_px", 1677))
            cx, cy = layout.get("photo_center_px", CENTER)
            rect = (int(cx) - size // 2, int(cy) - size // 2, size, size)
        else:
            rect = tuple(die_rect(*grid.indices(col, row)))
        left, top, width, height = rect
        if (left < 0 or top < 0 or left + width > source.width() or top + height > source.height()
                or not 0 <= u <= 1 or not 0 <= v <= 1):
            return
        px = left + min(width - 1, int(u * width))
        py = top + min(height - 1, int(v * height))
        if local_noise:
            candidate["local_noise"] = _local_noise(source, channel, rect, px, py)
        if wsp:
            candidate["raw_mean_intensity"] = region_mean(region, channel, rect)
            # Like photo_die, use the RGB planes for the three simulator channels.
            candidate["raw_intensity"] = ((source.pixel(px, py) >> (24 - 8 * channel)) & 255) * 4095 / 255

    return measure

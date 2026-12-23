"""Lot image snapshots and intensity-based alignment for NanoPoint setup."""
import json
from heapq import nlargest
from math import sqrt

from ...qt_compat import QTransform
from .nanopoint_search import _encode_png, _rows, centered_box, difference_image, pixel_box, stored_image


def snapshot_images(template, *, replace=False):
    images = template.setdefault("images", {})
    for key in ("test", "reference", "difference", "golden", "sem"):
        if key in images and not replace:
            continue
        image = stored_image(dict(template, images={}), key)
        if image.isNull():
            continue
        images[key] = _encode_png(image)
        if key == "sem":
            sem = template["sem"]
            header = image.text("DefectBoundingBox") or image.text("BoundingBox")
            if header and not sem.get("bounding_box"):
                try:
                    rect = json.loads(header) if header.startswith("[") else header.replace(",", " ").split()
                    sem["bounding_box"] = normalized_box(rect, image)
                except (ValueError, TypeError):
                    pass
    if "test" in images and "reference" in images and ("difference" not in images or
                                                       (replace and not template.get("difference_path"))):
        test, ref = stored_image(template, "test"), stored_image(template, "reference")
        images["difference"] = _encode_png(difference_image(test, ref.scaled(test.size())))
    template["has_sem_image"] = bool(images.get("sem") or template.get("has_sem_image"))


def normalized_box(rect, image):
    x, y, w, h = map(float, rect)
    if max(x + w, y + h) > 1:
        x, w = x / image.width(), w / image.width()
        y, h = y / image.height(), h / image.height()
    if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
        raise ValueError("Invalid SEM defect bounding box")
    return [x, y, w, h]


def sem_image(template):
    image = stored_image(template, "sem")
    angle = template["sem"].get("rotation", 0)
    return image.transformed(QTransform().rotate(angle)) if angle else image


def aligned_area(point, image, size):
    w, h = min(1, size / image.width()), min(1, size / image.height())
    return [max(0, min(1 - w, point[0] - w / 2)), max(0, min(1 - h, point[1] - h / 2)), w, h]


def correlate(source, optical, box, size, scale=1.0):
    """Search a context around the source box with sampled normalized cross-correlation.

    Use a coarse scan followed by integer-pixel refinement. Flat imagery has no
    alignment evidence. The operator can supply a pair of landmarks instead.
    """
    if source.isNull() or optical.isNull() or not box:
        return []
    x, y, w, h = pixel_box(box, source)
    cx, cy = x + w // 2, y + h // 2
    radius = min(32, max(8, max(w, h)), cx, cy, source.width()-cx-1, source.height()-cy-1)
    if radius < 2:
        return []
    src = _rows(source)
    dst = _rows(optical)
    width, height = optical.width(), optical.height()
    # Keep both high-contrast pixels and regularly spaced background samples.
    step = max(1, radius // 4)
    samples = {(i, j) for i in range(-radius, radius + 1, step)
               for j in range(-radius, radius + 1, step)}
    samples.add((0, 0))
    local = [(src[cy+j][cx+i], i, j) for j in range(-radius, radius+1) for i in range(-radius, radius+1)]
    mean = sum(p[0] for p in local) / len(local)
    samples.update((i, j) for _, i, j in nlargest(12, local, key=lambda p: abs(p[0]-mean)))
    points = [(round(i*scale), round(j*scale), src[cy+j][cx+i]) for i, j in sorted(samples)]
    n = len(points)
    avg = sum(p[2] for p in points) / n
    weights = [(i, j, v - avg) for i, j, v in points]
    energy = sum(c*c for _, _, c in weights)
    if energy < 1:
        return []

    def score(a, b):
        total = squares = cross = 0
        for i, j, c in weights:
            v = dst[b+j][a+i]
            total += v
            squares += v*v
            cross += v*c
        variance = squares - total*total/n
        return min(1., abs(cross) / sqrt(energy * variance)) if variance > 0 else 0.

    border = round(radius*scale)
    if border < 1 or min(width, height) <= 2 * border:
        return []
    stride = max(1, max(width, height) // 100)
    candidates = {}
    for b in range(border, height-border, stride):
        for a in range(border, width-border, stride):
            candidates[a, b] = score(a, b)
    # A single bright pixel can fall between coarse samples.
    for j in range(max(border, cy-4), min(height-border, cy+5)):
        for i in range(max(border, cx-4), min(width-border, cx+5)):
            candidates[i, j] = score(i, j)
    while stride > 1:
        seeds = nlargest(24, candidates, key=candidates.get)
        stride = (stride + 1) // 2
        for a, b in seeds:
            for i in (a-stride, a, a+stride):
                for j in (b-stride, b, b+stride):
                    if border <= i < width-border and border <= j < height-border:
                        candidates[i, j] = score(i, j)
    matches = []
    for a, b in nlargest(100, candidates, key=candidates.get):
        value = candidates[a, b]
        if value < .35:
            break
        if any(abs(a-m["pixel"][0]) < 3 and abs(b-m["pixel"][1]) < 3 for m in matches):
            continue
        area = centered_box(size, width, height, (a/width, b/height))
        matches.append(dict(name=f"Match {len(matches)+1}", pixel=[a, b], score=round(value, 4), area=area))
        if len(matches) == 9:
            break
    return matches

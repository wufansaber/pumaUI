"""Integer-pixel POI matching on a single die. All stored geometry is JSON-safe."""
import base64
from math import sqrt

from ...qt_compat import QBuffer, QColor, QImage, QIODevice, QPainter


def centered_box(size, width=256, height=256, center=(.5, .5)):
    w, h = min(size, width), min(size, height)
    x = min(width - w, max(0, round(center[0] * width) - w // 2))
    y = min(height - h, max(0, round(center[1] * height) - h // 2))
    return [x / width, y / height, w / width, h / height]


def pixel_box(region, image):
    x, y, w, h = region
    width, height = image.width(), image.height()
    x = max(0, min(width - 1, round(x * width)))
    y = max(0, min(height - 1, round(y * height)))
    return x, y, min(width - x, max(1, round(w * width))), min(height - y, max(1, round(h * height)))


def _rows(image):
    gray = image.convertToFormat(QImage.Format_Grayscale8)
    data = gray.constBits()
    if hasattr(data, "setsize"):
        data.setsize(gray.sizeInBytes())
    data = bytes(data)
    stride = gray.bytesPerLine()
    return [data[i:i + gray.width()] for i in range(0, len(data), stride)]


def grab_die_patch(die, template):
    """Crop at an explicit die pixel, never at a normalized wafer location."""
    pixel = template["die_pixel"]
    if not isinstance(pixel, (list, tuple)) or len(pixel) != 2 or any(type(v) is not int for v in pixel):
        raise ValueError("Expected die_pixel to contain two integer pixel coordinates.")
    x, y = pixel
    if not die.valid(x, y):
        raise ValueError(f"{template['name']} is outside the reference die.")
    # Keep the defect centered even near a die edge.
    patch = die.copy(x - 128, y - 128, 256, 256)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not patch.save(buffer, "PNG"):
        raise ValueError("Could not store the reference die patch.")
    return base64.b64encode(buffer.data()).decode("ascii")


def patch_images(template):
    """Use supplied patches when available, otherwise the simulator's line pattern."""
    if template.get("grabbed_patch"):
        test = QImage.fromData(base64.b64decode(template["grabbed_patch"]))
    else:
        test = QImage(template["image_path"]) if template.get("image_path") else QImage()
    ref = QImage(template["reference_path"]) if template.get("reference_path") else QImage()
    if test.isNull():
        ref = QImage(256, 256, QImage.Format_RGB32)
        ref.fill(QColor("black"))
        painter = QPainter(ref)
        painter.setPen(QColor("white"))
        pitch = 34 + int(template.get("source_defect_id", 0)) % 8
        for index in range(-3, 4):
            x = 128 + index * pitch
            painter.drawLine(x - 14, 128, x + 12, 128)
            painter.drawRect(x - 8, 126, 16, 4)
            if index % 2:
                painter.fillRect(x - 4, 124, 8, 8, QColor("white"))
        painter.end()
        test = ref.copy()
        test.setPixelColor(128, 127, QColor("#cccccc"))
    if ref.isNull():
        ref = test.copy()
    elif ref.size() != test.size():
        ref = ref.scaled(test.size())
    return test, ref


def difference_image(test, ref):
    result = test.convertToFormat(QImage.Format_RGB32)
    painter = QPainter(result)
    painter.setCompositionMode(QPainter.CompositionMode_Difference)
    painter.drawImage(0, 0, ref)
    painter.end()
    return result


def display_image(image, state):
    """Map the grayscale signal for display without modifying search pixels."""
    rows = _rows(image)
    if state.get("auto_scale", True):
        lo, hi = min(map(min, rows)), max(map(max, rows))
        if lo == hi:
            lo, hi = 0, 255
    else:
        lo = state.get("color_scale_min", 0) * 255 / 4095
        hi = state.get("color_scale_max", 4095) * 255 / 4095
    if not state.get("false_colors") and (lo, hi) == (0, 255):
        return image.convertToFormat(QImage.Format_Grayscale8)
    colors = []
    for i in range(256):
        value = min(255, max(0, round(255 * (i - lo) / max(.01, hi - lo))))
        color = (QColor.fromHsv(240 - round(value * 240 / 255), 255, 255)
                 if state.get("false_colors") else QColor(value, value, value))
        colors.append(color.rgb())
    raw = b"".join(rows)
    output = QImage(raw, image.width(), image.height(), image.width(), QImage.Format_Indexed8).copy()
    output.setColorTable(colors)
    return output


def _matches(die, pattern, threshold):
    """Find candidate shifts using a high-contrast pixel, then compare the full POI."""
    w, h = len(pattern[0]), len(pattern)
    high, low = max(map(max, pattern)), min(map(min, pattern))
    if high == low or w > len(die[0]) or h > len(die):
        return
    mean = sum(map(sum, pattern)) / (w * h)
    anchor = high if high - mean >= mean - low else low
    ay = next(i for i, row in enumerate(pattern) if anchor in row)
    ax = pattern[ay].index(anchor)
    tolerance = round((1 - threshold) * (high - low))
    accept = bytes(int(abs(i - anchor) <= tolerance) for i in range(256))
    # Ignore nearly constant background when normalizing sparse patterns.
    norm = sum(sum(abs(v - mean) for v in row) for row in pattern)
    order = sorted(range(h), key=lambda i: max(pattern[i]) - min(pattern[i]), reverse=True)
    candidates = {}
    for y in range(len(die) - h + 1):
        mask = die[y + ay].translate(accept)
        pos = mask.find(b"\x01", ax)
        while 0 <= pos <= len(mask) - w + ax:
            x = pos - ax
            error = 0
            for i in order:
                row = die[y + i][x:x + w]
                if row != pattern[i]:
                    error += sum(abs(a - b) for a, b in zip(row, pattern[i]))
                if error > (1 - threshold) * norm:
                    break
            else:
                candidates[x, y] = 1 - error / norm
            pos = mask.find(b"\x01", pos + 1)
    # Keep local maxima only. Resolve flat peaks consistently by pixel order.
    for (x, y), score in candidates.items():
        if not any((candidates.get((i, j), -1), i, j) > (score, x, y)
                   for i in range(x - 1, x + 2) for j in range(y - 1, y + 2)):
            yield x, y, round(score, 5)


def _measure(die, reference, care, noise_box, pixel, variant):
    """Measure only at a previously located MCA, including for other aligned dies."""
    cx, cy, cw, ch = care
    nx, ny, nw, nh = noise_box
    sx = -1 if variant in ("Horizontal", "Both") else 1
    sy = -1 if variant in ("Vertical", "Both") else 1
    x0 = pixel[0] - cw // 2 + (cw - 1 if sx < 0 else 0) - sx * cx
    y0 = pixel[1] - ch // 2 + (ch - 1 if sy < 0 else 0) - sy * cy
    total = count = 0
    for j in range(ny, ny + nh):
        v = y0 + sy * j
        if not 0 <= v < len(die):
            continue
        for i in range(nx, nx + nw):
            if cx <= i < cx + cw and cy <= j < cy + ch:
                continue
            u = x0 + sx * i
            if 0 <= u < len(die[v]):
                total += (die[v][u] - reference[j][i]) ** 2
                count += 1
    peak = max(abs(die[y0 + sy * j][x0 + sx * i] - reference[j][i])
               for j in range(cy, cy + ch) for i in range(cx, cx + cw))
    return {"noise": round(sqrt(total / max(1, count)), 4), "signal": peak}


def measure_wafer(templates, die_paths, size):
    """Read one aligned die at a time. Retain residuals so sensitivity can be retuned."""
    patches = []
    for template in templates:
        test, ref = patch_images(template)
        patches.append((_rows(ref), pixel_box(template["care_area"], test),
                        pixel_box(template["noise_box"], test)))
        for site in template["poi_sites"]:
            site["observations"] = []
    for key, path in die_paths.items():
        col, row = map(int, key.split(","))
        image = QImage(str(path))
        if image.isNull() or image.size() != size:
            raise ValueError(f"Die {key} must match the reference image dimensions: {path}")
        die = _rows(image)
        for template, patch in zip(templates, patches):
            for site in template["poi_sites"]:
                values = _measure(die, *patch, site["pixel"], site["variant"])
                if values["signal"]:
                    site["observations"].append(dict(values, die=[col, row]))


def search_template(template, die_image=None):
    test, ref = patch_images(template)
    if die_image is None:
        # A simulated die contains repeated patches, including mirrored structures.
        die_image = QImage(2 * test.width(), 2 * test.height(), QImage.Format_RGB32)
        painter = QPainter(die_image)
        for col in range(2):
            for row in range(2):
                painter.drawImage(col * test.width(), row * test.height(), test.mirrored(bool(col), bool(row)))
        painter.end()
    die = _rows(die_image)
    px, py, pw, ph = pixel_box(template["poi_box"], test)
    care = pixel_box(template["care_area"], test)
    cx, cy, cw, ch = care
    noise_box = pixel_box(template["noise_box"], test)
    patch = ref.copy(px, py, pw, ph)
    reference = _rows(ref)
    width, height = die_image.width(), die_image.height()
    sites = []
    for variant in ["Original", *template.get("flips", [])]:
        horizontal = variant in ("Horizontal", "Both")
        vertical = variant in ("Vertical", "Both")
        pattern = _rows(patch.mirrored(horizontal, vertical))
        for x, y, score in _matches(die, pattern, float(template.get("search_threshold", .75))):
            def project(i, j):
                return (x + (px + pw - 1 - i if horizontal else i - px),
                        y + (py + ph - 1 - j if vertical else j - py))

            left, top = project(cx + (cw - 1 if horizontal else 0), cy + (ch - 1 if vertical else 0))
            if left < 0 or top < 0 or left + cw > width or top + ch > height:
                continue
            pixel = [left + cw // 2, top + ch // 2]
            sites.append({"pixel": pixel, "variant": variant,
                          "area": [left / width, top / height, cw / width, ch / height],
                          "score": score, **_measure(die, reference, care, noise_box, pixel, variant)})
    return sites

"""Integer-pixel POI matching on a single die. All stored geometry is JSON-safe."""
import base64
from copy import deepcopy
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
    return _encode_png(patch)


def _encode_png(patch):
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not patch.save(buffer, "PNG"):
        raise ValueError("Could not store the template image.")
    return base64.b64encode(buffer.data()).decode("ascii")


def stored_image(template, kind):
    """Prefer the recipe snapshot to the lot file, which may no longer be mounted."""
    encoded = template.get("images", {}).get(kind)
    if encoded:
        return QImage.fromData(base64.b64decode(encoded))
    path = (template.get("sem", {}).get("path") if kind == "sem" else
            template.get("image_path" if kind == "test" else f"{kind}_path"))
    return QImage(path) if path else QImage()


def patch_images(template):
    """Use supplied patches when available, otherwise the simulator's line pattern."""
    if template.get("grabbed_patch"):
        test = QImage.fromData(base64.b64decode(template["grabbed_patch"]))
    else:
        test = stored_image(template, "test")
    ref = (QImage.fromData(base64.b64decode(template["grabbed_reference"]))
           if template.get("grabbed_reference") else stored_image(template, "reference"))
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


def search_variants(template):
    enabled = template.get("flip_search", {})
    return (["Original"] if template.get("search", True) else []) + [
        flip for flip in template.get("flips", []) if enabled.get(flip, True)
    ]


def image_care_group(template, name, threshold, previous=None):
    """Build the same group for automatic creation and explicit POI import."""
    variants = search_variants(template)
    areas = [list(site["area"]) for site in template.get("poi_sites", [])
             if site.get("variant", "Original") in variants]
    group = dict(previous or dict(enabled=True, show=True, cag_code=0, threshold=threshold))
    group.update(name=name, kind="NP Image Care Area", npi_template=template["name"],
                 target_id=template["target_id"], cag_id=template["cag_id"],
                 npi_source_id=template.get("source_defect_id", template["name"]),
                 status="OK", requires_rescan=False, registered=True, verified=True, areas=areas)
    return group


def template_id(template, variant="Original"):
    suffix = {"Original": "", "Horizontal": "-X", "Vertical": "-Y", "Both": "-XY"}[variant]
    return f"{template['target_id']}{suffix}"


def assign_target_ids(state):
    """Allocate once per test. Deleting or reordering rows must not renumber a target."""
    templates = state["templates"]
    used = set()
    next_id = max([state.get("next_target_id", 1), 1] +
                  [t["target_id"] + 1 for t in templates if type(t.get("target_id")) is int])
    for template in templates:
        target = template.get("target_id")
        if type(target) is not int or target < 1 or target in used:
            target = next_id
            next_id += 1
        used.add(target)
        # NP group IDs use the target's namespace, independent of the editable CAG Code.
        template.update(target_id=target, cag_id=target)
        template["template_id"] = template_id(template)
        template["flip_ids"] = {v: template_id(template, v) for v in template.get("flips", [])}
    if used:
        state["next_target_id"] = next_id


def build_search_recipe(state):
    """Compile checked targets in pixel units. Offsets are signed center-to-center."""
    assign_target_ids(state)
    mca, noise = state["mca_size"], state["noise_box_size"]
    if not 5 <= mca <= 21 or not 48 <= noise <= 80:
        raise ValueError("Use MCA sizes 5–21 and noise box sizes 48–80 pixels.")
    targets = []
    for template in state["templates"]:
        if not search_variants(template):
            continue
        image, ref = patch_images(template)
        if min(image.width(), image.height()) < noise:
            raise ValueError(f"{template['name']}: the noise box must fit inside the template image.")
        for key, size in (("care_area", mca), ("noise_box", noise)):
            x, y, w, h = template[key]
            if pixel_box(template[key], image)[2:] != (size, size):
                template[key] = centered_box(size, image.width(), image.height(), (x + w / 2, y + h / 2))
        cx, cy, cw, ch = pixel_box(template["care_area"], image)
        px, py, pw, ph = pixel_box(template["poi_box"], image)
        nx, ny, nw, nh = pixel_box(template["noise_box"], image)
        mx, my = cx + cw // 2, cy + ch // 2
        targets.append({
            "target_id": template["target_id"], "cag_id": template["cag_id"], "name": template["name"],
            "template_ids": {v: template_id(template, v) for v in search_variants(template)},
            "search_threshold": template.get("search_threshold", .75),
            "flips": list(template.get("flips", [])),
            "poi_png": _encode_png(ref.copy(px, py, pw, ph)),
            "poi_size": [pw, ph], "poi_offset": [px + pw // 2 - mx, py + ph // 2 - my],
            "noise_offset": [nx + nw // 2 - mx, ny + nh // 2 - my],
        })
    return {"reference_die": list(state["reference_die"]), "mca_size": mca,
            "noise_box_size": noise, "templates": targets}


def build_run_recipe(state, groups=None):
    """Bind measured locations to the POI patterns and current Care Area groups."""
    state.pop("tbi_run_recipe", None)
    search = state.get("tbi_poi_search_recipe")
    if not (search and state["poi_search_complete"] and state["images_grabbed"] and state["valid"]):
        return
    by_id = {t["target_id"]: t for t in state["templates"] if search_variants(t)}
    linked = {g["cag_id"]: g for g in groups or [] if g.get("npi_template") and g.get("cag_id")}
    run = dict(search, templates=[],
               simulated=not (state.get("die_image_paths") or state.get("die_image_path")),
               detection_algorithm={"name": "NanoPoint", "noise_multiplier": state.get("noise_multiplier", 3.0)})
    for target in search["templates"]:
        t = by_id.get(target["target_id"])
        if not t:
            continue
        target["name"] = t["name"]
        group = linked.get(target["cag_id"])
        target["template_ids"] = {v: template_id(t, v) for v in search_variants(t)}
        target["flips"] = [v for v in target["template_ids"] if v != "Original"]
        if groups is not None and t.get("group_created") and not group:
            continue
        if group:
            t["linked_care_area"] = group["name"]
        run["templates"].append(dict(
            target, linked_care_area=t.get("linked_care_area", ""), group_created=bool(group),
            class_code=t.get("class_code", 0), has_patch_images=t.get("has_patch_images", True),
            has_sem_image=t.get("has_sem_image", False),
            poi_sites=deepcopy([s for s in t.get("poi_sites", []) if s["variant"] in target["template_ids"]]),
        ))
        if "noise_multiplier" in t:
            run["templates"][-1]["noise_multiplier"] = t["noise_multiplier"]
    state["tbi_run_recipe"] = run


def search_template(template, die_image=None, target=None):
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
    patch = (QImage.fromData(base64.b64decode(target["poi_png"])) if target
             else ref.copy(px, py, pw, ph))
    settings = target or template
    reference = _rows(ref)
    width, height = die_image.width(), die_image.height()
    sites = []
    for variant in settings.get("template_ids", search_variants(template)):
        horizontal = variant in ("Horizontal", "Both")
        vertical = variant in ("Vertical", "Both")
        pattern = _rows(patch.mirrored(horizontal, vertical))
        for x, y, score in _matches(die, pattern, float(settings.get("search_threshold", .75))):
            def project(i, j):
                return (x + (px + pw - 1 - i if horizontal else i - px),
                        y + (py + ph - 1 - j if vertical else j - py))

            left, top = project(cx + (cw - 1 if horizontal else 0), cy + (ch - 1 if vertical else 0))
            if left < 0 or top < 0 or left + cw > width or top + ch > height:
                continue
            pixel = [left + cw // 2, top + ch // 2]
            sites.append({"pixel": pixel, "poi_pixel": [x + pw // 2, y + ph // 2], "variant": variant,
                          "template_id": settings.get("template_ids", {}).get(variant),
                          "area": [left / width, top / height, cw / width, ch / height],
                          "score": score, **_measure(die, reference, care, noise_box, pixel, variant)})
    return sites

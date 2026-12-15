"""Prepare a die-corner change without mutating the active inspection."""

from copy import deepcopy


def adjusted_tests(tests, indexes, mode, offset_um, pitch_um):
    """Die-relative XY fractions grow right and down, just like the shared stage."""
    result = deepcopy(tests)
    dx, dy = offset_um
    details = [f"Die corner offset (um)   X {dx:+.3f}   Y {dy:+.3f}"]
    if mode == "change":
        # A physical point is corner + fraction * pitch. Compensate only once.
        tx, ty = -dx / pitch_um[0], -dy / pitch_um[1]
        details.append("The grid moved. Test regions retain their physical positions.")
    else:
        tx = ty = 0.0
        details.append("The grid and test regions moved together. Die-relative positions are unchanged.")

    for index in indexes:
        test = result[index]
        if test.get("mode") == "No Test":
            continue
        components = set()
        warnings = set()

        def move(rect, name):
            if not isinstance(rect, (list, tuple)) or len(rect) < 4:
                warnings.add(f"Check incomplete {name} data.")
                return rect
            x, y, w, h = map(float, rect[:4])
            x, y = x + tx, y + ty
            components.add(name)
            if min(x, y) < 0 or max(x + w, y + h) > 1:
                warnings.add(f"{name} extends outside the die. Review before use.")
            return [x, y, *rect[2:]] if mode == "change" else rect

        for group in (test.get("care_areas") or {}).get("groups") or []:
            if group.get("areas"):
                group["areas"] = [move(area, "Care Area") for area in group["areas"]]
            aca = group.get("aca") or {}
            for key in ("search_area", "training_area"):
                if aca.get(key):
                    aca[key] = move(aca[key], "ACA")
        light = test.get("light_training") or {}
        if light.get("noise_box"):
            light["noise_box"] = move(light["noise_box"], "Light Box")
        if light.get("active_regions"):
            light["active_regions"] = [move(area, "Light Focus") for area in light["active_regions"]]
        for box in (test.get("fourier") or {}).get("boxes") or []:
            if "x" in box and "y" in box:
                box["x"], box["y"] = move(
                    [box["x"], box["y"], box.get("width", 0), box.get("height", 0)], "Fourier Box"
                )[:2]
        test["status"] = "Incomplete"
        name = test.get("name") or f"Test {index+1}"
        details.append(f"{name} — {', '.join(sorted(components)) or 'Die grid'}")
        details.extend(sorted(warnings))
    details.append("Verify scribe lines, sample plan and Edit Map before running.")
    return result, "\n".join(details)

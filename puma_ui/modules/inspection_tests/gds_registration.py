"""Two-site GDS2CA registration in die coordinates."""

from copy import deepcopy
from math import dist, isfinite, isclose


def registration_sites(registration, die_size):
    """Editor marks are die fractions. Older converter records may contain tool microns."""
    if registration.get("site") is not None:
        points = [registration["site"], registration.get("second_site")]
    else:
        points = registration.get("tool_sites") or registration.get("sites") or []
    sites = []
    for point in points[:2]:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            break
        try:
            x, y = map(float, point)
        except (TypeError, ValueError):
            break
        if not (isfinite(x) and isfinite(y)):
            break
        sites.append([x, y])
    if any(value > 1 for point in sites for value in point):
        sites = [[x / die_size[0], y / die_size[1]] for x, y in sites]
    if any(not 0 <= value <= 1 for point in sites for value in point):
        return []
    if len(sites) == 2 and sites[0] == sites[1]:
        sites.pop()
    return sites


def update_registration(registration, areas, sites, die_size):
    """Apply only the change from the last registration to the already placed areas."""
    previous = registration_sites(registration, die_size)
    origin = previous[0] if previous else areas[0][:2] if areas else sites[0]

    def distance_um(pair):
        return dist(*[[x * die_size[0], y * die_size[1]] for x, y in pair])

    if len(sites) != 2 or distance_um(sites) == 0:
        raise ValueError("Mark two distinct registration sites.")
    # The converter uses isotropic scale and a first-site translation.
    scale = distance_um(sites) / distance_um(previous) if len(previous) == 2 else 1.0
    if isclose(scale, 1.0, abs_tol=1e-12, rel_tol=0):
        scale = 1.0
    first, second = sites
    result = deepcopy(registration)
    result.update(site=list(first), second_site=list(second), registered=True)
    if "sites" in result:
        result["sites"] = deepcopy(sites)
    if "tool_sites" in result:
        physical = any(abs(v) > 1 for point in result["tool_sites"] for v in point)
        tool = [[x * die_size[0], y * die_size[1]] for x, y in sites] if physical else deepcopy(sites)
        result["tool_sites"] = tool
        design = result.get("design_sites")
        if design and len(design) == 2 and dist(*design):
            result["scale"] = dist(*tool) / dist(*design)
            result["offset"] = [t - d * result["scale"] for t, d in zip(tool[0], design[0])]

    if scale == 1.0 and list(origin) == first:
        return result, deepcopy(areas)
    moved = []
    for x, y, w, h, *flags in areas:
        nx = first[0] + (x - origin[0]) * scale
        ny = first[1] + (y - origin[1]) * scale
        if min(nx, ny) < -1e-12 or max(nx + w * scale, ny + h * scale) > 1 + 1e-12:
            raise ValueError("Registration moves a Care Area outside the die. Undo and mark the sites again.")
        moved.append([max(0., nx), max(0., ny), w * scale, h * scale, *flags])
    return result, moved

"""Read simulator Care Area components and compare physical dimensions in microns."""

import json
import math
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET

from ..machine_profile import CARE_AREA_DIE_TOLERANCE_UM
from .die_grid import excluded_group


def die_size_um(data):
    """Missing dimensions denote a legacy component. Partial dimensions are invalid."""
    if not data:
        return None
    if "die_size_um" in data:
        size = data["die_size_um"]
    elif "die_pitch_width" in data or "die_pitch_height" in data:
        size = (data.get("die_pitch_width"), data.get("die_pitch_height"))
    elif "die_width_um" in data or "die_height_um" in data:
        size = (data.get("die_width_um"), data.get("die_height_um"))
    else:
        return None
    try:
        if not isinstance(size, (tuple, list)) or len(size) != 2 or any(isinstance(v, bool) for v in size):
            raise ValueError
        width, height = map(float, size)
        if not all(math.isfinite(v) and v > 0 for v in (width, height)):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Invalid die size. Supply positive width and height in µm.") from None
    return width, height


def recipe_die_size_um(recipe, test=None):
    return (die_size_um(recipe.get("wafer_map")) or die_size_um(recipe)
            or die_size_um((test or {}).get("care_areas")))


def check_die_size(source, target, tolerance_um=CARE_AREA_DIE_TOLERANCE_UM):
    if source is None or target is None:
        return False
    if any(abs(a - b) > tolerance_um for a, b in zip(source, target)):
        raise ValueError(
            f"Die size mismatch. Recipe {target[0]:g} × {target[1]:g} µm, "
            f"component {source[0]:g} × {source[1]:g} µm. "
            f"Allowed difference per axis is {tolerance_um:g} µm."
        )
    return True


def _xml_component(path):
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as error:
        raise ValueError(f"Invalid Care Area XML. {error}") from error

    def tag(node):
        return node.tag.rsplit("}", 1)[-1].lower()

    def dimensions(node):
        for child in node:
            if tag(child) in ("diesize", "diesizeum", "die_size_um"):
                return {"die_size_um": [child.get("width") or child.get("x"),
                                        child.get("height") or child.get("y")]}
        if "dieWidth" in node.attrib or "dieHeight" in node.attrib:
            return {"die_size_um": [node.get("dieWidth"), node.get("dieHeight")]}
        return {key: val for key, val in node.attrib.items() if key.startswith("die_")}

    steps = {}

    def visit(node, step):
        if tag(node) in ("inspectionstep", "step"):
            step = node.get("name") or node.get("id") or step
            steps.setdefault(step, {"groups": []}).update(dimensions(node))
        if tag(node) in ("cag", "careareagroup"):
            step = node.get("step") or node.get("inspectionStep") or step
            entry = dict(node.attrib, name=node.get("name") or node.get("id"), areas=[])
            for rect in node.iter():
                if tag(rect) in ("rect", "area", "rectangle", "carearea") and "x" in rect.attrib:
                    try:
                        area = [float(rect.get(k)) for k in ("x", "y", "width", "height")]
                    except (ValueError, TypeError):
                        raise ValueError(f"Invalid rectangle in {entry['name']}.") from None
                    if rect.get("kind") == "DCA":
                        area.append("DCA")
                    entry["areas"].append(area)
            steps.setdefault(step, {"groups": []})["groups"].append(entry)
            return
        for child in node:
            visit(child, step)

    visit(root, root.get("inspectionStep") or "Current Step")
    return dict(dimensions(root), inspection_steps=steps)


def _component_steps(source):
    if isinstance(source, dict):
        data = source
    elif (path := Path(source)).suffix.lower() == ".xml":
        data = _xml_component(path)
    elif path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        raise ValueError("Open a JSON or XML Care Area component. Convert GDS data with GDS2CA first.")
    if not isinstance(data, dict):
        raise ValueError("Invalid Care Area component.")
    steps = data.get("inspection_steps") or data.get("steps")
    if not steps and data.get("tests"):
        steps = {f"Test {i}": test["care_areas"] for i, test in enumerate(data["tests"], 1)
                 if test.get("care_areas")}
    if not steps and data.get("components"):
        steps = {name: value.get("care_areas", value) for name, value in data["components"].items()
                 if isinstance(value, dict) and (name.endswith("-Care Area") or "care_areas" in value)}
    if not steps:
        steps = {data.get("inspection_step") or "Current Step": data.get("care_areas", data)}
    if not isinstance(steps, dict):
        raise ValueError("Invalid Care Area inspection steps.")
    result = {}
    for step, content in steps.items():
        if isinstance(content, list):
            content = {"groups": content}
        if not isinstance(content, dict):
            raise ValueError(f"Invalid Care Area step {step}.")
        entries = {}
        for item in content.get("groups") or content.get("cags") or []:
            if isinstance(item, str):
                item = {"name": item}
            name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
            if not name or name in entries:
                raise ValueError(f"Each group in {step} must have a unique name.")
            entries[name] = item
        if entries:
            result[step] = (content, entries)
    if not result:
        raise ValueError("No Care Area groups found in this component.")
    return data, result


def component_metadata(path):
    _, steps = _component_steps(path)
    return {step: list(entries) for step, (_, entries) in steps.items()}


def read_component(source, step, names, target_size, *, coordinate_space=None):
    data, steps = _component_steps(source)
    if step not in steps or names == []:
        raise ValueError("Select an inspection step and at least one Care Area group.")
    content, entries = steps[step]
    if coordinate_space and content.get("coordinate_space", coordinate_space) != coordinate_space:
        raise ValueError("Care Area wafer type mismatch. Select a component for the current wafer type.")
    size = (die_size_um(content) or die_size_um(data) or die_size_um(data.get("wafer_map"))
            or die_size_um(data.get("config")))
    checked = check_die_size(size, target_size)
    result = {}
    selected = entries if names is None else names
    for name in selected:
        if name not in entries:
            raise ValueError(f"Group {name} is missing from the selected step. Reopen the component.")
        entry = entries[name]
        areas = entry.get("areas", [])
        if not isinstance(areas, list):
            raise ValueError(f"Invalid rectangles in {name}.")
        for area in areas:
            if (not isinstance(area, list) or len(area) < 4 or
                    any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in area[:4])
                    or min(area[2:4]) <= 0):
                raise ValueError(f"Invalid rectangle in {name}.")
        values = {key: entry[key] for key in ("cag_code", "gds_layer", "data_type", "region_id",
                                              "priority", "threshold") if key in entry}
        values["areas"] = areas
        if "cag_code" in values:
            values["cag_code"] = int(values["cag_code"])
        if excluded_group(entry):
            values.update(kind="DCA", threshold="Do Not Inspect")
        if data.get("format") == "Puma GDS2CA Component":
            values["gds2ca_component_id"] = data.get("id")
            if entry.get("registered") and data.get("registration", {}).get("tool_sites"):
                values.update(registered=True, verified=bool(entry.get("verified")),
                              status="OK" if entry.get("verified") else "Needs verification",
                              registration=deepcopy(data["registration"]))
        result[name] = values
    return result, checked

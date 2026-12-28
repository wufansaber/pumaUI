"""Test-local rules for NanoPoint care areas, shared by setup and inspection."""

from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from .die_grid import excluded_group


NP_DESIGN = "NP Design Care Area"
NP_IMAGE = "NP Image Care Area"
DESIGN_MODES = ("Random", "Mixed")
NPCA_SUFFIXES = (".rlf", ".mcarlf", ".rdf")


def _entire_die(group):
    if group.get("kind", "CA") != "CA":
        return False
    if not (group.get("entire_die") or group.get("name") == "Entire Die"):
        return False
    return any(isinstance(rect, (tuple, list)) and tuple(rect[:4]) == (0, 0, 1, 1)
               for rect in group.get("areas") or [])


def nanopoint_care_issue(mode, groups, *, adding=None):
    """Check the resulting groups before an import, or an existing recipe at rest."""
    kinds = {group.get("kind") for group in groups}
    kinds.add(adding)
    if NP_DESIGN in kinds and (NP_IMAGE in kinds or any(g.get("npi_template") for g in groups)):
        return "NanoPoint Design and NanoPoint Image Care Areas cannot coexist in one test."
    if NP_DESIGN not in kinds and adding != NP_IMAGE:
        return ""
    if NP_DESIGN in kinds and mode not in DESIGN_MODES:
        return "NP Design Care Area requires a defined Random or Mixed Mode test."
    if adding == NP_IMAGE and (not mode or mode == "No Test"):
        return "Define the current test before importing NP Image Care Areas."
    if not any(_entire_die(g) for g in groups):
        return "Define the Entire Die Care Area Group before importing NanoPoint Care Areas."
    if NP_DESIGN in kinds and not any(
        g.get("enabled", True) and not excluded_group(g) and g.get("pda_care_area") and g.get("areas")
        for g in groups
    ):
        return ("NP Design Care Area requires Pixel Design Align (PDA). "
                "On the Advanced tab, set PDA Care Area to Include for an enabled inspection group.")
    return ""


def _xml_design_files(root):
    """Translate the simulator's XML layout records to the JSON representation."""
    for node in root.iter():
        if node.tag.split("}")[-1] != "DesignFile":
            continue
        mapping = {}
        for layer in node:
            if layer.tag.split("}")[-1] != "Layer":
                continue
            key = layer.get("id")
            if key in mapping:
                raise ValueError("Duplicate layer in the same design file.")
            entry = {"name": layer.get("cag"), "areas": []}
            if layer.get("code") is not None:
                entry["cag_code"] = int(layer.get("code"))
            for area in layer:
                if area.tag.split("}")[-1] == "Area":
                    entry["areas"].append([float(area.get(k, "")) for k in ("x", "y", "width", "height")])
            mapping[key] = entry
        yield {"layout": node.get("layout"), "inspection_step": node.get("step"), "layer_mapping": mapping}


def read_rlf(path):
    """Read simulator JSON/XML RLF exports, indexed by inspection step and CAG."""
    return read_npca(path)["steps"]


def read_npca(path):
    """Capture a self-contained file record so recipes work without the original export."""
    path = Path(path).resolve()
    try:
        text = path.read_text(encoding="utf-8-sig").lstrip()
        if text.startswith("<"):
            root = ET.fromstring(text)
            data = root.attrib
            files = list(_xml_design_files(root))
        else:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("Expected an RLF object.")
            files = data.get("design_files", [data])
    except (UnicodeError, json.JSONDecodeError, ET.ParseError) as error:
        raise ValueError("Unsupported RLF. Select a simulator JSON or XML layout export.") from error
    if not isinstance(files, list) or not files:
        raise ValueError("The RLF contains no design files.")
    result = {}
    for design in files:
        if not isinstance(design, dict):
            raise ValueError("Invalid design file record.")
        layout = design.get("layout")
        step = design.get("inspection_step") or "Current Step"
        mapping = design.get("layer_mapping") or design.get("cag_mapping")
        if (not isinstance(layout, str) or not layout.strip()
                or not isinstance(step, str) or not step.strip()
                or not isinstance(mapping, dict) or not mapping):
            raise ValueError("Each RLF design file needs a layout and layer-to-CAG mapping.")
        groups = result.setdefault(step.strip(), {})
        for layer, entry in mapping.items():
            if isinstance(entry, str):
                entry = {"name": entry}
            name = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not name.strip() or not layer or not layer.strip():
                raise ValueError("Each mapped layer needs an ID and a CAG name.")
            name = name.strip()
            group = groups.setdefault(name, {"areas": [], "design_mappings": []})
            group["design_mappings"].append({"layout": layout.strip(), "layer": layer.strip()})
            if "cag_code" in entry:
                code = entry["cag_code"]
                if type(code) is not int or code < 0 or group.get("cag_code", code) != code:
                    raise ValueError(f"Invalid or conflicting CAG code for {name}.")
                group["cag_code"] = code
            areas = entry.get("areas", [])
            if not isinstance(areas, list):
                raise ValueError(f"Expected a rectangle list in {name}.")
            for rect in areas:
                if (not isinstance(rect, list) or len(rect) != 4
                        or not all(type(v) in (int, float) and 0 <= v <= 1 for v in rect)
                        or not rect[2] or not rect[3] or rect[0] + rect[2] > 1 or rect[1] + rect[3] > 1):
                    raise ValueError(f"Invalid normalized rectangle in {name}.")
                group["areas"].append(rect)
    return {
        "path": str(path), "device": str(data.get("device") or "").strip(),
        "version": str(data.get("version") or ""), "name": str(data.get("name") or path.stem),
        "modified": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
        "steps": result, "step": next(iter(result)), "registration_source": "Manual",
        "registration": None,
    }


def legacy_npca_files(tests):
    """Recover the imported subset from pre-catalog recipes without accessing external paths."""
    records = {}
    for test in tests:
        for group in (test.get("care_areas") or {}).get("groups", []):
            path = group.get("source")
            if group.get("kind") != NP_DESIGN or not path or Path(path).suffix.lower() not in NPCA_SUFFIXES:
                continue
            step = group.get("inspection_step") or "Current Step"
            if path not in records:
                records[path] = {
                    "path": path, "device": "", "version": "", "modified": "",
                    "name": Path(path).stem, "steps": {}, "step": step,
                    "registration_source": "Manual", "registration": deepcopy(group.get("registration")),
                }
            record = records[path]
            entries = record["steps"].setdefault(step, {})
            entries.setdefault(group["name"], {key: deepcopy(group[key]) for key in
                               ("areas", "design_mappings", "cag_code") if key in group})
            entries[group["name"]].setdefault("areas", [])
            # Conflicting per-group registrations in old recipes stay independent.
            if group.get("registration") == record["registration"]:
                group["npca_path"] = path
                group["registration_source"] = "Manual"
    return list(records.values())


def sync_npca_groups(groups, files):
    """Update linked CAGs after registration changes. Keep imported geometry on detach."""
    records = {item["path"]: item for item in files}
    changed = False
    for group in groups:
        if not group.get("npca_path"):
            continue
        record = records.get(group["npca_path"])
        if record is None:
            group.pop("npca_path")
            changed = True
            continue
        registration = record["registration"]
        source = record["registration_source"]
        if group.get("registration") == registration and group.get("registration_source") == source:
            continue
        group.update(registration=deepcopy(registration), registration_source=source,
                     registered=bool(registration), verified=False,
                     status="Needs verification" if registration else "Needs registration and verification")
        changed = True
    return changed

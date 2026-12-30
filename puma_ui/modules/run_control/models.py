from __future__ import annotations

from collections import Counter
import hashlib
import math
import random
import re
import sys
from xml.etree import ElementTree
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from ...machine_profile import COPY_FILL_MIN_GAP_UM, UI_VERSION, collection_optics, die_size_error, scan_error, scan_reference
from ..die_grid import (
    InspectionGrid, care_rectangles, excluded_group, inside_care_area, inspection_geometry,
    inspection_group_masks, inspection_layout, region_type, wafer_layers_coverage,
)
from ..reticle import reticle_indices
from ..swath_coverage import SwathSchedule
from ..wafer_scale_profile import WSP_DEFAULTS, intensity_sampler, wsp_detected
from ..klarf_output import ORIENTATIONS, orientation_degrees
from ..nanopoint_tuning import update_reported_counts
from ..nanopoint_design import nanopoint_care_issue

RESULTS300_ROOT = r"e:\Data\KTINSPTR\Usr\Results300"
RESULTS300_BACKUP_ROOT = r"e:\Data\KTINSPTR\Usr\Results300Backup"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _test_names(recipe: dict) -> list[str]:
    return [
        test.get("name", f"Test {index + 1}")
        for index, test in enumerate(recipe.get("tests", []))
        if test.get("mode") != "No Test"
    ]


def _selected_test_states(recipe: dict, selected_names: list[str]) -> list[dict]:
    selected = set(selected_names)
    return [
        test
        for index, test in enumerate(recipe.get("tests", []))
        if test.get("name", f"Test {index + 1}") in selected
        and test.get("mode") != "No Test"
    ]


def _active_angle(recipe):
    wafer = recipe.get("wafer_properties") or {}
    return orientation_degrees(recipe.get("active_setup_orientation", wafer.get("orientation")))


def recipe_for_test(recipe, test):
    """Read the live map for the active orientation and the saved map for other scans."""
    wafer = recipe.get("wafer_properties") or {}
    active = _active_angle(recipe)
    target = orientation_degrees(test.get("orientation"), active)
    if wafer.get("type") == "Blank" or target == active or not recipe.get("orientation_setups"):
        return recipe
    profile = recipe["orientation_setups"].get(str(target)) or {}
    return {
        **recipe, "active_setup_orientation": str(target),
        "wafer_map": profile.get("wafer_map") or {}, "alignment": profile.get("alignment") or {},
    }


def orientation_setup_errors(recipe, tests):
    if (recipe.get("wafer_properties") or {}).get("type") == "Blank":
        return []
    active = _active_angle(recipe)
    required = {orientation_degrees(t.get("orientation"), active) for t in tests if t.get("mode") != "No Test"}
    errors = []
    for angle in sorted(required):
        profile = recipe if angle == active else (recipe.get("orientation_setups") or {}).get(str(angle)) or {}
        alignment = profile.get("alignment") or {}
        layout = profile.get("wafer_map") or {}
        missing = []
        if not alignment.get("sites_defined"):
            missing.append("Alignment")
        if alignment.get("derivative_origin_reselection_required") and not alignment.get("derivative_origin_reselected"):
            missing.append("Die Origin")
        if not layout.get("die_pattern_defined"):
            missing.append("Die Values")
        if len(required) > 1 and not layout.get("scribe_lines_defined"):
            missing.append("Scribe Lines")
        if layout.get("die_corner_adjustment_required"):
            missing.append("Adjust Die Corner")
        if missing:
            errors.append(f"{ORIENTATIONS[angle // 90]} - complete {', '.join(missing)}.")
    return errors


def _recipe_collects_sensitivity(recipe: dict, selected_names: list[str]) -> bool:
    for test in _selected_test_states(recipe, selected_names):
        runtime = ((test.get("sensitivity") or {}).get("runtime_alignment") or {})
        try:
            if int(runtime.get("collect_vo_sensitive_data") or 0) == 1:
                return True
        except (TypeError, ValueError):
            continue
    return False


def default_run_setup(recipe: dict) -> dict:
    tests = _test_names(recipe)
    lot_plan = recipe.get("lot_plan", {})
    repeat_enabled = bool(lot_plan.get("repeat_enabled", lot_plan.get("repeat_test", False)))
    stored_counts = [
        int(value)
        for value in (lot_plan.get("repeat_counts") or {}).values()
        if str(value).isdigit()
    ]
    repeat_count = max(stored_counts or [int(lot_plan.get("repeat_count", 1))])
    return {
        "lot_id": "",
        "wafer_id": "",
        "selected_tests": tests,
        "repeat_test": repeat_enabled,
        "repeat_count": repeat_count if repeat_enabled else 1,
        "unload_wafer_in_repeat_mode": bool(
            lot_plan.get("unload_wafer_in_repeat_mode", False)
        ),
        "lot_plan_protected": bool(lot_plan.get("protect", False)),
        "auto_transfer": bool(lot_plan.get("cache_lot_result", False)),
        "transfer_host": lot_plan.get("transfer_host", ""),
        "transfer_share": lot_plan.get("transfer_share", "ImpactDataTemp"),
        "transfer_tool_type": lot_plan.get("tool_type", "9xxx"),
        "transfer_patches": False,
        "transfer_hi_res": False,
        "instant_review": True,
        "collect_sensitivity_data": False,
        "osts_data": False,
        "backup_lot_result": bool(lot_plan.get("backup_lot_result", False)),
        "overwrite_result_ids": [],
    }


def default_config_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("config.xml")
    return Path(__file__).resolve().parents[3] / "config.xml"


@lru_cache(maxsize=1)
def _config_defaults(path: Path) -> dict[str, str]:
    """Read the shipped defaults once per launch, including DATA_TRANSFER."""
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return {}
    return {node.tag: (node.text or "").strip() for node in root.iter() if not len(node)}


def config_tag(preferences, name: str, default: str = "0", config_path=None) -> str:
    """Per-tag precedence: local XML, saved settings, distribution XML, code."""
    # Local overrides also accept legacy fragments with unbound dt:dt attributes.
    path = Path(config_path) if config_path else None
    if path is not None:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        match = re.search(
            rf"<{re.escape(name)}\b[^>]*>(.*?)</{re.escape(name)}>",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            return match.group(1).strip()
    if isinstance(preferences, dict):
        raw = preferences.get("config_xml")
        if isinstance(raw, dict) and name in raw:
            return str(raw[name]).strip()
        if name in preferences:
            return str(preferences[name]).strip()
    return _config_defaults(default_config_path()).get(name, str(default))


def cag_mapping_enabled(preferences=None, config_path=None):
    return config_tag(preferences, "ENABLE_CAGID_TO_TESTID_MAPPING", "0", config_path) == "1"


def _machine_setting(store, key, default):
    if store is None:
        return config_tag(None, key, str(default))
    path = store.path.with_name("Config.xml")
    if not path.is_file():
        path = path.with_name("config.xml")
    return config_tag(store.get_preferences(), key, str(default), path)


def minimum_fill_gap_um(store=None):
    try:
        gap = float(_machine_setting(store, "COPY_FILL_MIN_GAP_UM", COPY_FILL_MIN_GAP_UM))
    except ValueError:
        return COPY_FILL_MIN_GAP_UM
    return gap if math.isfinite(gap) and gap > 0 else COPY_FILL_MIN_GAP_UM


def _positive_config_limit(store, key, default):
    value = _machine_setting(store, key, default)
    try:
        limit = int(value)
    except ValueError:
        return default
    return limit if 0 < limit <= 2**31 - 1 else default


def maximum_tests_in_recipe(store=None) -> int:
    return _positive_config_limit(store, "MAXIMUM_TESTS_IN_RECIPE", 50)


def maximum_nef_classifiers(store=None) -> int:
    return _positive_config_limit(store, "MAXIMUM_NEF_CLASSIFIERS", 5)


def extended_names_enabled(preferences=None, config_path=None) -> bool:
    """ENABLE_EXTENDED_NAMES in config.xml.

    1 limits a recipe name to 32 characters and a lot result name to 16.
    0, or a missing tag, allows 80 and 64.
    """
    return config_tag(preferences, "ENABLE_EXTENDED_NAMES", "0", config_path) == "1"


def recipe_name_limit(preferences=None, config_path=None) -> int:
    return 32 if extended_names_enabled(preferences, config_path) else 80


def lot_result_name_limit(preferences=None, config_path=None) -> int:
    return 16 if extended_names_enabled(preferences, config_path) else 64


def backup_more_lot_results_enabled(preferences=None, config_path=None) -> bool:
    """Return whether lot-result backup is on.

    BACKUP_MORE_LOT_RESULTS in config.xml is the runtime switch. 0 and a
    missing tag leave the feature off. 1 turns it on. That value overrides
    the Backup Lot Result checkbox stored on the recipe.
    """
    return config_tag(preferences, "BACKUP_MORE_LOT_RESULTS", "0", config_path) == "1"


def inspection_abort_settings(preferences=None, config_path=None) -> dict:
    """Wafer and die-swath defect abort settings from config.xml.

    WAFER_MAX_DEFECT_COUNT defaults to 250000. DIE_SWATH_DEFECT_COUNT_LIMIT
    is off unless the tag is set. 0 disables it. 1 enables it. A larger
    integer enables it and is the maximum defects kept in one die swath.
    """
    wafer_text = config_tag(preferences, "WAFER_MAX_DEFECT_COUNT", "250000", config_path)
    try:
        wafer_max = max(1, int(float(wafer_text)))
    except (TypeError, ValueError):
        wafer_max = 250000
    swath_text = config_tag(preferences, "DIE_SWATH_DEFECT_COUNT_LIMIT", "0", config_path)
    enabled = swath_text.lower() not in ("", "0", "false")
    swath_limit = None
    if enabled and swath_text.isdigit() and int(swath_text) > 1:
        swath_limit = int(swath_text)
    elif enabled:
        extra = config_tag(preferences, "DIE_SWATH_MAX_DEFECT_COUNT", "", config_path)
        if extra.isdigit() and int(extra) > 0:
            swath_limit = int(extra)
    time_text = config_tag(preferences, "DIE_SWATH_TIME_LIMIT", "", config_path)
    time_limit = None
    if enabled and time_text not in ("", "0"):
        try:
            time_limit = float(time_text)
        except (TypeError, ValueError):
            time_limit = None
    return {
        "wafer_max_defect_count": wafer_max,
        "die_swath_limit_enabled": enabled,
        "die_swath_defect_count_limit": swath_limit,
        "die_swath_time_limit": time_limit,
    }


def manual_alignment_enabled(preferences=None, config_path=None) -> bool:
    """DO_MANUAL_ALIGNMENT in config.xml.

    Missing or 0 leaves the run prompt off. 1 asks the operator to perform
    manual alignment or registration when automatic alignment fails.
    """
    return config_tag(preferences, "DO_MANUAL_ALIGNMENT", "0", config_path) == "1"


def temporary_alignment_enabled(preferences=None, config_path=None) -> bool:
    """STORE_MANUAL_ALIGNMENT_INFO_FOR_MULTI_WAFERS_LOT in config.xml.

    1 offers Temporary Manual Alignment after a registration failure and
    keeps those results for later wafers of the same inspection. 0, or a
    missing tag, does not. The inspection recipe file is not overwritten.
    """
    return (
        config_tag(
            preferences,
            "STORE_MANUAL_ALIGNMENT_INFO_FOR_MULTI_WAFERS_LOT",
            "0",
            config_path,
        )
        == "1"
    )


_temporary_alignment_runtime = None
_TEMPORARY_ALIGNMENT_RESULT_KEYS = (
    "temporary_alignment",
    "temporary_die_origin",
    "temporary_sites",
    "alignment_image_saved",
)


def recipe_alignment_without_temporary(alignment):
    """Recipe alignment stays the stored template. Temporary parameters are separate."""
    result = dict(alignment or {})
    for key in _TEMPORARY_ALIGNMENT_RESULT_KEYS:
        result.pop(key, None)
    return result


def remember_temporary_alignment(payload, lot_id=""):
    """Keep one manual registration for the remaining wafers in a lot."""
    global _temporary_alignment_runtime
    if not payload:
        _temporary_alignment_runtime = None
        return
    stored = deepcopy(payload)
    stored["lot_id"] = str(lot_id or stored.get("lot_id") or "")
    _temporary_alignment_runtime = stored


def current_temporary_alignment(lot_id="", inspection=""):
    """Return the stored parameters for this lot and inspection.

    A store captured before a lot id exists binds to the first lot that uses it.
    A later lot does not reuse it. A different inspection in the job queue
    does not reuse it either.
    """
    stored = _temporary_alignment_runtime
    if not stored:
        return None
    stored_lot = str(stored.get("lot_id") or "")
    requested = str(lot_id or "")
    if stored_lot and requested and stored_lot != requested:
        return None
    stored_inspection = str(stored.get("inspection") or "")
    requested_inspection = str(inspection or "")
    if stored_inspection and requested_inspection and stored_inspection != requested_inspection:
        return None
    if stored_lot == "" and requested:
        stored["lot_id"] = requested
    if stored_inspection == "" and requested_inspection:
        stored["inspection"] = requested_inspection
    return deepcopy(stored)


def clear_temporary_alignment():
    global _temporary_alignment_runtime
    _temporary_alignment_runtime = None


def wafer_id_same_for_repeats(preferences=None, config_path=None) -> bool:
    """IS_WAFER_ID_SAME_FOR_REPEATS in the DATA_TRANSFER section.

    Missing or 0 appends the repeat number to the Wafer ID. 1 keeps the
    same Wafer ID for every repeat.
    """
    if config_tag(preferences, "IS_WAFER_ID_SAME_FOR_REPEATS", "0", config_path) == "1":
        return True
    if isinstance(preferences, dict):
        section = preferences.get("data_transfer")
        if isinstance(section, dict) and str(section.get("IS_WAFER_ID_SAME_FOR_REPEATS", "0")).strip() == "1":
            return True
        config = preferences.get("config_xml")
        if isinstance(config, dict):
            nested = config.get("DATA_TRANSFER")
            if isinstance(nested, dict) and str(nested.get("IS_WAFER_ID_SAME_FOR_REPEATS", "0")).strip() == "1":
                return True
    return False


def default_slot_wafer_id(slot) -> str:
    """Wafer ID used when the operator leaves Wafer ID blank."""
    if slot in (None, ""):
        return ""
    try:
        number = int(slot)
    except (TypeError, ValueError):
        text = str(slot).strip()
        return f"Slot-{text}" if text else ""
    if number <= 0:
        return ""
    return f"Slot-{number}"


def format_elapsed(seconds) -> str:
    total = max(0, int(round(float(seconds or 0))))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _display_number(value, digits: int) -> str:
    text = f"{float(value):.{digits}f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


_SUMMARY_GRID = 31
_SUMMARY_DIE_SCALE = 0.90


def _summary_die_cells(plan, *, reportable=False) -> dict:
    """Inspected die centers, using the same grid as the run wafer map."""
    from ..inspection_tests.sample_plan import edge_boundary_fraction, normalized_sample_plan

    state = normalized_sample_plan(plan if isinstance(plan, dict) else None)
    overrides = state.get("overrides") or {}
    center = (_SUMMARY_GRID - 1) / 2
    boundary = edge_boundary_fraction(state) if state.get("edge_exclusion_enabled") else None
    half_cell = (2 ** 0.5) * 0.5 / center
    cells = {}
    for row in range(_SUMMARY_GRID):
        for column in range(_SUMMARY_GRID):
            if math.hypot(column - center, row - center) > center - 0.35:
                continue
            key = f"{int(column - _SUMMARY_GRID // 2)},{int(row - _SUMMARY_GRID // 2)}"
            mode = overrides.get(key, "Primary Threshold")
            if mode == "Do Not Inspect" or (reportable and mode == "Do Not Report"):
                continue
            if boundary is not None and math.hypot(column - center, row - center) / center + half_cell >= boundary:
                continue
            x_value = 2 * _SUMMARY_DIE_SCALE * ((column + 0.5) / _SUMMARY_GRID - 0.5)
            y_value = 2 * _SUMMARY_DIE_SCALE * (0.5 - (row + 0.5) / _SUMMARY_GRID)
            cells[(column, row)] = (x_value, y_value)
    return cells


def _summary_cells_for_tests(recipe: dict, test_names: list[str], *, reportable=False) -> dict:
    tests = [
        test for test in (recipe or {}).get("tests") or []
        if isinstance(test, dict)
    ]
    by_name = {str(test.get("name") or f"Test {index + 1}"): test for index, test in enumerate(tests)}
    chosen = [by_name[name] for name in test_names if name in by_name]
    if not chosen:
        chosen = tests or [{}]
    cells = {}
    for test in chosen:
        cells.update(_summary_die_cells(test.get("sample_plan"), reportable=reportable))
    return cells


def _defect_die_cell(x_value: float, y_value: float, cells: dict):
    if not cells:
        return None
    span = 2 * _SUMMARY_DIE_SCALE / _SUMMARY_GRID
    column = int(round((x_value / (2 * _SUMMARY_DIE_SCALE) + 0.5) * _SUMMARY_GRID - 0.5))
    row = int(round((0.5 - y_value / (2 * _SUMMARY_DIE_SCALE)) * _SUMMARY_GRID - 0.5))
    column = max(0, min(_SUMMARY_GRID - 1, column))
    row = max(0, min(_SUMMARY_GRID - 1, row))
    if (column, row) in cells:
        return column, row
    best = None
    best_distance = None
    for radius in range(1, _SUMMARY_GRID):
        ring_best = None
        ring_distance = None
        for column_offset in range(-radius, radius + 1):
            for row_offset in range(-radius, radius + 1):
                if max(abs(column_offset), abs(row_offset)) != radius:
                    continue
                point = cells.get((column + column_offset, row + row_offset))
                if point is None:
                    continue
                distance = (point[0] - x_value) ** 2 + (point[1] - y_value) ** 2
                if ring_distance is None or distance < ring_distance:
                    ring_distance = distance
                    ring_best = (column + column_offset, row + row_offset)
        if ring_best is not None and (best_distance is None or ring_distance < best_distance):
            best = ring_best
            best_distance = ring_distance
        if best is not None and best_distance <= ((radius + 1) * span) ** 2:
            return best
    return best


def _die_area_cm2(recipe: dict) -> float:
    wafer = (recipe or {}).get("wafer_map") or {}
    width = 0.0
    height = 0.0
    for key in ("die_pitch_width", "pitch_width", "die_width_um"):
        try:
            width = float(wafer.get(key) or 0)
        except (TypeError, ValueError):
            width = 0.0
        if width > 0:
            break
    for key in ("die_pitch_height", "pitch_height", "die_height_um"):
        try:
            height = float(wafer.get(key) or 0)
        except (TypeError, ValueError):
            height = 0.0
        if height > 0:
            break
    if width <= 0:
        width = 6977.094
    if height <= 0:
        height = 10069.813
    return (width / 10000.0) * (height / 10000.0)


def lot_wafer_statistics(defects, tests, recipe=None, *, minimum_y=None) -> dict:
    """Lot Summary figures for one wafer, taken from its simulated defects."""
    names = [str(name) for name in (tests or []) if str(name).strip()]
    layout = inspection_layout(recipe or {})
    selected = _selected_test_states(recipe or {}, names or _test_names(recipe or {}))
    grids = {
        test.get("name", "Test 1"): InspectionGrid(
            test.get("sample_plan") or {}, inspection_layout(recipe_for_test(recipe or {}, test))
        )
        for test in selected
    }
    if ((recipe or {}).get("wafer_properties") or {}).get("type") == "Blank" and all(
        "selected_count" not in (test.get("sample_plan") or {}) for test in selected
    ):
        # The disk has no recipe die grid. Count overlapping test areas only once.
        grids, cells = {}, {}
        layers = [
            care_rectangles(test, apply_border=True) if (test.get("care_areas") or {}).get("groups")
            else ([[0.0, 0.0, 1.0, 1.0]], [])
            for test in selected
        ]
        area = wafer_layers_coverage(layers) * layout["diameter_um"]**2 / 1e8
    elif any(g.partial or g.inner or g.defined for g in grids.values()):
        # A cell shared by several tests contributes only its largest inspected portion.
        cells = {}
        for grid in grids.values():
            for cell in grid.cells(inspected=True):
                area_um2 = 0 if grid.mode(*cell) == "Do Not Report" else grid.area_um2(*cell)
                cells[cell] = max(cells.get(cell, 0), area_um2)
        area = sum(cells.values()) / 1e8
    else:
        grids = {}
        cells = _summary_cells_for_tests(recipe or {}, names)
        reportable = _summary_cells_for_tests(recipe or {}, names, reportable=True)
        area = len(reportable) * _die_area_cm2(recipe or {})
    counted = []
    for defect in defects or []:
        if not isinstance(defect, dict):
            continue
        if minimum_y is not None:
            try:
                y_value = float(defect.get("y", 0) or 0)
            except (TypeError, ValueError):
                continue
            if y_value < minimum_y:
                continue
        counted.append(defect)
    if not names:
        for defect in counted:
            test_name = str(defect.get("test") or "").strip()
            if test_name and test_name not in names:
                names.append(test_name)
    per_test = {name: 0 for name in names}
    hit_dies = set()
    for defect in counted:
        try:
            x_value = float(defect.get("x", 0) or 0)
            y_value = float(defect.get("y", 0) or 0)
        except (TypeError, ValueError):
            x_value = 0.0
            y_value = 0.0
        if grids:
            grid = grids.get(defect.get("test")) or next(iter(grids.values()))
            point = grid.locate(x_value, y_value)
            cell = point[:2] if point and point[:2] in cells else None
        else:
            cell = _defect_die_cell(x_value, y_value, cells)
        if cell is not None:
            hit_dies.add(cell)
        test_name = str(defect.get("test") or "")
        if test_name in per_test:
            per_test[test_name] += 1
    defect_count = len(counted)
    density = defect_count / area if area else 0.0
    inspected = len(cells)
    percent = (100.0 * len(hit_dies) / inspected) if inspected else 0.0
    return {
        "defect_count": defect_count,
        "density": _display_number(density, 5),
        "area": _display_number(area, 4),
        "defective_die": len(hit_dies),
        "defective_die_percent": _display_number(percent, 2),
        "tests": len(names),
        "test_names": names,
        "test_defects": [per_test.get(name, 0) for name in names],
        "inspected_die_count": inspected,
    }


def repeated_wafer_id(setup: dict, repeat_index: int, preferences=None, config_path=None) -> str:
    """Wafer ID used for one repeat of a Run One Wafer inspection."""
    base = str((setup or {}).get("wafer_id", "")).strip() or default_slot_wafer_id((setup or {}).get("slot"))
    index = max(1, int(repeat_index or 1))
    repeating = bool((setup or {}).get("repeat_test")) and int((setup or {}).get("repeat_count") or 1) > 1
    if not repeating:
        return base or f"W{index:02d}"
    if wafer_id_same_for_repeats(preferences, config_path):
        return base or "W01"
    if not base:
        return f"W{index:02d}"
    return f"{base}_{index}"


def result_backup_path(result: dict) -> str:
    parts = [RESULTS300_BACKUP_ROOT]
    device = str((result or {}).get("device") or "").strip()
    step = str((result or {}).get("step") or "").strip()
    if device:
        parts.append(device)
    if step:
        parts.append(step)
    return "\\".join(parts)


def enabled_dsa_parameters(recipe: dict) -> dict | None:
    """Parameters for an enabled Defect Source Analysis step, if the recipe has one."""
    operations = (recipe or {}).get("wafer_post_processing", {}).get("operations") or []
    for item in operations:
        if item.get("enabled") and item.get("name") == "Defect Source Analysis":
            return dict(item.get("parameters") or {})
    return None


def run_reference_results(store, recipe: dict, context: dict | None = None) -> list[dict]:
    """Previous lot results needed by this run.

    Recipes without Defect Source Analysis do not read the result history.
    """
    parameters = enabled_dsa_parameters(recipe)
    if parameters is None or store is None:
        return []
    records = store.load_result_records()
    selected = _selected_previous_results(records, parameters, context or {})
    return deepcopy(selected)


def matching_result_ids(results: list[dict], lot_id: str) -> list[str]:
    target = str(lot_id).strip().lower()
    if not target:
        return []
    return [
        item.get("id", "")
        for item in results
        if str(item.get("lot_id", "")).strip().lower() == target and item.get("id")
    ]


def effective_wafer_defect_limit(recipe: dict, system_default=250000) -> int:
    operations = recipe.get("wafer_post_processing", {}).get("operations", [])
    limits = next((item for item in operations if item.get("name") == "Defect Limits" and item.get("enabled")), None)
    if not limits:
        return int(system_default)
    parameters = limits.get("parameters", {})
    if parameters.get("override_wafer_limit"):
        return max(1, min(100000, int(parameters.get("wafer_maximum_defects", system_default))))
    return int(system_default)


def transfer_prerequisite_errors(
    setup: dict,
    recipe: dict,
    selected_tests: list[str] | None = None,
) -> list[str]:
    """Validate recipe features required by optional image transfers."""
    errors = []
    selected = selected_tests or list(setup.get("selected_tests") or _test_names(recipe))
    tests = _selected_test_states(recipe, selected)
    operations = recipe.get("wafer_post_processing", {}).get("operations", [])
    sampling = next(
        (
            item
            for item in operations
            if item.get("name") == "Sampling" and item.get("enabled")
        ),
        None,
    )
    sampling_parameters = (sampling or {}).get("parameters", {})

    if setup.get("transfer_patches"):
        missing = [
            test.get("name", "Test")
            for test in tests
            if not test.get("save_image_patches")
        ]
        if missing:
            errors.append(
                "Transfer Patches requires Save Image Patches for: "
                + ", ".join(missing)
            )
        if sampling_parameters.get("patch_sampling", "None") == "None":
            errors.append(
                "Transfer Patches requires Wafer Post Processing > Sampling > Patch Sampling"
            )

    if setup.get("transfer_hi_res") and sampling_parameters.get("hi_res_sampling", "None") == "None":
        errors.append(
            "Transfer Hi-Res Images requires Wafer Post Processing > Sampling > Hi-Res Image Sampling"
        )
    return errors


def _swath_key(defect: dict):
    if defect.get("swath") not in (None, ""):
        return defect.get("swath")
    return defect.get("die_y", 0)


def _limit_die_swaths(defects: list[dict], swath_limit, swath_time_limit):
    if swath_limit is None and swath_time_limit is None:
        return list(defects), []
    grouped = {}
    order = []
    for defect in defects:
        key = _swath_key(defect)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(defect)
    kept = []
    logs = []
    for key in order:
        accepted = []
        dropped_for_count = False
        dropped_for_time = False
        for defect in grouped[key]:
            if swath_time_limit is not None and float(defect.get("swath_time") or 0) > swath_time_limit:
                dropped_for_time = True
                break
            if swath_limit is not None and len(accepted) >= int(swath_limit):
                dropped_for_count = True
                break
            accepted.append(defect)
        kept.extend(accepted)
        if dropped_for_count:
            logs.append({
                "time": _now(),
                "level": "Warning",
                "message": (
                    f"Die swath defect count limit reached on swath {key}; "
                    "remaining portion of the swath dropped"
                ),
            })
        if dropped_for_time:
            logs.append({
                "time": _now(),
                "level": "Warning",
                "message": (
                    f"Die swath time limit exceeded on swath {key}; "
                    "remaining portion of the swath dropped"
                ),
            })
    return kept, logs


def apply_high_defect_abort(result: dict, limit: int, *, swath_limit=None, swath_time_limit=None) -> dict:
    """Apply wafer and optional die-swath defect limits.

    The current test may keep only WAFER_MAX_DEFECT_COUNT minus defects
    already captured. Once that wafer limit is reached, the current test
    and every later test on this wafer are aborted. The caller continues
    with the next wafer. When DIE_SWATH_DEFECT_COUNT_LIMIT is enabled,
    the rest of the current swath is dropped and a Run Log event is posted.
    """
    defects = list(result.get("defects") or [])
    ordered = []
    seen = set()
    for name in result.get("selected_tests") or []:
        if name not in seen:
            ordered.append(name)
            seen.add(name)
    for defect in defects:
        name = defect.get("test")
        if name not in seen:
            ordered.append(name)
            seen.add(name)
    by_test = {name: [] for name in ordered}
    for defect in defects:
        by_test.setdefault(defect.get("test"), []).append(defect)
    kept = []
    logs = []
    aborted_tests = []
    wafer_hit = False
    for index, name in enumerate(ordered):
        if wafer_hit:
            aborted_tests.append(name)
            continue
        test_defects, swath_logs = _limit_die_swaths(
            by_test.get(name, []),
            swath_limit,
            swath_time_limit,
        )
        logs.extend(swath_logs)
        remaining = max(0, int(limit) - len(kept))
        if len(test_defects) > remaining:
            kept.extend(test_defects[:remaining])
            wafer_hit = True
            aborted_tests.extend(ordered[index:])
            break
        kept.extend(test_defects)
    if not wafer_hit and not logs:
        return result
    result["defects"] = kept
    result["defect_count"] = len(kept)
    update_reported_counts(result)
    statistics = lot_wafer_statistics(kept, ordered, None)
    if result.get("area") not in (None, ""):
        try:
            area_value = float(result.get("area") or 0)
        except (TypeError, ValueError):
            area_value = 0.0
        statistics["area"] = result.get("area")
        statistics["density"] = _display_number((len(kept) / area_value) if area_value else 0.0, 5)
        inspected = int(result.get("inspected_die_count") or statistics.get("inspected_die_count") or 0)
        if inspected:
            statistics["defective_die_percent"] = _display_number(100.0 * statistics["defective_die"] / inspected, 2)
            statistics["inspected_die_count"] = inspected
    result.update({
        key: statistics[key]
        for key in (
            "density", "area", "defective_die", "defective_die_percent",
            "tests", "test_names", "test_defects", "inspected_die_count",
        )
    })
    if wafer_hit:
        result["status"] = "High Defect Abort"
        result["aborted_tests"] = aborted_tests
        result["completed"] = _now()
        logs.append({
            "time": _now(),
            "level": "Warning",
            "message": (
                f"Wafer maximum defect count {limit} reached; "
                "current and remaining tests aborted"
            ),
        })
    result.setdefault("run_log", []).extend(logs)
    return result


def _defect_value(defect: dict, element: str):
    keys = {
        "Defect Size": "size_um",
        "Class Code": "class_code",
        "Rough Class": "ido_rough_code",
        "Test ID": "test",
        "Cluster ID": "cluster_id",
        "Die X": "die_x",
        "Die Y": "die_y",
        "Intensity": "signal",
        "Region ID": "region_id",
        "Channel": "channel",
    }
    key = keys.get(element.strip(), element.strip().lower().replace(" ", "_"))
    value = defect.get(key)
    if element == "Rough Class" and value in (None, ""):
        value = defect.get("class_code", 0)
    return value


def _comparison_value(text: str):
    value = text.strip().strip("'\"")
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    try:
        return float(value)
    except ValueError:
        return value


def _matches_expression(defect: dict, expression: str) -> bool:
    expression = str(expression or "").strip()
    if not expression or expression.lower() == "all defects":
        return True
    if ";" in expression and all("=" in part for part in expression.split(";") if part.strip()):
        quick = dict(part.strip().split("=", 1) for part in expression.split(";") if part.strip())
        checks = [
            quick.get("Adder", "All") == "All"
            or (quick["Adder"] == "Adders") == bool(defect.get("adder", True)),
            quick.get("Clusters", "All") == "All"
            or (quick["Clusters"] == "Clustered") == bool(defect.get("cluster_id")),
            quick.get("Polarity", "Bright/Dark") in ("Bright/Dark", defect.get("polarity", "Bright")),
            quick.get("Repeaters", "All") == "All"
            or (quick["Repeaters"] == "Repeaters") == bool(defect.get("repeater", False)),
            quick.get("Region", "All") == "All" or defect.get("region_id") in quick.get("Region", "").split(","),
            quick.get("Test", "All") == "All" or defect.get("test") in quick.get("Test", "").split(","),
            quick.get("Threshold Region", "All") == "All"
            or defect.get("threshold_region") in quick.get("Threshold Region", "").split(","),
        ]
        return all(checks)
    or_parts = re.split(r"\s+OR\s+", expression, flags=re.IGNORECASE)
    if len(or_parts) > 1:
        return any(_matches_expression(defect, part.strip(" ()")) for part in or_parts)
    and_parts = re.split(r"\s+AND\s+", expression, flags=re.IGNORECASE)
    if len(and_parts) > 1:
        return all(_matches_expression(defect, part.strip(" ()")) for part in and_parts)
    match = re.match(r"^\(?\s*(.+?)\s+(In Range|!=|>=|<=|=|>|<)\s+(.+?)\s*\)?$", expression, re.IGNORECASE)
    if not match:
        return False
    element, operator, expected_text = match.groups()
    actual = _defect_value(defect, element)
    if operator.lower() == "in range":
        bounds = re.split(r"\s*(?:\.\.|,|to)\s*", expected_text, maxsplit=1, flags=re.IGNORECASE)
        if len(bounds) != 2:
            return False
        try:
            return float(bounds[0]) <= float(actual) <= float(bounds[1])
        except (TypeError, ValueError):
            return False
    expected = _comparison_value(expected_text)
    try:
        left, right = float(actual), float(expected)
    except (TypeError, ValueError):
        left, right = str(actual), str(expected)
    return {
        "=": left == right,
        "!=": left != right,
        ">": left > right,
        ">=": left >= right,
        "<": left < right,
        "<=": left <= right,
    }[operator]


def _spread_sample(candidates: list[dict], count: int, key="size_um") -> list[dict]:
    ordered = sorted(candidates, key=lambda item: (item.get(key, 0), item.get("id", 0)))
    count = max(0, min(int(count), len(ordered)))
    if count >= len(ordered):
        return ordered
    if count <= 1:
        return ordered[:count]
    indexes = {round(index * (len(ordered) - 1) / (count - 1)) for index in range(count)}
    return [ordered[index] for index in sorted(indexes)]


def _round_robin_classes(candidates: list[dict], count: int) -> list[dict]:
    groups = {}
    for defect in candidates:
        groups.setdefault(defect.get("class_code", 0), []).append(defect)
    selected = []
    while len(selected) < count and any(groups.values()):
        for code in sorted(groups, key=str):
            if groups[code] and len(selected) < count:
                selected.append(groups[code].pop(0))
    return selected


def _sample_candidates(candidates: list[dict], method: str, parameters: dict, maximum: int) -> list[dict]:
    maximum = max(0, min(int(maximum), len(candidates)))
    settings = (parameters.get("method_settings") or {}).get(method, {})
    if method == "Diversity":
        count = settings.get("discovery_samples", maximum)
        if settings.get("scheme") == "Production":
            count = int(settings.get("production_bins", 1)) * int(settings.get("average_per_bin", 1))
        return _spread_sample(candidates, min(maximum, int(count)))
    if method == "Proportional":
        return _round_robin_classes(candidates, maximum)
    if method == "Random/Class Code" and settings.get("class_code_enabled"):
        rows = settings.get("class_code_rows") or []
        allowed = {
            str(row.get("code"))
            for row in rows
            if not row.get("all_nonzero") and str(row.get("code", "")).strip()
        }
        all_nonzero = any(row.get("all_nonzero") for row in rows)
        filtered = [
            defect for defect in candidates
            if (all_nonzero and defect.get("class_code", 0) != 0)
            or str(defect.get("class_code", 0)) in allowed
        ]
        return filtered[:min(maximum, int(settings.get("maximum_code_defects", maximum)))]
    if method == "Smart":
        return _spread_sample(candidates, min(maximum, int(settings.get("target_samples", maximum))), "signal")
    if method == "Trigger":
        count = len(candidates)
        lower = float(settings.get("lower_bound", 0))
        upper = float(settings.get("upper_bound", 100))
        zone = "below_sampling" if count < lower else "above_sampling" if count > upper else "within_sampling"
        action = settings.get(zone, "None")
        if action == "None":
            return []
        return _round_robin_classes(candidates, maximum) if action == "Proportional" else candidates[:maximum]
    return candidates[:maximum]


def _precision_sample(candidates: list[dict], parameters: dict, maximum: int) -> list[dict]:
    selected = []
    selected_ids = set()
    overlap = bool(parameters.get("allow_filter_overlap"))
    for rule in parameters.get("precision_rules") or []:
        if not rule.get("enabled", True):
            continue
        population = candidates if overlap or rule.get("back_fill") else [item for item in candidates if item.get("id") not in selected_ids]
        filtered = [item for item in population if _matches_expression(item, rule.get("filter", "All Defects"))]
        method_name = {
            "Random Sampling": "Random/Class Code",
            "Class Code Sampling": "Random/Class Code",
            "Proportional Sampling": "Proportional",
        }.get(rule.get("sampling_method"), "Random/Class Code")
        rule_parameters = {"method_settings": rule.get("sampling_settings") or {}}
        sampled = _sample_candidates(filtered, method_name, rule_parameters, maximum - len(selected))
        for defect in sampled:
            if defect.get("id") not in selected_ids:
                defect.setdefault("precision_rules", []).append(rule.get("name", "Rule"))
                selected.append(defect)
                selected_ids.add(defect.get("id"))
        if len(selected) >= maximum:
            break
    return selected


def _test_list(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _venn_position_um(defect: dict) -> tuple[float, float]:
    if defect.get("x_um") is not None and defect.get("y_um") is not None:
        return float(defect["x_um"]), float(defect["y_um"])
    # Simulated results store wafer coordinates normalized to the wafer radius.
    return float(defect.get("x", 0.0)) * 150000.0, float(defect.get("y", 0.0)) * 150000.0


def _venn_groups(parameters: dict) -> list[dict]:
    if parameters.get("enable_multi_test"):
        configured = parameters.get("test_groups") or []
    else:
        configured = [{
            "name": "Group_A",
            "tests": "All Tests",
            "use_default_tolerance": True,
            "inspected_area_mode": parameters.get("inspected_area_mode", "Area of Largest Test"),
            "area_tests": "All Tests",
            "duplicate_mode": parameters.get("duplicate_mode", "Highest Intensity"),
            "test_priority": "",
        }]
    groups = []
    for index, item in enumerate(configured, start=1):
        if not isinstance(item, dict):
            continue
        use_default = bool(item.get("use_default_tolerance", True))
        groups.append({
            "name": str(item.get("name") or f"Group_{index}"),
            "tests": _test_list(item.get("tests") or "All Tests"),
            "tolerance_um": float(
                parameters.get("default_tolerance_um", 5.0)
                if use_default
                else item.get("tolerance_um", 5.0)
            ),
            "inspected_area_mode": item.get(
                "inspected_area_mode",
                parameters.get("inspected_area_mode", "Area of Largest Test"),
            ),
            "area_tests": _test_list(item.get("area_tests", "All Tests")),
            "duplicate_mode": item.get(
                "duplicate_mode",
                parameters.get("duplicate_mode", "Highest Intensity"),
            ),
            "test_priority": _test_list(item.get("test_priority")),
        })
    return groups


def _apply_venn(defects: list[dict], parameters: dict) -> tuple[list[dict], dict, list[dict]]:
    if parameters.get("clear_venn_ids", True):
        for defect in defects:
            defect.pop("venn_id", None)
            defect.pop("union_id", None)
            defect.pop("venn_group", None)
            defect.pop("venn_duplicate_ids", None)
            defect.pop("multi_test_duplicate", None)
            defect.pop("duplicate", None)
            defect.pop("duplicate_of", None)

    removed_indexes = set()
    duplicate_clusters = 0
    group_reports = []
    next_venn_id = 1
    for group in _venn_groups(parameters):
        all_tests = "All Tests" in group["tests"]
        candidate_indexes = [
            index for index, defect in enumerate(defects)
            if index not in removed_indexes
            and (all_tests or str(defect.get("test", "")) in group["tests"])
        ]
        pending = set(candidate_indexes)
        group_removed = 0
        while pending:
            seed = min(pending)
            pending.remove(seed)
            cluster = {seed}
            frontier = [seed]
            while frontier:
                current = frontier.pop()
                current_x, current_y = _venn_position_um(defects[current])
                current_test = str(defects[current].get("test", ""))
                matches = []
                for other in pending:
                    if str(defects[other].get("test", "")) == current_test:
                        continue
                    other_x, other_y = _venn_position_um(defects[other])
                    if math.hypot(other_x - current_x, other_y - current_y) <= group["tolerance_um"]:
                        matches.append(other)
                for other in matches:
                    pending.remove(other)
                    cluster.add(other)
                    frontier.append(other)
            if len(cluster) < 2 or len({defects[index].get("test") for index in cluster}) < 2:
                continue
            if group["duplicate_mode"] == "Highest Prioritized Test ID":
                priority = {test: rank for rank, test in enumerate(group["test_priority"])}
                winner = min(
                    cluster,
                    key=lambda index: (
                        priority.get(str(defects[index].get("test", "")), len(priority)),
                        -float(defects[index].get("signal", 0.0)),
                        str(defects[index].get("id", index)),
                    ),
                )
            else:
                winner = max(
                    cluster,
                    key=lambda index: (
                        float(defects[index].get("signal", 0.0)),
                        -index,
                    ),
                )
            losers = cluster - {winner}
            removed_indexes.update(losers)
            group_removed += len(losers)
            duplicate_clusters += 1
            defects[winner]["venn_id"] = next_venn_id
            defects[winner]["union_id"] = next_venn_id
            defects[winner]["venn_group"] = group["name"]
            defects[winner]["multi_test_duplicate"] = False
            defects[winner]["duplicate"] = False
            defects[winner]["venn_duplicate_ids"] = [
                defects[index].get("id", index) for index in sorted(losers)
            ]
            winner_id = defects[winner].get("id", winner)
            for index in losers:
                defects[index]["venn_id"] = next_venn_id
                defects[index]["union_id"] = next_venn_id
                defects[index]["venn_group"] = group["name"]
                defects[index]["multi_test_duplicate"] = True
                defects[index]["duplicate"] = True
                defects[index]["duplicate_of"] = winner_id
                defects[index]["klarf_included"] = False
            next_venn_id += 1
        group_reports.append({
            "name": group["name"],
            "tolerance_um": group["tolerance_um"],
            "inspected_area_mode": group["inspected_area_mode"],
            "area_tests": group["area_tests"],
            "duplicate_mode": group["duplicate_mode"],
            "test_priority": group["test_priority"],
            "duplicates_removed": group_removed,
        })
    processed = [defect for index, defect in enumerate(defects) if index not in removed_indexes]
    duplicates = [defect for index, defect in enumerate(defects) if index in removed_indexes]
    return processed, {
        "input_count": len(defects),
        "output_count": len(processed),
        "duplicates_removed": len(removed_indexes),
        "duplicate_clusters": duplicate_clusters,
        "groups": group_reports,
        "cleared_existing_ids": bool(parameters.get("clear_venn_ids", True)),
    }, duplicates


def _apply_clustering(defects: list[dict], parameters: dict) -> dict:
    minimum = max(2, int(parameters.get("minimum_defects", 2)))
    auto = bool(parameters.get("auto_clustering", True))
    if auto:
        threshold = max(100.0, min(5000.0, 7500.0 / math.sqrt(max(1, len(defects)))))
    else:
        threshold = float(parameters.get("distance_threshold_um", 0.0))
    multiplier = max(1, min(5, int(parameters.get("second_pass_multiplier", 3))))
    each_test = parameters.get("cluster_within", "All Tests") == "Each Test"
    for defect in defects:
        defect["cluster_id"] = 0

    populations = {}
    for index, defect in enumerate(defects):
        key = str(defect.get("test", "")) if each_test else "All Tests"
        populations.setdefault(key, []).append(index)

    components = []
    for population_name, indexes in populations.items():
        if not indexes or threshold <= 0:
            continue
        parent = {index: index for index in indexes}

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left, right):
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parent[right_root] = left_root

        cells = {}
        for index in indexes:
            x, y = _venn_position_um(defects[index])
            cell = (math.floor(x / threshold), math.floor(y / threshold))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other in cells.get((cell[0] + dx, cell[1] + dy), []):
                        other_x, other_y = _venn_position_um(defects[other])
                        if math.hypot(x - other_x, y - other_y) <= threshold:
                            union(index, other)
            cells.setdefault(cell, []).append(index)
        grouped = {}
        for index in indexes:
            grouped.setdefault(find(index), []).append(index)
        components.extend(
            {"population": population_name, "indexes": members}
            for members in grouped.values()
            if len(members) >= minimum
        )

    # The manual's second pass merges nearby clusters using a threshold multiplier.
    merged = []
    for component in components:
        points = [_venn_position_um(defects[index]) for index in component["indexes"]]
        component["centroid"] = (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
        )
        target = None
        for candidate in merged:
            if candidate["population"] != component["population"]:
                continue
            if math.hypot(
                candidate["centroid"][0] - component["centroid"][0],
                candidate["centroid"][1] - component["centroid"][1],
            ) <= threshold * multiplier:
                target = candidate
                break
        if target is None:
            merged.append(component)
            continue
        target["indexes"].extend(component["indexes"])
        points = [_venn_position_um(defects[index]) for index in target["indexes"]]
        target["centroid"] = (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
        )

    for cluster_id, component in enumerate(merged, start=1):
        for index in component["indexes"]:
            defects[index]["cluster_id"] = cluster_id
    return {
        "auto": auto,
        "distance_threshold_um": round(threshold, 3),
        "second_pass_multiplier": multiplier,
        "cluster_within": "Each Test" if each_test else "All Tests",
        "cluster_count": len(merged),
        "clustered_defect_count": sum(len(item["indexes"]) for item in merged),
    }


def _repeater_position_um(defect: dict, algorithm: str, recipe: dict) -> tuple[float, float]:
    if algorithm == "Reticle Wafer" and defect.get("reticle_local_x_um") is not None:
        return float(defect["reticle_local_x_um"]), float(defect.get("reticle_local_y_um", 0.0))
    layout = recipe.get("wafer_map") or {}
    width = max(1.0, float(layout.get("die_width_um") or layout.get("die_pitch_width") or 1000.0))
    height = max(1.0, float(layout.get("die_height_um") or layout.get("die_pitch_height") or 1000.0))
    if defect.get("die_local_x_um") is not None:
        local_x = float(defect["die_local_x_um"])
        local_y = float(defect.get("die_local_y_um", 0.0))
    else:
        x, y = _venn_position_um(defect)
        local_x, local_y = x % width, y % height
    if algorithm == "Reticle Wafer":
        _, (col, row) = reticle_indices(layout, int(defect.get("die_x", 0)), int(defect.get("die_y", 0)))
        local_x += col * float(layout.get("die_pitch_width") or width)
        local_y += row * float(layout.get("die_pitch_height") or height)
    return local_x, local_y


def _apply_repeater_analysis(defects: list[dict], parameters: dict, recipe: dict) -> dict:
    algorithm = parameters.get("algorithm", "Reticle Wafer")
    x_tolerance = float(parameters.get("x_tolerance_um", 5.0))
    y_tolerance = float(parameters.get("y_tolerance_um", 5.0))
    threshold = max(2, int(parameters.get("repeater_threshold", 3)))
    for defect in defects:
        defect["repeater"] = False
        defect.pop("repeater_id", None)

    populations = {}
    for index, defect in enumerate(defects):
        if algorithm == "Die Row":
            population = ("die-row", int(defect.get("die_y", 0)))
        elif algorithm == "Reticle Row":
            field, _ = reticle_indices(recipe.get("wafer_map") or {}, 0, int(defect.get("die_y", 0)))
            population = ("reticle-row", field[1])
        else:
            population = (algorithm, 0)
        populations.setdefault(population, []).append(index)

    positions = [_repeater_position_um(defect, algorithm, recipe) for defect in defects]
    repeater_count = 0
    repeater_defects = 0
    for indexes in populations.values():
        pending = set(indexes)
        while pending:
            seed = min(pending)
            pending.remove(seed)
            seed_x, seed_y = positions[seed]
            matches = [seed]
            for other in list(pending):
                other_x, other_y = positions[other]
                if abs(seed_x - other_x) <= x_tolerance and abs(seed_y - other_y) <= y_tolerance:
                    pending.remove(other)
                    matches.append(other)
            if len(matches) < threshold:
                continue
            repeater_count += 1
            repeater_defects += len(matches)
            for index in matches:
                defects[index]["repeater"] = True
                defects[index]["repeater_id"] = repeater_count
    return {
        "algorithm": algorithm,
        "x_tolerance_um": x_tolerance,
        "y_tolerance_um": y_tolerance,
        "threshold": threshold,
        "repeater_count": repeater_count,
        "repeater_defect_count": repeater_defects,
    }


def _parse_name_code_map(value) -> dict[str, int]:
    mapping = {}
    for entry in re.split(r"[\n;,]+", str(value or "")):
        parts = re.split(r"\s*[:=]\s*", entry.strip(), maxsplit=1)
        if len(parts) != 2:
            continue
        left, right = parts
        try:
            mapping[left.strip()] = int(right.strip())
        except ValueError:
            try:
                mapping[right.strip()] = int(left.strip())
            except ValueError:
                continue
    return mapping


def _cag_test_id(value):
    try:
        code = int(str(value).strip())
    except ValueError:
        return None
    return code if 1 <= code <= 32000 else None


def _apply_cag_assignment(defects: list[dict], parameters: dict) -> dict:
    mapping = _parse_name_code_map(parameters.get("cag_name_code_map"))
    assigned = 0
    for defect in defects:
        name = str(
            defect.get("care_area_group")
            or defect.get("cag_name")
            or defect.get("region_id")
            or ""
        )
        if name in mapping:
            defect["cag_code"] = mapping[name]
        if _cag_test_id(defect.get("cag_code")) is not None:
            assigned += 1
    return {"mapping": mapping, "assigned_count": assigned}


def _apply_spatial_population(defects: list[dict], parameters: dict) -> dict:
    class_map = _parse_name_code_map(parameters.get("class_code_map"))
    scratch_code = class_map.get("Scratch", 1)
    candidates = {}
    for index, defect in enumerate(defects):
        cluster_id = int(defect.get("cluster_id", 0) or 0)
        if cluster_id:
            candidates.setdefault(cluster_id, []).append(index)
        defect.pop("macro_sig_class", None)
        defect.pop("macro_sig_id", None)
        defect.pop("micro_sig_class", None)
    signature_count = 0
    assigned = 0
    for indexes in candidates.values():
        if len(indexes) < 3:
            continue
        points = [_venn_position_um(defects[index]) for index in indexes]
        width = max(point[0] for point in points) - min(point[0] for point in points)
        height = max(point[1] for point in points) - min(point[1] for point in points)
        short_axis = max(1.0, min(width, height))
        if max(width, height) / short_axis < 4.0:
            continue
        signature_count += 1
        for index in indexes:
            defect = defects[index]
            defect["macro_sig_class"] = scratch_code
            defect["macro_sig_id"] = signature_count
            if defect.get("x") is not None and defect.get("y") is not None:
                radius = math.hypot(float(defect["x"]), float(defect["y"]))
                defect["micro_sig_class"] = 2 if radius >= 0.75 else 1
            else:
                defect["micro_sig_class"] = 1
            assigned += 1
    return {
        "signature_category": parameters.get("signature_category", "Scratch"),
        "ssa_recipe": parameters.get("ssa_recipe", "Scratch"),
        "signature_count": signature_count,
        "assigned_count": assigned,
        "macro_sig_class": scratch_code,
    }


def _majority_roughbin(defects: list[dict], indexes: list[int], excluded: set[int]):
    counts = {}
    for index in indexes:
        code = int(defects[index].get("roughbin", 0) or 0)
        if code not in excluded:
            counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    return min(counts, key=lambda code: (-counts[code], code))


def _apply_population_arbitration(defects: list[dict], parameters: dict) -> dict:
    excluded = {
        int(value) for value in re.findall(r"-?\d+", str(parameters.get("exclude_codes", "")))
    }
    assigned_indexes = set()
    changed = 0
    if parameters.get("arbitrate_spatial_population", True):
        signatures = {}
        for index, defect in enumerate(defects):
            signature = defect.get("macro_sig_class")
            if signature is not None:
                signatures.setdefault(signature, []).append(index)
        for indexes in signatures.values():
            winner = _majority_roughbin(defects, indexes, excluded)
            if winner is None:
                continue
            for index in indexes:
                if int(defects[index].get("roughbin", 0) or 0) in excluded:
                    continue
                changed += defects[index].get("roughbin") != winner
                defects[index]["roughbin"] = winner
                assigned_indexes.add(index)
    clusters = {}
    for index, defect in enumerate(defects):
        cluster_id = int(defect.get("cluster_id", 0) or 0)
        if cluster_id and index not in assigned_indexes:
            clusters.setdefault(cluster_id, []).append(index)
    for indexes in clusters.values():
        winner = _majority_roughbin(defects, indexes, excluded)
        if winner is None:
            continue
        for index in indexes:
            if int(defects[index].get("roughbin", 0) or 0) in excluded:
                continue
            changed += defects[index].get("roughbin") != winner
            defects[index]["roughbin"] = winner
    return {
        "exclude_codes": sorted(excluded),
        "arbitrate_spatial_population": bool(parameters.get("arbitrate_spatial_population", True)),
        "changed_count": changed,
    }


def _selected_previous_results(previous_results: list[dict], parameters: dict, context: dict) -> list[dict]:
    selected = []
    for result in previous_results:
        if parameters.get("same_lot_id") and str(result.get("lot_id", "")) != str(context.get("lot_id", "")):
            continue
        if parameters.get("same_wafer_id") and str(result.get("wafer_id", "")) != str(context.get("wafer_id", "")):
            continue
        if parameters.get("same_scribe_id") and str(result.get("scribe_id", "")) != str(context.get("scribe_id", "")):
            continue
        selected.append(result)
    selected.sort(key=lambda item: str(item.get("created", "")), reverse=True)
    layer_selection = parameters.get("layer_selection", "All Previous")
    if layer_selection == "Previous N Layers":
        selected = selected[:max(1, int(parameters.get("previous_n_layers", 1)))]
    elif layer_selection == "Step IDs":
        steps = set(_test_list(parameters.get("step_ids")))
        selected = [item for item in selected if str(item.get("step", "")) in steps]
    if parameters.get("last_scan_only", True):
        latest_by_step = {}
        for result in selected:
            latest_by_step.setdefault(str(result.get("step", "")), result)
        selected = list(latest_by_step.values())
    return selected


def _dsa_matches(current: dict, previous: dict, parameters: dict) -> bool:
    current_x, current_y = _venn_position_um(current)
    previous_x, previous_y = _venn_position_um(previous)
    tolerance = float(parameters.get("tolerance_um", 20.0))
    if parameters.get("search_mode", "Point-Based Search") == "Size-Based Search":
        current_radius = float(current.get("size_um", 0.0)) / 2.0
        previous_radius = float(previous.get("size_um", 0.0)) / 2.0
        return (
            abs(current_x - previous_x) <= tolerance + current_radius + previous_radius
            and abs(current_y - previous_y) <= tolerance + current_radius + previous_radius
        )
    return math.hypot(current_x - previous_x, current_y - previous_y) <= tolerance


def _apply_dsa(
    defects: list[dict],
    parameters: dict,
    previous_results: list[dict],
    context: dict,
) -> tuple[list[dict], dict, list[dict]]:
    layers = _selected_previous_results(previous_results, parameters, context)
    previous_defects = []
    for layer_index, result in enumerate(layers):
        for defect in result.get("defects", []):
            item = deepcopy(defect)
            item["_dsa_layer_index"] = layer_index
            item["_dsa_result_id"] = result.get("id", "")
            item["_dsa_step"] = result.get("step", "")
            previous_defects.append(item)

    consumed = set()
    matched_previous = set()
    matched_current = 0
    kept = []
    single = parameters.get("matching_mode") == "Single Defect Within Tolerance"
    for defect in defects:
        matches = []
        for index, previous in enumerate(previous_defects):
            consume_key = (previous.get("_dsa_layer_index"), index)
            if single and consume_key in consumed:
                continue
            if _dsa_matches(defect, previous, parameters):
                matches.append((index, previous, consume_key))
                if single:
                    break
        defect["adder"] = not bool(matches)
        defect["dsa_status"] = "Current Layer Adder" if defect["adder"] else "Previous Layer Match"
        defect["dsa_previous_ids"] = [item.get("id") for _index, item, _key in matches]
        if matches:
            matched_current += 1
            for index, _item, consume_key in matches:
                matched_previous.add(index)
                consumed.add(consume_key)
        if not matches or not parameters.get("remove_common_defects"):
            kept.append(defect)

    upld = []
    if parameters.get("dsa_plus"):
        requested_codes = {
            int(value) for value in re.findall(r"-?\d+", str(parameters.get("upld_class_codes", "")))
        }
        next_id = max(
            [int(item.get("id", 0)) for item in defects if str(item.get("id", "")).isdigit()] or [0]
        ) + 1
        maximum_images = max(0, int(parameters.get("maximum_images", 100)))
        grabbed_images = 0
        for index, previous in enumerate(previous_defects):
            if index in matched_previous:
                continue
            code = int(previous.get("class_code", 0) or 0)
            if requested_codes and code not in requested_codes:
                continue
            previous.pop("_dsa_layer_index", None)
            previous.pop("_dsa_result_id", None)
            previous.pop("_dsa_step", None)
            previous["id"] = next_id
            next_id += 1
            previous["test_id"] = int(parameters.get("upld_test_id", 50))
            previous["test"] = f"Test {previous['test_id']}"
            previous["upld"] = True
            previous["adder"] = False
            previous["dsa_status"] = "Unique Previous Layer Defect"
            if parameters.get("reset_upld_class_codes"):
                previous["class_code"] = 0
            grab = bool(parameters.get("grab_optical_images")) and grabbed_images < maximum_images
            previous["has_patch_image"] = grab
            previous["has_reference_image"] = grab and bool(parameters.get("grab_reference_images"))
            previous["image_sent_to_database"] = grab and bool(parameters.get("send_images_to_database"))
            grabbed_images += int(grab)
            upld.append(previous)
    return kept, {
        "layers_compared": len(layers),
        "previous_defect_count": len(previous_defects),
        "matched_current_count": matched_current,
        "current_adder_count": sum(bool(item.get("adder")) for item in kept),
        "common_removed_count": len(defects) - len(kept),
        "upld_count": len(upld),
        "pre_align": parameters.get("pre_align", "Using Die Grids"),
    }, upld


def apply_wafer_post_processing(
    defects: list[dict],
    recipe: dict,
    *,
    previous_results: list[dict] | None = None,
    context: dict | None = None,
) -> tuple[list[dict], dict]:
    operations = recipe.get("wafer_post_processing", {}).get("operations", [])
    report = {
        "venn": {}, "clustering": {}, "dsa": {}, "repeater": {}, "cag_assignment": {},
        "spatial_population": {}, "population_arbitration": {}, "sampling": {},
        "excursion": {}, "execution_order": [], "klarf_transfer_count": len(defects),
    }
    upld = []
    retained_duplicates = []
    flag_map = {
        "review_sampling": "sampled_review",
        "patch_sampling": "retain_patch",
        "patch_transfer_sampling": "transfer_patch",
        "hi_res_sampling": "grab_hi_res",
    }
    sampling = next(
        (
            item.get("parameters", {}) for item in operations
            if item.get("enabled") and item.get("name") == "Sampling"
        ),
        None,
    )
    for defect in defects:
        defect.update({"sampled_review": False, "retain_patch": sampling is None or sampling.get("patch_sampling", "None") == "None", "transfer_patch": False, "grab_hi_res": False})

    for operation in operations:
        if not operation.get("enabled"):
            continue
        name = operation.get("name")
        parameters = operation.get("parameters", {})
        report["execution_order"].append(name)
        if name == "Venn":
            defects, report["venn"], duplicates = _apply_venn(defects, parameters)
            retained_duplicates.extend(duplicates)
        elif name == "Clustering":
            report["clustering"] = _apply_clustering(defects, parameters)
        elif name == "Defect Source Analysis":
            defects, report["dsa"], pending_upld = _apply_dsa(
                defects,
                parameters,
                list(previous_results or recipe.get("_previous_results") or []),
                dict(context or {}),
            )
            upld.extend(pending_upld)
        elif name == "Repeater Analysis":
            report["repeater"] = _apply_repeater_analysis(defects, parameters, recipe)
        elif name == "CAG Code Assignment":
            report["cag_assignment"] = _apply_cag_assignment(defects, parameters)
        elif name == "Spatial Population":
            report["spatial_population"] = _apply_spatial_population(defects, parameters)
        elif name == "Population Arbitration":
            report["population_arbitration"] = _apply_population_arbitration(defects, parameters)
        elif name == "Sampling":
            maximum = int(parameters.get("maximum_samples", 50))
            for scheme, flag in flag_map.items():
                method = parameters.get(scheme, "None")
                if method == "None":
                    continue
                selected = (
                    _precision_sample(defects, parameters, maximum)
                    if method == "Precision"
                    else _sample_candidates(defects, method, parameters, maximum)
                )
                for defect in selected:
                    defect[flag] = True
                report["sampling"][scheme] = {"method": method, "count": len(selected)}
        elif name == "Excursion Reduction":
            matched = 0
            active_sample_flags = [flag_map[scheme] for scheme in report["sampling"]]
            for defect in defects:
                for rule in parameters.get("rules") or []:
                    if rule.get("enabled", True) and _matches_expression(defect, rule.get("expression", "")):
                        defect["excursion_rule"] = rule.get("name", "Rule")
                        matched += 1
                        break
                sampled = any(defect.get(flag) for flag in active_sample_flags)
                defect["klarf_included"] = (
                    sampled
                    if active_sample_flags and parameters.get("remove_non_sampled", True)
                    else True
                )
            report["excursion"] = {
                "matched": matched,
                "remove_non_sampled": bool(parameters.get("remove_non_sampled", True)),
                "data_transfer": parameters.get("data_transfer", "Filtered Result"),
            }
    if upld:
        for defect in upld:
            defect["klarf_included"] = True
            defect.update({
                "sampled_review": False,
                "retain_patch": bool(defect.get("has_patch_image")),
                "transfer_patch": False,
                "grab_hi_res": False,
            })
        defects.extend(upld)
    if retained_duplicates:
        defects.extend(retained_duplicates)
    for defect in defects:
        if defect.get("multi_test_duplicate") or defect.get("duplicate"):
            defect["klarf_included"] = False
    report["klarf_transfer_count"] = sum(
        1 for defect in defects if defect.get("klarf_included", True)
    )
    return defects, report


def machine_setup_errors(recipe, selected):
    """Check the physical profile before both interactive and queued inspections."""
    tests = _selected_test_states(recipe, selected)
    errors = orientation_setup_errors(recipe, tests) if recipe.get("orientation_setups") else []
    checked = set()
    for test in tests or [{}]:
        profile = recipe_for_test(recipe, test)
        groups = (test.get("care_areas") or {}).get("groups") or []
        if issue := nanopoint_care_issue(test.get("mode"), groups):
            errors.append(f"{test.get('name', 'Test')} - {issue}")
        if test.get("mode") == "Test" and (recipe.get("wafer_properties") or {}).get("type") != "Blank":
            errors.append(f"{test.get('name', 'Test')} - Test mode requires a Blank wafer.")
        key = profile.get("active_setup_orientation")
        if key not in checked:
            errors.extend(_profile_errors(profile))
            checked.add(key)
        if error := scan_error(test.get("inspection_optics")):
            errors.append(f"{test.get('name', 'Test')} - {error}")
    return errors


def _profile_errors(recipe):
    errors = []
    layout = inspection_layout(recipe)
    width, height = layout.get("die_pitch_width"), layout.get("die_pitch_height")
    if width or height or (layout.get("die_pattern_defined") and width is not None):
        if error := die_size_error(width, height):
            errors.append(error)
    blank = (recipe.get("wafer_properties") or {}).get("type") == "Blank"
    alignment = {} if blank else recipe.get("alignment") or {}
    if alignment.get("mode") == "DF" and alignment.get("pixel_size") and scan_error(alignment):
        errors.append(f"Unsupported alignment scan line {alignment['pixel_size']}. Set optics and retrain alignment.")
    return errors


def validate_run_setup(setup: dict, recipe: dict) -> list[str]:
    errors = []
    if inspection_layout(recipe).get("die_corner_adjustment_required"):
        errors.append("Adjust Die Corner in Wafer Map before running this inspection.")
    lot_id = str(setup.get("lot_id", "")).strip()
    if not lot_id:
        errors.append("Lot ID is required")
    else:
        preferences = recipe.get("_inspection_config") if isinstance(recipe, dict) else None
        config_path = recipe.get("_config_path") if isinstance(recipe, dict) else None
        limit = lot_result_name_limit(preferences, config_path)
        if len(lot_id) > limit:
            errors.append(f"Lot result names can contain at most {limit} characters.")
    available = set(_test_names(recipe))
    if len(available) != len(_test_names(recipe)):
        errors.append("Test names must be unique")
    if any(name not in available for name in setup.get("selected_tests", [])):
        errors.append("A selected test is no longer defined")
    selected = [name for name in setup.get("selected_tests", []) if name in available]
    if not selected:
        errors.append("Select at least one test to run")
    layout = inspection_layout(recipe)
    errors.extend(machine_setup_errors(recipe, selected))
    if layout.get("klarf_die_basis") == "Inner Die" and not InspectionGrid({}, layout).inner_defined:
        errors.append("Define Inner Die in Wafer Map before using Inner Die KLARF output.")
    for test in _selected_test_states(recipe, selected):
        plan = test.get("sample_plan") or {}
        grid = InspectionGrid(plan, inspection_layout(recipe_for_test(recipe, test)))
        if test.get("mode") == "Random" and (recipe.get("wafer_properties") or {}).get("type") != "Blank":
            issue, _ = grid.random_row_issues()
            if issue:
                errors.append(f"{test.get('name', 'Test')}: {issue}")
        if plan.get("inspection_type") not in ("Partial Die", "Inner Die"):
            continue
        if plan["inspection_type"] == "Inner Die":
            if not grid.inner or not grid.defined:
                errors.append("Define Die Values and Inner Die in Wafer Map before running Inner Die inspection.")
                continue
        elif not grid.allowed:
            errors.append("Enable Allow Partial Die in Wafer Map > Edit Map or select Full Die.")
        if not 0 <= grid.boundary_um < grid.limit:
            errors.append(f"Die edge exclusion boundary must be 0 to below {grid.limit:g} um.")
    if setup.get("repeat_test") and not 1 <= int(setup.get("repeat_count", 0)) <= 999:
        errors.append("Repeat count must be between 1 and 999")
    if setup.get("auto_transfer") and not str(setup.get("transfer_host", "")).strip():
        errors.append("Transfer host is required when Auto Transfer is enabled")
    errors.extend(transfer_prerequisite_errors(setup, recipe, selected))
    if setup.get("osts_data"):
        if not setup.get("collect_sensitivity_data"):
            errors.append("OSTS Data requires Collect Sensitivity Data")
        for test in _selected_test_states(recipe, selected):
            enabled = {
                name
                for region in (test.get("sensitivity") or {}).get("regions", {}).values()
                for name, settings in (region.get("algorithms") or {}).items()
                if settings.get("run")
            }
            incompatible = enabled - {"HLAT", "FAST"}
            if incompatible:
                errors.append(
                    f"{test.get('name', 'Test')}: OSTS is incompatible with {', '.join(sorted(incompatible))}"
                )
            if not enabled.intersection({"HLAT", "FAST"}):
                errors.append(f"{test.get('name', 'Test')}: OSTS requires HLAT or FAST")
    return errors


def apply_sample_plans(defects: list[dict], tests: list[dict], wafer_map=None, *, test_layouts=None,
                       include_unreported=False):
    """Apply per-die sample modes and simulated swath coverage before reporting."""
    test_states = {test.get("name", "Test 1"): test for test in tests}
    layouts = {name: (test_layouts or {}).get(name, wafer_map or {}) for name in test_states}
    grids = {name: InspectionGrid(test.get("sample_plan") or {}, layouts[name])
             for name, test in test_states.items()}
    # Generated micro areas belong to the NP pass only. Keep the regular scan independent.
    rectangles = {}
    for name, test in test_states.items():
        care = test.get("care_areas") or {}
        groups = [g for g in care.get("groups") or [] if not g.get("npi_template")]
        rectangles[name] = care_rectangles({"care_areas": dict(care, groups=groups)}, apply_border=True)
    schedules = {name: SwathSchedule(test, layouts[name], grids[name]) for name, test in test_states.items()}
    report = {}
    kept = []
    for defect in defects:
        schedule = schedules.get(defect.get("test", "Test 1"))
        if schedule is not None:
            schedule.observe(defect)
    for defect in defects:
        test_name = defect.get("test", "Test 1")
        test = test_states.get(test_name, {})
        plan = test.get("sample_plan") or {}
        mode = (plan.get("overrides") or {}).get(
            f"{int(defect.get('die_x', 0))},{int(defect.get('die_y', 0))}",
            "Primary Threshold",
        )
        grid = grids.get(test_name)
        positioned = "x" in defect and "y" in defect
        if plan.get("inspection_type") == "Inner Die" and not (grid.inner and grid.defined and positioned):
            mode = "Do Not Inspect"
        elif positioned and (test.get("care_areas") or {}).get("coordinate_space") == "wafer":
            x, y = float(defect["x"]), float(defect["y"])
            if (x*x + y*y > 1 or not rectangles[test_name][0]
                    or not inside_care_area((1 + x) / 2, (1 - y) / 2, rectangles[test_name])):
                mode = "Do Not Inspect"
        elif grid and positioned:
            bounds = rectangles[test_name]
            if defect.get("npi_target_id"):
                bounds = ([], bounds[1])
            if grid.partial or grid.defined:
                mode = grid.sample_point(defect, bounds)
            elif bounds[1]:
                # Legacy scans without an Edit Map still use die fractions for CAG assignment.
                _, _, u, v = grid.recipe_position(float(defect["x"]), float(defect["y"]))
                if not inside_care_area(u, v, ([], bounds[1])):
                    mode = "Do Not Inspect"
        schedule = schedules.get(test_name)
        coverage = schedule.percent if schedule else 100
        basis = schedule.basis if schedule else "Die Based"
        summary = report.setdefault(
            test_name,
            {
                "coverage": coverage,
                "coverage_basis": basis,
                "candidate_defects": 0,
                "reported_defects": 0,
                "do_not_inspect": 0,
                "do_not_report": 0,
                "outside_swath_coverage": 0,
            },
        )
        summary["candidate_defects"] += 1
        defect["sample_plan_mode"] = mode
        defect["swath_coverage"] = coverage
        defect["swath_coverage_basis"] = basis
        if mode == "Do Not Inspect":
            summary["do_not_inspect"] += 1
            continue
        if schedule and not schedule.includes(defect):
            summary["outside_swath_coverage"] += 1
            continue
        if mode == "Do Not Report":
            summary["do_not_report"] += 1
            if not include_unreported:
                continue
        else:
            summary["reported_defects"] += 1
        defect["threshold_mode"] = (
            "Secondary" if mode == "Secondary Threshold" else "Primary"
        )
        kept.append(defect)
    return kept, report


def _assign_care_group(defect, masks, grid, wafer):
    """Match in recipe priority order. Show affects only the editor, never the scan."""
    if defect.get("npi_target_id") or "x" not in defect or "y" not in defect:
        return None
    x, y = float(defect["x"]), float(defect["y"])
    if wafer:
        u, v = (1 + x) / 2, (1 - y) / 2
    else:
        _, _, u, v = grid.recipe_position(x, y)
    for group, rectangles in masks:
        for left, top, width, height in rectangles:
            if left <= u < left + width and top <= v < top + height:
                defect["care_area_group"] = group.get("name", "")
                if "cag_code" in group:
                    defect["cag_code"] = group["cag_code"]
                threshold = group.get("threshold")
                if threshold:
                    defect["threshold_region"] = threshold
                return threshold
    return None


def _dim_signal(defect):
    return defect.get("polarity") == "Dark" and float(defect.get("signal", 0.0)) < 80


def _detection_routes(defect, active, parameters, autosens_mode):
    """Evaluate simulated candidates without suppressing independent detections."""
    routes = [name for name in active if not name.startswith("GAP ")]
    for name in ("Wafer Scale Profile", "Secondary Wafer Scale Profile"):
        if name in routes and not wsp_detected(defect, parameters[name]):
            routes.remove(name)
    if "AutoSens" in routes:
        # Use the simulator's Dim sizing category as a proxy for borderline detections.
        defect["autosens_mode"] = autosens_mode
        if autosens_mode == "Production" and defect.get("signal") is not None and _dim_signal(defect):
            routes.remove("AutoSens")
    if "GAP Local Noise Filter" in active:
        limit = float(parameters.get("GAP Local Noise Filter", {}).get("Local Noise", 0.01))
        defect["local_noise_threshold"] = limit
        noise = defect.get("local_noise")
        if noise is not None and float(noise) > limit:
            routes = [name for name in routes
                      if name.removeprefix("Secondary ") not in {"HLAT", "FAST", "CF2"}]
    if "GAP Max Threshold" in active:
        limit = float(parameters.get("GAP Max Threshold", {}).get("Max Threshold", 1500))
        difference = defect.get("intensity_difference", defect.get("signal"))
        if difference is not None and abs(float(difference)) >= limit:
            routes.append("GAP Max Threshold")
    return routes


def _sensitivity_channel_enabled(settings, index, segment):
    flags = settings.get("segment_run") or []
    # Some legacy recipes only set Run, leaving every channel flag empty.
    if index >= len(flags) or not any(any(row.values()) for row in flags):
        return True
    return flags[index].get(segment, flags[index].get("Sensitivity", True))


def _hlat_fusion_parameters(defect, sensitivity, region, algorithm, settings, channel):
    """Keep the fusion gate independent of each channel's MinDiff."""
    fusion = dict(settings.get("fusion") or {})
    if not sensitivity.get("decouple_channel_fusion"):
        return fusion
    key = "secondary_decoupled_cf" if algorithm == "Secondary HLAT" else "decoupled_cf"
    channels = (sensitivity.get(key) or sensitivity.get("decoupled_cf") or {}).get(region) or []
    # Old results used the candidate channel's MinDiff before a CF gate existed.
    legacy = channels[channel - 1] if channel <= len(channels) else {}
    defect["HLATCFAbsmin"] = float(fusion.get("MinDiff", legacy.get("MinDiff", 0)))
    for i, values in enumerate(channels[:3], 1):
        for name in ("Noise", "MinDiff", "Gradient", "Color"):
            label = "Absmin" if name == "MinDiff" else name
            defect[f"HLATCF_CH{i}_{label}"] = float(values.get(name, 0))
    fusion["channels"] = deepcopy(channels)
    return fusion


def apply_sensitivity_settings(defects: list[dict], tests: list[dict], *, test_layouts=None):
    """Apply region and channel settings before the independent process-noise filter."""
    test_states = {test.get("name", "Test 1"): test for test in tests}
    array_regions = {
        name: {item["name"] for item in (test.get("care_areas") or {}).get("thresholds") or []
               if item.get("name") and region_type(item) == "Array"}
        for name, test in test_states.items()
    }
    grids = {name: InspectionGrid(test.get("sample_plan") or {}, (test_layouts or {}).get(name))
             for name, test in test_states.items() if (test.get("care_areas") or {}).get("groups")}
    care_masks = {}
    for name in grids:
        care = test_states[name]["care_areas"]
        care_masks[name] = list(inspection_group_masks(care))
    samplers = {}
    report = {}
    kept = []
    for defect in defects:
        test_name = defect.get("test", "Test 1")
        test = test_states.get(test_name, {})
        sensitivity = test.get("sensitivity") or {}
        regions = sensitivity.get("regions") or {}
        region_names = list(regions)
        requested_region = str(defect.get("region_id", ""))
        threshold = (_assign_care_group(defect, care_masks[test_name], grids[test_name],
                                        test["care_areas"].get("coordinate_space") == "wafer")
                     if test_name in grids else None)
        if defect.get("npi_target_id"):
            region_name = requested_region or "NPI"
        elif threshold:
            region_name = threshold
        elif requested_region in regions:
            region_name = requested_region
        elif region_names:
            region_name = region_names[(int(defect.get("scan_defect_id", defect.get("id", 1))) - 1) % len(region_names)]
        else:
            region_name = requested_region or "Default"
        region = regions.get(region_name) or {}
        algorithms = region.get("algorithms") or {}
        secondary = defect.get("threshold_mode") == "Secondary"
        enhanced = sensitivity.get("enhanced_secondary_die")
        if secondary and enhanced is None:
            # Older recipes selected independent algorithms without a test-wide switch.
            enhanced = any(name.startswith("Secondary ") and (cfg.get("run") or cfg.get("fusion_run"))
                           for name, cfg in algorithms.items())
        independent = secondary and bool(enhanced)
        active_algorithms = [
            name for name, settings in algorithms.items()
            if (settings.get("run") or settings.get("fusion_run"))
            and (name.startswith("Secondary ") == independent or name.startswith("GAP "))
        ]
        if defect.get("npi_target_id"):
            active_algorithms = ["NanoPoint"]
        elif not algorithms and not independent:
            active_algorithms = ["HLAT"]
        defect["sensitivity_region"] = region_name
        defect["histogram_remap"] = bool(sensitivity.get("histogram_remap", True))
        defect["projection_remap"] = bool(region.get("enable_remap") and
                                         region_name not in array_regions.get(test_name, ()))
        channel = max(1, min(3, int(defect.get("channel", 1))))
        segment = str(defect.get("segment", defect.get("segment_id", "Sensitivity")))
        if segment in ("0", "1"):
            segment = "Seg" + segment
        if segment not in ("Seg0", "Seg1"):
            segment = "Sensitivity"
        active_algorithms = [
            name for name in active_algorithms
            if algorithms.get(name, {}).get("fusion_run")
            or _sensitivity_channel_enabled(algorithms.get(name, {}), channel - 1, segment)
        ]
        cib = sensitivity.get("cib") or []
        if channel <= len(cib):
            defect["cib"] = dict(cib[channel - 1])
        if test_layouts and test_name in test_layouts and "x" in defect and "y" in defect:
            sample_noise = "GAP Local Noise Filter" in active_algorithms and "local_noise" not in defect
            sample_wsp = (("Wafer Scale Profile" in active_algorithms or "Secondary Wafer Scale Profile" in active_algorithms)
                          and not defect.keys() & {"raw_mean_intensity", "raw_intensity",
                                                   "region_raw_mean", "pixel_raw_intensity"})
            if sample_noise or sample_wsp:
                if test_name not in samplers:
                    layout = test_layouts[test_name]
                    grid = grids.get(test_name) or InspectionGrid(test.get("sample_plan") or {}, layout)
                    samplers[test_name] = intensity_sampler(test, layout, grid, care_masks.get(test_name, []))
                samplers[test_name](defect, region_name, channel, wsp=sample_wsp, local_noise=sample_noise)
        parameters = {}
        for name in active_algorithms:
            settings = algorithms.get(name) or {}
            channels = settings.get("channels") or []
            segments = settings.get("segments") or []
            if (channel <= len(channels) and settings.get("run")
                    and _sensitivity_channel_enabled(settings, channel - 1, segment)):
                parameters[name] = dict(channels[channel - 1])
                if channel <= len(segments) and not name.startswith("GAP "):
                    parameters[name].update(segments[channel - 1].get(segment, {}))
            base = name.removeprefix("Secondary ")
            if base == "Wafer Scale Profile":
                parameters[name] = {**WSP_DEFAULTS, **parameters.get(name, {})}
            if base in ("CF2", "CF3"):
                flavors = settings.get("flavors", (sensitivity.get("fusion_flavors") or {}).get(base, []))
                parameters.setdefault(name, {})["flavors"] = {
                    item["name"]: item["threshold"] for item in flavors if item.get("enabled")
                }
            if base == "HLAT" and (settings.get("fusion_run") or sensitivity.get("decouple_channel_fusion")):
                fusion = _hlat_fusion_parameters(defect, sensitivity, region_name, name, settings, channel)
                if settings.get("fusion_run"):
                    parameters.setdefault(name, {})["fusion"] = fusion
        if secondary and not independent and not defect.get("npi_target_id"):
            # Scale the resolved channel/segment copy, never the primary recipe.
            factor = float(sensitivity.get("secondary_die_factor", 1.0))
            for i, name in enumerate(active_algorithms):
                values = parameters.get(name, {})
                if "Threshold" in values:
                    values["Threshold"] = float(values["Threshold"]) * factor
                if name == "HLAT" or "Secondary " + name in algorithms:
                    label = "Secondary " + name
                    active_algorithms[i] = label
                    if name in parameters:
                        parameters[label] = parameters.pop(name)
        if parameters:
            defect["detection_parameters"] = parameters
        autosens_mode = sensitivity.get("autosens_mode", "Production")
        defect["detection_algorithms"] = _detection_routes(defect, active_algorithms, parameters, autosens_mode)
        vnc = sensitivity.get("vnc") or {}
        if vnc.get("enabled") and region_name in (vnc.get("regions") or []):
            max_bw = list((vnc.get("max_bw") or {}).get(region_name) or [])
            defect["vnc_mode"] = vnc.get("mode", "Apply")
            defect["vnc_max_bw"] = max_bw[channel - 1] if channel - 1 < len(max_bw) else None

        filters = sensitivity.get("defect_filters") or {}
        filtered = not defect["detection_algorithms"]
        if filters.get("run_process_noise_filter"):
            side_ratio = round(0.5 + (int(defect.get("scan_defect_id", defect.get("id", 0))) % 10) / 5.0, 3)
            top_ratio = round(0.5 + (int(defect.get("scan_defect_id", defect.get("id", 0))) % 7) / 4.0, 3)
            defect["process_noise_side_ratio"] = side_ratio
            defect["process_noise_top_ratio"] = top_ratio
            filtered = filtered or (
                float(defect.get("signal", 0.0)) < float(filters.get("intensity", 0.0))
                or side_ratio < float(filters.get("side_ratio", 0.0))
                or top_ratio < float(filters.get("top_ratio", 0.0))
            )
        summary = report.setdefault(
            test_name,
            {
                "regions": {},
                "process_noise_filter": bool(filters.get("run_process_noise_filter")),
                "filtered_defects": 0,
                "histogram_remap": bool(sensitivity.get("histogram_remap", True)),
                "autosens_mode": autosens_mode,
                "post_filter": sensitivity.get("post_filter", "None"),
                "dark_defect_factor": float(sensitivity.get("dark_defect_factor", 1.0)),
                "rta": deepcopy(sensitivity.get("runtime_alignment") or {}),
            },
        )
        region_algorithms = summary["regions"].setdefault(region_name, [])
        region_algorithms.extend(name for name in active_algorithms if name not in region_algorithms)
        if filtered:
            summary["filtered_defects"] += 1
            continue
        kept.append(defect)
    return kept, report


def scan_progress(progress, count):
    """Map the post-loading part of a wafer run onto individual test passes."""
    if progress < 16 or count <= 1:
        return 0, progress
    elapsed = (progress - 16) * count
    index = min(count - 1, elapsed // 84)
    return index, min(100, 16 + elapsed - index * 84)


def _matches_classifier_branch(value, branch):
    for label in str(branch).split(","):
        label = label.strip()
        if label.casefold() == str(value).casefold():
            return True
        if isinstance(value, (int, float)):
            interval = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)", label)
            if interval and float(interval[1]) <= value <= float(interval[2]):
                return True
    return False


def _classifier_output(branches, defect):
    """Follow the simulator's attribute tree to one output, skipping unsupported splits."""
    roots = branches.get(None)
    if not roots:
        return {}
    node = roots[0]
    for _ in range(len(branches) + 1):  # Bound traversal even for a cyclic imported tree.
        children = branches.get(node.get("id"))
        if not children:
            return node
        attribute = str(node.get("name", "")).lower().replace(" ", "_")
        value = defect.get(attribute) if attribute != "rough_code" else defect.get("roughbin")
        node = next((n for n in children if _matches_classifier_branch(value, n.get("branch", ""))), None)
        if node is None:
            break
    return {}


def _apply_inspection_classifiers(defects, tests):
    execution = []
    pipelines = {}
    feature_file = ""
    for test in tests:
        name = test.get("name", "Test 1")
        nef = test.get("nef") or {}
        chain = (nef.get("classifiers") or []) if test.get("run_nef") else []
        direct = test.get("ido_classifier") if test.get("run_ido") else None
        if test.get("run_ido") and test.get("save_feature_vectors"):
            feature_file = "FeatureVectors.bin"
        stages = []
        for source, items in (("Sequential NEF", chain), ("iDO", [direct] if direct else [])):
            report = []
            for item in items:
                if not item.get("enabled", True):
                    continue
                filtering = source != "iDO" and item.get("st_nef", item.get("type", "ST-NEF") == "ST-NEF")
                stats = {
                    "name": item.get("name", ""),
                    "type": "ST-NEF" if filtering else "iDO",
                    "st_nef": filtering,
                    "feature_vector_version": item.get("feature_vector_version", ""),
                    "keep_nuisance_defects": bool(item.get("keep_nuisance_defects", nef.get("keep_nuisance_defects"))),
                    "processed": 0,
                    "nuisance": 0,
                }
                branches = {}
                for node in item.get("decision_tree") or []:
                    branches.setdefault(node.get("parent_id"), []).append(node)
                stages.append((item, stats, branches))
                report.append(stats)
            if report:
                execution.append({
                    "test": name, "source": source, "classifiers": report,
                    "keep_nuisance_defects": source == "iDO" or any(
                        s["st_nef"] and s["keep_nuisance_defects"] for s in report
                    ),
                })
        pipelines[name] = stages

    kept = []
    for defect in defects:
        save = True
        for classifier, stats, branches in pipelines.get(defect.get("test"), ()):
            stats["processed"] += 1
            output = _classifier_output(branches, defect)
            if stats["st_nef"]:
                # Older recipes without a tree use the default Polarity split.
                nuisance = output.get("nuisance") if branches else defect.get("polarity") == "Dark"
                if not nuisance or not classifier.get("apply_nuisance", True):
                    continue
                stats["nuisance"] += 1
                save = stats["keep_nuisance_defects"]
                defect.pop("ido_rough_code", None)
                defect.pop("ido_rough_group", None)
                defect.update(nuisance=True, nuisance_classifier=stats["name"], classification_source="ST-NEF")
                break
            identifier = defect.get("scan_defect_id", defect.get("id", 0))
            code = output.get("rough_code", classifier.get("rough_code"))
            defect["ido_rough_code"] = str(code) if code not in (None, "") else f"R{1 + identifier % 8}"
            defect["ido_rough_group"] = classifier.get("rough_group") or f"G{1 + identifier % 4}"
            defect["classification_source"] = "iDO"
        if save:
            # Review and KLARF use the numeric Rough Code. Commit only the
            # final bin, after later filters have had a chance to reject it.
            if defect.get("classification_source") == "iDO":
                numeric = re.fullmatch(r"[Rr]?(\d+)", defect["ido_rough_code"].strip())
                if numeric:
                    defect["roughbin"] = int(numeric[1])
            kept.append(defect)
    return kept, execution, len(defects) - len(kept), feature_file


def _remap_cag_result(result, recipe, selected_tests):
    """Split the completed lot by device, leaving scan geometry and the source recipe intact."""
    assignment = result["wpp_execution"]["cag_assignment"]
    if not assignment or result["status"] != "Complete":
        return
    if not any(op.get("enabled") and op.get("name") == "Defect Limits"
               and (op.get("parameters") or {}).get("remap_cag_to_test_id")
               for op in recipe["wafer_post_processing"]["operations"]):
        return
    if not cag_mapping_enabled(recipe.get("_inspection_config"), recipe.get("_config_path")):
        return

    # Include devices with zero detections. Several groups can belong to one device.
    originals = dict(zip(result["selected_tests"], selected_tests))
    overrides = assignment["mapping"]
    sources = {}
    groups = {}
    for source, test in originals.items():
        for group in (test.get("care_areas") or {}).get("groups") or []:
            if (not group.get("enabled", True) or excluded_group(group)
                    or "Page Break" in group.get("kind", "")):
                continue
            code = _cag_test_id(overrides.get(group.get("name"), group.get("cag_code")))
            if code is not None:
                sources.setdefault(code, source)
                groups.setdefault(code, []).append(dict(group, cag_code=code))

    counts = Counter()
    remapped = 0
    for defect in result["defects"]:
        source = defect["test"]
        code = _cag_test_id(defect.get("cag_code"))
        if code is not None and source in originals:
            sources.setdefault(code, source)
            defect.update(source_test=source, test_id=code, test=f"Test {code}")
            remapped += 1
        counts[defect["test"]] += 1
    if not sources:
        return

    devices = {f"Test {code}": code for code in sorted(sources)}
    # Unassigned defects (for example imported data with code 0) retain their scan.
    names = list(devices) + [name for name in counts if name not in devices]
    share = float(result["area"]) / len(names)
    lot_tests = []
    source_by_name = {name: sources.get(devices.get(name), name) for name in names}
    for container, keys in (
        (result, ("test_orientations", "collection_optics", "ctd_reference")),
        (result["inspection_geometry"], ("test_layouts", "layers")),
    ):
        for key in keys:
            if key in container:
                values = container[key]
                container[key] = {name: values[source] for name, source in source_by_name.items()
                                  if source in values}
    for name, source in source_by_name.items():
        code = devices.get(name)
        test = dict(originals.get(source, {}), name=name, area_cm2=share)
        if code is not None:
            test.update(test_id=code, source_test=source)
            if code in groups:
                test["care_areas"] = dict(test["care_areas"], groups=groups[code])
        lot_tests.append(test)

    # Private runtime keys include previous lots and machine preferences.
    snapshot = {k: v for k, v in recipe.items() if not k.startswith("_") and k != "tests"}
    result.update(
        recipe=deepcopy(dict(snapshot, tests=lot_tests)),
        selected_tests=names, test_names=names.copy(), tests=len(names),
        test_defects=[counts[name] for name in names], test_areas=[share] * len(names),
    )
    assignment.update(remapped_count=remapped, test_ids=sorted(sources))
    result["run_log"].append({
        "time": _now(), "level": "Info",
        "message": f"CAG Code Assignment remapped {remapped} defects to {len(devices)} device test IDs.",
    })


def _nanopoint_sites(sites, reference_die, grid, simulated_cells, rng):
    for site in sites:
        if "observations" in site:
            observations = site["observations"]
        elif simulated_cells is None:
            observations = [{"die": reference_die}]
        else:
            # Synthetic wafer with no acquired images, one event per measured residual.
            if simulated_cells:
                yield site, rng.choice(simulated_cells)
            continue
        for observation in observations:
            dx, dy = observation["die"]
            col, row = grid.origin[0] + dx, grid.origin[1] - dy
            if grid.eligible(col, row) and grid.mode(col, row) != "Do Not Inspect":
                yield dict(site, **observation), (col, row)


def _nanopoint_detections(test, layout, rng, *, execution=None, hot_scan=False):
    """Project reference-die hot spots onto the simulated wafer, without segmentation."""
    state = test["nano_point_templates"]
    run = state.get("tbi_run_recipe")
    if state.get("tbi_poi_search_recipe") and not run:
        return
    # Older recipes only have the editor state. Compiled recipes carry their own
    # template patterns, locations and stable IDs, even when source files are offline.
    settings = run or state
    algorithm = settings.get("detection_algorithm") or {}
    multiplier = state.get("noise_multiplier", algorithm.get("noise_multiplier", 3))
    sensitivity = (test.get("sensitivity") or {}).get("nanopoint") or {}
    if sensitivity and multiplier == algorithm.get("noise_multiplier"):
        multiplier = sensitivity["noise_multiplier"]
    grid = InspectionGrid(test.get("sample_plan") or {}, layout)
    simulated = settings.get("simulated", not (state.get("die_image_paths") or state.get("die_image_path")))
    simulated_cells = list(grid.cells(inspected=True)) if simulated else None
    reference_die = settings.get("reference_die", (0, 0))
    groups = {(g.get("cag_id") if run else g["npi_template"]): g
              for g in (test.get("care_areas") or {}).get("groups", [])
              if g.get("npi_template")}
    editor = {t.get("target_id"): t for t in state.get("templates") or []}
    for index, template in enumerate(settings.get("templates") or [], 1):
        target_id = template.get("target_id", index)
        current = editor.get(target_id)
        if not template.get("search", True):
            continue
        name = template.get("name") or f"Target {index}"
        variants = list(template.get("template_ids") or ["Original", *template.get("flips", [])])
        group = groups.get(template["cag_id"] if run else name, {})
        if not group.get("enabled", True) or group.get("requires_rescan") or excluded_group(group):
            continue
        if template.get("group_created") and not group:
            continue
        region_multiplier = float(template.get("noise_multiplier", multiplier))
        applied = .1 if hot_scan else region_multiplier
        group_name = group.get("name") or template.get("linked_care_area") or "NPI"
        if execution is not None:
            execution["regions"].append(dict(target_id=target_id, name=name, group=group_name,
                                             multiplier=region_multiplier, applied=applied))
            for variant in variants:
                label = name if variant == "Original" else f"{name} ({variant} Flip)"
                execution["counts"].setdefault(label, 0)
        if run and current and current.get("poi_sites") == []:
            continue
        sites = template.get("poi_sites")
        if sites is None and not run:
            # Legacy recipes stored a completed search and scores but no site geometry.
            sites = [dict(variant=v, area=[0, 0, 1, 1], score=template.get("confidence", 0),
                          signal=180, noise=0, pixel=None) for v in variants]
        elif not sites:
            continue
        for site, (col, row) in _nanopoint_sites(sites, reference_die, grid, simulated_cells, rng):
            variant = site["variant"]
            limit = applied * site["noise"]
            if (variant not in variants or site["score"] < template.get("search_threshold", .75)
                    or site["signal"] <= limit):
                continue
            u, v, w, h = site["area"]
            left, top = grid.corner(col, row)
            dx, dy = grid.indices(col, row)
            threshold = group.get("threshold") or group_name
            yield {
                "x": (left + (u + w / 2) * grid.width) / grid.radius,
                "y": -(top + (v + h / 2) * grid.height) / grid.radius,
                "die_x": dx, "die_y": dy, "test": test.get("name", "Test 1"),
                "class_code": int(template.get("class_code", 0)),
                "size_um": round(float(settings.get("mca_size", 5)) / 10, 3),
                "signal": site["signal"], "roughbin": 0, "cluster_id": 0,
                "region_id": threshold, "threshold_region": threshold,
                "care_area_group": group_name, "cag_code": group.get("cag_code", 0),
                "channel": 1, "polarity": "Bright", "die_type": "Primary",
                "adder": True, "repeater": False, "venn_id": 0, "image_kind": 0,
                "has_patch_image": bool(template.get("has_patch_images", True)),
                "has_sem_image": bool(template.get("has_sem_image")),
                "has_manual_image": False, "marked": False, "reviewed": False,
                "detection_source": "NanoPoint Image Template",
                "npi_test": test.get("name", "Test 1"), "npi_noise_multiplier": applied,
                "npi_target_id": target_id, "npi_cag_id": template.get("cag_id", target_id),
                "npi_template_id": site.get("template_id") or str(target_id),
                "npi_variant": variant, "npi_poi_pixel": site.get("poi_pixel"),
                "npi_template": name if variant == "Original" else f"{name} ({variant} Flip)",
                "npi_confidence": site["score"], "npi_pixel": site["pixel"],
                "npi_noise": site["noise"], "npi_detection_threshold": limit,
            }


def _apply_active_focus(scans, tests, layouts, defects):
    """Resolve focus regions on each die without treating them as inspection masks."""
    active = {}
    for scan, test in zip(scans, tests):
        light = test.get("light_training") or {}
        regions = light.get("active_regions")
        if test.get("focus_mode") != "Active Die" or not light.get("active_regions_enabled") or not regions:
            continue
        name = scan["test"]
        scan["active_regions"] = deepcopy(regions)
        scan["active_reference_die"] = list(light.get("active_reference_die") or [0, 0])
        wafer = (test.get("care_areas") or {}).get("coordinate_space") == "wafer"
        active[name] = (regions, None if wafer else InspectionGrid(test.get("sample_plan") or {}, layouts[name]))
    if not active:
        return
    for defect in defects:
        if defect["test"] not in active:
            continue
        regions, grid = active[defect["test"]]
        x, y = defect["x"], defect["y"]
        if grid is None:
            u, v = (1 + x) / 2, (1 - y) / 2
        else:
            _, _, u, v = grid.recipe_position(x, y)
        matches = [i for i, (left, top, width, height) in enumerate(regions, 1)
                   if left <= u < left + width and top <= v < top + height]
        if matches:
            defect["active_region_ids"] = matches


def generate_inspection_result(recipe: dict, setup: dict, *, repeat_index=1, status="Complete", progress=None) -> dict:
    seed_text = "|".join(
        [
            str(recipe.get("id", "")),
            str(setup.get("lot_id", "")),
            str(setup.get("wafer_id", "")),
            str(repeat_index),
        ]
    )
    requested = set(setup.get("selected_tests", _test_names(recipe)))
    tests = [name for name in _test_names(recipe) if name in requested]
    selected_test_states = _selected_test_states(recipe, tests)
    test_numbers = {test.get("name", f"Test {i}"): i for i, test in enumerate(recipe.get("tests", []), 1)}
    test_orientations = {
        name: test.get(
            "orientation",
            (recipe.get("wafer_properties") or {}).get(
                "orientation", "Down (180 deg.)"
            ),
        )
        for name, test in zip(tests, selected_test_states)
    }
    bandwidth_tests = {
        name for name, test in zip(tests, selected_test_states)
        if (test.get("sensitivity") or {}).get("vnc", {}).get("mode") == "Collect Bandwidth"
    }
    collecting_bandwidth = bool(bandwidth_tests)
    scans = []
    defects = []
    class_codes = [0, 1, 2, 10, 20, 30]
    test_layouts = {
        name: inspection_layout(recipe_for_test(recipe, test))
        for name, test in zip(tests, selected_test_states)
    }
    layout = next(iter(test_layouts.values()), inspection_layout(recipe))
    # Preview the swept part of each test only. Use the same deterministic sites
    # and IDs as the finished wafer so later snapshots include earlier detections.
    fractions = {}
    if progress is not None and status == "Running":
        scan, local = scan_progress(progress, len(tests))
        for i, name in enumerate(tests):
            fractions[name] = (1. if i < scan else 0. if i > scan else
                               max(0., min(1., (local-16) / 72)))
    geometry = inspection_geometry(layout, selected_test_states)
    if recipe.get("orientation_setups") and geometry:
        geometry["test_layouts"] = {
            name: inspection_geometry(state, []).get("layout", {})
            for name, state in test_layouts.items()
        }
    source_orientation = recipe.get("active_setup_orientation")
    if source_orientation in (None, ""):
        source_orientation = recipe.get("wafer_orientation", (recipe.get("wafer_properties") or {}).get(
            "orientation", "Down (180 deg.)"
        ))
    # Use the recipe slot, not the position in the lot's selection, for a repeatable scan.
    for test_name in tests:
        number = test_numbers[test_name]
        scan_key = seed_text if number == 1 else f"{seed_text}|test:{number}"
        seed = int(hashlib.sha256(scan_key.encode("utf-8")).hexdigest()[:16], 16)
        rng = random.Random(seed)
        defect_count = 10000 if setup.get("osts_data") else 56 + seed % 95
        if test_name in bandwidth_tests:
            defect_count = 0
        scans.append({
            "test": test_name, "test_number": number,
            "orientation": test_orientations[test_name],
            "candidate_count": defect_count,
            "collect_bandwidth": test_name in bandwidth_tests,
        })
        include_edge = test_name in geometry.get("layers", {})
        for defect_id in range(1, defect_count + 1):
            radius = math.sqrt(rng.random()) * (1.0 if include_edge else 0.94)
            angle = rng.random() * math.tau
            x = radius * math.cos(angle)
            y = radius * math.sin(angle)
            size = round(rng.uniform(0.08, 8.5), 3)
            signal = round(rng.uniform(4.0, 260.0), 2)
            defects.append(
                {
                    "id": len(defects) + 1,
                    "scan_defect_id": defect_id,
                    "detection_source": "MDAT",
                    "x": round(x, 5),
                    "y": round(y, 5),
                    "die_x": int(round(x * 20)),
                    "die_y": int(round(y * 20)),
                    "test": test_name,
                    "test_orientation": test_orientations.get(
                        test_name, "Down (180 deg.)"
                    ),
                    "class_code": class_codes[rng.randrange(len(class_codes))],
                    "size_um": size,
                    "signal": signal,
                    "roughbin": rng.randrange(1, 9),
                    "cluster_id": defect_id // 4 if defect_id % 4 else 0,
                    "region_id": f"R{1 + (defect_id - 1) % 3}",
                    "channel": 1 + (defect_id - 1) % 3,
                    "polarity": "Bright" if defect_id % 2 else "Dark",
                    "die_type": "Secondary" if defect_id % 9 == 0 else "Primary",
                    "adder": defect_id % 5 != 0,
                    "repeater": defect_id % 11 == 0,
                    "threshold_region": f"T{1 + (defect_id - 1) % 2}",
                    "venn_id": defect_id % 4,
                    "image_kind": rng.randrange(4),
                    "has_patch_image": rng.random() > 0.15,
                    "has_sem_image": False,
                    "has_manual_image": False,
                    "marked": False,
                    "reviewed": False,
                }
            )
    next_id = max((item["id"] for item in defects), default=0) + 1
    nanopoint_execution = []
    hot_scan = bool(setup.get("np_hot_scan", (recipe.get("xp_offline") or {}).get("mode") == "Hot Scan"))
    for test in selected_test_states:
        if test.get("name") not in bandwidth_tests:
            state = test.get("nano_point_templates") or {}
            if not (
                state.get("valid", True)
                and state.get("images_grabbed")
                and state.get("poi_search_complete")
            ):
                continue
            test_name = test.get("name", "Test 1")
            execution = dict(test=test_name, counts={}, regions=[], hot_scan=hot_scan)
            counts = execution["counts"]
            rng = random.Random(f"{seed_text}|nanopoint:{test_name}")
            for defect in _nanopoint_detections(test, test_layouts.get(test_name, layout), rng,
                                                execution=execution, hot_scan=hot_scan):
                defect["id"] = next_id
                next_id += 1
                if test_name in fractions and (1 - defect["y"]) / 2 > fractions[test_name]:
                    continue
                defects.append(defect)
                display_name = defect["npi_template"]
                counts[display_name] = counts.get(display_name, 0) + 1
            if counts:
                nanopoint_execution.append(execution)
    if fractions:
        defects = [d for d in defects if d.get("npi_template") or (1 - d["y"]) / 2 <= fractions[d["test"]]]
    _apply_active_focus(scans, selected_test_states, test_layouts, defects)
    defects, classifier_execution, nef_filtered_count, feature_vector_file = _apply_inspection_classifiers(
        defects, selected_test_states
    )
    defects, sample_plan_execution = apply_sample_plans(
        defects,
        selected_test_states,
        layout,
        test_layouts=test_layouts,
        include_unreported=True,
    )
    defects, sensitivity_execution = apply_sensitivity_settings(
        defects, selected_test_states, test_layouts=test_layouts,
    )
    defects = [d for d in defects if d["sample_plan_mode"] != "Do Not Report"]
    for summary in sample_plan_execution.values():
        summary["reported_defects"] = 0
    for defect in defects:
        sample_plan_execution[defect.get("test", "Test 1")]["reported_defects"] += 1
    if layout.get("photo_rect"):
        from ...photo_wafer import die_rect
        grid = InspectionGrid({}, layout)
        for defect in defects:
            col, row, u, v = grid.recipe_position(defect["x"], defect["y"])
            dx, dy = grid.indices(col, row)
            defect.update(photo_rect=die_rect(dx, dy), photo_uv=[u, v])
    dbb = recipe.get("dbb") or {}
    dbb_enabled = bool(dbb.get("enabled") and dbb.get("registered"))
    dbb_execution = {"enabled": dbb_enabled, "processed": 0, "sampled": 0, "clips": 0}
    if dbb_enabled:
        bins = list(dbb.get("dbc_bins") or [])
        process_layers = list(dbb.get("process_layers") or [dbb.get("inspection_layer", "Design")])
        processed_count = 0
        skipped_count = 0
        for defect in defects:
            selected_bin = None
            identifier = int(defect.get("id", 0))
            defect["design_x_nm"] = round((float(defect.get("x", 0)) + 1.0) * 500000, 2)
            defect["design_y_nm"] = round((float(defect.get("y", 0)) + 1.0) * 500000, 2)
            defect["design_layer"] = process_layers[identifier % len(process_layers)] if process_layers else "Design"
            defect["floor_plan_id"] = 1 + identifier % 4
            if dbb.get("exclude_array_regions") and str(defect.get("region", "")).casefold() == "array":
                defect["dbb_global_bin"] = 0
                defect["dbb_skipped_reason"] = "Array Region"
                skipped_count += 1
                continue
            skip_attributes = bool(dbb.get("throughput_skip_attributes") and identifier % 10 == 0)
            if dbb.get("dci_enabled") and not skip_attributes:
                defect["dci"] = round((identifier * 17 % 101) / 100.0, 3)
                defect["dci_range"] = round(90 + identifier % 11, 2)
            if dbb.get("pci_enabled") and not skip_attributes:
                defect["pci"] = round((identifier * 29 % 101) / 100.0, 3)
                defect["line_complexity"] = 1 + identifier % 25
            if dbb.get("design_attributes_enabled") and not skip_attributes:
                defect["min_line_width_nm"] = 20 + identifier % 81
                defect["min_space_nm"] = 18 + identifier % 73
                defect["polygon_density"] = round((identifier * 11 % 100) / 100.0, 3)
                defect["pattern_granularity"] = round((identifier * 19 % 100) / 100.0, 3)
            if (dbb.get("pattern_density_1") or dbb.get("pattern_density_2")) and not skip_attributes:
                defect["pattern_density"] = round((identifier * 13 % 100) / 100.0, 3)
                defect["ebb_pattern_density"] = round((identifier * 23 % 100) / 100.0, 3)
            if (dbb.get("overlap_ratio_1") or dbb.get("overlap_ratio_2")) and not skip_attributes:
                defect["ebb_overlap_ratio"] = round((identifier * 31 % 100) / 100.0, 3)
            defect_area = float(defect.get("size_um", defect.get("size", defect.get("dsize", 0))) or 0)
            eligible_bins = [
                item for item in bins
                if not item.get("size_sieve_enabled")
                or float(item.get("minimum_area", 0)) < defect_area < float(item.get("maximum_area", 500000000))
            ]
            if dbb.get("dbc_enabled") and eligible_bins:
                selected_bin = eligible_bins[identifier % len(eligible_bins)]
                defect["dbc_bin"] = selected_bin.get("name", "DBC Bin")
                defect["dbc_class_code"] = selected_bin.get("class_code", 0)
                defect["dbc_nuisance"] = bool(selected_bin.get("nuisance"))
                if selected_bin.get("rough_bin_enabled"):
                    defect["rough_bin"] = selected_bin.get("rough_bin_code", 0)
            filter_out = False
            if dbb.get("dbg_filter_enabled"):
                attribute_name = {
                    "Pattern Density": "pattern_density",
                    "Defect Size": "size_um",
                    "DCI": "dci",
                    "PCI": "pci",
                }.get(dbb.get("dbg_filter_attribute"), "pattern_density")
                left = float(defect.get(attribute_name, defect_area if attribute_name == "size_um" else 0) or 0)
                right = float(dbb.get("dbg_filter_value", 0))
                operator = dbb.get("dbg_filter_operator", ">=")
                filter_out = {
                    ">=": left >= right, ">": left > right, "<=": left <= right,
                    "<": left < right, "==": left == right, "!=": left != right,
                }.get(operator, False)
            skip_scan_dbb = bool(dbb.get("throughput_skip_dbb") and identifier % 20 == 0)
            if dbb.get("dbg_enabled") and not filter_out and not skip_scan_dbb:
                group_count = max(1, min(int(dbb.get("dbg_stop_group_count", 1500)), 50))
                defect["dbg_group"] = 1 + identifier % group_count
                defect["dbg_type"] = "Systematic" if identifier % 4 == 0 else "Random"
                defect["dbg_similarity"] = round(70 + identifier % 31, 2)
                if dbb.get("supergrouping_enabled") and dbb.get("dbg_algorithm") == "DBG1":
                    defect["dbg_supergroup"] = 1 + identifier % max(1, group_count // 4)
            if filter_out:
                defect["dbg_filtered_out"] = True
            if skip_scan_dbb:
                defect["dbb_throughput_skipped"] = True
            if defect.get("dbc_bin") and selected_bin is not None:
                defect["dbb_global_bin"] = 2 if selected_bin.get("non_poi") else 1
            elif defect.get("dbg_group"):
                defect["dbb_global_bin"] = 3 if defect.get("dbg_type") == "Systematic" else 4
            else:
                defect["dbb_global_bin"] = 0
            processed_count += 1
        from ..design_based_binning.workspace import sample_dbb_defects

        sampled_ids = set(sample_dbb_defects(defects, dbb.get("sampling") or {}))
        for defect in defects:
            defect["dbb_sampled"] = defect.get("id") in sampled_ids
        clip_count = min(200, len(sampled_ids)) if dbb.get("transfer_clip_images") else 0
        dbb_execution = {
            "enabled": True,
            "rdf_file": dbb.get("rdf_file", ""),
            "inspection_layer": dbb.get("inspection_layer", ""),
            "processed": processed_count,
            "skipped": skipped_count,
            "sampled": len(sampled_ids),
            "clips": clip_count,
            "server": "Simulated",
        }
    resolved_wafer_id = repeated_wafer_id(
        setup,
        repeat_index,
        recipe.get("_inspection_config"),
        recipe.get("_config_path"),
    )
    defects, wpp_execution = apply_wafer_post_processing(
        defects,
        recipe,
        previous_results=recipe.get("_previous_results"),
        context={
            **setup,
            "wafer_id": resolved_wafer_id,
        },
    )
    sizing = recipe.get("sizing") if isinstance(recipe.get("sizing"), dict) else {}
    sizing_enabled = bool(sizing.get("sizing_enabled", False))
    sizing_data = sizing_enabled and bool(sizing.get("collect_sizing_data", False))
    sizing_factors = {
        "Small": 0.60, "Medium": 0.85, "Large": 0.50,
        "Tall": 1.90, "Dim": 1.40, "Planar": 1.00,
    }
    if isinstance(sizing.get("scale_factors"), dict):
        sizing_factors.update(sizing["scale_factors"])
    sizing_groups = ("Small", "Medium", "Large", "Tall", "Dim", "Planar")
    if sizing_enabled:
        for index, defect in enumerate(defects):
            raw_size = float(defect.get("size_um", 0.0))
            if _dim_signal(defect):
                group = "Dim"
            elif raw_size < 0.8:
                group = "Small"
            elif raw_size > 4.0:
                group = "Large"
            else:
                group = sizing_groups[index % len(sizing_groups)]
            computed = round(raw_size * max(0.001, float(sizing_factors.get(group, 1.0))), 4)
            defect["sizing_scale_group"] = group
            defect["computed_size_um"] = computed
            defect["size_um"] = computed
            defect["reference_size_um"] = float(defect.get("reference_size_um", 0.0))
            if sizing_data:
                defect["raw_size_um"] = raw_size
                defect["planarity"] = round((index % 10) / 10.0, 3)
                defect["aspect_ratio"] = round(1.0 + (index % 4) / 2.0, 3)
    counts_by_test = {}
    for item in defects:
        counts_by_test[item["test"]] = counts_by_test.get(item["test"], 0) + 1
    for scan in scans:
        scan["reported_count"] = counts_by_test.get(scan["test"], 0)
    started = _now()
    update_reported_counts(dict(defects=defects, nanopoint_execution=nanopoint_execution))
    collect = bool(setup.get("collect_sensitivity_data") or _recipe_collects_sensitivity(recipe, tests)
                   or (hot_scan and nanopoint_execution))
    result = {
        "id": uuid4().hex,
        "created": started,
        "completed": _now() if status == "Complete" else "",
        "lot_id": str(setup.get("lot_id", "")).strip(),
        "wafer_id": resolved_wafer_id,
        "scribe_id": str(setup.get("scribe_id", "")).strip(),
        "repeat_index": repeat_index,
        "slot": setup.get("slot", ""),
        "inspection": recipe.get("inspection", ""),
        "device": recipe.get("device", ""),
        "step": recipe.get("step", ""),
        "recipe_id": recipe.get("id", ""),
        "recipe_version": f"{recipe.get('software_version', UI_VERSION)}:{recipe.get('last_modified', '')}",
        "feature_vector_versions": {
            test.get("name", "Test 1"): test.get("feature_vector_version", "3.0A")
            for test in selected_test_states
        },
        "classifier_version_ids": [
            {
                "test": execution.get("test", ""),
                "name": classifier.get("name", ""),
                "type": classifier.get("type", ""),
                "feature_vector_version": (
                    classifier.get("feature_vector_version")
                    or next(
                        (
                            test.get("feature_vector_version", "3.0A")
                            for test in selected_test_states
                            if test.get("name", "Test 1") == execution.get("test", "")
                        ),
                        "3.0A",
                    )
                ),
            }
            for execution in classifier_execution
            for classifier in execution.get("classifiers", [])
        ],
        "path": str(setup.get("results_path") or "").strip()
        or (f"{RESULTS300_ROOT}\\{str(setup.get('lot_id', '')).strip()}" if str(setup.get("lot_id", "")).strip() else ""),
        "wafer_orientation": source_orientation,
        "test_orientations": test_orientations,
        "collection_optics": {
            test.get("name", f"Test {index}"): collection_optics(test)
            for index, test in enumerate(selected_test_states, 1)
        },
        "ctd_reference": {
            test.get("name", f"Test {index}"): scan_reference(test.get("inspection_optics"))
            for index, test in enumerate(selected_test_states, 1)
        },
        "die_height_um": (recipe.get("wafer_map") or {}).get("die_height_um", 0),
        "status": status,
        "selected_tests": tests,
        "scans": scans,
        "defect_count": len(defects),
        "defects": defects,
        "duration": "00:00:00",
        **lot_wafer_statistics(defects, tests, recipe),
        "classifier_execution": classifier_execution,
        "feature_vector_file": feature_vector_file,
        "nef_filtered_count": nef_filtered_count,
        "nanopoint_execution": nanopoint_execution,
        "sample_plan_execution": sample_plan_execution,
        "inspection_geometry": deepcopy(geometry),
        "sensitivity_execution": sensitivity_execution,
        "wpp_execution": wpp_execution,
        "dbb_execution": dbb_execution,
        "sizing_enabled": sizing_enabled,
        "sizing_data": sizing_data,
        "sizing_recipe": deepcopy(sizing) if sizing_enabled else {},
        "sensitivity_data": collect,
        "sensitivity_data_mode": (
            "OSTS" if setup.get("osts_data") else "Sensitivity Tuner Data"
            if collect
            else "Normal Scan"
        ),
        "sensitivity_data_tests": tests if collect else [],
        "jobdump_files": (
            [f"rec_1_strip_{strip}_Row_{row}.txt" for strip in range(2) for row in range(8)]
            if collecting_bandwidth
            else []
        ),
        "transfer": {
            "auto": bool(setup.get("auto_transfer")),
            "host": setup.get("transfer_host", ""),
            "share": setup.get("transfer_share", "ImpactDataTemp"),
            "tool_type": setup.get("transfer_tool_type", "9xxx"),
            "target_path": "\\".join(
                part.strip("\\/")
                for part in (
                    str(setup.get("transfer_host", "")),
                    str(setup.get("transfer_share", "ImpactDataTemp")),
                    str(setup.get("transfer_tool_type", "9xxx")),
                    str(recipe.get("device", "")),
                    str(recipe.get("step", "")),
                )
                if part.strip("\\/")
            ),
            "patches": bool(setup.get("transfer_patches")),
            "hi_res": bool(setup.get("transfer_hi_res")),
            "state": "Transferred" if setup.get("auto_transfer") and status == "Complete" else "Local",
        },
        "backup_lot_result": bool(setup.get("backup_lot_result")),
        "run_log": [
            {"time": started, "level": "Info", "message": "Inspection run started"},
            {"time": _now(), "level": "Info", "message": f"{len(tests)} inspection test(s) executed"},
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": f"Repeat {repeat_index} wafer ID is {resolved_wafer_id}",
                }]
                if bool(setup.get("repeat_test")) and int(setup.get("repeat_count") or 1) > 1
                else []
            ),
            *({"time": _now(), "level": "Info",
               "message": f"Scan {n}/{len(scans)} - {scan['test']} ({scan['orientation']})"}
              for n, scan in enumerate(scans, 1)),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": (
                        "NanoPoint Image Template search added "
                        f"{sum(sum(item['counts'].values()) for item in nanopoint_execution)} defect(s)"
                    ),
                }]
                if nanopoint_execution
                else []
            ),
            *({"time": _now(), "level": "Info",
               "message": f"{entry['test']} / {name} — NP detected {count}, reported {entry['reported_counts'][name]}"}
              for entry in nanopoint_execution for name, count in entry["counts"].items()),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": "VNC bandwidth collection completed for " + ", ".join(sorted(bandwidth_tests)) + ". JobDump files generated.",
                }]
                if collecting_bandwidth
                else []
            ),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": f"Feature vector data saved to {feature_vector_file}",
                }]
                if feature_vector_file
                else []
            ),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": f"NEF/iDO classifier processing completed; {nef_filtered_count} nuisance defects removed",
                }]
                if classifier_execution
                else []
            ),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": (
                        "Wafer Post Processing completed; "
                        f"{wpp_execution['klarf_transfer_count']} defects selected for KLARF transfer"
                    ),
                }]
                if (
                    wpp_execution["venn"]
                    or wpp_execution["clustering"]
                    or wpp_execution["dsa"]
                    or wpp_execution["repeater"]
                    or wpp_execution["cag_assignment"]
                    or wpp_execution["spatial_population"]
                    or wpp_execution["population_arbitration"]
                    or wpp_execution["sampling"]
                    or wpp_execution["excursion"]
                )
                else []
            ),
            *(
                [{
                    "time": _now(),
                    "level": "Info",
                    "message": "Wafer unload between repeat runs is enabled",
                }]
                if setup.get("repeat_test")
                and setup.get("unload_wafer_in_repeat_mode")
                else []
            ),
            {"time": _now(), "level": "Info", "message": f"Inspection {status.lower()}; {len(defects)} defects detected"},
        ],
    }
    settings = inspection_abort_settings(
        recipe.get("_inspection_config"),
        recipe.get("_config_path"),
    )
    result = apply_high_defect_abort(
        result,
        effective_wafer_defect_limit(recipe, settings["wafer_max_defect_count"]),
        swath_limit=settings["die_swath_defect_count_limit"] if settings["die_swath_limit_enabled"] else None,
        swath_time_limit=settings["die_swath_time_limit"] if settings["die_swath_limit_enabled"] else None,
    )
    _remap_cag_result(result, recipe, selected_test_states)
    return result


def default_job(recipe: dict) -> dict:
    setup = default_run_setup(recipe)
    return {
        "id": uuid4().hex,
        "created": _now(),
        "inspection": recipe.get("inspection", ""),
        "recipe_id": recipe.get("id", ""),
        "inspection_ids": [recipe.get("id", "")],
        "primary_inspection_id": recipe.get("id", ""),
        "device": recipe.get("device", ""),
        "step": recipe.get("step", ""),
        "material_id": "",
        "cassette": "Port 1",
        "slots": [1],
        "slot_order": "Bottom Up",
        "slot_plans": [],
        "setup": setup,
        "status": "Waiting for Material",
        "remote": False,
        "material_associated": False,
        "run_log": [],
    }


def job_execution_plan(job: dict, recipes: list[dict]) -> list[dict]:
    by_id = {recipe.get("id"): recipe for recipe in recipes if recipe.get("id")}
    requested = [item for item in job.get("inspection_ids", []) if item in by_id]
    if not requested and job.get("recipe_id") in by_id:
        requested = [job["recipe_id"]]
    primary = job.get("primary_inspection_id")
    order = ([primary] if primary in requested else []) + [item for item in requested if item != primary]
    plans = list(job.get("slot_plans") or [])
    if not plans:
        plans = [
            {
                "slot": slot,
                "wafer_id": "",
                "repeat_count": int(job.get("setup", {}).get("repeat_count", 1)),
                "inspection_ids": order,
                "tests": {},
            }
            for slot in job.get("slots", [])
        ]
    slot_order = job.get("slot_order", "Bottom Up")
    if not job.get("remote") and slot_order in ("Top Down", "Bottom Up"):
        plans.sort(key=lambda item: int(item.get("slot", 0)), reverse=slot_order == "Top Down")
    execution = []
    for plan in plans:
        selected = [item for item in plan.get("inspection_ids", order) if item in order]
        selected = [item for item in order if item in selected]
        for recipe_id in selected:
            recipe = by_id[recipe_id]
            tests = (plan.get("tests") or {}).get(recipe_id)
            assignments = (recipe.get("lot_plan") or {}).get("assignments") or {}
            if tests is None and assignments:
                slot = plan.get("slot", 0)
                tests = assignments.get(str(slot), assignments.get(slot, []))
            if tests is not None:
                tests = [name for name in _test_names(recipe) if name in tests]
                if not tests:
                    continue
            execution.append({
                "slot": int(plan.get("slot", 0)),
                "wafer_id": str(plan.get("wafer_id", "")),
                "repeat_count": max(1, int(plan.get("repeat_count", 1))),
                "recipe_id": recipe_id,
                "inspection": recipe.get("inspection", ""),
                "primary": recipe_id == primary,
                "selected_tests": list(tests or _test_names(recipe)),
                "lot_id": str((job.get("lot_ids") or {}).get(recipe_id, job.get("setup", {}).get("lot_id", ""))),
            })
    return execution

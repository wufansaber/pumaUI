from __future__ import annotations

from copy import deepcopy
import csv
import json
from io import StringIO
from math import isfinite
from pathlib import Path

from ..die_grid import region_type
from ..wafer_scale_profile import WSP_DEFAULTS
from .sdi_parameters import CHANNELS, MASKS, SDIParameterPanel, SDI_FUSION_NAMES, SegmentHeader
from .segment_map import (
    OWN, TYPES, SegmentMap, configure_sources, effective_channel, source_error, source_index,
    validate_segmentation_regions,
)
from ...qt_compat import (
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QEvent,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)


HLAT_DEFAULTS = {
    "Threshold": 6.0,
    "Noise": 1.0,
    "ABSMIN": 80.0,
    "Gradient": 0.2,
    "Color": 0.2,
}
ARRAY_MODE_DEFAULTS = {"Threshold": 6.0, "Noise": 0.5, "ABSMIN": 40.0}
ALGORITHM_PARAMETERS = {
    "HLAT": list(HLAT_DEFAULTS),
    "Secondary HLAT": list(HLAT_DEFAULTS),
    "FAST": ["Threshold"],
    "Secondary FAST": ["Threshold"],
    "AutoSens": [],
    "ArrayMode": list(ARRAY_MODE_DEFAULTS),
    "Secondary ArrayMode": list(ARRAY_MODE_DEFAULTS),
    "Secondary Wafer Scale Profile": list(WSP_DEFAULTS),
    "Wafer Scale Profile": list(WSP_DEFAULTS),
    "CF2": ["Threshold", "Noise"],
    "CF3": ["Threshold", "Noise"],
    "Secondary CF2": ["Threshold", "Noise"],
    "Secondary CF3": ["Threshold", "Noise"],
    "GAP Max Threshold": ["Max Threshold"],
    "GAP Local Noise Filter": ["Local Noise", "Suppression Threshold"],
}
GAP_FIELDS = {"Max Threshold": "GAP Max Threshold", "Local Noise": "GAP Local Noise Filter"}
ALGORITHM_GROUPS = {
    "Primary Test Parameters": [
        "HLAT",
        "FAST",
        "AutoSens",
        "ArrayMode",
        "Wafer Scale Profile",
    ],
    "Channel Fusion": ["CF2", "CF3"],
    "Secondary Test Parameters": [
        "Secondary HLAT",
        "Secondary FAST",
        "Secondary ArrayMode",
        "Secondary Wafer Scale Profile",
        "Secondary CF2",
        "Secondary CF3",
    ],
    "GAP": list(GAP_FIELDS.values()),
}
PARAMETER_OBJECTS = ("Sensitivity", "Seg0", "Seg1")
EXCLUSIVE_ALGORITHMS = {"HLAT", "FAST", "AutoSens"}
AUTOSENS_MODES = ("Production", "Engineering")
SECONDARY_ALGORITHMS = {
    "Secondary HLAT",
    "Secondary FAST",
    "Secondary ArrayMode",
    "Secondary Wafer Scale Profile",
    "Secondary CF2",
    "Secondary CF3",
}
PRIMARY_DETECTION = {"HLAT", "FAST", "AutoSens", "ArrayMode", "Wafer Scale Profile", "CF2", "CF3"}
POSTFILTERS = {"None", "Off", "Weak", "Medium", "Strong"}
HLAT_CF_DEFAULTS = {"Threshold": 2.0, "Noise": 0.5, "MinDiff": 80.0}
DECOUPLED_DEFAULTS = {"MinDiff": 80.0, "Gradient": 0.2, "Noise": 1.0, "Color": 0.2, "Postfilter": "Weak"}
DECOUPLED_KEYS = {"HLAT": "decoupled_cf", "Secondary HLAT": "secondary_decoupled_cf"}
FUSION_FLAVOR_NAMES = [
    "Channel 1 + Channel 2",
    "Channel 1 + Channel 3",
    "Channel 2 + Channel 3",
    "Channel 1 + Channel 2 + Channel 3",
]


def _fusion_base_algorithm(name: str) -> str:
    return name.removeprefix("Secondary ")


def region_flavors(state, region, algorithm):
    """Older parameter files supply one shared set of fusion defaults."""
    config = state["regions"][region]["algorithms"][algorithm]
    return config.get("flavors", state["fusion_flavors"][_fusion_base_algorithm(algorithm)])


def set_algorithm_run(config, enabled, channel=None):
    """A channel switch applies to its sensitivity and both segment switches."""
    for index, flags in enumerate(config["segment_run"]):
        if channel is None or channel == index:
            flags.update(dict.fromkeys(PARAMETER_OBJECTS, enabled))
    config["run"] = any(any(flags.values()) for flags in config["segment_run"])


def _default_sdi_mode() -> dict:
    return {
        "run_sdi": False,
        "run_cf_sdi": False,
        "channels": [
            {
                "segments": [
                    {"threshold": 200.0, "run": False},
                    {"threshold": 200.0, "run": False},
                ]
            }
            for _ in range(3)
        ],
        "fusion": {
            name: {
                "segments": [
                    {"threshold": 200.0, "enabled": False, "mask": "Ch" + name[2]}
                    for _ in range(2)
                ]
            }
            for name in SDI_FUSION_NAMES
        },
    }


def _algorithm_defaults(name: str) -> dict:
    values = {
        "Threshold": 45.0,
        "Noise": 1.0,
        "ABSMIN": 0.0,
        "Gradient": 0.0,
        "Color": 0.0,
        "Max Threshold": 1500.0,
        "Local Noise": 0.01,
        "Suppression Threshold": 0.0,
    }
    base = _fusion_base_algorithm(name)
    if base == "HLAT":
        values.update(HLAT_DEFAULTS)
    elif base == "ArrayMode":
        values.update(ARRAY_MODE_DEFAULTS)
    elif base == "Wafer Scale Profile":
        values.update(WSP_DEFAULTS)
    elif base == "FAST":
        values["Threshold"] = 6.0
    channels = [
        {parameter: values[parameter] for parameter in ALGORITHM_PARAMETERS[name]}
        for _ in range(3)
    ]
    run_by_default = name == "HLAT"
    return {
        "run": run_by_default,
        **({"fusion": HLAT_CF_DEFAULTS.copy(), "fusion_run": False} if base == "HLAT" else {}),
        "channels": channels,
        "segments": [
            {
                "Seg0": deepcopy(channel),
                "Seg1": deepcopy(channel),
            }
            for channel in channels
        ],
        "segment_run": [
            {"Sensitivity": run_by_default, "Seg0": run_by_default, "Seg1": run_by_default}
            for _ in range(3)
        ],
    }


def default_sensitivity_state(region_names=None) -> dict:
    names = list(region_names or ["Default"])
    sdi = {name: {key: _default_sdi_mode() for key in ("primary", "secondary")} for name in names}
    return {
        "regions": {
            name: {
                "algorithms": {
                    algorithm: _algorithm_defaults(algorithm)
                    for algorithm in ALGORITHM_PARAMETERS
                },
                "enable_remap": False,
                "single_die_inspection": sdi[name],
            }
            for name in names
        },
        "histogram_remap": True,
        "preconvolver": "None",
        "enhanced_secondary_die": False,
        "secondary_die_factor": 1.0,
        "variable_noise_control": False,
        "vnc": {
            "enabled": False,
            "mode": "Disabled",
            "regions": [],
            "max_bw": {},
        },
        "decouple_channel_fusion": False,
        **{key: {name: [DECOUPLED_DEFAULTS.copy() for _ in range(3)] for name in names}
           for key in DECOUPLED_KEYS.values()},
        "fusion_flavors": {
            algorithm: [
                {"name": name, "enabled": False, "threshold": 45.0}
                for name in FUSION_FLAVOR_NAMES
            ]
            for algorithm in ("CF2", "CF3")
        },
        "cib": [
            {"clip": 0.0, "offset": 0.0, "L0": 1450.0, "K": 1.0, "preconvolver": "None"}
            for _ in range(3)
        ],
        "autosens_mode": "Production",
        "win_image_data_collection": "OFF",
        "post_filter": "None",
        "dark_defect_factor": 1.0,
        "runtime_alignment": {
            "enable_new_rta": True,
            "max_y_init_shift": 0,
            "collect_vo_sensitive_data": 0,
        },
        "defect_filters": {
            "run_process_noise_filter": False,
            "intensity": 0.0,
            "side_ratio": 1.0,
            "top_ratio": 1.0,
        },
        # Compatibility for callers that edit the first region through the old API.
        "single_die_inspection": sdi[names[0]],
    }


def remap_sensitivity_region(parameters, old_name, new_name):
    """Keep per-region test settings together on threshold rename or removal."""
    sensitivity = parameters.get("sensitivity") or {}
    segmentation = parameters.get("segmentation") or {}
    vnc = sensitivity.get("vnc") or {}
    for owner, key in (
        (sensitivity, "regions"), (sensitivity, "decoupled_cf"), (sensitivity, "secondary_decoupled_cf"),
        (segmentation, "regions"), (vnc, "max_bw"), (vnc, "analysis"),
    ):
        settings = owner.get(key)
        if isinstance(settings, dict) and old_name in settings:
            # Preserve the region order used for inspection and navigation.
            owner[key] = {
                (new_name if name == old_name else name): values
                for name, values in settings.items()
                if name != new_name and (name != old_name or new_name is not None)
            }
    if sensitivity.get("regions"):
        _sync_first_sdi(sensitivity)
    if old_name in vnc.get("regions", []):
        vnc["regions"] = [
            new_name if name == old_name else name for name in vnc["regions"]
            if name != old_name or new_name is not None
        ]
        if not vnc["regions"]:
            vnc.update(enabled=False, mode="Disabled")
            sensitivity["variable_noise_control"] = False


def normalized_sensitivity_state(state: dict | None, region_names=None) -> dict:
    names = list(region_names or ["Default"])
    legacy_vnc = (
        bool(state.get("variable_noise_control", False))
        if isinstance(state, dict) and "vnc" not in state
        else None
    )
    result = default_sensitivity_state(names)
    if isinstance(state, dict):
        for key, value in state.items():
            if key != "regions":
                result[key] = deepcopy(value)
        for name, region in (state.get("regions") or {}).items():
            result["regions"][name] = deepcopy(region)
    for region in result["regions"].values():
        region.setdefault("enable_remap", False)
        algorithms = region.setdefault("algorithms", {})
        for algorithm in ALGORITHM_PARAMETERS:
            supplied = algorithms.get(algorithm)
            defaults_for_algorithm = _algorithm_defaults(algorithm)
            if not isinstance(supplied, dict):
                algorithms[algorithm] = defaults_for_algorithm
                continue
            channels = list(supplied.get("channels") or [])
            normalized_channels = []
            for channel_index in range(3):
                values = deepcopy(defaults_for_algorithm["channels"][channel_index])
                if channel_index < len(channels) and isinstance(channels[channel_index], dict):
                    values.update(channels[channel_index])
                normalized_channels.append(values)
            supplied_segments = list(supplied.get("segments") or [])
            supplied_segment_run = supplied.get("segment_run")
            if not isinstance(supplied_segment_run, list):
                supplied_segment_run = []
            normalized_segments = []
            for channel_index in range(3):
                stored_channel = (
                    supplied_segments[channel_index]
                    if channel_index < len(supplied_segments)
                    and isinstance(supplied_segments[channel_index], dict)
                    else {}
                )
                channel_segments = {}
                for segment_name in PARAMETER_OBJECTS[1:]:
                    values = deepcopy(normalized_channels[channel_index])
                    stored_values = stored_channel.get(segment_name, {})
                    if isinstance(stored_values, dict):
                        values.update(stored_values)
                    channel_segments[segment_name] = values
                normalized_segments.append(channel_segments)
            algorithms[algorithm] = {
                **defaults_for_algorithm,
                **deepcopy(supplied),
                "channels": normalized_channels,
                "segments": normalized_segments,
                "segment_run": [
                    {
                        **deepcopy(defaults_for_algorithm["segment_run"][channel_index]),
                        **(
                            supplied_segment_run[channel_index]
                            if channel_index < len(supplied_segment_run)
                            and isinstance(supplied_segment_run[channel_index], dict)
                            else {}
                        ),
                    }
                    for channel_index in range(3)
                ],
            }
            config = algorithms[algorithm]
            if algorithm in DECOUPLED_KEYS:
                fusion = supplied.get("fusion") or {}
                config["fusion"] = {key: fusion.get(key, value) for key, value in HLAT_CF_DEFAULTS.items()}
            if not config["run"] or not any(any(flags.values()) for flags in config["segment_run"]):
                # Legacy recipes sometimes set just the region switch.
                set_algorithm_run(config, bool(config["run"]))
    vnc = result.setdefault("vnc", {})
    if legacy_vnc is not None:
        vnc["enabled"] = legacy_vnc
        vnc["mode"] = "Apply" if legacy_vnc else "Disabled"
    vnc.setdefault("enabled", bool(result.get("variable_noise_control", False)))
    vnc.setdefault("mode", "Apply" if vnc["enabled"] else "Disabled")
    vnc.setdefault("regions", [])
    vnc.setdefault("max_bw", {})
    vnc.setdefault("analysis", {})
    vnc.setdefault("data_source", "")
    result["variable_noise_control"] = bool(vnc["enabled"])
    defaults = default_sensitivity_state(list(result["regions"]))
    # Older recipes shared the decoupled channels between primary and secondary HLAT.
    for key in DECOUPLED_KEYS.values():
        source = result.get(key) or {}
        if key == "secondary_decoupled_cf" and isinstance(state, dict) and key not in state:
            source = result["decoupled_cf"]
        result[key] = {}
        for name in result["regions"]:
            channels = list(source.get(name) or [])
            result[key][name] = []
            for index in range(3):
                item = channels[index] if index < len(channels) else {}
                values = DECOUPLED_DEFAULTS.copy()
                if isinstance(item, dict):
                    values.update(item)
                result[key][name].append(values)
    flavors = result.setdefault("fusion_flavors", {})
    for algorithm in ("CF2", "CF3"):
        stored = {
            item.get("name"): item
            for item in (flavors.get(algorithm) or [])
            if isinstance(item, dict) and item.get("name")
        }
        flavors[algorithm] = [
            {**deepcopy(item), **deepcopy(stored.get(item["name"], {}))}
            for item in defaults["fusion_flavors"][algorithm]
        ]
    cib = list(state.get("cib") or []) if isinstance(state, dict) else []
    while len(cib) < 3:
        cib.append({})
    result["cib"] = [
        {**deepcopy(defaults["cib"][index]), "preconvolver": result["preconvolver"],
         **(cib[index] if isinstance(cib[index], dict) else {})}
        for index in range(3)
    ]
    runtime_alignment = result.setdefault("runtime_alignment", {})
    runtime_alignment.setdefault("enable_new_rta", True)
    runtime_alignment.setdefault("max_y_init_shift", 0)
    runtime_alignment.setdefault("collect_vo_sensitive_data", 0)
    result.setdefault("post_filter", "None")
    result.setdefault("dark_defect_factor", 1.0)
    # Older recipes have one test-wide SDI configuration. Clone it for each
    # existing region so that editing a region never mutates its neighbors.
    legacy = result.get("single_die_inspection") or {}
    supplied = state.get("regions") if isinstance(state, dict) else None
    old_format = not any("single_die_inspection" in region for region in (supplied or {}).values())
    for region in result["regions"].values():
        region["single_die_inspection"] = _normalize_sdi(
            legacy if old_format else region.get("single_die_inspection") or {})
    _sync_first_sdi(result)
    return result


def _sync_first_sdi(state):
    first = next(iter(state["regions"].values()))
    if "single_die_inspection" in first:
        state["single_die_inspection"] = first["single_die_inspection"]


def _normalize_sdi(stored_sdi):
    normalized_sdi = {}
    for mode_name in ("primary", "secondary"):
        default_mode = _default_sdi_mode()
        supplied_mode = stored_sdi.get(mode_name, {})
        mode = deepcopy(default_mode)
        if isinstance(supplied_mode, dict):
            mode["run_sdi"] = bool(supplied_mode.get("run_sdi", mode["run_sdi"]))
            mode["run_cf_sdi"] = bool(supplied_mode.get("run_cf_sdi", mode["run_cf_sdi"]))
            for channel_index, supplied_channel in enumerate(supplied_mode.get("channels", [])[:3]):
                if not isinstance(supplied_channel, dict):
                    continue
                for segment_index, supplied_segment in enumerate(supplied_channel.get("segments", [])[:2]):
                    if isinstance(supplied_segment, dict):
                        mode["channels"][channel_index]["segments"][segment_index].update(
                            deepcopy(supplied_segment)
                        )
            for flavor_name, supplied_flavor in (supplied_mode.get("fusion") or {}).items():
                if flavor_name not in mode["fusion"] or not isinstance(supplied_flavor, dict):
                    continue
                for segment_index, supplied_segment in enumerate(supplied_flavor.get("segments", [])[:2]):
                    if isinstance(supplied_segment, dict):
                        mode["fusion"][flavor_name]["segments"][segment_index].update(
                            deepcopy(supplied_segment)
                        )
        normalized_sdi[mode_name] = mode
    return normalized_sdi


def serialize_sensitivity_state(state):
    names = list((state or {}).get("regions", {})) or None
    return json.dumps(normalized_sensitivity_state(state, names), indent=2, sort_keys=True)


def parse_sensitivity_state(text, region_names=None):
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid Sensitivity parameter file") from exc
    if not isinstance(parsed, dict):
        raise ValueError("invalid Sensitivity parameter file")
    result = normalized_sensitivity_state(parsed, region_names or list(parsed.get("regions", {})) or None)
    errors = validate_sensitivity(result)
    if errors:
        raise ValueError("; ".join(errors))
    return result


def analyze_bandwidth_csv(text, region_names):
    rows = list(csv.DictReader(StringIO(text)))
    report = {}
    for region_index, region_name in enumerate(list(region_names)[:2]):
        channels = []
        for channel in range(1, 4):
            key = f"BW{channel}_{region_index}"
            values = []
            for row in rows:
                try:
                    value = float(row.get(key, -1))
                except (TypeError, ValueError):
                    continue
                if isfinite(value) and value >= 0:
                    values.append(value)
            values.sort()
            recommended = values[min(len(values) - 1, round((len(values) - 1) * 0.9))] if values else 100.0
            channels.append(
                {
                    "samples": len(values),
                    "minimum": min(values) if values else None,
                    "maximum": max(values) if values else None,
                    "recommended_max_bw": recommended,
                }
            )
        report[region_name] = channels
    return report


def _preprocessing_settings(state):
    return (state["histogram_remap"], state["preconvolver"], state["cib"], state["vnc"],
            {name: bool(region.get("enable_remap")) for name, region in state["regions"].items()})


def validate_sensitivity(state: dict, region_types=None) -> list[str]:
    state = normalized_sensitivity_state(state, list((state or {}).get("regions", {})) or None)
    errors = []
    all_active = {
        name
        for region in state["regions"].values()
        for name, config in region["algorithms"].items()
        if config.get("run") or config.get("fusion_run")
    }
    if state["autosens_mode"] not in AUTOSENS_MODES:
        errors.append("AutoSens mode must be Production or Engineering")
    for region_name, region in state.get("regions", {}).items():
        active = [
            name for name, config in region.get("algorithms", {}).items()
            if config.get("run") or config.get("fusion_run")
        ]
        # AutoSens and WSP can be restricted to a subset of the test's regions.
        if not active and all_active.isdisjoint({"AutoSens", "Wafer Scale Profile"}):
            errors.append(f"{region_name}: no sensitivity algorithm is enabled")
        prefix = f"{region_name}: " if len(state["regions"]) > 1 else ""
        if "GAP Max Threshold" in active and {"HLAT", "FAST", "ArrayMode", "Wafer Scale Profile"}.isdisjoint(active):
            errors.append(prefix + "GAP Max Threshold requires HLAT, FAST, ArrayMode, or Wafer Scale Profile")
        if "GAP Local Noise Filter" in active and not {"HLAT", "FAST", "CF2"}.intersection(active):
            errors.append(prefix + "GAP Local Noise Filter requires HLAT, FAST, or CF2")
        if region.get("enable_remap") and (region_types or {}).get(region_name, region.get("region_type")) == "Array":
            errors.append(f"{region_name}: Projection Remap is only available for Logic regions")
        for algorithm in ("CF2", "CF3", "Secondary CF2", "Secondary CF3"):
            flavors = region_flavors(state, region_name, algorithm)
            try:
                thresholds = [float(item["threshold"]) for item in flavors]
                valid = ([item["name"] for item in flavors] == FUSION_FLAVOR_NAMES
                         and all(isfinite(t) and t >= 0 for t in thresholds)
                         and all(isinstance(item["enabled"], bool) for item in flavors))
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid:
                errors.append(f"{region_name}: invalid {algorithm} flavor thresholds")
            elif algorithm in active and not any(item["enabled"] for item in flavors):
                errors.append(f"{prefix}{algorithm} requires at least one Channel Fusion Flavor")
    if len(EXCLUSIVE_ALGORITHMS.intersection(all_active)) > 1 or (
        "AutoSens" in all_active and {"Secondary HLAT", "Secondary FAST"}.intersection(all_active)
    ):
        errors.append("HLAT, FAST, and AutoSens cannot run in the same test")
    for region_name, region in state["regions"].items():
        for algorithm, config in region["algorithms"].items():
            expected = ALGORITHM_PARAMETERS[algorithm]
            parameter_sets = [
                (channel_index, "Sensitivity", values)
                for channel_index, values in enumerate(config.get("channels", []), start=1)
            ]
            for channel_index, segments in enumerate(config.get("segments", []), start=1):
                for segment_name in PARAMETER_OBJECTS[1:]:
                    parameter_sets.append(
                        (channel_index, segment_name, segments.get(segment_name, {}))
                    )
            for channel_index, object_name, values in parameter_sets:
                for parameter in expected:
                    try:
                        value = float(values.get(parameter, 0))
                    except (TypeError, ValueError):
                        errors.append(
                            f"{region_name}, {algorithm}, channel {channel_index}, "
                            f"{object_name}: {parameter} must be numeric"
                        )
                        continue
                    if not isfinite(value) or value < 0:
                        errors.append(
                            f"{region_name}, {algorithm}, channel {channel_index}, "
                            f"{object_name}: {parameter} must be finite and nonnegative"
                        )
    if state.get("enhanced_secondary_die"):
        if not SECONDARY_ALGORITHMS.intersection(all_active):
            errors.append("Enhanced Secondary Die requires a Secondary algorithm")
    else:
        if SECONDARY_ALGORITHMS.intersection(all_active):
            errors.append("Secondary algorithms require Enhanced Secondary Die")
        try:
            factor = float(state["secondary_die_factor"])
        except (TypeError, ValueError):
            factor = 0
        if not 0.1 <= factor <= 10:
            errors.append("Secondary Die Factor must be between 0.1 and 10")
    if state.get("preconvolver") not in POSTFILTERS - {"Off"}:
        errors.append("Preconvolver must be None, Weak, Medium, or Strong")
    if state.get("decouple_channel_fusion") and not {
        "HLAT",
        "Secondary HLAT",
    }.intersection(all_active):
        errors.append("Decoupled Channel Fusion requires HLAT or Secondary HLAT")
    for channel_index, values in enumerate(state.get("cib", []), start=1):
        try:
            numeric = [
                float(values.get("clip", 0)),
                float(values.get("offset", 0)),
                float(values.get("L0", 0)),
                float(values.get("K", 0)),
            ]
        except (TypeError, ValueError):
            errors.append(f"Channel {channel_index}: CIB values must be numeric")
            continue
        if not all(isfinite(value) for value in numeric) or numeric[2] < 0 or numeric[3] <= 0:
            errors.append(f"Channel {channel_index}: CIB L0 must be nonnegative and K positive")
        if values.get("preconvolver") not in POSTFILTERS - {"Off"}:
            errors.append(f"Channel {channel_index}: invalid Preconvolver")
    vnc = state.get("vnc", {})
    if vnc.get("enabled"):
        regions = list(vnc.get("regions") or [])
        if not 1 <= len(regions) <= 2:
            errors.append("Variable Noise Control requires one or two regions")
        if any(name not in state["regions"] for name in regions):
            errors.append("Variable Noise Control contains an unknown region")
        for name in regions:
            values = vnc.get("max_bw", {}).get(name, [])
            if len(values) != 3 or any(not 0 < float(value) <= 10000 for value in values):
                errors.append(f"{name}: VNC MaxBW requires three values from 0 to 10000")
    for algorithm, key in DECOUPLED_KEYS.items():
        for name, region in state["regions"].items():
            fusion = region["algorithms"][algorithm]["fusion"]
            for index, values in enumerate([fusion, *state[key][name]]):
                label = f"{name}, {algorithm} CF" + (f", channel {index}" if index else "")
                if index and values.get("Postfilter") not in POSTFILTERS:
                    errors.append(f"{label}: invalid Channel Fusion Postfilter")
                fields = DECOUPLED_DEFAULTS if index else HLAT_CF_DEFAULTS
                for field in fields.keys() - {"Postfilter"}:
                    try:
                        value = float(values[field])
                    except (TypeError, ValueError):
                        value = -1
                    if not isfinite(value) or value < 0:
                        errors.append(f"{label}: {field} must be finite and nonnegative")
    runtime_alignment = state.get("runtime_alignment", {})
    if runtime_alignment.get("max_y_init_shift") not in (0, 1):
        errors.append("RTA+ MaxYInitShift must be 0 or 1")
    if state.get("post_filter") not in POSTFILTERS:
        errors.append("Invalid global Post Filter")
    for name, region in state["regions"].items():
        prefix = f"{name}: " if len(state["regions"]) > 1 else ""
        errors.extend(prefix + message for message in _sdi_errors(region["single_die_inspection"]))
    try:
        dark_factor = float(state.get("dark_defect_factor", 1.0))
    except (TypeError, ValueError):
        dark_factor = -1.0
    if not isfinite(dark_factor) or dark_factor <= 0:
        errors.append("Dark Defect Factor must be finite and greater than 0")
    return errors


def _sdi_errors(modes):
    errors = []
    for mode_name, mode in modes.items():
        label = "Primary SDI" if mode_name == "primary" else "Secondary SDI"
        direct_segments = [
            segment
            for channel in mode.get("channels", [])
            for segment in channel.get("segments", [])
        ]
        fusion_segments = [
            segment
            for flavor in mode.get("fusion", {}).values()
            for segment in flavor.get("segments", [])
        ]
        if mode.get("run_sdi") and not any(segment.get("run") for segment in direct_segments):
            errors.append(f"{label} requires at least one enabled Channel Segment")
        if mode.get("run_cf_sdi") and not any(segment.get("enabled") for segment in fusion_segments):
            errors.append(f"{label} Channel Fusion requires at least one enabled Flavor Segment")
        for segment in direct_segments + fusion_segments:
            try:
                threshold = float(segment.get("threshold", 0))
            except (TypeError, ValueError):
                threshold = -1.0
            if not isfinite(threshold) or threshold < 0:
                errors.append(f"{label} Threshold must be finite and nonnegative")
                break
        if any(segment.get("mask") not in MASKS for segment in fusion_segments):
            errors.append(f"{label} contains an invalid Segment Mask")
    return errors


class VariableNoiseControlDialog(QDialog):
    MODES = ["Disabled", "Collect Bandwidth", "Analyze Bandwidth", "Apply"]

    def __init__(self, state, region_names, parent=None):
        super().__init__(parent)
        self.original_state = deepcopy(state)
        self.result_state = None
        self.setWindowTitle("Variable Noise Control")
        self.resize(700, 420)
        root = QVBoxLayout(self)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("VNC Stage"))
        self.mode = QComboBox()
        self.mode.addItems(self.MODES)
        self.mode.setCurrentText(state.get("mode", "Disabled"))
        self.mode.currentTextChanged.connect(self._mode_changed)
        mode_row.addWidget(self.mode)
        mode_row.addStretch(1)
        root.addLayout(mode_row)
        root.addWidget(
            QLabel(
                "Select one or two regions. MaxBW is configured independently "
                "for all three channels."
            )
        )
        self.table = QTableWidget(len(region_names), 5)
        self.table.setHorizontalHeaderLabels(
            ["Use", "Region", "Channel 1 MaxBW", "Channel 2 MaxBW", "Channel 3 MaxBW"]
        )
        selected = set(state.get("regions") or [])
        max_bw = state.get("max_bw") or {}
        default_bw = 4000.0 if self.mode.currentText() == "Collect Bandwidth" else 100.0
        for row, name in enumerate(region_names):
            use = QTableWidgetItem("")
            use.setCheckState(Qt.Checked if name in selected else Qt.Unchecked)
            self.table.setItem(row, 0, use)
            self.table.setItem(row, 1, QTableWidgetItem(name))
            values = list(max_bw.get(name) or [default_bw] * 3)
            while len(values) < 3:
                values.append(default_bw)
            for channel in range(3):
                self.table.setItem(row, channel + 2, QTableWidgetItem(f"{float(values[channel]):g}"))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        root.addWidget(self.table, 1)
        analysis = QHBoxLayout()
        self.data_source = QLineEdit(state.get("data_source", ""))
        self.data_source.setReadOnly(True)
        self.data_source.setPlaceholderText("Image Packer data.csv")
        load_data = QPushButton("Load Image Packer data.csv")
        load_data.clicked.connect(self._load_bandwidth_data)
        analysis.addWidget(self.data_source, 1)
        analysis.addWidget(load_data)
        root.addLayout(analysis)
        controls = QHBoxLayout()
        controls.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        controls.addWidget(ok)
        controls.addWidget(cancel)
        root.addLayout(controls)

    def _mode_changed(self, mode):
        if mode != "Collect Bandwidth":
            return
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).checkState() == Qt.Checked:
                for column in range(2, 5):
                    self.table.item(row, column).setText("4000")

    def _load_bandwidth_data(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Image Packer Bandwidth Data", "", "CSV Files (*.csv);;All Files (*.*)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            names = [self.table.item(row, 1).text() for row in range(self.table.rowCount())]
            report = analyze_bandwidth_csv(text, names)
        except OSError as exc:
            QMessageBox.warning(self, "Bandwidth Analysis", str(exc))
            return
        self.original_state["analysis"] = report
        self.original_state["data_source"] = path
        self.data_source.setText(path)
        self.mode.setCurrentText("Analyze Bandwidth")
        for row, name in enumerate(names[:2]):
            channels = report.get(name, [])
            if any(item.get("samples", 0) for item in channels):
                self.table.item(row, 0).setCheckState(Qt.Checked)
                for channel, item in enumerate(channels):
                    self.table.item(row, channel + 2).setText(
                        f"{float(item['recommended_max_bw']):g}"
                    )

    def _finish(self):
        selected = []
        max_bw = {}
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).checkState() != Qt.Checked:
                continue
            name = self.table.item(row, 1).text()
            try:
                values = [
                    float(self.table.item(row, column).text())
                    for column in range(2, 5)
                ]
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(self, "Variable Noise Control", f"{name}: enter three MaxBW values.")
                return
            if any(not isfinite(value) or not 0 < value <= 10000 for value in values):
                QMessageBox.warning(
                    self,
                    "Variable Noise Control",
                    f"{name}: MaxBW values must be greater than 0 and no more than 10000.",
                )
                return
            selected.append(name)
            max_bw[name] = values
        enabled = self.mode.currentText() != "Disabled"
        if enabled and not 1 <= len(selected) <= 2:
            QMessageBox.warning(
                self,
                "Variable Noise Control",
                "Select one or two regions for Variable Noise Control.",
            )
            return
        self.result_state = {
            "enabled": enabled,
            "mode": self.mode.currentText(),
            "regions": selected if enabled else [],
            "max_bw": max_bw if enabled else {},
            "analysis": deepcopy(self.original_state.get("analysis", {})),
            "data_source": self.data_source.text().strip(),
        }
        self.accept()


class DecoupledChannelFusionDialog(QDialog):
    PARAMETERS = ["Noise", "Color", "Gradient", "MinDiff"]

    def __init__(self, state, region_names, parent=None):
        super().__init__(parent)
        self.result_state = None
        self.region_names = list(region_names)
        self.setWindowTitle("Decoupled Channel Fusion Parameters")
        self.resize(860, 520)
        root = QVBoxLayout(self)
        root.addWidget(
            QLabel(
                "Set independent Channel Fusion values for each region and channel. "
                "This option is valid only with HLAT or Secondary HLAT."
            )
        )
        headers = ["Region", "Channel"] + self.PARAMETERS + ["Postfilter"]
        self.table = QTableWidget(len(self.region_names) * 3, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        row = 0
        for region_name in self.region_names:
            channels = state.get(region_name) or []
            for channel_index in range(3):
                values = channels[channel_index] if channel_index < len(channels) else {}
                self.table.setItem(row, 0, QTableWidgetItem(region_name))
                self.table.setItem(row, 1, QTableWidgetItem(f"Channel {channel_index + 1}"))
                for column, parameter in enumerate(self.PARAMETERS, start=2):
                    self.table.setItem(
                        row,
                        column,
                        QTableWidgetItem(f"{float(values.get(parameter, 0)):g}"),
                    )
                postfilter = QComboBox()
                postfilter.addItems(["None", "Off", "Weak", "Medium", "Strong"])
                postfilter.setCurrentText(values.get("Postfilter", "None"))
                self.table.setCellWidget(row, len(headers) - 1, postfilter)
                row += 1
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        root.addWidget(self.table, 1)
        controls = QHBoxLayout()
        controls.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        controls.addWidget(ok)
        controls.addWidget(cancel)
        root.addLayout(controls)

    def _finish(self):
        result = {name: [] for name in self.region_names}
        for row in range(self.table.rowCount()):
            region_name = self.table.item(row, 0).text()
            try:
                values = {
                    parameter: float(self.table.item(row, column).text())
                    for column, parameter in enumerate(self.PARAMETERS, start=2)
                }
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(
                    self,
                    "Decoupled Channel Fusion",
                    f"{region_name}: all Channel Fusion values must be numeric.",
                )
                return
            if not all(isfinite(value) and value >= 0 for value in values.values()):
                QMessageBox.warning(
                    self,
                    "Decoupled Channel Fusion",
                    f"{region_name}: Channel Fusion values must be finite and nonnegative.",
                )
                return
            values["Postfilter"] = self.table.cellWidget(row, 6).currentText()
            result[region_name].append(values)
        self.result_state = result
        self.accept()


class CibParametersDialog(QDialog):
    PARAMETERS = ["clip", "offset", "L0", "K"]

    def __init__(self, channels, parent=None):
        super().__init__(parent)
        self.result_state = None
        self.setWindowTitle("CIB and Preconvolver Parameters")
        self.resize(720, 300)
        root = QVBoxLayout(self)
        self.table = QTableWidget(3, 6)
        self.table.setHorizontalHeaderLabels(
            ["Channel", "Clip", "Offset", "L0", "K", "Preconvolver"]
        )
        for row in range(3):
            values = channels[row]
            self.table.setItem(row, 0, QTableWidgetItem(f"Channel {row + 1}"))
            for column, parameter in enumerate(self.PARAMETERS, start=1):
                self.table.setItem(
                    row,
                    column,
                    QTableWidgetItem(f"{float(values.get(parameter, 0)):g}"),
                )
            preconvolver = QComboBox()
            preconvolver.addItems(["None", "Weak", "Medium", "Strong"])
            preconvolver.setCurrentText(values.get("preconvolver", "None"))
            self.table.setCellWidget(row, 5, preconvolver)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        root.addWidget(self.table)
        controls = QHBoxLayout()
        controls.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        controls.addWidget(ok)
        controls.addWidget(cancel)
        root.addLayout(controls)

    def _finish(self):
        result = []
        for row in range(3):
            try:
                values = {
                    parameter: float(self.table.item(row, column).text())
                    for column, parameter in enumerate(self.PARAMETERS, start=1)
                }
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(self, "CIB Parameters", "All CIB values must be numeric.")
                return
            if not all(isfinite(value) for value in values.values()):
                QMessageBox.warning(self, "CIB Parameters", "All CIB values must be finite.")
                return
            if values["L0"] < 0 or values["K"] <= 0:
                QMessageBox.warning(
                    self,
                    "CIB Parameters",
                    "L0 must be nonnegative and K must be positive.",
                )
                return
            values["preconvolver"] = self.table.cellWidget(row, 5).currentText()
            result.append(values)
        self.result_state = result
        self.accept()


class ChannelFusionFlavorDialog(QDialog):
    def __init__(self, state, algorithm, parent=None):
        super().__init__(parent)
        self.result_state = None
        self.setWindowTitle(f"{algorithm} Channel Fusion Flavors")
        self.resize(620, 320)
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Enable at least one flavor before running Channel Fusion."))
        self.table = QTableWidget(len(state), 3)
        self.table.setHorizontalHeaderLabels(["Enable", "Flavor", "Threshold"])
        for row, flavor in enumerate(state):
            enabled = QTableWidgetItem("")
            enabled.setCheckState(Qt.Checked if flavor.get("enabled") else Qt.Unchecked)
            self.table.setItem(row, 0, enabled)
            self.table.setItem(row, 1, QTableWidgetItem(flavor.get("name", "")))
            self.table.setItem(row, 2, QTableWidgetItem(f"{float(flavor.get('threshold', 45)):g}"))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        root.addWidget(self.table)
        controls = QHBoxLayout()
        controls.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        controls.addWidget(ok)
        controls.addWidget(cancel)
        root.addLayout(controls)

    def _finish(self):
        result = []
        for row in range(self.table.rowCount()):
            try:
                threshold = float(self.table.item(row, 2).text())
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(self, "Channel Fusion", "Flavor thresholds must be numeric.")
                return
            if not isfinite(threshold) or threshold < 0:
                QMessageBox.warning(
                    self,
                    "Channel Fusion",
                    "Flavor thresholds must be finite and nonnegative.",
                )
                return
            result.append(
                {
                    "name": self.table.item(row, 1).text(),
                    "enabled": self.table.item(row, 0).checkState() == Qt.Checked,
                    "threshold": threshold,
                }
            )
        self.result_state = result
        self.accept()


class AdvancedAlgorithmParametersDialog(QDialog):
    """Editable view of the advanced sensitivity parameter hierarchy."""

    FIELD_SPECS = [
        ("EventJobHdr", "EnableNewRTA", ("runtime_alignment", "enable_new_rta"), "bool"),
        ("EventJobHdr", "MaxYInitShift", ("runtime_alignment", "max_y_init_shift"), "int"),
        ("EventJobHdr", "CollectVOSensitiveData", ("runtime_alignment", "collect_vo_sensitive_data"), "flag"),
        ("EventJobHdr", "bEnableHistogramRemap", ("histogram_remap",), "bool"),
        ("PreProcessing", "PostFilter", ("post_filter",), "text"),
        ("Detection", "EnhancedSecondaryDie", ("enhanced_secondary_die",), "bool"),
        ("Detection", "SecondaryDieFactor", ("secondary_die_factor",), "float"),
        ("Detection", "DarkDefectFactor", ("dark_defect_factor",), "float"),
        ("DefectFilters", "RunProcessNoiseFilter", ("defect_filters", "run_process_noise_filter"), "bool"),
        ("DefectFilters", "Intensity", ("defect_filters", "intensity"), "float"),
        ("DefectFilters", "SideRatio", ("defect_filters", "side_ratio"), "float"),
        ("DefectFilters", "TopRatio", ("defect_filters", "top_ratio"), "float"),
    ]

    def __init__(self, state, parent=None, *, region_types=None):
        super().__init__(parent)
        region_names = list((state or {}).get("regions", {})) or None
        self.state = normalized_sensitivity_state(state, region_names)
        self.region_types = region_types or {}
        self.result_state = None
        self.setWindowTitle("Algorithm Parameters")
        self.resize(720, 560)
        root = QVBoxLayout(self)
        general = root
        self.fusion_panel = None
        if self.state["decouple_channel_fusion"]:
            from .fusion_parameters import FusionParameters
            self.resize(918, 624)
            tabs = QTabWidget()
            selected = parent.algorithm.currentText() if isinstance(parent, SensitivityDialog) else "HLAT"
            if selected != "Secondary HLAT" or not self.state["enhanced_secondary_die"]:
                selected = "HLAT"
            region = (parent.region_selector.currentText() if isinstance(parent, SensitivityDialog)
                      else next(iter(self.state["regions"])))
            self.fusion_panel = FusionParameters(self.state, selected, region)
            tabs.addTab(self.fusion_panel, "Channel Fusion")
            settings = QWidget()
            general = QVBoxLayout(settings)
            tabs.addTab(settings, "General")
            root.addWidget(tabs)
        path = QLabel(
            "Advanced setup requires PUMA Applications training. Double-click a value to edit it. "
            "Re-optimize detection after any preprocessing change."
        )
        path.setWordWrap(True)
        general.addWidget(path)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Parameter", "Value"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        general.addWidget(self.tree, 1)

        algorithm = QTreeWidgetItem(["Algorithm", ""])
        detection = QTreeWidgetItem(["DarkFieldDetectionParameters", ""])
        algorithm.addChild(detection)
        self.tree.addTopLevelItem(algorithm)
        sections = {}
        self.parameter_items = []
        fields = list(self.FIELD_SPECS)
        for index in range(3):
            for key, kind in (("L0", "float"), ("K", "float"), ("preconvolver", "text")):
                fields.append(("PreProcessing", f"Channel {index + 1} {key.capitalize() if kind == 'text' else key}",
                               ("cib", index, key), kind))
        for name in self.state["regions"]:
            fields.append(("PreProcessing", f"Projection Remap ({name})",
                           ("regions", name, "enable_remap"), "bool"))
        for section, label, value_path, value_type in fields:
            parent_item = sections.get(section)
            if parent_item is None:
                parent_item = QTreeWidgetItem([section, ""])
                detection.addChild(parent_item)
                sections[section] = parent_item
            value = self._read_path(value_path)
            if value_type == "bool":
                text = "1" if value else "0"
            elif value_type == "flag":
                text = "1" if int(value or 0) == 1 else "0"
            else:
                text = str(value)
            item = QTreeWidgetItem([label, text])
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            if value_path[0] == "regions" and self.region_types.get(value_path[1]) == "Array":
                item.setFlags(item.flags() & ~Qt.ItemIsEditable & ~Qt.ItemIsEnabled)
                item.setToolTip(0, "Projection Remap is available for Logic regions only.")
                item.setText(1, "0")
            item.setData(1, Qt.UserRole, (value_path, value_type))
            parent_item.addChild(item)
            self.parameter_items.append(item)
        self.tree.expandAll()

        note = QLabel(
            "CollectVOSensitiveData: 1 collects Sensitivity Tuner data for this test, 0 disables collection. "
            "Other boolean values use 0 or 1. PostFilter accepts None, Off, Weak, Medium, or Strong."
        )
        note.setWordWrap(True)
        general.addWidget(note)
        footer = QHBoxLayout()
        footer.addStretch(1)
        apply_button = QPushButton("OK")
        apply_button.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(apply_button)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _read_path(self, value_path):
        value = self.state
        for key in value_path:
            value = value[key]
        return value

    def _write_path(self, value_path, value):
        target = self.state
        for key in value_path[:-1]:
            target = target[key]
        target[value_path[-1]] = value

    def _finish(self):
        try:
            for item in self.parameter_items:
                value_path, value_type = item.data(1, Qt.UserRole)
                text = item.text(1).strip()
                if value_type == "bool":
                    if text.lower() not in {"0", "1", "false", "true", "off", "on"}:
                        raise ValueError(f"{item.text(0)} must be 0 or 1")
                    value = text.lower() in {"1", "true", "on"}
                elif value_type == "flag":
                    if text not in {"0", "1"}:
                        raise ValueError(
                            "CollectVOSensitiveData must be 1 to collect Sensitivity Tuner data or 0 to disable it"
                        )
                    value = int(text)
                elif value_type == "int":
                    value = int(text)
                elif value_type == "float":
                    value = float(text)
                else:
                    value = text
                self._write_path(value_path, value)
        except (TypeError, ValueError) as exc:
            QMessageBox.warning(self, "Algorithm Parameters", str(exc))
            return
        errors = validate_sensitivity(self.state, self.region_types)
        if errors:
            QMessageBox.warning(self, "Algorithm Parameters", "\n".join(errors))
            return
        self.result_state = deepcopy(self.state)
        self.accept()


class SensitivityDialog(QDialog):
    LATEST_FEATURE_VECTOR_VERSION = "3.0A"

    def __init__(
        self,
        state=None,
        region_names=None,
        parent=None,
        *,
        feature_vector_version="3.0A",
        segmentation_state=None,
        region_types=None,
        overview=False,
        regional=False,
    ):
        super().__init__(parent)
        self.state = normalized_sensitivity_state(state, region_names)
        self.initial_preprocessing = deepcopy(_preprocessing_settings(self.state))
        self.region_types = {name: (region_types or {}).get(name, region_type({"name": name, **region}))
                             for name, region in self.state["regions"].items()}
        self.result_state = None
        self.feature_vector_version = str(feature_vector_version or "")
        self.result_feature_vector_version = self.feature_vector_version
        self.segmentation_state = self._normalized_segmentation_state(
            segmentation_state, list(self.state["regions"])
        )
        self.result_segmentation_state = None
        self.segmentation_clipboard = None
        self.changed = False
        self.parameter_clipboard = None
        self.region_clipboard = None
        self._loading = False
        self._all_regions_selected = False
        self.setWindowTitle("Sensitivity Parameters")
        self.resize(1220, 760)
        self.setMinimumSize(1100, 680)
        self.setStyleSheet(
            "QDialog { background: #cfcbc2; font-family: Arial; font-size: 10px; }"
            "QPushButton { background: #e8e6dd; border: 1px solid #77736b; min-height: 27px; padding: 2px 8px; }"
            "QComboBox, QSpinBox, QDoubleSpinBox { min-height: 27px; }"
            "QTableWidget { background: #efefec; gridline-color: #aaa69d; }"
            "QHeaderView::section { background: #dad7cf; border: 1px solid #918d85; padding: 4px; }"
        )
        root = QVBoxLayout(self)
        selectors = QHBoxLayout()
        selectors.addWidget(QLabel("Algo"))
        self._overview_mode = overview
        self.algorithm = QComboBox()
        self.algorithm.addItems(self._available_algorithms())
        if overview:
            for name in ("AutoSens", "FAST", "HLAT", "ArrayMode", "Wafer Scale Profile"):
                if any(r["algorithms"][name]["run"] for r in self.state["regions"].values()):
                    self.algorithm.setCurrentText(name)
                    break
        self.algorithm.currentTextChanged.connect(self._populate)
        self.algorithm.setMinimumWidth(210)
        selectors.addWidget(self.algorithm)
        selectors.addWidget(QLabel("Channel"))
        self.channel = QComboBox()
        self.channel.addItems(["Channel 1", "Channel 2", "Channel 3"])
        self.channel.currentIndexChanged.connect(self._populate)
        self.channel.setMinimumWidth(150)
        selectors.addWidget(self.channel)
        selectors.addWidget(QLabel("Parameter Object"))
        self.parameter_object = QComboBox()
        self.parameter_object.addItems(list(PARAMETER_OBJECTS))
        self.parameter_object.currentTextChanged.connect(self._populate)
        self.parameter_object.setMinimumWidth(130)
        selectors.addWidget(self.parameter_object)
        copy = QPushButton("Copy")
        copy.clicked.connect(self._copy)
        paste = QPushButton("Paste")
        paste.clicked.connect(self._paste)
        selectors.addWidget(copy)
        selectors.addWidget(paste)
        selectors.addStretch(1)
        self.algorithm_selectors = selectors

        tools = QHBoxLayout()
        defaults = QPushButton("Default Order")
        defaults.clicked.connect(self._defaults)
        apply_all = QPushButton("Apply to All Regions")
        apply_all.clicked.connect(self._apply_all)
        flavors = QPushButton("CF Flavors...")
        flavors.clicked.connect(self._fusion_flavors)
        advanced_algorithm = QPushButton("Advanced Algorithm Parameters...")
        advanced_algorithm.clicked.connect(self._advanced_algorithm_parameters)
        tools.addWidget(defaults)
        tools.addWidget(apply_all)
        tools.addWidget(flavors)
        tools.addWidget(advanced_algorithm)
        tools.addStretch(1)
        self.algorithm_tools = tools

        parameter_tools = QHBoxLayout()
        save_parameters = QPushButton("Save Parameters...")
        save_parameters.clicked.connect(self._save_parameters)
        load_parameters = QPushButton("Load Parameters...")
        load_parameters.clicked.connect(self._load_parameters)
        delete_parameters = QPushButton("Delete Parameters...")
        delete_parameters.clicked.connect(self._delete_parameters)
        self.fx_version_label = QLabel()
        self.upgrade_fx = QPushButton("Upgrade FX Version")
        self.upgrade_fx.clicked.connect(self._upgrade_fx_version)
        parameter_tools.addWidget(save_parameters)
        parameter_tools.addWidget(load_parameters)
        parameter_tools.addWidget(delete_parameters)
        parameter_tools.addStretch(1)
        parameter_tools.addWidget(self.fx_version_label)
        parameter_tools.addWidget(self.upgrade_fx)
        self.parameter_tools = parameter_tools
        region_tools = QHBoxLayout()
        region_tools.addWidget(QLabel("Select Region"))
        self.all_regions_button = QPushButton("All Regions")
        self.all_regions_button.setCheckable(True)
        self.all_regions_button.clicked.connect(self._select_all_regions)
        region_tools.addWidget(self.all_regions_button)
        self.region_buttons = {}
        names = list(self.state["regions"])
        buttons_width = sum(max(60, self.fontMetrics().horizontalAdvance(name) + 24) for name in names)
        use_selector = len(names) > 6 or buttons_width > 480
        for name in ([] if use_selector else names):
            button = QPushButton(name)
            button.setCheckable(True)
            button.clicked.connect(
                lambda checked=False, region=name: self._select_region(region)
            )
            self.region_buttons[name] = button
            region_tools.addWidget(button)
        self.region_selector = QComboBox(self)
        self.region_selector.addItems(names)
        self.region_selector.setMinimumWidth(180)
        self.region_selector.currentTextChanged.connect(self._region_selected)
        previous_region = QPushButton("< Region")
        previous_region.clicked.connect(lambda: self._step_region(-1))
        next_region = QPushButton("Region >")
        next_region.clicked.connect(lambda: self._step_region(1))
        copy_region = QPushButton("Copy All")
        copy_region.clicked.connect(self._copy_region)
        paste_region = QPushButton("Paste All")
        paste_region.clicked.connect(self._paste_region)
        if use_selector:
            self.region_selector.setMaximumWidth(360)
            region_tools.addWidget(self.region_selector)
        else:
            self.region_selector.hide()
        region_tools.addWidget(previous_region)
        region_tools.addWidget(next_region)
        region_tools.addWidget(copy_region)
        region_tools.addWidget(paste_region)
        region_tools.addStretch(1)
        region_bar = QWidget()
        region_bar.setLayout(region_tools)
        region_tools.setContentsMargins(0, 0, 0, 0)
        root.addWidget(region_bar)
        region_options = QHBoxLayout()
        self.enable_remap = QCheckBox("Projection Remap")
        self.enable_remap.setToolTip("Enable GAP projection remapping for the selected Logic region.")
        self.enable_remap.toggled.connect(self._remap_changed)
        region_options.addWidget(self.enable_remap)
        region_options.addStretch(1)
        self.region_options = region_options
        self.tabs = QTabWidget()
        self.tabs.addTab(self._define_segmentation_tab(), "Define Segmentation")
        algorithm_page = QWidget()
        algorithm_page_layout = QVBoxLayout(algorithm_page)
        algorithm_page_layout.setContentsMargins(0, 0, 0, 0)
        algorithm_scroll = QScrollArea()
        algorithm_scroll.setWidgetResizable(True)
        algorithm_content = QWidget()
        algorithm_layout = QVBoxLayout(algorithm_content)
        algorithm_layout.setContentsMargins(5, 3, 5, 4)
        algorithm_layout.setSpacing(3)
        algorithm_layout.addLayout(self.algorithm_selectors)
        self.matrix_toggle = QToolButton()
        self.matrix_toggle.setText("Channel / Segment Algorithm Parameters")
        self.matrix_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.matrix_toggle.setCheckable(True)
        self.matrix_toggle.setAutoRaise(True)
        self.region_options.insertWidget(0, self.matrix_toggle)
        algorithm_layout.addLayout(self.region_options)
        checks = self._algorithm_check_panel()
        matrix = self._algorithm_matrix_panel()
        algorithm_layout.addWidget(checks)
        algorithm_layout.addWidget(matrix)
        self.matrix_toggle.toggled.connect(checks.setVisible)
        self.matrix_toggle.toggled.connect(matrix.setVisible)
        self.matrix_toggle.toggled.connect(
            lambda expanded: self.matrix_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow))
        self.matrix_toggle.setChecked(True)
        self.algorithm_scroll = algorithm_scroll
        algorithm_scroll.installEventFilter(self)
        self.parameter_summary = QLabel()
        self.parameter_summary.setWordWrap(True)
        self.parameter_summary.setVisible(False)
        algorithm_layout.addWidget(self.parameter_summary)
        self.table = QTableWidget()
        self.table.setVisible(False)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._item_changed)
        self.table.currentCellChanged.connect(self._current_region_changed)
        algorithm_layout.addWidget(self.table, 1)
        self.sdi_panels = {}
        self.sdi_tables = {}
        self.sdi_fusion_tables = {}
        self.sdi_run_checks = {}
        algorithm_layout.addWidget(self._single_die_panel("primary", "Single Die Inspection"))
        algorithm_layout.addWidget(
            self._single_die_panel("secondary", "Secondary Single Die Inspection")
        )
        algorithm_layout.addLayout(self.algorithm_tools)
        algorithm_layout.addLayout(self.parameter_tools)
        lower = QHBoxLayout()
        self.global_parameters_panel = self._advanced_panel()
        lower.addWidget(self.global_parameters_panel)
        self.defect_filter_panel = self._defect_filter_panel()
        lower.addWidget(self.defect_filter_panel)
        algorithm_layout.addLayout(lower)
        algorithm_scroll.setWidget(algorithm_content)
        algorithm_page_layout.addWidget(algorithm_scroll)
        self.tabs.addTab(algorithm_page, "Algorithm Parameters")
        root.addWidget(self.tabs, 1)
        self.overview = self.regional = None
        if overview:
            from .sensitivity_regions import SensitivityOverview
            self.setMinimumSize(0, 0)
            self.resize(940, 600)
            region_bar.hide()
            self.tabs.hide()
            self.overview = SensitivityOverview(self, advanced_algorithm, save_parameters,
                                                load_parameters, delete_parameters)
            root.addWidget(self.overview, 1)
        elif regional:
            from .sensitivity_regions import RegionalParameters
            self.setWindowTitle("Algo Parameters")
            self.setMinimumSize(880, 560)
            self.resize(1020, 718)
            for name, button in self.region_buttons.items():
                button.setText("Region " + name)
            self.regional = RegionalParameters(self)
            self.tabs.setTabText(1, "SDI / Filters")
            self.tabs.insertTab(1, self.regional, "Algorithm Parameters")
            for title in ("e-Fence Segmentation", "e-Fence Parameters"):
                index = self.tabs.insertTab(self.tabs.count() - 1, QWidget(), title)
                self.tabs.setTabEnabled(index, False)
                self.tabs.setTabToolTip(index, "e-Fence is unavailable in the simulator.")
            self.tabs.setCurrentIndex(1)
            self.tabs.currentChanged.connect(self._regional_tab_changed)
            self.all_regions_button.hide()
        footer = QHBoxLayout()
        self.validation = QLabel()
        self.validation.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        if not overview:
            footer.addWidget(self.validation, 1)
        finish = QPushButton("Save" if regional else "OK")
        finish.clicked.connect(self._finish)
        if overview:
            finish.setDefault(True)
            self.algorithm.setFocus()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(finish)
        footer.addWidget(cancel)
        if overview:
            finish.setMinimumWidth(112)
            cancel.setMinimumWidth(112)
            footer.addSpacing(12)
            footer.addWidget(self.validation, 1)
        root.addLayout(footer)
        self._populate()
        self._populate_segmentation_table()
        self._refresh_fx_version()
        self._sync_region_buttons()

    def _regional_tab_changed(self, index):
        self.all_regions_button.setVisible(index == self.tabs.count() - 1)
        if index == 1:
            self._select_region(self.region_selector.currentText())
            self.regional.refresh()

    def eventFilter(self, watched, event):
        if watched is getattr(self, "algorithm_scroll", None) and event.type() == QEvent.Show:
            # Only choose the initial expansion. Keep the user's choice on tab switches.
            watched.removeEventFilter(self)
            self.matrix_toggle.setChecked(watched.height() >= 630)
        return super().eventFilter(watched, event)

    def _algorithm_check_panel(self):
        panel = QFrame()
        panel.setFrameStyle(QFrame.Panel | QFrame.Sunken)
        layout = QGridLayout(panel)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)
        self.algorithm_checks = {}
        row = 0
        for group_name, algorithms in ALGORITHM_GROUPS.items():
            heading = QLabel(group_name)
            heading.setStyleSheet("font-weight: bold;")
            layout.addWidget(heading, row, 0)
            for column, algorithm in enumerate(algorithms, start=1):
                check = QCheckBox(algorithm)
                check.toggled.connect(
                    lambda checked, name=algorithm: self._algorithm_toggled(name, checked)
                )
                self.algorithm_checks[algorithm] = check
                layout.addWidget(check, row, column)
            row += 1
        return panel

    def _algorithm_matrix_panel(self):
        panel = QFrame()
        panel.setFrameStyle(QFrame.Panel | QFrame.Sunken)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(1, 1, 1, 1)
        self.algorithm_matrix = QTableWidget()
        self.algorithm_matrix.setHorizontalHeader(SegmentHeader(CHANNELS, self.algorithm_matrix, sensitivity=True))
        self.algorithm_matrix.verticalHeader().setVisible(False)
        self.algorithm_matrix.verticalHeader().setMinimumSectionSize(20)
        self.algorithm_matrix.verticalHeader().setDefaultSectionSize(21)
        self.algorithm_matrix.setFixedHeight(168)
        self.algorithm_matrix.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        self.algorithm_matrix.itemChanged.connect(self._algorithm_matrix_changed)
        layout.addWidget(self.algorithm_matrix)
        return panel

    def _single_die_panel(self, mode_name, title):
        panel = SDIParameterPanel(title, lambda change: self._edit_sdi(mode_name, change))
        self.sdi_panels[mode_name] = panel
        self.sdi_tables[mode_name] = panel.direct
        self.sdi_fusion_tables[mode_name] = panel.fusion
        self.sdi_run_checks[mode_name] = (panel.run_sdi, panel.run_cf_sdi)
        return panel

    def _populate_algorithm_matrix(self):
        if not hasattr(self, "algorithm_matrix") or not self.state["regions"]:
            return
        algorithm = self.algorithm.currentText()
        if not algorithm or algorithm == "GAP":
            return
        region_name = self._selected_region()
        config = self.state["regions"][region_name]["algorithms"][algorithm]
        parameters = ALGORITHM_PARAMETERS[algorithm]
        headers = (
            ["Algorithm Parameter"]
            + [f"Channel {channel} {object_name}" for channel in range(1, 4) for object_name in PARAMETER_OBJECTS]
            + ["Fusion\nSens"]
        )
        self.algorithm_matrix.blockSignals(True)
        self.algorithm_matrix.clear()
        self.algorithm_matrix.setColumnCount(len(headers))
        self.algorithm_matrix.setHorizontalHeaderLabels(headers)
        self.algorithm_matrix.setRowCount(len(parameters) + 1)
        for row, parameter in enumerate(parameters):
            label = "Abs Min" if parameter == "ABSMIN" else parameter
            self.algorithm_matrix.setItem(row, 0, QTableWidgetItem(label))
            for column in range(1, 10):
                channel_index = (column - 1) // 3
                object_name = PARAMETER_OBJECTS[(column - 1) % 3]
                values = (
                    config["channels"][channel_index]
                    if object_name == "Sensitivity"
                    else config["segments"][channel_index][object_name]
                )
                self.algorithm_matrix.setItem(
                    row, column, QTableWidgetItem(f"{float(values.get(parameter, 0)):g}")
                )
            fusion_values = config.get("fusion", {})
            fusion_item = QTableWidgetItem(
                f"{float(fusion_values[parameter]):g}" if parameter in fusion_values else "--"
            )
            if parameter not in fusion_values:
                fusion_item.setFlags(Qt.ItemIsEnabled)
            self.algorithm_matrix.setItem(row, 10, fusion_item)
        run_row = len(parameters)
        self.algorithm_matrix.setItem(run_row, 0, QTableWidgetItem("Run"))
        for column in range(1, 10):
            channel_index = (column - 1) // 3
            object_name = PARAMETER_OBJECTS[(column - 1) % 3]
            run_item = QTableWidgetItem("")
            run_item.setCheckState(
                Qt.Checked
                if config["segment_run"][channel_index].get(object_name, config.get("run"))
                else Qt.Unchecked
            )
            self.algorithm_matrix.setItem(run_row, column, run_item)
        fusion_run = QTableWidgetItem("")
        if algorithm in {"HLAT", "Secondary HLAT"}:
            fusion_run.setCheckState(
                Qt.Checked if config["fusion_run"] else Qt.Unchecked
            )
            fusion_run.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        else:
            fusion_run.setText("--")
            fusion_run.setFlags(Qt.ItemIsEnabled)
        self.algorithm_matrix.setItem(run_row, 10, fusion_run)
        header = self.algorithm_matrix.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setFixedHeight(39)
        self.algorithm_matrix.setColumnWidth(0, 148)
        self.algorithm_matrix.setStyleSheet("QHeaderView::section { padding: 0px; }")
        self.algorithm_matrix.blockSignals(False)

    def _algorithm_matrix_changed(self, item):
        if self._loading or item.column() == 0 or not self.state["regions"]:
            return
        algorithm = self.algorithm.currentText()
        region_name = self._selected_region()
        config = self.state["regions"][region_name]["algorithms"][algorithm]
        parameters = ALGORITHM_PARAMETERS[algorithm]
        if item.row() == len(parameters):
            checked = item.checkState() == Qt.Checked
            if item.column() == 10:
                if algorithm not in {"HLAT", "Secondary HLAT"}:
                    return
                config["fusion_run"] = checked
            else:
                fusion_algorithm = _fusion_base_algorithm(algorithm)
                if checked and fusion_algorithm in {"CF2", "CF3"} and not any(
                    flavor.get("enabled")
                    for flavor in region_flavors(self.state, region_name, algorithm)
                ):
                    QMessageBox.warning(
                        self,
                        "Channel Fusion",
                        f"Enable at least one {algorithm} Channel Fusion Flavor first.",
                    )
                    self._populate_algorithm_matrix()
                    return
                if checked and algorithm in EXCLUSIVE_ALGORITHMS:
                    conflicts = self._exclusive_conflicts(algorithm)
                    if conflicts:
                        QMessageBox.warning(
                            self,
                            "Sensitivity Algorithm",
                            f"{algorithm} cannot run with {', '.join(sorted(conflicts))}.",
                        )
                        self._populate_algorithm_matrix()
                        return
                channel_index = (item.column() - 1) // 3
                object_name = PARAMETER_OBJECTS[(item.column() - 1) % 3]
                config["segment_run"][channel_index][object_name] = checked
                config["run"] = any(
                    enabled
                    for channel in config["segment_run"]
                    for enabled in channel.values()
                )
            self.changed = True
            self._sync_algorithm_checks()
            self._refresh_validation()
            return
        parameter = parameters[item.row()]
        try:
            value = float(item.text())
        except ValueError:
            self._populate_algorithm_matrix()
            return
        if item.column() == 10:
            if parameter in config.get("fusion", {}):
                config["fusion"][parameter] = value
        else:
            channel_index = (item.column() - 1) // 3
            object_name = PARAMETER_OBJECTS[(item.column() - 1) % 3]
            values = (
                config["channels"][channel_index]
                if object_name == "Sensitivity"
                else config["segments"][channel_index][object_name]
            )
            values[parameter] = value
        self.changed = True
        self._populate()

    def _populate_sdi_panels(self):
        if not self.state["regions"]:
            return
        modes = self.state["regions"][self._selected_region()]["single_die_inspection"]
        for key, panel in self.sdi_panels.items():
            all_modes = [r["single_die_inspection"][key] for r in self.state["regions"].values()]
            panel.display(modes[key], all_modes if self._all_regions_selected else [])

    def _edit_sdi(self, mode, change):
        if self._loading:
            return
        regions = self.state["regions"]
        names = regions if self._all_regions_selected else [self._selected_region()]
        for name in names:
            change(regions[name]["single_die_inspection"][mode])
        self.changed = True
        self._refresh_validation()

    @staticmethod
    def _normalized_segmentation_state(state, region_names):
        result = deepcopy(state) if isinstance(state, dict) else {}
        result.setdefault("sites", [])
        regions = result.setdefault("regions", {})
        result.setdefault("sdi", {"groups": {}, "image_box": [0.20, 0.20, 0.35, 0.35]})
        result.setdefault("valid", False)
        for name in region_names or ["Default"]:
            region = regions.setdefault(name, {})
            channels = list(region.get("channels") or [])
            while len(channels) < 3:
                channels.append(
                    {
                        "type": "Off",
                        "breaks": [],
                        "source": "Own Channel",
                        "dilation": 0,
                        "dilation_x": 0,
                        "dilation_y": 0,
                    }
                )
            region["channels"] = channels[:3]
            for channel in region["channels"]:
                channel.setdefault("type", "Off")
                channel.setdefault("breaks", [])
                channel.setdefault("source", "Own Channel")
                channel.setdefault("dilation", 0)
                channel.setdefault("dilation_x", channel["dilation"])
                channel.setdefault("dilation_y", 0)
        return result

    def _define_segmentation_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        self.segmentation_type = QComboBox()
        self.segmentation_type.addItems(
            [
                "Off",
                "Median Based Segmentation",
                "Projection Based Segmentation",
                "Median-Edge Based Segmentation",
            ]
        )
        self.segmentation_type.currentTextChanged.connect(self._segmentation_type_changed)
        toolbar.addWidget(QLabel("Segmentation Type"))
        toolbar.addWidget(self.segmentation_type)
        self.map_actions = []
        for label, handler in [
            ("Copy", self._copy_segmentation_map),
            ("Paste", self._paste_segmentation_map),
            ("Insert Vertical Break", lambda: self._insert_segmentation_break("X")),
            ("Insert Horizontal Break", lambda: self._insert_segmentation_break("Y")),
            ("Clear All", self._clear_segmentation_map),
        ]:
            button = QPushButton(label)
            button.clicked.connect(handler)
            toolbar.addWidget(button)
            self.map_actions.append(button)
        self.group_color_coding = QCheckBox("Group Color Coding")
        self.group_color_coding.setChecked(True)
        toolbar.addWidget(self.group_color_coding)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self.segmentation_table = QTableWidget(3, 7)
        self.segmentation_table.setHorizontalHeaderLabels(
            [
                "Channel Enable",
                "Channel",
                "Breaks / Group IDs",
                "Use Segments From Channel",
                "Projection Dilation X",
                "Projection Dilation Y",
                "Set Break Position",
            ]
        )
        self.segmentation_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.segmentation_table.verticalHeader().setVisible(False)
        self.segmentation_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.segmentation_table.setMinimumHeight(250)
        self.segmentation_table.currentCellChanged.connect(self._sync_map_actions)
        layout.addWidget(self.segmentation_table, 1)
        hint = QLabel(
            "Select a channel row, then insert, move, copy, paste, or delete Segment breaks. "
            "All enabled channels in one region use the same Segmentation Type."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return page

    def _segmentation_region(self):
        return self.segmentation_state["regions"][self._selected_region()]

    def _selected_segmentation_channel(self):
        row = self.segmentation_table.currentRow()
        return max(0, min(2, row if row >= 0 else 0))

    def _sync_map_actions(self):
        channels = self._segmentation_region()["channels"]
        index = self._selected_segmentation_channel()
        editable = source_index(channels, index) == index
        for button in self.map_actions:
            button.setEnabled(editable)

    def _populate_segmentation_table(self):
        if not hasattr(self, "segmentation_table"):
            return
        self._loading = True
        region = self._segmentation_region()
        active_type = next(
            (channel["type"] for channel in region["channels"] if channel["type"] != "Off"),
            "Off",
        )
        self.segmentation_type.setCurrentText(active_type)
        selected_row = max(0, self.segmentation_table.currentRow())
        for row, channel in enumerate(region["channels"]):
            enabled = QCheckBox()
            enabled.setChecked(channel.get("type", "Off") != "Off")
            enabled.toggled.connect(
                lambda checked, index=row: self._segmentation_channel_enabled(index, checked)
            )
            self.segmentation_table.setCellWidget(row, 0, enabled)
            self.segmentation_table.setItem(row, 1, QTableWidgetItem(f"Channel {row + 1}"))
            grid = effective_channel(region["channels"], row)
            linked = grid is not channel
            breaks = grid.get("breaks", [])
            summary = ", ".join(
                f"{item.get('axis', 'X')} {float(item.get('position', 0.5)):.3f}"
                for item in breaks
            ) or "Seg0 only"
            if breaks:
                summary += " / " + ", ".join(f"G{g}" for g in SegmentMap(grid).groups)
            item = QTableWidgetItem(summary)
            item.setToolTip(summary)
            self.segmentation_table.setItem(row, 2, item)
            source = QComboBox()
            configure_sources(source, region["channels"], row)
            cross_channel = channel.get("type") in TYPES[2:]
            source.currentTextChanged.connect(
                lambda value, index=row: self._segmentation_source_changed(index, value)
            )
            self.segmentation_table.setCellWidget(row, 3, source)
            for column, key in ((4, "dilation_x"), (5, "dilation_y")):
                dilation = QSpinBox()
                dilation.setRange(-64, 64)
                dilation.setValue(int(channel.get(key, 0)))
                dilation.setEnabled(cross_channel)
                dilation.valueChanged.connect(
                    lambda value, index=row, field=key: self._segmentation_dilation_changed(index, field, value)
                )
                self.segmentation_table.setCellWidget(row, column, dilation)
            position = QDoubleSpinBox()
            position.setDecimals(3)
            low, high = SegmentMap(grid).limits(len(breaks)-1) if breaks else (0, 1)
            position.setRange(round(low, 3)+.001, round(high, 3)-.001)
            position.setSingleStep(0.01)
            position.setValue(float(breaks[-1].get("position", 0.5)) if breaks else 0.5)
            position.setEnabled(bool(breaks) and not linked)
            position.valueChanged.connect(
                lambda value, index=row: self._segmentation_position_changed(index, value)
            )
            self.segmentation_table.setCellWidget(row, 6, position)
        self.segmentation_table.selectRow(min(selected_row, 2))
        self._sync_map_actions()
        self._loading = False

    def _segmentation_type_changed(self, value):
        if self._loading:
            return
        for channel in self._segmentation_region()["channels"]:
            if channel.get("type", "Off") != "Off":
                if channel["type"] != value:
                    channel.update(breaks=[], segment_groups=[0], source=OWN)
                channel["type"] = value
                if value not in {"Projection Based Segmentation", "Median-Edge Based Segmentation"}:
                    channel["source"] = "Own Channel"
        self.changed = True
        self._populate_segmentation_table()

    def _segmentation_channel_enabled(self, index, checked):
        if self._loading:
            return
        channel = self._segmentation_region()["channels"][index]
        if checked:
            selected_type = self.segmentation_type.currentText()
            channel["type"] = selected_type if selected_type != "Off" else "Median Based Segmentation"
            if selected_type == "Off":
                self.segmentation_type.setCurrentText(channel["type"])
        else:
            channel["type"] = "Off"
            channel.update(breaks=[], segment_groups=[0])
            channel["source"] = "Own Channel"
        self.changed = True
        self._populate_segmentation_table()

    def _segmentation_source_changed(self, index, value):
        if not self._loading:
            channels = self._segmentation_region()["channels"]
            if not source_error(channels, index, value):
                channels[index]["source"] = value
                self.changed = True
            self._populate_segmentation_table()

    def _segmentation_dilation_changed(self, index, key, value):
        if not self._loading:
            channel = self._segmentation_region()["channels"][index]
            channel[key] = int(value)
            if key == "dilation_x":
                channel["dilation"] = int(value)
            self.changed = True

    def _segmentation_position_changed(self, index, value):
        if self._loading:
            return
        breaks = self._segmentation_region()["channels"][index]["breaks"]
        if breaks:
            breaks[-1]["position"] = float(value)
            self.changed = True
            self._populate_segmentation_table()

    def _insert_segmentation_break(self, axis):
        channel = self._segmentation_region()["channels"][self._selected_segmentation_channel()]
        if channel.get("type", "Off") == "Off":
            QMessageBox.warning(self, "Define Segmentation", "Enable the selected channel first.")
            return
        if channel["type"] == "Median Based Segmentation":
            axis = "Histogram"
        if not SegmentMap(channel).insert(axis):
            return
        self.changed = True
        self._populate_segmentation_table()

    def _copy_segmentation_map(self):
        self.segmentation_clipboard = deepcopy(
            self._segmentation_region()["channels"][self._selected_segmentation_channel()]
        )

    def _paste_segmentation_map(self):
        if self.segmentation_clipboard is None:
            QMessageBox.information(self, "Define Segmentation", "Copy a channel Segmentation Map first.")
            return
        index = self._selected_segmentation_channel()
        copied = deepcopy(self.segmentation_clipboard)
        selected_type = self.segmentation_type.currentText()
        if selected_type != "Off" and copied["type"] != selected_type:
            QMessageBox.warning(self, "Define Segmentation", "Choose a channel with the same Segmentation Type.")
            return
        target = self._segmentation_region()["channels"][index]
        target.update(type=copied["type"], breaks=copied["breaks"],
                      segment_groups=SegmentMap(copied).groups, source=OWN)
        self.changed = True
        self._populate_segmentation_table()

    def _clear_segmentation_map(self):
        channel = self._segmentation_region()["channels"][self._selected_segmentation_channel()]
        channel.update(breaks=[], segment_groups=[0])
        self.changed = True
        self._populate_segmentation_table()

    def _refresh_fx_version(self):
        self.fx_version_label.setText(
            f"FX Version: {self.feature_vector_version or '-'}"
        )
        self.upgrade_fx.setEnabled(
            self.feature_vector_version != self.LATEST_FEATURE_VECTOR_VERSION
        )

    def _upgrade_fx_version(self):
        self.feature_vector_version = self.LATEST_FEATURE_VECTOR_VERSION
        self.result_feature_vector_version = self.feature_vector_version
        self.changed = True
        self._refresh_fx_version()

    def _advanced_panel(self):
        panel = QFrame()
        panel.setFrameStyle(QFrame.Panel | QFrame.Sunken)
        layout = QGridLayout(panel)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        layout.addWidget(QLabel("Advanced Settings"), 0, 0, 1, 4)
        self.histogram_remap = QCheckBox("Histogram Remap")
        self.histogram_remap.setChecked(bool(self.state.get("histogram_remap", True)))
        self.histogram_remap.toggled.connect(lambda value: self._set_value("histogram_remap", value))
        layout.addWidget(self.histogram_remap, 1, 0, 1, 2)
        cib = QPushButton("CIB / Preconvolver...")
        cib.clicked.connect(self._cib_settings)
        layout.addWidget(cib, 1, 2, 1, 2)
        self.autosens_mode = QComboBox()
        self.autosens_mode.addItems(AUTOSENS_MODES)
        self.autosens_mode.setCurrentText(self.state.get("autosens_mode", "Production"))
        self.autosens_mode.currentTextChanged.connect(
            lambda value: self._set_value("autosens_mode", value)
        )
        layout.addWidget(QLabel("AutoSens"), 2, 0)
        layout.addWidget(self.autosens_mode, 2, 1)
        self.enhanced_secondary = QCheckBox("Enhanced Secondary Die")
        self.enhanced_secondary.setChecked(bool(self.state.get("enhanced_secondary_die")))
        self.enhanced_secondary.toggled.connect(self._secondary_changed)
        layout.addWidget(self.enhanced_secondary, 2, 2, 1, 2)
        self.secondary_factor = QDoubleSpinBox()
        self.secondary_factor.setMaximum(10.0)
        self.secondary_factor.setSingleStep(0.1)
        self._sync_secondary_controls()
        self.secondary_factor.valueChanged.connect(lambda value: self._set_value("secondary_die_factor", value))
        layout.addWidget(QLabel("Secondary Die Factor"), 3, 0)
        layout.addWidget(self.secondary_factor, 3, 1)
        self.variable_noise = QCheckBox("Variable Noise Control")
        self.variable_noise.setChecked(bool(self.state.get("vnc", {}).get("enabled")))
        self.variable_noise.toggled.connect(self._vnc_enabled)
        layout.addWidget(self.variable_noise, 4, 0, 1, 2)
        self.vnc_settings_button = QPushButton("VNC Settings...")
        self.vnc_settings_button.clicked.connect(self._vnc_settings)
        layout.addWidget(self.vnc_settings_button, 4, 2, 1, 2)
        self.decouple_cf = QCheckBox("Decouple Channel Fusion")
        self.decouple_cf.setChecked(bool(self.state.get("decouple_channel_fusion")))
        self.decouple_cf.toggled.connect(self._decoupled_cf_changed)
        layout.addWidget(self.decouple_cf, 5, 0, 1, 2)
        self.decoupled_button = QPushButton("Decoupled CF Parameters...")
        self.decoupled_button.clicked.connect(self._decoupled_settings)
        layout.addWidget(self.decoupled_button, 5, 2, 1, 2)
        rta = self.state["runtime_alignment"]
        self.enable_rta = QCheckBox("Enable RTA+")
        self.enable_rta.setChecked(bool(rta.get("enable_new_rta", True)))
        self.enable_rta.toggled.connect(self._set_rta_enabled)
        layout.addWidget(self.enable_rta, 6, 0, 1, 2)
        self.max_y_init_shift = QSpinBox()
        self.max_y_init_shift.setRange(0, 1)
        self.max_y_init_shift.setValue(int(rta.get("max_y_init_shift", 0)))
        self.max_y_init_shift.valueChanged.connect(self._set_rta_shift)
        self.max_y_init_shift.setEnabled(self.enable_rta.isChecked())
        layout.addWidget(QLabel("MaxYInitShift"), 6, 2)
        layout.addWidget(self.max_y_init_shift, 6, 3)
        self.post_filter = QComboBox()
        self.post_filter.addItems(["None", "Off", "Weak", "Medium", "Strong"])
        self.post_filter.setCurrentText(self.state.get("post_filter", "None"))
        self.post_filter.currentTextChanged.connect(
            lambda value: self._set_value("post_filter", value)
        )
        layout.addWidget(QLabel("Post Filter"), 7, 0)
        layout.addWidget(self.post_filter, 7, 1)
        self.dark_defect_factor = QDoubleSpinBox()
        self.dark_defect_factor.setRange(0.001, 100.0)
        self.dark_defect_factor.setDecimals(3)
        self.dark_defect_factor.setValue(float(self.state.get("dark_defect_factor", 1.0)))
        self.dark_defect_factor.valueChanged.connect(
            lambda value: self._set_value("dark_defect_factor", value)
        )
        layout.addWidget(QLabel("Dark Defect Factor"), 7, 2)
        layout.addWidget(self.dark_defect_factor, 7, 3)
        if self.state.get("nanopoint"):
            self.np_noise_multiplier = QDoubleSpinBox()
            self.np_noise_multiplier.setRange(.1, 100)
            self.np_noise_multiplier.setDecimals(1)
            self.np_noise_multiplier.setSingleStep(.1)
            self.np_noise_multiplier.setValue(self.state["nanopoint"]["noise_multiplier"])
            self.np_noise_multiplier.valueChanged.connect(
                lambda value: self._set_value("nanopoint", dict(self.state["nanopoint"], noise_multiplier=value))
            )
            layout.addWidget(QLabel("NanoPoint Noise Multiplier"), 8, 0, 1, 2)
            layout.addWidget(self.np_noise_multiplier, 8, 2, 1, 2)
        return panel

    def _defect_filter_panel(self):
        panel = QFrame()
        panel.setFrameStyle(QFrame.Panel | QFrame.Sunken)
        layout = QGridLayout(panel)
        layout.addWidget(QLabel("Defect Filters"), 0, 0, 1, 2)
        values = self.state["defect_filters"]
        self.process_filter = QCheckBox("Run Process Noise Filter")
        self.process_filter.setChecked(bool(values.get("run_process_noise_filter")))
        self.process_filter.toggled.connect(
            lambda value: self._set_filter("run_process_noise_filter", value)
        )
        layout.addWidget(self.process_filter, 1, 0, 1, 2)
        self.filter_controls = {}
        for row, (key, label, default) in enumerate([
            ("intensity", "Intensity", 0.0),
            ("side_ratio", "Side Ratio", 1.0),
            ("top_ratio", "Top Ratio", 1.0),
        ], start=2):
            control = QDoubleSpinBox()
            control.setRange(0.0, 10000.0)
            control.setDecimals(3)
            control.setValue(float(values.get(key, default)))
            control.setEnabled(self.process_filter.isChecked())
            control.valueChanged.connect(lambda value, name=key: self._set_filter(name, value))
            self.filter_controls[key] = control
            layout.addWidget(QLabel(label), row, 0)
            layout.addWidget(control, row, 1)
        return panel

    def _set_value(self, key, value):
        self.state[key] = value
        self.changed = True
        if key == "histogram_remap":
            self._refresh_validation()

    def _set_filter(self, key, value):
        self.state["defect_filters"][key] = value
        if key == "run_process_noise_filter" and hasattr(self, "filter_controls"):
            for control in self.filter_controls.values():
                control.setEnabled(bool(value))
        self.changed = True

    def _set_rta_enabled(self, enabled):
        self.state["runtime_alignment"]["enable_new_rta"] = bool(enabled)
        self.max_y_init_shift.setEnabled(bool(enabled))
        self.changed = True

    def _set_rta_shift(self, value):
        self.state["runtime_alignment"]["max_y_init_shift"] = int(value)
        self.changed = True

    def _sync_secondary_controls(self):
        # Zero indicates an inactive factor. Keep the operator's last multiplier in the draft.
        enhanced = bool(self.state["enhanced_secondary_die"])
        self.enhanced_secondary.blockSignals(True)
        self.enhanced_secondary.setChecked(enhanced)
        self.enhanced_secondary.blockSignals(False)
        spin = self.secondary_factor
        spin.blockSignals(True)
        spin.setMinimum(0 if enhanced else 0.1)
        spin.setSpecialValueText("0" if enhanced else "")
        spin.setValue(0 if enhanced else float(self.state["secondary_die_factor"]))
        spin.setEnabled(not enhanced)
        spin.blockSignals(False)

    def _secondary_changed(self, checked):
        self.state["enhanced_secondary_die"] = bool(checked)
        if not checked:
            for region in self.state["regions"].values():
                for name in SECONDARY_ALGORITHMS:
                    set_algorithm_run(region["algorithms"][name], False)
                region["algorithms"]["Secondary HLAT"]["fusion_run"] = False
            if not self.state.get("secondary_die_factor"):
                self.state["secondary_die_factor"] = 1.0
        self.changed = True
        self._refresh_algorithm_choices()

    def _decoupled_cf_changed(self, checked):
        self._set_value("decouple_channel_fusion", checked)
        self.decoupled_button.setEnabled(
            self.decouple_cf.isEnabled() and bool(checked)
        )
        self._refresh_validation()

    def _remap_changed(self, checked):
        if self._loading:
            return
        if self.region_types.get(self._selected_region()) == "Array":
            self._sync_remap()
            return
        self.state["regions"][self._selected_region()]["enable_remap"] = bool(checked)
        self.changed = True
        self._refresh_validation()

    def _enforce_remap_types(self):
        for name, region in self.state["regions"].items():
            if self.region_types.get(name) == "Array" and region.get("enable_remap"):
                region["enable_remap"] = False
                self.changed = True

    def _sync_remap(self):
        if not hasattr(self, "enable_remap") or not self.state["regions"]:
            return
        self.enable_remap.setEnabled(self.region_types.get(self._selected_region()) != "Array")
        self.enable_remap.blockSignals(True)
        self.enable_remap.setChecked(
            bool(self.state["regions"][self._selected_region()].get("enable_remap"))
        )
        self.enable_remap.blockSignals(False)

    def _current_region_changed(self, row, *_args):
        if 0 <= row < len(self.state["regions"]):
            self.region_selector.blockSignals(True)
            self.region_selector.setCurrentIndex(row)
            self.region_selector.blockSignals(False)
        self._sync_remap()

    def _region_selected(self, name):
        names = list(self.state["regions"])
        if name in names and hasattr(self, "table"):
            self._all_regions_selected = False
            self.table.setCurrentCell(names.index(name), 0)
            self._populate_segmentation_table()
            self._sync_algorithm_checks()
            self._populate_algorithm_matrix()
            self._populate_sdi_panels()
            self._sync_region_buttons()
            if self.regional:
                self.regional.refresh()

    def _select_all_regions(self):
        self._all_regions_selected = True
        self._sync_region_buttons()
        self._populate_sdi_panels()

    def _select_region(self, name):
        self._all_regions_selected = False
        self.region_selector.setCurrentText(name)
        self._sync_region_buttons()
        self._populate_sdi_panels()

    def _sync_region_buttons(self):
        if not hasattr(self, "region_buttons"):
            return
        selected = self.region_selector.currentText()
        self.all_regions_button.blockSignals(True)
        self.all_regions_button.setChecked(self._all_regions_selected)
        self.all_regions_button.blockSignals(False)
        for name, button in self.region_buttons.items():
            button.blockSignals(True)
            button.setChecked(not self._all_regions_selected and name == selected)
            button.blockSignals(False)
        if hasattr(self, "global_parameters_panel"):
            self.global_parameters_panel.setVisible(self._all_regions_selected)

    def _step_region(self, amount):
        count = self.region_selector.count()
        if count:
            self.region_selector.setCurrentIndex(
                max(0, min(count - 1, self.region_selector.currentIndex() + amount))
            )

    def _copy_region(self):
        name = self._selected_region()
        self.region_clipboard = {
            "sensitivity": deepcopy(self.state["regions"][name]),
            "segmentation": deepcopy(self.segmentation_state["regions"][name]),
        }

    def _paste_region(self):
        if self.region_clipboard is None:
            QMessageBox.information(
                self, "Paste Region Parameters", "Copy Region parameters before pasting."
            )
            return
        name = self._selected_region()
        if "sensitivity" in self.region_clipboard:
            self.state["regions"][name] = deepcopy(self.region_clipboard["sensitivity"])
            self.segmentation_state["regions"][name] = deepcopy(
                self.region_clipboard["segmentation"]
            )
        else:
            self.state["regions"][name] = deepcopy(self.region_clipboard)
        _sync_first_sdi(self.state)
        self.changed = True
        self._populate()
        self._populate_segmentation_table()

    def _available_algorithms(self):
        choices = [name for name in ALGORITHM_PARAMETERS
                   if self.state["enhanced_secondary_die"] or name not in SECONDARY_ALGORITHMS]
        if getattr(self, "overview", None) and self.overview.tabs.currentIndex() == 3:
            return [a for a in choices if _fusion_base_algorithm(a) in ("HLAT", "CF2", "CF3")]
        if self._overview_mode:
            return [a for a in choices if a not in GAP_FIELDS.values()] + ["GAP"]
        return choices

    def _algorithm_toggled(self, algorithm, checked):
        if self._loading:
            return
        region_name = self.region_selector.currentText() or next(iter(self.state["regions"]))
        config = self.state["regions"][region_name]["algorithms"][algorithm]
        fusion_algorithm = _fusion_base_algorithm(algorithm)
        if checked and fusion_algorithm in {"CF2", "CF3"} and not any(
            flavor.get("enabled") for flavor in region_flavors(self.state, region_name, algorithm)
        ):
            QMessageBox.warning(
                self,
                "Channel Fusion",
                f"Enable at least one {algorithm} Channel Fusion Flavor first.",
            )
            self._sync_algorithm_checks()
            return
        if checked:
            self._clear_conflicting_algorithms(algorithm)
        set_algorithm_run(config, bool(checked))
        if algorithm in self._available_algorithms():
            self.algorithm.setCurrentText(algorithm)
        self.changed = True
        self._populate()

    def _sync_algorithm_checks(self):
        if not hasattr(self, "algorithm_checks"):
            return
        region_name = self.region_selector.currentText() or next(iter(self.state["regions"]))
        algorithms = self.state["regions"][region_name]["algorithms"]
        for algorithm, check in self.algorithm_checks.items():
            check.blockSignals(True)
            check.setVisible(True)
            check.setEnabled(algorithm not in SECONDARY_ALGORITHMS or self.state["enhanced_secondary_die"])
            check.setChecked(bool(algorithms[algorithm].get("run")))
            check.blockSignals(False)

    def _parameter_values(self, config):
        channel_index = self.channel.currentIndex()
        object_name = self.parameter_object.currentText() or "Sensitivity"
        if object_name == "Sensitivity":
            return config["channels"][channel_index]
        return config["segments"][channel_index][object_name]

    def _refresh_algorithm_choices(self):
        self._sync_secondary_controls()
        current = self.algorithm.currentText()
        if not self.state["enhanced_secondary_die"]:
            current = _fusion_base_algorithm(current)
        self.algorithm.blockSignals(True)
        self.algorithm.clear()
        self.algorithm.addItems(self._available_algorithms())
        self.algorithm.setCurrentText(current)
        self.algorithm.blockSignals(False)
        self._populate()

    def _advanced_algorithm_parameters(self):
        dialog = AdvancedAlgorithmParametersDialog(self.state, self, region_types=self.region_types)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        dialog.deleteLater()
        if result != QDialog.Accepted:
            return
        self.state = normalized_sensitivity_state(
            dialog.result_state, list(self.state["regions"])
        )
        self.histogram_remap.setChecked(bool(self.state.get("histogram_remap", True)))
        self.post_filter.setCurrentText(self.state.get("post_filter", "None"))
        self.dark_defect_factor.setValue(float(self.state.get("dark_defect_factor", 1.0)))
        self.enable_rta.setChecked(
            bool(self.state["runtime_alignment"].get("enable_new_rta", True))
        )
        self.max_y_init_shift.setValue(
            int(self.state["runtime_alignment"].get("max_y_init_shift", 0))
        )
        self.changed = True
        self._refresh_algorithm_choices()

    def _vnc_enabled(self, checked):
        self.state["variable_noise_control"] = bool(checked)
        vnc = self.state["vnc"]
        vnc["enabled"] = bool(checked)
        vnc["mode"] = "Apply" if checked else "Disabled"
        if checked and not vnc["regions"]:
            name = next(iter(self.state["regions"]))
            vnc["regions"] = [name]
            vnc["max_bw"][name] = [100.0, 100.0, 100.0]
        self.changed = True
        self._refresh_validation()

    def _vnc_settings(self):
        dialog = VariableNoiseControlDialog(self.state["vnc"], list(self.state["regions"]), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["vnc"] = dialog.result_state
            self.state["variable_noise_control"] = dialog.result_state["enabled"]
            self._sync_vnc()
            self.changed = True
            self._refresh_validation()

    def _sync_vnc(self):
        # Updating the checkbox must not switch Collect Bandwidth to Apply.
        previous = self.variable_noise.blockSignals(True)
        self.variable_noise.setChecked(bool(self.state["vnc"].get("enabled")))
        self.variable_noise.blockSignals(previous)

    def _save_parameters(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Sensitivity Parameter Set", "Sensitivity.sens", "Sensitivity Parameters (*.sens)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".sens":
            target = target.with_suffix(".sens")
        try:
            target.write_text(serialize_sensitivity_state(self.state), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Sensitivity Parameter Set", str(exc))

    def _load_parameters(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Sensitivity Parameter Set", "", "Sensitivity Parameters (*.sens);;All Files (*.*)"
        )
        if not path:
            return
        try:
            loaded = parse_sensitivity_state(
                Path(path).read_text(encoding="utf-8"), list(self.state["regions"])
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Sensitivity Parameter Set", str(exc))
            return
        if loaded["regions"].keys() != self.state["regions"].keys():
            QMessageBox.warning(self, "Sensitivity Parameter Set", "The file contains regions outside this test.")
            return
        self.state = loaded
        self.autosens_mode.setCurrentText(loaded["autosens_mode"])
        filters = loaded["defect_filters"]
        self.process_filter.setChecked(bool(filters.get("run_process_noise_filter")))
        for key, control in self.filter_controls.items():
            control.setValue(float(filters.get(key, 0 if key == "intensity" else 1)))
        self.histogram_remap.setChecked(bool(self.state.get("histogram_remap", True)))
        self._sync_vnc()
        self.decouple_cf.setChecked(bool(self.state.get("decouple_channel_fusion")))
        self.enable_rta.setChecked(bool(self.state["runtime_alignment"].get("enable_new_rta", True)))
        self.max_y_init_shift.setValue(int(self.state["runtime_alignment"].get("max_y_init_shift", 0)))
        self.post_filter.setCurrentText(self.state.get("post_filter", "None"))
        self.dark_defect_factor.setValue(float(self.state.get("dark_defect_factor", 1.0)))
        self.changed = True
        self._refresh_algorithm_choices()

    def _delete_parameters(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Delete Sensitivity Parameter Set", "", "Sensitivity Parameters (*.sens)"
        )
        if not path:
            return
        answer = QMessageBox.question(
            self,
            "Delete Sensitivity Parameter Set",
            f"Delete {Path(path).name}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            Path(path).unlink()
        except OSError as exc:
            QMessageBox.warning(self, "Sensitivity Parameter Set", str(exc))

    def _decoupled_settings(self):
        key = DECOUPLED_KEYS[self.algorithm.currentText()]
        dialog = DecoupledChannelFusionDialog(
            self.state[key],
            list(self.state["regions"]),
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state[key] = dialog.result_state
            self.state["decouple_channel_fusion"] = True
            self.decouple_cf.setChecked(True)
            self.changed = True
            self._refresh_validation()

    def _cib_settings(self):
        dialog = CibParametersDialog(self.state["cib"], self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["cib"] = dialog.result_state
            self.changed = True
            self._refresh_validation()

    def _fusion_flavors(self):
        algorithm = self.algorithm.currentText()
        fusion_algorithm = _fusion_base_algorithm(algorithm)
        if fusion_algorithm not in {"CF2", "CF3"}:
            QMessageBox.information(
                self,
                "Channel Fusion",
                "Select CF2 or CF3 to configure Channel Fusion Flavors.",
            )
            return
        name = self._selected_region()
        if fusion_algorithm == "CF2":
            self._edit_cf2(name, algorithm)
            return
        dialog = ChannelFusionFlavorDialog(
            region_flavors(self.state, name, algorithm),
            fusion_algorithm,
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["regions"][name]["algorithms"][algorithm]["flavors"] = dialog.result_state
            self.changed = True
            self._refresh_validation()

    def _edit_cf2(self, name, algorithm="CF2"):
        from .sensitivity_regions import ChannelFusion2Dialog
        config = self.state["regions"][name]["algorithms"][algorithm]
        dialog = ChannelFusion2Dialog(config, region_flavors(self.state, name, algorithm), self)
        if dialog.exec() == QDialog.Accepted:
            config.update(dialog.result_state)
            if config["run"] and algorithm in SECONDARY_ALGORITHMS:
                self.enhanced_secondary.setChecked(True)
            self.changed = True
        self._populate()
        dialog.deleteLater()

    def _populate_channel_table(self, algorithm):
        parameters = ALGORITHM_PARAMETERS[algorithm]
        object_name = self.parameter_object.currentText() or "Sensitivity"
        parameter_text = ", ".join(parameters) if parameters else "No editable numeric parameters"
        self.parameter_summary.setText(
            f"{algorithm} | {object_name} | Parameters: {parameter_text}"
        )
        headers = ["Region", "Run"] + parameters
        self.table.clear()
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(self.state["regions"]))
        channel_index = self.channel.currentIndex()
        for row, (name, region) in enumerate(self.state["regions"].items()):
            self.table.setItem(row, 0, QTableWidgetItem(name))
            config = region["algorithms"][algorithm]
            run = QTableWidgetItem("")
            run.setCheckState(Qt.Checked if config.get("run") else Qt.Unchecked)
            self.table.setItem(row, 1, run)
            if object_name == "Sensitivity":
                channel = config["channels"][channel_index]
            else:
                channel = config["segments"][channel_index][object_name]
            for column, parameter in enumerate(parameters, start=2):
                self.table.setItem(
                    row,
                    column,
                    QTableWidgetItem(f"{float(channel.get(parameter, 0)):g}"),
                )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

    def _populate(self, *args):
        self._loading = True
        self._enforce_remap_types()
        algorithm = self.algorithm.currentText()
        if not algorithm:
            self._loading = False
            return
        # GAP combines two recipe entries only in the channel overview.
        if algorithm != "GAP":
            self._populate_channel_table(algorithm)
        self._loading = False
        selected_row = max(0, self.region_selector.currentIndex())
        if self.table.rowCount():
            self.table.setCurrentCell(min(selected_row, self.table.rowCount() - 1), 0)
        self._sync_remap()
        self._sync_algorithm_checks()
        self._populate_algorithm_matrix()
        self._populate_sdi_panels()
        base = _fusion_base_algorithm(algorithm)
        fusion_tab = self.overview and self.overview.tabs.currentIndex() == 3
        supports_decoupled = base == "HLAT" and (not self.overview or fusion_tab)
        auto = algorithm == "AutoSens"
        self.algorithm.setToolTip({
            "GAP": "Edit Max Threshold and Local Noise by region. Use Edit Parameters to enable each GAP feature.",
            "ArrayMode": "Use ArrayMode in quiet regions with a stable noise floor and no visible pattern, "
                         "such as Fourier-filtered arrays or bare areas.",
            "Wafer Scale Profile": "WSP detects large-scale defects when the raw region mean exceeds "
                                   "Mean Threshold and the raw pixel intensity exceeds Max Threshold.",
        }.get(base, ""))
        self.post_filter.setEnabled(not fusion_tab and base not in ("FAST", "AutoSens", "Wafer Scale Profile", "GAP"))
        self.enhanced_secondary.setEnabled(base not in ("AutoSens", "GAP"))
        self.secondary_factor.setEnabled(not auto and not self.state["enhanced_secondary_die"])
        self.dark_defect_factor.setEnabled(not fusion_tab and base not in ("ArrayMode", "AutoSens", "Wafer Scale Profile"))
        self.decouple_cf.setEnabled(supports_decoupled)
        self.decoupled_button.setEnabled(
            supports_decoupled and self.decouple_cf.isChecked()
        )
        self.autosens_mode.setEnabled(auto)
        if self.overview:
            self.overview.refresh()
        if self.regional:
            self.regional.refresh()
        self._refresh_validation()

    def _item_changed(self, item):
        if self._loading or item.row() >= len(self.state["regions"]):
            return
        region_name = list(self.state["regions"])[item.row()]
        algorithm = self.algorithm.currentText()
        config = self.state["regions"][region_name]["algorithms"][algorithm]
        if item.column() == 1:
            enabled = item.checkState() == Qt.Checked
            fusion_algorithm = _fusion_base_algorithm(algorithm)
            if enabled and fusion_algorithm in {"CF2", "CF3"} and not any(
                flavor.get("enabled")
                for flavor in region_flavors(self.state, region_name, algorithm)
            ):
                QMessageBox.warning(
                    self,
                    "Channel Fusion",
                    f"Enable at least one {algorithm} Channel Fusion Flavor first.",
                )
                self._loading = True
                item.setCheckState(Qt.Unchecked)
                self._loading = False
                return
            if enabled and algorithm in EXCLUSIVE_ALGORITHMS:
                conflicts = self._exclusive_conflicts(algorithm)
                if conflicts:
                    QMessageBox.warning(
                        self,
                        "Sensitivity Algorithm",
                        f"{algorithm} cannot run with {', '.join(sorted(conflicts))}.",
                    )
                    self._loading = True
                    item.setCheckState(Qt.Unchecked)
                    self._loading = False
                    return
            set_algorithm_run(config, enabled)
        else:
            parameter = ALGORITHM_PARAMETERS[algorithm][item.column() - 2]
            try:
                self._parameter_values(config)[parameter] = float(item.text())
            except ValueError:
                self._populate()
                return
        self.changed = True
        self._refresh_validation()

    def _exclusive_conflicts(self, selected):
        conflicts = set()
        for region in self.state["regions"].values():
            for algorithm in EXCLUSIVE_ALGORITHMS - {selected}:
                settings = region["algorithms"][algorithm]
                if settings.get("run") or settings.get("fusion_run"):
                    conflicts.add(algorithm)
        return conflicts

    def _selected_region(self):
        row = self.table.currentRow()
        if row < 0:
            row = 0
        return list(self.state["regions"])[row]

    def _copy(self):
        region = self._selected_region()
        algorithm = self.algorithm.currentText()
        config = self.state["regions"][region]["algorithms"][algorithm]
        self.parameter_clipboard = deepcopy(self._parameter_values(config))

    def _paste(self):
        if self.parameter_clipboard is None:
            QMessageBox.information(self, "Paste Parameters", "Copy algorithm parameters first.")
            return
        region = self._selected_region()
        algorithm = self.algorithm.currentText()
        expected = set(ALGORITHM_PARAMETERS[algorithm])
        if set(self.parameter_clipboard) != expected:
            QMessageBox.warning(
                self,
                "Paste Parameters",
                "The copied parameters belong to a different algorithm.",
            )
            return
        config = self.state["regions"][region]["algorithms"][algorithm]
        object_name = self.parameter_object.currentText() or "Sensitivity"
        if object_name == "Sensitivity":
            config["channels"][self.channel.currentIndex()] = deepcopy(
                self.parameter_clipboard
            )
        else:
            config["segments"][self.channel.currentIndex()][object_name] = deepcopy(
                self.parameter_clipboard
            )
        self.changed = True
        self._populate()

    def _defaults(self):
        algorithm = self.algorithm.currentText()
        for region in self.state["regions"].values():
            region["algorithms"][algorithm] = _algorithm_defaults(algorithm)
        self.changed = True
        self._populate()

    def _clear_conflicting_algorithms(self, algorithm):
        if algorithm not in EXCLUSIVE_ALGORITHMS:
            return
        for other in self._exclusive_conflicts(algorithm):
            for region in self.state["regions"].values():
                set_algorithm_run(region["algorithms"][other], False)
                if other == "HLAT":
                    region["algorithms"][other]["fusion_run"] = False
        if algorithm in ("FAST", "AutoSens"):
            self.decouple_cf.setChecked(False)
        if algorithm == "AutoSens":
            for region in self.state["regions"].values():
                for name in ("Secondary HLAT", "Secondary FAST"):
                    set_algorithm_run(region["algorithms"][name], False)
                region["algorithms"]["Secondary HLAT"]["fusion_run"] = False
            if not any(region["algorithms"][name]["run"]
                       for region in self.state["regions"].values() for name in SECONDARY_ALGORITHMS):
                self.enhanced_secondary.setChecked(False)

    def _apply_all(self):
        algorithm = self.algorithm.currentText()
        fusion_algorithm = _fusion_base_algorithm(algorithm)
        if fusion_algorithm in {"CF2", "CF3"} and not all(
            any(f.get("enabled") for f in region_flavors(self.state, name, algorithm))
            for name in self.state["regions"]
        ):
            QMessageBox.warning(
                self,
                "Channel Fusion",
                f"Enable at least one {algorithm} Channel Fusion Flavor first.",
            )
            return
        self._clear_conflicting_algorithms(algorithm)
        for region in self.state["regions"].values():
            config = region["algorithms"][algorithm]
            set_algorithm_run(config, True)
        self.changed = True
        self._populate()

    def _refresh_validation(self):
        errors = validate_sensitivity(self.state, self.region_types)
        self.validation.setToolTip("\n".join(errors))
        if errors:
            self.validation.setText(" | ".join(errors))
            self.validation.setStyleSheet("color: #a82929;")
        elif self.initial_preprocessing != _preprocessing_settings(self.state):
            self.validation.setText("Preprocessing changed. Fully re-optimize detection before inspection.")
            self.validation.setStyleSheet("color: #784800;")
        else:
            self.validation.setText("Sensitivity parameters are valid.")
            self.validation.setStyleSheet("color: #11752a;")

    def _finish(self):
        errors = validate_sensitivity(self.state, self.region_types)
        errors.extend(validate_segmentation_regions(self.segmentation_state["regions"]))
        if errors:
            QMessageBox.warning(self, "Sensitivity Parameters", "\n".join(errors))
            return
        self.result_state = deepcopy(self.state)
        self.segmentation_state["valid"] = any(
            channel.get("type", "Off") != "Off" and channel.get("breaks")
            for region in self.segmentation_state["regions"].values()
            for channel in region.get("channels", [])
        )
        self.result_segmentation_state = deepcopy(self.segmentation_state)
        self.result_feature_vector_version = self.feature_vector_version
        self.accept()

"""Display preferences shared by the map, run, review and alignment views."""

from copy import deepcopy
import json
from pathlib import Path

from .qt_compat import QColor


MODE_COLORS = {
    "Primary Threshold": "#73728b",
    "Secondary Threshold": "#e7e300",
    "Do Not Inspect": "#ef6d82",
    "Do Not Report": "#9a7a23",
}


DISPLAY_COLOR_DEFAULTS = {
    "Setup": {
        "Wafer Border": "#222222",
        "Wafer Interior": "#ffffff",
        "Wafer Exterior": "#7d7d7d",
        "Street": "#ffffff",
        "Primary Threshold": MODE_COLORS["Primary Threshold"],
        "Secondary Threshold": MODE_COLORS["Secondary Threshold"],
        "Do Not Inspect": MODE_COLORS["Do Not Inspect"],
        "Valid Die": "#c0c0c0",
        "Invalid Die": "#c00000",
        "Selected Die": "#1456bd",
        "Origin Die": "#38171d",
        "Reticle": "#466e73",
        "Reference die for reticles": "#e00000",
        "Stage Mark": "#d00000",
        "Actual Die Corner": "#31c96b",
        "Marked Site": "#0000ff",
        "Die Definition Grid": "#111111",
        "Edge Exclusion": "#171717",
        "Care Area Corner Mark": "#0000ff",
        "Do Not Report": MODE_COLORS["Do Not Report"],
    },
    "Run": {
        "Valid Die": "#6f7793",
        "Current Die": "#20b9ca",
        "Completed Die": "#18ba42",
        "Aborted Die": "#d64040",
    },
    "Review": {
        "Defect": "#2868d8",
        "Selected Defect": "#ffe000",
        "Marked Defect": "#ff3030",
        "Filtered Defect": "#8f8f8f",
    },
    "Alignment": {
        "Crosshair": "#00d060",
        "Site Marker": "#ff3030",
        "Die Grid": "#f0f0f0",
        "Image Background": "#315f72",
    },
}


def default_display_color_scheme():
    return {"name": "Default", "categories": deepcopy(DISPLAY_COLOR_DEFAULTS)}


def normalized_display_color_scheme(state=None):
    result = default_display_color_scheme()
    if isinstance(state, dict):
        result["name"] = str(state.get("name", "Default"))
        supplied = state.get("categories")
        if isinstance(supplied, dict):
            for category, values in supplied.items():
                if isinstance(values, dict):
                    result["categories"].setdefault(str(category), {}).update(
                        {str(name): str(color) for name, color in values.items()}
                    )
    return result


def serialize_display_color_scheme(state):
    return json.dumps(normalized_display_color_scheme(state), indent=2, sort_keys=True)


def parse_display_color_scheme(text):
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid color preference scheme") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("categories"), dict) or not parsed["categories"]:
        raise ValueError("Invalid color preference scheme.")
    for category, values in parsed["categories"].items():
        if not category.strip() or not isinstance(values, dict) or any(not name.strip() for name in values):
            raise ValueError("Invalid color category or item.")
    result = normalized_display_color_scheme(parsed)
    invalid = [
        f"{category}/{name}"
        for category, values in result["categories"].items()
        for name, color in values.items()
        if not QColor(color).isValid()
    ]
    if invalid:
        raise ValueError(f"invalid colors: {', '.join(invalid)}")
    return result


def display_owner(widget):
    """Dialogs may be top-level windows but still have a parent in the inspection UI."""
    while widget is not None and not hasattr(widget, "display_color_scheme"):
        widget = widget.parentWidget()
    return widget


def display_colors(widget, category, *, full=False):
    """Keep each view's native App Value unless the user chose an override."""
    owner = display_owner(widget)
    if owner is None or not owner.display_color_scheme:
        return {}
    values = owner.display_color_scheme["categories"].get(category, {})
    if full:
        return values
    defaults = DISPLAY_COLOR_DEFAULTS.get(category, {})
    return {key: value for key, value in values.items() if defaults.get(key) != value}


def initial_display_scheme(store):
    from .modules.run_control.models import config_tag, default_config_path

    prefs = store.get_preferences()
    local = store.path.with_name("config.xml")
    filename = config_tag(prefs, "COLOR_PREF_FILE_DISPLAY", "", local)
    if filename:
        path = Path(filename)
        if not path.is_absolute():
            local_path = local.parent / path
            path = local_path if local_path.is_file() else default_config_path().parent / path
        try:
            return parse_display_color_scheme(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            # An unavailable machine default should not prevent opening the application.
            pass
    if prefs.get("display_colors"):
        return normalized_display_color_scheme(prefs["display_colors"])
    return None

"""Puma 9980 CTD 0635632-000 Rev AB. Reference values, not simulated measurements."""

from dataclasses import dataclass


UI_VERSION = "9.8.202.0.3"
MIN_DIE_UM = 1500
MAX_DIE_UM = 41000
MIN_EDGE_UM = 2000
COPY_FILL_MIN_GAP_UM = 1.0  # Simulator fallback when the machine has no configured spacing.
CARE_AREA_DIE_TOLERANCE_UM = 1.0  # Simulator choice per axis. The manual gives no numeric limit.


@dataclass(frozen=True)
class ScanSpec:
    # CTD 7.2–7.5. SEM size bins in nm, in (array, logic) order.
    oblique: tuple[str, str]
    normal: tuple[str, str]
    single_um: float
    multi_um: float
    phx3_wph: int
    phx2_wph: int


SCAN_SPECS = {
    "sL915": ScanSpec(("40-65", "80-120"), ("65-120", "120-260"), 1, 1.25, 46, 44),
    "sL925": ScanSpec(("40-65", "40-80"), ("40-65", "120-260"), 1, 1.25, 38, 37),
    "sL930": ScanSpec(("20-40", "40-80"), ("40-65", "80-120"), 1, 1.25, 27, 26),
    "sL945": ScanSpec(("20-40", "40-80"), ("40-65", "80-120"), 0.75, 1, 22, 22),
    "sL990": ScanSpec(("20-40", "40-80"), ("20-40", "80-120"), 0.75, 1, 19, 19),
    # Optional on the platform, tested on this machine (CTD 10.6, 11.5).
    "sL995": ScanSpec(("20-40", "40-80"), ("20-40", "80-120"), 0.75, 1, 11, 11),
}
SCAN_LINES = tuple(SCAN_SPECS)
DEFAULT_SCAN_LINE = SCAN_LINES[0]  # Simulator choice. CTD specifies no default.
INSPECTION_SAMPLE_RATES = ("2.0", "3.0", "4.0")
NORMAL_SAMPLE_RATE = "3.0"
DEFAULT_LIGHT_LEVEL = 10.0
MIN_LIGHT_LEVEL = 8.0
MAX_LIGHT_LEVEL = 200.0

IRIS_SETTINGS = {
    "OPEN": "Wide open. Maximizes collected light.",
    "FWD": "Collect forward scatter and block backscatter.",
    "BKWD": "Collect backscatter and block forward scatter.",
    "FWD_BKWD": "Collect both forward and backward scatter.",
    "CENTER": "Deploy the Manhattan Blocker on channel 3 under oblique illumination.",
}


def iris_options(pixel_size: str, channel_index: int, incidence_angle: str = "Oblique") -> list[str]:
    """Channel indices are zero-based. SL610 is a legacy open-only pixel size."""
    if str(pixel_size).strip().upper() == "SL610":
        return ["OPEN"]
    return [key for key in IRIS_SETTINGS if key != "CENTER"
            or (channel_index == 2 and incidence_angle == "Oblique")]


def collection_optics(test):
    """Capture inspection optics separately from the live review camera settings."""
    optics = test.get("inspection_optics") or {}
    channels = test.get("channels") or []
    return {
        "pixel_size": scan_line(optics.get("pixel_size", DEFAULT_SCAN_LINE)),
        "incidence_angle": optics.get("incidence_angle", "Oblique"),
        "iris_by_channel": [
            channels[i].get("iris", "OPEN") if i < len(channels) else "OPEN" for i in range(3)
        ],
    }


def scan_line(value):
    """Normalize spelling only. There is no conversion table for older models."""
    text = str(value).strip()
    return next((key for key in SCAN_LINES if key.casefold() == text.casefold()), text)


def scan_error(optics):
    line = scan_line((optics or {}).get("pixel_size", DEFAULT_SCAN_LINE))
    if line not in SCAN_SPECS:
        return f"Unsupported scan line {line}. Select a Puma 9980 Inspection Pixel Size in Tests."
    return ""


def scan_reference(optics):
    """Return the applicable CTD specifications for one test, never a capture cutoff."""
    optics = optics or {}
    line = scan_line(optics.get("pixel_size", DEFAULT_SCAN_LINE))
    spec = SCAN_SPECS.get(line)
    angle = optics.get("incidence_angle", "Oblique")
    if spec is None or angle not in ("Oblique", "Normal"):
        return {}
    array, logic = spec.oblique if angle == "Oblique" else spec.normal
    return {
        "scan_line": line, "incidence_angle": angle,
        "array_nm_at_60_pct": array, "logic_nm_at_60_pct": logic,
        "single_axis_um": spec.single_um, "multi_axis_um": spec.multi_um,
        "np_axis_pixels": 2 if line in ("sL990", "sL995") and angle == "Oblique" else None,
        "phx3_300mm_wph": spec.phx3_wph, "phx2_300mm_wph": spec.phx2_wph,
    }


def scan_description(optics):
    ref = scan_reference(optics)
    if not ref:
        return scan_error(optics) or "No CTD reference for this illumination."
    np = "  ·  NanoPoint ±2 px" if ref["np_axis_pixels"] else ""
    return (
        f"CTD  {ref['scan_line']}  ·  {ref['incidence_angle']}  ·  60% DSW capture target\n"
        f"Array {ref['array_nm_at_60_pct']} nm  ·  Logic {ref['logic_nm_at_60_pct']} nm\n"
        f"Per axis   Single ±{ref['single_axis_um']:g} µm  ·  Multi ±{ref['multi_axis_um']:g} µm{np}\n"
        f"300 mm   PHX 3.x {ref['phx3_300mm_wph']} WPH  ·  PHX 2.x {ref['phx2_300mm_wph']} WPH\n"
        "Throughput assumes full dies, full wafer, 2 mm edge exclusion and no NanoPoint."
    )


def die_size_error(width, height):
    # The simulator uses the pitch rectangle as its recipe die footprint.
    try:
        valid = all(MIN_DIE_UM <= float(side) <= MAX_DIE_UM for side in (width, height))
    except (TypeError, ValueError):
        valid = False
    if not valid:
        return f"X and Y die pitch must each be {MIN_DIE_UM} to {MAX_DIE_UM} µm."
    return ""

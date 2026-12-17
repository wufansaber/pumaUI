"""Named optics files in the simulator's local data directory."""

from copy import deepcopy
import json
import logging
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

from ..machine_profile import DEFAULT_SCAN_LINE, NORMAL_SAMPLE_RATE, SCAN_LINES, scan_line
from .optics import PIXEL_SIZES


def default_inspection_optics_files():
    return {
        name: {
            "pixel_size": DEFAULT_SCAN_LINE, "sample_rate": NORMAL_SAMPLE_RATE,
            "beam_incidence": "Oblique", "polarization": "P-POL", "focus_offset": 0.0,
        }
        for name in ("DefaultAlignmentLowMag", "DefaultInspection")
    }


def validate_name(name, defaults):
    if not name or (len(name) > 21 and name not in defaults):
        raise ValueError("Enter a name of 1 to 21 characters.")
    if (re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith(".")
            or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", name, re.I)):
        raise ValueError("Enter a valid file name without a path.")


class OpticsFiles(dict):
    """A shared catalog. Only seed new directories so deleted defaults stay deleted."""

    def __init__(self, store, kind, defaults):
        super().__init__()
        self.defaults = defaults
        self.kind = kind
        self.directory = None
        if not isinstance(getattr(store, "path", None), Path):
            self.update(deepcopy(defaults))
            return
        directory = store.path.parent / "Optics" / kind
        self.directory = directory
        if not directory.exists():
            self.update(deepcopy(defaults))
            try:
                directory.mkdir(parents=True, exist_ok=True)
                for name, values in defaults.items():
                    self.save(name, values)
            except OSError as error:
                logging.warning("Cannot initialize %s optics files: %s", kind, error)
            return
        for path in directory.glob("*.xml"):
            try:
                validate_name(path.stem, defaults)
                root = ET.parse(path).getroot()
                if root.tag != kind + "Optics":
                    continue
                values = {child.tag: json.loads(child.text) for child in root}
                # Adapt factory profiles from older installations in memory only.
                pixel = values.get("pixel_size")
                if kind == "Inspection":
                    values["pixel_size"] = scan_line(pixel)
                    if path.stem in defaults and pixel == "SL8685":
                        values["pixel_size"] = DEFAULT_SCAN_LINE
                    if path.stem in defaults and values.get("sample_rate") == "3.2(Default)":
                        values["sample_rate"] = NORMAL_SAMPLE_RATE
                elif path.stem in defaults and pixel in ("0.250 (40X)", "0.500 (20X)"):
                    values["pixel_size"] = PIXEL_SIZES[2]
                if not self._valid(values):
                    logging.warning("Incompatible %s optics profile %s", kind, path.name)
                    continue
                self[path.stem] = values
            except (ET.ParseError, ValueError, OSError, TypeError, OverflowError) as error:
                logging.warning("Skipping invalid optics file %s: %s", path, error)

    def _valid(self, values):
        if not math.isfinite(float(values.get("focus_offset", "nan"))):
            return False
        if self.kind == "Review":
            return (
                values.get("pixel_size") in PIXEL_SIZES
                and values.get("imaging_mode") in ("BrightField", "DarkField")
                and 0 <= int(values.get("aperture", -1)) <= 100
                and 0 <= int(values.get("brightfield_aperture", 20)) <= 100
                and 0 <= int(values.get("light_level", -1)) <= 255
                and isinstance(values.get("light_automatic"), bool)
                and 0.001 <= float(values.get("focus_step", 0)) <= 10
            )
        fields = ("pixel_size", "sample_rate", "beam_incidence", "polarization")
        channels = values.get("channels", [])
        return (
            values.get("pixel_size") in SCAN_LINES
            and all(isinstance(values.get(key), str) for key in fields)
            and isinstance(values["focus_offset"], (float, int))
            and isinstance(channels, list)
            and all(
                isinstance(row, list) and len(row) == 7 and all(
                    isinstance(cell, dict) and "checked" in cell and "text" in cell for cell in row
                )
                for row in channels
            )
        )

    def save(self, name, values):
        validate_name(name, self.defaults)
        if any(key != name and key.casefold() == name.casefold() for key in self):
            raise ValueError("Select the existing file name to replace it.")
        if self.directory:
            target = self.directory / (name + ".xml")
            if name not in self and target.exists():
                raise ValueError("This file already exists and could not be loaded.")
            root = ET.Element(self.kind + "Optics")
            for field, value in values.items():
                ET.SubElement(root, field).text = json.dumps(value, ensure_ascii=False, allow_nan=False)
            ET.indent(root)
            stream = NamedTemporaryFile(dir=self.directory, delete=False)
            temporary = Path(stream.name)
            try:
                with stream:
                    ET.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        self[name] = deepcopy(values)

    def delete(self, name):
        if name not in self:
            return
        validate_name(name, self.defaults)
        if self.directory:
            (self.directory / (name + ".xml")).unlink(missing_ok=True)
        del self[name]

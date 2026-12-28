"""Select NP Image groups for the current test without modifying its template draft."""

from copy import deepcopy
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from ...qt_compat import (
    QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QTableWidgetItem, Qt, QVBoxLayout,
)
from ..nanopoint_design import NP_IMAGE
from .nanopoint_search import image_care_group
from .npca import LayoutPreview, _buttons, _check, _table


def _valid_area(area):
    if not isinstance(area, (tuple, list)) or len(area) != 4:
        return False
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in area):
        return False
    x, y, w, h = area
    return x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1 + 1e-12 and y + h <= 1 + 1e-12


def _xml_image_groups(path):
    root = ET.parse(path).getroot()
    steps = {}
    for node in root.iter():
        if node.tag.split("}")[-1].lower() not in ("cag", "careareagroup"):
            continue
        step = node.get("step") or node.get("inspectionStep") or root.get("step") or "Current Step"
        areas = [[float(area.get(key, "")) for key in ("x", "y", "width", "height")]
                 for area in node if area.tag.split("}")[-1].lower() == "area"]
        steps.setdefault(step, []).append(dict(
            name=node.get("name") or node.get("id"), kind=node.get("kind", NP_IMAGE),
            cag_code=int(node.get("code", 0)), areas=areas,
        ))
    return {"device": root.get("device"), "inspection_steps": steps}


def read_image_groups(path, device, threshold):
    """Read simulator component exports. Never substitute a default rectangle for missing POIs."""
    path = Path(path)
    data = (_xml_image_groups(path) if path.suffix.lower() == ".xml"
            else json.loads(path.read_text(encoding="utf-8-sig")))
    if not isinstance(data, dict) or "design_files" in data or data.get("format") == "Puma GDS2CA Component":
        raise ValueError("Select an NP Image Care Area component.")
    if device and data.get("device") and str(data["device"]).casefold() != device.casefold():
        raise ValueError("Select a component for the current recipe device.")
    steps = data.get("inspection_steps") or data.get("steps") or {data.get("inspection_step") or "Current Step": data}
    if not isinstance(steps, dict):
        raise ValueError("Invalid inspection steps.")
    result = {}
    for step, source in steps.items():
        entries = (source.get("groups") or source.get("cags")) if isinstance(source, dict) else source
        if not isinstance(entries, list) or not entries or not isinstance(step, str) or not step.strip():
            raise ValueError("Each inspection step must contain NP Image Care Area groups.")
        names = set()
        groups = []
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("kind", NP_IMAGE) != NP_IMAGE:
                raise ValueError("Only NP Image Care Area groups can be imported here.")
            name = entry.get("name")
            if not isinstance(name, str) or not name.strip() or name.strip().casefold() in names:
                raise ValueError("Group names must be nonempty and unique within a step.")
            name = name.strip()
            names.add(name.casefold())
            areas = entry.get("areas")
            if not isinstance(areas, list) or not areas or not all(map(_valid_area, areas)):
                raise ValueError(f"{name} needs valid rectangles inside the die.")
            code = entry.get("cag_code", 0)
            if type(code) is not int or not 0 <= code <= 32000 or entry.get("requires_rescan"):
                raise ValueError(f"Check the CAG code and rescan status of {name}.")
            groups.append(dict(name=name, kind=NP_IMAGE, source=str(path), inspection_step=step,
                               threshold=threshold, areas=areas, cag_code=code, enabled=True, show=True,
                               registered=True, verified=True, status="OK", requires_rescan=False))
        result[step] = groups
    return result


class NPImageCareAreaSelectionDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setWindowTitle("NP Image Care Area Selection")
        self.resize(760, 470)
        self.threshold = page.state["thresholds"][0]["name"]
        self.sources = {}
        self.candidates = []
        self.result_groups = []
        layout = QVBoxLayout(self)
        form = QGridLayout()
        self.source = QComboBox()
        self.source.setMinimumContentsLength(24)
        self.source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.open_button = QPushButton("Open NPCA...")
        self.open_button.clicked.connect(self._open)
        self.step = QComboBox()
        form.addWidget(QLabel("Source"), 0, 0)
        form.addWidget(self.source, 0, 1)
        form.addWidget(self.open_button, 0, 2)
        form.addWidget(QLabel("Inspection Step"), 1, 0)
        form.addWidget(self.step, 1, 1)
        form.setColumnStretch(1, 1)
        layout.addLayout(form)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Select Care Area Groups"))
        bar.addStretch()
        self.toggle_button = QPushButton("Select/Deselect All")
        self.toggle_button.clicked.connect(self._toggle_all)
        bar.addWidget(self.toggle_button)
        layout.addLayout(bar)
        body = QHBoxLayout()
        self.groups = _table("Care Area Group", "Count", "Selected", "Status")
        for col, width in enumerate((68, 80, 126), 1):
            self.groups.setColumnWidth(col, width)
        body.addWidget(self.groups, 3)
        self.preview = LayoutPreview(page.state["die_size_um"])
        body.addWidget(self.preview, 1)
        layout.addLayout(body, 1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        layout.addLayout(_buttons(self, self._accept))
        self.source.currentIndexChanged.connect(self._source_changed)
        self.step.currentTextChanged.connect(self._show_groups)
        self.groups.itemChanged.connect(self._summary)
        self.sources[""] = {"Current Step": self._template_groups()}
        self.source.addItem(f"{page.test_name} · NP Image Templates", "")

    def _template_groups(self):
        state = self.page.np_image_templates
        if not (state.get("poi_search_complete") and state.get("images_grabbed") and state.get("valid", True)):
            return []
        groups = []
        for template in state.get("templates", []):
            if not template.get("poi_sites") or not template.get("target_id") or not template.get("cag_id"):
                continue
            name = template.get("linked_care_area") or f"CA_{template['name']}"
            group = image_care_group(template, name, self.threshold)
            if group["areas"] and all(map(_valid_area, group["areas"])):
                group["npi_manual"] = True
                groups.append(group)
        return groups

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open NP Image Care Areas", "", "NP Image groups (*.json *.xml)")
        if not path:
            return
        try:
            self.sources[path] = read_image_groups(path, self.page.npca_device, self.threshold)
        except (OSError, ValueError, TypeError, OverflowError, ET.ParseError) as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        if self.source.findData(path) < 0:
            self.source.addItem(Path(path).name, path)
        if self.source.currentData() == path:
            self._source_changed()
        else:
            self.source.setCurrentIndex(self.source.findData(path))

    def _source_changed(self):
        path = self.source.currentData()
        self.source.setToolTip(path or self.source.currentText())
        self.step.blockSignals(True)
        self.step.clear()
        self.step.addItems(list(self.sources[path]))
        self.step.blockSignals(False)
        self._show_groups()

    def _show_groups(self):
        self.candidates = self.sources[self.source.currentData()][self.step.currentText()]
        existing = self.page.state["groups"]
        names = {g["name"].casefold() for g in existing}
        targets = {g.get("target_id") for g in existing if g.get("npi_template")}
        self.groups.blockSignals(True)
        self.groups.setRowCount(len(self.candidates))
        first = True
        for row, group in enumerate(self.candidates):
            duplicate = group["name"].casefold() in names or (
                group.get("target_id") and group["target_id"] in targets)
            self.groups.setItem(row, 0, QTableWidgetItem(group["name"]))
            self.groups.setItem(row, 1, QTableWidgetItem(str(len(group["areas"]))))
            self.groups.setItem(row, 2, _check(first and not duplicate, not duplicate))
            self.groups.setItem(row, 3, QTableWidgetItem("Already present" if duplicate else "Available"))
            if not duplicate:
                first = False
        self.groups.blockSignals(False)
        self.toggle_button.setEnabled(not first)
        self._summary()

    def selected_groups(self):
        return [g for row, g in enumerate(self.candidates)
                if self.groups.item(row, 2).checkState() == Qt.Checked]

    def _toggle_all(self):
        items = [self.groups.item(row, 2) for row in range(len(self.candidates))]
        items = [item for item in items if item.flags() & Qt.ItemIsUserCheckable]
        clear = all(item.checkState() == Qt.Checked for item in items)
        self.groups.blockSignals(True)
        for item in items:
            item.setCheckState(Qt.Unchecked if clear else Qt.Checked)
        self.groups.blockSignals(False)
        self._summary()

    def _summary(self):
        selected = self.selected_groups()
        self.preview.groups = {g["name"]: g for g in selected}
        self.preview.update()
        self.ok_button.setEnabled(bool(selected))
        if self.candidates and not self.toggle_button.isEnabled():
            self.summary.setText("All groups in this step are already present in the current test.")
        elif self.candidates:
            self.summary.setText(f"Selected groups: {len(selected)}    Care Areas: "
                                 f"{sum(len(g['areas']) for g in selected)}")
        else:
            self.summary.setText("No current POI locations. Run Search POI in NP Image Templates "
                                 "and click Finish, or open an NP Image component.")

    def _accept(self):
        if issue := self.page._import_issue(NP_IMAGE):
            QMessageBox.warning(self, self.windowTitle(), issue)
            return
        selected = self.selected_groups()
        if not selected:
            return
        existing = {g["name"].casefold() for g in self.page.state["groups"]}
        names = [g["name"].casefold() for g in selected]
        if existing.intersection(names) or len(set(names)) != len(names):
            QMessageBox.warning(self, self.windowTitle(), "Each Care Area Group needs a unique name.")
            return
        self.result_groups = deepcopy(selected)
        self.accept()

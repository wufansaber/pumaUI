"""Channel Fusion branch of the advanced Algorithm Parameters editor."""
from math import isfinite
from pathlib import Path
from xml.etree import ElementTree as ET

from ...qt_compat import (
    QFileDialog, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, Qt, QVBoxLayout, QWidget,
)
from .sensitivity import DECOUPLED_KEYS


def _table():
    table = QTableWidget(0, 2)
    table.setHorizontalHeaderLabels(["Value", "Parameter"])
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(26)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setStyleSheet("QTableWidget {background:white; gridline-color:#d6d4ce;}")
    return table


def _fixed(text):
    item = QTableWidgetItem(str(text))
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    return item


FILTER_CODES = {"0": "None", "1": "Weak", "2": "Medium", "3": "Strong"}


def _parse(name, text):
    if name == "RunAlgo":
        if text not in ("0", "1"):
            raise ValueError("RunAlgo must be 0 or 1.")
        return text == "1"
    if name == "PostFilter":
        if text in FILTER_CODES.values() or text == "Off":
            return text
        if text not in FILTER_CODES:
            raise ValueError("PostFilter accepts 0 (None), 1 (Weak), 2 (Medium), 3 (Strong) or Off.")
        return FILTER_CODES[text]
    value = float(text)
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative.")
    return value


def _display(name, value):
    if name == "RunAlgo":
        return str(int(value))
    if name == "PostFilter":
        return next((k for k, v in FILTER_CODES.items() if value == v), value)
    return str(value)


class FusionParameters(QWidget):
    """All bindings point into the advanced dialog's private recipe draft."""

    def __init__(self, state, algorithm, selected_region):
        super().__init__()
        layout = QVBoxLayout(self)
        files = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Channel Fusion parameters (*.xml)")
        files.addWidget(self.path)
        for label, action in (("...", self._browse), ("Load XML", self._load), ("Save XML", self._save)):
            button = QPushButton(label)
            button.clicked.connect(action)
            files.addWidget(button)
            if label == "Load XML":
                button.setEnabled(False)
                self.path.textChanged.connect(lambda text, b=button: b.setEnabled(bool(text.strip())))
        layout.addLayout(files)
        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Recipe", "Channel / Region"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.values = _table()
        split.addWidget(self.tree)
        split.addWidget(self.values)
        split.setSizes([385, 500])
        layout.addWidget(split, 4)
        layout.addWidget(QLabel("Static"))
        static = _table()
        static.setRowCount(2)
        for row, key in enumerate(("decouple_channel_fusion", "enhanced_secondary_die")):
            static.setItem(row, 0, _fixed(int(state[key])))
            static.setItem(row, 1, _fixed(key.title().replace("_", "")))
        layout.addWidget(static, 1)
        layout.addWidget(QLabel("PostFilter    0 None    1 Weak    2 Medium    3 Strong      ·      MinDiff = Absmin"))

        self.bindings = {}
        self.regions = list(state["regions"])
        self.leaves = {}
        for algo, section in DECOUPLED_KEYS.items():
            if algo == "Secondary HLAT" and not state["enhanced_secondary_die"]:
                continue
            root = QTreeWidgetItem(self.tree, [algo])
            for branch in ("HLATRecipe", "HLAT_CF_Recipe", "DecoupledCFHLATRecipe"):
                for channel in ([0] if branch == "HLAT_CF_Recipe" else [1, 2, 3]):
                    node = QTreeWidgetItem(root, [branch, f"Ch{channel}" if channel else "Fusion"])
                    for region in self.regions:
                        config = state["regions"][region]["algorithms"][algo]
                        if branch == "HLAT_CF_Recipe":
                            fields = {"RunAlgo": (config, "fusion_run")}
                            fields.update({k: (config["fusion"], k) for k in ("Threshold", "Noise", "MinDiff")})
                        elif branch == "HLATRecipe":
                            values = config["channels"][channel - 1]
                            fields = {k: (values, k) for k in ("Threshold", "Noise", "ABSMIN", "Gradient", "Color")}
                        else:
                            values = state[section][region][channel - 1]
                            fields = {k: (values, k) for k in ("MinDiff", "Gradient", "Noise", "Color")}
                            fields["PostFilter"] = (values, "Postfilter")
                        key = (algo, branch, channel, region)
                        self.bindings[key] = fields
                        leaf = QTreeWidgetItem(node, ["REGION_PARAM_INFO", region])
                        leaf.setData(0, Qt.UserRole, key)
                        self.leaves[key] = leaf
        self.tree.currentItemChanged.connect(self._show)
        self.values.itemChanged.connect(self._change)
        selected = (algorithm, "DecoupledCFHLATRecipe", 1, selected_region)
        self.tree.setCurrentItem(self.leaves[selected])

    def _show(self, item):
        self.current = tuple(item.data(0, Qt.UserRole) or ()) if item else ()
        table = self.values
        table.blockSignals(True)
        table.setRowCount(0)
        if self.current:
            fields = self.bindings[self.current]
            table.setRowCount(1 + len(fields))
            table.setItem(0, 0, _fixed(self.regions.index(self.current[-1])))
            table.setItem(0, 1, _fixed("iRegionId"))
            for row, (name, (target, field)) in enumerate(fields.items(), 1):
                table.setItem(row, 0, QTableWidgetItem(_display(name, target[field])))
                table.setItem(row, 1, _fixed(name))
        table.blockSignals(False)

    def _change(self, item):
        if not item.row() or item.column():
            return
        name = self.values.item(item.row(), 1).text()
        target, field = self.bindings[self.current][name]
        try:
            target[field] = _parse(name, item.text().strip())
        except ValueError as exc:
            QMessageBox.warning(self, "Algorithm Parameters", str(exc))
        self.values.blockSignals(True)
        item.setText(_display(name, target[field]))
        self.values.blockSignals(False)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Channel Fusion Parameters", "", "XML (*.xml)")
        if path:
            self.path.setText(path)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Channel Fusion Parameters",
                                              self.path.text() or "ChannelFusion.xml", "XML (*.xml)")
        if not path:
            return
        root = ET.Element("ChannelFusionParameters")
        for (algo, branch, channel, region), fields in self.bindings.items():
            element = ET.SubElement(root, branch, algorithm=algo, channel=str(channel), region=region)
            for name, (target, field) in fields.items():
                ET.SubElement(element, name).text = _display(name, target[field])
        try:
            ET.indent(root)
            destination = Path(path)
            if not destination.suffix:
                destination = destination.with_suffix(".xml")
            ET.ElementTree(root).write(destination, encoding="utf-8", xml_declaration=True)
            self.path.setText(str(destination))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save XML", str(exc))

    def _load(self):
        updates = []
        try:
            root = ET.parse(self.path.text().strip()).getroot()
            if root.tag != "ChannelFusionParameters" or not len(root):
                raise ValueError("Select a simulator Channel Fusion parameters XML file.")
            for element in root:
                key = (element.attrib["algorithm"], element.tag, int(element.attrib["channel"]), element.attrib["region"])
                fields = self.bindings[key]
                for child in element:
                    target, field = fields[child.tag]
                    updates.append((target, field, _parse(child.tag, (child.text or "").strip())))
            if not updates:
                raise ValueError("This file has no Channel Fusion values.")
        except (ET.ParseError, KeyError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "Load XML", f"Cannot load Channel Fusion parameters. {exc}")
            return
        for target, field, value in updates:
            target[field] = value
        self._show(self.tree.currentItem())

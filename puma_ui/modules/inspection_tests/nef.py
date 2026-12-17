from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree

from ...qt_compat import (
    QAbstractItemView,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QEvent,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QLabel,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPushButton,
    QScrollArea,
    QSize,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ..classifier_icons import _delete_node_icon, _nn_classifier_icon, _nuisance_bin_icon, _starter_tree_icon


def _canonical_key(value) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _metadata_lookup(metadata, *names):
    wanted = {_canonical_key(name) for name in names}
    for key, value in (metadata or {}).items():
        if _canonical_key(key) in wanted and not isinstance(value, (dict, list)):
            return value
    return ""


def _normalized_orientation(value) -> str:
    text = str(value or "").strip()
    compact = _canonical_key(text)
    if not compact:
        return ""
    for marker, orientation in (
        ("270", "Left (270 deg.)"),
        ("180", "Down (180 deg.)"),
        ("90", "Right (90 deg.)"),
        ("0", "Up (0 deg.)"),
    ):
        if marker in compact:
            return orientation
    for marker, orientation in (
        ("left", "Left (270 deg.)"),
        ("down", "Down (180 deg.)"),
        ("right", "Right (90 deg.)"),
        ("up", "Up (0 deg.)"),
    ):
        if marker in compact:
            return orientation
    return text


def default_classifier_decision_tree(classifier_type="ST-NEF"):
    if classifier_type == "iDO":
        return [
            {"id": 1, "parent_id": None, "name": "Rough Code", "type": "Attribute", "branch": ""},
            {"id": 2, "parent_id": 1, "name": "Bin 0", "type": "Output", "branch": "0"},
            {"id": 3, "parent_id": 1, "name": "Classified", "type": "Output", "branch": "1-255"},
        ]
    return [
        {"id": 1, "parent_id": None, "name": "Polarity", "type": "Attribute", "branch": ""},
        {
            "id": 2,
            "parent_id": 1,
            "name": "Nuisance",
            "type": "Output",
            "branch": "Dark",
            "nuisance": True,
        },
        {"id": 3, "parent_id": 1, "name": "Defect", "type": "Output", "branch": "Bright"},
    ]


def _normalized_decision_tree(nodes, classifier_type="ST-NEF"):
    if not isinstance(nodes, list) or not nodes:
        nodes = default_classifier_decision_tree(classifier_type)
    result = []
    identifiers = set()
    for index, value in enumerate(nodes, start=1):
        if not isinstance(value, dict):
            continue
        identifier = value.get("id", index)
        if not isinstance(identifier, (int, str)) or identifier in identifiers:
            identifier = index
            while identifier in identifiers:
                identifier += 1
        identifiers.add(identifier)
        parent = value.get("parent_id")
        result.append(
            {
                "id": identifier,
                "parent_id": parent if isinstance(parent, (int, str)) else None,
                "name": str(value.get("name") or f"Node {index}"),
                "type": str(value.get("type") or "Attribute"),
                "branch": str(value.get("branch", "")),
                **({"rough_code": value["rough_code"]} if "rough_code" in value else {}),
                "nuisance": bool(value.get("nuisance", False)),
            }
        )
    return result or default_classifier_decision_tree(classifier_type)


def _xml_value(element):
    children = list(element)
    if not children:
        return (element.text or "").strip()
    result = dict(element.attrib)
    for child in children:
        value = _xml_value(child)
        if child.tag in result:
            existing = result[child.tag]
            result[child.tag] = existing + [value] if isinstance(existing, list) else [existing, value]
        else:
            result[child.tag] = value
    return result


def _parse_classifier_metadata(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, "Filename only"
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return {}, "Unreadable"
    if not text:
        return {}, "Empty file"
    try:
        if path.suffix.lower() == ".json" or text.startswith(("{", "[")):
            value = json.loads(text)
            return (value if isinstance(value, dict) else {"Tree": value}), "JSON metadata"
        if path.suffix.lower() == ".xml" or text.startswith("<"):
            root = ElementTree.fromstring(text)
            value = _xml_value(root)
            metadata = value if isinstance(value, dict) else {root.tag: value}
            metadata.setdefault("Root", root.tag)
            return metadata, "XML metadata"
    except (json.JSONDecodeError, ElementTree.ParseError):
        return {}, "Metadata parse error"
    metadata = {}
    for line in text.splitlines():
        match = re.match(r"\s*([^:=]+?)\s*[:=]\s*(.*?)\s*$", line)
        if match:
            metadata[match.group(1)] = match.group(2)
    return metadata, "Text metadata" if metadata else "Binary/opaque classifier"


def _normalized_classifier(item) -> dict:
    item = item if isinstance(item, dict) else {}
    kind = "iDO" if str(item.get("type", "")).lower() == "ido" else "ST-NEF"
    metadata = deepcopy(item.get("metadata") or {})
    orientation = _normalized_orientation(
        item.get("orientation")
        or _metadata_lookup(metadata, "orientation", "test orientation", "wafer orientation")
    )
    feature_version = str(
        item.get("feature_vector_version")
        or _metadata_lookup(metadata, "feature vector version", "feature version", "version id")
        or ""
    ).strip()
    rough_code = item.get("rough_code")
    if rough_code in (None, ""):
        rough_code = _metadata_lookup(metadata, "rough code", "roughcode")
    nodes = item.get("decision_tree") or metadata.get("decision_tree") or metadata.get("Tree") or metadata.get("tree")
    return {
        "name": str(item.get("name") or "ST-NEF_Default"),
        "type": kind,
        "enabled": bool(item.get("enabled", True)),
        "keep_nuisance_defects": bool(item.get("keep_nuisance_defects", False)),
        "st_nef": bool(item.get("st_nef", kind == "ST-NEF")),
        "path": str(item.get("path") or ""),
        "orientation": orientation,
        "feature_vector_version": feature_version,
        "rough_code": "" if rough_code is None else str(rough_code).strip(),
        "rough_group": str(item.get("rough_group") or _metadata_lookup(metadata, "rough group") or ""),
        "metadata": metadata,
        "tree": deepcopy(item.get("tree") or metadata.get("Tree") or metadata.get("tree") or {}),
        "decision_tree": _normalized_decision_tree(nodes, kind),
        "apply_nuisance": bool(item.get("apply_nuisance", kind == "ST-NEF")),
        "parse_status": str(item.get("parse_status") or ("Loaded" if metadata else "Filename only")),
    }


def normalize_classifier(classifier):
    return _normalized_classifier(classifier) if classifier else None


def classifier_from_path(path: str, classifier_type: str = "ST-NEF") -> dict:
    clean_path = str(path or "").strip()
    kind = "iDO" if classifier_type == "iDO" else "ST-NEF"
    metadata, parse_status = _parse_classifier_metadata(Path(clean_path)) if clean_path else ({}, "Filename only")
    if classifier_type == "Auto":
        declared = _metadata_lookup(metadata, "classifier type", "type", "root")
        if "nef" not in _canonical_key(declared) and (
            "ido" in _canonical_key(declared) or ".ido" in Path(clean_path.lower()).suffixes
            or _metadata_lookup(metadata, "rough code") != ""
        ):
            kind = "iDO"
    name = str(
        _metadata_lookup(metadata, "classifier name", "name")
        or (Path(clean_path).stem if clean_path else "")
    ).strip()
    return _normalized_classifier({
        "name": name,
        "type": kind,
        "st_nef": kind == "ST-NEF",
        "path": clean_path,
        "metadata": metadata,
        "parse_status": parse_status,
    })


def default_nef_state():
    return {
        "setup_name": "",
        "classifiers": [],
        "keep_nuisance_defects": False,
        "auto_refresh": True,
        "saved_setups": {},
    }


def normalize_nef_state(state):
    result = default_nef_state()
    if isinstance(state, dict):
        result.update(deepcopy(state))
    classifiers = []
    for item in result.get("classifiers", []):
        if not isinstance(item, dict):
            continue
        classifiers.append(_normalized_classifier({
            "keep_nuisance_defects": bool(result.get("keep_nuisance_defects")), **item,
        }))
    result["classifiers"] = classifiers
    result["saved_setups"] = deepcopy(result.get("saved_setups") or {})
    return result


def classifier_compatibility_errors(classifier, test_orientation="", feature_vector_version=""):
    classifier = _normalized_classifier(classifier)
    errors = []
    orientation = classifier.get("orientation", "")
    if test_orientation and orientation and orientation != test_orientation:
        errors.append(
            f"{classifier['name']} orientation {orientation} does not match Test orientation {test_orientation}"
        )
    classifier_version = classifier.get("feature_vector_version", "")
    if feature_vector_version and classifier_version and classifier_version != feature_vector_version:
        errors.append(
            f"{classifier['name']} Feature Vector version {classifier_version} does not match recipe version {feature_vector_version}"
        )
    return errors


def validate_nef_state(state, test_orientation="", feature_vector_version="", maximum_classifiers=5):
    state = normalize_nef_state(state)
    errors = []
    classifiers = state["classifiers"]
    if len(classifiers) > maximum_classifiers:
        limit = "five" if maximum_classifiers == 5 else str(maximum_classifiers)
        errors.append(f"No more than {limit} NEF/iDO classifiers may be attached")
    if any(not item["name"].strip() for item in classifiers):
        errors.append("Every NEF classifier requires a name")
    for classifier in classifiers:
        if not classifier["enabled"]:
            continue
        errors.extend(
            classifier_compatibility_errors(
                classifier,
                test_orientation,
                feature_vector_version,
            )
        )
    return errors


def _add_tree_value(parent, label, value):
    item = QTreeWidgetItem([str(label), "" if isinstance(value, (dict, list)) else str(value)])
    parent.addChild(item)
    if isinstance(value, dict):
        for key, child in value.items():
            _add_tree_value(item, key, child)
    elif isinstance(value, list):
        for index, child in enumerate(value, start=1):
            _add_tree_value(item, f"Item {index}", child)
    return item


def populate_classifier_tree(tree, classifier):
    classifier = _normalized_classifier(classifier)
    tree.clear()
    root = QTreeWidgetItem([classifier["name"], classifier["type"]])
    tree.addTopLevelItem(root)
    for label, key in (
        ("Path", "path"),
        ("Orientation", "orientation"),
        ("Feature Vector Version", "feature_vector_version"),
        ("Rough Code", "rough_code"),
        ("Read Status", "parse_status"),
    ):
        _add_tree_value(root, label, classifier.get(key) or "-")
    metadata = classifier.get("tree") or classifier.get("metadata") or {}
    if metadata:
        _add_tree_value(root, "Classifier Tree", metadata)
    tree.expandAll()


def _setup_icon(kind):
    """Small file and ordering glyphs from the Nuisance Filter Setup toolbar."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#161616"), 2))
    if kind in ("up", "down"):
        if kind == "down":
            p.translate(32, 32)
            p.rotate(180)
        arrow = QPainterPath()
        arrow.moveTo(16, 2)
        for x, y in ((30, 16), (22, 16), (22, 29), (10, 29), (10, 16), (2, 16)):
            arrow.lineTo(x, y)
        arrow.closeSubpath()
        p.setPen(QColor("#4872ad"))
        p.setBrush(QColor("#4888eb"))
        p.drawPath(arrow)
        p.setPen(QPen(QColor("#a5caff"), 2))
        p.drawLine(7, 14, 16, 5)
        p.drawLine(16, 5, 25, 14)
    elif kind == "save":
        p.setBrush(QColor("#868220"))
        p.drawRect(3, 3, 26, 26)
        p.setBrush(QColor("#f8f8f0"))
        p.drawRect(7, 3, 18, 13)
        p.drawRect(9, 20, 14, 9)
        p.fillRect(12, 21, 4, 7, Qt.black)
    else:
        paper = QPainterPath()
        paper.moveTo(4, 29)
        for x, y in ((4, 3), (19, 3), (28, 12), (28, 29)):
            paper.lineTo(x, y)
        p.setBrush(Qt.white)
        p.drawPath(paper)
        p.drawLine(19, 3, 19, 12)
        p.drawLine(19, 12, 28, 12)
        if kind == "delete":
            p.setPen(QPen(QColor("#ae0c0c"), 4))
            p.drawLine(4, 5, 27, 26)
            p.drawLine(27, 5, 4, 26)
    p.end()
    icon = QIcon(pixmap)
    if kind in ("save", "delete"):
        icon.addPixmap(pixmap, QIcon.Disabled)
    return icon


def _icon_button(label, kind, callback, size=22):
    button = QToolButton()
    button.setAccessibleName(label)
    button.setToolTip(label)
    button.setIcon(_setup_icon(kind))
    button.setIconSize(QSize(size, size))
    button.setFixedSize(size + 6, size + 6)
    button.setAutoRaise(True)
    button.clicked.connect(callback)
    return button


class _ClassifierRowDelegate(QStyledItemDelegate):
    """Keep all three checkmarks legible against the dark selected row."""

    def paint(self, painter, option, index):
        painter.save()
        selected = bool(option.state & QStyle.State_Selected)
        painter.fillRect(option.rect, QColor("#0c286a") if selected else Qt.white)
        x = option.rect.left() + 3 if index.column() == 0 else option.rect.center().x() - 7
        y = option.rect.center().y() - 7
        painter.setPen(QColor("#777777"))
        painter.setBrush(Qt.white)
        painter.drawRect(x, y, 14, 14)
        if self.parent().item(index.row(), index.column()).checkState() == Qt.Checked:
            painter.setPen(QPen(Qt.black, 2))
            painter.drawLine(x + 3, y + 7, x + 6, y + 10)
            painter.drawLine(x + 6, y + 10, x + 11, y + 4)
        if index.column() == 0:
            font = option.font
            font.setBold(selected)
            painter.setFont(font)
            painter.setPen(Qt.white if selected else Qt.black)
            area = option.rect.adjusted(20, 0, -3, 0)
            title = painter.fontMetrics().elidedText(index.data(), Qt.ElideRight, area.width())
            painter.drawText(area, Qt.AlignLeft | Qt.AlignVCenter, title)
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            if event.button() != Qt.LeftButton:
                return False
            if index.column() == 0 and event.pos().x() > option.rect.left() + 19:
                return False
            if event.type() == QEvent.MouseButtonRelease:
                item = self.parent().item(index.row(), index.column())
                item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)
            return True
        return super().editorEvent(event, model, option, index)


class ClassifierTreeCanvas(QWidget):
    """Read-only preview of the attached classifier. Keep each subtree's leaves together."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_nodes([])

    def set_nodes(self, nodes):
        self.nodes = nodes
        children = {}
        for node in nodes:
            children.setdefault(node["parent_id"], []).append(node["id"])
        self.positions = {}
        leaves = 0
        # Post-order traversal centers each split above its child branches.
        stack = [(root, 0, False) for root in reversed(children.get(None, []))]
        while stack:
            key, level, placed = stack.pop()
            if placed:
                xs = [self.positions[k][0] for k in children[key]]
                self.positions[key] = ((min(xs) + max(xs)) / 2, level)
            elif key in children:
                stack.append((key, level, True))
                stack.extend((k, level + 1, False) for k in reversed(children[key]))
            else:
                self.positions[key] = (leaves + 0.5, level)
                leaves += 1
        self.columns = max(1, leaves)
        depth = max((level for _, level in self.positions.values()), default=0)
        self.setMinimumSize(self.columns * 70 + 12, depth * 80 + 84)
        self.update()

    @staticmethod
    def _label(p, x, y, text, width):
        text = p.fontMetrics().elidedText(str(text), Qt.ElideRight, width - 8)
        width = min(width, p.fontMetrics().horizontalAdvance(text) + 10)
        p.setPen(QColor("#9b9a90"))
        p.setBrush(QColor("#fffef1"))
        p.drawRoundedRect(x - width // 2, y - 10, width, 20, 3, 3)
        p.setPen(QColor("#282828"))
        p.drawText(x - width // 2, y - 10, width, 20, Qt.AlignCenter, text)

    @staticmethod
    def _bucket(p, x, y):
        for offset in range(-10, 11):
            shade = 245 - 13 * abs(offset + 2)
            p.setPen(QColor(shade, shade, shade))
            p.drawLine(x + offset, y - 10, x + round(offset * .72), y + 11)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.black)
        p.drawEllipse(x - 11, y - 13, 22, 6)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), Qt.white)
            p.setRenderHint(QPainter.Antialiasing)
            step = self.width() / self.columns
            points = {key: (round(col * step), 31 + level * 80)
                      for key, (col, level) in self.positions.items()}
            for node in self.nodes:
                if node["id"] not in points or node["parent_id"] not in points:
                    continue
                x, y = points[node["id"]]
                px, py = points[node["parent_id"]]
                angle = math.atan2(y - py, x - px)
                p.save()
                p.translate(px, py)
                p.rotate(math.degrees(angle))
                end = math.hypot(x - px, y - py) - 18
                p.setPen(QPen(QColor("#d7d8ff"), 5))
                p.drawLine(16, 0, round(end - 8), 0)
                tip = QPainterPath()
                tip.moveTo(end, 0)
                tip.lineTo(end - 14, -7)
                tip.lineTo(end - 14, 7)
                p.fillPath(tip, QColor("#d7d8ff"))
                p.restore()
                if node["branch"]:
                    self._label(p, x, y - 39, node["branch"], min(114, int(step) - 6))
            for node in self.nodes:
                if node["id"] not in points:
                    continue
                x, y = points[node["id"]]
                if node["parent_id"] is None and node["type"] != "Output":
                    p.setBrush(QColor("#adbcd5"))
                    p.setPen(QColor("#6178a1"))
                    p.drawEllipse(x - 14, y - 14, 28, 28)
                else:
                    self._bucket(p, x, y)
                if node["type"] != "Output":
                    width = min(100, int(step) - 8)
                    side = 1 if x + width + 20 < self.width() else -1
                    self._label(p, x + side * (18 + width // 2), y, node["name"], width)
                if node["nuisance"]:
                    p.setPen(QColor("#e00000"))
                    p.drawText(x - 40, y + 13, 80, 18, Qt.AlignCenter, "Nuisance")
        finally:
            p.end()


class NuisanceFilterSetupDialog(QDialog):
    def __init__(self, state=None, parent=None, *, maximum_classifiers=5):
        super().__init__(parent)
        self.maximum_classifiers = maximum_classifiers
        self.state = normalize_nef_state(state)
        self.result_state = None
        self.setWindowTitle("Nuisance Filter Setup")
        self.resize(1000, 650)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.setStyleSheet("""
            QFrame#nefPane { border: 2px inset #edeae0; background: #d4d1c9; }
            QTableWidget { background: #d4d1c9; gridline-color: #777; }
            QHeaderView::section { padding: 1px; font-size: 12px; font-weight: bold; color: black; }
            QToolButton { border: 1px solid transparent; padding: 0; background: transparent; }
            QToolButton:enabled:hover { border: 1px outset white; }
            QToolButton:pressed { border: 1px inset white; }
            QToolBar { background: #d4d1c9; border-bottom: 1px solid #888; spacing: 4px; }
            QToolBar QToolButton { padding: 3px; }
            QToolBar::separator { width: 2px; background: #999; }
            QComboBox { min-height: 22px; padding: 1px; }
            QPushButton { min-height: 24px; padding: 2px 10px; }
        """)
        root = QVBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)
        list_panel = QFrame()
        list_panel.setObjectName("nefPane")
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(10, 17, 9, 6)
        splitter.addWidget(list_panel)

        top = QHBoxLayout()
        top.setSpacing(2)
        self.saved = QComboBox()
        self.saved.setEditable(True)
        self.saved.setInsertPolicy(QComboBox.NoInsert)
        self.saved.setCompleter(None)
        self.saved.setFixedWidth(195)
        self.saved.setAccessibleName("Setup Name")
        self.saved.setToolTip("Enter a setup name or select a saved configuration.")
        self.saved.addItems(sorted(self.state["saved_setups"]))
        self.setup_name = self.saved.lineEdit()
        name = self.state["setup_name"]
        self.saved.setCurrentIndex(self.saved.findText(name))
        self.saved.setEditText(name)
        self.save_button = _icon_button("Save Setup", "save", self._save_setup)
        self.delete_setup_button = _icon_button("Delete Setup", "delete", self._delete_setup)
        self.clear_button = _icon_button("Clear Classifier List", "clear", self._clear)
        self.saved.currentIndexChanged.connect(self._load_setup)
        self.saved.editTextChanged.connect(self._update_setup_actions)
        self._update_setup_actions()
        for widget in (self.saved, self.save_button, self.delete_setup_button, self.clear_button):
            top.addWidget(widget)
        top.addStretch()
        list_layout.addLayout(top)

        add_row = QHBoxLayout()
        add_row.setSpacing(2)
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self._add)
        self.add_button.setToolTip("Open an ST-NEF or iDO classifier file.")
        self.remove_button = QPushButton("Delete")
        self.remove_button.clicked.connect(self._remove)
        self.remove_button.setToolTip("Remove the selected classifier from the list.")
        for button in (self.add_button, self.remove_button):
            button.setAutoDefault(False)
            button.setFixedWidth(75)
            add_row.addWidget(button)
        add_row.addStretch()
        list_layout.addLayout(add_row)
        list_layout.addSpacing(10)

        table_row = QHBoxLayout()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Classifier", "Keep Nuisance\nDefects", "ST-NEF"])
        self.table.horizontalHeaderItem(0).setToolTip("Checked classifiers run from top to bottom.")
        self.table.horizontalHeaderItem(1).setToolTip("Save nuisance defects from this ST-NEF in Lot Results.")
        self.table.horizontalHeaderItem(2).setToolTip("Check for nuisance filtering. Leave unchecked for iDO binning.")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(1, 120)
        self.table.setColumnWidth(2, 68)
        self.table.setMinimumWidth(320)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setItemDelegate(_ClassifierRowDelegate(self.table))
        self.table.currentCellChanged.connect(self._show_selected_classifier)
        self.table.itemChanged.connect(self._row_changed)
        table_row.addWidget(self.table, 1)
        arrows = QVBoxLayout()
        arrows.addStretch()
        self.up_button = _icon_button("Move Up", "up", lambda: self._move(-1), 32)
        self.down_button = _icon_button("Move Down", "down", lambda: self._move(1), 32)
        arrows.addWidget(self.up_button)
        arrows.addWidget(self.down_button)
        arrows.addStretch()
        table_row.addLayout(arrows)
        list_layout.addLayout(table_row, 1)

        tree_panel = QFrame()
        tree_panel.setObjectName("nefPane")
        tree_layout = QVBoxLayout(tree_panel)
        tree_layout.setContentsMargins(5, 5, 5, 5)
        tree_layout.setSpacing(0)
        # This is a viewer. Editing a classifier belongs to the Review editor.
        toolbar = QToolBar()
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        toolbar.addAction(_starter_tree_icon(), "Starter Tree")
        toolbar.addSeparator()
        toolbar.addAction(_nn_classifier_icon(), "NN Classifier ▼")
        toolbar.addAction(_delete_node_icon(), "Delete")
        toolbar.addSeparator()
        toolbar.addAction(_nuisance_bin_icon(), "").setToolTip("Nuisance")
        toolbar.addSeparator()
        toolbar.setEnabled(False)
        tree_layout.addWidget(toolbar)
        self.tree_canvas = ClassifierTreeCanvas()
        self.viewer = QScrollArea()
        self.viewer.setFrameShape(QFrame.NoFrame)
        self.viewer.setWidgetResizable(True)
        self.viewer.setWidget(self.tree_canvas)
        tree_layout.addWidget(self.viewer, 1)
        tree_options = QHBoxLayout()
        tree_options.setContentsMargins(6, 6, 6, 4)
        self.auto_refresh = QCheckBox("Auto Refresh")
        self.apply_nuisance = QCheckBox("Apply Nuisance")
        for box in (self.auto_refresh, self.apply_nuisance):
            box.setChecked(True)
            box.setEnabled(False)
            tree_options.addWidget(box)
        tree_options.addStretch()
        tree_layout.addLayout(tree_options)
        splitter.addWidget(tree_panel)
        splitter.setSizes([515, 465])

        footer = QHBoxLayout()
        footer.addStretch()
        for label, callback in (("OK", self._finish), ("Cancel", self.reject)):
            button = QPushButton(label)
            button.setFixedWidth(100)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            footer.addWidget(button)
        root.addLayout(footer)
        self._populate(self.state["classifiers"])

    def _populate(self, classifiers, selected=0):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row, classifier in enumerate(classifiers):
            self.table.insertRow(row)
            for column, key in enumerate(("enabled", "keep_nuisance_defects", "st_nef")):
                item = QTableWidgetItem()
                if column == 0:
                    item.setText(classifier["name"])
                    item.setData(Qt.UserRole, classifier)
                    item.setToolTip(classifier.get("path") or classifier["name"])
                item.setCheckState(Qt.Checked if classifier[key] else Qt.Unchecked)
                self.table.setItem(row, column, item)
        if classifiers:
            self.table.setCurrentCell(min(selected, len(classifiers) - 1), 0)
        self.table.blockSignals(False)
        self._show_selected_classifier()

    def _row_changed(self, item):
        if item.column() != 2:
            return
        name = self.table.item(item.row(), 0)
        classifier = name.data(Qt.UserRole)
        filtering = item.checkState() == Qt.Checked
        kind = "ST-NEF" if filtering else "iDO"
        if classifier["decision_tree"] == _normalized_decision_tree(None, classifier["type"]):
            classifier["decision_tree"] = _normalized_decision_tree(None, kind)
        classifier.update(type=kind, st_nef=filtering, apply_nuisance=filtering)
        name.setData(Qt.UserRole, classifier)
        if item.row() == self.table.currentRow():
            self._show_selected_classifier()

    def _rows(self):
        result = []
        for row in range(self.table.rowCount()):
            classifier = self.table.item(row, 0).data(Qt.UserRole)
            for column, key in enumerate(("enabled", "keep_nuisance_defects", "st_nef")):
                classifier[key] = self.table.item(row, column).checkState() == Qt.Checked
            result.append(classifier)
        return result

    def _show_selected_classifier(self):
        row = self.table.currentRow()
        rows = self._rows()
        self.clear_button.setEnabled(bool(rows))
        self.remove_button.setEnabled(row >= 0)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < len(rows) - 1)
        if 0 <= row < len(rows):
            classifier = rows[row]
            self.tree_canvas.set_nodes(classifier["decision_tree"])
            self.viewer.horizontalScrollBar().setValue(0)
            self.viewer.verticalScrollBar().setValue(0)
            detail = classifier["parse_status"]
            if classifier["decision_tree"] == _normalized_decision_tree(None, classifier["type"]):
                detail += "\nUsing the simulator's default tree."
            self.tree_canvas.setToolTip(f"{classifier['name']} ({classifier['type']})\n{detail}")
            self.apply_nuisance.setChecked(classifier["apply_nuisance"])
        else:
            self.tree_canvas.set_nodes([])
            self.tree_canvas.setToolTip("")
            self.apply_nuisance.setChecked(False)

    def _add(self):
        if self.table.rowCount() >= self.maximum_classifiers:
            QMessageBox.warning(
                self, "Nuisance Filter Setup",
                f"No more than {self.maximum_classifiers} classifiers may be attached.",
            )
            return
        path, _selected = QFileDialog.getOpenFileName(
            self, "Open", "", "Classifier Files (*.NGCls *.nef *.ido *.xml *.json);;All Files (*)",
        )
        if path:
            rows = self._rows()
            rows.append(classifier_from_path(path, "Auto"))
            self._populate(rows, len(rows) - 1)

    def _remove(self):
        row = self.table.currentRow()
        if row >= 0:
            rows = self._rows()
            rows.pop(row)
            self._populate(rows, row)

    def _clear(self):
        # Keep the name for Save. Reselecting the saved entry restores its snapshot.
        name = self.saved.currentText()
        self.saved.setCurrentIndex(-1)
        self.saved.setEditText(name)
        self._populate([])

    def _move(self, direction):
        row = self.table.currentRow()
        target = row + direction
        if row < 0 or target < 0 or target >= self.table.rowCount():
            return
        rows = self._rows()
        rows[row], rows[target] = rows[target], rows[row]
        self._populate(rows, target)

    def _configuration(self):
        rows = self._rows()
        return {
            "classifiers": rows,
            "keep_nuisance_defects": any(
                c["enabled"] and c["st_nef"] and c["keep_nuisance_defects"] for c in rows
            ),
            "auto_refresh": self.auto_refresh.isChecked(),
        }

    def _update_setup_actions(self):
        name = self.saved.currentText().strip()
        self.save_button.setEnabled(bool(name))
        self.delete_setup_button.setEnabled(name in self.state["saved_setups"])

    def _save_setup(self):
        name = self.saved.currentText().strip()
        if not name:
            return
        self.state["saved_setups"][name] = self._configuration()
        self.saved.blockSignals(True)
        if self.saved.findText(name) < 0:
            self.saved.addItem(name)
        self.saved.setCurrentIndex(self.saved.findText(name))
        self.saved.setEditText(name)
        self.saved.blockSignals(False)
        self._update_setup_actions()

    def _load_setup(self, index):
        if index >= 0:
            state = normalize_nef_state(self.state["saved_setups"][self.saved.itemText(index)])
            self._populate(state["classifiers"])

    def _delete_setup(self):
        name = self.saved.currentText().strip()
        if name not in self.state["saved_setups"]:
            return
        del self.state["saved_setups"][name]
        self.saved.blockSignals(True)
        self.saved.removeItem(self.saved.findText(name))
        self.saved.setCurrentIndex(-1)
        self.saved.clearEditText()
        self.saved.blockSignals(False)
        self._update_setup_actions()
        self._populate([])

    def _finish(self):
        state = {
            **self._configuration(),
            "setup_name": self.setup_name.text().strip(),
            "saved_setups": deepcopy(self.state["saved_setups"]),
        }
        errors = validate_nef_state(state, maximum_classifiers=self.maximum_classifiers)
        if errors:
            QMessageBox.warning(self, "Nuisance Filter Setup", "\n".join(errors))
            return
        self.result_state = normalize_nef_state(state)
        self.accept()


class IdoClassifierDialog(QDialog):
    def __init__(self, classifier=None, test_orientation="", feature_vector_version="3.0A", parent=None):
        super().__init__(parent)
        self.classifier = _normalized_classifier(classifier) if classifier else None
        self.result_classifier = None
        self.test_orientation = test_orientation
        self.feature_vector_version = feature_vector_version
        self.setWindowTitle("Please Select a Classifier for iDO")
        self.resize(650, 470)
        root = QVBoxLayout(self)
        summary = QLabel(
            f"Test Orientation: {test_orientation or '-'}    "
            f"Feature Vector Version: {feature_vector_version or '-'}"
        )
        root.addWidget(summary)
        actions = QHBoxLayout()
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear)
        actions.addWidget(browse)
        actions.addWidget(clear)
        actions.addStretch(1)
        root.addLayout(actions)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Classifier Tree", "Value"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        root.addWidget(self.tree, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        footer = QHBoxLayout()
        footer.addStretch(1)
        ok = QPushButton("Open")
        ok.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(ok)
        footer.addWidget(cancel)
        root.addLayout(footer)
        self._refresh()

    def _browse(self):
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Please Select a Classifier for iDO",
            "",
            "iDO Classifier Files (*.ido *.json *.xml);;All Files (*)",
        )
        if path:
            self.classifier = classifier_from_path(path, "iDO")
            self._refresh()

    def _clear(self):
        self.classifier = None
        self._refresh()

    def _refresh(self):
        self.tree.clear()
        if not self.classifier:
            self.status.setText("No iDO classifier selected.")
            return
        populate_classifier_tree(self.tree, self.classifier)
        errors = classifier_compatibility_errors(
            self.classifier,
            self.test_orientation,
            self.feature_vector_version,
        )
        self.status.setText("\n".join(errors) if errors else "Classifier settings match the current Test.")

    def _finish(self):
        if not self.classifier:
            QMessageBox.warning(self, "iDO Classifier", "Select an iDO classifier first.")
            return
        errors = classifier_compatibility_errors(
            self.classifier,
            self.test_orientation,
            self.feature_vector_version,
        )
        if errors:
            QMessageBox.warning(self, "iDO Classifier", "\n".join(errors))
            return
        self.result_classifier = deepcopy(self.classifier)
        self.accept()

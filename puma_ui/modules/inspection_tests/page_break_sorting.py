"""Size-based Page Break grouping and its non-destructive preview."""

from copy import deepcopy
from dataclasses import dataclass
import math

from ...qt_compat import (
    QAbstractItemView, QDialog, QDoubleSpinBox, QFrame, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QMenu, QPushButton, QTableWidget, QTableWidgetItem, Qt, QVBoxLayout,
)


def is_page_break_group(group):
    return group.get("kind") in {"Horizontal Page Break", "Vertical Page Break"}


@dataclass
class _Subgroup:
    source: int
    size_um: float
    areas: list


def _selection(groups, indexes):
    selected = sorted(set(indexes))
    if not selected or any(not 0 <= i < len(groups) or not is_page_break_group(groups[i]) for i in selected):
        raise ValueError("Select one or more Page Break groups.")
    return selected


def _size_rows(groups, indexes, die_size_um):
    rows = []
    for i in _selection(groups, indexes):
        group = groups[i]
        axis = 0 if group["kind"] == "Vertical Page Break" else 1
        scale = float(die_size_um[axis])
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError("Check the die dimensions before sorting Page Breaks.")
        by_size = {}
        for area in group.get("areas", []):
            # Remove floating-point noise from subtracting opposite boundary coordinates.
            size = round(float(area[axis + 2]) * scale, 9)
            if not math.isfinite(size) or size <= 0:
                raise ValueError("Page Break sizes must be positive.")
            by_size.setdefault(size, []).append(area)
        rows.extend(_Subgroup(i, size, areas) for size, areas in by_size.items())
    if not rows:
        raise ValueError("The selected groups contain no Page Breaks.")
    return sorted(rows, key=lambda row: row.size_um)


def _scope(group):
    # Never transfer a band to another ACA or silently change its inspection mask.
    return group.get("parent"), group["kind"], group.get("enabled", True)


def _size_assignments(groups, rows, separation_um):
    separation = float(separation_um)
    if not math.isfinite(separation) or separation < 0:
        raise ValueError("Enter a non-negative size separation.")
    current = {}
    numbers = []
    for number, row in enumerate(rows, 1):
        key = _scope(groups[row.source])
        # Compare against the smallest member, not the previous band in a chain.
        if key not in current or row.size_um - current[key][0] > separation + 1e-9:
            current[key] = row.size_um, number
        numbers.append(current[key][1])
    return numbers


def _regroup(groups, rows, numbers):
    buckets = {}
    for row, number in enumerate(numbers, 1):
        buckets.setdefault(number, []).append(row)
    replacements = {}
    selected = {row.source for row in rows}
    used = {g.get("name") for i, g in enumerate(groups) if i not in selected}
    first = {}
    for index in sorted(selected):
        first.setdefault(_scope(groups[index]), index)
    for number, members in sorted(buckets.items()):
        if number not in members:
            raise ValueError(f"Group {number} must be one of the subgroups being combined.")
        base = groups[rows[number - 1].source]
        scope = _scope(base)
        if any(_scope(groups[rows[m - 1].source]) != scope for m in members):
            raise ValueError("Combine only bands with the same ACA, orientation and Enabled state.")
        prefix = f"{base.get('parent', '')} {base['kind']}".strip()
        name = f"{prefix} {number}"
        suffix = 2
        while name in used:
            name = f"{prefix} {number} ({suffix})"
            suffix += 1
        used.add(name)
        areas = [area for m in members for area in rows[m - 1].areas]
        combined = dict(base, name=name, areas=areas, threshold="Do Not Inspect", do_not_inspect=True)
        replacements.setdefault(first[scope], []).append(combined)

    result = []
    for index, group in enumerate(groups):
        if index in selected:
            result.extend(replacements.get(index, []))
        else:
            result.append(group)
    return deepcopy(result)


def sort_page_break_groups(groups, indexes, separation_um, die_size_um=(5100.0, 16600.0)):
    rows = _size_rows(groups, indexes, die_size_um)
    return _regroup(groups, rows, _size_assignments(groups, rows, separation_um))


def combine_page_break_groups(groups, indexes, group_numbers):
    selected = _selection(groups, indexes)
    rows = [_Subgroup(i, 0, groups[i].get("areas", [])) for i in selected]
    numbers = [_group_number(group_numbers.get(i, n)) for n, i in enumerate(selected, 1)]
    return _regroup(groups, rows, numbers)


def _group_number(value):
    text = str(value).strip()
    if not text.isdecimal() or len(text) > 9 or int(text) < 1:
        raise ValueError("Enter a positive whole number in the Groups column.")
    return int(text)


def _combine_assignments(numbers, selected):
    """Combine selected one-based subgroups without pulling in unselected siblings."""
    target = max(selected)
    remaining = {}
    for row, number in enumerate(numbers, 1):
        if row in selected:
            numbers[row - 1] = target
        elif number in selected:
            # The old group's representative moved. Keep the remaining rows together.
            numbers[row - 1] = remaining.setdefault(number, row)
    return numbers


class PageBreakSortingDialog(QDialog):
    def __init__(self, groups=None, indexes=None, parent=None, *, die_size_um=None):
        super().__init__(parent)
        self.setWindowTitle("Page Break Sorting")
        self.resize(620, 420)
        self.source_groups = groups or []
        self.indexes = list(indexes or [])
        self.result_groups = None
        self.manual = False
        self.canvas = getattr(parent, "canvas", None)
        dimensions = die_size_um or getattr(parent, "state", {}).get("die_size_um", (5100, 16600))
        error = ""
        try:
            self.rows = _size_rows(self.source_groups, self.indexes, dimensions)
        except ValueError as exc:
            self.rows = []
            error = str(exc)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        label = QLabel("Size Separation Between\nPage Breaks (µm)")
        self.separation = QDoubleSpinBox()
        self.separation.setAccessibleName("Size Separation Between Page Breaks (µm)")
        self.separation.setDecimals(3)
        self.separation.setRange(0, 10000)
        self.separation.setSingleStep(.1)
        self.separation.setValue(.5)
        self.separation.setMinimumWidth(112)
        label.setBuddy(self.separation)
        self.update_button = QPushButton("Update")
        self.update_button.setDefault(True)
        controls.addWidget(label)
        controls.addWidget(self.separation)
        controls.addWidget(self.update_button)
        controls.addStretch()
        layout.addLayout(controls)

        box = QGroupBox("Sorted Groups")
        body = QVBoxLayout(box)
        table = self.assignment_table = QTableWidget(len(self.rows), 5)
        table.setHorizontalHeaderLabels(["", "SubGroups", "Count", "Size (µm)", "Groups"])
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(28)
        header = table.horizontalHeader()
        header.setMinimumSectionSize(24)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column, width in ((0, 30), (2, 70), (3, 116), (4, 88)):
            table.setColumnWidth(column, width)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        table.cellClicked.connect(self._edit_number)
        self.group_menu = QMenu(table)
        self.combine_action = self.group_menu.addAction("Combine Groups")
        self.combine_action.triggered.connect(self._combine_selected)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(self._show_group_menu)
        table.horizontalHeaderItem(4).setToolTip("Enter the number of a subgroup in the set to combine.")
        for r, row in enumerate(self.rows):
            group = self.source_groups[row.source]
            vertical = group["kind"] == "Vertical Page Break"
            tag = "VerPB" if vertical else "HorPB"
            name = f"{tag}_{row.size_um:.1f}_{r + 1}"
            hint = f"{group['name']} · {'Width' if vertical else 'Height'} · Subgroup {r + 1}"
            swatch = QFrame()
            swatch.setAttribute(Qt.WA_TransparentForMouseEvents)
            table.setCellWidget(r, 0, swatch)
            for column, value in enumerate(("", name, str(len(row.areas)), f"{row.size_um:.4f}", str(r + 1))):
                cell = QTableWidgetItem(value)
                cell.setToolTip(hint)
                if column != 1:
                    cell.setTextAlignment(Qt.AlignCenter)
                if column != 4:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                table.setItem(r, column, cell)
        body.addWidget(table)
        layout.addWidget(box, 1)
        self.status = QLabel(error or "Click Update to sort by size. To combine subgroups, Ctrl-click rows, then right-click and choose Combine Groups.")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(38)
        layout.addWidget(self.status)

        footer = QHBoxLayout()
        footer.addStretch()
        self.ok_button = QPushButton("OK")
        self.cancel_button = QPushButton("Cancel")
        self.ok_button.setEnabled(False)
        for button in (self.update_button, self.ok_button, self.cancel_button):
            button.setMinimumSize(96, 30)
        footer.addWidget(self.ok_button)
        footer.addWidget(self.cancel_button)
        footer.addStretch()
        layout.addLayout(footer)

        self.update_button.setEnabled(bool(self.rows))
        self.separation.valueChanged.connect(lambda: self._invalidate(False))
        table.itemChanged.connect(lambda item: self._invalidate(True))
        table.itemSelectionChanged.connect(self._highlight)
        self.update_button.clicked.connect(self._update_preview)
        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)
        if self.rows:
            table.selectRow(0)

    def _edit_number(self, row, column):
        if column == 4 and self._selected_rows() == {row}:
            self.assignment_table.editItem(self.assignment_table.item(row, column))

    def _selected_rows(self):
        return {index.row() for index in self.assignment_table.selectionModel().selectedRows()}

    def _show_group_menu(self, point):
        table = self.assignment_table
        row = table.indexAt(point).row()
        if row < 0:
            return
        if row not in self._selected_rows():
            table.selectRow(row)
        self.combine_action.setEnabled(len(self._selected_rows()) >= 2)
        self.group_menu.popup(table.viewport().mapToGlobal(point))

    def _combine_selected(self):
        selected = {row + 1 for row in self._selected_rows()}
        if len(selected) >= 2:
            self._update_preview(combine=selected)

    def _highlight(self):
        table = self.assignment_table
        selected = self._selected_rows()
        for row in range(len(self.rows)):
            color = "#ff00ff" if row in selected else "#c4c4c4"
            table.cellWidget(row, 0).setStyleSheet(f"background: {color}; border: none;")
        if self.canvas is not None:
            self.canvas.page_break_highlight = [a for r in selected for a in self.rows[r].areas]
            self.canvas.update()

    def done(self, result):
        if result == QDialog.Accepted and self.result_groups is None:
            return
        if self.canvas is not None:
            self.canvas.page_break_highlight = []
            self.canvas.update()
        if result != QDialog.Accepted:
            self.result_groups = None
        super().done(result)

    def _invalidate(self, manual):
        if not self.rows:
            return
        self.manual = manual
        self.result_groups = None
        self.ok_button.setEnabled(False)
        self.status.setText("Click Update to preview the new group numbers." if manual else
                            "Click Update to sort by size using the new separation.")

    def group_numbers(self):
        return {r: _group_number(self.assignment_table.item(r, 4).text()) for r in range(len(self.rows))}

    def _update_preview(self, *, combine=None):
        try:
            if combine:
                numbers = _combine_assignments(list(self.group_numbers().values()), combine)
            elif self.manual:
                numbers = list(self.group_numbers().values())
            else:
                numbers = _size_assignments(self.source_groups, self.rows, self.separation.value())
            self.result_groups = _regroup(self.source_groups, self.rows, numbers)
        except ValueError as exc:
            self.result_groups = None
            self.status.setText(str(exc))
            self.ok_button.setEnabled(False)
            return

        if combine:
            self.manual = True
        table = self.assignment_table
        table.blockSignals(True)
        for row, number in enumerate(numbers):
            table.item(row, 4).setText(str(number))
        table.blockSignals(False)
        self.ok_button.setEnabled(True)
        count = sum(len(row.areas) for row in self.rows)
        total = len(set(numbers))
        self.status.setText(
            f"Preview · {count} Page Break{'s' if count != 1 else ''} in {total} group{'s' if total != 1 else ''}. "
            "Click OK to keep the changes or Cancel to discard them."
        )

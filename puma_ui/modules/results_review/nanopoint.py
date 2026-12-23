"""Embedded NP Image Template region controls for the Review sensitivity tuner."""

from copy import deepcopy

from ...qt_compat import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QTableWidget, QTableWidgetItem, Qt, QVBoxLayout, QWidget,
)
from ..nanopoint_tuning import calculate_multiplier, passing, sample_histogram


class NanoPointTuner(QWidget):
    def __init__(self, regions, edits, chart, selected_test):
        super().__init__()
        self.regions = regions
        self.edits = deepcopy(edits)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 6, 14, 10)
        row = QHBoxLayout()
        row.addWidget(QLabel("Test"))
        self.test = QComboBox()
        self.test.addItems(list(dict.fromkeys(test for test, target in regions)))
        self.test.setCurrentText(selected_test)
        row.addWidget(self.test)
        row.addStretch(1)
        row.addWidget(QLabel("Noise multiplier"))
        self.multiplier = QDoubleSpinBox()
        self.multiplier.setRange(.1, 100.)
        self.multiplier.setDecimals(1)
        self.multiplier.setSingleStep(.1)
        self.multiplier.setKeyboardTracking(False)
        row.addWidget(self.multiplier)
        self.calculate = QPushButton("Calculate")
        self.calculate.setToolTip("Use the highest multiplier that retains all marked samples, or all samples if unmarked.")
        row.addWidget(self.calculate)
        self.reset = QPushButton("Reset Region")
        row.addWidget(self.reset)
        layout.addLayout(row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["NP Image Template", "Care Area Group", "Lot", "Recipe ×", "Trial ×", "Retained"])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for column in range(6):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.Stretch if column < 2 else QHeaderView.ResizeToContents
            )
        self.table.setMinimumHeight(110)
        layout.addWidget(self.table, 2)
        self.chart = chart
        self.chart.show_legend = False
        self.chart.show_grid = True
        layout.addWidget(chart, 3)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.instructions = QLabel("Select a region. Calculate retains marked examples, or all samples if none are marked. "
                                   "Original and flipped templates share the region. Finish saves the changes.")
        self.instructions.setWordWrap(True)
        layout.addWidget(self.instructions)
        self.test.currentTextChanged.connect(self.populate)
        self.table.currentCellChanged.connect(self.select)
        self.multiplier.valueChanged.connect(self.change)
        self.calculate.clicked.connect(self.suggest)
        self.reset.clicked.connect(self.revert)
        self.populate()

    def value(self, key):
        region = self.regions[key]
        edit = self.edits.get(key[0], {}).get(key[1])
        return edit["value"] if edit and edit["name"] == region["name"] else region["multiplier"]

    def populate(self):
        self.keys = [key for key in self.regions if key[0] == self.test.currentText()]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.keys))
        for row, key in enumerate(self.keys):
            region = self.regions[key]
            for col, value in enumerate((region["name"], region["group"], len(region["samples"]),
                                         f"{region['multiplier']:g}", "", "")):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                if col >= 2:
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)
            self.update_row(row)
        self.table.selectRow(0)
        self.table.blockSignals(False)
        self.select(0)

    def update_row(self, row):
        key = self.keys[row]
        value = self.value(key)
        kept = sum(passing(d, value) for d in self.regions[key]["samples"])
        self.table.item(row, 4).setText(f"{value:g}")
        self.table.item(row, 5).setText(str(kept))

    def select(self, row, *_):
        if row < 0:
            return
        self.key = self.keys[row]
        self.multiplier.blockSignals(True)
        self.multiplier.setValue(self.value(self.key))
        self.multiplier.blockSignals(False)
        samples = self.regions[self.key]["samples"]
        self.suggestion = calculate_multiplier(samples)
        self.calculate.setEnabled(self.suggestion is not None)
        self.calculate.setText("Calculate" if self.suggestion is None else f"Calculate ({self.suggestion:g}×)")
        counts = sample_histogram(samples) if samples else {}
        self.chart.set_counts(counts, "Signal / local noise · lower bin limits" if samples else "No measured defects in this region",
                              ordered_labels=list(counts), bar_color="#2453ba")
        self.refresh()

    def suggest(self):
        if self.suggestion is not None:
            self.multiplier.setValue(self.suggestion)

    def revert(self):
        self.edits.get(self.key[0], {}).pop(self.key[1], None)
        self.select(self.table.currentRow())

    def change(self, value):
        self.edits.setdefault(self.key[0], {})[self.key[1]] = dict(name=self.regions[self.key]["name"], value=value)
        self.refresh()

    def refresh(self):
        self.update_row(self.table.currentRow())
        data = self.evaluation()
        samples = self.regions[self.key]["samples"]
        marked = sum(bool(d.get("marked")) for d in samples)
        kept = sum(bool(d.get("marked")) and passing(d, self.value(self.key)) for d in samples)
        zero = sum(d["npi_noise"] == 0 for d in samples)
        self.summary.setText(f"Signal > {self.value(self.key):g} × local noise     "
                             f"Retained {data['detected']} / {data['considered']}     "
                             f"Marked {kept} / {marked}     Zero noise {zero}")

    def evaluation(self, whole_test=False):
        detected, lost = [], []
        for key in self.keys if whole_test else [self.key]:
            value = self.value(key)
            for d in self.regions[key]["samples"]:
                (detected if passing(d, value) else lost).append(d["id"])
        return dict(considered_ids=detected + lost, detected_ids=detected, undetected_ids=lost,
                    considered=len(detected)+len(lost), detected=len(detected), undetected=len(lost))

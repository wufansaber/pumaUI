"""Region-specific Single Die Inspection and Channel Fusion parameters."""
from ...qt_compat import (
    QBrush, QCheckBox, QColor, QComboBox, QFrame, QHeaderView, QHBoxLayout, QPainter,
    QTableWidget, QTableWidgetItem, Qt, QToolButton, QVBoxLayout,
)

SDI_FUSION_NAMES = ["CF12", "CF13", "CF23", "CF123"]
CHANNELS = ("Channel 1 (Left)", "Channel 2 (Right)", "Channel 3 (Center)")
MASKS = ("Ch1", "Ch2", "Ch3", "Ch1+Ch2", "Ch1+Ch3", "Ch2+Ch3")


class SegmentHeader(QHeaderView):
    """Keep the channel label centered above its own segment columns."""
    def __init__(self, labels, parent, *, sensitivity=False):
        super().__init__(Qt.Horizontal, parent)
        self.labels = labels
        self.subheads = ("Sens", "Seg0", "Seg1") if sensitivity else ("Seg0", "Seg1")
        self.setFixedHeight(42)
        self.setMinimumSectionSize(50)
        self.setSectionResizeMode(QHeaderView.Stretch)

    def paintSection(self, painter, rect, index):
        if index == 0 or index > len(self.labels)*len(self.subheads):
            return super().paintSection(painter, rect, index)
        painter.save()
        painter.fillRect(rect, QColor("#dad7cf"))
        painter.setPen(QColor("#aaa69d"))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.setPen(Qt.black)
        painter.drawText(rect.adjusted(0, 20, 0, 0), Qt.AlignCenter,
                         self.subheads[(index-1) % len(self.subheads)])
        painter.restore()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        for i, label in enumerate(self.labels):
            col = len(self.subheads)*i+1
            x = self.sectionViewportPosition(col)
            width = sum(self.sectionSize(col+k) for k in range(len(self.subheads)))
            painter.fillRect(x, 0, width, 20, QColor("#dad7cf"))
            painter.setPen(QColor("#aaa69d"))
            painter.drawRect(x, 0, width-1, 20)
            painter.setPen(Qt.black)
            painter.drawText(x, 0, width, 20, Qt.AlignCenter, label)
        painter.end()


def _segments(mode, fusion):
    groups = ([mode["fusion"][name] for name in SDI_FUSION_NAMES] if fusion else mode["channels"])
    return [segment for group in groups for segment in group["segments"]]


class SDIParameterPanel(QFrame):
    def __init__(self, title, change):
        super().__init__()
        self.change = change
        self.mode = None
        self.setStyleSheet("""
            QTableWidget { background: white; gridline-color: #ccc9c3; }
            QHeaderView::section { background: #dad7cf; border: 1px solid #aaa69d; padding: 0; }
            QComboBox { min-height: 18px; padding: 0; border: 0; }
            QToolButton { font-weight: 600; text-align: left; }
            QToolButton:checked { background: transparent; border-color: transparent; }
            QToolButton:hover { background: #e0e9f7; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        heading = QHBoxLayout()
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle.setAutoRaise(True)
        self.toggle.setCheckable(True)
        self.toggle.setMinimumWidth(220)
        heading.addWidget(self.toggle)
        self.run_sdi = QCheckBox("Run SDI")
        self.run_cf_sdi = QCheckBox("Run CF SDI")
        for control, fusion in ((self.run_sdi, False), (self.run_cf_sdi, True)):
            control.setAccessibleName(title + " " + control.text())
            control.stateChanged.connect(lambda _, f=fusion, c=control: self._run(f, c.isChecked()))
            heading.addWidget(control)
        heading.addStretch()
        layout.addLayout(heading)
        grids = QHBoxLayout()
        self.direct = self._table(title, False)
        self.fusion = self._table(title, True)
        grids.addWidget(self.direct, 4)
        grids.addWidget(self.fusion, 5)
        layout.addLayout(grids)
        self.toggle.toggled.connect(self._expand)
        self.toggle.setChecked(True)

    def _expand(self, expanded):
        self.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.direct.setVisible(expanded)
        self.fusion.setVisible(expanded)

    def _table(self, title, fusion):
        labels = [f"CF {name[2:]}" for name in SDI_FUSION_NAMES] if fusion else CHANNELS
        rows = ["Threshold", "Enable", "Segment Mask"] if fusion else ["Threshold", "Run"]
        table = QTableWidget(len(rows), 1+len(labels)*2)
        table.setAccessibleName(title + (" Channel Fusion" if fusion else " Channels"))
        table.setHorizontalHeader(SegmentHeader(labels, table))
        table.setHorizontalHeaderLabels(
            ["Channel Fusion\nSingle Die Inspection" if fusion else "Algorithm Parameters"]
            + ["\nSeg0", "\nSeg1"] * len(labels)
        )
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        table.setColumnWidth(0, 132 if fusion else 124)
        table.verticalHeader().hide()
        table.verticalHeader().setMinimumSectionSize(20)
        table.verticalHeader().setDefaultSectionSize(22)
        table.setFixedHeight(128)
        table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        for row, text in enumerate(rows):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemIsEnabled)
            table.setItem(row, 0, item)
        for col in range(1, table.columnCount()):
            value = QTableWidgetItem()
            value.setTextAlignment(Qt.AlignCenter)
            table.setItem(0, col, value)
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            table.setItem(1, col, check)
            if fusion and col % 2:
                mask = QComboBox()
                mask.setAccessibleName(f"{title} {labels[col//2]} Segment Mask")
                mask.addItems(MASKS)
                mask.currentTextChanged.connect(lambda text, i=col//2: self._mask(i, text))
                table.setCellWidget(2, col, mask)
            elif fusion:
                unused = QTableWidgetItem()
                unused.setFlags(Qt.NoItemFlags)
                unused.setBackground(QBrush(QColor("#ccc9c3"), Qt.BDiagPattern))
                table.setItem(2, col, unused)
        table.itemChanged.connect(lambda item: self._edit(fusion, item))
        return table

    def display(self, mode, all_modes):
        self.mode = mode
        self.all_modes = all_modes
        for fusion, control, table in ((False, self.run_sdi, self.direct), (True, self.run_cf_sdi, self.fusion)):
            control.blockSignals(True)
            key = "run_cf_sdi" if fusion else "run_sdi"
            mixed = any(m[key] != mode[key] for m in all_modes)
            control.setTristate(mixed)
            control.setCheckState(Qt.PartiallyChecked if mixed else Qt.Checked if mode[key] else Qt.Unchecked)
            control.blockSignals(False)
            table.blockSignals(True)
            for col, segment in enumerate(_segments(mode, fusion), 1):
                table.item(0, col).setText(str(segment["threshold"]))
                enabled = segment["enabled" if fusion else "run"]
                table.item(1, col).setCheckState(Qt.Checked if enabled else Qt.Unchecked)
                if fusion and col % 2:
                    mask = table.cellWidget(2, col)
                    mask.blockSignals(True)
                    mask.setCurrentText(segment["mask"])
                    mask.setToolTip(segment["mask"])
                    mask.blockSignals(False)
            table.blockSignals(False)

    def _run(self, fusion, checked):
        def update(mode):
            mode["run_cf_sdi" if fusion else "run_sdi"] = checked
            for segment in _segments(mode, fusion):
                segment["enabled" if fusion else "run"] = checked
        self.change(update)
        self.display(self.mode, self.all_modes)

    def _mask(self, index, value):
        def update(mode):
            for segment in mode["fusion"][SDI_FUSION_NAMES[index]]["segments"]:
                segment["mask"] = value
        self.change(update)
        self.fusion.cellWidget(2, 2*index+1).setToolTip(value)

    def _edit(self, fusion, item):
        if not item.column() or item.row() > 1:
            return
        if item.row() == 0:
            key = "threshold"
            try:
                value = float(item.text())
            except ValueError:
                # Keep invalid input visible so OK can report the affected region.
                value = item.text()
        else:
            key = "enabled" if fusion else "run"
            value = item.checkState() == Qt.Checked

        def update(mode):
            _segments(mode, fusion)[item.column()-1][key] = value
        self.change(update)

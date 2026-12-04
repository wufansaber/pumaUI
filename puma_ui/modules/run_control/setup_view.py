from __future__ import annotations

from math import hypot

from ...qt_compat import (
    QAbstractItemView,
    QColor,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPainter,
    QPen,
    QPixmap,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...widgets import ClassicButton, SubmenuButtonRow
from ..inspection_tests.sample_plan import MODE_COLORS, edge_boundary_fraction, normalized_sample_plan


class SetupRunWaferCanvas(QWidget):
    """Wafer map drawn from the current recipe Test 1 sample plan."""

    GRID = 31

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunCanvas")
        self.setMinimumSize(360, 360)
        self._cached_size = (0, 0)
        self._cache = QPixmap()
        self.sample_plan = normalized_sample_plan(None)
        self._plan_signature = None

    def set_sample_plan(self, state):
        plan = normalized_sample_plan(state if isinstance(state, dict) else None)
        signature = (
            tuple(sorted((plan.get("overrides") or {}).items())),
            bool(plan.get("edge_exclusion_enabled")),
            str(plan.get("edge_exclusion_method") or ""),
            float(plan.get("edge_exclusion_value") or 0),
            int(plan.get("grid_pitch") or 1),
            int(plan.get("grid_offset") or 0),
            tuple(sorted((plan.get("colors") or {}).items())),
        )
        if signature == self._plan_signature:
            return
        self.sample_plan = plan
        self._plan_signature = signature
        self._cached_size = (0, 0)
        self.update()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        self._cached_size = (0, 0)
        super().resizeEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        size = (self.width(), self.height())
        if self._cached_size != size or self._cache.isNull():
            self._cache = QPixmap(max(1, self.width()), max(1, self.height()))
            self._paint_map(QPainter(self._cache))
            self._cached_size = size
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, self._cache)
        finally:
            painter.end()

    def _paint_map(self, painter):
        try:
            self._draw_map(painter)
        finally:
            painter.end()

    def _draw_map(self, painter):
        plan = self.sample_plan
        colors = {**MODE_COLORS, **(plan.get("colors") or {})}
        painter.fillRect(self.rect(), QColor("#7d7d7d"))
        side = min(self.width(), self.height()) - 26
        x0 = (self.width() - side) / 2
        y0 = (self.height() - side) / 2
        cell = side / self.GRID
        center = (self.GRID - 1) / 2
        for row in range(self.GRID):
            for column in range(self.GRID):
                if hypot(column - center, row - center) > center - 0.35:
                    continue
                key = f"{column - self.GRID // 2},{row - self.GRID // 2}"
                mode = (plan.get("overrides") or {}).get(key, "Primary Threshold")
                painter.setBrush(QColor(colors.get(mode, MODE_COLORS["Primary Threshold"])))
                painter.setPen(QPen(QColor("#f5f5f5"), 1))
                painter.drawRect(
                    int(x0 + column * cell),
                    int(y0 + row * cell),
                    max(1, int(cell - 1)),
                    max(1, int(cell - 1)),
                )
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawEllipse(int(x0), int(y0), int(side), int(side))
        if plan.get("edge_exclusion_enabled"):
            fraction = edge_boundary_fraction(plan)
            inset = side * (1.0 - fraction) / 2
            painter.setPen(QPen(QColor("#ff3030"), 2, Qt.DotLine))
            painter.drawEllipse(
                int(x0 + inset),
                int(y0 + inset),
                int(side * fraction),
                int(side * fraction),
            )
        pitch = max(1, int(plan.get("grid_pitch") or 1))
        offset = int(plan.get("grid_offset") or 0) % pitch
        if pitch > 1:
            painter.setPen(QPen(QColor("#202020"), 2, Qt.DashLine))
            for index in range(offset, self.GRID, pitch):
                coordinate = int(x0 + index * cell)
                painter.drawLine(coordinate, int(y0), coordinate, int(y0 + side))


class SetupRunInfoPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunInfo")
        self.setFixedWidth(196)
        self.setStyleSheet(
            """
            QFrame#setupRunInfo { background: #e6e2d4; border-left: 1px solid #9a968c; }
            QLabel { background: transparent; color: #1c1c1c; }
            QGroupBox {
                background: #e6e2d4;
                border: 1px solid #8a8680;
                margin-top: 8px;
                font-weight: 600;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 3px; }
            QTableWidget { background: #f7f4ee; gridline-color: #b0ada4; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.cassette_value = self._kv(layout, "Cassette:")
        self.slot_value = self._kv(layout, "Slot:")
        self.wafer_value = self._kv(layout, "Wafer ID:")
        self.test_value = self._kv(layout, "Test ID:")
        self.total_tests_value = self._kv(layout, "Total Tests:")
        self.defect_table = self._value_table(["Lot", "Wafer", "Merged", "Test"])
        self.wafer_table = self._value_table(["Passed", "Failed", "Inspected", "Total"])
        layout.addWidget(self._group("Defects", self.defect_table))
        layout.addWidget(self._group("Wafers", self.wafer_table))
        legend = QVBoxLayout()
        legend.setContentsMargins(6, 4, 6, 6)
        legend.setSpacing(3)
        for color, shape, text in (
            ("#2f9a32", "bar", "Inspected Die"),
            ("#1a4fbe", "bar", "Swath Bar"),
            ("#1a4fbe", "square", "Unclassified Defect"),
            ("#2f9a32", "square", "Origin Die"),
            ("#6f8f90", "square", "Reticle"),
        ):
            legend.addWidget(self._legend_row(color, shape, text))
        legend_host = QWidget()
        legend_host.setLayout(legend)
        legend_box = self._group("Legend", legend_host)
        legend_box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        layout.addWidget(legend_box)
        layout.addStretch(1)

    def apply_context(self, recipe, runtime, summary=None):
        recipe = recipe or {}
        runtime = runtime or {}
        counts = summary or {}
        port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
        selected = runtime.get("selected_slots") or {}
        slot = runtime.get("wafer_source_slot")
        if slot in (None, ""):
            slot = selected.get(port, selected.get(str(port), ""))
        wafer_id = str((recipe.get("run_setup") or {}).get("wafer_id") or "")
        if not wafer_id and slot not in (None, ""):
            try:
                wafer_id = f"@{int(slot):02d}"
            except (TypeError, ValueError):
                wafer_id = str(slot)
        tests = [
            test for test in recipe.get("tests", [])
            if isinstance(test, dict) and test.get("mode") != "No Test"
        ]
        self.cassette_value.setText(f"Port {port}")
        self.slot_value.setText("" if slot in (None, "") else str(slot))
        self.wafer_value.setText(wafer_id)
        self.test_value.setText("1" if tests else "")
        self.total_tests_value.setText(str(len(tests)))
        self._set_values(self.defect_table, [
            counts.get("lot", 0),
            counts.get("wafer", 0),
            counts.get("merged", 0),
            counts.get("test", 0),
        ])
        self._set_values(self.wafer_table, [
            counts.get("passed", 0),
            counts.get("failed", 0),
            counts.get("inspected", 0),
            counts.get("total", 1),
        ])

    def _kv(self, layout, label):
        row = QHBoxLayout()
        row.setSpacing(4)
        name = QLabel(label)
        name.setFixedWidth(78)
        value = QLabel("")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(name)
        row.addWidget(value, 1)
        layout.addLayout(row)
        return value

    def _value_table(self, labels):
        table = QTableWidget(len(labels), 2)
        table.horizontalHeader().setVisible(False)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setFocusPolicy(Qt.NoFocus)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row_height = max(16, self.fontMetrics().height() + 4)
        table.verticalHeader().setDefaultSectionSize(row_height)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.horizontalHeader().setFixedHeight(0)
        for row, label in enumerate(labels):
            name = QTableWidgetItem(label)
            value = QTableWidgetItem("")
            value.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row, 0, name)
            table.setItem(row, 1, value)
            table.setRowHeight(row, row_height)
        table.setFixedHeight(table.frameWidth() * 2 + row_height * len(labels))
        return table

    def _set_values(self, table, values):
        for row, value in enumerate(values):
            item = table.item(row, 1)
            if item is None:
                item = QTableWidgetItem()
                table.setItem(row, 1, item)
            item.setText(str(value))
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def _group(self, title, body):
        box = QGroupBox(title)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(0)
        layout.addWidget(body)
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        return box

    def _legend_row(self, color, shape, text):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        swatch = QLabel()
        pixmap = QPixmap(18, 10)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        if shape == "bar":
            painter.drawRect(0, 3, 18, 4)
        else:
            painter.drawRect(4, 0, 10, 10)
        painter.end()
        swatch.setPixmap(pixmap)
        swatch.setFixedSize(18, 12)
        layout.addWidget(swatch)
        layout.addWidget(QLabel(text), 1)
        return row


class SetupRunStatusWindow(QDialog):
    """Small Run Status window shown over the Setup Run wafer map."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Run Status")
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setWindowModality(Qt.NonModal)
        self.setFixedSize(280, 96)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.message = QLabel("Ready.")
        self.message.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        self.pause_button = QPushButton("Pause")
        self.cancel_button = QPushButton("Cancel")
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    def apply_progress(self, message):
        self.message.setText(str(message or "Ready."))


class SetupRunLotSummary(QDialog):
    """Lot Summary shown during and after a Setup Run inspection."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lot Summary")
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setWindowModality(Qt.NonModal)
        self.resize(640, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel("Carrier:"))
        self.carrier_value = QLabel("Port 1")
        header.addWidget(self.carrier_value)
        self.lot_name = QLabel("")
        self.lot_name.setAlignment(Qt.AlignCenter)
        header.addWidget(self.lot_name, 1)
        legend = QPushButton("Legend")
        legend.setFixedWidth(72)
        header.addWidget(legend)
        root.addLayout(header)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(2)
        self.recipe_value = QLabel("")
        self.device_value = QLabel("")
        self.step_value = QLabel("")
        self.lot_value = QLabel("")
        for row, (label, value) in enumerate((
            ("Recipe:", self.recipe_value),
            ("Device ID:", self.device_value),
            ("Step ID:", self.step_value),
            ("Lot ID:", self.lot_value),
        )):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(value, row, 1)
        root.addLayout(form)
        self.time_value = QLabel("Time:  00:00:00")
        root.addWidget(self.time_value)
        status_row = QHBoxLayout()
        self.status_mark = QLabel()
        self.status_mark.setFixedSize(28, 28)
        self.status_mark.setStyleSheet("background: #3cba3c; border-radius: 14px;")
        status_row.addWidget(self.status_mark)
        status_row.addWidget(QLabel("Slot:"))
        self.tally_value = QLabel("Pass/Fail/Left:  0 / 0 / 1")
        status_row.addWidget(self.tally_value, 1)
        root.addLayout(status_row)
        self.failure_note = QLabel("")
        self.failure_note.setWordWrap(True)
        self.failure_note.setStyleSheet("color: #9d1c1c;")
        root.addWidget(self.failure_note)
        self.slot_table = QTableWidget(25, 9)
        self.slot_table.setHorizontalHeaderLabels([
            "Slot No.",
            "Wafer ID",
            "Defects",
            "# Merged",
            "Density",
            "Area (cm²)",
            "# Def. Die",
            "% Def. Die",
            "# Tests",
        ])
        self.slot_table.verticalHeader().setVisible(False)
        self.slot_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.slot_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.slot_table.horizontalHeader().setStretchLastSection(True)
        for row, slot in enumerate(range(25, 0, -1)):
            self.slot_table.setItem(row, 0, QTableWidgetItem(str(slot)))
            for column in range(1, 9):
                self.slot_table.setItem(row, column, QTableWidgetItem(""))
        root.addWidget(self.slot_table, 1)

    def apply_context(self, recipe, runtime, summary=None):
        recipe = recipe or {}
        runtime = runtime or {}
        counts = summary or {}
        port = runtime.get("wafer_source_port") or runtime.get("selected_port") or 1
        setup = recipe.get("run_setup") or {}
        self.carrier_value.setText(f"Port {port}")
        self.lot_name.setText(str(setup.get("lot_id") or recipe.get("inspection") or ""))
        self.recipe_value.setText(str(recipe.get("inspection") or ""))
        self.device_value.setText(str(recipe.get("device") or ""))
        self.step_value.setText(str(recipe.get("step") or ""))
        self.lot_value.setText(str(setup.get("lot_id") or ""))
        passed = int(counts.get("passed", 0))
        failed = int(counts.get("failed", 0))
        left = max(0, int(counts.get("total", 1)) - int(counts.get("inspected", 0)))
        self.tally_value.setText(f"Pass/Fail/Left:  {passed} / {failed} / {left}")
        wafer_failed = failed > 0 or str(counts.get("wafer_status") or "") == "Fail"
        self.status_mark.setStyleSheet(
            "background: #d31212; border-radius: 14px;"
            if wafer_failed else "background: #3cba3c; border-radius: 14px;"
        )
        reason = str(counts.get("failure_reason") or "")
        if wafer_failed and not reason:
            reason = "Inspection run failed. Correct the problem and run the inspection again."
        self.failure_note.setText(reason if wafer_failed else "")
        slot = runtime.get("wafer_source_slot")
        selected = runtime.get("selected_slots") or {}
        if slot in (None, ""):
            slot = selected.get(port, selected.get(str(port), ""))
        wafer_id = str(setup.get("wafer_id") or "")
        if not wafer_id and slot not in (None, ""):
            try:
                wafer_id = f"@{int(slot):02d}"
            except (TypeError, ValueError):
                wafer_id = str(slot)
        defects = counts.get("slot_defects", counts.get("wafer", ""))
        for row in range(self.slot_table.rowCount()):
            item = self.slot_table.item(row, 0)
            current = item is not None and str(slot) != "" and item.text() == str(slot)
            values = ["", "", "", "", "", "", "", ""]
            if current:
                values = [
                    wafer_id,
                    "" if defects in ("", None) else str(defects),
                    str(counts.get("merged", 0)) if defects not in ("", None, 0, "0") else "",
                    "",
                    "",
                    "",
                    "",
                    str(len(setup.get("selected_tests") or [])) if setup.get("selected_tests") else "",
                ]
            for column, value in enumerate(values, start=1):
                cell = self.slot_table.item(row, column)
                if cell is None:
                    continue
                cell.setText(value)
                if current and wafer_failed:
                    cell.setForeground(QColor("#9d1c1c"))
                    cell.setToolTip(reason or "Wafer failed")
                else:
                    cell.setForeground(QColor("#000000"))
                    cell.setToolTip("")


class SetupRunPage(QWidget):
    def __init__(self, on_run, on_log, on_snapshot, parent=None):
        super().__init__(parent)
        self.setObjectName("setupRunPage")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.menu_panel = self._menu_column(on_run, on_log, on_snapshot)
        self.canvas = SetupRunWaferCanvas()
        self.info_panel = SetupRunInfoPanel()
        layout.addWidget(self.menu_panel)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.info_panel)

    def _menu_column(self, on_run, on_log, on_snapshot):
        panel = QFrame()
        panel.setObjectName("setupRunMenu")
        panel.setFixedWidth(148)
        panel.setStyleSheet(
            """
            QFrame#setupRunMenu {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 14, 6, 12)
        column.setSpacing(8)
        self.run_button = self._command("Run One\nWafer", on_run)
        self.log_button = self._command("View Current\nRun Log", on_log)
        self.snapshot_button = self._command("Snapshot\nReview", on_snapshot)
        column.addWidget(SubmenuButtonRow(self.run_button, False))
        column.addWidget(SubmenuButtonRow(self.log_button, False))
        column.addWidget(SubmenuButtonRow(self.snapshot_button, True))
        column.addStretch(1)
        return panel

    def _command(self, text, callback):
        button = ClassicButton(text)
        button.setFocusPolicy(Qt.NoFocus)
        button.clicked.connect(callback)
        return button


class RunCommandPage(QWidget):
    """Run workspace using the same map and side panel as Setup Run."""

    def __init__(self, on_queue, on_log, on_snapshot, parent=None):
        super().__init__(parent)
        self.setObjectName("runCommandPage")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.menu_panel = self._menu_column(on_queue, on_log, on_snapshot)
        self.canvas = SetupRunWaferCanvas()
        self.info_panel = SetupRunInfoPanel()
        layout.addWidget(self.menu_panel)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.info_panel)

    def _menu_column(self, on_queue, on_log, on_snapshot):
        panel = QFrame()
        panel.setObjectName("runCommandMenu")
        panel.setFixedWidth(148)
        panel.setStyleSheet(
            """
            QFrame#runCommandMenu {
                background: #cfcbc2;
                border-right: 2px solid #77746c;
            }
            """
        )
        column = QVBoxLayout(panel)
        column.setContentsMargins(8, 14, 6, 12)
        column.setSpacing(8)
        self.queue_button = ClassicButton("Inspection\nQueue")
        self.log_button = ClassicButton("View Run\nLog")
        self.snapshot_button = ClassicButton("Snapshot\nReview")
        self.snapshot_button.setEnabled(False)
        for button, callback in (
            (self.queue_button, on_queue),
            (self.log_button, on_log),
            (self.snapshot_button, on_snapshot),
        ):
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(callback)
        column.addWidget(SubmenuButtonRow(self.queue_button, False))
        column.addWidget(SubmenuButtonRow(self.log_button, False))
        column.addWidget(SubmenuButtonRow(self.snapshot_button, True))
        column.addStretch(1)
        return panel

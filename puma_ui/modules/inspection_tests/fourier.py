from __future__ import annotations

from copy import deepcopy
from math import exp, floor, isfinite, sin

from ...qt_compat import (
    QAbstractItemView,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenuBar,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPointF,
    QProgressBar,
    QPushButton,
    QRectF,
    QScrollBar,
    QSpinBox,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimer,
    QTextEdit,
    Qt,
    QVBoxLayout,
    QWidget,
)
from ...simulation_imaging import paint_simulated_die
from .. import stage_link
from ..die_grid import InspectionGrid
from ..klarf_output import orientation_degrees

MAX_RODS_PER_CHANNEL = 11
MIN_WIDTH_UM, MAX_WIDTH_UM = 5, 128
MIN_HEIGHT_UM, MAX_HEIGHT_UM = 3, 620


def _training_grid(wafer_map):
    layout = dict(wafer_map or {})
    layout["die_pitch_width"] = layout.get("die_pitch_width") or 5100.0
    layout["die_pitch_height"] = layout.get("die_pitch_height") or 16600.0
    return InspectionGrid({}, layout)


def _box_error(x, y, width, height, die_size):
    if not all(map(isfinite, (x, y, width, height))):
        return "has invalid geometry"
    if die_size is None:
        # Recipes saved by the original simulator have only fractional image limits.
        if min(width, height) < 0.05:
            return "is smaller than the minimum size"
        if max(width, height) > 0.65:
            return "exceeds the maximum size"
        edge = 0.95
    else:
        if not isinstance(die_size, (list, tuple)) or len(die_size) != 2:
            return "has invalid die dimensions"
        if not all(isinstance(v, (float, int)) and isfinite(v) and v > 0 for v in die_size):
            return "has invalid die dimensions"
        # Round away floating-point noise when subtracting two stage positions.
        w, h = round(width * die_size[0], 9), round(height * die_size[1], 9)
        if not (MIN_WIDTH_UM < w < MAX_WIDTH_UM and MIN_HEIGHT_UM < h < MAX_HEIGHT_UM):
            return "is outside the allowed width or height range"
        edge = 1.0
    if x < 0 or y < 0 or x + width > edge or y + height > edge:
        return "exceeds the allowed image area"
    return ""


def spectral_energy_at(channel, position, box_index=0):
    normalized = max(0.0, min(1.0, float(position)))
    box_shift = max(0, int(box_index)) * 0.07
    dip_a = exp(-((normalized - 0.28 - box_shift) ** 2) / 0.0008)
    dip_b = exp(-((normalized - 0.73 + box_shift / 2) ** 2) / 0.0012)
    ripple = sin(normalized * 78.0 + int(channel)) * 0.015
    green = max(0.02, 0.86 + ripple - dip_a * 0.22 - dip_b * 0.58)
    red = max(0.02, 0.16 + ripple * 0.6 - dip_a * 0.12)
    return green, red


def spectral_energy_samples(channel, box_index=0, sample_count=501):
    count = max(25, int(sample_count))
    return [
        (index / (count - 1), *spectral_energy_at(channel, index / (count - 1), box_index))
        for index in range(count)
    ]


def find_spectral_troughs(samples, max_rods=MAX_RODS_PER_CHANNEL):
    values = [(float(item[0]), float(item[1])) for item in samples if len(item) >= 2]
    if len(values) < 5:
        return []
    smoothed = []
    for index, (position, _energy) in enumerate(values):
        start = max(0, index - 2)
        stop = min(len(values), index + 3)
        smoothed.append((position, sum(value for _x, value in values[start:stop]) / (stop - start)))
    sorted_energy = sorted(value for _position, value in smoothed)
    baseline = sorted_energy[min(len(sorted_energy) - 1, int(len(sorted_energy) * 0.80))]
    maximum_depth = max(baseline - value for _position, value in smoothed)
    if maximum_depth <= 0.04:
        return []
    threshold = max(0.04, maximum_depth * 0.18)
    valleys = []
    index = 0
    while index < len(smoothed):
        if baseline - smoothed[index][1] < threshold:
            index += 1
            continue
        start = index
        while index + 1 < len(smoothed) and baseline - smoothed[index + 1][1] >= threshold:
            index += 1
        segment = smoothed[start:index + 1]
        position, energy = min(segment, key=lambda item: item[1])
        valleys.append((position, baseline - energy))
        index += 1

    merged = []
    for position, depth in sorted(valleys, key=lambda item: item[0]):
        if merged and position - merged[-1][0] < 0.035:
            if depth > merged[-1][1]:
                merged[-1] = (position, depth)
        else:
            merged.append((position, depth))
    strongest = sorted(merged, key=lambda item: item[1], reverse=True)[:max(0, int(max_rods))]
    return [position for position, _depth in sorted(strongest)]


def automatic_rod_positions(channel, boxes=None, numerical_aperture=0.90):
    boxes = list(boxes or [])
    if boxes:
        box_indexes = [
            index for index, box in enumerate(boxes)
            if int(channel) in {int(value) for value in box.get("channels", [])}
        ]
    else:
        box_indexes = [0]
    candidates = []
    for box_index in box_indexes:
        candidates.extend(find_spectral_troughs(spectral_energy_samples(channel, box_index)))
    merged = []
    for position in sorted(candidates):
        if merged and position - merged[-1] < 0.035:
            merged[-1] = (merged[-1] + position) / 2.0
        else:
            merged.append(position)
    scale = 0.90 / max(0.10, float(numerical_aperture))
    mapped = [max(0.0, min(1.0, 0.5 + (position - 0.5) * scale)) for position in merged]
    unique = []
    for position in mapped:
        if not unique or abs(position - unique[-1]) >= 0.015:
            unique.append(position)
    return unique[:MAX_RODS_PER_CHANNEL]


def recalculate_rod_records(rods, boxes=None, numerical_aperture=0.90):
    state = normalize_fourier_state({"rods": rods})
    result = deepcopy(state["rods"])
    for channel in range(1, 4):
        records = [record for record in result if int(record["channel"]) == channel]
        positions = automatic_rod_positions(channel, boxes, numerical_aperture)
        for record in records:
            record["enabled"] = False
            record["score"] = "-"
        used = set()
        for position in positions:
            preferred_decks = (
                (2, 3, 5, 1, 4) if position < 0.46
                else (4, 1, 5, 3, 2) if position > 0.54
                else (5, 3, 1, 2, 4)
            )
            record = next(
                (
                    candidate
                    for deck in preferred_decks
                    for candidate in records
                    if int(candidate.get("deck", 1)) == deck and candidate["rod"] not in used
                ),
                None,
            )
            if record is None:
                break
            record["enabled"] = True
            record["position"] = round(position, 3)
            used.add(record["rod"])
    return result


def _default_rods():
    deck_by_rod = (1, 1, 1, 2, 3, 3, 3, 4, 5, 5, 5)
    return [
        {
            "channel": channel,
            "rod": rod,
            "deck": deck_by_rod[rod - 1],
            "enabled": rod <= 3,
            "position": round(0.08 + (rod - 1) * 0.07, 3),
            "score": "-",
        }
        for channel in range(1, 4)
        for rod in range(1, MAX_RODS_PER_CHANNEL + 1)
    ]


def fourier_box_channel_score(state, row: int, channel: int) -> str:
    """One score-table cell: 0.00 unless this trained box includes the channel."""
    state = state if isinstance(state, dict) else {}
    boxes = state.get("boxes") or []
    if row < 0 or row >= len(boxes) or not state.get("trained"):
        return "0.00"
    selected = set()
    for item in boxes[row].get("channels") or []:
        try:
            selected.add(int(item))
        except (TypeError, ValueError):
            continue
    if channel not in selected:
        return "0.00"
    return f"{98.5 - row * 0.8 - channel * 0.35:.2f}"


def fourier_channel_training_score(state, channel: int) -> str:
    """Scores for a 1-based channel, in training-box order.

    Several boxes that include the channel are joined the same way their score
    table cells read. An untrained recipe or a channel outside every box is 0.00.
    """
    state = state if isinstance(state, dict) else {}
    scores = [
        score
        for row in range(len(state.get("boxes") or []))
        if (score := fourier_box_channel_score(state, row, channel)) != "0.00"
    ]
    return " / ".join(scores) if scores else "0.00"


def default_fourier_state():
    return {
        "training_die": [0, 0],
        "boxes": [],
        "options": {
            "user_plan": False,
            "naturally_filtered": False,
            "force_training": False,
            "use_test_optics": False,
            "deck": "DECK 0",
            "decks": {"1": "DECK 0", "2": "DECK 0", "3": "DECK 0"},
        },
        "rods": _default_rods(),
        "enforce_specular_block": False,
        "analysis_valid": False,
        "trained": False,
    }


def normalize_fourier_state(state):
    result = default_fourier_state()
    if not isinstance(state, dict):
        return result
    die = state.get("training_die")
    if isinstance(die, (list, tuple)) and len(die) == 2:
        result["training_die"] = [int(die[0]), int(die[1])]
    for box in state.get("boxes") or []:
        box = deepcopy(box) if isinstance(box, dict) else {}
        if not isinstance(box.get("channels"), (list, tuple, set)):
            box["channels"] = []
        result["boxes"].append(box)
    result["options"].update(deepcopy(state.get("options") or {}))
    legacy_deck = str(result["options"].get("deck") or "DECK 0")
    saved_decks = result["options"].get("decks")
    if not isinstance(saved_decks, dict):
        saved_decks = {}
    result["options"]["decks"] = {
        str(channel): str(saved_decks.get(str(channel), legacy_deck))
        for channel in range(1, 4)
    }
    result["enforce_specular_block"] = bool(state.get("enforce_specular_block", False))
    result["analysis_valid"] = bool(state.get("analysis_valid", False))
    result["trained"] = bool(state.get("trained", False))
    saved = {}
    for record in state.get("rods") or []:
        try:
            channel = int(record.get("channel"))
            rod = int(record.get("rod"))
        except (AttributeError, TypeError, ValueError):
            continue
        if 1 <= channel <= 3 and 1 <= rod <= MAX_RODS_PER_CHANNEL:
            saved[(channel, rod)] = deepcopy(record)
    result["rods"] = []
    for default in _default_rods():
        record = default.copy()
        record.update(saved.get((default["channel"], default["rod"]), {}))
        record["channel"] = default["channel"]
        record["rod"] = default["rod"]
        record["deck"] = int(record.get("deck", default["deck"]))
        result["rods"].append(record)
    return result


def skip_fourier_training(state):
    options = (state or {}).get("options") or {}
    return bool(options.get("naturally_filtered") and not options.get("force_training"))


def train_fourier_state(state):
    """Calculate a fresh filter for a validated setup, without changing the input."""
    result = normalize_fourier_state(state)
    result["trained"] = not skip_fourier_training(result)
    result["analysis_valid"] = False
    if result["trained"]:
        result["rods"] = recalculate_rod_records(result["rods"], result["boxes"], 0.90)
    return result


def validate_fourier_state(state):
    state = normalize_fourier_state(state)
    errors = []
    if not state["boxes"]:
        errors.append("at least one Fourier Filter training box is required")
    for index, box in enumerate(state["boxes"], start=1):
        try:
            x = float(box["x"])
            y = float(box["y"])
            width = float(box["width"])
            height = float(box["height"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"training box {index} has invalid geometry")
            continue
        error = _box_error(x, y, width, height, box.get("die_size_um"))
        if error:
            errors.append(f"training box {index} {error}")
        channels = box.get("channels")
        if not isinstance(channels, (list, tuple, set)) or not channels or any(
            str(channel) not in {"1", "2", "3"} for channel in channels
        ):
            errors.append(f"training box {index} must use at least one valid channel")
    for record in state["rods"]:
        try:
            position = float(record["position"])
        except (KeyError, TypeError, ValueError):
            errors.append(
                f"channel {record['channel']} rod {record['rod']} has an invalid position"
            )
            continue
        if not 0.0 <= position <= 1.0:
            errors.append(
                f"channel {record['channel']} rod {record['rod']} position is out of range"
            )
    return errors


class _BoxLabelDelegate(QStyledItemDelegate):
    """Keep the box color within its cell when the table gains a scrollbar."""

    def paint(self, painter, option, index):
        painter.save()
        painter.setClipRect(option.rect)
        painter.fillRect(option.rect, index.data(Qt.BackgroundRole))
        painter.setPen(index.data(Qt.ForegroundRole).color())
        painter.drawText(option.rect.adjusted(3, 0, 0, 0),
                         Qt.AlignVCenter | Qt.AlignLeft, index.data())
        painter.restore()


class FourierFilterTrainingDialog(QDialog):
    BOX_COLORS = ["#ff0000", "#00ff00", "#0000ff", "#f1db21", "#ee3fd5"]

    def __init__(
        self,
        state=None,
        incidence_angle="Oblique",
        test_name="Test 1",
        parent=None,
        *,
        wafer_map=None,
        orientation=180,
        embedded=False,
    ):
        super().__init__(parent)
        self.embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.training_progress = None
        self.grid = _training_grid(wafer_map)
        self.die_size = (self.grid.width, self.grid.height)
        self.wafer_map = wafer_map
        self.orientation = orientation
        self.sample_plan_page = None
        self.state = normalize_fourier_state(state)
        if skip_fourier_training(self.state) or validate_fourier_state(self.state):
            self.state["trained"] = False
            self.state["analysis_valid"] = False
        self.incidence_angle = incidence_angle
        self.test_name = str(test_name or "Test 1")
        self.result_state = None
        self.changed = False
        self.workflow_active = False
        self.training_step_finished = self.state["trained"]
        self.first_corner = None
        self.stage_position = (0.15, 0.15)
        self.editing_box_index = None
        self.selected_box_index = 0 if self.state["boxes"] else -1
        self._loading_boxes = False
        self.setWindowTitle("Fourier Filter Training")
        if not embedded:
            self.resize(1216, 800)
            self.setMinimumSize(980, 640)
        self.setObjectName("fourierTraining")
        self.setStyleSheet(
            "QDialog#fourierTraining { background: #ece9d8; }"
            "QFrame#commands { border: 2px outset #eeeada; }"
            "QFrame#commands QPushButton { font-weight: bold; min-height: 36px; }"
            "QPushButton { padding: 1px 5px; min-height: 20px; }"
            "QLabel#summary, QFrame#log { background: white; border: 2px inset #eeeada; }"
            "QHeaderView::section { padding: 0px; background: #ece9d8; font-weight: normal; }"
            "QTableWidget::item { padding: 0px 2px; }"
            "QTableWidget { gridline-color: #dedbce; }"
            "QTableWidget#boxes { background: #ece9d8; }"
        )
        layout = QVBoxLayout(self)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self.training_page = QWidget()
        self.pages.addWidget(self.training_page)
        root = QHBoxLayout(self.training_page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        commands_frame = QFrame()
        commands_frame.setObjectName("commands")
        commands_frame.setFixedWidth(126)
        commands_frame.setMaximumHeight(608)
        commands = QVBoxLayout(commands_frame)
        commands.setSpacing(16)
        self.sample_button = QPushButton("Fourier Filter\nSample Plan")
        self.box_button = QPushButton("Set Fourier\nFilter Box")
        self.rod_button = QPushButton("Rod Positions")
        self.retrain_button = QPushButton("Retrain\nFourier Filter")
        self.end_button = QPushButton("End")
        for button, handler in (
            (self.sample_button, self._sample_plan),
            (self.box_button, self._set_box),
            (self.rod_button, self._rod_positions),
            (self.retrain_button, self._train),
            (self.end_button, self._end),
        ):
            if button is self.retrain_button:
                commands.addSpacing(48)
            if button is self.end_button:
                commands.addStretch()
            button.clicked.connect(handler)
            commands.addWidget(button)
        commands.addSpacing(20)
        root.addWidget(commands_frame)
        self.commands_frame = commands_frame

        content = QVBoxLayout()
        content.addSpacing(22)
        self.preview = FourierPreview(
            self.state,
            die_size=self.die_size,
            on_stage_moved=self._stage_moved,
            on_box_drawn=self._box_drawn,
        )
        self.preview.stage_position = self.stage_position
        viewport = QGridLayout()
        viewport.setSpacing(0)
        viewport.addWidget(self.preview, 0, 0)
        viewport.addWidget(self.preview.horizontal, 1, 0)
        viewport.addWidget(self.preview.vertical, 0, 1)
        content.addLayout(viewport, 1)
        self.stage_controls = QWidget()
        stage_row = QHBoxLayout(self.stage_controls)
        stage_row.setContentsMargins(0, 0, 0, 0)
        self.stage_axes = []
        for axis in ("X", "Y"):
            stage_row.addWidget(QLabel(f"Stage {axis}"))
            spin = QDoubleSpinBox()
            spin.setDecimals(3)
            spin.setRange(-self.grid.radius, self.grid.radius)
            spin.setSuffix(" µm")
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(self._move_from_controls)
            self.stage_axes.append(spin)
            stage_row.addWidget(spin)
        content.addWidget(self.stage_controls)
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setMinimumHeight(22)
        content.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFixedHeight(15)
        content.addWidget(self.progress)
        self.footer = QWidget()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        self.back_button = QPushButton("<< Back")
        self.mark_button = QPushButton("Mark")
        self.train_button = QPushButton("Train FF")
        self.finish_button = QPushButton("Finish")
        self.cancel_button = QPushButton("Cancel")
        for button, handler in (
            (self.back_button, self._back),
            (self.mark_button, self._mark_corner),
            (self.train_button, self._train),
            (self.finish_button, self._complete_training_step),
            (self.cancel_button, self.reject),
        ):
            button.clicked.connect(handler)
            footer.addWidget(button)
        footer.addStretch()
        content.addWidget(self.footer)
        self.content = content
        root.addLayout(content, 1)

        details_frame = QFrame()
        self.details_frame = details_frame
        details_frame.setFixedWidth(290)
        details = QVBoxLayout(details_frame)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(12)
        current_test = QLabel(f"Current Test : {self.test_name}")
        current_test.setWordWrap(True)
        current_test.setStyleSheet("font-size: 16px; font-weight: bold;")
        details.addWidget(current_test)
        self.training_required = QLabel("Fourier Filter Training Is Required!")
        self.training_required.setAlignment(Qt.AlignRight)
        self.training_required.setStyleSheet("color: red; font-weight: bold;")
        details.addWidget(self.training_required)
        self.box_commands = QWidget()
        box_commands = QHBoxLayout(self.box_commands)
        box_commands.setContentsMargins(0, 0, 0, 0)
        self.new_button = QPushButton("New Box")
        self.edit_button = QPushButton("Edit Box")
        self.delete_button = QPushButton("Delete Box")
        for button, handler in (
            (self.new_button, self._new_box),
            (self.edit_button, self._edit_box),
            (self.delete_button, self._delete_box),
        ):
            button.clicked.connect(handler)
            box_commands.addWidget(button)
        details.addWidget(self.box_commands)
        self.box_table = QTableWidget(0, 5)
        self.box_labels = _BoxLabelDelegate(self.box_table)
        for column in (0, 1):
            self.box_table.setItemDelegateForColumn(column, self.box_labels)
        self.box_table.setObjectName("boxes")
        self.box_table.setHorizontalHeaderLabels(["Box", "Name", "CH1", "CH2", "CH3"])
        self.box_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.box_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.box_table.setStyleSheet("QTableWidget::item:selected { background: #c9ddf6; }")
        self.box_table.currentCellChanged.connect(self._select_box)
        self.box_table.itemChanged.connect(self._box_item_changed)
        self.box_table.setFixedHeight(138)
        self.score_table = QTableWidget(0, 4)
        self.score_table.setHorizontalHeaderLabels(["Box", "ch1", "ch2", "ch3"])
        self.score_table.setFixedHeight(186)
        for table in (self.box_table, self.score_table):
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.verticalHeader().setMinimumSectionSize(14)
            table.verticalHeader().setDefaultSectionSize(23 if table is self.box_table else 15)
            header = table.horizontalHeader()
            header.setFixedHeight(19)
            header.setMinimumSectionSize(26)
            header.setSectionResizeMode(QHeaderView.Stretch)
            details.addWidget(table)
        header = self.box_table.horizontalHeader()
        for column in (0, 2, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.Fixed)
            self.box_table.setColumnWidth(column, 29 if column == 0 else 34)
        details.addStretch()
        log = QFrame()
        log.setObjectName("log")
        log.setMinimumHeight(100)
        log.setMaximumHeight(166)
        messages = QVBoxLayout(log)
        messages.setContentsMargins(4, 9, 4, 4)
        self.training_status = QLabel()
        self.training_status.setStyleSheet("background: black; color: white; padding: 1px;")
        messages.addWidget(self.training_status, 0, Qt.AlignLeft)
        self.instructions = QLabel()
        self.instructions.setWordWrap(True)
        self.instructions.setAlignment(Qt.AlignTop)
        messages.addWidget(self.instructions, 1)
        details.addWidget(log, 1)
        tools = QHBoxLayout()
        tools.addStretch()
        for label, handler in (("Advanced...", self._advanced), ("Legend", self._legend)):
            button = QPushButton(label)
            button.setMinimumWidth(72)
            button.clicked.connect(handler)
            tools.addWidget(button)
        details.addLayout(tools)
        root.addWidget(details_frame)
        self._refresh()

    def _invalidate_training(self):
        self.state["trained"] = False
        self.state["analysis_valid"] = False
        self.training_step_finished = False
        self.changed = True

    def _sample_plan(self):
        if self.sample_plan_page is not None:
            return
        page = FourierSamplePlanDialog(
            self.state["training_die"], self.pages, embedded=True,
            wafer_map=self.wafer_map, orientation=self.orientation,
        )
        self.sample_plan_page = page
        page.finished.connect(self._leave_sample_plan)
        self.pages.addWidget(page)
        self.pages.setCurrentWidget(page)
        self.setWindowTitle(page.windowTitle())
        page.finish_button.setFocus()

    def _leave_sample_plan(self, result):
        page = self.sample_plan_page
        selected = page.canvas.selected_die
        self.pages.setCurrentWidget(self.training_page)
        self.pages.removeWidget(page)
        self.sample_plan_page = None
        page.deleteLater()
        self.setWindowTitle("Fourier Filter Training")
        self.sample_button.setFocus()
        if result == QDialog.Accepted and selected is not None and list(selected) != self.state["training_die"]:
            self.state["training_die"] = list(selected)
            self._invalidate_training()
            self._refresh()

    def reject(self):
        if self.training_progress is not None:
            self.training_progress.reject()
        elif self.sample_plan_page is not None:
            self.sample_plan_page.reject()
        else:
            super().reject()

    def _set_box(self):
        if not self.state["boxes"]:
            self._new_box()
            return
        self.training_step_finished = False
        self.instructions.setText("Select a box to edit or delete, or click New Box to mark another region.")
        self._refresh_controls()

    def _new_box(self):
        self.workflow_active = True
        self.editing_box_index = None
        self.first_corner = None
        self.preview.first_corner = None
        self._start_marking()
        self.instructions.setText(
            "Move the crosshair to the upper-left corner and click Mark. "
            "Then mark the lower-right corner. The shaded and outline boxes show the minimum and maximum size."
        )
        self._refresh_controls()
        self.preview.update()

    def _edit_box(self):
        if not 0 <= self.selected_box_index < len(self.state["boxes"]):
            QMessageBox.warning(self, "Set Fourier Filter Box", "Select a training box to edit.")
            return
        box = self.state["boxes"][self.selected_box_index]
        self.workflow_active = True
        self.editing_box_index = self.selected_box_index
        self.first_corner = None
        self.stage_position = (float(box["x"]), float(box["y"]))
        self.preview.stage_position = self.stage_position
        self.preview.first_corner = None
        self._start_marking()
        self.instructions.setText(
            f"Editing FF BOX {self.selected_box_index + 1}. Mark a new upper-left and lower-right corner."
        )
        self._refresh_controls()
        self.preview.update()

    def _delete_box(self):
        if not 0 <= self.selected_box_index < len(self.state["boxes"]):
            return
        self.state["boxes"].pop(self.selected_box_index)
        self.workflow_active = False
        self.editing_box_index = None
        self.first_corner = self.preview.first_corner = None
        self.selected_box_index = min(self.selected_box_index, len(self.state["boxes"]) - 1)
        self._invalidate_training()
        self._refresh()

    def _stage_origin(self):
        dx, dy = self.state["training_die"]
        return self.grid.corner(self.grid.origin[0] + dx, self.grid.origin[1] + dy)

    def _start_marking(self):
        self.preview.pan_to(self.stage_position)
        self._stage_moved(self.stage_position)

    def showEvent(self, event):
        super().showEvent(event)
        stage_link.subscribe(self._follow_stage)

    def hideEvent(self, event):
        stage_link.unsubscribe(self._follow_stage)
        super().hideEvent(event)

    def _move_from_controls(self):
        x, y = (spin.value() for spin in self.stage_axes)
        stage_link.publish(x, y, force=True)

    def _follow_stage(self, x, y):
        if not self.workflow_active:
            return
        left, top = self._stage_origin()
        position = ((x - left) / self.grid.width, (y - top) / self.grid.height)
        self.preview.pan_to(position, only_if_outside=True)
        self._stage_moved(position, publish=False)

    def _stage_moved(self, position, *, publish=True):
        self.stage_position = self.preview.stage_position = position
        if not self.workflow_active:
            return
        left, top = self._stage_origin()
        x, y = left + position[0] * self.grid.width, top + position[1] * self.grid.height
        for spin, value in zip(self.stage_axes, (x, y)):
            blocked = spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(blocked)
        if publish and self.embedded:
            stage_link.publish(x, y)
        if self.first_corner is None:
            self.instructions.setText("Click Mark for the upper-left corner.")
        else:
            width = (position[0] - self.first_corner[0]) * self.grid.width
            height = (position[1] - self.first_corner[1]) * self.grid.height
            self.instructions.setText(
                f"Width {width:.3f} µm, height {height:.3f} µm. Mark the lower-right corner.\n"
                f"{MIN_WIDTH_UM} < width < {MAX_WIDTH_UM} µm, {MIN_HEIGHT_UM} < height < {MAX_HEIGHT_UM} µm."
            )
        self.preview.update()

    def _mark_corner(self):
        if not self.workflow_active:
            self._new_box()
            return
        if self.first_corner is None:
            if any(v < 0 or v >= 1 for v in self.stage_position):
                QMessageBox.warning(self, "Puma 9 xxx", "Invalid point selected. Select a point inside the training die.")
                return
            self.first_corner = self.stage_position
            self.preview.first_corner = self.first_corner
            self.preview.pan_to(self.first_corner)
            self.instructions.setText(
                "Upper-left corner marked. Move to a lower-right point inside the size outlines and click Mark."
            )
            self._refresh_controls()
            self.preview.update()
            return
        x1, y1 = self.first_corner
        x2, y2 = self.stage_position
        self._commit_box([x1, y1, x2 - x1, y2 - y1])

    def _box_drawn(self, region):
        self.workflow_active = True
        self._commit_box(region)

    def _commit_box(self, region):
        x, y, width, height = [float(value) for value in region]
        error = _box_error(x, y, width, height, self.die_size)
        if error:
            QMessageBox.critical(
                self, "Puma 9 xxx",
                "Invalid point selected. Please select a valid point.\n"
                f"The selected box's width is {width*self.grid.width:.3f} µm,\n"
                f"and height is {height*self.grid.height:.3f} µm. The box {error}.\n"
                f"Maximum width:    {MAX_WIDTH_UM}\nMinimum width:     {MIN_WIDTH_UM}\n"
                f"Maximum height:   {MAX_HEIGHT_UM}\nMinimum height:    {MIN_HEIGHT_UM}",
            )
            return
        channels = [1, 2, 3]
        if self.editing_box_index is not None:
            channels = list(self.state["boxes"][self.editing_box_index].get("channels", channels))
        record = {
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "die_size_um": list(self.die_size),
            "channels": channels,
        }
        if self.editing_box_index is None:
            self.state["boxes"].append(record)
            self.selected_box_index = len(self.state["boxes"]) - 1
        else:
            self.state["boxes"][self.editing_box_index] = record
            self.selected_box_index = self.editing_box_index
        self.editing_box_index = None
        self.first_corner = None
        self.preview.first_corner = None
        self.workflow_active = False
        self._invalidate_training()
        self._refresh()

    def _back(self):
        if self.first_corner is not None:
            self.first_corner = None
            self.preview.first_corner = None
            self.instructions.setText("First corner cleared. Mark the upper-left corner again.")
        else:
            self.workflow_active = False
            self.editing_box_index = None
            self.instructions.setText("Box setup closed without changing the current boxes.")
        self._refresh_controls()
        self.preview.update()

    def _select_box(self, row, _column):
        if not self._loading_boxes and 0 <= row < len(self.state["boxes"]):
            self.selected_box_index = row
            self.preview.selected_box_index = row
            self.preview.update()

    def _box_item_changed(self, item):
        if self._loading_boxes or item.column() < 2:
            return
        row = item.row()
        if not 0 <= row < len(self.state["boxes"]):
            return
        channels = []
        for column in range(2, 5):
            channel_item = self.box_table.item(row, column)
            if channel_item and channel_item.checkState() == Qt.Checked:
                channels.append(column - 1)
        if not channels:
            self._loading_boxes = True
            item.setCheckState(Qt.Checked)
            self._loading_boxes = False
            QMessageBox.warning(
                self,
                "Fourier Filter Training",
                "Each training box must use at least one collection channel.",
            )
            return
        self.state["boxes"][row]["channels"] = channels
        self._invalidate_training()
        self._refresh_results()

    def _advanced(self):
        dialog = AdvancedFourierOptionsDialog(self.state["options"], self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted and self.state["options"] != dialog.result_options:
            self.state["options"] = dialog.result_options
            self._invalidate_training()
            self._refresh()

    def _rod_positions(self):
        if not self.state["trained"]:
            QMessageBox.warning(
                self,
                "Rod Positions",
                "Train the Fourier Filter before adjusting Rod Positions.",
            )
            return
        dialog = RodPositionsDialog(
            self.state["rods"],
            boxes=self.state["boxes"],
            incidence_angle=self.incidence_angle,
            enforce_specular_block=self.state["enforce_specular_block"],
            analysis_valid=self.state["analysis_valid"],
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self.state["rods"] = dialog.result_rods
            self.state["enforce_specular_block"] = dialog.result_enforce_specular
            self.state["analysis_valid"] = dialog.analysis_valid
            self.changed = True
            self._refresh()

    def _train(self):
        if self.training_progress is not None or self.workflow_active:
            return
        if skip_fourier_training(self.state):
            self._refresh_results()
            return
        errors = validate_fourier_state(self.state)
        if errors:
            QMessageBox.warning(self, "Fourier Filter Training", "\n".join(errors))
            return
        if self.embedded:
            progress = FourierTrainingProgressDialog(parent=self, embedded=True)
            self.training_progress = progress
            self.commands_frame.setEnabled(False)
            self.details_frame.setEnabled(False)
            self.footer.hide()
            self.progress.hide()
            self.content.addWidget(progress)
            progress.finished.connect(self._training_finished)
            progress.show()
            progress.pause_button.setFocus()
            return
        progress = FourierTrainingProgressDialog(parent=self)
        result = progress.exec() if hasattr(progress, "exec") else progress.exec_()
        self._training_finished(result)

    def _training_finished(self, result):
        if self.training_progress is not None:
            progress = self.training_progress
            self.training_progress = None
            self.content.removeWidget(progress)
            progress.deleteLater()
            self.commands_frame.setEnabled(True)
            self.details_frame.setEnabled(True)
            self.footer.show()
            self._refresh_controls()
        if result != QDialog.Accepted:
            self.instructions.setText("Training canceled. Previous results retained.")
            return
        self.state = train_fourier_state(self.state)
        self.training_step_finished = False
        self.changed = True
        self.instructions.setText(
            "Training complete. Click Finish, then End to retain the result before Light Training."
        )
        self._refresh()

    def _complete_training_step(self):
        if not self.state["trained"]:
            QMessageBox.warning(
                self,
                "Fourier Filter Training",
                "Create a valid training box and click Train FF before Finish.",
            )
            return
        self.workflow_active = False
        self.first_corner = None
        self.preview.first_corner = None
        self.training_step_finished = True
        self.instructions.setText("Fourier Filter setup finished. Click End to retain the result.")
        self._refresh_controls()

    def _end(self):
        if not self.changed:
            self.reject()
            return
        if not self.state["trained"] and not skip_fourier_training(self.state):
            QMessageBox.warning(self, "Fourier Filter Training", "Complete training before End.")
            return
        self.result_state = deepcopy(self.state)
        self.accept()

    def _legend(self):
        QMessageBox.information(
            self,
            "Fourier Filter Legend",
            "Red/green/blue/yellow/magenta: training boxes\n"
            "Cyan shaded box: minimum size\nCyan outline: maximum size\n"
            "Blue crosshair: stage position",
        )

    def _refresh(self):
        self._loading_boxes = True
        self.box_table.setRowCount(len(self.state["boxes"]))
        for row, box in enumerate(self.state["boxes"]):
            color = QColor(self.BOX_COLORS[row % len(self.BOX_COLORS)])
            number = QTableWidgetItem(str(row + 1))
            name = QTableWidgetItem(f"FF BOX {row + 1}")
            foreground = "white" if color.blue() > 200 and color.red() < 100 else "black"
            for column, item in enumerate((number, name)):
                item.setBackground(color)
                item.setForeground(QColor(foreground))
                self.box_table.setItem(row, column, item)
            channels = {str(c) for c in box.get("channels") or []}
            for channel in range(1, 4):
                item = QTableWidgetItem("")
                item.setCheckState(Qt.Checked if str(channel) in channels else Qt.Unchecked)
                self.box_table.setItem(row, channel + 1, item)
        if 0 <= self.selected_box_index < self.box_table.rowCount():
            self.box_table.setCurrentCell(self.selected_box_index, 0)
        self._loading_boxes = False
        self.preview.state = self.state
        self.preview.selected_box_index = self.selected_box_index
        self._refresh_results()

    def _refresh_results(self):
        die = self.state["training_die"]
        trained = self.state["trained"]
        skipped = skip_fourier_training(self.state)
        status = "Skipped" if skipped else "OK" if trained else "Not trained"
        self.training_status.setText(f"Current Training Result : {status}")
        if skipped:
            self.instructions.setText("Naturally filtered array. Use Advanced to force training.")
        elif not trained and self.state["boxes"]:
            self.instructions.setText(
                "Select the channels for each box, then click Train FF before Light Training."
            )
        elif not trained:
            self.instructions.setText(
                "Select a sample die and set a training box. Train the Fourier Filter before Light Training."
            )
        self.summary.setText(
            f"Training Die: Row {die[1]}, Column {die[0]}    Training Boxes: {len(self.state['boxes'])}"
        )
        self.progress.setValue(100 if trained else 0)
        self.score_table.setRowCount(max(11, len(self.state["boxes"])))
        self.score_table.clearContents()
        for row in range(len(self.state["boxes"])):
            self.score_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            for channel in range(1, 4):
                self.score_table.setItem(
                    row,
                    channel,
                    QTableWidgetItem(fourier_box_channel_score(self.state, row, channel)),
                )
        self._refresh_controls()

    def _refresh_controls(self):
        trained = self.state["trained"]
        skipped = skip_fourier_training(self.state)
        editing = self.workflow_active
        overview = not editing and (self.training_step_finished or skipped)
        self.training_required.setVisible(not trained and not skipped)
        self.stage_controls.setVisible(editing)
        self.preview.horizontal.setVisible(editing)
        self.preview.vertical.setVisible(editing)
        self.box_table.setEnabled(not editing)
        self.box_button.setEnabled(not editing)
        self.new_button.setEnabled(not editing)
        self.preview.box_drawing_enabled = self.workflow_active
        self.preview.update()
        self.box_commands.setVisible(not overview)
        self.edit_button.setEnabled(not editing and self.selected_box_index >= 0)
        self.delete_button.setEnabled(not editing and self.selected_box_index >= 0)
        self.sample_button.setEnabled(not editing)
        self.rod_button.setEnabled(trained and not editing)
        self.retrain_button.setEnabled(not editing and not skipped and bool(self.state["boxes"]))
        self.end_button.setEnabled(not editing and (trained or skipped or not self.changed)
                                   and (not self.embedded or not trained or self.training_step_finished))
        for button in (self.back_button, self.mark_button):
            button.setVisible(editing)
        self.train_button.setVisible(not overview and not editing and not trained)
        self.train_button.setEnabled(bool(self.state["boxes"]))
        self.finish_button.setVisible(not overview and not editing and trained)
        self.cancel_button.setVisible(not overview)
        self.progress.setVisible(not overview and not editing)


class FourierTrainingProgressDialog(QDialog):
    def __init__(self, parent=None, *, embedded=False):
        super().__init__(parent)
        self.setWindowTitle("Training Progress")
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.setFixedSize(430, 150)
        self.paused = False
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Training Progress" if embedded else "Training Fourier Filter for selected boxes and channels..."))
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self._toggle_pause)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._advance)
        self.finished.connect(lambda _result: self.timer.stop())
        self.timer.start(50 if embedded else 15)
        self.increment = 2 if embedded else 20

    def _toggle_pause(self):
        self.paused = not self.paused
        self.pause_button.setText("Resume" if self.paused else "Pause")

    def _advance(self):
        if self.paused:
            return
        value = min(100, self.progress.value() + self.increment)
        self.progress.setValue(value)
        if value >= 100:
            self.timer.stop()
            self.accept()


class FourierPreview(QWidget):
    def __init__(self, state, on_stage_moved=None, on_box_drawn=None, parent=None, *, die_size=(5100, 16600)):
        super().__init__(parent)
        self.die_size = die_size
        self.horizontal = QScrollBar(Qt.Horizontal, self)
        self.vertical = QScrollBar(Qt.Vertical, self)
        # The zoomed view spans three maximum widths and one and a half maximum heights.
        for bar, length, span in zip((self.horizontal, self.vertical), die_size,
                                     (3 * MAX_WIDTH_UM, 1.5 * MAX_HEIGHT_UM)):
            bar.setPageStep(round(min(length, span) * 1000))
            bar.setRange(0, round(length * 1000) - bar.pageStep())
            bar.setSingleStep(1000)
            bar.valueChanged.connect(self.update)
        self.state = state
        self.on_stage_moved = on_stage_moved or (lambda position: None)
        self.on_box_drawn = on_box_drawn or (lambda region: None)
        self.stage_position = (0.15, 0.15)
        self.first_corner = None
        self.drag_start = None
        self.box_drawing_enabled = False
        self.selected_box_index = -1
        self.setMinimumSize(480, 420)

    def _point(self, event):
        return event.position() if hasattr(event, "position") else event.pos()

    def _normalized(self, point):
        die = self._die_rect()
        return (
            max(0.0, min(1.0, (point.x() - die.left()) / die.width())),
            max(0.0, min(1.0, (point.y() - die.top()) / die.height())),
        )

    def _die_rect(self):
        if self.box_drawing_enabled:
            sx = self.width() / self.horizontal.pageStep()
            sy = self.height() / self.vertical.pageStep()
            return QRectF(-self.horizontal.value() * sx, -self.vertical.value() * sy,
                          self.die_size[0] * 1000 * sx, self.die_size[1] * 1000 * sy)
        dx, dy = round(self.width() * 0.41), round(self.height() * 0.13)
        return QRectF(self.rect().adjusted(dx, dy, -dx, -dy))

    def pan_to(self, position, *, only_if_outside=False):
        for bar, fraction, length in zip((self.horizontal, self.vertical), position, self.die_size):
            coordinate = round(fraction * length * 1000)
            if not only_if_outside or not bar.value() <= coordinate <= bar.value() + bar.pageStep():
                bar.setValue(coordinate - bar.pageStep() // 4)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = self._point(event)
        if not self._die_rect().contains(int(point.x()), int(point.y())):
            return
        self.drag_start = self._normalized(point)
        self.stage_position = self.drag_start
        self.on_stage_moved(self.stage_position)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        self.stage_position = self._normalized(self._point(event))
        self.on_stage_moved(self.stage_position)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag_start is None:
            return
        end = self._normalized(self._point(event))
        start = self.drag_start
        self.drag_start = None
        self.stage_position = end
        self.on_stage_moved(end)
        x1, x2 = sorted((start[0], end[0]))
        y1, y2 = sorted((start[1], end[1]))
        die = self._die_rect()
        if (self.box_drawing_enabled and self.first_corner is None
                and (x2 - x1) * die.width() >= 3 and (y2 - y1) * die.height() >= 3):
            self.on_box_drawn([x1, y1, x2 - x1, y2 - y1])
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            die = self._die_rect()
            if self.box_drawing_enabled:
                painter.fillRect(self.rect(), QColor("#c0c0c0"))
            else:
                painter.fillRect(self.rect(), QColor("#666666"))
                margin = int(self.width() * 0.33)
                strip = self.rect().adjusted(margin, 0, -margin, 0)
                painter.fillRect(strip, QColor("white"))
                painter.fillRect(die, QColor("#c0c0c0"))
                painter.setPen(QPen(QColor("#ff00ff"), 1, Qt.DashLine))
                painter.drawRect(die)
                painter.setPen(QColor("#4444ff"))
                painter.drawLine(strip.left(), int(die.top()), strip.right(), int(die.top()))
                painter.drawLine(int(die.left()), int(die.top()), int(die.left()), self.height())
                for x in (strip.left() + 30, strip.right() - 30):
                    for y in (int(die.top()) // 2, self.height() - int(die.top()) // 2):
                        painter.setPen(QPen(QColor("#cccccc"), 1, Qt.DotLine))
                        painter.drawLine(x - 6, y, x + 6, y)
                        painter.drawLine(x, y - 6, x, y + 6)

            painter.save()
            painter.translate(die.topLeft())
            w, h = die.width(), die.height()
            painter.setClipRect(QRectF(0, 0, w, h))
            colors = FourierFilterTrainingDialog.BOX_COLORS
            for index, box in enumerate(self.state["boxes"]):
                try:
                    x, y, bw, bh = (int(float(box[k]) * scale) for k, scale in
                                    zip(("x", "y", "width", "height"), (w, h, w, h)))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if not (0 <= x < w and 0 <= y < h and 0 <= bw <= w and 0 <= bh <= h):
                    continue
                if not self.box_drawing_enabled:
                    if bw < 4 or bh < 4:
                        painter.setPen(QPen(QColor("#0000ff"), 1))
                        painter.drawLine(x - 5, y, x + 5, y)
                        painter.drawLine(x, y - 5, x, y + 5)
                        continue
                    painter.fillRect(x, y, bw, bh, QColor("black"))
                    painter.setPen(QColor("#dddd00"))
                    for px in range(x + 5, x + bw, 10):
                        for py in range(y + 5, y + bh, 12):
                            painter.drawPoint(px, py)
                width = 2 if index == self.selected_box_index else 1
                painter.setPen(QPen(QColor(colors[index % len(colors)]), width))
                painter.drawRect(x, y, bw, bh)
            if self.first_corner is not None:
                x, y = self.first_corner
                sx, sy = w / self.die_size[0], h / self.die_size[1]
                painter.fillRect(QRectF(x*w, y*h, MIN_WIDTH_UM*sx, MIN_HEIGHT_UM*sy), QColor("#00ffff"))
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor("#00ffff"), 2, Qt.DashLine))
                painter.drawRect(QRectF(x*w, y*h, MAX_WIDTH_UM*sx, MAX_HEIGHT_UM*sy))
            sx = int(self.stage_position[0] * w)
            sy = int(self.stage_position[1] * h)
            painter.setPen(QPen(QColor("#164ae8"), 2))
            painter.drawLine(sx - 8, sy, sx + 8, sy)
            painter.drawLine(sx, sy - 8, sx, sy + 8)
            painter.restore()
            if self.first_corner is not None:
                # At full range the 3 µm strip can be under two pixels high.
                painter.setBrush(Qt.NoBrush)
                painter.fillRect(10, 10, 19, 12, QColor("#00ffff"))
                painter.setPen(QPen(QColor("#00ffff"), 2, Qt.DashLine))
                painter.drawRect(154, 10, 19, 12)
                painter.setPen(QColor("#222222"))
                painter.drawText(36, 21, f"Min {MIN_WIDTH_UM} × {MIN_HEIGHT_UM} µm")
                painter.drawText(181, 21, f"Max {MAX_WIDTH_UM} × {MAX_HEIGHT_UM} µm")
        finally:
            painter.end()


class FourierSamplePlanDialog(QDialog):
    def __init__(self, selected_die, parent=None, *, wafer_map=None, orientation=180, embedded=False):
        super().__init__(parent)
        self.setWindowTitle("Fourier Filter Sample Plan")
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(908, 940)
        self.setStyleSheet(
            "QDialog { background: #ece9d8; }"
            "QLabel#dieCount { background: #faf9f1; border: 2px inset #ece9d8; padding: 1px 3px; }"
        )
        layout = QVBoxLayout(self)
        if embedded:
            layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = TrainingDieCanvas(selected_die, wafer_map=wafer_map, orientation=orientation)
        layout.addWidget(self.canvas, 1)
        footer = QGridLayout()
        footer.setColumnStretch(0, 1)
        footer.setColumnStretch(2, 1)
        history = QHBoxLayout()
        self.undo_button = QPushButton("<< Undo")
        self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button = QPushButton("Redo >>")
        self.redo_button.clicked.connect(self.canvas.redo)
        history.addWidget(self.undo_button)
        history.addWidget(self.redo_button)
        footer.addLayout(history, 0, 0, Qt.AlignCenter)
        actions = QHBoxLayout()
        self.finish_button = QPushButton("Finish")
        self.finish_button.clicked.connect(self.accept)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        actions.addWidget(self.finish_button)
        actions.addWidget(self.cancel_button)
        footer.addLayout(actions, 0, 1, Qt.AlignCenter)
        self.reset_button = QPushButton("Reset Zoom")
        self.reset_button.clicked.connect(self.canvas.reset_zoom)
        footer.addWidget(self.reset_button, 0, 2, Qt.AlignCenter)
        for button in (self.undo_button, self.redo_button, self.finish_button,
                       self.cancel_button, self.reset_button):
            button.setStyleSheet("min-width: 80px; min-height: 20px; padding: 1px 3px;")
            button.setAutoDefault(False)
        self.finish_button.setDefault(True)
        hint = QLabel("To zoom, hold down the 'SHIFT' key, click and drag.")
        footer.addWidget(hint, 1, 0, 1, 3, Qt.AlignCenter)
        total = QHBoxLayout()
        total.addWidget(QLabel("Total Number of Die Selected for Fourier Filter Training"))
        self.count = QLabel()
        self.count.setObjectName("dieCount")
        self.count.setFixedWidth(48)
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        total.addWidget(self.count)
        footer.addLayout(total, 2, 0, 1, 3, Qt.AlignCenter)
        layout.addLayout(footer)
        self.canvas.on_change = self._refresh_controls
        self._refresh_controls()

    def _refresh_controls(self):
        self.undo_button.setEnabled(bool(self.canvas.undo_stack))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))
        self.reset_button.setVisible(self.canvas.zoom > 1)
        selected = self.canvas.selected_die is not None
        self.count.setText("1" if selected else "0")
        self.finish_button.setEnabled(selected)


class TrainingDieCanvas(QWidget):
    def __init__(self, selected_die, parent=None, *, wafer_map=None, orientation=180):
        super().__init__(parent)
        self.grid = _training_grid(wafer_map)
        self.orientation = orientation_degrees(orientation)
        self.reference_die = (0, 0)
        # Fourier recipes store offsets from the origin, with rows increasing downwards.
        ox, oy = self.grid.origin
        self.sites = {
            (col - ox, row - oy): self.grid.corner(col, row)
            for col, row in self.grid.cells()
        }
        self.selected_die = tuple(selected_die or self.reference_die)
        if self.selected_die not in self.sites:
            self.selected_die = min(self.sites, key=lambda p: p[0]**2 + p[1]**2, default=None)
        self.undo_stack = []
        self.redo_stack = []
        self.on_change = lambda: None
        self.zoom = 1.0
        self.view_center = QPointF()
        self.zoom_start = self.zoom_end = None
        self.setMinimumSize(480, 440)
        self.setToolTip("Cyan: reference die. Magenta outline: Fourier Filter training die.")

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self.selected_die)
        self.selected_die = self.undo_stack.pop()
        self.update()
        self.on_change()

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self.selected_die)
        self.selected_die = self.redo_stack.pop()
        self.update()
        self.on_change()

    def _geometry(self):
        scale = (min(self.width(), self.height()) - 40) * self.zoom / self.grid.diameter
        center = QPointF(self.width() / 2, self.height() / 2) - self.view_center * scale
        return center, scale

    def _stage_point(self, pos):
        center, scale = self._geometry()
        return (pos - center) / scale

    def reset_zoom(self):
        self.zoom = 1.0
        self.view_center = QPointF()
        self.update()
        self.on_change()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        if event.modifiers() & Qt.ShiftModifier:
            self.zoom_start = self.zoom_end = pos
            return
        point = self._stage_point(pos)
        grid = self.grid
        col = floor((point.x() - grid.left) / grid.width)
        row = floor((point.y() - grid.top) / grid.height)
        selected = (col - grid.origin[0], row - grid.origin[1])
        if selected in self.sites and selected != self.selected_die:
            self.undo_stack.append(self.selected_die)
            self.redo_stack.clear()
            self.selected_die = selected
            self.update()
            self.on_change()

    def mouseMoveEvent(self, event):
        if self.zoom_start is not None:
            self.zoom_end = event.position() if hasattr(event, "position") else QPointF(event.pos())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.zoom_start is None or event.button() != Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
        rect = QRectF(self.zoom_start, pos).normalized().intersected(QRectF(self.rect()))
        self.zoom_start = self.zoom_end = None
        if min(rect.width(), rect.height()) >= 6:
            factor = min(self.width() / rect.width(), self.height() / rect.height())
            if factor > 1 and self.zoom < 32:
                self.view_center = self._stage_point(rect.center())
                self.zoom = min(32.0, self.zoom * factor)
                self.on_change()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#808080"))
            center, scale = self._geometry()
            radius = self.grid.radius * scale
            painter.save()
            painter.translate(center)
            painter.rotate(self.orientation)
            wafer = QPainterPath()
            wafer.addEllipse(QPointF(), radius, radius)
            notch = QPainterPath()
            notch.addEllipse(QPointF(0, -radius), radius * .011, radius * .014)
            painter.setBrush(QColor("white"))
            painter.setPen(QPen(QColor("#222222"), 1))
            painter.drawPath(wafer.subtracted(notch))
            painter.restore()
            w, h = self.grid.width * scale, self.grid.height * scale
            dx, dy = min(2, w * .16), min(3, h * .13)
            painter.setPen(Qt.NoPen)
            gray, cyan = QColor("#c0c0c0"), QColor("#00eeee")
            for die, (left, top) in self.sites.items():
                x, y = center.x() + left * scale, center.y() + top * scale
                if x + w < 0 or x >= self.width() or y + h < 0 or y >= self.height():
                    continue
                cell = QRectF(x + dx, y + dy, w - 2*dx, h - 2*dy)
                painter.fillRect(cell, cyan if die == self.reference_die else gray)
                if die == self.selected_die:
                    painter.setPen(QPen(QColor("#ff00ff"), 2, Qt.DotLine))
                    painter.drawRect(cell)
                    painter.setPen(Qt.NoPen)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor("#222222"))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            if not self.sites:
                painter.drawText(self.rect(), Qt.AlignCenter, "No valid training die on the current wafer map.")
            if self.zoom_start is not None:
                painter.setPen(QPen(QColor("#1458b8"), 1, Qt.DashLine))
                painter.setBrush(QColor(50, 130, 240, 40))
                painter.drawRect(QRectF(self.zoom_start, self.zoom_end).normalized())
        finally:
            painter.end()


class FourierBoxDialog(QDialog):
    def __init__(self, boxes, parent=None):
        super().__init__(parent)
        self.boxes = deepcopy(boxes or [])
        self.setWindowTitle("Set Fourier Filter Box")
        self.setFixedSize(520, 430)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Define training boxes and assign one or more collection channels."))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["X", "Y", "Width", "Height", "Channels"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.cellClicked.connect(self._load_box)
        layout.addWidget(self.table)
        form = QGridLayout()
        self.x = self._fraction_spin(0.20)
        self.y = self._fraction_spin(0.20)
        self.width_spin = self._fraction_spin(0.25)
        self.height_spin = self._fraction_spin(0.25)
        for row, (name, control) in enumerate([("X:", self.x), ("Y:", self.y), ("Width:", self.width_spin), ("Height:", self.height_spin)]):
            form.addWidget(QLabel(name), row, 0)
            form.addWidget(control, row, 1)
        layout.addLayout(form)
        self.channels = [QCheckBox("Channel 1 (Left)"), QCheckBox("Channel 2 (Right)"), QCheckBox("Channel 3 (Center)")]
        for box in self.channels:
            box.setChecked(True)
            layout.addWidget(box)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        new_box = QPushButton("New Box")
        new_box.clicked.connect(self._add_box)
        edit_box = QPushButton("Edit Box")
        edit_box.clicked.connect(self._edit_box)
        delete_box = QPushButton("Delete Box")
        delete_box.clicked.connect(self._delete_box)
        finish = QPushButton("Finish")
        finish.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(new_box)
        buttons.addWidget(edit_box)
        buttons.addWidget(delete_box)
        buttons.addStretch(1)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self._refresh_table()

    @staticmethod
    def _fraction_spin(value):
        spin = QDoubleSpinBox()
        spin.setRange(0.05, 0.90)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setValue(value)
        return spin

    def _add_box(self):
        record = self._box_record()
        if record is None:
            return
        self.boxes.append(record)
        self._refresh_table()

    def _edit_box(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Set Fourier Filter Box", "Select a training box to edit.")
            return
        record = self._box_record()
        if record is None:
            return
        self.boxes[row] = record
        self._refresh_table()
        self.table.selectRow(row)

    def _box_record(self):
        if self.x.value() + self.width_spin.value() > 0.95 or self.y.value() + self.height_spin.value() > 0.95:
            QMessageBox.warning(self, "Set Fourier Filter Box", "The training box exceeds the maximum allowed image area.")
            return None
        channels = [index + 1 for index, box in enumerate(self.channels) if box.isChecked()]
        if not channels:
            QMessageBox.warning(self, "Set Fourier Filter Box", "Select at least one collection channel.")
            return None
        return {
            "x": self.x.value(),
            "y": self.y.value(),
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "channels": channels,
        }

    def _delete_box(self):
        row = self.table.currentRow()
        if row >= 0:
            self.boxes.pop(row)
            self._refresh_table()

    def _load_box(self, row, column):
        if not 0 <= row < len(self.boxes):
            return
        record = self.boxes[row]
        for control, key in (
            (self.x, "x"),
            (self.y, "y"),
            (self.width_spin, "width"),
            (self.height_spin, "height"),
        ):
            control.setValue(float(record.get(key, control.value())))
        selected = set(record.get("channels", []))
        for index, check in enumerate(self.channels, start=1):
            check.setChecked(index in selected)

    def _refresh_table(self):
        self.table.setRowCount(len(self.boxes))
        for row, record in enumerate(self.boxes):
            values = [
                f"{float(record.get('x', 0)):.2f}",
                f"{float(record.get('y', 0)):.2f}",
                f"{float(record.get('width', 0)):.2f}",
                f"{float(record.get('height', 0)):.2f}",
                ", ".join(str(value) for value in record.get("channels", [])),
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))


class AdvancedFourierOptionsDialog(QDialog):
    def __init__(self, options, parent=None):
        super().__init__(parent)
        options = options or {}
        self.result_options = None
        self.setWindowTitle("Advanced Fourier Filter Options")
        self.setFixedSize(560, 330)
        layout = QVBoxLayout(self)
        self.user_plan = QCheckBox("User defined Fourier Filter training sample plan")
        self.naturally_filtered = QCheckBox("Naturally Fourier filtered array (simulation)")
        self.naturally_filtered.setChecked(bool(options.get("naturally_filtered")))
        self.force_training = QCheckBox("Force training even if the layer is naturally Fourier filtered")
        self.use_test_optics = QCheckBox("Use Test Optics for Fourier Filter Training")
        self.user_plan.setChecked(bool(options.get("user_plan")))
        self.force_training.setChecked(bool(options.get("force_training")))
        self.use_test_optics.setChecked(bool(options.get("use_test_optics")))
        for check in (self.user_plan, self.naturally_filtered, self.force_training, self.use_test_optics):
            layout.addWidget(check)
        deck_grid = QGridLayout()
        deck_grid.addWidget(QLabel("Preferred Deck"), 0, 0)
        saved_decks = options.get("decks") if isinstance(options.get("decks"), dict) else {}
        legacy_deck = options.get("deck", "DECK 0")
        self.decks = []
        for channel in range(1, 4):
            deck_grid.addWidget(QLabel(f"Channel {channel}:"), channel, 0)
            deck = QComboBox()
            deck.addItems(["DECK 0", "DECK 1", "DECK 2"])
            deck.setCurrentText(saved_decks.get(str(channel), legacy_deck))
            deck_grid.addWidget(deck, channel, 1)
            self.decks.append(deck)
        layout.addLayout(deck_grid)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

    def _accept(self):
        self.result_options = {
            "user_plan": self.user_plan.isChecked(),
            "naturally_filtered": self.naturally_filtered.isChecked(),
            "force_training": self.force_training.isChecked(),
            "use_test_optics": self.use_test_optics.isChecked(),
            "deck": self.decks[0].currentText(),
            "decks": {
                str(channel): deck.currentText()
                for channel, deck in enumerate(self.decks, start=1)
            },
        }
        self.accept()


class RodPositionsDialog(QDialog):
    def __init__(
        self,
        rods,
        boxes=None,
        incidence_angle="Oblique",
        enforce_specular_block=False,
        analysis_valid=False,
        parent=None,
    ):
        super().__init__(parent)
        state = normalize_fourier_state({"rods": rods})
        self.result_rods = deepcopy(state["rods"])
        self.result_enforce_specular = bool(enforce_specular_block)
        self.analysis_valid = bool(analysis_valid)
        self.boxes = deepcopy(boxes or [])
        self.setWindowTitle("Fourier Filter Rod Positions")
        self.resize(1120, 700)
        layout = QVBoxLayout(self)
        aperture_controls = QHBoxLayout()
        aperture_controls.addWidget(QLabel("Numerical Aperture:"))
        self.numerical_aperture = QDoubleSpinBox()
        self.numerical_aperture.setRange(0.10, 1.40)
        self.numerical_aperture.setDecimals(2)
        self.numerical_aperture.setSingleStep(0.05)
        self.numerical_aperture.setValue(0.90)
        self.numerical_aperture.valueChanged.connect(self._aperture_changed)
        aperture_controls.addWidget(self.numerical_aperture)
        aperture_controls.addWidget(
            QLabel("Changing NA automatically recalculates enabled rod positions.")
        )
        aperture_controls.addStretch(1)
        layout.addLayout(aperture_controls)
        self.tabs = QTabWidget()
        self.pages = []
        for channel in range(1, 4):
            records = [
                deepcopy(item)
                for item in self.result_rods
                if int(item["channel"]) == channel
            ]
            page = RodChannelPage(
                channel,
                records,
                self.boxes,
                enforce_specular_block and incidence_angle == "Normal",
                self._rods_changed,
            )
            self.pages.append(page)
            self.tabs.addTab(page, ("1 (Left)", "2 (Right)", "3 (Center)")[channel - 1])
        self.table = self.pages[0].table
        layout.addWidget(self.tabs, 1)

        self.auto_summary = QLabel()
        self.auto_summary.setWordWrap(True)
        layout.addWidget(self.auto_summary)

        self.enforce_specular = QCheckBox("Enforce Specular Block in Channel 1 and 2")
        self.enforce_specular.setChecked(self.result_enforce_specular)
        self.enforce_specular.setEnabled(incidence_angle == "Normal")
        self.enforce_specular.toggled.connect(self._specular_changed)
        layout.addWidget(self.enforce_specular)
        if incidence_angle != "Normal":
            layout.addWidget(QLabel("Specular blocking is available only with Normal incidence angle."))

        buttons = QHBoxLayout()
        analyze = QPushButton("Analyze")
        analyze.clicked.connect(self._analyze)
        self.recalc_button = QPushButton("Recalc Rods")
        self.recalc_button.clicked.connect(self._recalc_rods)
        self.box_selector = QComboBox()
        self.box_selector.addItems(
            [f"Training Box {index + 1}" for index in range(len(self.boxes))]
        )
        self.box_selector.currentIndexChanged.connect(self._box_changed)
        self.view_images = QPushButton("View Images")
        self.view_images.setEnabled(self.analysis_valid and bool(self.boxes))
        self.view_images.clicked.connect(self._view_images)
        zoom = QPushButton("Zoom")
        zoom.clicked.connect(self._zoom)
        legend = QPushButton("Legend")
        legend.clicked.connect(self._legend)
        finish = QPushButton("Finish")
        finish.clicked.connect(self._finish)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for button in (analyze, self.recalc_button):
            buttons.addWidget(button)
        buttons.addWidget(self.box_selector)
        buttons.addWidget(self.view_images)
        buttons.addWidget(zoom)
        buttons.addWidget(legend)
        buttons.addStretch(1)
        buttons.addWidget(finish)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self._update_auto_summary()

    def _invalidate_analysis(self):
        self.analysis_valid = False
        self.view_images.setEnabled(False)

    def _rods_changed(self):
        self._invalidate_analysis()
        self._update_auto_summary()

    def _update_auto_summary(self):
        counts = [
            sum(bool(record.get("enabled")) for record in page.records)
            for page in self.pages
        ]
        self.auto_summary.setText(
            "Curve result: "
            + " | ".join(
                f"CH{channel}: {count} rod{'s' if count != 1 else ''}"
                for channel, count in enumerate(counts, start=1)
            )
        )

    def _specular_changed(self, checked):
        for index, page in enumerate(self.pages):
            page.set_specular(bool(checked and index < 2))
        self._invalidate_analysis()

    def _box_changed(self, index):
        for page in self.pages:
            page.chart.box_index = max(0, index)
            page.chart.update()

    def _analyze(self):
        if not self._collect_rods():
            return
        for page in self.pages:
            page.analyze()
        self._collect_rods()
        self.analysis_valid = True
        self.view_images.setEnabled(bool(self.boxes))

    def _recalc_rods(self):
        for page in self.pages:
            page.recalculate(self.numerical_aperture.value())
        self._rods_changed()

    def _aperture_changed(self, value):
        for page in self.pages:
            page.recalculate(value)
        self._rods_changed()

    def _view_images(self):
        dialog = FourierImagesDialog(self.box_selector.currentIndex(), self)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _zoom(self):
        for page in self.pages:
            page.chart.zoomed = not page.chart.zoomed
            page.chart.update()

    def _legend(self):
        QMessageBox.information(
            self,
            "Spectral Energy Chart Legend",
            "Green: spectral energy\nRed: background energy\n"
            "Colored vertical lines: enabled rods\nBlue: fixed specular-block rod",
        )

    def _collect_rods(self):
        records = []
        for page in self.pages:
            channel_records = page.collect()
            if channel_records is None:
                return False
            records.extend(channel_records)
        self.result_rods = records
        return True

    def _finish(self):
        if not self._collect_rods():
            return
        self.result_enforce_specular = (
            self.enforce_specular.isEnabled() and self.enforce_specular.isChecked()
        )
        self.accept()


class RodChannelPage(QWidget):
    def __init__(self, channel, records, boxes, specular, on_changed, parent=None):
        super().__init__(parent)
        self.channel = channel
        self.records = deepcopy(records)
        self.on_changed = on_changed
        self._loading = False
        layout = QHBoxLayout(self)
        self.chart = SpectralEnergyChart(
            channel,
            self.records,
            boxes,
            specular,
            self._rod_dragged,
        )
        layout.addWidget(self.chart, 1)
        side = QVBoxLayout()
        side.addWidget(QLabel(f"Rod Positions - Channel {channel}"))
        self.auto_status = QLabel()
        self.auto_status.setWordWrap(True)
        side.addWidget(self.auto_status)
        self.table = QTableWidget(len(self.records), 5)
        self.table.setHorizontalHeaderLabels(
            ["Deck", "Rod", "Enable", "Position", "Training Score"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._item_changed)
        side.addWidget(self.table, 1)
        layout.addLayout(side)
        self._refresh_table()

    def _refresh_table(self):
        self._loading = True
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            deck = QTableWidgetItem(f"DECK {int(record.get('deck', 1))}")
            deck.setFlags(deck.flags() & ~Qt.ItemIsEditable)
            rod = QTableWidgetItem(str(record["rod"]))
            rod.setFlags(rod.flags() & ~Qt.ItemIsEditable)
            enabled = QTableWidgetItem("")
            enabled.setCheckState(Qt.Checked if record.get("enabled") else Qt.Unchecked)
            score = QTableWidgetItem(str(record.get("score", "-")))
            score.setFlags(score.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 0, deck)
            self.table.setItem(row, 1, rod)
            self.table.setItem(row, 2, enabled)
            self.table.setItem(row, 3, QTableWidgetItem(f"{float(record['position']):.3f}"))
            self.table.setItem(row, 4, score)
        self._loading = False
        self._update_status()

    def _update_status(self):
        enabled_count = sum(bool(record.get("enabled")) for record in self.records)
        self.auto_status.setText(
            f"Enabled rods: {enabled_count} of {MAX_RODS_PER_CHANNEL}"
        )

    def _item_changed(self, item):
        if self._loading or not 0 <= item.row() < len(self.records):
            return
        row = item.row()
        if item.column() == 2:
            self.records[row]["enabled"] = item.checkState() == Qt.Checked
        elif item.column() == 3:
            try:
                position = float(item.text())
            except ValueError:
                return
            if 0.0 <= position <= 1.0:
                self.records[row]["position"] = position
        self.records[row]["score"] = "-"
        self.chart.rods = self.records
        self.chart.update()
        self._update_status()
        self.on_changed()

    def _rod_dragged(self, row, position):
        self.records[row]["position"] = position
        self.records[row]["score"] = "-"
        self._loading = True
        self.table.item(row, 3).setText(f"{position:.3f}")
        self.table.item(row, 4).setText("-")
        self._loading = False
        self.on_changed()

    def set_specular(self, enabled):
        self.chart.specular = enabled
        self.chart.update()

    def collect(self):
        records = []
        for row, record in enumerate(self.records):
            try:
                position = float(self.table.item(row, 3).text())
            except (AttributeError, TypeError, ValueError):
                QMessageBox.warning(self, "Rod Positions", "Rod positions must be numeric.")
                return None
            if not 0.0 <= position <= 1.0:
                QMessageBox.warning(
                    self,
                    "Rod Positions",
                    "Rod positions must be between 0.000 and 1.000.",
                )
                return None
            records.append(
                {
                    "rod": int(record["rod"]),
                    "deck": int(record.get("deck", 1)),
                    "enabled": self.table.item(row, 2).checkState() == Qt.Checked,
                    "channel": self.channel,
                    "position": position,
                    "score": self.table.item(row, 4).text(),
                }
            )
        self.records = records
        self.chart.rods = self.records
        return deepcopy(records)

    def analyze(self):
        if self.collect() is None:
            return
        samples = spectral_energy_samples(
            self.channel,
            self.chart.box_index,
        )
        baseline = max(value for _position, value, _background in samples)
        maximum_depth = max(
            0.01,
            baseline - min(value for _position, value, _background in samples),
        )
        self._loading = True
        for row, record in enumerate(self.records):
            energy, _background = spectral_energy_at(
                self.channel,
                record["position"],
                self.chart.box_index,
            )
            depth_ratio = max(0.0, min(1.0, (baseline - energy) / maximum_depth))
            score = f"{70.0 + depth_ratio * 29.0:.1f}" if record["enabled"] else "-"
            record["score"] = score
            self.table.item(row, 4).setText(score)
        self._loading = False
        self.chart.update()

    def recalculate(self, numerical_aperture=0.90):
        channel_rods = recalculate_rod_records(
            self.records,
            self.chart.boxes,
            numerical_aperture,
        )
        self.records = [
            record for record in channel_rods
            if int(record["channel"]) == self.channel
        ]
        self.chart.rods = self.records
        self._refresh_table()
        self.chart.update()


class SpectralEnergyChart(QWidget):
    ROD_COLORS = ["#2857e8", "#ed3ad2", "#189940", "#00c9d8", "#e12d2d"]

    def __init__(self, channel, rods, boxes, specular, on_dragged, parent=None):
        super().__init__(parent)
        self.channel = channel
        self.rods = rods
        self.boxes = boxes
        self.box_index = 0
        self.specular = specular
        self.on_dragged = on_dragged
        self.drag_row = None
        self.zoomed = False
        self.setMinimumSize(570, 430)

    def _plot_rect(self):
        return (48, 28, max(1, self.width() - 70), max(1, self.height() - 76))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        left, _top, width, _height = self._plot_rect()
        nearest = None
        distance = 12.0
        for row, record in enumerate(self.rods):
            if not record.get("enabled"):
                continue
            x = left + float(record["position"]) * width
            if abs(pos.x() - x) < distance:
                distance = abs(pos.x() - x)
                nearest = row
        self.drag_row = nearest

    def mouseMoveEvent(self, event):
        if self.drag_row is None:
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        left, _top, width, _height = self._plot_rect()
        position = max(0.0, min(1.0, (pos.x() - left) / width))
        self.rods[self.drag_row]["position"] = position
        self.on_dragged(self.drag_row, position)
        self.update()

    def mouseReleaseEvent(self, event):
        self.drag_row = None

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#d3d0c8"))
            left, top, width, height = self._plot_rect()
            painter.setPen(QPen(QColor("#333333"), 1))
            painter.drawLine(left, top + height, left + width, top + height)
            painter.drawLine(left, top, left, top + height)
            painter.drawText(8, 20, "Energy")
            painter.drawText(left + width // 2 - 24, self.height() - 12, "Position")
            scale = 1.45 if self.zoomed else 1.0
            previous_green = None
            previous_red = None
            for pixel in range(width + 1):
                normalized = pixel / max(1, width)
                green, red = spectral_energy_at(self.channel, normalized, self.box_index)
                x = left + pixel
                green_point = (x, top + height - int(green * height * 0.92 * scale))
                red_point = (x, top + height - int(red * height * 0.92 * scale))
                if previous_green:
                    painter.setPen(QPen(QColor("#00b928"), 1))
                    painter.drawLine(previous_green[0], previous_green[1], green_point[0], green_point[1])
                    painter.setPen(QPen(QColor("#e12b2b"), 1))
                    painter.drawLine(previous_red[0], previous_red[1], red_point[0], red_point[1])
                previous_green = green_point
                previous_red = red_point
            for row, record in enumerate(self.rods):
                if not record.get("enabled"):
                    continue
                color = QColor(self.ROD_COLORS[(int(record.get("deck", 1)) - 1) % len(self.ROD_COLORS)])
                x = left + int(float(record["position"]) * width)
                painter.setPen(QPen(color, 2))
                painter.drawLine(x, top, x, top + height)
            if self.specular and self.channel in (1, 2):
                x = left + width // 2
                painter.setPen(QPen(QColor("#1a4aa5"), 3))
                painter.drawLine(x, top, x, top + height)
        finally:
            painter.end()


class FourierImagesDialog(QDialog):
    def __init__(self, box_index, parent=None):
        super().__init__(parent)
        self.box_index = max(0, int(box_index))
        self.previews = []
        self.setWindowTitle("AIT Char - Fourier Filter Images")
        self.resize(1180, 760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)
        layout.addWidget(self._menu_bar())
        layout.addWidget(self._display_controls())

        self.heading = QLabel(
            f"Training Box {self.box_index + 1}: Fourier Filter image comparison"
        )
        self.heading.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.heading)
        images = QGridLayout()
        images.setContentsMargins(0, 0, 0, 0)
        images.setSpacing(3)
        images.addWidget(QLabel(""), 0, 0)
        for channel in range(1, 4):
            channel_label = QLabel(f"Channel {channel}")
            channel_label.setAlignment(Qt.AlignCenter)
            images.addWidget(channel_label, 0, channel)
        images.addWidget(QLabel("Without FF"), 1, 0)
        images.addWidget(QLabel("With FF"), 2, 0)
        for row, filtered in enumerate((False, True), start=1):
            for channel in range(1, 4):
                preview = FourierPatternPreview(filtered, channel)
                self.previews.append(preview)
                images.addWidget(preview, row, channel)
        layout.addLayout(images, 1)

        image_row = QHBoxLayout()
        image_row.addWidget(QLabel("Image(s):"))
        self.image_selector = QComboBox()
        for filtered in (False, True):
            state = "after" if filtered else "before"
            for channel in range(1, 4):
                self.image_selector.addItem(
                    f"CH{channel} Box {self.box_index + 1} {state}.mim"
                )
        self.image_selector.currentIndexChanged.connect(self._image_selected)
        image_row.addWidget(self.image_selector)
        self.image_path = QLabel()
        self.image_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        image_row.addWidget(self.image_path, 1)
        layout.addLayout(image_row)

        self.analysis_result = QLabel("Image analysis has not been run.")
        layout.addWidget(self.analysis_result)
        self.event_log = QTextEdit()
        self.event_log.setReadOnly(True)
        self.event_log.setMaximumHeight(76)
        layout.addWidget(self.event_log)

        self._append_log("AIT Char opened with six simulated Fourier images.")
        self._image_selected(0)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignRight)

    def _menu_bar(self):
        menu_bar = QMenuBar()
        file_menu = menu_bar.addMenu("File")
        file_menu.addAction("Close", self.accept)
        view_menu = menu_bar.addMenu("View")
        view_menu.addAction("Fit Images", self._fit_images)
        register_menu = menu_bar.addMenu("Register")
        register_menu.addAction("Register Images", self._register_images)
        analysis_menu = menu_bar.addMenu("Image Analysis")
        analysis_menu.addAction("Analyze FF Suppression", self._analyze_images)
        config_menu = menu_bar.addMenu("Config")
        config_menu.addAction("Reset Display", self._reset_display)
        tools_menu = menu_bar.addMenu("Tools")
        tools_menu.addAction("Refresh Images", self._refresh_images)
        print_menu = menu_bar.addMenu("Print Screen")
        print_menu.addAction("Capture Layout", self._capture_layout)
        window_menu = menu_bar.addMenu("Window")
        window_menu.addAction("Three Channel View").setEnabled(False)
        help_menu = menu_bar.addMenu("Help")
        help_menu.addAction("AIT Char Help", self._show_help)
        return menu_bar

    def _display_controls(self):
        panel = QFrame()
        controls = QHBoxLayout(panel)
        controls.setContentsMargins(4, 2, 4, 2)
        controls.addWidget(QLabel("LUT Low"))
        self.lut_low = QSpinBox()
        self.lut_low.setRange(0, 4094)
        self.lut_low.setValue(0)
        self.lut_low.valueChanged.connect(self._display_changed)
        controls.addWidget(self.lut_low)
        controls.addWidget(QLabel("High"))
        self.lut_high = QSpinBox()
        self.lut_high.setRange(1, 4095)
        self.lut_high.setValue(4095)
        self.lut_high.valueChanged.connect(self._display_changed)
        controls.addWidget(self.lut_high)
        self.auto_scale = QCheckBox("Auto Scale")
        self.auto_scale.setChecked(True)
        self.auto_scale.toggled.connect(self._auto_scale_changed)
        controls.addWidget(self.auto_scale)
        self.grid_overlay = QCheckBox("3 x 3 Grid")
        self.grid_overlay.toggled.connect(self._display_changed)
        controls.addWidget(self.grid_overlay)
        controls.addWidget(QLabel("Palette"))
        self.palette = QComboBox()
        self.palette.addItems(["Spectrum", "Grayscale"])
        self.palette.currentTextChanged.connect(self._display_changed)
        controls.addWidget(self.palette)
        controls.addWidget(QLabel("Zoom"))
        self.zoom = QComboBox()
        self.zoom.addItems(["50%", "100%", "200%"])
        self.zoom.setCurrentText("100%")
        self.zoom.currentTextChanged.connect(self._display_changed)
        controls.addWidget(self.zoom)
        self.analyze_button = QPushButton("Analyze FF")
        self.analyze_button.clicked.connect(self._analyze_images)
        controls.addWidget(self.analyze_button)
        controls.addStretch(1)
        self.lut_low.setEnabled(False)
        self.lut_high.setEnabled(False)
        return panel

    def _display_changed(self, _value=None):
        if not hasattr(self, "previews"):
            return
        low = self.lut_low.value() if hasattr(self, "lut_low") else 0
        high = self.lut_high.value() if hasattr(self, "lut_high") else 4095
        if high <= low:
            if self.sender() is self.lut_low:
                self.lut_high.setValue(min(4095, low + 1))
            else:
                self.lut_low.setValue(max(0, high - 1))
            return
        zoom = int(self.zoom.currentText().rstrip("%")) if hasattr(self, "zoom") else 100
        palette = self.palette.currentText() if hasattr(self, "palette") else "Spectrum"
        show_grid = self.grid_overlay.isChecked() if hasattr(self, "grid_overlay") else False
        for preview in self.previews:
            preview.set_display_options(low, high, palette, zoom, show_grid)

    def _auto_scale_changed(self, checked):
        self.lut_low.setEnabled(not checked)
        self.lut_high.setEnabled(not checked)
        if checked:
            self.lut_low.setValue(0)
            self.lut_high.setValue(4095)
        self._display_changed()

    def _fit_images(self):
        self.zoom.setCurrentText("100%")
        self._append_log("All six images fitted to the AIT Char workspace.")

    def _register_images(self):
        self._append_log("Before/after FF images registered by channel and training box.")

    def _analyze_images(self):
        scores = []
        for channel in range(1, 4):
            samples = spectral_energy_samples(channel, self.box_index)
            energies = [energy for _position, energy, _background in samples]
            baseline = max(energies)
            suppression = 100.0 * (baseline - min(energies)) / max(0.01, baseline)
            scores.append(suppression)
        self.analysis_result.setText(
            "FF suppression: "
            + " | ".join(
                f"CH{channel} {score:.1f}%"
                for channel, score in enumerate(scores, start=1)
            )
        )
        self._append_log("Fourier-filter suppression analysis completed.")

    def _reset_display(self):
        self.auto_scale.setChecked(True)
        self.grid_overlay.setChecked(False)
        self.palette.setCurrentText("Spectrum")
        self.zoom.setCurrentText("100%")
        self._display_changed()
        self._append_log("Display configuration reset.")

    def _refresh_images(self):
        for preview in self.previews:
            preview.update()
        self._append_log("Simulated Fourier images refreshed.")

    def _capture_layout(self):
        self._append_log("Current AIT Char layout captured in the simulated session.")

    def _show_help(self):
        QMessageBox.information(
            self,
            "AIT Char Help",
            "Compare each channel before and after Fourier filtering. "
            "Use LUT, palette, grid, and zoom controls to inspect the simulated images.",
        )

    def _image_selected(self, index):
        name = self.image_selector.itemText(max(0, index))
        self.image_path.setText(
            f"SIM:/AITChar/FF/Box{self.box_index + 1}/{name}    951 x 129    12-bit"
        )

    def _append_log(self, message):
        self.event_log.append(message)


class FourierPatternPreview(QWidget):
    def __init__(self, filtered, channel=1, parent=None):
        super().__init__(parent)
        self.filtered = filtered
        self.channel = channel
        self.lut_low = 0
        self.lut_high = 4095
        self.palette = "Spectrum"
        self.zoom_percent = 100
        self.show_grid = False
        self.setMinimumSize(250, 210)

    def set_display_options(self, low, high, palette, zoom_percent, show_grid):
        self.lut_low = int(low)
        self.lut_high = int(high)
        self.palette = str(palette)
        self.zoom_percent = int(zoom_percent)
        self.show_grid = bool(show_grid)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            grayscale = self.palette == "Grayscale"
            zoom_scale = max(0.5, self.zoom_percent / 100.0)
            painter.fillRect(self.rect(), QColor("#343434" if grayscale else "#111b20"))
            painter.save()
            painter.translate(self.width() / 2, self.height() / 2)
            painter.scale(zoom_scale, zoom_scale)
            painter.translate(-self.width() / 2, -self.height() / 2)
            paint_simulated_die(
                painter,
                self.rect(),
                channel=self.channel,
                filtered=self.filtered,
                grayscale=grayscale,
            )
            painter.restore()
            if self.show_grid:
                painter.setPen(QPen(QColor(245, 245, 245, 150), 1))
                for column in range(1, 3):
                    x = self.width() * column // 3
                    painter.drawLine(x, 0, x, self.height())
                for row in range(1, 3):
                    y = self.height() * row // 3
                    painter.drawLine(0, y, self.width(), y)
            painter.fillRect(0, 0, self.width(), 25, QColor(10, 15, 18, 185))
            painter.setPen(QColor("#ffffff"))
            painter.drawText(
                self.rect(),
                Qt.AlignTop | Qt.AlignHCenter,
                f"CH{self.channel} - "
                + ("With Fourier Filtering" if self.filtered else "Without Fourier Filtering"),
            )
        finally:
            painter.end()

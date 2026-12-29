from __future__ import annotations
from ...photo_wafer import die_rect, photo_die

from copy import deepcopy
from math import exp, floor, isfinite, sin

from ... import theme
from ...qt_compat import (
    QAction,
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
    QScrollArea,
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
from .. import stage_link
from ..die_grid import InspectionGrid
from ..klarf_output import orientation_degrees

MAX_RODS_PER_CHANNEL = 11
DECK_OPTIONS = tuple(f"DECK {i}" for i in range(6))
DECK_COLORS = ("#123ae4", "#ce00ce", "#008000", "#00838b", "#cb1414")
# Figures 4-28 and 4-31. Both side channels use the side-channel travel limits.
SIDE_LIMITS = ((-6.500, 32.072), (-32.072, 1.000), (-32.072, 4.500),
               (-1.500, 32.072), (-32.072, 32.072))
CENTER_LIMITS = ((-7.500, 32.760), (-32.760, 0.500), (-32.760, 1.500),
                 (-4.000, 32.760), (-32.760, 32.760))


def rod_limits(channel, deck):
    return (CENTER_LIMITS if channel == 3 else SIDE_LIMITS)[deck - 1]


def rod_span(channel):
    return 66.0 if channel == 3 else 72.0


def rod_value(channel, position):
    """Keep recipe coordinates normalized and expose signed chart units to the operator."""
    return (position - 0.5) * rod_span(channel)


def rod_fraction(channel, value):
    return 0.5 + value / rod_span(channel)


def rod_home(channel, deck):
    low, high = rod_limits(channel, deck)
    return low if deck in (2, 3) else high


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
    box_shift = (max(0, int(box_index)) % 10) * 0.035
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
    low, high = (rod_fraction(channel, edge) for edge in rod_limits(channel, 5))
    mapped = [max(low, min(high, 0.5 + (position - 0.5) * scale)) for position in merged]
    unique = []
    for position in mapped:
        if not unique or abs(position - unique[-1]) >= 0.015:
            unique.append(position)
    return unique[:MAX_RODS_PER_CHANNEL]


def recalculate_rod_records(rods, boxes=None, numerical_aperture=0.90, *, decks=None):
    state = normalize_fourier_state({"rods": rods})
    result = deepcopy(state["rods"])
    for channel in range(1, 4):
        records = [record for record in result if int(record["channel"]) == channel]
        positions = automatic_rod_positions(channel, boxes, numerical_aperture)
        preference = (decks or {}).get(str(channel), "DECK 0")
        preferred = DECK_OPTIONS.index(preference) if preference in DECK_OPTIONS else 0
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
            # DECK 0 retains automatic placement. A preferred deck can run out of rods.
            if preferred:
                preferred_decks = (preferred, *(d for d in preferred_decks if d != preferred))
            target = rod_value(channel, position)
            record = next(
                (
                    candidate
                    for deck in preferred_decks
                    if rod_limits(channel, deck)[0] <= target <= rod_limits(channel, deck)[1]
                    for candidate in records
                    if int(candidate.get("deck", 1)) == deck and candidate["rod"] not in used
                ),
                None,
            )
            if record is None:
                continue
            record["enabled"] = True
            record["position"] = position
            used.add(record["rod"])
    return result


def _default_rods():
    deck_by_rod = (1, 1, 1, 2, 3, 3, 3, 4, 5, 5, 5)
    return [
        {
            "channel": channel,
            "rod": rod,
            "deck": deck_by_rod[rod - 1],
            "enabled": False,
            "position": rod_fraction(channel, rod_home(channel, deck_by_rod[rod - 1])),
            "score": "-",
        }
        for channel in range(1, 4)
        for rod in range(1, MAX_RODS_PER_CHANNEL + 1)
    ]


def analyze_rod_scores(rods, boxes, na, normal, specular):
    """Simulate suppression from the distance to each box's diffraction minima."""
    scores = []
    for index, box in enumerate(boxes):
        row = []
        for channel in range(1, 4):
            if str(channel) not in {str(c) for c in box.get("channels", [])}:
                row.append(None)
                continue
            active = [r["position"] for r in rods if r["channel"] == channel and r["enabled"]]
            targets = find_spectral_troughs(spectral_energy_samples(channel, index))
            low, high = rod_limits(channel, 5)
            values = [max(low, min(high, rod_value(channel, p) * 0.90 / na)) for p in targets]
            if normal and channel < 3:
                values.append(0.0)
                if specular:
                    active.append(0.5)
            # A simulated rod attenuates nearby lines most strongly at its center.
            coverage = [max((exp(-((rod_value(channel, p) - v) / 1.6) ** 2)
                             for p in active), default=0.0) for v in values]
            row.append(round(100 * sum(coverage) / max(1, len(coverage)), 2))
        scores.append(row)
    return scores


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
    scores = state.get("rod_scores")
    if scores is None:
        # Older saved recipes do not include per-box analysis.
        scores = analyze_rod_scores(state.get("rods", []), boxes, 0.90, False, False)
    if row >= len(scores) or len(scores[row]) < channel:
        return "0.00"
    return f"{scores[row][channel - 1] or 0.0:.2f}"


def fourier_channel_training_score(state, channel: int) -> str:
    """Scores for a 1-based channel, in training-box order.

    Several boxes that include the channel are joined the same way their score
    table cells read. An untrained recipe or a channel outside every box is 0.00.
    """
    state = state if isinstance(state, dict) else {}
    scores = [
        fourier_box_channel_score(state, row, channel)
        for row, box in enumerate(state.get("boxes") or [])
        if state.get("trained") and str(channel) in {str(c) for c in box.get("channels", [])}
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
        "rod_na": 0.90,
        "enforce_specular_block": False,
        "analysis_valid": False,
        "trained": False,
    }


def _deck_preferences(options):
    common = options.get("deck", "DECK 0")
    saved = options.get("decks")
    if not isinstance(saved, dict):
        saved = {}
    # A legacy setup can contain three distinct preferences. Never flatten it on open.
    if "deck" in options and len(set(map(str, saved.values()))) <= 1:
        return dict.fromkeys(("1", "2", "3"), str(common))
    return {str(i): str(saved.get(str(i), common)) for i in (1, 2, 3)}


def normalize_fourier_state(state):
    result = default_fourier_state()
    if not isinstance(state, dict):
        return result
    if state.get("photo_rect"):
        result["photo_rect"] = list(state["photo_rect"])
    die = state.get("training_die")
    if isinstance(die, (list, tuple)) and len(die) == 2:
        result["training_die"] = [int(die[0]), int(die[1])]
    for box in state.get("boxes") or []:
        box = deepcopy(box) if isinstance(box, dict) else {}
        if not isinstance(box.get("channels"), (list, tuple, set)):
            box["channels"] = []
        result["boxes"].append(box)
    options = state.get("options") or {}
    result["options"].update(deepcopy(options))
    decks = _deck_preferences(options)
    result["options"].update(deck=decks["1"], decks=decks)
    if "user_plan" not in options and result["training_die"] != [0, 0]:
        result["options"]["user_plan"] = True
    if "training_inputs" in state:
        result["training_inputs"] = deepcopy(state["training_inputs"])
    result["enforce_specular_block"] = bool(state.get("enforce_specular_block", False))
    result["analysis_valid"] = bool(state.get("analysis_valid", False))
    result["rod_na"] = state.get("rod_na", 0.90)
    if "rod_scores" in state:
        result["rod_scores"] = deepcopy(state["rod_scores"])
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
        record["deck"] = default["deck"]
        result["rods"].append(record)
    return result


def skip_fourier_training(state):
    options = (state or {}).get("options") or {}
    return bool(options.get("naturally_filtered") and not options.get("force_training"))


def effective_training_die(state, grid=None):
    if state["options"]["user_plan"]:
        return list(state["training_die"])
    if grid is None or grid.eligible(*grid.origin):
        return [0, 0]
    ox, oy = grid.origin
    candidates = ((x - ox, y - oy) for x, y in grid.cells())
    return list(min(candidates, key=lambda p: p[0]**2 + p[1]**2, default=(0, 0)))


def fourier_test_optics(test):
    """Capture test inputs only. Light training outputs and FF switches are downstream."""
    optics = deepcopy(test.get("inspection_optics") or {})
    optics["focus_offset"] = test.get("focus_offset", optics.get("focus_offset", 0.0))
    optics["channels"] = [
        {k: channel[k] for k in ("enabled", "iris", "imaging_mode", "polarization", "aperture", "numerical_aperture")
         if k in channel}
        for channel in test.get("channels", [])
    ]
    return optics


def train_fourier_state(state, *, test_optics=None, grid=None):
    """Calculate a fresh filter for a validated setup, without changing the input."""
    result = normalize_fourier_state(state)
    result["trained"] = not skip_fourier_training(result)
    result["analysis_valid"] = False
    result["rod_scores"] = []
    result.pop("training_inputs", None)
    if result["trained"]:
        options = result["options"]
        optics = deepcopy(test_optics or {}) if options["use_test_optics"] else {}
        if result.get("photo_rect"):
            result["photo_rect"] = die_rect(*effective_training_die(result, grid))
            for box in result["boxes"]:
                box["photo_rect"] = result["photo_rect"]
        result["training_inputs"] = {
            "die": effective_training_die(result, grid),
            "optics": optics,
        }
        result["rod_na"] = optics.get("numerical_aperture", 0.90)
        normal = (test_optics or {}).get("incidence_angle") == "Normal"
        result["enforce_specular_block"] &= normal
        result["rods"] = recalculate_rod_records(
            result["rods"], result["boxes"], result["rod_na"],
            decks=options["decks"],
        )
        result["rod_scores"] = analyze_rod_scores(
            result["rods"], result["boxes"], result["rod_na"], normal, result["enforce_specular_block"]
        )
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
        test_optics=None,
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
        self.rod_page = None
        self.state = normalize_fourier_state(state)
        self.original_options = deepcopy(self.state["options"])
        if skip_fourier_training(self.state) or validate_fourier_state(self.state):
            self.state["trained"] = False
            self.state["analysis_valid"] = False
        self.incidence_angle = incidence_angle
        self.test_optics = deepcopy(test_optics or {})
        self.test_optics.setdefault("incidence_angle", incidence_angle)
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
            "QFrame#commands { background: #e7e4dc; border: 1px solid #a8a49a; }"
            "QFrame#commands QPushButton { font-weight: bold; min-height: 36px; }"
            "QPushButton { padding: 1px 5px; min-height: 20px; }"
            "QLabel#summary, QFrame#log { background: white; border: 1px solid #a8a49a; }"
            "QHeaderView::section { padding: 1px; }"
            "QTableWidget::item { padding: 0px 2px; }"
            "QTableWidget { gridline-color: #dedbce; }"
            "QTableWidget#boxes { background: #f2f0ea; }"
        )
        layout = QVBoxLayout(self)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self.training_page = QWidget()
        self.pages.addWidget(self.training_page)
        root = QHBoxLayout(self.training_page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(theme.PANE_GAP)
        commands_frame = QFrame()
        commands_frame.setObjectName("commands")
        commands_frame.setFixedWidth(126)
        commands = QVBoxLayout(commands_frame)
        theme.apply_layout(commands, 8, 8, 8)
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
        details.setSpacing(theme.PANE_GAP)
        current_test = QLabel(f"Current Test : {self.test_name}")
        current_test.setWordWrap(True)
        theme.role_label(current_test, "title")
        details.addWidget(current_test)
        self.training_required = QLabel("Fourier Filter Training Is Required!")
        self.training_required.setAlignment(Qt.AlignRight)
        self.training_required.setStyleSheet(f"color: {theme.PALETTE['danger']}; font-weight: bold;")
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
        self.advanced_button = QPushButton("Advanced...")
        self.advanced_button.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.advanced_button.setToolTip("Advanced Fourier Filter Options. Right-click to simulate a naturally filtered layer.")
        self.natural_layer = QAction("Naturally Fourier filtered array (simulation)", self)
        self.natural_layer.setCheckable(True)
        self.natural_layer.setChecked(bool(self.state["options"]["naturally_filtered"]))
        self.natural_layer.toggled.connect(self._set_natural_layer)
        self.advanced_button.addAction(self.natural_layer)
        for button, handler in ((self.advanced_button, self._advanced), (QPushButton("Legend"), self._legend)):
            button.setMinimumWidth(72)
            button.clicked.connect(handler)
            tools.addWidget(button)
        details.addLayout(tools)
        root.addWidget(details_frame)
        self._refresh()

    def _invalidate_training(self):
        self.state["trained"] = False
        self.state["analysis_valid"] = False
        self.state.pop("training_inputs", None)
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
            self.state["options"]["user_plan"] = True
            self._invalidate_training()
            self._refresh()

    def reject(self):
        if self.training_progress is not None:
            self.training_progress.reject()
        elif self.sample_plan_page is not None:
            self.sample_plan_page.reject()
        elif self.rod_page is not None:
            self.rod_page.reject()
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
        dx, dy = effective_training_die(self.state, self.grid)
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

    def _set_natural_layer(self, checked):
        self._apply_options(dict(self.state["options"], naturally_filtered=checked))

    def _advanced(self):
        dialog = AdvancedFourierOptionsDialog(self.state["options"], self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            self._apply_options(dialog.result_options)

    def _apply_options(self, options):
        if options == self.state["options"]:
            return
        previous_die = effective_training_die(self.state, self.grid)
        self.state["options"] = options
        self._invalidate_training()
        if self.workflow_active and previous_die != effective_training_die(self.state, self.grid):
            self.first_corner = self.preview.first_corner = None
            self._start_marking()
        self._refresh()
        if self.workflow_active:
            self._stage_moved(self.stage_position, publish=False)

    def _rod_positions(self):
        if self.rod_page is not None:
            return
        if not self.state["trained"]:
            QMessageBox.warning(
                self,
                "Rod Positions",
                "Train the Fourier Filter before adjusting Rod Positions.",
            )
            return
        use_optics = self.state["options"]["use_test_optics"]
        na = self.test_optics.get("numerical_aperture", 0.90) if use_optics else self.state["rod_na"]
        dialog = RodPositionsDialog(
            self.state["rods"],
            boxes=self.state["boxes"],
            incidence_angle=self.incidence_angle,
            enforce_specular_block=self.state["enforce_specular_block"],
            scores=self.state.get("rod_scores"),
            numerical_aperture=na,
            decks=self.state["options"]["decks"],
            parent=self.pages, embedded=True,
        )
        self.rod_page = dialog
        dialog.finished.connect(self._leave_rods)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        self.setWindowTitle(dialog.windowTitle())

    def _leave_rods(self, result):
        dialog = self.rod_page
        self.pages.setCurrentWidget(self.training_page)
        self.pages.removeWidget(dialog)
        self.rod_page = None
        dialog.deleteLater()
        self.setWindowTitle("Fourier Filter Training")
        self.rod_button.setFocus()
        if result == QDialog.Accepted and (dialog.modified or dialog.analysis_valid):
            self.state["rods"] = dialog.result_rods
            self.state["enforce_specular_block"] = dialog.result_enforce_specular
            self.state["rod_scores"] = dialog.scores
            self.state["rod_na"] = dialog.numerical_aperture.value()
            self.state["analysis_valid"] = dialog.analysis_valid
            if (self.state["options"]["use_test_optics"]
                    and self.state["rod_na"] != self.test_optics.get("numerical_aperture", 0.90)):
                self.test_optics["numerical_aperture"] = self.state["rod_na"]
                self._invalidate_training()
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
        self.state = train_fourier_state(self.state, test_optics=self.test_optics, grid=self.grid)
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

    def _can_end(self):
        if self.workflow_active:
            return False
        if self.state["trained"]:
            return not self.embedded or self.training_step_finished
        # An operator may save the advanced settings before defining training boxes.
        return (not self.changed or skip_fourier_training(self.state)
                or self.state["options"] != self.original_options)

    def _end(self):
        if not self.changed:
            self.reject()
            return
        if not self._can_end():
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
        die = effective_training_die(self.state, self.grid)
        trained = self.state["trained"]
        skipped = skip_fourier_training(self.state)
        status = "Skipped" if skipped else "OK" if trained else "Untrained"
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
        self.summary.setToolTip(
            ("User defined sample plan" if self.state["options"]["user_plan"] else "Default sample plan")
            + (" | Test Optics" if self.state["options"]["use_test_optics"] else " | Default optics")
            + " | " + " / ".join(self.state["options"]["decks"].values())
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
        self.end_button.setEnabled(self._can_end())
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
            if self.state.get("photo_rect"):
                image = photo_die({"photo_rect": die_rect(*effective_training_die(self.state))})
                painter.drawImage(QRectF(0, 0, w, h), image)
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
        self.original = deepcopy(options)
        self.setMinimumSize(456, 260)
        layout = QVBoxLayout(self)
        theme.apply_layout(layout, 12, 12, 8)
        self.user_plan = QCheckBox("User defined Fourier Filter training sample plan")
        self.force_training = QCheckBox("Force Fourier Filter training even if the layer is naturally FF'ed")
        self.use_test_optics = QCheckBox("Use Test Optics for Fourier Filter Training")
        for key, check in (("user_plan", self.user_plan), ("force_training", self.force_training),
                           ("use_test_optics", self.use_test_optics)):
            check.setChecked(bool(options.get(key)))
            layout.addWidget(check)
        layout.addSpacing(12)
        note = QLabel("Note: If Test Optics is used for training, any aperture or NA\n"
                      "change will invalidate Fourier Filter results")
        layout.addWidget(theme.role_label(note, "muted"))
        layout.addSpacing(6)
        row = QHBoxLayout()
        label = QLabel("Preferred deck for all channels")
        row.addWidget(label)
        self.deck = QComboBox()
        label.setBuddy(self.deck)
        self.deck.setMinimumWidth(122)
        self.deck.addItems(DECK_OPTIONS)
        decks = _deck_preferences(options)
        self.deck.setPlaceholderText("Mixed")
        self.deck.setCurrentIndex(self.deck.findText(decks["1"]) if len(set(decks.values())) == 1 else -1)
        if self.deck.currentIndex() == -1:
            self.deck.setToolTip("Choose a deck to replace the existing channel preferences.")
        row.addWidget(self.deck)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        buttons = QHBoxLayout()
        buttons.addStretch()
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for button in (ok, cancel):
            button.setMinimumWidth(theme.BUTTON_MIN_WIDTH)
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def _accept(self):
        self.result_options = dict(
            self.original,
            user_plan=self.user_plan.isChecked(),
            force_training=self.force_training.isChecked(),
            use_test_optics=self.use_test_optics.isChecked(),
        )
        if self.deck.currentIndex() >= 0:
            common = self.deck.currentText()
            self.result_options.update(deck=common, decks=dict.fromkeys(("1", "2", "3"), common))
        self.accept()


class RodPositionsDialog(QDialog):
    CHANNELS = ("1 (Left)", "2 (Right)", "3 (Center)")

    def __init__(
        self, rods, boxes=None, incidence_angle="Oblique", enforce_specular_block=False,
        analysis_valid=False, parent=None, *, numerical_aperture=0.90, decks=None,
        scores=None, embedded=False,
    ):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.resize(1150, 850)
        self.setWindowTitle("Fourier Filter Rod Positions")
        self.setObjectName("rodPositions")
        self.setStyleSheet(
            "#rodPositions, #rodPositions QTabWidget::pane { background: #d3d0c8; }"
            "#rodPositions QTabBar::tab { min-width: 96px; font-weight: bold; }"
            "#rodPositions QHeaderView::section { background: #d3d0c8; font-weight: bold; }"
            "#rodPositions QTableWidget { background: white; gridline-color: #aaa79f; }"
            "#rodPositions QDoubleSpinBox { min-height: 16px; padding: 0px; }"
        )
        self.decks = decks
        self.boxes = deepcopy(boxes or [])
        self.result_rods = normalize_fourier_state({"rods": rods})["rods"]
        self.normal = incidence_angle == "Normal"
        self.result_enforce_specular = self.normal and bool(enforce_specular_block)
        # The image comparison requires a fresh analysis in this editing session.
        self.analysis_valid = False
        self.modified = False
        self.scores = deepcopy(scores) if scores is not None else analyze_rod_scores(
            self.result_rods, self.boxes, numerical_aperture, self.normal, self.result_enforce_specular
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 5, 6, 6)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.tabs = QTabWidget()
        body.addWidget(self.tabs, 1)
        side = QVBoxLayout()
        side.setSpacing(4)
        body.addLayout(side)
        side.addWidget(QLabel("Rod Positions"))
        self.channel_selector = QComboBox()
        self.channel_selector.addItems(self.CHANNELS)
        side.addWidget(self.channel_selector)
        panels = QStackedWidget()
        panels.setFixedWidth(304)
        side.addWidget(panels, 1)
        self.pages = []
        for channel, label in enumerate(self.CHANNELS, 1):
            records = [r for r in self.result_rods if r["channel"] == channel]
            page = RodChannelPage(channel, records, self.boxes, self.result_enforce_specular and channel < 3,
                                  self._rods_changed, numerical_aperture)
            self.pages.append(page)
            self.tabs.addTab(page.chart, label)
            panels.addWidget(page)
        self.channel_selector.currentIndexChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.channel_selector.setCurrentIndex)
        self.tabs.currentChanged.connect(panels.setCurrentIndex)
        self.score_table = QTableWidget(len(self.boxes), 4)
        self.score_table.setHorizontalHeaderLabels(["Box", "ch1", "ch2", "ch3"])
        self.score_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.score_table.verticalHeader().hide()
        self.score_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.score_table.setFixedHeight(110)
        side.addWidget(self.score_table)
        self._show_scores()

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Numerical Aperture"))
        self.numerical_aperture = QDoubleSpinBox()
        self.numerical_aperture.setRange(0.10, 1.40)
        self.numerical_aperture.setDecimals(3)
        self.numerical_aperture.setSingleStep(0.05)
        self.numerical_aperture.setValue(numerical_aperture)
        self.numerical_aperture.setKeyboardTracking(False)
        self.numerical_aperture.valueChanged.connect(self._recalc_rods)
        controls.addWidget(self.numerical_aperture)
        self.auto_summary = QLabel()
        controls.addWidget(self.auto_summary)
        controls.addStretch(1)
        self.enforce_specular = QCheckBox("Enforce Specular Block in Channel 1 && 2")
        self.enforce_specular.setChecked(self.result_enforce_specular)
        self.enforce_specular.setVisible(self.normal)
        self.enforce_specular.setEnabled(self.normal)
        self.enforce_specular.toggled.connect(self._specular_changed)
        controls.addWidget(self.enforce_specular)
        layout.addLayout(controls)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.box_selector = QComboBox()
        self.box_selector.addItems([f"Box {i + 1}" for i in range(len(self.boxes))])
        self.box_selector.currentIndexChanged.connect(self._box_changed)
        self.view_images = QPushButton("View Images")
        self.view_images.setEnabled(False)
        self.view_images.clicked.connect(self._view_images)
        self.recalc_button = QPushButton("Recalc Rods")
        self.recalc_button.clicked.connect(self._recalc_rods)
        for label, action in (("Finish", self._finish), ("Cancel", self.reject),
                              ("Analyze", self._analyze), ("Zoom", self._zoom), ("Legend", self._legend)):
            if label == "Zoom":
                buttons.addWidget(self.recalc_button)
                buttons.addWidget(self.box_selector)
                buttons.addWidget(self.view_images)
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            buttons.addWidget(button)
        for button in (self.view_images, self.recalc_button):
            button.setAutoDefault(False)
        layout.addLayout(buttons)
        self._update_auto_summary()

    def _show_scores(self):
        self.score_table.clearContents()
        for row in range(len(self.boxes)):
            self.score_table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            if row < len(self.scores):
                for column, score in enumerate(self.scores[row], 1):
                    text = "—" if score is None else f"{score:.2f}"
                    self.score_table.setItem(row, column, QTableWidgetItem(text))

    def _rods_changed(self):
        self.modified = True
        self.analysis_valid = False
        self.view_images.setEnabled(False)
        if self.scores:
            self.scores = []
            self._show_scores()
        self._update_auto_summary()

    def _update_auto_summary(self):
        self.auto_summary.setText("   |   ".join(
            f"CH{page.channel}: {sum(bool(r['enabled']) for r in page.records)} rods"
            for page in self.pages
        ))

    def _specular_changed(self, checked):
        for page in self.pages[:2]:
            page.chart.specular = checked
            page.chart.update()
        self._rods_changed()

    def _box_changed(self, index):
        for page in self.pages:
            page.chart.box_index = index
            page.chart.update()

    def _records(self):
        return [dict(record) for page in self.pages for record in page.records]

    def _compute_scores(self):
        return analyze_rod_scores(
            self._records(), self.boxes, self.numerical_aperture.value(), self.normal,
            self.normal and self.enforce_specular.isChecked(),
        )

    def _analyze(self):
        self.scores = self._compute_scores()
        self._show_scores()
        self.analysis_valid = True
        self.view_images.setEnabled(bool(self.boxes))

    def _recalc_rods(self):
        na = self.numerical_aperture.value()
        rods = recalculate_rod_records(self._records(), self.boxes, na, decks=self.decks)
        for page in self.pages:
            page.refresh([r for r in rods if r["channel"] == page.channel], na)
        self._rods_changed()

    def _view_images(self):
        index = self.box_selector.currentIndex()
        if self.analysis_valid and 0 <= index < len(self.scores):
            dialog = FourierImagesDialog(index, self, scores=self.scores[index], box=self.boxes[index])
            dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _zoom(self):
        for page in self.pages:
            page.chart.toggle_zoom()

    def _legend(self):
        colors = FourierFilterTrainingDialog.BOX_COLORS
        rows = [f'<span style="color:{colors[i % len(colors)]}">■</span> FF BOX {i + 1}'
                for i in range(len(self.boxes))]
        rows += [f'<span style="color:{color}">┆</span> DECK {i}' for i, color in enumerate(DECK_COLORS, 1)]
        if self.normal:
            rows.append("Solid blue line — fixed specular block on channels 1 and 2")
        QMessageBox.information(self, "Spectral Energy Chart Legend", "<br>".join(rows))

    def _finish(self):
        if self.modified and not self.analysis_valid:
            self.scores = self._compute_scores()
        self.result_rods = self._records()
        self.result_enforce_specular = self.normal and self.enforce_specular.isChecked()
        self.accept()


class RodChannelPage(QScrollArea):
    def __init__(self, channel, records, boxes, specular, on_changed, na):
        super().__init__()
        self.channel = channel
        self.on_changed = on_changed
        self.chart = SpectralEnergyChart(channel, boxes, specular, self._move_rod)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setStyleSheet("background-color: #d3d0c8;")
        self.setWidget(content)
        side = QVBoxLayout(content)
        side.setContentsMargins(4, 0, 5, 0)
        side.setSpacing(3)
        self.tables = []
        self.enables = {}
        self.positions = {}
        for deck, color in enumerate(DECK_COLORS, 1):
            low, high = rod_limits(channel, deck)
            title = QLabel(f"DECK {deck} [{low:.3f}, {high:.3f}]")
            title.setStyleSheet(f"color: {color}; font-weight: bold;")
            side.addWidget(title)
            indexes = [i for i, record in enumerate(records) if record["deck"] == deck]
            table = QTableWidget(len(indexes), 3)
            table.setHorizontalHeaderLabels(["Rod #", "Enable", "Position"])
            table.verticalHeader().hide()
            table.verticalHeader().setMinimumSectionSize(20)
            table.verticalHeader().setDefaultSectionSize(22)
            table.horizontalHeader().setFixedHeight(23)
            table.horizontalHeader().setStretchLastSection(True)
            table.setColumnWidth(0, 62)
            table.setColumnWidth(1, 68)
            table.setFixedHeight(27 + 22 * len(indexes))
            table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            table.setSelectionMode(QAbstractItemView.NoSelection)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.tables.append(table)
            side.addWidget(table)
            for row, i in enumerate(indexes):
                number = QTableWidgetItem(str(row + 1))
                number.setBackground(QColor("#d3d0c8"))
                table.setItem(row, 0, number)
                holder = QWidget()
                holder.setStyleSheet("background: white;")
                cell = QHBoxLayout(holder)
                cell.setContentsMargins(0, 0, 0, 0)
                enable = QCheckBox()
                enable.setAccessibleName(f"Deck {deck} Rod {row + 1} Enable")
                enable.toggled.connect(lambda checked, idx=i: self._toggle(idx, checked))
                cell.addWidget(enable, 0, Qt.AlignCenter)
                table.setCellWidget(row, 1, holder)
                self.enables[i] = enable
                position = QDoubleSpinBox()
                position.setAccessibleName(f"Deck {deck} Rod {row + 1} Position")
                position.setDecimals(3)
                position.setRange(low, high)
                position.setSingleStep(0.01)
                position.setAlignment(Qt.AlignRight)
                position.setKeyboardTracking(False)
                position.setToolTip(f"Home {rod_home(channel, deck):.3f}")
                position.setStyleSheet("QDoubleSpinBox {background: white;} "
                                       "QDoubleSpinBox::up-button:!focus, QDoubleSpinBox::down-button:!focus { width: 0px; }"
                                       "QDoubleSpinBox:disabled {background: #838383; color: #838383;}")
                position.valueChanged.connect(lambda value, idx=i: self._move_rod(idx, value))
                table.setCellWidget(row, 2, position)
                self.positions[i] = position
        side.addStretch(1)
        self.refresh(deepcopy(records), na)

    def refresh(self, records, na):
        self.records = records
        self.chart.rods = records
        self.chart.na = na
        for i, record in enumerate(records):
            enabled = bool(record["enabled"])
            self.enables[i].blockSignals(True)
            self.enables[i].setChecked(enabled)
            self.enables[i].blockSignals(False)
            self.positions[i].setEnabled(enabled)
            self._display(i, rod_value(self.channel, record["position"]))
        self.chart.update()

    def _display(self, index, value):
        spin = self.positions[index]
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def _toggle(self, index, checked):
        record = self.records[index]
        record["enabled"] = checked
        self.positions[index].setEnabled(checked)
        self._move_rod(index, rod_home(self.channel, record["deck"]))

    def _move_rod(self, index, value):
        self._display(index, value)
        self.records[index]["position"] = rod_fraction(self.channel, self.positions[index].value())
        self.records[index]["score"] = "-"
        self.chart.update()
        self.on_changed()


class SpectralEnergyChart(QWidget):
    def __init__(self, channel, boxes, specular, on_dragged):
        super().__init__()
        self.channel = channel
        self.rods = []
        self.na = 0.90
        self.boxes = boxes
        self.box_index = 0
        self.specular = specular
        self.on_dragged = on_dragged
        self.drag_row = None
        self.view_start, self.view_width = 0.0, 1.0
        self.setMinimumSize(420, 310)

    def toggle_zoom(self):
        if self.view_width < 1.0:
            self.view_start, self.view_width = 0.0, 1.0
        else:
            focus = next((r["position"] for r in self.rods if r["enabled"]), 0.5)
            self.view_start, self.view_width = max(0.0, min(0.5, focus - 0.25)), 0.5
        self.update()

    def _plot_rect(self):
        return (64, 34, self.width() - 88, self.height() - 92)

    def _x(self, position):
        left, _, width, _ = self._plot_rect()
        return left + round((position - self.view_start) / self.view_width * width)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        self.drag_row = None
        _, top, _, height = self._plot_rect()
        if self.specular and abs(pos.x() - self._x(0.5)) <= 3 and pos.y() < top + height - 5:
            return
        # Several rods can share a Home position. Each still has its own spin control.
        distance = 10
        for i, record in enumerate(self.rods):
            delta = abs(pos.x() - self._x(record["position"]))
            if record["enabled"] and delta <= distance:
                distance = delta
                self.drag_row = i

    def mouseMoveEvent(self, event):
        if self.drag_row is None:
            return
        pos = event.position() if hasattr(event, "position") else event.pos()
        left, _, width, _ = self._plot_rect()
        p = self.view_start + max(0, min(1, (pos.x() - left) / width)) * self.view_width
        self.on_dragged(self.drag_row, rod_value(self.channel, p))

    def mouseReleaseEvent(self, event):
        self.drag_row = None

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#d3d0c8"))
            left, top, width, height = self._plot_rect()
            bottom = top + height
            painter.setPen(QColor("#151515"))
            painter.drawLine(left, bottom, left + width, bottom)
            painter.drawLine(left, top, left, bottom)
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QRectF(left, 2, width, 24), Qt.AlignCenter, "Spectral Energy Chart")
            painter.drawText(QRectF(left, bottom + 30, width, 24), Qt.AlignCenter, "Position")
            painter.save()
            painter.translate(15, top + height / 2)
            painter.rotate(-90)
            painter.drawText(QRectF(-50, -12, 100, 24), Qt.AlignCenter, "Energy")
            painter.restore()
            font.setBold(False)
            font.setPixelSize(11)
            painter.setFont(font)
            limit = int(rod_span(self.channel) / 2)
            step = 3 if width >= 600 else 6
            for value in range(-limit, limit + 1, step):
                x = self._x(rod_fraction(self.channel, value))
                if not left <= x <= left + width:
                    continue
                painter.drawLine(x, bottom, x, bottom + 4)
                painter.drawText(QRectF(x - 15, bottom + 5, 30, 15), Qt.AlignCenter, str(value))
            painter.drawText(left + width - 24, bottom + 32, "Home")
            ceiling = 2400
            for value in range(0, ceiling + 1, 100 if height > 540 else 200):
                y = bottom - round(value * height / ceiling)
                painter.drawLine(left - 4, y, left, y)
                painter.drawText(QRectF(21, y - 9, 36, 18), Qt.AlignCenter, str(value))
            painter.save()
            painter.setClipRect(left, top, width + 1, height + 1)
            colors = FourierFilterTrainingDialog.BOX_COLORS
            indexes = [i for i, box in enumerate(self.boxes)
                       if str(self.channel) in {str(c) for c in box.get("channels", [])}]
            if not indexes:
                painter.drawText(QRectF(left, top, width, height), Qt.AlignCenter,
                                 "No training boxes assigned to this channel")
            for n, index in enumerate(indexes):
                path = QPainterPath()
                low, high = rod_limits(self.channel, 5)
                for pixel in range(width + 1):
                    p = self.view_start + pixel / width * self.view_width
                    value = rod_value(self.channel, p)
                    if not low <= value <= high:
                        continue
                    energy, _ = spectral_energy_at(self.channel, 0.5 + (p - 0.5) * self.na / 0.90, index)
                    # Separate the simulated box traces, retaining the troughs of each spectrum.
                    baseline = 2050 if len(indexes) == 1 else 350 + 1800 * n / (len(indexes) - 1)
                    y = bottom - max(0, baseline * energy / 0.86) * height / ceiling
                    if path.elementCount():
                        path.lineTo(left + pixel, y)
                    else:
                        path.moveTo(left + pixel, y)
                painter.setPen(QPen(QColor(colors[index % len(colors)]), 2 if index == self.box_index else 1))
                painter.drawPath(path)
            painter.restore()
            painter.setClipRect(left - 5, top, width + 11, height + 6)
            for record in self.rods:
                if record["enabled"]:
                    color = QColor(DECK_COLORS[record["deck"] - 1])
                    x = self._x(record["position"])
                    painter.setPen(QPen(color, 1, Qt.DashLine))
                    painter.drawLine(x, top, x, bottom)
                    painter.fillRect(x - 5, bottom - 5, 10, 10, color)
            if self.specular and self.channel < 3:
                painter.setPen(QPen(QColor("#153fbc"), 3))
                painter.drawLine(self._x(0.5), top, self._x(0.5), bottom)
        finally:
            painter.end()


class FourierImagesDialog(QDialog):
    def __init__(self, box_index, parent=None, *, scores=None, box=None):
        super().__init__(parent)
        self.box_index = max(0, int(box_index))
        self.scores = list(scores) if scores is not None else [100.0] * 3
        box = box or {}
        phase = self.box_index + sum((i + 1) * float(box.get(key, 0))
                                     for i, key in enumerate(("x", "y", "width", "height")))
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
            images.setColumnStretch(channel, 1)
            channel_label = QLabel(f"Channel {channel}")
            channel_label.setAlignment(Qt.AlignCenter)
            images.addWidget(channel_label, 0, channel)
        images.addWidget(QLabel("Without FF"), 1, 0)
        images.addWidget(QLabel("With FF"), 2, 0)
        for row, filtered in enumerate((False, True), start=1):
            images.setRowStretch(row, 1)
            for channel in range(1, 4):
                preview = FourierPatternPreview(filtered, channel)
                die = photo_die(box, channel)
                if die is not None:
                    preview.crop = die.copy(*(round(512 * box[k]) for k in ("x", "y", "width", "height")))
                preview.phase = phase
                preview.suppression = self.scores[channel - 1]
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
        self.analysis_result.setText(
            "FF suppression: "
            + " | ".join(
                f"CH{channel} {score:.2f}%" if score is not None else f"CH{channel} —"
                for channel, score in enumerate(self.scores, start=1)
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
        self.phase = 0
        self.suppression = 100.0
        self.crop = None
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
            # AIT Char uses a 12-bit pseudo-color ramp. Keep the pattern identical
            # across both rows and attenuate only the repeated signal after FF.
            if self.suppression is not None:
                gain = 1 - self.suppression / 100 if self.filtered else 1.0
                if self.crop is not None:
                    mapped = self.crop.copy()
                    for y in range(mapped.height()):
                        for x in range(mapped.width()):
                            value = (mapped.pixel(x, y) & 255) * 16 * gain
                            level = max(0., min(1., (value-self.lut_low) / max(1, self.lut_high-self.lut_low)))
                            mapped.setPixelColor(x, y, QColor.fromRgbF(level, level, level) if grayscale
                                                 else QColor.fromHsvF((1-level)*5/6, 1., 1.))
                    painter.drawImage(self.rect(), mapped)
                else:
                    self._draw_pattern(painter, gain, grayscale)
            else:
                painter.setPen(QColor("white"))
                painter.drawText(self.rect(), Qt.AlignCenter, "Channel not assigned to this box")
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

    def _draw_pattern(self, painter, gain, grayscale):
        for y in range(self.height()):
            phase = y * (1.2 + self.channel * 0.14) + self.phase * 3
            signal = (0.60 + 0.24 * sin(phase) + 0.13 * sin(phase * 2.2))
            value = signal * (2600, 1450, 1850)[self.channel - 1] * gain
            level = max(0.0, min(1.0, (value - self.lut_low) / max(1, self.lut_high - self.lut_low)))
            color = (QColor.fromRgbF(level, level, level) if grayscale else
                     QColor.fromHsvF((1 - level) * 5 / 6, 1.0, 1.0))
            painter.setPen(color)
            painter.drawLine(0, y, self.width(), y)

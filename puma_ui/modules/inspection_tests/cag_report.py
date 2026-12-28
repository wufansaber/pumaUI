"""Generate test-local inspection masks and report simulated coverage by CAG."""

from dataclasses import dataclass
import math

from ..die_grid import (
    care_rectangles, die_coverage, excluded_group, inspection_group_masks, region_type,
    threshold_expansion_order, wafer_coverage,
)
from ..nanopoint_design import NP_DESIGN
from ...qt_compat import (
    QAbstractItemView, QDialog, QHeaderView, QLabel, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QTimer, Qt, QVBoxLayout,
)


REPORT_ACTION = "Area Defined in Each CAG report"


def has_design(groups, rdf_file):
    return bool(rdf_file) or any(
        g.get("kind") == NP_DESIGN or g.get("npca_path") or g.get("rdf_file")
        or any(str(g.get(key, "")).lower().endswith(".rdf") for key in ("source", "registration_source"))
        for g in groups
    )


def mask_inputs(state):
    """Compare scan inputs only. Display preferences such as Show do not affect the mask."""
    fields = ("name", "kind", "enabled", "threshold", "care", "type", "areas", "requires_rescan",
              "npi_template", "npca_path", "rdf_file", "source", "inspection_step",
              "registration", "registration_source", "parent", "parents", "derived_operation")
    return {
        "groups": [{k: g[k] for k in fields if k in g} for g in state["groups"]],
        "thresholds": [dict(name=t["name"], region_type=region_type(t)) for t in state.get("thresholds", [])],
        "expansion_order": threshold_expansion_order(state),
        "always_use_default_expansion_order": state.get("always_use_default_expansion_order", True),
        **{k: state.get(k) for k in ("border", "die_size_um", "coordinate_space", "selected_die")},
    }


@dataclass
class InspectionMasks:
    groups: list
    exclusions: list
    area_um2: float
    wafer: bool


def generate_rtcm(state, diameter_um=None):
    """Use the same border and DCA rules as the simulator's inspection pass."""
    wafer = state.get("coordinate_space") == "wafer"
    width, height = state["die_size_um"]
    if wafer and diameter_um:
        width = height = diameter_um
        state = dict(state, die_size_um=[width, height])
    if not all(math.isfinite(v) and v > 0 for v in (width, height)):
        raise ValueError("Check the inspection dimensions before generating RTCM data.")
    masks = []
    _, exclusions = care_rectangles({"care_areas": state}, apply_border=True)
    for group, care in inspection_group_masks(state):
        if "Page Break" in group.get("kind", ""):
            continue
        defined = [rect[:4] for rect in group.get("areas") or []
                   if len(rect) >= 4 and "DCA" not in rect[4:] and rect[2] > 0 and rect[3] > 0]
        status = ""
        if not group.get("enabled", True):
            status = "Disabled"
        elif excluded_group(group):
            status = "Excluded"
        elif group.get("requires_rescan"):
            status = "Rescan required"
        image = bool(group.get("npi_template"))
        if image:
            # The NP image pass uses its own micro areas, independently of regular scan priority.
            care = defined if not status else []
        masks.append((group.get("name", "Care Area"), defined, care if not status else [], image, status))
    return InspectionMasks(masks, exclusions, width * height, wafer)


def coverage_rows(data):
    coverage = wafer_coverage if data.wafer else die_coverage
    fraction_to_percent = 400 / math.pi if data.wafer else 100
    blocked = list(data.exclusions)
    for name, rectangles, care, image, status in data.groups:
        defined = coverage(rectangles, [])
        # The image pass ignores regular CA priority but shares the test's DCA mask.
        inspected = min(defined, coverage(care, data.exclusions if image else blocked)) if care else 0.0
        if not status and defined and not inspected:
            if not any(w > 0 and h > 0 for _, _, w, h in care):
                status = "Border loss"
            elif data.exclusions and not coverage(care, data.exclusions):
                status = "Excluded"
            else:
                status = "Lower priority"
        if not image:
            blocked.extend(care)
        yield {
            "name": name, "status": status,
            "defined_um2": defined * data.area_um2,
            "inspected_um2": inspected * data.area_um2,
            "defined_percent": min(100.0, defined * fraction_to_percent),
            "inspected_percent": min(100.0, inspected * fraction_to_percent),
            "coverage_percent": 100 * inspected / defined if defined else None,
        }


class CareAreaCoverageDialog(QDialog):
    def __init__(self, report, parent=None, *, test_name=""):
        super().__init__(parent)
        self.setWindowTitle("Area Defined in Each CAG Report")
        self.resize(850, 430)
        layout = QVBoxLayout(self)
        heading = QLabel(f"{test_name}  ·  Split Care Area Group Wise Report" if test_name
                         else "Split Care Area Group Wise Report")
        heading.setTextFormat(Qt.PlainText)
        heading.setStyleSheet("font-weight: bold;")
        layout.addWidget(heading)
        self.status = QLabel("Running · Calculating inspection coverage…")
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        count = len(report.groups) if isinstance(report, InspectionMasks) else len(report)
        self.progress.setRange(0, max(1, count))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Care Area Group", "Defined (µm²)", "Inspected (µm²)", "Coverage (%)", "Status"]
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(3, 122)
        self.table.setColumnWidth(4, 132)
        layout.addWidget(self.table, 1)
        note = QLabel("Simulated coverage = inspected area / defined area. Borders and exclusions reduce "
                      "coverage. Higher-priority groups take overlapping regions first.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.accept)
        layout.addWidget(self.close_button, 0, Qt.AlignRight)
        if isinstance(report, InspectionMasks):
            self.rows = coverage_rows(report)
            self.timer = QTimer(self)
            self.timer.timeout.connect(self._advance)
            self.finished.connect(self.timer.stop)
            self.timer.start(16)
        else:
            for record in report:
                self._append(record)
            self._complete()

    def _advance(self):
        self.timer.setInterval(0)
        row = next(self.rows, None)
        if row is None:
            self.timer.stop()
            self._complete()
            return
        self._append(row)
        self.status.setText(f"Running · {self.table.rowCount()} of {self.progress.maximum()} groups")

    def _complete(self):
        count = self.table.rowCount()
        self.status.setText(f"Completed · {count} Care Area Group{'s' if count != 1 else ''}")
        self.progress.setValue(self.progress.maximum())

    def _append(self, record):
        row = self.table.rowCount()
        self.table.insertRow(row)
        if "defined_um2" in record:
            defined, inspected = record["defined_um2"], record["inspected_um2"]
        else:
            # Older report callers may supply only percentages of the die.
            self.table.horizontalHeaderItem(1).setText("Defined Area (%)")
            self.table.horizontalHeaderItem(2).setText("Inspected Area (%)")
            defined, inspected = record["defined_percent"], record["inspected_percent"]
        percent = record.get("coverage_percent") if "coverage_percent" in record else (
            100 * inspected / defined if defined else None
        )
        ratio = f"{percent:.3f}" if percent is not None else "—"
        values = (record["name"], f"{defined:,.3f}", f"{inspected:,.3f}", ratio,
                  record.get("status") or ("Calculated" if defined else "No area"))
        for column, text in enumerate(values):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if 1 <= column <= 3:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, column, item)
        self.progress.setValue(row + 1)

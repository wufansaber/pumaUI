"""Stage-based editing of SDI image boxes. Changes stay local until Done."""
from copy import deepcopy

from ...qt_compat import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout
from ..wafer_alignment.dialogs import alignment_stage_step, install_alignment_move_pad
from .care_areas import care_area_command_icon, care_area_hand_icon


class BoxEditor(QFrame):
    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.move_pad = QFrame()
        install_alignment_move_pad(self.move_pad, self._nudge)
        self.move_pad.step.insertItems(0, ["0.1 µm", "0.5 µm", "1 µm", "2 µm", "5 µm"])
        self.move_pad.step.setCurrentIndex(3)
        self.move_pad.hide()
        self.hide()
        self.setObjectName("sdiInstructions")
        self.setStyleSheet("""
            #sdiInstructions { background:#e7e4dc; border:1px solid #938f86; border-radius:8px; }
            #sdiInstructions QPushButton { min-width:0; padding:0 3px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.title = QLabel()
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.title)
        layout.addWidget(QLabel("Use Move Stage or Shift+click to center the box."))
        options = QHBoxLayout()
        self.location = QLabel()
        self.location.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        options.addWidget(self.location, 1)
        self.add_box = QPushButton("Add Box")
        self.add_box.clicked.connect(self._add_box)
        options.addWidget(self.add_box)
        resize = QPushButton("Coordinates…")
        resize.clicked.connect(workspace._coordinates)
        options.addWidget(resize)
        layout.addLayout(options)
        actions = QHBoxLayout()
        actions.setSpacing(3)
        self.cancel = QPushButton(care_area_command_icon("Cancel"), "Cancel")
        self.cancel.clicked.connect(lambda: workspace._end_edit(False))
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go(self.cursor-1))
        self.mark = QPushButton(care_area_hand_icon(), "Mark and Advance")
        self.mark.clicked.connect(self._mark)
        self.next = QPushButton("Next")
        self.next.clicked.connect(lambda: self.go(self.cursor+1))
        self.done = QPushButton(care_area_command_icon("Finish"), "Done")
        self.done.clicked.connect(lambda: workspace._end_edit(True))
        for button in (self.cancel, self.back, self.mark, self.next, self.done):
            actions.addWidget(button)
        layout.addLayout(actions)

    def begin(self, name, index):
        self.origin = (name, index)
        self.drafts = {n: deepcopy(boxes) for n, boxes in self.workspace.boxes.items()
                       if self.workspace.records[n].get("enabled")}
        self.keys = [(n, i) for n, boxes in self.drafts.items() for i in range(len(boxes))]
        self.pending = False
        self.marked = False
        self.move_pad.show()
        self.show()
        self.go(self.keys.index(self.origin))

    def go(self, cursor):
        self.cursor = cursor
        self.name, self.index = self.keys[cursor]
        w = self.workspace
        w.table.setCurrentCell(w.rows[self.name], 0)
        if self.index < w.box_choice.count():
            w.box_choice.setCurrentIndex(self.index)
        x, y, width, height = self.drafts[self.name][self.index]
        w.canvas.set_stage_position(x+width/2, y+height/2)
        self._sync()

    def _sync(self):
        self.title.setText(f"Instructions   •   Image box {self.cursor+1} of {len(self.keys)}   •   {self.name}")
        self.title.setToolTip(self.name)
        self.back.setEnabled(self.cursor > 0 and not self.pending)
        self.next.setEnabled(self.cursor+1 < len(self.keys) and not self.pending)
        self.add_box.setEnabled(not self.pending)
        self.done.setEnabled(self.marked and not self.pending)
        self.workspace._show_boxes()

    def _nudge(self, dx, dy):
        step = alignment_stage_step(self.move_pad.step.currentText())
        width, height = self.workspace.state["die_size_um"]
        canvas = self.workspace.canvas
        x, y = canvas.stage_position
        canvas.set_stage_position(x+dx*step/width, y+dy*step/height)

    def move_to(self, position):
        x, y = position
        width, height = self.workspace.state["die_size_um"]
        self.location.setText(f"X {x*width:.1f}   Y {y*height:.1f} µm")
        w, h = self.drafts[self.name][self.index][2:]
        self.workspace.canvas.proposal = [max(0., min(x-w/2, 1-w)), max(0., min(y-h/2, 1-h)), w, h]

    def _add_box(self):
        boxes = self.drafts[self.name]
        boxes.append(list(boxes[self.index]))
        self.index = len(boxes)-1
        self.cursor = self.keys.index((self.name, self.index-1))+1
        self.keys.insert(self.cursor, (self.name, self.index))
        self.pending = True
        self.move_to(self.workspace.canvas.stage_position)
        self._sync()

    def _mark(self):
        self.store(self.workspace.canvas.proposal)

    def store(self, box):
        self.drafts[self.name][self.index] = list(box)
        self.pending = False
        self.marked = True
        self.go(min(self.cursor+1, len(self.keys)-1))

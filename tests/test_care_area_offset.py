from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import (
    ApplyOffsetDialog, CareAreasDialog, apply_care_area_offset,
)
from puma_ui.qt_compat import QApplication, QMessageBox, QPointF, Qt


class ApplyOffsetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        stage_link.publish(83, -29)
        self.groups = [
            dict(name="Array", kind="CA", areas=[[.1, .2, .3, .3], [.15, .25, .1, .1, "DCA"]]),
            dict(name="Mask", kind="DCA", areas=[[.5, .6, .2, .1]], threshold="Do Not Inspect"),
            dict(name="Other", kind="CA", areas=[[.1, .8, .1, .1]]),
        ]
        self.page = CareAreasDialog(dict(groups=self.groups, die_size_um=[1000, 2000]),
                                    wafer_map=dict(die_corner_stage=[-500, -1000]))
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.show()
        process_events()

    def select(self, *rows):
        table = self.page.group_tabs.currentWidget()
        for index, row in enumerate(rows):
            QTest.mouseClick(table.viewport(), Qt.LeftButton,
                             Qt.ControlModifier if index else Qt.NoModifier,
                             table.visualItemRect(table.item(row, 0)).center())
        self.assertTrue(self.page.apply_offset_button.isEnabled())

    def run_editor(self, interact):
        def edit(dialog):
            dialog.show()
            process_events()
            interact(dialog)
            self.assertFalse(dialog.isVisible())
            return dialog.result()
        with patch.object(ApplyOffsetDialog, "exec", edit):
            self.page._apply_offset()

    def test_reverse_ctrl_selection_stage_and_microns_commit_one_undo(self):
        self.page.group_tabs.setCurrentIndex(1)
        self.select(1, 0)
        before = deepcopy(self.page.state["groups"])
        def edit(dialog):
            self.assertEqual(dialog.preview.anchor_point, (.5, .6))
            self.assertEqual(stage_link.current_stage(), (0., 200.))
            self.assertFalse(dialog.done_button.isEnabled())
            click(dialog.move_pad.arrow_buttons[(1, -1)])
            self.assertEqual(dialog.preview.offset_um, [2, -2])
            self.assertEqual(stage_link.current_stage(), (2., 198.))
            stage_link.publish(25, 150)
            self.assertEqual(dialog.preview.offset_um, [25, -50])
            dialog.offset_x.setValue(50)
            dialog.offset_y.setValue(-100)
            for value in dialog.preview.stage_position:
                self.assertAlmostEqual(value, .55)
            click(dialog.mark_button)
            self.assertTrue(dialog.done_button.isEnabled())
            self.assertEqual(dialog.preview.state["groups"], dialog.result_groups)
            self.assertEqual(self.page.state["groups"], before)
            click(dialog.done_button)
        self.run_editor(edit)
        current = self.page.state["groups"]
        self.assertEqual(current[2], before[2])
        for i in [0, 1]:
            for old, moved in zip(before[i]["areas"], current[i]["areas"]):
                self.assertAlmostEqual(moved[0] - old[0], .05)
                self.assertAlmostEqual(moved[1] - old[1], -.05)
                self.assertEqual(moved[2:], old[2:])
            self.assertEqual(current[i]["offset_um"], [50, -100])
        click(self.page.undo_button)
        self.assertEqual(self.page.state["groups"], before)
        click(self.page.redo_button)
        self.assertEqual(self.page.state["groups"], current)

    def test_die_click_corner_reselection_mark_invalidation_and_cancel(self):
        canvas = self.page.canvas
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.55, .65)).toPoint())
        self.assertEqual(self.page.active_group, 1)
        before = deepcopy(self.page.state)
        old_stage = stage_link.current_stage()
        def edit(dialog):
            click(dialog.undo_button)
            self.assertTrue(dialog.anchor.isEnabled())
            dialog.anchor.setCurrentText("Lower-right")
            self.assertEqual(dialog.preview.anchor_point, (.7, .7))
            dialog.offset_y.setValue(25.35)
            click(dialog.mark_button)
            self.assertTrue(dialog.done_button.isEnabled())
            dialog.offset_y.setValue(25.5)
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertIsNone(dialog.result_groups)
            click(dialog.mark_button)
            click(dialog.undo_button)
            self.assertEqual(dialog.preview.offset_um, [0., 0.])
            self.assertEqual(dialog.preview.state["groups"], before["groups"])
            dialog.preview.set_stage_position(.55, .65)
            click(dialog.mark_button)
            self.assertEqual(dialog.preview.anchor_point, (.55, .65))
            self.assertFalse(dialog.done_button.isEnabled())
            dialog.joystick_timer.nudge(-1, 1)
            self.assertEqual(dialog.preview.offset_um, [-2., 2.])
            click(dialog.mark_button)
            click(dialog.cancel_button)
        self.run_editor(edit)
        self.assertEqual(self.page.state, before)
        self.assertFalse(self.page.canvas.history)
        self.assertEqual(stage_link.current_stage(), old_stage)

    def test_invalid_move_cannot_partially_commit(self):
        self.select(0, 1)
        before = deepcopy(self.page.state)
        def edit(dialog):
            dialog.offset_x.setValue(350)
            with patch.object(QMessageBox, "warning") as warning:
                click(dialog.mark_button)
                warning.assert_called_once()
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertIsNone(dialog.result_groups)
            click(dialog.cancel_button)
        self.run_editor(edit)
        self.assertEqual(self.page.state, before)

    def test_offset_preserves_aca_children_and_derived_geometry(self):
        groups = [
            dict(name="A", kind="ACA", areas=[[.1, .1, .5, .5]],
                 aca=dict(search_area=[.1, .1, .5, .5], training_area=[.2, .2, .1, .1])),
            dict(name="V", kind="Vertical Page Break", parent="A", areas=[[.2, .1, .01, .5]]),
            dict(name="Frame", kind="Derived", derived_operation="grow_shrink",
                 parents=["A"], margins=[.01] * 4, areas=[[.09, .09, .52, .52]]),
        ]
        moved = apply_care_area_offset(groups, [0, 1, 2], 100, 0, [1000, 2000])
        self.assertAlmostEqual(moved[0]["aca"]["training_area"][0], .3)
        self.assertAlmostEqual(moved[1]["areas"][0][0], .3)
        self.assertAlmostEqual(moved[2]["areas"][0][0], .19)
        frame = apply_care_area_offset(groups, [2], 100, 0, [1000, 2000])
        self.assertAlmostEqual(frame[2]["areas"][0][0], .19)
        self.assertEqual(frame[0], groups[0])
        with self.assertRaisesRegex(ValueError, "search area"):
            apply_care_area_offset(groups, [1], 500, 0, [1000, 2000])

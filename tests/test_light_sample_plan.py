from copy import deepcopy
import unittest

from manual_ui_helpers import QTest, click, process_events, visible_button
from puma_ui.modules.inspection_tests.light_training import LightSamplePlanDialog, LightTrainingDialog
from puma_ui.qt_compat import QApplication, Qt


class LightSamplePlanTests(unittest.TestCase):
    layout = dict(diameter_um=200000, die_pitch_width=10000, die_pitch_height=10000,
                  origin_die=[10, 10], invalid_die=[[12, 8]], reference_die=[9, 11])

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def show_page(self, page):
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def plan(self):
        return self.show_page(LightSamplePlanDialog([], wafer_map=self.layout))

    def pick(self, canvas, die):
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, canvas.die_rect(die).center().toPoint())

    def drag(self, canvas, start, end, modifier=Qt.NoModifier):
        first = canvas.die_rect(start).center().toPoint()
        last = canvas.die_rect(end).center().toPoint()
        QTest.mousePress(canvas, Qt.LeftButton, modifier, first)
        QTest.mouseMove(canvas, last)
        QTest.mouseRelease(canvas, Qt.LeftButton, modifier, last)

    def test_origin_row_selection_zoom_and_independent_reference(self):
        plan = self.plan()
        canvas = plan.canvas
        self.assertEqual(canvas.selected, {(0, 0)})
        self.assertEqual(canvas.reference_die, (-1, -1))
        self.assertNotIn((2, 2), canvas.cells)
        self.pick(canvas, (0, 0))
        self.assertEqual(plan.count.text(), "0")
        click(visible_button(plan, "Finish"))
        self.assertIn("at least one", plan.instructions.text())
        click(plan.mode_buttons["Add"])
        self.drag(canvas, (3, 0), (-3, 0))
        row = {(x, 0) for x in range(-3, 4)}
        self.assertEqual(canvas.selected, row)
        self.assertEqual(plan.count.text(), "7")
        self.drag(canvas, (-4, 3), (4, -3), Qt.ShiftModifier)
        self.assertGreater(canvas.zoom, 1)
        self.assertEqual(canvas.selected, row)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, canvas.rect().center())
        self.assertEqual(canvas.zoom, 1)
        self.assertEqual(canvas.selected, row)
        click(plan.mode_buttons["Remove"])
        self.pick(canvas, (-2, 0))
        click(plan.mode_buttons["Set Reference Die"])
        self.assertFalse(plan.all_die.isEnabled())
        self.pick(canvas, (1, 2))
        self.assertEqual(canvas.selected, row - {(-2, 0)})
        self.assertEqual(canvas.reference_die, (1, 2))
        click(plan.undo_button)
        self.assertEqual(canvas.reference_die, (-1, -1))
        click(plan.redo_button)
        click(visible_button(plan, "Finish"))
        self.assertEqual(plan.result_settings["reference_die"], [1, 2])
        self.assertEqual(len(plan.result_dies), 6)

    def test_edge_distance_and_bulk_modes_use_current_radius(self):
        plan = self.plan()
        canvas = plan.canvas
        click(plan.mode_buttons["Add"])
        click(plan.all_die)
        all_dies = set(canvas.cells)
        self.assertEqual(canvas.selected, all_dies)
        click(plan.edge_enabled)
        plan.edge.setValue(20000)
        self.assertEqual(plan.edge_percent.value(), 20)
        self.assertFalse(plan.inside.isEnabled())
        click(plan.apply_edge_button)
        inside = canvas.selected.copy()
        self.assertIn((6, 0), inside)
        self.assertNotIn((7, 0), inside)  # The far corner crosses the boundary.
        click(plan.undo_button)
        self.assertFalse(plan.edge_enabled.isChecked())
        self.assertEqual(canvas.selected, all_dies)
        click(plan.redo_button)
        self.assertEqual(plan.edge.value(), 20000)
        click(plan.outside)
        self.assertEqual(canvas.selected, all_dies)
        click(plan.mode_buttons["Remove"])
        click(plan.inside)
        self.assertEqual(canvas.selected, all_dies - inside)
        click(plan.mode_buttons["Toggle"])
        click(plan.all_die)
        self.assertEqual(canvas.selected, inside)
        click(plan.percent)
        plan.edge_percent.setValue(30)
        self.assertEqual(plan.edge.value(), 30000)
        click(plan.microns)
        self.assertTrue(plan.edge.isEnabled())
        click(plan.percent)
        click(plan.mode_buttons["Set Reference Die"])
        self.pick(canvas, (0, 1))
        click(visible_button(plan, "Finish"))
        self.assertEqual(plan.result_settings, dict(reference_die=[0, 1], edge_percent=30, edge_unit="percent"))
        self.assertNotIn([6, 0], plan.result_dies)

    def test_old_plan_must_be_reviewed_when_die_are_no_longer_available(self):
        state = {"sample_dies": [[0, 0], [2, 2]]}
        page = self.show_page(LightTrainingDialog(state, wafer_map=self.layout))
        click(page.train_button)
        self.assertFalse(page.state["trained"])
        self.assertIn("Light Level Sample Plan", page.instructions.text())
        click(page.sample_plan_button)
        plan = page.child_page
        self.assertEqual(plan.canvas.selected, {(0, 0)})
        click(visible_button(plan, "Finish"))
        click(page.train_button)
        self.assertTrue(page.state["trained"])
        self.assertEqual(page.state["sample_dies"], [[0, 0]])

    def test_training_and_histogram_share_the_inline_plan_and_cancel_is_local(self):
        page = self.show_page(LightTrainingDialog(None, wafer_map=self.layout))
        click(page.train_button)
        original = deepcopy(page.state)
        self.assertTrue(original["trained"])
        click(page.sample_plan_button)
        plan = page.child_page
        self.assertIs(plan.window(), page)
        self.pick(plan.canvas, (5, 0))
        click(visible_button(plan, "Cancel"))
        self.assertEqual(page.state, original)
        click(page.sample_plan_button)
        plan = page.child_page
        click(plan.edge_enabled)
        plan.edge.setValue(10000)
        click(plan.apply_edge_button)
        self.pick(plan.canvas, (5, 0))
        click(visible_button(plan, "Finish"))
        self.assertFalse(page.state["trained"])
        self.assertFalse(page.histogram_button.isEnabled())
        click(page.train_button)
        self.assertTrue(page.state["trained"])
        self.assertNotEqual(original["channels"][0]["light_level"], page.state["channels"][0]["light_level"])
        saved = deepcopy(page.state)
        click(page.histogram_button)
        hist = page.child_page
        click(visible_button(hist, "Sample Plan"))
        nested = hist.child_page
        self.assertIs(nested.window(), page)
        self.assertEqual(nested.canvas.selected, {(0, 0), (5, 0)})
        self.assertEqual(nested.edge.value(), 10000)
        self.pick(nested.canvas, (-4, 1))
        click(visible_button(nested, "Finish"))
        click(visible_button(hist, "Cancel"))
        self.assertEqual(page.state, saved)
        click(page.finish_button)
        click(page.end_button)
        self.assertEqual(page.result_state["sample_dies"], [[0, 0], [5, 0]])
        self.assertEqual(page.result_state["sample_plan"]["edge_percent"], 10)

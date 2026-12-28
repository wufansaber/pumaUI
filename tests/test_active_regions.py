from copy import deepcopy
import unittest

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.light_training import ActiveRegionsDialog, LightTrainingDialog
from puma_ui.modules.inspection_tests.select_die import SelectDieDialog
from puma_ui.modules.run_control.models import default_run_setup, generate_inspection_result
from puma_ui.qt_compat import QApplication, Qt
from puma_ui.widgets import ClassicButton, NavigationPanel, SubmenuButtonRow


class ActiveRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())

    def show(self, dialog):
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        process_events()
        return dialog

    def test_focus_mode_in_tests_controls_light_training_for_current_test(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [dict(name="Die", kind="CA", areas=[[0, 0, 1, 1]])]
        setup = TestsSetupDialog([test, default_test(2)])
        self.addCleanup(setup.deleteLater)
        row = next(i for i, (_, field, _) in enumerate(setup.PARAMETER_ROWS) if field == "focus_mode")
        combo = setup.matrix.cellWidget(row, 1)
        combo.setCurrentText("Active Die")
        self.assertEqual(setup.tests[0]["focus_mode"], "Active Die")
        self.assertEqual(setup.tests[1]["focus_mode"], "Median Die")

        setup._light_training()
        dialog = setup.light_training_page
        self.assertFalse(dialog.isWindow())
        self.assertTrue(dialog.active_region_button.isEnabled())
        dialog.state.update(active_regions=[[.2, .1, .3, .2]], active_regions_enabled=True)
        dialog._auto_light()
        dialog._complete_training_step()
        dialog._end()
        self.assertTrue(setup.tests[0]["light_trained"])
        combo.setCurrentText("Center Die")
        light = setup.tests[0]["light_training"]
        self.assertFalse(light["active_regions_enabled"])
        self.assertEqual(light["active_regions"], [[.2, .1, .3, .2]])

    def test_training_navigation_and_move_stage_use_shared_controls(self):
        page = self.show(LightTrainingDialog(focus_mode="Active Die", die_size_um=(1000, 2000)))
        sidebar = page.main_page.findChild(NavigationPanel)
        self.assertIsNotNone(sidebar)
        for button in (page.active_region_button, page.focus_wizard_button, page.auto_light_button,
                       page.set_light_box_button, page.end_button):
            self.assertIsInstance(button, ClassicButton)
            self.assertIsInstance(button.parent(), SubmenuButtonRow)
            self.assertEqual(button.parent().arrow is not None, button is page.active_region_button)
            self.assertTrue(sidebar.isAncestorOf(button))

        pad = page.move_pad
        self.assertEqual(len(pad.arrow_buttons), 8)
        self.assertTrue(all(not button.icon().isNull() for button in pad.arrow_buttons.values()))
        click(page.set_light_box_button)
        x, y = page.stage_position
        pad.step.setCurrentText("50 μm")
        click(pad.arrow_buttons[(1, -1)])
        self.assertAlmostEqual(page.stage_position[0], x + .05)
        self.assertAlmostEqual(page.stage_position[1], y - .025)
        self.assertEqual(page.preview.stage_position, page.stage_position)
        click(page.mark_button)
        self.assertEqual(page.first_corner, page.stage_position)
        pad.step.setEditText("12.5")
        click(pad.go)
        self.assertAlmostEqual(page.stage_position[0], x + .0625)
        pad.step.setEditText("5000")
        click(pad.arrow_buttons[(-1, 1)])
        self.assertEqual(page.stage_position, (0, 1))

    def test_move_stage_joystick_suggestion_mark_and_cancel(self):
        stage_link.publish(123, 456)
        page = self.show(ActiveRegionsDialog([], False, die_size_um=(1000, 2000), test_name="Fine"))
        self.assertEqual(page.test_label.text(), "Fine")
        self.assertEqual(page.canvas.stage_position, (0, 0))
        self.assertEqual(stage_link.current_stage(), page.origin)
        click(page.new_button)
        self.assertFalse(page.end_button.isEnabled())
        click(page.move_pad.arrow_buttons[(1, 0)])
        page.joystick_timer.nudge(0, 1)
        self.assertEqual(page.canvas.suggestion, [.01, .005, .99, .995])
        self.assertIn("990.000 × 1990.000", page.suggestion_label.text())
        self.assertEqual(page.result_regions, [])
        page.coordinate_controls[2].setValue(20)
        page.coordinate_controls[3].setValue(10)
        click(page.mark_button)
        self.assertEqual(page.result_regions, [[.01, .005, .2, .1]])
        self.assertEqual(page.table.item(0, 2).text(), "X=210.000\nY=210.000")
        click(page.new_button)
        stage_link.publish(page.origin[0] + 1000, page.origin[1] + 1000)
        self.assertFalse(page.mark_button.isEnabled())
        click(page.cancel_button)
        self.assertTrue(page.isVisible())
        self.assertEqual(len(page.result_regions), 1)
        click(page.cancel_button)
        self.assertEqual(stage_link.current_stage(), (123, 456))
        self.assertFalse(page.joystick_timer.isActive())

    def test_reference_die_and_highlighted_row_deletion(self):
        original = [[.1, .2, .2, .3], [.5, .5, .2, .2], [0, 0, .1, .1]]
        page = self.show(ActiveRegionsDialog(original, True, die_size_um=(2000, 4000)))
        left, top = page.origin
        click(page.reference_button)
        dialog = page.child_page
        self.assertIsInstance(dialog, SelectDieDialog)
        self.assertFalse(dialog.isWindow())
        stage_link.publish(left + 2100, top + 100)
        self.assertTrue(dialog.ok.isEnabled())
        click(dialog.ok)
        self.assertEqual(page.reference_die, (1, 0))
        self.assertEqual(page.origin, (left + 2000, top))
        self.assertEqual(page.canvas.stage_position, (0, 0))
        table = page.table
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         table.visualItemRect(table.item(1, 2)).center())
        self.assertEqual(page.canvas.selected_index, 1)
        click(page.delete_button)
        self.assertEqual(page.result_regions, [original[0], original[2]])
        click(page.delete_all_button)
        self.assertFalse(page.enable.isChecked())
        self.assertFalse(page.delete_button.isEnabled())
        self.assertEqual(page.canvas.regions, [])
        self.assertEqual(len(original), 3)

    def test_disable_retains_definitions_through_training_and_reopen(self):
        original = [[.2, .2, .5, .45]]
        saved = dict(trained=True, active_regions=original, active_regions_enabled=True)
        training = self.show(LightTrainingDialog(saved, focus_mode="Active Die"))
        click(training.active_region_button)
        dialog = training.child_page
        self.assertFalse(dialog.isWindow())
        click(dialog.enable)
        click(dialog.end_button)
        self.assertFalse(training.state["trained"])
        click(training.auto_light_button)
        click(training.finish_button)
        click(training.end_button)
        reopened = LightTrainingDialog(training.result_state, focus_mode="Active Die")
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.state["active_regions"], original)
        self.assertFalse(reopened.state["active_regions_enabled"])
        self.assertTrue(saved["active_regions_enabled"])

    def test_run_uses_enabled_focus_regions_only_and_keeps_inspection_coverage(self):
        test = default_test(1)
        test["focus_mode"] = "Active Die"
        test["light_training"].update(active_regions=[[0, 0, 1, 1], [0, 0, .5, 1]],
                                      active_reference_die=[1, 2], active_regions_enabled=True)
        recipe = dict(id="active", tests=[test])
        setup = default_run_setup(recipe)
        original = deepcopy(recipe)
        result = generate_inspection_result(recipe, setup)
        self.assertEqual(recipe, original)
        self.assertEqual(result["scans"][0]["active_reference_die"], [1, 2])
        self.assertEqual({tuple(d["active_region_ids"]) for d in result["defects"]}, {(1,), (1, 2)})
        for mode, enabled in (("Active Die", False), ("Center Die", True)):
            test["focus_mode"] = mode
            test["light_training"]["active_regions_enabled"] = enabled
            inactive = generate_inspection_result(recipe, setup)
            self.assertNotIn("active_regions", inactive["scans"][0])
            self.assertFalse(any("active_region_ids" in d for d in inactive["defects"]))
            self.assertEqual(inactive["defect_count"], result["defect_count"])
            self.assertEqual(test["light_training"]["active_regions"], result["scans"][0]["active_regions"])

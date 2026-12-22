import unittest
from copy import deepcopy
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.select_die import SelectDieDialog
from puma_ui.qt_compat import QApplication, Qt


class SelectDieTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        self.layout = {
            "diameter_um": 100000, "die_pitch_width": 20000, "die_pitch_height": 20000,
            "origin_die": [2, 2], "invalid_die": [[1, 2]], "allow_partial_die": False,
        }
        self.state = {"die_size_um": [20000, 20000], "selected_die": [0, 0]}

    def show(self, dialog):
        self.addCleanup(process_events)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        process_events()
        return dialog

    def pick(self, dialog, cell, modifiers=Qt.NoModifier):
        target = dialog.canvas.cell_rect(cell).center().toPoint()
        QTest.mouseClick(dialog.canvas, Qt.LeftButton, modifiers, target)
        process_events()

    def test_origin_click_stage_keyboard_and_cancel(self):
        stage_link.publish(500, 750)
        dialog = self.show(SelectDieDialog(self.state, self.layout, 90))
        self.assertEqual(dialog.old_field.text(), "Col 0, Row 0")
        self.assertEqual(dialog.total_field.text(), "8")
        self.assertEqual(stage_link.current_stage(), (-10000, -10000))
        self.assertFalse(dialog.canvas.grab().isNull())
        self.pick(dialog, (1, 2))  # excluded in Edit Map
        self.assertEqual(dialog.selected_die, (0, 0))
        self.pick(dialog, (3, 1))
        self.assertEqual(dialog.new_field.text(), "Col 1, Row 1")
        self.assertEqual(stage_link.current_stage(), (10000, -30000))
        self.pick(dialog, (3, 1), Qt.ShiftModifier)
        x, y = stage_link.current_stage()
        self.assertAlmostEqual(x, 20000, delta=200)
        self.assertAlmostEqual(y, -20000, delta=200)
        QTest.keyClick(dialog.canvas, Qt.Key_Down)
        self.assertEqual(dialog.selected_die, (1, 0))
        click(dialog.move_pad.arrow_buttons[(-1, 0)])
        self.assertEqual(dialog.selected_die, (0, 0))
        stage_link.publish(-20000, 0)
        self.assertFalse(dialog.ok.isEnabled())
        stage_link.publish(1000, 23000)
        self.assertTrue(dialog.ok.isEnabled())
        self.assertEqual(dialog.selected_die, (0, -1))
        dialog.reject()
        self.assertEqual(stage_link.current_stage(), (500, 750))
        self.assertEqual(self.state["selected_die"], [0, 0])

    def test_joystick_requires_neutral_and_stops_on_disconnect(self):
        with patch("puma_ui.modules.inspection_tests.select_die._joystick_direction",
                   return_value=(1, 0)) as stick:
            dialog = self.show(SelectDieDialog(self.state, self.layout, 180))
            self.assertTrue(dialog.joystick_timer.isActive())
            with patch.object(dialog, "isActiveWindow", return_value=True):
                dialog.joystick_timer.poll()
                self.assertEqual(dialog.selected_die, (0, 0))
                stick.return_value = (0, 0)
                dialog.joystick_timer.poll()
                stick.return_value = (1, -1)
                dialog.joystick_timer.poll()
                self.assertEqual(dialog.selected_die, (1, 1))
                stick.return_value = None
                dialog.joystick_timer.poll()
                self.assertFalse(dialog.joystick_timer.isActive())

    def test_more_select_die_accept_cancel_and_reopen(self):
        page = self.show(TestsSetupDialog([default_test(1)], wafer_loaded=True, wafer_aligned=True))
        page.orientation_maps[page.tests[0]["orientation"]] = self.layout
        page._care_areas()
        care = page.care_area_page
        care._entire_die()
        care._acquire()
        before = deepcopy(care.state)

        care.more_actions["Select Die"].trigger()
        process_events()
        selector = care.select_die_page
        self.assertIs(care.pages.currentWidget(), selector)
        self.assertIs(selector.window(), page.window())
        self.assertFalse(selector.isWindow())
        self.assertTrue(selector.canvas.isVisible())
        self.assertFalse(care.panes.isVisible())
        self.assertFalse(care.finish_button.isVisible())
        self.assertFalse(care.acquire_macro_action.isEnabled())
        self.assertFalse(care.macro_view_action.isEnabled())
        self.pick(selector, (3, 1))
        click(selector.ok)
        self.assertIsNone(care.select_die_page)
        self.assertTrue(care.panes.isVisible())
        self.assertTrue(care.finish_button.isVisible())
        self.assertTrue(care.acquire_macro_action.isEnabled())
        self.assertEqual(care.state, dict(before, selected_die=[1, 1]))
        self.assertEqual(care.canvas.stage_position, (0, 0))
        self.assertEqual(stage_link.current_stage(), (10000, -30000))
        self.assertFalse(care.canvas.image_acquired)
        care._finish(False)
        page._care_areas()
        reopened = page.care_area_page
        reopened._acquire()

        reopened.more_actions["Select Die"].trigger()
        process_events()
        selector = reopened.select_die_page
        self.assertEqual(selector.old_die, (1, 1))
        self.assertEqual(selector.selected_die, (1, 1))
        self.pick(selector, (2, 3))
        click(selector.cancel_button)
        self.assertIsNone(reopened.select_die_page)
        self.assertTrue(reopened.macro_view_action.isEnabled())
        self.assertEqual(reopened.state["selected_die"], [1, 1])
        self.assertTrue(reopened.canvas.image_acquired)
        self.assertEqual(stage_link.current_stage(), (10000, -30000))

    def test_escape_and_back_return_to_unsaved_editor(self):
        page = self.show(TestsSetupDialog([default_test(1)], wafer_loaded=True, wafer_aligned=True))
        page.orientation_maps[page.tests[0]["orientation"]] = self.layout
        page._care_areas()
        care = page.care_area_page
        care._entire_die()
        before = deepcopy(care.state)
        for action in ("Escape", "Back"):
            care.more_actions["Select Die"].trigger()
            process_events()
            self.pick(care.select_die_page, (3, 1))
            if action == "Escape":
                QTest.keyClick(care.select_die_page.canvas, Qt.Key_Escape)
            else:
                care.reject()
            process_events()
            self.assertIs(page.care_area_page, care)
            self.assertIsNone(care.select_die_page)
            self.assertTrue(care.canvas.isVisible())
            self.assertEqual(care.state, before)

    def test_partial_die_and_empty_map(self):
        self.layout.update(allow_partial_die=True, origin_die=[1, 1], invalid_die=[])
        self.state["selected_die"] = [-1, 1]
        dialog = self.show(SelectDieDialog(self.state, self.layout, 0))
        self.assertEqual(dialog.selected_die, (-1, 1))
        self.assertEqual(dialog.total_field.text(), "25")
        dialog.reject()
        self.layout["invalid_die"] = list(dialog.canvas.cells)
        empty = self.show(SelectDieDialog(self.state, self.layout, 0))
        self.assertEqual(empty.total_field.text(), "0")
        self.assertFalse(empty.ok.isEnabled())

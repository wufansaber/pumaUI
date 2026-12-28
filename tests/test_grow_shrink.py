from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog
from puma_ui.qt_compat import QApplication, QDialog, QMessageBox, QPointF, Qt


class GrowShrinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        self.page = CareAreasDialog({
            "die_size_um": [1000, 2000],
            "groups": [dict(name="Parent", kind="CA", threshold="Default",
                            areas=[[.2, .2, .4, .4], [.7, .2, .2, .4]])],
        })
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.resize(1100, 720)
        self.page.show()
        self.page.groups.selectRow(0)
        process_events()

    def open_editor(self):
        self.page.grow_action.trigger()
        process_events()
        editor = self.page.grow_shrink_editor
        self.assertFalse(editor.isWindow())
        self.assertFalse(self.page.finish_button.isEnabled())
        return editor

    def test_signed_measurements_and_cancel(self):
        page = self.page
        before = deepcopy(page.state)
        editor = self.open_editor()
        size = page.canvas.size()
        for side, direction, expected in (("Left", "Right", -2), ("Top", "Up", 2),
                                          ("Right", "Right", 2), ("Bottom", "Up", -2)):
            click(editor.measure_buttons[side])
            self.assertEqual(page.canvas.size(), size)
            click(editor.mark_site_button)
            self.assertEqual(editor.measurement_anchor, page.canvas.stage_position)
            click(page.move_stage_buttons[direction])
            click(editor.mark_site_button)
            self.assertTrue(editor.parameter_widget.isVisible())
            self.assertEqual(editor.control_by_side[side].value(), expected)
        previous = editor.margins()
        click(editor.measure_buttons["Top"])
        click(editor.mark_site_button)
        click(editor.measure_undo_button)
        self.assertIsNone(editor.measurement_anchor)
        click(editor.mark_site_button)
        click(editor.cancel_measure_button)
        self.assertEqual(previous, editor.margins())
        click(editor.cancel_button)
        self.assertTrue(page.finish_button.isEnabled())
        self.assertEqual(page.state, before)
        self.assertEqual(page.canvas.derived_preview, [])
        self.assertIsNone(page.canvas.last_measurement)

    def test_shift_click_joystick_and_escape(self):
        page = self.page
        with patch("puma_ui.modules.inspection_tests.select_die._joystick_direction",
                   return_value=(0, 0)) as stick, patch.object(page, "isActiveWindow", return_value=True):
            editor = self.open_editor()
            click(editor.measure_buttons["Right"])
            canvas = page.canvas
            point = QPointF(*canvas._to_view(.55, .35)).toPoint()
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, point)
            self.assertAlmostEqual(canvas.stage_position[0], .55, delta=.002)
            click(editor.mark_site_button)
            page.joystick_timer.poll()
            stick.return_value = (1, 0)
            page.joystick_timer.poll()
            stick.return_value = (0, 0)
            click(editor.mark_site_button)
            self.assertEqual(editor.control_by_side["Right"].value(), 2)
            click(editor.measure_buttons["Bottom"])
            QTest.keyClick(canvas, Qt.Key_Escape)
            self.assertTrue(editor.parameter_widget.isVisible())
            QTest.keyClick(canvas, Qt.Key_Escape)
            self.assertIsNone(page.grow_shrink_editor)
            self.assertTrue(page.isVisible())
            self.assertFalse(page.joystick_timer.isActive())

    def test_frame_preview_commit_and_undo(self):
        page = self.page
        for value, inner in ((-35, 1), (35, 0)):
            editor = self.open_editor()
            for control in editor.controls:
                control.setValue(value)
            preview = deepcopy(page.canvas.derived_preview)
            self.assertEqual(len(preview), 2)
            click(editor.done_button)
            self.assertEqual(page.state["groups"][1]["areas"], preview)
            self.assertEqual(next(page.canvas._visible_groups())[0], inner)
            image = page.canvas.grab().toImage()

            def color(x):
                point = QPointF(*page.canvas._to_view(x, .3)) * image.devicePixelRatio()
                return image.pixelColor(point.toPoint())

            self.assertNotEqual(color(.18 if value > 0 else .22), color(.35))
            click(page.undo_button)
            self.assertEqual(len(page.state["groups"]), 1)

    def test_page_break_parent_and_finish(self):
        page = self.page
        page.state["groups"] = [
            dict(name="ACA", kind="ACA", areas=[[0, 0, 1, 1]]),
            dict(name="ACA_Hor_PageBrk1", kind="Horizontal Page Break", parent="ACA",
                 threshold="Do Not Inspect", areas=[[.1, .2, .8, .1]]),
        ]
        page.active_group = 1
        page._refresh()
        editor = self.open_editor()
        for control, value in zip(editor.controls, (-9.75, -6.64, -9.75, -6.64)):
            control.setValue(value)
        click(editor.done_button)
        self.assertEqual(next(page.canvas._visible_groups())[0], 2)
        click(page.finish_button)
        self.assertEqual(page.result(), QDialog.Accepted)
        parent, child = page.result_state["groups"][1:]
        self.assertEqual(child["parents"], [parent["name"]])
        self.assertEqual(parent["areas"], [[.1, .2, .8, .1]])
        self.assertAlmostEqual(child["areas"][0][2] * 1000, 780.5)
        self.assertAlmostEqual(child["areas"][0][3] * 2000, 186.72)

    def test_siblings_nested_updates_and_deletion(self):
        page = self.page
        for parent in (0, 0, 1):
            page.groups.selectRow(parent)
            editor = self.open_editor()
            click(editor.done_button)
        groups = page.state["groups"]
        self.assertEqual(len({g["name"] for g in groups}), 4)
        self.assertEqual(groups[3]["parents"], [groups[1]["name"]])
        page.groups.item(0, 0).setText("Renamed")
        page.groups.selectRow(0)
        click(page.group_buttons["Edit"])
        page._area_added([.25, .25, .25, .25], (.25, .25))
        click(page.finish_area_button)
        self.assertAlmostEqual(groups[1]["areas"][0][0], .24)
        self.assertAlmostEqual(groups[2]["areas"][0][0], .24)
        self.assertAlmostEqual(groups[3]["areas"][0][0], .23)
        page.groups.selectRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(page.group_buttons["Delete"])
        self.assertEqual(page.state["groups"], [])

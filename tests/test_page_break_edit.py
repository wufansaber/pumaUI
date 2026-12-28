from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.die_grid import care_rectangles
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreasDialog, generate_page_break_groups,
)
from puma_ui.modules.inspection_tests.light_training import LightPreview, default_light_training_state
from puma_ui.qt_compat import QApplication, QMessageBox, QPointF, Qt


class PageBreakEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        search = [.1, .1, .8, .8]
        training = [.1, .1, .2, .16]
        parent = dict(name="ACA", kind="ACA", areas=[search],
                      aca=dict(search_area=search, training_area=training, page_breaks_generated=True))
        groups = [parent, *generate_page_break_groups(search, training)]
        self.page = CareAreasDialog({"groups": groups})
        self.page.show()
        process_events()
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.hide)
        self.original = deepcopy(self.page.state["groups"])

    def edit(self, row):
        self.page.groups.selectRow(row)
        click(self.page.group_buttons["Edit"])
        editor = self.page.aca_editor
        self.assertFalse(editor.isWindow())
        self.assertFalse(self.page.finish_button.isEnabled())
        return editor

    def click_die(self, x, y):
        canvas = self.page.canvas
        point = QPointF(*canvas._to_view(x, y)).toPoint()
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
        process_events()

    def test_resume_last_training_mark_undo_one_or_both_and_regenerate(self):
        editor = self.edit(0)
        self.assertAlmostEqual(self.page.canvas.stage_position[0], .30)
        self.assertAlmostEqual(self.page.canvas.stage_position[1], .26)
        click(editor.undo_button)
        self.assertEqual(editor.pending_start, [.1, .1])
        self.assertTrue(editor.finish_training_button.isEnabled())
        self.assertFalse(editor.done_button.isEnabled())
        click(editor.undo_button)
        self.assertIsNone(editor.pending_start)
        self.assertTrue(editor.start_training_button.isVisible())
        click(editor.redo_button)
        self.page.canvas.set_stage_position(.5, .5)
        click(editor.finish_training_button)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as confirm:
            click(editor.generate_button)
            confirm.assert_called_once()
        self.assertEqual(self.page.state["groups"][1:], self.original[1:])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(editor.generate_button)
        self.assertIn("1 horizontal and 1 vertical", editor.status.text())
        click(editor.done_button)
        self.assertEqual(self.page.state["groups"][0]["aca"]["training_area"], [.1, .1, .4, .4])
        self.assertEqual([self.page.groups.item(i, 6).text() for i in range(3)], ["1", "1", "1"])

        editor = self.edit(0)
        click(editor.undo_button)
        click(editor.undo_button)
        self.page.canvas.set_stage_position(.25, .25)
        click(editor.start_training_button)
        self.page.canvas.set_stage_position(.35, .35)
        click(editor.finish_training_button)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(editor.generate_button)
        click(editor.cancel_button)
        self.assertEqual(self.page.state["groups"][0]["aca"]["training_area"], [.1, .1, .4, .4])

    def test_move_to_new_and_existing_groups_on_die(self):
        editor = self.edit(2)
        self.assertFalse(editor.move_button.isEnabled())
        self.assertFalse(editor.repeat_button.isEnabled())
        self.assertEqual(editor.target.currentText(), "Create PageBreak Group")
        self.click_die(.305, .45)
        self.assertTrue(editor.move_button.isEnabled())
        click(editor.move_button)
        self.assertEqual(self.page.active_group, 2)
        self.assertEqual(self.page.groups.rowCount(), 4)
        self.assertEqual(editor.groups[3]["areas"], self.original[2]["areas"][:1])
        self.assertEqual(editor.target.currentData(), 3)
        self.assertFalse(editor.move_button.isEnabled())
        self.click_die(.505, .45)
        click(editor.move_button)
        self.assertEqual([self.page.groups.item(i, 6).text() for i in (2, 3)], ["1", "2"])
        click(editor.done_button)
        self.assertTrue(self.page.finish_button.isEnabled())
        self.assertEqual(len(care_rectangles({"care_areas": self.page.state})[1]), 7)
        editor = self.edit(3)
        self.click_die(.305, .45)
        editor.target.setCurrentIndex(editor.target.findText("Create PageBreak Group"))
        click(editor.move_button)
        self.assertEqual(self.page.groups.rowCount(), 5)
        click(editor.cancel_button)
        self.assertEqual(self.page.groups.rowCount(), 4)
        self.assertEqual(self.page.state["groups"][3]["areas"], self.original[2]["areas"][:2])

    def test_undo_existing_last_first_and_cancel(self):
        editor = self.edit(1)
        for n in (3, 2, 1, 0):
            click(editor.undo_button)
            self.assertEqual(editor.groups[1]["areas"], self.original[1]["areas"][:n])
        self.assertFalse(editor.undo_button.isEnabled())
        click(editor.redo_button)
        self.assertEqual(editor.groups[1]["areas"], self.original[1]["areas"][:1])
        click(editor.cancel_button)
        self.assertEqual(self.original, self.page.state["groups"])

    def test_mark_both_directions_repeat_and_reject_overflow(self):
        for row, axis in ((1, 1), (2, 0)):
            with self.subTest(axis=axis):
                editor = self.edit(row)
                self.assertFalse(editor.orientation.isEnabled())
                self.assertFalse(editor.repeat_button.isEnabled())

                def mark(value):
                    position = [.47, .47]
                    position[axis] = value
                    self.page.canvas.set_stage_position(*position)
                    click(editor.mark_button)

                mark(.24)
                self.assertEqual(editor.pending_start[axis], .24)
                self.assertFalse(editor.done_button.isEnabled())
                click(editor.undo_button)
                self.assertIsNone(editor.pending_start)
                click(editor.redo_button)
                mark(.2)
                self.assertFalse(editor.repeat_button.isEnabled())
                mark(.5)
                mark(.54)
                self.assertTrue(editor.repeat_button.isEnabled())
                click(editor.repeat_button)
                band = editor.groups[row]["areas"][-1]
                self.assertAlmostEqual(band[axis], .8)
                self.assertAlmostEqual(band[axis + 2], .04)
                self.assertAlmostEqual(band[1 - axis], .1)
                self.assertAlmostEqual(band[3 - axis], .8)
                preview = LightPreview(default_light_training_state(), self.page.state)
                self.assertFalse(preview.grab().isNull())
                preview.deleteLater()
                count = len(editor.groups[row]["areas"])
                click(editor.repeat_button)
                self.assertIn("outside", self.page.warning_text.text())
                self.assertEqual(len(editor.groups[row]["areas"]), count)
                click(editor.done_button)
                editor = self.edit(row)
                self.assertTrue(editor.repeat_button.isEnabled())
                click(editor.undo_button)
                click(editor.undo_button)
                self.assertFalse(editor.repeat_button.isEnabled())
                click(editor.done_button)
                self.assertEqual(len(self.page.state["groups"][row]["areas"]), count - 2)

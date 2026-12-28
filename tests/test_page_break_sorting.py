from copy import deepcopy
import unittest

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules.die_grid import care_rectangles
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreasDialog, PageBreakSortingDialog, combine_page_break_groups, sort_page_break_groups,
)
from puma_ui.qt_compat import QApplication, QDialog, QLineEdit, QTimer, Qt

try:
    from PySide6.QtGui import QContextMenuEvent
except ImportError:
    from PyQt5.QtGui import QContextMenuEvent


def band(name, areas, orientation="Vertical", parent="ACA", **kwargs):
    return dict(name=name, areas=areas, kind=orientation + " Page Break", parent=parent,
                threshold="Do Not Inspect", do_not_inspect=True, **kwargs)


class PageBreakSortingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.groups = [
            dict(name="ACA", kind="ACA", areas=[[0, 0, 1, 1]]),
            band("V", [[.1, .1, .001, .7, "Manual"], [.2, .1, .0015, .6],
                       [.3, .1, .001, .4, "Repeat"], [.4, .1, .0016, .5]]),
            band("H", [[.1, .1, .7, .0005], [.1, .2, .5, .001]], "Horizontal"),
        ]

    def show(self, widget):
        widget.show()
        process_events()
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        return widget

    def test_width_height_separation_limit_and_distinct_orientations(self):
        original = deepcopy(self.groups)
        result = sort_page_break_groups(self.groups, [1, 2], .5, [1000, 2000])
        self.assertEqual(self.groups, original)
        self.assertEqual([len(g["areas"]) for g in result[1:]], [3, 1, 1, 1])
        self.assertEqual([g["kind"] for g in result[1:]], ["Vertical Page Break"] * 2 + ["Horizontal Page Break"] * 2)
        self.assertTrue(all(g["threshold"] == "Do Not Inspect" for g in result[1:]))
        self.assertCountEqual([a for g in result[1:] for a in g["areas"]],
                              [a for g in original[1:] for a in g["areas"]])
        result = sort_page_break_groups(self.groups, [1], 0, [1000, 2000])
        self.assertEqual([len(g["areas"]) for g in result[1:]], [2, 1, 1, 2])

    def test_preview_measures_sizes_and_recalculates_without_changing_source(self):
        original = deepcopy(self.groups)
        dialog = self.show(PageBreakSortingDialog(self.groups, [1], die_size_um=[1000, 2000]))
        table = dialog.assignment_table
        self.assertEqual(dialog.separation.decimals(), 3)
        self.assertEqual(dialog.separation.value(), .5)
        self.assertEqual([table.item(r, 2).text() for r in range(3)], ["2", "1", "1"])
        self.assertEqual([table.item(r, 3).text() for r in range(3)], ["1.0000", "1.5000", "1.6000"])
        click(dialog.update_button)
        self.assertEqual(list(dialog.group_numbers().values()), [1, 1, 3])
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.groups, original)
        dialog.separation.setValue(.6)
        self.assertFalse(dialog.ok_button.isEnabled())
        click(dialog.update_button)
        self.assertEqual(list(dialog.group_numbers().values()), [1, 1, 1])
        click(dialog.cancel_button)
        self.assertIsNone(dialog.result_groups)
        self.assertEqual(self.groups, original)

    def test_type_number_after_one_click_and_apply(self):
        dialog = self.show(PageBreakSortingDialog(self.groups, [2], die_size_um=[1000, 2000]))
        table = dialog.assignment_table
        point = table.visualItemRect(table.item(0, 4)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        editor = QApplication.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        QTest.keyClicks(editor, "2")
        click(dialog.update_button)
        self.assertEqual(list(dialog.group_numbers().values()), [2, 2])
        self.assertTrue(dialog.ok_button.isEnabled())
        self.assertEqual(dialog.result_groups[2]["name"], "ACA Horizontal Page Break 2")

    def test_manual_number_must_belong_to_the_merge(self):
        dialog = self.show(PageBreakSortingDialog(self.groups, [1], die_size_um=[1000, 2000]))
        table = dialog.assignment_table
        for invalid in ("0", "-1", "abc", "4", "1.5"):
            table.item(0, 4).setText(invalid)
            click(dialog.update_button)
            self.assertFalse(dialog.ok_button.isEnabled())
            self.assertIsNone(dialog.result_groups)
        for r, n in enumerate([3, 3, 1]):
            table.item(r, 4).setText(str(n))
        click(dialog.update_button)
        self.assertIn("must be one of", dialog.status.text())
        self.assertFalse(dialog.ok_button.isEnabled())
        for r, n in enumerate([2, 2, 3]):
            table.item(r, 4).setText(str(n))
        click(dialog.update_button)
        self.assertTrue(dialog.ok_button.isEnabled())
        self.assertEqual([len(g["areas"]) for g in dialog.result_groups], [1, 3, 1, 2])
        click(dialog.ok_button)
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_manual_grouping_preserves_target_and_does_not_cross_aca(self):
        groups = [band("A", [[.1, .1, .01, .8]], cag_code=7),
                  band("B", [[.2, .1, .02, .8]], cag_code=8),
                  band("C", [[.3, .1, .03, .8]], parent="Other")]
        result = combine_page_break_groups(groups, [0, 1], {0: 2, 1: 2})
        self.assertEqual(result[0]["cag_code"], 8)
        self.assertEqual(result[1], groups[2])
        with self.assertRaises(ValueError):
            combine_page_break_groups(groups, [0, 1], {0: 3, 1: 3})
        with self.assertRaises(ValueError):
            combine_page_break_groups(groups, [0, 2], {0: 1, 2: 1})

    def open_combine_menu(self, dialog, rows):
        table = dialog.assignment_table
        viewport = table.viewport()
        for i, row in enumerate(rows):
            point = table.visualItemRect(table.item(row, 4 if i else 1)).center()
            QTest.mouseClick(viewport, Qt.LeftButton, Qt.ControlModifier if i else Qt.NoModifier, point)
        point = table.visualItemRect(table.item(rows[0], 1)).center()
        QTest.mouseClick(viewport, Qt.RightButton, Qt.NoModifier, point)
        # The offscreen platform does not synthesize native context menu events.
        if not QApplication.activePopupWidget():
            QApplication.sendEvent(viewport, QContextMenuEvent(
                QContextMenuEvent.Mouse, point, viewport.mapToGlobal(point)))
        menu = QApplication.activePopupWidget()
        self.assertIsNotNone(menu)
        self.addCleanup(menu.close)
        self.assertEqual({index.row() for index in table.selectionModel().selectedRows()}, set(rows))
        for row in rows:
            self.assertIn("#ff00ff", table.cellWidget(row, 0).styleSheet())
        action, = menu.actions()
        self.assertEqual(action.text(), "Combine Groups")
        self.assertEqual(action.isEnabled(), len(rows) > 1)
        if action.isEnabled():
            QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())
        else:
            menu.close()

    def test_context_menu_combines_nonadjacent_rows_without_update(self):
        original = deepcopy(self.groups)
        for save in (False, True):
            dialog = self.show(PageBreakSortingDialog(self.groups, [1], die_size_um=[1000, 2000]))
            self.open_combine_menu(dialog, [0])
            self.assertFalse(dialog.ok_button.isEnabled())
            self.open_combine_menu(dialog, [0, 2])
            self.assertEqual(dialog.group_numbers(), {0: 3, 1: 2, 2: 3})
            self.assertEqual(dialog.result_groups[1]["areas"], [self.groups[1]["areas"][1]])
            self.assertEqual(len(dialog.result_groups[2]["areas"]), 3)
            self.assertTrue(dialog.ok_button.isEnabled())
            click(dialog.ok_button if save else dialog.cancel_button)
            self.assertEqual(dialog.result(), QDialog.Accepted if save else QDialog.Rejected)
            self.assertEqual(dialog.result_groups is not None, save)
            self.assertEqual(self.groups, original)

    def test_context_menu_keeps_unselected_bands_after_automatic_sort(self):
        dialog = self.show(PageBreakSortingDialog(self.groups, [1], die_size_um=[1000, 2000]))
        dialog.separation.setValue(.6)
        click(dialog.update_button)
        self.assertEqual(dialog.group_numbers(), {0: 1, 1: 1, 2: 1})
        self.open_combine_menu(dialog, [0, 1])
        self.assertEqual(dialog.group_numbers(), {0: 2, 1: 2, 2: 3})
        click(dialog.update_button)
        self.assertEqual(dialog.group_numbers(), {0: 2, 1: 2, 2: 3})
        self.assertEqual(dialog.result_groups[2]["areas"], [self.groups[1]["areas"][-1]])

    def test_context_menu_rejects_mixed_orientations_without_changing_assignments(self):
        dialog = self.show(PageBreakSortingDialog(self.groups, [1, 2], die_size_um=[1000, 2000]))
        click(dialog.update_button)
        numbers = dialog.group_numbers()
        self.open_combine_menu(dialog, [0, 1])
        self.assertIn("orientation", dialog.status.text())
        self.assertEqual(dialog.group_numbers(), numbers)
        self.assertFalse(dialog.ok_button.isEnabled())
        self.assertIsNone(dialog.result_groups)

    def test_more_menu_highlight_cancel_accept_and_undo(self):
        page = self.show(CareAreasDialog({"groups": self.groups, "die_size_um": [1000, 2000]}))
        page.groups.selectRow(1)
        action = page.more_actions["Sort PageBreak Group"]
        self.assertTrue(action.isEnabled())
        before = deepcopy(page.state)
        masks = care_rectangles({"care_areas": before})
        for save in (False, True):
            events = []

            def operate():
                dialog = QApplication.activeModalWidget()
                try:
                    table = dialog.assignment_table
                    table.selectRow(1)
                    events.append(deepcopy(page.canvas.page_break_highlight))
                    events.append(table.item(1, 3).text())
                    events.append(table.cellWidget(1, 0).styleSheet())
                    dialog.update_button.click()
                    events.append(page.state == before)
                    (dialog.ok_button if save else dialog.cancel_button).click()
                finally:
                    if dialog.isVisible():
                        dialog.reject()

            QTimer.singleShot(20, operate)
            action.trigger()
            self.assertEqual(events[0], [self.groups[1]["areas"][1]])
            self.assertEqual(events[1], "1.5000")
            self.assertIn("#ff00ff", events[2])
            self.assertTrue(events[3])
            self.assertEqual(page.canvas.page_break_highlight, [])
            if not save:
                self.assertEqual(page.state, before)
                self.assertFalse(page.changed)
        self.assertEqual([page.groups.item(i, 6).text() for i in range(4)], ["1", "3", "1", "2"])
        self.assertCountEqual(care_rectangles({"care_areas": page.state})[1], masks[1])
        click(page.undo_button)
        self.assertEqual(page.state["groups"], before["groups"])

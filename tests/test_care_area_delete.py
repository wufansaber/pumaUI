from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog
from puma_ui.qt_compat import QApplication, QMessageBox, QPointF, QTimer, Qt


class CareAreaDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self, extra=()):
        groups = [
            dict(name="A", kind="CA", areas=[[.1, .1, .2, .2]]),
            dict(name="B", kind="DCA", areas=[[.4, .1, .2, .2]], threshold="Do Not Inspect"),
            dict(name="C", kind="CA", areas=[[.7, .1, .2, .2]]),
            *extra,
        ]
        page = CareAreasDialog({"groups": groups})
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def select(self, table, row, ctrl=False):
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.ControlModifier if ctrl else Qt.NoModifier,
                         table.visualItemRect(table.item(row, 0)).center())
        process_events()

    def test_ctrl_click_order_and_deselect_in_both_tabs(self):
        page = self.page()
        table = page.groups
        self.select(table, 2)
        self.select(table, 0, True)
        self.select(table, 1, True)
        self.assertEqual(page.canvas.active_group, 2)
        self.assertEqual(page._selected_group_indexes(), [0, 1, 2])
        self.select(table, 2, True)
        self.assertEqual(page.canvas.active_group, 0)
        self.select(table, 0, True)
        self.assertEqual(page.canvas.active_group, 1)
        page.group_tabs.setCurrentIndex(1)
        self.select(page.advanced_groups, 0, True)
        self.assertEqual(page.canvas.active_group, 1)
        self.assertEqual(page._selected_group_indexes(), [0, 1])
        self.assertFalse(page.group_buttons["Edit"].isEnabled())
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]) as ask:
            click(page.group_buttons["Delete"])
            self.assertEqual(ask.call_args.args[-1], QMessageBox.No)
            self.assertEqual(page._selected_group_indexes(), [0, 1])
            self.assertEqual(page.canvas.active_group, 1)
            click(page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["C"])
        self.assertEqual(page._selected_group_indexes(), [0])
        self.assertEqual(page.canvas.active_group, 0)
        self.assertEqual(page.advanced_groups.rowCount(), 1)
        self.select(page.advanced_groups, 0, True)
        self.assertEqual(page.canvas.active_group, -1)
        self.assertFalse(page.group_buttons["Delete"].isEnabled())

    def test_only_first_selected_group_is_hatched_even_under_a_higher_priority_area(self):
        page = self.page()
        page.state["groups"][0]["areas"] = [[.05, .05, .9, .4]]
        page.state["care_area_opacity"] = 100
        self.select(page.groups, 2)
        self.select(page.groups, 0, True)
        self.select(page.groups, 1, True)
        image = page.canvas.grab().toImage()

        def has_hatching(x):
            point = QPointF(*page.canvas._to_view(x, .2)) * image.devicePixelRatio()
            patch = image.copy(round(point.x()), round(point.y()), 16, 16)
            return any(patch.pixelColor(i, j).lightness() > 240 for i in range(16) for j in range(16))

        self.assertTrue(has_hatching(.8))
        self.assertFalse(has_hatching(.2))
        self.assertFalse(has_hatching(.5))

    def test_die_selection_and_single_dca_confirmation(self):
        page = self.page()
        canvas = page.canvas
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.5, .2)).toPoint())
        self.assertEqual(canvas.active_group, 1)
        before = deepcopy(page.state["groups"])
        canvas.history.append(deepcopy(before))
        canvas.redo_stack.append(deepcopy(before))
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]) as ask:
            click(page.group_buttons["Delete"])
            self.assertIn("B", ask.call_args.args[2])
            self.assertEqual(page.state["groups"], before)
            self.assertEqual(canvas.history, [before])
            self.assertEqual(canvas.redo_stack, [before])
            click(page.group_buttons["Delete"])
        self.assertEqual(page.state["groups"], [before[0], before[2]])
        self.assertFalse(page.undo_button.isEnabled())
        self.assertFalse(page.redo_button.isEnabled())

    def test_recursive_delete_handles_children_before_parent_and_shared_intersection(self):
        page = self.page([
            dict(name="Nested", kind="Derived", derived_operation="grow_shrink", parents=["Cross"], areas=[]),
            dict(name="Cross", kind="Derived", derived_operation="intersection", parents=["A", "Band"], areas=[]),
            dict(name="Band", kind="Vertical Page Break", parent="Array", areas=[[.1, .1, .05, .5]]),
            dict(name="Array", kind="ACA", areas=[[.1, .1, .6, .6]]),
        ])
        self.select(page.groups, 6)
        self.select(page.groups, 1, True)
        before = deepcopy(page.state["groups"])
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]) as ask:
            click(page.group_buttons["Delete"])
            self.assertEqual(page.state["groups"], before)
            for name in ("Nested", "Band", "Cross"):
                self.assertIn(name, ask.call_args.args[2])
            click(page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["A", "C"])
        self.assertEqual(page.groups.rowCount(), 2)

    def test_delete_by_row_and_do_not_reuse_a_surviving_default_name(self):
        page = self.page([dict(name="C", kind="CA", areas=[]), dict(name="CA 5", kind="CA", areas=[])])
        self.select(page.groups, 3)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["A", "B", "C", "CA 5"])
        click(page.group_buttons["CA"])
        self.assertEqual(page.state["groups"][-1]["name"], "CA 6")
        click(page.cancel_area_button)

    def test_delete_all_from_advanced_menu_clears_selection_after_yes_only(self):
        page = self.page()
        page.group_tabs.setCurrentIndex(1)
        table = page.advanced_groups
        self.select(table, 2)
        self.select(table, 1, True)

        def choose_all():
            menu = QApplication.activePopupWidget()
            for action in menu.actions():
                if action.text() == "Delete All Groups":
                    QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())
                    return
            menu.close()

        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]):
            for count in (3, 0):
                QTimer.singleShot(20, choose_all)
                table.customContextMenuRequested.emit(table.visualItemRect(table.item(1, 0)).center())
                self.assertEqual(page.groups.rowCount(), count)
                if count:
                    self.assertEqual(page._selected_group_indexes(), [1, 2])
                    self.assertEqual(page.canvas.active_group, 2)
        self.assertEqual(page.state["groups"], [])
        self.assertEqual(page.canvas.active_group, -1)
        self.assertFalse(page.group_buttons["Delete"].isEnabled())

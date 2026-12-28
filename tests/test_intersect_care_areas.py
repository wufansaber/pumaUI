from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules.die_grid import care_rectangles, inside_care_area
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreasDialog, apply_care_area_offset, care_area_coverage_report, intersect_care_areas,
)
from puma_ui.qt_compat import QApplication, QMessageBox, QPointF, Qt


def group(name, areas, kind="CA", **fields):
    return dict(name=name, areas=areas, kind=kind, **fields)


class IntersectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self, groups):
        page = CareAreasDialog({"groups": groups, "die_size_um": [1000, 1000]})
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def select(self, page, *rows):
        table = page.groups
        for i, row in enumerate(rows):
            point = table.visualItemRect(table.item(row, 0)).center()
            QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.ControlModifier if i else Qt.NoModifier, point)
        process_events()
        self.assertEqual(page._selected_group_indexes(), list(rows))

    def bands(self):
        return [
            group("ACA", [[0, 0, 1, 1]], "ACA"),
            group("H", [[.1, .2, .8, .1], [.1, .6, .8, .1]], "Horizontal Page Break",
                  parent="ACA", threshold="Do Not Inspect"),
            group("V", [[.3, .1, .1, .8], [.7, .1, .1, .8]], "Vertical Page Break",
                  parent="ACA", threshold="Do Not Inspect"),
        ]

    def test_crossings_are_selected_above_bands_and_survive_finish(self):
        page = self.page(self.bands())
        self.select(page, 1, 2)
        self.assertTrue(page.intersect_action.isEnabled())
        page.intersect_action.trigger()
        process_events()
        self.assertEqual(page._selected_group_indexes(), [0])
        self.assertEqual(page.groups.item(0, 6).text(), "4")
        child = page.state["groups"][0]
        self.assertEqual(child["parents"], ["H", "V"])
        self.assertEqual(child["derived_operation"], "intersection")
        self.assertEqual(next(page.canvas._visible_groups())[0], 0)
        self.select(page, 1)
        pos = QPointF(*page.canvas._to_view(.35, .25)).toPoint()
        QTest.mouseClick(page.canvas, Qt.LeftButton, Qt.NoModifier, pos)
        self.assertEqual(page.active_group, 0)
        click(page.undo_button)
        self.assertEqual(len(page.state["groups"]), 3)
        click(page.redo_button)
        click(page.finish_button)
        self.assertEqual(page.result_state["groups"][0], child)

    def test_only_crossings_are_reopened_and_borders_and_dcas_still_apply(self):
        page = self.page(self.bands())
        self.select(page, 1, 2)
        page.intersect_action.trigger()
        groups = page.state["groups"]
        child = groups[0]
        child["show"] = False
        test = {"care_areas": page.state}
        mask = care_rectangles(test, apply_border=True)
        self.assertTrue(inside_care_area(.35, .25, mask))
        self.assertFalse(inside_care_area(.301, .25, mask))
        self.assertFalse(inside_care_area(.5, .25, mask))
        self.assertFalse(inside_care_area(.35, .5, mask))
        report = care_area_coverage_report(groups, state=page.state)
        self.assertAlmostEqual(report[0]["inspected_um2"], 4 * 96 * 96)
        child["enabled"] = False
        self.assertFalse(inside_care_area(.35, .25, care_rectangles(test)))
        child["enabled"] = True
        groups.append(group("DCA", [[.32, .23, .05, .05]], "DCA"))
        self.assertFalse(inside_care_area(.35, .25, care_rectangles(test)))
        self.assertTrue(inside_care_area(.75, .25, care_rectangles(test)))
        groups.append(group("Other", [[.72, .1, .05, .8]], "Vertical Page Break", parent="ACA"))
        self.assertFalse(inside_care_area(.75, .25, care_rectangles(test)))

    def test_normal_groups_recalculate_on_edit_and_follow_parent_deletion(self):
        page = self.page([group("A", [[.1, .1, .4, .4]]), group("B", [[.3, .2, .4, .5]])])
        self.select(page, 0, 1)
        page.intersect_action.trigger()
        groups = page.state["groups"]
        self.assertEqual(groups[0]["areas"], [[.3, .2, .2, .3]])
        self.assertEqual(groups[0]["parents"], ["A", "B"])
        self.assertAlmostEqual(care_area_coverage_report(groups, state=page.state)[0]["inspected_um2"], 196 * 296)
        page.groups.item(1, 0).setText("Renamed")
        self.assertEqual(groups[0]["parents"], ["Renamed", "B"])
        self.select(page, 1)
        click(page.group_buttons["Edit"])
        page._area_added([.05, .05, .1, .1], (.1, .1))
        click(page.finish_area_button)
        self.assertEqual(groups[0]["areas"], [])
        self.assertEqual(page.groups.item(0, 6).text(), "0")
        self.select(page, 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["Renamed"])

    def test_invalid_selection_never_creates_an_empty_or_mixed_group(self):
        rect = [[.1, .1, .2, .2]]
        page = self.page([group("A", rect), group("B", rect), group("C", rect),
                          group("Touch", [[.3, .1, .2, .2]]), group("D", rect, "DCA"), *self.bands()])
        original = deepcopy(page.state["groups"])
        for rows in [(0,), (0, 1, 2), (0, 3), (0, 4), (0, 5), (0, 6)]:
            self.select(page, *rows)
            self.assertFalse(page.intersect_action.isEnabled())
            page._intersect_groups()
            self.assertEqual(page.state["groups"], original)
        self.assertFalse(page.changed)

    def test_duplicate_rectangles_and_dca_marks_are_not_extra_intersections(self):
        rect = [.1, .1, .2, .2]
        self.assertEqual(len(intersect_care_areas([rect, rect, [.15, .15, .1, .1, "DCA"]], [rect])), 1)
        self.assertEqual(intersect_care_areas([rect], [[.2, .15, .1, .1, "DCA"]]), [])

    def test_read_only_edit_shows_immediate_parents_and_restores_controls(self):
        page = self.page([group("A", [[.1, .1, .4, .4]]), group("B", [[.3, .2, .4, .5]])])
        for parents in (["A", "B"], ["A_B_Intersect", "A"]):
            self.select(page, 0, 1)
            self.assertTrue(page.intersect_action.isEnabled())
            page.intersect_action.trigger()
            before = deepcopy(page.state)
            child = before["groups"][0]
            self.assertEqual(child["name"], "_".join(parents) + "_Intersect")
            self.assertEqual(child["parents"], parents)
            click(page.group_buttons["Edit"])
            panel = page.intersection_editor
            self.assertEqual(panel.windowTitle(), "Edit Intersection Group")
            self.assertFalse(panel.isWindow())
            self.assertTrue(panel.isVisible())
            self.assertFalse(panel.done_button.isEnabled())
            self.assertEqual([label.text() for label in panel.parent_labels], parents)
            self.assertFalse(page.canvas.drawing_enabled)
            self.assertFalse(page.group_tabs.isEnabled())
            self.assertFalse(page.finish_button.isEnabled())
            click(panel.cancel_button)
            self.assertIsNone(page.intersection_editor)
            self.assertTrue(page.group_tabs.isEnabled())
            self.assertEqual(page.active_group, 0)
            self.assertEqual(page.state, before)
            click(page.intersection_done_button)
            self.assertFalse(page.intersection_done_button.isVisible())
        self.select(page, 1)
        self.assertEqual(next(page.canvas._visible_groups())[0], 1)
        click(page.group_buttons["Edit"])
        QTest.keyClick(page.intersection_editor.cancel_button, Qt.Key_Escape)
        self.assertIsNone(page.intersection_editor)
        self.assertFalse(page.intersection_done_button.isVisible())
        self.assertTrue(page.finish_button.isEnabled())
        click(page.finish_button)
        self.assertEqual(page.result_state, before)

    def test_intersection_restrictions_and_mixed_selection(self):
        page = self.page(self.bands())
        self.select(page, 1, 2)
        page.intersect_action.trigger()
        before = deepcopy(page.state)
        self.assertEqual(page.groups.item(0, 2).text(), "OK")
        self.assertTrue(page.group_buttons["Edit"].isEnabled())
        self.assertFalse(page.register_action.isEnabled())
        self.assertFalse(page.verify_action.isEnabled())
        for command in ("Register", "Copy", "Cut"):
            self.assertFalse(page.group_buttons[command].isEnabled())
        for command in ("Apply Offset", "Re-Register", "Verify Group", "Mark Group as Verified"):
            self.assertFalse(page.more_actions[command].isEnabled())
        page.group_clipboard = [{"name": "Saved"}]
        with patch.object(QMessageBox, "information"):
            page._cut_group()
            page._copy_group()
            page._register_group()
            page._verify_group()
            page._apply_offset()
        self.assertEqual(page.group_clipboard, [{"name": "Saved"}])
        with self.assertRaisesRegex(ValueError, "Intersection"):
            apply_care_area_offset(page.state["groups"], [0], 1, 2)
        self.assertEqual(page.state, before)
        self.select(page, 0, 2)
        self.assertFalse(page.group_buttons["Edit"].isEnabled())
        self.assertFalse(page.group_buttons["Cut"].isEnabled())
        self.assertFalse(page.group_buttons["Copy"].isEnabled())
        self.assertFalse(page.more_actions["Apply Offset"].isEnabled())
        self.assertTrue(page.intersect_action.isEnabled())
        page.intersect_action.trigger()
        self.assertEqual(len(page.state["groups"][0]["areas"]), 4)
        page.state["groups"][1]["enabled"] = False
        self.assertTrue(inside_care_area(.35, .25, care_rectangles({"care_areas": page.state})))

    def test_repeated_and_nested_intersections_follow_either_parent(self):
        page = self.page([group("A", [[.1, .1, .4, .4]]), group("B", [[.3, .2, .4, .5]])])
        for rows in [(0, 1), (1, 2), (0, 2)]:
            self.select(page, *rows)
            page.intersect_action.trigger()
        groups = page.state["groups"]
        self.assertEqual(len({g["name"] for g in groups}), 5)
        self.assertEqual(groups[1]["name"], "A_B_Intersect 2")
        moved = apply_care_area_offset(groups, [4], 50, 0, [1000, 1000])
        for derived in moved[:3]:
            self.assertAlmostEqual(derived["areas"][0][0], .35)
        self.select(page, 3)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["B"])

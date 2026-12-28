from copy import deepcopy
import unittest

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog
from puma_ui.qt_compat import QApplication, QPointF, Qt


class CareAreaEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self, kind="CA", areas=None):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        groups = [
            dict(name="Unrelated", kind="CA", areas=[[.75, .1, .1, .1]]),
            dict(name="Target", kind=kind, threshold="Do Not Inspect" if kind == "DCA" else "Default",
                 areas=areas or [[.1, .1, .1, .1], [.4, .4, .1, .1]]),
        ]
        page = CareAreasDialog({"groups": groups, "die_size_um": [1000, 2000]})
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def edit(self, page):
        table = page.groups
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         table.visualItemRect(table.item(1, 0)).center())
        click(page.group_buttons["Edit"])
        self.assertTrue(page.area_started)
        self.assertEqual(page.canvas.active_group, 1)

    def test_die_selection_walks_all_saved_corners_without_crossing_edit_boundary(self):
        page = self.page()
        canvas = page.canvas
        canvas.history.append([])
        original = deepcopy(page.state["groups"])
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.15, .15)).toPoint())
        self.assertEqual(page._selected_group_indexes(), [1])
        click(page.group_buttons["Edit"])
        self.assertEqual(canvas.stage_position, (.5, .5))
        for point, pending, count in [(.4, True, 1), (.2, False, 1), (.1, True, 0), (.1, False, 0)]:
            click(page.undo_area_button)
            self.assertEqual(canvas.stage_position, (point, point))
            self.assertEqual(canvas.first_corner, (point, point) if pending else None)
            self.assertEqual(page.groups.item(1, 6).text(), str(count))
            self.assertEqual(page.finish_area_button.isEnabled(), bool(count and not pending))
        self.assertFalse(page.undo_button.isEnabled())
        page._undo()
        self.assertEqual(page.state["groups"][0], original[0])
        for point in [.1, .2, .4, .5]:
            click(page.redo_area_button)
            self.assertEqual(canvas.stage_position, (point, point))
        self.assertEqual(page.state["groups"], original)
        click(page.finish_area_button)
        self.assertEqual(canvas.history, [[]])
        self.assertFalse(canvas.redo_stack)

    def test_dca_reselect_both_corners_and_commit_as_one_edit(self):
        page = self.page("DCA")
        self.edit(page)
        canvas = page.canvas
        before = deepcopy(page.state["groups"])
        click(page.undo_button)
        self.assertEqual(page.start_area_button.text(), "Finish Care Area")
        click(page.undo_area_button)
        self.assertEqual(page.start_area_button.text(), "Start Care Area")
        click(page.move_stage_buttons["Right"])
        self.assertAlmostEqual(canvas.stage_position[0], .202)
        click(page.start_area_button)
        self.assertFalse(page.redo_button.isEnabled())
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, QPointF(*canvas._to_view(.7, .6)).toPoint())
        end = canvas.stage_position
        click(page.start_area_button)
        click(page.finish_area_button)
        after = deepcopy(page.state["groups"])
        self.assertEqual(after[1]["threshold"], "Do Not Inspect")
        x, y, w, h = after[1]["areas"][-1]
        self.assertAlmostEqual(x, .202)
        self.assertAlmostEqual(y, .2)
        self.assertAlmostEqual(x + w, end[0])
        self.assertAlmostEqual(y + h, end[1])
        click(page.undo_button)
        self.assertEqual(page.state["groups"], before)
        click(page.redo_button)
        self.assertEqual(page.state["groups"], after)
        self.edit(page)
        self.assertEqual(canvas.stage_position, end)
        click(page.undo_area_button)
        click(page.cancel_area_button)
        self.assertEqual(page.state["groups"], after)

    def test_start_inside_existing_area_appends_and_fill_repeats_only_new_rectangle(self):
        page = self.page()
        self.edit(page)
        before = deepcopy(page.state["groups"][1]["areas"])
        for point in [.12, .22]:
            page.canvas.set_stage_position(point, point)
            click(page.start_area_button)
        page.fill_configuration = {"mode": "counts", "rows": 2, "columns": 2}
        page.canvas.set_stage_position(.9, .9)
        click(page.fill_button)
        self.assertEqual(len(page.state["groups"][1]["areas"]), 6)
        click(page.undo_area_button)
        self.assertEqual(len(page.state["groups"][1]["areas"]), 3)
        self.assertEqual(page.canvas.stage_position, (.22, .22))
        click(page.redo_area_button)
        self.assertEqual(page.canvas.stage_position, (.9, .9))
        click(page.finish_area_button)
        areas = page.state["groups"][1]["areas"]
        self.assertEqual(areas[:2], before)
        self.assertEqual(len(areas), 6)

    def test_edit_embedded_exclusion_keeps_tag_and_checks_containment(self):
        page = self.page(areas=[[.1, .1, .6, .6], [.2, .2, .1, .1, "DCA"]])
        self.edit(page)
        click(page.undo_area_button)
        page.canvas.set_stage_position(.9, .9)
        click(page.start_area_button)
        self.assertTrue(page.area_warning.isVisible())
        self.assertEqual(page.canvas.first_corner, (.2, .2))
        page.canvas.set_stage_position(.5, .5)
        click(page.start_area_button)
        click(page.finish_area_button)
        self.assertEqual(page.state["groups"][1]["areas"][-1], [.2, .2, .3, .3, "DCA"])

    def test_derived_geometry_tracks_edit_and_cancel_restores_redo(self):
        page = self.page()
        page.state["groups"].append(dict(name="Border", kind="Derived", derived_operation="grow_shrink",
                                         parents=["Target"], margins=[.01] * 4, areas=[]))
        page._changed("Ready")
        before = deepcopy(page.state["groups"])
        page.canvas.redo_stack.append([])
        self.edit(page)
        click(page.undo_area_button)
        self.assertEqual(len(page.state["groups"][2]["areas"]), 1)
        click(page.redo_area_button)
        self.assertEqual(page.state["groups"], before)
        click(page.undo_area_button)
        click(page.cancel_area_button)
        self.assertEqual(page.state["groups"], before)
        self.assertEqual(page.canvas.redo_stack, [[]])
        self.assertFalse(page.canvas.history)

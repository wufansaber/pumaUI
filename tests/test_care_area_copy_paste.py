from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog
from puma_ui.qt_compat import QApplication, QPointF, Qt


class CareAreaCopyPasteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self, groups=None, **settings):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        groups = groups or [
            dict(name="Array", kind="CA", threshold="R1",
                 areas=[[.1, .2, .15, .1], [.12, .22, .04, .05, "DCA"], [.3, .2, .1, .1]]),
            dict(name="Mask", kind="DCA", threshold="Do Not Inspect", areas=[[.5, .4, .1, .2]]),
        ]
        page = CareAreasDialog(dict(die_size_um=[1000, 2000], groups=groups, **settings))
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def select(self, page, *rows):
        table = page.group_tabs.currentWidget()
        for i, row in enumerate(rows):
            QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.ControlModifier if i else Qt.NoModifier,
                             table.visualItemRect(table.item(row, 0)).center())
        process_events()

    def test_die_view_copy_move_stage_paste_and_repeat(self):
        page = self.page()
        canvas = page.canvas
        original = deepcopy(page.state["groups"])
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.35, .25)).toPoint())
        click(page.group_buttons["Copy"])
        self.assertEqual(canvas.stage_position, (.1, .2))
        page.stage_step.setCurrentIndex(page.stage_step.findData(100))
        click(page.move_stage_buttons["Right"])
        click(page.move_stage_buttons["Down"])
        self.assertEqual(canvas.stage_position, (.2, .25))
        click(page.group_buttons["Paste"])
        groups = page.state["groups"]
        self.assertEqual(groups[:2], original)
        self.assertEqual(groups[2]["name"], "Array Copy")
        self.assertEqual(groups[2]["threshold"], "R1")
        for src, dest in zip(original[0]["areas"], groups[2]["areas"]):
            self.assertAlmostEqual(dest[0] - src[0], .1)
            self.assertAlmostEqual(dest[1] - src[1], .05)
            self.assertEqual(src[2:], dest[2:])
        groups[2]["areas"][0][2] = .01
        canvas.set_stage_position(.4, .6)
        click(page.group_buttons["Paste"])
        self.assertEqual(groups[3]["name"], "Array Copy 2")
        self.assertEqual(groups[3]["areas"][0], [.4, .6, .15, .1])
        self.assertEqual(groups[:2], original)

    def test_first_ctrl_selection_sets_anchor_but_copies_keep_grid_priority(self):
        page = self.page()
        page.group_tabs.setCurrentIndex(1)
        self.select(page, 1, 0)
        before = deepcopy(page.state["groups"])
        click(page.group_buttons["Copy"])
        self.assertEqual(page.canvas.stage_position, (.5, .4))
        self.select(page, 0)
        page.canvas.set_stage_position(.7, .3)
        click(page.group_buttons["Paste"])
        groups = page.state["groups"]
        self.assertEqual([g["name"] for g in groups[2:]], ["Array Copy", "Mask Copy"])
        self.assertEqual(groups[3]["areas"][0], [.7, .3, .1, .2])
        self.assertEqual(groups[3]["threshold"], "Do Not Inspect")
        self.assertAlmostEqual(groups[2]["areas"][0][0], .3)
        self.assertAlmostEqual(groups[2]["areas"][0][1], .1)
        click(page.undo_button)
        self.assertEqual(page.state["groups"], before)
        click(page.redo_button)
        self.assertEqual(page.state["groups"], groups)

    def test_outside_target_rejects_whole_selection_and_allows_retry(self):
        page = self.page()
        self.select(page, 0, 1)
        click(page.group_buttons["Copy"])
        page.canvas.set_stage_position(.6, .3)
        before = deepcopy(page.state["groups"])
        click(page.group_buttons["Paste"])
        self.assertEqual(page.state["groups"], before)
        self.assertFalse(page.canvas.history)
        self.assertTrue(page.area_warning.isVisible())
        page.canvas.set_stage_position(.5, .3)
        click(page.group_buttons["Paste"])
        self.assertFalse(page.area_warning.isVisible())
        self.assertEqual(len(page.state["groups"]), 4)

    def test_joystick_and_shared_stage_control_target_until_paste(self):
        page = self.page()
        self.select(page, 1)
        with patch("puma_ui.modules.inspection_tests.select_die._joystick_direction",
                   return_value=(0, 0)) as stick, patch.object(page, "isActiveWindow", return_value=True):
            click(page.group_buttons["Copy"])
            x, y = stage_link.current_stage()
            page.stage_step.setCurrentIndex(page.stage_step.findData(10))
            page.joystick_timer.poll()
            stick.return_value = (1, -1)
            page.joystick_timer.poll()
            self.assertEqual(stage_link.current_stage(), (x + 10, y - 10))
            stage_link.publish(x - 50, y + 200)
            click(page.group_buttons["Paste"])
            self.assertFalse(page.joystick_timer.isActive())
            self.assertEqual(page.state["groups"][-1]["areas"][0], [.45, .5, .1, .2])
            stage_link.publish(x, y)
            self.assertEqual(page.canvas.stage_position, (.45, .5))

    def test_wafer_copy_rejects_corners_outside_circle(self):
        page = self.page([dict(name="Spot", kind="CA", areas=[[.45, .45, .05, .05]])],
                         coordinate_space="wafer")
        canvas = page.canvas
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.47, .47)).toPoint())
        click(page.group_buttons["Copy"])
        self.assertEqual(canvas.stage_position, (.45, .45))
        canvas.set_stage_position(.01, .01)
        click(page.group_buttons["Paste"])
        self.assertEqual(len(page.state["groups"]), 1)
        canvas.set_stage_position(.4, .4)
        click(page.group_buttons["Paste"])
        self.assertEqual(page.state["groups"][-1]["areas"], [[.4, .4, .05, .05]])

    def test_aca_and_selected_page_breaks_move_together(self):
        page = self.page([
            dict(name="Array", kind="ACA", areas=[[.1, .1, .5, .5]],
                 aca=dict(search_area=[.1, .1, .5, .5], training_area=[.2, .2, .05, .05])),
            dict(name="Band", kind="Vertical Page Break", parent="Array", areas=[[.3, .1, .02, .5]]),
        ])
        self.select(page, 0, 1)
        click(page.group_buttons["Copy"])
        page.canvas.set_stage_position(.3, .2)
        click(page.group_buttons["Paste"])
        parent, child = page.state["groups"][2:]
        self.assertEqual(parent["areas"][0], parent["aca"]["search_area"])
        self.assertAlmostEqual(parent["aca"]["training_area"][0], .4)
        self.assertEqual(child["parent"], parent["name"])
        self.assertAlmostEqual(child["areas"][0][0], .5)

    def test_move_from_die_view_keeps_group_identity_and_uses_one_undo(self):
        page = self.page()
        canvas = page.canvas
        groups = page.state["groups"]
        original = groups[0]
        original.update(priority=1, cag_code=71, enabled=True)
        before = deepcopy(groups)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.35, .25)).toPoint())
        click(page.group_buttons["Cut"])
        self.assertEqual(groups, before)
        self.assertEqual(canvas.stage_position, (.1, .2))
        page.stage_step.setCurrentIndex(page.stage_step.findData(100))
        click(page.move_stage_buttons["Right"])
        click(page.move_stage_buttons["Down"])
        click(page.group_buttons["Paste"])
        self.assertFalse(page.group_buttons["Paste"].isEnabled())
        self.assertIs(page.state["groups"][0], original)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[1], before[1])
        self.assertEqual(dict(original, areas=[]), dict(before[0], areas=[]))
        for old, new in zip(before[0]["areas"], original["areas"]):
            self.assertAlmostEqual(new[0] - old[0], .1)
            self.assertAlmostEqual(new[1] - old[1], .05)
            self.assertEqual(old[2:], new[2:])
        after = deepcopy(groups)
        click(page.undo_button)
        self.assertEqual(page.state["groups"], before)
        click(page.redo_button)
        self.assertEqual(page.state["groups"], after)

    def test_move_first_clicked_dca_anchor_retry_and_joystick(self):
        page = self.page()
        self.select(page, 1, 0)
        before = deepcopy(page.state["groups"])
        with patch("puma_ui.modules.inspection_tests.select_die._joystick_direction",
                   return_value=(0, 0)) as stick, patch.object(page, "isActiveWindow", return_value=True):
            click(page.group_buttons["Cut"])
            self.assertEqual(page.canvas.stage_position, (.5, .4))
            page.canvas.set_stage_position(.2, .4)
            click(page.group_buttons["Paste"])
            self.assertTrue(page.area_warning.isVisible())
            self.assertEqual(page.state["groups"], before)
            self.assertTrue(page.group_buttons["Paste"].isEnabled())
            self.assertFalse(page.canvas.history)
            page.canvas.set_stage_position(.5, .4)
            page.stage_step.setCurrentIndex(page.stage_step.findData(100))
            page.joystick_timer.poll()
            stick.return_value = (1, 1)
            page.joystick_timer.poll()
            click(page.group_buttons["Paste"])
        self.assertFalse(page.joystick_timer.isActive())
        self.assertEqual(page.active_group, 1)
        self.assertFalse(page.area_warning.isVisible())
        first, second = page.state["groups"]
        self.assertAlmostEqual(first["areas"][0][0], .2)
        self.assertAlmostEqual(first["areas"][0][1], .25)
        self.assertEqual(second["areas"], [[.6, .45, .1, .2]])
        self.assertEqual(second["threshold"], "Do Not Inspect")

    def test_escape_or_finish_without_paste_preserves_sources(self):
        page = self.page()
        before = deepcopy(page.state["groups"])
        self.select(page, 0)
        click(page.group_buttons["Cut"])
        page.canvas.set_stage_position(.2, .3)
        QTest.keyClick(page.canvas, Qt.Key_Escape)
        self.assertTrue(page.isVisible())
        self.assertFalse(page.group_buttons["Paste"].isEnabled())
        self.assertFalse(page.canvas.placing_groups)
        self.assertEqual(page.state["groups"], before)
        self.assertFalse(page.changed)
        click(page.group_buttons["Cut"])
        click(page.finish_button)
        self.assertEqual(page.result_state["groups"], before)

    def test_move_aca_includes_bands_once_and_recomputes_descendants(self):
        page = self.page([
            dict(name="Array", kind="ACA", areas=[[.1, .1, .5, .5]],
                 aca=dict(search_area=[.1, .1, .5, .5], training_area=[.2, .2, .05, .05])),
            dict(name="Band", kind="Vertical Page Break", parent="Array", areas=[[.3, .1, .02, .5, "Manual"]]),
            dict(name="Border", kind="Derived", derived_operation="grow_shrink", parents=["Band"],
                 margins=[.01] * 4, areas=[]),
            dict(name="Other", kind="CA", areas=[[.28, .1, .1, .5]]),
            dict(name="Cross", kind="Derived", derived_operation="intersection", parents=["Array", "Other"],
                 areas=[]),
        ])
        self.select(page, 0)
        click(page.group_buttons["Cut"])
        page.canvas.set_stage_position(.4, .2)
        click(page.group_buttons["Paste"])
        parent, band, border, other, cross = page.state["groups"]
        self.assertEqual(parent["aca"]["search_area"], parent["areas"][0])
        self.assertAlmostEqual(parent["aca"]["training_area"][0], .5)
        self.assertAlmostEqual(band["areas"][0][0], .6)
        self.assertEqual(band["areas"][0][-1], "Manual")
        self.assertAlmostEqual(border["areas"][0][0], .59)
        self.assertEqual(other["areas"][0][0], .28)
        self.assertEqual(cross["areas"], [])
        click(page.undo_button)
        self.assertTrue(page.state["groups"][4]["areas"])
        self.select(page, 0, 1)
        click(page.group_buttons["Cut"])
        page.canvas.set_stage_position(.3, .2)
        click(page.group_buttons["Paste"])
        self.assertAlmostEqual(page.state["groups"][1]["areas"][0][0], .5)

    def test_wafer_move_and_replacing_pending_cut_with_copy(self):
        page = self.page([dict(name="Spot", kind="CA", areas=[[.45, .45, .05, .05]])],
                         coordinate_space="wafer")
        canvas = page.canvas
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPointF(*canvas._to_view(.47, .47)).toPoint())
        click(page.group_buttons["Cut"])
        canvas.set_stage_position(.01, .01)
        click(page.group_buttons["Paste"])
        self.assertEqual(page.state["groups"][0]["areas"][0][:2], [.45, .45])
        canvas.set_stage_position(.4, .4)
        click(page.group_buttons["Paste"])
        self.assertEqual(page.state["groups"][0]["areas"][0][:2], [.4, .4])
        click(page.group_buttons["Cut"])
        click(page.group_buttons["Copy"])
        canvas.set_stage_position(.6, .6)
        click(page.group_buttons["Paste"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["Spot", "Spot Copy"])
        self.assertEqual(page.state["groups"][0]["areas"][0][:2], [.4, .4])

    def test_moving_a_derived_frame_preserves_its_parent_and_does_not_double_shift(self):
        page = self.page([
            dict(name="Base", kind="CA", areas=[[.2, .2, .2, .2]]),
            dict(name="Frame", kind="Derived", parents=["Base"], derived_operation="grow_shrink",
                 margins=[.01] * 4, areas=[]),
        ])
        self.select(page, 1)
        click(page.group_buttons["Cut"])
        page.canvas.set_stage_position(.3, .3)
        click(page.group_buttons["Paste"])
        base, frame = page.state["groups"]
        self.assertEqual(base["areas"][0][:2], [.2, .2])
        self.assertAlmostEqual(frame["areas"][0][0], .3)
        self.assertEqual(frame["parents"], ["Base"])
        self.select(page, 0, 1)
        click(page.group_buttons["Cut"])
        page.canvas.set_stage_position(.4, .4)
        click(page.group_buttons["Paste"])
        self.assertAlmostEqual(frame["areas"][0][0], .5)

    def test_history_restore_discards_stale_move_and_same_position_is_a_no_op(self):
        page = self.page()
        self.select(page, 0)
        click(page.group_buttons["Cut"])
        click(page.group_buttons["Paste"])
        self.assertFalse(page.changed)
        self.assertFalse(page.canvas.history)
        self.assertFalse(page.group_buttons["Paste"].isEnabled())
        click(page.group_buttons["Copy"])
        click(page.group_buttons["Paste"])
        click(page.group_buttons["Cut"])
        click(page.undo_button)
        self.assertFalse(page.group_buttons["Paste"].isEnabled())
        self.assertFalse(page.canvas.placing_groups)
        self.assertEqual(len(page.state["groups"]), 2)

from copy import deepcopy
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules.die_grid import care_rectangles, inside_care_area, threshold_expansion_order
from puma_ui.modules.inspection_tests.cag_report import coverage_rows, generate_rtcm, mask_inputs
from puma_ui.modules.inspection_tests.care_areas import (
    BORDER_ACTION, CareAreaOptionsDialog, CareAreasDialog, ThresholdDialog, default_care_area_state,
)
from puma_ui.modules.run_control.models import apply_sample_plans, apply_sensitivity_settings
from puma_ui.qt_compat import QApplication, Qt


class CareAreaBorderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = dict(
            die_size_um=[1000, 1000],
            border={"x": 4.875, "y": 3.639999},
            thresholds=[{"name": name} for name in ("R1", "R2", "R3")],
            groups=[dict(name="A", kind="CA", threshold="R1", areas=[[.1, .1, .5, .5]]),
                    dict(name="B", kind="CA", threshold="R2", areas=[[.3, .3, .5, .5]])],
        )

    def test_more_dialog_cancel_commit_and_reopen(self):
        page = CareAreasDialog(self.state)
        self.addCleanup(page.deleteLater)
        before = deepcopy(page.state)
        opened = []

        def edit(dialog):
            dialog.show()
            process_events()
            opened.append(dialog)
            self.assertEqual(dialog.windowTitle(), "Care Area Borders")
            self.assertEqual(dialog.border_y.value(), 3.639999)
            self.assertFalse(dialog.default_button.isEnabled())
            click(dialog.reset_button)
            self.assertEqual(dialog.border_x.value(), default_care_area_state()["border"]["x"])
            self.assertEqual(dialog.border_y.value(), default_care_area_state()["border"]["y"])
            dialog.border_x.setValue(1.125)
            dialog.border_y.setValue(3.639999)
            self.assertIn("2.25", dialog.overlap_hint.text())
            self.assertIn("7.279998", dialog.overlap_hint.text())
            click(dialog.always_default)
            dialog.order_table.item(1, 0).setCheckState(Qt.Checked)
            click(dialog.move_up)
            click(dialog.cancel_button if len(opened) == 1 else dialog.ok_button)
            return dialog.result()

        with patch.object(CareAreaOptionsDialog, "exec", edit):
            page.more_actions[BORDER_ACTION].trigger()
            self.assertEqual(page.state, before)
            page.more_actions[BORDER_ACTION].trigger()
        self.assertEqual(len(opened), 2)
        page._finish(False)
        saved = page.result_state
        self.assertEqual(saved["groups"], before["groups"])
        self.assertEqual(saved["border"], dict(x=1.125, y=3.639999))
        self.assertFalse(saved["always_use_default_expansion_order"])
        self.assertEqual(saved["expansion_order"], ["R2", "R1", "R3"])
        reopened = CareAreaOptionsDialog(saved, page, section=BORDER_ACTION)
        self.assertEqual(reopened.expansion_order(), saved["expansion_order"])
        self.assertTrue(reopened.order_table.isEnabled())

    def test_checked_thresholds_move_together_and_default_locks_order(self):
        dialog = CareAreaOptionsDialog(self.state, section=BORDER_ACTION)
        self.addCleanup(dialog.deleteLater)
        dialog.always_default.click()
        for row in (0, 1):
            dialog.order_table.item(row, 0).setCheckState(Qt.Checked)
        dialog.move_down.click()
        self.assertEqual(dialog.expansion_order(), ["R3", "R1", "R2"])
        dialog.default_button.click()
        self.assertEqual(dialog.expansion_order(), ["R1", "R2", "R3"])
        dialog.order_table.item(2, 0).setCheckState(Qt.Checked)
        dialog.move_up.click()
        dialog.always_default.click()
        self.assertEqual(dialog.expansion_order(), ["R1", "R2", "R3"])
        self.assertFalse(dialog.order_table.isEnabled())
        self.assertFalse(dialog.default_button.isEnabled())
        self.assertEqual(dialog.border_x.value(), 4.875)

    def test_manual_priority_matches_report_without_reordering_grid(self):
        state = dict(self.state, coordinate_space="wafer", expansion_order=["R2", "R1", "R3"])
        original = mask_inputs(state)
        areas = []
        for default, first in ((True, "A"), (False, "B")):
            state["always_use_default_expansion_order"] = default
            # Probe the shared left edge of B, then a point inside both regions.
            defects, _ = apply_sensitivity_settings([{"x": -.398, "y": 0}, {"x": 0, "y": 0}],
                                                     [{"care_areas": state}])
            self.assertEqual(defects[0]["care_area_group"], first)
            self.assertEqual(defects[1]["care_area_group"], "A")
            rows = list(coverage_rows(generate_rtcm(state)))
            areas.append([r["inspected_um2"] for r in rows])
        self.assertGreater(areas[0][0], areas[1][0])
        self.assertAlmostEqual(sum(areas[0]), sum(areas[1]))
        self.assertNotEqual(original, mask_inputs(state))
        self.assertEqual(state["groups"][0]["name"], "A")

    def test_wafer_edges_excluded_per_test_only_at_runtime(self):
        state = dict(self.state, coordinate_space="wafer")
        tests = [dict(name="Border", care_areas=state),
                 dict(name="None", care_areas=dict(state, border={"x": 0, "y": 0}))]
        points = [(.102, .4), (.4, .102), (.798, .5), (.5, .798), (.5, .5)]
        defects = [dict(test=test["name"], id=i, x=2*u-1, y=1-2*v)
                   for test in tests for i, (u, v) in enumerate(points)]
        kept, _ = apply_sample_plans(defects, tests)
        self.assertEqual([d["id"] for d in kept], [4, 0, 1, 2, 3, 4])
        self.assertEqual(care_rectangles(tests[0]), care_rectangles(tests[1]))

    def test_logic_precedes_array_in_default_and_manual_orders(self):
        self.state["thresholds"][0]["region_type"] = "Array"
        self.state["thresholds"][1]["region_type"] = "Logic"
        dialog = CareAreaOptionsDialog(self.state, section=BORDER_ACTION)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        process_events()
        self.assertEqual(dialog.expansion_order(), ["R2", "R3", "R1"])
        click(dialog.always_default)
        table = dialog.order_table
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         table.visualItemRect(table.item(1, 1)).center())
        self.assertFalse(dialog.move_down.isEnabled())
        click(dialog.move_up)
        self.assertEqual(dialog.expansion_order(), ["R3", "R2", "R1"])
        click(dialog.default_button)
        self.assertEqual(dialog.expansion_order(), ["R2", "R3", "R1"])
        self.assertTrue(table.isEnabled())
        click(dialog.always_default)
        self.assertFalse(table.isEnabled())
        for button in (dialog.move_up, dialog.move_down, dialog.default_button):
            self.assertFalse(button.isEnabled())

    def test_region_type_edit_and_default_order_follow_region_lifecycle(self):
        page = CareAreasDialog(self.state)
        self.addCleanup(page.deleteLater)
        def edit(dialog):
            dialog.region_type.setCurrentIndex(dialog.region_type.findData("Array"))
            dialog._accept()
            return dialog.result()

        page.thresholds.setCurrentCell(0, 0)
        with patch.object(ThresholdDialog, "exec", edit):
            page._edit_threshold()
        self.assertEqual(page.state["thresholds"][0]["region_type"], "Array")
        self.assertEqual(page.state["expansion_order"], ["R2", "R3", "R1"])
        page._add_threshold()
        self.assertEqual(page.state["expansion_order"], ["R2", "R3", "R4", "R1"])
        page._delete_threshold()
        self.assertEqual(page.state["expansion_order"], ["R2", "R3", "R1"])
        self.assertEqual([g["name"] for g in page.state["groups"]], ["A", "B"])

    def test_shared_edges_use_region_priority_and_leave_external_edges_uninspected(self):
        state = dict(self.state, coordinate_space="wafer", border=dict(x=10, y=10))
        state["groups"].reverse()
        # The first region owns its right edge inside the second region's usable area.
        for default, expected in ((True, "A"), (False, "B")):
            state.update(always_use_default_expansion_order=default, expansion_order=["R2", "R1"])
            test = dict(care_areas=state)
            defects = [dict(x=2*u-1, y=0) for u in (.105, .595, .795)]
            kept, _ = apply_sample_plans(defects, [test])
            assigned, _ = apply_sensitivity_settings(kept, [test])
            self.assertEqual([d["care_area_group"] for d in assigned], [expected])
            # Use a rectangular die for the area check to avoid wafer-edge clipping.
            rows = list(coverage_rows(generate_rtcm(dict(state, coordinate_space="die"))))
            self.assertEqual(rows[0]["name"], "B")
            shared = (290**2 - 280**2) * (1 if default else -1)
            self.assertAlmostEqual(rows[0]["inspected_um2"], 480**2 - shared)
            self.assertAlmostEqual(rows[1]["inspected_um2"], 480**2 - 280**2 + shared)
        state["thresholds"][1]["region_type"] = "Array"
        self.assertEqual(threshold_expansion_order(state), ["R1", "R3", "R2"])
        self.assertEqual(list(coverage_rows(generate_rtcm(mask_inputs(state)))),
                         list(coverage_rows(generate_rtcm(state))))
        assigned, _ = apply_sensitivity_settings([dict(x=.19, y=0)], [test])
        self.assertEqual(assigned[0]["care_area_group"], "A")

    def test_exclusions_expand_before_logic_and_array_without_editing_the_recipe(self):
        state = dict(self.state, coordinate_space="wafer", border=dict(x=10, y=20))
        state["groups"].append(dict(name="Skip", threshold="Do Not Inspect", areas=[[.4, .4, .1, .1]]))
        state["thresholds"][0]["region_type"] = "Array"
        test = dict(care_areas=state)
        drawn = care_rectangles(test)
        self.assertTrue(inside_care_area(.395, .45, drawn))
        points = [(.395, .45), (.505, .45), (.45, .385), (.45, .515), (.385, .45), (.45, .525)]
        defects = [dict(id=i, x=2*u-1, y=1-2*v) for i, (u, v) in enumerate(points)]
        kept, _ = apply_sample_plans(defects, [test])
        self.assertEqual([d["id"] for d in kept], [4, 5])
        self.assertEqual(care_rectangles(test), drawn)

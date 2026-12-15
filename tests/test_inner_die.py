from copy import deepcopy
import math
import unittest
from unittest.mock import patch

from puma_ui.modules.die_grid import InspectionGrid
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.sample_plan import SamplePlanDialog
from puma_ui.modules.results_review.dialogs import WaferDefectMap
from puma_ui.modules.results_review.models import export_klarf_text, import_klarf_text
from puma_ui.modules.run_control.models import (
    apply_sample_plans, generate_inspection_result, validate_run_setup,
)
from puma_ui.modules.run_control.setup_view import SetupRunWaferCanvas
from puma_ui.modules.wafer_map.dialog import SpecifyInnerDieValuesDialog, WaferMapSetupDialog
from puma_ui.qt_compat import QApplication, QDialog


class InnerDieTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.layout = dict(die_pattern_defined=True, die_pitch_width=30000, die_pitch_height=37500,
                           inner_die_defined=True, inner_die_columns=3, inner_die_rows=2,
                           allow_partial_die=True)
        self.plan = dict(inspection_type="Inner Die", edge_exclusion_enabled=True,
                         edge_exclusion_method="As % of radius", edge_exclusion_value=3)
        self.test = {"name": "Test 1", "sample_plan": self.plan}
        self.recipe = {"wafer_map": self.layout, "tests": [self.test]}

    def test_define_inner_die_cancel_and_live_tests_page(self):
        wafer = WaferMapSetupDialog()
        wafer._apply_die_values("wafer_map", 30000, 37500)
        tests = TestsSetupDialog([default_test(1)], wafer_context_provider=lambda: {
            "wafer_map": wafer.result_state()
        })

        def choose(dialog):
            dialog.rows.setValue(2)
            dialog.columns.setValue(3)
            return QDialog.Accepted

        with patch.object(SpecifyInnerDieValuesDialog, "exec", choose):
            wafer.menu_buttons["Define Inner Die"].click()
        saved = wafer.result_state()
        self.assertEqual((saved["inner_die_rows"], saved["inner_die_columns"]), (2, 3))
        with patch.object(SpecifyInnerDieValuesDialog, "exec", return_value=QDialog.Rejected):
            wafer.menu_buttons["Define Inner Die"].click()
        self.assertEqual(saved, wafer.result_state())
        tests._sample_plan()
        editor = tests.sample_plan_page
        self.assertFalse(editor.isWindow())
        self.assertTrue(editor.inspection_type_buttons["Inner Die"].isChecked())
        self.assertTrue(editor.partial_boundary.isEnabled())
        self.assertEqual(editor.partial_boundary.value(), 0)
        editor.reject()
        self.assertEqual(tests.tests[0]["sample_plan"]["inspection_type"], "Full Die")
        tests._sample_plan()
        editor = tests.sample_plan_page
        editor.edge_enabled.click()
        editor.edge_percent.setValue(3)
        self.assertEqual(editor.edge_value.value(), 4500)
        editor.mode_buttons[1].click()
        editor.command_buttons["Edge Die"].click()
        editor.apply_edge_button.click()
        self.assertIn("Complete Inner Dies 316", editor.status.text())
        editor._finish()
        self.assertIsNone(tests.sample_plan_page)
        plan = tests.tests[0]["sample_plan"]
        self.assertEqual(plan["inspection_type"], "Inner Die")
        self.assertEqual(plan["overrides"]["4,1"], "Secondary Threshold")
        self.assertNotIn("0,0", plan["overrides"])

    def test_explicit_mode_and_boundaries_survive_reopening(self):
        editor = SamplePlanDialog(wafer_map=self.layout)
        editor.partial_boundary.setValue(8000)
        editor.inspection_type_buttons["Partial Die"].click()
        self.assertEqual(editor.partial_boundary.value(), 3000)
        editor._finish()
        reopened = SamplePlanDialog(editor.result_state, wafer_map=self.layout)
        self.assertTrue(reopened.grid.partial)
        reopened.inspection_type_buttons["Inner Die"].click()
        self.assertEqual(reopened.partial_boundary.value(), 8000)
        self.assertEqual(reopened.grid.inspection_radius, 142000)
        disabled = SamplePlanDialog(self.plan, wafer_map={"inner_die_defined": False})
        self.assertFalse(disabled.inspection_type_buttons["Inner Die"].isEnabled())
        self.assertEqual(disabled.state["inspection_type"], "Full Die")

    def test_same_parent_same_care_area_only_complete_child_reports(self):
        self.test["care_areas"] = {"groups": [{"areas": [[.5, .5, .5, .5]]}]}
        defects = [{"id": i, "x": x, "y": .05} for i, x in enumerate([.86, .92, .95, .98])]
        inner, report = apply_sample_plans(deepcopy(defects), [self.test], self.layout)
        self.assertEqual([d["x"] for d in inner], [.92])
        self.assertEqual(report["Test 1"]["do_not_inspect"], 3)
        self.assertEqual((inner[0]["die_x"], inner[0]["die_y"]), (4, 1))
        self.assertEqual((inner[0]["inner_die_x"], inner[0]["inner_die_y"]), (13, 2))
        self.plan["inspection_type"] = "Partial Die"
        partial, _ = apply_sample_plans(deepcopy(defects), [self.test], self.layout)
        self.assertEqual([d["x"] for d in partial], [.92, .95])
        self.plan["inspection_type"] = "Inner Die"
        self.layout["invalid_die"] = [[9, 3]]
        self.assertFalse(apply_sample_plans(defects, [self.test], self.layout)[0])

    def test_chord_selection_matches_four_corners_with_offset_origin(self):
        self.layout.update(origin_die=[4, 3], die_corner_stage=[-31000, -38000])
        grid = InspectionGrid(self.plan, self.layout)
        for col in range(grid.columns):
            for row in range(grid.rows):
                x, y = grid.corner(col, row)
                expected = 0
                for j in range(2):
                    for i in range(3):
                        complete = all(math.hypot(x + a*10000, y + b*18750) <= 145500
                                       for a in (i, i+1) for b in (j, j+1))
                        expected += complete
                        self.assertEqual(i in grid.inner_span(col, row, j), complete)
                self.assertEqual(grid.inner_count(col, row), expected)
                self.assertEqual(grid.eligible(col, row), expected > 0)
                self.assertAlmostEqual(grid.area_um2(col, row), expected * 10000 * 18750)

    def test_run_review_scan_and_klarf_round_trip(self):
        self.layout["klarf_die_basis"] = "Inner Die"
        result = generate_inspection_result(self.recipe, {"lot_id": "Lot1", "wafer_id": "W01"})
        self.assertEqual(result["inspected_die_count"], 64)
        self.assertAlmostEqual(float(result["area"]), 316 * 10000 * 18750 / 1e8)
        self.assertTrue(result["defects"])
        self.layout["inner_die_rows"] = 5
        view = WaferDefectMap()
        view.set_inspection_geometry(result["inspection_geometry"])
        view.set_defects(result["defects"])
        grid = view.inspection_layers["Test 1"][0]
        self.assertEqual(grid.inner_rows, 2)
        self.assertFalse(view.grab().isNull())
        scan = SetupRunWaferCanvas()
        scan.set_sample_plan(dict(self.plan, _wafer_map=result["inspection_geometry"]["layout"]))
        scan.set_scan(31, [(.92, .05), (.95, .05)])
        self.assertEqual(scan.scan_marker_points(), [(.92, .05)])
        before = deepcopy(result["defects"])
        exported = export_klarf_text(result)
        self.assertIn("DiePitch 10000 18750;", exported)
        restored = import_klarf_text(exported)["defects"]
        self.assertEqual(len(restored), len(before))
        for source, item in zip(before, restored):
            self.assertEqual(item["die_x"], source["inner_die_x"])
            self.assertEqual(item["die_y"], source["inner_die_y"])
            self.assertAlmostEqual(item["x"], source["x"])
            self.assertAlmostEqual(item["y"], source["y"])
        self.assertEqual(before, result["defects"])
        result["inspection_geometry"]["layout"]["klarf_die_basis"] = "Recipe Die"
        restored = import_klarf_text(export_klarf_text(result))["defects"]
        self.assertEqual([(d["die_x"], d["die_y"]) for d in restored],
                         [(d["die_x"], d["die_y"]) for d in before])

    def test_exact_child_boundary_uses_the_same_cell_for_detection_and_export(self):
        grid = InspectionGrid(self.plan, self.layout)
        # The child starting at 140000 um straddles the exclusion circle.
        self.assertIsNotNone(grid.locate(139999.99 / 150000, .05))
        self.assertIsNone(grid.locate(140000 / 150000, .05))
        self.layout["klarf_die_basis"] = "Inner Die"
        result = {"wafer_map": self.layout, "defects": [
            {"id": 1, "test": "Test 1", "x": 10000 / 150000, "y": .05}
        ]}
        item = import_klarf_text(export_klarf_text(result))["defects"][0]
        self.assertEqual(item["die_x"], 1)
        self.assertEqual(item["xrel"], 0)

    def test_missing_inner_definition_blocks_run(self):
        self.layout["inner_die_defined"] = False
        errors = validate_run_setup({"lot_id": "L", "selected_tests": ["Test 1"]}, self.recipe)
        self.assertTrue(any("Inner Die" in e for e in errors))
        kept, _ = apply_sample_plans([{"x": 0, "y": 0}], [self.test], self.layout)
        self.assertFalse(kept)

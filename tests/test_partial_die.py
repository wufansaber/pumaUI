import math
import unittest
from copy import deepcopy
from unittest.mock import patch

from puma_ui.modules.die_grid import InspectionGrid, care_rectangles, die_coverage
from puma_ui.modules.inspection_tests.sample_plan import (
    SamplePlanDialog, default_sample_plan, inspectable_die_count,
)
from puma_ui.modules.results_review.dialogs import WaferDefectMap
from puma_ui.modules.run_control.models import (
    apply_sample_plans, generate_inspection_result, validate_run_setup,
)
from puma_ui.modules.run_control.setup_view import SetupRunWaferCanvas
from puma_ui.modules.wafer_map.dialog import WaferMapSetupDialog
from puma_ui.qt_compat import QApplication, QDialog, QMessageBox


class PartialDieTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.layout = dict(die_pitch_width=30000, die_pitch_height=37500, allow_partial_die=True)
        self.plan = dict(default_sample_plan(), inspection_type="Partial Die")
        self.test = {"name": "T", "sample_plan": self.plan}
        self.recipe = {"wafer_map": self.layout, "tests": [self.test]}

    def test_map_permission_distance_and_cancel(self):
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 30000, 37500)
        page._open_edit_map()
        editor = page.edit_map_page
        editor.allow_partial.setChecked(False)
        editor.edge_enabled.setChecked(True)
        editor.edge_percent.setChecked(True)
        editor.edge_percent_value.setValue(4)
        editor.apply_edge.click()
        editor._finish()
        saved = page.result_state()
        self.assertEqual(saved["edge_distance_um"], 6000)
        page = WaferMapSetupDialog(state=saved)
        page._open_edit_map()
        self.assertTrue(page.edit_map_page.edge_enabled.isChecked())
        self.assertEqual(page.edit_map_page.canvas.edge_radius, 144000)
        page.edit_map_page.allow_partial.click()
        page.edit_map_page.reject()
        self.assertFalse(page.allow_partial_die)
        dialog = SamplePlanDialog(wafer_map=page.result_state())
        self.assertFalse(dialog.inspection_type_buttons["Partial Die"].isEnabled())
        self.assertEqual(dialog.edge_value.value(), 6000)
        self.assertEqual(dialog.edge_percent.value(), 4)
        self.recipe["wafer_map"] = saved
        errors = validate_run_setup({"lot_id": "L", "selected_tests": ["T"]}, self.recipe)
        self.assertTrue(any("Allow Partial Die" in e for e in errors))

    def test_manual_boundary_limits_and_non_300_mm_conversion(self):
        original = deepcopy(self.plan)
        dialog = SamplePlanDialog(self.plan, wafer_map=self.layout)
        for value in (0, 20000, 90000, 148499):
            dialog.partial_boundary.setValue(value)
            self.assertEqual(dialog.state["partial_die_edge_exclusion_um"], value)
        with patch.object(QMessageBox, "critical") as error:
            for invalid in (148500, 1485000, -1):
                dialog.partial_boundary.setValue(invalid)
                self.assertEqual(dialog.partial_boundary.value(), 148499)
                self.assertIn("0 to below 148500", error.call_args.args[2])
            self.assertEqual(error.call_count, 3)
        dialog.reject()
        self.assertIsNone(dialog.result_state)
        self.assertEqual(self.plan, original)
        dialog = SamplePlanDialog(self.plan, wafer_map=dict(self.layout, diameter_um=200000))
        dialog.edge_enabled.click()
        dialog.edge_percent.setValue(4.5)
        self.assertEqual(dialog.edge_value.value(), 4500)
        dialog.edge_value.setValue(5500)
        self.assertEqual(dialog.edge_percent.value(), 5.5)

    def test_apply_edge_preserves_intersecting_cells_and_finish(self):
        dialog = SamplePlanDialog(wafer_map=self.layout)
        dialog.inspection_type_buttons["Partial Die"].click()
        dialog.edge_enabled.click()
        dialog.edge_percent.setValue(3)
        self.assertEqual(dialog.edge_value.value(), 4500)
        dialog.mode_buttons[1].click()
        self.assertTrue(dialog.inspection_type_buttons["Partial Die"].isChecked())
        self.assertTrue(dialog.mode_buttons[1].isChecked())
        dialog.command_buttons["Edge Die"].click()
        dialog.apply_edge_button.click()
        self.assertEqual(dialog.grid.mode(9, 3), "Secondary Threshold")
        self.assertEqual(dialog.grid.mode(5, 4), "Primary Threshold")
        dialog.undo_button.click()
        self.assertEqual(dialog.grid.mode(9, 3), "Primary Threshold")
        dialog.redo_button.click()
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        reopened = SamplePlanDialog(dialog.result_state, wafer_map=self.layout)
        self.assertEqual(reopened.grid.inspection_radius, 145500)
        self.assertEqual(reopened.state["selected_count"], 76)
        self.assertEqual(reopened.edge_percent.value(), 3)

    def test_clipped_area_tangency_invalid_die_and_offset(self):
        self.plan["partial_die_edge_exclusion_um"] = 30000
        grid = InspectionGrid(self.plan, self.layout)
        self.assertFalse(grid.eligible(9, 3))  # Touches the circle at one point.
        area = sum(grid.area_um2(*cell) for cell in grid.cells())
        self.assertAlmostEqual(area / 1e8, math.pi * 12**2)
        self.layout.update(origin_die=[4, 3], die_corner_stage=[-29000, -37000], invalid_die=[[4, 3]])
        grid = InspectionGrid(self.plan, self.layout)
        self.assertIsNone(grid.locate(0, 0))
        self.assertEqual(grid.locate(.02, .3)[:2], (5, 2))
        self.assertEqual(grid.key(5, 2), "1,1")

    def test_patterned_care_and_dont_care_apply_to_full_and_partial_die(self):
        self.test["care_areas"] = {"groups": [
            {"kind": "CA", "areas": [[.125, 0, .625, 1], [.5, 0, .375, 1], [.25, 0, .125, 1, "DCA"]]},
            {"kind": "DCA", "areas": [[.625, 0, .125, 1]]},
            {"kind": "DCA", "enabled": False, "areas": [[0, 0, 1, 1]]},
        ]}
        self.assertAlmostEqual(die_coverage(*care_rectangles(self.test)), .50)
        grid = InspectionGrid(self.plan, self.layout)
        left, top = grid.corner(5, 4)
        for mode in ("Full Die", "Partial Die"):
            self.plan["inspection_type"] = mode
            defects = [{"id": i, "test": "T", "x": (left + grid.width*u) / grid.radius,
                        "y": -(top + grid.height*.5) / grid.radius}
                       for i, u in enumerate([0, .125, .25, .375, .625, .75, .875])]
            kept, report = apply_sample_plans(defects, [self.test], self.layout)
            self.assertEqual([d["id"] for d in kept], [1, 3, 5])
            self.assertEqual(report["T"]["do_not_inspect"], 4)

    def test_care_area_and_boundary_filter_points_in_same_die(self):
        self.test["care_areas"] = {"groups": [
            {"areas": [[.1, 0, .9, 1]]},
            {"threshold": "Do Not Inspect", "areas": [[.4, 0, .1, 1]]},
        ]}
        self.plan["overrides"] = {"4,1": "Secondary Threshold"}
        defects = [{"id": i, "test": "T", "x": x, "y": .05}
                   for i, x in enumerate([.81, .89, .94, .99])]
        kept, report = apply_sample_plans(deepcopy(defects), [self.test], self.layout)
        self.assertEqual([d["x"] for d in kept], [.94])
        self.assertTrue(kept[0]["partial_die"])
        self.assertEqual(kept[0]["threshold_mode"], "Secondary")
        self.assertEqual(report["T"]["do_not_inspect"], 3)
        self.plan["inspection_type"] = "Full Die"
        self.assertFalse(apply_sample_plans(defects, [self.test], self.layout)[0])

    def test_run_summary_review_and_scan_use_same_boundary(self):
        self.plan.update(edge_exclusion_enabled=True, edge_exclusion_method="As % of radius",
                         edge_exclusion_value=3)
        self.test["care_areas"] = {"groups": [{"areas": [[.1, .1, .8, .8]]}]}
        result = generate_inspection_result(self.recipe, {})
        self.assertEqual(result["inspected_die_count"], inspectable_die_count(self.plan, self.layout))
        self.assertAlmostEqual(float(result["area"]), math.pi * 14.55**2, places=3)
        self.assertTrue(any(d.get("partial_die") for d in result["defects"]))
        self.assertTrue(all(math.hypot(d["x"], d["y"]) <= .97 for d in result["defects"]))
        canvas = SetupRunWaferCanvas()
        canvas.set_sample_plan(dict(self.plan, _wafer_map=self.layout))
        canvas.set_scan(31, [(.95, .02), (.98, .02)])
        self.assertEqual(canvas.scan_marker_points(), [(.95, .02)])
        self.plan["edge_exclusion_value"] = 20
        view = WaferDefectMap()
        view.set_inspection_geometry(result["inspection_geometry"])
        view.show_care_areas = True
        view.show_marker = False
        view.resize(528, 528)
        image = view.grab().toImage()
        self.assertEqual(image.pixelColor(502, 244).name(), "#838200")
        self.assertEqual(image.pixelColor(509, 244).name(), "#f4f4f1")

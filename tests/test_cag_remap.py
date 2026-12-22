from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from puma_ui.qt_compat import QApplication
from puma_ui.recipe_store import RecipeStore
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog
from puma_ui.modules.results_review.models import (
    default_filter_analysis_state, execute_filter_analysis, export_klarf_text,
    filter_defects, import_klarf_text, result_matches_recipe,
)
from puma_ui.modules.run_control.models import default_run_setup, generate_inspection_result
from puma_ui.modules.wafer_post_processing.dialog import WaferPostProcessingDialog, validate_wpp


class CagRemapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.xml"
        self.path.write_text("<Config><ENABLE_CAGID_TO_TESTID_MAPPING>1</ENABLE_CAGID_TO_TESTID_MAPPING></Config>")
        self.assignment = {"name": "CAG Code Assignment", "enabled": True, "parameters": {}}
        self.limits = {"name": "Defect Limits", "enabled": True,
                       "parameters": {"remap_cag_to_test_id": True}}
        self.groups = [
            {"name": name, "cag_code": code, "areas": [[i / 5, 0, 0.2, 1]]}
            for i, (name, code) in enumerate([
                ("A SRAM-1", 1), ("A SRAM-2", 1), ("B SRAM-1", 2), ("B Logic", 2), ("C SRAM-5", 3),
            ])
        ]
        self.recipe = {
            "id": "cag", "inspection": "Devices", "_config_path": str(self.path),
            "tests": [{"name": "Scan", "mode": "Random", "care_areas": {"groups": self.groups}}],
            "wafer_post_processing": {"operations": [self.limits, self.assignment]},
        }
        self.setup = dict(default_run_setup(self.recipe), lot_id="CAG1")

    def test_grid_allows_shared_codes_and_rejects_out_of_range(self):
        dialog = CareAreasDialog({"groups": self.groups})
        self.addCleanup(dialog.deleteLater)
        for row in (0, 1):
            cell = dialog.groups.item(row, 4)
            cell.setText("32000")
            cell.setText("32001")
            self.assertEqual(cell.text(), "32000")
            self.assertEqual(dialog.state["groups"][row]["cag_code"], 32000)

    def test_one_scan_three_device_ids_and_equal_areas(self):
        original = deepcopy(self.recipe)
        result = generate_inspection_result(self.recipe, self.setup)
        self.assertEqual(self.recipe, original)
        self.assertEqual(result["selected_tests"], ["Test 1", "Test 2", "Test 3"])
        self.assertEqual(len(result["scans"]), 1)
        self.assertEqual(result["scans"][0]["reported_count"], result["defect_count"])
        self.assertTrue(all(result["test_defects"]))
        self.assertEqual(sum(result["test_defects"]), result["defect_count"])
        self.assertEqual(result["test_areas"], [float(result["area"]) / 3] * 3)
        self.assertNotIn("_config_path", result["recipe"])
        tests = result["recipe"]["tests"]
        self.assertEqual([t["test_id"] for t in tests], [1, 2, 3])
        self.assertEqual([len(t["care_areas"]["groups"]) for t in tests], [2, 2, 1])
        for d in result["defects"]:
            self.assertEqual(d["source_test"], "Scan")
            self.assertEqual(d["test_id"], d["cag_code"])
            self.assertEqual(d["test"], f"Test {d['cag_code']}")
        self.limits["parameters"]["remap_cag_to_test_id"] = False
        before = generate_inspection_result(self.recipe, self.setup)
        for field in ("area", "density", "defective_die", "defect_count", "scans"):
            self.assertEqual(result[field], before[field])

    def test_must_be_enabled_before_inspection(self):
        def unchanged(**kwargs):
            result = generate_inspection_result(self.recipe, self.setup, **kwargs)
            self.assertEqual(result["selected_tests"], ["Scan"])
            self.assertTrue(all("test_id" not in d for d in result["defects"]))

        unchanged(status="Running")
        for operation in (self.assignment, self.limits):
            operation["enabled"] = False
            unchanged()
            operation["enabled"] = True
        self.limits["parameters"]["remap_cag_to_test_id"] = False
        unchanged()
        self.limits["parameters"]["remap_cag_to_test_id"] = True
        self.path.unlink()
        unchanged()
        self.recipe["_inspection_config"] = {"config_xml": {"ENABLE_CAGID_TO_TESTID_MAPPING": 1}}
        self.path.write_text("<ENABLE_CAGID_TO_TESTID_MAPPING>0</ENABLE_CAGID_TO_TESTID_MAPPING>")
        unchanged()

    def test_sparse_codes_zero_hits_and_exclusions(self):
        self.groups[-1]["cag_code"] = 43
        self.assignment["parameters"]["cag_name_code_map"] = "B Logic: 7; B SRAM-1: 7"
        for code, props in [(22, {}), (23, {"enabled": False}), (24, {"kind": "DCA"})]:
            self.groups.append(dict(name=str(code), cag_code=code, areas=[[0, 0, .01, .01]], **props))
        result = generate_inspection_result(self.recipe, self.setup)
        self.assertEqual(result["test_names"], ["Test 1", "Test 7", "Test 22", "Test 43"])
        self.assertEqual(result["test_defects"][2], 0)
        self.assertEqual(len(set(result["test_areas"])), 1)
        self.assertAlmostEqual(sum(result["test_areas"]), float(result["area"]))

    def test_review_reassignment_does_not_change_saved_or_exported_ids(self):
        store = RecipeStore(self.path.with_name("recipes.json"))
        result = store.save_result(generate_inspection_result(self.recipe, self.setup))
        loaded = store.get_result(result["id"])
        self.assertTrue(result_matches_recipe(loaded, self.recipe))
        self.assertTrue(result_matches_recipe(loaded, loaded["recipe"]))
        self.assertEqual(loaded["recipe"], result["recipe"])
        self.assertEqual(len(filter_defects(loaded, {"tests": ["Test 2"]})), result["test_defects"][1])
        state = default_filter_analysis_state()
        next(op for op in state["operations"] if op["name"] == self.assignment["name"])["enabled"] = True
        self.assignment["parameters"]["cag_name_code_map"] = "B Logic: 99"
        state["analysis"] = self.recipe["wafer_post_processing"]
        reviewed, _ = execute_filter_analysis(loaded, state)
        self.assertTrue(any(d["cag_code"] == 99 for d in reviewed["defects"]))
        self.assertEqual(len(filter_defects(reviewed, {"advanced_expression": "Test ID = 2"})),
                         result["test_defects"][1])
        self.assignment["parameters"]["cag_name_code_map"] = ""
        restored, _ = execute_filter_analysis(reviewed, state)
        self.assertTrue(all(d["test_id"] == d["cag_code"] for d in restored["defects"]))
        self.assertEqual(export_klarf_text(reviewed), export_klarf_text(loaded))
        imported = import_klarf_text(export_klarf_text(reviewed))
        self.assertEqual([int(d["test"]) for d in imported["defects"]],
                         [d["test_id"] for d in result["defects"]])

    def test_wpp_uses_grid_codes_and_gates_run_only_checkbox(self):
        wpp = self.recipe["wafer_post_processing"]
        self.assertEqual(validate_wpp(wpp, 1), [])
        self.assignment["enabled"] = False
        self.assertTrue(any("CAG Code Assignment" in msg for msg in validate_wpp(wpp, 1)))
        for flag in (True, False, None):
            dialog = WaferPostProcessingDialog(test_count=1, cag_mapping_enabled=flag)
            self.addCleanup(dialog.deleteLater)
            ops = dialog.state["operations"]
            limits = next(op for op in ops if op["name"] == "Defect Limits")
            dialog._show_operation(ops.index(limits))
            box = dialog.property_controls["remap_cag_to_test_id"]
            self.assertEqual(box.isEnabled(), bool(flag))
            box.click()
            self.assertEqual(limits["enabled"], bool(flag))

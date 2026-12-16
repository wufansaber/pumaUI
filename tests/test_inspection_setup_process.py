"""Chapter 4 setup, from an empty test matrix through recipe reloading."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.die_grid import wafer_coverage, wafer_layers_coverage
from puma_ui.modules.inspection_tests.dialog import (
    CareAreasDialog, LightTrainingDialog, TestsSetupDialog, default_test, validate_test,
)
from puma_ui.modules.recipe_lifecycle.dialogs import (
    InsertComponentDialog, OpenRecipeComponentDialog,
)
from puma_ui.modules.run_control.dialogs import RunStatusDialog
from puma_ui.modules.run_control.models import (
    apply_sample_plans, default_run_setup, generate_inspection_result, job_execution_plan, validate_run_setup,
)
from puma_ui.qt_compat import QApplication, QCheckBox, QDialog, QMessageBox, Qt
from puma_ui.recipe_store import RecipeStore
from manual_ui_helpers import QTest


class InspectionSetupProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "recipes.json"
        self.store = RecipeStore(self.path)
        warn = patch.object(QMessageBox, "warning", side_effect=AssertionError)
        warn.start()
        self.addCleanup(warn.stop)

    def complete_test(self, page):
        def entire(dialog):
            dialog._entire_die()
            self.assertFalse(dialog.canvas.grab().isNull())
            dialog._finish(False)
            return dialog.result()

        def train(dialog):
            dialog._auto_light()
            dialog._complete_training_step()
            dialog._end()
            return dialog.result()

        page._add_test()
        with patch.object(CareAreasDialog, "exec", entire):
            page._care_areas()
        with patch.object(LightTrainingDialog, "exec", train):
            page._light_training()
        page._sample_plan()
        self.assertIs(page.pages.currentWidget(), page.sample_plan_page)
        page.sample_plan_page._finish()
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        page._finish()
        test = page.result_tests[0]
        self.assertEqual(test["validation_errors"], [])
        self.assertEqual(test["status"], "Valid")
        return test

    def test_blank_setup_uses_wafer_diameter_without_fake_alignment(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        recipe = self.store.new_recipe()
        recipe.update(inspection="Blank200", wafer_properties={"type": "Blank", "diameter": "200 mm"})
        window._set_current_recipe(recipe)
        window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=False)
        page = TestsSetupDialog(wafer_type="Blank", wafer_context_provider=window._test_development_context)
        self.addCleanup(page.deleteLater)
        test = self.complete_test(page)
        self.assertFalse(page.wafer_aligned)
        self.assertTrue(page.retrain_button.isEnabled())
        self.assertEqual(test["care_areas"]["die_size_um"], [200000, 200000])
        self.assertEqual(test["care_areas"]["groups"][0]["name"], "Entire Wafer")
        self.assertEqual(page._test_info_value(test, "care_area_cm2"), "314.1593")
        window._apply_tests_setup(page)
        self.assertTrue(window._run_setup_ready)
        saved = self.store.save_recipe(window.current_recipe)
        restored = RecipeStore(self.path).get_recipe(saved["id"])
        self.assertEqual(restored["status"], "Valid")
        self.assertEqual(validate_test(restored["tests"][0]), [])

    def test_random_retains_die_coordinates_and_conditional_fourier(self):
        page = TestsSetupDialog(wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(page.deleteLater)
        test = self.complete_test(page)
        self.assertEqual(test["mode"], "Random")
        self.assertEqual(test["care_areas"]["coordinate_space"], "die")
        test["channels"][0].update(enabled=True, use_fourier_filter=True)
        self.assertTrue(any("Fourier" in message for message in validate_test(test)))
        test["segmentation"]["regions"] = {"R1": {"channels": [{"type": "Off", "breaks": [1]}]}}
        self.assertTrue(any("R1" in message for message in validate_test(test)))

    def test_blank_requires_neither_die_setup_nor_explicit_care_or_plan(self):
        page = TestsSetupDialog(wafer_type="Blank", die_size_um=(200000, 200000))
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.matrix.cellWidget(0, 1).currentText(), "No Test")
        self.assertFalse(page.matrix.cellWidget(1, 1).isEnabled())
        self.assertFalse(page.channel_table.isEnabled())
        page.matrix.cellWidget(0, 1).setCurrentText("Test")
        page.tests[0].pop("sample_plan")

        def train(dialog):
            dialog._auto_light()
            dialog._complete_training_step()
            dialog._end()
            return dialog.result()

        with patch.object(LightTrainingDialog, "exec", train):
            page._light_training()
        page._finish()
        test = page.result_tests[0]
        self.assertEqual(test["validation_errors"], [])
        self.assertFalse(test["care_areas"]["groups"])
        recipe = dict(self.store.new_recipe(), wafer_properties={"type": "Blank"},
                      wafer_map={"die_corner_adjustment_required": True, "die_pitch_width": 1},
                      alignment={"mode": "DF", "pixel_size": "SL815"}, tests=[test])
        setup = dict(default_run_setup(recipe), lot_id="Blank")
        self.assertEqual(validate_run_setup(setup, recipe), [])
        run = generate_inspection_result(recipe, setup)
        self.assertGreater(run["defect_count"], 0)
        self.assertEqual(run["inspected_die_count"], 0)
        self.assertAlmostEqual(float(run["area"]), math.pi * 225, places=4)
        self.assertEqual(run["scans"][0]["candidate_count"], run["defect_count"])

    def test_parameter_clicks_select_slot_and_ignore_disabled_cells(self):
        page = TestsSetupDialog([default_test(1), dict(default_test(2), name="OS Created"),
                                 dict(default_test(3), mode="No Test")])
        self.addCleanup(page.deleteLater)
        page.show()
        self.app.processEvents()
        for row, col in ((2, 2), (5, 1), (7, 2)):
            editor = page.matrix.cellWidget(row, col)
            QTest.mouseClick(editor.findChild(QCheckBox) or editor, Qt.LeftButton)
            self.assertEqual(page.current_test, col - 1)
            self.assertEqual(page.matrix.currentRow(), row)
            self.assertEqual(page.matrix.currentColumn(), col)
            self.assertEqual(page.matrix.horizontalHeader().selected_section, col)
        self.assertTrue(page.current_label.text().endswith("Test 2"))
        self.assertEqual(page.matrix.horizontalHeaderItem(2).text(), "Test 2")
        self.assertEqual(page.matrix.cellWidget(2, 2).text(), "OS Created")
        self.assertFalse(page.matrix.cellWidget(2, 3).isEnabled())
        page._matrix_cell_clicked(2, 3)
        self.assertEqual(page.current_test, 1)
        page._select_test(2)
        page.defined_only.setChecked(True)
        self.assertEqual(page.current_test, 0)
        page.result_test.setCurrentIndex(1)
        self.assertEqual(page.current_test, 1)
        page.hide()

    def test_copy_rename_and_delete_preserve_other_slot_assignments(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        recipe = dict(self.store.new_recipe(), tests=[default_test(1), default_test(2)],
                      lot_plan={"assignments": {"1": ["Test 1"], "2": ["Test 2"]},
                                "repeat_counts": {"2:Test 2": 3}})
        window._set_current_recipe(recipe)
        page = TestsSetupDialog(recipe["tests"])
        self.addCleanup(page.deleteLater)
        page.copy_current_test()
        page._select_test(1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.paste_current_test()
            page._set_value(1, "name", "Second")
            page._set_value(1, "coverage", 50)
            self.assertEqual(page.tests[0]["sample_plan"]["coverage"], 100)
            page._select_test(0)
            page._delete_test()
        page._finish()
        window._apply_tests_setup(page)
        saved = window.current_recipe
        self.assertEqual(saved["lot_plan"]["repeat_counts"], {"2:Second": 3})
        job = {"recipe_id": saved["id"], "slots": [1, 2]}
        self.assertEqual([(p["slot"], p["selected_tests"]) for p in job_execution_plan(job, [saved])],
                         [(2, ["Second"])])

    def test_each_test_scans_independently_with_live_plan_and_counts(self):
        first = default_test(1)
        second = default_test(2, orientation="Up (0 deg.)")
        second["sample_plan"]["coverage"] = 50
        recipe = dict(self.store.new_recipe(), tests=[first, second])
        setup = dict(default_run_setup(recipe), lot_id="Multi", wafer_id="W01")
        both = generate_inspection_result(recipe, setup)
        self.assertEqual([scan["test"] for scan in both["scans"]], ["Test 1", "Test 2"])
        self.assertEqual(both["scans"][1]["orientation"], "Up (0 deg.)")
        for scan in both["scans"]:
            name = scan["test"]
            single = generate_inspection_result(recipe, dict(setup, selected_tests=[name]))
            self.assertEqual([(d["x"], d["y"]) for d in single["defects"]],
                             [(d["x"], d["y"]) for d in both["defects"] if d["test"] == name])
        self.assertEqual(len({d["id"] for d in both["defects"]}), both["defect_count"])
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        dialog = RunStatusDialog(recipe, setup, auto_start=False)
        self.addCleanup(dialog.deleteLater)
        window.active_run_dialog = dialog
        dialog.progress_value = 55
        a = window._setup_run_live_summary(recipe)
        self.assertEqual(a["test_defects"][1], 0)
        dialog.progress_value = 58
        b = window._setup_run_live_summary(recipe)
        self.assertLess(b["scan_swath"], a["scan_swath"])
        self.assertEqual(b["scan_test"], "Test 2")
        self.assertEqual(b["test_defects"][0], both["scans"][0]["reported_count"])
        self.assertEqual(window._setup_run_sample_plan(recipe, b["scan_test"])["coverage"], 50)
        window.active_run_dialog = None

    def test_blank_rectangles_are_clipped_and_exclusions_apply_to_run(self):
        self.assertAlmostEqual(wafer_coverage([[0, 0, 1, 1], [0, 0, .5, .5]], [[.5, 0, .5, 1]]), math.pi / 8)
        full = [[0, 0, 1, 1]]
        right = [[.5, 0, .5, 1]]
        self.assertAlmostEqual(wafer_layers_coverage([(full, right), (right, [])]), math.pi / 4)
        test = default_test(1, "Blank")
        test["care_areas"].update(coordinate_space="wafer", groups=[
            {"kind": "CA", "areas": [[0, 0, 1, .5]]},
            {"kind": "DCA", "areas": [[0, 0, .5, 1]]},
        ])
        defects = [{"id": i, "x": x, "y": y} for i, (x, y) in enumerate(
            [(.1, .2), (-.1, .2), (.1, -.2), (.95, .95)]
        )]
        kept, _ = apply_sample_plans(defects, [test])
        self.assertEqual([d["id"] for d in kept], [0])

    def test_edge_light_box_is_inside_disk_and_care_changes_require_retraining(self):
        page = TestsSetupDialog([default_test(1, "Blank")], wafer_type="Blank")
        self.addCleanup(page.deleteLater)
        test = page.tests[0]
        care = dict(test["care_areas"], coordinate_space="wafer", die_size_um=page.die_size_um,
                    groups=[{"name": "Edge", "kind": "CA", "areas": [[.85, .85, .1, .1]]}])
        page._update_care_areas(test, care)
        light = LightTrainingDialog(care_areas=care, die_size_um=page.die_size_um)
        self.addCleanup(light.deleteLater)
        light._auto_light()
        self.assertTrue(light.state["trained"])
        x, y, w, h = light.state["noise_box"]
        self.assertLessEqual(math.hypot(x+w-.5, y+h-.5), .5)
        test.update(light_trained=True, light_training=light.state)
        care["groups"][0]["areas"] = [[.1, .1, .4, .4]]
        page._update_care_areas(test, care)
        self.assertFalse(test["light_trained"])
        self.assertFalse(test["light_training"]["trained"])

    def test_component_version_and_retraining_survive_reopen(self):
        source = dict(self.store.new_recipe(), inspection="Base")
        ca = {"groups": [{"kind": "CA", "areas": [[.1, .1, .3, .3]]}]}
        first = self.store.save_component_bundle("Layout", source, {"1-Care Area": ca})
        ca["groups"][0]["areas"][0][0] = .2
        second = self.store.save_component_bundle("Layout", source, {"1-Care Area": ca})
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["version"], 2)
        recipe = self.store.new_recipe()
        recipe.update(inspection="Target", test_setup_valid=True,
                      tests=[dict(default_test(1), light_trained=True)])
        browser = OpenRecipeComponentDialog(self.store, "1-Care Area", recipe)
        self.addCleanup(browser.deleteLater)
        browser.files.setCurrentRow(0)
        self.assertIn("Version: 2", browser.meta.text())
        dialog = InsertComponentDialog(self.store, recipe)
        self.addCleanup(dialog.deleteLater)
        dialog._add_test()
        row = next(i for i in range(dialog.table.rowCount()) if dialog.table.item(i, 0).text() == "1-Care Area")
        dialog.component_combos[row].setCurrentText("Layout")
        dialog._insert()
        saved = self.store.save_recipe(dialog.result_recipe)
        self.store.save_component_bundle("Layout", source, {"1-Care Area": {}})
        restored = RecipeStore(self.path).get_recipe(saved["id"])
        self.assertEqual(restored["component_versions"]["1-Care Area"]["version"], 2)
        self.assertEqual(restored["tests"][0]["care_areas"], ca)
        self.assertFalse(restored["test_setup_valid"])
        self.assertFalse(restored["tests"][0]["light_trained"])
        self.assertTrue(recipe["tests"][0]["light_trained"])

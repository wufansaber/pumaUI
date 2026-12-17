import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from puma_ui.machine_profile import SCAN_LINES, die_size_error, scan_reference
from puma_ui.modules.die_grid import InspectionGrid, edge_boundary_fraction
from puma_ui.modules.image_display.dialog import AdvancedOpticsDialog, ImageDisplayWindow
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test, validate_test
from puma_ui.modules.optics import PIXEL_SIZES, magnification
from puma_ui.modules.optics_files import OpticsFiles, default_inspection_optics_files
from puma_ui.modules.results_review.dialogs import OpticsSelectorDialog, ReviewWorkspace, default_review_optics_files
from puma_ui.modules.run_control.models import default_run_setup, generate_inspection_result, validate_run_setup
from puma_ui.modules.wafer_alignment.dialogs import (
    AlignmentMenuDialog, AlignmentParametersDialog, AutoSiteAlignmentParametersDialog, BFAlignmentParametersDialog,
    QualifyWithTestOpticsDialog,
)
from puma_ui.modules.wafer_map.dialog import EditMapDialog, WaferMapSetupDialog
from puma_ui.qt_compat import QApplication, QDialog, QWidget
from puma_ui.recipe_store import RecipeStore


def items(combo):
    return tuple(combo.itemText(i) for i in range(combo.count()))


class MachineProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_scan_line_menus_and_objectives(self):
        self.assertEqual(SCAN_LINES, ("sL915", "sL925", "sL930", "sL945", "sL990", "sL995"))
        for page in (AlignmentParametersDialog(), AutoSiteAlignmentParametersDialog(),
                     QualifyWithTestOpticsDialog(), AdvancedOpticsDialog(), OpticsSelectorDialog({})):
            self.assertEqual(items(page.pixel_size), SCAN_LINES)
        bf = BFAlignmentParametersDialog()
        self.assertEqual(items(bf.low_pixel), PIXEL_SIZES)
        self.assertEqual(items(bf.high_pixel), PIXEL_SIZES)
        self.assertEqual([magnification({"pixel_size": s}) for s in PIXEL_SIZES], [5, 10, 50, 100, 150])
        self.assertTrue(all(p["pixel_size"] in PIXEL_SIZES for p in default_review_optics_files().values()))

    def test_scan_line_change_updates_specs_training_and_saved_test(self):
        test = default_test(1)
        test.update(light_trained=True, fourier_trained=True)
        page = TestsSetupDialog([test])
        row = next(i for i, (_, field, _) in enumerate(page.PARAMETER_ROWS) if field == "pixel_size")
        pixel = page.matrix.cellWidget(row, 1)
        self.assertEqual(items(pixel), SCAN_LINES)
        pixel.setCurrentText("sL995")
        self.assertIn("11 WPH", pixel.toolTip())
        self.assertIn("NanoPoint", pixel.toolTip())
        page._set_value(0, "incidence_angle", "Normal")
        self.assertIn("80-120 nm", pixel.toolTip())
        self.assertNotIn("±2 px", pixel.toolTip())
        page._finish()
        saved = page.result_tests[0]
        self.assertFalse(saved["light_trained"])
        self.assertFalse(saved["fourier_trained"])
        self.assertEqual(saved["inspection_optics"]["pixel_size"], "sL995")

    def test_iris_channel_limits_and_training_invalidation_are_per_test(self):
        for pixel in SCAN_LINES:
            with self.subTest(pixel=pixel):
                test = default_test(1)
                test["inspection_optics"]["pixel_size"] = pixel
                test.update(light_trained=True, fourier_trained=True, status="Valid")
                test["light_training"]["trained"] = True
                test["fourier"].update(trained=True, analysis_valid=True)
                page = TestsSetupDialog([test, dict(test, name="Test 2")])
                self.addCleanup(page.deleteLater)
                first, other = page.tests
                for column in range(1, 4):
                    editor = page.channel_table.cellWidget(3, column)
                    self.assertEqual("CENTER" in items(editor), column == 3)
                editor.setCurrentText("OPEN")
                self.assertTrue(first["light_trained"])
                editor.setCurrentText("CENTER")
                self.assertEqual(first["channels"][2]["iris"], "CENTER")
                self.assertFalse(first["light_trained"] or first["light_training"]["trained"])
                self.assertFalse(first["fourier_trained"] or first["fourier"]["trained"])
                self.assertFalse(first["fourier"]["analysis_valid"])
                self.assertTrue(all(not c["use_fourier_filter"] for c in first["channels"]))
                self.assertTrue(other["light_trained"] and other["fourier_trained"])
                self.assertEqual(first["status"], "Incomplete")
                page._set_value(0, "incidence_angle", "Normal")
                self.assertEqual(first["channels"][2]["iris"], "OPEN")
                self.assertNotIn("CENTER", items(page.channel_table.cellWidget(3, 3)))

    def test_iris_follows_captured_test_in_review_and_optics_selector(self):
        test = default_test(1)
        for channel, value in zip(test["channels"], ["FWD", "BKWD", "CENTER"]):
            channel["iris"] = value
        recipe = {"tests": [test]}
        result = generate_inspection_result(recipe, {"lot_id": "IRIS", "selected_tests": ["Test 1"]})
        test["channels"][2]["iris"] = "OPEN"
        result["defects"][0]["marked"] = True
        review = ReviewWorkspace(result, current_recipe=recipe)
        self.addCleanup(review.deleteLater)
        self.assertIn("FWD / BKWD / CENTER", review.image_information.text())
        review._select_id(next(d["id"] for d in review.visible_defects if d["channel"] == 3))
        self.assertEqual(review.gallery_iris.text(), "Ch 3  IRIS CENTER")
        selector = OpticsSelectorDialog(result, recipe)
        self.addCleanup(selector.deleteLater)
        self.assertEqual([c.currentText() for c in selector.iris_controls], ["FWD", "BKWD", "CENTER"])
        selector._add_mode()
        selector._analyze()
        self.assertEqual(selector.mode_table.item(0, 4).text(), "FWD / BKWD / CENTER")
        self.assertEqual(selector.score_table.item(0, 7).text(), "FWD / BKWD / CENTER")
        selector._add_to_recipe()
        self.assertEqual([c["iris"] for c in recipe["tests"][-1]["channels"]], ["FWD", "BKWD", "CENTER"])
        selector.illumination.setCurrentText("Normal")
        self.assertEqual([c.currentText() for c in selector.iris_controls], ["FWD", "BKWD", "OPEN"])

    def test_advanced_iris_editor_respects_incidence(self):
        dialog = AdvancedOpticsDialog()
        self.addCleanup(dialog.deleteLater)
        table = dialog.channel_table
        index = table.model().index(2, 4)
        delegate = table.itemDelegateForColumn(4)
        combo = delegate.createEditor(table, None, index)
        combo.setCurrentText("CENTER")
        delegate.setModelData(combo, table.model(), index)
        self.assertEqual(dialog._snapshot()["channels"][2][4]["text"], "CENTER")
        dialog.beam_incidence.setCurrentText("Normal")
        self.assertEqual(table.item(2, 4).text(), "OPEN")

    def test_camera_loads_recipe_and_rejects_unsupported_choices(self):
        owner = QWidget()
        owner.current_recipe = {"tests": [{"inspection_optics": {"pixel_size": "SL990"}}]}
        camera = ImageDisplayWindow(owner)
        camera.optics_source.setCurrentText("Test 1 Optics")
        camera._load_optics_source()
        camera.set_inspection_pixel("SL815")
        self.assertEqual(camera.optics_snapshot()["pixel_size"], "sL990")
        self.assertEqual(items(camera.optics_controls["Pixel Size"]), SCAN_LINES)

    def test_alignment_advanced_selection_and_retraining_use_the_same_line(self):
        menu = AlignmentMenuDialog(alignment_state={"sites_defined": True, "pixel_size": "sL930"})

        def change(advanced):
            self.assertEqual(advanced.pixel_size.currentText(), "sL930")
            advanced.pixel_size.setCurrentText("sL995")
            advanced._accept()
            return QDialog.Accepted

        def retrain(parameters):
            with patch.object(AdvancedOpticsDialog, "exec", change):
                parameters._open_advanced_optics()
            return QDialog.Accepted

        with patch.object(AlignmentParametersDialog, "exec", retrain):
            menu._set_optics_and_retrain()
        self.assertEqual(menu.alignment_result["pixel_size"], "sL995")
        self.assertEqual(menu.image_display.optics_snapshot()["pixel_size"], "sL995")

    def test_production_alignment_follows_the_selected_test(self):
        owner = QWidget()
        owner.current_recipe = {"tests": [{"inspection_optics": {"pixel_size": value}}
                                          for value in ("sL945", "sL990")]}
        page = QualifyWithTestOpticsDialog(owner)
        self.assertEqual(page.pixel_size.currentText(), "sL945")
        page.production_test.setCurrentIndex(1)
        self.assertEqual(page.pixel_size.currentText(), "sL990")

    def test_legacy_recipe_requires_a_choice_before_run(self):
        test = default_test(1)
        test["inspection_optics"]["pixel_size"] = "SL815"
        page = TestsSetupDialog([test])
        self.assertEqual(page.tests[0]["inspection_optics"]["pixel_size"], "SL815")
        self.assertTrue(any("SL815" in msg for msg in validate_test(page.tests[0])))
        recipe = {"tests": [test]}
        setup = dict(default_run_setup(recipe), lot_id="L1")
        self.assertTrue(any("SL815" in msg for msg in validate_run_setup(setup, recipe)))
        test["inspection_optics"]["pixel_size"] = "sL945"
        self.assertFalse(validate_run_setup(setup, recipe))
        result = generate_inspection_result(recipe, setup)
        spec = result["ctd_reference"]["Test 1"]
        self.assertEqual(spec["scan_line"], "sL945")
        self.assertEqual(spec["single_axis_um"], 0.75)
        self.assertEqual(spec["phx3_300mm_wph"], 22)

    def test_reference_tables(self):
        refs = [scan_reference({"pixel_size": line}) for line in SCAN_LINES]
        self.assertEqual([r["phx3_300mm_wph"] for r in refs], [46, 38, 27, 22, 19, 11])
        self.assertEqual([r["phx2_300mm_wph"] for r in refs], [44, 37, 26, 22, 19, 11])
        self.assertEqual([r["np_axis_pixels"] for r in refs], [None] * 4 + [2, 2])
        self.assertEqual([r["multi_axis_um"] for r in refs], [1.25] * 3 + [1] * 3)
        self.assertEqual(refs[0]["logic_nm_at_60_pct"], "80-120")
        self.assertEqual(refs[2]["array_nm_at_60_pct"], "20-40")

    def test_named_profiles_and_new_recipe_version(self):
        with TemporaryDirectory() as directory:
            store = RecipeStore(path=Path(directory) / "recipes.json")
            self.assertEqual(store.new_recipe()["software_version"], "9.8.202.0.3")
            defaults = default_inspection_optics_files()
            files = OpticsFiles(store, "Inspection", defaults)
            files.save("Mode995", dict(files["DefaultInspection"], pixel_size="sL995"))
            path = files.directory / "DefaultInspection.xml"
            path.write_bytes(path.read_bytes().replace(b"sL915", b"SL8685"))
            reopened = OpticsFiles(store, "Inspection", defaults)
            self.assertEqual(reopened["DefaultInspection"]["pixel_size"], "sL915")
            self.assertEqual(reopened["Mode995"]["pixel_size"], "sL995")
            self.assertIn(b"SL8685", path.read_bytes())

    def test_die_pitch_limits_manual_and_marked(self):
        self.assertFalse(die_size_error(1500, 41000))
        page = WaferMapSetupDialog()
        for width, height in ((1499, 10000), (10000, 41001)):
            self.assertTrue(die_size_error(width, height))
            page.marked_points = [(0, 0), (width, height), (0, 0)] * 2
            page._finish_site_selection()
            self.assertFalse(page.die_pattern_defined)
            self.assertIn("41000", page.site_instruction.text())
            recipe = {"wafer_map": {"die_pitch_width": width, "die_pitch_height": height}}
            self.assertTrue(any("41000" in msg for msg in validate_run_setup({}, recipe)))

    def test_minimum_edge_applies_to_all_methods_and_modes(self):
        for method in ("In microns", "As % of radius", "To current stage position"):
            plan = dict(edge_exclusion_method=method, edge_exclusion_value=0, stage_radius_fraction=1)
            self.assertAlmostEqual(edge_boundary_fraction(plan, 150000), 148/150)
        for mode in ("Full Die", "Partial Die", "Inner Die"):
            grid = InspectionGrid(dict(inspection_type=mode, partial_die_edge_exclusion_um=0),
                                  dict(die_pitch_width=10000, die_pitch_height=10000, inner_die_defined=True))
            self.assertEqual(grid.inspection_radius, 148000)
            self.assertIsNone(grid.locate(149/150, 0))
        editor = EditMapDialog()
        editor.edge_enabled.setChecked(True)
        editor.edge_stage.setChecked(True)
        with patch("puma_ui.modules.wafer_map.dialog.stage_link.current_stage", return_value=(149900, 0)):
            editor._apply_edge_boundary()
        self.assertEqual(editor.canvas.edge_radius, 148000)

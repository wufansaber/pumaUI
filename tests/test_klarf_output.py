from copy import deepcopy
import unittest
from unittest.mock import patch

from puma_ui.modules.klarf_output import ORIENTATIONS
from puma_ui.modules.results_review.models import export_klarf_text, import_klarf_text
from puma_ui.modules.run_control.models import generate_inspection_result
from puma_ui.modules.wafer_map.dialog import AdvancedDataOutputParametersDialog, WaferMapSetupDialog
from puma_ui.qt_compat import QApplication, QDialog


class KlarfOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.layout = dict(
            die_pattern_defined=True, die_pitch_width=30000, die_pitch_height=37500,
            origin_die=[5, 4], die_corner_stage=[1000, -2000],
            inner_die_defined=True, inner_die_rows=2, inner_die_columns=3,
            reticle_qualification=True, reticle_width=2, reticle_height=3, reference_die=[4, 5],
            klarf_die_basis="Inner Die",
        )
        self.result = dict(wafer_map=self.layout, wafer_orientation=180, wafer_id="W1",
                           defects=[dict(id=1, x=.32, y=.16, test="Test 1"),
                                    dict(id=2, x=-.35, y=-.24, test="Test 1")])

    def test_advanced_defaults_controls_commit_cancel_and_reopen(self):
        page = WaferMapSetupDialog(state=self.layout)
        page.set_wafer_context(180)

        def edit(dialog):
            self.assertEqual([dialog.die_basis.itemText(i) for i in range(3)], ["Die", "Reticle", "Inner Die"])
            self.assertEqual(dialog.orientation.currentText(), "Down (180 deg.)")
            self.assertEqual((dialog.pitch_width.value(), dialog.pitch_height.value()), (10000, 18750))
            dialog.orientation.setCurrentText("Right (90 deg.)")
            self.assertEqual((dialog.pitch_width.value(), dialog.pitch_height.value()), (18750, 10000))
            self.assertFalse(dialog.scale_defects.isEnabled())
            self.assertFalse(dialog.center_x.isEnabled())
            dialog.use_pitch.setChecked(True)
            self.assertTrue(dialog.scale_defects.isEnabled())
            dialog.pitch_width.setValue(17500)
            dialog.scale_defects.click()
            dialog.use_center.setChecked(True)
            dialog.center_x.setValue(-1000)
            dialog.center_y.setValue(3000)
            return QDialog.Accepted

        with patch.object(AdvancedDataOutputParametersDialog, "exec", edit):
            page.advanced_button.click()
        saved = page.result_state()
        self.assertEqual(saved["klarf_orientation"], "Right (90 deg.)")
        self.assertTrue(saved["klarf_scale_defect_coordinates"])
        restored = WaferMapSetupDialog(state=saved)

        def cancel(dialog):
            self.assertEqual(dialog.die_basis.currentText(), "Inner Die")
            self.assertEqual(dialog.pitch_width.value(), 17500)
            self.assertEqual((dialog.center_x.value(), dialog.center_y.value()), (-1000, 3000))
            dialog.orientation.setCurrentIndex(0)
            dialog.die_basis.setCurrentIndex(1)
            dialog.use_pitch.setChecked(False)
            dialog.use_center.setChecked(False)
            return QDialog.Rejected

        with patch.object(AdvancedDataOutputParametersDialog, "exec", cancel):
            restored.advanced_button.click()
        self.assertEqual(restored.result_state(), saved)

    def test_legacy_die_name_and_no_inner_definition(self):
        dialog = AdvancedDataOutputParametersDialog(
            "Recipe Die", "As Inspected", wafer_map=dict(self.layout, inner_die_defined=False),
            source_orientation=270,
        )
        self.assertEqual(dialog.die_basis.currentText(), "Die")
        self.assertFalse(dialog.die_basis.model().item(2).isEnabled())
        self.assertEqual(dialog.orientation.currentText(), "Left (270 deg.)")
        self.assertEqual(dialog.pitch_width.value(), 30000)

    def test_all_source_target_pairs_and_bases_preserve_positions(self):
        pitches = {"Die": (30000, 37500), "Reticle": (60000, 112500), "Inner Die": (10000, 18750)}
        for basis, pitch in pitches.items():
            for source in range(4):
                for target in range(4):
                    with self.subTest(basis=basis, source=source, target=target):
                        self.layout.update(klarf_die_basis=basis, klarf_orientation=ORIENTATIONS[target])
                        self.result["wafer_orientation"] = str(90 * source)
                        before = deepcopy(self.result)
                        imported = import_klarf_text(export_klarf_text(self.result))
                        self.assertEqual(self.result, before)
                        self.assertEqual(imported["wafer_orientation"], target * 90)
                        turns = (target - source) % 4
                        expected_pitch = pitch[::-1] if turns % 2 else pitch
                        self.assertEqual((imported["die_pitch_x"], imported["die_pitch_y"]), expected_pitch)
                        self.assertEqual(len(imported["defects"]), 2)
                        for raw, item in zip(before["defects"], imported["defects"]):
                            x, y = raw["x"], raw["y"]
                            expected = [(x, y), (y, -x), (-x, -y), (-y, x)][turns]
                            self.assertAlmostEqual(item["x"], expected[0])
                            self.assertAlmostEqual(item["y"], expected[1])
                            self.assertTrue(0 <= item["xrel"] <= expected_pitch[0])
                            self.assertTrue(0 <= item["yrel"] <= expected_pitch[1])

    def test_rotated_inner_die_indices_and_filtered_export(self):
        self.layout.update(klarf_orientation="Left (270 deg.)")
        output = export_klarf_text(self.result, self.result["defects"][:1])
        self.assertIn("OrientationMarkLocation LEFT;", output)
        result = import_klarf_text(output)
        self.assertEqual(result["defect_count"], 1)
        item = result["defects"][0]
        # Relative to the lower-left of (0,0), (47000,59500) is in child (4,3).
        self.assertEqual((item["die_x"], item["die_y"]), (3, -4))
        self.assertAlmostEqual(item["xrel"], 3250)
        self.assertAlmostEqual(item["yrel"], 3000)

    def test_pitch_scale_and_sample_center_are_output_only(self):
        self.layout.update(klarf_use_pitch=True, klarf_pitch_width=5000, klarf_pitch_height=37500,
                           klarf_use_sample_center=True, klarf_center_x=-1000, klarf_center_y=3000)
        unscaled = import_klarf_text(export_klarf_text(self.result))
        self.assertAlmostEqual(unscaled["defects"][0]["xrel"], 7000)
        self.layout["klarf_scale_defect_coordinates"] = True
        scaled = import_klarf_text(export_klarf_text(self.result))
        self.assertEqual((scaled["sample_center_x"], scaled["sample_center_y"]), (-1000, 3000))
        self.assertAlmostEqual(scaled["defects"][0]["xrel"], 3500)
        self.assertAlmostEqual(scaled["defects"][0]["yrel"], 6500)
        self.assertEqual((self.result["defects"][0]["x"], self.result["defects"][0]["y"]), (.32, .16))

    def test_run_captures_settings_for_later_review(self):
        self.layout.update(klarf_orientation="Right (90 deg.)")
        recipe = {"wafer_map": self.layout, "active_setup_orientation": 0,
                  "wafer_properties": {"orientation": 180}, "tests": [{"name": "Test 1"}]}
        result = generate_inspection_result(recipe, {"lot_id": "L", "wafer_id": "W"})
        self.layout.update(klarf_orientation="Down (180 deg.)", inner_die_columns=8)
        imported = import_klarf_text(export_klarf_text(result))
        self.assertEqual(imported["wafer_orientation"], 90)
        self.assertEqual(imported["die_pitch_y"], 10000)
        self.assertAlmostEqual(imported["defects"][0]["x"], result["defects"][0]["y"])

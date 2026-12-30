import unittest
from unittest.mock import patch

from puma_ui.qt_compat import QApplication, QImage, QPushButton, Qt
from puma_ui.modules.inspection_tests.sensitivity import (
    AdvancedAlgorithmParametersDialog, SensitivityDialog, default_sensitivity_state,
    normalized_sensitivity_state, validate_sensitivity,
)
from puma_ui.modules.run_control import apply_sensitivity_settings


class AlgorithmFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = default_sensitivity_state(["R1", "R2"])
        self.types = {"R1": "Logic", "R2": "Array"}
        self.first = self.state["regions"]["R1"]["algorithms"]
        self.second = self.state["regions"]["R2"]["algorithms"]

    def test_algorithm_parameters_have_no_flow_window_launcher(self):
        dialog = SensitivityDialog(self.state, list(self.types), region_types=self.types)
        self.addCleanup(dialog.deleteLater)
        dialog.tabs.setCurrentIndex(1)
        labels = [button.text() for button in dialog.findChildren(QPushButton)]
        self.assertIn("Advanced Algorithm Parameters...", labels)
        self.assertFalse(any("Algorithm Flow" in label for label in labels))

    def test_logic_remap_and_optimization_notice(self):
        dialog = SensitivityDialog(self.state, list(self.types), region_types=self.types)
        self.addCleanup(dialog.deleteLater)
        dialog.enable_remap.click()
        self.assertTrue(dialog.state["regions"]["R1"]["enable_remap"])
        self.assertIn("re-optimize", dialog.validation.text())
        dialog.region_selector.setCurrentText("R2")
        self.assertFalse(dialog.enable_remap.isEnabled())
        self.assertFalse(dialog.enable_remap.isChecked())
        dialog.region_selector.setCurrentText("R1")
        dialog.enable_remap.click()
        self.assertNotIn("re-optimize", dialog.validation.text())
        dialog.histogram_remap.click()
        self.assertIn("re-optimize", dialog.validation.text())
        self.state["regions"]["R2"]["enable_remap"] = True
        self.assertIn("Logic", validate_sensitivity(self.state, self.types)[0])

    def test_advanced_channel_settings_and_legacy_preconvolver(self):
        legacy = normalized_sensitivity_state({"preconvolver": "Weak"})
        self.assertEqual([c["preconvolver"] for c in legacy["cib"]], ["Weak"] * 3)
        dialog = AdvancedAlgorithmParametersDialog(self.state, region_types=self.types)
        self.addCleanup(dialog.deleteLater)
        fields = {item.text(0): item for item in dialog.parameter_items}
        self.assertFalse(fields["Projection Remap (R2)"].flags() & Qt.ItemIsEnabled)
        fields["Projection Remap (R1)"].setText(1, "1")
        fields["Channel 2 L0"].setText(1, "1300")
        fields["Channel 2 Preconvolver"].setText(1, "Strong")
        with patch("puma_ui.modules.inspection_tests.sensitivity.QMessageBox.warning") as warning:
            dialog._finish()
            warning.assert_not_called()
        self.assertTrue(dialog.result_state["regions"]["R1"]["enable_remap"])
        self.assertEqual([c["L0"] for c in dialog.result_state["cib"]], [1450, 1300, 1450])
        self.assertEqual(dialog.result_state["cib"][1]["preconvolver"], "Strong")
        self.assertEqual(self.state["cib"][1]["preconvolver"], "None")

    def test_gap_needs_a_detector_in_the_same_region(self):
        self.second["HLAT"]["run"] = False
        self.second["GAP Local Noise Filter"]["run"] = True
        self.second["GAP Max Threshold"]["run"] = True
        self.assertEqual(len(validate_sensitivity(self.state)), 2)
        self.second["CF2"]["run"] = True
        self.state["fusion_flavors"]["CF2"][0]["enabled"] = True
        self.assertEqual(validate_sensitivity(self.state),
                         ["R2: GAP Max Threshold requires HLAT, FAST, ArrayMode, or Wafer Scale Profile"])
        self.second["ArrayMode"]["run"] = True
        self.assertEqual(validate_sensitivity(self.state), [])
        self.second["FAST"]["run"] = True
        self.assertIn("HLAT, FAST, and AutoSens cannot run in the same test",
                      validate_sensitivity(self.state))

    def test_filter_paths_channel_limit_and_independent_max_threshold(self):
        self.first["GAP Local Noise Filter"]["run"] = True
        self.first["GAP Local Noise Filter"]["channels"][1]["Local Noise"] = 0.04
        self.first["GAP Max Threshold"]["run"] = True
        test = {"name": "Test 1", "sensitivity": self.state}
        defects = [dict(region_id="R1", local_noise=0.02, intensity_difference=-1499),
                   dict(region_id="R1", local_noise=0.02, intensity_difference=-1500),
                   dict(region_id="R1", local_noise=0.02, channel=2),
                   dict(region_id="R1")]
        kept, report = apply_sensitivity_settings(defects, [test])
        self.assertEqual(report["Test 1"]["filtered_defects"], 1)
        self.assertEqual([d["detection_algorithms"] for d in kept],
                         [["GAP Max Threshold"], ["HLAT"], ["HLAT"]])
        self.assertEqual(kept[1]["local_noise_threshold"], 0.04)
        self.first["HLAT"]["run"] = False
        for name in ("CF2", "FAST", "ArrayMode", "Wafer Scale Profile", "CF3"):
            self.first[name]["run"] = True
        self.first["Wafer Scale Profile"]["channels"][0].update({"Mean Threshold": 500, "Max Threshold": 900})
        kept, _ = apply_sensitivity_settings([dict(region_id="R1", local_noise=0.02,
                                                  raw_mean_intensity=501, raw_intensity=901)], [test])
        self.assertEqual(kept[0]["detection_algorithms"], ["ArrayMode", "Wafer Scale Profile", "CF3"])

    def test_gap_samples_local_contrast_only_when_needed_and_preserves_large_events(self):
        self.first["HLAT"]["run"] = False
        for name in ("FAST", "GAP Local Noise Filter", "GAP Max Threshold"):
            self.first[name]["run"] = True
        image = QImage(3, 3, QImage.Format_RGB32)
        image.fill(0xff000000)
        image.setPixel(1, 1, 0xffffffff)
        test = dict(sensitivity=self.state, care_areas={"coordinate_space": "wafer"})
        rows = [dict(x=0, y=0, region_id="R1", intensity_difference=d) for d in (1499, 1500)]
        rows.append(dict(x=0, y=0, region_id="R1", local_noise=.01))
        with patch("puma_ui.simulation_imaging.simulated_die_image", return_value=image):
            quiet, _ = apply_sensitivity_settings([dict(rows[0])], [test], test_layouts={"Test 1": {}})
            self.assertEqual(quiet[0]["local_noise"], 0)
            image.setPixel(0, 0, 0xffffffff)
            kept, _ = apply_sensitivity_settings(rows, [test], test_layouts={"Test 1": {}})
        self.assertGreater(kept[0]["local_noise"], .01)
        self.assertNotIn("raw_mean_intensity", kept[0])
        self.assertEqual(kept[1]["local_noise"], .01)
        self.assertEqual([r["detection_algorithms"] for r in kept], [["GAP Max Threshold"], ["FAST"]])

    def test_wsp_requires_both_raw_values_strictly_above_the_limits(self):
        self.first["HLAT"]["run"] = False
        wsp = self.first["Wafer Scale Profile"]
        wsp["run"] = True
        wsp["channels"][0].update({"Mean Threshold": 100, "Max Threshold": 200})
        self.first["GAP Max Threshold"]["run"] = True
        self.assertEqual(validate_sensitivity(self.state), [])
        rows = [dict(region_id="R1", id=i, raw_mean_intensity=m, raw_intensity=p)
                for i, (m, p) in enumerate([(101, 201), (100, 201), (101, 200), (99, 202),
                                            (None, 201), (101, None), (float("inf"), 201)])]
        rows.append(dict(id=7, region_id="R1", intensity_difference=1500, signal=4095))
        rows.append(dict(id=8, region_id="R2", raw_mean_intensity=101, raw_intensity=201))
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=self.state)])
        self.assertEqual([(r["id"], r["detection_algorithms"]) for r in kept],
                         [(0, ["Wafer Scale Profile"]), (7, ["GAP Max Threshold"]), (8, ["HLAT"])])

    def test_wsp_region_mean_respects_care_area_priority(self):
        image = QImage(4, 4, QImage.Format_RGB32)
        for y in range(4):
            for x in range(4):
                image.setPixel(x, y, 0xff000000 | ((51 if x < 2 else 204) << 16))
        for algorithms in (self.first, self.second):
            wsp = algorithms["Wafer Scale Profile"]
            wsp["run"] = True
            wsp["channels"][0].update({"Mean Threshold": 3000, "Max Threshold": 3000})
        care = {"coordinate_space": "wafer", "groups": [
            {"threshold": "R1", "areas": [[0, 0, 0.5, 1]]},
            {"threshold": "R2", "areas": [[0, 0, 1, 1]]},
        ]}
        test = dict(sensitivity=self.state, care_areas=care)
        with patch("puma_ui.simulation_imaging.simulated_die_image", return_value=image):
            kept, _ = apply_sensitivity_settings([dict(x=-.25, y=0), dict(x=.25, y=0)],
                                                 [test], test_layouts={"Test 1": {}})
        self.assertEqual([d["raw_mean_intensity"] for d in kept], [819, 3276])
        self.assertEqual([d["detection_algorithms"] for d in kept], [["HLAT"], ["HLAT", "Wafer Scale Profile"]])

    def test_secondary_wsp_uses_the_selected_segment_and_channel(self):
        self.state["enhanced_secondary_die"] = True
        wsp = self.first["Secondary Wafer Scale Profile"]
        wsp["run"] = True
        wsp["segments"][1]["Seg1"].update({"Mean Threshold": 300, "Max Threshold": 500})
        rows = [dict(region_id="R1", channel=channel, segment=segment, threshold_mode="Secondary",
                     raw_mean_intensity=310, raw_intensity=525)
                for channel, segment in [(1, "Seg1"), (2, "Seg0"), (2, "Seg1")]]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=self.state)])
        self.assertEqual(kept, [rows[-1]])
        self.assertEqual(kept[0]["detection_algorithms"], ["Secondary Wafer Scale Profile"])

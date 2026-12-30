"""Figures 4-178 through 4-198, channel and region editing."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from puma_ui.qt_compat import QApplication, QDialog, QDoubleSpinBox, QFileDialog, QMessageBox, Qt
from puma_ui.modules.inspection_tests.sensitivity import (
    AdvancedAlgorithmParametersDialog, SensitivityDialog, default_sensitivity_state, parse_sensitivity_state,
    serialize_sensitivity_state, validate_sensitivity,
)
from puma_ui.modules.inspection_tests.sensitivity_regions import ChannelFusion2Dialog
from puma_ui.modules.run_control import apply_sensitivity_settings


class SensitivityRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.names = ["PER", "die", "SRAM1", "SRAM2", "SRAM3"]
        self.source = default_sensitivity_state(self.names)
        self.editor = SensitivityDialog(self.source, self.names, overview=True)
        self.addCleanup(self.editor.deleteLater)
        self.page = self.editor.overview

    def test_channels_runs_and_parameter_file(self):
        page = self.page
        self.assertEqual([page.tabs.tabText(i) for i in range(4)],
                         ["1 (Left)", "2 (Right)", "3 (Center)", "Channel Fusion"])
        self.assertEqual([page.grid.item(i, 0).text() for i in range(5)], self.names)
        self.assertEqual(page.grid.horizontalHeaderItem(6).text(), "Run Algo")
        page.grid.item(1, 1).setText("12.5")
        page.grid.item(1, 6).setCheckState(Qt.Unchecked)
        page.adaptive["L0"].setValue(1250)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        page.tabs.setCurrentIndex(1)
        self.assertEqual(page.grid.item(1, 1).text(), "6.0")
        self.assertEqual(page.grid.item(1, 6).checkState(), Qt.Checked)
        self.assertEqual(page.adaptive["L0"].value(), 1450)
        page.run.click()
        self.assertEqual(page.grid.item(0, 6).checkState(), Qt.Unchecked)
        page.tabs.setCurrentIndex(0)
        self.assertEqual(page.grid.item(1, 1).text(), "12.5")
        self.editor._finish()
        self.assertEqual(self.editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(self.editor.result_state), self.names)
        rows = [dict(region_id=name, channel=i) for name in ("PER", "die") for i in range(1, 4)]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([(d["region_id"], d["channel"]) for d in kept], [("PER", 1), ("PER", 3), ("die", 3)])
        self.assertEqual(saved["regions"]["die"]["algorithms"]["HLAT"]["channels"][0]["Threshold"], 12.5)
        self.assertEqual(self.source, default_sensitivity_state(self.names))

    def test_hlat_region_data_and_channel_round_trip(self):
        page = self.page
        grid = page.grid
        self.assertEqual([grid.horizontalHeaderItem(col).text() for col in range(grid.columnCount())],
                         ["Region", "Threshold", "Noise", "Absmin", "Gradient", "Color", "Run Algo"])
        initial = ["6.0", "1.0", "80", "0.2", "0.2"]
        edits = ["7.5", "1.3", "32", "0.12345678", "0.6"]
        for index in (0, 1, 2):
            page.tabs.setCurrentIndex(index)
            self.assertEqual([grid.item(1, col).text() for col in range(1, 6)], initial)
            self.assertEqual(grid.item(1, 6).checkState(), Qt.Checked)
            if index == 1:
                for col, text in enumerate(edits, 1):
                    grid.item(1, col).setText(text)
        page.tabs.setCurrentIndex(1)
        self.assertEqual([grid.item(1, col).text() for col in range(1, 6)], edits)
        self.assertEqual([grid.item(0, col).text() for col in range(1, 6)], initial)
        self.editor._finish()
        saved = parse_sensitivity_state(serialize_sensitivity_state(self.editor.result_state), self.names)
        kept, _ = apply_sensitivity_settings([dict(region_id="die", channel=2)], [dict(sensitivity=saved)])
        self.assertEqual(kept[0]["detection_parameters"]["HLAT"], {
            "Threshold": 7.5, "Noise": 1.3, "ABSMIN": 32, "Gradient": 0.12345678, "Color": 0.6,
        })
        self.assertEqual(saved["regions"]["die"]["algorithms"]["FAST"]["channels"][0], {"Threshold": 6.0})

    def test_hlat_invalid_edits_restore_saved_values(self):
        config = self.source["regions"]["PER"]["algorithms"]["HLAT"]
        config["channels"][0].update(Threshold=45, ABSMIN=0, Gradient=0, Color=0)
        editor = SensitivityDialog(self.source, self.names, overview=True)
        self.addCleanup(editor.deleteLater)
        for col, text in enumerate(["-2", "inf", "nan", "wrong", ""], 1):
            editor.overview.grid.item(0, col).setText(text)
            self.assertIn("restored", editor.validation.text())
            self.assertFalse(editor.changed)
        self.assertEqual([editor.overview.grid.item(0, col).text() for col in range(1, 6)],
                         ["45.0", "1.0", "0", "0", "0"])
        editor._finish()
        self.assertEqual(editor.result_state["regions"]["PER"]["algorithms"]["HLAT"], config)

    def test_secondary_hlat_switches_and_saves_independent_region_settings(self):
        editor, page = self.editor, self.page
        grid = page.grid
        editor.secondary_factor.setValue(1.5)
        self.assertEqual(editor.algorithm.findText("Secondary HLAT"), -1)
        grid.item(0, 1).setText("8.5")
        editor.enhanced_secondary.click()
        self.assertEqual(editor.algorithm.currentText(), "HLAT")
        self.assertFalse(editor.secondary_factor.isEnabled())
        self.assertEqual(editor.secondary_factor.text(), "0")
        editor.algorithm.setCurrentText("Secondary HLAT")
        self.assertFalse(page.run.isChecked())
        self.assertEqual([grid.item(0, i).text() for i in range(1, 6)], ["6.0", "1.0", "80", "0.2", "0.2"])
        grid.item(0, 1).setText("6.20")
        grid.item(1, 2).setText("1.7")
        grid.item(1, 4).setText("0.75")
        page.run.click()
        self.assertTrue(all(grid.item(row, 6).checkState() == Qt.Checked for row in range(5)))
        page.tabs.setCurrentIndex(1)
        self.assertFalse(page.run.isChecked())
        self.assertEqual(grid.item(0, 1).text(), "6.0")
        page.tabs.setCurrentIndex(3)
        self.assertGreaterEqual(editor.algorithm.findText("Secondary CF2"), 0)
        page.tabs.setCurrentIndex(0)
        self.assertEqual(editor.algorithm.currentText(), "Secondary HLAT")
        grid.item(2, 6).setCheckState(Qt.Unchecked)
        editor._finish()
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        rows = [dict(region_id=name, channel=channel, threshold_mode=mode)
                for name, channel, mode in (("PER", 1, "Primary"), ("PER", 1, "Secondary"),
                                             ("die", 1, "Secondary"), ("SRAM1", 1, "Secondary"),
                                             ("PER", 2, "Secondary"))]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual(len(kept), 3)
        self.assertEqual(kept[0]["detection_parameters"]["HLAT"]["Threshold"], 8.5)
        self.assertEqual(kept[1]["detection_parameters"]["Secondary HLAT"]["Threshold"], 6.2)
        self.assertEqual(kept[2]["detection_parameters"]["Secondary HLAT"], {
            "Threshold": 6, "Noise": 1.7, "Gradient": 0.75, "ABSMIN": 80, "Color": 0.2,
        })
        reopened = SensitivityDialog(saved, self.names, overview=True)
        self.addCleanup(reopened.deleteLater)
        reopened.algorithm.setCurrentText("Secondary HLAT")
        self.assertEqual(reopened.overview.grid.item(0, 1).text(), "6.2")
        reopened.enhanced_secondary.click()
        self.assertEqual(reopened.secondary_factor.value(), 1.5)
        self.assertTrue(reopened.secondary_factor.isEnabled())
        self.assertEqual(reopened.algorithm.currentText(), "HLAT")
        self.assertEqual(reopened.algorithm.findText("Secondary HLAT"), -1)
        self.assertEqual(reopened.overview.grid.item(0, 1).text(), "8.5")
        self.assertEqual(validate_sensitivity(reopened.state), [])
        reopened.reject()
        self.assertIsNone(reopened.result_state)
        self.assertTrue(saved["regions"]["PER"]["algorithms"]["Secondary HLAT"]["run"])

    def test_secondary_factor_uses_primary_channel_and_segment_without_mutating_it(self):
        self.editor.secondary_factor.setValue(1.5)
        state = self.editor.state
        config = state["regions"]["PER"]["algorithms"]["HLAT"]
        config["segments"][1]["Seg1"].update(Threshold=8, Noise=1.5)
        original = deepcopy(state)
        rows = [dict(region_id="PER", channel=2, threshold_mode="Secondary", segment_id=i) for i in (0, 1)]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=state)])
        values = [row["detection_parameters"]["Secondary HLAT"] for row in kept]
        self.assertEqual([v["Threshold"] for v in values], [9, 12])
        self.assertEqual(values[1]["Noise"], 1.5)
        self.assertEqual(state, original)

    def test_secondary_hlat_spin_editor_and_child_dialog(self):
        def edit(child):
            child.regional.secondary.click()
            child.regional.table.item(15, 1).setCheckState(Qt.Checked)
            child._finish()
            return child.result()
        with patch.object(SensitivityDialog, "exec", edit):
            self.page._edit()
        self.assertFalse(self.editor.secondary_factor.isEnabled())
        self.editor.algorithm.setCurrentText("Secondary HLAT")
        self.assertEqual(self.editor.algorithm.currentText(), "Secondary HLAT")
        grid = self.page.grid
        grid.editItem(grid.item(0, 1))
        spin = grid.findChild(QDoubleSpinBox)
        self.assertIsNotNone(spin)
        spin.stepUp()
        spin.stepUp()
        grid.commitData(spin)
        self.assertEqual(grid.item(0, 1).text(), "6.2")
        self.assertEqual(self.editor.state["regions"]["PER"]["algorithms"]["HLAT"]["channels"][0]["Threshold"], 6)

    def test_fast_threshold_is_the_only_parameter_and_round_trips_by_region_and_channel(self):
        editor, page = self.editor, self.page
        editor.post_filter.setCurrentText("Weak")
        editor.algorithm.setCurrentText("FAST")
        grid = page.grid
        self.assertEqual([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())],
                         ["Region", "Threshold", "Run Algo"])
        self.assertEqual(grid.item(1, 1).text(), "6.0")
        self.assertFalse(editor.post_filter.isEnabled())
        self.assertFalse(editor.decouple_cf.isEnabled())
        self.assertFalse(page.run.isChecked())
        grid.item(1, 1).setText("7.3")
        grid.item(1, 2).setCheckState(Qt.Checked)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        page.run.click()
        page.tabs.setCurrentIndex(1)
        self.assertEqual(grid.item(1, 1).text(), "6.0")
        self.assertFalse(page.run.isChecked())
        grid.item(1, 1).setText("4.5")
        grid.item(1, 2).setCheckState(Qt.Checked)
        editor.algorithm.setCurrentText("HLAT")
        self.assertTrue(editor.post_filter.isEnabled())
        self.assertEqual(editor.post_filter.currentText(), "Weak")
        editor._finish()
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        reopened = SensitivityDialog(saved, self.names, overview=True)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.algorithm.currentText(), "FAST")
        self.assertEqual(reopened.overview.grid.item(1, 1).text(), "7.3")
        rows = [dict(region_id=name, channel=i) for name in ("PER", "die") for i in (1, 2)]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([row["detection_parameters"] for row in kept],
                         [{"FAST": {"Threshold": t}} for t in (6.0, 7.3, 4.5)])

    def test_secondary_fast_and_existing_thresholds_are_independent(self):
        self.source["regions"]["PER"]["algorithms"]["FAST"]["channels"][0]["Threshold"] = 45.0
        editor = SensitivityDialog(self.source, self.names, overview=True)
        self.addCleanup(editor.deleteLater)
        editor.algorithm.setCurrentText("FAST")
        editor.overview.run.click()
        editor.enhanced_secondary.click()
        editor.algorithm.setCurrentText("Secondary FAST")
        self.assertFalse(editor.post_filter.isEnabled())
        self.assertEqual(editor.overview.grid.item(0, 1).text(), "6.0")
        editor.overview.grid.item(0, 1).setText("8.2")
        editor.overview.run.click()
        editor.algorithm.setCurrentText("FAST")
        self.assertEqual(editor.overview.grid.item(0, 1).text(), "45.0")
        editor.reject()
        self.assertIsNone(editor.result_state)
        self.assertFalse(self.source["enhanced_secondary_die"])

    def test_autosens_controls_partial_regions_and_cancel(self):
        editor, page = self.editor, self.page
        editor.secondary_factor.setValue(1.5)
        editor.dark_defect_factor.setValue(2.5)
        page.preconvolver.setCurrentText("Weak")
        editor.algorithm.setCurrentText("AutoSens")
        self.assertEqual([page.grid.horizontalHeaderItem(i).text() for i in range(page.grid.columnCount())],
                         ["Region", "Run Algo"])
        self.assertTrue(page.modes[0].isChecked())
        self.assertTrue(all(r.isEnabled() for r in page.modes))
        for field in (editor.secondary_factor, editor.dark_defect_factor, editor.post_filter,
                      page.preconvolver, editor.enhanced_secondary, editor.decouple_cf):
            self.assertFalse(field.isEnabled())
        self.assertEqual(editor.secondary_factor.text(), "")
        self.assertEqual(editor.dark_defect_factor.text(), "")
        editor.algorithm.setCurrentText("HLAT")
        self.assertTrue(editor.secondary_factor.text())
        self.assertEqual(editor.secondary_factor.value(), 1.5)
        self.assertEqual(editor.dark_defect_factor.value(), 2.5)
        self.assertTrue(page.preconvolver.isEnabled())
        self.assertEqual(page.preconvolver.currentText(), "Weak")
        editor.algorithm.setCurrentText("AutoSens")
        page.run.click()
        page.modes[1].click()
        page.grid.item(1, 1).setCheckState(Qt.Unchecked)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        self.assertEqual(validate_sensitivity(editor.state), [])
        editor._finish()
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        reopened = SensitivityDialog(saved, self.names, overview=True)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.algorithm.currentText(), "AutoSens")
        self.assertTrue(reopened.overview.modes[1].isChecked())
        self.assertEqual(reopened.overview.grid.item(1, 1).checkState(), Qt.Unchecked)
        reopened.overview.modes[0].click()
        reopened.reject()
        self.assertEqual(saved["autosens_mode"], "Engineering")
        rows = [dict(region_id=name, channel=i) for name in ("PER", "die") for i in (1, 2)]
        kept, report = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([(d["region_id"], d["channel"]) for d in kept], [("PER", 1)])
        self.assertEqual(report["Test 1"]["autosens_mode"], "Engineering")

    def test_autosens_production_and_engineering_preserve_other_detectors(self):
        self.editor.algorithm.setCurrentText("AutoSens")
        self.page.run.click()
        rows = [dict(region_id="PER", polarity="Dark", signal=s) for s in (79, 80)]
        def routes():
            kept, _ = apply_sensitivity_settings(deepcopy(rows), [dict(sensitivity=self.editor.state)])
            return [d["detection_algorithms"] for d in kept]
        self.assertEqual(routes(), [["AutoSens"]])
        self.page.modes[1].click()
        self.assertEqual(routes(), [["AutoSens"], ["AutoSens"]])
        self.page.modes[0].click()
        self.editor.algorithm.setCurrentText("ArrayMode")
        self.page.run.click()
        self.assertEqual(routes(), [["ArrayMode"], ["AutoSens", "ArrayMode"]])

    def test_autosens_clears_incompatible_secondary_and_fusion_switches_only_on_run(self):
        self.editor.enhanced_secondary.click()
        self.editor.algorithm.setCurrentText("Secondary HLAT")
        self.page.run.click()
        self.page.tabs.setCurrentIndex(3)
        self.editor.decouple_cf.click()
        self.page.tabs.setCurrentIndex(0)
        self.editor.algorithm.setCurrentText("AutoSens")
        self.assertTrue(self.editor.state["enhanced_secondary_die"])
        self.page.run.click()
        self.assertFalse(self.editor.state["enhanced_secondary_die"])
        self.assertFalse(self.editor.state["decouple_channel_fusion"])
        self.assertEqual(validate_sensitivity(self.editor.state), [])
        self.editor.state["autosens_mode"] = "Invalid"
        self.assertIn("AutoSens mode must be Production or Engineering", validate_sensitivity(self.editor.state))

    def test_array_mode_parameters_are_independent_per_region_and_channel(self):
        editor, page = self.editor, self.page
        editor.dark_defect_factor.setValue(1.2)
        editor.algorithm.setCurrentText("ArrayMode")
        grid = page.grid
        self.assertEqual([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())],
                         ["Region", "Threshold", "Noise", "Absmin", "Run Algo"])
        self.assertEqual([grid.item(2, i).text() for i in (1, 2, 3)], ["6.0", "0.5", "40"])
        self.assertFalse(page.run.isChecked())
        self.assertFalse(editor.dark_defect_factor.isEnabled())
        self.assertFalse(editor.decouple_cf.isEnabled())
        self.assertTrue(editor.post_filter.isEnabled())
        self.assertTrue(page.preconvolver.isEnabled())
        self.assertTrue(editor.secondary_factor.isEnabled())
        self.assertTrue(editor.enhanced_secondary.isEnabled())
        for i, text in enumerate(("7.3", "0.75", "42"), 1):
            grid.item(2, i).setText(text)
        grid.item(2, 4).setCheckState(Qt.Checked)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        page.tabs.setCurrentIndex(1)
        self.assertEqual([grid.item(2, i).text() for i in (1, 2, 3)], ["6.0", "0.5", "40"])
        self.assertFalse(page.run.isChecked())
        editor.algorithm.setCurrentText("HLAT")
        self.assertTrue(editor.dark_defect_factor.isEnabled())
        self.assertEqual(editor.dark_defect_factor.value(), 1.2)
        editor._finish()
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        rows = [dict(region_id="SRAM1", channel=1), dict(region_id="SRAM1", channel=2),
                dict(region_id="PER", channel=1)]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual(kept[0]["detection_parameters"]["ArrayMode"],
                         {"Threshold": 7.3, "Noise": 0.75, "ABSMIN": 42})
        self.assertCountEqual(kept[0]["detection_algorithms"], ["HLAT", "ArrayMode"])
        self.assertEqual([d["detection_algorithms"] for d in kept[1:]], [["HLAT"], ["HLAT"]])

    def test_array_mode_reopens_with_saved_values_and_separate_secondary_settings(self):
        for region in self.source["regions"].values():
            region["algorithms"]["HLAT"]["run"] = False
            region["algorithms"]["ArrayMode"]["run"] = True
        self.source["regions"]["PER"]["algorithms"]["ArrayMode"]["channels"][0].update(
            Threshold=45, Noise=1, ABSMIN=0)
        editor = SensitivityDialog(self.source, self.names, overview=True)
        self.addCleanup(editor.deleteLater)
        self.assertEqual(editor.algorithm.currentText(), "ArrayMode")
        grid = editor.overview.grid
        self.assertEqual([grid.item(0, i).text() for i in (1, 2, 3)], ["45.0", "1.0", "0"])
        editor.enhanced_secondary.click()
        editor.algorithm.setCurrentText("Secondary ArrayMode")
        self.assertFalse(editor.dark_defect_factor.isEnabled())
        self.assertEqual([grid.item(0, i).text() for i in (1, 2, 3)], ["6.0", "0.5", "40"])
        editor.overview.run.click()
        grid.item(0, 2).setText("0.25")
        editor.algorithm.setCurrentText("ArrayMode")
        self.assertEqual(grid.item(0, 2).text(), "1.0")
        editor.reject()
        self.assertFalse(self.source["enhanced_secondary_die"])
        self.assertIsNone(editor.result_state)

    def test_wsp_thresholds_and_run_flags_round_trip_per_channel_and_region(self):
        editor, page = self.editor, self.page
        editor.algorithm.setCurrentText("Wafer Scale Profile")
        grid = page.grid
        self.assertEqual([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())],
                         ["Region", "Mean Threshold", "Max Threshold", "Run Algo"])
        self.assertEqual([grid.item(0, i).text() for i in (1, 2)], ["4095", "4095"])
        self.assertFalse(page.run.isChecked())
        self.assertFalse(editor.dark_defect_factor.isEnabled())
        self.assertFalse(editor.post_filter.isEnabled())
        self.assertTrue(page.preconvolver.isEnabled())
        page.run.click()
        grid.item(0, 1).setText("800")
        grid.item(0, 2).setText("1500")
        grid.item(1, 3).setCheckState(Qt.Unchecked)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        page.tabs.setCurrentIndex(1)
        self.assertFalse(page.run.isChecked())
        self.assertEqual([grid.item(0, i).text() for i in (1, 2)], ["4095", "4095"])
        editor.algorithm.setCurrentText("HLAT")
        self.assertTrue(editor.post_filter.isEnabled())
        editor._finish()
        self.assertEqual(editor.result(), QDialog.Accepted)
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        rows = [dict(region_id=name, channel=channel, raw_mean_intensity=801, raw_intensity=1501)
                for name, channel in [("PER", 1), ("PER", 2), ("die", 1), ("SRAM1", 1)]]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([r["detection_algorithms"] for r in kept],
                         [["HLAT", "Wafer Scale Profile"], ["HLAT"], ["HLAT"], ["HLAT"]])
        for region in saved["regions"].values():
            region["algorithms"]["HLAT"]["run"] = False
        self.assertEqual(validate_sensitivity(saved), [])
        reopened = SensitivityDialog(saved, self.names, overview=True)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.algorithm.currentText(), "Wafer Scale Profile")
        self.assertEqual([reopened.overview.grid.item(0, i).text() for i in (1, 2)], ["800", "1500"])

    def test_gap_combines_two_parameters_without_a_run_column(self):
        editor, page = self.editor, self.page
        choices = [editor.algorithm.itemText(i) for i in range(editor.algorithm.count())]
        self.assertEqual([name for name in choices if name.startswith("GAP")], ["GAP"])
        editor.algorithm.setCurrentText("GAP")
        grid = page.grid
        self.assertEqual([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())],
                         ["Region", "Max Threshold", "Local Noise"])
        self.assertEqual([grid.item(0, i).text() for i in (1, 2)], ["1500", "0.01"])
        self.assertFalse(page.run.isChecked())
        for control in (page.run, editor.post_filter, editor.enhanced_secondary, editor.decouple_cf):
            self.assertFalse(control.isEnabled())
        for control in (editor.secondary_factor, editor.dark_defect_factor, page.preconvolver):
            self.assertTrue(control.isEnabled())
        self.assertFalse(editor.changed)
        grid.item(0, 1).setText("1250")
        grid.item(0, 2).setText("0.0325")
        grid.item(0, 2).setText("nan")
        self.assertEqual(grid.item(0, 2).text(), "0.0325")
        self.assertEqual(grid.item(1, 2).text(), "0.01")
        page.tabs.setCurrentIndex(2)
        self.assertEqual([grid.item(0, i).text() for i in (1, 2)], ["1500", "0.01"])
        page.tabs.setCurrentIndex(3)
        self.assertEqual(editor.algorithm.findText("GAP"), -1)
        page.tabs.setCurrentIndex(0)
        self.assertEqual(editor.algorithm.currentText(), "GAP")
        self.assertEqual([grid.item(0, i).text() for i in (1, 2)], ["1250", "0.0325"])
        editor.algorithm.setCurrentText("HLAT")
        self.assertTrue(page.run.isEnabled() and page.run.isChecked())
        self.assertTrue(editor.post_filter.isEnabled() and editor.enhanced_secondary.isEnabled())
        editor.reject()
        self.assertEqual(self.source, default_sensitivity_state(self.names))

    def test_gap_regional_switches_and_overview_share_the_same_recipe(self):
        self.editor.algorithm.setCurrentText("GAP")
        self.page.tabs.setCurrentIndex(1)
        self.page.grid.setCurrentCell(1, 2)
        self.page.grid.item(1, 1).setText("850")
        self.page.grid.item(1, 2).setText("0.025")

        def edit(dialog):
            panel = dialog.regional
            self.assertEqual(dialog._selected_region(), "die")
            row = panel.table.currentRow()
            self.assertEqual(panel.table.currentColumn(), 3)
            self.assertEqual(panel.table.item(row, 3).text(), "850")
            self.assertEqual(panel.table.item(row + 1, 3).text(), "0.025")
            for r in (row, row + 1):
                self.assertEqual(panel.table.item(r, 0).checkState(), Qt.Unchecked)
                panel.table.item(r, 0).setCheckState(Qt.Checked)
            panel.table.item(row + 1, 3).setText("0.02")
            dialog._finish()
            return dialog.result()

        with patch.object(SensitivityDialog, "exec", edit):
            self.page._edit()
        self.assertEqual(self.page.grid.item(1, 2).text(), "0.02")
        self.editor._finish()
        saved = parse_sensitivity_state(serialize_sensitivity_state(self.editor.result_state), self.names)
        rows = [dict(region_id="die", channel=2, segment_id=s, local_noise=.03, intensity_difference=d)
                for s, d in [(0, 849), (1, -850)]]
        rows.extend([dict(region_id="die", channel=2, local_noise=.02, intensity_difference=2),
                     dict(region_id="PER", channel=2, local_noise=.03, intensity_difference=900)])
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([r["detection_algorithms"] for r in kept],
                         [["GAP Max Threshold"], ["HLAT"], ["HLAT"]])

    def test_global_conflicts_and_independent_regions(self):
        self.editor.algorithm.setCurrentText("ArrayMode")
        self.page.grid.item(0, 4).setCheckState(Qt.Checked)
        self.editor.algorithm.setCurrentText("FAST")
        self.page.run.click()
        for name, region in self.editor.state["regions"].items():
            algos = region["algorithms"]
            self.assertFalse(algos["HLAT"]["run"])
            self.assertTrue(algos["FAST"]["run"])
            self.assertEqual(algos["ArrayMode"]["run"], name == "PER")
        self.editor.algorithm.setCurrentText("AutoSens")
        self.page.run.click()
        self.assertEqual(self.page.grid.columnCount(), 2)
        self.assertEqual(validate_sensitivity(self.editor.state), [])

    def test_edit_parameters_accept_and_cancel(self):
        page = self.page
        page.grid.setCurrentCell(1, 0)
        def edit(dialog):
            self.assertEqual(dialog.windowTitle(), "Algo Parameters")
            self.assertEqual(dialog._selected_region(), "die")
            table = dialog.regional.table
            table.item(3, 3).setText("8.5")
            table.item(8, 4).setCheckState(Qt.Unchecked)
            dialog._select_region("PER")
            self.assertNotEqual(table.item(3, 3).text(), "8.5")
            dialog._select_region("die")
            self.assertEqual(table.item(3, 3).text(), "8.5")
            if save:
                dialog._finish()
            else:
                dialog.reject()
            return dialog.result()
        for save in (False, True):
            with patch.object(SensitivityDialog, "exec", edit):
                page._edit()
            self.assertEqual(self.editor.changed, save)
        candidates = [dict(region_id="die", channel=2, segment_id=i) for i in (0, 1)]
        kept, _ = apply_sensitivity_settings(candidates, [dict(sensitivity=self.editor.state)])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["detection_parameters"]["HLAT"]["Threshold"], 8.5)
        self.editor.reject()
        self.assertIsNone(self.editor.result_state)

    def test_secondary_and_fusion_switches(self):
        dialog = SensitivityDialog(self.source, self.names, regional=True)
        self.addCleanup(dialog.deleteLater)
        panel = dialog.regional
        panel.secondary.click()
        self.assertTrue(dialog.state["enhanced_secondary_die"])
        panel.table.item(15, 1).setCheckState(Qt.Checked)
        panel.table.item(8, 7).setCheckState(Qt.Checked)
        panel.table.item(3, 7).setText("2.2")
        self.assertEqual(dialog.algorithm_matrix.item(0, 10).text(), "2.2")
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        configs = dialog.result_state["regions"]["PER"]["algorithms"]
        self.assertTrue(configs["Secondary HLAT"]["run"])
        self.assertTrue(configs["HLAT"]["fusion_run"])

    def test_hlat_fusion_has_separate_run_and_channel_parameters(self):
        page, editor = self.page, self.editor
        self.assertFalse(editor.decouple_cf.isEnabled())
        page.tabs.setCurrentIndex(3)
        self.assertEqual(editor.algorithm.currentText(), "HLAT")
        self.assertTrue(editor.decouple_cf.isEnabled())
        self.assertFalse(editor.dark_defect_factor.isEnabled())
        self.assertFalse(editor.post_filter.isEnabled())
        self.assertEqual([page.grid.horizontalHeaderItem(i).text() for i in range(4)],
                         ["Region", "Threshold", "Noise", "Run Algo"])
        self.assertEqual([page.grid.item(0, i).text() for i in (1, 2)], ["2.0", "0.5"])
        editor.decouple_cf.click()
        self.assertFalse(page.run.isChecked())
        page.grid.item(0, 1).setText("3.5")
        page.grid.item(0, 2).setText("0.25")
        page.grid.item(0, 3).setCheckState(Qt.Checked)
        self.assertEqual(page.run.checkState(), Qt.PartiallyChecked)
        editor.algorithm.setCurrentText("CF2")
        self.assertFalse(editor.decouple_cf.isEnabled())
        editor.algorithm.setCurrentText("CF3")
        self.assertFalse(editor.decouple_cf.isEnabled())
        page.tabs.setCurrentIndex(1)
        self.assertEqual([page.grid.item(0, i).text() for i in (1, 2)], ["6.0", "1.0"])
        self.assertTrue(page.run.isChecked())
        editor._finish()
        saved = editor.result_state
        config = saved["regions"]["PER"]["algorithms"]["HLAT"]
        self.assertEqual(config["fusion"], {"Threshold": 3.5, "Noise": .25, "MinDiff": 80})
        self.assertTrue(config["fusion_run"])
        self.assertFalse(saved["regions"]["die"]["algorithms"]["HLAT"]["fusion_run"])

    def test_primary_and_secondary_decoupled_cf_reach_review(self):
        from puma_ui.modules.results_review.dialogs import _initial_review_grid_columns, _review_grid_columns
        editor = self.editor
        self.page.tabs.setCurrentIndex(3)
        editor.decouple_cf.click()
        self.page.run.click()
        editor.enhanced_secondary.click()
        editor.algorithm.setCurrentText("Secondary HLAT")
        self.page.run.click()

        def edit(dialog):
            panel = dialog.fusion_panel
            self.assertEqual(panel.current, ("Secondary HLAT", "DecoupledCFHLATRecipe", 1, "PER"))
            for name, base in [("HLAT", 100), ("Secondary HLAT", 200)]:
                panel.tree.setCurrentItem(panel.leaves[name, "HLAT_CF_Recipe", 0, "PER"])
                panel.values.item(4, 0).setText(str(base))
                panel.tree.setCurrentItem(panel.leaves[name, "DecoupledCFHLATRecipe", 2, "PER"])
                for row, value in enumerate([base + 7, .6, 1.25, .4, 2], 1):
                    panel.values.item(row, 0).setText(str(value))
            dialog._finish()
            return dialog.result()

        with patch.object(AdvancedAlgorithmParametersDialog, "exec", edit):
            editor._advanced_algorithm_parameters()
        editor._finish()
        saved = parse_sensitivity_state(serialize_sensitivity_state(editor.result_state), self.names)
        rows = [dict(region_id="PER", channel=2, threshold_mode=mode) for mode in ("Primary", "Secondary")]
        kept, _ = apply_sensitivity_settings(rows, [dict(sensitivity=saved)])
        self.assertEqual([r["HLATCFAbsmin"] for r in kept], [100, 200])
        self.assertEqual([r["HLATCF_CH2_Absmin"] for r in kept], [107, 207])
        for r, algo in zip(kept, ("HLAT", "Secondary HLAT")):
            self.assertEqual(r["HLATCF_CH1_Absmin"], 80)
            self.assertEqual(r["HLATCF_CH2_Noise"], 1.25)
            self.assertEqual(r["HLATCF_CH2_Gradient"], .6)
            self.assertEqual(r["HLATCF_CH2_Color"], .4)
            self.assertEqual(r["detection_parameters"][algo]["fusion"]["channels"][1]["Postfilter"], "Medium")
        result = dict(defects=kept)
        available = _review_grid_columns(result)
        columns = _initial_review_grid_columns(result, available)
        keys = [k for k in columns if k.startswith("HLATCF")]
        self.assertEqual(len(keys), 9)
        self.assertEqual([dict(available)[k] for k in keys], keys)
        saved["decouple_channel_fusion"] = False
        kept, _ = apply_sensitivity_settings([dict(region_id="PER")], [dict(sensitivity=saved)])
        self.assertNotIn("HLATCFAbsmin", kept[0])

    def test_legacy_decoupled_values_migrate_to_independent_secondary_channels(self):
        legacy = deepcopy(self.source)
        del legacy["secondary_decoupled_cf"]
        legacy["decoupled_cf"]["PER"][0]["Noise"] = 2.75
        legacy["regions"]["PER"]["algorithms"]["HLAT"]["fusion"] = {"Threshold": 4.2}
        saved = parse_sensitivity_state(serialize_sensitivity_state(legacy), self.names)
        self.assertEqual(saved["secondary_decoupled_cf"]["PER"][0]["Noise"], 2.75)
        saved["secondary_decoupled_cf"]["PER"][0]["Noise"] = 1
        self.assertEqual(saved["decoupled_cf"]["PER"][0]["Noise"], 2.75)
        self.assertEqual(saved["regions"]["PER"]["algorithms"]["HLAT"]["fusion"],
                         {"Threshold": 4.2, "Noise": .5, "MinDiff": 80})

    def test_decoupled_cf_xml_round_trip_and_cancel(self):
        self.page.tabs.setCurrentIndex(3)
        self.editor.decouple_cf.click()
        before = deepcopy(self.editor.state)
        dialog = AdvancedAlgorithmParametersDialog(self.editor.state, self.editor)
        self.addCleanup(dialog.deleteLater)
        panel = dialog.fusion_panel
        panel.values.item(1, 0).setText("52")
        with TemporaryDirectory() as folder:
            path = str(Path(folder) / "fusion.xml")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")):
                panel._save()
            panel.values.item(1, 0).setText("120")
            panel._load()
            self.assertEqual(float(panel.values.item(1, 0).text()), 52)
            with patch.object(QMessageBox, "warning") as warning:
                panel.values.item(1, 0).setText("nan")
                warning.assert_called_once()
            self.assertEqual(float(panel.values.item(1, 0).text()), 52)
        dialog.reject()
        self.assertEqual(self.editor.state, before)

    def test_cf2_is_region_specific_and_round_trips(self):
        page = self.page
        page.tabs.setCurrentIndex(3)
        self.editor.algorithm.setCurrentText("CF2")
        before = deepcopy(self.editor.state)
        def edit(dialog):
            self.assertEqual(dialog.windowTitle(), "ChannelFusion2")
            dialog.table.item(1, 1).setCheckState(Qt.Checked)
            dialog.table.item(0, 1).setText("30000")
            dialog.noise.item(0, 2).setText("10")
            if save:
                dialog._save()
            else:
                dialog.reject()
            return dialog.result()
        for save in (False, True):
            with patch.object(ChannelFusion2Dialog, "exec", edit):
                self.editor._fusion_flavors()
            if not save:
                self.assertEqual(self.editor.state, before)
        self.assertEqual(page.grid.item(0, 1).text(), "30000")
        self.assertEqual(page.grid.item(1, 1).text(), "45")
        saved = parse_sensitivity_state(serialize_sensitivity_state(self.editor.state), self.names)
        config = saved["regions"]["PER"]["algorithms"]["CF2"]
        self.assertTrue(config["run"])
        self.assertEqual(config["segments"][1]["Seg0"]["Noise"], 10)
        self.assertFalse(saved["regions"]["die"]["algorithms"]["CF2"]["run"])
        self.assertFalse(saved["fusion_flavors"]["CF2"][0]["enabled"])
        kept, _ = apply_sensitivity_settings([dict(region_id="PER", channel=2)], [dict(sensitivity=saved)])
        self.assertEqual(kept[0]["detection_parameters"]["CF2"]["flavors"],
                         {"Channel 1 + Channel 2": 30000})
        page.tabs.setCurrentIndex(0)
        self.assertEqual(self.editor.algorithm.currentText(), "HLAT")

    def test_parameter_file_and_filter_controls(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "baseline.sens"
            self.editor.process_filter.setChecked(True)
            self.editor.filter_controls["intensity"].setValue(50)
            self.page.grid.item(0, 1).setText("5")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.editor._save_parameters()
            self.assertTrue(path.is_file())
            self.editor.process_filter.setChecked(False)
            self.editor.filter_controls["intensity"].setValue(0)
            self.page.grid.item(0, 1).setText("12")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.editor._load_parameters()
                self.assertEqual(self.page.grid.item(0, 1).text(), "5.0")
                self.assertTrue(self.editor.process_filter.isChecked())
                self.assertEqual(self.editor.filter_controls["intensity"].value(), 50)
                with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                    self.editor._delete_parameters()
            self.assertFalse(path.exists())

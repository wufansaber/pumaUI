"""SDI and CF SDI in Sensitivity Parameters, figures 4-152 and 4-153."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from puma_ui.modules.inspection_tests.sensitivity import (
    SensitivityDialog, default_sensitivity_state, normalized_sensitivity_state,
    parse_sensitivity_state, remap_sensitivity_region, serialize_sensitivity_state, validate_sensitivity,
)
from puma_ui.qt_compat import QApplication, QDialog, QMessageBox, Qt


class SDIParameterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def editor(self, state=None):
        dialog = SensitivityDialog(state, ["R1", "R2"])
        self.addCleanup(dialog.deleteLater)
        dialog.tabs.setCurrentIndex(1)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_independent_regions_modes_and_parameter_file(self):
        w = self.editor()
        w.region_buttons["R2"].click()
        for mode in ("primary", "secondary"):
            panel = w.sdi_panels[mode]
            panel.run_sdi.click()
            panel.run_cf_sdi.click()
            for table in (panel.direct, panel.fusion):
                for col in range(1, table.columnCount()):
                    self.assertEqual(table.item(1, col).checkState(), Qt.Checked)
                    self.assertEqual(float(table.item(0, col).text()), 200)
        w.sdi_tables["primary"].item(0, 4).setText("184.5")
        w.sdi_tables["primary"].item(1, 3).setCheckState(Qt.Unchecked)
        fusion = w.sdi_fusion_tables["secondary"]
        fusion.item(0, 8).setText("222.5")
        fusion.item(1, 6).setCheckState(Qt.Unchecked)
        self.assertEqual(fusion.cellWidget(2, 5).currentText(), "Ch2")
        fusion.cellWidget(2, 5).setCurrentText("Ch3")
        w.region_buttons["R1"].click()
        self.assertFalse(any(c.isChecked() for pair in w.sdi_run_checks.values() for c in pair))
        self.assertEqual(float(w.sdi_tables["primary"].item(0, 4).text()), 200)
        w._finish()
        self.assertEqual(w.result(), QDialog.Accepted)
        loaded = parse_sensitivity_state(serialize_sensitivity_state(w.result_state))
        r2 = loaded["regions"]["R2"]["single_die_inspection"]
        self.assertEqual(r2["primary"]["channels"][1]["segments"][1]["threshold"], 184.5)
        self.assertFalse(r2["primary"]["channels"][1]["segments"][0]["run"])
        self.assertEqual(r2["secondary"]["fusion"]["CF123"]["segments"][1]["threshold"], 222.5)
        pair = r2["secondary"]["fusion"]["CF23"]["segments"]
        self.assertFalse(pair[1]["enabled"])
        self.assertEqual([item["mask"] for item in pair], ["Ch3", "Ch3"])
        self.assertEqual(r2["primary"]["fusion"]["CF23"]["segments"][0]["mask"], "Ch2")
        restored = self.editor(loaded)
        restored.region_buttons["R2"].click()
        self.assertTrue(all(c.isChecked() for pair in restored.sdi_run_checks.values() for c in pair))
        self.assertEqual(restored.sdi_fusion_tables["secondary"].cellWidget(2, 5).currentText(), "Ch3")

    def test_all_regions_copy_cancel_and_rename(self):
        source = default_sensitivity_state(["R1", "R2"])
        before = deepcopy(source)
        w = self.editor(source)
        w.sdi_run_checks["secondary"][1].click()
        w.all_regions_button.click()
        control = w.sdi_run_checks["secondary"][1]
        self.assertEqual(control.checkState(), Qt.PartiallyChecked)
        control.click()
        w.sdi_tables["primary"].item(0, 6).setText("123")
        for region in w.state["regions"].values():
            sdi = region["single_die_inspection"]
            self.assertTrue(sdi["secondary"]["run_cf_sdi"])
            self.assertEqual(sdi["primary"]["channels"][2]["segments"][1]["threshold"], 123)
        w.region_buttons["R2"].click()
        w.sdi_run_checks["primary"][0].click()
        w._copy_region()
        w.region_buttons["R1"].click()
        w._paste_region()
        self.assertTrue(w.sdi_run_checks["primary"][0].isChecked())
        w.sdi_run_checks["primary"][0].click()
        remap_sensitivity_region({"sensitivity": w.state}, "R2", "Logic")
        self.assertTrue(w.state["regions"]["Logic"]["single_die_inspection"]["primary"]["run_sdi"])
        w.reject()
        self.assertIsNone(w.result_state)
        self.assertEqual(source, before)

    def test_legacy_test_wide_settings_are_cloned(self):
        source = default_sensitivity_state(["R1", "R2"])
        for region in source["regions"].values():
            region.pop("single_die_inspection")
        source["single_die_inspection"]["primary"]["fusion"]["CF12"]["segments"][0]["threshold"] = 20
        state = normalized_sensitivity_state(source, ["R1", "R2"])
        a, b = (r["single_die_inspection"] for r in state["regions"].values())
        self.assertEqual(b["primary"]["fusion"]["CF12"]["segments"][0]["threshold"], 20)
        a["primary"]["fusion"]["CF12"]["segments"][0]["threshold"] = 99
        self.assertNotEqual(a, b)

    def test_invalid_region_prevents_ok(self):
        w = self.editor()
        w.region_buttons["R2"].click()
        panel = w.sdi_panels["secondary"]
        panel.run_cf_sdi.click()
        for col in range(1, 9):
            panel.fusion.item(1, col).setCheckState(Qt.Unchecked)
        panel.direct.item(0, 1).setText("nan")
        w.region_buttons["R1"].click()
        errors = validate_sensitivity(w.state)
        self.assertTrue(any("R2: Secondary SDI Channel Fusion" in e for e in errors))
        self.assertTrue(any("R2: Secondary SDI Threshold" in e for e in errors))
        with patch.object(QMessageBox, "warning") as warn:
            w._finish()
        warn.assert_called_once()
        self.assertIsNone(w.result_state)

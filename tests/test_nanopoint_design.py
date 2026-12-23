import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from puma_ui.modules.inspection_tests.care_areas import (
    CareAreaImportDialog, care_area_file_metadata,
)
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test, validate_test
from puma_ui.modules.nanopoint_design import NP_DESIGN, NP_IMAGE, nanopoint_care_issue, read_rlf
from puma_ui.modules.run_control.models import machine_setup_errors
from puma_ui.qt_compat import QApplication, QFileDialog, QMessageBox


class NanoPointDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "mca.rlf"
        warning = patch.object(QMessageBox, "warning")
        self.warning = warning.start()
        self.addCleanup(warning.stop)

    def setup_page(self):
        setup = TestsSetupDialog(
            [default_test(1)], wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True,
        )
        self.addCleanup(setup.deleteLater)
        return setup

    def test_design_prerequisites_in_import_dialog(self):
        setup = self.setup_page()
        setup._care_areas()
        page = setup.care_area_page
        dialog = CareAreaImportDialog("Random", page)
        dialog.import_type.setCurrentText(NP_DESIGN)
        self.assertFalse(dialog.ok_button.isEnabled())
        self.assertIn("Entire Die", dialog.requirements.text())
        page._entire_die()
        self.assertIn("PDA", page._import_issue(NP_DESIGN))
        page.advanced_groups.cellWidget(0, 2).setCurrentText("Include")
        self.assertEqual(page._import_issue(NP_DESIGN), "")
        group = page.state["groups"][0]
        group.update(name="Renamed", enabled=False)
        self.assertIn("PDA", page._import_issue(NP_DESIGN))
        group["enabled"] = True
        self.assertEqual(page._import_issue(NP_DESIGN), "")
        for mode in ["No Test", "Array", "Test", None]:
            self.assertIn("Random", nanopoint_care_issue(mode, [group], adding=NP_DESIGN))
        for loaded, aligned in [(True, False), (False, False)]:
            setup.update_wafer_context(
                wafer_loaded=loaded, wafer_aligned=aligned, wafer_geometry_defined=True,
            )
            self.assertIn("align", page._import_issue(NP_DESIGN))
            dialog._accept()
            self.assertIn("align", self.warning.call_args.args[-1])

    def test_mixed_import_preserves_mapping_and_requires_registration(self):
        self.path.write_text(json.dumps({"design_files": [
            {"inspection_step": "Metal", "layout": "a.gds", "layer_mapping": {
                "7": {"name": "Logic", "cag_code": 12, "areas": [[0.1, 0.2, 0.2, 0.3]]},
                "9": "Memory"}},
            {"inspection_step": "Metal", "layout": "b.gds", "cag_mapping": {"4": "Logic"}},
            {"inspection_step": "Via", "layout": "c.gds", "layer_mapping": {"1": "Logic"}},
        ]}), encoding="utf-8")
        self.assertEqual(care_area_file_metadata(self.path), {"Metal": ["Logic", "Memory"], "Via": ["Logic"]})
        self.assertEqual(read_rlf(self.path)["Metal"]["Memory"]["areas"], [])
        setup = self.setup_page()
        setup.matrix.cellWidget(0, 1).setCurrentText("Mixed")
        setup._care_areas()
        page = setup.care_area_page
        page._entire_die()
        page.advanced_groups.cellWidget(0, 2).setCurrentText("Include")

        def choose(dialog):
            dialog.import_type.setCurrentText(NP_DESIGN)
            self.assertTrue(dialog.browse_button.isEnabled())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
                dialog._browse()
            self.assertEqual(dialog.selected_groups(), ["Logic"])
            dialog._accept()
            return dialog.result()

        with patch.object(CareAreaImportDialog, "exec", choose):
            page._import_group()
        self.warning.assert_not_called()
        self.assertIn("coexist", page._import_issue(NP_IMAGE))
        page.group_clipboard = {"kind": NP_IMAGE, "name": "Image"}
        page._paste_group()
        self.assertIn("coexist", self.warning.call_args.args[-1])
        self.assertEqual(len(page.state["groups"]), 2)
        page._finish(False)
        self.assertEqual(setup.tests[0]["mode"], "Mixed")
        setup.matrix.cellWidget(0, 1).setCurrentText("Random")
        group = setup.tests[0]["care_areas"]["groups"][1]
        self.assertEqual(group["kind"], NP_DESIGN)
        self.assertEqual(group["cag_code"], 12)
        self.assertEqual(group["areas"], [[0.1, 0.2, 0.2, 0.3]])
        self.assertFalse(group["registered"])
        self.assertFalse(group["verified"])
        self.assertEqual(group["design_mappings"], [
            {"layout": "a.gds", "layer": "7"}, {"layout": "b.gds", "layer": "4"},
        ])

    def test_finish_rechecks_pda_and_overwrite_targets(self):
        setup = self.setup_page()
        other = default_test(2)
        other["mode"] = "Array"
        setup.tests.append(other)
        setup._care_areas()
        page = setup.care_area_page
        page._entire_die()
        page._append_group(NP_DESIGN)
        page._finish(False)
        self.assertIn("PDA", self.warning.call_args.args[-1])
        page.state["groups"][0]["pda_care_area"] = True
        page._finish(True)
        self.assertIn("Random", self.warning.call_args.args[-1])
        self.assertIsNone(page.result_state)
        self.assertFalse(other["care_areas"]["groups"])

    def test_bad_rlf_cannot_reuse_previous_selection(self):
        dialog = CareAreaImportDialog("Random")
        self.addCleanup(dialog.deleteLater)
        dialog.import_type.setCurrentText(NP_DESIGN)
        self.path.write_text('{"layout":"a.gds","layer_mapping":{"2":"Logic"}}', encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            dialog._browse()
            self.assertEqual(dialog.selected_groups(), ["Logic"])
            self.path.write_bytes(b"\x00\xff")
            dialog._browse()
        self.assertIn("Unsupported RLF", self.warning.call_args.args[-1])
        self.assertEqual(dialog.selected_groups(), [])
        self.assertFalse(dialog.path.text())

    def test_exclusion_and_loaded_recipe_are_test_local(self):
        design, image = default_test(1), default_test(2)
        groups = [
            {"name": "Entire Die", "kind": "CA", "areas": [[0, 0, 1, 1]], "pda_care_area": True},
            {"name": "Layout", "kind": NP_DESIGN},
        ]
        design["care_areas"]["groups"] = groups
        other = {"name": "Image", "kind": NP_IMAGE, "enabled": False}
        image["care_areas"]["groups"] = [other]
        recipe = {"tests": [design, image]}
        self.assertIn("coexist", nanopoint_care_issue("Random", [other], adding=NP_DESIGN))
        selected = [design["name"], image["name"]]
        self.assertNotIn("coexist", str(machine_setup_errors(recipe, selected)))
        groups[0]["pda_care_area"] = False
        self.assertIn("PDA", str(validate_test(design)))
        self.assertIn("PDA", str(machine_setup_errors(recipe, selected)))
        groups.append(other)
        self.assertIn("coexist", str(validate_test(design)))
        self.assertIn("coexist", str(machine_setup_errors(recipe, selected)))
        self.assertNotIn("coexist", str(machine_setup_errors(recipe, [image["name"]])))

    def test_xml_mapping_and_rejection_of_invalid_rlf(self):
        self.path.write_text(
            '<RLF><DesignFile step="S" layout="a.gds"><Layer id="7" cag="Logic" code="12">'
            '<Area x="0.1" y="0.2" width="0.2" height="0.3"/></Layer></DesignFile></RLF>',
            encoding="utf-8",
        )
        group = read_rlf(self.path)["S"]["Logic"]
        self.assertEqual(group["design_mappings"], [{"layout": "a.gds", "layer": "7"}])
        self.assertEqual(group["areas"], [[0.1, 0.2, 0.2, 0.3]])
        for data in (b"\xff\x00", b'{"layout":"a"}', b"<RLF/>",
                     b'{"layout":"a","layer_mapping":{"1":{"name":"Bad","areas":[[0,0,2,1]]}}}'):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                care_area_file_metadata(self.path)

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules.care_area_components import check_die_size, read_component
from puma_ui.modules.inspection_tests.care_areas import CareAreaImportDialog, CareAreasDialog
from puma_ui.modules.inspection_tests.dialog import default_test
from puma_ui.modules.recipe_lifecycle import InsertComponentDialog
from puma_ui.modules.xp_offline.gds2ca import apply_component_to_recipe, generate_care_area_component, parse_config_csv
from puma_ui.qt_compat import QApplication, QDialog, QFileDialog, QMessageBox, Qt
from puma_ui.recipe_store import RecipeStore


class CareAreaComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "layout.json"
        self.groups = [dict(name="Core", areas=[[.2, .2, .5, .5]], cag_code=12),
                       dict(name="Mask", kind="DCA", areas=[[.3, .3, .1, .15]])]
        self.page = CareAreasDialog({"groups": [{"name": "Original", "kind": "CA", "areas": []}]},
                                    wafer_map={"die_pitch_width": 5000, "die_pitch_height": 8000})
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.show()
        process_events()
        self.warning = self.enterContext(patch.object(QMessageBox, "warning"))

    def load(self, dialog):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            dialog._browse()

    def test_matching_step_import_only_selected_geometry_and_undo(self):
        self.path.write_text(json.dumps({"inspection_steps": {
            "Other": {"die_size_um": [7000, 9000], "groups": self.groups},
            "Metal": {"die_size_um": [5001, 7999], "groups": self.groups}}}))
        def choose(dialog):
            self.load(dialog)
            dialog._accept()
            self.assertEqual(dialog.result(), QDialog.Rejected)
            self.assertIn("Die size mismatch", self.warning.call_args.args[-1])
            dialog.step_picker.setCurrentIndex(1)
            self.assertEqual(dialog.step.text(), "Metal")
            self.assertEqual(dialog.selected_groups(), ["Core", "Mask"])
            dialog.groups.item(1, 0).setCheckState(Qt.Unchecked)
            self.assertEqual(dialog.selected_groups(), ["Core"])
            dialog._accept()
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            click(self.page.group_buttons["Import"])
        self.assertEqual(self.warning.call_count, 1)
        original, group = self.page.state["groups"]
        self.assertEqual(original["name"], "Original")
        self.assertEqual(group["areas"], self.groups[0]["areas"])
        self.assertEqual(group["cag_code"], 12)
        self.assertFalse(group["registered"])
        self.assertEqual(self.page.state["die_size_um"], [5000, 8000])
        click(self.page.undo_button)
        self.assertEqual(self.page.state["groups"], [original])
        click(self.page.redo_button)
        self.assertEqual(len(self.page.state["groups"]), 2)

    def test_parent_checks_both_axes_even_when_dialog_accept_is_bypassed(self):
        before = deepcopy(self.page.state)
        def choose(dialog):
            self.load(dialog)
            return QDialog.Accepted
        with patch.object(CareAreaImportDialog, "exec", choose):
            for size in ([4998.99, 8000], [5000, 8001.01], [0, 8000], [5000], ["nan", 8000]):
                self.warning.reset_mock()
                self.path.write_text(json.dumps(dict(die_size_um=size, groups=self.groups)))
                self.page._import_group("Care Area Component")
                self.warning.assert_called_once()
                self.assertIn("die size", self.warning.call_args.args[-1].lower())
                self.assertEqual(self.page.state, before)
                self.assertFalse(self.page.changed)
                self.assertFalse(self.page.canvas.history)

    def test_xml_die_size_and_real_rectangles(self):
        self.path = self.path.with_suffix(".xml")
        xml = ('<Component xmlns="urn:ca"><DieSize width="5000" height="8000"/>'
               '<CareAreaGroup name="KeepOut" kind="DCA" step="M1">'
               '<Rect x="0.1" y="0.2" width="0.6" height="0.25"/></CareAreaGroup></Component>')
        self.path.write_text(xml)
        def choose(dialog):
            self.load(dialog)
            dialog._accept()
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group()
        self.warning.assert_not_called()
        group = self.page.state["groups"][-1]
        self.assertEqual(group["areas"], [[.1, .2, .6, .25]])
        self.assertEqual(group["threshold"], "Do Not Inspect")
        self.path.write_text(xml.replace('width="5000"', 'width="4500"'))
        with self.assertRaisesRegex(ValueError, "Die size mismatch"):
            read_component(self.path, "M1", ["KeepOut"], (5000, 8000))

    def test_saved_bundle_import_and_bad_file_does_not_reuse_previous_groups(self):
        store = RecipeStore(self.path.with_name("recipes.json"), default_recipes=[])
        self.page.recipe_store = store
        care = dict(die_size_um=[5000, 8000], groups=self.groups)
        store.save_component_bundle("Source", store.new_recipe(), {"1-Care Area": care})
        def choose(dialog):
            dialog.browser.files.setCurrentCell(0, 0)
            self.assertEqual(dialog.step.text(), "1-Care Area")
            self.assertEqual(dialog.groups.rowCount(), 2)
            self.assertEqual(dialog.selected_groups(), ["Core", "Mask"])
            dialog._accept()
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group("Care Area Component")
        self.warning.assert_not_called()
        self.assertEqual([g["name"] for g in self.page.state["groups"]], ["Original", "Core", "Mask"])
        dialog = CareAreaImportDialog("Random", self.page)
        dialog.saved.setCurrentText("Source")
        dialog.saved.setCurrentIndex(0)
        self.path.write_text("{")
        self.load(dialog)
        self.warning.assert_called_once()
        self.assertFalse(dialog.selected_groups())
        self.assertFalse(dialog.path.text())

    def test_component_browser_filters_and_imports_editable_groups_with_target_r1(self):
        store = RecipeStore(self.path.with_name("library.json"), default_recipes=[])
        self.page.recipe_store = store
        self.groups[0].update(threshold="R7", name="Original")
        self.groups[0]["areas"].append([.25, .25, .08, .08, "DCA"])
        self.groups.append(dict(name="Exclude", threshold="Do Not Inspect", areas=[[.1, .2, .1, .1]]))
        data = {"1-Care Area": dict(die_size_um=[5000, 8000], groups=self.groups)}
        source = dict(store.new_recipe(), device="123", step="Metal", approval="Engineering")
        store.save_component_bundle("Draft", source, data)
        store.save_component_bundle("Released", dict(source, approval="Production"), data)
        store.save_component_bundle("Other", dict(source, device="456"), data)
        def choose(dialog):
            dialog.show()
            process_events()
            self.assertEqual(dialog.windowTitle(), "Open Recipe Component - Care Area")
            browser = dialog.browser
            self.assertEqual(browser.tree.topLevelItem(0).childCount(), 2)
            self.assertEqual(browser.files.rowCount(), 2)
            browser.files.setCurrentCell(0, 0)
            browser.latest_production.click()
            self.assertFalse(dialog.selected_groups())
            self.assertFalse(dialog.path.text())
            self.assertEqual(browser.files.rowCount(), 1)
            table = browser.files
            QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                             table.visualItemRect(table.item(0, 0)).center())
            self.assertEqual(browser.recipe_component.text(), "Released")
            self.assertEqual(browser.step_id.text(), "Metal")
            self.assertEqual(table.item(0, 2).text(), "Production")
            click(dialog.ok_button)
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group("Care Area Component")
        self.warning.assert_not_called()
        original, core, mask, exclude = self.page.state["groups"]
        self.assertEqual(original["name"], "Original")
        self.assertEqual(core["name"], "Original 2")
        self.assertEqual(core["areas"], self.groups[0]["areas"])
        self.assertEqual(core["threshold"], "R1")
        self.assertIn("R1", self.page.state["expansion_order"])
        self.assertEqual([g["threshold"] for g in (mask, exclude)], ["Do Not Inspect"] * 2)
        self.page.groups.selectRow(1)
        click(self.page.group_buttons["Edit"])
        self.assertTrue(self.page.area_started)
        click(self.page.finish_area_button)
        self.page.groups.selectRow(2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(self.page.group_buttons["Delete"])
        self.assertEqual([g["name"] for g in self.page.state["groups"]], ["Original", "Original 2", "Exclude"])

    def test_component_uses_existing_r1_and_does_not_change_source_or_target_thresholds(self):
        self.groups[0]["threshold"] = "R9"
        self.page.state["thresholds"].append({"name": "R1", "threshold": 74})
        before = deepcopy(self.page.state["thresholds"])
        self.path.write_text(json.dumps(dict(die_size_um=[5000, 8000], groups=self.groups)))
        def choose(dialog):
            self.load(dialog)
            dialog._accept()
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group("Care Area Component")
        self.assertEqual(self.page.state["thresholds"], before)
        self.assertEqual(self.page.state["groups"][1]["threshold"], "R1")
        self.assertEqual(self.page.state["groups"][2]["threshold"], "Do Not Inspect")
        self.assertEqual(json.loads(self.path.read_text())["groups"], self.groups)

    def test_legacy_file_reports_missing_size_and_keeps_normalized_areas(self):
        self.path.write_text(json.dumps({"groups": self.groups}))
        def choose(dialog):
            self.load(dialog)
            dialog._accept()
            return dialog.result()
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group()
        self.warning.assert_not_called()
        self.assertTrue(self.page.area_warning.isVisible())
        self.assertIn("no die size", self.page.warning_text.text())
        self.assertEqual(self.page.state["groups"][1]["areas"], self.groups[0]["areas"])
        self.assertEqual(self.page.state["groups"][2]["kind"], "DCA")

    def test_filter_after_external_file_clears_selection_and_cancel_keeps_target(self):
        self.path.write_text(json.dumps(dict(die_size_um=[5000, 8000], groups=self.groups)))
        before = deepcopy(self.page.state)
        def choose(dialog):
            self.load(dialog)
            self.assertEqual(dialog.selected_groups(), ["Core", "Mask"])
            dialog.browser.latest_production.click()
            self.assertFalse(dialog.selected_groups())
            self.assertFalse(dialog.path.text())
            return QDialog.Rejected
        with patch.object(CareAreaImportDialog, "exec", choose):
            self.page._import_group()
        self.assertEqual(self.page.state, before)
        self.assertFalse(self.page.canvas.history)

    def test_insert_component_rejects_mismatch_for_care_component_and_whole_test(self):
        store = RecipeStore(self.path.with_name("recipes.json"), default_recipes=[])
        recipe = dict(store.new_recipe(), tests=[default_test(1)],
                      wafer_map=dict(die_pitch_width=5000, die_pitch_height=8000))
        care = dict(die_size_um=[5000, 7000], groups=self.groups)
        store.save_component_bundle("Wrong", store.new_recipe(),
                                    {"1-Care Area": care, "Test 1": dict(default_test(1), care_areas=care)})
        for key in ("1-Care Area", "Test 1"):
            dialog = InsertComponentDialog(store, recipe)
            self.addCleanup(dialog.deleteLater)
            dialog._add_test()
            row = dialog._component_names().index(key)
            dialog.component_combos[row].setCurrentText("Wrong")
            dialog._insert()
            self.assertIn("Die size mismatch", dialog.table.item(row, 2).text())
            self.assertIsNone(dialog.result_recipe)

    def test_gds2ca_size_and_configurable_tolerance(self):
        config = parse_config_csv("DieWidthUm,5000\nDieHeightUm,8200\n")
        component = generate_care_area_component(b"layout", config=config, use_default_data=True)
        recipe = dict(wafer_map=dict(die_pitch_width=5000, die_pitch_height=8000), tests=[{}])
        with self.assertRaisesRegex(ValueError, "Die size mismatch"):
            apply_component_to_recipe(recipe, component)
        self.assertEqual(recipe["tests"], [{}])
        self.assertTrue(check_die_size((5000, 8200), (5000, 8000), 200))
        self.path.write_text(json.dumps(component))
        with self.assertRaisesRegex(ValueError, "Die size mismatch"):
            read_component(self.path, "Current Step", ["Default"], (5000, 8000))

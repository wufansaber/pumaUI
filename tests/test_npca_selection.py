import json
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest
from puma_ui.main_window import PumaMainWindow

from puma_ui.modules import stage_link
from puma_ui.modules.design_based_binning import DesignRegistrationDialog
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.npca import (
    CareAreaGroupsBrowser, DesignFileBrowser, NPCASelectionDialog,
)
from puma_ui.modules.nanopoint_design import NP_DESIGN, read_npca
from puma_ui.qt_compat import QApplication, QDialog, QFileDialog, QMessageBox, QPointF, Qt
from puma_ui.recipe_store import RecipeStore


class NPCASelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "Chip.v2.p.mcarlf"
        self.path.write_text(json.dumps({
            "device": "Chip", "version": "2.0", "design_files": [
                {"layout": "first.gds", "inspection_step": "Metal",
                 "layer_mapping": {"1": {"name": "A", "areas": [[0.1, 0.1, 0.2, 0.2]]}, "2": "B"}},
                {"layout": "second.gds", "inspection_step": "Via", "cag_mapping": {"1": "C"}},
            ],
        }), encoding="utf-8")
        self.setup = TestsSetupDialog(
            [default_test(1), default_test(2)], wafer_loaded=True, wafer_aligned=True,
            recipe_device="Chip", design_registration={"rdf_file": "Ref.rlf", "registered": True},
        )
        self.addCleanup(self.setup.deleteLater)
        self.page = self._page(0)
        warning = patch.object(QMessageBox, "warning")
        self.warning = warning.start()
        self.addCleanup(warning.stop)

    def _page(self, index):
        self.setup.current_test = index
        self.setup._care_areas()
        page = self.setup.care_area_page
        if not page.state["groups"]:
            page._entire_die()
            page.advanced_groups.cellWidget(0, 2).setCurrentText("Include")
        return page

    def test_device_step_preview_and_failed_browse(self):
        browser = DesignFileBrowser("Chip", [100, 200], [], self.page)
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(self.path)], "")):
            browser._browse()
        self.assertEqual(browser.table.item(0, 1).text(), "2.0")
        self.assertIn("A", browser.preview.groups)
        browser.step.setCurrentText("Via")
        self.assertEqual(list(browser.preview.groups), ["C"])
        browser._accept()
        self.assertEqual(browser.selected_file["step"], "Via")
        wrong = DesignFileBrowser("Other", [100, 200], [read_npca(self.path)], self.page)
        self.assertFalse(wrong.ok_button.isEnabled())
        self.path.write_bytes(b"\x00\xff")
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(self.path)], "")):
            browser._browse()
        self.assertFalse(browser.ok_button.isEnabled())
        self.assertFalse(browser.preview.groups)

    def test_import_menu_register_custom_and_recipe_round_trip(self):
        def open_browser(browser):
            with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(self.path)], "")):
                browser._browse()
            browser._accept()
            return browser.result()

        def custom(browser):
            browser.name.setText("Custom A and C")
            browser.groups.item(2).setCheckState(Qt.Checked)
            browser._accept()
            return browser.result()

        def select(dlg):
            with patch.object(DesignFileBrowser, "exec", open_browser):
                dlg._open()
            self.assertEqual(dlg.selected_groups(), ["A", "B"])
            dlg._toggle_all()
            self.assertEqual(dlg.selected_groups(), [])
            dlg._toggle_all()
            dlg.groups.item(1, 1).setCheckState(Qt.Unchecked)
            dlg.step.setCurrentText("Via")
            self.assertEqual(dlg.selected_groups(), ["C"])
            dlg.step.setCurrentText("Metal")
            self.assertEqual(dlg.selected_groups(), ["A"])
            with patch.object(CareAreaGroupsBrowser, "exec", custom):
                dlg._custom()
            self.assertEqual(dlg.selected_groups(), ["A", "C"])
            dlg._register()
            return dlg.result()

        actions = {a.text(): a for a in self.page.group_buttons["Import"].menu().actions()}
        with patch.object(NPCASelectionDialog, "exec", select):
            actions[NP_DESIGN].trigger()
        reg = self.page.registration_page
        self.assertIs(self.page.pages.currentWidget(), reg)
        self.assertFalse(reg.isWindow())
        self.assertFalse(reg.actions["Align"].isEnabled())
        self.assertFalse(reg.actions["Finish"].isEnabled())
        for x, y in ((430, 500), (2200, 3500)):
            reg.pick_design(QPointF(x, y))
            reg.actions["Mark Site >>"].click()
            reg.pick_wafer(QPointF(x + 8, y + 12))
            reg.actions["Mark Site >>"].click()
            reg.actions["Mark Site >>"].click()
        reg.actions["Align"].click()
        self.assertFalse(reg.actions["Verify"].isEnabled())
        reg.actions["Lock"].click()
        reg.pick_design(QPointF(50, 60))
        self.assertEqual(reg.wafer.stage, QPointF(58, 72))
        reg.actions["Verify"].click()
        self.assertTrue(reg.actions["Finish"].isEnabled())
        reg.overlay.setChecked(False)
        self.assertFalse(reg.actions["Finish"].isEnabled())
        reg.overlay.setChecked(True)
        reg.actions["Verify"].click()
        reg.actions["Finish"].click()
        self.assertIs(self.page.pages.currentWidget(), self.page.editor_page)
        dlg = self.page.findChild(NPCASelectionDialog)
        self.assertEqual(dlg.selected_groups(), ["A", "C"])
        self.assertEqual(dlg.table.item(0, 2).checkState(), Qt.Checked)
        self.assertFalse(dlg.table.item(0, 2).flags() & Qt.ItemIsUserCheckable)
        dlg._accept()
        self.warning.assert_not_called()
        self.assertEqual([g["name"] for g in self.page.state["groups"]], ["Entire Die", "A", "C"])
        self.assertFalse(self.setup.npca_files)
        self.page._finish(False)
        group = self.setup.tests[0]["care_areas"]["groups"][1]
        self.assertTrue(group["registered"])
        self.assertFalse(group["verified"])
        self.assertEqual(group["registration"]["rdf_sites"][0], [430, 500])
        self.assertEqual(group["registration"]["transform"], [1, 0, 0, 1, 8, 12])
        self.assertTrue(group["registration"]["registration_verified"])
        self.assertEqual(group["inspection_step"], "Custom A and C")
        second = self._page(1)
        dialog = NPCASelectionDialog(second)
        self.assertIn("Test 1", dialog.used_by.text())
        self.assertEqual(dialog.selected_groups(), ["A", "C"])
        store_path = self.root / "recipes.json"
        second.reject()
        self.setup._finish()
        store = RecipeStore(store_path)
        with patch("puma_ui.main_window.RecipeStore", return_value=store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        window._set_current_recipe(dict(store.new_recipe(), device="Chip"))
        window._apply_tests_setup(self.setup)
        saved = store.save_recipe(window.current_recipe)
        self.path.rename(self.root / "archive")
        reopened = RecipeStore(store_path).get_recipe(saved["id"])
        self.assertEqual(reopened["npca_files"], self.setup.npca_files)
        self.assertEqual(reopened["tests"][0]["care_areas"]["groups"][1], group)

    def test_registration_cancel_resume_and_alignment_loss(self):
        self.setup.show()
        self.app.processEvents()
        previous = stage_link.current_stage()
        self.addCleanup(stage_link.publish, *previous)
        self.page.npca_files = [read_npca(self.path)]
        with patch.object(NPCASelectionDialog, "exec", lambda dlg: dlg.REGISTER):
            self.page._import_npca()
        reg = self.page.registration_page
        reg.pick_wafer(QPointF(320, 480))
        self.assertEqual(stage_link.current_stage(), (320, 480))
        reg.actions["Cancel"].click()
        self.assertEqual(stage_link.current_stage(), previous)
        selector = self.page.findChild(NPCASelectionDialog)
        self.assertTrue(selector.isVisible())
        self.assertFalse(selector.record["registration"])
        selector.register_button.click()
        self.assertIsNotNone(self.page.registration_page)
        self.page.update_access("Align first", False)
        self.assertIsNone(self.page.registration_page)
        self.assertFalse(selector.isVisible())
        self.assertFalse(self.page.npca_files[0]["registration"])

    def _correct_group(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        record = read_npca(self.path)
        record["registration"] = {"rdf_sites": [[155, 230]]}
        self.page.npca_files = [record]
        self.page._append_group(NP_DESIGN)
        group = self.page.state["groups"][-1]
        group.update(name="A", npca_path=record["path"], inspection_step="Metal",
                     registration_source="Manual", registration=deepcopy(record["registration"]),
                     areas=[[.15, .18, .2, .2], [.5, .6, .1, .1]], verified=False)
        self.page._refresh()
        self.setup.show()
        self.app.processEvents()
        register = self.page.group_buttons["Register"]
        self.assertTrue(register.isEnabled())
        self.assertEqual(register.text(), "Register/Verify")
        self.assertEqual([a.text() for a in register.menu().actions()], ["Register", "Verify"])
        register.menu().actions()[0].trigger()
        self.app.processEvents()
        self.assertIsNone(self.page.registration_page)
        self.assertIs(self.page.pages.currentWidget(), self.page.editor_page)
        self.assertFalse(self.page.right_panes.isEnabled())
        self.assertFalse(self.page.finish_button.isEnabled())
        return group, self.page.correction

    def _snap(self, x, y):
        canvas = self.page.canvas
        point = QPointF(*canvas._to_view(x, y)).toPoint()
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, point)
        QTest.keyRelease(canvas, Qt.Key_Control)
        self.app.processEvents()
        return canvas.stage_position

    def test_npca_correct_two_sites_snap_and_finish(self):
        group, panel = self._correct_group()
        before = deepcopy(self.page.state)
        files = deepcopy(self.page.npca_files)
        self.assertFalse(panel.done_button.isEnabled())
        self.assertFalse(panel.back_button.isEnabled())
        self.assertEqual(panel.mark_button.text(), "Mark NPDCA Site")
        self.assertEqual(self._snap(.104, .104), (.15, .18))
        panel.mark_button.click()
        self.assertEqual(panel.mark_button.text(), "Mark Design Site")
        self.assertFalse(panel.done_button.isEnabled())
        self.page.canvas.view_center = (.2, .2)
        self.page.set_zoom_percent(200)
        self.assertEqual(self._snap(.148, .17), (.1, .1))
        panel.mark_button.click()
        self.assertFalse(panel.mark_button.isEnabled())
        self.assertTrue(panel.done_button.isEnabled())
        self.assertEqual(self.page.state, before)
        self.assertAlmostEqual(panel.preview["areas"][1][0], .45)
        self.assertAlmostEqual(panel.preview["areas"][1][1], .52)
        panel.done_button.click()
        self.assertTrue(self.page.finish_button.isEnabled())
        self.assertTrue(self.page.right_panes.isEnabled())
        self.assertEqual(group["status"], "OK")
        self.assertTrue(group["verified"])
        self.assertEqual(group["registration"], before["groups"][-1]["registration"])
        self.assertEqual(self.page.state["groups"][0], before["groups"][0])
        self.assertEqual(self.page.npca_files, files)
        self.page.finish_button.click()
        saved = self.setup.tests[0]["care_areas"]["groups"][-1]
        self.assertEqual(saved["npca_correction"]["np_site"], [.15, .18])
        self.assertEqual(saved["npca_correction"]["design_site"], [.1, .1])
        self.assertAlmostEqual(saved["areas"][0][0], .1)
        self.assertAlmostEqual(saved["areas"][0][1], .1)

    def test_npca_correction_back_invalid_move_and_cancel(self):
        old_stage = stage_link.current_stage()
        group, panel = self._correct_group()
        before = deepcopy(group)
        self.page.canvas.set_stage_position(.8, .9)
        panel.mark_button.click()
        self.assertIsNone(panel.np_site)
        self._snap(.15, .18)
        panel.mark_button.click()
        self.page.canvas.set_stage_position(.99, .99)
        panel.mark_button.click()
        self.assertIn("outside the die", panel.instruction.text())
        self.assertFalse(panel.done_button.isEnabled())
        self._snap(.12, .11)
        panel.mark_button.click()
        panel.back_button.click()
        self.assertFalse(panel.done_button.isEnabled())
        self.assertIsNone(panel.preview)
        panel.back_button.click()
        self.assertEqual(self.page.canvas.stage_position, (.15, .18))
        self.assertIsNone(panel.np_site)
        self.page.set_zoom_percent(400)
        panel.cancel_button.click()
        self.assertEqual(self.page.canvas.zoom, 1)
        self.assertEqual(stage_link.current_stage(), old_stage)
        self.assertEqual(group, before)
        self.assertIsNone(self.page.correction)
        self.assertTrue(self.page.finish_button.isEnabled())
        self.page.groups.selectRow(0)
        self.assertIsNone(self.page.group_buttons["Register"].menu())

    def test_npca_correction_access_lost_discards_preview(self):
        group, panel = self._correct_group()
        before = deepcopy(group)
        panel.mark_button.click()
        self._snap(.1, .1)
        panel.mark_button.click()
        self.page.update_access("", True)
        self.assertFalse(self.page.finish_button.isEnabled())
        self.page.update_access("Load a wafer.", False)
        self.assertIsNone(self.page.canvas.correction)
        self.assertFalse(self.page.finish_button.isEnabled())
        self.assertEqual(group, before)

    def test_registration_strategy_changes_and_linked_group_correction(self):
        def one_site(dialog):
            dialog.pitch_width.setValue(5100)
            dialog.pitch_height.setValue(16600)
            return QDialog.Accepted

        def offsets(dialog):
            dialog.strategy.setCurrentText("Design Offsets and Scales")
            dialog.offset_x.setValue(9)
            dialog.scale_y.setValue(1.01)
            return QDialog.Accepted

        record = read_npca(self.path)
        self.page.npca_files = [record]
        self.page._append_group(NP_DESIGN)
        group = self.page.state["groups"][-1]
        group.update(npca_path=record["path"], name="A", registered=False, verified=False)
        self.page._register_group()
        reg = self.page.registration_page
        with patch.object(DesignRegistrationDialog, "exec", one_site):
            reg._advanced()
        reg.units.setCurrentIndex(1)
        reg.fields[0].setValue(155)
        reg.fields[1].setValue(230)
        reg._goto()
        reg.actions["Mark Site >>"].click()
        reg.pick_wafer(QPointF(255, 330))
        reg.actions["Mark Site >>"].click()
        reg.actions["Mark Site >>"].click()
        reg.actions["Align"].click()
        self.assertEqual(reg.alignment.map(QPointF(0, 0)), QPointF(100, 100))
        reg.actions["Lock"].click()
        reg.actions["Verify"].click()
        reg.actions["Finish"].click()
        self.assertTrue(group["registered"])
        group["verified"] = True
        self.page._register_group()
        reg = self.page.registration_page
        self.assertEqual(reg.state["rdf_sites"], [[155, 230]])
        self.assertFalse(reg.actions["Finish"].isEnabled())
        with patch.object(DesignRegistrationDialog, "exec", offsets):
            reg._advanced()
        self.assertFalse(reg.actions["Mark Site >>"].isEnabled())
        self.assertFalse(reg.state["rdf_sites"])
        for name in ("Align", "Lock", "Verify", "Finish"):
            reg.actions[name].click()
        self.assertFalse(group["verified"])
        self.assertEqual(group["registration"]["scale_y"], 1.01)
        self.assertEqual(group["registration"]["transform"][4], reg.origin[0]+9)

    def test_registration_navigation_distance_and_remarking(self):
        self.page._start_registration(read_npca(self.path))
        reg = self.page.registration_page
        self.assertEqual(len(list(reg.rectangles())), 1)
        reg.layers.item(0).setCheckState(Qt.Unchecked)
        self.assertFalse(list(reg.rectangles()))
        reg.rotation.setCurrentText("90")
        reg.design.zoom_to(2)
        reg.design.pick(reg.design.transform().map(QPointF(300, 500)))
        self.assertAlmostEqual(reg.design.point.x(), 300)
        for x in (300, 340):
            reg.pick_design(QPointF(x, 500))
            reg._mark_site()
            reg.pick_wafer(QPointF(x, 500))
            reg._mark_site()
            reg._mark_site()
        reg._align()
        self.assertIn("far apart", reg.message.text())
        self.assertFalse(reg.actions["Lock"].isEnabled())
        reg.actions["<< Prev"].click()
        reg.pick_wafer(QPointF(2200, 2100))
        reg._mark_site()
        reg._align()
        self.assertTrue(reg.actions["Lock"].isEnabled())
        reg._mark_site()
        self.assertFalse(reg.actions["Lock"].isEnabled())
        self.assertFalse(reg.actions["Finish"].isEnabled())

    def test_old_recipe_recovers_embedded_groups_without_reopening_detached_files(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [
            {"name": "Legacy", "kind": NP_DESIGN, "source": "missing.rlf", "inspection_step": "Via",
             "areas": [[.1, .2, .3, .4]], "cag_code": 7, "registration_source": "Recipe"}
        ]
        old = TestsSetupDialog([test])
        self.addCleanup(old.deleteLater)
        self.assertEqual(old.npca_files[0]["steps"]["Via"]["Legacy"]["cag_code"], 7)
        self.assertNotIn("npca_path", test["care_areas"]["groups"][0])
        detached = TestsSetupDialog([test], npca_files=[])
        self.addCleanup(detached.deleteLater)
        self.assertEqual(detached.npca_files, [])

    def test_registration_sources_and_remove_are_staged(self):
        other = self.root / "second.rdf"
        other.write_text('{"device":"Chip","layout":"b","cag_mapping":{"4":"D"}}')
        self.page.npca_files = [read_npca(self.path), read_npca(other)]
        dlg = NPCASelectionDialog(self.page)
        dlg.table.cellWidget(0, 1).setCurrentText("Ref.rlf")
        self.assertTrue(dlg.record["registration"])
        self.assertFalse(dlg.register_button.isEnabled())
        self.assertIsNone(self.page.npca_files[0]["registration"])
        dlg.table.selectRow(1)
        self.assertEqual(dlg.selected_groups(), ["D"])
        dlg.table.selectRow(0)
        dlg.table.cellWidget(0, 1).setCurrentText("Manual")
        self.assertIsNone(dlg.record["registration"])
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes, QMessageBox.Yes]):
            dlg._remove()
            self.assertEqual(len(dlg.files), 2)
            dlg._remove()
            self.assertEqual(len(dlg.files), 1)
            self.assertFalse(dlg.selected_groups())
            dlg._remove()
            self.assertFalse(dlg.files)
        dlg.reject()
        self.assertEqual(len(self.page.npca_files), 2)
        self.assertTrue(self.path.exists())
        self.assertTrue(other.exists())

    def test_correction_and_removal_propagate_only_after_finish(self):
        record = read_npca(self.path)
        self.page.npca_files = [record]
        self.page._append_group(NP_DESIGN)
        group = self.page.state["groups"][-1]
        group.update(name="A", npca_path=str(self.path), registration_source="Manual",
                     registration=None, registered=False, verified=False, areas=[[0, 0, .1, .1]])
        self.page._finish(False)
        second = self._page(1)
        second.npca_files[0]["registration"] = {"np_site": [.3, .4], "design_site": [.5, .6]}
        first_group = self.setup.tests[0]["care_areas"]["groups"][1]
        self.assertFalse(first_group["registered"])
        second._finish(False)
        self.assertTrue(first_group["registered"])
        self.assertFalse(first_group["verified"])

        def remove(dlg):
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                dlg._remove()
            dlg._accept()
            return dlg.result()

        second = self._page(1)
        with patch.object(NPCASelectionDialog, "exec", remove):
            second._import_group(NP_DESIGN)
        second._finish(False)
        self.assertFalse(self.setup.npca_files)
        self.assertNotIn("npca_path", first_group)
        self.assertEqual(first_group["areas"], [[0, 0, .1, .1]])
        self.assertTrue(self.path.exists())

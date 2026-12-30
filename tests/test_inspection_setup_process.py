"""Chapter 4 setup, from an empty test matrix through recipe reloading."""
import math
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from puma_ui import theme
from puma_ui.demo_content import demo_recipe, prepare_loaded_recipe
from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.die_grid import wafer_coverage, wafer_layers_coverage
from puma_ui.modules.image_display.dialog import AdvancedOpticsDialog
from puma_ui.modules.inspection_tests.nef import NuisanceFilterSetupDialog
from puma_ui.modules.inspection_tests.segmentation import SegmentationImageGrabDialog, SegmentationSetupDialog
from puma_ui.qt_compat import QPointF
from puma_ui.modules.inspection_tests.dialog import (
    CareAreasDialog, LightTrainingDialog, TestsSetupDialog, default_test, validate_test,
)
from puma_ui.modules.recipe_lifecycle.dialogs import (
    InsertComponentDialog, OpenRecipeComponentDialog,
)
from puma_ui.modules.run_control.dialogs import RunStatusDialog
from puma_ui.modules.run_control.models import (
    apply_sample_plans, default_run_setup, generate_inspection_result, job_execution_plan,
    machine_setup_errors, maximum_nef_classifiers, maximum_tests_in_recipe, validate_run_setup,
)
from puma_ui.qt_compat import QApplication, QCheckBox, QDialog, QFileDialog, QLineEdit, QMenu, QMessageBox, QTreeWidget, Qt
from puma_ui.recipe_store import RecipeStore
from manual_ui_helpers import QTest, click, process_events, visible_button, wait_for_image_grab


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
        page._care_areas()
        self.assertIsInstance(page.care_area_page, CareAreasDialog)
        entire(page.care_area_page)
        page._light_training()
        self.assertIs(page.pages.currentWidget(), page.light_training_page)
        train(page.light_training_page)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        page._sample_plan()
        self.assertIs(page.pages.currentWidget(), page.sample_plan_page)
        page.sample_plan_page._finish()
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        page._finish()
        test = page.result_tests[0]
        self.assertEqual(test["validation_errors"], [])
        self.assertEqual(test["status"], "Valid")
        return test

    def test_run_single_die_in_test_summary_survives_recipe_reload(self):
        recipe = self.store.new_recipe()
        tests = [default_test(i) for i in range(1, 4)]
        tests[1]["mode"] = "No Test"
        tests[2]["care_areas"]["groups"] = [
            dict(name="Array", kind="CA", threshold="R1", enabled=True, areas=[[.1, .1, .5, .5]])
        ]
        page = TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.addCleanup(page.deleteLater)
        page.show()
        page.test_filter.setCurrentIndex(1)
        page.result_test.setCurrentIndex(1)
        self.assertEqual(page.current_test, 2)
        scrollbar = page.matrix.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        click(page.module_buttons["Sensitivity\nSetup"])
        click(page.sensitivity_buttons["sdi"])
        editor = page.sensitivity_editor
        click(editor.table.cellWidget(editor.rows["Array"], 1))
        click(editor.measure_button)
        click(visible_button(editor, "Finish"))
        row = page.matrix.currentRow()
        self.assertEqual(page.matrix.item(row, 0).text(), "Run Single Die Inspection")
        self.assertEqual(page.matrix.currentColumn(), 2)
        box = page.matrix.cellWidget(row, 2).findChild(QCheckBox)
        self.assertTrue(page.matrix.viewport().rect().contains(page.matrix.cellWidget(row, 2).geometry().center()))
        self.assertFalse(box.isChecked())
        self.assertIn("Run Single Die Inspection", page.workflow_hint.text())
        measured = deepcopy(page.tests[2]["segmentation"]["sdi"])
        settings = deepcopy(page.tests[2]["sensitivity"])
        self.assertTrue(measured["measured"])
        QTest.mouseClick(box, Qt.LeftButton)
        self.assertIn("SDI is on", page.workflow_hint.text())
        self.assertEqual([test["run_single_die"] for test in page.tests], [False, False, True])
        page.close_sensitivity_menu()
        page._finish()
        recipe["tests"] = page.result_tests
        saved = self.store.save_recipe(recipe)
        restored = RecipeStore(self.path).get_recipe(saved["id"])
        stored_sdi = restored["tests"][2]["segmentation"]["sdi"]
        self.assertEqual(stored_sdi["groups"]["Array"]["feature_scores"], measured["groups"]["Array"]["feature_scores"])
        again = TestsSetupDialog(restored["tests"])
        self.addCleanup(again.deleteLater)
        box = again.matrix.cellWidget(row, 3).findChild(QCheckBox)
        self.assertTrue(box.isChecked())
        box.click()
        self.assertFalse(again.tests[2]["run_single_die"])
        self.assertEqual(again.tests[2]["segmentation"]["sdi"], stored_sdi)
        self.assertEqual(again.tests[2]["sensitivity"], settings)

    def test_summary_warns_if_sdi_is_enabled_before_measurement(self):
        page = TestsSetupDialog([default_test(1)])
        self.addCleanup(page.deleteLater)
        box = next(b for b in page.matrix.findChildren(QCheckBox)
                   if b.accessibleName() == "Test 1 Run Single Die Inspection")
        box.click()
        self.assertIn("Measure Cell Size", page.workflow_hint.text())
        issue = "Single Die Inspection cell size is not measured"
        self.assertIn(issue, validate_test(page.tests[0]))
        box.click()
        self.assertNotIn(issue, validate_test(page.tests[0]))

    def test_retrain_requires_live_wafer_even_when_offline_setup_is_complete(self):
        context = dict(wafer_loaded=True, wafer_aligned=True, stage_ready=False)
        page = TestsSetupDialog([default_test(1)], wafer_context_provider=lambda: context)
        self.addCleanup(page.deleteLater)
        self.assertFalse(page.retrain_group.isEnabled())
        self.assertTrue(page.test_filter.isEnabled())
        context["stage_ready"] = True
        page._refresh_external_wafer_context()
        self.assertTrue(page.retrain_button.isEnabled())
        before = deepcopy(page.tests)
        context["wafer_loaded"] = False
        page.retrain_button.click()
        self.assertEqual(page.tests, before)
        self.assertFalse(page.test_selection.isEnabled())
        self.assertFalse(page.do_not_retrain_valid.isEnabled())
        self.assertIn("Load and align", page.workflow_hint.text())

    def test_one_click_retrain_scopes_and_light_validity_are_independent_of_test_status(self):
        tests = [default_test(i) for i in range(1, 5)]
        for test in tests:
            test["care_areas"]["groups"] = [
                dict(name="Array", kind="CA", enabled=True, areas=[[0, 0, 1, 1]])
            ]
            test["light_training"]["noise_box_group"] = "Array"
        tests[0]["status"] = "Valid"  # Missing light values still require training.
        tests[1]["mode"] = "No Test"
        tests[3]["light_trained"] = tests[3]["light_training"]["trained"] = True
        tests[3]["light_training"]["channels"][0]["light_level"] = 27
        tests[3]["channels"][0]["light_level"] = 27
        page = TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.test_selection.currentText(), "Current Test")
        self.assertTrue(page.do_not_retrain_valid.isChecked())
        self.assertEqual(page.retrain_group.findChildren(QCheckBox), [page.do_not_retrain_valid])
        page.test_filter.setCurrentText("Defined Tests Only")
        page.result_test.setCurrentIndex(1)
        self.assertEqual(page.current_test, 2)
        before = deepcopy(page.tests)
        page.retrain_button.click()
        target = page.tests[2]
        self.assertTrue(target["light_trained"] and target["light_training"]["trained"])
        self.assertEqual(target["fourier"], before[2]["fourier"])
        self.assertFalse(target["fourier_trained"])
        self.assertEqual(page.channel_table.cellWidget(2, 1).value(), target["channels"][0]["light_level"])
        for i in (0, 1, 3):
            self.assertEqual(page.tests[i], before[i])
        page.retrain_button.click()
        self.assertIn("already trained", page.workflow_hint.text())
        page.test_selection.setCurrentText("All Tests")
        page.retrain_button.click()
        self.assertTrue(page.tests[0]["light_trained"])
        self.assertEqual(page.tests[3], before[3])
        self.assertIn("Retrained 1 test", page.workflow_hint.text())
        page.do_not_retrain_valid.setChecked(False)
        page.retrain_button.click()
        self.assertNotEqual(page.tests[3]["channels"][0]["light_level"], 27)
        self.assertEqual(page.tests[1], before[1])
        self.assertIn("Retrained 3 tests", page.workflow_hint.text())

    def test_light_retrain_keeps_original_results_on_batch_error(self):
        tests = [default_test(1), default_test(2)]
        tests[0]["care_areas"]["groups"] = [dict(name="Array", kind="CA", areas=[[0, 0, 1, 1]])]
        tests[1]["light_training"]["sample_dies"] = []
        page = TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(page.deleteLater)
        before = deepcopy(page.tests)
        page.test_selection.setCurrentText("All Tests")
        page.retrain_button.click()
        self.assertIn("Test 2", page.workflow_hint.text())
        self.assertEqual(page.tests, before)
        self.assertFalse(page.changed)

    def test_sensitivity_menu_keeps_the_matrix_and_checks_the_current_test(self):
        tests = [default_test(1), default_test(2)]
        tests[0]["care_areas"]["groups"] = [dict(name="Logic", kind="CA", areas=[[0, 0, 1, 1]])]
        tests[0]["light_trained"] = True
        page = TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=False)
        self.addCleanup(page.deleteLater)
        page.module_buttons["Sensitivity\nSetup"].click()
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        buttons = page.sensitivity_buttons
        self.assertFalse(buttons["grab"].isEnabled())
        self.assertIn("Wafer Map", buttons["grab"].toolTip())
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.assertTrue(buttons["grab"].isEnabled())
        self.assertTrue(buttons["sdi"].isEnabled())
        self.assertFalse(buttons["setup"].isEnabled())
        page.result_test.setCurrentIndex(1)
        self.assertIn("Care Areas", buttons["grab"].toolTip())
        self.assertFalse(buttons["grab"].isEnabled())
        self.assertTrue(buttons["sensitivity"].isEnabled())
        page.result_test.setCurrentIndex(0)
        page.tests[0]["channels"][0]["use_fourier_filter"] = True
        page._refresh_module_buttons()
        self.assertIn("Fourier Filter", buttons["grab"].toolTip())
        page.tests[0]["channels"][0]["use_fourier_filter"] = False
        page._invalidate_light(page.tests[0])
        page._mark_incomplete(0)
        self.assertIn("Light Training", buttons["grab"].toolTip())

    def test_segmentation_grab_requires_patterned_wafer_and_die_values(self):
        for wafer_type, size in (("Blank", None), ("Patterned", [0, 10000])):
            test = default_test(1, wafer_type=wafer_type)
            test["care_areas"]["groups"] = [dict(name="Logic", kind="CA", areas=[[0, 0, 1, 1]])]
            test["light_trained"] = True
            page = TestsSetupDialog([test], wafer_loaded=True, wafer_aligned=True,
                                    wafer_type=wafer_type, die_size_um=size)
            self.addCleanup(page.deleteLater)
            page.module_buttons["Sensitivity\nSetup"].click()
            grab = page.sensitivity_buttons["grab"]
            self.assertFalse(grab.isEnabled())
            self.assertIn("patterned wafer" if wafer_type == "Blank" else "die dimensions", grab.toolTip())

    def test_segmentation_grab_map_controls_and_site_images(self):
        state = {"groups": [dict(name="Logic", kind="CA", areas=[[.2, .2, .6, .5]])]}
        grab = SegmentationImageGrabDialog([], care_state=state, die_size_um=[5000, 10000])
        self.addCleanup(grab.deleteLater)
        self.addCleanup(grab.hide)
        grab.show()
        process_events()
        canvas = grab.canvas
        self.assertEqual(canvas.stage_position, (0, 0))
        self.assertFalse(grab.grab.isEnabled())
        click(grab.zoom_in_button)
        self.assertAlmostEqual(canvas.zoom, 1.25)
        click(grab.fit_button)
        self.assertEqual(canvas.zoom, 1)
        click(grab.undo_button)
        self.assertAlmostEqual(canvas.zoom, 1.25)
        click(grab.redo_button)
        self.assertEqual(canvas.zoom, 1)
        grab.show_rulers_action.trigger()
        grab.show_tooltips_action.trigger()
        grab.show_info_action.trigger()
        grab.show_image_action.trigger()
        grab.opacity_sliders["care_area"].setValue(48)
        self.assertTrue(canvas.show_rulers and canvas.show_image)
        self.assertFalse(canvas.show_position_tooltips or grab.navigation_info.isVisible())
        self.assertEqual(canvas.state["care_area_opacity"], 48)
        grab.show_care_areas_action.trigger()
        self.assertFalse(canvas.show_care_areas)
        grab.show_care_areas_action.trigger()
        grab.show_info_action.trigger()
        click(grab.measure)
        self.assertTrue(grab.tape_legend.isVisible())
        for point in ((.2, .2), (.8, .2)):
            pos = QPointF(*canvas._to_view(*point)).toPoint()
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, pos)
        self.assertAlmostEqual(canvas.tape_reading.distance, 3000)
        click(grab.measure)
        canvas.set_stage_position(.2, .2)
        click(grab.mark)
        self.assertEqual(grab.table.item(0, 1).text(), "(1000.00, 8000.00)")
        canvas.set_stage_position(.7, .5)
        click(grab.mark)
        click(grab.grab)
        wait_for_image_grab(grab)
        second = grab.preview.pixmap().toImage()
        click(grab.previous)
        self.assertEqual(canvas.stage_position, (.2, .2))
        self.assertNotEqual(second, grab.preview.pixmap().toImage())
        grab.image_zoom.setValue(200)
        self.assertEqual(grab.preview.pixmap().width(), second.width() * 2)
        grab._nudge(1, 0)
        click(grab.modify)
        self.assertEqual(grab.table.item(0, 1).text(), "(1002.00, 8000.00)")
        self.assertFalse(grab.result_sites[0]["grabbed"])
        self.assertTrue(grab.result_sites[1]["grabbed"])
        grab.grab_options.menu().actions()[1].trigger()
        wait_for_image_grab(grab)
        self.assertTrue(all(s["grabbed"] for s in grab.result_sites))
        click(grab.delete_all)
        self.assertEqual(grab.table.rowCount(), 0)
        self.assertFalse(grab.grab.isEnabled())

    def test_segmentation_abort_missing_and_regrab(self):
        dialog = SegmentationImageGrabDialog([])
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.hide)
        dialog.show()
        process_events()
        for x, y in ((.3, .4), (.6, .7)):
            pos = QPointF(*dialog.canvas._to_view(x, y)).toPoint()
            QTest.mouseClick(dialog.canvas, Qt.LeftButton, Qt.ShiftModifier, pos)
            click(dialog.mark)
        self.assertEqual(dialog.preview.accessibleDescription(), "Unavailable")
        first, second = dialog.previews
        self.assertFalse(first.geometry().intersects(second.geometry()))
        self.assertTrue(dialog.image_scroll.widget().rect().contains(second.geometry()))
        click(dialog.grab)
        self.assertTrue(dialog.progress.isVisible() and dialog.abort.isVisible())
        self.assertFalse(dialog.grab.isEnabled() or dialog.finish.isEnabled())
        # Step through one whole site and the first channel of the next.
        dialog.capture_timer.stop()
        for _ in range(4):
            dialog._capture_channel()
        self.assertEqual(dialog.progress.value(), 66)
        click(dialog.abort)
        self.assertFalse(dialog.abort.isVisible())
        self.assertEqual([s["grabbed"] for s in dialog.result_sites], [True, False])
        click(dialog.previews[0])
        self.assertEqual(dialog.table.currentRow(), 0)
        self.assertAlmostEqual(dialog.canvas.stage_position[0], .3, places=2)
        click(dialog.grab)
        self.assertEqual(dialog.targets, [1])
        wait_for_image_grab(dialog)
        before = deepcopy(dialog.result_sites)
        dialog.grab_options.menu().actions()[1].trigger()
        self.assertEqual(dialog.targets, [0, 1])
        click(dialog.abort)
        self.assertEqual(dialog.result_sites, before)
        self.assertFalse(self.store.images_root.exists())

    def test_segmentation_snapshots_saved_only_with_recipe(self):
        dialog = SegmentationImageGrabDialog([])
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        click(dialog.mark)
        click(dialog.grab)
        wait_for_image_grab(dialog)
        click(dialog.finish)
        self.assertFalse(self.store.images_root.exists())
        recipe = self.store.new_recipe()
        recipe["tests"] = [dict(segmentation=dict(sites=dialog.result_sites))]
        saved = self.store.save_recipe(recipe)
        site = saved["tests"][0]["segmentation"]["sites"][0]
        folder = self.store.images_root / site["image_set"]
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Ch1.png", "Ch2.png", "Ch3.png"])
        for path in (self.path, Path(saved["path"]) / "recipe.json"):
            self.assertNotIn("pending_images", path.read_text(encoding="utf8"))
        reopened = RecipeStore(self.path).get_recipe(saved["id"])
        sites = reopened["tests"][0]["segmentation"]["sites"]
        with patch("puma_ui.modules.inspection_tests.segmentation_grab.site_image", side_effect=AssertionError):
            restored = SegmentationImageGrabDialog(sites, images_root=self.store.images_root)
            self.addCleanup(restored.deleteLater)
            self.assertEqual(restored.patches, dialog.patches)
            missing = SegmentationImageGrabDialog(sites, images_root=self.path.parent / "Other")
            self.addCleanup(missing.deleteLater)
            self.assertFalse(missing.result_sites[0]["grabbed"])
            self.assertEqual(missing.preview.accessibleDescription(), "Unavailable")

    def test_sensitivity_setup_enters_cross_channel_workspace_from_tests_and_overview(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window._set_current_recipe(self.store.save_recipe(demo_recipe()))
        window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=True)
        window.resize(1180, 720)
        window.show()
        page = window._navigate_to("tests")
        original = deepcopy(page.tests)
        click(page.module_buttons["Sensitivity\nSetup"])
        editor = page.sensitivity_editor
        self.assertIsInstance(editor, SegmentationSetupDialog)
        self.assertIs(editor.window(), window)
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertEqual(window.current_view_label.text(), "Sensitivity Setup")
        self.assertFalse(window.left_navigation.isVisible())
        self.assertFalse(page.matrix.isVisible())
        self.assertTrue(page.test_menus.isVisible())
        self.assertTrue(page.sensitivity_buttons["setup"].isChecked())
        self.assertTrue(all(b.isVisible() for b in page.sensitivity_buttons.values()))
        self.assertLess(page.test_menus.mapTo(window, page.test_menus.rect().topRight()).x(),
                        editor.mapTo(window, editor.rect().topLeft()).x())
        window.setMinimumSize(1040, 700)
        for width in (1040, 1440, 1180):
            window.resize(width, 720)
            process_events()
            self.assertEqual(window.width(), width)
            tabs = editor.channel
            for index in range(3):
                tabs.setCurrentIndex(index)
                rect = tabs.tabRect(index)
                self.assertTrue(tabs.rect().contains(rect))
                self.assertGreaterEqual(rect.width(), tabs.fontMetrics().horizontalAdvance(tabs.tabText(index)) + 16)
                if index:
                    self.assertLess(tabs.tabRect(index-1).right(), rect.left())
        self.assertEqual(editor.current_region, "R2")
        self.assertIsNotNone(editor.image_view.rendered)
        for control in (editor.region_list, editor.site_selector, editor.channel, editor.plot,
                        editor.source, editor.dilation_x, editor.dilation_y):
            self.assertTrue(control.isVisible())
        self.assertEqual(page.pages.currentWidget().horizontalScrollBar().maximum(), 0)
        editor.channel.setCurrentIndex(1)
        editor.source.setCurrentText("Channel 3")
        editor.dilation_y.setValue(-1)
        view = page.pages.currentWidget()
        click(page.sensitivity_buttons["sensitivity"])
        popup = page.sensitivity_popup
        self.assertTrue(popup.isVisible())
        self.assertIsNone(self.app.activeModalWidget())
        self.assertIs(page.sensitivity_editor, editor)
        self.assertIs(page.pages.currentWidget(), view)
        self.assertTrue(page.sensitivity_buttons["setup"].isChecked())
        self.assertFalse(page.sensitivity_notice.isVisible())
        self.assertEqual(editor.dilation_y.value(), -1)
        click(page.sensitivity_buttons["sensitivity"])
        self.assertIs(page.sensitivity_popup, popup)
        click(editor.dilation_y)
        QTest.keyClick(editor.dilation_y, Qt.Key_Down)
        self.assertEqual(editor.dilation_y.value(), -2)
        click(visible_button(popup, "Cancel"))
        self.assertIs(page.sensitivity_editor, editor)
        self.assertEqual(editor.dilation_y.value(), -2)
        click(page.sensitivity_buttons["grab"])
        self.assertIs(page.sensitivity_editor, editor)
        self.assertTrue(page.sensitivity_notice.isVisible())
        self.assertTrue(page.sensitivity_buttons["setup"].isChecked())
        click(visible_button(editor, "Cancel"))
        self.assertEqual(page.tests, original)
        self.assertTrue(page.sensitivity_buttons["grab"].isVisible())
        click(window.back_button)
        self.assertIs(window._navigate_to("test_sensitivity"), page)
        editor = page.sensitivity_editor
        self.assertIsInstance(editor, SegmentationSetupDialog)
        self.assertIs(editor.window(), window)
        editor.channel.setCurrentIndex(1)
        editor.source.setCurrentText("Channel 3")
        editor.dilation_y.setValue(-1)
        click(visible_button(editor, "Finish"))
        self.assertIs(window.open_tests_setup(initial_module="sensitivity", initial_test_index=0), page)
        editor = page.sensitivity_editor
        self.assertEqual(editor.channel.currentIndex(), 1)
        self.assertEqual(editor.source.currentText(), "Channel 3")
        self.assertEqual(editor.dilation_y.value(), -1)
        self.assertTrue(editor.plot.read_only)
        self.assertNotIn("test_sensitivity", window.workspace_pages)
        for key in ("grab", "setup", "sdi", "sensitivity", "setup"):
            click(page.sensitivity_buttons[key])
            if key == "sensitivity":
                self.assertIsNone(self.app.activeModalWidget())
                self.assertTrue(page.sensitivity_buttons["sdi"].isChecked())
                click(visible_button(page.sensitivity_popup, "Cancel"))
            else:
                self.assertTrue(page.sensitivity_buttons[key].isChecked())
                self.assertIs(page.sensitivity_editor.window(), window)
            self.assertTrue(page.test_menus.isVisible())
        click(visible_button(page.test_menus, "End"))
        self.assertIsNone(page.sensitivity_editor)
        self.assertTrue(page.matrix.isVisible())
        self.assertFalse(page.sensitivity_menu_active)

    def test_sensitivity_popup_applies_only_on_ok_and_keeps_tests_page(self):
        page = TestsSetupDialog([default_test(1), default_test(2)], initial_test_index=1)
        self.addCleanup(page.deleteLater)
        page.show()
        click(page.module_buttons["Sensitivity\nSetup"])
        original = deepcopy(page.tests)
        count = page.pages.count()
        for action in ("Cancel", "close", "escape", "OK"):
            click(page.sensitivity_buttons["sensitivity"])
            dialog = page.sensitivity_popup
            self.assertIsNone(self.app.activeModalWidget())
            self.assertTrue(dialog.isWindow())
            self.assertFalse(dialog.isModal())
            self.assertIn("Sensitivity Parameters", dialog.windowTitle())
            self.assertIn(page.tests[1]["name"], dialog.windowTitle())
            self.assertIs(dialog.overview.edit.window(), dialog)
            self.assertIs(page.pages.currentWidget(), page.summary_page)
            self.assertEqual(page.pages.count(), count)
            dialog.overview.grid.item(0, 1).setText("82.5")
            self.assertEqual(page.tests, original)
            if action == "close":
                dialog.close()
            elif action == "escape":
                QTest.keyClick(dialog, Qt.Key_Escape)
            else:
                click(visible_button(dialog, action))
            process_events()
            self.assertIsNone(page.sensitivity_popup)
            self.assertTrue(page.sensitivity_menu_active)
            self.assertFalse(page.sensitivity_buttons["sensitivity"].isChecked())
            self.assertEqual(page.current_test, 1)
            if action != "OK":
                self.assertEqual(page.tests, original)
        self.assertEqual(page.tests[0], original[0])
        click(page.sensitivity_buttons["sensitivity"])
        self.assertEqual(page.sensitivity_popup.overview.grid.item(0, 1).text(), "82.5")
        click(visible_button(page.sensitivity_popup, "Cancel"))

    def test_modeless_sensitivity_tracks_original_test_and_preserves_new_images(self):
        page = TestsSetupDialog([default_test(1), default_test(2)])
        self.addCleanup(page.deleteLater)
        page.show()
        click(page.module_buttons["Sensitivity\nSetup"])
        click(page.sensitivity_buttons["sensitivity"])
        first = page.sensitivity_popup
        first.overview.grid.item(0, 1).setText("57")
        page.tests[0]["segmentation"]["sites"] = [{"name": "New capture"}]
        page.result_test.setCurrentIndex(1)
        self.assertEqual(page.current_test, 1)
        other = deepcopy(page.tests[1])
        click(page.sensitivity_buttons["sensitivity"])
        second = page.sensitivity_popup
        self.assertIsNot(second, first)
        self.assertTrue(first.isVisible())
        click(visible_button(first, "OK"))
        self.assertIs(page.sensitivity_popup, second)
        self.assertEqual(page.current_test, 1)
        self.assertEqual(page.tests[1], other)
        self.assertEqual(page.tests[0]["segmentation"]["sites"], [{"name": "New capture"}])
        region = next(iter(page.tests[0]["sensitivity"]["regions"].values()))
        self.assertEqual(region["algorithms"]["HLAT"]["channels"][0]["Threshold"], 57)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page._delete_test()
        self.assertFalse(page._sensitivity_popups)

    def test_segmentation_capture_setup_and_sensitivity_popup_share_parameters(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        test = default_test(1)
        test["care_areas"]["groups"] = [dict(name="Logic", kind="CA", areas=[[0, 0, 1, 1]])]
        test["light_training"]["trained"] = test["light_trained"] = True
        window._set_current_recipe(dict(
            self.store.new_recipe(), tests=[test], wafer_properties={"type": "Patterned"},
            alignment={"sites_defined": True}, wafer_map={"die_pattern_defined": True},
        ))
        window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=True)
        window.resize(1180, 720)
        window.show()
        page = window._navigate_to("tests")
        click(page.module_buttons["Sensitivity\nSetup"])
        self.assertEqual(window.current_view_label.text(), "Sensitivity Setup")
        self.assertTrue(page.matrix.isVisible())
        self.assertFalse(window.left_navigation.isVisible())
        buttons = page.sensitivity_buttons
        click(buttons["grab"])
        grab = page.sensitivity_editor
        self.assertIs(grab.window(), window)
        self.assertEqual(page.pages.currentWidget().horizontalScrollBar().maximum(), 0)
        self.assertEqual(grab.state["groups"][0]["name"], "Logic")
        click(visible_button(grab, "Mark New Site"))
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=False, wafer_geometry_defined=True)
        self.assertFalse(grab.grab.isEnabled())
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.assertTrue(grab.grab.isEnabled())
        grab._position_changed((.24, .27))
        click(visible_button(grab, "Mark New Site"))
        click(visible_button(grab, "Grab Images"))
        wait_for_image_grab(grab)
        self.assertFalse(grab.preview.pixmap().isNull())
        click(visible_button(grab, "Finish"))
        click(buttons["setup"])
        setup = page.sensitivity_editor
        self.assertIs(setup.window(), window)
        self.assertEqual(setup.site_selector.count(), 2)
        first = setup.plot.histogram
        setup.site_selector.setCurrentIndex(1)
        self.assertNotEqual(first, setup.plot.histogram)
        setup.segmentation_type.setCurrentText("Median Based Segmentation")
        click(setup.break_buttons["Cut Histogram"])
        self.assertEqual(setup.plot.breaks[0]["axis"], "Histogram")
        for algorithm in ("Median-Edge Based Segmentation", "Projection Based Segmentation"):
            setup.segmentation_type.setCurrentText(algorithm)
            if algorithm.startswith("Median-Edge"):
                self.assertFalse(setup.break_buttons["Auto Breaks"].isEnabled())
                click(setup.break_buttons["Cut X Projection"])
                click(setup.break_buttons["Cut Y Projection"])
            else:
                click(setup.break_buttons["Auto Breaks"])
            self.assertEqual([b["axis"] for b in setup.plot.breaks], ["X", "Y"])
        click(visible_button(setup, "Finish"))
        saved = deepcopy(page.tests[0]["segmentation"])
        self.assertTrue(saved["valid"])
        click(buttons["grab"])
        click(page.sensitivity_editor.finish)
        self.assertEqual(page.tests[0]["segmentation"], saved)
        click(buttons["sensitivity"])
        sensitivity = page.sensitivity_popup
        self.assertIs(sensitivity.window(), sensitivity)
        self.assertIsNone(self.app.activeModalWidget())
        self.assertEqual(sensitivity.segmentation_type.currentText(), "Projection Based Segmentation")
        click(visible_button(sensitivity, "Cancel"))
        click(buttons["sdi"])
        self.assertIs(page.sensitivity_editor.window(), window)
        click(window.back_button)
        self.assertIsNone(page.sensitivity_editor)
        self.assertTrue(page.sensitivity_menu_active)
        click(buttons["grab"])
        click(visible_button(page.sensitivity_editor, "Delete"))
        click(visible_button(page.sensitivity_editor, "Cancel"))
        self.assertEqual(page.tests[0]["segmentation"], saved)
        click(window.back_button)
        self.assertFalse(page.sensitivity_menu_active)
        self.assertTrue(window.left_navigation.isVisible())

    def test_light_training_overview_route_and_back_use_existing_tests_workspace(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window._set_current_recipe(dict(self.store.new_recipe(), wafer_properties={"type": "Blank"}))
        window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=False)
        window.show()
        page = window._navigate_to("tests")
        page._add_test()
        before = deepcopy(page.tests)
        self.assertIs(window._navigate_to("test_light_level"), page)
        light = page.light_training_page
        self.assertIs(light.window(), window)
        self.assertFalse(window.copy_test_action.isEnabled())
        click(light.auto_light_button)
        click(light.histogram_button)
        histogram = light.child_page
        self.assertIs(histogram.window(), window)
        click(visible_button(histogram, "Sample Plan"))
        self.assertIs(histogram.child_page.window(), window)
        for parent in (histogram, light, page):
            click(window.back_button)
            self.assertTrue(parent.isVisible())
            self.assertIs(parent.pages.currentWidget(), page.summary_page if parent is page else parent.main_page)
        self.assertEqual(before, page.tests)
        self.assertTrue(window.copy_test_action.isEnabled())

    def test_light_training_subpages_commit_only_on_end(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [dict(name="Die", kind="CA", areas=[[0, 0, 1, 1]])]
        page = TestsSetupDialog([test])
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        before = deepcopy(page.tests)
        click(page.module_buttons["Light Training"])
        light = page.light_training_page

        def open_step(button):
            click(button)
            child = light.child_page
            self.assertIs(child.window(), page)
            self.assertIs(light.pages.currentWidget(), child)
            self.assertIsNone(QApplication.activeModalWidget())
            return child

        click(visible_button(light, "Legend"))
        self.assertIn("Noise Box", light.instructions.text())
        options = open_step(light.advanced_button)
        options.high_endpoint.setValue(1200)
        click(visible_button(options, "Cancel"))
        self.assertNotEqual(light.state["high_endpoint"], 1200)
        wizard = open_step(light.focus_wizard_button)
        click(wizard.apply_button)
        self.assertTrue(light.state["focus_trained"])
        plan = open_step(light.sample_plan_button)
        plan.canvas.selected.clear()
        click(visible_button(plan, "Finish"))
        self.assertIn("at least one", plan.instructions.text())
        click(visible_button(plan, "Cancel"))
        click(light.auto_light_button)
        histogram = open_step(light.histogram_button)
        histogram.levels[0].setValue(19.5)
        click(visible_button(histogram, "Finish"))
        click(light.finish_button)
        self.assertEqual(before, page.tests)
        click(light.end_button)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        self.assertEqual(page.tests[0]["channels"][0]["light_level"], 19.5)

    def test_manual_light_level_training_rejects_page_break_and_requires_end(self):
        care = dict(groups=[
            dict(name="Array", kind="ACA", areas=[[.1, .1, .8, .8]]),
            dict(name="Band", kind="Vertical Page Break", parent="Array", areas=[[.4, .1, .05, .8]]),
        ])
        light = LightTrainingDialog(care_areas=care, die_size_um=(1000, 2000))
        self.addCleanup(light.deleteLater)
        light.show()
        process_events()
        click(visible_button(light, "Light Level Training"))
        self.assertFalse(light.auto_light_button.isVisible())
        self.assertFalse(visible_button(light, "Histogram").isEnabled())
        self.assertFalse(light.train_button.isEnabled())
        light._stage_moved((.35, .3))
        click(light.mark_button)
        self.assertIn("lower-right", light.stage_prompt.text())
        light.move_pad.step.setCurrentText("100 μm")
        click(light.move_pad.arrow_buttons[(1, 1)])
        click(light.mark_button)
        click(light.train_button)
        self.assertIn("Page Break", light.instructions.text())
        self.assertFalse(light.finish_button.isEnabled())
        light._stage_moved((.2, .3))
        click(light.mark_button)
        light.joystick_timer.nudge(1, 1)
        click(light.mark_button)
        self.assertEqual([item.value() for item in light.noise_controls], [200, 600, 300, 700])
        click(light.train_button)
        self.assertTrue(light.finish_button.isEnabled())
        click(visible_button(light, "Histogram"))
        self.assertIs(light.child_page.window(), light)
        light.reject()
        click(light.finish_button)
        self.assertIsNone(light.result_state)
        click(light.end_button)
        self.assertTrue(light.result_state["trained"])
        self.assertFalse(light.joystick_timer.isActive())

    def test_manual_pilo_fourier_guidance_and_cancel_preserve_original(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [dict(name="Array", kind="CA", areas=[[0, 0, 1, 1]])]
        page = TestsSetupDialog([test])
        self.addCleanup(page.deleteLater)
        page.show()
        process_events()
        before = deepcopy(page.tests)
        page._light_training()
        light = page.light_training_page
        click(light.light_level_button)
        light._box_drawn([.2, .2, .1, .05])
        click(light.train_button)
        self.assertIn("Fourier Filter Training", light.instructions.text())
        self.assertFalse(light.finish_button.isEnabled())
        click(light.advanced_button)
        light.child_page.algorithm.setCurrentText("Legacy Light Training")
        click(visible_button(light, "OK"))
        click(light.train_button)
        click(light.finish_button)
        click(visible_button(light, "Cancel"))
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        self.assertEqual(before, page.tests)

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
        self.assertFalse(page.retrain_button.isEnabled())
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

        page._light_training()
        self.assertIs(page.pages.currentWidget(), page.light_training_page)
        train(page.light_training_page)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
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
        page.test_filter.setCurrentText("Defined Tests Only")
        self.assertEqual(page.current_test, 0)
        page.result_test.setCurrentIndex(1)
        self.assertEqual(page.current_test, 1)
        page.hide()

    def test_no_test_hides_values_and_defined_only_can_show_an_empty_matrix(self):
        page = TestsSetupDialog([default_test(1)])
        self.addCleanup(page.deleteLater)
        self.assertEqual([page.channel_table.cellWidget(2, i).value() for i in (1, 2, 3)], [10, 10, 10])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.matrix.cellWidget(0, 1).setCurrentText("No Test")
        for row in range(1, page.matrix.rowCount()):
            cell = page.matrix.cellWidget(row, 1)
            self.assertFalse(cell.isEnabled())
            self.assertEqual(cell.text(), "")
        self.assertEqual(page.channel_table.rowCount(), 0)
        page.test_filter.setCurrentText("Defined Tests Only")
        self.assertEqual(page.matrix.columnCount(), 1)
        self.assertEqual(page.result_test.count(), 0)
        page.add_test_button.click()
        self.assertEqual(page.matrix.columnCount(), 2)
        self.assertEqual(page.channel_table.rowCount(), 6)
        self.assertEqual(page.matrix.cellWidget(0, 1).currentText(), "Random")

    def test_themed_editors_stay_inside_rows_when_groups_expand_and_collapse(self):
        page = TestsSetupDialog([default_test(1), default_test(2)])
        self.addCleanup(page.deleteLater)
        # Apply the production control sizes locally without changing other dialogs.
        page.setStyleSheet(theme.style_sheet() + page.styleSheet())
        page.show()
        self.app.processEvents()
        groups = [(row, key) for row, (_, key, kind) in enumerate(page.PARAMETER_ROWS) if kind == "section"]
        for expanded in (True, False, True):
            for row, key in groups:
                if page.section_expanded[key] != expanded:
                    page.matrix.cellWidget(row, 0).click()
            self.app.processEvents()
            for table in (page.matrix, page.channel_table):
                for row in range(table.rowCount()):
                    if table.isRowHidden(row):
                        continue
                    for col in range(table.columnCount()):
                        editor = table.cellWidget(row, col)
                        if editor is not None:
                            cell = table.visualRect(table.model().index(row, col))
                            self.assertTrue(cell.contains(editor.geometry()),
                                            (row, col, cell, editor.geometry()))
            self.assertFalse(page.channel_table.verticalScrollBar().isVisible())
        page.hide()

    def test_parameter_enter_and_section_buttons_keep_test_context(self):
        second = default_test(2)
        second["inspection_optics"]["focus_offset"] = 0
        second["channels"][0]["light_level"] = 247.37
        page = TestsSetupDialog([default_test(1), second])
        self.addCleanup(page.deleteLater)
        page.show()
        self.app.processEvents()
        row = {key: i for i, (_, key, kind) in enumerate(page.PARAMETER_ROWS) if kind != "storage"}
        name = page.matrix.cellWidget(row["name"], 2)
        QTest.mouseClick(name, Qt.LeftButton)
        name.selectAll()
        QTest.keyClicks(name, "Second")
        QTest.keyClick(name, Qt.Key_Return)
        self.assertEqual(page.tests[1]["name"], "Second")
        self.assertEqual(len(page.tests), 2)
        self.assertEqual(page.channel_table.cellWidget(2, 1).value(), 247.37)
        focus = page.matrix.cellWidget(row["focus_offset"], 2)
        focus.setValue(.005)
        self.assertEqual(page.tests[1]["focus_offset"], .005)
        section = page.matrix.cellWidget(row["rule_based_binning"], 0)
        self.assertTrue(page.matrix.isRowHidden(row["rbb_recipe"]))
        section.click()
        self.assertFalse(page.matrix.isRowHidden(row["rbb_recipe"]))
        recipe = page.matrix.cellWidget(row["rbb_recipe"], 2)
        recipe.setFocus()
        QTest.keyClicks(recipe, "Rule2")
        QTest.keyClick(recipe, Qt.Key_Enter)
        self.assertEqual(page.tests[1]["rbb_recipe"], "Rule2")
        self.assertFalse(page.tests[0]["rbb_recipe"])
        section.click()
        self.assertTrue(page.matrix.isRowHidden(row["rbb_recipe"]))
        self.assertEqual(page.current_test, 1)
        self.assertIsNone(page.result_tests)
        page.matrix.cellWidget(row["storage"], 0).click()
        page.matrix.cellWidget(row["save_image_patches"], 2).findChild(QCheckBox).click()
        self.assertEqual(page.matrix.cellWidget(row["storage"] + 1, 2).text(), "Enabled")
        page.hide()

    def test_table_4_channel_defaults_and_limits(self):
        page = TestsSetupDialog([default_test(1)])
        self.addCleanup(page.deleteLater)
        rows = {key: i for i, (_, key, _) in enumerate(page.PARAMETER_ROWS)}
        rates = page.matrix.cellWidget(rows["sample_rate"], 1)
        self.assertEqual([rates.itemText(i) for i in range(rates.count())], ["2.0", "3.0", "4.0"])
        self.assertEqual(rates.currentText(), "3.0")
        self.assertEqual(page.matrix.cellWidget(rows["focus_offset"], 1).singleStep(), .125)
        version = page.matrix.cellWidget(rows["feature_vector_version"], 1)
        self.assertFalse(version.isEnabled())
        self.assertEqual(version.text(), "3.0A")
        for i in range(1, 4):
            level = page.channel_table.cellWidget(2, i)
            self.assertEqual((level.minimum(), level.value(), level.maximum()), (8, 10, 200))
            self.assertEqual(page.channel_table.cellWidget(1, i).currentText(), "None")
            iris = page.channel_table.cellWidget(3, i)
            expected = ["OPEN", "FWD", "BKWD", "FWD_BKWD"] + (["CENTER"] if i == 3 else [])
            self.assertEqual([iris.itemText(j) for j in range(iris.count())], expected)
            self.assertFalse(page.channel_table.cellWidget(5, i).isChecked())
        level.setValue(125)
        self.assertEqual(page.tests[0]["light_training"]["channels"][2]["light_level"], 125)

    def test_select_saved_inspection_optics_for_one_test(self):
        advanced = AdvancedOpticsDialog()
        self.addCleanup(advanced.deleteLater)
        advanced.pixel_size.setCurrentText("sL990")
        advanced.sample_rate.setCurrentText("4.0")
        advanced.focus_offset.setValue(.375)
        advanced.channel_table.item(0, 3).setText("19.50")
        profile = advanced._snapshot()
        profiles = {"Fast": profile, "Bad": dict(profile, sample_rate="7.0")}
        page = TestsSetupDialog([default_test(1), default_test(2)], optics_files=profiles)
        self.addCleanup(page.deleteLater)
        before = deepcopy(page.tests[0])
        page.matrix.cellWidget(3, 2).setCurrentText("Fast")
        self.assertEqual(page.tests[0], before)
        test = page.tests[1]
        self.assertEqual(test["optics_name"], "Fast")
        self.assertEqual(test["inspection_optics"]["pixel_size"], "sL990")
        self.assertEqual(test["inspection_optics"]["sample_rate"], "4.0")
        self.assertEqual(test["focus_offset"], .375)
        self.assertEqual(test["channels"][0]["light_level"], 19.5)
        before = deepcopy(test)
        with patch.object(QMessageBox, "warning") as warn:
            page.matrix.cellWidget(3, 2).setCurrentText("Bad")
            warn.assert_called_once()
        self.assertEqual(page.tests[1], before)
        self.assertEqual(page.matrix.cellWidget(3, 2).currentText(), "Fast")

    def test_attach_single_then_advanced_nef_and_independent_ido(self):
        page = TestsSetupDialog([default_test(1), default_test(2)])
        self.addCleanup(page.deleteLater)
        page.show()
        row = next(i for i, (_, _, kind) in enumerate(page.PARAMETER_ROWS) if kind == "nef_classifier")
        page.matrix.cellWidget(row - 1, 0).click()
        self.app.processEvents()
        paths = []
        for name, kind in (("alpha", "ST-NEF"), ("beta", "iDO")):
            path = self.path.with_name(name + ".json")
            path.write_text('{"name":"' + name + '", "type":"' + kind + '"}')
            paths.append(str(path))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(paths[0], "")) as picker:
            QTest.mouseDClick(page.matrix.cellWidget(row, 2).findChild(QLineEdit), Qt.LeftButton)
            self.assertEqual(picker.call_args.args[1], "Please select a Classifier for ST-NEF")
        self.assertEqual(page.matrix.cellWidget(row, 2).findChild(QLineEdit).text(), "alpha")
        self.assertTrue(page.tests[1]["run_nef"])
        self.assertFalse(page.tests[0]["run_nef"])
        actions = []

        class SequentialMenu(QMenu):
            def exec(self, pos):
                actions.extend(a.text() for a in self.actions())
                return self.actions()[1]

        class Advanced(NuisanceFilterSetupDialog):
            def exec(self):
                self._add()
                self._finish()
                return self.result()

        with patch("puma_ui.modules.inspection_tests.dialog.QMenu", SequentialMenu), \
                patch("puma_ui.modules.inspection_tests.dialog.NuisanceFilterSetupDialog", Advanced), \
                patch.object(QFileDialog, "getOpenFileName", return_value=(paths[1], "")):
            page._nef_menu(1, page.pos())
        self.assertEqual(actions, ["ST-NEF Classifier...", "Advanced..."])
        self.assertEqual(page.matrix.cellWidget(row, 2).findChild(QLineEdit).text(), "<<multiple>>")
        test = page.tests[1]
        self.assertEqual([c["name"] for c in test["nef"]["classifiers"]], ["alpha", "beta"])
        self.assertTrue(test["run_nef"])
        self.assertFalse(test["nef"]["classifiers"][1]["st_nef"])
        before = deepcopy(test)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            page._select_single_nef(1)
        self.assertEqual(test, before)
        with patch("puma_ui.modules.inspection_tests.dialog.NuisanceFilterSetupDialog") as advanced:
            advanced.return_value.exec.return_value = QDialog.Rejected
            page._view_nef(1)
        self.assertEqual(test, before)
        with patch("puma_ui.modules.inspection_tests.dialog.IdoClassifierDialog") as factory:
            factory.return_value.exec.return_value = QDialog.Accepted
            factory.return_value.result_classifier = {"name": "alpha", "type": "iDO"}
            page._select_ido(1)
        self.assertFalse(test["run_ido"])
        self.assertFalse(test["save_feature_vectors"])
        seen = []

        class Viewer(QDialog):
            def exec(self):
                seen.append(self.findChild(QTreeWidget).topLevelItem(0).text(0))
                return QDialog.Accepted

        with patch("puma_ui.modules.inspection_tests.dialog.QDialog", Viewer):
            page._view_ido(1)
        self.assertEqual(seen, ["alpha"])
        page._set_value(1, "run_ido", True)
        self.assertTrue(test["save_feature_vectors"])

    def test_nef_setup_order_flags_limit_and_cancel(self):
        self.assertEqual(maximum_nef_classifiers(self.store), 5)
        self.path.with_name("config.xml").write_text("<Config><MAXIMUM_NEF_CLASSIFIERS>2</MAXIMUM_NEF_CLASSIFIERS></Config>")
        limit = maximum_nef_classifiers(self.store)
        self.assertEqual(limit, 2)
        state = {"classifiers": [{"name": "Filter"}], "keep_nuisance_defects": True}
        dialog = NuisanceFilterSetupDialog(state, maximum_classifiers=limit)
        self.addCleanup(dialog.deleteLater)
        path = self.path.with_name("bins.NGCls")
        path.write_text('{"type":"iDO", "rough_code":0}')
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")) as picker:
            dialog._add()
            with patch.object(QMessageBox, "warning") as warning:
                dialog._add()
            warning.assert_called_once()
            picker.assert_called_once()
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Rough Code")
        dialog.table.item(1, 2).setCheckState(Qt.Checked)
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Polarity")
        self.assertEqual(dialog._rows()[1]["type"], "ST-NEF")
        dialog.table.item(1, 2).setCheckState(Qt.Unchecked)
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Rough Code")
        dialog._move(-1)
        dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
        dialog.setup_name.setText("filters")
        dialog._save_setup()
        dialog._clear()
        self.assertEqual(dialog.table.rowCount(), 0)
        dialog.saved.setCurrentIndex(0)
        rows = dialog._rows()
        self.assertEqual([row["name"] for row in rows], ["bins", "Filter"])
        self.assertEqual(rows[0]["rough_code"], "0")
        self.assertFalse(rows[0]["enabled"])
        self.assertTrue(rows[1]["keep_nuisance_defects"])
        dialog._remove()
        self.assertEqual(dialog.table.rowCount(), 1)
        dialog._delete_setup()
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertNotIn("filters", dialog.state["saved_setups"])
        dialog.reject()
        self.assertIsNone(dialog.result_state)
        self.assertEqual(state["classifiers"], [{"name": "Filter"}])

    def test_saved_nef_setup_survives_recipe_round_trip(self):
        filters = NuisanceFilterSetupDialog({"classifiers": [{"name": "A"}, {"name": "B", "type": "iDO"}]})
        self.addCleanup(filters.deleteLater)
        filters.setup_name.setText("Line QA")
        filters.table.item(0, 1).setCheckState(Qt.Checked)
        filters._save_setup()
        filters._finish()
        recipe = self.store.new_recipe()
        recipe.update(inspection="NEF", tests=[dict(default_test(1), nef=filters.result_state, run_nef=True)])
        saved = self.store.save_recipe(recipe)
        restored = RecipeStore(self.path).get_recipe(saved["id"])
        dialog = NuisanceFilterSetupDialog(restored["tests"][0]["nef"])
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.saved.currentText(), "Line QA")
        dialog._clear()
        dialog.saved.setCurrentIndex(dialog.saved.findText("Line QA"))
        self.assertEqual(dialog._rows(), filters.result_state["classifiers"])

    def test_coverage_keeps_swaths_together_and_time_requires_validation(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [{"areas": [[0, 0, 1, 1]]}]
        test["sample_plan"].update(selected_count=20, coverage=75)
        defects = [{"id": i, "test": "Test 1", "swath": i // 2} for i in range(8)]
        kept, report = apply_sample_plans(defects, [test])
        self.assertEqual(len(kept), 6)
        self.assertEqual(len({d["swath"] for d in kept}), 3)
        self.assertEqual(report["Test 1"]["coverage"], 75)
        page = TestsSetupDialog([test])
        self.addCleanup(page.deleteLater)
        self.assertEqual(page._test_info_value(test, "estimated_time"), "00:00")
        test["status"] = "Valid"
        self.assertNotEqual(page._test_info_value(test, "estimated_time"), "00:00")

    def test_configured_test_limit_and_deleted_column_reuse(self):
        config = self.path.with_name("Config.xml")
        self.assertEqual(maximum_tests_in_recipe(self.store), 50)
        for value in ("0", "-1", "abc", "1.5"):
            config.write_text(f"<Config><MAXIMUM_TESTS_IN_RECIPE>{value}</MAXIMUM_TESTS_IN_RECIPE></Config>")
            self.assertEqual(maximum_tests_in_recipe(self.store), 50)
        config.write_text("<Config><MAXIMUM_TESTS_IN_RECIPE>60</MAXIMUM_TESTS_IN_RECIPE></Config>")
        self.assertEqual(maximum_tests_in_recipe(self.store), 60)
        config.write_text("<Config><MAXIMUM_TESTS_IN_RECIPE>2</MAXIMUM_TESTS_IN_RECIPE></Config>")
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        window._set_current_recipe(dict(self.store.new_recipe(), wafer_properties={"type": "Blank"}))
        page = window.open_tests_setup()
        self.assertFalse(window.copy_test_action.isEnabled())
        page.add_test_button.click()
        page.tests[0]["focus_offset"] = 5
        page.add_test_button.click()
        self.assertEqual(page.matrix.columnCount(), 3)
        self.assertEqual(page.tests[1]["focus_offset"], 0)
        self.assertFalse(page.add_test_button.isEnabled())
        with patch.object(QMessageBox, "warning") as warn:
            page._add_test()
            self.assertIn("2", warn.call_args.args[2])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.matrix.cellWidget(0, 1).setCurrentText("No Test")
        self.assertTrue(page.add_test_button.isEnabled())
        page.add_test_button.click()
        self.assertEqual([t["name"] for t in page.tests], ["Test 1", "Test 2"])
        self.assertEqual(page.tests[0]["focus_offset"], 0)
        self.assertFalse(page.add_test_button.isEnabled())
        component = InsertComponentDialog(self.store, window.current_recipe)
        self.addCleanup(component.deleteLater)
        self.assertEqual(component.test_count.maximum(), 2)

    def test_reduced_limit_allows_overwriting_existing_tests_but_not_filling_gaps(self):
        tests = [default_test(1), default_test(2)]
        tests[0]["focus_offset"] = 1
        page = TestsSetupDialog(tests, maximum_tests=1)
        self.addCleanup(page.deleteLater)
        self.assertFalse(page.add_test_button.isEnabled())
        page.copy_current_test()
        page._select_test(1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertTrue(page.paste_current_test())
        self.assertEqual(page.tests[1]["focus_offset"], 1)
        self.assertEqual(page.tests[1]["name"], "Test 2")

        recipe = self.store.new_recipe()
        self.store.save_component_bundle("Source", recipe, {"Test 1": tests[0], "Test 2": tests[1]})
        dialog = InsertComponentDialog(self.store, recipe)
        self.addCleanup(dialog.deleteLater)
        dialog.test_count.setValue(2)
        dialog._add_test()
        row = dialog._component_names().index("Test 2")
        dialog.component_combos[row].setCurrentText("Source")
        dialog._insert()
        self.assertEqual([t["mode"] for t in dialog.result_recipe["tests"]], ["No Test", "Random"])

        self.path.with_name("Config.xml").write_text("<Config><MAXIMUM_TESTS_IN_RECIPE>1</MAXIMUM_TESTS_IN_RECIPE></Config>")
        limited = InsertComponentDialog(self.store, dialog.result_recipe)
        self.addCleanup(limited.deleteLater)
        limited._add_test()
        row = limited._component_names().index("Test 1")
        limited.component_combos[row].setCurrentText("Source")
        limited._insert()
        self.assertIsNone(limited.result_recipe)
        self.assertIn("Maximum tests", limited.table.item(row, 2).text())

    def test_blank_only_mode_cannot_run_as_a_patterned_test(self):
        tests = [default_test(1, "Blank")]
        recipe = dict(self.store.new_recipe(), tests=tests, wafer_properties={"type": "Patterned"})
        self.assertTrue(any("requires a Blank" in e for e in machine_setup_errors(recipe, ["Test 1"])))
        page = TestsSetupDialog(tests)
        self.addCleanup(page.deleteLater)
        mode = page.matrix.cellWidget(0, 1)
        self.assertEqual(mode.currentIndex(), -1)
        mode.setCurrentText("Random")
        self.assertEqual(page.tests[0]["mode"], "Random")
        self.assertEqual(page.tests[0]["care_areas"].get("coordinate_space", "die"), "die")

    def test_menu_copy_paste_and_mode_delete_confirmations(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        first, second = default_test(1), default_test(2)
        first["channels"][0]["light_level"] = 32
        second["name"] = "Target"
        recipe = dict(self.store.new_recipe(), tests=[first, second], alignment={"sites_defined": True},
                      wafer_map={"die_pattern_defined": True},
                      lot_plan={"assignments": {"1": ["Test 1", "Target"]}, "repeat_counts": {"1:Target": 4}})
        window._set_current_recipe(recipe)
        page = window._navigate_to("tests")
        header = page.matrix.horizontalHeader()
        header.sectionClicked.emit(1)
        self.assertTrue(window.copy_test_action.isEnabled())
        self.assertFalse(window.paste_test_action.isEnabled())
        window.copy_test_action.trigger()
        header.sectionClicked.emit(2)
        before = deepcopy(page.tests)
        self.assertTrue(window.paste_test_action.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            window.paste_test_action.trigger()
        self.assertEqual(page.tests, before)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            window.paste_test_action.trigger()
        self.assertEqual(page.tests[1], dict(before[0], name="Target"))
        page.tests[1]["channels"][0]["light_level"] = 12
        self.assertEqual(page.tests[0]["channels"][0]["light_level"], 32)
        mode = page.matrix.cellWidget(0, 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            mode.setCurrentText("No Test")
        self.assertEqual(mode.currentText(), "Random")
        self.assertEqual(page.tests[1]["channels"][0]["light_level"], 12)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            mode.setCurrentText("No Test")
        self.assertFalse(window.copy_test_action.isEnabled())
        self.assertTrue(window.paste_test_action.isEnabled())
        self.assertFalse(page.matrix.cellWidget(1, 2).isEnabled())
        page._finish()
        self.assertEqual(window.current_recipe["lot_plan"]["assignments"]["1"], ["Test 1"])
        self.assertEqual(window.current_recipe["lot_plan"]["repeat_counts"], {})

    def test_last_test_deletion_survives_save_and_reopen(self):
        page = TestsSetupDialog([dict(default_test(1), name="Old test", focus_offset=5)])
        self.addCleanup(page.deleteLater)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.matrix.cellWidget(0, 1).setCurrentText("No Test")
        page._finish()
        recipe = dict(self.store.new_recipe(), inspection="Empty", tests=page.result_tests)
        saved = self.store.save_recipe(recipe, event="Save Inspection")
        loaded = prepare_loaded_recipe(self.store.get_recipe(saved["id"]))
        self.assertEqual(loaded["tests"][0]["mode"], "No Test")
        self.assertEqual(loaded["tests"][0]["status"], "Undefined")
        self.assertEqual(loaded["tests"][0]["focus_offset"], 0)
        self.assertEqual(default_run_setup(loaded)["selected_tests"], [])

    def test_modes_and_one_test_limit_cover_empty_columns_and_paste(self):
        patterned = TestsSetupDialog(maximum_tests=1)
        self.addCleanup(patterned.deleteLater)
        mode = patterned.matrix.cellWidget(0, 1)
        self.assertEqual([mode.itemText(i) for i in range(mode.count())], ["Random", "Mixed", "No Test"])
        self.assertTrue(patterned.add_test_button.isEnabled())
        patterned.add_test_button.click()
        self.assertEqual(patterned.tests[0]["mode"], "Random")
        self.assertFalse(patterned.add_test_button.isEnabled())
        blank = TestsSetupDialog([default_test(1, "Blank"), dict(default_test(2), mode="No Test")],
                                 wafer_type="Blank", maximum_tests=1)
        self.addCleanup(blank.deleteLater)
        self.assertEqual(blank.matrix.cellWidget(0, 1).currentText(), "Test")
        blank.copy_current_test()
        blank._select_test(1)
        self.assertFalse(blank.can_paste_test())
        with patch.object(QMessageBox, "warning"):
            self.assertFalse(blank.paste_current_test())
            blank.matrix.cellWidget(0, 2).setCurrentText("Test")
        self.assertEqual(blank.matrix.cellWidget(0, 2).currentText(), "No Test")
        self.assertEqual(blank.tests[1]["mode"], "No Test")
        blank._select_test(0)
        self.assertTrue(blank.can_paste_test())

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
        imported = restored["tests"][0]["care_areas"]["groups"][0]
        self.assertEqual(imported["areas"], ca["groups"][0]["areas"])
        self.assertFalse(imported["registered"])
        self.assertFalse(imported["verified"])
        self.assertTrue(any("Registration and verification required" in error
                            for error in validate_test(restored["tests"][0])))
        self.assertFalse(restored["test_setup_valid"])
        self.assertFalse(restored["tests"][0]["light_trained"])
        self.assertTrue(recipe["tests"][0]["light_trained"])

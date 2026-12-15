from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.image_display import AdvancedOpticsDialog
from puma_ui.modules.wafer_map.dialog import WaferMapSetupDialog
from puma_ui.modules.results_review import ReviewWorkspace
from puma_ui.modules.results_review.dialogs import AdvancedReviewOpticsSettingsDialog
from puma_ui.qt_compat import QApplication, QDialog, QMessageBox, Qt
from puma_ui.recipe_store import RecipeStore

from manual_ui_helpers import QTest, process_events


def review_result():
    defects = []
    for identifier, (die_x, die_y) in enumerate(((0, 0), (1, 0), (1, 1), (3, 2)), 1):
        defects.append({
            "id": identifier,
            "x": float(identifier),
            "y": float(identifier),
            "die_x": die_x,
            "die_y": die_y,
            "test": "Test 1",
            "class_code": 0,
            "signal": 100.0,
            "size_um": 0.2,
            "marked": identifier in {2, 4},
        })
    return {
        "id": "review-a-b",
        "inspection": "Deep",
        "device": "Device1",
        "step": "Layer1",
        "status": "Complete",
        "lot_id": "LOT-AB",
        "wafer_id": "W01",
        "selected_tests": ["Test 1"],
        "defects": defects,
        "defect_count": len(defects),
    }


class ManualAppendixStartupAndShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = RecipeStore(Path(self.temp.name) / "recipes.json", default_recipes=[])

    def tearDown(self):
        for widget in list(QApplication.topLevelWidgets()):
            widget.close()
        process_events()
        self.temp.cleanup()

    def make_window(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        window.show()
        process_events(20)
        return window

    @staticmethod
    def action(window, text):
        return next(action for action in window.findChildren(type(window.user_manual_action)) if action.text() == text)

    def test_software_startup_and_shutdown_confirmation_from_ctrl_q(self):
        window = self.make_window()
        self.assertTrue(window.isVisible())
        self.assertIn("Puma", window.windowTitle())
        self.assertEqual(window._active_route_key, "home")
        self.assertEqual(window._navigation_history, ["home"])
        self.assertIs(window.workspace_stack.currentWidget(), window.home_page)
        self.assertTrue(window.home_button.isChecked())
        self.assertFalse(window.setup_breadcrumb.isChecked())
        self.assertTrue(window.left_navigation.isHidden())
        self.assertFalse(window.back_button.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.No) as question:
            QTest.keyClick(window, Qt.Key_Q, Qt.ControlModifier)
            process_events()
        question.assert_called_once()
        self.assertTrue(window.isVisible())
        with patch("puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.Yes):
            QTest.keyClick(window, Qt.Key_Q, Qt.ControlModifier)
            process_events()
        self.assertFalse(window.isVisible())

    def test_main_shortcuts_match_manual_and_conflicts_are_removed(self):
        window = self.make_window()
        expected = {
            "New Inspection": "Ctrl+N",
            "Save Inspection": "Ctrl+I",
            "Print Window": "Ctrl+P",
            "Shutdown Application...": "Ctrl+Q",
            "Wafer Handling": "Ctrl+W",
            "Substrate Tracking...": "Ctrl+J",
            "Carrier Management...": "Ctrl+K",
            "Set E10 States...": "Ctrl+Shift+F",
            "Diagnostics GUI...": "Ctrl+G",
            "Smart Diagnostics GUI...": "Ctrl+T",
            "Reset Wafermap Zoom": "Ctrl+R",
            "User Manual": "F1",
        }
        for label, shortcut in expected.items():
            self.assertEqual(self.action(window, label).shortcut().toString(), shortcut)
        self.assertEqual(self.action(window, "Inspection Queue").shortcut().toString(), "")
        self.assertEqual(self.action(window, "Run One Wafer").shortcut().toString(), "")
        self.assertEqual(self.action(window, "Review Wafer").shortcut().toString(), "")

    def test_main_function_keys_adjust_manual_optics_controls(self):
        window = self.make_window()
        window._set_automatic_light(False)
        start_magnification = window.pixel_size_combo.currentText()
        start_light = window.illumination_spin.value()
        start_focus = window.focus_offset_spin.value()
        QTest.keyClick(window, Qt.Key_F3)
        QTest.keyClick(window, Qt.Key_F5)
        QTest.keyClick(window, Qt.Key_F7)
        process_events()
        self.assertNotEqual(window.pixel_size_combo.currentText(), start_magnification)
        self.assertEqual(window.illumination_spin.value(), start_light + 1)
        self.assertEqual(window.focus_offset_spin.value(), start_focus + 1)
        QTest.keyClick(window, Qt.Key_F4)
        QTest.keyClick(window, Qt.Key_F6)
        QTest.keyClick(window, Qt.Key_F8)
        process_events()
        self.assertEqual(window.pixel_size_combo.currentText(), start_magnification)
        self.assertEqual(window.illumination_spin.value(), start_light)
        self.assertEqual(window.focus_offset_spin.value(), start_focus)

    def test_navigation_strip_uses_manual_configure_action(self):
        window = self.make_window()
        self.assertEqual(window.configure_button.text(), "Configure")
        self.assertIsNone(window.configure_button.menu())
        with patch("puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.Yes):
            window._navigate_to("home")
        with patch.object(PumaMainWindow, "configure_recipe_overview") as configure:
            window._configure_recipe_overview()
        self.assertEqual(window._active_route_key, "setup")
        configure.assert_called_once_with()

    def test_view_menu_controls_toolbar_status_and_wafermap_image_state(self):
        window = self.make_window()
        window.standard_toolbar_action.setChecked(False)
        window.optics_toolbar_action.setChecked(False)
        window.setup_toolbar_action.setChecked(False)
        window.status_bar_action.setChecked(False)
        process_events()
        self.assertTrue(all(widget.isHidden() for widget in window.standard_toolbar_widgets))
        self.assertTrue(all(widget.isHidden() for widget in window.optics_toolbar_widgets))
        self.assertTrue(all(widget.isHidden() for widget in window.setup_toolbar_widgets))
        self.assertTrue(window.statusBar().isHidden())

        window.standard_toolbar_action.setChecked(True)
        window.optics_toolbar_action.setChecked(True)
        window.setup_toolbar_action.setChecked(True)
        window.status_bar_action.setChecked(True)
        self.assertFalse(window.toggle_wafermap_image_action.isEnabled())
        window.acquire_wafermap_image_action.trigger()
        window.wafermap_zoom_combo.setCurrentText("25")
        window.reset_wafermap_zoom()
        process_events()
        self.assertTrue(window.wafermap_image_acquired)
        self.assertTrue(window.wafermap_image_visible)
        self.assertTrue(window.wafermap_image_button.isEnabled())
        self.assertTrue(window.toggle_wafermap_image_action.isEnabled())
        self.assertTrue(window.toggle_wafermap_image_action.isChecked())
        window.toggle_wafermap_image_action.trigger()
        self.assertFalse(window.wafermap_image_visible)
        window.toggle_wafermap_image_action.trigger()
        self.assertTrue(window.wafermap_image_visible)
        self.assertEqual(window.wafermap_zoom_combo.currentText(), "100")

    def test_manual_top_level_menu_paths_are_present(self):
        window = self.make_window()

        def actions(menu_name):
            menu = next(
                action.menu()
                for action in window.menuBar().actions()
                if action.text() == menu_name
            )
            return {action.text() for action in menu.actions()}

        self.assertTrue({
            "Select Inspection", "Wafer", "Tests", "Lot Plan",
            "Wafer Post Processing", "Setup Run", "Save Inspection",
        }.issubset(actions("Set Up")))
        setup_action = next(action for action in window.menuBar().actions() if action.text() == "Set Up")
        setup_run = next(action for action in setup_action.menu().actions() if action.text() == "Setup Run")
        self.assertEqual(
            [action.text() for action in setup_run.menu().actions()],
            ["Run One Wafer", "View Current Run Log", "Snapshot Review"],
        )
        setup_labels = [action.text() for action in setup_action.menu().actions() if action.text()]
        self.assertEqual(setup_labels[:8], [
            "Select Inspection",
            "Wafer",
            "Tests",
            "Lot Plan",
            "Wafer Post Processing",
            "Setup Run",
            "Save Inspection",
            "Recipe Generation...",
        ])
        self.assertIn("End", setup_labels)
        self.assertTrue({
            "Inspection Queue", "Lot Plan", "Snapshot Review", "View Run Log",
        }.issubset(actions("Run")))
        self.assertTrue({
            "Select Lot Results", "Import KLARF...", "Adjust Defect Location...",
            "Adjust Die Origin...", "Optics Selector...", "Sensitivity Tuner...",
        }.issubset(actions("Review")))
        self.assertTrue({
            "Reset Wafermap Zoom", "Wafermap Image", "Images", "Toolbars",
            "Image Display", "Lot Summary", "Camera Image",
        }.issubset(actions("View")))
        view_action = next(action for action in window.menuBar().actions() if action.text() == "View")
        wafermap_action = next(
            action for action in view_action.menu().actions()
            if action.text() == "Wafermap Image"
        )
        self.assertEqual(
            {action.text() for action in wafermap_action.menu().actions()},
            {"Acquire", "Toggle WaferMap Image"},
        )
        toolbar_action = next(action for action in view_action.menu().actions() if action.text() == "Toolbars")
        self.assertTrue({"Review Toolbar", "Review Image Toolbar"}.issubset(
            {action.text() for action in toolbar_action.menu().actions()}
        ))

    def test_main_menu_setup_selects_an_existing_recipe(self):
        window = self.make_window()
        self.assertEqual(window._active_route_key, "home")
        with patch.object(window, "open_inspection_recipe") as open_recipe:
            window.home_setup_button.click()
            process_events()
            open_recipe.assert_not_called()
            window.left_nav_buttons["select_inspection"].click()
            process_events()
        open_recipe.assert_called_once()
        self.assertEqual(window._active_route_key, "setup")
        self.assertFalse(window.left_navigation.isHidden())
        self.assertEqual(
            window.left_nav_buttons["recipe_generation"].toolTip(),
            "Define AutoLearn-Ready recipes. Recipe Generation is part of the XP option.",
        )
        with patch("puma_ui.main_window.XPRecipeGeneratorDialog") as generator:
            generator.return_value.exec.return_value = QDialog.Rejected
            generator.return_value.generated_recipes = []
            window.left_nav_buttons["recipe_generation"].click()
        generator.assert_called_once()

    def test_review_toolbar_visibility_controls_are_reversible(self):
        dialog = ReviewWorkspace(review_result())
        dialog.show()
        process_events(20)
        dialog.set_review_toolbar_visible(False)
        dialog.set_review_image_toolbar_visible(False)
        process_events()
        self.assertTrue(all(widget.isHidden() for widget in dialog.review_toolbar_widgets))
        self.assertTrue(all(widget.isHidden() for widget in dialog.review_image_toolbar_widgets))
        dialog.set_review_toolbar_visible(True)
        dialog.set_review_image_toolbar_visible(True)
        process_events()
        self.assertTrue(all(widget.isVisible() for widget in dialog.review_toolbar_widgets))
        self.assertTrue(all(widget.isVisible() for widget in dialog.review_image_toolbar_widgets))

    def test_images_opens_the_last_alignment_swath_not_the_acquisition_window(self):
        window = self.make_window()
        window.current_recipe["alignment"] = {
            "mode": "BF",
            "site_images": ["Low Mag Site", "High Mag Site"],
        }
        swath = window.open_last_alignment_swath_image()
        process_events(20)
        self.assertEqual(swath.windowTitle(), "Last Alignment Swath Image")
        self.assertEqual(swath.current_image.currentText(), "High Mag Site")
        self.assertIsNone(window.image_display_window)

    def test_secs_manual_paths_change_persisted_state(self):
        window = self.make_window()

        tools_action = next(action for action in window.menuBar().actions() if action.text() == "Tools")
        secs_action = next(action for action in tools_action.menu().actions() if action.text() == "SECS")
        secs_labels = [action.text() for action in secs_action.menu().actions()]
        self.assertEqual(secs_labels, [
            "Enable Communication", "Disable Communication", "",
            "Offline Equipment", "Online/Remote Mode", "Online/Local Mode", "",
            "Set E10 States...", "Set Equipment Constants...",
            "Send Message To Host...", "Synchronize Clock", "",
            "ProcessProgram Upload", "ProcessProgram Download",
        ])
        self.assertTrue(window.secs_disable_action.isEnabled())
        self.assertFalse(window.secs_enable_action.isEnabled())
        self.assertFalse(window.secs_local_action.isEnabled())
        self.assertTrue(window.secs_remote_action.isEnabled())
        self.assertTrue(window.secs_upload_action.isEnabled())

        self.assertTrue(window.set_secs_communication(False))
        communication = self.store.get_preferences()["communication"]
        self.assertFalse(communication["secs_enabled"])
        self.assertEqual(communication["control_mode"], "Local")
        self.assertTrue(window.secs_enable_action.isEnabled())
        self.assertFalse(window.secs_disable_action.isEnabled())
        self.assertFalse(window.secs_offline_action.isEnabled())
        self.assertFalse(window.secs_remote_action.isEnabled())
        self.assertFalse(window.secs_local_action.isEnabled())
        self.assertTrue(window.secs_e10_action.isEnabled())
        self.assertFalse(window.secs_host_message_action.isEnabled())
        self.assertFalse(window.secs_sync_clock_action.isEnabled())
        self.assertFalse(window.secs_upload_action.isEnabled())
        self.assertFalse(window.secs_download_action.isEnabled())
        self.assertFalse(window.set_secs_control_mode("Remote"))

        self.assertTrue(window.set_secs_communication(True))
        self.assertTrue(window.set_secs_control_mode("Remote"))
        communication = self.store.get_preferences()["communication"]
        self.assertTrue(communication["secs_enabled"])
        self.assertEqual(communication["control_mode"], "Remote")
        self.assertFalse(window.secs_disable_action.isEnabled())
        self.assertFalse(window.secs_offline_action.isEnabled())
        self.assertFalse(window.secs_remote_action.isEnabled())
        self.assertTrue(window.secs_local_action.isEnabled())
        self.assertFalse(window.set_secs_control_mode("Offline"))
        self.assertEqual(self.store.get_preferences()["communication"]["control_mode"], "Remote")
        self.assertTrue(window.set_secs_control_mode("Local"))
        self.assertEqual(self.store.get_preferences()["communication"]["control_mode"], "Local")
        self.assertTrue(window.secs_disable_action.isEnabled())

        window.synchronize_host_clock()
        admin = self.store.get_preferences()["system_admin"]
        self.assertIn("Clock synchronized", admin["host_messages"][-1]["message"])

    def test_ctrl_w_invokes_wafer_handling_entry(self):
        window = self.make_window()
        fake = type("FakeWaferHandling", (), {
            "result_state": lambda self: None,
            "exec": lambda self: QDialog.Rejected,
        })
        with patch("puma_ui.main_window.WaferHandlingDialog", return_value=fake()) as dialog:
            QTest.keyClick(window, Qt.Key_W, Qt.ControlModifier)
            process_events()
        dialog.assert_called_once()

    def test_setup_optics_batch_updates_camera_once_and_restores_brightfield(self):
        window = self.make_window()
        window._navigate_to("setup")
        window.aperture_spin.setValue(37)
        window.open_image_display()
        camera = window.image_display_window
        view = camera.viewport
        self.assertEqual(view.toolbar_optics["aperture"], 37)
        self.assertFalse(window.apply_optics_button.isEnabled())
        before = view.grab().toImage()
        window.disengage_optics_button.click()
        with patch.object(camera, "set_toolbar_optics", wraps=camera.set_toolbar_optics) as sync:
            window.imaging_mode_combo.setCurrentText("DarkField")
            self.assertFalse(window.aperture_spin.isEnabled())
            self.assertEqual(window.aperture_spin.value(), 100)
            window.auto_light_button.click()
            window.illumination_spin.setValue(71)
            window.pixel_size_combo.setCurrentIndex(2)
            window.focus_offset_spin.setValue(0.125)
            sync.assert_not_called()
            self.assertEqual(before, view.grab().toImage())
            window.apply_optics_button.click()
            sync.assert_called_once()
        self.assertNotEqual(before, view.grab().toImage())
        self.assertEqual(view.toolbar_optics["focus_offset"], 0.125)
        self.assertEqual(view.toolbar_optics["light_level"], 71)
        self.assertEqual(view._optical_zoom(), 4 * view.zoom_percent)
        camera._acquire_image()
        captured = view.capture["optics"]["toolbar_optics"]
        window.imaging_mode_combo.setCurrentText("BrightField")
        self.assertEqual(window.aperture_spin.value(), 37)
        window.aperture_spin.setValue(52)
        window.engage_optics_button.click()
        self.assertEqual(window.imaging_mode_combo.currentText(), "DarkField")
        window.imaging_mode_combo.setCurrentText("BrightField")
        self.assertEqual(view.toolbar_optics["aperture"], 37)
        self.assertEqual(captured["aperture"], 100)
        self.assertTrue(window.aperture_spin.isEnabled())
        window.ruler_button.click()
        self.assertTrue(view.show_ruler)

    def test_advanced_optics_cancel_and_apply_respect_disengaged_setup(self):
        window = self.make_window()
        window._navigate_to("setup")
        window.aperture_spin.setValue(41)
        window.imaging_mode_combo.setCurrentText("DarkField")
        window.disengage_optics_button.click()
        original = window.current_recipe.get("review_optics")

        def edit(dialog):
            dialog.imaging_mode.setCurrentText("BrightField")
            self.assertEqual(dialog.aperture.value(), 41)
            dialog.focus_step.setValue(0.025)
            dialog.focus_offset.setValue(-0.125)

        with patch.object(AdvancedReviewOpticsSettingsDialog, "exec", edit):
            window.open_review_optics()
        self.assertEqual(window.focus_offset_spin.value(), 0)
        self.assertEqual(window.current_recipe.get("review_optics"), original)
        with patch.object(AdvancedReviewOpticsSettingsDialog, "exec", lambda d: (edit(d), d._accept())):
            window.open_review_optics()
        self.assertEqual(window.focus_offset_spin.value(), -0.125)
        self.assertEqual(window.focus_offset_spin.singleStep(), 0.025)
        self.assertFalse(window.optics_engaged)
        self.assertEqual(window.optics_applied_settings["focus_offset"], -0.125)
        self.assertEqual(window.current_recipe["review_optics"]["aperture"], 41)
        saved = window.current_recipe.copy()
        window.ruler_button.click()
        window._reset_toolbar_optics({})
        self.assertEqual(window.optics_applied_settings, window._default_toolbar_optics)
        self.assertFalse(window.ruler_visible)
        window._reset_toolbar_optics(saved)
        self.assertEqual(window.focus_offset_spin.value(), -0.125)
        self.assertEqual(window.aperture_spin.value(), 41)
        review = ReviewWorkspace(review_result(), current_recipe=saved)
        self.assertEqual(review.review_optics_state["aperture"], window.review_optics_files["DefaultReview"]["aperture"])

    def test_manual_alignment_keeps_darkfield_and_automatic_controls_disabled(self):
        window = self.make_window()
        window.imaging_mode_combo.setCurrentText("DarkField")
        window.enable_optics_for_manual_alignment()
        self.assertFalse(window.aperture_spin.isEnabled())
        self.assertFalse(window.illumination_spin.isEnabled())
        self.assertFalse(window.apply_optics_button.isEnabled())

    def test_named_optics_xml_is_shared_persistent_and_separate_from_inspection(self):
        window = self.make_window()
        dialog = AdvancedReviewOpticsSettingsDialog(
            window.optics_applied_settings, window.review_optics_files, window,
        )
        dialog.focus_step.setValue(0.003)
        dialog.focus_step.stepUp()
        dialog.focus_offset.stepUp()
        self.assertEqual(dialog.focus_offset.value(), 0.004)
        dialog.named_settings.setCurrentText("A" * 22)
        with patch.object(QMessageBox, "warning") as warning:
            dialog._save_file()
            warning.assert_called_once()
        self.assertNotIn("A" * 22, dialog.files)
        custom = "A" * 21
        dialog.named_settings.setCurrentText(custom)
        dialog._save_file()
        dialog.named_settings.setCurrentText("DefaultReview")
        dialog._save_file()
        self.assertEqual(window.focus_offset_spin.value(), 0)
        dialog.reject()
        review = ReviewWorkspace(review_result(), parent=window)
        self.assertIs(review.review_optics_files, dialog.files)
        self.assertEqual(review.review_focus.value(), 0.004)
        self.assertEqual(review.review_focus.singleStep(), 0.004)
        inspection = AdvancedOpticsDialog(window)
        self.assertNotIn("DefaultReview", inspection.profiles)
        self.assertNotIn("DefaultInspection", dialog.files)
        self.assertIn("DefaultAlignmentLowMag", inspection.profiles)
        self.assertIn("DefaultInspection", inspection.profiles)
        folder = self.store.path.parent / "Optics" / "Review"
        self.assertTrue((folder / (custom + ".xml")).is_file())
        reopened = self.make_window()
        self.assertEqual(reopened.focus_offset_spin.value(), 0.004)
        editor = AdvancedReviewOpticsSettingsDialog(
            reopened.optics_applied_settings, reopened.review_optics_files, reopened,
        )
        editor.focus_offset.setValue(1.25)
        editor.named_settings.setCurrentText(custom)
        editor._load_file()
        self.assertEqual(editor.focus_offset.value(), 0.004)
        long_default = "DefaultScribeLinesDefinitionHighMag"
        editor.named_settings.setCurrentText(long_default)
        editor._save_file()
        self.assertEqual(reopened.review_optics_files[long_default]["focus_step"], 0.004)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            editor._delete_file()
        self.assertFalse((folder / (long_default + ".xml")).exists())
        self.assertNotIn(long_default, self.make_window().review_optics_files)

    def test_advanced_review_optics_apply_then_cancel_retains_only_applied_values(self):
        review = ReviewWorkspace(review_result())
        review.show()
        review.optics_engage_button.click()
        review.review_focus.setValue(2)
        dialog = AdvancedReviewOpticsSettingsDialog(
            review._optics_form_values(), review.review_optics_files, review, review._install_optics_values,
        )
        dialog.show()
        dialog.focus_offset.setValue(1.25)
        self.assertEqual(review.review_optics_state["focus_offset"], 0)
        dialog._apply()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(review.review_optics_state["focus_offset"], 1.25)
        self.assertFalse(review.optics_engaged)
        dialog.focus_offset.setValue(2.5)
        dialog.reject()
        self.assertEqual(review.review_focus.value(), 1.25)
        self.assertEqual(review.image_widgets[0].optics["focus_offset"], 1.25)
        self.assertIsNone(review._pending_optics)

    def test_inspection_optics_alignment_and_light_training_use_inspection_pixels(self):
        from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test

        window = self.make_window()
        window._navigate_to("setup")
        window.wafer_runtime_state["wafer_loaded"] = True
        inspection = AdvancedOpticsDialog(window)
        inspection.named_settings.setCurrentText("DefaultAlignmentLowMag")
        inspection.pixel_size.setCurrentText("SL8687")
        inspection.focus_offset.setValue(1.234)
        inspection._save_named_setting()
        window.open_alignment_menu()
        camera = window.workspace_pages["alignment"].image_display
        self.assertEqual(camera.machine_optics["pixel_size"], "SL8687")
        self.assertEqual(camera.machine_optics["focus"], "1.234 um")
        before = window.optics_applied_settings.copy()
        test = default_test(1)
        test["inspection_optics"]["pixel_size"] = "SL890"
        test["care_areas"]["groups"].append({
            "name": "CA 1", "kind": "Care Area", "enabled": True, "areas": [[0, 0, 1, 1]],
        })
        test["fourier_trained"] = True
        setup = TestsSetupDialog([test], parent=window)
        setup.setWindowFlags(Qt.Widget)
        with patch("puma_ui.modules.inspection_tests.dialog.LightTrainingDialog") as light:
            light.return_value.exec.return_value = QDialog.Rejected
            setup._light_training()
            light.assert_called_once()
        self.assertEqual(camera.machine_optics["pixel_size"], "SL890")
        self.assertEqual(window.optics_applied_settings, before)

    def test_wafer_map_optics_change_only_on_definition_mode_transitions(self):
        window = self.make_window()
        page = WaferMapSetupDialog(parent=window)
        for name, focus in (("DefaultSetupLowMag", 1), ("DefaultSetupHighMag", 2),
                            ("DefaultScribeLinesDefinitionHighMag", 3)):
            window.review_optics_files[name]["focus_offset"] = focus
        page._begin_wafer_map_sites()
        self.assertEqual(window.focus_offset_spin.value(), 1)
        for point in ((1000, 2000), (5000, 8000), (12000, 18000)):
            page.set_stage_position(*point)
            page._mark_current_site()
        self.assertEqual(window.focus_offset_spin.value(), 2)
        page._site_back()
        self.assertEqual(window.focus_offset_spin.value(), 1)
        page._leave_site_selection()
        page._apply_die_values("wafer_map", 4000, 6000)
        page.die_value_sites = [(1000, 2000), (5000, 8000)]
        page._open_scribe_lines()
        self.assertEqual(window.focus_offset_spin.value(), 3)
        self.assertEqual(window.image_display_window.viewport._view_stage(), (5000, 8000))
        page._cancel_scribe_lines()
        window._set_automatic_light(False)
        window.illumination_spin.setValue(43)
        before = window.optics_applied_settings.copy()
        page._open_reticle_size()
        self.assertEqual(window.optics_applied_settings, before)
        with patch.object(QMessageBox, "information", return_value=QMessageBox.Yes):
            page.reticle_page.reject()
        page._open_edit_map()
        self.assertEqual(window.focus_offset_spin.value(), 1)
        self.assertTrue(window.automatic_light)

    def test_review_optics_shortcuts_ruler_and_setup_camera_restoration(self):
        window = self.make_window()
        window._navigate_to("setup")
        window.open_image_display()
        view = window.image_display_window.viewport
        setup = view.toolbar_optics.copy()
        dialog = ReviewWorkspace(review_result(), parent=window)
        dialog.show()
        process_events()
        self.assertEqual(dialog.review_optics_state["light_level"], 100)
        self.assertEqual(dialog.review_optics_state["aperture"], 20)
        dialog.review_aperture.setValue(47)
        dialog.optics_engage_button.click()
        before = dict(dialog.review_optics_state)
        dialog.review_imaging_mode.setCurrentText("DarkField")
        QTest.keyClick(dialog, Qt.Key_F3)
        QTest.keyClick(dialog, Qt.Key_F7)
        QTest.keyClick(dialog, Qt.Key_P, Qt.ControlModifier)
        self.assertEqual(dialog.review_aperture.value(), 100)
        self.assertFalse(dialog.review_aperture.isEnabled())
        self.assertEqual(dialog.review_optics_state, before)
        self.assertEqual(view.toolbar_optics, before)
        dialog.apply_optics_button.click()
        self.assertEqual(view.toolbar_optics["pixel_size"], dialog.review_pixel_size.currentText())
        self.assertGreater(view.toolbar_optics["focus_offset"], 0)
        dialog.review_imaging_mode.setCurrentText("BrightField")
        self.assertEqual(dialog.review_aperture.value(), 47)
        dialog.optics_engage_button.click()
        self.assertEqual(dialog.review_imaging_mode.currentText(), "DarkField")
        dialog.sizing_ruler_button.click()
        dialog._select_id(2)
        self.assertTrue(view.show_ruler)
        self.assertEqual(view.review_defect["id"], 2)
        self.assertTrue(all(image.show_ruler for image in dialog.image_widgets))
        dialog.close()
        self.assertEqual(view.toolbar_optics, setup)
        self.assertFalse(view.show_ruler)
        self.assertIsNone(view.review_defect)

    def test_review_navigation_selection_filter_and_optics_shortcuts(self):
        result = review_result()
        dialog = ReviewWorkspace(
            result,
            current_recipe={"wafer_map": {"reticle_width": 2, "reticle_height": 2}},
        )
        dialog.show()
        process_events(20)
        first = dialog.selected_id

        QTest.keyClick(dialog, Qt.Key_F12)
        process_events()
        self.assertNotEqual(dialog.selected_id, first)
        QTest.keyClick(dialog, Qt.Key_F11)
        process_events()
        self.assertEqual(dialog.selected_id, first)

        QTest.keyClick(dialog, Qt.Key_F10)
        process_events()
        self.assertEqual(dialog.selected_id, 2)
        QTest.keyClick(dialog, Qt.Key_F10, Qt.ShiftModifier)
        process_events()
        self.assertEqual(dialog.selected_id, 3)
        QTest.keyClick(dialog, Qt.Key_F8, Qt.ShiftModifier)
        process_events()
        self.assertEqual(dialog.selected_id, 4)

        QTest.keyClick(dialog, Qt.Key_L, Qt.ControlModifier)
        process_events()
        self.assertIn(dialog.selected_id, {2, 4})
        QTest.keyClick(dialog, Qt.Key_L, Qt.ControlModifier | Qt.ShiftModifier)
        process_events()
        self.assertIn(dialog.selected_id, {2, 4})

        QTest.keyClick(dialog, Qt.Key_S, Qt.ControlModifier)
        process_events()
        self.assertEqual(len(dialog.selected_ids), 1)
        QTest.keyClick(dialog, Qt.Key_A, Qt.ControlModifier)
        process_events()
        self.assertEqual(len(dialog.selected_ids), 4)
        QTest.keyClick(dialog, Qt.Key_Q, Qt.ControlModifier)
        process_events()
        self.assertEqual(len(dialog.visible_defects), 0)
        QTest.keyClick(dialog, Qt.Key_R, Qt.ControlModifier)
        process_events()
        self.assertEqual(len(dialog.visible_defects), 4)

        QTest.keyClick(dialog, Qt.Key_F5)
        self.assertEqual(dialog.review_optics_state["light_level"], 100)
        dialog.light_mode_button.click()
        before = dict(dialog.review_optics_state)
        for key in (Qt.Key_F3, Qt.Key_F5, Qt.Key_F7):
            QTest.keyClick(dialog, key)
        QTest.keyClick(dialog, Qt.Key_P, Qt.ControlModifier)
        process_events()
        self.assertGreater(dialog.review_optics_state["magnification_step"], before["magnification_step"])
        self.assertGreater(dialog.review_optics_state["light_level"], before["light_level"])
        self.assertGreater(dialog.review_optics_state["focus_offset"], before["focus_offset"])
        self.assertGreater(dialog.review_optics_state["aperture"], before["aperture"])

    def test_review_quick_image_shortcuts_update_selected_defect(self):
        dialog = ReviewWorkspace(review_result())
        dialog.show()
        process_events(20)
        QTest.keyClick(dialog, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
        process_events()
        defect = next(item for item in dialog.result["defects"] if item["id"] == dialog.selected_id)
        self.assertEqual(defect["manual_image_settings"]["image_optics"], "Current Review Optics")
        QTest.keyClick(dialog, Qt.Key_T, Qt.ControlModifier | Qt.ShiftModifier)
        process_events()
        self.assertEqual(defect["manual_image_settings"]["image_optics"], "Inspection Test Optics")


if __name__ == "__main__":
    unittest.main()

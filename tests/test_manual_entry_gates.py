from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.inspection_tests import TestsSetupDialog, default_test
from puma_ui.modules.lot_plan import LotPlanDialog
from puma_ui.modules.run_control import RunOneWaferDialog
from puma_ui.modules.wafer_post_processing import WaferPostProcessingDialog
from puma_ui.qt_compat import QApplication, QLabel, QMessageBox, QTimer, Qt
from puma_ui.recipe_store import RecipeStore

from manual_ui_helpers import click, close_workspace_page, process_events, visible_button


class ManualEntryGateTests(unittest.TestCase):
    """Operator-level checks for always-open entries with action-time validation."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = RecipeStore(Path(self.temp.name) / "recipes.json", default_recipes=[])
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            self.window = PumaMainWindow()
        self.window.resize(1440, 820)
        self.window.show()
        process_events(30)
        self.window._navigate_to("setup")
        process_events()
        self.recipe = self.store.new_recipe()
        self.recipe.update({"tests": [], "lot_plan": {}, "wafer_map": {}, "alignment": {}})
        self.window._set_current_recipe(self.recipe)
        process_events()

    def tearDown(self):
        self.window.close()
        process_events()
        self.temp.cleanup()

    def _apply(self, **updates):
        self.recipe.update(updates)
        self.window._set_current_recipe(self.recipe)
        process_events()

    def _wafer_ready(self):
        wafer_properties = self.window._current_wafer_properties()
        wafer_properties.update({"type": "Patterned", "orientation": "Down (180 deg.)"})
        self.recipe["wafer_properties"] = wafer_properties
        self.recipe["alignment"] = {"sites_defined": True, "status": "Valid"}
        self.recipe["wafer_map"] = {
            "die_pattern_defined": True,
            "die_corner_adjustment_required": False,
        }
        self.window._set_current_recipe(self.recipe)
        process_events()

    def test_primary_function_entries_are_enabled_for_a_new_recipe(self):
        entries = {
            "Select Inspection": visible_button(self.window, "Select Inspection"),
            "Wafer": self.window.wafer_button,
            "Tests": self.window.tests_button,
            "Lot Plan": self.window.lot_plan_button,
            "Wafer Post Processing": self.window.wafer_post_processing_button,
            "Setup Run": self.window.setup_run_button,
            "Save Inspection": self.window.save_inspection_button,
            "Recipe Generation": visible_button(self.window, "Recipe Generation"),
            "Alarm": self.window.alarm_button,
            "Run One Wafer": self.window.run_wafer_button,
            "Review Wafer": self.window.review_wafer_button,
            "Wafermap Zoom": self.window.wafermap_zoom_button,
            "Rotate Wafer": self.window.rotate_wafer_button,
        }
        self.assertEqual(
            [name for name, button in entries.items() if not button.isEnabled()],
            [],
        )
        self.assertTrue(self.window.design_registration_action.isEnabled())
        self.assertTrue(self.window.dbc_setup_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())
        self.assertFalse(self.window.snapshot_review_action.isEnabled())
        self.assertTrue(self.window.image_display_action.isEnabled())

    def test_tests_entry_stays_open_and_validates_before_navigation(self):
        route = self.window._active_route_key
        self.assertTrue(self.window.tests_button.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            click(self.window.tests_button)
        warning.assert_called_once()
        self.assertEqual(self.window._active_route_key, route)

        self._wafer_ready()
        self.assertTrue(self.window.tests_button.isEnabled())
        click(self.window.tests_button)
        self.assertIsInstance(self.window.workspace_stack.currentWidget(), TestsSetupDialog)
        close_workspace_page(self.window, "End")

        self.recipe["wafer_map"]["die_corner_adjustment_required"] = True
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.tests_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as question:
            click(self.window.tests_button)
        question.assert_called_once()
        self.assertIsInstance(self.window.workspace_stack.currentWidget(), TestsSetupDialog)
        self.assertIn("Adjust Die Corner", self.window._setup_run_blocked_reason())

    def test_loaded_incomplete_recipe_opens_tests_without_redefining_wafer(self):
        loaded = self.store.save_recipe({
            "inspection": "Needs Test Repair",
            "device": "Device-A",
            "step": "Layer-1",
            "status": "Incomplete",
            "state": "Test 1 contains invalid Sample Plan Data.",
            "wafer_properties": {"type": "Patterned", "orientation": "Down (180 deg.)"},
            "alignment": {},
            "wafer_map": {},
            "tests": [default_test(1)],
        })
        selected = type("SelectedRecipe", (), {"selected_recipe": loaded})()
        self.window._apply_selected_inspection(selected)

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            opened = self.window.open_tests_setup()
        warning.assert_not_called()
        self.assertIsInstance(opened, TestsSetupDialog)
        self.assertIsInstance(self.window.workspace_stack.currentWidget(), TestsSetupDialog)
        self.assertTrue(self.window._tests_setup_ready)
        close_workspace_page(self.window, "End")

    def test_loaded_recipe_opens_configuration_and_review_surfaces_with_hardware_gates(self):
        loaded = self.store.save_recipe({
            "inspection": "Loaded Metadata Recipe",
            "device": "Device-A",
            "step": "Metal-1",
            "status": "Valid",
        })
        selected = type("SelectedRecipe", (), {"selected_recipe": loaded})()
        self.window._apply_selected_inspection(selected)

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            lot_plan = self.window.open_lot_plan()
            warning.assert_not_called()
        self.assertIsInstance(lot_plan, LotPlanDialog)
        close_workspace_page(self.window)

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            wpp = self.window.open_wafer_post_processing()
            warning.assert_not_called()
        self.assertIsInstance(wpp, WaferPostProcessingDialog)
        close_workspace_page(self.window)

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            run_setup = self.window.open_run_one_wafer()
            warning.assert_not_called()
        self.assertIsInstance(run_setup, RunOneWaferDialog)
        self.assertTrue(run_setup.isVisible())
        self.assertNotIn("setup_run", self.window.workspace_pages)
        run_setup.reject()

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            alignment = self.window._navigate_to("alignment")
        self.assertFalse(alignment)
        warning.assert_called_once()
        self.assertIn("onto the stage", warning.call_args.args[2])
        self.assertEqual(self.window._active_route_key, "setup")
        self.assertNotIn("alignment", self.window.workspace_pages)

        self.window.wafer_runtime_state["wafer_loaded"] = True
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            alignment = self.window._navigate_to("alignment")
        warning.assert_not_called()
        self.assertIsNotNone(alignment)
        close_workspace_page(self.window, "End")

        dialog_names = (
            ("DesignRegistrationDialog", self.window.open_design_registration),
            ("DBCSetupDialog", self.window.open_dbc_setup),
            ("DBBSetupDialog", self.window.open_dbb_setup),
        )
        for class_name, opener in dialog_names:
            with (
                patch(f"puma_ui.main_window.{class_name}") as dialog_class,
                patch("puma_ui.main_window.QMessageBox.warning") as warning,
            ):
                dialog_class.return_value.exec.return_value = 0
                opener()
                warning.assert_not_called()
                dialog_class.assert_called_once()

        self.window.open_image_display()
        self.assertTrue(self.window.image_display_window.isVisible())
        self.window.image_display_window.close()

        with patch("puma_ui.main_window.ReviewWorkspace") as workspace:
            workspace.return_value.exec.return_value = 0
            self.window.open_review_results()
            workspace.assert_called_once()
            self.assertIsNone(workspace.call_args.args[0])
        self.assertEqual(
            len([item for item in self.store.list_results() if item.get("is_demo")]),
            2,
        )

    def test_completed_wafer_setup_is_rechecked_when_tests_is_opened(self):
        self.window._tests_setup_ready = False
        self.window.current_recipe["alignment"] = {
            "sites_defined": True,
            "status": "Valid",
        }
        self.window.current_recipe["wafer_map"] = {
            "die_pattern_defined": True,
            "die_corner_adjustment_required": False,
        }

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            opened = self.window.open_tests_setup()
        warning.assert_not_called()
        self.assertIsInstance(opened, TestsSetupDialog)
        self.assertTrue(self.window._tests_setup_ready)
        close_workspace_page(self.window, "End")

    def test_completed_setup_allows_offline_tests_but_care_areas_need_a_wafer(self):
        self._wafer_ready()
        self.recipe["tests"] = [default_test(1)]
        self.window._set_current_recipe(self.recipe)
        self.assertFalse(self.window.wafer_runtime_state["wafer_loaded"])
        self.assertFalse(self.window.wafer_runtime_state["wafer_aligned"])
        self.assertTrue(self.window._test_development_wafer_ready())

        opened = self.window.open_tests_setup()
        self.assertIsInstance(opened, TestsSetupDialog)
        self.assertTrue(opened.wafer_loaded)
        self.assertTrue(opened.wafer_aligned)
        self.assertTrue(opened.wafer_geometry_defined)
        button = opened.module_buttons["Care Areas"]
        self.assertFalse(button.isEnabled())
        self.window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=False)
        self.window._refresh_wafer_status()
        self.assertFalse(button.isEnabled())
        self.window.wafer_runtime_state.update(wafer_aligned=True)
        self.window._refresh_wafer_status()
        self.assertTrue(button.isEnabled())
        opened._care_areas()
        self.assertIsNotNone(opened.care_area_page)
        self.assertIs(opened.pages.currentWidget(), opened.care_area_page)
        opened.care_area_page.reject()
        self.window.wafer_runtime_state.update(wafer_loaded=False, wafer_aligned=False)
        self.window._refresh_wafer_status()
        self.assertFalse(button.isEnabled())
        close_workspace_page(self.window, "End")

    def test_care_area_shortcuts_require_die_values(self):
        self._wafer_ready()
        self.window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=True)
        self.window.current_recipe["wafer_map"] = {}
        self.window._refresh_care_area_action()
        self.assertFalse(self.window.edit_care_areas_action.isEnabled())
        self.assertFalse(self.window.open_tests_setup(initial_module="care_areas"))
        with patch.object(self.window, "open_tests_setup") as open_tests:
            self.window.overview_action_labels["Care Areas"].activate()
            open_tests.assert_not_called()
        self.assertIn("Die Values", self.window.statusBar().currentMessage())
        self.window.current_recipe["wafer_map"] = {"die_pattern_defined": True}
        self.window._refresh_care_area_action()
        self.assertTrue(self.window.edit_care_areas_action.isEnabled())

    def test_loaded_recipe_unlocks_development_after_load_and_alignment(self):
        loaded = self.store.save_recipe({
            "inspection": "Ready Library Recipe",
            "device": "Device-A",
            "step": "Metal-1",
            "status": "Valid",
        })
        selected = type("SelectedRecipe", (), {"selected_recipe": loaded})()
        self.window._apply_selected_inspection(selected)
        self.assertFalse(self.window._test_development_wafer_ready())

        self.window.wafer_runtime_state.update({
            "wafer_loaded": True,
            "wafer_aligned": True,
        })
        self.assertTrue(self.window._test_development_wafer_ready())
        opened = self.window.open_tests_setup()
        self.assertIsInstance(opened, TestsSetupDialog)
        self.assertTrue(opened.wafer_loaded)
        self.assertTrue(opened.wafer_aligned)
        opened._care_areas()
        self.assertIsNotNone(opened.care_area_page)
        self.assertIs(opened.pages.currentWidget(), opened.care_area_page)
        opened.care_area_page.reject()
        close_workspace_page(self.window, "End")

    def test_loaded_wafer_can_open_alignment_before_it_is_aligned(self):
        label = self.window.overview_action_labels["Alignment"]
        self.window.wafer_runtime_state.update({"wafer_loaded": False, "wafer_aligned": False})
        label.activate()
        self.assertIn("Load a wafer", self.window.statusBar().currentMessage())

        self.window.wafer_runtime_state.update({"wafer_loaded": True, "wafer_aligned": False})
        label.activate()
        page = self.window.workspace_pages.get("alignment")
        self.assertIsNotNone(page)
        self.assertFalse(self.window.wafer_runtime_state.get("wafer_aligned"))
        self.assertEqual(page.workspace_splitter.count(), 2)
        self.assertTrue(page.auto_site_button.isVisible())
        self.assertTrue(page.die_corner_page.embedded)
        close_workspace_page(self.window, "Cancel")

        self.window.current_recipe.setdefault("wafer_properties", {})["type"] = "Blank"
        with patch("puma_ui.main_window.QMessageBox.information") as information:
            self.assertFalse(self.window.open_alignment_menu())
        information.assert_called_once()
        self.assertIn("Inspection Setup", information.call_args.args[2])

    def test_open_tests_page_refreshes_completed_live_map_and_alignment(self):
        loaded = self.store.save_recipe({
            "inspection": "Live Setup State",
            "device": "Device-A",
            "step": "Metal-2",
            "status": "Valid",
            "wafer_properties": {"type": "Patterned", "orientation": "Down (180 deg.)"},
            "alignment": {},
            "wafer_map": {},
            "tests": [default_test(1)],
        })
        selected = type("SelectedRecipe", (), {"selected_recipe": loaded})()
        self.window._apply_selected_inspection(selected)
        self.window.current_recipe["alignment"] = {}
        self.window.current_recipe["wafer_map"] = {}
        self.window.wafer_runtime_state.update({"wafer_loaded": True, "wafer_aligned": False})

        tests_page = self.window.open_tests_setup()
        self.assertFalse(tests_page.wafer_aligned)
        self.assertFalse(tests_page.wafer_geometry_defined)

        map_page = self.window.open_wafer_map()
        map_page.die_pattern_defined = True
        map_page.die_pitch_width = 5200.0
        map_page.die_pitch_height = 16400.0
        map_page.die_count = 640
        map_page.changed = True

        alignment_page = self.window.open_alignment_menu()
        alignment_page.alignment_result = {
            "sites_defined": True,
            "aligned": True,
            "mode": "DF",
            "method": "Interactive",
            "status": "Valid",
        }
        alignment_page._refresh_action_states()

        tests_page._care_areas()
        self.assertIsNotNone(tests_page.care_area_page)
        self.assertIs(tests_page.pages.currentWidget(), tests_page.care_area_page)
        tests_page.care_area_page.reject()
        self.assertTrue(tests_page.wafer_loaded)
        self.assertTrue(tests_page.wafer_aligned)
        self.assertTrue(tests_page.wafer_geometry_defined)
        self.assertEqual(tests_page.die_size_um, [5200.0, 16400.0])

    def test_lot_plan_entry_stays_open_and_validates_before_navigation(self):
        self.assertTrue(self.window.lot_plan_button.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            click(self.window.lot_plan_button)
        warning.assert_called_once()
        self.assertNotIn("lot_plan", self.window.workspace_pages)

        self.recipe["tests"] = [default_test(1)]
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.lot_plan_button.isEnabled())
        click(self.window.lot_plan_button)
        self.assertIsInstance(self.window.workspace_stack.currentWidget(), LotPlanDialog)
        close_workspace_page(self.window)

        self.recipe["tests"][0]["mode"] = "No Test"
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.lot_plan_button.isEnabled())

    def test_wpp_entry_stays_open_and_validates_before_navigation(self):
        self.assertTrue(self.window.wafer_post_processing_button.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            click(self.window.wafer_post_processing_button)
        warning.assert_called_once()
        self.assertNotIn("wafer_post_processing", self.window.workspace_pages)

        self.recipe["tests"] = [default_test(1)]
        self.recipe["lot_plan"] = {"assignments": {"1": ["Test 1"]}}
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.wafer_post_processing_button.isEnabled())
        click(self.window.wafer_post_processing_button)
        self.assertIsInstance(
            self.window.workspace_stack.currentWidget(),
            WaferPostProcessingDialog,
        )
        close_workspace_page(self.window)

        self.recipe["lot_plan"] = {"assignments": {}}
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.wafer_post_processing_button.isEnabled())

    def test_setup_run_entry_stays_open_and_validates_before_navigation(self):
        self.assertTrue(self.window.setup_run_button.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            click(self.window.setup_run_button)
        warning.assert_called_once()
        self.assertNotIn("setup_run", self.window.workspace_pages)

        self._wafer_ready()
        test = default_test(1)
        test["status"] = "Valid"
        self.recipe["tests"] = [test]
        self.recipe["test_setup_valid"] = True
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.setup_run_button.isEnabled())
        self.assertTrue(self.window.run_wafer_button.isEnabled())
        click(self.window.setup_run_button)
        process_events()
        panel = self.window.setup_run_menu_panel
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.isWindow())
        self.assertIn("setup_run", self.window.workspace_pages)
        self.assertIs(self.window.workspace_stack.currentWidget(), self.window.workspace_pages["setup_run"])
        nav_right = self.window.left_navigation.mapTo(self.window, self.window.left_navigation.rect().topRight())
        panel_left = panel.mapTo(self.window, panel.rect().topLeft())
        self.assertGreaterEqual(panel_left.x(), nav_right.x() - 2)

        def column_top(widget):
            return widget.mapTo(panel, widget.rect().topLeft()).y()

        self.assertLess(column_top(self.window.setup_run_run_button), column_top(self.window.setup_run_log_button))
        self.assertLess(column_top(self.window.setup_run_log_button), column_top(self.window.setup_run_snapshot_button))
        self.assertEqual(panel.width(), self.window.left_navigation.width())
        self.assertEqual(self.window.setup_run_run_button.height(), self.window.setup_run_button.height())
        self.assertEqual(self.window.setup_run_log_button.height(), self.window.setup_run_button.height())
        self.assertEqual(self.window.setup_run_snapshot_button.height(), self.window.setup_run_button.height())
        self.assertTrue(self.window.setup_run_canvas.isVisible())
        self.recipe["tests"][0]["sample_plan"] = {
            "overrides": {"1,0": "Do Not Inspect"},
            "grid_pitch": 3,
        }
        self.recipe["tests"].append(default_test(2))
        self.recipe["tests"][1]["sample_plan"] = {"overrides": {"0,1": "Do Not Report"}}
        self.window._set_current_recipe(self.recipe)
        self.window._refresh_setup_run_page()
        self.assertEqual(
            self.window.setup_run_canvas.sample_plan.get("overrides"),
            {"1,0": "Do Not Inspect"},
        )
        self.assertEqual(self.window.setup_run_canvas.sample_plan.get("grid_pitch"), 3)
        for row in range(self.window.setup_run_info.defect_table.rowCount()):
            self.assertEqual(self.window.setup_run_info.defect_table.item(row, 1).text(), "0")
        wafer_values = [
            self.window.setup_run_info.wafer_table.item(row, 1).text()
            for row in range(self.window.setup_run_info.wafer_table.rowCount())
        ]
        self.assertEqual(wafer_values, ["0", "0", "0", "1"])
        for table in (
            self.window.setup_run_info.defect_table,
            self.window.setup_run_info.wafer_table,
        ):
            self.assertEqual(table.verticalScrollBar().maximum(), 0)
            self.assertEqual(table.horizontalScrollBar().maximum(), 0)
            last = table.visualRect(table.model().index(table.rowCount() - 1, 0))
            self.assertGreaterEqual(last.top(), 0)
            self.assertLessEqual(last.bottom(), table.viewport().height())
        self.assertTrue(self.window.setup_run_info.isVisible())
        self.assertGreater(self.window.setup_run_info.mapTo(self.window, self.window.setup_run_info.rect().topLeft()).x(), panel_left.x())
        self.assertTrue(self.window.setup_run_status_window.isVisible())
        self.assertEqual(self.window.setup_run_status_window.windowTitle(), "Run Status")
        self.assertFalse(self.window.lot_summary_action.isChecked())
        self.assertFalse(self.window.setup_run_lot_summary.isVisible())
        self.assertEqual(self.window.setup_run_lot_summary.windowTitle(), "Lot Summary")
        self.assertEqual(self.window.setup_run_lot_summary.tally_value.text(), "Pass/Fail/Left:  0 / 0 / 1")
        click(self.window.setup_run_run_button)
        dialog = self.window.run_one_wafer_dialog
        self.assertIsInstance(dialog, RunOneWaferDialog)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.windowTitle(), "Run One Wafer Lot Plan")
        dialog.reject()

        self.assertTrue(self.window.lot_summary_action.isCheckable())
        self.window.lot_summary_action.setChecked(False)
        process_events()
        self.assertFalse(self.window.setup_run_lot_summary.isVisible())
        self.window.lot_summary_action.setChecked(True)
        process_events()
        self.assertTrue(self.window.setup_run_lot_summary.isVisible())
        job = {
            "setup": {"lot_id": "123", "selected_tests": ["Test 1"]},
            "cassette_slots": [18],
            "inspection": "PUMA_9980_VALIDATION",
            "device": "PUMA-DEMO-300",
            "step": "METAL-1",
        }
        self.window._present_queue_lot_summary(job, self.recipe, [{
            "status": "Complete",
            "defect_count": 12,
            "slot": 18,
            "wafer_id": "W18",
            "lot_id": "123",
        }])
        process_events()
        self.assertIs(self.window.queue_lot_summary, self.window.setup_run_lot_summary)
        self.assertTrue(self.window.lot_summary_action.isChecked())
        self.assertTrue(self.window.setup_run_lot_summary.isVisible())
        self.assertEqual(self.window.setup_run_lot_summary.tally_value.text(), "Pass/Fail/Left:  1 / 0 / 0")
        self.window.lot_summary_action.setChecked(False)
        process_events()
        self.assertFalse(self.window.setup_run_lot_summary.isVisible())
        defects = [
            self.window.setup_run_info.defect_table.item(row, 1).text()
            for row in range(4)
        ]
        wafers = [
            self.window.setup_run_info.wafer_table.item(row, 1).text()
            for row in range(4)
        ]
        self.assertEqual(defects, ["12", "12", "0", "12"])
        self.assertEqual(wafers, ["1", "0", "1", "1"])
        self.window.setup_run_status_window.close()
        process_events()
        self.assertFalse(self.window.setup_run_status_window.isVisible())

        self.recipe["test_setup_valid"] = False
        self.recipe["status"] = "Incomplete"
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.setup_run_button.isEnabled())
        self.assertTrue(self.window.run_wafer_button.isEnabled())

    def test_single_wafer_run_stays_on_setup_run_and_job_run_uses_the_run_page(self):
        class Active:
            finished = False
            paused = False
            progress_value = 40
            current_repeat = 1
            recipe = {"tests": []}
            setup = {"slot": 4, "wafer_id": "@04", "lot_id": "LOT"}
            defects = None

            def _inspection_test_names(self):
                return ["Test 1"]

        active = Active()
        self.window._scan_defect_key = (id(active), 1, "LOT", "@04")
        self.window._scan_defect_points = [(0.0, 0.8)]
        self.window.active_run_dialog = active
        self.window._run_surface = None
        self.window._ensure_setup_run_page()
        self.window._refresh_setup_run_page()
        self.assertGreater(self.window.setup_run_canvas._scan_swath, 0)
        self.assertEqual(self.window.setup_run_info.wafer_value.text(), "@04")

        self.window.show_run_command_column()
        process_events()
        run_page = self.window.workspace_pages["run_commands"]
        self.assertIs(self.window.workspace_stack.currentWidget(), run_page)
        self.window._run_surface = "run_commands"
        self.window._refresh_setup_run_page()
        self.assertGreater(run_page.canvas._scan_swath, 0)
        self.assertEqual(run_page.info_panel.slot_value.text(), "4")
        self.assertEqual(run_page.info_panel.wafer_value.text(), "@04")
        self.assertEqual(self.window.setup_run_canvas._scan_swath, 0)

        class Finished:
            finished = True

        self.window.active_run_dialog = None
        self.window._operate_run_status(Finished())
        self.assertIs(self.window.workspace_stack.currentWidget(), run_page)
        self.window._run_surface = None
        self.window._operate_run_status(Finished())
        self.assertIs(
            self.window.workspace_stack.currentWidget(),
            self.window.workspace_pages["setup_run"],
        )

    def test_simulated_run_keeps_the_main_window_responsive(self):
        self.window._ensure_setup_run_page()

        class Status:
            finished = False
            paused = False
            progress_value = 24
            current_repeat = 1
            recipe = {"tests": []}
            setup = {"wafer_id": "@01", "lot_id": "L", "slot": 1}
            defects = None

            def _inspection_test_names(self):
                return ["Test 1"]

        status = Status()
        self.window.active_run_dialog = status
        self.window._scan_defect_key = (id(status), 1, "L", "@01")
        self.window._scan_defect_points = [(0.0, 0.4)]
        seen = []

        def probe():
            seen.append(self.window.setup_run_status_window.windowModality())
            status.finished = True

        QTimer.singleShot(40, probe)
        self.window._operate_run_status(status)
        self.assertEqual(seen, [Qt.NonModal])
        self.assertFalse(self.window.setup_run_status_window.isVisible())
        self.window.active_run_dialog = None

    def test_design_and_dbb_entries_stay_open_with_action_validation(self):
        self.assertTrue(self.window.design_registration_action.isEnabled())
        self.assertTrue(self.window.dbc_setup_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())
        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            self.window.design_registration_action.trigger()
            self.window.dbc_setup_action.trigger()
            self.window.dbb_setup_action.trigger()
        self.assertEqual(warning.call_count, 3)

        self._wafer_ready()
        self.recipe["wafer_map"]["reticle_qualification"] = True
        self.recipe["pixel_perfect_enabled"] = True
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.design_registration_action.isEnabled())
        self.assertTrue(self.window.dbc_setup_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())

        self.recipe["dbb"] = {"registered": True}
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.dbc_setup_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())

        self.recipe["alignment"] = {"sites_defined": False}
        self.recipe["dbb"] = {"registered": False}
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.design_registration_action.isEnabled())
        self.assertTrue(self.window.dbc_setup_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())

    def test_all_unlock_conditions_can_coexist_without_mutual_exclusion(self):
        self._wafer_ready()
        test = default_test(1)
        test["status"] = "Valid"
        self.recipe.update(
            {
                "status": "Incomplete",
                "tests": [test],
                "test_setup_valid": True,
                "lot_plan": {"assignments": {"1": ["Test 1"]}},
                "pixel_perfect_enabled": True,
                "dbb": {"registered": True},
            }
        )
        self.recipe["wafer_map"]["reticle_qualification"] = True
        self.window._set_current_recipe(self.recipe)

        jointly_available = {
            "Tests": self.window.tests_button.isEnabled(),
            "Lot Plan": self.window.lot_plan_button.isEnabled(),
            "Wafer Post Processing": self.window.wafer_post_processing_button.isEnabled(),
            "Setup Run": self.window.setup_run_button.isEnabled(),
            "Run One Wafer": self.window.run_wafer_button.isEnabled(),
            "Design Registration": self.window.design_registration_action.isEnabled(),
            "DBC Setup": self.window.dbc_setup_action.isEnabled(),
            "DBB Setup": self.window.dbb_setup_action.isEnabled(),
        }
        self.assertEqual(
            [name for name, enabled in jointly_available.items() if not enabled],
            [],
        )

        # Removing a prerequisite leaves every entry available and moves validation
        # to the attempted action.
        self.recipe["lot_plan"] = {"assignments": {}}
        self.window._set_current_recipe(self.recipe)
        self.assertTrue(self.window.wafer_post_processing_button.isEnabled())
        self.assertTrue(self.window.tests_button.isEnabled())
        self.assertTrue(self.window.lot_plan_button.isEnabled())
        self.assertTrue(self.window.setup_run_button.isEnabled())
        self.assertTrue(self.window.design_registration_action.isEnabled())
        self.assertTrue(self.window.dbb_setup_action.isEnabled())

    def test_care_areas_embedded_macroview_controls_and_navigation(self):
        from manual_ui_helpers import QTest

        self._wafer_ready()
        self._apply(tests=[default_test(1)])
        self.window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=True)
        page = self.window.open_tests_setup()
        page.module_buttons["Care Areas"].click()
        process_events()
        editor = page.care_area_page
        self.assertIs(page.pages.currentWidget(), editor)
        self.assertFalse(editor.isWindow())
        self.assertFalse(editor.view_menu_bar.isVisible())
        toggle = self.window.toggle_wafermap_image_action
        button = self.window.wafermap_image_button
        self.assertFalse(toggle.isEnabled())
        self.assertFalse(button.isEnabled())
        self.assertFalse(editor.macro_view_button.isEnabled())
        self.window.acquire_wafermap_image_action.trigger()
        canvas = editor.canvas
        self.assertTrue(canvas.macro_image_visible)
        self.assertTrue(button.isChecked())
        self.assertTrue(toggle.isEnabled())
        toggle.trigger()
        self.assertFalse(canvas.macro_image_visible)
        self.assertFalse(button.isChecked())
        # Table 4-5 applies to the plain Die View as well as the MacroView image.
        plain_target = canvas.rect().center()
        plain_target.setX(canvas.width() // 3)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, plain_target)
        self.assertEqual(canvas.stage_position, canvas._from_view(plain_target.x(), plain_target.y()))
        self.assertFalse(canvas.macro_image_visible)
        button.click()
        self.assertTrue(canvas.macro_image_visible)
        self.assertTrue(toggle.isChecked())
        editor.set_zoom_percent(300)
        canvas.vertical_scroll.setValue(canvas.vertical_scroll.maximum() // 4)
        target = canvas.rect().center()
        expected = canvas._from_view(target.x(), target.y())
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, target)
        self.assertEqual(canvas.stage_position, expected)
        self.assertLess(expected[1], 0.4)
        self.window.reset_wafermap_zoom()
        self.assertEqual(canvas.view_center, (0.5, 0.5))
        editor.macro_view_button.click()
        self.assertFalse(toggle.isChecked())
        from puma_ui.modules.inspection_tests.care_areas import CareAreaOptionsDialog

        def change_die(options):
            options.die_x.setValue(2)
            return CareAreaOptionsDialog.Accepted

        with patch.object(CareAreaOptionsDialog, "exec", change_die):
            editor._more()
        self.assertFalse(toggle.isEnabled())
        self.assertTrue(canvas.macro_image.isNull())
        self.window.acquire_wafermap_image_action.trigger()
        self.assertTrue(canvas.macro_image_visible)
        self.window.wafer_runtime_state.update(wafer_loaded=False, wafer_aligned=False)
        self.window._refresh_wafer_status()
        self.assertFalse(self.window.acquire_wafermap_image_action.isEnabled())
        self.assertFalse(toggle.isEnabled())
        self.assertFalse(editor.panes.isEnabled())
        self.assertFalse(editor.finish_button.isEnabled())
        editor.cancel_button.click()
        self.assertIsNone(page.care_area_page)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        self.assertFalse(toggle.isEnabled())
        self.assertFalse(button.isEnabled())

    def test_wafermap_image_requires_acquisition_even_with_die_values(self):
        self.assertFalse(self.window.wafermap_image_button.isEnabled())
        self.assertFalse(self.window.wafermap_image_visible)
        self.assertFalse(self.window.wafermap_image_button.isChecked())

        self.recipe["wafer_map"] = {"die_pattern_defined": True}
        self.window._set_current_recipe(self.recipe)
        self.assertFalse(self.window.wafermap_image_button.isEnabled())
        self.window.acquire_wafermap_image_action.trigger()
        self.assertTrue(self.window.wafermap_image_button.isEnabled())
        self.assertTrue(self.window.wafermap_image_visible)
        click(self.window.wafermap_image_button)
        self.assertFalse(self.window.wafermap_image_visible)

        self.recipe["wafer_map"] = {"die_pattern_defined": False, "die_pitch_width": 3456}
        self.window._set_current_recipe(self.recipe)
        self.assertFalse(self.window.wafermap_image_button.isEnabled())
        self.assertFalse(self.window.wafermap_image_button.isChecked())


if __name__ == "__main__":
    unittest.main()

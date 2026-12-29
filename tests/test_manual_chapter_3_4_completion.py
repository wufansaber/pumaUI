from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from puma_ui.modules import stage_link
from puma_ui.modules.die_grid import InspectionGrid
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreaImportDialog,
    CareAreasDialog,
    CopyFillDialog,
    PageBreakSortingDialog,
    ThresholdDialog,
    combine_page_break_groups,
)
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test, validate_test
from puma_ui.modules.inspection_tests.copy_fill import automatic_fill, repeat_block
from puma_ui.modules.inspection_tests.measuring_tape import TapeReading
from puma_ui.modules.inspection_tests.segmentation import SegmentationImageGrabDialog
from puma_ui.modules.inspection_tests.sensitivity import SensitivityDialog
from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.recipe_lifecycle import InsertComponentDialog, OverwriteConfirmationDialog, SaveInspectionDialog
from puma_ui.modules.run_control.models import (
    apply_sample_plans, apply_sensitivity_settings, lot_result_name_limit, minimum_fill_gap_um,
)
from puma_ui.modules.select_inspection.dialog import DeleteRecipeConfirmationDialog
from puma_ui.qt_compat import QApplication, QComboBox, QDialog, QLabel, QMenu, QMessageBox, Qt, QTimer
from puma_ui.recipe_store import RecipeStore

from manual_ui_helpers import QTest, click, process_events, select_combo, visible_button, wait_for_image_grab


class ManualChapterThreeFourCompletionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = RecipeStore(Path(self.temp.name) / "recipes.json", default_recipes=[])
        self.recipe_a = self.store.save_recipe({
            "inspection": "Recipe-A", "device": "Device-A", "step": "Layer-1",
            "status": "Valid", "approval": "Production", "recipe_type": "Normal",
        })
        self.recipe_b = self.store.save_recipe({
            "inspection": "Recipe-B", "device": "Device-A", "step": "Layer-2",
            "status": "Incomplete", "approval": "Engineering", "recipe_type": "FEM",
        })

    def tearDown(self):
        for widget in list(QApplication.topLevelWidgets()):
            widget.close()
        process_events()
        self.temp.cleanup()

    def show_dialog(self, dialog):
        dialog.show()
        process_events(20)
        self.assertTrue(dialog.isVisible())
        return dialog

    def test_3_10_save_browser_selects_device_step_and_recipe(self):
        dialog = self.show_dialog(SaveInspectionDialog(self.recipe_a, recipe_store=self.store))
        self.assertEqual(dialog.device_list.count(), 1)
        self.assertEqual(dialog.step_list.count(), 2)
        layer_two = dialog.step_list.findItems("Layer-2", Qt.MatchExactly)[0]
        dialog.step_list.setCurrentItem(layer_two)
        process_events()
        self.assertEqual(dialog.step_edit.text(), "Layer-2")
        self.assertEqual(dialog.recipe_table.rowCount(), 1)
        dialog.recipe_table.selectRow(0)
        process_events()
        self.assertEqual(dialog.name_edit.text(), "Recipe-B")
        self.assertIn("incomplete", dialog.state_label.text().lower())
        self.assertTrue(dialog.more_button.isEnabled())
        self.assertFalse(hasattr(dialog, "wafer_panel"))
        click(visible_button(dialog, "Cancel"))
        self.assertEqual(dialog.result(), QDialog.Rejected)

    def test_save_browser_draft_refresh_cancel_and_context_menu(self):
        draft = self.store.new_recipe()
        draft.update(device="Device-A", step="Layer-1", inspection="Draft")
        folder = self.store.recipes_root / "Device-A" / "Layer-1"
        untouched = folder / "Recipe-A" / "History.old"
        untouched.write_text("keep existing history", encoding="utf-8")
        dialog = self.show_dialog(SaveInspectionDialog(draft, recipe_store=self.store))
        self.assertEqual(dialog._current_recipe()["inspection"], "Draft")
        self.assertFalse(dialog.delete_button.isEnabled())
        menus = []

        class MenuProbe(QMenu):
            def exec(self, position):
                menus.append([item.text().split("\t")[0] for item in self.actions() if not item.isSeparator()])

        with patch("puma_ui.modules.select_inspection.dialog.QMenu", MenuProbe):
            dialog._show_recipe_operations_menu(dialog.table.visualItemRect(dialog.table.currentItem()).center())
            dialog._select_recipe(self.recipe_a)
            dialog._show_recipe_operations_menu(dialog.table.visualItemRect(dialog.table.currentItem()).center())
        self.assertEqual(menus[0], ["Save Recipe", "Open in Explorer", "Refresh", "Delete"])
        self.assertEqual(menus[1], menus[0][1:])
        self.assertEqual(dialog.state_edit.text(), "Recipe is Valid")
        self.assertFalse(dialog.more_button.isEnabled())
        self.store.save_recipe(dict(draft, inspection="Added", status="Nonoptimal",
                                    state="Review light levels", state_details=["Recheck sample rate"]))
        dialog.name_edit.setText("New name")
        dialog._refresh_recipes()
        self.assertEqual(dialog.name_edit.text(), "New name")
        self.assertEqual(dialog.table.rowCount(), 3)
        dialog._select_recipe(dict(draft, inspection="Added"))
        dialog.more_button.click()
        self.assertIn("Recheck sample rate", dialog.status_detail.toPlainText())
        dialog.reject()
        self.assertFalse((folder / "Draft").exists())
        self.assertEqual(untouched.read_text(encoding="utf-8"), "keep existing history")

    def test_save_browser_type_new_folders_history_and_overwrite(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        window._set_current_recipe(dict(self.recipe_a, dirty=True))
        original_count = len(self.store.list_recipes())

        def save_to_new_step(dialog):
            dialog.name_edit.setText("Recipe-C")
            dialog.device_edit.setText("Device-C")
            dialog.step_edit.setText("Layer-3")
            dialog.filter_combo.setCurrentText("PWQ")
            self.assertEqual(dialog.table.rowCount(), 0)
            self.assertEqual(dialog.type_combo.currentText(), "PWQ")
            dialog.engineering_radio.click()
            dialog.comments_edit.setPlainText("Changed focus for lot 12")
            dialog._accept()
            return dialog.result()

        with patch.object(SaveInspectionDialog, "exec", save_to_new_step):
            self.assertTrue(window.save_inspection())
        saved = window.current_recipe
        self.assertNotEqual(self.recipe_a["id"], saved["id"])
        self.assertEqual(self.store.get_recipe(self.recipe_a["id"]), self.recipe_a)
        self.assertEqual(saved["recipe_type"], "PWQ")
        self.assertEqual(saved["approval"], "Engineering")
        folder = self.store.recipes_root / "Device-C" / "Layer-3" / "Recipe-C"
        self.assertIn("Changed focus for lot 12", (folder / "History.Log").read_text(encoding="utf-8"))
        before = (folder / "recipe.json").read_bytes()

        def overwrite(dialog):
            dialog.comments_edit.setPlainText("Approved for production")
            dialog.production_radio.click()
            dialog._accept()
            return dialog.result()

        with patch.object(SaveInspectionDialog, "exec", overwrite):
            with patch.object(OverwriteConfirmationDialog, "exec", return_value=QDialog.Rejected):
                self.assertFalse(window.save_inspection())
            self.assertEqual((folder / "recipe.json").read_bytes(), before)
            with patch.object(OverwriteConfirmationDialog, "exec", return_value=QDialog.Accepted):
                self.assertTrue(window.save_inspection())
        reloaded = RecipeStore(self.store.path)
        self.assertEqual(len(reloaded.list_recipes()), original_count + 1)
        self.assertEqual(reloaded.get_recipe(saved["id"])["approval"], "Production")
        self.assertEqual(reloaded.history("Recipe-C")[-1]["detail"], "Approved for production")
        sibling = dict(saved, device="Other device", comments="Do not merge")
        sibling.pop("id")
        sibling = reloaded.save_recipe(sibling)
        self.assertNotIn("Changed focus", (Path(sibling["path"]) / "History.Log").read_text(encoding="utf-8"))
        self.assertNotIn("Do not merge", [entry["detail"] for entry in reloaded.recipe_history(saved)])

    def test_save_browser_config_xml_and_delete_confirmation(self):
        config = self.store.path.with_name("config.xml")
        for enabled, recipe_limit, lot_limit in ((1, 32, 16), (0, 80, 64)):
            config.write_text(f"<ENABLE_EXTENDED_NAMES>{enabled}</ENABLE_EXTENDED_NAMES>", encoding="utf-8")
            dialog = SaveInspectionDialog(self.recipe_b, recipe_store=self.store)
            self.assertEqual(dialog.recipe_name_limit, recipe_limit)
            self.assertEqual(lot_result_name_limit(config_path=config), lot_limit)
            for invalid in ("_default", "X" * (recipe_limit + 1), "../unsafe"):
                dialog.name_edit.setText(invalid)
                with patch.object(QMessageBox, "warning") as warning:
                    dialog._accept()
                warning.assert_called_once()
                self.assertIsNone(dialog.recipe_values)
            dialog.name_edit.setText("X" * recipe_limit)
            dialog._accept()
            self.assertEqual(dialog.result(), QDialog.Accepted)
        dialog = SaveInspectionDialog(self.recipe_a, recipe_store=self.store)
        with patch.object(DeleteRecipeConfirmationDialog, "exec", return_value=QDialog.Rejected):
            dialog._delete_current_recipe()
        self.assertTrue(self.store.get_recipe(self.recipe_a["id"]))
        with patch.object(DeleteRecipeConfirmationDialog, "exec", return_value=QDialog.Accepted):
            dialog._delete_current_recipe()
        dialog._refresh_recipes()
        self.assertIsNone(self.store.get_recipe(self.recipe_a["id"]))
        self.assertTrue(self.store.get_recipe(self.recipe_b["id"]))
        self.assertNotIn(self.recipe_a["id"], [item["id"] for item in dialog.recipes])

    def test_save_default_requires_new_name_and_keeps_original(self):
        default = self.store.save_recipe({
            "inspection": "_Default", "device": "_180", "step": "Deep", "recent": True,
        })
        original = Path(default["path"]) / "recipe.json"
        before = original.read_bytes()
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        window._set_current_recipe(dict(default, dirty=True))

        def save_as(dialog):
            self.show_dialog(dialog)
            self.assertEqual(dialog.name_edit.text(), "")
            self.assertIsNone(dialog._current_recipe())
            self.assertFalse(dialog.delete_button.isEnabled())
            self.assertEqual(dialog._current_device(), "_180")
            self.assertEqual(dialog._current_step(), "Deep")
            self.assertEqual(dialog.table.rowCount(), 0)
            dialog._find_text_changed("_Default")
            self.assertEqual(dialog.visible_recipes, [])
            dialog._hide_search_panel()
            dialog.name_edit.setText("_Default")
            with patch.object(QMessageBox, "warning") as warning:
                dialog._accept()
            warning.assert_called_once()
            self.assertIsNone(dialog.recipe_values)
            dialog.name_edit.setText("NewRecipe")
            QTest.keyClick(dialog.name_edit, Qt.Key_Return)
            return dialog.result()

        with patch.object(SaveInspectionDialog, "exec", save_as), patch.object(
            OverwriteConfirmationDialog, "exec"
        ) as confirm:
            self.assertTrue(window.save_inspection())
        confirm.assert_not_called()
        self.assertEqual(original.read_bytes(), before)
        saved = window.current_recipe
        self.assertNotEqual(saved["id"], default["id"])
        self.assertEqual(saved["inspection"], "NewRecipe")
        self.assertEqual((saved["device"], saved["step"]), ("_180", "Deep"))
        self.assertTrue((Path(saved["path"]) / "recipe.json").is_file())

    def test_save_typed_destination_and_enter_on_reselected_row(self):
        dialog = self.show_dialog(SaveInspectionDialog(self.recipe_a, recipe_store=self.store))
        dialog.name_edit.setText("Other")
        table = dialog.recipe_table
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         table.visualItemRect(table.currentItem()).center())
        self.assertEqual(dialog.name_edit.text(), "Recipe-A")
        QTest.keyClick(table, Qt.Key_Return)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.recipe_values["inspection"], "Recipe-A")

        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        window._set_current_recipe(self.recipe_b)
        original = self.store.get_recipe(self.recipe_a["id"])

        def enter_existing(dialog):
            self.show_dialog(dialog)
            dialog.step_edit.setText("Layer-1")
            dialog.name_edit.setText("Recipe-A")
            QTest.keyClick(dialog.name_edit, Qt.Key_Enter)
            self.assertEqual(dialog.result(), QDialog.Accepted)
            return dialog.result()

        def decline(prompt):
            self.show_dialog(prompt)
            self.assertTrue(any(label.text() == "Device-A / Layer-1 / Recipe-A"
                                for label in prompt.findChildren(QLabel)))
            click(visible_button(prompt, "Cancel"))
            self.assertFalse(prompt.isVisible())
            return prompt.result()

        with patch.object(SaveInspectionDialog, "exec", enter_existing), patch.object(
            OverwriteConfirmationDialog, "exec", decline
        ):
            self.assertFalse(window.save_inspection())
        self.assertEqual(self.store.get_recipe(original["id"]), original)
        self.assertEqual(window.current_recipe["id"], self.recipe_b["id"])

    def test_save_copy_suggestion_fits_name_limit(self):
        self.store.update_preferences({"config_xml": {"ENABLE_EXTENDED_NAMES": "1"}})
        recipe = dict(self.recipe_a, inspection="X" * 32)
        dialog = SaveInspectionDialog(recipe, save_copy=True, recipe_store=self.store)
        self.assertEqual(dialog.name_edit.text(), "X" * 27 + "_Copy")
        self.assertEqual(dialog.source_recipe["inspection"], recipe["inspection"])

    def test_4_3_parameter_sections_expand_and_test_info_is_computed(self):
        test = default_test(1)
        test["mode"] = "Random"
        test["care_areas"]["groups"] = [{
            "name": "CA 1", "kind": "CA", "enabled": True,
            "areas": [[0.1, 0.1, 0.2, 0.3]],
        }]
        test["sample_plan"]["selected_count"] = 12
        dialog = self.show_dialog(TestsSetupDialog([test], die_size_um=(5000, 10000)))
        section_row = next(
            row for row, (_label, key, kind) in enumerate(dialog.PARAMETER_ROWS)
            if key == "test_info" and kind == "section"
        )
        count_row = next(
            row for row, (_label, key, _kind) in enumerate(dialog.PARAMETER_ROWS)
            if key == "care_area_count"
        )
        self.assertTrue(dialog.matrix.isRowHidden(count_row))
        item = dialog.matrix.item(section_row, 0)
        QTest.mouseClick(
            dialog.matrix.viewport(), Qt.LeftButton, Qt.NoModifier,
            dialog.matrix.visualItemRect(item).center(),
        )
        process_events()
        self.assertFalse(dialog.matrix.isRowHidden(count_row))
        self.assertEqual(dialog.matrix.cellWidget(count_row, 1).text(), "1")
        die_row = next(
            row for row, (_label, key, _kind) in enumerate(dialog.PARAMETER_ROWS)
            if key == "die_count"
        )
        self.assertEqual(dialog.matrix.cellWidget(die_row, 1).text(), "12")
        item = dialog.matrix.item(section_row, 0)
        QTest.mouseClick(
            dialog.matrix.viewport(), Qt.LeftButton, Qt.NoModifier,
            dialog.matrix.visualItemRect(item).center(),
        )
        process_events()
        self.assertTrue(dialog.matrix.isRowHidden(count_row))

    def test_die_view_toolbar_zoom_and_show(self):
        dialog = self.show_dialog(CareAreasDialog())
        for button in (dialog.zoom_out_button, dialog.zoom_in_button, dialog.fit_button,
                       dialog.undo_button, dialog.redo_button, dialog.measure_button, dialog.show_button):
            self.assertFalse(button.icon().isNull())
            self.assertTrue(dialog.die_toolbar.isAncestorOf(button))
        self.assertFalse(dialog.undo_button.isEnabled())
        self.assertFalse(dialog.redo_button.isEnabled())
        click(dialog.zoom_in_button)
        self.assertEqual(dialog.zoom_value.currentText(), "x1.25")
        click(dialog.zoom_out_button)
        self.assertEqual(dialog.canvas.zoom, 1)
        dialog.zoom_slider.setValue(100)
        self.assertEqual(dialog.zoom_value.currentText(), "x2")
        dialog.zoom_value.setCurrentIndex(dialog.zoom_value.findText("150%"))
        self.assertEqual(dialog.canvas.zoom, 1.5)
        self.assertEqual(dialog.zoom_value.currentText(), "x1.5")
        dialog.canvas.horizontal_scroll.setValue(0)
        click(dialog.fit_button)
        self.assertEqual(dialog.canvas.view_center, (0.5, 0.5))
        self.assertEqual(dialog.zoom_value.currentText(), "x1")
        self.assertFalse(dialog.canvas.show_rulers)
        dialog.show_button.menu().checks["rulers"].click()
        self.assertTrue(dialog.canvas.show_rulers)
        dialog._new_group("CA")
        dialog._new_group("DCA")
        dialog.state["groups"][1]["show"] = False
        dialog.show_care_areas_action.trigger()
        self.assertEqual(list(dialog.canvas._visible_groups()), [])
        dialog.show_care_areas_action.trigger()
        self.assertEqual([index for index, group in dialog.canvas._visible_groups()], [0])
        self.assertFalse(dialog.state["groups"][1]["show"])

    def test_die_view_show_menu_live_layer_controls(self):
        dialog = self.show_dialog(CareAreasDialog())
        menu = dialog.show_button.menu()
        menu.popup(dialog.show_button.mapToGlobal(dialog.show_button.rect().bottomLeft()))
        process_events()
        self.assertTrue(menu.panel.isVisible())
        self.assertTrue(dialog.navigation_info.isVisible())
        click(menu.checks["info"])
        self.assertFalse(dialog.navigation_info.isVisible())
        self.assertTrue(dialog.info.isVisible())
        for key, value in (("die_image", 42), ("care_area", 0), ("defect", 75)):
            slider = menu.sliders[key]
            self.assertEqual(slider.orientation(), Qt.Vertical)
            self.assertEqual(slider.value(), 100)
            slider.setValue(value)
            click(menu.checks[key])
            self.assertFalse(slider.isEnabled())
            click(menu.checks[key])
            self.assertTrue(slider.isEnabled())
            self.assertEqual(slider.value(), value)
            self.assertEqual(dialog.state[f"{key}_opacity"], value)
            self.assertTrue(menu.isVisible())
        click(menu.close_button)
        self.assertFalse(menu.isVisible())
        self.assertEqual(dialog.state["die_image_opacity"], 42)
        self.assertEqual(dialog.state["care_area_opacity"], 0)

    def test_die_view_transparent_layers_match_hidden_layers(self):
        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        dialog._new_group("CA")
        dialog._area_added([0.25, 0.25, 0.5, 0.5])
        click(dialog.finish_area_button)
        canvas.defects = [{"x": 0.12, "y": 0.12}]
        menu = dialog.show_button.menu()
        for key in menu.sliders:
            opaque = canvas.grab().toImage()
            menu.sliders[key].setValue(0)
            transparent = canvas.grab().toImage()
            self.assertNotEqual(opaque, transparent, key)
            menu.checks[key].click()
            self.assertEqual(canvas.grab().toImage(), transparent, key)
            menu.checks[key].click()
            menu.sliders[key].setValue(100)

    def test_die_view_position_tip_and_rulers_after_pan(self):
        dialog = self.show_dialog(CareAreasDialog(
            {"die_size_um": [3600, 2100], "selected_die": [1, -1]},
            wafer_map={"die_corner_stage": [-2900, -4700]},
        ))
        canvas = dialog.canvas
        dialog.set_zoom_percent(200)
        start = canvas.rect().center()
        end = start + type(start)(55, 15)
        QTest.mousePress(canvas, Qt.MiddleButton, Qt.NoModifier, start)
        QTest.mouseRelease(canvas, Qt.MiddleButton, Qt.NoModifier, end)
        self.assertLess(canvas.view_center[0], 0.5)
        before = canvas.grab().toImage()
        dialog.show_rulers_action.trigger()
        after = canvas.grab().toImage()
        self.assertNotEqual(before.pixel(3, 50), after.pixel(3, 50))
        self.assertNotEqual(before.pixel(50, 3), after.pixel(50, 3))
        with patch("puma_ui.modules.inspection_tests.care_areas.QToolTip") as tip:
            x, y = canvas._to_view(0.5, 0.5)
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier,
                             type(start)(round(x) + 3, round(y) + 2))
            message = tip.showText.call_args.args[1]
            self.assertIn("Die index: (1, -1)", message)
            self.assertIn("Die position: X 1800.00 µm, Y 1050.00 µm", message)
            self.assertIn("Wafer position: X 2500.00 µm, Y 1550.00 µm", message)
            dialog.show_tooltips_action.trigger()
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, start)
            tip.showText.assert_called_once()
            tip.hideText.assert_called_once()

    def test_die_map_drag_zoom_shift_stage_and_hover(self):
        try:
            from PySide6.QtGui import QHelpEvent
        except ImportError:
            from PyQt5.QtGui import QHelpEvent
        from puma_ui.qt_compat import QEvent

        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        center = canvas.rect().center()
        corner = type(center)(center.x() // 2, center.y() // 2)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, center)
        QTest.mouseMove(canvas, corner)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, corner)
        self.assertAlmostEqual(canvas.zoom, 4, delta=0.04)
        self.assertAlmostEqual(canvas.view_center[0], .375, delta=.005)
        self.assertAlmostEqual(canvas.view_center[1], .375, delta=.005)
        self.assertEqual(dialog.zoom_value.currentText(), f"x{canvas.zoom:g}")
        self.assertEqual(dialog.state["groups"], [])
        self.assertFalse(canvas.history)
        self.assertFalse(canvas.image_acquired)
        target = canvas._from_view(corner.x(), corner.y())
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, corner)
        self.assertEqual(canvas.stage_position, target)
        with patch("puma_ui.modules.inspection_tests.care_areas.QToolTip") as tip:
            def hover():
                QApplication.sendEvent(canvas, QHelpEvent(
                    QEvent.ToolTip, corner, canvas.mapToGlobal(corner)))
            hover()
            self.assertEqual(tip.showText.call_args.args[1], canvas._position_text(target))
            dialog.show_tooltips_action.trigger()
            hover()
            tip.showText.assert_called_once()
        self.assertEqual(canvas.stage_position, target)

    def test_care_area_overwrite_only_defined_same_orientation_and_threshold_names(self):
        tests = [default_test(i) for i in range(1, 5)]
        tests[2]["orientation"] = "Right (90 deg.)"
        tests[3]["mode"] = "No Test"
        page = self.show_dialog(TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True))
        untouched = deepcopy(page.tests[2:])
        local = page.tests[1]["care_areas"]["thresholds"][0]
        local["threshold"] = 17
        expected = deepcopy(local)
        page._care_areas()
        editor = page.care_area_page
        editor._entire_die()
        editor.state["thresholds"][0]["threshold"] = 81
        editor.state["thresholds"].append(dict(local, name="R2", threshold=96, channels=[2]))
        editor.state["groups"][0]["threshold"] = "R2"
        click(editor.overwrite_finish_button)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        source, target = [test["care_areas"] for test in page.tests[:2]]
        self.assertEqual(page.tests[2:], untouched)
        self.assertEqual(target["groups"], source["groups"])
        self.assertIsNot(target["groups"][0], source["groups"][0])
        self.assertEqual(target["thresholds"][0], expected)
        default = default_test(1)["care_areas"]["thresholds"][0]
        self.assertEqual(target["thresholds"][1], dict(default, name="R2"))
        self.assertEqual(target["expansion_order"], ["Default", "R2"])
        self.assertEqual(source["thresholds"][1]["threshold"], 96)

    def test_care_area_generic_cancel_and_finish_are_local(self):
        page = self.show_dialog(TestsSetupDialog(
            [default_test(1), default_test(2)], wafer_loaded=True, wafer_aligned=True))
        before = deepcopy(page.tests)
        page._care_areas()
        editor = page.care_area_page
        editor._entire_die()
        click(editor.cancel_button)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        self.assertEqual(page.tests, before)
        page._care_areas()
        editor = page.care_area_page
        editor._entire_die()
        click(editor.finish_button)
        self.assertIs(page.pages.currentWidget(), page.summary_page)
        self.assertEqual(page.tests[1], before[1])
        self.assertEqual(page.tests[0]["care_areas"]["groups"][0]["name"], "Entire Die")

    def test_tape_figure_4_37_wafer_coordinates_area_and_direction(self):
        state = {"die_size_um": [3600, 2100], "selected_die": [0, 0]}
        layout = {"die_corner_stage": [-2900, -4700]}
        start, end = (716.8 / 3600, 768.1 / 2100), (1884.5 / 3600, 1968.4 / 2100)
        reading = TapeReading.measure(start, end, state, layout)
        self.assertEqual(tuple(round(v, 1) for v in reading.first), (-2183.2, 3931.9))
        self.assertEqual(tuple(round(v, 1) for v in reading.second), (-1015.5, 2731.6))
        self.assertAlmostEqual(reading.width, 1167.7)
        self.assertAlmostEqual(reading.height, 1200.3)
        self.assertEqual(reading.area_text, "1.402 mm²")
        self.assertEqual(round(reading.distance, 1), 1674.6)
        self.assertEqual(round(reading.angle, 1), 314.2)
        reverse = TapeReading.measure(end, start, state, layout)
        self.assertEqual(round(reverse.angle, 1), 134.2)
        self.assertAlmostEqual(reading.distance, reverse.distance)
        state["selected_die"] = [1, -1]
        shifted = TapeReading.measure(start, end, state, layout)
        self.assertAlmostEqual(shifted.first[0] - reading.first[0], 3600)
        self.assertAlmostEqual(shifted.first[1] - reading.first[1], -2100)

    def test_tape_anchors_snap_pan_and_clear_without_changing_areas(self):
        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        dialog._new_group("CA")
        dialog._area_added([0.25, 0.25, 0.5, 0.5])
        click(dialog.finish_area_button)
        click(dialog.measure_button)
        self.assertTrue(dialog.tape_legend.isVisible())
        point = type(canvas.rect().center())
        for fraction in (0.25, 0.75):
            x, y = canvas._to_view(fraction, fraction)
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, point(round(x) + 3, round(y) - 2))
        self.assertEqual(canvas.last_measurement, ((0.25, 0.25), (0.75, 0.75)))
        reading = canvas.tape_reading
        self.assertIn("Width: 2550.0 µm", dialog.tape_legend.fields[2].text())
        self.assertIn(reading.area_text, dialog.tape_legend.fields[3].text())
        self.assertFalse(canvas.grab().isNull())
        dialog.set_zoom_percent(200)
        a = canvas.rect().center()
        b = a + point(70, 15)
        QTest.mousePress(canvas, Qt.RightButton, Qt.NoModifier, a)
        QTest.mouseMove(canvas, b)
        QTest.mouseRelease(canvas, Qt.RightButton, Qt.NoModifier, b)
        self.assertLess(canvas.view_center[0], 0.5)
        self.assertEqual(canvas.tape_reading, reading)
        dialog.show_info_action.trigger()
        self.assertFalse(dialog.tape_legend.isVisible())
        dialog.show_info_action.trigger()
        QTest.keyClick(canvas, Qt.Key_Space)
        self.assertIsNone(canvas.last_measurement)
        self.assertIsNone(canvas.tape_reading)
        self.assertTrue(dialog.measure_button.isChecked())
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, b)
        self.assertEqual(canvas.tape_reading.height, 0)
        self.assertEqual(canvas.tape_reading.angle, 0)
        self.assertEqual(dialog.state["groups"][0]["areas"], [[0.25, 0.25, 0.5, 0.5]])
        click(dialog.measure_button)
        self.assertFalse(dialog.tape_legend.isVisible())

    def test_tape_preview_constrains_without_drag_and_click_locks_endpoint(self):
        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        click(dialog.measure_button)
        a = canvas.rect().center()
        b = a + type(a)(20, 70)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, a + type(a)(1, 1))
        QTest.mouseMove(canvas, b)
        self.assertGreater(canvas.tape_reading.width, 0)
        QTest.keyPress(canvas, Qt.Key_Shift)
        self.assertEqual(canvas.tape_reading.width, 0)
        self.assertGreater(canvas.tape_reading.height, 0)
        QTest.mouseMove(canvas, a + type(a)(70, 20))
        self.assertEqual(canvas.tape_reading.height, 0)
        QTest.mouseMove(canvas, b)
        self.assertEqual(canvas.tape_reading.width, 0)
        QTest.keyRelease(canvas, Qt.Key_Shift)
        self.assertGreater(canvas.tape_reading.width, 0)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, b)
        frozen = canvas.last_measurement
        self.assertEqual(canvas.tape_reading.angle, 270)
        QTest.mouseMove(canvas, a)
        self.assertEqual(canvas.last_measurement, frozen)
        QTest.keyClick(canvas, Qt.Key_Space)
        self.assertTrue(canvas.measurement_enabled)
        self.assertIsNone(canvas.last_measurement)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, b)
        QTest.keyClick(canvas, Qt.Key_Space)
        QTest.mouseMove(canvas, a)
        self.assertIsNone(canvas.tape_reading)
        self.assertTrue(dialog.tape_legend.isVisible())

    def test_tape_right_pan_at_fit_preserves_first_anchor_and_ctrl_snap(self):
        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        click(dialog.measure_button)
        a = canvas.rect().center()
        b = a + type(a)(40, 20)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, a)
        QTest.mousePress(canvas, Qt.RightButton, Qt.NoModifier, a)
        QTest.mouseMove(canvas, b)
        QTest.mouseRelease(canvas, Qt.RightButton, Qt.NoModifier, b)
        self.assertLess(canvas.view_center[0], 0.5)
        self.assertLess(canvas.view_center[1], 0.5)
        self.assertEqual(canvas.last_measurement, ((0.5, 0.5), (0.5, 0.5)))
        canvas.set_stage_position(0.7, 0.6)
        x, y = canvas._to_view(0.7, 0.6)
        target = type(a)(round(x) + 4, round(y) + 3)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ControlModifier, target)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, target + type(a)(1, 1))
        self.assertEqual(canvas.last_measurement, ((0.5, 0.5), (0.7, 0.6)))
        center = canvas.view_center
        QTest.keyClick(canvas, Qt.Key_Space)
        self.assertEqual(canvas.view_center, center)
        click(dialog.measure_button)
        self.assertEqual(canvas.view_center, (0.5, 0.5))

    def test_die_view_tape_measures_horizontal_vertical_and_diagonal_in_microns(self):
        dialog = self.show_dialog(CareAreasDialog())
        canvas = dialog.canvas
        dialog._new_group("CA")
        click(dialog.measure_button)
        width, height = canvas._view_size()
        dialog.state["die_size_um"] = [width / 2, height / 2]
        for zoom in (100, 200):
            dialog.set_zoom_percent(zoom)
            for dx, dy, distance in ((60, 0, 30), (0, -80, 40), (60, -80, 50)):
                start = canvas.rect().center()
                end = start + type(start)(dx, dy)
                QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, start)
                QTest.mouseMove(canvas, end)
                QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, end)
                self.assertIn(f"Distance {distance * 100 / zoom:.2f} µm", dialog.info.text())
        self.assertFalse(dialog.state["groups"][0]["areas"])
        click(dialog.measure_button)
        self.assertTrue(canvas.drawing_enabled)
        self.assertIsNone(canvas.last_measurement)

    def test_4_5_care_area_start_finish_measure_show_and_pda(self):
        dialog = self.show_dialog(CareAreasDialog())
        edit_layout = dialog.edit_care_area_panel.layout()
        expected_positions = {
            dialog.undo_area_button: (2, 0),
            dialog.start_area_button: (2, 1),
            dialog.start_dca: (2, 2),
            dialog.redo_area_button: (2, 4),
            dialog.fill_button: (3, 0),
            dialog.no_fill_button: (3, 1),
            dialog.fill_settings_button: (3, 2),
            dialog.finish_area_button: (1, 5),
            dialog.cancel_area_button: (2, 5),
        }
        for widget, expected in expected_positions.items():
            row, column, _row_span, _column_span = edit_layout.getItemPosition(
                edit_layout.indexOf(widget)
            )
            self.assertEqual((row, column), expected)
        for button in (
            dialog.undo_area_button,
            dialog.start_area_button,
            dialog.redo_area_button,
            dialog.fill_button,
            dialog.no_fill_button,
            dialog.overwrite_finish_button,
            dialog.finish_button,
            dialog.cancel_button,
            dialog.finish_area_button,
            dialog.cancel_area_button,
        ):
            self.assertFalse(button.icon().isNull(), button.text())
        self.assertFalse(dialog.overwrite_finish_button.isEnabled())
        self.assertTrue(dialog.fill_settings_button.icon().isNull())
        self.assertEqual(dialog.finish_area_button.text(), "Done")
        click(visible_button(dialog, "CA"))
        self.assertTrue(dialog.start_area_button.isEnabled())
        self.assertFalse(dialog.finish_area_button.isEnabled())
        canvas = dialog.canvas
        start = canvas.rect().center()
        start.setX(canvas.rect().left() + 50)
        start.setY(canvas.rect().top() + 50)
        end = canvas.rect().center()
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(canvas, end, 20)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, end)
        process_events()
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 1)
        click(dialog.undo_button)
        self.assertFalse(dialog.state["groups"][0]["areas"])
        self.assertTrue(dialog.redo_button.isEnabled())
        click(dialog.redo_button)
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 1)
        click(dialog.finish_area_button)
        self.assertFalse(canvas.drawing_enabled)
        self.assertFalse(dialog.edit_care_area_panel.isVisible())

        click(dialog.measure_button)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(canvas, end, 20)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, end)
        process_events()
        self.assertIn("Distance", dialog.info.text())
        self.assertIsNotNone(canvas.last_measurement)
        click(dialog.measure_button)
        position = canvas.rect().bottomRight()
        position.setX(position.x() - 20)
        position.setY(position.y() - 20)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, position)
        self.assertIn("Wafer position", dialog.info.text())
        dialog.show_image_action.trigger()
        process_events()
        self.assertFalse(canvas.show_image)

        dialog.group_tabs.setCurrentIndex(1)
        pda = dialog.advanced_groups.cellWidget(0, 2)
        self.assertIsInstance(pda, QComboBox)
        select_combo(pda, "Include")
        self.assertTrue(dialog.state["groups"][0]["pda_care_area"])
        click(visible_button(dialog, "Finish"))
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_care_area_two_marks_stage_undo_repeat_and_done(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        layout = {"die_pitch_width": 10000, "die_pitch_height": 5000}
        grid = InspectionGrid({}, layout)
        left, top = grid.corner(*grid.origin)
        dialog = self.show_dialog(CareAreasDialog(wafer_map=layout))
        click(dialog.group_buttons["CA"])
        canvas = dialog.canvas
        self.assertTrue(all(0 < p < .5 for p in canvas.stage_position))
        self.assertFalse(dialog.undo_area_button.isEnabled())
        self.assertFalse(dialog.finish_button.isEnabled())
        stage_link.publish(left + 1000, top + 1000)
        self.assertEqual(canvas.stage_position, (.1, .2))
        click(dialog.move_stage_buttons["Right"])
        self.assertAlmostEqual(stage_link.current_stage()[0], left + 1002)
        click(dialog.start_area_button)
        anchor = canvas.first_corner
        self.assertEqual(anchor, canvas.stage_position)
        self.assertEqual(dialog.start_area_button.text(), "Finish Care Area")
        self.assertFalse(dialog.finish_area_button.isEnabled())
        click(dialog.undo_area_button)
        self.assertIsNone(canvas.first_corner)
        click(dialog.redo_area_button)
        self.assertEqual(canvas.first_corner, anchor)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, canvas.rect().center())
        self.assertFalse(canvas.grab().isNull())
        click(dialog.start_area_button)
        self.assertEqual(dialog.groups.item(0, 6).text(), "1")
        self.assertEqual(dialog.start_area_button.text(), "Start Care Area")
        click(dialog.undo_area_button)
        self.assertEqual(canvas.first_corner, anchor)
        self.assertFalse(dialog.state["groups"][0]["areas"])
        canvas.set_stage_position(.6, .6)
        click(dialog.start_area_button)
        self.assertFalse(dialog.redo_area_button.isEnabled())
        self.assertAlmostEqual(dialog.state["groups"][0]["areas"][0][2], .6 - anchor[0])
        click(dialog.start_area_button)
        canvas.set_stage_position(.8, .8)
        click(dialog.start_area_button)
        click(dialog.finish_area_button)
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertEqual(dialog.groups.item(0, 6).text(), "2")
        dialog.groups.item(0, 0).setText("Logic")
        self.assertEqual(dialog.state["groups"][0]["name"], "Logic")
        click(dialog.undo_button)
        self.assertIsNone(canvas.first_corner)
        self.assertEqual(dialog.state["groups"][0]["name"], "Logic")
        self.assertEqual(dialog.groups.item(0, 6).text(), "1")
        click(dialog.redo_button)
        self.assertEqual(dialog.groups.item(0, 6).text(), "2")

    def test_care_area_standalone_dca_marks_fill_and_exclusion(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        layout = {"die_pitch_width": 10000, "die_pitch_height": 5000}
        dialog = self.show_dialog(CareAreasDialog(wafer_map=layout))
        click(dialog.group_buttons["Entire Die"])
        click(dialog.group_buttons["DCA"])
        canvas = dialog.canvas
        self.assertTrue(dialog.edit_care_area_panel.isVisible())
        self.assertTrue(all(0 < value < .05 for value in canvas.stage_position))
        self.assertFalse(dialog.start_dca.isEnabled())
        self.assertEqual(dialog.groups.cellWidget(1, 1).currentText(), "Do Not Inspect")

        def mark(x, y):
            point = type(canvas.rect().center())(*map(round, canvas._to_view(x, y)))
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, point)
            QTest.keyRelease(canvas, Qt.Key_Shift)
            click(dialog.start_area_button)

        mark(.1, .1)
        self.assertEqual(dialog.start_area_button.text(), "Finish Care Area")
        self.assertFalse(dialog.finish_area_button.isEnabled())
        mark(.2, .2)
        self.assertEqual(dialog.start_area_button.text(), "Start Care Area")
        self.assertFalse(dialog.start_dca.isEnabled())
        mark(.3, .3)
        mark(.4, .4)
        self.assertEqual(dialog.groups.item(1, 6).text(), "2")
        dialog.fill_configuration = {"mode": "counts", "rows": 2, "columns": 2}
        canvas.set_stage_position(.7, .7)
        click(dialog.fill_button)
        self.assertEqual(dialog.groups.item(1, 6).text(), "5")
        click(dialog.undo_area_button)
        self.assertEqual(dialog.groups.item(1, 6).text(), "2")
        click(dialog.redo_area_button)
        click(dialog.finish_area_button)
        group = dialog.state["groups"][1]
        self.assertEqual(group["kind"], "DCA")
        self.assertEqual(len(group["areas"]), 5)
        self.assertEqual(len({tuple(a[2:4]) for a in group["areas"][1:]}), 1)
        # A full-die CA at higher priority must not hide or intercept the DCA.
        point = type(canvas.rect().center())(*map(round, canvas._to_view(.15, .15)))
        image = canvas.grab().toImage()
        scale = image.devicePixelRatio()
        patch = image.copy(round(point.x() * scale), round(point.y() * scale), 20, 20)
        shades = {patch.pixelColor(x, y).lightness() for x in range(20) for y in range(20)}
        self.assertGreater(max(shades) - min(shades), 100)
        dialog.groups.selectRow(0)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(dialog.active_group, 1)
        dialog._show_group(1, False)
        click(dialog.finish_button)
        grid = InspectionGrid({}, layout)
        left, top = grid.corner(*grid.origin)
        points = [(.15, .15), (.35, .35), (.65, .65), (.35, .65), (.65, .35), (.5, .5)]
        defects = [dict(id=i, x=(left + x * grid.width) / grid.radius,
                        y=-(top + y * grid.height) / grid.radius) for i, (x, y) in enumerate(points)]
        kept, _ = apply_sample_plans(defects, [{"care_areas": dialog.result_state}], layout)
        self.assertEqual([d["id"] for d in kept], [5])

    def test_care_area_invalid_marks_are_nonmodal_and_retryable(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog({"die_size_um": [1000, 2000]}))
        click(dialog.group_buttons["CA"])
        dialog.canvas.set_stage_position(.0005, .25)
        click(dialog.start_area_button)
        self.assertTrue(dialog.area_warning.isVisible())
        self.assertTrue(dialog.warning_timer.isActive())
        self.assertIn("1.000", dialog.warning_text.text())
        self.assertFalse(dialog.canvas.history)
        dialog.warning_timer.start(1)
        QTest.qWait(40)
        self.assertFalse(dialog.area_warning.isVisible())
        click(dialog.start_area_button)
        self.assertTrue(dialog.area_warning.isVisible())
        click(dialog.close_warning)
        self.assertFalse(dialog.area_warning.isVisible())
        dialog.canvas.set_stage_position(.1, .1)
        click(dialog.start_area_button)
        for point in ((.05, .2), (.102, .3), (.9999, .6)):
            dialog.canvas.set_stage_position(*point)
            click(dialog.start_area_button)
            self.assertTrue(dialog.area_warning.isVisible())
            self.assertEqual(dialog.canvas.first_corner, (.1, .1))
            self.assertEqual(len(dialog.canvas.history), 1)
        dialog.canvas.set_stage_position(.4, .4)
        click(dialog.start_area_button)
        self.assertFalse(dialog.area_warning.isVisible())
        click(dialog.cancel_area_button)
        self.assertEqual(dialog.state["groups"], [])
        self.assertFalse(dialog.joystick_timer.isActive())

    def test_care_area_joystick_uses_selected_micron_step_only_while_editing(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog({"die_size_um": [1000, 2000]}))
        with patch("puma_ui.modules.inspection_tests.select_die._joystick_direction",
                   return_value=(0, 0)) as stick, patch.object(dialog, "isActiveWindow", return_value=True):
            click(dialog.group_buttons["CA"])
            self.assertTrue(dialog.joystick_timer.isActive())
            dialog.joystick_timer.poll()
            dialog.stage_step.setCurrentIndex(dialog.stage_step.findData(5))
            x, y = dialog.canvas.stage_position
            stick.return_value = (1, -1)
            dialog.joystick_timer.poll()
            self.assertAlmostEqual(dialog.canvas.stage_position[0], x + .005)
            self.assertAlmostEqual(dialog.canvas.stage_position[1], y - .0025)
            click(dialog.cancel_area_button)
            self.assertFalse(dialog.joystick_timer.isActive())
            position = dialog.canvas.stage_position
            stage_link.publish(0, 0, force=True)
            self.assertEqual(dialog.canvas.stage_position, position)

    def test_care_area_inspection_border_excludes_edges_without_resizing_marks(self):
        layout = {"die_pitch_width": 10000, "die_pitch_height": 5000}
        grid = InspectionGrid({}, layout)
        left, top = grid.corner(*grid.origin)
        area = [.2, .2, .4, .4]
        state = {"groups": [{"kind": "CA", "areas": [area]}],
                 "die_size_um": [10000, 5000], "border": {"x": 10, "y": 20}}
        points = [(2005, 1200), (2300, 1015), (2100, 1100), (5995, 1700)]
        defects = [{"id": i, "x": (left + x) / grid.radius, "y": -(top + y) / grid.radius}
                   for i, (x, y) in enumerate(points)]
        kept, _ = apply_sample_plans(defects, [{"care_areas": state}], layout)
        self.assertEqual([d["id"] for d in kept], [2])
        self.assertEqual(area, [.2, .2, .4, .4])
        state["border"] = {"x": 0, "y": 0}
        kept, _ = apply_sample_plans(defects, [{"care_areas": state}], layout)
        self.assertEqual(len(kept), 4)

    def test_fill_without_texture_spaces_copies_between_marks(self):
        template = [[.1, .12, .1, .08]]
        point = (.46, .49)
        config = automatic_fill(template, point)
        copies = repeat_block(template, point, config)
        self.assertEqual(len(copies), 12)
        self.assertGreater(config["gap_x"], 0)
        self.assertGreater(config["gap_y"], 0)
        self.assertAlmostEqual(copies[-1][0] + copies[-1][2], point[0])
        self.assertAlmostEqual(copies[-1][1] + copies[-1][3], point[1])

    def test_fill_settings_modes_use_microns_and_machine_minimum(self):
        path = self.store.path.with_name("Config.xml")
        path.write_text("<COPY_FILL_MIN_GAP_UM>50.5</COPY_FILL_MIN_GAP_UM>", encoding="utf-8")
        gap = minimum_fill_gap_um(self.store)
        self.assertEqual(gap, 50.5)
        path.write_text("<COPY_FILL_MIN_GAP_UM>nan</COPY_FILL_MIN_GAP_UM>", encoding="utf-8")
        self.assertEqual(minimum_fill_gap_um(self.store), 1)
        parent = self.show_dialog(CareAreasDialog({"die_size_um": [1000, 2000]}, fill_min_gap_um=gap))
        settings = self.show_dialog(CopyFillDialog(parent))
        settings.set_configuration({"rows": 2, "columns": 1, "gap_y": 393.219 / 2000})
        self.assertTrue(settings.default_mode.isChecked())
        self.assertEqual(settings.gap_y.value(), 393.219)
        self.assertEqual(settings.gap_y.decimals(), 3)
        for field in (settings.rows, settings.columns, settings.gap_x, settings.gap_y):
            self.assertFalse(field.isEnabled())
        settings.count_mode.click()
        self.assertTrue(settings.rows.isEnabled() and settings.columns.isEnabled())
        self.assertFalse(settings.gap_x.isEnabled() or settings.gap_y.isEnabled())
        self.assertEqual(settings.configuration(), {"mode": "counts", "rows": 2, "columns": 1})
        settings.gap_mode.click()
        self.assertFalse(settings.rows.isEnabled() or settings.columns.isEnabled())
        self.assertTrue(settings.gap_x.isEnabled() and settings.gap_y.isEnabled())
        settings.gap_x.setValue(12.345)
        self.assertAlmostEqual(settings.configuration()["gap_x"], 12.345 / 1000)
        self.assertAlmostEqual(settings.configuration()["gap_y"], 393.219 / 2000)
        settings.reject()
        parent._new_group("CA")
        parent._area_added([.1, .1, .1, .1])
        parent.canvas.set_stage_position(.72, .72)
        parent._fill()
        config = parent.last_fill.config
        self.assertEqual((config["columns"], config["rows"]), (4, 5))
        self.assertGreaterEqual(config["gap_x"] * 1000, gap)
        self.assertGreaterEqual(config["gap_y"] * 2000, gap)

    def test_fill_exclusions_in_edit_preserves_parents_and_rejects_partial_copy(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        parents = [[.1, .1, .3, .3], [.5, .1, .3, .3], [.1, .6, .15, .15]]
        editor = self.show_dialog(CareAreasDialog({"groups": [
            {"kind": "CA", "name": "A", "areas": parents},
        ]}))
        editor.groups.selectRow(0)
        click(editor.group_buttons["Edit"])
        click(editor.start_dca)
        editor.canvas.set_stage_position(.2, .2)
        click(editor.start_area_button)
        editor.canvas.set_stage_position(.31, .31)
        click(editor.start_area_button)
        click(editor.fill_button)
        self.assertTrue(editor.area_warning.isVisible())
        self.assertEqual(editor.state["groups"][0]["areas"][:3], parents)
        self.assertEqual(len(editor.state["groups"][0]["areas"]), 4)
        click(editor.cancel_area_button)
        self.assertEqual(editor.state["groups"][0]["areas"], parents)

    def test_care_area_fill_matches_die_pattern_and_repeats_previous_block(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog({"die_size_um": [1200, 1200]}, fill_min_gap_um=9))
        click(dialog.group_buttons["CA"])

        def mark(x, y, button):
            dialog.canvas.set_stage_position(x / 1200, y / 1200)
            click(button)

        # Lower-left contact array on the simulated die. Each 14 px square repeats every 23 px.
        mark(59, 843, dialog.start_area_button)
        self.assertFalse(dialog.fill_button.isEnabled())
        mark(73, 857, dialog.start_area_button)
        with patch.object(CopyFillDialog, "exec", side_effect=AssertionError("Unexpected dialog")):
            mark(120, 926, dialog.fill_button)
            block = deepcopy(dialog.state["groups"][0]["areas"])
            self.assertEqual(len(block), 12)
            for index, area in enumerate(block):
                row, column = divmod(index, 3)
                self.assertAlmostEqual(area[0] * 1200, 59 + 23 * column)
                self.assertAlmostEqual(area[1] * 1200, 843 + 23 * row)
                self.assertEqual(area[2:], block[0][2:])
            mark(193, 1040, dialog.fill_button)
        repeated = deepcopy(dialog.state["groups"][0]["areas"])
        self.assertEqual(len(repeated), 48)
        self.assertEqual(repeated[:12], block)
        for original, copied in zip(block, repeated[12:24]):
            self.assertAlmostEqual((copied[0] - original[0]) * 1200, 74)
            self.assertEqual(copied[1:], original[1:])
        click(dialog.no_fill_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], [repeated[0], repeated[-1]])
        self.assertEqual(dialog.groups.item(0, 6).text(), "2")
        self.assertFalse(dialog.no_fill_button.isEnabled())
        click(dialog.undo_area_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], repeated)
        click(dialog.undo_area_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], block)
        self.assertEqual(dialog.last_fill.block_size, 1)
        click(dialog.redo_area_button)
        self.assertEqual(dialog.last_fill.block_size, 12)
        click(dialog.finish_area_button)
        self.assertIsNone(dialog.last_fill)
        self.assertEqual(dialog.groups.item(0, 6).text(), "48")
        click(dialog.undo_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], block)
        click(dialog.redo_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], repeated)

    def test_no_fill_keeps_only_endpoints_after_two_block_repeat(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog())
        click(dialog.group_buttons["CA"])
        dialog.canvas.set_stage_position(.1, .1)
        click(dialog.start_area_button)
        dialog.canvas.set_stage_position(.15, .15)
        click(dialog.start_area_button)
        dialog.fill_configuration = {"mode": "counts", "rows": 4, "columns": 3}
        dialog.canvas.set_stage_position(.35, .45)
        click(dialog.fill_button)
        self.assertEqual(dialog.groups.item(0, 6).text(), "12")
        self.assertTrue(dialog.no_fill_button.isEnabled())
        click(dialog.no_fill_button)
        ends = dialog.state["groups"][0]["areas"]
        self.assertEqual(len(ends), 2)
        self.assertEqual(ends[0][:2], [.1, .1])
        self.assertAlmostEqual(ends[1][0], .3)
        self.assertAlmostEqual(ends[1][1], .4)
        click(dialog.undo_area_button)
        dialog.canvas.set_stage_position(.75, .45)
        click(dialog.fill_button)
        repeated = dialog.state["groups"][0]["areas"]
        self.assertEqual(len(repeated), 24)
        self.assertTrue(dialog.no_fill_button.isEnabled())
        click(dialog.no_fill_button)
        click(dialog.finish_area_button)
        click(dialog.finish_button)
        self.assertEqual(dialog.result_state["groups"][0]["areas"], [repeated[0], repeated[-1]])

    def test_care_area_fill_invalid_marks_and_settings(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog())
        click(dialog.group_buttons["CA"])
        canvas = dialog.canvas
        canvas.set_stage_position(.05, .05)
        click(dialog.start_area_button)
        canvas.set_stage_position(.08, .08)
        click(dialog.start_area_button)
        canvas.set_stage_position(.1, .1)
        click(dialog.start_area_button)
        canvas.set_stage_position(.16, .16)
        click(dialog.start_area_button)
        original = deepcopy(dialog.state["groups"][0]["areas"])
        depth = len(canvas.history)
        for position in ((.16, .16), (.4, .14), (.19, .19)):
            canvas.set_stage_position(*position)
            click(dialog.fill_button)
            self.assertTrue(dialog.area_warning.isVisible())
            self.assertEqual(dialog.state["groups"][0]["areas"], original)
            self.assertEqual(len(canvas.history), depth)
        canvas.set_stage_position(.52, .52)
        click(dialog.fill_button)
        self.assertFalse(dialog.area_warning.isVisible())
        first = deepcopy(dialog.state["groups"][0]["areas"])
        self.assertGreater(len(first), 5)
        self.assertEqual(first[:2], original)
        canvas.set_stage_position(.9, .9)
        before = len(canvas.history)
        with patch.object(CopyFillDialog, "exec", return_value=QDialog.Accepted):
            click(dialog.fill_settings_button)
        self.assertEqual(len(canvas.history), before)

        def change(settings, count):
            settings.count_mode.setChecked(True)
            settings.rows.setValue(count)
            settings.columns.setValue(count)
            return QDialog.Accepted

        with patch.object(CopyFillDialog, "exec", lambda d: change(d, 8)):
            click(dialog.fill_settings_button)
        self.assertTrue(dialog.area_warning.isVisible())
        self.assertEqual(dialog.state["groups"][0]["areas"], first)
        with patch.object(CopyFillDialog, "exec", lambda d: change(d, 2)):
            click(dialog.fill_settings_button)
        revised = dialog.state["groups"][0]["areas"]
        self.assertEqual(len(revised), 5)
        self.assertEqual(revised[:2], original)
        self.assertAlmostEqual(revised[-1][0], .46)
        self.assertAlmostEqual(revised[-1][1], .46)
        def adjust_gaps(settings):
            self.assertTrue(settings.count_mode.isChecked())
            settings.gap_mode.setChecked(True)
            settings.gap_x.setValue(102)
            settings.gap_y.setValue(498)
            return QDialog.Accepted

        with patch.object(CopyFillDialog, "exec", adjust_gaps):
            click(dialog.fill_settings_button)
        by_gap = dialog.state["groups"][0]["areas"]
        self.assertEqual(len(by_gap), 26)
        self.assertAlmostEqual(by_gap[2][0], .18)
        self.assertAlmostEqual(by_gap[6][1], .19)
        with patch.object(CopyFillDialog, "exec", return_value=QDialog.Rejected):
            click(dialog.fill_settings_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], by_gap)
        click(dialog.undo_area_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], revised)
        click(dialog.undo_area_button)
        self.assertEqual(dialog.state["groups"][0]["areas"], first)
        click(dialog.cancel_area_button)
        self.assertEqual(dialog.state["groups"], [])

    def test_4_5_care_area_edit_cancel_restores_previous_definition(self):
        dialog = self.show_dialog(CareAreasDialog())
        click(visible_button(dialog, "CA"))
        dialog._area_added([0.1, 0.1, 0.2, 0.2])
        dialog.fill_configuration = {"mode": "counts", "rows": 2, "columns": 2}
        dialog.canvas.set_stage_position(.6, .6)
        click(dialog.fill_button)
        self.assertTrue(dialog.undo_button.isEnabled())
        self.assertEqual(len(dialog.state["groups"]), 1)
        self.assertTrue(dialog.cancel_area_button.isEnabled())

        click(dialog.cancel_area_button)

        self.assertEqual(dialog.state["groups"], [])
        self.assertFalse(dialog.undo_button.isEnabled())
        self.assertFalse(dialog.redo_button.isEnabled())
        self.assertIsNone(dialog.last_fill)
        self.assertFalse(dialog.canvas.drawing_enabled)
        self.assertFalse(dialog.cancel_area_button.isEnabled())

    def test_care_area_edit_locks_group_buttons_redraws_and_cancels(self):
        dialog = self.show_dialog(CareAreasDialog())
        click(dialog.group_buttons["Entire Die"])
        self.assertEqual(dialog.state["groups"][0]["areas"], [[0, 0, 1, 1]])
        dialog.groups.item(0, 0).setText("Logic")
        self.assertEqual(dialog.advanced_groups.item(0, 0).text(), "Logic")
        original = deepcopy(dialog.state["groups"])
        for cancel in (True, False):
            click(dialog.group_buttons["Edit"])
            self.assertTrue(dialog.canvas.drawing_enabled)
            for button in [*dialog.group_buttons.values(), dialog.more_button,
                           dialog.promote_button, dialog.demote_button]:
                self.assertFalse(button.isEnabled())
            canvas = dialog.canvas
            center = canvas.rect().center()
            start = type(center)(center.x() // 2, center.y() // 2)
            QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, center)
            self.assertEqual(len(dialog.state["groups"][0]["areas"]), 1)
            self.assertAlmostEqual(dialog.state["groups"][0]["areas"][0][2], .25, delta=.01)
            click(dialog.cancel_area_button if cancel else dialog.finish_area_button)
            self.assertEqual(dialog.state["groups"] == original, cancel)
            self.assertTrue(dialog.group_buttons["Edit"].isEnabled())

    def test_care_area_advanced_shared_fields_and_per_test_pda(self):
        state = {
            "thresholds": [{"name": "R1"}, {"name": "R2"}],
            "groups": [
                {"name": "Logic", "kind": "CA", "threshold": "R1", "areas": [[0, 0, 1, 1]]},
                {"name": "Border", "kind": "DCA", "areas": [[0, 0, .1, .1]]},
            ],
        }
        tests = [default_test(1), default_test(2)]
        for test in tests:
            test["care_areas"] = deepcopy(state)
        page = self.show_dialog(TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True))
        page.setAttribute(Qt.WA_DeleteOnClose)
        page._select_test(1)
        page._care_areas()
        dialog = page.care_area_page
        basic, advanced = dialog.groups, dialog.advanced_groups
        basic.selectRow(0)
        dialog.group_tabs.setCurrentWidget(advanced)
        process_events()
        self.assertGreater(dialog.group_tabs.tabBar().y(), advanced.height())
        self.assertEqual(advanced.currentRow(), 0)
        self.assertEqual(advanced.editTriggers(), basic.editTriggers())
        advanced.item(0, 0).setText("  Memory  ")
        for table in (basic, advanced):
            self.assertEqual(table.item(0, 0).text(), "Memory")
            self.assertEqual(table.item(0, 0).toolTip(), "Memory")
            self.assertFalse(table.cellWidget(1, 1).isEnabled())
            self.assertEqual(table.cellWidget(1, 1).currentText(), "Do Not Inspect")
        threshold = advanced.cellWidget(0, 1)
        self.assertEqual([threshold.itemText(i) for i in range(threshold.count())],
                         ["R1", "R2", "Do Not Inspect"])
        select_combo(threshold, "R2")
        self.assertEqual(basic.cellWidget(0, 1).currentText(), "R2")
        self.assertEqual(dialog.state["groups"][0]["threshold"], "R2")
        pda = advanced.cellWidget(0, 2)
        self.assertEqual(pda.currentText(), "Exclude")
        select_combo(pda, "Include")
        self.assertEqual(advanced.cellWidget(1, 2).currentText(), "Exclude")
        dialog._area_selected(1)
        self.assertEqual(advanced.currentRow(), 1)
        dialog.group_tabs.setCurrentWidget(basic)
        self.assertEqual(basic.currentRow(), 1)
        basic.item(0, 0).setText("Core")
        self.assertEqual(advanced.item(0, 0).text(), "Core")
        basic.cellWidget(0, 1).setCurrentText("R1")
        self.assertEqual(threshold.currentText(), "R1")
        click(dialog.finish_button)

        saved = page.tests[1]["care_areas"]
        self.assertEqual(saved["groups"][0]["name"], "Core")
        page._care_areas()
        reopened = page.care_area_page
        reopened.group_tabs.setCurrentWidget(reopened.advanced_groups)
        self.assertEqual(reopened.advanced_groups.cellWidget(0, 2).currentText(), "Include")
        reopened.advanced_groups.cellWidget(0, 2).setCurrentText("Exclude")
        click(reopened.cancel_button)
        self.assertTrue(page.tests[1]["care_areas"]["groups"][0]["pda_care_area"])
        page._select_test(0)
        page._care_areas()
        other = page.care_area_page
        self.assertEqual(other.advanced_groups.cellWidget(0, 2).currentText(), "Exclude")
        self.assertEqual(other.groups.item(0, 0).text(), "Logic")
        click(other.cancel_button)

    def test_care_area_sensitivity_inline_name_and_parameters(self):
        dialog = self.show_dialog(CareAreasDialog({
            "thresholds": [{"name": "R1", "threshold": 52}, {"name": "R2"}],
            "expansion_order": ["R2", "R1"],
            "groups": [{"kind": "CA", "name": "Core", "threshold": "R1", "areas": []}],
        }))
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        table, buttons = dialog.thresholds, dialog.threshold_buttons
        self.assertEqual(table.columnCount(), 1)
        self.assertEqual(table.horizontalHeaderItem(0).text(), "Name")
        self.assertFalse(table.item(0, 0).icon().isNull())
        self.assertTrue(all(not button.icon().isNull() for button in buttons.values()))
        self.assertFalse(buttons["Delete"].isEnabled())

        dialog.groups.selectRow(0)
        dialog._copy_group()
        dialog.canvas.history.append(deepcopy(dialog.state["groups"]))
        table.setCurrentCell(0, 0)
        table.setFocus()
        QTest.keyClicks(table, "F")
        QTest.keyClicks(table.focusWidget(), "ine")
        QTest.keyClick(table.focusWidget(), Qt.Key_Return)
        process_events()
        self.assertEqual(dialog.state["thresholds"][0], {"name": "Fine", "threshold": 52})
        self.assertEqual(dialog.state["expansion_order"], ["R2", "Fine"])
        self.assertEqual(dialog.state["groups"][0]["threshold"], "Fine")
        self.assertEqual(dialog.group_clipboard[0]["threshold"], "Fine")
        self.assertEqual(dialog.canvas.history[0][0]["threshold"], "Fine")
        for grid in (dialog.groups, dialog.advanced_groups):
            self.assertEqual(grid.cellWidget(0, 1).currentText(), "Fine")

        with patch.object(QMessageBox, "warning") as warning:
            for invalid in ("  ", " R2 ", "Do Not Inspect"):
                table.item(0, 0).setText(invalid)
                self.assertEqual(table.item(0, 0).text(), "Fine")
            self.assertEqual(warning.call_count, 3)

        def edit_parameters(editor):
            self.assertEqual(editor.windowTitle(), "Sensitivity Parameters")
            self.assertEqual(editor.name.text(), "Fine")
            editor.name.setText("Core Region")
            editor.threshold.setValue(67)
            editor._accept()
            return editor.result()

        with patch.object(ThresholdDialog, "exec", edit_parameters):
            click(buttons["Edit"])
        self.assertEqual(dialog.state["thresholds"][0]["threshold"], 67)
        self.assertEqual(dialog.state["expansion_order"], ["R2", "Core Region"])
        self.assertEqual(dialog.advanced_groups.cellWidget(0, 1).currentText(), "Core Region")
        dialog._finish(False)
        self.assertEqual(dialog.result_state["groups"][0]["threshold"], "Core Region")

    def test_care_area_full_sensitivity_shared_with_tests_and_cancel(self):
        page = self.show_dialog(TestsSetupDialog(
            [default_test(1), default_test(2)], wafer_loaded=True, wafer_aligned=True))
        page.setAttribute(Qt.WA_DeleteOnClose)
        page.tests[0]["feature_vector_version"] = "2.0"
        original = deepcopy(page.tests)

        def edit(editor):
            self.assertIsInstance(editor, SensitivityDialog)
            self.assertEqual(editor.tabs.currentWidget(), editor.tabs.widget(1))
            self.assertEqual(editor._selected_region(), "R1")
            editor.algorithm.setCurrentText("HLAT")
            editor.algorithm_matrix.item(0, 4).setText("63.5")
            editor.enable_remap.setChecked(True)
            editor.segmentation_table.cellWidget(1, 0).setChecked(True)
            editor._upgrade_fx_version()
            editor._finish()
            return editor.result()

        for cancel in (True, False):
            page._care_areas()
            care = page.care_area_page
            care._entire_die()
            click(care.threshold_buttons["New"])
            with patch.object(SensitivityDialog, "exec", edit):
                click(care.threshold_buttons["Edit"])
            self.assertEqual(page.tests, original)
            care.thresholds.item(1, 0).setText("Logic")
            self.assertNotIn("R1", care.test_parameters["sensitivity"]["regions"])
            if cancel:
                click(care.cancel_button)
                self.assertEqual(page.tests, original)
            else:
                click(care.overwrite_finish_button)

        for key in ("sensitivity", "segmentation", "feature_vector_version"):
            self.assertEqual(page.tests[1][key], original[1][key])
        self.assertEqual(page.tests[0]["feature_vector_version"], "3.0A")

        def verify(editor):
            editor._select_region("Logic")
            self.assertEqual(editor.algorithm_matrix.item(0, 4).text(), "63.5")
            self.assertTrue(editor.enable_remap.isChecked())
            self.assertTrue(editor.segmentation_table.cellWidget(1, 0).isChecked())
            editor._select_region("Default")
            self.assertEqual(editor.algorithm_matrix.item(0, 4).text(), "45")
            self.assertFalse(editor.enable_remap.isChecked())
            editor.algorithm_matrix.item(0, 4).setText("99")
            editor.reject()
            return editor.result()

        saved = deepcopy(page.tests)
        with patch.object(SensitivityDialog, "exec", verify):
            page._sensitivity_setup()
            page._care_areas()
            care = page.care_area_page
            care.thresholds.selectRow(1)
            click(care.threshold_buttons["Edit"])
            self.assertEqual(care.test_parameters["sensitivity"], saved[0]["sensitivity"])
            click(care.cancel_button)
        self.assertEqual(page.tests, saved)

    def test_care_area_sensitivity_limit_assignment_and_delete(self):
        dialog = self.show_dialog(CareAreasDialog({
            "thresholds": [{"name": f"R{i}"} for i in range(1, 33) if i != 2],
            "groups": [{"kind": "CA", "name": "Core", "threshold": "R1", "areas": []}],
        }))
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        table, buttons = dialog.thresholds, dialog.threshold_buttons
        click(buttons["New"])
        self.assertEqual(table.rowCount(), 32)
        self.assertEqual(table.currentItem().text(), "R2")
        self.assertFalse(buttons["New"].isEnabled())
        self.assertTrue(buttons["Delete"].isEnabled())
        self.assertEqual(dialog.state["expansion_order"][-1], "R2")

        def edit_last(editor):
            self.assertEqual(editor.region_selector.count(), 32)
            self.assertEqual(editor.region_selector.currentIndex(), 31)
            self.assertEqual(editor._selected_region(), "R2")
            editor.enable_remap.setChecked(True)
            editor._finish()
            return editor.result()

        with patch.object(SensitivityDialog, "exec", edit_last):
            click(buttons["Edit"])
        sensitivity = dialog.test_parameters["sensitivity"]
        self.assertTrue(sensitivity["regions"]["R2"]["enable_remap"])
        dialog.advanced_groups.cellWidget(0, 1).setCurrentText("R2")
        self.assertFalse(buttons["Delete"].isEnabled())
        dialog.groups.cellWidget(0, 1).setCurrentText("R3")
        self.assertTrue(buttons["Delete"].isEnabled())
        table.selectRow(0)
        self.assertFalse(buttons["Delete"].isEnabled())
        table.selectRow(31)
        click(buttons["Delete"])
        self.assertTrue(buttons["New"].isEnabled())
        self.assertEqual(table.rowCount(), 31)
        self.assertNotIn("R2", dialog.state["expansion_order"])
        self.assertNotIn("R2", sensitivity["regions"])
        self.assertNotIn("R2", sensitivity["decoupled_cf"])
        self.assertNotIn("R2", dialog.test_parameters["segmentation"]["regions"])
        for grid in (dialog.groups, dialog.advanced_groups):
            self.assertEqual(grid.cellWidget(0, 1).findText("R2"), -1)
        table.clearSelection()
        self.assertFalse(buttons["Edit"].isEnabled())
        self.assertFalse(buttons["Delete"].isEnabled())

    def test_care_area_priority_threshold_and_visibility(self):
        state = {
            "groups": [dict(name=name, kind="CA", threshold=name, cag_code=code,
                            areas=[[0, 0, 1, 1]]) for code, name in enumerate(("R1", "R2"), 1)],
            "thresholds": [{"name": "R1"}, {"name": "R2"}],
        }
        dialog = self.show_dialog(CareAreasDialog(state))
        table = dialog.groups
        for col in (2, 6):
            self.assertFalse(table.item(0, col).flags() & Qt.ItemIsEditable)

        def check_result(expected, code):
            test = {"care_areas": dialog.state, "sensitivity": {"regions": {
                name: {"algorithms": {name: {"run": True}}} for name in ("R1", "R2")}}}
            rows, _ = apply_sensitivity_settings([{"x": 0, "y": 0, "id": 1}], [test])
            self.assertEqual(rows[0]["threshold_region"], expected)
            self.assertEqual(rows[0]["detection_algorithms"], [expected])
            self.assertEqual(rows[0]["cag_code"], code)

        check_result("R1", 1)
        canvas = dialog.canvas
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, canvas.rect().center())
        self.assertEqual(dialog.active_group, 0)
        self.assertFalse(dialog.promote_button.isEnabled())
        click(dialog.demote_button)
        self.assertEqual(dialog.active_group, 1)
        self.assertFalse(dialog.demote_button.isEnabled())
        check_result("R2", 2)
        table.item(0, 4).setText("35")
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         table.visualItemRect(table.item(0, 5)).center())
        self.assertEqual([index for index, _ in canvas._visible_groups()], [1])
        check_result("R2", 35)
        table.item(0, 3).setCheckState(Qt.Unchecked)
        check_result("R1", 1)
        table.item(0, 3).setCheckState(Qt.Checked)
        self.assertEqual(len(list(canvas._visible_groups())), 2)
        table.cellWidget(0, 1).setCurrentText("R1")
        self.assertEqual(dialog.advanced_groups.item(0, 1).text(), "R1")
        check_result("R1", 35)

    def test_care_area_import_gds_registration_and_more_actions(self):
        dialog = self.show_dialog(CareAreasDialog())
        path = Path(self.temp.name) / "groups.json"
        path.write_text('{"format":"Puma GDS2CA Component","id":"g1","groups":'
                        '[{"name":"Logic","cag_code":12,"areas":[[0.1,0.3,0.4,0.5]]}]}')
        def choose_component(importer):
            importer.path.setText(str(path))
            importer.groups_by_step = {"Current Step": ["Logic"]}
            importer._populate_groups("Current Step")
            return QDialog.Accepted
        with patch.object(CareAreaImportDialog, "exec", choose_component):
            click(dialog.group_buttons["Import"])
        group = dialog.state["groups"][0]
        self.assertEqual(group["areas"], [[.1, .3, .4, .5]])
        self.assertEqual(dialog.groups.item(0, 2).text(), "VR")
        self.assertEqual(group["cag_code"], 12)
        self.assertFalse(dialog.more_actions["Re-Register"].isEnabled())
        self.assertFalse(dialog.more_actions["Verify Group"].isEnabled())
        with patch("puma_ui.modules.inspection_tests.care_areas.RegisterCareAreaGroupDialog") as reg:
            reg.return_value.exec.return_value = QDialog.Accepted
            reg.return_value.result_registration = {"site": [.2, .3]}
            click(dialog.group_buttons["Register"])
            self.assertEqual(dialog.groups.item(0, 2).text(), "V")
            self.assertTrue(dialog.more_actions["Re-Register"].isEnabled())
            self.assertTrue(dialog.more_actions["Verify Group"].isEnabled())
            dialog.more_actions["Re-Register"].trigger()
            self.assertEqual(reg.call_count, 2)
            self.assertEqual(group["areas"], [[.2, .3, .4, .5]])
        dialog.more_actions["Mark Group as Verified"].trigger()
        self.assertTrue(group["verified"])
        self.assertEqual(dialog.groups.item(0, 2).text(), "OK")
        click(dialog.group_buttons["Entire Die"])
        self.assertFalse(dialog.more_actions["Re-Register"].isEnabled())
        self.assertFalse(dialog.group_buttons["Register"].isEnabled())

    def _choose_group_action(self, dialog, label, row=0, enabled=True):
        table = dialog.groups
        point = table.visualItemRect(table.item(row, 2)).center() if table.rowCount() else table.rect().center()
        seen = {}

        def choose():
            menu = QApplication.activePopupWidget()
            for action in menu.actions():
                seen[action.text()] = action.isEnabled()
                if action.text() == label and action.isEnabled():
                    QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())
                    return
            menu.close()

        QTimer.singleShot(20, choose)
        dialog._show_group_menu(point)
        self.assertEqual(seen.get(label), enabled)

    def test_care_area_mark_verified_does_not_grant_registration(self):
        dialog = self.show_dialog(CareAreasDialog({"groups": [
            {"name": "A", "kind": "CA", "areas": [[0, 0, 1, 1]]},
            {"name": "B", "kind": "Imported", "areas": [[.1, .2, .3, .4]],
             "registered": False, "verified": False},
        ]}))
        dialog.groups.selectRow(0)
        self._choose_group_action(dialog, "Mark Group as Verified", row=1)
        self.assertEqual(dialog.groups.item(1, 2).text(), "R")
        self.assertFalse(dialog.state["groups"][1]["registered"])
        self.assertTrue(dialog.state["groups"][1]["verified"])
        self._choose_group_action(dialog, "Mark Group as Verified", row=1, enabled=False)
        test = dict(default_test(1), care_areas=dialog.state)
        self.assertTrue(any("Registration required" in reason for reason in validate_test(test)))
        with patch("puma_ui.modules.inspection_tests.care_areas.RegisterCareAreaGroupDialog") as reg:
            reg.return_value.exec.return_value = QDialog.Accepted
            reg.return_value.result_registration = {"site": [.1, .2]}
            click(dialog.group_buttons["Register"])
        self.assertEqual(dialog.groups.item(1, 2).text(), "OK")
        self.assertFalse(any("Registration required" in reason for reason in validate_test(test)))

    def test_care_area_component_registration_belongs_to_source_recipe(self):
        source = self.store.new_recipe()
        test = default_test(1)
        test.update(status="Valid", light_trained=True)
        test["care_areas"]["groups"] = [{
            "name": "Logic", "kind": "CA", "areas": [[.1, .1, .7, .7]],
            "registered": True, "verified": True, "status": "OK", "registration": {"site": [.1, .1]},
        }]
        self.store.save_component_bundle("Logic bundle", source, {"Test 1": test})
        for target, expected in ((self.store.new_recipe(), "VR"), (source, "OK")):
            dialog = self.show_dialog(InsertComponentDialog(self.store, target))
            dialog._add_test()
            row = dialog._component_names().index("Test 1")
            dialog.component_combos[row].setCurrentText("Logic bundle")
            dialog._insert()
            imported = dialog.result_recipe["tests"][0]
            editor = self.show_dialog(CareAreasDialog(imported["care_areas"]))
            editor.groups.selectRow(0)
            self.assertEqual(editor.groups.item(0, 2).text(), expected)
            self.assertEqual(editor.group_buttons["Register"].isEnabled(), expected == "VR")
            self.assertEqual("registration" in editor.state["groups"][0], expected == "OK")
            if expected == "VR":
                self.assertEqual(imported["status"], "Incomplete")
                self.assertFalse(imported["light_trained"])
        self.assertTrue(test["care_areas"]["groups"][0]["verified"])

    def test_care_area_minimum_size_per_axis_and_restore_status(self):
        dialog = self.show_dialog(CareAreasDialog({
            "die_size_um": [1000, 2000], "border": {"x": 5, "y": 20},
            "groups": [{"name": "A", "kind": "Imported", "registered": True, "verified": False,
                        "areas": [[.1, .1, .01, .02], [.2, .2, .5, .5]]}],
        }))
        group = dialog.state["groups"][0]
        self.assertEqual(dialog.groups.item(0, 2).text(), "V")
        for axis in ("x", "y"):
            dialog.state["border"][axis] += .01
            dialog._refresh()
            self.assertEqual(dialog.groups.item(0, 2).text(), "T")
            self.assertIn("Verification required", dialog.groups.item(0, 2).toolTip())
            self.assertTrue(any("too small" in reason for reason in
                                validate_test(dict(default_test(1), care_areas=dialog.state))))
            dialog.state["border"][axis] -= .01
            dialog._refresh()
            self.assertEqual(dialog.groups.item(0, 2).text(), "V")
            self.assertTrue(group["registered"])
            self.assertFalse(group["verified"])

    def test_care_area_context_visibility_and_delete_confirmation(self):
        dialog = self.show_dialog(CareAreasDialog({"groups": [
            {"name": "A", "areas": []}, {"name": "B", "areas": [], "enabled": False},
        ]}))
        self._choose_group_action(dialog, "Hide All")
        self.assertFalse(list(dialog.canvas._visible_groups()))
        dialog.show_care_areas_action.setChecked(False)
        self._choose_group_action(dialog, "Show All")
        self.assertEqual(len(list(dialog.canvas._visible_groups())), 2)
        self.assertFalse(dialog.state["groups"][1]["enabled"])
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]) as ask:
            self._choose_group_action(dialog, "Delete All Groups")
            self.assertEqual(dialog.groups.rowCount(), 2)
            self._choose_group_action(dialog, "Delete All Groups")
            self.assertEqual(dialog.groups.rowCount(), 0)
            self._choose_group_action(dialog, "Delete All Groups", enabled=False)
            self.assertEqual(ask.call_count, 2)

    def test_4_5_import_table_has_registered_status_and_page_break_grouping(self):
        importer = self.show_dialog(CareAreaImportDialog("Random"))
        self.assertEqual(importer.groups.columnCount(), 3)
        self.assertEqual(importer.groups.horizontalHeaderItem(2).text(), "Registered")
        click(visible_button(importer, "Cancel"))

        groups = [
            {"name": "PB H1", "kind": "Horizontal Page Break", "areas": [[0.1, 0.1, 0.2, 0.01]]},
            {"name": "PB H2", "kind": "Horizontal Page Break", "areas": [[0.1, 0.2, 0.2, 0.02]]},
        ]
        sorting = self.show_dialog(PageBreakSortingDialog(groups, [0, 1]))
        self.assertEqual(sorting.assignment_table.rowCount(), 2)
        sorting.assignment_table.item(1, 4).setText("1")
        click(visible_button(sorting, "Update"))
        self.assertTrue(sorting.isVisible())
        self.assertEqual(len(sorting.result_groups), 1)
        click(visible_button(sorting, "OK"))
        self.assertEqual(sorting.result(), QDialog.Accepted)
        self.assertEqual(set(sorting.group_numbers().values()), {1})
        combined = combine_page_break_groups(groups, [0, 1], sorting.group_numbers())
        self.assertEqual(len(combined), 1)
        self.assertEqual(combined[0]["name"], "Horizontal Page Break 1")
        self.assertEqual(len(combined[0]["areas"]), 2)
        separated = combine_page_break_groups(groups, [0, 1], {0: 1, 1: 2})
        self.assertEqual(len(separated), 2)

    def test_4_7_segmentation_image_tools_and_finish_sequence(self):
        dialog = self.show_dialog(SegmentationImageGrabDialog([]))
        with patch(
            "puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning"
        ) as warning:
            click(visible_button(dialog, "Finish"))
        warning.assert_called_once()
        click(visible_button(dialog, "Mark New Site"))
        click(visible_button(dialog, "Grab Images"))
        wait_for_image_grab(dialog)
        select_combo(dialog.image_channel, "Channel 3")
        select_combo(dialog.image_mode, "Overlay")
        dialog.image_zoom.setValue(175)
        click(dialog.measure)
        self.assertIn("Channel 3", dialog.images.text())
        self.assertIn("Zoom 175%", dialog.images.text())
        self.assertIn("Distance", dialog.images.text())
        click(visible_button(dialog, "Finish"))
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_selected_test_header_uses_magenta_and_add_keeps_existing_numbers(self):
        from puma_ui.qt_compat import QLineEdit

        first = default_test(1)
        first["name"] = "Keep Me"
        third = default_test(3)
        dialog = TestsSetupDialog([first, third])
        name_row = next(index for index, row in enumerate(dialog.PARAMETER_ROWS) if row[1] == "name")
        name_cell = dialog.matrix.cellWidget(name_row, 1)
        self.assertIsInstance(name_cell, QLineEdit)
        self.assertNotIn("FF00FF", name_cell.styleSheet().upper())
        self.assertEqual(dialog.matrix.horizontalHeaderItem(1).text(), "Test 1")
        self.assertEqual(name_cell.text(), "Keep Me")
        self.assertEqual(dialog.matrix.horizontalHeader().selected_section, 1)
        dialog._select_test(1)
        self.assertEqual(dialog.current_test, 1)
        self.assertEqual(dialog.matrix.horizontalHeader().selected_section, 2)
        self.assertNotIn("FF00FF", dialog.matrix.cellWidget(name_row, 2).styleSheet().upper())
        dialog.copy_current_test()
        self.assertEqual(dialog.test_clipboard["name"], "Test 3")
        dialog.matrix.horizontalHeader().sectionClicked.emit(1)
        self.assertEqual(dialog.current_test, 0)
        self.assertEqual(dialog.matrix.horizontalHeader().selected_section, 1)
        dialog._add_test()
        self.assertEqual([item["name"] for item in dialog.tests], ["Keep Me", "Test 3", "Test 4"])
        self.assertEqual(dialog.current_test, 0)
        self.assertEqual(dialog.matrix.horizontalHeader().selected_section, 1)


if __name__ == "__main__":
    unittest.main()

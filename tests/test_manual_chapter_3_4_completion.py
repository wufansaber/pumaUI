from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from puma_ui.modules.inspection_tests.care_areas import (
    CareAreaImportDialog,
    CareAreasDialog,
    PageBreakSortingDialog,
    combine_page_break_groups,
)
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test, validate_test
from puma_ui.modules.inspection_tests.measuring_tape import TapeReading
from puma_ui.modules.inspection_tests.segmentation import SegmentationImageGrabDialog
from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.recipe_lifecycle import InsertComponentDialog, OverwriteConfirmationDialog, SaveInspectionDialog
from puma_ui.modules.run_control.models import apply_sensitivity_settings, lot_result_name_limit
from puma_ui.modules.select_inspection.dialog import DeleteRecipeConfirmationDialog
from puma_ui.qt_compat import QApplication, QComboBox, QDialog, QMenu, QMessageBox, Qt, QTimer
from puma_ui.recipe_store import RecipeStore

from manual_ui_helpers import QTest, click, process_events, select_combo, visible_button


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
        self.assertFalse(dialog.start_area_button.isEnabled())
        self.assertTrue(dialog.finish_area_button.isEnabled())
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
        self.assertTrue(dialog.start_area_button.isEnabled())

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

    def test_4_5_care_area_edit_cancel_restores_previous_definition(self):
        dialog = self.show_dialog(CareAreasDialog())
        click(visible_button(dialog, "CA"))
        dialog._area_added([0.1, 0.1, 0.2, 0.2])
        dialog.fill_configuration = {"rows": 2, "columns": 2, "gap_x": .02, "gap_y": .02}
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
        click(sorting.combine_groups)
        sorting.assignment_table.cellWidget(1, 1).setValue(1)
        click(visible_button(sorting, "Update"))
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

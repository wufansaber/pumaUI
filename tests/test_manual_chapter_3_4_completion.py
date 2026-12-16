from __future__ import annotations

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
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.segmentation import SegmentationImageGrabDialog
from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.recipe_lifecycle import OverwriteConfirmationDialog, SaveInspectionDialog
from puma_ui.modules.run_control.models import lot_result_name_limit
from puma_ui.modules.select_inspection.dialog import DeleteRecipeConfirmationDialog
from puma_ui.qt_compat import QApplication, QComboBox, QDialog, QMenu, QMessageBox, Qt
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
            dialog.finish_area_button,
            dialog.cancel_area_button,
        ):
            self.assertFalse(button.icon().isNull(), button.text())
        self.assertTrue(dialog.no_fill_button.icon().isNull())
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
        click(dialog.finish_area_button)
        self.assertFalse(canvas.drawing_enabled)
        self.assertTrue(dialog.start_area_button.isEnabled())

        click(dialog.measure_button)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(canvas, end, 20)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, end)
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
        self.assertEqual(len(dialog.state["groups"]), 1)
        self.assertTrue(dialog.cancel_area_button.isEnabled())

        click(dialog.cancel_area_button)

        self.assertEqual(dialog.state["groups"], [])
        self.assertFalse(dialog.canvas.drawing_enabled)
        self.assertFalse(dialog.cancel_area_button.isEnabled())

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

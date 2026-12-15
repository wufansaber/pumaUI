from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.recipe_lifecycle import RecipeHistoryDialog
from puma_ui.modules.select_inspection.dialog import OpenInspectionRecipeDialog
from puma_ui.qt_compat import QApplication, QDialog, QPrinter
from puma_ui.recipe_store import HISTORY_COLUMNS, RecipeStore


class RecipeHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = RecipeStore(Path(temp.name) / "recipes.json")

    def test_comment_log_retains_operator_metadata_and_multiline_notes(self):
        self.store.update_preferences({"system_admin": {"security": {"current_user": "Alice"}}})
        recipe = self.store.save_recipe({
            "inspection": "Test1", "tool_id": "0000", "software_version": "9.7.072",
            "optics_type": "Camera", "optics_subtype": "BrightField", "comments": "Initial",
        })
        self.store.update_preferences({"system_admin": {"security": {"current_user": "Bob"}}})
        note = "Step 2: X < 12 & Y > 3\nCheck focus."
        recipe.update(comments=note, optics_subtype="DarkField")
        recipe = self.store.save_recipe(recipe, event="Save Inspection")
        reloaded = RecipeStore(self.store.path)
        dialog = RecipeHistoryDialog(reloaded, recipe=recipe)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "Recipe History for Test1")
        self.assertEqual(dialog.table.columnCount(), 9)
        self.assertEqual(dialog.rows[0][2:], ("0000", "9.7.072", "Camera", "BrightField",
                                             "Alice", "Created", "Initial"))
        self.assertEqual(dialog.rows[1][5:], ("DarkField", "Bob", "Modified", note))
        self.assertEqual(dialog.table.item(1, 8).text(), note)
        self.assertIn(note, dialog._history_document().toPlainText())
        log = (Path(recipe["path"]) / "History.Log").read_text(encoding="utf-8")
        self.assertIn("\t".join(HISTORY_COLUMNS), log)
        self.assertIn(note, log)
        self.assertIn("Alice\tCreated", log)
        self.assertIn("Bob\tModified", log)

    def test_logs_picker_reads_only_the_selected_recipe_without_loading_it(self):
        first = self.store.save_recipe(dict(inspection="Same", device="A", step="1", comments="First"))
        second = self.store.save_recipe(dict(inspection="Same", device="B", step="1", comments="Second"))
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.app.processEvents()
        self.addCleanup(window.deleteLater)
        window._set_current_recipe(dict(first, dirty=True))
        current = deepcopy(window.current_recipe)
        log = Path(second["path"]) / "History.Log"
        before = (log.read_bytes(), log.stat().st_mtime_ns, self.store.path.read_bytes())

        def pick(picker):
            self.assertEqual(picker.windowTitle(), "Open Inspection")
            self.assertTrue(picker.delete_button.isHidden())
            picker._refresh_recipes()
            picker._select_device_step("B", "1")
            picker._open_selected()
            return picker.result()

        with patch.object(OpenInspectionRecipeDialog, "exec", pick), patch.object(
            RecipeHistoryDialog, "exec", return_value=QDialog.Accepted
        ):
            history = window.open_system_log("recipe")
        self.assertEqual([row[-1] for row in history.rows], ["Second"])
        self.assertEqual(current, window.current_recipe)
        self.assertEqual(before, (log.read_bytes(), log.stat().st_mtime_ns, self.store.path.read_bytes()))
        with patch.object(OpenInspectionRecipeDialog, "exec", return_value=QDialog.Rejected):
            self.assertIsNone(window.open_system_log("recipe"))

    def test_legacy_rows_have_no_invented_metadata_and_empty_history_is_supported(self):
        recipe = self.store.new_recipe()
        empty = RecipeHistoryDialog(self.store, recipe=recipe)
        self.addCleanup(empty.deleteLater)
        self.assertFalse(empty.rows)
        self.store._data["history"].append({
            "device": recipe["device"], "step": recipe["step"], "inspection": recipe["inspection"],
            "event": "Save Inspection", "detail": "Legacy data",
        })
        dialog = RecipeHistoryDialog(self.store, recipe=recipe)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.rows[0][2:7], ("—",) * 5)
        self.assertEqual(dialog.rows[0][-2:], ("Save Inspection", "Legacy data"))

    def test_print_cancel_and_full_document_output(self):
        recipe = self.store.new_recipe()
        for index in range(60):
            self.store.record_history("Modified", recipe, f"Note{index:03d}", persist=False)
        dialog = RecipeHistoryDialog(self.store, recipe=recipe)
        self.addCleanup(dialog.deleteLater)
        with patch("puma_ui.modules.recipe_lifecycle.dialogs.QPrintDialog") as options:
            options.return_value.exec.return_value = QDialog.Rejected
            with patch.object(dialog, "_history_document") as document:
                dialog.print_button.click()
                document.assert_not_called()
            printer = QPrinter(QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.PdfFormat)
            target = self.store.path.with_name("history.pdf")
            printer.setOutputFileName(str(target))
            options.return_value.exec.return_value = QDialog.Accepted
            with patch("puma_ui.modules.recipe_lifecycle.dialogs.QPrinter", return_value=printer):
                dialog.print_button.click()
        self.assertTrue(target.read_bytes().startswith(b"%PDF"))
        text = dialog._history_document().toPlainText()
        for index in range(60):
            self.assertIn(f"Note{index:03d}", text)

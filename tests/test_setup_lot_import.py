from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.defect_data.dialogs import (
    SaveImportedLotResultDialog, SelectDefectDataDialog, SelectImportedWaferDialog,
    SelectLotResultsDialog,
)
from puma_ui.qt_compat import QApplication, QDialog, QFileDialog, QMessageBox
from puma_ui.recipe_store import RecipeStore


TWO_WAFERS = """FileVersion 1 1;
LotID SOURCE;
DeviceID Device1;
StepID Metal;
SetupID Sample;
WaferID W01;
Slot 3;
DefectRecordSpec 8 DEFECTID XREL YREL XINDEX YINDEX TEST CLASSCODE DSIZE;
DefectList 2
7 125 250 3 4 1 12 0.800
8 350 210 3 4 2 18 0.650
;
WaferID W02;
Slot 5;
DefectList 1
7 400 500 3 4 2 45 0.800
;
EndOfFile;
"""


class SetupLotImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = RecipeStore(self.root / "recipes.json")
        self.path = self.root / "input.001"
        self.path.write_text(TWO_WAFERS, encoding="utf-8")
        self.old = {"name": "Previous", "wafer_id": "W00", "defects": [{"id": 1}]}
        self.dialog = SelectDefectDataDialog(self.old, store=self.store)
        self.addCleanup(self.dialog.deleteLater)

    def convert(self, pick):
        def save(dialog):
            dialog.name_edit.setText("SavedLot")
            dialog._open()
            return dialog.result()

        with patch.dict(os.environ, PUMA_KLARF_DIR=""), patch.object(
            QFileDialog, "getOpenFileName", return_value=(str(self.path), "")
        ) as opened, patch.object(SaveImportedLotResultDialog, "exec", save), patch.object(
            SelectImportedWaferDialog, "exec", pick
        ):
            self.dialog._import_klarf()
        self.assertEqual(Path(opened.call_args.args[2]), self.root / "KlarfDir")
        self.assertTrue(all(button.isEnabled() for button in self.dialog.commands))

    def test_save_before_selection_and_reopen_each_wafer(self):
        def pick(dialog):
            self.assertEqual(len(RecipeStore(self.store.path).result_summaries()), 2)
            self.assertEqual(dialog.table.rowCount(), 2)
            self.assertEqual([dialog.table.item(0, i).text() for i in range(5)],
                             ["3", "2", "W01", "1", "1"])
            dialog.table.selectRow(1)
            self.assertEqual(dialog.slot_edit.text(), "5")
            self.assertEqual([dialog.table.item(1, i).text() for i in range(5)],
                             ["5", "1", "W02", "0", "1"])
            dialog._accept()
            return dialog.result()

        self.convert(pick)
        attached = self.dialog.attached_data
        self.assertEqual(attached["name"], "SavedLot")
        self.assertEqual(attached["source_lot_id"], "SOURCE")
        self.assertEqual(attached["wafer_id"], "W02")
        self.assertEqual([d["class_code"] for d in attached["defects"]], [45])
        self.path.unlink()
        self.dialog.store = RecipeStore(self.store.path)

        def open_lot(picker):
            self.assertEqual(picker.table.rowCount(), 1)
            self.assertEqual(picker.wafer_table.rowCount(), 2)
            picker.wafer_table.selectRow(0)
            picker._open()
            return picker.result()

        with patch.object(SelectLotResultsDialog, "exec", open_lot):
            self.dialog._select_lot()
        reopened = self.dialog.attached_data
        self.assertEqual(reopened["name"], "SavedLot")
        self.assertEqual(reopened["wafer_id"], "W01")
        self.assertEqual([d["class_code"] for d in reopened["defects"]], [12, 18])
        self.assertEqual(reopened["source_defect_columns"], attached["source_defect_columns"])

    def test_cancel_wafer_keeps_saved_lot_and_old_attachment(self):
        self.convert(lambda _dialog: QDialog.Rejected)
        self.assertFalse(self.dialog.changed)
        self.assertEqual(self.dialog.attached_data, self.old)
        self.assertEqual(self.store.result_count(), 2)
        save = SaveImportedLotResultDialog("savedlot", self.dialog)
        with patch.object(QMessageBox, "warning") as warning:
            save._accept()
            warning.assert_called_once()
        self.assertNotEqual(save.result(), QDialog.Accepted)
        self.assertEqual(self.store.result_count(), 2)

    def test_parse_error_preserves_attachment_and_restores_commands(self):
        self.path.write_text("Not a result", encoding="utf-8")

        def parse(*args, **kwargs):
            self.assertFalse(any(button.isEnabled() for button in self.dialog.commands))
            raise ValueError("Unreadable KLARF")

        with patch("puma_ui.modules.defect_data.dialogs.import_klarf_text", parse), patch.object(
            QMessageBox, "warning"
        ) as warning:
            self.convert(lambda dialog: self.fail("Cannot choose wafer after failed conversion"))
            warning.assert_called_once()
        self.assertEqual(self.dialog.attached_data, self.old)
        self.assertEqual(self.store.result_count(), 0)

    def test_custom_klarf_folder_and_cancel_save(self):
        folder = self.root / "Configured"
        folder.mkdir()
        with patch.dict(os.environ, PUMA_KLARF_DIR=str(folder)), patch.object(
            QFileDialog, "getOpenFileName", return_value=(str(self.path), "")
        ) as opened, patch.object(SaveImportedLotResultDialog, "exec", return_value=QDialog.Rejected):
            self.dialog._import_klarf()
        self.assertEqual(Path(opened.call_args.args[2]), folder)
        self.assertEqual(self.dialog.attached_data, self.old)
        self.assertEqual(self.store.result_count(), 0)

    def test_status_preview_cancel_end_then_detach(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        before = dict(window.current_recipe, defect_data=self.old)
        window._set_current_recipe(before)
        lot = {"lot_id": "SavedLot", "wafer_id": "W02", "defects": [{"id": 7}]}

        def preview(dialog):
            dialog._attach(lot)
            self.assertEqual(window.attached_lot_label.text(), "SavedLot")
            self.assertEqual(window.current_recipe["defect_data"], self.old)
            return QDialog.Rejected

        with patch.object(SelectDefectDataDialog, "exec", preview):
            window.open_select_defect_data()
        self.assertEqual(window.attached_lot_label.text(), "Previous")

        def end(dialog):
            dialog._attach(lot)
            dialog.commands[-1].click()
            return dialog.result()

        with patch.object(SelectDefectDataDialog, "exec", end):
            window.open_select_defect_data()
        self.assertEqual(window.current_recipe["defect_data"]["name"], "SavedLot")
        self.assertFalse(window.attached_lot_label.isHidden())
        window._set_current_recipe(dict(before, defect_data={}))
        self.assertTrue(window.attached_lot_label.isHidden())

    def test_large_first_lot_is_indexed_after_restart(self):
        self.store.save_imported_lot("Large", [{"wafer_id": "W1", "defects": [{"id": 1}] * 20001}])
        reopened = RecipeStore(self.store.path)
        summary, = reopened.result_summaries()
        self.assertEqual(summary["defect_count"], 20001)
        self.assertEqual(len(reopened.get_result(summary["id"])["defects"]), 20001)

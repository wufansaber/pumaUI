from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.system_status import (
    AlarmCenterDialog,
    ClickAndMarkConfigurationDialog,
    DataTransferQueueDialog,
    DeleteInspectionsDialog,
    EquipmentConstantsDialog,
    FileAdministrationDialog,
    InitializeSubsystemsDialog,
    LotSummaryDialog,
    PreventiveMaintenanceDialog,
    RenameLotDialog,
    SendLotsDialog,
    SoftwareOptionsDialog,
    SystemLogDialog,
    WaferHandlerConfigDialog,
    normalized_data_transfer,
    normalized_equipment_constants,
    transfer_timer_error,
    wafer_id_session_settings,
)
from puma_ui.qt_compat import QApplication, QLabel, QMessageBox, Qt
from puma_ui.recipe_store import RecipeStore, SCHEMA_VERSION


class SystemUtilitiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = RecipeStore(Path(self.temp_dir.name) / "recipes.json")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_equipment_constants_normalize_manual_ranges(self):
        state = normalized_equipment_constants({"poll_delay": 3, "communication_timeout": 80})
        self.assertEqual(state["poll_delay"], 15)
        self.assertEqual(state["communication_timeout"], 30)
        self.assertTrue(state["remote_wafer_handling"])

    def test_data_transfer_normalizes_port_and_service_state(self):
        state = normalized_data_transfer({"port": 99999, "running": 0, "host": "analysis"})
        self.assertEqual(state["port"], 65535)
        self.assertFalse(state["running"])
        self.assertEqual(state["host"], "analysis")

    def test_file_administration_copies_moves_converts_and_deletes(self):
        recipe = self.store.save_recipe({
            "inspection": "AdminRecipe",
            "device": "Device1",
            "step": "Layer1",
            "wafer_map": {"die_pattern_defined": True},
        })
        self.store.save_result({
            "id": "admin-result",
            "lot_id": "LOT-ADMIN",
            "wafer_id": "W01",
            "inspection": "AdminRecipe",
            "status": "Complete",
        })
        destination = Path(self.temp_dir.name) / "managed"
        dialog = FileAdministrationDialog(self.store)
        dialog.destination.setText(str(destination))

        dialog._copy()
        self.assertEqual(len(self.store.list_recipes()), 2)
        self.assertEqual(dialog.last_operation[0], "copy")
        copied_recipe = next(
            item for item in self.store.list_recipes() if item["id"] != recipe["id"]
        )
        self.assertTrue(Path(copied_recipe["path"]).is_file())

        original_row = next(
            row for row in range(dialog.table.rowCount())
            if dialog.table.item(row, 0).data(Qt.UserRole) == recipe["id"]
        )
        dialog.table.selectRow(original_row)
        dialog._move()
        self.assertTrue(self.store.get_recipe(recipe["id"])["path"].startswith(str(destination)))
        self.assertTrue(Path(self.store.get_recipe(recipe["id"])["path"]).is_file())

        dialog.table.selectRow(original_row)
        dialog._convert()
        converted = Path(dialog.last_operation[1])
        self.assertTrue(converted.exists())
        self.assertEqual(json.loads(converted.read_text(encoding="utf-8"))["inspection"], "AdminRecipe")

        dialog.family.setCurrentText("Result Files")
        self.assertEqual(dialog.table.rowCount(), 1)
        with patch(
            "puma_ui.modules.system_status.file_admin.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ):
            dialog._delete()
        self.assertEqual(self.store.list_results(), [])

    def test_store_migrates_and_persists_utility_data(self):
        path = Path(self.temp_dir.name) / "legacy.json"
        path.write_text(json.dumps({"schema_version": 3, "recipes": [], "preferences": {}}), encoding="utf-8")
        store = RecipeStore(path)
        event = store.record_utility_event("Initialization", "Initialized: Wafer Handling")
        queued = store.save_transfer_item({"lot_id": "LOT-1", "wafer_id": "W01"})
        restored = RecipeStore(path)
        self.assertEqual(restored._data["schema_version"], SCHEMA_VERSION)
        self.assertEqual(restored.utility_events()[0], event)
        self.assertEqual(restored.list_transfer_items()[0]["id"], queued["id"])
        self.assertTrue(restored.remove_transfer_item(queued["id"]))

    def test_store_renames_lot_across_results_jobs_and_transfer_queue(self):
        self.store.save_result({"id": "r1", "lot_id": "OLD"})
        self.store.save_job({"id": "j1", "lot_id": "OLD"})
        self.store.save_transfer_item({"id": "t1", "lot_id": "OLD"})
        self.assertEqual(self.store.rename_lot("OLD", "NEW"), 3)
        self.assertEqual(self.store.get_result("r1")["lot_id"], "NEW")
        self.assertEqual(self.store.list_jobs()[0]["lot_id"], "NEW")
        self.assertEqual(self.store.list_transfer_items()[0]["lot_id"], "NEW")

    def test_initialize_subsystems_supports_all_and_selected_modes(self):
        dialog = InitializeSubsystemsDialog()
        dialog.all_subsystems.setChecked(False)
        for check in dialog.subsystems.values():
            check.setChecked(False)
        dialog.subsystems["Data Transfer"].setChecked(True)
        dialog._finish()
        self.assertEqual(dialog.result_subsystems, ["Data Transfer"])

    def test_preventive_maintenance_records_completed_tasks(self):
        dialog = PreventiveMaintenanceDialog()
        dialog.table.item(0, 0).setCheckState(Qt.Checked)
        dialog._finish()
        completed = dialog.result_state["completed"]
        self.assertIn("Inspect stage surface", completed)
        self.assertTrue(completed["Inspect stage surface"])

    def test_equipment_constants_dialog_returns_all_tabs(self):
        dialog = EquipmentConstantsDialog()
        self.assertEqual(dialog.tabs.count(), 5)
        self.assertEqual(dialog.tabs.tabText(4), "Carrier/Wafer ID")
        self.assertEqual(dialog.controls["production_read_wafer_id"].text(), "WaferIdReadEnable (Read wafer ID)")
        dialog.controls["device_name"].setText("SIM-9980")
        dialog.controls["poll_delay"].setValue(20)
        dialog.controls["production_read_wafer_id"].setChecked(True)
        dialog._finish()
        self.assertEqual(dialog.result_constants["device_name"], "SIM-9980")
        self.assertEqual(dialog.result_constants["poll_delay"], 20)
        self.assertTrue(dialog.result_constants["production_read_wafer_id"])

    def test_wafer_handler_config_rejects_zero_timer_without_pushbutton(self):
        self.assertIn("LOAD_TRANSFER_COMPLETION_TIMER", transfer_timer_error({
            "MANUAL_LOAD_PORT_TRANSFER_TIMERS": "1",
            "LOAD_PORT_UI_PRESENT": "0",
            "LOAD_TRANSFER_COMPLETION_TIMER": "0",
            "UNLOAD_TRANSFER_COMPLETION_TIMER": "15",
        }))
        dialog = WaferHandlerConfigDialog({"config_xml": {}})
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertTrue(any("Wafer Handler > General" in text for text in labels))
        self.assertEqual(dialog.load_port_ui.text(), "Load Port UI Present")
        dialog.timers.setChecked(True)
        dialog.load_port_ui.setChecked(False)
        dialog.load_timer.setValue(0)
        with patch.object(QMessageBox, "warning"):
            dialog._finish()
        self.assertIsNone(dialog.result_config)
        dialog.load_port_ui.setChecked(True)
        dialog.unload_timer.setValue(8)
        dialog.abort_timer.setValue(0)
        dialog.wafer_id_system.setChecked(True)
        dialog._finish()
        self.assertEqual(dialog.result_config["LOAD_PORT_UI_PRESENT"], "1")
        self.assertEqual(dialog.result_config["LOAD_TRANSFER_COMPLETION_TIMER"], "0")
        self.assertEqual(dialog.result_config["WAFER_ID_SYSTEM"], "1")
        settings = wafer_id_session_settings(
            {"config_xml": dialog.result_config},
            {"production_read_wafer_id": True},
        )
        self.assertTrue(settings["system_configured"])
        self.assertTrue(settings["read_enable"])

    def test_transfer_queue_retries_and_deletes_selected_lots(self):
        items = [{"id": "q1", "lot_id": "LOT-1", "wafer_id": "W01", "status": "Failed", "error": "Offline"}]
        dialog = DataTransferQueueDialog(items, {"running": True})
        dialog.table.item(0, 0).setCheckState(Qt.Checked)
        dialog._retry()
        self.assertEqual(dialog.result_items[0]["status"], "Transferred (simulated)")
        dialog.table.item(0, 0).setCheckState(Qt.Checked)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog._delete()
        self.assertEqual(dialog.result_items, [])

    def test_read_only_summary_dialogs_render_expected_rows(self):
        logs = SystemLogDialog("Daily Logs", [{"timestamp": "t", "message": "m"}])
        options = SoftwareOptionsDialog()
        lots = LotSummaryDialog([{"lot_id": "L1", "wafer_id": "W1", "defect_count": 5}])
        self.assertEqual(logs.table.rowCount(), 1)
        self.assertEqual(lots.table.rowCount(), 1)
        self.assertIn("Software Options", options.windowTitle())

    def test_delete_inspections_protects_current_recipe_and_confirms(self):
        recipes = [
            {"id": "current", "inspection": "Open"},
            {"id": "old", "inspection": "Old"},
        ]
        dialog = DeleteInspectionsDialog(recipes, current_recipe_id="current")
        self.assertFalse(bool(dialog.table.item(0, 0).flags() & Qt.ItemIsEnabled))
        dialog.table.item(1, 0).setCheckState(Qt.Checked)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog._finish()
        self.assertEqual(dialog.result_ids, ["old"])

    def test_send_and_rename_lot_dialogs_validate_results(self):
        send = SendLotsDialog(
            [{"id": "r1", "lot_id": "LOT-1", "wafer_id": "W01"}],
            "AnalysisSystem1",
        )
        send.table.item(0, 0).setCheckState(Qt.Checked)
        send._finish()
        self.assertEqual(send.result_selection["lot_ids"], ["LOT-1"])
        rename = RenameLotDialog(["LOT-1"])
        rename.new_name.setText("LOT-2")
        rename._finish()
        self.assertEqual(rename.result_names, ("LOT-1", "LOT-2"))

    def test_click_and_mark_configuration_persists_manual_options(self):
        dialog = ClickAndMarkConfigurationDialog()
        dialog.enabled.setChecked(True)
        dialog.options["auto_acquire"].setChecked(True)
        dialog.save_location.setText("C:/Images")
        dialog._finish()
        self.assertTrue(dialog.result_settings["enabled"])
        self.assertTrue(dialog.result_settings["auto_acquire"])
        self.assertEqual(dialog.result_settings["save_location"], "C:/Images")

    def test_inspection_job_queue_is_cleared_when_the_application_opens(self):
        self.store.save_job({"id": "left-over", "lot_id": "LOT-9", "status": "Waiting for Start"})
        self.assertEqual(len(self.store.list_jobs()), 1)
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.assertEqual(window.recipe_store.list_jobs(), [])
        reopened = RecipeStore(self.store.path)
        self.assertEqual(reopened.list_jobs(), [])
        window.close()

    def test_main_window_exposes_manual_utility_menus(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        top_level = [action.text() for action in window.menuBar().actions()]
        self.assertIn("Utilities", top_level)
        self.assertIn("Tools", top_level)
        all_actions = []

        def collect(menu):
            for action in menu.actions():
                all_actions.append(action.text())
                if action.menu() is not None:
                    collect(action.menu())

        for action in window.menuBar().actions():
            if action.menu() is not None:
                collect(action.menu())
        self.assertIn("Equipment Constants...", all_actions)
        self.assertIn("Show Queue", all_actions)
        self.assertIn("Lot Summary", all_actions)
        for expected in (
            "Initialize System...",
            "Preventive Maintenance...",
            "Equipment Constants...",
            "Delete Inspections...",
            "Send Lots...",
            "Rename Lot...",
            "Lot Summary",
            "Click and Mark Configuration...",
            "View Configuration",
            "Show Queue",
        ):
            self.assertIn(expected, all_actions)
        window.close()

    def test_daily_log_uses_the_current_log_viewer(self):
        from puma_ui.modules.run_control import RunLogDialog

        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.store.record_utility_event("Daily", "stage initialized", severity="Info")
        directory = self.store.path.parent / "Daily Logs"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "ErrMsgDlg_sample.txt").write_text("Error Message: stage\n", encoding="utf-8")
        entries = window._daily_log_entries()
        self.assertTrue(any(item["message"] == "stage initialized" for item in entries))
        self.assertTrue(any("Error Message: stage" in item["message"] for item in entries))
        log = RunLogDialog("Daily Log", entries)
        messages = [log.table.item(row, 0).text() for row in range(log.table.rowCount())]
        self.assertEqual(log.heading.text(), "Daily Log")
        self.assertIn("stage initialized", messages)
        self.assertTrue(any("Error Message: stage" in message for message in messages))
        self.assertEqual(log.ok_button.text(), "OK")
        window.close()

    def test_alarm_tabs_taxonomy_filter_details_and_remote_clear_permission(self):
        active = [{
            "name": "Transfer Error Alarm",
            "category": "SECS",
            "clearable": True,
            "status": "Active",
        }]
        remote = AlarmCenterDialog(
            active,
            control_mode="Remote",
            remote_clear_allowed=False,
        )
        self.assertEqual(remote.tabs.tabText(0), "Safety Interlocks")
        self.assertEqual(remote.tabs.tabText(1), "SECS Alarms")
        self.assertFalse(remote.active_only.isChecked())
        self.assertEqual(remote.safety_table.rowCount(), 3)
        self.assertEqual(remote.secs_table.columnCount(), 4)
        self.assertEqual(remote.secs_table.rowCount(), 41)
        roles = [
            remote.secs_table.item(row, 0).data(Qt.UserRole)
            for row in range(remote.secs_table.rowCount())
        ]
        self.assertEqual(sum(bool(item["clearable"]) for item in roles), 26)
        self.assertEqual(sum(not item["clearable"] for item in roles), 15)
        self.assertEqual(remote.secs_table.item(0, 0).text(), "Transfer Error Alarm")
        self.assertEqual(remote.safety_table.item(0, 0).text(), "Stage Interlock")
        self.assertIn("stage safety interlock", remote.description.text())
        remote.tabs.setCurrentIndex(1)
        QApplication.processEvents()
        self.assertIn("E84 transfer error", remote.description.text())
        self.assertIn("Wafer handler hardware reset", remote.corrective_action.text())
        self.assertTrue(remote.acknowledge_button.isEnabled())
        remote.active_only.setChecked(True)
        self.assertEqual(remote.secs_table.rowCount(), 1)
        self.assertEqual(remote.safety_table.rowCount(), 0)
        self.assertFalse(remote.clear_button.isEnabled())
        self.assertIn("Online Remote", remote.permission_note.text())
        remote.active_only.setChecked(False)
        remote.secs_table.selectRow(0)
        QApplication.processEvents()
        self.assertTrue(remote.description.text())
        self.assertTrue(remote.corrective_action.text())

        local = AlarmCenterDialog(active, control_mode="Local")
        self.assertTrue(local.clear_button.isEnabled())
        nonclearable = AlarmCenterDialog([{
            "name": "Stranded Wafer Alarm",
            "category": "SECS",
            "clearable": False,
            "status": "Active",
        }])
        self.assertFalse(nonclearable.clear_button.isEnabled())

    def test_alarm_alert_and_manual_status_symbols_follow_runtime_state(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        self.assertTrue(window.alarm_button.isEnabled())
        self.assertTrue(window.alarm_action.isEnabled())
        window.set_alarm_event("Transfer Error Alarm")
        self.assertTrue(window.alarm_button.isEnabled())
        self.assertTrue(window.alarm_action.isEnabled())
        self.assertIn("1 active", window.alarm_button.toolTip())
        window.set_alarm_event("Transfer Error Alarm", active=False)
        self.assertTrue(window.alarm_button.isEnabled())

        self.assertEqual(window.wafer_status_symbol.property("statusState"), "empty")
        window.wafer_runtime_state.update({
            "wafer_loaded": True,
            "wafer_aligned": True,
            "wafer_source_port": 1,
            "wafer_source_slot": 25,
        })
        window._refresh_wafer_status()
        self.assertEqual(window.wafer_status_symbol.property("statusState"), "aligned")
        self.assertIn("Port 1, Slot 25", window.wafer_status_symbol.toolTip())

        self.store.update_preferences({
            "communication": {
                "control_mode": "Remote",
                "secs_enabled": True,
                "secs_connected": True,
                "ilink_enabled": True,
                "ilink_connected": True,
            },
            "data_transfer": {"running": True},
        })
        window._refresh_communication_status()
        self.assertEqual(window.secs_status_symbol.property("statusState"), "remote")
        self.assertEqual(window.ilink_status_symbol.property("statusState"), "ready")

        self.store.update_preferences({
            "communication": {
                "control_mode": "Local",
                "secs_enabled": True,
                "secs_connected": True,
                "ilink_enabled": True,
                "ilink_connected": False,
            }
        })
        window._refresh_communication_status()
        self.assertEqual(window.secs_status_symbol.property("statusState"), "local")
        self.assertEqual(window.ilink_status_symbol.property("statusState"), "failure")

        self.store.update_preferences({
            "communication": {
                "control_mode": "Local",
                "secs_enabled": True,
                "secs_connected": False,
                "ilink_enabled": True,
                "ilink_connected": True,
            }
        })
        self.store.save_transfer_item({"id": "active-transfer", "status": "In Progress"})
        window._refresh_communication_status()
        self.assertEqual(window.secs_status_symbol.property("statusState"), "disconnected")
        self.assertEqual(window.ilink_status_symbol.property("statusState"), "progress")
        self.store.remove_transfer_item("active-transfer")
        self.store.save_transfer_item({"id": "failed-transfer", "status": "Failed"})
        window._refresh_communication_status()
        self.assertEqual(window.ilink_status_symbol.property("statusState"), "warning")

        self.store.update_preferences({"data_transfer": {"running": False}})
        window._refresh_communication_status()
        self.assertEqual(window.ilink_status_symbol.property("statusState"), "shutdown")
        window.close()

    def test_unavailable_ilink_queues_auto_transfer_result(self):
        with patch("puma_ui.main_window.RecipeStore", return_value=self.store):
            window = PumaMainWindow()
        result = self.store.save_result({
            "id": "result-1",
            "lot_id": "LOT-1",
            "wafer_id": "W01",
            "status": "Complete",
            "transfer": {"state": "Transferred"},
        })
        window._queue_unavailable_auto_transfers(
            [result],
            {"auto_transfer": True, "transfer_host": "Analysis-1"},
        )
        queue = self.store.list_transfer_items()
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue[0]["status"], "Pending")
        self.assertEqual(queue[0]["destination"], "Analysis-1")
        self.assertEqual(self.store.get_result("result-1")["transfer"]["state"], "Queued")
        window.close()


if __name__ == "__main__":
    unittest.main()

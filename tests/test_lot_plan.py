from __future__ import annotations

import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.qt_compat import QApplication, QDialog, QLabel, QLineEdit, QMessageBox, QPrinter, Qt, QWidget
from puma_ui.modules.lot_plan import (
    LotPlanAdvancedOptionsDialog,
    LotPlanDialog,
    default_lot_plan_state,
    lot_plan_runtime_permissions,
    normalized_lot_plan_state,
    validate_lot_plan,
)
from puma_ui.modules.run_control import (
    InspectionJobQueueDialog,
    run_reference_results,
    JobSetupDialog,
    OpenLotResultRunLogDialog,
    RunLogDialog,
    RunOneWaferDialog,
    RunStatusDialog,
    backup_more_lot_results_enabled,
    default_run_setup,
    manual_alignment_enabled,
    clear_temporary_alignment,
    current_temporary_alignment,
    temporary_alignment_enabled,
    wafer_presence_from_runtime,
)
from puma_ui.modules.run_control.dialogs import AlignmentFailedDialog, RunLotResultsDialog
from puma_ui.modules.run_control.setup_view import (
    RunCommandPage,
    SetupRunWaferCanvas,
    inspecting_status_message,
)
from puma_ui.modules.results_review import ReviewWorkspace
from puma_ui.modules.system_status import CommunicationStatusDialog, normalized_communication_status


class LotPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_plan_requires_an_assignment(self):
        state = default_lot_plan_state(["Test 1"])
        self.assertIn("no tests are assigned to wafer slots", validate_lot_plan(state))

    def test_assigned_test_is_valid(self):
        state = default_lot_plan_state(["Test 1"])
        state["assignments"] = {"1": ["Test 1"]}
        self.assertEqual(validate_lot_plan(state), [])

    def test_cached_results_require_transfer_host(self):
        state = default_lot_plan_state(["Test 1"])
        state["assignments"] = {"1": ["Test 1"]}
        state["cache_lot_result"] = True
        self.assertIn(
            "lot result transfer host is required when caching is enabled",
            validate_lot_plan(state),
        )

    def test_cached_results_require_complete_target(self):
        state = default_lot_plan_state(["Test 1"])
        state["assignments"] = {"1": ["Test 1"]}
        state["cache_lot_result"] = True
        state["transfer_host"] = "K:"
        state["transfer_share"] = ""
        state["tool_type"] = ""
        errors = validate_lot_plan(state)
        self.assertIn("lot result transfer share is required when caching is enabled", errors)
        self.assertIn("tool type is required when caching is enabled", errors)

    def test_normalization_prunes_invalid_slots_and_repeat_keys(self):
        state = default_lot_plan_state(["Test 1"])
        state["assignments"] = {"1": ["Test 1"], "26": ["Test 1"]}
        state["repeat_counts"] = {"1:Test 1": 4, "26:Test 1": 9, "1:Missing": 2}
        normalized = normalized_lot_plan_state(state, ["Test 1"])
        self.assertEqual(normalized["assignments"], {"1": ["Test 1"]})
        self.assertEqual(normalized["repeat_counts"], {"1:Test 1": 4})

    def test_row_column_headers_toggle_assignments(self):
        dialog = LotPlanDialog(["Test 1", "Test 2"])
        dialog._toggle_row(0)
        self.assertEqual(set(dialog.state["assignments"]["1"]), {"Test 1", "Test 2"})
        dialog._toggle_row(0)
        self.assertNotIn("1", dialog.state["assignments"])
        dialog._toggle_column(0)
        self.assertEqual(len(dialog.state["assignments"]), 25)
        dialog._toggle_column(0)
        self.assertEqual(dialog.state["assignments"], {})

    def test_repeat_count_flows_into_run_setup(self):
        plan = default_lot_plan_state(["Test 1"])
        plan["assignments"] = {"1": ["Test 1"]}
        plan["repeat_enabled"] = True
        plan["repeat_counts"] = {"1:Test 1": 7}
        plan["unload_wafer_in_repeat_mode"] = True
        plan["protect"] = True
        recipe = {
            "tests": [{"name": "Test 1", "mode": "Random"}],
            "lot_plan": plan,
        }
        setup = default_run_setup(recipe)
        self.assertTrue(setup["repeat_test"])
        self.assertEqual(setup["repeat_count"], 7)
        self.assertTrue(setup["unload_wafer_in_repeat_mode"])
        self.assertTrue(setup["lot_plan_protected"])

    def test_apply_repeat_count_updates_all_assigned_cells(self):
        dialog = LotPlanDialog(["Test 1", "Test 2"])
        dialog.matrix.item(0, 0).setCheckState(Qt.Checked)
        dialog.matrix.item(1, 1).setCheckState(Qt.Checked)
        dialog.repeat_enabled.setChecked(True)
        dialog.repeat_count.setValue(12)
        dialog._apply_repeat_count()
        self.assertEqual(
            dialog.state["repeat_counts"],
            {"1:Test 1": 12, "2:Test 2": 12},
        )

    def test_advanced_options_owns_repeat_mode_unload_setting(self):
        dialog = LotPlanDialog(["Test 1"])
        self.assertEqual(dialog.advanced_button.text(), "Advanced...")
        self.assertFalse(hasattr(dialog, "unload_repeat"))
        advanced = LotPlanAdvancedOptionsDialog(False)
        advanced.unload_wafer.setChecked(True)
        advanced._finish()
        self.assertTrue(advanced.result_unload_wafer)

    def test_repeat_count_change_applies_without_extra_button_click(self):
        dialog = LotPlanDialog(["Test 1", "Test 2"])
        dialog.matrix.item(0, 0).setCheckState(Qt.Checked)
        dialog.repeat_enabled.setChecked(True)
        dialog.repeat_count.setValue(9)
        self.assertEqual(dialog.state["repeat_counts"]["1:Test 1"], 9)
        dialog.matrix.item(1, 1).setCheckState(Qt.Checked)
        self.assertEqual(dialog.state["repeat_counts"]["2:Test 2"], 9)

    def test_runtime_permissions_follow_protect_and_repeat_rules(self):
        state = default_lot_plan_state(["Test 1"])
        self.assertEqual(
            lot_plan_runtime_permissions(state, runtime_mode=True),
            {"assignments": True, "settings": True, "repeat_count": True},
        )
        state["protect"] = True
        self.assertEqual(
            lot_plan_runtime_permissions(state, runtime_mode=True),
            {"assignments": False, "settings": False, "repeat_count": False},
        )
        state["repeat_enabled"] = True
        self.assertTrue(lot_plan_runtime_permissions(state, runtime_mode=True)["repeat_count"])

    def test_protected_runtime_lot_plan_allows_only_repeat_count(self):
        state = default_lot_plan_state(["Test 1"])
        state.update(
            {
                "assignments": {"1": ["Test 1"]},
                "repeat_enabled": True,
                "repeat_counts": {"1:Test 1": 6},
                "protect": True,
            }
        )
        dialog = LotPlanDialog(["Test 1"], state, runtime_mode=True)
        self.assertFalse(dialog.matrix.isEnabled())
        self.assertFalse(dialog.mode.isEnabled())
        self.assertFalse(dialog.repeat_enabled.isEnabled())
        self.assertTrue(dialog.repeat_count.isEnabled())
        self.assertTrue(dialog.apply_count.isEnabled())
        self.assertFalse(dialog.advanced_button.isEnabled())
        self.assertFalse(dialog.protect.isEnabled())
        self.assertFalse(dialog.backup.isEnabled())
        self.assertEqual(dialog.repeat_count.value(), 6)

    def test_protected_run_one_wafer_locks_plan_but_not_repeat_count(self):
        plan = default_lot_plan_state(["Test 1"])
        plan.update(
            {
                "assignments": {"1": ["Test 1"]},
                "repeat_enabled": True,
                "repeat_counts": {"1:Test 1": 4},
                "protect": True,
            }
        )
        recipe = {
            "inspection": "Protected",
            "tests": [{"name": "Test 1", "mode": "Random"}],
            "lot_plan": plan,
        }
        dialog = RunOneWaferDialog(recipe)
        self.assertFalse(dialog.test_checks["Test 1"].isEnabled())
        self.assertFalse(dialog.repeat_test.isEnabled())
        self.assertTrue(dialog.repeat_count.isEnabled())
        self.assertEqual(dialog.repeat_count.value(), 4)
        self.assertFalse(dialog.backup.isEnabled())

    def test_job_setup_wizard_saves_multiple_inspections_and_per_slot_plan(self):
        recipes = [
            {
                "id": "primary", "inspection": "Primary", "device": "D1", "step": "S1", "status": "Valid",
                "tests": [{"name": "P1", "mode": "Random"}],
            },
            {
                "id": "secondary", "inspection": "Secondary", "device": "D1", "step": "S2", "status": "Valid",
                "tests": [{"name": "S1", "mode": "Random"}],
            },
        ]
        dialog = JobSetupDialog(recipes)
        dialog.inspection_list.item(0).setCheckState(Qt.Checked)
        dialog.inspection_list.item(1).setCheckState(Qt.Checked)
        dialog.primary.setCurrentIndex(dialog.primary.findData("primary"))
        for check in dialog.plan_checks.values():
            check.setChecked(False)
        dialog.plan_checks[2].setChecked(True)
        dialog.plan_inspections[2].setCurrentIndex(dialog.plan_inspections[2].findData("primary"))
        dialog.plan_wafer_ids[2].setText("W02")
        dialog.plan_repeats[2].setValue(3)
        for row in range(dialog.lot_table.rowCount()):
            recipe_id = dialog.lot_table.item(row, 0).data(Qt.UserRole)
            dialog.lot_table.item(row, 1).setText(f"LOT-{recipe_id}")
        dialog._finish()
        self.assertEqual(dialog.result_job["inspection_ids"], ["primary", "secondary"])
        self.assertEqual(dialog.result_job["primary_inspection_id"], "primary")
        self.assertEqual(dialog.result_job["slots"], [2])
        self.assertEqual(dialog.result_job["slot_plans"][0]["repeat_count"], 3)
        self.assertEqual(dialog.result_job["slot_plans"][0]["wafer_id"], "W02")

    def test_remote_job_setup_is_read_only(self):
        recipe = {
            "id": "remote", "inspection": "Remote", "status": "Valid",
            "tests": [{"name": "T1", "mode": "Random"}],
        }
        job = {
            "recipe_id": "remote",
            "inspection_ids": ["remote"],
            "primary_inspection_id": "remote",
            "remote": True,
            "slots": [1],
            "setup": {"lot_id": "REMOTE-LOT"},
            "status": "Waiting for Material",
        }
        dialog = JobSetupDialog([recipe], job)
        self.assertTrue(dialog.read_only)
        self.assertFalse(dialog.inspection_list.isEnabled())
        self.assertTrue(dialog.tabs.isEnabled())

    def test_run_log_print_creates_a_printable_copy(self):
        dialog = RunLogDialog("LOT-1", [{"time": "10:00", "level": "Info", "message": "Complete"}])
        self.assertEqual(dialog.windowTitle(), "KLA-Tencor Log Viewer [Connected to - localhost]")
        self.assertEqual(
            [dialog.table.horizontalHeaderItem(index).text() for index in range(dialog.table.columnCount())],
            ["Message", "Time stamp", "Application", "Category", "Thread", "User", "Error Code", "Machine"],
        )
        self.assertEqual(dialog.table.item(0, 0).text(), "Complete")
        self.assertEqual(dialog.table.item(0, 1).text(), "10:00")
        self.assertEqual(dialog.ok_button.text(), "OK")
        self.assertEqual(dialog.print_button.text(), "Print")
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "run-log.pdf")
            printer = QPrinter(QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(path)
            with patch("puma_ui.modules.run_control.dialogs.QPrintDialog") as setup:
                setup.return_value.exec.return_value = QDialog.Accepted
                setup.return_value.printer.return_value = printer
                dialog._print()
            self.assertEqual(setup.return_value.setWindowTitle.call_args.args[0], "Print Setup")
            self.assertIn("LOT-1", dialog.printed_text)
            self.assertIn("Complete", dialog.printed_text)
            self.assertEqual(dialog.printed_path, path)

    def test_run_without_dsa_does_not_read_result_history(self):
        class Store:
            def load_result_records(self):
                raise AssertionError("result history should stay unread")

        recipe = {"wafer_post_processing": {"operations": [
            {"name": "Defect Source Analysis", "enabled": False, "parameters": {}},
        ]}}
        self.assertEqual(run_reference_results(Store(), recipe, {"lot_id": "LOT"}), [])

    def test_lot_results_open_newest_first_and_sort_by_any_column(self):
        dialog = OpenLotResultRunLogDialog([
            {"id": "old", "lot_id": "AAA", "wafer_id": "W1", "inspection": "Oxide", "created": "2020-01-01 00:00:00"},
            {"id": "new", "lot_id": "ZZZ", "wafer_id": "W2", "inspection": "Metal", "created": "2024-06-01 00:00:00"},
        ])
        self.assertEqual(dialog.visible_results[0]["id"], "new")
        dialog.table.horizontalHeader().sectionClicked.emit(1)
        self.assertEqual([item["lot_id"] for item in dialog.visible_results], ["AAA", "ZZZ"])
        dialog.table.selectRow(0)
        dialog._finish()
        self.assertEqual(dialog.selected_result["lot_id"], "AAA")
        dialog.close()

    def test_lot_summary_uses_recipe_identity_and_per_test_defect_counts(self):
        from puma_ui.modules.run_control.models import lot_wafer_statistics
        from puma_ui.modules.run_control.setup_view import SetupRunLotSummary

        cells = lot_wafer_statistics(
            [
                {"x": 0.0, "y": 0.0, "test": "Test 1"},
                {"x": 0.0, "y": 0.0, "test": "Test 2"},
                {"x": 0.2, "y": 0.2, "test": "Test 1"},
            ],
            ["Test 1", "Test 2"],
            {"tests": [{"name": "Test 1"}, {"name": "Test 2"}]},
        )
        self.assertEqual(cells["test_defects"], [2, 1])
        self.assertEqual(cells["tests"], 2)
        self.assertEqual(cells["defective_die"], 2)
        self.assertGreater(float(cells["area"]), 0)
        self.assertGreater(float(cells["density"]), 0)
        summary = SetupRunLotSummary()
        summary.apply_context(
            {
                "inspection": "Oxide",
                "device": "DEV-1",
                "step": "STEP-1",
                "run_setup": {"lot_id": "LOT-9"},
            },
            {"wafer_source_slot": 5, "selected_port": 1},
            {
                "passed": 1,
                "failed": 0,
                "inspected": 1,
                "total": 1,
                "test_names": ["Test 1", "Test 2"],
                "wafers": [{
                    "slot": 5,
                    "wafer_id": "",
                    "defects": 3,
                    "density": cells["density"],
                    "area": cells["area"],
                    "defective_die": 2,
                    "defective_die_percent": cells["defective_die_percent"],
                    "tests": 2,
                    "time": "00:00:04",
                    "test_defects": [2, 1],
                    "passed": True,
                }],
            },
        )
        self.assertEqual(summary.recipe_value.text(), "Oxide")
        self.assertEqual(summary.device_value.text(), "DEV-1")
        self.assertEqual(summary.step_value.text(), "STEP-1")
        self.assertEqual(summary.lot_value.text(), "LOT-9")
        self.assertEqual(summary.slot_table.horizontalHeaderItem(10).text(), "Def. Test 1")
        self.assertEqual(summary.slot_table.horizontalHeaderItem(11).text(), "Def. Test 2")
        row = next(
            index for index in range(summary.slot_table.rowCount())
            if summary.slot_table.item(index, 0).text() == "5"
        )
        self.assertEqual(summary.slot_table.item(row, 1).text(), "Slot-5")
        self.assertEqual(summary.slot_table.item(row, 2).text(), "3")
        self.assertEqual(summary.slot_table.item(row, 4).text(), cells["density"])
        self.assertEqual(summary.slot_table.item(row, 6).text(), "2")
        self.assertEqual(summary.slot_table.item(row, 8).text(), "2")
        self.assertEqual(summary.slot_table.item(row, 9).text(), "00:00:04")
        self.assertEqual(summary.slot_table.item(row, 10).text(), "2")
        self.assertEqual(summary.slot_table.item(row, 11).text(), "1")
        summary.close()

    def test_start_job_prepares_each_wafer_before_the_run(self):
        from pathlib import Path
        from unittest.mock import patch
        from puma_ui.main_window import PumaMainWindow

        created = {}

        class Status:
            def __init__(self, recipe, setup, **kwargs):
                self.setup = setup
                self.results = [{
                    "status": "Complete",
                    "defect_count": 0,
                    "defects": [],
                    "run_log": [],
                }]
                created["lot_id"] = setup.get("lot_id")
                created["slot"] = setup.get("slot")

        class Store:
            path = Path("recipes.json")

            def get_preferences(self):
                return {}

            def save_result(self, result):
                return result

        class Host:
            current_recipe = {"id": "recipe-1", "inspection": "Oxide", "tests": []}
            recipe_store = Store()

            def _operate_run_status(self, status):
                created["started"] = True

            def _present_queue_lot_summary(self, *args, **kwargs):
                return None

            def _refresh_snapshot_review_action(self):
                return None

            def _open_snapshot_review(self):
                return None

        job = {"setup": {}, "unload_when_complete": True}
        plan = [{
            "recipe_id": "recipe-1",
            "lot_id": "LOT-1",
            "wafer_id": "W1",
            "slot": 3,
            "selected_tests": ["Test 1"],
            "repeat_count": 1,
        }]
        with patch("puma_ui.main_window.RunStatusDialog", Status):
            results = PumaMainWindow._run_queued_job_wafers(
                Host(), job, plan, {"recipe-1": Host.current_recipe}, []
            )
        self.assertTrue(created.get("started"))
        self.assertEqual(created["lot_id"], "LOT-1")
        self.assertEqual(created["slot"], 3)
        self.assertEqual(results[0]["status"], "Complete")

    def test_open_lot_result_run_log_supports_manual_wildcards(self):
        dialog = OpenLotResultRunLogDialog([
            {"id": "1", "lot_id": "SAMPLE-01", "wafer_id": "W1", "inspection": "Deep"},
            {"id": "2", "lot_id": "PROD-01", "wafer_id": "W2", "inspection": "Normal"},
        ])
        self.assertEqual(dialog.windowTitle(), "Open Lot Result")
        self.assertEqual(len(dialog.visible_results), 2)
        self.assertEqual(dialog.table.item(0, 0).text(), "SAMPLE-01_W1.001")
        dialog.search.setText("S*")
        self.assertEqual([item["id"] for item in dialog.visible_results], ["1"])
        dialog.search.setText("W2.001")
        self.assertEqual([item["id"] for item in dialog.visible_results], ["2"])
        dialog.search.setText("S*")
        dialog.table.selectRow(0)
        dialog._finish()
        self.assertEqual(dialog.selected_result["lot_id"], "SAMPLE-01")
        select_lot = OpenLotResultRunLogDialog(
            [{"id": "1", "lot_id": "SAMPLE-01", "wafer_id": "W1", "inspection": "Deep"}],
            title="Select Lot",
        )
        self.assertEqual(select_lot.windowTitle(), "Select Lot")

    def test_run_one_wafer_lot_plan_uses_the_setup_run_layout(self):
        recipe = {
            "inspection": "Setup Run",
            "tests": [{
                "name": "Test 1",
                "mode": "Array",
                "orientation": "Down (180 deg.)",
            }],
        }
        dialog = RunOneWaferDialog(recipe)
        self.assertEqual(dialog.windowTitle(), "Run One Wafer Lot Plan")
        self.assertEqual(dialog.test_checks["Test 1"].text(), "Test 1 (Down)")
        self.assertTrue(dialog.test_checks["Test 1"].isChecked())
        self.assertEqual(dialog.repeat_test.text(), "Repeat Runs")
        self.assertFalse(dialog.repeat_count.isEnabled())
        dialog.show()
        self.assertFalse(dialog.repeat_wafer_note.isVisible())
        dialog.repeat_test.setChecked(True)
        self.assertTrue(dialog.repeat_wafer_note.isVisible())
        self.assertIn("appended to the Wafer ID", dialog.repeat_wafer_note.text())
        dialog.repeat_test.setChecked(False)
        self.assertFalse(dialog.sensitivity_tuner_data.isEnabled())
        self.assertFalse(dialog.osts_data.isEnabled())
        self.assertTrue(dialog.instant_review.isChecked())
        dialog._set_tests_checked(False)
        self.assertFalse(dialog.test_checks["Test 1"].isChecked())
        dialog._set_tests_checked(True)
        self.assertTrue(dialog.test_checks["Test 1"].isChecked())
        dialog.collect_sensitivity.setChecked(True)
        self.assertTrue(dialog.sensitivity_tuner_data.isEnabled())
        self.assertTrue(dialog.sensitivity_tuner_data.isChecked())
        dialog.close()

    def test_run_one_wafer_disables_image_transfer_until_recipe_is_ready(self):
        recipe = {
            "inspection": "Transfer Check",
            "tests": [{"name": "Test 1", "mode": "Random"}],
        }
        dialog = RunOneWaferDialog(recipe)
        self.assertFalse(dialog.transfer_patches.isEnabled())
        self.assertFalse(dialog.transfer_hi_res.isEnabled())
        self.assertIn("Patch transfer unavailable", dialog.transfer_requirements.text())

        recipe["tests"][0]["save_image_patches"] = True
        recipe["wafer_post_processing"] = {
            "operations": [{
                "name": "Sampling",
                "enabled": True,
                "parameters": {"patch_sampling": "Smart", "hi_res_sampling": "Smart"},
            }]
        }
        ready = RunOneWaferDialog(recipe)
        self.assertTrue(ready.transfer_patches.isEnabled())
        self.assertTrue(ready.transfer_hi_res.isEnabled())

    def test_queue_start_continues_through_ready_jobs_and_skips_waiting_material(self):
        class QueueStore:
            def __init__(self, jobs):
                self.jobs = jobs

            def list_jobs(self):
                return self.jobs

            def save_job(self, job):
                return job

        jobs = [
            {"id": "1", "inspection": "A", "material_id": "MAT-A", "status": "Waiting for Start", "setup": {}},
            {"id": "2", "inspection": "B", "material_id": "MAT-B", "status": "Ready to Run", "setup": {}},
            {"id": "3", "inspection": "C", "material_id": "", "status": "Waiting for Material", "setup": {}},
        ]
        visited = []

        def run(job):
            visited.append(job["id"])
            return [{"status": "Complete", "run_log": []}]

        dialog = InspectionJobQueueDialog(QueueStore(jobs), [], run_callback=run)
        dialog.table.selectRow(0)
        dialog._start()
        self.assertEqual(visited, ["1", "2"])
        self.assertEqual([job["status"] for job in jobs], ["Complete", "Complete", "Waiting for Material"])

        visible_jobs = [{"id": "1", "inspection": "A", "material_id": "MAT-A", "status": "Waiting for Start", "setup": {}}]
        visible_visited = []

        def run_visible(job):
            visible_visited.append(job["id"])
            return [{"status": "Complete", "run_log": []}]

        visible = InspectionJobQueueDialog(QueueStore(visible_jobs), [], run_callback=run_visible)
        visible.show()
        self.app.processEvents()
        visible.table.selectRow(0)
        visible._start()
        self.app.processEvents()
        self.assertFalse(visible.isVisible())
        self.assertEqual(visible_visited, [])
        self.assertEqual([job["id"] for job in visible._pending_runnable], ["1"])
        visible._run_ready_jobs(visible._pending_runnable)
        self.assertEqual(visible_visited, ["1"])
        visible.close()

        dialog.table.selectRow(2)
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.warning") as warning:
            dialog._start()
        warning.assert_called_once()

    def test_queue_keeps_running_after_a_job_error(self):
        class QueueStore:
            def __init__(self, jobs):
                self.jobs = jobs

            def list_jobs(self):
                return self.jobs

            def save_job(self, job):
                return job

        jobs = [
            {"id": "1", "inspection": "A", "material_id": "MAT-A", "status": "Waiting for Start", "setup": {}},
            {"id": "2", "inspection": "B", "material_id": "MAT-B", "status": "Ready to Run", "setup": {}},
        ]
        visited = []

        def run(job):
            visited.append(job["id"])
            if job["id"] == "1":
                raise RuntimeError("alignment failed")
            return [{"status": "Complete", "run_log": []}]

        dialog = InspectionJobQueueDialog(QueueStore(jobs), [], run_callback=run)
        dialog.table.selectRow(0)
        dialog._start()
        self.assertEqual(visited, ["1", "2"])
        self.assertEqual(jobs[0]["status"], "Failed")
        self.assertEqual(jobs[1]["status"], "Complete")
        self.assertTrue(any("next job" in item["message"] for item in jobs[0]["run_log"]))

    def test_job_queue_ports_material_association_and_chuck_wafer(self):
        class QueueStore:
            def __init__(self, jobs):
                self.jobs = jobs

            def list_jobs(self):
                return self.jobs

            def save_job(self, job):
                return job

        headers = [
            dialog.table.horizontalHeaderItem(index).text()
            for index in range(5)
            for dialog in [InspectionJobQueueDialog(QueueStore([]), [])]
        ]
        self.assertEqual(headers, ["Status", "Inspection", "Device ID", "Step ID", "Lot ID"])

        idle = InspectionJobQueueDialog(
            QueueStore([]),
            [],
            ports=[
                {"name": "Port 1", "material_id": "", "loaded": True},
                {"name": "Port 2", "material_id": "", "loaded": False},
            ],
        )
        self.assertGreaterEqual(idle.table.rowCount(), 6)
        self.assertIn("NotInUse", idle.port_panels[0].inspection_state.text())
        self.assertIn("CarrierPresentAndUnclamped", idle.port_panels[0].port_state.text())
        self.assertIn("#f6e27a", idle.port_panels[0].styleSheet())
        self.assertIn("ReadyToLoad", idle.port_panels[1].port_state.text())
        blocked = InspectionJobQueueDialog(QueueStore([]), [])
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.warning") as warning:
            blocked._add()
        warning.assert_called_once()

        allowed = InspectionJobQueueDialog(
            QueueStore([]),
            [],
            material_id_system=True,
            wafer_on_chuck=True,
            loaded_slot=7,
            present_slots=[7],
        )
        with patch("puma_ui.modules.run_control.dialogs.random.sample", return_value=[5, 9, 11, 14]), patch(
            "puma_ui.modules.run_control.dialogs.random.randint", return_value=4
        ), patch("puma_ui.modules.run_control.dialogs.JobSetupDialog") as wizard:
            wizard.return_value.exec.return_value = QDialog.Rejected
            wizard.return_value.result_job = None
            allowed._add()
        wizard.assert_called_once()
        self.assertFalse(wizard.call_args.kwargs.get("wafer_loaded"))
        self.assertIsNone(wizard.call_args.kwargs.get("loaded_slot"))
        self.assertEqual(list(wizard.call_args.kwargs.get("present_slots")), [5, 9, 11, 14])

        running_jobs = [{
            "id": "run",
            "inspection": "New2",
            "device": "9.4.102",
            "step": "RLT",
            "cassette": "Port 1",
            "status": "Running",
            "material_id": "POD-1",
            "setup": {"lot_id": "lot1"},
        }]
        running = InspectionJobQueueDialog(QueueStore(running_jobs), [])
        self.assertEqual(running.table.item(0, 0).text(), "Running")
        self.assertEqual(running.table.item(0, 1).text(), "New2")
        self.assertEqual(running.table.item(0, 4).text(), "lot1")
        self.assertEqual(running.table.item(0, 0).background().color().name(), "#000000")
        self.assertFalse(running.start_button.isEnabled())
        self.assertFalse(running.purge_button.isEnabled())
        self.assertIn("Inspecting", running.port_panels[0].inspection_state.text())
        self.assertIn("New2", running.port_panels[0].inspection.text())
        self.assertEqual(running.port_panels[0].wafer_color, "#0033e6")
        self.assertIn("NotInUse", running.port_panels[1].inspection_state.text())
        self.assertEqual(running.port_panels[1].wafer_color, "#111111")

        queued = [
            {
                "id": "p2",
                "inspection": "Metal",
                "cassette": "Port 2",
                "status": "Waiting for Start",
                "material_id": "POD-2",
                "setup": {"lot_id": "lot2"},
            },
            {
                "id": "p1",
                "inspection": "Oxide",
                "cassette": "Port 1",
                "status": "Ready to Run",
                "material_id": "POD-1",
                "setup": {},
            },
        ]
        queue = InspectionJobQueueDialog(QueueStore(queued), [])
        queue.table.selectRow(0)
        self.assertEqual(queue.port_panels[1].wafer_color, "#0033e6")
        self.assertIn("Metal", queue.port_panels[1].inspection.text())
        self.assertIn("Waiting for Start", queue.port_panels[1].inspection_state.text())
        self.assertIn("POD-2", queue.port_panels[1].material_id.text())
        self.assertEqual(queue.port_panels[0].wafer_color, "#111111")
        self.assertIn("NotInUse", queue.port_panels[0].inspection_state.text())
        queue.table.selectRow(1)
        self.assertEqual(queue.port_panels[0].wafer_color, "#0033e6")
        self.assertIn("Oxide", queue.port_panels[0].inspection.text())
        self.assertIn("Ready to Run", queue.port_panels[0].inspection_state.text())
        self.assertEqual(queue.port_panels[1].wafer_color, "#111111")

        matched = [{
            "id": "m1",
            "inspection": "New2",
            "material_id": "POD-9",
            "status": "Waiting for Material",
            "material_associated": False,
            "cassette": "",
            "setup": {"lot_id": "lot1"},
        }]
        visited = []

        def run_matched(job):
            visited.append(job["id"])
            self.assertTrue(job["material_associated"])
            self.assertEqual(job["cassette"], "Port 1")
            return [{"status": "Complete", "run_log": []}]

        matched_dialog = InspectionJobQueueDialog(
            QueueStore(matched),
            [],
            run_callback=run_matched,
            material_id_system=True,
            ports=[
                {"name": "Port 1", "material_id": "POD-9", "loaded": True},
                {"name": "Port 2", "material_id": "", "loaded": False},
            ],
        )
        self.assertEqual(visited, [])
        self.assertEqual(matched[0]["status"], "Ready to Run")
        self.assertTrue(matched[0]["material_associated"])
        matched_dialog.table.selectRow(0)
        matched_dialog._start()
        self.assertEqual(visited, ["m1"])
        self.assertEqual(matched[0]["status"], "Complete")

        chuck_jobs = [{
            "id": "c1",
            "inspection": "New2",
            "material_id": "POD-1",
            "status": "Waiting for Start",
            "setup": {},
        }]

        def run_chuck(job):
            self.assertTrue(job["chuck_wafer_only"])
            self.assertFalse(job["unload_when_complete"])
            return [{"status": "Complete", "run_log": []}]

        chuck = InspectionJobQueueDialog(
            QueueStore(chuck_jobs),
            [],
            run_callback=run_chuck,
            wafer_on_chuck=True,
        )
        chuck.table.selectRow(0)
        chuck._start()
        self.assertEqual(chuck_jobs[0]["status"], "Complete")

        locked = [{
            "id": "lock",
            "inspection": "New2",
            "material_id": "POD-1",
            "status": "Ready to Run",
            "material_associated": True,
            "remote": False,
            "setup": {},
        }]
        locked_dialog = InspectionJobQueueDialog(QueueStore(locked), [])
        locked_dialog.table.selectRow(0)
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.information") as info, patch(
            "puma_ui.modules.run_control.dialogs.JobSetupDialog"
        ) as wizard:
            wizard.return_value.exec.return_value = QDialog.Rejected
            locked_dialog._edit()
        info.assert_called_once()
        self.assertTrue(wizard.call_args.kwargs.get("view_only") or wizard.call_args.args[-1] is True)

        column = RunCommandPage(lambda: None, lambda: None, lambda: None)
        self.assertEqual(column.queue_button.text().replace("\n", " "), "Inspection Queue")
        self.assertEqual(column.log_button.text().replace("\n", " "), "View Run Log")
        self.assertEqual(column.snapshot_button.text().replace("\n", " "), "Snapshot Review")
        self.assertFalse(column.snapshot_button.isEnabled())
        self.assertEqual(column.menu_panel.width(), 148)
        self.assertIsNotNone(column.canvas)
        self.assertIsNotNone(column.info_panel)
        self.assertEqual(column.info_panel.maximumWidth(), 196)

    def test_job_setup_wizard_pages_match_the_manual(self):
        JobSetupDialog._inspection_cache_ids = []
        recipes = [
            {
                "id": "primary", "inspection": "New2", "device": "9.4.102", "step": "RLT", "status": "Valid",
                "tests": [{"name": "T1", "mode": "Random"}, {"name": "T2", "mode": "Random"}],
            },
            {
                "id": "secondary", "inspection": "Other", "device": "9.4.102", "step": "RLT", "status": "Valid",
                "tests": [{"name": "T1", "mode": "Random"}],
            },
        ]
        dialog = JobSetupDialog(recipes)
        self.assertEqual(dialog.windowTitle(), "Job Setup Wizard - Select Inspection.")
        self.assertGreaterEqual(dialog.inspection_table.rowCount(), 10)
        self.assertEqual(
            [dialog.inspection_table.horizontalHeaderItem(index).text() for index in range(3)],
            ["Inspection", "Device ID", "Step ID"],
        )
        self.assertEqual(dialog.inspection_table.item(0, 0).text(), "")
        self.assertEqual(dialog.inspection_name.text(), "")
        dialog.inspection_name.setText("New2")
        dialog._add_inspection()
        self.assertEqual(dialog.inspection_table.item(0, 0).text(), "New2")
        self.assertEqual(dialog.inspection_name.text(), r"9.4.102\RLT\New2")
        self.assertFalse(dialog.add_button.isEnabled())
        plan_headers = [
            dialog.plan_table.horizontalHeaderItem(index).text()
            for index in range(dialog.plan_table.columnCount())
        ]
        self.assertEqual(plan_headers[:5], ["Slot", "", "Wafer Id", "Run Order", "Inspection"])
        self.assertEqual(plan_headers[5:7], ["1", "2"])
        dialog.show()
        dialog._fit_lot_plan_columns()
        self.assertFalse(dialog.plan_table.isColumnHidden(5))
        self.assertFalse(dialog.plan_table.isColumnHidden(6))
        self.assertGreater(dialog.plan_table.columnWidth(5), 0)
        self.assertGreater(dialog.plan_table.columnWidth(6), 0)
        dialog._toggle_advanced()
        self.assertFalse(dialog.plan_table.isColumnHidden(5))
        self.assertFalse(dialog.plan_table.isColumnHidden(6))
        self.assertGreater(dialog.plan_table.columnWidth(5), 0)
        self.assertGreater(dialog.plan_table.columnWidth(6), 0)
        occupied = JobSetupDialog(recipes, present_slots=[5, 9, 11, 14])
        self.assertEqual(occupied.all_slots.currentText(), "")
        self.assertEqual(
            [occupied.all_slots.itemText(index) for index in range(occupied.all_slots.count())],
            ["", "New2"],
        )
        self.assertEqual(occupied.plan_inspections[5].currentText(), "")
        self.assertFalse(occupied.plan_inspections[1].isEnabled())
        self.assertEqual(occupied.plan_inspections[1].currentText(), "")
        occupied.resize(960, 820)
        occupied.show()
        occupied._fit_lot_plan_columns()
        last = occupied.test_column + 1
        right = occupied.plan_table.columnViewportPosition(last) + occupied.plan_table.columnWidth(last)
        self.assertLessEqual(right, occupied.plan_table.viewport().width())
        self.assertEqual(occupied.plan_table.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        occupied.all_slots.setCurrentIndex(1)
        self.assertEqual(occupied.plan_inspections[5].currentText(), "New2")
        self.assertEqual(occupied.plan_inspections[1].currentText(), "")
        self.assertEqual(
            [occupied.plan_table.horizontalHeaderItem(index).text() for index in range(5, 7)],
            ["1", "2"],
        )
        self.assertEqual(
            sorted(slot for slot, check in occupied.plan_checks.items() if check.isChecked()),
            [5, 9, 11, 14],
        )
        self.assertFalse(occupied.plan_checks[1].isEnabled())
        self.assertTrue(occupied.plan_visible_tests[5][0].isChecked())
        self.assertTrue(occupied.plan_visible_tests[5][1].isChecked())
        with patch("puma_ui.modules.select_inspection.OpenInspectionRecipeDialog") as picker:
            picker.return_value.exec.return_value = QDialog.Accepted
            picker.return_value.selected_recipe = recipes[1]
            occupied._add_inspection_batch()
        self.assertIn("Other", [occupied.all_slots.itemText(index) for index in range(occupied.all_slots.count())])
        self.assertGreaterEqual(occupied.plan_inspections[5].findText("Other"), 0)
        dialog.plan_inspections[1].setCurrentIndex(dialog.plan_inspections[1].findData("primary"))
        dialog.plan_visible_tests[1][0].setChecked(False)
        self.assertFalse(dialog.plan_test_checks[(1, "primary", "T1")].isChecked())
        self.assertTrue(dialog.plan_visible_tests[1][1].isEnabled())
        dialog.inspection_name.setText("oth")
        self.assertFalse(dialog.inspection_matches.isHidden())
        self.assertIn("Other", dialog.inspection_matches.item(0).text())
        dialog._choose_inspection_match(dialog.inspection_matches.item(0))
        self.assertEqual(dialog.inspection_name.text(), r"9.4.102\RLT\Other")
        self.assertTrue(dialog.inspection_matches.isHidden())
        self.assertTrue(dialog.add_button.isEnabled())
        with patch("puma_ui.modules.select_inspection.OpenInspectionRecipeDialog") as picker:
            picker.return_value.exec.return_value = QDialog.Rejected
            picker.return_value.selected_recipe = None
            dialog._browse_inspection()
            self.assertEqual(picker.call_args.args[0], dialog)
            self.assertEqual([item["id"] for item in picker.call_args.kwargs["recipes"]], ["primary", "secondary"])
            self.assertFalse(picker.call_args.kwargs["bind_folders"])
            picker.return_value.exec.return_value = QDialog.Accepted
            picker.return_value.selected_recipe = recipes[1]
            dialog._browse_inspection()
        self.assertIn("secondary", JobSetupDialog._inspection_cache_ids)
        dialog._add_inspection()
        self.assertIn("secondary", JobSetupDialog._inspection_cache_ids)
        again = JobSetupDialog(recipes)
        listed = {
            again.inspection_list.item(row).data(Qt.UserRole)
            for row in range(again.inspection_list.count())
            if again.inspection_list.item(row).checkState() == Qt.Checked
        }
        self.assertIn("secondary", listed)
        again._reset_inspections()
        self.assertEqual(JobSetupDialog._inspection_cache_ids, [])

        dialog._next()
        self.assertEqual(dialog.windowTitle(), "Job Setup Wizard - Cassette Data Specification.")
        self.assertEqual(dialog.cassette_mode.currentText(), "Use Material ID")
        self.assertEqual(
            [dialog.cassette_mode.itemText(index) for index in range(dialog.cassette_mode.count())],
            ["Use Material ID", "Port 1", "Port 2"],
        )
        dialog.cassette_mode.setCurrentText("Port 2")
        self.assertEqual(dialog.cassette.currentText(), "Port 2")
        self.assertFalse(dialog.use_map.isChecked())
        self.assertNotEqual(dialog.use_map.parent(), dialog.map_table.horizontalHeader())
        dialog.use_map.setChecked(True)
        self.assertEqual(dialog.map_table.cellWidget(0, 0), dialog.use_map)
        dialog._map_cell_clicked(1, 1)
        self.assertTrue(dialog.map_checks[25].isChecked())

        skipped = JobSetupDialog(recipes, check_cassette_map=False, material_id_system=False)
        self.assertTrue(skipped.skip_cassette)
        skipped._check_recipe("primary", True)
        skipped._next()
        self.assertEqual(skipped.tabs.currentIndex(), 2)
        self.assertIn("Lot Plan", skipped.windowTitle())

        loaded = JobSetupDialog(recipes, wafer_loaded=True, loaded_slot=4, present_slots=[4, 12])
        self.assertTrue(loaded.skip_cassette)
        self.assertTrue(loaded.plan_checks[4].isChecked())
        self.assertFalse(loaded.plan_checks[1].isEnabled())
        self.assertFalse(loaded.plan_checks[1].isChecked())
        loaded_icon = loaded.plan_table.cellWidget(21, 1).pixmap()
        mapped_icon = loaded.plan_table.cellWidget(13, 1).pixmap()
        empty_icon = loaded.plan_table.cellWidget(0, 1).pixmap()
        self.assertIsNotNone(loaded_icon)
        self.assertFalse(loaded_icon.isNull())
        self.assertIsNotNone(mapped_icon)
        self.assertFalse(mapped_icon.isNull())
        self.assertTrue(empty_icon is None or empty_icon.isNull())
        present, source, on_chuck = wafer_presence_from_runtime({
            "selected_port": 1,
            "wafer_loaded": True,
            "wafer_source_slot": 7,
            "slot_states": {1: {7: "Aligned", 3: "Present", 2: "Absent"}},
        })
        self.assertEqual(present, [3, 7])
        self.assertEqual(source, 7)
        self.assertTrue(on_chuck)

        ordered = JobSetupDialog(recipes, job_run_order="TOP_DOWN")
        ordered.plan_checks[1].setChecked(False)
        ordered.plan_checks[5].setChecked(True)
        ordered.plan_checks[9].setChecked(True)
        self.assertEqual(ordered.plan_run_orders[9].text(), "1")
        self.assertEqual(ordered.plan_run_orders[5].text(), "2")
        ordered.slot_order_edit.setText("9,11,5")
        ordered._apply_slot_order_text()
        self.assertEqual(ordered.slot_order.currentText(), "Random")
        self.assertEqual(ordered.plan_run_orders[9].text(), "1")
        self.assertEqual(ordered.plan_run_orders[11].text(), "2")
        self.assertEqual(ordered.plan_run_orders[5].text(), "3")

        counted = JobSetupDialog(
            [{
                **recipes[0],
                "lot_plan": {"repeat_count": 4},
            }, recipes[1]],
            present_slots=[5, 9],
        )
        counted._check_recipe("primary", True)
        self.assertEqual(counted.repeat_count.value(), 4)
        self.assertFalse(counted.repeat_count.isHidden())
        self.assertFalse(counted.plan_wafer_ids[1].isEnabled())
        self.assertTrue(counted.plan_wafer_ids[5].isEnabled())
        counted.plan_wafer_ids[5].setText("W05")
        counted.plan_inspections[5].setCurrentIndex(counted.plan_inspections[5].findData("primary"))
        counted._populate_from_slot(5)
        self.assertEqual(counted.plan_wafer_ids[9].text(), "W05")
        counted.plan_visible_tests[5][0].setChecked(False)
        counted._set_test_column(0, True)
        self.assertTrue(counted.plan_visible_tests[5][0].isChecked())
        self.assertEqual(counted.lot_map_group.title(), "Inspection - Lot ID Map")
        self.assertEqual(
            [counted.lot_table.horizontalHeaderItem(index).text() for index in range(7)],
            [
                "Inspection", "Lot ID", "Result File Action", "Auto Transfer",
                "Transfer Patches", "Transfer Hi-Res", "Instant Review",
            ],
        )
        self.assertTrue(counted.auto_transfer.isChecked())
        self.assertFalse(counted.instant_review.isChecked())
        self.assertEqual(counted.lot_table.item(0, 0).text(), r"9.4.102\RLT\New2")
        lot_field = counted.lot_table.cellWidget(0, 1)
        self.assertIsInstance(lot_field, QLineEdit)
        self.assertFalse(lot_field.isReadOnly())
        lot_field.setText("LOT-CLICK")
        self.assertEqual(counted.lot_table.item(0, 1).text(), "LOT-CLICK")
        counted.close()

        class UnloadStore:
            def __init__(self):
                self.jobs = [{
                    "id": "j1",
                    "inspection": "New2",
                    "cassette": "Port 1",
                    "status": "Waiting for Start",
                    "material_id": "POD",
                    "setup": {},
                }]

            def list_jobs(self):
                return self.jobs

            def save_job(self, job):
                return job

            def remove_job(self, job_id):
                self.jobs = [job for job in self.jobs if job.get("id") != job_id]

        queue = InspectionJobQueueDialog(
            UnloadStore(),
            [],
            ports=[{"name": "Port 1", "loaded": True, "material_id": "POD"}],
        )
        queue._unload_choice = lambda: "Delete and Unload"
        self.assertEqual(queue.request_cassette_unload("Port 1"), "delete")
        self.assertEqual(queue.store.jobs, [])
        queue.close()

        self.assertTrue(JobSetupDialog(recipes).read_wafer_id.isHidden())
        shown = JobSetupDialog(recipes, wafer_id_system=True, wafer_id_read_enable=True)
        self.assertFalse(shown.read_wafer_id.isHidden())
        self.assertEqual(shown.read_wafer_id.text(), "Read Wafer ID")

    def test_pause_and_cancel_wait_until_alignment_finishes(self):
        recipe = {
            "id": "abort-recipe",
            "inspection": "Abort",
            "tests": [{"name": "Test 1", "mode": "Random"}],
        }
        setup = default_run_setup(recipe)
        dialog = RunStatusDialog(recipe, setup, auto_start=False)
        dialog.progress_value = 4
        dialog._toggle_pause()
        self.assertTrue(dialog.pending_pause)
        self.assertEqual(dialog.pause_button.text(), "Pause Pending")
        self.assertIn("alignment will complete first", dialog.message.text())
        dialog._advance()
        dialog._advance()
        dialog._advance()
        self.assertFalse(dialog.pending_pause)
        self.assertTrue(dialog.paused)
        self.assertEqual(dialog.pause_button.text(), "Continue")
        dialog._toggle_pause()
        self.assertFalse(dialog.paused)
        self.assertEqual(dialog.pause_button.text(), "Pause")

        held = RunStatusDialog(recipe, setup, auto_start=False)
        held.progress_value = 8
        held.pending_abort = "Abort entire run"
        held._advance()
        held._advance()
        self.assertTrue(held.finished)
        self.assertEqual(held.results[-1]["status"], "Aborted")
        self.assertIn("aborted", held.message.text().lower())
        dialog.finished = True
        dialog.close()
        held.close()

    def test_run_status_stays_open_until_the_run_finishes(self):
        recipe = {"inspection": "Run", "tests": [{"name": "Test 1", "mode": "Random"}]}
        dialog = RunStatusDialog(recipe, default_run_setup(recipe), auto_start=False)
        dialog.show()
        self.app.processEvents()
        self.assertIn("Preparing", dialog.message.text())
        dialog.close()
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.finished)
        dialog._complete()
        dialog.close()
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(inspecting_status_message(0), "Inspecting...")
        self.assertEqual(inspecting_status_message(10), "Inspecting...")
        self.assertEqual(inspecting_status_message(16), "Inspecting...Swath 1 of 31.")
        self.assertIn("Swath", inspecting_status_message(40))
        self.assertTrue(inspecting_status_message(40).endswith("of 31."))

    def test_wafer_map_draws_the_scan_line_and_only_scanned_defects(self):
        canvas = SetupRunWaferCanvas()
        canvas.resize(420, 420)
        canvas.show()
        self.app.processEvents()

        def blue_pixels():
            image = canvas.grab().toImage()
            count = 0
            for y in range(0, image.height(), 2):
                for x in range(0, image.width(), 2):
                    color = image.pixelColor(x, y)
                    if color.blue() > 170 and color.green() < 110 and color.red() < 70:
                        count += 1
            return count

        def green_pixels():
            image = canvas.grab().toImage()
            count = 0
            for y in range(0, image.height(), 2):
                for x in range(0, image.width(), 2):
                    color = image.pixelColor(x, y)
                    if color.green() > 140 and color.red() < 90 and color.blue() < 90:
                        count += 1
            return count

        canvas.set_scan(7, [(0.0, 0.75), (0.0, -0.75)])
        self.app.processEvents()
        self.assertGreater(green_pixels(), 4)
        scanned = blue_pixels()
        self.assertGreater(scanned, 0)
        canvas.set_scan(1, [(0.0, -0.75)])
        self.app.processEvents()
        self.assertEqual(blue_pixels(), 0)
        self.assertGreater(green_pixels(), 4)
        canvas.set_scan(0, [])
        self.app.processEvents()
        self.assertEqual(green_pixels(), 0)

    def test_run_wafer_map_is_white_with_gray_dies_and_the_recipe_fiducial(self):
        canvas = SetupRunWaferCanvas()
        canvas.resize(420, 420)
        canvas.show()
        self.app.processEvents()

        def color_at(x, y):
            return canvas.grab().toImage().pixelColor(int(x), int(y))

        side = min(canvas.width(), canvas.height()) - 26
        origin = (canvas.width() - side) / 2
        radius = side / 2
        center = origin + radius
        # Just inside the bottom rim, where a down notch is cut.
        bottom = center + radius - side * 0.02
        top = center - radius + side * 0.02
        canvas.set_wafer_fiducial(180, "Notched")
        self.app.processEvents()
        self.assertEqual(canvas._fiducial, (180, "notch"))
        center_color = color_at(center, center)
        self.assertGreater(center_color.red(), 190)
        self.assertGreater(center_color.green(), 190)
        notch = color_at(center, bottom)
        self.assertLess(notch.red(), 160)
        self.assertLess(abs(notch.red() - notch.blue()), 20)
        opposite = color_at(center, top)
        self.assertGreater(opposite.red(), 200)

        canvas.set_wafer_fiducial(0, "Notched")
        self.app.processEvents()
        self.assertLess(color_at(center, top).red(), 160)
        self.assertGreater(color_at(center, bottom).red(), 200)

        canvas.set_wafer_fiducial(90, "Flat")
        self.app.processEvents()
        self.assertEqual(canvas._fiducial, (90, "flat"))
        right = center + radius - side * 0.015
        self.assertLess(color_at(right, center).red(), 160)
        self.assertGreater(color_at(center - radius + side * 0.02, center).red(), 200)

    def test_mock_defects_sit_on_dies_selected_for_inspection(self):
        canvas = SetupRunWaferCanvas()
        canvas.set_scan(31, [(0.0, 0.0), (0.0, 0.98)])
        markers = canvas.scan_marker_points()
        self.assertEqual(len(markers), 2)
        span = 2 * canvas.DIE_SCALE / canvas.GRID

        def distance(point):
            return (point[0] ** 2 + point[1] ** 2) ** 0.5

        self.assertLess(abs(markers[0][0]) + abs(markers[0][1]), span)
        self.assertLess(distance(markers[1]), 0.92)

        canvas.set_sample_plan({"overrides": {"0,0": "Do Not Inspect"}})
        canvas.set_scan(31, [(0.0, 0.0)])
        moved = canvas.scan_marker_points()[0]
        self.assertGreater(distance(moved), span * 0.5)
        self.assertLess(distance(moved), span * 1.6)
        calls = {"count": 0}
        original = canvas._die_index

        def counting():
            calls["count"] += 1
            return original()

        canvas._die_index = counting
        canvas.set_scan(20, [(0.0, 0.0)])
        canvas.scan_marker_points()
        self.assertEqual(calls["count"], 0)

    def test_lot_summary_marks_the_failed_wafer(self):
        from puma_ui.modules.run_control.setup_view import SetupRunLotSummary

        summary = SetupRunLotSummary()
        summary.apply_context(
            {"inspection": "FailLot", "run_setup": {"lot_id": "FAIL-1", "wafer_id": "W03"}},
            {"wafer_source_slot": 3},
            {
                "passed": 0,
                "failed": 1,
                "inspected": 1,
                "total": 1,
                "slot_defects": 4,
                "wafer_status": "Fail",
                "failure_reason": "Automatic wafer alignment failed. Correct the problem and run the inspection again.",
            },
        )
        self.assertIn("0 / 1 / 0", summary.tally_value.text())
        self.assertIn("#d31212", summary.status_mark.styleSheet())
        self.assertIn("run the inspection again", summary.failure_note.text())
        failed_row = next(
            row for row in range(summary.slot_table.rowCount())
            if summary.slot_table.item(row, 0).text() == "3"
        )
        self.assertEqual(summary.slot_table.item(failed_row, 1).text(), "W03")
        self.assertEqual(summary.slot_table.item(failed_row, 1).foreground().color().name(), "#9d1c1c")
        self.assertEqual(summary.slot_table.columnCount(), 10)
        self.assertEqual(summary.slot_table.horizontalHeaderItem(9).text(), "Time")
        repeated = SetupRunLotSummary()
        repeated.apply_context(
            {"inspection": "LotPlan10Repeats", "run_setup": {"lot_id": "test"}},
            {},
            {
                "passed": 2,
                "failed": 0,
                "inspected": 2,
                "total": 2,
                "repeats": [
                    {"slot": 1, "repeat": 1, "defects": 253, "passed": True},
                    {"slot": 1, "repeat": 2, "defects": 292, "passed": True},
                ],
            },
        )
        self.assertEqual(repeated.slot_table.horizontalHeaderItem(1).text(), "Repeat")
        self.assertEqual(repeated.slot_table.item(0, 0).text(), "1")
        self.assertEqual(repeated.slot_table.item(1, 1).text(), "2")
        summary.close()
        repeated.close()

        from puma_ui.modules.run_control.setup_view import LotSummaryStatusLegendDialog

        legend = LotSummaryStatusLegendDialog()
        self.assertEqual(legend.windowTitle(), "Lot Summary Status Legend")
        labels = [child.text() for child in legend.findChildren(QLabel)]
        self.assertIn("Wafer Not Scheduled For Run", labels)
        self.assertIn("Wafer Scheduled For Run", labels)
        self.assertIn("Lot/Wafer Inspection Failed", labels)
        self.assertIn("Lot/Wafer Inspection Completed Successfully", labels)
        self.assertIn("Wafer Inspection Completed With DropOut Defects", labels)
        legend.close()

        filled = SetupRunLotSummary()
        filled.apply_context(
            {"inspection": "No_RTL", "device": "9.4.102", "step": "RLT", "run_setup": {"lot_id": "Test"}},
            {"selected_port": 1},
            {
                "passed": 1,
                "failed": 0,
                "inspected": 1,
                "total": 2,
                "scheduled_slots": [8, 9],
                "wafers": [{
                    "slot": 8,
                    "wafer_id": "@08",
                    "defects": 346,
                    "merged": 2279.76,
                    "density": 0.12270,
                    "def_t1": 323,
                    "def_t2": 23,
                    "passed": True,
                }],
            },
        )
        filled_row = next(
            row for row in range(filled.slot_table.rowCount())
            if filled.slot_table.item(row, 0).text() == "8"
        )
        self.assertEqual(filled.slot_table.item(filled_row, 1).text(), "@08")
        self.assertEqual(filled.slot_table.item(filled_row, 2).text(), "346")
        self.assertFalse(filled.slot_table.item(filled_row, 0).icon().isNull())

        class SummaryHost(QWidget):
            def __init__(self):
                super().__init__()
                self.calls = 0
                self.lot_summary_action = self

            def isChecked(self):
                return True

            def blockSignals(self, _value):
                return None

            def setChecked(self, _value):
                return None

            def _lot_summary_closed(self):
                self.calls += 1

        host = SummaryHost()
        hosted = SetupRunLotSummary(host)
        hosted.show()
        self.app.processEvents()
        hosted.close()
        self.app.processEvents()
        self.assertEqual(host.calls, 1)
        filled.close()

    def test_print_on_run_notices_do_not_block_later_print_jobs(self):
        recipe = {
            "id": "print-recipe",
            "inspection": "Print",
            "tests": [
                {"name": "Test 1", "mode": "Random"},
                {"name": "Test 2", "mode": "Random"},
            ],
        }
        setup = default_run_setup(recipe)
        setup.update({"lot_id": "PRINT-1", "wafer_id": "W01"})
        dialog = RunStatusDialog(
            recipe,
            setup,
            auto_start=False,
            print_settings={
                "wafer_map_after_each_test": True,
                "run_log_after_run": True,
            },
        )
        dialog.show()
        while dialog.progress_value < 100 and not dialog.finished:
            dialog._advance()
        self.assertTrue(dialog.finished)
        wafer_jobs = [job for job in dialog.print_jobs if job["kind"] == "wafer_map"]
        log_jobs = [job for job in dialog.print_jobs if job["kind"] == "run_log"]
        self.assertEqual([job["title"] for job in wafer_jobs], ["Wafer map after Test 1", "Wafer map after Test 2"])
        self.assertEqual(len(log_jobs), 1)
        self.assertGreaterEqual(len(dialog.print_notices), 3)
        self.assertTrue(all(not notice.isModal() for notice in dialog.print_notices))
        self.assertTrue(dialog.print_notices[0].isVisible())
        self.assertIn("Test 2", dialog.print_notices[1].text())
        for notice in dialog.print_notices:
            notice.close()
        dialog.close()

    def test_snapshot_updates_live_data_and_holds_the_next_repeat(self):
        recipe = {
            "id": "snapshot-recipe",
            "inspection": "Snapshot",
            "device": "D1",
            "step": "S1",
            "tests": [{"name": "Test 1", "mode": "Random"}],
        }
        setup = default_run_setup(recipe)
        setup.update({"lot_id": "SNAP-1", "repeat_test": True, "repeat_count": 2})
        observed = {}

        def review_snapshot(_snapshot, snapshot_mode, updater):
            observed["mode"] = snapshot_mode
            first = updater()["defect_count"]
            dialog.progress_value = 96
            dialog._advance()
            observed["second"] = updater()["defect_count"]
            observed["first"] = first
            observed["held"] = dialog.pending_next_repeat
            observed["repeat_while_open"] = dialog.current_repeat

        dialog = RunStatusDialog(
            recipe,
            setup,
            snapshot_callback=review_snapshot,
            auto_start=False,
        )
        dialog.progress_value = 20
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.information") as notice:
            dialog._snapshot()
        notice.assert_called_once()
        self.assertIn("cannot proceed to the next lot", dialog.message.text())
        self.assertTrue(observed["mode"])
        self.assertGreater(observed["second"], observed["first"])
        self.assertTrue(observed["held"])
        self.assertEqual(observed["repeat_while_open"], 1)
        self.assertEqual(dialog.current_repeat, 2)
        self.assertFalse(dialog.pending_next_repeat)

    def test_review_update_snapshot_replaces_defects_and_disables_when_complete(self):
        initial = {
            "id": "snapshot",
            "status": "Running",
            "inspection": "Snapshot",
            "defects": [{"id": 1, "die_x": 0, "die_y": 0}],
            "defect_count": 1,
        }
        updated = {
            **initial,
            "status": "Complete",
            "snapshot_complete": True,
            "defects": [
                {"id": 1, "die_x": 0, "die_y": 0},
                {"id": 2, "die_x": 1, "die_y": 0},
            ],
            "defect_count": 2,
        }
        workspace = ReviewWorkspace(
            initial,
            snapshot_mode=True,
            snapshot_update_callback=lambda: updated,
        )
        workspace._update_snapshot()
        self.assertEqual(workspace.result["defect_count"], 2)
        self.assertFalse(workspace.update_snapshot.isEnabled())

    def test_snapshot_review_splits_complete_data_from_machine_free(self):
        from puma_ui.modules.results_review.dialogs import DefectFilterDialog

        recipe = {
            "id": "snapshot-gates",
            "inspection": "Snapshot",
            "tests": [{"name": "Test 1", "mode": "Random"}],
        }
        dialog = RunStatusDialog(recipe, default_run_setup(recipe), auto_start=False)
        dialog.progress_value = 20
        early = dialog._snapshot_result()
        self.assertFalse(early["snapshot_complete"])
        self.assertFalse(early["machine_free"])
        dialog.progress_value = 90
        swathed = dialog._snapshot_result()
        self.assertFalse(swathed["snapshot_complete"])
        self.assertTrue(swathed["machine_free"])
        dialog.finished = True
        dialog.results = [swathed]
        finished = dialog._snapshot_result()
        self.assertTrue(finished["snapshot_complete"])
        self.assertTrue(finished["machine_free"])

        partial = {
            "id": "snapshot",
            "status": "Running",
            "inspection": "Snapshot",
            "wafer_id": "W01",
            "lot_wafer_ids": ["W01", "W02"],
            "snapshot_complete": False,
            "machine_free": False,
            "defects": [{
                "id": 1,
                "die_x": 0,
                "die_y": 0,
                "cluster_id": 7,
                "class_code": 3,
                "test": "Test 1",
            }],
            "defect_count": 1,
        }
        workspace = ReviewWorkspace(partial, snapshot_mode=True)
        workspace.show()
        self.assertFalse(workspace.send_lot.isEnabled())
        self.assertFalse(workspace.send_images.isEnabled())
        self.assertFalse(workspace.run_classifiers.isEnabled())
        self.assertFalse(workspace.sample_marked_action.isEnabled())
        self.assertFalse(workspace.optics_toolbar_host.isEnabled())
        self.assertFalse(workspace.load_snapshot_wafer.isEnabled())
        self.assertTrue(workspace.snapshot_wafer_choice.isEnabled())
        self.assertEqual(workspace.snapshot_wafer_choice.count(), 2)
        self.assertFalse(workspace.view_camera_action.isEnabled())
        self.assertFalse(workspace.snapshot_stage_box.isEnabled())
        self.assertFalse(workspace.image_widgets[0].isEnabled())
        self.assertNotIn("cluster_id", workspace.grid_columns)
        self.assertNotIn("class_code", workspace.grid_columns)
        self.assertNotIn("sample", workspace.grid_columns)
        self.assertFalse(workspace.detail_cluster.isVisible())
        charts = [
            workspace.chart_dimension.itemText(index)
            for index in range(workspace.chart_dimension.count())
        ]
        self.assertNotIn("Class Code", charts)
        self.assertNotIn("Cluster ID", charts)
        workspace.summary_mode.setCurrentText("Test Summary")
        self.assertIn("not available until post-processing", workspace.summary.text())

        partial["machine_free"] = True
        workspace.result = partial
        workspace._refresh_snapshot_controls()
        self.assertTrue(workspace.optics_toolbar_host.isEnabled())
        self.assertTrue(workspace.load_snapshot_wafer.isEnabled())
        self.assertTrue(workspace.view_camera_action.isEnabled())
        self.assertTrue(workspace.snapshot_stage_box.isEnabled())
        self.assertTrue(workspace.image_widgets[0].isEnabled())
        self.assertFalse(workspace.send_lot.isEnabled())
        self.assertFalse(workspace.run_classifiers.isEnabled())
        self.assertNotIn("cluster_id", workspace.grid_columns)

        partial["snapshot_complete"] = True
        workspace.result = partial
        workspace._refresh_snapshot_controls()
        self.assertTrue(workspace.send_lot.isEnabled())
        self.assertTrue(workspace.run_classifiers.isEnabled())
        self.assertTrue(workspace.sample_marked_action.isEnabled())
        self.assertIn("cluster_id", workspace.grid_columns)
        self.assertIn("class_code", workspace.grid_columns)
        restored = [
            workspace.chart_dimension.itemText(index)
            for index in range(workspace.chart_dimension.count())
        ]
        self.assertIn("Class Code", restored)
        self.assertTrue(workspace.detail_cluster.isVisible())
        self.assertIn("Clusters:", workspace.summary.text())
        self.assertIn("Die Inspected:", workspace.summary.text())

        blocked = DefectFilterDialog(partial, post_processing=False)
        self.assertFalse(blocked.cluster_mode.isEnabled())
        self.assertFalse(blocked.repeater_mode.isEnabled())
        class_index = next(
            index for index in range(blocked.tabs.count())
            if blocked.tabs.tabText(index) == "Class Code"
        )
        self.assertFalse(blocked.tabs.isTabEnabled(class_index))
        workspace.close()

    def test_manual_alignment_prompt_uses_config_and_does_not_save_the_recipe(self):
        self.assertFalse(manual_alignment_enabled({}))
        self.assertFalse(manual_alignment_enabled({"DO_MANUAL_ALIGNMENT": "0"}))
        self.assertTrue(manual_alignment_enabled({"config_xml": {"DO_MANUAL_ALIGNMENT": "1"}}))

        default_prompt = AlignmentFailedDialog()
        self.assertIn("25 seconds", default_prompt.countdown.text())
        default_prompt.close()

        prompt = AlignmentFailedDialog(seconds=60)
        self.assertEqual(prompt.windowTitle(), "Alignment Failed")
        prompt_text = " ".join(label.text() for label in prompt.findChildren(QLabel))
        self.assertIn("Would you like to perform Manual Alignment?", prompt_text)
        self.assertIn("No will unload the wafer", prompt_text)
        self.assertIn("60 seconds", prompt.countdown.text())
        prompt._stop()
        prompt._tick()
        self.assertEqual(prompt.choice, "")
        prompt._yes()
        self.assertEqual(prompt.choice, "yes")

        expired = AlignmentFailedDialog(kind="registration", seconds=1)
        expired._tick()
        self.assertEqual(expired.choice, "timeout")
        self.assertEqual(expired.windowTitle(), "Registration Failed")

        recipe = {
            "id": "manual-align",
            "inspection": "Manual",
            "tests": [{"name": "Test 1", "mode": "Random"}],
            "alignment": {"sites_defined": True, "mode": "DF", "site_coordinates": [[0, 0], [1, 1]]},
            "_inspection_config": {"DO_MANUAL_ALIGNMENT": "1"},
        }
        stored = recipe["alignment"]
        setup = default_run_setup(recipe)
        setup.update({"lot_id": "ALIGN-1", "simulate_failure": "alignment", "repeat_test": True, "repeat_count": 2})

        class Host(QWidget):
            def __init__(self):
                super().__init__()
                self.optics_enabled = False
                self.recipe_store = type("Store", (), {
                    "get_preferences": staticmethod(lambda: {"communication": {"control_mode": "Remote"}}),
                })()

            def enable_optics_for_manual_alignment(self):
                self.optics_enabled = True

        host = Host()
        dialog = RunStatusDialog(recipe, setup, auto_start=False, parent=host)
        declined = AlignmentFailedDialog(seconds=60)
        declined.choice = "no"
        declined.exec = lambda: QDialog.Accepted
        with patch("puma_ui.modules.run_control.dialogs.AlignmentFailedDialog", return_value=declined):
            recovered = dialog._recover_startup_failure()
        self.assertFalse(recovered)
        self.assertFalse(dialog.finished)
        self.assertEqual(dialog.current_repeat, 2)
        self.assertIn("unloaded", dialog.message.text().lower())
        self.assertEqual(recipe["alignment"], stored)

        dialog.current_repeat = 1
        dialog.finished = False
        dialog.failure_checked = False
        accepted = AlignmentFailedDialog(seconds=60)
        accepted.choice = "yes"
        accepted.exec = lambda: QDialog.Accepted

        captured = {}

        class FakeMenu:
            def __init__(self, *_args, **_kwargs):
                captured["args"] = _args
                self.alignment_result = {"aligned": True, "site_coordinates": [[9, 9]]}

            def exec(self):
                return QDialog.Accepted

        with patch("puma_ui.modules.run_control.dialogs.AlignmentFailedDialog", return_value=accepted), patch(
            "puma_ui.modules.run_control.dialogs.AlignmentMenuDialog",
            FakeMenu,
        ):
            recovered = dialog._recover_startup_failure()
        self.assertTrue(recovered)
        self.assertEqual(captured["args"][1]["mode"], "DF")
        self.assertTrue(captured["args"][1]["_start_manual_alignment"])
        self.assertTrue(captured["args"][1]["_manual_alignment_enabled"])
        self.assertTrue(captured["args"][1]["_alignment_failed"])
        self.assertTrue(host.optics_enabled)
        self.assertFalse(dialog.setup["manual_recovery"]["saved_to_recipe"])
        self.assertEqual(recipe["alignment"], stored)
        self.assertIn("inspection continues", dialog.message.text())
        dialog.finished = True
        dialog.close()
        prompt.close()
        expired.close()
        host.close()

    def test_run_failure_skips_manual_prompt_when_manual_recovery_is_disabled(self):
        recipe = {
            "id": "failure-recipe",
            "inspection": "Failure",
            "tests": [{"name": "Test 1", "mode": "Random"}],
            "manual_alignment_enabled": False,
        }
        setup = default_run_setup(recipe)
        setup.update({"lot_id": "FAIL-1", "simulate_failure": "alignment"})
        dialog = RunStatusDialog(recipe, setup, auto_start=False)
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.question") as question:
            recovered = dialog._recover_startup_failure()
        question.assert_not_called()
        self.assertFalse(recovered)
        self.assertEqual(dialog.results[-1]["status"], "Failed")
        self.assertIn("DO_MANUAL_ALIGNMENT = 0", dialog.results[-1]["failure_reason"])
        self.assertIn("not inspected", dialog.results[-1]["failure_reason"])
        self.assertIn("unloaded", dialog.results[-1]["failure_reason"])

    def test_temporary_alignment_is_reused_for_later_wafers_in_the_lot(self):
        self.assertFalse(temporary_alignment_enabled({}))
        self.assertFalse(temporary_alignment_enabled({
            "STORE_MANUAL_ALIGNMENT_INFO_FOR_MULTI_WAFERS_LOT": "0",
        }))
        self.assertTrue(temporary_alignment_enabled({
            "config_xml": {"STORE_MANUAL_ALIGNMENT_INFO_FOR_MULTI_WAFERS_LOT": "1"},
        }))
        temporary_prompt = AlignmentFailedDialog(temporary=True)
        temporary_text = " ".join(label.text() for label in temporary_prompt.findChildren(QLabel))
        self.assertEqual(temporary_prompt.windowTitle(), "Alignment Failed")
        self.assertIn("Alignment failed with registration error.", temporary_text)
        self.assertIn("Temporary Manual Alignment", temporary_text)
        self.assertIn("next wafer in the lot", temporary_text)
        self.assertIn("20 seconds", temporary_prompt.countdown.text())
        temporary_prompt._stop()
        self.assertEqual(temporary_prompt.countdown.text(), "Automatic unload is stopped.")
        plain = AlignmentFailedDialog()
        plain_text = " ".join(label.text() for label in plain.findChildren(QLabel))
        self.assertIn("25 seconds", plain.countdown.text())
        self.assertNotIn("Temporary Manual Alignment", plain_text)
        clear_temporary_alignment()

        recipe = {
            "id": "temp-align",
            "inspection": "Temporary",
            "tests": [{"name": "Test 1", "mode": "Random"}],
            "alignment": {
                "sites_defined": True,
                "mode": "DF",
                "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
            },
            "_inspection_config": {
                "DO_MANUAL_ALIGNMENT": "1",
                "STORE_MANUAL_ALIGNMENT_INFO_FOR_MULTI_WAFERS_LOT": "1",
            },
        }
        stored = deepcopy(recipe["alignment"])
        setup = default_run_setup(recipe)
        setup.update({"lot_id": "LOT-A", "simulate_failure": "registration"})

        class MarkedOrigin:
            def __init__(self, *_args, **_kwargs):
                self.marked_position = (40.0, 22.0)
                self.title = ""

            def setWindowTitle(self, title):
                self.title = title

            def exec(self):
                return QDialog.Accepted

        class FakeAlignmentScreen:
            def __init__(self, *_args, **_kwargs):
                self.alignment_result = {
                    "aligned": True,
                    "sites_defined": True,
                    "site_coordinates": [[1.0, 2.0], [3.0, 4.0]],
                }
                self.title = ""

            def setWindowTitle(self, title):
                self.title = title

            def exec(self):
                return QDialog.Accepted

        def choose_parameters(dialog):
            dialog.pixel_size.setCurrentText("SL8685")
            dialog.channel.setCurrentText("1 (Left)")
            return QDialog.Accepted

        real_failed = AlignmentFailedDialog

        def yes_temporary(*args, **kwargs):
            self.assertTrue(kwargs.get("temporary"))
            dialog = real_failed(*args, **kwargs)
            dialog.choice = "yes"
            dialog.exec = lambda: QDialog.Accepted
            return dialog

        def no_temporary(*args, **kwargs):
            self.assertTrue(kwargs.get("temporary"))
            dialog = real_failed(*args, **kwargs)
            dialog.choice = "no"
            dialog.exec = lambda: QDialog.Accepted
            return dialog

        cancelled = RunStatusDialog(recipe, deepcopy(setup), auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            side_effect=yes_temporary,
        ), patch(
            "puma_ui.modules.run_control.dialogs.AutoSiteAlignmentParametersDialog.exec",
            return_value=QDialog.Rejected,
        ):
            self.assertFalse(cancelled._recover_startup_failure())
        self.assertIsNone(current_temporary_alignment("LOT-A", "Temporary"))
        self.assertIn("unloaded", cancelled.message.text().lower())
        self.assertEqual(recipe["alignment"], stored)

        first = RunStatusDialog(recipe, setup, auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            side_effect=yes_temporary,
        ), patch(
            "puma_ui.modules.run_control.dialogs.AutoSiteAlignmentParametersDialog.exec",
            choose_parameters,
        ), patch(
            "puma_ui.modules.run_control.dialogs.AlignmentMenuDialog",
            FakeAlignmentScreen,
        ), patch(
            "puma_ui.modules.run_control.dialogs.QMessageBox.question",
        ) as question:
            self.assertTrue(first._recover_startup_failure())
        question.assert_not_called()
        captured = first.setup["temporary_alignment_captured"]
        self.assertEqual(captured["pixel_size"], "SL8685")
        self.assertEqual(captured["channel"], "1 (Left)")
        self.assertEqual(captured["optics_to_use"], "User defined")
        self.assertTrue(captured["keep_old_wafer_center"])
        self.assertEqual(captured["inspection"], "Temporary")
        self.assertEqual(captured["alignment"]["site_coordinates"], [[1.0, 2.0], [3.0, 4.0]])
        self.assertTrue(captured["alignment_image_saved"])
        self.assertFalse(first.setup["manual_recovery"]["saved_to_recipe"])
        self.assertTrue(first.setup["manual_recovery"]["stored_in_lot_result"])
        self.assertEqual(recipe["alignment"], stored)
        lot_result = {"status": "Complete", "inspection": "Temporary"}
        first._append_result(lot_result)
        self.assertEqual(lot_result["temporary_alignment"]["pixel_size"], "SL8685")
        self.assertEqual(lot_result["temporary_alignment"]["alignment"]["site_coordinates"], [[1.0, 2.0], [3.0, 4.0]])

        second = RunStatusDialog(recipe, deepcopy(setup), auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            side_effect=AssertionError,
        ):
            self.assertTrue(second._recover_startup_failure())
        self.assertTrue(second.setup["manual_recovery"]["temporary_alignment"])
        self.assertEqual(second.setup["temporary_alignment"]["pixel_size"], "SL8685")
        self.assertIn("Temporary alignment applied", second.message.text())
        self.assertEqual(recipe["alignment"], stored)

        other_recipe = deepcopy(recipe)
        other_recipe["inspection"] = "Other"
        other = RunStatusDialog(other_recipe, deepcopy(setup), auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            side_effect=no_temporary,
        ):
            self.assertFalse(other._recover_startup_failure())
        self.assertIn("unloaded", other.message.text().lower())
        self.assertEqual(recipe["alignment"], stored)

        other_lot = deepcopy(setup)
        other_lot["lot_id"] = "LOT-B"
        third = RunStatusDialog(recipe, other_lot, auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            side_effect=no_temporary,
        ):
            self.assertFalse(third._recover_startup_failure())
        self.assertEqual(recipe["alignment"], stored)

        clear_temporary_alignment()
        disabled = deepcopy(recipe)
        disabled["_inspection_config"] = {"DO_MANUAL_ALIGNMENT": "1"}
        prompt = AlignmentFailedDialog(kind="registration", seconds=25)
        prompt.choice = "yes"
        prompt.exec = lambda: QDialog.Accepted
        held = RunStatusDialog(disabled, deepcopy(setup), auto_start=False)
        with patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog",
            return_value=prompt,
        ), patch(
            "puma_ui.modules.run_control.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ) as question, patch(
            "puma_ui.modules.run_control.dialogs.LowMagDieCornerImageDialog",
            MarkedOrigin,
        ):
            self.assertTrue(held._recover_startup_failure())
        self.assertEqual(question.call_args.args[1], "Registration Failed")
        self.assertNotIn("temporary_alignment_captured", held.setup)
        self.assertIsNone(current_temporary_alignment("LOT-A", "Temporary"))
        self.assertEqual(disabled["alignment"], stored)
        clear_temporary_alignment()
        temporary_prompt.close()
        plain.close()
        prompt.close()
        cancelled.close()
        first.close()
        second.close()
        other.close()
        third.close()
        held.close()

    def test_run_one_wafer_lot_and_wafer_ids_start_empty(self):
        recipe = {"inspection": "Setup", "tests": [{"name": "Test 1", "mode": "Random"}]}
        dialog = RunOneWaferDialog(
            recipe,
            {"lot_id": "OLD-LOT", "wafer_id": "W9"},
            [{"id": "r1", "lot_id": "Lot_ST_MC", "wafer_id": "@03", "status": "Complete"}],
        )
        self.assertEqual(dialog.lot_id.text(), "")
        self.assertEqual(dialog.wafer_id.text(), "")
        loaded = RunOneWaferDialog(recipe, {"wafer_id": "W9"}, loaded_wafer_id="@07")
        self.assertEqual(loaded.wafer_id.text(), "@07")
        loaded.wafer_id.clear()
        self.assertEqual(loaded._collect()["wafer_id"], "@07")
        self.assertTrue(loaded._collect()["loaded_on_chuck"])
        dialog.close()
        loaded.close()

    def test_browse_uses_the_selected_lot_result_file(self):
        recipe = {"inspection": "Setup", "tests": [{"name": "Test 1", "mode": "Random"}]}
        results = [{
            "id": "r1",
            "lot_id": "Lot_ST_MC",
            "wafer_id": "@03",
            "status": "Complete",
            "slot": 3,
            "repeat": 1,
            "defect_count": 18527,
            "created": "Yesterday, 12:30:35 PM",
            "device": "DEV",
            "step": "ETCH",
        }]
        dialog = RunOneWaferDialog(recipe, results=results)
        browser = RunLotResultsDialog(results)
        self.assertEqual(browser.windowTitle(), "Select Lot Results")
        self.assertEqual(browser.lot_table.rowCount(), 1)
        self.assertEqual(browser.wafer_table.item(0, 2).text(), "@03")
        browser._accept_use_wafer()
        self.assertEqual(browser.selected_lot_id, "Lot_ST_MC")
        self.assertEqual(browser.selected_wafer_id, "@03")
        dialog._browsed_lot_id = browser.selected_lot_id
        dialog.lot_id.setText(browser.selected_lot_id)
        dialog.wafer_id.setText(browser.selected_wafer_id)
        with patch("puma_ui.modules.run_control.dialogs.QMessageBox.question") as question:
            dialog._finish()
        question.assert_not_called()
        self.assertEqual(dialog.result_setup["lot_id"], "Lot_ST_MC")
        self.assertEqual(dialog.result_setup["wafer_id"], "@03")
        self.assertEqual(dialog.result_setup["overwrite_result_ids"], ["r1"])
        dialog.close()
        browser.close()

    def test_backup_more_lot_results_overrides_the_recipe_checkbox(self):
        self.assertFalse(backup_more_lot_results_enabled({}))
        self.assertFalse(backup_more_lot_results_enabled(
            {"config_xml": {"BACKUP_MORE_LOT_RESULTS": "0"}}
        ))
        self.assertTrue(backup_more_lot_results_enabled(
            {"config_xml": {"BACKUP_MORE_LOT_RESULTS": "1"}}
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.xml"
            path.write_text(
                '<BACKUP_MORE_LOT_RESULTS dt:dt="string">1</BACKUP_MORE_LOT_RESULTS>',
                encoding="utf-8",
            )
            self.assertTrue(backup_more_lot_results_enabled(
                {"config_xml": {"BACKUP_MORE_LOT_RESULTS": "0"}},
                path,
            ))
            path.write_text(
                '<BACKUP_MORE_LOT_RESULTS dt:dt="string">0</BACKUP_MORE_LOT_RESULTS>',
                encoding="utf-8",
            )
            self.assertFalse(backup_more_lot_results_enabled(
                {"config_xml": {"BACKUP_MORE_LOT_RESULTS": "1"}},
                path,
            ))

    def test_communication_status_requires_secs_for_remote_control(self):
        dialog = CommunicationStatusDialog({"secs_enabled": False})
        dialog.control_mode.setCurrentText("Remote")
        with patch("puma_ui.modules.system_status.dialog.QMessageBox.warning") as warning:
            dialog._finish()
        warning.assert_called_once()
        self.assertIsNone(dialog.result_status)
        dialog.secs_enabled.setChecked(True)
        dialog.secs_host.setText("factory-host")
        dialog._finish()
        self.assertEqual(dialog.result_status["control_mode"], "Remote")
        self.assertTrue(dialog.result_status["secs_enabled"])
        self.assertEqual(normalized_communication_status(dialog.result_status)["secs_port"], 5000)


if __name__ == "__main__":
    unittest.main()

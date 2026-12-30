from __future__ import annotations

import unittest
from unittest.mock import patch

from puma_ui.modules import stage_link
from puma_ui.modules.die_grid import InspectionGrid, care_rectangles, inside_care_area
from puma_ui.modules.run_control.models import apply_sample_plans
from puma_ui.modules.inspection_tests.cag_report import coverage_rows, generate_rtcm

from puma_ui.modules.inspection_tests.care_areas import (
    AutoCareAreaDialog,
    CareAreasDialog,
    CareAreaCoverageDialog,
    CareAreaOptionsDialog,
    DesignCareAreaRegistrationDialog,
    GrowShrinkCareAreaDialog,
    PageBreakEditDialog,
    PageBreakSortingDialog,
    SetupReviewDefectsDialog,
    ThresholdDialog,
    VerifyCareAreaDialog,
    aca_dram_example,
    generate_page_break_groups,
)
from puma_ui.modules.inspection_tests.dialog import ChangeTestOrientationDialog
from puma_ui.modules.inspection_tests.fourier import (
    FourierFilterTrainingDialog,
    FourierImagesDialog,
    FourierPatternPreview,
    FourierSamplePlanDialog,
    FourierTrainingProgressDialog,
    RodPositionsDialog,
    default_fourier_state,
    train_fourier_state,
)
from puma_ui.modules.inspection_tests.light_training import (
    ActiveRegionCanvas,
    ActiveRegionsDialog,
    AdvancedLightOptionsDialog,
    FocusWizardDialog,
    LightPreview,
    LightHistogramDialog,
    LightSamplePlanDialog,
    LightTrainingDialog,
    default_light_training_state,
)
from puma_ui.modules.inspection_tests.nanopoint import ReferenceDieDialog, SemFovDialog
from puma_ui.modules.inspection_tests.nef import IdoClassifierDialog, NuisanceFilterSetupDialog
from puma_ui.modules.inspection_tests.sample_plan import (
    SamplePlanDialog,
    MasterSamplePlanDialog,
    SamplePlanColorsDialog,
    SamplePlanLegendDialog,
    default_sample_plan,
)
from puma_ui.modules.inspection_tests.segmentation import (
    SDIImageBoxDialog,
    SDIPreview,
    SegmentationImageGrabDialog,
)
from puma_ui.modules.inspection_tests.sensitivity import (
    ChannelFusionFlavorDialog,
    CibParametersDialog,
    DecoupledChannelFusionDialog,
    VariableNoiseControlDialog,
)
from puma_ui.qt_compat import QApplication, QDialog, QMessageBox, Qt

from manual_ui_helpers import QTest, click, process_events, replace_text, select_combo, visible_button, wait_for_image_grab


class ManualInspectionSubdialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def show_dialog(self, dialog):
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        process_events(15)
        self.assertTrue(dialog.isVisible())
        return dialog

    def test_orientation_choices_and_cancel_are_reachable(self):
        rotate = self.show_dialog(ChangeTestOrientationDialog("0 deg.", "90 deg."))
        click(visible_button(rotate, "Rotate Wafer & Continue"))
        self.assertTrue(rotate.rotate_wafer)
        self.assertEqual(rotate.result(), QDialog.Accepted)

        keep = self.show_dialog(ChangeTestOrientationDialog("0 deg.", "90 deg."))
        click(visible_button(keep, "Don't Rotate Wafer & Continue"))
        self.assertFalse(keep.rotate_wafer)
        self.assertEqual(keep.result(), QDialog.Accepted)

        cancel = self.show_dialog(ChangeTestOrientationDialog("0 deg.", "90 deg."))
        click(visible_button(cancel, "Cancel"))
        self.assertEqual(cancel.result(), QDialog.Rejected)

    def test_setup_review_mark_clear_and_save(self):
        defects = [
            {"id": 1, "x": 1.0, "y": 2.0, "class_code": 0},
            {"id": 2, "x": 3.0, "y": 4.0, "class_code": 1},
        ]
        dialog = self.show_dialog(SetupReviewDefectsDialog(defects))
        dialog.table.selectRow(0)
        click(visible_button(dialog, "Mark Selected Defects"))
        self.assertEqual(dialog.table.item(0, 0).checkState(), Qt.Checked)
        click(visible_button(dialog, "Clear Marks"))
        self.assertEqual(dialog.table.item(0, 0).checkState(), Qt.Unchecked)
        dialog.table.selectRow(1)
        click(visible_button(dialog, "Mark Selected Defects"))
        click(visible_button(dialog, "End"))
        self.assertFalse(dialog.result_defects[0]["marked"])
        self.assertTrue(dialog.result_defects[1]["marked"])

    def test_threshold_rejects_empty_selection_then_saves(self):
        dialog = self.show_dialog(ThresholdDialog({"name": "R1", "threshold": 45}))
        for channel in dialog.channels:
            if channel.isChecked():
                click(channel)
        with patch("puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning") as warning:
            click(visible_button(dialog, "OK"))
        warning.assert_called_once()
        click(dialog.channels[1])
        dialog.threshold.setValue(52.0)
        click(visible_button(dialog, "OK"))
        self.assertEqual(dialog.result_threshold["channels"], [2])
        self.assertEqual(dialog.result_threshold["threshold"], 52.0)

    def test_grow_shrink_requires_name_and_returns_signed_margins(self):
        dialog = self.show_dialog(GrowShrinkCareAreaDialog("CA 1"))
        replace_text(dialog.name, "")
        with patch("puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning") as warning:
            click(visible_button(dialog, "Done"))
        warning.assert_called_once()
        replace_text(dialog.name, "CA 1 Border")
        dialog.controls[0].setValue(-0.02)
        dialog.controls[2].setValue(0.03)
        click(visible_button(dialog, "Done"))
        self.assertEqual(dialog.margins()[0], -0.02)
        self.assertEqual(dialog.margins()[2], 0.03)

    def test_grow_shrink_measure_uses_two_stage_sites_and_edge_direction(self):
        stage = [0.20, 0.30]
        completed = []
        dialog = self.show_dialog(
            GrowShrinkCareAreaDialog(
                "CA 1",
                margins=[0, 0, 0, 0],
                die_size_um=[1000.0, 2000.0],
                stage_position_provider=lambda: stage,
                on_measurement_completed=lambda *values: completed.append(values),
            )
        )

        self.assertEqual(set(dialog.measure_buttons), {"Left", "Top", "Right", "Bottom"})
        self.assertEqual(dialog.control_by_side["Left"].suffix().strip(), "um")
        click(dialog.measure_buttons["Left"])
        self.assertFalse(dialog.parameter_widget.isVisible())
        self.assertTrue(dialog.measurement_widget.isVisible())
        click(dialog.mark_site_button)
        self.assertEqual(dialog.mark_site_button.text(), "Mark Second Site")
        stage[0] = 0.15
        click(dialog.mark_site_button)

        self.assertAlmostEqual(dialog.control_by_side["Left"].value(), 50.0)
        self.assertAlmostEqual(dialog.margins()[0], 0.05)
        self.assertEqual(completed[0][0], "Left")
        self.assertTrue(dialog.parameter_widget.isVisible())

        stage[:] = [0.40, 0.50]
        click(dialog.measure_buttons["Top"])
        click(dialog.mark_site_button)
        stage[1] = 0.52
        click(dialog.mark_site_button)
        self.assertAlmostEqual(dialog.control_by_side["Top"].value(), -40.0)
        self.assertAlmostEqual(dialog.margins()[1], -0.02)

        stage[:] = [0.40, 0.50]
        click(dialog.measure_buttons["Right"])
        click(dialog.mark_site_button)
        click(dialog.measure_undo_button)
        self.assertEqual(dialog.mark_site_button.text(), "Mark First Site")
        click(dialog.cancel_measure_button)
        self.assertEqual(dialog.control_by_side["Right"].value(), 0.0)
        self.assertTrue(dialog.parameter_widget.isVisible())

    def test_design_registration_and_corner_verification_gates(self):
        registration = self.show_dialog(DesignCareAreaRegistrationDialog())
        with patch("puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning") as warning:
            click(visible_button(registration, "Done"))
        warning.assert_called_once()
        click(visible_button(registration, "Mark NPDCA Site"))
        click(visible_button(registration, "Mark Design Site"))
        click(visible_button(registration, "Done"))
        self.assertIsNotNone(registration.result_registration)

        verification = self.show_dialog(VerifyCareAreaDialog([[0, 0, 1, 1], [0.2, 0.2, 0.2, 0.2]]))
        self.assertFalse(verification.done_button.isEnabled())
        click(visible_button(verification, "Mark"))
        self.assertFalse(verification.done_button.isEnabled())
        click(visible_button(verification, "Mark"))
        self.assertTrue(verification.done_button.isEnabled())
        click(verification.done_button)

    def test_auto_care_area_rejects_bad_geometry_then_generates(self):
        dialog = self.show_dialog(AutoCareAreaDialog())
        self.assertTrue(dialog.start_search_button.isEnabled())
        self.assertFalse(dialog.finish_search_button.isEnabled())
        self.assertFalse(dialog.start_training_button.isEnabled())
        self.assertFalse(dialog.generate_button.isEnabled())

        click(dialog.load_example_button)
        self.assertTrue(dialog.search_defined)
        self.assertTrue(dialog.training_defined)
        self.assertTrue(dialog.generate_button.isEnabled())
        dialog.training_controls[0].setValue(0.95)
        dialog.training_controls[2].setValue(0.2)
        with patch("puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning") as warning:
            click(dialog.generate_button)
        warning.assert_called_once()
        dialog.training_controls[0].setValue(0.10)
        dialog.training_controls[2].setValue(0.14)
        click(dialog.skip_fourier)
        click(dialog.generate_button)
        self.assertEqual(dialog.result(), 0)
        self.assertTrue(dialog.generated)
        self.assertTrue(dialog.result_generated_groups)
        self.assertIn("Generation complete", dialog.status.text())
        click(dialog.done_button)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertTrue(dialog.result_generated)

    def test_auto_care_area_can_mark_search_and_training_regions_in_sequence(self):
        dialog = self.show_dialog(AutoCareAreaDialog())
        dialog.stage_x.setValue(0.12)
        dialog.stage_y.setValue(0.14)
        click(dialog.start_search_button)
        self.assertTrue(dialog.finish_search_button.isEnabled())
        dialog.stage_x.setValue(0.88)
        dialog.stage_y.setValue(0.84)
        click(dialog.finish_search_button)
        self.assertEqual(dialog.search_area(), [0.12, 0.14, 0.76, 0.7])
        self.assertTrue(dialog.start_training_button.isEnabled())

        dialog.stage_x.setValue(0.12)
        dialog.stage_y.setValue(0.14)
        click(dialog.start_training_button)
        dialog.stage_x.setValue(0.24)
        dialog.stage_y.setValue(0.24)
        click(dialog.finish_training_button)
        self.assertEqual(dialog.training_area(), [0.12, 0.14, 0.12, 0.1])
        self.assertTrue(dialog.generate_button.isEnabled())
        click(dialog.undo_button)
        self.assertEqual(dialog.pending_kind, "training")
        click(dialog.redo_button)
        self.assertTrue(dialog.training_defined)

    def test_generated_aca_reopens_its_workflow_and_shows_do_not_inspect_children(self):
        example = aca_dram_example()
        parent = {
            "name": example["name"],
            "kind": "ACA",
            "threshold": "Default",
            "status": "OK",
            "enabled": True,
            "show": True,
            "areas": [example["search_area"]],
            "aca": {
                "search_area": example["search_area"],
                "training_area": example["training_area"],
                "page_breaks_generated": True,
            },
        }
        children = generate_page_break_groups(
            example["search_area"], example["training_area"], example["name"]
        )
        dialog = self.show_dialog(CareAreasDialog({"groups": [parent, *children]}))
        for row in (1, 2):
            self.assertEqual(dialog.groups.cellWidget(row, 1).currentText(), "Do Not Inspect")
        dialog.groups.selectRow(0)
        process_events()
        with patch.object(dialog, "_edit_page_breaks") as edit_page_breaks:
            dialog._edit_group()
        edit_page_breaks.assert_called_once()

    def test_generated_dram_aca_is_committed_as_parent_and_two_child_groups(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog())
        click(dialog.group_buttons["ACA"])
        editor = dialog.aca_editor
        self.assertFalse(editor.isWindow())
        self.assertEqual(dialog.groups.item(0, 0).text(), "ACA")
        self.assertEqual(dialog.groups.item(0, 6).text(), "0")
        self.assertFalse(editor.done_button.isEnabled())
        self.assertFalse(dialog.finish_button.isEnabled())
        click(editor.details_button)
        click(editor.load_example_button)
        click(editor.generate_button)
        self.assertEqual([dialog.groups.item(r, 6).text() for r in range(3)], ["1", "4", "5"])
        click(editor.done_button)
        self.assertIsNone(dialog.aca_editor)
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertEqual([group["kind"] for group in dialog.state["groups"]], [
            "ACA",
            "Horizontal Page Break",
            "Vertical Page Break",
        ])
        self.assertTrue(dialog.state["groups"][0]["aca"]["page_breaks_generated"])
        self.assertFalse(dialog.canvas.drawing_enabled)

    def test_aca_inline_save_search_resume_training_and_exclude_breaks(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog())
        dialog.state["border"] = {"x": 0, "y": 0}
        click(dialog.group_buttons["ACA"])
        editor = dialog.aca_editor
        stage = dialog.canvas.set_stage_position
        stage(.1, .1)
        click(editor.start_search_button)
        self.assertEqual(editor.pending_start, [.1, .1])
        stage(.09, .9)
        click(editor.finish_search_button)
        self.assertFalse(editor.done_button.isEnabled())
        stage(.9, .9)
        click(editor.finish_search_button)
        self.assertTrue(editor.start_training_button.isVisible())
        self.assertFalse(editor.generate_button.isEnabled())
        click(editor.done_button)
        dialog.groups.item(0, 0).setText("DRAM")
        click(dialog.group_buttons["Edit"])
        editor = dialog.aca_editor
        self.assertEqual(editor.search_area(), [.1, .1, .8, .8])
        click(editor.use_test_optics)
        click(editor.skip_fourier)
        stage(.1, .1)
        click(editor.start_training_button)
        stage(.3, .91)
        click(editor.finish_training_button)
        self.assertFalse(editor.generate_button.isEnabled())
        stage(.3, .26)
        click(editor.finish_training_button)
        click(editor.generate_button)
        self.assertIn("4 horizontal and 3 vertical", editor.status.text())
        click(editor.undo_button)
        self.assertEqual(dialog.groups.rowCount(), 1)
        click(editor.redo_button)
        click(editor.done_button)
        groups = dialog.state["groups"]
        self.assertEqual([dialog.groups.item(i, 6).text() for i in range(3)], ["1", "4", "3"])
        self.assertTrue(groups[0]["aca"]["skip_fourier_filter"])
        self.assertTrue(groups[0]["aca"]["use_test_optics"])
        for row in (1, 2):
            self.assertEqual(groups[row]["parent"], "DRAM")
            self.assertFalse(dialog.groups.cellWidget(row, 1).isEnabled())
            self.assertEqual(groups[row]["threshold"], "Do Not Inspect")
        groups[1]["show"] = False
        mask = care_rectangles({"care_areas": dialog.state})
        self.assertTrue(inside_care_area(.2, .2, mask))
        self.assertFalse(inside_care_area(.2, .265, mask))
        self.assertFalse(inside_care_area(.305, .2, mask))
        report = list(coverage_rows(generate_rtcm(dialog.state)))
        self.assertEqual(len(report), 1)
        self.assertAlmostEqual(report[0]["coverage_percent"], 100 * .76 * .77 / .64)
        layout = {"die_pitch_width": 10000, "die_pitch_height": 5000}
        grid = InspectionGrid({}, layout)
        left, top = grid.corner(*grid.origin)
        points = [(.2, .2), (.2, .265), (.305, .2), (.305, .265)]
        defects = [dict(id=i, x=(left + x * grid.width) / grid.radius,
                        y=-(top + y * grid.height) / grid.radius) for i, (x, y) in enumerate(points)]
        kept, _ = apply_sample_plans(defects, [{"care_areas": dialog.state}], layout)
        self.assertEqual([d["id"] for d in kept], [0])
        groups[1]["enabled"] = False
        self.assertTrue(inside_care_area(.2, .265, care_rectangles({"care_areas": dialog.state})))
        click(dialog.group_buttons["Edit"])
        editor = dialog.aca_editor
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as confirm:
            click(editor.generate_button)
            confirm.assert_called_once()
        click(editor.cancel_button)
        self.assertEqual(dialog.state["groups"], groups)

    def test_aca_cancel_and_fine_stage_steps(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog())
        original = dialog.canvas.stage_position
        click(dialog.group_buttons["ACA"])
        editor = dialog.aca_editor
        click(editor.start_search_button)
        click(dialog.move_stage_buttons["Right"])
        click(dialog.move_stage_buttons["Down"])
        click(editor.finish_search_button)
        self.assertAlmostEqual(editor.search_area()[2] * dialog.state["die_size_um"][0], 2, places=3)
        click(editor.cancel_button)
        self.assertEqual(dialog.canvas.stage_position, original)
        self.assertEqual(dialog.groups.rowCount(), 0)
        self.assertFalse(dialog.changed)

    def test_aca_training_border_and_regeneration_after_reopening(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = self.show_dialog(CareAreasDialog({"die_size_um": [1000, 1000], "border": {"x": 2, "y": 3}}))
        click(dialog.group_buttons["ACA"])
        editor = dialog.aca_editor
        click(editor.details_button)
        click(editor.load_example_button)
        editor.training_controls[3].setValue(.009)
        click(editor.generate_button)
        self.assertFalse(editor.generated)
        self.assertIn("Border", editor.status.text())
        click(editor.undo_button)
        click(editor.generate_button)
        click(editor.done_button)
        click(dialog.finish_button)
        reopened = self.show_dialog(CareAreasDialog(dialog.result_state))
        reopened.groups.selectRow(0)
        click(reopened.group_buttons["Edit"])
        editor = reopened.aca_editor
        click(editor.skip_fourier)
        self.assertFalse(editor.generated)
        click(editor.undo_button)
        self.assertTrue(editor.generated)
        self.assertFalse(editor.skip_fourier.isChecked())
        editor.training_controls[2].setValue(.21)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            click(editor.generate_button)
        click(editor.done_button)
        self.assertEqual(reopened.groups.rowCount(), 3)
        self.assertEqual(reopened.groups.item(2, 6).text(), "3")
        click(reopened.undo_button)
        self.assertEqual(reopened.groups.item(2, 6).text(), "5")

    def test_page_break_add_undo_redo_sort_coverage_and_options(self):
        groups = [{"name": "PB1", "kind": "Page Break", "areas": []}]
        editor = self.show_dialog(PageBreakEditDialog(groups, 0))
        with patch("puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning") as warning:
            click(visible_button(editor, "Finish PageBreak"))
        warning.assert_called_once()
        for control, value in zip(editor.geometry, [0.1, 0.1, 0.3, 0.4]):
            control.setValue(value)
        click(visible_button(editor, "Finish PageBreak"))
        self.assertEqual(editor.table.rowCount(), 1)
        click(visible_button(editor, "Undo"))
        self.assertEqual(editor.table.rowCount(), 0)
        click(visible_button(editor, "Redo"))
        self.assertEqual(editor.table.rowCount(), 1)
        click(visible_button(editor, "Done"))
        self.assertEqual(len(editor.result_groups[0]["areas"]), 1)

        sorting = self.show_dialog(PageBreakSortingDialog(
            [{"name": "PB1", "kind": "Horizontal Page Break", "areas": editor.result_groups[0]["areas"]}],
            [0],
        ))
        sorting.separation.setValue(7.5)
        click(visible_button(sorting, "Update"))
        self.assertEqual(sorting.separation.value(), 7.5)
        self.assertTrue(sorting.isVisible())
        click(visible_button(sorting, "Cancel"))
        self.assertIsNone(sorting.result_groups)

        coverage = self.show_dialog(CareAreaCoverageDialog([
            {"name": "CA 1", "defined_percent": 22.5, "inspected_percent": 21.9}
        ]))
        click(visible_button(coverage, "Close"))

        options = self.show_dialog(CareAreaOptionsDialog({}))
        options.opacity.setValue(50)
        click(visible_button(options, "OK"))
        self.assertEqual(options.result(), QDialog.Accepted)
        self.assertEqual(options.opacity.value(), 50)

    def test_fourier_training_unlocks_rods_and_saves(self):
        state = default_fourier_state()
        state["boxes"] = [{"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2, "channels": [1, 2, 3]}]
        dialog = self.show_dialog(FourierFilterTrainingDialog(state))
        self.assertFalse(dialog.rod_button.isEnabled())
        with patch("puma_ui.modules.inspection_tests.fourier.QMessageBox.information"):
            click(visible_button(dialog, "Train FF"))
        self.assertTrue(dialog.rod_button.isEnabled())
        self.assertEqual(dialog.progress.value(), 100)
        click(visible_button(dialog, "Finish"))
        self.assertTrue(dialog.training_step_finished)
        self.assertIsNone(dialog.result_state)
        click(dialog.end_button)
        self.assertTrue(dialog.result_state["trained"])

    def test_fourier_overview_fits_all_channels_and_clears_stale_scores(self):
        state = default_fourier_state()
        state.update(trained=True, boxes=[
            dict(x=0.1, y=0.1 + 0.2*i, width=0.2, height=0.1, channels=[1, 2, 3])
            for i in range(3)
        ])
        state = train_fourier_state(state)
        dialog = self.show_dialog(FourierFilterTrainingDialog(state))
        dialog.resize(980, 640)
        process_events()
        for table in (dialog.box_table, dialog.score_table):
            self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self.assertIn("OK", dialog.training_status.text())
        self.assertNotEqual(dialog.score_table.item(0, 1).text(), "0.00")
        self.assertTrue(dialog.end_button.isEnabled())
        dialog.box_table.item(1, 4).setCheckState(Qt.Unchecked)
        process_events()
        self.assertEqual(dialog.score_table.item(0, 1).text(), "0.00")
        self.assertEqual(dialog.progress.value(), 0)
        self.assertFalse(dialog.rod_button.isEnabled())
        self.assertFalse(dialog.end_button.isEnabled())
        self.assertEqual(state["boxes"][1]["channels"], [1, 2, 3])
        with patch.object(FourierTrainingProgressDialog, "exec", return_value=QDialog.Accepted):
            click(dialog.retrain_button)
        click(dialog.end_button)
        self.assertTrue(dialog.result_state["trained"])
        self.assertEqual(dialog.result_state["boxes"][1]["channels"], [1, 2])

    def test_fourier_natural_array_skips_until_forced(self):
        state = default_fourier_state()
        state["options"]["naturally_filtered"] = True
        state["boxes"] = [dict(x=.2, y=.2, width=.2, height=.2, channels=[1])]
        dialog = self.show_dialog(FourierFilterTrainingDialog(state))
        self.assertFalse(dialog.retrain_button.isEnabled())
        self.assertIn("Skipped", dialog.training_status.text())
        self.assertFalse(dialog.state["trained"])
        state["options"]["force_training"] = True
        forced = self.show_dialog(FourierFilterTrainingDialog(state))
        self.assertTrue(forced.retrain_button.isEnabled())
        with patch.object(FourierTrainingProgressDialog, "exec", return_value=QDialog.Accepted):
            click(forced.retrain_button)
        self.assertTrue(forced.state["trained"])

    def test_fourier_main_workspace_marks_box_and_assigns_channels(self):
        dialog = self.show_dialog(FourierFilterTrainingDialog(test_name="Array Test"))
        click(visible_button(dialog, "Set Fourier\nFilter Box"))
        first = dialog.preview.rect().center()
        first.setX(dialog.preview.width() // 4)
        first.setY(dialog.preview.height() // 4)
        QTest.mouseClick(dialog.preview, Qt.LeftButton, Qt.NoModifier, first)
        click(dialog.mark_button)
        self.assertIsNotNone(dialog.first_corner)
        QTest.mouseClick(
            dialog.preview,
            Qt.LeftButton,
            Qt.NoModifier,
            dialog.preview.rect().center(),
        )
        click(dialog.mark_button)
        self.assertEqual(len(dialog.state["boxes"]), 1)
        self.assertEqual(dialog.box_table.rowCount(), 1)
        dialog.box_table.item(0, 4).setCheckState(Qt.Unchecked)
        process_events()
        self.assertEqual(dialog.state["boxes"][0]["channels"], [1, 2])
        click(dialog.train_button)
        self.assertTrue(dialog.state["trained"])
        self.assertTrue(dialog.rod_button.isEnabled())
        enabled_counts = [
            sum(
                record["enabled"]
                for record in dialog.state["rods"]
                if record["channel"] == channel
            )
            for channel in (1, 2, 3)
        ]
        self.assertEqual(enabled_counts, [2, 2, 0])

    def test_fourier_box_limits_edit_channels_and_delete(self):
        dialog = self.show_dialog(FourierFilterTrainingDialog(
            wafer_map=dict(die_pitch_width=5100, die_pitch_height=16600)
        ))
        click(dialog.box_button)
        click(dialog.mark_button)
        self.assertFalse(dialog.box_table.isEnabled())
        origin = dialog.first_corner

        def mark(width, height):
            x, y = dialog.first_corner
            dialog._stage_moved((x + width/5100, y + height/16600))
            click(dialog.mark_button)

        with patch.object(QMessageBox, "critical") as warning:
            for w, h in ((5, 80), (128, 80), (60, 3), (60, 620), (-2, 100), (1539.625, 3605.469)):
                mark(w, h)
                self.assertEqual(dialog.first_corner, origin)
                self.assertEqual(dialog.state["boxes"], [])
            self.assertEqual(warning.call_count, 6)
            for text in ("1539.625", "3605.469", "128", "620", "Minimum height", "Minimum width"):
                self.assertIn(text, warning.call_args.args[-1])
        mark(85, 390)
        self.assertTrue(dialog.box_table.isEnabled())
        dialog.box_table.item(0, 3).setCheckState(Qt.Unchecked)
        click(dialog.new_button)
        click(dialog.mark_button)
        mark(127.999, 619.999)
        self.assertEqual(len(dialog.state["boxes"]), 2)
        dialog.box_table.setCurrentCell(0, 1)
        click(dialog.edit_button)
        click(dialog.mark_button)
        mark(5.001, 3.001)
        self.assertAlmostEqual(dialog.state["boxes"][0]["width"] * 5100, 5.001)
        self.assertEqual(dialog.state["boxes"][0]["channels"], [1, 3])
        click(dialog.delete_button)
        self.assertEqual(len(dialog.state["boxes"]), 1)
        self.assertAlmostEqual(dialog.state["boxes"][0]["height"] * 16600, 619.999)

    def test_fourier_sample_plan_commits_only_on_finish_in_the_training_window(self):
        state = default_fourier_state()
        state.update(trained=True, boxes=[
            dict(x=.1, y=.1, width=.2, height=.2, channels=[1])
        ])
        dialog = self.show_dialog(FourierFilterTrainingDialog(state))
        click(dialog.sample_button)
        page = dialog.sample_plan_page
        self.assertIs(page.window(), dialog)
        self.assertIs(dialog.pages.currentWidget(), page)
        self.assertEqual(page.canvas.selected_die, (0, 0))
        target = page.canvas.rect().center()
        target.setX(target.x() + 55)
        QTest.mouseClick(page.canvas, Qt.LeftButton, Qt.NoModifier, target)
        self.assertNotEqual(page.canvas.selected_die, (0, 0))
        click(page.cancel_button)
        self.assertIs(dialog.pages.currentWidget(), dialog.training_page)
        self.assertEqual(dialog.state, state)
        self.assertFalse(dialog.changed)

        click(dialog.sample_button)
        click(dialog.sample_plan_page.finish_button)
        self.assertTrue(dialog.state["trained"])
        click(dialog.sample_button)
        page = dialog.sample_plan_page
        QTest.mouseClick(page.canvas, Qt.LeftButton, Qt.NoModifier, target)
        chosen = page.canvas.selected_die
        click(page.undo_button)
        self.assertEqual(page.canvas.selected_die, (0, 0))
        click(page.redo_button)
        self.assertEqual(page.canvas.selected_die, chosen)
        self.assertEqual(page.count.text(), "1")
        click(page.finish_button)
        self.assertIsNone(dialog.sample_plan_page)
        self.assertEqual(dialog.state["training_die"], list(chosen))
        self.assertFalse(dialog.state["trained"])
        self.assertFalse(dialog.rod_button.isEnabled())
        click(dialog.sample_button)
        self.assertEqual(dialog.sample_plan_page.canvas.selected_die, chosen)
        QTest.keyClick(dialog.sample_plan_page.finish_button, Qt.Key_Escape)
        process_events()
        self.assertIsNone(dialog.sample_plan_page)
        self.assertTrue(dialog.isVisible())

    def test_fourier_sample_plan_uses_wafer_map_and_selects_after_zoom(self):
        layout = dict(diameter_um=300000, die_pitch_width=10000, die_pitch_height=20000,
                      origin_die=[15, 7], invalid_die=[[16, 7]])
        dialog = self.show_dialog(FourierSamplePlanDialog(
            [0, 0], wafer_map=layout, orientation="Right (90 deg.)"
        ))
        canvas = dialog.canvas
        self.assertEqual(canvas.orientation, 90)
        self.assertNotIn((1, 0), canvas.sites)
        self.assertFalse(dialog.undo_button.isEnabled())
        center, scale = canvas._geometry()
        invalid = center.toPoint()
        invalid.setX(round(center.x() + 15000 * scale))
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, invalid)
        self.assertEqual(canvas.selected_die, (0, 0))
        start, end = center.toPoint(), center.toPoint()
        start.setX(start.x() - 120)
        start.setY(start.y() - 120)
        end.setX(end.x() + 120)
        end.setY(end.y() + 120)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ShiftModifier, start)
        QTest.mouseMove(canvas, end)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.ShiftModifier, end)
        process_events()
        self.assertGreater(canvas.zoom, 1)
        self.assertFalse(dialog.undo_button.isEnabled())
        center, scale = canvas._geometry()
        point = center.toPoint()
        point.setX(round(center.x() + 25000 * scale))
        point.setY(round(center.y() - 20000 * scale))
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(canvas.selected_die, (2, -1))
        click(dialog.reset_button)
        self.assertEqual(canvas.zoom, 1)
        self.assertEqual(canvas.selected_die, (2, -1))

    def test_fourier_sample_plan_no_valid_site_disables_finish(self):
        page = self.show_dialog(FourierSamplePlanDialog(
            [0, 0], wafer_map=dict(die_pitch_width=300000, die_pitch_height=300000)
        ))
        self.assertEqual(page.count.text(), "0")
        self.assertFalse(page.finish_button.isEnabled())
        click(page.cancel_button)
        self.assertEqual(page.result(), QDialog.Rejected)

    def test_fourier_sample_plan_and_images_close_paths(self):
        sample = self.show_dialog(FourierSamplePlanDialog([0, 0]))
        next_die = sample.canvas.rect().center()
        next_die.setX(next_die.x() + sample.canvas.width() // 17)
        QTest.mouseClick(sample.canvas, Qt.LeftButton, Qt.NoModifier, next_die)
        process_events()
        self.assertTrue(sample.undo_button.isEnabled())
        click(sample.undo_button)
        click(sample.redo_button)
        click(visible_button(sample, "Finish"))
        self.assertIsNotNone(sample.canvas.selected_die)

        images = self.show_dialog(FourierImagesDialog(0))
        self.assertIn("AIT Char", images.windowTitle())
        self.assertEqual(len(images.findChildren(FourierPatternPreview)), 6)
        self.assertIn("Box1", images.image_path.text())
        images.image_selector.setCurrentIndex(4)
        images.grid_overlay.setChecked(True)
        images.palette.setCurrentText("Grayscale")
        images.zoom.setCurrentText("200%")
        process_events()
        self.assertIn("CH2", images.image_path.text())
        self.assertTrue(all(preview.show_grid for preview in images.previews))
        self.assertTrue(all(preview.palette == "Grayscale" for preview in images.previews))
        self.assertTrue(all(preview.zoom_percent == 200 for preview in images.previews))
        click(images.analyze_button)
        self.assertIn("CH1", images.analysis_result.text())
        self.assertIn("completed", images.event_log.toPlainText())
        click(visible_button(images, "Close"))
        self.assertEqual(images.result(), QDialog.Accepted)

    def test_training_and_analysis_canvases_show_simulated_machine_images(self):
        widgets = [
            LightPreview(default_light_training_state()),
            ActiveRegionCanvas([], lambda region: None, lambda index: None),
            SDIPreview({"image_box": [0.2, 0.2, 0.35, 0.35]}),
        ]
        for widget in widgets:
            widget.resize(480, 420)
            widget.show()
            process_events(10)
            image = widget.grab().toImage()
            colors = {
                image.pixelColor(int(image.width() * x), int(image.height() * y)).name()
                for x in (0.12, 0.24, 0.36, 0.48, 0.60, 0.72, 0.84)
                for y in (0.12, 0.24, 0.36, 0.48, 0.60, 0.72, 0.84)
            }
            self.assertGreaterEqual(len(colors), 8, type(widget).__name__)
            widget.close()

    def test_fourier_previews_use_distinct_raw_and_filtered_die_images(self):
        raw = FourierPatternPreview(False, channel=1)
        filtered = FourierPatternPreview(True, channel=1)
        captures = []
        for preview in (raw, filtered):
            preview.resize(360, 250)
            preview.show()
            process_events(10)
            captures.append(preview.grab().toImage())
        raw_image, filtered_image = captures
        points = ((42, 52), (96, 92), (173, 146), (260, 84), (311, 206))
        self.assertGreaterEqual(len({raw_image.pixelColor(*point).name() for point in points}), 4)
        self.assertTrue(
            any(
                raw_image.pixelColor(*point).name() != filtered_image.pixelColor(*point).name()
                for point in points
            )
        )
        raw.close()
        filtered.close()

    def test_fourier_training_progress_can_pause_resume_and_cancel(self):
        progress = self.show_dialog(FourierTrainingProgressDialog())
        progress.timer.stop()
        click(progress.pause_button)
        self.assertTrue(progress.paused)
        self.assertEqual(progress.pause_button.text(), "Resume")
        click(progress.pause_button)
        self.assertFalse(progress.paused)
        previous = progress.progress.value()
        progress._advance()
        self.assertGreater(progress.progress.value(), previous)
        click(visible_button(progress, "Cancel"))
        self.assertEqual(progress.result(), QDialog.Rejected)

    def test_rod_analysis_unlocks_images_and_normal_incidence_specular_control(self):
        state = default_fourier_state()
        box = {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2, "channels": [1, 2, 3]}
        dialog = self.show_dialog(RodPositionsDialog(state["rods"], boxes=[box], incidence_angle="Normal"))
        self.assertEqual(dialog.tabs.count(), 3)
        self.assertEqual([t.rowCount() for t in dialog.pages[0].tables], [3, 1, 3, 1, 3])
        self.assertTrue(dialog.enforce_specular.isEnabled())
        self.assertFalse(dialog.view_images.isEnabled())
        original_enabled = [
            (record["rod"], record["position"])
            for record in dialog.pages[0].records
            if record["enabled"]
        ]
        dialog.numerical_aperture.setValue(0.75)
        process_events()
        changed_enabled = [
            (record["rod"], record["position"])
            for record in dialog.pages[0].records
            if record["enabled"]
        ]
        self.assertEqual(len(changed_enabled), 2)
        self.assertNotEqual(changed_enabled, original_enabled)
        self.assertIn("CH1: 2 rods", dialog.auto_summary.text())
        enabled_row = next(
            row for row, record in enumerate(dialog.pages[0].records)
            if record["enabled"]
        )
        position = dialog.pages[0].positions[enabled_row]
        self.assertGreater(position.lineEdit().width(), 45)
        position.setValue(-5.76)
        click(dialog.enforce_specular)
        self.assertTrue(dialog.pages[0].chart.specular)
        chart = dialog.pages[0].chart
        left, _top, width, _height = chart._plot_rect()
        start = chart.rect().center()
        start.setX(left + int(0.42 * width))
        end = chart.rect().center()
        end.setX(left + int(0.30 * width))
        QTest.mousePress(chart, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(chart, end)
        QTest.mouseRelease(chart, Qt.LeftButton, Qt.NoModifier, end)
        process_events()
        self.assertAlmostEqual(position.value(), -14.40, delta=0.25)
        click(visible_button(dialog, "Analyze"))
        self.assertTrue(dialog.view_images.isEnabled())
        self.assertGreater(float(dialog.score_table.item(0, 1).text()), 0)
        click(visible_button(dialog, "Finish"))
        self.assertTrue(dialog.analysis_valid)
        self.assertTrue(dialog.result_enforce_specular)

    def test_rod_home_channel_selection_scoring_and_image_gate(self):
        boxes = [dict(x=.1, y=.1, width=.2, height=.2, channels=[1, 2]),
                 dict(x=.4, y=.2, width=.2, height=.2, channels=[2, 3])]
        trained = train_fourier_state({"boxes": boxes})
        dialog = self.show_dialog(RodPositionsDialog(trained["rods"], boxes=boxes))
        self.assertTrue(dialog.enforce_specular.isHidden())
        dialog.channel_selector.setCurrentIndex(2)
        self.assertEqual(dialog.tabs.currentIndex(), 2)
        dialog.tabs.setCurrentIndex(0)
        self.assertEqual(dialog.channel_selector.currentIndex(), 0)
        click(visible_button(dialog, "Analyze"))
        before = dialog.scores[0][0]
        self.assertGreater(before, 95)
        self.assertIsNone(dialog.scores[1][0])
        page = dialog.pages[0]
        page.enables[3].click()
        self.assertFalse(page.positions[3].isEnabled())
        self.assertFalse(dialog.view_images.isEnabled())
        self.assertIsNone(dialog.score_table.item(0, 1))
        page.enables[3].click()
        self.assertAlmostEqual(page.positions[3].value(), -32.072)
        dialog._analyze()
        self.assertLess(dialog.scores[0][0], before)
        dialog.box_selector.setCurrentIndex(1)
        def check_images(images):
            self.assertEqual(images.box_index, 1)
            self.assertEqual(images.scores, dialog.scores[1])
            self.assertTrue(all(not p.grab().isNull() for p in images.previews))
            return QDialog.Accepted

        with patch.object(FourierImagesDialog, "exec", check_images):
            dialog._view_images()

    def test_embedded_rod_cancel_finish_specular_and_reopen(self):
        boxes = [dict(x=.1, y=.1, width=.2, height=.2, channels=[1, 2, 3])]
        optics = {"incidence_angle": "Normal"}
        trained = train_fourier_state({"boxes": boxes}, test_optics=optics)
        training = self.show_dialog(FourierFilterTrainingDialog(
            trained, incidence_angle="Normal", test_optics=optics
        ))
        training.rod_button.click()
        editor = training.rod_page
        self.assertFalse(editor.isWindow())
        self.assertIs(training.pages.currentWidget(), editor)
        editor.pages[0].positions[3].setValue(-18.9)
        editor._analyze()
        editor.reject()
        self.assertEqual(training.state["rods"], trained["rods"])
        training.rod_button.click()
        editor = training.rod_page
        editor.enforce_specular.click()
        self.assertEqual([p.chart.specular for p in editor.pages], [True, True, False])
        editor._analyze()
        self.assertGreater(editor.scores[0][0], trained["rod_scores"][0][0])
        self.assertEqual(editor.scores[0][2], trained["rod_scores"][0][2])
        editor.pages[0].positions[3].setValue(-18.9)
        editor._analyze()
        expected = editor.scores[0][0]
        editor._finish()
        self.assertIs(training.pages.currentWidget(), training.training_page)
        self.assertEqual(float(training.score_table.item(0, 1).text()), expected)
        training.rod_button.click()
        self.assertAlmostEqual(training.rod_page.pages[0].positions[3].value(), -18.9)
        self.assertFalse(training.rod_page.view_images.isEnabled())
        training.reject()
        self.assertIsNone(training.rod_page)

    def test_active_regions_and_advanced_light_manual_endpoint_gate(self):
        active = self.show_dialog(ActiveRegionsDialog([], False))
        click(active.enable)
        click(visible_button(active, "New"))
        self.assertEqual(active.table.rowCount(), 0)
        click(visible_button(active, "Mark"))
        self.assertEqual(active.table.rowCount(), 1)
        click(visible_button(active, "End"))
        self.assertTrue(active.enable.isChecked())
        self.assertEqual(len(active.result_regions), 1)

        state = default_light_training_state()
        options = self.show_dialog(AdvancedLightOptionsDialog(state))
        self.assertFalse(options.high_endpoint.isEnabled())
        click(options.manual_radio)
        self.assertTrue(options.high_endpoint.isEnabled())
        options.high_endpoint.setValue(220)
        click(visible_button(options, "OK"))
        self.assertEqual(options.result_options["high_endpoint"], 220)

    def test_active_region_mouse_drawing_and_coordinate_editing_stay_synchronized(self):
        active = self.show_dialog(ActiveRegionsDialog([], False))
        canvas = active.canvas
        QTest.mousePress(
            canvas,
            Qt.LeftButton,
            Qt.NoModifier,
            canvas.rect().center(),
        )
        QTest.mouseMove(canvas, canvas.rect().bottomRight())
        QTest.mouseRelease(
            canvas,
            Qt.LeftButton,
            Qt.NoModifier,
            canvas.rect().bottomRight(),
        )
        process_events()

        self.assertEqual(len(active.result_regions), 1)
        self.assertEqual(active.selected_index, 0)
        self.assertGreater(active.coordinate_controls[2].value(), 40.0)
        self.assertGreater(active.coordinate_controls[3].value(), 40.0)

        active.coordinate_controls[0].setValue(10.0)
        active.coordinate_controls[1].setValue(15.0)
        active.coordinate_controls[2].setValue(25.0)
        active.coordinate_controls[3].setValue(30.0)
        process_events()
        self.assertEqual(active.result_regions[0], [0.1, 0.15, 0.25, 0.3])
        self.assertEqual(active.table.item(0, 1).text(), "X=510.000\nY=2490.000")
        self.assertEqual(active.table.item(0, 2).text(), "X=1785.000\nY=7470.000")
        self.assertEqual(active.canvas.regions[0], [0.1, 0.15, 0.25, 0.3])

    def test_light_training_main_workflow_marks_box_then_unlocks_results(self):
        care_areas = {
            "groups": [
                {
                    "name": "Array",
                    "kind": "Care Area",
                    "enabled": True,
                    "areas": [[0.1, 0.1, 0.7, 0.7]],
                }
            ]
        }
        dialog = self.show_dialog(
            LightTrainingDialog(
                test_name="Array Test",
                focus_mode="Median Die",
                care_areas=care_areas,
            )
        )
        self.assertEqual(dialog.current_test_label.text(), "Current Test: Array Test")
        self.assertFalse(dialog.histogram_button.isEnabled())
        self.assertFalse(dialog.finish_button.isEnabled())

        click(dialog.light_level_button)
        first_point = dialog.preview.rect().center()
        first_point.setX(dialog.preview.width() // 4)
        first_point.setY(dialog.preview.height() // 4)
        QTest.mouseClick(
            dialog.preview,
            Qt.LeftButton,
            Qt.NoModifier,
            first_point,
        )
        click(dialog.mark_button)
        self.assertIsNotNone(dialog.first_corner)
        QTest.mouseClick(
            dialog.preview,
            Qt.LeftButton,
            Qt.NoModifier,
            dialog.preview.rect().center(),
        )
        click(dialog.mark_button)
        self.assertIsNone(dialog.first_corner)
        self.assertAlmostEqual(dialog.state["noise_box"][0], 0.25, places=2)
        self.assertAlmostEqual(dialog.state["noise_box"][1], 0.25, places=2)
        self.assertAlmostEqual(dialog.state["noise_box"][2], 0.25, places=2)
        self.assertAlmostEqual(dialog.state["noise_box"][3], 0.25, places=2)

        for control, value in zip(
            dialog.noise_controls,
            (600.0, 2000.0, 1500.0, 3500.0),
        ):
            control.setValue(value)
        click(dialog.train_button)
        self.assertTrue(dialog.state["trained"])
        self.assertEqual(dialog.progress.value(), 100)
        self.assertTrue(dialog.histogram_button.isEnabled())
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertFalse(dialog.end_button.isEnabled())
        click(dialog.finish_button)
        self.assertTrue(dialog.training_step_finished)
        self.assertIsNone(dialog.result_state)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(dialog.end_button.isEnabled())
        click(dialog.end_button)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertTrue(dialog.result_state["trained"])

    def test_light_training_sidebar_matches_manual_and_auto_light_is_functional(self):
        care_areas = {
            "groups": [
                {
                    "name": "Array",
                    "kind": "Care Area",
                    "enabled": True,
                    "areas": [[0.1, 0.1, 0.7, 0.7]],
                }
            ]
        }
        dialog = self.show_dialog(LightTrainingDialog(care_areas=care_areas))
        self.assertEqual(
            [
                dialog.active_region_button.text(),
                dialog.focus_wizard_button.text(),
                dialog.auto_light_button.text(),
                dialog.set_light_box_button.text(),
            ],
            ["Active Region", "Focus Wizard", "Auto Light", "Set Light Box"],
        )
        self.assertEqual(" ".join(dialog.light_level_button.text().split()), "Light Level Training")
        self.assertTrue(dialog.light_level_button.isVisible())

        click(dialog.auto_light_button)
        self.assertTrue(dialog.state["trained"])
        self.assertEqual(dialog.state["noise_box_group"], "Array")
        self.assertEqual(dialog.progress.value(), 100)
        self.assertIn("optimized all enabled channels", dialog.instructions.text())

    def test_focus_wizard_generates_scan_data_and_applies_best_offset(self):
        wizard = self.show_dialog(
            FocusWizardDialog(0.0, default_light_training_state()["channels"])
        )
        self.assertEqual(wizard.results.rowCount(), 9)
        self.assertTrue(
            any(
                wizard.results.item(row, 3).text() == "Best"
                for row in range(wizard.results.rowCount())
            )
        )
        self.assertIn("Sweep complete", wizard.summary.text())
        click(wizard.apply_button)
        self.assertEqual(wizard.result(), QDialog.Accepted)
        self.assertNotEqual(wizard.result_offset, 0.0)

    def test_light_histogram_sample_plan_reference_and_sem_values(self):
        channels = [
            {"name": "Channel 1", "light_level": 8.0, "exposure": 1.0},
            {"name": "Channel 2", "light_level": 7.0, "exposure": 1.0},
            {"name": "Channel 3", "light_level": 3.0, "exposure": 1.0},
        ]
        histogram = self.show_dialog(LightHistogramDialog(channels, "Exposure Control"))
        self.assertEqual(histogram.tabs.count(), 3)
        histogram.levels[0].setValue(9.5)
        click(visible_button(histogram, "Analyze"))
        self.assertEqual(histogram.value_table.item(0, 0).text(), "9.50")
        click(visible_button(histogram, "Finish"))
        self.assertEqual(histogram.result_channels[0]["light_level"], 9.5)

        plan = self.show_dialog(LightSamplePlanDialog([[0, 0]]))
        click(visible_button(plan, "Set All Die to Selection Mode"))
        selected_after_all = set(plan.canvas.selected)
        self.assertGreater(len(selected_after_all), 1)
        click(plan.undo_button)
        self.assertEqual(plan.canvas.selected, {(0, 0)})
        click(plan.redo_button)
        self.assertEqual(plan.canvas.selected, selected_after_all)
        plan.edge_enabled.setChecked(True)
        plan.edge.setValue(7500.0)
        click(plan.apply_edge_button)
        self.assertAlmostEqual(plan.canvas.edge_exclusion_percent, 5.0)
        click(visible_button(plan, "Finish"))
        self.assertGreaterEqual(len(plan.result_dies), 1)

        reference = self.show_dialog(ReferenceDieDialog([1, 2]))
        reference.column.setValue(4)
        reference.row.setValue(5)
        click(visible_button(reference, "OK"))
        self.assertEqual([reference.column.value(), reference.row.value()], [4, 5])

        sem = self.show_dialog(SemFovDialog(10))
        sem.fov.setValue(18.5)
        click(visible_button(sem, "OK"))
        self.assertEqual(sem.fov.value(), 18.5)

    def test_master_plan_pattern_legend_and_color_paths(self):
        state = default_sample_plan()
        master = self.show_dialog(MasterSamplePlanDialog(state))
        master.name.setEditText("Manual QA")
        click(visible_button(master, "Store"))
        self.assertIn("Manual QA", master.result_state["master_plans"])
        click(visible_button(master, "OK"))

        sample = self.show_dialog(SamplePlanDialog(state))
        sample.pattern_action.trigger()
        process_events()
        pattern = sample.pattern_panel
        click(visible_button(pattern, "Clear"))
        self.assertFalse(any(any(row) for row in pattern.grid.cells))
        click(visible_button(pattern, "Invert"))
        self.assertTrue(all(all(row) for row in pattern.grid.cells))
        click(visible_button(pattern, "Apply Pattern"))
        self.assertEqual(sample.state["inspection_pattern"], pattern.pattern())
        click(sample.finish_button)

        legend = self.show_dialog(SamplePlanLegendDialog())
        click(legend.close_button)
        self.assertFalse(legend.isVisible())

        colors = self.show_dialog(SamplePlanColorsDialog())
        colors.category.setCurrentText("Alignment")
        self.assertEqual(colors.table.item(0, 1).text(), "Alignment")
        click(visible_button(colors, "Apply"))
        self.assertTrue(colors.isVisible())
        click(visible_button(colors, "OK"))
        self.assertEqual(colors.result_scheme, colors.scheme)

    def test_nef_add_save_delete_and_ido_missing_classifier_gate(self):
        nef = self.show_dialog(NuisanceFilterSetupDialog())
        with patch("puma_ui.modules.inspection_tests.nef.QFileDialog.getOpenFileName", return_value=("LineA.nef", "")):
            click(visible_button(nef, "Add"))
        self.assertEqual(nef.table.rowCount(), 1)
        replace_text(nef.setup_name, "Manual QA")
        nef.table.item(0, 1).setCheckState(Qt.Checked)
        click(nef.save_button)
        self.assertIn("Manual QA", nef.state["saved_setups"])
        click(visible_button(nef, "OK"))
        self.assertTrue(nef.result_state["keep_nuisance_defects"])

        ido = self.show_dialog(IdoClassifierDialog())
        with patch("puma_ui.modules.inspection_tests.nef.QMessageBox.warning") as warning:
            click(visible_button(ido, "Open"))
        warning.assert_called_once()
        click(visible_button(ido, "Cancel"))

    def test_nef_viewer_follows_selection_and_setup_icons_have_distinct_actions(self):
        from puma_ui.qt_compat import QComboBox, QToolBar, QTabWidget

        state = {"classifiers": [{"name": "Filter"}, {"name": "Bins", "type": "iDO", "rough_code": "R7"}]}
        dialog = self.show_dialog(NuisanceFilterSetupDialog(state))
        self.assertEqual(dialog.findChildren(QComboBox), [dialog.saved])
        self.assertTrue(dialog.saved.isEditable())
        self.assertIsNone(dialog.findChild(QTabWidget))
        self.assertFalse(dialog.findChild(QToolBar).isEnabled())
        self.assertFalse(dialog.auto_refresh.isEnabled())
        self.assertFalse(dialog.apply_nuisance.isEnabled())
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Polarity")
        self.assertFalse(dialog.up_button.isEnabled())
        self.assertTrue(dialog.down_button.isEnabled())

        def click_cell(row, col):
            rect = dialog.table.visualItemRect(dialog.table.item(row, col))
            QTest.mouseClick(dialog.table.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
            process_events()

        click_cell(0, 1)
        self.assertTrue(dialog._rows()[0]["keep_nuisance_defects"])
        click_cell(1, 0)
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Rough Code")
        self.assertTrue(dialog._rows()[1]["enabled"])
        click_cell(1, 2)
        self.assertTrue(dialog._rows()[1]["st_nef"])
        self.assertEqual(dialog.tree_canvas.nodes[0]["name"], "Polarity")
        click_cell(1, 2)
        click(dialog.up_button)
        self.assertEqual(dialog._rows()[0]["name"], "Bins")
        self.assertFalse(dialog.up_button.isEnabled())
        click(dialog.down_button)
        self.assertFalse(dialog.down_button.isEnabled())
        replace_text(dialog.setup_name, "Pair")
        click(dialog.save_button)
        click(dialog.remove_button)
        self.assertEqual([c["name"] for c in dialog._rows()], ["Filter"])
        replace_text(dialog.setup_name, "One")
        click(dialog.save_button)
        click(dialog.clear_button)
        self.assertEqual(dialog.setup_name.text(), "One")
        self.assertEqual(dialog._rows(), [])
        self.assertEqual(dialog.tree_canvas.nodes, [])
        self.assertEqual(len(dialog.state["saved_setups"]), 2)
        dialog.saved.setCurrentIndex(dialog.saved.findText("One"))
        self.assertEqual(len(dialog._rows()), 1)
        click(dialog.delete_setup_button)
        self.assertEqual(list(dialog.state["saved_setups"]), ["Pair"])
        self.assertFalse(dialog._rows())
        dialog.saved.setCurrentIndex(dialog.saved.findText("Pair"))
        click(visible_button(dialog, "OK"))
        self.assertEqual(dialog.result_state["setup_name"], "Pair")
        self.assertTrue(dialog.result_state["classifiers"][0]["keep_nuisance_defects"])
        self.assertEqual(dialog.result_state["classifiers"][1]["rough_code"], "R7")
        self.assertNotIn("saved_setups", state)

    def test_segmentation_image_grab_gate_and_completed_path(self):
        dialog = self.show_dialog(SegmentationImageGrabDialog([]))
        with patch("puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning") as warning:
            click(visible_button(dialog, "Finish"))
        warning.assert_called_once()
        click(visible_button(dialog, "Mark New Site"))
        with patch("puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning") as warning:
            click(visible_button(dialog, "Finish"))
        warning.assert_called_once()
        click(visible_button(dialog, "Grab Images"))
        wait_for_image_grab(dialog)
        self.assertEqual(dialog.progress.value(), 100)
        click(visible_button(dialog, "Finish"))
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertTrue(dialog.result_sites[0]["grabbed"])

    def test_sdi_image_box_rejects_outside_die_then_saves(self):
        dialog = self.show_dialog(SDIImageBoxDialog([0.2, 0.2, 0.3, 0.3]))
        dialog.controls[0].setValue(0.8)
        dialog.controls[2].setValue(0.4)
        with patch("puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning") as warning:
            click(visible_button(dialog, "Mark and Advance"))
        warning.assert_called_once()
        dialog.controls[0].setValue(0.1)
        dialog.controls[2].setValue(0.4)
        click(visible_button(dialog, "Mark and Advance"))
        self.assertEqual(dialog.result_box[0], 0.1)

    def test_vnc_dcf_cib_and_channel_fusion_numeric_validation(self):
        vnc = self.show_dialog(VariableNoiseControlDialog({}, ["R1"]))
        select_combo(vnc.mode, "Collect Bandwidth")
        vnc.table.setCurrentCell(0, 0)
        vnc.table.setFocus()
        QTest.keyClick(vnc.table, Qt.Key_Space)
        process_events()
        self.assertEqual(vnc.table.item(0, 0).checkState(), Qt.Checked)
        click(visible_button(vnc, "OK"))
        self.assertIsNotNone(vnc.result_state)

        dcf_state = {"R1": [{"Channel": 1, "Alpha": 1, "Beta": 1, "Gamma": 1, "Delta": 1, "Postfilter": "None"}]}
        dcf = self.show_dialog(DecoupledChannelFusionDialog(dcf_state, ["R1"]))
        click(visible_button(dcf, "OK"))
        self.assertIsNotNone(dcf.result_state)

        channels = [
            {"clip": 0, "offset": 0, "L0": 0, "K": 1, "preconvolver": "None"}
            for _ in range(3)
        ]
        cib = self.show_dialog(CibParametersDialog(channels))
        cib.table.item(0, 4).setText("0")
        with patch("puma_ui.modules.inspection_tests.sensitivity.QMessageBox.warning") as warning:
            click(visible_button(cib, "OK"))
        warning.assert_called_once()
        cib.table.item(0, 4).setText("1")
        click(visible_button(cib, "OK"))
        self.assertEqual(len(cib.result_state), 3)

        flavors = self.show_dialog(ChannelFusionFlavorDialog([
            {"name": "CF2", "enabled": False, "threshold": 45}
        ], "HLAT"))
        flavors.table.item(0, 2).setText("-1")
        with patch("puma_ui.modules.inspection_tests.sensitivity.QMessageBox.warning") as warning:
            click(visible_button(flavors, "OK"))
        warning.assert_called_once()
        flavors.table.item(0, 2).setText("55")
        flavors.table.item(0, 0).setCheckState(Qt.Checked)
        click(visible_button(flavors, "OK"))
        self.assertTrue(flavors.result_state[0]["enabled"])


if __name__ == "__main__":
    unittest.main()

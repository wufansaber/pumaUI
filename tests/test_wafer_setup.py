from __future__ import annotations

from copy import deepcopy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.qt_compat import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QEvent,
    QLabel,
    QMenuBar,
    QMessageBox,
    QPointF,
    QPushButton,
    QSlider,
    QSpinBox,
    Qt,
    QTimer,
    QWidget,
)
from puma_ui.interaction_guard import WheelEditGuard, install_wheel_edit_guard
from manual_ui_helpers import QTest


def _image_samples(image) -> tuple:
    if image is None or image.width() < 80 or image.height() < 80:
        return tuple()
    return tuple(
        image.pixel(x, y)
        for y in range(60, image.height() - 40, 28)
        for x in range(60, image.width() - 40, 36)
    )
from puma_ui.main_window import CareAreasPreview, PumaMainWindow, SamplePlanPreview
from puma_ui.modules.image_display.dialog import AdvancedOpticsDialog, ImageDisplayWindow
from puma_ui.modules.defect_data.dialogs import (
    SaveImportedLotResultDialog,
    SelectDefectDataDialog,
    SelectImportedWaferDialog,
)
from puma_ui.modules.inspection_tests import (
    CareAreasDialog,
    NanoPointImageTemplatesDialog,
    TestsSetupDialog,
    default_test,
)
from puma_ui.modules.inspection_tests.light_training import (
    LightTrainingDialog,
    NoiseBoxDialog,
    light_channel_metrics,
)
from puma_ui.modules.inspection_tests.sample_plan import (
    SamplePlanDialog,
    inspectable_die_count,
)
from puma_ui.modules.inspection_tests.segmentation import (
    SDISensitivityDialog,
    SegmentationDialog,
    SegmentationSetupDialog,
    SingleDieInspectionDialog,
)
from puma_ui.modules.inspection_tests.sensitivity import SensitivityDialog
from puma_ui.modules.inspection_tests.fourier import (
    AdvancedFourierOptionsDialog,
    FourierBoxDialog,
    fourier_channel_training_score,
)
from puma_ui.modules.inspection_tests.care_areas import (
    ApplyOffsetDialog,
    HotSpotInstructionsDialog,
    setup_review_positions,
    CareAreaImportDialog,
    CopyFillDialog,
    RegisterCareAreaGroupDialog,
    care_area_file_metadata,
)
from puma_ui.modules.recipe_lifecycle import (
    ExtractComponentDialog,
    InspectionPropertiesDialog,
    InsertComponentDialog,
    RecipeHistoryDialog,
    OverwriteConfirmationDialog,
    SaveInspectionDialog,
)
from puma_ui.modules.select_inspection import OpenInspectionRecipeDialog
from puma_ui.modules.wafer_alignment.dialogs import (
    DEFAULT_ALIGNMENT_QUALITY_TARGETS,
    AlignmentImagingModeDialog,
    AlignmentMenuDialog,
    AlignmentParametersDialog,
    AlignmentRunDialog,
    LowMagDieCornerImageDialog,
    AlignmentSettingsDialog,
    AlignmentSiteImageDialog,
    BFAlignmentParametersDialog,
    AutoSiteAlignmentParametersDialog,
    AutoSiteSelectionDialog,
    QualifyWithTestOpticsDialog,
    SelectAlignmentSitesDialog,
    evaluate_alignment_quality,
    simulated_alignment_candidate_scores,
)
from puma_ui.modules.wafer_handling.dialog import WaferHandlingDialog
from puma_ui.modules.wafer_handling.operation import semi_wafer_id
from puma_ui.modules.wafer_map.dialog import (
    EditMapDialog,
    ReticleSizeDialog,
    ScribeLinesSetupDialog,
    SpecifyDieValuesDialog,
    WaferMapSetupDialog,
    WaferMapCanvas,
    die_grid_dimensions,
    WaferMapSiteCanvas,
    WaferMapSiteSelectionDialog,
)
from puma_ui.modules.wafer_properties.dialogs import (
    EditLayerDatabaseDialog,
    WaferPropertiesDialog,
    normalize_wafer_properties,
)
from puma_ui.modules.show_wafer.panel import ShowWaferPanel
from puma_ui.modules.run_control.dialogs import RunStatusDialog
from puma_ui.recipe_store import RecipeStore


class WaferSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_mouse_wheel_edits_values_only_after_clicking_the_control(self):
        guard = WheelEditGuard()
        surface = QWidget()
        controls = [QComboBox(surface), QSpinBox(surface), QDoubleSpinBox(surface), QSlider(surface)]
        controls[0].addItems(["A", "B"])
        for control in controls:
            wheel = QEvent(QEvent.Wheel)
            self.assertTrue(guard.eventFilter(control, wheel))
            self.assertFalse(guard.eventFilter(control, QEvent(QEvent.MouseButtonPress)))
            self.assertFalse(guard.eventFilter(control, QEvent(QEvent.Wheel)))
            self.assertIs(guard.active_editor, control)
        self.assertIs(guard._editor_for(controls[1].lineEdit()), controls[1])
        guard.eventFilter(surface, QEvent(QEvent.MouseButtonPress))
        self.assertIsNone(guard.active_editor)
        self.assertTrue(guard.eventFilter(controls[0], QEvent(QEvent.Wheel)))

    def test_wheel_guard_installs_once_per_application(self):
        existing = getattr(self.app, "_puma_wheel_edit_guard", None)
        if existing is not None:
            self.app.removeEventFilter(existing)
            delattr(self.app, "_puma_wheel_edit_guard")
        first = install_wheel_edit_guard(self.app)
        second = install_wheel_edit_guard(self.app)
        self.assertIs(first, second)

    def test_new_wafer_map_does_not_claim_an_existing_pattern(self):
        dialog = WaferMapSetupDialog()
        self.assertFalse(dialog.die_pattern_defined)
        self.assertEqual(dialog.die_count, 0)

    def test_wafermap_view_matches_the_initial_manual_page(self):
        dialog = WaferMapSetupDialog()
        self.assertEqual(dialog.windowTitle(), "Wafermap View")
        for name in (
            "Die Values",
            "Scribe Lines",
            "Define Inner Die",
            "Edit Map",
            "Reticle Size",
            "Adjust Die Corner",
            "Registration Site",
        ):
            self.assertIn(name, dialog.menu_buttons)
            self.assertTrue(dialog.menu_buttons[name].isEnabled())
        self.assertEqual(dialog.end_button.text(), "End")
        self.assertEqual(dialog.die_pitch_value.text(), "")
        self.assertEqual(dialog.reticle_size_value.text(), "")
        self.assertFalse(dialog.advanced_button.isEnabled())
        self.assertIn("Number of Die on Wafer:", dialog.number_die_label.text())
        self.assertTrue(dialog.number_die_label.text().rstrip().endswith("0"))
        self.assertIn("300 mm", dialog.wafer_diameter_label.text())
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertIn("Die Pitch (μm)", labels)
        self.assertIn("Reticle Size", labels)
        for name in ("Valid Die", "Reticle", "Origin Die", "Reference die for reticles"):
            self.assertIn(name, labels)
        self.assertNotIn("Invalid Die", labels)
        self.assertFalse(dialog.wafer_canvas.grid_defined)

        dialog._apply_die_values("die_pitch", 5000.0, 6000.0)
        self.assertIn("5000.000", dialog.die_pitch_value.text())
        self.assertIn("6000.000", dialog.die_pitch_value.text())
        self.assertTrue(dialog.advanced_button.isEnabled())
        self.assertFalse(dialog.number_die_label.text().rstrip().endswith(" 0"))
        dialog._apply_reticle_size(True, 3, 2, (1, 1))
        self.assertEqual(dialog.reticle_size_value.text(), "3 x 2")

    def test_die_values_offers_wafer_map_or_die_pitch_and_warns_before_redefining(self):
        specify = SpecifyDieValuesDialog()
        self.assertEqual(specify.windowTitle(), "Specify Die Values")
        self.assertTrue(specify.use_wafer_map.isChecked())
        self.assertFalse(specify.use_die_pitch.isChecked())
        self.assertFalse(specify.x_pitch.isEnabled())
        self.assertFalse(specify.y_pitch.isEnabled())
        self.assertEqual(specify.x_pitch.value(), 1500.0)
        self.assertEqual(specify.y_pitch.value(), 1500.0)
        self.assertIn("μm", specify.x_pitch.suffix())
        specify.use_die_pitch.setChecked(True)
        self.assertTrue(specify.x_pitch.isEnabled())
        self.assertTrue(specify.y_label.isEnabled())

        fresh = WaferMapSetupDialog()
        captured = {}

        created = []

        class FakeSites:
            def __init__(self, mode, width, height, parent=None):
                captured["mode"] = mode
                captured["width"] = width
                captured["height"] = height
                created.append((mode, width, height))

            def exec(self):
                return QDialog.Rejected

        def accept_wafer_map(dialog):
            dialog.use_wafer_map.setChecked(True)
            return QDialog.Accepted

        with patch("puma_ui.modules.wafer_map.dialog.QMessageBox.warning") as warning, patch.object(
            SpecifyDieValuesDialog, "exec", accept_wafer_map,
        ), patch("puma_ui.modules.wafer_map.dialog.WaferMapSiteSelectionDialog", FakeSites):
            fresh._open_die_values()
        warning.assert_not_called()
        self.assertTrue(fresh.site_selection_active)
        self.assertFalse(fresh.die_pattern_defined)
        self.assertNotIn("discarded", fresh.windowTitle())
        self.assertEqual(created, [])

        def accept_pitch(dialog):
            dialog.use_die_pitch.setChecked(True)
            dialog.x_pitch.setValue(2500.0)
            dialog.y_pitch.setValue(3600.0)
            return QDialog.Accepted

        with patch.object(SpecifyDieValuesDialog, "exec", accept_pitch), patch(
            "puma_ui.modules.wafer_map.dialog.WaferMapSiteSelectionDialog", FakeSites,
        ):
            fresh._open_die_values()
        self.assertEqual(created, [])
        self.assertFalse(fresh.site_selection_active)
        self.assertTrue(fresh.die_pattern_defined)
        self.assertEqual(fresh.die_value_mode, "die_pitch")
        self.assertEqual(fresh.die_pitch_width, 2500.0)
        self.assertEqual(fresh.die_pitch_height, 3600.0)
        self.assertEqual(fresh.wafer_canvas.die_corner_stage, (0.0, 0.0))

        def accept_small_pitch(dialog):
            dialog.use_die_pitch.setChecked(True)
            dialog.x_pitch.setValue(100.0)
            dialog.y_pitch.setValue(1200.0)
            return QDialog.Accepted

        small = WaferMapSetupDialog()
        created.clear()
        with patch.object(SpecifyDieValuesDialog, "exec", accept_small_pitch), patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
        ) as warning, patch(
            "puma_ui.modules.wafer_map.dialog.WaferMapSiteSelectionDialog", FakeSites,
        ):
            small._open_die_values()
        self.assertIn("1500", warning.call_args.args[2])
        self.assertEqual(created, [])
        self.assertFalse(small.die_pattern_defined)

        existing = WaferMapSetupDialog()
        existing._apply_die_values("die_pitch", 5000.0, 6000.0)
        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.No,
        ) as warning, patch("puma_ui.modules.wafer_map.dialog.SpecifyDieValuesDialog") as specify_dialog:
            existing._open_die_values()
        self.assertEqual(warning.call_args.args[1], "Puma 9xxx -- Msg 40020041H (1073872961)")
        self.assertIn("already defined for this inspection", warning.call_args.args[2])
        self.assertIn("Continue?", warning.call_args.args[2])
        specify_dialog.assert_not_called()
        self.assertEqual(existing.die_pitch_width, 5000.0)
        self.assertIn("retained", existing.windowTitle())

        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.Yes,
        ), patch.object(SpecifyDieValuesDialog, "exec", return_value=QDialog.Rejected):
            existing._open_die_values()
        self.assertEqual(existing.die_pitch_width, 5000.0)
        self.assertEqual(existing.die_pitch_height, 6000.0)

    def test_blank_wafer_skips_wafermap_and_points_to_inspection_setup(self):
        window = PumaMainWindow()
        window.current_recipe.setdefault("wafer_properties", {})["type"] = "Blank"
        with patch("puma_ui.main_window.QMessageBox.information") as information:
            self.assertFalse(window.open_wafer_map())
        information.assert_called_once()
        self.assertEqual(information.call_args.args[1], "Wafermap")
        self.assertIn("do not require a wafermap", information.call_args.args[2])
        self.assertIn("Inspection Setup", information.call_args.args[2])
        self.assertNotIn("wafer_map", window.workspace_pages)
        window.close()

    def _blank_wafer_sample(self, canvas, orientation, mark):
        canvas.set_wafer_fiducial(orientation, mark)
        canvas.resize(700, 700)
        canvas.show()
        QApplication.processEvents()
        image = canvas.grab().toImage()
        frame = canvas.rect().adjusted(8, 8, -8, -8)
        side = min(frame.width(), frame.height())
        origin_x = frame.center().x() - side // 2
        origin_y = frame.center().y() - side // 2
        wafer_side = int(side * 0.93)
        wafer_x = origin_x + (side - wafer_side) // 2
        wafer_y = origin_y + (side - wafer_side) // 2 + 4
        center_x = wafer_x + wafer_side // 2
        center_y = wafer_y + wafer_side // 2
        return image, {
            "center": image.pixelColor(center_x, center_y),
            "top": image.pixelColor(center_x, wafer_y + 8),
            "bottom": image.pixelColor(center_x, wafer_y + wafer_side - 8),
            "left": image.pixelColor(wafer_x + 8, center_y),
            "right": image.pixelColor(wafer_x + wafer_side - 8, center_y),
        }

    def test_wafer_map_regions_stay_apart_and_the_wafer_stays_inside(self):
        dialog = WaferMapSetupDialog()
        dialog.setMinimumSize(0, 0)
        dialog.resize(1180, 640)
        dialog.show()
        QApplication.processEvents()
        rail = dialog.left_rail.geometry()
        canvas = dialog.wafer_canvas.geometry()
        panel = dialog.right_panel.geometry()
        bounds = dialog.rect()
        self.assertFalse(canvas.intersects(rail))
        self.assertFalse(canvas.intersects(panel))
        self.assertFalse(rail.intersects(panel))
        self.assertGreaterEqual(canvas.left(), rail.right())
        self.assertLessEqual(canvas.right(), panel.left())
        for region in (rail, canvas, panel):
            self.assertGreaterEqual(region.left(), bounds.left())
            self.assertGreaterEqual(region.top(), bounds.top())
            self.assertLessEqual(region.right(), bounds.right())
            self.assertLessEqual(region.bottom(), bounds.bottom())
        frame = dialog.wafer_canvas.rect().adjusted(8, 8, -8, -8)
        side = min(frame.width(), frame.height())
        wafer_side = int(side * 0.93)
        wafer_y = frame.center().y() - side // 2 + (side - wafer_side) // 2
        if frame.center().y() - side // 2 + side - (wafer_y + wafer_side) > 4:
            wafer_y += 4
        self.assertGreater(side, 80)
        self.assertGreaterEqual(wafer_y, 0)
        self.assertLess(wafer_y + wafer_side, dialog.wafer_canvas.height())
        pitch_center = dialog.die_pitch_value.mapTo(dialog, dialog.die_pitch_value.rect().center())
        advanced_center = dialog.advanced_button.mapTo(dialog, dialog.advanced_button.rect().center())
        self.assertTrue(panel.contains(pitch_center))
        self.assertTrue(panel.contains(advanced_center))
        dialog.close()

    def test_unconfigured_wafer_map_shows_a_blank_wafer_with_the_fiducial(self):
        canvas = WaferMapCanvas()
        self.assertFalse(canvas.grid_defined)
        self.assertEqual(canvas.fiducial_orientation, 180)
        self.assertEqual(canvas.fiducial_mark, "notch")
        image, sample = self._blank_wafer_sample(canvas, 0, "Notched")
        self.assertEqual(sample["center"].name(), "#ffffff")
        self.assertEqual(sample["top"].name(), "#858583")
        self.assertEqual(sample["bottom"].name(), "#ffffff")
        self.assertNotEqual(sample["left"].name(), "#858583")
        image, sample = self._blank_wafer_sample(canvas, 180, "Notched")
        self.assertEqual(sample["bottom"].name(), "#858583")
        self.assertEqual(sample["top"].name(), "#ffffff")
        image, sample = self._blank_wafer_sample(canvas, 90, "Flat")
        self.assertEqual(canvas.fiducial_mark, "flat")
        self.assertEqual(sample["right"].name(), "#858583")
        self.assertEqual(sample["left"].name(), "#ffffff")
        self.assertEqual(sample["center"].name(), "#ffffff")
        canvas.close()

    def test_wafer_map_blank_wafer_follows_recipe_and_loaded_orientation(self):
        window = PumaMainWindow()
        properties = window.current_recipe.setdefault("wafer_properties", {})
        properties.update({
            "type": "Patterned",
            "orientation": "Down (180 deg.)",
            "align_mark": "Flat",
            "diameter": "200 mm",
        })
        window.wafer_runtime_state["wafer_loaded"] = False
        page = window.open_wafer_map()
        self.assertEqual(page.wafer_canvas.fiducial_orientation, 180)
        self.assertEqual(page.wafer_canvas.fiducial_mark, "flat")
        self.assertIn("200 mm", page.wafer_diameter_label.text())
        self.assertEqual(page.die_pitch_value.text(), "")
        self.assertFalse(page.advanced_button.isEnabled())

        window.wafer_runtime_state["wafer_loaded"] = True
        window.wafer_runtime_state["required_orientation"] = "0"
        page = window.open_wafer_map()
        self.assertEqual(page.wafer_canvas.fiducial_orientation, 0)
        self.assertEqual(page.wafer_canvas.fiducial_mark, "flat")
        self.assertIn("200 mm", page.wafer_diameter_label.text())
        window.close()

    def test_show_wafer_panel_enforces_carrier_and_chuck_state(self):
        panel = ShowWaferPanel(operation_duration_ms=0, operation_timeout_ms=0)
        self.assertFalse(panel.wafer_loaded)
        self.assertTrue(panel.carrier_mapped[1])
        self.assertFalse(panel.carrier_mapped[2])
        self.assertIn("#3cbf4a", panel.port_controls[1]["lamps"][0].styleSheet())
        self.assertIn("#3cbf4a", panel.port_controls[1]["lamps"][1].styleSheet())
        self.assertIn("#6a6a6a", panel.port_controls[2]["lamps"][0].styleSheet())
        self.assertIn("#6a6a6a", panel.port_controls[2]["lamps"][1].styleSheet())
        panel.carrier_loaded[2] = True
        panel.carrier_mapped[2] = False
        panel._refresh()
        self.assertIn("#3cbf4a", panel.port_controls[2]["lamps"][0].styleSheet())
        self.assertIn("#6a6a6a", panel.port_controls[2]["lamps"][1].styleSheet())
        self.assertEqual(panel.port_controls[2]["stack"].currentIndex(), 1)
        panel.carrier_loaded[2] = False
        self.assertTrue(panel._load_wafer())
        self.assertTrue(panel.wafer_loaded)
        self.assertFalse(panel._unload_carrier(1))
        self.assertTrue(panel.carrier_loaded[1])

        self.assertTrue(panel._unload_wafer())
        self.assertEqual(panel.slot_states[1][25], "Present")
        self.assertTrue(panel._unload_carrier(1))
        self.assertFalse(panel.carrier_loaded[1])

    def test_show_wafer_panel_load_align_recovery_and_orientation(self):
        panel = ShowWaferPanel(operation_duration_ms=0, operation_timeout_ms=0)
        panel._load_carrier(2)
        panel._select_slot(2, 10)
        self.assertTrue(panel._load_and_align())
        self.assertEqual((panel.wafer_source_port, panel.wafer_source_slot), (2, 10))
        self.assertEqual(panel.slot_states[2][10], "Aligned")
        panel._set_orientation(90)
        self.assertEqual(panel.orientation, 90)
        self.assertTrue(panel.orientation_controls[90].isChecked())
        panel._automatic_recovery()
        self.assertFalse(panel.wafer_loaded)
        self.assertEqual(panel.slot_states[2][10], "Present")

    def test_embedded_show_wafer_panel_uses_the_same_timed_transfer(self):
        panel = ShowWaferPanel(
            operation_duration_ms=10000,
            operation_timeout_ms=12000,
        )
        slot = panel.port_controls[1]["slots"][25]
        self.assertTrue(panel._load_wafer())
        self.assertEqual(slot.wafer_state, "Loading")
        self.assertFalse(panel.wafer_loaded)
        self.assertEqual(panel.status_label.text(), "Loading")
        panel.finish_slot_animation()
        self.assertTrue(panel.wafer_loaded)
        self.assertEqual(slot.wafer_state, "Loaded")
        self.assertTrue(panel._load_and_align() is False)
        self.assertTrue(panel._unload_wafer())
        self.assertEqual(slot.wafer_state, "Unloading")
        panel.finish_slot_animation()
        self.assertEqual(slot.wafer_state, "Present")
        self.assertTrue(panel._load_and_align())
        self.assertEqual(slot.wafer_state, "Loading")
        panel.advance_slot_animation()
        self.assertEqual(slot.wafer_state, "Aligning")
        panel.advance_slot_animation()
        self.assertEqual(slot.wafer_state, "Aligned")
        self.assertTrue(panel.wafer_aligned)

    def test_closing_wafer_handling_finishes_without_a_running_transfer(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        self.assertTrue(dialog._load_wafer())
        self.assertFalse(dialog.operation.active)
        self.assertTrue(dialog.wafer_loaded)
        self.assertTrue(dialog._terminate_operation_for_close())
        self.assertEqual(dialog.slot_states[1][25], "Loaded")

    def test_show_wafer_panel_port_choice_is_a_visible_count(self):
        panel = ShowWaferPanel()
        self.assertEqual(set(panel.port_widgets), {1, 2})
        panel.set_visible_ports("1")
        self.assertFalse(panel.port_widgets[1].isHidden())
        self.assertTrue(panel.port_widgets[2].isHidden())
        panel.set_visible_ports("2")
        self.assertTrue(panel.port_widgets[1].isHidden())
        self.assertFalse(panel.port_widgets[2].isHidden())
        panel.set_visible_ports("All")
        self.assertFalse(panel.port_widgets[1].isHidden())
        self.assertFalse(panel.port_widgets[2].isHidden())

        recipe_dialog = OpenInspectionRecipeDialog()
        self.assertEqual([button.text() for button in recipe_dialog.load_port_buttons], ["1", "2", "All"])
        self.assertEqual(recipe_dialog.load_port_label.text(), "Show Load Port:")
        self.assertEqual(recipe_dialog._current_load_port_choice(), "All")
        recipe_dialog._set_wafer_visible(True, resize_window=False)
        recipe_dialog._set_load_port("2")
        self.assertTrue(recipe_dialog.wafer_panel.port_widgets[1].isHidden())
        self.assertFalse(recipe_dialog.wafer_panel.port_widgets[2].isHidden())

    def test_open_wafer_handling_stays_loaded_when_alignment_opens(self):
        window = PumaMainWindow()
        dialog = WaferHandlingDialog(
            window,
            state=window.wafer_runtime_state,
            recipe=window.current_recipe,
            operation_duration_ms=0,
            operation_timeout_ms=0,
        )
        window._wafer_handling_dialog = dialog
        dialog.show()
        self.assertTrue(dialog._load_wafer())
        self.assertTrue(dialog.wafer_loaded)
        self.assertTrue(window.wafer_runtime_state["wafer_loaded"])
        self.assertEqual(window.wafer_runtime_state["wafer_source_slot"], 25)

        with patch("puma_ui.main_window.QMessageBox.warning") as warning:
            page = window.open_alignment_menu()
        warning.assert_not_called()
        self.assertIsNotNone(page)

        again = window.open_wafer_handling()
        self.assertIs(again, dialog)
        self.assertTrue(again.wafer_loaded)
        self.assertEqual(again.slot_states[1][25], "Loaded")
        page.reject()
        dialog.close()

    def test_show_wafer_state_stays_linked_with_wafer_handling(self):
        shared = {
            "selected_port": 1,
            "carrier_loaded": {1: True, 2: False},
            "selected_slots": {1: 25, 2: None},
            "wafer_loaded": False,
            "wafer_aligned": False,
            "required_orientation": "180",
        }
        panel = ShowWaferPanel(state=shared, operation_duration_ms=0, operation_timeout_ms=0)
        self.assertTrue(panel._load_and_align())
        self.assertTrue(shared["wafer_loaded"])
        self.assertTrue(shared["wafer_aligned"])
        self.assertEqual(shared["slot_states"][1][25], "Aligned")
        self.assertEqual(shared["required_orientation"], "180")

        dialog = WaferHandlingDialog(state=shared, operation_duration_ms=0, operation_timeout_ms=0)
        self.assertTrue(dialog.wafer_loaded)
        self.assertTrue(dialog.wafer_aligned)
        self.assertEqual(dialog.slot_states[1][25], "Aligned")
        self.assertEqual(dialog.port_panels[1].slot_buttons[25].wafer_state, "Aligned")
        self.assertTrue(dialog._unload_wafer())
        panel.apply_state(dialog.result_state())
        self.assertFalse(panel.wafer_loaded)
        self.assertEqual(panel.slot_states[1][25], "Present")
        self.assertEqual(panel.runtime_state["slot_states"][1][25], "Present")

    def test_embedded_wafer_panel_alignment_follows_selected_recipe(self):
        panel = ShowWaferPanel()
        panel._unload_wafer()
        panel.update_recipe(
            {
                "wafer_properties": {"type": "Patterned"},
                "alignment": {"sites_defined": False},
            }
        )
        self.assertFalse(panel.load_align_button.isEnabled())
        self.assertTrue(panel.load_wafer_button.isEnabled())

        panel.update_recipe(
            {
                "wafer_properties": {"type": "Patterned"},
                "alignment": {"sites_defined": True},
            }
        )
        self.assertTrue(panel.load_align_button.isEnabled())
        panel.update_recipe(
            {
                "wafer_properties": {"type": "Blank"},
                "alignment": {"sites_defined": True},
            }
        )
        self.assertFalse(panel.load_align_button.isEnabled())

    def test_select_inspection_search_filter_clear_and_selection_details(self):
        dialog = OpenInspectionRecipeDialog()
        self.assertTrue(dialog.table.isSortingEnabled())
        self.assertFalse(dialog.path_open_button.isHidden())

        dialog._show_search_panel()
        dialog.find_edit.setText("_180_102")
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "_180_102")

        dialog._hide_search_panel()
        dialog.recipe_filter.setCurrentText("Invalid Recipes")
        self.assertTrue(dialog.clear_recipe_filter_button.isEnabled())
        self.assertGreater(dialog.table.rowCount(), 0)
        for row in range(dialog.table.rowCount()):
            self.assertNotEqual(dialog.table.item(row, 2).text(), "Valid")

        dialog._clear_recipe_filter()
        self.assertEqual(dialog.recipe_filter.currentText(), "All Recipes")
        self.assertFalse(dialog.clear_recipe_filter_button.isEnabled())
        dialog.table.sortItems(0, Qt.DescendingOrder)
        dialog.table.selectRow(0)
        self.assertEqual(
            dialog._current_recipe()["inspection"],
            dialog.table.item(0, 0).text(),
        )

        dialog.find_edit.setText("no-such-recipe")
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertTrue(dialog.path_open_button.isHidden())
        self.assertTrue(dialog.more_status_button.isHidden())

    def test_select_inspection_more_recent_delete_and_name_column_rules(self):
        dialog = OpenInspectionRecipeDialog()
        self.assertIn("inspection", dialog.DEFAULT_VISIBLE_COLUMN_KEYS)
        dialog._set_column_visible("inspection", False)
        dialog._set_column_visible("approval", False)
        dialog._apply_header_columns()
        self.assertFalse(dialog.table.isColumnHidden(0))
        self.assertTrue(dialog.table.isColumnHidden(3))

        invalid_row = next(
            row for row in range(dialog.table.rowCount())
            if dialog.table.item(row, 2).text() != "Valid"
        )
        dialog.table.selectRow(invalid_row)
        self.assertFalse(dialog.more_status_button.isHidden())
        self.assertTrue(dialog.more_status_button.isEnabled())
        valid_row = next(
            row for row in range(dialog.table.rowCount())
            if dialog.table.item(row, 2).text() == "Valid"
        )
        dialog.table.selectRow(valid_row)
        self.assertFalse(dialog.more_status_button.isHidden())
        self.assertFalse(dialog.more_status_button.isEnabled())
        self.assertEqual(dialog.state_edit.text(), "The recipe is valid.")

        dialog._set_source("recent")
        self.assertGreater(dialog.table.rowCount(), 0)
        dialog._clear_recent_items()
        self.assertEqual(dialog.table.rowCount(), 0)

        dialog = OpenInspectionRecipeDialog()
        before = len(dialog.recipes)
        with patch(
            "puma_ui.modules.select_inspection.dialog.DeleteRecipeConfirmationDialog.exec",
            return_value=QDialog.Accepted,
        ):
            dialog._delete_current_recipe()
        self.assertEqual(len(dialog.recipes), before - 1)

    def test_select_inspection_explorer_status_and_new_place_actions(self):
        dialog = OpenInspectionRecipeDialog()
        state_before_open = dialog.state_edit.text()
        with patch(
            "puma_ui.modules.select_inspection.dialog.QDesktopServices.openUrl",
            return_value=True,
        ) as open_url:
            dialog._show_current_recipe_path()
        open_url.assert_called_once()
        self.assertEqual(dialog.path_edit.text(), dialog._current_recipe()["path"])
        self.assertEqual(dialog.state_edit.text(), state_before_open)

        invalid_row = next(
            row for row in range(dialog.table.rowCount())
            if dialog.table.item(row, 0).text() == "_180_102"
        )
        dialog.table.selectRow(invalid_row)
        dialog._show_recipe_status_more()
        self.assertFalse(dialog.status_detail_panel.isHidden())
        self.assertIn("Incomplete recipe", dialog.status_detail.toPlainText())
        dialog._hide_recipe_status_more()
        self.assertTrue(dialog.status_detail_panel.isHidden())

        before = len(dialog.places)
        with patch(
            "puma_ui.modules.select_inspection.dialog.AddNewPlaceDialog.exec",
            return_value=QDialog.Accepted,
        ):
            dialog._add_new_place()
        self.assertEqual(len(dialog.places), before + 1)
        self.assertIsNotNone(dialog.selected_place)
        dialog._remove_selected_place()
        self.assertEqual(len(dialog.places), before)

    def test_main_toolbar_optics_follow_manual_engage_and_apply_rules(self):
        window = PumaMainWindow()
        window._navigate_to("setup")
        self.assertTrue(window.optics_engaged)
        self.assertFalse(window.apply_optics_button.isEnabled())
        self.assertTrue(window.engage_optics_button.isHidden())
        self.assertFalse(window.illumination_spin.isEnabled())
        self.assertFalse(window.wafermap_image_button.isEnabled())
        self.assertTrue(window.rotate_wafer_button.isEnabled())

        original_aperture = window.optics_applied_settings["aperture"]
        window._set_optics_engaged(False)
        window.aperture_spin.setValue(original_aperture + 10)
        self.assertEqual(window.optics_applied_settings["aperture"], original_aperture)
        self.assertTrue(window.apply_optics_button.isEnabled())
        window._apply_toolbar_optics()
        self.assertEqual(window.optics_applied_settings["aperture"], original_aperture + 10)

        window._set_automatic_light(False)
        self.assertTrue(window.illumination_spin.isEnabled())
        self.assertFalse(window.manual_light_button.isHidden())
        self.assertTrue(window.auto_light_button.isHidden())

    def test_home_and_setup_have_distinct_manual_destinations(self):
        window = PumaMainWindow()
        window.show()
        QApplication.processEvents()
        self.assertEqual(window.user_manual_action.shortcut().toString(), "F1")
        for section in window.recipe_overview_sections.values():
            section.set_expanded(True)

        window.setup_breadcrumb.click()
        QApplication.processEvents()

        with patch(
            "puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.Yes
        ) as question:
            window.home_button.click()
        question.assert_called_once()
        QApplication.processEvents()
        self.assertEqual(window._active_route_key, "home")
        self.assertIs(window.workspace_stack.currentWidget(), window.home_page)
        self.assertTrue(window.left_navigation.isHidden())
        self.assertTrue(window.home_button.isChecked())
        self.assertFalse(window.setup_breadcrumb.isChecked())
        self.assertTrue(all(not action.isVisible() for action in window.setup_toolbar_actions))

        window.setup_breadcrumb.click()
        QApplication.processEvents()
        self.assertEqual(window._active_route_key, "setup")
        self.assertIs(window.workspace_stack.currentWidget(), window.overview_scroll)
        self.assertFalse(window.left_navigation.isHidden())
        self.assertFalse(window.home_button.isChecked())
        self.assertTrue(window.setup_breadcrumb.isChecked())
        self.assertTrue(all(action.isVisible() for action in window.setup_toolbar_actions))
        self.assertTrue(window.recipe_overview_sections["Recipe Properties"].expanded)
        self.assertEqual(window.recipe_overview_sections["Recipe Properties"].title, "Recipe Properties")
        self.assertTrue(window.recipe_overview_sections["Wafer Layout"].expanded)
        self.assertTrue(window.recipe_overview_sections["Test 1"].expanded)

        with patch(
            "puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.Yes
        ):
            window.end_button.click()
        QApplication.processEvents()
        self.assertEqual(window._active_route_key, "home")
        self.assertIs(window.workspace_stack.currentWidget(), window.home_page)
        self.assertTrue(window.isVisible())

    def test_setup_exit_confirmation_can_keep_the_session_open(self):
        window = PumaMainWindow()
        window._navigate_to("setup")
        with patch(
            "puma_ui.main_window.QMessageBox.question", return_value=QMessageBox.No
        ):
            result = window._navigate_to("home")
        self.assertFalse(result)
        self.assertEqual(window._active_route_key, "setup")
        self.assertIs(window.workspace_stack.currentWidget(), window.overview_scroll)

    def test_navigation_bar_visibility_follows_the_view_menu(self):
        window = PumaMainWindow()
        window.show()
        QApplication.processEvents()
        self.assertTrue(window.navigation_bar_action.isChecked())
        self.assertTrue(window.navigation_strip_widget.isVisible())

        window.navigation_bar_action.setChecked(False)
        QApplication.processEvents()
        self.assertTrue(window.navigation_strip_widget.isHidden())

        window.navigation_bar_action.setChecked(True)
        QApplication.processEvents()
        self.assertTrue(window.navigation_strip_widget.isVisible())

    def test_navigation_strip_tracks_hierarchy_and_history(self):
        window = PumaMainWindow()
        self.assertFalse(window.back_button.isEnabled())
        self.assertFalse(window.forward_button.isEnabled())

        with patch.object(window, "open_wafer_properties") as open_properties:
            window._navigate_to("wafer_properties")
            self.assertEqual(window.parent_breadcrumb.text(), "Wafer")
            self.assertEqual(window.current_view_label.text(), "Wafer Properties")
            self.assertTrue(window.back_button.isEnabled())
            open_properties.assert_called_once_with()

            window._navigate_history(-1)
            self.assertFalse(window.back_button.isEnabled())
            self.assertTrue(window.forward_button.isEnabled())
            self.assertTrue(window.current_view_label.isHidden())

            window._navigate_history(1)
            self.assertEqual(open_properties.call_count, 2)
            self.assertEqual(window.current_view_label.text(), "Wafer Properties")

    def test_select_inspection_opens_as_a_separate_window(self):
        window = PumaMainWindow()
        current_page = window.workspace_stack.currentWidget()

        def fake_exec(dialog):
            dialog.show()
            self.assertTrue(dialog.isWindow())
            self.assertEqual(dialog.windowTitle(), "Open Inspection Recipe")
            self.assertTrue(dialog.wafer_panel.isVisible())
            self.assertFalse(dialog.wafer_panel.port_widgets[1].isVisible())
            self.assertTrue(dialog.wafer_panel.wafer_footer.isVisible())
            self.assertFalse(dialog.load_port_label.isVisible())
            self.assertEqual(dialog.show_wafer_button.text(), "Show Wafer  >>")
            self.assertLessEqual(dialog.wafer_panel.width(), 180)
            recipe_width = dialog.width()
            recipe_x = dialog.x()
            dialog._set_wafer_visible(True)
            dialog.finish_wafer_slide()
            self.assertTrue(dialog.wafer_panel.port_widgets[1].isVisible())
            self.assertTrue(dialog.wafer_panel.port_widgets[2].isVisible())
            QApplication.processEvents()
            left = dialog.wafer_panel.operations_column
            port_1 = dialog.wafer_panel.port_widgets[1]
            port_2 = dialog.wafer_panel.port_widgets[2]
            self.assertAlmostEqual(port_1.width(), port_2.width(), delta=4)
            self.assertAlmostEqual(port_1.height(), port_2.height(), delta=4)
            self.assertAlmostEqual(left.width(), port_1.width(), delta=8)
            self.assertTrue(dialog.wafer_panel.wafer_footer.isVisible())
            self.assertEqual(dialog.show_wafer_button.text(), "Hide Wafer  <<")
            self.assertTrue(dialog.load_port_label.isVisible())
            self.assertGreater(dialog.width(), recipe_width)
            self.assertLessEqual(dialog.width(), window.width())
            self.assertGreater(dialog.x() + dialog.width(), recipe_x + recipe_width)
            dialog._set_wafer_visible(False)
            dialog.finish_wafer_slide()
            self.assertTrue(dialog.wafer_panel.isVisible())
            self.assertFalse(dialog.wafer_panel.port_widgets[1].isVisible())
            self.assertEqual(dialog.show_wafer_button.text(), "Show Wafer  >>")
            return QDialog.Rejected

        with patch.object(QDialog, "exec", fake_exec):
            window._navigate_to("select_inspection")

        self.assertNotIn("select_inspection", window.workspace_pages)
        self.assertIs(window.workspace_stack.currentWidget(), current_page)

    def test_alignment_menu_opens_inside_the_main_workspace(self):
        window = PumaMainWindow()
        window.wafer_runtime_state["wafer_loaded"] = True
        with patch.object(QDialog, "exec", side_effect=AssertionError("modal exec called")):
            page = window._navigate_to("alignment")

        self.assertIsInstance(page, AlignmentMenuDialog)
        self.assertIs(window.workspace_stack.currentWidget(), page)
        self.assertIs(page.parent(), window.workspace_stack)
        self.assertFalse(page.isWindow())
        self.assertEqual(window._active_route_key, "alignment")
        self.assertEqual(window.current_view_label.text(), "Alignment")

        page.reject()
        QApplication.processEvents()
        self.assertNotIn("alignment", window.workspace_pages)
        self.assertIs(window.workspace_stack.currentWidget(), window.overview_scroll)

    def test_top_navigation_restores_cached_workspace_page(self):
        window = PumaMainWindow()
        window._navigate_to("wafer_map")
        wafer_page = window.workspace_pages["wafer_map"]

        window._navigate_to("setup")
        self.assertIs(window.workspace_stack.currentWidget(), window.overview_scroll)
        window._navigate_history(-1)

        self.assertIs(window.workspace_stack.currentWidget(), wafer_page)
        self.assertEqual(window._active_route_key, "wafer_map")
        self.assertEqual(window.current_view_label.text(), "Wafer Map")

    def test_wafer_selector_expands_inline_then_opens_the_selected_workspace_page(self):
        window = PumaMainWindow()
        window.open_wafer_menu()
        window.wafer_drawer_animation.setCurrentTime(
            window.wafer_drawer_animation.duration()
        )
        QApplication.processEvents()
        self.assertTrue(window._wafer_drawer_open)
        self.assertFalse(window.wafer_drawer.isWindow())
        self.assertIs(window.wafer_drawer.parent(), window.centralWidget())
        self.assertEqual(window.wafer_drawer.maximumWidth(), window.left_navigation.maximumWidth())
        self.assertEqual(window.wafer_drawer.minimumWidth(), window.left_navigation.maximumWidth())
        self.assertEqual(
            window.wafer_drawer_buttons["alignment"].height(),
            window.left_nav_buttons["wafer"].height(),
        )
        self.assertEqual(window.wafer_drawer_buttons["wafer_properties"].text(), "Wafer\nProperties")
        self.assertEqual(window.wafer_drawer_buttons["alignment"].text(), "Alignment")
        self.assertTrue(window.wafer_button.isChecked())

        window.wafer_drawer_buttons["wafer_map"].click()
        window.wafer_drawer_animation.setCurrentTime(
            window.wafer_drawer_animation.duration()
        )
        QApplication.processEvents()
        self.assertIn("wafer_map", window.workspace_pages)
        self.assertIs(
            window.workspace_stack.currentWidget(),
            window.workspace_pages["wafer_map"],
        )
        self.assertEqual(window._active_route_key, "wafer_map")
        self.assertFalse(window.context_navigation.isHidden())
        self.assertFalse(window._wafer_drawer_open)
        self.assertTrue(window.wafer_drawer.isHidden())

    def test_recipe_overview_test_headings_open_specific_modules(self):
        window = PumaMainWindow()
        window.current_recipe["wafer_map"] = {"die_pattern_defined": True}
        window.wafer_runtime_state["wafer_loaded"] = True
        window.wafer_runtime_state["wafer_aligned"] = True
        with patch.object(window, "open_tests_setup") as open_tests:
            window.overview_action_labels["Fourier Filter"].activate()
            open_tests.assert_called_once_with(
                initial_module="fourier_filter", initial_test_index=0
            )
        with patch.object(window, "open_tests_setup") as open_tests:
            window.overview_action_labels["Care Areas"].activate()
            open_tests.assert_called_once_with(
                initial_module="care_areas", initial_test_index=0
            )

    def test_recipe_overview_tracks_all_defined_tests_and_selected_test(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        first = default_test(1)
        second = default_test(2)
        second["name"] = "Edge Scan"
        second["inspection_optics"]["pixel_size"] = "sL990"
        recipe["wafer_map"] = {"die_pattern_defined": True}
        recipe["tests"] = [first, second]
        window.selected_test_index = 1
        window.wafer_runtime_state["wafer_loaded"] = True
        window.wafer_runtime_state["wafer_aligned"] = True
        window._set_current_recipe(recipe)

        self.assertEqual(len(window.test_overview_contexts), 2)
        self.assertIn("Test 1", window.recipe_overview_sections)
        self.assertIn("Test 2", window.recipe_overview_sections)
        self.assertFalse(window.recipe_overview_sections["Test 1"].expanded)
        self.assertTrue(window.recipe_overview_sections["Test 2"].expanded)
        self.assertEqual(
            window._test_overview_values("Test Properties", "Test Name", 1)[0].text(),
            "Edge Scan",
        )
        self.assertEqual(
            window._test_overview_values(
                "Inspection Optics", "Magnification\n(Pixel Size)", 1
            )[0].text(),
            "sL990",
        )
        with patch.object(window, "open_tests_setup") as open_tests:
            window.overview_action_labels[("Care Areas", 1)].activate()
            open_tests.assert_called_once_with(
                initial_module="care_areas", initial_test_index=1
            )

    def test_overview_expands_only_the_selected_test_and_shows_saved_pilo_images(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        first = default_test(1)
        second = default_test(2)
        first["light_training"]["algorithm"] = "Puma Illumination Level Optimization"
        first["light_training"]["noise_box_group"] = "Full Die"
        second["light_training"]["algorithm"] = "Legacy Light Training"
        second["light_training"]["noise_box_group"] = "Full Die"
        recipe["tests"] = [first, second]
        recipe["dirty"] = True
        window.selected_test_index = 1
        window._set_current_recipe(recipe)
        window._show_setup_view()

        self.assertFalse(window.recipe_overview_sections["Test 1"].expanded)
        self.assertTrue(window.recipe_overview_sections["Test 2"].expanded)
        self.assertFalse(window.test_overview_contexts[0]["noise_box_preview"].isVisible())

        window.current_recipe["dirty"] = False
        window._apply_test_to_overview(window.current_recipe["tests"][0], 0)
        window._apply_test_to_overview(window.current_recipe["tests"][1], 1)
        self.assertFalse(window.test_overview_contexts[0]["noise_box_preview"].isHidden())
        self.assertTrue(window.test_overview_contexts[1]["noise_box_preview"].isHidden())

        with patch.object(window, "open_tests_setup") as open_tests:
            window.overview_action_labels[("Test Properties", 0)].activate()
            window.overview_action_labels[("Inspection Optics", 1)].activate()
            window.overview_action_labels[("Collection Optics", 0)].activate()
        self.assertEqual(
            open_tests.call_args_list[0].kwargs["initial_test_index"], 0
        )
        self.assertIsNone(open_tests.call_args_list[0].kwargs["initial_module"])
        self.assertEqual(
            open_tests.call_args_list[1].kwargs,
            {"initial_module": None, "initial_test_index": 1},
        )
        self.assertEqual(
            open_tests.call_args_list[2].kwargs,
            {"initial_module": None, "initial_test_index": 0},
        )

    def test_recipe_overview_displays_wafer_post_processing_summary(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        recipe["wpp_valid"] = True
        recipe["wafer_post_processing"] = {
            "template_name": "Production",
            "operations": [
                {"name": "Clustering", "enabled": True},
                {"name": "Sampling", "enabled": False},
                {"name": "Repeater Analysis", "enabled": True},
            ],
        }
        window._set_current_recipe(recipe)

        self.assertIn("Wafer Post Processing", window.recipe_overview_sections)
        self.assertEqual(window.wpp_overview_labels["Processing Status"].text(), "Valid")
        self.assertEqual(window.wpp_overview_labels["Template"].text(), "Production")
        self.assertEqual(window.wpp_overview_labels["Enabled Operations"].text(), "2")
        self.assertEqual(
            window.wpp_overview_labels["Execution Order"].text(),
            "Clustering -> Repeater Analysis",
        )

    def test_tests_overview_module_dispatches_to_requested_editor(self):
        dialog = TestsSetupDialog([default_test(1)])
        dialog.initial_module = "sample_plan"
        with patch.object(dialog, "_sample_plan") as open_sample_plan:
            dialog._open_initial_module()
        open_sample_plan.assert_called_once_with()
        self.assertIsNone(dialog.initial_module)

    def test_fourier_training_overview_and_tests_share_one_inline_editor(self):
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        recipe = window.recipe_store.new_recipe()
        recipe["alignment"] = {"sites_defined": True}
        recipe["wafer_map"] = dict(die_pattern_defined=True, die_pitch_width=5100, die_pitch_height=16600)
        recipe["tests"] = [default_test(1), default_test(2)]
        window._set_current_recipe(recipe)
        window.wafer_runtime_state.update(wafer_loaded=True, wafer_aligned=True)
        window.resize(1180, 760)
        window.show()
        window._navigate_to("setup")
        with patch.object(QDialog, "exec", side_effect=AssertionError("Unexpected modal dialog")):
            window.overview_action_labels[("Fourier Filter", 1)].activate()
            QApplication.processEvents()
            page = window.workspace_pages["tests"]
            editor = page.fourier_page
            self.assertIs(editor.window(), window)
            self.assertFalse(page.matrix.isVisible())
            self.assertFalse(window.copy_test_action.isEnabled())
            self.assertEqual(window.current_view_label.text(), "Fourier Filter Training")
            self.assertEqual(page.current_test, 1)
            editor.sample_button.click()
            self.assertIs(editor.sample_plan_page.window(), window)
            window.back_button.click()
            self.assertIsNone(editor.sample_plan_page)
            self.assertIs(page.fourier_page, editor)
            window.back_button.click()
            self.assertIsNone(page.fourier_page)
            self.assertTrue(page.matrix.isVisible())
            self.assertTrue(window.copy_test_action.isEnabled())
            self.assertEqual(window.current_view_label.text(), "Tests")

            before = deepcopy(page.tests)
            page.module_buttons["Fourier Filter\nTraining"].click()
            editor = page.fourier_page
            self.assertIs(editor.window(), window)
            editor.box_button.click()
            editor.mark_button.click()
            editor.stage_axes[0].setValue(editor.stage_axes[0].value() + 85)
            editor.stage_axes[1].setValue(editor.stage_axes[1].value() + 390)
            editor.mark_button.click()
            self.assertTrue(editor.box_table.isEnabled())
            editor.box_table.item(0, 4).setCheckState(Qt.Unchecked)
            editor.train_button.click()
            progress = editor.training_progress
            self.assertIs(progress.window(), window)
            progress.pause_button.click()
            value = progress.progress.value()
            progress._advance()
            self.assertEqual(progress.progress.value(), value)
            progress.reject()
            self.assertIsNone(editor.training_progress)
            self.assertFalse(editor.state["trained"])
            self.assertEqual(page.tests, before)
            editor.train_button.click()
            progress = editor.training_progress
            progress.progress.setValue(99)
            progress._advance()
            self.assertTrue(editor.finish_button.isEnabled())
            editor.finish_button.click()
            editor.end_button.click()
            self.assertEqual(page.pages.count(), 1)
            self.assertEqual(page.current_test, 1)
            self.assertEqual(page.tests[0], before[0])
            self.assertTrue(page.tests[1]["fourier_trained"])
            self.assertEqual(page.tests[1]["fourier"]["boxes"][0]["channels"], [1, 2])
            self.assertFalse(page.channel_table.cellWidget(5, 3).isEnabled())

    def test_sample_plan_is_embedded_and_returns_to_selected_test(self):
        page = TestsSetupDialog([default_test(1), default_test(2)], initial_test_index=1)
        page.show()
        self.addCleanup(page.deleteLater)
        original = deepcopy(page.tests)
        for action in ("Cancel", "Escape", "Finish"):
            page.module_buttons["Sample Plan"].click()
            QApplication.processEvents()
            editor = page.sample_plan_page
            self.assertIsInstance(editor, SamplePlanDialog)
            self.assertIs(editor.window(), page)
            self.assertFalse(editor.isWindow())
            self.assertTrue(editor.isVisible())
            self.assertFalse(page.matrix.isVisible())
            self.assertIsNone(QApplication.activeModalWidget())
            editor.inspection_type_buttons["Partial Die"].click()
            editor.partial_boundary.setValue(5100)
            if action == "Escape":
                QTest.keyClick(editor.partial_boundary, Qt.Key_Escape)
            else:
                next(b for b in editor.findChildren(QPushButton) if b.text() == action).click()
            self.assertIsNone(page.sample_plan_page)
            self.assertTrue(page.matrix.isVisible())
            self.assertEqual(page.current_test, 1)
            self.assertEqual(page.pages.count(), 1)
            if action != "Finish":
                self.assertFalse(page.changed)
                self.assertEqual(page.tests, original)
        self.assertTrue(page.changed)
        self.assertEqual(page.tests[0]["sample_plan"], original[0]["sample_plan"])
        self.assertEqual(page.tests[1]["sample_plan"]["partial_die_edge_exclusion_um"], 5100)

    def test_sample_plan_overview_links_share_the_tests_workspace(self):
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        recipe = window.recipe_store.new_recipe()
        recipe["alignment"] = {"sites_defined": True}
        recipe["wafer_map"] = {"die_pattern_defined": True, "die_pitch_width": 30000, "die_pitch_height": 37500}
        recipe["tests"] = [default_test(1), default_test(2)]
        window._set_current_recipe(recipe)
        window.resize(1180, 760)
        window.show()
        window._navigate_to("setup")
        window.overview_action_labels[("Sample Plan", 1)].activate()
        QApplication.processEvents()
        page = window.workspace_pages["tests"]
        editor = page.sample_plan_page
        self.assertIs(editor.window(), window)
        self.assertIs(window.workspace_stack.currentWidget(), page)
        self.assertEqual(page.current_test, 1)
        self.assertFalse(window.copy_test_action.isEnabled())
        self.assertEqual(window.current_view_label.text(), "Sample Plan")
        self.assertEqual(editor.grid.columns, 10)
        editor.inspection_type_buttons["Partial Die"].click()
        editor._finish()
        self.assertTrue(window.copy_test_action.isEnabled())
        self.assertEqual(window.current_view_label.text(), "Tests")
        window._navigate_to("setup")
        window.test_overview_contexts[0]["sample_plan_preview"].zoom_callback()
        self.assertIs(window.workspace_stack.currentWidget(), page)
        self.assertEqual(page.current_test, 0)
        self.assertIs(page.sample_plan_page.window(), window)
        window.parent_breadcrumb.click()
        self.assertIsNone(page.sample_plan_page)
        page.module_buttons["Sample Plan"].click()
        window.back_button.click()
        self.assertTrue(page.matrix.isVisible())
        page._finish()
        self.assertEqual(window.current_recipe["tests"][1]["sample_plan"]["inspection_type"], "Partial Die")
        self.assertEqual(window.current_recipe["tests"][0]["sample_plan"]["inspection_type"], "Full Die")

    def test_sample_plan_copy_paste_and_manual_shortcuts(self):
        first = default_test(1)
        second = default_test(2)
        first["coverage"] = 25
        first["sample_plan"]["coverage"] = 25.0
        first["sample_plan"]["overrides"]["0,0"] = "Secondary Threshold"
        first["sample_plan"]["vi_sample_plan"] = {"coverage": 25}
        first["sample_plan"]["selected_count"] = 999
        second["sample_plan"]["vi_sample_plan"] = {"coverage": 12}
        second["focus_offset"] = 1.25
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        recipe = window.recipe_store.new_recipe()
        recipe["tests"] = [first, second]
        recipe["alignment"] = {"sites_defined": True}
        recipe["wafer_map"] = {"die_pattern_defined": True, "die_pitch_width": 30000, "die_pitch_height": 37500}
        recipe["master_sample_plan"] = {"coverage": 75}
        window._set_current_recipe(recipe)
        window.resize(1180, 760)
        window.show()
        dialog = window._navigate_to("tests")
        window.activateWindow()
        QApplication.processEvents()
        matrix = dialog.matrix
        header = matrix.horizontalHeader()

        def select_heading(section):
            point = QPointF(header.sectionViewportPosition(section) + header.sectionSize(section) / 2,
                            header.height() / 2).toPoint()
            QTest.mouseClick(header.viewport(), Qt.LeftButton, Qt.NoModifier, point)
            self.assertEqual(header.selected_section, section)
            self.assertEqual(dialog.current_test, section - 1)

        select_heading(1)
        self.assertEqual(window.copy_sample_plan_action.shortcut().toString(), "Ctrl+Shift+C")
        self.assertEqual(window.paste_sample_plan_action.shortcut().toString(), "Ctrl+Shift+V")
        self.assertFalse(window.paste_sample_plan_action.isEnabled())
        original = deepcopy(dialog.tests[0])
        target = deepcopy(dialog.tests[1])
        window.copy_sample_plan_action.trigger()
        select_heading(2)
        self.assertTrue(window.paste_sample_plan_action.isEnabled())
        window.paste_sample_plan_action.trigger()
        self.assertEqual(dialog.tests[0], original)
        pasted = dialog.tests[1]["sample_plan"]
        self.assertEqual(pasted["coverage"], 25)
        self.assertEqual(pasted["overrides"], original["sample_plan"]["overrides"])
        self.assertEqual(pasted["vi_sample_plan"], {"coverage": 12})
        self.assertEqual(dialog.master_sample_plan, {"coverage": 75})
        self.assertEqual(dialog.tests[1], dict(target, sample_plan=pasted, coverage=25, status="Incomplete"))
        rows = {key: row for row, (_, key, _) in enumerate(dialog.PARAMETER_ROWS)}
        coverage = matrix.cellWidget(rows["coverage"], 2)
        self.assertEqual(coverage.currentText(), "25")
        self.assertNotEqual(pasted["selected_count"], 999)
        self.assertEqual(matrix.cellWidget(rows["die_count"], 2).text(), str(pasted["selected_count"]))
        self.assertEqual(header.selected_section, 2)

        coverage.setCurrentText("50")
        modifiers = Qt.ControlModifier | Qt.ShiftModifier
        QTest.keyClick(matrix, Qt.Key_C, modifiers)
        coverage.setCurrentText("12")
        select_heading(1)
        QTest.keyClick(matrix, Qt.Key_V, modifiers)
        self.assertEqual(dialog.tests[0]["sample_plan"]["coverage"], 50)
        self.assertEqual(dialog.tests[1]["sample_plan"]["coverage"], 12)
        self.assertEqual(dialog.tests[0]["sample_plan"]["vi_sample_plan"], {"coverage": 25})
        self.assertEqual(header.selected_section, 1)
        dialog.module_buttons["Sample Plan"].click()
        self.assertFalse(window.copy_sample_plan_action.isEnabled())
        self.assertFalse(window.paste_sample_plan_action.isEnabled())
        dialog.sample_plan_page.reject()
        self.assertTrue(window.paste_sample_plan_action.isEnabled())

    def test_sensitivity_region_navigation_and_copy_paste(self):
        dialog = SensitivityDialog(region_names=["Array", "Logic"])
        self.assertEqual(dialog.tabs.tabText(0), "Define Segmentation")
        self.assertEqual(dialog.tabs.tabText(1), "Algorithm Parameters")
        dialog.region_selector.setCurrentText("Array")
        dialog.state["regions"]["Array"]["enable_remap"] = True
        dialog.segmentation_state["regions"]["Array"]["channels"][0].update(
            {
                "type": "Projection Based Segmentation",
                "breaks": [{"axis": "X", "position": 0.4, "group": 1}],
            }
        )
        dialog._copy_region()
        dialog.region_selector.setCurrentText("Logic")
        dialog._paste_region()
        self.assertTrue(dialog.state["regions"]["Logic"]["enable_remap"])
        self.assertEqual(
            dialog.segmentation_state["regions"]["Logic"]["channels"][0]["type"],
            "Projection Based Segmentation",
        )
        self.assertEqual(dialog.region_selector.currentText(), "Logic")
        dialog._step_region(-1)
        self.assertEqual(dialog.region_selector.currentText(), "Array")

    def test_sensitivity_exposes_manual_algorithm_groups_and_segment_parameters(self):
        dialog = SensitivityDialog(region_names=["Array"])
        expected = {
            "HLAT",
            "FAST",
            "AutoSens",
            "ArrayMode",
            "Wafer Scale Profile",
            "CF2",
            "CF3",
            "GAP Max Threshold",
            "GAP Local Noise Filter",
        }
        self.assertTrue(expected.issubset(dialog.algorithm_checks))
        self.assertTrue(dialog.algorithm_checks["HLAT"].isChecked())
        dialog.tabs.setCurrentIndex(1)
        dialog.algorithm.setCurrentText("HLAT")
        dialog.channel.setCurrentIndex(1)
        dialog.parameter_object.setCurrentText("Seg1")
        self.assertIn("Threshold", dialog.parameter_summary.text())
        dialog.table.item(0, 2).setText("72.5")
        self.assertEqual(
            dialog.state["regions"]["Array"]["algorithms"]["HLAT"]["segments"][1]["Seg1"]["Threshold"],
            72.5,
        )
        dialog.algorithm.setCurrentText("AutoSens")
        self.assertIn("No editable numeric parameters", dialog.parameter_summary.text())

    def test_sensitivity_algorithm_matrix_and_sdi_sections_match_manual_surface(self):
        dialog = SensitivityDialog(region_names=["R1", "R2", "R3"])
        dialog.tabs.setCurrentIndex(1)
        self.assertEqual(dialog.algorithm_matrix.columnCount(), 11)
        self.assertIn("Channel 1 Seg0", dialog.algorithm_matrix.horizontalHeaderItem(2).text())
        dialog.algorithm_matrix.item(0, 2).setText("63.5")
        self.assertEqual(
            dialog.state["regions"]["R1"]["algorithms"]["HLAT"]["segments"][0]["Seg0"]["Threshold"],
            63.5,
        )
        self.assertEqual(set(dialog.sdi_tables), {"primary", "secondary"})
        primary = dialog.sdi_tables["primary"]
        primary.item(0, 1).setText("175")
        primary.item(1, 1).setCheckState(Qt.Checked)
        dialog.sdi_run_checks["primary"][0].setChecked(True)
        self.assertEqual(
            dialog.state["single_die_inspection"]["primary"]["channels"][0]["segments"][0]["threshold"],
            175.0,
        )
        self.assertTrue(dialog.state["single_die_inspection"]["primary"]["run_sdi"])

    def test_sensitivity_region_buttons_and_process_filter_gate(self):
        dialog = SensitivityDialog(region_names=["R1", "R2"])
        dialog.tabs.setCurrentIndex(1)
        self.assertTrue(dialog.region_buttons["R1"].isChecked())
        dialog.region_buttons["R2"].click()
        self.assertEqual(dialog.region_selector.currentText(), "R2")
        dialog.all_regions_button.click()
        self.assertFalse(dialog.global_parameters_panel.isHidden())
        self.assertTrue(all(not control.isEnabled() for control in dialog.filter_controls.values()))
        dialog.process_filter.setChecked(True)
        self.assertTrue(all(control.isEnabled() for control in dialog.filter_controls.values()))

    def test_sensitivity_define_segmentation_controls_round_trip(self):
        dialog = SensitivityDialog(region_names=["Array"])
        dialog.segmentation_table.selectRow(0)
        dialog.segmentation_table.cellWidget(0, 0).setChecked(True)
        self.assertEqual(
            dialog.segmentation_state["regions"]["Array"]["channels"][0]["type"],
            "Median Based Segmentation",
        )
        dialog._insert_segmentation_break("X")
        channel = dialog.segmentation_state["regions"]["Array"]["channels"][0]
        self.assertEqual(channel["breaks"][0]["axis"], "Histogram")
        dialog.segmentation_table.cellWidget(0, 6).setValue(0.61)
        self.assertAlmostEqual(channel["breaks"][0]["position"], 0.61)
        dialog._finish()
        self.assertTrue(dialog.result_segmentation_state["valid"])

    def test_sensitivity_can_upgrade_feature_vector_version(self):
        dialog = SensitivityDialog(feature_vector_version="2.0")
        self.assertTrue(dialog.upgrade_fx.isEnabled())
        dialog._upgrade_fx_version()
        self.assertEqual(dialog.feature_vector_version, "3.0A")
        self.assertFalse(dialog.upgrade_fx.isEnabled())
        dialog._finish()
        self.assertEqual(dialog.result_feature_vector_version, "3.0A")

    def test_run_status_displays_ido_test_information(self):
        recipe = {"inspection": "iDO Run", "tests": [{
            "name": "Test 1",
            "run_ido": True,
            "save_feature_vectors": True,
            "feature_vector_version": "3.0A",
        }]}
        dialog = RunStatusDialog(
            recipe,
            {"lot_id": "LOT-IDO", "wafer_id": "W1", "selected_tests": ["Test 1"]},
            auto_start=False,
        )
        self.assertGreaterEqual(dialog.test_information.height(), 90)
        self.assertEqual(dialog.test_information.item(0, 1).text(), "iDO Active")
        self.assertEqual(dialog.test_information.item(0, 2).text(), "3.0A")

    def test_overview_preview_images_are_clickable(self):
        callbacks = []
        care_area = CareAreasPreview(zoom_callback=lambda: callbacks.append("care"))
        sample_plan = SamplePlanPreview(zoom_callback=lambda: callbacks.append("sample"))
        for preview in (care_area, sample_plan):
            point = preview.rect().bottomRight()
            point.setX(point.x() - 12)
            point.setY(point.y() - 12)
            QTest.mouseClick(preview, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(callbacks, ["care", "sample"])

    def test_recipe_overview_uses_current_wafer_and_test_state(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        recipe["wafer_map"] = {
            "die_pattern_defined": True,
            "die_pitch_width": 4321.5,
            "die_pitch_height": 8765.4,
            "scribe_x": 88.2,
            "scribe_y": 91.3,
            "die_count": 612,
            "reticle_qualification": True,
            "reticle_width": 3,
            "reticle_height": 2,
            "inner_die_defined": True,
        }
        test = default_test(1)
        test["name"] = "Production Test"
        test["inspection_optics"]["pixel_size"] = "sL925"
        test["channels"][0]["use_fourier_filter"] = True
        test["care_areas"]["border"] = {"x": 3.25, "y": 4.5}
        test["sample_plan"]["inspection_type"] = "Partial Die"
        test["focus_offset"] = 1.25
        test["dbb_classifier"] = {"name": "DBB-Layer1"}
        test["light_training"]["dynamic_range"] = "Exposure Control"
        test["light_training"]["channels"] = [
            {"name": "1 (Left)", "light_level": 8.6, "edr": 15.5, "exposure": 0.92, "pilo_noise": 24.1},
            {"name": "2 (Right)", "light_level": 7.4, "edr": 16.3, "exposure": 1.03, "pilo_noise": 23.1},
            {"name": "3 (Center)", "light_level": 2.3, "edr": 17.1, "exposure": 1.14, "pilo_noise": 79.4},
        ]
        test["fourier"]["trained"] = True
        test["fourier"]["boxes"] = [
            {"channels": [1, 2]},
            {"channels": [2, 3]},
        ]
        fast = test["sensitivity"]["regions"]["Default"]["algorithms"]["FAST"]
        test["sensitivity"]["regions"]["Default"]["algorithms"]["HLAT"]["run"] = False
        fast["run"] = True
        fast["segment_run"][0]["Sensitivity"] = True
        fast["segment_run"][1]["Sensitivity"] = False
        fast["segment_run"][2]["Sensitivity"] = True
        test["sample_plan"]["overrides"] = {"0,0": "Do Not Inspect"}
        recipe["tests"] = [test]
        window._set_current_recipe(recipe)

        self.assertFalse(window.wafermap_image_acquired)
        self.assertFalse(window.wafermap_image_button.isEnabled())
        self.assertEqual(window.die_layout_labels["Die Width"].text(), "4321.500 um")
        self.assertEqual(window.die_layout_labels["Die Height"].text(), "8765.400 um")
        self.assertEqual(window.die_layout_labels["Street Size"].text(), "88.200 um x 91.300 um")
        self.assertEqual(window.die_layout_labels["Reticle Size"].text(), "3 x 2")
        self.assertEqual(
            window._test_overview_values("Test Properties", "Test Name")[0].text(),
            "Production Test",
        )
        self.assertEqual(
            window._test_overview_values("Inspection Optics", "Magnification\n(Pixel Size)")[0].text(),
            "sL925",
        )
        self.assertEqual(window._test_overview_values("Fourier Filter", "1 (Left)")[0].text(), "On")
        self.assertEqual(
            window._test_overview_values("Sensitivity", "Selected Algorithms")[0].text(),
            "FAST",
        )
        self.assertIn("3.25", window.care_area_border_label.text())
        self.assertIn("4.50", window.care_area_border_label.text())
        self.assertIn("Partial Die", window.sample_plan_overview_label.text())
        self.assertEqual(
            window.sample_plan_dies_label.text(),
            str(inspectable_die_count(test["sample_plan"], recipe["wafer_map"])),
        )
        self.assertEqual(
            window._test_overview_values("Inspection Optics", "Focus Offset")[0].text(),
            "1.250 um",
        )
        self.assertEqual(
            window._test_overview_values("Test Properties", "RBB Recipe")[0].text(),
            "DBB-Layer1",
        )
        self.assertEqual(window.test_overview_contexts[0]["collection"]["iris"][0].text(), "OPEN")
        light = window.test_overview_contexts[0]["light_level"]
        metrics = [light_channel_metrics(channel) for channel in test["light_training"]["channels"]]
        self.assertEqual(
            light["Light Levels"].text(),
            "    ".join(item["light_level"] for item in metrics),
        )
        self.assertEqual(
            light["Camera Gains"].text(),
            "    ".join(item["camera_gain"] for item in metrics),
        )
        self.assertEqual(
            light["PILO Noise Values"].text(),
            "    ".join(item["pilo_noise"] for item in metrics),
        )
        self.assertEqual(
            light["Exposures"].text(),
            "    ".join(item["exposure"] for item in metrics),
        )
        training = window._test_overview_values("Fourier Filter", "Training Results")
        for index in range(3):
            self.assertEqual(
                training[index].text(),
                fourier_channel_training_score(test["fourier"], index + 1),
            )
        algorithms = window._test_overview_values("Sensitivity", "Selected Algorithms")
        self.assertEqual(algorithms[0].text(), "FAST")
        self.assertEqual(algorithms[1].text(), "-")
        self.assertEqual(algorithms[2].text(), "FAST")

    def test_recipe_overview_status_icons_follow_component_validity(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        self.assertEqual(window.overview_status_dots["Load/Save Status"].status, "incomplete")
        self.assertEqual(window.overview_status_dots["Alignment"].status, "incomplete")
        self.assertEqual(window.overview_status_dots["Die Layout"].status, "incomplete")
        self.assertEqual(window.overview_status_dots["Wafer Map"].status, "incomplete")

        recipe.update({
            "status": "Valid",
            "dirty": False,
            "alignment": {"sites_defined": True, "status": "Nonoptimal"},
            "wafer_map": {"die_pattern_defined": True, "die_count": 500},
        })
        window._set_current_recipe(recipe)
        self.assertEqual(window.overview_status_dots["Load/Save Status"].status, "valid")
        self.assertEqual(window.overview_status_dots["Alignment"].status, "nonoptimal")
        self.assertEqual(window.overview_status_dots["Die Layout"].status, "valid")
        self.assertEqual(window.overview_status_dots["Wafer Map"].status, "valid")

        recipe["dirty"] = True
        recipe["alignment_failed"] = True
        recipe["wafer_map"]["die_corner_adjustment_required"] = True
        window._set_current_recipe(recipe)
        self.assertEqual(window.overview_status_dots["Load/Save Status"].status, "nonoptimal")
        self.assertEqual(window.overview_status_dots["Alignment"].status, "invalid")
        self.assertEqual(window.overview_status_dots["Die Layout"].status, "invalid")
        self.assertEqual(window.overview_status_dots["Wafer Map"].status, "invalid")

    def test_recipe_overview_uses_recipe_alignment_registration_and_rdf_data(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        recipe["alignment"] = {
            "sites_defined": True,
            "mode": "DF",
            "scores": {
                "180": {
                    "type": "DF",
                    "df_scores": "Align / X Reg / Y Reg",
                    "uniqueness": "81.2 / 90.0 / 92.1",
                    "sharpness": "10.2 / 9.8 / 10.0",
                    "features": "97 / 95 / 96",
                }
            },
        }
        recipe["registration_sites"] = [
            {"orientation": 180},
            {"orientation": "180 deg"},
            {"orientation": 90},
        ]
        recipe["dbb"] = {"rdf_file": "Device1.rdf"}
        window._set_current_recipe(recipe)

        self.assertEqual(window.alignment_angle_labels[180].text(), "Type DF at 180°")
        self.assertEqual(window.alignment_angle_labels[90].text(), "Type at 90°")
        self.assertEqual(window.alignment_overview_labels[(180, "Type")].text(), "DF")
        self.assertIn(
            "81.2", window.alignment_overview_labels[(180, "Uniqueness")].text()
        )
        self.assertEqual(window.alignment_overview_labels[(90, "Uniqueness")].text(), "-")
        self.assertEqual(window.registration_site_overview_labels[0].text(), "2 at 180°")
        self.assertEqual(window.registration_site_overview_labels[1].text(), "1 at 90°")
        self.assertEqual(window.design_file_labels["Selected RDF"].text(), "Device1.rdf")

    def test_recipe_overview_visibility_is_restored_from_preferences(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RecipeStore(Path(directory) / "recipes.json")
            store.update_preferences(
                {"visible_recipe_parameters": {"Recipe Name": False}}
            )
            with patch("puma_ui.main_window.RecipeStore", return_value=store):
                window = PumaMainWindow()

            self.assertFalse(window.visible_recipe_parameters["Recipe Name"])
            self.assertTrue(window.recipe_overview_rows["Recipe Name"].isHidden())

    def test_recipe_overview_headings_open_the_corresponding_views(self):
        window = PumaMainWindow()
        with patch.object(window, "open_wafer_properties") as open_wafer_properties:
            window.overview_action_labels["Wafer Properties"].activate()
        open_wafer_properties.assert_called_once_with()
        with patch.object(window, "show_recipe_history") as show_history:
            window.overview_action_labels["History Log"].activate()
        show_history.assert_called_once_with()

    def test_wafer_layout_links_require_a_loaded_and_aligned_wafer(self):
        window = PumaMainWindow()
        window.wafer_runtime_state["wafer_loaded"] = False
        window.wafer_runtime_state["wafer_aligned"] = False
        with patch.object(window, "open_alignment_menu") as open_alignment, \
                patch.object(window, "open_wafer_map") as open_map, \
                patch.object(window, "open_tests_setup") as open_tests, \
                patch.object(window, "open_registration_site_library") as open_sites:
            window.overview_action_labels["Alignment"].activate()
            window.overview_action_labels["Die Layout"].activate()
            window.overview_action_labels["Wafer Map"].activate()
            window.overview_action_labels["Fourier Filter"].activate()
            window.overview_action_labels["Light Level Sensitivity"].activate()
            window.overview_action_labels["Care Areas"].activate()
            window.overview_action_labels["Registration Sites"].activate()
        open_alignment.assert_not_called()
        open_map.assert_not_called()
        open_tests.assert_not_called()
        open_sites.assert_called_once_with()
        self.assertIn("Load and align", window.statusBar().currentMessage())

        window.wafer_runtime_state["wafer_loaded"] = True
        window.wafer_runtime_state["wafer_aligned"] = True
        window.current_recipe["wafer_map"] = {"die_pattern_defined": True}
        with patch.object(window, "open_alignment_menu") as open_alignment, \
                patch.object(window, "open_wafer_map") as open_map, \
                patch.object(window, "open_tests_setup") as open_tests:
            window.overview_action_labels["Alignment"].activate()
            window.overview_action_labels["Die Layout"].activate()
            window.overview_action_labels["Wafer Map"].activate()
            window.overview_action_labels["Fourier Filter"].activate()
            window.overview_action_labels["Care Areas"].activate()
        open_alignment.assert_called_once_with()
        self.assertEqual(open_map.call_count, 2)
        self.assertEqual(open_tests.call_count, 2)

    def test_inspection_properties_dialog_returns_identity_fields(self):
        dialog = InspectionPropertiesDialog({
            "inspection": "Original",
            "device": "Device1",
            "step": "Layer1",
            "recipe_type": "Normal",
            "approval": "Engineering",
        })
        dialog.name_edit.setText("Updated")
        dialog.device_edit.setText("Device2")
        dialog.step_edit.setText("Metal")
        dialog.approval_combo.setCurrentText("Production")
        dialog._accept()

        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.result_values["inspection"], "Updated")
        self.assertEqual(dialog.result_values["device"], "Device2")
        self.assertEqual(dialog.result_values["step"], "Metal")
        self.assertEqual(dialog.result_values["approval"], "Production")

    def test_save_dialog_exposes_recipe_state_details_only_when_needed(self):
        valid = SaveInspectionDialog({"inspection": "ValidRecipe", "status": "Valid"})
        self.assertFalse(hasattr(valid, "wafer_panel"))
        self.assertFalse(valid.more_button.isEnabled())
        self.assertIn("valid", valid.state_label.text().lower())

        warned = SaveInspectionDialog({
            "inspection": "WarnedRecipe",
            "status": "Valid",
            "state_details": ["Pixel Size has changed since last light training"],
        })
        self.assertFalse(warned.more_button.isEnabled())

        incomplete = SaveInspectionDialog({
            "inspection": "IncompleteRecipe",
            "status": "Incomplete",
            "state": "Alignment sites are missing.",
        })
        self.assertTrue(incomplete.more_button.isEnabled())
        self.assertIn("Alignment sites are missing", incomplete.state_label.text())
        incomplete._show_status_details()
        self.assertIn("Alignment sites are missing", incomplete.status_dialog.detail_text)

    def test_save_dialog_filters_recipe_type_and_blocks_reserved_names(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json", default_recipes=[])
            store.save_recipe({
                "inspection": "NormalRecipe", "device": "Device-A", "step": "Layer-1",
                "status": "Valid", "recipe_type": "Normal",
            })
            store.save_recipe({
                "inspection": "FemRecipe", "device": "Device-A", "step": "Layer-1",
                "status": "Incomplete", "recipe_type": "FEM",
            })
            dialog = SaveInspectionDialog(
                {"inspection": "NormalRecipe", "device": "Device-A", "step": "Layer-1", "status": "Valid"},
                recipe_store=store,
            )
            self.assertFalse(hasattr(dialog, "wafer_panel"))
            self.assertEqual(dialog.filter_combo.currentText(), "All Recipes")
            self.assertEqual(dialog.recipe_table.rowCount(), 2)
            self.assertEqual(
                [dialog.filter_combo.itemText(i) for i in range(dialog.filter_combo.count())],
                ["All Recipes", "Normal", "FEM", "PWQ"],
            )
            dialog.filter_combo.setCurrentText("FEM")
            self.assertEqual(dialog.recipe_table.rowCount(), 1)
            self.assertEqual(dialog.recipe_table.item(0, 0).text(), "FemRecipe")
            self.assertIn("180", dialog.footer_label.text())
            dialog.production_radio.setChecked(True)
            dialog.name_edit.setText("_HiddenDefault")
            with patch("puma_ui.modules.recipe_lifecycle.dialogs.QMessageBox.warning") as warning:
                dialog._accept()
            self.assertIsNone(dialog.recipe_values)
            self.assertIn("underscore", warning.call_args.args[2])
            dialog.name_edit.setText("A" * 81)
            with patch("puma_ui.modules.recipe_lifecycle.dialogs.QMessageBox.warning") as warning:
                dialog._accept()
            self.assertIn("80", warning.call_args.args[2])
            store.update_preferences({"config_xml": {"ENABLE_EXTENDED_NAMES": "1"}})
            limited = SaveInspectionDialog(
                {"inspection": "Short", "device": "Device-A", "step": "Layer-1"},
                recipe_store=store,
            )
            self.assertEqual(limited.recipe_name_limit, 32)
            saved_folder = Path(temp_dir) / "saved-recipe"
            saved_folder.mkdir()
            saved = {
                "id": "saved-id",
                "inspection": "FemRecipe",
                "device": "Device-A",
                "step": "Layer-1",
                "dirty": False,
                "path": str(saved_folder),
            }
            dirty = dict(saved, dirty=True)
            self.assertNotIn("Save Recipe", dialog.operation_names(saved))
            self.assertEqual(dialog.operation_names(dirty)[0], "Save Recipe")
            self.assertIn("Open in Explorer", dialog.operation_names(saved))
            self.assertIn("Delete", dialog.operation_names(saved))

    def test_overwrite_confirmation_uses_save_and_cancel(self):
        dialog = OverwriteConfirmationDialog()
        labels = [button.text() for button in dialog.findChildren(QPushButton)]
        self.assertEqual(labels, ["Save", "Cancel"])
        dialog.findChildren(QPushButton)[1].click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        again = OverwriteConfirmationDialog()
        again.findChildren(QPushButton)[0].click()
        self.assertEqual(again.result(), QDialog.Accepted)

    def test_save_as_overwrite_reuses_the_existing_recipe_id(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            existing = store.save_recipe({
                "inspection": "TargetRecipe",
                "device": "Device1",
                "step": "Layer1",
            })
            with patch("puma_ui.main_window.RecipeStore", return_value=store):
                window = PumaMainWindow()

            dialog = type("AcceptedSaveDialog", (), {
                "recipe_values": {
                    "inspection": "TargetRecipe",
                    "device": "Device1",
                    "step": "Layer1",
                    "status": "Valid",
                }
            })()
            window._apply_save_inspection(
                dialog,
                source=store.new_recipe(),
                save_copy=True,
                overwrite_recipe_id=existing["id"],
            )

            matches = [
                recipe for recipe in store.list_recipes()
                if recipe["inspection"] == "TargetRecipe"
            ]
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["id"], existing["id"])

    def test_recipe_history_exposes_print_action(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            store.save_recipe({"inspection": "HistoryRecipe"}, event="Save Inspection")
            dialog = RecipeHistoryDialog(store, "HistoryRecipe")
            print_buttons = [
                button for button in dialog.findChildren(QPushButton)
                if button.text() == "Print"
            ]
            self.assertEqual(len(print_buttons), 1)

    def test_wafer_map_state_round_trip_preserves_manual_setup(self):
        dialog = WaferMapSetupDialog()
        dialog._apply_die_values("die_pitch", 5000.0, 6000.0)
        dialog._apply_scribe_lines(99.5, 102.25)
        dialog._apply_edit_map(100, {(1, 2), (3, 4)}, (6, 7), False)
        dialog._apply_reticle_size(True, 3, 1, (8, 9))
        dialog._apply_adjust_die_corner("change", (10, 11))
        dialog.inner_die_defined = True
        dialog.inner_die_rows = 2
        dialog.inner_die_columns = 3
        state = dialog.result_state()

        restored = WaferMapSetupDialog(state=state)
        self.assertTrue(restored.die_pattern_defined)
        self.assertEqual(restored.die_value_mode, "die_pitch")
        self.assertEqual(restored.invalid_die, {(1, 2), (3, 4)})
        self.assertEqual(restored.reference_die, (8, 9))
        self.assertEqual(restored.adjust_die_corner_mode, "change")
        self.assertEqual(restored.adjusted_die_corner, (10, 11))
        self.assertTrue(restored.inner_die_defined)

    def test_edit_map_modified_clicks_zoom_and_stage_selection(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        dialog = EditMapDialog(pitch_width=5000, pitch_height=5000)
        canvas = dialog.canvas
        canvas.resize(840, 840)
        target = canvas.rect().center()
        target.setX(474)
        target.setY(449)
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ShiftModifier, target)
        self.assertAlmostEqual(stage_link.current_stage()[0], 20250)
        self.assertEqual(canvas.stage_die, (34, 32))
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.ControlModifier, target)
        self.assertAlmostEqual(stage_link.current_stage()[1], 10000)
        canvas._step_stage(1, 0)
        self.assertEqual(canvas.stage_die, (35, 32))
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ShiftModifier, target)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.ShiftModifier, canvas.rect().center())
        self.assertGreater(dialog.zoom.value(), 100)
        self.assertFalse(canvas.invalid_die)
        dialog._select_die_at_stage_position()
        self.assertEqual(canvas.invalid_die, {(35, 32)})
        dialog.zoom.setValue(100)
        self.assertEqual(canvas._wafer_geometry(), (20, 20, 800))

    def test_edit_map_physical_exclusion_and_disabled_boundary(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        self.addCleanup(stage_link.set_wafer_diameter_um, stage_link.wafer_diameter_um())
        page = WaferMapSetupDialog()
        page.set_wafer_context(diameter_mm=200)
        dialog = EditMapDialog(page, pitch_width=5000, pitch_height=10000)
        canvas = dialog.canvas
        self.assertEqual((canvas.columns, canvas.rows), (40, 20))
        dialog.edge_enabled.setChecked(True)
        dialog.apply_edge.click()
        self.assertEqual(canvas.edge_radius, 97000)
        dialog.edge_percent.setChecked(True)
        dialog.apply_edge.click()
        self.assertEqual(canvas.edge_radius, 98000)
        stage_link.publish(30000, 40000)
        dialog.edge_stage.setChecked(True)
        dialog.apply_edge.click()
        self.assertEqual(canvas.edge_radius, 50000)
        dialog._remove_outside_die()
        self.assertIn((29, 10), canvas.invalid_die)
        self.assertNotIn((28, 10), canvas.invalid_die)
        self.assertEqual(dialog.valid_die_count, canvas.valid_die_count())
        dialog.edge_enabled.setChecked(False)
        self.assertFalse(canvas.show_edge_boundary)
        self.assertEqual(canvas.edge_radius, 100000)
        dialog._add_inside_die()
        self.assertNotIn((29, 10), canvas.invalid_die)

    def test_edit_map_inside_workspace_cancel_and_escape_keep_map(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        window.show()
        self.addCleanup(window.hide)
        page = window.open_wafer_map()
        page._apply_die_values("wafer_map", 5000, 5000)
        initial = page.result_state()
        for action in ("Cancel", "Escape"):
            with patch.object(window, "open_image_display") as open_camera, patch.object(
                EditMapDialog, "exec", side_effect=AssertionError("Unexpected popup")
            ):
                page.menu_buttons["Edit Map"].click()
                open_camera.assert_not_called()
            editor = page.edit_map_page
            self.assertTrue(editor.isVisible())
            self.assertFalse(editor.isWindow())
            self.assertIs(editor.window(), window)
            self.assertTrue(page.wafer_canvas.isHidden())
            self.assertTrue(page.left_rail.isHidden())
            self.assertFalse(editor.undo_button.isEnabled())
            editor._apply_die_action((28, 28))
            self.assertEqual(page.result_state(), initial)
            if action == "Cancel":
                next(b for b in editor.findChildren(QPushButton) if b.text() == action).click()
            else:
                QTest.keyClick(editor.toggle_mode, Qt.Key_Escape)
            self.assertIsNone(page.edit_map_page)
            self.assertIs(window.workspace_stack.currentWidget(), page)
            self.assertTrue(page.wafer_canvas.isVisible())
            self.assertTrue(page.left_rail.isVisible())
            self.assertTrue(page.right_panel.isVisible())
            self.assertEqual(page.result_state(), initial)

    def test_edit_map_finish_preserves_grid_when_changing_origin(self):
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 5000, 5000)
        page.wafer_canvas.die_corner_stage = (100, 200)

        page.menu_buttons["Edit Map"].click()
        editor = page.edit_map_page
        editor._apply_die_action((28, 28))
        editor.origin_mode.setChecked(True)
        editor._apply_die_action((31, 32))
        next(b for b in editor.findChildren(QPushButton) if b.text() == "Finish").click()
        self.assertIsNone(page.edit_map_page)
        self.assertFalse(page.wafer_canvas.isHidden())
        self.assertEqual(page.origin_die, (31, 32))
        self.assertEqual(page.wafer_canvas.die_corner_stage, (5100, 10200))
        self.assertEqual(page.invalid_die, {(28, 28)})
        self.assertTrue(page.left_rail.isEnabled())

    def test_edit_map_rectangle_and_no_op_preserve_redo(self):
        dialog = EditMapDialog(pitch_width=5000, pitch_height=5000)
        canvas = dialog.canvas
        canvas.resize(640, 640)
        start, end = canvas.rect().center(), canvas.rect().center()
        start.setX(320)
        start.setY(320)
        end.setX(340)
        end.setY(340)
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(canvas.invalid_die, {(30, 30), (30, 31), (31, 30), (31, 31)})
        dialog._undo()
        dialog.add_mode.setChecked(True)
        dialog._apply_die_action((30, 30))
        dialog._redo()
        self.assertEqual(len(canvas.invalid_die), 4)

    def test_edit_map_toggle_and_origin_behaviors(self):
        dialog = EditMapDialog(valid_die_count=100)
        self.assertEqual(dialog.canvas.set_die_valid((10, 10), False), -1)
        self.assertIn((10, 10), dialog.canvas.invalid_die)
        self.assertEqual(dialog.canvas.set_die_valid((10, 10), True), 1)
        self.assertNotIn((10, 10), dialog.canvas.invalid_die)
        dialog.canvas.set_origin_die((12, 13))
        self.assertEqual(dialog.canvas.origin_die, (12, 13))

    def test_edit_map_undo_and_redo_restore_die_state(self):
        dialog = EditMapDialog(valid_die_count=100)
        dialog._apply_die_action((10, 10))
        self.assertIn((10, 10), dialog.canvas.invalid_die)
        self.assertEqual(dialog.valid_die_count, 99)
        self.assertTrue(dialog.undo_button.isEnabled())
        dialog._undo()
        self.assertNotIn((10, 10), dialog.canvas.invalid_die)
        self.assertEqual(dialog.valid_die_count, 100)
        self.assertTrue(dialog.redo_button.isEnabled())
        dialog._redo()
        self.assertIn((10, 10), dialog.canvas.invalid_die)
        self.assertEqual(dialog.valid_die_count, 99)

    def test_edit_map_partial_die_changes_edge_membership_and_count(self):
        dialog = EditMapDialog(
            valid_die_count=0,
            allow_partial_die=False,
            pitch_width=5000.0,
            pitch_height=5000.0,
        )
        full_die_count = dialog.canvas.valid_die_count()
        dialog.allow_partial.setChecked(True)
        self.assertGreater(dialog.valid_die_count, full_die_count)
        self.assertTrue(dialog.canvas.allow_partial_die)

    def test_add_inside_die_preserves_dies_outside_exclusion_boundary(self):
        dialog = EditMapDialog(
            valid_die_count=0,
            allow_partial_die=True,
            pitch_width=5000.0,
            pitch_height=5000.0,
        )
        canvas = dialog.canvas
        canvas.set_edge_boundary(True, 4)
        x, y, side = canvas._wafer_geometry()
        _grid_x, _grid_y, cell_w, cell_h = canvas._grid_geometry(x, y, side)
        exclusion_radius = side / 2 - 4 * min(cell_w, cell_h)
        edge_die = next(
            (col, row)
            for col in range(canvas.columns)
            for row in range(canvas.rows)
            if canvas._die_in_wafer(col, row, x, y, side)
            and not canvas._die_inside_radius(col, row, x, y, side, exclusion_radius)
        )
        center_die = (canvas.columns // 2, canvas.rows // 2)
        canvas.invalid_die.update({edge_die, center_die})
        restored = canvas.add_inside_die()
        self.assertEqual(restored, 1)
        self.assertIn(edge_die, canvas.invalid_die)
        self.assertNotIn(center_die, canvas.invalid_die)

    def test_wafer_map_exit_warns_when_scribe_lines_are_zero(self):
        dialog = WaferMapSetupDialog()
        dialog._apply_die_values("die_pitch", 5000.0, 6000.0)
        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.No,
        ) as warning:
            dialog._finish_setup()
        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.Accepted)

        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.Yes,
        ):
            dialog._finish_setup()
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_wafer_map_actions_require_defined_die_pattern(self):
        dialog = WaferMapSetupDialog()
        self.assertTrue(dialog.menu_buttons["Die Values"].isEnabled())
        self.assertTrue(dialog.menu_buttons["Scribe Lines"].isEnabled())
        self.assertTrue(dialog.menu_buttons["Edit Map"].isEnabled())
        with patch("puma_ui.modules.wafer_map.dialog.QMessageBox.information") as information:
            dialog._open_scribe_lines()
            dialog._open_edit_map()
        self.assertEqual(information.call_count, 1)
        self.assertIsNone(dialog.edit_map_page)
        self.assertIn("Define Die Values", dialog.site_instruction.text())
        self.assertFalse(dialog.site_instruction.isHidden())
        dialog._apply_die_values("wafer_map", 5000.0, 6000.0)
        self.assertTrue(dialog.site_instruction.isHidden())
        self.assertTrue(dialog.menu_buttons["Scribe Lines"].isEnabled())
        self.assertTrue(dialog.menu_buttons["Edit Map"].isEnabled())

    def test_die_pitch_geometry_stays_consistent_across_map_edit_and_reticle(self):
        pitch_width = 5100.1
        pitch_height = 16600.2
        expected_grid = die_grid_dimensions(pitch_width, pitch_height)
        self.assertEqual(expected_grid, (59, 19))

        wafer_map = WaferMapSetupDialog()
        wafer_map._apply_die_values("die_pitch", pitch_width, pitch_height)
        self.assertEqual(wafer_map.origin_die, (29, 9))
        self.assertEqual(wafer_map.reference_die, (29, 9))

        edit_map = EditMapDialog(
            valid_die_count=wafer_map.die_count,
            origin_die=wafer_map.origin_die,
            pitch_width=pitch_width,
            pitch_height=pitch_height,
        )
        self.assertEqual((edit_map.canvas.columns, edit_map.canvas.rows), expected_grid)
        _x, _y, cell_width, cell_height = edit_map.canvas._grid_geometry(0, 0, 600)
        self.assertAlmostEqual(cell_width / cell_height, pitch_width / pitch_height)

        reticle = ReticleSizeDialog(
            reference_die=wafer_map.reference_die,
            origin_die=wafer_map.origin_die,
            pitch_width=pitch_width,
            pitch_height=pitch_height,
        )
        self.assertEqual((reticle.canvas.columns, reticle.canvas.rows), expected_grid)
        self.assertEqual(reticle.reference_die_label.text(), "9, 29")

    def test_finishing_wafer_map_returns_to_recipe_overview(self):
        window = PumaMainWindow()
        window._navigate_to("wafer_map")
        page = window.workspace_pages["wafer_map"]
        page.accept()
        QApplication.processEvents()
        self.assertEqual(window._active_route_key, "setup")
        self.assertIs(window.workspace_stack.currentWidget(), window.overview_scroll)

    def test_corner_adjustment_uses_shared_stage_and_commits_only_after_confirmation(self):
        from puma_ui.modules import stage_link
        from puma_ui.modules.wafer_map.dialog import (
            AdjustDieCornerOptionsDialog, AdjustDieCornerNotificationDialog,
        )

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        test = {
            "name": "Test 1", "mode": "Random", "status": "Valid",
            "care_areas": {"groups": [{"areas": [[0.2, 0.3, 0.4, 0.5]]}]},
            "light_training": {"noise_box": [0.3, 0.4, 0.2, 0.1]},
        }
        layout = {
            "die_corner_adjustment_required": True, "die_pattern_defined": True,
            "die_pitch_width": 5000, "die_pitch_height": 10000, "origin_die": [30, 15],
            "die_corner_stage": [125, 250], "die_value_sites": [[125, 250], [5125, 10250]],
            "scribe_lines_defined": True, "scribe_x": 100, "scribe_y": 120,
        }
        window.current_recipe.update({"tests": [test], "wafer_map": layout, "alignment": {"sites_defined": True}})
        window._set_current_recipe(window.current_recipe)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask, patch.object(
            AdjustDieCornerOptionsDialog, "exec", return_value=QDialog.Accepted
        ):
            page = window.open_tests_setup()
        ask.assert_called_once()
        camera = window.image_display_window
        self.addCleanup(camera.hide)
        view = page.corner_page
        self.assertFalse(view.isWindow())
        self.assertFalse(view.finish_button.isEnabled())
        self.assertFalse(view.reference_image.pixmap().isNull())
        self.assertEqual(stage_link.current_stage(), (125, 250))
        camera.apply_stage(175.25, 190)
        view.mark_button.click()
        self.assertEqual(view.offset_um, (50.25, -60))
        before = deepcopy(window.current_recipe)
        with patch.object(AdjustDieCornerNotificationDialog, "exec", return_value=QDialog.Accepted), patch.object(
            QMessageBox, "question", return_value=QMessageBox.Cancel
        ):
            view.finish_button.click()
        self.assertIs(page.corner_page, view)
        self.assertEqual(window.current_recipe, before)
        self.assertIn("Light Box", view.adjustment_details)
        self.assertTrue(page.die_corner_adjustment_required)
        page.set_stage_position(175, 150)
        view.mark_button.click()
        page.set_stage_position(900, 1000)
        with patch.object(AdjustDieCornerNotificationDialog, "exec", return_value=QDialog.Accepted), patch.object(
            QMessageBox, "question", return_value=QMessageBox.Ok
        ):
            view.finish_button.click()
        self.assertIsNone(page.corner_page)
        updated = window.current_recipe
        saved = updated["wafer_map"]
        self.assertEqual(saved["die_corner_stage"], [175, 150])
        self.assertEqual(saved["die_corner_offset_um"], [50, -100])
        self.assertEqual(saved["die_value_sites"][1], [5175, 10150])
        self.assertFalse(saved["die_corner_adjustment_required"])
        self.assertFalse(updated["test_setup_valid"])
        self.assertFalse(window._run_setup_ready)
        area = updated["tests"][0]["care_areas"]["groups"][0]["areas"][0]
        box = updated["tests"][0]["light_training"]["noise_box"]
        for old, new in (([0.2, 0.3], area), ([0.3, 0.4], box)):
            self.assertAlmostEqual(125 + old[0]*5000, 175 + new[0]*5000)
            self.assertAlmostEqual(250 + old[1]*10000, 150 + new[1]*10000)
        restored = WaferMapSetupDialog(state=saved)
        self.assertEqual(restored.wafer_canvas.die_corner_stage, (175, 150))
        self.assertEqual(restored.die_corner_offset_um, (50, -100))

    def test_shift_corner_keeps_relative_geometry_and_changes_grid(self):
        from puma_ui.modules import stage_link
        from puma_ui.modules.wafer_map.dialog import (
            AdjustDieCornerOptionsDialog, AdjustDieCornerNotificationDialog,
        )
        from puma_ui.modules.wafer_map.geometry import adjusted_tests

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 5000, 10000)
        page.wafer_canvas.die_corner_stage = (100, 200)
        origin = page.origin_die
        test = {"status": "Valid", "light_training": {"noise_box": [0.2, 0.2, 0.1, 0.1]}}
        shifted, _ = adjusted_tests([test], [0], "shift", (50, 70), (5000, 10000))
        self.assertEqual(shifted[0]["light_training"], test["light_training"])
        self.assertEqual(test["status"], "Valid")

        def shift(options):
            options.shift_die_corner.setChecked(True)
            return QDialog.Accepted

        with patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes) as alert, patch.object(
            AdjustDieCornerOptionsDialog, "exec", shift
        ):
            page._open_adjust_die_corner()
        self.assertIn("40020041H", alert.call_args.args[1])
        view = page.corner_page
        view.canvas.move_pad._nudge(1, 0)
        self.assertGreater(page.stage_position[0], 100)
        page.set_stage_position(150, 270)
        view.mark_button.click()
        with patch.object(AdjustDieCornerNotificationDialog, "exec", return_value=QDialog.Accepted), patch.object(
            QMessageBox, "question", return_value=QMessageBox.Ok
        ):
            view.finish_button.click()
        self.assertEqual(page.wafer_canvas.die_corner_stage, (150, 270))
        self.assertEqual(page.origin_die, origin)

    def test_change_corner_requires_scribes_and_cancel_keeps_run_block(self):
        from puma_ui.modules import stage_link
        from puma_ui.modules.wafer_map.dialog import AdjustDieCornerOptionsDialog
        from puma_ui.modules.run_control import validate_run_setup

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 5000, 10000)
        page.die_corner_adjustment_required = True
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as alert, patch.object(
            AdjustDieCornerOptionsDialog, "exec", return_value=QDialog.Accepted
        ), patch.object(QMessageBox, "warning") as warning:
            page._finish_setup()
            self.assertIn("scribe lines", warning.call_args.args[2])
            self.assertIsNone(page.corner_page)
            self.assertEqual(alert.call_count, 1)
            page._apply_scribe_lines(100, 90)
            before = page.result_state()
            page._finish_setup()
        view = page.corner_page
        view.mark_button.click()
        view.cancel_button.click()
        self.assertEqual(page.result_state(), before)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            page._finish_setup()
        self.assertEqual(page.result(), QDialog.Accepted)
        errors = validate_run_setup({}, {"wafer_map": page.result_state()})
        self.assertTrue(any("Adjust Die Corner" in error for error in errors))

    def test_imported_geometry_requires_die_corner_adjustment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            source = {"inspection": "Source", "device": "D", "step": "S"}
            store.save_component_bundle(
                "layout",
                source,
                {"Wafer Layout": {"die_pitch_width": 5000.0}},
            )
            dialog = InsertComponentDialog(
                store,
                {"inspection": "Target", "device": "D", "step": "S"},
            )
            dialog.component_combos[0].setCurrentIndex(1)
            dialog._insert()
        self.assertTrue(
            dialog.result_recipe["wafer_map"]["die_corner_adjustment_required"]
        )
        self.assertEqual(dialog.result_recipe["status"], "Incomplete")

    def test_extract_components_lists_each_test_and_disables_invalid_components(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            recipe = store.new_recipe()
            recipe.update(
                {
                    "inspection": "Source",
                    "wafer_map": {"die_pattern_defined": True},
                    "alignment": {"sites_defined": False},
                    "tests": [default_test(1), default_test(2)],
                }
            )
            recipe["tests"][0]["status"] = "Valid"
            recipe["tests"][1]["status"] = "Incomplete"
            recipe["tests"][0]["care_areas"]["groups"].append({"name": "CA1"})
            dialog = ExtractComponentDialog(store, recipe)

        names = [box.text() for box in dialog.checks]
        self.assertIn("Test 2", names)
        self.assertIn("2-Sample Plan", names)
        alignment_row = names.index("Alignment")
        test_one_row = names.index("Test 1")
        test_two_row = names.index("Test 2")
        self.assertFalse(dialog.checks[alignment_row].isEnabled())
        self.assertTrue(dialog.checks[test_one_row].isEnabled())
        self.assertFalse(dialog.checks[test_two_row].isEnabled())
        self.assertEqual(dialog.filename_edit.maxLength(), 255)

    def test_extract_components_opens_for_saved_recipe_with_any_valid_component(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            recipe = store.new_recipe()
            recipe.update(
                {
                    "inspection": "Partial",
                    "status": "Incomplete",
                    "wafer_map": {"die_pattern_defined": True},
                    "dirty": False,
                }
            )
            recipe = store.save_recipe(recipe)
            with patch("puma_ui.main_window.RecipeStore", return_value=store):
                window = PumaMainWindow()
            window._set_current_recipe(recipe)
            with patch(
                "puma_ui.main_window.ExtractComponentDialog.exec",
                return_value=QDialog.Rejected,
            ) as execute:
                window.extract_components()
        execute.assert_called_once()

    def test_extract_components_prompts_to_save_dirty_recipe_then_continues(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            recipe = store.new_recipe()
            recipe.update(
                {
                    "inspection": "DirtySource",
                    "wafer_map": {"die_pattern_defined": True},
                    "dirty": True,
                }
            )
            with patch("puma_ui.main_window.RecipeStore", return_value=store):
                window = PumaMainWindow()
            window._set_current_recipe(recipe)

            def save_current():
                saved = store.save_recipe(window.current_recipe)
                window._set_current_recipe(saved)
                return True

            with patch(
                "puma_ui.main_window.QMessageBox.question",
                return_value=QMessageBox.Yes,
            ), patch.object(
                window,
                "save_inspection",
                side_effect=save_current,
            ) as save, patch(
                "puma_ui.main_window.ExtractComponentDialog.exec",
                return_value=QDialog.Rejected,
            ) as execute:
                window.extract_components()

        save.assert_called_once()
        execute.assert_called_once()

    def test_extract_component_filename_lists_existing_files_and_is_editable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            recipe = store.new_recipe()
            recipe.update(
                {
                    "inspection": "Source",
                    "wafer_map": {"die_pattern_defined": True},
                }
            )
            store.save_component_bundle(
                "ExistingComponentFile",
                recipe,
                {"Wafer Layout": recipe["wafer_map"]},
            )
            dialog = ExtractComponentDialog(store, recipe)

        self.assertTrue(dialog.filename_combo.isEditable())
        self.assertIn(
            "ExistingComponentFile",
            [dialog.filename_combo.itemText(index) for index in range(dialog.filename_combo.count())],
        )
        self.assertEqual(dialog.filename_edit.text(), "Source")
        self.assertEqual(dialog.filename_edit.maxLength(), 255)

    def test_insert_components_add_test_creates_rows_and_applies_selected_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            source = {"inspection": "Source", "device": "D", "step": "S"}
            store.save_component_bundle(
                "test-components",
                source,
                {
                    "Test 2": {"name": "Imported Test", "status": "Valid"},
                    "2-Care Area": {"groups": [{"name": "Imported CA"}]},
                },
            )
            dialog = InsertComponentDialog(
                store,
                {"inspection": "Target", "device": "D", "step": "S", "tests": []},
            )
            dialog._add_test()
            dialog._add_test()
            names = [dialog.table.item(row, 0).text() for row in range(dialog.table.rowCount())]
            self.assertIn("Test 2", names)
            self.assertIn("2-Care Area", names)
            for component_name in ("Test 2", "2-Care Area"):
                row = names.index(component_name)
                dialog.component_combos[row].setCurrentIndex(1)
            dialog._insert()
            self.assertNotEqual(dialog.result(), QDialog.Accepted)
            dialog._close()

        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.result_recipe["tests"][1]["name"], "Imported Test")
        self.assertEqual(
            dialog.result_recipe["tests"][1]["care_areas"]["groups"][0]["name"],
            "Imported CA",
        )

    def test_derivative_recipe_cannot_run_before_reference_reselection(self):
        window = PumaMainWindow()
        source = window.recipe_store.new_recipe()
        source.update(
            {
                "status": "Valid",
                "alignment": {"sites_defined": True, "status": "Valid"},
                "wafer_map": {"die_pattern_defined": True},
                "tests": [default_test(1)],
                "test_setup_valid": True,
            }
        )
        source["tests"][0]["status"] = "Valid"
        derivative = window.recipe_store.duplicate_recipe(
            source, "Derivative", derivative=True
        )
        window._set_current_recipe(derivative)

        self.assertTrue(window.setup_run_button.isEnabled())
        self.assertFalse(window._run_setup_ready)
        self.assertEqual(window.overview_status_dots["Alignment"].status, "incomplete")

    def test_reticle_inline_definition_validation_and_finish(self):
        page = WaferMapSetupDialog()
        self.addCleanup(page.deleteLater)
        page._apply_die_values("wafer_map", 15000, 30000)
        page.show()
        self.addCleanup(page.hide)
        page.menu_buttons["Reticle Size"].click()
        editor = page.reticle_page
        self.assertIs(editor.window(), page)
        self.assertFalse(editor.reticle_width.isEnabled())
        self.assertFalse(editor.reticle_height.isEnabled())
        self.assertEqual((editor.reticle_width.value(), editor.reticle_height.value()), (1, 1))
        QTest.mouseClick(editor.canvas, Qt.LeftButton)
        self.assertFalse(editor.reference_selected)
        editor.reticle_qualification.click()
        for field, value, limit in ((editor.reticle_width, "21", 20), (editor.reticle_height, "11", 10),
                                    (editor.reticle_width, "2.5", 20), (editor.reticle_height, "0", 10)):
            field.setText(value)
            with patch.object(QMessageBox, "warning") as warning:
                editor.finish_button.click()
            self.assertIn(f"1 to {limit}", warning.call_args.args[2])
            self.assertIs(page.reticle_page, editor)
            field.setText("1")
        editor.reticle_width.setText("3")
        editor.reticle_height.setText("2")
        self.assertFalse(editor.canvas.reticle_enabled)
        with patch.object(QMessageBox, "warning") as warning:
            editor.finish_button.click()
        self.assertIn("reference die", warning.call_args.args[2])
        QTest.mouseClick(editor.canvas, Qt.LeftButton)
        self.assertTrue(editor.canvas.reticle_enabled)
        col, row = editor.canvas.reference_die
        self.assertEqual(editor.reference_die_label.text(), f"{row}, {col}")
        self.assertFalse(page.reticle_qualification)
        editor.finish_button.click()
        self.assertIsNone(page.reticle_page)
        self.assertTrue(page.wafer_canvas.isVisible())
        self.assertTrue(page.wafer_canvas.reticle_enabled)
        self.assertEqual(page.reticle_size_value.text(), "3 x 2")
        restored = WaferMapSetupDialog(state=page.result_state())
        restored._open_reticle_size()
        self.assertTrue(restored.reticle_page.canvas.reticle_enabled)
        self.assertEqual(restored.reticle_page.canvas.reference_die, (col, row))
        restored.reticle_page.reticle_qualification.click()
        restored.reticle_page.finish_button.click()
        self.assertFalse(restored.reticle_qualification)
        self.assertEqual((restored.reticle_width, restored.reticle_height), (1, 1))

    def test_reticle_cancel_requires_confirmation_and_preserves_previous_layout(self):
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 5000, 5000)
        page._apply_reticle_size(True, 3, 1, (28, 32))
        before = page.result_state()
        page._open_reticle_size()
        editor = page.reticle_page
        editor.reticle_width.setText("5")
        editor.set_reference_die((25, 26))
        with patch.object(QMessageBox, "information", return_value=QMessageBox.No):
            editor.cancel_button.click()
        self.assertIs(page.reticle_page, editor)
        self.assertEqual(editor.canvas.reference_die, (25, 26))
        with patch.object(QMessageBox, "information", return_value=QMessageBox.Yes):
            QTest.keyClick(editor.reticle_height, Qt.Key_Escape)
        self.assertIsNone(page.reticle_page)
        self.assertEqual(page.result_state(), before)

    def test_reticle_lower_left_and_partial_die_follow_the_wafer_grid(self):
        from puma_ui.modules import stage_link
        from puma_ui.modules.reticle import reticle_boundaries

        self.addCleanup(stage_link.set_wafer_diameter_um, stage_link.wafer_diameter_um())
        page = WaferMapSetupDialog()
        page.set_wafer_context(diameter_mm=200)
        page._apply_die_values("wafer_map", 10000, 20000)
        page.wafer_canvas.die_corner_stage = (500, -1000)
        page.invalid_die = {(10, 5)}
        page._open_reticle_size()
        editor = page.reticle_page
        self.assertEqual((editor.max_width, editor.max_height), (20, 10))
        editor.reticle_qualification.click()
        editor.reticle_width.setText("3")
        editor.reticle_height.setText("2")
        canvas = editor.canvas
        canvas.resize(636, 636)
        x, y, side = canvas._wafer_geometry()
        gx, gy, w, h = canvas._grid_geometry(x, y, side)
        self.assertAlmostEqual(gx + 10*w, x + side/2 + 1.5)
        self.assertAlmostEqual(gy + 5*h, y + side/2 - 3)
        # The top-left corner of this die is outside the circle, but its lower right is inside.
        self.assertEqual(canvas._die_at_position((gx + 4.9*w, gy + 0.9*h)), (4, 0))
        editor.set_reference_die((8, 6))
        vertical, horizontal = reticle_boundaries(20, 10, canvas.reference_die, 3, 2)
        self.assertEqual(list(vertical), [2, 5, 8, 11, 14, 17, 20])
        self.assertEqual(list(horizontal), [1, 3, 5, 7, 9])
        self.assertEqual(canvas.invalid_die, {(10, 5)})

    def test_reticle_qualification_requires_reference_selection(self):
        dialog = ReticleSizeDialog(reticle_qualification=False)
        dialog.reticle_qualification.setChecked(True)
        self.assertFalse(dialog.reference_selected)
        dialog.set_reference_die((4, 5))
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.canvas.reference_die, (4, 5))

    def test_reticle_size_is_limited_by_available_die_axes(self):
        dialog = ReticleSizeDialog(max_width=12, max_height=7)
        self.assertEqual(dialog.reticle_width.maximum(), 12)
        self.assertEqual(dialog.reticle_height.maximum(), 7)
        dialog.reticle_width.setValue(20)
        dialog.reticle_height.setValue(20)
        self.assertEqual(dialog.reticle_width.value(), 12)
        self.assertEqual(dialog.reticle_height.value(), 7)

    def test_wafer_properties_dialog_matches_recipe_overview_values(self):
        window = PumaMainWindow()
        recipe = window.recipe_store.new_recipe()
        recipe["wafer_properties"] = {
            "orientation": "DOWN",
            "type": "Patterned",
            "laser_power_sensitive": True,
            "laser_power_factor": 0.035,
            "layer": "-",
            "dark_wafer_auto_focus": False,
            "wafer_darkness_level": "Level 1",
            "diameter": 300,
            "align_mark": "Notched",
        }
        window._set_current_recipe(recipe)
        labels = window.wafer_property_labels
        dialog = WaferPropertiesDialog(window._current_wafer_properties())
        self.assertEqual(labels["Orientation"].text(), "Down (180 deg.)")
        self.assertEqual(dialog.orientation_combo.currentText(), labels["Orientation"].text())
        self.assertEqual(dialog.type_combo.currentText(), labels["Wafer Type"].text())
        self.assertEqual(labels["Laser Power Sensitive"].text(), "Yes")
        self.assertTrue(dialog.laser_power_sensitive.isChecked())
        self.assertEqual(dialog.laser_power_factor.text(), labels["Laser Power Factor"].text())
        self.assertEqual(dialog.laser_power_factor.text(), "0.03500")
        self.assertEqual(dialog.layer_combo.currentText(), labels["Layer"].text())
        self.assertEqual(labels["Layer"].text(), "-")
        self.assertFalse(dialog.layer_notice.isHidden())
        self.assertEqual(labels["Dark Wafer"].text(), "No")
        self.assertFalse(dialog.dark_wafer_auto_focus.isChecked())
        self.assertEqual(dialog.dark_level_value.text(), labels["Wafer Darkness Level"].text())
        self.assertEqual(labels["Wafer Darkness Level"].text(), "Dark")
        self.assertEqual(labels["Diameter"].text(), "300 mm")

        listed = WaferPropertiesDialog(normalize_wafer_properties({
            "layer": "_KT_Low_Power [ 0.03500 ]",
            "wafer_darkness_level": 100,
        }))
        self.assertEqual(listed.layer_combo.currentText(), "_KT_Low_Power [ 0.03500 ]")
        missing_limit = WaferPropertiesDialog({
            "layer": "Open Layer",
            "layer_types": [
                {"name": "_KT_Low_Power", "laser_power_limit": 0.035},
                {"name": "Open Layer", "laser_power_limit": None},
            ],
        })
        self.assertEqual(missing_limit.layer_combo.currentText(), "Open Layer")
        self.assertTrue(listed.layer_notice.isHidden())
        self.assertEqual(listed.dark_level_value.text(), "Darkest")

    def test_wafer_property_sliders_update_values_and_gating(self):
        dialog = WaferPropertiesDialog()
        dialog._set_laser_factor(0.5)
        self.assertEqual(dialog.laser_power_factor.text(), "0.50000")
        dialog.dark_level_slider.setValue(75)
        self.assertEqual(dialog.dark_level_value.text(), "Darkest")
        dialog.laser_power_sensitive.setChecked(False)
        self.assertFalse(dialog.laser_power_slider.isEnabled())
        dialog.dark_wafer_auto_focus.setChecked(False)
        self.assertFalse(dialog.dark_level_slider.isEnabled())

    def test_layer_database_add_modify_delete_and_power_limit(self):
        database = EditLayerDatabaseDialog()
        self.assertTrue(database._insert_layer({
            "name": "Polymer", "laser_power_limit": 0.5,
        }))
        row = next(index for index, layer in enumerate(database.layers) if layer["name"] == "Polymer")
        self.assertTrue(database._insert_layer({
            "name": "Polymer Thin", "laser_power_limit": 0.25,
        }, row))
        with patch("puma_ui.modules.wafer_properties.dialogs.QMessageBox.warning"):
            self.assertFalse(database._insert_layer({
                "name": "Polymer Thin", "laser_power_limit": 0.3,
            }))
        database._finish()
        self.assertIn("Polymer Thin", [layer["name"] for layer in database.result_layers])

        properties = WaferPropertiesDialog({
            "laser_power_factor": "0.50000",
            "layer": "9000 Dose Limit [ 0.24200 ]",
        })
        self.assertEqual(properties.laser_power_factor.text(), "0.24200")
        properties._reload_layers(database.result_layers, "Polymer Thin")
        self.assertEqual(properties.layer_combo.currentData()["name"], "Polymer Thin")

    def test_wafer_property_changes_require_confirmation(self):
        orientation = WaferPropertiesDialog()
        orientation.orientation_combo.setCurrentText("Right (90 deg.)")
        with patch(
            "puma_ui.modules.wafer_properties.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ):
            orientation._accept()
        self.assertIsNone(orientation.result_properties)
        with patch(
            "puma_ui.modules.wafer_properties.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ):
            orientation._accept()
        self.assertTrue(orientation.result_properties["orientation_changed"])

        wafer_type = WaferPropertiesDialog()
        wafer_type.type_combo.setCurrentText("Blank")
        with patch(
            "puma_ui.modules.wafer_properties.dialogs.QMessageBox.warning",
            return_value=QMessageBox.Cancel,
        ):
            wafer_type._accept()
        self.assertIsNone(wafer_type.result_properties)

    def test_orientation_rotation_transforms_care_area_geometry(self):
        rotated = PumaMainWindow._rotate_unit_rect([0.1, 0.2, 0.3, 0.4, "CA"], 1)
        self.assertEqual(rotated, [0.4, 0.1, 0.4, 0.3, "CA"])
        recipe = {
            "wafer_properties": {"orientation": "Right (90 deg.)"},
            "wafer_map": {"origin_die": [10, 20], "invalid_die": [[11, 20]]},
            "tests": [{
                "status": "Valid", "fourier_trained": True, "light_trained": True,
                "care_areas": {"groups": [{"areas": [[0.1, 0.2, 0.3, 0.4]]}]},
            }],
        }
        PumaMainWindow._apply_wafer_property_dependencies(
            PumaMainWindow,
            recipe,
            orientation_changed=True,
            type_changed=False,
            old_orientation="Down (180 deg.)",
        )
        self.assertFalse(recipe["tests"][0]["fourier_trained"])
        self.assertFalse(recipe["tests"][0]["light_trained"])
        for actual, expected in zip(
            recipe["tests"][0]["care_areas"]["groups"][0]["areas"][0],
            [0.2, 0.6, 0.4, 0.3],
        ):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(recipe["wafer_map"]["geometry_rotation_degrees"], 270)

    def test_geometry_changes_detach_attached_defect_data(self):
        care = {"setup_review_defects": [{"id": 7, "marked": True}], "groups": [{"name": "Hot Spot"}]}
        recipe = {"defect_data": {"name": "Lot_1"}, "tests": [{"care_areas": care}]}
        unchanged = {"die_pitch_width": 5000.0, "origin_die": [10, 10]}
        self.assertFalse(PumaMainWindow._detach_defect_data_for_geometry_change(
            recipe, unchanged, dict(unchanged),
        ))
        self.assertTrue(recipe["defect_data"])

        changed = {"die_pitch_width": 5100.0, "origin_die": [10, 10]}
        self.assertTrue(PumaMainWindow._detach_defect_data_for_geometry_change(
            recipe, unchanged, changed,
        ))
        self.assertEqual(recipe["defect_data"], {})
        self.assertFalse(care.get("setup_review_defects"))
        self.assertEqual(care["groups"], [{"name": "Hot Spot"}])

    def test_advanced_review_optics_named_settings_and_apply(self):
        dialog = AdvancedOpticsDialog()
        dialog.show()
        QApplication.processEvents()
        self.assertTrue(dialog.named_settings.isVisibleTo(dialog))
        self.assertLessEqual(
            dialog.named_settings_title.geometry().bottom(),
            dialog.named_settings.geometry().top(),
        )
        dialog.pixel_size.setCurrentText("sL995")
        dialog.focus_offset.setValue(1.234)
        dialog.named_settings.setCurrentText("Review High Mag")
        dialog._save_named_setting()
        dialog.pixel_size.setCurrentText("sL915")
        dialog.focus_offset.setValue(0.0)
        dialog._load_named_setting()
        self.assertEqual(dialog.pixel_size.currentText(), "sL995")
        self.assertAlmostEqual(dialog.focus_offset.value(), 1.234)
        dialog._accept()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.result_settings["named_setting"], "Review High Mag")
        self.assertIn("Review High Mag", dialog.result_settings["profiles"])

    def test_image_display_menus_tools_stage_and_zoom_are_functional(self):
        dialog = ImageDisplayWindow()
        menu_text = [
            action.text()
            for menu_action in dialog.window_menu_bar.actions()
            for action in menu_action.menu().actions()
        ]
        self.assertFalse(any("placeholder" in text.lower() for text in menu_text))
        dialog._move_stage(1, -1)
        self.assertNotEqual(dialog.x_edit.text(), "0.000")
        dialog._reset_stage()
        self.assertEqual(dialog.x_edit.text(), "0.000")
        self.assertEqual(dialog.y_edit.text(), "0.000")
        dialog._set_zoom(200)
        self.assertEqual(dialog.viewport.zoom_percent, 200)
        before = dialog.current_image.count()
        dialog._acquire_image()
        self.assertEqual(dialog.current_image.count(), before + 3)
        self.assertEqual(dialog.current_image.currentText(), "1 (Left)")
        self.assertEqual(
            [dialog.current_image.itemText(index) for index in range(before, dialog.current_image.count())],
            ["1 (Left)", "2 (Right)", "3 (Center)"],
        )
        self.assertEqual(dialog.intensity_scale.upper_limit.text(), "4096")
        self.assertEqual(dialog.intensity_scale.lower_limit.text(), "0")
        dialog.intensity_scale.upper_limit.setText("2000")
        dialog.intensity_scale.lower_limit.setText("100")
        dialog.current_image.setCurrentText("2 (Right)")
        self.assertEqual(dialog.intensity_scale.upper_limit.text(), "4096")
        self.assertEqual(dialog.intensity_scale.lower_limit.text(), "0")
        dialog.current_image.setCurrentText("1 (Left)")
        self.assertEqual(dialog.intensity_scale.upper_value(), 2000)
        self.assertEqual(dialog.intensity_scale.lower_value(), 100)
        single = ImageDisplayWindow()
        single.optics_table.item(0, 1).setCheckState(Qt.Unchecked)
        single.optics_table.item(2, 1).setCheckState(Qt.Unchecked)
        single_before = single.current_image.count()
        single._acquire_image()
        self.assertEqual(single.current_image.count(), single_before + 1)
        self.assertEqual(single.current_image.currentText(), "2 (Right)")
        none_on = ImageDisplayWindow()
        for row in range(3):
            none_on.optics_table.item(row, 1).setCheckState(Qt.Unchecked)
        with patch("puma_ui.modules.image_display.dialog.QMessageBox.warning") as warning:
            none_on._acquire_image()
        warning.assert_called_once()
        dialog.custom_step_radio.setChecked(True)
        dialog.custom_motion_step.setValue(12.5)
        dialog._reset_stage()
        dialog._move_stage(1, 0)
        self.assertEqual(dialog.x_edit.text(), "12.500")
        self.assertTrue(dialog.use_for_alignment_button.isEnabled())
        dialog._use_for_alignment()
        self.assertTrue(dialog.use_current_optics_for_alignment)
        self.assertEqual(
            [dialog.optics_source.itemText(index) for index in range(dialog.optics_source.count())],
            ["Current Machine", "Alignment", "Test 1 Optics", "Test 2 Optics", "Test 3 Optics"],
        )
        dialog.optics_source.setCurrentText("Alignment")
        dialog._load_optics_source()
        self.assertEqual(dialog.loaded_optics_source, "Alignment")
        self.assertEqual(dialog.optics_controls["Pixel Size"].currentText(), "sL915")
        self.assertEqual(dialog.optics_focus.text(), "0.125 um")
        self.assertEqual(dialog.optics_table.item(2, 3).text(), "2.30")
        self.assertEqual(dialog.optics_table.item(0, 6).checkState(), Qt.Checked)
        dialog.preset_step_radio.setChecked(True)
        self.assertFalse(dialog.custom_motion_step.isEnabled())
        dialog.custom_step_radio.setChecked(True)
        self.assertFalse(dialog.preset_step_radio.isChecked())
        self.assertTrue(dialog.custom_motion_step.isEnabled())
        self.assertFalse(dialog.motion_step.isEnabled())

    def test_optics_changes_apply_only_to_the_next_acquired_image(self):
        dialog = ImageDisplayWindow()
        dialog.apply_stage(1200.0, -40.0)
        dialog._acquire_image()
        first = dialog.current_image.currentText()
        self.assertEqual(first, "1 (Left)")
        self.assertEqual(dialog.captured_images[first]["optics"]["pixel_size"], "sL915")
        self.assertEqual(dialog.viewport.capture["x"], 1200.0)
        dialog.optics_controls["Pixel Size"].setCurrentText("sL925")
        dialog.optics_controls["Incidence"].setCurrentText("Normal")
        self.assertEqual(dialog.captured_images[first]["optics"]["pixel_size"], "sL915")
        self.assertEqual(dialog.viewport.capture["optics"]["incidence"], "Oblique")
        self.assertIn("next acquired", dialog.status_label.text())
        dialog._acquire_image()
        self.assertEqual(dialog.current_image.currentText(), "1 (Left)")
        self.assertEqual(dialog.captured_images["1 (Left)"]["optics"]["pixel_size"], "sL925")
        self.assertEqual(dialog.captured_images["1 (Left)"]["optics"]["incidence"], "Normal")
        self.assertEqual(dialog.viewport.capture["optics"]["pixel_size"], "sL925")

    def test_stage_motion_pans_a_real_wafer_photograph(self):
        from puma_ui.modules.image_display.wafer_field import (
            field_crop,
            motion_arrow_icon,
            stage_on_photo,
            wafer_field_pixmap,
            wafer_microns_per_pixel,
        )
        from puma_ui.modules.stage_link import wafer_diameter_um

        field = wafer_field_pixmap()
        self.assertIsNotNone(field)
        self.assertFalse(field.isNull())
        self.assertGreater(field.width(), 1400)
        self.assertLess(field.width(), 1900)
        dialog_for_arrows = ImageDisplayWindow()
        arrows = [
            button
            for button in dialog_for_arrows.relative_motion_panel.findChildren(QPushButton)
            if not button.icon().isNull()
        ]
        self.assertEqual(len(arrows), 8)
        self.assertFalse(motion_arrow_icon(0, -1).isNull())
        microns = wafer_microns_per_pixel(field.width(), field.height())
        self.assertAlmostEqual(
            microns,
            wafer_diameter_um() / min(field.width(), field.height()),
        )
        origin = field_crop(0, 0, field.width(), field.height(), 480, 360)
        self.assertEqual(origin[2], 480)
        self.assertEqual(origin[3], 360)
        self.assertLess(origin[2], field.width())
        self.assertLess(origin[3], field.height())
        step = max(500.0, microns * 8.0)
        moved_right = field_crop(step, 0, field.width(), field.height(), 480, 360)
        moved_up = field_crop(0, -step, field.width(), field.height(), 480, 360)
        moved_up_right = field_crop(step, -step, field.width(), field.height(), 480, 360)
        self.assertGreater(moved_right[0], origin[0])
        self.assertLess(moved_up[1], origin[1])
        self.assertGreater(moved_up_right[0], origin[0])
        self.assertLess(moved_up_right[1], origin[1])
        self.assertEqual(moved_right[2], origin[2])
        self.assertEqual(moved_up[3], origin[3])
        center = stage_on_photo(0, 0, field.width(), field.height())
        shifted = stage_on_photo(step, -step, field.width(), field.height())
        self.assertGreater(shifted[0], center[0])
        self.assertLess(shifted[1], center[1])

        dialog = ImageDisplayWindow()
        dialog.resize(980, 760)
        dialog.show()
        QApplication.processEvents()
        dialog._move_stage(1, -1)
        self.assertEqual(dialog.viewport.stage_x, 500.0)
        self.assertEqual(dialog.viewport.stage_y, -500.0)
        dialog._reset_stage()
        dialog.custom_step_radio.setChecked(True)
        dialog.custom_motion_step.setValue(step)
        QApplication.processEvents()
        before = _image_samples(dialog.viewport.grab().toImage())
        dialog._move_stage(1, -1)
        QApplication.processEvents()
        after = _image_samples(dialog.viewport.grab().toImage())
        self.assertNotEqual(before, after)

    def test_camera_and_wafer_maps_share_one_stage(self):
        from puma_ui.modules.stage_link import current_stage, screen_from_stage

        camera = ImageDisplayWindow()
        wafer = WaferMapSetupDialog()
        edit = EditMapDialog(valid_die_count=100)
        wafer.wafer_canvas.resize(640, 640)
        edit.canvas.resize(640, 640)
        camera.apply_stage(42000.0, -18000.0)
        self.assertEqual(wafer.stage_position, (42000.0, -18000.0))
        wafer_x, wafer_y, wafer_side = wafer.wafer_canvas._wafer_geometry()
        radius = wafer_side / 2.0
        expected = screen_from_stage(42000.0, -18000.0, wafer_x + radius, wafer_y + radius, radius)
        actual = wafer.wafer_canvas._screen_from_stage(42000.0, -18000.0)
        self.assertAlmostEqual(actual[0], expected[0], delta=0.5)
        self.assertAlmostEqual(actual[1], expected[1], delta=0.5)
        wafer.set_stage_position(-8000.0, 25000.0)
        self.assertEqual(camera.viewport.stage_x, -8000.0)
        self.assertEqual(camera.viewport.stage_y, 25000.0)
        edit.canvas.resize(700, 700)
        center_x = 350
        center_y = 350
        before = screen_from_stage(0, 0, center_x, center_y, 200)
        after = screen_from_stage(*wafer.stage_position, center_x, center_y, 200)
        self.assertLess(after[0], before[0])
        self.assertGreater(after[1], before[1])
        camera._move_stage(1, -1)
        self.assertEqual(wafer.stage_position, (-7500.0, 24500.0))
        self.assertEqual(camera.viewport.stage_x, wafer.stage_position[0])
        self.assertEqual(camera.viewport.stage_y, wafer.stage_position[1])
        self.assertEqual(current_stage(), wafer.stage_position)

    def test_alignment_view_menu_opens_a_resizable_image_snapshot(self):
        dialog = AlignmentMenuDialog(alignment_state={"mode": "DF"})
        dialog.image_display.apply_stage(-250.0, 80.0)
        dialog.image_display.optics_controls["Polarization"].setCurrentText("S-POL")
        dialog._show_image_display_window()
        window = dialog.image_display_window
        self.assertIsNotNone(window)
        self.assertTrue(window.isVisible())
        self.assertGreater(window.maximumWidth(), window.width())
        self.assertGreater(window.maximumHeight(), window.height())
        self.assertIn("S-POL", window.status_label.text())
        dialog.image_display._use_for_alignment()
        self.assertEqual(
            dialog.alignment_result["alignment_optics"]["polarization"],
            "S-POL",
        )
        self.assertEqual(dialog.alignment_result["optics_source"], "Current inspection optics")
        dialog.image_display.optics_controls["Incidence"].setCurrentText("Normal")
        self.assertEqual(window.optics_controls["Incidence"].currentText(), "Normal")
        self.assertEqual(window.x_edit.text(), "-250.000")
        self.assertEqual(window.y_edit.text(), "80.000")
        window._move_stage(1, 0)
        self.assertEqual(dialog.image_display.x_edit.text(), "250.000")
        window.close()

    def test_alignment_workspace_embeds_image_display_as_right_screen(self):
        dialog = AlignmentMenuDialog(alignment_state={"mode": "DF"})

        self.assertEqual(dialog.workspace_splitter.widget(0), dialog.action_rail)
        self.assertIs(dialog.die_corner_page, dialog.workspace_splitter.widget(1))
        self.assertEqual(dialog.workspace_splitter.count(), 2)
        self.assertTrue(dialog.image_display_button.isHidden())
        self.assertFalse(dialog.set_optics_button.isHidden())
        self.assertFalse(dialog.qualify_button.isHidden())
        self.assertIn("Qualify with", dialog.qualify_button.text())
        self.assertEqual(dialog.end_button.text(), "End")
        self.assertTrue(dialog.die_corner_page.embedded)
        self.assertEqual(dialog.auto_site_button.text(), "Auto Site\nSelection")
        self.assertEqual(dialog.select_sites_button.text(), "Select Sites")
        self.assertEqual(dialog.align_wafer_button.text(), "Align Wafer")
        self.assertIn("Mark Die Corner", dialog.die_corner_page.mark_button.text())
        self.assertIn("lower left corner", dialog.die_corner_page.instruction_label.text())

        with patch("puma_ui.modules.wafer_alignment.dialogs.ImageDisplayWindow.exec") as execute:
            dialog._open_image_display()

        execute.assert_not_called()
        self.assertTrue(dialog.image_display_window.isVisible())

    def test_die_corner_move_stage_matches_camera_and_frames_selected_die(self):
        dialog = AlignmentMenuDialog(alignment_state={"mode": "DF"})
        view = dialog.die_corner_page.wafer_view
        pad = view.move_pad
        self.assertEqual(len(pad.arrow_buttons), 8)
        self.assertEqual(pad.step.currentText(), "10 μm")
        self.assertIsNone(view.die_frame_for(200, 200, 400))
        default_box = view.alignment_box(*view._wafer_geometry())
        self.assertGreater(default_box[2], 2)
        self.assertGreater(default_box[3], 2)
        self.assertTrue(view.stage_inside_alignment_box(0.0, 0.0))
        view.resize(860, 640)
        view.show()
        QApplication.processEvents()
        self.assertFalse(view.grab().isNull())
        def pad_rect(widget):
            origin = widget.mapTo(pad, widget.rect().topLeft())
            return origin.x(), origin.y(), widget.width(), widget.height()

        control_rects = [pad_rect(widget) for widget in list(pad.arrow_buttons.values()) + [pad.step, pad.go]]
        for index, left in enumerate(control_rects):
            self.assertGreater(left[2], 0)
            self.assertGreater(left[3], 0)
            left_box = (left[0], left[1], left[0] + left[2], left[1] + left[3])
            for right in control_rects[index + 1:]:
                right_box = (right[0], right[1], right[0] + right[2], right[1] + right[3])
                separated = (
                    left_box[2] <= right_box[0]
                    or right_box[2] <= left_box[0]
                    or left_box[3] <= right_box[1]
                    or right_box[3] <= left_box[1]
                )
                self.assertTrue(separated)
        arrow_bottom = max(pad_rect(button)[1] + pad_rect(button)[3] for button in pad.arrow_buttons.values())
        step_top = pad_rect(pad.step)[1]
        step_bottom = step_top + pad.step.height()
        self.assertGreaterEqual(step_top, arrow_bottom + 4)
        self.assertGreaterEqual(pad_rect(pad.go)[1], step_bottom + 2)
        center_x, center_y, side = view._wafer_geometry()
        pad_rect = pad.geometry()
        radius = side / 2.0
        for corner_x, corner_y in (
            (pad_rect.left(), pad_rect.top()),
            (pad_rect.right(), pad_rect.top()),
            (pad_rect.left(), pad_rect.bottom()),
            (pad_rect.right(), pad_rect.bottom()),
        ):
            self.assertGreaterEqual(
                (corner_x - center_x) ** 2 + (corner_y - center_y) ** 2,
                radius ** 2,
            )

        before = view.cursor_point(center_x, center_y, side)
        pad.arrow_buttons[(1, 0)].click()
        after = view.cursor_point(center_x, center_y, side)
        self.assertEqual(view.stage_x, 10.0)
        self.assertEqual(view.stage_y, 0.0)
        self.assertGreater(after[0], before[0])
        self.assertEqual(dialog.image_display.x_edit.text(), "10.000")
        self.assertEqual(dialog.image_display.viewport.stage_x, 10.0)

        camera = dialog._show_image_display_window()
        QApplication.processEvents()
        self.assertAlmostEqual(camera.viewport.stage_x, view.stage_x)
        self.assertAlmostEqual(camera.viewport.stage_y, view.stage_y)
        camera_rect = camera.viewport.image_rect()
        camera_origin = camera.viewport._wafer_center_point(camera_rect)

        dialog.image_display._move_stage(0, -1)
        self.assertEqual(view.stage_x, 10.0)
        self.assertEqual(view.stage_y, -500.0)
        self.assertAlmostEqual(camera.viewport.stage_x, 10.0)
        self.assertAlmostEqual(camera.viewport.stage_y, -500.0)
        camera_moved = camera.viewport._wafer_center_point(camera_rect)
        self.assertGreater(camera_moved[1], camera_origin[1])
        moved = view.cursor_point(*view._wafer_geometry())
        self.assertLess(moved[1], after[1])

        page = dialog.die_corner_page
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning") as warning:
            view.set_stage(500000.0, 500000.0, notify=False)
            page._mark_die_corner()
        warning.assert_called_once()
        self.assertEqual(page.corner_count, 0)
        center_x, center_y, side = view._wafer_geometry()
        box_left, box_top, box_width, box_height = view.alignment_box(center_x, center_y, side)
        inside_points = [
            view._view_to_stage(box_left + box_width * 0.25, box_top + box_height * 0.75, center_x, center_y, side),
            view._view_to_stage(box_left + box_width * 0.70, box_top + box_height * 0.55, center_x, center_y, side),
            view._view_to_stage(box_left + box_width * 0.70, box_top + box_height * 0.25, center_x, center_y, side),
        ]
        for point in inside_points:
            view.set_stage(*point, notify=False)
            page._mark_die_corner()
        frame = view.die_frame_for(200, 200, 400)
        self.assertIsNotNone(frame)
        self.assertGreater(frame[2], 2)
        self.assertGreater(frame[3], 2)
        self.assertEqual(len(view.marked_points), 3)

        window = ImageDisplayWindow()
        window.resize(980, 760)
        window.show()
        QApplication.processEvents()
        rect = window.viewport.image_rect()
        origin = window.viewport._wafer_center_point(rect)
        window.apply_stage(500.0, 0.0)
        moved_right = window.viewport._wafer_center_point(rect)
        self.assertLess(moved_right[0], origin[0])
        window.apply_stage(0.0, -500.0)
        moved_up = window.viewport._wafer_center_point(rect)
        self.assertGreater(moved_up[1], origin[1])

    def test_embedded_image_display_fits_optics_controls_at_reduced_height(self):
        dialog = ImageDisplayWindow(embedded=True, alignment_mode="DF")
        dialog.resize(900, 560)
        dialog.show()
        QApplication.processEvents()

        self.assertLessEqual(dialog.minimumSizeHint().height(), 560)
        self.assertTrue(dialog.use_for_alignment_button.isVisibleTo(dialog))
        self.assertTrue(dialog.optics_source.isVisibleTo(dialog))
        source_bottom = dialog.optics_source.mapTo(
            dialog.optics_panel,
            dialog.optics_source.rect().bottomLeft(),
        ).y()
        self.assertLess(source_bottom, dialog.optics_panel.height())
        self.assertGreaterEqual(dialog.optics_table.viewport().height(), 3 * 18)

    def test_bf_embedded_image_display_switches_low_and_high_magnification(self):
        dialog = ImageDisplayWindow(embedded=True, alignment_mode="BF")

        self.assertEqual(dialog.current_image.currentText(), "Sim Cross Mark 3 (BF)")
        self.assertTrue(dialog.low_mag_button.isChecked())
        self.assertFalse(dialog.high_mag_button.isChecked())
        self.assertEqual(dialog.viewport.bf_magnification, "Low Mag")

        dialog.high_mag_button.click()

        self.assertFalse(dialog.low_mag_button.isChecked())
        self.assertTrue(dialog.high_mag_button.isChecked())
        self.assertEqual(dialog.viewport.bf_magnification, "High Mag")
        self.assertIn("High Mag", dialog.status_label.text())

        dialog.set_alignment_mode("DF")
        self.assertEqual(dialog.current_image.currentText(), "Sim Cross Mark 1 (DF)")
        self.assertTrue(dialog.bf_magnification_panel.isHidden())

    def test_alignment_imaging_mode_offers_df_and_bf_templates(self):
        dialog = AlignmentImagingModeDialog()
        self.assertEqual(dialog.windowTitle(), "Alignment Imaging mode")
        text = dialog.findChild(QLabel).text()
        self.assertIn("DF optics only", text)
        self.assertIn("BF optics only", text)
        self.assertIn("backup method", text)
        self.assertIn("throughput", text)
        labels = [button.text() for button in dialog.findChildren(QPushButton)]
        self.assertEqual(labels, ["DF", "BF"])

    def test_marked_alignment_site_saves_a_red_cross_image(self):
        dialog = SelectAlignmentSitesDialog("DF")
        dialog._mark_site()
        record = dialog.saved_site_images[0]
        self.assertEqual(record["name"], "Alignment Site 1 (DF)")
        self.assertEqual(record["mode"], "DF")
        self.assertEqual(record["x"], dialog.marked_sites[0][0])
        viewer = AlignmentSiteImageDialog(record)
        self.assertEqual(viewer.windowTitle(), "Alignment Site Image")
        viewer.resize(340, 320)
        viewer.show()
        QApplication.processEvents()
        self.assertFalse(viewer.view.grab().isNull())
        with patch.object(AlignmentSiteImageDialog, "exec", return_value=QDialog.Accepted) as execute:
            dialog._select_site_table_row(0, 3)
        execute.assert_called_once()

    def test_bf_site_selection_does_not_reuse_df_image_labels(self):
        dialog = SelectAlignmentSitesDialog(
            "BF",
            existing_sites=[[-1800.0, 1200.0], [-800.0, 1200.0]],
            existing_images=["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)"],
            bf_dual_magnification=True,
        )

        self.assertTrue(dialog.bf_dual_magnification)
        self.assertTrue(all("(BF" in image for image in dialog.site_images))
        self.assertIn("(BF", dialog.current_simulated_image)

    def test_site_selection_embeds_a_nonblocking_synchronized_image_display(self):
        dialog = SelectAlignmentSitesDialog("DF")
        dialog.show()
        QApplication.processEvents()

        self.assertTrue(dialog.image_display.isHidden())
        self.assertFalse(dialog.image_display.isVisible())
        shown = [dialog.workspace_splitter.widget(index) for index in range(dialog.workspace_splitter.count())]
        self.assertNotIn(dialog.image_display, shown)
        with patch.object(dialog.image_display, "exec") as execute:
            dialog._open_image_display()
        execute.assert_not_called()
        self.assertTrue(dialog.image_display.isHidden())

        initial_x, initial_y = dialog.wafer_view.stage_position
        dialog.image_display._move_stage(1, -1)
        self.assertEqual(
            dialog.wafer_view.stage_position,
            (initial_x + 500.0, initial_y - 500.0),
        )
        menu = AlignmentMenuDialog()
        linked = SelectAlignmentSitesDialog("DF", menu)
        camera = menu._show_image_display_window()
        linked.move_stage(500.0, -250.0)
        self.assertAlmostEqual(camera.viewport.stage_x, 500.0)
        self.assertAlmostEqual(camera.viewport.stage_y, -250.0)
        camera._move_stage(0, -1)
        self.assertAlmostEqual(linked.wafer_view.stage_position[0], 500.0)
        self.assertAlmostEqual(linked.wafer_view.stage_position[1], -750.0)
        self.assertEqual(dialog.wafer_view.stage_position, (500.0, -750.0))
        camera.close()
        dialog.move_stage(100.0, 100.0)
        self.assertEqual(dialog.image_display.x_edit.text(), "600.000")
        self.assertEqual(dialog.image_display.y_edit.text(), "-650.000")

        dialog.image_display.current_image.setCurrentText("Sim Cross Mark 2 (DF)")
        self.assertEqual(dialog.current_simulated_image, "Sim Cross Mark 2 (DF)")
        self.assertIn("Sim Cross Mark 2 (DF)", dialog.sim_image_label.text())

    def test_selecting_a_saved_alignment_site_synchronizes_display_coordinates(self):
        dialog = SelectAlignmentSitesDialog(
            "DF",
            existing_sites=[[-1800.0, 1200.0], [2450.5, -1375.25]],
            existing_images=["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)"],
        )

        dialog._select_site_table_row(1)

        self.assertEqual(dialog.current_site_index, 1)
        self.assertEqual(dialog.wafer_view.stage_position, (2450.5, -1375.25))
        self.assertEqual(dialog.image_display.x_edit.text(), "2450.500")
        self.assertEqual(dialog.image_display.y_edit.text(), "-1375.250")
        self.assertEqual(dialog.image_display.current_image.currentText(), "Sim Cross Mark 2 (DF)")
        self.assertIn("2450.500", dialog.cursor_label.text())
        self.assertIn("-1375.250", dialog.cursor_label.text())
        self.assertIn("2450.500", dialog.image_display.status_label.text())
        self.assertIn("-1375.250", dialog.image_display.status_label.text())

    def test_setup_review_requires_attached_data_and_aligned_wafer(self):
        unavailable = CareAreasDialog(defect_data={}, wafer_aligned=True)
        self.assertFalse(unavailable.review_button.isEnabled())
        not_aligned = CareAreasDialog(
            defect_data={"name": "Lot", "defects": [{"id": 1, "x": 0.5, "y": 0.5}]},
            wafer_aligned=False,
        )
        self.assertFalse(not_aligned.review_button.isEnabled())
        ready = CareAreasDialog(
            defect_data={"name": "Lot", "defects": [{"id": 1, "x": 0.5, "y": 0.5}]},
            wafer_aligned=True,
        )
        self.assertTrue(ready.review_button.isEnabled())

    def test_setup_review_hot_spots_use_only_marked_defects(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace

        lot = {"defects": [
            {"id": 1, "x": 0.25, "y": 0.25, "class_code": 12},
            {"id": 2, "x": 0.75, "y": 0.75, "class_code": 5},
        ]}
        dialog = CareAreasDialog({"die_size_um": [5000, 10000]}, defect_data=lot, wafer_aligned=True)
        self.assertIn(dialog.hot_spots_action, dialog.group_buttons["Derived"].menu().actions())
        self.assertFalse(dialog.hot_spots_action.isEnabled())

        def select_only(review):
            review._mark_selected(True)
            self.assertFalse(any(d.get("marked") for d in review.visible_defects))
            review._grid_id_clicked(1, review.grid_columns.index("id"))
            return QDialog.Accepted

        with patch.object(ReviewWorkspace, "exec", select_only):
            dialog._open_setup_review()
        self.assertFalse(dialog.hot_spots_action.isEnabled())
        self.assertEqual([d["id"] for d in dialog.canvas.defects], [2])
        self.assertTrue(dialog.canvas.defects[0]["selected"])
        self.assertFalse(dialog.canvas.defects[0]["marked"])

        def mark(review):
            review._clear_selection()
            review._toggle_selected_id(1)
            edit = next(a.menu() for a in review.access_menu_bar.actions() if a.text() == "Edit")
            next(a for a in edit.actions() if a.text() == "Mark Selected Defects").trigger()
            review._toggle_selected_id(2)
            return QDialog.Accepted

        with patch.object(ReviewWorkspace, "exec", mark):
            dialog._open_setup_review()
        self.assertTrue(dialog.hot_spots_action.isEnabled())
        self.assertEqual([d["marked"] for d in dialog.canvas.defects], [True, False])
        self.assertNotIn("marked", lot["defects"][0])
        with patch.object(HotSpotInstructionsDialog, "exec", return_value=QDialog.Rejected):
            dialog._hot_spots()
        self.assertFalse(dialog.state["groups"])

        def size(instructions):
            instructions.width_um.setValue(10.125)
            instructions.height_um.setValue(20.250)
            return QDialog.Accepted

        with patch.object(HotSpotInstructionsDialog, "exec", size):
            dialog.hot_spots_action.trigger()
        group = dialog.state["groups"][-1]
        self.assertEqual(group["kind"], "Derived")
        self.assertEqual(group["status"], "OK")
        self.assertEqual(len(group["areas"]), 1)
        x, y, w, h, key = group["areas"][0]
        self.assertEqual(key, 1)
        self.assertAlmostEqual(w * 5000, 10.125)
        self.assertAlmostEqual(h * 10000, 20.250)
        self.assertAlmostEqual(x + w / 2, 0.25)
        self.assertAlmostEqual(y + h / 2, 0.25)
        self.assertFalse(dialog.canvas.drawing_enabled)
        dialog.show_defects_action.setChecked(False)
        dialog._finish(False)
        restored = CareAreasDialog(dialog.result_state, defect_data=lot, wafer_aligned=True)
        self.assertFalse(restored.canvas.show_defects)
        self.assertTrue(restored.hot_spots_action.isEnabled())
        self.assertEqual(restored.canvas.defects, dialog.canvas.defects)
        stale = CareAreasDialog(dialog.result_state, wafer_aligned=True)
        self.assertFalse(stale.hot_spots_action.isEnabled())
        self.assertFalse(stale.canvas.defects)

    def test_setup_review_filter_cancel_and_empty_data(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace

        empty = CareAreasDialog(defect_data={"name": "no defects"}, wafer_aligned=True)
        self.assertFalse(empty.review_button.isEnabled())
        lot = {"defects": [{"id": i, "x": 0.3, "y": 0.2} for i in (1, 2, 3)]}
        dialog = CareAreasDialog(defect_data=lot, wafer_aligned=True)

        def filtered(review):
            review._select_all_visible()
            review._mark_selected(True)
            review._clear_selection()
            review._toggle_selected_id(3)
            review._filter_out()
            return QDialog.Accepted

        with patch.object(ReviewWorkspace, "exec", filtered):
            dialog._open_setup_review()
        with patch.object(ReviewWorkspace, "exec", return_value=QDialog.Rejected):
            dialog._open_setup_review()
        self.assertEqual([d["id"] for d in dialog.canvas.defects], [1, 2])
        with patch.object(HotSpotInstructionsDialog, "exec", return_value=QDialog.Accepted):
            dialog._hot_spots()
        self.assertEqual([area[4] for area in dialog.state["groups"][0]["areas"]], [1, 2])
        dialog._undo()
        self.assertFalse(dialog.state["groups"])
        dialog._redo()
        self.assertEqual(len(dialog.state["groups"]), 1)

    def test_setup_review_attaches_saved_lot_to_current_test_and_segmentation(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace, SelectLotResultsDialog
        from puma_ui.modules.inspection_tests.dialog import default_test, SegmentationDialog
        from puma_ui.recipe_store import RecipeStore

        with tempfile.TemporaryDirectory() as folder:
            store = RecipeStore(Path(folder) / "recipes.json")
            result = store.save_result({
                "lot_id": "LOT-A", "wafer_id": "W02", "inspection": "Inspection",
                "defects": [{"id": 53, "x": -0.33, "y": 0.4, "class_code": 22}],
            })
            store.save_result({"lot_id": "Other", "wafer_id": "W03", "defects": []})
            host = QDialog()
            host.recipe_store = store
            attachment = SelectDefectDataDialog(parent=host)

            def pick(picker):
                picker.search.setText("LOT-A")
                picker._open()
                return picker.result()

            with patch.object(SelectLotResultsDialog, "exec", pick):
                attachment._select_lot()
            self.assertEqual(attachment.attached_data["defects"][0]["id"], 53)
            self.assertFalse(store.get_result(result["id"]).get("review_recent"))

        tests = TestsSetupDialog([default_test(1), default_test(2)], wafer_loaded=True,
                                 wafer_aligned=True, initial_test_index=1, defect_data=attachment.attached_data)

        def mark(review):
            self.assertEqual(review.visible_defects[0]["class_code"], 22)
            review._select_all_visible()
            review._mark_selected(True)
            return QDialog.Accepted

        def edit(care):
            care._open_setup_review()
            care._hot_spots()
            care._finish(False)
            return care.result()

        with patch.object(ReviewWorkspace, "exec", mark), \
                patch.object(HotSpotInstructionsDialog, "exec", return_value=QDialog.Accepted):
            tests._care_areas()
            edit(tests.care_area_page)
        tests.tests[1]["light_trained"] = True
        tests.tests[1]["fourier_trained"] = True

        def check_segmentation(segmentation):
            self.assertEqual(segmentation.care_groups[0]["areas"][0][-1], 53)
            return QDialog.Rejected

        with patch.object(SegmentationDialog, "exec", check_segmentation):
            tests._segmentation()
        tests._finish()
        self.assertFalse(tests.result_tests[0]["care_areas"]["groups"])
        self.assertEqual(tests.result_tests[1]["care_areas"]["groups"][0]["areas"][0][-1], 53)

    def test_setup_review_zoom_preserves_defect_position_and_fit(self):
        from unittest.mock import MagicMock

        dialog = CareAreasDialog()
        canvas = dialog.canvas
        px, py = canvas._to_view(0.25, 0.75)
        event = MagicMock()
        event.angleDelta.return_value.y.return_value = 120
        event.position.return_value.x.return_value = px
        event.position.return_value.y.return_value = py
        for _ in range(26):
            canvas.wheelEvent(event)
        self.assertEqual(dialog.zoom_value.currentText(), "x209")
        self.assertFalse(dialog.zoom_in_button.isEnabled())
        self.assertAlmostEqual(canvas._from_view(px, py)[0], 0.25)
        self.assertAlmostEqual(canvas._from_view(px, py)[1], 0.75)
        dialog._fit_die_view()
        self.assertEqual(canvas.view_center, (0.5, 0.5))
        self.assertEqual(canvas.zoom, 1.0)

    def test_setup_review_lot_and_klarf_map_to_same_die_position(self):
        layout = {"die_pitch_width": 5000, "die_pitch_height": 10000,
                  "diameter_um": 300000, "die_corner_stage": [0, 0]}
        lot = {"inspection_geometry": {"layout": layout}, "defects": [
            {"id": 1, "x": -3750 / 150000, "y": -2500 / 150000},
        ]}
        klarf = {"defects": [{"id": 1, "xrel": 1250, "yrel": 7500, "die_x": -1, "die_y": 0}]}
        expected = {1: {"id": 1, "x": 0.25, "y": 0.25}}
        for attachment in (lot, klarf):
            rows, positions = setup_review_positions(attachment, layout, [5000, 10000])
            self.assertEqual(positions, expected)
            self.assertAlmostEqual(rows[0]["x"], -3750 / 150000)
            self.assertAlmostEqual(rows[0]["y"], -2500 / 150000)

    def test_apply_offset_requires_mark_before_done_and_uses_microns(self):
        groups = [{"name": "CA", "areas": [[0.1, 0.2, 0.3, 0.2]]}]
        dialog = ApplyOffsetDialog(groups, [0], [5000.0, 10000.0])
        self.assertFalse(dialog.done_button.isEnabled())
        self.assertEqual(dialog.offset_x.suffix(), " um")
        dialog.offset_x.setValue(250.0)
        dialog.offset_y.setValue(-1000.0)
        dialog._mark_site()
        self.assertTrue(dialog.done_button.isEnabled())
        self.assertAlmostEqual(dialog.result_groups[0]["areas"][0][0], 0.15)
        self.assertAlmostEqual(dialog.result_groups[0]["areas"][0][1], 0.1)
        dialog._undo()
        self.assertFalse(dialog.done_button.isEnabled())
        self.assertTrue(dialog.anchor.isEnabled())

    def test_noise_box_editor_displays_microns_and_normalizes_on_finish(self):
        dialog = NoiseBoxDialog(
            [0.1, 0.2, 0.2, 0.1],
            group_names=["Array"],
            selected_group="Array",
            die_size_um=[5000.0, 10000.0],
        )
        self.assertEqual(dialog.controls[0].value(), 500.0)
        self.assertEqual(dialog.controls[1].value(), 2000.0)
        dialog.controls[2].setValue(1000.0)
        dialog.controls[3].setValue(1500.0)
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.result_box, [0.1, 0.2, 0.2, 0.15])

    def test_light_training_finish_requires_a_completed_training(self):
        dialog = LightTrainingDialog()
        dialog._complete_training_step()
        self.assertIn("Train Light", dialog.instructions.text())
        self.assertIsNone(dialog.result_state)
        dialog.state["trained"] = True
        dialog._complete_training_step()
        self.assertTrue(dialog.training_step_finished)
        self.assertIsNone(dialog.result_state)
        dialog._end()
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_light_training_does_not_require_optional_fourier_training(self):
        test = default_test(1)
        test["care_areas"]["groups"].append(
            {
                "name": "CA 1",
                "kind": "Care Area",
                "enabled": True,
                "areas": [[0.0, 0.0, 1.0, 1.0]],
            }
        )
        test["fourier_trained"] = False
        setup = TestsSetupDialog([test])

        setup._light_training()
        self.assertIs(setup.pages.currentWidget(), setup.light_training_page)
        setup.light_training_page.reject()
        self.assertIs(setup.pages.currentWidget(), setup.summary_page)

    def test_light_training_requires_fourier_only_for_an_enabled_selected_channel(self):
        test = default_test(1)
        test["care_areas"]["groups"].append(
            {
                "name": "CA 1",
                "kind": "Care Area",
                "enabled": True,
                "areas": [[0.0, 0.0, 1.0, 1.0]],
            }
        )
        test["channels"][0]["use_fourier_filter"] = True
        test["fourier_trained"] = False
        setup = TestsSetupDialog([test])

        setup._light_training()
        self.assertIn("Complete Fourier Filter Training", setup.workflow_hint.text())
        self.assertIsNone(setup.light_training_page)

        setup.tests[0]["channels"][0]["enabled"] = False
        setup._light_training()
        self.assertIs(setup.pages.currentWidget(), setup.light_training_page)
        setup.light_training_page.reject()
        self.assertIs(setup.pages.currentWidget(), setup.summary_page)

    def test_use_fourier_filter_requires_valid_training_for_each_channel(self):
        setup = TestsSetupDialog([default_test(1)])
        self.addCleanup(setup.deleteLater)
        control = setup.channel_table.cellWidget(5, 1)
        self.assertFalse(control.isEnabled())
        control.setChecked(True)
        self.assertFalse(control.isChecked())
        test = setup.tests[0]
        self.assertFalse(test["channels"][0]["use_fourier_filter"])
        test["fourier_trained"] = True
        test["fourier"]["trained"] = True
        setup._populate_channels()
        self.assertFalse(setup.channel_table.cellWidget(5, 1).isEnabled())
        test["fourier"]["boxes"] = [
            {"x": .2, "y": .2, "width": .2, "height": .2, "channels": [1, 3]}
        ]
        setup._populate_channels()
        self.assertEqual([setup.channel_table.cellWidget(5, c).isEnabled() for c in (1, 2, 3)],
                         [True, False, True])
        setup.channel_table.cellWidget(5, 1).click()
        self.assertTrue(test["channels"][0]["use_fourier_filter"])
        setup._set_value(0, "sample_rate", "2.0")
        self.assertFalse(setup.channel_table.cellWidget(5, 1).isEnabled())
        self.assertFalse(setup.channel_table.cellWidget(5, 1).isChecked())
        self.assertFalse(test["channels"][0]["use_fourier_filter"])

    def test_batch_fourier_before_light_and_imaging_mode_invalidation(self):
        test = default_test(1)
        test["fourier"]["boxes"] = [
            dict(x=.1, y=.1, width=.15, height=.2, channels=[1, 3])
        ]
        test["light_training"]["algorithm"] = "Manual"
        setup = TestsSetupDialog([test], wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(setup.deleteLater)
        setup._retrain_batch(run_light=True, run_ff=True)
        result = setup.tests[0]
        self.assertTrue(result["light_trained"] and result["light_training"]["trained"])
        self.assertTrue(result["fourier_trained"] and result["fourier"]["trained"])
        self.assertEqual({r["channel"] for r in result["fourier"]["rods"] if r["enabled"]}, {1, 3})
        setup.channel_table.cellWidget(5, 1).click()
        self.assertFalse(result["light_trained"] or result["light_training"]["trained"])
        setup._set_channel(0, "imaging_mode", "BrightField")
        self.assertFalse(result["fourier_trained"] or result["fourier"]["trained"])
        self.assertFalse(setup.channel_table.cellWidget(5, 1).isEnabled())

    def test_batch_fourier_skips_natural_arrays_and_preserves_data_on_error(self):
        natural, first, invalid = [default_test(i) for i in (1, 2, 3)]
        natural["fourier"]["options"]["naturally_filtered"] = True
        natural["light_trained"] = True
        first["fourier"]["boxes"] = [
            dict(x=.1, y=.1, width=.2, height=.2, channels=[2])
        ]
        setup = TestsSetupDialog([natural, first, invalid], wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(setup.deleteLater)
        setup.test_selection.setCurrentText("All Tests")
        with patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning:
            setup._retrain_batch(run_light=False, run_ff=True)
        warning.assert_not_called()
        self.assertIn("Test 3", setup.workflow_hint.text())
        self.assertFalse(setup.tests[1]["fourier_trained"])
        setup.tests[2]["fourier"]["boxes"] = first["fourier"]["boxes"]
        setup._retrain_batch(run_light=False, run_ff=True)
        self.assertTrue(setup.tests[0]["light_trained"])
        self.assertFalse(setup.tests[0]["fourier_trained"])
        self.assertTrue(setup.tests[1]["fourier_trained"])

    def test_light_training_active_region_entry_requires_active_die(self):
        for mode in ("Median Die", "Center Die"):
            dialog = LightTrainingDialog(focus_mode=mode)
            self.addCleanup(dialog.deleteLater)
            self.assertFalse(dialog.active_region_button.isEnabled())
            dialog.active_region_button.click()
            dialog._active_regions()
            self.assertIsNone(dialog.child_page)
        dialog = LightTrainingDialog(focus_mode="Active Die")
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.active_region_button.isEnabled())
        dialog.active_region_button.click()
        self.assertIs(dialog.pages.currentWidget(), dialog.child_page)
        self.assertFalse(dialog.child_page.isWindow())

    def test_sample_plan_screen_buttons_change_state_and_report_actions(self):
        # Choose a band containing complete dies inside the hardware exclusion.
        dialog = SamplePlanDialog({"annular_distance_um": 10000})
        self.assertEqual(
            {name for name, button in dialog.command_buttons.items() if not button.isEnabled()},
            {"Load Master Plan", "Storage Sample Plan"},
        )

        secondary = next(
            button for button in dialog.mode_buttons
            if button.text() == "Secondary Threshold"
        )
        secondary.click()
        dialog.command_buttons["Entire Wafer"].click()
        selected_count = len(dialog.state["overrides"])
        self.assertGreater(selected_count, 600)
        self.assertIn("Entire Wafer: applied Secondary Threshold", dialog.status.text())

        dialog.undo_button.click()
        self.assertEqual(dialog.state["overrides"], {})
        dialog.redo_button.click()
        self.assertEqual(len(dialog.state["overrides"]), selected_count)

        do_not_inspect = next(
            button for button in dialog.mode_buttons
            if button.text() == "Do Not Inspect"
        )
        do_not_inspect.click()
        self.assertFalse(dialog.state["edge_exclusion_enabled"])
        dialog.command_buttons["Select Outside"].click()
        self.assertFalse(dialog.state["edge_exclusion_enabled"])
        self.assertIn("Outside Die: applied Do Not Inspect", dialog.status.text())
        self.assertTrue(any(value == "Do Not Inspect" for value in dialog.state["overrides"].values()))

        secondary.click()
        dialog.command_buttons["Select Edge"].click()
        self.assertIn("Edge Die: applied Secondary Threshold", dialog.status.text())
        dialog.command_buttons["Select Inside"].click()
        secondary.click()
        self.assertIn("Inside Die: applied Secondary Threshold", dialog.status.text())

        do_not_report = next(
            button for button in dialog.mode_buttons
            if button.text() == "Do Not Report"
        )
        do_not_report.click()
        dialog.command_buttons["Apply Test Plan to Storage"].click()
        self.assertIn("Applied test plan to storage", dialog.status.text())
        self.assertEqual(dialog.state["selection_mode"], "Do Not Report")

        dialog.grid_shift_right.click()
        self.assertEqual(dialog.grid_pitch.value(), 1)
        self.assertEqual(dialog.state["grid_offset"], 0)
        self.assertFalse(dialog.grid_shift_left.isEnabled())
        self.assertFalse(dialog.grid_shift_right.isEnabled())

        dialog.grid_pitch.setValue(3)
        dialog.grid_shift_right.click()
        self.assertEqual(dialog.state["grid_offset"], 1)
        self.assertIn("shifted right; phase 2 of 3", dialog.status.text())
        dialog.grid_shift_left.click()
        self.assertEqual(dialog.state["grid_offset"], 0)
        self.assertIn("shifted left; phase 1 of 3", dialog.status.text())

        dialog.command_buttons["Store as Master Plan"].click()
        self.assertTrue(dialog.command_buttons["Load Master Plan"].isEnabled())
        dialog.grid_pitch.setValue(2)
        dialog.command_buttons["Load Master Plan"].click()
        self.assertEqual(dialog.grid_pitch.value(), 3)

        dialog.row_start.setValue(3)
        dialog.row_count_control.setValue(2)
        dialog.row_interval_control.setValue(5)
        dialog.command_buttons["Row Pattern"].click()
        self.assertEqual(dialog.state["row_offset"], 2)
        self.assertEqual(dialog.state["row_count"], 2)
        self.assertEqual(dialog.state["row_interval"], 5)
        self.assertIn("Row Pattern: applied", dialog.status.text())

        dialog.command_buttons["More..."].click()
        self.assertTrue(dialog.more_menu.isVisible())
        self.assertEqual(
            [None if a.isSeparator() else a.text() for a in dialog.more_menu.actions()],
            ["Die Inspection Pattern", None, "Toggle Legend", "Customize Colors", None,
             "Import KLARF Sample Plan"],
        )
        dialog.more_menu.close()

        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertIsNotNone(dialog.result_state)

    def test_sample_plan_right_panel_matches_the_manual_icon_groups(self):
        dialog = SamplePlanDialog(inner_die_defined=True)
        dialog.show()
        QApplication.processEvents()

        self.assertTrue(dialog.settings_panel.isVisibleTo(dialog))
        self.assertEqual(set(dialog.inspection_type_buttons), {"Full Die", "Partial Die", "Inner Die"})
        self.assertTrue(all(not button.icon().isNull() for button in dialog.mode_buttons))
        for name in (
            "Entire Wafer",
            "Edge Die",
            "Outside Die",
            "Inside Die",
            "Apply Mode to Die Rows",
            "Store as Master Plan",
            "Load Master Plan",
        ):
            self.assertFalse(dialog.command_buttons[name].icon().isNull(), name)

        dialog.inspection_type_buttons["Partial Die"].click()
        self.assertEqual(dialog.state["inspection_type"], "Partial Die")
        self.assertTrue(dialog.partial_boundary.isEnabled())
        dialog.partial_boundary.setValue(2400.0)
        self.assertEqual(dialog.state["partial_die_edge_exclusion_um"], 2400.0)

    def test_segmentation_image_grab_and_break_controls_follow_manual_gates(self):
        dialog = SegmentationDialog(wafer_ready=False)
        self.assertFalse(dialog.image_grab_button.isEnabled())
        self.assertFalse(dialog.sdi_button.isEnabled())

        setup = SegmentationSetupDialog({}, [{"name": "Logic"}])
        setup.segmentation_type.setCurrentText("Median Based Segmentation")
        with patch(
            "puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning"
        ) as warning:
            setup._add_break("X")
        warning.assert_called_once()
        self.assertEqual(setup._current()["breaks"], [])
        setup._add_break("Histogram")
        self.assertEqual(len(setup._current()["breaks"]), 1)
        setup.group_id.setValue(2)
        self.assertEqual(setup._current()["breaks"][0]["group"], 2)
        with patch(
            "puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning"
        ) as warning:
            setup._finish()
        warning.assert_called_once()
        self.assertNotEqual(setup.result(), QDialog.Accepted)

    def test_sdi_requires_measurement_and_reports_detected_pattern(self):
        dialog = SingleDieInspectionDialog({}, [{"name": "Array"}])
        dialog.image_channel.setCurrentIndex(2)
        dialog.magnifier.setChecked(True)
        dialog.magnifier_grid.setChecked(True)
        dialog.image_mode.setCurrentText("Processed Image")
        dialog.zoom.setValue(150)
        self.assertEqual(dialog.preview.channel, 3)
        self.assertTrue(dialog.preview.magnifier_grid)
        self.assertEqual(dialog.preview.image_mode, "Processed Image")
        self.assertEqual(dialog.preview.zoom, 1.5)
        dialog.table.cellWidget(0, 1).setChecked(True)
        with patch(
            "puma_ui.modules.inspection_tests.segmentation.QMessageBox.warning"
        ) as warning:
            dialog._finish()
        warning.assert_called_once()
        dialog.table.cellWidget(0, 2).setCurrentText("Force Vertical")
        dialog._measure()
        record = dialog.result_state["groups"]["Array"]
        self.assertTrue(dialog.result_state["measured"])
        self.assertEqual(record["detected_pattern_type"], "Vertical")
        self.assertGreaterEqual(record["feature_score"], 75)
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_sdi_sensitivity_and_test_summary_enable_are_independent(self):
        sensitivity = SDISensitivityDialog({}, ["Array"])
        sensitivity.table.cellWidget(0, 1).setChecked(True)
        sensitivity.table.cellWidget(0, 2).setChecked(True)
        sensitivity._finish()
        self.assertTrue(sensitivity.result_state["Array"]["run_sdi"])
        self.assertTrue(sensitivity.result_state["Array"]["run_cf_sdi"])

        test = default_test(1)
        test["care_areas"]["groups"] = [
            {"name": "Array", "kind": "CA", "enabled": True, "areas": [[0.1, 0.1, 0.5, 0.5]]}
        ]
        test["fourier_trained"] = True
        test["light_trained"] = True
        setup = TestsSetupDialog(
            [test], wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True
        )
        result_state = {
            "sites": [],
            "regions": {},
            "valid": False,
            "sdi": {
                "groups": {"Array": {"enabled": True, "feature_score": 82.0}},
                "measured": True,
                "image_box": [0.2, 0.2, 0.35, 0.35],
            },
        }
        with patch(
            "puma_ui.modules.inspection_tests.dialog.SegmentationDialog"
        ) as dialog_type:
            dialog_type.return_value.exec.return_value = QDialog.Accepted
            dialog_type.return_value.result_state = result_state
            setup._segmentation()
        self.assertFalse(setup.tests[0]["run_single_die"])

    def test_care_area_panes_are_resizable_and_require_a_ready_wafer(self):
        care = CareAreasDialog()
        self.assertEqual(care.panes.count(), 2)
        self.assertEqual(care.panes.orientation(), Qt.Horizontal)
        self.assertEqual(care.right_panes.count(), 2)
        self.assertEqual(care.right_panes.orientation(), Qt.Vertical)
        self.assertEqual(care.group_tabs.count(), 2)
        self.assertEqual(care.group_buttons["CA"].text(), "CA")
        self.assertEqual(care.more_button.text(), "More...")
        self.assertGreaterEqual(care.group_header.indexOf(care.more_button), 0)
        expected_group_positions = {
            "CA": (0, 0),
            "DCA": (0, 1),
            "ACA": (0, 2),
            "Derived": (0, 4),
            "Entire Die": (0, 6),
            "Edit": (1, 0),
            "Delete": (1, 1),
            "Cut": (1, 2),
            "Copy": (1, 3),
            "Paste": (1, 4),
            "Register": (1, 5),
            "Import": (1, 6),
        }
        for name, expected in expected_group_positions.items():
            button = care.group_buttons[name]
            row, column, _row_span, _column_span = care.group_command_grid.getItemPosition(
                care.group_command_grid.indexOf(button)
            )
            self.assertEqual((row, column), expected)
        for name in (
            "CA", "DCA", "ACA", "Derived", "Entire Die",
            "Edit", "Delete", "Cut", "Copy", "Paste", "Import",
        ):
            self.assertFalse(care.group_buttons[name].icon().isNull(), name)
        self.assertEqual(care.group_buttons["Cut"].text(), "")
        self.assertEqual(care.group_buttons["Copy"].text(), "")
        self.assertEqual(care.group_buttons["Paste"].text(), "")
        self.assertFalse(care.group_buttons["Paste"].isEnabled())
        for button, expected in ((care.promote_button, (0, 7)), (care.demote_button, (1, 7))):
            row, column, _row_span, _column_span = care.group_command_grid.getItemPosition(
                care.group_command_grid.indexOf(button)
            )
            self.assertEqual((row, column), expected)
            self.assertFalse(button.icon().isNull())
        self.assertEqual(care.zoom_value.currentText(), "x1")
        self.assertTrue(care.show_defects_action.isChecked())
        self.assertEqual(set(care.move_stage_buttons), {"Left", "Up", "Down", "Right"})
        self.assertTrue(
            all(not button.icon().isNull() for button in care.move_stage_buttons.values())
        )
        care.group_buttons["CA"].click()
        self.assertEqual(care.state["groups"][0]["kind"], "CA")
        self.assertTrue(care.canvas.drawing_enabled)
        self.assertTrue(all(not button.isEnabled() for button in care.group_buttons.values()))
        self.assertFalse(care.finish_area_button.isEnabled())
        care.start_area_button.click()
        care.canvas.set_stage_position(.6, .6)
        care.start_area_button.click()
        care.finish_area_button.click()
        care.group_buttons["Copy"].click()
        self.assertTrue(care.group_buttons["Paste"].isEnabled())
        care.zoom_value.setCurrentText("150%")
        self.assertEqual(care.zoom_value.currentText(), "x1.5")
        self.assertEqual(care.canvas.zoom, 1.5)
        self.assertLess(care.canvas._to_view(0.0, 0.0)[0], 0.0)
        care.fit_button.click()
        self.assertEqual(care.canvas.zoom, 1)
        self.assertEqual(care.zoom_value.currentText(), "x1")
        self.assertEqual(care.opacity_sliders["die_image"].orientation(), Qt.Vertical)
        care.opacity_sliders["die_image"].setValue(42)
        self.assertEqual(care.state["die_image_opacity"], 42)
        self.assertFalse(care.macro_view_action.isEnabled())
        view_action = next(
            action for action in care.view_menu_bar.actions()
            if action.text() == "View"
        )
        wafermap_action = next(
            action for action in view_action.menu().actions()
            if action.text() == "Wafermap Image"
        )
        self.assertEqual(
            [action.text() for action in wafermap_action.menu().actions()],
            ["Toggle WaferMap Image", "Acquire"],
        )
        care.acquire_macro_action.trigger()
        self.assertTrue(care.macro_view_action.isEnabled())
        self.assertTrue(care.canvas.image_acquired)
        self.assertTrue(care.canvas.macro_image_visible)
        geometry = care.canvas._view_geometry()
        care.show_image_action.trigger()
        self.assertFalse(care.canvas.show_image)
        self.assertFalse(care.opacity_sliders["die_image"].isEnabled())
        care.show_image_action.trigger()
        self.assertTrue(care.canvas.macro_image_visible)
        self.assertEqual(care.canvas._view_geometry(), geometry)
        self.assertEqual(care.opacity_sliders["die_image"].value(), 42)
        target = care.canvas.rect().center()
        x, y = care.canvas._to_view(.72, .31)
        target.setX(round(x))
        target.setY(round(y))
        expected_position = care.canvas._from_view(target.x(), target.y())
        QTest.mouseClick(care.canvas, Qt.LeftButton, Qt.ShiftModifier, target)
        self.assertAlmostEqual(
            care.canvas.stage_position[0], expected_position[0], places=2
        )
        self.assertAlmostEqual(
            care.canvas.stage_position[1], expected_position[1], places=2
        )
        care.macro_view_action.setChecked(False)
        self.assertTrue(care.canvas.image_acquired)
        self.assertFalse(care.canvas.macro_image_visible)
        care.macro_view_action.setChecked(True)
        care.show_defects_action.trigger()
        self.assertFalse(care.canvas.show_defects)
        care.center_stage_button.click()
        self.assertEqual(care.canvas.stage_position, (0.5, 0.5))

        groups_before_move = deepcopy(care.state["groups"])
        care.move_stage_buttons["Right"].click()
        self.assertEqual(care.canvas.stage_position, (0.51, 0.5))
        self.assertIn("Stage position", care.info.text())
        care.move_stage_buttons["Up"].click()
        self.assertEqual(care.canvas.stage_position, (0.51, 0.49))
        self.assertEqual(care.state["groups"], groups_before_move)

        care.canvas.set_stage_position(0.0, 0.0)
        care.move_stage_buttons["Left"].click()
        care.move_stage_buttons["Up"].click()
        self.assertEqual(care.canvas.stage_position, (0.0, 0.0))
        care.canvas.set_stage_position(1.0, 1.0)
        care.move_stage_buttons["Right"].click()
        care.move_stage_buttons["Down"].click()
        self.assertEqual(care.canvas.stage_position, (1.0, 1.0))

        tests = TestsSetupDialog(
            [default_test(1)],
            wafer_loaded=False,
            wafer_aligned=False,
            wafer_geometry_defined=True,
        )
        self.assertFalse(tests.module_buttons["Care Areas"].isEnabled())
        with patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning:
            tests._care_areas()
        warning.assert_called_once()

    def test_care_area_grow_shrink_embeds_measurement_and_commits_preview(self):
        dialog = CareAreasDialog(
            {
                "die_size_um": [1000.0, 2000.0],
                "groups": [
                    {
                        "name": "Parent CA",
                        "kind": "CA",
                        "threshold": "Default",
                        "status": "OK",
                        "enabled": True,
                        "show": True,
                        "registered": True,
                        "verified": True,
                        "areas": [[0.20, 0.20, 0.20, 0.20]],
                    }
                ],
            }
        )
        dialog.show()
        QApplication.processEvents()
        dialog.groups.selectRow(0)
        dialog._derived_group()
        editor = dialog.grow_shrink_editor

        self.assertIsNotNone(editor)
        self.assertTrue(editor.isVisibleTo(dialog))
        self.assertFalse(dialog.edit_care_area_panel.isVisible())
        self.assertTrue(dialog.workflow_help.isVisibleTo(dialog))
        self.assertEqual(set(editor.measure_buttons), {"Left", "Top", "Right", "Bottom"})
        self.assertFalse(dialog.finish_button.isEnabled())
        self.assertFalse(dialog.cancel_button.isEnabled())
        self.assertTrue(all(button.isEnabled() for button in dialog.move_stage_buttons.values()))
        self.assertTrue(all(not button.isEnabled() for button in dialog.group_buttons.values()))
        editor.control_by_side["Left"].setValue(-110.0)
        editor.control_by_side["Right"].setValue(-110.0)
        editor.control_by_side["Top"].setValue(0.0)
        editor.control_by_side["Bottom"].setValue(0.0)
        with patch(
            "puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning"
        ) as warning:
            editor.done_button.click()
        warning.assert_called_once()
        self.assertEqual(len(dialog.state["groups"]), 1)
        self.assertIs(dialog.grow_shrink_editor, editor)
        editor.control_by_side["Left"].setValue(0.0)
        editor.control_by_side["Right"].setValue(0.0)
        for side in ("Top", "Right", "Bottom"):
            editor.control_by_side[side].setValue(0.0)

        editor.measure_buttons["Left"].click()
        self.assertAlmostEqual(dialog.canvas.stage_position[0], 0.20)
        self.assertAlmostEqual(dialog.canvas.stage_position[1], 0.30)
        editor.mark_site_button.click()
        dialog.canvas.set_stage_position(0.15, 0.30)
        editor.mark_site_button.click()
        self.assertAlmostEqual(editor.margins()[0], 0.05)
        self.assertAlmostEqual(dialog.canvas.derived_preview[0][0], 0.15)
        self.assertAlmostEqual(dialog.canvas.derived_preview[0][2], 0.25)

        editor.done_button.click()
        self.assertIsNone(dialog.grow_shrink_editor)
        self.assertFalse(dialog.area_started)
        self.assertFalse(dialog.edit_care_area_panel.isVisibleTo(dialog))
        self.assertFalse(dialog.workflow_help.isVisible())
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertTrue(dialog.cancel_button.isEnabled())
        self.assertEqual(len(dialog.state["groups"]), 2)
        derived = dialog.state["groups"][1]
        self.assertEqual(derived["derived_operation"], "grow_shrink")
        self.assertEqual(derived["parents"], ["Parent CA"])
        self.assertAlmostEqual(derived["margins"][0], 0.05)
        self.assertAlmostEqual(derived["areas"][0][0], 0.15)
        self.assertAlmostEqual(derived["areas"][0][2], 0.25)

    def test_nanopoint_import_uses_marked_defects_and_real_image_metadata(self):
        defects = [
            {
                "id": 17,
                "x": 0.21,
                "y": -0.14,
                "class_code": 42,
                "marked": True,
                "image_path": "patch-17.png",
                "sem_path": "sem-17.png",
            },
            {"id": 18, "x": 0.32, "y": 0.41, "class_code": 7, "marked": True},
            {"id": 19, "x": 0.9, "y": 0.9, "marked": False},
        ]
        dialog = NanoPointImageTemplatesDialog(
            {"marked_defects": defects},
            care_area_names=["Entire Die"],
            defect_data={"name": "Attached Lot", "defects": defects},
            wafer_loaded=True,
            wafer_aligned=True,
            light_trained=True,
        )

        self.assertEqual(dialog.panes.count(), 2)
        dialog._import_marked()

        self.assertEqual(len(dialog.state["templates"]), 2)
        first = dialog.state["templates"][0]
        self.assertEqual(first["source_defect_id"], 17)
        self.assertEqual(first["class_code"], 42)
        self.assertEqual(first["location"], [0.21, -0.14])
        self.assertTrue(first["has_patch_images"])
        self.assertEqual(first["sem"]["path"], "sem-17.png")
        self.assertEqual(dialog.panes.count(), 2)
        self.assertEqual(dialog.image_splitter.count(), 2)
        self.assertEqual(dialog.golden_preview.forced_image_type, "Golden")
        self.assertFalse(dialog.image_type.isVisible())
        self.assertEqual(
            list(dialog.image_mode_buttons), ["Test", "Reference", "Difference"]
        )
        for panel in (
            dialog.template_parameters_panel,
            dialog.scores_panel,
            dialog.colors_panel,
            dialog.sem_panel,
        ):
            self.assertEqual(panel.objectName(), "npPanel")
        for name in ("Flip H", "Flip V", "Flip Both"):
            self.assertFalse(dialog.template_buttons[name].icon().isNull())
        self.assertIs(
            dialog.generic_toolbar.itemAt(0).widget(), dialog.select_source_button
        )
        self.assertIs(
            dialog.generic_toolbar.itemAt(7).widget(), dialog.cancel_button
        )
        self.assertEqual(dialog.box_target.currentText(), "Care Area")
        self.assertEqual(
            [action.text() for action in dialog.grab_button.menu().actions()],
            ["Grab Missing Images", "Re-Grab all Images"],
        )
        dialog.image_mode_buttons["Difference"].click()
        self.assertEqual(dialog.state["image_type"], "Difference")
        dialog.magnifier_button.click()
        dialog.magnifier_grid_button.click()
        self.assertTrue(dialog.state["magnifier"])
        self.assertTrue(dialog.state["magnifier_grid"])
        dialog.table.selectRow(0)
        dialog._draw_ca()
        self.assertEqual(dialog.preview.editing_box, "care_area")
        dialog._box_changed("care_area", [0.2, 0.2, 0.3, 0.4])
        self.assertEqual(dialog.state["templates"][0]["care_area"], [0.2, 0.2, 0.3, 0.4])

    def test_nanopoint_box_and_threshold_edits_preserve_grabbed_images(self):
        dialog = NanoPointImageTemplatesDialog({
            "defect_source": "demo.klarf",
            "images_grabbed": True,
            "poi_search_complete": True,
            "templates": [{
                "name": "Weak Bridge",
                "confidence": 0.93,
                "uniqueness": 0.91,
                "search_threshold": 0.75,
                "search": True,
                "class_code": 10,
                "has_patch_images": True,
            }],
        })
        dialog.table.selectRow(0)

        dialog._box_changed("care_area", [0.2, 0.2, 0.3, 0.4])
        dialog.search_threshold.setValue(0.82)

        self.assertTrue(dialog.state["images_grabbed"])
        self.assertFalse(dialog.state["poi_search_complete"])
        with patch(
            "puma_ui.modules.inspection_tests.nanopoint.QMessageBox.information"
        ):
            dialog._search_poi()
        self.assertTrue(dialog.state["poi_search_complete"])

    def test_nanopoint_zoom_transforms_image_boxes_and_pointer_coordinates_together(self):
        dialog = NanoPointImageTemplatesDialog({
            "zoom": 50,
            "templates": [{
                "name": "Weak Bridge",
                "confidence": 0.9,
                "uniqueness": 0.9,
                "search_threshold": 0.75,
                "care_area": [0.25, 0.25, 0.5, 0.5],
            }],
        })
        preview = dialog.preview
        preview.resize(400, 240)
        width = preview.width()
        height = preview.height()
        # The square image is centered, with side margins in a landscape pane.
        margin = (width - height) // 2

        self.assertEqual(
            preview._region_view_rect([0.25, 0.25, 0.5, 0.5]),
            (margin + int(height * 0.375), int(height * 0.375), int(height * 0.25), int(height * 0.25)),
        )
        self.assertEqual(preview._view_to_normalized(margin + height * 0.375, height * 0.375), (0.25, 0.25))

        dialog.state["zoom"] = 200
        self.assertEqual(
            preview._region_view_rect([0.25, 0.25, 0.5, 0.5]),
            (margin, 0, height, height),
        )
        self.assertEqual(preview._view_to_normalized(margin, 0), (0.25, 0.25))

    def test_nanopoint_sem_mode_and_blink_are_cleaned_up_on_close(self):
        original = {
            "defect_source": "demo.klarf",
            "images_grabbed": True,
            "templates": [
                {
                    "name": "SEM target",
                    "confidence": 0.9,
                    "uniqueness": 0.9,
                    "search_threshold": 0.75,
                    "has_sem_image": True,
                    "sem": {"path": "sem.png"},
                },
                {
                    "name": "Optical target",
                    "confidence": 0.9,
                    "uniqueness": 0.9,
                    "search_threshold": 0.75,
                },
            ],
        }
        snapshot = deepcopy(original)
        dialog = NanoPointImageTemplatesDialog(original)
        dialog.table.selectRow(0)
        dialog._draw_sem_care_area()
        self.assertEqual(dialog.state["image_type"], "SEM")
        self.assertTrue(dialog.state["templates"][0]["sem"]["visible"])

        dialog.table.selectRow(1)
        self.assertEqual(dialog.state["image_type"], "Test")
        self.assertFalse(dialog.state["templates"][0]["sem"]["visible"])

        dialog.blink_button.setChecked(True)
        self.assertTrue(dialog.blink_timer.isActive())
        dialog.reject()
        self.assertFalse(dialog.blink_timer.isActive())
        self.assertFalse(dialog.blink_button.isChecked())
        self.assertIsNone(dialog.result_state)
        self.assertEqual(original, snapshot)

    def test_nanopoint_accept_updates_only_the_current_test_nanopoint_state(self):
        test = default_test(1)
        test["light_trained"] = True
        setup = TestsSetupDialog(
            [test],
            wafer_loaded=True,
            wafer_aligned=True,
            wafer_geometry_defined=True,
        )
        care_before = deepcopy(setup.tests[0]["care_areas"])
        light_before = deepcopy(setup.tests[0]["light_training"])
        sample_before = deepcopy(setup.tests[0]["sample_plan"])
        result_state = deepcopy(setup.tests[0]["nano_point_templates"])
        result_state["defect_source"] = "demo.klarf"

        setup._nanopoint_templates()
        dialog = setup.nanopoint_page
        self.assertIs(setup.pages.currentWidget(), dialog)
        self.assertFalse(dialog.isWindow())
        dialog.state["defect_source"] = "demo.klarf"
        dialog.finish_button.click()
        self.assertIs(setup.pages.currentWidget(), setup.summary_page)

        self.assertEqual(setup.tests[0]["nano_point_templates"], result_state)
        self.assertEqual(setup.tests[0]["care_areas"], care_before)
        self.assertEqual(setup.tests[0]["light_training"], light_before)
        self.assertEqual(setup.tests[0]["sample_plan"], sample_before)

    def test_segmentation_requires_fourier_only_when_the_test_uses_it(self):
        test = default_test(1)
        test["care_areas"]["groups"].append(
            {
                "name": "CA 1",
                "kind": "CA",
                "enabled": True,
                "areas": [[0.1, 0.1, 0.8, 0.8]],
            }
        )
        test["light_trained"] = True
        test["fourier_trained"] = False
        setup = TestsSetupDialog([test])
        with (
            patch("puma_ui.modules.inspection_tests.dialog.SegmentationDialog") as segmentation,
            patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning,
        ):
            segmentation.return_value.exec.return_value = QDialog.Rejected
            setup._segmentation()
        warning.assert_not_called()
        segmentation.assert_called_once()

        setup.tests[0]["channels"][0]["use_fourier_filter"] = True
        with (
            patch("puma_ui.modules.inspection_tests.dialog.SegmentationDialog") as segmentation,
            patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning,
        ):
            setup._segmentation()
        warning.assert_called_once()
        segmentation.assert_not_called()

    def test_nanopoint_controls_require_light_training_and_ready_wafer(self):
        test = default_test(1)
        dialog = TestsSetupDialog(
            [test], wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True
        )
        self.assertTrue(dialog.module_buttons["NP Image\nTemplates"].isEnabled())
        with patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning:
            dialog._nanopoint_templates()
        warning.assert_called_once()

        dialog.tests[0]["light_trained"] = True
        dialog._refresh_module_buttons()
        self.assertTrue(dialog.module_buttons["NP Image\nTemplates"].isEnabled())

    def test_nanopoint_grab_images_blocks_unprepared_stage(self):
        dialog = NanoPointImageTemplatesDialog(
            {
                "defect_source": "lot.json",
                "templates": [{"name": "Target", "search": True}],
            }
        )
        with patch(
            "puma_ui.modules.inspection_tests.nanopoint.QMessageBox.warning"
        ) as warning:
            dialog._grab_images()
        warning.assert_called_once()
        self.assertFalse(dialog.state["images_grabbed"])

    def test_np_image_care_area_disallows_manual_geometry_operations(self):
        dialog = CareAreasDialog(state={
            "groups": [{
                "name": "NPI CAG 1",
                "kind": "NP Image Care Area",
                "areas": [[0.1, 0.1, 0.2, 0.2]],
                "registered": True,
                "verified": True,
                "status": "OK",
            }]
        })
        dialog.active_group = 0
        before = dialog.state["groups"][0].copy()
        with patch(
            "puma_ui.modules.inspection_tests.care_areas.QMessageBox.information"
        ) as information:
            dialog._register_group()
            dialog._verify_group()
            dialog._apply_offset()
        self.assertEqual(information.call_count, 3)
        self.assertEqual(dialog.state["groups"][0], before)

    def test_np_image_care_area_invalidates_for_optics_and_deletes_for_rotation(self):
        test = default_test(1)
        test["care_areas"]["groups"] = [{
            "name": "NPI CAG 1",
            "kind": "NP Image Care Area",
            "areas": [[0.1, 0.1, 0.2, 0.2]],
            "registered": True,
            "verified": True,
            "status": "OK",
        }]
        dialog = TestsSetupDialog([test])

        dialog._set_value(0, "speed", "Low")
        group = dialog.tests[0]["care_areas"]["groups"][0]
        self.assertTrue(group["requires_rescan"])
        self.assertIn("Invalid", group["status"])

        dialog._invalidate_np_image_care_areas(0, delete=True)
        self.assertEqual(dialog.tests[0]["care_areas"]["groups"], [])

    def test_npca_import_reads_real_inspection_steps_and_cag_names(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "device-npca.json"
            path.write_text(
                '{"inspection_steps":{"Metal 1":[{"name":"Logic"},'
                '{"name":"Memory"}],"Via 1":["Array"]}}',
                encoding="utf-8",
            )
            metadata = care_area_file_metadata(str(path))
            self.assertEqual(metadata["Metal 1"], ["Logic", "Memory"])
            self.assertEqual(metadata["Via 1"], ["Array"])

            dialog = CareAreaImportDialog("Random")
            dialog.import_type.setCurrentText("NP Design Care Area")
            dialog.path.setText(str(path))
            dialog.groups_by_step = metadata
            dialog.step.setText("Metal 1")
            dialog._populate_groups("Metal 1")

            self.assertEqual(dialog.windowTitle(), "NP Design Care Area Selection")
            self.assertEqual(dialog.browse_button.text(), "Open NPCA...")
            self.assertEqual(dialog.groups.rowCount(), 2)
            self.assertEqual(dialog.selected_groups(), ["Logic"])

    def test_imported_care_area_registration_requires_a_marked_corner(self):
        dialog = RegisterCareAreaGroupDialog()
        self.assertFalse(dialog.done_button.isEnabled())
        with patch(
            "puma_ui.modules.inspection_tests.care_areas.QMessageBox.warning"
        ) as warning:
            dialog._finish()
        warning.assert_called_once()
        self.assertIsNone(dialog.result_registration)

        dialog.site_x.setValue(0.22)
        dialog.site_y.setValue(0.31)
        dialog._mark()
        dialog._finish()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.result_registration["site"], [0.22, 0.31])

    def test_copy_fill_preserves_embedded_dont_care_area_semantics(self):
        dialog = CareAreasDialog()
        dialog._new_group("CA")
        dialog._area_added([0.1, 0.1, 0.2, 0.2])
        fill = CopyFillDialog()
        fill.count_mode.setChecked(True)
        fill.rows.setValue(2)
        fill.columns.setValue(2)

        with patch.object(fill, "exec", return_value=QDialog.Accepted), patch(
            "puma_ui.modules.inspection_tests.care_areas.CopyFillDialog", return_value=fill
        ):
            dialog._fill_settings()
        dialog.canvas.set_stage_position(.7, .7)
        dialog._fill()
        original = deepcopy(dialog.state["groups"][0]["areas"])
        self.assertEqual(len(original), 4)
        dialog.start_dca.setChecked(True)
        self.assertFalse(dialog.fill_button.isEnabled())
        for x, y in ((.52, .53), (.6, .6)):
            dialog.canvas.set_stage_position(x, y)
            dialog.start_area_button.click()
            dialog.canvas.set_stage_position(x + .04, y + .05)
            dialog.start_area_button.click()
        dialog.fill_button.click()
        areas = dialog.state["groups"][0]["areas"]
        self.assertEqual(areas[:4], original)
        self.assertEqual(len(areas), 12)
        expected = {(round(x + dx, 6), round(y + dy, 6))
                    for x, y, *_ in original for dx, dy in ((.02, .03), (.1, .1))}
        self.assertEqual({(round(a[0], 6), round(a[1], 6)) for a in areas[4:]}, expected)
        self.assertTrue(all(a[4:] == ["DCA"] for a in areas[4:]))
        dialog.fill_button.click()
        self.assertEqual(len(areas), 12)
        dialog.undo_area_button.click()
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 6)
        dialog.redo_area_button.click()
        self.assertEqual(dialog.state["groups"][0]["areas"], areas)
        dialog.finish_area_button.click()
        dialog.finish_button.click()
        self.assertEqual(dialog.result_state["groups"][0]["areas"], areas)

    def test_no_fill_is_enabled_only_for_the_most_recent_fill_result(self):
        dialog = CareAreasDialog()
        dialog._new_group("CA")
        for offset in (0.1, 0.3, 0.5):
            dialog._area_added([offset, offset, 0.08, 0.08])
        self.assertFalse(dialog.no_fill_button.isEnabled())

        dialog.fill_configuration = {
            "mode": "counts",
            "rows": 3,
            "columns": 3,
            "gap_x": 0.04,
            "gap_y": 0.04,
        }
        dialog.canvas.set_stage_position(.85, .85)
        dialog._fill()
        # The two previously drawn rectangles are independent of the 3 × 3 fill.
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 11)
        self.assertTrue(dialog.no_fill_button.isEnabled())
        areas = deepcopy(dialog.state["groups"][0]["areas"])
        dialog.no_fill_button.click()
        self.assertEqual(dialog.state["groups"][0]["areas"], areas[:2] + [areas[2], areas[-1]])

    def test_no_fill_two_sites_does_not_add_empty_undo_step(self):
        dialog = CareAreasDialog()
        dialog._new_group("CA")
        dialog._area_added([.1, .1, .1, .1])
        dialog.fill_configuration = {"mode": "counts", "rows": 2, "columns": 1}
        dialog.canvas.set_stage_position(.2, .5)
        dialog._fill()
        self.assertTrue(dialog.no_fill_button.isEnabled())
        dialog.no_fill_button.click()
        self.assertFalse(dialog.no_fill_button.isEnabled())
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 2)
        dialog.undo_area_button.click()
        self.assertEqual(len(dialog.state["groups"][0]["areas"]), 1)

    def test_no_fill_keeps_geometric_endpoints_and_supports_undo_redo(self):
        dialog = CareAreasDialog()
        dialog._new_group("CA")
        dialog._area_added([0.1, 0.12, 0.08, 0.06])
        dialog.fill_configuration = {
            "mode": "counts",
            "rows": 3,
            "columns": 4,
            "gap_x": 0.03,
            "gap_y": 0.04,
        }
        dialog.canvas.set_stage_position(.6, .6)
        dialog._fill()
        generated = deepcopy(dialog.state["groups"][0]["areas"])
        expected = [
            min(generated, key=lambda area: (area[1], area[0])),
            max(generated, key=lambda area: (area[1], area[0])),
        ]

        dialog._no_fill()

        self.assertEqual(dialog.state["groups"][0]["areas"], expected)
        self.assertFalse(dialog.no_fill_button.isEnabled())
        self.assertIn("upper-left and lower-right", dialog.info.text())
        dialog._undo()
        self.assertEqual(dialog.state["groups"][0]["areas"], generated)
        self.assertTrue(dialog.no_fill_button.isEnabled())
        dialog._redo()
        self.assertEqual(dialog.state["groups"][0]["areas"], expected)
        self.assertFalse(dialog.no_fill_button.isEnabled())

    def test_care_area_die_view_uses_distinct_simulated_chip_and_macro_images(self):
        dialog = CareAreasDialog()
        canvas = dialog.canvas
        self.assertFalse(canvas.die_image.isNull())
        self.assertTrue(canvas.macro_image.isNull())
        die_pixels = canvas.die_image.toImage()
        samples = {
            die_pixels.pixelColor(x, y).name()
            for x, y in ((80, 80), (240, 240), (590, 60), (760, 320), (280, 940), (900, 980))
        }
        self.assertGreaterEqual(len(samples), 5)

        canvas.resize(640, 520)
        canvas.show()
        QApplication.processEvents()
        live = canvas.grab().toImage().pixelColor(160, 130).name()
        canvas.show_image = False
        canvas.update()
        QApplication.processEvents()
        hidden = canvas.grab().toImage().pixelColor(160, 130).name()
        self.assertNotEqual(live, hidden)

        canvas.show_image = True
        dialog.acquire_macro_action.trigger()
        self.assertFalse(canvas.macro_image.isNull())
        canvas.update()
        QApplication.processEvents()
        macro = canvas.grab().toImage().pixelColor(160, 130).name()
        self.assertNotEqual(macro, live)

    def test_care_area_undo_refreshes_group_counts(self):
        dialog = CareAreasDialog()
        dialog._new_group("CA")
        dialog.canvas.history.append([])
        dialog._area_added([0.1, 0.1, 0.2, 0.2])
        self.assertEqual(dialog.groups.item(0, 6).text(), "1")

        dialog._undo()

        self.assertEqual(dialog.groups.rowCount(), 0)

    def test_setup_klarf_import_parses_defects_and_selects_wafer(self):
        klarf = """FileVersion 1 1;
LotID LOT-17;
WaferID W03;
DeviceID Device1;
StepID Layer1;
DefectRecordSpec 8 DEFECTID XREL YREL XINDEX YINDEX TEST CLASSCODE DSIZE;
DefectList 1
7 0.25 0.75 3 4 1 12 0.800
;
EndOfFile;
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "input.klarf"
            path.write_text(klarf, encoding="utf-8")

            from puma_ui.recipe_store import RecipeStore
            dialog = SelectDefectDataDialog(store=RecipeStore(Path(temp_dir) / "recipes.json"))
            with patch(
                "puma_ui.modules.defect_data.dialogs.QFileDialog.getOpenFileName",
                return_value=(str(path), "KLARF Files"),
            ), patch.object(
                SaveImportedLotResultDialog,
                "exec",
                return_value=QDialog.Accepted,
            ), patch.object(
                SelectImportedWaferDialog,
                "exec",
                return_value=QDialog.Accepted,
            ):
                dialog._import_klarf()

        self.assertTrue(dialog.changed)
        self.assertEqual(dialog.attached_data["wafer_id"], "W03")
        self.assertEqual(dialog.attached_data["defects"][0]["id"], 7)
        self.assertEqual(dialog.attached_data["defects"][0]["class_code"], 12)

    def test_auto_alignment_site_sequence_requires_three_corners(self):
        dialog = AutoSiteSelectionDialog()
        self.assertFalse(dialog.finish_button.isEnabled())
        self.assertIn("lower left corner of a die", dialog.instruction_label.text())
        self.assertIn("CTRL+click", dialog.instruction_label.text())
        dialog._mark_die_corner()
        self.assertIn("down one row and one die to the right", dialog.instruction_label.text())
        self.assertIn("The die corner is marked.", dialog.event_log.item(0, 0).text())
        dialog._mark_die_corner()
        self.assertFalse(dialog.finish_button.isEnabled())
        self.assertEqual(dialog.windowTitle(), "Select Second Die Corner")
        self.assertIn("upper-right corner of the first die", dialog.instruction_label.text())
        self.assertIn("Select Second Die Corner view is displayed", dialog.event_log.item(0, 0).text())
        self.assertEqual(dialog.quality_table.item(0, 1).text(), "N/A")
        self.assertEqual(dialog.quality_table.item(1, 0).text(), "")
        dialog._mark_die_corner()
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertEqual(dialog.corner_count, 3)
        self.assertEqual(dialog.windowTitle(), "Auto Site Selection")
        self.assertIn("click Finish", dialog.instruction_label.text())
        self.assertEqual(len(dialog.selected_sites), 2)
        self.assertEqual(dialog.wafer_view.selected_sites, dialog.selected_sites)
        self.assertIn("Sites 1 and 2 are marked.", dialog.event_log.item(1, 0).text())
        self.assertEqual(dialog.quality_table.item(0, 0).text(), "71.00")
        self.assertEqual(dialog.quality_table.item(1, 1).text(), "10.00")
        self.assertEqual(dialog.quality_table.item(2, 2).text(), "30.00")
        self.assertEqual(dialog.quality_table.item(3, 0).text(), "18386415")

    def test_alignment_parameters_dialog_matches_auto_site_figure(self):
        dialog = AutoSiteAlignmentParametersDialog(test_optics_defined=False)
        self.assertEqual(dialog.windowTitle(), "Alignment Parameters")
        self.assertEqual(dialog.pixel_size.currentText(), "sL915")
        self.assertEqual(dialog.channel.currentText(), "3 (Center)")
        self.assertTrue(dialog.user_defined.isChecked())
        self.assertFalse(dialog.production_optics.isEnabled())
        self.assertEqual(dialog.production_test.currentText(), "1")
        self.assertFalse(dialog.production_test.isEnabled())
        self.assertTrue(dialog.keep_center.isChecked())
        warning = next(
            label.text()
            for label in dialog.findChildren(QLabel)
            if "EDIT MAP" in label.text()
        )
        self.assertIn("Verify all test sample plans.", warning)
        self.assertIn("DSA may not work.", warning)

    def test_alignment_quality_rule_requires_every_applicable_target(self):
        scores = simulated_alignment_candidate_scores(
            3,
            DEFAULT_ALIGNMENT_QUALITY_TARGETS,
        )
        evaluation = evaluate_alignment_quality(scores, DEFAULT_ALIGNMENT_QUALITY_TARGETS)
        self.assertTrue(evaluation["qualified"])
        self.assertEqual(evaluation["passed"], 10)
        self.assertEqual(evaluation["applicable"], 10)
        self.assertIsNone(evaluation["checks"]["correlation"]["x_reg"])

        scores["sharpness"]["y_reg"] = 29.99
        evaluation = evaluate_alignment_quality(scores, DEFAULT_ALIGNMENT_QUALITY_TARGETS)
        self.assertFalse(evaluation["qualified"])
        self.assertEqual(evaluation["passed"], 9)

    def test_auto_alignment_selects_best_candidate_and_displays_threshold_result(self):
        dialog = AutoSiteSelectionDialog()
        for _ in range(3):
            dialog._mark_die_corner()

        self.assertTrue(dialog.quality_result["qualified"])
        self.assertEqual(dialog.quality_result["selected_candidate"], 3)
        self.assertEqual(dialog.quality_result["evaluation"]["passed"], 10)
        self.assertIn("PASS - 10/10", dialog.quality_status.text())
        self.assertEqual(dialog.quality_table.item(0, 0).text(), "71.00")
        self.assertEqual(dialog.candidate_quality_table.item(0, 1).text(), "N/A")
        self.assertEqual(dialog.selected_sites, [(-1560.0, 1200.0), (-560.0, 1200.0)])

    def test_auto_alignment_candidate_count_recalculates_nonoptimal_result(self):
        dialog = AutoSiteSelectionDialog()
        dialog.desired_candidates.setValue(1)
        for _ in range(3):
            dialog._mark_die_corner()

        self.assertFalse(dialog.quality_result["qualified"])
        self.assertEqual(dialog.quality_result["selected_candidate"], 1)
        self.assertIn("NOT QUALIFIED", dialog.quality_status.text())
        self.assertTrue(dialog.finish_button.isEnabled())

        dialog.desired_candidates.setValue(3)
        self.assertTrue(dialog.quality_result["qualified"])
        self.assertIn("PASS", dialog.quality_status.text())

    def test_auto_alignment_result_persists_calculated_scores_for_orientation(self):
        menu = AlignmentMenuDialog(alignment_state={"_orientation": "90"})
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.AutoSiteAlignmentParametersDialog.exec",
            return_value=QDialog.Accepted,
        ):
            menu._open_auto_site_selection()
        for _ in range(3):
            menu.die_corner_page._mark_die_corner()
        menu.die_corner_page._finish_selection()

        self.assertTrue(menu.alignment_result["qualified"])
        self.assertEqual(menu.alignment_result["status"], "Qualified")
        self.assertEqual(menu.alignment_result["site_coordinates"], [[-1560.0, 1200.0], [-560.0, 1200.0]])
        self.assertEqual(menu.alignment_result["quality"]["evaluation"]["applicable"], 10)
        self.assertIn("90", menu.alignment_result["scores"])
        self.assertNotEqual(menu.alignment_result["scores"]["90"]["uniqueness"], "-")

    def test_alignment_primary_test_optics_follow_recipe_availability(self):
        unavailable = AutoSiteAlignmentParametersDialog(test_optics_defined=False)
        self.assertFalse(unavailable.production_optics.isEnabled())
        self.assertFalse(unavailable.production_test.isEnabled())

        available = AutoSiteAlignmentParametersDialog(test_optics_defined=True)
        self.assertTrue(available.production_optics.isEnabled())
        available.production_optics.setChecked(True)
        self.assertTrue(available.production_test.isEnabled())

        interactive = AlignmentParametersDialog(test_optics_defined=True)
        self.assertTrue(interactive.production_optics.isEnabled())

    def test_df_and_bf_alignment_parameter_dialogs_match_the_manual(self):
        darkfield = AlignmentParametersDialog(test_optics_defined=False)
        self.assertEqual(darkfield.windowTitle(), "Alignment Parameters")
        self.assertEqual(darkfield.pixel_size.currentText(), "sL915")
        self.assertEqual(darkfield.channel.currentText(), "3 (Center)")
        self.assertTrue(darkfield.user_defined.isChecked())
        self.assertFalse(darkfield.production_optics.isEnabled())
        advanced = darkfield.findChild(QPushButton, "advancedOptics")
        self.assertEqual(advanced.text(), "Advanced Optics...")

        brightfield = BFAlignmentParametersDialog()
        self.assertEqual(brightfield.windowTitle(), "BF Alignment Parameters")
        self.assertTrue(brightfield.dual_mag.isChecked())
        self.assertEqual(brightfield.low_pixel.currentText(), "1.000 (10X)")
        self.assertEqual(brightfield.high_pixel.currentText(), "0.200 (50X)")
        self.assertEqual(brightfield.low_focus.value(), 0.0)
        self.assertEqual(brightfield.high_focus.value(), 0.0)
        self.assertEqual(brightfield.low_aperture.value(), 20)
        self.assertEqual(brightfield.high_aperture.value(), 20)
        self.assertEqual(brightfield.low_imaging.currentText(), "BrightField")
        self.assertFalse(brightfield.low_imaging.isEnabled())
        self.assertFalse(brightfield.high_imaging.isEnabled())
        brightfield.single_mag.setChecked(True)
        self.assertFalse(brightfield.high_mag_group.isEnabled())
        brightfield.dual_mag.setChecked(True)
        self.assertTrue(brightfield.high_mag_group.isEnabled())

    def test_qualify_with_relearn_keeps_the_new_alignment_data(self):
        menu = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "_test_optics_defined": True,
        })
        self.assertFalse(menu.qualify_button.isHidden())

        def accept_qualify(dialog):
            dialog.relearn.setChecked(True)
            dialog._accept_parameters()
            return QDialog.Accepted

        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QualifyWithTestOpticsDialog.exec",
            accept_qualify,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ) as question:
            menu._open_qualify_with_test_optics()
        self.assertIn("keep the new alignment data", question.call_args.args[2])
        self.assertTrue(menu.alignment_result["relearn"])
        self.assertTrue(menu.alignment_result["qualified"])
        self.assertEqual(menu.alignment_result["pixel_size"], "sL915")
        self.assertEqual(menu.alignment_result["alignment_channel"], "3 (Center)")
        self.assertEqual(menu.alignment_result["primary_production_test"], "1")
        self.assertEqual(menu.result(), QDialog.Accepted)

        discarded = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "_test_optics_defined": True,
        })
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QualifyWithTestOpticsDialog.exec",
            accept_qualify,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ):
            discarded._open_qualify_with_test_optics()
        self.assertIsNone(discarded.alignment_result)
        self.assertNotEqual(discarded.result(), QDialog.Accepted)

    def test_qualify_optics_source_has_no_permanent_lock_or_dead_dialog_entry(self):
        dialog = QualifyWithTestOpticsDialog()
        dialog.show()
        QApplication.processEvents()

        self.assertTrue(dialog.production_optics.isChecked())
        self.assertFalse(dialog.pixel_size.isEnabled())
        self.assertTrue(dialog.production_test.isEnabled())
        self.assertTrue(dialog.user_defined.isEnabled())
        self.assertTrue(dialog.advanced_button.isEnabled())
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.AdvancedOpticsDialog.exec",
            return_value=QDialog.Rejected,
        ) as execute:
            dialog.advanced_button.click()
        execute.assert_called_once()

        dialog.user_defined.click()
        self.assertTrue(dialog.pixel_size.isEnabled())
        self.assertFalse(dialog.production_test.isEnabled())
        self.assertTrue(dialog.advanced_button.isEnabled())

        dialog.production_optics.click()
        self.assertFalse(dialog.pixel_size.isEnabled())
        self.assertTrue(dialog.production_test.isEnabled())

    def test_opened_dialogs_do_not_lock_other_windows(self):
        from puma_ui.app import install_unlocked_windows

        install_unlocked_windows()
        dialog = QDialog()
        dialog.setWindowTitle("Unlocked")
        QTimer.singleShot(0, dialog.accept)
        result = dialog.exec()
        self.assertEqual(result, QDialog.Accepted)
        self.assertEqual(dialog.windowModality(), Qt.NonModal)
        self.assertFalse(dialog.isModal())

    def test_select_sites_window_matches_the_manual_figure(self):
        dialog = SelectAlignmentSitesDialog("DF")
        self.assertEqual(dialog.imaging_heading.text(), "DF Single Mag")
        self.assertIn("Click Mark Site", dialog.instruction_label.text())
        self.assertIn("Ctrl + Left Mouse", dialog.instruction_label.text())
        self.assertEqual(dialog.wafer_view.stage_position, (0.0, 0.0))
        self.assertEqual(dialog.cursor_x.text(), "0.00")
        self.assertEqual(dialog.site1_x.text(), "0.00")
        self.assertEqual(dialog.site2_y.text(), "0.00")
        self.assertEqual(dialog.orientation.currentText(), "Down (180 deg.)")
        self.assertEqual(dialog.orientation_status["Down"].text(), "Valid")
        self.assertTrue(dialog.same_as_first_test.isChecked())
        self.assertFalse(dialog.delete_alignment_button.isEnabled())
        self.assertEqual(dialog.settings_button.text(), "Settings...")
        self.assertTrue(dialog.alignment_order.isChecked())
        self.assertEqual(dialog.second_site1_x.text(), "0.00")
        self.assertEqual(dialog.orientation_status["Up"].text(), "Undefined")
        self.assertEqual(dialog.quality_table.item(0, 0).text(), "Uniqueness")
        self.assertEqual(dialog.mark_button.text(), "Mark Site")
        self.assertEqual(dialog.wafer_view.move_pad.step.currentText(), "10 μm")

        dialog.wafer_view.move_pad.arrow_buttons[(1, 0)].click()
        self.assertEqual(dialog.wafer_view.stage_position, (10.0, 0.0))
        dialog.wafer_view.move_pad.arrow_buttons[(0, -1)].click()
        self.assertEqual(dialog.wafer_view.stage_position, (10.0, -10.0))
        dialog.wafer_view.move_pad.step.setCurrentText("25")
        dialog.wafer_view.move_pad.arrow_buttons[(1, 0)].click()
        self.assertEqual(dialog.wafer_view.stage_position, (35.0, -10.0))
        dialog.wafer_view.move_pad.step.setCurrentText("10 μm")
        dialog.move_stage(-25.0, 0.0)
        self.assertIn("10.000", dialog.cursor_label.text())

        dialog._mark_site()
        self.assertEqual(dialog.site1_x.text(), "10.00")
        dialog.current_site_index = 1
        dialog.wafer_view.stage_position = (100.0, 10.0)
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning") as warning:
            dialog._mark_site()
        warning.assert_called_once()
        self.assertEqual(len(dialog.marked_sites), 1)

        brightfield = SelectAlignmentSitesDialog("BF", bf_dual_magnification=True)
        self.assertEqual(brightfield.imaging_heading.text(), "BF Low/High Mag")
        self.assertIn("Low Magnification", brightfield.instruction_label.text())
        self.assertIn("High Magnification", brightfield.instruction_label.text())

    def test_settings_enables_high_precision_and_prev_returns_to_site_one(self):
        dialog = SelectAlignmentSitesDialog(
            "DF",
            existing_sites=[[0.0, 0.0], [800.0, 0.0]],
        )
        dialog._next_site()
        self.assertEqual(dialog.current_site_index, 1)
        dialog._prev_site()
        self.assertEqual(dialog.current_site_index, 0)
        self.assertIn("Click Next", dialog.instruction_label.text())
        self.assertIn("Mark Site", dialog.instruction_label.text())

        def enable_high_precision(settings, *args, **kwargs):
            settings.high_precision.setChecked(True)
            settings._accept_settings()
            return QDialog.Accepted

        with patch.object(AlignmentSettingsDialog, "exec", enable_high_precision):
            dialog.settings_button.click()
        self.assertTrue(dialog.high_precision_alignment)
        self.assertIn("enabled", dialog.high_precision_status.text())
        self.assertIn("MTO", dialog.status_label.text())

    def test_existing_alignment_sites_can_be_kept_with_next(self):
        dialog = SelectAlignmentSitesDialog(
            "DF",
            existing_sites=[[-1800.0, 1200.0], [-800.0, 1200.0]],
            existing_images=["Stored first", "Stored second"],
        )
        self.assertEqual(len(dialog.marked_sites), 2)
        self.assertEqual(dialog.site_table.item(0, 3).text(), "Stored first")
        self.assertTrue(dialog.next_button.isEnabled())
        dialog._next_site()
        self.assertEqual(dialog.current_site_index, 1)
        self.assertTrue(dialog.next_button.isEnabled())
        dialog._next_site()
        self.assertTrue(dialog.aligned)

    def test_select_sites_blue_box_matches_die_corner_box(self):
        sites = SelectAlignmentSitesDialog("DF")
        corners = AlignmentMenuDialog().die_corner_page.wafer_view
        self.assertEqual(sites.wafer_view.alignment_box(400, 300, 500), corners.alignment_box(400, 300, 500))
        center_x, center_y, side = sites.wafer_view._wafer_geometry()
        left, top, width, height = sites.wafer_view.alignment_box(center_x, center_y, side)
        self.assertAlmostEqual(left + width / 2.0, center_x, delta=1)
        self.assertAlmostEqual(top + height / 2.0, center_y, delta=1)
        self.assertAlmostEqual(width / side, 0.60, delta=0.02)
        self.assertAlmostEqual(height / side, 0.34, delta=0.02)
        self.assertTrue(sites.wafer_view.stage_inside_alignment_box(0.0, 0.0))

    def test_derivative_reselection_returns_to_the_old_die_origin(self):
        parameters = AlignmentParametersDialog(reselection=True)
        self.assertEqual(parameters.windowTitle(), "Alignment Parameters")
        self.assertEqual(parameters.pixel_size.currentText(), "sL915")
        self.assertEqual(parameters.channel.currentText(), "3 (Center)")
        self.assertFalse(parameters.user_defined.isChecked())
        self.assertTrue(parameters.production_optics.isChecked())
        self.assertFalse(parameters.relearn.isChecked())
        self.assertEqual(parameters.production_test.currentText(), "1")
        self.assertTrue(parameters.production_test.isEnabled())
        parameters.user_defined.setChecked(True)
        self.assertFalse(parameters.production_test.isEnabled())

        sites = SelectAlignmentSitesDialog(
            "DF",
            existing_sites=[[-1800.0, 1200.0], [-800.0, 1200.0]],
            derivative_reselection=True,
            old_die_origin=(-2400.0, 800.0),
            old_die_corner=(-1800.0, 1200.0),
        )
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.DerivedSiteSelectionDialog.exec",
            return_value=QDialog.Accepted,
        ):
            sites._align_sites()
        self.assertEqual(sites.derivative_reference, "Select Die Origin")
        self.assertEqual(sites.wafer_view.stage_position, (-2400.0, 800.0))
        image = sites.die_corner_image
        self.assertIsNotNone(image)
        self.assertTrue(image.isVisible())
        self.assertFalse(image.isModal())
        self.assertEqual(image.windowTitle(), "Low Mag Die Corner Image")
        self.assertEqual(image.zoom.currentText(), "100")
        before = image.image_view.crosshair_position[0]
        sites.move_stage(30.0, 0.0)
        self.assertGreater(image.image_view.crosshair_position[0], before)
        sites._mark_site()
        self.assertTrue(sites.derivative_origin_reselected)
        self.assertEqual(len(sites.marked_sites), 2)
        self.assertAlmostEqual(sites.reselected_origin[0], -2370.0)
        self.assertAlmostEqual(sites.reselected_origin[1], 800.0)
        sites._finish_sites()
        self.assertEqual(sites.result(), QDialog.Accepted)

        menu = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
            "die_origin": [-2400.0, 800.0],
            "_derivative": True,
        })

        def accept_parameters(dialog):
            self.assertTrue(dialog.reselection)
            self.assertFalse(dialog.relearn.isChecked())
            return QDialog.Accepted

        def accept_sites(dialog):
            dialog.derivative_origin_reselected = True
            dialog.derivative_reference = "Select Die Origin"
            dialog.apply_site_offset = False
            dialog.reselected_origin = (-2370.0, 800.0)
            return QDialog.Accepted

        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.AlignmentParametersDialog.exec",
            accept_parameters,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.SelectAlignmentSitesDialog.exec",
            accept_sites,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.AlignmentImagingModeDialog.exec",
        ) as imaging:
            menu._open_select_sites()
        imaging.assert_not_called()
        self.assertTrue(menu.alignment_result["derivative_origin_reselected"])
        self.assertEqual(menu.alignment_result["derivative_reference"], "Select Die Origin")
        self.assertEqual(menu.alignment_result["die_origin"], [-2370.0, 800.0])
        self.assertEqual(menu.alignment_result["pixel_size"], "sL915")
        self.assertEqual(menu.alignment_result["primary_production_test"], "1")
        self.assertFalse(menu.alignment_result["relearn"])
        self.assertEqual(menu.result(), QDialog.Accepted)

    def test_alignment_site_outside_blue_box_is_rejected(self):
        dialog = SelectAlignmentSitesDialog("DF")
        dialog.wafer_view.stage_position = (120000.0, 0.0)
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning") as warning:
            dialog._mark_site()
        warning.assert_called_once()
        self.assertEqual(dialog.marked_sites, [])

    def test_darkfield_rejects_bow_tie_and_array_corners(self):
        from puma_ui.modules.wafer_alignment.dialogs import alignment_site_verdict

        accepted, guidance = alignment_site_verdict("Random geometry corner", "DF")
        self.assertTrue(accepted)
        self.assertIn("recommended", guidance)
        rejected, message = alignment_site_verdict("Bow-tie (DSW)", "DF")
        self.assertFalse(rejected)
        self.assertIn("Darkfield", message)
        self.assertTrue(alignment_site_verdict("Bow-tie (DSW)", "BF")[0])
        self.assertFalse(alignment_site_verdict("Array corner", "DF")[0])

        dialog = SelectAlignmentSitesDialog("DF")
        dialog.wafer_view.stage_position = (-1800.0, 1200.0)
        dialog.site_pattern.setCurrentText("Bow-tie (DSW)")
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning") as warning:
            dialog._mark_site()
        warning.assert_called_once()
        self.assertEqual(dialog.marked_sites, [])
        dialog.site_pattern.setCurrentText("Random geometry corner")
        dialog._mark_site()
        self.assertEqual(len(dialog.marked_sites), 1)
        self.assertEqual(dialog.site_patterns[0], "Random geometry corner")

    def test_alignment_actions_follow_recipe_prerequisites(self):
        new_recipe = AlignmentMenuDialog(alignment_state={})
        self.assertTrue(new_recipe.align_wafer_button.isEnabled())
        self.assertTrue(new_recipe.set_optics_button.isEnabled())
        self.assertTrue(new_recipe.qualify_button.isEnabled())
        self.assertTrue(new_recipe.manual_button.isEnabled())
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning") as warning:
            new_recipe._align_wafer()
            new_recipe._set_optics_and_retrain()
            new_recipe._open_qualify_with_test_optics()
            new_recipe._open_manual_alignment()
        self.assertEqual(warning.call_count, 4)

        existing = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "_test_optics_defined": True,
            "_manual_alignment_enabled": True,
            "_alignment_failed": True,
        })
        self.assertTrue(existing.align_wafer_button.isEnabled())
        self.assertTrue(existing.qualify_button.isEnabled())
        self.assertTrue(existing.manual_button.isEnabled())

    def test_registration_failure_offers_die_origin_only_when_manual_alignment_is_enabled(self):
        def fail_registration(dialog):
            dialog.simulate_registration_failure.setChecked(True)
            return QDialog.Accepted

        disabled = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "_manual_alignment_enabled": False,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
        ) as question, patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning",
        ) as warning:
            disabled._align_wafer()
        question.assert_not_called()
        self.assertEqual(warning.call_args.args[1], "Alignment Failed")
        self.assertIn("did not match the die corner image", warning.call_args.args[2])
        self.assertIsNone(disabled.alignment_result)

        enabled = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "_manual_alignment_enabled": True,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ) as question, patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning",
        ) as warning:
            enabled._align_wafer()
        self.assertEqual(question.call_args.args[1], "Registration Failed")
        self.assertIn("manually selecting the die corner", question.call_args.args[2])
        self.assertEqual(warning.call_args.args[1], "Alignment Failed")
        self.assertIsNone(enabled.alignment_result)

        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ), patch.object(LowMagDieCornerImageDialog, "exec", return_value=QDialog.Accepted):
            enabled._align_wafer()
        self.assertTrue(enabled.alignment_result["aligned"])
        self.assertTrue(enabled.alignment_result["manual_registration"])
        self.assertNotIn("temporary_alignment", enabled.alignment_result)
        self.assertEqual(enabled.result(), QDialog.Accepted)

    def test_registration_die_origin_is_stored_for_the_rest_of_the_lot(self):
        from puma_ui.modules.run_control.models import (
            clear_temporary_alignment,
            current_temporary_alignment,
            recipe_alignment_without_temporary,
        )

        def fail_registration(dialog):
            dialog.simulate_registration_failure.setChecked(True)
            return QDialog.Accepted

        def mark_origin(dialog):
            dialog.marked_position = (40.0, 22.0)
            return QDialog.Accepted

        clear_temporary_alignment()
        held = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
            "_manual_alignment_enabled": True,
            "_temporary_alignment_enabled": False,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ), patch.object(LowMagDieCornerImageDialog, "exec", mark_origin):
            held._align_wafer()
        self.assertNotIn("temporary_die_origin", held.alignment_result)
        self.assertIsNone(current_temporary_alignment())

        def yes_failed(dialog):
            seen["title"] = dialog.windowTitle()
            seen["text"] = " ".join(label.text() for label in dialog.findChildren(QLabel))
            seen["countdown"] = dialog.countdown.text()
            dialog.choice = "yes"
            return QDialog.Accepted

        def no_failed(dialog):
            dialog.choice = "no"
            return QDialog.Accepted

        seen = {}
        declined = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "_manual_alignment_enabled": True,
            "_temporary_alignment_enabled": True,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog.exec",
            no_failed,
        ), patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.warning",
        ) as warning, patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
        ) as question:
            declined._align_wafer()
        question.assert_not_called()
        self.assertEqual(warning.call_args.args[1], "Alignment Failed")
        self.assertIsNone(current_temporary_alignment())

        cancelled = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "_manual_alignment_enabled": True,
            "_temporary_alignment_enabled": True,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog.exec",
            yes_failed,
        ), patch.object(AutoSiteAlignmentParametersDialog, "exec", return_value=QDialog.Rejected):
            cancelled._align_wafer()
        self.assertIn("cancelled", cancelled.windowTitle().lower())
        self.assertIsNone(current_temporary_alignment())

        stored = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
            "_manual_alignment_enabled": True,
            "_temporary_alignment_enabled": True,
        })
        with patch.object(AlignmentRunDialog, "exec", fail_registration), patch(
            "puma_ui.modules.run_control.dialogs.AlignmentFailedDialog.exec",
            yes_failed,
        ), patch.object(AutoSiteAlignmentParametersDialog, "exec", return_value=QDialog.Accepted):
            stored._align_wafer()
        self.assertEqual(seen["title"], "Alignment Failed")
        self.assertIn("Alignment failed with registration error.", seen["text"])
        self.assertIn("Temporary Manual Alignment", seen["text"])
        self.assertIn("next wafer in the lot", seen["text"])
        self.assertIn("20 seconds", seen["countdown"])
        self.assertEqual(stored.alignment_result["pixel_size"], "sL915")
        self.assertEqual(stored.alignment_result["alignment_channel"], "3 (Center)")
        self.assertEqual(stored.alignment_result["optics_to_use"], "User defined")
        self.assertTrue(stored.alignment_result["keep_old_wafer_center"])
        self.assertIn("Alignment screen", stored.windowTitle())
        self.assertNotEqual(stored.result(), QDialog.Accepted)
        self.assertEqual(stored.alignment_result["site_coordinates"], [[-1800.0, 1200.0], [-800.0, 1200.0]])
        saved = recipe_alignment_without_temporary(stored.alignment_result)
        self.assertNotIn("temporary_alignment", saved)
        self.assertEqual(saved["site_coordinates"], [[-1800.0, 1200.0], [-800.0, 1200.0]])
        runtime = current_temporary_alignment()
        self.assertEqual(runtime["pixel_size"], "sL915")
        self.assertEqual(runtime["channel"], "3 (Center)")
        self.assertEqual(runtime["source"], "temporary_manual_alignment")
        self.assertTrue(runtime["alignment_image_saved"])
        self.assertTrue(runtime["keep_old_wafer_center"])
        clear_temporary_alignment()

    def test_manual_alignment_alert_uses_stored_sites_and_keeps_the_first_site(self):
        menu = AlignmentMenuDialog(alignment_state={
            "sites_defined": True,
            "mode": "DF",
            "site_coordinates": [[-1800.0, 1200.0], [-800.0, 1200.0]],
            "site_images": ["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)"],
            "_manual_alignment_enabled": True,
            "_alignment_failed": True,
        })
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ) as question:
            menu._open_manual_alignment()
        self.assertEqual(question.call_args.args[1], "Manual Alignment")
        self.assertIn("will not be saved to the inspection file", question.call_args.args[2])
        self.assertIn("Do you want to proceed?", question.call_args.args[2])
        self.assertIsNone(menu.alignment_result)

        dialog = SelectAlignmentSitesDialog(
            "DF",
            existing_sites=[[-1800.0, 1200.0], [-800.0, 1200.0]],
            existing_images=["Sim Cross Mark 1 (DF)", "Sim Cross Mark 2 (DF)"],
            manual_alignment=True,
        )
        self.assertEqual(dialog.wafer_view.stage_position, (-1800.0, 1200.0))
        dialog._next_site()
        self.assertEqual(dialog.current_site_index, 1)
        self.assertEqual(dialog.marked_sites[0], (-1800.0, 1200.0))
        self.assertEqual(dialog.wafer_view.stage_position, (-800.0, 1200.0))
        dialog.current_site_index = 0
        dialog._set_stage_position(-1800.0, 1200.0)
        dialog._mark_site()
        self.assertEqual(dialog.current_site_index, 1)
        self.assertFalse(dialog.sites_changed)
        dialog._next_site()
        self.assertTrue(dialog.aligned)
        self.assertIn("Click Finish", dialog.instruction_label.text())

    def test_auto_site_reselection_uses_the_existing_sites_prompt(self):
        dialog = AlignmentMenuDialog(alignment_state={"sites_defined": True})
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ) as question:
            dialog._open_auto_site_selection()
        question.assert_called_once()
        self.assertEqual(question.call_args.args[1], "Select Alignment Sites")
        self.assertIn("Old Die Origin", question.call_args.args[2])
        self.assertIn("Do you want to proceed?", question.call_args.args[2])
        self.assertIsNone(dialog.alignment_result)

    def test_new_alignment_does_not_show_existing_site_warning(self):
        dialog = AlignmentMenuDialog(alignment_state={})
        with patch("puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question") as question, patch(
            "puma_ui.modules.wafer_alignment.dialogs.AutoSiteAlignmentParametersDialog.exec",
            return_value=QDialog.Rejected,
        ):
            dialog._open_auto_site_selection()
        question.assert_not_called()

    def test_existing_alignment_reselection_honors_cancel(self):
        dialog = AlignmentMenuDialog(alignment_state={"sites_defined": True})
        with patch(
            "puma_ui.modules.wafer_alignment.dialogs.QMessageBox.question",
            return_value=QMessageBox.No,
        ) as question:
            dialog._open_select_sites()
        question.assert_called_once()
        self.assertIsNone(dialog.alignment_result)

    def test_die_pitch_uses_one_low_mag_and_three_high_mag_sites(self):
        dialog = WaferMapSiteSelectionDialog("die_pitch", 5000.0, 6000.0)
        self.assertEqual(dialog._total_required_sites(), 4)
        self.assertFalse(dialog.canvas.show_partial_die_grid)
        self.assertIn("first low-mag site", dialog.detailed_instructions.text())
        dialog._mark_site()
        self.assertTrue(dialog.canvas.show_partial_die_grid)
        self.assertIn("partial grid", dialog.detailed_instructions.text())
        self.assertTrue(dialog.next_button.isEnabled())
        self.assertFalse(dialog.finish_button.isEnabled())
        for _ in range(3):
            dialog._mark_site()
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertEqual(dialog.mark_count, 4)
        dialog._go_back()
        self.assertEqual(dialog.mark_count, 3)
        self.assertFalse(dialog.finish_button.isEnabled())
        self.assertTrue(dialog.canvas.show_partial_die_grid)
        dialog._mark_site()
        dialog._finish_selection()
        self.assertEqual(dialog.result(), QDialog.Accepted)

        page = WaferMapSetupDialog()

        def accept_pitch(values):
            values.use_die_pitch.setChecked(True)
            values.x_pitch.setValue(5100.0)
            values.y_pitch.setValue(16600.0)
            return QDialog.Accepted

        class AcceptedSites:
            def __init__(self, mode, width, height, parent=None):
                self.mode = mode

            def exec(self):
                return QDialog.Accepted

        with patch.object(SpecifyDieValuesDialog, "exec", accept_pitch), patch(
            "puma_ui.modules.wafer_map.dialog.WaferMapSiteSelectionDialog",
            AcceptedSites,
        ):
            page._open_die_values()
        self.assertEqual(page.windowTitle(), "Wafermap View")
        self.assertTrue(page.die_pattern_defined)
        self.assertEqual(page.die_value_mode, "die_pitch")
        self.assertEqual(page.die_pitch_width, 5100.0)
        self.assertEqual(page.die_pitch_height, 16600.0)
        self.assertFalse(page.site_selection_active)
        host = QWidget()
        host.current_recipe = {"alignment": {"die_corner": [4000.0, -2500.0]}}
        anchored = WaferMapSetupDialog(host)

        def accept_anchored(values):
            values.use_die_pitch.setChecked(True)
            values.x_pitch.setValue(15000.0)
            values.y_pitch.setValue(15000.0)
            return QDialog.Accepted

        with patch.object(SpecifyDieValuesDialog, "exec", accept_anchored):
            anchored._open_die_values()
        self.assertEqual(anchored.wafer_canvas.die_corner_stage, (4000.0, -2500.0))
        anchored.wafer_canvas.resize(700, 700)
        columns, rows = die_grid_dimensions(15000.0, 15000.0)
        cell_w = 700 * 15000.0 / 300000.0
        cell_h = cell_w
        origin_col, origin_row = anchored.wafer_canvas.origin_die
        grid_x, grid_y = anchored.wafer_canvas._grid_origin(0, 0, 700, cell_w, cell_h, columns, rows)
        corner_x, corner_y = anchored.wafer_canvas._screen_from_stage(4000.0, -2500.0)
        self.assertAlmostEqual(grid_x + origin_col * cell_w, corner_x, delta=1.5)
        self.assertAlmostEqual(grid_y + origin_row * cell_h, corner_y, delta=1.5)

    def test_wafer_map_uses_three_low_mag_and_three_high_mag_sites(self):
        dialog = WaferMapSiteSelectionDialog("wafer_map")
        self.assertEqual(dialog._total_required_sites(), 6)
        self.assertEqual(dialog.pitch_width_label.text(), "")
        self.assertEqual(dialog.pitch_height_label.text(), "")
        self.assertFalse(dialog.canvas.show_partial_die_grid)
        self.assertEqual(dialog.step_instruction.text(), "Select the first low mag site.")
        dialog._mark_site()
        self.assertFalse(dialog.canvas.show_partial_die_grid)
        self.assertEqual(dialog.low_site_labels[0][0].text(), "-71453.063")
        self.assertEqual(dialog.low_site_labels[0][1].text(), "66000.750")
        dialog._mark_site()
        self.assertTrue(dialog.canvas.show_partial_die_grid)
        self.assertEqual(dialog.pitch_width_label.text(), "6977.094")
        self.assertEqual(dialog.pitch_height_label.text(), "10069.812")
        self.assertEqual(dialog.low_site_labels[1][0].text(), "-64475.969")
        self.assertEqual(dialog.low_site_labels[1][1].text(), "55930.938")
        self.assertEqual(dialog.step_instruction.text(), "Select the third low mag site.")
        self.assertIn("lowermost-right", dialog.detailed_instructions.text())
        self.assertIn("Mark Site", dialog.detailed_instructions.text())
        focus = dialog.canvas._focus_point(dialog.canvas.layout_geometry())
        third = dialog.canvas.layout_geometry()["selection_points"][2]
        self.assertEqual(focus, third)
        dialog._mark_site()
        self.assertTrue(dialog.canvas.high_magnification)
        self.assertEqual(
            dialog.canvas._focus_point(dialog.canvas.layout_geometry()),
            dialog.canvas.layout_geometry()["selection_points"][0],
        )
        self.assertEqual(dialog.step_instruction.text(), "Select the first high mag site.")
        self.assertFalse(dialog.finish_button.isEnabled())
        for _ in range(2):
            dialog._mark_site()
        self.assertFalse(dialog.finish_button.isEnabled())
        dialog._mark_site()
        self.assertTrue(dialog.finish_button.isEnabled())
        self.assertFalse(dialog.canvas.high_magnification)
        self.assertEqual(
            dialog.step_instruction.text(),
            "If you wish to correct the die corner – mark it, else select Finish.",
        )
        dialog._mark_site()
        self.assertTrue(dialog.die_corner_marked)
        self.assertIn("X:", dialog.offset_value.text())
        self.assertFalse(dialog.mark_button.isEnabled())
        self.assertTrue(dialog.finish_button.isEnabled())

        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.Cancel,
        ) as warning, patch.object(dialog, "reject") as reject:
            dialog._cancel_selection()
            self.assertEqual(warning.call_args.args[1], "Puma 9xxx -- Msg 4002003BH (1073872955)")
            self.assertEqual(warning.call_args.args[2], "Discard new die values?")
            reject.assert_not_called()
            warning.return_value = QMessageBox.Ok
            dialog._cancel_selection()
            reject.assert_called_once()

        page = WaferMapSetupDialog()

        def accept_wafer_map(values):
            values.use_wafer_map.setChecked(True)
            return QDialog.Accepted

        with patch.object(SpecifyDieValuesDialog, "exec", accept_wafer_map), patch(
            "puma_ui.modules.wafer_map.dialog.WaferMapSiteSelectionDialog",
        ) as sites_dialog:
            page._open_die_values()
        sites_dialog.assert_not_called()
        self.assertTrue(page.site_selection_active)
        self.assertFalse(page.die_pattern_defined)
        self.assertFalse(page.site_footer.isHidden())
        self.assertTrue(page.left_rail.isHidden())
        page.wafer_canvas.resize(640, 640)
        screen = page.wafer_canvas._screen_from_stage(10000.0, -5000.0)
        stage = page.wafer_canvas._stage_from_screen(*screen)
        self.assertAlmostEqual(stage[0], 10000.0, delta=1.0)
        self.assertAlmostEqual(stage[1], -5000.0, delta=1.0)

        class FakeCamera:
            def __init__(self):
                self.x = None
                self.y = None
                self.stage_position_changed = None
                self._reporting_stage = False

            def apply_stage(self, x_value, y_value):
                self.x = float(x_value)
                self.y = float(y_value)
                if callable(self.stage_position_changed) and not self._reporting_stage:
                    self._reporting_stage = True
                    try:
                        self.stage_position_changed(self.x, self.y)
                    finally:
                        self._reporting_stage = False

        camera = FakeCamera()
        page.attach_camera(camera)
        page.set_stage_position(-71453.063, 66000.750)
        self.assertEqual((camera.x, camera.y), (-71453.063, 66000.750))
        page._mark_current_site()
        self.assertEqual(page.site_low_labels[0][0].text(), "-71453.063")
        self.assertEqual(page.site_low_labels[0][1].text(), "66000.750")
        self.assertFalse(page.wafer_canvas.show_partial_die_grid)
        camera.apply_stage(-64475.969, 55930.938)
        self.assertEqual(page.stage_position, (-64475.969, 55930.938))
        page._mark_current_site()
        self.assertTrue(page.wafer_canvas.show_partial_die_grid)
        self.assertEqual(page.site_pitch_width.text(), "6977.094")
        self.assertEqual(page.site_pitch_height.text(), "10069.812")
        self.assertEqual(page.stage_position, page._predicted_third_site())
        self.assertEqual(page.site_instruction.text(), "Select the third low mag site.")
        page._mark_current_site()
        self.assertTrue(page.wafer_canvas.high_magnification)
        self.assertEqual(page.stage_position, page.marked_points[0])
        self.assertEqual(page.site_instruction.text(), "Select the first high mag site.")
        self.assertFalse(page.site_finish_button.isEnabled())
        for _ in range(2):
            page._mark_current_site()
        self.assertFalse(page.site_finish_button.isEnabled())
        page._mark_current_site()
        self.assertTrue(page.site_finish_button.isEnabled())
        self.assertFalse(page.wafer_canvas.high_magnification)
        self.assertEqual(
            page.site_instruction.text(),
            "If you wish to correct the die corner – mark it, else select Finish.",
        )
        page.set_stage_position(page.marked_points[0][0] + 12.5, page.marked_points[0][1] - 4.0)
        page._mark_current_site()
        self.assertTrue(page.die_corner_marked)
        self.assertIn("X: 12.500", page.site_offset_value.text())
        self.assertFalse(page.site_mark_button.isEnabled())
        page._finish_site_selection()
        self.assertFalse(page.site_selection_active)
        self.assertTrue(page.die_pattern_defined)
        self.assertEqual(page.die_value_mode, "wafer_map")
        self.assertAlmostEqual(page.die_pitch_width, 6977.094, places=3)
        self.assertAlmostEqual(page.die_pitch_height, 10069.812, places=3)
        self.assertEqual(page.wafer_canvas.die_corner_stage, (-71453.063, 66000.750))
        self.assertIn("6977.094", page.die_pitch_value.text())
        self.assertIn("10069.812", page.die_pitch_value.text())
        self.assertIn("Number of Die on Wafer:", page.number_die_label.text())
        self.assertFalse(page.number_die_label.text().rstrip().endswith(" 0"))
        self.assertIn("mm", page.wafer_diameter_label.text())
        self.assertFalse(page.left_rail.isHidden())

        discarded = WaferMapSetupDialog()
        with patch.object(SpecifyDieValuesDialog, "exec", accept_wafer_map):
            discarded._open_die_values()
        with patch(
            "puma_ui.modules.wafer_map.dialog.QMessageBox.warning",
            return_value=QMessageBox.Cancel,
        ) as warning:
            discarded._cancel_site_selection()
            self.assertEqual(warning.call_args.args[1], "Puma 9xxx -- Msg 4002003BH (1073872955)")
            self.assertEqual(warning.call_args.args[2], "Discard new die values?")
            self.assertTrue(discarded.site_selection_active)
            warning.return_value = QMessageBox.Ok
            discarded._cancel_site_selection()
        self.assertFalse(discarded.site_selection_active)
        self.assertFalse(discarded.die_pattern_defined)
        self.assertIn("discarded", discarded.windowTitle())

    def test_wafer_map_site_grid_is_centered_and_clipped_to_the_wafer(self):
        canvas = WaferMapSiteCanvas()
        canvas.resize(820, 760)
        geometry = canvas.layout_geometry()
        wafer_x, wafer_y, wafer_width, wafer_height = geometry["wafer"]
        center_x, center_y = geometry["center"]
        cell_width, cell_height = geometry["cell"]

        self.assertAlmostEqual(center_x, wafer_x + wafer_width / 2, delta=1)
        self.assertAlmostEqual(center_y, wafer_y + wafer_height / 2, delta=1)
        self.assertLessEqual(min(geometry["x_lines"]), wafer_x + cell_width)
        self.assertGreaterEqual(max(geometry["x_lines"]), wafer_x + wafer_width - cell_width)
        self.assertLessEqual(min(geometry["y_lines"]), wafer_y + cell_height)
        self.assertGreaterEqual(max(geometry["y_lines"]), wafer_y + wafer_height - cell_height)

        first, second, third = geometry["selection_points"]
        self.assertAlmostEqual(second[0] - first[0], cell_width)
        self.assertAlmostEqual(second[1] - first[1], cell_height)
        self.assertGreater(third[0], center_x)
        self.assertGreater(third[1], center_y)
        for point_x, point_y in geometry["selection_points"]:
            distance_squared = (point_x - center_x) ** 2 + (point_y - center_y) ** 2
            self.assertLess(distance_squared, geometry["radius"] ** 2)

    def test_new_inspection_discards_cached_setup_and_centers_shared_stage(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        self.addCleanup(stage_link.set_wafer_diameter_um, stage_link.wafer_diameter_um())
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        previous = window.current_recipe
        previous["alignment"] = {"sites_defined": True}
        previous["lot_plan"] = {"assignments": {"1": [1]}}
        window.wafer_runtime_state.update(
            wafer_loaded=True, wafer_aligned=True, required_orientation="90",
            wafer_source_port=1, wafer_source_slot=2, slot_states={1: {2: "Aligned"}},
        )
        window.open_alignment_menu()
        alignment = window.workspace_pages["alignment"]
        alignment.alignment_result = {"aligned": True, "sites_defined": True}
        alignment_camera = alignment._show_image_display_window()
        page = window.open_wafer_map()
        page.set_wafer_context(diameter_mm=200)
        page._apply_die_values("wafer_map", 5000, 8000)
        page._apply_scribe_lines(90, 120)
        window.open_image_display()
        camera = window.image_display_window
        camera.apply_stage(24000, -45000)
        camera.set_scribe_view(True)
        window.focus_offset_spin.setValue(3)
        self.assertTrue(window._effective_wafer_map_state()["die_pattern_defined"])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), patch.object(
            QMessageBox, "exec", return_value=QMessageBox.Ok
        ):
            self.assertTrue(window.new_inspection())
        self.assertNotEqual(previous["id"], window.current_recipe["id"])
        self.assertNotIn("lot_plan", window.current_recipe)
        self.assertFalse(window._effective_alignment_state())
        self.assertFalse(window._effective_wafer_map_state())
        self.assertFalse(window._tests_setup_ready)
        self.assertEqual(window._current_toolbar_optics(), window._default_toolbar_optics)
        self.assertTrue(window.wafer_runtime_state["wafer_loaded"])
        self.assertFalse(window.wafer_runtime_state["wafer_aligned"])
        self.assertEqual(window.wafer_runtime_state["slot_states"][1][2], "Loaded")
        self.assertEqual(window.wafer_runtime_state["required_orientation"], "180")
        self.assertEqual(stage_link.current_stage(), (0, 0))
        self.assertEqual(stage_link.wafer_diameter_um(), 300000)
        self.assertEqual(page.stage_position, (0, 0))
        self.assertFalse(alignment_camera.isVisible())
        self.assertEqual(alignment_camera.viewport.stage_x, 0)
        self.assertEqual(alignment_camera.viewport.stage_y, 0)
        self.assertEqual(window.image_display_window.x_edit.text(), "0.000")
        self.assertEqual(window.image_display_window.y_edit.text(), "0.000")
        self.assertFalse(window.image_display_window.viewport.scribe_view)
        fresh = window.open_wafer_map()
        page.accept()
        self.assertIs(window.workspace_pages["wafer_map"], fresh)
        self.assertEqual(fresh.stage_position, (0, 0))
        self.assertFalse(fresh.die_pattern_defined)
        self.assertFalse(fresh.scribe_lines_defined)
        self.assertFalse(window.current_recipe.get("wafer_map"))
        window.image_display_window.hide()

    def test_cancel_new_inspection_preserves_stage_and_live_map(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        page = window.open_wafer_map()
        page._apply_die_values("wafer_map", 5000, 8000)
        page.set_stage_position(12000, 32000)
        previous = window.current_recipe
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.Cancel):
            self.assertFalse(window.new_inspection())
        self.assertIs(window.current_recipe, previous)
        self.assertIs(window.workspace_pages["wafer_map"], page)
        self.assertTrue(page.die_pattern_defined)
        self.assertEqual(stage_link.current_stage(), (12000, 32000))

    def test_mark_site_grid_has_no_scribe_streets_until_finish(self):
        from puma_ui.modules import stage_link

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 10000, 10000)
        page._apply_scribe_lines(80, 90)
        page.marked_points = [(1200, 2300), (16200, 17300)] * 3
        page._finish_site_selection()
        canvas = page.wafer_canvas
        self.assertFalse(page.result_state()["scribe_lines_defined"])
        self.assertEqual((canvas.scribe_x, canvas.scribe_y), (0, 0))

        def edge_color():
            image = canvas.grab().toImage()
            x, y, side = canvas._wafer_geometry()
            w = side * 15000 / canvas.diameter
            gx, gy = canvas._grid_origin(x, y, side, w, w, 20, 20)
            return image.pixelColor(round(gx + 12*w), round(gy + 11.5*w)).name()

        self.assertEqual(edge_color(), "#aaaaaa")
        page._open_scribe_lines()
        page._mark_scribe_site()
        page.set_stage_position(16100, 17200)
        page._mark_scribe_site()
        with patch.object(canvas, "_draw_scribe_lines") as draw_scribes:
            canvas.grab()
            draw_scribes.assert_not_called()
        page._finish_scribe_lines()
        self.assertEqual(edge_color(), "#ffffff")
        restored = WaferMapSetupDialog(state=page.result_state())
        self.assertTrue(restored.wafer_canvas.scribe_lines_defined)
        self.assertEqual(restored.wafer_canvas.scribe_x, 100)

    def test_scribe_camera_uses_original_wafer_at_second_mark_after_reopen(self):
        from puma_ui.modules import stage_link
        from puma_ui.modules.image_display.wafer_field import wafer_field_pixmap

        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        page = WaferMapSetupDialog()
        second = (-17000.0, 32000.0)
        page.marked_points = [(-11000.0, 24000.0), second, (0, 0)] * 2
        page._finish_site_selection()
        restored = WaferMapSetupDialog(state=page.result_state())
        camera = ImageDisplayWindow()
        restored.attach_camera(camera)
        camera.apply_stage(*second)
        self.assertFalse(wafer_field_pixmap().isNull())
        original = camera.viewport.grab().toImage()
        self.assertFalse(original.isNull())
        camera.apply_stage(45000, -13000)
        restored._open_scribe_lines()
        self.assertEqual(restored.stage_position, second)
        self.assertEqual(camera.viewport._view_stage(), second)
        self.assertEqual(camera.viewport.grab().toImage(), original)
        restored._mark_scribe_site()
        self.assertNotEqual(camera.viewport.grab().toImage(), original)
        restored._scribe_back()
        self.assertEqual(camera.viewport.grab().toImage(), original)
        restored._cancel_scribe_lines()
        self.assertFalse(camera.viewport.scribe_view)
        restored._apply_die_values("die_pitch", 4000, 5000)
        self.assertFalse(restored.die_value_sites)

    def test_scribe_lines_require_two_diagonal_sites(self):
        page = WaferMapSetupDialog()
        page._apply_die_values("wafer_map", 5000.0, 8000.0)
        page.die_value_sites = [(1000.0, 2000.0), (6000.0, 10000.0)]
        page._open_scribe_lines()
        self.assertTrue(page.scribe_selection_active)
        self.assertEqual(page.stage_position, (6000.0, 10000.0))
        self.assertFalse(page.site_finish_button.isEnabled())
        self.assertIn("bottom right die", page.site_instruction.text())
        self.assertFalse(page.wafer_canvas.move_pad.isHidden())
        page._mark_scribe_site()
        self.assertFalse(page.site_finish_button.isEnabled())
        self.assertIn("upper-left die", page.site_instruction.text())
        page.set_stage_position(5880.0, 9880.0)
        page._mark_scribe_site()
        self.assertTrue(page.site_finish_button.isEnabled())
        self.assertIn("Scribe Lines setup Completed", page.site_instruction.text())
        page._scribe_back()
        self.assertFalse(page.site_finish_button.isEnabled())
        page.set_stage_position(5880.0, 9880.0)
        page._mark_scribe_site()
        camera = ImageDisplayWindow()
        page._camera = camera
        page._set_camera_scribe(True)
        self.assertTrue(camera.viewport.scribe_view)
        self.assertEqual(len(camera.viewport.scribe_marks), 2)
        page._finish_scribe_lines()
        self.assertFalse(camera.viewport.scribe_view)
        self.assertFalse(page.scribe_selection_active)
        self.assertAlmostEqual(page.scribe_x, 120.0)
        self.assertAlmostEqual(page.scribe_y, 120.0)
        self.assertTrue(page.scribe_lines_defined)
        self.assertIn("Scribe Lines setup completed", page.windowTitle())

        dialog = ScribeLinesSetupDialog()
        dialog.set_stage(1000.0, 2000.0)
        dialog._mark_site()
        dialog.set_stage(1120.0, 1880.0)
        dialog._mark_site()
        self.assertEqual((dialog.scribe_x, dialog.scribe_y), (120.0, 120.0))

    def test_wafer_handling_state_round_trip(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        dialog._load_and_align()
        state = dialog.result_state()
        self.assertTrue(state["wafer_loaded"])
        self.assertTrue(state["wafer_aligned"])
        restored = WaferHandlingDialog(state=state)
        self.assertTrue(restored.wafer_loaded)
        self.assertTrue(restored.wafer_aligned)
        self.assertTrue(restored._unload_wafer())
        restored.finish_slot_animation()
        self.assertFalse(restored.result_state()["wafer_loaded"])

    def test_wafer_handling_exposes_and_persists_two_load_ports(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        self.assertEqual(set(dialog.port_panels), {1, 2})
        self.assertIn("Mapped", dialog.port_panels[1].carrier_state.text())
        self.assertIn("No Cassette", dialog.port_panels[2].carrier_state.text())
        self.assertIn("Carrier Present & Unclamped", dialog.port_panels[1].carrier_state.text())
        dialog.load_carrier(2)
        dialog.select_slot(2, 17)
        self.assertTrue(dialog._load_wafer())
        state = dialog.result_state()
        self.assertEqual(state["selected_port"], 2)
        self.assertEqual(state["selected_slots"][2], 17)
        self.assertEqual(state["slot_states"][2][17], "Loaded")
        self.assertNotIn(3, state["carrier_loaded"])
        restored = WaferHandlingDialog(state=state)
        self.assertEqual(set(restored.port_panels), {1, 2})
        self.assertEqual(restored.selected_port, 2)
        self.assertEqual(restored.wafer_source_slot, 17)
        legacy = WaferHandlingDialog(state={"selected_port": 3, "carrier_loaded": {3: True}})
        self.assertEqual(legacy.selected_port, 1)
        self.assertNotIn(3, legacy.port_panels)

    def test_wafer_load_succeeds_immediately_and_alignment_image_is_ready(self):
        dialog = WaferHandlingDialog(recipe={
            "alignment": {"sites_defined": True},
            "wafer_properties": {"type": "Patterned"},
        })
        self.assertEqual(dialog.laser_factor_value.text(), "0.0350")
        self.assertIn("(0.0350)", dialog.layer_combo.currentText())
        self.assertTrue(dialog._load_and_align())
        dialog.finish_slot_animation()
        self.assertTrue(dialog.wafer_loaded)
        self.assertTrue(dialog.wafer_aligned)
        self.assertFalse(dialog.operation.active)
        self.assertEqual(dialog.operation_status.text(), "Aligned")
        aligned = dialog.port_panels[1].slot_buttons[25]
        self.assertEqual(aligned.wafer_state, "Aligned")
        self.assertTrue(dialog._unload_wafer())
        dialog.finish_slot_animation()
        self.assertFalse(dialog.wafer_loaded)
        self.assertEqual(dialog.port_panels[1].slot_buttons[25].wafer_state, "Present")
        window = ImageDisplayWindow()
        window.current_image.setCurrentText("Sim Cross Mark 1 (DF)")
        self.assertIsNotNone(window.viewport.simulated_pixmap)
        self.assertFalse(window.viewport.simulated_pixmap.isNull())
        self.assertIn("simulated image", window.status_label.text())

    def test_wafer_handling_alignment_requires_recipe_sites(self):
        unavailable = WaferHandlingDialog(recipe={
            "alignment": {"sites_defined": False},
            "wafer_properties": {"type": "Patterned"},
        })
        self.assertTrue(unavailable.load_wafer_button.isEnabled())
        self.assertFalse(unavailable.load_align_button.isEnabled())
        unavailable._load_wafer()
        unavailable.finish_slot_animation()
        self.assertFalse(unavailable.align_button.isEnabled())

        ready = WaferHandlingDialog(recipe={
            "alignment": {"sites_defined": True},
            "wafer_properties": {"type": "Patterned"},
        })
        self.assertTrue(ready.load_align_button.isEnabled())

    def test_wafer_handling_tracks_slot_state_and_optional_id(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        dialog.read_id_check.setChecked(True)
        self.assertTrue(dialog._load_wafer())
        self.assertEqual(dialog.slot_states[1][25], "Loaded")
        self.assertEqual(dialog.wafer_ids[1][25], semi_wafer_id(1, 25))
        dialog._align_wafer()
        self.assertEqual(dialog.slot_states[1][25], "Aligned")
        dialog._unload_wafer()
        self.assertEqual(dialog.slot_states[1][25], "Present")
        self.assertEqual(dialog.wafer_ids[1][25], semi_wafer_id(1, 25))

    def test_wafer_handling_blocks_source_carrier_unload(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        dialog._load_wafer()
        with patch("puma_ui.modules.wafer_handling.dialog.QMessageBox.warning") as warning:
            dialog.unload_carrier(1)
        warning.assert_called_once()
        self.assertTrue(dialog.carrier_loaded[1])
        self.assertTrue(dialog.wafer_loaded)

    def test_wafer_handling_automatic_recovery_returns_wafer_to_source(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        dialog.select_slot(1, 12)
        dialog._load_and_align()
        dialog._automatic_recovery()
        self.assertFalse(dialog.wafer_loaded)
        self.assertFalse(dialog.wafer_aligned)
        self.assertEqual(dialog.slot_states[1][12], "Present")
        self.assertIsNone(dialog.wafer_source_port)
        self.assertIsNone(dialog.wafer_source_slot)

    def test_port_buttons_load_and_unload_the_carrier(self):
        dialog = WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0)
        port = dialog.port_panels[2]
        self.assertTrue(port.load_button.isEnabled())
        self.assertFalse(port.unload_button.isEnabled())
        self.assertFalse(dialog.port_panels[1].port_mark.isHidden())
        self.assertTrue(port.port_mark.isHidden())
        port.load_button.click()
        self.assertTrue(dialog.carrier_loaded[2])
        self.assertTrue(dialog.carrier_mapped[2])
        self.assertEqual(dialog.selected_port, 2)
        self.assertIn("Mapped", port.carrier_state.text())
        self.assertFalse(port.port_mark.isHidden())
        self.assertFalse(port.load_button.isEnabled())
        self.assertTrue(port.unload_button.isEnabled())
        dialog.select_slot(2, 4)
        self.assertTrue(dialog._load_wafer())
        self.assertTrue(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[2][4], "Loaded")
        self.assertFalse(port.unload_button.isEnabled())
        self.assertTrue(dialog._unload_wafer())
        port.unload_button.click()
        self.assertFalse(dialog.carrier_loaded[2])
        self.assertIn("No Cassette", port.carrier_state.text())

    def test_standalone_align_shows_status(self):
        dialog = WaferHandlingDialog()
        self.assertTrue(dialog._load_wafer())
        dialog.finish_slot_animation()
        self.assertTrue(dialog._align_wafer())
        status = dialog.operation_status_dialog
        self.assertEqual(status.message.text(), "Aligning Wafer")
        self.assertEqual(status.windowTitle(), "Status")
        self.assertFalse(status.isHidden())
        self.assertFalse(dialog.wafer_aligned)
        self.assertEqual(dialog.slot_states[1][25], "Aligning")
        dialog.finish_slot_animation()
        self.assertTrue(dialog.wafer_aligned)
        self.assertEqual(dialog.slot_states[1][25], "Aligned")
        self.assertTrue(status.isHidden())

    def test_wafer_load_shows_center_find_status_until_cancel(self):
        dialog = WaferHandlingDialog(operation_duration_ms=10000, operation_timeout_ms=12000)
        self.assertTrue(dialog._load_wafer())
        status = dialog.operation_status_dialog
        self.assertEqual(status.message.text(), "Loading a Wafer")
        self.assertEqual(status.windowTitle(), "Status")
        dialog._sequence["elapsed_ms"] = 500
        dialog._show_operation_status("Loading", 500)
        self.assertEqual(status.message.text(), "Locating Wafer Center...")
        status.cancel_button.click()
        self.assertFalse(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[1][25], "Present")
        self.assertTrue(status.isHidden())

    def test_wafer_loading_shows_loading_then_marks_the_slot(self):
        dialog = WaferHandlingDialog()
        slot = dialog.port_panels[1].slot_buttons[25]
        self.assertEqual(slot.wafer_state, "Present")
        self.assertTrue(dialog._load_wafer())
        self.assertEqual(slot.wafer_state, "Loading")
        self.assertFalse(dialog.wafer_loaded)
        dialog.finish_slot_animation()
        self.assertTrue(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[1][25], "Loaded")
        self.assertEqual(slot.wafer_state, "Loaded")
        self.assertEqual(dialog.operation_status.text(), "Loaded")
        self.assertTrue(dialog._unload_wafer())
        self.assertEqual(slot.wafer_state, "Unloading")
        dialog.finish_slot_animation()
        self.assertEqual(slot.wafer_state, "Present")
        self.assertFalse(dialog.wafer_loaded)

    def test_load_and_align_marks_the_slot_aligned(self):
        dialog = WaferHandlingDialog()
        slot = dialog.port_panels[1].slot_buttons[25]
        self.assertTrue(dialog._load_and_align())
        self.assertEqual(slot.wafer_state, "Loading")
        self.assertFalse(dialog.wafer_loaded)
        dialog.advance_slot_animation()
        self.assertEqual(slot.wafer_state, "Aligning")
        self.assertFalse(dialog.wafer_aligned)
        dialog.advance_slot_animation()
        self.assertTrue(dialog.wafer_loaded)
        self.assertTrue(dialog.wafer_aligned)
        self.assertEqual(slot.wafer_state, "Aligned")
        self.assertEqual(dialog.operation_status.text(), "Aligned")

    def test_wafer_loading_timeout_keeps_slot_state_and_allows_retry(self):
        dialog = WaferHandlingDialog()
        dialog.failure_mode.setCurrentText("Timeout")
        self.assertFalse(dialog._load_wafer())

        self.assertFalse(dialog.operation.active)
        self.assertFalse(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[1][25], "Present")
        self.assertEqual(dialog.last_transfer_outcome, "Timed Out")
        self.assertEqual(dialog.last_transfer_error, "WH-TIMEOUT-001")
        self.assertTrue(dialog.load_wafer_button.isEnabled())

        dialog.failure_mode.setCurrentText("Normal")
        self.assertTrue(dialog._load_wafer())
        dialog.finish_slot_animation()
        self.assertTrue(dialog.wafer_loaded)

    def test_wafer_loading_exception_leaves_the_slot_unchanged(self):
        dialog = WaferHandlingDialog()
        dialog.failure_mode.setCurrentText("Transfer Exception")
        self.assertFalse(dialog._load_wafer())
        self.assertFalse(dialog.wafer_loaded)
        self.assertEqual(dialog.last_transfer_error, "WH-TRANSFER-001")
        self.assertEqual(dialog.slot_states[1][25], "Present")

        dialog.failure_mode.setCurrentText("Normal")
        self.assertTrue(dialog._load_wafer())
        dialog.finish_slot_animation()
        self.assertTrue(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[1][25], "Loaded")
        self.assertFalse(dialog.operation.abort())

    def test_wafer_handling_advanced_controls_actually_expand(self):
        dialog = WaferHandlingDialog()
        self.assertFalse(dialog.advanced_laser_panel.isHidden())
        self.assertFalse(dialog.advanced_dark_panel.isHidden())
        self.assertTrue(dialog.advanced_sim_panel.isHidden())
        dialog.advanced_button.setChecked(True)
        dialog._toggle_advanced()
        self.assertFalse(dialog.advanced_sim_panel.isHidden())
        self.assertFalse(dialog.advanced_laser_panel.isHidden())
        self.assertFalse(dialog.advanced_dark_panel.isHidden())
        dialog.layer_types.append({"name": "Test Layer", "laser_power_limit": 0.5})
        dialog._refresh_layer_combo("Test Layer")
        self.assertIn("Test Layer", dialog.layer_combo.currentText())

    def test_retrain_controls_require_loaded_and_aligned_wafer(self):
        unavailable = TestsSetupDialog(
            [default_test(1)],
            wafer_loaded=True,
            wafer_aligned=False,
        )
        self.assertFalse(unavailable.retrain_button.isEnabled())
        ready = TestsSetupDialog(
            [default_test(1)],
            wafer_loaded=True,
            wafer_aligned=True,
        )
        self.assertTrue(ready.retrain_button.isEnabled())
        self.assertTrue(ready.test_selection.isEnabled())
        self.assertTrue(ready.do_not_retrain_valid.isEnabled())

    def test_mode_no_test_permanently_clears_the_previous_test_setup(self):
        test = default_test(1)
        test["name"] = "Old tuned test"
        test["fourier_trained"] = True
        test["run_nef"] = True
        dialog = TestsSetupDialog([test])
        mode_combo = dialog.matrix.cellWidget(0, 1)

        with patch(
            "puma_ui.modules.inspection_tests.dialog.QMessageBox.question",
            return_value=QMessageBox.Yes,
        ):
            dialog._change_mode(0, "No Test", mode_combo)

        self.assertEqual(dialog.tests[0]["mode"], "No Test")
        self.assertEqual(dialog.tests[0]["name"], "Test 1")
        self.assertFalse(dialog.tests[0]["fourier_trained"])
        self.assertFalse(dialog.tests[0]["run_nef"])

    def test_unsupervised_grouping_enables_feature_vectors_and_group_count(self):
        dialog = TestsSetupDialog([default_test(1)])
        dialog._set_value(0, "run_unsupervised_grouping", True)

        self.assertTrue(dialog.tests[0]["save_feature_vectors"])
        group_row = next(
            index
            for index, (_label, key, _kind) in enumerate(dialog.PARAMETER_ROWS)
            if key == "unsupervised_groups"
        )
        self.assertTrue(dialog.matrix.cellWidget(group_row, 1).isEnabled())

    def test_fourier_advanced_uses_one_deck_and_preserves_mixed_legacy_settings(self):
        box_page = FourierBoxDialog([])
        self.assertEqual(box_page.table.columnCount(), 5)

        advanced = AdvancedFourierOptionsDialog({
            "decks": {"1": "DECK 0", "2": "DECK 1", "3": "DECK 2"}
        })
        self.assertEqual(len(advanced.findChildren(QCheckBox)), 3)
        self.assertEqual(len(advanced.findChildren(QComboBox)), 1)
        self.assertEqual(advanced.deck.currentIndex(), -1)
        advanced._accept()
        self.assertEqual(
            advanced.result_options["decks"],
            {"1": "DECK 0", "2": "DECK 1", "3": "DECK 2"},
        )
        common = AdvancedFourierOptionsDialog(advanced.result_options)
        common.deck.setCurrentText("DECK 0")
        common._accept()
        self.assertEqual(common.result_options["decks"], dict.fromkeys("123", "DECK 0"))

    def test_fourier_advanced_cancel_save_and_reopen_before_training(self):
        page = TestsSetupDialog([default_test(1)])
        self.addCleanup(page.deleteLater)
        page._fourier_training()
        editor = page.fourier_page
        original = deepcopy(editor.state)
        def edit(dialog):
            self.assertEqual(dialog.deck.currentText(), "DECK 0")
            dialog.deck.setCurrentText("DECK 1")
            dialog.force_training.setChecked(True)
            dialog.user_plan.setChecked(True)
            dialog.use_test_optics.setChecked(True)
            if commit:
                dialog._accept()
            else:
                dialog.reject()
            return dialog.result()
        with patch.object(AdvancedFourierOptionsDialog, "exec", edit):
            commit = False
            editor._advanced()
            self.assertEqual(editor.state, original)
            self.assertFalse(editor.changed)
            commit = True
            editor._advanced()
        self.assertTrue(editor.end_button.isEnabled())
        editor.end_button.click()
        self.assertFalse(page.tests[0]["fourier_trained"])
        page._fourier_training()
        reopened = AdvancedFourierOptionsDialog(page.fourier_page.state["options"])
        self.assertEqual(reopened.deck.currentText(), "DECK 1")
        self.assertTrue(all(check.isChecked() for check in reopened.findChildren(QCheckBox)))

    def test_care_area_button_tracks_wafer_alignment_geometry_and_test(self):
        page = TestsSetupDialog([default_test(1)])
        self.addCleanup(page.deleteLater)
        button = page.module_buttons["Care Areas"]
        for loaded, aligned, geometry in ((False, True, True), (True, False, True), (True, True, False)):
            page.update_wafer_context(wafer_loaded=loaded, wafer_aligned=aligned,
                                      wafer_geometry_defined=geometry)
            self.assertFalse(button.isEnabled())
            self.assertTrue(button.toolTip())
            button.click()
        self.assertIsNone(page.care_area_page)
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.assertTrue(button.isEnabled())
        self.assertFalse(button.toolTip())
        button.click()
        self.assertIsNotNone(page.care_area_page)
        page.care_area_page.reject()
        page.tests[0]["mode"] = "No Test"
        page._refresh_module_buttons()
        self.assertFalse(button.isEnabled())

    def test_fourier_offline_rod_editor_and_normal_imaging_modes(self):
        from puma_ui.modules.inspection_tests.fourier import train_fourier_state

        test = default_test(1)
        test["care_areas"]["groups"] = [dict(name="Region", kind="CA", areas=[[.1, .1, .2, .2]])]
        test["inspection_optics"]["incidence_angle"] = "Normal"
        test["fourier"]["boxes"] = [dict(x=.1, y=.1, width=.2, height=.2, channels=[1, 2, 3])]
        test["fourier"] = train_fourier_state(test["fourier"], test_optics=test["inspection_optics"])
        test["fourier_trained"] = True
        page = TestsSetupDialog([test], wafer_loaded=False)
        self.addCleanup(page.deleteLater)
        self.assertGreaterEqual(page.channel_table.cellWidget(4, 3).findText("EdgeField"), 0)
        self.assertEqual(page.channel_table.cellWidget(4, 1).findText("EdgeField"), -1)
        self.assertFalse(page.module_buttons["Care Areas"].isEnabled())
        with patch.object(QDialog, "exec", side_effect=AssertionError("Offline editor opened")), \
                patch("puma_ui.modules.inspection_tests.dialog.QMessageBox.warning") as warning:
            page._care_areas()
        warning.assert_called_once()
        page._fourier_training()
        training = page.fourier_page
        training.rod_button.click()
        editor = training.rod_page
        editor.enforce_specular.click()
        editor.numerical_aperture.setValue(.8)
        editor._finish()
        training._end()
        self.assertEqual(page.tests[0]["fourier"]["rod_na"], .8)
        self.assertTrue(page.tests[0]["fourier"]["enforce_specular_block"])
        page.channel_table.cellWidget(4, 3).setCurrentText("EdgeField")
        self.assertFalse(page.tests[0]["fourier"]["trained"])
        page._set_value(0, "incidence_angle", "Oblique")
        self.assertFalse(page.tests[0]["fourier"]["enforce_specular_block"])
        self.assertEqual(page.tests[0]["channels"][2]["imaging_mode"], "DarkField")

    def test_fourier_advanced_inputs_match_for_interactive_and_batch_training(self):
        test = default_test(1)
        test["inspection_optics"].update(numerical_aperture=.75, aperture=60)
        state = test["fourier"]
        state["training_die"] = [1, -1]
        state["options"].update(user_plan=True, naturally_filtered=True, force_training=True,
                                use_test_optics=True, deck="DECK 1")
        state["boxes"] = [dict(x=.1, y=.1, width=.2, height=.2, channels=[1, 2, 3])]
        page = TestsSetupDialog([test], wafer_loaded=True, wafer_aligned=True)
        self.addCleanup(page.deleteLater)
        page._fourier_training()
        editor = page.fourier_page
        editor._train()
        editor.training_progress.accept()
        editor._complete_training_step()
        editor._end()
        trained = deepcopy(page.tests[0]["fourier"])
        self.assertEqual(trained["training_inputs"]["die"], [1, -1])
        self.assertEqual(trained["training_inputs"]["optics"]["numerical_aperture"], .75)
        # DECK 1 is preferred for positive positions. The negative trough is below its lower limit.
        self.assertEqual([r["deck"] for r in trained["rods"] if r["enabled"]], [1, 2] * 3)
        page.do_not_retrain_valid.setChecked(False)
        page._retrain_batch(run_light=False, run_ff=True)
        self.assertEqual(page.tests[0]["fourier"], trained)
        page._set_value(0, "numerical_aperture", .8)
        self.assertFalse(page.tests[0]["fourier_trained"])
        self.assertFalse(page.channel_table.cellWidget(5, 1).isEnabled())
        page._retrain_batch(run_light=False, run_ff=True)
        self.assertTrue(page.tests[0]["fourier_trained"])
        page._set_value(0, "aperture", 50)
        self.assertFalse(page.tests[0]["fourier"]["trained"])
        page.tests[0]["fourier"]["options"].update(user_plan=False, use_test_optics=False)
        page._retrain_batch(run_light=False, run_ff=True)
        default = page.tests[0]["fourier"]
        self.assertEqual(default["training_inputs"], {"die": [0, 0], "optics": {}})
        self.assertEqual(default["training_die"], [1, -1])
        self.assertNotEqual(default["rods"], trained["rods"])
        page._set_value(0, "aperture", 40)
        page._set_value(0, "numerical_aperture", .7)
        self.assertTrue(page.tests[0]["fourier_trained"])

    def test_blank_wafer_test_setup_does_not_require_alignment_or_wafermap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RecipeStore(Path(temp_dir) / "recipes.json")
            with patch("puma_ui.main_window.RecipeStore", return_value=store):
                window = PumaMainWindow()
            recipe = store.new_recipe()
            wafer_properties = window._current_wafer_properties()
            wafer_properties["type"] = "Blank"
            recipe["wafer_properties"] = wafer_properties
            window._set_current_recipe(recipe)
            test = default_test(1, "Blank")
            test["status"] = "Valid"
            dialog = type("CompletedTestsPage", (), {
                "current_test": 0,
                "result_tests": [test],
                "changed": True,
            })()

            window._apply_tests_setup(dialog)

            self.assertEqual(window.current_recipe["status"], "Valid")
            self.assertTrue(window.setup_run_button.isEnabled())

    def test_edit_menu_exposes_manual_test_copy_and_paste_commands(self):
        window = PumaMainWindow()
        labels = [action.text() for action in window.menuBar().actions()[1].menu().actions()]
        self.assertIn("Copy Test", labels)
        self.assertIn("Paste Test", labels)


if __name__ == "__main__":
    unittest.main()

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from manual_ui_helpers import QTest
from puma_ui.display_colors import default_display_color_scheme, initial_display_scheme, parse_display_color_scheme
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.sample_plan import (
    MasterSamplePlanDialog, SamplePlanColorsDialog, SamplePlanDialog, default_sample_plan,
)
from puma_ui.modules.run_control.models import (
    apply_sample_plans, apply_sensitivity_settings, lot_wafer_statistics, validate_run_setup,
)
from puma_ui.qt_compat import QApplication, QDialog, QFileDialog, QLabel, QMessageBox, QPointF, QPushButton, Qt
from puma_ui.qt_compat import QColor, QColorDialog, QInputDialog
from puma_ui.recipe_store import RecipeStore, klarf_directory


class AdvancedSamplePlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    layout = dict(die_pitch_width=20000, die_pitch_height=20000, allow_partial_die=True)

    def editor(self, state=None, **kwargs):
        dialog = SamplePlanDialog(state, wafer_map=self.layout, **kwargs)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_test_grid_swath_coverage_and_basis_follow_the_selected_test(self):
        setup = TestsSetupDialog([default_test(1), default_test(2)])
        self.addCleanup(setup.deleteLater)
        row = next(i for i, (_, field, _) in enumerate(setup.PARAMETER_ROWS) if field == "coverage")
        first = setup.matrix.cellWidget(row, 1)
        second = setup.matrix.cellWidget(row, 2)
        self.assertFalse(first.isEditable())
        self.assertEqual([first.itemText(i) for i in range(first.count())], ["100", "50", "25", "12"])
        self.assertEqual(first.currentText(), "100")
        self.assertEqual([a.text() for a in first.actions() if a.isChecked()], ["Die Based"])
        first.setCurrentText("12")
        first.actions()[1].trigger()
        self.assertIn("8 reticle rows", first.toolTip())
        self.assertEqual(setup.tests[0]["sample_plan"]["coverage_basis"], "Reticle Based")
        self.assertEqual(setup.tests[0]["coverage"], 12)
        self.assertEqual(second.currentText(), "100")
        self.assertTrue(second.actions()[0].isChecked())
        setup.copy_current_sample_plan()
        setup.current_test = 1
        setup.paste_current_sample_plan()
        self.assertEqual(second.currentText(), "12")
        self.assertTrue(second.actions()[1].isChecked())
        setup._sample_plan()
        setup.sample_plan_page.finish_button.click()
        self.assertEqual(setup.tests[1]["sample_plan"]["coverage"], 12)
        self.assertTrue(setup.matrix.cellWidget(row, 2).actions()[1].isChecked())

    def test_grid_stays_below_master_while_settings_scroll(self):
        page = self.editor(embedded=True)
        page.resize(960, 490)
        page.show()
        page.more_menu.actions()[0].trigger()
        QApplication.processEvents()
        scroll = page.settings_scroll.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        pitch = page.grid_pitch
        position = pitch.mapTo(page, pitch.rect().topLeft())
        store = page.command_buttons["Store as Master Plan"]
        self.assertGreater(position.y(), store.mapTo(page, store.rect().bottomLeft()).y())
        self.assertTrue(page.rect().contains(pitch.mapTo(page, pitch.rect().bottomRight())))
        for value in (0, scroll.maximum()):
            scroll.setValue(value)
            self.assertEqual(pitch.mapTo(page, pitch.rect().topLeft()), position)

    def test_grid_pitch_and_shift_repaint_wrap_and_restore_without_reselecting(self):
        page = self.editor()
        page.show()
        QApplication.processEvents()
        self.assertEqual(page.grid_pitch.value(), 1)
        self.assertFalse(page.grid_shift_left.isEnabled() or page.grid_shift_right.isEnabled())
        page.grid_shift_left.click()
        self.assertFalse(page.changed)
        page.command_buttons["Row Pattern"].click()
        assignments = deepcopy(page.state["overrides"])
        original = page.canvas.grab().toImage()
        page.grid_pitch.stepUp()
        page.grid_pitch.stepUp()
        aligned = page.canvas.grab().toImage()
        self.assertNotEqual(original, aligned)
        page.grid_shift_left.click()
        self.assertEqual(page.state["grid_offset"], 2)
        self.assertNotEqual(aligned, page.canvas.grab().toImage())
        page.grid_shift_right.click()
        self.assertEqual(page.canvas.grab().toImage(), aligned)
        page.undo_button.click()
        self.assertEqual(page.state["grid_offset"], 2)
        page.command_buttons["Store as Master Plan"].click()
        page.grid_pitch.setValue(1)
        self.assertEqual(page.state["grid_offset"], 0)
        self.assertEqual(page.canvas.grab().toImage(), original)
        page.undo_button.click()
        self.assertEqual(page.grid_pitch.value(), 3)
        self.assertTrue(page.grid_shift_right.isEnabled())
        page.redo_button.click()
        self.assertFalse(page.grid_shift_right.isEnabled())
        page.command_buttons["Load Master Plan"].click()
        self.assertEqual(page.grid_pitch.value(), 3)
        self.assertTrue(page.grid_shift_left.isEnabled())
        page.finish_button.click()
        self.assertEqual(page.result_state["grid_offset"], 2)
        self.assertEqual(page.result_state["overrides"], assignments)

    def test_color_categories_apply_without_close_and_cancel_discards_only_pending_edits(self):
        plan = self.editor()
        dialog = SamplePlanColorsDialog(plan.state["colors"], plan)
        dialog.on_apply = plan._apply_display_colors
        dialog.show()
        self.assertEqual([dialog.table.horizontalHeaderItem(i).text() for i in range(3)],
                         ["Item", "Category", "Color"])
        self.assertFalse(dialog.table.item(0, 0).icon().isNull())
        self.assertEqual(dialog.table.item(0, 2).text(), "App Value")
        with patch.object(QColorDialog, "getColor", return_value=QColor("#013548")) as picker:
            dialog.table.cellDoubleClicked.emit(0, 0)
            self.assertEqual(picker.call_args.args[2], "Change Color - Wafer Border (Setup)")
        dialog.category.setCurrentText("Review")
        with patch.object(QColorDialog, "getColor", return_value=QColor("#123456")):
            dialog.table.cellDoubleClicked.emit(0, 2)
        dialog.category.setCurrentText("Setup")
        self.assertEqual(dialog.table.item(0, 2).text(), "#013548")
        self.assertFalse(plan.changed)
        dialog._apply()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(plan.canvas.display_colors["Wafer Border"], "#013548")
        dialog._restore_category()
        self.assertEqual(dialog.table.item(0, 2).text(), "App Value")
        self.assertEqual(dialog.scheme["categories"]["Review"]["Defect"], "#123456")
        dialog.reject()
        self.assertEqual(plan.canvas.display_colors["Wafer Border"], "#013548")
        self.assertEqual(dialog.result_scheme["categories"]["Review"]["Defect"], "#123456")

    def test_color_scheme_save_load_default_and_restore(self):
        original = default_display_color_scheme()
        original["categories"]["Alignment"]["Crosshair"] = "#147ab3"
        dialog = SamplePlanColorsDialog(original)
        self.addCleanup(dialog.deleteLater)
        dialog.category.setCurrentText("Alignment")
        with patch.object(QInputDialog, "getText", return_value=("New alignment", True)):
            dialog._category_action(dialog.category.count() - 2)
        self.assertEqual(dialog.current, "New alignment")
        with patch.object(QColorDialog, "getColor", return_value=QColor("#123456")):
            dialog._choose_color(0, 0)
        self.assertEqual(dialog.scheme["categories"]["Alignment"]["Crosshair"], "#147ab3")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Shift A.cps"
            with patch.object(QFileDialog, "exec", return_value=QDialog.Accepted), \
                    patch.object(QFileDialog, "selectedFiles", return_value=[str(path.with_suffix(""))]):
                dialog._save_all()
            saved = parse_display_color_scheme(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["categories"]["New alignment"]["Crosshair"], "#123456")
            self.assertEqual(saved["name"], "Shift A")
            store = RecipeStore(Path(folder) / "recipes.json")
            (Path(folder) / "config.xml").write_text(
                "<Config><COLOR_PREF_FILE_DISPLAY>Shift A.cps</COLOR_PREF_FILE_DISPLAY></Config>")
            self.assertEqual(initial_display_scheme(store), saved)
            dialog._restore_defaults()
            self.assertEqual(dialog.scheme, default_display_color_scheme())
            dialog._restore_all()
            self.assertEqual(dialog.scheme, original)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                dialog._load_file()
                self.assertEqual(dialog.scheme, saved)
                path.write_text("[]", encoding="utf-8")
                with patch.object(QMessageBox, "warning") as warning:
                    dialog._load_file()
                    warning.assert_called_once()
                self.assertEqual(dialog.scheme, saved)
            dialog._finish()
            self.assertEqual(dialog.result_scheme, saved)

    def test_more_toggles_legend_and_applies_custom_colors_without_resetting_plan(self):
        page = SamplePlanDialog(wafer_map=dict(self.layout, reticle_size=[2, 2]))
        self.addCleanup(page.deleteLater)
        page.show()
        QApplication.processEvents()
        canvas_size = page.canvas.size()
        actions = {a.text(): a for a in page.more_menu.actions()}
        self.assertTrue(page.legend.isHidden())
        actions["Toggle Legend"].trigger()
        QApplication.processEvents()
        self.assertTrue(page.legend.isVisible())
        self.assertTrue(page.legend.isWindow())
        self.assertFalse(page.legend.isModal())
        self.assertEqual(page.legend.windowTitle(), "Legend")
        self.assertEqual(page.canvas.size(), canvas_size)
        self.assertEqual(
            [label.text() for label in page.legend.findChildren(QLabel) if label.isVisible() and label.text()],
            ["Legend", "Die to Inspect with Primary Threshold", "Die to Inspect with Secondary Threshold",
             "Die to Not Inspect", "Origin Die", "Edge Exclusion Boundary", "Reticle", "VI Storage Enabled Die."],
        )
        self.assertFalse(page.changed)
        page.command_buttons["Row Pattern"].click()
        selected = page.canvas.selection
        with patch.object(SamplePlanColorsDialog, "exec", return_value=QDialog.Rejected):
            actions["Customize Colors"].trigger()
        icons = page.legend.icons
        original = icons["Primary Threshold"].pixmap().toImage()
        new_colors = {"Primary Threshold": "#408ac3", "Origin Die": "#ff00ab",
                      "Reticle": "#0f70bf", "Edge Exclusion": "#927611"}

        def customize(dialog):
            dialog.scheme["categories"]["Setup"].update(new_colors)
            dialog._finish()
            return QDialog.Accepted

        with patch.object(SamplePlanColorsDialog, "exec", customize):
            actions["Customize Colors"].trigger()
        self.assertEqual(page.state["colors"]["Primary Threshold"], "#408ac3")
        self.assertNotEqual(icons["Primary Threshold"].pixmap().toImage(), original)
        for feature, color in new_colors.items():
            image = icons[feature].pixmap().toImage()
            self.assertIn(color, {image.pixelColor(x, y).name()
                                  for x in range(image.width()) for y in range(image.height())})
        wafer = page.canvas.grab().toImage()
        pixels = {wafer.pixelColor(x, y).name() for y in range(wafer.height()) for x in range(wafer.width())}
        self.assertTrue(set(new_colors.values()).issubset(pixels))
        self.assertEqual(selected, page.canvas.selection)
        actions["Toggle Legend"].trigger()
        self.assertTrue(page.legend.isHidden())

    def test_legend_close_escape_reopen_and_leave_sample_plan(self):
        page = self.editor()
        page.show()
        action = page.legend_action
        action.trigger()
        page.legend.close_button.click()
        self.assertFalse(action.isChecked())
        self.assertFalse(page.legend.isVisible())
        action.trigger()
        QTest.keyClick(page.legend, Qt.Key_Escape)
        self.assertFalse(action.isChecked())
        self.assertFalse(page.changed)
        action.trigger()
        page.mode_buttons[3].click()
        self.assertTrue(page.legend.labels["Do Not Report"].isVisible())
        page.annular_buttons["edge"].click()
        page.mode_buttons[0].click()
        self.assertTrue(page.legend.labels["Do Not Report"].isVisible())
        page.hide()
        self.assertFalse(action.isChecked())
        self.assertFalse(page.legend.isVisible())

    def test_more_pattern_repeats_on_actual_map_and_can_be_undone(self):
        page = self.editor()
        page.show()
        action = page.more_menu.actions()[0]
        before = deepcopy(page.state)
        panel = page.pattern_panel
        self.assertTrue(panel.isHidden())
        action.trigger()
        QApplication.processEvents()
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.isWindow())
        self.assertGreater(panel.y(), page.row_interval_control.geometry().bottom())
        store = page.command_buttons["Store as Master Plan"]
        self.assertLess(panel.mapTo(page, panel.rect().bottomLeft()).y(), store.mapTo(page, store.rect().topLeft()).y())
        panel.rows.setValue(1)
        grid = panel.grid
        point = grid.rect().center()
        point.setX(3 * grid.width() // 4)
        QTest.mouseClick(grid, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(grid.cells, [[True, False]])
        action.trigger()
        self.assertTrue(panel.isHidden())
        action.trigger()
        self.assertEqual(page.state, before)
        self.assertFalse(page.changed)
        panel.apply_button.click()
        expected = {cell for cell in page.grid.cells() if cell[0] % 2 == 0}
        self.assertEqual(expected, set(page.grid.cells(inspected=True)))
        page.undo_button.click()
        self.assertEqual(page.state, before)
        self.assertEqual(panel.pattern(), before["inspection_pattern"])
        page.redo_button.click()
        self.assertEqual(grid.cells, [[True, False]])
        self.assertEqual(expected, set(page.grid.cells(inspected=True)))
        page.finish_button.click()
        reopened = self.editor(page.result_state)
        self.assertEqual(reopened.pattern_panel.pattern(), panel.pattern())
        self.assertEqual(expected, set(reopened.grid.cells(inspected=True)))

    def test_pattern_resize_reset_and_master_do_not_alias_edited_cells(self):
        page = self.editor()
        page.pattern_action.trigger()
        panel = page.pattern_panel
        buttons = {b.text(): b for b in panel.findChildren(QPushButton)}
        self.assertEqual(panel.rows.orientation(), Qt.Vertical)
        self.assertEqual(panel.columns.orientation(), Qt.Horizontal)
        panel.columns.setValue(4)
        buttons["Clear"].click()
        panel.rows.setValue(3)
        self.assertEqual(panel.grid.cells, [[False]*4, [False]*4, [True]*4])
        buttons["Invert"].click()
        panel.apply_button.click()
        applied = deepcopy(page.state["inspection_pattern"])
        page.command_buttons["Store as Master Plan"].click()
        buttons["Fill"].click()
        self.assertTrue(all(all(row) for row in panel.grid.cells))
        buttons["Delete"].click()
        self.assertEqual(panel.pattern(), default_sample_plan()["inspection_pattern"])
        self.assertEqual(page.state["inspection_pattern"], applied)
        panel.apply_button.click()
        self.assertEqual(set(page.grid.cells()), set(page.grid.cells(inspected=True)))
        page.command_buttons["Load Master Plan"].click()
        self.assertEqual(panel.pattern(), applied)
        self.assertEqual(set(page.grid.cells(inspected=True)), {c for c in page.grid.cells() if c[1] % 3 < 2})

    def test_more_import_uses_map_origin_and_rejects_no_matches(self):
        with TemporaryDirectory() as folder:
            destination = Path(folder) / "Usr" / "KlarfDir"
            page = self.editor({"loaded_from_master": True}, klarf_dir=destination)
            action = page.more_menu.actions()[-1]
            before = deepcopy(page.state)
            file = Path(folder) / "plan.001"
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(file), "")) as opened:
                file.write_text("SampleTestPlan 1 200 300;", encoding="utf-8")
                with patch.object(QMessageBox, "warning") as warning:
                    action.trigger()
                warning.assert_called_once()
                self.assertEqual(opened.call_args.args[1:3], ("Open", str(destination)))
                self.assertEqual(opened.call_args.args[3].split(";;")[0], "KLARF Files (*.001)")
                self.assertEqual(list(destination.iterdir()), [])
                self.assertEqual(page.state, before)
                file.write_bytes(b'FileVersion 1 1;\r\nSampleTestPlan 3\r\n0 0\r\n+1 -1\r\n200 300;\r\nEndOfFile;')
                action.trigger()
                copy = destination / file.name
                self.assertEqual(Path(page.state["klarf_source"]), copy)
                self.assertEqual(copy.read_bytes(), file.read_bytes())
        self.assertEqual({page.grid.indices(*cell) for cell in page.grid.cells(inspected=True)},
                         {(0, 0), (1, -1)})
        self.assertTrue(page.vi_section.isHidden())
        page.undo_button.click()
        self.assertEqual(page.state, before)
        self.assertFalse(page.vi_section.isHidden())
        page.redo_button.click()
        self.assertEqual(Path(page.state["klarf_source"]), copy)

    def test_import_klarf_collision_reimport_and_finish(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder) / "KlarfDir"
            page = self.editor(klarf_dir=directory)
            file = Path(folder) / "sample.001"
            file.write_bytes(b"SampleTestPlan 1 0 0;")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(file), "")):
                page._import_klarf()
                page._import_klarf()
                self.assertEqual(list(directory.iterdir()), [directory / file.name])
                file.write_bytes(b"SampleTestPlan 2 0 0 1 0;")
                page._import_klarf()
            self.assertEqual((directory / file.name).read_bytes(), b"SampleTestPlan 1 0 0;")
            stored = Path(page.state["klarf_source"])
            self.assertNotEqual(stored.name, file.name)
            self.assertEqual(stored.read_bytes(), file.read_bytes())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(stored), "")):
                page._import_klarf()
            self.assertEqual(len(list(directory.iterdir())), 2)
            page.finish_button.click()
            self.assertEqual(page.result_state["selected_count"], 2)
            self.assertEqual(page.result_state["klarf_source"], str(stored))

    def test_klarf_cancel_bad_records_and_storage_failure_leave_plan_alone(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder) / "KlarfDir"
            page = self.editor(klarf_dir=directory)
            before = deepcopy(page.state)
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
                page._import_klarf()
            source = Path(folder) / "bad.001"
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")), \
                    patch.object(QMessageBox, "warning") as warning:
                for record in ("SampleTestPlan 2 0 0;", "SampleTestPlan 1 0.5 1;", "DefectList 0 0;"):
                    source.write_text(record, encoding="utf-8")
                    page._import_klarf()
                source.write_text("SampleTestPlan 1 0 0;", encoding="utf-8")
                with patch("puma_ui.modules.inspection_tests.sample_plan._store_klarf", side_effect=PermissionError):
                    page._import_klarf()
                self.assertEqual(warning.call_count, 4)
            self.assertEqual(page.state, before)
            self.assertEqual(list(directory.iterdir()), [])
            self.assertFalse(page.canvas.history)
            self.assertFalse(page.changed)

    def test_klarf_directory_uses_simulator_store_or_configured_share(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, PUMA_KLARF_DIR=""):
            store = RecipeStore(Path(folder) / "recipes.json")
            self.assertEqual(klarf_directory(store), Path(folder) / "KlarfDir")
            share = r"\\KTInsptr1234\Usr\KlarfDir"
            store.update_preferences({"klarf_dir": share})
            self.assertEqual(klarf_directory(store), Path(share))
            os.environ["PUMA_KLARF_DIR"] = folder
            self.assertEqual(klarf_directory(store), Path(folder))

    def test_master_buttons_are_visible_and_replace_one_independent_snapshot(self):
        page = self.editor()
        self.assertTrue(page.vi_section.isHidden())
        store = page.command_buttons["Store as Master Plan"]
        load = page.command_buttons["Load Master Plan"]
        self.assertTrue(store.isVisibleTo(page) and load.isVisibleTo(page))
        self.assertFalse(load.isEnabled())
        page.command_buttons["Row Pattern"].click()
        rows = set(page.grid.cells(inspected=True))
        store.click()
        self.assertTrue(load.isEnabled())
        self.assertTrue(page.vi_section.isHidden())
        page.annular_buttons["entire"].click()
        load.click()
        self.assertTrue(page.vi_section.isVisibleTo(page))
        self.assertEqual(set(page.grid.cells(inspected=True)), rows)
        self.assertFalse(page.canvas.history)
        page.grid_pitch.setValue(4)
        store.click()
        self.assertEqual(len(page.state["master_plans"]), 1)
        self.assertNotIn("loaded_from_master", page.state["master_plans"]["Master Sample Plan"])
        page.grid_pitch.setValue(1)
        load.click()
        self.assertEqual(page.grid_pitch.value(), 4)

    def test_storage_is_a_per_test_snapshot_with_undo_and_cancel(self):
        tests = [default_test(1), default_test(2)]
        tests[1]["sample_plan"]["storage_sample_plan"] = {"coverage": 25}
        setup = TestsSetupDialog(tests)
        self.addCleanup(setup.deleteLater)
        setup.current_test = 0
        setup._sample_plan()
        page = setup.sample_plan_page
        page.command_buttons["Row Pattern"].click()
        apply = page.command_buttons["Apply Test Plan to Storage"]
        apply.click()
        saved = deepcopy(page.state["storage_sample_plan"])
        self.assertEqual(saved["selected_count"], len(list(page.grid.cells(inspected=True))))
        self.assertTrue(saved["overrides"])
        page.undo_button.click()
        self.assertNotIn("storage_sample_plan", page.state)
        page.redo_button.click()
        page.annular_buttons["entire"].click()
        self.assertFalse(page.state["overrides"])
        self.assertEqual(page.state["storage_sample_plan"], saved)
        page.command_buttons["Store as Master Plan"].click()
        page.finish_button.click()
        self.assertNotIn("storage_sample_plan", setup.master_sample_plan)
        setup._sample_plan()
        page = setup.sample_plan_page
        page.command_buttons["Apply Test Plan to Storage"].click()
        self.assertNotIn("storage_sample_plan", page.state["storage_sample_plan"])
        self.assertFalse(page.state["storage_sample_plan"]["overrides"])
        page.reject()
        self.assertEqual(setup.tests[0]["sample_plan"]["storage_sample_plan"], saved)
        setup.copy_current_sample_plan()
        setup.current_test = 1
        setup.paste_current_sample_plan()
        self.assertEqual(setup.tests[1]["sample_plan"]["storage_sample_plan"], {"coverage": 25})
        setup._sample_plan()
        setup.sample_plan_page.command_buttons["Load Master Plan"].click()
        setup.sample_plan_page.finish_button.click()
        self.assertEqual(setup.tests[1]["sample_plan"]["storage_sample_plan"], {"coverage": 25})

    def test_vi_is_static_text_after_loading_a_master(self):
        page = self.editor()
        page.command_buttons["Store as Master Plan"].click()
        page.command_buttons["Load Master Plan"].click()
        page.show()
        QApplication.processEvents()
        self.assertFalse(page.vi_section.findChildren(QPushButton))
        labels = page.vi_section.findChildren(QLabel)
        self.assertEqual([label.text() for label in labels],
                         ["VI", "VI Sample Plan", "Apply Test Sample Plan to VI"])
        before = deepcopy(page.state)
        for label in labels[1:]:
            self.assertTrue(label.isVisible())
            self.assertNotIn(label.text(), page.command_buttons)
            self.assertEqual(label.focusPolicy(), Qt.NoFocus)
            self.assertEqual(label.textInteractionFlags(), Qt.NoTextInteraction)
            QTest.mouseClick(label, Qt.LeftButton)
        self.assertEqual(page.state, before)
        self.assertIsNone(page.vi_plan)
        page.finish_button.click()
        self.assertNotIn("vi_sample_plan", page.result_state)

    def test_master_cross_test_finish_cancel_replace_and_vi_isolation(self):
        tests = [default_test(1), default_test(2)]
        tests[1]["sample_plan"]["vi_sample_plan"] = {"coverage": 12}
        setup = TestsSetupDialog(tests)
        self.addCleanup(setup.deleteLater)

        def edit(index):
            setup.current_test = index
            setup.module_buttons["Sample Plan"].click()
            return setup.sample_plan_page

        source = edit(0)
        source.state["coverage"] = 50
        source.command_buttons["Row Pattern"].click()
        source.command_buttons["Store as Master Plan"].click()
        source.finish_button.click()
        self.assertEqual(setup.tests[1]["sample_plan"], tests[1]["sample_plan"])
        original = deepcopy(setup.tests[0])
        self.assertNotIn("master_plans", original["sample_plan"])
        target = edit(1)
        self.assertTrue(target.command_buttons["Load Master Plan"].isEnabled())
        self.assertTrue(target.vi_section.isHidden())
        target.command_buttons["Load Master Plan"].click()
        self.assertFalse(target.vi_section.isHidden())
        self.assertEqual(target.state["overrides"], original["sample_plan"]["overrides"])
        target.state["coverage"] = 25
        target.command_buttons["Store as Master Plan"].click()
        target.reject()
        self.assertEqual(setup.master_sample_plan["coverage"], 50)
        self.assertEqual(setup.tests[1]["sample_plan"], tests[1]["sample_plan"])
        target = edit(1)
        self.assertTrue(target.vi_section.isHidden())
        target.command_buttons["Load Master Plan"].click()
        target.finish_button.click()
        self.assertEqual(setup.tests[1]["coverage"], 50)
        self.assertEqual(setup.tests[1]["sample_plan"]["vi_sample_plan"]["coverage"], 12)
        target = edit(1)
        self.assertFalse(target.vi_section.isHidden())
        target.state["coverage"] = 25
        target.command_buttons["Store as Master Plan"].click()
        target.finish_button.click()
        self.assertEqual(setup.master_sample_plan["coverage"], 25)
        self.assertEqual(setup.tests[0], original)
        source = edit(0)
        self.assertTrue(source.vi_section.isHidden())
        source.command_buttons["Load Master Plan"].click()
        self.assertEqual(source.state["coverage"], 25)

    def test_pasting_another_tests_plan_does_not_count_as_loading_the_master(self):
        first = default_test(1)
        first["sample_plan"]["loaded_from_master"] = True
        setup = TestsSetupDialog([first, default_test(2)], master_sample_plan={"coverage": 50})
        self.addCleanup(setup.deleteLater)
        setup.current_test = 0
        setup.copy_current_sample_plan()
        setup.current_test = 1
        setup.paste_current_sample_plan()
        setup.module_buttons["Sample Plan"].click()
        self.assertTrue(setup.sample_plan_page.vi_section.isHidden())
        self.assertTrue(setup.tests[0]["sample_plan"]["loaded_from_master"])

    def test_legacy_master_is_available_from_other_tests_without_copying_vi(self):
        old = default_test(2)
        old["sample_plan"]["master_plans"] = {
            "Master Sample Plan": {"coverage": 25, "vi_sample_plan": {"coverage": 50}},
            "Other": {"coverage": 100},
        }
        setup = TestsSetupDialog([default_test(1), old])
        self.addCleanup(setup.deleteLater)
        self.assertEqual(setup.master_sample_plan, {"coverage": 25})
        setup.module_buttons["Sample Plan"].click()
        editor = setup.sample_plan_page
        editor.command_buttons["Load Master Plan"].click()
        self.assertEqual(editor.state["coverage"], 25)
        self.assertIsNone(editor.vi_plan)
        self.assertIn("master_plans", old["sample_plan"])

    def test_named_master_in_more_uses_the_same_slot(self):
        more = MasterSamplePlanDialog({})
        self.addCleanup(more.deleteLater)
        self.assertFalse(more.load_button.isEnabled())
        for name, value in (("first", 25), ("last", 50)):
            more.name.setEditText(name)
            more.result_state["coverage"] = value
            more._store()
        self.assertEqual(list(more.result_state["master_plans"]), ["last"])
        page = self.editor(more.result_state)
        self.assertTrue(page.vi_section.isHidden())
        more.load_button.click()
        self.assertFalse(self.editor(more.result_state).vi_section.isHidden())
        page.state["coverage"] = 100
        page.command_buttons["Load Master Plan"].click()
        self.assertEqual(page.state["coverage"], 50)

    def test_annular_icons_preview_each_mode_without_applying_it(self):
        page = self.editor({"selection_mode": "Secondary Threshold",
                            "colors": {"Secondary Threshold": "#408ac3"}})

        def check_icons(color):
            for key in ("Entire Wafer", "Edge Die", "Outside Die", "Inside Die"):
                button = page.command_buttons[key]
                image = button.icon().pixmap(button.iconSize()).toImage()
                self.assertTrue(any(image.pixelColor(x, y).name() == color
                                    for x in range(image.width()) for y in range(image.height())), key)

        page.command_buttons["Store as Master Plan"].click()
        page.command_buttons["Load Master Plan"].click()
        check_icons("#408ac3")
        for button in page.mode_buttons:
            button.click()
            check_icons(page.state["colors"][button.text()])
            self.assertFalse(page.state["overrides"])
            self.assertFalse(page.canvas.history)
        page.command_buttons["Load Master Plan"].click()
        check_icons("#408ac3")
        page.mode_buttons[3].click()
        check_icons(page.state["colors"]["Do Not Report"])

    def test_entire_wafer_restores_skipped_dies_and_respects_map_limits(self):
        layout = dict(self.layout, invalid_die=[[7, 7]], inner_die_defined=True,
                      inner_die_columns=3, inner_die_rows=2)
        for name in ("Full Die", "Partial Die", "Inner Die"):
            with self.subTest(inspection_type=name):
                page = SamplePlanDialog(wafer_map=layout)
                self.addCleanup(page.deleteLater)
                page.inspection_type_buttons[name].click()
                expected = {page.grid.key(*cell) for cell in page.grid.cells()}
                self.assertNotIn(page.grid.key(7, 7), expected)
                self.assertTrue(expected)
                for index in (2, 3, 1, 0):
                    button = page.mode_buttons[index]
                    button.click()
                    page.command_buttons["Entire Wafer"].click()
                    self.assertEqual(page.state["overrides"],
                                     dict.fromkeys(expected, button.text()) if index else {})
                page.undo_button.click()
                self.assertEqual(page.state["overrides"], dict.fromkeys(expected, "Secondary Threshold"))
                page.redo_button.click()
                self.assertEqual(page.state["overrides"], {})

    def test_edge_dies_change_only_outermost_valid_cells_in_each_row(self):
        # Three rows with a gap, a single die, and an adjacent pair. Other rows are empty.
        valid = {(3, 6), (4, 6), (6, 6), (7, 6), (8, 6), (10, 6), (7, 7), (5, 8), (6, 8)}
        edges = {(3, 6), (10, 6), (7, 7), (5, 8), (6, 8)}
        invalid = [[c, r] for r in range(15) for c in range(15) if (c, r) not in valid]
        layout = dict(self.layout, invalid_die=invalid)
        page = SamplePlanDialog(wafer_map=layout)
        self.addCleanup(page.deleteLater)
        grid = page.grid
        self.assertEqual(set(grid.cells()), valid)
        page.mode_buttons[2].click()
        page.canvas._apply_cells([(3, 6), (4, 6)])
        page.mode_buttons[3].click()
        page.canvas._apply_cells([(8, 6)])
        initial = deepcopy(page.state["overrides"])
        page.mode_buttons[1].click()
        page.command_buttons["Edge Die"].click()
        expected = dict(initial)
        expected.update({grid.key(*cell): "Secondary Threshold" for cell in edges})
        self.assertEqual(page.state["overrides"], expected)
        self.assertIn("applied Secondary Threshold to 5 die", page.status.text())
        page.mode_buttons[0].click()
        self.assertEqual(page.state["overrides"], expected)
        page.undo_button.click()
        self.assertEqual(page.state["overrides"], initial)
        page.redo_button.click()
        page.finish_button.click()
        reopened = SamplePlanDialog(page.result_state, wafer_map=layout)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.state["overrides"], expected)
        reopened.command_buttons["Edge Die"].click()
        self.assertEqual(reopened.state["overrides"],
                         {grid.key(4, 6): "Do Not Inspect", grid.key(8, 6): "Do Not Report"})

    def test_annular_distance_uses_wafer_radius_and_is_independent_of_exclusion(self):
        for diameter in (200000, 300000):
            layout = dict(self.layout, diameter_um=diameter, edge_distance_um=6000)
            page = SamplePlanDialog(wafer_map=layout)
            self.addCleanup(page.deleteLater)
            self.assertEqual(page.annular_percent.value(), 3)
            self.assertEqual(page.annular_value.value(), diameter * .015)
            page.annular_value.setValue(15000)
            self.assertEqual(page.annular_percent.value(), 3000000 / diameter)
            page.annular_percent.setValue(12)
            self.assertEqual(page.annular_value.value(), diameter * .06)
            self.assertEqual(page.grid.annular_radius, diameter * .44)
            self.assertEqual(page.state["edge_exclusion_value"], 6000)
            self.assertFalse(page.state["overrides"])
            page.finish_button.click()
            restored = SamplePlanDialog(page.result_state, wafer_map=layout)
            self.addCleanup(restored.deleteLater)
            self.assertEqual(restored.annular_percent.value(), 12)
            self.assertEqual(restored.state["edge_exclusion_value"], 6000)

    def test_typing_fractional_radius_updates_microns_without_reformatting_input(self):
        page = self.editor()
        page.show()
        self.app.processEvents()
        page.annular_percent.setFocus()
        page.annular_percent.selectAll()
        QTest.keyClicks(page.annular_percent, "12.5")
        QTest.keyClick(page.annular_percent, Qt.Key_Tab)
        self.assertEqual(page.annular_percent.value(), 12.5)
        self.assertEqual(page.annular_value.value(), 18750)

    def test_inside_outside_partition_each_map_without_clipping(self):
        layout = dict(self.layout, inner_die_defined=True, inner_die_columns=3, inner_die_rows=2,
                      invalid_die=[[7, 7]], edge_distance_um=6000)
        for name in ("Full Die", "Partial Die", "Inner Die"):
            with self.subTest(inspection_type=name):
                page = SamplePlanDialog(wafer_map=layout)
                self.addCleanup(page.deleteLater)
                page.inspection_type_buttons[name].click()
                grid = page.grid
                original = set(grid.cells())
                radius = grid.inspection_radius
                page.annular_value.setValue(30000)
                inside = {c for c in original if grid.distances(*c)[1] <= 120000}
                outside = original - inside
                self.assertTrue(inside and outside)
                page.command_buttons["Outside Die"].click()
                self.assertFalse(page.state["overrides"])
                self.assertTrue(page.annular_buttons["outside"].isChecked())
                page.mode_buttons[1].click()
                self.assertTrue(page.annular_buttons["outside"].isChecked())
                self.assertEqual({c for c in original if grid.mode(*c) == "Secondary Threshold"}, outside)
                page.mode_buttons[3].click()
                page.command_buttons["Inside Die"].click()
                self.assertEqual({c for c in original if grid.mode(*c) == "Do Not Report"}, inside)
                page.mode_buttons[0].click()
                page.command_buttons["Inside Die"].click()
                self.assertEqual({c for c in original if grid.mode(*c) == "Primary Threshold"}, inside)
                self.assertEqual({c for c in original if grid.mode(*c) == "Secondary Threshold"}, outside)
                self.assertEqual(grid.inspection_radius, radius)
                self.assertEqual(set(grid.cells()), original)
                page.undo_button.click()
                self.assertEqual({c for c in original if grid.mode(*c) == "Do Not Report"}, inside)

    def test_switch_scope_in_one_mode_replaces_previous_assignment(self):
        for index in range(4):
            page = self.editor()
            grid = page.grid
            page.annular_value.setValue(30000)
            cells = set(grid.cells())
            inside = {c for c in cells if grid.distances(*c)[1] <= 120000}
            scopes = {"entire": cells, "edge": set(grid.edge_cells()),
                      "outside": cells - inside, "inside": inside}
            # Include saved assignments on both sides, including a skipped die.
            page.mode_buttons[2].click()
            page.canvas._apply_cells([next(iter(inside))])
            page.mode_buttons[3].click()
            page.canvas._apply_cells([next(iter(scopes["edge"]))])
            original = {cell: grid.mode(*cell) for cell in cells}
            mode = page.mode_buttons[index]
            mode.click()
            for name, target in scopes.items():
                page.annular_buttons[name].click()
                self.assertTrue(mode.isChecked())
                self.assertTrue(page.finish_button.isEnabled())
                self.assertEqual([k for k, b in page.annular_buttons.items() if b.isChecked()], [name])
                self.assertEqual(page.canvas.selection.cells, target)
                self.assertEqual({c: grid.mode(*c) for c in cells},
                                 {c: mode.text() if c in target else original[c] for c in cells})
            page.undo_button.click()
            self.assertEqual(page.canvas.selection.cells, scopes["outside"])
            page.redo_button.click()
            self.assertEqual(page.canvas.selection.cells, inside)
            page.annular_buttons["edge"].click()
            page.finish_button.click()
            reopened = self.editor(page.result_state)
            self.assertIsNone(reopened.canvas.selection)
            self.assertEqual({c: reopened.grid.mode(*c) for c in cells},
                             {c: mode.text() if c in scopes["edge"] else original[c] for c in cells})

    def test_switch_to_rows_and_back_then_commit_by_editing_a_die(self):
        page = self.editor()
        page.mode_buttons[1].click()
        page.annular_buttons["entire"].click()
        page.command_buttons["Row Pattern"].click()
        self.assertTrue(page.command_buttons["Row Pattern"].isChecked())
        cells = set(page.grid.cells())
        self.assertEqual(page.canvas.selection.cells, {c for c in cells if c[1] % 2 == 0})
        page.annular_buttons["edge"].click()
        self.assertFalse(page.command_buttons["Row Pattern"].isChecked())
        edges = set(page.grid.edge_cells())
        self.assertEqual({c for c in cells if page.grid.mode(*c) == "Secondary Threshold"}, edges)
        page.canvas._apply_cells([(7, 7)])
        self.assertIsNone(page.canvas.selection)
        page.mode_buttons[3].click()
        page.annular_buttons["entire"].click()
        page.annular_buttons["edge"].click()
        self.assertEqual(page.grid.mode(7, 7), "Secondary Threshold")

    def test_scope_outline_changes_when_primary_is_already_assigned(self):
        page = self.editor()
        page.show()
        self.app.processEvents()
        page.mode_buttons[0].click()
        page.annular_buttons["entire"].click()
        entire = page.canvas.grab().toImage()
        page.annular_buttons["edge"].click()
        self.assertFalse(page.state["overrides"])
        self.assertNotEqual(entire, page.canvas.grab().toImage())
        page.undo_button.click()
        self.assertEqual(page.canvas.selection.region, "entire")

    def test_random_requires_an_adjacent_pair_and_counts_unreported_references(self):
        page = self.editor(random_mode=True)
        page.mode_buttons[2].click()
        page.command_buttons["Entire Wafer"].click()
        page.mode_buttons[0].click()
        page.canvas._apply_cells([(6, 7), (9, 7)])
        self.assertFalse(page.finish_button.isEnabled())
        self.assertIn("row(s) 8", page.guidance.text())
        recipe = {"wafer_map": self.layout, "tests": [
            {"name": "Test 1", "mode": "Random", "sample_plan": page.state}]}
        errors = validate_run_setup({"lot_id": "L", "selected_tests": ["Test 1"]}, recipe)
        self.assertTrue(any("two adjacent" in message for message in errors))
        page.mode_buttons[3].click()
        page.canvas._apply_cells([(7, 7)])
        self.assertTrue(page.finish_button.isEnabled())
        self.assertIn("Three adjacent", page.guidance.text())
        page.canvas._apply_cells([(8, 7)])
        self.assertEqual(page.guidance.text(), "")
        page.finish_button.click()
        self.assertEqual(page.result_state["selected_count"], 4)

    def test_area_excludes_references_but_scan_count_includes_them(self):
        for layout in (self.layout, {}):
            plan = {"overrides": {}}
            recipe = {"wafer_map": layout, "tests": [{"name": "Test 1", "sample_plan": plan}]}
            def stats():
                return lot_wafer_statistics([], ["Test 1"], recipe)
            full = stats()
            plan["overrides"]["0,0"] = "Do Not Report"
            reference = stats()
            plan["overrides"]["0,0"] = "Do Not Inspect"
            skipped = stats()
            self.assertEqual(full["inspected_die_count"], reference["inspected_die_count"])
            self.assertEqual(skipped["inspected_die_count"], full["inspected_die_count"] - 1)
            self.assertEqual(reference["area"], skipped["area"])
            self.assertLess(float(reference["area"]), float(full["area"]))

    def test_threshold_selection_per_die_and_channel(self):
        algorithms = {name: {"run": True, "channels": [{"Threshold": 1}, {"Threshold": value}]}
                      for name, value in (("HLAT", 6), ("Secondary HLAT", 9))}
        tests = [{"name": "Test 1", "sensitivity": {"regions": {"R1": {"algorithms": algorithms}}},
                  "sample_plan": {"overrides": {"1,0": "Secondary Threshold",
                                                "2,0": "Do Not Report", "3,0": "Do Not Inspect"}}}]
        candidates = [dict(id=i+1, die_x=i, die_y=0, channel=2) for i in range(4)]
        scan, report = apply_sample_plans(candidates, tests, include_unreported=True)
        rows, _ = apply_sensitivity_settings(scan, tests)
        self.assertEqual(len(rows), 3)
        self.assertEqual(report["Test 1"]["reported_defects"], 2)
        self.assertEqual(rows[0]["detection_parameters"], {"HLAT": {"Threshold": 6}})
        self.assertEqual(rows[1]["detection_parameters"], {"Secondary HLAT": {"Threshold": 9}})
        self.assertEqual(rows[2]["sample_plan_mode"], "Do Not Report")

    def test_drag_then_undo_as_one_change(self):
        page = self.editor()
        page.show()
        self.app.processEvents()
        page.mode_buttons[1].click()
        canvas = page.canvas
        x, y, side, _ = canvas._geometry()
        def center(col, row):
            left, top = page.grid.corner(col, row)
            scale = side / page.grid.diameter
            return QPointF(x + side/2 + scale*(left + page.grid.width/2),
                           y + side/2 + scale*(top + page.grid.height/2)).toPoint()
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, center(8, 8))
        QTest.mouseMove(canvas, center(6, 7))
        self.app.processEvents()
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, center(6, 7))
        self.assertEqual(len(page.state["overrides"]), 6)
        page.undo_button.click()
        self.assertEqual(page.state["overrides"], {})
        page.redo_button.click()
        self.assertEqual(len(page.state["overrides"]), 6)

    def test_primary_alternate_rows_limit_the_scan_and_survive_finish(self):
        page = self.editor()
        self.assertEqual(page.row_pattern.currentText(), "50% of rows")
        eligible = set(page.grid.cells())
        expected = {cell for cell in eligible if cell[1] % 2 == 0}
        page.command_buttons["Row Pattern"].click()
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        self.assertEqual(page.canvas.selection.cells, expected)
        self.assertTrue(all(page.grid.mode(*cell) == "Do Not Inspect" for cell in eligible - expected))
        page.undo_button.click()
        self.assertEqual(set(page.grid.cells(inspected=True)), eligible)
        page.redo_button.click()
        page.finish_button.click()
        reopened = self.editor(page.result_state)
        self.assertEqual(set(reopened.grid.cells(inspected=True)), expected)
        self.assertEqual(reopened.row_pattern.currentText(), "50% of rows")

    def test_apply_custom_rows_then_replace_with_percentage_and_restore(self):
        page = self.editor()
        page.mode_buttons[1].click()
        eligible = set(page.grid.cells())
        page.row_start.setValue(3)
        page.row_count_control.setValue(2)
        page.row_interval_control.setValue(5)
        self.assertEqual(page.row_pattern.currentText(), "Number of rows")
        self.assertEqual(page.state["row_offset"], 0)
        self.assertEqual(set(page.grid.cells(inspected=True)), eligible)
        apply = page.command_buttons["Row Pattern"]
        apply.click()
        expected = {cell for cell in eligible if cell[1] in (2, 3, 7, 8, 12, 13)}
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        self.assertTrue(all(page.grid.mode(*cell) == "Secondary Threshold" for cell in expected))
        page.row_start.setValue(1)
        page.row_pattern.setCurrentText("75% of rows")
        self.assertEqual((page.row_count_control.value(), page.row_interval_control.value()), (3, 4))
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        apply.click()
        preset = {cell for cell in eligible if cell[1] % 4 < 3}
        self.assertEqual(set(page.grid.cells(inspected=True)), preset)
        page.undo_button.click()
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        self.assertEqual(page.row_start.value(), 3)
        self.assertEqual((page.row_count_control.value(), page.row_interval_control.value()), (2, 5))
        page.redo_button.click()
        self.assertEqual(page.row_pattern.currentText(), "75% of rows")
        self.assertEqual(set(page.grid.cells(inspected=True)), preset)

    def test_grouped_rows_keep_their_period_and_reporting_only_targets_matches(self):
        page = self.editor()
        page.row_interval_control.setValue(4)
        page.row_count_control.setValue(2)
        page.command_buttons["Row Pattern"].click()
        expected = {cell for cell in page.grid.cells() if cell[1] % 4 < 2}
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        page.mode_buttons[3].click()
        page.row_pattern.setCurrentText("25% of rows")
        page.command_buttons["Row Pattern"].click()
        self.assertEqual(set(page.grid.cells(inspected=True)), expected)
        for cell in expected:
            mode = "Do Not Report" if cell[1] % 4 == 0 else "Primary Threshold"
            self.assertEqual(page.grid.mode(*cell), mode)

    def test_row_percentage_and_existing_vi_data_round_trip(self):
        legacy_vi = {"inspection_type": "Partial Die", "partial_die_edge_exclusion_um": 3800,
                     "overrides": {"0,0": "Secondary Threshold"}}
        page = self.editor({"vi_sample_plan": deepcopy(legacy_vi)})
        page.mode_buttons[2].click()
        page.row_start.setValue(3)
        page.row_pattern.setCurrentText("25% of rows")
        page.command_buttons["Row Pattern"].click()
        self.assertEqual({r for c, r in page.grid.cells() if page.grid.mode(c, r) == "Do Not Inspect"},
                         {2, 6, 10})
        page.command_buttons["Store as Master Plan"].click()
        page.command_buttons["Load Master Plan"].click()
        self.assertTrue(page.vi_section.isVisibleTo(page))
        page.finish_button.click()
        saved = deepcopy(page.result_state)
        self.assertEqual(saved["inspection_type"], "Full Die")
        self.assertEqual(saved["vi_sample_plan"], legacy_vi)
        reopened = self.editor(saved)
        self.assertTrue(reopened.vi_section.isVisibleTo(reopened))
        self.assertEqual(reopened.row_interval_control.value(), 4)
        self.assertEqual(reopened.row_start.value(), 3)
        self.assertEqual(reopened.grid.mode(7, 6), "Do Not Inspect")
        self.assertEqual(reopened.vi_plan, legacy_vi)
        reopened.reject()
        self.assertEqual(saved, page.result_state)
        self.assertIsNone(reopened.result_state)

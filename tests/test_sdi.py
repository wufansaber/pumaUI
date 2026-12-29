"""Single Die Inspection, figures 4-146 and 4-147."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.sdi import SingleDieInspectionDialog
from puma_ui.modules.inspection_tests.sdi_analysis import analyze_box, correlations, pixel_box, summarize_boxes
from manual_ui_helpers import QTest, click
from puma_ui.photo_wafer import die_rect, photo_die
from puma_ui.qt_compat import QApplication, QDialog, QPointF, Qt


class SingleDieTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.groups = [
            dict(name="Logic", kind="CA", threshold="R1", areas=[[.05, .05, .25, .4]]),
            dict(name="Other", kind="CA", threshold="R1", areas=[[.05, .5, .2, .3]]),
            dict(name="Array", kind="CA", threshold="R2", areas=[[.48, .32, .32, .48]]),
        ]

    def editor(self, state=None, **options):
        w = SingleDieInspectionDialog(state or {}, self.groups, **options)
        self.addCleanup(w.deleteLater)
        w.show()
        self.app.processEvents()
        return w

    def test_wafer_access_and_cancel(self):
        test = default_test(1)
        test["care_areas"]["groups"] = self.groups
        page = TestsSetupDialog([test], wafer_loaded=False, wafer_aligned=False)
        self.addCleanup(page.deleteLater)
        before = deepcopy(page.tests[0]["segmentation"])
        page.module_buttons["Sensitivity\nSetup"].click()
        entry = page.sensitivity_buttons["sdi"]
        self.assertFalse(entry.isEnabled())
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=False, wafer_geometry_defined=True)
        self.assertFalse(entry.isEnabled())
        page.stage_orientation = "mismatch"
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.assertFalse(entry.isEnabled())
        page.stage_orientation = page.tests[0]["orientation"]
        page._refresh_module_buttons()
        self.assertTrue(entry.isEnabled())
        entry.click()
        w = page.sensitivity_editor
        self.assertIs(w.window(), page)
        self.assertFalse(page._sensitivity_dirty())
        w.table.cellWidget(w.rows["Array"], 1).click()
        self.assertTrue(w.measure_button.isEnabled())
        page.update_wafer_context(wafer_loaded=False, wafer_aligned=False, wafer_geometry_defined=True)
        self.assertFalse(w.measure_button.isEnabled())
        self.assertFalse(entry.isEnabled())
        w.reject()
        self.assertEqual(before, page.tests[0]["segmentation"])
        page.wafer_type = "Blank"
        page.update_wafer_context(wafer_loaded=True, wafer_aligned=True, wafer_geometry_defined=True)
        self.assertFalse(entry.isEnabled())

    def test_region_selection_remeasure_and_box(self):
        w = self.editor()
        header = w.table.cellWidget(w.headers["R1"], 1)
        header.click()
        self.assertTrue(all(w.records[n]["enabled"] for n in ("Logic", "Other")))
        self.assertFalse(w.records["Array"].get("enabled"))
        w._collapse(True)
        self.assertTrue(w.table.isRowHidden(w.rows["Logic"]))
        w.canvas.set_stage_position(.1, .2)
        self.assertEqual(w.current, "Logic")
        self.assertFalse(w.table.isRowHidden(w.rows["Logic"]))
        w._measure()
        previous = deepcopy(w.records["Other"])
        self.assertTrue(w.result_state["measured"])
        click(w.edit_box)
        w.canvas.set_stage_position(.195, .25)
        click(w.box_editor.mark)
        click(w.box_editor.cancel)
        self.assertTrue(w.result_state["measured"])
        self.assertEqual(w.boxes["Logic"][0][0], .05)
        click(w.edit_box)
        w.canvas.set_stage_position(.195, .25)
        click(w.box_editor.mark)
        click(w.box_editor.done)
        self.assertFalse(w.result_state["measured"])
        self.assertIsNone(w.preview.rendered)
        self.assertAlmostEqual(w.records["Logic"]["image_box"][0], .07)
        self.assertEqual(w.records["Other"], previous)
        w._measure()
        self.assertTrue(w.result_state["measured"])
        w._finish()
        self.assertEqual(w.result(), QDialog.Accepted)
        again = self.editor(w.result_state)
        self.assertEqual(again.records, w.records)
        again.table.cellWidget(again.rows["Logic"], 1).click()
        self.assertEqual(again.table.cellWidget(again.headers["R1"], 1).checkState(), Qt.PartiallyChecked)

    def test_photo_views_and_channel_tabs(self):
        state = dict(photo_rect=die_rect(), groups={"Array": dict(enabled=True)})
        channel = dict(type="Median Based Segmentation",
                       breaks=[dict(axis="Histogram", position=.5, group=0)], segment_groups=[0, 1])
        w = self.editor(state, regions={"R2": dict(channels=[channel]*3)})
        self.assertIsNone(w.preview.rendered)
        w._measure()
        self.assertEqual(len(w.records["Array"]["feature_scores"]), 3)
        self.assertNotIn("image_box", state["groups"]["Array"])
        rect = pixel_box(self.groups[-1]["areas"][0])
        for i in range(3):
            w.image_channel.setCurrentIndex(i)
            if i:
                self.assertLess(w.image_channel.tabRect(i-1).right(), w.image_channel.tabRect(i).left())
            expected = photo_die(state, i+1).copy(rect).scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.assertEqual(w.preview.image, expected)
        overlay = w.preview.rendered.copy()
        w.show_segmentation.click()
        self.assertNotEqual(overlay, w.preview.rendered)
        border = w.preview.rendered.copy()
        w.show_care_areas.click()
        self.assertNotEqual(border, w.preview.rendered)
        w.auto_scale.click()
        w.scale_sliders[0].setValue(500)
        self.assertEqual(w.scale_values[1].minimum(), 501)
        w.false_color.click()
        self.assertNotEqual(w.preview.rendered, expected)
        w.image_mode.setCurrentText("Processed Image")
        self.assertIsNotNone(w.preview.rendered)
        self.assertNotEqual(w.preview.image, expected)
        w.image_mode.setCurrentText("Graph with Peaks")
        self.assertFalse(w.scale_values[0].isEnabled())
        self.assertIsNotNone(w.preview.rendered)
        w.zoom.setValue(200)
        w.preview.fit()
        self.assertEqual(w.preview.zoom, 1)

    def test_periodic_ncc_and_constant_signal(self):
        values, peak = correlations([[1, 4, 8, 0]*10]*4)
        self.assertEqual(peak, 4)
        self.assertAlmostEqual(values[4], 1)
        self.assertEqual(correlations([[3]*40]*6)[1], 0)

    def test_score_thresholds_and_forced_pattern(self):
        w = self.editor()
        row = w.rows["Logic"]
        w.table.cellWidget(row, 1).click()
        record = w.records["Logic"]
        record.update(feature_scores=[49.9, 50, 75], feature_score=75,
                      detected_pattern_type="Array", minimum_consistency=.4)
        w._refresh()
        self.assertEqual([w.table.item(row, col).background().color().name() for col in (3, 4, 5)],
                         ["#ff4545", "#ffdf31", "#38e644"])
        self.assertEqual(w.table.item(row, 6).text(), "-")
        pattern = w.table.cellWidget(row, 2)
        self.assertEqual(pattern.currentText(), "Array")
        for direction in ("Horizontal", "Vertical"):
            pattern.setCurrentText("Force "+direction)
            self.assertFalse(w.result_state["measured"])
            w.measure_button.click()
            self.assertEqual(pattern.currentText(), direction)

    def test_move_stage_and_incremental_box_capture(self):
        self.groups[0]["areas"].append([.3, .05, .12, .3])
        w = self.editor()
        w.table.cellWidget(w.rows["Other"], 1).click()
        w.table.cellWidget(w.rows["Logic"], 1).click()
        actions = w.measure_button.menu().actions()
        self.assertEqual([a.text() for a in actions], ["Grab Images", "Re-Grab Images"])
        with patch("puma_ui.modules.inspection_tests.sdi.analyze_box", wraps=analyze_box) as analyze:
            actions[0].trigger()
            self.assertEqual(analyze.call_count, 3)
            self.assertEqual(len(w.canvas.boxes), 3)
            self.assertEqual(w.box_choice.itemText(1), "Image box 2")
            record = w.records["Logic"]
            self.assertTrue(0 <= record["minimum_consistency"] <= 1)
            self.assertIsNone(w.records["Other"]["minimum_consistency"])
            first = deepcopy(record["box_results"][0])
            click(w.edit_box)
            edit = w.box_editor
            self.assertTrue(w.move_pad.isVisible())
            self.assertFalse(w.finish.isEnabled())
            click(edit.next)
            self.assertEqual(edit.index, 1)
            click(edit.back)
            self.assertEqual(edit.index, 0)
            click(edit.next)
            point = QPointF(*w.canvas._to_view(.35, .23)).toPoint()
            QTest.mouseClick(w.canvas, Qt.LeftButton, Qt.ShiftModifier, point)
            self.assertAlmostEqual(w.canvas.stage_position[0], .35, delta=.01)
            click(edit.mark)
            click(edit.done)
            self.assertEqual(record["box_results"], [first, None])
            analyze.reset_mock()
            w.measure_button.click()
            self.assertEqual(analyze.call_count, 1)
            self.assertEqual(analyze.call_args.args[1], w.boxes["Logic"][1])
            analyze.reset_mock()
            actions[1].trigger()
            self.assertEqual(analyze.call_count, 3)
            self.assertEqual(record["box_results"][0], first)

    def test_add_box_and_restore_results(self):
        w = self.editor()
        w.table.cellWidget(w.rows["Logic"], 1).click()
        w._measure()
        click(w.edit_box)
        edit = w.box_editor
        click(edit.add_box)
        self.assertFalse(edit.done.isEnabled())
        w.canvas.set_stage_position(.8, .55)
        click(edit.mark)
        click(edit.done)
        self.assertEqual(w.records["Logic"]["box_count"], 2)
        w._measure()
        self.assertEqual(w.box_choice.currentIndex(), 1)
        self.assertTrue(w._image_mask(pixel_box(w.boxes["Logic"][1]), w.preview.image).isEmpty())
        w._finish()
        again = self.editor(w.result_state)
        self.assertEqual(again.records, w.records)
        self.assertEqual(again.box_choice.count(), 2)
        again.box_choice.setCurrentIndex(1)
        self.assertEqual(again.preview.image, w.preview.image)

    def test_minimum_pitch_agreement(self):
        results = [dict(feature_scores=[70, 75, 80], feature_score=80, axis=0,
                        detected_pattern_type="Array", cell_pitch_x=x, cell_pitch_y=y)
                   for x, y in [(4, 5), (4, 4), (3, 4)]]
        record = dict(box_results=results)
        summarize_boxes(record)
        self.assertEqual(record["minimum_consistency"], .75)
        results[1]["cell_pitch_y"] = 0
        summarize_boxes(record)
        self.assertEqual(record["minimum_consistency"], 0)

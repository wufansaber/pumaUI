"""Region selection, display transforms and edits in the inline Segmentation Setup."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events, visible_button
from puma_ui.demo_content import demo_recipe
from puma_ui.modules.inspection_tests.segmentation import SegmentationSetupDialog
from puma_ui.modules.inspection_tests.segment_map import (
    OWN, SegmentMap, SegmentProfile, TYPES, dilate, validate_segmentation_regions,
)
from puma_ui.modules.inspection_tests.sensitivity import SensitivityDialog
from puma_ui.qt_compat import QApplication, QColor, QDialog, QImage, QMessageBox, QPointF, Qt
from puma_ui.recipe_store import RecipeStore


class SegmentationSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.test = demo_recipe()["tests"][0]
        self.state = self.test["segmentation"]
        care = self.test["care_areas"]
        self.editor = SegmentationSetupDialog(
            self.state["regions"], care["thresholds"], sites=self.state["sites"], care_state=care,
        )
        self.addCleanup(self.editor.deleteLater)
        self.addCleanup(self.editor.hide)
        self.editor.resize(1060, 580)
        self.editor.show()
        process_events()

    def test_sites_keep_original_numbers_and_empty_regions_clear_preview(self):
        w = self.editor
        self.assertEqual([entry[0] for entry in w.site_selector.entries], [1, 3])
        click(w.site_selector.tiles[1])
        self.assertEqual(w.plot.image, w.captures[2][2][0])
        w.channel.setCurrentIndex(2)
        self.assertEqual(w.plot.image, w.captures[2][2][2])
        w.region_list.selectRow(1)
        self.assertEqual([entry[0] for entry in w.site_selector.entries], [2])
        self.assertEqual(w.plot.image, w.captures[1][2][2])
        original_size = w.site_selector.tiles[0].size()
        w.thumbnail_zoom.setValue(150)
        self.assertGreater(w.site_selector.tiles[0].width(), original_size.width())
        w.masks["R3"] = w.masks["R2"].subtracted(w.masks["R2"])
        w.region_list.selectRow(2)
        self.assertEqual(w.site_selector.count(), 0)
        self.assertIsNone(w.image_view.rendered)
        self.assertFalse(w.break_buttons["Auto Breaks"].isEnabled())

    def test_lut_and_overlays_do_not_change_signal_or_breaks(self):
        w = self.editor
        view = w.image_view
        raw = w.plot.image.copy()
        histogram = w.plot.histogram.copy()
        self.assertGreater(sum(histogram), 0)
        self.assertLess(sum(histogram), 96*96)
        original = deepcopy(w.plot.breaks)
        self.assertTrue(w.auto_scale.isChecked())
        self.assertFalse(w.false_colors.isChecked())
        self.assertEqual(view.rendered.pixelColor(0, 0), QColor("#ffff00"))
        self.assertNotEqual(view.rendered.pixelColor(30, 30), QColor("#ffff00"))
        click(w.show_care_areas)
        segmented = view.rendered.copy()
        click(w.show_segmentation)
        self.assertNotEqual(segmented, view.rendered)
        self.assertTrue(view.rendered.isGrayscale())
        click(w.false_colors)
        self.assertFalse(view.rendered.isGrayscale())
        automatic = view.rendered.copy()
        click(w.auto_scale)
        self.assertTrue(all(item.isEnabled() for item in w.scale_values))
        w.scale_sliders[0].setValue(1200)
        w.scale_values[1].setValue(2250)
        self.assertEqual([v.value() for v in w.scale_sliders], [1200, 2250])
        self.assertNotEqual(view.rendered, automatic)
        click(w.auto_scale)
        self.assertEqual(automatic, view.rendered)
        self.assertEqual(w.plot.image, raw)
        self.assertEqual(w.plot.histogram, histogram)
        self.assertEqual(w.plot.breaks, original)

    def test_image_zoom_pan_fit_magnifier_and_grid(self):
        w = self.editor
        view = w.image_view
        def drag(start, end):
            QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(view, end)
            QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, end)
        center = view.rect().center()
        delta = QPointF(20, 20).toPoint()
        drag(center - delta, center + delta)
        self.assertGreater(w.zoom.value(), 100)
        click(w.scroll_image)
        before = view.view_rect()
        drag(center, center + delta)
        self.assertGreater(view.view_rect().top(), before.top())
        click(w.fit_button)
        self.assertEqual(w.zoom.value(), 100)
        self.assertEqual(view.focus, QPointF(.5, .5))
        plain = view.grab().toImage()
        click(w.magnifier)
        QTest.mouseMove(view, center)
        lens = view.grab().toImage()
        self.assertNotEqual(lens, plain)
        click(w.magnifier_grid)
        QTest.mouseMove(view, center)
        self.assertNotEqual(view.grab().toImage(), lens)
        click(w.magnifier)
        self.assertFalse(w.magnifier_grid.isChecked())

    def test_map_drag_and_cancel_are_local_to_editor(self):
        w = self.editor
        original = deepcopy(self.state["regions"])
        for channel in (2, 1, 0):
            w.channel.setCurrentIndex(channel)
            click(w.segmentation_type.buttons[0])
        self.assertEqual(w.region_list.item(0, 1).text(), "No Segmentation")
        click(w.segmentation_type.buttons[1])
        click(w.break_buttons["Cut Histogram"])
        rect = w.plot._bounds()
        start = QPointF(rect.left()+rect.width()*w.plot.breaks[0]["position"], rect.center().y()).toPoint()
        end = QPointF(rect.left()+rect.width()*.63, rect.center().y()).toPoint()
        QTest.mousePress(w.plot, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(w.plot, end)
        QTest.mouseRelease(w.plot, Qt.LeftButton, Qt.NoModifier, end)
        self.assertAlmostEqual(w.plot.breaks[0]["position"], .63, places=2)
        click(visible_button(w, "Cancel"))
        self.assertEqual(w.result(), QDialog.Rejected)
        self.assertEqual(self.state["regions"], original)

    def test_plot_options_auto_breaks_and_finish(self):
        w = self.editor
        w.region_list.selectRow(1)
        click(w.break_buttons["Auto Breaks"])
        self.assertEqual([b["axis"] for b in w.plot.breaks], ["X", "Y"])
        click(w.show_x_plot)
        self.assertFalse(w.plot.show_x)
        click(w.color_segments)
        self.assertTrue(w.plot.color_segments)
        click(w.break_buttons["Copy"])
        w.channel.setCurrentIndex(1)
        click(w.break_buttons["Delete All"])
        click(w.break_buttons["Paste"])
        self.assertEqual(len(w.plot.breaks), 2)
        w.break_table.selectRow(0)
        click(w.break_buttons["Delete Break"])
        self.assertEqual(w.plot.breaks[0]["group"], 0)
        click(visible_button(w, "Finish"))
        self.assertEqual(w.result(), QDialog.Accepted)
        self.assertEqual(len(w.result_regions["R2"]["channels"][1]["breaks"]), 1)

    def test_assign_intervals_with_mouse_and_keyboard_and_reject_gaps(self):
        w = self.editor
        click(w.break_buttons["Delete All"])
        for level in (1646, 2379, 3164):
            click(w.break_buttons["Cut Histogram"])
            w.break_position.setValue(level)
        self.assertEqual(w.plot.grid.groups, [0, 0, 0, 0])
        click(w.color_segments)
        process_events()

        def select(index):
            cell = dict(w.plot._cells())[index]
            QTest.mouseClick(w.plot, Qt.LeftButton, Qt.NoModifier, cell.center().toPoint())
            process_events()
            self.assertEqual(w.plot.cell, index)
            self.assertTrue(w.group_buttons[1].isVisible())

        select(1)
        QTest.keyClick(w.plot, Qt.Key_2)
        self.assertTrue(w.group_alert.isVisible())
        self.assertIn("consecutive", w.group_alert.toolTip())
        with patch.object(QMessageBox, "warning") as warning:
            w._finish()
            warning.assert_called_once()
        self.assertNotEqual(w.result(), QDialog.Accepted)
        click(w.group_buttons[1])
        self.assertFalse(w.group_alert.isVisible())
        select(2)
        QTest.keyClick(w.plot, Qt.Key_2)
        self.assertEqual(w._current()["segment_groups"], [0, 1, 2, 0])
        select(0)
        click(w.group_buttons[3])
        click(w.break_buttons["Copy"])
        w.channel.setCurrentIndex(1)
        click(w.break_buttons["Paste"])
        self.assertEqual(w.plot.grid.groups, [3, 1, 2, 0])
        w._select_cell(0)
        click(w.group_buttons[0])
        w.channel.setCurrentIndex(0)
        self.assertEqual(w.plot.grid.groups, [3, 1, 2, 0])
        w._select_line(1)
        click(w.break_buttons["Delete Break"])
        self.assertEqual(w.plot.grid.groups, [2, 1, 0])
        w._finish()
        self.assertEqual(w.result(), QDialog.Accepted)

    def test_paste_requires_explicit_compatible_type(self):
        w = self.editor
        click(w.break_buttons["Copy"])
        w.channel.setCurrentIndex(1)
        click(w.segmentation_type.buttons[0])
        self.assertFalse(w.break_buttons["Paste"].isEnabled())
        with patch.object(QMessageBox, "warning") as warning:
            click(w.segmentation_type.buttons[2])
            warning.assert_called_once()
        self.assertEqual(w._current()["type"], "Off")
        self.assertEqual(w.segmentation_type.currentText(), "Off")
        click(w.segmentation_type.buttons[1])
        self.assertTrue(w.break_buttons["Paste"].isEnabled())
        click(w.break_buttons["Paste"])
        self.assertEqual(len(w.plot.breaks), 1)
        self.assertEqual(w.plot.grid.groups, [0, 0])

    def test_selected_interval_split_and_recipe_save(self):
        w = self.editor
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            store = RecipeStore(path)
            recipe = store.save_recipe(demo_recipe())
            previous = deepcopy(recipe["tests"][0]["segmentation"]["regions"])
            w._select_cell(0)
            click(w.group_buttons[1])
            first = w.plot.breaks[0]["position"]
            click(w.break_buttons["Cut Histogram"])
            self.assertLess(w.plot.breaks[1]["position"], first)
            self.assertEqual(w.plot.grid.groups, [1, 0, 0])
            w._finish()
            self.assertEqual(w.result(), QDialog.Accepted)
            recipe["tests"][0]["segmentation"]["regions"] = w.result_regions
            before = RecipeStore(path).get_recipe(recipe["id"])
            self.assertEqual(before["tests"][0]["segmentation"]["regions"], previous)
            store.save_recipe(recipe)
            after = RecipeStore(path).get_recipe(recipe["id"])
            regions = after["tests"][0]["segmentation"]["regions"]
            self.assertEqual(regions["R1"]["channels"][0]["segment_groups"], [1, 0, 0])

    def test_cross_channel_grid_uses_source_signal_and_local_dilation(self):
        w = self.editor
        for region in (1, 2):
            w.region_list.selectRow(region)
            w.channel.setCurrentIndex(2)
            source = w._current()
            w.dilation_y.setValue(5)
            w._delete_all()
            w._add_break("Y")
            values = sorted(v for v in w.plot.signal("Y", source["type"]) if v is not None)
            w.break_position.setValue(values[len(values)//2])
            w.group_id.setValue(1)
            original_source = deepcopy(source)
            w.channel.setCurrentIndex(1)
            original = deepcopy(w._current()["breaks"])
            w.dilation_x.setValue(2)
            w.dilation_y.setValue(-1)
            w.source.setCurrentText("Channel 3")
            self.assertTrue(w.plot.read_only)
            self.assertFalse(w.segmentation_type.isEnabled())
            self.assertFalse(any(b.isEnabled() for b in w.break_buttons.values()))
            self.assertTrue(w.dilation_y.isEnabled())
            self.assertEqual(w.plot.breaks, source["breaks"])
            self.assertEqual(w.plot.grid.groups, [0, 1])
            self.assertEqual(w.plot.grid.channel["dilation_x"], 2)
            self.assertEqual(w.plot.grid.channel["dilation_y"], -1)
            images = w.site_selector.entries[w.site_selector.currentIndex()][2]
            self.assertEqual(w.image_view.image, images[1])
            self.assertEqual(w.plot.image, images[2])
            before = w.image_view.rendered.copy()
            w.dilation_y.setValue(6)
            self.assertNotEqual(w.image_view.rendered, before)
            self.assertEqual(source, original_source)
            w.channel.setCurrentIndex(2)
            w.break_position.setValue(.42)
            w.channel.setCurrentIndex(1)
            self.assertEqual(w.plot.breaks[0]["position"], .42)
            w.source.setCurrentText(OWN)
            self.assertFalse(w.plot.read_only)
            self.assertEqual(w.plot.breaks, original)
            self.assertEqual(w.dilation_y.value(), 6)
            self.assertEqual(w.plot.image, images[1])

    def test_shared_source_options_and_invalid_links(self):
        w = self.editor
        self.assertFalse(w.source.isEnabled())
        w.region_list.selectRow(1)
        w.channel.setCurrentIndex(1)
        w.source.setCurrentText("Channel 3")
        w.channel.setCurrentIndex(0)
        def available(name):
            return w.source.model().item(w.source.findText(name)).isEnabled()
        self.assertFalse(available("Channel 2"))
        self.assertTrue(available("Channel 3"))
        w.source.setCurrentText("Channel 3")
        self.assertEqual(validate_segmentation_regions(w.result_regions), [])
        w.channel.setCurrentIndex(2)
        self.assertFalse(available("Channel 1"))
        self.assertFalse(available("Channel 2"))
        w._delete_all()
        with patch.object(QMessageBox, "warning") as warning:
            w._finish()
            self.assertIn("no segmentation grid", warning.call_args.args[-1])
        w.channel.setCurrentIndex(1)
        self.assertEqual(w.source.currentText(), "Channel 3")
        w.source.setCurrentText(OWN)
        self.assertFalse(w.plot.read_only)

    def test_sensitivity_table_and_saved_link(self):
        w = self.editor
        w.region_list.selectRow(1)
        w.channel.setCurrentIndex(1)
        w.dilation_y.setValue(-1)
        w.source.setCurrentText("Channel 3")
        w._finish()
        self.assertEqual(w.result(), QDialog.Accepted)
        state = dict(self.state, regions=w.result_regions)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recipes.json"
            recipe = demo_recipe()
            recipe["tests"][0]["segmentation"] = state
            saved = RecipeStore(path).save_recipe(recipe)
            state = RecipeStore(path).get_recipe(saved["id"])["tests"][0]["segmentation"]
        editor = SensitivityDialog(region_names=["R1", "R2", "R3"], segmentation_state=state)
        self.addCleanup(editor.deleteLater)
        editor.region_selector.setCurrentText("R2")
        table = editor.segmentation_table
        table.selectRow(1)
        self.assertEqual(table.cellWidget(1, 3).currentText(), "Channel 3")
        self.assertEqual(table.item(1, 2).text(), table.item(2, 2).text())
        self.assertFalse(table.cellWidget(1, 6).isEnabled())
        self.assertFalse(any(button.isEnabled() for button in editor.map_actions))
        self.assertEqual(table.cellWidget(1, 5).value(), -1)
        table.cellWidget(1, 5).setValue(-3)
        table.cellWidget(1, 3).setCurrentText(OWN)
        self.assertTrue(table.cellWidget(1, 6).isEnabled())
        table.selectRow(2)
        editor._copy_segmentation_map()
        table.selectRow(1)
        editor._paste_segmentation_map()
        self.assertEqual(table.cellWidget(1, 5).value(), -3)
        table.cellWidget(1, 3).setCurrentText("Channel 3")
        editor._finish()
        channels = editor.result_segmentation_state["regions"]["R2"]["channels"]
        self.assertEqual(channels[1]["source"], "Channel 3")
        self.assertEqual(channels[1]["dilation_y"], -3)
        self.assertEqual(channels[2]["dilation_y"], 0)

    def test_projection_drag_and_independent_dilation(self):
        w = self.editor
        w.region_list.selectRow(1)
        click(w.break_buttons["Auto Breaks"])
        self.assertEqual(w.plot.grid.groups, [0]*4)
        for axis, spin in (("X", w.dilation_x), ("Y", w.dilation_y)):
            item = next(b for b in w.plot.breaks if b["axis"] == axis)
            self.assertEqual((item["position"], spin.value()), w.plot.estimate(axis))
        w.dilation_x.setValue(2)
        w.dilation_y.setValue(-3)
        rect = w.plot._bounds()
        start = QPointF(rect.left()+12, rect.top()+rect.height()*(1-w.plot.breaks[0]["position"]))
        end = QPointF(start.x(), rect.top()+rect.height()*.3)
        QTest.mousePress(w.plot, Qt.LeftButton, Qt.NoModifier, start.toPoint())
        QTest.mouseMove(w.plot, end.toPoint())
        QTest.mouseRelease(w.plot, Qt.LeftButton, Qt.NoModifier, end.toPoint())
        self.assertAlmostEqual(w.plot.breaks[0]["position"], .7, delta=.015)
        w.channel.setCurrentIndex(2)
        w.channel.setCurrentIndex(0)
        self.assertEqual((w.dilation_x.value(), w.dilation_y.value()), (2, -3))


class SegmentSignalTests(unittest.TestCase):
    def test_reject_chains_cycles_malformed_sources_and_median(self):
        channels = [dict(type=TYPES[2], breaks=[dict(axis="X", position=.4)]) for _ in range(3)]
        regions = {"R1": dict(channels=channels)}
        for links in (("Channel 2", "Channel 3", OWN), ("Channel 2", "Channel 1", OWN),
                      ("Channel 0", OWN, OWN), ("Channel 1, Channel 3", OWN, OWN)):
            for channel, link in zip(channels, links):
                channel["source"] = link
            self.assertTrue(validate_segmentation_regions(regions), links)
        for channel, link in zip(channels, ("Channel 1", "Channel 3", "Channel 3")):
            channel["source"] = link
        self.assertFalse(validate_segmentation_regions(regions))
        for channel in channels:
            channel.update(type=TYPES[1], breaks=[dict(axis="Histogram", position=.5)])
        self.assertIn("PBS or MEBS", validate_segmentation_regions(regions)[0])

    def test_projection_classifies_intensities_not_coordinates(self):
        image = QImage(3, 3, QImage.Format_RGB32)
        image.fill(Qt.black)
        for x, y in ((0, 1), (1, 1), (2, 1), (1, 0), (1, 2)):
            image.setPixelColor(x, y, QColor(Qt.white))
        profile = SegmentProfile()
        profile.analyze_image(image)
        self.assertEqual(profile.projections["X"], [255, 765, 255])
        channel = dict(type=TYPES[2], breaks=[])
        for axis in ("X", "Y"):
            SegmentMap(channel).insert(axis)
        channel["segment_groups"] = [0, 1, 2, 3]
        grid = SegmentMap(channel)
        self.assertEqual(grid.classify(profile), [[0, 2, 0], [1, 3, 1], [0, 2, 0]])
        channel.update(dilation_x=1, dilation_y=-1)
        self.assertEqual(grid.classify(profile), [[2]*3]*3)
        self.assertEqual(dilate([1, None, 0, 0], 2), [1, None, 0, 0])

    def test_masked_median_and_first_interval_are_independent(self):
        image = QImage(5, 3, QImage.Format_RGB32)
        image.fill(Qt.black)
        image.setPixelColor(1, 1, QColor(Qt.white))
        profile = SegmentProfile()
        profile.analyze_image(image)
        self.assertEqual(profile.histogram[0], 15)
        channel = dict(type=TYPES[1], breaks=[])
        SegmentMap(channel).insert("Histogram")
        channel["segment_groups"] = [1, 0]
        self.assertEqual(SegmentMap(channel).classify(profile), [[1]*5]*3)
        SegmentMap(channel).insert("Histogram", .3)
        self.assertEqual(channel["segment_groups"], [1, 0, 0])

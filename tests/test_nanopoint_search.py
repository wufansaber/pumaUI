import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from puma_ui.qt_compat import QApplication, QColor, QDialog, QFileDialog, QImage, QMessageBox, QPainter, QPointF, Qt
from puma_ui.modules.die_grid import InspectionGrid
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.inspection_tests.nanopoint import (
    NanoPointImageTemplatesDialog, validate_nanopoint_state,
)
from puma_ui.modules.inspection_tests.nanopoint_search import patch_images, search_template
from puma_ui.modules.run_control import default_run_setup, generate_inspection_result


class NanoPointSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        for method in ("warning", "information"):
            mock = patch.object(QMessageBox, method)
            setattr(self, method, mock.start())
            self.addCleanup(mock.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def open_page(self):
        test = default_test(1)
        test["light_trained"] = True
        setup = TestsSetupDialog([test], wafer_loaded=True, wafer_aligned=True,
                                 wafer_geometry_defined=True)
        self.addCleanup(setup.deleteLater)
        setup._nanopoint_templates()
        return setup, setup.nanopoint_page

    def image_page(self):
        for name, value in (("test", 100), ("ref", 60), ("golden", 30), ("sem", 180)):
            image = QImage(80, 40 if name == "sem" else 80, QImage.Format_RGB32)
            image.fill(QColor(value, value, value))
            image.setPixelColor(0, 0, QColor("black"))
            self.assertTrue(image.save(str(self.root / f"{name}.png")))
        page = NanoPointImageTemplatesDialog({
            "defect_source": str(self.root / "data.json"),
            "marked_defects": [dict(id=1, marked=True, image_path="test.png",
                                    reference_path="ref.png", golden_path="golden.png")],
        })
        self.addCleanup(page.deleteLater)
        page._import_marked()
        page.preview.resize(320, 320)
        return page

    def test_generic_controls_information_and_checked_search(self):
        setup, page = self.open_page()
        before = deepcopy(setup.tests)
        self.assertFalse(page.grab_button.isEnabled())
        page.information_button.click()
        self.assertFalse(page.information_panel.isHidden())
        self.information.assert_not_called()
        self.assertIn("Templates: 0 / 30", page.information_panel.text())
        page.state.update(defect_source="demo", marked_defects=[dict(id=i, marked=True) for i in (1, 2)])
        page._import_marked()
        self.assertFalse(page.search_poi_button.isEnabled())
        page.grab_button.click()
        self.assertTrue(page.search_poi_button.isEnabled())
        for i in (0, 1):
            page.table.item(i, 4).setCheckState(Qt.Unchecked)
        self.assertFalse(page.search_poi_button.isEnabled())
        page.table.item(0, 4).setCheckState(Qt.Checked)
        self.assertIn("Search: 1", page.information_panel.text())
        page.table.selectRow(1)
        page.search_poi_button.click()
        first, second = page.state["templates"]
        self.assertTrue(first["poi_matches"])
        self.assertNotIn("poi_matches", second)
        self.assertIn(f"POI Matches: {len(first['poi_matches'])}", page.information_panel.text())
        page.information_button.click()
        self.assertTrue(page.information_panel.isHidden())
        page.cancel_button.click()
        self.assertEqual(setup.tests, before)

    def test_generic_source_and_review_are_local_to_test(self):
        from puma_ui.modules.defect_data.dialogs import SelectDefectDataDialog
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace
        from puma_ui.recipe_store import RecipeStore

        setup, page = self.open_page()
        lot = {"lot_id": "Sample", "id": "lot42", "defects": [dict(id=3, marked=True)]}

        def select(dialog):
            dialog._attach(lot)
            return QDialog.Accepted

        with patch.object(SelectDefectDataDialog, "exec", select):
            page.select_source_button.click()
        self.assertEqual(page.state["defect_source"], "Sample")
        self.assertTrue(page.review_button.isEnabled())
        with patch.object(ReviewWorkspace, "exec", return_value=QDialog.Rejected) as review:
            page.review_button.click()
            review.assert_called_once()
        page.finish_button.click()
        self.assertFalse(setup.defect_data)
        with patch.object(RecipeStore, "get_result", return_value=lot) as get:
            setup._nanopoint_templates()
            get.assert_called_once_with("lot42")
        page = setup.nanopoint_page
        page._import_marked()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            page._apply_source({})
        self.assertEqual(page.table.rowCount(), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page._apply_source({})
        self.assertEqual(page.table.rowCount(), 0)
        self.assertFalse(page.review_button.isEnabled())
        page.cancel_button.click()
        self.assertEqual(setup.tests[0]["nano_point_templates"]["lot_source"], "lot42")

    def test_reference_die_embedded_grab_search_and_cancel(self):
        from puma_ui.modules import stage_link
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        setup, page = self.open_page()
        setup.setAttribute(Qt.WA_DontShowOnScreen)
        setup.show()
        self.addCleanup(setup.close)
        self.app.processEvents()
        for i, value in enumerate((100, 200)):
            image = QImage(280, 280, QImage.Format_RGB32)
            image.fill(QColor("black"))
            image.setPixelColor(140, 140, QColor(value, value, value))
            self.assertTrue(image.save(str(self.root / f"{i}.png")))
        source = self.root / "data.json"
        source.write_text(json.dumps({
            "die_image_paths": {"0,0": "0.png", "1,0": "1.png"},
            "defects": [dict(id=1, marked=True, die_pixel=[140, 140])],
        }), encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
            page.select_source_button.menu().actions()[-1].trigger()
        page._import_marked()
        page.grab_button.click()
        template = page.state["templates"][0]
        self.assertEqual(patch_images(template)[0].pixelColor(128, 128).red(), 100)
        page.search_poi_button.click()
        self.assertEqual(template["poi_matches"], [[140, 140]])
        for action in ("cancel", "unchanged", "change"):
            page.reference_die_button.click()
            selector = page.reference_die_page
            self.assertIs(page.pages.currentWidget(), selector)
            self.assertFalse(selector.isWindow())
            if action != "unchanged":
                selector._nudge(-1, 0)
                self.assertFalse(selector.ok.isEnabled())
                selector._nudge(2, 0)
                self.assertEqual(selector.selected_die, (1, 0))
            (selector.cancel_button if action == "cancel" else selector.ok).click()
            self.assertIs(page.pages.currentWidget(), page.workspace)
            self.assertEqual(page.state["poi_search_complete"], action != "change")
        self.assertFalse(page.search_poi_button.isEnabled())
        self.assertNotIn("poi_matches", template)
        page.grab_button.click()
        self.assertEqual(patch_images(template)[0].pixelColor(128, 128).red(), 200)
        page.search_poi_button.click()
        self.assertEqual(template["poi_matches"], [[140, 140]])
        page.finish_button.click()
        saved = json.loads(json.dumps(setup.tests[0]["nano_point_templates"]))
        self.assertEqual(saved["reference_die"], [1, 0])
        self.assertEqual(patch_images(saved["templates"][0])[0].pixelColor(128, 128).red(), 200)
        self.warning.assert_not_called()

    def test_blink_combinations_and_independent_golden_image(self):
        page = self.image_page()
        self.assertEqual(len(page.blink_actions), 4)
        for sequence, action in page.blink_actions.items():
            action.trigger()
            self.assertTrue(page.blink_timer.isActive())
            for mode in (*sequence, sequence[0]):
                self.assertEqual(page.state["image_type"], mode)
                self.assertTrue(page.image_mode_buttons[mode].isChecked())
                self.assertEqual(page.golden_preview._current_image().pixelColor(2, 2).red(), 30)
                page._blink_step()
        page.image_mode_buttons["Reference"].click()
        self.assertFalse(page.blink_timer.isActive())
        self.assertEqual(page.preview._current_image().pixelColor(2, 2).red(), 60)

    def test_difference_color_range_preserves_search_and_test_pixels(self):
        page = self.image_page()
        page.state["poi_search_complete"] = True
        page.image_mode_buttons["Difference"].click()
        self.assertEqual(page.preview._current_image().pixelColor(2, 2).red(), 255)
        self.assertFalse(page.color_low.isEnabled())
        page.auto_scale.click()
        page.color_low.setValue(200)
        page.color_max.setValue(1200)
        self.assertEqual((page.color_min.value(), page.color_scale.value()), (200, 1200))
        self.assertAlmostEqual(page.preview._current_image().pixelColor(2, 2).red(), 113, delta=1)
        page.color_low.setValue(2000)
        self.assertEqual(page.color_min.value(), 1199)
        page.color_min.setValue(200)
        page.false_colors.click()
        pixel = page.preview._current_image().pixelColor(2, 2)
        self.assertNotEqual(pixel.red(), pixel.green())
        page.image_mode_buttons["Test"].click()
        self.assertEqual(page.preview._current_image().pixelColor(2, 2), QColor(100, 100, 100))
        self.assertEqual(page.golden_preview._current_image().pixelColor(2, 2), QColor(30, 30, 30))
        self.assertTrue(page.state["poi_search_complete"])

    def test_sem_browse_show_rotate_and_restore(self):
        page = self.image_page()
        self.assertFalse(page.show_sem_box.isEnabled())
        self.assertFalse(page.show_sem_button.isEnabled())
        page.image_mode_buttons["Difference"].click()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.root / "sem.png"), "")):
            page.browse_sem_button.click()
        page.show_sem_button.click()
        self.assertTrue(page.show_sem_box.isEnabled())
        self.assertEqual(page.preview._view_rect(), (0, 80, 320, 160))
        self.assertEqual(page.preview._current_image().pixelColor(2, 2).red(), 180)
        page._rotate_sem()
        self.assertEqual(page.preview._view_rect(), (80, 0, 160, 320))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.root / "missing.png"), "")):
            page.browse_sem_button.click()
        self.warning.assert_called_once()
        self.assertEqual(page.preview._current_image().pixelColor(2, 2).red(), 180)
        page.show_sem_button.click()
        self.assertFalse(page.show_sem_box.isEnabled())
        self.assertEqual(page.state["image_type"], "Difference")

    @staticmethod
    def pointer(x, y):
        return SimpleNamespace(position=lambda: QPointF(x, y), button=lambda: Qt.LeftButton)

    def test_pointer_magnifier_zoom_and_edit(self):
        page = self.image_page()
        preview = page.preview
        page.magnifier_grid_button.click()
        self.assertTrue(page.state["magnifier"])
        preview.mouseMoveEvent(self.pointer(80, 48))
        self.assertEqual(preview.pointer, (80, 48))
        preview.mouseMoveEvent(self.pointer(155, 60))
        self.assertEqual(preview.pointer, (155, 60))
        page.magnifier_button.click()
        self.assertFalse(page.state["magnifier_grid"])
        preview.mousePressEvent(self.pointer(80, 160))
        page.zoom.setValue(200)
        self.assertEqual(preview._view_to_normalized(160, 160), (.25, .5))
        page.fit_button.click()
        self.assertEqual(preview._view_rect(), (0, 0, 320, 320))
        template = page.state["templates"][0]
        default = template["care_area"]
        page.draw_ca_button.click()
        preview.mousePressEvent(self.pointer(80, 80))
        preview.mouseReleaseEvent(self.pointer(160, 160))
        self.assertEqual(template["care_area"], [.25, .25, .25, .25])
        page._edit_selected_box("Care Area")
        preview.mousePressEvent(self.pointer(120, 120))
        preview.mouseReleaseEvent(self.pointer(200, 120))
        self.assertEqual(template["care_area"], [.5, .25, .25, .25])
        page._edit_selected_box("Care Area")
        preview.mousePressEvent(self.pointer(240, 160))
        preview.mouseReleaseEvent(self.pointer(280, 200))
        self.assertEqual(template["care_area"], [.5, .25, .375, .375])
        page.reset_boxes_button.click()
        self.assertEqual(template["care_area"], default)

    def search(self, multiple=False):
        setup, page = self.open_page()
        ref = QImage(80, 80, QImage.Format_RGB32)
        ref.fill(QColor("black"))
        painter = QPainter(ref)
        painter.fillRect(14, 19, 12, 36, QColor("white"))
        painter.fillRect(18, 15, 45, 10, QColor("white"))
        painter.end()
        self.assertTrue(ref.save(str(self.root / "ref.png")))
        test = ref.copy()
        test.setPixelColor(40, 40, QColor("#141414"))
        self.assertTrue(test.save(str(self.root / "test.png")))
        die = QImage(200, 120, QImage.Format_RGB32)
        die.fill(QColor("black"))
        painter = QPainter(die)
        painter.drawImage(15, 20, test)
        painter.drawImage(105, 20, ref)
        painter.end()
        # Outside both MCAs. Only contributes to noise, never a detection.
        die.setPixelColor(65, 70, QColor("white"))
        source = self.root / "input.json"
        self.assertTrue(die.save(str(self.root / "die.png")))
        images = {"die_image_path": "die.png"}
        if multiple:
            die.setPixelColor(55, 60, QColor("black"))
            die.setPixelColor(145, 60, QColor("white"))
            self.assertTrue(die.save(str(self.root / "second.png")))
            images = {"die_image_paths": {"0,0": "die.png", "-2,1": "second.png"}}
        source.write_text(json.dumps({
            **images,
            "defects": [{"id": 1, "marked": True, "image_path": "test.png",
                         "reference_path": "ref.png", "name": "Bridge"}],
        }), encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
            page._select_source()
        page._import_marked()
        page._grab_images()
        page._search_poi()
        self.warning.assert_not_called()
        page.finish_button.click()
        self.assertIs(setup.pages.currentWidget(), setup.summary_page)
        return setup

    def test_real_patch_projection_and_local_threshold(self):
        setup = self.search()
        test = setup.tests[0]
        state = test["nano_point_templates"]
        template = state["templates"][0]
        sites = sorted(template["poi_sites"], key=lambda site: site["pixel"])
        self.assertEqual([s["pixel"] for s in sites], [[55, 60], [145, 60]])
        self.assertEqual([s["signal"] for s in sites], [20, 0])
        self.assertAlmostEqual(sites[0]["noise"], 255 / (64**2 - 5**2)**.5, places=3)
        group, = test["care_areas"]["groups"]
        self.assertEqual(group["name"], template["linked_care_area"])
        self.assertEqual(group["areas"], [s["area"] for s in template["poi_sites"]])
        group["cag_code"] = 17
        recipe = {"id": "np", "inspection": "NP", "tests": [test]}
        run = default_run_setup(recipe)
        run["lot_id"] = "POI"

        def detections():
            result = generate_inspection_result(recipe, run)
            return [d for d in result["defects"] if d.get("npi_target_id")]

        defect, = detections()
        self.assertEqual(defect["detection_algorithms"], ["NanoPoint"])
        self.assertEqual(defect["cag_code"], 17)
        self.assertEqual(defect["npi_pixel"], [55, 60])
        _, _, x, y = InspectionGrid({}).recipe_position(defect["x"], defect["y"])
        self.assertAlmostEqual(x, 55.5 / 200)
        self.assertAlmostEqual(y, 60.5 / 120)
        state["noise_multiplier"] = 6
        self.assertEqual(detections(), [])
        state["noise_multiplier"] = 3
        group["enabled"] = False
        self.assertEqual(detections(), [])
        group["enabled"] = True
        template["poi_sites"] = []
        self.assertEqual(detections(), [])

    def test_aligned_dies_are_measured_at_the_same_sites_without_research(self):
        setup = self.search(multiple=True)
        recipe = {"id": "np", "inspection": "NP", "tests": setup.tests}
        run = default_run_setup(recipe)
        run["lot_id"] = "MULTI"
        result = generate_inspection_result(recipe, run)
        hits = {(d["die_x"], d["die_y"]): d["npi_pixel"] for d in result["defects"]
                if d.get("npi_target_id")}
        self.assertEqual(hits, {(0, 0): [55, 60], (-2, 1): [145, 60]})

    def test_mirrored_search_preserves_signal_and_group_settings(self):
        setup = self.search()
        test = setup.tests[0]
        template = test["nano_point_templates"]["templates"][0]
        template["flips"] = ["Horizontal"]
        image = QImage(str(self.root / "die.png")).mirrored(True, False)
        hits = search_template(template, image)
        self.assertEqual({(tuple(s["pixel"]), s["variant"], s["signal"]) for s in hits},
                         {((144, 60), "Horizontal", 20), ((54, 60), "Horizontal", 0)})
        test["care_areas"]["groups"][0]["cag_code"] = 23
        template["name"] = "Renamed"
        setup._sync_nanopoint_groups(test)
        group, = test["care_areas"]["groups"]
        self.assertEqual(group["cag_code"], 23)
        self.assertEqual(group["npi_template"], "Renamed")

    def test_optics_pixel_and_rotation_invalidate_saved_sites(self):
        setup = self.search()
        original = deepcopy(setup.tests[0])
        for key, value in (("optics_name", "new"), ("pixel_size", "SL610"), ("orientation", "Up")):
            setup.tests[0] = deepcopy(original)
            if key == "orientation":
                with patch("puma_ui.modules.inspection_tests.dialog.ChangeTestOrientationDialog") as change:
                    change.return_value.exec.return_value = QDialog.Accepted
                    change.return_value.rotate_wafer = False
                    setup._change_orientation(0, value, None)
            else:
                setup._set_value(0, key, value)
            state = setup.tests[0]["nano_point_templates"]
            self.assertFalse(state["images_grabbed"], key)
            self.assertFalse(state["poi_search_complete"])
            self.assertNotIn("poi_sites", state["templates"][0])
            self.assertEqual(state["valid"], key == "optics_name")

    def test_cancel_and_missing_image_do_not_change_recipe(self):
        setup, page = self.open_page()
        before = deepcopy(setup.tests[0])
        page.state.update(defect_source="data.json", marked_defects=[
            dict(id=1, marked=True, image_path=str(self.root / "missing.png"))])
        page._import_marked()
        page._grab_images()
        self.warning.assert_called_once()
        self.assertFalse(page.state["images_grabbed"])
        page.cancel_button.click()
        self.assertEqual(before, setup.tests[0])
        self.assertIs(setup.pages.currentWidget(), setup.summary_page)

    def test_flip_variants_do_not_consume_target_slots(self):
        page = NanoPointImageTemplatesDialog({
            "defect_source": "demo", "marked_defects": [dict(id=i, marked=True) for i in range(31)]
        })
        self.addCleanup(page.deleteLater)
        page._import_marked()
        for direction in ("Horizontal", "Vertical", "Both"):
            page._flip(direction)
        self.assertEqual(len(page.state["templates"]), 30)
        self.assertEqual(len(page.state["templates"][-1]["flips"]), 3)
        page.state["images_grabbed"] = True
        self.assertFalse(validate_nanopoint_state(page.state))

    def test_mark_hotspots_round_trip_only_imports_review_marks(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace

        source = {"name": "Attached", "defects": [
            dict(id=5, marked=True), dict(id=17, class_code=42, x=.2, y=.1),
        ]}
        page = NanoPointImageTemplatesDialog({}, defect_data=source)
        self.addCleanup(page.deleteLater)

        def mark(review):
            self.assertTrue(review.setup_review)
            review._clear_all_marks()
            review.selected_ids = {17}
            review._mark_selected(True)
            return QDialog.Accepted

        with patch.object(ReviewWorkspace, "exec", mark):
            page.template_buttons["Mark HotSpots"].click()
        self.assertFalse(page.state["templates"])
        self.assertTrue(source["defects"][0]["marked"])
        self.assertEqual([d["id"] for d in page.state["marked_defects"]], [17])
        with patch.object(ReviewWorkspace, "exec", return_value=QDialog.Rejected):
            page.template_buttons["Mark HotSpots"].click()
        page.template_buttons["Import Marked"].click()
        self.assertFalse(page.template_buttons["Import Marked"].isEnabled())
        self.assertEqual(page.table.rowCount(), 1)
        self.assertEqual(page.table.item(0, 0).text(), "Defect_17")
        self.assertEqual(page.table.item(0, 5).text(), "42")
        self.assertEqual(page.table.item(0, 8).text(), "")
        for col in (1, 2, 4, 5, 6, 7, 8):
            self.assertFalse(page.table.item(0, col).flags() & Qt.ItemIsEditable)

    def test_template_selection_flips_and_deletes_only_selected_rows(self):
        page = NanoPointImageTemplatesDialog({
            "defect_source": "demo", "marked_defects": [dict(id=i, marked=True) for i in range(3)]
        })
        self.addCleanup(page.deleteLater)
        page.template_buttons["Import Marked"].click()
        page.table.selectAll()
        selection = page.table.selectedRanges()[0]
        page.table.setRangeSelected(type(selection)(1, 0, 1, 8), False)
        self.assertEqual(page._selected_rows(), [0, 2])
        page.template_buttons["Flip Both"].click()
        self.assertEqual([t["flips"] for t in page.state["templates"]], [["Both"], [], ["Both"]])
        page.preview.resize(400, 240)
        self.assertEqual(page.preview._region_view_rect([.25, .125, .25, .25]), (200, 150, 60, 60))
        self.assertEqual(page.preview._view_to_normalized(200, 150), (.5, .375))
        page.template_buttons["Flip Both"].click()
        self.assertEqual(page.preview._view_to_normalized(200, 150), (.5, .625))
        page.template_buttons["Delete"].click()
        self.assertEqual([t["source_defect_id"] for t in page.state["templates"]], [1])
        self.assertTrue(page.template_buttons["Import Marked"].isEnabled())
        page.template_buttons["Delete"].click()
        self.assertFalse(page.template_buttons["Delete"].isEnabled())
        self.assertFalse(page.template_buttons["Flip V"].isEnabled())

    def test_grid_tracks_poi_and_validates_search_threshold(self):
        setup = self.search()
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        self.assertEqual(page.table.item(0, 8).text(), "CA_Bridge")
        for point in ("(55, 60)", "(145, 60)"):
            self.assertIn(point, page.table.item(0, 6).toolTip())
        page.table.item(0, 4).setCheckState(Qt.Unchecked)
        self.assertFalse(page.state["templates"][0]["search"])
        self.assertEqual(page.table.item(0, 8).text(), "")
        page.table.item(0, 4).setCheckState(Qt.Checked)
        self.assertEqual(page.table.item(0, 8).text(), "CA_Bridge")
        page.table.item(0, 3).setText("1.01")
        self.warning.assert_called_once()
        self.assertEqual(page.state["templates"][0]["search_threshold"], .75)
        for value in (.5, 1):
            page.table.item(0, 3).setText(str(value))
            self.assertEqual(page.search_threshold.value(), value)
        self.assertEqual(page.table.item(0, 8).text(), "")
        self.assertFalse(page.state["poi_search_complete"])

    def test_reopen_displays_live_group_name_and_original_review_data(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace

        setup = self.search()
        setup.tests[0]["name"] = "Custom test name"
        setup.tests[0]["care_areas"]["groups"][0]["name"] = "Renamed CAG"
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        self.assertEqual(page.template_title.text(), "Test 1 - Templates")
        self.assertEqual(page.table.item(0, 8).text(), "Renamed CAG")
        with patch.object(ReviewWorkspace, "exec", return_value=QDialog.Accepted) as review:
            page.template_buttons["Mark HotSpots"].click()
            review.assert_called_once()
        self.assertEqual(page.state["marked_defects"][0]["name"], "Bridge")
        page.finish_button.click()
        self.assertEqual(setup.tests[0]["care_areas"]["groups"][0]["name"], "Renamed CAG")

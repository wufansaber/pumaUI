import base64
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from puma_ui.qt_compat import QApplication, QColor, QDialog, QFileDialog, QImage, QMessageBox, QPainter, QPointF, Qt
from puma_ui.modules.die_grid import InspectionGrid
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test, validate_test
from puma_ui.modules.inspection_tests.nanopoint import (
    NanoPointImageTemplatesDialog, validate_nanopoint_state,
)
from puma_ui.modules.inspection_tests.nanopoint_search import patch_images, search_template
from puma_ui.modules.inspection_tests.np_image_import import NPImageCareAreaSelectionDialog, read_image_groups
from puma_ui.modules.nanopoint_design import NP_DESIGN, NP_IMAGE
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

    def test_template_controls_fit_embedded_page_and_sem_view(self):
        # Qt's Windows offscreen plugin can start with an empty font database
        # and measure every character as a full square, even spaces.
        if os.name == "nt" and self.app.platformName() == "offscreen":
            try:
                from PySide6.QtGui import QFontDatabase
            except ImportError:
                from PyQt5.QtGui import QFontDatabase
            font = Path(os.environ["WINDIR"]) / "Fonts" / "segoeui.ttf"
            font_id = QFontDatabase.addApplicationFont(str(font))
            if font_id >= 0:
                self.addCleanup(QFontDatabase.removeApplicationFont, font_id)
        setup, page = self.open_page()
        setup.setAttribute(Qt.WA_DontShowOnScreen)
        setup.show()
        self.addCleanup(setup.close)
        page.state.update(defect_source="demo", marked_defects=[dict(id=3, marked=True)])
        page._import_marked()
        sem = QImage(80, 40, QImage.Format_RGB32)
        sem.fill(QColor("gray"))
        path = str(self.root / "sem.png")
        self.assertTrue(sem.save(path))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")):
            page.browse_sem_button.click()

        def controls(layout):
            return [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget()]

        self.assertEqual(controls(page.vertical_tools),
                         [page.edit_box_button, page.draw_ca_button, page.reset_boxes_button])
        self.assertEqual(controls(page.sem_panel.layout()), [page.browse_sem_button, page.show_sem_button])
        self.assertTrue(page.sem_toolbar.isAncestorOf(page.draw_sem_button))
        toolbar = controls(page.template_toolbar)
        self.assertEqual(toolbar[0], page.template_title)
        self.assertEqual(toolbar[1:4], list(page.template_buttons.values())[:3])
        self.assertEqual(toolbar[4].text(), "Flip:")
        self.assertEqual(toolbar[5:], list(page.template_buttons.values())[3:])
        panels = controls(page.bottom_panels)
        self.assertEqual(panels, [page.template_parameters_panel, page.scores_panel,
                                  page.colors_panel, page.sem_panel])
        for show_sem in (False, True, False):
            if page.sem_toolbar.isVisible() != show_sem:
                page.show_sem_button.click()
            self.assertEqual(page.draw_sem_button.isVisible(), show_sem)
            for width in (1280, 1040, 1180, 1500):
                with self.subTest(width=width, sem=show_sem):
                    setup.resize(width, 760)
                    self.app.processEvents()
                    self.app.processEvents()
                    for i in (0, 1):
                        self.assertEqual(page.panes.widget(i).horizontalScrollBar().maximum(), 0)
                    self.assertEqual(page.browse_sem_button.width(), page.show_sem_button.width())
                    self.assertLess(page.browse_sem_button.geometry().bottom(), page.show_sem_button.y())
                    self.assertTrue(all(b.isVisible() for b in page.template_buttons.values()))
                    self.assertEqual(len({b.height() for b in page.template_buttons.values()}), 1)
                    for row in (toolbar, panels):
                        for left, right in zip(row, row[1:]):
                            self.assertLess(left.geometry().right(), right.x())
                            self.assertLessEqual(abs(left.geometry().center().y() - right.geometry().center().y()), 1)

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

    def test_grab_correlates_lot_patch_and_uses_separate_reference_die(self):
        from puma_ui.modules.inspection_tests.nanopoint_search import pixel_box

        setup, page = self.open_page()
        patch_image = QImage(80, 80, QImage.Format_RGB32)
        patch_image.fill(QColor("black"))
        painter = QPainter(patch_image)
        painter.fillRect(37, 37, 5, 5, QColor("white"))
        painter.fillRect(41, 40, 6, 2, QColor("gray"))
        painter.end()
        die = QImage(280, 280, QImage.Format_RGB32)
        die.fill(QColor("black"))
        self.assertTrue(die.save(str(self.root / "reference.png")))
        painter = QPainter(die)
        painter.drawImage(112, 94, patch_image)
        painter.end()
        self.assertTrue(die.save(str(self.root / "defect.png")))
        self.assertTrue(patch_image.save(str(self.root / "patch.png")))
        page.state.update(defect_source=str(self.root / "lot.json"),
                          die_image_paths={"1,0": "defect.png", "0,0": "reference.png"},
                          marked_defects=[dict(id=10, marked=True, image_path="patch.png",
                                               die_pixel=[140, 140], die_x=1, die_y=0)])
        page._import_marked()
        for regrab in (False, True):
            page._grab_images(regrab)
            template = page.state["templates"][0]
            test, ref = patch_images(template)
            self.assertEqual(test.pixelColor(140, 122).red(), 255)
            self.assertEqual(ref.pixelColor(140, 122).red(), 0)
            self.assertEqual(pixel_box(template["care_area"], test), (138, 120, 5, 5))
            self.assertEqual(template["confidence"], 1.)
        self.warning.assert_not_called()

    def test_sem_snapshot_match_and_manual_alignment(self):
        source = QImage(80, 80, QImage.Format_RGB32)
        source.fill(QColor("black"))
        source.setText("DefectBoundingBox", "36,36,8,8")
        painter = QPainter(source)
        painter.fillRect(37, 36, 3, 10, QColor("white"))
        painter.fillRect(39, 42, 6, 3, QColor("gray"))
        painter.end()
        optical = QImage(source.size(), source.format())
        optical.fill(QColor("black"))
        painter = QPainter(optical)
        painter.drawImage(11, -5, source)
        painter.end()
        for key, img in (("sem", source), ("test", optical), ("ref", source)):
            self.assertTrue(img.save(str(self.root / f"{key}.png")))
        setup, page = self.open_page()
        page.state.update(defect_source=str(self.root / "input.json"), marked_defects=[
            dict(id=1, marked=True, image_path="test.png", reference_path="ref.png", sem_path="sem.png")])
        page._import_marked()
        t = page.state["templates"][0]
        self.assertEqual(set(t["images"]), {"test", "reference", "sem", "difference"})
        for path in self.root.glob("*.png"):
            path.unlink()
        page._grab_images()
        page.draw_sem_button.click()
        self.assertIs(page.image_splitter.widget(0), page.golden_preview)
        self.assertEqual(t["sem"]["box"], [.45, .45, .1, .1])
        self.assertEqual(t["sem"]["matches"][0]["pixel"], [51, 35])
        self.assertFalse(page.finish_button.isEnabled())
        page.use_match.click()
        self.assertEqual(t["care_area"], t["sem"]["matches"][0]["area"])
        page.draw_sem_button.click()
        page.sem_fov_value.setValue(10.)
        page._rotate_sem()
        page.cancel_alignment.click()
        self.assertEqual(t["sem"]["rotation"], 0)
        self.assertEqual(t["sem"]["fov_um"], 25.)
        page.draw_sem_button.click()
        page.align_button.click()
        for view, x, y in ((page.preview, 160, 160), (page.golden_preview, 80, 240)):
            view.resize(320, 320)
            view.mousePressEvent(self.pointer(x, y))
        self.assertEqual(page.sem_match.currentText(), "Manual")
        page.use_match.click()
        x, y, w, h = t["care_area"]
        self.assertEqual((x+w/2, y+h/2), (.25, .75))
        page._rotate_sem(-90)
        page.sem_fov_value.setValue(15.)
        page.finish_button.click()
        saved = setup.tests[0]["nano_point_templates"]["templates"][0]
        self.assertEqual(saved["sem"]["rotation"], 270)
        self.assertEqual(saved["sem"]["fov_um"], 15.)
        self.assertEqual(saved["images"], t["images"])
        self.warning.assert_not_called()

    def test_flip_rows_review_lot_and_optional_groups(self):
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace
        setup, page = self.open_page()
        page.state.update(defect_source="demo", marked_defects=[dict(id=3, marked=True)])
        page._import_marked()
        page._grab_images()
        page._flip("Horizontal")
        self.assertEqual(page.table.rowCount(), 2)
        page.table.item(0, 3).setText("0.8")
        self.assertEqual(page.table.item(1, 3).text(), "0.800")
        page.table.selectRow(1)
        self.assertFalse(page.edit_box_button.isEnabled())
        self.assertFalse(page.table.item(1, 3).flags() & Qt.ItemIsEditable)
        page.table.item(0, 4).setCheckState(Qt.Unchecked)
        page.auto_ca.setChecked(False)
        page._search_poi()
        lot = page.state["poi_lot"]
        self.assertEqual({d["npi_template_id"] for d in lot["defects"]}, {"1-X"})
        self.assertTrue(all(d["npi_confidence"] >= .8 for d in lot["defects"]))
        with patch.object(ReviewWorkspace, "exec", return_value=QDialog.Accepted) as review:
            page._review()
            review.assert_called_once()
        page._finish()
        test = setup.tests[0]
        self.assertEqual(test["care_areas"]["groups"], [])
        state = test["nano_point_templates"]
        self.assertTrue(state["tbi_run_recipe"]["templates"][0]["poi_sites"])
        self.assertEqual(state["poi_lot"], lot)
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        page.auto_ca.setChecked(True)
        page._finish()
        group, = test["care_areas"]["groups"]
        self.assertEqual(len(group["areas"]), lot["defect_count"])
        from puma_ui.main_window import PumaMainWindow
        source = {"name": "Input wafer"}
        recipe = {"tests": [test], "defect_data": source}
        PumaMainWindow._sync_poi_attachment(recipe, [], 0)
        self.assertEqual(recipe["defect_data"], lot)
        self.assertEqual(recipe["npi_source_data"], source)
        setup._care_areas()
        ca = setup.care_area_page
        self.assertFalse(ca.groups.item(0, 0).icon().isNull())
        self.assertEqual(int(ca.groups.item(0, 6).text()), lot["defect_count"])
        self.assertEqual(len(ca.review_rows), lot["defect_count"])
        ca.reject()
        previous = deepcopy(recipe["tests"])
        setup._set_segmentation(test, {"sdi": {"groups": {"A": {"cell_pitch_x": 10}}}})
        PumaMainWindow._sync_poi_attachment(recipe, previous, 0)
        self.assertEqual(recipe["defect_data"], source)
        self.assertNotIn("poi_lot", test["nano_point_templates"])
        self.assertTrue(test["care_areas"]["groups"][0]["requires_rescan"])

    def test_explicit_image_cag_import_uses_only_selected_search_sites(self):
        setup, templates = self.open_page()
        templates.state.update(defect_source="demo", marked_defects=[dict(id=3, marked=True), dict(id=4, marked=True)])
        templates._import_marked()
        templates._grab_images()
        templates.auto_ca.setChecked(False)
        templates._search_poi()
        templates._finish()
        test = setup.tests[0]
        before = deepcopy(test)
        setup._care_areas()
        page = setup.care_area_page
        page._entire_die()
        self.assertFalse(page.state["groups"][0].get("pda_care_area"))

        def choose(dialog):
            self.assertEqual(dialog.windowTitle(), "NP Image Care Area Selection")
            self.assertEqual(dialog.groups.rowCount(), 2)
            dialog.toggle_button.click()
            self.assertEqual(len(dialog.selected_groups()), 2)
            dialog.groups.item(0, 2).setCheckState(Qt.Unchecked)
            dialog.ok_button.click()
            return dialog.result()

        action = next(a for a in page.group_buttons["Import"].menu().actions() if a.text() == NP_IMAGE)
        with patch.object(NPImageCareAreaSelectionDialog, "exec", choose):
            action.trigger()
        self.assertEqual(test, before)
        group = page.state["groups"][1]
        selected = test["nano_point_templates"]["templates"][1]
        self.assertEqual(group["areas"], [s["area"] for s in selected["poi_sites"]])
        self.assertEqual(group["cag_id"], selected["cag_id"])
        self.assertEqual(group["kind"], NP_IMAGE)
        self.assertEqual(int(page.groups.item(1, 6).text()), len(group["areas"]))
        self.assertFalse(page.group_buttons["Register"].isEnabled())
        self.assertFalse(page.more_actions["Verify Group"].isEnabled())
        self.assertFalse(page.more_actions["Apply Offset"].isEnabled())
        self.assertIn("coexist", page._import_issue(NP_DESIGN))
        again = NPImageCareAreaSelectionDialog(page)
        self.assertFalse(again.groups.item(1, 2).flags() & Qt.ItemIsUserCheckable)
        again.reject()
        page.groups.item(1, 0).setText("Bridge sites")
        page.finish_button.click()
        state = test["nano_point_templates"]
        self.assertFalse(state["auto_create_ca"])
        self.assertEqual(selected["linked_care_area"], "Bridge sites")
        self.assertEqual(state["tbi_run_recipe"]["templates"][1]["linked_care_area"], "Bridge sites")
        self.assertFalse(state["tbi_run_recipe"]["templates"][0]["group_created"])
        test["light_trained"] = True
        setup._nanopoint_templates()
        self.assertEqual(setup.nanopoint_page.table.item(1, 8).text(), "Bridge sites")
        setup.nanopoint_page._finish()
        self.assertEqual([g["name"] for g in test["care_areas"]["groups"]], ["Entire Die", "Bridge sites"])
        self.warning.assert_not_called()

    def test_image_cag_import_gates_and_cancel(self):
        setup, templates = self.open_page()
        templates.reject()
        setup._care_areas()
        page = setup.care_area_page
        page._import_group(NP_IMAGE)
        self.assertIn("Entire Die", self.warning.call_args.args[-1])
        page._entire_die()
        page.state["groups"][0]["areas"] = [[0, 0, .2, .2]]
        self.assertIn("Entire Die", page._import_issue(NP_IMAGE))
        page.state["groups"][0]["areas"] = [[0, 0, 1, 1]]
        page.test_mode = "No Test"
        self.assertIn("Define", page._import_issue(NP_IMAGE))
        page.test_mode = "Array"
        self.assertFalse(page._import_issue(NP_IMAGE))
        page.update_access("Load the wafer.", False)
        self.assertIn("align", page._import_issue(NP_IMAGE))
        page.update_access("", True)
        before = deepcopy(page.state)
        with patch.object(NPImageCareAreaSelectionDialog, "exec", return_value=QDialog.Rejected):
            page._import_group(NP_IMAGE)
        self.assertEqual(page.state, before)
        page._append_group(NP_DESIGN)
        page.state["groups"][-1].update(enabled=False, show=False)
        self.assertIn("coexist", page._import_issue(NP_IMAGE))

    def test_image_components_require_real_geometry_and_matching_device(self):
        path = self.root / "image.xml"
        path.write_text('<Groups device="X"><CAG name="A" step="Metal" code="12">'
                        '<Area x="0.1" y="0.2" width="0.3" height="0.1"/></CAG></Groups>')
        entry, = read_image_groups(path, "X", "R1")["Metal"]
        self.assertEqual(entry["areas"], [[.1, .2, .3, .1]])
        self.assertEqual(entry["cag_code"], 12)
        with self.assertRaisesRegex(ValueError, "device"):
            read_image_groups(path, "Y", "R1")
        path = self.root / "image.json"
        for entry in (dict(name="Site"), dict(name="Site", areas=[[.9, 0, .3, .1]]),
                      dict(name="Site", kind=NP_DESIGN, areas=[[0, 0, .2, .2]])):
            path.write_text(json.dumps({"groups": [entry]}))
            with self.assertRaises(ValueError):
                read_image_groups(path, "X", "R1")

    def test_image_component_step_selection_and_draft_rollback(self):
        setup, templates = self.open_page()
        templates.reject()
        setup._care_areas()
        page = setup.care_area_page
        page._entire_die()
        original = deepcopy(setup.tests[0])
        path = self.root / "image.json"
        areas = [[.1, .2, .02, .03], [.4, .5, .02, .03]]
        path.write_text(json.dumps({"inspection_steps": {
            "Step A": [{"name": "A", "areas": areas[:1]}],
            "Step B": {"groups": [{"name": "B", "areas": areas, "cag_code": 7}]},
        }}))

        def select(dialog):
            self.assertFalse(dialog.ok_button.isEnabled())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                dialog.open_button.click()
            dialog.step.setCurrentText("Step B")
            dialog.ok_button.click()
            return dialog.result()

        with patch.object(NPImageCareAreaSelectionDialog, "exec", select):
            page._import_group(NP_IMAGE)
        group = page.state["groups"][-1]
        self.assertEqual((group["name"], group["cag_code"], group["inspection_step"]), ("B", 7, "Step B"))
        self.assertEqual(group["areas"], areas)
        page.reject()
        self.assertEqual(setup.tests[0], original)
        self.warning.assert_not_called()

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

    def test_tbi_prerequisites_check_live_stage_and_premap(self):
        test = default_test(1)
        test["light_trained"] = True
        setup = TestsSetupDialog([test])
        self.addCleanup(setup.deleteLater)
        for loaded, aligned, geometry, stage in ((False, True, True, True), (True, False, True, True),
                                                  (True, True, False, True), (True, True, True, False)):
            setup.update_wafer_context(wafer_loaded=loaded, wafer_aligned=aligned,
                                       wafer_geometry_defined=geometry, stage_ready=stage)
            setup._nanopoint_templates()
            self.assertIsNone(setup.nanopoint_page)
        self.assertEqual(self.warning.call_count, 4)

    def test_tbi_recipes_survive_store_and_run_offline(self):
        from puma_ui.recipe_store import RecipeStore
        setup = self.search(multiple=True)
        path = self.root / "recipes.json"
        saved = RecipeStore(path).save_recipe({"inspection": "NP", "tests": setup.tests})
        recipe = RecipeStore(path).get_recipe(saved["id"])
        test = recipe["tests"][0]
        state = test["nano_point_templates"]
        run = state["tbi_run_recipe"]
        target, = run["templates"]
        pattern, = state["tbi_poi_search_recipe"]["templates"]
        self.assertEqual(target["poi_png"], pattern["poi_png"])
        self.assertEqual(QImage.fromData(base64.b64decode(pattern["poi_png"])).width(), 63)
        self.assertEqual((run["mca_size"], run["noise_box_size"]), (5, 64))
        self.assertEqual(target["poi_offset"], [0, 0])
        self.assertEqual(target["noise_offset"], [0, 0])
        self.assertEqual({tuple(s["poi_pixel"]) for s in target["poi_sites"]}, {(55, 60), (145, 60)})
        self.assertEqual(run["detection_algorithm"], test["sensitivity"]["nanopoint"])
        group, = test["care_areas"]["groups"]
        self.assertEqual(group["cag_id"], target["cag_id"])
        self.assertEqual(group["target_id"], target["target_id"])
        # The run uses compiled results without opening source images or re-running the search.
        state["templates"] = []
        with patch("puma_ui.modules.inspection_tests.nanopoint_search.patch_images",
                   side_effect=AssertionError("Unexpected image access")):
            result = generate_inspection_result(recipe, default_run_setup(recipe))
        hits = [d for d in result["defects"] if d.get("npi_target_id")]
        self.assertEqual(len(hits), 2)
        self.assertEqual({d["npi_cag_id"] for d in hits}, {target["cag_id"]})
        self.assertEqual({d["npi_target_id"] for d in hits}, {target["target_id"]})

    def test_tbi_sizes_offsets_flip_mapping_and_stable_ids(self):
        setup, page = self.open_page()
        page.state.update(defect_source="demo", marked_defects=[dict(id=i, marked=True) for i in (9, 4)])
        page._import_marked()
        page.grab_button.click()
        page.mca_size.setValue(21)
        page.noise_box_size.setValue(80)
        page.table.selectRow(1)
        page._box_changed("noise_box", [90/256, 83/256, 80/256, 80/256])
        page._box_changed("poi_box", [100/256, 95/256, 63/256, 63/256])
        page._flip("Horizontal")
        page.search_poi_button.click()
        page.finish_button.click()
        test = setup.tests[0]
        run = test["nano_point_templates"]["tbi_run_recipe"]
        first, last = run["templates"]
        self.assertEqual((run["mca_size"], run["noise_box_size"]), (21, 80))
        self.assertEqual(last["noise_offset"], [2, -5])
        self.assertEqual(last["poi_offset"], [3, -2])
        self.assertEqual({s["variant"] for s in last["poi_sites"]}, {"Horizontal", "Original"})
        self.assertNotEqual(first["target_id"], last["target_id"])
        self.assertNotEqual(first["cag_id"], last["cag_id"])
        self.assertEqual(len(test["care_areas"]["groups"]), 2)
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        page.table.selectRow(0)
        page._delete()
        page.table.item(0, 0).setText("Renamed")
        page.finish_button.click()
        remaining, = test["nano_point_templates"]["tbi_run_recipe"]["templates"]
        self.assertEqual(remaining["name"], "Renamed")
        self.assertEqual(remaining["target_id"], last["target_id"])
        self.assertEqual(remaining["cag_id"], last["cag_id"])

    def test_tbi_search_only_draft_reopens_and_runs_on_the_reference_die(self):
        setup = self.search()
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        page.search_threshold.setValue(.8)
        page.finish_button.click()
        test = setup.tests[0]
        draft = test["nano_point_templates"]
        self.assertNotIn("tbi_run_recipe", draft)
        self.assertEqual(draft["tbi_poi_search_recipe"]["templates"][0]["search_threshold"], .8)
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        page.search_poi_button.click()
        page.finish_button.click()
        state = test["nano_point_templates"]
        state.pop("die_image_path")
        state.pop("templates")
        recipe = {"id": "single", "tests": [test]}
        result = generate_inspection_result(recipe, default_run_setup(recipe))
        defect, = [d for d in result["defects"] if d.get("npi_target_id")]
        self.assertEqual([defect["die_x"], defect["die_y"]], state["tbi_run_recipe"]["reference_die"])
        self.warning.assert_not_called()

    def test_tbi_sensitivity_retunes_without_search_and_stale_run_is_removed(self):
        from puma_ui.modules.inspection_tests.sensitivity import SensitivityDialog
        setup = self.search()
        test = setup.tests[0]
        state = test["nano_point_templates"]
        search = deepcopy(state["tbi_poi_search_recipe"])

        def retune(dialog):
            dialog.np_noise_multiplier.setValue(6)
            dialog._finish()
            return dialog.result()

        with patch.object(SensitivityDialog, "exec", retune):
            setup._sensitivity_setup()
        self.assertEqual(state["tbi_poi_search_recipe"], search)
        self.assertEqual(state["tbi_run_recipe"]["detection_algorithm"]["noise_multiplier"], 6)
        recipe = {"id": "tbi", "tests": [test]}
        result = generate_inspection_result(recipe, default_run_setup(recipe))
        self.assertFalse(any(d.get("npi_target_id") for d in result["defects"]))
        setup._nanopoint_templates()
        page = setup.nanopoint_page
        page.noise_box_size.setValue(48)
        page.finish_button.click()
        state = test["nano_point_templates"]
        self.assertEqual(state["tbi_poi_search_recipe"]["noise_box_size"], 48)
        self.assertNotIn("tbi_run_recipe", state)
        self.assertTrue(any("Search POI" in msg for msg in validate_test(test)))

    def test_np_hot_scan_review_tune_and_rerun(self):
        from puma_ui.modules.run_control.dialogs import RunOneWaferDialog, RunStatusDialog
        from puma_ui.modules.results_review.dialogs import ReviewWorkspace, SensitivityTunerDialog

        setup = self.search()
        test = setup.tests[0]
        state = test["nano_point_templates"]
        state["noise_multiplier"] = 6.
        recipe = {"id": "np", "inspection": "NP", "tests": [test]}
        run = RunOneWaferDialog(recipe)
        self.addCleanup(run.deleteLater)
        self.assertFalse(run.np_hot_scan.isEnabled())
        run.collect_sensitivity.setChecked(True)
        run.np_hot_scan.setChecked(True)
        hot = run._collect()
        self.assertTrue(hot["np_hot_scan"])
        status = RunStatusDialog(recipe, hot, auto_start=False)
        self.addCleanup(status.deleteLater)
        self.assertTrue(status.has_np)
        for progress, expected in [(0, 0), (90, 1)]:
            status.progress_value = progress
            status._show_np_counts()
            self.assertEqual(status.np_menu.actions()[-1].text().split()[-1], str(expected))
        normal = dict(hot, np_hot_scan=False, collect_sensitivity_data=False)
        cold = generate_inspection_result(recipe, normal)
        self.assertEqual(cold["nanopoint_execution"][0]["reported_counts"], {"Bridge": 0})
        result = generate_inspection_result(recipe, hot)
        self.assertTrue(result["sensitivity_data"])
        self.assertEqual(result["nanopoint_execution"][0]["reported_counts"], {"Bridge": 1})
        self.assertEqual(state["noise_multiplier"], 6.)
        review = ReviewWorkspace(result, current_recipe=recipe)
        self.addCleanup(review.deleteLater)
        self.assertTrue(review.sensitivity_tuner_button.isEnabled())
        review.summary_mode.setCurrentText("NP Templates")
        self.assertEqual(review.np_counts.item(0, 3).text(), "1")
        review.chart_dimension.setCurrentText("NPI Template")
        self.assertEqual(sum(review.chart.counts.values()), 1)

        def edit(dialog):
            if isinstance(dialog, SensitivityTunerDialog):
                dialog.np_button.click()
                page = dialog.np_page
                self.assertEqual(page.multiplier.value(), 6.)
                self.assertEqual(sum(page.chart.counts.values()), 1)
                self.assertEqual(page.evaluation()["detected"], 0)
                page.calculate.click()
                self.assertEqual(page.multiplier.value(), 5.)
                self.assertEqual(page.evaluation()["detected"], 1)
                dialog._finish()
            return QDialog.Accepted

        with patch("puma_ui.modules.results_review.dialogs._exec", side_effect=edit):
            review.sensitivity_tuner_button.click()
        self.assertEqual(state["templates"][0]["noise_multiplier"], 5.)
        self.assertEqual(state["tbi_run_recipe"]["templates"][0]["noise_multiplier"], 5.)
        self.assertEqual(state["noise_multiplier"], 6.)
        rerun = generate_inspection_result(recipe, normal)
        self.assertEqual(rerun["nanopoint_execution"][0]["counts"], {"Bridge": 1})
        self.assertEqual([d for d in cold["defects"] if not d.get("npi_template")],
                         [d for d in rerun["defects"] if not d.get("npi_template")])
        self.assertEqual(result["nanopoint_execution"][0]["regions"][0]["multiplier"], 6.)

    def test_np_calculation_uses_marked_examples_and_strict_boundary(self):
        from puma_ui.modules.nanopoint_tuning import calculate_multiplier, passing, sample_histogram

        samples = [dict(signal=10, npi_noise=2, marked=True), dict(signal=3, npi_noise=3),
                   dict(signal=1, npi_noise=0, marked=True)]
        self.assertEqual(calculate_multiplier(samples), 4.9)
        self.assertFalse(passing(samples[0], 5.))
        self.assertEqual(calculate_multiplier(samples[2:]), None)
        self.assertEqual(sample_histogram(samples)["Noise 0"], 1)
        self.assertEqual(sum(sample_histogram(samples).values()), 3)
        self.assertEqual(calculate_multiplier([dict(d, marked=False) for d in samples]), .9)

    def test_np_tuner_separates_regions_and_ignores_mdat(self):
        from puma_ui.modules.results_review.dialogs import SensitivityTunerDialog
        from puma_ui.modules.nanopoint_tuning import apply_region_values, tuning_regions

        setup, page = self.open_page()
        page.state.update(defect_source="demo", marked_defects=[dict(id=i, marked=True) for i in (1, 2)])
        page._import_marked()
        page._grab_images()
        page._flip("Horizontal")
        page._search_poi()
        page._finish()
        recipe = {"id": "np", "inspection": "NP", "tests": [setup.tests[0]]}
        run = dict(default_run_setup(recipe), np_hot_scan=True)
        result = generate_inspection_result(recipe, run)
        self.assertEqual(len(result["nanopoint_execution"][0]["counts"]), 3)
        self.assertEqual(len(tuning_regions(result)), 2)
        tuner = SensitivityTunerDialog(result, recipe)
        self.addCleanup(tuner.deleteLater)
        tuner.np_button.click()
        np = tuner.np_page
        self.assertEqual(np.table.rowCount(), 2)
        self.assertEqual(np.evaluation(True)["considered"],
                         sum(bool(d.get("npi_template")) for d in result["defects"]))
        np.multiplier.setValue(8.)
        tuner._navigate(1)
        self.assertEqual(np.multiplier.value(), 3.)
        np.multiplier.setValue(9.)
        np.reset.click()
        tuner._finish()
        apply_region_values(recipe, tuner.result_state["np_regions"])
        first, second = recipe["tests"][0]["nano_point_templates"]["templates"]
        self.assertEqual(first["noise_multiplier"], 8.)
        self.assertNotIn("noise_multiplier", second)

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
            self.assertNotIn("tbi_run_recipe", state)
            self.assertNotIn("tbi_poi_search_recipe", state)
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

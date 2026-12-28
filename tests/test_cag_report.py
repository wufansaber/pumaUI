import unittest
from copy import deepcopy
from unittest.mock import patch

from manual_ui_helpers import QTest
from puma_ui.modules.inspection_tests.cag_report import REPORT_ACTION, CareAreaCoverageDialog
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog, care_area_coverage_report
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog, default_test
from puma_ui.modules.nanopoint_design import NP_DESIGN
from puma_ui.qt_compat import QApplication, Qt


def group(name, *areas, **fields):
    return dict(name=name, areas=list(areas), **fields)


class CoverageTests(unittest.TestCase):
    def test_standalone_dca_limits_both_regular_and_image_passes(self):
        groups = [
            group("Entire Die", [0, 0, 1, 1]),
            group("Image", [.2, .2, .2, .2], npi_template="Bridge"),
            group("Mask", [.2, .2, .2, .2], kind="DCA", show=False),
        ]
        rows = care_area_coverage_report(groups, state={"border": {"x": 0, "y": 0}})
        self.assertAlmostEqual(rows[0]["coverage_percent"], 96)
        self.assertEqual(rows[1]["coverage_percent"], 0)
        self.assertEqual(rows[1]["status"], "Excluded")
        groups[-1]["enabled"] = False
        self.assertAlmostEqual(care_area_coverage_report(groups)[1]["coverage_percent"], 100)

    def test_definition_union_borders_exclusions_and_priority(self):
        groups = [
            group("A", [0, 0, .5, 1], [0, 0, .5, 1], [.1, .1, .1, .1, "DCA"], show=False),
            group("B", [0, 0, 1, 1]),
            group("C", [.1, .1, .1, .1], enabled=False),
            group("D", [.6, .2, .1, .2], kind="DCA"),
            group("E", [0, 0, 1, 1], kind="Horizontal Page Break"),
        ]
        rows = care_area_coverage_report(groups, state={
            "die_size_um": [100, 200], "border": {"x": 2, "y": 4}
        })
        self.assertEqual([row["name"] for row in rows], ["A", "B", "C", "D"])
        self.assertAlmostEqual(rows[0]["defined_um2"], 10000)
        # Do Not Inspect expands by 2 µm horizontally and 4 µm vertically on each side.
        self.assertAlmostEqual(rows[0]["inspected_um2"], 46 * 192 - 14 * 28)
        self.assertAlmostEqual(rows[0]["coverage_percent"], 84.4)
        self.assertAlmostEqual(rows[1]["inspected_um2"], 50 * 192 - 24 * 28)
        self.assertEqual(rows[2]["status"], "Disabled")
        self.assertEqual(rows[3]["status"], "Excluded")
        self.assertEqual(rows[2]["coverage_percent"], 0)
        self.assertEqual(rows[3]["inspected_um2"], 0)

    def test_zero_coverage_reasons_and_empty_design(self):
        rows = care_area_coverage_report([
            group("Entire Die", [0, 0, 1, 1]), group("Logic", [.1, .1, .4, .4]),
            group("Small", [.2, .2, .001, .001]), group("Empty"),
        ], state={"die_size_um": [100, 100]})
        self.assertEqual(rows[1]["status"], "Lower priority")
        self.assertEqual(rows[2]["status"], "Border loss")
        self.assertIsNone(rows[3]["coverage_percent"])
        self.assertEqual(rows[3]["inspected_um2"], 0)


class ReportWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def page(self):
        page = CareAreasDialog(wafer_aligned=True, test_name="Test 3")
        self.addCleanup(page.deleteLater)
        page._append_group(NP_DESIGN)
        page.state["groups"][0].update(name="Logic", areas=[[0, 0, .5, .5]])
        page._refresh()
        page.show()
        self.app.processEvents()
        return page

    def test_generate_and_open_report(self):
        page = self.page()
        before = deepcopy(page.state)
        self.assertTrue(page.generate_button.isVisible())
        self.assertFalse(page.cag_report_button.icon().isNull())
        self.assertFalse(page.cag_report_button.isEnabled())
        page.generate_button.click()
        self.assertIn("completed successfully", page.info.text())
        self.assertTrue(page.cag_report_button.isEnabled())
        seen = []

        def inspect(dialog):
            seen.append(dialog.status.text())
            for _ in range(40):
                if dialog.status.text().startswith("Completed"):
                    break
                QTest.qWait(5)
            seen.append(dialog.status.text())
            self.assertEqual(dialog.table.item(0, 0).text(), "Logic")
            self.assertEqual(dialog.progress.value(), dialog.progress.maximum())
            self.assertNotEqual(dialog.table.item(0, 3).text(), "25.000")
            dialog.close_button.click()
            return dialog.result()

        with patch.object(CareAreaCoverageDialog, "exec", inspect):
            page.cag_report_button.click()
        self.assertTrue(seen[0].startswith("Running"))
        self.assertTrue(seen[1].startswith("Completed"))
        self.assertEqual(page.state, before)
        self.assertFalse(page.changed)

    def test_mask_changes_require_regeneration(self):
        page = self.page()
        page.generate_button.click()
        page._group_cell_clicked(0, 5)
        self.assertTrue(page.cag_report_button.isEnabled())
        page.groups.item(0, 3).setCheckState(Qt.Unchecked)
        self.assertFalse(page.cag_report_button.isEnabled())
        self.assertIsNone(page.rtcm_data)
        page.generate_button.click()
        page.state["border"]["x"] = 12
        page._changed("Border updated.")
        self.assertFalse(page.more_actions[REPORT_ACTION].isEnabled())
        page.generate_button.click()
        page.update_access("Wafer unloaded.", False)
        self.assertFalse(page.generate_button.isEnabled())
        self.assertIsNone(page.rtcm_data)

    def test_only_associated_test_has_generate(self):
        tests = [default_test(1), default_test(2)]
        tests[1]["run_dbb"] = True
        setup = TestsSetupDialog(tests, wafer_loaded=True, wafer_aligned=True,
                                 design_registration={"rdf_file": "demo.rdf", "registered": True})
        self.addCleanup(setup.deleteLater)
        setup._care_areas()
        first = setup.care_area_page
        first._entire_die()
        self.assertTrue(first.generate_button.isHidden())
        self.assertTrue(first.more_actions[REPORT_ACTION].isEnabled())
        first.reject()
        setup.current_test = 1
        setup._care_areas()
        second = setup.care_area_page
        self.assertFalse(second.generate_button.isHidden())
        self.assertFalse(second.generate_button.isEnabled())
        second._entire_die()
        self.assertTrue(second.generate_button.isEnabled())
        self.assertIsNone(second.rtcm_data)

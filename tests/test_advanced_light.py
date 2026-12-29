from copy import deepcopy
import unittest

from manual_ui_helpers import click, process_events, visible_button
from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.inspection_tests.dialog import default_test
from puma_ui.modules.inspection_tests.light_training import (
    LightTrainingDialog, default_light_training_state, simulate_light_training,
)
from puma_ui.modules.xp_offline.models import compare_recipes
from puma_ui.qt_compat import QApplication


class AdvancedLightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.care = {"groups": [
            dict(name="Array", threshold="T1", areas=[[0, 0, .6, .7]]),
            dict(name="Logic", threshold="T2", areas=[[.65, .1, .3, .6]]),
            dict(name="Outside", threshold="T3", enabled=False, areas=[[0, .8, .5, .2]]),
            dict(name="Skip", kind="DCA", threshold="Do Not Inspect", areas=[[0, 0, .05, .1]]),
        ]}

    def show_training(self, state=None):
        page = LightTrainingDialog(state, care_areas=self.care, die_size_um=(5000, 5000))
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        process_events()
        return page

    def test_settings_are_inline_and_cancel_restores_every_option(self):
        page = self.show_training()
        old = deepcopy(page.state)
        click(page.advanced_button)
        options = page.child_page
        self.assertIs(options.window(), page)
        self.assertTrue(options.auto_radio.isChecked())
        self.assertFalse(options.high_endpoint.isEnabled())
        self.assertEqual(options.high_endpoint.value(), 3480)
        self.assertEqual(options.density.text(), "0.0010")
        options.dynamic_range.setCurrentText("Exposure Control")
        self.assertEqual(options.high_endpoint.value(), 2890)
        click(options.manual_radio)
        options.high_endpoint.setValue(2345)
        options.density.setValue(.002)
        click(options.auto_radio)
        self.assertEqual(options.high_endpoint.value(), 2890)
        click(options.manual_radio)
        self.assertEqual(options.high_endpoint.value(), 2345)
        click(visible_button(options, "Cancel"))
        self.assertTrue(page.main_page.isEnabled())
        self.assertEqual(page.state, old)

    def test_per_region_histogram_and_switch_back_to_extended(self):
        page = self.show_training()
        click(page.advanced_button)
        options = page.child_page
        options.dynamic_range.setCurrentText("Exposure Control")
        click(visible_button(options, "OK"))
        self.assertTrue(page.state["trained"])
        self.assertGreater(len({ch["region_exposures"]["T1"] for ch in page.state["channels"]}), 1)
        self.assertEqual(page.channel_table.rowCount(), 6)
        self.assertEqual(page.channel_table.verticalHeaderItem(5).text(), "T2")
        original = page.state["channels"][0]["region_exposures"]["T1"]
        click(page.histogram_button)
        hist = page.child_page
        hist.region.setCurrentText("T2")
        hist.exposures[0].setValue(87.5)
        click(hist.analyze_button)
        self.assertEqual(hist.value_table.item(5, 0).text(), "87.5")
        click(visible_button(hist, "Finish"))
        self.assertEqual(page.state["channels"][0]["region_exposures"], {"T1": original, "T2": .875})
        click(page.advanced_button)
        page.child_page.dynamic_range.setCurrentText("Extended")
        click(visible_button(page.child_page, "OK"))
        self.assertEqual(page.channel_table.rowCount(), 3)
        for channel in page.state["channels"]:
            self.assertNotIn("region_exposures", channel)
            self.assertEqual(list(channel["region_edr"]), ["T1", "T2"])
        click(page.histogram_button)
        self.assertEqual(page.child_page.value_table.rowCount(), 3)
        self.assertFalse(page.child_page.exposures)
        click(visible_button(page.child_page, "Finish"))
        click(page.finish_button)
        self.assertIsNone(page.result_state)
        click(page.end_button)
        self.assertEqual(page.result_state["dynamic_range"], "Extended")

    def test_analyze_updates_every_channel_and_only_changed_region_on_reanalysis(self):
        page = self.show_training({"dynamic_range": "Exposure Control"})
        self.assertFalse(page.histogram_button.isEnabled())
        self.assertFalse(page.training_histogram.isEnabled())
        page._histogram()
        self.assertIsNone(page.child_page)
        click(page.train_button)
        original = deepcopy(page.state)
        click(page.histogram_button)
        hist = page.child_page
        self.assertIs(hist.window(), page)
        self.assertFalse(any(plot.series for plot in hist.plots))
        click(hist.analyze_button)
        self.assertEqual(len(hist.plots), 3)
        for plot in hist.plots:
            self.assertEqual(set(plot.series), {"T1", "T2"})
            self.assertTrue(all(sum(values) > 0 for values in plot.series.values()))
        previous = [deepcopy(plot.series) for plot in hist.plots]
        self.assertNotEqual(previous[0], previous[1])
        hist.region.setCurrentText("T2")
        self.assertFalse(hist.pending_analysis)
        hist.exposures[1].setValue(200)
        self.assertTrue(hist.pending_analysis)
        self.assertIn("Analyze", hist.instructions.text())
        self.assertEqual(hist.plots[1].series, previous[1])
        click(hist.analyze_button)
        self.assertEqual(hist.plots[0].series, previous[0])
        self.assertEqual(hist.plots[2].series, previous[2])
        self.assertEqual(hist.plots[1].series["T1"], previous[1]["T1"])
        self.assertNotEqual(hist.plots[1].series["T2"], previous[1]["T2"])
        hist.tabs.setCurrentIndex(1)
        self.assertIs(hist.plot, hist.plots[1])
        self.assertIn("Above limit", hist.instructions.text())
        self.assertEqual(page.state, original)
        click(visible_button(hist, "Cancel"))
        self.assertEqual(page.state, original)

    def test_histogram_sample_plan_and_light_level_overrides_are_staged_until_finish(self):
        page = self.show_training()
        click(page.train_button)
        click(page.histogram_button)
        hist = page.child_page
        self.assertFalse(hist.exposures)
        click(hist.analyze_button)
        original = deepcopy(hist.plot.series)
        click(visible_button(hist, "Sample Plan"))
        plan = hist.child_page
        plan.canvas.selected = {(0, 0), (1, 0)}
        click(visible_button(plan, "Finish"))
        self.assertTrue(hist.pending_analysis)
        click(hist.analyze_button)
        self.assertEqual(sum(hist.plot.series["T1"]), 2 * sum(original["T1"]))
        self.assertNotEqual(hist.plot.series["T1"], [2 * n for n in original["T1"]])
        two_dies = hist.plot.series["T1"]
        hist.levels[0].setValue(30)
        self.assertTrue(hist.pending_analysis)
        click(hist.analyze_button)
        self.assertNotEqual(hist.plot.series["T1"], two_dies)
        self.assertEqual(len(page.state["sample_dies"]), 1)
        click(visible_button(hist, "Finish"))
        self.assertEqual(len(page.state["sample_dies"]), 2)
        self.assertEqual(page.state["channels"][0]["light_level"], 30)

    def test_histogram_counts_overlap_once_and_excludes_page_breaks_and_dca(self):
        self.care["groups"] = [
            dict(name="Array", kind="ACA", threshold="R1", areas=[[0, 0, 1, 1], [0, 0, .5, .5]]),
            dict(name="Band", kind="Vertical Page Break", parent="Array", areas=[[.5, 0, .25, 1]]),
            dict(name="Skip", kind="DCA", areas=[[0, 0, .25, 1]]),
            dict(name="Disabled", threshold="R2", enabled=False, areas=[[0, 0, 1, 1]]),
        ]
        page = self.show_training({"algorithm": "Legacy Light Training"})
        click(page.train_button)
        click(page.histogram_button)
        hist = page.child_page
        click(hist.analyze_button)
        for plot in hist.plots:
            self.assertEqual(list(plot.series), ["R1"])
            self.assertEqual(sum(plot.series["R1"]), 512 * 256)

    def test_pilo_requires_both_corners_and_respects_size_limit(self):
        page = self.show_training()
        click(page.light_level_button)
        click(page.mark_button)
        click(page.advanced_button)
        click(visible_button(page.child_page, "OK"))
        self.assertFalse(page.state["trained"])
        page._box_drawn([0, .2, .401, .4])
        page._train()
        self.assertIn("2000", page.instructions.text())
        page._box_drawn([0, .2, .4, .4])
        page._train()
        self.assertTrue(page.state["trained"])

    def test_legacy_without_noise_box_and_manual_endpoint(self):
        page = self.show_training({"noise_box": None})
        click(page.advanced_button)
        options = page.child_page
        options.algorithm.setCurrentText("Legacy Light Training")
        click(options.manual_radio)
        options.high_endpoint.setValue(3000)
        click(visible_button(options, "OK"))
        self.assertTrue(page.state["trained"])
        self.assertTrue(page.noise_frame.isHidden())
        self.assertEqual(page.channel_table.rowCount(), 2)
        self.assertEqual(page.state["high_endpoint"], 3000)
        self.assertNotIn("captured_noise_box", page.state)
        self.assertEqual(page.state["dynamic_range"], "Extended")
        for column, channel in enumerate(page.state["channels"]):
            self.assertEqual(page.channel_table.item(1, column).text(), "1.00")
            self.assertEqual(channel["pilo_noise"], -1)
            self.assertEqual(set(channel["region_edr"]), {"T1", "T2"})
            self.assertNotIn("region_exposures", channel)
        click(page.histogram_button)
        self.assertEqual(page.child_page.value_table.rowCount(), 2)
        self.assertFalse(page.child_page.exposures)
        click(visible_button(page.child_page, "Cancel"))

    def test_legacy_extended_auto_replaces_pilo_exposures_and_keeps_captured_preview(self):
        state = default_light_training_state()
        state["dynamic_range"] = "Exposure Control"
        simulate_light_training(state, self.care)
        page = self.show_training(state)
        click(page.light_level_button)
        click(page.advanced_button)
        options = page.child_page
        options.algorithm.setCurrentText("Legacy Light Training")
        options.dynamic_range.setCurrentText("Extended")
        self.assertFalse(options.high_endpoint.isEnabled())
        self.assertEqual(options.high_endpoint.value(), 3480)
        click(visible_button(options, "OK"))
        self.assertTrue(page.finish_button.isEnabled())
        self.assertFalse(page.mark_button.isEnabled())
        click(page.finish_button)
        click(page.end_button)
        self.assertEqual(page.result_state["captured_noise_box"], state["noise_box"])
        self.assertEqual(state["dynamic_range"], "Exposure Control")
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        test = default_test(1)
        test.update(light_training=page.result_state, light_trained=True)
        window._apply_test_to_overview(test)
        context = window.test_overview_contexts[0]
        light = context["light_level"]
        self.assertEqual(light["Camera Gains"].text().split(), ["1.00"] * 3)
        self.assertEqual(light["PILO Noise Values"].text().split(), ["-1"] * 3)
        self.assertTrue(light["Exposures"].isHidden())
        self.assertEqual(len(light["EDR"].text().splitlines()), 2)
        self.assertEqual(len(context["noise_box_preview"].images), 3)

    def test_legacy_endpoint_and_density_recalculate_without_sampling_noise_box(self):
        state = default_light_training_state()
        state.update(algorithm="Legacy Light Training", noise_box=None)
        simulate_light_training(state, self.care)
        auto = state["channels"][0]["light_level"]
        state.update(endpoint_mode="Manual", high_endpoint=2800)
        simulate_light_training(state, self.care)
        manual = state["channels"][0]["light_level"]
        self.assertLess(manual, auto)
        state["density"] = .05
        simulate_light_training(state, self.care)
        self.assertGreater(state["channels"][0]["light_level"], manual)

    def test_endpoint_density_and_care_geometry_drive_simulation(self):
        state = default_light_training_state()
        simulate_light_training(state, self.care)
        before = deepcopy(state["channels"])
        state.update(endpoint_mode="Manual", high_endpoint=2600)
        simulate_light_training(state, self.care)
        self.assertLess(state["channels"][0]["light_level"], before[0]["light_level"])
        before = deepcopy(state["channels"])
        state["density"] = .05
        simulate_light_training(state, self.care)
        self.assertNotEqual(state["channels"], before)
        values = state["channels"][0]["region_edr"]
        self.assertNotEqual(values["T1"], values["T2"])

    def test_overview_switches_region_values_and_honors_image_capture(self):
        window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        test = default_test(1)
        state = test["light_training"]
        for mode, shown, hidden in (("Exposure Control", "Exposures", "EDR"),
                                    ("Extended", "EDR", "Exposures")):
            state["dynamic_range"] = mode
            simulate_light_training(state, self.care)
            test["light_trained"] = True
            window._apply_test_to_overview(test)
            status = window._test_overview_values("Test Properties", "Light Trained")[0]
            self.assertEqual(status.text(), "Trained on simulator")
            context = window.test_overview_contexts[0]
            self.assertIn("T2", context["light_names"][shown].text())
            self.assertTrue(context["light_names"][hidden].isHidden())
            self.assertEqual(context["light_level"][hidden].text(), "")
            self.assertEqual(len(context["noise_box_preview"].images), 3)
        state["capture_noise_box_image"] = False
        window._apply_test_to_overview(test)
        self.assertTrue(context["noise_box_preview"].isHidden())

    def test_comparator_hides_both_channel_copies_without_changing_recipe(self):
        test = default_test(1)
        test["channels"][0]["exposure"] = .75
        test["light_training"]["channels"][0]["region_exposures"] = {"T1": .75}
        edr = {"id": "extended", "tests": [test]}
        original = deepcopy(edr)
        exposure = deepcopy(edr)
        exposure["id"] = "exposure"
        exposure["tests"][0]["light_training"]["dynamic_range"] = "Exposure Control"
        self.assertFalse(any("exposure" in r["parameter"] for r in compare_recipes([edr])))
        rows = [r for r in compare_recipes([edr, exposure]) if "exposure" in r["parameter"]]
        self.assertGreaterEqual(len(rows), 5)
        self.assertTrue(all(row["values"][0] is None for row in rows))
        self.assertEqual(original, edr)

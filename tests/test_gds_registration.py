from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from manual_ui_helpers import QTest, click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.care_area_components import read_component
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreasDialog, RegisterCareAreaGroupDialog, wafer_origin_um,
)
from puma_ui.modules.xp_offline import (
    apply_component_to_recipe, generate_care_area_component, register_component,
)
from puma_ui.qt_compat import QApplication, Qt


class GDSRegistrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        group = dict(name="Logic", kind="Imported", gds_layer=5, threshold="Default",
                     areas=[[.2, .2, .2, .2], [.21, .21, .05, .05, "DCA"]],
                     registered=True, verified=True, status="OK",
                     registration=dict(site=[.2, .2], second_site=[.6, .6], note="Retain"))
        self.page = CareAreasDialog(dict(groups=[group], die_size_um=[1000, 2000]))
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.show()
        process_events()
        self.page.groups.selectRow(0)
        self.group = self.page.state["groups"][0]
        self.action = self.page.more_actions["Re-Register"]

    def run_editor(self, interact, *, initial=False):
        opened = []
        def edit(dialog):
            dialog.show()
            process_events()
            opened.append(dialog)
            interact(dialog)
            self.assertFalse(dialog.isVisible())
            return dialog.result()
        with patch.object(RegisterCareAreaGroupDialog, "exec", edit):
            if initial:
                self.page._register_group()
            else:
                self.page._register_group(file_registration=True)
        self.assertEqual(len(opened), 1)

    def test_only_registered_gds_is_eligible(self):
        self.assertTrue(self.action.isEnabled())
        original = deepcopy(self.group)
        with patch.object(RegisterCareAreaGroupDialog, "exec") as execute:
            for changes in [dict(registered=False), dict(kind="NP Design Care Area"),
                            dict(kind="NP Image Care Area"), dict(derived_operation="grow_shrink"), {}]:
                self.group.clear()
                self.group.update(original)
                if not changes:
                    self.group.pop("gds_layer")
                self.group.update(changes)
                self.page._update_edit_controls()
                self.assertFalse(self.action.isEnabled(), changes)
                self.page._register_group(file_registration=True)
            execute.assert_not_called()

    def test_undo_second_then_save_and_reopen_without_cumulative_movement(self):
        def edit(dialog):
            self.assertEqual(dialog.canvas.stage_position, (.6, .6))
            left, top = wafer_origin_um(self.page.state, self.page.wafer_map)
            self.assertEqual(stage_link.current_stage(), (left + 600, top + 1200))
            click(dialog.undo_button)
            self.assertEqual(dialog.sites, [[.2, .2]])
            self.assertFalse(dialog.done_button.isEnabled())
            dialog.site_x.setValue(.4)
            dialog.site_y.setValue(.4)
            click(dialog.mark_button)
            click(dialog.done_button)
        self.run_editor(edit)
        saved = self.group["registration"]
        self.assertEqual(saved["site"], [.2, .2])
        self.assertEqual(saved["second_site"], [.4, .4])
        self.assertEqual(saved["note"], "Retain")
        self.assertFalse(self.group["verified"])
        self.assertAlmostEqual(self.group["areas"][0][2], .1)
        self.assertEqual(self.group["areas"][1][-1], "DCA")
        previous = deepcopy(self.group)
        def reopen(dialog):
            self.assertEqual(dialog.canvas.stage_position, (.4, .4))
            click(dialog.done_button)
        self.run_editor(reopen)
        self.assertEqual(self.group, previous)

    def test_cancel_restores_stage_marks_geometry_and_verification(self):
        stage_link.publish(100, -250)
        old = deepcopy(self.page.state)
        def edit(dialog):
            click(dialog.undo_button)
            click(dialog.undo_button)
            self.assertEqual(dialog.canvas.stage_position, (.2, .2))
            self.assertFalse(dialog.undo_button.isEnabled())
            dialog.site_x.setValue(.3)
            click(dialog.mark_button)
            click(dialog.mark_button)
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertIn("distinct", dialog.status.text())
            dialog.site_y.setValue(.6)
            click(dialog.mark_button)
            self.assertTrue(dialog.done_button.isEnabled())
            click(dialog.cancel_button)
        self.run_editor(edit)
        self.assertEqual(stage_link.current_stage(), (100, -250))
        self.assertEqual(self.page.state, old)
        self.assertFalse(self.page.changed)

    def test_first_registration_then_replace_both_and_reject_out_of_bounds(self):
        self.group.update(registered=False, verified=False)
        self.group.pop("registration")
        def initial(dialog):
            self.assertFalse(dialog.done_button.isEnabled())
            click(dialog.mark_button)
            dialog.site_x.setValue(.6)
            click(dialog.mark_button)
            click(dialog.done_button)
        self.run_editor(initial, initial=True)
        self.assertTrue(self.action.isEnabled())
        self.assertEqual(self.group["registration"]["second_site"], [.6, .2])
        def replace(dialog):
            for _ in range(2):
                click(dialog.undo_button)
            dialog.site_x.setValue(.9)
            click(dialog.mark_button)
            dialog.site_x.setValue(.5)
            click(dialog.mark_button)
            click(dialog.done_button)
            self.assertIn("outside", dialog.status.text())
            self.assertEqual(self.group["registration"]["site"], [.2, .2])
            for _ in range(2):
                click(dialog.undo_button)
            dialog.site_x.setValue(.3)
            click(dialog.mark_button)
            dialog.site_x.setValue(.7)
            click(dialog.mark_button)
            click(dialog.done_button)
        self.run_editor(replace)
        self.assertEqual(self.group["registration"]["site"], [.3, .2])
        self.assertEqual(self.group["registration"]["second_site"], [.7, .2])
        self.assertAlmostEqual(self.group["areas"][0][0], .3)

    def test_legacy_single_mark_can_be_completed_on_die(self):
        del self.group["registration"]["second_site"]
        def edit(dialog):
            self.assertEqual(dialog.sites, [[.2, .2]])
            self.assertFalse(dialog.done_button.isEnabled())
            canvas = dialog.canvas
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, canvas.rect().center())
            click(dialog.mark_button)
            click(dialog.done_button)
        self.run_editor(edit)
        self.assertAlmostEqual(self.group["registration"]["second_site"][0], .5, delta=.01)

    def test_converter_registration_reaches_recipe_and_component_browser(self):
        component = generate_care_area_component(b"demo", use_default_data=True)
        registered, _ = register_component(component, [[0, 0], [100, 0]], [[200, 400], [300, 400]])
        recipe = apply_component_to_recipe({"tests": [{}]}, registered)
        group = recipe["tests"][0]["care_areas"]["groups"][0]
        self.assertEqual(group["registration"], registered["registration"])
        loaded, _ = read_component(json.loads(json.dumps(registered)), "Current Step", None, None)
        self.assertEqual(loaded["Default"]["registration"], group["registration"])
        self.group["registration"] = group["registration"]
        def edit(dialog):
            self.assertEqual(dialog.canvas.stage_position, (.3, .2))
            click(dialog.undo_button)
            dialog.site_x.setValue(.4)
            click(dialog.mark_button)
            click(dialog.done_button)
        self.run_editor(edit)
        self.assertEqual(self.group["registration"]["tool_sites"][1], [400, 400])
        self.assertAlmostEqual(self.group["registration"]["scale"], 2)
        self.assertEqual(registered["registration"]["tool_sites"][1], [300, 400])

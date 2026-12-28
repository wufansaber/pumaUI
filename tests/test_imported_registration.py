from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from manual_ui_helpers import click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import (
    CareAreasDialog, RegisterCareAreaGroupDialog, VerifyCareAreaDialog,
)
from puma_ui.modules.inspection_tests.dialog import default_test
from puma_ui.modules.recipe_lifecycle import InsertComponentDialog
from puma_ui.qt_compat import QApplication
from puma_ui.recipe_store import RecipeStore


class ImportedRegistrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        stage_link.publish(52, 61)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = RecipeStore(Path(temp.name) / "library.json", default_recipes=[])
        self.source = default_test(1)
        self.source["care_areas"]["groups"] = [
            dict(name="Logic", kind="CA", registered=True, verified=True, status="OK",
                 registration={"site": [.9, .8]}, threshold="Default",
                 areas=[[.1, .2, .3, .4], [.2, .3, .1, .1, "DCA"]]),
            dict(name="Memory", kind="CA", registered=True, verified=True, status="OK",
                 threshold="Default", areas=[[.7, .7, .2, .2]]),
        ]
        store.save_component_bundle("Regions", store.new_recipe(), {"Test 1": self.source})
        insert = InsertComponentDialog(store, store.new_recipe())
        self.addCleanup(insert.deleteLater)
        insert._add_test()
        insert.component_combos[insert._component_names().index("Test 1")].setCurrentText("Regions")
        insert._insert()
        state = insert.result_recipe["tests"][0]["care_areas"]
        state["selected_die"] = [1, -1]
        self.page = CareAreasDialog(state, wafer_map=dict(die_pitch_width=1000, die_pitch_height=2000,
                                                         die_corner_stage=[-500, -1000]))
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.show()
        process_events()
        self.page.groups.selectRow(0)
        self.register = self.page.group_buttons["Register"]
        self.group, self.other = self.page.state["groups"]
        self.assertTrue(self.register.isEnabled())

    def run_editor(self, interact):
        def edit(dialog):
            dialog.show()
            process_events()
            interact(dialog)
            self.assertFalse(dialog.isVisible())
            return dialog.result()
        with patch.object(RegisterCareAreaGroupDialog, "exec", edit):
            self.page._register_group()

    def test_mark_freezes_current_wafer_position_and_translates_only_selected_group(self):
        other = deepcopy(self.other)
        def register(dialog):
            self.assertEqual(dialog.canvas.stage_position, (.1, .2))
            self.assertEqual(stage_link.current_stage(), (600, 1400))
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertFalse(dialog.verify_button.isEnabled())
            stage_link.publish(750, 1500)
            click(dialog.mark_button)
            self.assertTrue(dialog.done_button.isEnabled())
            self.assertTrue(dialog.verify_button.isEnabled())
            self.assertEqual(dialog.preview["areas"][0][:2], [.25, .25])
            dialog.site_x.setValue(.45)
            click(dialog.done_button)
        self.run_editor(register)
        self.assertFalse(self.register.isEnabled())
        self.assertTrue(self.page.more_actions["Verify Group"].isEnabled())
        self.assertTrue(self.group["registered"])
        self.assertFalse(self.group["verified"])
        self.assertEqual(self.group["registration"]["site"], [.25, .25])
        self.assertEqual(self.group["registration"]["stage_um"], [750, 1500])
        self.assertEqual(self.group["registration"]["selected_die"], [1, -1])
        self.assertEqual(self.group["areas"][0][:2], [.25, .25])
        self.assertEqual(self.group["areas"][1], [.35, .35, .1, .1, "DCA"])
        self.assertEqual(self.page.groups.item(0, 2).text(), "V")
        self.assertEqual(self.other, other)
        self.assertEqual(self.source["care_areas"]["groups"][0]["registration"]["site"], [.9, .8])

    def test_verify_uses_marked_geometry_and_done_commits_both(self):
        def verify(dialog):
            dialog.show()
            process_events()
            self.assertEqual(dialog.canvas.stage_position, (.3, .2))
            self.assertEqual(stage_link.current_stage(), (800, 1400))
            click(dialog.mark_button)
            self.assertFalse(dialog.done_button.isEnabled())
            click(dialog.mark_button)
            click(dialog.done_button)
            return dialog.result()
        def register(dialog):
            dialog.site_x.setValue(.3)
            click(dialog.mark_button)
            with patch.object(VerifyCareAreaDialog, "exec", verify):
                dialog._verify()
        self.run_editor(register)
        self.assertEqual(self.group["registration"]["site"], [.3, .2])
        self.assertTrue(self.group["verified"])
        self.assertEqual(self.page.groups.item(0, 2).text(), "OK")
        self.assertAlmostEqual(self.page.canvas.stage_position[0], .5)
        self.assertAlmostEqual(self.page.canvas.stage_position[1], .4)
        self.assertFalse(self.other["registered"])

    def test_outside_undo_and_cancel_do_not_modify_import(self):
        old = deepcopy(self.page.state)
        def register(dialog):
            dialog.site_x.setValue(.9)
            click(dialog.mark_button)
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertIn("outside", dialog.status.text())
            dialog.site_x.setValue(.2)
            click(dialog.mark_button)
            click(dialog.undo_button)
            self.assertFalse(dialog.verify_button.isEnabled())
            self.assertEqual(dialog.preview["areas"], self.group["areas"])
            click(dialog.mark_button)
            click(dialog.cancel_button)
        self.run_editor(register)
        self.assertEqual(self.page.state, old)
        self.assertEqual(stage_link.current_stage(), (52, 61))
        self.assertTrue(self.register.isEnabled())

    def test_cancel_verification_returns_to_registration(self):
        def cancel(dialog):
            dialog.show()
            process_events()
            click(dialog.mark_button)
            click(dialog.cancel_button)
            return dialog.result()
        def register(dialog):
            click(dialog.mark_button)
            with patch.object(VerifyCareAreaDialog, "exec", cancel):
                dialog._verify()
            self.assertTrue(dialog.isVisible())
            self.assertTrue(dialog.done_button.isEnabled())
            click(dialog.done_button)
        self.run_editor(register)
        self.assertTrue(self.group["registered"])
        self.assertFalse(self.group["verified"])

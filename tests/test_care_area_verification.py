import unittest
from copy import deepcopy
from unittest.mock import patch

from manual_ui_helpers import click, process_events
from puma_ui.modules import stage_link
from puma_ui.modules.inspection_tests.care_areas import CareAreasDialog, VerifyCareAreaDialog
from puma_ui.qt_compat import QApplication, QDialog


class CareAreaVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(stage_link.publish, *stage_link.current_stage())
        stage_link.publish(77, 88)
        groups = [
            dict(name="Logic", kind="Imported", registered=True, verified=False,
                 areas=[[.1, .2, .3, .4], [.6, .7, .2, .1, "DCA"]]),
            dict(name="Mask", kind="DCA", parent="Logic", verified=False,
                 threshold="Do Not Inspect", areas=[[.2, .3, .4, .5]]),
        ]
        self.page = CareAreasDialog(dict(groups=groups, selected_die=[1, -1]),
                                    wafer_map=dict(die_pitch_width=1000, die_pitch_height=2000,
                                                   die_corner_stage=[-500, -1000]))
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.show()
        process_events()
        self.page.groups.selectRow(0)
        self.action = self.page.more_actions["Verify Group"]

    def execute(self, check):
        self.assertTrue(self.action.isEnabled())
        opened = []
        def run(dialog):
            dialog.show()
            process_events()
            opened.append(dialog)
            check(dialog)
            self.assertFalse(dialog.isVisible())
            return dialog.result()
        with patch.object(VerifyCareAreaDialog, "exec", run):
            self.page._verify_group()
        self.assertEqual(len(opened), 1)

    def test_stage_follows_wafer_coordinates_and_marks_all_regions(self):
        groups = self.page.state["groups"]
        before = deepcopy(groups)
        def verify(dialog):
            self.assertEqual(dialog.canvas.stage_position, (.1, .2))
            self.assertEqual(stage_link.current_stage(), (600, 1400))
            self.assertFalse(dialog.done_button.isEnabled())
            dialog.accept()
            self.assertTrue(dialog.isVisible())
            with patch.object(stage_link, "publish", wraps=stage_link.publish) as move:
                click(dialog.mark_button)
                self.assertEqual(move.call_count, 2)
                self.assertAlmostEqual(move.call_args_list[0].args[0], 900)
                self.assertAlmostEqual(move.call_args_list[0].args[1], 2200)
            self.assertEqual(dialog.canvas.stage_position, (.6, .7))
            self.assertEqual(stage_link.current_stage(), (1100, 2400))
            self.assertFalse(dialog.done_button.isEnabled())
            self.assertEqual(dialog.marked, 1)
            click(dialog.mark_button)
            self.assertEqual(dialog.marked, 2)
            self.assertFalse(dialog.mark_button.isEnabled())
            self.assertTrue(dialog.done_button.isEnabled())
            self.assertAlmostEqual(stage_link.current_stage()[0], 1300)
            self.assertAlmostEqual(stage_link.current_stage()[1], 2600)
            self.assertEqual(groups, before)
            click(dialog.done_button)
        self.execute(verify)
        self.assertTrue(groups[0]["verified"])
        self.assertEqual(groups[0]["status"], "OK")
        self.assertEqual(groups[0]["areas"], before[0]["areas"])
        self.assertEqual(groups[1], before[1])
        self.assertEqual(self.page.groups.item(0, 2).text(), "OK")
        self.assertAlmostEqual(self.page.canvas.stage_position[0], .8)

    def test_subgroup_verification_does_not_change_parent(self):
        self.page.groups.selectRow(1)
        parent, child = self.page.state["groups"]
        before = deepcopy(parent)
        def verify(dialog):
            self.assertEqual(dialog.total, 1)
            self.assertEqual(dialog.canvas.stage_position, (.2, .3))
            click(dialog.mark_button)
            click(dialog.done_button)
        self.execute(verify)
        self.assertTrue(child["verified"])
        self.assertEqual(parent, before)

    def test_cancel_restores_stage_and_preserves_existing_result(self):
        self.page.state["groups"][0].update(verified=True, status="OK")
        before = deepcopy(self.page.state)
        def verify(dialog):
            click(dialog.mark_button)
            click(dialog.cancel_button)
        self.execute(verify)
        self.assertEqual(self.page.state, before)
        self.assertFalse(self.page.changed)
        self.assertEqual(stage_link.current_stage(), (77, 88))

    def test_registration_selection_and_completion_gates(self):
        parent, child = self.page.state["groups"]
        parent["registered"] = False
        self.page._update_edit_controls()
        self.assertFalse(self.action.isEnabled())
        self.page.groups.selectRow(1)
        self.assertFalse(self.action.isEnabled())
        parent["registered"] = True
        self.page.groups.selectRow(0)
        with patch.object(VerifyCareAreaDialog, "exec", return_value=QDialog.Accepted):
            self.page._verify_group()
        self.assertFalse(parent["verified"])
        child["areas"] = []
        self.page.groups.selectRow(1)
        self.assertFalse(self.action.isEnabled())

    def test_empty_or_invalid_areas_cannot_be_verified(self):
        for areas in ([], [[.8, .2, .3, .3]], [[0, 0, 0, .5]], [[.2, .1]]):
            dialog = VerifyCareAreaDialog(areas)
            self.addCleanup(dialog.deleteLater)
            dialog.show()
            process_events()
            self.assertFalse(dialog.mark_button.isEnabled())
            self.assertFalse(dialog.done_button.isEnabled())
            dialog.accept()
            self.assertTrue(dialog.isVisible())
            dialog.close()

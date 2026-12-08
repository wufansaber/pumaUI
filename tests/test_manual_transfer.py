from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.modules.wafer_handling.dialog import WaferHandlingDialog
from puma_ui.modules.wafer_handling.operation import semi_wafer_id
from puma_ui.qt_compat import QApplication


def _dialog(**kwargs):
    return WaferHandlingDialog(operation_duration_ms=0, operation_timeout_ms=0, **kwargs)


class ManualTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_completion_timer_maps_the_carrier_when_it_expires(self):
        dialog = _dialog(transfer_settings={
            "timers_enabled": True,
            "load_seconds": 2,
            "unload_seconds": 3,
            "abort_seconds": 0,
            "load_port_ui_present": False,
        })
        dialog.load_carrier(2)
        self.assertFalse(dialog.carrier_loaded[2])
        self.assertIn(2, dialog.manual_transfers)
        dialog.advance_manual_transfer(2)
        self.assertTrue(dialog.carrier_loaded[2])
        self.assertTrue(dialog.carrier_mapped[2])
        self.assertNotIn(2, dialog.manual_transfers)
        dialog._transfer_clock.stop()
        dialog._blink_clock.stop()

    def test_zero_completion_timer_requires_the_pushbutton(self):
        dialog = _dialog(transfer_settings={
            "timers_enabled": True,
            "load_seconds": 0,
            "unload_seconds": 0,
            "load_port_ui_present": False,
        })
        dialog.load_carrier(2)
        self.assertFalse(dialog.carrier_loaded[2])
        self.assertNotIn(2, dialog.manual_transfers)
        self.assertIn("Manual Transfer Pushbutton", dialog.windowTitle())

    def test_pushbutton_starts_blinks_aborts_and_completes(self):
        dialog = _dialog(transfer_settings={
            "timers_enabled": True,
            "load_seconds": 0,
            "unload_seconds": 0,
            "abort_seconds": 0,
            "load_port_ui_present": True,
            "mode": "Manual",
        })
        button = dialog.port_panels[2].transfer_button
        self.assertFalse(button.isHidden())
        self.assertTrue(button.property("lit"))
        self.assertTrue(button.isEnabled())
        dialog.transfer_mode.setCurrentText("Auto")
        self.assertFalse(button.isEnabled())
        self.assertFalse(button.property("lit"))
        dialog.transfer_mode.setCurrentText("Manual")
        dialog.push_manual_transfer(2)
        self.assertTrue(button.property("blinking"))
        self.assertFalse(dialog.carrier_loaded[2])
        dialog.push_manual_transfer(2)
        self.assertNotIn(2, dialog.manual_transfers)
        self.assertFalse(dialog.carrier_loaded[2])
        dialog.push_manual_transfer(2)
        dialog.load_carrier(2)
        self.assertTrue(dialog.manual_transfers[2]["placed"])
        self.assertFalse(dialog.carrier_loaded[2])
        dialog.push_manual_transfer(2)
        self.assertTrue(dialog.carrier_loaded[2])
        self.assertTrue(dialog.carrier_mapped[2])
        dialog._blink_clock.stop()

    def test_abort_timer_expiry_lets_the_second_push_complete(self):
        dialog = _dialog(transfer_settings={
            "timers_enabled": True,
            "load_seconds": 0,
            "unload_seconds": 0,
            "abort_seconds": 1,
            "load_port_ui_present": True,
        })
        dialog.push_manual_transfer(2)
        dialog.advance_manual_transfer(1)
        self.assertIn(2, dialog.manual_transfers)
        dialog.push_manual_transfer(2)
        self.assertTrue(dialog.carrier_loaded[2])
        dialog._blink_clock.stop()

    def test_wafer_id_read_enable_shows_the_id_beside_the_slot(self):
        dialog = _dialog(wafer_id_settings={
            "system_configured": True,
            "read_enable": True,
            "operator_load_read": False,
            "edit_on_failure": False,
            "continue_on_failure": False,
        })
        self.assertTrue(dialog.read_wafer_id)
        self.assertEqual(dialog.port_panels[1].slot_buttons[25].caption_text(), "")
        self.assertNotIn(25, dialog.wafer_ids[1])
        self.assertTrue(dialog._load_wafer())
        expected = semi_wafer_id(1, 25)
        self.assertEqual(dialog.wafer_ids[1][25], expected)
        self.assertEqual(dialog.port_panels[1].slot_buttons[25].caption_text(), expected)
        self.assertEqual(dialog.port_panels[1].slot_buttons[24].caption_text(), "")
        self.assertNotEqual(semi_wafer_id(1, 25), semi_wafer_id(1, 3))
        self.assertTrue(semi_wafer_id(1, 3).endswith("-W03"))
        self.assertEqual(semi_wafer_id(1, 3).rsplit("-", 1)[0], semi_wafer_id(1, 25).rsplit("-", 1)[0])
        self.assertNotEqual(semi_wafer_id(1, 3).rsplit("-", 1)[0], semi_wafer_id(2, 3).rsplit("-", 1)[0])

    def test_wafer_id_read_enable_mocks_id_without_system_config(self):
        dialog = _dialog(wafer_id_settings={
            "system_configured": False,
            "read_enable": True,
        })
        self.assertTrue(dialog.read_wafer_id)
        self.assertNotIn(25, dialog.wafer_ids[1])
        self.assertTrue(dialog._load_wafer())
        expected = semi_wafer_id(1, 25)
        self.assertEqual(dialog.wafer_ids[1][25], expected)
        slot = dialog.port_panels[1].slot_buttons[25]
        self.assertEqual(slot.wafer_id, expected)
        self.assertEqual(slot.caption_text(), expected)
        dialog._unload_wafer()
        self.assertEqual(dialog.slot_states[1][25], "Present")
        self.assertEqual(dialog.port_panels[1].slot_buttons[25].caption_text(), "")

    def test_wafer_id_failure_prompts_to_continue_or_unload(self):
        dialog = _dialog(wafer_id_settings={
            "system_configured": True,
            "read_enable": True,
            "edit_on_failure": True,
            "continue_on_failure": False,
        })
        dialog.wafer_id_fail = True
        with patch.object(dialog, "_prompt_wafer_id", return_value=("LOT-9", True)):
            dialog._load_wafer()
        self.assertTrue(dialog.wafer_loaded)
        self.assertEqual(dialog.wafer_ids[1][25], "LOT-9")
        dialog._unload_wafer()
        dialog.wafer_id_fail = True
        with patch.object(dialog, "_prompt_wafer_id", return_value=("", False)):
            dialog._load_wafer()
        self.assertFalse(dialog.wafer_loaded)
        self.assertEqual(dialog.slot_states[1][25], "Present")

    def test_continue_on_wafer_id_failure_keeps_the_wafer_loaded(self):
        dialog = _dialog(wafer_id_settings={
            "system_configured": True,
            "operator_load_read": True,
            "edit_on_failure": False,
            "continue_on_failure": True,
        })
        dialog.wafer_id_fail = True
        dialog._load_wafer()
        self.assertTrue(dialog.wafer_loaded)
        self.assertEqual(dialog.wafer_ids[1][25], "")

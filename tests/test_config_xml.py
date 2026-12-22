import ast
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from puma_ui.machine_profile import COPY_FILL_MIN_GAP_UM
from puma_ui.modules.run_control import models


class MachineConfigTests(unittest.TestCase):
    def test_project_xml_covers_machine_tags_and_matches_fallbacks(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(models.default_config_path(), root / "config.xml")
        xml = ElementTree.parse(root / "config.xml")
        self.assertEqual(xml.findtext("DATA_TRANSFER/IS_WAFER_ID_SAME_FOR_REPEATS"), "0")
        leaves = [node for node in xml.iter() if not len(node)]
        values = {node.tag: (node.text or "").strip() for node in leaves}
        self.assertEqual(len(values), len(leaves), "Duplicate machine setting")

        # Include new settings when any module starts reading a new tag.
        keys = set()
        for path in (root / "puma_ui").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call) or getattr(call.func, "id", "") not in {
                    "config_tag", "_positive_config_limit", "_machine_setting",
                }:
                    continue
                if not isinstance(call.args[1], ast.Constant):
                    continue
                name = call.args[1].value
                fallback = call.args[2]
                expected = COPY_FILL_MIN_GAP_UM if name == "COPY_FILL_MIN_GAP_UM" else ast.literal_eval(fallback)
                self.assertEqual(values.get(name), str(expected), name)
                keys.add(name)
        self.assertEqual(set(values), keys)

    def test_packaged_defaults_are_per_tag_and_preserve_local_overrides(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shipped = folder / "config.xml"
            shipped.write_text(
                "<Config><MAXIMUM_TESTS_IN_RECIPE>31</MAXIMUM_TESTS_IN_RECIPE>"
                "<MAXIMUM_NEF_CLASSIFIERS>4</MAXIMUM_NEF_CLASSIFIERS>"
                "<ENABLE_CAGID_TO_TESTID_MAPPING>0</ENABLE_CAGID_TO_TESTID_MAPPING></Config>"
            )
            local = folder / "local.xml"
            local.write_text("<Config><ENABLE_CAGID_TO_TESTID_MAPPING>1</ENABLE_CAGID_TO_TESTID_MAPPING></Config>")
            prefs = {"config_xml": {"ENABLE_CAGID_TO_TESTID_MAPPING": 0, "MAXIMUM_NEF_CLASSIFIERS": 3}}
            with patch.object(models.sys, "frozen", True, create=True), patch.object(
                models.sys, "executable", str(folder / "Puma9980UI.exe")
            ):
                self.assertEqual(models.default_config_path(), shipped)
                self.assertTrue(models.cag_mapping_enabled(prefs, local))
                self.assertEqual(models.config_tag(prefs, "MAXIMUM_NEF_CLASSIFIERS", "5", local), "3")
                self.assertEqual(models.maximum_tests_in_recipe(), 31)
                self.assertEqual(models.inspection_abort_settings(prefs, local)["wafer_max_defect_count"], 250000)

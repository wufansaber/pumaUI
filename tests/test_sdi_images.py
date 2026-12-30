"""SDI image folders and simulator transfer (Figure 4-155)."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from puma_ui.main_window import PumaMainWindow
from puma_ui.modules.inspection_tests.dialog import default_test
from puma_ui.modules.inspection_tests.sdi import SingleDieInspectionDialog
from puma_ui.modules.recipe_lifecycle.dialogs import ImportRecipeSourceDialog
from puma_ui.photo_wafer import die_rect
from puma_ui.qt_compat import QApplication, QFileDialog, QFileInfo
from puma_ui.recipe_store import RecipeStore, capture_paths, ensure_recipe_folder


class SDIImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = RecipeStore(Path(tmp.name) / "tool" / "recipes.json")
        self.local = RecipeStore(Path(tmp.name) / "simulator" / "recipes.json")
        self.groups = [dict(name="Logic", kind="CA", enabled=True, threshold="R1",
                            areas=[[.07, .11, .25, .3], [.44, .22, .3, .35]])]

    def editor(self, store, state):
        editor = SingleDieInspectionDialog(state, self.groups, images_root=store.images_root)
        self.addCleanup(editor.deleteLater)
        return editor

    def save_capture(self):
        editor = self.editor(self.source, dict(photo_rect=die_rect(), groups={"Logic": {"enabled": True}}))
        editor._measure()
        editor._finish()
        self.assertFalse(self.source.images_root.exists())
        test = default_test(1)
        test["care_areas"]["groups"] = self.groups
        test["segmentation"]["sdi"] = editor.result_state
        recipe = self.source.new_recipe()
        recipe.update(tests=[test], inspection="SDI_Array")
        self.originals = {k: [a.image.copy() for a in analyses] for k, analyses in editor.cache.items()}
        saved = self.source.save_recipe(recipe)
        self.assertNotIn("pending_images", self.source.path.read_text(encoding="utf8"))
        self.assertNotIn("pending_images", (Path(saved["path"]) / "recipe.json").read_text(encoding="utf8"))
        return saved

    @staticmethod
    def state(recipe):
        return recipe["tests"][0]["segmentation"]["sdi"]

    def folders(self, store, recipe):
        results = self.state(recipe)["groups"]["Logic"]["box_results"]
        return [store.images_root / r["image_set"] for r in results]

    def check_links(self, store, recipe):
        links = sorted(Path(recipe["path"]).glob("SdiImages-*"))
        folders = self.folders(store, recipe)
        self.assertEqual(len(links), len(folders))
        for i, (link, folder) in enumerate(zip(links, folders), 1):
            self.assertEqual(link.name, f"SdiImages-{i}" + (".lnk" if os.name == "nt" else ""))
            self.assertEqual(Path(QFileInfo(str(link)).symLinkTarget()), folder)

    def test_transfer_and_reopen_uses_only_local_pixels(self):
        saved = self.save_capture()
        self.check_links(self.source, saved)
        path = Path(saved["path"]) / "recipe.json"
        chooser = ImportRecipeSourceDialog()
        self.addCleanup(chooser.deleteLater)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            chooser._browse_recipe()
        with patch("puma_ui.main_window.RecipeStore", return_value=self.local):
            window = PumaMainWindow()
        self.addCleanup(window.deleteLater)
        self.assertTrue(window._import_simulator_recipe(Path(chooser.selected["path"])))
        local = window.current_recipe
        self.assertNotEqual(saved["id"], local["id"])
        self.assertNotEqual(saved["path"], local["path"])
        self.check_links(self.local, local)
        missing = self.editor(self.local, self.state(local))
        self.assertTrue(missing.preview.missing_capture)
        self.assertIsNone(missing.preview.image)
        folders = self.folders(self.source, saved)
        self.assertIn(folders[0].name, missing.preview.toolTip())
        for folder in folders:
            shutil.copytree(folder, self.local.images_root / folder.name)
        reopened = RecipeStore(self.local.path).get_recipe(local["id"])
        with patch("puma_ui.modules.inspection_tests.sdi_analysis.channel_image", side_effect=AssertionError):
            editor = self.editor(self.local, self.state(reopened))
            for index in range(2):
                editor.box_choice.setCurrentIndex(index)
                for c, expected in enumerate(self.originals["Logic", index]):
                    editor.image_channel.setCurrentIndex(c)
                    self.assertEqual(editor.preview.image.convertToFormat(expected.format()), expected)
            editor.image_mode.setCurrentText("Graph with Peaks")
            self.assertIsNotNone(editor.preview.rendered)
        self.check_links(self.local, reopened)
        self.check_links(self.source, saved)
        (self.local.images_root / folders[0].name / "Ch2.png").write_bytes(b"invalid")
        self.assertTrue(self.editor(self.local, self.state(local)).preview.missing_capture)

    def test_copy_partial_regrab_and_link_cleanup(self):
        saved = self.save_capture()
        original = self.folders(self.source, saved)
        duplicate = self.source.duplicate_recipe(saved, "SDI_Copy")
        copy = self.source.save_recipe(duplicate)
        self.assertEqual(original, self.folders(self.source, copy))
        editor = self.editor(self.source, self.state(copy))
        editor._invalidate("Logic", [1])
        editor._measure()
        copy["tests"][0]["segmentation"]["sdi"] = editor.result_state
        changed = self.source.save_recipe(copy)
        current = self.folders(self.source, changed)
        self.assertEqual(current[0], original[0])
        self.assertNotEqual(current[1], original[1])
        self.assertTrue(all((folder / "Ch3.png").exists() for folder in original + current))
        ensure_recipe_folder(changed, self.source.recipes_root)
        self.check_links(self.source, saved)
        self.check_links(self.source, changed)
        self.state(changed)["groups"].clear()
        self.source.save_recipe(changed)
        self.assertFalse(list(Path(changed["path"]).glob("SdiImages-*")))
        self.check_links(self.source, saved)
        self.assertTrue(current[1].exists())

    def test_invalid_capture_id_does_not_load_or_link(self):
        saved = self.save_capture()
        result = self.state(saved)["groups"]["Logic"]["box_results"][0]
        result["image_set"] = "../" + result["image_set"]
        self.assertFalse(capture_paths(self.source.images_root, result["image_set"]))
        editor = self.editor(self.source, self.state(saved))
        self.assertTrue(editor.preview.missing_capture)
        self.assertIsNone(editor.preview.image)
        self.source.save_recipe(saved)
        self.assertEqual(len(list(Path(saved["path"]).glob("SdiImages-*"))), 1)

"""Rebuild and verify the photo demo in isolation. --install also updates the local library."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from puma_ui.qt_compat import QApplication, QColor, QPainter, QPen
from puma_ui.demo_content import (
    DEMO_COMPONENT_FILENAME, DEMO_RECIPE_ID, demo_components, demo_recipe, ensure_demo_review_results,
)
from puma_ui.modules.die_grid import InspectionGrid
from puma_ui.modules.inspection_tests.dialog import TestsSetupDialog
from puma_ui.modules.inspection_tests.segmentation_grab import load_site_images, site_image
from puma_ui.modules.run_control import generate_inspection_result
from puma_ui.modules.wafer_map.dialog import WaferMapSetupDialog
from puma_ui.photo_wafer import die_rect, matching_cells, photo, photo_die
from puma_ui.recipe_store import RecipeStore, recipe_folder_for

OUTPUT = ROOT / ".artifacts"


def require(value, message):
    if not value:
        raise ValueError(message)


def export_images(recipe):
    layout = recipe["wafer_map"]
    grid = InspectionGrid({}, layout)
    wafer = photo().copy()
    painter = QPainter(wafer)
    inspected = set(grid.cells())
    for cell in matching_cells():
        color = "#00ffd5" if cell in inspected else "#ff6347"
        painter.setPen(QPen(QColor(color), 1))
        x, y, w, h = die_rect(*grid.indices(*cell))
        painter.drawRect(x, y, w-1, h-1)
    painter.setPen(QPen(QColor("#ffdf00"), 4))
    painter.drawRect(*die_rect())
    painter.end()
    OUTPUT.mkdir(exist_ok=True)
    require(wafer.save(str(OUTPUT / "PUMA-DEMO-300-map.png")), "Cannot write map")
    require(photo().copy(*die_rect()).save(str(OUTPUT / "PUMA-DEMO-300-die.png")), "Cannot write die")
    for i, test in enumerate(recipe["tests"], 1):
        care = test["care_areas"]
        image = photo_die(care).copy()
        painter = QPainter(image)
        for group in reversed(care["groups"]):
            color = {"R1": "#ffd956", "R2": "#1af0de", "R3": "#df97ff"}.get(group["threshold"], "#ff6754")
            painter.setPen(QPen(QColor(color), 1))
            for rect in group["areas"]:
                painter.drawRect(*(round(511*v) for v in rect[:4]))
        painter.end()
        require(image.save(str(OUTPUT / f"PUMA-DEMO-300-test{i}.png")), "Cannot write Care Areas")


def verify(store):
    recipe = store.get_recipe(DEMO_RECIPE_ID)
    folder = Path(recipe["path"])
    require(json.loads((folder / "recipe.json").read_text(encoding="utf8")) == recipe, "Folder mismatch")
    layout = recipe["wafer_map"]
    editor = WaferMapSetupDialog(state=layout)
    count = editor.wafer_canvas.count_valid_die()
    require(count == layout["die_count"] == len(list(InspectionGrid({}, layout).cells())), "Die count mismatch")
    tests = TestsSetupDialog(recipe["tests"], wafer_loaded=True, wafer_aligned=True,
                             die_size_um=[layout["die_pitch_width"], layout["die_pitch_height"]],
                             npca_files=recipe["npca_files"], recipe_device=recipe["device"],
                             design_registration=recipe["dbb"], images_root=store.images_root)
    tests._finish()
    channel_count = 0
    for test in tests.result_tests:
        require(test["status"] == "Valid", test.get("validation_errors"))
        require(not tests._segmentation_issue(test), "Segmentation not ready")
        for site in test["segmentation"]["sites"]:
            channels = load_site_images(site, store.images_root)
            require(site.get("image_set") and len(channels) == 3, "Missing channel files")
            for number, image in enumerate(channels, 1):
                expected = site_image(site, number)
                require(image.convertToFormat(expected.format()) == expected, "Wrong image crop")
                channel_count += 1
    print(f"{count} die, {channel_count} external channel crops, {folder}")
    for slot, names in recipe["lot_plan"]["assignments"].items():
        setup = dict(recipe["run_setup"], selected_tests=names, slot=int(slot), wafer_id=f"W{int(slot):02d}")
        result = generate_inspection_result(recipe, setup)
        require(result["status"] == "Complete" and result["inspected_die_count"] == count, "Scan failed")
        grid = InspectionGrid({}, layout)
        for d in result["defects"]:
            point = grid.locate(d["x"], d["y"])
            require(point and d.get("photo_rect") == die_rect(*grid.indices(*point[:2])), "Bad Review crop")
        print("Slot", slot, result["test_names"], result["test_defects"])


def update(store):
    recipe = demo_recipe()
    other = [r for r in store.list_recipes() if r["id"] != DEMO_RECIPE_ID]
    previous = store.get_recipe(DEMO_RECIPE_ID)
    if previous:
        require(all(previous[k] == recipe[k] for k in ("device", "step", "inspection")), "Unexpected target")
    require(not any(r.get("device") == recipe["device"] and r.get("inspection") == recipe["inspection"]
                    for r in other), "Duplicate recipe identity")
    for bundle in store.list_component_bundles():
        if bundle["filename"] == DEMO_COMPONENT_FILENAME:
            legacy = (bundle.get("is_demo") and bundle.get("source_recipe") == recipe["inspection"]
                      and all(bundle.get(k, recipe[k]) == recipe[k] for k in ("device", "step"))
                      and "source_recipe_id" not in bundle)
            require(bundle.get("source_recipe_id") == DEMO_RECIPE_ID or legacy, "Unexpected component owner")
    saved = store.save_recipe(recipe, detail="Rebuilt from silicon_wafer.jpg and verified simulator setup.")
    store.save_component_bundle(DEMO_COMPONENT_FILENAME, saved, demo_components(saved))
    reopened = RecipeStore(store.path)
    require(other == [r for r in reopened.list_recipes() if r["id"] != DEMO_RECIPE_ID], "Other recipe changed")
    verify(reopened)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as directory:
        trial = RecipeStore(Path(directory) / "recipes.json")
        update(trial)
        require(len(ensure_demo_review_results(RecipeStore(trial.path))) == 2, "Review demo failed")
        export_images(demo_recipe())
    if args.install:
        path = Path(os.environ["LOCALAPPDATA"]) / "Puma9980UI" / "recipes.json"
        backup = path.parent / "Backups" / datetime.now().strftime("PUMA-DEMO-300-%Y%m%d-%H%M%S")
        backup.mkdir(parents=True)
        shutil.copy2(path, backup / path.name)
        original = recipe_folder_for(demo_recipe(), path.parent / "Recipes")
        if original.is_dir():
            shutil.copytree(original, backup / original.name)
        print("Backup", backup)
        update(RecipeStore(path))
    print("Verified")


if __name__ == "__main__":
    main()

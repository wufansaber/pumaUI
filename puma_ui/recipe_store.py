from __future__ import annotations

import base64
import csv
import io
import json
import os
import shutil
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional
from uuid import uuid4

from .machine_profile import UI_VERSION
from .config import DEFAULT_OPERATOR
from .modules.master_sample_plan import recipe_master


SCHEMA_VERSION = 4
HISTORY_NOTICE = "## Inspector generated recipe history file. DO NOT EDIT"
HISTORY_COLUMNS = (
    "VER", "DATE", "TOOLID", "SOFTWARE VERSION", "OPTICS TYPE",
    "OPTICS SUBTYPE", "USER", "EVENT", "COMMENT",
)


def history_rows(entries):
    """Render legacy records without attributing today's machine or operator to them."""
    for version, entry in enumerate(entries, 1):
        metadata = (
            entry.get("timestamp"), entry.get("tool_id"), entry.get("software_version"),
            entry.get("optics_type"), entry.get("optics_subtype"), entry.get("user"),
            entry.get("change") or entry.get("event"),
        )
        yield (
            str(version), *("—" if field in (None, "") else str(field) for field in metadata),
            str(entry.get("detail") or "None"),
        )


def history_log_lines(recipe, entries):
    yield HISTORY_NOTICE
    yield recipe.get("inspection", "")
    yield str(len(entries))
    stream = io.StringIO()
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerow(HISTORY_COLUMNS)
    writer.writerows(history_rows(entries))
    yield stream.getvalue().rstrip("\n")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def klarf_directory(store=None) -> Path:
    """Use the tool's configured Usr/KlarfDir or its simulator equivalent."""
    configured = os.environ.get("PUMA_KLARF_DIR") or (store and store.get_preferences().get("klarf_dir"))
    if configured:
        return Path(configured)
    root = store.path.parent if store else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Puma9980UI"
    return root / "KlarfDir"


def default_recipes_root() -> Path:
    """Folder that holds one directory per inspection recipe."""
    configured = os.environ.get("PUMA_RECIPES_DIR", "").strip()
    if configured:
        return Path(configured)
    local_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return local_data / "Puma9980UI" / "Recipes"


def _capture_id(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def capture_paths(root, image_set):
    """Resolve portable capture IDs only within this machine's Images directory."""
    if not _capture_id(image_set):
        return ()
    folder = Path(root) / image_set
    paths = tuple(folder / f"Ch{n}.png" for n in (1, 2, 3))
    try:
        if folder.resolve().parent != Path(root).resolve() or any(p.is_symlink() for p in paths):
            return ()
    except (OSError, RuntimeError):
        return ()
    return paths


segmentation_paths = capture_paths  # Also used by older segmentation clients.


def _save_capture(root, pending):
    """Allocate a fresh folder so re-grabbing never changes another recipe's images."""
    if not isinstance(pending, (tuple, list)) or len(pending) != 3:
        raise ValueError("A capture requires three channel images.")
    data = [base64.b64decode(encoded, validate=True) for encoded in pending]
    image_set = uuid4().hex
    paths = capture_paths(root, image_set)
    if not paths:
        raise OSError(f"Cannot access the local image directory {root}")
    paths[0].parent.mkdir(parents=True)
    try:
        for path, contents in zip(paths, data):
            path.write_bytes(contents)
    except OSError:
        for path in paths:
            path.unlink(missing_ok=True)
        paths[0].parent.rmdir()
        raise
    return image_set


def _save_inspection_images(recipe, root):
    for test in recipe.get("tests") or []:
        if not isinstance(test, dict):
            continue
        segmentation = test.get("segmentation") or {}
        for site in segmentation.get("sites") or []:
            pending = site.pop("pending_images", None)
            if pending is None and site.get("photo_rect") and site.get("grabbed") and not site.get("image_set"):
                from .modules.inspection_tests.segmentation_grab import _encode_image, site_image
                pending = [_encode_image(site_image(site, c)) for c in (1, 2, 3)]
            if pending is not None:
                site["image_set"] = _save_capture(root, pending)
        sdi = segmentation.get("sdi") or {}
        if sdi.get("groups"):
            _save_sdi_images(sdi, test.get("care_areas") or {}, root)


def _save_sdi_images(sdi, care, root):
    from .modules.inspection_tests.sdi_analysis import box_results, channel_image, pixel_box
    from .modules.inspection_tests.segmentation_grab import _encode_image

    source = care if care.get("photo_rect") else sdi
    for record in sdi["groups"].values():
        boxes = record.get("image_boxes") or [record.get("image_box") or sdi.get("image_box")]
        if not record.get("box_results") and record.get("feature_score") is not None:
            record["box_results"] = box_results(record, len(boxes))
        for i, result in enumerate(record.get("box_results") or []):
            if not result:
                continue
            pending = result.pop("pending_images", None)
            if pending is None and "image_set" not in result and i < len(boxes) and boxes[i]:
                # Older simulator measurements have coordinates but no stored pixels.
                rect = pixel_box(boxes[i])
                pending = [_encode_image(channel_image(source, rect, ch)) for ch in (1, 2, 3)]
            if pending is not None:
                result["image_set"] = _save_capture(root, pending)


def safe_recipe_part(value, fallback: str) -> str:
    text = str(value or "").strip()
    cleaned = "".join("_" if character in '<>:"/\\|?*' else character for character in text)
    cleaned = cleaned.rstrip(" .")
    return cleaned or fallback


def recipe_key(recipe: dict) -> tuple[str, str, str]:
    """Identify one Windows library destination regardless of letter case."""
    return tuple(safe_recipe_part(recipe.get(key), "").casefold() for key in ("device", "step", "inspection"))


def recipe_folder_for(recipe: dict, root: Path) -> Path:
    return (
        Path(root)
        / safe_recipe_part(recipe.get("device"), "Device")
        / safe_recipe_part(recipe.get("step"), "Step")
        / safe_recipe_part(recipe.get("inspection"), "Recipe")
    )


def _xml_text(value) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _publish_sdi_links(folder, recipe, images_root):
    """Publish Explorer links for people. Loading never follows an imported shortcut."""
    targets = []
    for test in recipe.get("tests") or []:
        sdi = (test.get("segmentation") or {}).get("sdi") or {}
        for group in (sdi.get("groups") or {}).values():
            for result in group.get("box_results") or []:
                paths = capture_paths(images_root, (result or {}).get("image_set"))
                if paths:
                    targets.append(paths[0].parent.absolute())
    suffix = ".lnk" if os.name == "nt" else ""
    existing = {p for p in folder.glob(f"SdiImages-*{suffix}")
                if p.stem.removeprefix("SdiImages-").isdigit() and p.suffix == suffix}
    if not targets and not existing:
        return
    from .qt_compat import QFile, QFileInfo

    def managed_target(link):
        path = Path(QFileInfo(str(link)).symLinkTarget())
        return path if path.parent.name == "Images" and _capture_id(path.name) else None

    for number, target in enumerate(dict.fromkeys(targets), 1):
        link = folder / f"SdiImages-{number}{suffix}"
        if link in existing:
            existing.remove(link)
            previous = managed_target(link)
            if not previous or previous == target:
                continue
        temp = folder / f".sdi-{uuid4().hex}{suffix}"
        if not QFile.link(str(target), str(temp)):
            raise OSError(f"Cannot create SDI image link for {target}")
        try:
            temp.replace(link)
        finally:
            temp.unlink(missing_ok=True)
    for link in existing:
        if managed_target(link):
            link.unlink()


def write_recipe_folder(folder: Path, recipe: dict, history_lines: Optional[Iterable[str]] = None,
                        *, images_root=None) -> Path:
    """Write the recipe directory Recipe Explorer opens."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = _xml_text(recipe.get("inspection", ""))
    device = _xml_text(recipe.get("device", ""))
    step = _xml_text(recipe.get("step", ""))
    (folder / "Header.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<Header name="{name}" device="{device}" step="{step}" '
        f'status="{_xml_text(recipe.get("status", ""))}" '
        f'approval="{_xml_text(recipe.get("approval", ""))}" '
        f'software="{_xml_text(recipe.get("software_version", ""))}"/>\n',
        encoding="utf-8",
    )
    lines = [str(line) for line in (history_lines or []) if str(line).strip()]
    if not lines:
        lines = list(history_log_lines(recipe, []))
    log = folder / "History.Log"
    if history_lines is not None or not log.exists():
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / "History.old").touch(exist_ok=True)
    (folder / "n.FLAG").write_text("", encoding="utf-8")
    (folder / "LotPlan.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"<LotPlan>{_xml_text(json.dumps(recipe.get('lot_plan') or {}, ensure_ascii=False))}</LotPlan>\n",
        encoding="utf-8",
    )
    (folder / "DataAnalysis.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<DataAnalysis/>\n',
        encoding="utf-8",
    )
    master = recipe_master(recipe.get("tests"), recipe.get("master_sample_plan"))
    care_index = 1
    for test in recipe.get("tests") or []:
        groups = ((test.get("care_areas") or {}).get("groups")) or []
        for group in groups:
            (folder / f"Care Area{care_index}.xml").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                f"<CareArea>{_xml_text(json.dumps(group, ensure_ascii=False))}</CareArea>\n",
                encoding="utf-8",
            )
            care_index += 1
    if care_index == 1:
        (folder / "Care Area1.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<CareArea/>\n',
            encoding="utf-8",
        )
    (folder / "CareAreaGeometryList.dat").write_text(
        "\n".join(f"Care Area{index}.xml" for index in range(1, care_index)) + "\n",
        encoding="utf-8",
    )
    (folder / "MasterSamplePlan.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"<MasterSamplePlan>{_xml_text(json.dumps(master, ensure_ascii=False))}</MasterSamplePlan>\n",
        encoding="utf-8",
    )
    alignment = recipe.get("alignment") or {}
    scores = alignment.get("scores") or {}
    for angle in ("0", "180"):
        (folder / f"Alignment_{angle}.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            f'<Alignment angle="{angle}" mode="{_xml_text(alignment.get("mode", ""))}">'
            f"{_xml_text(json.dumps(scores.get(angle) or {}, ensure_ascii=False))}</Alignment>\n",
            encoding="utf-8",
        )
    payload = deepcopy(recipe)
    payload["path"] = str(folder)
    _publish_sdi_links(folder, recipe, images_root or default_recipes_root().parent / "Images")
    (folder / "recipe.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return folder


def remove_recipe_folder(folder: Path, root: Path):
    try:
        resolved = Path(folder).resolve()
        root_resolved = Path(root).resolve()
    except OSError:
        return
    if resolved == root_resolved or root_resolved not in resolved.parents:
        return
    if resolved.is_dir():
        shutil.rmtree(resolved, ignore_errors=True)


def _within_directory(path: Path, root: Path) -> bool:
    try:
        resolved = Path(path).resolve()
        root_resolved = Path(root).resolve()
    except OSError:
        return False
    return resolved != root_resolved and root_resolved in resolved.parents


def ensure_recipe_folder(recipe: dict, root: Path, history_lines: Optional[Iterable[str]] = None) -> Path:
    """Make sure the recipe has a real directory and point path at that directory."""
    current_text = str(recipe.get("path") or "")
    current = Path(current_text) if current_text else None
    reusable = (
        current is not None
        and current.is_dir()
        and (
            (current / "recipe.json").is_file()
            or _within_directory(current, root)
        )
    )
    folder = current if reusable else recipe_folder_for(recipe, root)
    write_recipe_folder(folder, recipe, history_lines, images_root=Path(root).parent / "Images")
    if not reusable and current_text.lower().endswith(".json"):
        return Path(current_text)
    recipe["path"] = str(folder)
    return folder


def _bounded_port(value, default: int) -> int:
    try:
        return max(1, min(65535, int(value)))
    except (TypeError, ValueError):
        return default


class RecipeStore:
    """Small JSON-backed repository shared by all recipe setup dialogs."""

    def __init__(self, path: Optional[Path] = None, default_recipes: Optional[Iterable[dict]] = None):
        if path is None:
            local_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
            path = local_data / "Puma9980UI" / "recipes.json"
        self.path = Path(path)
        self.recipes_root = self.path.parent / "Recipes"
        self.images_root = self.path.parent / "Images"
        self._default_recipes = [deepcopy(recipe) for recipe in (default_recipes or [])]
        self._results_loaded = False
        self._results: list[dict] = []
        self._result_backups: list[dict] = []
        self._data = self._load()
        self._separate_result_storage()

    def _empty_data(self) -> dict:
        recipes = []
        for recipe in self._default_recipes:
            normalized = self._normalize_recipe(recipe)
            recipes.append(normalized)
        return {
            "schema_version": SCHEMA_VERSION,
            "recipes": recipes,
            "components": [],
            "history": [],
            "results": [],
            "result_backups": [],
            "job_queue": [],
            "transfer_queue": [],
            "utility_events": [],
            "preferences": {
                "print_on_run": {
                    "wafer_map_after_each_test": False,
                    "run_log_after_run": False,
                },
                "communication": {
                    "control_mode": "Local",
                    "secs_enabled": True,
                    "secs_host": "127.0.0.1",
                    "secs_port": 5000,
                    "ilink_enabled": False,
                    "ilink_host": "127.0.0.1",
                    "ilink_port": 6000,
                },
                "data_transfer": {
                    "running": True,
                    "protocol": "ILink",
                    "analysis_system": "AnalysisSystem1",
                    "host": "127.0.0.1",
                    "port": 6000,
                    "automatic_retry": True,
                },
                "equipment_constants": {},
                "preventive_maintenance": {},
                "click_and_mark": {},
                "sizing_workspace": {},
                "system_admin": {},
                "xp_offline": {},
            },
        }

    def _load(self) -> dict:
        if not self.path.exists():
            return self._empty_data()
        try:
            with self.path.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, ValueError, TypeError):
            self._backup_corrupt_store()
            return self._empty_data()

        if not isinstance(data, dict):
            self._backup_corrupt_store()
            return self._empty_data()

        data["schema_version"] = SCHEMA_VERSION
        for key in (
            "recipes",
            "components",
            "history",
            "results",
            "result_backups",
            "job_queue",
            "transfer_queue",
            "utility_events",
        ):
            if not isinstance(data.get(key), list):
                data[key] = []
        if not isinstance(data.get("preferences"), dict):
            data["preferences"] = {}
        print_on_run = data["preferences"].get("print_on_run")
        if not isinstance(print_on_run, dict):
            print_on_run = {}
        data["preferences"]["print_on_run"] = {
            "wafer_map_after_each_test": bool(print_on_run.get("wafer_map_after_each_test", False)),
            "run_log_after_run": bool(print_on_run.get("run_log_after_run", False)),
        }
        communication = data["preferences"].get("communication")
        if not isinstance(communication, dict):
            communication = {}
        data["preferences"]["communication"] = {
            "control_mode": (
                communication.get("control_mode")
                if communication.get("control_mode") in {"Remote", "Local", "Offline"}
                else "Local"
            ),
            "secs_enabled": bool(communication.get("secs_enabled", True)),
            "secs_host": str(communication.get("secs_host", "127.0.0.1")),
            "secs_port": _bounded_port(communication.get("secs_port", 5000), 5000),
            "ilink_enabled": bool(communication.get("ilink_enabled", False)),
            "ilink_host": str(communication.get("ilink_host", "127.0.0.1")),
            "ilink_port": _bounded_port(communication.get("ilink_port", 6000), 6000),
        }
        transfer = data["preferences"].get("data_transfer")
        if not isinstance(transfer, dict):
            transfer = {}
        data["preferences"]["data_transfer"] = {
            "running": bool(transfer.get("running", True)),
            "protocol": str(transfer.get("protocol", "ILink")),
            "analysis_system": str(transfer.get("analysis_system", "AnalysisSystem1")),
            "host": str(transfer.get("host", "127.0.0.1")),
            "port": _bounded_port(transfer.get("port", 6000), 6000),
            "automatic_retry": bool(transfer.get("automatic_retry", True)),
        }
        if not isinstance(data["preferences"].get("equipment_constants"), dict):
            data["preferences"]["equipment_constants"] = {}
        if not isinstance(data["preferences"].get("preventive_maintenance"), dict):
            data["preferences"]["preventive_maintenance"] = {}
        if not isinstance(data["preferences"].get("click_and_mark"), dict):
            data["preferences"]["click_and_mark"] = {}
        if not isinstance(data["preferences"].get("sizing_workspace"), dict):
            data["preferences"]["sizing_workspace"] = {}
        if not isinstance(data["preferences"].get("system_admin"), dict):
            data["preferences"]["system_admin"] = {}
        if not isinstance(data["preferences"].get("xp_offline"), dict):
            data["preferences"]["xp_offline"] = {}
        data["recipes"] = [self._normalize_recipe(recipe) for recipe in data["recipes"]]
        if not isinstance(data.get("result_index"), list):
            data["result_index"] = []
        return data

    def _results_path(self) -> Path:
        return self.path.with_name("results.json")

    def _result_summary(self, item: dict) -> dict:
        summary = {
            "id": item.get("id", ""),
            "lot_id": item.get("lot_id", ""),
            "wafer_id": item.get("wafer_id", ""),
            "inspection": item.get("inspection", ""),
            "device": item.get("device", ""),
            "step": item.get("step", ""),
            "recipe_id": item.get("recipe_id", ""),
            "scribe_id": item.get("scribe_id", ""),
            "status": item.get("status", ""),
            "defect_count": item.get("defect_count", len(item.get("defects") or [])),
            "slot": item.get("slot", ""),
            "repeat_index": item.get("repeat_index", ""),
            "wafer_orientation": item.get("wafer_orientation"),
            "created": item.get("created", ""),
            "completed": item.get("completed", ""),
            "is_demo": bool(item.get("is_demo", False)),
            "review_recent": bool(item.get("review_recent", False)),
            "source_format": item.get("source_format", ""),
            "path": item.get("path", ""),
            "demo_content_version": item.get("demo_content_version", ""),
        }
        selected_tests = item.get("selected_tests")
        if isinstance(selected_tests, list):
            summary["selected_tests"] = list(selected_tests)
        return summary

    def _result_shard_path(self, result_id: str) -> Path:
        return self.path.parent / "results" / f"{result_id}.json"

    def result_path(self, result_id: str) -> Path:
        shard = self._result_shard_path(result_id)
        return shard if shard.is_file() else self._results_path()

    def _read_result_shard(self, result_id: str) -> Optional[dict]:
        path = self._result_shard_path(result_id)
        if not result_id or not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as stream:
                payload = json.load(stream)
        except (OSError, ValueError, TypeError):
            return None
        return payload if isinstance(payload, dict) else None

    def _write_result_shard(self, result: dict) -> None:
        result_id = str(result.get("id") or "")
        if not result_id:
            return
        path = self._result_shard_path(result_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, separators=(",", ":"))
        temporary.replace(path)

    def _results_are_compact(self) -> bool:
        defects = 0
        for item in self._results:
            defects += len(item.get("defects") or [])
            if defects > 20000:
                return False
        return True

    def _separate_result_storage(self):
        """Keep defect results out of the recipe file so opening the UI does not parse them."""
        legacy_results = self._data.get("results") if isinstance(self._data.get("results"), list) else []
        legacy_backups = self._data.get("result_backups") if isinstance(self._data.get("result_backups"), list) else []
        side = self._results_path()
        if side.exists():
            if not self._data.get("result_index"):
                self._ensure_results()
                self._sync_result_index()
                if self.path.exists():
                    self.flush()
            else:
                self._results_loaded = False
            if legacy_results or legacy_backups:
                self._data["results"] = []
                self._data["result_backups"] = []
                if self.path.exists():
                    self.flush()
            return
        if legacy_results or legacy_backups:
            self._results = legacy_results
            self._result_backups = legacy_backups
            self._results_loaded = True
            self._sync_result_index()
            self._write_results_file()
            if self.path.exists():
                self.flush()
            return
        self._results = []
        self._result_backups = []
        # A large first lot may be stored entirely in per-wafer shards.
        self._results_loaded = not bool(self._data.get("result_index"))

    def _ensure_results(self):
        if self._results_loaded:
            return
        results: list[dict] = []
        backups: list[dict] = []
        path = self._results_path()
        if path.exists():
            try:
                with path.open("r", encoding="utf-8") as stream:
                    payload = json.load(stream)
            except (OSError, ValueError, TypeError):
                payload = {}
            if isinstance(payload, dict):
                if isinstance(payload.get("results"), list):
                    results = payload["results"]
                if isinstance(payload.get("result_backups"), list):
                    backups = payload["result_backups"]
        by_id = {
            item.get("id"): item
            for item in results
            if isinstance(item, dict) and item.get("id")
        }
        folder = self.path.parent / "results"
        if folder.is_dir():
            for shard in folder.glob("*.json"):
                try:
                    with shard.open("r", encoding="utf-8") as stream:
                        payload = json.load(stream)
                except (OSError, ValueError, TypeError):
                    continue
                if isinstance(payload, dict) and payload.get("id"):
                    by_id[payload["id"]] = payload
        index_ids = [
            item.get("id")
            for item in (self._data.get("result_index") or [])
            if isinstance(item, dict) and item.get("id")
        ]
        if index_ids:
            self._results = [by_id[item_id] for item_id in index_ids if item_id in by_id]
        else:
            self._results = list(by_id.values())
        self._result_backups = backups
        self._results_loaded = True

    def _sync_result_index(self):
        self._ensure_results()
        self._data["result_index"] = [self._result_summary(item) for item in self._results]
        self._data["results"] = []
        self._data["result_backups"] = []

    def _write_results_file(self):
        self._ensure_results()
        path = self._results_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        payload = {"results": self._results, "result_backups": self._result_backups}
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
        temporary.replace(path)

    def _persist_results(self, changed_ids=None, removed_ids=None):
        self._sync_result_index()
        if self._results_are_compact():
            self._write_results_file()
        else:
            for item_id in removed_ids or []:
                shard = self._result_shard_path(str(item_id))
                if shard.exists():
                    try:
                        shard.unlink()
                    except OSError:
                        pass
            for item in self._results:
                if changed_ids is None or item.get("id") in changed_ids:
                    self._write_result_shard(item)
        self.flush()

    def load_result_records(self) -> list[dict]:
        """Loaded result bodies. Callers must not mutate the returned objects."""
        self._ensure_results()
        return self._results

    def result_count(self) -> int:
        if self._results_loaded:
            return len(self._results)
        return len(self._data.get("result_index") or [])

    def result_summaries(self, inspection: str = "") -> list[dict]:
        if self._results_loaded:
            items = [self._result_summary(item) for item in self._results]
        else:
            items = [dict(item) for item in (self._data.get("result_index") or []) if isinstance(item, dict)]
        if inspection:
            items = [item for item in items if item.get("inspection") == inspection]
        return items

    def _backup_corrupt_store(self):
        if not self.path.exists():
            return
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = self.path.with_name(f"{self.path.stem}.corrupt-{timestamp}-{uuid4().hex[:6]}{self.path.suffix}")
        try:
            self.path.replace(backup)
        except OSError:
            pass

    def _normalize_recipe(self, recipe: dict) -> dict:
        result = deepcopy(recipe)
        result.setdefault("id", uuid4().hex)
        result.setdefault("inspection", "New")
        result.setdefault("device", "Device1")
        result.setdefault("step", "Layer1")
        result.setdefault("source", "local")
        result.setdefault("recent", False)
        result.setdefault("date_created", _now())
        result.setdefault("last_modified", result["date_created"])
        result.setdefault("status", "Incomplete")
        result.setdefault("approval", "Engineering")
        result.setdefault("software_version", UI_VERSION)
        result.setdefault("wafer_orientation", "180 deg")
        result.setdefault("auto_learn", "No")
        result.setdefault("state", "Recipe setup is incomplete.")
        result.setdefault("path", "")
        result.setdefault("recipe_filter", "All Recipes")
        result.setdefault("recipe_type", "Normal")
        result.setdefault("pixel_perfect_enabled", True)
        result.setdefault("sizing", {
            "sizing_enabled": False,
            "collect_sizing_data": False,
            "scale_factors": {
                "Small": 0.60, "Medium": 0.85, "Large": 0.50,
                "Tall": 1.90, "Dim": 1.40, "Planar": 1.00,
            },
            "cut_lines": {
                "Small": 13.0, "Large": 17.0, "Very Large": 21.0,
                "Tall": 1000.0, "Dim": 400.0, "Planar": 196.0,
            },
        })
        result.setdefault("components", {})
        result.setdefault("tests", [])
        result.setdefault("dirty", False)
        return result

    def list_recipes(self) -> list[dict]:
        return deepcopy(self._data["recipes"])

    def get_recipe(self, recipe_id: str) -> Optional[dict]:
        recipe = self._find(recipe_id)
        return deepcopy(recipe) if recipe else None

    def new_recipe(self) -> dict:
        return self._normalize_recipe(
            {
                "inspection": "New",
                "device": "Device1",
                "step": "Layer1",
                "status": "Incomplete",
                "state": "New inspection loaded. Complete wafer and test setup, then save the recipe.",
                "recipe_type": "Normal",
                "dirty": True,
            }
        )

    def duplicate_recipe(self, source: dict, name: str, *, derivative: bool = False) -> dict:
        recipe = self._normalize_recipe(source)
        source_name = source.get("inspection", "")
        recipe["id"] = uuid4().hex
        recipe["inspection"] = name
        recipe["date_created"] = _now()
        recipe["last_modified"] = recipe["date_created"]
        recipe["recent"] = True
        recipe["dirty"] = True
        recipe["derived_from"] = source_name if derivative else ""
        if derivative:
            recipe["recipe_type"] = "Derivative"
            recipe["status"] = "Incomplete"
            recipe["state"] = "Derivative recipe requires reselection of the first alignment site or die origin."
            alignment = deepcopy(recipe.get("alignment") or {})
            alignment["derivative_origin_reselection_required"] = True
            alignment["derivative_origin_reselected"] = False
            recipe["alignment"] = alignment
        self.record_history(
            "Create Derivative" if derivative else "Save As",
            recipe,
            f"Created from {source_name}",
            persist=False,
        )
        return recipe

    def save_recipe(self, recipe: dict, *, event: str = "Save Recipe", detail: str = "") -> dict:
        saved = self._normalize_recipe(recipe)
        _save_inspection_images(saved, self.images_root)
        saved["last_modified"] = _now()
        saved["dirty"] = False
        managed_file = str(saved.get("path") or "").lower().endswith(".json")
        if not managed_file:
            saved["path"] = str(recipe_folder_for(saved, self.recipes_root))
        existing = self._find(saved["id"])
        change = ""
        if event in ("Save Inspection", "Save Inspection As", "Save Recipe", "Create Recipe"):
            change = "Created" if existing is None else "Modified"
            if existing and recipe_key(existing) != recipe_key(saved):
                change = "Moved"
        if existing is None:
            self._data["recipes"].append(saved)
        else:
            existing.clear()
            existing.update(saved)
        self.record_history(event, saved, detail or saved.get("comments", ""), change=change, persist=False)
        self.publish_recipe_folder(saved)
        self.flush()
        return deepcopy(saved)

    def publish_recipe_folder(self, recipe: dict) -> Path:
        lines = history_log_lines(recipe, self.recipe_history(recipe))
        current = Path(str(recipe.get("path") or ""))
        folder = recipe_folder_for(recipe, self.recipes_root)
        if not str(recipe.get("path") or "").lower().endswith(".json"):
            if recipe.get("path") and current.is_dir():
                folder = current
            else:
                recipe["path"] = str(folder)
                stored = self._find(recipe.get("id", ""))
                if stored is not None:
                    stored["path"] = recipe["path"]
        return write_recipe_folder(folder, recipe, lines, images_root=self.images_root)

    def install_recipe_if_missing(
        self,
        recipe: dict,
        *,
        event: str = "Install Recipe",
        detail: str = "",
        persist: bool = False,
    ) -> dict:
        """Add a stable bundled recipe without replacing operator-owned data."""
        candidate = self._normalize_recipe(recipe)
        existing = self._find(candidate["id"])
        if existing is not None:
            return deepcopy(existing)
        self._data["recipes"].append(candidate)
        self.record_history(event, candidate, detail, persist=False)
        if persist:
            self.flush()
        return deepcopy(candidate)

    def delete_recipe(self, recipe_id: str) -> bool:
        recipe = self._find(recipe_id)
        if recipe is None:
            return False
        folder = Path(str(recipe.get("path") or ""))
        library_folder = recipe_folder_for(recipe, self.recipes_root)
        self._data["recipes"].remove(recipe)
        self.record_history("Delete Recipe", recipe, persist=False)
        if folder.suffix.lower() != ".json":
            remove_recipe_folder(folder, self.recipes_root)
        remove_recipe_folder(library_folder, self.recipes_root)
        self.flush()
        return True

    def set_recent(self, recipe_id: str, recent: bool = True):
        recipe = self._find(recipe_id)
        if recipe is not None:
            recipe["recent"] = recent
            self.flush()

    def clear_recent(self):
        for recipe in self._data["recipes"]:
            recipe["recent"] = False
        self.flush()

    def save_component_bundle(self, filename: str, source_recipe: dict, components: dict) -> dict:
        bundle = {
            "id": uuid4().hex,
            "filename": filename,
            "source_recipe_id": source_recipe.get("id", ""),
            "source_recipe": source_recipe.get("inspection", ""),
            "device": source_recipe.get("device", ""),
            "step": source_recipe.get("step", ""),
            "approval": source_recipe.get("approval") or "Engineering",
            "wafer_diameter": (source_recipe.get("wafer_properties") or {}).get("diameter")
                              or (source_recipe.get("wafer_properties") or {}).get("diameter_mm"),
            "created": _now(),
            "version": 1,
            "components": deepcopy(components),
        }
        previous = next(
            (item for item in self._data["components"] if item.get("filename") == filename),
            None,
        )
        if previous is None:
            self._data["components"].append(bundle)
        else:
            if previous.get("is_demo") and source_recipe.get("is_demo"):
                bundle["is_demo"] = True
            bundle["id"] = previous.get("id") or bundle["id"]
            bundle["version"] = int(previous.get("version") or 1) + 1
            previous.clear()
            previous.update(bundle)
        self.record_history("Extract Components", source_recipe, f"{filename} v{bundle['version']}", persist=False)
        self.flush()
        return deepcopy(bundle)

    def install_component_bundle_if_missing(
        self,
        filename: str,
        source_recipe: dict,
        components: dict,
        *,
        persist: bool = False,
    ) -> dict:
        """Install bundled validation data without replacing operator components."""
        existing = next(
            (item for item in self._data["components"] if item.get("filename") == filename),
            None,
        )
        if existing is not None:
            return deepcopy(existing)
        bundle = {
            "id": uuid4().hex,
            "filename": filename,
            "source_recipe": source_recipe.get("inspection", ""),
            "device": source_recipe.get("device", ""),
            "step": source_recipe.get("step", ""),
            "approval": source_recipe.get("approval") or "Engineering",
            "wafer_diameter": (source_recipe.get("wafer_properties") or {}).get("diameter")
                              or (source_recipe.get("wafer_properties") or {}).get("diameter_mm"),
            "created": _now(),
            "version": 1,
            "is_demo": True,
            "components": deepcopy(components),
        }
        self._data["components"].append(bundle)
        self.record_history(
            "Install Demo Components",
            source_recipe,
            filename,
            persist=False,
        )
        if persist:
            self.flush()
        return deepcopy(bundle)

    def list_component_bundles(self) -> list[dict]:
        return deepcopy(self._data["components"])

    def record_history(self, event: str, recipe: dict, detail: str = "", *, change="", persist: bool = True):
        preferences = self._data["preferences"]
        security = (preferences.get("system_admin") or {}).get("security") or {}
        self._data["history"].append(
            {
                "timestamp": _now(),
                "event": event,
                "change": change,
                "recipe_id": recipe.get("id"),
                "user": security.get("current_user", DEFAULT_OPERATOR),
                "tool_id": recipe.get("tool_id", preferences.get("tool_id")),
                "software_version": recipe.get("software_version"),
                "optics_type": recipe.get("optics_type", preferences.get("optics_type")),
                "optics_subtype": recipe.get("optics_subtype", preferences.get("optics_subtype")),
                "inspection": recipe.get("inspection", ""),
                "device": recipe.get("device", ""),
                "step": recipe.get("step", ""),
                "detail": detail,
            }
        )
        if persist:
            self.flush()

    def history(self, inspection: str = "") -> list[dict]:
        entries = self._data["history"]
        if inspection:
            entries = [item for item in entries if item.get("inspection") == inspection]
        return deepcopy(entries)

    def recipe_history(self, recipe: dict) -> list[dict]:
        target = recipe_key(recipe)
        recipe_id = recipe.get("id")

        def belongs_to_recipe(item):
            if recipe_id and item.get("recipe_id"):
                return item["recipe_id"] == recipe_id
            return recipe_key(item) == target

        return deepcopy([item for item in self._data["history"] if belongs_to_recipe(item)])

    def list_results(self) -> list[dict]:
        self._ensure_results()
        return deepcopy(self._results)

    def get_result(self, result_id: str) -> Optional[dict]:
        shard = self._read_result_shard(result_id)
        if shard is not None:
            return deepcopy(shard)
        self._ensure_results()
        result = next(
            (item for item in self._results if item.get("id") == result_id),
            None,
        )
        return deepcopy(result) if result else None

    def save_imported_lot(self, name: str, wafers: list[dict]) -> list[dict]:
        """Publish all wafers of a new lot in one result-index update."""
        name = name.strip()
        if not name or not wafers:
            raise ValueError("A lot name and wafer results are required.")
        if any(str(item.get("lot_id", "")).casefold() == name.casefold()
               for item in self.result_summaries()):
            raise ValueError("This Lot Result Name is already in use. Enter a new name.")
        created = _now()
        saved = [dict(wafer, lot_id=name, id=uuid4().hex, created=created, completed=created)
                 for wafer in wafers]
        previous = self._data.get("result_index") or []
        try:
            if self._results_loaded:
                self._results.extend(saved)
                self._persist_results(changed_ids={item["id"] for item in saved})
            else:
                for item in saved:
                    self._write_result_shard(item)
                self._data["result_index"] = previous + [self._result_summary(item) for item in saved]
                self.flush()
        except (OSError, TypeError, ValueError):
            self._data["result_index"] = previous
            if self._results_loaded:
                del self._results[-len(saved):]
            raise
        return saved

    def save_result(self, result: dict) -> dict:
        saved = deepcopy(result)
        saved.setdefault("id", uuid4().hex)
        saved.setdefault("created", _now())
        if not self._results_loaded:
            index = [
                item for item in (self._data.get("result_index") or [])
                if isinstance(item, dict) and item.get("id") != saved["id"]
            ]
            index.append(self._result_summary(saved))
            self._data["result_index"] = index
            self._write_result_shard(saved)
            self.flush()
            return deepcopy(saved)
        existing = next(
            (item for item in self._results if item.get("id") == saved["id"]),
            None,
        )
        if existing is None:
            self._results.append(saved)
        else:
            existing.clear()
            existing.update(saved)
        self._persist_results(changed_ids={saved["id"]})
        return deepcopy(saved)

    def delete_result(self, result_id: str) -> bool:
        if not self._results_loaded:
            index = [
                item for item in (self._data.get("result_index") or [])
                if isinstance(item, dict)
            ]
            if not any(item.get("id") == result_id for item in index):
                return False
            self._data["result_index"] = [item for item in index if item.get("id") != result_id]
            shard = self._result_shard_path(result_id)
            if shard.exists():
                try:
                    shard.unlink()
                except OSError:
                    pass
            self.flush()
            return True
        self._ensure_results()
        result = next(
            (item for item in self._results if item.get("id") == result_id),
            None,
        )
        if result is None:
            return False
        self._results.remove(result)
        self._persist_results(changed_ids=set(), removed_ids={result_id})
        return True

    def overwrite_results(self, result_ids: Iterable[str], new_results: Iterable[dict], *, backup=False) -> list[dict]:
        self._ensure_results()
        identifiers = set(result_ids)
        replaced = [item for item in self._results if item.get("id") in identifiers]
        if backup:
            timestamp = _now()
            for item in replaced:
                archived = deepcopy(item)
                archived["backup_created"] = timestamp
                archived["backup_of"] = item.get("id", "")
                archived["backup_root"] = r"e:\Data\KTINSPTR\Usr\Results300Backup"
                device = str(archived.get("device") or "").strip()
                step = str(archived.get("step") or "").strip()
                path_parts = [archived["backup_root"]]
                if device:
                    path_parts.append(device)
                if step:
                    path_parts.append(step)
                archived["backup_path"] = "\\".join(path_parts)
                self._result_backups.append(archived)
        self._results = [item for item in self._results if item.get("id") not in identifiers]
        saved = []
        for result in new_results:
            item = deepcopy(result)
            item.setdefault("id", uuid4().hex)
            item.setdefault("created", _now())
            self._results.append(item)
            saved.append(deepcopy(item))
        self._persist_results()
        return saved

    def list_result_backups(self) -> list[dict]:
        self._ensure_results()
        return deepcopy(self._result_backups)

    def rename_lot(self, old_name: str, new_name: str) -> int:
        old_name = str(old_name).strip()
        new_name = str(new_name).strip()
        if not old_name or not new_name:
            return 0
        self._ensure_results()
        changed = 0
        for collection in (self._results, self._result_backups, self._data["job_queue"], self._data["transfer_queue"]):
            for item in collection:
                if item.get("lot_id") == old_name:
                    item["lot_id"] = new_name
                    changed += 1
        if changed:
            self._persist_results()
        return changed

    def get_preferences(self) -> dict:
        return deepcopy(self._data["preferences"])

    def update_preferences(self, changes: dict) -> dict:
        for key, value in changes.items():
            if isinstance(value, dict) and isinstance(self._data["preferences"].get(key), dict):
                self._data["preferences"][key].update(deepcopy(value))
            else:
                self._data["preferences"][key] = deepcopy(value)
        self.flush()
        return self.get_preferences()

    def list_transfer_items(self) -> list[dict]:
        return deepcopy(self._data["transfer_queue"])

    def save_transfer_item(self, item: dict) -> dict:
        saved = deepcopy(item)
        saved.setdefault("id", uuid4().hex)
        saved.setdefault("created", _now())
        saved.setdefault("status", "Pending")
        existing = next(
            (entry for entry in self._data["transfer_queue"] if entry.get("id") == saved["id"]),
            None,
        )
        if existing is None:
            self._data["transfer_queue"].append(saved)
        else:
            existing.clear()
            existing.update(saved)
        self.flush()
        return deepcopy(saved)

    def remove_transfer_item(self, item_id: str) -> bool:
        item = next(
            (entry for entry in self._data["transfer_queue"] if entry.get("id") == item_id),
            None,
        )
        if item is None:
            return False
        self._data["transfer_queue"].remove(item)
        self.flush()
        return True

    def record_utility_event(self, category: str, message: str, *, severity: str = "Info") -> dict:
        event = {
            "timestamp": _now(),
            "category": str(category),
            "severity": str(severity),
            "message": str(message),
        }
        self._data["utility_events"].append(event)
        self.flush()
        return deepcopy(event)

    def utility_events(self, category: str = "") -> list[dict]:
        entries = self._data["utility_events"]
        if category:
            entries = [item for item in entries if item.get("category") == category]
        return deepcopy(entries)

    def list_jobs(self) -> list[dict]:
        return deepcopy(self._data["job_queue"])

    def save_job(self, job: dict) -> dict:
        saved = deepcopy(job)
        saved.setdefault("id", uuid4().hex)
        saved.setdefault("created", _now())
        existing = next(
            (item for item in self._data["job_queue"] if item.get("id") == saved["id"]),
            None,
        )
        if existing is None:
            self._data["job_queue"].append(saved)
        else:
            existing.clear()
            existing.update(saved)
        self.flush()
        return deepcopy(saved)

    def remove_job(self, job_id: str) -> bool:
        job = next(
            (item for item in self._data["job_queue"] if item.get("id") == job_id),
            None,
        )
        if job is None:
            return False
        self._data["job_queue"].remove(job)
        self.flush()
        return True

    def purge_jobs(self):
        self._data["job_queue"] = []
        self.flush()

    def flush(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(self._data, stream, ensure_ascii=False, indent=2)
        temporary.replace(self.path)

    def _find(self, recipe_id: str) -> Optional[dict]:
        return next((recipe for recipe in self._data["recipes"] if recipe.get("id") == recipe_id), None)

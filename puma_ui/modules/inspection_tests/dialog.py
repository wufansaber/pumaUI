from __future__ import annotations

from copy import deepcopy
from math import pi
from pathlib import Path
from typing import Optional

from ... import theme
from ...machine_profile import (
    COPY_FILL_MIN_GAP_UM, DEFAULT_LIGHT_LEVEL, DEFAULT_SCAN_LINE, INSPECTION_SAMPLE_RATES, MAX_LIGHT_LEVEL,
    MIN_LIGHT_LEVEL, NORMAL_SAMPLE_RATE, SCAN_LINES, iris_options, scan_description, scan_error, scan_line,
)
from ..iris import IRIS_RETRAIN, set_iris_choices
from ..optics_files import default_inspection_optics_files
from ...qt_compat import (
    QAbstractItemView,
    QAction,
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QEvent,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPainter,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    Qt,
    QTimer,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)
from ...widgets import ClassicButton
from ..wafer_properties.dialogs import ORIENTATION_CHOICES, canonical_orientation
from ..nanopoint_design import (
    DESIGN_MODES, NP_DESIGN, legacy_npca_files, nanopoint_care_issue, sync_npca_groups,
)
from .care_areas import (
    CareAreasDialog, care_area_status, default_care_area_state, imported_group, normalized_care_area_state,
)
from .fourier import (
    FourierFilterTrainingDialog,
    _training_grid,
    default_fourier_state,
    fourier_test_optics,
    normalize_fourier_state,
    skip_fourier_training,
    train_fourier_state,
    validate_fourier_state,
)
from .light_training import (
    LightTrainingDialog,
    default_light_training_state,
    light_level_editor,
    normalized_light_training_state,
    simulate_light_training,
    validate_light_training_state,
)
from .nef import (
    IdoClassifierDialog,
    NuisanceFilterSetupDialog,
    classifier_compatibility_errors,
    classifier_from_path,
    default_nef_state,
    normalize_classifier,
    normalize_nef_state,
    populate_classifier_tree,
    validate_nef_state,
)
from .nanopoint_search import assign_target_ids, build_run_recipe, image_care_group, search_variants
from .nanopoint import (
    NanoPointImageTemplatesDialog,
    default_nanopoint_state,
    normalize_nanopoint_state,
    validate_nanopoint_state,
)
from .sample_plan import SamplePlanDialog, default_sample_plan, inspectable_die_count, normalized_sample_plan
from ..master_sample_plan import MASTER_NAME, TEST_LOCAL_PLANS, recipe_master, sample_plan_snapshot, stored_master
from ..swath_coverage import COVERAGE_BASES, COVERAGE_CHOICES, coverage_fraction, coverage_setting
from .segmentation_grab import load_site_images
from .segmentation import (
    SegmentationDialog, SegmentationImageGrabDialog, SegmentationSetupDialog,
    SingleDieInspectionDialog, default_segmentation_state, normalized_segmentation_state,
    validate_segmentation_regions,
)
from ..die_grid import InspectionGrid, WAFER_DIAMETER_UM, care_rectangles, die_coverage, excluded_group, region_type, wafer_coverage
from .sensitivity import (
    SensitivityDialog,
    default_sensitivity_state,
    validate_sensitivity,
)


ORIENTATIONS = list(ORIENTATION_CHOICES)
SELECTED_TEST_COLOR = "#FF00FF"


class _TestNameHeader(QHeaderView):
    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.selected_section = -1
        self.setSectionsClickable(True)
        self.setHighlightSections(False)

    def set_selected_section(self, section: int):
        self.selected_section = section
        self.viewport().update()

    def paintSection(self, painter, rect, logicalIndex):
        painter.save()
        color = QColor(SELECTED_TEST_COLOR if logicalIndex == self.selected_section else "#d8d5cd")
        painter.fillRect(rect, color)
        painter.setPen(QColor("#8d8980"))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.setPen(QColor("#000000"))
        painter.setFont(self.font())
        text = self.model().headerData(logicalIndex, Qt.Horizontal, Qt.DisplayRole)
        painter.drawText(rect, int(Qt.AlignCenter), "" if text is None else str(text))
        painter.restore()
FOURIER_RETRAIN_FIELDS = {
    "incidence_angle", "illumination_mode", "imaging_mode", "pixel_size", "sample_rate", "iris",
}


def _imaging_modes(index, angle):
    modes = ["DoubleDarkField", "DarkField", "BrightField"]
    if index == 2 and angle == "Normal":
        modes.append("EdgeField")
    return modes


def optics_change_invalidates_fourier(field: str, test=None) -> bool:
    if field in FOURIER_RETRAIN_FIELDS:
        return True
    if not test or not test["fourier"]["options"].get("use_test_optics"):
        return False
    return field in test["inspection_optics"] or field in {
        "focus_offset", "enabled", "polarization", "aperture", "numerical_aperture",
    }


def _inspection_profile_values(profile):
    """Validate the saved Advanced Inspection Optics snapshot before editing a test."""
    fields = {
        "pixel_size": scan_line(profile["pixel_size"]),
        "sample_rate": profile["sample_rate"],
        "incidence_angle": profile["beam_incidence"],
        "incident_polarization": profile["polarization"],
        "focus_offset": float(profile["focus_offset"]),
    }
    if (fields["pixel_size"] not in SCAN_LINES or fields["sample_rate"] not in INSPECTION_SAMPLE_RATES
            or fields["incidence_angle"] not in ("Oblique", "Normal")
            or fields["incident_polarization"] not in ("P-POL", "S-POL", "C-POL")
            or not -50 <= fields["focus_offset"] <= 50):
        raise ValueError("Review the scan line, sample rate, incidence, polarization and focus offset.")
    for key, low, high in (("aperture", 0, 100), ("numerical_aperture", 0.10, 1.40)):
        if key in profile:
            fields[key] = float(profile[key])
            if not low <= fields[key] <= high:
                raise ValueError(f"Invalid {key.replace('_', ' ')}.")
    channels = []
    for i, row in enumerate(profile.get("channels", [])):
        if i >= 3 or len(row) != 7:
            raise ValueError("Invalid collection channel layout.")
        level = float(row[3]["text"])
        if not MIN_LIGHT_LEVEL <= level <= MAX_LIGHT_LEVEL:
            raise ValueError(f"Channel {i + 1} light level must be between 8 and 200.")
        if (row[4]["text"] not in iris_options(fields["pixel_size"], i, fields["incidence_angle"])
                or row[2]["text"] not in ("None", "P-POL", "S-POL", "C-POL")
                or row[5]["text"] not in _imaging_modes(i, fields["incidence_angle"])):
            raise ValueError(f"Review channel {i + 1} polarization, IRIS and imaging mode.")
        channels.append({
            "enabled": bool(row[1]["checked"]), "polarization": row[2]["text"],
            "light_level": level, "iris": row[4]["text"], "imaging_mode": row[5]["text"],
            "use_fourier_filter": bool(row[6]["checked"]),
        })
    return fields, channels


def default_test(number: int, wafer_type: str = "Patterned", orientation: str = "Down (180 deg.)") -> dict:
    mode = "Test" if wafer_type == "Blank" else "Random"
    care = default_care_area_state()
    if wafer_type == "Blank":
        care.update(coordinate_space="wafer", die_size_um=[WAFER_DIAMETER_UM] * 2)
    return {
        "name": f"Test {number}",
        "mode": mode,
        "orientation": canonical_orientation(str(orientation)),
        "optics_name": "",
        "run_single_die": False,
        "focus_offset": 0.0,
        "focus_mode": "Median Die",
        "save_image_patches": False,
        "sensitivity_tuner_scan": "OFF",
        "coverage": 100,
        "save_feature_vectors": False,
        "feature_vector_version": "3.0A",
        "run_nef": False,
        "nef": default_nef_state(),
        "nano_point_templates": default_nanopoint_state(),
        "run_ido": False,
        "ido_classifier": None,
        "rbb_recipe": "",
        "run_dbb": False,
        "dbb_classifier": None,
        "run_unsupervised_grouping": False,
        "unsupervised_groups": 8,
        "inspection_optics": {
            "pixel_size": DEFAULT_SCAN_LINE,
            "sample_rate": NORMAL_SAMPLE_RATE,
            "speed": "High Throughput Mode",
            "incident_polarization": "P-POL",
            "incidence_angle": "Oblique",
            "laser_power_density": 0.004341,
        },
        "channels": [
            {
                "name": "1 (Left)",
                "enabled": True,
                "polarization": "None",
                "light_level": DEFAULT_LIGHT_LEVEL,
                "iris": "OPEN",
                "imaging_mode": "DoubleDarkField",
                "use_fourier_filter": False,
            },
            {
                "name": "2 (Right)",
                "enabled": True,
                "polarization": "None",
                "light_level": DEFAULT_LIGHT_LEVEL,
                "iris": "OPEN",
                "imaging_mode": "DoubleDarkField",
                "use_fourier_filter": False,
            },
            {
                "name": "3 (Center)",
                "enabled": True,
                "polarization": "None",
                "light_level": DEFAULT_LIGHT_LEVEL,
                "iris": "OPEN",
                "imaging_mode": "DarkField",
                "use_fourier_filter": False,
            },
        ],
        "fourier_trained": False,
        "fourier": default_fourier_state(),
        "light_trained": False,
        "light_training": default_light_training_state(),
        "care_areas": care,
        "segmentation": default_segmentation_state(),
        "sample_plan": default_sample_plan(),
        "sensitivity": default_sensitivity_state(),
        "status": "Incomplete",
    }


def normalize_test(test: dict, number: int, wafer_type: str, orientation: str) -> dict:
    result = default_test(number, wafer_type, orientation)
    if not isinstance(test, dict):
        return result
    for key, value in test.items():
        if key not in {"inspection_optics", "channels", "nef", "fourier", "nano_point_templates", "ido_classifier", "dbb_classifier"}:
            result[key] = deepcopy(value)
    plan = result["sample_plan"] = result.get("sample_plan") or {}
    result["coverage"] = plan["coverage"] = coverage_setting(
        (test.get("sample_plan") or {}).get("coverage", test.get("coverage", 100))
    )
    if test.get("orientation") not in (None, ""):
        result["orientation"] = canonical_orientation(str(test["orientation"]))
    else:
        result["orientation"] = canonical_orientation(str(orientation))
    result["inspection_optics"].update(deepcopy(test.get("inspection_optics") or {}))
    channels = test.get("channels") or []
    for index, channel in enumerate(channels[:3]):
        result["channels"][index].update(deepcopy(channel))
    result["nef"] = normalize_nef_state(test.get("nef"))
    result["ido_classifier"] = normalize_classifier(test.get("ido_classifier"))
    result["dbb_classifier"] = deepcopy(test.get("dbb_classifier"))
    result["fourier"] = normalize_fourier_state(test.get("fourier"))
    if skip_fourier_training(result["fourier"]):
        result["fourier_trained"] = False
        for channel in result["channels"]:
            channel["use_fourier_filter"] = False
    if not result.get("fourier_trained"):
        result["fourier"]["trained"] = False
        result["fourier"]["analysis_valid"] = False
    result["nano_point_templates"] = normalize_nanopoint_state(test.get("nano_point_templates"))
    if result.get("run_ido"):
        result["save_feature_vectors"] = True
    if result.get("run_unsupervised_grouping"):
        result["save_feature_vectors"] = True
    pixel = scan_line(result["inspection_optics"].get("pixel_size", DEFAULT_SCAN_LINE))
    result["inspection_optics"]["pixel_size"] = pixel
    if "focus_offset" not in test and "focus_offset" in result["inspection_optics"]:
        result["focus_offset"] = result["inspection_optics"]["focus_offset"]
    angle = result["inspection_optics"].get("incidence_angle", "Oblique")
    if angle != "Normal":
        result["fourier"]["enforce_specular_block"] = False
        if result["channels"][2]["imaging_mode"] == "EdgeField":
            result["channels"][2]["imaging_mode"] = "DarkField"
    for index, channel in enumerate(result["channels"]):
        if channel.get("iris") not in iris_options(pixel, index, angle):
            channel["iris"] = "OPEN"
    if _fourier_optics_changed(result):
        result["fourier_trained"] = result["light_trained"] = False
        result["fourier"].update(trained=False, analysis_valid=False)
        result["light_training"]["trained"] = False
        result["status"] = "Incomplete"
        for channel in result["channels"]:
            channel["use_fourier_filter"] = False
    return result


def training_care_state(test):
    """Blank wafers use the whole disk without adding a user-defined group to the recipe."""
    state = normalized_care_area_state(test.get("care_areas"))
    if state.get("coordinate_space") == "wafer" and not state["groups"]:
        state["groups"] = [{
            "name": "Entire Wafer", "kind": "CA", "enabled": True,
            "areas": [[0.0, 0.0, 1.0, 1.0]],
        }]
    return state


def _apply_light_training(test, state):
    test["light_training"] = state
    test["light_trained"] = bool(state.get("trained"))
    for channel, trained in zip(test["channels"], state["channels"]):
        for key in ("light_level", "exposure", "edr"):
            if key in trained:
                channel[key] = trained[key]


def has_inspection_area(test):
    rectangles = care_rectangles(test)
    if (test.get("care_areas") or {}).get("coordinate_space") == "wafer":
        return wafer_coverage(*rectangles) > 0
    return die_coverage(*rectangles) > 0


def _fourier_optics_changed(test):
    state = test.get("fourier") or {}
    inputs = state.get("training_inputs") or {}
    return (state.get("options", {}).get("use_test_optics") and "optics" in inputs
            and inputs["optics"] != fourier_test_optics(test))


def _fourier_availability(test):
    """Training and box coverage determine which channels can use the filter."""
    state = test.get("fourier") or {}
    if skip_fourier_training(state):
        return set(), ["Training skipped for a naturally Fourier filtered array"]
    if _fourier_optics_changed(test):
        return set(), ["Test Optics changed. Repeat Fourier Filter Training."]
    if not test.get("fourier_trained") or not state.get("trained"):
        return set(), ["Fourier Filter is enabled but training is incomplete"]
    errors = validate_fourier_state(state)
    if errors:
        return set(), errors
    channels = {int(c) for box in state["boxes"] for c in box["channels"] if str(c).isdigit()}
    return channels, []


def _selected_fourier_errors(test):
    selected = {i for i, channel in enumerate(test.get("channels", []), 1)
                if channel.get("enabled") and channel.get("use_fourier_filter")}
    if not selected:
        return []
    available, errors = _fourier_availability(test)
    return errors or [f"Fourier Filter training does not cover channel {i}" for i in sorted(selected - available)]


def _sdi_measured(test: dict) -> bool:
    return bool(((test.get("segmentation") or {}).get("sdi") or {}).get("measured"))


def validate_test(test: dict, *, maximum_classifiers=5) -> list[str]:
    if test.get("mode") == "No Test":
        return ["test is not defined"]
    errors = []
    error = scan_error(test.get("inspection_optics"))
    if error:
        errors.append(error)
    if not any(channel.get("enabled") for channel in test.get("channels", [])):
        errors.append("no collection channel is enabled")
    care_state = training_care_state(test)
    if issue := nanopoint_care_issue(test.get("mode"), care_state["groups"]):
        errors.append(issue)
    if not test.get("mode"):
        errors.append("test mode is not defined")
    if not has_inspection_area(test):
        errors.append("no enabled Care Area Group is defined")
    for group in care_state["groups"]:
        if group.get("enabled", True):
            code, reason = care_area_status(group, care_state)
            if code == "T" or (imported_group(group) and code in {"V", "R", "VR"}):
                errors.append(f"Care Area Group {group.get('name', '')}: {reason}")
    plan = test.get("sample_plan") or {}
    if care_state.get("coordinate_space") != "wafer" and not plan:
        errors.append("Sample Plan is not defined")
    if plan:
        if plan.get("inspection_type") not in ("Full Die", "Partial Die", "Inner Die"):
            errors.append("Select a valid Sample Plan inspection type")
        if plan.get("selected_count") == 0:
            errors.append("Sample Plan has no inspectable die")
        errors.extend(plan.get("validation_errors") or [])
    if not test.get("sensitivity"):
        errors.append("Sensitivity parameters are not defined")
    errors.extend(_selected_fourier_errors(test))
    if not test.get("light_trained"):
        errors.append("Light Training is incomplete")
    else:
        errors.extend(
            validate_light_training_state(
                test.get("light_training"),
                test.get("focus_mode", "Median Die"),
                care_state,
                care_state.get("die_size_um", [5100.0, 16600.0]),
            )
        )
    errors.extend(validate_segmentation_regions((test.get("segmentation") or {}).get("regions")))
    errors.extend(validate_sensitivity(test.get("sensitivity") or default_sensitivity_state(),
                                       {t["name"]: region_type(t) for t in care_state["thresholds"]}))
    if test.get("run_single_die") and not _sdi_measured(test):
        errors.append("Single Die Inspection cell size is not measured")
    if test.get("run_nef"):
        nef_state = normalize_nef_state(test.get("nef"))
        if not nef_state["classifiers"]:
            errors.append("NEF is enabled but no classifier is attached")
        elif not any(item["enabled"] for item in nef_state["classifiers"]):
            errors.append("Enable at least one classifier or turn off Run NEF")
        errors.extend(
            validate_nef_state(
                nef_state,
                test.get("orientation", ""),
                test.get("feature_vector_version", "3.0A"),
                maximum_classifiers,
            )
        )
    if test.get("run_ido"):
        classifier = normalize_classifier(test.get("ido_classifier"))
        if classifier is None:
            errors.append("iDO is enabled but no iDO classifier is attached")
        elif classifier.get("type") != "iDO":
            errors.append("Run iDO requires an iDO classifier")
        else:
            errors.extend(
                classifier_compatibility_errors(
                    classifier,
                    test.get("orientation", ""),
                    test.get("feature_vector_version", "3.0A"),
                )
            )
        if not test.get("save_feature_vectors"):
            errors.append("Run iDO requires Save Feature Vectors")
    if test.get("run_dbb") and not test.get("dbb_classifier"):
        errors.append("DBB is enabled but no DBB classifier is attached")
    if test.get("run_unsupervised_grouping"):
        groups = int(test.get("unsupervised_groups", 8))
        if not 2 <= groups <= 32:
            errors.append("Unsupervised Grouping requires between 2 and 32 groups")
        if not test.get("save_feature_vectors"):
            errors.append("Unsupervised Grouping requires Save Feature Vectors")
    nanopoint = test.get("nano_point_templates") or {}
    errors.extend(validate_nanopoint_state(nanopoint))
    if nanopoint.get("tbi_poi_search_recipe") and not nanopoint.get("tbi_run_recipe"):
        errors.append("Run Search POI to generate the NanoPoint run recipe")
    return errors


class TestsSetupDialog(QDialog):
    PARAMETER_ROWS = [
        ("Mode", "mode", "mode"),
        ("Test Orientation", "orientation", "orientation"),
        ("Test Name", "name", "text"),
        ("Optics Name", "optics_name", "optics_name"),
        ("Run Single Die Inspection", "run_single_die", "check"),
        ("Focus Offset", "focus_offset", "focus"),
        ("Focus Mode", "focus_mode", "focus_mode"),
        ("Save Image Patches", "save_image_patches", "check"),
        ("Sensitivity Tuner Scan", "sensitivity_tuner_scan", "scan"),
        ("Coverage %", "coverage", "coverage"),
        ("Feature Vectors", "feature_vectors", "section"),
        ("    Save Feature Vectors", "save_feature_vectors", "check"),
        ("    Feature Vector Version", "feature_vector_version", "feature_version"),
        ("NEF", "nef", "section"),
        ("    NEF Classifier(s)", "", "nef_classifier"),
        ("    View NEF Classifier(s)", "", "nef_view"),
        ("    Run NEF", "run_nef", "check"),
        ("iDO", "ido", "section"),
        ("    iDO Classifier", "", "ido_classifier"),
        ("    View iDO Classifier", "", "ido_view"),
        ("    Run iDO", "run_ido", "check"),
        ("Rule Based Binning", "rule_based_binning", "section"),
        ("    RBB Recipe", "rbb_recipe", "text"),
        ("Design Based Binning", "design_based_binning", "section"),
        ("    DBB Classifier", "", "dbb_classifier"),
        ("    Run DBB", "run_dbb", "check"),
        ("Unsupervised Grouping", "unsupervised_grouping", "section"),
        ("    # Groups", "unsupervised_groups", "group_count"),
        ("    Run Unsupervised Grouping", "run_unsupervised_grouping", "check"),
        ("Test Info", "test_info", "section"),
        ("    # Care Areas", "care_area_count", "test_info"),
        ("    Area (cm2)", "care_area_cm2", "test_info"),
        ("    # Die", "die_count", "test_info"),
        ("    Time (MM:SS)", "estimated_time", "test_info"),
        ("    % of Die As Care Area", "care_area_percent", "test_info"),
        ("Inspection Optics", "inspection_optics", "section"),
        ("    Inspection Pixel Size", "pixel_size", "pixel"),
        ("    Inspection Sample Rate", "sample_rate", "sample_rate"),
        ("    Speed", "speed", "speed"),
        ("    Incident Polarization", "incident_polarization", "incident"),
        ("    Incidence Angle", "incidence_angle", "angle"),
        ("    Laser Power Density", "laser_power_density", "laser"),
        ("Storage Information", "storage", "section"),
        ("    Image Patches", "save_image_patches", "storage"),
        ("    Feature Vectors", "save_feature_vectors", "storage"),
    ]
    SECTION_FLAGS = {
        "feature_vectors": "save_feature_vectors",
        "nef": "run_nef",
        "ido": "run_ido",
        "rule_based_binning": "rbb_recipe",
        "design_based_binning": "run_dbb",
        "unsupervised_grouping": "run_unsupervised_grouping",
    }

    def __init__(
        self,
        tests: Optional[list[dict]] = None,
        *,
        maximum_tests: int = 50,
        maximum_classifiers: int = 5,
        fill_min_gap_um: float = COPY_FILL_MIN_GAP_UM,
        optics_files=None,
        wafer_type: str = "Patterned",
        wafer_orientation: str = "Down (180 deg.)",
        inner_die_defined: bool = False,
        wafer_loaded: bool = False,
        wafer_aligned: bool = False,
        wafer_geometry_defined: bool = True,
        die_size_um=None,
        defect_data: Optional[dict] = None,
        wafer_context_provider=None,
        stage_orientation=None,
        rotate_stage=None,
        initial_module: Optional[str] = None,
        initial_test_index: int = 0,
        master_sample_plan=None,
        npca_files=None,
        recipe_device="",
        design_registration=None,
        images_root=None,
        klarf_dir=None,
        parent=None,
    ):
        super().__init__(parent)
        self.maximum_tests = maximum_tests
        self.maximum_classifiers = maximum_classifiers
        self.fill_min_gap_um = fill_min_gap_um
        self.optics_files = default_inspection_optics_files() if optics_files is None else optics_files
        self.on_edit_state_changed = None
        self.wafer_type = wafer_type
        self.images_root = images_root
        self.klarf_dir = klarf_dir
        self.wafer_orientation = canonical_orientation(str(wafer_orientation))
        self.inner_die_defined = bool(inner_die_defined)
        self.wafer_loaded = bool(wafer_loaded)
        self.wafer_aligned = bool(wafer_aligned)
        self.stage_ready = self.wafer_loaded and self.wafer_aligned
        self.wafer_geometry_defined = bool(wafer_geometry_defined)
        if die_size_um is None:
            die_size_um = (WAFER_DIAMETER_UM,) * 2 if wafer_type == "Blank" else (5100.0, 16600.0)
        self.die_size_um = [float(value) for value in die_size_um[:2]]
        self.defect_data = deepcopy(defect_data or {})
        self.wafer_context_provider = wafer_context_provider
        self.wafer_map = {}
        self.orientation_maps = {}
        self.tests = [
            normalize_test(item, index + 1, wafer_type, wafer_orientation)
            for index, item in enumerate(tests or [])
        ]
        self.master_sample_plan = recipe_master(self.tests, master_sample_plan)
        for test in self.tests:
            if (test.get("sample_plan") or {}).get("master_plans"):
                test["sample_plan"].pop("master_plans", None)
        # Lot Plan uses names, so retain the source identity even across renames and deletions.
        self.original_names = [test["name"] if test.get("mode") != "No Test" else None for test in self.tests]
        self.result_tests = None
        self.npca_files = legacy_npca_files(self.tests) if npca_files is None else deepcopy(npca_files)
        self.has_npca_catalog = npca_files is not None or bool(self.npca_files)
        self.npca_device = recipe_device
        dbb = design_registration or {}
        self.recipe_rdf = dbb.get("rdf_file", "") if (
            not dbb.get("rdf_device") or not recipe_device or dbb["rdf_device"].casefold() == recipe_device.casefold()
        ) else ""
        self.npca_reference = self.recipe_rdf if dbb.get("registered") else ""
        self.changed = False
        self.current_test = max(0, min(int(initial_test_index), len(self.tests) - 1)) if self.tests else 0
        self.test_clipboard = None
        self.sample_plan_clipboard = None
        self.sample_plan_page = None
        self.fourier_page = None
        self.nanopoint_page = None
        self.care_area_page = None
        self.light_training_page = None
        self.sensitivity_editor = None
        self._sensitivity_action = None
        self._sensitivity_popups = {}
        self.finished.connect(self._close_sensitivity_popups)
        self.stage_orientation = (
            self.wafer_orientation if stage_orientation is None else canonical_orientation(str(stage_orientation))
        )
        self.rotate_stage = rotate_stage
        self.stage_rotation_performed = False
        self._loading = False
        self.section_expanded = {key: key == "inspection_optics"
                                 for _, key, kind in self.PARAMETER_ROWS if kind == "section"}
        self.initial_module = initial_module
        self.setWindowTitle("Tests")
        self.resize(1280, 820)
        self.setMinimumSize(1040, 700)
        self._build_ui()
        self._ensure_display_test()
        self._rebuild_matrix()
        self._refresh_external_wafer_context()
        if self.initial_module:
            QTimer.singleShot(0, self._open_initial_module)

    def _open_initial_module(self):
        self._refresh_external_wafer_context()
        module = self.initial_module
        self.initial_module = None
        handlers = {
            "fourier_filter": self._fourier_training,
            "light_level": self._light_training,
            "sensitivity": self.open_sensitivity_setup,
            "defect_filters": self._sensitivity_setup,
            "care_areas": self._care_areas,
            "sample_plan": self._sample_plan,
        }
        handler = handlers.get(module)
        if handler:
            handler()

    def _wafer_ready(self):
        return self.wafer_loaded and (self.wafer_type == "Blank" or self.wafer_aligned)

    @staticmethod
    def care_area_wafer_issue(wafer_type, wafer_loaded, wafer_aligned, wafer_geometry_defined):
        if wafer_type == "Blank":
            return "" if wafer_loaded else "Load a wafer before editing Care Areas."
        if not wafer_loaded or not wafer_aligned:
            return "Load and align the wafer before opening Care Areas."
        if not wafer_geometry_defined:
            return "Complete Die Values in Wafer Map before opening Care Areas."
        return ""

    def _care_area_issue(self):
        if self.tests[self.current_test].get("mode") == "No Test":
            return "Define a test before opening Care Areas."
        issue = self.care_area_wafer_issue(
            self.wafer_type, self.wafer_loaded, self.wafer_aligned and self.stage_ready,
            self.wafer_geometry_defined,
        )
        if not issue and not self._orientation_matches(self.current_test):
            return "Rotate the wafer to the Test Orientation first."
        return issue

    def _refresh_retrain_access(self):
        # An offline recipe can have alignment data without a wafer on the stage.
        ready = self.wafer_loaded and self.wafer_aligned and self.stage_ready
        self.retrain_group.setEnabled(ready)
        self.retrain_button.setToolTip("" if ready else "Load and align a wafer before retraining.")

    def update_wafer_context(
        self,
        *,
        wafer_loaded: bool,
        wafer_aligned: bool,
        wafer_geometry_defined: bool,
        die_size_um=None,
        stage_ready=None,
    ):
        self.wafer_loaded = bool(wafer_loaded)
        self.wafer_aligned = bool(wafer_aligned)
        self.stage_ready = (self.wafer_loaded and self.wafer_aligned) if stage_ready is None else bool(stage_ready)
        self.wafer_geometry_defined = bool(wafer_geometry_defined)
        if die_size_um is not None:
            self.die_size_um = [float(value) for value in die_size_um[:2]]
            self._sync_blank_dimensions()
        self._refresh_retrain_access()
        if self.care_area_page is not None:
            self.care_area_page.update_access(self._care_area_issue(), self.wafer_aligned)
        if self.nanopoint_page is not None:
            self.nanopoint_page.wafer_loaded = self.wafer_loaded
            self.nanopoint_page.wafer_aligned = self.wafer_aligned and self.stage_ready
            self.nanopoint_page.premap_defined = self.wafer_geometry_defined
        self._refresh_module_buttons()

    def _refresh_external_wafer_context(self):
        if self.wafer_context_provider is None:
            return
        context = self.wafer_context_provider() or {}
        if context.get("stage_orientation") is not None:
            self.stage_orientation = canonical_orientation(str(context["stage_orientation"]))
        self.wafer_map = context.get("wafer_map") or {}
        self.orientation_maps = context.get("orientation_maps") or {}
        if "defect_data" in context and self.defect_data != context["defect_data"]:
            self.defect_data = deepcopy(context["defect_data"] or {})
            for test in self.tests:
                care = test.get("care_areas") or {}
                care.pop("setup_review_defects", None)
                care.pop("setup_review_filtered", None)
        self.inner_die_defined = bool(self.wafer_map.get("inner_die_defined", self.inner_die_defined))
        self.update_wafer_context(
            wafer_loaded=context.get("wafer_loaded", self.wafer_loaded),
            wafer_aligned=context.get("wafer_aligned", self.wafer_aligned),
            stage_ready=context.get("stage_ready"),
            wafer_geometry_defined=context.get(
                "wafer_geometry_defined", self.wafer_geometry_defined
            ),
            die_size_um=context.get("die_size_um", self.die_size_um),
        )

    def _build_ui(self):
        self.setStyleSheet(
            """
            QDialog { background: #cfcbc2; }
            QFrame#rightPanel { background: #e7e4dc; border-left: 1px solid #a8a49a; }
            """
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # Keep the command column outside the stack that switches the editor.
        sidebar = QWidget()
        column = QVBoxLayout(sidebar)
        column.setContentsMargins(8, 8, theme.PANE_GAP, 8)
        self.test_menus = QStackedWidget()
        self.test_menus.setFixedWidth(132)
        self.test_menus.addWidget(self._left_menu())
        self.test_menus.addWidget(self._sensitivity_menu())
        column.addWidget(self.test_menus)
        layout.addWidget(sidebar)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.summary_page = QWidget()
        self.pages.addWidget(self.summary_page)
        self.pages.currentChanged.connect(
            lambda index: sidebar.setVisible(index == 0 or self.sensitivity_editor is not None)
        )
        root = QHBoxLayout(self.summary_page)
        theme.apply_layout(root, 8, 8, theme.PANE_GAP)
        root.setContentsMargins(0, 8, 8, 8)

        center = QVBoxLayout()
        # The application theme sizes standalone controls taller than a table row.
        # Let the cell rectangle size embedded editors, including newly revealed rows.
        cell_styles = """
            QTableWidget::item { padding: 0px; }
            QTableWidget QPushButton, QTableWidget QLineEdit, QTableWidget QComboBox,
            QTableWidget QSpinBox, QTableWidget QDoubleSpinBox {
                min-height: 0px; padding: 0px 3px;
            }
        """
        row_height = max(23, self.fontMetrics().height() + 6)
        self.matrix = QTableWidget()
        self.matrix.setStyleSheet(cell_styles + """
            QTableWidget { background: #d5d2ca; gridline-color: #b4b0a9; }
            QTableWidget QLineEdit:enabled, QTableWidget QSpinBox:enabled,
            QTableWidget QDoubleSpinBox:enabled, QTableWidget QComboBox:enabled {
                background-color: white; color: black;
            }
        """)
        self.matrix.setHorizontalHeader(_TestNameHeader(self.matrix))
        self.matrix.verticalHeader().setVisible(False)
        self.matrix.verticalHeader().setMinimumSectionSize(20)
        self.matrix.verticalHeader().setDefaultSectionSize(row_height)
        self.matrix.setSelectionMode(QAbstractItemView.SingleSelection)
        self.matrix.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.matrix.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.matrix.setContextMenuPolicy(Qt.CustomContextMenu)
        self.matrix.customContextMenuRequested.connect(self._show_test_menu)
        self.matrix.cellClicked.connect(self._matrix_cell_clicked)
        self.matrix.horizontalHeader().sectionClicked.connect(lambda section: self._select_test(section - 1))
        center.addWidget(self.matrix, 3)

        channel_title = QLabel("Collection Channels for Current Test")
        channel_title.setStyleSheet("font-weight: 700;")
        channel_title.setWordWrap(True)
        self.channel_title = channel_title
        center.addWidget(channel_title)
        self.channel_table = QTableWidget(6, 4)
        self.channel_table.setStyleSheet(cell_styles)
        self.channel_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.channel_table.verticalHeader().setVisible(False)
        self.channel_table.verticalHeader().setMinimumSectionSize(20)
        self.channel_table.verticalHeader().setDefaultSectionSize(row_height)
        header_height = max(26, self.channel_table.horizontalHeader().sizeHint().height())
        self.channel_table.horizontalHeader().setFixedHeight(header_height)
        self.channel_table.setFixedHeight(self.channel_table.rowCount() * row_height + header_height + 4)
        self.channel_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        center.addWidget(self.channel_table, 1)
        root.addLayout(center, 1)
        root.addWidget(self._right_panel())

    def _left_menu(self) -> QFrame:
        panel = QFrame()
        panel.setFixedWidth(132)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)
        self.add_test_button = ClassicButton("Add Test")
        self.add_test_button.clicked.connect(self._add_test)
        layout.addWidget(self.add_test_button)
        handlers = {
            "NEF Classifiers": self._nef_setup,
            "iDO Classifier": self._ido_setup,
            "NP Image\nTemplates": self._nanopoint_templates,
            "Fourier Filter\nTraining": self._fourier_training,
            "Care Areas": self._care_areas,
            "Light Training": self._light_training,
            "Segmentation": self._segmentation,
            "Sample Plan": self._sample_plan,
            "Sensitivity\nSetup": self.open_sensitivity_setup,
        }
        self.module_buttons = {}
        for label, handler in handlers.items():
            button = ClassicButton(label, arrow=True)
            button.clicked.connect(handler)
            layout.addWidget(button)
            self.module_buttons[label] = button
        layout.addStretch(1)
        end = ClassicButton("End")
        end.clicked.connect(self._finish)
        layout.addWidget(end)
        return panel

    def _sensitivity_menu(self):
        panel = QFrame()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 10, 6, 6)
        layout.setSpacing(12)
        self.sensitivity_buttons = {}
        for name, label in (
            ("grab", "Segmentation\nImage Grab"),
            ("setup", "Segmentation\nSetup"),
            ("sdi", "Single Die\nInspection"),
            ("sensitivity", "Sensitivity"),
        ):
            button = ClassicButton(label)
            button.setMinimumHeight(48)
            button.setCheckable(name != "sensitivity")
            button.clicked.connect(lambda checked=False, action=name: self._switch_sensitivity_editor(action))
            layout.addWidget(button)
            self.sensitivity_buttons[name] = button
        self.sensitivity_notice = QLabel("Choose Finish or Cancel before switching.")
        self.sensitivity_notice.setWordWrap(True)
        self.sensitivity_notice.hide()
        layout.addWidget(self.sensitivity_notice)
        layout.addStretch()
        end = ClassicButton("End")
        end.clicked.connect(lambda: self._switch_sensitivity_editor(None))
        layout.addWidget(end)
        return panel

    @property
    def sensitivity_menu_active(self):
        return self.test_menus.currentIndex() == 1

    def open_sensitivity_setup(self):
        """Enter the image workspace directly when the selected test is ready."""
        self.test_menus.setCurrentIndex(1)
        self._open_sensitivity_editor("setup")

    def _switch_sensitivity_editor(self, action):
        if action == "sensitivity":
            self._show_sensitivity_popup()
            return
        for name, button in self.sensitivity_buttons.items():
            button.setChecked(name == self._sensitivity_action)
        if self.sensitivity_editor is not None:
            if action == self._sensitivity_action:
                return
            if self._sensitivity_dirty():
                self.sensitivity_notice.show()
                return
            self.sensitivity_editor.reject()
        if action is None:
            self.close_sensitivity_menu()
        else:
            self._open_sensitivity_editor(action)

    def close_sensitivity_menu(self):
        if self.sensitivity_editor is not None:
            self.sensitivity_editor.reject()
        self.test_menus.setCurrentIndex(0)
        self.workflow_hint.setText(self.default_workflow_hint)
        self.module_buttons["Sensitivity\nSetup"].setFocus()

    def _right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("rightPanel")
        panel.setFixedWidth(220)
        panel.setStyleSheet("""
            QGroupBox { margin-top: 6px; padding-top: 9px; border: 1px solid #c6c2b7; }
            QGroupBox::title { subcontrol-origin: margin; left: 7px; padding: 0 4px; }
            QGroupBox::title:enabled { color: #174eac; }
        """)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(6)
        self.current_label = QLabel("Current Test:  Test 1")
        self.current_label.setAlignment(Qt.AlignCenter)
        self.current_label.setStyleSheet("font-weight: 700; font-size: 14px; padding: 5px;")
        layout.addWidget(self.current_label)
        selection = QGroupBox("Test Selection")
        selection_layout = QVBoxLayout(selection)
        self.test_filter = QComboBox()
        self.test_filter.addItems(["All Tests", "Defined Tests Only"])
        self.test_filter.currentIndexChanged.connect(self._rebuild_matrix)
        selection_layout.addWidget(self.test_filter)
        layout.addWidget(selection)

        self.retrain_group = QGroupBox("Retrain Test")
        retrain = QVBoxLayout(self.retrain_group)
        self.test_selection = QComboBox()
        self.test_selection.addItems(["Current Test", "All Tests"])
        retrain.addWidget(self.test_selection)
        self.do_not_retrain_valid = QCheckBox("Do not retrain valid tests")
        self.do_not_retrain_valid.setChecked(True)
        retrain.addWidget(self.do_not_retrain_valid)
        retrain.addSpacing(6)
        self.retrain_button = QPushButton("Retrain")
        self.retrain_button.setMinimumWidth(96)
        self.retrain_button.clicked.connect(self._retrain)
        retrain.addWidget(self.retrain_button, 0, Qt.AlignHCenter)
        layout.addWidget(self.retrain_group)
        self._refresh_retrain_access()

        self.stage_label = QLabel()
        self.stage_label.setWordWrap(True)
        layout.addWidget(self.stage_label)
        self.rotate_test_button = QPushButton("Rotate Wafer")
        self.rotate_test_button.clicked.connect(self.rotate_to_current_test)
        layout.addWidget(self.rotate_test_button)
        layout.addWidget(QLabel("Result Test"))
        self.result_test = QComboBox()
        self.result_test.currentIndexChanged.connect(self._select_test)
        layout.addWidget(self.result_test)
        layout.addSpacing(4)
        hint = QLabel(
            "Select a test heading. Use Edit to copy or paste a test or its sample plan. "
            "To delete a test, select No Test in its Mode cell."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        workflow = QLabel(
            "Blank wafer: select Test and set optics. Train Fourier if enabled, then Light. "
            "Care Areas and Sample Plan are optional. Review sensitivity and filters."
            if self.wafer_type == "Blank" else
            "Patterned wafer: select Random or Mixed and set optics. Train Fourier if enabled, then "
            "define Care Areas, train Light and review Segmentation, Sample Plan and Sensitivity."
        )
        workflow.setText(workflow.text() + "\nSelect End, then File > Save Inspection.")
        workflow.setWordWrap(True)
        self.workflow_hint = workflow
        self.default_workflow_hint = workflow.text()
        layout.addWidget(workflow)
        layout.addStretch(1)
        return panel

    def _ensure_display_test(self):
        if not self.tests:
            placeholder = default_test(1, self.wafer_type, self.wafer_orientation)
            placeholder["mode"] = "No Test"
            placeholder["status"] = "Undefined"
            self.tests.append(placeholder)
            self.original_names.append(None)

    def _sync_blank_dimensions(self):
        if self.wafer_type == "Blank":
            for test in self.tests:
                care = test.get("care_areas") or {}
                if not care.get("groups"):
                    care.update(coordinate_space="wafer", die_size_um=list(self.die_size_um))
                    test["care_areas"] = care

    def _rebuild_matrix(self):
        # Removed or replaced tests must not leave a writable draft behind.
        live = {id(test) for test in self.tests}
        for key, popup in list(self._sensitivity_popups.items()):
            if key not in live:
                popup.reject()
        self._sync_blank_dimensions()
        self.add_test_button.setEnabled(self._can_add_test())
        self.add_test_button.setToolTip(f"Maximum tests per recipe: {self.maximum_tests}")
        self._loading = True
        visible_indexes = [
            index
            for index, test in enumerate(self.tests)
            if self.test_filter.currentIndex() == 0 or test.get("mode") != "No Test"
        ]
        self.visible_indexes = visible_indexes
        self.matrix.clear()
        self.matrix.setRowCount(len(self.PARAMETER_ROWS))
        self.matrix.setColumnCount(len(visible_indexes) + 1)
        header_labels = [""] + [f"Test {index + 1}" for index in visible_indexes]
        self.matrix.setHorizontalHeaderLabels(header_labels)
        self.matrix.setColumnWidth(0, 205)
        active_section = None
        for row, (label, key, kind) in enumerate(self.PARAMETER_ROWS):
            if kind == "section":
                active_section = key
                marker = "-" if self.section_expanded.get(key, False) else "+"
                display_label = f"[{marker}]  {label}"
            else:
                display_label = label
            parameter = QTableWidgetItem(display_label)
            parameter.setFlags(parameter.flags() & ~Qt.ItemIsEditable)
            parameter.setBackground(QColor("#d5d2ca"))
            self.matrix.setItem(row, 0, parameter)
            if kind == "section":
                button = QPushButton(display_label)
                button.setAutoDefault(False)
                button.setStyleSheet(
                    "QPushButton { text-align: left; padding-left: 3px; background: #d5d2ca; border: none; }"
                    "QPushButton:hover, QPushButton:focus { background: #e8e6df; }"
                )
                button.clicked.connect(lambda checked=False, r=row: self._matrix_cell_clicked(r, 0))
                self.matrix.setCellWidget(row, 0, button)
            for visible_column, test_index in enumerate(visible_indexes, start=1):
                widget = self._parameter_widget(test_index, key, kind)
                if (self.tests[test_index].get("mode") == "No Test" and key != "mode"
                        or kind in ("section", "test_info", "storage", "feature_version")):
                    widget.setEnabled(False)
                item = QTableWidgetItem()
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable if widget.isEnabled() else Qt.NoItemFlags)
                self.matrix.setItem(row, visible_column, item)
                self.matrix.setCellWidget(row, visible_column, widget)
                # Embedded Qt editors consume clicks before QTableWidget.cellClicked.
                if widget.isEnabled():
                    for child in [widget, *widget.findChildren(QWidget)]:
                        child.setProperty("testCell", (row, visible_column))
                        child.installEventFilter(self)
            self.matrix.setRowHidden(
                row,
                kind != "section"
                and active_section is not None
                and not self.section_expanded.get(active_section, False),
            )
        self.matrix.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        for column in range(1, self.matrix.columnCount()):
            self.matrix.horizontalHeader().setSectionResizeMode(column, QHeaderView.Interactive)
            self.matrix.setColumnWidth(column, 172)
        if self.current_test not in visible_indexes:
            self.current_test = visible_indexes[0] if visible_indexes else 0
        self._loading = False
        self._refresh_current_test()

    def keyPressEvent(self, event):
        # Editors process Return before it propagates to the dialog's default button.
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.pages.currentWidget() is self.summary_page:
            if not isinstance(self.focusWidget(), QPushButton):
                event.accept()
                return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton
                and watched.property("nefTestIndex") is not None and watched.isEnabled()):
            self._select_single_nef(watched.property("nefTestIndex"))
            return True
        if event.type() == QEvent.MouseButtonPress or (
            event.type() == QEvent.FocusIn and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        ):
            cell = watched.property("testCell")
            if cell and watched.isEnabled() and not self._loading:
                self._select_cell(*cell)
        return super().eventFilter(watched, event)

    def _select_cell(self, row, column):
        editor = self.matrix.cellWidget(row, column)
        if editor is None or not editor.isEnabled():
            return False
        if self.current_test != self.visible_indexes[column - 1]:
            self._select_test(column - 1)
        self.matrix.setCurrentCell(row, column)
        return True

    def _matrix_cell_clicked(self, row: int, column: int):
        if column == 0 and 0 <= row < len(self.PARAMETER_ROWS):
            label, key, kind = self.PARAMETER_ROWS[row]
            if kind == "section":
                expanded = not self.section_expanded[key]
                self.section_expanded[key] = expanded
                text = f"[{'-' if expanded else '+'}]  {label}"
                self.matrix.cellWidget(row, 0).setText(text)
                self.matrix.item(row, 0).setText(text)
                for child in range(row + 1, len(self.PARAMETER_ROWS)):
                    if self.PARAMETER_ROWS[child][2] == "section":
                        break
                    self.matrix.setRowHidden(child, not expanded)
                return
        if column > 0:
            self._select_cell(row, column)

    def _summary_text(self, test, key, kind):
        if kind == "storage":
            return "Enabled" if test.get(key) else "Disabled"
        if key in self.SECTION_FLAGS:
            return "☑" if test.get(self.SECTION_FLAGS[key]) else "☐"
        return ""

    def _parameter_widget(self, test_index: int, key: str, kind: str) -> QWidget:
        test = self.tests[test_index]
        if test["mode"] == "No Test" and kind != "mode":
            return QLabel("")
        optics = test["inspection_optics"]
        source = test if key in test else optics
        value = source.get(key)
        if kind in ("section", "storage"):
            label = QLabel(self._summary_text(test, key, kind))
            label.setStyleSheet("color: #333; font-size: 16px;" if kind == "section" else "color: #333;")
            label.setAlignment(Qt.AlignCenter)
            return label
        if kind == "test_info":
            label = QLabel(self._test_info_value(test, key))
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet("background: #eceae4; color: #333;")
            return label
        if kind == "feature_version":
            label = QLabel(str(value))
            label.setStyleSheet("background: #eceae4; color: #333; padding-left: 3px;")
            return label
        if kind == "optics_name":
            combo = QComboBox()
            combo.addItems(["", *sorted(self.optics_files, key=str.casefold)])
            combo.setPlaceholderText(f"{value} (unavailable)")
            combo.setCurrentIndex(combo.findText(str(value)))
            combo.currentTextChanged.connect(lambda name: self._load_test_optics(test_index, name))
            return combo
        if kind in {"nef_classifier", "ido_classifier", "dbb_classifier"}:
            wrapper = QWidget()
            row = QHBoxLayout(wrapper)
            row.setContentsMargins(2, 1, 2, 1)
            value_label = QLineEdit(self._classifier_label(test, kind))
            value_label.setReadOnly(True)
            browse = QPushButton("...")
            browse.setFixedWidth(30)
            if kind == "nef_classifier":
                browse.setText("▼")
                browse.setFixedWidth(21)
                browse.setToolTip("Select ST-NEF Classifier")
                wrapper.setProperty("nefTestIndex", test_index)
                value_label.setProperty("nefTestIndex", test_index)
                value_label.setToolTip("Double-click for ST-NEF. Right-click for Advanced setup.")
                browse.clicked.connect(lambda checked=False, index=test_index: self._select_single_nef(index))
                for child in (wrapper, value_label, browse):
                    child.setContextMenuPolicy(Qt.CustomContextMenu)
                    child.customContextMenuRequested.connect(
                        lambda pos, widget=child: self._nef_menu(test_index, widget.mapToGlobal(pos))
                    )
            elif kind == "ido_classifier":
                browse.clicked.connect(lambda checked=False, index=test_index: self._select_ido(index))
            else:
                browse.clicked.connect(lambda checked=False, index=test_index: self._select_dbb(index))
            row.addWidget(value_label, 1)
            row.addWidget(browse)
            return wrapper
        if kind in {"nef_view", "ido_view"}:
            button = QPushButton("View Tree..." if kind == "nef_view" else
                                 "View" if self._classifier_available(test, kind) else "Not Available")
            button.setEnabled(self._classifier_available(test, kind))
            if kind == "nef_view":
                button.clicked.connect(lambda checked=False, index=test_index: self._view_nef(index))
            else:
                button.clicked.connect(lambda checked=False, index=test_index: self._view_ido(index))
            return button
        if kind in {"mode", "orientation", "scan", "focus_mode", "pixel", "sample_rate", "speed", "incident", "angle"}:
            combo = QComboBox()
            values = {
                "mode": (["Test", "Random", "No Test"] if self.wafer_type == "Blank" else [*DESIGN_MODES, "No Test"]),
                "orientation": ORIENTATIONS,
                "scan": ["OFF", "ON"],
                "focus_mode": ["Median Die", "Center Die", "Active Die"],
                "pixel": SCAN_LINES,
                "sample_rate": INSPECTION_SAMPLE_RATES,
                "speed": ["High Throughput Mode", "High Sensitivity Mode", "High Sensitivity 4 Mode"],
                "incident": ["P-POL", "S-POL", "C-POL"],
                "angle": ["Oblique", "Normal"],
            }[kind]
            combo.addItems(values)
            if kind in ("pixel", "mode", "sample_rate"):
                # Keep unsupported saved settings visible until the operator replaces them.
                combo.setPlaceholderText(f"{value} (unsupported)")
                if kind == "pixel":
                    combo.setToolTip(scan_description(optics))
                elif kind == "sample_rate":
                    combo.setItemData(combo.findText(NORMAL_SAMPLE_RATE), "Normal", Qt.ToolTipRole)
                combo.setCurrentIndex(combo.findText(str(value)))
            else:
                combo.setCurrentText(str(value))
            if kind == "orientation":
                combo.currentTextChanged.connect(
                    lambda text, index=test_index, widget=combo: self._change_orientation(index, text, widget)
                )
            elif kind == "mode":
                combo.setItemData(combo.findText("Random"), "Compare each die to its two adjacent die.", Qt.ToolTipRole)
                if self.wafer_type == "Blank":
                    combo.setItemData(combo.findText("Test"), "Bare or blank wafer inspection.", Qt.ToolTipRole)
                combo.currentTextChanged.connect(
                    lambda text, index=test_index, widget=combo: self._change_mode(index, text, widget)
                )
            else:
                combo.currentTextChanged.connect(lambda text, index=test_index, field=key: self._set_value(index, field, text))
            return combo
        if kind == "text":
            edit = QLineEdit(str(value or ""))
            edit.editingFinished.connect(lambda index=test_index, field=key, widget=edit: self._set_value(index, field, widget.text()))
            return edit
        if kind == "check":
            wrapper = QWidget()
            wrapper.setStyleSheet("background-color: white;")
            row = QHBoxLayout(wrapper)
            row.setContentsMargins(0, 0, 0, 0)
            box = QCheckBox()
            box.setChecked(bool(value))
            if key == "run_single_die":
                box.setAccessibleName(f"Test {test_index + 1} Run Single Die Inspection")
                wrapper.setToolTip("Run SDI for this test. Clearing the box keeps the measurements and settings.")
            if key == "run_nef" and not any(c["enabled"] for c in test["nef"]["classifiers"]) and not value:
                box.setEnabled(False)
                wrapper.setToolTip("Attach and enable a classifier first.")
            if key == "save_feature_vectors" and (test.get("run_ido") or test.get("run_unsupervised_grouping")):
                box.setEnabled(False)
                wrapper.setToolTip("Required by iDO or Unsupervised Grouping.")
            box.toggled.connect(lambda checked, index=test_index, field=key: self._set_value(index, field, checked))
            row.addStretch(1)
            row.addWidget(box)
            row.addStretch(1)
            return wrapper
        if kind == "focus":
            spin = QDoubleSpinBox()
            spin.setDecimals(3)
            spin.setRange(-50.0, 50.0)
            spin.setSingleStep(0.125)
            spin.setSuffix(" µm")
            spin.setValue(float(value or 0.0))
            spin.valueChanged.connect(lambda number, index=test_index, field=key: self._set_value(index, field, number))
            return spin
        if kind == "coverage":
            combo = QComboBox()
            combo.setStyleSheet("QComboBox { combobox-popup: 0; }")
            combo.setAccessibleName(f"Test {test_index + 1} Coverage %")
            for percent in COVERAGE_CHOICES:
                combo.addItem(str(percent), percent)
            combo.setItemData(combo.findText("12"), "12.5% (one swath in eight)", Qt.ToolTipRole)
            combo.setContextMenuPolicy(Qt.ActionsContextMenu)
            for basis in COVERAGE_BASES:
                action = QAction(basis, combo)
                action.setCheckable(True)
                action.triggered.connect(
                    lambda checked, name=basis: self._set_coverage_basis(test_index, name, combo)
                )
                combo.addAction(action)
            self._sync_coverage(combo, test)
            combo.currentIndexChanged.connect(
                lambda i: self._set_value(test_index, "coverage", combo.itemData(i)) if i >= 0 else None
            )
            return combo
        if kind == "group_count":
            spin = QSpinBox()
            spin.setRange(2, 32)
            spin.setValue(int(value or 8))
            spin.setEnabled(bool(test.get("run_unsupervised_grouping")))
            spin.valueChanged.connect(lambda number, index=test_index, field=key: self._set_value(index, field, number))
            return spin
        if kind == "laser":
            spin = QDoubleSpinBox()
            spin.setDecimals(6)
            spin.setRange(0.0, 10.0)
            spin.setValue(float(value or 0.0))
            spin.valueChanged.connect(lambda number, index=test_index, field=key: self._set_value(index, field, number))
            return spin
        return QLabel(str(value or ""))

    @staticmethod
    def _sync_coverage(combo, test):
        plan = test.get("sample_plan") or {}
        basis = plan.get("coverage_basis", "Die Based")
        percent = coverage_setting(plan.get("coverage", test.get("coverage", 100)))
        blocked = combo.blockSignals(True)
        combo.setPlaceholderText(f"{percent:g} (legacy)")
        combo.setCurrentIndex(combo.findText(f"{percent:g}"))
        combo.blockSignals(blocked)
        for action in combo.actions():
            action.setChecked(action.text() == basis)
        rows = coverage_fraction(percent).denominator
        unit = "reticle" if basis == "Reticle Based" else "die"
        tip = f"{basis}. Right-click to change the coverage basis."
        if rows > 1:
            tip += f"\nAllow {rows} {unit} rows for a complete cycle."
        combo.setToolTip(tip)

    def _set_coverage_basis(self, index, basis, combo):
        test = self.tests[index]
        plan = test["sample_plan"]
        if plan.get("coverage_basis", "Die Based") != basis:
            plan["coverage_basis"] = basis
            self._mark_incomplete(index)
        self._sync_coverage(combo, test)

    def _test_info_value(self, test: dict, key: str) -> str:
        rectangles, excluded = care_rectangles(test)
        if self.wafer_type == "Blank":
            area = wafer_coverage(rectangles, excluded)
            normalized_area = area / (pi / 4)
        else:
            area = normalized_area = die_coverage(rectangles, excluded)
        die_width, die_height = self.die_size_um
        test_map = self.orientation_maps.get(test.get("orientation")) or {}
        die_width = float(test_map.get("die_pitch_width") or die_width)
        die_height = float(test_map.get("die_pitch_height") or die_height)
        area_cm2 = area * die_width * die_height / 100_000_000.0
        sample_plan = test.get("sample_plan") or {}
        selected = sample_plan.get("selected_die") or sample_plan.get("selected_dies") or []
        die_count = int(sample_plan.get("selected_count", len(selected)))
        if self.wafer_type == "Blank":
            die_count = 0
        estimated_seconds = 0
        if test.get("status") == "Valid":
            coverage = float(coverage_fraction(sample_plan.get("coverage", test.get("coverage", 100))))
            estimated_seconds = max(0, round(area_cm2 * max(1, die_count) * coverage * 3.0))
        values = {
            "care_area_count": str(len(rectangles)),
            "care_area_cm2": f"{area_cm2:.4f}",
            "die_count": str(die_count),
            "estimated_time": f"{estimated_seconds // 60:02d}:{estimated_seconds % 60:02d}",
            "care_area_percent": f"{min(100.0, normalized_area * 100.0):.2f}",
        }
        return values.get(key, "-")

    @staticmethod
    def _classifier_label(test: dict, kind: str) -> str:
        if kind == "nef_classifier":
            classifiers = normalize_nef_state(test.get("nef"))["classifiers"]
            if len(classifiers) > 1 or (classifiers and not classifiers[0]["st_nef"]):
                return "<<multiple>>"
            if not classifiers:
                return ""
            path = Path(classifiers[0]["path"])
            if path.suffix.lower() == ".ngcls" and classifiers[0]["name"] == path.stem:
                return path.name
            return classifiers[0]["name"]
        key = "ido_classifier" if kind == "ido_classifier" else "dbb_classifier"
        classifier = test.get(key) or {}
        return str(classifier.get("name") or "none")

    @staticmethod
    def _classifier_available(test: dict, kind: str) -> bool:
        if kind == "nef_view":
            return bool(normalize_nef_state(test.get("nef"))["classifiers"])
        return bool(test.get("ido_classifier"))

    def _nef_menu(self, index, position):
        self.current_test = index
        self._refresh_current_test()
        menu = QMenu(self)
        single = menu.addAction("ST-NEF Classifier...")
        setup = menu.addAction("Advanced...")
        choice = menu.exec(position) if hasattr(menu, "exec") else menu.exec_(position)
        if choice == single:
            self._select_single_nef(index)
        elif choice == setup:
            self._view_nef(index)

    def _select_single_nef(self, index: int):
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Please select a Classifier for ST-NEF",
            "",
            "ST-NEF Classifier Files (*.NGCls *.nef *.json *.xml);;All Files (*)",
        )
        if not path:
            return
        state = normalize_nef_state(self.tests[index].get("nef"))
        state.update(setup_name="", keep_nuisance_defects=False,
                     classifiers=[classifier_from_path(path, "ST-NEF")])
        self.current_test = index
        self.tests[index]["nef"] = state
        self.tests[index]["run_nef"] = True
        self.tests[index]["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _select_ido(self, index: int):
        self.current_test = index
        self._refresh_current_test()
        self._ido_setup()

    def _select_dbb(self, index: int):
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Please select a DBB Classifier",
            "",
            "DBB Classifier Files (*.dbb *.json *.xml);;All Files (*)",
        )
        if not path:
            return
        self.tests[index]["dbb_classifier"] = {
            "name": Path(path).stem,
            "path": path,
        }
        self.tests[index]["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _view_nef(self, index: int):
        self.current_test = index
        self._refresh_current_test()
        self._nef_setup()

    def _view_ido(self, index: int):
        self.current_test = index
        self._refresh_current_test()
        dialog = QDialog(self)
        dialog.setWindowTitle("View iDO Classifier")
        dialog.resize(640, 460)
        layout = QVBoxLayout(dialog)
        tree = QTreeWidget()
        tree.setHeaderLabels(["Classifier Tree", "Value"])
        populate_classifier_tree(tree, self.tests[index]["ido_classifier"])
        tree.resizeColumnToContents(0)
        layout.addWidget(tree)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()

    def _load_test_optics(self, index, name):
        if self._loading:
            return
        if not name:
            self._set_value(index, "optics_name", "")
            return
        profile = self.optics_files[name]
        try:
            fields, channels = _inspection_profile_values(profile)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            QMessageBox.warning(self, "Optics Name", f"Cannot load {name}. {exc}")
            self._rebuild_matrix()
            return
        self.current_test = index
        for field, value in fields.items():
            self._set_value(index, field, value)
        for i, settings in enumerate(channels):
            for key, value in settings.items():
                self._set_channel(i, key, value)
        self._set_value(index, "optics_name", name)
        self._rebuild_matrix()

    def _set_value(self, index: int, key: str, value):
        if self._loading or self.tests[index].get("mode") == "No Test":
            return
        target = self.tests[index] if key in self.tests[index] else self.tests[index]["inspection_optics"]
        if target.get(key) == value:
            return
        target[key] = value
        if key == "focus_offset" and "focus_offset" in self.tests[index]["inspection_optics"]:
            self.tests[index]["inspection_optics"]["focus_offset"] = value
        if key == "coverage":
            self.tests[index].setdefault("sample_plan", {})["coverage"] = value
            if index in self.visible_indexes:
                row = next(i for i, (_, field, _) in enumerate(self.PARAMETER_ROWS) if field == key)
                combo = self.matrix.cellWidget(row, self.visible_indexes.index(index) + 1)
                self._sync_coverage(combo, self.tests[index])
        if key in {"run_ido", "run_unsupervised_grouping"} and value:
            self.tests[index]["save_feature_vectors"] = True
        elif (
            key == "save_feature_vectors"
            and not value
            and (
                self.tests[index].get("run_ido")
                or self.tests[index].get("run_unsupervised_grouping")
            )
        ):
            self.tests[index]["save_feature_vectors"] = True
        if key in {"pixel_size", "incidence_angle"}:
            pixel_size = self.tests[index]["inspection_optics"].get("pixel_size", DEFAULT_SCAN_LINE)
            incidence_angle = self.tests[index]["inspection_optics"].get(
                "incidence_angle",
                "Oblique",
            )
            for channel_index, channel in enumerate(self.tests[index]["channels"]):
                if incidence_angle != "Normal" and channel["imaging_mode"] == "EdgeField":
                    channel["imaging_mode"] = "DarkField"
                if channel.get("iris") not in iris_options(
                    pixel_size,
                    channel_index,
                    incidence_angle,
                ):
                    channel["iris"] = "OPEN"
            if incidence_angle != "Normal":
                self.tests[index]["fourier"]["enforce_specular_block"] = False
            self._invalidate_nanopoint(index, all_data=key == "pixel_size")
            self._invalidate_np_image_care_areas(index)
        elif key in {
            "optics_name",
            "sample_rate",
            "incident_polarization",
            "speed",
            "laser_power_density",
            "focus_offset", "cell_size", "cell_pitch_x", "cell_pitch_y",
        }:
            self._invalidate_nanopoint(index, all_data=False)
            self._invalidate_np_image_care_areas(index)
        if optics_change_invalidates_fourier(key, self.tests[index]):
            self._invalidate_optics_training(index)
        if key == "focus_mode":
            self.tests[index]["light_trained"] = False
            state = normalized_light_training_state(
                self.tests[index].get("light_training")
            )
            if value != "Active Die":
                state["active_regions_enabled"] = False
            state["trained"] = False
            self.tests[index]["light_training"] = state
        self._mark_incomplete(index)
        if key == "run_single_die" and index == self.current_test:
            self._show_sdi_hint()
        if key in {"pixel_size", "incidence_angle"}:
            if index == self.current_test:
                self._populate_channels()
            if index in self.visible_indexes:
                row = next(i for i, (_, field, _) in enumerate(self.PARAMETER_ROWS) if field == "pixel_size")
                combo = self.matrix.cellWidget(row, self.visible_indexes.index(index) + 1)
                if combo is not None:
                    combo.setToolTip(scan_description(target))
        if index in self.visible_indexes:
            column = self.visible_indexes.index(index) + 1
            for row, (_, field, kind) in enumerate(self.PARAMETER_ROWS):
                if ((kind == "section" and self.SECTION_FLAGS.get(field) == key)
                        or (kind == "storage" and field == key)):
                    self.matrix.cellWidget(row, column).setText(self._summary_text(self.tests[index], field, kind))
        if key == "name":
            if index in self.visible_indexes:
                self.result_test.setItemText(self.visible_indexes.index(index), value)
            if self.current_test == index:
                self.current_label.setToolTip(value)
        elif key in {"run_ido", "run_unsupervised_grouping", "save_feature_vectors"}:
            self._rebuild_matrix()

    def _mark_incomplete(self, index):
        self.tests[index]["status"] = "Incomplete"
        self.changed = True
        if self.sensitivity_menu_active and index == self.current_test and self.sensitivity_editor is None:
            self._refresh_sensitivity_buttons()
        if index in self.visible_indexes:
            row = next(i for i, (_, field, _) in enumerate(self.PARAMETER_ROWS) if field == "estimated_time")
            self.matrix.cellWidget(row, self.visible_indexes.index(index) + 1).setText("00:00")

    def _change_mode(self, index: int, mode: str, combo: QComboBox):
        if self._loading or mode == self.tests[index].get("mode"):
            return
        if self.tests[index]["mode"] == "No Test" and not self._check_test_limit():
            combo.blockSignals(True)
            combo.setCurrentText("No Test")
            combo.blockSignals(False)
            return
        if mode == "No Test" and self.tests[index].get("mode") != "No Test":
            answer = QMessageBox.question(
                self,
                "Delete Test",
                "Changing Mode to No Test permanently deletes this test setup. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                combo.blockSignals(True)
                combo.setCurrentIndex(combo.findText(self.tests[index]["mode"]))
                combo.blockSignals(False)
                return
        if mode in DESIGN_MODES and self.tests[index]["mode"] in DESIGN_MODES:
            # Switching between patterned modes keeps the test and its care areas.
            replacement = self.tests[index]
            replacement.update(mode=mode, status="Incomplete")
        elif mode == "No Test":
            self.original_names[index] = None
            replacement = default_test(index + 1, self.wafer_type, self.wafer_orientation)
            replacement.update(mode="No Test", status="Undefined")
        else:
            replacement = self._new_test(index)
            replacement["mode"] = mode
        self.tests[index] = replacement
        self.changed = True
        self._rebuild_matrix()

    def _change_orientation(self, index: int, orientation: str, combo: QComboBox):
        previous = self.tests[index].get("orientation", self.wafer_orientation)
        if self._loading or orientation == previous:
            return
        dialog = ChangeTestOrientationDialog(previous, orientation, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or (dialog.rotate_wafer and not self._rotate_to(orientation)):
            blocked = combo.blockSignals(True)
            combo.setCurrentText(previous)
            combo.blockSignals(blocked)
            return
        test = self.tests[index]
        test["orientation"] = orientation
        self._invalidate_light(test)
        self._invalidate_fourier(index, preserve_channels=True)
        self._invalidate_nanopoint(index, all_data=True)
        self._invalidate_np_image_care_areas(index, delete=True)
        test["rotate_wafer"] = dialog.rotate_wafer
        test["status"] = "Incomplete"
        test["validation_errors"] = validate_test(test, maximum_classifiers=self.maximum_classifiers)
        self.changed = True
        self.current_test = index
        self._refresh_current_test()

    def _rotate_to(self, orientation):
        if self.stage_orientation == orientation:
            return True
        if self.rotate_stage is not None and self.rotate_stage(orientation) is False:
            return False
        self.stage_orientation = orientation
        self.stage_rotation_performed = True
        self._refresh_external_wafer_context()
        return True

    def rotate_to_current_test(self):
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            return
        if self._rotate_to(test["orientation"]):
            self._refresh_module_buttons()

    def _orientation_matches(self, index):
        return self.tests[index]["orientation"] == self.stage_orientation

    def _require_test_orientation(self, title, index):
        if self._orientation_matches(index):
            return True
        test = self.tests[index]
        message = (
            f"{test['name']} requires {test['orientation']}. The wafer is at {self.stage_orientation}. "
            "Select this test and click Rotate Wafer before continuing."
        )
        if title in ("Light Training", "Retrain"):
            self.workflow_hint.setText(message)
        else:
            QMessageBox.warning(self, title, message)
        return False

    def _select_test(self, visible_index: int):
        if not getattr(self, "visible_indexes", None):
            return
        if not 0 <= visible_index < len(self.visible_indexes):
            return
        self.matrix.clearSelection()
        self.current_test = self.visible_indexes[visible_index]
        self._refresh_current_test()

    def _refresh_current_test(self):
        test = self.tests[self.current_test]
        self.workflow_hint.setText(self.default_workflow_hint)
        self.current_label.setText(f"Current Test:  Test {self.current_test + 1}" if self.visible_indexes else "Current Test:  None")
        self.current_label.setToolTip(test.get("name", "") if self.visible_indexes else "")
        self.channel_table.setEnabled(test.get("mode") != "No Test")
        self.result_test.blockSignals(True)
        self.result_test.clear()
        self.result_test.addItems([self.tests[i].get("name", f"Test {i+1}") for i in self.visible_indexes])
        self.result_test.setCurrentIndex(self.visible_indexes.index(self.current_test) if self.current_test in self.visible_indexes else -1)
        self.result_test.blockSignals(False)
        self._apply_selected_test_color()
        self._populate_channels()
        self._refresh_module_buttons()
        if self.on_edit_state_changed:
            self.on_edit_state_changed()

    def _apply_selected_test_color(self):
        selected_section = -1
        if self.current_test in self.visible_indexes:
            selected_section = self.visible_indexes.index(self.current_test) + 1
        header = self.matrix.horizontalHeader()
        if hasattr(header, "set_selected_section"):
            header.set_selected_section(selected_section)

    def _refresh_module_buttons(self):
        if not hasattr(self, "module_buttons") or not self.tests:
            return
        test = self.tests[self.current_test]
        test_defined = test.get("mode") != "No Test"
        for button in self.module_buttons.values():
            button.setEnabled(test_defined)
        if self.sensitivity_menu_active:
            self._refresh_sensitivity_buttons()
        if isinstance(self.sensitivity_editor, SingleDieInspectionDialog):
            self.sensitivity_editor.update_capture_access(self._sdi_issue(test))
        elif isinstance(self.sensitivity_editor, SegmentationImageGrabDialog):
            self.sensitivity_editor.update_capture_access(
                self._segmentation_issue(test) or self._segmentation_stage_issue()
            )
        mismatch = test_defined and not self._orientation_matches(self.current_test)
        self.stage_label.setText(
            f"Wafer: {self.stage_orientation}" + (f"\nTest: {test['orientation']}" if mismatch else "")
        )
        self.rotate_test_button.setVisible(mismatch)
        self.rotate_test_button.setToolTip(f"Rotate wafer to {test['orientation']}")
        for label in ("Fourier Filter\nTraining", "Light Training"):
            button = self.module_buttons[label]
            blocked = mismatch and (self.wafer_loaded or label == "Light Training")
            button.setEnabled(test_defined and not blocked)
            button.setToolTip("Rotate the wafer to the Test Orientation first." if blocked else "")
        care_issue = self._care_area_issue()
        self.module_buttons["Care Areas"].setEnabled(not care_issue)
        self.module_buttons["Care Areas"].setToolTip(care_issue)
        nanopoint_ready = self._nanopoint_ready(test)
        nanopoint_button = self.module_buttons["NP Image\nTemplates"]
        nanopoint_button.setToolTip(
            "" if nanopoint_ready else "Define the test, load and align a patterned wafer, define Premap, and complete Light Training first."
        )

    def _populate_channels(self):
        self._loading = True
        labels = ["Enabled", "Polarization", "Light Level", "IRIS", "Imaging Mode", "Use Fourier Filter"]
        test = self.tests[self.current_test]
        optics = test["inspection_optics"]
        self.channel_table.setRowCount(0)
        self.channel_table.clear()
        self.channel_table.setHorizontalHeaderLabels([""] + [channel["name"] for channel in test["channels"]])
        if test["mode"] == "No Test":
            self.channel_title.setText("Collection Channels")
            self.channel_title.setToolTip("")
            self._loading = False
            return
        self.channel_table.setRowCount(len(labels))
        description = scan_description(optics)
        self.channel_title.setText("Collection Channels for Current Test    |    " + description.splitlines()[0])
        self.channel_title.setToolTip(description)
        for row, label in enumerate(labels):
            item = QTableWidgetItem(label)
            item.setBackground(QColor("#d5d2ca"))
            self.channel_table.setItem(row, 0, item)
        for column, channel in enumerate(test["channels"], start=1):
            self.channel_table.setCellWidget(0, column, self._channel_check(column - 1, "enabled", channel["enabled"]))
            self.channel_table.setCellWidget(1, column, self._channel_combo(column - 1, "polarization", ["None", "P-POL", "S-POL", "C-POL"], channel["polarization"]))
            light = light_level_editor(channel["light_level"])
            light.valueChanged.connect(lambda _, idx=column - 1, editor=light: self._set_channel(idx, "light_level", editor.value()))
            self.channel_table.setCellWidget(2, column, light)
            pixel = optics.get("pixel_size", DEFAULT_SCAN_LINE)
            angle = optics.get("incidence_angle", "Oblique")
            self.channel_table.setCellWidget(
                3,
                column,
                self._channel_combo(
                    column - 1,
                    "iris",
                    iris_options(pixel, column - 1, angle),
                    channel["iris"],
                ),
            )
            modes = _imaging_modes(column - 1, optics["incidence_angle"])
            self.channel_table.setCellWidget(4, column, self._channel_combo(
                column - 1, "imaging_mode", modes, channel["imaging_mode"]
            ))
            fourier = self._channel_check(column - 1, "use_fourier_filter", channel["use_fourier_filter"])
            self.channel_table.setCellWidget(5, column, fourier)
        self._refresh_fourier_controls()
        self._loading = False

    def _refresh_fourier_controls(self):
        test = self.tests[self.current_test]
        available, errors = _fourier_availability(test)
        for column, channel in enumerate(test["channels"], 1):
            box = self.channel_table.cellWidget(5, column)
            if box is None:
                continue
            blocked = box.blockSignals(True)
            box.setChecked(bool(channel["use_fourier_filter"]))
            box.blockSignals(blocked)
            box.setEnabled(column in available)
            if skip_fourier_training(test["fourier"]):
                box.setToolTip("Naturally filtered array. Use Advanced in Fourier Filter Training to force training.")
            elif column in available:
                box.setToolTip("Use the trained Fourier Filter for this channel.")
            elif errors:
                box.setToolTip("Complete Fourier Filter Training before enabling this channel.")
            else:
                box.setToolTip(f"Include channel {column} in a training box and retrain the Fourier Filter.")

    def _channel_check(self, channel_index: int, key: str, value: bool) -> QCheckBox:
        box = QCheckBox()
        box.setChecked(bool(value))
        box.toggled.connect(lambda checked, idx=channel_index, field=key: self._set_channel(idx, field, checked))
        return box

    def _channel_combo(self, channel_index: int, key: str, values: list[str], value: str) -> QComboBox:
        combo = QComboBox()
        if key == "iris":
            set_iris_choices(combo, values, value)
        else:
            combo.addItems(values)
            combo.setPlaceholderText(f"{value} (unsupported)")
            combo.setCurrentIndex(combo.findText(value))
        combo.currentTextChanged.connect(lambda text, idx=channel_index, field=key: self._set_channel(idx, field, text))
        return combo

    def _set_channel(self, channel_index: int, key: str, value):
        if self._loading or self.tests[self.current_test].get("mode") == "No Test":
            return
        channel = self.tests[self.current_test]["channels"][channel_index]
        previous = channel.get(key)
        if previous == value:
            return
        if key == "light_level":
            training = self.tests[self.current_test]["light_training"]
            if channel_index < len(training.get("channels", [])):
                training["channels"][channel_index]["light_level"] = value
        if key == "use_fourier_filter":
            available, _ = _fourier_availability(self.tests[self.current_test])
            if channel_index + 1 not in available:
                self._refresh_fourier_controls()
                return
            self._invalidate_light(self.tests[self.current_test])
            self._refresh_module_buttons()
        channel[key] = value
        if optics_change_invalidates_fourier(key, self.tests[self.current_test]):
            self._invalidate_optics_training(self.current_test)
            if key == "iris":
                self.workflow_hint.setText(IRIS_RETRAIN)
        if key in {"iris", "imaging_mode", "polarization"} and value != previous:
            self._invalidate_nanopoint(self.current_test, all_data=False)
            self._invalidate_np_image_care_areas(self.current_test)
        self._mark_incomplete(self.current_test)

    def _nef_setup(self):
        test = self.tests[self.current_test]
        dialog = NuisanceFilterSetupDialog(test.get("nef"), self, maximum_classifiers=self.maximum_classifiers)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        if dialog.result_state == test.get("nef"):
            return
        if dialog.result_state["classifiers"] != test["nef"]["classifiers"]:
            test["run_nef"] = any(c["enabled"] for c in dialog.result_state["classifiers"])
        test["nef"] = dialog.result_state
        test["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _ido_setup(self):
        test = self.tests[self.current_test]
        dialog = IdoClassifierDialog(
            test.get("ido_classifier"),
            test.get("orientation", ""),
            test.get("feature_vector_version", "3.0A"),
            self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_classifier is None:
            return
        test["ido_classifier"] = deepcopy(dialog.result_classifier)
        test["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _nanopoint_ready(self, test):
        return (test.get("mode") != "No Test" and self.wafer_type != "Blank"
                and self.wafer_loaded and self.wafer_aligned and self.stage_ready
                and self.wafer_geometry_defined and bool(test.get("light_trained")))

    def _nanopoint_templates(self):
        if self.pages.currentWidget() is not self.summary_page:
            return
        self._refresh_external_wafer_context()
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            QMessageBox.warning(
                self,
                "NanoPoint Image Templates",
                "Define the current test before creating templates.",
            )
            return
        if not self._nanopoint_ready(test):
            QMessageBox.warning(
                self,
                "NanoPoint Image Templates",
                "Load and align a patterned wafer, define Premap, and complete Light Level Training before setting up NanoPoint templates.",
            )
            return
        groups = (test.get("care_areas") or {}).get("groups") or []
        if any(g.get("kind") == NP_DESIGN for g in groups):
            QMessageBox.warning(self, "NP Image Templates", "NP Design and NP Image Care Areas cannot coexist in one test.")
            return
        care_names = [
            group.get("name", "")
            for group in groups if not group.get("npi_template")
        ]
        linked = {g["npi_template"]: g["name"] for g in groups if g.get("npi_template")}
        state = deepcopy(test.get("nano_point_templates") or {})
        settings = (test.get("sensitivity") or {}).get("nanopoint")
        if settings:
            state["noise_multiplier"] = settings["noise_multiplier"]
        for template in state.get("templates", []):
            if template.get("group_created"):
                template["linked_care_area"] = linked.get(template["name"], "")
                if not template["linked_care_area"]:
                    template["poi_sites"] = []
                    template["poi_matches"] = []
        dialog = NanoPointImageTemplatesDialog(
            state,
            care_area_names=care_names,
            wafer_map=self._fourier_layout(test),
            orientation=test["orientation"],
            defect_data=self.defect_data,
            wafer_loaded=self.wafer_loaded,
            wafer_aligned=self.wafer_aligned,
            light_trained=bool(test.get("light_trained")),
            premap_defined=self.wafer_geometry_defined,
            test_name=f"Test {self.current_test + 1}",
            parent=self.pages,
            embedded=True,
        )
        self.nanopoint_page = dialog
        dialog.finished.connect(self._leave_nanopoint)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        dialog.table.setFocus()

    def _leave_nanopoint(self, result):
        dialog = self.nanopoint_page
        if dialog is None:
            return
        self.nanopoint_page = None
        self.pages.setCurrentWidget(self.summary_page)
        self.pages.removeWidget(dialog)
        if result == QDialog.Accepted and dialog.result_state is not None:
            test = self.tests[self.current_test]
            previous = test.get("nano_point_templates") or {}
            if previous.get("poi_lot") != dialog.result_state.get("poi_lot"):
                care = test.get("care_areas") or {}
                care.pop("setup_review_defects", None)
                care.pop("setup_review_filtered", None)
            same_source = all(previous.get(k) == dialog.result_state.get(k)
                              for k in ("defect_source", "lot_source"))
            test["nano_point_templates"] = deepcopy(dialog.result_state)
            self._sync_nanopoint_groups(test, same_source=same_source)
            self._mark_incomplete(self.current_test)
            self._rebuild_matrix()
        dialog.deleteLater()
        self.module_buttons["NP Image\nTemplates"].setFocus()

    @staticmethod
    def _sync_tbi_settings(test):
        state = test.get("nano_point_templates") or {}
        groups = (test.get("care_areas") or {}).get("groups", [])
        manual = {(g["target_id"], g["npi_template"]): g["name"]
                  for g in groups if g.get("npi_manual") and g.get("npi_template")}
        for template in state.get("templates", []):
            link = manual.get((template.get("target_id"), template.get("name")))
            if link:
                template.update(npi_manual=True, group_created=True, linked_care_area=link)
            elif template.pop("npi_manual", False):
                template.update(group_created=False, linked_care_area="")
        if not state.get("tbi_poi_search_recipe"):
            return
        settings = (test.get("sensitivity") or {}).get("nanopoint")
        if settings:
            state["noise_multiplier"] = settings["noise_multiplier"]
        build_run_recipe(state, groups)

    @staticmethod
    def _sync_nanopoint_groups(test, *, same_source=True):
        state = test["nano_point_templates"]
        if not state["templates"]:
            test.get("sensitivity", {}).pop("nanopoint", None)
        if not state["templates"] and not any(
            g.get("npi_template") for g in (test.get("care_areas") or {}).get("groups") or []
        ):
            return
        care = test["care_areas"] = normalized_care_area_state(test.get("care_areas"))
        old = {g.get("npi_source_id", g["npi_template"]): g
               for g in care["groups"] if same_source and g.get("npi_template")}
        care["groups"] = [g for g in care["groups"] if not g.get("npi_template")]
        if state["templates"]:
            assign_target_ids(state)
            test.setdefault("sensitivity", {})["nanopoint"] = {
                "name": "NanoPoint", "noise_multiplier": state.get("noise_multiplier", 3.0),
            }
        if not state.get("poi_search_complete"):
            state.pop("tbi_run_recipe", None)
            return
        used = {g["name"].casefold() for g in care["groups"]}
        for template in state["templates"]:
            if not search_variants(template) or not template.get("poi_sites"):
                continue
            previous = old.get(template.get("source_defect_id", template["name"]))
            if not state.get("auto_create_ca", True) and not (previous or {}).get("npi_manual"):
                continue
            base = template.get("linked_care_area") or (previous or {}).get("name") or f"CA_{template['name']}"
            name = base
            suffix = 1
            while name.casefold() in used:
                name = f"{base}_{suffix}"
                suffix += 1
            used.add(name.casefold())
            group = image_care_group(template, name, care["thresholds"][0]["name"], previous)
            if not group["areas"]:
                continue
            template["linked_care_area"] = name
            template["group_created"] = True
            care["groups"].append(group)
        TestsSetupDialog._sync_tbi_settings(test)

    def _can_add_test(self):
        return sum(test["mode"] != "No Test" for test in self.tests) < self.maximum_tests

    def _check_test_limit(self):
        if self._can_add_test():
            return True
        QMessageBox.warning(self, "Add Test", f"Maximum tests per recipe: {self.maximum_tests}.")
        return False

    def _target_name(self, index):
        if index < len(self.tests):
            if self.tests[index]["mode"] != "No Test":
                return self.tests[index]["name"]
            candidate = f"Test {index + 1}"
            if not any(t["mode"] != "No Test" and str(t.get("name") or "").strip().casefold() == candidate.casefold()
                       for t in self.tests):
                return candidate
        return f"Test {self._next_test_number()}"

    def _new_test(self, index):
        test = default_test(index + 1, self.wafer_type, self.wafer_orientation)
        test["name"] = self._target_name(index)
        return test

    def _add_test(self):
        if not self._check_test_limit():
            return
        index = next((i for i, test in enumerate(self.tests) if test["mode"] == "No Test"), len(self.tests))
        test = self._new_test(index)
        if index == len(self.tests):
            self.tests.append(test)
            self.original_names.append(None)
        else:
            self.tests[index] = test
        self.changed = True
        self._rebuild_matrix()
        self.matrix.scrollToItem(self.matrix.item(0, self.visible_indexes.index(index) + 1))

    def _next_test_number(self) -> int:
        highest = 0
        for test in self.tests:
            if test.get("mode") == "No Test":
                continue
            name = str(test.get("name") or "").strip()
            if name.lower().startswith("test "):
                suffix = name[5:].strip()
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        defined = sum(1 for test in self.tests if test.get("mode") != "No Test")
        return max(highest, defined) + 1

    def _show_test_menu(self, position):
        index = self.matrix.indexAt(position)
        if index.isValid() and index.column() > 0:
            if not self._select_cell(index.row(), index.column()):
                return
        menu = QMenu(self)
        defined = self.tests[self.current_test].get("mode") != "No Test"
        copy_action = menu.addAction("Copy Test")
        copy_action.setEnabled(defined)
        paste_action = menu.addAction("Paste Test")
        paste_action.setEnabled(self.can_paste_test())
        menu.addSeparator()
        copy_plan_action = menu.addAction("Copy Sample Plan")
        paste_plan_action = menu.addAction("Paste Sample Plan")
        copy_plan_action.setEnabled(defined)
        paste_plan_action.setEnabled(defined and self.sample_plan_clipboard is not None)
        delete_action = menu.addAction("Delete Test")
        delete_action.setEnabled(defined)
        action = menu.exec(self.matrix.viewport().mapToGlobal(position)) if hasattr(menu, "exec") else menu.exec_(self.matrix.viewport().mapToGlobal(position))
        if action == copy_action:
            self.copy_current_test()
        elif action == paste_action and self.test_clipboard is not None:
            self.paste_current_test()
        elif action == copy_plan_action:
            self.copy_current_sample_plan()
        elif action == paste_plan_action and self.sample_plan_clipboard is not None:
            self.paste_current_sample_plan()
        elif action == delete_action:
            self._delete_test()

    def copy_current_test(self):
        if self.tests[self.current_test].get("mode") == "No Test":
            return False
        self.test_clipboard = deepcopy(self.tests[self.current_test])
        if self.on_edit_state_changed:
            self.on_edit_state_changed()
        return True

    def can_paste_test(self):
        return self.test_clipboard is not None and (
            self.tests[self.current_test]["mode"] != "No Test" or self._can_add_test()
        )

    def paste_current_test(self):
        if self.test_clipboard is None:
            QMessageBox.information(self, "Paste Test", "Copy a test before pasting.")
            return False
        if self.tests[self.current_test]["mode"] == "No Test" and not self._check_test_limit():
            return False
        answer = QMessageBox.question(
            self,
            "Paste Test",
            f"Replace the parameters in Test {self.current_test + 1} with the copied parameters?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return False
        name = self._target_name(self.current_test)
        self.tests[self.current_test] = deepcopy(self.test_clipboard)
        self.tests[self.current_test]["name"] = name
        plan = self.tests[self.current_test].get("sample_plan")
        if plan:
            plan.pop("loaded_from_master", None)
        self.changed = True
        self._rebuild_matrix()
        return True

    def copy_current_sample_plan(self):
        source = self.tests[self.current_test]
        if source.get("mode") == "No Test":
            return False
        self.sample_plan_clipboard = sample_plan_snapshot(source.get("sample_plan") or {})
        self.sample_plan_clipboard.setdefault("coverage", source.get("coverage", 100))
        if self.on_edit_state_changed:
            self.on_edit_state_changed()
        return True

    def paste_current_sample_plan(self):
        target = self.tests[self.current_test]
        if target.get("mode") == "No Test":
            return False
        if self.sample_plan_clipboard is None:
            QMessageBox.information(
                self, "Paste Sample Plan", "Copy a sample plan before pasting."
            )
            return False
        plan = normalized_sample_plan(self.sample_plan_clipboard)
        previous = target.get("sample_plan") or {}
        for key in TEST_LOCAL_PLANS:
            if key in previous:
                plan[key] = deepcopy(previous[key])
        layout = self.orientation_maps.get(target["orientation"], self.wafer_map)
        plan["selected_count"] = inspectable_die_count(plan, layout)
        target["sample_plan"] = plan
        target["coverage"] = plan["coverage"]
        self._mark_incomplete(self.current_test)
        # Keep the selected header and scroll position, even for a wide matrix.
        if self.current_test in self.visible_indexes:
            column = self.visible_indexes.index(self.current_test) + 1
            for row, (_, key, _) in enumerate(self.PARAMETER_ROWS):
                if key == "coverage":
                    self._sync_coverage(self.matrix.cellWidget(row, column), target)
                elif key == "die_count":
                    self.matrix.cellWidget(row, column).setText(self._test_info_value(target, key))
        return True

    def _delete_test(self):
        answer = QMessageBox.question(self, "Delete Test", "Permanently delete the selected test?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        if len(self.tests) == 1:
            self.tests[0] = default_test(1, self.wafer_type, self.wafer_orientation)
            self.original_names[0] = None
            self.tests[0]["mode"] = "No Test"
            self.tests[0]["status"] = "Undefined"
        else:
            self.original_names.pop(self.current_test)
            self.tests.pop(self.current_test)
            self.current_test = min(self.current_test, len(self.tests) - 1)
        self.changed = True
        self._rebuild_matrix()

    def _retrain(self):
        self._retrain_batch(run_light=True, run_ff=False)

    def _retrain_batch(self, *, run_light, run_ff):
        self._refresh_external_wafer_context()
        if not self.retrain_group.isEnabled():
            self.workflow_hint.setText(self.retrain_button.toolTip())
            return
        candidates = (
            range(len(self.tests))
            if self.test_selection.currentText() == "All Tests"
            else [self.current_test]
        )
        defined = [i for i in candidates if self.tests[i].get("mode") != "No Test"]
        # An unrelated change can make the test incomplete without invalidating light levels.
        trained_key = "light_trained" if run_light else "fourier_trained"
        indexes = defined
        if self.do_not_retrain_valid.isChecked():
            indexes = [i for i in defined if not self.tests[i].get(trained_key)]
        if not indexes:
            self.workflow_hint.setText(
                "Selected tests are already trained." if defined else "No defined tests in the selected scope."
            )
            return
        # Preflight the entire selection before changing any trained flags.
        if any(not self._require_test_orientation("Retrain", index) for index in indexes):
            return
        pending = {}
        for index in indexes:
            test = self.tests[index]
            state = test["fourier"]
            errors = []
            train_filter = run_ff and not skip_fourier_training(state)
            if not train_filter and not run_light:
                continue
            if train_filter:
                errors = validate_fourier_state(state)
            elif run_light:
                errors = _selected_fourier_errors(test)
            if errors:
                self.workflow_hint.setText(
                    "Open Fourier Filter Training and correct the setup first.\n"
                    f"{test['name']}: {errors[0]}"
                )
                return

            # Stage both steps. A failure in any test must not commit partial training.
            candidate = dict(test)
            if train_filter:
                candidate["channels"] = deepcopy(test["channels"])
                trained = train_fourier_state(
                    state, test_optics=fourier_test_optics(test),
                    grid=_training_grid(self._fourier_layout(test)),
                )
                self._apply_fourier_training(candidate, trained)
            if run_light:
                light = normalized_light_training_state(candidate["light_training"])
                layout = self._fourier_layout(candidate)
                care = training_care_state(candidate)
                errors = validate_light_training_state(
                    light,
                    candidate.get("focus_mode", "Median Die"),
                    care,
                    self.die_size_um,
                    layout,
                )
                if errors:
                    self.workflow_hint.setText(f"{test['name']}: {errors[0]}")
                    return
                simulate_light_training(light, care, layout)
                if not train_filter:
                    candidate["channels"] = deepcopy(test["channels"])
                _apply_light_training(candidate, light)
            pending[index] = candidate
        for index, candidate in pending.items():
            self.tests[index].update(candidate)
            self._mark_incomplete(index)
        self._populate_channels()
        self._refresh_module_buttons()
        message = f"Retrained {len(pending)} {'test' if len(pending) == 1 else 'tests'}."
        if len(defined) > len(indexes):
            message += f" Already trained and skipped: {len(defined) - len(indexes)}."
        if len(pending) < len(indexes):
            message += "\nNaturally filtered arrays skipped."
        self.workflow_hint.setText(message)

    def _fourier_layout(self, test):
        layout = dict(self.orientation_maps.get(test["orientation"], self.wafer_map) or {})
        if self.wafer_type != "Blank":
            layout.setdefault("die_pitch_width", self.die_size_um[0])
            layout.setdefault("die_pitch_height", self.die_size_um[1])
        return layout

    def _fourier_training(self):
        if self.pages.currentWidget() is not self.summary_page:
            return
        self._refresh_external_wafer_context()
        if self.wafer_loaded and not self._require_test_orientation("Fourier Filter Training", self.current_test):
            return
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            QMessageBox.warning(self, "Fourier Filter Training", "Define the current test before training the Fourier Filter.")
            return
        dialog = FourierFilterTrainingDialog(
            test.get("fourier"),
            wafer_map=self._fourier_layout(test),
            test_optics=fourier_test_optics(test),
            orientation=test["orientation"],
            incidence_angle=test.get("inspection_optics", {}).get("incidence_angle", "Oblique"),
            test_name=test.get("name", f"Test {self.current_test + 1}"),
            parent=self.pages,
            embedded=True,
        )
        self.fourier_page = dialog
        dialog.finished.connect(self._leave_fourier_training)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        dialog.sample_button.setFocus()

    def _leave_fourier_training(self, result):
        dialog = self.fourier_page
        if dialog is None:
            return
        if result == QDialog.Accepted and dialog.result_state is not None:
            test = self.tests[self.current_test]
            if dialog.result_state["options"]["use_test_optics"] and "numerical_aperture" in dialog.test_optics:
                test["inspection_optics"]["numerical_aperture"] = dialog.test_optics["numerical_aperture"]
            self._apply_fourier_training(test, deepcopy(dialog.result_state))
            self._mark_incomplete(self.current_test)
            self._populate_channels()
            self._refresh_module_buttons()
        self.fourier_page = None
        self.pages.setCurrentWidget(self.summary_page)
        self.pages.removeWidget(dialog)
        dialog.deleteLater()
        self.module_buttons["Fourier Filter\nTraining"].setFocus()

    @staticmethod
    def _apply_fourier_training(test, state):
        test["fourier"] = state
        test["fourier_trained"] = bool(state["trained"])
        available, _ = _fourier_availability(test)
        for number, channel in enumerate(test["channels"], 1):
            if number not in available:
                channel["use_fourier_filter"] = False
        TestsSetupDialog._invalidate_light(test)

    @staticmethod
    def _invalidate_light(test):
        test["light_trained"] = False
        test["light_training"] = normalized_light_training_state(test.get("light_training"))
        test["light_training"]["trained"] = False

    def _invalidate_optics_training(self, index):
        self._invalidate_light(self.tests[index])
        self._invalidate_fourier(index)
        if index == self.current_test:
            self._refresh_module_buttons()

    def _invalidate_fourier(self, index: int, *, preserve_channels=False):
        test = self.tests[index]
        test["fourier_trained"] = False
        test["fourier"] = normalize_fourier_state(test.get("fourier"))
        test["fourier"]["trained"] = False
        test["fourier"]["analysis_valid"] = False
        test["fourier"].pop("training_inputs", None)
        if not preserve_channels:
            for channel in test.get("channels", []):
                channel["use_fourier_filter"] = False
        if index == self.current_test:
            self._refresh_fourier_controls()

    def _set_segmentation(self, test, state):
        def pitches(data):
            groups = ((data or {}).get("sdi") or {}).get("groups") or {}
            return {k: (v.get("cell_pitch_x"), v.get("cell_pitch_y")) for k, v in groups.items()
                    if "cell_pitch_x" in v or "cell_pitch_y" in v}

        if pitches(test.get("segmentation")) != pitches(state):
            self._invalidate_nanopoint(self.current_test, all_data=False)
            self._invalidate_np_image_care_areas(self.current_test)
        test["segmentation"] = deepcopy(state)

    def _invalidate_nanopoint(self, index: int, *, all_data: bool):
        state = normalize_nanopoint_state(
            self.tests[index].get("nano_point_templates")
        )
        if not state["templates"]:
            return
        state["images_grabbed"] = False
        state["poi_search_complete"] = False
        if state.pop("poi_lot", None):
            care = self.tests[index].get("care_areas") or {}
            care.pop("setup_review_defects", None)
            care.pop("setup_review_filtered", None)
        state.pop("tbi_poi_search_recipe", None)
        state.pop("tbi_run_recipe", None)
        for template in state["templates"]:
            template.update(has_patch_images=False, confidence=0.0, uniqueness=0.0)
            template.pop("grabbed_patch", None)
            template.pop("grabbed_reference", None)
            template.pop("patch_matches", None)
            template["sem"].update(matches=[], selected_match=-1, correlated=False, care_area=[])
            template.pop("poi_matches", None)
            template.pop("poi_sites", None)
            if all_data:
                template.pop("sem", None)
                template.get("images", {}).pop("sem", None)
                template["has_sem_image"] = False
                for key in ("care_area", "noise_box", "poi_box"):
                    template.pop(key, None)
        if all_data:
            state["valid"] = False
        self.tests[index]["nano_point_templates"] = state

    def _invalidate_np_image_care_areas(self, index: int, *, delete: bool = False):
        state = normalized_care_area_state(self.tests[index].get("care_areas"))
        image_groups = [
            group for group in state["groups"]
            if group.get("kind") == "NP Image Care Area"
        ]
        if not image_groups:
            return
        if delete:
            state["groups"] = [
                group for group in state["groups"]
                if group.get("kind") != "NP Image Care Area"
            ]
        else:
            for group in image_groups:
                group["status"] = "Invalid - Test Optics changed; rescan required"
                group["registered"] = False
                group["verified"] = False
                group["requires_rescan"] = True
        self.tests[index]["care_areas"] = state

    def _sample_plan(self):
        if self.pages.currentWidget() not in (self.summary_page, self.sample_plan_page):
            return
        if self.sample_plan_page is not None:
            self.sample_plan_page.setFocus()
            return
        self._refresh_external_wafer_context()
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            QMessageBox.warning(self, "Sample Plan", "Define the current test before editing its sample plan.")
            return
        plan = normalized_sample_plan(test.get("sample_plan"))
        if self.master_sample_plan:
            plan["master_plans"] = {MASTER_NAME: self.master_sample_plan}
        layout = self.orientation_maps.get(test["orientation"], self.wafer_map)
        dialog = SamplePlanDialog(
            plan,
            wafer_map=layout,
            klarf_dir=self.klarf_dir,
            random_mode=test["mode"] == "Random" and self.wafer_type != "Blank",
            inner_die_defined=self.inner_die_defined if layout is self.wafer_map else False,
            parent=self.pages,
            embedded=True,
        )
        self.sample_plan_page = dialog
        dialog.finished.connect(self._leave_sample_plan)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        dialog.inspection_type_buttons[dialog.state["inspection_type"]].setFocus()

    def _leave_sample_plan(self, result):
        dialog = self.sample_plan_page
        if dialog is None:
            return
        if result == QDialog.Accepted and dialog.result_state is not None:
            test = self.tests[self.current_test]
            test["sample_plan"] = deepcopy(dialog.result_state)
            self.master_sample_plan = stored_master(test["sample_plan"].pop("master_plans", None))
            test["coverage"] = dialog.result_state.get("coverage", test.get("coverage", 100))
            test["status"] = "Incomplete"
            self.changed = True
            self._rebuild_matrix()
        self.sample_plan_page = None
        self.pages.setCurrentWidget(self.summary_page)
        self.pages.removeWidget(dialog)
        dialog.deleteLater()
        self.module_buttons["Sample Plan"].setFocus()

    def _care_area_overwrite_targets(self):
        source = self.tests[self.current_test]
        return [
            other for other in self.tests
            if other is not source and other.get("mode") != "No Test"
            and other.get("orientation") == source.get("orientation")
        ]

    def _care_areas(self):
        if self.pages.currentWidget() is not self.summary_page:
            return
        self._refresh_external_wafer_context()
        issue = self._care_area_issue()
        if issue:
            QMessageBox.warning(self, "Care Areas", issue)
            return
        test = self.tests[self.current_test]
        care_area_state = normalized_care_area_state(test.get("care_areas"))
        layout = self.orientation_maps.get(test["orientation"], self.wafer_map) or {}
        care_area_state["die_size_um"] = list(self.die_size_um)
        care_area_state["coordinate_space"] = "wafer" if self.wafer_type == "Blank" else "die"
        overwrite_targets = self._care_area_overwrite_targets()
        users = {}
        for other in self.tests:
            if other is test or other.get("mode") == "No Test":
                continue
            other_groups = (other.get("care_areas") or {}).get("groups", [])
            for path in {g.get("npca_path") for g in other_groups} - {None}:
                users.setdefault(path, []).append(other["name"])
        dialog = CareAreasDialog(
            care_area_state,
            npca_files=self.npca_files,
            npca_device=self.npca_device,
            npca_reference=self.npca_reference,
            test_rdf=test.get("rdf_file") or (self.recipe_rdf if test.get("run_dbb") else ""),
            np_image_templates=test.get("nano_point_templates"),
            npca_users=users,
            fill_min_gap_um=self.fill_min_gap_um,
            sensitivity_state=test.get("sensitivity"),
            segmentation_state=test.get("segmentation"),
            feature_vector_version=test.get("feature_vector_version", "3.0A"),
            can_overwrite=bool(overwrite_targets),
            overwrite_modes=[other.get("mode") for other in overwrite_targets],
            test_mode=test.get("mode", "Random"),
            wafer_map=layout,
            orientation=test["orientation"],
            defect_data=(test.get("nano_point_templates") or {}).get("poi_lot") or self.defect_data,
            wafer_aligned=self.wafer_aligned,
            test_name=test.get("name", "Test 1"),
            parent=self.pages,
            embedded=True,
        )
        self.care_area_page = dialog
        dialog.finished.connect(self._leave_care_areas)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        dialog.canvas.setFocus()

    def _leave_care_areas(self, result):
        dialog = self.care_area_page
        if dialog is None:
            return
        self.care_area_page = None
        self.pages.setCurrentWidget(self.summary_page)
        self.pages.removeWidget(dialog)
        dialog.deleteLater()
        self.module_buttons["Care Areas"].setFocus()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        test = self.tests[self.current_test]
        self._update_care_areas(test, dialog.result_state)
        if self.npca_files != dialog.npca_files:
            self.npca_files = deepcopy(dialog.npca_files)
            self.has_npca_catalog = True
            for other in self.tests:
                other_groups = (other.get("care_areas") or {}).get("groups", [])
                if other is not test and sync_npca_groups(other_groups, self.npca_files):
                    other["status"] = "Incomplete"
        if "segmentation" in dialog.test_parameters:
            self._set_segmentation(test, dialog.test_parameters["segmentation"])
        test.update(deepcopy(dialog.test_parameters))
        self._sync_tbi_settings(test)
        if dialog.overwrite_all:
            source = dialog.result_state
            defaults = default_care_area_state()["thresholds"][0]
            for other in self._care_area_overwrite_targets():
                target = normalized_care_area_state(other.get("care_areas"))
                previous = {item["name"]: item for item in target["thresholds"]}
                target["groups"] = deepcopy(source["groups"])
                # Share names only. New regions start with local defaults, never source sensitivity.
                target["thresholds"] = [
                    previous.get(name) or dict(deepcopy(defaults), name=name)
                    for name in (item["name"] for item in source["thresholds"])
                ]
                target["coordinate_space"] = source["coordinate_space"]
                target["die_size_um"] = list(source["die_size_um"])
                self._update_care_areas(other, normalized_care_area_state(target))
                self._sync_tbi_settings(other)
                other["status"] = "Incomplete"
        test["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    @staticmethod
    def _update_care_areas(test, state):
        previous = test.get("care_areas") or {}
        if (care_rectangles(test) != care_rectangles({"care_areas": state})
                or previous.get("die_size_um") != state.get("die_size_um")
                or previous.get("coordinate_space", "die") != state.get("coordinate_space", "die")):
            test["light_trained"] = False
            test.setdefault("light_training", {})["trained"] = False
        test["care_areas"] = deepcopy(state)

    def _light_training(self):
        if self.pages.currentWidget() is not self.summary_page:
            return
        self._refresh_external_wafer_context()
        if not self._require_test_orientation("Light Training", self.current_test):
            return
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            self.workflow_hint.setText("Define the test mode before Light Training.")
            return
        care_state = training_care_state(test)
        if care_state["groups"] and not self._care_geometry_matches(care_state):
            self.workflow_hint.setText("Review Care Areas for the current wafer first.")
            return
        if not has_inspection_area(test):
            self.workflow_hint.setText("Define at least one Care Area before Light Training.")
            return
        if _selected_fourier_errors(test):
            self.workflow_hint.setText("Fourier Filter is enabled for this test. Complete Fourier Filter Training before Light Training.")
            return
        pixel = (test.get("inspection_optics") or {}).get("pixel_size")
        host = self.window()
        if error := scan_error(test.get("inspection_optics")):
            self.workflow_hint.setText(error)
            return
        if pixel and hasattr(host, "set_test_optics_pixel"):
            host.set_test_optics_pixel(pixel)
        dialog = LightTrainingDialog(
            test.get("light_training"),
            fourier_ready=(self.wafer_type == "Blank" or skip_fourier_training(test["fourier"])
                           or not _fourier_availability(test)[1]),
            test_name=test.get("name", f"Test {self.current_test + 1}"),
            focus_mode=test.get("focus_mode", "Median Die"),
            care_areas=care_state,
            die_size_um=self.die_size_um,
            wafer_map=self._fourier_layout(test),
            orientation=test["orientation"],
            parent=self.pages,
        )
        self.workflow_hint.setText(self.default_workflow_hint)
        dialog.setWindowFlags(Qt.Widget)
        self.light_training_page = dialog
        self.light_training_index = self.current_test
        dialog.finished.connect(self._leave_light_training)
        self.pages.addWidget(dialog)
        self.pages.setCurrentWidget(dialog)
        dialog.light_level_button.setFocus()

    def _leave_light_training(self, result):
        dialog = self.light_training_page
        if dialog is None:
            return
        self.light_training_page = None
        self.pages.setCurrentWidget(self.summary_page)
        self.pages.removeWidget(dialog)
        dialog.deleteLater()
        self.module_buttons["Light Training"].setFocus()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        test = self.tests[self.light_training_index]
        _apply_light_training(test, deepcopy(dialog.result_state))
        self._mark_incomplete(self.light_training_index)
        self._populate_channels()
        self._refresh_module_buttons()

    def _segmentation_issue(self, test):
        if test.get("mode") == "No Test":
            return "Select a defined test."
        if len(self.die_size_um) != 2 or min(self.die_size_um) <= 0:
            return "Define die dimensions before Segmentation."
        if self.wafer_type != "Blank" and not self.wafer_geometry_defined:
            return "Complete wafer geometry and Wafer Map before Segmentation."
        if error := scan_error(test.get("inspection_optics")):
            return error
        if not any(channel.get("enabled") for channel in test["channels"]):
            return "Enable a collection channel before Segmentation."
        if not has_inspection_area(test) or not self._care_geometry_matches(test["care_areas"]):
            return "Define Care Areas before Segmentation."
        if not test.get("light_trained"):
            return "Complete Light Training before Segmentation."
        if _selected_fourier_errors(test):
            return "Complete Fourier Filter Training for the selected channels before Segmentation."
        return ""

    @staticmethod
    def _segmentation_groups(test):
        return [group for group in training_care_state(test)["groups"]
                if group.get("enabled", True) and not excluded_group(group)
                and "Page Break" not in group.get("kind", "")]

    def _segmentation_stage_issue(self):
        if self.wafer_type != "Patterned":
            return "Load and align a patterned wafer before grabbing images or measuring a die."
        if not self._wafer_ready() or not self.stage_ready:
            return "Load and align the wafer before grabbing images or measuring a die."
        if not self._orientation_matches(self.current_test):
            return "Click Rotate Wafer to match the test orientation."
        return ""

    def _show_sdi_hint(self):
        test = self.tests[self.current_test]
        if not test["run_single_die"]:
            hint = "SDI is off. Check Run Single Die Inspection in Test Summary to enable it."
        elif not _sdi_measured(test):
            hint = "SDI is on. Select Care Areas and click Measure Cell Size in Sensitivity Setup > Single Die Inspection."
        else:
            hint = "SDI is on. End Tests and save the inspection recipe to keep this setting."
        self.workflow_hint.setText(f"Test {self.current_test + 1}: {hint}")

    def _sdi_issue(self, test):
        if test.get("mode") == "No Test":
            return "Select a defined test."
        if len(self.die_size_um) != 2 or min(self.die_size_um) <= 0:
            return "Define die dimensions before measuring cell size."
        return self._segmentation_stage_issue()

    def _refresh_sensitivity_buttons(self):
        test = self.tests[self.current_test]
        issue = self._segmentation_issue(test)
        stage = self._segmentation_stage_issue()
        sites = (test.get("segmentation") or {}).get("sites") or []
        has_images = any(load_site_images(site, self.images_root) for site in sites)
        missing = "" if has_images else "Grab at least one segmentation image first."
        reasons = {
            "grab": issue or stage,
            "setup": issue or missing,
            "sdi": self._sdi_issue(test),
            "sensitivity": "Select a defined test." if test.get("mode") == "No Test" else "",
        }
        for name, button in self.sensitivity_buttons.items():
            button.setEnabled(not reasons[name])
            button.setToolTip(reasons[name])
        if not issue and missing:
            issue = stage or missing
        self.workflow_hint.setText(issue or "Use Segmentation Setup to review the images and set segment breaks.")

    @property
    def sensitivity_popup(self):
        return self._sensitivity_popups.get(id(self.tests[self.current_test]))

    def _close_sensitivity_popups(self):
        for popup in list(self._sensitivity_popups.values()):
            popup.reject()

    def _show_sensitivity_popup(self):
        """Keep the channel editor independent of the inline wafer workspace."""
        test = self.tests[self.current_test]
        if test.get("mode") == "No Test":
            return
        popup = self.sensitivity_popup
        if popup is not None:
            if popup.isMinimized():
                popup.showNormal()
            popup.raise_()
            popup.activateWindow()
            return

        popup = self._sensitivity_dialog(test, overview=True)
        popup.setWindowTitle(f"Sensitivity Parameters — {test['name']}")
        popup.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
        popup.setWindowModality(Qt.NonModal)
        setup = self.sensitivity_buttons["setup"]
        if not setup.isEnabled():
            popup.tabs.setTabEnabled(0, False)
            popup.tabs.setTabToolTip(0, setup.toolTip())
            popup.tabs.setCurrentIndex(1)

        initial_regions = deepcopy(popup.segmentation_state["regions"])
        self._sensitivity_popups[id(test)] = popup

        def finished(result):
            self._sensitivity_popups.pop(id(test), None)
            popup.deleteLater()
            if result != QDialog.Accepted or popup.result_state is None:
                return
            index = next((i for i, current in enumerate(self.tests) if current is test), None)
            if index is None:
                return
            # A grab, SDI measurement or segmentation edit may have finished while
            # the popup was open. Only commit region maps edited in this draft.
            updates = {name: region for name, region in popup.result_segmentation_state["regions"].items()
                       if region != initial_regions.get(name)}
            if updates:
                segmentation = normalized_segmentation_state(test.get("segmentation"))
                segmentation["regions"].update(deepcopy(updates))
                self._save_segmentation_regions(test, segmentation)
            self._apply_sensitivity(test, popup, popup_index=index)

        popup.finished.connect(finished)
        popup.show()

    def _open_sensitivity_editor(self, action):
        if action == "sensitivity":
            self._show_sensitivity_popup()
            return
        if self.sensitivity_editor is not None:
            return
        self._refresh_external_wafer_context()
        self._refresh_sensitivity_buttons()
        if not self.sensitivity_buttons[action].isEnabled():
            self.workflow_hint.setText(self.sensitivity_buttons[action].toolTip())
            return
        test = self.tests[self.current_test]
        state = normalized_segmentation_state(test.get("segmentation"))
        if action == "grab":
            editor = SegmentationImageGrabDialog(
                state["sites"], self.pages, care_state=training_care_state(test),
                die_size_um=self.die_size_um, wafer_map=self._fourier_layout(test),
                images_root=self.images_root,
            )
        elif action == "setup":
            # A sensitivity region can be shared by multiple Care Area groups.
            care = training_care_state(test)
            editor = SegmentationSetupDialog(
                state["regions"], care["thresholds"], self.pages, sites=state["sites"],
                images_root=self.images_root, care_state=care,
            )
            editor.select_projection_channel()
        else:
            editor = SingleDieInspectionDialog(
                state["sdi"], self._segmentation_groups(test), self.pages,
                care_state=training_care_state(test), regions=state["regions"],
                die_size_um=self.die_size_um, wafer_map=self._fourier_layout(test),
                test_number=self.current_test+1, images_root=self.images_root,
            )

        def finish(result):
            self.sensitivity_editor = None
            self._sensitivity_action = None
            self._sensitivity_dirty = None
            self.sensitivity_notice.hide()
            self.sensitivity_buttons[action].setChecked(False)
            self.pages.setCurrentWidget(self.summary_page)
            self.pages.removeWidget(view)
            view.deleteLater()
            unchanged = action == "grab" and not editor.captured and editor.result_sites == state["sites"]
            if result == QDialog.Accepted and not unchanged:
                current = normalized_segmentation_state(test.get("segmentation"))
                if action == "setup":
                    current["regions"].update({name: region for name, region in editor.result_regions.items()
                                               if region != initial.get(name)})
                    self._save_segmentation_regions(test, current)
                else:
                    if action == "grab":
                        current["sites"] = editor.result_sites
                        current["valid"] = False
                    else:
                        current["sdi"] = editor.result_state
                    self._set_segmentation(test, current)
                self._mark_incomplete(self.current_test)
            self._refresh_sensitivity_buttons()
            if action == "sdi" and result == QDialog.Accepted and self.current_test in self.visible_indexes:
                # Measurement and recipe enablement are separate operator decisions.
                row = next(i for i, (_, key, _) in enumerate(self.PARAMETER_ROWS) if key == "run_single_die")
                column = self.visible_indexes.index(self.current_test) + 1
                self.matrix.setCurrentCell(row, column)
                self.matrix.scrollToItem(self.matrix.item(row, column), QAbstractItemView.PositionAtCenter)
                self.matrix.cellWidget(row, column).findChild(QCheckBox).setFocus()
                self._show_sdi_hint()
            else:
                self.sensitivity_buttons[action].setFocus()

        self.sensitivity_editor = editor
        self._sensitivity_action = action
        self.sensitivity_buttons[action].setChecked(True)
        editor.finished.connect(finish)
        if action == "grab":
            self._sensitivity_dirty = lambda: (
                editor.capture_timer.isActive() or editor.captured or editor.result_sites != state["sites"]
            )
        else:
            data = editor.result_regions if action == "setup" else editor.result_state
            initial = deepcopy(data)
            self._sensitivity_dirty = lambda: data != initial or (action == "sdi" and editor.editing)
        editor.setWindowFlags(Qt.Widget)
        editor.setMinimumSize(0, 0)
        view = QScrollArea()
        view.setFrameShape(QFrame.NoFrame)
        view.setWidgetResizable(True)
        view.setWidget(editor)
        self.pages.addWidget(view)
        self.pages.setCurrentWidget(view)

    def _segmentation(self):
        self._refresh_external_wafer_context()
        test = self.tests[self.current_test]
        if issue := self._segmentation_issue(test):
            QMessageBox.warning(self, "Segmentation", issue)
            return
        dialog = SegmentationDialog(
            test.get("segmentation"),
            care_groups=self._segmentation_groups(test),
            wafer_ready=not self._segmentation_stage_issue(),
            images_root=self.images_root,
            parent=self,
        )
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        self._set_segmentation(test, dialog.result_state)
        test["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _sensitivity_dialog(self, test, *, overview=False):
        care_state = training_care_state(test)
        region_names = [item["name"] for item in care_state["thresholds"]]
        return SensitivityDialog(
            test.get("sensitivity"),
            region_names,
            self,
            overview=overview,
            region_types={t["name"]: region_type(t) for t in care_state["thresholds"]},
            feature_vector_version=test.get("feature_vector_version", "3.0A"),
            segmentation_state=test.get("segmentation"),
        )

    def _sensitivity_setup(self):
        test = self.tests[self.current_test]
        dialog = self._sensitivity_dialog(test)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted or dialog.result_state is None:
            return
        self._apply_sensitivity(test, dialog)

    @staticmethod
    def _save_segmentation_regions(test, state):
        state["valid"] = any(
            channel.get("type", "Off") != "Off" and channel.get("breaks")
            for region in state["regions"].values() for channel in region.get("channels", [])
        )
        test["segmentation"] = deepcopy(state)

    def _apply_sensitivity(self, test, dialog, *, popup_index=None):
        test["sensitivity"] = deepcopy(dialog.result_state)
        self._sync_tbi_settings(test)
        if popup_index is None and dialog.result_segmentation_state is not None:
            self._set_segmentation(test, dialog.result_segmentation_state)
        test["feature_vector_version"] = dialog.result_feature_vector_version
        if popup_index is not None:
            self._mark_incomplete(popup_index)
            if popup_index in self.visible_indexes:
                row = next(i for i, (_, field, _) in enumerate(self.PARAMETER_ROWS) if field == "feature_vector_version")
                self.matrix.cellWidget(row, self.visible_indexes.index(popup_index) + 1).setText(test["feature_vector_version"])
            return
        test["status"] = "Incomplete"
        self.changed = True
        self._rebuild_matrix()

    def _care_geometry_matches(self, care):
        if self.wafer_type == "Blank":
            return (care.get("coordinate_space") == "wafer"
                    and list(care.get("die_size_um") or []) == self.die_size_um)
        return care.get("coordinate_space", "die") == "die"

    def _finish(self):
        names = set()
        for test in self.tests:
            if test.get("mode") == "No Test":
                continue
            name = test.get("name", "").strip()
            if not name or name.casefold() in names:
                QMessageBox.warning(self, "Tests", "Enter a unique, non-empty Test Name for each defined test.")
                return
            names.add(name.casefold())
            test["name"] = name
        for test in self.tests:
            if test.get("mode") == "No Test":
                test["status"] = "Undefined"
                continue
            self._sync_tbi_settings(test)
            errors = validate_test(test, maximum_classifiers=self.maximum_classifiers)
            if test["mode"] == "Random" and self.wafer_type != "Blank":
                layout = self.orientation_maps.get(test["orientation"], self.wafer_map)
                issue, _ = InspectionGrid(test.get("sample_plan") or {}, layout).random_row_issues()
                if issue:
                    errors.append(issue)
            if test.get("mode") == "Test" and self.wafer_type != "Blank":
                errors.append("Test mode requires a Blank wafer. Select Random or Mixed for a patterned wafer.")
            care = test.get("care_areas") or {}
            if care.get("groups") and not self._care_geometry_matches(care):
                errors.append("Review Care Areas for the current wafer type and size")
            test["validation_errors"] = errors
            test["status"] = "Valid" if not errors else "Incomplete"
        self.result_tests = deepcopy(self.tests)
        self.accept()


class ChangeTestOrientationDialog(QDialog):
    def __init__(self, previous: str, requested: str, parent=None):
        super().__init__(parent)
        self.rotate_wafer = False
        self.setWindowTitle("Change Test Orientation")
        self.setStyleSheet(
            "QDialog { background: #efede2; font-family: Arial; font-size: 12px; }"
            "QPushButton { min-height: 32px; padding: 2px 10px; }"
        )
        layout = QHBoxLayout(self)
        theme.apply_layout(layout, 12, 12, 12)
        icon = QLabel()
        icon.setFixedSize(24, 24)
        icon.setPixmap(self.style().standardIcon(QStyle.SP_BrowserReload).pixmap(24, 24))
        layout.addWidget(icon, 0, Qt.AlignTop)
        message = QLabel(
            "Changing orientation may modify your test.\n"
            "You will be required to retrain test component,\n"
            "e.g. Light, Fourier Filter and eFence.\n"
            "To access Care Areas, Light Training or Fourier\n"
            "Filter Training, you need to rotate wafer to\n"
            "the test orientation.  Do you want to\n"
            "continue?"
        )
        layout.addWidget(message, 1)
        buttons = QVBoxLayout()
        buttons.setSpacing(10)
        rotate = QPushButton("Rotate Wafer && Continue")
        rotate.clicked.connect(lambda: self._accept(True))
        keep = QPushButton("Don't Rotate Wafer && Continue")
        keep.clicked.connect(lambda: self._accept(False))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(rotate)
        buttons.addWidget(keep)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self.setMinimumWidth(max(610, self.sizeHint().width()))

    def _accept(self, rotate: bool):
        self.rotate_wafer = rotate
        self.accept()

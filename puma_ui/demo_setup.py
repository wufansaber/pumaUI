"""Rebuild PUMA-DEMO-300 using the same setup and validation code as Tests."""
from copy import deepcopy
from pathlib import Path
from statistics import median

from .modules.results_review.models import import_klarf_text

from .photo_wafer import die_rect, photo_die, photo_map
from .modules.die_grid import InspectionGrid
from .modules.design_based_binning.dialogs import validate_design_registration, validate_dbb_setup
from .modules.wafer_alignment.dialogs import (
    DEFAULT_ALIGNMENT_QUALITY_TARGETS, evaluate_alignment_quality, simulated_alignment_candidate_scores,
)
from .modules.nanopoint_design import NP_DESIGN, read_npca, sync_npca_groups
from .modules.inspection_tests.care_areas import generate_page_break_groups, refresh_derived_groups
from .modules.inspection_tests.cag_report import coverage_rows, generate_rtcm
from .modules.inspection_tests.dialog import _apply_light_training, validate_test
from .modules.inspection_tests.fourier import fourier_test_optics, train_fourier_state, validate_fourier_state
from .modules.inspection_tests.light_training import (
    _light_regions, focus_sweep, simulate_light_training, validate_light_training_state,
)
from .modules.inspection_tests.light_sample_plan import sample_responses
from .modules.inspection_tests.light_histogram import analyze_regions, sample_regions
from .modules.inspection_tests.nanopoint import imported_template
from .modules.inspection_tests.nanopoint_search import (
    build_run_recipe, build_search_recipe, grab_die_patch, image_care_group, search_template,
)
from .modules.inspection_tests.nef import normalize_classifier
from .modules.inspection_tests.npca_registration import alignment_transform
from .modules.inspection_tests.segment_map import SegmentProfile
from .modules.inspection_tests.sdi_analysis import analyze_box, measure_sdi_record
from .modules.inspection_tests.segmentation_grab import site_image
from .modules.inspection_tests.sensitivity import default_sensitivity_state
from .modules.lot_plan import validate_lot_plan
from .modules.run_control.models import machine_setup_errors, validate_run_setup
from .modules.wafer_post_processing import validate_wpp


def _check(errors):
    if errors:
        raise ValueError("PUMA-DEMO-300: " + "; ".join(errors))


def _alignment(recipe, layout, size, design):
    grid = InspectionGrid({}, layout)
    sites = [list(grid.corner(7, 6)), list(grid.corner(21, 18))]
    scores = simulated_alignment_candidate_scores(3, DEFAULT_ALIGNMENT_QUALITY_TARGETS)
    quality = evaluate_alignment_quality(scores, DEFAULT_ALIGNMENT_QUALITY_TARGETS)
    if not quality["qualified"]:
        raise ValueError("Wafer alignment did not meet quality targets.")
    images = []
    for n, ((x, y), offset) in enumerate(zip(sites, ((-7, 6), (7, -6))), 1):
        u, v = die_rect(*offset)[:2]
        images.append(dict(x=x, y=y, name=f"Die corner {n}", mode="DF", photo_rect=[u-25, v-25, 50, 50]))
    summary = {key: "    ".join(str(v) for v in row.values() if v is not None)
               for key, row in scores.items()}
    summary.update(type="DF", mode="DF", features=summary["feature"], df_scores="Align    X Reg    Y Reg")
    recipe["alignment"].update(site_coordinates=sites, site_images=[im["name"] for im in images],
                               alignment_site_images=images, quality_scores=scores, quality_result=quality,
                               scores={"180": summary})
    recipe["orientation_setups"] = {"180": dict(alignment=deepcopy(recipe["alignment"]), wafer_map=deepcopy(layout))}
    dbb = recipe["dbb"]
    dbb.update(strategy="Manual", rotation=0, rdf_device=recipe["device"], die_size_um=size, design_pitch_width_um=size[0],
               design_pitch_height_um=size[1], dbc_library="PUMA_DEMO_DBB", process_layers=["Metal-1"],
               rdf_sites=[[0., 0.], list(size)], low_mag_sites=[grid.corner(*grid.origin), grid.corner(15, 13)],
               high_mag_sites=[grid.corner(*grid.origin), grid.corner(15, 13)])
    t = alignment_transform(dbb, layout["die_corner_stage"])
    dbb["transform"] = [t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy()]
    _check(validate_design_registration(dbb) + validate_dbb_setup(dbb))
    record = read_npca(design / "PUMA-DEMO-300.v1.0.p.mcarlf")
    record["registration"] = deepcopy(dbb)
    record["registration"].update(rdf_file=record["path"], inspection_layer=record["step"])
    recipe["npca_files"] = [record]


def _group(name, kind, region, areas, **extra):
    return dict(name=name, kind=kind, threshold=region, areas=areas, show=True,
                enabled=True, registered=True, verified=True, status="OK", **extra)


def _image_targets(test, recipe, groups):
    state = test["nano_point_templates"]
    state.update(defect_source=recipe["defect_data"]["name"], photo_rect=die_rect(), reference_die=[0, 0])
    die = photo_die(state)
    grid = InspectionGrid({}, recipe["wafer_map"])
    defects = import_klarf_text(Path(recipe["defect_data"]["path"]).read_text(encoding="utf8"))["defects"]
    for defect in defects:
        col, row, u, v = grid.recipe_position(defect["x"], defect["y"])
        dx, dy = grid.indices(col, row)
        if not grid.eligible(col, row) or (dx, dy) != (defect["die_x"], defect["die_y"]):
            raise ValueError("KLARF die index does not match the photo map.")
        if defect["id"] not in (4, 7):
            continue
        neighbor = photo_die(dict(photo_rect=die_rect(dx, dy)))
        defect.update(die_pixel=[round(u*512), round(v*512)], has_image=True)
        template = imported_template(len(state["templates"])+1, [], defect)
        template.update(grabbed_patch=grab_die_patch(neighbor, template),
                        grabbed_reference=grab_die_patch(die, template),
                        group_created=True, search_threshold=.98)
        state["templates"].append(template)
    search = build_search_recipe(state)
    for template, target in zip(state["templates"], search["templates"]):
        sites = search_template(template, die, target)
        if not sites:
            raise ValueError("Photo template not found in its own reference die.")
        name = "CA_" + template["name"]
        template.update(poi_sites=sites, poi_matches=[s["pixel"] for s in sites],
                        confidence=max(s["score"] for s in sites), uniqueness=round(1/len(sites), 4),
                        linked_care_area=name)
        groups.append(image_care_group(template, name, "R3"))
    state.update(valid=True, images_grabbed=True, poi_search_complete=True, tbi_poi_search_recipe=search)
    build_run_recipe(state, groups)


def _areas(test, recipe, size, filtered):
    care = test["care_areas"]
    care.update(die_size_um=size, photo_rect=die_rect(), selected_die=[0, 0], care_area_opacity=45,
                border=dict(x=4.87, y=3.64), expansion_order=["R1", "R2", "R3"])
    care["thresholds"] = [
        dict(name=name, algorithm="HLAT", channels=[1, 2, 3], threshold=level, minimum_size=.12,
             region_type=kind)
        for name, level, kind in (("R1", 45, "Random"), ("R2", 40, "Array"), ("R3", 36, "Random"))
    ]
    test["sensitivity"] = default_sensitivity_state(["R1", "R2", "R3"])
    search, block = [.43, .08, .48, .8], [.43, .08, .16, .20]
    breaks = generate_page_break_groups(search, block)
    parents = [g["name"] for g in breaks]
    groups = [
        _group("Logic", "CA", "R1", [[.055, .065, .30, .865]], pda_care_area=True),
        _group("Logic_Derived", "Derived", "R3", [], derived_operation="grow_shrink",
               parents=["Logic"], margins=[.01]*4),
        _group("ACA", "ACA", "R2", [search], search_area=search, training_area=block,
               use_test_optics=True, skip_fourier_filter=not filtered),
        *breaks,
        _group("Scribe keepout", "DCA", "Do Not Inspect", [[.365, .03, .025, .94]], do_not_inspect=True),
        _group("Entire Die", "CA", "R1", [[0, 0, 1, 1]], entire_die=True),
    ]
    # Intersections take priority over the enclosing array and design rectangles.
    intersection = _group("_".join(parents) + "_Intersect", "Derived", "R3", [],
                          derived_operation="intersection", parents=parents)
    if filtered:
        record = recipe["npca_files"][0]
        for name, data in record["steps"][record["step"]].items():
            group = _group(name, NP_DESIGN, "R3", [], source=record["path"],
                           npca_path=record["path"], inspection_step=record["step"])
            group.update(deepcopy(data))
            groups.insert(0, group)
        sync_npca_groups(groups, [record])
        for group in groups:
            if group.get("npca_path"):
                group.update(verified=True, status="OK")
    else:
        _image_targets(test, recipe, groups)
    groups.insert(0, intersection)
    refresh_derived_groups(groups)
    care["groups"] = groups
    test["cag_report"] = list(coverage_rows(generate_rtcm(care)))


def _train(test, layout, size, filtered):
    care = test["care_areas"]
    light = test["light_training"]
    sweep = focus_sweep(test["focus_offset"], .05, light["channels"])
    test["focus_offset"] = round(max(sweep)[1], 3)
    if filtered:
        test["focus_mode"] = "Active Die"
        ff = test["fourier"]
        ff.update(training_die=[0, 0], photo_rect=die_rect(), boxes=[
            dict(name="Array 1", x=.49, y=.14, width=100/size[0], height=480/size[1],
                 channels=[1], die_size_um=size)])
        ff["options"]["use_test_optics"] = True
        _check(validate_fourier_state(ff))
        ff = train_fourier_state(ff, test_optics=fourier_test_optics(test), grid=InspectionGrid({}, layout))
        ff["analysis_valid"] = bool(ff["rod_scores"])
        test.update(fourier=ff, fourier_trained=ff["trained"])
    light.update(focus_offset_um=test["focus_offset"], focus_sweep=sweep,
                 sample_plan=dict(reference_die=[0, 0], edge_percent=0, edge_unit="microns"),
                 noise_box=[.46, .115, .10, .115], noise_box_group="ACA",
                 active_regions_enabled=filtered, active_regions=[[.08, .12, .20, .72]] if filtered else [],
                 focus_trained=True, sample_dies=[[-2, 0], [0, 0], [4, 0]])
    if not filtered:
        light.update(algorithm="Legacy Light Training", capture_noise_box_image=False)
    simulate_light_training(light, care, layout)
    _check(validate_light_training_state(light, test["focus_mode"], care, size, layout))
    samples = sample_regions([photo_die(care, i) for i in (1, 2, 3)], _light_regions(care), care)
    responses = sample_responses(light["sample_dies"], layout)
    light["histogram_tails"] = []
    for sample, channel in zip(samples, light["channels"]):
        # Recheck the measured upper tail, including each die response. The
        # Legacy normal approximation can clip a small, bright photo region.
        for _ in range(100):
            _, tails = analyze_regions(sample, channel, False, responses, light["high_endpoint"])
            if all(v is not None and v <= light["density"] for v in tails.values()):
                break
            channel["light_level"] = round(channel["light_level"] * .99, 2)
        else:
            raise ValueError("Light histogram cannot meet the requested density.")
        light["histogram_tails"].append(tails)
    _apply_light_training(test, light)
    plan = test["sample_plan"]
    plan["selected_count"] = sum(1 for _ in InspectionGrid(plan, layout).cells(inspected=True))


def _segment(test):
    state = test["segmentation"]
    for i, (x, y) in enumerate(((.305, .44), (.67, .53), (.165, .185)), 1):
        state["sites"].append(dict(x=x, y=y, photo_rect=die_rect(), grabbed=True, image_id=f"SEG-{i:03d}"))
    for index, kind in enumerate(("Median", "Projection", "Median-Edge")):
        channels = []
        for number in (1, 2, 3):
            image = site_image(state["sites"][index], number)
            profile = SegmentProfile()
            profile.analyze_image(image)
            profile.segmentation_type = kind + " Based Segmentation"
            if kind == "Median":
                level = median(v for v, n in enumerate(profile.histogram) for _ in range(n))
                breaks = [dict(axis="Histogram", position=round(level/255, 3), group=0)]
            else:
                breaks = [dict(axis=axis, position=profile.strongest_transition(axis), group=i)
                          for i, axis in enumerate(("X", "Y"))]
            channels.append(dict(type=profile.segmentation_type, breaks=breaks, source="Own Channel", dilation=0))
        state["regions"][f"R{index+1}"] = dict(channels=channels)
    box = [.48, .32, .32, .48]
    record = dict(enabled=True, box_count=1, pattern_type="Auto", image_box=box)
    measure_sdi_record(record, analyze_box(test["care_areas"], box))
    state["sdi"].update(photo_rect=die_rect(), groups={"ACA": record}, image_box=box,
                        measured=True)
    for region in test["care_areas"]["thresholds"]:
        hlat = test["sensitivity"]["regions"][region["name"]]["algorithms"]["HLAT"]
        for channel, segments in zip(hlat["channels"], hlat["segments"]):
            channel["Threshold"] = region["threshold"]
            for settings in segments.values():
                settings["Threshold"] = region["threshold"]
    if test["run_single_die"]:
        # The demo's measured ACA belongs to the array region R2.
        primary = test["sensitivity"]["regions"]["R2"]["single_die_inspection"]["primary"]
        primary["run_sdi"] = True
        for channel in primary["channels"]:
            for segment in channel["segments"]:
                segment["run"] = True
    state["valid"] = True


def configure_photo_recipe(recipe, design):
    layout = recipe["wafer_map"] = photo_map()
    size = [layout["die_pitch_width"], layout["die_pitch_height"]]
    _alignment(recipe, layout, size, design)
    for index, test in enumerate(recipe["tests"]):
        filtered = index == 0
        test.update(mode="Mixed" if filtered else "Random", save_feature_vectors=True,
                    run_single_die=filtered, run_nef=filtered, run_unsupervised_grouping=not filtered)
        if filtered:
            classifier = normalize_classifier(dict(name="PUMA Demo NEF", type="ST-NEF", enabled=True))
            test["nef"].update(setup_name="PUMA Demo", classifiers=[classifier])
        else:
            test.update(run_ido=True, ido_classifier=normalize_classifier(
                dict(name="PUMA Demo iDO", type="iDO", enabled=True)))
        _areas(test, recipe, size, filtered)
        _train(test, layout, size, filtered)
        _segment(test)
        _check(validate_test(test))
        test["status"] = "Valid"
    wpp = recipe["wafer_post_processing"]
    for operation in wpp["operations"]:
        operation["enabled"] = operation["name"] in ("Venn", "Clustering")
    _check(validate_lot_plan(recipe["lot_plan"]) + validate_wpp(wpp, len(recipe["tests"])))
    _check(machine_setup_errors(recipe, recipe["run_setup"]["selected_tests"]))
    _check(validate_run_setup(recipe["run_setup"], recipe))
    recipe.update(test_setup_valid=True, lot_plan_valid=True, status="Valid",
                  comments="Simulator only. Map and RGB crops from silicon_wafer.jpg, scaled assuming 300 mm.")

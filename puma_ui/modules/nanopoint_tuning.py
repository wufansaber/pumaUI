"""NanoPoint lot summaries and per-target sensitivity settings shared by Run and Review."""

from collections import Counter
from math import isfinite


def update_reported_counts(result):
    executions = result.get("nanopoint_execution") or []
    if not executions:
        return
    counts = Counter((d.get("npi_test", d.get("test")), d["npi_template"])
                     for d in result["defects"] if d.get("npi_template"))
    for execution in executions:
        execution["reported_counts"] = {
            name: counts[execution["test"], name] for name in execution["counts"]
        }


def measured(defect):
    if not defect.get("npi_template") or defect.get("npi_target_id") is None:
        return False
    return all(isinstance(v, (float, int)) and isfinite(v) and v >= 0
               for v in (defect.get("signal"), defect.get("npi_noise")))


def passing(defect, multiplier):
    return defect["signal"] > multiplier * defect["npi_noise"]


def calculate_multiplier(samples):
    """Largest 0.1 step retaining every marked example, or all examples if unmarked."""
    selected = [d for d in samples if d.get("marked")] or samples
    limiting = [d for d in selected if d["npi_noise"] > 0]
    if not limiting or any(d["signal"] <= 0 for d in selected):
        return None
    weakest = min(limiting, key=lambda d: d["signal"] / d["npi_noise"])
    return next((i / 10 for i in range(1000, 0, -1) if passing(weakest, i / 10)), None)


def sample_histogram(samples):
    """Bin signal/noise on the same scale as the multiplier. Separate zero-noise sites."""
    ratios = [d["signal"] / d["npi_noise"] for d in samples if d["npi_noise"]]
    step = max(1, int(min(100, max(ratios, default=0)) * 10 / 8) + 1)
    bins = [0] * 8
    for ratio in ratios:
        bins[min(7, int(min(100, ratio) * 10 / step))] += 1
    counts = {f"{i * step / 10:g}" + ("+" if i == 7 else ""): n for i, n in enumerate(bins)}
    if len(ratios) < len(samples):
        counts["Noise 0"] = len(samples) - len(ratios)
    return counts


def tuning_regions(result):
    """An original template and its flips belong to one region, even when names coincide across tests."""
    regions = {}
    for execution in result.get("nanopoint_execution", []):
        for region in execution.get("regions", []):
            key = execution["test"], str(region["target_id"])
            regions[key] = dict(region, samples=[])
    for defect in result.get("defects", []):
        if not measured(defect):
            continue
        key = defect.get("npi_test") or defect.get("test", "Test 1"), str(defect["npi_target_id"])
        regions.setdefault(key, dict(name=defect["npi_template"], target_id=key[1],
                                    group=defect.get("care_area_group", ""),
                                    multiplier=defect.get("npi_noise_multiplier", 3.), samples=[]))
        regions[key]["samples"].append(defect)
    return regions


def apply_region_values(recipe, values):
    """Write only the edited regions, keeping the global fallback and other algorithms intact."""
    for test in recipe.get("tests", []):
        updates = values.get(test.get("name", "Test 1"), {})
        state = test.get("nano_point_templates") or {}
        for settings in (state, state.get("tbi_run_recipe") or {}):
            for index, target in enumerate(settings.get("templates", []), 1):
                key = str(target.get("target_id", index))
                edit = updates.get(key)
                if edit and edit["name"] == target.get("name") and .1 <= edit["value"] <= 100:
                    target["noise_multiplier"] = edit["value"]

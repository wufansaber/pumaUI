"""One independent test sampling snapshot per recipe, including legacy plans."""

from copy import deepcopy


MASTER_NAME = "Master Sample Plan"
TEST_LOCAL_PLANS = ("vi_sample_plan", "storage_sample_plan")


def sample_plan_snapshot(plan):
    """Copy transferable settings for either a master or the Tests clipboard."""
    # VI and storage belong to the target test. Recompute counts on its wafer map.
    return deepcopy({
        key: value for key, value in plan.items()
        if key not in ("master_plans", *TEST_LOCAL_PLANS, "selected_count", "loaded_from_master")
    })


def stored_master(plans):
    """Prefer the main-screen slot, then the last named plan from older More dialogs."""
    if not isinstance(plans, dict):
        return None
    for key in (MASTER_NAME, *reversed(plans)):
        plan = plans.get(key)
        if isinstance(plan, dict) and plan:
            return plan
    return None


def recipe_master(tests, saved=None):
    if isinstance(saved, dict) and saved:
        return sample_plan_snapshot(saved)
    for test in tests or ():
        plan = stored_master((test.get("sample_plan") or {}).get("master_plans"))
        if plan:
            return sample_plan_snapshot(plan)
    return None

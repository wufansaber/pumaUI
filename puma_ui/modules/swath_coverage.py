"""Swath selection in scan order. Both row and swath offsets start at zero."""

from fractions import Fraction


COVERAGE_CHOICES = (100, 50, 25, 12)
COVERAGE_BASES = ("Die Based", "Reticle Based")


def coverage_setting(value):
    percent = 100 if value in (None, "") else float(value)
    return 12 if percent == 12.5 else percent


def coverage_fraction(value):
    """The Tests grid labels one eighth as 12. Retain older custom percentages."""
    percent = coverage_setting(value)
    return Fraction(1, 8) if percent == 12 else Fraction(str(percent)) / 100


class SwathSchedule:
    def __init__(self, test, layout, grid):
        plan = test.get("sample_plan") or {}
        self.percent = coverage_setting(plan.get("coverage", test.get("coverage", 100)))
        self.fraction = coverage_fraction(self.percent)
        self.basis = plan.get("coverage_basis", "Die Based")
        self.grid = grid
        self.height = 1
        if self.basis == "Reticle Based" and layout.get("reticle_qualification") is not False:
            self.height = max(1, int(layout.get("reticle_size_height") or grid.reticle[1]))
        self.swaths_per_die = int(plan.get("swaths_per_die") or layout.get("swaths_per_die") or 0)
        self.first_swath = 1
        self.first_row = 1
        self.named_swaths = {}
        self.phases = {}
        if self.fraction < 1 and grid.defined:
            # Anchor phases to inspected rows, including rows without any detected defects.
            # The reference die sits on the bottom row of its reticle.
            groups = {}
            for row in range(grid.rows):
                if any(grid.eligible(col, row) and grid.mode(col, row) != "Do Not Inspect"
                       for col in range(grid.columns)):
                    group = (row - grid.reference[1] - 1) // self.height
                    self.phases[row] = groups.setdefault(group, len(groups))

    def observe(self, defect):
        """Recognize zero-based legacy records and non-numeric swath labels."""
        if self.fraction >= 1:
            return
        if defect.get("die_y") in (0, "0"):
            self.first_row = 0
        raw = defect.get("swath")
        if raw not in (None, ""):
            try:
                if int(raw) == 0:
                    self.first_swath = 0
            except (TypeError, ValueError):
                self.named_swaths.setdefault(raw, len(self.named_swaths))

    def includes(self, defect):
        if self.fraction >= 1:
            return True
        grid = self.grid
        raw = defect.get("swath")
        has_swath = raw not in (None, "")
        local_y = None
        if "x" in defect and "y" in defect and (grid.defined or not has_swath or "die_y" not in defect):
            _, row, _, local_y = grid.recipe_position(float(defect["x"]), float(defect["y"]))
        elif grid.defined:
            row = grid.origin[1] - int(defect.get("die_y", 0))
        else:
            row = int(defect.get("die_y", self.first_row)) - self.first_row
        phase = self.phases.get(row, row // self.height)

        if has_swath:
            swath = self.named_swaths[raw] if raw in self.named_swaths else int(raw) - self.first_swath
            if self.swaths_per_die:
                swath %= self.swaths_per_die
        elif local_y is not None:
            # Simulated sites have coordinates but no instrument swath ID. Use
            # eight equal bands per die unless a swath count was supplied.
            swath = int(local_y * (self.swaths_per_die or 8))
        else:
            # Legacy synthetic records lack both coordinates and swath IDs.
            swath = int(defect.get("scan_defect_id", defect.get("id", 1))) - 1
        return (swath - phase) % self.fraction.denominator < self.fraction.numerator

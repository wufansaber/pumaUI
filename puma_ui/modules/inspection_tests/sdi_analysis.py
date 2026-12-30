"""Single-die simulator. Both the image residual and plot use the same measured lags."""
from math import sqrt
from statistics import mean

from ...photo_wafer import photo_die
from ...qt_compat import QImage, QRectF, Qt
from ...simulation_imaging import simulated_die_image
from .nanopoint_search import _rows


def pixel_box(box):
    x, y, w, h = box[:4]
    left, top = [min(511, max(0, round(v*512))) for v in (x, y)]
    return QRectF(left, top, max(1, min(512, round((x+w)*512))-left),
                  max(1, min(512, round((y+h)*512))-top)).toRect()


def channel_image(state, rect, channel):
    die = photo_die(state, channel) or simulated_die_image(channel)
    crop = die.copy(rect)
    if max(rect.width(), rect.height()) > 128:
        crop = crop.scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return crop


def correlations(lines):
    """Pearson NCC at each lag over pairs of overlapping samples. Ignore DC offset."""
    lines = lines[::max(1, len(lines)//12)]
    values = [0.]
    for lag in range(1, len(lines[0])//2 + 1):
        a = b = aa = bb = ab = n = 0
        for line in lines:
            for i, j in zip(line, line[lag:]):
                a += i
                b += j
                aa += i*i
                bb += j*j
                ab += i*j
                n += 1
        denom = sqrt((n*aa-a*a)*(n*bb-b*b))
        values.append((n*ab-a*b)/denom if denom else 0.)
    # The shoulder around zero is not a repeating structure.
    peaks = [i for i in range(2, len(values)-1)
             if values[i] > max(0, values[i-1]) and values[i] >= values[i+1]]
    peak = max(peaks, key=values.__getitem__, default=0)
    return values, peak


class CellAnalysis:
    def __init__(self, image, rect, size):
        self.image = image
        rows = _rows(image)
        self.curves = [correlations(rows), correlations(list(zip(*rows)))]
        self.scales = [size[0]*rect.width()/(512*image.width()),
                       size[1]*rect.height()/(512*image.height())]
        self.scores = [values[peak] for values, peak in self.curves]

    def processed(self, axis):
        """Absolute residual against a neighboring cell along the measured axis."""
        lag = self.curves[axis][1]
        if not lag:
            return None
        rows = _rows(self.image)
        dx, dy = (0, lag) if axis else (lag, 0)
        result = QImage(self.image.size(), QImage.Format_RGB32)
        for y, row in enumerate(rows):
            other = rows[y-dy if y >= dy else y+dy]
            for x, val in enumerate(row):
                diff = abs(val-other[x-dx if x >= dx else x+dx])
                result.setPixel(x, y, 0xff000000 | (0x010101 * diff))
        return result


def analyze_box(state, box, images=None):
    rect = pixel_box(box)
    if images is None:
        images = (channel_image(state, rect, ch) for ch in (1, 2, 3))
    return [CellAnalysis(image, rect, state["die_size_um"]) for image in images]


def box_results(record, count):
    results = list(record.get("box_results") or [])[:count]
    fields = ("feature_scores", "feature_score", "cell_pitch_x", "cell_pitch_y",
              "axis", "detected_pattern_type")
    if (not results and not record.get("needs_regrab") and record.get("feature_score") is not None
            and all(k in record for k in fields)):
        # Before multi-box support, only the first measurement was stored.
        results.append({k: record[k] for k in fields})
    return results + [None]*(count-len(results))


def measure_sdi_record(record, images):
    strength = [mean(img.scores[i] for img in images) for i in range(2)]
    forced = {"Force Horizontal": 0, "Force Vertical": 1}
    axis = forced.get(record.get("pattern_type"), int(strength[1] > strength[0]))
    scores = [round(100*img.scores[axis], 1) for img in images]
    detected = ("Horizontal", "Vertical")[axis] if max(scores) or record.get("pattern_type") in forced else "Unknown"
    if record.get("pattern_type") not in forced and min(strength) > .75:
        detected = "Array"
    record.update(feature_scores=scores, feature_score=max(scores), detected_pattern_type=detected,
                  needs_regrab=False, axis=axis, minimum_consistency=None)
    for i, key in enumerate(("cell_pitch_x", "cell_pitch_y")):
        best = max(images, key=lambda img: img.scores[i])
        record[key] = round(best.curves[i][1] * best.scales[i], 3)


def summarize_boxes(record):
    """Combine per-box measurements without reprocessing unchanged crops."""
    results = record["box_results"]
    scores = [round(mean(values), 1) for values in zip(*(b["feature_scores"] for b in results))]
    best = max(results, key=lambda b: b["feature_score"])
    record.update(feature_scores=scores, feature_score=max(scores), needs_regrab=False,
                  axis=best["axis"], detected_pattern_type=best["detected_pattern_type"],
                  minimum_consistency=None)
    ratios = []
    for axis, key in enumerate(("cell_pitch_x", "cell_pitch_y")):
        pitches = [b[key] for b in results]
        record[key] = round(mean(pitches), 3)
        if len(results) > 1 and (axis == best["axis"] or best["detected_pattern_type"] == "Array"):
            # Simulator metric: the worst pairwise pitch agreement on a repeating axis.
            ratios.append(min(pitches)/max(pitches) if max(pitches) else 0.)
    if ratios:
        record["minimum_consistency"] = round(min(ratios), 3)


def image_boxes(record, group, legacy_box):
    """Respect manually saved crops. Start new groups with one box per rectangle."""
    if record.get("image_boxes"):
        return [list(box[:4]) for box in record["image_boxes"]]
    if record.get("image_box"):
        return [list(record["image_box"])]
    areas = group.get("areas", [])
    if not areas or (legacy_box and record.get("feature_score") is not None):
        return [list(legacy_box or [.2, .2, .35, .35])]
    return [list(area[:4]) for area in areas]

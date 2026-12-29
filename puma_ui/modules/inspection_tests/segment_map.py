"""Signal thresholds and interval groups shared by both segmentation editors."""
from bisect import bisect_right
from copy import deepcopy
from statistics import median

from ...qt_compat import QImage, QPointF


GROUP_COLORS = ("#ff6060", "#35e13b", "#b264ef", "#36acf6", "#ffa037", "#3ad4cd", "#fa62bd", "#cacc22")
TYPES = ("Off", "Median Based Segmentation", "Projection Based Segmentation", "Median-Edge Based Segmentation")
OWN = "Own Channel"


def source_index(channels, target, value=None):
    """Own Channel and an explicit self-reference are equivalent in older recipes."""
    if value is None:
        value = channels[target].get("source", OWN)
    if value == OWN:
        return target
    return next((i for i in range(len(channels)) if value == f"Channel {i+1}"), None)


def source_error(channels, target, value):
    source = source_index(channels, target, value)
    if source is None:
        return "invalid source channel"
    if source == target:
        return ""
    kind = channels[target].get("type")
    if kind not in TYPES[2:]:
        return "cross-channel segmentation requires PBS or MEBS"
    origin = channels[source]
    if origin.get("type", "Off") == "Off" or not origin.get("breaks"):
        return "source channel has no segmentation grid"
    if origin["type"] != kind:
        return "source and target must use the same Segmentation Type"
    if source_index(channels, source) != source:
        return "the source must use its own segmentation grid"
    for i in range(len(channels)):
        if i != target and source_index(channels, i) not in (i, source):
            return "only one shared source channel is allowed per region"
    return ""


def configure_sources(combo, channels, target):
    previous = combo.blockSignals(True)
    combo.clear()
    combo.addItem(OWN)
    for i in range(len(channels)):
        if i == target:
            continue
        label = f"Channel {i+1}"
        combo.addItem(label)
        item = combo.model().item(combo.count()-1)
        reason = source_error(channels, target, label)
        item.setEnabled(not reason)
        item.setToolTip(reason)
    channel = channels[target]
    current = channel.get("source", OWN)
    if source_index(channels, target) is None:
        combo.addItem(str(current))
        combo.model().item(combo.count()-1).setEnabled(False)
    combo.setCurrentText(OWN if source_index(channels, target) == target else current)
    combo.setEnabled(channel.get("type") in TYPES[2:] or source_index(channels, target) != target)
    combo.setToolTip(source_error(channels, target, current) or
                     "Use a shared grid with this channel's own X and Y dilation.")
    combo.blockSignals(previous)


def effective_channel(channels, target):
    """A link leaves the target's own grid intact and borrows only the source grid."""
    channel = channels[target]
    source = source_index(channels, target)
    if source == target or source is None:
        return channel
    origin = channels[source]
    return dict(channel, breaks=deepcopy(origin.get("breaks", [])),
                segment_groups=deepcopy(origin.get("segment_groups")))


def validate_segmentation_regions(regions) -> list[str]:
    errors = []
    for region_name, region in (regions or {}).items():
        channels = list(region.get("channels") or [])
        active_types = {
            channel.get("type", "Off")
            for channel in channels
            if channel.get("type", "Off") != "Off"
        }
        if len(active_types) > 1:
            errors.append(f"{region_name}: all enabled channels must use one Segmentation Type")
        for channel_index, channel in enumerate(channels, start=1):
            segmentation_type = channel.get("type", "Off")
            breaks = list(channel.get("breaks") or [])
            if segmentation_type == "Off" and breaks:
                errors.append(f"{region_name} Channel {channel_index}: Off channels cannot contain breaks")
                continue
            if segmentation_type == "Median Based Segmentation":
                invalid_axes = [item for item in breaks if item.get("axis") != "Histogram"]
            elif segmentation_type in {
                "Projection Based Segmentation",
                "Median-Edge Based Segmentation",
            }:
                invalid_axes = [item for item in breaks if item.get("axis") not in {"X", "Y"}]
            else:
                invalid_axes = []
            if invalid_axes:
                errors.append(
                    f"{region_name} Channel {channel_index}: break type does not match Segmentation Type"
                )
            groups = channel.get("segment_groups")
            if groups is not None and not invalid_axes:
                expected = (1 + sum(b["axis"] == "X" for b in breaks)) * (1 + sum(b["axis"] != "X" for b in breaks))
                if len(groups) != expected:
                    errors.append(f"{region_name} Channel {channel_index}: inconsistent segment grid")
            else:
                groups = [0] + [int(item.get("group", 0)) for item in breaks]
            if groups and not valid_groups(groups):
                errors.append(
                    f"{region_name} Channel {channel_index}: Segment Group IDs must be consecutive from 0 through at most 7"
                )
            reason = source_error(channels, channel_index-1, channel.get("source", OWN))
            if reason:
                errors.append(f"{region_name} Channel {channel_index}: {reason}")
    return errors


class SegmentMap:
    """Row-major from bottom left. X projection thresholds are horizontal, Y vertical."""
    def __init__(self, channel):
        self.channel = channel
        self.breaks = channel["breaks"]
        self.horizontal = sorted((b["position"], i) for i, b in enumerate(self.breaks) if b["axis"] == "X")
        self.vertical = sorted((b["position"], i) for i, b in enumerate(self.breaks) if b["axis"] != "X")
        self.x = [p for p, _ in self.vertical]
        self.y = [p for p, _ in self.horizontal]
        self.width = len(self.x) + 1
        self.height = len(self.y) + 1
        groups = channel.get("segment_groups")
        if groups is None or len(groups) != self.width * self.height:
            # Older recipes only stored a group on each break. Keep their
            # high-side assignments, with the original base interval in G0.
            columns = [0] + [int(self.breaks[i].get("group", 0)) for _, i in self.vertical]
            rows = [0] + [int(self.breaks[i].get("group", 0)) for _, i in self.horizontal]
            groups = [max(r, c) for r in rows for c in columns]
        self.groups = list(groups)

    def cells(self):
        xs, ys = [0, *self.x, 1], [0, *self.y, 1]
        for row in range(self.height):
            for col in range(self.width):
                yield row*self.width+col, xs[col], 1-ys[row+1], xs[col+1]-xs[col], ys[row+1]-ys[row]

    def high_side(self, index):
        for axis, stride in ((self.horizontal, self.width), (self.vertical, 1)):
            for n, (_, i) in enumerate(axis, 1):
                if index == i:
                    return n * stride
        raise IndexError(index)

    def store(self):
        self.channel["segment_groups"] = self.groups
        for i, item in enumerate(self.breaks):
            item["group"] = self.groups[self.high_side(i)]

    def insert(self, axis, position=None, *, cell=-1):
        # Split the selected band, or the widest remaining band if none was selected.
        cuts = self.y if axis == "X" else self.x
        if position is None:
            bands = list(zip([0, *cuts], [*cuts, 1]))
            if cell >= 0:
                row, col = divmod(cell, self.width)
                low, high = bands[row if axis == "X" else col]
            else:
                low, high = max(bands, key=lambda pair: pair[1]-pair[0])
            position = (low+high)/2
        position = round(position*4095)/4095 if axis == "Histogram" else round(position, 3)
        if not 0 < position < 1 or position in cuts:
            return False
        self.breaks.append(dict(axis=axis, position=position, group=0))
        self._resize(axis, bisect_right(cuts, position)+1, 1)
        return True

    def remove(self, index):
        item = self.breaks.pop(index)
        stride = self.width if item["axis"] == "X" else 1
        self._resize(item["axis"], self.high_side(index)//stride, -1)

    def _resize(self, axis, boundary, delta):
        updated = SegmentMap(self.channel)
        groups = []
        for row in range(updated.height):
            for col in range(updated.width):
                n = row if axis == "X" else col
                if delta > 0 and n == boundary:
                    groups.append(0)
                    continue
                offset = delta if n >= boundary else 0
                old = row*self.width + col - offset*(self.width if axis == "X" else 1)
                groups.append(self.groups[old])
        if delta < 0:
            remaining = sorted(set(groups))
            groups = [remaining.index(g) for g in groups]
        updated.groups = groups
        updated.store()

    def limits(self, index):
        item = self.breaks[index]
        cuts = self.y if item["axis"] == "X" else self.x
        i = cuts.index(item["position"])
        return (cuts[i-1] if i else 0, cuts[i+1] if i+1 < len(cuts) else 1)

    def classify(self, profile):
        if self.channel["type"] == TYPES[1]:
            return [[None if v is None else self.groups[bisect_right(self.x, v/255)]
                     for v in row] for row in profile.medians]
        cols, rows = profile.signals(self.channel)
        columns = [bisect_right(self.y, v)*self.width if v is not None else 0 for v in cols]
        offsets = [bisect_right(self.x, v) if v is not None else 0 for v in rows]
        return [[self.groups[base+offset] for base in columns] for offset in offsets]


def valid_groups(groups):
    return bool(groups) and set(groups) == set(range(len(set(groups)))) and max(groups) <= 7


def dilate(values, distance):
    """Max expands the bright side, min expands the dark side. Never cross masked gaps."""
    op = max if distance > 0 else min
    for _ in range(abs(distance)):
        values = [None if v is None else op(k for k in values[max(0, i-1):i+2] if k is not None)
                  for i, v in enumerate(values)]
    return values


class SegmentProfile:
    def analyze_image(self, image, mask=None):
        self.image = image
        gray = image.convertToFormat(QImage.Format_Grayscale8)
        width, height = gray.width(), gray.height()
        rows = [[gray.pixel(x, y) & 255 if mask is None or mask.contains(QPointF(x, y).toPoint()) else None
                 for x in range(width)] for y in range(height)]
        self.histogram = [0] * 256
        self.medians = []
        for y, row in enumerate(rows):
            filtered = []
            for x, value in enumerate(row):
                if value is not None:
                    value = round(median(v for line in rows[max(0, y-1):y+2]
                                         for v in line[max(0, x-1):x+2] if v is not None))
                    self.histogram[value] += 1
                filtered.append(value)
            self.medians.append(filtered)
        self.projections, self.edges = {}, {}
        for axis, lines in (("X", zip(*rows)), ("Y", rows)):
            samples = [[v for v in line if v is not None] for line in lines]
            self.projections[axis] = [sum(line) if line else None for line in samples]
            self.edges[axis] = [median(line) if line else None for line in samples]

    def signal(self, axis, kind):
        if kind == TYPES[3]:
            values, scale = self.edges[axis], 255
        else:
            values = self.projections[axis]
            scale = 255 * len(self.projections["Y" if axis == "X" else "X"])
        return [v/scale if v is not None else None for v in values]

    def signals(self, channel):
        return (dilate(self.signal("X", channel["type"]), int(channel.get("dilation_x", channel.get("dilation", 0)))),
                dilate(self.signal("Y", channel["type"]), int(channel.get("dilation_y", 0))))

    def estimate(self, axis):
        """Otsu split of this capture's projection, with a half-ramp border estimate."""
        signal = self.signal(axis, self.segmentation_type)
        samples = sorted(v for v in signal if v is not None)
        total, size = sum(samples), len(samples)
        best = partial = 0
        threshold, dilation = .5, 0
        for i, (left, right) in enumerate(zip(samples, samples[1:]), 1):
            partial += left
            if left == right:
                continue
            low, high = partial/i, (total-partial)/(size-i)
            variance = i*(size-i)*(low-high)**2
            if variance > best:
                best, threshold = variance, (left+right)/2
                slopes = [abs(a-b) for a, b in zip(signal, signal[1:])
                          if a is not None and b is not None and min(a, b) < threshold <= max(a, b)]
                dilation = min(64, round(max(0, (high-low)/median(slopes)-1)/2)) if slopes else 0
        return min(.999, max(.001, round(threshold, 3))), dilation

    def strongest_transition(self, axis):
        return self.estimate(axis)[0]

"""One stage position, in microns, shared by Camera Image and every wafer view.

The photograph is one complete wafer. Stage X increases to the right and stage Y
increases downward, matching the camera arrows: right is +X, up is -Y.
"""

from __future__ import annotations

_listeners: list = []
_position = (0.0, 0.0)
_busy = False
_diameter_um = 300000.0


def wafer_diameter_um() -> float:
    return _diameter_um


def set_wafer_diameter_um(value: float) -> None:
    global _diameter_um
    try:
        diameter = float(value)
    except (TypeError, ValueError):
        diameter = 300000.0
    _diameter_um = max(1000.0, diameter)


def wafer_radius_um() -> float:
    return wafer_diameter_um() / 2.0


def current_stage() -> tuple[float, float]:
    return _position


def subscribe(callback) -> None:
    if callback not in _listeners:
        _listeners.append(callback)


def unsubscribe(callback) -> None:
    try:
        _listeners.remove(callback)
    except ValueError:
        pass


def publish(x_value, y_value, origin=None, *, force=False) -> None:
    """Tell every other wafer and the camera about a new stage position."""
    global _position, _busy
    try:
        x_number = float(x_value)
        y_number = float(y_value)
    except (TypeError, ValueError):
        return
    if _busy:
        _position = (x_number, y_number)
        return
    if not force and abs(x_number - _position[0]) <= 0.0001 and abs(y_number - _position[1]) <= 0.0001:
        return
    _position = (x_number, y_number)
    _busy = True
    try:
        for listener in list(_listeners):
            if listener is origin:
                continue
            try:
                listener(x_number, y_number)
            except RuntimeError:
                unsubscribe(listener)
    finally:
        _busy = False


def follow_shared_stage(widget) -> None:
    """Redraw a wafer widget whenever the shared stage moves."""

    def listener(_x, _y, target=widget):
        try:
            target.update()
        except RuntimeError:
            unsubscribe(listener)

    widget._shared_stage_listener = listener
    subscribe(listener)


def screen_from_stage(stage_x, stage_y, center_x, center_y, radius_px):
    radius_um = max(wafer_radius_um(), 1.0)
    return (
        float(center_x) + float(stage_x) / radius_um * float(radius_px),
        float(center_y) + float(stage_y) / radius_um * float(radius_px),
    )


def stage_from_screen(screen_x, screen_y, center_x, center_y, radius_px):
    radius_um = max(wafer_radius_um(), 1.0)
    span = max(float(radius_px), 1.0)
    return (
        (float(screen_x) - float(center_x)) / span * radius_um,
        (float(screen_y) - float(center_y)) / span * radius_um,
    )

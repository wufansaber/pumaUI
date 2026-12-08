from __future__ import annotations

from datetime import datetime
from math import ceil
from time import monotonic
from typing import Callable, Optional

from ...qt_compat import QDialog, QHBoxLayout, QLabel, QPushButton, Qt, QTimer, QVBoxLayout


def semi_wafer_id(port: int, slot: int, when: datetime | None = None) -> str:
    """SEMI-style wafer ID: lot (year, quarter, batch) plus the wafer number.

    One load port shares a lot. The wafer number is that wafer's place in the
    lot, W01 through W25. The batch serial keeps each port's lot unique.
    Example shape: WAF-2026Q4-0481-W03.
    """
    moment = when or datetime.now()
    quarter = (moment.month - 1) // 3 + 1
    batch = 480 + int(port)
    wafer_number = max(1, min(25, int(slot)))
    return f"WAF-{moment.year}Q{quarter}-{batch:04d}-W{wafer_number:02d}"


def operation_status_text(phase: str, phase_elapsed: int, phase_ms: int) -> str:
    """Operator message for one transfer phase.

    Loading includes flat/notch find, then Wafer Center Find. The center-find
    message is the one shown while the slot is still marked Loading.
    """
    if phase == "Loading":
        if phase_elapsed < max(1, phase_ms) * 0.55:
            return "Loading a Wafer"
        return "Locating Wafer Center..."
    if phase == "Aligning":
        return "Aligning Wafer"
    if phase == "Unloading":
        return "Unloading a Wafer"
    return phase or "Wafer Operation"


class WaferOperationStatusDialog(QDialog):
    """Status window shown while a wafer is loading, centering, or unloading."""

    def __init__(self, on_cancel, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Status")
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.setFixedSize(420, 148)
        self._on_cancel = on_cancel
        self.setStyleSheet(
            "QDialog { background: #f4f0e4; font-family: Arial, Helvetica, sans-serif; font-size: 11px; }"
            "QPushButton { background: #e7e5dc; border: 1px solid #77736b; min-height: 24px; padding: 2px 12px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        self.message = QLabel("Loading a Wafer")
        self.message.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.message, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setFixedSize(96, 28)
        self.cancel_button.clicked.connect(self._cancel)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def show_message(self, text: str):
        self.message.setText(text)
        if not self.isVisible():
            self.show()
            self.raise_()

    def _cancel(self):
        if self._on_cancel:
            self._on_cancel()


class TimedWaferOperation:
    """Non-blocking wafer transfer timer with deterministic failure simulation."""

    MODES = ("Normal", "Timeout", "Transfer Exception")

    def __init__(
        self,
        owner,
        *,
        duration_ms: int = 10000,
        timeout_ms: int = 12000,
        tick_ms: int = 100,
        on_progress: Optional[Callable[[dict], None]] = None,
        on_active_changed: Optional[Callable[[bool], None]] = None,
    ):
        self.duration_ms = max(0, int(duration_ms))
        self.timeout_ms = max(self.duration_ms, int(timeout_ms))
        self.tick_ms = max(10, int(tick_ms))
        self.on_progress = on_progress
        self.on_active_changed = on_active_changed
        self.timer = QTimer(owner)
        self.timer.setInterval(self.tick_ms)
        self.timer.timeout.connect(self._tick)
        self.active = False
        self.operation = ""
        self.failure_mode = "Normal"
        self.elapsed_ms = 0
        self.last_outcome = "Idle"
        self.last_error = ""
        self._on_success = None
        self._on_failure = None
        self._started_at = 0.0

    def start(
        self,
        operation: str,
        *,
        failure_mode: str = "Normal",
        on_success: Optional[Callable[[], None]] = None,
        on_failure: Optional[Callable[[str, str], None]] = None,
    ) -> bool:
        if self.active:
            return False
        self.operation = operation
        self.failure_mode = failure_mode if failure_mode in self.MODES else "Normal"
        self.elapsed_ms = 0
        self._started_at = monotonic()
        self.last_outcome = "Running"
        self.last_error = ""
        self._on_success = on_success
        self._on_failure = on_failure
        self.active = True
        self._notify_active()
        self._notify_progress()
        if self.duration_ms == 0:
            if self.failure_mode == "Normal":
                self._complete()
            elif self.failure_mode == "Transfer Exception":
                self._fail("Transfer Exception", "WH-TRANSFER-001")
            else:
                self._fail("Timed Out", "WH-TIMEOUT-001")
        else:
            self.timer.start()
        return True

    def abort(self) -> bool:
        if not self.active:
            return False
        self._fail("Aborted", "WH-ABORT-001")
        return True

    def advance_for_test(self, milliseconds: int):
        """Advance deterministically without sleeping; used by UI workflow tests."""
        self.timer.stop()
        target = self.elapsed_ms + max(0, int(milliseconds))
        while self.active and self.elapsed_ms < target:
            self.elapsed_ms += min(self.tick_ms, target - self.elapsed_ms)
            self._evaluate()

    def snapshot(self) -> dict:
        limit = self.timeout_ms if self.failure_mode == "Timeout" else self.duration_ms
        remaining_ms = max(0, limit - self.elapsed_ms)
        progress = 100 if limit == 0 else min(100, int(self.elapsed_ms * 100 / limit))
        return {
            "active": self.active,
            "operation": self.operation,
            "phase": self._phase(),
            "elapsed_ms": self.elapsed_ms,
            "remaining_seconds": int(ceil(remaining_ms / 1000.0)),
            "progress": progress,
            "failure_mode": self.failure_mode,
            "outcome": self.last_outcome,
            "error": self.last_error,
        }

    def _tick(self):
        self.elapsed_ms = int((monotonic() - self._started_at) * 1000)
        self._evaluate()

    def _evaluate(self):
        if not self.active:
            return
        if (
            self.failure_mode == "Transfer Exception"
            and self.elapsed_ms >= max(self.tick_ms, int(self.duration_ms * 0.4))
        ):
            self._fail("Transfer Exception", "WH-TRANSFER-001")
            return
        if self.failure_mode == "Timeout" and self.elapsed_ms >= self.timeout_ms:
            self._fail("Timed Out", "WH-TIMEOUT-001")
            return
        if self.failure_mode == "Normal" and self.elapsed_ms >= self.duration_ms:
            self._complete()
            return
        self._notify_progress()

    def _phase(self) -> str:
        if self.operation == "load_align":
            ratio = self.elapsed_ms / max(1, self.duration_ms)
            if ratio < 0.6:
                return "Loading a Wafer"
            if ratio < 0.82:
                return "Locating Wafer Center"
            return "Aligning Wafer"
        if self.operation == "load":
            ratio = self.elapsed_ms / max(1, self.duration_ms)
            return "Loading a Wafer" if ratio < 0.75 else "Locating Wafer Center"
        if self.operation == "unload":
            return "Unloading a Wafer"
        return "Wafer Operation"

    def _complete(self):
        callback = self._on_success
        self.timer.stop()
        self.active = False
        self.elapsed_ms = self.duration_ms
        self.last_outcome = "Completed"
        self.last_error = ""
        self._notify_progress()
        self._notify_active()
        if callback:
            callback()

    def _fail(self, outcome: str, error_code: str):
        callback = self._on_failure
        self.timer.stop()
        self.active = False
        self.last_outcome = outcome
        self.last_error = error_code
        self._notify_progress()
        self._notify_active()
        if callback:
            callback(outcome, error_code)

    def _notify_progress(self):
        if self.on_progress:
            self.on_progress(self.snapshot())

    def _notify_active(self):
        if self.on_active_changed:
            self.on_active_changed(self.active)

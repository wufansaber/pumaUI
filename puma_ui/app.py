from __future__ import annotations

import sys

from .main_window import PumaMainWindow
from .interaction_guard import install_wheel_edit_guard
from .qt_compat import (
    QApplication,
    QColorDialog,
    QDialog,
    QEventLoop,
    QFileDialog,
    QPrintDialog,
    Qt,
)
from .startup_access import StartupKeyDialog
from . import theme


def install_unlocked_windows() -> None:
    """Show dialogs without freezing every other window.

    Callers can still wait for OK or Cancel. The event loop keeps running, and
    the rest of the application stays usable.
    """
    if getattr(QDialog, "_puma_unlocked_exec", False):
        return
    original_exec = QDialog.exec
    native_dialogs = (QFileDialog, QColorDialog, QPrintDialog)

    def unlocked_exec(self, *args, **kwargs):
        if isinstance(self, native_dialogs):
            return original_exec(self, *args, **kwargs)
        self.setWindowModality(Qt.NonModal)
        self.setModal(False)
        loop = QEventLoop()

        def finish(*_args):
            if loop.isRunning():
                loop.quit()

        self.finished.connect(finish)
        self.show()
        self.raise_()
        if not self.isVisible():
            self.finished.disconnect(finish)
            return int(self.result())
        loop.exec()
        try:
            self.finished.disconnect(finish)
        except RuntimeError:
            pass
        return int(self.result())

    QDialog.exec = unlocked_exec
    QDialog._puma_unlocked_exec = True


def main():
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("Puma 9980 UI Prototype")
    install_unlocked_windows()
    theme.install(app)
    install_wheel_edit_guard(app)
    startup_key = StartupKeyDialog()
    result = startup_key.exec() if hasattr(startup_key, "exec") else startup_key.exec_()
    if result != QDialog.Accepted:
        return 1
    window = PumaMainWindow()
    window.show()
    if hasattr(app, "exec"):
        return app.exec()
    return app.exec_()

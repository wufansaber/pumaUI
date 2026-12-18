from __future__ import annotations

try:
    from PySide6.QtCore import (
        QEasingCurve,
        QEvent,
        QEventLoop,
        QItemSelectionModel,
        QObject,
        QPointF,
        QPropertyAnimation,
        QRectF,
        QSize,
        QTimer,
        QUrl,
        Qt,
    )
    from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion, QTextDocument
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    from PySide6.QtWidgets import (
        QAbstractButton,
        QAbstractItemView,
        QApplication,
        QBoxLayout,
        QCheckBox,
        QComboBox,
        QColorDialog,
        QDialog,
        QDoubleSpinBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLayout,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMenu,
        QMenuBar,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QRadioButton,
        QScrollArea,
        QScrollBar,
        QSizePolicy,
        QSlider,
        QSplitter,
        QSpinBox,
        QStackedWidget,
        QStatusBar,
        QStyle,
        QStyledItemDelegate,
        QStyleOptionViewItem,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QTextEdit,
        QToolBar,
        QToolButton,
        QToolTip,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
        QWidgetAction,
    )

    QT_BINDING = "PySide6"
except ImportError as pyside_error:
    try:
        from PyQt5.QtCore import (
            QEasingCurve,
            QEvent,
            QEventLoop,
            QItemSelectionModel,
            QObject,
            QPointF,
            QPropertyAnimation,
            QRectF,
            QSize,
            QTimer,
            QUrl,
            Qt,
        )
        from PyQt5.QtGui import QBrush, QColor, QDesktopServices, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion, QTextDocument
        from PyQt5.QtPrintSupport import QPrintDialog, QPrinter
        from PyQt5.QtWidgets import (
            QAbstractButton,
            QAbstractItemView,
            QAction,
            QApplication,
            QBoxLayout,
            QCheckBox,
            QComboBox,
            QColorDialog,
            QDialog,
            QDoubleSpinBox,
            QFileDialog,
            QFrame,
            QGridLayout,
            QGroupBox,
            QHBoxLayout,
            QHeaderView,
            QLabel,
            QLayout,
            QLineEdit,
            QListWidget,
            QListWidgetItem,
            QMainWindow,
            QMenu,
            QMenuBar,
            QMessageBox,
            QProgressBar,
            QPushButton,
            QRadioButton,
            QScrollArea,
            QScrollBar,
            QSizePolicy,
            QSlider,
            QSplitter,
            QSpinBox,
            QStackedWidget,
            QStatusBar,
            QStyle,
            QStyledItemDelegate,
            QStyleOptionViewItem,
            QTableWidget,
            QTableWidgetItem,
            QTabWidget,
            QTextEdit,
            QToolBar,
            QToolButton,
            QTreeWidget,
            QToolTip,
            QTreeWidgetItem,
            QVBoxLayout,
            QWidget,
            QWidgetAction,
        )

        QT_BINDING = "PyQt5"
    except ImportError as pyqt_error:
        raise SystemExit(
            "Qt binding not found. Install one in conda env 'pumaui':\n"
            "  conda activate pumaui\n"
            "  pip install PySide6\n"
            "or\n"
            "  pip install PyQt5\n\n"
            f"PySide6 import error: {pyside_error}\n"
            f"PyQt5 import error: {pyqt_error}"
        ) from pyqt_error

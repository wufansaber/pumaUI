from ..qt_compat import QColor, QIcon, QPainter, QPen, QPixmap, Qt


def _starter_tree_pixmap(size=16):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#2f8f32"))
    radius = max(3, size // 5)
    painter.drawEllipse(size // 2 - radius, 1, radius * 2, radius * 2)
    painter.drawEllipse(2, size // 3, radius * 2, radius * 2)
    painter.drawEllipse(size - radius * 2 - 2, size // 3, radius * 2, radius * 2)
    painter.setBrush(QColor("#8a5a2b"))
    painter.drawRect(size // 2 - 1, size // 2, 3, size // 2 - 1)
    painter.end()
    return pixmap


def _starter_tree_icon():
    return QIcon(_starter_tree_pixmap(16))


def _delete_node_icon():
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(QPen(QColor("#c43737"), 2))
    painter.drawLine(4, 4, 12, 12)
    painter.drawLine(12, 4, 4, 12)
    painter.end()
    return QIcon(pixmap)


def _nuisance_bin_icon():
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(QPen(QColor("#666666"), 1))
    painter.setBrush(QColor("#d0d0d0"))
    painter.drawRect(3, 2, 10, 2)
    painter.drawRect(4, 5, 8, 9)
    painter.end()
    return QIcon(pixmap)


def _nn_classifier_icon():
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#3d62c3"))
    painter.drawEllipse(1, 1, 6, 6)
    painter.drawEllipse(8, 2, 6, 6)
    painter.drawRoundedRect(0, 8, 8, 7, 2, 2)
    painter.drawRoundedRect(7, 9, 8, 6, 2, 2)
    painter.end()
    return QIcon(pixmap)

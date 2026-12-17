"""IRIS editors shared by test setup, image display and optics selection."""

from ..machine_profile import IRIS_SETTINGS, iris_options
from ..qt_compat import QComboBox, QStyledItemDelegate, Qt


IRIS_RETRAIN = (
    "After an IRIS change, compare DOI and nuisance SNR. Review wafer rotation, "
    "illumination, polarization and pixel size. Retrain Light Level and Fourier Filter."
)


def set_iris_choices(combo, options, current):
    blocked = combo.blockSignals(True)
    combo.clear()
    for index, key in enumerate(options):
        combo.addItem(key)
        combo.setItemData(index, IRIS_SETTINGS[key], Qt.ToolTipRole)
    combo.setCurrentText(current if current in options else "OPEN")
    combo.blockSignals(blocked)
    combo.setToolTip(IRIS_RETRAIN)


class IrisDelegate(QStyledItemDelegate):
    """Use a constrained dropdown without changing the channel table snapshot format."""

    def __init__(self, table, pixel, angle):
        super().__init__(table)
        self.pixel, self.angle = pixel, angle
        table.setItemDelegateForColumn(4, self)
        pixel.currentTextChanged.connect(self.refresh)
        angle.currentTextChanged.connect(self.refresh)
        self.refresh()

    def options(self, row):
        return iris_options(self.pixel.currentText(), row, self.angle.currentText())

    def refresh(self):
        table = self.parent()
        for row in range(table.rowCount()):
            item = table.item(row, 4)
            if item.text() not in self.options(row):
                item.setText("OPEN")

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        set_iris_choices(combo, self.options(index.row()), index.data())
        combo.activated.connect(lambda: self.commitData.emit(combo))
        return combo

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data())

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText())

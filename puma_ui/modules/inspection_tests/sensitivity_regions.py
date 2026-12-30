"""Channel overview, regional algorithm matrix and CF2 editor for Sensitivity."""
from copy import deepcopy
from math import isfinite

from ...qt_compat import (
    QCheckBox, QColor, QComboBox, QDialog, QDoubleSpinBox, QGridLayout,
    QGroupBox, QHeaderView, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QRadioButton, QStyle, QStyledItemDelegate, QTabBar, QTableWidget, QTableWidgetItem, Qt, QVBoxLayout, QWidget,
)
from .sensitivity import (
    ALGORITHM_PARAMETERS, AUTOSENS_MODES, GAP_FIELDS, SECONDARY_ALGORITHMS, SensitivityDialog,
    _fusion_base_algorithm, region_flavors, set_algorithm_run,
)


def _cell(value="", *, enabled=None, fixed=False):
    item = QTableWidgetItem(str(value))
    item.setTextAlignment(Qt.AlignCenter)
    if enabled is not None:
        item.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
    if fixed or enabled is not None:
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    return item


def _number(item):
    try:
        value = float(item.text())
    except ValueError:
        return None
    return value if isfinite(value) and value >= 0 else None


def _parameter_text(key, value):
    # Keep significant digits when a region is redisplayed after a channel switch.
    text = str(float(value))
    if key in ("Threshold", "Noise"):
        return text
    return text.removesuffix(".0")


class _HeadingDelegate(QStyledItemDelegate):
    """Keep merged row and group labels distinct under the application theme."""
    def paint(self, painter, option, index):
        brush = index.data(Qt.BackgroundRole)
        if brush and index.data(Qt.CheckStateRole) is None:
            painter.save()
            painter.fillRect(option.rect, brush)
            painter.setPen(QColor("#1e2935"))
            font = painter.font()
            font.setBold(index.column() > 0 or index.row() == 0 or index.data().startswith(("▶", "▼")))
            painter.setFont(font)
            align = Qt.AlignLeft | Qt.AlignVCenter if index.column() == 0 and index.row() else Qt.AlignCenter
            painter.drawText(option.rect.adjusted(5, 0, -3, 0), align, index.data())
            painter.restore()
        else:
            super().paint(painter, option, index)


class _RegionValue(QDoubleSpinBox):
    def textFromValue(self, value):
        whole, _, fraction = format(value, ".12f").partition(".")
        return whole + self.locale().decimalPoint() + fraction.rstrip("0").ljust(2, "0")


class _RegionDelegate(QStyledItemDelegate):
    """Edit region parameters in place. Center Run Algo even in wide columns."""
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.data(Qt.CheckStateRole) is not None:
            style = self.parent().style()
            box = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, option, self.parent())
            option.rect.setLeft(option.rect.left() + option.rect.center().x() - box.center().x())

    def createEditor(self, parent, option, index):
        key = index.data(Qt.UserRole)
        if not key:
            return super().createEditor(parent, option, index)
        editor = _RegionValue(parent)
        editor.setDecimals(12)
        editor.setRange(0, max(1e9, float(index.data())))
        step = 1 if key in ("ABSMIN", "Mean Threshold", "Max Threshold") else 0.1
        editor.setSingleStep(0.01 if key == "Local Noise" else step)
        editor.setFrame(False)
        editor.setAlignment(Qt.AlignCenter)
        editor.setStyleSheet("QDoubleSpinBox {min-height: 0; padding: 0;}")
        return editor

    def setEditorData(self, editor, index):
        if isinstance(editor, _RegionValue):
            editor.setValue(float(index.data()))
            editor.selectAll()
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, _RegionValue):
            editor.interpretText()
            if editor.value() != round(float(index.data()), editor.decimals()):
                model.setData(index, _parameter_text(index.data(Qt.UserRole), editor.value()))
        else:
            super().setModelData(editor, model, index)


def _table(rows, headers):
    table = QTableWidget(rows, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.verticalHeader().setMinimumSectionSize(18)
    table.verticalHeader().setDefaultSectionSize(23)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setStyleSheet(
        "QTableWidget {background:white; gridline-color:#aaa9a4; selection-background-color:#bfcee7;"
        "selection-color:#102840;} QHeaderView::section {background:#dad7cf; padding:3px; font-weight:bold;}"
    )
    return table


class ChannelFusion2Dialog(QDialog):
    def __init__(self, config, flavors, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ChannelFusion2")
        self.resize(628, 345)
        self.config = deepcopy(config)
        self.flavors = deepcopy(flavors)
        self.result_state = None
        layout = QVBoxLayout(self)
        group = QGroupBox("Select CF2 Flavor to Run")
        body = QVBoxLayout(group)
        self.table = _table(2, ["Parameters", "CF2_12", "CF2_13", "CF2_23", "CF2_123"])
        self.table.setItem(0, 0, _cell("Threshold", fixed=True))
        self.table.setItem(1, 0, _cell("RunAlgo", fixed=True))
        for col, flavor in enumerate(flavors, 1):
            self.table.setItem(0, col, _cell(flavor["threshold"]))
            self.table.setItem(1, col, _cell(enabled=flavor["enabled"]))
        self.noise = _table(1, ["Parameters"] + [f"Channel {i}\nSeg0" for i in range(1, 4)])
        self.noise.setItem(0, 0, _cell("Noise", fixed=True))
        for col, segment in enumerate(config["segments"], 1):
            self.noise.setItem(0, col, _cell(segment["Seg0"]["Noise"]))
        for table in (self.table, self.noise):
            table.verticalHeader().setDefaultSectionSize(32)
            table.setMinimumHeight(107)
            body.addWidget(table)
        layout.addWidget(group)
        buttons = QHBoxLayout()
        buttons.addStretch()
        for title, action in (("Save", self._save), ("Cancel", self.reject)):
            button = QPushButton(title)
            button.clicked.connect(action)
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def _save(self):
        limits = [_number(self.table.item(0, c)) for c in range(1, 5)]
        noises = [_number(self.noise.item(0, c)) for c in range(1, 4)]
        if None in limits + noises:
            QMessageBox.warning(self, "ChannelFusion2", "Use finite, nonnegative thresholds and noise values.")
            return
        for col, flavor in enumerate(self.flavors, 1):
            flavor["enabled"] = self.table.item(1, col).checkState() == Qt.Checked
            flavor["threshold"] = limits[col - 1]
        for index, noise in enumerate(noises):
            self.config["segments"][index]["Seg0"]["Noise"] = noise
            self.config["channels"][index]["Noise"] = noise
        self.config["flavors"] = self.flavors
        enabled = any(f["enabled"] for f in self.flavors)
        if enabled != self.config["run"]:
            set_algorithm_run(self.config, enabled)
        self.result_state = self.config
        self.accept()


class SensitivityOverview(QWidget):
    """Use the same draft and global controls as the segmented sensitivity editor."""

    def __init__(self, owner, advanced, save, load, delete):
        super().__init__(owner)
        self.owner = owner
        self.setMinimumWidth(780)
        self.setStyleSheet(
            "QGroupBox {margin-top:7px; padding-top:7px; border:1px solid #99968f;}"
            "QGroupBox::title {subcontrol-origin: margin; left:7px; padding:0 4px; color:#164b8a;}"
            "QComboBox, QDoubleSpinBox, QPushButton {min-height:21px;}"
            "QTabBar::tab {min-width:82px; padding:5px 9px;}"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        upper = QHBoxLayout()
        upper.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(7)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        for text in ("1 (Left)", "2 (Right)", "3 (Center)", "Channel Fusion"):
            self.tabs.addTab(text)
        left.addWidget(self.tabs)
        settings = QGroupBox()
        grid = QGridLayout(settings)
        grid.setContentsMargins(9, 5, 9, 6)
        grid.setSpacing(4)
        self.preconvolver = QComboBox()
        self.preconvolver.addItems(["None", "Weak", "Medium", "Strong"])
        self.preconvolver.currentTextChanged.connect(lambda text: self._channel_value("preconvolver", text))
        for row, (label, field) in enumerate((
            ("Secondary Die Factor", owner.secondary_factor), ("Dark Defect Factor", owner.dark_defect_factor),
            ("PostFilter", owner.post_filter), ("Preconvolver", self.preconvolver),
        )):
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(field, row, 1, 1, 2 if row == 3 else 1)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 3)
        algo = QGroupBox("Algo")
        choices = QVBoxLayout(algo)
        self.run = QCheckBox("Run Algorithm")
        self.run.setToolTip("Set Run Algo for all regions on this channel.")
        self.run.clicked.connect(self._run_all)
        choices.addWidget(self.run)
        choices.addWidget(owner.algorithm)
        grid.addWidget(algo, 0, 2, 3, 1)
        left.addWidget(settings)
        options = QGridLayout()
        options.addWidget(owner.enhanced_secondary, 0, 0, 1, 2)
        options.addWidget(owner.decouple_cf, 0, 2)
        self.modes = []
        for col, name in enumerate(AUTOSENS_MODES):
            radio = QRadioButton(name)
            radio.setToolTip("Conservative detection on quiet layers." if name == "Production"
                             else "More aggressive detection, including dim candidates.")
            radio.clicked.connect(lambda checked, mode=name: owner.autosens_mode.setCurrentText(mode))
            options.addWidget(radio, 1, col)
            self.modes.append(radio)
        options.addWidget(owner.variable_noise, 1, 2)
        left.addLayout(options)
        left.addSpacing(6)
        edit_line = QHBoxLayout()
        edit_line.addWidget(QLabel("Region Data"))
        self.flavors = QPushButton("CF Flavors...")
        self.flavors.clicked.connect(owner._fusion_flavors)
        edit_line.addWidget(self.flavors)
        edit_line.addStretch()
        left.addLayout(edit_line)
        self.grid = _table(0, [])
        self.grid.setItemDelegate(_RegionDelegate(self.grid))
        self.grid.setMinimumHeight(130)
        self.grid.horizontalHeader().setMinimumSectionSize(80)
        self.grid.horizontalHeader().setHighlightSections(False)
        self.grid.itemChanged.connect(self._change)
        self.grid.currentCellChanged.connect(self._select_row)
        left.addWidget(self.grid, 1)
        upper.addLayout(left, 3)
        right = QVBoxLayout()
        right.setSpacing(8)
        adaptive = QGroupBox("Adaptive Mode Parameters")
        fields = QGridLayout(adaptive)
        fields.setContentsMargins(9, 6, 9, 6)
        self.adaptive = {}
        for row, key in enumerate(("L0", "K")):
            spin = QDoubleSpinBox()
            spin.setDecimals(5)
            spin.setRange(0 if key == "L0" else 0.00001, 1e9)
            spin.valueChanged.connect(lambda value, k=key: self._channel_value(k, value))
            self.adaptive[key] = spin
            fields.addWidget(QLabel(key), row, 0)
            fields.addWidget(spin, row, 1)
        right.addWidget(adaptive)
        parameters = QGroupBox("Advanced Parameters")
        actions = QVBoxLayout(parameters)
        actions.setContentsMargins(24, 6, 24, 6)
        advanced.setText("Algorithm")
        actions.addWidget(advanced)
        image = QPushButton("Image")
        image.clicked.connect(self._image_settings)
        actions.addWidget(image)
        right.addWidget(parameters)
        win = QGroupBox("WIN Image Data Collection")
        win_layout = QVBoxLayout(win)
        win_layout.setContentsMargins(9, 6, 9, 6)
        self.win = QComboBox()
        self.win.addItems(["OFF", "ON"])
        self.win.currentTextChanged.connect(lambda text: owner._set_value("win_image_data_collection", text))
        win_layout.addWidget(self.win)
        right.addWidget(win)
        self.edit = QPushButton("Edit Parameters")
        self.edit.clicked.connect(self._edit)
        right.addWidget(self.edit)
        right.addStretch()
        upper.addLayout(right, 1)
        root.addLayout(upper, 1)
        files = QHBoxLayout()
        for button in (load, save, delete):
            files.addWidget(button)
        files.addStretch()
        files.addWidget(owner.vnc_settings_button)
        files.addWidget(owner.decoupled_button)
        root.addLayout(files)
        self.tabs.currentChanged.connect(self._channel_changed)
        self.previous = owner.algorithm.currentText()

    def _channel_changed(self, index):
        owner = self.owner
        if index == 3:
            self.previous = owner.algorithm.currentText()
            owner._refresh_algorithm_choices()
        else:
            if owner.algorithm.count() != len(owner._available_algorithms()):
                owner._refresh_algorithm_choices()
                previous = self.previous if owner.state["enhanced_secondary_die"] else _fusion_base_algorithm(self.previous)
                owner.algorithm.setCurrentText(previous)
            owner.channel.setCurrentIndex(index)
        self.refresh()

    def _channel_value(self, key, value):
        if self.tabs.currentIndex() < 3:
            self.owner.state["cib"][self.tabs.currentIndex()][key] = value
            self.owner.changed = True
            self.owner._refresh_validation()

    def _select_row(self, row, *_):
        if row >= 0:
            self.owner.region_selector.setCurrentIndex(row)

    def _image_settings(self):
        self.owner._cib_settings()
        self.refresh()

    def _edit(self):
        owner = self.owner
        dialog = SensitivityDialog(owner.state, list(owner.state["regions"]), owner, regional=True,
                                   region_types=owner.region_types, segmentation_state=owner.segmentation_state,
                                   feature_vector_version=owner.feature_vector_version)
        dialog._select_region(owner._selected_region())
        if owner.algorithm.currentText() == "GAP":
            panel = dialog.regional
            gap_row = next(row for row, name in panel.groups.items() if name == "GAP")
            panel.table.setCurrentCell(gap_row + 1, 1 + 2 * self.tabs.currentIndex())
            panel.table.scrollToBottom()
        dialog.tabs.setTabEnabled(0, owner.tabs.isTabEnabled(0))
        dialog.tabs.setTabToolTip(0, owner.tabs.tabToolTip(0))
        if dialog.exec() == QDialog.Accepted:
            owner.state = dialog.result_state
            owner.segmentation_state = dialog.result_segmentation_state
            owner.feature_vector_version = dialog.result_feature_vector_version
            owner.changed = True
            owner._select_region(dialog._selected_region())
            owner._populate_segmentation_table()
            owner._refresh_algorithm_choices()
        dialog.deleteLater()

    def refresh(self):
        owner = self.owner
        state = owner.state
        algo = owner.algorithm.currentText()
        index = self.tabs.currentIndex()
        fusion = index == 3
        auto = algo == "AutoSens"
        gap = algo == "GAP"
        base = _fusion_base_algorithm(algo)
        hlat_cf = fusion and base == "HLAT"
        flavors = fusion and not hlat_cf
        self.flavors.setVisible(base in ("CF2", "CF3"))
        self.flavors.setText("CF2..." if base == "CF2" else "CF3...")
        for control, value in ((owner.variable_noise, state["vnc"]["enabled"]),
                               (owner.decouple_cf, state["decouple_channel_fusion"]),
                               (owner.autosens_mode, state["autosens_mode"]),
                               (owner.secondary_factor, 0 if state["enhanced_secondary_die"] else state["secondary_die_factor"]),
                               (owner.dark_defect_factor, state["dark_defect_factor"]),
                               (owner.post_filter, state["post_filter"]),
                               (self.win, state["win_image_data_collection"]),
                               (self.preconvolver, state["cib"][min(2, index)]["preconvolver"]),
                               *[(spin, state["cib"][min(2, index)][key]) for key, spin in self.adaptive.items()]):
            control.blockSignals(True)
            if isinstance(control, QDoubleSpinBox):
                control.setValue(value)
            elif isinstance(control, QComboBox):
                control.setCurrentText(value)
            else:
                control.setChecked(value)
            control.blockSignals(False)
        if auto:
            owner.secondary_factor.clear()
            owner.dark_defect_factor.clear()
        owner.decoupled_button.setEnabled(owner.decouple_cf.isEnabled() and owner.decouple_cf.isChecked())
        for radio in self.modes:
            radio.setEnabled(auto)
            radio.setChecked(state["autosens_mode"] == radio.text())
        self.preconvolver.setEnabled(not fusion and not auto)
        for field in self.adaptive.values():
            field.setEnabled(not fusion)
        self.run.setEnabled(not gap)
        if gap:
            keys = list(GAP_FIELDS)
        elif hlat_cf:
            keys = ["Threshold", "Noise"]
        elif flavors:
            keys = ["12", "13", "23", "123"]
        else:
            keys = ALGORITHM_PARAMETERS[algo]
        titles = [f"{base}_{k}" if flavors else "Absmin" if k == "ABSMIN" else k
                  for k in keys]
        grid = self.grid
        grid.blockSignals(True)
        grid.clear()
        headers = ["Region", *titles]
        if not gap:
            headers.append("Run Algo")
        grid.setColumnCount(len(headers))
        grid.setRowCount(len(state["regions"]))
        grid.setHorizontalHeaderLabels(headers)
        numeric_editor = base in ("HLAT", "FAST", "ArrayMode", "Wafer Scale Profile", "GAP")
        if numeric_editor:
            for col, key in enumerate(keys, 1):
                header = grid.horizontalHeaderItem(col)
                font = header.font()
                font.setBold(True)
                header.setFont(font)
                target = "Channel Fusion" if hlat_cf else f"Channel {index + 1}"
                header.setToolTip(f"{algo} · {key} · {target}")
        flags = []
        for row, (name, region) in enumerate(state["regions"].items()):
            algorithms = region["algorithms"]
            config = algorithms.get(algo)
            title = _cell(name, fixed=True)
            title.setBackground(QColor("#d9d6d1"))
            title.setToolTip(name)
            grid.setItem(row, 0, title)
            if gap:
                values = [algorithms[GAP_FIELDS[key]]["channels"][index][key] for key in keys]
            elif hlat_cf:
                values = [config["fusion"][key] for key in keys]
            elif flavors:
                values = [item["threshold"] for item in region_flavors(state, name, algo)]
            else:
                values = [config["channels"][index][key] for key in keys]
            for col, (key, value) in enumerate(zip(keys, values), 1):
                item = _cell(_parameter_text(key if numeric_editor else None, value))
                if numeric_editor:
                    item.setData(Qt.UserRole, key)
                if gap:
                    setting = algorithms[GAP_FIELDS[key]]
                    enabled = setting["run"] and setting["segment_run"][index]["Sensitivity"]
                    status = "Enabled" if enabled else "Disabled"
                    item.setToolTip(f"{key} · {status} · Change under Edit Parameters > GAP")
                if hlat_cf or base in ("FAST", "ArrayMode", "Wafer Scale Profile", "GAP"):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                grid.setItem(row, col, item)
            if gap:
                continue
            enabled = (config["fusion_run"] if hlat_cf else
                       config["run"] and (flavors or config["segment_run"][index]["Sensitivity"]))
            flags.append(enabled)
            grid.setItem(row, len(keys) + 1, _cell(enabled=enabled))
        grid.setCurrentCell(owner.region_selector.currentIndex(), 0)
        grid.blockSignals(False)
        self.run.setTristate(any(flags) and not all(flags))
        self.run.setCheckState(Qt.Checked if flags and all(flags) else Qt.PartiallyChecked if any(flags) else Qt.Unchecked)

    def _run_all(self, checked):
        self._set_run(list(self.owner.state["regions"]), checked)

    def _set_run(self, names, checked):
        owner = self.owner
        algo = owner.algorithm.currentText()
        channel = self.tabs.currentIndex()
        if checked and _fusion_base_algorithm(algo) in ("CF2", "CF3"):
            for name in names:
                if not any(f["enabled"] for f in region_flavors(owner.state, name, algo)):
                    owner._select_region(name)
                    owner._fusion_flavors()
                    if not any(f["enabled"] for f in region_flavors(owner.state, name, algo)):
                        self.refresh()
                        return
        if checked:
            owner._clear_conflicting_algorithms(algo)
            if algo in SECONDARY_ALGORITHMS:
                owner.enhanced_secondary.setChecked(True)
        for name in names:
            config = owner.state["regions"][name]["algorithms"][algo]
            if channel == 3 and _fusion_base_algorithm(algo) == "HLAT":
                config["fusion_run"] = checked
            else:
                set_algorithm_run(config, checked, None if channel == 3 else channel)
        owner.changed = True
        owner._populate()

    def _change(self, item):
        owner = self.owner
        name = list(owner.state["regions"])[item.row()]
        algo = owner.algorithm.currentText()
        col = item.column()
        index = self.tabs.currentIndex()
        if item.data(Qt.CheckStateRole) is not None:
            self._set_run([name], item.checkState() == Qt.Checked)
            return
        if not col:
            return
        value = _number(item)
        if value is None:
            field = self.grid.horizontalHeaderItem(col).text()
            self.refresh()
            owner.validation.setText(f"{name} · {self.tabs.tabText(index)} · {field} must be a finite, nonnegative number. Previous value restored.")
            owner.validation.setStyleSheet("color: #a82929;")
            return
        key = item.data(Qt.UserRole)
        entry = GAP_FIELDS[key] if algo == "GAP" else algo
        config = owner.state["regions"][name]["algorithms"][entry]
        if index == 3 and _fusion_base_algorithm(algo) == "HLAT":
            config["fusion"][key] = value
        elif index == 3:
            flavors = deepcopy(region_flavors(owner.state, name, algo))
            flavors[col - 1]["threshold"] = value
            config["flavors"] = flavors
        else:
            config["channels"][index][key or ALGORITHM_PARAMETERS[algo][col - 1]] = value
        owner.changed = True
        owner._refresh_validation()


class RegionalParameters(QWidget):
    """The two segment columns share one GAP value for each channel."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.collapsed = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        select = QGroupBox("Select Algorithms to Run")
        choices = QHBoxLayout(select)
        self.checks = {}
        for algo in ("HLAT", "FAST", "AutoSens", "Wafer Scale Profile", "ArrayMode", "CF2"):
            check = QCheckBox(algo)
            self.checks[algo] = check
            check.clicked.connect(lambda enabled, name=algo: self._toggle(name, enabled))
            choices.addWidget(check)
        self.cf2 = QPushButton("...")
        self.cf2.setAccessibleName("Edit CF2")
        self.cf2.setToolTip("Edit CF2 flavors and channel noise for the selected region.")
        self.cf2.setFixedWidth(37)
        self.cf2.clicked.connect(lambda: owner._edit_cf2(owner._selected_region()))
        choices.addWidget(self.cf2)
        choices.addStretch()
        layout.addWidget(select)
        self.table = _table(0, [""] * 8)
        self.table.setItemDelegate(_HeadingDelegate(self.table))
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 193)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.itemChanged.connect(self._change)
        self.table.cellClicked.connect(self._expand)
        layout.addWidget(self.table)
        footer = QHBoxLayout()
        footer.addWidget(QLabel("Region e-Fence Filter Type    NONE"))
        footer.addStretch()
        self.secondary = QCheckBox("Enhanced Secondary Die")
        self.secondary.toggled.connect(owner.enhanced_secondary.setChecked)
        footer.addWidget(self.secondary)
        layout.addLayout(footer)

    def _toggle(self, name, enabled):
        owner = self.owner
        if enabled and name == "CF2" and not any(
            f["enabled"] for f in region_flavors(owner.state, owner._selected_region(), name)
        ):
            owner._edit_cf2(owner._selected_region())
        else:
            owner._algorithm_toggled(name, enabled)

    def _row(self):
        row = self.table.rowCount()
        self.table.insertRow(row)
        return row

    def _title(self, row, col, label, cols=1, rows=1):
        if rows > 1 or cols > 1:
            self.table.setSpan(row, col, rows, cols)
        item = _cell(label, fixed=True)
        item.setBackground(QColor("#d9d6d1"))
        self.table.setItem(row, col, item)

    def _group(self, name):
        row = self._row()
        self.groups[row] = name
        self._title(row, 0, ("▶  " if name in self.collapsed else "▼  ") + name, 8)
        self.table.item(row, 0).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.item(row, 0).setBackground(QColor("#b7c2d4"))
        return name not in self.collapsed

    def _expand(self, row, col):
        if row in self.groups:
            self.collapsed.symmetric_difference_update({self.groups[row]})
            self.refresh()

    def _value(self, row, col, target, key):
        value = target[key]
        item = _cell(enabled=value) if isinstance(value, bool) else _cell(f"{float(value):g}")
        self.table.setItem(row, col, item)
        self.entries[row, col] = target, key

    def refresh(self):
        owner = self.owner
        region = owner._selected_region()
        algorithms = owner.state["regions"][region]["algorithms"]
        for name, check in self.checks.items():
            check.setChecked(algorithms[name]["run"])
        self.secondary.setChecked(owner.state["enhanced_secondary_die"])
        table = self.table
        table.blockSignals(True)
        table.clearSpans()
        table.setRowCount(0)
        self.entries = {}
        self.groups = {}
        self._row()
        self._row()
        self._title(0, 0, "Algorithm Parameters", rows=2)
        for index in range(3):
            self._title(0, 1 + 2 * index, f"Channel {index + 1}", 2)
            for segment in range(2):
                self._title(1, 1 + 2 * index + segment, f"Seg{segment}")
        self._title(0, 7, "Channel\nFusion", rows=2)
        for name, config in algorithms.items():
            if name.startswith("GAP ") or name in ("CF2", "Secondary CF2"):
                continue
            primary = _fusion_base_algorithm(name)
            offered = name.startswith("Secondary ") and self.secondary.isChecked() and algorithms[primary]["run"]
            if not (config["run"] or config.get("fusion_run") or offered) or not self._group(name):
                continue
            for key in [*ALGORITHM_PARAMETERS[name], "RunAlgo"]:
                row = self._row()
                self._title(row, 0, "Absmin" if key == "ABSMIN" else key)
                for i in range(6):
                    segment = f"Seg{i % 2}"
                    if key == "RunAlgo":
                        self._value(row, i + 1, config["segment_run"][i // 2], segment)
                    else:
                        self._value(row, i + 1, config["segments"][i // 2][segment], key)
                if primary == "HLAT" and key in ("Threshold", "Noise", "RunAlgo"):
                    if key == "RunAlgo":
                        table.setItem(row, 7, _cell(enabled=config["fusion_run"]))
                        self.entries[row, 7] = config, "fusion_run"
                    else:
                        fusion = config["fusion"]
                        table.setItem(row, 7, _cell(f"{float(fusion[key]):g}"))
                        self.entries[row, 7] = config, key
                else:
                    self._title(row, 7, "")
        row = self._row()
        for index in range(3):
            self._title(row, 1 + 2 * index, f"Channel {index + 1}", 2)
        if self._group("GAP"):
            for key, name in GAP_FIELDS.items():
                row = self._row()
                config = algorithms[name]
                item = _cell(key, enabled=config["run"])
                item.setToolTip("Enable " + name)
                item.setBackground(QColor("#d9d6d1"))
                table.setItem(row, 0, item)
                self.entries[row, 0] = config, "run"
                for index in range(3):
                    table.setSpan(row, 1 + 2 * index, 1, 2)
                    self._value(row, 1 + 2 * index, config["channels"][index], key)
                self._title(row, 7, "")
        table.blockSignals(False)

    def _change(self, item):
        owner = self.owner
        row, col = item.row(), item.column()
        if (row, col) not in self.entries:
            return
        target, key = self.entries[row, col]
        if key in ("run", "fusion_run", "Seg0", "Seg1"):
            enabled = item.checkState() == Qt.Checked
            if key == "run":
                set_algorithm_run(target, enabled)
            elif key == "fusion_run":
                target[key] = enabled
            else:
                target[key] = enabled
                target["Sensitivity"] = target["Seg0"] or target["Seg1"]
                name = self.groups[max(r for r in self.groups if r < row)]
                config = owner.state["regions"][owner._selected_region()]["algorithms"][name]
                config["run"] = any(any(flags.values()) for flags in config["segment_run"])
            owner.changed = True
            owner._populate()
            return
        value = _number(item)
        if value is None:
            self.refresh()
            return
        if col == 7:
            target = target["fusion"]
        target[key] = value
        owner.changed = True
        owner._populate()

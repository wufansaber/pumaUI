from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
from typing import Optional

from ...machine_profile import UI_VERSION
from ...config import DIALOG_HEIGHT_FRACTION, DIALOG_WIDTH_FRACTION
from ...theme import (
    BUTTON_MIN_WIDTH,
    PALETTE,
    SPACE,
    TYPE,
    apply_role,
    compact,
)
from ...theme import CONTROL_HEIGHT as THEME_CONTROL_HEIGHT
from ...recipe_store import (
    RecipeStore,
    default_recipes_root,
    ensure_recipe_folder,
    history_log_lines,
    remove_recipe_folder,
)
from ...qt_compat import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColor,
    QComboBox,
    QDesktopServices,
    QDialog,
    QEvent,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QIcon,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPainter,
    QPen,
    QPixmap,
    QPushButton,
    QSize,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    Qt,
    QTimer,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from ..show_wafer import ShowWaferPanel

# The source rail keeps its place. The form's left inset lines up with the browser beside it.
RAIL_WIDTH = 112
RAIL_GAP = SPACE["md"]
FORM_INSET = RAIL_WIDTH + RAIL_GAP


class AddNewPlaceDialog(QDialog):
    def __init__(self, default_name: str, path: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Add New Place")
        self.setFixedSize(430, 260)
        self.place_name = default_name
        self.path = path
        self._build_ui(default_name, path)

    def _build_ui(self, default_name: str, path: str):
        self.setStyleSheet(
            """
            QDialog {
                background: #efede2;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QLineEdit {
                background: #ffffff;
                border: 1px solid #77736b;
                min-height: 24px;
            }
            QPushButton {
                background: #e7e5dc;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 14px;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 18)
        layout.setSpacing(14)

        name_row = QHBoxLayout()
        name_label = QLabel("Name")
        name_label.setFixedWidth(58)
        self.name_edit = QLineEdit(default_name)
        self.name_edit.selectAll()
        name_row.addWidget(name_label)
        name_row.addWidget(self.name_edit, 1)
        layout.addLayout(name_row)

        icon_row = QHBoxLayout()
        icon_label = QLabel("Icon")
        icon_label.setFixedWidth(58)
        icon_preview = QLabel()
        icon_preview.setPixmap(self.style().standardIcon(QStyle.SP_DirIcon).pixmap(48, 48))
        icon_row.addWidget(icon_label)
        icon_row.addWidget(icon_preview)
        icon_row.addWidget(QLabel("v"))
        icon_row.addStretch(1)
        layout.addLayout(icon_row)

        path_label = QLabel(path)
        path_label.setWordWrap(True)
        path_label.setStyleSheet("color: #77736b;")
        layout.addWidget(path_label)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setFixedWidth(92)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(92)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addSpacing(28)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _accept(self):
        name = self.name_edit.text().strip()
        if not name:
            name = self.place_name
        self.place_name = name
        self.accept()


class DeleteRecipeConfirmationDialog(QDialog):
    def __init__(self, recipe_name: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Delete Confirmation")
        self.setFixedSize(430, 190)
        self._build_ui(recipe_name)

    def _build_ui(self, recipe_name: str):
        self.setStyleSheet(
            """
            QDialog {
                background: #efede2;
                font-family: Arial, Helvetica, sans-serif;
                font-size: 10px;
            }
            QPushButton {
                background: #e7e5dc;
                border-top: 1px solid #ffffff;
                border-left: 1px solid #ffffff;
                border-right: 1px solid #77736b;
                border-bottom: 1px solid #77736b;
                min-height: 24px;
                padding: 2px 16px;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 18, 26, 18)
        layout.setSpacing(14)

        content = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.SP_TrashIcon).pixmap(64, 64))
        content.addWidget(icon)
        message = QLabel(f'Move selected inspection recipe\n"{recipe_name}"\nto the trash can?')
        message.setAlignment(Qt.AlignCenter)
        content.addWidget(message, 1)
        layout.addLayout(content, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        delete_now = QPushButton("Delete Now")
        delete_now.setFixedWidth(112)
        delete_now.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.setFixedWidth(92)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(delete_now)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)


class OpenInspectionRecipeDialog(QDialog):
    save_mode = False
    FILTER_CHOICES = ("All Recipes", "Valid Recipes", "Invalid Recipes")
    TABLE_COLUMNS = [
        ("inspection", "Name"),
        ("last_modified", "Last Modified"),
        ("status", "Status"),
        ("approval", "Approval Code"),
        ("device", "Device"),
        ("date_created", "Date Created"),
        ("step", "Process Step"),
        ("software_version", "Software Version"),
        ("wafer_orientation", "Wafer Orientations"),
        ("auto_learn", "Auto Learn"),
        ("recipe_type", "Recipe Type"),
        ("path", "Path"),
    ]
    DEFAULT_VISIBLE_COLUMN_KEYS = {
        "inspection",
        "last_modified",
        "status",
        "approval",
        "device",
        "step",
    }
    COLUMN_MENU_KEYS = (
        "last_modified",
        "status",
        "approval",
        "device",
        "date_created",
        "step",
        "software_version",
        "wafer_orientation",
        "auto_learn",
    )

    RECIPES = [
        {
            "inspection": "_180_102",
            "device": "_180",
            "step": "Deep",
            "source": "local",
            "recent": True,
            "last_modified": "Today, 11:50:25 AM",
            "date_created": "2/20/2009 1:45:50 PM",
            "status": "Incomplete",
            "approval": "Engineering",
            "software_version": "9.7.064",
            "wafer_orientation": "180°",
            "auto_learn": "No",
            "state": (
                "Test 1 contains invalid Sample Plan Data. It does not have the minimum "
                "number of inspectable die on wafer or die row as required by the type of test designated."
            ),
            "state_details": [
                "Test 1 Summary Data in this recipe is invalid.",
                (
                    "Test 2 contains invalid Fourier Filter Data. Fourier Filter for this test will not be used during run. "
                    "Check Fourier Filter Boxes and train FF. Fourier Filter must be trained before use because one of the "
                    "following reasons: 1. Fourier Filter training box is not defined; 2. Aperture size may be changed due to "
                    "Inspection PixelSize change; 3. There is a newly enabled channel that uses FF; 4. Illumination mode has "
                    "been modified; 5. Test orientation has been changed."
                ),
                (
                    "Test 2 contains invalid Light Level Data. Check Reference Die and Light Sample Plan and train light. "
                    "Light must be trained for a new test, or when test orientation, test optics, thresholds, or wafer's "
                    "laser power sensitivity are modified."
                ),
                "Test 2 contains invalid Care Area Data because : No care area found in test (TestId : 2) of the recipe: _180_102",
            ],
            "path": r"D:\DATA\987KInspr0001\Usr\Recipes\300_180\Deep\_180_102",
            "recipe_filter": "All Recipes",
            "recipe_type": "Normal",
        },
        {
            "inspection": "_180",
            "device": "_180",
            "step": "Deep",
            "source": "local",
            "recent": True,
            "last_modified": "1/8/2009 3:38:16 PM",
            "date_created": "1/8/2009 3:38:16 PM",
            "status": "Valid",
            "approval": "Engineering",
            "software_version": "9.7.064",
            "wafer_orientation": "180°",
            "auto_learn": "No",
            "state": "Recipe is valid for setup review.",
            "path": r"D:\DATA\987KInspr0001\Usr\Recipes\300_180\Deep\_180",
            "recipe_filter": "All Recipes",
            "recipe_type": "Normal",
        },
        {
            "inspection": "_180_100",
            "device": "_180",
            "step": "Deep",
            "source": "local",
            "recent": False,
            "last_modified": "2/20/2009 1:45:50 PM",
            "date_created": "2/20/2009 1:45:50 PM",
            "status": "Non Optimal",
            "approval": "Engineering",
            "software_version": "9.7.064",
            "wafer_orientation": "180°",
            "auto_learn": "No",
            "state": "Recipe is non optimal. Alignment data exists, but care area and sample plan geometry should be reviewed before running.",
            "path": r"D:\DATA\987KInspr0001\Usr\Recipes\300_180\Deep\_180_100",
            "recipe_filter": "All Recipes",
            "recipe_type": "Normal",
        },
        {
            "inspection": "Deep",
            "device": "9.4.102",
            "step": "Deep",
            "source": "local",
            "recent": False,
            "last_modified": "Today, 12:00:24 PM",
            "date_created": "Today, 12:00:24 PM",
            "status": "Valid",
            "approval": "Engineering",
            "software_version": "9.7.064",
            "wafer_orientation": "180°",
            "auto_learn": "No",
            "state": "Recipe is valid for setup review.",
            "path": r"D:\DATA\987KInspr0001\Usr\Recipes\9.4.102\Deep\Deep",
            "recipe_filter": "All Recipes",
            "recipe_type": "Normal",
        },
    ]

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        recipe_store: Optional[RecipeStore] = None,
        wafer_state: Optional[dict] = None,
        recipe: Optional[dict] = None,
        recipes: Optional[list] = None,
        bind_folders: bool = True,
        show_wafer: bool = True,
        selection_only: bool = False,
    ):
        super().__init__(parent)
        self.selection_only = selection_only
        self.show_wafer = show_wafer
        self.recipe_store = recipe_store
        self.wafer_state = wafer_state
        self.bound_recipe = recipe
        if recipes is not None:
            self.recipes = [dict(item) for item in recipes]
        elif self.recipe_store is not None:
            self.recipes = self.recipe_store.list_recipes()
        else:
            self.recipes = [dict(item) for item in self.RECIPES]
        self.visible_recipes = []
        self.visible_columns = {key: key in self.DEFAULT_VISIBLE_COLUMN_KEYS for key, title in self.TABLE_COLUMNS}
        self.current_source = "local"
        self.places = [
            {
                "name": "Deep",
                "device": "_180",
                "step": "Deep",
                "path": r"D:\DATA\987KInspr0001\Usr\Recipes\300_180\Deep",
            }
        ]
        if bind_folders and not selection_only:
            self._bind_recipe_folders()
        self.place_buttons = []
        self.selected_place = None
        self.selected_recipe = None
        self.loading_recipe_details = False
        self.search_active = False
        self.search_text = ""
        self._compact_width = 820
        self._expanded_width = 1180
        self._summary_width = 168
        self._full_panel_width = 1100
        self.setWindowTitle("Open Inspection Recipe")
        self._resize_for_screen(default_width=820, default_height=740, minimum_width=740, minimum_height=640)
        self._build_ui()
        if selection_only:
            self.setWindowTitle("Open Inspection")
            self.delete_button.hide()
            self.table.setContextMenuPolicy(Qt.NoContextMenu)
            self.table.itemDoubleClicked.connect(lambda _item: self._open_selected())
            for field in (self.inspection_edit, self.device_edit, self.step_edit):
                field.setReadOnly(True)
            self.recipe_type.setEnabled(False)
            self.recipe_filter.setEditable(False)
        if self.show_wafer:
            self._set_wafer_visible(False, resize_window=False)
        self._set_source("local")
        self.table.selectRow(0)
        self._update_details()

    def _resize_for_screen(
        self,
        default_width: int,
        default_height: int,
        minimum_width: int,
        minimum_height: int,
    ):
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(default_width, default_height)
            self.setMinimumSize(minimum_width, minimum_height)
            return

        available = screen.availableGeometry()
        width = min(default_width, max(minimum_width, int(available.width() * DIALOG_WIDTH_FRACTION)))
        height = min(default_height, max(minimum_height, int(available.height() * DIALOG_HEIGHT_FRACTION)))
        self._compact_width = width
        self._expanded_width = max(width, min(max(width + 740, 1700), int(available.width() * 0.95)))
        self.resize(width, height)
        self.setMinimumSize(minimum_width, minimum_height)
        self.move(
            available.x() + (available.width() - width) // 2,
            available.y() + (available.height() - height) // 2,
        )

    def _build_ui(self):
        self.setStyleSheet(
            f"""
            QDialog {{
                background: {PALETTE["window"]};
                color: {PALETTE["ink"]};
            }}
            QTableWidget::item {{
                padding: 3px 6px;
            }}
            QLabel[section="true"] {{
                font-size: {TYPE["subtitle"]}px;
                font-weight: 600;
                color: {PALETTE["ink_soft"]};
            }}
            QLabel[role="heading"] {{
                font-size: {TYPE["subtitle"]}px;
                font-weight: 600;
                color: {PALETTE["ink"]};
            }}
            QLabel[role="field"] {{
                font-size: {TYPE["body"]}px;
                color: {PALETTE["ink"]};
            }}
            """
        )

        recipe = QWidget()
        recipe_layout = QVBoxLayout(recipe)
        recipe_layout.setContentsMargins(0, 0, 0, 0)
        recipe_layout.setSpacing(SPACE["sm"])
        recipe_layout.addWidget(self._top_commands())

        center = QHBoxLayout()
        center.setSpacing(RAIL_GAP)
        center.addWidget(self._recipe_sources())
        center.addWidget(self._browser_area(), 1)
        recipe_layout.addLayout(center, 1)
        recipe_layout.addWidget(self._bottom_area())

        main = QHBoxLayout(self)
        main.setContentsMargins(SPACE["lg"], SPACE["md"], SPACE["lg"], SPACE["md"])
        main.setSpacing(SPACE["md"])
        main.addWidget(recipe, 1)
        if not self.show_wafer:
            return
        self.wafer_panel = ShowWaferPanel(state=self.wafer_state, recipe=self.bound_recipe)
        self.load_port_label = self.wafer_panel.load_port_label
        self.load_port_buttons = self.wafer_panel.load_port_buttons
        for button in self.load_port_buttons:
            button.clicked.connect(lambda checked=False, value=button.text(): self._set_load_port(value))
        self.show_wafer_button = self.wafer_panel.hide_wafer_button
        self.show_wafer_button.clicked.connect(self._toggle_wafer_panel)
        main.addWidget(self.wafer_panel)

    def _top_commands(self) -> QWidget:
        bar = QFrame()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE["md"])

        icon_label = QLabel()
        icon_label.setPixmap(
            self.style().standardIcon(QStyle.SP_FileDialogListView).pixmap(18, 18)
        )
        layout.addWidget(icon_label)

        label = QLabel("Recipes")
        label.setProperty("role", "heading")
        layout.addWidget(label)

        self.search_button = QPushButton("Search")
        self.search_button.setIcon(self.style().standardIcon(QStyle.SP_FileDialogContentsView))
        self.search_button.clicked.connect(self._show_search_panel)
        layout.addWidget(self.search_button)

        self.delete_button = QPushButton("Delete")
        self.delete_button.setIcon(self.style().standardIcon(QStyle.SP_TrashIcon))
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self._delete_current_recipe)
        layout.addWidget(self.delete_button)
        layout.addStretch(1)
        return bar

    def _recipe_sources(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("recipeSourceRail")
        panel.setFixedWidth(RAIL_WIDTH)
        panel.setStyleSheet(
            f"""
            QFrame#recipeSourceRail {{
                background: {PALETTE["window"]};
                border: none;
                border-right: 2px solid #77746c;
            }}
            """
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(SPACE["sm"], SPACE["md"], SPACE["sm"], SPACE["md"])
        layout.setSpacing(SPACE["sm"])

        self.local_button = QPushButton("Local\nRecipes")
        self.local_button.setIcon(self.style().standardIcon(QStyle.SP_DirIcon))
        self.local_button.setIconSize(QSize(18, 18))
        self.local_button.setMinimumHeight(48)
        self.local_button.setCheckable(True)
        self.local_button.setChecked(True)
        self.local_button.clicked.connect(lambda: self._set_source("local"))
        layout.addWidget(self.local_button)

        self.recent_button = QPushButton("Recent\nItems")
        self.recent_button.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.recent_button.setIconSize(QSize(18, 18))
        self.recent_button.setMinimumHeight(48)
        self.recent_button.setCheckable(True)
        self.recent_button.clicked.connect(lambda: self._set_source("recent"))
        layout.addWidget(self.recent_button)

        self.places_layout = QVBoxLayout()
        self.places_layout.setContentsMargins(0, 0, 0, 0)
        self.places_layout.setSpacing(SPACE["sm"])
        layout.addLayout(self.places_layout)
        self._rebuild_place_buttons()

        layout.addStretch(1)
        add_remove = QHBoxLayout()
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self._add_new_place)
        add_remove.addWidget(self.add_button)
        self.remove_place_button = QPushButton("Remove")
        self.remove_place_button.setEnabled(False)
        self.remove_place_button.clicked.connect(self._remove_selected_place)
        add_remove.addWidget(self.remove_place_button)
        layout.addLayout(add_remove)

        help_button = QPushButton("?")
        help_button.setFixedSize(26, 26)
        help_button.setStyleSheet(
            f"QPushButton {{ border-radius: 13px; background: {PALETTE['accent']}; color: white;"
            " font-weight: 700; padding: 0; min-width: 0; min-height: 0; max-height: 26px;"
            f" border: 1px solid {PALETTE['accent_dark']}; }}"
            "QPushButton:hover { background: #3f6fc0; }"
            "QPushButton:pressed { background: #274c88; }"
        )
        help_button.clicked.connect(self._show_recipe_help)
        layout.addWidget(help_button, alignment=Qt.AlignLeft)
        return panel

    def _show_recipe_help(self):
        QMessageBox.information(
            self,
            "Open Inspection Recipe Help",
            "Choose Local Recipes or Recent Items, select a Device and Process Step, then select a recipe. "
            "Use Search, Recipe Filter, or the header-column menu to narrow the list.",
        )

    def _browser_area(self) -> QWidget:
        panel = QFrame()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE["sm"])

        self.search_panel = self._search_panel()
        self.search_panel.setVisible(False)
        layout.addWidget(self.search_panel)

        top = QHBoxLayout()
        device_box = QVBoxLayout()
        device_label = QLabel("Device")
        device_label.setProperty("section", True)
        self.device_list = QListWidget()
        self.device_list.setFixedHeight(92)
        self.device_list.currentRowChanged.connect(self._device_changed)
        device_box.addWidget(device_label)
        device_box.addWidget(self.device_list)
        top.addLayout(device_box, 1)

        step_box = QVBoxLayout()
        step_label = QLabel("Step")
        step_label.setProperty("section", True)
        self.step_list = QListWidget()
        self.step_list.setFixedHeight(92)
        self.step_list.currentRowChanged.connect(self._step_changed)
        step_box.addWidget(step_label)
        step_box.addWidget(self.step_list)
        top.addLayout(step_box, 1)
        layout.addLayout(top)

        inspection_header = QHBoxLayout()
        inspection_label = QLabel("Inspections")
        inspection_label.setProperty("section", True)
        inspection_header.addWidget(inspection_label)
        inspection_header.addStretch(1)
        self.configure_columns_button = QPushButton(">")
        self.configure_columns_button.setFixedSize(22, 22)
        compact(self.configure_columns_button)
        self.configure_columns_button.setToolTip("Configure header columns")
        self.configure_columns_button.clicked.connect(self._configure_header_columns)
        inspection_header.addWidget(self.configure_columns_button)
        layout.addLayout(inspection_header)

        self.table = QTableWidget(0, len(self.TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels([title for key, title in self.TABLE_COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_recipe_operations_menu)
        self.table.installEventFilter(self)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, len(self.TABLE_COLUMNS)):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.itemSelectionChanged.connect(self._update_details)
        self.table.setSortingEnabled(True)
        layout.addWidget(self.table, 1)

        self.footer_label = QLabel()
        self.footer_label.setStyleSheet(
            f"background: {PALETTE['surface']}; color: {PALETTE['ink_soft']};"
            f" border: 1px solid {PALETTE['line_soft']}; padding: 2px 6px;"
            f" font-size: {TYPE['small']}px;"
        )
        layout.addWidget(self.footer_label)
        self._apply_header_columns()
        return panel

    def _search_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("recipeSearchPanel")
        panel.setStyleSheet(
            f"QFrame#recipeSearchPanel {{ background: {PALETTE['panel']};"
            f" border: none; border-bottom: 1px solid {PALETTE['line']}; }}"
        )
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(SPACE["sm"], SPACE["xs"], SPACE["sm"], SPACE["xs"])
        layout.setSpacing(SPACE["md"])
        icon = QLabel()
        icon.setPixmap(self.style().standardIcon(QStyle.SP_FileDialogContentsView).pixmap(28, 28))
        layout.addWidget(icon)
        layout.addWidget(QLabel("Find"))
        self.find_edit = QLineEdit()
        self.find_edit.setMinimumWidth(360)
        self.find_edit.textChanged.connect(self._find_text_changed)
        layout.addWidget(self.find_edit, 1)
        self.clear_find_button = QPushButton("Clear")
        self.clear_find_button.setIcon(self.style().standardIcon(QStyle.SP_DialogResetButton))
        self.clear_find_button.clicked.connect(self._clear_find_text)
        layout.addWidget(self.clear_find_button)
        close = QPushButton("x")
        close.setFixedSize(22, 22)
        close.setStyleSheet(
            "QPushButton { background: transparent; color: #a8332a; font-weight: 700;"
            " border: none; padding: 0; min-width: 0; min-height: 0; max-height: 22px; }"
            "QPushButton:hover { background: #f4e4e1; }"
        )
        close.clicked.connect(self._hide_search_panel)
        layout.addWidget(close)
        return panel

    def _bottom_area(self) -> QWidget:
        panel = QFrame()
        layout = QGridLayout(panel)
        layout.setContentsMargins(FORM_INSET, SPACE["md"], 0, 0)
        layout.setHorizontalSpacing(SPACE["md"])
        layout.setVerticalSpacing(SPACE["sm"])
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)

        self.inspection_edit = self._editable_line()
        self.device_edit = self._editable_line()
        self.step_edit = self._editable_line()
        self.state_edit = self._editable_line()
        self.path_edit = self._editable_line()
        for line in [self.inspection_edit, self.device_edit, self.step_edit, self.state_edit, self.path_edit]:
            line.textEdited.connect(self._mark_current_recipe_dirty)

        layout.addWidget(self._field_label("Inspection"), 0, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.inspection_edit, 0, 1)
        layout.addWidget(self._field_label("Recipe Filter"), 0, 2, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        self.recipe_filter = QComboBox()
        self.recipe_filter.addItems(self.FILTER_CHOICES)
        self.recipe_filter.setEditable(not self.save_mode)
        self.recipe_filter.currentTextChanged.connect(self._recipe_filter_changed)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(5)
        filter_row.addWidget(self.recipe_filter, 1)
        self.clear_recipe_filter_button = QPushButton("Clear")
        self.clear_recipe_filter_button.setMinimumWidth(64)
        compact(self.clear_recipe_filter_button)
        self.clear_recipe_filter_button.setEnabled(False)
        self.clear_recipe_filter_button.clicked.connect(self._clear_recipe_filter)
        filter_row.addWidget(self.clear_recipe_filter_button)
        layout.addLayout(filter_row, 0, 3)

        layout.addWidget(self._field_label("Device Id"), 1, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.device_edit, 1, 1)
        layout.addWidget(self._field_label("Recipe Type"), 1, 2, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        self.recipe_type = QComboBox()
        self.recipe_type.addItems(["Normal"])
        self.recipe_type.setEditable(True)
        layout.addWidget(self.recipe_type, 1, 3)

        layout.addWidget(self._field_label("Step Id"), 2, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.step_edit, 2, 1)
        self.production_only = QCheckBox("Show Production Recipes Only")
        self.production_only.toggled.connect(lambda checked: self._populate_recipes())
        layout.addWidget(self.production_only, 2, 2, 1, 2)
        self.production_only.setVisible(not self.save_mode)

        state_row_index = 4 if self.save_mode else 3
        layout.addWidget(self._field_label("State"), state_row_index, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        state_row = QHBoxLayout()
        state_row.setSpacing(4)
        state_bar = QFrame()
        state_bar.setObjectName("recipeStateBar")
        state_bar.setStyleSheet(
            f"QFrame#recipeStateBar {{ background: #f7f0d4; border: 1px solid {PALETTE['line']}; }}"
            f"QFrame#recipeStateBar QLineEdit {{ background: transparent; border: none; color: {PALETTE['ink']}; }}"
        )
        state_bar_layout = QHBoxLayout(state_bar)
        state_bar_layout.setContentsMargins(4, 0, 4, 0)
        state_bar_layout.setSpacing(6)
        self.state_icon = QLabel()
        self.state_icon.setFixedSize(16, 16)
        self.state_edit.setReadOnly(True)
        state_bar_layout.addWidget(self.state_icon)
        state_bar_layout.addWidget(self.state_edit, 1)
        state_row.addWidget(state_bar, 1)
        self.more_status_button = QPushButton("More  \u25bc")
        self.more_status_button.setMinimumWidth(80)
        self.more_status_button.setEnabled(False)
        self.more_status_button.clicked.connect(self._show_recipe_status_more)
        state_row.addWidget(self.more_status_button)
        layout.addLayout(state_row, state_row_index, 1, 1, 3)

        self.status_detail_panel = QFrame()
        self.status_detail_panel.setObjectName("recipeStatusDetail")
        self.status_detail_panel.setVisible(False)
        self.status_detail_panel.setStyleSheet(
            f"QFrame#recipeStatusDetail {{ background: #f7f0d4; border: 1px solid {PALETTE['line']}; }}"
            f"QTextEdit {{ background: #f7f0d4; border: none; color: {PALETTE['ink']}; }}"
        )
        detail_layout = QVBoxLayout(self.status_detail_panel)
        detail_layout.setContentsMargins(8, 4, 4, 6)
        detail_layout.setSpacing(2)
        detail_header = QHBoxLayout()
        detail_header.addStretch(1)
        close_status = QPushButton("x")
        close_status.setFixedSize(18, 18)
        close_status.setToolTip("Close recipe status")
        close_status.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #c40000; font-weight: 700; min-height: 16px; padding: 0; }"
        )
        close_status.clicked.connect(self._hide_recipe_status_more)
        detail_header.addWidget(close_status)
        detail_layout.addLayout(detail_header)
        self.status_detail = QTextEdit()
        self.status_detail.setReadOnly(True)
        self.status_detail.setMinimumHeight(120)
        self.status_detail.setMaximumHeight(180)
        detail_layout.addWidget(self.status_detail)
        layout.addWidget(self.status_detail_panel, state_row_index + 1, 1, 1, 3)

        path_label_row = QHBoxLayout()
        path_label_row.setSpacing(3)
        self.path_open_button = QPushButton("")
        self.path_open_button.setIcon(QIcon(self._magnifier_icon()))
        self.path_open_button.setFixedSize(22, 22)
        self.path_open_button.setToolTip("Open selected recipe path")
        self.path_open_button.setEnabled(False)
        self.path_open_button.setVisible(False)
        self.path_open_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; min-height: 18px; padding: 0; }"
        )
        self.path_open_button.clicked.connect(self._show_current_recipe_path)
        if not self.save_mode:
            path_label_row.addWidget(self._field_label("Path"))
            path_label_row.addWidget(self.path_open_button)
            layout.addLayout(path_label_row, 5, 0)
        else:
            self.path_open_button.setParent(panel)
            self.path_edit.setParent(panel)
            self.path_edit.hide()
        self.path_edit.setReadOnly(True)
        self.path_edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {PALETTE['ink_soft']}; }}"
        )
        if not self.save_mode:
            layout.addWidget(self.path_edit, 5, 1, 1, 3)
        button_row_index = self._install_mode_fields(layout, 6)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        open_button = self._create_action_button()
        open_button.setMinimumWidth(BUTTON_MIN_WIDTH)
        open_button.setMinimumHeight(THEME_CONTROL_HEIGHT)
        apply_role(open_button, "primary")
        cancel_button = QPushButton("Cancel")
        cancel_button.setMinimumWidth(BUTTON_MIN_WIDTH)
        cancel_button.setMinimumHeight(THEME_CONTROL_HEIGHT)
        cancel_button.setIcon(self.style().standardIcon(QStyle.SP_DialogCancelButton))
        cancel_button.clicked.connect(self.reject)
        button_row.addWidget(open_button)
        button_row.addWidget(cancel_button)
        button_row.addStretch(1)
        layout.addLayout(button_row, button_row_index, 0, 1, 4)
        return panel

    def _install_mode_fields(self, layout, start_row: int) -> int:
        return start_row

    def _create_action_button(self) -> QPushButton:
        button = QPushButton("Open")
        button.clicked.connect(self._open_selected)
        return button

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "field")
        label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        return label

    def _editable_line(self) -> QLineEdit:
        line = QLineEdit()
        line.setMinimumHeight(THEME_CONTROL_HEIGHT)
        return line

    def _magnifier_icon(self) -> QPixmap:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#555555"), 1.4))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(1, 1, 9, 9)
        painter.drawLine(9, 9, 14, 14)
        painter.end()
        return pixmap

    @staticmethod
    def _recipe_is_invalid(recipe: dict) -> bool:
        status = str(recipe.get("status") or "").replace(" ", "").replace("-", "").lower()
        return status != "valid"

    @staticmethod
    def _state_summary(recipe: dict) -> str:
        if not OpenInspectionRecipeDialog._recipe_is_invalid(recipe):
            return "The recipe is valid."
        return str(recipe.get("state") or "The recipe is invalid.")

    def _status_icon(self, invalid: bool, *, warning=False) -> QPixmap:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if warning:
            painter.setBrush(QColor("#d59212"))
            painter.drawEllipse(1, 1, 14, 14)
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(5, 5, 6, 6)
        elif invalid:
            painter.setBrush(QColor("#d42323"))
            painter.drawRoundedRect(1, 1, 14, 14, 2, 2)
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(8, 3, 8, 9)
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(6, 11, 3, 3)
        else:
            painter.setBrush(QColor("#2ea043"))
            painter.drawEllipse(1, 1, 14, 14)
        painter.end()
        return pixmap

    @staticmethod
    def _html_escape(text: str) -> str:
        return (
            str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    def _recipe_status_html(self, recipe: dict) -> str:
        status = str(recipe.get("status") or "Incomplete")
        compact = status.replace(" ", "").replace("-", "").lower()
        if "incomplete" in compact:
            label = "Incomplete recipe"
        elif "nonoptimal" in compact:
            label = "Nonoptimal recipe"
        else:
            label = f"{status} recipe"
        summary = self._html_escape(recipe.get("state") or "")
        details = recipe.get("state_details") or []
        bullets = "".join(f"<li>{self._html_escape(item)}</li>" for item in details)
        body = f"<ul>{bullets}</ul>" if bullets else ""
        return (
            "<p style='margin-top:0;'>"
            f"<b style='color:#c40000;'>{self._html_escape(label)}:</b> {summary}"
            f"</p>{body}"
        )

    def _set_source(self, source: str):
        self.current_source = source
        self.local_button.setChecked(source == "local")
        self.recent_button.setChecked(source == "recent")
        self._set_place_selection(None)
        self._populate_device_list()

    def _source_recipes(self):
        if self.current_source == "recent":
            return [recipe for recipe in self.recipes if recipe.get("recent")]
        return [recipe for recipe in self.recipes if recipe.get("source") == "local"]

    def _populate_device_list(self):
        current = self.device_list.currentItem().text() if self.device_list.currentItem() else ""
        devices = []
        for recipe in self._source_recipes():
            if recipe["device"] not in devices:
                devices.append(recipe["device"])
        self.device_list.blockSignals(True)
        self.device_list.clear()
        self.device_list.addItems(devices)
        row = devices.index(current) if current in devices else 0
        self.device_list.setCurrentRow(row if devices else -1)
        self.device_list.blockSignals(False)
        self._populate_step_list()

    def _populate_step_list(self):
        current = self.step_list.currentItem().text() if self.step_list.currentItem() else ""
        device = self._current_device()
        steps = []
        for recipe in self._source_recipes():
            if recipe["device"] == device and recipe["step"] not in steps:
                steps.append(recipe["step"])
        self.step_list.blockSignals(True)
        self.step_list.clear()
        self.step_list.addItems(steps)
        row = steps.index(current) if current in steps else 0
        self.step_list.setCurrentRow(row if steps else -1)
        self.step_list.blockSignals(False)
        self._populate_recipes()

    def _populate_recipes(self):
        device = self._current_device()
        step = self._current_step()
        if self.search_active and self.search_text:
            needle = self.search_text.lower()
            recipes = [
                recipe
                for recipe in self._source_recipes()
                if needle in recipe.get("inspection", "").lower()
                or needle in recipe.get("device", "").lower()
                or needle in recipe.get("step", "").lower()
                or needle in recipe.get("path", "").lower()
            ]
        else:
            recipes = [
                recipe
                for recipe in self._source_recipes()
                if recipe["device"] == device and recipe["step"] == step
            ]
        if self.save_mode:
            # Default recipes supply valid device/step folders, but are never save targets.
            recipes = [recipe for recipe in recipes if not recipe["inspection"].startswith("_")]
        recipe_filter = self.recipe_filter.currentText() if hasattr(self, "recipe_filter") else "All Recipes"
        if recipe_filter == "Valid Recipes":
            recipes = [recipe for recipe in recipes if recipe["status"] == "Valid"]
        elif recipe_filter == "Invalid Recipes":
            recipes = [recipe for recipe in recipes if recipe["status"] != "Valid"]
        elif self.save_mode and recipe_filter != "All Recipes":
            recipes = [recipe for recipe in recipes if recipe.get("recipe_type") == recipe_filter]
        if self.production_only.isChecked():
            recipes = [recipe for recipe in recipes if recipe.get("approval") == "Production" or recipe.get("production")]
        self.visible_recipes = recipes
        sorting_enabled = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for recipe in self.visible_recipes:
            self._append_recipe_row(recipe)
        self.table.setSortingEnabled(sorting_enabled)
        self._update_footer()
        if self.visible_recipes:
            self.table.selectRow(0)
            self._update_details()
        else:
            self._clear_details()

    def _append_recipe_row(self, recipe):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, (key, title) in enumerate(self.TABLE_COLUMNS):
            value = recipe.get(key, "")
            item = QTableWidgetItem(value)
            if column == 0:
                item.setData(Qt.UserRole, recipe)
            if key == "status":
                item.setForeground(QColor("#00a020" if value == "Valid" else "#ed1c24"))
            self.table.setItem(row, column, item)
        self._apply_header_columns()

    def _update_footer(self):
        if self.search_active and self.search_text:
            self.footer_label.setText(f"{len(self.visible_recipes)} Items    Search: {self.search_text}")
        else:
            self.footer_label.setText(f"{len(self.visible_recipes)} Items    Wafer Orientation: 180 deg")

    def _show_search_panel(self):
        self.search_active = True
        self.search_panel.setVisible(True)
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        self._populate_recipes()

    def _hide_search_panel(self):
        self.search_active = False
        self.search_text = ""
        self.find_edit.blockSignals(True)
        self.find_edit.clear()
        self.find_edit.blockSignals(False)
        self.search_panel.setVisible(False)
        self._populate_recipes()

    def _find_text_changed(self, text: str):
        self.search_text = text.strip()
        self.search_active = True
        self._populate_recipes()

    def _clear_find_text(self):
        self.find_edit.clear()

    def _current_recipe(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        name_item = self.table.item(row, 0)
        recipe = name_item.data(Qt.UserRole) if name_item is not None else None
        return recipe if isinstance(recipe, dict) else None

    def _update_details(self):
        recipe = self._current_recipe()
        if not recipe:
            return
        self.loading_recipe_details = True
        self.inspection_edit.setText(recipe["inspection"])
        self.device_edit.setText(recipe["device"])
        self.step_edit.setText(recipe["step"])
        summary = self._state_summary(recipe)
        self.state_edit.setText(summary)
        self.state_edit.setToolTip(recipe.get("state") or summary)
        self.state_edit.setCursorPosition(0)
        invalid = self._recipe_is_invalid(recipe)
        self.state_icon.setPixmap(self._status_icon(invalid))
        self.state_icon.setVisible(True)
        self.path_edit.setText(recipe["path"])
        self.path_edit.setCursorPosition(0)
        self.path_edit.setToolTip(recipe["path"])
        self.recipe_type.setCurrentText(recipe["recipe_type"])
        self.loading_recipe_details = False
        self.more_status_button.setVisible(True)
        self.more_status_button.setEnabled(invalid)
        self._hide_recipe_status_more()
        self.delete_button.setEnabled(True)
        self.path_open_button.setEnabled(True)
        self.path_open_button.setVisible(not self.save_mode and not self.selection_only)
        if self.show_wafer:
            self.wafer_panel.update_recipe(recipe)

    def _clear_details(self):
        self.inspection_edit.clear()
        self.device_edit.clear()
        self.step_edit.clear()
        self.state_edit.clear()
        self.state_icon.clear()
        self.state_icon.setVisible(False)
        self.path_edit.clear()
        self._hide_recipe_status_more()
        self.more_status_button.setVisible(False)
        self.more_status_button.setEnabled(False)
        self.delete_button.setEnabled(False)
        self.path_open_button.setEnabled(False)
        self.path_open_button.setVisible(False)

    def _recipe_filter_changed(self, text: str):
        self.clear_recipe_filter_button.setEnabled(text != "All Recipes")
        self._populate_recipes()

    def _clear_recipe_filter(self):
        self.recipe_filter.setCurrentText("All Recipes")
        self.production_only.setChecked(False)
        self.clear_recipe_filter_button.setEnabled(False)
        self._populate_recipes()

    def _mark_current_recipe_dirty(self):
        if self.loading_recipe_details:
            return
        recipe = self._current_recipe()
        if recipe:
            recipe["dirty"] = True

    def _show_recipe_status_more(self):
        recipe = self._current_recipe()
        if not recipe or not self._recipe_is_invalid(recipe):
            return
        self.status_detail.setHtml(self._recipe_status_html(recipe))
        self.status_detail_panel.setVisible(True)

    def _hide_recipe_status_more(self):
        if hasattr(self, "status_detail_panel"):
            self.status_detail_panel.setVisible(False)

    def _open_selected(self):
        if self.selection_only:
            recipe = self._current_recipe()
            if recipe:
                self.selected_recipe = recipe
                self.accept()
            return
        recipe = self._recipe_from_inputs(base=self._current_recipe())
        recipe["recent"] = True
        if self.recipe_store is not None and recipe.get("id"):
            self.recipe_store.set_recent(recipe["id"], True)
        self.selected_recipe = recipe
        self.accept()

    def _recipes_root(self) -> Path:
        if self.recipe_store is not None:
            return self.recipe_store.recipes_root
        return default_recipes_root()

    def _bind_recipe_folders(self):
        root = self._recipes_root()
        for recipe in self.recipes:
            history = None
            if self.recipe_store is not None:
                entries = self.recipe_store.recipe_history(recipe)
                if entries:
                    history = history_log_lines(recipe, entries)
            ensure_recipe_folder(recipe, root, history)
        for place in getattr(self, "places", []):
            match = next(
                (
                    recipe for recipe in self.recipes
                    if recipe.get("device") == place.get("device") and recipe.get("step") == place.get("step")
                ),
                None,
            )
            if match and match.get("path"):
                place["path"] = str(Path(match["path"]).parent)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "table", None) and event.type() == QEvent.KeyPress:
            if self._handle_recipe_shortcut(event):
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if self._handle_recipe_shortcut(event):
            return
        super().keyPressEvent(event)

    def _handle_recipe_shortcut(self, event) -> bool:
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self._current_recipe() is not None:
                self._open_selected()
                return True
        elif key == Qt.Key_F5:
            self._refresh_recipes()
            return True
        elif key == Qt.Key_Delete:
            if self._current_recipe() is not None:
                self._delete_current_recipe()
                return True
        return False

    def _refresh_recipes(self):
        if self.recipe_store is not None:
            self.recipes = self.recipe_store.list_recipes()
        if not self.selection_only:
            self._bind_recipe_folders()
        self._populate_device_list()

    def _recipe_needs_save(self, recipe) -> bool:
        if not recipe:
            return False
        if recipe.get("dirty"):
            return True
        path = recipe.get("path")
        return not path or not Path(path).exists()

    def _show_recipe_operations_menu(self, position):
        index = self.table.indexAt(position)
        if index.isValid():
            self.table.selectRow(index.row())
        recipe = self._current_recipe()

        menu = QMenu(self)
        open_recipe = None if self.save_mode else menu.addAction("Open Recipe\tEnter")
        save_recipe = None
        if self._recipe_needs_save(recipe):
            save_recipe = menu.addAction("Save Recipe")
        open_explorer = menu.addAction("Open in Explorer")
        refresh = menu.addAction("Refresh\tF5")
        clear_recent = None
        if not self.save_mode and self.current_source == "recent" and recipe:
            clear_recent = menu.addAction("Clear Recent Items")
        menu.addSeparator()
        delete_recipe = menu.addAction("Delete\tDel")

        has_recipe = recipe is not None
        if open_recipe is not None:
            open_recipe.setEnabled(has_recipe)
        open_explorer.setEnabled(has_recipe and self.path_open_button.isEnabled())
        delete_recipe.setEnabled(has_recipe and self.delete_button.isEnabled())

        global_position = self.table.viewport().mapToGlobal(position)
        action = menu.exec(global_position) if hasattr(menu, "exec") else menu.exec_(global_position)
        if open_recipe is not None and action == open_recipe:
            self._open_selected()
        elif save_recipe is not None and action == save_recipe:
            self._save_current_recipe()
        elif action == open_explorer:
            self._show_current_recipe_path()
        elif action == refresh:
            self._refresh_recipes()
        elif clear_recent is not None and action == clear_recent:
            self._clear_recent_items()
        elif action == delete_recipe:
            self._delete_current_recipe()

    @staticmethod
    def _column_check_image() -> str:
        path = Path(tempfile.gettempdir()) / "puma_ui_column_check.png"
        if not path.exists():
            pixmap = QPixmap(16, 16)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(QPen(QColor("#111111"), 1.8))
            painter.drawLine(3, 8, 6, 12)
            painter.drawLine(6, 12, 13, 3)
            painter.end()
            pixmap.save(str(path), "PNG")
        return path.as_posix()

    def _column_attribute_menu(self):
        """Selected recipe attributes are marked with a check."""
        check_image = self._column_check_image()
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {PALETTE['surface']}; border: 1px solid {PALETTE['line_dark']}; font-size: {TYPE['body']}px; }}"
            "QMenu::item { padding: 5px 22px 5px 4px; background: transparent; }"
            "QMenu::item:selected { background: #d7e4f8; }"
            "QMenu::separator { height: 1px; background: #c9c5bb; margin: 4px 6px; }"
            "QMenu::indicator { width: 16px; height: 16px; }"
            "QMenu::indicator:non-exclusive:unchecked { image: none; }"
            f"QMenu::indicator:non-exclusive:checked {{ image: url({check_image}); }}"
        )
        reset = menu.addAction("Reset Columns")
        menu.addSeparator()
        titles = dict(self.TABLE_COLUMNS)
        action_by_key = {}
        for key in self.COLUMN_MENU_KEYS:
            action = menu.addAction(titles[key])
            action.setCheckable(True)
            action.setChecked(bool(self.visible_columns.get(key, False)))
            action_by_key[action] = key
        return menu, reset, action_by_key

    def _configure_header_columns(self):
        menu, reset, action_by_key = self._column_attribute_menu()
        button = self.configure_columns_button
        global_position = button.mapToGlobal(button.rect().bottomLeft())
        action = menu.exec(global_position) if hasattr(menu, "exec") else menu.exec_(global_position)
        if not action:
            return
        if action == reset:
            self.visible_columns = {key: key in self.DEFAULT_VISIBLE_COLUMN_KEYS for key, title in self.TABLE_COLUMNS}
        elif action in action_by_key:
            key = action_by_key[action]
            self._set_column_visible(key, action.isChecked())
        self.visible_columns["inspection"] = True
        self._apply_header_columns()

    def _set_column_visible(self, key: str, visible: bool):
        if key == "inspection":
            self.visible_columns[key] = True
            return
        if key in self.visible_columns:
            self.visible_columns[key] = bool(visible)

    def _apply_header_columns(self):
        if not hasattr(self, "table"):
            return
        for column, (key, title) in enumerate(self.TABLE_COLUMNS):
            self.table.setColumnHidden(column, not self.visible_columns.get(key, True))

    def _save_current_recipe(self):
        recipe = self._current_recipe()
        if not recipe:
            return
        saved = self._recipe_from_inputs(base=recipe)
        saved["dirty"] = False
        saved["last_modified"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.recipe_store is not None:
            saved = self.recipe_store.save_recipe(saved)
        recipe.clear()
        recipe.update(saved)
        self._populate_recipes()

    def _show_current_recipe_path(self):
        recipe = self._current_recipe()
        if not recipe:
            return
        if not self.save_mode:
            ensure_recipe_folder(recipe, self._recipes_root())
        elif not recipe.get("path") or not Path(recipe["path"]).exists():
            return
        folder = Path(str(recipe.get("path") or ""))
        if folder.is_file():
            folder = folder.parent
        if not self.save_mode:
            folder.mkdir(parents=True, exist_ok=True)
        self.path_edit.setText(recipe["path"])
        self.path_edit.setCursorPosition(0)
        self.path_edit.setToolTip(recipe["path"])
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _clear_recent_items(self):
        for recipe in self.recipes:
            recipe["recent"] = False
        if self.recipe_store is not None:
            self.recipe_store.clear_recent()
        self._populate_device_list()

    def _delete_current_recipe(self):
        if self.selection_only:
            return
        recipe = self._current_recipe()
        if not recipe:
            return
        dialog = DeleteRecipeConfirmationDialog(recipe.get("inspection", ""), self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result != QDialog.Accepted:
            return
        if self.recipe_store is not None and recipe.get("id"):
            self.recipe_store.delete_recipe(recipe["id"])
        else:
            remove_recipe_folder(Path(str(recipe.get("path") or "")), self._recipes_root())
        self.recipes.remove(recipe)
        self._populate_device_list()

    def _add_new_place(self):
        device = self._current_device()
        step = self._current_step()
        if not device and self.device_edit.text().strip():
            device = self.device_edit.text().strip()
        if not step and self.step_edit.text().strip():
            step = self.step_edit.text().strip()
        if not device and not step:
            return
        default_name = step or device
        path = self._place_path_for(device, step)
        dialog = AddNewPlaceDialog(default_name, path, self)
        result = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if result == QDialog.Accepted:
            place = {
                "name": dialog.place_name,
                "device": device,
                "step": step,
                "path": path,
            }
            self.places.append(place)
            self._rebuild_place_buttons()
            self._select_place(place)

    def _place_path_for(self, device: str, step: str) -> str:
        for recipe in self.recipes:
            if recipe["device"] == device and recipe["step"] == step:
                path = recipe.get("path", "")
                if "\\" in path:
                    return path.rsplit("\\", 1)[0]
                return path
        return rf"D:\DATA\987KInspr0001\Usr\Recipes\{device}\{step}"

    def _rebuild_place_buttons(self):
        while self.places_layout.count():
            item = self.places_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self.place_buttons = []
        for place in self.places:
            button = QPushButton(place["name"])
            button.setIcon(self.style().standardIcon(QStyle.SP_DirIcon))
            button.setIconSize(QSize(18, 18))
            button.setMinimumHeight(48)
            button.setCheckable(True)
            button.setToolTip(place["path"])
            button.clicked.connect(lambda checked=False, selected=place: self._select_place(selected))
            self.places_layout.addWidget(button)
            self.place_buttons.append((button, place))

    def _select_place(self, place):
        self.current_source = "local"
        self.local_button.setChecked(False)
        self.recent_button.setChecked(False)
        self._set_place_selection(place)
        self._populate_device_list()
        self._select_device_step(place["device"], place["step"])

    def _set_place_selection(self, selected_place):
        self.selected_place = selected_place
        for button, place in self.place_buttons:
            button.setChecked(place is selected_place)
        self.remove_place_button.setEnabled(selected_place is not None)

    def _remove_selected_place(self):
        if self.selected_place in self.places:
            self.places.remove(self.selected_place)
        self._set_place_selection(None)
        self._rebuild_place_buttons()

    def _add_input_recipe(self):
        recipe = self._recipe_from_inputs()
        if self.recipe_store is not None:
            recipe = self.recipe_store.save_recipe(recipe, event="Create Recipe")
        self.recipes.append(recipe)
        self._populate_device_list()
        self._select_device_step(recipe["device"], recipe["step"])

    def _recipe_from_inputs(self, base=None):
        recipe = dict(base or {})
        displayed_state = self.state_edit.text().strip()
        if base and base.get("state"):
            state = base.get("state")
        else:
            state = displayed_state
        status = recipe.get("status", "")
        if not status:
            status = "Valid" if "valid" in state.lower() and "invalid" not in state.lower() else "Incomplete"
        recipe.update(
            {
                "inspection": self.inspection_edit.text().strip(),
                "device": self.device_edit.text().strip(),
                "step": self.step_edit.text().strip(),
                "source": recipe.get("source") or "local",
                "recent": recipe.get("recent", True),
                "last_modified": recipe.get("last_modified") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "date_created": recipe.get("date_created") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "status": status,
                "approval": recipe.get("approval") or "Engineering",
                "software_version": recipe.get("software_version") or UI_VERSION,
                "wafer_orientation": recipe.get("wafer_orientation") or "180°",
                "auto_learn": recipe.get("auto_learn") or "No",
                "state": state,
                "path": self.path_edit.text().strip(),
                "recipe_filter": self.recipe_filter.currentText().strip(),
                "recipe_type": self.recipe_type.currentText().strip(),
            }
        )
        return recipe

    def _update_device_step_lists(self, recipe):
        device = recipe["device"]
        step = recipe["step"]
        if device and not self.device_list.findItems(device, Qt.MatchExactly):
            self.device_list.addItem(device)
        if step and not self.step_list.findItems(step, Qt.MatchExactly):
            self.step_list.addItem(step)

    def _current_device(self):
        item = self.device_list.currentItem()
        return item.text() if item else ""

    def _current_step(self):
        item = self.step_list.currentItem()
        return item.text() if item else ""

    def _device_changed(self):
        self._populate_step_list()

    def _step_changed(self):
        self._populate_recipes()

    def _select_step_by_name(self, step_name: str):
        matches = self.step_list.findItems(step_name, Qt.MatchExactly)
        if matches:
            self.step_list.setCurrentItem(matches[0])

    def _select_device_step(self, device: str, step: str):
        device_matches = self.device_list.findItems(device, Qt.MatchExactly)
        if device_matches:
            self.device_list.setCurrentItem(device_matches[0])
        step_matches = self.step_list.findItems(step, Qt.MatchExactly)
        if step_matches:
            self.step_list.setCurrentItem(step_matches[0])

    def _toggle_wafer_panel(self):
        self._set_wafer_visible(not getattr(self, "_wafer_open", False))

    def _host_width(self) -> int:
        parent = self.parentWidget()
        if parent is not None and parent.width() > 0:
            return parent.width()
        screen = QApplication.primaryScreen()
        if screen:
            return screen.availableGeometry().width()
        return self._compact_width

    def _panel_width_for(self, visible: bool) -> int:
        if not visible:
            return self._summary_width
        base = getattr(self, "_base_width", max(1, self.width() - self._summary_width))
        room = self._host_width() - base
        return max(self._summary_width, min(self._full_panel_width, room))

    def _set_wafer_visible(self, visible: bool, *, resize_window: bool = True):
        self._wafer_open = visible
        self.show_wafer_button.setText("Hide Wafer  <<" if visible else "Show Wafer  >>")
        self.wafer_panel.setVisible(True)
        if visible:
            self.wafer_panel.set_expanded(True)
            self.wafer_panel.set_visible_ports(self._current_load_port_choice())
        elif not resize_window:
            self.wafer_panel.set_expanded(False)
        if not resize_window:
            self._apply_wafer_width(self._panel_width_for(visible))
            return
        self._start_wafer_slide(visible)

    def _apply_wafer_width(self, width: int):
        width = max(self._summary_width, int(width))
        self.wafer_panel.setMinimumWidth(width)
        self.wafer_panel.setMaximumWidth(width)

    def _start_wafer_slide(self, visible: bool):
        current_panel = max(self.wafer_panel.width(), self._summary_width)
        if visible:
            self._base_width = max(1, self.width() - current_panel)
            self._recipe_x = self.x()
        base = getattr(self, "_base_width", max(1, self.width() - current_panel))
        panel_target = self._panel_width_for(visible)
        target_width = base + panel_target
        host = self._host_width()
        if target_width > host:
            target_width = host
            panel_target = max(self._summary_width, host - base)
        target_x = self.x() if visible else getattr(self, "_recipe_x", self.x())
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            right = available.x() + available.width()
            if target_x + target_width > right:
                target_x = max(available.x(), right - target_width)
        self._wafer_slide = {
            "x0": self.x(),
            "y": self.y(),
            "w0": self.width(),
            "h": self.height(),
            "x1": target_x,
            "w1": target_width,
            "p0": current_panel,
            "p1": panel_target,
            "collapse": not visible,
            "step": 0,
            "steps": 12,
        }
        if not hasattr(self, "_wafer_slide_timer"):
            self._wafer_slide_timer = QTimer(self)
            self._wafer_slide_timer.setInterval(16)
            self._wafer_slide_timer.timeout.connect(self._tick_wafer_slide)
        self._wafer_slide_timer.start()

    def _tick_wafer_slide(self):
        slide = getattr(self, "_wafer_slide", None)
        if not slide:
            self._wafer_slide_timer.stop()
            return
        slide["step"] += 1
        progress = min(1.0, slide["step"] / slide["steps"])
        eased = 1 - (1 - progress) ** 3
        width = int(slide["w0"] + (slide["w1"] - slide["w0"]) * eased)
        origin_x = int(slide["x0"] + (slide["x1"] - slide["x0"]) * eased)
        panel_width = int(slide["p0"] + (slide["p1"] - slide["p0"]) * eased)
        self._apply_wafer_width(panel_width)
        self.setGeometry(origin_x, slide["y"], max(width, 1), slide["h"])
        if progress >= 1:
            self._wafer_slide_timer.stop()
            self._finish_wafer_slide()

    def finish_wafer_slide(self):
        slide = getattr(self, "_wafer_slide", None)
        if not slide:
            return
        slide["step"] = slide["steps"]
        self._tick_wafer_slide()

    def _finish_wafer_slide(self):
        slide = self._wafer_slide
        self._apply_wafer_width(slide["p1"])
        self.setGeometry(slide["x1"], slide["y"], slide["w1"], slide["h"])
        if slide["collapse"]:
            self.wafer_panel.set_expanded(False)
        self._wafer_slide = None

    def _set_load_port(self, selected_text: str):
        for button in self.load_port_buttons:
            button.setChecked(button.text() == selected_text)
        self.wafer_panel.set_visible_ports(selected_text)

    def _current_load_port_choice(self) -> str:
        for button in self.load_port_buttons:
            if button.isChecked():
                return button.text()
        return "All"

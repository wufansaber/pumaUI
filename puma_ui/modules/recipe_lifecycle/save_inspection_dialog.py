from __future__ import annotations

from copy import deepcopy

from ...qt_compat import (
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QRadioButton,
    Qt,
    QTextEdit,
    QWidget,
)
from ..run_control.models import recipe_name_limit
from ..select_inspection.dialog import OpenInspectionRecipeDialog


def _recipe_name_limit(recipe_store) -> int:
    preferences = None
    config_path = None
    if recipe_store is not None:
        preferences = recipe_store.get_preferences()
        config_path = recipe_store.path.with_name("config.xml")
    return recipe_name_limit(preferences, config_path)


class SaveInspectionDialog(OpenInspectionRecipeDialog):
    """Save Inspection uses the Select Inspection window, without Show Wafer."""

    def __init__(self, recipe: dict, *, save_copy: bool = False, derivative: bool = False, recipe_store=None, parent=None):
        self.save_mode = True
        self.save_copy = save_copy
        self.derivative = derivative
        self.recipe_values = None
        self.source_recipe = deepcopy(recipe or {})
        self.original_name = str(self.source_recipe.get("inspection") or "New")
        self.recipe_name_limit = _recipe_name_limit(recipe_store)
        display = self._display_recipe(self.source_recipe)
        if recipe_store is not None:
            recipes = recipe_store.list_recipes()
            already_listed = any(
                item.get("inspection") == display.get("inspection")
                and item.get("device") == display.get("device")
                and item.get("step") == display.get("step")
                for item in recipes
            )
            if not already_listed:
                recipes = [display, *recipes]
        else:
            recipes = [display]
        super().__init__(
            parent=parent,
            recipe_store=recipe_store,
            recipe=display,
            recipes=recipes,
            show_wafer=False,
            bind_folders=recipe_store is not None,
        )
        self.setWindowTitle("Create Derivative Inspection" if derivative else "Save Inspection Recipe")
        suggested = self.original_name
        if save_copy:
            suggested = f"{suggested}_Copy"
        if self.derivative:
            suggested = f"{suggested}_Derivative"
        device = str(display.get("device") or "Device1")
        step = str(display.get("step") or "Layer1")
        self._select_device_step(device, step)
        self.name_edit.setText(suggested)
        self.device_edit.setText(device)
        self.step_edit.setText(step)
        if self.derivative:
            if self.type_combo.findText("Derivative") < 0:
                self.type_combo.addItem("Derivative")
            self.type_combo.setCurrentText("Derivative")

    @staticmethod
    def _display_recipe(recipe: dict) -> dict:
        display = deepcopy(recipe)
        display.setdefault("source", "local")
        display.setdefault("inspection", "New")
        display.setdefault("device", "Device1")
        display.setdefault("step", "Layer1")
        display.setdefault("status", "Incomplete")
        display.setdefault("approval", "Engineering")
        display.setdefault("recipe_type", "Normal")
        display.setdefault("path", "")
        display.setdefault("state", "")
        display.setdefault("wafer_orientation", "180°")
        return display

    def _install_mode_fields(self, layout, start_row: int) -> int:
        self.name_edit = self.inspection_edit
        self.recipe_table = self.table
        self.more_button = self.more_status_button
        self.filter_combo = self.recipe_filter
        self.type_combo = self.recipe_type
        self.state_label = self.state_edit
        self.name_edit.setToolTip(
            f"Recipe names can contain at most {self.recipe_name_limit} characters. "
            "Do not start a new name with an underscore."
        )

        self.production_radio = QRadioButton("Production")
        self.engineering_radio = QRadioButton("Engineering")
        if str(self.source_recipe.get("approval") or "Engineering") == "Production":
            self.production_radio.setChecked(True)
        else:
            self.engineering_radio.setChecked(True)
        approval = QWidget()
        approval_row = QHBoxLayout(approval)
        approval_row.setContentsMargins(0, 0, 0, 0)
        approval_row.addWidget(self.production_radio)
        approval_row.addWidget(self.engineering_radio)
        approval_row.addStretch(1)
        layout.addWidget(self._field_label("Approval"), start_row, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(approval, start_row, 1, 1, 3)

        self.comments_edit = QTextEdit(str(self.source_recipe.get("comments") or ""))
        self.comments_edit.setAcceptRichText(False)
        self.comments_edit.setPlaceholderText("Version, change reason, or operator note")
        self.comments_edit.setFixedHeight(64)
        comments_label = self._field_label("Comments")
        comments_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(comments_label, start_row + 1, 0, alignment=Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(self.comments_edit, start_row + 1, 1, 1, 3)
        return start_row + 2

    def _create_action_button(self) -> QPushButton:
        button = QPushButton("Save")
        button.clicked.connect(self._accept)
        return button

    def _open_selected(self):
        self._accept()

    def _show_status_details(self):
        self._show_recipe_status_more()
        self.status_dialog = type("StatusText", (), {})()
        self.status_dialog.detail_text = self.status_detail.toPlainText()

    def operation_names(self, recipe: dict) -> list[str]:
        names = ["Save Recipe"] if self._recipe_needs_save(recipe) else []
        names.extend(["Open in Explorer", "Refresh", "Delete"])
        return names

    def _comments_text(self) -> str:
        if hasattr(self.comments_edit, "toPlainText"):
            return self.comments_edit.toPlainText().strip()
        return self.comments_edit.text().strip()

    def _accept(self):
        name = self.name_edit.text().strip()
        device = self.device_edit.text().strip()
        step = self.step_edit.text().strip()
        if not name or not device or not step:
            QMessageBox.warning(self, "Save Inspection Recipe", "Inspection, Device, and Layer are required.")
            return
        if name.startswith("_") and (self.save_copy or self.derivative or name != self.original_name):
            QMessageBox.warning(
                self,
                "Save Inspection Recipe",
                "Inspection names cannot start with an underscore because that prefix is reserved for default files.",
            )
            return
        if len(name) > self.recipe_name_limit:
            QMessageBox.warning(
                self,
                "Save Inspection Recipe",
                f"Inspection names can contain at most {self.recipe_name_limit} characters.",
            )
            return
        self.recipe_values = {
            "inspection": name,
            "device": device,
            "step": step,
            "approval": "Production" if self.production_radio.isChecked() else "Engineering",
            "recipe_type": self.type_combo.currentText(),
            "save_filter": self.filter_combo.currentText(),
            "comments": self._comments_text(),
        }
        self.accept()

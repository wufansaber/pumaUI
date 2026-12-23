from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from ...qt_compat import (
    QEvent,
    QHBoxLayout,
    QIcon,
    QMessageBox,
    QPushButton,
    QRadioButton,
    Qt,
    QTextEdit,
    QWidget,
)
from ...recipe_store import recipe_key, safe_recipe_part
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
    """Browse destinations without writing an inspection until Save is accepted."""

    FILTER_CHOICES = ("All Recipes", "Normal", "FEM", "PWQ")
    DEFAULT_VISIBLE_COLUMN_KEYS = {"inspection", "last_modified", "status", "approval"}
    save_mode = True

    def __init__(self, recipe: dict, *, save_copy: bool = False, derivative: bool = False, recipe_store=None, parent=None):
        self.save_copy = save_copy
        self.derivative = derivative
        self.recipe_values = None
        self.source_recipe = deepcopy(recipe or {})
        self.original_name = str(self.source_recipe.get("inspection") or "New")
        self.recipe_name_limit = _recipe_name_limit(recipe_store)
        display = self._display_recipe(self.source_recipe)
        self.context_save_source = None
        recipes = self._library_rows(recipe_store, display)
        self._include_draft = any(row is display for row in recipes)
        super().__init__(
            parent=parent,
            recipe_store=recipe_store,
            recipe=display,
            recipes=recipes,
            show_wafer=False,
            bind_folders=False,
        )
        self.setWindowTitle("Create Derivative Inspection" if derivative else "Save Inspection Recipe")
        self._resize_for_screen(1050, 840, 740, 640)
        self.table.setAlternatingRowColors(True)
        device = str(display.get("device") or "Device1")
        step = str(display.get("step") or "Layer1")
        self._select_device_step(device, step)
        reserved = self.original_name.startswith("_")
        self._restore_destination({
            "inspection": "" if reserved else self.original_name,
            "device": device,
            "step": step,
        })
        suggested = self.original_name
        if save_copy or derivative:
            suffix = "_Derivative" if derivative else "_Copy"
            base = suggested.lstrip("_").strip() or "Inspection"
            suggested = base[:self.recipe_name_limit - len(suffix)] + suffix
        elif reserved:
            suggested = ""
            self.name_edit.setPlaceholderText("Enter a new inspection name")
        self.name_edit.setText(suggested)
        for field in (self.name_edit, self.device_edit, self.step_edit):
            field.installEventFilter(self)
        self.name_edit.setFocus()
        self.name_edit.selectAll()
        # Clicking the highlighted row again after typing should restore its name.
        self.table.itemClicked.connect(lambda _item: self._update_details())

    @staticmethod
    def _library_rows(store, display, include_draft=True):
        rows = store.list_recipes() if store else []
        for index, row in enumerate(rows):
            if recipe_key(row) == recipe_key(display):
                if display.get("dirty") and row.get("id") == display.get("id"):
                    rows[index] = {**row, **display, "path": row.get("path", "")}
                break
        else:
            # Keep the unsaved inspection visible without publishing a recipe folder.
            if include_draft:
                display.update(path="", dirty=True)
                rows.insert(0, display)
        return rows

    def _select_recipe(self, target):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if recipe_key(item.data(Qt.UserRole)) == recipe_key(target):
                self.table.selectRow(row)
                self._update_details()
                break

    def _refresh_recipes(self):
        if self.recipe_store is None:
            return
        target = self._destination()
        self.recipes = self._library_rows(self.recipe_store, self.bound_recipe, self._include_draft)
        self._populate_device_list()
        self._restore_destination(target)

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
        self.type_combo.setEditable(False)
        self.type_combo.addItems(["FEM", "PWQ", "Derivative"])
        self.type_combo.setEnabled(False)
        self.clear_recipe_filter_button.hide()
        self.name_edit.setToolTip(
            f"Use up to {self.recipe_name_limit} characters. A leading underscore is reserved for defaults. "
            "Enter a new name to keep the previous version."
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
        layout.addWidget(self._field_label("Approval"), 3, 0, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(approval, 3, 1, 1, 3)

        self.comments_edit = QTextEdit()
        self.comments_edit.setAcceptRichText(False)
        self.comments_edit.setPlainText(str(self.source_recipe.get("comments") or ""))
        self.comments_edit.setPlaceholderText(
            "Record the process step, setup values, application or reason for this change."
        )
        self.comments_edit.setToolTip(
            "Comments are saved in Recipe History with the date, user and event."
        )
        self.comments_edit.setFixedHeight(64)
        comments_label = self._field_label("Comments")
        comments_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(comments_label, start_row, 0, alignment=Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(self.comments_edit, start_row, 1, 1, 3)
        return start_row + 1

    def _destination(self):
        return {
            "inspection": self.name_edit.text().strip(),
            "device": self.device_edit.text().strip(),
            "step": self.step_edit.text().strip(),
        }

    def _restore_destination(self, target):
        # Never replace a typed destination with the first row after filtering.
        if any(recipe_key(row) == recipe_key(target) for row in self.visible_recipes):
            self._select_recipe(target)
        else:
            self.table.setCurrentCell(-1, -1)
            self.delete_button.setEnabled(False)
            self.path_open_button.setEnabled(False)
            self.name_edit.setText(target["inspection"])
            self.device_edit.setText(target["device"])
            self.step_edit.setText(target["step"])
            self._show_state(self.bound_recipe)
        self._sync_type(self._current_recipe() or self.bound_recipe)

    def _recipe_filter_changed(self, text):
        target = self._destination()
        super()._recipe_filter_changed(text)
        self._restore_destination(target)

    def _append_recipe_row(self, recipe):
        super()._append_recipe_row(recipe)
        item = self.table.item(self.table.rowCount() - 1, 2)
        item.setIcon(QIcon(self._state_icon(recipe)))

    def _state_icon(self, recipe):
        status = str(recipe.get("status")).lower().replace("-", "").replace(" ", "")
        return self._status_icon(self._recipe_is_invalid(recipe), warning=status == "nonoptimal")

    def _sync_type(self, recipe):
        kind = self.filter_combo.currentText()
        if kind == "All Recipes":
            kind = recipe.get("recipe_type") or "Normal"
        self.type_combo.setCurrentText("Derivative" if self.derivative else kind)

    def _update_details(self):
        super()._update_details()
        row = self._current_recipe()
        if not row:
            return
        self._sync_type(row)
        self._show_state(row)
        self.path_open_button.setEnabled(bool(row.get("path")) and Path(row["path"]).exists())
        self.delete_button.setEnabled(self._is_stored(row))
        if not self.search_text:
            orientation = row.get("wafer_orientation") or "180 deg"
            self.footer_label.setText(f"{len(self.visible_recipes)} Items    Wafer Orientation: {orientation}")

    def _clear_details(self):
        super()._clear_details()
        if self._current_device() and self._current_step():
            self.device_edit.setText(self._current_device())
            self.step_edit.setText(self._current_step())
            self._sync_type(self.bound_recipe)
            self._show_state(self.bound_recipe)

    def _mark_current_recipe_dirty(self):
        # Editing the destination never modifies the selected library record.
        if not self.loading_recipe_details:
            self._show_state(self.bound_recipe)

    def _show_state(self, recipe):
        self._status_recipe = recipe
        invalid = self._recipe_is_invalid(recipe)
        status = str(recipe.get("status") or "Incomplete")
        summary = "Recipe is Valid"
        if invalid:
            state = str(recipe.get("state") or "").strip()
            summary = status if not state else f"{status} - {state}"
        self.state_label.setText(summary)
        self.state_label.setCursorPosition(0)
        self.state_label.setToolTip(summary)
        self.state_icon.setPixmap(self._state_icon(recipe))
        self.state_icon.show()
        self.more_button.show()
        self.more_button.setEnabled(invalid)
        self._hide_recipe_status_more()

    def _show_recipe_status_more(self):
        recipe = self._status_recipe
        if not self._recipe_is_invalid(recipe):
            return
        reasons = recipe.get("state_details") or []
        details = [reasons] if isinstance(reasons, str) else list(reasons)
        alignment = recipe.get("alignment") or {}
        layout = recipe.get("wafer_map") or {}
        blank = (recipe.get("wafer_properties") or {}).get("type") == "Blank"
        if not blank and layout.get("die_corner_adjustment_required"):
            details.append("Adjust Die Corner in Wafer Map.")
        if not blank and alignment.get("derivative_origin_reselection_required") and not alignment.get("derivative_origin_reselected"):
            details.append("Reselect the alignment site or die origin.")
        if str(recipe.get("status")).lower() == "incomplete":
            if (recipe.get("wafer_properties") or {}).get("type") != "Blank":
                if not alignment.get("sites_defined"):
                    details.append("Define the wafer alignment sites.")
                if not layout.get("die_pattern_defined"):
                    details.append("Define Die Values in Wafer Map.")
            tests = [test for test in recipe.get("tests", []) if test.get("mode") != "No Test"]
            if not tests:
                details.append("Define at least one inspection test.")
            for index, test in enumerate(tests, 1):
                title = test.get("name") or f"Test {index}"
                for message in test.get("validation_errors") or []:
                    details.append(f"{title} - {message}")
        report = dict(recipe, state_details=list(dict.fromkeys(details)))
        self.status_detail.setHtml(self._recipe_status_html(report))
        self.status_detail_panel.show()

    def _is_stored(self, row):
        if not self.recipe_store or not row or not row.get("id"):
            return False
        stored = self.recipe_store.get_recipe(row["id"])
        return bool(stored and recipe_key(stored) == recipe_key(row))

    def _delete_current_recipe(self):
        if self._is_stored(self._current_recipe()):
            super()._delete_current_recipe()

    def _save_current_recipe(self):
        row = self._current_recipe()
        if self._recipe_needs_save(row):
            self.context_save_source = row if self._is_stored(row) else self.source_recipe
            self._accept()
            if not self.recipe_values:
                self.context_save_source = None

    def _create_action_button(self) -> QPushButton:
        button = QPushButton("Save")
        button.setDefault(True)
        button.clicked.connect(self._accept)
        return button

    def eventFilter(self, watched, event):
        # A typed destination is valid even when no library row is selected.
        if (event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and watched in (self.name_edit, self.device_edit, self.step_edit)):
            self._accept()
            return True
        return super().eventFilter(watched, event)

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

    def _accept(self):
        target = self._destination()
        name, device, step = target["inspection"], target["device"], target["step"]
        if not name or not device or not step:
            QMessageBox.warning(self, "Save Inspection Recipe", "Inspection, Device Id, and Step Id are required.")
            return
        for part in (name, device, step):
            if safe_recipe_part(part, "") != part or Path(part).is_reserved() or any(ord(c) < 32 for c in part):
                QMessageBox.warning(self, "Save Inspection Recipe", "Enter valid file and folder names without paths.")
                return
        if name.startswith("_"):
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
            **target,
            "approval": "Production" if self.production_radio.isChecked() else "Engineering",
            "production": self.production_radio.isChecked(),
            "recipe_type": self.type_combo.currentText(),
            "save_filter": self.filter_combo.currentText(),
            "comments": self.comments_edit.toPlainText().strip(),
        }
        self.accept()

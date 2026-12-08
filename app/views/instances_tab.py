from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.models.settings import Settings
from app.services import instance_service
from app.views.dialogue import BinaryChoiceDialog, show_warning


class _NameDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        title: str,
        name: str = "",
        copy_from: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self._settings = settings
        self._original = name
        layout = QVBoxLayout(self)

        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText(self.tr("Name"))
        self.name_edit.selectAll()
        layout.addWidget(self.name_edit)

        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: #e05252;")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.copy_checkbox: QCheckBox | None = None
        if copy_from is not None:
            self.copy_checkbox = QCheckBox(
                self.tr('Copy mods, settings and saves from "{name}"').format(
                    name=copy_from
                )
            )
            layout.addWidget(self.copy_checkbox)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.name_edit.textChanged.connect(self._validate)
        self._validate()
        self.setMinimumWidth(360)

    @property
    def name(self) -> str:
        return self.name_edit.text().strip()

    def _validate(self) -> None:
        name = self.name
        error = (
            None
            if name == self._original
            else instance_service.validate_name(self._settings, name)
        )
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(error is None and name != self._original)
        self.error_label.setText(error or "")
        self.error_label.setVisible(bool(name) and error is not None)


class InstancesTab(QWidget):
    switch_requested = Signal(str)
    instances_changed = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings

        layout = QHBoxLayout(self)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._switch())
        self.list.currentItemChanged.connect(lambda *_: self._update_buttons())
        layout.addWidget(self.list, 1)

        buttons = QVBoxLayout()
        self.new_button = QPushButton(self.tr("New…"))
        self.switch_button = QPushButton(self.tr("Switch"))
        self.rename_button = QPushButton(self.tr("Rename…"))
        self.delete_button = QPushButton(self.tr("Delete"))
        self.new_button.clicked.connect(self._new)
        self.switch_button.clicked.connect(self._switch)
        self.rename_button.clicked.connect(self._rename)
        self.delete_button.clicked.connect(self._delete)
        for button in (
            self.new_button,
            self.switch_button,
            self.rename_button,
            self.delete_button,
        ):
            button.setMinimumWidth(120)
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.refresh()

    def refresh(self) -> None:
        selected = self._selected() or self.settings.current_instance
        self.list.clear()
        for name in self.settings.instances:
            item = QListWidgetItem(name)
            if name == self.settings.current_instance:
                font = QFont(item.font())
                font.setBold(True)
                item.setFont(font)
                item.setText(f"{name}  ✓")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)
            if name == selected:
                self.list.setCurrentItem(item)
        self._update_buttons()

    def _selected(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _update_buttons(self) -> None:
        selected = self._selected()
        is_current = selected == self.settings.current_instance
        self.switch_button.setEnabled(selected is not None and not is_current)
        self.rename_button.setEnabled(selected is not None)
        self.delete_button.setEnabled(selected is not None and not is_current)

    def _new(self) -> None:
        dialog = _NameDialog(
            self.settings,
            self.tr("New Instance"),
            copy_from=self.settings.current_instance,
            parent=self,
        )
        if not dialog.exec():
            return
        assert dialog.copy_checkbox is not None
        try:
            instance_service.create_instance(
                self.settings, dialog.name, dialog.copy_checkbox.isChecked()
            )
        except Exception as e:
            show_warning(
                title=self.tr("Couldn't create instance"), text=str(e), parent=self
            )
            return
        self.refresh()
        self.instances_changed.emit()

    def _switch(self) -> None:
        name = self._selected()
        if name and name != self.settings.current_instance:
            self.switch_requested.emit(name)

    def _rename(self) -> None:
        old = self._selected()
        if old is None:
            return
        dialog = _NameDialog(
            self.settings, self.tr("Rename Instance"), name=old, parent=self
        )
        if not dialog.exec():
            return
        try:
            instance_service.rename_instance(self.settings, old, dialog.name)
        except Exception as e:
            show_warning(
                title=self.tr("Couldn't rename instance"), text=str(e), parent=self
            )
            return
        self.list.currentItem().setData(Qt.ItemDataRole.UserRole, dialog.name)
        self.refresh()
        self.instances_changed.emit()

    def _delete(self) -> None:
        name = self._selected()
        if name is None:
            return
        confirm = BinaryChoiceDialog(
            title=self.tr("Delete Instance"),
            text=self.tr('Delete "{name}"?').format(name=name),
            information=self.tr("Its mods, settings and saves will be deleted."),
            positive_text=self.tr("Delete"),
            parent=self,
        )
        if not confirm.exec_is_positive():
            return
        instance_service.delete_instance(self.settings, name)
        self.refresh()
        self.instances_changed.emit()

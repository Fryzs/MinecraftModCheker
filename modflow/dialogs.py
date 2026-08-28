from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .models import CheckSeverity, ScanResult, ScanStatus
from .ui import IconSet, UiTheme


def show_scan_result_details(
    parent: QWidget,
    result: ScanResult,
    theme: UiTheme,
    icons: IconSet,
) -> None:
    severity_labels = {
        CheckSeverity.INFO: "Інфо",
        CheckSeverity.WARNING: "Увага",
        CheckSeverity.BLOCKED: "Блок",
    }
    lines = [
        f"[{severity_labels[check.severity]}] {check.title}"
        + (f": {check.details}" if check.details else "")
        for check in result.checks
    ] or ["Додаткових зауважень немає."]

    dialog = QDialog(parent)
    dialog.setWindowTitle(result.display_name)
    dialog.setObjectName("detailsDialog")
    dialog.resize(760, 520)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 16)
    layout.setSpacing(16)

    header = QHBoxLayout()
    icon_name, icon_color = {
        ScanStatus.CLEAN: ("circle-check-big", theme.positive),
        ScanStatus.WARNING: ("triangle-alert", theme.warning),
        ScanStatus.BLOCKED: ("circle-x", theme.danger),
    }[result.status]
    icon_label = QLabel()
    icon_label.setPixmap(icons.pixmap(icon_name, 34, icon_color))
    header.addWidget(icon_label)
    heading = QVBoxLayout()
    heading.setSpacing(4)
    title = QLabel(result.display_name)
    title.setObjectName("sectionTitle")
    heading.addWidget(title)
    filename = QLabel(result.path.name)
    filename.setObjectName("secondaryLabel")
    filename.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    heading.addWidget(filename)
    header.addLayout(heading, 1)
    status_label = QLabel(
        {
            ScanStatus.CLEAN: "Перевірено",
            ScanStatus.WARNING: "Потребує уваги",
            ScanStatus.BLOCKED: "Заблоковано",
        }[result.status]
    )
    status_label.setObjectName(
        {
            ScanStatus.CLEAN: "positiveBadge",
            ScanStatus.WARNING: "warningBadge",
            ScanStatus.BLOCKED: "dangerBadge",
        }[result.status]
    )
    header.addWidget(status_label)
    layout.addLayout(header)

    metadata = QFrame()
    metadata.setObjectName("contextPanel")
    metadata_layout = QGridLayout(metadata)
    metadata_layout.setContentsMargins(16, 12, 16, 12)
    metadata_layout.setHorizontalSpacing(18)
    metadata_layout.setVerticalSpacing(7)
    values = [
        ("SHA-256", result.sha256 or "недоступний"),
        ("Mod ID", ", ".join(result.metadata.mod_ids) or "не визначено"),
        ("Завантажувач", result.metadata.loader),
        ("Minecraft", result.metadata.minecraft_range or "не визначено"),
    ]
    for row, (label_text, value_text) in enumerate(values):
        label = QLabel(label_text)
        label.setObjectName("fieldLabel")
        metadata_layout.addWidget(label, row, 0)
        value = QLabel(value_text)
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        metadata_layout.addWidget(value, row, 1)
    metadata_layout.setColumnStretch(1, 1)
    layout.addWidget(metadata)

    checks_title = QLabel("Журнал перевірки")
    checks_title.setObjectName("fieldLabel")
    layout.addWidget(checks_title)
    text = QPlainTextEdit("\n".join(lines))
    text.setObjectName("detailText")
    text.setReadOnly(True)
    layout.addWidget(text, 1)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
    if close_button is not None:
        close_button.setText("Закрити")
    copy_button = buttons.addButton(
        "Копіювати SHA-256",
        QDialogButtonBox.ButtonRole.ActionRole,
    )
    copy_button.setIcon(icons.icon("package-check"))
    copy_button.setEnabled(bool(result.sha256))
    copy_button.clicked.connect(lambda: QApplication.clipboard().setText(result.sha256))
    open_button = buttons.addButton(
        "Відкрити розташування",
        QDialogButtonBox.ButtonRole.ActionRole,
    )
    open_button.setIcon(icons.icon("external-link"))
    open_button.clicked.connect(
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.path.parent)))
    )
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()

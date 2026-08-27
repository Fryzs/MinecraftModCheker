from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from . import ORGANIZATION_NAME, SETTINGS_NAME


class AppPreferences:
    """Typed access to the small set of persisted desktop preferences."""

    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings or QSettings(ORGANIZATION_NAME, SETTINGS_NAME)

    @property
    def auto_sync_on_startup(self) -> bool:
        return self._settings.value("autoSyncOnStartup", True, type=bool)

    @auto_sync_on_startup.setter
    def auto_sync_on_startup(self, enabled: bool) -> None:
        self._settings.setValue("autoSyncOnStartup", enabled)

    def manual_mod_folders(self) -> list[str]:
        value = self._settings.value("manualModFolders", [])
        if isinstance(value, str):
            return [value] if value else []
        return [str(item) for item in value or [] if str(item)]

    def remember_mod_folder(self, path: Path) -> bool:
        normalized = str(path)
        folders = self.manual_mod_folders()
        if normalized in folders:
            return False
        folders.append(normalized)
        self._settings.setValue("manualModFolders", folders)
        return True

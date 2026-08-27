from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from PySide6.QtCore import QSettings

from modflow.preferences import AppPreferences


class AppPreferencesTests(unittest.TestCase):
    def test_preferences_are_typed_and_do_not_duplicate_manual_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(
                str(Path(directory) / "mod-flow.ini"),
                QSettings.Format.IniFormat,
            )
            preferences = AppPreferences(settings)
            mods_dir = Path(directory) / "Minecraft" / "mods"

            self.assertTrue(preferences.auto_sync_on_startup)
            preferences.auto_sync_on_startup = False
            self.assertFalse(preferences.auto_sync_on_startup)
            self.assertTrue(preferences.remember_mod_folder(mods_dir))
            self.assertFalse(preferences.remember_mod_folder(mods_dir))
            self.assertEqual(preferences.manual_mod_folders(), [str(mods_dir)])


if __name__ == "__main__":
    unittest.main()

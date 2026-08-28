from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from modflow import APP_ID, APP_NAME  # noqa: E402
from modflow.application import ModFlowWindow, configure_application  # noqa: E402
from modflow.models import RuntimeState  # noqa: E402
from modflow.targets import target_from_path  # noqa: E402
from modflow.ui import (  # noqa: E402
    GRID,
    InstanceComboBox,
    InstancePreviewDelegate,
    TARGET_SUBTITLE_ROLE,
)


class QtApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_application_publishes_the_packaged_desktop_identity(self) -> None:
        configure_application(self.app)

        self.assertEqual(self.app.applicationName(), APP_NAME)
        self.assertEqual(self.app.applicationDisplayName(), APP_NAME)
        self.assertEqual(self.app.desktopFileName(), APP_ID)
        self.assertFalse(self.app.windowIcon().isNull())

    def test_window_starts_with_discovered_mod_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory) / "Minecraft"
            (game / "mods").mkdir(parents=True)
            target = target_from_path(game, name="Test Minecraft", source="test")

            with (
                patch("modflow.application.discover_mod_targets", return_value=[target]),
                patch("modflow.application.has_credentials_hint", return_value=False),
                patch(
                    "modflow.application.target_runtime_state",
                    return_value=RuntimeState.STOPPED,
                ),
            ):
                window = ModFlowWindow()
                window.show()
                self.app.processEvents()

                self.assertTrue(window.isVisible())
                self.assertEqual(window.current_target, target)
                self.assertIsInstance(window.target_combo, InstanceComboBox)
                self.assertEqual(window.target_combo.currentText(), "Test Minecraft")
                self.assertEqual(window.target_combo.toolTip(), str(target.mods_dir))
                self.assertFalse(window.target_combo.itemIcon(0).isNull())
                self.assertIsInstance(window.target_combo.itemDelegate(), InstancePreviewDelegate)
                self.assertFalse(window.icons.icon("chevron-down").isNull())
                self.assertEqual(window.target_combo.iconSize().width(), GRID * 10)
                self.assertEqual(window.header_add_button.iconSize().width(), GRID * 6)
                self.assertIn(
                    "Minecraft не визначено",
                    window.target_combo.itemData(0, TARGET_SUBTITLE_ROLE),
                )
                self.assertEqual(window.mods_count_badge.text(), "0 JAR")
                self.assertFalse(hasattr(window, "target_path_label"))
                self.assertEqual(window.view_state, "idle")
                self.assertTrue(window.add_action.isEnabled())
                self.assertFalse(window.add_action.icon().isNull())
                self.assertIs(window.header_add_button.defaultAction(), window.add_action)
                self.assertIs(window.header_audit_button.defaultAction(), window.audit_action)
                self.assertFalse(hasattr(window, "idle_add_button"))
                self.assertFalse(hasattr(window, "idle_audit_button"))
                self.assertTrue(window.idle_drive_button.icon().isNull())
                self.assertLess(
                    window.target_label.geometry().bottom(),
                    window.target_combo.geometry().top(),
                )
                self.assertFalse(window.windowIcon().isNull())
                self.assertIsNotNone(window.result_tree.itemDelegateForColumn(1))
                self.assertIn("QPushButton#syncPrimaryButton", window.styleSheet())
                self.assertFalse(window.runtime_banner.isVisible())
                self.assertEqual(window.runtime_title_label.text(), "Підключіть Google Drive")
                self.assertFalse(window.runtime_refresh_button.isVisible())
                self.assertEqual(window.sync_title.text(), "Підключити Google Drive")
                self.assertEqual(window.idle_drive_button.text(), "Підключити Drive")
                self.assertGreaterEqual(window._font_id, 0)

                grid_layouts = (
                    window.centralWidget().layout(),
                    window.app_header.layout(),
                    window.context_panel.layout(),
                    window.runtime_banner.layout(),
                    window.sync_panel.layout(),
                )
                for checked_layout in grid_layouts:
                    margins = checked_layout.contentsMargins()
                    values = (
                        margins.left(),
                        margins.top(),
                        margins.right(),
                        margins.bottom(),
                    )
                    if checked_layout.spacing() >= 0:
                        values += (checked_layout.spacing(),)
                    else:
                        values += (
                            checked_layout.horizontalSpacing(),
                            checked_layout.verticalSpacing(),
                        )
                    self.assertTrue(all(value % GRID == 0 for value in values), values)
                self.assertEqual(window.runtime_accent.width(), GRID)
                self.assertEqual(window.brand_label.width(), GRID * 12)
                stable_dimensions = (
                    int(value)
                    for value in re.findall(
                        r"(?:min|max)-(?:height|width):\s*(\d+)px",
                        window.styleSheet(),
                    )
                )
                self.assertTrue(
                    all(value == 1 or value % GRID == 0 for value in stable_dimensions)
                )

                window.close()
                self.app.processEvents()

    def test_startup_never_starts_drive_sync(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory) / "Minecraft"
            (game / "mods").mkdir(parents=True)
            target = target_from_path(game, name="Test Minecraft", source="test")

            with (
                patch("modflow.application.discover_mod_targets", return_value=[target]),
                patch("modflow.application.has_credentials_hint", return_value=True),
                patch(
                    "modflow.application.target_runtime_state",
                    return_value=RuntimeState.STOPPED,
                ),
                patch.object(ModFlowWindow, "_start_drive_sync") as start_sync,
            ):
                window = ModFlowWindow()
                self.app.processEvents()

            start_sync.assert_not_called()
            self.assertFalse(hasattr(window, "auto_sync_checkbox"))
            self.assertEqual(window.idle_drive_button.text(), "Перевірити оновлення")
            window.close()
            self.app.processEvents()

    def test_widget_palette_change_does_not_restart_theme_refresh(self) -> None:
        with (
            patch("modflow.application.discover_mod_targets", return_value=[]),
            patch("modflow.application.has_credentials_hint", return_value=False),
        ):
            window = ModFlowWindow()

        self.app.processEvents()
        selection_delegate = window.selection_delegate
        status_delegate = window.status_delegate

        with patch.object(window, "_refresh_theme") as refresh_theme:
            self.app.sendEvent(window, QEvent(QEvent.Type.PaletteChange))
            self.app.processEvents()

        refresh_theme.assert_not_called()
        window._apply_icons()
        self.assertIs(window.selection_delegate, selection_delegate)
        self.assertIs(window.status_delegate, status_delegate)

        with patch.object(window, "_refresh_theme") as refresh_theme:
            self.app.sendEvent(
                window,
                QEvent(QEvent.Type.ApplicationPaletteChange),
            )
            self.app.processEvents()

        refresh_theme.assert_called_once_with()

        window.close()
        self.app.processEvents()

    def test_packaged_entrypoint_gui_smoke_mode_exits_cleanly(self) -> None:
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"
        environment["MODFLOW_GUI_SMOKE_TEST"] = "1"
        process = subprocess.run(
            [sys.executable, "modflow_app.py"],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
        self.assertEqual(process.returncode, 0, process.stderr)


if __name__ == "__main__":
    unittest.main()

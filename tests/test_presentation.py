from __future__ import annotations

import unittest

from modflow.models import RuntimeState, SyncState
from modflow.presentation import BannerAction, status_banner


class StatusBannerTests(unittest.TestCase):
    def test_missing_target_has_priority_over_sync_state(self) -> None:
        banner = status_banner(
            target_ready=False,
            credentials_ready=True,
            runtime_state=RuntimeState.STOPPED,
            sync_state=SyncState.CURRENT,
            sync_message="",
        )

        self.assertEqual(banner.tone, "error")
        self.assertTrue(banner.visible)
        self.assertEqual(banner.icon, "state-folder")
        self.assertIn("Теку mods", banner.title)

    def test_running_game_exposes_only_the_runtime_refresh_action(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.RUNNING,
            sync_state=SyncState.READY,
            sync_message="",
        )

        self.assertEqual(banner.tone, "running")
        self.assertTrue(banner.visible)
        self.assertEqual(banner.action, BannerAction.REFRESH_RUNTIME)
        self.assertEqual(banner.action_icon, "refresh-cw")

    def test_checking_state_keeps_the_install_safety_message(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.UNKNOWN,
            sync_state=SyncState.CHECKING,
            sync_message="Завантаження",
        )

        self.assertEqual(banner.tone, "checking")
        self.assertFalse(banner.visible)
        self.assertIn("Завантаження", banner.body)
        self.assertIn("заблокованим", banner.body)

    def test_ready_state_waits_for_explicit_user_action(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.STOPPED,
            sync_state=SyncState.READY,
            sync_message="",
        )

        self.assertEqual(banner.tone, "ready")
        self.assertFalse(banner.visible)
        self.assertIn("Запустіть перевірку", banner.body)
        self.assertEqual(banner.action, BannerAction.NONE)


if __name__ == "__main__":
    unittest.main()

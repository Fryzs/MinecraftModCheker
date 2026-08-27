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
            auto_sync_enabled=True,
        )

        self.assertEqual(banner.tone, "error")
        self.assertEqual(banner.icon, "folder-search")
        self.assertIn("Теку mods", banner.title)

    def test_running_game_exposes_only_the_runtime_refresh_action(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.RUNNING,
            sync_state=SyncState.READY,
            sync_message="",
            auto_sync_enabled=True,
        )

        self.assertEqual(banner.tone, "running")
        self.assertEqual(banner.action, BannerAction.REFRESH_RUNTIME)
        self.assertEqual(banner.action_icon, "refresh-cw")

    def test_checking_state_keeps_the_install_safety_message(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.UNKNOWN,
            sync_state=SyncState.CHECKING,
            sync_message="Завантаження",
            auto_sync_enabled=False,
        )

        self.assertEqual(banner.tone, "checking")
        self.assertIn("Завантаження", banner.body)
        self.assertIn("заблокованим", banner.body)

    def test_ready_state_reports_disabled_automatic_check(self) -> None:
        banner = status_banner(
            target_ready=True,
            credentials_ready=True,
            runtime_state=RuntimeState.STOPPED,
            sync_state=SyncState.READY,
            sync_message="",
            auto_sync_enabled=False,
        )

        self.assertEqual(banner.tone, "ready")
        self.assertIn("вимкнена", banner.body)
        self.assertEqual(banner.action, BannerAction.NONE)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest

from modflow.tasks import CancellationToken, TaskCancelled


class CancellationTokenTests(unittest.TestCase):
    def test_cancellation_runs_registered_interrupt_once(self) -> None:
        calls: list[str] = []
        token = CancellationToken()
        token.add_cancel_callback(lambda: calls.append("closed"))

        token.cancel()
        token.cancel()

        self.assertEqual(calls, ["closed"])
        with self.assertRaises(TaskCancelled):
            token.raise_if_cancelled()

    def test_unregistered_interrupt_is_not_called(self) -> None:
        calls: list[str] = []
        token = CancellationToken()
        unregister = token.add_cancel_callback(lambda: calls.append("closed"))

        unregister()
        token.cancel()

        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

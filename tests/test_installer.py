from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modflow.installer import InstallError, install_results
from modflow.models import RuntimeState
from modflow.scanner import scan_many

from test_scanner import make_target, write_forge_jar


class InstallerTests(unittest.TestCase):
    def test_replaces_only_conflict_and_writes_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            old = target.mods_dir / "example-old.jar"
            unrelated = target.mods_dir / "keep-me.jar"
            candidate = root / "example-new.jar"
            write_forge_jar(old)
            write_forge_jar(unrelated, metadata=b'modLoader="javafml"\n[[mods]]\nmodId="keepme"\n')
            write_forge_jar(candidate, class_bytes=b"\xca\xfe\xba\xbenew bytecode")
            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=True
            )[0]

            progress = []
            with patch(
                "modflow.installer.target_runtime_state",
                return_value=RuntimeState.STOPPED,
            ):
                receipt = install_results([result], target, progress=progress.append)

            self.assertTrue((target.mods_dir / candidate.name).is_file())
            self.assertFalse(old.exists())
            self.assertTrue(unrelated.is_file())
            self.assertEqual(len(receipt.quarantined), 1)
            self.assertEqual(receipt.quarantined[0].name, old.name)
            payload = json.loads(receipt.receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["installed"][0]["sha256"], result.sha256)
            self.assertEqual(payload["quarantined"][0]["original"], str(old))
            phases = {update.phase for update in progress}
            self.assertTrue({"prepare", "quarantine", "commit", "receipt"} <= phases)

    def test_refuses_to_modify_running_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            candidate = root / "example.jar"
            write_forge_jar(candidate)
            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=True
            )[0]

            with patch(
                "modflow.installer.target_runtime_state",
                return_value=RuntimeState.RUNNING,
            ):
                with self.assertRaisesRegex(InstallError, "Повністю закрийте гру"):
                    install_results([result], target)

            self.assertFalse((target.mods_dir / candidate.name).exists())


if __name__ == "__main__":
    unittest.main()

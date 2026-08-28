from __future__ import annotations

import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from modflow.models import ModTarget, ScanResult, ScanStatus
from modflow.scanner import minecraft_range_matches, scan_many


FORGE_METADATA = b"""
modLoader="javafml"
loaderVersion="[47,)"
license="MIT"
[[mods]]
modId="examplemod"
version="1.2.3"
displayName="Example Mod"
[[dependencies.examplemod]]
modId="minecraft"
mandatory=true
versionRange="[1.20.1,1.21)"
ordering="NONE"
side="BOTH"
"""


def make_target(root: Path, *, loader: str = "forge") -> ModTarget:
    game_dir = root / "instance" / ".minecraft"
    mods_dir = game_dir / "mods"
    mods_dir.mkdir(parents=True)
    return ModTarget(
        target_id="test",
        name="Test",
        game_dir=game_dir,
        mods_dir=mods_dir,
        source="test",
        minecraft_version="1.20.1",
        loader=loader,
        loader_version="47.4.10" if loader == "forge" else "0.16.0",
    )


def write_forge_jar(
    path: Path,
    *,
    metadata: bytes = FORGE_METADATA,
    class_bytes: bytes = b"\xca\xfe\xba\xbeplain bytecode",
) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("META-INF/mods.toml", metadata)
        archive.writestr("example/Example.class", class_bytes)


class VersionRangeTests(unittest.TestCase):
    def test_maven_range(self) -> None:
        self.assertTrue(minecraft_range_matches("[1.20.1,1.21)", "1.20.1"))
        self.assertFalse(minecraft_range_matches("[1.21,1.22)", "1.20.1"))
        self.assertTrue(minecraft_range_matches("[1.20.1]", "1.20.1"))

    def test_fabric_style_comparators(self) -> None:
        self.assertTrue(minecraft_range_matches(">=1.20 <1.21", "1.20.1"))
        self.assertFalse(minecraft_range_matches(">=1.21", "1.20.1"))
        self.assertTrue(minecraft_range_matches("1.20.x", "1.20.1"))

    def test_ambiguous_forge_union_does_not_false_block(self) -> None:
        self.assertIsNone(minecraft_range_matches("[1.20, 1.20.1,)", "1.20.1"))


class JarScannerTests(unittest.TestCase):
    def test_scans_multiple_jars_concurrently_and_preserves_input_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            paths = [root / f"candidate-{index}.jar" for index in range(6)]
            lock = threading.Lock()
            overlap = threading.Event()
            active = 0
            max_active = 0

            def delayed_scan(path, _target, *, source_kind, cancellation):
                nonlocal active, max_active
                with lock:
                    active += 1
                    max_active = max(max_active, active)
                    if active >= 2:
                        overlap.set()
                try:
                    overlap.wait(timeout=1)
                    cancellation.raise_if_cancelled()
                    time.sleep(0.01)
                    return ScanResult(path=path, source_kind=source_kind)
                finally:
                    with lock:
                        active -= 1

            with patch("modflow.scanner.scan_jar", side_effect=delayed_scan):
                results = scan_many(
                    paths,
                    target,
                    run_clamav=False,
                    compare_installed=False,
                )

        self.assertGreaterEqual(max_active, 2)
        self.assertEqual([result.path for result in results], paths)

    def test_warns_when_target_compatibility_is_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game_dir = root / "game"
            mods_dir = game_dir / "mods"
            mods_dir.mkdir(parents=True)
            target = ModTarget(
                target_id="unknown",
                name="Unknown target",
                game_dir=game_dir,
                mods_dir=mods_dir,
                source="test",
            )
            candidate = root / "example.jar"
            write_forge_jar(candidate)

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=False
            )[0]

            self.assertEqual(result.status, ScanStatus.WARNING)
            codes = {check.code for check in result.checks}
            self.assertIn("loader-not-verified", codes)
            self.assertIn("minecraft-not-verified", codes)

    def test_reports_file_and_inventory_progress(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            first = root / "first.jar"
            second = root / "second.jar"
            write_forge_jar(first)
            write_forge_jar(second)
            progress = []

            scan_many(
                [first, second],
                target,
                run_clamav=False,
                compare_installed=True,
                progress=progress.append,
            )

            scan_updates = [update for update in progress if update.phase == "scan"]
            self.assertEqual((scan_updates[-1].completed, scan_updates[-1].total), (2, 2))
            self.assertIn("inventory", {update.phase for update in progress})

    def test_reads_forge_metadata_and_accepts_compatible_jar(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            candidate = root / "example.jar"
            write_forge_jar(candidate)

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=True
            )[0]

            self.assertEqual(result.status, ScanStatus.CLEAN)
            self.assertEqual(result.metadata.mod_ids, ("examplemod",))
            self.assertEqual(result.metadata.loader, "forge")
            self.assertEqual(result.metadata.minecraft_range, "[1.20.1,1.21)")
            self.assertEqual(len(result.sha256), 64)

    def test_blocks_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            candidate = root / "unsafe.jar"
            with zipfile.ZipFile(candidate, "w") as archive:
                archive.writestr("../payload.sh", "echo bad")

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=False
            )[0]

            self.assertEqual(result.status, ScanStatus.BLOCKED)
            self.assertIn("archive-path", {check.code for check in result.checks})

    def test_blocks_loader_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            candidate = root / "fabric.jar"
            with zipfile.ZipFile(candidate, "w") as archive:
                archive.writestr(
                    "fabric.mod.json",
                    '{"schemaVersion":1,"id":"fabric-only","version":"1.0",'
                    '"name":"Fabric only","depends":{"minecraft":"1.20.x"}}',
                )

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=False
            )[0]

            self.assertEqual(result.status, ScanStatus.BLOCKED)
            self.assertIn("loader-mismatch", {check.code for check in result.checks})

    def test_blocks_neoforge_jar_in_forge_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            candidate = root / "neoforge.jar"
            with zipfile.ZipFile(candidate, "w") as archive:
                archive.writestr(
                    "META-INF/neoforge.mods.toml",
                    'modLoader="javafml"\n[[mods]]\nmodId="neoforge_only"\nversion="1"\n',
                )

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=False
            )[0]

            self.assertEqual(result.status, ScanStatus.BLOCKED)
            self.assertIn("loader-mismatch", {check.code for check in result.checks})

    def test_finds_same_mod_id_without_touching_unrelated_jar(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            old = target.mods_dir / "example-old.jar"
            unrelated = target.mods_dir / "unrelated.jar"
            candidate = root / "example-new.jar"
            write_forge_jar(old)
            write_forge_jar(candidate, class_bytes=b"\xca\xfe\xba\xbenew bytecode")
            with zipfile.ZipFile(unrelated, "w") as archive:
                archive.writestr(
                    "fabric.mod.json",
                    '{"schemaVersion":1,"id":"unrelated","version":"1.0"}',
                )

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=True
            )[0]

            self.assertEqual(result.conflicts, (old,))
            self.assertNotIn(unrelated, result.conflicts)

    def test_identical_installed_jar_is_not_offered_as_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_target(root)
            installed = target.mods_dir / "example.jar"
            candidate = root / "same-bytes.jar"
            write_forge_jar(installed)
            write_forge_jar(candidate)

            result = scan_many(
                [candidate], target, run_clamav=False, compare_installed=True
            )[0]

            codes = {check.code for check in result.checks}
            self.assertTrue(result.already_installed)
            self.assertEqual(result.conflicts, ())
            self.assertIn("already-installed", codes)
            self.assertNotIn("replace", codes)


if __name__ == "__main__":
    unittest.main()

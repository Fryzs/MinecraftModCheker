from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import psutil

from modflow.models import RuntimeState
from modflow.targets import discover_mod_targets, target_from_path, target_runtime_state


class TargetDiscoveryTests(unittest.TestCase):
    def test_discovers_standard_linux_minecraft_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            mods = home / ".minecraft" / "mods"
            mods.mkdir(parents=True)

            targets = discover_mod_targets(
                system="Linux",
                home=home,
                environ={"XDG_DATA_HOME": str(home / ".local/share")},
            )

            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].mods_dir, mods.resolve())
            self.assertEqual(targets[0].name, "Minecraft")
            self.assertEqual(targets[0].source, "standard")

    def test_discovers_windows_profile_under_known_application_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "User"
            appdata = home / "AppData/Roaming"
            mods = appdata / "ModrinthApp/profiles/New Dawn/mods"
            mods.mkdir(parents=True)

            targets = discover_mod_targets(
                system="Windows",
                home=home,
                environ={"APPDATA": str(appdata)},
            )

            self.assertEqual([target.mods_dir for target in targets], [mods.resolve()])
            self.assertEqual(targets[0].name, "New Dawn")

    def test_discovers_multiple_windows_prism_instances_and_their_local_icon(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "User"
            appdata = home / "AppData/Roaming"
            prism = appdata / "PrismLauncher"
            alpha = prism / "instances/Alpha/.minecraft/mods"
            beta = prism / "instances/Beta/.minecraft/mods"
            alpha.mkdir(parents=True)
            beta.mkdir(parents=True)
            icon = prism / "icons/alpha-preview.png"
            icon.parent.mkdir(parents=True)
            icon.write_bytes(b"local preview")
            (alpha.parents[1] / "instance.cfg").write_text(
                "[General]\nname=Alpha Profile\niconKey=alpha-preview\n",
                encoding="utf-8",
            )
            (beta.parents[1] / "instance.cfg").write_text(
                "[General]\nname=Beta Profile\n",
                encoding="utf-8",
            )

            targets = discover_mod_targets(
                system="Windows",
                home=home,
                environ={"APPDATA": str(appdata)},
            )

            self.assertEqual([target.name for target in targets], ["Alpha Profile", "Beta Profile"])
            self.assertEqual(targets[0].icon_path, icon.resolve())
            self.assertIsNone(targets[1].icon_path)

    def test_manual_folder_wins_over_automatic_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            mods = home / ".minecraft/mods"
            mods.mkdir(parents=True)

            targets = discover_mod_targets(
                [mods],
                system="Linux",
                home=home,
                environ={"XDG_DATA_HOME": str(home / ".local/share")},
            )

            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].source, "manual")

    def test_reads_multimc_compatible_metadata_without_launcher_api(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "Pack/.minecraft"
            (game / "mods").mkdir(parents=True)
            (game.parent / "mmc-pack.json").write_text(
                json.dumps(
                    {
                        "components": [
                            {"uid": "net.minecraft", "version": "1.20.1"},
                            {"uid": "net.minecraftforge", "version": "47.4.10"},
                        ]
                    }
                ),
                encoding="utf-8",
            )

            target = target_from_path(game / "mods", home=root)

            self.assertEqual(target.name, "Pack")
            self.assertEqual(target.minecraft_version, "1.20.1")
            self.assertEqual(target.loader, "forge")
            self.assertEqual(target.loader_version, "47.4.10")

    def test_ignores_recycle_bin_mod_folders_and_prefers_populated_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            standard = home / ".minecraft/mods"
            standard.mkdir(parents=True)
            data_home = home / ".local/share"
            game = data_home / "PrismLauncher/instances/Pack/.minecraft"
            mods = game / "mods"
            mods.mkdir(parents=True)
            (mods / "example.jar").write_bytes(b"jar")
            backup = game / "recycle_bin/old/mods"
            backup.mkdir(parents=True)
            (backup / "old.jar").write_bytes(b"jar")

            targets = discover_mod_targets(
                system="Linux",
                home=home,
                environ={"XDG_DATA_HOME": str(data_home)},
            )

            self.assertEqual(
                [target.mods_dir for target in targets],
                [mods.resolve(), standard.resolve()],
            )


class RuntimeDetectionTests(unittest.TestCase):
    def test_matches_java_command_line_to_exact_game_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory) / "Pack"
            game.mkdir()
            target = target_from_path(game)

            class FakeProcess:
                info = {"name": "javaw.exe", "cmdline": ["javaw.exe", "--gameDir", str(game)]}

                @staticmethod
                def cwd() -> str:
                    return ""

            with patch("modflow.targets.psutil.process_iter", return_value=[FakeProcess()]):
                state = target_runtime_state(target)

            self.assertEqual(state, RuntimeState.RUNNING)

    def test_inaccessible_java_process_produces_unknown_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory) / "Pack"
            game.mkdir()
            target = target_from_path(game)

            class FakeProcess:
                info = {"name": "java", "cmdline": []}

                @staticmethod
                def cwd() -> str:
                    raise psutil.AccessDenied(pid=123)

            with patch("modflow.targets.psutil.process_iter", return_value=[FakeProcess()]):
                state = target_runtime_state(target)

            self.assertEqual(state, RuntimeState.UNKNOWN)


if __name__ == "__main__":
    unittest.main()

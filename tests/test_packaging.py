from __future__ import annotations

import configparser
from pathlib import Path
import re
import tomllib
import unittest

from modflow import __version__


ROOT = Path(__file__).resolve().parents[1]


class WindowsPackagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = configparser.ConfigParser()
        self.config.read(ROOT / "pysidedeploy.spec", encoding="utf-8")

    def test_deploy_spec_builds_a_versioned_portable_windows_app(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as stream:
            version = tomllib.load(stream)["project"]["version"]

        self.assertEqual(self.config["app"]["input_file"], "modflow_app.py")
        self.assertEqual(self.config["app"]["icon"], "data/windows/mod-flow.ico")
        self.assertEqual(self.config["nuitka"]["mode"], "standalone")
        self.assertIn("Multimedia", self.config["qt"]["modules"])
        self.assertIn("multimedia", self.config["qt"]["plugins"])

        extra_args = self.config["nuitka"]["extra_args"]
        self.assertIn("--windows-console-mode=attach", extra_args)
        self.assertIn("--include-package=keyring.backends", extra_args)
        self.assertIn("--include-data-dir=modflow/assets=modflow/assets", extra_args)
        self.assertIn(f"--file-version={version}.0", extra_args)
        self.assertIn(f"--product-version={version}", extra_args)

    def test_release_version_is_consistent_across_package_metadata(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as stream:
            version = tomllib.load(stream)["project"]["version"]
        meson = (ROOT / "meson.build").read_text(encoding="utf-8")
        metainfo = (
            ROOT / "data/local.aventine.MinecraftModChecker.metainfo.xml"
        ).read_text(encoding="utf-8")

        meson_version = re.search(r"version:\s*'([^']+)'", meson)
        self.assertIsNotNone(meson_version)
        self.assertEqual(__version__, version)
        self.assertEqual(meson_version.group(1), version)
        self.assertIn(f'<release version="{version}"', metainfo)

    def test_windows_icon_is_a_multiresolution_ico(self) -> None:
        icon = ROOT / "data/windows/mod-flow.ico"
        data = icon.read_bytes()

        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        self.assertGreaterEqual(int.from_bytes(data[4:6], "little"), 5)

    def test_windows_workflow_publishes_zip_and_checksum(self) -> None:
        workflow = (ROOT / ".github/workflows/windows-build.yml").read_text(
            encoding="utf-8"
        )
        script = (ROOT / "tools/build-windows.ps1").read_text(encoding="utf-8")

        self.assertIn("runs-on: windows-latest", workflow)
        self.assertIn("./tools/build-windows.ps1", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)
        self.assertIn("ModFlow-*-Windows-x64.zip.sha256", workflow)
        self.assertIn('Invoke-Checked $deploy -c pysidedeploy.spec -f', script)
        self.assertIn('if ($cliHelp -match "--no-clamav")', script)
        self.assertIn('-Filter "service-account.json"', script)
        self.assertIn('"Code signing: unsigned"', script)
        self.assertIn('"previews\\instance-generic.png"', script)
        self.assertIn('"icons\\chevron-down.svg"', script)
        self.assertIn('"sounds\\success.wav"', script)
        self.assertIn('Directory.Name -eq "multimedia"', script)


if __name__ == "__main__":
    unittest.main()

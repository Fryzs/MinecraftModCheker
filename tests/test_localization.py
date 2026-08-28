from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from modflow.cli import _SEVERITY_LABELS, _STATUS_LABELS, _parser
from modflow.models import CheckSeverity, ScanStatus


ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PATHS = (
    *sorted((ROOT / "modflow").glob("*.py")),
    ROOT / "data/local.aventine.MinecraftModChecker.desktop",
    ROOT / "data/local.aventine.MinecraftModChecker.metainfo.xml",
)
DOCUMENTATION_PATHS = (
    ROOT / "README.md",
    *sorted((ROOT / "docs").glob("*.md")),
)
RUSSIAN_UI_MARKERS = re.compile(
    r"\b(?:уже|выбрать|выберите|выбран|проверка|проверено|установка|"
    r"установлено|сохранено|получено|файлов|ошибка|закрыть|открыть|"
    r"доступен|недоступен|найден|подключен|отменена|загрузчик|сборка|папка)\b",
    re.IGNORECASE,
)


class UkrainianLocalizationTests(unittest.TestCase):
    def test_cli_help_is_ukrainian(self) -> None:
        help_text = _parser().format_help()
        self.assertIn("Перевірка", help_text)
        self.assertIn("з можливістю відкату", help_text)
        self.assertIn("показати автоматично знайдені теки mods", help_text)
        self.assertIn("використання:", help_text)
        self.assertIn("параметри:", help_text)
        self.assertNotIn("show this help", help_text)

    def test_windows_cli_does_not_expose_clamav_option(self) -> None:
        with patch("modflow.cli.os.name", "nt"):
            help_text = _parser().format_help()

        self.assertNotIn("--no-clamav", help_text)

    def test_module_help_uses_cli_without_a_display(self) -> None:
        process = subprocess.run(
            [sys.executable, "-m", "modflow", "--help"],
            cwd=ROOT,
            capture_output=True,
            check=False,
            encoding="utf-8",
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Перевірка", process.stdout)
        self.assertNotIn("could not connect to display", process.stderr.casefold())

    def test_packaged_entrypoint_help_uses_cli_without_a_display(self) -> None:
        process = subprocess.run(
            [sys.executable, "modflow_app.py", "--help"],
            cwd=ROOT,
            capture_output=True,
            check=False,
            encoding="utf-8",
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Перевірка", process.stdout)
        self.assertNotIn("could not connect to display", process.stderr.casefold())

    def test_human_cli_status_labels_are_ukrainian(self) -> None:
        self.assertEqual(_STATUS_LABELS[ScanStatus.CLEAN], "ПЕРЕВІРЕНО")
        self.assertEqual(_STATUS_LABELS[ScanStatus.WARNING], "ПОПЕРЕДЖЕННЯ")
        self.assertEqual(_STATUS_LABELS[ScanStatus.BLOCKED], "ЗАБЛОКОВАНО")
        self.assertEqual(_SEVERITY_LABELS[CheckSeverity.INFO], "інформація")

    def test_runtime_resources_do_not_contain_known_russian_ui_markers(self) -> None:
        for path in RUNTIME_PATHS:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertIsNone(RUSSIAN_UI_MARKERS.search(text))
                self.assertNotRegex(text, r"[ЫыЭэЪъЁё]")
                self.assertNotIn('xml:lang="ru"', text)
                self.assertNotIn("Comment[ru]", text)

    def test_project_documentation_does_not_contain_known_russian_markers(self) -> None:
        for path in DOCUMENTATION_PATHS:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertIsNone(RUSSIAN_UI_MARKERS.search(text))
                self.assertNotRegex(text, r"[ЫыЭэЪъЁё]")

    def test_desktop_metadata_has_ukrainian_entries(self) -> None:
        desktop = (ROOT / "data/local.aventine.MinecraftModChecker.desktop").read_text(
            encoding="utf-8"
        )
        metainfo = (
            ROOT / "data/local.aventine.MinecraftModChecker.metainfo.xml"
        ).read_text(encoding="utf-8")
        self.assertIn("Comment[uk]=", desktop)
        self.assertIn("Keywords[uk]=", desktop)
        self.assertIn("Icon=local.aventine.MinecraftModChecker", desktop)
        self.assertIn(
            "StartupWMClass=local.aventine.MinecraftModChecker",
            desktop,
        )
        self.assertNotIn("PrismLauncher", desktop)
        self.assertIn('summary xml:lang="uk"', metainfo)
        self.assertIn('p xml:lang="uk"', metainfo)
        self.assertIn(
            '<icon type="stock">local.aventine.MinecraftModChecker</icon>',
            metainfo,
        )
        self.assertTrue((ROOT / "modflow/assets/icons/mod-flow.svg").is_file())
        self.assertTrue(
            (ROOT / "modflow/assets/icons/mod-flow-symbolic.svg").is_file()
        )
        meson = (ROOT / "meson.build").read_text(encoding="utf-8")
        self.assertIn("local.aventine.MinecraftModChecker-symbolic.svg", meson)
        self.assertIn("<category>Utility</category>", metainfo)
        self.assertNotIn("PrismLauncher", metainfo)


if __name__ == "__main__":
    unittest.main()

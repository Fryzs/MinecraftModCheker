from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .installer import InstallError, install_results
from .models import CheckSeverity, ModTarget, ScanStatus
from .scanner import scan_many
from .targets import discover_mod_targets, target_from_path


_STATUS_LABELS = {
    ScanStatus.CLEAN: "ПЕРЕВІРЕНО",
    ScanStatus.WARNING: "ПОПЕРЕДЖЕННЯ",
    ScanStatus.BLOCKED: "ЗАБЛОКОВАНО",
}

_SEVERITY_LABELS = {
    CheckSeverity.INFO: "інформація",
    CheckSeverity.WARNING: "попередження",
    CheckSeverity.BLOCKED: "заблоковано",
}


def _configure_standard_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


class UkrainianArgumentParser(argparse.ArgumentParser):
    def format_usage(self) -> str:
        return super().format_usage().replace("usage:", "використання:", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "використання:", 1)

    def error(self, message: str) -> None:
        translations = {
            "unrecognized arguments": "нерозпізнані аргументи",
            "expected one argument": "очікується один аргумент",
            "expected at least one argument": "очікується щонайменше один аргумент",
        }
        for source, target in translations.items():
            message = message.replace(source, target)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: помилка: {message}\n")


def _parser() -> argparse.ArgumentParser:
    parser = UkrainianArgumentParser(
        prog="modflow",
        description="Перевірка та встановлення JAR до вибраної теки mods з можливістю відкату.",
        add_help=False,
    )
    parser._optionals.title = "параметри"
    parser.add_argument("-h", "--help", action="help", help="показати цю довідку та вийти")
    parser.add_argument(
        "--list-targets",
        action="store_true",
        help="показати автоматично знайдені теки mods",
    )
    parser.add_argument("--audit", nargs="+", metavar="JAR", help="перевірити зазначені JAR")
    parser.add_argument(
        "--audit-folder",
        action="store_true",
        help="перевірити всі JAR у вибраній теці mods",
    )
    parser.add_argument(
        "--mods-dir",
        metavar="PATH",
        help="точна тека mods або корінь гри; без параметра використовується автопошук",
    )
    if os.name != "nt":
        parser.add_argument("--no-clamav", action="store_true", help="не запускати ClamAV")
    parser.add_argument("--json", action="store_true", help="вивести JSON")
    parser.add_argument(
        "--install",
        action="store_true",
        help="встановити успішно перевірені файли з --audit",
    )
    return parser


def _select_target(targets: list[ModTarget], requested: str | None) -> ModTarget:
    if requested:
        return target_from_path(requested, source="command-line")
    if not targets:
        raise ValueError(
            "Теку mods не знайдено автоматично. Укажіть її через --mods-dir PATH."
        )
    return targets[0]


def _print_human(target: ModTarget, results: list) -> None:
    compatibility = "версія та завантажувач невідомі"
    if target.minecraft_version != "unknown" or target.loader != "unknown":
        compatibility = (
            f"Minecraft {target.minecraft_version} | "
            f"{target.loader} {target.loader_version}"
        )
    print(f"Тека mods: {target.mods_dir} | {compatibility}")
    for result in results:
        print(f"\n[{_STATUS_LABELS[result.status]}] {result.path.name}")
        if result.sha256:
            print(f"  SHA-256: {result.sha256}")
        if result.metadata.mod_ids:
            print(f"  Mod ID: {', '.join(result.metadata.mod_ids)}")
        for check in result.checks:
            details = f" - {check.details}" if check.details else ""
            print(f"  {_SEVERITY_LABELS[check.severity]}: {check.title}{details}")


def main(argv: list[str] | None = None) -> int:
    _configure_standard_streams()
    args = _parser().parse_args(argv)
    targets = discover_mod_targets()
    if args.list_targets:
        payload = [target.as_dict() for target in targets]
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            for target in targets:
                print(f"{target.target_id}: {target.name} | {target.mods_dir}")
        return 0

    if not args.audit and not args.audit_folder:
        _parser().print_help()
        return 2

    try:
        target = _select_target(targets, args.mods_dir)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2

    if args.audit_folder:
        paths = sorted(target.mods_dir.glob("*.jar"), key=lambda path: path.name.casefold())
        source_kind = "installed"
        compare_installed = False
    else:
        paths = [Path(path) for path in args.audit]
        source_kind = "candidate"
        compare_installed = True

    results = scan_many(
        paths,
        target,
        run_clamav=os.name != "nt" and not getattr(args, "no_clamav", False),
        compare_installed=compare_installed,
        source_kind=source_kind,
    )
    if args.json:
        print(
            json.dumps(
                {
                    "target": target.as_dict(),
                    "results": [result.as_dict() for result in results],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_human(target, results)

    if args.install:
        if args.audit_folder:
            print("--install не можна використовувати разом із --audit-folder", file=sys.stderr)
            return 2
        try:
            receipt = install_results(results, target)
        except InstallError as error:
            print(f"Встановлення не виконано: {error}", file=sys.stderr)
            return 1
        print(f"Встановлено: {len(receipt.installed)}; звіт: {receipt.receipt_path}")

    return 1 if any(result.status is ScanStatus.BLOCKED for result in results) else 0

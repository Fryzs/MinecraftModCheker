from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .models import ModTarget, OperationProgress, RuntimeState, ScanResult, ScanStatus
from .scanner import sha256_file
from .targets import target_runtime_state


class InstallError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class InstallReceipt:
    transaction_id: str
    receipt_path: Path
    installed: tuple[Path, ...]
    quarantined: tuple[Path, ...]


def _assert_direct_child(path: Path, parent: Path) -> None:
    if path.parent.resolve(strict=False) != parent.resolve(strict=False):
        raise InstallError(f"Небезпечний шлях поза папкою mods: {path}")


def _unique_backup_path(directory: Path, name: str) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem = Path(name).stem
    suffix = Path(name).suffix
    for index in range(2, 10_000):
        candidate = directory / f"{stem}.{index}{suffix}"
        if not candidate.exists():
            return candidate
    raise InstallError(f"Не вдалося підібрати ім'я резервної копії для {name}")


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def install_results(
    results: Iterable[ScanResult],
    target: ModTarget,
    progress: Callable[[OperationProgress], None] | None = None,
) -> InstallReceipt:
    selected = list(results)
    if not selected:
        raise InstallError("Не вибрано жодного JAR-файлу.")
    if not target.valid:
        raise InstallError(
            f"Корінь Minecraft недоступний або більше не існує: {target.game_dir}"
        )
    runtime_state = target_runtime_state(target)
    if runtime_state is RuntimeState.RUNNING:
        raise InstallError(
            "Minecraft використовує цю теку модів. Повністю закрийте гру перед встановленням."
        )
    if runtime_state is RuntimeState.UNKNOWN:
        raise InstallError(
            "Не вдалося надійно перевірити, чи запущено Minecraft. "
            "Встановлення зупинено без змін."
        )

    target_names: set[str] = set()
    for result in selected:
        if result.status is ScanStatus.BLOCKED:
            raise InstallError(f"Перевірка заблокувала {result.path.name}.")
        if result.already_installed:
            raise InstallError(f"{result.path.name} вже встановлено без змін.")
        if not result.path.is_file() or result.path.suffix.casefold() != ".jar":
            raise InstallError(f"Вихідний JAR недоступний: {result.path}")
        normalized = result.path.name.casefold()
        if normalized in target_names:
            raise InstallError(f"Повторюване ім'я файлу: {result.path.name}")
        target_names.add(normalized)

    mods_dir = target.mods_dir
    mods_dir.mkdir(parents=True, exist_ok=True)
    transaction_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    transaction_dir = target.game_dir / "recycle_bin" / f"mod-flow-{transaction_id}"
    transaction_dir.mkdir(parents=True, exist_ok=False)

    staged: list[tuple[ScanResult, Path, Path]] = []
    moved: list[tuple[Path, Path]] = []
    installed: list[Path] = []
    receipt_path = transaction_dir / "receipt.json"

    try:
        for index, result in enumerate(selected):
            destination = mods_dir / result.path.name
            _assert_direct_child(destination, mods_dir)
            temporary = mods_dir / f".mod-flow-{transaction_id}-{index}.download"
            shutil.copy2(result.path, temporary)
            actual_hash = sha256_file(temporary)
            if actual_hash != result.sha256:
                raise InstallError(
                    f"SHA-256 змінився під час підготовки {result.path.name}: "
                    f"очікувався {result.sha256}, отримано {actual_hash}."
                )
            staged.append((result, temporary, destination))
            if progress:
                progress(
                    OperationProgress(
                        "prepare",
                        index + 1,
                        len(selected),
                        result.path.name,
                    )
                )

        runtime_state = target_runtime_state(target)
        if runtime_state is RuntimeState.RUNNING:
            raise InstallError(
                "Minecraft запущено під час підготовки. Встановлення скасовано до змін у mods."
            )
        if runtime_state is RuntimeState.UNKNOWN:
            raise InstallError(
                "Стан Minecraft змінився або недоступний для перевірки. "
                "Встановлення скасовано до змін у mods."
            )

        conflict_paths: set[Path] = set()
        for result in selected:
            conflict_paths.update(result.conflicts)
            destination = mods_dir / result.path.name
            if destination.exists():
                conflict_paths.add(destination)

        sorted_conflicts = sorted(conflict_paths, key=lambda path: path.name.casefold())
        for index, original in enumerate(sorted_conflicts, start=1):
            if not original.exists():
                continue
            _assert_direct_child(original, mods_dir)
            backup = _unique_backup_path(transaction_dir, original.name)
            os.replace(original, backup)
            moved.append((original, backup))
            if progress:
                progress(
                    OperationProgress(
                        "quarantine",
                        index,
                        len(sorted_conflicts),
                        original.name,
                    )
                )

        for index, (_result, temporary, destination) in enumerate(staged, start=1):
            os.replace(temporary, destination)
            installed.append(destination)
            if progress:
                progress(
                    OperationProgress(
                        "commit",
                        index,
                        len(staged),
                        destination.name,
                    )
                )
        _fsync_directory(mods_dir)

        receipt = {
            "schema": 1,
            "transaction_id": transaction_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "target": target.as_dict(),
            "installed": [
                {
                    "source": str(result.path),
                    "target": str(destination),
                    "sha256": result.sha256,
                    "mod_ids": list(result.metadata.mod_ids),
                    "status": result.status.value,
                }
                for result, _temporary, destination in staged
            ],
            "quarantined": [
                {"original": str(original), "backup": str(backup)}
                for original, backup in moved
            ],
        }
        temporary_receipt = transaction_dir / ".receipt.json.tmp"
        with temporary_receipt.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(receipt, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_receipt, receipt_path)
        _fsync_directory(transaction_dir)
        if progress:
            progress(OperationProgress("receipt", 1, 1, receipt_path.name))
    except Exception as error:
        for target in reversed(installed):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        for original, backup in reversed(moved):
            try:
                if backup.exists() and not original.exists():
                    os.replace(backup, original)
            except OSError:
                pass
        for _result, temporary, _target in staged:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            if not any(transaction_dir.iterdir()):
                transaction_dir.rmdir()
        except OSError:
            pass
        if isinstance(error, InstallError):
            raise
        raise InstallError(str(error)) from error

    return InstallReceipt(
        transaction_id=transaction_id,
        receipt_path=receipt_path,
        installed=tuple(installed),
        quarantined=tuple(backup for _original, backup in moved),
    )

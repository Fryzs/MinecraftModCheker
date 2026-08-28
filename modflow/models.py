from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class CheckSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKED = "blocked"


class ScanStatus(StrEnum):
    CLEAN = "clean"
    WARNING = "warning"
    BLOCKED = "blocked"


class RuntimeState(StrEnum):
    STOPPED = "stopped"
    RUNNING = "running"
    UNKNOWN = "unknown"


class SyncState(StrEnum):
    SETUP = "setup"
    READY = "ready"
    CHECKING = "checking"
    CURRENT = "current"
    UPDATES = "updates"
    ERROR = "error"


class ViewState(StrEnum):
    IDLE = "idle"
    PROGRESS = "progress"
    RESULTS = "results"
    ERROR = "error"
    DONE = "done"


@dataclass(frozen=True, slots=True)
class OperationProgress:
    phase: str
    completed: int = 0
    total: int = 0
    current_name: str = ""


@dataclass(frozen=True, slots=True)
class ScanCheck:
    code: str
    severity: CheckSeverity
    title: str
    details: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "title": self.title,
            "details": self.details,
        }


@dataclass(frozen=True, slots=True)
class ModMetadata:
    loader: str = "unknown"
    mod_ids: tuple[str, ...] = ()
    name: str = ""
    version: str = ""
    minecraft_range: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "loader": self.loader,
            "mod_ids": list(self.mod_ids),
            "name": self.name,
            "version": self.version,
            "minecraft_range": self.minecraft_range,
        }


@dataclass(frozen=True, slots=True)
class ModTarget:
    target_id: str
    name: str
    game_dir: Path
    mods_dir: Path
    source: str = "automatic"
    minecraft_version: str = "unknown"
    loader: str = "unknown"
    loader_version: str = "unknown"
    icon_path: Path | None = None

    @property
    def valid(self) -> bool:
        return self.game_dir.is_dir() and self.mods_dir.parent == self.game_dir

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.target_id,
            "name": self.name,
            "game_dir": str(self.game_dir),
            "mods_dir": str(self.mods_dir),
            "source": self.source,
            "minecraft_version": self.minecraft_version,
            "loader": self.loader,
            "loader_version": self.loader_version,
            "icon_path": str(self.icon_path) if self.icon_path is not None else "",
            "valid": self.valid,
        }


@dataclass(slots=True)
class ScanResult:
    path: Path
    sha256: str = ""
    size: int = 0
    metadata: ModMetadata = field(default_factory=ModMetadata)
    checks: list[ScanCheck] = field(default_factory=list)
    conflicts: tuple[Path, ...] = ()
    already_installed: bool = False
    source_kind: str = "candidate"

    @property
    def status(self) -> ScanStatus:
        severities = {check.severity for check in self.checks}
        if CheckSeverity.BLOCKED in severities:
            return ScanStatus.BLOCKED
        if CheckSeverity.WARNING in severities:
            return ScanStatus.WARNING
        return ScanStatus.CLEAN

    @property
    def installable(self) -> bool:
        return (
            self.source_kind in {"candidate", "drive"}
            and self.status is not ScanStatus.BLOCKED
            and not self.already_installed
        )

    @property
    def display_name(self) -> str:
        return self.metadata.name or self.path.name

    def add_check(
        self,
        code: str,
        severity: CheckSeverity,
        title: str,
        details: str = "",
    ) -> None:
        self.checks.append(ScanCheck(code, severity, title, details))

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "sha256": self.sha256,
            "size": self.size,
            "metadata": self.metadata.as_dict(),
            "status": self.status.value,
            "installable": self.installable,
            "already_installed": self.already_installed,
            "conflicts": [str(path) for path in self.conflicts],
            "source_kind": self.source_kind,
            "checks": [check.as_dict() for check in self.checks],
        }

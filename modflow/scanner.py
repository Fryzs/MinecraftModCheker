from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
import tomllib
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from .models import (
    CheckSeverity,
    ModTarget,
    ModMetadata,
    OperationProgress,
    ScanCheck,
    ScanResult,
)
from .tasks import CancellationToken


MAX_ARCHIVE_ENTRIES = 200_000
MAX_UNCOMPRESSED_SIZE = 4 * 1024 * 1024 * 1024
MAX_STATIC_BYTES = 256 * 1024 * 1024
MAX_MEMBER_STATIC_BYTES = 8 * 1024 * 1024
MAX_PARALLEL_SCANS = 8
SCAN_CHUNK_SIZE = 1024 * 1024

_NATIVE_OR_SCRIPT_SUFFIXES = {
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".sh",
    ".ps1",
    ".bat",
    ".cmd",
    ".vbs",
    ".py",
}

_KNOWN_INDICATORS = (
    b"systemd-utility.service",
    b".config/.data/lib.jar",
)

_BEHAVIOR_MARKERS = {
    "process": (b"java/lang/ProcessBuilder", b"java/lang/Runtime", b"exec"),
    "network": (b"java/net/Socket", b"java/net/URL", b"okhttp3/"),
    "native": (b"loadLibrary", b"java/lang/System", b"native"),
    "dynamic-code": (b"defineClass", b"java/lang/ClassLoader"),
    "credentials": (b"launcher_accounts.json", b"accounts.json", b"sessionid"),
    "persistence": (b".bashrc", b"crontab", b"systemd/user"),
}


@dataclass(frozen=True, slots=True)
class InstalledMod:
    path: Path
    sha256: str
    metadata: ModMetadata


def sha256_file(path: Path, cancellation: CancellationToken | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            if cancellation is not None:
                cancellation.raise_if_cancelled()
            digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_name(name: str) -> bool:
    normalized = name.replace("\\", "/")
    if not normalized or "\x00" in normalized or normalized.startswith("/"):
        return False
    path = PurePosixPath(normalized)
    return not path.is_absolute() and ".." not in path.parts


def _clean_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _forge_metadata(archive: zipfile.ZipFile, member: str, loader: str) -> ModMetadata:
    document = tomllib.loads(archive.read(member).decode("utf-8", errors="replace"))
    mods = document.get("mods", [])
    if not isinstance(mods, list):
        mods = []
    ids = tuple(
        mod_id
        for mod_id in (_clean_text(mod.get("modId")) for mod in mods if isinstance(mod, dict))
        if mod_id
    )
    primary = mods[0] if mods and isinstance(mods[0], dict) else {}
    minecraft_range = ""
    dependencies = document.get("dependencies", {})
    if isinstance(dependencies, dict):
        for dependency_list in dependencies.values():
            if not isinstance(dependency_list, list):
                continue
            for dependency in dependency_list:
                if isinstance(dependency, dict) and dependency.get("modId") == "minecraft":
                    minecraft_range = _clean_text(dependency.get("versionRange"))
                    break
    return ModMetadata(
        loader=loader,
        mod_ids=ids,
        name=_clean_text(primary.get("displayName")) or (ids[0] if ids else ""),
        version=_clean_text(primary.get("version")),
        minecraft_range=minecraft_range,
    )


def _fabric_metadata(archive: zipfile.ZipFile, member: str, loader: str) -> ModMetadata:
    document = json.loads(archive.read(member).decode("utf-8", errors="replace"))
    if loader == "quilt":
        metadata = document.get("quilt_loader", {})
        depends = metadata.get("depends", []) if isinstance(metadata, dict) else []
        minecraft_range = ""
        if isinstance(depends, list):
            for dependency in depends:
                if isinstance(dependency, dict) and dependency.get("id") == "minecraft":
                    minecraft_range = _clean_text(dependency.get("versions"))
                    break
        mod_id = _clean_text(metadata.get("id")) if isinstance(metadata, dict) else ""
        name = ""
        display = metadata.get("metadata", {}) if isinstance(metadata, dict) else {}
        if isinstance(display, dict):
            name = _clean_text(display.get("name"))
        return ModMetadata(
            loader="quilt",
            mod_ids=(mod_id,) if mod_id else (),
            name=name or mod_id,
            version=_clean_text(metadata.get("version")) if isinstance(metadata, dict) else "",
            minecraft_range=minecraft_range,
        )

    depends = document.get("depends", {})
    minecraft_range = ""
    if isinstance(depends, dict):
        declared = depends.get("minecraft", "")
        if isinstance(declared, list):
            minecraft_range = " || ".join(map(str, declared))
        else:
            minecraft_range = _clean_text(declared)
    mod_id = _clean_text(document.get("id"))
    return ModMetadata(
        loader="fabric",
        mod_ids=(mod_id,) if mod_id else (),
        name=_clean_text(document.get("name")) or mod_id,
        version=_clean_text(document.get("version")),
        minecraft_range=minecraft_range,
    )


def _legacy_metadata(archive: zipfile.ZipFile) -> ModMetadata:
    document = json.loads(archive.read("mcmod.info").decode("utf-8", errors="replace"))
    if isinstance(document, dict):
        document = document.get("modList", [document])
    primary = document[0] if isinstance(document, list) and document else {}
    if not isinstance(primary, dict):
        primary = {}
    mod_id = _clean_text(primary.get("modid"))
    return ModMetadata(
        loader="forge",
        mod_ids=(mod_id,) if mod_id else (),
        name=_clean_text(primary.get("name")) or mod_id,
        version=_clean_text(primary.get("version")),
        minecraft_range=_clean_text(primary.get("mcversion")),
    )


def read_mod_metadata(archive: zipfile.ZipFile) -> ModMetadata:
    names = set(archive.namelist())
    parsers = (
        ("META-INF/neoforge.mods.toml", lambda: _forge_metadata(archive, "META-INF/neoforge.mods.toml", "neoforge")),
        ("META-INF/mods.toml", lambda: _forge_metadata(archive, "META-INF/mods.toml", "forge")),
        ("quilt.mod.json", lambda: _fabric_metadata(archive, "quilt.mod.json", "quilt")),
        ("fabric.mod.json", lambda: _fabric_metadata(archive, "fabric.mod.json", "fabric")),
        ("mcmod.info", lambda: _legacy_metadata(archive)),
    )
    for member, parser in parsers:
        if member not in names:
            continue
        try:
            return parser()
        except (KeyError, ValueError, TypeError, tomllib.TOMLDecodeError):
            return ModMetadata()
    return ModMetadata()


def _version_tuple(value: str) -> tuple[int, ...] | None:
    match = re.match(r"^\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?", value)
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def _compare_versions(left: str, right: str) -> int | None:
    left_tuple = _version_tuple(left)
    right_tuple = _version_tuple(right)
    if left_tuple is None or right_tuple is None:
        return None
    return (left_tuple > right_tuple) - (left_tuple < right_tuple)


def minecraft_range_matches(declared: str, actual: str) -> bool | None:
    value = declared.strip()
    if not value or value in {"*", "${minecraft_version}"}:
        return None
    if "||" in value:
        results = [minecraft_range_matches(part, actual) for part in value.split("||")]
        if any(result is True for result in results):
            return True
        return False if all(result is False for result in results) else None

    # Forge metadata found in the wild sometimes contains a malformed or
    # tool-specific union such as "[1.20, 1.20.1,)". Treat complex comma forms
    # as undecidable instead of manufacturing a false incompatibility block.
    if value.startswith(("[", "(")) and value.count(",") > 1:
        return None

    bracket = re.fullmatch(
        r"(\[|\()\s*([^,\]\)]*)\s*(?:,\s*([^\]\)]*))?\s*(\]|\))",
        value,
    )
    if bracket:
        lower_inclusive = bracket.group(1) == "["
        lower = bracket.group(2).strip()
        upper = (bracket.group(3) or "").strip()
        upper_inclusive = bracket.group(4) == "]"
        if bracket.group(3) is None:
            comparison = _compare_versions(actual, lower)
            return comparison == 0 if comparison is not None else None
        if lower:
            comparison = _compare_versions(actual, lower)
            if comparison is None:
                return None
            if comparison < 0 or (comparison == 0 and not lower_inclusive):
                return False
        if upper:
            comparison = _compare_versions(actual, upper)
            if comparison is None:
                return None
            if comparison > 0 or (comparison == 0 and not upper_inclusive):
                return False
        return True

    wildcard = re.fullmatch(r"(\d+)(?:\.(\d+|x|X|\*))?(?:\.(\d+|x|X|\*))?", value)
    if wildcard:
        actual_tuple = _version_tuple(actual)
        if actual_tuple is None:
            return None
        expected = wildcard.groups()
        for index, part in enumerate(expected):
            if part is None or part.casefold() in {"x", "*"}:
                continue
            if actual_tuple[index] != int(part):
                return False
        return True

    comparator_tokens = re.findall(r"(>=|<=|>|<|=|~|\^)\s*(\d+(?:\.\d+){0,2})", value)
    if comparator_tokens:
        for operator, expected in comparator_tokens:
            comparison = _compare_versions(actual, expected)
            if comparison is None:
                return None
            if operator == ">=" and comparison < 0:
                return False
            if operator == "<=" and comparison > 0:
                return False
            if operator == ">" and comparison <= 0:
                return False
            if operator == "<" and comparison >= 0:
                return False
            if operator == "=" and comparison != 0:
                return False
            if operator == "~":
                actual_tuple = _version_tuple(actual)
                expected_tuple = _version_tuple(expected)
                if actual_tuple is None or expected_tuple is None:
                    return None
                if actual_tuple[:2] != expected_tuple[:2] or actual_tuple < expected_tuple:
                    return False
            if operator == "^":
                actual_tuple = _version_tuple(actual)
                expected_tuple = _version_tuple(expected)
                if actual_tuple is None or expected_tuple is None:
                    return None
                if actual_tuple[0] != expected_tuple[0] or actual_tuple < expected_tuple:
                    return False
        return True

    comparison = _compare_versions(actual, value)
    return comparison == 0 if comparison is not None else None


def _scan_behavior(
    archive: zipfile.ZipFile,
    cancellation: CancellationToken | None = None,
) -> tuple[set[str], list[str], bool, str | None]:
    categories: set[str] = set()
    native_or_script: list[str] = []
    known_indicator = False
    scanned = 0
    all_markers = [
        *list(_KNOWN_INDICATORS),
        *(marker for markers in _BEHAVIOR_MARKERS.values() for marker in markers),
    ]
    overlap = max(map(len, all_markers), default=1) - 1

    for info in archive.infolist():
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        suffix = PurePosixPath(info.filename).suffix.casefold()
        if suffix in _NATIVE_OR_SCRIPT_SUFFIXES:
            native_or_script.append(info.filename)
        if info.is_dir():
            continue
        inspect_content = (
            info.file_size <= MAX_MEMBER_STATIC_BYTES
            and scanned + info.file_size <= MAX_STATIC_BYTES
        )
        found_markers = {
            category: set() for category in _BEHAVIOR_MARKERS
        }
        tail = b""
        try:
            with archive.open(info) as member:
                while chunk := member.read(SCAN_CHUNK_SIZE):
                    if cancellation is not None:
                        cancellation.raise_if_cancelled()
                    if not inspect_content:
                        continue
                    content = tail + chunk
                    if any(indicator in content for indicator in _KNOWN_INDICATORS):
                        known_indicator = True
                    for category, markers in _BEHAVIOR_MARKERS.items():
                        found_markers[category].update(
                            marker for marker in markers if marker in content
                        )
                    tail = content[-overlap:] if overlap else b""
        except (OSError, RuntimeError, zipfile.BadZipFile):
            return categories, native_or_script, known_indicator, info.filename
        if inspect_content:
            scanned += info.file_size
            for category, markers in _BEHAVIOR_MARKERS.items():
                if all(marker in found_markers[category] for marker in markers):
                    categories.add(category)
    return categories, native_or_script, known_indicator, None


def _compatibility_checks(metadata: ModMetadata, target: ModTarget) -> list[ScanCheck]:
    checks: list[ScanCheck] = []
    if metadata.loader != "unknown" and target.loader != "unknown":
        if metadata.loader != target.loader:
            checks.append(
                ScanCheck(
                    "loader-mismatch",
                    CheckSeverity.BLOCKED,
                    f"Завантажувач {metadata.loader} несумісний із {target.loader}",
                    "Файл не буде встановлено до обраної теки модів.",
                )
            )
    elif metadata.loader != "unknown":
        checks.append(
            ScanCheck(
                "loader-not-verified",
                CheckSeverity.WARNING,
                "Завантажувач цільової гри не визначено",
                f"JAR потребує {metadata.loader}; сумісність потрібно підтвердити вручну.",
            )
        )

    if metadata.minecraft_range and target.minecraft_version != "unknown":
        matches = minecraft_range_matches(metadata.minecraft_range, target.minecraft_version)
        if matches is False:
            checks.append(
                ScanCheck(
                    "minecraft-mismatch",
                    CheckSeverity.BLOCKED,
                    f"Несумісний із Minecraft {target.minecraft_version}",
                    f"У JAR заявлено діапазон {metadata.minecraft_range}.",
                )
            )
        elif matches is None:
            checks.append(
                ScanCheck(
                    "minecraft-range-unknown",
                    CheckSeverity.INFO,
                    "Діапазон Minecraft потрібно перевірити вручну",
                    f"JAR: {metadata.minecraft_range}; ціль: {target.minecraft_version}.",
                )
            )
    elif metadata.minecraft_range:
        checks.append(
            ScanCheck(
                "minecraft-not-verified",
                CheckSeverity.WARNING,
                "Версію Minecraft цільової гри не визначено",
                f"У JAR заявлено {metadata.minecraft_range}; перевірте сумісність вручну.",
            )
        )
    return checks


def scan_jar(
    path: Path,
    target: ModTarget,
    *,
    source_kind: str = "candidate",
    cancellation: CancellationToken | None = None,
) -> ScanResult:
    if cancellation is not None:
        cancellation.raise_if_cancelled()
    path = path.expanduser().resolve(strict=False)
    result = ScanResult(path=path, source_kind=source_kind)
    try:
        stat = path.stat()
        result.size = stat.st_size
    except OSError as error:
        result.add_check("read", CheckSeverity.BLOCKED, "Файл недоступний", str(error))
        return result

    if not path.is_file() or path.suffix.casefold() != ".jar":
        result.add_check(
            "file-type",
            CheckSeverity.BLOCKED,
            "Потрібен звичайний JAR-файл",
            path.name,
        )
        return result

    try:
        result.sha256 = sha256_file(path, cancellation)
    except OSError as error:
        result.add_check("hash", CheckSeverity.BLOCKED, "Не вдалося обчислити SHA-256", str(error))
        return result

    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                result.add_check(
                    "archive-count",
                    CheckSeverity.BLOCKED,
                    "Забагато файлів усередині JAR",
                    f"{len(infos):,} записів.",
                )
                return result

            unsafe = [info.filename for info in infos if not _safe_archive_name(info.filename)]
            if unsafe:
                result.add_check(
                    "archive-path",
                    CheckSeverity.BLOCKED,
                    "В архіві є небезпечні шляхи",
                    ", ".join(unsafe[:3]),
                )
                return result

            uncompressed = sum(info.file_size for info in infos)
            compressed = sum(max(info.compress_size, 1) for info in infos)
            if uncompressed > MAX_UNCOMPRESSED_SIZE:
                result.add_check(
                    "archive-size",
                    CheckSeverity.BLOCKED,
                    "Розпакований JAR завеликий",
                    f"{uncompressed / (1024 ** 3):.1f} GiB.",
                )
                return result
            if uncompressed > 100 * 1024 * 1024 and uncompressed / compressed > 500:
                result.add_check(
                    "archive-ratio",
                    CheckSeverity.BLOCKED,
                    "Підозрілий ступінь стиснення JAR",
                    f"Коефіцієнт {uncompressed / compressed:.0f}:1.",
                )
                return result

            categories, native_or_script, known_indicator, broken_member = _scan_behavior(
                archive,
                cancellation,
            )
            if broken_member:
                result.add_check(
                    "archive-crc",
                    CheckSeverity.BLOCKED,
                    "JAR пошкоджений",
                    f"Помилка CRC: {broken_member}.",
                )
                return result

            result.metadata = read_mod_metadata(archive)
            if not result.metadata.mod_ids:
                result.add_check(
                    "metadata",
                    CheckSeverity.WARNING,
                    "Метадані мода не розпізнано",
                    "Перевірте походження та призначення файлу вручну.",
                )

            if known_indicator:
                result.add_check(
                    "known-indicator",
                    CheckSeverity.BLOCKED,
                    "Знайдено відомий індикатор шкідливої активності",
                    "Встановлення заблоковано; файл потребує окремого дослідження.",
                )
            if native_or_script:
                result.add_check(
                    "embedded-code",
                    CheckSeverity.WARNING,
                    "У JAR є нативний код або скрипти",
                    ", ".join(native_or_script[:5]),
                )
            risky = categories & {"process", "credentials", "persistence"}
            if risky or len(categories) >= 3:
                result.add_check(
                    "behavior",
                    CheckSeverity.WARNING,
                    "Є чутливі системні можливості",
                    ", ".join(sorted(categories)),
                )
            elif categories:
                result.add_check(
                    "behavior-info",
                    CheckSeverity.INFO,
                    "Виявлені можливості JAR",
                    ", ".join(sorted(categories)),
                )
    except (OSError, zipfile.BadZipFile, RuntimeError) as error:
        result.add_check("archive", CheckSeverity.BLOCKED, "Файл не є коректним JAR", str(error))
        return result

    result.checks.extend(_compatibility_checks(result.metadata, target))
    return result


def build_installed_inventory(
    target: ModTarget,
    cancellation: CancellationToken | None = None,
) -> list[InstalledMod]:
    try:
        paths = sorted(target.mods_dir.glob("*.jar"), key=lambda path: path.name.casefold())
    except OSError:
        return []

    def inspect(path: Path) -> InstalledMod:
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        try:
            digest = sha256_file(path, cancellation)
            with zipfile.ZipFile(path) as archive:
                metadata = read_mod_metadata(archive)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            metadata = ModMetadata()
            digest = ""
        return InstalledMod(path=path, sha256=digest, metadata=metadata)

    if not paths:
        return []
    workers = min(MAX_PARALLEL_SCANS, len(paths))
    ordered: list[InstalledMod | None] = [None] * len(paths)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="modflow-inventory") as pool:
        futures = {pool.submit(inspect, path): index for index, path in enumerate(paths)}
        try:
            for future in as_completed(futures):
                if cancellation is not None:
                    cancellation.raise_if_cancelled()
                ordered[futures[future]] = future.result()
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return [item for item in ordered if item is not None]


def _attach_conflicts(results: list[ScanResult], inventory: list[InstalledMod]) -> None:
    by_id: dict[str, set[Path]] = {}
    by_name: dict[str, Path] = {}
    by_hash: dict[str, set[Path]] = {}
    for installed in inventory:
        by_name[installed.path.name.casefold()] = installed.path
        if installed.sha256:
            by_hash.setdefault(installed.sha256, set()).add(installed.path)
        for mod_id in installed.metadata.mod_ids:
            by_id.setdefault(mod_id.casefold(), set()).add(installed.path)

    candidates_by_id: dict[str, list[ScanResult]] = {}
    for result in results:
        identical_paths = by_hash.get(result.sha256, set()) if result.sha256 else set()
        if identical_paths:
            result.already_installed = True
            result.add_check(
                "already-installed",
                CheckSeverity.INFO,
                "Ці байти вже встановлено",
                ", ".join(
                    path.name for path in sorted(identical_paths, key=lambda path: path.name.casefold())
                ),
            )
        conflicts: set[Path] = set()
        same_name = by_name.get(result.path.name.casefold())
        if same_name and not result.already_installed:
            conflicts.add(same_name)
        for mod_id in result.metadata.mod_ids:
            normalized = mod_id.casefold()
            candidates_by_id.setdefault(normalized, []).append(result)
            conflicts.update(by_id.get(normalized, set()))
        conflicts.difference_update(identical_paths)
        result.conflicts = tuple(sorted(conflicts, key=lambda path: path.name.casefold()))
        if result.conflicts:
            result.add_check(
                "replace",
                CheckSeverity.INFO,
                "Старі версії буде переміщено до recycle_bin",
                ", ".join(path.name for path in result.conflicts),
            )

    for mod_id, candidates in candidates_by_id.items():
        unique = {candidate.path for candidate in candidates}
        if len(unique) < 2:
            continue
        for candidate in candidates:
            candidate.add_check(
                "candidate-conflict",
                CheckSeverity.BLOCKED,
                f"Кілька вибраних JAR оголошують mod ID {mod_id}",
                "Залиште лише одну версію.",
            )


def _clamav_version() -> str:
    try:
        completed = subprocess.run(
            ["clamscan", "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return completed.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _attach_clamav(
    results: list[ScanResult],
    cancellation: CancellationToken | None = None,
) -> None:
    eligible = [result for result in results if result.path.is_file() and result.sha256]
    if not eligible:
        return
    if shutil.which("clamscan") is None:
        for result in eligible:
            result.add_check(
                "clamav-unavailable",
                CheckSeverity.WARNING,
                "ClamAV недоступний",
                "Антивірусну перевірку не виконано.",
            )
        return

    command = ["clamscan", "--no-summary", "--infected", *map(str, (r.path for r in eligible))]
    timeout = max(180, len(eligible) * 10)
    process: subprocess.Popen[str] | None = None
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + timeout
        while True:
            try:
                stdout, stderr = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancellation is not None and cancellation.cancelled:
                    process.terminate()
                    try:
                        process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                    cancellation.raise_if_cancelled()
                if time.monotonic() >= deadline:
                    process.terminate()
                    try:
                        process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                    raise subprocess.TimeoutExpired(command, timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        for result in eligible:
            result.add_check(
                "clamav-error",
                CheckSeverity.WARNING,
                "ClamAV не завершив перевірку",
                str(error),
            )
        return

    infected: set[Path] = set()
    for line in stdout.splitlines():
        if not line.endswith(" FOUND") or ": " not in line:
            continue
        infected.add(Path(line.rsplit(": ", 1)[0]).resolve(strict=False))

    version = _clamav_version()
    if process.returncode not in {0, 1}:
        detail = stderr.strip() or stdout.strip() or f"Код {process.returncode}"
        for result in eligible:
            result.add_check(
                "clamav-error",
                CheckSeverity.WARNING,
                "ClamAV повідомив про помилку",
                detail[:500],
            )
        return

    for result in eligible:
        if result.path in infected:
            result.add_check(
                "clamav-detection",
                CheckSeverity.BLOCKED,
                "ClamAV виявив загрозу",
                "Встановлення заблоковано.",
            )
        else:
            result.add_check(
                "clamav-clean",
                CheckSeverity.INFO,
                "ClamAV: виявлень немає",
                version or "Перевірку завершено з кодом 0.",
            )


def scan_many(
    paths: Iterable[Path],
    target: ModTarget,
    *,
    run_clamav: bool = True,
    compare_installed: bool = True,
    source_kind: str = "candidate",
    progress: Callable[[OperationProgress], None] | None = None,
    cancellation: CancellationToken | None = None,
) -> list[ScanResult]:
    cancellation = cancellation or CancellationToken()
    cancellation.raise_if_cancelled()
    unique_paths = list(dict.fromkeys(Path(path) for path in paths))
    ordered: list[ScanResult | None] = [None] * len(unique_paths)
    if unique_paths:
        workers = min(MAX_PARALLEL_SCANS, len(unique_paths))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="modflow-scan") as pool:
            futures = {
                pool.submit(
                    scan_jar,
                    path,
                    target,
                    source_kind=source_kind,
                    cancellation=cancellation,
                ): (index, path)
                for index, path in enumerate(unique_paths)
            }
            try:
                for completed, future in enumerate(as_completed(futures), start=1):
                    cancellation.raise_if_cancelled()
                    index, path = futures[future]
                    ordered[index] = future.result()
                    if progress:
                        progress(OperationProgress("scan", completed, len(unique_paths), path.name))
            except BaseException:
                cancellation.cancel()
                for future in futures:
                    future.cancel()
                raise
    results = [result for result in ordered if result is not None]
    if compare_installed:
        cancellation.raise_if_cancelled()
        if progress:
            progress(OperationProgress("inventory", current_name=target.name))
        _attach_conflicts(results, build_installed_inventory(target, cancellation))
    if run_clamav:
        cancellation.raise_if_cancelled()
        if progress:
            progress(OperationProgress("antivirus", current_name="ClamAV"))
        _attach_clamav(results, cancellation)
        if progress:
            progress(OperationProgress("antivirus", 1, 1, "ClamAV"))
    return results

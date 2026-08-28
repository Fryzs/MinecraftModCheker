from __future__ import annotations

import hashlib
import json
import os
import platform
from collections import deque
from collections.abc import Iterable, Mapping
from pathlib import Path

import psutil

from .models import ModTarget, RuntimeState


_LOADER_COMPONENTS = {
    "net.minecraftforge": "forge",
    "net.neoforged": "neoforge",
    "net.fabricmc.fabric-loader": "fabric",
    "org.quiltmc.quilt-loader": "quilt",
}

_SKIP_DIRECTORIES = {
    "assets",
    "cache",
    "caches",
    "config",
    "downloads",
    "java",
    "libraries",
    "logs",
    "metadata",
    "natives",
    "resourcepacks",
    "recycle-bin",
    "recycle_bin",
    "runtime",
    "saves",
    "screenshots",
    "shaderpacks",
    "temp",
    "tmp",
    "backup",
    "backups",
    "quarantine",
    "versions",
}

_MAX_DISCOVERY_DEPTH = 6
_MAX_DIRECTORIES_PER_ROOT = 6_000
_GAME_DIRECTORY_FLAGS = {"--gamedir", "--game-directory", "--workdir"}
_INSTANCE_IMAGE_NAMES = (
    "icon.png",
    "instance.png",
    "profile.png",
    "icon.jpg",
    "instance.jpg",
    "profile.jpg",
)
_INSTANCE_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".svg")


def _normalized(path: Path) -> Path:
    return path.expanduser().resolve(strict=False)


def _target_id(mods_dir: Path) -> str:
    normalized = os.path.normcase(str(_normalized(mods_dir))).encode("utf-8", errors="surrogatepass")
    return hashlib.sha256(normalized).hexdigest()[:16]


def _component_versions(game_dir: Path) -> tuple[str, str, str]:
    minecraft = "unknown"
    loader = "unknown"
    loader_version = "unknown"
    candidates = (game_dir / "mmc-pack.json", game_dir.parent / "mmc-pack.json")
    for path in candidates:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        for component in document.get("components", []):
            if not isinstance(component, dict):
                continue
            uid = str(component.get("uid", ""))
            version = str(component.get("version", "unknown"))
            if uid == "net.minecraft":
                minecraft = version
            elif uid in _LOADER_COMPONENTS:
                loader = _LOADER_COMPONENTS[uid]
                loader_version = version
        break
    return minecraft, loader, loader_version


def _instance_directory(game_dir: Path) -> Path:
    if game_dir.name.casefold() in {".minecraft", "minecraft"}:
        return game_dir.parent
    return game_dir


def _instance_config_value(instance_dir: Path, key: str) -> str:
    try:
        lines = (instance_dir / "instance.cfg").read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()
    except OSError:
        return ""
    wanted = key.casefold()
    for line in lines:
        candidate, separator, value = line.partition("=")
        if separator and candidate.strip().casefold() == wanted:
            return value.strip()
    return ""


def _first_local_image(candidates: Iterable[Path]) -> Path | None:
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return _normalized(candidate)
        except OSError:
            continue
    return None


def _instance_icon_path(game_dir: Path) -> Path | None:
    """Resolve a launcher-owned image without calling or modifying the launcher."""

    instance_dir = _instance_directory(game_dir)
    direct = _first_local_image(
        Path(directory) / name
        for directory in (instance_dir, game_dir)
        for name in _INSTANCE_IMAGE_NAMES
    )
    if direct is not None:
        return direct

    icon_key = _instance_config_value(instance_dir, "iconKey")
    instances_dir = instance_dir.parent
    if not icon_key or instances_dir.name.casefold() not in {"instances", "profiles"}:
        return None
    icon_root = instances_dir.parent / "icons"
    return _first_local_image(
        icon_root / f"{icon_key}{suffix}" for suffix in _INSTANCE_IMAGE_SUFFIXES
    )


def _target_name(game_dir: Path, *, home: Path, fallback: str = "") -> str:
    if fallback:
        return fallback
    configured_name = _instance_config_value(_instance_directory(game_dir), "name")
    if configured_name:
        return configured_name
    if game_dir.name.casefold() in {".minecraft", "minecraft"}:
        parent = game_dir.parent
        if _normalized(parent) == _normalized(home):
            return "Minecraft"
        if parent.name and parent.name.casefold() not in {"instances", "profiles"}:
            return parent.name
    return game_dir.name or "Minecraft"


def target_from_path(
    path: Path | str,
    *,
    name: str = "",
    source: str = "manual",
    home: Path | None = None,
) -> ModTarget:
    selected = _normalized(Path(path))
    if selected.name.casefold() == "mods":
        mods_dir = selected
        game_dir = selected.parent
    else:
        game_dir = selected
        mods_dir = selected / "mods"
    minecraft, loader, loader_version = _component_versions(game_dir)
    actual_home = _normalized(home or Path.home())
    return ModTarget(
        target_id=_target_id(mods_dir),
        name=_target_name(game_dir, home=actual_home, fallback=name),
        game_dir=game_dir,
        mods_dir=mods_dir,
        source=source,
        minecraft_version=minecraft,
        loader=loader,
        loader_version=loader_version,
        icon_path=_instance_icon_path(game_dir),
    )


def _known_locations(
    *,
    system: str,
    home: Path,
    environ: Mapping[str, str],
) -> tuple[list[tuple[Path, str]], list[Path]]:
    direct: list[tuple[Path, str]] = []
    roots: list[Path] = []
    if system == "Windows":
        appdata = Path(environ.get("APPDATA", home / "AppData/Roaming"))
        direct.append((appdata / ".minecraft", "standard"))
        roots.extend(
            [
                appdata / "ModrinthApp",
                appdata / "com.modrinth.theseus",
                appdata / "PrismLauncher",
                appdata / "MultiMC",
                appdata / "ATLauncher",
                home / "curseforge/minecraft",
                home / "Documents/curseforge/minecraft",
            ]
        )
    else:
        data_home = Path(environ.get("XDG_DATA_HOME", home / ".local/share"))
        direct.append((home / ".minecraft", "standard"))
        roots.extend(
            [
                data_home / "ModrinthApp",
                data_home / "com.modrinth.theseus",
                data_home / "modrinth-app",
                data_home / "PrismLauncher",
                data_home / "multimc",
                data_home / "ATLauncher",
                home / "curseforge/minecraft",
                home / "Documents/curseforge/minecraft",
                home / ".var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher",
                home / ".var/app/com.modrinth.ModrinthApp/data/ModrinthApp",
                home / ".var/app/com.atlauncher.ATLauncher/data/ATLauncher",
            ]
        )
    return direct, roots


def _walk_mod_directories(root: Path) -> Iterable[Path]:
    root = _normalized(root)
    if not root.is_dir():
        return
    queue: deque[tuple[Path, int]] = deque([(root, 0)])
    visited: set[Path] = set()
    inspected = 0
    while queue and inspected < _MAX_DIRECTORIES_PER_ROOT:
        current, depth = queue.popleft()
        try:
            resolved = current.resolve(strict=False)
        except OSError:
            continue
        if resolved in visited:
            continue
        visited.add(resolved)
        inspected += 1
        if current.name.casefold() == "mods":
            yield current
            continue
        if depth >= _MAX_DISCOVERY_DEPTH:
            continue
        try:
            children = sorted(current.iterdir(), key=lambda item: item.name.casefold())
        except OSError:
            continue
        for child in children:
            try:
                is_directory = child.is_dir()
                is_link = child.is_symlink()
            except OSError:
                continue
            if not is_directory or is_link:
                continue
            lowered = child.name.casefold()
            if lowered in _SKIP_DIRECTORIES and lowered != "mods":
                continue
            if lowered.startswith(".") and lowered != ".minecraft":
                continue
            queue.append((child, depth + 1))


def discover_mod_targets(
    extra_paths: Iterable[Path | str] = (),
    *,
    system: str | None = None,
    home: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[ModTarget]:
    actual_system = system or platform.system()
    actual_home = _normalized(home or Path.home())
    actual_environ = environ or os.environ
    targets: dict[Path, ModTarget] = {}

    def add(path: Path | str, *, source: str, name: str = "") -> None:
        target = target_from_path(path, source=source, name=name, home=actual_home)
        key = _normalized(target.mods_dir)
        if key not in targets:
            targets[key] = target

    configured = actual_environ.get("MODFLOW_MODS_DIRS", "")
    for value in configured.split(os.pathsep):
        if value.strip():
            add(value.strip(), source="environment")
    for path in extra_paths:
        add(path, source="manual")

    direct, roots = _known_locations(
        system=actual_system,
        home=actual_home,
        environ=actual_environ,
    )
    for game_dir, source in direct:
        if game_dir.is_dir() or (game_dir / "mods").is_dir():
            add(game_dir, source=source, name="Minecraft")
    for root in roots:
        for mods_dir in _walk_mod_directories(root):
            add(mods_dir, source="automatic")

    source_order = {"environment": 0, "manual": 0, "standard": 1, "automatic": 1}

    def has_jars(target: ModTarget) -> bool:
        try:
            return any(
                path.is_file() and path.suffix.casefold() == ".jar"
                for path in target.mods_dir.iterdir()
            )
        except OSError:
            return False

    return sorted(
        targets.values(),
        key=lambda target: (
            source_order.get(target.source, 9),
            not has_jars(target),
            target.minecraft_version == "unknown" and target.loader == "unknown",
            target.name.casefold(),
            os.path.normcase(str(target.mods_dir)),
        ),
    )


def count_installed_mods(target: ModTarget) -> int:
    try:
        return sum(
            1
            for path in target.mods_dir.iterdir()
            if path.is_file() and path.suffix.casefold() == ".jar"
        )
    except OSError:
        return 0


def _process_text(values: Iterable[str]) -> str:
    text = "\0".join(values)
    text = text.replace("\\", "/")
    return os.path.normcase(text)


def _canonical_process_path(value: str, cwd: str) -> str:
    candidate = Path(value)
    if not candidate.is_absolute():
        if not cwd:
            return ""
        candidate = Path(cwd) / candidate
    try:
        return _process_text([str(_normalized(candidate))])
    except (OSError, RuntimeError):
        return ""


def _process_game_directories(command: list[str], cwd: str) -> Iterable[str]:
    if cwd:
        yield cwd
    for index, argument in enumerate(command):
        flag, separator, inline_value = argument.partition("=")
        if flag.casefold() not in _GAME_DIRECTORY_FLAGS:
            continue
        if separator and inline_value:
            yield inline_value
        elif index + 1 < len(command):
            yield command[index + 1]


def target_runtime_state(target: ModTarget) -> RuntimeState:
    target_path = _process_text([str(_normalized(target.game_dir))])
    inaccessible_java = False
    for process in psutil.process_iter(["name", "cmdline"]):
        try:
            name = str(process.info.get("name") or "").casefold()
        except (psutil.Error, OSError):
            continue
        if not any(marker in name for marker in ("java", "minecraft")):
            continue
        try:
            command = [str(value) for value in (process.info.get("cmdline") or [])]
            cwd = process.cwd()
        except (psutil.AccessDenied, psutil.ZombieProcess):
            inaccessible_java = True
            continue
        except (psutil.NoSuchProcess, OSError):
            continue
        if any(
            _canonical_process_path(candidate, cwd or "") == target_path
            for candidate in _process_game_directories(command, cwd or "")
        ):
            return RuntimeState.RUNNING
        haystack = _process_text([*command, cwd or ""])
        if target_path and target_path in haystack:
            return RuntimeState.RUNNING
    return RuntimeState.UNKNOWN if inaccessible_java else RuntimeState.STOPPED

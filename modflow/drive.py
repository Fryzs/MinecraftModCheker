from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from platformdirs import user_config_path

from .models import OperationProgress


DEFAULT_FOLDER_ID = "1RnswiA8_a2gawsEiDqvflwwLqhc1JcDH"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
APP_ID = "local.aventine.MinecraftModChecker"
MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024
MAX_SYNC_SIZE = 8 * 1024 * 1024 * 1024
LEGACY_KEYRING_USERNAME = "google-service-account"
WINDOWS_KEYRING_MANIFEST_SERVICE = f"{APP_ID}.drive-credentials"
WINDOWS_KEYRING_MANIFEST_USERNAME = "manifest"
WINDOWS_KEYRING_CHUNK_USERNAME = "data"
WINDOWS_KEYRING_CHUNK_BYTES = 1800
WINDOWS_KEYRING_MAX_CHUNKS = 16


class DriveError(RuntimeError):
    pass


class DriveCredentialsMissing(DriveError):
    pass


@dataclass(frozen=True, slots=True)
class ServiceAccount:
    client_email: str
    private_key: str

    @classmethod
    def from_json(cls, text: str) -> "ServiceAccount":
        try:
            document = json.loads(text)
        except json.JSONDecodeError as error:
            raise DriveError("JSON-ключ Google пошкоджений або має неправильний формат.") from error
        if not isinstance(document, dict) or document.get("type") != "service_account":
            raise DriveError("Потрібен JSON-ключ Google Service Account.")
        client_email = str(document.get("client_email", "")).strip()
        private_key = str(document.get("private_key", "")).strip()
        if not client_email or not private_key:
            raise DriveError("У JSON немає client_email або private_key.")
        try:
            loaded_key = serialization.load_pem_private_key(private_key.encode(), password=None)
        except (TypeError, ValueError) as error:
            raise DriveError("Private key у JSON не є коректним PEM-ключем.") from error
        if not isinstance(loaded_key, rsa.RSAPrivateKey):
            raise DriveError("Google Service Account потребує RSA private key.")
        return cls(client_email=client_email, private_key=private_key)

    def to_json(self) -> str:
        return json.dumps(
            {
                "type": "service_account",
                "client_email": self.client_email,
                "private_key": self.private_key,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )


@dataclass(frozen=True, slots=True)
class DriveFile:
    file_id: str
    name: str
    md5: str
    size: int


@dataclass(frozen=True, slots=True)
class DriveDownloadResult:
    remote_total: int
    unchanged: int
    downloaded: tuple[Path, ...]
    ignored_non_jars: int = 0


@dataclass(frozen=True, slots=True)
class _WindowsCredentialManifest:
    generation: str
    chunks: int
    sha256: str

    @classmethod
    def from_json(cls, text: str) -> "_WindowsCredentialManifest":
        try:
            document = json.loads(text)
        except (TypeError, json.JSONDecodeError) as error:
            raise DriveCredentialsMissing(
                "Збережений ключ Google Drive пошкоджено. Підключіть його повторно."
            ) from error
        if not isinstance(document, dict) or document.get("version") != 1:
            raise DriveCredentialsMissing(
                "Збережений ключ Google Drive має невідомий формат. Підключіть його повторно."
            )
        generation = str(document.get("generation", ""))
        sha256 = str(document.get("sha256", ""))
        chunks = document.get("chunks")
        if (
            not re.fullmatch(r"[0-9a-f]{16}", generation)
            or not re.fullmatch(r"[0-9a-f]{64}", sha256)
            or not isinstance(chunks, int)
            or isinstance(chunks, bool)
            or not 1 <= chunks <= WINDOWS_KEYRING_MAX_CHUNKS
            or not sha256.startswith(generation)
        ):
            raise DriveCredentialsMissing(
                "Збережений ключ Google Drive пошкоджено. Підключіть його повторно."
            )
        return cls(generation=generation, chunks=chunks, sha256=sha256)

    def to_json(self) -> str:
        return json.dumps(
            {
                "version": 1,
                "generation": self.generation,
                "chunks": self.chunks,
                "sha256": self.sha256,
            },
            separators=(",", ":"),
        )


def _base64url(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _http_error_message(error: urllib.error.HTTPError, operation: str) -> DriveError:
    reason = ""
    try:
        document = json.loads(error.read(16_384).decode("utf-8", errors="replace"))
        details = document.get("error", {}) if isinstance(document, dict) else {}
        reason = str(details.get("message", "")).strip() if isinstance(details, dict) else ""
    except (OSError, ValueError, TypeError):
        pass
    suffix = f": {reason}" if reason else f" (HTTP {error.code})"
    return DriveError(f"Google Drive: операцію «{operation}» не виконано{suffix}")


def _md5_file(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _windows_credential_chunks(value: str) -> tuple[str, ...]:
    """Split text below WinVault's byte limit without cutting Unicode characters."""
    chunks: list[str] = []
    current: list[str] = []
    current_bytes = 0
    for character in value:
        character_bytes = len(character.encode("utf-16-le"))
        if current and current_bytes + character_bytes > WINDOWS_KEYRING_CHUNK_BYTES:
            chunks.append("".join(current))
            current = []
            current_bytes = 0
        current.append(character)
        current_bytes += character_bytes
    if current:
        chunks.append("".join(current))
    if not chunks or len(chunks) > WINDOWS_KEYRING_MAX_CHUNKS:
        raise DriveError("Ключ Google Drive завеликий для Windows Credential Manager.")
    return tuple(chunks)


def _windows_chunk_service(generation: str, index: int) -> str:
    return f"{WINDOWS_KEYRING_MANIFEST_SERVICE}.{generation}.{index:02d}"


def _delete_keyring_entry(keyring_module: object, service: str, username: str) -> None:
    try:
        keyring_module.delete_password(service, username)  # type: ignore[attr-defined]
    except Exception:
        pass


def _read_windows_keyring_payload(
    keyring_module: object,
    manifest_text: str,
) -> str:
    manifest = _WindowsCredentialManifest.from_json(manifest_text)
    parts: list[str] = []
    for index in range(manifest.chunks):
        part = keyring_module.get_password(  # type: ignore[attr-defined]
            _windows_chunk_service(manifest.generation, index),
            WINDOWS_KEYRING_CHUNK_USERNAME,
        )
        if part is None:
            raise DriveCredentialsMissing(
                "Збережений ключ Google Drive неповний. Підключіть його повторно."
            )
        parts.append(part)
    serialized = "".join(parts)
    if hashlib.sha256(serialized.encode("utf-8")).hexdigest() != manifest.sha256:
        raise DriveCredentialsMissing(
            "Збережений ключ Google Drive пошкоджено. Підключіть його повторно."
        )
    return serialized


def _store_windows_keyring_payload(keyring_module: object, serialized: str) -> None:
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    chunks = _windows_credential_chunks(serialized)
    manifest = _WindowsCredentialManifest(
        generation=digest[:16],
        chunks=len(chunks),
        sha256=digest,
    )
    previous_text = keyring_module.get_password(  # type: ignore[attr-defined]
        WINDOWS_KEYRING_MANIFEST_SERVICE,
        WINDOWS_KEYRING_MANIFEST_USERNAME,
    )
    previous: _WindowsCredentialManifest | None = None
    if previous_text:
        try:
            previous = _WindowsCredentialManifest.from_json(previous_text)
        except DriveCredentialsMissing:
            pass

    written_services: list[str] = []
    try:
        for index, chunk in enumerate(chunks):
            service = _windows_chunk_service(manifest.generation, index)
            keyring_module.set_password(  # type: ignore[attr-defined]
                service,
                WINDOWS_KEYRING_CHUNK_USERNAME,
                chunk,
            )
            written_services.append(service)
        keyring_module.set_password(  # type: ignore[attr-defined]
            WINDOWS_KEYRING_MANIFEST_SERVICE,
            WINDOWS_KEYRING_MANIFEST_USERNAME,
            manifest.to_json(),
        )
    except Exception:
        if previous is None or previous.generation != manifest.generation:
            for service in written_services:
                _delete_keyring_entry(
                    keyring_module,
                    service,
                    WINDOWS_KEYRING_CHUNK_USERNAME,
                )
        raise

    if previous is not None and previous.generation != manifest.generation:
        for index in range(previous.chunks):
            _delete_keyring_entry(
                keyring_module,
                _windows_chunk_service(previous.generation, index),
                WINDOWS_KEYRING_CHUNK_USERNAME,
            )
    _delete_keyring_entry(keyring_module, APP_ID, LEGACY_KEYRING_USERNAME)


def credentials_marker_path() -> Path:
    return user_config_path("modflow", appauthor=None) / "drive-connected"


def has_credentials_hint() -> bool:
    configured = os.environ.get("MODFLOW_GOOGLE_SERVICE_ACCOUNT")
    return bool(configured) or credentials_marker_path().is_file()


def load_service_account() -> ServiceAccount:
    configured = os.environ.get("MODFLOW_GOOGLE_SERVICE_ACCOUNT")
    if configured:
        path = Path(configured).expanduser()
        try:
            return ServiceAccount.from_json(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise DriveCredentialsMissing(f"Не вдалося прочитати ключ: {path}") from error

    keyring_error = ""
    try:
        import keyring

        if os.name == "nt":
            manifest = keyring.get_password(
                WINDOWS_KEYRING_MANIFEST_SERVICE,
                WINDOWS_KEYRING_MANIFEST_USERNAME,
            )
            if manifest:
                return ServiceAccount.from_json(
                    _read_windows_keyring_payload(keyring, manifest)
                )
        stored = keyring.get_password(APP_ID, LEGACY_KEYRING_USERNAME)
        if stored:
            return ServiceAccount.from_json(stored)
    except DriveCredentialsMissing:
        raise
    except Exception as error:
        keyring_error = str(error)

    if os.name != "nt" and shutil.which("secret-tool") is not None:
        try:
            completed = subprocess.run(
                [
                    "secret-tool",
                    "lookup",
                    "application",
                    APP_ID,
                    "kind",
                    "google-service-account",
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DriveCredentialsMissing(
                "Не вдалося прочитати ключ із системного сховища."
            ) from error
        if completed.returncode == 0 and completed.stdout.strip():
            return ServiceAccount.from_json(completed.stdout)

    detail = f" ({keyring_error})" if keyring_error else ""
    raise DriveCredentialsMissing(
        "Ключ Google Drive ще не підключено або системне сховище недоступне" + detail
    )


def store_service_account(text: str) -> ServiceAccount:
    account = ServiceAccount.from_json(text)
    serialized = account.to_json()
    stored = False
    keyring_error = ""
    try:
        import keyring

        if os.name == "nt":
            _store_windows_keyring_payload(keyring, serialized)
        else:
            keyring.set_password(APP_ID, LEGACY_KEYRING_USERNAME, serialized)
        stored = True
    except Exception as error:
        keyring_error = str(error)

    if not stored and os.name != "nt" and shutil.which("secret-tool") is not None:
        try:
            completed = subprocess.run(
                [
                    "secret-tool",
                    "store",
                    "--label=Mod Flow: Google Drive",
                    "application",
                    APP_ID,
                    "kind",
                    "google-service-account",
                ],
                input=serialized,
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DriveError("Не вдалося зберегти ключ у системному сховищі.") from error
        if completed.returncode == 0:
            stored = True
        else:
            keyring_error = completed.stderr.strip() or keyring_error

    if not stored:
        detail = f": {keyring_error}" if keyring_error else "."
        raise DriveError("Системне сховище облікових даних недоступне" + detail)
    marker = credentials_marker_path()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(account.client_email + "\n", encoding="utf-8")
    if os.name != "nt":
        marker.chmod(0o600)
    return account


class GoogleDriveClient:
    def __init__(self, account: ServiceAccount, *, timeout: int = 60) -> None:
        self.account = account
        self.timeout = timeout
        self._access_token = ""
        self._expires_at = 0

    def _token(self) -> str:
        now = int(time.time())
        if self._access_token and now < self._expires_at - 60:
            return self._access_token
        header = _base64url(b'{"alg":"RS256","typ":"JWT"}')
        claims = _base64url(
            json.dumps(
                {
                    "iss": self.account.client_email,
                    "scope": DRIVE_SCOPE,
                    "aud": TOKEN_URL,
                    "iat": now,
                    "exp": now + 3600,
                },
                separators=(",", ":"),
            ).encode()
        )
        unsigned = f"{header}.{claims}".encode()
        key = serialization.load_pem_private_key(
            self.account.private_key.encode(), password=None
        )
        signature = key.sign(unsigned, padding.PKCS1v15(), hashes.SHA256())
        assertion = unsigned.decode() + "." + _base64url(signature)
        request = urllib.request.Request(
            TOKEN_URL,
            data=urllib.parse.urlencode(
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                }
            ).encode(),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "ModFlow/0.2",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                document = json.load(response)
        except urllib.error.HTTPError as error:
            raise _http_error_message(error, "авторизація") from error
        except (OSError, ValueError) as error:
            raise DriveError(f"Google Drive: помилка авторизації: {error}") from error
        token = str(document.get("access_token", ""))
        if not token:
            raise DriveError("Google Drive не повернув access token.")
        self._access_token = token
        self._expires_at = now + int(document.get("expires_in", 3600))
        return token

    def _authorized_request(self, url: str) -> urllib.request.Request:
        return urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self._token()}",
                "User-Agent": "ModFlow/0.2",
            },
        )

    def list_files(self, folder_id: str = DEFAULT_FOLDER_ID) -> tuple[list[DriveFile], int]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", folder_id):
            raise DriveError("Некоректний Google Drive Folder ID.")
        files: list[DriveFile] = []
        ignored_non_jars = 0
        page_token = ""
        while True:
            query = f"'{folder_id}' in parents and trashed = false"
            parameters = {
                "q": query,
                "pageSize": "1000",
                "fields": "nextPageToken,files(id,name,md5Checksum,mimeType,size)",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                parameters["pageToken"] = page_token
            url = DRIVE_FILES_URL + "?" + urllib.parse.urlencode(parameters)
            try:
                with urllib.request.urlopen(
                    self._authorized_request(url), timeout=self.timeout
                ) as response:
                    document = json.load(response)
            except urllib.error.HTTPError as error:
                raise _http_error_message(error, "отримання списку файлів") from error
            except (OSError, ValueError) as error:
                raise DriveError(f"Google Drive: список файлів недоступний: {error}") from error
            for item in document.get("files", []):
                name = str(item.get("name", ""))
                if not name.casefold().endswith(".jar"):
                    ignored_non_jars += 1
                    continue
                if (
                    not name
                    or Path(name).name != name
                    or "/" in name
                    or "\\" in name
                    or "\x00" in name
                ):
                    raise DriveError(f"Небезпечне ім'я файлу в Google Drive: {name!r}")
                file_id = str(item.get("id", ""))
                md5 = str(item.get("md5Checksum", "")).casefold()
                if not file_id or not re.fullmatch(r"[0-9a-f]{32}", md5):
                    raise DriveError(f"Google Drive не надав MD5 для {name}.")
                try:
                    size = int(item.get("size", 0))
                except (TypeError, ValueError):
                    size = 0
                if size <= 0 or size > MAX_FILE_SIZE:
                    raise DriveError(f"Неприпустимий розмір {name}: {size} байтів.")
                files.append(DriveFile(file_id=file_id, name=name, md5=md5, size=size))
            page_token = str(document.get("nextPageToken", ""))
            if not page_token:
                break

        names = [file.name.casefold() for file in files]
        if len(names) != len(set(names)):
            raise DriveError("У Google Drive є JAR з однаковими іменами.")
        files.sort(key=lambda file: file.name.casefold())
        return files, ignored_non_jars

    def download_file(
        self,
        remote: DriveFile,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
    ) -> None:
        url = (
            DRIVE_FILES_URL
            + "/"
            + urllib.parse.quote(remote.file_id, safe="")
            + "?alt=media&supportsAllDrives=true"
        )
        temporary = destination.with_name(destination.name + ".download")
        try:
            request = self._authorized_request(url)
            with urllib.request.urlopen(request, timeout=max(self.timeout, 180)) as response:
                with temporary.open("wb") as output:
                    completed = 0
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                        completed += len(chunk)
                        if progress:
                            progress(completed, remote.size)
            actual = _md5_file(temporary)
            if actual != remote.md5:
                raise DriveError(
                    f"MD5 не збігається для {remote.name}: очікувався {remote.md5}, отримано {actual}."
                )
            if temporary.stat().st_size != remote.size:
                raise DriveError(
                    f"Розмір не збігається для {remote.name}: очікувався {remote.size}, "
                    f"отримано {temporary.stat().st_size}."
                )
            os.replace(temporary, destination)
        except urllib.error.HTTPError as error:
            raise _http_error_message(error, f"завантаження {remote.name}") from error
        except OSError as error:
            raise DriveError(f"Не вдалося завантажити {remote.name}: {error}") from error
        finally:
            temporary.unlink(missing_ok=True)

    def download_changed(
        self,
        mods_dir: Path,
        staging_dir: Path,
        folder_id: str = DEFAULT_FOLDER_ID,
        progress: Callable[[OperationProgress], None] | None = None,
    ) -> DriveDownloadResult:
        remote_files, ignored = self.list_files(folder_id)
        total_size = sum(file.size for file in remote_files)
        if total_size > MAX_SYNC_SIZE:
            raise DriveError(
                f"Набір Google Drive завеликий: {total_size / (1024 ** 3):.1f} GiB."
            )
        staging_dir.mkdir(parents=True, exist_ok=False)
        downloaded: list[Path] = []
        unchanged = 0
        available_payloads: set[tuple[str, int]] = set()
        local_files = sorted(mods_dir.glob("*.jar"), key=lambda path: path.name.casefold())
        for index, local in enumerate(local_files, start=1):
            if not local.is_file():
                continue
            try:
                available_payloads.add((_md5_file(local), local.stat().st_size))
            except OSError:
                continue
            if progress:
                progress(
                    OperationProgress(
                        "local-inventory",
                        index,
                        len(local_files),
                        local.name,
                    )
                )

        pending: list[DriveFile] = []
        for index, remote in enumerate(remote_files, start=1):
            payload = (remote.md5, remote.size)
            if payload in available_payloads:
                unchanged += 1
            else:
                pending.append(remote)
                available_payloads.add(payload)
            if progress:
                progress(
                    OperationProgress(
                        "drive-compare",
                        index,
                        len(remote_files),
                        remote.name,
                    )
                )

        download_total = sum(remote.size for remote in pending)
        download_base = 0
        for remote in pending:
            destination = staging_dir / remote.name

            def report_file_progress(
                completed: int,
                _total: int,
                *,
                base: int = download_base,
                name: str = remote.name,
            ) -> None:
                if progress:
                    progress(
                        OperationProgress(
                            "drive-download",
                            base + completed,
                            download_total,
                            name,
                        )
                    )

            self.download_file(remote, destination, report_file_progress)
            downloaded.append(destination)
            download_base += remote.size
        return DriveDownloadResult(
            remote_total=len(remote_files),
            unchanged=unchanged,
            downloaded=tuple(downloaded),
            ignored_non_jars=ignored,
        )

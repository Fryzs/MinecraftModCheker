from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from modflow.drive import (
    APP_ID,
    DriveError,
    DriveCredentialsMissing,
    DriveFile,
    GoogleDriveClient,
    LEGACY_KEYRING_USERNAME,
    ServiceAccount,
    WINDOWS_KEYRING_CHUNK_BYTES,
    WINDOWS_KEYRING_MANIFEST_SERVICE,
    WINDOWS_KEYRING_MANIFEST_USERNAME,
    executable_service_account_path,
    load_service_account,
    store_service_account,
)
from modflow.tasks import CancellationToken, TaskCancelled


def md5(payload: bytes) -> str:
    return hashlib.md5(payload, usedforsecurity=False).hexdigest()


def service_account_json(*, use_ec_key: bool = False) -> str:
    key = (
        ec.generate_private_key(ec.SECP256R1())
        if use_ec_key
        else rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    return json.dumps(
        {
            "type": "service_account",
            "client_email": "mod-flow@example-project.iam.gserviceaccount.com",
            "private_key": pem,
        }
    )


class FakeDriveClient(GoogleDriveClient):
    def __init__(self, files: list[DriveFile], payloads: dict[str, bytes]) -> None:
        self.files = files
        self.payloads = payloads

    def list_files(self, folder_id: str = "unused") -> tuple[list[DriveFile], int]:
        return self.files, 2

    def download_file(
        self,
        remote: DriveFile,
        destination: Path,
        progress=None,
        cancellation: CancellationToken | None = None,
    ) -> None:
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        payload = self.payloads[remote.name]
        destination.write_bytes(payload)
        if progress:
            progress(len(payload), len(payload))


class ConcurrentFakeDriveClient(FakeDriveClient):
    def __init__(self, files: list[DriveFile], payloads: dict[str, bytes]) -> None:
        super().__init__(files, payloads)
        self.lock = threading.Lock()
        self.overlap = threading.Event()
        self.active = 0
        self.max_active = 0

    def download_file(
        self,
        remote: DriveFile,
        destination: Path,
        progress=None,
        cancellation: CancellationToken | None = None,
    ) -> None:
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            if self.active >= 2:
                self.overlap.set()
        try:
            self.overlap.wait(timeout=1)
            if cancellation is not None:
                cancellation.raise_if_cancelled()
            time.sleep(0.02)
            super().download_file(remote, destination, progress, cancellation)
        finally:
            with self.lock:
                self.active -= 1


class BlockingResponse:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.closed = threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def close(self) -> None:
        self.closed.set()

    def read(self, _size: int) -> bytes:
        self.started.set()
        self.closed.wait(timeout=2)
        raise OSError("response closed")


class ServiceAccountTests(unittest.TestCase):
    def test_accepts_valid_rsa_service_account(self) -> None:
        account = ServiceAccount.from_json(service_account_json())

        self.assertEqual(
            account.client_email,
            "mod-flow@example-project.iam.gserviceaccount.com",
        )
        self.assertIn("BEGIN PRIVATE KEY", account.private_key)

    def test_rejects_non_service_account_document(self) -> None:
        with self.assertRaisesRegex(DriveError, "Service Account"):
            ServiceAccount.from_json('{"type":"authorized_user"}')

    def test_rejects_non_rsa_private_key(self) -> None:
        with self.assertRaisesRegex(DriveError, "RSA"):
            ServiceAccount.from_json(service_account_json(use_ec_key=True))


class FakeWindowsKeyring:
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}
        self.writes: list[tuple[str, str, str]] = []

    def as_module(self) -> types.ModuleType:
        module = types.ModuleType("keyring")
        module.get_password = self.get_password  # type: ignore[attr-defined]
        module.set_password = self.set_password  # type: ignore[attr-defined]
        module.delete_password = self.delete_password  # type: ignore[attr-defined]
        return module

    def get_password(self, service: str, username: str) -> str | None:
        return self.entries.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if len(password.encode("utf-16-le")) > 2560:
            raise OSError(1783, "The stub received bad data")
        self.entries[(service, username)] = password
        self.writes.append((service, username, password))

    def delete_password(self, service: str, username: str) -> None:
        key = (service, username)
        if key not in self.entries:
            raise KeyError(key)
        del self.entries[key]


class WindowsCredentialStorageTests(unittest.TestCase):
    def test_finds_and_imports_service_account_beside_windows_executable(self) -> None:
        fake = FakeWindowsKeyring()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "ModFlow.exe"
            adjacent = root / "service-account.json"
            adjacent.write_text(service_account_json(), encoding="utf-8")
            marker = root / "config" / "drive-connected"
            with (
                patch.dict(sys.modules, {"keyring": fake.as_module()}),
                patch("modflow.drive.os.name", "nt"),
                patch.object(sys, "argv", [str(executable)]),
                patch("modflow.drive.credentials_marker_path", return_value=marker),
            ):
                self.assertEqual(executable_service_account_path(), adjacent)
                loaded = load_service_account()

            self.assertTrue(marker.is_file())

        self.assertEqual(
            loaded.client_email,
            "mod-flow@example-project.iam.gserviceaccount.com",
        )
        self.assertIn(
            (WINDOWS_KEYRING_MANIFEST_SERVICE, WINDOWS_KEYRING_MANIFEST_USERNAME),
            fake.entries,
        )

    def test_large_service_account_round_trips_in_bounded_chunks(self) -> None:
        source = service_account_json()
        serialized = ServiceAccount.from_json(source).to_json()
        self.assertGreater(len(serialized.encode("utf-16-le")), 2560)
        fake = FakeWindowsKeyring()
        fake.entries[(APP_ID, LEGACY_KEYRING_USERNAME)] = serialized

        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "drive-connected"
            with (
                patch.dict(sys.modules, {"keyring": fake.as_module()}),
                patch("modflow.drive.os.name", "nt"),
                patch("modflow.drive.credentials_marker_path", return_value=marker),
            ):
                legacy = load_service_account()
                stored = store_service_account(source)
                loaded = load_service_account()

        self.assertEqual(legacy, stored)
        self.assertEqual(stored, loaded)
        self.assertNotIn((APP_ID, LEGACY_KEYRING_USERNAME), fake.entries)
        self.assertIn(
            (WINDOWS_KEYRING_MANIFEST_SERVICE, WINDOWS_KEYRING_MANIFEST_USERNAME),
            fake.entries,
        )
        chunk_writes = [
            password
            for service, _username, password in fake.writes
            if service.startswith(WINDOWS_KEYRING_MANIFEST_SERVICE + ".")
        ]
        self.assertGreaterEqual(len(chunk_writes), 2)
        self.assertTrue(
            all(
                len(password.encode("utf-16-le")) <= WINDOWS_KEYRING_CHUNK_BYTES
                for password in chunk_writes
            )
        )

    def test_missing_windows_chunk_is_reported_as_damaged_credentials(self) -> None:
        fake = FakeWindowsKeyring()
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "drive-connected"
            with (
                patch.dict(sys.modules, {"keyring": fake.as_module()}),
                patch("modflow.drive.os.name", "nt"),
                patch("modflow.drive.credentials_marker_path", return_value=marker),
            ):
                store_service_account(service_account_json())
                chunk_key = next(
                    key
                    for key in fake.entries
                    if key[0].startswith(WINDOWS_KEYRING_MANIFEST_SERVICE + ".")
                )
                del fake.entries[chunk_key]
                with self.assertRaisesRegex(DriveCredentialsMissing, "неповний"):
                    load_service_account()


class DriveDownloadTests(unittest.TestCase):
    def test_cancellation_interrupts_an_active_http_download(self) -> None:
        payload = b"jar"
        remote = DriveFile("one", "one.jar", md5(payload), len(payload))
        response = BlockingResponse()
        cancellation = CancellationToken()
        client = GoogleDriveClient(ServiceAccount("unused@example.com", "unused"))
        errors: list[BaseException] = []

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / remote.name

            def run_download() -> None:
                try:
                    client.download_file(remote, destination, cancellation=cancellation)
                except BaseException as error:
                    errors.append(error)

            with (
                patch.object(client, "_authorized_request", return_value=object()),
                patch("modflow.drive.urllib.request.urlopen", return_value=response),
            ):
                worker = threading.Thread(target=run_download)
                worker.start()
                self.assertTrue(response.started.wait(timeout=1))
                cancellation.cancel()
                worker.join(timeout=1)

            self.assertFalse(worker.is_alive())
            self.assertFalse(destination.exists())
            self.assertFalse(destination.with_name(destination.name + ".download").exists())

        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TaskCancelled)

    def test_downloads_only_changed_files_and_preserves_local_extras(self) -> None:
        unchanged_bytes = b"same jar bytes"
        changed_bytes = b"new changed bytes"
        new_bytes = b"brand new bytes"
        files = [
            DriveFile("same", "same.jar", md5(unchanged_bytes), len(unchanged_bytes)),
            DriveFile(
                "same-alias",
                "same-with-another-name.jar",
                md5(unchanged_bytes),
                len(unchanged_bytes),
            ),
            DriveFile("changed", "changed.jar", md5(changed_bytes), len(changed_bytes)),
            DriveFile("new", "new.jar", md5(new_bytes), len(new_bytes)),
        ]
        client = FakeDriveClient(
            files,
            {"changed.jar": changed_bytes, "new.jar": new_bytes},
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mods = root / "mods"
            mods.mkdir()
            (mods / "same.jar").write_bytes(unchanged_bytes)
            (mods / "changed.jar").write_bytes(b"old bytes")
            extra = mods / "local-only.jar"
            extra.write_bytes(b"must remain")

            progress = []
            result = client.download_changed(mods, root / "staging", progress=progress.append)

            self.assertEqual(result.remote_total, 4)
            self.assertEqual(result.unchanged, 2)
            self.assertEqual(result.ignored_non_jars, 2)
            self.assertEqual(
                {path.name for path in result.downloaded},
                {"changed.jar", "new.jar"},
            )
            self.assertEqual((root / "staging" / "changed.jar").read_bytes(), changed_bytes)
            self.assertEqual((root / "staging" / "new.jar").read_bytes(), new_bytes)
            self.assertFalse((root / "staging" / "same-with-another-name.jar").exists())
            self.assertEqual(extra.read_bytes(), b"must remain")
            self.assertEqual((mods / "changed.jar").read_bytes(), b"old bytes")
            phases = {update.phase for update in progress}
            self.assertIn("local-inventory", phases)
            self.assertIn("drive-compare", phases)
            self.assertIn("drive-download", phases)
            final_download = [
                update for update in progress if update.phase == "drive-download"
            ][-1]
            self.assertEqual(final_download.completed, final_download.total)

    def test_downloads_multiple_changed_files_concurrently(self) -> None:
        payloads = {f"mod-{index}.jar": bytes([index]) * 64 for index in range(6)}
        files = [
            DriveFile(str(index), name, md5(payload), len(payload))
            for index, (name, payload) in enumerate(payloads.items())
        ]
        client = ConcurrentFakeDriveClient(files, payloads)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mods = root / "mods"
            mods.mkdir()
            result = client.download_changed(mods, root / "staging")

        self.assertEqual(len(result.downloaded), len(files))
        self.assertGreaterEqual(client.max_active, 2)

    def test_pre_cancelled_download_does_not_create_staging(self) -> None:
        payload = b"jar"
        client = FakeDriveClient(
            [DriveFile("one", "one.jar", md5(payload), len(payload))],
            {"one.jar": payload},
        )
        cancellation = CancellationToken()
        cancellation.cancel()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mods = root / "mods"
            mods.mkdir()
            staging = root / "staging"
            with self.assertRaises(TaskCancelled):
                client.download_changed(mods, staging, cancellation=cancellation)
            self.assertFalse(staging.exists())


if __name__ == "__main__":
    unittest.main()

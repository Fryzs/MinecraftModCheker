from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from modflow.drive import (
    DriveError,
    DriveFile,
    GoogleDriveClient,
    ServiceAccount,
)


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

    def download_file(self, remote: DriveFile, destination: Path, progress=None) -> None:
        payload = self.payloads[remote.name]
        destination.write_bytes(payload)
        if progress:
            progress(len(payload), len(payload))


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


class DriveDownloadTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

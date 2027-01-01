"""Security tests for authenticated, fail-closed backup handling."""

from __future__ import annotations

import hashlib
import json
import os
import tarfile
from pathlib import Path

import pytest

from scripts.backup_crypto import BackupCryptoError, decrypt_file, encrypt_file
from scripts.backup_restore import (
    BackupError,
    _archive_media,
    _normalized_member_name,
    _safe_tar_members,
    _validate_media_target,
    _verify_checksum,
    _write_checksum,
    restore_backup,
)


def _key(path: Path, value: bytes = b"K" * 32) -> Path:
    path.write_bytes(value)
    path.chmod(0o600)
    return path


def test_gcm_streaming_round_trip(tmp_path: Path) -> None:
    key = _key(tmp_path / "backup.key")
    source = tmp_path / "plain.bin"
    original = (bytes(range(256)) * 8192) + b"tail"
    source.write_bytes(original)
    encrypted, restored = tmp_path / "backup.enc", tmp_path / "restored.bin"

    encrypt_file(source, encrypted, key)
    decrypt_file(encrypted, restored, key)

    assert restored.read_bytes() == original
    assert encrypted.read_bytes().startswith(b"SMA-BACKUP-AES256GCM\x00\x02")


def test_wrong_key_and_modified_ciphertext_are_rejected_without_plaintext(
    tmp_path: Path,
) -> None:
    key = _key(tmp_path / "backup.key")
    wrong_key = _key(tmp_path / "wrong.key", b"W" * 32)
    source, encrypted = tmp_path / "plain", tmp_path / "backup.enc"
    source.write_bytes(b"sensitive database bytes")
    encrypt_file(source, encrypted, key)
    output = tmp_path / "should-not-exist"

    with pytest.raises(BackupCryptoError, match="authentication failed"):
        decrypt_file(encrypted, output, wrong_key)
    assert not output.exists()

    damaged = bytearray(encrypted.read_bytes())
    damaged[-17] ^= 0x20
    encrypted.write_bytes(damaged)
    with pytest.raises(BackupCryptoError, match="authentication failed"):
        decrypt_file(encrypted, output, key)
    assert not output.exists()


def test_legacy_cbc_is_rejected(tmp_path: Path) -> None:
    key = _key(tmp_path / "backup.key")
    legacy = tmp_path / "legacy.enc"
    legacy.write_bytes(b"Salted__" + b"x" * 64)

    with pytest.raises(BackupCryptoError, match="AES-CBC backups are rejected"):
        decrypt_file(legacy, tmp_path / "out", key)


def test_key_file_permissions_are_enforced(tmp_path: Path) -> None:
    key = _key(tmp_path / "backup.key")
    key.chmod(0o644)
    source = tmp_path / "plain"
    source.write_bytes(b"data")

    with pytest.raises(BackupCryptoError, match="permissions"):
        encrypt_file(source, tmp_path / "backup.enc", key)


def test_restore_requires_checksum_sidecar_and_exact_filename(tmp_path: Path) -> None:
    backup = tmp_path / "backup.tar.gz.enc"
    backup.write_bytes(b"test artifact")
    with pytest.raises(BackupError, match="required SHA-256 sidecar"):
        _verify_checksum(backup)

    digest = hashlib.sha256(backup.read_bytes()).hexdigest()
    sidecar = Path(str(backup) + ".sha256")
    sidecar.write_text(f"{digest}  another-name.enc\n", encoding="ascii")
    with pytest.raises(BackupError, match="different backup"):
        _verify_checksum(backup)

    sidecar.write_text(f"{digest}  {backup.name}\n", encoding="ascii")
    _verify_checksum(backup)
    backup.write_bytes(b"modified artifact")
    with pytest.raises(BackupError, match="SHA-256 verification failed"):
        _verify_checksum(backup)


def test_archive_path_validation_rejects_traversal_and_links(tmp_path: Path) -> None:
    assert _normalized_member_name("./images/photo.jpg") == "images/photo.jpg"
    with pytest.raises(BackupError, match="unsafe path"):
        _normalized_member_name("../../outside")
    with pytest.raises(BackupError, match="non-portable"):
        _normalized_member_name("images\\outside")

    archive_path = tmp_path / "link.tar"
    with tarfile.open(archive_path, "w") as archive:
        member = tarfile.TarInfo("linked")
        member.type = tarfile.SYMTYPE
        member.linkname = "/etc/passwd"
        archive.addfile(member)
    with (
        tarfile.open(archive_path, "r") as archive,
        pytest.raises(BackupError, match="link or special file"),
    ):
        _safe_tar_members(archive)


def test_backup_refuses_media_symlinks(tmp_path: Path) -> None:
    media = tmp_path / "media"
    media.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("not a backup file", encoding="utf-8")
    (media / "external.txt").symlink_to(outside)

    with pytest.raises(BackupError, match="symlink or unsupported special file"):
        _archive_media(media, tmp_path / "media.tar.gz")


def test_restore_preflight_rejects_symlink_media_target(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "file.txt").write_text("media", encoding="utf-8")
    actual = tmp_path / "actual-media"
    actual.mkdir()
    media_root = tmp_path / "media-root"
    media_root.symlink_to(actual, target_is_directory=True)

    with pytest.raises(BackupError, match="media root must be a real directory"):
        _validate_media_target(staging, media_root)


def test_restore_failure_is_fail_closed_and_does_not_put_password_in_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(tmp_path / "backup.key")
    source = tmp_path / "bundle.tar.gz"
    manifest = {
        "format": "sma-backup-v2",
        "encryption": "AES-256-GCM",
        "includes_media": False,
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "database.dump").write_bytes(b"fake custom-format dump")
    with tarfile.open(source, "w:gz") as archive:
        archive.add(tmp_path / "manifest.json", arcname="manifest.json")
        archive.add(tmp_path / "database.dump", arcname="database.dump")
    backup = tmp_path / "trusted.tar.gz.enc"
    encrypt_file(source, backup, key)
    _write_checksum(backup)

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    invocation_log = tmp_path / "invocations.jsonl"
    pg_restore = fake_bin / "pg_restore"
    pg_restore.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['FAKE_PG_LOG'], 'a', encoding='utf-8') as stream:\n"
        " stream.write(json.dumps({'args': sys.argv[1:], 'has_db_url': 'SMA_DATABASE_URL' in os.environ, 'has_pgpassword': 'PGPASSWORD' in os.environ, 'pgpass_mode': oct(os.stat(os.environ['PGPASSFILE']).st_mode & 0o777)}) + '\\n')\n"
        "if '--list' in sys.argv:\n print('1; 0 0 TABLE DATA public example postgres')\n sys.exit(0)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    pg_restore.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("FAKE_PG_LOG", str(invocation_log))
    monkeypatch.setenv("SMA_BACKUP_KEY_FILE", str(key))
    monkeypatch.setenv(
        "SMA_DATABASE_URL", "postgresql://backup_user:s3cr3t@db.example:5432/market"
    )
    monkeypatch.setenv("SMA_MEDIA_ROOT", str(tmp_path / "media"))

    with pytest.raises(BackupError, match="pg_restore failed"):
        restore_backup(str(backup))

    invocations = [json.loads(line) for line in invocation_log.read_text().splitlines()]
    assert len(invocations) == 2
    failed_restore = invocations[1]
    assert "--single-transaction" in failed_restore["args"]
    assert all("s3cr3t" not in arg for arg in failed_restore["args"])
    assert failed_restore["has_db_url"] is False
    assert failed_restore["has_pgpassword"] is False
    assert failed_restore["pgpass_mode"] == "0o600"

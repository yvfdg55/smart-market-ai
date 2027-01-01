#!/usr/bin/env python3
"""Create and restore authenticated Smart Market AI PostgreSQL/media backups."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, unquote, urlsplit

try:
    from scripts.backup_crypto import (
        BackupCryptoError,
        decrypt_file,
        encrypt_file,
        load_key,
    )
except ModuleNotFoundError:  # direct execution as scripts/backup_restore.py
    from backup_crypto import BackupCryptoError, decrypt_file, encrypt_file, load_key

FORMAT = "sma-backup-v2"
CHECKSUM_RE = re.compile(r"^([0-9a-f]{64})  ([^\r\n]+)\n?$", re.IGNORECASE)
MAX_MANIFEST_BYTES = 64 * 1024
PG_QUERY_ENV = {
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslcrl": "PGSSLCRL",
    "gssencmode": "PGGSSENCMODE",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
    "application_name": "PGAPPNAME",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "channel_binding": "PGCHANNELBINDING",
}


class BackupError(RuntimeError):
    """Expected backup or restore failure with a safe user-facing message."""


def _safe_env_db(url: str, work_dir: Path) -> tuple[dict[str, str], str]:
    """Build libpq environment and a private pgpass file without argv secrets."""
    normalized = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
        raise BackupError("database URL must be a PostgreSQL URL with a hostname")
    database = unquote(parsed.path.lstrip("/"))
    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    if not database or not username:
        raise BackupError("database URL must include a database and username")
    if any(
        "\n" in value or "\r" in value
        for value in (parsed.hostname, database, username, password)
    ):
        raise BackupError("database URL fields contain an invalid line break")
    try:
        port = str(parsed.port or 5432)
    except ValueError as exc:
        raise BackupError("database URL contains an invalid port") from exc

    env = os.environ.copy()
    for secret_url_name in (
        "SMA_DATABASE_URL",
        "SMA_BACKUP_DATABASE_URL",
        "SMA_MIGRATION_DATABASE_URL",
    ):
        env.pop(secret_url_name, None)
    env.update(
        {
            "PGHOST": parsed.hostname,
            "PGPORT": port,
            "PGDATABASE": database,
            "PGUSER": username,
        }
    )
    options = dict(parse_qsl(parsed.query, keep_blank_values=True))
    unsupported = sorted(set(options) - set(PG_QUERY_ENV))
    if unsupported:
        raise BackupError(
            "unsupported PostgreSQL URL option(s): " + ", ".join(unsupported)
        )
    for key, value in options.items():
        env[PG_QUERY_ENV[key]] = value

    passfile = work_dir / "pgpass"

    def escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace(":", "\\:")

    passfile.write_text(
        ":".join(
            (
                escape(parsed.hostname),
                escape(port),
                escape(database),
                escape(username),
                escape(password),
            )
        )
        + "\n",
        encoding="utf-8",
    )
    os.chmod(passfile, 0o600)
    env["PGPASSFILE"] = str(passfile)
    # Do not pass a password through environment variables or subprocess argv.
    env.pop("PGPASSWORD", None)
    return env, database


def _require_key_file() -> Path:
    raw = os.environ.get("SMA_BACKUP_KEY_FILE", "")
    if not raw:
        raise BackupError(
            "set SMA_BACKUP_KEY_FILE to a private 32-byte backup key file"
        )
    key = Path(raw)
    if key.is_symlink() or not key.is_file():
        raise BackupError("backup key must be a regular, non-symlink file")
    try:
        load_key(key)
    except BackupCryptoError as exc:
        raise BackupError(str(exc)) from exc
    return key


def _database_url(restore: bool = False) -> str:
    names = (
        ("SMA_BACKUP_DATABASE_URL", "SMA_DATABASE_URL")
        if restore
        else (
            "SMA_BACKUP_DATABASE_URL",
            "SMA_MIGRATION_DATABASE_URL",
            "SMA_DATABASE_URL",
        )
    )
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise BackupError(
        "no database URL set (SMA_BACKUP_DATABASE_URL / SMA_DATABASE_URL)"
    )


def _run(
    args: list[str], env: dict[str, str], *, stdout=None, check: bool = True
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, env=env, stdout=stdout, check=check, text=True)
    except FileNotFoundError as exc:
        raise BackupError(f"required PostgreSQL utility not found: {args[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise BackupError(
            f"{args[0]} failed with exit status {exc.returncode}"
        ) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_checksum(backup: Path) -> None:
    checksum = backup.with_name(backup.name + ".sha256")
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{checksum.name}.", suffix=".tmp", dir=checksum.parent
    )
    temporary = Path(temporary_name)
    complete = False
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as output:
            output.write(f"{_sha256(backup)}  {backup.name}\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, checksum)
        complete = True
    finally:
        if not complete:
            temporary.unlink(missing_ok=True)


def _verify_checksum(backup: Path) -> None:
    sidecar = backup.with_name(backup.name + ".sha256")
    if sidecar.is_symlink() or not sidecar.is_file():
        raise BackupError(
            "required SHA-256 sidecar is missing or is not a regular file; refusing restore"
        )
    try:
        content = sidecar.read_text(encoding="ascii")
    except (OSError, UnicodeError) as exc:
        raise BackupError("SHA-256 sidecar cannot be read") from exc
    match = CHECKSUM_RE.fullmatch(content)
    if not match or match.group(2) != backup.name:
        raise BackupError(
            "SHA-256 sidecar has an invalid format or names a different backup"
        )
    if not hmac.compare_digest(match.group(1).lower(), _sha256(backup)):
        raise BackupError("SHA-256 verification failed; backup is damaged or modified")


def _archive_media(root: Path, target: Path) -> bool:
    if not root.is_dir():
        return False
    if root.is_symlink():
        raise BackupError("media root must not be a symlink")
    for path in root.rglob("*"):
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise BackupError(
                "media directory contains a symlink or unsupported special file"
            )
    with tarfile.open(target, "w:gz") as archive:
        archive.add(root, arcname=".", recursive=True)
    return True


def create_backup(output_dir: str) -> Path:
    key_path = _require_key_file()
    db_url = _database_url()
    media_root = Path(os.environ.get("SMA_MEDIA_ROOT", "/var/lib/smart-market/media"))
    destination_dir = Path(output_dir)
    destination_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(destination_dir, 0o700)

    with tempfile.TemporaryDirectory(prefix="sma-backup-") as temporary:
        work = Path(temporary)
        env, database = _safe_env_db(db_url, work)
        dump = work / "database.dump"
        _run(
            [
                "pg_dump",
                "--host",
                env["PGHOST"],
                "--port",
                env["PGPORT"],
                "--username",
                env["PGUSER"],
                "--dbname",
                database,
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                f"--file={dump}",
            ],
            env,
        )
        migration = "unknown"
        if shutil.which("psql"):
            result = subprocess.run(
                [
                    "psql",
                    "--host",
                    env["PGHOST"],
                    "--port",
                    env["PGPORT"],
                    "--username",
                    env["PGUSER"],
                    "--dbname",
                    database,
                    "-Atc",
                    "SELECT version_num FROM alembic_version LIMIT 1",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                migration = result.stdout.strip()[:200]
        media_archive = work / "media.tar.gz"
        media_included = _archive_media(media_root, media_archive)
        manifest = {
            "format": FORMAT,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "migration_version": migration,
            "includes_media": media_included,
            "encryption": "AES-256-GCM",
            "checksum": "SHA-256 (mandatory sidecar)",
        }
        (work / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        bundle = work / "bundle.tar.gz"
        with tarfile.open(bundle, "w:gz") as archive:
            archive.add(dump, arcname="database.dump")
            archive.add(work / "manifest.json", arcname="manifest.json")
            if media_included:
                archive.add(media_archive, arcname="media.tar.gz")

        stamp = (
            time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            + f"{time.time_ns() % 1_000_000_000:09d}Z"
        )
        final = destination_dir / f"sma-backup-{stamp}-{os.urandom(4).hex()}.tar.gz.enc"
        try:
            reservation_fd = os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(reservation_fd)
        except FileExistsError as exc:
            raise BackupError(
                "could not allocate a unique backup filename; retry the backup"
            ) from exc
        temporary_encrypted = destination_dir / ("." + final.name + ".tmp")
        complete = False
        try:
            encrypt_file(bundle, temporary_encrypted, key_path)
            os.replace(temporary_encrypted, final)
            _write_checksum(final)
            complete = True
        finally:
            temporary_encrypted.unlink(missing_ok=True)
            if not complete:
                final.unlink(missing_ok=True)
                final.with_name(final.name + ".sha256").unlink(missing_ok=True)
    return final


def _normalized_member_name(name: str) -> str:
    if "\\" in name:
        raise BackupError("archive contains a non-portable path")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise BackupError("archive contains an unsafe path")
    parts = [part for part in path.parts if part not in ("", ".")]
    return "/".join(parts) if parts else "."


def _safe_tar_members(
    archive: tarfile.TarFile, *, allowed_top: set[str] | None = None
) -> list[tarfile.TarInfo]:
    members = archive.getmembers()
    seen: set[str] = set()
    for member in members:
        name = _normalized_member_name(member.name)
        if name in seen:
            raise BackupError("archive contains duplicate paths")
        seen.add(name)
        if allowed_top is not None and name not in allowed_top:
            raise BackupError("backup bundle contains an unexpected entry")
        if not (member.isfile() or member.isdir()):
            raise BackupError(
                "archive contains a link or special file; refusing extraction"
            )
    return members


def _extract_file(
    archive: tarfile.TarFile, member: tarfile.TarInfo, destination: Path
) -> None:
    source = archive.extractfile(member)
    if source is None:
        raise BackupError("archive entry cannot be read")
    with source, destination.open("xb") as output:
        shutil.copyfileobj(source, output, length=1024 * 1024)
    os.chmod(destination, 0o600)


def _stage_media(archive_path: Path, staging: Path) -> None:
    staging.mkdir(mode=0o700)
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            members = _safe_tar_members(archive)
            for member in members:
                relative = _normalized_member_name(member.name)
                if relative == ".":
                    if not member.isdir():
                        raise BackupError("invalid media archive root")
                    continue
                destination = staging.joinpath(*PurePosixPath(relative).parts)
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if member.isdir():
                    destination.mkdir(exist_ok=True, mode=0o700)
                else:
                    _extract_file(archive, member, destination)
    except (tarfile.TarError, OSError) as exc:
        raise BackupError("media archive is invalid or incomplete") from exc


def _validate_media_target(staging: Path, media_root: Path) -> None:
    for parent in reversed(media_root.parents):
        if parent.is_symlink():
            raise BackupError("media root path must not traverse a symlink")
    if media_root.is_symlink() or (media_root.exists() and not media_root.is_dir()):
        raise BackupError("media root must be a real directory, not a symlink")
    for source in staging.rglob("*"):
        relative = source.relative_to(staging)
        destination = media_root / relative
        current = media_root
        for part in relative.parts[:-1]:
            current = current / part
            if current.is_symlink() or (current.exists() and not current.is_dir()):
                raise BackupError(
                    "media restore would traverse a symlink or non-directory"
                )
        if destination.is_symlink():
            raise BackupError("media restore refuses to overwrite a symlink")
        if destination.exists() and source.is_dir() != destination.is_dir():
            raise BackupError(
                "media restore would overwrite a file with a directory or vice versa"
            )


def _install_media(staging: Path, media_root: Path) -> None:
    _validate_media_target(staging, media_root)
    media_root.mkdir(parents=True, exist_ok=True)
    for source in sorted(staging.rglob("*")):
        relative = source.relative_to(staging)
        destination = media_root / relative
        current = media_root
        for part in relative.parts[:-1]:
            current = current / part
            if current.exists() and (current.is_symlink() or not current.is_dir()):
                raise BackupError(
                    "media restore would traverse a symlink or non-directory"
                )
            current.mkdir(exist_ok=True, mode=0o700)
        if source.is_dir():
            if destination.exists() and (
                destination.is_symlink() or not destination.is_dir()
            ):
                raise BackupError(
                    "media restore would overwrite a symlink or non-directory"
                )
            destination.mkdir(exist_ok=True, mode=0o700)
        else:
            if destination.is_symlink():
                raise BackupError("media restore refuses to overwrite a symlink")
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{destination.name}.",
                suffix=".restore-tmp",
                dir=destination.parent,
            )
            temporary = Path(temporary_name)
            complete = False
            try:
                with os.fdopen(fd, "wb") as output, source.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output, length=1024 * 1024)
                    output.flush()
                    os.fsync(output.fileno())
                os.chmod(temporary, 0o600)
                os.replace(temporary, destination)
                complete = True
            finally:
                if not complete:
                    temporary.unlink(missing_ok=True)


def restore_backup(backup_arg: str) -> None:
    backup = Path(backup_arg)
    if backup.is_symlink() or not backup.is_file():
        raise BackupError("backup file not found or is not a regular file")
    _verify_checksum(backup)
    key_path = _require_key_file()
    db_url = _database_url(restore=True)
    media_root = Path(os.environ.get("SMA_MEDIA_ROOT", "/var/lib/smart-market/media"))

    with tempfile.TemporaryDirectory(prefix="sma-restore-") as temporary:
        work = Path(temporary)
        env, database = _safe_env_db(db_url, work)
        bundle = work / "bundle.tar.gz"
        try:
            decrypt_file(backup, bundle, key_path)
        except BackupCryptoError as exc:
            raise BackupError(str(exc)) from exc
        try:
            with tarfile.open(bundle, "r:gz") as archive:
                members = _safe_tar_members(
                    archive,
                    allowed_top={"database.dump", "manifest.json", "media.tar.gz"},
                )
                by_name = {
                    _normalized_member_name(member.name): member for member in members
                }
                if (
                    len(by_name) != len(members)
                    or "database.dump" not in by_name
                    or "manifest.json" not in by_name
                ):
                    raise BackupError(
                        "backup bundle is incomplete or contains duplicate entries"
                    )
                if (
                    not by_name["database.dump"].isfile()
                    or not by_name["manifest.json"].isfile()
                ):
                    raise BackupError("backup bundle has invalid required entries")
                if by_name["manifest.json"].size > MAX_MANIFEST_BYTES:
                    raise BackupError("backup manifest is too large")
                _extract_file(archive, by_name["database.dump"], work / "database.dump")
                raw_manifest = archive.extractfile(by_name["manifest.json"])
                if raw_manifest is None:
                    raise BackupError("backup manifest cannot be read")
                manifest = json.loads(
                    raw_manifest.read(MAX_MANIFEST_BYTES + 1).decode("utf-8")
                )
                if (
                    manifest.get("format") != FORMAT
                    or manifest.get("encryption") != "AES-256-GCM"
                ):
                    raise BackupError("unsupported or untrusted backup manifest")
                if not isinstance(manifest.get("includes_media"), bool) or manifest[
                    "includes_media"
                ] != ("media.tar.gz" in by_name):
                    raise BackupError("manifest does not match backup contents")
                if "media.tar.gz" in by_name:
                    _extract_file(
                        archive, by_name["media.tar.gz"], work / "media.tar.gz"
                    )
        except BackupError:
            raise
        except (tarfile.TarError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise BackupError(
                "decrypted backup bundle is invalid or incomplete"
            ) from exc

        staged_media = work / "validated-media"
        if (work / "media.tar.gz").exists():
            _stage_media(work / "media.tar.gz", staged_media)
            _validate_media_target(staged_media, media_root)
        # Validate that the target understands the custom dump before touching it.
        toc = _run(
            ["pg_restore", "--list", str(work / "database.dump")],
            env,
            stdout=subprocess.PIPE,
        ).stdout
        filtered_toc = (
            "\n".join(
                line
                for line in toc.splitlines()
                if not re.match(
                    r"^\s*\d+;\s+\d+\s+\d+\s+(?:EXTENSION|COMMENT - EXTENSION)\b", line
                )
            )
            + "\n"
        )
        toc_path = work / "toc.list"
        toc_path.write_text(filtered_toc, encoding="utf-8")
        os.chmod(toc_path, 0o600)

        # PostgreSQL applies --single-transaction, so a failed restore rolls back.
        _run(
            [
                "pg_restore",
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--single-transaction",
                "--use-list",
                str(toc_path),
                "--dbname",
                database,
                str(work / "database.dump"),
            ],
            env,
        )
        if staged_media.exists():
            _install_media(staged_media, media_root)
    print(
        "Restore complete. Verify the application readiness endpoint and migration version."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    backup_parser = subparsers.add_parser("backup")
    backup_parser.add_argument("output_dir", nargs="?", default="backups")
    restore_parser = subparsers.add_parser("restore")
    restore_parser.add_argument("backup_file")
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            output = create_backup(args.output_dir)
            print(f"Backup written: {output} ({output.stat().st_size} bytes)")
            print(f"Mandatory checksum: {output}.sha256")
        else:
            restore_backup(args.backup_file)
        return 0
    except (BackupError, OSError) as exc:
        print(f"backup error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Authenticated streaming encryption for Smart Market backup artifacts.

Format v2 is: magic || 96-bit nonce || ciphertext || 128-bit GCM tag.
The magic is authenticated as associated data. Encryption keys are read from a
0600-or-stricter file and are never accepted on the command line.
"""

from __future__ import annotations

import os
import secrets
import stat
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = b"SMA-BACKUP-AES256GCM\x00\x02"
NONCE_BYTES = 12
TAG_BYTES = 16
CHUNK_BYTES = 1024 * 1024


class BackupCryptoError(ValueError):
    """Invalid key or unauthenticated/unsupported backup artifact."""


def load_key(key_path: str | os.PathLike[str]) -> bytes:
    path = Path(key_path)
    if path.is_symlink() or not path.is_file():
        raise BackupCryptoError("backup key must be a regular, non-symlink file")
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise BackupCryptoError(
            "backup key file permissions must exclude group and other access (chmod 600)"
        )
    raw = path.read_bytes()
    if len(raw) == 32:
        return raw
    candidate = raw.strip()
    if len(candidate) == 64:
        try:
            return bytes.fromhex(candidate.decode("ascii"))
        except (UnicodeDecodeError, ValueError):
            pass
    raise BackupCryptoError(
        "backup key must be exactly 32 raw bytes or 64 hexadecimal characters"
    )


def _atomic_output(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.fchmod(fd, 0o600)
    return fd, Path(name)


def encrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    key_path: str | os.PathLike[str],
) -> None:
    key = load_key(key_path)
    source_path, destination_path = Path(source), Path(destination)
    nonce = secrets.token_bytes(NONCE_BYTES)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(MAGIC)
    fd, temporary = _atomic_output(destination_path)
    complete = False
    try:
        with os.fdopen(fd, "wb") as output, source_path.open("rb") as input_file:
            output.write(MAGIC)
            output.write(nonce)
            while chunk := input_file.read(CHUNK_BYTES):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination_path)
        complete = True
    finally:
        if not complete:
            temporary.unlink(missing_ok=True)


def decrypt_file(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    key_path: str | os.PathLike[str],
) -> None:
    key = load_key(key_path)
    source_path, destination_path = Path(source), Path(destination)
    minimum_size = len(MAGIC) + NONCE_BYTES + TAG_BYTES
    size = source_path.stat().st_size
    if size < minimum_size:
        raise BackupCryptoError(
            "backup is truncated or is not an authenticated v2 backup"
        )
    fd, temporary = _atomic_output(destination_path)
    complete = False
    try:
        with source_path.open("rb") as input_file:
            header = input_file.read(len(MAGIC))
            if header != MAGIC:
                raise BackupCryptoError(
                    "unsupported or unauthenticated backup format; AES-CBC backups are rejected"
                )
            nonce = input_file.read(NONCE_BYTES)
            ciphertext_bytes = size - len(MAGIC) - NONCE_BYTES - TAG_BYTES
            input_file.seek(size - TAG_BYTES)
            tag = input_file.read(TAG_BYTES)
            input_file.seek(len(MAGIC) + NONCE_BYTES)
            decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC)
            with os.fdopen(fd, "wb") as output:
                remaining = ciphertext_bytes
                while remaining:
                    chunk = input_file.read(min(CHUNK_BYTES, remaining))
                    if not chunk:
                        raise BackupCryptoError("backup is truncated")
                    remaining -= len(chunk)
                    output.write(decryptor.update(chunk))
                output.write(decryptor.finalize())
                output.flush()
                os.fsync(output.fileno())
        os.replace(temporary, destination_path)
        complete = True
    except InvalidTag as exc:
        raise BackupCryptoError(
            "backup authentication failed (wrong key or modified backup)"
        ) from exc
    finally:
        if not complete:
            temporary.unlink(missing_ok=True)

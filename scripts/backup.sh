#!/usr/bin/env bash
# Encrypted local backup: PostgreSQL custom-format dump + media files + manifest.
# Usage: scripts/backup.sh [output_dir]
# Env:
#   SMA_BACKUP_DATABASE_URL | SMA_MIGRATION_DATABASE_URL | SMA_DATABASE_URL  (postgres URL)
#   SMA_BACKUP_KEY_FILE   path to a key file, >= 32 bytes, mode 600 (required)
#   SMA_MEDIA_ROOT        media directory to archive (optional, default /var/lib/smart-market/media)
set -euo pipefail

OUT_DIR="${1:-backups}"
: "${SMA_BACKUP_KEY_FILE:?set SMA_BACKUP_KEY_FILE to a key file (>= 32 bytes, mode 600)}"
if [[ ! -f "$SMA_BACKUP_KEY_FILE" ]]; then
  echo "backup key file not found: $SMA_BACKUP_KEY_FILE" >&2
  exit 1
fi
key_bytes=$(wc -c < "$SMA_BACKUP_KEY_FILE")
if (( key_bytes < 32 )); then
  echo "backup key file must contain at least 32 bytes" >&2
  exit 1
fi
key_mode=$(stat -c %a "$SMA_BACKUP_KEY_FILE")
if [[ "${key_mode: -2}" != "00" ]]; then
  echo "backup key file must not be readable by group or others (chmod 600)" >&2
  exit 1
fi

DB_URL="${SMA_BACKUP_DATABASE_URL:-${SMA_MIGRATION_DATABASE_URL:-${SMA_DATABASE_URL:-}}}"
if [[ -z "$DB_URL" ]]; then
  echo "no database URL set (SMA_BACKUP_DATABASE_URL / SMA_MIGRATION_DATABASE_URL / SMA_DATABASE_URL)" >&2
  exit 1
fi
PSQL_URL="${DB_URL/#postgresql+asyncpg:\/\//postgresql://}"
PSQL_URL="${PSQL_URL/#postgres:\/\//postgresql://}"

MEDIA_ROOT="${SMA_MEDIA_ROOT:-/var/lib/smart-market/media}"
if ! command -v pg_dump >/dev/null 2>&1; then
  echo "pg_dump not found; install postgresql-client" >&2
  exit 1
fi
if ! command -v openssl >/dev/null 2>&1; then
  echo "openssl not found" >&2
  exit 1
fi

umask 077
mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"
WORK_DIR=$(mktemp -d)
trap 'rm -rf "$WORK_DIR"' EXIT

echo "Dumping database..."
pg_dump "$PSQL_URL" --format=custom --no-owner --no-privileges --file="$WORK_DIR/database.dump"
if command -v psql >/dev/null 2>&1; then
  MIGRATION=$(psql "$PSQL_URL" -Atc "SELECT version_num FROM alembic_version LIMIT 1" 2>/dev/null || echo "unknown")
else
  MIGRATION="unknown"
fi

MEDIA_INCLUDED=false
if [[ -d "$MEDIA_ROOT" ]]; then
  echo "Archiving media root..."
  tar -czf "$WORK_DIR/media.tar.gz" -C "$MEDIA_ROOT" .
  MEDIA_INCLUDED=true
fi

python3 - "$WORK_DIR/manifest.json" "$MIGRATION" "$MEDIA_INCLUDED" <<'PY'
import json, sys, time
path, migration, media = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "format": "sma-backup-v1",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "migration_version": migration,
            "includes_media": media,
            "encryption": "openssl-aes-256-cbc-pbkdf2-sha256",
        },
        handle,
        ensure_ascii=False,
        indent=2,
    )
PY

echo "Packing and encrypting..."
tar -czf "$WORK_DIR/bundle.tar.gz" -C "$WORK_DIR" database.dump manifest.json $( [[ "$MEDIA_INCLUDED" == "true" ]] && echo media.tar.gz )
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP_FILE="$OUT_DIR/sma-backup-$STAMP.tar.gz.enc"
openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 -md sha256 \
  -pass "file:$SMA_BACKUP_KEY_FILE" -in "$WORK_DIR/bundle.tar.gz" -out "$BACKUP_FILE"
( cd "$OUT_DIR" && sha256sum "$(basename "$BACKUP_FILE")" > "$(basename "$BACKUP_FILE").sha256" )

SIZE=$(wc -c < "$BACKUP_FILE")
echo "Backup written: $BACKUP_FILE (${SIZE} bytes), checksum: ${BACKUP_FILE}.sha256"
echo "Restore with: scripts/restore.sh $BACKUP_FILE"

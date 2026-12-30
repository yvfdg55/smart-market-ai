#!/usr/bin/env bash
# Decrypt and restore a local Smart Market backup produced by scripts/backup.sh.
# Usage: scripts/restore.sh <backup.tar.gz.enc>
# Env: SMA_BACKUP_KEY_FILE (required), SMA_BACKUP_DATABASE_URL | SMA_DATABASE_URL (target DB), SMA_MEDIA_ROOT
# The database restore uses --clean --if-exists; run it during a maintenance window.
set -euo pipefail

BACKUP_FILE="${1:?usage: scripts/restore.sh <backup.tar.gz.enc>}"
: "${SMA_BACKUP_KEY_FILE:?set SMA_BACKUP_KEY_FILE to the key file used for the backup}"
DB_URL="${SMA_BACKUP_DATABASE_URL:-${SMA_DATABASE_URL:-}}"
if [[ -z "$DB_URL" ]]; then
  echo "no target database URL set (SMA_BACKUP_DATABASE_URL / SMA_DATABASE_URL)" >&2
  exit 1
fi
PSQL_URL="${DB_URL/#postgresql+asyncpg:\/\//postgresql://}"
PSQL_URL="${PSQL_URL/#postgres:\/\//postgresql://}"
MEDIA_ROOT="${SMA_MEDIA_ROOT:-/var/lib/smart-market/media}"

if [[ ! -f "$BACKUP_FILE" ]]; then
  echo "backup file not found: $BACKUP_FILE" >&2
  exit 1
fi
if [[ -f "${BACKUP_FILE}.sha256" ]]; then
  echo "Verifying checksum..."
  ( cd "$(dirname "$BACKUP_FILE")" && sha256sum -c "$(basename "${BACKUP_FILE}.sha256")" )
fi

umask 077
WORK_DIR=$(mktemp -d)
trap 'rm -rf "$WORK_DIR"' EXIT

echo "Decrypting..."
if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -iter 200000 -md sha256 \
  -pass "file:$SMA_BACKUP_KEY_FILE" -in "$BACKUP_FILE" -out "$WORK_DIR/bundle.tar.gz" 2>/dev/null; then
  echo "decryption failed (wrong key or corrupted backup)" >&2
  exit 1
fi
tar -xzf "$WORK_DIR/bundle.tar.gz" -C "$WORK_DIR"
if [[ ! -f "$WORK_DIR/database.dump" ]]; then
  echo "bundle has no database.dump" >&2
  exit 1
fi

if command -v psql >/dev/null 2>&1; then
  HAS_VECTOR=$(psql "$PSQL_URL" -Atc "SELECT count(*) FROM pg_extension WHERE extname = 'vector'" 2>/dev/null || echo "0")
  if [[ "$HAS_VECTOR" != "1" ]]; then
    echo "target database has no pgvector extension; initialize it first with" >&2
    echo "  infra/compose/postgres/init/01_roles.sh (runs as superuser) or CREATE EXTENSION vector;" >&2
    exit 1
  fi
fi

# Keep the superuser-owned pgvector extension untouched (a non-superuser migrator
# cannot create or drop it); restore every other schema object and all data.
pg_restore -l "$WORK_DIR/database.dump" \
  | grep -Ev '^[0-9]+; [0-9]+ [0-9]+ (EXTENSION|COMMENT - EXTENSION)' > "$WORK_DIR/toc.list"

echo "Restoring database (clean, single transaction)..."
pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction \
  -L "$WORK_DIR/toc.list" -d "$PSQL_URL" "$WORK_DIR/database.dump"

if [[ -f "$WORK_DIR/media.tar.gz" ]]; then
  echo "Restoring media files to $MEDIA_ROOT..."
  mkdir -p "$MEDIA_ROOT"
  tar -xzf "$WORK_DIR/media.tar.gz" -C "$MEDIA_ROOT"
fi

echo "Restore complete. Verify with: curl -fsS http://127.0.0.1:8000/health/ready"

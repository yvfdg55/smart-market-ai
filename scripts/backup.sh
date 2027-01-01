#!/usr/bin/env bash
# Usage: scripts/backup.sh [output_dir]
# Secrets are read from SMA_BACKUP_KEY_FILE and a private temporary PGPASSFILE.
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/backup_restore.py" backup "${1:-backups}"

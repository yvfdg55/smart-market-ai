#!/usr/bin/env bash
# Usage: scripts/restore.sh <backup.tar.gz.enc>
# Requires the matching mandatory .sha256 sidecar and SMA_BACKUP_KEY_FILE.
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 1 ]]; then
  echo "usage: scripts/restore.sh <backup.tar.gz.enc>" >&2
  exit 2
fi
exec python3 "$SCRIPT_DIR/backup_restore.py" restore "$1"

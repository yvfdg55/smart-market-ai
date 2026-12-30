#!/usr/bin/env bash
# Pull or save the compose base images for offline installation.
# Usage: scripts/prefetch_images.sh [pull|save <tar-file>]
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
IMAGES_FILE="$HERE/infra/compose/images.txt"
MODE="${1:-pull}"
if [[ "$MODE" == "pull" ]]; then
  grep -Ev '^\s*(#|$)' "$IMAGES_FILE" | while read -r image; do
    echo "Pulling $image"
    docker pull "$image"
  done
elif [[ "$MODE" == "save" ]]; then
  TARGET="${2:?usage: scripts/prefetch_images.sh save <tar-file>}"
  grep -Ev '^\s*(#|$)' "$IMAGES_FILE" | xargs docker save -o "$TARGET"
  echo "Saved images to $TARGET"
else
  echo "usage: $0 [pull|save <tar-file>]" >&2
  exit 1
fi

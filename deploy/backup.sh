#!/usr/bin/env bash
set -euo pipefail
DB=/var/lib/rw-ranked/ranked.sqlite3
OUT_DIR=/var/backups/rw-ranked
mkdir -p "$OUT_DIR"
if [[ -f "$DB" ]]; then
  sqlite3 "$DB" ".backup '$OUT_DIR/ranked-$(date +%F-%H%M%S).sqlite3'"
  find "$OUT_DIR" -name 'ranked-*.sqlite3' -type f -mtime +14 -delete
fi

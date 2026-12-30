#!/usr/bin/env bash
set -euo pipefail

# Enkel backup av PostgreSQL + WebP-bilder till ./data/backups/
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKUP_DIR="$PROJECT_DIR/data/backups"
STAMP="$(date +%Y%m%d_%H%M%S)"

mkdir -p "$BACKUP_DIR"

if [[ -f "$PROJECT_DIR/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$PROJECT_DIR/.env"
  set +a
fi

# Konvertera postgresql+asyncpg:// -> postgresql:// för pg_dump
PG_URL="${DATABASE_URL/+asyncpg/}"

pg_dump -Fc "$PG_URL" -f "$BACKUP_DIR/efterklok_${STAMP}.dump"
tar -czf "$BACKUP_DIR/images_${STAMP}.tar.gz" -C "$PROJECT_DIR/data" images

# Behåll de 14 senaste backuperna
ls -tp "$BACKUP_DIR"/efterklok_*.dump 2>/dev/null | tail -n +15 | xargs -r rm --
ls -tp "$BACKUP_DIR"/images_*.tar.gz 2>/dev/null | tail -n +15 | xargs -r rm --

echo "Backup klar i $BACKUP_DIR ($STAMP)"

#!/bin/sh
# Save the database to a file: infra/ops/backup.sh [file]
# Uses DATABASE_URL's server through pg_dump inside the compose database container.
# The dump holds customer data. PSA_DATA_KEY is not in it: keep that key somewhere else, because
# without it encrypted messages can't be read after a restore.
set -eu
cd "$(dirname "$0")/../.."
file=${1:-backups/psa-$(date -u +%Y%m%dT%H%M%SZ).dump}
mkdir -p "$(dirname "$file")"
umask 077
docker compose -f infra/docker-compose.yml exec -T db pg_dump -U psa -Fc "${PSA_DB:-psa}" > "$file.partial"
mv "$file.partial" "$file"
echo "Saved $file"

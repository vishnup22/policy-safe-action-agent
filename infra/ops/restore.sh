#!/bin/sh
# Restore a backup into a NEW database: infra/ops/restore.sh <file> <new database>
# It refuses to touch a database that exists. Point DATABASE_URL at the new one when satisfied.
set -eu
cd "$(dirname "$0")/../.."
[ $# -eq 2 ] || { echo "usage: $0 <file> <new database>" >&2; exit 2; }
db() { docker compose -f infra/docker-compose.yml exec -T db "$@"; }
# Roles belong to the server, not the database, so a new server needs this one first.
db psql -qU psa -d postgres -c "DO \$\$ BEGIN CREATE ROLE psa_app NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END \$\$"
db createdb -U psa "$2"
db pg_restore -U psa -d "$2" --exit-on-error < "$1"
echo "Restored into $2"

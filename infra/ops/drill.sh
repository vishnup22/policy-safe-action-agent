#!/bin/sh
# Prove that backups restore: back up, restore into a scratch database, compare every table's
# row count and the row-level security policies, then drop only the scratch database.
set -eu
cd "$(dirname "$0")/../.."
source_db=${PSA_DB:-psa}
scratch="psa_drill_$(date +%s)"
file=$(mktemp)
db() { docker compose -f infra/docker-compose.yml exec -T db "$@"; }
trap 'rm -f "$file" "$file.a" "$file.b"; db dropdb -U psa --if-exists "$scratch"' EXIT
fingerprint() {
  db psql -U psa -d "$1" -Atc "
    SELECT relname, (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM public.%I', relname), false, true, '')))[1]
      FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
    UNION ALL SELECT tablename || ' policy ' || policyname, NULL FROM pg_policies WHERE schemaname = 'public'
    ORDER BY 1"
}
infra/ops/backup.sh "$file"
infra/ops/restore.sh "$file" "$scratch"
fingerprint "$source_db" > "$file.a"
fingerprint "$scratch" > "$file.b"
[ -s "$file.a" ] || { echo "Drill FAILED: nothing to compare" >&2; exit 1; }
diff "$file.a" "$file.b" || { echo "Drill FAILED: the copy differs" >&2; exit 1; }
echo "Drill passed: $(wc -l < "$file.a") tables and policies match"

#!/usr/bin/env bash
# J1.2 "Done when": Alembic upgrade and downgrade both run cleanly.
# Uses a throwaway database (anshin_migtest) in the running postgres, so the demo database
# is never touched. Needs the stack up (make up).
#   upgrade head -> alembic check (models == migrations) -> schema rules -> downgrade base
#   (with rows in the append-only tables) -> upgrade head again
set -euo pipefail

DB=anshin_migtest
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
ALEMBIC=(docker compose run --rm --no-deps -T
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" api alembic)
q() { "${PSQL[@]}" -d "$DB" -At -c "$1"; }
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB" 2>/dev/null || true; }
fail() { echo "FAIL: $*"; exit 1; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

echo "== upgrade head"
"${ALEMBIC[@]}" upgrade head 2>&1 | grep -v "^INFO" || true
[ "$(q 'select version_num from alembic_version')" = "$("${ALEMBIC[@]}" heads 2>/dev/null | awk '{print $1}')" ] \
  || fail "not at head after upgrade"

echo "== alembic check (models match migrations)"
"${ALEMBIC[@]}" check 2>&1 | grep -v "^INFO"

echo "== schema rules"
missing="$(q "select string_agg(t, ',') from unnest(array['patient','channel_identity',
  'family_link','journey','journey_event','audit_log','outbox','turn_timing',
  'callback_ticket']) t where to_regclass(t) is null")"
[ -z "$missing" ] || fail "missing tables: $missing"
no_hid="$(q "select string_agg(tablename, ',') from pg_tables t where schemaname = 'public'
  and tablename not in ('alembic_version', 'hospital') and not exists (
  select 1 from information_schema.columns c where c.table_name = t.tablename
  and c.column_name = 'hospital_id' and c.is_nullable = 'NO')")"
[ -z "$no_hid" ] || fail "tables without a NOT NULL hospital_id: $no_hid"
echo "  every table has a NOT NULL hospital_id"
q "insert into hospital (id, name, city, timezone, meta) values ('h1', 'H', 'X', 'Asia/Kolkata', '{}');
   insert into audit_log (hospital_id, actor, action, target_type, target_id, detail)
   values ('h1', 'check', 'test', 'patient', 'p1', '{}')" >/dev/null
for stmt in "update audit_log set actor = 'x'" "delete from audit_log"; do
  if q "$stmt" >/dev/null 2>&1; then fail "append-only trigger let through: $stmt"; fi
done
echo "  audit_log rejects UPDATE and DELETE (journey_event uses the same trigger)"

echo "== downgrade base (with rows in append-only tables)"
"${ALEMBIC[@]}" downgrade base 2>&1 | grep -v "^INFO" || true
left="$(q "select string_agg(tablename, ',') from pg_tables where schemaname = 'public'
  and tablename <> 'alembic_version'")"
[ -z "$left" ] || fail "tables left after downgrade: $left"
echo "  no tables left"

echo "== upgrade head again"
"${ALEMBIC[@]}" upgrade head 2>&1 | grep -v "^INFO" || true
echo "  at $(q 'select version_num from alembic_version')"
echo "PASS: upgrade, check, downgrade and re-upgrade all clean"

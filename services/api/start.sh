#!/bin/sh
# Migrate, encrypt what is still plain (needs PII_KEY), seed (idempotent), serve. Never needs a secret.
set -e
echo "[api] running migrations"
i=0
until alembic upgrade head; do
  i=$((i+1)); [ "$i" -ge 10 ] && { echo "[api] migrations failed"; exit 1; }
  echo "[api] migration attempt $i failed, retrying in 2s"; sleep 2
done
python -m app.db.protect || echo "[api] could not encrypt older rows (continuing; see the error above)"
python -m app.db.seed || echo "[api] seed failed (continuing so the API still starts)"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers

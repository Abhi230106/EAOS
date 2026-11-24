#!/bin/sh
# Apply database migrations, then serve the API. Fails fast (non-zero exit) if migrations fail.
set -eu
echo "eaos: applying database migrations"
python -m alembic upgrade head
echo "eaos: starting API on 0.0.0.0:8000"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'

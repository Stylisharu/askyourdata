#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f .env ]]; then echo "Missing .env - create it with your LLM settings first."; exit 1; fi
set -a; source .env; set +a
if [[ "${LLM_PROVIDER:-}" == "anthropic" && "${ANTHROPIC_API_KEY:-}" == "paste-your-key-here" ]]; then
  echo "Open .env and replace paste-your-key-here with your Anthropic API key."; exit 1
fi
source .venv/bin/activate

DB_HOST="${DB_HOST:-localhost}"; DB_PORT="${DB_PORT:-5432}"
db_up() { python - "$DB_HOST" "$DB_PORT" <<'PY'
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=1).close()
except OSError:
    sys.exit(1)
PY
}

if ! db_up; then
  echo "PostgreSQL isn't running on $DB_HOST:$DB_PORT. Starting it..."
  started=""
  if command -v brew >/dev/null 2>&1; then
    formula="${PG_FORMULA:-$(brew list --formula 2>/dev/null | grep -E '^postgresql(@[0-9]+)?$' | sort -V | tail -1 || true)}"
    if [[ -n "$formula" ]]; then brew services start "$formula" >/dev/null && started="$formula (Homebrew)"; fi
  fi
  if [[ -z "$started" && -d "/Applications/Postgres.app" ]]; then open -a Postgres && started="Postgres.app"; fi
  if [[ -z "$started" ]]; then
    echo "Couldn't find PostgreSQL to start. Start it the way you installed it, then run ./run_local.sh again."; exit 1
  fi
  for _ in $(seq 1 20); do db_up && break; sleep 0.5; done
  if ! db_up; then
    echo "Started $started but it isn't accepting connections yet."
    echo "Run ./db/find_local_db.sh to find the version that has your data, then ./run_local.sh again."; exit 1
  fi
  echo "PostgreSQL is running ($started)."
fi

cd backend
exec python local_server.py --port "${PORT:-8000}"

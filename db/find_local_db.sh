#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "Missing .env"; exit 1; }
set -a; source .env; set +a
source .venv/bin/activate
PORT="${DB_PORT:-5432}"; HOST="${DB_HOST:-localhost}"
LOGDIR="$(brew --prefix)/var/log"

port_open() { python -c "import socket,sys; socket.create_connection(('$HOST', $PORT), timeout=1).close()" 2>/dev/null; }
has_db() { python - <<'PY'
import os, sys, psycopg
try:
    with psycopg.connect(host=os.environ.get("DB_HOST", "localhost"), port=int(os.environ.get("DB_PORT", 5432)),
                         dbname=os.environ.get("DB_NAME", "askyourdata"), user=os.environ.get("DB_USER", "app_readonly"),
                         password=os.environ.get("DB_PASSWORD"), connect_timeout=3) as c:
        n = c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    print(f"   askyourdata is here: {n:,} orders")
except Exception as e:
    print("   not here:", str(e).strip().splitlines()[-1][:160]); sys.exit(1)
PY
}

versions="$(brew list --formula | grep -E '^postgresql(@[0-9]+)?$' | sort -V -r)"
[[ -n "$versions" ]] || { echo "No Homebrew PostgreSQL installed."; exit 1; }

echo "Stopping every PostgreSQL version so they don't fight over port $PORT..."
for v in $versions; do brew services stop "$v" >/dev/null 2>&1; done
for _ in $(seq 1 20); do port_open || break; sleep 0.5; done
if port_open; then
  echo "Something else is still using port $PORT. See what with:  lsof -nP -iTCP:$PORT -sTCP:LISTEN"; exit 1
fi

for v in $versions; do
  echo "Trying $v..."
  brew services start "$v" >/dev/null 2>&1
  for _ in $(seq 1 30); do port_open && break; sleep 0.5; done
  if ! port_open; then
    echo "   $v didn't start. Last lines of its log:"
    tail -n 5 "$LOGDIR/$v.log" 2>/dev/null | sed 's/^/     /'
    brew services stop "$v" >/dev/null 2>&1; continue
  fi
  if has_db; then
    if grep -q '^PG_FORMULA=' .env; then sed -i '' "s/^PG_FORMULA=.*/PG_FORMULA=$v/" .env; else printf '\n# PostgreSQL version that holds the database (used by run_local.sh)\nPG_FORMULA=%s\n' "$v" >> .env; fi
    echo "Done: $v is running and holds your data. Now run ./run_local.sh"
    exit 0
  fi
  brew services stop "$v" >/dev/null 2>&1
  for _ in $(seq 1 20); do port_open || break; sleep 0.5; done
done

echo
echo "None of the installed versions has the askyourdata database with its users."
echo "Create it on the newest one ($(echo "$versions" | head -1)) with:"
echo "  brew services start $(echo "$versions" | head -1)"
echo "  export ADMIN_DSN=\"postgresql://$(whoami)@localhost:5432/postgres\""
echo "  export APP_OWNER_PASSWORD=owner_dev_pw APP_READONLY_PASSWORD=readonly_dev_pw APP_UPLOADER_PASSWORD=uploader_dev_pw"
echo "  python db/setup_db.py --data-dir ~/Downloads/'archive ' --create-db"
exit 1

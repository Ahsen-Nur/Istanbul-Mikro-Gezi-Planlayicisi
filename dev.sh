#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    echo "Docker Desktop'ı aç, Docker motorunun başlamasını bekle ve tekrar dene." >&2
    exit 1
fi

if [[ ! -f .env ]]; then
    cp .env.example .env
fi

if [[ ! -x .venv/bin/python ]]; then
    python3.13 -m venv .venv
fi
if ! .venv/bin/python -c 'import app.main, alembic, psycopg, pydantic_settings, sqlalchemy, uvicorn' 2>/dev/null; then
    .venv/bin/python -m pip install -e ./backend
fi
if [[ ! -f frontend/node_modules/vite/bin/vite.js ]]; then
    npm --prefix frontend ci
fi

docker compose up -d --wait db
.venv/bin/python -m alembic -c backend/alembic.ini upgrade head

cleanup() {
    kill "${backend_pid:-}" "${frontend_pid:-}" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

.venv/bin/python -m uvicorn app.main:app --app-dir backend \
    --reload --reload-dir backend/app --host 127.0.0.1 --port 8000 &
backend_pid=$!

(
    cd frontend
    exec node node_modules/vite/bin/vite.js
) &
frontend_pid=$!

echo "Arayüz http://127.0.0.1:5173 | API sağlık kontrolü http://127.0.0.1:8000/health"
echo "Backend ve frontend'i durdurmak için Ctrl+C."

while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
    sleep 1
done

echo "Geliştirme sunucularından biri kapandı. Ayrıntılar için yukarıdaki loglara bak." >&2
exit 1

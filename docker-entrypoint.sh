#!/bin/sh
# Entrypoint for the api and web containers.
# Applies pending Alembic migrations, then execs whatever CMD was given.
# `web` sets RUN_MIGRATIONS=false: it is a static server and must not migrate.
set -e

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] applying database migrations..."
    alembic upgrade head
    echo "[entrypoint] migrations up to date."
else
    echo "[entrypoint] RUN_MIGRATIONS=false - skipping alembic."
fi

exec "$@"

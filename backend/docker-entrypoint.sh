#!/bin/sh
set -e

# Only the web service sets RUN_MIGRATIONS=1 (see deploy/docker-compose.yml),
# so migrations/static run exactly once per deploy instead of racing workers.
if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py collectstatic --noinput
fi

exec "$@"

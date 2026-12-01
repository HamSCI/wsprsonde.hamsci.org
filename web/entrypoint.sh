#!/bin/sh
# Runs on every container start: migrate (contract rule 7), load the station list, serve.
set -e
cd /app/web
flask db upgrade
flask load-units
exec gunicorn "wsprsonde_web:create_app()" --bind 0.0.0.0:8000 --workers 2 --access-logfile -

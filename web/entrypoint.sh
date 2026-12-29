#!/bin/sh
# Runs on every container start: migrate (contract rule 7), load the station list, serve.
set -e
cd /app/web
python manage.py migrate --noinput
python manage.py load_units
exec gunicorn wsprsonde_web.wsgi --bind 0.0.0.0:8000 --workers 2 --access-logfile -

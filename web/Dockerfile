# SPIKE (Django). Build context is the repository root, so the prototype package in src/ and the
# station list in data/ can be copied in and reused unchanged.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src:/app/web

WORKDIR /app
COPY web/requirements.txt web/requirements.txt
RUN pip install --no-cache-dir -r web/requirements.txt

# The prototype is put on PYTHONPATH rather than installed, so stations.DEFAULT_STATIONS_CSV
# (two directories above the package) resolves to /app/data/wsprsonde_stations.csv.
COPY src ./src
COPY data/wsprsonde_stations.csv data/wsprsonde_channels.csv data/
COPY web ./web

RUN SECRET_KEY=build-only python web/manage.py collectstatic --noinput \
    && useradd --system --create-home app
USER app

EXPOSE 8000
ENTRYPOINT ["sh", "web/entrypoint.sh"]

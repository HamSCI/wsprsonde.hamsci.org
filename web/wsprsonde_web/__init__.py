"""Flask spike. Everything that differs between servers comes from the environment (deployment
contract rule 4); the defaults are for local development.

Every unit in data/wsprsonde_stations.csv is published on the map, in the tables and on its own
station page, whatever its ``ok_to_list_public`` value: Dr. Frissell decided on 2026-12-01 that
all units in the station list may be public (see SPIKE.md). The CSV's ``notes`` column, which
holds names, is still never loaded.
"""
import os
from urllib.parse import urlparse

from flask import Flask, abort, render_template
from flask_migrate import Migrate
from sqlalchemy import URL, text
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import Unit, db

migrate = Migrate()


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]
    app.config["SQLALCHEMY_DATABASE_URI"] = URL.create(
        "postgresql+psycopg",
        host=os.environ.get("DATABASE_HOST", "db"),
        database=os.environ.get("DATABASE_NAME", "wsprsonde"),
        username=os.environ.get("DATABASE_USER", "wsprsonde"),
        password=os.environ.get("DATABASE_PASSWORD", "dev"),
    )
    # The allowed host is derived from SITE_URL, which each server's env file already sets, so no
    # host name is written into this public repository. (Same rule as the Django spike.)
    site_url = os.environ.get("SITE_URL", "http://localhost:8000")
    app.config["TRUSTED_HOSTS"] = [urlparse(site_url).hostname, "localhost", "127.0.0.1"]
    # The servers terminate TLS in nginx in front of the container.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)

    db.init_app(app)
    migrate.init_app(app, db)

    def all_units():
        return db.session.scalars(db.select(Unit).order_by(Unit.call, Unit.station_id)).all()

    @app.get("/")
    def network_map():
        """R7.1: the map, one cell per site, with the units at it."""
        units = all_units()
        sites = {}
        for u in units:
            if u.cell is None:
                continue
            site = sites.setdefault(u.grid, {"grid": u.grid, "label": u.site_label,
                                             **u.cell, "units": []})
            site["units"].append({"call": u.call, "station_id": u.station_id,
                                  "status": u.record_status})
        unmapped = sum(u.cell is None for u in units)
        return render_template("map.html", units=units, sites=list(sites.values()),
                               unmapped=unmapped)

    @app.get("/station/<station_id>")
    def station(station_id):
        """R7.2: one page per unit, linkable from the PSWS instrument pages."""
        unit = db.session.scalar(db.select(Unit).filter_by(station_id=station_id))
        if unit is None:
            abort(404)
        return render_template("station.html", unit=unit)

    @app.get("/assignments")
    def assignments():
        """R7.3: the public frequency-assignment table, lowest offset first."""
        def offset_key(u):
            # Offsets are stored as text from the CSV; sort numerically, units with none last.
            return (0, int(u.offset_assigned_hz)) if u.offset_assigned_hz.isdigit() else (1, 0)

        return render_template("assignments.html", units=sorted(all_units(), key=offset_key))

    @app.get("/healthz")
    def healthz():
        """200 when the application is up and PostgreSQL answers (contract rule 3)."""
        try:
            db.session.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 -- any database failure means "not healthy"
            db.session.rollback()
            return "database unreachable\n", 503, {"Content-Type": "text/plain"}
        return "ok\n", 200, {"Content-Type": "text/plain"}

    from .cli import load_units
    app.cli.add_command(load_units)
    return app

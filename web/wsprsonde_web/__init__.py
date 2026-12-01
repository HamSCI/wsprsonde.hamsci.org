"""Flask spike. Everything that differs between servers comes from the environment (deployment
contract rule 4); the defaults are for local development.

Publication consent (R1.6): only units whose consent is "yes" appear on the map, have a station
page, or (by default) appear in the tables at all, as R5.5 reads ("the consented subset").

``LIST_UNCONSENTED_UNITS=1`` additionally lists every unit in the tables by callsign, mode,
offset and status, with site, region and locator withheld. That is off unless set, pending
Dr. Frissell's decision (2026-12-01), so a server that doesn't set it publishes only the
consented subset.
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

    list_unconsented = os.environ.get("LIST_UNCONSENTED_UNITS", "0") == "1"

    db.init_app(app)
    migrate.init_app(app, db)

    def listed_units():
        """Units for the tables, and how many units are withheld from the map."""
        units = db.session.scalars(db.select(Unit).order_by(Unit.call, Unit.station_id)).all()
        withheld = sum(not u.is_public for u in units)
        if not list_unconsented:
            units = [u for u in units if u.is_public]
        return units, withheld

    @app.context_processor
    def listing_mode():
        return {"list_unconsented": list_unconsented}

    @app.get("/")
    def network_map():
        """R7.1: the map (consented units only), one cell per site, with the units at it."""
        units, withheld = listed_units()
        sites = {}
        for u in units:
            if not u.is_public or u.cell is None:
                continue
            site = sites.setdefault(u.grid, {"grid": u.grid, "label": u.site_label,
                                             **u.cell, "units": []})
            site["units"].append({"call": u.call, "station_id": u.station_id,
                                  "status": u.record_status})
        return render_template("map.html", units=units, sites=list(sites.values()),
                               withheld=withheld)

    @app.get("/station/<station_id>")
    def station(station_id):
        """R7.2: one page per unit, linkable from the PSWS instrument pages."""
        unit = db.session.scalar(db.select(Unit).filter_by(station_id=station_id))
        if unit is None or not unit.is_public:
            abort(404)  # same answer for "no such unit" and "not consented": reveals nothing
        return render_template("station.html", unit=unit)

    @app.get("/assignments")
    def assignments():
        """R7.3: the public frequency-assignment table, lowest offset first."""
        def offset_key(u):
            # Offsets are stored as text from the CSV; sort numerically, units with none last.
            return (0, int(u.offset_assigned_hz)) if u.offset_assigned_hz.isdigit() else (1, 0)

        units, withheld = listed_units()
        return render_template("assignments.html", units=sorted(units, key=offset_key),
                               withheld=withheld)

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

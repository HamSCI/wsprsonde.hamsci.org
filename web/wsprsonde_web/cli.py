import click

from wsprsonde import stations

from .models import Unit, db

# Columns copied from the CSV. ``notes`` is left out on purpose: it holds operator names.
FIELDS = ("call", "site_label", "region", "country", "grid", "hardware", "gpsdo", "antenna",
          "mode", "offset_assigned_hz", "date_in_service", "record_status", "ok_to_list_public")


@click.command("load-units")
def load_units():
    """Load data/wsprsonde_stations.csv into the database, using the prototype's loader."""
    # stations.load() validates the CSV (duplicate IDs, statuses, locators) and raises on the
    # first error, so a bad list stops the container instead of loading half of it.
    rows = stations.load()
    existing = {u.station_id: u for u in db.session.scalars(db.select(Unit))}
    for s in rows:
        unit = existing.pop(s.station_id, None) or Unit(station_id=s.station_id)
        for f in FIELDS:
            setattr(unit, f, getattr(s, f))
        db.session.add(unit)
    for unit in existing.values():
        db.session.delete(unit)
    db.session.commit()
    click.echo(f"loaded {len(rows)} units, removed {len(existing)}")

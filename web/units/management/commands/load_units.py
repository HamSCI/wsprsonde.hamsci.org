from django.core.management.base import BaseCommand
from django.db import transaction

from units.models import Unit
from wsprsonde import stations

# Columns copied from the CSV. ``notes`` is left out on purpose: it holds operator names.
FIELDS = ("call", "site_label", "region", "country", "grid", "hardware", "gpsdo", "antenna",
          "mode", "offset_assigned_hz", "date_in_service", "record_status", "ok_to_list_public")


class Command(BaseCommand):
    help = "Load data/wsprsonde_stations.csv into the database, using the prototype's loader."

    @transaction.atomic
    def handle(self, *args, **options):
        # stations.load() validates the CSV (duplicate IDs, statuses, locators) and raises on
        # the first error, so a bad list stops the container instead of loading half of it.
        rows = stations.load()
        for s in rows:
            Unit.objects.update_or_create(
                station_id=s.station_id, defaults={f: getattr(s, f) for f in FIELDS}
            )
        removed, _ = Unit.objects.exclude(station_id__in=[s.station_id for s in rows]).delete()
        self.stdout.write(f"loaded {len(rows)} units, removed {removed}")

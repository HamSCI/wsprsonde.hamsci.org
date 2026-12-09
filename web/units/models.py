from django.db import models

from wsprsonde import maidenhead

#: Height and width in degrees of a Maidenhead cell, by locator length.
CELL_SIZE_DEG = {2: (10.0, 20.0), 4: (1.0, 2.0), 6: (1 / 24, 1 / 12), 8: (1 / 240, 1 / 120)}


class Unit(models.Model):
    """One row of data/wsprsonde_stations.csv, flattened.

    Deliberately not the M1 registry design (no validity intervals, keyed on the CSV's
    station_id): the spike only has to show how the framework handles a model, a migration and a
    load, not settle the schema. The CSV's ``notes`` column is never loaded: it holds names.
    """

    station_id = models.CharField(max_length=64, unique=True)
    call = models.CharField(max_length=16)
    site_label = models.CharField(max_length=128, blank=True)
    region = models.CharField(max_length=128, blank=True)
    country = models.CharField(max_length=64, blank=True)
    grid = models.CharField(max_length=10, blank=True)
    hardware = models.CharField(max_length=64, blank=True)
    gpsdo = models.CharField(max_length=64, blank=True, default="")
    antenna = models.CharField(max_length=128, blank=True, default="")
    mode = models.CharField(max_length=32, blank=True)
    offset_assigned_hz = models.CharField(max_length=16, blank=True, default="")
    date_in_service = models.CharField(max_length=32, blank=True, default="")
    record_status = models.CharField(max_length=32)
    ok_to_list_public = models.CharField(max_length=64)

    class Meta:
        ordering = ["call", "station_id"]

    def __str__(self):
        return f"{self.call} ({self.station_id})"

    @property
    def cell(self):
        """The locator's cell as ``{"centre": [lat, lon], "bounds": [[s, w], [n, e]]}``, or None.

        The map draws the whole cell, not a point, so a 4-character locator reads as the
        ~100 km box it is (R1.5: precision must be displayed).
        """
        if not self.grid:
            return None
        lat, lon = maidenhead.to_latlon(self.grid)
        height, width = CELL_SIZE_DEG[len(self.grid)]
        return {
            "centre": [lat, lon],
            "bounds": [[lat - height / 2, lon - width / 2], [lat + height / 2, lon + width / 2]],
        }

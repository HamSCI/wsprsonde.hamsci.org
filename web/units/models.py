from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from wsprsonde import channels as CH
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

    # The unit's own GPS position, which WS-8 firmware will append to its CSV status string in
    # decimal degrees (WB6CXC). At 4 or more decimals this identifies a house, so it is
    # curator-only: entered in the admin, never loaded from or written to the public CSV, and
    # never shown on a public page or in the feed, which keep using ``grid``.
    exact_lat = models.DecimalField(
        "exact latitude", max_digits=8, decimal_places=6, null=True, blank=True,
        help_text="Curator only, never published. Decimal degrees, north positive.")
    exact_lon = models.DecimalField(
        "exact longitude", max_digits=9, decimal_places=6, null=True, blank=True,
        help_text="Curator only, never published. Decimal degrees, east positive.")

    class Meta:
        ordering = ["call", "station_id"]

    def __str__(self):
        return f"{self.call} ({self.station_id})"

    @property
    def has_exact_position(self):
        return self.exact_lat is not None and self.exact_lon is not None

    @property
    def exact_locator(self):
        """The 6-character locator the exact position falls in, or None."""
        if not self.has_exact_position:
            return None
        return maidenhead.from_latlon(float(self.exact_lat), float(self.exact_lon), 6)

    @property
    def exact_agrees_with_grid(self):
        """Whether the exact position lies inside the registry's locator, or None if unknown.

        Compared at the registry locator's own precision, so a 4-character ``FN21`` agrees with
        any point in FN21. A disagreement is the KH2R case of R1.5: the locator on record is
        not where the unit is.
        """
        if not self.has_exact_position or not maidenhead.is_valid(self.grid):
            return None
        precision = maidenhead.precision_of(self.grid)
        here = maidenhead.from_latlon(float(self.exact_lat), float(self.exact_lon), precision)
        return here.upper() == maidenhead.normalise(self.grid).upper()

    def clean(self):
        """Both coordinates or neither, each within range."""
        if (self.exact_lat is None) != (self.exact_lon is None):
            raise ValidationError("Give both the exact latitude and longitude, or neither.")
        if self.exact_lat is not None and not -90 <= self.exact_lat <= 90:
            raise ValidationError({"exact_lat": "Latitude must be between -90 and 90."})
        if self.exact_lon is not None and not -180 <= self.exact_lon <= 180:
            raise ValidationError({"exact_lon": "Longitude must be between -180 and 180."})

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


class Channel(models.Model):
    """One unit's transmit channel on one band: a row of data/wsprsonde_channels.csv.

    Keeps the nominal offset (coordination: what keeps units apart) apart from the exact
    programmed transmit frequency (Doppler: what the unit actually sends, to 1 mHz). A unit's
    bands are whatever rows it has, so 160 m and 6 m are as valid as 80-10 m. Validity intervals
    are left to the M1 registry design, as on :class:`Unit`.
    """

    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name="channels")
    band_mhz = models.PositiveSmallIntegerField(
        choices=[(b, f"{m} m") for b, m in CH.BAND_METRES.items()],
        help_text="The band, as integer MHz (the WsprDaemon convention).")
    enabled = models.BooleanField(default=True)
    tx_frequency_hz = models.DecimalField(
        max_digits=11, decimal_places=3,
        help_text="The exact programmed transmit frequency, in Hz to 1 mHz.")
    nominal_offset_hz = models.DecimalField(
        max_digits=6, decimal_places=3, null=True, blank=True,
        help_text="Only when this band differs from the unit's assigned offset.")
    sources = models.CharField(max_length=256, blank=True)

    class Meta:
        ordering = ["unit", "band_mhz"]
        constraints = [models.UniqueConstraint(fields=["unit", "band_mhz"],
                                               name="one_channel_per_band")]

    def __str__(self):
        return f"{self.unit.call} {self.band_name}"

    @property
    def band_name(self):
        return f"{CH.BAND_METRES[self.band_mhz]} m"

    @property
    def tx_frequency_display(self):
        """``14,097,109.919``: the frequency grouped so the hertz can be read."""
        return f"{self.tx_frequency_hz:,.3f}"

    @property
    def offset_hz(self):
        """The transmit frequency as Hz above the band's window."""
        return self.tx_frequency_hz - CH.BAND_BASE_HZ[self.band_mhz]

    @property
    def nominal_hz(self):
        """This band's nominal offset: its override, else the unit's assignment, else None."""
        if self.nominal_offset_hz is not None:
            return self.nominal_offset_hz
        try:
            return Decimal(self.unit.offset_assigned_hz)
        except ArithmeticError:
            return None

    @property
    def deviation_mhz(self):
        """Transmit frequency minus nominal, in mHz: how close the synthesizer got."""
        nominal = self.nominal_hz
        return None if nominal is None else int((self.offset_hz - nominal) * 1000)

    def clean(self):
        """The same checks as the CSV loader, for edits made in the admin."""
        if self.band_mhz not in CH.BAND_BASE_HZ or self.tx_frequency_hz is None:
            return
        if not -CH.EDGE_HZ < self.offset_hz < CH.WINDOW_HZ + CH.EDGE_HZ:
            raise ValidationError({"tx_frequency_hz": f"Outside the {self.band_name} WSPR window."})
        others = Channel.objects.filter(unit_id=self.unit_id).exclude(pk=self.pk)
        if others.count() >= CH.MAX_CHANNELS:
            raise ValidationError(f"A WS-8 has {CH.MAX_CHANNELS} channels; this unit has them all.")

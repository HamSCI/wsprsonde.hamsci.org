"""Each unit's transmit channels: which bands it transmits on, and on exactly what frequency.

A WS-8 has eight channels, one band each. ``data/wsprsonde_channels.csv`` lists them, one row per
unit and band, and keeps two numbers apart that the station list cannot:

* the **nominal offset**, the unit's assigned offset (``offset_assigned_hz`` in the station list)
  unless a band overrides it. Frequency coordination works with this: it is what keeps two units
  apart (R2.2, R2.3).
* the **transmit frequency**, the exact frequency the unit is programmed to on that band, in Hz to
  1 mHz. The synthesizer gets as close to the nominal offset as it can, but rarely exactly, and
  by a different amount on every band. A Doppler measurement needs this number, not the nominal
  one (R2.1).

A unit's bands are not assumed. HamSCI-distributed WS-8s, with the 9-band combiner and the 8010
half-wave antenna, use :data:`STANDARD_BANDS`, but a unit may use 160 m or 6 m instead, and a band
the antenna cannot use may be switched off (``enabled`` is ``no``). Bands with no row are not
known, not off.

The list is the M2 importers' output reviewed by hand (``wsprsonde-import-report
--channels-out``), so a row says which sources state it.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import stations as ST
from .wsprdaemon import BAND_BASE_HZ, BAND_METRES

#: Default location of the channel list, beside the station list.
DEFAULT_CHANNELS_CSV = ST.DEFAULT_STATIONS_CSV.parent / "wsprsonde_channels.csv"

#: The list's columns, in order.
COLUMNS = ("station_id", "band_mhz", "enabled", "tx_frequency_hz", "nominal_offset_hz", "sources")

#: A WS-8 has eight transmit channels.
MAX_CHANNELS = 8

#: The band plan of the WS-8s HamSCI distributes (9-band combiner, 8010 half-wave antenna):
#: 80, 40, 30, 20, 17, 15, 12 and 10 m, as keys of :data:`wsprdaemon.BAND_BASE_HZ`.
STANDARD_BANDS = (3, 7, 10, 14, 18, 21, 24, 28)

#: Width of a band's WSPR window, in Hz. A frequency up to :data:`EDGE_HZ` outside it still
#: counts: a synthesizer rounds, and a unit at 0 Hz can sit a fraction of a hertz below.
WINDOW_HZ = 200
EDGE_HZ = Decimal("0.5")


@dataclass(frozen=True)
class Channel:
    """One unit's transmit channel on one band."""

    station_id: str
    band_mhz: int
    enabled: bool
    tx_frequency_hz: Decimal
    nominal_offset_hz: Decimal | None  #: ``None``: the unit's assigned offset
    sources: str

    @property
    def band_name(self) -> str:
        """``"40 m"``."""
        return f"{BAND_METRES[self.band_mhz]} m"

    @property
    def offset_hz(self) -> Decimal:
        """The transmit frequency as an offset above the band's window, in Hz to 1 mHz.

        >>> Channel("X", 7, True, Decimal("7040109.951"), None, "").offset_hz
        Decimal('109.951')
        """
        return self.tx_frequency_hz - BAND_BASE_HZ[self.band_mhz]


def band_plan(bands: list[int]) -> str:
    """How a unit's recorded bands compare with :data:`STANDARD_BANDS`, in words.

    A standard band with no row is reported as having no frequency on record, not as switched
    off: the sources may simply not agree on it yet.

    >>> band_plan([3, 7, 10, 14, 18, 21, 24, 28])
    'standard 80-10 m plan'
    >>> band_plan([1, 3, 7, 10, 14, 18, 21, 24, 50])
    'outside the standard plan: 160 m, 6 m; no frequency on record: 10 m'
    """
    extra = [b for b in sorted(bands) if b not in STANDARD_BANDS]
    unrecorded = [b for b in STANDARD_BANDS if b not in bands]
    if not extra and not unrecorded:
        return "standard 80-10 m plan"
    parts = []
    if extra:
        parts.append("outside the standard plan: " + ", ".join(f"{BAND_METRES[b]} m"
                                                               for b in extra))
    if unrecorded:
        parts.append("no frequency on record: " + ", ".join(f"{BAND_METRES[b]} m"
                                                            for b in unrecorded))
    return "; ".join(parts)


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def load(path: Path | str | None = None,
         stations_path: Path | str | None = None) -> list[Channel]:
    """Read and check the channel list.

    Parameters
    ----------
    path : pathlib.Path or str, optional
        Defaults to :data:`DEFAULT_CHANNELS_CSV`. A missing file is an empty list.
    stations_path : pathlib.Path or str, optional
        The station list the ``station_id`` values must come from; defaults to
        :data:`stations.DEFAULT_STATIONS_CSV`.

    Raises
    ------
    ValueError
        Listing every problem found: unknown columns or station IDs, a band that is not a WSPR
        band, ``enabled`` other than ``yes`` or ``no``, a frequency outside its band's window or
        given to more than 1 mHz, a nominal offset outside 0 to 200 Hz, a band listed twice for
        one unit, or more than :data:`MAX_CHANNELS` bands on one unit.
    """
    path = Path(path) if path is not None else DEFAULT_CHANNELS_CSV
    if not path.exists():
        return []
    known = {s.station_id for s in ST.load(stations_path)}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns must be {','.join(COLUMNS)}")
        rows = list(reader)

    channels: list[Channel] = []
    errors: list[str] = []
    seen: set[tuple[str, int]] = set()
    per_unit: dict[str, int] = {}
    for line, row in enumerate(rows, start=2):
        row = {k: (v or "").strip() for k, v in row.items()}
        where = f"{path.name}:{line}"
        station_id = row["station_id"]
        if station_id not in known:
            errors.append(f"{where}: station_id {station_id!r} is not in the station list")
        band = int(row["band_mhz"]) if row["band_mhz"].isdigit() else None
        if band not in BAND_BASE_HZ:
            errors.append(f"{where}: band_mhz {row['band_mhz']!r} is not a WSPR band "
                          f"({', '.join(map(str, BAND_BASE_HZ))})")
            continue
        if row["enabled"] not in ("yes", "no"):
            errors.append(f"{where}: enabled must be yes or no, not {row['enabled']!r}")
        freq = _decimal(row["tx_frequency_hz"])
        if freq is None:
            errors.append(f"{where}: tx_frequency_hz {row['tx_frequency_hz']!r} is not a number")
            continue
        if freq.as_tuple().exponent < -3:
            errors.append(f"{where}: tx_frequency_hz {freq} is finer than 1 mHz")
        offset = freq - BAND_BASE_HZ[band]
        if not -EDGE_HZ < offset < WINDOW_HZ + EDGE_HZ:
            errors.append(f"{where}: {freq} Hz is outside the {BAND_METRES[band]} m WSPR window "
                          f"({BAND_BASE_HZ[band]} to {BAND_BASE_HZ[band] + WINDOW_HZ} Hz)")
        nominal = None
        if row["nominal_offset_hz"]:
            nominal = _decimal(row["nominal_offset_hz"])
            if nominal is None or not 0 <= nominal <= WINDOW_HZ:
                errors.append(f"{where}: nominal_offset_hz {row['nominal_offset_hz']!r} is not "
                              f"0 to {WINDOW_HZ} Hz")
        if (station_id, band) in seen:
            errors.append(f"{where}: {station_id} has {BAND_METRES[band]} m twice")
        seen.add((station_id, band))
        per_unit[station_id] = per_unit.get(station_id, 0) + 1
        channels.append(Channel(station_id, band, row["enabled"] == "yes", freq, nominal,
                                row["sources"]))
    for station_id, count in per_unit.items():
        if count > MAX_CHANNELS:
            errors.append(f"{path.name}: {station_id} has {count} bands; a WS-8 has "
                          f"{MAX_CHANNELS} channels")
    if errors:
        raise ValueError("\n".join(errors))
    return channels

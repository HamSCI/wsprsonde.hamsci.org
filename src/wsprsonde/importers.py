"""Importers for the existing WSPRSonde sources, and the disagreement report.

Milestone M2 of the implementation plan. Every source the network's record is
scattered across today states facts about units: this callsign transmits on
this offset, in this mode, from this locator. Each importer turns one source
into the same shape, a list of :class:`Claim`, and :func:`compare` lists where
the sources disagree. **Nothing is resolved automatically**: the output is a
list for the curator, not a merged registry (the principle :mod:`stations`
already follows for the administrative and on-air records).

Sources, lettered as in the M2 walkthrough:

``B`` -- Gwyn Griffiths' (G3ZIL) ``wsprsonde`` table
    PostgreSQL on ``wd10.wsprdaemon.org``, database ``tutorial``, readable with
    WsprDaemon's public read-only account. Gwyn's Grafana dashboard reads it,
    so this project **only ever reads it**, and reads it with one query. The
    importer does not connect to the database: it reads the table as exported
    by ``psql --csv``, which keeps this package free of runtime dependencies
    and keeps the account's password out of the repository::

        psql -h wd10.wsprdaemon.org -p 5432 -U wdread -d tutorial --csv \\
            -c "SELECT * FROM wsprsonde ORDER BY tx_call, freq;" > wsprsonde.csv

    with the password in ``PGPASSWORD``. One row per unit, band and mode, with
    a validity interval (``time_start``, ``time_end``; ``2099-01-01`` means
    open). ``freq`` is the transmit frequency in MHz at 1 mHz resolution,
    ``mode`` is WsprDaemon's encoding (:data:`wsprdaemon.MODE_BY_WD_MODE`),
    ``clock`` names the reference oscillator and ``band`` is in metres (all
    read 2026-12-08, 179 rows).

``C`` -- Paul Elliott's (WB6CXC) offset assignments
    A table of callsign, mode and offset, with the unit's programmed transmit
    frequency on each band on the line below it (Hz, to 1 uHz, the columns not
    aligned with the band header) and a free-text note beside it.
    Paul quotes the offset with 1400 Hz added (his 1450 is this package's 50;
    see :data:`wsprdaemon.BAND_BASE_HZ`) and the mode as ``WSPR`` or
    ``FST4W-120``. The importer reads tab- or comma-separated text.

``registry``
    The curated list, ``data/wsprsonde_stations.csv``, read with
    :func:`stations.load` so its validation runs.

Rules every importer here follows (M2 walkthrough, "Rules that shape the
design"):

* **Allowlist, not blocklist.** Each importer names the fields it keeps and
  never reads the rest, so a column nobody has seen yet (a name, an address)
  cannot reach the output. Paul's note column holds people's names; it is
  never read.
* **Mode by name.** Each source's own encoding is translated here; two sources'
  numbers are never compared (see :data:`wsprdaemon.MODE_BY_WD_MODE`).
* **No guessing at identity.** Sources key on callsign, and a callsign can
  cover two units or move between them. Claims carry the callsign as
  ``match_key`` and the report is by callsign; mapping a callsign to a unit
  stays the curator's job.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import stations as ST
from .wsprdaemon import BAND_BASE_HZ, MODE_BY_WD_MODE

#: Facts :func:`compare` checks. Other facts (``clock``) are carried in the
#: claims for the curator but not compared, because the sources name them in
#: different vocabularies (``GPSDO`` against ``Bodnar-mini``).
COMPARED_FACTS = ("offset_hz", "mode", "locator", "tx_frequency_hz")

#: Two offsets closer than this, in Hz, are the same offset. WSPRSonde
#: synthesizers cannot hit every frequency exactly, so a unit assigned 50 Hz
#: is programmed to 49.95 Hz on some bands (Paul's per-band table shows this),
#: but one whole hertz is a real disagreement: KH2R's assigned 36 against the
#: 35 in Gwyn's table is the open KH2R question (see :mod:`wsprdaemon`).
OFFSET_SAME_HZ = 0.5

#: Two transmit frequencies closer than this, in Hz, are the same frequency.
#: A WS-8 is programmed to a known frequency on each band, close to but not
#: exactly its nominal offset, and that exact frequency is what a Doppler
#: measurement needs. Gwyn's table records it to 1 mHz and Paul's to 1 uHz, so
#: anything beyond rounding to the millihertz is a real difference.
TX_FREQUENCY_SAME_HZ = 0.002

#: A transmit frequency belongs to a unit's channel when its offset is within
#: this many Hz of the unit's nominal offset. Wide enough for a WS-8's per-band
#: error (0.7 Hz on 6 m is the most seen) and for two sources that disagree by
#: a couple of hertz on one channel (WB6CXC's 40 m: 2.05 Hz), which must be
#: reported, not split into two channels; under half the 10 Hz spacing of the
#: offset grid, so one callsign's two channels never merge. (Units 1 Hz apart,
#: KH2R and DP0GVN, have different callsigns, and matching is per callsign.)
CHANNEL_MATCH_HZ = 4.0

#: A WS-8 has eight transmit channels, one band each.
MAX_CHANNELS = 8

#: Paul Elliott quotes offsets as the audio frequency above the dial, 1400 to
#: 1600 Hz. This package's offsets are Hz above the bottom of that window.
AUDIO_WINDOW_LOW_HZ = 1400
AUDIO_WINDOW_HIGH_HZ = 1600

#: Mode names as Paul's table writes them, to this package's names (those of
#: :data:`wsprdaemon.MODE_BY_CODE`).
MODE_BY_ASSIGNMENT_NAME: dict[str, str] = {
    "WSPR": "WSPR",
    "WSPR-2": "WSPR",
    "WSPR-15": "WSPR-15",
    "FST4W": "FST4W",
    "FST4W-120": "FST4W",
    "FST4W-300": "FST4W-300",
    "FST4W-900": "FST4W-900",
    "FST4W-1800": "FST4W-1800",
}

#: ``time_end`` on or after this year means the row is still in force: Gwyn's
#: table writes ``2099-01-01`` for "no end".
OPEN_END_YEAR = 2099

#: A callsign: an optional prefix, a digit, a suffix ending in a letter, and an
#: optional ``/`` qualifier. Loose on purpose: it only has to tell a unit's row
#: from a header, an empty offset slot or a line of frequencies.
_CALLSIGN = re.compile(r"^[A-Z0-9]{1,3}[0-9][A-Z0-9]*[A-Z](/[A-Z0-9]+)?$")


@dataclass(frozen=True)
class Claim:
    """One fact one source states about the unit or units behind a callsign."""

    source: str           #: ``B``, ``C``, ``registry``
    source_ref: str       #: where in the source: a row number, a station_id
    source_date: str      #: when the source was read or last revised
    match_key: str        #: the callsign the source identifies the unit by
    fact: str             #: ``offset_hz``, ``mode``, ``locator``, ``clock``, ``tx_frequency_hz``
    value: str            #: in this package's units and names, never a source code
    valid_from: str = ""  #: ISO date or date-time, when the source has one
    valid_to: str = ""    #: empty when open
    band: str = ""        #: integer MHz, for per-band facts; empty otherwise

    def current(self, as_of: dt.datetime) -> bool:
        """Whether the claim is in force at ``as_of`` (no interval means yes)."""
        if self.valid_from and _parse_time(self.valid_from) > as_of:
            return False
        return not (self.valid_to and _parse_time(self.valid_to) <= as_of)


def _parse_time(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.strip())


def _offset_text(offset_hz: float) -> str:
    """Offsets to 1 mHz, the resolution of Gwyn's table, without trailing zeros.

    >>> _offset_text(36.0), _offset_text(35.97561)
    ('36', '35.976')
    """
    return f"{offset_hz:.3f}".rstrip("0").rstrip(".")


def _frequency_text(freq_hz: Decimal) -> str:
    """A transmit frequency in Hz to 1 mHz, the precision R2.1 asks for.

    >>> _frequency_text(Decimal("14097049.918699")), _frequency_text(Decimal("3570015"))
    ('14097049.919', '3570015.000')
    """
    return str(freq_hz.quantize(Decimal("0.001")))


def offset_from_frequency(freq_hz: float) -> tuple[int, float] | None:
    """Band (integer MHz) and offset above the band's sub-band base.

    >>> offset_from_frequency(14_097_049.918699)
    (14, 49.919)
    >>> offset_from_frequency(24_925_999.869)
    (24, -0.131)
    >>> offset_from_frequency(9_000_000) is None
    True
    """
    band = int(freq_hz // 1_000_000)
    base = BAND_BASE_HZ.get(band)
    if base is None:
        return None
    # Within OFFSET_SAME_HZ of either edge counts as inside: a synthesizer
    # rounds: Gwyn's table has a 0 Hz unit on 12 m at 24.925999869 MHz, 0.131 Hz
    # below the window.
    offset = round(freq_hz - base, 3) + 0.0  # + 0.0 turns -0.0 into 0.0
    width = AUDIO_WINDOW_HIGH_HZ - AUDIO_WINDOW_LOW_HZ
    if not -OFFSET_SAME_HZ < offset < width + OFFSET_SAME_HZ:
        return None
    return band, offset


def _file_date(path: Path) -> str:
    return dt.date.fromtimestamp(path.stat().st_mtime).isoformat()


# --------------------------------------------------------------------------
# Source B: the wsprsonde table
# --------------------------------------------------------------------------

#: The only columns read from the table export.
TABLE_COLUMNS = ("tx_call", "tx_grid", "mode", "freq", "clock", "time_start", "time_end")


def read_wsprsonde_table(path: Path | str, source_date: str | None = None) -> list[Claim]:
    """Claims from a ``psql --csv`` export of Gwyn Griffiths' ``wsprsonde`` table.

    Each row gives an ``offset_hz`` (with the band in ``source_ref``), the
    band's ``tx_frequency_hz``, a ``mode``, a ``locator`` and a ``clock``, all
    valid over the row's interval.
    A row whose ``freq`` is not a frequency in MHz inside a WSPR window gives a
    ``problem`` claim instead of an offset, for :func:`compare` to report.
    ``source_date`` defaults to the file's modification date, which is when it
    was exported.

    Raises
    ------
    ValueError
        If a column in :data:`TABLE_COLUMNS` is missing: the table's shape has
        changed and the importer should be looked at, not trusted.
    """
    path = Path(path)
    source_date = source_date or _file_date(path)
    # utf-8-sig: PowerShell's ">" writes a byte-order mark, which would
    # otherwise become part of the first column's name.
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in TABLE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: no column(s) {', '.join(missing)}")
        claims: list[Claim] = []
        for line, row in enumerate(reader, start=2):
            row = {c: (row[c] or "").strip() for c in TABLE_COLUMNS}
            call = row["tx_call"].upper()
            valid_to = row["time_end"]
            if valid_to and _parse_time(valid_to).year >= OPEN_END_YEAR:
                valid_to = ""
            common = dict(source="B", source_date=source_date, match_key=call,
                          valid_from=row["time_start"], valid_to=valid_to)
            ref = f"row {line}"

            freq_hz = _decimal(row["freq"])
            freq_hz = freq_hz * 1_000_000 if freq_hz is not None else None
            found = offset_from_frequency(float(freq_hz)) if freq_hz is not None else None
            if found is None:
                # Not guessed at: 24926049.92 (Hz written where MHz belongs) is
                # in the table as read on 2026-12-08, and correcting it is the
                # table's owner's call. The report lists it as a problem.
                claims.append(Claim(source_ref=ref, fact="problem",
                                    value=f"freq {row['freq']} is not in MHz in a WSPR window",
                                    **common))
            else:
                band, offset = found
                claims.append(Claim(source_ref=f"{ref}, {band} MHz", fact="offset_hz",
                                    value=_offset_text(offset), **common))
                claims.append(Claim(source_ref=f"{ref}, {band} MHz", fact="tx_frequency_hz",
                                    value=_frequency_text(freq_hz), band=str(band), **common))

            code = int(row["mode"])
            mode = MODE_BY_WD_MODE.get(code, f"unknown WsprDaemon mode {code}")
            claims.append(Claim(source_ref=ref, fact="mode", value=mode, **common))
            if row["tx_grid"]:
                claims.append(Claim(source_ref=ref, fact="locator", value=row["tx_grid"],
                                    **common))
            if row["clock"]:
                claims.append(Claim(source_ref=ref, fact="clock", value=row["clock"], **common))
    return claims


# --------------------------------------------------------------------------
# Source C: Paul Elliott's assignments
# --------------------------------------------------------------------------


def read_assignments(path: Path | str, source_date: str | None = None) -> list[Claim]:
    """Claims from Paul Elliott's offset-assignment table.

    A row is an assignment when its first three fields are a callsign, a mode
    and an offset from 1400 to 1600 Hz. **Only those first three fields are
    read**; the fourth holds names.

    A row whose every field is empty or a frequency in Hz is the frequency line
    of the assignment above it, and gives one ``tx_frequency_hz`` claim per
    band. The band is taken from each frequency, not from the column it sits
    in: Paul's columns do not line up with his band header, and a unit on
    160 m or 6 m moves the rest along. A frequency outside every WSPR window,
    or a frequency line with no assignment above it, is a ``problem``.

    Any other row is skipped. Headers, blank rows and empty offset slots (a
    bare ``1530``) are skipped silently. A row that
    looks like an attempted assignment but does not read as one gives a
    ``problem`` claim instead, which :func:`compare` reports, so a typo in the
    table cannot drop a unit unnoticed. See :func:`_assignment_problem` for what
    counts; a known callsign with a mode the importer does not know (to be
    added to :data:`MODE_BY_ASSIGNMENT_NAME` by hand, not guessed) is one.

    ``source_date`` should be the date Paul sent the table; it defaults to the
    file's modification date.
    """
    path = Path(path)
    source_date = source_date or _file_date(path)
    text = path.read_text(encoding="utf-8-sig")
    dialect = csv.excel_tab if "\t" in text else csv.excel
    claims: list[Claim] = []
    above = ""  # the callsign of the last assignment row, for its frequency line
    for line, fields in enumerate(csv.reader(io.StringIO(text), dialect), start=1):
        frequencies = _frequency_line(fields)
        if frequencies:
            common = dict(source="C", source_ref=f"line {line}", source_date=source_date,
                          match_key=above)
            if not above:
                claims.append(Claim(fact="problem", value="frequency line with no "
                                    "assignment row above it", **common))
                continue
            for freq_hz in frequencies:
                found = offset_from_frequency(float(freq_hz))
                if found is None:
                    claims.append(Claim(fact="problem", value=f"frequency {freq_hz} Hz is "
                                        "not in a WSPR window", **common))
                else:
                    claims.append(Claim(fact="tx_frequency_hz", value=_frequency_text(freq_hz),
                                        band=str(found[0]), **common))
            above = ""  # one frequency line per assignment
            continue
        call, mode_text, offset_text = ([f.strip() for f in fields[:3]] + ["", "", ""])[:3]
        call = call.upper()
        if any(f.strip() for f in fields):
            above = ""  # a frequency line belongs only to the row directly above
        common = dict(source="C", source_ref=f"line {line}", source_date=source_date,
                      match_key=call)
        problem = _assignment_problem(call, mode_text, offset_text)
        if problem:
            claims.append(Claim(fact="problem", value=problem, **common))
            continue
        mode = MODE_BY_ASSIGNMENT_NAME.get(mode_text.upper())
        audio_hz = _number(offset_text)
        if mode is None or audio_hz is None or not _CALLSIGN.match(call):
            continue  # not an assignment, and not one gone wrong either
        claims.append(Claim(fact="offset_hz",
                            value=_offset_text(audio_hz - AUDIO_WINDOW_LOW_HZ), **common))
        claims.append(Claim(fact="mode", value=mode, **common))
        above = call
    return claims


def _frequency_line(fields: list[str]) -> list[Decimal]:
    """The frequencies on a per-band frequency line; empty if ``fields`` is not one.

    A frequency line has at least one field and every non-empty field is a
    number of 1 MHz or more (an offset slot like ``1530`` is not).

    >>> _frequency_line(["", "3,570,035.975610", "7,040,036.000000", ""])
    [Decimal('3570035.975610'), Decimal('7040036.000000')]
    >>> _frequency_line(["1530", "", ""]), _frequency_line(["N0CALL", "WSPR", "1450"])
    ([], [])
    """
    values = [_decimal(f) for f in fields if f.strip()]
    if not values or any(v is None or not v.is_finite() or v < 1_000_000 for v in values):
        return []
    return values


def _decimal(text: str) -> Decimal | None:
    """``text`` as an exact decimal, allowing thousands separators; ``None`` if not one."""
    try:
        return Decimal(text.strip().replace(",", ""))
    except InvalidOperation:
        return None


def _number(text: str) -> float | None:
    """``text`` as a number, allowing thousands separators; ``None`` if it is not one."""
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _assignment_problem(call: str, mode_text: str, offset_text: str) -> str:
    """Why a row of Paul's table looks like an assignment but does not read as one.

    Empty when the row reads as an assignment, or does not look like one at all.
    A row looks like one when any of its first three fields does: a callsign,
    a mode name, or an offset from 1400 to 1600 Hz **beside something in one of
    the other two fields** (a bare offset alone is an empty slot). The message
    quotes those three fields only.

    >>> _assignment_problem("N0CALL", "WSPR", "1450")
    ''
    >>> _assignment_problem("", "3,570,035.975610", "7,040,036.000000")
    ''
    >>> _assignment_problem("1530", "", "")
    ''
    >>> _assignment_problem("call", "Mode", "offset")
    ''
    >>> _assignment_problem("N0CALL", "WSPR", "")
    "callsign 'N0CALL' with no offset from 1400 to 1600 Hz (offset field '')"
    >>> _assignment_problem("N0 CALL", "WSPR", "1450")
    "'N0 CALL' is not a callsign (mode 'WSPR', offset '1450')"
    >>> _assignment_problem("N0CALL", "JT9", "1450")
    "unknown mode 'JT9' (add it to MODE_BY_ASSIGNMENT_NAME if it is real)"
    """
    is_call = bool(_CALLSIGN.match(call))
    is_mode = mode_text.upper() in MODE_BY_ASSIGNMENT_NAME
    audio_hz = _number(offset_text)
    in_window = audio_hz is not None and AUDIO_WINDOW_LOW_HZ <= audio_hz <= AUDIO_WINDOW_HIGH_HZ
    if is_call and is_mode and in_window:
        return ""
    if is_call and not in_window:
        return (f"callsign {call!r} with no offset from {AUDIO_WINDOW_LOW_HZ} to "
                f"{AUDIO_WINDOW_HIGH_HZ} Hz (offset field {offset_text!r})")
    if is_call:
        return f"unknown mode {mode_text!r} (add it to MODE_BY_ASSIGNMENT_NAME if it is real)"
    if is_mode or (in_window and (call or mode_text)):
        return f"{call!r} is not a callsign (mode {mode_text!r}, offset {offset_text!r})"
    return ""


# --------------------------------------------------------------------------
# The registry (today: the curated CSV)
# --------------------------------------------------------------------------


def registry_claims(path: Path | str | None = None) -> list[Claim]:
    """Claims from the curated station list, one ``source_ref`` per unit.

    A retired unit's claims end on its ``date_out_service``, so a comparison
    "as of" today leaves it out. The ``notes`` column is never read.
    """
    claims: list[Claim] = []
    csv_path = Path(path) if path is not None else ST.DEFAULT_STATIONS_CSV
    source_date = _file_date(csv_path)
    for unit in ST.load(csv_path):
        common = dict(source="registry", source_ref=unit.station_id, source_date=source_date,
                      match_key=unit.call.upper(), valid_from=unit.date_in_service,
                      valid_to=unit.date_out_service)
        if unit.offset_assigned_hz:
            claims.append(Claim(fact="offset_hz",
                                value=_offset_text(float(unit.offset_assigned_hz)), **common))
        if unit.mode:
            claims.append(Claim(fact="mode", value=unit.mode, **common))
        if unit.grid:
            claims.append(Claim(fact="locator", value=unit.grid, **common))
    return claims


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


@dataclass
class Disagreement:
    """One callsign and fact on which the sources do not all agree.

    ``kind`` is ``differ`` (sources, or one source's own current rows, state
    different values), ``missing`` (the callsign appears in some sources and
    not in others; ``fact`` is empty then) or ``problem`` (a source row the
    importer could not read; ``fact`` is empty and the value says why).
    """

    match_key: str
    fact: str
    kind: str
    values: dict[str, list[str]]  #: source -> its distinct current values
    refs: dict[str, list[str]]    #: source -> where in the source
    band: str = ""                #: integer MHz, for ``tx_frequency_hz``


def _same(fact: str, a: str, b: str) -> bool:
    """Whether two values of one fact agree.

    Offsets agree within :data:`OFFSET_SAME_HZ` and transmit frequencies
    within :data:`TX_FREQUENCY_SAME_HZ`. Locators agree when one is a
    coarser form of the other (``CN88`` and ``CN88ln``), since sources differ in
    the precision they record, not only in the place.

    >>> _same("offset_hz", "49.951", "50"), _same("offset_hz", "35", "36")
    (True, False)
    >>> _same("locator", "CN88", "cn88ln"), _same("locator", "CN88", "CM88")
    (True, False)
    >>> _same("tx_frequency_hz", "7040109.951", "7040109.952")
    True
    >>> _same("tx_frequency_hz", "7040015.000", "7040014.927")
    False
    """
    if fact == "offset_hz":
        return abs(float(a) - float(b)) < OFFSET_SAME_HZ
    if fact == "tx_frequency_hz":
        return abs(Decimal(a) - Decimal(b)) <= Decimal(str(TX_FREQUENCY_SAME_HZ))
    if fact == "locator":
        a, b = a.upper(), b.upper()
        return a.startswith(b) or b.startswith(a)
    return a.upper() == b.upper()


def _distinct(fact: str, values: list[str]) -> list[str]:
    """The values that are not :func:`_same` as one already kept, in order."""
    kept: list[str] = []
    for value in values:
        if not any(_same(fact, value, k) for k in kept):
            kept.append(value)
    return kept


def compare(claims: list[Claim], as_of: dt.datetime | None = None) -> list[Disagreement]:
    """Where the sources disagree, among the claims current at ``as_of``.

    Sorted by callsign, with ``missing`` before the facts of each callsign.
    Agreement is not reported; an empty list means every source that states a
    fact agrees on it.
    """
    as_of = as_of or dt.datetime.now()
    current = [c for c in claims if c.current(as_of)]
    sources = sorted({c.source for c in claims})

    # Problems are reported on their own: a row the importer could not read
    # says nothing about whether its callsign is in the source.
    problems = [c for c in current if c.fact == "problem"]
    by_key: dict[str, list[Claim]] = defaultdict(list)
    for claim in current:
        if claim.fact != "problem":
            by_key[claim.match_key].append(claim)
    for claim in problems:
        by_key.setdefault(claim.match_key, [])

    report: list[Disagreement] = []
    for key in sorted(by_key):
        key_claims = by_key[key]
        present = {c.source for c in key_claims}
        if key_claims and present != set(sources):
            report.append(Disagreement(
                key, "", "missing",
                {s: (["present"] if s in present else ["absent"]) for s in sources},
                {s: sorted({c.source_ref for c in key_claims if c.source == s})
                 for s in sources}))
        for fact in COMPARED_FACTS:
            if fact == "tx_frequency_hz":
                report += _frequency_disagreements(key, key_claims, sources)
                continue
            fact_claims = [c for c in key_claims if c.fact == fact]
            values = {s: _distinct(fact, [c.value for c in fact_claims if c.source == s])
                      for s in sources}
            stated = [v for vs in values.values() for v in vs]
            if len(_distinct(fact, stated)) > 1:
                refs = {s: [c.source_ref for c in fact_claims if c.source == s]
                        for s in sources}
                report.append(Disagreement(key, fact, "differ", values, refs))
        for claim in problems:
            if claim.match_key == key:
                report.append(Disagreement(key, "", "problem", {claim.source: [claim.value]},
                                           {claim.source: [claim.source_ref]}))
    return report


def _frequency_disagreements(key: str, claims: list[Claim],
                             sources: list[str]) -> list[Disagreement]:
    """Per band, transmit frequencies that are the same channel but not the same frequency.

    Two frequencies are the same channel when they are within
    :data:`CHANNEL_MATCH_HZ`. Frequencies further apart are different offsets,
    which the ``offset_hz`` comparison already reports once per callsign, so
    they are not reported again for every band. What is left is the case that
    matters for Doppler work: the sources agree on the offset and disagree on
    the exact frequency the unit transmits.
    """
    out: list[Disagreement] = []
    by_band: dict[str, list[Claim]] = defaultdict(list)
    for claim in claims:
        if claim.fact == "tx_frequency_hz":
            by_band[claim.band].append(claim)
    for band in sorted(by_band, key=int):
        band_claims = sorted(by_band[band], key=lambda c: Decimal(c.value))
        # Split into channels: runs of frequencies each within CHANNEL_MATCH_HZ of the first.
        groups: list[list[Claim]] = []
        for claim in band_claims:
            if groups and (Decimal(claim.value) - Decimal(groups[-1][0].value)
                           <= Decimal(str(CHANNEL_MATCH_HZ))):
                groups[-1].append(claim)
            else:
                groups.append([claim])
        for group in groups:
            if len(_distinct("tx_frequency_hz", [c.value for c in group])) < 2:
                continue
            values = {s: _distinct("tx_frequency_hz", [c.value for c in group if c.source == s])
                      for s in sources}
            refs = {s: [c.source_ref for c in group if c.source == s] for s in sources}
            out.append(Disagreement(key, "tx_frequency_hz", "differ", values, refs, band=band))
    return out


def write_report(report: list[Disagreement], sources: list[str], out) -> None:
    """The report as CSV: one row per disagreement, one value column per source."""
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["callsign", "fact", "band", "kind", *sources,
                     *(f"{s}_refs" for s in sources)])
    for d in report:
        writer.writerow([d.match_key, d.fact, d.band, d.kind,
                         *("; ".join(d.values.get(s, [])) for s in sources),
                         *("; ".join(d.refs.get(s, [])) for s in sources)])


# --------------------------------------------------------------------------
# Channels: each unit's programmed transmit frequency on each band
# --------------------------------------------------------------------------

#: How the channel list names each source, in its ``sources`` column.
SOURCE_NAMES = {"B": "G3ZIL wsprsonde table", "C": "WB6CXC assignment table"}

#: Columns of ``data/wsprsonde_channels.csv``.
CHANNEL_COLUMNS = ("station_id", "band_mhz", "enabled", "tx_frequency_hz", "nominal_offset_hz",
                   "sources")


def channel_candidates(claims: list[Claim], units: list[ST.Station],
                       as_of: dt.datetime | None = None) -> tuple[list[dict], list[str]]:
    """Rows for the channel list, from the sources' transmit frequencies, and what was left out.

    A source's frequency is a candidate for a unit's channel on that band when
    the callsign is the unit's and the frequency's offset is within
    :data:`CHANNEL_MATCH_HZ` of the unit's assigned offset. That is evidence,
    not a guess, but it is all the matching there is: a source row under
    another callsign (a unit that changed call) is not matched.

    A channel becomes a row when every source that states it gives the same
    frequency (:data:`TX_FREQUENCY_SAME_HZ`); one source alone is enough, and
    the ``sources`` column says which. Everything else goes in the second list,
    for the curator, and is not written:

    * sources that disagree on a channel's frequency;
    * a frequency that fits more than one unit (two units on one callsign and
      offset, such as a site's 80-10 m and 160/6 m units);
    * a unit with more than :data:`MAX_CHANNELS` bands, which a WS-8 cannot
      have, so one of the rows is stale;
    * frequencies under a unit's callsign at another offset, and callsigns
      with no current unit, counted per callsign.

    ``enabled`` is ``yes`` on every row: the sources list what units transmit.
    ``nominal_offset_hz`` is left empty, meaning the unit's assigned offset.
    """
    as_of = as_of or dt.datetime.now()
    current_units = [u for u in units if u.offset_assigned_hz and not (
        u.date_out_service and _parse_time(u.date_out_service) <= as_of)]
    by_call: dict[str, list[ST.Station]] = defaultdict(list)
    for unit in current_units:
        by_call[unit.call.upper()].append(unit)

    found: dict[tuple[str, str], list[Claim]] = defaultdict(list)
    unmatched: dict[str, list[Claim]] = defaultdict(list)
    issues: list[str] = []
    for claim in claims:
        if claim.fact != "tx_frequency_hz" or claim.source not in SOURCE_NAMES:
            continue
        if not claim.current(as_of):
            continue
        offset = float(Decimal(claim.value) - BAND_BASE_HZ[int(claim.band)])
        fits = [u for u in by_call.get(claim.match_key, [])
                if abs(offset - float(u.offset_assigned_hz)) <= CHANNEL_MATCH_HZ]
        if len(fits) == 1:
            found[(fits[0].station_id, claim.band)].append(claim)
        elif fits:
            issues.append(f"{claim.match_key} {claim.band} MHz {claim.value} Hz "
                          f"({claim.source}, {claim.source_ref}) fits "
                          f"{', '.join(u.station_id for u in fits)}: assign it by hand")
        else:
            unmatched[claim.match_key].append(claim)

    rows: list[dict] = []
    for (station_id, band), band_claims in sorted(found.items(),
                                                  key=lambda kv: (kv[0][0], int(kv[0][1]))):
        values = _distinct("tx_frequency_hz", [c.value for c in band_claims])
        if len(values) > 1:
            stated = "; ".join(f"{c.source} {c.value}" for c in band_claims)
            issues.append(f"{station_id} {band} MHz: sources differ ({stated}): left out")
            continue
        stated_by = sorted({(c.source, c.source_date) for c in band_claims})
        rows.append({
            "station_id": station_id, "band_mhz": band, "enabled": "yes",
            "tx_frequency_hz": values[0], "nominal_offset_hz": "",
            "sources": "; ".join(f"{SOURCE_NAMES[s]} {d}" for s, d in stated_by),
        })

    per_unit: dict[str, int] = defaultdict(int)
    for row in rows:
        per_unit[row["station_id"]] += 1
    for station_id, count in sorted(per_unit.items()):
        if count > MAX_CHANNELS:
            issues.append(f"{station_id}: {count} bands, more than a WS-8's {MAX_CHANNELS} "
                          "channels; remove the stale row by hand")
    for call, call_claims in sorted(unmatched.items()):
        sources = ", ".join(sorted({c.source for c in call_claims}))
        count = f"{len(call_claims)} frequenc{'y' if len(call_claims) == 1 else 'ies'}"
        if call in by_call:
            issues.append(f"{call}: {count} ({sources}) at an offset other than the assigned "
                          "one: not used")
        else:
            issues.append(f"{call}: {count} ({sources}) and no current registry unit with "
                          "this callsign")
    return rows, issues


def write_channels(rows: list[dict], out) -> None:
    """The channel rows as CSV, in :data:`CHANNEL_COLUMNS` order."""
    writer = csv.DictWriter(out, CHANNEL_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wsprsonde-import-report",
        description="List where the WSPRSonde sources disagree (milestone M2).")
    parser.add_argument("--table", type=Path,
                        help="psql --csv export of the wsprsonde table (source B)")
    parser.add_argument("--table-date", help="date the table was exported (default: file date)")
    parser.add_argument("--assignments", type=Path,
                        help="Paul Elliott's assignment table, tab- or comma-separated (source C)")
    parser.add_argument("--assignments-date",
                        help="date Paul sent the table (default: file date)")
    parser.add_argument("--stations", type=Path, default=None,
                        help="curated station list (default: data/wsprsonde_stations.csv)")
    parser.add_argument("--as-of", type=_parse_time, default=None,
                        help="compare the claims in force at this date (default: now)")
    parser.add_argument("--out", type=Path, default=None, help="write here (default: stdout)")
    parser.add_argument("--channels-out", type=Path, default=None,
                        help="also write candidate rows for data/wsprsonde_channels.csv here, "
                             "and list on stderr what was left out")
    args = parser.parse_args(argv)

    claims = registry_claims(args.stations)
    if args.table:
        claims += read_wsprsonde_table(args.table, args.table_date)
    if args.assignments:
        claims += read_assignments(args.assignments, args.assignments_date)
    sources = sorted({c.source for c in claims}, key=lambda s: (s != "registry", s))
    report = compare(claims, args.as_of)

    if args.out:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            write_report(report, sources, handle)
    else:
        write_report(report, sources, sys.stdout)
    print(f"{len(report)} disagreement(s) across {', '.join(sources)}", file=sys.stderr)

    if args.channels_out:
        units = ST.load(args.stations) if args.stations else ST.load()
        rows, issues = channel_candidates(claims, units, args.as_of)
        with args.channels_out.open("w", newline="", encoding="utf-8") as handle:
            write_channels(rows, handle)
        print(f"{len(rows)} channel row(s) to {args.channels_out}; left out:", file=sys.stderr)
        for issue in issues:
            print(f"  {issue}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

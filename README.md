# wsprsonde.hamsci.org

Registry, frequency coordination and on-air verification for the **HamSCI WSPRSonde network** —
the transmit side of the HamSCI Personal Space Weather Station programme.

A WSPRSonde is an 8-band, GPS-disciplined, ~1 W-per-band WSPR/FST4W beacon built by
[Turn Island Systems](https://turnislandsystems.com/) and deployed by
[HamSCI](https://hamsci.org/wsprsonde-psws-transmitter) so that the PSWS receiver network observes
a *controlled* transmitter — known position, known power, GPS-locked frequency, continuous
operation — instead of whoever happened to be on the air.

This repository holds three things:

1. **A reconciled station registry and the code that checks it against reality.** Four partial
   records of the network existed as of August 2026 — a spreadsheet, a database table, an email
   thread and a shipping list. `data/wsprsonde_stations.csv` merges them;
   `src/wsprsonde/` verifies the result against live WsprDaemon observations and writes
   `products/wsprsonde_locations.csv`, which `polar-psws` overlays on its station maps.
2. **[Requirements for a WSPRSonde management system](docs/requirements_wsprsonde_management_system.md)**
   — a draft for collaborator review covering registry, frequency coordination, monitoring, and
   control-operator positive control.
3. **[A capstone project description](docs/project_description.md)** — the same system offered to
   a University of Scranton Computer Science senior capstone team, written for students with no
   amateur radio background.

## The capstone project

The management system is proposed as a two-semester **Computer Science senior capstone project**
at The University of Scranton (Fall 2026 to Spring 2027), sponsored by Dr. Nathaniel A. Frissell,
W2NAF, with the requirements reviewers as the customers. The project description presented to
students is [docs/project_description.md](docs/project_description.md); it defines three success
tiers, and the threshold tier's acceptance test is a replay: load the archived spot record and
have the system reproduce this repository's own verification findings without help.

## Reviewing the requirements

The requirements document is out for collaborator review (Draft 0.96, 2026-10-02). It is the
starting draft for the capstone team, and the requirements become final when that team and the
WSPRSonde team agree on them. To comment, **file an issue**,
one per point, using the *Requirement comment* or *Answer to an open question* template; cite the
requirement by number (`R4.2`, `N3`, `§5.3`) or the question by number (`Q1`). Section 10 of the
document lists the questions the editor most wants answered, and section 5 (the FCC Part 97
reading) is the part to read adversarially.

## Quick start

No dependencies beyond a stock Python 3.10+.

```bash
PYTHONPATH=src python3 -m wsprsonde.build_locations
python3 -m pytest
```

`build_locations` queries the WsprDaemon ClickHouse endpoint at `wd10.wsprdaemon.org` and writes
three files to `products/`:

| File | Contents |
| --- | --- |
| `wsprsonde_locations.csv` | One row per unit: position, on-air status, assigned vs. measured frequency offset |
| `wsprsonde_locations_manifest.json` | Provenance — when it ran, what windows, what thresholds, resulting counts |
| `wsprsonde_candidates.csv` | Transmitters that look like WSPRSondes but are not in the registry |

## What the product tells you

Two status columns, deliberately kept apart:

- **`record_status`** — what the project believes: `deployed`, `retired`, `in_transit`,
  `pending_shipment`, `unknown`.
- **`on_air_status`** — what the radio is doing: `active`, `intermittent`, `silent`.

Rows where these disagree are the useful ones. A `deployed` station that is `silent` is a work
item, not a datum.

Likewise `offset_assigned_hz` (what the frequency coordinator allocated) against
`offset_observed_hz` (what receivers measure), with `offset_check` reporting `ok`, `MISMATCH`,
`incoherent` when the bands disagree too much for a single offset to exist, or `not measurable`
when too few bands were heard to tell the difference between those two.

`offset_observed_hz` is a median over reception reports, in Hz to one decimal place, and
`offset_source` names the table it came from. The default source is
`wsprdaemon.spots.frequency_mhz`, which resolves 0.1 Hz; `wspr.rx` is the fallback for stations
heard by too few WsprDaemon sites, and it stores whole hertz, so a value sourced there cannot
settle a sub-hertz question however many receivers reported. Do not compare a `wspr.rx` reading
against a `wsprdaemon.spots` one without allowing for that.

## Where the sources disagree

`wsprsonde.importers` (milestone M2) reads the other records of the network and lists, per
callsign, where they disagree with each other and with `data/wsprsonde_stations.csv`. It resolves
nothing: the report is a work list for the curator.

```bash
# Source B, Gwyn Griffiths' (G3ZIL) wsprsonde table: one read-only query, exported as CSV.
# The password is WsprDaemon's public read-only one; set PGPASSWORD in your shell.
psql -h wd10.wsprdaemon.org -p 5432 -U wdread -d tutorial --csv \
    -c "SELECT * FROM wsprsonde ORDER BY tx_call, freq;" > wsprsonde.csv

# Source C, Paul Elliott's (WB6CXC) offset assignments, saved as tab- or comma-separated text.
PYTHONPATH=src python3 -m wsprsonde.importers --table wsprsonde.csv \
    --assignments assignments.tsv --assignments-date 2026-12-08 --out disagreements.csv
```

Both sources also give each unit's programmed transmit frequency on each band, to 1 mHz: the exact
frequency a Doppler measurement needs, which is close to but not exactly the nominal offset. The
report compares them per band, and `--channels-out channels.csv` writes the ones every source
agrees on as candidate rows for `data/wsprsonde_channels.csv`, keyed by station ID, and lists on
stderr what it left out (sources that differ, a frequency two units could own, more than eight
bands on one unit). The candidates are reviewed by hand before they go into the channel list.

Without `psql`, Docker will do: `docker run --rm -e PGPASSWORD postgres:16-alpine psql ...`.
Keep the source files and the report out of the repository: whether the report may be committed,
and where, is still an open question. The importers read only the columns they name, so Paul's
note column, which holds names, is never read.

## Identifying a WSPRSonde in the spot record

A constant frequency offset does **not** identify one — an ordinary WSJT-X station band-hopping
with a fixed TX audio tone looks identical. What does work is **simultaneity**: a WSPRSonde keys
every band in the same 2-minute slot, which no band-hopping station can imitate. See
`wsprsonde.wsprdaemon.simultaneity`. The method needs someone to have *heard* several bands at
once, so a hit is strong evidence and a miss is no evidence — weakly-heard polar sites fall below
the threshold.

## Data handling

`reference/` is **not tracked** and must not be committed: it holds a mailbox export and shipping
lists containing host home addresses. Host names, addresses, phone numbers and email addresses
must never appear in `data/` or `products/`.

The `ok_to_list_public` column carries the publication consent inherited from the G3ZIL station
metadata. It is `unknown` for most stations. **Check it before publishing any station**, including
in figures built from `products/`.

## Positions

Positions are Maidenhead cell centres, not surveyed coordinates. A 4-character locator is about
78 km across at 40° latitude. KH2R reports `FN21` to WSPRNet but is really at `FN21us`, 65 km
away; VY0ERC has only a 4-character locator at 80° N. `grid_precision` in the product says which
you are looking at.

## License

MIT license; see [LICENSE](LICENSE).

## Acknowledgements

Supported by the U.S. National Science Foundation under awards OPP-2332427, AGS-2432821,
AGS-2432822, AGS-2432823 and AGS-2432824. WSPRSonde hardware by Paul Elliott, WB6CXC
(Turn Island Systems). Spot data from [WsprDaemon](https://wsprdaemon.org) (Rob Robinett, AI6VN)
and [WSPRNet](https://wsprnet.org). Station metadata and frequency history originally compiled by
Gwyn Griffiths, G3ZIL.

Portions of this repository were produced with AI assistance; see [`ai/ai_usage_log.md`](ai/ai_usage_log.md).

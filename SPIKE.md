# Spike: Flask

**Throwaway code for the technology trade study.** Not the application. It exists to answer one
question: *what does it take to build, containerise and deploy this project's smallest useful
web app in Flask?* A matching Django spike is on the `spike/django` branch. Both build the same
app so the comparison is like for like.

## What the app does

Loads the units in `data/wsprsonde_stations.csv` into PostgreSQL (never the `notes` column,
which holds names) and serves the public pages of R7. **By default the public pages show only
units whose publication consent (`ok_to_list_public`) is `yes`** (R1.6, R5.5): as of
2026-12-01, 3 of 23 units, at 2 sites.

- `GET /`: the network map (R7.1, Leaflet 1.9.4 with OpenStreetMap tiles). Each site is drawn
  as its whole Maidenhead cell, not a point, so the locator's precision is visible (R1.5).
  Below it, a table of the listed units.
- `GET /station/<station_id>`: one page per unit (R7.2), consented units only. Any other unit
  returns 404, the same answer as a unit that doesn't exist.
- `GET /assignments`: the frequency-assignment table (R7.3), lowest offset first. It says how
  many stations are withheld, because a table that silently omits channels would mislead
  someone choosing a free one.
- `GET /healthz` returns 200 when PostgreSQL answers, 503 when it doesn't.

**`LIST_UNCONSENTED_UNITS=1`** (off unless set) also lists every other unit in the two tables,
by callsign, country, mode, offset and status, with site, region and locator withheld. The map
and station pages are unchanged. That would let R7.3's table show every channel in use, but
R5.5 says "read-only public access to the consented subset", and the source column is Gwyn
Griffiths' "OK to list on HamSCI?", which may mean consent to be *listed* at all. **It stays off
on any server until Dr. Frissell decides** (raised 2026-12-01). Everything it reveals is already
public in `data/wsprsonde_stations.csv`; publishing it on a HamSCI page is the new step.

Status on every page is the registry's `record_status`. Whether a unit is on the air needs the
monitor (M3) and is not shown.

- **No admin interface.** Flask has none built in. The Django spike's `/admin/` has no
  equivalent here; adding one means a library (e.g. Flask-Admin) or writing the pages.

The model is a flat copy of the CSV, **not** the M1 registry design: no validity intervals,
keyed on the CSV's `station_id`. The CSV is read with the prototype's own `stations.load()`, so
its validation runs on every start.

## Run it

```powershell
docker compose up --build
```

Then open <http://127.0.0.1:8000/>. Stop with Ctrl+C; `docker compose down` removes the
containers. The database files stay in `data/db/` (gitignored) until you delete them.

## Against the deployment contract (`deploy/README.md` in the private repository)

| Rule | How |
|---|---|
| 1. `compose.yaml` at the root | Yes |
| 2. Web on `127.0.0.1:8000` only | `ports: "127.0.0.1:${WEB_PORT:-8000}:8000"` |
| 3. `/healthz` checks the database | `SELECT 1`; 503 on failure |
| 4. Configuration from the environment | `.env.example` lists every variable. The trusted host comes from `SITE_URL`, which the servers' env file already sets |
| 5. Data under `${WSPRSONDE_DATA_DIR:-./data}` | `./data/db`, gitignored |
| 6. Images built in CI | **Not done.** `compose.yaml` has `build:`, so a server builds it itself |
| 7. Migrations on start | `web/entrypoint.sh` runs `flask db upgrade` |
| 8. Poller obeys `POLLER_ENABLED` | No poller in the spike |

## Measured (2026-12-01, Docker Desktop 29.9.2 on Windows 11)

| | |
|---|---|
| Web container memory, idle, 2 gunicorn workers | ~134 MiB (one reading) |
| PostgreSQL container memory, idle | ~23 MiB |
| Web image size | 247 MB |
| Python lines written, excluding generated migrations | 92 for the list page (the like-for-like comparison with Django's 156); 157 with the public pages |
| Files written by hand under `web/`, excluding the generated `migrations/` | 7; 10 with the public pages |
| Dependencies | Flask 3.1, Flask-SQLAlchemy 3.1 (SQLAlchemy 2.1), Flask-Migrate 4.1 (Alembic 1.20), psycopg 3, gunicorn |

Tested locally: by default the map and both tables show the 3 consented units and no other
unit appears on any page; with `LIST_UNCONSENTED_UNITS=1` both tables list all 23, the map
still shows 3, and no non-consented unit's site, region or locator appears (checked against the
CSV); a consented unit's station page returns 200, a non-consented or nonexistent one 404; the
second migration upgrades a database that already holds rows; `/healthz` 503 with the
database stopped and 200 after it returns; a restart reloads without duplicating; a request
with an unknown `Host` is refused (400, via Flask 3.1's `TRUSTED_HOSTS`).

**Not yet tested: deploying to the development server.**

## Observations so far

- **Less code, fewer files, more decisions.** The app is about 60% of the Django spike's Python,
  but the database layer, migrations and host check are three separate choices (Flask-SQLAlchemy,
  Flask-Migrate, `TRUSTED_HOSTS` plus `ProxyFix`), each of which a volunteer has to know exists.
- **Migrations are generated, but with more setup.** `flask db init` created five files of
  Alembic scaffolding under `migrations/`; `flask db migrate` then produced the table.
- **The memory figure is a single idle reading** and higher than Django's single reading
  (~100 MiB). It isn't a reliable comparison until measured under load on the server.
- **The public pages took no extra libraries on the server side.** Jinja templates and one
  view each. Leaflet is loaded in the browser from unpkg, pinned to 1.9.4 with integrity hashes
  (checked against the published ones on 2026-12-01). OpenStreetMap's free tiles have a usage
  policy; fine for a spike, to be checked before production.
- **A migration trap, caught locally.** Adding columns that are `NOT NULL` with only a Python
  default generates a migration that fails on a table that already has rows, which is exactly
  the state of any real server. The fix is `server_default`. Alembic's autogenerate doesn't
  warn about it; the trade study should ask whether Django's `makemigrations` does (it prompts
  for a one-off default).
- **The consent rule shapes every page.** With 3 of 23 units consented, every public page is
  nearly empty, which is correct (plan §8: "a sparse public map is correct behaviour"). But it
  leaves R7.3's assignment table unable to do its job, showing every channel in use. Hence the
  `LIST_UNCONSENTED_UNITS` switch, built and tested, and off until Dr. Frissell decides.
- **Offsets are text in the CSV**, so sorting them as stored puts 135 before 15. The
  assignment table sorts numerically, in the view. The M1 registry should store them as
  numbers.
- **gunicorn 27 needs a home directory** for its control socket (found on the Django spike), and
  `.gitattributes` keeps `*.sh` at LF so `entrypoint.sh` runs in the Linux container.

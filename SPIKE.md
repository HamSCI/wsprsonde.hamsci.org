# Spike: Flask

**Throwaway code for the technology trade study.** Not the application. It exists to answer one
question: *what does it take to build, containerise and deploy this project's smallest useful
web app in Flask?* A matching Django spike is on the `spike/django` branch. Both build the same
app so the comparison is like for like.

## What the app does

Loads the units in `data/wsprsonde_stations.csv` into PostgreSQL (never the `notes` column,
which holds names) and serves the public pages of R7. **Every unit in the CSV is public**: on
the map, in both tables, and on its own station page, whatever its `ok_to_list_public` value.
Dr. Frissell decided this on 2026-12-01, in person with Matt Galligan, after the spike first
showed only the 3 of 23 units whose consent was `yes` (see "Publication decision" below).

- `GET /`: the network map (R7.1, Leaflet 1.9.4 with OpenStreetMap tiles). Each site is drawn
  as its whole Maidenhead cell, not a point, so the locator's precision is visible (R1.5).
  Below it, a table of every unit. Units with no locator on record are in the table but not on
  the map, and the page says how many.
- `GET /station/<station_id>`: one page per unit (R7.2). An unknown `station_id` returns 404.
- `GET /assignments`: the frequency-assignment table (R7.3), every unit, lowest offset first.
- `GET /healthz` returns 200 when PostgreSQL answers, 503 when it doesn't.

### Publication decision (2026-12-01)

The first version showed only units with `ok_to_list_public` = `yes` (3 of 23), following R5.5
("read-only public access to the consented subset"), and had a switch, `LIST_UNCONSENTED_UNITS`,
to list the rest in the tables with their location withheld. That left R7.3's table unable to
show every channel in use. Matt Galligan asked Dr. Frissell in person on 2026-12-01, who
decided that all units in the station list may be public, location included. The switch and the
consent filter were removed. The CSV's `ok_to_list_public` column is unchanged: it still records
what the G3ZIL metadata says, not this decision.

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

Tested locally: the map and both tables list all 23 units, and every unit with a locator is
drawn on the map; every unit's station page returns 200 and a nonexistent one 404; the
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
- **The consent rule shaped every page, until it was decided.** With 3 of 23 units consented,
  every public page was nearly empty, and R7.3's assignment table couldn't do its job, showing
  every channel in use. Building the filtered version surfaced the question, and Dr. Frissell
  decided it (above). Removing the filter took out more code than it added.
- **Offsets are text in the CSV**, so sorting them as stored puts 135 before 15. The
  assignment table sorts numerically, in the view. The M1 registry should store them as
  numbers.
- **gunicorn 27 needs a home directory** for its control socket (found on the Django spike), and
  `.gitattributes` keeps `*.sh` at LF so `entrypoint.sh` runs in the Linux container.

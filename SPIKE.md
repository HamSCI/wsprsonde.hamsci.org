# Spike: Django

**Throwaway code for the technology trade study.** Not the application. It started as one
question, *what does it take to build, containerise and deploy this project's smallest useful
web app in Django?*, alongside a matching Flask spike (`spike/flask`, draft PR #15).

**Django was chosen for the stack on 2026-12-01** (Matt Galligan). This spike now carries the
same public pages as the Flask spike, plus accounts, and is the starting point for the
application skeleton. It is still not the application: the model is a flat copy of the CSV,
not the M1 registry design.

## What the app does

Loads the units in `data/wsprsonde_stations.csv` into PostgreSQL with the prototype's own
`stations.load()`, so its validation runs on every start. The `notes` column, which holds names,
is never loaded.

**Every unit is public.** Dr. Frissell decided on 2026-12-01, in person with Matt Galligan, that
all units in the station list may be public, location included. The CSV's `ok_to_list_public`
column is unchanged and still records the G3ZIL metadata, not that decision.

Public pages, no account needed (R5.5):

- `GET /`: the network map (R7.1; Leaflet 1.9.4 with OpenStreetMap tiles). Each site is drawn as
  its whole Maidenhead cell, not a point, so the locator's precision is visible (R1.5). Units
  without a locator (2 of 23) are listed, not mapped. A table of every unit sits below the map.
- `GET /station/<station_id>`: one page per unit (R7.2).
- `GET /assignments`: the frequency-assignment table (R7.3), lowest offset first.
- `GET /healthz`: 200 when PostgreSQL answers, 503 when it doesn't.

Accounts (R5.3: the application runs its own, with no third-party login), all Django built-ins:

- `/accounts/login/` and log out (a POST, from the header). After either, back to where you were
  or to the map.
- `/accounts/password/`: change your own password.
- `/admin/`: for staff accounts, Django's admin. Create and manage users and groups, and edit
  units. Edits stay in this database and are overwritten from the CSV on the next start; the
  Git round-trip is M6's job (open question Q8).
- **No self sign-up**: an administrator creates accounts. **No roles yet**: R5.1 (roles per unit
  and per site) waits for Andrew's agreement 2. The header shows who is signed in.

Create the first account with:

```powershell
docker compose exec web python web/manage.py createsuperuser
```

## Run it

```powershell
docker compose up --build
```

Then open <http://127.0.0.1:8000/>. Stop with Ctrl+C; `docker compose down` removes the
containers. The database files stay in `data/db/` (gitignored) until you delete them, and so do
any accounts you create.

## Against the deployment contract (`deploy/README.md` in the private repository)

| Rule | How |
|---|---|
| 1. `compose.yaml` at the root | Yes |
| 2. Web on `127.0.0.1:8000` only | `ports: "127.0.0.1:${WEB_PORT:-8000}:8000"` |
| 3. `/healthz` checks the database | `SELECT 1`; 503 on failure |
| 4. Configuration from the environment | `.env.example` lists every variable. The allowed host comes from `SITE_URL`, which the servers' env file already sets; so does `SECRET_KEY`. Login cookies are HTTPS-only when `SITE_URL` is `https://` |
| 5. Data under `${WSPRSONDE_DATA_DIR:-./data}` | `./data/db`, gitignored |
| 6. Images built in CI | **Not done.** `compose.yaml` has `build:`, so a server builds it itself |
| 7. Migrations on start | `web/entrypoint.sh` runs `migrate` |
| 8. Poller obeys `POLLER_ENABLED` | No poller in the spike |

## Measured (2026-12-01, Docker Desktop 29.9.2 on Windows 11)

| | |
|---|---|
| Web container memory, idle, 2 gunicorn workers | ~100–108 MiB (two readings) |
| PostgreSQL container memory, idle | ~21–25 MiB |
| Web image size | 266 MB |
| Python lines written, excluding generated migrations | 156 for the list page (the like-for-like comparison with Flask's 92); 221 with the public pages and accounts |
| Files written by hand under `web/`, excluding `__init__.py` and migrations | 18 |
| Dependencies | Django 5.2 (LTS), psycopg 3, gunicorn, whitenoise |

Tested locally: map, station and assignment pages render all 23 units (21 on the map, 2 without a
locator listed); an unknown station is 404; `/healthz` 503 with the database stopped and 200
after it returns; a restart reloads without duplicating; the second migration upgrades a
database that already holds rows; a request with an unknown `Host` is refused (400); log in
returns to the page you came from, a wrong password shows an error, the password page and admin
need a login, and log out works.

**Not yet tested: deploying to the development server.**

## Observations

- **The admin is the big difference.** List, filter, search and edit pages for the table, plus
  user and group management, came from 10 lines (`units/admin.py`). M6's curator interface needs
  more (edits must become commits or PRs), but a working back office comes almost free.
- **Accounts were configuration, not code.** Log in, log out and password change are Django's
  own views; the spike adds URLs, three short templates and four settings. Flask has none of
  this built in.
- **Migrations handle the trap Flask fell into.** Adding columns to a table that already has
  rows: `makemigrations` gave them the model's default and the migration ran on the populated
  database. In the Flask spike, Alembic generated a migration that would have failed there.
- **Django's secure defaults broke the map at first.** Django sends `Referrer-Policy:
  same-origin`, so the browser sent no `Referer` to OpenStreetMap, whose tile usage policy
  requires one, and the tiles were blocked. Fixed for the tile layer only, with Leaflet's
  `referrerPolicy: "strict-origin-when-cross-origin"` (the site's origin, never the page path).
  Flask sends no such header, so its map never hit this. Production still needs a decision on
  tiles (open question Q29).
- **Template order matters.** Django's admin ships its own `registration/` templates, which
  override an app's unless the app comes first in `INSTALLED_APPS`.
- **More configuration to get right.** Django refuses requests for hosts it doesn't know, so
  `ALLOWED_HOSTS` must match each server (derived here from `SITE_URL`), and serving the admin's
  CSS in production needs whitenoise and a `collectstatic` step at build time.
- **gunicorn 27 needs a home directory** for its control socket. The container user was created
  without one at first, which produced a "Permission denied" error in the log until fixed.
- **Windows checkouts:** `.gitattributes` keeps `*.sh` at LF line endings, or `entrypoint.sh`
  fails inside the Linux container.

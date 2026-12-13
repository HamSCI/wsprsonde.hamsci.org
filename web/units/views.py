"""Public pages (R7) and the health check.

Every unit in data/wsprsonde_stations.csv is published on the map, in the tables and on its own
station page: Dr. Frissell decided on 2026-12-01 that all units in the station list may be public
(see SPIKE.md). None of these pages needs an account (R5.5).
"""
from django.db import connection
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from wsprsonde import channels as CH

from .models import Unit


def network_map(request):
    """R7.1: the map, one cell per site, with the units at it, and a table of every unit."""
    units = list(Unit.objects.all())
    sites = {}
    for u in units:
        if u.cell is None:
            continue
        site = sites.setdefault(u.grid, {"grid": u.grid, "label": u.site_label, **u.cell,
                                         "units": []})
        site["units"].append({"call": u.call, "station_id": u.station_id,
                              "status": u.record_status})
    return render(request, "units/map.html", {
        "units": units,
        "sites": list(sites.values()),
        "unmapped": sum(u.cell is None for u in units),
    })


def station(request, station_id):
    """R7.2: one page per unit, linkable from the PSWS instrument pages."""
    unit = get_object_or_404(Unit, station_id=station_id)
    chans = list(unit.channels.all())
    return render(request, "units/station.html", {
        "unit": unit,
        "channels": chans,
        "band_plan": CH.band_plan([c.band_mhz for c in chans if c.enabled]) if chans else "",
    })


def assignments(request):
    """R7.3: the public frequency-assignment table, lowest offset first."""
    def offset_key(u):
        # Offsets are stored as text from the CSV; sort numerically, units with none last.
        return (0, int(u.offset_assigned_hz)) if u.offset_assigned_hz.isdigit() else (1, 0)

    units = sorted(Unit.objects.prefetch_related("channels"), key=offset_key)
    for u in units:
        enabled = [c for c in u.channels.all() if c.enabled]
        if sorted(c.band_mhz for c in enabled) == list(CH.STANDARD_BANDS):
            u.band_names = "80-10 m (standard)"
        else:
            u.band_names = ", ".join(c.band_name for c in enabled)
    return render(request, "units/assignments.html", {"units": units})


def healthz(request):
    """200 when the application is up and PostgreSQL answers (deployment contract rule 3)."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 -- any database failure means "not healthy"
        return HttpResponse("database unreachable\n", status=503, content_type="text/plain")
    return HttpResponse("ok\n", content_type="text/plain")

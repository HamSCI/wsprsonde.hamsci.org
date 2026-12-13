"""Tests for the channel list loader. Synthetic fixtures; ``N0CALL`` is the placeholder callsign."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wsprsonde import channels as CH  # noqa: E402

STATIONS = (
    "station_id,site_id,call,site_label,region,country,grid,hardware,gpsdo,"
    "offset_assigned_hz,mode,mode_code_wsprrx,mode_code_wd,antenna,date_in_service,"
    "date_out_service,funding,ok_to_list_public,record_status,notes\n"
    "N0CALL-FN20aa,N0CALL-FN20aa,N0CALL,,,,FN20aa,WS-8,,110,FST4W,3,3,,,,,,deployed,\n"
)
HEADER = ",".join(CH.COLUMNS) + "\n"
GOOD = "N0CALL-FN20aa,7,yes,7040109.951,,G3ZIL wsprsonde table 2026-12-08\n"


@pytest.fixture
def paths(tmp_path):
    stations = tmp_path / "stations.csv"
    stations.write_text(STATIONS)
    return tmp_path / "channels.csv", stations


def test_loads_exact_frequency_and_offset(paths):
    path, stations = paths
    path.write_text(HEADER + GOOD + "N0CALL-FN20aa,1,no,1838110.000,0,\n")
    seven, one = CH.load(path, stations)
    assert seven.tx_frequency_hz == Decimal("7040109.951")
    assert seven.offset_hz == Decimal("109.951")
    assert seven.band_name == "40 m" and seven.enabled and seven.nominal_offset_hz is None
    assert one.band_name == "160 m" and not one.enabled and one.nominal_offset_hz == 0


def test_missing_file_is_an_empty_list(paths):
    path, stations = paths
    assert CH.load(path, stations) == []


@pytest.mark.parametrize("row, expect", [
    ("N0CALL-XX,7,yes,7040109.951,,\n", "not in the station list"),
    ("N0CALL-FN20aa,9,yes,9040109.951,,\n", "not a WSPR band"),
    ("N0CALL-FN20aa,7,maybe,7040109.951,,\n", "enabled must be yes or no"),
    ("N0CALL-FN20aa,7,yes,7040309.951,,\n", "outside the 40 m WSPR window"),
    ("N0CALL-FN20aa,7,yes,7040109.9512,,\n", "finer than 1 mHz"),
    ("N0CALL-FN20aa,7,yes,7040109.951,250,\n", "is not 0 to 200 Hz"),
    (GOOD, "has 40 m twice"),
])
def test_bad_rows_are_errors(paths, row, expect):
    path, stations = paths
    path.write_text(HEADER + GOOD + row)
    with pytest.raises(ValueError, match=expect):
        CH.load(path, stations)


def test_more_than_eight_bands_is_an_error(paths):
    path, stations = paths
    rows = "".join(f"N0CALL-FN20aa,{band},yes,{base + 110}.000,,\n"
                   for band, base in CH.BAND_BASE_HZ.items())
    path.write_text(HEADER + rows)
    with pytest.raises(ValueError, match="has 11 bands; a WS-8 has 8"):
        CH.load(path, stations)


def test_wrong_columns_are_an_error(paths):
    path, stations = paths
    path.write_text("station_id,band\n")
    with pytest.raises(ValueError, match="columns must be"):
        CH.load(path, stations)


def test_the_committed_list_loads():
    """data/wsprsonde_channels.csv passes its own checks against data/wsprsonde_stations.csv."""
    assert CH.load()

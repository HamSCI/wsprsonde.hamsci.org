"""Tests for the M2 importers and the disagreement report.

Every fixture is synthetic. The callsigns are the placeholder ``N0CALL`` and
suffixed forms of it (``N0CALL/1``, ...), never a real station's: the real
sources are read only on a project member's own machine (M2 walkthrough, rule
1). The shapes copy the real ones as read on 2026-12-08: the table's columns,
and the layout of Paul Elliott's table with its per-band frequency lines and a
note column.
"""

from __future__ import annotations

import datetime as dt
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wsprsonde import importers as IM  # noqa: E402

TABLE = """tx_call,tx_grid,mode,freq,clock,band,time_start,time_end,code
N0CALL,FN20,3,14.097035935,GPSDO,20,2026-01-01 00:00:00,2099-01-01 00:00:00,3
N0CALL,FN20,3,7.040036000,GPSDO,40,2026-01-01 00:00:00,2099-01-01 00:00:00,3
N0CALL/1,FN31pr,2,14.097050000,GPSDO,20,2023-01-01 00:00:00,2099-01-01 00:00:00,2
N0CALL/2,EM10,2,14.097010000,GPSDO,20,2023-01-01 00:00:00,2025-01-08 00:00:00,2
"""

# The fourth field stands in for the note column, which in the real table holds
# people's names: the importer must never read it.
ASSIGNMENTS = (
    "WS8 Transmit Offsets\t\n"
    "call\tMode\toffset\t\n"
    "N0CALL\tFST4W-120\t1436\tA PERSON'S NAME\t\n"
    "\t3,570,035.975610\t7,040,036.000000\t\n"
    "\t\t\t\n"
    "1530\t\t\t\n"
    "N0CALL/1\tWSPR\t1450\t\t\n"
    "N0CALL/3\tFST4W-120\t1490\tA PERSON'S NAME, FST4W\t\n"
    "N0CALL/3\tWSPR\t1520\tA PERSON'S NAME, WSPR\t\n"
)

STATIONS_HEADER = (
    "station_id,site_id,call,site_label,region,country,grid,hardware,gpsdo,"
    "offset_assigned_hz,mode,mode_code_wsprrx,mode_code_wd,antenna,date_in_service,"
    "date_out_service,funding,ok_to_list_public,record_status,notes\n"
)
STATIONS = STATIONS_HEADER + (
    "N0CALL-FN20aa,N0CALL-FN20aa,N0CALL,,,,FN20aa,WS-8,,36,FST4W,3,3,,2026-01-01,,,,deployed,"
    "A PERSON'S NAME\n"
    "N0CALL-1-FN31pr,N0CALL-1-FN31pr,N0CALL/1,,,,FN31pr,WS-8,,50,WSPR,1,2,,2023-01-01,,,,"
    "deployed,\n"
    "N0CALL-2-EM10,N0CALL-2-EM10,N0CALL/2,,,,EM10,WS-8,,10,WSPR,1,2,,2023-01-01,2025-01-08,,,"
    "retired,\n"
)

AS_OF = dt.datetime(2026, 12, 8)


@pytest.fixture
def files(tmp_path):
    paths = {}
    for name, text in (("table.csv", TABLE), ("assignments.tsv", ASSIGNMENTS),
                       ("stations.csv", STATIONS)):
        paths[name] = tmp_path / name
        paths[name].write_text(text, encoding="utf-8")
    return paths


def _facts(claims, key, fact):
    return [c.value for c in claims if c.match_key == key and c.fact == fact]


# ---- source B -------------------------------------------------------------


def test_table_offsets_are_hz_above_the_window(files):
    claims = IM.read_wsprsonde_table(files["table.csv"], "2026-12-08")
    assert _facts(claims, "N0CALL", "offset_hz") == ["35.935", "36"]


def test_table_mode_uses_the_wsprdaemon_encoding(files):
    """WsprDaemon's 2 is WSPR-2; WSPRNet's 2 would be WSPR-15."""
    claims = IM.read_wsprsonde_table(files["table.csv"])
    assert set(_facts(claims, "N0CALL/1", "mode")) == {"WSPR"}
    assert set(_facts(claims, "N0CALL", "mode")) == {"FST4W"}


def test_table_open_end_is_empty_and_closed_end_kept(files):
    claims = IM.read_wsprsonde_table(files["table.csv"])
    assert all(c.valid_to == "" for c in claims if c.match_key == "N0CALL")
    old = [c for c in claims if c.match_key == "N0CALL/2"]
    assert old and not any(c.current(AS_OF) for c in old)


def test_table_reads_only_its_allowlist(files, tmp_path):
    """An extra column in the export never reaches a claim."""
    extra = tmp_path / "extra.csv"
    lines = TABLE.splitlines()
    extra.write_text("\n".join([lines[0] + ",email"] + [ln + ",someone@example.org"
                                                        for ln in lines[1:]]) + "\n")
    claims = IM.read_wsprsonde_table(extra)
    assert not any("example.org" in c.value for c in claims)


def test_table_with_a_byte_order_mark(files, tmp_path):
    """Windows PowerShell's ``>`` writes one; the first column must still be found."""
    bom = tmp_path / "bom.csv"
    bom.write_text(TABLE, encoding="utf-8-sig")
    assert IM.read_wsprsonde_table(bom)


def test_table_frequency_in_the_wrong_unit_is_a_problem_not_a_guess(tmp_path):
    """The real table has a 12 m row in Hz (24926049.92); it is reported, not fixed."""
    table = tmp_path / "t.csv"
    table.write_text(TABLE.replace("14.097050000", "14097050.00"))
    claims = IM.read_wsprsonde_table(table)
    assert _facts(claims, "N0CALL/1", "offset_hz") == []
    (problem,) = [d for d in IM.compare(claims, AS_OF) if d.kind == "problem"]
    assert problem.match_key == "N0CALL/1"
    assert "14097050.00" in problem.values["B"][0]


def test_table_gives_the_transmit_frequency_per_band(files):
    claims = IM.read_wsprsonde_table(files["table.csv"])
    freqs = [(c.band, c.value) for c in claims
             if c.match_key == "N0CALL" and c.fact == "tx_frequency_hz"]
    assert freqs == [("14", "14097035.935"), ("7", "7040036.000")]


def test_table_missing_column_is_an_error(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("tx_call,freq\nN0CALL,14.0970\n")
    with pytest.raises(ValueError, match="no column"):
        IM.read_wsprsonde_table(bad)


# ---- source C -------------------------------------------------------------


def test_assignments_take_off_1400_and_name_the_mode(files):
    claims = IM.read_assignments(files["assignments.tsv"], "2026-12-08")
    assert _facts(claims, "N0CALL", "offset_hz") == ["36"]
    assert _facts(claims, "N0CALL", "mode") == ["FST4W"]


def test_assignments_skip_headers_slots_and_frequency_lines(files):
    claims = IM.read_assignments(files["assignments.tsv"])
    assert {c.match_key for c in claims} == {"N0CALL", "N0CALL/1", "N0CALL/3"}


def test_assignments_keep_both_rows_of_a_two_mode_callsign(files):
    claims = IM.read_assignments(files["assignments.tsv"])
    assert _facts(claims, "N0CALL/3", "offset_hz") == ["90", "120"]


def test_assignments_never_read_the_note_column(files):
    claims = IM.read_assignments(files["assignments.tsv"])
    assert not any("NAME" in c.value or "NAME" in c.source_ref for c in claims)


def test_assignments_layout_rows_raise_no_problem(files):
    """Headers, blank rows, empty slots and frequency lines are skipped silently."""
    claims = IM.read_assignments(files["assignments.tsv"])
    assert not [c for c in claims if c.fact == "problem"]


@pytest.mark.parametrize("row, expect", [
    ("N0CALL\tJT9\t1450\tA PERSON'S NAME\t", "unknown mode 'JT9'"),
    ("N0CALL\tWSPR\t\tA PERSON'S NAME\t", "no offset from 1400 to 1600"),
    ("N0CALL\tWSPR\t1650\tA PERSON'S NAME\t", "no offset from 1400 to 1600"),
    ("N0 CALL\tFST4W-120\t1450\tA PERSON'S NAME\t", "is not a callsign"),
    ("\tWSPR\t1450\tA PERSON'S NAME\t", "is not a callsign"),
])
def test_assignments_near_misses_are_problems(tmp_path, row, expect):
    """A row that looks like an assignment but does not read as one is reported."""
    path = tmp_path / "a.tsv"
    path.write_text(ASSIGNMENTS + row + "\n")
    problems = [c for c in IM.read_assignments(path) if c.fact == "problem"]
    assert len(problems) == 1
    assert expect in problems[0].value
    assert "PERSON" not in problems[0].value   # the note column is never quoted


def test_assignment_problems_reach_the_report(files, tmp_path):
    path = tmp_path / "a.tsv"
    path.write_text(ASSIGNMENTS + "N0CALL/4\tWSPR\t\t\n")
    claims = IM.registry_claims(files["stations.csv"]) + IM.read_assignments(path)
    report = IM.compare(claims, AS_OF)
    (problem,) = [d for d in report if d.kind == "problem"]
    assert problem.match_key == "N0CALL/4"
    assert problem.refs == {"C": ["line 10"]}
    # The unreadable row is not also reported as a callsign missing from the registry.
    assert not [d for d in report if d.match_key == "N0CALL/4" and d.kind == "missing"]


def test_assignments_frequency_line_gives_one_claim_per_band(files):
    """The band comes from the frequency itself; values are kept to 1 mHz."""
    claims = IM.read_assignments(files["assignments.tsv"], "2026-12-08")
    freqs = [(c.band, c.value, c.source_ref) for c in claims
             if c.match_key == "N0CALL" and c.fact == "tx_frequency_hz"]
    assert freqs == [("3", "3570035.976", "line 4"), ("7", "7040036.000", "line 4")]


def test_assignments_frequency_line_skips_blank_rows_and_ignores_columns(tmp_path):
    """Paul's real layout: a blank row between, the first band in the first column, 6 m."""
    path = tmp_path / "a.tsv"
    path.write_text("N0CALL\tFST4W-120\t1435\t\n\n"
                    "1,838,035.000000\t50,294,434.290000\t\n")
    claims = [c for c in IM.read_assignments(path) if c.fact == "tx_frequency_hz"]
    assert [(c.match_key, c.band) for c in claims] == [("N0CALL", "1"), ("N0CALL", "50")]


@pytest.mark.parametrize("text, expect", [
    ("\t3,570,035.975610\t\n", "no assignment row above"),
    ("N0CALL\tWSPR\t1450\t\n\t9,000,000.000000\t\n", "not in a WSPR window"),
    ("N0CALL\tWSPR\t1450\t\n1530\t\n\t3,570,050.000000\t\n", "no assignment row above"),
])
def test_assignments_stray_frequency_lines_are_problems(tmp_path, text, expect):
    path = tmp_path / "a.tsv"
    path.write_text(text)
    problems = [c for c in IM.read_assignments(path) if c.fact == "problem"]
    assert len(problems) == 1 and expect in problems[0].value


def test_assignments_comma_separated(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("call,mode,offset\nN0CALL,WSPR,1450\n")
    assert _facts(IM.read_assignments(path), "N0CALL", "offset_hz") == ["50"]


# ---- registry and comparison ---------------------------------------------


def test_registry_never_reads_notes(files):
    claims = IM.registry_claims(files["stations.csv"])
    assert not any("NAME" in c.value for c in claims)


def _report(files):
    claims = (IM.registry_claims(files["stations.csv"])
              + IM.read_wsprsonde_table(files["table.csv"])
              + IM.read_assignments(files["assignments.tsv"]))
    return {(d.match_key, d.fact): d for d in IM.compare(claims, AS_OF)}


def test_sub_hertz_differences_agree_and_coarser_locators_agree(files):
    """N0CALL: 35.935 and 36 are one offset; FN20 is a coarser FN20aa."""
    report = _report(files)
    assert ("N0CALL", "offset_hz") not in report
    assert ("N0CALL", "locator") not in report


def test_whole_hertz_and_mode_disagreements_are_reported(files, tmp_path):
    table = tmp_path / "t.csv"
    table.write_text(TABLE.replace("14.097035935", "14.097035000"))
    claims = (IM.registry_claims(files["stations.csv"]) + IM.read_wsprsonde_table(table))
    report = {(d.match_key, d.fact): d for d in IM.compare(claims, AS_OF)}
    d = report[("N0CALL", "offset_hz")]
    assert d.kind == "differ"
    assert d.values["B"] == ["35", "36"]
    assert d.values["registry"] == ["36"]


def test_a_callsign_missing_from_a_source_is_reported(files):
    report = _report(files)
    missing = report[("N0CALL/3", "")]
    assert missing.kind == "missing"
    assert missing.values == {"B": ["absent"], "C": ["present"], "registry": ["absent"]}


def test_retired_units_and_ended_rows_drop_out(files):
    """N0CALL/2 ended in 2025 in both the table and the registry."""
    assert not any(key == "N0CALL/2" for key, _ in _report(files))


def test_one_callsign_on_two_offsets_is_not_resolved(files):
    """The importer must not guess which unit is which; both values are listed."""
    d = _report(files)[("N0CALL/3", "offset_hz")]
    assert d.values["C"] == ["90", "120"]


def test_report_csv_has_a_column_per_source(files):
    out = io.StringIO()
    claims = IM.registry_claims(files["stations.csv"]) + IM.read_assignments(
        files["assignments.tsv"])
    IM.write_report(IM.compare(claims, AS_OF), ["registry", "C"], out)
    header = out.getvalue().splitlines()[0]
    assert header == "callsign,fact,band,kind,registry,C,registry_refs,C_refs"


def test_main_writes_the_report(files, tmp_path, capsys):
    out = tmp_path / "report.csv"
    IM.main(["--stations", str(files["stations.csv"]), "--table", str(files["table.csv"]),
             "--assignments", str(files["assignments.tsv"]), "--as-of", "2026-12-08",
             "--out", str(out)])
    assert out.read_text().startswith("callsign,fact,band,kind,registry,B,C,")
    assert "disagreement(s) across registry, B, C" in capsys.readouterr().err


# ---- transmit frequencies and channels -------------------------------------


def _claims(files, table_text=TABLE, tmp_path=None):
    table = files["table.csv"]
    if table_text is not TABLE:
        table = tmp_path / "t.csv"
        table.write_text(table_text)
    return (IM.registry_claims(files["stations.csv"]) + IM.read_wsprsonde_table(table, "2026-12-08")
            + IM.read_assignments(files["assignments.tsv"], "2026-12-08"))


def test_same_channel_different_frequency_is_reported_per_band(files, tmp_path):
    claims = _claims(files, TABLE.replace("7.040036000", "7.040035900"), tmp_path)
    (d,) = [d for d in IM.compare(claims, AS_OF) if d.fact == "tx_frequency_hz"]
    assert (d.match_key, d.band, d.kind) == ("N0CALL", "7", "differ")
    assert d.values["B"] == ["7040035.900"] and d.values["C"] == ["7040036.000"]


def test_frequencies_agreeing_to_the_millihertz_are_not_reported(files):
    assert not [d for d in IM.compare(_claims(files), AS_OF) if d.fact == "tx_frequency_hz"]


def test_a_different_offset_is_not_reported_again_per_band(files, tmp_path):
    """60 Hz against 36 Hz is the offset disagreement, already reported once."""
    claims = _claims(files, TABLE.replace("7.040036000", "7.040060000"), tmp_path)
    assert not [d for d in IM.compare(claims, AS_OF) if d.fact == "tx_frequency_hz"]


def _units(files):
    from wsprsonde import stations
    return stations.load(files["stations.csv"])


def test_channels_from_agreeing_and_single_sources(files):
    rows, issues = IM.channel_candidates(_claims(files), _units(files), AS_OF)
    mine = {r["band_mhz"]: r for r in rows if r["station_id"] == "N0CALL-FN20aa"}
    assert sorted(mine, key=int) == ["3", "7", "14"]
    assert mine["7"]["sources"] == ("G3ZIL wsprsonde table 2026-12-08; "
                                    "WB6CXC assignment table 2026-12-08")
    assert mine["3"]["tx_frequency_hz"] == "3570035.976"
    assert mine["14"]["sources"].startswith("G3ZIL")
    assert all(r["enabled"] == "yes" and r["nominal_offset_hz"] == "" for r in rows)


def test_channels_leave_out_disagreements_and_unknown_callsigns(files, tmp_path):
    text = (TABLE.replace("7.040036000", "7.040035900")
            + "N0CALL/9,FN20,3,14.097090000,GPSDO,20,2026-01-01 00:00:00,2099-01-01 00:00:00,3\n")
    rows, issues = IM.channel_candidates(_claims(files, text, tmp_path), _units(files), AS_OF)
    assert not [r for r in rows if r["station_id"] == "N0CALL-FN20aa" and r["band_mhz"] == "7"]
    assert any("N0CALL-FN20aa 7 MHz: sources differ" in i for i in issues)
    # N0CALL/9 is in the table only: no unit, so no rows and one line saying so.
    assert ("N0CALL/9: 1 frequency (B) and no current registry unit with this callsign"
            in issues)


def test_channels_never_guess_between_two_units_on_one_call(files, tmp_path):
    stations_csv = tmp_path / "s.csv"
    stations_csv.write_text(STATIONS + STATIONS.splitlines()[1].replace(
        "N0CALL-FN20aa,N0CALL-FN20aa", "N0CALL-FN20aa-2,N0CALL-FN20aa") + "\n")
    from wsprsonde import stations
    rows, issues = IM.channel_candidates(_claims(files), stations.load(stations_csv), AS_OF)
    assert not [r for r in rows if r["station_id"].startswith("N0CALL-FN20aa")]
    assert any("fits N0CALL-FN20aa, N0CALL-FN20aa-2: assign it by hand" in i for i in issues)


def test_channels_flag_more_bands_than_a_ws8_has(files, tmp_path):
    text = TABLE + "".join(
        f"N0CALL,FN20,3,{(base + 36) / 1e6:.9f},GPSDO,0,2026-01-01 00:00:00,"
        "2099-01-01 00:00:00,3\n"
        for band, base in IM.BAND_BASE_HZ.items() if band not in (3, 7, 14))
    rows, issues = IM.channel_candidates(_claims(files, text, tmp_path), _units(files), AS_OF)
    assert len([r for r in rows if r["station_id"] == "N0CALL-FN20aa"]) == 11
    assert any("N0CALL-FN20aa: 11 bands, more than" in i for i in issues)


def test_main_writes_channel_candidates(files, tmp_path, capsys):
    out = tmp_path / "channels.csv"
    IM.main(["--stations", str(files["stations.csv"]), "--table", str(files["table.csv"]),
             "--assignments", str(files["assignments.tsv"]), "--as-of", "2026-12-08",
             "--out", str(tmp_path / "r.csv"), "--channels-out", str(out)])
    lines = out.read_text().splitlines()
    assert lines[0] == ",".join(IM.CHANNEL_COLUMNS)
    assert any(line.startswith("N0CALL-FN20aa,7,yes,7040036.000,,") for line in lines)
    assert "channel row(s)" in capsys.readouterr().err

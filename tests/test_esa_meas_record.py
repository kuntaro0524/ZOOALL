"""SQLite integration checks for the ESA result record."""

import logging
import runpy
import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

import pytest


ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT), str(ROOT / "Libs"), *sys.path]):
    from ESA import ESA
    # SQLite tests do not process images or initialize the beamline.
    with patch.dict(sys.modules, {"cv2": ModuleType("cv2")}):
        from ZooNavigator import ZooNavigator


def columns(db_path):
    with sqlite3.connect(db_path) as con:
        return {row[1] for row in con.execute("PRAGMA table_info(ESA)")}


def test_new_database_has_empty_meas_record(tmp_path, monkeypatch):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db_path = tmp_path / "new.db"
    esa = ESA(str(db_path))
    monkeypatch.setattr(esa, "readCSV", lambda _: [[0] * 37])

    esa.makeTable("unused.csv")

    assert "meas_record" in columns(db_path)
    with sqlite3.connect(db_path) as con:
        assert con.execute("SELECT count(*), meas_record FROM ESA").fetchone() == (1, "")


def test_legacy_database_adds_only_column_and_preserves_old_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE ESA(o_index INT, isDone INT, flux FLOAT)")
        con.executemany("INSERT INTO ESA VALUES (?, ?, ?)", [(0, 3002, 1.2), (1, 0, 2.3)])

    esa = ESA(str(db_path))
    esa.makeTable("unused.csv")
    assert columns(db_path) == {"o_index", "isDone", "flux", "meas_record"}
    with sqlite3.connect(db_path) as con:
        rows = con.execute("SELECT o_index,isDone,flux,meas_record FROM ESA ORDER BY o_index").fetchall()
    assert rows == [(0, 3002, 1.2, ""), (1, 0, 2.3, "")]
    assert esa.updateValueAt(1, "meas_record", "O'Brien: no crystal found")
    with sqlite3.connect(db_path) as con:
        assert con.execute("SELECT meas_record FROM ESA WHERE o_index=1").fetchone() == ("O'Brien: no crystal found",)


def test_navigator_records_success_and_error_as_text(tmp_path, monkeypatch):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db_path = tmp_path / "results.db"
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE ESA(o_index INT, isDone INT)")
        con.executemany("INSERT INTO ESA VALUES (?, 0)", [(0,), (1,)])

    navigator = object.__new__(ZooNavigator)
    navigator.isECHA = False
    navigator.esa = ESA(str(db_path))
    navigator.updateDBinfo({"o_index": 0}, "isDone", 1)
    navigator.updateDBinfo({"o_index": 1}, "isDone", 3002)
    navigator.updateDBinfo({"o_index": 1}, "meas_record", 3002)

    with sqlite3.connect(db_path) as con:
        rows = con.execute("SELECT isDone,meas_record FROM ESA ORDER BY o_index").fetchall()
    assert rows == [(1, "Success"), (3002, "No crystal found for data collection")]


def test_database_error_logs_reason_without_changing_other_columns(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db_path = tmp_path / "invalid.db"
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE ESA(o_index INT, isDone INT)")
        con.execute("INSERT INTO ESA VALUES (0, 0)")

    esa = ESA(str(db_path))
    with caplog.at_level(logging.ERROR, logger="ZOO.ESA"):
        assert esa.updateValueAt(0, "missing_column", "text") is False

    assert "Unknown ESA column: missing_column" in caplog.text
    with sqlite3.connect(db_path) as con:
        assert con.execute("SELECT isDone FROM ESA").fetchone() == (0,)


def test_echa_receives_numeric_done_and_text_record():
    class FakeECHA:
        def __init__(self):
            self.done = []
            self.results = []

        def setDone(self, *args):
            self.done.append(args)
            return True

        def postResult(self, *args):
            self.results.append(args)

    navigator = object.__new__(ZooNavigator)
    navigator.isECHA = True
    navigator.echa_esa = FakeECHA()
    navigator.logger = __import__("logging").getLogger("test-echa")
    navigator.updateDBinfo({"p_index": 2, "zoo_samplepin_id": 7}, "isDone", 3002)

    assert navigator.echa_esa.done == [(2, 7, 3002)]
    assert navigator.echa_esa.results == [(7, {"data": [{"meas_record": "No crystal found for data collection"}]})]


def test_failed_done_update_does_not_write_meas_record():
    class FailingESA:
        def __init__(self):
            self.calls = []

        def updateValueAt(self, *args):
            self.calls.append(args)
            return False

    navigator = object.__new__(ZooNavigator)
    navigator.isECHA = False
    navigator.esa = FailingESA()
    navigator.logger = Mock()
    assert navigator.updateDBinfo({"o_index": 3}, "isDone", 3002) is False
    navigator.logger.error.assert_called_once()

    assert navigator.esa.calls == [(3, "isDone", 3002)]


def test_beam_dump_does_not_repeat_a_failed_or_successful_sqlite_update():
    navigator = object.__new__(ZooNavigator)
    navigator.isECHA = False
    navigator.logger = Mock()
    for accepted in (False, True):
        navigator.esa = Mock()
        navigator.esa.updateValueAt.return_value = accepted
        navigator.recordBeamDumpFailure({"o_index": 7}, "raster_scan", "ready")

        writes = [call.args for call in navigator.esa.updateValueAt.call_args_list]
        assert writes[0] == (7, "isDone", 4001)
        assert [w for w in writes if w[1] == "meas_record"] == (
            [(7, "meas_record", "Beam dump recovered")] if accepted else []
        )
        assert writes[-1][1] == "log_beam_dump"


@pytest.mark.parametrize("script, before, after", [
    ("mod_db.py", "15", ("helical", "15")),
    ("mod_mode_wedge_ncrystals.py", "15", ("helical", "15")),
    ("mod_db_puckID.py", "15", ("single", "015")),
    ("mod_puckid.py", "A-01", ("single", "A01")),
])
def test_db_tools_store_plain_strings(tmp_path, monkeypatch, script, before, after):
    db = tmp_path / "tools.db"
    with sqlite3.connect(db) as con:
        con.execute("""CREATE TABLE ESA(
            o_index INT, mode TEXT, puckid TEXT, pinid INT, isDone INT, isMount INT,
            ds_vbeam REAL, ds_hbeam REAL, hebi_att REAL, total_osc REAL, maxhits INT,
            raster_vbeam REAL, raster_hbeam REAL)""")
        con.execute("INSERT INTO ESA VALUES (0, 'single', ?, 1, 0, 0, 1, 1, 0, 90, 1, 1, 1)", (before,))

    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT / "Libs"))
    monkeypatch.setattr(sys, "argv", [script, str(db)])
    runpy.run_path(str(ROOT / "Libs" / script), run_name="__main__")
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT mode, puckid FROM ESA").fetchone() == after


def test_update_requires_one_matching_row(tmp_path, monkeypatch):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db = tmp_path / "invalid-index.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE ESA(o_index INT, isDone INT)")
        con.executemany("INSERT INTO ESA VALUES (?, 0)", [(0,), (0,)])
    esa = ESA(str(db))
    for index in (9, 0):
        assert esa.updateValueAt(index, "isDone", 1) is False
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT isDone FROM ESA").fetchall() == [(0,), (0,)]


def test_failed_description_keeps_saved_code(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ZOOCONFIGPATH", str(tmp_path))
    db = tmp_path / "rejected-description.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE ESA(o_index INT, isDone INT, meas_record TEXT)")
        con.execute("INSERT INTO ESA VALUES (0, 0, '')")
        con.execute("""CREATE TRIGGER reject_text BEFORE UPDATE OF meas_record ON ESA
                     BEGIN SELECT RAISE(ABORT, 'description rejected'); END;""")
    nav = object.__new__(ZooNavigator)
    nav.logger = logging.getLogger("ZOO")
    nav.isECHA = False
    nav.esa = ESA(str(db))

    assert nav.updateDBinfo({"o_index": 0}, "isDone", 1)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT isDone, meas_record FROM ESA").fetchone() == (1, "")
    assert "description rejected" in caplog.text
    assert "isDone=1" in caplog.text

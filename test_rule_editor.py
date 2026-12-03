"""Headless tests for the generic SQLite rule editor."""

import os
import sqlite3
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from sql_rule_editor import ColumnSpec, SqlRuleEditor, SqliteRuleModel  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(
        """
        CREATE TABLE calculatie_regel (
            id INTEGER PRIMARY KEY,
            volgnr INTEGER,
            omschrijving TEXT,
            eenheid TEXT DEFAULT 'st',
            aantal REAL DEFAULT 0,
            prijs REAL DEFAULT 0,
            korting_pct REAL DEFAULT 0
        );
        CREATE TABLE zonder_rowid (
            code TEXT PRIMARY KEY,
            omschrijving TEXT,
            bedrag REAL
        ) WITHOUT ROWID;
        INSERT INTO calculatie_regel (volgnr, omschrijving, eenheid, aantal, prijs, korting_pct)
        VALUES (10, 'Sloop', 'st', 1, 100.0, 0),
               (20, 'Metselwerk', 'm', 10, 50.0, 10);
        INSERT INTO zonder_rowid VALUES ('A', 'Alpha', 1.5);
        """
    )
    c.commit()
    yield c
    c.close()


SPECS = [
    ColumnSpec(name="volgnr", width=60),
    ColumnSpec(name="omschrijving"),
    ColumnSpec(name="eenheid", choices=["st", "m", "m2"]),
    ColumnSpec(name="aantal", number_format=",.2f"),
    ColumnSpec(name="prijs", number_format=",.2f"),
    ColumnSpec(
        name="regeltotaal",
        formula="round(aantal * prijs * (1 - korting_pct / 100), 2)",
        number_format=",.2f",
    ),
]


def test_load_and_computed(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS)
    assert model.rowCount() == 2
    tot = model.index(1, 5)
    assert tot.data() == "450.00"  # 10 * 50 * 0.9
    assert model.totals()["regeltotaal"] == 550.0


def test_autodetect_columns(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel")
    assert [s.name for s in model.specs] == [
        "id", "volgnr", "omschrijving", "eenheid", "aantal", "prijs", "korting_pct",
    ]


def test_edit_persists(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS)
    assert model.setData(model.index(0, 3), 3)
    assert conn.execute("SELECT aantal FROM calculatie_regel WHERE id = 1").fetchone()[0] == 3
    assert model.value_at(0, "regeltotaal") == 300.0


def test_add_duplicate_delete(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS)
    model.add_row()
    assert model.rowCount() == 3
    dup = model.duplicate_row(0)
    assert dup >= 0
    assert model.rowCount() == 4
    assert model.value_at(dup, "omschrijving") == "Sloop"
    model.delete_rows([dup])
    assert model.rowCount() == 3
    assert conn.execute("SELECT COUNT(*) FROM calculatie_regel").fetchone()[0] == 3


def test_quick_filter(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS)
    model.set_quick_filter("metsel")
    assert model.rowCount() == 1
    assert model.value_at(0, "omschrijving") == "Metselwerk"
    model.set_quick_filter("")
    assert model.rowCount() == 2


def test_base_filter(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS,
                            where="aantal >= ?", params=(10,))
    assert model.rowCount() == 1


def test_sorting(conn, qapp):
    model = SqliteRuleModel(conn, "calculatie_regel", SPECS)
    model.sort(0, Qt.SortOrder.DescendingOrder)
    assert model.value_at(0, "volgnr") == 20
    model.sort(5, Qt.SortOrder.AscendingOrder)
    assert model.value_at(0, "omschrijving") == "Sloop"


def test_without_rowid(conn, qapp):
    model = SqliteRuleModel(conn, "zonder_rowid")
    assert model.rowCount() == 1
    assert model.setData(model.index(0, 2), 2.5)
    assert conn.execute("SELECT bedrag FROM zonder_rowid WHERE code = 'A'").fetchone()[0] == 2.5
    model.add_row()
    assert model.rowCount() == 1
    assert model.duplicate_row(0) == -1
    assert model.rowCount() == 1
    model.delete_rows([0])
    assert model.rowCount() == 0
    assert conn.execute("SELECT COUNT(*) FROM zonder_rowid").fetchone()[0] == 0


def test_widget_end_to_end(conn, qapp):
    editor = SqlRuleEditor(conn, "calculatie_regel", SPECS, order_by="volgnr")
    totals_seen = []
    editor.totalsChanged.connect(lambda t: totals_seen.append(t))
    editor.add_row()
    n = editor.model.rowCount()
    assert n == 3
    assert totals_seen
    assert editor.model.totals()["regeltotaal"] >= 550.0
    editor.set_readonly(True)
    editor.add_row()
    assert editor.model.rowCount() == 3


def test_unknown_table_raises(conn, qapp):
    with pytest.raises(ValueError):
        SqliteRuleModel(conn, "bestaat_niet")

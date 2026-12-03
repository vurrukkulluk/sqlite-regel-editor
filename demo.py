"""Demo: Syntess-style calculatie rule editor over SQLite.

Creates a small demo database (calculatie + calculatie_regel + medewerkers) and
shows two editors in tabs:

1. Calculatieregels   - a fully configured rule editor (labels, comboboxes,
                        computed 'regeltotaal' column, totals footer).
2. Medewerkers (auto) - the same widget with zero configuration, proving it
                        works on an arbitrary SQLite table by introspection.

Run:  python demo.py
"""

import sqlite3
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTabWidget,
)

from sql_rule_editor import ColumnSpec, SqlRuleEditor

DB = ":memory:"

SCHEMA = """
CREATE TABLE calculatie (
    id INTEGER PRIMARY KEY,
    calculatienr TEXT,
    omschrijving TEXT
);

CREATE TABLE calculatie_regel (
    id INTEGER PRIMARY KEY,
    calculatie_id INTEGER REFERENCES calculatie(id),
    volgnr INTEGER DEFAULT 10,
    code TEXT,
    omschrijving TEXT,
    eenheid TEXT DEFAULT 'st',
    aantal REAL DEFAULT 0,
    prijs REAL DEFAULT 0,
    korting_pct REAL DEFAULT 0
);

CREATE TABLE medewerker (
    id INTEGER PRIMARY KEY,
    naam TEXT,
    functie TEXT,
    uurloon REAL DEFAULT 0,
    uren_per_week REAL DEFAULT 0
);
"""

DATA = [
    "INSERT INTO calculatie VALUES (1, 'CAL-2024-001', 'Renovatie villa Bosweg 12')",
    "INSERT INTO calculatie_regel (calculatie_id, volgnr, code, omschrijving, eenheid, aantal, prijs, korting_pct) VALUES"
    " (1, 10, 'SLOOP', 'Sloop uitbouw', 'st', 1, 3450.00, 0)",
    "INSERT INTO calculatie_regel (calculatie_id, volgnr, code, omschrijving, eenheid, aantal, prijs, korting_pct) VALUES"
    " (1, 20, 'METS', 'Metselwerk buitenriol', 'm', 18.5, 52.75, 5)",
    "INSERT INTO calculatie_regel (calculatie_id, volgnr, code, omschrijving, eenheid, aantal, prijs, korting_pct) VALUES"
    " (1, 30, 'DAK', 'Dakpannen vervangen', 'm2', 96, 68.00, 0)",
    "INSERT INTO calculatie_regel (calculatie_id, volgnr, code, omschrijving, eenheid, aantal, prijs, korting_pct) VALUES"
    " (1, 40, 'UUR', 'Voorrijkosten', 'uur', 2, 65.00, 10)",
    "INSERT INTO medewerker VALUES (1, 'J. de Vries', 'Timmerman', 38.50, 40)",
    "INSERT INTO medewerker VALUES (2, 'A. Jansen', 'Struktuurmonteur', 42.00, 36)",
]


def make_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB)
    conn.executescript(SCHEMA)
    for stmt in DATA:
        conn.execute(stmt)
    conn.commit()
    return conn


def calculatie_editor(conn: sqlite3.Connection) -> SqlRuleEditor:
    return SqlRuleEditor(
        conn,
        "calculatie_regel",
        columns=[
            ColumnSpec(name="volgnr", header="Volgnr", width=60, default=10),
            ColumnSpec(name="code", header="Code", width=90),
            ColumnSpec(name="omschrijving", header="Omschrijving", stretch=True),
            ColumnSpec(
                name="eenheid",
                header="Eenheid",
                width=80,
                choices=["st", "m", "m2", "m3", "uur", "kg", "som"],
            ),
            ColumnSpec(
                name="aantal",
                header="Aantal",
                width=90,
                number_format=",.2f",
                default=0,
                align=Qt.AlignmentFlag.AlignRight,
            ),
            ColumnSpec(
                name="prijs",
                header="Prijs",
                width=100,
                number_format=",.2f",
                default=0,
                align=Qt.AlignmentFlag.AlignRight,
            ),
            ColumnSpec(
                name="korting_pct",
                header="Korting %",
                width=80,
                number_format=",.0f",
                default=0,
                align=Qt.AlignmentFlag.AlignRight,
            ),
            ColumnSpec(
                name="regeltotaal",
                header="Regeltotaal",
                width=110,
                formula="round(aantal * prijs * (1 - korting_pct / 100), 2)",
                number_format=",.2f",
                align=Qt.AlignmentFlag.AlignRight,
            ),
        ],
        where="calculatie_id = ?",
        params=(1,),
        order_by="volgnr",
        title="Calculatie CAL-2024-001 — Renovatie villa Bosweg 12",
    )


def medewerker_editor(conn: sqlite3.Connection) -> SqlRuleEditor:
    return SqlRuleEditor(
        conn,
        "medewerker",
        columns=[
            "naam",
            "functie",
            ColumnSpec(name="uurloon", number_format=",.2f"),
            ColumnSpec(name="uren_per_week", number_format=",.0f"),
            ColumnSpec(
                name="weekkosten",
                header="Weekkosten",
                formula="round(uurloon * uren_per_week, 2)",
                number_format=",.2f",
            ),
        ],
        order_by="naam",
        title="Medewerkers (minimale configuratie)",
    )


class DemoWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Regel editor demo — Syntess-stijl, SQLite")
        self.resize(1000, 560)

        conn = make_connection()
        tabs = QTabWidget(self)
        tabs.addTab(calculatie_editor(conn), "Calculatieregels")
        tabs.addTab(medewerker_editor(conn), "Medewerkers (auto-detect)")
        self.setCentralWidget(tabs)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DemoWindow()
    window.show()
    sys.exit(app.exec())

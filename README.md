# `SqlRuleEditor` — Syntess-stijl regel editor voor willekeurige SQLite-tabellen

A PySide6 (Qt 6) widget that mimics the line/rule editor ("regel editor") used for
calculatieregels in Syntess Aview, but fully generic: point it at **any SQLite table**
and it builds an editable grid from the schema, with toolbar, computed columns,
combobox editors, quick filter, sorting and a totals footer.

![Calculatieregels](screenshot_calculatie.png)

## Files

| File | Purpose |
|---|---|
| `sql_rule_editor.py` | The widget + model (only dependency: PySide6) |
| `demo.py` | Demo window: calculatieregels + a zero-config editor on an arbitrary table |
| `test_rule_editor.py` | Headless pytest suite (10 tests, `QT_QPA_PLATFORM=offscreen`) |

## Install

```bash
pip install PySide6
```

## Quick start

```python
import sqlite3
from PySide6.QtWidgets import QApplication
from sql_rule_editor import ColumnSpec, SqlRuleEditor
from PySide6.QtCore import Qt

conn = sqlite3.connect("project.db")

app = QApplication([])
editor = SqlRuleEditor(
    conn,
    "calculatie_regel",
    columns=[
        "volgnr",                                        # plain column
        ColumnSpec(name="omschrijving", header="Omschrijving", stretch=True),
        ColumnSpec(name="eenheid", choices=["st", "m", "m2", "uur", "som"]),
        ColumnSpec(name="aantal", number_format=",.2f", align=Qt.AlignmentFlag.AlignRight),
        ColumnSpec(name="prijs", number_format=",.2f", align=Qt.AlignmentFlag.AlignRight),
        ColumnSpec(                                      # computed, not stored in DB
            name="regeltotaal",
            header="Regeltotaal",
            formula="round(aantal * prijs * (1 - korting_pct / 100), 2)",
            number_format=",.2f",
        ),
    ],
    where="calculatie_id = ?",   # any WHERE clause, parameterised
    params=(1,),
    order_by="volgnr",
    title="Calculatie CAL-2024-001",
)
editor.resize(1000, 500)
editor.show()
app.exec()
```

### Zero configuration

```python
editor = SqlRuleEditor(conn, "klant")   # grid built from PRAGMA table_info()
```

## What it does

- **Toolbar** — `Nieuwe regel` (Ctrl+Ins), `Invoegen` (Shift+Ins, above current row),
  `Dupliceren` (Ctrl+D), `Verwijderen` (Ctrl+Del), `Vernieuwen` (F5) and a live
  text filter (LIKE over all text columns, combined with your own `where`).
- **Grid** — click headers to sort (SQL `ORDER BY` for real columns, in-memory for
  computed ones), Enter moves down, combobox editors for `choices` columns,
  alternating row colours, multi-row selection.
- **Computed columns** — `formula` expressions over the row's columns, e.g.
  `"aantal * prijs"`; safe restricted eval (`math`, `round`, `min`, `max`, …
  available). Not stored in the database.
- **Totals footer** — sums of all numeric and computed columns, formatted per
  column, plus a row count.
- **Persistence** — every edit is an immediate parameterised `UPDATE ... WHERE
  <rowid/pk> = ?` on your connection (works with file or `:memory:` databases);
  the connection commits after each statement. Databases are never created or
  dropped by the widget.
- **Table shapes** — rowid tables, `INTEGER PRIMARY KEY`, multi-column primary
  keys and `WITHOUT ROWID` tables (read/delete on those; new rows need a
  default-able primary key).

## `ColumnSpec` options

| Option | Meaning |
|---|---|
| `name` | Column name (required; may also be a computed name) |
| `header` | Header label (defaults to column name) |
| `width` / `stretch` | Fixed width / stretch section |
| `editable` | Set `False` to make a real column read-only |
| `default` | Value for new rows (None → SQLite column default) |
| `choices` | List of values → combobox editor |
| `formula` | Computed column expression |
| `number_format` | Python format spec, e.g. `",.2f"` |
| `align` | `Qt.AlignmentFlag.AlignLeft/Right/Center` |
| `tooltip` | Header tooltip (reserved) |

## API

```python
editor.add_row()            # append
editor.insert_row()         # insert above current row
editor.duplicate_row()
editor.delete_selected()    # confirm_delete=True asks first
editor.refresh()
editor.set_readonly(True)
editor.set_base_filter("calculatie_id = ?", (2,))
editor.model.totals()       # {column: sum}

editor.rowsChanged.connect(...)      # Signal()
editor.totalsChanged.connect(...)    # Signal(dict)
```

## Tests

```bash
QT_QPA_PLATFORM=offscreen python -m pytest test_rule_editor.py -q
```

"""Generic "regel editor" widget for Syntess-style calculation lines on any SQLite table.

The widget mimics the line/rule editor used for calculatieregels in Syntess Aview:
a toolbar (new / insert / duplicate / delete / refresh / filter), an editable grid
and a totals footer with column sums. It is fully generic: point it at any SQLite
table and it builds the grid from the table schema, with optional per-column specs
for labels, defaults, combobox choices, number formats and computed columns.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QStyledItemDelegate,
    QTableView,
    QToolBar,
    QVBoxLayout,
    QWidget,
)


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


_SAFE_FUNCS = {
    "round": round,
    "abs": abs,
    "min": min,
    "max": max,
    "sum": sum,
    "len": len,
    "math": math,
}


def eval_formula(expr: str, row: Dict[str, Any]) -> Any:
    """Evaluate a column formula against a row dict. Returns None on failure."""
    env = {k: (0 if v is None else v) for k, v in row.items() if k != "__rid"}
    try:
        return eval(expr, {"__builtins__": {}}, {**_SAFE_FUNCS, **env})
    except Exception:
        return None


@dataclass
class ColumnSpec:
    """Per-column configuration. Only ``name`` is required.

    formula: expression over the other columns of the row, e.g. "aantal * prijs".
             Computed columns are display-only and not stored in the database.
    number_format: Python format spec applied to numeric values, e.g. ",.2f".
    choices: optional list of values rendered as a combobox editor.
    default: value used for new rows (None -> SQLite column default / NULL).
    """

    name: str
    header: str = ""
    width: int = 0
    stretch: bool = False
    editable: bool = True
    default: Any = None
    choices: Optional[Sequence[Any]] = None
    formula: str = ""
    number_format: str = ""
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft
    tooltip: str = ""

    @property
    def computed(self) -> bool:
        return bool(self.formula)


class SqliteRuleModel(QAbstractTableModel):
    """Table model over a SQLite table, with computed columns and totals."""

    error = Signal(str)
    rowsChanged = Signal()

    def __init__(
        self,
        connection: sqlite3.Connection,
        table: str,
        columns: Optional[Sequence[Any]] = None,
        where: str = "",
        params: Sequence[Any] = (),
        order_by: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._conn = connection
        self._table = table
        self._base_where = where
        self._params = tuple(params)
        self._order_by = order_by
        self._quick_filter = ""
        self._rows: List[Dict[str, Any]] = []
        self._rid_expr = "rowid"
        self._pk_cols: List[str] = []
        self._real_cols: List[str] = []
        self._specs: List[ColumnSpec] = []

        self._validate_table()
        self._introspect()
        self._build_specs(columns)
        self.reload()

    # ------------------------------------------------------------------ setup

    def _validate_table(self) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (self._table,),
        ).fetchone()
        if not row:
            raise ValueError(f"Table {self._table!r} does not exist")

    def _introspect(self) -> None:
        info = self._conn.execute(f"PRAGMA table_info({_quote(self._table)})").fetchall()
        self._pk_cols = [r[1] for r in info if r[5]]
        self._real_cols = [r[1] for r in info]
        try:
            self._conn.execute(f"SELECT rowid FROM {_quote(self._table)} LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            if not self._pk_cols:
                raise ValueError(
                    f"Table {self._table!r} has no rowid and no primary key"
                ) from None
            self._rid_expr = ", ".join(_quote(c) for c in self._pk_cols)

    def _build_specs(self, columns: Optional[Sequence[Any]]) -> None:
        if columns is None:
            self._specs = [ColumnSpec(name=c) for c in self._real_cols]
        else:
            for col in columns:
                if isinstance(col, str):
                    self._specs.append(ColumnSpec(name=col))
                elif isinstance(col, ColumnSpec):
                    self._specs.append(col)
                else:
                    self._specs.append(ColumnSpec(**col))
        for spec in self._specs:
            if spec.name not in self._real_cols and not spec.computed:
                raise ValueError(
                    f"Column {spec.name!r} does not exist in {self._table!r} and has no formula"
                )

    # ------------------------------------------------------------------ loading

    def _declared_type(self, column: str) -> str:
        row = self._conn.execute(
            f"SELECT type FROM pragma_table_info({_quote(self._table)}) WHERE name = ?",
            (column,),
        ).fetchone()
        return row[0] if row else ""

    def _effective_where(self) -> Tuple[str, Tuple[Any, ...]]:
        clauses: List[str] = []
        params: List[Any] = list(self._params)
        if self._base_where:
            clauses.append(f"({self._base_where})")
        term = self._quick_filter.strip()
        if term:
            text_cols = [
                s.name
                for s in self._specs
                if not s.computed
                and s.name not in self._pk_cols
                and self._declared_type(s.name).upper() in ("TEXT", "VARCHAR", "CHAR", "")
            ]
            if text_cols:
                like = " OR ".join(f"{_quote(c)} LIKE ?" for c in text_cols)
                clauses.append(f"({like})")
                params.extend([f"%{term}%"] * len(text_cols))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, tuple(params)

    def reload(self) -> None:
        where, params = self._effective_where()
        sql = f"SELECT {self._rid_expr} AS __rid, * FROM {_quote(self._table)}{where}"
        if self._order_by:
            sql += f" ORDER BY {self._order_by}"
        cur = self._conn.execute(sql, params)
        names = [d[0] for d in cur.description]
        self.beginResetModel()
        self._rows = [dict(zip(names, r)) for r in cur.fetchall()]
        self.endResetModel()

    def set_quick_filter(self, text: str) -> None:
        self._quick_filter = text
        self.reload()

    def set_base_filter(self, where: str, params: Sequence[Any] = ()) -> None:
        self._base_where = where
        self._params = tuple(params)
        self.reload()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not 0 <= column < len(self._specs):
            return
        spec = self._specs[column]
        if spec.computed:
            def key(row: Dict[str, Any]) -> Tuple[bool, Any]:
                v = eval_formula(spec.formula, row)
                return (v is None, v)

            self._rows.sort(key=key, reverse=order == Qt.SortOrder.DescendingOrder)
            self.layoutChanged.emit()
            return
        direction = "ASC" if order == Qt.SortOrder.AscendingOrder else "DESC"
        self._order_by = f"{_quote(spec.name)} {direction}"
        self.reload()

    # ------------------------------------------------------------------ qt model

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._specs)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self._specs):
                return self._specs[section].header or self._specs[section].name
            return None
        return section + 1

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = (
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsEditable
        )
        if self._specs[index.column()].computed or self._specs[index.column()].name in self._pk_cols:
            flags &= ~Qt.ItemFlag.ItemIsEditable
        return flags

    def _cell(self, row_idx: int, spec: ColumnSpec, role: int) -> Any:
        row = self._rows[row_idx]
        if spec.computed:
            value = eval_formula(spec.formula, row)
        else:
            value = row.get(spec.name)
        if role == Qt.ItemDataRole.EditRole:
            return value
        if role == Qt.ItemDataRole.DisplayRole:
            if value is None:
                return None
            if spec.number_format and isinstance(value, (int, float)):
                return format(value, spec.number_format)
            return str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(spec.align | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        return self._cell(index.row(), self._specs[index.column()], role)

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        spec = self._specs[index.column()]
        if spec.computed or spec.name in self._pk_cols:
            return False
        row = self._rows[index.row()]
        if not self._update_db(row["__rid"], spec.name, value):
            return False
        row[spec.name] = value
        first = index.sibling(index.row(), 0)
        last = index.sibling(index.row(), len(self._specs) - 1)
        self.dataChanged.emit(first, last)
        self.rowsChanged.emit()
        return True

    # ------------------------------------------------------------------ row identity

    @property
    def _rid_count(self) -> int:
        return len(self._rid_expr.split(","))

    def _rid_params(self, rid: Any) -> List[Any]:
        if self._rid_count == 1:
            return [rid]
        return list(rid)

    def _rid_where(self) -> str:
        return f"({self._rid_expr}) = ({', '.join('?' * self._rid_count)})"

    # ------------------------------------------------------------------ persistence

    def _update_db(self, rid: Any, column: str, value: Any) -> bool:
        try:
            self._conn.execute(
                f"UPDATE {_quote(self._table)} SET {_quote(column)} = ? WHERE {self._rid_where()}",
                [value] + self._rid_params(rid),
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            self.error.emit(str(exc))
            return False
        return True

    def _insert(self, values: Dict[str, Any]) -> Any:
        if not values:
            fallback = [c for c in self._real_cols if c not in self._pk_cols][:1]
            values = {c: None for c in fallback} or {self._pk_cols[0]: None}
        cols = list(values)
        sql = (
            f"INSERT INTO {_quote(self._table)} "
            f"({', '.join(_quote(c) for c in cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})"
        )
        try:
            cur = self._conn.execute(sql, [values[c] for c in cols])
            self._conn.commit()
        except sqlite3.Error as exc:
            self.error.emit(str(exc))
            return None
        return cur.lastrowid

    def _fetch_by_rid(self, rid: Any) -> Optional[Dict[str, Any]]:
        cur = self._conn.execute(
            f"SELECT {self._rid_expr} AS __rid, * FROM {_quote(self._table)} "
            f"WHERE {self._rid_where()}",
            self._rid_params(rid),
        )
        names = [d[0] for d in cur.description]
        r = cur.fetchone()
        return dict(zip(names, r)) if r else None

    def _defaults(self) -> Dict[str, Any]:
        values: Dict[str, Any] = {}
        for spec in self._specs:
            if spec.computed or spec.name in self._pk_cols or not spec.editable:
                continue
            if spec.default is not None:
                values[spec.name] = spec.default
        return values

    # ------------------------------------------------------------------ mutations

    def add_row(self) -> int:
        return self._insert_and_locate()

    def insert_row(self, display_row: int) -> int:
        if not 0 <= display_row < len(self._rows):
            return self.add_row()
        return self._insert_and_locate()

    def _insert_and_locate(self, values: Optional[Dict[str, Any]] = None) -> int:
        previous = {row["__rid"] for row in self._rows}
        self._insert(self._defaults() if values is None else values)
        self.reload()
        new = [i for i, row in enumerate(self._rows) if row["__rid"] not in previous]
        return new[0] if len(new) == 1 else -1

    def duplicate_row(self, display_row: int) -> int:
        if not 0 <= display_row < len(self._rows):
            return -1
        source = self._rows[display_row]
        values = {
            s.name: source.get(s.name)
            for s in self._specs
            if not s.computed and s.name not in self._pk_cols and s.editable
        }
        return self._insert_and_locate(values)

    def delete_rows(self, display_rows: Sequence[int]) -> None:
        for r in sorted(set(display_rows), reverse=True):
            if not 0 <= r < len(self._rows):
                continue
            rid = self._rows[r]["__rid"]
            self._conn.execute(
                f"DELETE FROM {_quote(self._table)} WHERE {self._rid_where()}",
                self._rid_params(rid),
            )
        self._conn.commit()
        self.reload()

    def _index_of_rid(self, rid: Any) -> int:
        for i, row in enumerate(self._rows):
            if row["__rid"] == rid:
                return i
        return -1

    # ------------------------------------------------------------------ totals / helpers

    def totals(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        for spec in self._specs:
            if spec.computed:
                vals = [eval_formula(spec.formula, r) for r in self._rows]
            else:
                vals = [r.get(spec.name) for r in self._rows]
            nums = [v for v in vals if isinstance(v, (int, float))]
            if nums and all(not isinstance(v, str) for v in vals if v is not None):
                result[spec.name] = sum(nums)
        return result

    def spec_at(self, column: int) -> ColumnSpec:
        return self._specs[column]

    @property
    def specs(self) -> List[ColumnSpec]:
        return self._specs

    @property
    def table_name(self) -> str:
        return self._table

    def value_at(self, row: int, column_name: str) -> Any:
        spec = next((s for s in self._specs if s.name == column_name), None)
        if spec and spec.computed:
            return eval_formula(spec.formula, self._rows[row])
        return self._rows[row].get(column_name)


class ChoicesDelegate(QStyledItemDelegate):
    """Renders a combobox editor for columns that define ``choices``."""

    def __init__(self, model: SqliteRuleModel, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._model = model

    def createEditor(self, parent: QWidget, option: Any, index: QModelIndex) -> QWidget:
        spec = self._model.spec_at(index.column())
        if spec.choices is None or not (index.flags() & Qt.ItemFlag.ItemIsEditable):
            return super().createEditor(parent, option, index)
        combo = QComboBox(parent)
        combo.addItem("")
        for c in spec.choices:
            combo.addItem(str(c), c)
        return combo

    def setEditorData(self, editor: QWidget, index: QModelIndex) -> None:
        if isinstance(editor, QComboBox):
            value = index.data(Qt.ItemDataRole.EditRole)
            i = editor.findData(value)
            editor.setCurrentIndex(i if i >= 0 else 0)
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor: QWidget, model: QAbstractTableModel, index: QModelIndex) -> None:
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentData())
            return
        super().setModelData(editor, model, index)


class _RuleTableView(QTableView):
    """Table view where Enter moves down instead of starting an edit."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            idx = self.currentIndex()
            if idx.isValid():
                next_row = min(idx.row() + 1, self.model().rowCount() - 1)
                self.setCurrentIndex(idx.sibling(next_row, idx.column()))
            event.accept()
            return
        super().keyPressEvent(event)


class SqlRuleEditor(QWidget):
    """Line editor widget for any SQLite table.

    Example (Syntess-style calculatieregels):

        editor = SqlRuleEditor(
            conn,
            "calculatie_regel",
            columns=[
                "volgnr",
                ColumnSpec(name="code", header="Code", width=80),
                ColumnSpec(name="aantal", number_format=",.2f"),
                ColumnSpec(name="totaal", formula="aantal * prijs",
                           number_format=",.2f", editable=False),
            ],
            where="calculatie_id = ?",
            params=(1,),
            order_by="volgnr",
        )
    """

    rowsChanged = Signal()
    totalsChanged = Signal(dict)

    def __init__(
        self,
        connection: sqlite3.Connection,
        table: str,
        columns: Optional[Sequence[Any]] = None,
        where: str = "",
        params: Sequence[Any] = (),
        order_by: str = "",
        title: str = "",
        confirm_delete: bool = False,
        readonly: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.readonly = readonly
        self.confirm_delete = confirm_delete
        self._building = True

        self.model = SqliteRuleModel(
            connection, table, columns, where, params, order_by, self
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        if title:
            lbl = QLabel(title)
            lbl.setStyleSheet("font-weight: bold; padding: 4px 6px;")
            root.addWidget(lbl)

        root.addWidget(self._build_toolbar())

        self.view = _RuleTableView(self)
        self.view.setModel(self.model)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )
        self.view.verticalHeader().setDefaultSectionSize(24)
        header = self.view.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.sortIndicatorChanged.connect(self.model.sort)
        self.view.setItemDelegate(ChoicesDelegate(self.model, self.view))

        footer = self._build_footer()
        self._apply_column_layout()
        root.addWidget(self.view, 1)
        root.addWidget(footer)

        self.model.rowsChanged.connect(self._on_rows_changed)
        self.model.rowsChanged.connect(self.rowsChanged)
        self.model.modelReset.connect(self._on_rows_changed)
        self.model.modelReset.connect(self.rowsChanged)
        self.model.layoutChanged.connect(self._on_rows_changed)
        self._building = False
        self._on_rows_changed()

    # ------------------------------------------------------------------ toolbar

    def _build_toolbar(self) -> QWidget:
        bar = QToolBar(self)
        bar.setStyleSheet("QToolBar { border-bottom: 1px solid palette(midlight); }")
        bar.setMovable(False)

        def action(text: str, shortcut: str, slot) -> Any:
            a = bar.addAction(text)
            a.setShortcut(shortcut)
            a.triggered.connect(slot)
            return a

        self._act_add = action("Nieuwe regel", "Ctrl+Ins", self.add_row)
        self._act_insert = action("Invoegen", "Shift+Ins", self.insert_row)
        self._act_dup = action("Dupliceren", "Ctrl+D", self.duplicate_row)
        self._act_del = action("Verwijderen", "Ctrl+Del", self.delete_selected)
        bar.addSeparator()
        self._act_refresh = action("Vernieuwen", "F5", self.refresh)
        bar.addSeparator()

        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText("Filter…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMaximumWidth(220)
        self.filter_edit.textChanged.connect(self._on_filter)
        bar.addWidget(self.filter_edit)

        spacer = QWidget(bar)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)

        self.status_label = QLabel(self)
        self.status_label.setStyleSheet("padding-right: 8px; color: palette(mid);")
        bar.addWidget(self.status_label)

        if self.readonly:
            self._disable_editing()
        return bar

    def _disable_editing(self) -> None:
        for a in (self._act_add, self._act_insert, self._act_dup, self._act_del):
            a.setEnabled(False)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

    # ------------------------------------------------------------------ footer

    def _build_footer(self) -> QWidget:
        footer = QWidget(self)
        footer.setObjectName("ruleFooter")
        footer.setStyleSheet(
            "#ruleFooter { border-top: 1px solid palette(midlight); }"
        )
        self._footer_layout = QHBoxLayout(footer)
        self._footer_layout.setContentsMargins(6, 3, 6, 3)
        self._footer_layout.setSpacing(6)
        self._footer_labels: List[QLabel] = []
        self._row_count_label = QLabel(self)
        self._row_count_label.setStyleSheet("color: palette(mid);")
        return footer

    def _apply_column_layout(self) -> None:
        header = self.view.horizontalHeader()
        for i, spec in enumerate(self.model.specs):
            if spec.width:
                self.view.setColumnWidth(i, spec.width)
            if spec.stretch:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        self._build_footer_labels()

    def _build_footer_labels(self) -> None:
        while self._footer_layout.count():
            item = self._footer_layout.takeAt(0)
            w = item.widget()
            if w:
                self._footer_layout.removeWidget(w)
                w.deleteLater()
        self._footer_labels.clear()
        bold = QFont()
        bold.setBold(True)
        for spec in self.model.specs:
            lbl = QLabel(self)
            lbl.setAlignment(spec.align | Qt.AlignmentFlag.AlignVCenter)
            lbl.setFont(bold)
            lbl.setText("—")
            self._footer_labels.append(lbl)
            self._footer_layout.addWidget(lbl)
        self._footer_layout.addStretch(1)
        self._footer_layout.addWidget(self._row_count_label)

    def _on_rows_changed(self) -> None:
        totals = self.model.totals()
        for i, spec in enumerate(self.model.specs):
            value = totals.get(spec.name)
            if value is None:
                self._footer_labels[i].setText("—")
            else:
                fmt = spec.number_format or ",.2f"
                self._footer_labels[i].setText(format(value, fmt))
        n = self.model.rowCount()
        self._row_count_label.setText(f"{n} regel{'s' if n != 1 else ''}")
        if not self._building:
            self.totalsChanged.emit(totals)

    # ------------------------------------------------------------------ public api

    def add_row(self) -> None:
        if self.readonly:
            return
        self._select_new_row(self.model.add_row())

    def insert_row(self) -> None:
        if self.readonly:
            return
        idx = self.view.currentIndex()
        row = idx.row() if idx.isValid() else 0
        self._select_new_row(self.model.insert_row(row))

    def duplicate_row(self) -> None:
        if self.readonly:
            return
        idx = self.view.currentIndex()
        if not idx.isValid():
            return
        self._select_new_row(self.model.duplicate_row(idx.row()))

    def _select_new_row(self, row: int) -> None:
        if row < 0:
            return
        self.view.setCurrentIndex(self.model.index(row, 0))
        self._focus_new_cell()

    def _focus_new_cell(self) -> None:
        idx = self.view.currentIndex()
        if not idx.isValid():
            return
        for i, spec in enumerate(self.model.specs):
            if not spec.computed and spec.name not in self.model._pk_cols:
                self.view.setCurrentIndex(idx.sibling(idx.row(), i))
                self.view.edit(self.view.currentIndex())
                break

    def delete_selected(self) -> None:
        if self.readonly:
            return
        rows = sorted({i.row() for i in self.view.selectionModel().selectedRows()})
        if not rows:
            return
        if self.confirm_delete:
            if (
                QMessageBox.question(
                    self, "Verwijderen", f"{len(rows)} regel(s) verwijderen?"
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
        self.model.delete_rows(rows)

    def refresh(self) -> None:
        self.model.reload()

    def set_readonly(self, readonly: bool) -> None:
        self.readonly = readonly
        if readonly:
            self._disable_editing()
        else:
            for a in (self._act_add, self._act_insert, self._act_dup, self._act_del):
                a.setEnabled(True)
            self.view.setEditTriggers(
                QAbstractItemView.EditTrigger.DoubleClicked
                | QAbstractItemView.EditTrigger.EditKeyPressed
                | QAbstractItemView.EditTrigger.AnyKeyPressed
            )

    def _on_filter(self, text: str) -> None:
        self.model.set_quick_filter(text)

"""Immutable table snapshots, with per-cell notifications for stable row IDs."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication,QTableView


class SnapshotTable(QAbstractTableModel):
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = tuple(columns)
        self.rows = ()
        self.ids = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return str(self.rows[index.row()][index.column()])
        if role == Qt.ItemDataRole.UserRole:
            return self.ids[index.row()]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section] if orientation == Qt.Orientation.Horizontal else str(section+1)
        return None

    def bind_snapshot(self, ids, rows):
        ids, rows = tuple(ids), tuple(tuple(row) for row in rows)
        if len(ids) != len(rows) or len(set(ids)) != len(ids) or any(len(r) != len(self.columns) for r in rows):
            raise ValueError('Invalid table snapshot.')
        if ids == self.ids:
            old, self.rows = self.rows, rows
            for row, (before, after) in enumerate(zip(old, rows)):
                for col, (a, b) in enumerate(zip(before, after)):
                    if a != b:
                        index = self.index(row, col)
                        self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole])
        else:
            self.beginResetModel()
            self.ids, self.rows = ids, rows
            self.endResetModel()

class CopyableCellTable(QTableView):
    """Native row/column navigation, with a TSV copy of the selected cells."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setSelectionBehavior(self.SelectionBehavior.SelectItems)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setEditTriggers(self.EditTrigger.NoEditTriggers)

    def copy_selection(self):
        items=self.selectedIndexes()
        if not items:return False
        cells={(i.row(),i.column()):str(i.data() or '') for i in items}
        rows=sorted({r for r,c in cells});columns=sorted({c for r,c in cells})
        QApplication.clipboard().setText('\n'.join('\t'.join(cells.get((r,c),'') for c in columns) for r in rows))
        return True

    def keyPressEvent(self,event):
        if event.matches(QKeySequence.StandardKey.Copy) and self.copy_selection():
            event.accept();return
        super().keyPressEvent(event)

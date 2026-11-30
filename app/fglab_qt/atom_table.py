"""Persistent atom table: stable IDs and deselection without forced first row."""
from PySide6.QtCore import Qt,QModelIndex,QItemSelectionModel
from PySide6.QtWidgets import QDialog,QVBoxLayout,QTableView,QAbstractItemView,QApplication,QLabel,QHeaderView,QStyledItemDelegate,QStyleOptionViewItem,QStyle
from PySide6.QtGui import QColor
from .table import SnapshotTable
from . import compact_dialog as compact

def alignment(col):
    align=(Qt.AlignmentFlag.AlignLeft if col<2 else Qt.AlignmentFlag.AlignCenter if col==6 else Qt.AlignmentFlag.AlignRight)
    return align|Qt.AlignmentFlag.AlignVCenter

class AtomSnapshot(SnapshotTable):
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role==Qt.ItemDataRole.TextAlignmentRole:return alignment(index.column())
        return super().data(index,role)
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.TextAlignmentRole:return alignment(section)
        return super().headerData(section,orientation,role)

class AtomRowDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        table=self.parent();colors=table.window()._row_colors
        selected=bool(option.state&QStyle.StateFlag.State_Selected)
        fill=colors['selected'] if selected else colors['hover'] if index.row()==table.hover_row else colors['paper']
        r=option.rect;painter.save();painter.fillRect(r,QColor(fill))
        painter.fillRect(r.left(),r.bottom(),r.width(),1,QColor(colors['line']))
        if selected and index.column()==0:painter.fillRect(r.left(),r.top(),3,r.height(),QColor(colors['accent']))
        painter.setPen(QColor(colors['muted'] if index.column()==6 else colors['ink']))
        text=str(index.data() or '')
        box=r.adjusted(8,0,-8,0)
        painter.drawText(box,alignment(index.column()),option.fontMetrics.elidedText(text,Qt.TextElideMode.ElideRight,max(1,box.width())))
        painter.restore()

class RowFocusDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        if self.parent().selectionBehavior()==QAbstractItemView.SelectionBehavior.SelectRows:
            option=QStyleOptionViewItem(option);option.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter,option,index)

class ClearableTable(QTableView):
    def __init__(self,*args):
        super().__init__(*args);self.setItemDelegate(RowFocusDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    def mousePressEvent(self,event):
        index=self.indexAt(event.position().toPoint())
        self._press=event.position();self._was_selected=index.isValid() and self.selectionModel().isSelected(index)
        if not index.isValid():self.clearSelection();self.setCurrentIndex(QModelIndex());return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if getattr(self,'_was_selected',False) and not event.modifiers() and (event.position()-self._press).manhattanLength()<QApplication.startDragDistance():
            self.clearSelection();self.setCurrentIndex(QModelIndex());return
        super().mouseReleaseEvent(event)

class AtomGrid(ClearableTable):
    hover_row=-1
    def mouseMoveEvent(self,event):
        self.set_hover(self.indexAt(event.position().toPoint()).row());super().mouseMoveEvent(event)
    def leaveEvent(self,event):
        self.set_hover(-1);super().leaveEvent(event)
    def set_hover(self,new):
        if new==self.hover_row:return
        old=self.hover_row;self.hover_row=new
        for row in (old,new):
            if row>=0:self.viewport().update(0,self.rowViewportPosition(row),self.viewport().width(),self.rowHeight(row))

class AtomTable(QDialog):
    def __init__(self,editor):
        super().__init__(editor);self.editor=editor;self._sync=False;self.setWindowTitle('Список атомов');self.resize(650,440)
        self.model=AtomSnapshot(('ID','E','X / Å','Y / Å','Z / Å','Q','Fix'),parent=self)
        self.table=AtomGrid();self.table.setMouseTracking(True);self.table.setModel(self.model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout=QVBoxLayout(self);layout.setContentsMargins(12,12,12,12);layout.setSpacing(10);layout.addWidget(self.table)
        for col,width in enumerate((48,50,122,122,122,48,48)):self.table.setColumnWidth(col,width)
        self.table.verticalHeader().hide();self.table.verticalHeader().setDefaultSectionSize(31);self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setItemDelegate(AtomRowDelegate(self.table));self.table.setFrameShape(QTableView.Shape.NoFrame)
        header=self.table.horizontalHeader();header.setHighlightSections(False)
        for col in (2,3,4):header.setSectionResizeMode(col,QHeaderView.ResizeMode.Stretch)
        self.table.setAccessibleName('Атомы геометрии')
        self.table.selectionModel().selectionChanged.connect(self.selected)
        compact.fit(self,650,362);self.apply_colors()
    def apply_colors(self):
        from .molecule_result_studio import preferences
        from fglab_core.gui_themes import palette
        c=compact.skin(self);p=palette(preferences(self));paper=p['paperWorkbench'] or preferences(self).get('gui_theme')=='teal'
        self._row_colors=(dict(paper='#ffffff',ink='#283d44',muted='#617e76',line='#edf1ed',hover='#f3f8f5',selected='#e0f0ec',accent='#176e72') if paper else dict(c,line=c['rule']))
        self.table.setStyleSheet(f"QTableView {{background:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;font-size:12px;}} QHeaderView {{background:{c['paper']};}} QHeaderView::section {{background:{'#edf3ef' if paper else c['hover']};color:{'#4d666b' if paper else c['muted']};padding:7px 8px;border:0;border-bottom:1px solid {c['border']};font-size:11px;font-weight:600;}}")
    def showEvent(self,event):
        self.apply_colors();super().showEvent(event)
    def bind(self):
        self._sync=True
        try:
            m=self.editor.m;self.model.bind_snapshot(m.ids,[(a.id,a.element,*[f'{x:.4f}' for x in a.xyz],a.charge,'●' if a.frozen else '') for a in m.atoms]);self.table.clearSelection()
            for row,ident in enumerate(m.ids):
                if ident in self.editor.viewport.selected:self.table.selectionModel().select(self.model.index(row,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        finally:self._sync=False
    def selected(self,*args):
        if self._sync:return
        ids=[self.model.ids[i.row()] for i in self.table.selectionModel().selectedRows()]
        old=self.editor.viewport.selected
        self.editor.viewport.selected=[i for i in old if i in ids]+[i for i in ids if i not in old]
        self.editor.refresh_inspector(sync_table=False);self.editor.viewport.prepare()

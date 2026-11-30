"""Qt result tree with independent displayed-fill and cursor-outline states."""
from PySide6.QtCore import Qt,QSize,QSignalBlocker
from PySide6.QtGui import QColor,QPen
from PySide6.QtWidgets import QStyledItemDelegate,QStyleOptionViewItem,QStyle
from .record_table import RecordTable
class ResultDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        view=self.parent();key=index.data(Qt.ItemDataRole.UserRole);active=key in view.active;opt=QStyleOptionViewItem(option);chosen=bool(opt.state&QStyle.StateFlag.State_Selected);opt.state&=~QStyle.StateFlag.State_Selected;painter.save()
        if active:painter.fillRect(option.rect,QColor('#354d72'))
        if chosen:painter.setPen(QPen(QColor('#709ff8'),2));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawRect(option.rect.adjusted(1,1,-2,-2))
        if active:opt.palette.setColor(opt.palette.ColorRole.Text,QColor('#ebf1f9'))
        super().paint(painter,opt,index);painter.restore()
    def sizeHint(self,option,index):return QSize(250,42 if index.data(Qt.ItemDataRole.UserRole) in self.parent().groups else 29)
class ResultCatalog(RecordTable):
    def __init__(self,parent,open_command):
        super().__init__(parent,(),tree=True);self.active=set();self.groups=set();self.rows=[];self.setHeaderHidden(True);self.setUniformRowHeights(False);self.setItemDelegate(ResultDelegate(self));self.recordActivated.connect(lambda *a:open_command())
    def set_rows(self,rows,active=()):
        selected=self.selected_keys();closed={key for key in self.groups if key in self.records and not self.records[key].isExpanded()};self.rows=rows;self.active=set(active);self.groups={row['key'] for row in rows if row.get('group')}
        with QSignalBlocker(self):
            self.clear()
            for row in rows:self.add_record(row['key'],label=row['text'],parent=row.get('parent'))
            for key in self.groups:self.records[key].setExpanded(key not in closed)
            self.select_keys(selected)
        self.viewport().update()

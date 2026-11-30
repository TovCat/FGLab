"""Native Qt identity-preserving result trees with explicit record operations."""
from dataclasses import dataclass
from typing import Hashable,Sequence
from uuid import uuid4
from PySide6.QtCore import Qt,Signal,QItemSelectionModel,QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidget,QTreeWidgetItem,QAbstractItemView,QApplication

class RecordTable(QTreeWidget):
    recordSelected=Signal(object)
    recordActivated=Signal(object)
    def __init__(self,parent=None,columns=(),tree=False,multiple=False):
        from .atom_table import RowFocusDelegate
        super().__init__(parent);self.setItemDelegate(RowFocusDelegate(self));self.records={};self.fields=[];self.tree_mode=tree;self.setRootIsDecorated(tree);self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multiple else QAbstractItemView.SelectionMode.SingleSelection);self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.setUniformRowHeights(True);self.set_columns(columns);self.itemSelectionChanged.connect(lambda:self.recordSelected.emit(self.selected_keys()));self.itemDoubleClicked.connect(lambda item,column:self.recordActivated.emit(item.data(0,Qt.ItemDataRole.UserRole)));self._pressed_key=None
    def set_columns(self,columns):
        self.fields=[c[0] if isinstance(c,tuple) else str(c) for c in columns];titles=[c[1] if isinstance(c,tuple) else str(c) for c in columns];self.setColumnCount(len(titles)+1);self.setHeaderLabels(['',*titles]);self.setColumnHidden(0,not self.tree_mode)
    def add_record(self,key=None,values=(),label='',parent=None,index=None,expanded=False):
        key=str(uuid4().hex if key is None else key)
        if key in self.records:raise ValueError('Повторный идентификатор строки: '+key)
        item=QTreeWidgetItem([str(label),*[str(v) for v in values]]);item.setData(0,Qt.ItemDataRole.UserRole,key);self.records[key]=item
        if parent is None:
            if index is None:self.addTopLevelItem(item)
            else:self.insertTopLevelItem(index,item)
        else:self.records[str(parent)].addChild(item)
        item.setExpanded(expanded);return key
    def keys(self,parent=None):
        if parent is None:return [self.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole) for i in range(self.topLevelItemCount())]
        item=self.records[str(parent)];return [item.child(i).data(0,Qt.ItemDataRole.UserRole) for i in range(item.childCount())]
    def selected_keys(self):return tuple(item.data(0,Qt.ItemDataRole.UserRole) for item in self.selectedItems())
    def select_keys(self,keys):
        keys=(keys,) if isinstance(keys,(str,int)) else tuple(keys)
        previous=self.selected_keys()
        # Some selection handlers replace the model (e.g. opening a saved
        # dimer). Publish only after Qt has completed the native selection.
        with QSignalBlocker(self):
            self.clearSelection()
            for key in keys:
                item=self.records.get(str(key))
                if item is not None:
                    item.setSelected(True)
        current=self.selected_keys()
        if current!=previous and not self.signalsBlocked():
            self.itemSelectionChanged.emit()

    def remove_records(self,keys):
        for key in tuple(keys):
            item=self.records.get(str(key))
            if item is None:continue
            children=[item.child(i).data(0,Qt.ItemDataRole.UserRole) for i in range(item.childCount())];self.remove_records(children);self.records.pop(str(key),None)
            if item.parent():item.parent().takeChild(item.parent().indexOfChild(item))
            else:self.takeTopLevelItem(self.indexOfTopLevelItem(item))
    def clear(self):self.records.clear();super().clear()
    def cells(self,key):
        item=self.records[str(key)];return tuple(item.text(i+1) for i in range(len(self.fields)))
    def cell(self,key,column,value=None):
        index=self.fields.index(column)+1 if isinstance(column,str) else int(column)+1;item=self.records[str(key)]
        if value is None:return item.text(index)
        item.setText(index,str(value))
    def update_record(self,key,*,label=None,values=None,color=None,expanded=None):
        item=self.records[str(key)]
        if label is not None:item.setText(0,str(label))
        if values is not None:
            for i,value in enumerate(values,1):item.setText(i,str(value))
        if color is not None:
            for i in range(self.columnCount()):item.setBackground(i,QColor(color))
        if expanded is not None:item.setExpanded(bool(expanded))
    def key_at(self,point):
        item=self.itemAt(point);return item.data(0,Qt.ItemDataRole.UserRole) if item else None
    def mousePressEvent(self,event):
        self._press=event.position();item=self.itemAt(event.position().toPoint());self._pressed_key=item.data(0,Qt.ItemDataRole.UserRole) if item is not None and item.isSelected() else None
        if item is None:self.clearSelection();self.setCurrentItem(None);return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        item=self.itemAt(event.position().toPoint());repeat=item is not None and self._pressed_key==item.data(0,Qt.ItemDataRole.UserRole)
        if repeat and not event.modifiers() and (event.position()-self._press).manhattanLength()<QApplication.startDragDistance():self.clearSelection();self.setCurrentItem(None)
        else:super().mouseReleaseEvent(event)
        self._pressed_key=None
